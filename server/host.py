"""Shared renderer and API boundary for the builder and one published application."""
from __future__ import annotations

import hashlib
import json
from http.cookies import SimpleCookie
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import ledger, access, flows, policy, media
from contextlib import closing
from . import source_docs
from .app import CanvasDeskAPI, _json_response
from .db import ROOT_DIR, EDITOR_ASSETS, utc_now_iso
from .plugins import execute_plugin_action, validate_plugin_python_code

HOST = "127.0.0.1"


class ProjectError(Exception):
    pass


def server_blocks(pages):
    for page_id, page in pages.items():
        for block in page.get("blocks", []):
            if isinstance(block,dict) and block.get("type") == "custom-code":
                cfg = block.get("config") or {}
                if not isinstance(cfg, dict):
                    raise ProjectError(f"页面 {page_id} 代码积木配置无效。")
                code = str(cfg.get("serverPy") or "").strip()
                if code:
                    yield page_id, block.get("id"), cfg, code


def check_server_blocks(pages):
    seen = set()
    for page_id, block_id, _, code in server_blocks(pages):
        if not isinstance(block_id, str) or not block_id or (page_id, block_id) in seen:
            raise ProjectError(f"页面 {page_id} 的后端积木编号缺失或重复。")
        seen.add((page_id, block_id))
        errors = validate_plugin_python_code(code)
        if errors:
            raise ProjectError(f"页面 {page_id} 积木 {block_id} 的后端代码未通过检查。{errors[0]}")


def server_key(code):
    return hashlib.sha256(code.encode()).hexdigest()


def run_saved_block(pages, data, store, actor):
    # Versions resolve against their page snapshot, even when sharing the live database.
    if (set(data) != {"pageId", "blockId", "serverKey", "payload", "confirmed"}
            or data.get("confirmed") is not True or not isinstance(data.get("payload"), dict)):
        return _json_response(400, {"error": "请确认已保存的积木和输入参数，运行入口不接收源码。"})
    matches = [code for page, block, _, code in server_blocks(pages)
               if page == data["pageId"] and block == data["blockId"]]
    if len(matches) != 1:
        return _json_response(404, {"error": "找不到唯一的已保存后端积木。"})
    if server_key(matches[0]) != data["serverKey"]:
        return _json_response(409, {"error": "积木已更新，请刷新页面后重新确认。"})
    res = execute_plugin_action(code=matches[0], payload=data["payload"], store=store, operator=actor)
    return _json_response(200 if res["ok"] else 400, res)


def workspace(context):
    page = (ROOT_DIR / "prototypes/canvasdesk-builder-v1.html").read_text(encoding="utf-8")
    if context["view"] in ("trial", "edit"):
        forms = Path(__file__).with_name("project_center.html").read_text(encoding="utf-8")
        page = page.replace("<!--PROJECT_FORMS-->", forms, 1)
    modules = ["system.js"]
    if context["view"] in ("trial", "edit"):
        modules.append("icon_picker.js")
        css = Path(__file__).with_name("icon_picker.css").read_text("utf-8")
        page = page.replace("</head>", "<style>"+css+"</style></head>", 1)
        modules.extend(["project_health.js","layout_trial.js","movie.js","recorder.js"])
        if context.get("designHub"):
            modules.append("design_hub.js")
            if context.get("profileLibrary") and not context.get("team"):
                modules.extend(["library_updates.js", "library_curation.js"])
            css = Path(__file__).with_name("design_hub.css").read_text("utf-8")
            page = page.replace("</head>", "<style>"+css+"</style></head>", 1)
    modules.insert(0, "studio.js")
    if context["view"] != "trial":
        if "admin" in context.get("permissions", []):
            modules.extend(["source_designer.js", "datasets.js"])
        modules.append("task_board.js")
        if context["view"]=="edit":
            modules.append("gallery.js")
            css = Path(__file__).with_name("gallery.css").read_text("utf-8")
            page = page.replace("</head>", "<style>"+css+"</style></head>", 1)
            modules.extend(["teaching.js","acceptance.js","development.js","ai_entry.js","agent.js", "planner.js", "flow_designer.js", "contracts.js","intelligence.js","backend_studio.js", "project_design.js", "graph_editor.js", "graph_flows.js"])
    studio = "\n".join(Path(__file__).with_name(name).read_text("utf-8") for name in modules)
    page = page.replace("/*STUDIO_MODULE*/", studio, 1)
    encoded = json.dumps(context).replace("<", "\\u003c")
    return 200, "text/html; charset=utf-8", page.replace("/*PROJECT_CONTEXT*/null", encoded, 1).encode()


class Host:
    bind = HOST

    def route(self, dedicated, method, url, body, cookie="", reply=None):
        url=re.sub("%3[aA]",":",url)
        path=urlsplit(url).path
        match=re.fullmatch(r"/p/([a-f0-9]{24})/(edit|run|publish|v[1-9][0-9]*)(/.*)?",path)
        if hasattr(self, "release"):
            pid, view, suffix = self.release["id"], "run", path if path!="/" else ""
            scope="/"
        elif match:
            pid, view, suffix=match.groups()
            if dedicated and dedicated!=pid:
                return _json_response(404,{"error":"项目不存在"})
            scope="/p/"+pid+"/"
        else:
            return self.dispatch(dedicated,method,url,body,access.LOCAL)
        if suffix and ("%" in suffix or ".." in suffix or "//" in suffix):
            return _json_response(400,{"error":"无效路径。"})
        key=("cdr_"+str(self.main.server_port)+"_" if hasattr(self,"release") else "cd_")+pid
        token=SimpleCookie(cookie).get(key)
        token=token.value if token else ""
        def session(value):
            if reply is not None:
                reply["Set-Cookie"]=f"{key}={value}; Path={scope}; HttpOnly; SameSite=Strict; Max-Age={28800 if value else 0}"
        who=self.directory.identity(pid,token)
        if who:
            who=policy.resolve(self.directory.settings(pid),who)
        if suffix and re.fullmatch(r"/api/v1/team(?:/[a-z]+)?",suffix):
            if not hasattr(self,"release"):
                with closing(self.connect()) as db:
                    if not db.execute("SELECT 1 FROM projects WHERE id=?",(pid,)).fetchone():
                        return _json_response(404,{"error":"项目不存在。"})
            if view=="publish" or (view!="edit" and suffix.endswith("/enable")):
                return _json_response(403,{"error":"仅管理员可以开启团队模式。"})
            return self.directory.team(pid,who,method,suffix,body,token,session)
        if not who:
            if not suffix and method=="GET":
                return access.login_page()
            return _json_response(401,{"error":"请登录此项目。"})
        if method!="GET":
            data=json.loads(body or b"{}")
            if not isinstance(data,dict):
                return _json_response(400,{"error":"请求格式错误。"})
            if suffix and suffix.startswith(("/api/v1/plugins/","/api/v1/actions/","/api/v1/capabilities/","/api/v1/connectors/")):
                data["operator"]=who["login"]
                body=json.dumps(data).encode()
        else:
            data={}
        target=view+(suffix or "")
        if suffix=="/api/v1/blocks/run":
            target += " " + "/".join(str(data.get(k,""))[:64] for k in ("pageId","blockId"))
        if not access.permitted(who,view,suffix,method,data):
            self.directory.audit(pid,who["login"],method,target,403)
            if not suffix and view=="edit" and method=="GET":
                return 200,"text/html; charset=utf-8",b'<meta http-equiv="refresh" content="0;url=./run">'
            return _json_response(403,{"error":"当前岗位没有此操作权限。"})
        if method=="GET" or suffix=="/api/v1/agent/sync" or re.fullmatch(r"/api/v1/(ledger/[\w-]+|datasources/[\w-]+/query)",suffix or ""):
            return self.dispatch(dedicated,method,url,body,who)
        status=500
        try:
            result=self.dispatch(dedicated,method,url,body,who)
            status=result[0]
            return result
        except (ProjectError,ValueError):
            status=400
            raise
        finally:
            self.directory.audit(pid,who["login"],method,target,status)

    def interfaces(self, store, who, method, body, editable):
        if "admin" not in who["permissions"] or method not in ("GET", "POST") or (method == "POST" and not editable):
            return _json_response(403, {"error":"请由管理员在搭建页或独立应用中管理接口。"})
        with store._lock:
            records = store.list_plugins()
            actions = flows.installed_services(records)
            versions = {p["id"]: p["version"] for p in records}
            with ledger.transaction(store, method == "POST") as db:
                blocked = store.disabled_interfaces(db)
                if method == "POST":
                    req = json.loads(body)
                    ref, enabled = req.get("action"), req.get("enabled")
                    if (req.get("confirmed") is not True or type(enabled) is not bool or not isinstance(ref,str)
                            or ref not in actions or req.get("version") != versions[ref.split("/")[0]]):
                        return _json_response(400, {"error":"请核对接口及版本后确认。"})
                    if enabled != (ref in blocked):
                        return _json_response(409, {"error":"状态已变化，请刷新。"})
                    key = "_iface_" + hashlib.sha256(ref.encode()).hexdigest()[:48]
                    now = utc_now_iso()
                    if enabled:
                        store._execute(db,"DELETE FROM cd_assets WHERE id=? AND category='interface_off'",(key,))
                        blocked.remove(ref)
                    else:
                        store._execute(db,"INSERT INTO cd_assets (id,category,name,payload_json,updated_at) VALUES (?, 'interface_off', ?, ?, ?)",
                                       (key, ref[:120], json.dumps(dict(action=ref)), now))
                        blocked.add(ref)
                    store._insert_audit(db,now,who["login"],"interface:toggle","/api/v1/interfaces",[ref],
                                        ("启用" if enabled else "停用")+"接口 "+ref)
                return _json_response(200, dict(editable=editable, items=[
                    dict(id=k,name=v,version=versions[k.split("/")[0]],enabled=k not in blocked)
                    for k,v in actions.items()]))

    def api(self, store, view, suffix, method, body, url, release, who, location):
        actor=who["login"]
        if view != "edit":
            store = store.as_runner()
            store.scope_fields=who.get("scopes",{})
            store.scope_values=who.get("scopeValues",{})
            store.scope_codes=tuple(who.get("portfolios",{}))
            store.blocked=who.get("blocked",set())
        api = CanvasDeskAPI(store)
        if not suffix or not suffix.startswith("/api/v1/"):
            return _json_response(404, {"error": "接口不存在"})
        if suffix=="/api/v1/media" or suffix.startswith("/api/v1/media/"):
            return media.serve(store,view,suffix,method,body,release,who)
        if suffix=="/api/v1/services" and method=="GET" and "admin" in who["permissions"]:
            from . import contracts
            return _json_response(200,dict(items=contracts.inventory(store,"api")))
        service=re.fullmatch(r"/api/v1/services/([a-z][a-z0-9_]{0,39})",suffix)
        if service and method in ("POST","GET"):
            from . import contracts
            try:
                return _json_response(200,contracts.invoke(store,service[1],json.loads(body or b"{}"),who))
            except (ValueError,TypeError,KeyError,OverflowError) as exc:
                return _json_response(400,{"error":str(exc) if type(exc) is ValueError else "请检查接口参数。"})
        if suffix == "/api/v1/interfaces":
            editable = view == "edit" or hasattr(self, "release")
            return self.interfaces(store, who, method, body, editable)
        if suffix == "/api/v1/model-checks":
            if view != "edit" or "admin" not in who["permissions"] or method not in ("GET", "POST"):
                return _json_response(403, {"error": "仅搭建页管理员可配置写入校验。"})
            try:
                from server.model_rules import configure
                value = configure(store, actor, json.loads(body) if method == "POST" else None)
                return _json_response(200, value)
            except ImportError:
                return _json_response(404, {"error": "项目服务未附带写入校验模块。"})
            except ValueError as exc:
                return _json_response(400, {"error": str(exc)})
        if suffix.startswith("/api/v1/source-docs/"):
            if method != "POST" or "admin" not in who["permissions"]:
                return _json_response(403, {"error":"仅项目管理员可维护接口文档。"})
            if release and ("connectors" not in release.keys() or release["connectors"] is None):
                return _json_response(400, {"error":"请先发布含接入器快照的新版。"})
            try:
                result = source_docs.route(location, store, suffix.split("/")[-1], json.loads(body), actor, bool(release))
            except ValueError as exc:
                return _json_response(400, {"error":str(exc)})
            return _json_response(200, result)
        if suffix=="/api/v1/flows" or suffix.startswith("/api/v1/flows/"):
            owner="center"
            if release:
                owner="runtime" if hasattr(self,"release") else "preview"
            cards=re.fullmatch(r"/api/v1/flows/cards(?:/([a-f0-9]{20}))?",suffix)
            if cards:
                if method!="GET" or not {"flow","approve","audit"}.intersection(who["permissions"]):
                    return _json_response(403,{"error":"没有查看任务的权限。"})
                from . import operations
                return _json_response(200,operations.task_board(store,who,owner,release["version"] if release else None,
                                                               cards_only=True,flow_id=cards[1]))
            if suffix=="/api/v1/flows/board":
                if method!="GET" or not {"admin","audit"}.issubset(who["permissions"]):
                    return _json_response(403,{"error":"仅有审计权限的管理员可查看任务看板。"})
                from . import operations
                return _json_response(200,operations.task_board(store,who,owner,release["version"] if release else None))
            pages=json.loads(release["pages"]) if release else store.list_pages(snapshots=False)["pages"]
            if suffix=="/api/v1/flows/overview":
                if "admin" not in who["permissions"] or method not in ("GET","POST"):
                    return _json_response(403,{"error":"仅管理员可查看运行总览。"})
                from . import operations
                local=getattr(self,"timers",None)
                data=operations.overview(store,who,pages,owner,bool(local and local.is_alive()),
                                         release["version"] if release else None)
                if method=="POST":
                    if owner=="preview":
                        return _json_response(403,{"error":"发布预览只读。"})
                    try:
                        data=operations.acknowledge(store,data,json.loads(body),actor)
                    except ValueError as exc:
                        return _json_response(400,{"error":str(exc)})
                return _json_response(200,data)
            if suffix=="/api/v1/flows/diagnostics":
                if method!="GET" or "admin" not in who["permissions"]:
                    return _json_response(403,{"error":"仅管理员可检查任务。"})
                local=getattr(self,"timers",None)
                return _json_response(200,flows.diagnostics(store,who,pages,owner,bool(local and local.is_alive())))
            return flows.route(store,view,suffix,method,body,who,pages,owner)
        if view != "edit" and method == "GET" and suffix == "/api/v1/assets":
            assets = [a for a in store.list_assets() if a["category"] not in EDITOR_ASSETS]
            return _json_response(200, {"ok": True, "assets": assets})
        if view != "edit" and (method, suffix) in (("GET", "/api/v1/pages"), ("POST", "/api/v1/blocks/run")):
            pages=json.loads(release["pages"]) if release else store.list_pages(snapshots=False)["pages"]
            original=set(pages)
            blocked=who.get("blocked",())
            original.update(k[5:] for k in blocked if k.startswith("page:"))
            pages=policy.filter_pages(pages,who)
            if method == "POST":
                return run_saved_block(pages, json.loads(body), store, actor)
            media.hide_unused_sources(pages)
            for _, _, cfg, code in server_blocks(pages):
                del cfg["serverPy"]
                cfg["serverKey"] = server_key(code)
            return _json_response(200, {"ok": True, "pages": pages, "excluded": sorted(original-set(pages)),
                                        "hiddenButtons":[k for k in blocked if k.startswith(("button:","action:"))],
                                        "snapshots": {}})
        if view != "edit" and method != "GET":
            allowed = re.fullmatch(r"/api/v1/(ledger/[a-zA-Z0-9_-]+(/(csv|xlsx))?|models/md_[a-f0-9]+|actions/[^/]+|datasources/[^/]+/query|capabilities/(extract|docx-text|reviews|workflow/transition)|plugins/[^/]+/actions/[^/]+)", suffix)
            if method != "POST" or not allowed:
                return _json_response(403, {"error": "运行入口禁止修改项目配置"})
        special = ledger.route(store, method, suffix, body, actor)
        if special:
            return special
        if suffix == "/api/v1/datasources" and method == "GET":
            from . import contracts
            sources = store.list_datasources() + ledger.models(store) + contracts.view_sources(store)
            if "admin" not in who["permissions"]:
                for source in sources:
                    source.pop("config",None)
                    source.pop("sqlPreview",None)
            return _json_response(200, {"ok": True, "engine": store.engine, "datasources": sources})
        return api.handle(method, suffix + ("?" + urlsplit(url).query if "?" in url else ""), body)

    def listener(self, port, dedicated=None):
        center = self

        class Handler(BaseHTTPRequestHandler):
            def dispatch(self):
                origin = f"{HOST}:{self.server.server_port}"
                if self.headers.get("Host") != origin or self.headers.get("Origin", "http://" + origin) != "http://" + origin:
                    return self.send_error(403)
                if self.command != "GET" and self.headers.get_content_type() != "application/json":
                    return self.send_error(415)
                headers={}
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= length <= 16 * 1024 * 1024:
                        return self.send_error(413)
                    status, mime, data = center.route(dedicated, self.command, self.path, self.rfile.read(length),
                                                      self.headers.get("Cookie",""), headers)
                except (ProjectError, ValueError) as exc:
                    status, mime, data = _json_response(400, {"ok": False, "error": str(exc)})
                except Exception:
                    status, mime, data = _json_response(500, {"ok": False, "error": "操作失败，请检查服务和数据库。"})
                self.send_response(status)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                for k,v in headers.items():
                    self.send_header(k,v)
                self.send_header("X-Content-Type-Options","nosniff")
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = dispatch

        return ThreadingHTTPServer((self.bind, port), Handler)
