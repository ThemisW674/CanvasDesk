"""Local-only project center. Project pages and business writes use the existing gateway."""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import threading
import logging
from contextlib import closing
from server.host import Host, ProjectError, HOST, workspace, check_server_blocks
from pathlib import Path
from urllib.parse import urlsplit

from server import ledger, access, flows, assistant, connectors, source_docs, policy
from server.agent import AgentBridge
from server.registry import library_files, is_private_pack, verify_library, enable_pinned_pack
from server.app import _json_response
from server.db import CanvasStore, ROOT_DIR, utc_now_iso

BUSINESS = ("cd_source_data", "cd_model_rows", "core_projects", "core_metric_watch", "core_ext_records", "cd_workflow_runs")
CONFIG = ("cd_flows", "cd_models", "cd_assets", "cd_plugins", "cd_datasources")


def application_json(app):
    if not isinstance(app, dict) or len(json.dumps(app)) > 512_000:
        raise ProjectError("项目设置格式错误或过大。")
    if app.get("layout", "side") not in ("side", "top", "article", "float", "board", "split"):
        raise ProjectError("未知应用布局。")
    if type(app.get("revision", 0)) is not int:
        raise ProjectError("设置版本无效。")
    if app.get("theme", "classic_blue") not in (
        "minimal", "classic_blue", "navy_workbench", "issuance_glass", "midnight_liquid", "graphite", "pine", "paper"
    ):
        raise ProjectError("未知的基础主题。")
    palette = app.get("palette", {})
    if not isinstance(palette, dict) or any(not re.fullmatch(r"#[a-fA-F0-9]{6}", str(v)) for v in palette.values()):
        raise ProjectError("请检查配色。")
    menu = app.get("menu", [])
    if not isinstance(menu, list) or any(not isinstance(m, dict) or not isinstance(m.get("id"), str) or not re.fullmatch(
            r"[a-z][a-z0-9_-]{1,63}", str(m.get("id", ""))) for m in menu):
        raise ProjectError("请检查菜单的页面标识。")
    if menu:
        ids = {m["id"] for m in menu if not m.get("hidden")}
        if len({m["id"] for m in menu}) != len(menu) or app.get("home") not in ids:
            raise ProjectError("请选择可见的首页，每个页面只能出现一次。")
    fields = app.get("fields", [])
    if not isinstance(fields, list) or any(not isinstance(f, dict) or not isinstance(f.get("key"), str) or not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_]{0,39}", str(f.get("key", ""))) for f in fields):
        raise ProjectError("自定义设置的键名无效。")
    if len({f["key"] for f in fields}) != len(fields):
        raise ProjectError("自定义设置不能重名。")
    return json.dumps(app, ensure_ascii=False)


def transfer(source, target, include_data, definitions):
    """Copy only approved tables, in one consistent read and one target transaction."""
    with source._lock, closing(source._connect()) as src, closing(target._connect()) as dst:
        src.execute("BEGIN" if source.engine == "sqlite" else "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for table in CONFIG + (BUSINESS if include_data else ()):
            where = " WHERE kind = 'db_table'" if table == "cd_datasources" else ""
            if table == "cd_source_data":
                keys = [connectors.fingerprint(item) for item in definitions if item["adapterKind"] == "mapped"]
                if not keys:
                    continue
                query = "SELECT * FROM cd_source_data WHERE fingerprint IN (" + ",".join("?" for _ in keys) + ")"
                cursor = src.execute(source._ph(query), keys)
            else:
                cursor = src.execute(f"SELECT * FROM {table}{where}")
            columns = [field[0] for field in cursor.description]
            sql = f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})"
            while True:
                rows = cursor.fetchmany(500)
                if not rows:
                    break
                dst.cursor().executemany(target._ph(sql), [tuple(row[key] for key in columns) for row in rows])
            if target.engine == "postgresql" and table in ("core_ext_records", "cd_workflow_runs"):
                dst.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                            f"COALESCE(MAX(id), 1), COUNT(*) > 0) FROM {table}")
        dst.execute("UPDATE cd_flows SET seconds=0, next_at=0")
        dst.commit()
    # Keep verified local helpers usable in a clean or copy release without copying connector secrets.
    for plugin in source.list_plugins():
        if is_private_pack(source, plugin):
            target.save_registry_source(plugin["sourceId"], {
                "kind": "local_dir", "name": "本机业务积木", "url": "extensions/private-registry.json"
            })
            break


class ProjectCenter(Host):
    def __init__(self, directory, port=28600, pg_url=""):
        self.root = Path(directory)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory = access.Directory(self.root)
        self.catalog = self.root / "catalog.db"
        self.pg_url = pg_url
        self.lock = threading.RLock()
        self.stores = {}
        self.ports = {}
        self.unavailable = set()
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS timers(project TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS projects(
                  id TEXT PRIMARY KEY, name TEXT NOT NULL, engine TEXT NOT NULL,
                  port INTEGER, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS releases(
                  project TEXT NOT NULL, version INTEGER NOT NULL, mode TEXT NOT NULL,
                  storage TEXT NOT NULL, pages TEXT NOT NULL, created TEXT NOT NULL,
                  PRIMARY KEY(project, version));
            """)
            for table in ("projects", "releases"):
                columns = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                if "block_library" not in columns:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN block_library TEXT")
                if "application" not in columns:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN application TEXT NOT NULL DEFAULT '{{}}'")
                if table == "releases" and "connectors" not in columns:
                    db.execute("ALTER TABLE releases ADD COLUMN connectors TEXT")
            source_docs.initialize(db)
            self.main = self.listener(port)
            self.home = f"http://{HOST}:{self.main.server_port}/"
            self.agent = AgentBridge(self.root,self.main.server_port)
            for pid, custom in db.execute("SELECT id, port FROM projects WHERE port IS NOT NULL"):
                try:
                    self.start_port(pid, custom)
                except OSError:
                    self.unavailable.add(pid)

        self.stop_timers = threading.Event()
        self.timers = threading.Thread(target=self.schedule, daemon=True, name="project-timers")
        self.timers.start()

    def schedule(self):
        while not self.stop_timers.wait(5):
            with closing(self.connect()) as db:
                items = db.execute("SELECT id,engine FROM projects JOIN timers ON timers.project=projects.id").fetchall()
            for pid,engine in items:
                if self.stop_timers.is_set():
                    return
                try:
                    with self.lock:
                        store = self.store(engine,pid)
                    flows.tick(store)
                except Exception:
                    logging.warning("项目 %s 暂时无法执行定时任务。",pid)

    def connect(self):
        db = sqlite3.connect(self.catalog)
        db.row_factory = sqlite3.Row
        return db

    def store(self, engine, key, create=False, demo=False):
        if engine == "sqlite" and not create and not (self.root / (key + ".db")).is_file():
            raise ProjectError("项目库文件不存在，请恢复后再打开。")
        if key not in self.stores:
            pg = engine == "postgresql"
            path = self.root / (key + ".db")
            if pg and not self.pg_url.startswith(("postgresql://", "postgres://")):
                raise ProjectError("请在启动项目中心前设置 CANVASDESK_PROJECT_PG，并安装 psycopg。")
            if not pg and create and path.exists():
                raise ProjectError("项目文件不存在或目标冲突，请检查项目目录。")
            try:
                self.stores[key] = CanvasStore(self.pg_url if pg else "sqlite:///" + str(path),
                    namespace="cd_" + key if pg else "", initialize=create, seed_demo=demo)
                ledger.initialize(self.stores[key])
                flows.initialize(self.stores[key])
            except Exception as exc:
                self.stores.pop(key, None)
                raise ProjectError("数据库无法打开，请检查驱动、连接和独立模式创建权限。") from exc
        return self.stores[key]

    def start_port(self, pid, port):
        server = self.listener(port, pid)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.ports[pid] = server

    def create(self, db, data):
        name = str(data.get("name") or "").strip()
        engine, port = data.get("engine"), data.get("port")
        if not 1 <= len(name) <= 60 or engine not in ("sqlite", "postgresql"):
            raise ProjectError("请输入项目名称并选择数据库。")
        if port is not None and (type(port) is not int or not 1024 <= port <= 65535):
            raise ProjectError("独立端口须为 1024 至 65535 的整数。")
        initial = data.get("application", {})
        if not isinstance(initial, dict):
            raise ProjectError("项目设置格式错误。")
        app = application_json(dict(initial, name=name, revision=0))
        pages = data.get("pages", {})
        if not isinstance(pages, dict) or any(
            not re.fullmatch(r"[a-z][a-z0-9_-]{1,63}", key) or not isinstance(page, dict)
            or page.get("id") != key or not isinstance(page.get("blocks"), list)
            for key, page in pages.items()
        ):
            raise ProjectError("画布格式无效，未创建项目。")
        pid = secrets.token_hex(12)
        if port:
            if db.execute("SELECT 1 FROM projects WHERE port=?", (port,)).fetchone():
                raise ProjectError("端口已被其他项目使用。")
            try:
                self.start_port(pid, port)
            except OSError as exc:
                raise ProjectError("该端口不可用，请更换或使用共享端口。") from exc
        try:
            store = self.store(engine, pid, True, data.get("demo") is True)
            for key, page in pages.items():
                store.save_page(key, page, "工作区初始画布")
            db.execute("INSERT INTO projects (id,name,engine,port,created,application) VALUES (?,?,?,?,?,?)",
                       (pid, name, engine, port, utc_now_iso(), app))
            db.commit()
        except Exception:
            if pid in self.ports:
                server = self.ports.pop(pid)
                server.shutdown()
                server.server_close()
            raise
        return {"id": pid, "url": f"http://{HOST}:{port or self.main.server_port}/p/{pid}/"}

    def publish(self, db, row, data):
        mode, pid = data.get("mode"), row["id"]
        if mode not in ("clean", "copy", "link") or data.get("confirm") is not True:
            raise ProjectError("请选择并确认发布策略。")
        source = self.store(row["engine"], pid)
        key = pid
        with source._lock:
            pages = source.list_pages(snapshots=False)["pages"]
            check_server_blocks(pages)
            definitions = connectors.snapshot(source, pid)
            if mode != "link":
                key = secrets.token_hex(12)
                transfer(source, self.store(row["engine"], key, True), mode == "copy", definitions)
            version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM releases WHERE project=?", (pid,)).fetchone()[0]
            db.execute("INSERT INTO releases (project,version,mode,storage,pages,created,application,connectors) VALUES (?,?,?,?,?,?,?,?)",
                       (pid, version, mode, key, json.dumps(pages, ensure_ascii=False), utc_now_iso(), row["application"],
                        json.dumps(definitions, ensure_ascii=False)))
            # Published versions never follow a change in the project's mounted library.
            library = json.loads(row["block_library"] or "{}").get("current")
            if library:
                with ledger.transaction(source) as conn:
                    plugins = source._fetchall(conn, "SELECT * FROM cd_plugins ORDER BY updated_at DESC")
                db.execute("UPDATE releases SET block_library=? WHERE project=? AND version=?",
                           (json.dumps({"current": library, "plugins":plugins}, ensure_ascii=False), pid, version))
            source_docs.snapshot(db, pid, version, definitions)
            db.commit()
        return {"id": pid, "version": version}

    def listing(self, db):
        projects = []
        for row in db.execute("SELECT id,name,engine,port,created FROM projects ORDER BY rowid DESC"):
            pid = row["id"]
            url = f"http://{HOST}:{row['port'] or self.main.server_port}/p/{pid}/"
            versions = [dict(v) for v in db.execute(
                "SELECT version,mode,created,connectors IS NOT NULL AS pinned FROM releases WHERE project=? ORDER BY version DESC", (pid,))]
            projects.append(dict(row, url=url, versions=versions, unavailable=pid in self.unavailable))
        return {"projects": projects, "postgres": bool(self.pg_url), "port": self.main.server_port}

    def dispatch(self, dedicated, method, url, body, who):
        path = urlsplit(url).path
        if not dedicated and method=="POST" and path=="/_agent":
            try:
                return _json_response(200,self.agent.call(json.loads(body),self.stores))
            except (ValueError,KeyError,TypeError) as exc:
                return _json_response(400,{"error":str(exc) if type(exc) is ValueError else "请求格式无效"})
        if method == "GET" and path == "/templates/showcase.json":
            try:
                return 200, "application/json; charset=utf-8", (ROOT_DIR / "templates/showcase.json").read_bytes()
            except OSError:
                return _json_response(404, {"error": "未附带示例库，请选择本地文件或 GitHub 链接。"})
        if method == "GET" and path == "/library":
            try:
                return _json_response(200, {"files": library_files()})
            except (KeyError, ValueError, OSError):
                return _json_response(404, {"error": "本机没有完整的进阶库，请选择文件夹。"})
        if method == "GET" and path in ("/p/docs/block-capabilities.html", "/docs/block-capabilities.html"):
            return 200, "text/html; charset=utf-8", (ROOT_DIR / "docs/block-capabilities.html").read_bytes()
        if method == "GET" and path == "/" and not dedicated:
            return workspace(dict(view="trial", home=self.home, port=self.main.server_port))
        with self.lock, closing(self.connect()) as db:
            if not dedicated and path == "/projects":
                if method == "GET":
                    return _json_response(200, self.listing(db))
                if method == "POST":
                    return _json_response(201, self.create(db, json.loads(body)))
            match = re.fullmatch(r"/p/([a-f0-9]{24})/(edit|run|publish|v[1-9][0-9]*)(/.*)?", path)
            if not match or (dedicated and dedicated != match[1]):
                return _json_response(404, {"error": "入口不存在"})
            pid, view, suffix = match.groups()
            row = db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
            if not row:
                return _json_response(404, {"error": "项目不存在"})
            if view == "publish":
                if dedicated or method != "POST" or suffix:
                    return _json_response(403, {"error": "仅能从项目中心发布"})
                return _json_response(201, self.publish(db, row, json.loads(body)))
            release = None
            if view.startswith("v"):
                release = db.execute("SELECT * FROM releases WHERE project=? AND version=?", (pid, view[1:])).fetchone()
                if not release:
                    return _json_response(404, {"error": "版本不存在"})
            app = json.loads((release or row)["application"])
            if release and suffix == "/package" and method == "POST":
                from .release import package
                cfg = json.loads(body)
                cfg["protected"]=who["team"]
                cfg["system"]=policy.definitions(self.directory.settings(pid))
                export_store = self.store(row["engine"], release["storage"])
                docs = source_docs.export(db, pid+"/"+view) if cfg.get("documents") is True else None
                return 200, "application/zip", package(dict(row), dict(release), export_store, cfg, docs)
            library = (release or row)["block_library"]
            if suffix == "/library":
                state = json.loads(library or "{}")
                if method == "GET":
                    if view != "edit":
                        return _json_response(200, {"current": state.get("current")})
                    return _json_response(200, state)
                if method != "POST" or view != "edit" or "admin" not in who["permissions"]:
                    return _json_response(403, {"error":"仅搭建页管理员可更改进阶库。"})
                data = json.loads(body)
                if data.get("confirm") is not True or data.get("revision") != state.get("revision"):
                    return _json_response(409, {"error":"挂载状态已变更，请刷新后重新确认。"})
                current = data.get("current")
                if current is not None:
                    if (not isinstance(current, dict) or set(current) != {"repo","files"}
                            or not isinstance(current["repo"], str)
                            or not re.fullmatch(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}", current["repo"])):
                        raise ProjectError("无效的公开来源")
                    verify_library(current["files"])
                state = dict(current=current, previous=state.get("current") if current else None,
                             revision=secrets.token_hex(12))
                db.execute("UPDATE projects SET block_library=? WHERE id=?", (json.dumps(state,ensure_ascii=False),pid))
                db.commit()
                return _json_response(200, {"revision":state["revision"]})
            if suffix == "/application":
                if method == "GET":
                    return _json_response(200, app)
                if method != "PUT" or view != "edit":
                    return _json_response(403, {"error": "仅搭建页可修改项目设置"})
                updated = json.loads(body)
                if not isinstance(updated, dict):
                    raise ProjectError("项目设置格式错误。")
                name = str(updated.get("name") or "").strip()
                if not 1 <= len(name) <= 60:
                    raise ProjectError("请填写项目名称。")
                if updated.get("revision", 0) != app.get("revision", 0):
                    raise ProjectError("项目设置已在其他页面修改，请刷新后再试。")
                updated.update(name=name, revision=app.get("revision", 0) + 1)
                db.execute("UPDATE projects SET name=?, application=? WHERE id=?",
                           (name, application_json(updated), pid))
                db.commit()
                return _json_response(200, updated)
            store = self.store(row["engine"], release["storage"] if release else pid)
            if library and view == "edit" and method == "POST" and suffix == "/api/v1/library/enable":
                current = json.loads(library).get("current")
                if current:
                    if "admin" not in who["permissions"]:
                        return _json_response(403, {"error":"仅管理员可启用后端。"})
                    cfg = json.loads(body)
                    result = enable_pinned_pack(store,current["files"],cfg.get("id"),cfg.get("sha256"),who["login"])
                    return _json_response(200 if result.get("ok") else 400,result)
        location = (self.catalog, pid+"/"+view if release else pid)
        if release and release["connectors"] is not None:
            store = store.pinned_connectors(json.loads(release["connectors"]), location)
        if release and library:
            store = store.with_frozen_plugins(json.loads(library)["plugins"])
        if not suffix and method == "GET":
            return workspace(dict(viewer=who["login"],permissions=who["permissions"],team=who["team"],id=pid, name=app.get("name", row["name"]), view=view,
                                  blockLibrary=bool(library and json.loads(library).get("current")),
                                  application=app, home=self.home, dedicated=bool(dedicated),
                                  engine=row["engine"], port=row["port"],
                                  mode=release["mode"] if release else "dev"))
        if suffix and suffix.startswith("/api/v1/agent/"):
            if view!="edit" or method!="POST" or "admin" not in who["permissions"]:
                return _json_response(403,{"error":"仅搭建页管理员可授权。"})
            data=json.loads(body)
            if suffix=="/api/v1/agent/channels":
                return _json_response(200,assistant.channels(store))
            if suffix=="/api/v1/agent/source":
                return _json_response(200,assistant.suggest_source(store,data))
            if suffix=="/api/v1/agent/flow":
                return _json_response(200,assistant.suggest_flow(store,data))
            if suffix=="/api/v1/agent/ask":
                return _json_response(200,assistant.ask(store,data))
            if suffix=="/api/v1/agent/workbuddy":
                return _json_response(200,assistant.workbuddy(self.agent,pid,who["login"],data))
            return _json_response(200,self.agent.editor(pid,who["login"],suffix.split("/")[-1],data))
        result=self.api(store, view, suffix, method, body, url, release, who, location)
        if view=="edit" and method=="POST" and suffix=="/api/v1/flows" and result[0]==200:
            with ledger.transaction(store) as src, closing(self.connect()) as db, db:
                if store._fetchone(src,"SELECT flow_id FROM cd_schedules WHERE next_at>0 LIMIT 1"):
                    db.execute("INSERT OR IGNORE INTO timers VALUES(?)",(pid,))
                else:
                    db.execute("DELETE FROM timers WHERE project=?",(pid,))
        return result

    def close(self):
        for pid in list(self.agent.sessions):
            self.agent.drop(pid)
        self.stop_timers.set()
        self.timers.join()
        for server in self.ports.values():
            server.shutdown()
            server.server_close()
        self.main.server_close()


def serve(port, trial=False):
    directory = ROOT_DIR / "data" / ("trial" if trial else "projects")
    center = ProjectCenter(directory, port, "" if trial else os.getenv("CANVASDESK_PROJECT_PG", ""))
    print("CanvasDesk 独立试用" if trial else "CanvasDesk 项目中心", center.home, flush=True)
    try:
        center.main.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        center.close()
    return 0
