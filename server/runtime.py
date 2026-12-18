"""Run just one release. No project catalog, builder endpoints or local project center needed."""
from __future__ import annotations

import argparse
from contextlib import closing
import threading
import logging
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from . import ledger, access, flows, tasks, source_docs, policy
from .app import _json_response
from .db import ROOT_DIR, CanvasStore
from .host import Host, workspace
from .registry import library_files

CONFIG_TABLES = ("cd_flows", "cd_models", "cd_assets", "cd_plugins")
DATA_TABLES = ("cd_source_data", "core_projects", "core_metric_watch", "core_ext_records", "cd_workflow_runs", "cd_model_rows")


def restore(store, release, root):
    """One atomic initialization. Never reimport business records on an upgrade."""
    with ledger.transaction(store, True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS cd_release (project TEXT PRIMARY KEY, version INTEGER NOT NULL)")
        old = store._fetchone(db, "SELECT * FROM cd_release")
        if old and (old["project"] != release["id"] or old["version"] > release["version"]):
            raise RuntimeError("数据目录属于其他项目或较新版本，请核对目录。")
        if old and old["version"] == release["version"]:
            return
        # A separate writable data directory starts empty. Seed files travel in the ZIP.
        seed = ROOT_DIR / "data"
        if not (seed / (DATA_TABLES[0]+".jsonl")).is_file():
            seed = root
        for table in CONFIG_TABLES + (DATA_TABLES if not old and release["hasData"] else ()):
            if table in CONFIG_TABLES:
                rows = release["config"][table]
                db.execute("DELETE FROM "+table)
            else:
                rows = (json.loads(line) for line in (seed/(table+".jsonl")).read_text("utf-8").splitlines())
            columns = [c[0] for c in db.execute("SELECT * FROM "+table+" LIMIT 0").description]
            sql = "INSERT INTO "+table+" ("+",".join(columns)+") VALUES ("+",".join("?" for _ in columns)+")"
            db.cursor().executemany(store._ph(sql), (tuple(row[k] for k in columns) for row in rows))
        db.execute("UPDATE cd_flows SET seconds=0, next_at=0")
        # Runtime choices survive upgrade. Never import development schedules.
        available=tasks.blocks(json.loads(release["pages"]))
        for timer in store._fetchall(db,"SELECT * FROM cd_schedules"):
            fid=timer["flow_id"]
            row=store._fetchone(db,"SELECT * FROM cd_flows WHERE id=?",(fid,))
            if not row:
                store._execute(db,"DELETE FROM cd_schedules WHERE flow_id=?",(fid,))
                continue
            spec=flows.definition(row)
            plan=json.loads(timer["plan"])
            if (not tasks.automatic(spec["nodes"],available)
                    or not tasks.compatible(plan.get("params",{}),spec["defaults"])):
                params={k:v for k,v in plan.get("params",{}).items() if tasks.compatible({k:v},spec["defaults"])}
                tasks.save(store,db,fid,dict(plan,paused=True,params=params))
        db.execute("DELETE FROM cd_release")
        store._execute(db,"INSERT INTO cd_release VALUES(?,?)",(release["id"], release["version"]))
    if release["internal"]:
        file = ROOT_DIR/"extensions/private-registry.json"
        src = json.loads(file.read_text())["registryId"]
        store.save_registry_source(src, {"kind":"local_dir", "name":"本机业务积木","url":"extensions/private-registry.json"})


class Runtime(Host):
    def __init__(self, port=28610):
        self.release = r = json.loads((ROOT_DIR / "release.json").read_text("utf-8"))
        root = Path(os.environ.get("CANVASDESK_DATA") or ROOT_DIR / "data")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory=access.Directory(root)
        if r.get("protected") and not self.directory.enabled(r["id"]):
            initial=os.environ.get("CANVASDESK_ADMIN_PASSWORD")
            if not initial:
                raise RuntimeError("首次运行团队版请设置 CANVASDESK_ADMIN_PASSWORD 初始化独立管理员。")
            self.directory.start(r["id"], initial)
        if r.get("protected") and r.get("system"):
            with closing(self.directory.connect()) as db, db:
                policy.install(db, r["id"], r["version"], r["system"])
        linked = r["mode"] == "link"
        if linked:
            url = os.environ.get("CANVASDESK_ORIGINAL_DATABASE","")
            pg = url.startswith(("postgres://","postgresql://"))
            if pg != (r["engine"] == "postgresql") or (not pg and not
                    (url.startswith("sqlite:////") and Path(url[10:]).is_file())):
                raise RuntimeError("请显式指定原库 CANVASDESK_ORIGINAL_DATABASE，不自动创建空库。")
            self.store = CanvasStore(url, namespace="cd_"+r["id"] if pg else "", initialize=False)
        else:
            self.store = CanvasStore("sqlite:///"+str(root/"application.db"), seed_demo=False)
        ledger.initialize(self.store)
        flows.initialize(self.store)
        if not linked:
            restore(self.store, r, root)
        self.document_location = (root/"source-documents.db", r["id"])
        source_docs.install(self.document_location[0], r, ROOT_DIR)
        if r.get("connectors") is not None:
            self.store = self.store.pinned_connectors(r["connectors"], self.document_location)
        if os.environ.get("CANVASDESK_CONTAINER") == "1":
            self.bind="0.0.0.0"
        self.main=self.listener(port)
        self.stop_timers=threading.Event()
        self.timers=None
        if not linked:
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
