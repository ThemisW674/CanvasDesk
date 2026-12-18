"""Versioned, bounded project workflows. No arbitrary Python, SQL or user-supplied URLs."""
from __future__ import annotations

import ast
import json
import math
import logging
import threading
import operator
import re
import secrets
import time

from . import action_contracts, document_flow, ledger, tasks
from .app import CanvasDeskAPI, _json_response
from .capabilities import extract_structured_entity
from .tasks import timestamp


def initialize(store):
    with ledger.transaction(store, True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS cd_flows (
            id TEXT PRIMARY KEY, name TEXT, definition TEXT, revision INTEGER, seconds INTEGER, next_at DOUBLE PRECISION)""")
        db.execute("""CREATE TABLE IF NOT EXISTS cd_runs (
            id TEXT PRIMARY KEY, flow_id TEXT, actor TEXT, created TEXT, state TEXT, payload TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS cd_run_time ON cd_runs(created)")
        tasks.initialize(store,db)


def scalar_map(fields):
    if not isinstance(fields, dict) or len(fields) > 80:
        raise ValueError("输入应为至多 80 个字段的对象。")
    for key, value in fields.items():
        if not re.fullmatch(r"[\w.-]{1,60}", key) or key in ("__proto__", "constructor", "prototype"):
            raise ValueError("字段名请使用汉字、英文、数字、下划线、点或短横线。")
        if isinstance(value, (float, int)) and math.isfinite(value):
            continue
        if value is not None and (not isinstance(value, str) or len(value) > 2000 or "\0" in value):
            raise ValueError("只接收有限数值、短文本、布尔值或空值。")
    return fields


OPS = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul, ast.Div:operator.truediv,
       ast.Gt:operator.gt, ast.GtE:operator.ge, ast.Lt:operator.lt, ast.LtE:operator.le,
       ast.Eq:operator.eq, ast.NotEq:operator.ne}


def calculate(expr, fields=None):
    names = []
    def symbol(m):
        names.append(m[1])
        return f"f{len(names)}"
    if len(expr) > 240 or re.search(r"[^\d.+*/()<>=! \t-]", re.sub(r"\[[\w.-]+\]", "", expr)):
        raise ValueError("公式只支持 [字段]、数字、括号、四则运算和比较。")
    tree = ast.parse(re.sub(r"\[([\w.-]+)\]", symbol, expr.strip()), mode="eval")
    def number(n):
        if isinstance(n, ast.Name):
            slot=int(n.id[1:])
            if not 1 <= slot <= len(names):
                raise ValueError("请检查字段之间的运算符。")
            key = names[slot-1]
            if fields is None:
                return 1.0
            try:
                value=float(fields[key])
                if not math.isfinite(value):
                    raise ValueError()
                return value
            except (ValueError, TypeError, KeyError):
                raise ValueError(f"请填写数值字段 [{key}]。") from None
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return (-1 if isinstance(n.op, ast.USub) else 1) * number(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            a, b = number(n.left), number(n.right)
            return 1.0 if fields is None else OPS[type(n.op)](a, b)
        if isinstance(n, ast.Compare) and len(n.ops)==1 and type(n.ops[0]) in OPS:
            return OPS[type(n.ops[0])](number(n.left),number(n.comparators[0]))
        raise ValueError("不支持此表达式。")
    value=number(tree.body)
    if not math.isfinite(value):
        raise ValueError("结果超出范围。")
    return value


def services(store, records=None):
    return {p["id"]+"/"+a["id"]:p["name"]+" / "+(a.get("name") or a.get("label") or a["id"])
            for p in (records if records is not None else store.list_plugins()) if p["enabled"]
            for a in (p["pack"].get("backend") or {}).get("actions", [])
            if re.fullmatch(r"[\w.:-]+",p["id"]) and re.fullmatch(r"[\w.:-]+",a["id"])}


def local_actions(store,records=None):
    return {key:spec for key,spec in action_contracts.catalog(store,records).items()
            if spec["flow"] and spec["effect"] in ("本地计算","本地生成")}


def code_bindings(node):
    bindings={}
    for side in ("inputs","outputs"):
        pairs=node.get(side,{})
        if not isinstance(pairs,dict) or not all(isinstance(v,str) for v in pairs.values()):
            raise ValueError("代码映射只接受字段名。")
        if pairs:
            scalar_map(dict.fromkeys(pairs))
            scalar_map(dict.fromkeys(pairs.values()))
            if side=="outputs" and len(set(pairs.values()))!=len(pairs):
                raise ValueError("代码输出字段不能重名。")
            bindings[side]=pairs
    return bindings


def check_processors(store, nodes, keys):
    """Processing before review has no control-flow, external calls or writes."""
    names=set(keys)
    actions=local_actions(store) if any(n["type"]=="service" for n in nodes) else {}
    for i,node in enumerate(nodes,1):
        kind=node["type"]
        if kind=="formula":
            inputs=re.findall(r"\[([\w.-]+)\]",node["expr"])
            outputs=[node["key"]]
        elif kind=="code" and node["pure"] and node.get("outputs"):
            inputs=node.get("inputs",{}).values()
            outputs=node["outputs"].values()
        elif kind=="service" and node["action"] in actions and node.get("contract"):
            spec=actions[node["action"]]
            inputs=[name for k,f in spec["inputs"].items() if f.get("required") or k in node["inputs"]
                    for name in action_contracts.field_names(spec,node["inputs"],k)]
            outputs=[node["outputs"].get(k,k.split(".")[-1]) for k in spec["outputs"]]
        else:
            raise ValueError("仅支持公式、已绑定输出的纯计算积木或有接口的本地计算动作。")
        for key in inputs:
            if key not in names:
                raise ValueError(f"第 {i} 步缺少输入 [{key}]，请检查字段和步骤顺序。")
        if any(k.startswith("check.") for k in outputs):
            raise ValueError("check. 前缀保留给必填检查。")
        names.update(outputs)
    scalar_map(dict.fromkeys(names))
    return names


def prepare_document(store, data, models):
    if set(data)-{"name","document","confirmed","id","revision"}:
        raise ValueError("请在文档提取后添加处理步骤，不能替换固定流程或添加定时。")
    if not isinstance(data["document"],dict):
        raise ValueError("请检查文档台账定义。")
    raw=dict(data["document"])
    processors=raw.pop("processors",[])
    if not isinstance(processors,list) or len(processors)>12:
        raise ValueError("文档提取后可添加最多 12 个处理步骤。")
    for node in processors:
        if (not isinstance(node,dict) or node.get("type") not in ("formula","code","service")
                or set(node)-{"type","action","expr","key","inputs","outputs","contract","label","pure"}
                or (node["type"]=="service" and not node.get("contract"))):
            raise ValueError("文档只能在提取与复核之间加入已核对的处理步骤。")
    doc,columns=document_flow.schema(raw)
    mid=raw.get("source")
    create=not mid
    if create:
        if data.get("id") or any(m["name"]==doc["name"] for m in models.values()):
            raise ValueError("请改用现有台账或更换新台账名称。")
        mid="md_"+secrets.token_hex(6)
        models[mid]=dict(name=doc["name"],revision=1,fields=columns)
    else:
        document_flow.match_target(raw,columns,models.get(mid))
    doc.update(source=mid,revision=models[mid]["revision"])
    nodes=[dict(type="extract" if doc["provider"]=="local" else "ai")]
    nodes.extend(processors)
    if doc["check"]:
        keys=[f["key"] for f in columns if f["required"]]
        if not keys:
            raise ValueError("使用必填检查时请至少指定一列必填字段。")
        nodes.append(dict(type="service",action=document_flow.CHECK,contract=doc["check"],
                          inputs=dict(values=",".join(keys)),outputs=dict(
                              complete="check.complete",missingNames="check.names",missingCount="check.count")))
    nodes.extend([dict(type="approval"),dict(type="record",source=mid)])
    return doc,nodes,create,len(processors)


def design(store, data, available, actor="", preview=False):
    models = {m["id"]:m for m in ledger.models(store)}
    doc,create=None,False
    name = str(data.get("name") or "").strip()
    nodes = data.get("nodes")
    if "document" in data:
        doc,nodes,create,count=prepare_document(store,data,models)
    interval = int(data.get("seconds") or 0)
    if not 1 <= len(name) <= 50 or not isinstance(nodes,list) or not 1 <= len(nodes) <= 32:
        raise ValueError("请命名流程并设置 1 至 32 个节点。")
    if interval and not 60 <= interval <= 31536000:
        raise ValueError("执行周期为 60 秒至一年，填 0 仅手动触发。")
    schedule=tasks.plan(data.get("schedule",dict(kind="interval",seconds=interval) if interval else dict(kind="manual")))
    interval=schedule.get("seconds",0)
    clean, paused = [], False
    for idx, node in enumerate(nodes):
        kind = node["type"]
        item = dict(type=kind)
        if kind in ("formula", "condition"):
            item["expr"]=str(node["expr"])
            calculate(item["expr"])
        if kind in ("formula","summary"):
            item["key"]=str(node["key"])
            scalar_map({item["key"]:0})
        if kind=="condition":
            item["skip"]=int(node.get("skip",0))
            if not 0 <= item["skip"] <= len(nodes)-idx-1:
                raise ValueError("条件跳过的节点数量超出范围。")
        elif kind=="approval":
            paused=True
        elif kind=="code":
            ref=node["action"]
            if paused or ref not in available:
                raise ValueError("请在复核前选择已保存且版本匹配的后端积木。")
            item.update(action=ref,label=available[ref][0],pure=tasks.pure(available[ref][1]))
            item.update(code_bindings(node))
        elif kind in ("ai","extract","service"):
            if paused:
                raise ValueError("文档或服务节点请放在复核之前，原文不会保存到待办。")
            if kind=="service":
                item["action"]=node["action"]
                if item["action"] not in services(store):
                    raise ValueError("请先安装并启用对应的能力积木。")
                item.update(action_contracts.configure(store,node,scalar_map))
            else:
                item["hint"]=str(node.get("hint",""))[:500]
        elif kind in ("summary","record"):
            source=item["source"]=node["source"]
            if source not in models and (kind!="summary" or source!="ds_projects"):
                raise ValueError("请选择已保存的数据模型。")
            if kind=="record":
                if idx!=len(nodes)-1:
                    raise ValueError("为了避免重试重复写入，入库节点只能放在末尾。")
                item["revision"]=models[source]["revision"]
            else:
                item["column"]=str(node.get("column",""))[:60]
                if node.get("missing") is True:
                    if not item["column"]:
                        raise ValueError("统计缺失值时请填写字段键。")
                    item["missing"]=True
        elif kind not in ("formula","log"):
            raise ValueError("未知节点类型。")
        clean.append(item)
    if schedule["kind"]!="manual" and not tasks.automatic(clean,available):
        raise ValueError("定时流程只允许本地统计、公式、分支、纯计算积木和记录结果。")
    definition=dict(nodes=clean,defaultPlan=schedule,defaults=scalar_map(data.get("defaults",{})))
    if doc:
        if count:
            doc["processors"]=clean[1:count+1]
            names=check_processors(store,doc["processors"],(f["key"] for f in doc["fields"]))
            if doc["check"] and len(names)>77:
                raise ValueError("请给必填检查预留 3 个输出字段。")
        definition["document"]=doc
    if preview:
        return dict(name=name,**definition)
    spec=json.dumps(definition,ensure_ascii=False)
    fid = data.get("id") or secrets.token_hex(10)
    values=(name, spec, interval, time.time()+interval, fid)
    with ledger.transaction(store,True) as db:
        if doc:
            mid=doc["source"]
            if create:
                if store._fetchone(db,"SELECT id FROM cd_models WHERE name=?", (doc["name"],)):
                    raise ValueError("台账已存在，请改为绑定已有模型。")
                ledger.insert_model(store,db,mid,doc["name"],models[mid]["fields"],actor)
            else:
                current=store._fetchone(db,"SELECT revision FROM cd_models WHERE id=?", (mid,))
                if not current or current["revision"]!=doc["revision"]:
                    raise ValueError("目标台账已变化，请重新配置。")
        if data.get("id"):
            old=store._fetchone(db,"SELECT definition FROM cd_flows WHERE id=?",(fid,))
            previous=json.loads(old["definition"]).get("document") if old else None
            if previous and (not doc or doc["source"]!=previous["source"]):
                raise ValueError("不能移除文档复核或更换原台账，请新建流程。")
            if not store._execute(db, """UPDATE cd_flows SET name=?, definition=?, seconds=?, next_at=?,
                    revision=revision+1 WHERE id=? AND revision=?""", (*values,data.get("revision"))):
                raise ValueError("流程已变更，请重新打开。")
        else:
            store._execute(db,"INSERT INTO cd_flows (name,definition,seconds,next_at,id,revision) VALUES (?,?,?,?,?,1)",values)
        tasks.save(store,db,fid,schedule)
        if doc:
            store._insert_audit(db,timestamp(),actor,"flow.design",mid,[fid],name)
    return dict(id=fid)


def definition(row):
    return dict(id=row["id"],name=row["name"],revision=row["revision"],seconds=row["seconds"],**json.loads(row["definition"]))


def allowed_flow(spec, who):
    if "flow:"+spec["id"] in who.get("blocked",()):
        return False
    # A shared run can contain another operator's snapshots. Do not replay those across scopes.
    for node in spec["nodes"]:
        mid = node.get("source","")
        if mid in who.get("scopes",{}) or {"read:"+mid,"write:"+mid}.intersection(who.get("blocked",())):
            return False
    return True


def listing(store, who, available, owner):
    rights = who["permissions"]
    if not set(rights) & {"flow","approve","audit"}:
        return {"flows":[],"runs":[]}
    with ledger.transaction(store) as db:
        specs=[definition(r) for r in store._fetchall(db,"SELECT * FROM cd_flows ORDER BY name")]
        timers={r["flow_id"]:r for r in store._fetchall(db,"SELECT * FROM cd_schedules")}
        specs=[s for s in specs if allowed_flow(s,who)]
        for spec in specs:
            timer=timers.get(spec["id"])
            spec["automatic"]=tasks.automatic(spec["nodes"],available)
            spec["schedule"]=json.loads(timer["plan"]) if timer else {"kind":"manual"}
            spec["nextAt"]=timer["next_at"] if timer else 0
            spec["defaults"].update(spec["schedule"].get("params",{}))
        beats={r["run_id"]:timestamp(r["heartbeat"])
               for r in store._fetchall(db,"SELECT * FROM cd_active")}
        query="SELECT * FROM cd_runs"
        params=()
        if "audit" not in rights:
            query+=" WHERE actor=?" + (" OR state='waiting'" if "approve" in rights else "")
            params=(who["login"],)
        runs=[]
        for r in store._fetchall(db,query+" ORDER BY CASE WHEN state='waiting' THEN 0 ELSE 1 END,created DESC,id DESC LIMIT 100",params):
            item=json.loads(r["payload"])
            if not allowed_flow(item["spec"],who):
                continue
            runs.append(dict(id=r["id"],flowId=r["flow_id"],actor=r["actor"],created=r["created"],state=r["state"],
                             finished=item.get("finished"),duration=item.get("duration"),trigger=item.get("trigger","manual"),
                             heartbeat=beats.get(r["id"]),name=item["spec"]["name"],revision=item["spec"]["revision"],steps=item["steps"],
                             document=item["spec"].get("document"),evidence=item.get("evidence",{}),
                             fields=item["fields"],external=item["external"],attempt=item["attempt"]))
    pure=[k for k,(_,code) in available.items() if tasks.pure(code)] if "admin" in rights else []
    choices={k:name+(" · 纯计算" if k in pure else " · 人工确认") for k,(name,_) in available.items()} if "admin" in rights else {}
    records = store.list_plugins() if "admin" in rights else []
    return dict(flows=specs,runs=runs,owner=owner,blocks=choices,services=services(store,records),
                pureBlocks=pure,
                localActions=list(local_actions(store,records)),
                contracts=action_contracts.catalog(store,records))


def authorize(spec,who,data):
    kinds={n["type"] for n in spec["nodes"]}
    if any(n["type"]=="code" and not n["pure"] for n in spec["nodes"]):
        kinds.add("service")
    rights=who["permissions"]
    if kinds & {"record","service"} and "write" not in rights:
        raise ValueError("此流程需要写入权限。")
    if kinds & {"ai","service"}:
        if "service" not in rights or data.get("externalConfirmed") is not True:
            raise ValueError("此流程需要服务权限和单独授权外发。")
        return True
    return False


def step(store,node,fields,text,actor,available):
    kind=node["type"]
    if kind in ("formula","condition"):
        value=calculate(node["expr"],fields)
        if kind=="formula":
            fields[node["key"]]=value
        return value
    if kind=="code":
        _,code=available[node["action"]]
        inputs=node.get("inputs")
        if inputs and not set(inputs.values())<=fields.keys():
            raise ValueError("缺少代码积木所需输入，请检查字段映射。")
        payload={k:fields[v] for k,v in inputs.items()} if inputs else fields
        result=tasks.invoke(code,payload,actor,store)
        if not isinstance(result,dict) or result.get("ok") is False:
            raise ValueError("代码积木须返回成功的字段对象。")
        if node.get("outputs"):
            if not node["outputs"].keys()<=result.keys():
                raise ValueError("代码积木未返回约定字段。")
            result={v:result[k] for k,v in node["outputs"].items()}
        fields.update(scalar_map(result))
        return "已返回 "+str(len(result))+" 个字段"
    if kind=="summary":
        column=node["column"]
        res=ledger.query(store,node["source"],{"size":1,"missingField":column if node.get("missing") else ""})
        if node.get("missing"):
            fields[node["key"]]=res["totals"][column]["missing"]
            return fields[node["key"]]
        value=res["totals"].get(column,{}).get("sum") if column else res["total"]
        if column and "sum" not in res["totals"].get(column,{}):
            raise ValueError("请核对统计列的数字字段键。")
        fields[node["key"]]=value or 0
        return fields[node["key"]]
    if kind in ("extract","ai"):
        result=extract_structured_entity(raw_text=text,ai_cfg=store.get_ai_config_secret() if kind=="ai" else {},
                                         prompt_hint=node["hint"],prefer_ai=kind=="ai")
        if not result.get("ok") or (kind=="ai" and result.get("mode")!="ai"):
            raise ValueError("识别失败，请检查原文或 AI 配置后重试。")
        fields.update(scalar_map(result["fields"]))
        return result["mode"]
    if kind=="record":
        model=next((m for m in ledger.models(store) if m["id"]==node["source"]),None)
        if not model:
            raise ValueError("目标表不存在。")
        row={c["key"]:fields.get(c["key"]) for c in model["fields"]}
        ledger.write_rows(store,node["source"],dict(op="insert",rows=[row],revision=node["revision"]),actor)
        return "已写入 1 行"
    if kind=="service":
        plugin,action=node["action"].split("/")
        path="/api/v1/plugins/"+plugin+"/actions/"+action
        spec=action_contracts.resolve(store,node) if "contract" in node else None
        payload=action_contracts.payload(spec,node,fields) if spec else fields
        req=dict(payload=payload,operator=actor,confirmed=True,externalConfirmed=True)
        if spec:
            req["expectedContract"]=spec["contract"]
        code,_,response=CanvasDeskAPI(store).handle("POST",path,json.dumps(req).encode())
        result=json.loads(response)
        if code!=200 or not result.get("ok"):
            if spec:
                raise action_contracts.BindingError(spec["name"]+"未完成，请核对输入和执行记录。"+spec["hint"])
            raise ValueError("服务未成功，请先核对对端执行情况。")
        answer=result.get("fields",result.get("data",result.get("result",result)))
        if isinstance(answer,dict) and (str(answer.get("_bridgeMode","")).startswith("fallback") or answer.get("ok") is False):
            raise ValueError("服务未成功。")
        if spec:
            fields.update(action_contracts.outputs(spec,node,answer))
            return spec["name"]+" · 已返回 "+str(len(spec["outputs"]))+" 个字段"
        if isinstance(answer,dict):
            fields.update(scalar_map({k:v for k,v in answer.items() if not k.startswith("_") and re.fullmatch(r"[\w.-]{1,60}",k)
                          and not re.search(r"secret|passw|key|token|auth|base64|csvText|^text$",k,re.I)
                          and isinstance(v,(str,float,int,bool)) and len(str(v))<=2000}))
        return "已调用 "+node["action"]
    return "已记录"


def execute(store,rid,ctx,available,text="",rejected=False):
    nodes=ctx["spec"]["nodes"]
    state="rejected" if rejected else "done"
    while not rejected and ctx["index"]<len(nodes):
        i=ctx["index"]
        node=nodes[i]
        if node["type"]=="approval":
            state="waiting"
            break
        item=dict(index=i+1,**node,at=timestamp())
        item.pop("hint",None)
        try:
            fields=dict(ctx["fields"])
            doc=ctx["spec"].get("document")
            if doc and i==0:
                fields,ctx["evidence"]=document_flow.extract(store,doc,text)
                value="已提取 "+str(sum(v is not None for v in fields.values()))+" / "+str(len(fields))+" 项"
            else:
                value=step(store,node,fields,text,ctx["actor"],available)
                if doc and 1<=i<=len(doc.get("processors",[])):
                    # Keep intermediate values visible even if a later step replaces them.
                    item["changes"]={k:dict(before=ctx["fields"].get(k),after=v) for k,v in fields.items()
                                     if k not in ctx["fields"] or ctx["fields"][k]!=v}
            scalar_map(fields)
            item["result"]=value
            ctx["fields"]=fields
            ctx["index"]+=1
            if node["type"]=="condition" and not value:
                ctx["index"]=ctx["index"]+node["skip"] if node["skip"] else len(nodes)
                item["jump"]=ctx["index"]+1 if ctx["index"]<len(nodes) else "结束"
        except Exception as exc:
            state="failed"
            item["error"]=str(exc)[:160] if isinstance(exc,action_contracts.BindingError) or (type(exc) is ValueError and node["type"]!="service") else (
                "调用失败，请先核对对端执行情况。" if node["type"]=="service" else "执行失败，请检查数值、字段或服务。")
        ctx["steps"].append(item)
        if ctx["trigger"]=="timer" and time.time()-ctx["started"]>120:
            state="failed"
            item["error"]="定时任务超过两分钟，停止后续步骤。"
        if state=="failed":
            break
        if ctx["index"]<len(nodes):
            # Persist progress before another step. An interrupted run is never replayed.
            with ledger.transaction(store,True) as db:
                if not store._execute(db,"UPDATE cd_runs SET payload=? WHERE id=? AND state='running'",
                                      (json.dumps(ctx,ensure_ascii=False),rid)):
                    raise ValueError("任务状态已改变，请核对执行记录。")
    ctx.update(finished=timestamp(),duration=round(time.time()-ctx["started"],3))
    with ledger.transaction(store,True) as db:
        store._execute(db,"DELETE FROM cd_active WHERE run_id=?",(rid,))
        store._execute(db,"UPDATE cd_runs SET state=?,payload=? WHERE id=? AND state='running'",
                       (state,json.dumps(ctx,ensure_ascii=False),rid))
    return dict(id=rid,state=state,fields=ctx["fields"],steps=ctx["steps"])


def finish_document(store,db,rid,ctx,reviewer,data):
    """One transaction claims the review, validates the edited row, writes it and closes the run."""
    doc=ctx["spec"]["document"]
    fields=doc["fields"]
    accepted=data["accept"]
    state="done" if accepted else "rejected"
    if not store._execute(db,"UPDATE cd_runs SET state=? WHERE id=? AND state='waiting'",(state,rid)):
        raise ValueError("这份材料已处理。")
    step=dict(index=ctx["index"]+1,type="approval",at=timestamp(),reviewer=reviewer,
              result="通过" if accepted else "驳回")
    ctx["steps"].append(step)
    ctx["index"]+=1
    if accepted:
        row=scalar_map(data.get("reviewed"))
        if set(row)!={f["key"] for f in fields}:
            raise ValueError("请逐项核对本次入库字段。")
        reviewed=json.loads(ledger.typed(fields,row))
        step["changes"]={k:dict(before=ctx["fields"][k],after=v) for k,v in reviewed.items() if v!=ctx["fields"][k]}
        ctx["fields"]=reviewed
        node=ctx["spec"]["nodes"][ctx["index"]]
        ledger.write_rows(store,node["source"],dict(op="insert",rows=[reviewed],revision=node["revision"]),
                          ctx["actor"],connection=db)
        ctx["index"]+=1
        ctx["steps"].append(dict(node,index=ctx["index"],at=timestamp(),result="已写入 "+doc["name"]+" 1 行"))
    ctx.update(finished=timestamp(),duration=round(time.time()-ctx["started"],3))
    store._insert_audit(db,timestamp(),reviewer,"flow.review",doc["source"],[rid],step["result"])
    store._execute(db,"UPDATE cd_runs SET payload=? WHERE id=?",(json.dumps(ctx,ensure_ascii=False),rid))
    return dict(id=rid,state=state,fields=ctx["fields"],steps=ctx["steps"])


def configure(store,fid,data,available):
    p=tasks.plan(data["schedule"])
    with ledger.transaction(store,True) as db:
        row=store._fetchone(db,"SELECT * FROM cd_flows WHERE id=?",(fid,))
        if not row or row["revision"]!=data.get("revision"):
            raise ValueError("请刷新后重新核对任务版本。")
        spec=definition(row)
        if p["kind"]!="manual" and not tasks.automatic(spec["nodes"],available):
            raise ValueError("仅限已核对的只读流程。")
        p["paused"]=data.get("paused") is True
        params=scalar_map(data.get("params",{}))
        if not tasks.compatible(params,spec["defaults"]):
            raise ValueError("请核对运行参数的名称和类型。")
        p["params"]=params
        tasks.save(store,db,fid,p)
    return {"ok":True}


def recover(store,db):
    limit=time.time()-tasks.LEASE
    for r in store._fetchall(db,"SELECT run_id FROM cd_active WHERE heartbeat<?",(limit,)):
        if store._execute(db,"DELETE FROM cd_active WHERE run_id=? AND heartbeat<?",(r["run_id"],limit)):
            store._execute(db,"UPDATE cd_runs SET state='interrupted' WHERE id=? AND state='running'",(r["run_id"],))


def pulse(store,rid,stop):
    while not stop.wait(20):
        try:
            with ledger.transaction(store,True) as db:
                if not store._execute(db,"UPDATE cd_active SET heartbeat=? WHERE run_id=?",(time.time(),rid)):
                    return
        except Exception:
            logging.exception("任务心跳未更新")


def run(store,fid,who,data,action="run",due=None,available=None):
    actor=who["login"]
    available=available or {}
    with ledger.transaction(store,True) as db:
        recover(store,db)
        started=time.time()
        if action=="run":
            row=store._fetchone(db,"SELECT * FROM cd_flows WHERE id=?",(fid,))
            if not row:
                raise ValueError("流程不存在。")
            spec=definition(row)
            if not allowed_flow(spec,who):
                raise ValueError("该流程或关联台账受限。")
            timer=store._fetchone(db,"SELECT * FROM cd_schedules WHERE flow_id=?",(fid,))
            schedule=json.loads(timer["plan"]) if timer else {}
            if due is not None:
                if not timer or not 0<timer["next_at"]<=due:
                    return
                if not tasks.automatic(spec["nodes"],available) or not tasks.compatible(schedule.get("params",{}),spec["defaults"]):
                    tasks.save(store,db,fid,dict(schedule,paused=True))
                    return
                if not store._execute(db,"""UPDATE cd_schedules SET next_at=? WHERE flow_id=?
                        AND plan=? AND next_at=?""",(tasks.following(schedule,due),fid,timer["plan"],timer["next_at"])):
                    return
            elif data.get("revision")!=row["revision"]:
                raise ValueError("流程已更新，请重新核对步骤。")
            if spec.get("document") and data.get("input"):
                raise ValueError("文档复核流程只接收正文。")
            external=authorize(spec,who,data)
            ctx=dict(spec=spec,actor=actor,index=0,steps=[],attempt=1,external=external,
                     started=started,trigger="timer" if due is not None else "manual",
                     fields=scalar_map({**spec["defaults"],**schedule.get("params",{}),**data.get("input",{})}))
            rid=secrets.token_hex(12)
            flow_id=fid
            store._execute(db,"INSERT INTO cd_runs VALUES(?,?,?,?,?,?)",
                           (rid,fid,actor,timestamp(),"running",json.dumps(ctx)))
        else:
            rid=fid
            row=store._fetchone(db,"SELECT * FROM cd_runs WHERE id=?",(rid,))
            expected="waiting" if action=="approve" else "failed"
            if not row or row["state"]!=expected:
                raise ValueError("任务已处理或状态已改变。")
            flow_id=row["flow_id"]
            ctx=json.loads(row["payload"])
            if not allowed_flow(ctx["spec"],who):
                raise ValueError("该流程或关联台账受限。")
            ctx.update(started=started,trigger=ctx.get("trigger","manual"))
            if action=="approve":
                if type(data.get("accept")) is not bool or (who["team"] and actor==row["actor"]):
                    raise ValueError("请由另一位拥有复核权限的成员处理。")
                if ctx["spec"].get("document"):
                    return finish_document(store,db,rid,ctx,actor,data)
                ctx["steps"].append(dict(index=ctx["index"]+1,type="approval",at=timestamp(),
                                         reviewer=actor,result="通过" if data["accept"] else "驳回"))
                ctx["index"]+=1
            else:
                if actor!=row["actor"] or ctx["attempt"]>=4:
                    raise ValueError("仅发起人可重试，最多重试 3 次。")
                authorize(ctx["spec"],who,data)
                ctx["attempt"]+=1
            if not store._execute(db,"UPDATE cd_runs SET state='running' WHERE id=? AND state=?",(rid,expected)):
                raise ValueError("任务已处理。")
        for n in ctx["spec"]["nodes"][ctx["index"]:]:
            if n["type"]=="code" and (n["action"] not in available or n["pure"]!=tasks.pure(available[n["action"]][1])):
                raise ValueError("积木已更新或缺失，请在流程中重新选择后保存。")
        if not store._execute(db,"INSERT INTO cd_active VALUES(?,?,?) ON CONFLICT DO NOTHING",(flow_id,rid,started)):
            raise ValueError("同一流程正在运行，请勿重复发起。")
    stop=threading.Event()
    threading.Thread(target=pulse,args=(store,rid,stop),daemon=True).start()
    try:
        return execute(store,rid,ctx,available,str(data.get("text") or ""),action=="approve" and not data["accept"])
    finally:
        stop.set()


def tick(store,now=None,pages=None,version=None):
    now=time.time() if now is None else now
    with ledger.transaction(store) as db:
        if version is not None and store._fetchone(db,"SELECT version FROM cd_release")["version"]!=version:
            return 0
        due=store._fetchall(db,"SELECT flow_id FROM cd_schedules WHERE next_at>0 AND next_at<=?",(now,))
        stale=store._fetchone(db,"SELECT run_id FROM cd_active WHERE heartbeat<? LIMIT 1",(time.time()-tasks.LEASE,))
    if stale:
        with ledger.transaction(store,True) as db:
            recover(store,db)
    if not due:
        return 0
    available=tasks.blocks(pages if pages is not None else store.list_pages(snapshots=False)["pages"])
    done=0
    for row in due:
        try:
            result=run(store,row["flow_id"],dict(login="系统定时",permissions=[]),{},due=now,available=available)
            done+=int(bool(result))
        except Exception:
            logging.exception("定时任务 %s 未启动",row["flow_id"])
    return done


def route(store, view, suffix, method, body, who, pages, owner):
    path=suffix[len("/api/v1/flows"):]
    try:
        available=tasks.blocks(pages)
        if not path and method=="GET":
            return _json_response(200,listing(store,who,available,owner))
        req=json.loads(body or b"{}")
        if method!="POST" or req.get("confirmed") is not True:
            raise ValueError("请先确认操作。")
        if not path and view=="edit" and "admin" in who["permissions"]:
            return _json_response(200,design(store,req,available,who["login"]))
        timer=re.fullmatch(r"/([a-f0-9]{20})/schedule",path)
        if timer and owner=="runtime" and "admin" in who["permissions"]:
            return _json_response(200,configure(store,timer[1],req,available))
        match=re.fullmatch(r"/([a-f0-9]{20,24})/(run|approve|retry)",path)
        if match:
            return _json_response(200,run(store,match[1],who,req,match[2],available=available))
        return _json_response(403,{"error":"仅管理员可以在搭建页修改流程。"})
    except (ValueError,TypeError,KeyError,SyntaxError,ArithmeticError) as exc:
        msg=str(exc) if type(exc) in (ValueError,action_contracts.BindingError) else "请检查流程节点、表达式与参数格式。"
        return _json_response(400,{"error":msg})
