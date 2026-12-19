"""Build a reviewed, portable application ZIP without invoking the Docker daemon."""
import io
import json
import zipfile

from . import ledger
from .db import ROOT_DIR, EDITOR_ASSETS
from .host import ProjectError, check_server_blocks
from .runtime import CONFIG_TABLES, DATA_TABLES


def package(project, release, store, options, documents=None):
    if options.get("confirm") is not True:
        raise ProjectError("请确认版本、数据和内部组件范围。")
    if options.get("data") and release["mode"] == "link":
        raise ProjectError("共用原库的版本不导出原库记录。请发布数据副本后再导出。")
    check_server_blocks(json.loads(release["pages"]))
    internal = options.get("internal") is True
    manifest = dict(system=options.get("system",{}), protected=options.get("protected") is True, id=project["id"], name=project["name"], version=release["version"],
                    mode=release["mode"], engine=project["engine"], pages=release["pages"],
                    connectors=json.loads(release["connectors"]) if release.get("connectors") else None,
                    application=json.loads(release["application"]), internal=internal)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for filename in ("__init__.py", "policy.py", "access.py", "flows.py", "tasks.py", "login.html", "host.py", "runtime.py", "app.py", "plugins.py", "registry.py",
                         "pack_services.py", "action_contracts.py", "document_flow.py", "capabilities.py", "ai_gateway.py", "ledger.py", "connectors.py", "model_client.py", "source_docs.py", "source_designer.js", "db.py", "studio.js","system.js"):
            z.write(ROOT_DIR / "server" / filename, "server/" + filename)
        for name in ("prototypes/canvasdesk-builder-v1.html", "docs/block-capabilities.json", "docs/block-capabilities.html"):
            z.write(ROOT_DIR / name, name)
        for name in ("Dockerfile", ".dockerignore", "build.sh", "README.md"):
            z.write(ROOT_DIR / "scripts/runtime" / name, name)
        ext = ROOT_DIR / "extensions"
        pinned = json.loads(release.get("block_library") or "{}").get("current")
        if pinned:
            from .registry import verify_library
            if internal:
                raise ProjectError("公开进阶库与内部组件不能混合打包。")
            verify_library(pinned["files"])
            for name, value in pinned["files"].items():
                z.writestr("extensions/"+name, value)
        elif (ext / "registry.json").is_file():
            runtime = json.loads((ext/"registry.json").read_text())["runtime"]
            names = ["registry.json", "runtime.sig", *runtime["hashes"]]
            for catalog in runtime["catalogs"]:
                if catalog.get("optional") and not internal:
                    continue
                file = ext / catalog["file"]
                if file.parent != ext or not file.is_file():
                    raise ProjectError("选中的组件目录不完整。")
                names.append(file.name)
                names.extend(i["file"] for i in json.loads(file.read_text())["items"] if i.get("file"))
            if internal:
                names.extend(f.name for f in ext.glob("private_*_ext.py"))
            for n in names:
                path = ext / n
                if path.parent != ext or path.is_symlink() or not path.is_file():
                    raise ProjectError("缺少受信任的扩展文件。")
                z.write(path, "extensions/"+n)
        with ledger.transaction(store) as db:
            config = {}
            for table in CONFIG_TABLES:
                rows = store._fetchall(db, "SELECT * FROM "+table)
                if table == "cd_assets":
                    rows = [row for row in rows if row["category"] not in EDITOR_ASSETS]
                if table == "cd_plugins":
                    if pinned:
                        rows = json.loads(release["block_library"])["plugins"]
                    if not internal and any(r.get("source_id") not in ("src_core_official",) for r in rows):
                        raise ProjectError("版本中包含内部或自定义组件，请勾选内部组件或先清理后再发布。")
                config[table] = rows
            manifest["config"] = config
            if options.get("data") is True:
                for table in DATA_TABLES:
                    with z.open("data/"+table+".jsonl", "w") as file:
                        for row in db.execute("SELECT * FROM "+table):
                            file.write((json.dumps(dict(row), ensure_ascii=False, default=str)+"\n").encode())
        manifest["hasData"] = options.get("data") is True
        if manifest["connectors"] is not None:
            lines = ["接入器版本清单", "启动前在运行环境设置下列凭据变量。请勿把凭据填入文件。", ""]
            for rec in manifest["connectors"]:
                lines.append(f'{rec["name"]}  {rec["id"]}  v{rec["version"]}')
                if rec.get("credentialEnv"):
                    lines.append("    " + rec["credentialEnv"])
            z.writestr("CONNECTORS.txt", "\n".join(lines) + "\n")
        if documents:
            manifest["sourceDocuments"] = True
            z.writestr("connector-documents.json", json.dumps(documents,ensure_ascii=False))
        z.writestr("release.json", json.dumps(manifest, ensure_ascii=False, default=str))
    return output.getvalue()
