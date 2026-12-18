"""
CanvasDesk Core Generic Capability Services (100% Domain-Agnostic · Zero External Deps)
---------------------------------------------------------------------------------------
Pure generic backend primitives exposed to AST-sandboxed Universal Code Blocks,
Universal Data Connectors, and Capability Packs via `ctx`:
  1. Pure-stdlib OpenXML Word `.docx` Generator + `{{field}}` / `MERGEFIELD` Template Merge Engine
  2. Controlled HTTP/JSON Fetch Primitive (`safe_http_fetch`) for programmable data connectors
  3. Generic Extensible Records & Programmable Connector Execution Engine
"""

from __future__ import annotations

import base64
import html
import io
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from typing import Any
from xml.sax.saxutils import escape as xml_escape

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_PREFIX = f"{{{WORD_NS}}}"
WORD_PART_RE = re.compile(r"^word/(?:document|header\d+|footer\d+|footnotes|endnotes)\.xml$")
PLACEHOLDER_RE = re.compile(r"{{\s*(\?)?\s*([^{}]+?)\s*}}")
MERGEFIELD_RE = re.compile(r"MERGEFIELD\s+(?:\"([^\"]+)\"|([^\s\\]+))", re.IGNORECASE)
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_TEMPLATE_BYTES = 15 * 1024 * 1024


def _now_date() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")


def _now_ts() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


# =============================================================================
# 1. Pure-Stdlib OpenXML Word (.docx) Generator & Template Merge Engine
# =============================================================================
_CONTENT_TYPES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""

_ROOT_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

_DOC_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr>
        <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei"/>
        <w:sz w:val="21"/>
        <w:color w:val="0F172A"/>
      </w:rPr>
    </w:rPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:pPr><w:spacing w:after="100" w:line="276" w:lineRule="auto"/></w:pPr>
  </w:style>
</w:styles>"""


def _w_p(
    text: str,
    *,
    bold: bool = False,
    size_half_pt: int = 21,
    color: str = "0F172A",
    align: str = "left",
    space_before: int = 0,
    space_after: int = 100,
    bottom_border: str = "",
) -> str:
    ppr_parts = [f'<w:spacing w:before="{space_before}" w:after="{space_after}" w:line="276" w:lineRule="auto"/>']
    if align in {"center", "right", "both"}:
        ppr_parts.append(f'<w:jc w:val="{align}"/>')
    if bottom_border:
        ppr_parts.append(f'<w:pBdr><w:bottom w:val="single" w:sz="12" w:space="4" w:color="{bottom_border}"/></w:pBdr>')
    b_tag = "<w:b/>" if bold else ""
    safe_txt = xml_escape(str(text or ""))
    return (
        f'<w:p><w:pPr>{"".join(ppr_parts)}</w:pPr>'
        f'<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei"/>'
        f'{b_tag}<w:color w:val="{color}"/><w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/></w:rPr>'
        f'<w:t xml:space="preserve">{safe_txt}</w:t></w:r></w:p>'
    )


def _w_table(headers: list[str], rows: list[list[Any]]) -> str:
    cols = max(1, len(headers))
    col_w = int(9200 / cols)
    grid = "".join(f'<w:gridCol w:w="{col_w}"/>' for _ in range(cols))
    borders = (
        '<w:tblBorders>'
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
        '<w:bottom w:val="single" w:sz="8" w:space="0" w:color="1D4ED8"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        '<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        '</w:tblBorders>'
    )
    cell_mar = (
        '<w:tblCellMar><w:top w:w="80" w:type="dxa"/><w:bottom w:w="80" w:type="dxa"/>'
        '<w:left w:w="110" w:type="dxa"/><w:right w:w="110" w:type="dxa"/></w:tblCellMar>'
    )

    def make_row(vals: list[Any], is_head: bool, alt: bool) -> str:
        fill = "1D4ED8" if is_head else ("F8FAFC" if alt else "FFFFFF")
        fg = "FFFFFF" if is_head else "0F172A"
        cells: list[str] = []
        for idx in range(cols):
            val = vals[idx] if idx < len(vals) else ""
            cells.append(
                f'<w:tc><w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/>'
                f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/></w:tcPr>'
                + _w_p(str(val), bold=is_head, size_half_pt=19, color=fg, space_before=0, space_after=0)
                + "</w:tc>"
            )
        return f"<w:tr>{''.join(cells)}</w:tr>"

    tr_list = [make_row(headers, True, False)]
    for i, r in enumerate(rows):
        tr_list.append(make_row(r, False, i % 2 == 1))

    return (
        '<w:tbl><w:tblPr><w:tblW w:w="9200" w:type="dxa"/>'
        + borders
        + cell_mar
        + f"</w:tblPr><w:tblGrid>{grid}</w:tblGrid>{''.join(tr_list)}</w:tbl>"
    )


def build_docx_bytes(
    *,
    title: str,
    subtitle: str = "",
    meta_pairs: list[tuple[str, str]] | None = None,
    sections: list[dict[str, Any]] | None = None,
    table_headers: list[str] | None = None,
    table_rows: list[list[Any]] | None = None,
) -> bytes:
    """Build a genuine, standards-compliant OpenXML `.docx` document using Python stdlib only."""
    body_xml: list[str] = []
    body_xml.append(_w_p(title, bold=True, size_half_pt=32, color="1E3A8A", align="left", space_after=80, bottom_border="1D4ED8"))
    if subtitle:
        body_xml.append(_w_p(subtitle, size_half_pt=20, color="475569", space_after=140))

    if meta_pairs:
        body_xml.append(_w_table(["属性项", "内容"], [[k, v] for k, v in meta_pairs]))
        body_xml.append(_w_p("", space_after=80))

    for sec in sections or []:
        heading = str(sec.get("heading") or "").strip()
        if heading:
            body_xml.append(_w_p(heading, bold=True, size_half_pt=24, color="1D4ED8", space_before=140, space_after=60))
        for para in sec.get("paragraphs") or []:
            body_xml.append(_w_p(str(para), size_half_pt=21, color="0F172A", space_after=70))

    if table_headers and table_rows is not None:
        body_xml.append(_w_p("数据明细清单", bold=True, size_half_pt=24, color="1D4ED8", space_before=140, space_after=60))
        body_xml.append(_w_table(table_headers, table_rows))

    body_xml.append(_w_p(f"生成自 CanvasDesk 通用文档引擎 · {_now_ts()}", size_half_pt=17, color="64748B", align="right", space_before=180, space_after=0))
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body_xml)}"
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr>'
        "</w:body></w:document>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_XML.encode("utf-8"))
        zf.writestr("_rels/.rels", _ROOT_RELS_XML.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS_XML.encode("utf-8"))
        zf.writestr("word/styles.xml", _STYLES_XML.encode("utf-8"))
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


def inspect_docx_template_fields(docx_bytes: bytes) -> list[str]:
    """Discover `{{ field }}` and Word `MERGEFIELD` placeholders in any uploaded `.docx` template."""
    if len(docx_bytes) > MAX_TEMPLATE_BYTES:
        raise ValueError("Word 模板体积超过 15MB 限制")
    fields: list[str] = []
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        for name in zf.namelist():
            if not WORD_PART_RE.match(name):
                continue
            root = ET.fromstring(zf.read(name))
            for instr in root.iter(f"{W_PREFIX}instrText"):
                m = MERGEFIELD_RE.search(instr.text or "")
                if m:
                    fname = (m.group(1) or m.group(2) or "").strip()
                    if fname and fname not in fields:
                        fields.append(fname)
            for p in root.iter(f"{W_PREFIX}p"):
                full_text = "".join(t.text or "" for t in p.iter(f"{W_PREFIX}t"))
                for m in PLACEHOLDER_RE.finditer(full_text):
                    fname = m.group(2).strip()
                    if fname and fname not in fields:
                        fields.append(fname)
    return fields


def render_docx_template_bytes(docx_bytes: bytes, values: dict[str, Any]) -> tuple[bytes, list[str], list[str]]:
    """Replace `{{ field }}` and Word `MERGEFIELD` placeholders inside `.docx` XML runs in-place."""
    if len(docx_bytes) > MAX_TEMPLATE_BYTES:
        raise ValueError("Word 模板体积超过 15MB 限制")
    repl_map = {str(k).strip(): "" if v is None else str(v) for k, v in (values or {}).items()}
    replaced: list[str] = []
    unresolved: list[str] = []
    ET.register_namespace("w", WORD_NS)

    out_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zin, zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            raw = zin.read(info.filename)
            if not WORD_PART_RE.match(info.filename):
                zout.writestr(info, raw)
                continue
            root = ET.fromstring(raw)
            for p in root.iter(f"{W_PREFIX}p"):
                t_nodes = list(p.iter(f"{W_PREFIX}t"))
                if not t_nodes:
                    continue
                joined = "".join(t.text or "" for t in t_nodes)
                if "{{" in joined and "}}" in joined:
                    def _sub(match: re.Match[str]) -> str:
                        key = match.group(2).strip()
                        if key in repl_map:
                            if key not in replaced:
                                replaced.append(key)
                            return repl_map[key]
                        if key not in unresolved:
                            unresolved.append(key)
                        return match.group(0)

                    new_text = PLACEHOLDER_RE.sub(_sub, joined)
                    if new_text != joined:
                        t_nodes[0].text = new_text
                        t_nodes[0].set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                        for extra in t_nodes[1:]:
                            extra.text = ""

                instr_nodes = list(p.iter(f"{W_PREFIX}instrText"))
                for instr in instr_nodes:
                    m = MERGEFIELD_RE.search(instr.text or "")
                    if m:
                        fname = (m.group(1) or m.group(2) or "").strip()
                        if fname in repl_map:
                            if fname not in replaced:
                                replaced.append(fname)
                            for tn in t_nodes:
                                txt = tn.text or ""
                                if fname in txt or "«" in txt:
                                    tn.text = repl_map[fname]
                                    break
                        elif fname and fname not in unresolved:
                            unresolved.append(fname)

            xml_out = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            zout.writestr(info, xml_out)
    return out_buf.getvalue(), replaced, unresolved


def generic_docx_generate_service(store: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Generate a generic Word `.docx` summary report from ANY CanvasDesk datasource."""
    p = payload or {}
    ds_id = str(p.get("dataSourceId") or "ds_projects").strip()
    ds = store.query_datasource(ds_id)
    rows = ds.get("rows") or []
    cols = (ds.get("columns") or [])[:7]
    selected_ids = p.get("selectedIds") if isinstance(p.get("selectedIds"), list) else []
    picked = [r for r in rows if r.get("id") in set(selected_ids)] if selected_ids else rows[:12]
    if not picked:
        picked = rows[:12]

    title = str(p.get("title") or f"{ds.get('name', ds_id).split('（')[0]} · 汇总报告（{_now_date()}）").strip()
    subtitle = str(p.get("subtitle") or f"数据源：{ds_id} · 共纳入 {len(picked)} 条记录 · 生成于 {_now_ts()}").strip()
    remark = str(p.get("remark") or "本报告由 CanvasDesk 通用 OpenXML 文档引擎自动生成。").strip()

    headers = [str(c.get("label") or c.get("key") or "") for c in cols] or ["ID", "名称"]
    keys = [str(c.get("key") or "") for c in cols] or ["id", "name"]
    tbl_rows = [[r.get(k, "") for k in keys] for r in picked]
    meta = [("报告日期", _now_date()), ("绑定数据源", ds_id), ("导出记录数", f"{len(picked)} 条")]
    sections = [{"heading": "一、摘要说明", "paragraphs": [remark]}]

    docx_bytes = build_docx_bytes(
        title=title,
        subtitle=subtitle,
        meta_pairs=meta,
        sections=sections,
        table_headers=headers,
        table_rows=tbl_rows,
    )
    th_html = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    tr_html = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in tbl_rows[:10])
    preview_html = (
        f"<div class='wd-doc'><h3>{html.escape(title)}</h3>"
        f"<div class='wd-sub'>{html.escape(subtitle)}</div>"
        f"<p>{html.escape(remark)}</p>"
        f"<table class='wd-grid'><thead><tr>{th_html}</tr></thead><tbody>{tr_html}</tbody></table></div>"
    )
    fname = str(p.get("filename") or f"CanvasDesk报告_{_now_date()}.docx")
    if not fname.lower().endswith(".docx"):
        fname += ".docx"
    return {
        "filename": fname,
        "mime": DOCX_MIME,
        "sizeBytes": len(docx_bytes),
        "base64": base64.b64encode(docx_bytes).decode("ascii"),
        "previewHtml": preview_html,
        "stats": {"rowCount": len(tbl_rows), "dataSourceId": ds_id},
    }


def docx_inspect_template_service(payload: dict[str, Any]) -> dict[str, Any]:
    raw_b64 = str((payload or {}).get("templateBase64") or "").strip()
    if not raw_b64:
        raise ValueError("缺少 Word 模板 base64 内容")
    docx_bytes = base64.b64decode(raw_b64)
    fields = inspect_docx_template_fields(docx_bytes)
    return {"fields": fields, "count": len(fields)}


def docx_render_template_service(payload: dict[str, Any]) -> dict[str, Any]:
    p = payload or {}
    raw_b64 = str(p.get("templateBase64") or "").strip()
    if not raw_b64:
        raise ValueError("缺少 Word 模板 base64 内容")
    values = p.get("values") if isinstance(p.get("values"), dict) else {}
    docx_bytes = base64.b64decode(raw_b64)
    out_bytes, replaced, unresolved = render_docx_template_bytes(docx_bytes, values)
    fname = str(p.get("filename") or f"套打输出_{_now_date()}.docx")
    if not fname.lower().endswith(".docx"):
        fname += ".docx"
    return {
        "filename": fname,
        "mime": DOCX_MIME,
        "sizeBytes": len(out_bytes),
        "base64": base64.b64encode(out_bytes).decode("ascii"),
        "replacedFields": replaced,
        "unresolvedFields": unresolved,
    }


# =============================================================================
# 2. Controlled Generic HTTP Fetch Primitive (for Programmable Data Connectors)
# =============================================================================
def safe_http_fetch(
    *,
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: Any = None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Controlled HTTP/JSON fetch exposed to AST-validated connector adapters."""
    target = str(url or "").strip()
    if not target.startswith(("http://", "https://")):
        raise ValueError("仅允许 http:// 或 https:// 接口地址")
    m = str(method or "GET").strip().upper()
    if m not in {"GET", "POST", "PUT"}:
        raise ValueError(f"受控连接器仅允许 GET / POST / PUT，禁止 {m}")
    hdrs = {"Accept": "application/json", "User-Agent": "CanvasDesk-Connector/1.0"}
    if isinstance(headers, dict):
        for k, v in headers.items():
            ks = str(k).strip()
            if ks and "\r" not in ks and "\n" not in ks:
                hdrs[ks] = str(v)
    data_bytes = None
    if body is not None and m in {"POST", "PUT"}:
        if isinstance(body, (dict, list)):
            hdrs.setdefault("Content-Type", "application/json")
            data_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
        else:
            data_bytes = str(body).encode("utf-8")
    req = urllib.request.Request(target, data=data_bytes, headers=hdrs, method=m)
    from .connectors import NoRedirect
    with urllib.request.build_opener(NoRedirect).open(req, timeout=max(3, min(60, int(timeout)))) as resp:
        status = resp.status
        raw_text = resp.read(4 * 1024 * 1024).decode("utf-8-sig", errors="replace")
    try:
        parsed: Any = json.loads(raw_text)
    except json.JSONDecodeError:
        parsed = raw_text
    return {"status": status, "data": parsed, "text": raw_text[:65536]}


def read_docx_text(encoded: str) -> dict[str, Any]:
    """Extract main document paragraphs and table cells in order. No external references."""
    try:
        if not encoded or len(encoded) > 12 * 1024 * 1024:
            raise ValueError()
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(encoded, validate=True))) as doc:
            part = doc.getinfo("word/document.xml")
            if part.file_size > 8 * 1024 * 1024:
                raise ValueError()
            raw = doc.read(part).decode("utf-8-sig")
            if "<!DOCTYPE" in raw.upper() or "<!ENTITY" in raw.upper():
                raise ValueError()
            root = ET.fromstring(raw)
    except (ValueError, OSError, KeyError, zipfile.BadZipFile, ET.ParseError, RuntimeError, NotImplementedError):
        return {"ok": False, "error": "无法读取 DOCX，请使用未加密的 Word 文档，正文 XML 限 8 MB。"}

    def content(node):
        parts = []
        for part in node.iter():
            tag = part.tag.split("}")[-1]
            if tag in ("tab", "br", "cr"):
                parts.append(" ")
            elif tag == "t":
                parts.append(part.text or "")
        return "".join(parts).strip()

    lines = []
    body = root.find("{*}body")
    if body is None:
        return {"ok": False, "error": "DOCX 中缺少正文。"}
    for element in body:
        if element.tag.endswith("}tbl"):
            for row in element.findall("{*}tr"):
                cells = [content(cell) for cell in row.findall("{*}tc")]
                if not any(cells):
                    continue
                if len(cells) == 2:
                    cells[0] = cells[0].rstrip("：:")
                lines.append(("：" if len(cells) == 2 else "\t").join(cells))
        else:
            lines.extend(filter(None, (content(p) for p in element.iter() if p.tag.endswith("}p"))))
    text = "\n".join(lines).strip()
    if not text:
        return {"ok": False, "error": "没有可读取的正文，扫描件需先做 OCR。"}
    if len(text) > 16000:
        return {"ok": False, "error": "正文超过 16000 字，请分段粘贴处理。"}
    return {"ok": True, "text": text, "paragraphs": len(lines)}
