"""Editor-only project reasoning. Graph and test data stay local unless the user selects anonymized analysis."""
from collections import Counter, deque
import json
import re

from . import acceptance, ai_gateway, backend_studio, contracts, datasets, ledger, model_client, site_plan, source_docs
from .version_notes import mark

ADMIN=("tasks","runs","sources","interfaces","audit")
FIXES={
    "source":"在数据源管理中心核对登记的接口和字段映射，先试取。",
    "quality":"保留上一批有效数据。核对业务日期、空值覆盖率和有效范围，试取后再决定是否补采。",
    "flow":"重新选择有效的流程，检查入口和所需参数。",
    "page":"核对跳转页面是否已移除，重新选择目标及筛选列。",
    "column":"检查源字段是否已隐藏或改名，重新选择聚合列。",
    "revision":"核对新旧表结构与写入映射，再保存新版本。",
    "model":"检查数据源绑定的模型，先恢复模型或选择替代数据。",
    "code":"复核积木版本和输入输出，再重新绑定。",
    "service":"检查服务是否已启用、版本和授权是否一致。",
    "input":"在报错步骤之前补齐输入字段，检查拼写。",
    "zero":"核对分母。若允许跳过，可在原公式前加入非零判断，分别模拟零值与正常值。",
    "failed":"对照失败步骤与前一步输出。先确认有无已完成的写入或外发，避免重复操作。",
    "interrupted":"运行曾中断，先核对最后成功步骤和外部结果，再选择是否重试。",
}


def inspect(store,who):
    report=backend_studio.inspect_project(store,who)
    nodes={}
    edges=[]
    def node(kind,key,title,rev=0):
        uid=kind+":"+key
        nodes[uid]=dict(id=uid,kind=kind,key=key,title=title,revision=rev)
        return uid

    def edge(a,b,label):
        if a and b and a!=b:
            edges.append(dict(source=a,target=b,label=label))

    pages={k:node("page",k,v,report["versions"].get(k)) for k,v in report["pages"].items()}
    sources={k:node("source",k,v) for k,v in {**report["sources"],**report["adapters"]}.items() if not k.startswith("md_")}
    for m in ledger.models(store):
        sources[m["id"]]=node("model",m["id"],m["name"],m["revision"])
    for code in report["codes"]+report["pageCodes"]:
        sources[code["action"]]=node("code",code["action"],code["name"],code.get("version",1))
    with ledger.transaction(store) as db:
        jobs={f["id"]:node("flow",f["id"],f["name"],f["revision"])
              for f in store._fetchall(db,"SELECT id,name,revision FROM cd_flows")}
    items=contracts.inventory(store)
    for item in items:
        sources[item["id"]]=node(item["kind"],item["id"],item["name"],item["revision"])
    def source(key):
        if key not in sources:
            sources[key]=node("external",key,key)
        return sources[key]
    for item in items:
        for k in ("parent","detail","source"):
            if item.get(k):
                edge(source(item[k]),source(item["id"]),{"parent":"主表","detail":"明细","source":"提供查询"}[k])
    for link in report["links"]:
        key=link["key"]
        owner=pages.get(link.get("page")) or jobs.get(link.get("flow"))
        item=pages.get(key) if link["kind"]=="跨页" else jobs.get(key) or source(key)
        if link.get("write"):
            edge(owner,item,"写入")
        else:
            edge(item,owner,link["kind"])
    seen=set()
    links=[]
    for e in edges:
        token=tuple(e.values())
        if token not in seen:
            links.append(e)
            seen.add(token)
    issues=[]
    for p in report["problems"]:
        # Drop raw exceptions, payloads, code and caller-provided field values.
        reason=p["reason"] if p["reason"] in FIXES else "failed"
        current=not p.get("run") or p.get("revision")==report["flowVersions"].get(p.get("flow"))
        issues.append(dict(reason=reason,step=p.get("step"),run=p.get("run"),current=current,
                           node=jobs.get(p.get("flow")) or pages.get(p.get("page")),fix=FIXES[reason]))
    for ds in datasets.catalog(store)["datasets"]:
        if ds["status"].get("warning"):
            issues.append(dict(reason="quality",current=True,node=source(ds["source"]),fix=FIXES["quality"]))
    records=list(nodes.values())
    return dict(nodes=records,edges=links,issues=issues,counts=dict(Counter(v["kind"] for v in records)),
                stamp=mark([records,links,issues]))


def impact(graph,focus):
    names={n["id"]:n["title"] for n in graph["nodes"]}
    if focus not in names:
        raise ValueError("要检查的项目对象已变化，请刷新。")
    def visit(forward):
        by={}
        for e in graph["edges"]:
            a,b=e["source"],e["target"]
            if not forward:
                a,b=b,a
            by.setdefault(a,[]).append((b,e["label"]))
        queue=deque([(focus,0)])
        seen={focus}
        result=[]
        while queue:
            key,distance=queue.popleft()
            for other,label in by.get(key,[]):
                if other in seen:
                    continue
                seen.add(other)
                queue.append((other,distance+1))
                result.append(dict(id=other,via=key,label=label,distance=distance+1))
        return result
    return dict(focus=focus,upstream=visit(False),affected=visit(True))


def anonymous(graph,focus):
    # Short stable aliases permit a model to discuss a path without learning any identifiers or titles.
    ids={n["id"]:"N"+str(i+1) for i,n in enumerate(graph["nodes"])}
    return dict(focus=ids[focus],nodes=[[ids[n["id"]],n["kind"]] for n in graph["nodes"]],
                edges=[[ids[e["source"]],ids[e["target"]],e["label"]] for e in graph["edges"]],
                issues=[[ids.get(p["node"]),p["reason"],p.get("step"),p["current"]] for p in graph["issues"][:40]])


def explain(store,req,graph):
    facts=anonymous(graph,req["focus"])
    content=json.dumps(facts,ensure_ascii=False)
    if len(content)>32000:
        raise ValueError("依赖图较大，请先在本机查看影响范围。")
    messages=[dict(role="system",content="你是项目诊断助手。输入是匿名依赖图，边从依赖指向使用方。以 N 编号说明指定对象的作用、改动影响、首个异常步骤、核查与修复建议、验收顺序。历史异常不等于当前故障。用简短中文，不给脚本、命令、链接，不建议自动重试。"),
              dict(role="user",content=content)]
    provider=req.get("provider")
    return model_client.reply(store,provider,messages,**model_client.model_options(req,provider))[:3500]


def tests(fields,recipe=None):
    shape=[{k:f[k] for k in ("key","type","required")} for f in fields]
    probes=[]
    for f in shape:
        kind={"date":"year","text":"filter","number":"search"}.get(f["type"])
        if kind and not any(p["kind"]==kind for p in probes):
            probes.append(dict(field=f["key"],kind=kind))
    result=acceptance.exercise(dict(kind="model",fields=shape,probes=probes,write=True),summary=recipe)
    cases=[dict(name="分页与清空筛选",ok=len(result["page"]["ids"])==2 and result["cleared"]["total"]==6),
           dict(name="无匹配时空表",ok=result["empty"]["total"]==0),
           dict(name="增改删、输入校验与版本冲突",ok=result["write"]=="passed")]
    for case,r in zip(probes,result["results"]):
        qty=r.get("batch",{}).get("total",0)
        expected={"filter":2,"year":4,"search":1}[case["kind"]]
        label={"filter":"分组筛选","year":"按年查看","search":"按值搜索"}[case["kind"]]
        cases.append(dict(name=label+" · "+case["field"],ok=qty==expected,actual=qty,expected=expected))
    for node in recipe or ():
        if node["type"]=="summary":
            field=node["column"]
            expected=sum(row[field] for row in result["rows"]) if field else len(result["rows"])
            actual=result["computed"].get(node["key"])
            cases.append(dict(name="流程统计 · "+node["key"],ok=expected==actual,expected=expected,actual=actual))
    return dict(fields=fields,rows=[{f["key"]:r[f["key"]] for f in shape} for r in result["rows"]],cases=cases)


def validate(raw):
    if not isinstance(raw,dict) or set(raw)!={"name","fields","group","metric","review","admin"}:
        raise ValueError("方案只能指定名称、字段、分组、数值、复核和管理页。")
    if (not isinstance(raw["fields"],list) or not 2<=len(raw["fields"])<=16 or
            any(not isinstance(f,dict) or set(f)!={"key","label","type","required"} or
                not isinstance(f["key"],str) or not isinstance(f["type"],str) or
                type(f["required"]) is not bool or not site_plan.text(f["label"],40) for f in raw["fields"])):
        raise ValueError("请提供 2 到 16 个规范字段。")
    name,fields=ledger.model_schema(dict(name=site_plan.text(raw["name"],28),fields=raw["fields"]))
    group=raw["group"]
    metric=raw["metric"]
    kinds={f["key"]:f["type"] for f in fields}
    admin=raw["admin"]
    if (not isinstance(group,str) or kinds.get(group)!="text" or not isinstance(metric,str) or
            metric and kinds.get(metric)!="number" or type(raw["review"]) is not bool or
            not isinstance(admin,list) or not 1<=len(admin)<=len(ADMIN) or
            any(k not in ADMIN for k in admin) or len(set(admin))!=len(admin)):
        raise ValueError("请检查分组、统计字段及管理模板。")
    return dict(raw,name=name,fields=fields)


def blueprint(store,req,guide):
    prompt=model_client.prompt_text(req)
    if source_docs.sensitive(prompt) or re.search(r"://|[<>]",prompt):
        raise ValueError("只描述用途和字段，请移除网址、凭据、标记与业务记录。")
    provider=req.get("provider")
    hint=dict(name="服务订单",fields=[dict(key=k,label=v,type=t,required=i<2) for i,(k,v,t) in enumerate([
        ("title","项目名称","text"),("customer","客户","text"),("amount","金额","number"),("day","交付日","date")])],
        group="customer",metric="amount",review=True,admin=["tasks","runs","audit"])
    if "pattern" in req:
        hint=pattern_hint(req["pattern"])
    if provider=="local":
        hint["name"]=site_plan.text(prompt,28)
        raw=hint
    else:
        system=("只返回一份 JSON，按用户需求设计一个可复用的空表、分组统计、手动流程与后台。格式示例 "+
                json.dumps(hint,ensure_ascii=False)+"。2 至 16 列，键用英文小写下划线，类型 text、date、number 或 boolean。"
                "group 必须为文本字段键，metric 为数值字段键或空字符串，review 为布尔。admin 只能从 tasks、runs、audit、sources、interfaces 选 1 至 5 项。"
                "不输出代码、行数据、真实身份、地址、权限或计划。仅用项目内置布局。"+ai_gateway.design_guide(guide)["instructions"])
        messages=[dict(role="system",content=system),dict(role="user",content=prompt)]
        result=model_client.reply(store,provider,messages,**model_client.model_options(req,provider))
        try:
            raw=json.loads(ai_gateway._strip_code_fence(result))
        except (ValueError,RecursionError):
            raise ValueError("未返回结构化方案，请调整描述。") from None
    plan=with_recipe(validate(raw))
    return dict(plan=plan,tests=tests(plan["fields"],plan["recipe"]))


def with_recipe(plan):
    recipe=[dict(type="summary",column="",key="记录数")]
    if plan["metric"]:
        recipe.append(dict(type="summary",column=plan["metric"],key="合计"))
    if plan["review"]:
        recipe.append(dict(type="approval"))
    recipe.append(dict(type="log"))
    return dict(plan,recipe=recipe)


def reviewed_bundle(raw,site,key):
    """Carry only fields already in the proposal and the limited follow-up recipe."""
    plan=validate(raw)
    if site.get("models")!=[dict(alias="main",name=plan["name"],fields=plan["fields"])]:
        raise ValueError("方案和待审核空表不一致。")
    pages=[p["id"] for p in site["pages"] if p.get("ledger",{}).get("source")=="main"]
    if len(pages)!=1:
        raise ValueError("请在工作台核对目标页。")
    return dict(id=key,page=pages[0],plan=plan)


def saved_bundle(store,db,actor,doc,results):
    """Called within save_site so closing the window cannot lose the next step."""
    bundle=doc["bundle"]
    page=results[bundle["page"]]
    model=next(b["config"]["dataSourceId"] for b in page["schema"]["blocks"] if b["type"]=="fin-grid")
    save_note(store,db,actor,bundle["id"],"flow",dict(page=bundle["page"],version=page["version"],
        model=model,plan=bundle["plan"]))


def save_note(store,db,actor,key,stage,payload):
    from .db import utc_now_iso
    db.execute("""CREATE TABLE IF NOT EXISTS cd_design_notes (
        id TEXT PRIMARY KEY, actor TEXT NOT NULL, created TEXT NOT NULL, stage TEXT NOT NULL, payload TEXT NOT NULL)""")
    store._execute(db,"INSERT INTO cd_design_notes VALUES (?,?,?,?,?)",
                   (key,actor,utc_now_iso(),stage,json.dumps(payload,ensure_ascii=False)))


def notes_ready(store,db):
    return bool(store._fetchone(db,"SELECT name FROM sqlite_master WHERE type='table' AND name='cd_design_notes'"
        if store.engine=="sqlite" else "SELECT to_regclass('cd_design_notes') WHERE to_regclass('cd_design_notes') IS NOT NULL"))


def current_bundle(store,db,payload):
    if not store._fetchone(db,"SELECT id FROM cd_pages WHERE id=? AND version=?",(payload["page"],payload["version"])):
        return False
    if not store._fetchone(db,"SELECT id FROM cd_models WHERE id=? AND revision=1",(payload["model"],)):
        return False
    return not payload.get("flow") or bool(store._fetchone(db,"SELECT id FROM cd_flows WHERE id=? AND revision=1",(payload["flow"],)))


def step_bundle(store,db,actor,key,stage,flow=None):
    if not isinstance(key,str) or stage not in ("flow","admin") or not notes_ready(store,db):
        raise ValueError("请选择未完成的步骤。")
    args=(key,actor,stage)
    row=store._fetchone(db,"SELECT payload FROM cd_design_notes WHERE id=? AND actor=? AND stage=?",args)
    if not row:
        raise ValueError("该步骤已处理，请重新打开项目助手。")
    payload=json.loads(row["payload"])
    if not current_bundle(store,db,payload):
        raise ValueError("页面、模型或流程版本已变更，请重新核对。")
    if flow:
        payload["flow"]=flow
    if not store._execute(db,"UPDATE cd_design_notes SET stage=?,payload=? WHERE id=? AND actor=? AND stage=?",
                          ("admin" if stage=="flow" else "done",json.dumps(payload,ensure_ascii=False),*args)):
        raise ValueError("步骤已更新，请刷新后再试。")


def anonymous_plan(plan):
    # No names, labels, keys, values, model IDs or code can leave the original project.
    fields=plan["fields"]
    def index(key):
        return next((i for i,f in enumerate(fields) if f["key"]==key),-1)
    return dict(format="canvasdesk-pattern-v1",columns=[[f["type"],f["required"]] for f in fields],
        group=index(plan["group"]),metric=index(plan["metric"]),review=plan["review"],admin=plan["admin"])


def pattern_hint(raw):
    try:
        if not isinstance(raw,dict) or set(raw)!={"format","columns","group","metric","review","admin"} or raw["format"]!="canvasdesk-pattern-v1":
            raise ValueError()
        cols=raw["columns"]
        if (not isinstance(cols,list) or not 2<=len(cols)<=16 or type(raw["group"]) is not int or not 0<=raw["group"]<len(cols)
                or type(raw["metric"]) is not int or not -1<=raw["metric"]<len(cols)):
            raise ValueError()
        def key(i):
            return f"field_{i+1}" if i>=0 else ""
        names={"text":"文本","date":"日期","number":"数值","boolean":"开关"}
        fields=[dict(key=key(i),label=names[t]+str(i+1),type=t,required=r) for i,(t,r) in enumerate(cols)]
        return validate(dict(name="示例台账",fields=fields,group=key(raw["group"]),metric=key(raw["metric"]),
                             review=raw["review"],admin=raw["admin"]))
    except (KeyError,TypeError,ValueError):
        raise ValueError("请选择有效的脱敏经验文件。") from None


def design_notes(store,actor,action,req):
    with ledger.transaction(store,action!="notes") as db:
        if action=="notes":
            notes=[]
            if notes_ready(store,db):
                for row in store._fetchall(db,"SELECT id,stage,created,payload FROM cd_design_notes WHERE actor=? ORDER BY created DESC",(actor,)):
                    payload=json.loads(row.pop("payload"))
                    if row["stage"]!="pattern":
                        row["stale"]=not current_bundle(store,db,payload)
                        payload["plan"]=with_recipe(payload["plan"])
                    notes.append(dict(row,**payload))
            return dict(notes=notes)
        key=req.get("id")
        if action=="skip":
            step_bundle(store,db,actor,key,req.get("stage"))
        elif action=="remove":
            if not isinstance(key,str) or not notes_ready(store,db) or not store._execute(db,
                    "DELETE FROM cd_design_notes WHERE id=? AND actor=? AND stage=?",(key,actor,site_plan.text(req.get("stage"),12))):
                raise ValueError("记录已更新，请刷新后再试。")
        elif action=="pattern":
            import secrets
            if "pattern" in req:
                pattern=anonymous_plan(pattern_hint(req["pattern"]))
            else:
                row=notes_ready(store,db) and isinstance(key,str) and store._fetchone(db,
                    "SELECT payload FROM cd_design_notes WHERE id=? AND actor=? AND stage='done'",(key,actor))
                if not row:
                    raise ValueError("请先完成方案审核。")
                pattern=anonymous_plan(json.loads(row["payload"])["plan"])
            save_note(store,db,actor,secrets.token_hex(16),"pattern",dict(name=site_plan.text(req.get("name"),32),pattern=pattern))
        return dict(ok=True)


def edit_movie(store,req):
    # No attachments, keystrokes, URLs, coordinates or labels cross this boundary.
    segments=req.get("segments")
    limits={"duration":5000,"actions":255,"changes":255}
    if (set(req)-{"provider","cliModel","confirmed","segments","shots"} or
        not isinstance(req.get("provider"),str) or req["provider"] not in ("cli","api") or
        not isinstance(segments,list) or not 1<=len(segments)<=48 or
        any(not isinstance(s,dict) or set(s)!=set(limits) or
            any(type(s[k]) is not int or not 0<=s[k]<=n for k,n in limits.items())
            or not s["duration"] for s in segments)):
        raise ValueError("只允许提交片段时长、操作次数和画面变化次数。")
    summary=segments
    prompt=("你是演示剪辑师。按时间顺序收到片段时长（毫秒）、操作次数和画面变化次数。"
            "只返回 JSON，cut 和 fast 数组只填从 1 开始的整数片段序号。"
            "仅删冗余的静止等待，首尾或有操作的段落不可删。冗长过渡可二倍速，保留操作和阅读时间。不确定时保留。")
    shots=req.get("shots")
    if "shots" in req:
        if (not isinstance(shots,list) or len(shots)>120 or
            any(not isinstance(s,dict) or set(s)!={"kind","taps"} or
                s["kind"] not in ("click","drag","input","scroll") or
                type(s["taps"]) is not int or not 1<=s["taps"]<=255 for s in shots)):
            raise ValueError("镜头仅允许提交操作类型和次数。")
        summary=dict(segments=segments,shots=shots)
        prompt+=("有操作的片段也不可加速。另返回 captions 数组，按 shots 顺序每个镜头给一条不超过二十四字的中文操作说明。"
                 "只描述操作类型和次数，不猜测内容、对象或结果，不确定时填空字符串。")
    messages=[dict(role="system",content=prompt),
              dict(role="user",content=json.dumps(summary,separators=(",",":")))]
    text=model_client.reply(store,req["provider"],messages,**model_client.model_options(req,req["provider"]))
    try:
        result=json.loads(ai_gateway._strip_code_fence(text))
        if not isinstance(result,dict):
            raise ValueError
        captions=result.pop("captions",[""]*len(shots)) if shots is not None else []
        if (set(result)!={"cut","fast"} or
            not isinstance(captions,list) or len(captions)!=len(shots or []) or
            any(not isinstance(items,list) or len(items)>len(segments) or
                any(type(i) is not int or not 1<=i<=len(segments) for i in items) for items in result.values())):
            raise ValueError
    except (TypeError,ValueError,RecursionError):
        raise ValueError("未收到有效的剪辑建议，原片已保留。") from None
    cuts={i for i in result["cut"] if 1<i<len(segments) and not segments[i-1]["actions"]}
    fast=set(result["fast"])-cuts
    if shots is None:
        return dict(cut=sorted(cuts),fast=sorted(fast))
    return dict(cut=sorted(cuts),fast=sorted(i for i in fast if not segments[i-1]["actions"]),
                captions=[s if isinstance(s,str) and re.fullmatch(r"[\u4e00-\u9fff，。、！？ ]{1,24}",s)
                          and not re.search("密码|口令|账号|密钥|令牌|验证码|身份证|银行卡|链接|网址|脚本",s)
                          else "" for s in captions])


def route(store,who,action,method,req,guide):
    if action=="map" and method=="GET":
        return inspect(store,who)
    if action=="notes" and method=="GET":
        return design_notes(store,who["login"],action,{})
    if method!="POST" or not isinstance(req,dict) or req.get("confirmed") is not True:
        raise ValueError("请核对当前项目和操作范围。")
    if action in ("skip","remove","pattern"):
        return design_notes(store,who["login"],action,req)
    if action=="movie":
        return edit_movie(store,req)
    if action=="blueprint":
        return blueprint(store,req,guide)
    graph=inspect(store,who)
    if req.get("stamp")!=graph["stamp"]:
        raise ValueError("项目结构或异常记录已有变化，请刷新后再检查。")
    focus=req.get("focus")
    if not isinstance(focus,str):
        raise ValueError("请先选择一个项目对象。")
    if action=="impact":
        return dict(impact(graph,focus),facts=anonymous(graph,focus))
    if action=="explain" and focus in {n["id"] for n in graph["nodes"]}:
        return dict(advice=explain(store,req,graph))
    if action=="test":
        model=next((m for m in ledger.models(store) if "model:"+m["id"]==focus),None)
        if model:
            return tests(model["fields"])
    raise ValueError("请核对操作类型和可用模型。")
