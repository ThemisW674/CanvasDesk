"""Offline contract tests. All projects, uploads, identities and model outputs are fixtures."""
import copy
import json
import secrets
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import community, design_hub, designs, submission
from server.projects import ProjectCenter
from scripts.preview_design_hub import demo_reply, sandbox
from scripts.start_gallery_relay import listen


def request(center, route="/design-hub", data=None, dedicated=None, status=200):
    code, _, body = center.route(dedicated, "POST" if data is not None else "GET", route,
                                 json.dumps(data).encode())
    assert code == status, (code, body[:160])
    return json.loads(body) if status < 300 else {}


@contextmanager
def gallery_relay(source):
    with listen(get_kit=source) as relay:
        worker = threading.Thread(target=relay.serve_forever, daemon=True)
        worker.start()
        try:
            yield "http://127.0.0.1:"+str(relay.server_port)
        finally:
            relay.shutdown()
            worker.join(timeout=3)


class DesignTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="cd-design-tests-")
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.kit = designs.bundled()
        self.design = self.kit["templates"][0]["design"]
        self.doc = dict(kind="template", title="进度复核", note="按状态汇总", design=self.design)

    def test_whitelist(self):
        self.assertEqual(len(self.kit["samples"]), 16)
        self.assertEqual(len(self.kit["templates"]), 8)
        self.assertEqual(sum(len(t["titles"]) for t in self.kit["templates"]), 24)
        for extra in (dict(dataSourceId="source"), dict(rows=[]), dict(code="code"), dict(sql="select"),
                      dict(style={"text":"data"}), dict(paint={"whole":{"bg":"url(test)"}}),
                      dict(at={"x":-1,"y":1,"width":2}), dict(target=1), dict(skin="T99"), dict(agg="count"),
                      dict(controls=[dict(mode="button",zone="row1-right",action="write")])):
            design = copy.deepcopy(self.design)
            design["pages"][0][0].update(extra)
            with self.assertRaises(ValueError):
                submission.content(dict(self.doc, design=design))
        for extra in (dict(filename="x"), dict(image="abc"), dict(tones=[0]*575), dict(tones=[False]*576),
                      dict(email="a"), dict(head="main")):
            with self.assertRaises(ValueError):
                submission.content(dict(self.doc, **extra))
        for colors in (["#123456"]*3, ["bad"]*4):
            copy_kit = copy.deepcopy(self.kit)
            copy_kit["templates"][0]["stateColors"] = colors
            with self.assertRaises(ValueError):
                designs.check_kit(copy_kit)
        for bad in (dict(preset="future"), dict(version=2), dict(params={"field":"real","trigger":"input"}),
                    dict(span=0), dict(name="<iframe>"), dict(file="entry.js")):
            spec = copy.deepcopy(self.kit)
            spec["samples"][0].update(bad)
            with self.assertRaises(ValueError):
                designs.check_kit(spec)

    def test_studio_labels_and_icons_are_scoped(self):
        kit=copy.deepcopy(self.kit)
        item=kit["templates"][0]
        symbol={"key":"round-page","shape":"round","d":"M6 4H18V20Z"}
        item["symbols"]=[symbol]*(1+len(item["titles"]))
        item["examples"]={"topics":[["栏目","采访","报道","配图"]]*6,"estimates":[6]*6}
        designs.check_kit(kit,studio=True)
        with self.assertRaises(ValueError):
            designs.check_kit(kit)
        for change in ({"symbols":[symbol]}, {"symbols":[dict(symbol,d="<svg/>")]*len(item["symbols"])},
                       {"examples":dict(item["examples"],estimates=[-1]*6)},
                       {"examples":dict(item["examples"],topics=[["栏目","https://host","b","c"]]*6)}):
            bad=dict(kit,templates=[dict(item,**change)])
            with self.assertRaises(ValueError):
                designs.check_kit(bad,studio=True)

    def test_anonymous_rebuild(self):
        shape = dict(self.design,home=0,pages=[[
            dict(kind="filters", span=4, target=2, controls=[dict(mode="field", zone="row1-left")]),
            dict(kind="filters", span=8, target=2, controls=[
                {"mode":"search", "zone":"row1-left", "from":[0,0]},
                dict(mode="button",zone="row1-right")]),
            dict(kind="table",span=12,paint={"head":{"bg":"#123456"}},style=dict(fontPx=16,corner=9)),
            dict(kind="placeholder",span=12)]],
            frames=[dict(groups=[dict(members=[0,1],weights=[4,8],axis="row",span=12,view="inline",
                                      at=dict(x=1,width=11,y=0))],insets=dict(left=4,right=6,top=0,bottom=12))])
        pages, _ = designs.build({"design":shape}, "new_model")
        p = pages["workspace_home"]
        a,b,t,other = p["blocks"]
        self.assertEqual(p["blockGroups"][0]["members"],[a["id"],b["id"]])
        self.assertEqual(p["freeLayout"][0]["key"], "g:"+p["blockGroups"][0]["id"])
        self.assertEqual(p["canvasInsets"]["left"],4)
        self.assertEqual(b["config"]["controls"][0]["fieldFrom"],a["config"]["controls"][0]["id"])
        self.assertEqual(b["config"]["controls"][1]["action"],"none")
        self.assertEqual(t["config"]["dataSourceId"],"new_model")
        self.assertEqual(t["config"]["fontPx"],16)
        self.assertEqual(other["type"],"text-block")
        shape["frames"][0]["groups"][0]["members"]=[1,1]
        with self.assertRaises(ValueError):
            designs.check_design(shape)

    def test_ai_input_and_failure(self):
        doc = submission.content(dict(self.doc,kind="pr",head="feature/example",tones=[5]*576,
            note="sample@example.org\n15800000000\nhttps://example.test\npassword=secret-value"))
        with patch("server.model_client.reply", side_effect=demo_reply) as ai:
            result = submission.inspect_draft(None,"cli",doc)
            self.assertEqual(result["suggested"]["design"],doc["design"])
            prompt = ai.call_args.args[2][1]["content"]
            for private in ("example", "tones", "secret-value", "15800000000", "://", "skin"):
                self.assertNotIn(private,prompt)
        with patch("server.model_client.reply",return_value='{"verdict":"pass","code":true}'):
            with self.assertRaises(ValueError):
                submission.inspect_draft(None,"cli",doc)
        with self.assertRaises(ValueError):
            submission.content(dict(doc,head="../invalid"))

    def test_receiver(self):
        users = {k:dict(key=secrets.token_hex(32),role="member" if k=="guest" else "reviewer")
                 for k in ("author","admin","guest")}
        inbox=community.Inbox(self.path/"inbox.db",users)
        def do(who,action,**args):
            return inbox.request(users[who]["key"],dict(op=action,**args))
        post=dict(doc=self.doc,ticket=secrets.token_hex(16),confirm=True)
        idx=do("author","submit",**post)["id"]
        self.assertEqual(do("author","submit",**post)["id"],idx)
        with self.assertRaises(ValueError):
            do("author","submit",**dict(post,doc=dict(self.doc,title="不同稿件")))
        confirm=dict(id=idx,confirm=True)
        with self.assertRaises(PermissionError):
            do("guest","detail",id=idx)
        with self.assertRaises(PermissionError):
            do("guest","list",scope="review")
        with self.assertRaises(PermissionError):
            do("author","inspect",**confirm)
        with self.assertRaises(ValueError):
            do("admin","inspect",verdict="pass",**confirm)
        with self.assertRaises(RuntimeError):
            do("admin","inspect",**confirm)
        inbox.review=lambda _:dict(verdict="review",reason="请复核")
        do("admin","inspect",**confirm)
        with self.assertRaises(ValueError):
            do("admin","decide",state="featured",remark="",**confirm)
        inbox.review=lambda _:dict(verdict="pass",reason="可审核")
        do("admin","inspect",**confirm)
        with self.assertRaises(PermissionError):
            do("author","decide",state="featured",remark="",**confirm)
        do("admin","decide",state="featured",remark="内部意见",**confirm)
        self.assertEqual(len(do("guest","list",scope="showcase")["entries"]),1)
        detail=do("guest","detail",id=idx)
        self.assertFalse(detail["remark"] or detail["author"])
        do("author","withdraw",**confirm)
        self.assertFalse(do("guest","list",scope="showcase")["entries"])
        with closing(sqlite3.connect(inbox.path)) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT action FROM history ORDER BY rowid")],
                             ["submit","ai-review","ai-pass","featured","withdraw"])

    def test_client_and_runtime_isolation(self):
        with closing(ProjectCenter(self.path,0)) as center:
            center.stop_timers.set()
            center.community_profile = None
            def post(op, **params):
                return request(center,data=dict(op=op,**params))
            self.assertFalse(request(center)["connection"])
            self.assertFalse(post("samples")["samples"])
            rev=post("mount",revision="",kit="builtin",confirm=True)["revision"]
            with self.assertRaises(ValueError):
                post("mount",revision="",kit=None,confirm=True)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                port=sock.getsockname()[1]
            created=post("create",project=dict(name="空白清单",engine="sqlite",gallery={"kit":"service"},
                                               confirm=True,revision=rev,port=port))
            pid=created["id"]
            path="/p/"+pid+"/"
            self.assertEqual(request(center,path+"edit/design-hub",dedicated=pid)["revision"],rev)
            self.assertEqual(request(center,path+"edit/application")["home"],"workspace_home")
            request(center,path+"run/design-hub",status=404)
            self.assertNotIn(b'const designHub=', center.route(None,"GET",path+"run",b"")[2])
            post("mount",revision=rev,kit=None,confirm=True)
            self.assertFalse(post("samples")["samples"])
            self.assertEqual(len(request(center,path+"run/api/v1/pages")["pages"]),3)
            with closing(sqlite3.connect(self.path/(pid+".db"))) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM cd_model_rows").fetchone()[0],0)
            request(center,path+"publish",dict(mode="clean",confirm=True),status=201)
            self.assertNotIn(b'const designHub=',center.route(None,"GET",path+"v1",b"")[2])
            request(center,path+"v1/design-hub",status=404)

    def test_public_gallery_contract(self):
        for address in ["", "https://desk.test?x=2", "https://desk.test/#", "https://me@desk.test",
                        "http://desk.test", "http://127.0.0.1:80", "file:///local", "https://desk.test/../a",
                        "https://desk.test:0", "https://desk.test:bad", "https://desk.test:"]:
            with self.subTest(address=address), self.assertRaises(ValueError):
                design_hub.gallery_url(address)
        self.assertEqual(design_hub.gallery_url("https://mirror.test/gallery/"),
                         "https://mirror.test/gallery"+design_hub.RELAY_PATH)
        with patch.object(design_hub.request, "build_opener") as build:
            open_url = build.return_value.open
            response = open_url.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = submission.encode(self.kit)
            self.assertEqual(design_hub.public_kit(), self.kit)
            req = open_url.call_args.args[0]
            self.assertEqual(req.full_url, design_hub.GITHUB_KIT)
            self.assertEqual(req.get_method(), "GET")
            self.assertIsNone(req.data)
            self.assertEqual(req.get_header("Accept"), "application/vnd.github.raw+json")
            self.assertEqual(set(k.lower() for k, v in req.header_items()), {"accept", "user-agent"})
            self.assertEqual(build.call_args.args[0].proxies, {})
            self.assertIsInstance(build.call_args.args[1], design_hub.NoRedirect)
            for data in [b"null", b"<html>", b"x"*(design_hub.KIT_LIMIT+1),
                         submission.encode(dict(self.kit, rows=[1]))]:
                response.read.return_value = data
                with self.assertRaises(ValueError):
                    design_hub.public_kit()
                response.read.assert_called_with(design_hub.KIT_LIMIT+1)
            for code, message in [(404, "尚未提供"), (429, "限制访问"), (302, "暂不可用")]:
                open_url.side_effect = HTTPError(req.full_url, code, "test", {}, None)
                with self.assertRaisesRegex(ValueError, message):
                    design_hub.public_kit()

    def test_readonly_relay(self):
        upstream = Mock(return_value=self.kit)
        with gallery_relay(upstream) as base:
            path = base+design_hub.RELAY_PATH
            local = design_hub.request.build_opener(design_hub.request.ProxyHandler({}))
            for tail, headers, code in [("?other=1", {}, 404), ("", {"Authorization":"test"}, 400),
                                        ("", {"Cookie":"private"}, 400)]:
                with self.assertRaises(HTTPError) as caught:
                    local.open(design_hub.request.Request(path+tail, headers=headers), timeout=2)
                self.assertEqual(caught.exception.code, code)
                caught.exception.close()
            upstream.assert_not_called()
            for _ in range(2):
                self.assertEqual(design_hub.public_kit(base), self.kit)
            upstream.assert_called_once_with()

    def test_relay_failure_messages_and_retry_delay(self):
        for code, message in [(404, "尚未提供"), (403, "限制访问"), (429, "限制访问"), (502, "暂不可用")]:
            failure = design_hub.GallerySourceError(code) if code != 502 else ValueError("offline")
            upstream = Mock(side_effect=failure)
            with self.subTest(code=code), gallery_relay(upstream) as base:
                for _ in range(2):
                    with self.assertRaisesRegex(ValueError, message):
                        design_hub.public_kit(base)
                upstream.assert_called_once_with()

    def test_previous_library_without_origin(self):
        with closing(ProjectCenter(self.path, 0)) as center:
            center.stop_timers.set()
            center.community_profile = None
            state = dict(kit=self.kit, refs=[dict(name="参考", url="https://example.org")], drafts=[])
            revision = center.write_personal(design_hub.FILE, studio=state)["revision"]
            self.assertEqual(request(center)["kit"], self.kit)
            request(center, data=dict(op="mount", revision=revision, kit=self.kit, confirm=True))
            updated = request(center)
            self.assertEqual(updated["refs"], state["refs"])
            self.assertEqual(updated["origin"], {"via": "file"})

    def test_network_import_is_explicit_and_atomic(self):
        with closing(ProjectCenter(self.path, 0)) as center, patch.object(design_hub, "public_kit") as fetch:
            center.stop_timers.set()
            center.community_profile = None
            initial = request(center)
            data = dict(op="import-network", revision=initial["revision"], via="github", confirm=True)
            for args in [dict(confirm=False), dict(revision="stale"), dict(via="team", peer="nope"),
                         dict(via="relay"), dict(relay="https://mirror.test"), dict(via="other")]:
                with self.assertRaises(ValueError):
                    request(center, data=dict(data, **args))
            fetch.assert_not_called()
            fetch.return_value = self.kit
            data["revision"] = request(center, data=data)["revision"]
            fetch.assert_called_once_with(None)
            current = request(center)
            self.assertEqual(current["origin"], {"via":"github"})
            self.assertEqual(current["kit"], self.kit)
            fetch.side_effect = ValueError("断网")
            with self.assertRaisesRegex(ValueError, "断网"):
                request(center, data=data)
            self.assertEqual(request(center), current)

            def concurrent_edit(_):
                request(center, data=dict(op="add-ref", revision=data["revision"], confirm=True,
                                          ref=dict(name="参考", url="https://example.org/trial")))
                return dict(self.kit, name="过时请求")
            fetch.side_effect = concurrent_edit
            with self.assertRaisesRegex(ValueError, "其他窗口"):
                request(center, data=data)
            actual = request(center)
            self.assertEqual(actual["kit"], self.kit)
            self.assertEqual(actual["refs"][0]["name"], "参考")
            self.assertEqual(fetch.call_count, 3)

    def test_connection_policies(self):
        for url in ["http://example.test", "https://user:pass@example.org", "file:///tmp/a",
                    "https://example.org/?key=x","javascript:alert(1)","https://example.test\\@remote.test"]:
            for inbox in [True,False]:
                with self.assertRaises(ValueError):
                    design_hub.web_url(url,inbox)
        with self.assertRaises(ValueError):
            design_hub.web_url("https://127.0.0.1")
        self.assertEqual(design_hub.web_url("https://inbox.test:8443/gallery",True),"https://inbox.test:8443/gallery")

    def test_github_handoff_requires_confirmation(self):
        with sandbox() as team, patch("webbrowser.open",return_value=True) as launch:
            user=team["author"]
            user.community_profile["repo"]="example/CanvasDesk"
            cfg=request(user)
            peer=cfg["connection"]["peer"]
            for kind,path in [("pr","compare/main...feature/layout"),("issue","issues/new")]:
                doc=dict(kind=kind,title="一段不应传到网址的文字",note="仅团队可见")
                if kind=="pr":
                    doc["head"]="feature/layout"
                ticket=request(user,data=dict(op="save",revision=request(user)["revision"],confirm=True,doc=doc))
                receipt=request(user,data=dict(op="send",peer=peer,confirm=True,**ticket))
                action=dict(op="repository",id=receipt["id"],peer=peer,confirm=False)
                with self.assertRaises(ValueError):
                    request(user,data=action)
                launch.assert_not_called()
                request(user,data=dict(action,confirm=True))
                launch.assert_called_once_with("https://github.com/example/CanvasDesk/"+path)
                launch.reset_mock()

    def test_author_and_team(self):
        with sandbox() as team:
            author,admin=team["author"],team["reviewer"]
            cur=request(author)
            self.assertNotIn(author.community_profile["key"],repr(cur))
            key=cur["connection"]["peer"]
            ticket=request(author,data=dict(op="save",revision="",doc=self.doc,confirm=True))
            payload=dict(op="send",peer=key,**ticket,confirm=True)
            with self.assertRaises(ValueError):
                request(author,data=dict(payload,confirm=False))
            with self.assertRaises(ValueError):
                request(author,data=dict(payload,peer="different"))
            with patch.object(design_hub,"remote",side_effect=ValueError("断网")):
                with self.assertRaises(ValueError):
                    request(author,data=payload)
            self.assertEqual(request(author)["drafts"][0]["id"],ticket["id"])
            receipt=request(author,data=payload)
            self.assertFalse(request(author)["drafts"])
            cfg=request(admin)["connection"]
            def review(op, **kwargs):
                return request(admin,data=dict(op=op,peer=cfg["peer"],**kwargs))
            self.assertEqual(len(review("kit")["kit"]["samples"]),16)
            with self.assertRaises(ValueError):
                review("inspect",id=receipt["id"],confirm=True,verdict="pass")
            self.assertEqual(review("inspect",id=receipt["id"],confirm=True)["verdict"],"pass")
            review("decide",id=receipt["id"],state="featured",remark="",confirm=True)
            self.assertEqual(review("list",scope="showcase")["entries"][0]["id"],receipt["id"])


if __name__ == "__main__":
    unittest.main()
