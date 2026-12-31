"""Admin-only authoring. Saved steps still run through flows and tasks."""
from __future__ import annotations

import hashlib
import json
import re
import secrets

from . import connectors, flows, ledger, tasks
from .db import utc_now_iso
from .plugins import validate_plugin_python_code


def save_code(store, data, actor):
    name = str(data.get("name") or "").strip()
    code = str(data.get("code") or "").strip()
    if not 1 <= len(name) <= 50 or not code or len(code) > 24000:
        raise ValueError("请填写积木名称及不超过 24000 字的代码。")
    errors = validate_plugin_python_code(code)
    if errors:
        raise ValueError(errors[0])
    with ledger.transaction(store, True) as db:
        family = "bc:" + secrets.token_hex(10)
        rev = 1
        if data.get("id"):
            old = next((r for r in tasks.project_codes(db) if r["id"] == data["id"]), None)
            if not old:
                raise ValueError("找不到旧版积木。")
            family = old["id"].rsplit(":", 1)[0]
            rev = old["revision"] + 1
        aid = family + ":" + str(rev)
        now = utc_now_iso()
        ok = store._execute(db, """INSERT INTO cd_assets
            (id,category,name,version,payload_json,updated_at)
            VALUES (?,'backend_code',?,?,?,?) ON CONFLICT(id) DO NOTHING""",
            (aid,name,str(rev),json.dumps(dict(code=code)),now))
        if not ok:
            raise ValueError("已有新版本，请刷新后再编辑。")
        store._insert_audit(db,now,actor,"backend.save",aid,[aid],f"v{rev}")
    return dict(id=aid,action=tasks.key("backend",aid,code))


def graph_layout(store, actor, request=None):
    """Only private geometry. All relationships are read from the page/flow definitions."""
    key = "layout:" + hashlib.sha256(actor.encode()).hexdigest()[:48]
    with ledger.transaction(store, request is not None) as db:
        row = store._fetchone(db, "SELECT version,payload_json FROM cd_assets WHERE id=? AND category='graph_layout'", (key,))
        version = int(row["version"]) if row else 0
        if request is None:
            return dict(version=version, layout=json.loads(row["payload_json"]) if row else None)
        if version != request.get("version"):
            raise ValueError("另一窗口保存过布局，请重新打开编辑关系。")
        layout = request.get("layout")
        def point(pair):
            return isinstance(pair,list) and len(pair)==2 and all(type(n) in (int,float) and abs(n)<=1000000 for n in pair)
        def node_id(k):
            return isinstance(k,str) and re.fullmatch(r"(table|flow|page|action):[^\s]{1,240}", k)
        if (not isinstance(layout,dict) or set(layout)!={"positions","pan","zoom","focus","expanded"}
                or not point(layout["pan"]) or type(layout["zoom"]) not in (int,float) or not .1<=layout["zoom"]<=2
                or not isinstance(layout["positions"],dict) or not 1<=len(layout["positions"])<=2000
                or not all(node_id(k) and point(v) for k,v in layout["positions"].items())
                or not node_id(layout["focus"]) or layout["focus"] not in layout["positions"]
                or not isinstance(layout["expanded"],list) or len(layout["expanded"])>2000
                or not all(node_id(k) and k in layout["positions"] for k in layout["expanded"])):
            raise ValueError("请检查布局中的节点和坐标。")
        args = (str(version+1),json.dumps(layout),utc_now_iso(),key)
        if row:
            ok = store._execute(db, "UPDATE cd_assets SET version=?,payload_json=?,updated_at=? WHERE id=? AND version=?", (*args,str(version)))
        else:
            ok = store._execute(db, """INSERT INTO cd_assets (version,payload_json,updated_at,id,category,name)
                VALUES (?,?,?,?,'graph_layout','关系图布局') ON CONFLICT(id) DO NOTHING""", args)
        if not ok:
            raise ValueError("布局已更新，请重新载入。")
    return dict(version=version+1)


def inspect_project(store, who):
    saved = store.list_pages(snapshots=False)
    pages = saved["pages"]
    with ledger.transaction(store) as db:
        codes = list(tasks.project_codes(db))
        available = tasks.blocks(pages,db)
    data = flows.listing(store,who,available,"center")
    models = {m["id"]:m for m in ledger.models(store)}
    labels = {k:m["name"] for k,m in models.items()}
    labels.update({f["id"]:f["name"] for f in data["flows"]})
    revisions={f["id"]:f["revision"] for f in data["flows"]}
    labels.update({k:v[0] for k,v in available.items()})
    labels.update(data["services"])
    catalog = store.list_connector_adapters()
    adapters = {connectors.PREFIX + c["id"]: c["name"] for c in catalog}
    mapped = [connectors.PREFIX + c["id"] for c in catalog if c["adapterKind"]=="mapped"]
    labels.update(adapters)
    sources = {s["id"]:s["name"] for s in store.list_datasources() if not s["id"].startswith("sys_")}
    labels.update(sources)
    links, problems = [], []

    def link(key, kind, name, **target):
        if key:
            links.append(dict(key=key,label=labels.get(key,key),kind=kind,name=name,**target))

    def issue(reason, **target):
        problems.append(dict(reason=reason,**target))

    for page_id, page in pages.items():
        wires = {(edge.get("fromBlockId"),edge.get("controlId")):edge["steps"]
                 for edge in page.get("links") or [] if not edge.get("peerId") and edge.get("steps")}
        for block in page.get("blocks", []):
            cfg = block.get("config") or {}
            target = dict(page=page_id,block=block.get("id"),name=page.get("name",page_id))
            for slot, src in connectors.source_refs(cfg):
                detail = dict(target, title=block.get("title") or block.get("type"), slot=slot)
                link(src, "积木引用" if slot else "表格", **detail)
                if src.startswith("md_") and src not in models:
                    issue("model", **detail)
                elif src.startswith(connectors.PREFIX) and src not in labels:
                    issue("source", **detail)
            for control in flows.page_actions(block):
                if block.get("type")=="data-view":
                    target["board"]=True
                steps = None if target.get("board") else wires.get((block.get("id"),control.get("id")))
                if steps:
                    for index, step in enumerate(steps,1):
                        name = str(step.get("action",""))
                        detail = dict(target, control=control.get("label",""),controlId=control.get("id"), step=index, wire=True)
                        if name == "insertModel":
                            key = step.get("model")
                            link(key, "写入", write=True, **detail)
                            if key not in models:
                                issue("model", **detail)
                            elif step.get("revision") != models[key]["revision"]:
                                issue("revision", **detail)
                        elif name.startswith("flow:"):
                            link(name[5:], "按钮", **detail)
                            if name[5:] not in labels:
                                issue("flow", **detail)
                    continue
                action = str(control.get("action",""))
                if action.startswith("flow:"):
                    key=action[5:]
                    kind=("任务跟踪" if control.get("tracking") else "看板移动") if target.get("board") else "按钮"
                    link(key,kind,control=control.get("label",""),controlId=control.get("id"),**target)
                    if key not in revisions:
                        issue("flow",**target)
                    elif flows.board_stale(control,revisions[key]):
                        issue("revision",**target)
                if action.startswith("page:"):
                    dest = action[5:]
                    rule=control.get("jumpWhen")
                    condition=rule.get("field","") if isinstance(rule,dict) else ""
                    link(dest, "跨页", control=control.get("label",""),controlId=control.get("id"), column=control.get("targetField",""),
                         sourceField=control.get("sourceField",""),conditionField=condition, **target)
                    if dest not in pages:
                        issue("page", **target)
                    elif control.get("sourceField"):
                        for owner, grid, field in ((page, control.get("targetTableId"), control["sourceField"]),
                                                   (pages[dest], control.get("jumpTable"), control.get("targetField"))):
                            table = next((b for b in owner.get("blocks",[]) if b.get("type")=="fin-grid" and b.get("id")==grid), None)
                            config = (table or {}).get("config") or {}
                            model = models.get(config.get("dataSourceId"))
                            if owner is page and rule is not None:
                                if not condition or condition in (config.get("hidden") or []):
                                    issue("column", **target)
                                    break
                                if model:
                                    from .workbench_plan import condition as check_condition
                                    try:
                                        check_condition(rule,{f["key"]:f["type"] for f in model["fields"]})
                                    except ValueError:
                                        issue("column", **target)
                                        break
                            if not table or table.get("visible") is False or not field or field in (config.get("hidden") or []) or (
                                    model and field not in {f["key"] for f in model["fields"]}):
                                issue("column", **target)
                                break

    for spec in data["flows"]:
        unknown_outputs = False
        if spec["schedule"]["kind"]=="event":
            link(spec["schedule"]["after"],"完成事件",spec["name"],flow=spec["id"])
        known = set(spec["defaults"])
        doc = spec.get("document")
        if doc:
            known.update(f["key"] for f in doc["fields"])
        for index,node in enumerate(spec["nodes"],1):
            target = dict(flow=spec["id"],name=spec["name"],step=index)
            kind = node["type"]
            src, action = node.get("source"),node.get("action")
            model = models.get(src)
            if src:
                link(src,"流程",column=node.get("column",""),write=kind in ("record","collect"),**target)
                if kind in ("collect","summary") and "binding" in node:
                    if not any(connectors.PREFIX+c["id"]==src and connectors.fingerprint(c)==node["binding"] for c in catalog):
                        issue("source",**target)
                elif not model and src!="ds_projects":
                    issue("model",**target)
                elif model and kind=="record" and model["revision"]!=node.get("revision"):
                    issue("revision",**target)
                elif model and node.get("column") and node["column"] not in {f["key"] for f in model["fields"]}:
                    issue("column",**target)
            if action:
                link(action,"流程",**target)
                if kind=="code" and action not in available:
                    issue("code",**target)
                if kind=="service" and (action not in data["services"] or node.get("contract") and
                        node["contract"]!=data["contracts"].get(action,{}).get("contract")):
                    issue("service",**target)
            refs=set(re.findall(r"\[([\w.-]+)\]",node.get("expr","")))
            if kind=="group":
                for b in node["branches"]:
                    refs.update(set(re.findall(r"\[([\w.-]+)\]",b["expr"]+b["when"]))-{"轮次","上轮"})
            if kind in ("code","record"):
                refs.update(node.get("inputs",{}).values())
            if not unknown_outputs and refs-known:
                issue("input",fields=sorted(refs-known),**target)
            if kind=="group":
                known.update(b["key"] for b in node["branches"])
            if node.get("key"):
                known.add(node["key"])
            if kind in ("code","service","ai","extract") and not node.get("outputs"):
                unknown_outputs=True
            known.update(node.get("outputs",{}).values())

    for run in data["runs"]:
        if run["state"] in ("failed","interrupted"):
            step=next((s for s in reversed(run["steps"]) if "error" in s),{})
            issue("zero" if step.get("fault")=="zero_division" else run["state"],
                  flow=run["flowId"],name=run["name"],step=step.get("index"),
                  run=run["id"],revision=run["revision"])
    for item in codes:
        item["pure"]=tasks.pure(item["code"])
    actions={item["action"] for item in codes}
    page_codes=[dict(action=k,name=v[0]) for k,v in available.items() if k not in actions]
    return dict(codes=codes,pageCodes=page_codes,links=links,problems=problems,
                pages={key: page.get("name") or key for key, page in pages.items()},
                versions=saved["versions"], flowIds=[f["id"] for f in data["flows"]],
                flowVersions={f["id"]:f["revision"] for f in data["flows"]},
                sources=sources, adapters=adapters, mapped=mapped, models={key: m["name"] for key,m in models.items()})


def diagnose(store, who, req):
    from .model_client import reply
    provider=req.get("provider")
    if provider not in ("api","cli"):
        raise ValueError("请选择诊断通道。")
    issues=inspect_project(store,who)["problems"]
    # Build an allowlisted projection on the server. No source, user strings or runtime inputs.
    facts=[dict(reason=p["reason"],scope="历史" if p.get("run") else "当前",
                step=p.get("step"),affected=sum(x.get("flow")==p.get("flow") for x in issues if x.get("flow")))
           for p in issues[:20]]
    if not facts:
        return dict(advice="没有需要解释的异常。")
    text=reply(store,provider,[
        dict(role="system",content="仅解释按序编号的问题，按已知事实、可能原因、建议核查步骤用简短中文回答。zero 为除数为零，input 为输入未声明，revision 为表结构变化。历史失败不代表当前异常。不确定须明说，不给命令、脚本或自动重试建议。"),
        dict(role="user",content=json.dumps(facts,ensure_ascii=False))])
    return dict(advice=text[:4000])



def create_admin_pages(store, pages, actor, bundle=None):
    kinds = {"members","jobs","groups","portfolios","scopes","grants","params","tasks","runs","audit","sources","interfaces"}
    if not isinstance(pages,list) or not 1 <= len(pages) <= len(kinds):
        raise ValueError("请先选择管理页。")
    with ledger.transaction(store, True) as db:
        # All pages and their v1 snapshots land together. Never reuse an existing page ID.
        saved = store._fetchall(db,"SELECT id,schema_json FROM cd_pages")
        ids = {r["id"] for r in saved}
        used = {json.loads(r["schema_json"]).get("systemPage") for r in saved}
        now = utc_now_iso()
        for page in pages:
            kind = page.get("systemPage") if isinstance(page,dict) else None
            if not isinstance(kind,str) or kind not in kinds or page.get("id") != "admin_"+kind:
                raise ValueError("管理页标识无效。")
            pid, blocks = page["id"], page.get("blocks")
            if kind in used or pid in ids:
                raise ValueError("已存在此管理页或同名标识，请刷新后重新选择。")
            if (not isinstance(blocks,list) or len(blocks)!=2 or not all(isinstance(b,dict) for b in blocks)
                    or [b.get("type") for b in blocks]!=["toolbar","fin-grid"]
                    or blocks[1].get("config",{}).get("dataSourceId")!="sys_"+kind):
                raise ValueError("管理页应使用系统工具栏和对应的系统表格。")
            used.add(kind)
            raw = json.dumps(page,ensure_ascii=False)
            store._execute(db,"INSERT INTO cd_pages (id,name,schema_json,version,updated_at) VALUES (?,?,?,1,?)",
                           (pid,str(page.get("name") or kind)[:80],raw,now))
            store._execute(db,"INSERT INTO cd_page_snapshots (page_id,ver,note,schema_json,created_at) VALUES (?, 'v1.1', '管理页模板', ?, ?)",
                           (pid,raw,now))
        store._insert_audit(db,now,actor,"admin:templates","/api/v1/backend/admin-pages",
                            [p["id"] for p in pages],"创建管理页模板")
        if bundle:
            from .intelligence import step_bundle
            step_bundle(store,db,actor,bundle,"admin")
    return dict(created=len(pages))


def route(store,who,path,method,req):
    if path in ("schema/review","schema/rollback") and method=="POST":
        from . import migrations
        return migrations.review(store,req,who["login"],path=="schema/rollback")
    if path=="contracts" and method=="GET":
        from . import contracts
        return dict(items=contracts.inventory(store))
    if path in ("contracts/preview","contracts/save") and method=="POST":
        from . import contracts
        if path=="contracts/save" and req.get("confirmed") is not True:
            raise ValueError("请先确认保存。")
        return contracts.design(store,req,who["login"],path=="contracts/save")
    if path=="graph-layout" and method=="GET":
        return graph_layout(store,who["login"])
    if path=="inspect" and method=="GET":
        return inspect_project(store,who)
    if method!="POST" or not isinstance(req,dict) or req.get("confirmed") is not True:
        raise ValueError("请确认操作。")
    if path=="graph-layout":
        return graph_layout(store,who["login"],req)
    if path=="admin-pages":
        return create_admin_pages(store, req.get("pages"), who["login"], req.get("bundle"))
    if path=="simulate":
        return simulate(store,who["login"],req)
    if path=="export":
        return export_recipe(store,req)
    if path=="copy":
        pages=tasks.blocks(store.list_pages(snapshots=False)["pages"])
        if req.get("action") not in pages:
            raise ValueError("页面积木已变化，请刷新。")
        name,code=pages[req["action"]]
        return dict(name=name[:50],code=code)
    if path=="save":
        return save_code(store,req,who["login"])
    if path=="diagnose":
        return diagnose(store,who,req)
    raise ValueError("未知的后台操作。")


def simulate(store, actor, req):
    """Evaluate a draft without entering the run, approval, service or write paths."""
    from . import document_flow
    draft=req.get("draft")
    if not isinstance(draft,dict):
        raise ValueError("请选择流程草稿。")
    available=tasks.available(store,store.list_pages(snapshots=False)["pages"])
    spec=flows.design(store,draft,available,preview=True)
    fields=flows.scalar_map({**spec["defaults"],**flows.scalar_map(req.get("input",{}))})
    only=int(req.get("step") or 0)
    nodes=spec["nodes"]
    if not 0<=only<=len(nodes):
        raise ValueError("无效的测试步骤。")
    trace=[]
    skip=0
    for index,node in enumerate(nodes,1):
        if only and index!=only:
            continue
        kind=node["type"]
        item=dict(step=index,type=kind)
        trace.append(item)
        if skip:
            skip-=1
            item["status"]="跳过"
            continue
        try:
            if index==1 and kind=="extract" and spec.get("document",{}).get("provider")=="local":
                fields,_=document_flow.extract(store,spec["document"],str(req.get("text","")))
                value="本地提取"
            elif kind in ("formula","summary","condition","log","group") or kind=="code" and node["pure"]:
                value=flows.step(store,node,fields,"",actor,available)
                if kind=="condition" and not value:
                    skip=node["skip"] or len(nodes)
            else:
                item.update(status="未执行",result="到达人工复核或受保护操作，已停止模拟。")
                return dict(status="stopped",steps=trace,fields=fields)
            flows.scalar_map(fields)
            item.update(status="通过",result=value)
        except (ValueError,ZeroDivisionError,OverflowError,KeyError) as exc:
            reason="除数为零" if isinstance(exc,ZeroDivisionError) else str(exc)[:150]
            item.update(status="失败",result=reason)
            return dict(status="failed",steps=trace,fields=fields)
    return dict(status="done",steps=trace,fields=fields)


def export_recipe(store,req):
    with ledger.transaction(store) as db:
        row=store._fetchone(db,"SELECT * FROM cd_flows WHERE id=?",(req["id"],))
    if not row or row["revision"]!=req.get("revision"):
        raise ValueError("请刷新后再保存组合。")
    spec=flows.definition(row)
    doc=spec.get("document")
    # Only configuration leaves the project. Bindings and executable dependencies are local.
    nodes=doc.get("processors",[]) if doc else spec["nodes"]
    result=dict(format="cdflow/1",id=spec["id"],version=spec["revision"],name=spec["name"],
                inputs=list(spec["defaults"]),nodes=[])
    for n in nodes:
        item={k:v for k,v in n.items() if k in ("type","key","expr","skip","column","missing","inputs","outputs")}
        if n["type"]=="group":
            item=flows.group_spec(n)
        if n["type"]=="collect":
            item["rules"]={k:v for k,v in n["rules"].items() if k not in ("sinceParam","paging")}
        if n["type"]=="service":
            item.update(action=n["action"],contract=n.get("contract",""))
        result["nodes"].append(item)
    if doc:
        result["document"]=dict(name=doc["name"],fields=doc["fields"],check=bool(doc["check"]))
    return result
