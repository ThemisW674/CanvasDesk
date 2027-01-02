"""Versioned, bounded project workflows. No arbitrary Python, SQL or user-supplied URLs."""
from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
import json
import math
import logging
import threading
import operator
import re
import secrets
import time

from . import action_contracts, datasets, document_flow, ledger, tasks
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
    blocked = store.disabled_actions() if store is not None else set()
    return {k: v for k, v in installed_services(records if records is not None else store.list_plugins()).items()
            if k not in blocked}


def installed_services(records):
    return {p["id"]+"/"+a["id"]:p["name"]+" / "+(a.get("name") or a.get("label") or a["id"])
            for p in records if p["enabled"]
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
            raise ValueError("映射只接受字段名。")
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
    if set(data)-{"name","document","confirmed","id","revision","recipe"}:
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


# 0.9.29 treats unknown steps as logs, and ignores unfamiliar summary fields.
# Its missing-code check runs *before* any steps, including retry / approval.
# Real code keys are SHA-256 hex, so this reference can never resolve there.
_SELECTION_ACTION = "canvasdesk:summary.selection:0.9.30"


_SERIES_ACTION = "canvasdesk:summary.series:1"
_BOARD_ACTION = "canvasdesk:board.move:1"


def stored_spec(spec):
    # Older clients must stop before running a sequence with independent filter slots.
    nodes = [dict(n, type="code", action=_BOARD_ACTION, pure=True) if n["type"]=="boardMove"
             else dict(n, type="code", action=_SERIES_ACTION, pure=True, label="多步示教需新版 CanvasDesk")
             if n["type"]=="summary" and (n.get("selection",{}).get("offset") or "aggregate" in n)
             else dict(n, type="code", action=_SELECTION_ACTION, pure=True, label="筛选统计需 CanvasDesk 0.9.30")
             if n["type"]=="summary" and "selection" in n else n for n in spec["nodes"]]
    return dict(spec, nodes=nodes)


def read_spec(spec):
    """Decode a freshly loaded definition without changing the public workflow format."""
    for n in spec["nodes"]:
        if n.get("type")=="code" and n.get("action")==_BOARD_ACTION and "move" in n:
            n["type"]="boardMove"
            del n["action"],n["pure"]
        if n.get("type")=="code" and n.get("action") in (_SELECTION_ACTION,_SERIES_ACTION):
            if not isinstance(n.get("selection"),dict):
                raise ValueError("筛选统计缺少条件，请重新检查流程。")
            n["type"]="summary"
            for field in ("action","pure","label"):
                n.pop(field,None)
    return spec


def _finish_stage(ctx, state="done", at=None):
    spans=ctx.get("timeline")
    if spans and "end" not in spans[-1]:
        last=spans[-1]
        last["state"]=state
        end=time.time() if at is None else at
        if end>=last["begin"]:
            last["end"]=end


def _begin_stage(ctx, phase, at=None):
    at=time.time() if at is None else at
    _finish_stage(ctx,at=at)
    spans=ctx.setdefault("timeline",[])
    row=dict(phase=phase,begin=at,attempt=ctx["attempt"])
    if phase not in ("queue","retry"):
        row["index"]=ctx["index"]+1
    spans.append(row)


def _next_stage(ctx):
    if ctx["index"]<len(ctx["spec"]["nodes"]):
        kind=ctx["spec"]["nodes"][ctx["index"]]["type"]
        _begin_stage(ctx,{"approval":"wait","collect":"fetch"}.get(kind,kind))


def run_timeline(ctx, state, rid):
    # Never include inputs, results, connector addresses or errors in board timings.
    # An old host may have resumed this run without updating the optional timing log.
    spans=[]
    for item in ctx.get("timeline",[]):
        stage={k:item[k] for k in ("phase","index","begin","end","attempt","state") if k in item}
        if "state" not in stage:
            if state=="running" and stage["phase"]=="fetch" and (at:=datasets.validating.get(rid)):
                spans.append(dict(stage,end=at,state="done"))
                stage.update(phase="inspect",begin=at)
            waiting=state=="waiting" and stage["phase"]=="wait"
            stage["state"]="waiting" if waiting else "running" if state=="running" else "unknown"
            if state=="interrupted":
                stage["state"]="interrupted"
        spans.append(stage)
    return spans


def run_payload(ctx):
    return json.dumps(dict(ctx,spec=stored_spec(ctx["spec"])),ensure_ascii=False)


def table_selection(raw, columns):
    """Only portable filter descriptors go into a workflow, never captured values."""
    keys = {c["key"] for c in columns}
    if (not isinstance(raw,dict) or set(raw)-{"args","sort","offset"} or
            type(raw.get("offset",0)) is not int or not 0<=raw.get("offset",0)<=48):
        raise ValueError("请重新生成查询条件。")
    args = raw.get("args")
    if not isinstance(args,list) or len(args)>24:
        raise ValueError("最多支持 24 个查询条件。")
    clean=[]
    for term in args:
        if not isinstance(term,dict) or set(term)!={"op","field"}:
            raise ValueError("请核对查询字段。")
        op,field=term["op"],term["field"]
        if (op not in ("contains","equal","minimum","between","oneOf","year") or
                not isinstance(field,str) or not (field in keys or (op=="contains" and not field))):
            raise ValueError("搜索或筛选字段不可用，请重新示教。")
        clean.append(dict(op=op,field=field))
    sort=raw.get("sort")
    if sort is not None and (not isinstance(sort,dict) or set(sort)!={"key","dir"} or
            not isinstance(sort["key"],str) or sort["key"] not in keys or sort["dir"] not in ("asc","desc")):
        raise ValueError("排序字段不可用，请重新示教。")
    if len(clean)+raw.get("offset",0)>48:
        raise ValueError("整组查询最多支持 48 个条件。")
    return dict(args=clean,sort=sort,**({"offset":raw["offset"]} if raw.get("offset") else {}))


def summary_value(data,node):
    """Use the same filtered totals in workflow runs and read-only rehearsals."""
    column=node["column"]
    if not column:
        return data["total"]
    aggregate="missing" if node.get("missing") else node.get("aggregate","sum")
    stats=data["totals"].get(column,{})
    if aggregate not in stats:
        raise ValueError("请核对统计列的数字字段键。")
    if stats[aggregate] is None and aggregate not in ("missing","sum"):
        raise ValueError("当前范围没有有效数值，无法计算该指标。")
    return stats[aggregate] or 0


def selection_query(selection, fields):
    opts=dict(filters={},searches=[],sort=selection["sort"])
    for i,term in enumerate(selection["args"]):
        name="条件"+str(i+1+selection.get("offset",0))
        value=str(fields.get(name,"")).strip()
        if not value or fields.get(name) is None:
            raise ValueError("运行前请填写"+name+"。")
        op,key=term["op"],term["field"]
        if op=="equal":
            opts["filters"][key]=value
        elif op=="year":
            opts["period"]=dict(field=key,year=value,all=False)
        else:
            if op=="minimum":
                part=dict(minValue=float(value))
            elif op=="between":
                parts=value.split("/")
                if len(parts)!=2:
                    raise ValueError("日期范围请使用 起始日期/结束日期。")
                part={"from":parts[0],"to":parts[1]}
            elif op=="oneOf":
                values=json.loads(value) if value.startswith("[") else [s.strip() for s in re.split("[,，]",value) if s.strip()]
                part=dict(values=values)
            else:
                part=dict(value=value)
            opts["searches"].append(dict(field=key,**part))
    return opts


def check_scheduled_query(spec,schedule):
    if schedule["kind"]!="manual":
        for node in spec["nodes"]:
            if "selection" in node:
                selection_query(node["selection"],{**spec["defaults"],**schedule.get("params",{})})


def design(store, data, available, actor="", preview=False, start_paused=False, bundle=None):
    models = {} if preview and store is None else {m["id"]:m for m in ledger.models(store)}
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
        elif kind=="group":
            if doc:
                raise ValueError("文档复核流程不接受计算组。")
            item=group_spec(node)
        elif kind=="collect":
            if not datasets.is_collection(nodes) or doc or data.get("defaults"):
                raise ValueError("数据采集独立成一个任务，其他处理请连接上游完成事件。")
            item=datasets.configure(store,node)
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
            mapped = kind=="summary" and isinstance(source,str) and source.startswith("ds_conn_")
            if mapped:
                item["binding"]=node.get("binding")
                _,mapping=datasets.binding(store,source,item["binding"])
            elif source not in models and (kind!="summary" or source!="ds_projects"):
                raise ValueError("请选择已保存的数据模型。")
            if kind=="record":
                if idx!=len(nodes)-1:
                    raise ValueError("为了避免重试重复写入，入库节点只能放在末尾。")
                item["revision"]=models[source]["revision"]
                if "expectedSchedule" in data and item["revision"]!=node.get("revision"):
                    raise ValueError("目标表已变化，请刷新后重新核对写入映射。")
                if node.get("inputs") is not None:
                    inputs=code_bindings({"inputs":node["inputs"]}).get("inputs",{})
                    if not inputs.keys() <= {f["key"] for f in models[source]["fields"]}:
                        raise ValueError("写入映射包含目标表中不存在的字段。")
                    if inputs:
                        item["inputs"]=inputs
            else:
                item["column"]=str(node.get("column",""))[:60]
                columns=mapping["fields"] if mapped else models[source]["fields"] if source in models else ledger.PROJECTS_COLUMNS
                if "selection" in node:
                    item["selection"]=table_selection(node["selection"],columns)
                if item["column"] and not any(f["key"]==item["column"] and
                        (node.get("missing") is True or f.get("type")=="number") for f in columns):
                    raise ValueError("请核对统计列，求和只支持数字字段。")
                if "aggregate" in node:
                    if (node["aggregate"] not in ("sum","avg","min","max") or not item["column"]
                            or "selection" not in item or node.get("missing") is True):
                        raise ValueError("示教指标需要数值字段和查询范围。")
                    item["aggregate"]=node["aggregate"]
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
    recipe=data.get("recipe")
    if recipe is not None:
        if (not isinstance(recipe,dict) or set(recipe)!={"id","version"} or
                not re.fullmatch("[0-9a-f]{20}",str(recipe["id"])) or
                type(recipe["version"]) is not int or recipe["version"]<1):
            raise ValueError("组合来源与版本无效。")
        definition["recipe"]=recipe
    if preview:
        return dict(name=name,**definition)
    schedule=dict(schedule)
    if datasets.is_collection(clean) and schedule["kind"]!="manual" and (start_paused or data.get("paused") is True):
        schedule["paused"]=True
    check_scheduled_query(definition,schedule)
    datasets.approve(clean,schedule,data)
    spec=json.dumps(stored_spec(definition),ensure_ascii=False)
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
        if datasets.is_collection(clean):
            if store.engine=="postgresql":
                db.execute("LOCK TABLE cd_flows IN SHARE ROW EXCLUSIVE MODE")
            for other in store._fetchall(db,"SELECT id,definition FROM cd_flows WHERE id<>?",(fid,)):
                previous_nodes=json.loads(other["definition"])["nodes"]
                if datasets.is_collection(previous_nodes) and previous_nodes[0]["source"]==clean[0]["source"]:
                    raise ValueError("该数据集已有采集任务，请编辑原任务或另建数据源。")
        if data.get("id"):
            if tasks.head(store,db,fid):
                raise ValueError("请先处理队列中已有的批次，再修改此流程。")
            old=store._fetchone(db,"SELECT definition FROM cd_flows WHERE id=?",(fid,))
            if old and datasets.is_collection(json.loads(old["definition"])["nodes"])!=datasets.is_collection(clean):
                raise ValueError("采集和普通流程不能互相覆盖。")
            previous=json.loads(old["definition"]).get("document") if old else None
            if previous and (not doc or doc["source"]!=previous["source"]):
                raise ValueError("不能移除文档复核或更换原台账，请新建流程。")
            if not store._execute(db, """UPDATE cd_flows SET name=?, definition=?, seconds=?, next_at=?,
                    revision=revision+1 WHERE id=? AND revision=?""", (*values,data.get("revision"))):
                raise ValueError("流程已变更，请重新打开。")
        else:
            store._execute(db,"INSERT INTO cd_flows (name,definition,seconds,next_at,id,revision) VALUES (?,?,?,?,?,1)",values)
        tasks.check_event(store,db,fid,schedule)
        # Editing a graph edge must not rearm a paused timer or lose a queued event.
        keep_timer=False
        if "expectedSchedule" in data:
            lock=" FOR UPDATE" if store.engine=="postgresql" else ""
            timer=store._fetchone(db,"SELECT plan FROM cd_schedules WHERE flow_id=?"+lock,(fid,))
            current=json.loads(timer["plan"]) if timer else {"kind":"manual"}
            if current!=data["expectedSchedule"]:
                raise ValueError("运行计划已变化，请刷新关系。")
            keep_timer=not datasets.is_collection(clean) and tasks.plan(current)==schedule
            if not keep_timer and current.get("paused") and not schedule.get("paused") and schedule["kind"]!="manual":
                raise ValueError("流程已暂停，请在流程编排中核对后恢复。")
        if not keep_timer:
            if start_paused and schedule["kind"]!="manual":
                schedule=dict(schedule,paused=True)
            tasks.save(store,db,fid,schedule)
        if datasets.is_collection(clean):
            store._insert_audit(db,timestamp(),actor,"dataset.design",clean[0]["source"],[fid],schedule["kind"])
        if doc:
            store._insert_audit(db,timestamp(),actor,"flow.design",mid,[fid],name)
        if bundle:
            from .intelligence import step_bundle
            step_bundle(store,db,actor,bundle,"flow",fid)
    return dict(id=fid)


def definition(row):
    return dict(id=row["id"],name=row["name"],revision=row["revision"],seconds=row["seconds"],**read_spec(json.loads(row["definition"])))


def allowed_flow(spec, who):
    if datasets.is_collection(spec["nodes"]) and "admin" not in who["permissions"]:
        return False
    if "flow:"+spec["id"] in who.get("blocked",()):
        return False
    # A shared run can contain another operator's snapshots. Do not replay those across scopes.
    for node in spec["nodes"]:
        mid = node.get("source","")
        if (mid in who.get("scopes",{}) or {"read:"+mid,"write:"+mid}.intersection(who.get("blocked",()))
                or any(t.startswith(("field:"+mid+":","editField:"+mid+":","exportField:"+mid+":")) for t in who.get("blocked",()))):
            return False
    return True


def page_actions(block):
    """Read the same saved bindings in the graph, health checks and release inventory."""
    cfg=block.get("config") or {}
    if block.get("type")=="toolbar":
        return cfg.get("controls") or []
    board=cfg.get("board")
    if block.get("type")!="data-view" or not isinstance(board,dict):
        return []
    title=block.get("title") or "看板"
    task=cfg.get("viewMode")=="task-board"
    result=[]
    if (task or board.get("move")=="flow") and isinstance(board.get("flow"),str) and board["flow"]:
        result.append(dict(action="flow:"+board["flow"],label=title+(" · 跟踪" if task else " · 移动"),
                           board=True,tracking=task,boardRevision=None if task else board.get("revision")))
    jump=board.get("link")
    if not task and isinstance(jump,dict) and str(jump.get("action","")).startswith("page:"):
        result.append(dict(action=jump["action"],jumpTable=jump.get("jumpTable"),targetField=jump.get("targetField"),
                           sourceField=jump.get("sourceField"),targetTableId=cfg.get("targetTableId"),label=title,board=True))
    return result


def board_stale(control,revision):
    return control.get("board") and not control.get("tracking") and control.get("boardRevision")!=revision


def board_flow(spec):
    """A status change can use local checks and approvals, never a second writer or a service."""
    return not spec.get("document") and all(n["type"] in {"log","formula","condition","group","summary","approval"}
                                            for n in spec["nodes"])


def board_step(store, db, who, ctx, move):
    spec=ctx["spec"]
    if not {"flow","write"}.issubset(who["permissions"]) or not board_flow(spec):
        raise ValueError("请使用有权限的本地校验或复核流程。")
    if not isinstance(move,dict) or set(move)!={"model","revision","id","version","field","to"}:
        raise ValueError("请检查移动目标。")
    mid,field,to=move["model"],move["field"],move["to"]
    if (not all(isinstance(s,str) for s in (mid,field,to,move["id"])) or not re.fullmatch("md_[a-f0-9]+",mid)
            or type(move["revision"]) is not int or type(move["version"]) is not int
            or not to.strip() or to!=to.strip() or len(to)>120 or "\0" in to):
        raise ValueError("请核对记录、版本和目标分栏。")
    # Include the model in the run's normal permission checks, including later reviews and history.
    node=dict(type="boardMove",source=mid,move=move)
    spec["nodes"].append(node)
    if not allowed_flow(spec,who):
        raise ValueError("该流程或关联台账受限。")
    model=store._fetchone(db,"SELECT * FROM cd_models WHERE id=? AND revision=?",(mid,move["revision"]))
    if not model:
        raise ValueError("模型已变更，请刷新。")
    col=next((f for f in ledger.permitted_fields(store,mid,json.loads(model["fields"])) if f["key"]==field),None)
    if not col or col.get("readOnly") or col["type"]!="text" or not ledger._writable(store,mid):
        raise ValueError("仅允许调整可写的文本列。")
    row=store._fetchone(db,"SELECT data FROM cd_model_rows WHERE model=? AND id=? AND revision=?",
                        (mid,move["id"],move["version"]))
    if not row:
        raise ValueError("记录已变化，请刷新后重试。")
    before=json.loads(row["data"]).get(field)
    if before==to:
        raise ValueError("当前记录已在目标分栏。")
    node["label"]=f"{model['name']} · {col['label']} · {before or '未分组'} → {to}"
    ctx["fields"]=scalar_map(dict(ctx["fields"],recordId=move["id"],fromStatus=before,toStatus=to))


def commit_move(store,db,ctx,node):
    spec,move=ctx["spec"],node["move"]
    current=store._fetchone(db,"SELECT revision FROM cd_flows WHERE id=?",(spec["id"],))
    if not current or current["revision"]!=spec["revision"]:
        raise ValueError("流程已更新，请重新发起移动。")
    record=dict(id=move["id"],version=move["version"],data={move["field"]:move["to"]})
    ledger.write_rows(store,node["source"],dict(op="update",revision=move["revision"],records=[record]),
                      ctx["actor"],connection=db)


def listing(store, who, available, owner, run_id=None):
    rights = who["permissions"]
    if not set(rights) & {"flow","approve","audit"}:
        return {"flows":[],"runs":[]}
    with ledger.transaction(store) as db:
        specs=[definition(r) for r in store._fetchall(db,"SELECT * FROM cd_flows ORDER BY name")]
        timers={r["flow_id"]:r for r in store._fetchall(db,"SELECT * FROM cd_schedules")}
        specs=[s for s in specs if allowed_flow(s,who)]
        for spec in specs:
            timer=timers.get(spec["id"])
            spec["boardEligible"]=board_flow(spec)
            spec["automatic"]=tasks.automatic(spec["nodes"],available)
            spec["schedule"]=json.loads(timer["plan"]) if timer else {"kind":"manual"}
            spec["nextAt"]=timer["next_at"] if timer else 0
            spec["defaults"].update(spec["schedule"].get("params",{}))
        beats={r["run_id"]:timestamp(r["heartbeat"])
               for r in store._fetchall(db,"SELECT * FROM cd_active")}
        query="SELECT * FROM cd_runs"
        params=()
        if run_id and "audit" in rights:
            query+=" WHERE id=?"
            params=(run_id,)
        elif "audit" not in rights:
            query+=" WHERE actor=?" + (" OR state='waiting'" if "approve" in rights else "")
            params=(who["login"],)
        runs=[]
        for r in store._fetchall(db,query+" ORDER BY CASE WHEN state='waiting' THEN 0 ELSE 1 END,created DESC,id DESC LIMIT 100",params):
            item=json.loads(r["payload"])
            read_spec(item["spec"])
            if not allowed_flow(item["spec"],who):
                continue
            runs.append(dict(id=r["id"],flowId=r["flow_id"],actor=r["actor"],created=r["created"],state=r["state"],started=item.get("started",0),
                             timeline=run_timeline(item,r["state"],r["id"]),
                             finished=item.get("finished"),duration=item.get("duration"),trigger=item.get("trigger","manual"),
                             event=item.get("event",{}),
                             boardMove=item["spec"]["nodes"][-1].get("label") if item["spec"]["nodes"][-1]["type"]=="boardMove" else None,
                             heartbeat=beats.get(r["id"]),name=item["spec"]["name"],revision=item["spec"]["revision"],steps=item["steps"],
                             document=item["spec"].get("document"),evidence=item.get("evidence",{}),
                             fields=item["fields"],external=item["external"],attempt=item["attempt"]))
    pure=[k for k,(_,code) in available.items() if tasks.pure(code)] if "admin" in rights else []
    choices={k:name+(" · 纯计算" if k in pure else " · 人工确认") for k,(name,_) in available.items()} if "admin" in rights else {}
    records = store.list_plugins() if "admin" in rights else []
    enabled = services(store,records)
    return dict(flows=specs,runs=runs,owner=owner,blocks=choices,services=enabled,
                pureBlocks=pure,
                localActions=[k for k in local_actions(store,records) if k in enabled],
                contracts={k:v for k,v in action_contracts.catalog(store,records).items() if k in enabled})


def diagnostics(store,who,pages,owner,alive):
    available=tasks.available(store,pages)
    data=listing(store,who,available,owner)
    now=time.time()
    with ledger.transaction(store) as db:
        stale={r["run_id"] for r in store._fetchall(db,"SELECT run_id FROM cd_active WHERE heartbeat<?",(now-tasks.LEASE,))}
        models={r["id"]:r["revision"] for r in store._fetchall(db,"SELECT id,revision FROM cd_models")}
    summary=[]
    for f in data["flows"]:
        p=f["schedule"]
        problems=[]
        if p.get("failures",0)>=3:
            problems.append("连续失败三次，已暂停")
        if p["kind"]=="event" and not any(s["id"]==p["after"] for s in data["flows"]):
            problems.append("上游流程缺失")
        if not p.get("paused") and f["nextAt"] and f["nextAt"]<now-60:
            problems.append("任务已逾期")
        for i,n in enumerate(f["nodes"],1):
            reason=""
            if n["type"]=="code" and n["action"] not in available:
                reason="积木版本不可用"
            if n["type"]=="service" and (n["action"] not in data["services"] or
                    n.get("contract") and n["contract"]!=data["contracts"].get(n["action"],{}).get("contract")):
                reason="服务未启用或版本不匹配"
            if n["type"]=="record" and models.get(n["source"])!=n.get("revision"):
                reason="写入表已变化"
            if n["type"]=="collect":
                try:
                    datasets.configure(store,n)
                    if p["kind"]!="manual" and not p.get("paused") and p.get("collectionGrant")!=datasets.grant(f["nodes"]):
                        reason="请重新确认采集授权"
                except ValueError as exc:
                    reason=str(exc)
            if n["type"]=="summary" and n["source"] not in models and n["source"]!="ds_projects":
                if "binding" in n:
                    try:
                        datasets.binding(store,n["source"],n["binding"])
                    except ValueError as exc:
                        reason=str(exc)
                else:
                    reason="统计表缺失"
            if reason:
                problems.append(f"第 {i} 步 · {reason}")
        runs=[r for r in data["runs"] if r["flowId"]==f["id"]]
        if any(r["id"] in stale or (r["state"]=="running" and not r["heartbeat"]) for r in runs):
            problems.append("执行心跳失联")
        failure=next((r for r in runs if r["state"] in ("failed","interrupted")),None)
        summary.append(dict(id=f["id"],name=f["name"],issues=problems,failed=failure and failure["id"],
                            waiting=sum(r["state"]=="waiting" for r in runs)))
    return dict(owner=owner,alive=alive,checkedAt=timestamp(now),flows=summary)


def authorize(spec,who,data):
    kinds={n["type"] for n in spec["nodes"]}
    if "collect" in kinds:
        if "admin" not in who["permissions"] or data.get("externalConfirmed") is not True:
            raise ValueError("请管理员确认读取已登记的接口并更新项目快照。")
        return True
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


def group_spec(node):
    """Bounded, pure formula paths. No requests, writes or nested groups."""
    mode,join=node.get("mode"),node.get("join")
    cycles,branches=node.get("cycles",1),node.get("branches")
    if (mode not in ("parallel","choice") or join not in ("sum","min","max","avg")
            or type(cycles) is not int or not 1<=cycles<=50 or not isinstance(branches,list)
            or not 1<=len(branches)<=8 or set(node)-{"key","type","cycles","join","branches","mode"}):
        raise ValueError("计算组支持并行或择一、1 至 8 条分支、1 至 50 轮。")
    keys={"轮次","上轮"}
    def new_key(k):
        if not isinstance(k,str) or k in keys:
            raise ValueError("请检查分支名称和汇合字段，不可重复或使用轮次、上轮。")
        scalar_map({k:0})
        keys.add(k)
        return k
    output=new_key(node.get("key"))
    clean=[]
    for b in branches:
        if not isinstance(b,dict) or set(b)-{"key","when","expr"}:
            raise ValueError("计算分支只接受条件与公式。")
        when,expr=str(b.get("when","")).strip(),str(b.get("expr","")).strip()
        if when:
            calculate(when)
        elif mode=="choice" and len(clean)<len(branches)-1:
            raise ValueError("择一模式的默认分支请放在末行。")
        calculate(expr)
        clean.append(dict(key=new_key(b.get("key")),when=when,expr=expr))
    return dict(type="group",key=output,cycles=cycles,branches=clean,mode=mode,join=join)


def compute_group(node,fields):
    # A round reads one snapshot. Nothing is committed until every round succeeds.
    spec=group_spec(node)
    last=0
    with ThreadPoolExecutor(max_workers=4,thread_name_prefix="formula") as pool:
        for i in range(spec["cycles"]):
            scope=dict(fields,轮次=i+1,上轮=last)
            active=[]
            for b in spec["branches"]:
                if not b["when"] or calculate(b["when"],scope):
                    active.append(b)
                    if spec["mode"]=="choice":
                        break
            if not active:
                raise ValueError("第 "+str(i+1)+" 轮无匹配分支，请添加默认分支。")
            values=list(pool.map(lambda b:calculate(b["expr"],scope),active))
            last={"min":min,"max":max,"sum":sum,"avg":lambda vs:sum(vs)/len(vs)}[spec["join"]](values)
            if not math.isfinite(last):
                raise ValueError("汇合结果超出范围。")
    result={b["key"]:None for b in spec["branches"]}
    result.update({b["key"]:v for b,v in zip(active,values)})
    result[spec["key"]]=last
    fields.update(scalar_map(result))
    return str(spec["cycles"])+" 轮 · 末轮 "+str(len(active))+" 条分支 · "+spec["key"]+" = "+str(last)


def step(store,node,fields,text,actor,available,event=None):
    kind=node["type"]
    if kind=="group":
        return compute_group(node,fields)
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
        opts=selection_query(node["selection"],fields) if "selection" in node else {}
        res=ledger.query(store,node["source"],dict(opts,size=1,missingField=column if node.get("missing") else ""),
                         binding=node.get("binding"),event=event)
        if "selection" in node:
            table_selection(node["selection"],res["columns"])
        if "binding" in node and not res.get("updatedAt"):
            raise ValueError("数据集尚未采集，不能用空表作为统计结果。")
        fields[node["key"]]=summary_value(res,node)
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
        inputs=node.get("inputs",{})
        if not set(inputs.values())<=fields.keys():
            raise ValueError("缺少写入所需的输入字段，请核对映射和执行分支。")
        row={c["key"]:fields.get(inputs.get(c["key"],c["key"])) for c in model["fields"]}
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
    collection=datasets.is_collection(nodes)
    if collection:
        item=dict(index=1,type="collect",at=timestamp())
        try:
            candidate=datasets.prepare(store,nodes[0],rid,lambda at:_begin_stage(ctx,"inspect",at))
        except Exception as exc:
            message=str(exc)[:160] if type(exc) is ValueError else "取数失败，请检查来源和映射。"
            candidate=dict(report=dict(issues=[message],fetched=0))
    while not collection and not rejected and ctx["index"]<len(nodes):
        i=ctx["index"]
        node=nodes[i]
        if node["type"]=="boardMove":
            break  # Commit the row and the completion marker together below.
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
                value=step(store,node,fields,text,ctx["actor"],available,ctx.get("event"))
                if doc and 1<=i<=len(doc.get("processors",[])):
                    # Keep intermediate values visible even if a later step replaces them.
                    item["changes"]={k:dict(before=ctx["fields"].get(k),after=v) for k,v in fields.items()
                                     if k not in ctx["fields"] or ctx["fields"][k]!=v}
            scalar_map(fields)
            item["result"]=value
            ctx["fields"]=fields
            ctx["index"]+=1
            if node["type"]=="condition" and not value:
                if nodes[-1]["type"]=="boardMove":
                    state="failed"
                    item["error"]="未通过移动条件，记录保持原状。"
                    ctx["index"]=i
                    ctx["steps"].append(item)
                    break
                ctx["index"]=ctx["index"]+node["skip"] if node["skip"] else len(nodes)
                item["jump"]=ctx["index"]+1 if ctx["index"]<len(nodes) else "结束"
        except Exception as exc:
            state="failed"
            item["error"]=str(exc)[:160] if isinstance(exc,action_contracts.BindingError) or (type(exc) is ValueError and node["type"]!="service") else (
                "调用失败，请先核对对端执行情况。" if node["type"]=="service" else "执行失败，请检查数值、字段或服务。")
            if isinstance(exc, ZeroDivisionError) and node["type"] in ("formula", "condition"):
                item.update(fault="zero_division", error="除数为零。请核对本次输入，或在计算前增加条件判断。")
        ctx["steps"].append(item)
        if ctx["trigger"] in ("timer","event") and time.time()-ctx["started"]>120:
            state="failed"
            item["error"]="定时任务超过两分钟，停止后续步骤。"
        if state=="failed":
            break
        if ctx["index"]<len(nodes):
            _next_stage(ctx)
            # Persist progress before another step. An interrupted run is never replayed.
            with ledger.transaction(store,True) as db:
                if not store._execute(db,"UPDATE cd_runs SET payload=? WHERE id=? AND state='running'",
                                      (run_payload(ctx),rid)):
                    raise ValueError("任务状态已改变，请核对执行记录。")
    with ledger.transaction(store,True) as db:
        if collection:
            report=candidate["report"]
            reason=datasets.execute_check(store,db,ctx)
            if reason:
                report["issues"].insert(0,reason)
            if not report["issues"]:
                _begin_stage(ctx,"snapshot")
            batch=datasets.record(store,db,nodes[0],candidate,ctx["actor"],rid)
            item.update(batch=batch,report=report)
            if report["issues"]:
                state="failed"
                item["error"]=report["issues"][0]
            elif report.get("unchanged"):
                item["result"]="无新增记录，沿用原快照"
                ctx["fields"]=dict(day=report["day"],count=report["count"])
                ctx["index"]=1
            else:
                item["result"]=f"取回 {report['fetched']} 条 · 校验通过 · 生效 {report['count']} 条"
                ctx["fields"]=dict(batch=batch,day=report["day"],count=report["count"])
                ctx["index"]=1
            ctx["steps"].append(item)
        if state=="done" and nodes[-1]["type"]=="boardMove":
            final=nodes[-1]
            item=dict(index=len(nodes),type="boardMove",source=final["source"],label=final["label"],at=timestamp())
            try:
                commit_move(store,db,ctx,final)
                item["result"]="已更新状态"
                ctx["index"]+=1
            except ValueError as exc:
                state="failed"
                item["error"]=str(exc)
            ctx["steps"].append(item)
        if state!="waiting":
            _finish_stage(ctx,state)
        ctx.update(finished=timestamp(),duration=round(time.time()-ctx["started"],3))
        store._execute(db,"DELETE FROM cd_active WHERE run_id=?",(rid,))
        if not store._execute(db,"UPDATE cd_runs SET state=?,payload=? WHERE id=? AND state='running'",
                              (state,run_payload(ctx),rid)):
            raise ValueError("任务已中断，请核对执行记录。")
        fid=ctx["spec"]["id"]
        if state=="done" and not (collection and report.get("unchanged")):
            event=ctx.get("event",{})
            tasks.notify_done(store,db,fid,rid,batch if collection else event.get("batch",""),
                              nodes[0]["binding"] if collection else event.get("binding",""))
        if ctx.get("event"):
            tasks.finish_event(store,db,rid,state)
            return dict(id=rid,state=state,fields=ctx["fields"],steps=ctx["steps"])
        if ctx["trigger"] in ("timer","event"):
            row=store._fetchone(db,"SELECT plan FROM cd_schedules WHERE flow_id=?",(fid,))
            if row and row["plan"]==ctx.get("planAtStart"):
                p=json.loads(row["plan"])
                failures=p.get("failures",0)+1 if state=="failed" else 0
                if failures or p.get("failures"):
                    p["failures"]=failures
                    if failures>=3:
                        p["paused"]=True
                    retry_at=None
                    if collection and 0<failures<=nodes[0]["rules"]["retries"]:
                        retry_at=time.time()+nodes[0]["rules"]["retryMinutes"]*60
                    store._execute(db,"""UPDATE cd_schedules SET plan=?,next_at=COALESCE(?,next_at)
                        WHERE flow_id=? AND plan=?""",(json.dumps(p),0 if failures>=3 else retry_at,fid,row["plan"]))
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
        _next_stage(ctx)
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
    _finish_stage(ctx,state)
    ctx.update(finished=timestamp(),duration=round(time.time()-ctx["started"],3))
    if state=="done":
        tasks.notify_done(store,db,ctx["spec"]["id"],rid)
    store._insert_audit(db,timestamp(),reviewer,"flow.review",doc["source"],[rid],step["result"])
    store._execute(db,"UPDATE cd_runs SET payload=? WHERE id=?",(run_payload(ctx),rid))
    return dict(id=rid,state=state,fields=ctx["fields"],steps=ctx["steps"])


def configure(store,fid,data,available,actor="",toggle=False):
    p=tasks.plan(data["schedule"])
    with ledger.transaction(store,True) as db:
        lock=" FOR UPDATE" if store.engine=="postgresql" else ""
        row=store._fetchone(db,"SELECT * FROM cd_flows WHERE id=?"+lock,(fid,))
        if not row or row["revision"]!=data.get("revision"):
            raise ValueError("请刷新后重新核对任务版本。")
        spec=definition(row)
        if toggle:
            timer=store._fetchone(db,"SELECT plan FROM cd_schedules WHERE flow_id=?"+lock,(fid,))
            current=json.loads(timer["plan"]) if timer else {}
            if (not datasets.is_collection(spec["nodes"]) or p["kind"]=="manual" or
                    current!=data.get("expectedSchedule") or tasks.plan(current)!=p):
                raise ValueError("请刷新后核对原采集计划。")
        if p["kind"]!="manual" and not tasks.automatic(spec["nodes"],available):
            raise ValueError("仅限已核对的只读流程。")
        check_scheduled_query(spec,p)
        tasks.check_event(store,db,fid,p)
        p["paused"]=data.get("paused") is True
        if datasets.is_collection(spec["nodes"]) and not p["paused"] and p["kind"]!="manual":
            datasets.configure(store,spec["nodes"][0])
            datasets.approve(spec["nodes"],p,data)
        params=scalar_map(data.get("params",{}))
        if not tasks.compatible(params,spec["defaults"]):
            raise ValueError("请核对运行参数的名称和类型。")
        p["params"]=params
        tasks.save(store,db,fid,p)
        if datasets.is_collection(spec["nodes"]):
            store._insert_audit(db,timestamp(),actor,"dataset.schedule",spec["nodes"][0]["source"],
                                [fid],"paused" if p["paused"] else p["kind"])
    return {"ok":True}


def recover(store,db):
    limit=time.time()-tasks.LEASE
    for r in store._fetchall(db,"SELECT run_id FROM cd_active WHERE heartbeat<?",(limit,)):
        if store._execute(db,"DELETE FROM cd_active WHERE run_id=? AND heartbeat<?",(r["run_id"],limit)):
            store._execute(db,"UPDATE cd_runs SET state='interrupted' WHERE id=? AND state='running'",(r["run_id"],))
            tasks.finish_event(store,db,r["run_id"],"interrupted")


def pulse(store,rid,stop,scheduled=False):
    while not stop.wait(20):
        try:
            with ledger.transaction(store,True) as db:
                if not store._execute(db,"UPDATE cd_active SET heartbeat=? WHERE run_id=?",(time.time(),rid)):
                    return
                if scheduled:
                    tasks.hold_clock(store,db)
        except Exception:
            logging.exception("任务心跳未更新")


def run(store,fid,who,data,action="run",due=None,available=None):
    requested=time.time()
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
            if not (due is not None and datasets.is_collection(spec["nodes"])) and not allowed_flow(spec,who):
                raise ValueError("该流程或关联台账受限。")
            # Lock the due row. Older PostgreSQL clients can round fractional timestamps on read.
            lock=" FOR UPDATE" if due is not None and store.engine=="postgresql" else ""
            timer=store._fetchone(db,"SELECT * FROM cd_schedules WHERE flow_id=?"+lock,(fid,))
            schedule=json.loads(timer["plan"]) if timer else {}
            if due is not None:
                if not timer or not 0<timer["next_at"]<=due:
                    return
                if (schedule.get("paused") or schedule.get("kind")=="manual" or
                        datasets.is_collection(spec["nodes"]) and schedule.get("collectionGrant")!=datasets.grant(spec["nodes"]) or
                        not tasks.automatic(spec["nodes"],available) or not tasks.compatible(schedule.get("params",{}),spec["defaults"])):
                    tasks.save(store,db,fid,dict(schedule,paused=True))
                    return
                if not store._execute(db,"""UPDATE cd_schedules SET next_at=? WHERE flow_id=?
                        AND plan=? AND next_at>0 AND next_at<=?""",(tasks.following(schedule,due),fid,timer["plan"],due)):
                    return
            elif data.get("revision")!=row["revision"]:
                raise ValueError("流程已更新，请重新核对步骤。")
            if spec.get("document") and data.get("input"):
                raise ValueError("文档复核流程只接收正文。")
            external=True if due is not None and datasets.is_collection(spec["nodes"]) else authorize(spec,who,data)
            ctx=dict(spec=spec,actor=actor,index=0,steps=[],attempt=1,external=external,
                     started=started,trigger="timer" if due is not None else "manual",
                     fields=scalar_map({**spec["defaults"],**schedule.get("params",{}),**data.get("input",{})}))
            if "move" in data:
                if due is not None or data.get("confirmed") is not True or data.get("input") or data.get("text"):
                    raise ValueError("移动卡片请从看板发起并确认。")
                board_step(store,db,who,ctx,data["move"])
            if due is not None:
                ctx["planAtStart"]=timer["plan"]
                if schedule["kind"]=="event":
                    ctx["trigger"]="event"
            rid=secrets.token_hex(12)
            if due is not None and schedule.get("delivery")=="all":
                ctx["event"]=tasks.claim(store,db,fid,rid)
            queued=timer["next_at"] if due is not None else requested
            if "event" in ctx:
                event=store._fetchone(db,"SELECT created,attempt FROM cd_events WHERE id=?",(ctx["event"]["id"],))
                if event and event["attempt"]==1:
                    queued=event["created"]
            if 0<queued<=started:
                _begin_stage(ctx,"queue",queued)
            _next_stage(ctx)
            flow_id=fid
            store._execute(db,"INSERT INTO cd_runs VALUES(?,?,?,?,?,?)",
                           (rid,fid,actor,timestamp(),"running",run_payload(ctx)))
        else:
            rid=fid
            row=store._fetchone(db,"SELECT * FROM cd_runs WHERE id=?",(rid,))
            expected="waiting" if action=="approve" else "failed"
            if not row or row["state"]!=expected:
                raise ValueError("任务已处理或状态已改变。")
            flow_id=row["flow_id"]
            ctx=json.loads(row["payload"])
            read_spec(ctx["spec"])
            if not allowed_flow(ctx["spec"],who):
                raise ValueError("该流程或关联台账受限。")
            ctx.update(started=started,trigger=ctx.get("trigger","manual"))
            if ctx["spec"]["nodes"][-1]["type"]=="boardMove" and (action!="approve" or "approve" not in who["permissions"]):
                raise ValueError("请到看板核对最新记录后重新发起。")
            if action=="approve":
                if type(data.get("accept")) is not bool or (who["team"] and actor==row["actor"]):
                    raise ValueError("请由另一位拥有复核权限的成员处理。")
                _finish_stage(ctx,"done" if data["accept"] else "rejected",started)
                if ctx["spec"].get("document"):
                    return finish_document(store,db,rid,ctx,actor,data)
                ctx["steps"].append(dict(index=ctx["index"]+1,type="approval",at=timestamp(),
                                         reviewer=actor,result="通过" if data["accept"] else "驳回"))
                ctx["index"]+=1
            else:
                if actor!=row["actor"] or ctx["attempt"]>=4:
                    raise ValueError("仅发起人可重试，最多重试 3 次。")
                if datasets.is_collection(ctx["spec"]["nodes"]):
                    current=store._fetchone(db,"SELECT revision FROM cd_flows WHERE id=?",(flow_id,))
                    if not current or current["revision"]!=ctx["spec"]["revision"]:
                        raise ValueError("采集规则已改变，请按当前任务执行。")
                authorize(ctx["spec"],who,data)
                ctx["attempt"]+=1
                prior=ctx.get("timeline",[])
                if prior and prior[-1].get("end") is not None:
                    _begin_stage(ctx,"retry",prior[-1]["end"])
            if action!="approve" or data["accept"]:
                _next_stage(ctx)
            if not store._execute(db,"UPDATE cd_runs SET state='running',payload=? WHERE id=? AND state=?",
                                  (run_payload(ctx),rid,expected)):
                raise ValueError("任务已处理。")
        for n in ctx["spec"]["nodes"][ctx["index"]:]:
            if n["type"]=="code" and (n["action"] not in available or n["pure"]!=tasks.pure(available[n["action"]][1])):
                raise ValueError("积木已更新或缺失，请在流程中重新选择后保存。")
        if not store._execute(db,"INSERT INTO cd_active VALUES(?,?,?) ON CONFLICT DO NOTHING",(flow_id,rid,started)):
            raise ValueError("同一流程正在运行，请勿重复发起。")
    stop=threading.Event()
    threading.Thread(target=pulse,args=(store,rid,stop,due is not None),daemon=True).start()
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
    available=tasks.available(store,pages if pages is not None else store.list_pages(snapshots=False)["pages"])
    def dispatch(row):
        try:
            return int(bool(run(store,row["flow_id"],dict(login="系统定时",permissions=[]),{},due=now,available=available)))
        except Exception:
            logging.exception("自动任务 %s 未启动",row["flow_id"])
            return 0
    with ledger.transaction(store,True) as db:
        gate=tasks.clock_gate(store,db)
        if gate and (not gate["mine"] or not tasks.hold_clock(store,db)):
            return 0
        if store.business and not gate:
            return 0
    try:
        if len(due)==1:
            return dispatch(due[0])
        with ThreadPoolExecutor(max_workers=4,thread_name_prefix="cd-task") as workers:
            return sum(workers.map(dispatch,due))
    finally:
        if gate:
            with ledger.transaction(store,True) as db:
                tasks.hold_clock(store,db,release=True)


def route(store, view, suffix, method, body, who, pages, owner):
    path=suffix[len("/api/v1/flows"):]
    try:
        available=tasks.available(store,pages)
        if path=="/demonstrations":
            if view!="edit" or owner!="center" or "admin" not in who["permissions"]:
                return _json_response(403,{"error":"仅搭建端项目管理员可以操作示教。"})
            from . import teaching
            return _json_response(200,teaching.route(store,pages,method,json.loads(body or b"{}"),who))
        if path.startswith("/datasets"):
            if "admin" not in who["permissions"]:
                return _json_response(403,{"error":"仅管理员可以管理数据集。"})
            if path=="/datasets" and method=="GET":
                return _json_response(200,datasets.catalog(store))
            if path=="/datasets/compare" and method=="POST" and view=="edit" and owner=="center":
                req=json.loads(body)
                if not isinstance(req,dict) or not isinstance(req.get("source"),str) or not allowed_flow(
                        dict(id="",nodes=[dict(source=req["source"],type="summary")]),who):
                    return _json_response(403,{"error":"无权对比该来源。"})
                return _json_response(200,datasets.compare(store,req))
            if path=="/datasets/restore" and method=="POST" and view=="edit":
                req=json.loads(body)
                if req.get("confirmed") is not True:
                    raise ValueError("请确认恢复快照。")
                return _json_response(200,datasets.restore(store,req,who["login"]))
            if path=="/datasets/preview" and method=="POST" and view=="edit":
                req=json.loads(body)
                if req.get("confirmed") is not True or req.get("collectionConfirmed") is not True:
                    raise ValueError("请确认本次只读试取。")
                spec=design(store,req,available,preview=True)
                if not datasets.is_collection(spec["nodes"]):
                    raise ValueError("请选择采集任务。")
                candidate=datasets.prepare(store,spec["nodes"][0])
                report=candidate["report"]
                return _json_response(200,dict(ok=not report["issues"],report=report,rows=candidate["rows"][:5]))
            return _json_response(403,{"error":"请在搭建页预览采集任务。"})
        if not path and method=="GET":
            return _json_response(200,listing(store,who,available,owner))
        if method=="GET" and re.fullmatch(r"/[a-f0-9]{24}",path) and {"admin","audit"}.issubset(who["permissions"]):
            record=listing(store,who,available,owner,path[1:])
            if not record["runs"]:
                return _json_response(404,{"error":"记录不可见，请刷新看板。"})
            return _json_response(200,record)
        req=json.loads(body or b"{}")
        if method!="POST" or req.get("confirmed") is not True:
            raise ValueError("请先确认操作。")
        if owner=="preview" and "move" in req:
            return _json_response(403,{"error":"版本预览不执行看板移动。"})
        if path=="/take-clock" and (owner=="runtime" or view=="edit") and "admin" in who["permissions"]:
            return _json_response(200,tasks.take_clock(store,req,who["login"]))
        if path=="/queue" and (owner=="runtime" or view=="edit") and "admin" in who["permissions"]:
            return _json_response(200,tasks.resolve(store,req,who["login"]))
        if not path and view=="edit" and "admin" in who["permissions"]:
            return _json_response(200,design(store,req,available,who["login"],bundle=req.get("bundle")))
        timer=re.fullmatch(r"/([a-f0-9]{20})/schedule",path)
        if timer and (owner=="runtime" or view=="edit" and "expectedSchedule" in req) and "admin" in who["permissions"]:
            return _json_response(200,configure(store,timer[1],req,available,who["login"],toggle=owner!="runtime"))
        match=re.fullmatch(r"/([a-f0-9]{20,24})/(run|approve|retry)",path)
        if match:
            return _json_response(200,run(store,match[1],who,req,match[2],available=available))
        return _json_response(403,{"error":"仅管理员可以在搭建页修改流程。"})
    except (ValueError,TypeError,KeyError,SyntaxError,ArithmeticError) as exc:
        msg=str(exc) if type(exc) in (ValueError,action_contracts.BindingError) else "请检查流程节点、表达式与参数格式。"
        return _json_response(400,{"error":msg})
