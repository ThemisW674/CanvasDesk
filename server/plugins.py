"""
CanvasDesk Hot-Loadable Full-Stack Capability Plugin & Connector Engine
----------------------------------------------------------------------
Pure domain-agnostic runtime supporting:
  - L1 (frontend): isolated <iframe sandbox="allow-scripts"> HTML/CSS/JS block
  - L2 (fullstack): L1 + AST-validated Python backend action handlers
    (`def handle(payload, ctx): ...`) controlled by
    `CANVASDESK_ALLOW_BACKEND_PLUGINS` (default "true").
  - L3 (service_bridge): controlled HTTP bridge to external services with
    optional AST-validated fallback simulation.
  - Programmable Data Connector adapters (`def fetch_and_map(config, ctx): ...`)
    with automatic semantic versioning and transactional commit into `core_ext_records`.
  - Optional private registry extensions (`extensions/private_*_ext.py`) dynamically
    attached only to verified installations from the enabled local private registry; omitting `extensions/private-*` leaves Core
    100% pure and dependency-free.
"""

from __future__ import annotations

import ast
import collections
import datetime
import decimal
import importlib.util
import itertools
import json
import math
import os
import re
import statistics
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .ai_gateway import call_chat_completion
from .pack_services import (
    docx_inspect_template_service,
    docx_render_template_service,
    generic_docx_generate_service,
    safe_http_fetch,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
CORE_SAMPLES_DIR = ROOT_DIR / "extensions"
BUNDLES_DIR = ROOT_DIR / "extensions"
PRIVATE_REGISTRY_DIR = ROOT_DIR / "extensions"

PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{2,48}$")
ACTION_ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.-]{1,48}$")
BRIDGE_PATH_RE = re.compile(r"^/[a-zA-Z0-9_./{}-]{1,180}$")
ALLOWED_BRIDGE_METHODS = {"GET", "POST", "PUT"}

ALLOWED_IMPORTS = {
    "math": math,
    "statistics": statistics,
    "datetime": datetime,
    "decimal": decimal,
    "collections": collections,
    "itertools": itertools,
    "json": json,
    "re": re,
}

FORBIDDEN_CALL_NAMES = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "open",
    "input",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "dir",
    "breakpoint",
    "memoryview",
    "object",
    "type",
    "super",
}

SAFE_BUILTINS = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "next": next,
    "pow": pow,
    "range": range,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "Exception": Exception,
    "ValueError": ValueError,
    "KeyError": KeyError,
    "TypeError": TypeError,
}

_PRIVATE_EXT_CACHE: dict[str, Any] = {}


def backend_plugins_allowed() -> bool:
    val = os.environ.get("CANVASDESK_ALLOW_BACKEND_PLUGINS", "true").strip().lower()
    return val not in {"0", "false", "no", "off"}


def _validate_sandbox_python_ast(code: str, *, entry_fn: str, signature_hint: str, label: str) -> list[str]:
    """Parse Python handler AST and reject any unsafe imports, builtins, or dunder access."""
    errors: list[str] = []
    src = str(code or "").strip()
    if not src:
        return [f"{label}代码不能为空"]
    if len(src) > 32768:
        return [f"{label}代码超过 32KB 限制"]

    try:
        tree = ast.parse(src, filename=f"<{entry_fn}>", mode="exec")
    except SyntaxError as exc:
        return [f"Python 语法错误（第 {exc.lineno} 行）：{exc.msg}"]

    has_entry = False
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == entry_fn:
            has_entry = True
            if len(node.args.args) < 2:
                errors.append(f"{entry_fn} 函数需声明至少两个参数：{signature_hint}")

    if not has_entry:
        errors.append(f"必须定义顶层入口函数：{signature_hint}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod not in ALLOWED_IMPORTS:
                    errors.append(f"安全门禁拦截：禁止导入模块 '{alias.name}'（仅允许 math/statistics/datetime/decimal/collections/itertools/json/re）")
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if node.level != 0 or root_mod not in ALLOWED_IMPORTS:
                errors.append(f"安全门禁拦截：禁止从 '{node.module or '.'}' 导入")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            errors.append("安全门禁拦截：禁止使用 global / nonlocal")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                errors.append(f"安全门禁拦截：禁止访问私有/魔术属性 '.{node.attr}'")
        elif isinstance(node, ast.Name):
            if node.id.startswith("__"):
                errors.append(f"安全门禁拦截：禁止引用双下划线标识符 '{node.id}'")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALL_NAMES:
                errors.append(f"安全门禁拦截：禁止调用危险内置函数 '{node.func.id}()'")

    return errors


def validate_plugin_python_code(code: str) -> list[str]:
    return _validate_sandbox_python_ast(
        code,
        entry_fn="handle",
        signature_hint="def handle(payload, ctx):",
        label="后端动作",
    )


def validate_connector_adapter_code(code: str) -> list[str]:
    return _validate_sandbox_python_ast(
        code,
        entry_fn="fetch_and_map",
        signature_hint="def fetch_and_map(config, ctx):",
        label="数据源适配器",
    )


def validate_plugin_pack(pack: dict[str, Any], check_env_policy: bool = True) -> dict[str, Any]:
    """Validate a `.cdblock.json` manifest, frontend sandbox hygiene, and optional backend AST."""
    if not isinstance(pack, dict):
        return {"ok": False, "errors": ["积木包必须为 JSON 对象"]}

    errors: list[str] = []
    warnings: list[str] = []

    pid = str(pack.get("id") or "").strip()
    name = str(pack.get("name") or "").strip()
    if not PLUGIN_ID_RE.match(pid):
        errors.append("积木包 id 需以小写字母开头，3–49 位小写字母/数字/下划线/连字符")
    if not name or len(name) > 80:
        errors.append("积木包 name 需为 1–80 字符")

    fe = pack.get("frontend")
    if not isinstance(fe, dict):
        errors.append("缺少 frontend 配置对象（需包含 html / css / js）")
    else:
        fe_js = str(fe.get("js") or "")
        fe_html = str(fe.get("html") or "")
        if not fe_html.strip() and not fe_js.strip():
            errors.append("frontend.html 与 frontend.js 不可同时为空")
        if re.search(r"\beval\s*\(|new\s+Function\s*\(", fe_js):
            errors.append("前端安全门禁拦截：frontend.js 禁止包含 eval() 或 new Function()")
        if "allow-same-origin" in fe_html or "allow-same-origin" in fe_js:
            errors.append("前端安全门禁拦截：禁止出现沙箱提权标记")

    be = pack.get("backend")
    actions_meta: list[dict[str, str]] = []
    tier = "frontend"
    if isinstance(be, dict) and isinstance(be.get("actions"), list) and len(be["actions"]) > 0:
        be_kind = str(be.get("kind") or "inline_python").strip().lower()
        if be_kind == "service_bridge":
            tier = "service_bridge"
            svc_ref = str(be.get("serviceRef") or "").strip()
            if not PLUGIN_ID_RE.match(svc_ref):
                errors.append("service_bridge 必须声明合法的 backend.serviceRef（如 svc_custom_api）")
            seen_aids: set[str] = set()
            for idx, act in enumerate(be["actions"]):
                if not isinstance(act, dict):
                    errors.append(f"backend.actions[{idx}] 必须为对象")
                    continue
                aid = str(act.get("id") or "").strip()
                alabel = str(act.get("label") or aid).strip()
                method = str(act.get("method") or "POST").strip().upper()
                path = str(act.get("path") or "").strip()
                if not ACTION_ID_RE.match(aid):
                    errors.append(f"桥接动作 ID '{aid}' 格式不合法")
                elif aid in seen_aids:
                    errors.append(f"桥接动作 ID 重复：'{aid}'")
                seen_aids.add(aid)
                if method not in ALLOWED_BRIDGE_METHODS:
                    errors.append(f"动作 {aid or idx}: 仅允许 GET / POST / PUT，禁止 '{method}'")
                if not BRIDGE_PATH_RE.match(path) or ".." in path or "://" in path or "@" in path:
                    errors.append(f"动作 {aid or idx}: 桥接路径 '{path}' 未通过安全白名单校验")
                fb_code = str(act.get("fallbackCode") or "").strip()
                if fb_code:
                    if check_env_policy and not backend_plugins_allowed():
                        warnings.append(f"动作 {aid}: 当前环境已关闭本地 Python 仿真降级")
                    else:
                        for e in validate_plugin_python_code(fb_code):
                            errors.append(f"动作 {aid or idx} fallbackCode: {e}")
                actions_meta.append({"id": aid, "label": alabel, "method": method, "path": path})
        else:
            tier = "fullstack"
            if check_env_policy and not backend_plugins_allowed():
                errors.append("当前部署环境已通过 CANVASDESK_ALLOW_BACKEND_PLUGINS=false 禁止热导入含后端 Python 代码的积木包")
            seen_aids = set()
            for idx, act in enumerate(be["actions"]):
                if not isinstance(act, dict):
                    errors.append(f"backend.actions[{idx}] 必须为对象")
                    continue
                aid = str(act.get("id") or "").strip()
                alabel = str(act.get("label") or aid).strip()
                acode = str(act.get("code") or "")
                if not ACTION_ID_RE.match(aid):
                    errors.append(f"后端动作 ID '{aid}' 格式不合法")
                elif aid in seen_aids:
                    errors.append(f"后端动作 ID 重复：'{aid}'")
                seen_aids.add(aid)
                ast_errs = validate_plugin_python_code(acode)
                for e in ast_errs:
                    errors.append(f"动作 {aid or idx}: {e}")
                actions_meta.append({"id": aid, "label": alabel})

    span = pack.get("defaultSpan", 6)
    if span not in {4, 6, 8, 12}:
        warnings.append("defaultSpan 已自动规范为 6 列")

    return {
        "ok": len(errors) == 0,
        "tier": tier,
        "actions": actions_meta,
        "errors": errors,
        "warnings": warnings,
    }


def _safe_import(name: str, globals_dict: Any = None, locals_dict: Any = None, fromlist: Any = (), level: int = 0) -> Any:
    root = name.split(".")[0]
    if level != 0 or root not in ALLOWED_IMPORTS:
        raise ImportError(f"Module '{name}' is blocked by CanvasDesk plugin sandbox")
    return ALLOWED_IMPORTS[root]


def _maybe_attach_private_extensions(runtime_ctx: dict[str, Any], store: Any, operator: str) -> None:
    """Dynamically load any optional `extensions/private_*_ext.py` helper when present on disk."""
    if not PRIVATE_REGISTRY_DIR.is_dir():
        return
    for ext_file in sorted(PRIVATE_REGISTRY_DIR.glob("private_*_ext.py")):
        key = str(ext_file.resolve())
        mod = _PRIVATE_EXT_CACHE.get(key)
        if mod is None:
            try:
                spec = importlib.util.spec_from_file_location(f"cd_priv_{ext_file.stem}", ext_file)
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    _PRIVATE_EXT_CACHE[key] = mod
            except Exception:
                continue
        reg_fn = getattr(mod, "register_ext_ctx", None)
        if callable(reg_fn):
            try:
                reg_fn(runtime_ctx, store, operator)
            except Exception:
                pass


def execute_connector_adapter(
    store: Any,
    adapter_id: str,
    *,
    mode: str = "preview",
    runtime_overrides: dict[str, Any] | None = None,
    operator: str = "管理员",
) -> dict[str, Any]:
    """Execute a versioned programmable connector adapter (`def fetch_and_map(config, ctx):`)."""
    if not backend_plugins_allowed():
        return {"ok": False, "error": "当前环境已关闭后端热代码执行开关 (CANVASDESK_ALLOW_BACKEND_PLUGINS=false)"}

    rec = store.get_connector_adapter_secret(adapter_id)
    if not rec:
        return {"ok": False, "error": f"未找到数据源接入器：{adapter_id}"}

    ov = runtime_overrides if isinstance(runtime_overrides, dict) else {}
    # Legacy canvas blocks echo the two saved values with each run.
    ov = {k: v for k, v in ov.items() if k not in ("endpointUrl", "targetNamespace") or v not in ("", rec[k])}
    if set(ov) - {"rawText", "params", "expectedVersion", "liveFetch"}:
        return {"ok": False, "error": "运行时不能覆盖已保存的接入器配置。"}
    if ov.get("expectedVersion", rec["version"]) != rec["version"]:
        return {"ok": False, "error": "接入器已更新，请重新打开。"}
    if rec.get("credentialEnv") and not rec.get("secretToken") and not ov.get("rawText"):
        return {"ok": False, "error": "请在运行环境配置接入器凭据 " + rec["credentialEnv"]}
    if rec["adapterKind"] == "mapped":
        from . import connectors
        if mode != "preview":
            return {"ok": False, "error": "请在数据源管理中预览并确认导入。"}
        try:
            raw = ov.get("rawText")
            if not raw and rec["endpointUrl"]:
                raw = connectors.fetch(rec["endpointUrl"], rec["authHeader"], rec["secretToken"])
            rows = connectors.parse(json.loads(rec["adapterCode"]), raw) if raw else connectors.table(store, rec)["rows"]
            items = [dict(recordId=row["id"], title=rec["name"], payload=row) for row in rows]
            return dict(ok=True, mode="preview", adapterId=rec["id"], version=rec["version"],
                        namespace=rec["targetNamespace"], items=items, itemCount=len(items), committedCount=0)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
    code = rec["adapterCode"]
    errs = validate_connector_adapter_code(code)
    if errs:
        return {"ok": False, "error": "数据源适配器安全门禁拦截：" + "；".join(errs[:3])}

    endpoint_url = rec["endpointUrl"]
    target_ns = rec["targetNamespace"]
    headers = {rec["authHeader"]: rec["secretToken"]} if rec.get("secretToken") else {}

    config = {
        "id": rec["id"],
        "name": rec["name"],
        "version": rec["version"],
        "adapterKind": rec["adapterKind"],
        "endpointUrl": endpoint_url,
        "headers": headers,
        "targetNamespace": target_ns,
        "liveFetch": ov.get("liveFetch") is True,
        "rawText": str(ov.get("rawText") or ""),
        "params": ov.get("params") if isinstance(ov.get("params"), dict) else {},
    }

    def connector_fetch(**request):
        # Older starter code passes an empty dict. Supply auth only for the registered target.
        if request.get("url") == endpoint_url and headers and not request.get("headers"):
            request["headers"] = headers
        return safe_http_fetch(**request)

    runtime_ctx = {
        "http_fetch": connector_fetch,
        "query_datasource": lambda ds_id: store.query_datasource(str(ds_id)),
        "list_ext_records": lambda ns="": store.list_ext_records(str(ns)),
        "operator": operator,
        "math": math,
        "statistics": statistics,
        "json": json,
    }

    builtins_box = dict(SAFE_BUILTINS)
    builtins_box["__import__"] = _safe_import
    ns: dict[str, Any] = {"__builtins__": builtins_box}

    try:
        compiled = compile(ast.parse(code, filename="<connector_adapter>", mode="exec"), "<connector_adapter>", "exec")
        exec(compiled, ns, ns)  # noqa: S102 (AST-gated & restricted builtins sandbox)
        fn = ns.get("fetch_and_map")
        if not callable(fn):
            return {"ok": False, "error": "接入器代码未导出 fetch_and_map(config, ctx) 函数"}
        raw_items = fn(config, runtime_ctx)
        # Both the bundled starters and earlier projects use an items envelope.
        if isinstance(raw_items, dict):
            raw_items = raw_items.get("items")
        if not isinstance(raw_items, list) or any(not isinstance(item, dict) for item in raw_items):
            return {"ok": False, "error": "fetch_and_map 应返回记录数组或带 items 数组的对象。"}
        if len(raw_items) > 300:
            return {"ok": False, "error": "每批最多 300 条，请缩小查询范围。"}
    except Exception as exc:
        return {"ok": False, "error": f"数据源接入器执行异常：{exc}"}

    normalized: list[dict[str, Any]] = []
    for idx, it in enumerate(raw_items):
        rid = str(it.get("recordId") or it.get("id") or f"{adapter_id}_{idx + 1}").strip()[:64]
        title = str(it.get("title") or it.get("name") or rid).strip()[:160]
        cat = str(it.get("category") or rec["adapterKind"]).strip()[:64]
        st = str(it.get("status") or "已同步").strip()[:48]
        pl = it.get("payload") if isinstance(it.get("payload"), dict) else {k: v for k, v in it.items() if k not in {"recordId", "title", "category", "status"}}
        normalized.append({"recordId": rid, "title": title, "category": cat, "status": st, "payload": json.loads(json.dumps(pl, ensure_ascii=False, default=str))})

    committed = 0
    eff_mode = "commit" if str(mode).lower() == "commit" else "preview"
    if eff_mode == "commit":
        for item in normalized:
            store.upsert_ext_record(
                namespace=target_ns,
                record_id=item["recordId"],
                title=item["title"],
                category=item["category"],
                status=item["status"],
                payload=item["payload"],
                operator=operator,
            )
            committed += 1

    return {
        "ok": True,
        "mode": eff_mode,
        "adapterId": rec["id"],
        "version": rec["version"],
        "namespace": target_ns,
        "items": normalized,
        "itemCount": len(normalized),
        "committedCount": committed,
    }


def execute_plugin_action(
    *,
    private: bool = False,
    code: str,
    payload: dict[str, Any],
    store: Any,
    operator: str = "管理员",
    compute_only: bool = False,
) -> dict[str, Any]:
    """Execute an AST-verified plugin Python action in a restricted namespace."""
    if not backend_plugins_allowed():
        return {"ok": False, "error": "当前环境已关闭后端插件执行开关 (CANVASDESK_ALLOW_BACKEND_PLUGINS=false)"}

    errs = validate_plugin_python_code(code)
    if errs:
        return {"ok": False, "error": "安全门禁拦截：" + "；".join(errs[:3])}

    def ctx_query_datasource(ds_id: str) -> dict[str, Any]:
        return store.query_datasource(str(ds_id))

    def ctx_write_action(action_id: str, act_payload: dict[str, Any] | None = None, selected_ids: list[str] | None = None) -> dict[str, Any]:
        return store.execute_write_action(str(action_id), act_payload or {}, selected_ids or [], operator=operator)

    def ctx_call_ai(prompt: str, system_prompt: str = "Be concise.") -> dict[str, Any]:
        cfg = store.get_ai_config_secret()
        if not cfg.get("baseUrl") or not cfg.get("model"):
            raise RuntimeError("尚未配置 AI 模型接口")
        return call_chat_completion(
            base_url=str(cfg["baseUrl"]),
            api_key=str(cfg.get("apiKey") or ""),
            model=str(cfg["model"]),
            messages=[
                {"role": "system", "content": str(system_prompt)},
                {"role": "user", "content": str(prompt)},
            ],
            temperature=float(cfg.get("temperature", 0.2)),
            timeout=30,
        )

    def ctx_save_connector(adapter_id: str, adapter_payload: dict[str, Any]) -> dict[str, Any]:
        if "adapterCode" in adapter_payload:
            aerrs = validate_connector_adapter_code(str(adapter_payload.get("adapterCode") or ""))
            if aerrs:
                raise ValueError("；".join(aerrs[:3]))
        return store.save_connector_adapter(str(adapter_id), adapter_payload, operator=operator)

    def ctx_run_connector(adapter_id: str, mode: str = "preview", overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        res = execute_connector_adapter(store, str(adapter_id), mode=mode, runtime_overrides=overrides, operator=operator)
        if not res.get("ok"):
            raise RuntimeError(res.get("error") or "执行接入器失败")
        return res

    from .ledger import field_stats
    runtime_ctx: dict[str, Any] = {
        "query_datasource": ctx_query_datasource,
        "field_stats": lambda source, column: field_stats(store, source, column),
        "write_action": ctx_write_action,
        "call_ai": ctx_call_ai,
        "http_fetch": safe_http_fetch,
        "docx_generate": lambda req=None: generic_docx_generate_service(store, req or {}),
        "docx_inspect_template": lambda req=None: docx_inspect_template_service(req or {}),
        "docx_render_template": lambda req=None: docx_render_template_service(req or {}),
        "list_ext_records": lambda ns="": store.list_ext_records(str(ns)),
        "upsert_ext_record": lambda ns, rid, title, cat="", st="", pl=None: store.upsert_ext_record(
            namespace=str(ns), record_id=str(rid), title=str(title), category=str(cat), status=str(st), payload=pl or {}, operator=operator
        ),
        "delete_ext_record": lambda ns, rid: store.delete_ext_record(str(ns), str(rid), operator=operator),
        "list_connectors": lambda: store.connector_catalog(),
        "save_connector": ctx_save_connector,
        "run_connector": ctx_run_connector,
        "operator": operator,
        "math": math,
        "statistics": statistics,
        "json": json,
    }

    if compute_only:
        runtime_ctx = {"operator": operator}
    elif private is True:
        _maybe_attach_private_extensions(runtime_ctx, store, operator)
    elif private:
        private.register(runtime_ctx, store, operator)

    builtins_box = dict(SAFE_BUILTINS)
    builtins_box["__import__"] = _safe_import
    ns: dict[str, Any] = {"__builtins__": builtins_box}

    try:
        compiled = compile(ast.parse(code, filename="<plugin_action>", mode="exec"), "<plugin_action>", "exec")
        exec(compiled, ns, ns)  # noqa: S102  (AST-gated & restricted builtins sandbox)
        fn = ns.get("handle")
        if not callable(fn):
            return {"ok": False, "error": "插件代码未导出可调用的 handle(payload, ctx) 函数"}
        res = fn(payload if isinstance(payload, dict) else {}, runtime_ctx)
        encoded = json.loads(json.dumps(res, ensure_ascii=False, default=str))
        return {"ok": True, "result": encoded}
    except Exception as exc:
        return {"ok": False, "error": f"插件后端执行异常：{exc}"}


def execute_service_bridge_action(
    *,
    private: bool = False,
    backend_cfg: dict[str, Any],
    action: dict[str, Any],
    payload: dict[str, Any],
    store: Any,
    operator: str = "管理员",
) -> dict[str, Any]:
    """Execute a Tier-3 service_bridge action (live controlled HTTP proxy or AST-gated fallback simulation)."""
    service_ref = str(backend_cfg.get("serviceRef") or "").strip()
    method = str(action.get("method") or "POST").strip().upper()
    raw_path = str(action.get("path") or "").strip()
    if method not in ALLOWED_BRIDGE_METHODS or not BRIDGE_PATH_RE.match(raw_path) or ".." in raw_path or "://" in raw_path:
        return {"ok": False, "error": f"桥接安全门禁拦截：非法请求 {method} {raw_path}"}

    ep = store.get_service_endpoint_secret(service_ref) if hasattr(store, "get_service_endpoint_secret") else None
    mode = (ep or {}).get("mode") or "fallback_demo"
    base_url = ((ep or {}).get("baseUrl") or "").strip().rstrip("/")
    allow_fallback = bool((ep or {}).get("allowFallback", True))
    fb_code = str(action.get("fallbackCode") or "").strip()
    p = payload if isinstance(payload, dict) else {}

    def _run_fallback(reason: str = "") -> dict[str, Any]:
        if not fb_code:
            return {"ok": False, "error": reason or f"外部服务 {service_ref} 当前未实连且该动作未配置仿真降级处理器"}
        res = execute_plugin_action(code=fb_code, payload=p, store=store, operator=operator, private=private)
        if res.get("ok") and isinstance(res.get("result"), dict):
            res["result"]["_bridgeMode"] = "fallback_on_error" if reason else "fallback_demo"
            res["result"]["_serviceRef"] = service_ref
            if reason:
                res["result"]["_bridgeWarning"] = reason
        return res

    if private and (mode != "live_http" or action.get("localOnly")):
        local = execute_plugin_action(code=fb_code, payload=p, store=store, operator=operator, private=private)
        if local["ok"] and isinstance(local.get("result"), dict):
            local["result"]["_bridgeMode"] = "local"
        return local
    if mode != "live_http" or not base_url:
        if private:
            return {"ok": False, "error": "未配置外部服务地址。"}
        return _run_fallback()

    def _sub_param(m: re.Match[str]) -> str:
        k = m.group(1)
        val = re.sub(r"[^a-zA-Z0-9_.-]", "", str(p.get(k) or ""))
        if not val:
            raise ValueError(f"缺少合法路径参数：{k}")
        return val

    try:
        resolved_path = re.sub(r"\{([a-zA-Z0-9_]+)\}", _sub_param, raw_path)
        target_url = base_url + resolved_path
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if ep and ep.get("authType") == "bearer" and ep.get("secretToken"):
            headers["Authorization"] = f"Bearer {ep['secretToken']}"
        elif ep and ep.get("authType") == "header" and ep.get("secretToken"):
            headers[ep.get("authHeader") or "X-Api-Key"] = ep["secretToken"]
        elif ep and ep.get("authType") == "cookie" and ep.get("secretToken"):
            headers["Cookie"] = ep["secretToken"]

        body_bytes = None
        if method == "GET":
            allowed_q = action.get("allowedQueryKeys")
            q_pairs: dict[str, str] = {}
            for k, v in p.items():
                if v is None or v == "":
                    continue
                if isinstance(allowed_q, list) and allowed_q and k not in allowed_q:
                    continue
                if isinstance(v, (str, int, float, bool)):
                    q_pairs[str(k)] = str(v)
            if q_pairs:
                target_url = target_url + "?" + urllib.parse.urlencode(q_pairs)
        else:
            body_bytes = json.dumps(p, ensure_ascii=False).encode("utf-8")

        timeout = int((ep or {}).get("timeoutSeconds") or backend_cfg.get("timeoutSeconds") or 25)
        req = urllib.request.Request(target_url, data=body_bytes, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=max(3, min(120, timeout))) as resp:
            raw_text = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw_text) if raw_text.strip() else {}
        if isinstance(parsed, dict):
            parsed.setdefault("_bridgeMode", "live_http")
            parsed.setdefault("_serviceRef", service_ref)
        return {"ok": True, "bridgeMode": "live_http", "result": parsed}
    except Exception as exc:
        if not private and allow_fallback and fb_code:
            return _run_fallback(f"外部服务 {service_ref} 暂不可达（{exc}），已自动切换仿真降级")
        return {"ok": False, "error": f"桥接调用 {service_ref} ({method} {raw_path}) 失败：{exc}"}


def load_example_plugin_packs() -> list[dict[str, Any]]:
    """Load pure neutral core starter `.cdblock.json` packs from extensions/."""
    packs: list[dict[str, Any]] = []
    if not CORE_SAMPLES_DIR.is_dir():
        return packs
    for f in sorted(CORE_SAMPLES_DIR.glob("core-*.cdblock.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("id"):
                packs.append(data)
        except Exception:
            continue
    return packs


def load_example_bundles() -> list[dict[str, Any]]:
    """Load optional local bundles if present (empty in pure core distribution)."""
    bundles: list[dict[str, Any]] = []
    if not BUNDLES_DIR.is_dir():
        return bundles
    for f in sorted(BUNDLES_DIR.glob("core-*.cdbundle.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("id"):
                bundles.append(data)
        except Exception:
            continue
    return bundles
