"""Shared connector definitions and the non-executable JSON/CSV mapping format."""
import csv
import hashlib
import io
import json
import math
import re
import urllib.parse
import urllib.request


DEFINITION = ("id", "name", "version", "adapterKind", "sourceId", "endpointUrl",
              "authHeader", "targetNamespace", "adapterCode")
PREFIX = "ds_conn_"
LIMIT = 256 * 1024
SECRET = re.compile(r"(?i)\b(?:bearer\s+\S+|(?:access[_-]?token|token|password|api[_-]?key|secret|authorization|cookie)['\"]?\s*[:=]\s*['\"]?[^\s,'\"}]+|sk-[a-z0-9_-]{12,})")


def check_endpoint(url, header):
    if not re.fullmatch(r"[a-zA-Z][\w-]{0,63}", header, re.ASCII) or header.lower() in (
            "host", "connection", "content-length", "transfer-encoding"):
        raise ValueError("请使用合法的认证头，例如 Authorization 或 X-API-Key。")
    if not url:
        return
    parsed = urllib.parse.urlsplit(url)
    if (len(url) > 256 or parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.fragment or re.search(r"\s", url)
            or SECRET.search(urllib.parse.unquote(url))
            or any(re.search(r"(?i)key|token|password|signature|secret|^sig$|auth", key)
                   for key in urllib.parse.parse_qs(parsed.query))):
        raise ValueError("请输入不含账号、凭据或片段的 HTTP(S) 地址，最长 256 字。认证信息请单独填写。")


def definition(record):
    return {key: record[key] for key in DEFINITION}


def source_refs(config):
    """Only explicit bindings. Never infer business dependencies from code or sample values."""
    main = config.get("dataSourceId")
    if isinstance(main, str) and main:
        yield "", main
    more = config.get("sources")
    if isinstance(more, dict):
        for slot, source in more.items():
            if isinstance(source, str) and source:
                yield slot, source
    adapter = config.get("connectorId")
    if isinstance(adapter, str) and adapter and main != PREFIX + adapter:
        yield "adapter", PREFIX + adapter


def template_snapshot(store, pages):
    used = {src[len(PREFIX):] for page in pages.values() for block in page.get("blocks", [])
            for _, src in source_refs(block.get("config") or {}) if src.startswith(PREFIX)}
    result = []
    from . import contracts
    used.update(k[len(PREFIX):] for k in contracts.sources(store) if k.startswith(PREFIX))
    for rec in store.list_connector_adapters():
        if rec["id"] not in used:
            continue
        if rec["adapterKind"] != "mapped":
            raise ValueError("纯净模板不包含可执行接入器。请先将绑定改为字段映射，或使用配置版本。")
        plan = validate(json.loads(rec["adapterCode"]))
        # The recipient maps its own source names. Only the output contract survives.
        fields = [dict(f, source=f["key"]) for f in plan["fields"]]
        spec = dict(id=rec["id"], name=rec["name"], version=rec["version"], sourceId="local",
                    adapterKind="mapped", endpointUrl="", authHeader="Authorization", targetNamespace="default_sync",
                    adapterCode=json.dumps(dict(format="json", path="", fields=fields), ensure_ascii=False))
        if SECRET.search(json.dumps(spec, ensure_ascii=False)):
            raise ValueError("请先移除接入器字段或名称中的敏感信息。")
        result.append(spec)
        used.discard(rec["id"])
    if used:
        raise ValueError("存在失效的接入器绑定，请先在中台设计中检查。")
    return result


def snapshot(store, project):
    result = []
    for rec in store.list_connector_adapters():
        check_endpoint(rec["endpointUrl"], rec["authHeader"])
        spec = definition(rec)
        if SECRET.search(spec["adapterCode"]):
            raise ValueError(f"请先移除接入器 {spec['id']} 中的明文凭据，再发布。")
        if rec["hasSecret"]:
            # Scope to the project and definition, never to an editable URL.
            spec["credentialEnv"] = "CANVASDESK_CONNECTOR_" + project.upper() + "_" + fingerprint(spec)[:16].upper()
        result.append(spec)
    return result


def fingerprint(rec):
    return hashlib.sha256(json.dumps(definition(rec), sort_keys=True).encode()).hexdigest()


def validate(plan):
    if not isinstance(plan, dict) or set(plan) != {"format", "path", "fields"}:
        raise ValueError("映射只允许包含 format、path、fields。")
    fmt, path, fields = plan["format"], plan["path"], plan["fields"]
    if fmt not in ("json", "csv") or not isinstance(path, str) or len(path) > 120 or (
            path and (fmt == "csv" or not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", path))):
        raise ValueError("请选择 JSON 或 CSV。JSON 数组路径可填写 data.items，顶层数组留空。")
    if not isinstance(fields, list) or not 1 <= len(fields) <= 32:
        raise ValueError("请配置 1 至 32 个字段。")
    keys = {"id", "constructor", "prototype"}
    for f in fields:
        if (not isinstance(f, dict) or set(f) != {"source", "key", "label", "type"}
                or not all(isinstance(v, str) and 0 < len(v.strip()) <= 64 for v in f.values())
                or f["type"] not in ("text", "number")
                or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,39}", f["key"])
                or re.search(r"[<>\r\n]", f["source"] + f["label"])
                or f["key"] in keys):
            raise ValueError("请核对原字段、列名和类型。字段键用英文字母开头，不可重复或使用 id 等保留名。")
        keys.add(f["key"])
    return plan


def parse(plan, raw, *, allow_empty=False):
    validate(plan)
    if not isinstance(raw, str) or len(raw.encode()) > LIMIT:
        raise ValueError("单次数据上限 256 KB，请缩小范围。")
    try:
        raw = raw.lstrip("\ufeff")
        if plan["format"] == "json":
            data = json.loads(raw)
            if plan["path"]:
                for part in plan["path"].split("."):
                    data = data[part]
        else:
            reader = csv.DictReader(io.StringIO(raw), strict=True)
            headers = reader.fieldnames or []
            if len(set(headers)) != len(headers):
                raise ValueError("CSV 表头有重名字段。")
            data = list(reader)
    except (KeyError, TypeError, json.JSONDecodeError, csv.Error, RecursionError) as exc:
        raise ValueError("无法读取数据，请检查格式与数组路径。") from exc
    if not isinstance(data, list) or len(data)>300 or not data and not allow_empty:
        raise ValueError("每次需 1 至 300 条记录，未替换已保存的数据。")
    rows = []
    for index, item in enumerate(data, 1):
        row = dict(id=f"row_{index}")
        for f in plan["fields"]:
            source = f["source"]
            if not isinstance(item, dict) or source not in item or isinstance(item[source], (list, dict)):
                raise ValueError(f"第 {index} 行缺少「{source}」或内容为对象，请检查映射。")
            value = item[source]
            if value is None or value == "":
                value = None
            elif f["type"] == "number":
                try:
                    if isinstance(value, bool):
                        raise ValueError()
                    value = float(value)
                    if not math.isfinite(value):
                        raise ValueError()
                except (ValueError, OverflowError):
                    raise ValueError(f"第 {index} 行「{source}」无法转为数值。") from None
            else:
                value = str(value)
            row[f["key"]] = value
        rows.append(row)
    if len(json.dumps(rows, ensure_ascii=False).encode()) > 2 * LIMIT:
        raise ValueError("映射结果过大，请减少字段或记录。")
    return rows


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url, header, token):
    check_endpoint(url, header)
    if not url:
        raise ValueError("请填写接口地址或粘贴样例。")
    if re.search(r"[\r\n]", token):
        raise ValueError("认证值须为单行。")
    if token and not url.startswith("https://") and urllib.parse.urlsplit(url).hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("请使用 HTTPS 传输认证信息。")
    try:
        request = urllib.request.Request(url, headers={header: token} if token else {})
        with urllib.request.build_opener(NoRedirect).open(request, timeout=15) as response:
            raw = response.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("响应超过 256 KB，请缩小查询范围。")
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ValueError("读取失败，请检查地址、认证、编码及接口状态，暂不跟随跳转。") from exc
    if token and token in text:
        raise ValueError("响应包含认证信息，已阻止预览。")
    return text


def preview(store, req):
    plan = validate(req.get("plan"))
    raw = req.get("rawText")
    if req.get("fetch") is True:
        url = str(req.get("endpointUrl") or "").strip()
        header = str(req.get("authHeader") or "Authorization").strip()
        token = "" if req.get("clearSecret") else str(req.get("secretToken") or "").strip()
        current = store.get_connector_adapter_secret(str(req.get("id") or ""))
        if current and not token and not req.get("clearSecret"):
            if current["endpointUrl"] == url and current["authHeader"] == header:
                token = current["secretToken"]
        raw = fetch(url, header, token)
    return dict(ok=True, rawText=raw, rows=parse(plan, raw))


def local_status(rec):
    return dict(local=True, revision=rec["localRevision"], day="", batch="", updatedAt=rec["localUpdated"], warning="")


def table(store, rec):
    plan = validate(json.loads(rec["adapterCode"]))
    if "localRows" in rec:
        rows, updated, info = rec["localRows"], "本地映射 · " + rec["localUpdated"], local_status(rec)
    else:
        rows, updated, info = store.read_source_rows(fingerprint(rec), with_status=True)
    columns = [dict(key=f["key"], label=f["label"], type=f["type"], width=144, agg="none")
               for f in plan["fields"]]
    return dict(id=PREFIX + rec["id"], name=rec["name"], engine=store.engine, kind="connector",
                writable=False, version=rec["version"], referenceRow=None, defaultPinned={},
                sqlPreview=f"v{rec['version']} · {updated or '待导入'}", columns=columns,
                rows=rows, total=len(rows), updatedAt=updated, dataset=info)
