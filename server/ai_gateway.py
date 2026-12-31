"""
CanvasDesk OpenAI-Compatible AI Gateway (Zero External Dependencies)
--------------------------------------------------------------------
Proxies AI requests server-side so API keys never leak into browser storage
in deployed mode. Compatible with:
  - Internal enterprise OpenAI-compatible gateways
  - Local Ollama (http://127.0.0.1:11434/v1)
  - DeepSeek / OpenAI / Qwen / any /v1/chat/completions provider
"""

from __future__ import annotations

from functools import lru_cache
import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any


BLOCK_CATALOG = Path(__file__).resolve().parents[1] / "docs" / "block-capabilities.json"


@lru_cache(maxsize=1)
def design_book():
    return json.loads(BLOCK_CATALOG.read_text(encoding="utf-8"))["designGuides"]


def design_guide(key=None):
    book = design_book()
    if key is None:
        key = book["default"]
    if not isinstance(key, str) or key not in book["profiles"]:
        raise ValueError("请选择项目内的一套排版规范。")
    spec = book["profiles"][key]
    return dict(id=key, name=spec["name"], instructions="\n".join([
        book["instruction"], spec["name"] + " · " + spec["position"],
        f"未手调时建议间距 {spec['gap']} px。", *book["rules"]]))


def development_guide(catalog: dict[str, Any], task: str) -> str:
    """Only public capability notes and relevant examples enter the development prompt."""
    scope = catalog["generation"][task]
    lines = [
        "CanvasDesk 积木能力清单 v" + catalog["version"] + "。生成前先核对适用范围。",
        catalog["priority"],
        "只生成本任务要求的部分。示例字段不能代替目标表字段。仅样稿和待开发项不能当作可用接口。不得绕过权限、确认和审计。",
    ]
    for key, ability in scope["focus"].items():
        block = catalog["blocks"][key]
        state, note = block["abilities"][ability]
        lines.append(f'{block["name"]} · {catalog["abilities"][ability][0]}（{catalog["states"][state][0]}）{note}')
    for key in scope["examples"]:
        example = catalog["examples"][key]
        label = catalog["states"][example["status"]][0]
        lines.append(f'示例 {example["title"]}（{label}）{example["recipe"]} {example["limit"]}')
    return "\n".join(lines)


def same_origin(first, second):
    a,b=urlsplit(first),urlsplit(second)
    return bool(a.hostname and (a.scheme,a.hostname,a.port)==(b.scheme,b.hostname,b.port))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # Neither model keys nor WorkBuddy bearer tokens should follow a redirect.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(request,timeout):
    with urllib.request.build_opener(_NoRedirect()).open(request,timeout=timeout) as response:
        return json.load(response)


def _chat_endpoint(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        raise ValueError("尚未配置 AI Base URL")
    target=urlsplit(url)
    if target.scheme not in ("http","https") or not target.hostname or target.username or target.fragment:
        raise ValueError("请输入有效的 HTTP(S) 模型接口地址。")
    if url.endswith(("/chat/completions", "/responses")):
        return url
    if url.endswith("/v1"):
        return f"{url}/chat/completions"
    return f"{url}/v1/chat/completions"


def _strip_code_fence(text: str) -> str:
    s = (text or "").strip()
    m = re.match(r"^```[a-zA-Z0-9_-]*\s*\n([\s\S]*?)\n```\s*$", s)
    return m.group(1).strip() if m else s


def call_chat_completion(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float = 0.2,
    timeout: int = 35,
) -> dict[str, Any]:
    endpoint = _chat_endpoint(base_url)
    if not model or not model.strip():
        raise ValueError("尚未配置 AI Model 名称")

    responses = endpoint.endswith("/responses")
    payload = {"model": model.strip(), "stream": False}
    if responses:
        payload.update(input=messages, store=False)
    else:
        payload.update(messages=messages, temperature=temperature)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    t0 = time.monotonic()
    try:
        parsed = request_json(req, timeout)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"AI 接口返回 HTTP {exc.code}，请检查模型、地址和凭据。") from exc
    except Exception as exc:
        raise RuntimeError("无法连接 AI 接口，请检查地址和网络。") from exc

    if not isinstance(parsed,dict):
        raise ValueError("模型响应格式无效。")
    choices = parsed.get("choices") or []
    content = ""
    if responses:
        content = "\n".join(
            part["text"] for item in parsed.get("output", []) if item.get("type")=="message"
            for part in item.get("content", []) if part.get("type")=="output_text"
        ).strip()
    elif choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        content = str(msg.get("content") or "").strip()
    if not content:
        raise ValueError("模型没有返回可用文本，请核对所选接口协议。")
    return {
        "content": content,
        "model": parsed.get("model") or model,
        "usage": parsed.get("usage") or {},
        "latencyMs": elapsed_ms,
        "endpoint": endpoint,
    }


def test_ai_connection(cfg: dict[str, Any]) -> dict[str, Any]:
    try:
        res = call_chat_completion(
            base_url=str(cfg.get("baseUrl") or ""),
            api_key=str(cfg.get("apiKey") or ""),
            model=str(cfg.get("model") or ""),
            messages=[
                {"role": "system", "content": "Reply with OK only."},
                {"role": "user", "content": "ping"},
            ],
            temperature=0.0,
            timeout=15,
        )
        return {
            "ok": True,
            "model": res["model"],
            "latencyMs": res["latencyMs"],
            "reply": res["content"][:40],
            "message": f"连通成功（模型 {res['model']}，耗时 {res['latencyMs']}ms）",
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def run_ai_assist(cfg: dict[str, Any], task: str, prompt: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
    ctx = context or {}
    user_prompt = str(prompt or "").strip()
    if not user_prompt:
        return {"ok": False, "error": "请输入自然语言需求"}
    if not cfg.get("baseUrl") or not cfg.get("model"):
        return {"ok": False, "error": "请先在「✨ AI 接口设置」中配置 Base URL 与模型名称"}

    fields = ctx.get("fields") or []
    field_hint = ", ".join(f"[{f.get('key')}] ({f.get('label')})" for f in fields if isinstance(f, dict))

    if task == "formula":
        sys_msg = (
            "You are a financial formula assistant for CanvasDesk FinGrid.\n"
            "Return ONLY a single-line whitelist AST formula expression without markdown or explanation.\n"
            "Allowed syntax: field refs in brackets like [own], [amount], [rate], [bench], numbers, strings in single quotes,\n"
            "operators + - * / > < >= <= == !=, and functions ROUND(x, n), ABS(x), IF(cond, a, b), MIN(...), MAX(...).\n"
            f"Available fields: {field_hint or '[amount], [own], [rate], [bench], [spreadBp]'}"
        )
    elif task == "button_js":
        sys_msg = (
            "You write safe sandboxed toolbar button JS for CanvasDesk.\n"
            "Return ONLY clean JavaScript defining `function run(ctx) { ... }` with NO markdown fences or commentary.\n"
            "Available ctx properties: ctx.rows (array), ctx.selectedRows (array), ctx.activeRow (object|null),\n"
            "ctx.summary (object), ctx.state (object), ctx.toast(msg), ctx.setState(patch),\n"
            "ctx.runAction(actionId, payload) where write actions include 'write:issuance.batch_status', 'copySummary', 'exportCsv'.\n"
            "Do NOT use eval, new Function, fetch, or window.parent.\n"
            f"Available row fields: {field_hint or 'bond, issuer, amount, own, rate, bench, spreadBp, term, rating, tag, branch, status'}"
        )
    elif task == "block_code":
        sys_msg = (
            "You write safe sandboxed custom-code block JS for CanvasDesk.\n"
            "Return ONLY clean JavaScript defining `function render(ctx) { ... }` with NO markdown fences or commentary.\n"
            "Available ctx: ctx.root (DOM element), ctx.rows, ctx.selectedRows, ctx.activeRow, ctx.summary, ctx.state,\n"
            "ctx.escapeHtml(v), ctx.setState(patch), ctx.runAction(actionId, payload), ctx.toast(msg).\n"
            "Use CSS variables (--ink, --muted, --accent, --bad, --surface, --surface-alt, --line). Never use green colors.\n"
            "Do NOT use eval or new Function.\n"
            f"Available row fields: {field_hint or 'bond, issuer, amount, own, rate, bench, spreadBp, term, rating, tag, branch, status'}"
        )
    elif task == "summary":
        sys_msg = (
            "你是业务数据分析助手。根据提供的汇总统计指标，输出一段简洁、专业、可直接发给团队的中文业务简报（150字以内，纯文本，无多余寒暄）。"
        )
    else:
        return {"ok": False, "error": f"不支持的 AI 辅助任务类型：{task}"}

    user_msg = user_prompt
    if ctx.get("summary") and task == "summary":
        user_msg = f"需求：{user_prompt}\n当前汇总指标（不含原始客户敏感明细）：{json.dumps(ctx['summary'], ensure_ascii=False)}"
    elif ctx.get("currentCode"):
        user_msg = f"需求：{user_prompt}\n\n当前已有代码：\n{str(ctx['currentCode'])[:3000]}"

    try:
        if task in {"formula", "button_js", "block_code"}:
            catalog = json.loads(BLOCK_CATALOG.read_text(encoding="utf-8"))
            sys_msg = development_guide(catalog, task) + "\n\n" + sys_msg
            if task in {"button_js", "block_code"}:
                sys_msg += "\n" + design_guide(ctx.get("designGuide"))["instructions"]
        res = call_chat_completion(
            base_url=str(cfg.get("baseUrl") or ""),
            api_key=str(cfg.get("apiKey") or ""),
            model=str(cfg.get("model") or ""),
            messages=[
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": user_msg},
            ],
            temperature=float(cfg.get("temperature", 0.2)),
            timeout=45,
        )
        output = _strip_code_fence(res["content"])
        if task in {"button_js", "block_code"} and re.search(r'''[✨🪄]|["'](?:lucide-)?(?:sparkles|wand-sparkles)["']''', output, re.I):
            return {"ok": False, "error": "请按项目排版规范移除装饰性闪光或魔法棒图标。"}
        if task in {"button_js", "block_code"} and re.search(r"\beval\s*\(|new\s+Function\s*\(", output):
            return {"ok": False, "error": "安全拦截：生成的代码包含禁止的 eval / new Function，已拒绝采用"}
        return {
            "ok": True,
            "task": task,
            "result": output,
            "model": res["model"],
            "latencyMs": res["latencyMs"],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
