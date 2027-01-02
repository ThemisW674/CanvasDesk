"""Run just one release. No project catalog, builder endpoints or local project center needed."""
from __future__ import annotations

import argparse
from contextlib import closing
import threading
import logging
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from . import ledger, access, flows, tasks, source_docs, policy, migrations, media
from .app import _json_response
from .db import ROOT_DIR, CanvasStore
from .host import Host, workspace
from .registry import library_files

CONFIG_TABLES = ("cd_contracts", "cd_flows", "cd_models", "cd_assets", "cd_plugins")
DATA_TABLES = ("cd_source_data", "cd_source_batches", "core_projects", "core_metric_watch", "core_ext_records", "cd_workflow_runs", "cd_model_rows")


def restore(store, release, root, *, rollback_from=None):
    """One atomic initialization. Never reimport business records on an upgrade."""
    with ledger.transaction(store, True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS cd_release (project TEXT PRIMARY KEY, version INTEGER NOT NULL)")
        old = store._fetchone(db, "SELECT * FROM cd_release")
        db.execute("CREATE TABLE IF NOT EXISTS cd_installed (version INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL)")
        mark=migrations.fingerprint(release)
        installed=store._fetchone(db,"SELECT fingerprint FROM cd_installed WHERE version=?",(release["version"],))
        if rollback_from is not None and (not old or old["version"]!=rollback_from or release["version"]>=rollback_from
                                           or not installed or installed["fingerprint"]!=mark):
            raise RuntimeError("仅可恢复当前目录曾安装且内容匹配的旧包，请核对当前版本。")
        if old and (old["project"] != release["id"] or old["version"] > release["version"] and rollback_from is None):
            raise RuntimeError("数据目录属于其他项目或较新版本，请核对目录。")
        if installed and installed["fingerprint"]!=mark:
            raise RuntimeError("已安装的同版本内容不一致，请发布新的版本号。")
        if not installed:
            store._execute(db,"INSERT INTO cd_installed VALUES(?,?)",(release["version"],mark))
        db.execute("CREATE TABLE IF NOT EXISTS cd_runtime_source (kind TEXT PRIMARY KEY)")
        kind = "shared" if release["mode"]=="link" else "local"
        previous = store._fetchone(db,"SELECT * FROM cd_runtime_source")
        if (previous and previous["kind"] != kind) or (old and not previous and kind=="shared"):
            raise RuntimeError("不能在升级时切换本地和共享业务库，请另选数据目录。")
        if not previous:
            store._execute(db, "INSERT INTO cd_runtime_source VALUES (?)", (kind,))
        if old and old["version"] == release["version"]:
            return
        if old:
            report=migrations.upgrade(store,db,release,old)
            if report["blockers"]:
                raise RuntimeError("升级前请先处理 · "+"；".join(report["blockers"]))
        disabled = store._fetchall(db,"SELECT * FROM cd_assets WHERE category='interface_off'") if old else []
        # A separate writable data directory starts empty. Seed files travel in the ZIP.
        seed = ROOT_DIR / "data"
        if not (seed / (DATA_TABLES[0]+".jsonl")).is_file():
            seed = root
        for table in CONFIG_TABLES + (DATA_TABLES if not old and release["hasData"] else ()):
            if table in CONFIG_TABLES:
                rows = release["config"].get(table,[])
                if table=="cd_assets" and disabled:
                    rows = list({r["id"]:r for r in [*rows,*disabled]}.values())
                db.execute("DELETE FROM "+table)
            else:
                rows = (json.loads(line) for line in (seed/(table+".jsonl")).read_text("utf-8").splitlines())
            columns = [c[0] for c in db.execute("SELECT * FROM "+table+" LIMIT 0").description]
            sql = "INSERT INTO "+table+" ("+",".join(columns)+") VALUES ("+",".join("?" for _ in columns)+")"
            db.cursor().executemany(store._ph(sql), (tuple(row[k] for k in columns) for row in rows))
        db.execute("UPDATE cd_flows SET seconds=0, next_at=0")
        media.restore(store,db,json.loads(release["pages"]),ROOT_DIR)
        ledger.restore_checks(store, db)
        # Runtime choices survive upgrade. Never import development schedules.
        available=tasks.blocks(json.loads(release["pages"]),db)
        for timer in store._fetchall(db,"SELECT * FROM cd_schedules"):
            fid=timer["flow_id"]
            row=store._fetchone(db,"SELECT * FROM cd_flows WHERE id=?",(fid,))
            if not row:
                store._execute(db,"DELETE FROM cd_schedules WHERE flow_id=?",(fid,))
                continue
            spec=flows.definition(row)
            plan=json.loads(timer["plan"])
            if (rollback_from is not None or spec["nodes"][0]["type"]=="collect" and plan.get("collectionGrant")!=flows.datasets.grant(spec["nodes"])
                    or not tasks.automatic(spec["nodes"],available)
                    or not tasks.compatible(plan.get("params",{}),spec["defaults"])):
                params={k:v for k,v in plan.get("params",{}).items() if tasks.compatible({k:v},spec["defaults"])}
                tasks.save(store,db,fid,dict(plan,paused=True,params=params))
        db.execute("DELETE FROM cd_release")
        store._execute(db,"INSERT INTO cd_release VALUES(?,?)",(release["id"], release["version"]))
    if release["internal"]:
        file = ROOT_DIR/"extensions/private-registry.json"
        src = json.loads(file.read_text(encoding="utf-8"))["registryId"]
        store.save_registry_source(src, {"kind":"local_dir", "name":"本机业务积木","url":"extensions/private-registry.json"})


class RuntimeInUse(RuntimeError):
    pass


def installation_lock(root):
    """Keep a single server or migration process per installation until it exits."""
    handle = (root/".runtime.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError as exc:
        handle.close()
        raise RuntimeInUse("该运行目录正在使用或无法锁定。请退出旧程序后重试。") from exc


def open_store(root, release, *, rollback_from=None):
    """One local control database per installation, even with a shared data source."""
    shared = release["mode"] == "link"
    if shared and release.get("hasData"):
        raise RuntimeError("共享模式不允许导入业务副本。")
    url = os.environ.get("CANVASDESK_ORIGINAL_DATABASE","") if shared else ""
    pg = shared and release["engine"] == "postgresql"
    migrations.check_storage(root,release)
    if shared and not (url.startswith(("postgres://","postgresql://")) if pg else
                       url.startswith("sqlite:///") and Path(url[10:]).is_absolute() and Path(url[10:]).is_file()):
        raise RuntimeError("请显式指定原库 CANVASDESK_ORIGINAL_DATABASE，不自动创建空库。")
    if pg:
        import psycopg
        try:
            with psycopg.connect(url,connect_timeout=5) as db:
                from psycopg import sql
                owner = db.execute(sql.SQL("SELECT project FROM {}.cd_business_owner").format(
                    sql.Identifier("cd_"+release["id"]))).fetchone()
                if not owner or owner[0] != release["id"]:
                    raise RuntimeError("共享业务库项目标识不匹配。")
        except psycopg.Error:
            raise RuntimeError("请检查 PostgreSQL 连接、项目标识和模式权限。") from None
        marker = root/"runtime-schema"
        first = not marker.exists()
        namespace = "cd_"+secrets.token_hex(12) if first else marker.read_text().strip()
        if namespace == "cd_"+release["id"]:
            raise RuntimeError("运行库不能覆盖业务库。")
        control = CanvasStore(url, namespace=namespace, seed_demo=False, initialize=first)
        if first:
            with marker.open("x") as f:
                f.write(namespace)
    else:
        path = root/"application.db"
        if shared and path.exists() and path.samefile(url[10:]):
            raise RuntimeError("运行目录与原业务库冲突。")
        control = CanvasStore("sqlite:///"+str(path), seed_demo=False)
    ledger.initialize(control)
    flows.initialize(control)
    view = control.with_business(url,release["id"]) if shared else control

    if shared:
        with ledger.transaction(control,True) as db:
            control._execute(db,"INSERT INTO cd_instance VALUES(1,?) ON CONFLICT DO NOTHING",(secrets.token_hex(16),))
    restore(view, release, root, rollback_from=rollback_from)
    return view


class Runtime(Host):
    def __init__(self, port=28610):
        self.release = r = json.loads((ROOT_DIR / "release.json").read_text("utf-8"))
        root = Path(os.environ.get("CANVASDESK_DATA") or ROOT_DIR / "data")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._lock = installation_lock(root)
        self.main = None
        try:
            # Reject an occupied port before installing the new version.
            if os.environ.get("CANVASDESK_CONTAINER") == "1":
                self.bind="0.0.0.0"
            self.main=self.listener(port)
            self._initialize(root, r)
        except BaseException:
            if self.main:
                self.main.server_close()
            self._lock.close()
            raise

    def _initialize(self, root, r):
        self.store = open_store(root, r)
        self.directory=access.Directory(root)
        if r.get("protected") and not self.directory.enabled(r["id"]):
            initial=os.environ.get("CANVASDESK_ADMIN_PASSWORD")
            if not initial:
                raise RuntimeError("首次运行团队版请设置 CANVASDESK_ADMIN_PASSWORD 初始化独立管理员。")
            self.directory.start(r["id"], initial)
        if r.get("protected") and r.get("system"):
            with closing(self.directory.connect()) as db, db:
                policy.install(db, r["id"], r["version"], r["system"])
        self.document_location = (root/"source-documents.db", r["id"])
        source_docs.install(self.document_location[0], r, ROOT_DIR)
        if r.get("connectors") is not None:
            self.store = self.store.pinned_connectors(r["connectors"], self.document_location)
        self.stop_timers=threading.Event()
        self.timers=threading.Thread(target=self.schedule,daemon=True,name="runtime-timers")
        self.timers.start()

    def schedule(self):
        pages=json.loads(self.release["pages"])
        while not self.stop_timers.wait(5):
            try:
                flows.tick(self.store,pages=pages,version=self.release["version"])
            except Exception:
                logging.exception("独立应用暂时无法调度")

    def close(self):
        self.stop_timers.set()
        if self.timers:
            self.timers.join()
        self.main.server_close()
        self._lock.close()

    def dispatch(self, dedicated, method, url, body, who):
        path = urlsplit(url).path
        r = self.release
        if method == "GET" and path == "/":
            return workspace(dict(viewer=who["login"],permissions=who["permissions"],team=who["team"],id=r["id"],name=r["name"],view="v"+str(r["version"]),standalone=True,
                                  application=r["application"],home="/",port=self.main.server_port,
                                  mount=(ROOT_DIR/"extensions/registry.json").is_file(),engine=self.store.engine))
        if method == "GET" and path == "/library":
            return _json_response(200, {"files":library_files()})
        return self.api(self.store,"run",path,method,body,url,r,who,self.document_location)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=int(os.getenv("PORT","28610")))
    runtime=Runtime(parser.parse_args().port)
    print(f"CanvasDesk · http://127.0.0.1:{runtime.main.server_port}/",flush=True)
    try:
        runtime.main.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        runtime.close()
