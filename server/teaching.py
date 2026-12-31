"""Local demonstrations for saved projects. Capture a query plan, never UI text or row data."""
from decimal import Decimal
import json
import secrets

from . import connectors, flows, ledger, tasks


def saved(store):
    entries=[]
    with ledger.transaction(store) as db:
        for table in ("cd_demonstrations","cd_demo_sequences"):
            exists=("SELECT 1 FROM sqlite_master WHERE name=? AND type='table'" if store.engine=="sqlite" else
                    "SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name=?")
            if store._fetchone(db,exists,(table,)):
                for row in store._fetchall(db,"SELECT id,created,body FROM "+table):
                    entries.append((row["created"],row["id"],json.loads(row["body"])))
    return [dict(item,id=key) for _,key,item in sorted(entries,reverse=True)]


def steps_of(case):
    return case.get("steps",[case])


def allowed(case,who):
    return flows.allowed_flow(dict(id="",nodes=[dict(type="summary",source=c["source"]) for c in steps_of(case)]),who)


def target(pages, case):
    page = pages.get(case["page"]) or {}
    return next((b for b in page.get("blocks", []) if b.get("id")==case["table"] and
                 b.get("type")=="fin-grid" and b.get("visible") is not False and
                 b.get("config",{}).get("dataSourceId")==case["source"]), None)


def schema(store,source):
    if source=="ds_projects":
        return ledger.PROJECTS_COLUMNS, "projects"
    if source.startswith(connectors.PREFIX):
        for rec in store.list_connector_adapters():
            if rec["adapterKind"]=="mapped" and source==connectors.PREFIX+rec["id"]:
                return connectors.validate(json.loads(rec["adapterCode"]))["fields"], connectors.fingerprint(rec)
    else:
        for model in ledger.models(store):
            if model["id"]==source:
                return model["fields"], str(model["revision"])
    raise ValueError("请使用项目台账、已保存的数据模型或已采集的映射数据源。")


def inspect(store,pages):
    warnings=[]
    for case in saved(store):
        try:
            if all(target(pages,s) and schema(store,s["source"])[1]==s["binding"] for s in steps_of(case)):
                continue
        except ValueError:
            pass
        warnings.append("操作示教「"+case["name"]+"」目标、模型或来源版本已变化，请重新验证。")
    return dict(blockers=[],warnings=warnings)


def _single(store,pages,req,who,offset=0):
    if not isinstance(req,dict) or not {"page","table","source","expected","selection"}<=req.keys():
        raise ValueError("请核对示教案例。")
    case={k:req[k] for k in ("page","table","source","expected")}
    if (not all(isinstance(case[k],str) for k in ("page","table","source")) or
            type(case["expected"]) is not int or not 0<=case["expected"]<=1_000_000_000):
        raise ValueError("请核对表格及预期行数。")
    table=target(pages,case)
    if not table:
        raise ValueError("找不到原表格或来源已变化，请先保存当前页面。")
    mid=case["source"]
    fields,version=schema(store,mid)
    if req.get("binding",version)!=version:
        raise ValueError("来源版本已更新，请重新示教。")
    labels={c["key"]:c.get("label") or c["key"] for c in fields}
    raw=req["selection"]
    if not isinstance(raw,dict) or set(raw)-{"args","sort"}:
        raise ValueError("查询位置由系统按步骤分配。")
    query=flows.table_selection(raw,fields)
    if offset:
        query["offset"]=offset
    widths=req.get("widths",{})
    if (not isinstance(widths,dict) or len(widths)>32 or
            any(k not in labels or type(w) is not int or not 40<=w<=420 for k,w in widths.items())):
        raise ValueError("请核对调整过的列及宽度。")
    name="示教 · "+str(table.get("title") or "表格")[:35]
    node=dict(type="summary",source=mid,column="",key="匹配行数",selection=query)
    if mid.startswith(connectors.PREFIX):
        node["binding"]=version
    if not flows.allowed_flow(dict(id="",nodes=[node]),who):
        raise ValueError("当前账号无法验证该表的全部字段。")
    args={}
    steps=[f'打开「{pages[case["page"]].get("name") or "当前页面"}」，找到「{name[5:]}」。']
    verbs=dict(contains="搜索",equal="筛选",minimum="设定下限",between="选择日期区间",oneOf="多选（逗号分隔）",year="选择年份")
    for i,term in enumerate(query["args"]):
        arg="条件"+str(i+1+offset)
        args[arg]=""
        steps.append(f'{labels.get(term["field"],"全表")} · {verbs[term["op"]]}，输入「{arg}」。')
    for k,w in widths.items():
        steps.append(f'拖动「{labels[k]}」列的右边缘至 {w} px。')
    if query["sort"]:
        order=query["sort"]
        steps.append(f'点击「{labels[order["key"]]}」列标题，按{"升序" if order["dir"]=="asc" else "降序"}排列。')
    steps.append(f'核对结果，应有 {case["expected"]} 条。')
    case.update(selection=flows.table_selection(raw,fields),name=name,binding=version,widths=widths)
    flow=dict(name=name,defaults=args,schedule={"kind":"manual"},nodes=[
        node,dict(type="formula",key="数量符合预期",expr="[匹配行数] == "+str(case["expected"])),dict(type="log")])
    metrics=metric_choices(fields)
    path=dict(page=pages[case["page"]].get("name") or case["page"],table=name[5:],source=mid,binding=version,
              filters=[labels.get(t["field"],"全表") for t in query["args"]],metrics=metrics)
    metric=req.get("metric","count")
    choice=next((m for m in metrics if m["id"]==metric),None)
    if not choice:
        raise ValueError("所选指标的数值字段已失效。")
    if metric!="count":
        case["metric"]=metric
        calculation=dict(node,key="统计结果",column=choice["field"],aggregate=choice["aggregate"])
        flow["nodes"].insert(-1,calculation)
        steps.append("查看"+choice["label"]+"。")
        if "minimum" in req:
            value=req["minimum"]
            if type(value) not in (float,int) or not -1e15<=value<=1e15 or 0<abs(value)<1e-12:
                raise ValueError("请提供有效的指标下限。")
            case["minimum"]=value
            flow["nodes"].insert(-1,dict(type="formula",key="指标符合预期",expr="[统计结果] >= "+format(Decimal(str(value)),"f")))
            steps[-1]="核对"+choice["label"]+"，不低于 "+str(value)+"。"
    elif "minimum" in req:
        raise ValueError("行数请直接使用预期条数。")
    return dict(case=case,guide=steps,flow=flow,path=path)


def metric_choices(fields):
    from .agent import property_spec
    aggregates=property_spec()["cardMetric"]["aggregates"]
    out=[dict(id="count",label="记录数",field="",aggregate="count")]
    for f in fields:
        if f.get("type")!="number" or f.get("isFormula"):
            continue
        for prefix,spec in aggregates.items():
            out.append(dict(id=prefix+"_"+f["key"],label=(f.get("label") or f["key"])+" · "+spec["label"],
                            field=f["key"],aggregate=spec["mode"]))
    return out


def lineage(store,pages,who):
    # Derived from saved definitions on demand. No direct connector calls or query rows.
    result={}
    names={m["id"]:m["name"] for m in ledger.models(store)}
    names["ds_projects"]="项目台账"
    for rec in store.list_connector_adapters():
        if rec["adapterKind"]=="mapped":
            names[connectors.PREFIX+rec["id"]]=rec.get("name") or "映射数据集"
    for pid,page in pages.items():
        blocks=page.get("blocks",[])
        for b in blocks:
            mid=b.get("config",{}).get("dataSourceId")
            if b.get("type")!="fin-grid" or not isinstance(mid,str) or b.get("visible") is False or not allowed(dict(source=mid),who):
                continue
            if mid not in result:
                try:
                    fields,binding=schema(store,mid)
                except ValueError:
                    continue
                result[mid]=dict(source=mid,name=names.get(mid,"映射数据集"),binding=binding,metrics=metric_choices(fields),uses=[])
            refs={l.get("fromBlockId") for l in page.get("links",[]) if l.get("toBlockId")==b["id"]}
            linked=[]
            for other in blocks:
                cfg=other.get("config",{})
                if other.get("id") not in refs and cfg.get("targetTableId")!=b["id"]:
                    continue
                metrics=[card.get("metric","count") for card in cfg.get("cards",[]) if isinstance(card,dict)]
                if other.get("type")=="chart-deck" and cfg.get("metricField") and cfg.get("agg") in ("sum","avg"):
                    metrics.append(("total_" if cfg["agg"]=="sum" else "mean_")+cfg["metricField"])
                linked.append(dict(id=other["id"],title=other.get("title",""),type=other["type"],metrics=metrics))
            result[mid]["uses"].append(dict(page=pid,name=page.get("name") or pid,table=b["id"],title=b.get("title") or b["id"],linked=linked))
    with ledger.transaction(store) as db:
        rows=store._fetchall(db,"SELECT * FROM cd_flows ORDER BY name")
    for row in rows:
        spec=flows.definition(row)
        if not flows.allowed_flow(spec,who):
            continue
        for i,node in enumerate(spec["nodes"],1):
            ds=result.get(node.get("source"))
            if ds and node["type"] in ("record","summary","collect"):
                ds.setdefault("flows",[]).append(dict(name=spec["name"],step=i,kind=node["type"],
                                                       field=node.get("column",""),aggregate=node.get("aggregate")))
    return list(result.values())


def build(store,pages,req,who):
    if not isinstance(req,dict):
        raise ValueError("请核对示教案例。")
    series=req.get("steps",[req])
    if not isinstance(series,list) or not 1<=len(series)<=6:
        raise ValueError("一组示教可以包含 1 至 6 步。")
    parts=[]
    params={}
    prompts={}
    guide=[]
    nodes=[]
    for i,step in enumerate(series,1):
        part=_single(store,pages,step,who,len(params))
        parts.append(part)
        prefix="步骤"+str(i) if len(series)>1 else ""
        guide.extend([prefix+" · "+part["guide"][0] if prefix else part["guide"][0],*part["guide"][1:]])
        for key,hint in zip(part["flow"]["defaults"],part["guide"][1:]):
            prompts[key]=(prefix+" · " if prefix else "")+hint
            params[key]=""
        if len(params)>48:
            raise ValueError("整组查询最多支持 48 个条件。")
        for n in part["flow"]["nodes"][:-1]:
            row=dict(n,key=prefix+n["key"])
            if prefix and "expr" in row:
                row["expr"]=row["expr"].replace("[","["+prefix)
            nodes.append(row)
    if len(parts)==1:
        case=parts[0]["case"]
    else:
        case=dict(steps=[p["case"] for p in parts],name="示教 · "+str(len(parts))+" 步 · "+parts[0]["path"]["table"][:25])
    nodes.append(dict(type="log"))
    flow=dict(name=case["name"],defaults=params,schedule={"kind":"manual"},nodes=nodes)
    return dict(case=case,guide=guide,flow=flow,paths=[part["path"] for part in parts],prompts=prompts)


def verify(store,draft,params):
    args=flows.scalar_map(params)
    results=[]
    nodes=iter(draft["flow"]["nodes"])
    for step in steps_of(draft["case"]):
        counter=next(nodes)
        test=next(nodes)
        selection=counter["selection"]
        opts=flows.selection_query(selection,args)
        binding=counter.get("binding")
        data=ledger.query(store,step["source"],dict(opts,size=1),binding=binding)
        if binding and not data.get("updatedAt"):
            raise ValueError("该数据集还没有生效的采集快照。")
        flows.table_selection(selection,data["columns"])
        values={counter["key"]:flows.summary_value(data,counter)}
        passed=flows.calculate(test["expr"],values)
        item=dict(passed=passed,actual=data["total"],expected=step["expected"])
        if "metric" in step:
            metric=next(nodes)
            item["value"]=values[metric["key"]]=flows.summary_value(data,metric)
            if "minimum" in step:
                threshold=next(nodes)
                item["passed"]=bool(flows.calculate(threshold["expr"],values)) and passed
        results.append(item)
    return results[0] if len(results)==1 else dict(passed=all(r["passed"] for r in results),results=results)


def route(store,pages,method,req,who):
    if method=="GET":
        return dict(items=[case for case in saved(store) if allowed(case,who)])
    if method!="POST" or not isinstance(req,dict):
        raise ValueError("无效的示教请求。")
    mode=req.get("mode")
    if mode=="lineage":
        return dict(items=lineage(store,pages,who))
    if mode=="delete" and req.get("confirmed") is True:
        case=next((c for c in saved(store) if c["id"]==req.get("id")),None)
        if not case or not allowed(case,who):
            raise ValueError("找不到可移除的示教。")
        table="cd_demo_sequences" if "steps" in case or "metric" in case else "cd_demonstrations"
        with ledger.transaction(store,True) as db:
            if not store._execute(db,"DELETE FROM "+table+" WHERE id=?",(req["id"],)):
                raise ValueError("已移除，刷新后重试。")
            store._insert_audit(db,tasks.timestamp(),who["login"],"teaching.delete","case",[req["id"]],"移除示教")
        return dict(ok=True)
    result=build(store,pages,req.get("case"),who)
    if mode=="draft":
        return result
    case=result["case"]
    if mode=="verify":
        return verify(store,result,req.get("params",{}))
    if mode!="save" or req.get("confirmed") is not True:
        raise ValueError("请确认后再保存案例。")
    table="cd_demo_sequences" if "steps" in case or "metric" in case else "cd_demonstrations"
    with ledger.transaction(store,True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS "+table+""" (
            id TEXT PRIMARY KEY,created TEXT NOT NULL,body TEXT NOT NULL)""")
        key=secrets.token_hex(10)
        store._execute(db,"INSERT INTO "+table+" VALUES(?,?,?)",
                       (key,tasks.timestamp(),json.dumps(case,ensure_ascii=False)))
        store._insert_audit(db,tasks.timestamp(),who["login"],"teaching.save","case",[key],"保存示教")
    return dict(id=key)
