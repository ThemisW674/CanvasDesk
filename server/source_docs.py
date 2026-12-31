"""Local reference files and reviewed mappings. No file paths or model output are executed."""
import base64
import binascii
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from . import connectors
from .db import utc_now_iso
from .pack_services import read_docx_text


TEXT = {".txt", ".md", ".markdown", ".csv", ".json", ".yaml", ".yml"}
URL = re.compile(r"(?i)https?://[^\s<>\"'，。；、）]+")
SENSITIVE = re.compile(r"(?i)(?:\b(?:password|passwd|secret|api[-_ ]?key|access[-_ ]?token|token|authorization|cookie|credential|private[-_ ]?key)\b|密码|密钥|令牌|凭据|口令)\s*['\"]?\s*[:=：]\s*\S|-----BEGIN [\w ]*PRIVATE KEY")


def sensitive(line):
    return SENSITIVE.search(line) or connectors.SECRET.search(line)


def reviewed_text(text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 24000:
        raise ValueError("请将发送的文档摘录控制在 1 至 24000 字。")
    if not text.replace("〔链接已省略〕","").replace("〔已移除认证信息〕","").strip():
        raise ValueError("请补充返回字段说明或上传接口文档，网址不会自动访问。")
    if "://" in text or any(sensitive(line) for line in text.splitlines()):
        raise ValueError("请移除文档摘录中的网址、凭据和认证示例。")
    return text.strip()


def extract(data):
    files = data.get("files", [])
    note = data.get("note", "")
    if not isinstance(note, str) or len(note) > 4000 or not isinstance(files, list) or len(files) > 4:
        raise ValueError("最多 4 个附件，补充说明限 4000 字。")
    texts = [note.strip()]
    clean = []
    total = 0
    names = set()
    for file in files:
        if not isinstance(file, dict):
            raise ValueError("附件格式错误。")
        name, encoded = file.get("name"), file.get("content")
        if (not isinstance(name, str) or not re.fullmatch(r"[^\\/:*?\"<>|\x00-\x1f]{1,128}", name)
                or name.casefold() in names or not isinstance(encoded, str)):
            raise ValueError("附件名无效或重复，请先移除旧附件。")
        names.add(name.casefold())
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("附件编码错误。") from None
        total += len(raw)
        if not raw or len(raw) > 2*1024*1024 or total > 4*1024*1024:
            raise ValueError("附件不能为空，单个上限 2 MB，合计上限 4 MB。")
        ext = Path(name).suffix.lower()
        if ext == ".docx":
            result = read_docx_text(encoded)
            if not result["ok"]:
                raise ValueError(result["error"])
            body = result["text"]
        elif ext in TEXT:
            try:
                body = raw.decode("utf-8-sig")
            except UnicodeError:
                raise ValueError("文本文件请使用 UTF-8 编码。") from None
            if "\x00" in body or not body.strip():
                raise ValueError("附件中没有可用文本。")
        else:
            raise ValueError("支持 TXT、Markdown、JSON、YAML、CSV 和 DOCX。请将其他文档转为文本。")
        texts.append(body)
        clean.append(dict(name=name, content=encoded))
    return dict(files=clean, note=note), "\n\n".join(texts).strip()


def review(data):
    _, text = extract(data)
    # Redact before displaying the editable outbound excerpt. Never fetch a documentation URL.
    lines = []
    for line in text.splitlines():
        if "PRIVATE KEY" in line.upper():
            raise ValueError("文档包含疑似私钥，请先在本机清理。")
        lines.append("〔已移除认证信息〕" if sensitive(line) else URL.sub("〔链接已省略〕", line))
    reviewed = "\n".join(lines)
    candidates = []
    for url in URL.findall(text):
        url = url.rstrip(").,;]")
        try:
            connectors.check_endpoint(url, "Authorization")
        except ValueError:
            continue
        if url not in candidates and not re.search(r"(?i)/mcp(?:/|$|\?)|/sse(?:/|$|\?)", url):
            candidates.append(url)
        if len(candidates) == 5:
            break
    return dict(excerpt=reviewed[:24000], truncated=len(reviewed)>24000, candidates=candidates)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS source_documents (
        scope TEXT NOT NULL, aid TEXT NOT NULL, revision INTEGER NOT NULL, files TEXT NOT NULL,
        updated TEXT NOT NULL, basis TEXT, mapping TEXT, records TEXT,
        PRIMARY KEY(scope,aid))""")
    db.execute("""CREATE TABLE IF NOT EXISTS source_document_events (
        scope TEXT, aid TEXT, revision INTEGER, actor TEXT, event TEXT, created TEXT)""")


def snapshot(db, pid, version, definitions):
    for rec in definitions:
        db.execute("""INSERT INTO source_documents (scope,aid,revision,files,updated)
            SELECT ?,aid,revision,files,updated FROM source_documents WHERE scope=? AND aid=?""",
            (f"{pid}/v{version}", pid, rec["id"]))


def export(db, scope):
    return {aid: json.loads(payload) for aid,payload in db.execute(
        "SELECT aid, files FROM source_documents WHERE scope=?", (scope,))}


def install(path, release, bundle):
    """Original files are seeded once. Later updates preserve the operator's changes, including removals."""
    with closing(sqlite3.connect(path)) as db, db:
        initialize(db)
        if not release.get("sourceDocuments"):
            return
        data = json.loads((bundle/"connector-documents.json").read_text(encoding="utf-8"))
        allowed = {item["id"] for item in release.get("connectors") or []}
        for aid, payload in data.items():
            if aid not in allowed:
                raise ValueError("文档与运行包接入器不匹配。")
            files, _ = extract(payload)
            db.execute("INSERT OR IGNORE INTO source_documents (scope,aid,revision,files,updated) VALUES (?,?,1,?,?)",
                       (release["id"], aid, json.dumps(files), utc_now_iso()))


def local_mapping(location, rec):
    path, scope = location
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT mapping,records,updated,revision FROM source_documents WHERE scope=? AND aid=? AND basis=?",
                         (scope, rec["id"], connectors.fingerprint(rec))).fetchone()
    if row:
        return dict(rec, adapterCode=row[0], localRows=json.loads(row[1]), localUpdated=row[2], localRevision=row[3])
    return rec


def route(location, store, action, data, actor, released):
    from . import model_client
    if action == "extract":
        return review(data)
    if action == "suggest":
        return model_client.suggest_source(store, data)
    aid = data.get("id")
    if not isinstance(aid, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{2,48}", aid):
        raise ValueError("请选择接入器。")
    path, scope = location
    rec = store.get_connector_adapter_secret(aid)
    if not rec:
        raise ValueError("接入器不存在，请重新打开。")
    mapped = rec["adapterKind"] == "mapped"
    if action == "preview":
        if not mapped and data.get("fetch") is True:
            raise ValueError("Python 接入器的文档预览仅允许粘贴响应。")
        raw = data.get("rawText")
        if data.get("fetch") is True:
            if rec.get("credentialEnv") and not rec["secretToken"]:
                raise ValueError("请先在运行环境设置接入器凭据。")
            raw = connectors.fetch(rec["endpointUrl"],rec["authHeader"],rec["secretToken"])
        return dict(rawText=raw,rows=connectors.parse(data.get("plan"),raw))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN" if action=="open" else "BEGIN IMMEDIATE")
        saved = db.execute("""SELECT revision,files,updated FROM source_documents
                            WHERE scope=? AND aid=?""",(scope,aid)).fetchone()
        rev, payload, updated = saved or (0, '{"files":[],"note":""}', "")
        if action == "open":
            return dict(**json.loads(payload), revision=rev, updated=updated, released=released,
                        name=rec["name"], version=rec["version"], mapped=mapped,
                        plan=json.loads(rec["adapterCode"]) if mapped else None,
                        local="localRows" in rec, hasEndpoint=bool(rec["endpointUrl"]),
                        channels=model_client.channels(store))
        if data.get("confirmed") is not True or data.get("revision") != rev or data.get("version") != rec["version"]:
            raise ValueError("请确认保存。若文档或接入器版本已变化，请重新打开。")
        now = utc_now_iso()
        if action == "save":
            files,_ = extract(data)
            db.execute("""INSERT INTO source_documents (scope,aid,revision,files,updated) VALUES (?,?,?,?,?)
                          ON CONFLICT(scope,aid) DO UPDATE SET revision=excluded.revision,
                          files=excluded.files,updated=excluded.updated""",
                       (scope,aid,rev+1,json.dumps(files),now))
        elif action in ("apply","restore") and released and mapped and saved:
            digest = code = rows = None
            if action == "apply":
                plan = connectors.validate(data.get("plan"))
                rows = connectors.parse(plan,data.get("rawText"))
                digest = connectors.fingerprint(store.published_definition(aid))
                code = json.dumps(plan, ensure_ascii=False, sort_keys=True)
                rows = json.dumps(rows,ensure_ascii=False)
            db.execute("""UPDATE source_documents SET revision=?, updated=?, basis=?, mapping=?, records=?
                          WHERE scope=? AND aid=?""",(rev+1,now,digest,code,rows,scope,aid))
        else:
            raise ValueError("请先保存接口文档。仅发布版的字段映射可在本地应用或恢复。")
        db.execute("INSERT INTO source_document_events VALUES (?,?,?,?,?,?)",(scope,aid,rev+1,actor,action,now))
        return dict(ok=True,revision=rev+1,updated=now)
