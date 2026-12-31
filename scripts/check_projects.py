"""Use only a disposable server for CANVASDESK_TEST_PG. Tests create new schemas."""
import json
import os
import socket
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.projects import ProjectCenter, ProjectError


class ProjectTest(unittest.TestCase):
    def test_upgrade_and_trial(self):
        with tempfile.TemporaryDirectory() as directory:
            db = sqlite3.connect(Path(directory) / "catalog.db")
            db.executescript("""
                CREATE TABLE projects(id TEXT PRIMARY KEY, name TEXT, engine TEXT, port INTEGER, created TEXT);
                CREATE TABLE releases(project TEXT, version INTEGER, mode TEXT, storage TEXT, pages TEXT, created TEXT);
                INSERT INTO projects VALUES ('original','旧项目','sqlite',NULL,'2026');
                INSERT INTO releases VALUES ('original',1,'link','original','{}','2026');
            """)
            db.close()
            center = ProjectCenter(directory, 0)
            try:
                status, _, page = center.route(None, "GET", "/", b"")
                self.assertEqual(status, 200)
                self.assertIn(b'"view": "trial"', page)
                self.assertIn(b'id="canvasGrid"', page)
                self.assertIn(b'id="createProject"', page)
                self.assertEqual(list(center.stores), [])
                listing = json.loads(center.route(None, "GET", "/projects", b"")[2])["projects"]
                self.assertEqual(len(listing), 1)
                self.assertEqual(listing[0]["name"], "旧项目")
                self.assertEqual(listing[0]["versions"][0]["version"], 1)
            finally:
                center.close()

    def test_trial_drafts(self):
        with tempfile.TemporaryDirectory() as directory:
            center = ProjectCenter(directory, 0)
            try:
                model = dict(name="客户", fields=[dict(key="name", label="名称", type="text")])
                flow = dict(name="定时记录", nodes=[dict(type="log")], defaults={},
                            schedule=dict(kind="interval", seconds=120))
                request = dict(name="体验", engine="sqlite", drafts=dict(model=model, flow=flow))
                def save(revision, draft):
                    payload = json.dumps(dict(revision=revision, draft=draft)).encode()
                    return json.loads(center.route(None, "POST", "/trial-drafts", payload)[2])["revision"]
                draft = dict(current="aa", pages={"aa": {}}, application={}, studio=dict(model=[model], flow=[]))
                rev = save("", draft)
                self.assertEqual(center.read_drafts()["draft"], draft)
                with self.assertRaises(ProjectError):
                    save("", None)
                save(rev, None)
                self.assertIsNone(center.read_drafts()["draft"])
                def create():
                    return json.loads(center.route(None, "POST", "/projects", json.dumps(request).encode())[2])
                flow["nodes"] = [dict(type="record")]
                with self.assertRaises(ProjectError):
                    create()
                self.assertFalse(center.stores)
                flow["nodes"] = [dict(type="log")]
                request["drafts"] = dict(model=[model, model], flow=[flow, dict(flow, name="复核")])
                with self.assertRaises(ProjectError):
                    create()
                request["drafts"]["model"][1] = dict(model, name="产品")
                for dedicated in (False, True):
                    if dedicated:
                        with socket.socket() as sock:
                            sock.bind(("127.0.0.1", 0))
                            request["port"] = sock.getsockname()[1]
                    result = create()
                    self.assertEqual(result["id"] in center.ports, dedicated)
                    db = sqlite3.connect(Path(directory)/(result["id"]+".db"))
                    try:
                        self.assertCountEqual(db.execute("SELECT name FROM cd_models").fetchall(), [("客户",), ("产品",)])
                        plan, due = db.execute("SELECT plan,next_at FROM cd_schedules").fetchone()
                        self.assertTrue(json.loads(plan)["paused"])
                        self.assertFalse(due)
                        self.assertFalse(db.execute("SELECT * FROM cd_runs").fetchall())
                    finally:
                        db.close()
            finally:
                center.close()

    def test_sqlite(self):
        self.exercise("sqlite", "")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"), "需要临时 PostgreSQL 实例")
    def test_postgres(self):
        self.exercise("postgresql", os.environ["CANVASDESK_TEST_PG"])

    def exercise(self, engine, pg):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        center = ProjectCenter(temp.name, 0, pg)
        self.addCleanup(lambda: center.close())
        self.assertEqual(center.main.server_address[0], "127.0.0.1")

        def request(path, data=None, method=None, status=200):
            code, _, body = center.route(None, method or ("GET" if data is None else "POST"),
                                         path, json.dumps(data).encode())
            self.assertEqual(code, status, body[:150])
            return json.loads(body)

        project = {"name": "隔离验证", "engine": engine}
        initial = {"id": "test", "name": "初稿", "blocks": []}
        config = dict(name=project["name"], home="test", layout="top", theme="pine",
                      menu=[dict(id="test", group="业务", label="第一张表")],
                      fields=[dict(key="year", type="number", label="年度", value=2026)])
        pid = request("/projects", dict(project, application=config, pages={"test": initial}), status=201)["id"]
        base = "/p/" + pid + "/"
        self.assertEqual(request("/projects")["projects"][0]["url"], center.home + base[1:])
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        other = dict(project, port=port, demo=True)
        request("/projects", other, status=201)
        with self.assertRaises(ProjectError):
            request("/projects", other)
        with self.assertRaises(ProjectError):
            request(base + "publish", {"mode": "link"})

        def api(view, endpoint):
            return base + view + "/api/v1/" + endpoint

        def names(view):
            return sorted(r["name"] for r in request(api(view, "datasources/ds_projects/query"), {})["rows"])

        def write(view, name):
            payload = dict(name=name, org="测试中心", budget=15, actual=5, metric=2.52,
                           cycle="Q3", grade="A+", category="核心战略", team="总部一组", status="待启动")
            request(api(view, "actions/write:projects.create"), {"payload": payload})

        self.assertEqual(names("run"), [])
        write("run", "A")
        self.assertEqual(request(api("run", "pages"))["pages"]["test"], initial)
        with self.assertRaises(ProjectError):
            request(base + "edit/application", dict(config, home="missing"), "PUT")
        request(base + "run/application", config, "PUT", 403)
        reviews = "capabilities/reviews"
        review = dict(block="extractor", mode="rule_engine", extracted={"budget": 60},
                      fields={"budget": 80, "actual": 20}, formula="[actual] / [budget] * 100", result=25)
        request(api("run", reviews), review, status=400)
        request(api("run", reviews), dict(review, confirmed=True, rawText="不应保存原文"))
        private = (Path(__file__).resolve().parents[1] / "extensions/private-registry.json").is_file()
        if private:
            files = request("/library")["files"]
            self.assertFalse(any(key.endswith((".py", ".sql")) for key in files))
            entry = next(i for i in json.loads(files["private-registry.json"])["items"]
                         if i["id"] == "cap_special_biz_studio")
            request(api("run", "library/enable"), entry, status=403)
            request(api("edit", "library/enable"), dict(entry, sha256="bad"), status=400)
            request(api("edit", "library/enable"), entry)
            endpoint = "plugins/cap_special_biz_studio/actions/"
            body = dict(payload=dict(bond="样例一", issuer="甲", targetAmountYi=10))
            request(api("run", endpoint+"create_record"), body, status=400)
            request(api("run", endpoint+"create_record"), dict(body, confirmed=True))
        for category in ("composition", "look"):
            request(api("edit", "assets"), dict(id="saved_"+category, name=category, category=category, payload={}))
        self.assertEqual(len(request(api("edit", "assets"))["assets"]), 2)
        for version, mode in enumerate(("clean", "copy", "link"), 1):
            result = request(base + "publish", {"mode": mode, "confirm": True}, status=201)
            self.assertEqual(result["version"], version)
            self.assertEqual([a["category"] for a in request(api("v"+str(version), "assets"))["assets"]], ["look"])
            if mode != "link":
                with sqlite3.connect(center.catalog) as db:
                    key = db.execute("SELECT storage FROM releases WHERE project=? AND version=?", (pid, version)).fetchone()[0]
                self.assertEqual([a["category"] for a in center.store(engine, key).list_assets()], ["look"])
        request(api("edit", "pages/test"), {"name": "新稿", "blocks": []}, "PUT")
        request(api("v3", "pages/test"), {"blocks": []}, "PUT", 403)
        update = dict(config, layout="board", name="新版</script><script>bad()", theme="paper", fields=[])
        result = request(base + "edit/application", update, "PUT")
        self.assertEqual(result["revision"], 1)
        self.assertNotIn("</script><script>bad()", center.route(None, "GET", base + "run", b"")[2].decode())
        with self.assertRaises(ProjectError):
            request(base + "edit/application", config, "PUT")
        request(base + "v3/application", config, "PUT", 403)
        write("v2", "B")
        write("v3", "C")
        write("edit", "D")
        center.close()
        center = ProjectCenter(temp.name, 0, pg)
        self.assertEqual(names("v1"), [])
        self.assertEqual(names("v2"), ["A", "B"])
        self.assertEqual(names("run"), ["A", "C", "D"])
        self.assertEqual(names("v3"), names("run"))
        for view in ("v1", "v2", "v3", "run"):
            count = 0 if view == "v1" else 1
            history = request(api(view, reviews+"?block=extractor"))["history"]
            self.assertEqual([item["payload"] for item in history], [review] * count)
            if private:
                records = request(api(view, endpoint+"list_records"), {})["result"]
                self.assertEqual(records["summary"]["count"], count)
            app = request(base + view + "/application")
            self.assertEqual(app, result if view == "run" else dict(config, revision=0))
            name = request(api(view, "pages"))["pages"]["test"]["name"]
            self.assertEqual(name, "新稿" if view == "run" else "初稿")
        dedicated = request("/projects")["projects"][0]
        with urlopen(dedicated["url"] + "run/api/v1/pages", timeout=5) as response:
            self.assertEqual(json.load(response)["pages"], {})
        self.assertEqual(center.route(dedicated["id"], "GET", base + "run", b"")[0], 404)


if __name__ == "__main__":
    unittest.main()
