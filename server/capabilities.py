"""
CanvasDesk Core Generic Structured Entity Extractor (100% Domain-Agnostic)
--------------------------------------------------------------------------
Extracts structured project/task/metric fields from unstructured notices,
emails, or briefs using either a configured OpenAI-compatible AI gateway or
the built-in zero-dependency generic Chinese/English rule engine.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from .ai_gateway import _strip_code_fence, call_chat_completion
from .db import VALID_CATEGORIES, VALID_STATUSES, VALID_TEAMS

REQUIRED_PROJECT_FIELDS = ["name", "org", "budget", "actual", "metric"]


def heuristic_extract_project(raw_text: str) -> dict[str, Any]:
    """Generic project/brief structured field extractor (zero industry hardcoding)."""
    text = str(raw_text or "").strip()
    fields: dict[str, Any] = {}
    evidence: dict[str, str] = {}

    m_name = re.search(r"(?:项目名称|项目简称|任务名称|标题|名称)\s*[:：]\s*([^\n，,。；;]{3,36})", text)
    if m_name:
        fields["name"] = m_name.group(1).strip()
        evidence["name"] = m_name.group(0).strip()

    m_org = re.search(r"(?:负责主体|合作主体|主体名称|部门|主体)\s*[:：]\s*([^\n，,。；;]{3,40})", text)
    if not m_org:
        m_org = re.search(r"([\u4e00-\u9fa5]{2,20}(?:集团|中心|公司|实验室|研究院|事业部|团队))", text)
    if m_org:
        fields["org"] = m_org.group(1).strip()
        evidence["org"] = m_org.group(0).strip()

    m_budget = re.search(r"(?:计划规模|总预算|预算|计划额)\s*[:：约]?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:万|亿)?", text)
    if m_budget:
        fields["budget"] = round(float(m_budget.group(1)), 2)
        evidence["budget"] = m_budget.group(0).strip()

    m_actual = re.search(r"(?:已落地|实际投入|完成额|落地规模)\s*[:：约]?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:万|亿)?", text)
    if m_actual:
        fields["actual"] = round(float(m_actual.group(1)), 2)
        evidence["actual"] = m_actual.group(0).strip()

    m_metric = re.search(r"(?:达成指数|综合指数|目标率|指标值)\s*[:：约]?\s*([0-9]+(?:\.[0-9]+)?)\s*%", text)
    if not m_metric:
        m_metric = re.search(r"\b([1-9][0-9]?(?:\.[0-9]{1,2})?)\s*%", text)
    if m_metric:
        fields["metric"] = round(float(m_metric.group(1)), 2)
        evidence["metric"] = m_metric.group(0).strip()

    m_cyc = re.search(r"\b(Q[1-4])\b", text, re.IGNORECASE)
    fields["cycle"] = m_cyc.group(1).upper() if m_cyc else "Q3"
    if m_cyc:
        evidence["cycle"] = m_cyc.group(0)

    m_grd = re.search(r"\b(A\+|A|B\+)\b", text)
    fields["grade"] = m_grd.group(1) if m_grd else "A+"
    if m_grd:
        evidence["grade"] = m_grd.group(0)

    fields["category"] = next((c for c in VALID_CATEGORIES if c in text), VALID_CATEGORIES[0])
    if fields["category"] in text:
        evidence["category"] = fields["category"]

    fields["team"] = next((t for t in VALID_TEAMS if t in text), VALID_TEAMS[0])
    if fields["team"] in text:
        evidence["team"] = fields["team"]

    fields["status"] = next((s for s in VALID_STATUSES if s in text), VALID_STATUSES[0])
    if fields["status"] in text:
        evidence["status"] = fields["status"]

    m_iso = re.search(r"(?:目标日期|截止日|日期)?\s*[:：]?\s*(202\d[-/.]\d{1,2}[-/.]\d{1,2})", text)
    m_cn = re.search(r"(202\d)年(\d{1,2})月(\d{1,2})日", text)
    if m_iso:
        parts = re.split(r"[-/.]", m_iso.group(1))
        fields["dueDate"] = f"{parts[0]}-{int(parts[1]):02d}-{int(parts[2]):02d}"
        evidence["dueDate"] = m_iso.group(0).strip()
    elif m_cn:
        fields["dueDate"] = f"{m_cn.group(1)}-{int(m_cn.group(2)):02d}-{int(m_cn.group(3)):02d}"
        evidence["dueDate"] = m_cn.group(0).strip()
    else:
        fields["dueDate"] = "2026-12-28"

    missing = [k for k in REQUIRED_PROJECT_FIELDS if fields.get(k) in (None, "")]
    hit_cnt = len(REQUIRED_PROJECT_FIELDS) - len(missing)
    return {
        "ok": True,
        "mode": "rule_engine",
        "fields": fields,
        "evidence": evidence,
        "missingRequired": missing,
        "confidence": round(0.55 + 0.085 * hit_cnt, 2) if hit_cnt > 0 else 0.2,
        "message": (
            f"通用规则引擎识别完成：命中 {hit_cnt}/{len(REQUIRED_PROJECT_FIELDS)} 项核心字段"
            + (f"（待补齐：{', '.join(missing)}）" if missing else "，请核对后一键入库")
        ),
    }


def extract_structured_entity(
    *,
    raw_text: str,
    ai_cfg: dict[str, Any] | None = None,
    prompt_hint: str = "",
    prefer_ai: bool = True,
) -> dict[str, Any]:
    text = str(raw_text or "").strip()
    if not text:
        return {"ok": False, "error": "请先粘贴或导入待识别的文本内容"}
    if len(text) > 16000:
        return {"ok": False, "error": "超过 16000 字，请分段处理。"}

    fallback = heuristic_extract_project(text)
    if not prefer_ai or not ai_cfg or not ai_cfg.get("baseUrl") or not ai_cfg.get("model"):
        return fallback

    sys_prompt = (
        "You are a structured information extractor. Extract fields into a single JSON object with keys: "
        '{"fields": {"name": str, "org": str, "budget": number, "actual": number, "metric": number, '
        '"cycle": "Q1"|"Q2"|"Q3"|"Q4", "grade": "A+"|"A"|"B+", "category": str, "team": str, "status": str, "dueDate": "YYYY-MM-DD"}, '
        '"evidence": {<field>: "<short quote>"}}. Return ONLY raw JSON.'
    )
    if prompt_hint:
        sys_prompt += f"\nHint: {prompt_hint[:300]}"
    try:
        res = call_chat_completion(
            base_url=str(ai_cfg["baseUrl"]),
            api_key=str(ai_cfg.get("apiKey") or ""),
            model=str(ai_cfg["model"]),
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": text}],
            temperature=0.1,
            timeout=35,
        )
        parsed = json.loads(_strip_code_fence(res["content"]))
        ai_fields = parsed.get("fields") if isinstance(parsed, dict) and isinstance(parsed.get("fields"), dict) else (parsed if isinstance(parsed, dict) else {})
        merged = dict(fallback["fields"])
        ev = dict(fallback["evidence"])
        accepted = set()
        for k, v in ai_fields.items():
            if k not in merged and k not in REQUIRED_PROJECT_FIELDS:
                continue
            if type(v) not in (int, float, str) or not str(v).strip() or len(str(v)) > 250:
                continue
            if k in {"budget", "actual", "metric"}:
                v = float(v)
                if not math.isfinite(v):
                    raise ValueError("模型返回非有限数值")
            if v != merged.get(k):
                ev.pop(k, None)
            merged[k] = v
            accepted.add(k)
        if not accepted.intersection(REQUIRED_PROJECT_FIELDS):
            raise ValueError("模型没有返回可识别的项目字段")
        if isinstance(parsed.get("evidence"), dict):
            for k, v in parsed["evidence"].items():
                if k in accepted and isinstance(v, str) and v and v in text:
                    ev[str(k)] = str(v)[:80]
        missing = [k for k in REQUIRED_PROJECT_FIELDS if merged.get(k) in (None, "")]
        return {"ok": True, "mode": "ai", "model": res["model"], "latencyMs": res["latencyMs"], "fields": merged, "evidence": ev, "missingRequired": missing, "confidence": 0.92 if not missing else 0.78, "message": f"AI 模型（{res['model']}）识别完成"}
    except Exception as exc:
        fallback["aiFallbackReason"] = str(exc)
        return fallback
