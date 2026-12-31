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

    def test_graph_layout(self):
        self.setup_project()
        url=self.edit+"backend/graph-layout"
        before=self.call(self.edit+"pages")
        self.assertEqual(self.call(url),dict(layout=None,version=0))
        layout=dict(pan=[-45,60],zoom=.86,positions={"page:sample":[320,81]},focus="page:sample",expanded=["page:sample"])
        change=dict(confirmed=True,layout=layout,version=0)
        self.call(self.run+"backend/graph-layout",change,403)
        self.call(url,dict(change,confirmed=False),400)
        self.call(url,dict(change,layout=dict(layout,links=[])),400)
        self.assertEqual(self.call(url,change)["version"],1)
        self.assertEqual(self.call(url),dict(layout=layout,version=1))
        self.call(url,change,400)
        self.assertEqual(before,self.call(self.edit+"pages"))
        store=self.center.stores[self.pid]
        from server.backend_studio import graph_layout
        self.assertIsNone(graph_layout(store,"other")["layout"])
        self.assertEqual(store.list_assets("graph_layout"),[])
        with self.assertRaises(ValueError):
            store.save_asset("abc","graph_layout","布局","",{})

    def test_project_directory(self):
        menu=[dict(id="stale"),dict(id="charts",group="统计",label="报表"),
              dict(id="draft",hidden=True)]
        pages={k:dict(id=k,name=k,blocks=[],plugins={}) for k in ("draft","charts","extra")}
        pages["charts"]["subtitle"]="private"
        p=self.call("/projects",dict(name="目录",engine="sqlite",pages=pages,
                    application=dict(home="charts",menu=menu)),201)
        pid=p["id"]
        base="/p/"+pid+"/"
        path=base+"edit/directory"
        self.center.stores.pop(pid)
        self.assertNotIn("charts",json.dumps(self.call("/projects")))
        result=self.call(path)
        self.assertNotIn(pid,self.center.stores)
        self.assertNotIn("private",json.dumps(result))
        self.assertEqual([r["id"] for r in result["pages"]],["charts","draft","extra"])
        self.assertEqual(result["pages"][0],dict(id="charts",name="charts",label="报表",
            home=True,group="统计",hidden=False,blocks=0,links=0,effectiveLinks=0))
        self.assertTrue(result["pages"][1]["hidden"])
        self.call(path,{},403)
        self.call(base+"run/directory",status=403)
        self.call(base+"v1/directory",status=403)
        db=self.center.root/(pid+".db")
        db.rename(db.with_suffix(".offline"))
        self.call(path,status=400)
        self.call(base+"edit/health",status=400)
        self.assertFalse(db.exists())

    def test_project_health(self):
        from server import ledger
        self.setup_project()
        path=self.base+"edit/health"
        self.assertEqual(self.call(path)["flows"],[])
        self.assertEqual(self.call(path)["issues"],[])
        self.call(path,{},403)
        self.call(self.base+"run/health",status=403)
        self.call(self.base+"v1/health",status=403)
        bad=self.flow([dict(type="formula",expr="1/[amount]",key="rate")])
        result=self.call(self.run+"flows/"+bad+"/run",
                         dict(revision=1,confirmed=True,input={"amount":0,"extra":"private-payload"}))
        self.assertEqual(result["state"],"failed")
        fid=self.flow([dict(type="log")],schedule=dict(kind="interval",seconds=86400))
        self.call(self.edit+"pages/tools",dict(schema=dict(id="tools",name="管理页",systemPage="runs",blocks=[
            dict(id="table",type="fin-grid",config=dict(dataSourceId="md_missing")),
            dict(id="bar",type="toolbar",config=dict(controls=[dict(action="flow:missing")]))])))
        other=self.call("/projects",dict(name="另一个项目",engine="sqlite"),201)["id"]
        self.center.directory.audit(other,"private-actor","GET","private-target",502)
        self.center.directory.audit(self.pid,"private-actor","GET","private-target",409)
        self.center.stores.pop(self.pid)
        source=self.center.root/(self.pid+".db")
        before=source.read_bytes()
        report=self.call(path)
        self.assertEqual(source.read_bytes(),before)
        self.assertNotIn(self.pid,self.center.stores)
        self.assertEqual({i["reason"] for i in report["issues"]},{"model","flow"})
        self.assertEqual(report["templates"],[dict(page="tools",name="管理页",kind="runs")])
        self.assertEqual(report["scheduled"],1)
        self.assertTrue(report["registered"] and report["scheduler"])
        self.assertEqual(report["history"][0]["node"],"formula")
        self.assertTrue(report["history"][0]["zeroDivision"])
        self.assertEqual(report["history"][0]["step"],1)
        self.assertEqual(report["history"][0]["id"],result["id"])
        self.assertIn(409,[item["status"] for item in report["events"]])
        self.assertNotIn(502,[item["status"] for item in report["events"]])
        self.assertNotIn("private-",json.dumps(report))
        self.assertNotIn("amount",json.dumps(report))
        with self.center.lock:
            store=self.center.store("sqlite",self.pid)
            with ledger.transaction(store,True) as db:
                db.execute("UPDATE cd_schedules SET next_at=1 WHERE flow_id=?",(fid,))
                db.execute("UPDATE cd_runs SET state='running'")
                db.execute("INSERT INTO cd_active VALUES(?,?,1)",(bad,result["id"]))
            report=self.call(path)
            self.assertTrue({"heartbeat","late"}<={i["reason"] for i in report["issues"]})
            self.assertEqual(report["history"][0]["state"],"running")

    def test_motion_defaults_and_recipes(self):
        self.setup_project()
        button={"hover":"spring-lift","success":"check"}
        defaults=dict(button=button,table={"change":"row-flash"},metric={"change":"roll"})
        url=self.base+"edit/application"
        app=dict(self.call(url),motionDefaults=defaults)
        put=lambda path,data:self.center.route(None,"PUT",path,json.dumps(data).encode())
        self.assertEqual(put(self.base+"run/application",app)[0],403)
        self.assertEqual(put(url,app)[0],200)
        self.assertEqual(self.call(self.base+"run/application")["motionDefaults"],defaults)
        with self.assertRaises(ProjectError):
            put(url,app)
        for invalid in [dict(button={"hover":["a","b"]}),dict(table=button),dict(script="x"),None]:
            with self.assertRaises(ProjectError):
                put(url,dict(self.call(url),motionDefaults=invalid))
        recipe=dict(id="tpl_motion",name="测试反馈",category="motion_recipe",payload=dict(kind="button",feedback=button))
        self.call(self.edit+"assets",recipe)
        self.assertTrue(any(a["id"]==recipe["id"] for a in self.call(self.edit+"assets")["assets"]))
        self.assertFalse(any(a["id"]==recipe["id"] for a in self.call(self.run+"assets")["assets"]))
        for extra in ({"action":"delete"},{"feedback":{"press":True}},{"kind":"table"}):
            self.call(self.edit+"assets",dict(recipe,payload={**recipe["payload"],**extra}),400)

    def test_design_guides(self):
        from server import agent,ai_gateway
        self.setup_project()
        url=self.base+"edit/application"
        def choose(key):
            app=dict(self.call(url),designGuide=key)
            return self.center.route(None,"PUT",url,json.dumps(app).encode())[0]
        for key in ("unknown",None,["carbon","apple"],{"prompt":"other"}):
            with self.assertRaises(ProjectError):
                choose(key)
        state=dict(page="lab",revision="r1",blocks=[])
        data=dict(state=state,prompt="设计工具栏",mode="question",provider="cli",confirmed=True)
        book=ai_gateway.design_book()
        self.assertEqual(len(book["profiles"]),3)
        self.assertEqual(len(book["rules"]),10)
        self.assertEqual(agent.public_state(state)["designGuide"],book["default"])
        with patch("server.assistant.reply",return_value="ok") as model:
            for key,spec in book["profiles"].items():
                self.assertEqual(choose(key),200)
                self.assertEqual(self.call(self.base+"run/application")["designGuide"],key)
                for provider in ("cli","api"):
                    self.call(self.edit+"agent/ask",dict(data,provider=provider))
                    messages=model.call_args.args[2]
                    system=messages[0]["content"]
                    catalog=json.loads(messages[1]["content"])["catalog"]
                    self.assertEqual(catalog["designGuide"]["id"],key)
                    for text in [spec["name"],spec["position"],*book["rules"]]:
                        self.assertIn(text,system)
                    for other,g in book["profiles"].items():
                        if other!=key:
                            self.assertNotIn(g["name"],system)
            with self.assertRaisesRegex(ValueError,"排版规范已变化"):
                self.call(self.edit+"agent/ask",dict(data,state=dict(state,designGuide="apple")))
            model.return_value=json.dumps(dict(answer="ok",changes=[dict(op="rename_page",title="✨ 首页")]))
            with self.assertRaisesRegex(ValueError,"排版规范"):
                self.call(self.edit+"agent/ask",dict(data,mode="proposal"))
        with patch("server.ai_gateway.call_chat_completion") as mock:
            mock.return_value=dict(content="function render(ctx){}",model="test",latencyMs=0)
            cfg=dict(baseUrl="https://example.invalid",model="test")
            result=ai_gateway.run_ai_assist(cfg,"block_code","示例",{"designGuide":"fluent"})
            self.assertTrue(result["ok"])
            self.assertIn("Microsoft Fluent 2",mock.call_args.kwargs["messages"][0]["content"])
            mock.return_value["content"]="function render(ctx){ctx.root.textContent='✨'}"
            self.assertFalse(ai_gateway.run_ai_assist(cfg,"block_code","示例")["ok"])

    def test_layout_proposals(self):
        from server import agent
        from server.db import valid_feedback
        self.setup_project()
        self.assertTrue(valid_feedback("block", {"scroll":"zoom"}))
        self.assertFalse(valid_feedback("button", {"scroll":"zoom"}))
        self.assertFalse(valid_feedback("block", {"scroll":"script"}))
        state=dict(page="lab",revision="r1",blocks=[],layouts=["scene","faq","private"],charts=["drawdown"])
        request=dict(state=state,prompt="添加雾林和手风琴",provider="cli",mode="proposal",confirmed=True)
        scene=dict(op="add_scene",id="hills",title="春山",palette="pine",far=[25]*9,mid=[50]*9,near=[75]*9)
        ops=[scene,dict(op="add_layout",id="questions",title="答疑",layout="faq")]
        with patch("server.assistant.reply") as reply:
            reply.return_value=json.dumps(dict(changes=ops,answer="建议"))
            self.assertEqual(self.call(self.edit+"agent/ask",request)["changes"],ops)
            self.assertNotIn("private",str(reply.call_args.args[2]))
        agent.validate([dict(op="set_chart",id="chart",chart="drawdown")],state)
        for bad in [dict(scene,far=[1]*9),dict(scene,mid=[42]*8),dict(scene,near=["50"]*9),
                    dict(scene,palette="invalid"),dict(ops[1],layout="bogus"),dict(ops[1],layout="story"),
                    dict(op="set_chart",id="chart",chart="candles")]:
            with self.assertRaises(ValueError):
                agent.validate([bad],state)

    def test_public_numeric_comparison(self):
        from server import plugins
        pack=json.loads((Path(__file__).resolve().parents[1]/"extensions/core-universal-analytics.cdblock.json").read_text())
        code=next(item["code"] for item in pack["backend"]["actions"] if item["id"]=="compare_values")
        def compare(actual,reference,tolerance):
            return plugins.execute_plugin_action(code=code,store=None,payload=dict(
                actual=actual,reference=reference,tolerance=tolerance))
        self.assertEqual(compare("12.1","12.0","0.1")["result"],dict(difference=0.1,withinTolerance=True))
        self.assertFalse(compare(2,4,1)["result"]["withinTolerance"])
        for value in ["NaN","Infinity",None]:
            self.assertFalse(compare(value,1,0)["ok"])
        self.assertFalse(compare(1,1,-1)["ok"])

    def test_motion_suggestions(self):
        self.setup_project()
        state=dict(page="lab",revision="r3",motionLibrary=True,blocks=[dict(id="bar",type="toolbar",
                   controls=[dict(id="ok",kind="button",hint="private",action="private")])])
        req=dict(state=state,prompt="建议动效",provider="cli",mode="proposal",confirmed=True)
        item=dict(op="set_motion",id="bar",part="ok",recipe="crisp")
        with patch("server.assistant.reply") as reply:
            def suggest(changes):
                reply.return_value=json.dumps(dict(changes=changes,answer="建议"))
                return self.call(self.edit+"agent/ask",req)
            self.assertEqual(suggest([item])["changes"],[item])
            self.assertNotIn("private",str(reply.call_args.args[2]))
            for changes in ([item,item],[dict(item,part="unknown")],[dict(item,action="delete")],
                            [dict(item,recipe="custom")],[dict(item,id="other")]):
                with self.assertRaises(ValueError):
                    suggest(changes)
            state["motionLibrary"]=False
            with self.assertRaises(ValueError):
                suggest([item])

    def test_blank_project_and_dependency_counts(self):
        self.setup_project()
        page=self.call(self.edit+"pages")["pages"]["workspace_home"]
        self.assertEqual(page["blocks"],[])
        item,=self.call(self.base+"edit/directory")["pages"]
        self.assertTrue(item["home"])
        self.assertEqual((item["name"],item["effectiveLinks"]),("首页",0))
        page.update(blocks=[
            dict(id="grid",type="fin-grid",config={}),dict(id="other",type="fin-grid",config={}),
            dict(id="card",type="kpi-group",config=dict(targetTableId="grid")),
            dict(id="tools",type="toolbar",config=dict(controls=[
                dict(id="find",targetTableId="all",exceptTables=["other"]),
                dict(id="go",targetTableId="grid"),dict(id="off",targetTableId="grid",unbound=True)]))],
            links=[dict(fromBlockId="grid",toBlockId="card"),dict(fromBlockId="tools",toBlockId="grid",controlId="find")])
        self.call(self.edit+"pages/workspace_home",dict(schema=page,expectedVersion=1))
        item,=self.call(self.base+"edit/directory")["pages"]
        self.assertEqual((item["links"],item["effectiveLinks"]),(2,3))

    def test_direct_design_properties(self):
        from server import agent
        slot=dict(property="partDisplay",part="text1",value="show")
        raw=dict(page="home",revision="revision",shareProperties=True,blocks=[
            dict(id="note",type="template-html",properties=[slot]),dict(id="grid",type="fin-grid")])
        hide=dict(op="set_property",id="note",part="text1",property="partDisplay",value="hide")
        resize=dict(hide,id="grid",part="self",property="blockHeight",value=520)
        agent.validate([hide,resize,dict(resize,property="heightMode",value="content")],agent.public_state(raw))
        for op,state in [(hide,dict(raw,shareProperties=False)),(dict(hide,part="text2"),raw),
                         (dict(resize,value=1000),raw),(dict(resize,property="spaceRight",value=-1),raw)]:
            with self.assertRaises(ValueError):
                agent.validate([op],agent.public_state(state))

    def test_part_presets_across_projects(self):
        self.setup_project()
        api="/part-presets"
        self.assertIsNone(self.call(api)["presets"])
        preset=dict(name="合计",style={"color":"#005e55","size":24,"weight":700,"x":2})
        first=dict(revision="",presets=[preset])
        rev=self.call(api,first)["revision"]
        self.setup_project()
        self.assertEqual(self.call(api)["presets"],[preset])
        self.call(api,first,409)
        for invalid in ([dict(preset,source="other")],[dict(preset,style={"html":"x"})],[preset,preset],
                        [dict(preset,name=" ")],[dict(preset,style={"color":"inherit"})],[dict(preset,style={})]):
            with self.assertRaises(ProjectError):
                self.call(api,dict(revision=rev,presets=invalid))
        self.assertEqual(self.call(api)["presets"],[preset])
        self.call(api,dict(revision=rev,presets=[]))
        self.assertEqual(self.call(api)["presets"],[])
        file=self.center.root/"part-presets.json"
        file.write_text("incomplete")
        self.assertIn("error",self.call(api))
        with self.assertRaises(ProjectError):
            self.call(api,first)
        self.assertEqual(file.read_text(),"incomplete")

    def test_part_style_contract(self):
        from server import agent, development
        slot=dict(property="partStyle",part="value_total",value={"weight":600},label="合计 · 数值")
        card=dict(id="summary",type="kpi-group",properties=[slot,dict(slot,part="name_total",value={})])
        raw=dict(page="home",shareProperties=True,appearanceOnly=True,blocks=[card],revision="r")
        state=agent.public_state(raw)
        self.assertEqual(state["blocks"][0]["properties"],card["properties"])
        self.assertEqual(development.compact(state)["blocks"][0]["values"]["partStyle"]["value_total"]["value"],slot["value"])
        op=dict(op="set_property",id="summary",property="partStyle",part="value_total",
                value=dict(size=24,weight=700,color="#156b68",x=4))
        for value in (op["value"],dict(size="inherit"),"inherit"):
            agent.validate([dict(op,value=value)],state)
        for value in ({},None,[],dict(size=True),dict(x=99),dict(weight=123),dict(color="red"),dict(font="url(a)"),
                      dict(css="x"),dict(size=15,html="x"),{"__proto__":"inherit"},dict(color="#abcdef\n")):
            with self.assertRaises(ValueError):
                agent.validate([dict(op,value=value)],state)
        for proposal,s in [(dict(op,part="value_missing"),state),(op,dict(state,shareProperties=False)),
                           (op,dict(state,blocks=[dict(card,locked=True)])),
                           (dict(op,property="title",part="self"),dict(state,appearanceOnly=False))]:
            with self.assertRaises(ValueError):
                agent.validate([proposal],s)
        for source in (dict(raw,shareProperties=False),
                       dict(raw,blocks=[dict(card,properties=[dict(slot,value={"private":"secret"})])])):
            self.assertEqual(agent.public_state(source)["blocks"][0]["properties"],[])

        measurement=dict(operation=0,page="home",id="summary",device="desktop",visible=True,size=24,oldSize=11.5)
        report=agent.public_check(dict(refined=[dict(measurement,raw="private"),dict(measurement,id="unknown"),
                                                 dict(measurement,operation=9),dict(measurement,device="fake")],
                                       issues=[dict(measurement,code="partOverlap",text="private")]),state,[op])
        self.assertEqual(report["refined"],[measurement])
        self.assertEqual(report["issues"],[dict(page="home",id="summary",device="desktop",operation=0,code="partOverlap")])

    def test_control_property_scope(self):
        from server import agent
        toolbar=dict(id="tools",type="toolbar",grouped=True,properties=[
            dict(property="controlPreset",part="choice",value="button"),
            dict(property="groupView",part="self",value="inline")])
        raw=dict(page="workspace_home",revision="revision",blocks=[toolbar],shareProperties=True)
        preset=dict(op="set_property",id="tools",part="choice",property="controlPreset",value="multi")
        group=dict(preset,part="self",property="groupView",value="drawer")
        agent.validate([preset,group],agent.public_state(raw))
        for bad,scope in [(dict(preset,value="script"),raw),(dict(preset,part="unknown"),raw),
                          (preset,dict(raw,appearanceOnly=True)),(preset,dict(raw,shareProperties=False)),
                          (group,dict(raw,selection=["tools"]))]:
            with self.assertRaises(ValueError):
                agent.validate([bad],agent.public_state(scope))

    def test_shared_block_properties(self):
        from server import agent
        self.setup_project()
        path=self.edit+"agent/"
        block=dict(id="copy",type="template-html",config=dict(html="never-send"),properties=[
            dict(property="text",part="text1",value="初稿",html="never-send"),
            dict(property="text",part="text2",value="token=never-send"),
            dict(property="text",part="text3",value="https://never-send.invalid")])
        grid=dict(id="grid",type="fin-grid",paint={"head":{"bg":"#234567","secret":"never-send"}},
                  properties=[dict(property="fieldVisible",part="item",value="show",locked=True),
                              dict(property="fieldWidth",part="item",value=88)])
        raw=dict(page="workspace_home",revision="revision",blocks=[block,grid])
        update=dict(op="set_property",id="copy",part="text1",property="text",value="正文")
        self.assertNotIn("初稿",json.dumps(agent.public_state(raw),ensure_ascii=False))
        with self.assertRaises(ValueError):
            self.call(path+"review",dict(state=raw,changes=[update]))
        raw["shareProperties"]=True
        layout=dict(op="add_layout",layout="hero",id="intro",title="介绍")
        proposed=dict(update,id="intro_1")
        agent.validate([layout,proposed],dict(raw,layouts=["hero"]))
        for invalid in [dict(proposed,id="intro_2"),dict(proposed,property="density",part="self",value="standard")]:
            with self.assertRaises(ValueError):
                agent.validate([layout,invalid],dict(raw,layouts=["hero"]))
        safe=agent.public_state(raw)
        self.assertNotIn("never-send",json.dumps(safe))
        self.assertEqual(safe["blocks"][1]["paint"],{"head":{"bg":"#234567"}})
        card=dict(id="summary",type="kpi-group",properties=[
            dict(property="cardMetric",part="num",value="count",choices=["count","total_fees","mean_fees"])])
        metric=dict(op="set_property",id="summary",part="num",property="cardMetric",value="mean_fees")
        scope=agent.public_state(dict(raw,blocks=[card]))
        agent.validate([metric],scope)
        for proposal in (dict(metric,value="total_missing"),dict(metric,part="none")):
            with self.assertRaises(ValueError):
                agent.validate([proposal],scope)
        with self.assertRaises(ValueError):
            agent.validate([metric],agent.public_state(dict(raw,shareProperties=False,blocks=[card])))
        self.assertEqual(len(safe["blocks"][0]["properties"]),1)
        self.call(path+"review",dict(state=raw,changes=[update]))
        for invalid in [dict(update,property="html"),dict(update,value="{{field}}"),dict(update,value="<div>"),
                        dict(update,part="text9"),dict(update,part="__proto__"),dict(update,value=True),
                        dict(update,id="grid",property="fieldVisible",part="item",value="hide")]:
            with self.assertRaises(ValueError):
                self.call(path+"review",dict(state=raw,changes=[invalid]))
        for scope in (dict(appearanceOnly=True),dict(selection=["grid"])):
            with self.assertRaises(ValueError):
                self.call(path+"review",dict(state=dict(raw,**scope),changes=[update]))
        w=dict(update,id="grid",part="item",property="fieldWidth",value=204)
        self.call(path+"review",dict(state=dict(raw,appearanceOnly=True),changes=[w]))
        with self.assertRaises(ValueError):
            self.call(path+"review",dict(state=raw,changes=[dict(w,value=421)]))
        with patch("server.assistant.reply",return_value=json.dumps(dict(answer="ok",changes=[update]))) as reply:
            resp=self.call(path+"ask",dict(provider="cli",mode="proposal",prompt="修改正文",state=raw,confirmed=True))
            self.assertEqual(resp["changes"],[update])
            context=json.loads(reply.call_args.args[2][1]["content"])
            self.assertEqual(context["catalog"]["properties"],agent.property_spec())
            self.assertNotIn("never-send",json.dumps(context))
        auth=self.call(path+"start",dict(mode="propose",state=raw,confirmed=True))
        login=json.loads(Path(auth["config"]["args"][-1]).read_text())
        with self.assertRaises(ValueError):
            self.call(path+"sync",dict(tab=auth["tab"],state=dict(raw,shareProperties=False)))
        self.assertEqual(self.call("/_agent",dict(login,name="canvas_propose",arguments=dict(
            revision="revision",changes=[update])))["status"],"pending")
        self.call(path+"stop",dict(tab=auth["tab"]))

    def test_recovery_is_private_versioned_and_review_only(self):
        from server import assistant
        self.setup_project()
        path=self.edit+"agent/"
        for action in ("draft-list","draft-save","draft-drop"):
            self.call(self.run+"agent/"+action,{},403)
        self.assertEqual(self.call(path+"draft-list",{})["drafts"],[])
        data=dict(versions={"workspace_home":1},state=dict(page="workspace_home",revision="r",
                  blocks=[],shareBrief=True,brief=dict(goal="not-in-draft")),
                  changes=[dict(op="rename_page",title="看板")])
        with self.assertRaises(ValueError):
            self.call(path+"draft-save",data)
        key=self.call(path+"draft-save",dict(data,confirmed=True))["id"]
        self.assertEqual(self.call(self.edit+"pages")["pages"]["workspace_home"]["name"],"首页")
        store=self.center.stores[self.pid]
        self.assertEqual(assistant.project_edit(store,"other","draft-list",{})["drafts"],[])
        assistant.project_edit(store,"other","draft-drop",dict(id=key,confirmed=True))
        saved,=self.call(path+"draft-list",{})["drafts"]
        self.assertNotIn("not-in-draft",json.dumps(saved))
        self.assertEqual(saved["changed"],[])
        self.call(self.edit+"pages/workspace_home",dict(schema=dict(id="workspace_home",name="新首页",blocks=[]),expectedVersion=1))
        updated,=self.call(path+"draft-list",{})["drafts"]
        self.assertEqual(updated["changed"],["workspace_home"])
        with self.assertRaises(ValueError):
            self.call(path+"draft-save",dict(data,confirmed=True))
        self.call(path+"draft-drop",dict(id=key,confirmed=True))
        self.assertEqual(self.call(path+"draft-list",{})["drafts"],[])


    def test_layout_access(self):
        from server.agent import public_state,validate,TOOLS
        self.assertIn("canvas_measure",{t["name"] for t in TOOLS})
        blocks=[dict(id="grid",type="fin-grid"),dict(id="notes",type="template-html")]
        data=dict(width=700,records=["secret"],blocks=[dict(id="grid",height=360,clipped=True,
            gapBelow=30,parts=[dict(part="text1",x=12,text="secret")]),dict(id="notes"),dict(id="foreign")])
        raw=dict(page="home",revision="v1",blocks=blocks,measurement=dict(editor=data,phone=data,custom=data))
        state=public_state(raw)
        self.assertEqual(state["measurement"]["phone"],dict(width=700,blocks=[
            dict(id="grid",height=360,visible=False,clipped=True,gapBelow=30),dict(id="notes",visible=False)]))
        scoped=public_state(dict(raw,selection=["grid"]))
        self.assertEqual(scoped["measurement"]["editor"]["blocks"],[dict(id="grid",height=360,visible=False,clipped=True)])
        edges=dict(op="canvas_insets",id="page",left=0,right=22,top=12,bottom=36)
        place=dict(op="place_block",id="grid",x=8,y=24,width=4)
        free=dict(raw,canvasInsets=edges,blocks=[dict(blocks[0],placement={**place,"note":"private"})])
        target=public_state(free)
        self.assertEqual(target["blocks"][0]["placement"],dict(x=8,y=24,width=4))
        self.assertNotIn("id",target["canvasInsets"])
        self.assertNotIn("canvasInsets",public_state(dict(free,selection=["grid"])))
        validate([edges,place],target)
        for op in (dict(place,width=5),dict(place,y=-1),dict(place,x=True),dict(edges,top=9000),dict(edges,id="grid")):
            with self.assertRaises(ValueError):validate([op],target)
        for op,scope in ((place,state),(edges,scoped),(place,dict(target,appearanceOnly=True)),
                         (place,dict(target,blocks=[dict(target["blocks"][0],locked=True)]))):
            with self.assertRaises(ValueError):validate([op],scope)
        group=dict(op="group_blocks",id="notes",neighbor="grid",edge="bottom")
        spread=dict(op="distribute",id="grid",members=["grid","notes"])
        delete=dict(op="delete_block",id="grid")
        shape=dict(members=["grid","notes"],axis="stack",span=8,weights=[2,3])
        self.assertEqual(public_state(dict(raw,groups=[shape]))["groups"],[shape])
        self.assertNotIn("groups",public_state(dict(raw,groups=[shape],selection=["grid"])))
        for op in [group,spread,delete,dict(op="group_weights",id="grid",weights=[2.1,4]),
                   dict(op="group_width",id="grid",span=8),dict(op="group_axis",id="grid",axis="row"),dict(op="detach_block",id="grid"),dict(op="ungroup",id="notes")]:
            validate([op],state)
            with self.assertRaises(ValueError):validate([op],scoped)
            with self.assertRaises(ValueError):validate([op],dict(state,appearanceOnly=True))
        for op in [dict(op="group_weights",id="grid",weights=[2,0]),dict(op="group_width",id="grid",span=7),
                   dict(op="group_axis",id="grid",axis="invalid"),dict(group,neighbor="notes"),dict(group,edge="before"),dict(group,neighbor="unknown"),
                   dict(spread,members=["grid","grid"]),dict(spread,members=["grid",{}]),dict(delete,id="missing")]:
            with self.assertRaises(ValueError):validate([op],state)
        height=dict(op="set_property",id="grid",property="stageHeight",part="self",value=621)
        validate([height],state)
        with self.assertRaises(ValueError):validate([dict(height,value=901)],state)
        with self.assertRaises(ValueError):validate([delete],dict(state,blocks=[dict(blocks[0],locked=True)]))

    def test_site_plan(self):
        from server.agent import TOOLS
        schema=next(t for t in TOOLS if t["name"]=="canvas_propose")["inputSchema"]
        layout=schema["properties"]["changes"]["items"]["properties"]["layout"]["enum"]
        self.assertTrue({"top","side","hero","dashboard"}<=set(layout))
        self.setup_project()
        path=self.edit+"agent/"
        start=self.call(self.edit+"pages")
        app=self.call(self.base+"edit/application")
        target=dict(id="studio",label="作品",sections=[dict(kind="cover",title="作品",body="项目介绍",art="orbit",action="联系",to="workspace_home")])
        home=dict(id="workspace_home",label="联系",sections=[dict(kind="contact",title="写信",body="预约交流",email="hello@example.com")])
        plan=dict(op="plan_site",layout="top",home="studio",purpose="blog",pages=[home,target])
        shape=dict(revision=0,layout="side",home="workspace_home",menu=[
            dict(id="workspace_home",label="首页",version=1,notes="private")])
        state=dict(page="workspace_home",revision="r1",blocks=[],structure=shape)
        req=dict(state=state,changes=[plan],confirmed=True,versions=start["versions"])
        with self.assertRaises(ValueError):
            self.call(path+"start",dict(state=state,mode="propose",confirmed=True))
        bad=[dict(plan,purpose="invalid"),dict(plan,home="missing"),dict(plan,pages=[home,home]),dict(plan,pages=[target]),
             dict(plan,pages=[home,dict(target,id="constructor")]),dict(plan,rawHtml="bad")]
        for delta in [dict(body="{{token}}"),dict(title="<img>"),dict(to="studio"),dict(to="unknown"),
                      dict(kind="script"),dict(url="https://example.com")]:
            bad.append(dict(plan,pages=[home,dict(target,sections=[dict(target["sections"][0],**delta)])]))
        for change in bad:
            with self.assertRaises(ValueError):
                self.call(path+"review",dict(req,changes=[change]))
        for scope in [dict(state,structure=None),dict(state,appearanceOnly=True),dict(state,blocks=[dict(id="image")])]:
            with self.assertRaises(ValueError):
                self.call(path+"review",dict(req,state=scope))
        proposal=json.dumps(dict(answer="建站",changes=[plan]),ensure_ascii=False)
        with patch("server.assistant.reply",return_value=proposal) as model:
            answer=self.call(path+"ask",dict(provider="cli",mode="proposal",prompt="建站",state=state,confirmed=True))
            self.assertEqual(answer["changes"],[plan])
            self.assertNotIn("private",json.loads(model.call_args.args[2][1]["content"])["canvas"]["structure"]["menu"][0].values())
        preview=self.call(path+"review",req)["sections"]
        self.assertIn('href="#page=workspace_home"',preview["studio"][0]["config"]["html"])
        point=self.call(path+"draft-save",req)
        self.call(self.run+"agent/save-site",dict(point,confirmed=True),403)
        with self.assertRaises(ValueError):
            self.call(path+"save-site",point)
        self.assertEqual(self.call(self.edit+"pages"),start)
        self.assertEqual(self.call(self.base+"edit/application"),app)
        store=self.center.stores[self.pid]
        with self.assertRaises(ValueError):
            self.center.save_site(self.pid,store,"other",dict(point,confirmed=True))
        with patch.object(store,"_insert_audit",side_effect=ValueError("rollback")),self.assertRaises(ValueError):
            self.call(path+"save-site",dict(point,confirmed=True))
        self.assertEqual(self.call(self.edit+"pages"),start)
        self.assertEqual(self.call(self.base+"edit/application"),app)
        self.assertEqual(len(self.call(path+"draft-list",{})["drafts"]),1)
        result=self.call(path+"save-site",dict(point,confirmed=True))
        self.assertEqual(result["application"]["revision"],1)
        self.assertEqual(result["application"]["layout"],"top")
        self.assertEqual(result["application"]["purpose"],"blog")
        self.assertIn("网站提案",store.list_audit_logs()[0]["summary"])
        self.assertIn("网站提案",store.list_pages()["snapshots"]["workspace_home"][-1]["note"])
        del plan["purpose"]
        self.assertEqual(self.call(path+"draft-list",{})["drafts"],[])
        saved=self.call(self.edit+"pages")
        self.assertEqual(saved["versions"],dict(workspace_home=2,studio=1))
        for k in preview:
            self.assertEqual(preview[k],saved["pages"][k]["blocks"])
        directory=self.call(self.base+"edit/directory")["pages"]
        self.assertEqual([(p["label"],p["home"]) for p in directory],[("联系",False),("作品",True)])
        req["versions"]=saved["versions"]
        state["structure"]=dict(revision=1,layout="top",home="studio",menu=[dict(m,version=saved["versions"][m["id"]]) for m in result["application"]["menu"]])
        # A forged empty client state cannot replace non-empty saved content.
        denied=self.call(path+"draft-save",dict(req,changes=[dict(plan,pages=[home,dict(id="studio",label="作品")])]))
        with self.assertRaises(ValueError):
            self.call(path+"save-site",dict(denied,confirmed=True))
        req["changes"]=[dict(plan,home="workspace_home",pages=[dict(id="studio",label="案例"),dict(id="workspace_home",label="留言")])]
        first,second=[self.call(path+"draft-save",req) for _ in range(2)]
        menu=self.call(path+"save-site",dict(first,confirmed=True))["application"]
        self.assertEqual([m["label"] for m in menu["menu"]],["案例","留言"])
        self.assertEqual(menu["home"],"workspace_home")
        with self.assertRaises(ValueError):
            self.call(path+"save-site",dict(second,confirmed=True))
        self.assertEqual(self.call(self.edit+"pages"),saved)

    def test_workbench_template(self):
        self.setup_project("sqlite")
        check=lambda value:self.call(self.edit+"agent/template",value)["template"]
        start=self.call(self.edit+"pages")
        key=dict(key="code",label="编号",type="text",required=True)
        cost=dict(key="amount",label="金额",type="number",required=False)
        master=dict(label="单据",fields=[key,cost],total="amount",search="code")
        detail=dict(label="明细",fields=[dict(key,key="ref"),cost],filter="ref",chart=True)
        jump=dict(label="明细",sourceField="code",targetField="ref",when=dict(field="amount",op="gte"))
        single=dict(format="canvasdesk.ledger",version=1,sheets=[master])
        pair=dict(single,sheets=[master,detail],jump=jump)
        self.assertEqual(check(single),single)
        self.assertEqual(check(pair),pair)
        self.call(self.run+"agent/template",pair,403)
        for invalid in [dict(pair,version=True),dict(pair,version=2),dict(pair,project="a"),
                        dict(pair,sheets=[master]),dict(single,sheets=[master,detail]),
                        dict(pair,jump=dict(jump,to="old_page")),dict(pair,jump=dict(jump,targetField="amount")),
                        dict(pair,jump=dict(jump,when=dict(jump["when"],value="23456"))),
                        dict(pair,jump=dict(jump,when=dict(field="code",op="gt")))]:
            with self.assertRaises(ValueError):
                check(invalid)
        for extra in [dict(rows=[]),dict(fields=[dict(key,password="test")]),dict(source="old"),
                      dict(label="md_abcdefabcdef"),dict(fields=[dict(key,label="<script>")]),
                      dict(fields=[dict(key,key="constructor")]),dict(total="code"),dict(filter="missing"),
                      dict(search="__proto__"),dict(chart=True),dict(fields=[cost]*51)]:
            with self.assertRaises(ValueError):
                check(dict(single,sheets=[dict(master,**extra)]))
        self.assertEqual(self.call(self.edit+"pages"),start)
        self.assertEqual(self.call(self.edit+"models")["models"],[])

    def test_control_presets_and_columns(self):
        from server.workbench_plan import blocks
        fields=[dict(key=k,label=k,type='text' if k!='fee' else 'number') for k in ('title','kind','fee')]
        def make(**opts):
            ledger=dict(dict(source='items',columns=['title','kind','fee'],filter='kind',chart=False),**opts)
            return blocks(dict(id='list',label='记录',ledger=ledger),{'items':dict(fields=fields)})
        rows=make(filterView='multi',loadingView='skeleton',recordView='list',
                  columnLayout=[dict(field='title',width=58,pinned=False,view='lines',detail='kind'),
                                dict(field='fee',view='percent')])
        self.assertEqual(rows[0]['config']['controls'][0]['switchMode'],'multi')
        self.assertEqual(rows[-1]['config']['fieldDetails'],{'title':'kind'})
        self.assertNotIn('title',rows[-1]['config']['pinned'])
        self.assertEqual(rows[-1]['config']['widths']['title'],58)
        lanes=[dict(value=str(w),label=str(w),columnLayout=[dict(field='title',width=w)]) for w in (179,198)]
        rows=make(presentation=dict(mode='lanes',lanes=lanes,combined=True))
        self.assertEqual([r['config']['widths']['title'] for r in rows if r['type']=='fin-grid'],[179,198])
        rows=make(presentation=dict(mode='intake',fixedLeft=340))
        self.assertEqual(rows[0]['config']['fixedLeft'],340)
        for bad in [dict(filterView='range'),dict(filterView='unlisted'),dict(recordView='html'),
                    dict(columnLayout=[dict(field='kind',width=39)]),dict(columnLayout=[dict(field='fee',pinned=1)]),
                    dict(columnLayout=[dict(field='other')]),dict(columnLayout=[dict(field='title',view='percent')]),
                    dict(columnLayout=[dict(field='kind',view='lines',detail='other')])]:
            with self.assertRaises(ValueError):
                make(**bad)

    def test_reference_layout(self):
        from server.workbench_plan import blocks, links
        models={"src":{"fields":[{"key":k,"type":t,"label":k} for k,t in
                                  (("name","text"),("stage","text"),("cost","number"))]}}
        page={"id":"tickets","label":"服务", "ledger":{"source":"src","columns":["name","stage","cost"],
              "filter":"stage","search":"name","total":"cost","chart":False}}
        def build(**ui):
            page["ledger"]["presentation"]=ui
            items=blocks(page,models)
            self.assertEqual(len(items),len({b["id"] for b in items}))
            for wire in links(page,items):
                self.assertTrue({wire["fromBlockId"],wire["toBlockId"]}<={b["id"] for b in items})
            return items
        sheet=build(mode="sheet",gap=0,padding=8,radius=6)
        self.assertEqual([b["span"] for b in sheet],[7,5,12])
        self.assertEqual(sheet[-1]["config"]["heightMode"],"viewport")
        intake=build(mode="intake",split=4)
        self.assertEqual([b["config"]["layoutZone"] for b in intake],["left","right","right","right"])
        parts=[{"value":k,"label":k,"columns":["name"]} for k in ("待审","通过","作废")]
        lanes=build(mode="lanes",split=5,lanes=parts)
        self.assertEqual([b["span"] for b in lanes],[12,5,7,12])
        self.assertEqual(lanes[2]["config"]["searchSource"],lanes[1]["id"])
        self.assertEqual(lanes[3]["config"]["layoutZone"],"fold")
        self.assertEqual(lanes[1]["config"]["hidden"],["stage","cost"])
        for ui in [dict(mode="sheet",split=4),dict(mode="intake",gap=True),dict(mode="intake",split=10),
                   dict(mode="lanes",lanes=parts[:1]*2),dict(mode="sheet",url="file:"),
                   dict(mode="lanes",lanes=[parts[0],dict(parts[1],columns=["unknown"])])]:
            with self.assertRaises(ValueError):
                build(**ui)

    def test_grouped_controls(self):
        from server.workbench_plan import blocks, groups, links
        fields=[dict(key=k,label=k,type=t) for k,t in (("name","text"),("day","date"),("cost","number"))]
        models={"services":{"fields":fields}}
        rule=dict(label="费用待补",field="cost",op="empty",color="#bb4400")
        ui=dict(mode="sheet",combined=True,period="day",decimalFields=["cost"])
        page=dict(id="services",label="服务",ledger=dict(source="services",columns=["name","day","cost"],
                  presentation=ui,formatRules=[rule],total="cost"))
        items=blocks(page,models)
        strip,=groups(page,items)
        self.assertEqual(len(strip["members"]),3)
        self.assertTrue(strip["strip"])
        ids={b["id"] for b in items}
        self.assertTrue(set(strip["members"])<ids)
        self.assertEqual(items[1]["config"]["controls"][0]["switchMode"],"year")
        self.assertEqual(items[-1]["config"]["formatRules"],[rule])
        self.assertEqual(items[-1]["config"]["decimalFields"],["cost"])
        for wire in links(page,items):
            self.assertTrue({wire["fromBlockId"],wire["toBlockId"]}<=ids)
        for invalid in (dict(period="name"),dict(combined=False),dict(decimalFields=["name"])):
            page["ledger"]["presentation"]=dict(ui,**invalid)
            with self.assertRaises(ValueError):
                blocks(page,models)
        page["ledger"]["presentation"]=ui
        for invalid in (dict(op="js"),dict(color="red"),dict(target="hidden"),dict(field="missing"),
                        dict(enabled=1),dict(op="gt",value="Infinity"),dict(op="eq"),dict(blend="1")):
            page["ledger"]["formatRules"]=[dict(rule,**invalid)]
            with self.assertRaises(ValueError):
                blocks(page,models)

        # Exercise project persistence with a disposable model and a blank page.
        self.setup_project()
        menu=[dict(id="workspace_home",label="首页",version=1)]
        state=dict(page="workspace_home",revision="r1",blocks=[],
                   structure=dict(revision=0,home="workspace_home",layout="side",menu=menu,data=[]))
        model=dict(alias="services",name="服务",fields=fields)
        page.update(id="workspace_home")
        page["ledger"].update(formatRules=[rule],presentation=dict(ui,menuGroup="经营"))
        plan=dict(op="plan_site",layout="side",home="workspace_home",purpose="work",pages=[page],models=[model])
        req=dict(state=state,changes=[plan],confirmed=True,versions=self.call(self.edit+"pages")["versions"])
        path=self.edit+"agent/"
        point=self.call(path+"draft-save",req)
        self.call(path+"save-site",dict(point,confirmed=True))
        saved=self.call(self.edit+"pages")["pages"]["workspace_home"]
        self.assertTrue(saved["blockGroups"][0]["strip"])
        self.assertEqual(saved["blocks"][-1]["config"]["formatRules"],[rule])
        self.assertEqual(self.call(self.base+"edit/application")["menu"][0]["group"],"经营")

    def test_workbench_plan(self):
        self.exercise_workbench("sqlite")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"),"disposable PostgreSQL only")
    def test_workbench_plan_pg(self):
        self.exercise_workbench("postgresql")

    def exercise_workbench(self,engine):
        from server import agent
        self.setup_project(engine)
        path=self.edit+"agent/"
        start=self.call(self.edit+"pages")
        app=self.call(self.base+"edit/application")
        fields=[dict(key="code",label="编号",type="text",required=True),
                dict(key="group_name",label="类型",type="text"),dict(key="fee",label="服务费",type="number")]
        model=dict(alias="orders",name="服务订单",fields=fields)
        report=dict(source="orders",columns=["code","group_name","fee"],search="code",filter="group_name",total="fee")
        home=dict(id="workspace_home",label="订单",ledger=report)
        plan=dict(op="plan_site",layout="side",home="workspace_home",purpose="work",pages=[home],models=[model])
        menu=[dict(id="workspace_home",label="首页",version=1)]
        shape=dict(revision=0,layout="side",home="workspace_home",menu=menu)
        state=dict(page="workspace_home",revision="r1",blocks=[],structure=dict(shape,data=[]))
        req=dict(state=state,changes=[plan],confirmed=True,versions=start["versions"])
        review=lambda proposal:self.call(path+"review",dict(req,changes=[proposal]))
        for denied in (dict(state,structure=shape),dict(state,shareResources=True,models=[model],structure=shape)):
            with self.assertRaises(ValueError):
                self.call(path+"review",dict(req,state=denied))
        for invalid in [dict(model,alias="md_claim"),dict(model,alias="prototype"),dict(model,rows=[]),
                        dict(model,fields=[dict(fields[0],formula="1")]),dict(model,fields=[{}]),
                        dict(model,fields=[fields[0]]*2),dict(model,fields=[dict(fields[0],required=1)])]:
            with self.assertRaises(ValueError):
                review(dict(plan,models=[invalid]))
        for invalid in [dict(total="code"),dict(search="bad"),dict(filter=[]),dict(source="ds_projects"),
                        dict(columns=["code","code"]),dict(columns=["fee"]),dict(links=[]),dict(chart="yes")]:
            with self.assertRaises(ValueError):
                review(dict(plan,pages=[dict(home,ledger=dict(report,**invalid))]))
        for invalid in [dict(plan,models=[model]*2),dict(plan,models=[model,dict(model,alias="extra",name="其他")]),
                        dict(plan,pages=[dict(home,sections=[])]),dict(plan,models=[])]:
            with self.assertRaises(ValueError):
                review(invalid)
        blocks=review(plan)["sections"]["workspace_home"]
        self.assertEqual([b["type"] for b in blocks],["toolbar","kpi-group","chart-deck","fin-grid"])
        self.assertEqual(blocks[1]["config"]["cards"][1]["metric"],"total_fee")
        self.assertEqual(blocks[2]["config"]["summaryScope"],"filtered")
        self.assertEqual(blocks[-1]["config"]["tableWidth"],"fill")
        self.assertEqual(blocks[-1]["config"]["dataSourceId"],"orders")
        point=self.call(path+"draft-save",req)
        self.assertEqual(self.call(self.edit+"models")["models"],[])
        draft=self.call(path+"draft-list",{})["drafts"][0]
        self.assertEqual(draft["modelVersions"],{})
        self.assertNotIn("structure",draft)
        self.call(self.run+"agent/save-site",dict(point,confirmed=True),403)
        store=self.center.stores[self.pid]
        with patch.object(store,"save_page_in",side_effect=ValueError("rollback")),self.assertRaises(ValueError):
            self.call(path+"save-site",dict(point,confirmed=True))
        self.assertEqual(self.call(self.edit+"models")["models"],[])
        self.assertEqual(self.call(self.edit+"pages"),start)
        self.assertEqual(self.call(self.base+"edit/application"),app)
        saved=self.call(path+"save-site",dict(point,confirmed=True))
        self.assertEqual(saved["application"]["purpose"],"work")
        self.assertIn("工作台提案",store.list_audit_logs()[0]["summary"])
        self.assertIn("工作台提案",store.list_pages()["snapshots"]["workspace_home"][-1]["note"])
        page=saved["pages"]["workspace_home"]["schema"]
        self.assertEqual(len(page["links"]),4)
        self.assertEqual(page["links"][0]["field"],"code")
        mid=page["blocks"][-1]["config"]["dataSourceId"]
        self.assertTrue(mid.startswith("md_"))
        self.assertEqual(self.call(self.edit+"models")["models"][0]["rowCount"],0)
        self.call(self.run+"models/"+mid,dict(op="insert",revision=1,confirmed=True,rows=[dict(code="private-row",fee=42)]))
        self.assertEqual(self.call(self.run+"ledger/"+mid,{})["totals"]["fee"]["sum"],42)
        context=self.call(path+"context",{})
        grant=context["models"][0]
        self.assertEqual(grant["revision"],1)
        other=self.call(self.edit+"models",dict(name="不得共享",fields=fields,confirmed=True))["id"]
        shape.update(revision=1,menu=[dict(menu[0],version=2)],data=[grant])
        state.update(structure=shape,blocks=[dict(id="grid",type="fin-grid")])
        req.update(versions=dict(workspace_home=2))
        initial=dict(id="workspace_home",label="订单")
        def extra(source):
            item=dict(id="details",label="明细",ledger=dict(source=source,columns=["code","fee"]))
            return dict(op="plan_site",layout="side",home="workspace_home",pages=[initial,item])
        with self.assertRaises(ValueError):
            review(extra(other))
        with self.assertRaises(ValueError):
            review(extra("orders"))
        req["changes"]=[extra(mid)]
        state["structure"]["data"]=[dict(grant,rows=["private-row"],secret="never-share")]
        safe=agent.public_state(state)
        self.assertNotEqual(agent.scope_key(safe),agent.scope_key(dict(safe,structure=dict(shape,data=[]))))
        with patch("server.assistant.reply",return_value=json.dumps(dict(answer="好",changes=req["changes"]))) as model_call:
            self.call(path+"ask",dict(provider="cli",mode="proposal",prompt="创建明细",state=state,confirmed=True))
            prompt=model_call.call_args.args[2][1]["content"]
            for forbidden in ("private-row","never-share","不得共享",other):
                self.assertNotIn(forbidden,prompt)
        stale=self.call(path+"draft-save",req)
        self.call(self.edit+"models",dict(id=mid,revision=1,name="服务订单",fields=fields,confirmed=True))
        with self.assertRaises(ValueError):
            self.call(path+"save-site",dict(stale,confirmed=True))
        with self.assertRaises(ValueError):
            self.call(path+"draft-save",req)
        self.assertEqual(self.call(path+"draft-list",{})["drafts"][0]["changedModels"],[mid])
        state["structure"]["data"]=[dict(grant,revision=2)]
        next_point=self.call(path+"draft-save",req)
        more=self.call(path+"save-site",dict(next_point,confirmed=True))
        grid=more["pages"]["details"]["schema"]["blocks"][-1]["config"]
        self.assertEqual(grid["dataSourceId"],mid)
        self.assertEqual(grid["hidden"],["group_name"])
        self.assertEqual(self.call(self.run+"ledger/"+mid,{})["total"],1)


    def test_conditional_navigation(self):
        self.setup_project()
        path=self.edit+"agent/"
        fields=[dict(key="code",label="订单编号",type="text"),dict(key="price",label="总价",type="number")]
        models=[dict(alias="orders",name="订单",fields=fields),
                dict(alias="items",name="明细",fields=[dict(fields[0],key="ref"),dict(fields[1],key="fee")])]
        cond=dict(field="price",op="gte",value="80",message="金额不足")
        jump=dict(label="看明细",to="details",sourceField="code",targetField="ref",when=cond)
        home=dict(id="workspace_home",label="订单",ledger=dict(source="orders",columns=["code","price"],jump=jump))
        detail=dict(id="details",label="明细",ledger=dict(source="items",columns=["ref","fee"],total="fee"))
        plan=dict(op="plan_site",layout="side",home="workspace_home",pages=[home,detail],models=models)
        menu=[dict(id="workspace_home",label="首页",version=1)]
        state=dict(page="workspace_home",revision="r1",blocks=[],structure=dict(data=[],revision=0,home="workspace_home",layout="side",menu=menu))
        req=dict(state=state,changes=[plan],confirmed=True,versions=dict(workspace_home=1))
        def test(change):
            candidate=dict(home,ledger=dict(home["ledger"],jump=change))
            return self.call(path+"review",dict(req,changes=[dict(plan,pages=[candidate,detail])]))
        for bad in [dict(to="workspace_home"),dict(to="missing"),dict(action="none"),dict(label="<tag>"),
                    dict(sourceField="missing"),dict(targetField="fee"),dict(targetField="missing"),dict(when=1)]:
            with self.assertRaises(ValueError):
                test(dict(jump,**bad))
        for change in [dict(field="secret"),dict(op="missing"),dict(field="code"),dict(message="{{key}}"),
                       dict(value=""),dict(value="NaN"),dict(value=[]),dict(code="1")]:
            with self.assertRaises(ValueError):
                test(dict(jump,when=dict(cond,**change)))
        with self.assertRaises(ValueError):
            test(dict(jump,when=dict(field="code",op="empty")))
        test(dict(jump,when=dict(field="code",op="filled")))
        test(dict(jump,when=dict(field="code",op="eq",value="A")))
        with self.assertRaises(ValueError):
            self.call(path+"review",dict(req,changes=[dict(plan,pages=[
                dict(home,ledger=dict(home["ledger"],columns=["code"])),detail])]))
        first=test(jump)["sections"]["workspace_home"][0]
        ctrl=first["config"]["controls"][0]
        self.assertEqual(ctrl["jumpWhen"],cond)
        self.assertEqual(ctrl["action"],"page:details")
        point=self.call(path+"draft-save",req)
        result=self.call(path+"save-site",dict(point,confirmed=True))
        main=result["pages"]["workspace_home"]["schema"]
        self.assertEqual(main["links"][0]["relation"],"action-trigger")
        self.assertEqual(ctrl["jumpTable"],result["pages"]["details"]["schema"]["blocks"][-1]["id"])
        graph=self.call(self.edit+"backend/inspect")
        link=next(l for l in graph["links"] if l["kind"]=="跨页")
        self.assertEqual(link["conditionField"],"price")
        self.assertNotIn("金额不足",json.dumps(link,ensure_ascii=False))


    def test_mounted_family_properties(self):
        from server import agent
        tree="tree-select"
        choices=[tree,"cascade-select","transfer-select"]
        prop=dict(property="familyPreset",part="self",value=tree,choices=choices)
        picker=dict(id="picker",type="ui-picker",properties=[prop])
        versions=dict.fromkeys(choices+["date-range","pivot-values","roll-count"],1)
        raw=dict(page="lab",revision="p1",shareProperties=True,blocks=[picker],presetVersions=versions)
        state=agent.public_state(raw)
        change=dict(op="set_property",id="picker",property="familyPreset",part="self",value=choices[1])
        self.assertEqual(state["blocks"][0]["properties"][0]["choices"],choices)
        self.assertEqual(agent.preset_search("选择器",state)[tree]["family"],"选择器")
        self.assertTrue(agent.preset_search("值显示",state)["roll-count"]["available"])
        self.assertFalse(agent.preset_search("值显示",state)["roll-total"]["available"])
        self.assertFalse(agent.public_state(dict(raw,shareProperties=False))["blocks"][0]["properties"])
        agent.validate([change],state)
        for patch in (dict(shareProperties=False),dict(appearanceOnly=True),dict(presetVersions={}),
                      dict(presetVersions={choices[1]:2}),dict(blocks=[dict(picker,locked=True)]),
                      dict(blocks=[dict(picker,properties=[dict(prop,choices=[tree])])]),
                      dict(blocks=[dict(picker,properties=[dict(prop,locked=True)])])):
            with self.assertRaises(ValueError):
                agent.validate([change],agent.public_state(dict(raw,**patch)))
        cross=dict(picker,properties=[dict(prop,choices=choices+["date-range"])])
        with self.assertRaises(ValueError):
            agent.validate([dict(change,value="date-range")],agent.public_state(dict(raw,blocks=[cross])))
        table=dict(id="grid",type="fin-grid",presetFields=dict(name="text",team="text",amount="number"),
                   properties=[dict(property="fieldVisible",part=k,value="show") for k in ("name","team","amount")])
        state=agent.public_state(dict(raw,blocks=[table]))
        cmd=dict(op="add_preset",id="heat",target="grid",title="透视表",preset="pivot-values",
                 version=1,params=dict(rowField="name",colField="team",valueField="amount"),bindings={})
        agent.validate([cmd],state)
        for patch in (dict(colField="name"),dict(valueField="name")):
            with self.assertRaises(ValueError):
                agent.validate([dict(cmd,params=dict(cmd["params"],**patch))],state)

    def test_preset_references(self):
        from server import agent
        self.setup_project()
        path=self.edit+"agent/"
        block=dict(id="grid",type="fin-grid",presetFields={"project":"text","secret":"text","fee":"number"},
                   properties=[dict(property="fieldVisible",part=k,value="hide" if k=="secret" else "show")
                               for k in ("project","secret","fee")])
        raw=dict(page="lab",revision="p1",shareProperties=True,blocks=[block],rows=["never-share"],
                 presetVersions={"search":1,"field-picker":1,"range":1,"calculator":1,"mine":1,
                                 "tree-select":1,"value-interval":1,"linked-form":1,"task-board":1,"custom-board":1,"flow-board":1})
        state=agent.public_state(raw)
        self.assertEqual(state["blocks"][0]["presetFields"],{"project":"text","fee":"number"})
        self.assertNotIn("mine",state["presetVersions"])
        private=agent.public_state(dict(raw,shareProperties=False))
        self.assertNotIn("presetFields",private["blocks"][0])
        def start(mode):
            config=self.call(path+"start",dict(confirmed=True,mode=mode,state=raw))["config"]
            return json.loads(Path(config["args"][-1]).read_text())
        token=start("read")
        def tool(name,args,status=200):
            return self.call("/_agent",dict(token,name=name,arguments=args),status)
        catalog=tool("preset_search",dict(query="指定字段搜索"))["presets"]
        self.assertTrue(catalog["field-picker"]["available"])
        boards=tool("preset_search",dict(query="看板"))["presets"]
        self.assertTrue(all(boards[key]["available"] for key in ("task-board","custom-board","flow-board")))
        status=dict(op="add_preset",id="states",title="进度",preset="custom-board",target="grid",version=1,
                    params=dict(groupField="project",titleField="project",subtitleField="fee",tagField="fee"),bindings={})
        task=dict(status,id="tasks",title="任务",preset="task-board",target="",params={})
        agent.validate([status,task],state)
        for invalid in [dict(task,target="grid"),dict(task,params=dict(move="direct")),
                        dict(status,params=dict(status["params"],tagField="secret"))]:
            with self.assertRaises(ValueError):
                agent.validate([invalid],state)
        with self.assertRaises(ValueError):
            agent.validate([status],private)
        family=tool("preset_search",dict(query="选择器"))["presets"]
        self.assertTrue(family["tree-select"]["available"])
        self.assertFalse(family["transfer-select"]["available"])
        self.assertEqual(family["value-interval"]["family"],"选择器")
        self.assertNotIn("never-share",json.dumps(catalog))
        self.assertFalse(tool("preset_search",dict(query="净值"))["presets"]["nav"]["available"])
        self.assertNotIn("js",tool("preset_search",dict(query="calculator"))["presets"]["calculator"])
        tool("preset_search",dict(query="x"*161),400)
        refs=tool("component_reference",dict(query="Semi"))["presets"]
        self.assertEqual(set(refs),{"tree-select","linked-form"})
        self.assertEqual(refs["tree-select"]["reference"]["component"],"TreeSelect")
        self.assertNotIn("never-share",json.dumps(refs))
        item=dict(preset="tree-select",version=1,params=dict(parent="project",child="fee"))
        slider=dict(preset="value-interval",version=1,params=dict(amount="fee"))
        bundle=dict(op="add_component",id="combo",target="grid",title="条件查询",parts=[item,slider])
        agent.validate([bundle],state)
        for invalid in ([item],[item,dict(slider,version=9)],[item,dict(slider,js="no")],
                        [dict(item,params=dict(parent="project",child="project")),slider],
                        [dict(item,params=dict(parent="secret",child="project")),slider],
                        [item,dict(slider,params=dict(amount="project"))]):
            with self.assertRaises(ValueError):
                agent.validate([dict(bundle,parts=invalid)],state)
        for denied in [private,dict(state,appearanceOnly=True),dict(state,selection=["grid"]),dict(state,presetVersions={})]:
            with self.assertRaises(ValueError):
                agent.validate([bundle],denied)
        ref=catalog["search"]
        cmd=dict(op="add_preset",id="pair",target="grid",title="查找",preset="search",
                 version=ref["version"],params=dict(field="project",trigger="input"),bindings=ref["bind"])
        payload=dict(changes=[cmd],revision="p1")
        tool("canvas_propose",payload,400)
        for bad in [dict(cmd,version=True),dict(cmd,version=2),dict(cmd,js="private"),dict(cmd,id="grid"),
                    dict(cmd,preset="unknown"),dict(cmd,params={}),dict(cmd,params=dict(field="secret",trigger="input")),
                    dict(cmd,params=dict(field="fee",trigger="click")),dict(cmd,bindings={"field":None}),
                    dict(cmd,bindings={"field":dict(preset="range",version=1,output="value")}),
                    dict(cmd,bindings={"field":dict(ref["bind"]["field"],version=2)}),
                    dict(cmd,bindings={"field":dict(ref["bind"]["field"],version=True)}),
                    dict(cmd,bindings={"field":dict(ref["bind"]["field"],script="bad")}),
                    dict(cmd,target="other"),dict(cmd,page="other"),dict(cmd,params=dict(field="unknown",trigger="input"))]:
            with self.assertRaises(ValueError):
                agent.validate([bad],state)
        for denied in [private,dict(state,appearanceOnly=True),dict(state,selection=["other"]),
                       dict(state,presetVersions={"search":1})]:
            with self.assertRaises(ValueError):
                agent.validate([cmd],denied)
        with self.assertRaises(ValueError):
            agent.validate([cmd,cmd],state)
        agent.validate([cmd],state)
        no_table=dict(cmd,preset="document-review",target="",params={},bindings={})
        agent.validate([no_table],dict(state,blocks=[],presetVersions={"document-review":1}))
        with self.assertRaises(ValueError):
            agent.validate([dict(cmd,target="")],state)
        agent.validate([dict(cmd,bindings={})],state)
        agent.validate([dict(cmd,preset="range",bindings={},params=dict(field="fee"))],state)
        with patch("server.assistant.reply",return_value=json.dumps(dict(answer="预设",changes=[cmd]))) as reply:
            req=dict(state=raw,prompt="按指定字段搜索",mode="proposal",provider="cli",confirmed=True)
            self.assertEqual(self.call(path+"ask",req)["changes"],[cmd])
            text=reply.call_args.args[2][1]["content"]
            self.assertIn("field-picker",text)
            self.assertNotIn("never-share",text)
            self.assertNotIn("serverPy",text)
        token=start("propose")
        tool("canvas_propose",dict(payload,revision="old"),400)
        self.assertEqual(tool("canvas_propose",payload)["status"],"pending")
        self.assertIsNone(tool("proposal_status",{})["accepted"])


    @patch("server.model_client.codex_command",return_value=["offline-fixture"])
    @patch("server.model_client.reply")
    def test_development_scope_and_rounds(self,reply,cli):
        self.setup_project()
        before=self.call(self.edit+"pages")
        path=self.edit+"agent/task-"
        state=dict(page="workspace_home",revision="rev",rows=["private"],
                   brief=dict(goal="private"),models=[dict(id="private")],
                   blocks=[dict(id="table",type="fin-grid",source="ds_projects",config=dict(sql="private")),
                           dict(id="locked",type="template-html",locked=True,html="private")])
        req=dict(state=state,prompt="设置紧凑表格",provider="cli",repair=True)
        self.call(self.run+"agent/task-prepare",req,403)
        with self.assertRaises(ValueError):
            self.call(path+"prepare",dict(req,prompt="token=hidden-value"))
        for goals in [["search","search"],["search","private"],"search",[{}]]:
            with self.assertRaises(ValueError):
                self.call(path+"prepare",dict(req,goals=goals))
        packet=self.call(path+"prepare",req)
        self.assertTrue(packet["protect"])
        self.assertFalse(packet["allowDelete"])
        self.assertNotIn("private",json.dumps(packet))
        body=json.loads(packet["messages"][1]["content"])
        self.assertNotIn("delete_block",body["catalog"]["operations"])
        self.assertNotIn("plan_site",body["catalog"]["operations"])
        self.assertTrue(body["canvas"]["blocks"][1]["locked"])
        change=dict(op="set_density",id="table",density="compact")
        result=json.dumps(dict(answer="完成",changes=[change]))
        reply.return_value=result
        step=dict(task=packet["task"],round=1,revision="rev",confirmed=True)
        for bad in [dict(confirmed=False),dict(round=2),dict(revision="changed")]:
            with self.assertRaises(ValueError):
                self.call(path+"step",dict(step,**bad))
        reply.assert_not_called()
        self.assertEqual(self.call(path+"step",step)["changes"],[change])
        self.assertEqual(reply.call_args.args[2],packet["messages"])
        step.update(round=2)
        for issues in ([],[dict(code="private")]):
            with self.assertRaises(ValueError):
                self.call(path+"step",dict(step,issues=issues))
        issue=dict(code="overflow",device="phone",page="workspace_home",pixels=43,
                   id="private",message="private",content="private")
        self.call(path+"step",dict(step,issues=[issue]))
        correction=json.loads(reply.call_args.args[2][1]["content"])["correction"]
        self.assertEqual(correction["previousChanges"],[change])
        self.assertNotIn("private",json.dumps(correction))
        self.assertEqual(correction["issues"][0]["pixels"],43)
        with self.assertRaises(ValueError):
            self.call(path+"step",dict(step,round=3))
        self.assertEqual(reply.call_count,2)
        packet=self.call(path+"prepare",dict(req,prior=[change],repair=False))
        self.assertEqual(json.loads(packet["messages"][1]["content"])["priorChanges"],[change])
        self.assertEqual(packet["limit"],1)
        reply.return_value=json.dumps(dict(answer="删除",changes=[dict(op="delete_block",id="table")]))
        self.assertIn("problem",self.call(path+"step",dict(step,round=1,task=packet["task"])))
        self.assertEqual(before,self.call(self.edit+"pages"))

    @patch("server.model_client.codex_command",return_value=["offline-fixture"])
    @patch("server.model_client.reply")
    def test_development_conflict_and_cancel(self,reply,cli):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        self.setup_project()
        path=self.edit+"agent/task-"
        req=dict(provider="cli",state=dict(page="workspace_home",revision="base"),prompt="调整标题",repair=True)
        def prepare():
            task=self.call(path+"prepare",req)["task"]
            return dict(task=task,confirmed=True,round=1,revision="base")
        step=prepare()
        other=self.call("/projects",dict(name="其他",engine="sqlite"),201)
        with self.assertRaises(ValueError):
            self.call("/p/"+other["id"]+"/edit/api/v1/agent/task-step",step)
        self.call(self.edit+"pages/workspace_home",dict(schema=dict(id="workspace_home",name="changed",blocks=[])))
        with self.assertRaisesRegex(ValueError,"页面版本"):
            self.call(path+"step",step)
        reply.assert_not_called()
        step=prepare()
        example=json.dumps(dict(answer="就绪",changes=[dict(op="rename_page",title="新标题")]))
        started=threading.Event()
        end=threading.Event()
        def pause(*args,**kwargs):
            started.set()
            self.assertTrue(end.wait(5))
            return example
        reply.side_effect=pause
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.call,path+"step",step)
            try:
                self.assertTrue(started.wait(4))
                with self.assertRaises(ValueError):
                    self.call(path+"step",step)
                self.assertTrue(self.call(path+"cancel",step)["closed"])
            finally:
                end.set()
            with self.assertRaisesRegex(ValueError,"取消"):
                future.result(timeout=4)
        reply.side_effect=["bad-private-content",example]
        step=prepare()
        self.assertIn("problem",self.call(path+"step",step))
        self.assertEqual(self.call(path+"step",dict(step,round=2))["changes"][0]["title"],"新标题")
        self.assertNotIn("bad-private-content",str(reply.call_args))
        self.assertEqual(self.call(self.edit+"pages")["pages"]["workspace_home"]["name"],"changed")

    @patch("server.model_client.codex_command",return_value=["offline-fixture"])
    @patch("server.model_client.reply")
    def test_development_repair_preserves_content(self,reply,cli):
        self.setup_project()
        path=self.edit+"agent/task-"
        state=dict(page="workspace_home",revision="r1",sources=["ds_projects"],blocks=[dict(id="note",type="template-html")])
        req=dict(state=state,prompt="搜索和表格",provider="cli",repair=True,allowDelete=True)
        table=dict(op="add_table",id="tbl",title="项目",source="ds_projects")
        search=dict(op="add_search",id="find_projects",title="检索",target="tbl")
        resize=dict(op="resize",id="find_projects",span=6)
        initial=[table,search]
        for changes,issue,expected in [([table],"overflow","未采用修正版"),
                ([*initial,dict(op="delete_block",id="note")],"invalid","不能新增"),
                ([*initial,resize],"overlap","")]:
            task=self.call(path+"prepare",req)["task"]
            step=dict(task=task,confirmed=True,round=1,revision="r1")
            reply.side_effect=[json.dumps(dict(answer="建议",changes=c)) for c in [initial,changes]]
            self.assertEqual(self.call(path+"step",step)["changes"],initial)
            packet=self.call(path+"step",dict(step,round=2,issues=[dict(code=issue,page="workspace_home")]))
            if expected:
                self.assertIn(expected,packet["problem"])
            else:
                self.assertEqual(packet["changes"],changes)

    @patch("server.model_client.reply")
    def test_development_provider_and_expiry(self,reply):
        self.setup_project()
        path=self.edit+"agent/task-"
        address=self.edit+"ai/config"
        config=dict(baseUrl="https://example.test/v1",model="first",apiKey="private-fixture")
        self.call(address,config)
        req=dict(provider="api",prompt="修改标题",state=dict(page="workspace_home",revision="r"))
        def prepare():
            packet=self.call(path+"prepare",req)
            self.assertNotIn("private-fixture",str(packet))
            self.assertEqual(packet["limit"],1)
            return dict(task=packet["task"],confirmed=True,round=1,revision="r")
        step=prepare()
        self.call(address,dict(config,model="other"))
        with self.assertRaisesRegex(ValueError,"模型或接入"):
            self.call(path+"step",step)
        with patch("server.development.time.monotonic",return_value=100):
            step=prepare()
        with patch("server.development.time.monotonic",return_value=701):
            with self.assertRaisesRegex(ValueError,"任务已结束"):
                self.call(path+"step",step)
        with self.assertRaisesRegex(ValueError,"过期"):
            self.call(path+"prepare",dict(req,versions={"workspace_home":999}))
        reply.assert_not_called()

    @patch("server.model_client.codex_command",return_value=["offline-fixture"])
    @patch("server.development.subprocess.run")
    def test_development_doctor_is_offline(self,run,cli):
        self.setup_project()
        path=self.edit+"agent/task-doctor"
        done=lambda text:subprocess.CompletedProcess([],0,stdout=text.encode())
        run.side_effect=[done("--sandbox --ephemeral"),done("private"),done(
            "--ephemeral --ignore-user-config --skip-git-repo-check --sandbox --disable"),done("codex-cli 1.2.3")]
        first=self.call(path,{})
        self.assertFalse(first["ready"])
        self.assertNotIn("private",str(first))
        info=self.call(path,{})
        self.assertTrue(info["ready"])
        self.assertEqual(info["version"],"1.2.3")
        for call in run.call_args_list:
            self.assertIn(call.args[0][1:],(["exec","--help"],["--version"]))
            self.assertNotIn("input",call.kwargs)

    def test_business_repair_constraints(self):
        from server.development import check_repair
        from copy import deepcopy
        original=[dict(op="plan_site",home="main",pages=[
            dict(id="main",ledger=dict(source="orders",columns=["code","fee"],jump=dict(to="detail",when=dict(value="150")))),
            dict(id="detail",ledger=dict(source="items",columns=["code"]))])]
        issues=[dict(code="need_search")]
        fixed=deepcopy(original)
        fixed[0]["pages"][0]["ledger"]["search"]="code"
        check_repair(original,fixed,issues,"main")
        for problem in ("page","field","rule","other"):
            unsafe=deepcopy(fixed)
            pages=unsafe[0]["pages"]
            if problem=="page":
                pages.pop()
            if problem=="field":
                pages[0]["ledger"]["columns"].pop()
            if problem=="rule":
                pages[0]["ledger"]["jump"]["when"]["value"]="0"
            if problem=="other":
                pages[0]["ledger"]["filter"]="code"
            with self.assertRaises(ValueError):
                check_repair(original,unsafe,issues,"main")
        initial=[dict(op="add_table",id="tbl",source="ds_projects")]
        check_repair(initial,[*initial,dict(op="add_search",target="tbl")],issues,"main")
        with self.assertRaises(ValueError):
            check_repair(initial,[dict(op="add_search",target="tbl")],issues,"main")
        with self.assertRaises(ValueError):
            check_repair(initial,[*initial,dict(op="add_table",id="other")],issues,"main")

    def test_business_acceptance(self):
        self.setup_project()
        path=self.edit+"agent/acceptance"
        fields=[dict(key=k,type=t,required=True) for k,t in (
            ("code","text"),("kind","text"),("fee","number"),("due","date"),("paid","boolean"))]
        mid=self.call(self.edit+"models",dict(name="订单",fields=[dict(f,label=f["key"]) for f in fields],confirmed=True))["id"]
        self.call(self.run+"models/"+mid,dict(op="insert",revision=1,confirmed=True,rows=[
            dict(code="private-row",kind="private-kind",fee=42,due="2026-03-10",paid="是")]))
        def snapshot():
            return (self.call(self.edit+"pages"),self.call(self.edit+"models"),
                    self.call(self.run+"ledger/"+mid,{}),self.call(self.run+"ledger/ds_projects",{}))
        before=snapshot()
        req=dict(kind="model",fields=fields,write=True,
                 rankings=[dict(groupBy="kind",metricField="fee",agg="sum")],
                 probes=[dict(kind=k,field=f) for k,f in (("search","code"),("filter","kind"),
                         ("filter","fee"),("filter","due"),("filter","paid"),("search","missing"))])
        self.call(self.run+"agent/acceptance",req,403)
        r=self.call(path,req)
        self.assertNotIn("private",json.dumps(r))
        self.assertEqual(r["write"],"passed")
        self.assertEqual(len(r["page"]["ids"]),2)
        self.assertEqual(r["page"]["total"],6)
        self.assertEqual(r["page"]["totals"]["fee"]["sum"],987)
        self.assertEqual(r["page"]["totals"]["fee"]["avg"],164.5)
        self.assertEqual([v for k,v in r["page"]["rankings"][0]["entries"]],[379,329,279])
        self.assertEqual([x["batch"]["total"] for x in r["results"][:-1]],[1,2,1,1,3])
        mapped=dict(fields=fields,mapping={f["key"]:f["key"] for f in fields})
        self.assertEqual(self.call(path,dict(req,mappings=[mapped,dict(mapped,mapping=dict(code="missing")),
            dict(mapped,mapping=dict(code="code"))]))["mappings"],["passed","field","validation"])
        self.assertEqual(r["results"][-1],dict(error="field"))
        self.assertEqual(r["empty"]["total"],0)
        self.assertEqual(r["cleared"]["total"],6)
        year=self.call(path,dict(req,probes=[dict(kind="year",field="due")]))["results"][0]
        self.assertEqual(year["batch"]["period"],dict(yr=4,n=6))
        self.assertEqual([year["batch"]["total"],year["restored"]["total"]],[4,6])
        self.assertEqual(self.call(path,dict(req,write=False))["write"],"skipped")
        self.assertEqual(self.call(path,dict(kind="projects",write=True))["write"],"passed")
        self.assertEqual(snapshot(),before)
        for extra in [dict(rows=[]),dict(kind="remote"),dict(sql="x"),dict(id=mid),
                      dict(fields=[dict(fields[0],value="private")]),dict(write="yes"),
                      dict(rankings=[dict(groupBy="fee",sql="x")]),dict(probes=req["probes"]*6),
                      dict(probes=[dict(kind="search",field="code",value="private")])]:
            with self.assertRaises(ValueError):
                self.call(path,dict(req,**extra))
        self.assertEqual(snapshot(),before)

    def test_development_external_check(self):
        self.setup_project()
        path=self.edit+"agent/"
        state=dict(page="workspace_home",revision="r1",blocks=[dict(id="tbl",type="fin-grid")])
        req=dict(mode="propose",confirmed=True,state=state)
        args=dict(revision="r1",changes=[dict(op="set_density",id="tbl",density="compact")])
        def tool(name,args=None,status=200):
            return self.call("/_agent",dict(key,name=name,arguments=args or {}),status)
        for mode,grant in (("read",True),("propose",False),("propose",True)):
            auth=self.call(path+"start",dict(req,mode=mode,allowChecks=grant))
            key=json.loads(Path(auth["config"]["args"][-1]).read_text())
            if not tool("canvas_inspect")["checkEnabled"]:
                tool("canvas_check",args,400)
        sync=dict(tab=auth["tab"],state=state)
        current=dict(args,changes=[])
        tool("canvas_propose",current,400)
        ref=dict(id=tool("canvas_check",current)["id"])
        self.assertEqual(self.call(path+"sync",sync)["check"]["changes"],[])
        report=dict(checked=["workspace_home"],business=[dict(page="workspace_home",id="tbl",kind="write",status="pass")])
        self.call(path+"sync",dict(sync,checkId=ref["id"],report=report))
        self.assertEqual(tool("canvas_check_status",ref)["report"]["business"],report["business"])
        self.assertEqual(tool("proposal_status")["status"],"idle")
        for code in ("invalid","binding"):
            ref=dict(id=tool("canvas_check",args)["id"])
            self.assertEqual(tool("canvas_check_status",ref)["status"],"checking")
            tool("canvas_check",args,400)
            self.assertEqual(self.call(path+"sync",sync)["check"]["changes"],args["changes"])
            report=dict(issues=[dict(code=code,message="private"),dict(code="private"),
                                dict(code="phoneRows",device="phone",id="tbl",page="workspace_home",shown=9)],
                        visual=[dict(id="tbl",cut=["private"],shown=9)],reason="private",
                        checked=["workspace_home","private"],sizes=[dict(page="workspace_home",id="tbl",
                        device="phone",height=650,text="private")],impact=dict(added=2,removed=1,custom="private"))
            report["business"]=[dict(page="workspace_home",id="tbl",kind="write",status="pass",
                                      detail="private",label="private",rows=["private"]),
                                dict(page="workspace_home",id="private",kind="write",status="fail"),
                                dict(page="private",id="tbl",kind="write",status="pass"),
                                dict(page="workspace_home",id="tbl",kind="private",status="pass")]
            self.call(path+"sync",dict(sync,checkId=ref["id"],report=report))
            ready=tool("canvas_check_status",ref)
            self.assertEqual(ready["report"]["impact"]["added"],2)
            self.assertIn(dict(code="phoneRows",device="phone",id="tbl",page="workspace_home"),ready["report"]["issues"])
            self.assertNotIn("visual",ready["report"])
            self.assertNotIn("shown",json.dumps(ready))
            self.assertEqual(ready["report"]["business"],[dict(page="workspace_home",id="tbl",kind="write",status="pass")])
            self.assertNotIn("private",json.dumps(ready))
            self.assertEqual(tool("proposal_status")["status"],"idle")
            if code=="invalid":
                tool("canvas_propose",args,400)
        self.call(path+"sync",dict(sync,state=dict(state,revision="r2")))
        tool("canvas_check_status",ref,400)
        self.assertEqual(tool("proposal_status")["status"],"idle")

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
        self.assertEqual(snapshot["designGuide"],tool("block_catalog")["designGuide"]["id"])
        tool("project_pages",status=400)
        self.call(self.edit+"pages/other",dict(schema=dict(id="other",name="second",blocks=[],subtitle="private")))
        self.call("/projects",dict(name="private",engine="sqlite",
                  pages=dict(hidden=dict(id="hidden",name="private",blocks=[]))),201)
        self.call(path+"start",dict(request,sharePages=True))
        key=json.loads(file.read_text())
        directory=tool("project_pages")
        self.assertEqual([p["id"] for p in directory["pages"]],["workspace_home","other"])
        self.assertNotIn("private",json.dumps(directory))
        tool("project_pages",dict(pid="other"),400)
        self.assertNotIn("private",json.dumps(snapshot))
        self.assertIn("add_search",tool("block_catalog")["operations"])
        proposal=dict(revision="r1",changes=[dict(op="rename_page",title="新标题")])
        tool("canvas_propose",proposal,400)
        auth=self.call(path+"start",dict(request,mode="propose"))
        tool("canvas_inspect",status=400)
        key=json.loads(file.read_text())
        tool("project_pages",status=400)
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

    def test_project_assistant(self):
        self.setup_project()
        path=self.edit+"agent/"
        for action in ("context","brief","review","save-batch"):
            self.call(self.run+"agent/"+action,{},403)
        self.assertEqual(self.call(path+"context",{})["version"],0)
        brief=dict(goal="工作台",rules="只改外观",decisions="保留布局")
        first=dict(brief=brief,version=0,confirmed=True)
        self.assertEqual(self.call(path+"brief",first)["version"],1)
        with self.assertRaises(ValueError):
            self.call(path+"brief",first)
        self.assertEqual(self.call(path+"context",{})["brief"],brief)
        self.assertNotIn("保留布局",json.dumps(self.call(self.edit+"assets"),ensure_ascii=False))
        table=dict(id="table",type="fin-grid",source="demo",config={"key":"private"})
        state=dict(page="one",revision="r1",blocks=[table,dict(id="hidden",title="private")],
                   models=[dict(id="model",fields=[dict(key="name",rows=["private"])])],
                   flows=[dict(id="flow",steps=["private"])],brief=brief)
        color=dict(op="set_color",id="table",channel="bg",region="head",color="#2693ffff")
        density=dict(op="set_density",id="table",page="two",density="compact")
        limited=dict(state,selection=["table"],appearanceOnly=True)
        self.call(path+"review",dict(state=limited,changes=[color]))
        for op in (dict(color,id="hidden"),dict(color,color="bad"),dict(op="rename",id="table",title="x"),density):
            with self.assertRaises(ValueError):
                self.call(path+"review",dict(state=limited,changes=[op]))
        request=dict(mode="proposal",provider="cli",prompt="统一外观",confirmed=True)
        with patch("server.assistant.reply",return_value=json.dumps(dict(answer="ok",changes=[color]))) as reply:
            self.call(path+"ask",dict(request,state=limited))
            canvas=json.loads(reply.call_args.args[2][1]["content"])["canvas"]
            self.assertFalse({"brief","models","flows"} & canvas.keys())
            self.assertNotIn("private",json.dumps(canvas))
        state.update(extraPages=[dict(page="two",revision="r1",blocks=[table])],shareBrief=True,shareResources=True)
        with patch("server.assistant.reply",return_value=json.dumps(dict(answer="ok",changes=[color,density]))) as reply:
            proposal=self.call(path+"ask",dict(request,state=state))
            self.assertEqual(proposal["changes"],[color,density])
            canvas=json.loads(reply.call_args.args[2][1]["content"])["canvas"]
            self.assertEqual(canvas["brief"],brief)
            self.assertEqual(canvas["models"][0]["fields"],[dict(key="name")])
            self.assertNotIn("private",json.dumps([canvas["extraPages"],canvas["flows"]]))
        auth=self.call(path+"start",dict(state=state,mode="propose",confirmed=True))
        key=json.loads(Path(auth["config"]["args"][-1]).read_text())
        args=dict(revision="r1",changes=[color,density])
        pending=self.call("/_agent",dict(key,name="canvas_propose",arguments=args))
        with self.assertRaises(ValueError):
            self.call(path+"sync",dict(tab=auth["tab"],state=dict(state,extraPages=[])))
        self.call(path+"decision",dict(tab=auth["tab"],state=state,id=pending["id"],decision="applied",accepted=[1]))
        self.assertEqual(self.call("/_agent",dict(key,name="proposal_status",arguments={}))["accepted"],[1])

    def test_project_batch_version_conflict(self):
        self.setup_project()
        path=self.edit+"agent/save-batch"
        pages={}
        for key in ("one","two"):
            schema=dict(id=key,name=key,blocks=[])
            self.call(self.edit+"pages/"+key,dict(schema=schema,expectedVersion=0))
            pages[key]=dict(schema=dict(schema,name="new "+key),expectedVersion=1)
        with self.assertRaises(ValueError):
            self.call(path,dict(pages=pages))
        pages["two"]["expectedVersion"]=2
        with self.assertRaises(ValueError):
            self.call(path,dict(pages=pages,confirmed=True))
        before=self.call(self.edit+"pages")
        self.assertEqual(before["versions"],dict(one=1,two=1,workspace_home=1))
        self.assertEqual(before["pages"]["one"]["name"],"one")
        pages["two"]["expectedVersion"]=1
        self.call(path,dict(pages=pages,confirmed=True))
        after=self.call(self.edit+"pages")
        self.assertEqual(after["versions"],dict(one=2,two=2,workspace_home=1))
        self.assertEqual(after["pages"]["one"]["name"],"new one")

    @patch("server.model_client.codex_command",return_value=["offline-fixture"])
    @patch("server.model_client.reply")
    def test_chat_scope(self,reply,cli):
        self.setup_project()
        path=self.edit+"agent/task-"
        state=dict(page="workspace_home",revision="rev",blocks=[dict(id="tbl",type="fin-grid",source="ds_projects")])
        turn=dict(question="调整行距",answer="哪一张表？")
        req=dict(state=state,prompt="第二张",provider="cli",conversation=[turn])
        for extra in (dict(conversation=[turn]*4),dict(conversation=[dict(turn,role="system")]),
                      dict(conversation=None),dict(allowDelete=True),dict(protect=False),dict(repair=True)):
            with self.assertRaises(ValueError):
                self.call(path+"prepare",dict(req,**extra))
        reply.assert_not_called()
        question=dict(answer="哪一张表？",need="table",changes=[])
        for i,result in enumerate((question,dict(question,need="other"),dict(question,options=["foreign"]),
                                   dict(question,changes=[dict(op="set_density",id="tbl",density="compact")]))):
            packet=self.call(path+"prepare",req)
            self.assertEqual(packet["limit"],1)
            self.assertEqual(json.loads(packet["messages"][1]["content"])["conversation"],[turn])
            reply.return_value=json.dumps(result)
            plan=self.call(path+"step",dict(task=packet["task"],round=1,revision="rev",confirmed=True))
            if i==0:
                self.assertEqual(plan["need"],"table")
                self.assertEqual(plan["changes"],[])
            else:
                self.assertIn("problem",plan)
                self.assertNotIn("changes",plan)
            self.call(path+"cancel",dict(task=packet["task"]))

    def test_assistant_reference_inputs(self):
        self.setup_project()
        path=self.edit+"agent/"
        state=dict(page="workspace_home",revision="r1",blocks=[])
        raw=b"\xff\xd8\xfftest\xff\xd9"
        image="data:image/jpeg;base64,"+base64.b64encode(raw).decode("ascii")
        req=dict(state=state,prompt="参考 https://example.org/studio",provider="cli",
                 mode="question",confirmed=True,images=[image,image],cliModel="fixture-1")
        paths=[]
        def local(command,**kwargs):
            self.assertEqual(command[command.index("--model")+1],"fixture-1")
            self.assertEqual(command.count("--image"),2)
            self.assertEqual(command[-1],"-")
            self.assertIn("read-only",command)
            self.assertNotIn(b"base64",kwargs["input"])
            for index,arg in enumerate(command):
                if arg=="--image":
                    path=Path(command[index+1])
                    self.assertEqual(path.parent,Path(kwargs["cwd"]).resolve())
                    self.assertEqual(path.read_bytes(),raw)
                    paths.append(path)
            return subprocess.CompletedProcess(command,0,b"OK")
        with patch("server.model_client.codex_command",return_value=["offline-fixture"]), \
             patch("server.model_client.subprocess.run",side_effect=local) as run:
            for extra in [dict(images="url"),dict(images=[image]*4),dict(images=["/tmp/x"]),
                          dict(images=["https://example.org/a.jpg"]),dict(images=[image[:-4]+"@@!!"]),
                          dict(cliModel="--help"),dict(cliModel="x --flag"),dict(confirmed=False),
                          dict(prompt="https://name:private@example.org/"),dict(prompt="https://example.org/?token=private")]:
                with self.assertRaises(ValueError):
                    self.call(path+"ask",dict(req,**extra))
            run.assert_not_called()
            packet=self.call(path+"task-prepare",req)
            self.assertIn("fixture-1",packet["destination"])
            self.assertNotIn(image,json.dumps(packet))
            self.call(path+"task-cancel",dict(task=packet["task"]))
            run.assert_not_called()
            self.assertEqual(self.call(path+"ask",req)["answer"],"OK")
            self.assertTrue(paths and all(not file.exists() for file in paths))
        cfg=dict(baseUrl="https://example.test/v1/responses",model="vision")
        self.call(self.edit+"ai/config",cfg)
        with patch("server.ai_gateway.request_json") as send:
            send.return_value=dict(output=[dict(type="message",content=[dict(type="output_text",text="OK")])])
            with self.assertRaises(ValueError):
                self.call(path+"ask",dict(req,provider="api"))
            send.assert_not_called()
            self.call(path+"ask",dict(req,provider="api",cliModel=""))
            payload=json.loads(send.call_args.args[0].data)
            self.assertFalse(payload["store"])
            parts=payload["input"][-1]["content"]
            self.assertEqual(parts[0]["type"],"input_text")
            self.assertEqual(parts[1:],2*[dict(type="input_image",image_url=image)])

    @patch("server.model_client.codex_command",return_value=["offline-fixture"])
    @patch("server.model_client.reply")
    def test_editor_rules(self,reply,cli):
        self.setup_project()
        api=self.edit+"agent/"
        endpoint=self.base+"edit/ai-edit-rules"
        before=self.call(self.edit+"pages")
        initial=self.call("/ai-edit-rules")
        self.assertEqual(initial,self.call(endpoint))
        self.assertFalse((self.center.root/"ai-edit-rules.json").exists())
        self.assertIn("工程工具优先",initial["order"])
        self.assertIn("左一点",initial["default"])
        self.call(self.base+"run/ai-edit-rules",status=403)
        self.call(self.base+"run/ai-edit-rules",{},403)
        state=dict(page="workspace_home",revision="v1",blocks=[dict(id="g",type="fin-grid")])
        data=dict(state=state,provider="cli",prompt="把表头向左挪一点",conversation=[])
        task=self.call(api+"task-prepare",data)
        self.assertIn(initial["order"],task["messages"][0]["content"])
        text="保留海蓝色的表头，优先检查对比度。"
        rules=dict(prompt=text,share=False)
        for value in (" ", "x"*2001, "token: private", "https://example.org/", "<script>", {}, False):
            with self.assertRaises(ProjectError):
                self.call(endpoint,dict(revision="",rules=dict(rules,prompt=value)))
        saved=self.call(endpoint,dict(revision="",rules=rules))
        self.call("/ai-edit-rules",dict(revision="",rules=rules),409)
        self.assertEqual(self.call("/ai-edit-rules")["rules"],rules)
        self.assertNotIn(text,self.call(self.base+"edit").decode())
        other=self.call("/projects",dict(name="另一个",engine="sqlite"),201)["id"]
        self.assertEqual(self.call("/p/"+other+"/edit/ai-edit-rules")["rules"],rules)
        with self.assertRaisesRegex(ValueError,"规则已变化"):
            self.call(api+"task-step",dict(task=task["task"],round=1,revision="v1",confirmed=True))
        reply.assert_not_called()
        task=self.call(api+"task-prepare",dict(data,rules="client override"))
        reply.return_value=json.dumps(dict(answer="待预览",changes=[]))
        self.call(api+"task-step",dict(task=task["task"],round=1,revision="v1",confirmed=True))
        self.assertIn(text,reply.call_args.args[2][0]["content"])
        self.assertNotIn("client override",str(reply.call_args))
        with patch("server.assistant.reply",return_value="建议") as model:
            self.call(api+"ask",dict(data,confirmed=True,mode="question"))
            self.assertIn(text,model.call_args.args[2][0]["content"])
            model.return_value=json.dumps(dict(picks=[dict(n=1,tool="fieldShift",value=-4)]))
            self.call(api+"ink-tools",dict(provider="api",confirmed=True,items=[
                dict(n=1,text="靠起始位置",area="header",tools=["fieldShift"])]))
            self.assertIn(text,model.call_args.args[2][0]["content"])
            self.assertNotIn("workspace_home",str(model.call_args))
            fine=dict(provider="api",confirmed=True,items=[dict(n=1,text="金额更突出",area="cell",tools=["partStyle"])])
            answer=dict(picks=[dict(n=1,tool="partStyle",value=dict(size=16,weight=700))])
            model.return_value=json.dumps(answer)
            self.assertEqual(self.call(api+"ink-tools",fine)["picks"],answer["picks"])
            for invalid in (dict(size=88),dict(color="url(a)"),dict(x=1,y=2,size=14,padding=2),dict(id="other")):
                model.return_value=json.dumps(dict(picks=[dict(n=1,tool="partStyle",value=invalid)]))
                with self.assertRaisesRegex(ValueError,"工具选项"):
                    self.call(api+"ink-tools",fine)
        auth=self.call(api+"start",dict(state=state,confirmed=True,mode="read"))
        key=json.loads(Path(auth["config"]["args"][-1]).read_text())
        def external():
            return self.call("/_agent",dict(key,name="block_catalog",arguments={}))["editRules"]
        self.assertIn("先判断能否直接调整",external())
        self.assertNotIn(text,external())
        updated=self.call(endpoint,dict(saved,rules=dict(rules,share=True)))
        self.assertIn(text,external())
        self.call(endpoint,dict(updated,rules=dict(prompt=initial["default"],share=False)))
        self.assertEqual(self.call(endpoint)["rules"],dict(prompt=None,share=False))
        self.assertNotIn(text,external())
        self.assertEqual(before,self.call(self.edit+"pages"))

    def test_bad_editor_rules_are_preserved(self):
        path=self.center.root/"ai-edit-rules.json"
        path.write_text("broken")
        self.assertIn("error",self.call("/ai-edit-rules"))
        self.assertIn("先判断能否直接调整",self.center.edit_prompt())
        with self.assertRaises(ProjectError):
            self.call("/ai-edit-rules",dict(revision="",rules=dict(prompt="新规则",share=False)))
        self.assertEqual(path.read_text(),"broken")

    def test_single_image_reference(self):
        self.setup_project()
        path=self.edit+"agent/"
        state=dict(page="workspace_home",revision="demo",selection=["grid"],appearanceOnly=True,
                   blocks=[dict(id="grid",type="fin-grid"),dict(id="unshared",type="fin-grid")])
        image="data:image/jpeg;base64,"+base64.b64encode(b"\xff\xd8\xfftest\xff\xd9").decode()
        mark=dict(box=[0,50,950,420],text="表头用这个颜色")
        ref=dict(mode="style",target="grid",marks=[mark,dict(box=[200,500,500,1000],text="")])
        req=dict(state=state,prompt="参考样图",mode="proposal",provider="api",confirmed=True,
                 images=[image],imageReference=ref)
        self.call(self.edit+"ai/config",dict(baseUrl="https://example.test/v1/responses",model="vision"))
        def answer(change):
            raw=json.dumps(dict(answer="供审核",changes=[change]))
            return dict(output=[dict(type="message",content=[dict(type="output_text",text=raw)])])
        with patch("server.ai_gateway.request_json") as send:
            for change in [dict(images=[]),dict(images=[image,image]),dict(state=dict(state,appearanceOnly=False)),
                           dict(state=dict(state,selection=[])),dict(imageReference=dict(ref,target="unshared")),
                           dict(imageReference=dict(ref,mode="script")),dict(imageReference=dict(ref,marks=[mark]*9)),
                           dict(imageReference=dict(ref,raw="private")),dict(imageReference=None),
                           *[dict(imageReference=dict(ref,marks=[m])) for m in
                             [None,dict(mark,path="/tmp/x"),dict(mark,text="token=private"),dict(mark,text="x"*241),
                              dict(mark,text="https://name:private@example.org/"),dict(mark,colors=["red"]),
                              dict(mark,colors=["#abcdef"]*5),
                              dict(mark,box=[0,0,False,1]),dict(mark,box=[0,1,9,1]),dict(mark,box=[1,0,1001,50])]]]:
                for endpoint in ("ask","task-prepare"):
                    with self.assertRaises(ValueError,msg=str(change)):
                        self.call(path+endpoint,dict(req,**change))
            send.assert_not_called()
            task=self.call(path+"task-prepare",dict(req,allowDelete=True,protect=False))
            self.assertFalse(task["allowDelete"])
            self.assertTrue(task["protect"])
            content=json.loads(task["messages"][-1]["content"])
            self.assertEqual(content["imageReference"],ref)
            self.assertNotIn("unshared",json.dumps(content["canvas"]))
            self.assertNotIn("base64",json.dumps(task))
            self.assertNotIn("rename",content["catalog"]["operations"])
            self.call(path+"task-cancel",dict(task=task["task"]))
            send.assert_not_called()
            allowed=dict(op="set_color",id="grid",region="head",channel="bg",color="#354261")
            send.return_value=answer(allowed)
            self.assertEqual(self.call(path+"ask",req)["changes"],[allowed])
            sent=json.loads(send.call_args.args[0].data)["input"]
            parts=sent[-1]["content"]
            self.assertEqual(json.loads(parts[0]["text"])["imageReference"],ref)
            self.assertEqual(parts[1:], [dict(type="input_image",image_url=image)])
            rename=dict(op="rename",id="grid",title="改标题")
            for bad in (rename,dict(allowed,id="unshared"),dict(op="delete_block",id="grid")):
                send.return_value=answer(bad)
                with self.assertRaises(ValueError):
                    self.call(path+"ask",req)
            edit=dict(req,state=dict(state,appearanceOnly=False),imageReference=dict(ref,mode="edit",marks=[]))
            send.return_value=answer(rename)
            self.assertEqual(self.call(path+"ask",edit)["changes"],[rename])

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
            live=self.call(release+"/api/v1/ledger/ds_conn_quote",{})["dataset"]
            self.assertTrue(live["local"])
            self.assertEqual(live["revision"],2)
            inventory=self.call(release+"/api/v1/datasources")["datasources"]
            self.assertEqual(next(d for d in inventory if d["id"]=="ds_conn_quote")["dataset"],live)
            local=self.call(release+"/api/v1/flows/datasets")["datasets"][0]
            self.assertFalse(local["ready"])
            self.assertEqual(local["status"],live)
            self.assertEqual(store.query_datasource("ds_conn_quote")["rows"][0]["rate"],12)
            self.call(prefix+"restore",dict(draft,revision=2))
            self.assertFalse(self.call(release+"/api/v1/ledger/ds_conn_quote",{})["dataset"].get("local"))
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



    def test_admin_batch_and_jump_graph(self):
        self.setup_project()
        def admin(kind):
            return dict(id="admin_"+kind,name=kind,systemPage=kind,blocks=[
                dict(id="bar",type="toolbar",config=dict(controls=[])),
                dict(id="grid",type="fin-grid",config=dict(dataSourceId="sys_"+kind))])
        route=self.edit+"backend/admin-pages"
        self.call(route,dict(pages=[admin("jobs")]),400)
        self.call(route,dict(pages=[admin("jobs"),admin("sources")],confirmed=True))
        self.call(route,dict(pages=[admin("interfaces"),admin("jobs")],confirmed=True),400)
        self.assertNotIn("admin_interfaces",self.call(self.edit+"pages")["pages"])
        jump=dict(id="detail",action="page:admin_jobs",sourceField="key",targetField="name",jumpTable="missing")
        self.call(self.edit+"pages/home",dict(schema=dict(id="home",blocks=[
            dict(id="bar",type="toolbar",config=dict(controls=[jump]))])))
        report=self.call(self.edit+"backend/inspect")
        self.assertIn("column",[p["reason"] for p in report["problems"]])
        self.assertEqual([l["key"] for l in report["links"] if l["kind"]=="跨页"],["admin_jobs"])
        self.call(self.run+"backend/admin-pages",dict(pages=[admin("interfaces")],confirmed=True),403)

    def test_interface_switch_and_runtime(self):
        self.setup_project()
        self.call(self.edit+"plugins/install-example",dict(id="core_universal_analytics"))
        ref="core_universal_analytics/summarize"
        route=self.edit+"interfaces"
        item=next(a for a in self.call(route)["items"] if a["id"]==ref)
        request=dict(action=ref,enabled=False,version=item["version"],confirmed=True)
        self.call(route,dict(request,confirmed=False),400)
        self.call(route,dict(request,version="outdated"),400)
        self.call(self.run+"interfaces",request,403)
        self.call(route,request)
        self.call(route,request,409)
        self.assertNotIn(ref,self.call(self.edit+"flows")["services"])
        action=self.run+"plugins/core_universal_analytics/actions/summarize"
        execute=dict(payload=dict(dataSourceId="ds_projects"),confirmed=True)
        self.call(action,execute,403)
        self.call(self.base+"publish",dict(mode="template",confirm=True),201)
        self.call(route,dict(request,enabled=True))
        self.assertIn(ref,self.call(self.edit+"flows")["services"])
        self.assertTrue(self.call(action,execute)["ok"])
        with zipfile.ZipFile(io.BytesIO(self.call(self.base+"v1/package",dict(confirm=True)))) as z:
            with tempfile.TemporaryDirectory() as root:
                z.extractall(root)
                env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_","PYTHON"))}
                env["CANVASDESK_DATA"]=str(Path(root)/"installed")
                subprocess.run([sys.executable,"-E","-s","-B","-c","""
import json
from server.runtime import Runtime
app=Runtime(0)
try:
    def post(route,data):
        return app.route(None,"POST","/api/v1/"+route,json.dumps(data).encode())[0]
    path="plugins/core_universal_analytics/actions/summarize"
    request=dict(payload=dict(dataSourceId="ds_projects"),confirmed=True)
    assert post(path,request)==403
    entries=json.loads(app.route(None,"GET","/api/v1/interfaces",b"")[2])
    item=next(a for a in entries["items"] if a["id"].endswith("/summarize"))
    assert not item["enabled"]
    assert post("interfaces",dict(action=item["id"],version=item["version"],enabled=True,confirmed=True))==200
    assert post(path,request)==200
finally:
    app.close()
"""],cwd=root,env=env,check=True,timeout=30)

    def test_design_graph_and_template(self):
        self.setup_project()
        store=self.center.store("sqlite",self.pid)
        plan=dict(format="json",path="private_path",fields=[dict(source="raw_input",key="amount",label="金额",type="number")])
        for id in ("used","unused_fixture"):
            store.save_connector_adapter(id,dict(name=id,adapterKind="mapped",adapterCode=json.dumps(plan),
                confirmed=True,importRows=True,endpointUrl="https://private.example.invalid/source",
                secretToken="SENSITIVE_SAMPLE",rawText='{"private_path":[{"raw_input":12345}]}'))
        primary=dict(id="grid",type="fin-grid",config=dict(dataSourceId="ds_conn_used"))
        view=dict(id="chart",type="chart-deck",config=dict(sources={"sale":"ds_conn_used","check":"md_missing"}))
        for pid,blocks in (("first",[primary]),("second",[view])):
            self.call(self.edit+"pages/"+pid,dict(schema=dict(id=pid,name=pid,blocks=blocks)))
        report=self.call(self.edit+"backend/inspect")
        self.assertEqual({l["page"] for l in report["links"] if l["key"]=="ds_conn_used"},{"first","second"})
        self.assertIn("model",[p["reason"] for p in report["problems"]])
        self.assertNotIn("private.example",str(report))
        self.assertFalse(self.call(self.base+"publish/check",dict(mode="template"))["ok"])
        with self.assertRaisesRegex(ProjectError,"找不到数据模型"):
            self.call(self.base+"publish",dict(mode="template",confirm=True))
        del view["config"]["sources"]["check"]
        self.call(self.edit+"pages/second",dict(expectedVersion=1,schema=dict(id="second",name="second",blocks=[view])))
        self.call(self.base+"publish",dict(mode="template",confirm=True),201)
        path=self.base+"v1"
        for k in ("data","internal","documents"):
            with self.assertRaises(ProjectError):
                self.call(path+"/package",{"confirm":True,k:True})
        with zipfile.ZipFile(io.BytesIO(self.call(path+"/package",dict(confirm=True)))) as z:
            self.assertFalse(any(n.startswith("data/") for n in z.namelist()))
            raw=z.read("release.json").decode()
            for marker in ("private.example","raw_input","private_path","unused_fixture","SENSITIVE_SAMPLE","credentialEnv"):
                self.assertNotIn(marker,raw)
            self.assertEqual([c["id"] for c in json.loads(raw)["connectors"]],["used"])
        query="datasources/ds_conn_used/query"
        self.assertEqual(self.call(path+"/api/v1/"+query,{})["rows"],[])
        docs=path+"/api/v1/source-docs/"
        form=dict(id="used",version="1.0.0",confirmed=True)
        self.call(docs+"save",dict(form,files=[],note="字段设置",revision=0))
        self.call(docs+"apply",dict(form,revision=1,plan=plan,rawText='{"private_path":[{"raw_input":91}]}'))
        self.assertEqual(self.call(path+"/api/v1/"+query,{})["rows"][0]["amount"],91)
        self.assertEqual(self.call(self.run+query,{})["rows"][0]["amount"],12345)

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


    def test_ledger_period_and_duplicates(self):
        self.setup_project()
        fields=[dict(key="day",label="日期",type="date"),dict(key="team",label="团队",type="text")]
        mid=self.call(self.edit+"models",dict(name="服务",fields=fields,confirmed=True))["id"]
        rows=[dict(day="2026-06-01",team=t) for t in ("Ab","b"," AB ","","")]
        rows.append(dict(day="2025-06-01",team="b"))
        self.call(self.run+"models/"+mid,dict(op="insert",rows=rows,revision=1,confirmed=True))
        ledger=self.run+"ledger/"+mid
        period=dict(field="day",year=2026,all=False)
        opts=dict(size=1,duplicateKeys=["team"],period=period)
        for page in range(1,6):
            result=self.call(ledger,dict(opts,page=page))
            self.assertEqual(result["total"],5)
            self.assertEqual(result["periodCounts"],dict(n=6,yr=5))
            row=result["rows"][0]
            self.assertEqual(result["duplicates"]["team"],
                             [row["id"]] if (row["team"] or "").strip().lower()=="ab" else [])
        self.assertEqual(len(self.call(ledger+"/csv",opts).decode("utf-8-sig").splitlines()),6)
        both=self.call(ledger,dict(opts,period=dict(period,all=True),size=10))
        self.assertEqual(len(both["duplicates"]["team"]),4)
        for invalid in (dict(duplicateKeys=["other"]),dict(period=dict(period,year=12)),
                        dict(period=dict(period,field="other")),dict(period=dict(period,all=1))):
            self.call(ledger,invalid,400)

    def test_choice_paths_and_bounds(self):
        self.setup_project()
        fields=[dict(key=k,label=k,type="number" if k=="fee" else "text") for k in ("dept","item","fee")]
        mid=self.call(self.edit+"models",dict(name="路径",fields=fields,confirmed=True))["id"]
        rows=[dict(dept=a,item=b,fee=n) for a,b,n in (("甲","同名",0),("乙","同名",8),("甲","二",12),("乙","二",20))]
        self.call(self.run+"models/"+mid,dict(op="insert",rows=rows,revision=1,confirmed=True))
        url=self.run+"ledger/"+mid
        path=dict(keys=["dept","item"])
        bounds=dict(keys=["fee"],bounds=True)
        pairs=dict(parent="dept",field="item",pairs=[["甲","同名"],["乙","二"]])
        opts=dict(choiceSets=[path,bounds],searches=[pairs,dict(field="fee",minValue=0,maxValue=20)],size=1)
        result=self.call(url,opts)
        self.assertEqual((result["total"],len(result["rows"]),result["totals"]["fee"]["sum"]),(2,1,20))
        self.assertEqual(len(result["choiceSets"][0]["values"]),4)
        self.assertEqual(result["choiceSets"][1]["values"],[0,20])
        self.assertEqual(len(self.call(url+"/csv",opts).decode("utf-8-sig").splitlines()),3)
        self.assertEqual(self.call(url,dict(searches=[pairs,dict(field="fee",minValue=0,maxValue=0)]))["total"],1)
        for bad in (dict(pairs,pairs=[]),dict(pairs,pairs=[["甲"]]),dict(pairs,parent="unknown"),
                    dict(pairs,pairs=pairs["pairs"]*51),dict(field="fee",minValue=2,maxValue=1),
                    dict(field="fee",maxValue=2),dict(field="fee",minValue=0,maxValue=True)):
            self.call(url,dict(searches=[bad]),400)
        for bad in ([dict(keys=["missing","dept"])],[dict(keys=["dept"],bounds=True)],[path]*17):
            self.call(url,dict(choiceSets=bad),400)

    def test_multi_filter_and_range(self):
        self.setup_project()
        fields=[dict(key='kind',label='类别',type='text'),dict(key='fee',label='金额',type='number')]
        mid=self.call(self.edit+'models',dict(name='项目',fields=fields,confirmed=True))['id']
        rows=[dict(kind=name,fee=i*10) for i,name in enumerate(('甲','乙','丙','甲','乙'))]
        self.call(self.run+'models/'+mid,dict(op='insert',rows=rows,revision=1,confirmed=True))
        ledger=self.run+'ledger/'+mid
        opts=dict(searches=[dict(field='kind',values=['甲','乙']),dict(field='fee',minValue=20)],size=1)
        self.assertEqual(self.call(ledger,opts)['total'],2)
        self.assertEqual(self.call(ledger,opts)['totals']['fee']['sum'],70)
        self.assertEqual(len(self.call(ledger+'/csv',opts).decode('utf-8-sig').splitlines()),3)
        for bad in [dict(field='kind',values=[]),dict(field='other',values=['甲']),
                    dict(field='fee',values=['bad']),dict(field='kind',minValue=2),dict(field='fee',minValue=False)]:
            self.call(ledger,dict(searches=[bad]),400)

    def test_ledger_range(self):
        self.setup_project()
        fields=[dict(key="day",label="日期",type="text"),dict(key="value",label="金额",type="number")]
        mid=self.call(self.edit+"models",dict(name="日期测试",fields=fields,confirmed=True))["id"]
        rows=[dict(day=f"2026-08-{i:02d}T23:59",value=i) for i in range(1,32)]
        self.call(self.run+"models/"+mid,dict(op="insert",rows=rows,revision=1,confirmed=True))
        ledger=self.run+"ledger/"+mid
        def query(start,end,field="day",status=200):
            return self.call(ledger,dict(searches=[{"field":field,"from":start,"to":end}],size=10),status)
        result=query("2026-08-03","2026-08-28")
        self.assertEqual(result["total"],26)
        self.assertEqual(result["totals"]["value"]["sum"],sum(range(3,29)))
        self.assertEqual(query("2026-08-18","2026-08-18")["total"],1)
        self.assertEqual(query("2026-09-01","2026-09-30")["total"],0)
        query("2026-08-31","2026-08-01",status=400)
        query("2026-02-30","2026-08-01",status=400)
        for field in ("","missing","value"):
            query("2026-08-01","2026-08-31",field,400)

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
        rank=dict(groupBy="name",metricField="value",agg="sum")
        stats=[rank,dict(rank,agg="avg"),dict(groupBy="name",agg="count")]
        summary=self.call(ledger,dict(opts,rankings=stats))
        self.assertEqual(summary["rows"],data["rows"])
        for ranking,v in zip(summary["rankings"],[sum(values),sum(values)/len(values),len(values)]):
            self.assertEqual(ranking["entries"],[["组1",v]])
        all_rows=self.call(ledger,dict(size=1,page=5,rankings=stats))
        self.assertEqual(len(all_rows["rankings"][0]["entries"]),3)
        self.assertEqual(sum(v for _,v in all_rows["rankings"][0]["entries"]),sum(range(n)))
        self.assertEqual(self.call(ledger,dict(kw="不存在",rankings=stats))["rankings"][0]["entries"],[])
        for invalid in ([dict(rank,agg="median")],[dict(rank,groupBy="none")],[dict(rank,metricField="name")],
                        [dict(rank,metricField=[])],[rank]*9,{},[None]):
            self.call(ledger,dict(rankings=invalid),400)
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
            self.assertEqual((spec["id"],spec["seconds"]),(timer,0))
            self.assertEqual(len(self.call(v+"/api/v1/flows")["runs"]),0)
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

    def test_backend_studio(self):
        self.setup_project()
        api=self.edit+"backend/"
        save=dict(name="独立积木",code='def handle(payload, ctx):\n    return {"value": payload["x"] * 2}',confirmed=True)
        self.call(self.run+"backend/inspect",status=403)
        self.call(api+"save",dict(save,confirmed=False),400)
        self.call(api+"save",dict(save,code='not a handler'),400)
        a=self.call(api+"save",save)
        b=self.call(api+"save",dict(save,id=a["id"],code=save["code"].replace("* 2","* 3")))
        self.assertNotEqual(a["action"],b["action"])
        self.call(api+"save",dict(save,id=a["id"]),400)
        self.assertNotIn("独立积木",str(self.call(self.run+"assets")))
        fid=self.flow([dict(type="code",action=a["action"]),dict(type="formula",key="ratio",expr="[value]/[x]")],defaults={"x":4})
        path=self.run+"flows/"+fid+"/run"
        self.call(path,dict(confirmed=True,revision=1,input={"x":4}))
        r=self.call(self.run+"flows")["runs"][0]
        self.assertEqual(r["fields"]["value"],8)
        self.call(path,dict(confirmed=True,revision=1,input={"x":0,"confidential":"not-a-prompt"}))
        report=self.call(api+"inspect")
        self.assertEqual(len(report["codes"]),2)
        self.assertEqual(report["links"][0]["key"],a["action"])
        self.assertIn("zero",[p["reason"] for p in report["problems"]])
        with patch("server.model_client.reply",return_value="建议核对分母") as model:
            self.call(api+"diagnose",dict(provider="cli"),400)
            model.assert_not_called()
            self.call(api+"diagnose",dict(provider="cli",confirmed=True))
            sent=str(model.call_args.args[2])
            self.assertNotIn("not-a-prompt",sent)
            self.assertNotIn("payload",sent)
            self.assertIn("zero",sent)
        self.assertEqual(len(self.call(self.run+"flows")["runs"]),2)

    def test_backend_simulate(self):
        self.setup_project()
        api=self.edit+"backend/"
        nodes=[dict(type="formula",expr="[n]/[d]",key="r"),dict(type="approval"),dict(type="log")]
        defaults={"n":20,"d":4,"private":"NOT_SHARED"}
        body=dict(confirmed=True,draft=dict(name="分式",nodes=nodes,defaults=defaults))
        res=self.call(api+"simulate",body)
        self.assertEqual((res["status"],res["fields"]["r"]),("stopped",5))
        self.assertEqual(self.call(api+"simulate",dict(body,step=1))["status"],"done")
        self.assertEqual(self.call(api+"simulate",dict(body,input={"d":0}))["status"],"failed")
        self.assertFalse(self.call(self.edit+"flows")["runs"])
        self.assertFalse(self.call(self.edit+"flows")["flows"])
        fid=self.flow(nodes,defaults=defaults)
        recipe=self.call(api+"export",dict(confirmed=True,id=fid,revision=1))
        self.assertNotIn("NOT_SHARED",str(recipe))
        self.assertEqual(recipe["inputs"],list(defaults))
        self.setup_project()
        self.flow(recipe["nodes"],recipe={"id":fid,"version":1},defaults={"n":1,"d":2})
        self.assertEqual(self.call(self.edit+"flows")["flows"][0]["recipe"]["id"],fid)
        self.call(self.run+"backend/simulate",body,403)

    def test_graph_data_edges(self):
        self.setup_project()
        api=self.edit+"flows"
        table=self.call(self.edit+"models",dict(name="结果表",confirmed=True,fields=[
            dict(key="amount",label="数量",type="number",required=True)]))["id"]
        read=dict(type="summary",source=table,key="已有")
        gate=dict(type="condition",expr="[已有] < 1",skip=0)
        write=dict(type="record",source=table,revision=1,inputs={"amount":"本次数量"})
        spec=dict(name="条件写入",confirmed=True,nodes=[read,gate,write],defaults={"本次数量":0})
        fid=self.call(api,spec)["id"]
        self.call(self.run+"flows",spec,403)
        self.call(api,dict(spec,nodes=[dict(read,column="unknown")]),400)
        self.call(api,dict(spec,nodes=[dict(write,inputs={"other":"本次数量"})]),400)
        self.call(api,dict(spec,schedule=dict(kind="interval",seconds=60)),400)
        self.call(api,dict(spec,id=fid,revision=1,expectedSchedule=dict(kind="daily",at="08:00")),400)
        self.call(api,dict(spec,id=fid,revision=0,expectedSchedule=dict(kind="manual")),400)
        self.call(api,dict(spec,id=fid,revision=1,nodes=[dict(write,revision=0)],expectedSchedule=dict(kind="manual")),400)
        package=self.call(self.edit+"backend/export",dict(id=fid,revision=1,confirmed=True))
        self.assertNotIn(table,str(package))
        self.assertEqual(package["nodes"][-1]["inputs"],write["inputs"])
        check=self.call(self.edit+"backend/inspect")
        self.assertEqual(check["flowVersions"][fid],1)
        self.assertEqual([(l["step"],l["write"]) for l in check["links"] if l.get("flow")==fid],[(1,False),(3,True)])
        path=self.run+"flows/"+fid+"/run"
        payload=dict(confirmed=True,revision=1,input={"本次数量":8,"amount":999})
        self.call(path,dict(payload,confirmed=False),400)
        self.assertEqual(self.call(path,payload)["state"],"done")
        self.assertEqual(self.call(path,payload)["steps"][-1]["jump"],"结束")
        rows=self.call(self.run+"ledger/"+table,{})
        self.assertEqual((rows["total"],rows["rows"][0]["amount"]),(1,8))
        missing=self.flow([write])
        self.assertEqual(self.call(self.run+"flows/"+missing+"/run",dict(confirmed=True,revision=1))["state"],"failed")
        self.assertEqual(self.call(self.run+"ledger/"+table,{})["total"],1)

    def test_backend_events(self):
        self.exercise_events("sqlite")

    @unittest.skipUnless(os.getenv("CANVASDESK_TEST_PG"),"disposable PostgreSQL only")
    def test_backend_events_pg(self):
        self.exercise_events("postgresql")

    def exercise_events(self,engine):
        import time
        from server import flows
        self.setup_project(engine)
        store=self.center.stores[self.pid]
        source=self.flow([dict(type="log")])
        event=dict(kind="event",after=source)
        action=self.call(self.edit+"backend/save",dict(name="值",confirmed=True,
            code='def handle(payload, ctx):\n    return {"ok": 1}'))["action"]
        good=self.flow([dict(type="code",action=action)],schedule=event)
        bad=self.flow([dict(type="formula",key="rate",expr="1/0")],schedule=event)
        tail=self.flow([dict(type="log")],schedule=dict(kind="event",after=good))
        skipped=self.flow([dict(type="log")],schedule=dict(kind="event",after=bad))
        for parent in (source,tail,"a"*20):
            self.call(self.edit+"flows",dict(id=source,revision=1,name="错误触发",nodes=[dict(type="log")],
                                           confirmed=True,schedule=dict(kind="event",after=parent)),400)
        self.call(self.edit+"flows",dict(name="拒绝外发",nodes=[dict(type="ai")],confirmed=True,schedule=event),400)
        self.assertEqual(flows.tick(store),0)
        self.assertEqual(self.call(self.base+"edit/health")["issues"],[])
        self.center.stop_timers.set()
        self.center.timers.join()
        for i in range(3):
            for _ in range(2):
                self.call(self.run+"flows/"+source+"/run",dict(confirmed=True,revision=1,input={"doNotPass":42}))
            self.assertEqual(flows.tick(store,time.time()+1),2)
            self.assertEqual(flows.tick(store,time.time()+1),1)
            self.assertEqual(flows.tick(store,time.time()+1),0)
        result=self.call(self.run+"flows")
        self.assertEqual([r["fields"] for r in result["runs"] if r["flowId"]==tail],[{}]*3)
        self.assertFalse(any(r["flowId"]==skipped for r in result["runs"]))
        self.assertEqual([r["fields"] for r in result["runs"] if r["flowId"]==good],[{"ok":1}]*3)
        self.assertTrue(next(f for f in result["flows"] if f["id"]==bad)["schedule"]["paused"])
        self.assertIn("paused",[i["reason"] for i in self.call(self.base+"edit/health")["issues"]])
        diag=self.call(self.run+"flows/diagnostics")
        self.assertTrue(next(f for f in diag["flows"] if f["id"]==bad)["issues"])
        self.assertNotIn("doNotPass",str(diag))
        failed=next(f for f in result["flows"] if f["id"]==bad)
        self.call(self.edit+"flows",dict(failed,confirmed=True,expectedSchedule=failed["schedule"]))
        actual=next(f for f in self.call(self.run+"flows")["flows"] if f["id"]==bad)
        self.assertEqual(actual["schedule"],failed["schedule"])

    def test_project_block_release(self):
        self.setup_project()
        code='def handle(payload, ctx):\n    return {"result":payload["x"]*2}'
        block=self.call(self.edit+"backend/save",dict(code=code,name="计算",confirmed=True))
        self.call(self.edit+"backend/save",dict(code=code,name="UNUSED-BACKEND-CODE",confirmed=True))
        source=self.flow([dict(type="log")])
        node=dict(type="code",action=block["action"])
        job=self.flow([node],defaults={"x":7},schedule=dict(kind="event",after=source))
        for version,mode in enumerate(("clean","copy","link"),1):
            self.call(self.base+"publish",dict(mode=mode,confirm=True),201)
            base=self.base+"v"+str(version)
            with tempfile.TemporaryDirectory() as root:
                buf=self.call(base+"/package",dict(confirm=True))
                with zipfile.ZipFile(io.BytesIO(buf)) as z:
                    self.assertNotIn("server/backend_studio.py",z.namelist())
                    self.assertFalse(any(r["name"]=="UNUSED-BACKEND-CODE" for r in json.loads(z.read("release.json"))["config"]["cd_assets"]))
                    z.extractall(root)
                if mode=="link":
                    continue
                subprocess.run([sys.executable,"-E","-s","-B","-c","""
from server.runtime import Runtime
from server import flows
import sys,json,time
app=Runtime(0)
try:
    app.stop_timers.set()
    app.timers.join()
    def call(path="",data=None):
        status,_,msg=app.route(None,"POST" if data else "GET","/api/v1/flows"+path,json.dumps(data).encode())
        assert status==200, msg[:160]
        return json.loads(msg)
    assert all(f["schedule"]["kind"]=="manual" for f in call()["flows"])
    source,job=sys.argv[1:]
    call("/"+job+"/schedule",dict(confirmed=True,revision=1,schedule=dict(kind="event",after=source)))
    call("/"+source+"/run",dict(confirmed=True,revision=1))
    assert flows.tick(app.store,time.time()+1)==1
    assert next(r for r in call()["runs"] if r["trigger"]=="event")["fields"]["result"]==14
    assert call("/diagnostics")["owner"]=="runtime"
finally:
    app.close()
""",source,job],cwd=root,check=True,timeout=30,
                    env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_","PYTHON"))})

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
        rank=[dict(groupBy="book",metricField="value",agg="sum")]
        found=self.call(ledger,{"facets":["book"],"rankings":rank},cookie=worker)
        self.assertEqual(found["rankings"][0]["entries"],[["PA",12]])
        self.assertEqual(self.call(ledger,{"rankings":rank},cookie=peer)["rankings"][0]["entries"],[])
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
        directory=self.base+"edit/directory"
        self.call(directory,status=401)
        self.call(directory,status=403,cookie=writer)
        self.call(directory,cookie=auth)
        self.call(self.base+"edit/health",status=401)
        self.call(self.base+"edit/health",status=403,cookie=writer)
        self.assertTrue(self.call(self.base+"edit/health",cookie=auth)["team"])
        self.call(self.run+"flows/"+"a"*20+"/schedule",dict(confirmed=True),403,cookie=writer)
        for verb in ("open","save","suggest","apply","restore","preview","extract"):
            self.call(self.run+"source-docs/"+verb,dict(id="conn_csv_paste_demo"),403,cookie=writer)
        self.call(self.run+"interfaces",status=403,cookie=writer)
        self.call(self.run+"interfaces",dict(confirmed=True),403,cookie=writer)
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
        self.assertTrue({"generate","summarize","field_stats","compare_values","check_required",
                         "render_text","list_adapters","run_adapter"}.issubset(runs))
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
