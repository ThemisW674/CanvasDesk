"""Only use a disposable PostgreSQL instance in CANVASDESK_TEST_PG."""
import base64
import io
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server.projects import ProjectCenter, ProjectError


class StudioTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.center=ProjectCenter(tmp.name,0,os.getenv("CANVASDESK_TEST_PG",""))
        self.addCleanup(self.center.close)

    def call(self, path, body=None, status=200, **kwargs):
        code, mime, data=self.center.route(None,"POST" if body is not None else "GET",path,json.dumps(body).encode(),**kwargs)
        self.assertEqual(code,status,data[:200])
        return json.loads(data) if mime.startswith("application/json") else data

    def setup_project(self, engine="sqlite"):
        p=self.call("/projects",dict(name="测试",engine=engine),201)
        self.pid=p["id"]
        self.base="/p/"+self.pid+"/"
        self.edit=self.base+"edit/api/v1/"
        self.run=self.base+"run/api/v1/"

    def test_agent(self):
        self.setup_project()
        state=dict(page="lab",revision="r1",sources=["ds_projects"],rows=["private"],
                   blocks=[dict(id="calc",type="custom-code",config=dict(serverPy="private"))],
                   links=[dict(relation="filter",payload="private")])
        path=self.edit+"agent/"
        request=dict(state=state,confirmed=True,mode="read")
        self.call(self.run+"agent/start",request,403)
        auth=self.call(path+"start",request)
        file=Path(auth["config"]["args"][-1])
        key=json.loads(file.read_text())
        self.assertNotIn(key["key"],json.dumps(auth))

        def tool(name, args=None, status=200):
            return self.call("/_agent",dict(key,name=name,arguments=args or {}),status)

        snapshot=tool("canvas_inspect")
        self.assertNotIn("private",json.dumps(snapshot))
        self.assertIn("add_search",tool("block_catalog")["operations"])
        proposal=dict(revision="r1",changes=[dict(op="rename_page",title="新标题")])
        tool("canvas_propose",proposal,400)
        auth=self.call(path+"start",dict(request,mode="propose"))
        tool("canvas_inspect",status=400)
        key=json.loads(file.read_text())
        for op in (dict(op="eval"), dict(op="rename_page",title="<script>"),
                   dict(op="resize",id="tbl",span=13),dict(op="rename_page",title="x",extra=True)):
            tool("canvas_propose",dict(proposal,changes=[op]),400)
        tool("canvas_propose",dict(proposal,revision="old"),400)
        pending=tool("canvas_propose",proposal)
        self.assertEqual(pending["status"],"pending")
        tool("canvas_propose",proposal,400)
        self.assertNotIn("lab",self.call(self.edit+"pages")["pages"])
        sync=dict(tab=auth["tab"],state=state)
        self.assertEqual(self.call(path+"sync",sync)["pending"]["id"],pending["id"])
        state["revision"]="r2"
        self.assertEqual(self.call(path+"sync",sync)["status"],"conflict")
        self.assertEqual(tool("proposal_status")["status"],"conflict")
        accepted=tool("canvas_propose",dict(proposal,revision="r2"))
        for decision in ("applied","undone"):
            self.call(path+"decision",dict(sync,id=accepted["id"],decision=decision))
            self.assertEqual(tool("proposal_status")["status"],decision)
        self.center.agent.sessions[self.pid]["seen"]-=31
        tool("canvas_inspect",status=400)
        self.call(path+"stop",dict(tab=auth["tab"]))
        self.assertFalse(file.exists())
        tool("canvas_inspect",status=400)

    def test_assistant(self):
        self.setup_project()
        path=self.edit+"agent/ask"
        state=dict(page="lab",revision="r1",rows=["private"],blocks=[
            dict(id="tbl",type="fin-grid",config={"secret":"private"})])
        data=dict(state=state,prompt="检查当前画布",provider="cli",mode="question",confirmed=True)
        self.call(self.run+"agent/ask",data,403)
        with patch("server.model_client.codex_command",return_value=["codex"]), \
             patch("server.model_client.subprocess.run") as run,patch("server.ai_gateway.request_json") as send:
            run.return_value.stdout=b"Hello"
            with self.assertRaises(ValueError):
                self.call(path,dict(data,confirmed=False))
            run.assert_not_called()
            self.assertEqual(self.call(path,data)["answer"],"Hello")
            args,kw=run.call_args
            self.assertIn("read-only",args[0])
            self.assertNotIn(data["prompt"],args[0])
            self.assertNotIn(b"private",kw["input"])
            self.assertNotIn("OPENAI_API_KEY",kw["env"])
            run.side_effect=subprocess.CalledProcessError(1,["codex"])
            with self.assertRaises(ValueError):
                self.call(path,data)
            send.assert_not_called()
        api=self.edit+"ai/"
        proposal=dict(answer="增加搜索框",changes=[dict(op="add_search",id="find",title="名称",target="tbl")])
        cfg=dict(baseUrl="https://example.test/v1",model="sample",apiKey="unit-only")
        self.call(api+"config",cfg)
        req=dict(data,provider="api",mode="proposal")
        with patch("server.ai_gateway.request_json") as send:
            send.return_value=dict(choices=[dict(message=dict(content=json.dumps(proposal)))])
            self.assertEqual(self.call(path,req)["changes"],proposal["changes"])
            raw=send.call_args.args[0]
            self.assertEqual(raw.full_url,cfg["baseUrl"]+"/chat/completions")
            self.assertIn("messages",json.loads(raw.data))
            self.assertNotIn(b"private",raw.data)
            self.assertNotIn(b"unit-only",raw.data)
            self.call(api+"config",dict(baseUrl=cfg["baseUrl"]+"/responses"))
            send.return_value=dict(output=[dict(type="message",content=[
                dict(type="output_text",text=json.dumps(proposal))])])
            self.assertEqual(self.call(path,req)["changes"],proposal["changes"])
            raw=send.call_args.args[0]
            self.assertIn("input",json.loads(raw.data))
            self.assertFalse(json.loads(raw.data)["store"])
            self.assertEqual(raw.get_header("Authorization"),"Bearer unit-only")
            send.return_value["output"][0]["content"][0]["text"]='{"changes":[{"op":"delete"}],"answer":""}'
            with self.assertRaises(ValueError):
                self.call(path,req)
            new=dict(baseUrl="https://another.test/v1/responses",model="sample")
            self.call(api+"test",new)
            self.assertIsNone(send.call_args.args[0].get_header("Authorization"))
            self.call(api+"config",new)
            self.assertFalse(self.call(api+"config")["config"]["hasApiKey"])
        self.assertNotIn("lab",self.call(self.edit+"pages")["pages"])
        self.assertFalse(self.center.agent.path(self.pid).exists())

    def test_workbuddy(self):
        self.setup_project()
        api=self.edit+"agent/"
        state=dict(page="lab",revision="current",title="private")
        auth=self.call(api+"start",dict(state=state,confirmed=True,mode="read"))
        req=dict(tab=auth["tab"],revision="current",prompt="查看布局",confirmed=True)
        self.call(self.run+"agent/workbuddy",req,403)
        with patch("server.ai_gateway.request_json") as send:
            msg=self.call(api+"workbuddy",dict(req,copyOnly=True))["message"]
            self.assertIn("只能查看",msg)
            self.assertNotIn("private",msg)
            with self.assertRaises(ValueError):
                self.call(api+"workbuddy",dict(req,revision="old",token="once"))
            send.assert_not_called()
            send.return_value=dict(code=0,data=dict(online=False))
            with self.assertRaises(ValueError):
                self.call(api+"workbuddy",dict(req,token="once"))
            self.assertEqual(send.call_count,1)
            send.side_effect=[dict(code=0,data=dict(online=True)),dict(code=0,data=dict(message_id="sent"))]
            reply=self.call(api+"workbuddy",dict(req,token="once"))
            self.assertEqual(reply,dict(messageId="sent"))
            raw=send.call_args.args[0]
            self.assertEqual(raw.full_url,"https://www.workbuddy.cn/openapi/v2/localassistant/message")
            self.assertEqual(json.loads(raw.data),dict(content=msg,msg_type="text"))
            self.assertEqual(raw.get_header("Authorization"),"Bearer once")
            self.assertNotIn("once",json.dumps(self.center.agent.sessions))
            self.call(api+"stop",dict(tab=req["tab"]))
            with self.assertRaises(ValueError):
                self.call(api+"workbuddy",dict(req,copyOnly=True))

    def test_connector_starters(self):
        self.setup_project()
        def run(name, **opts):
            return self.call(self.edit+"connectors/"+name+"/run",dict(mode="preview",overrides=opts))
        self.assertEqual(run("conn_csv_paste_demo")["itemCount"],2)
        self.assertEqual(run("conn_csv_paste_demo",rawText="A,title,cat,state,12")["items"][0]["payload"]["value"],12)
        self.assertTrue(run("conn_rest_json_demo")["ok"])
        self.center.store("sqlite",self.pid).save_connector_adapter("conn_rest_json_demo",
            dict(endpointUrl="https://example.invalid",secretToken="test-only"))
        with patch("server.plugins.safe_http_fetch",return_value={"data":[{"id":"Q","name":"测试"}]}) as http:
            result=run("conn_rest_json_demo",liveFetch=True)
            self.assertEqual(result["items"][0]["title"],"测试")
            self.assertEqual(http.call_args.kwargs["headers"],{"Authorization":"test-only"})

    def test_source_document_review(self):
        self.setup_project()
        path=self.edit+"source-docs/"
        def upload(name,raw):
            return dict(name=name,content=base64.b64encode(raw).decode())
        text="GET https://example.invalid/items\nAuthorization: Bearer TEST_SECRET\nrate 是数值\n"
        note="只使用价格字段。"
        files=[upload("字段.md",text.encode())]
        with patch("server.model_client.codex_reply") as cli:
            info=self.call(path+"extract",dict(files=files,note=note))
            cli.assert_not_called()
            self.assertEqual(info["candidates"],["https://example.invalid/items"])
            self.assertIn("rate",info["excerpt"])
            self.assertNotIn("TEST_SECRET",info["excerpt"])
            self.assertNotIn("example.invalid",info["excerpt"])
            data=dict(prompt="提取字段",document=info["excerpt"],provider="cli",confirmed=True)
            self.call(path+"suggest",dict(data,confirmed=False),400)
            self.call(path+"suggest",dict(data,document="api_key: SECRET"),400)
            cli.assert_not_called()
            cli.return_value=json.dumps(dict(format="csv",path="",fields=[dict(source="rate",key="rate",label="价格",type="number")]))
            self.assertTrue(self.call(path+"suggest",dict(data,files=files))["plan"])
            self.assertIn("rate",str(cli.call_args))
            self.assertNotIn("TEST_SECRET",str(cli.call_args))
            self.assertNotIn(files[0]["content"],str(cli.call_args))
            cli.return_value='{"notice":"MCP only"}'
            self.call(path+"suggest",data,400)
            cli.return_value='{"adapterCode":"untrusted"}'
            self.call(path+"suggest",data,400)
        for invalid in ([upload("../a.md",b"a")],files*2,[upload("x.exe",b"test")],
                        [upload("x.docx",b"fake")],[upload("x.txt",b"x"*(2097152+1))]):
            self.call(path+"extract",dict(files=invalid),400)
        doc=io.BytesIO()
        with zipfile.ZipFile(doc,"w") as z:
            z.writestr("word/document.xml",'<document xmlns="test"><body><p><r><t>quote_field</t></r></p></body></document>')
        self.assertEqual(self.call(path+"extract",dict(files=[upload("quote.docx",doc.getvalue())]))["excerpt"],"quote_field")

    def test_document_packages(self):
        self.setup_project()
        store=self.center.store("sqlite",self.pid)
        plan=dict(format="csv",path="",fields=[dict(source="rate",key="rate",label="原值",type="number")])
        store.save_connector_adapter("quote",dict(adapterKind="mapped",adapterCode=json.dumps(plan),
            confirmed=True,importRows=True,rawText="rate\n12"))
        path=self.edit+"source-docs/"
        file=dict(name="contract.md",content=base64.b64encode(b"DOCUMENT_PRIVATE_SAMPLE").decode())
        draft=dict(id="quote",version="1.0.0",files=[file],note="接口说明",revision=0,confirmed=True)
        self.call(path+"save",dict(draft,confirmed=False),400)
        self.assertEqual(self.call(path+"save",draft)["revision"],1)
        self.call(path+"save",draft,400)
        self.call(path+"apply",dict(draft,revision=1,plan=plan,rawText="rate\n23"),400)
        for mode in ("clean","copy","link"):
            self.call(self.base+"publish",dict(mode=mode,confirm=True),201)
        self.call(path+"save",dict(draft,revision=1,files=[],note="开发新说明"))
        for version in (1,2,3):
            release=self.base+"v"+str(version)
            prefix=release+"/api/v1/source-docs/"
            current=self.call(prefix+"open",dict(id="quote"))
            self.assertEqual(current["files"],[file])
            self.assertEqual(current["note"],"接口说明")
            change=dict(draft,revision=1,plan=plan,rawText="rate\n23")
            self.call(prefix+"apply",dict(change,rawText="rate\nbad"),400)
            self.call(prefix+"apply",change)
            self.assertEqual(self.call(release+"/api/v1/datasources/ds_conn_quote/query",{})["rows"][0]["rate"],23)
            self.assertEqual(store.query_datasource("ds_conn_quote")["rows"][0]["rate"],12)
            self.call(prefix+"restore",dict(draft,revision=2))
            self.assertFalse(self.call(prefix+"open",dict(id="quote"))["local"])
            self.assertEqual(self.call(release+"/api/v1/datasources/ds_conn_quote/query",{})["total"],int(version!=1))
            pkg=release+"/package"
            with zipfile.ZipFile(io.BytesIO(self.call(pkg,dict(confirm=True,data=version==2)))) as z:
                self.assertNotIn("connector-documents.json",z.namelist())
                self.assertFalse(any(file["content"].encode() in z.read(n) for n in z.namelist()))
            with zipfile.ZipFile(io.BytesIO(self.call(pkg,dict(confirm=True,documents=True,data=version==2)))) as z:
                self.assertIn("connector-documents.json",z.namelist())
                self.assertNotIn(file["content"].encode(),z.read("release.json"))
                self.assertFalse({"server/agent.js","server/agent.py","server/assistant.py"}.intersection(z.namelist()))
                with tempfile.TemporaryDirectory() as root:
                    z.extractall(root)
                    env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_","PYTHON"))}
                    env["CANVASDESK_DATA"]=str(Path(root)/"installed")
                    if version==3:
                        env["CANVASDESK_ORIGINAL_DATABASE"]=store.database_url
                    subprocess.run([sys.executable,"-E","-s","-B","-c","""
from server.runtime import Runtime
import json
def post(verb,**data):
    status,_,body=app.route(None,"POST","/api/v1/source-docs/"+verb,json.dumps(dict(data,id="quote",version="1.0.0",confirmed=True)).encode())
    assert status==200,body[:180]
    return json.loads(body)
app=Runtime(0)
try:
    first=post("open")
    assert first["files"][0]["name"]=="contract.md"
    post("save",revision=first["revision"],files=[],note="本地更新")
    post("apply",revision=first["revision"]+1,plan=first["plan"],rawText="rate\\n25")
finally:
    app.close()
app=Runtime(0)
try:
    current=post("open")
    assert current["files"]==[] and current["note"]=="本地更新" and current["local"]
    assert app.store.query_datasource("ds_conn_quote")["rows"][0]["rate"]==25
    assert app.route(None,"POST","/api/v1/agent/ask",b"{}")[0]==403
finally:
    app.close()
"""],cwd=root,env=env,check=True,timeout=30)
            self.assertEqual(self.call(prefix+"open",dict(id="quote"))["files"],[file])
        self.assertEqual(self.call(path+"open",dict(id="quote"))["note"],"开发新说明")

    def test_ai_source(self):
        self.setup_project()
        plan=dict(format="csv", path="", fields=[dict(source="price",key="price",label="价格",type="number")])
        data=dict(provider="cli",confirmed=True,prompt="CSV 报价，price 数值",
                  endpointUrl="hidden-url",secretToken="hidden-token",rawText="hidden-value")
        self.call(self.run+"agent/source",data,403)
        with patch("server.model_client.codex_reply",return_value=json.dumps(plan)) as cli:
            self.assertEqual(self.call(self.edit+"agent/source",data)["plan"],plan)
            self.assertNotIn("hidden-",str(cli.call_args))
            for change in (dict(confirmed=False),dict(prompt="token=hidden-value"),dict(prompt="https://example.invalid")):
                with self.assertRaises(ValueError):
                    self.call(self.edit+"agent/source",dict(data,**change))
            self.assertEqual(cli.call_count,1)
            cli.return_value=json.dumps(dict(plan,code="untrusted"))
            with self.assertRaises(ValueError):
                self.call(self.edit+"agent/source",data)
        with patch("server.db.CanvasStore.get_ai_config_secret",return_value=dict(
                enabled=True,model="mock",baseUrl="https://example.invalid",apiKey="fake",temperature=0)), \
             patch("server.ai_gateway.call_chat_completion",return_value=dict(content=json.dumps(plan))) as api:
            self.assertEqual(self.call(self.edit+"agent/source",dict(data,provider="api"))["plan"],plan)
            self.assertNotIn("hidden-",str(api.call_args))
        path=self.edit+"connectors/preview"
        self.call(self.run+"connectors/preview",{},403)
        preview=self.call(path,dict(plan=plan,rawText="price\n0\n2.5"))
        self.assertEqual([r["price"] for r in preview["rows"]],[0,2.5])
        for raw in ("price\nnan","price\n1\nx","price\n","missing\n1","price\n"+"3\n"*301):
            self.call(path,dict(plan=plan,rawText=raw),400)
        self.assertFalse(any(r["kind"]=="connector" for r in self.call(self.edit+"datasources")["datasources"]))

    def test_connector_release(self):
        self.exercise_connector("sqlite")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"),"disposable PostgreSQL only")
    def test_connector_release_postgres(self):
        self.exercise_connector("postgresql")

    def exercise_connector(self,engine):
        self.setup_project(engine)
        store=self.center.store(engine,self.pid)
        def save(key, spec, status=200):
            code,_,body=self.center.route(None,"PUT",self.edit+"connectors/"+key,json.dumps(spec).encode())
            self.assertEqual(code,status,body[:150])
            return json.loads(body).get("connector")
        plan=dict(format="json",path="data.items",fields=[dict(source="rate",key="rate",label="利率",type="number")])
        cfg=dict(name="报价",adapterKind="mapped",adapterCode=json.dumps(plan),confirmed=True,importRows=True,
                 rawText='{"data":{"items":[{"rate":3.25}]}}')
        save("rates",dict(cfg,confirmed=False),400)
        save("rates",dict(cfg,endpointUrl="https://example.invalid/?access_token=bad"),400)
        save("rates",dict(cfg,secretToken="TOKEN_TEST_ONLY"))
        query="datasources/ds_conn_rates/query"
        self.assertEqual(self.call(self.run+query,{})["rows"][0]["rate"],3.25)
        save("rates",dict(cfg,rawText="[]"),400)
        change=save("rates",dict(cfg,authHeader="X-API-Key",secretToken="TOKEN_TEST_ONLY",expectedVersion="1.0.0"))
        self.assertEqual(change["version"],"1.0.1")
        self.assertEqual(change["history"][0]["authHeader"],"Authorization")
        self.assertNotIn("TOKEN_TEST_ONLY",str(change))
        save("rates",dict(cfg,expectedVersion="1.0.0"),400)
        adapter="def fetch_and_map(config, ctx):\n    return [{'recordId':'a','payload':{'n':12}}]"
        save("custom",dict(adapterCode=adapter))
        src="def handle(payload, ctx):\n    return ctx['run_connector']('custom','preview',{})['items'][0]['payload']"
        page=dict(id="lab",blocks=[dict(id="calc",type="custom-code",config=dict(serverPy=src))])
        self.call(self.edit+"pages/lab",dict(schema=page,expectedVersion=0))
        key=self.call(self.run+"pages")["pages"]["lab"]["blocks"][0]["config"]["serverKey"]
        req=dict(pageId="lab",blockId="calc",serverKey=key,payload={},confirmed=True)
        for mode in ("clean","copy","link"):
            self.call(self.base+"publish",dict(mode=mode,confirm=True),201)
        save("custom",dict(adapterCode=adapter.replace("12","19")))
        self.assertEqual(self.call(self.run+"blocks/run",req)["result"]["n"],19)
        save("rates",dict(cfg,endpointUrl="https://example.invalid/quotes",importRows=False))
        self.assertFalse(store.get_connector_adapter_secret("rates")["secretToken"])
        self.assertEqual(self.call(self.run+query,{})["total"],0)
        for num in (1,2,3):
            base=self.base+f"v{num}"
            root=base+"/api/v1/"
            self.assertEqual(self.call(root+"blocks/run",req)["result"]["n"],12)
            self.assertEqual(self.call(root+query,{})["total"],int(num!=1))
            self.assertNotIn("adapterCode",str(self.call(root+"connectors")))
            self.call(root+"connectors/custom/run",{},403)
            data=self.call(base+"/package",dict(confirm=True,data=num==2))
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                manifest=json.loads(z.read("release.json"))
                rec=next(c for c in manifest["connectors"] if c["id"]=="rates")
                self.assertEqual(rec["version"],"1.0.1")
                self.assertNotIn("history",rec)
                self.assertIn(rec["credentialEnv"],z.read("CONNECTORS.txt").decode())
                self.assertFalse(any(b"TOKEN_TEST_ONLY" in z.read(name) for name in z.namelist()))
                if num==2:
                    self.assertEqual(len(z.read("data/cd_source_data.jsonl").splitlines()),1)
                if engine=="sqlite":
                    with tempfile.TemporaryDirectory() as folder:
                        z.extractall(folder)
                        env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_","PYTHON"))}
                        if num==3:
                            env["CANVASDESK_ORIGINAL_DATABASE"]=store.database_url
                        subprocess.run([sys.executable,"-E","-s","-B","-c","""
from server.runtime import Runtime
from server.plugins import execute_connector_adapter
import json,os,sys
runtime=Runtime(0)
try:
    status,_,body=runtime.route(None,"POST","/api/v1/blocks/run",sys.argv[1].encode())
    assert status==200 and json.loads(body)["result"]["n"]==12,body
    s=runtime.store
    assert s.query_datasource("ds_conn_rates")["total"]==int(sys.argv[2])
    assert not execute_connector_adapter(s,"rates")["ok"]
    os.environ[sys.argv[3]]="LOCAL_TEST"
    assert execute_connector_adapter(s,"rates")["ok"]
    assert not execute_connector_adapter(s,"custom",runtime_overrides={"adapterCode":"pass"})["ok"]
    try:
        s.save_connector_adapter("custom",{})
        raise AssertionError("unlocked release")
    except ValueError:
        pass
finally:
    runtime.close()
""", json.dumps(req),str(int(num!=1)),rec["credentialEnv"]],cwd=folder,env=env,check=True,timeout=30)

    def test_runtime_code(self):
        self.exercise_code("sqlite")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"),"disposable PostgreSQL only")
    def test_runtime_code_postgres(self):
        self.exercise_code("postgresql")

    def exercise_code(self,engine):
        self.setup_project(engine)
        code = "def handle(payload, ctx):\n    return {'n': payload['value'] * 2, 'who': ctx['operator']}"
        block = dict(id="calc", type="custom-code", config=dict(serverPy=code))
        page = dict(id="lab", blocks=[block])
        save=self.edit+"pages/lab"
        self.call(save,dict(schema=page,expectedVersion=0))
        version=self.call(self.edit+"pages")["versions"]["lab"]
        self.call(save,dict(schema=page,expectedVersion=version))
        self.call(save,dict(schema=dict(page,name="stale"),expectedVersion=version),400)
        self.assertEqual(self.call(self.edit+"pages")["pages"]["lab"],page)
        self.call(self.run+"universal-code/run",dict(code=code),403)
        cfg=self.call(self.run+"pages")["pages"]["lab"]["blocks"][0]["config"]
        self.assertNotIn("serverPy",cfg)
        req=dict(pageId="lab",blockId="calc",serverKey=cfg["serverKey"],payload=dict(value=7),confirmed=True)
        endpoint="blocks/run"
        self.assertEqual(self.call(self.run+endpoint,req)["result"],dict(n=14,who="本机管理员"))
        self.call(self.run+endpoint,dict(req,confirmed=False),400)
        self.call(self.run+endpoint,dict(req,code=code),400)
        self.call(self.run+endpoint,dict(req,blockId="missing"),404)
        for category in ("code_template","button_script","wire_data"):
            self.call(self.edit+"assets",dict(category=category,id="test_"+category,name="样例",payload=dict(note="TEMPLATE_ONLY")))
        self.assertEqual(len(self.call(self.edit+"assets")["assets"]),3)
        self.assertEqual(self.call(self.run+"assets")["assets"],[])
        for mode in ("clean","copy","link"):
            self.call(self.base+"publish",dict(mode=mode,confirm=True),201)
        block["config"]["serverPy"]=code.replace("* 2","* 3")
        self.call(self.edit+"pages/lab",dict(schema=page))
        self.call(self.run+endpoint,req,409)
        from unittest.mock import patch
        fresh = self.call(self.run+"pages")["pages"]["lab"]["blocks"][0]["config"]
        with patch.dict(os.environ, CANVASDESK_ALLOW_BACKEND_PLUGINS="false"):
            self.call(self.run+endpoint,dict(req,serverKey=fresh["serverKey"]),400)
        for i in (1,2,3):
            v=self.base+"v"+str(i)
            self.assertEqual(self.call(v+"/api/v1/"+endpoint,req)["result"]["n"],14)
            with zipfile.ZipFile(io.BytesIO(self.call(v+"/package",dict(confirm=True)))) as doc:
                self.assertNotIn(b"TEMPLATE_ONLY",doc.read("release.json"))
                if i == 1:
                    self.assertFalse({"server/agent.py","server/assistant.py","server/agent.js"}.intersection(doc.namelist()))
                    # Import only the exported runtime, from a fresh directory without the builder.
                    with tempfile.TemporaryDirectory() as root:
                        doc.extractall(root)
                        env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_", "PYTHON"))}
                        subprocess.run([sys.executable, "-E", "-s", "-B", "-c", """
from server.runtime import Runtime
import json, sys
app = Runtime(0)
try:
    status, _, body = app.route(None, "POST", "/api/v1/blocks/run", sys.argv[1].encode())
    assert status == 200 and json.loads(body)["result"]["n"] == 14, body
    assert app.route(None, "POST", "/api/v1/universal-code/run", b"{}")[0] == 403
finally:
    app.close()
""", json.dumps(req)], cwd=root, env=env, check=True, timeout=30)
                self.assertEqual(json.loads(json.loads(doc.read("release.json"))["pages"])["lab"]["blocks"][0]["config"]["serverPy"],code)
        block["config"]["serverPy"]="bad syntax!"
        self.call(self.edit+"pages/lab",dict(schema=page))
        with self.assertRaises(ProjectError):
            self.call(self.base+"publish",dict(mode="copy",confirm=True))

    def test_schedule_upgrade(self):
        self.setup_project()
        fid=self.flow([dict(type="formula",expr="[x] * 2",key="n")],defaults={"x":3},seconds=300)
        with tempfile.TemporaryDirectory() as root:
            for version in (1,2):
                self.call(self.base+"publish",dict(mode="clean",confirm=True),201)
                buf=self.call(self.base+f"v{version}/package",dict(confirm=True))
                with zipfile.ZipFile(io.BytesIO(buf)) as z:
                    z.extractall(root)
                subprocess.run([sys.executable,"-E","-s","-B","-c","""
from server.runtime import Runtime
from server import flows
import json,sys
app=Runtime(0)
try:
    def call(path="",data=None,status=200):
        code,_,msg=app.route(None,"GET" if data is None else "POST","/api/v1/flows"+path,json.dumps(data).encode())
        assert code==status, msg[:200]
        return json.loads(msg)
    spec=call()["flows"][0]
    path="/"+sys.argv[1]+"/schedule"
    req=dict(confirmed=True,revision=1,schedule=dict(kind="interval",seconds=60),params={"x":7})
    if app.release["version"]==1:
        assert spec["schedule"]["kind"]=="manual"
        call(path,dict(req,params={"bad":0}),400)
        call(path,dict(req,params={"x":"wrong"}),400)
        call(path,req)
        assert flows.tick(app.store,2000000000)==1
    else:
        assert spec["schedule"]["seconds"]==60
        assert spec["defaults"]=={"x":7}
        assert call()["runs"][0]["fields"]["n"]==14
        call(path,dict(req,paused=True))
        assert flows.tick(app.store,2000000100)==0
finally:
    app.close()
""",fid],cwd=root,check=True,timeout=30,
                    env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_","PYTHON"))})


    def test_timing(self):
        from datetime import datetime
        from server import tasks
        now=datetime(2026,12,14,12,0,tzinfo=tasks.CST).timestamp()
        self.assertEqual(tasks.following(dict(kind="weekly",weekday=0,at="12:00"),now),now+7*86400)
        self.assertEqual(tasks.following(dict(kind="daily",at="18:00"),now),now+21600)
        for p in (dict(kind="interval",seconds=59),dict(kind="weekly",weekday=7,at="10:00"),dict(kind="daily",at="24:00")):
            with self.assertRaises(ValueError):
                tasks.plan(p)

    def test_automation(self):
        self.exercise_timer("sqlite")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"),"disposable PostgreSQL only")
    def test_automation_postgres(self):
        self.exercise_timer("postgresql")

    def exercise_timer(self,engine):
        from server import flows,ledger
        from concurrent.futures import ThreadPoolExecutor
        self.setup_project(engine)
        store=self.center.stores[self.pid]
        code="def handle(payload, ctx):\n    return {'double':payload['count']*2}"
        cfg=dict(serverPy=code)
        page=dict(id="demo",blocks=[dict(id="calc",type="custom-code",config=cfg)])
        self.call(self.edit+"pages/demo",dict(schema=page))
        ref=next(iter(self.call(self.edit+"flows")["blocks"]))
        mid=self.call(self.edit+"models",dict(name="清单",fields=[dict(key="value",label="数值",type="number")],confirmed=True))["id"]
        self.call(self.run+"models/"+mid,dict(op="insert",rows=[{"value":0},{"value":None},{"value":3}],revision=1,confirmed=True))
        nodes=[dict(type="summary",source=mid,column="value",missing=True,key="count"),dict(type="code",action=ref)]
        fid=self.flow(nodes,schedule=dict(kind="daily",at="18:00"))
        start=self.run+"flows/"+fid+"/run"
        manual=dict(confirmed=True,revision=1)
        self.assertEqual(self.call(start,manual)["fields"],{"count":1,"double":2})
        self.call(self.run+"flows/"+fid+"/schedule",manual,403)
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(lambda _:flows.tick(store,now=2000000000),range(2))),1)
        runs=self.call(self.run+"flows")["runs"]
        self.assertEqual(sorted(r["trigger"] for r in runs),["manual","timer"])
        self.assertTrue(all(r["state"]=="done" and r["fields"]["double"]==2 for r in runs))
        with ledger.transaction(store,True) as db:
            store._execute(db,"INSERT INTO cd_active VALUES(?,?,?)",(fid,runs[0]["id"],3000000000))
            store._execute(db,"UPDATE cd_runs SET state='running' WHERE id=?",(runs[0]["id"],))
        self.call(start,manual,400)
        with ledger.transaction(store,True) as db:
            db.execute("UPDATE cd_active SET heartbeat=1")
        flows.tick(store)
        self.assertIn("interrupted",[r["state"] for r in self.call(self.run+"flows")["runs"]])
        cfg["serverPy"]="def handle(payload, ctx):\n    return ctx['write_action']('unused')"
        self.call(self.edit+"pages/demo",dict(schema=page))
        self.call(start,manual,400)
        ref=next(iter(self.call(self.edit+"flows")["blocks"]))
        unsafe=[dict(type="code",action=ref)]
        self.call(self.edit+"flows",dict(name="拒绝自动写入",confirmed=True,nodes=unsafe,seconds=60),400)
        self.call(self.run+"flows/"+self.flow(unsafe)+"/run",manual,400)
        self.assertEqual(flows.tick(store,now=2100000000),0)
        old=next(s for s in self.call(self.run+"flows")["flows"] if s["id"]==fid)
        self.assertTrue(old["schedule"]["paused"])


    def test_ledger_sqlite(self):
        self.exercise("sqlite")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"),"disposable PostgreSQL only")
    def test_ledger_postgres(self):
        self.exercise("postgresql")

    def exercise(self,engine):
        self.setup_project(engine)
        fields=[dict(key="name",label="名称",type="text",required=True),dict(key="value",label="数值",type="number")]
        payload=dict(name="清单",fields=fields,confirmed=True)
        self.call(self.run+"models",payload,403)
        mid=self.call(self.edit+"models",payload)["id"]
        rows=self.run+"models/"+mid
        ledger=self.run+"ledger/"+mid
        self.call(rows,dict(op="insert",csv="名称,数值\n甲,10\n乙,xx",revision=1,confirmed=True),400)
        self.assertEqual(self.call(ledger,{})["total"],0)
        n=100003 if os.environ.get("LARGE_LEDGER") else 1203
        for start in range(0,n,25000):
            csv="名称,数值\n"+"\n".join(f"组{i%3},{i}" for i in range(start,min(start+25000,n)))
            self.call(rows,dict(op="insert",csv=csv,revision=1,confirmed=True))
        opts=dict(filters={"name":"组1"},sort={"key":"value","dir":"desc"},size=20,page=2,facets=["name"])
        data=self.call(ledger,opts)
        values=list(range(1,n,3))[::-1]
        self.assertEqual(data["total"],len(values))
        self.assertEqual(data["totals"]["value"]["sum"],sum(values))
        self.assertEqual(data["rows"][0]["value"],values[20])
        self.assertEqual(len(data["facets"]["name"]),3)
        csv=self.call(ledger+"/csv",opts).decode("utf-8-sig").splitlines()
        self.assertEqual(len(csv),len(values)+1)
        with zipfile.ZipFile(io.BytesIO(self.call(ledger+"/xlsx",opts))) as doc:
            self.assertEqual(len(ET.fromstring(doc.read("xl/worksheets/sheet1.xml")).findall(".//{*}row")),len(values)+1)
        self.assertEqual(self.call(ledger,{"kw":"%"})["total"],0)
        search = {"searches":[{"field":"name","value":"组1"}]}
        self.assertEqual(self.call(ledger,search)["total"],len(values))
        self.assertEqual(len(self.call(ledger+"/csv",search).splitlines()),len(values)+1)
        self.assertEqual(self.call(ledger,dict(search,filters={"name":"组2"}))["total"],0)
        self.assertEqual(self.call(ledger,{"searches":[{"field":"name","value":"组_"}]})["total"],0)
        for bad in ("missing", "name) OR 1=1", []):
            self.call(ledger,{"searches":[{"field":bad,"value":"1"}]},400)
        pair = [{"field":"name","value":"组1"},{"field":"","value":"组2"}]
        self.assertEqual(self.call(ledger,{"searches":pair})["total"],0)
        steps = [{"action":"requireRow"},{"action":"notify","text":"已选 [name]"}]
        preset = dict(category="wire_actions",id="wa_demo",name="行提示",payload={"steps":steps,"trigger":"click"})
        self.call(self.run+"assets",preset,403)
        self.call(self.edit+"assets",preset)
        link = dict(id="ln_demo",fromBlockId="bar",toBlockId="table",controlId="show",
                    relation="action-trigger",trigger="click",steps=steps)
        bar = dict(id="bar",type="toolbar",config=dict(controls=[dict(id="show",kind="button",targetTableId="table")]))
        table = dict(id="table",type="fin-grid",config=dict(dataSourceId=mid))
        self.call(self.edit+"pages/wire",dict(schema=dict(id="wire",blocks=[bar,table],links=[link])))
        edit=dict(op="update",confirmed=True,revision=1,records=[dict(id=data["rows"][0]["id"],version=1,data={"name":"变更","value":2})])
        self.call(rows,edit)
        self.call(rows,edit,400)
        self.call(self.edit+"models",dict(payload,id=mid,revision=1,fields=fields+[dict(key="event",type="date",label="日期")]))
        self.call(rows,edit,400)
        from server import flows
        timer=self.flow([dict(type="summary",source=mid,key="全部"),dict(type="condition",expr="[全部] < 10",skip=1),
                         dict(type="formula",key="不应执行",expr="1 / 0"),dict(type="log")],seconds=3600)
        store=self.center.stores[self.pid]
        self.assertEqual(flows.tick(store,now=10000000000),1)
        self.assertEqual(flows.tick(store,now=10000000000),0)
        run=self.call(self.run+"flows")["runs"][0]
        self.assertEqual(run["state"],"done",run)
        self.assertEqual(run["fields"],{"全部":n})
        for version,mode in enumerate(("clean","copy","link"),1):
            self.call(self.base+"publish",{"mode":mode,"confirm":True},201)
            v=self.base+"v"+str(version)
            self.assertEqual(self.call(v+"/api/v1/pages")["pages"]["wire"]["links"],[link])
            assets = self.call(v+"/api/v1/assets")["assets"]
            self.assertEqual(next(a for a in assets if a["id"]=="wa_demo")["payload"],preset["payload"])
            spec=self.call(v+"/api/v1/flows")["flows"][0]
            self.assertEqual((spec["id"],spec["seconds"]),(timer,3600 if mode=="link" else 0))
            self.assertEqual(len(self.call(v+"/api/v1/flows")["runs"]),int(mode=="link"))
            res=self.call(v+"/api/v1/ledger/"+mid,{})
            self.assertEqual(res["total"],0 if mode=="clean" else n)
            self.assertEqual(len(res["columns"]),3)
            if mode=="link":
                with self.assertRaises(ProjectError):
                    self.call(v+"/package",{"confirm":True,"data":True})
                continue
            with zipfile.ZipFile(io.BytesIO(self.call(v+"/package",{"confirm":True,"data":mode=="copy"}))) as doc:
                self.assertIsNone(doc.testzip())
                self.assertFalse(any(k.startswith(("extensions/private","server/projects","server/project_center")) for k in doc.namelist()))
                self.assertEqual("data/cd_model_rows.jsonl" in doc.namelist(), mode=="copy")


    def flow(self, nodes, **kw):
        return self.call(self.edit+"flows",dict(name="试算",nodes=nodes,confirmed=True,**kw))["id"]

    def test_system_services(self):
        self.exercise_policy("sqlite")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"), "requires disposable PostgreSQL")
    def test_system_services_pg(self):
        self.exercise_policy("postgresql")

    def exercise_policy(self,engine):
        self.setup_project(engine)
        mid=self.call(self.edit+"models",dict(name="试用台账",confirmed=True,fields=[
            dict(key="book",type="text",label="投组"),dict(key="value",type="number",label="金额")]))["id"]
        rows=self.run+"models/"+mid
        ledger=self.run+"ledger/"+mid
        write=dict(op="insert",confirmed=True,revision=1)
        self.call(rows,dict(write,rows=[dict(book="PA",value=12),dict(book="PB",value=77)]))
        fid=self.flow([dict(type="summary",source=mid,key="count")])
        button=dict(id="export",kind="button",action="exportCsv")
        bar=dict(id="bar",type="toolbar",config=dict(controls=[button]))
        for pid in ("visible","secret"):
            self.call(self.edit+"pages/"+pid,dict(schema=dict(id=pid,name=pid,blocks=[bar])))
        pw=os.urandom(16).hex()

        def session(path,**params):
            out={}
            self.call(path,dict(password=pw,**params),reply=out)
            return out["Set-Cookie"].split(";")[0]
        admin=session(self.edit+"team/enable",confirmed=True)
        team=self.run+"team/"
        for login in ("operator","peer"):
            self.call(team+"member",dict(login=login,dept="模拟部门",job="业务经办",password=pw,active=True,confirmed=True),cookie=admin)
        worker=session(team+"login",login="operator")
        peer=session(team+"login",login="peer")
        def save(kind,key,name,**item):
            version=self.call(team+"policy",cookie=admin)["revision"]
            req=dict(kind=kind,key=key,item=dict(name=name,**item),revision=version,confirmed=True)
            self.call(team+"policy",req,403,cookie=worker)
            self.call(team+"policy",dict(req,confirmed=False),400,cookie=admin)
            self.call(team+"policy",req,cookie=admin)
            self.call(team+"policy",req,400,cookie=admin)
        self.call(team+"policy",status=403,cookie=peer)
        save("groups","g","模拟业务组",members=["operator"])
        save("portfolios","PA","甲投组",groups=["g"])
        save("scopes",mid,"投组控制",field="book")
        save("params","limit","试算上限",value=45)
        save("grants","biz.detail","明细权限",groups=["g"],targets=[
            "page:secret","button:visible:bar:export","export:"+mid,"action:write:projects.create"])
        ctx=self.call(team+"context",cookie=worker)
        self.assertIn("biz.detail",ctx["permissions"])
        self.assertEqual(ctx["portfolios"],{"PA":"甲投组"})
        self.assertEqual(ctx["params"]["limit"],45)
        self.assertNotIn("blocked",ctx)
        self.assertIn("secret",self.call(self.run+"pages",cookie=worker)["pages"])
        pages=self.call(self.run+"pages",cookie=peer)["pages"]
        self.assertNotIn("secret",pages)
        self.assertEqual(pages["visible"]["blocks"][0]["config"]["controls"],[])
        self.call(self.run+"actions/write:projects.create",{},403,cookie=peer)
        self.call(ledger+"/csv",{},403,cookie=peer)
        self.assertEqual(self.call(ledger,{},cookie=peer)["total"],0)
        self.assertEqual(self.call(self.run+"models",cookie=worker)["models"][0]["rowCount"],1)
        found=self.call(ledger,{"facets":["book"]},cookie=worker)
        self.assertEqual(found["total"],1)
        self.assertEqual(found["totals"]["value"]["sum"],12)
        self.assertEqual(found["facets"]["book"],["PA"])
        self.assertNotIn(b"PB",self.call(ledger+"/csv",{},cookie=worker))
        with zipfile.ZipFile(io.BytesIO(self.call(ledger+"/xlsx",{},cookie=worker))) as package:
            self.assertNotIn(b"PB",package.read("xl/worksheets/sheet1.xml"))
        self.call(rows,dict(write,rows=[dict(book="PA"),dict(book="PB")]),400,cookie=worker)
        self.call(rows,dict(write,csv="book,value\nPB,8"),400,cookie=worker)
        allrows=self.call(ledger,{},cookie=admin)["rows"]
        self.assertEqual(len(allrows),2)
        for row in allrows:
            record=dict(id=row["id"],version=1,data=dict(book="PB" if row["book"]=="PA" else "PA"))
            self.call(rows,dict(write,op="update",records=[record]),400,cookie=worker)
            if row["book"]=="PB":
                self.call(rows,dict(write,op="delete",records=[record]),400,cookie=worker)
        self.call(self.run+"flows/"+fid+"/run",dict(confirmed=True,revision=1),400,cookie=worker)
        self.assertEqual(self.call(self.run+"flows",cookie=worker)["flows"],[])
        self.call(rows,dict(write,rows=[dict(book="PA",value=3)]),cookie=worker)
        self.assertEqual(self.call(ledger,{},cookie=worker)["total"],2)
        save("groups","g","模拟业务组",members=[])
        self.assertEqual(self.call(ledger,{},cookie=worker)["total"],0)
        self.call(self.base+"publish",dict(mode="copy",confirm=True),201,cookie=admin)
        archive=self.call(self.base+"v1/package",dict(confirm=True,data=True),cookie=admin)
        with zipfile.ZipFile(io.BytesIO(archive)) as package:
            metadata=json.loads(package.read("release.json"))
            self.assertEqual(metadata["system"]["scopes"][mid]["field"],"book")
            self.assertNotIn("模拟业务组",str(metadata))
            self.assertNotIn("accounts.db",package.namelist())
            self.assertIn("server/system.js",package.namelist())


    def test_identities_and_review(self):
        self.setup_project()
        password="S"*12
        def session(path, **kwargs):
            headers={}
            self.call(path,dict(password=password,**kwargs),reply=headers)
            return headers["Set-Cookie"].split(";")[0]
        auth=session(self.edit+"team/enable",confirmed=True)
        self.call(self.run+"pages",status=401)
        self.call(self.base+"publish",dict(confirm=True,mode="clean"),401)
        form=dict(login="经办",dept="试用",job="业务经办",password=password,active=True,confirmed=True)
        member=self.edit+"team/member"
        self.call(member,form,cookie=auth)
        self.call(member,dict(form,login="复核",job="独立复核"),cookie=auth)
        writer=session(self.run+"team/login",login="经办")
        checker=session(self.run+"team/login",login="复核")
        self.call(self.run+"flows/"+"a"*20+"/schedule",dict(confirmed=True),403,cookie=writer)
        for verb in ("open","save","suggest","apply","restore","preview","extract"):
            self.call(self.run+"source-docs/"+verb,dict(id="conn_csv_paste_demo"),403,cookie=writer)
        self.call(self.run+"team/member",form,403,cookie=writer)
        self.call(self.run+"team/events",status=403,cookie=writer)
        self.call(self.edit+"pages",status=403,cookie=writer)
        self.call(self.edit+"agent/start",dict(confirmed=True,mode="read",state={}),403,cookie=writer)
        self.call(self.edit+"agent/ask",{},403,cookie=writer)
        self.call(self.edit+"agent/flow",{},403,cookie=writer)
        self.call(self.edit+"agent/workbuddy",{},403,cookie=writer)
        self.call(self.run+"pages",cookie=writer)
        self.call(self.run+"blocks/run",dict(confirmed=True),403,cookie=writer)
        self.call(self.run+"blocks/run",dict(confirmed=True),403,cookie=checker)
        entry=dict(name="试用",org="样例",budget=100,actual=3,metric=4)
        self.call(self.run+"actions/write%3Aprojects.create",dict(payload=entry,operator="admin"),cookie=writer)
        audit=self.call(self.run+"audit",cookie=checker)["logs"]
        self.assertEqual(audit[0]["operator"],"经办")
        self.call(self.run+"ledger/ds_projects/csv",{},403,cookie=checker)
        self.call(self.run+"capabilities/extract",dict(preferAi=True),403,cookie=writer)
        self.call(self.run+"models/md_abc",dict(confirmed=True),403,cookie=checker)
        self.call(self.run+"plugins/install-example",dict(id="core_universal_analytics"),403,cookie=writer)
        self.call(self.edit+"team/job",dict(job="试岗",permissions=["admin"],confirmed=True),400,cookie=auth)
        table=self.call(self.edit+"models",dict(name="结果",fields=[dict(key="value",type="number",label="结果")],
                                                 confirmed=True),cookie=auth)["id"]
        nodes=[dict(type="formula",key="value",expr="[成本] * 2"),dict(type="approval"),dict(type="record",source=table)]
        fid=self.call(self.edit+"flows",dict(name="审批",nodes=nodes,confirmed=True),cookie=auth)["id"]
        base=self.run+"flows/"
        req=dict(revision=1,input={"成本":3},confirmed=True,operator="admin")
        approve=dict(confirmed=True,accept=True)
        def begin(cookie):
            item=self.call(base+fid+"/run",req,cookie=cookie)
            self.assertEqual(item["state"],"waiting")
            return base+item["id"]+"/approve"
        first=begin(auth)
        self.call(first,approve,400,cookie=auth)
        self.assertEqual(self.call(first,dict(approve,accept=False),cookie=checker)["state"],"rejected")
        path=begin(writer)
        self.call(path,approve,403,cookie=writer)
        self.assertEqual(self.call(self.run+"ledger/"+table,{},cookie=writer)["total"],0)
        self.assertEqual(self.call(path,approve,cookie=checker)["state"],"done")
        self.call(path,approve,400,cookie=checker)
        self.assertEqual(self.call(self.run+"ledger/"+table,{},cookie=writer)["totals"]["value"]["sum"],6)
        doc=dict(name="审核",fields=[dict(key="org",label="单位",aliases=["单位"],type="text",unit="",required=True)])
        did=self.call(self.edit+"flows",dict(name="审核",confirmed=True,document=doc),cookie=auth)["id"]
        pending=self.call(base+did+"/run",dict(revision=1,text="单位：样例",confirmed=True),cookie=auth)
        review=base+pending["id"]+"/approve"
        accept=dict(approve,reviewed=pending["fields"])
        self.call(review,accept,400,cookie=auth)
        self.call(review,accept,403,cookie=writer)
        self.assertEqual(self.call(review,accept,cookie=checker)["state"],"done")
        events=self.call(self.run+"team/events",cookie=checker)["events"]
        self.assertTrue(any(r["actor"]=="复核" and "approve" in r["target"] and r["status"]==200 for r in events))
        self.assertTrue(any(r["actor"]=="经办" and "approve" in r["target"] and r["status"]==403 for r in events))
        self.assertNotIn(password,json.dumps(events))
        self.call(member,dict(form,editing=True,active=False,password=""),cookie=auth)
        self.call(self.run+"pages",status=401,cookie=writer)
        self.call(self.run+"team/login",dict(login="经办",password=password),401)
        self.call(self.base+"publish",dict(confirm=True,mode="clean"),201,cookie=auth)
        self.call(self.base+"v1/package",dict(confirm=True),403,cookie=checker)
        data=self.call(self.base+"v1/package",dict(confirm=True),cookie=auth)
        with zipfile.ZipFile(io.BytesIO(data)) as doc:
            self.assertTrue(json.loads(doc.read("release.json"))["protected"])
            self.assertNotIn("accounts.db",str(doc.namelist()))
            self.assertNotIn(password.encode(),doc.read("release.json"))
            self.assertIn("server/login.html",doc.namelist())

    def test_library_contracts(self):
        from server import agent, action_contracts
        pid=self.call("/projects",dict(name="接口验收",engine="sqlite",demo=True),201)["id"]
        self.base=f"/p/{pid}/"
        self.edit,self.run=self.base+"edit/api/v1/",self.base+"run/api/v1/"
        store=self.center.store("sqlite",pid)
        self.assertFalse(agent.block_catalog(store)["services"])
        folder=Path(__file__).resolve().parents[1]/"extensions"
        for part in json.loads((folder/"registry.json").read_bytes())["runtime"]["catalogs"]:
            path=folder/part["file"]
            if part.get("optional") and not path.exists():
                continue
            for item in json.loads(path.read_bytes())["items"]:
                if item["kind"]=="universal_pack":
                    self.call(self.edit+"library/enable",dict(id=item["id"],sha256=item["sha256"]))
        listing=self.call(self.edit+"flows")
        catalog=listing["contracts"]
        self.assertEqual(set(catalog),set(listing["services"]))
        self.assertEqual(len({c["group"] for c in catalog.values()}),5)
        public=agent.block_catalog(store)["services"]
        self.assertEqual(set(catalog),set(public))
        self.assertNotRegex(json.dumps(public),r"def handle|example|secretToken|installedSha256")
        state=dict(page="lab",revision="r1",rows=["not-shared"])
        auth=self.call(self.edit+"agent/start",dict(mode="read",confirmed=True,state=state))
        key=json.loads(Path(auth["config"]["args"][-1]).read_text())
        shared=self.call("/_agent",dict(key,name="block_catalog",arguments={}))
        self.assertEqual(shared["services"],public)
        self.assertIn("pivot-matrix",shared["optionalLibrary"])
        self.call(self.edit+"agent/stop",dict(tab=auth["tab"]))
        with patch("server.assistant.reply",return_value="建议") as reply:
            self.call(self.edit+"agent/ask",dict(state=state,prompt="核对差额",provider="cli",mode="question",confirmed=True))
            raw=reply.call_args.args[-1][-1]["content"]
            self.assertEqual(json.loads(raw)["catalog"]["services"],public)
            self.assertNotIn("not-shared",raw)
        req=dict(confirmed=True,externalConfirmed=True,revision=1)
        plan=dict(format="csv",path="",fields=[dict(source="x",key="x",label="值",type="number")])
        cfg=dict(name="样例",adapterKind="mapped",adapterCode=json.dumps(plan),confirmed=True,importRows=True,rawText="x\n0\n2")
        self.assertEqual(self.center.route(None,"PUT",self.edit+"connectors/example",json.dumps(cfg).encode())[0],200)
        runs={}
        for ref,spec in catalog.items():
            with self.subTest(action=ref):
                node=dict(type="service",action=ref)
                if not spec["flow"]:
                    self.call(self.edit+"flows",dict(name="人工",nodes=[node],confirmed=True),400)
                    continue
                example=spec["example"]
                if "bond" in example:
                    example["bond"]=next(r["name"] for r in store.query_datasource("ds_projects")["rows"] if r["actual"])
                fid=self.flow([node],defaults=example)
                res=self.call(self.run+"flows/"+fid+"/run",req)
                self.assertEqual(res["state"],"done",res["steps"])
                runs[ref.split("/")[1]]=res["fields"]
        self.assertEqual(runs["field_stats"]["total"],667)
        self.assertEqual(runs["check_required"]["missingNames"],"日期")
        self.assertTrue(runs["compare_values"]["withinTolerance"])
        self.assertEqual(runs["run_adapter"]["committedCount"],0)
        self.assertNotIn("base64",runs["generate"])
        from server.ledger import field_stats
        self.assertEqual(field_stats(store,"ds_conn_example","x")["average"],1)
        with self.assertRaises(ValueError):
            field_stats(store,"ds_projects","name")
        preview="core_universal_connector/run_adapter"
        self.assertEqual(action_contracts.payload(catalog[preview],dict(inputs={}),dict(id="example",mode="commit",extra=1)),{"id":"example"})
        with self.assertRaises(action_contracts.BindingError):
            action_contracts.outputs(catalog[preview],dict(outputs={}),dict(itemCount=1))

    def test_document_flow(self):
        self.exercise_document("sqlite")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"),"disposable PostgreSQL only")
    def test_document_flow_postgres(self):
        self.exercise_document("postgresql")

    def exercise_document(self,engine):
        from server.pack_services import build_docx_bytes
        self.setup_project(engine)
        plan=self.edit+"agent/flow"
        flows=self.edit+"flows"
        req=dict(kind="document",prompt="从文档提取主体、规模和日期，复核后登记",provider="cli",confirmed=True)
        self.call(self.run+"agent/flow",req,403)
        fields=[dict(key=k,label=label,aliases=[label],type=kind,unit=unit,required=True) for k,label,kind,unit in
                [("org","发行人","text",""),("size","规模","number","亿元"),("day","起息日","date","")]]
        answer=dict(name="文档登记",table="要素",check=False,fields=fields)
        with patch("server.assistant.reply") as model:
            for bad in (dict(answer,nodes=[]),dict(answer,check=True),dict(answer,fields=fields[:1]*2),
                        dict(answer,fields=[dict(fields[1],label="规模（元）")])):
                model.return_value=json.dumps(bad)
                with self.assertRaises(ValueError):
                    self.call(plan,req)
            model.return_value=json.dumps(answer)
            draft=self.call(plan,req)
            self.assertEqual(draft["document"]["provider"],"local")
        self.call(flows,draft,400)
        self.call(flows,dict(draft,confirmed=True,nodes=[]),400)
        self.assertFalse(self.call(self.edit+"models")["models"])
        self.assertFalse(self.call(flows)["flows"])
        fid=self.call(flows,dict(draft,confirmed=True))["id"]
        api=self.run+"flows/"+fid+"/run"
        mid=self.call(flows)["flows"][0]["document"]["source"]
        ledger=self.run+"ledger/"+mid
        buf=build_docx_bytes(title="试验",subtitle="其他说明不应入库",sections=[],
                             meta_pairs=[("发行人","虚构主体"),("规模","12,000 万元"),("起息日","待定")])
        text=self.call(self.run+"capabilities/docx-text",dict(base64=base64.b64encode(buf).decode()))["text"]
        run=dict(text=text,revision=1,confirmed=True)
        self.call(api,dict(run,input=dict(day="2026-01-01")),400)
        waiting=self.call(api,run)
        self.assertEqual(waiting["state"],"waiting")
        self.assertEqual(waiting["fields"],dict(org="虚构主体",size=1.2,day=None))
        info=self.call(flows)["runs"][0]
        self.assertEqual(info["evidence"]["size"],"12,000 万元")
        self.assertNotIn("其他说明不应入库",str(info))
        def approve(item):
            return self.run+"flows/"+item["id"]+"/approve"
        path=approve(waiting)
        row=dict(waiting["fields"],day="2026-12-14",size="1.3")
        accept=dict(confirmed=True,accept=True,reviewed=row)
        for bad in (waiting["fields"],dict(row,other=1),dict(row,day="2026-02-31")):
            self.call(path,dict(accept,reviewed=bad),400)
        self.assertEqual(self.call(ledger,{})["total"],0)
        done=self.call(path,accept)
        self.assertEqual(done["steps"][-2]["changes"]["size"],dict(before=1.2,after=1.3))
        self.call(path,accept,400)
        self.assertEqual(self.call(ledger,{})["totals"]["size"]["sum"],1.3)
        conflict=self.call(api,dict(run,text=text+"\n规模：2亿元"))
        self.assertIsNone(conflict["fields"]["size"])
        self.assertEqual(self.call(approve(conflict),dict(confirmed=True,accept=False))["state"],"rejected")
        with patch("server.assistant.reply",return_value=json.dumps(answer)) as model:
            other=self.call(plan,dict(req,source=mid,revision=1,provider="api"))
            self.assertNotIn("虚构主体",str(model.call_args))
            self.assertEqual(other["document"]["source"],mid)
            with self.assertRaises(ValueError):
                self.call(plan,dict(req,source=mid,revision=2))
        other["document"]["fields"].reverse()
        wrong=dict(other["document"],fields=[dict(f,label=f["label"]+"x") for f in other["document"]["fields"]])
        self.call(flows,dict(other,document=wrong,confirmed=True),400)
        other["document"]["provider"]="api"
        ai=self.call(flows,dict(other,confirmed=True))["id"]
        with patch("server.model_client.reply",return_value=json.dumps(dict(org="虚构主体",size="99亿元"))) as extract:
            self.call(self.run+"flows/"+ai+"/run",run,400)
            extract.assert_not_called()
            pending=self.call(self.run+"flows/"+ai+"/run",dict(run,externalConfirmed=True))
            self.assertEqual(pending["fields"],dict(org="虚构主体",size=None,day=None))
        update=dict(id=mid,name="更新",revision=1,confirmed=True)
        for bad in (fields[1:], [dict(fields[0],type="number"),*fields[1:]],
                    [dict(fields[0],required=False),*fields[1:]], [dict(fields[0],key="new"),*fields[1:]],
                    [dict(fields[0],key="extra",label="附加"),*fields]):
            self.call(self.edit+"models",dict(update,fields=bad),400)
        self.call(self.edit+"models",dict(update,fields=fields[::-1]))
        self.assertEqual([f["key"] for f in self.call(self.edit+"models")["models"][0]["fields"]],["day","size","org"])
        self.call(approve(pending),accept,400)
        self.assertEqual(self.call(flows)["runs"][0]["state"],"waiting")
        self.assertEqual(self.call(ledger,{})["total"],1)

    def test_processing_segment(self):
        self.setup_project()
        code="def handle(payload, ctx):\n    return {'out':payload['x']*2, 'ignore':'PRIVATE_VALUE'}"
        page=dict(id="calc",blocks=[dict(id="double",type="custom-code",config=dict(serverPy=code))])
        self.call(self.edit+"pages/calc",dict(schema=page,expectedVersion=0))
        flows=self.edit+"flows"
        ref=self.call(flows)["pureBlocks"][0]
        amount=dict(key="amount",label="规模",aliases=["规模"],type="number",unit="",required=True)
        doc=dict(name="测试表",fields=[amount])
        formula=dict(type="formula",expr="[amount]+1",key="adjusted")
        block=dict(type="code",action=ref,inputs={"x":"adjusted"},outputs={"out":"amount"})
        save=dict(name="试算",confirmed=True)
        for invalid in ([block,formula],[dict(type="approval")],[dict(type="record")],[dict(type="condition")],
                        [formula,dict(block,action="expired")],[formula,dict(block,outputs={})],
                        [dict(type="service",action="unknown")],[dict(formula,key="check.count")],[formula]*13):
            self.call(flows,dict(save,document=dict(doc,processors=invalid)),400)
        self.assertFalse(self.call(self.edit+"models")["models"])
        fid=self.call(flows,dict(save,document=doc))["id"]
        request=dict(kind="revise",id=fid,revision=1,provider="api",confirmed=True,prompt="规模加一后翻倍")
        with patch("server.assistant.reply") as model:
            for bad in ([dict(type="record")],[dict(type="code",code=code)],[block,formula], [dict(formula,expr="malformed")]):
                model.return_value=json.dumps(dict(nodes=bad))
                with self.assertRaises(ValueError):
                    self.call(self.edit+"agent/flow",request)
            model.return_value=json.dumps(dict(nodes=[formula,block]))
            draft=self.call(self.edit+"agent/flow",request)
            self.assertNotIn("PRIVATE_VALUE",str(model.call_args))
            self.assertNotIn("serverPy",str(model.call_args))
            with self.assertRaises(ValueError):
                self.call(self.edit+"agent/flow",dict(request,confirmed=False))
        original=self.call(flows)["flows"][0]
        self.assertEqual(original["revision"],1)
        self.assertFalse(self.call(flows)["runs"])
        update=dict(save,id=fid,revision=1,document=dict(original["document"],processors=draft["nodes"]))
        self.call(flows,dict(update,confirmed=False),400)
        self.call(flows,dict(save,id=fid,revision=1,nodes=[formula]),400)
        self.call(flows,update)
        self.call(flows,update,400)
        pending=self.call(self.run+"flows/"+fid+"/run",dict(confirmed=True,revision=2,text="规模：8"))
        self.assertEqual(pending["fields"],dict(amount=18,adjusted=9))
        self.assertEqual(pending["state"],"waiting")
        self.assertEqual(pending["steps"][-1]["changes"]["amount"],dict(before=8,after=18))
        self.assertEqual(self.call(self.edit+"models")["models"][0]["rowCount"],0)
        approve=self.run+"flows/"+pending["id"]+"/approve"
        req=dict(confirmed=True,accept=True,reviewed=dict(amount=18))
        self.call(approve,req)
        self.call(approve,req,400)
        self.assertEqual(self.call(self.edit+"models")["models"][0]["rowCount"],1)
        generic=self.flow([formula,dict(type="approval"),dict(type="log")],defaults={"amount":12,"other":"PRIVATE_DEFAULT"})
        with patch("server.assistant.reply",return_value=json.dumps(dict(nodes=[formula,block]))) as model:
            proposal=self.call(self.edit+"agent/flow",dict(request,id=generic))
            self.assertNotIn("PRIVATE_DEFAULT",str(model.call_args))
            self.assertEqual(proposal["replaceCount"],1)
            self.assertEqual([n["type"] for n in proposal["nodes"]],["formula","code"])


    def test_document_local_action(self):
        self.setup_project()
        flows=self.edit+"flows"
        pid="core_universal_analytics"
        folder=Path(__file__).resolve().parents[1]/"extensions"
        item=next(i for i in json.loads((folder/"core-registry.json").read_bytes())["items"] if i["id"]==pid)
        self.call(self.edit+"library/enable",dict(id=pid,sha256=item["sha256"]))
        available=self.call(flows)
        action=pid+"/compare_values"
        self.assertIn(action,available["localActions"])
        step=dict(type="service",action=action,contract=available["contracts"][action]["contract"],
                  inputs=dict(actual="amount",reference="target"),outputs=dict(difference="gap"))
        fields=[dict(key=k,label=v,aliases=[v],type="number",unit="",required=True)
                for k,v in [("amount","规模"),("target","目标")]]
        doc=dict(name="差额",fields=fields,processors=[step],check=available["contracts"][pid+"/check_required"]["contract"])
        save=dict(name="差额",confirmed=True,document=doc)
        self.call(flows,dict(save,document=dict(doc,processors=[dict(step,contract="stale")])),400)
        fid=self.call(flows,save)["id"]
        path=self.run+"flows/"+fid+"/run"
        req=dict(confirmed=True,revision=1,text="规模：12\n目标：9")
        self.call(path,req,400)
        pending=self.call(path,dict(req,externalConfirmed=True))
        self.assertEqual(pending["state"],"waiting")
        self.assertEqual(pending["fields"]["gap"],3)
        self.assertTrue(pending["fields"]["check.complete"])
        self.assertEqual(self.call(self.run+"flows/"+pending["id"]+"/approve",dict(confirmed=True,accept=False))["state"],"rejected")
        self.assertEqual(self.call(self.edit+"models")["models"][0]["rowCount"],0)

    def test_document_release(self):
        self.setup_project()
        doc=dict(name="登记",fields=[dict(key="org",label="单位",aliases=["主体"],type="text",unit="",required=True)])
        code="def handle(payload, ctx):\n    return {'value':payload['name']+'单位'}"
        page=dict(id="proc",blocks=[dict(id="clean",type="custom-code",config=dict(serverPy=code))])
        self.call(self.edit+"pages/proc",dict(schema=page,expectedVersion=0))
        ref=self.call(self.edit+"flows")["pureBlocks"][0]
        doc["processors"]=[dict(type="code",action=ref,inputs={"name":"org"},outputs={"value":"org"})]
        fid=self.call(self.edit+"flows",dict(name="登记",document=doc,confirmed=True))["id"]
        for i,mode in enumerate(("clean","copy","link"),1):
            self.call(self.base+"publish",dict(mode=mode,confirm=True),201)
            archive=self.call(self.base+f"v{i}/package",dict(confirm=True,data=mode=="copy"))
            with zipfile.ZipFile(io.BytesIO(archive)) as bundle,tempfile.TemporaryDirectory() as root:
                self.assertIn("server/document_flow.py",bundle.namelist())
                self.assertNotIn("server/flow_designer.js",bundle.namelist())
                bundle.extractall(root)
                env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_","PYTHON"))}
                if mode=="link":
                    env["CANVASDESK_ORIGINAL_DATABASE"]=self.center.store("sqlite",self.pid).database_url
                subprocess.run([sys.executable,"-E","-s","-B","-c","""
from server.runtime import Runtime
import json,sys
def call(path,**req):
    status,_,data=app.route(None,"POST","/api/v1/flows/"+path,json.dumps(dict(req,confirmed=True)).encode())
    assert status==200,data[:200]
    return json.loads(data)
app=Runtime(0)
try:
    item=call(sys.argv[1]+"/run",revision=1,text="主体：模拟")
    assert item["state"]=="waiting" and item["fields"]=={"org":"模拟单位"},item
finally:
    app.close()
app=Runtime(0)
try:
    result=call(item["id"]+"/approve",accept=True,reviewed=item["fields"])
    assert result["state"]=="done" and result["steps"][-1]["type"]=="record"
finally:
    app.close()
""",fid],cwd=root,env=env,check=True,timeout=30)


    def test_bound_service_release(self):
        self.setup_project()
        store=self.center.store("sqlite",self.pid)
        folder=Path(__file__).resolve().parents[1]/"extensions"
        pid="core_universal_analytics"
        item=next(i for i in json.loads((folder/"core-registry.json").read_bytes())["items"] if i["id"]==pid)
        self.call(self.edit+"library/enable",dict(id=pid,sha256=item["sha256"]))
        diff=dict(type="service",action=pid+"/compare_values",inputs=dict(actual="实际",reference="计划"),outputs=dict(difference="差额"))
        text=dict(type="service",action=pid+"/render_text",inputs=dict(values="差额"))
        for change in (dict(inputs={"unknown":"x"}),dict(inputs=dict(actual="apiKey")),dict(contract="old"),
                       dict(outputs=dict(difference="a",withinTolerance="a"))):
            self.call(self.edit+"flows",dict(name="无效",nodes=[dict(diff,**change)],confirmed=True),400)
        proposal=dict(name="对比",defaults=dict(实际=0.3,计划=0.1,template="结果 {{差额}}"),nodes=[diff,text])
        request=dict(kind="services",prompt="计算差额后套用短句",provider="api",confirmed=True)
        with patch("server.assistant.reply") as model:
            for bad in (dict(proposal,nodes=[dict(type="record")]),dict(proposal,defaults=dict(计划=2)),
                        dict(proposal,nodes=[dict(diff,action="missing")]),dict(proposal,defaults=dict(实际="错",计划=2))):
                model.return_value=json.dumps(bad)
                with self.assertRaises(ValueError):
                    self.call(self.edit+"agent/flow",request)
            model.return_value=json.dumps(proposal)
            plan=self.call(self.edit+"agent/flow",request)
        self.assertFalse(self.call(self.edit+"flows")["flows"])
        self.assertTrue(plan["nodes"][0]["contract"])
        fid=self.flow(plan["nodes"],defaults=plan["defaults"])
        api="flows/"+fid+"/run"
        req=dict(confirmed=True,externalConfirmed=True,revision=1)
        self.call(self.run+api,dict(req,externalConfirmed=False),400)
        result=self.call(self.run+api,dict(req,input=dict(实际=None)))
        self.assertEqual(result["state"],"failed")
        self.assertIn("实际",result["steps"][0]["error"])
        self.assertEqual(len(result["steps"]),1)
        self.assertEqual(self.call(self.run+api,req)["fields"]["rendered"],"结果 0.2")
        for i,mode in enumerate(("clean","copy","link"),1):
            self.call(self.base+"publish",dict(mode=mode,confirm=True),201)
            url=self.base+"v"+str(i)
            self.assertEqual(self.call(url+"/api/v1/"+api,req)["fields"]["差额"],.2)
            data=self.call(url+"/package",dict(confirm=True,data=mode=="copy"))
            with zipfile.ZipFile(io.BytesIO(data)) as doc, tempfile.TemporaryDirectory() as root:
                self.assertFalse(any(name.startswith("extensions/private") for name in doc.namelist()))
                doc.extractall(root)
                env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_","PYTHON"))}
                if mode=="link":
                    env["CANVASDESK_ORIGINAL_DATABASE"]=store.database_url
                subprocess.run([sys.executable,"-E","-s","-B","-c","""
from server.runtime import Runtime
import json,sys
app=Runtime(0)
try:
    code,_,body=app.route(None,"POST","/api/v1/"+sys.argv[1],sys.argv[2].encode())
    assert code==200 and json.loads(body)["fields"]["rendered"]=="结果 0.2",body[:200]
finally:
    app.close()
""",api,json.dumps(req)],cwd=root,env=env,check=True,timeout=30)
        store.mark_plugin_locally_modified(pid)
        self.assertFalse(self.call(self.edit+"flows")["contracts"])
        self.assertIn("版本",self.call(self.run+api,req)["steps"][0]["error"])
        self.assertEqual(self.call(self.base+"v1/api/v1/"+api,req)["fields"]["差额"],.2)

    def test_services_and_retry(self):
        from unittest.mock import patch
        self.setup_project()
        base=self.run+"flows/"
        self.call(self.edit+"flows",dict(name="非法",nodes=[dict(type="formula",key="x",expr="sum([a])")],confirmed=True),400)
        self.call(self.edit+"flows",dict(name="定时外发",seconds=60,nodes=[dict(type="ai")],confirmed=True),400)
        fid=self.flow([dict(type="ai"),dict(type="formula",key="b",expr="[amount] * 2")])
        raw="试用文档原文不落库"
        data=dict(confirmed=True,revision=1,text=raw)
        self.call(base+fid+"/run",data,400)
        data["externalConfirmed"]=True
        with patch("server.flows.extract_structured_entity",side_effect=[
            dict(ok=True,mode="rule_engine"),dict(ok=True,mode="ai",fields=dict(amount=15))]) as ai:
            run=self.call(base+fid+"/run",data)
            self.assertEqual(run["state"],"failed")
            retry=self.call(base+run["id"]+"/retry",data)
            self.assertEqual(retry["fields"]["b"],30)
            self.call(base+run["id"]+"/retry",data,400)
            self.assertEqual(ai.call_count,2)
        self.assertNotIn(raw,str(self.call(self.run+"flows")))
        local=self.flow([dict(type="extract")])
        local_run=self.call(base+local+"/run",dict(data,text="项目名称：生产线\n项目总投资：100万元",externalConfirmed=False))
        self.assertEqual(local_run["state"],"done",local_run)
        self.call(self.edit+"plugins/install-example",dict(id="core_universal_analytics"))
        service=self.flow([dict(type="service",action="core_universal_analytics/summarize")])
        result=self.call(base+service+"/run",dict(data,input=dict(dataSourceId="ds_projects")))
        self.assertEqual(result["state"],"done",result)
        self.assertIn("rowCount",result["fields"])



if __name__=="__main__":
    unittest.main()
