"""Local operational summaries. No remote requests, payloads, headers or sample values."""
import hashlib
import json
import time

from . import datasets, flows, ledger, tasks


def overview(store,who,pages,owner,alive,version):
    alerts=[]
    def warn(kind,key,name,detail,generation=""):
        marker=hashlib.sha256(json.dumps([kind,key,detail,generation]).encode()).hexdigest()[:24]
        alerts.append(dict(id=marker,kind=kind,key=key,name=name,detail=detail))

    report=flows.diagnostics(store,who,pages,owner,alive)
    sources=datasets.catalog(store)["datasets"]
    with ledger.transaction(store) as db:
        gate=tasks.clock_gate(store,db)
        active=store._fetchall(db,"SELECT flow_id,heartbeat FROM cd_active")
        pending=store._fetchone(db,"SELECT COUNT(*) AS n FROM cd_events")["n"]
        queue=store._fetchall(db,"SELECT * FROM cd_events ORDER BY created,id LIMIT 100")
        waiting=store._fetchone(db,"SELECT COUNT(*) AS n FROM cd_runs WHERE state='waiting'")["n"]
        starts=store._fetchall(db,"SELECT * FROM cd_schedules WHERE next_at>0 ORDER BY next_at")
        seen={a["id"]:a["seen"] for a in store._fetchall(db,"SELECT * FROM cd_alerts")}
        latest={}
        for r in store._fetchall(db,"SELECT id,flow_id,state,created FROM cd_runs ORDER BY created DESC,id DESC LIMIT 500"):
            latest.setdefault(r["flow_id"],r)
    for item in report["flows"]:
        key=item["id"]
        last=latest.get(key,{})
        for problem in item["issues"]:
            warn("flow",key,item["name"],problem,last.get("id"))
        if last.get("state") in ("failed","interrupted"):
            warn("run",last["id"],item["name"],"最近执行失败或中断 · "+last["created"],last["id"])
            alerts[-1]["flow"]=key
    if gate and not gate["mine"] and owner!="preview":
        if starts:
            warn("scheduler","owner","本端自动计划待接管","当前由"+gate["owner"]+"负责共享库调度，手动操作仍可用。",str(gate["revision"]))
        alive=False
    elif starts and not alive and owner!="preview":
        warn("scheduler","clock","自动任务","当前调度进程没有运行")
    for source in sources:
        status=source["status"]
        detail="需配置接入器凭据" if source["needsCredential"] else status.get("warning")
        if detail:
            warn("source",source["source"],source["name"],detail,status.get("checkedAt"))
    for event in queue:
        if event["state"]=="blocked":
            warn("queue",event["id"],"队列暂停","逐批任务多次失败，请核对后重试或跳过。",event["run_id"])
    for item in alerts:
        item["seen"]=seen.get(item["id"],"")
    return dict(checkedAt=report["checkedAt"],owner=owner,version=version,shared=bool(gate or store.business),clock=gate,
                engine=store.engine,alive=alive and owner!="preview",sources=len(sources),flows=len(report["flows"]),
                next=[dict(id=r["flow_id"],at=tasks.timestamp(r["next_at"])) for r in starts[:5]],
                active=len(active),pending=pending,waiting=waiting,queue=queue,
                alerts=alerts,unread=sum(not r["seen"] for r in alerts))


def _stages(ctx,state,checking):
    """Use only real node markers. Skipped steps never count as passed."""
    nodes=ctx["spec"]["nodes"]
    steps=ctx["steps"]
    if datasets.is_collection(nodes):
        report=steps[-1].get("report",{}) if steps else {}
        inspected="invalid" in report
        statuses=["idle"]*3
        if state=="done":
            statuses=["done","done","skipped" if report.get("unchanged") else "done"]
        elif checking or inspected:
            statuses=["done","validating" if checking else state,"idle"]
        else:
            statuses[0]=state
        return list(zip(("fetch","inspect","snapshot"),statuses))
    index=ctx["index"]
    marked={s["index"]-1:"failed" if "error" in s else "done" for s in steps}
    if state=="rejected":
        marked[index-1]=state
    elif state!="done":
        marked[index]=state
    return [(n["type"],marked.get(i,"skipped" if i<index else "idle")) for i,n in enumerate(nodes)]


def task_board(store, who, owner, version, *, cards_only=False, flow_id=None):
    """A single read snapshot. Event ids survive claims, retries and completion."""
    with ledger.transaction(store) as db:
        rights=who["permissions"]
        condition=" AND flow_id=?" if flow_id else ""
        params=(flow_id,) if flow_id else ()
        queue=[]
        if {"admin","audit"}.issubset(rights):
            queue=store._fetchall(db,"SELECT * FROM cd_events WHERE 1=1"+condition+" ORDER BY created,id LIMIT 101",params)
        specs={}
        if queue:
            for row in store._fetchall(db,"SELECT * FROM cd_flows"):
                spec=flows.definition(row)
                if flows.allowed_flow(spec,who):
                    specs[spec["id"]]=spec["name"]
        # A long history must not hide a running job or an older approval.
        if "audit" not in rights:
            condition+=" AND (actor=? OR state='waiting')" if "approve" in rights else " AND actor=?"
            params+=(who["login"],)
        active=store._fetchall(db,"SELECT * FROM cd_runs WHERE state IN ('running','waiting')"+condition+" ORDER BY state,created,id LIMIT 101",params)
        recent=store._fetchall(db,"SELECT * FROM cd_runs WHERE state NOT IN ('running','waiting')"+condition+" ORDER BY created DESC,id DESC LIMIT 101",params)
    cards={}
    first=set()
    for e in queue[:100]:
        fid=e["flow_id"]
        if fid not in specs or e["parent"] not in specs:
            continue
        item=dict(key=e["id"],flowId=fid,name=specs[fid],state=e["state"],trigger="event",
                  batch=e["batch"],created=tasks.timestamp(e["created"]),upstream=specs[e["parent"]],
                  attempt=e["attempt"],run=e["run_id"],head=fid not in first,
                  timeline=[dict(phase="queue",state="waiting",begin=e["created"],attempt=1)] if not e["attempt"] else [])
        cards[e["id"]]=item
        first.add(fid)
    # Runs from different attempts may have the same second-resolution created time.
    runs=[(row,json.loads(row["payload"])) for row in active[:100]+recent[:100]]
    for row,ctx in sorted(runs,key=lambda pair:pair[1].get("started",0),reverse=True):
        spec=flows.read_spec(ctx["spec"])
        if not flows.allowed_flow(spec,who):
            continue
        rid=row["id"]
        event=ctx.get("event",{})
        key=event.get("id") or rid
        queued=cards.get(key)
        if queued and queued["run"]!=rid:
            continue
        state=row["state"]
        steps=ctx["steps"]
        last=steps[-1] if steps else {}
        nodes=spec["nodes"]
        index=ctx["index"]
        if not queued:
            queued=dict(key=key,run=rid,flowId=row["flow_id"],state=state,created=row["created"],
                        trigger=ctx.get("trigger","manual"),attempt=ctx["attempt"],batch=event.get("batch",""))
            cards[key]=queued
        checking=state=="running" and rid in datasets.validating
        queued.update(name=spec["name"],revision=spec["revision"],stages=_stages(ctx,state,checking),
                      node=nodes[index]["type"] if index<len(nodes) else "",duration=ctx.get("duration"),
                      review=owner!="preview" and state=="waiting" and "approve" in who["permissions"] and
                             (not who["team"] or row["actor"]!=who["login"]))
        if not cards_only:
            queued["timeline"]=flows.run_timeline(ctx,state,rid)
        if checking:
            queued["state"]="validating"
        report=last.get("report")
        if report and state!="running":
            queued.update(batch=last.get("batch",""),fetched=report["fetched"],count=report.get("count"),
                          day=report.get("day",""),unchanged=bool(report.get("unchanged")),
                          issues=len(report["issues"]),reason=report["issues"][0][:160] if report["issues"] and "invalid" in report else "")
    items=list(cards.values())
    if cards_only:
        # Pages never receive payloads, queue actions, actor names or raw collection reports.
        keys={"key","flowId","name","state","trigger","created","attempt","revision","stages","review","node","duration"}
        items=[{k:v for k,v in item.items() if k in keys} for item in items]
    return dict(cards=items,owner=owner,version=version,checkedAt=tasks.timestamp(),
                limited=any(len(group)>100 for group in (queue,active,recent)))


def acknowledge(store,report,req,actor):
    key=req.get("id")
    if req.get("confirmed") is not True or not any(a["id"]==key and not a["seen"] for a in report["alerts"]):
        raise ValueError("告警已变化，请刷新。")
    with ledger.transaction(store,True) as db:
        if not store._execute(db,"INSERT INTO cd_alerts VALUES(?,?) ON CONFLICT DO NOTHING",(key,tasks.timestamp())):
            raise ValueError("此告警已确认。")
        store._insert_audit(db,tasks.timestamp(),actor,"alert.seen","/flows/overview",[key],"已知悉，不改变运行状态")
        db.execute("DELETE FROM cd_alerts WHERE id NOT IN (SELECT id FROM cd_alerts ORDER BY seen DESC LIMIT 1000)")
    return dict(ok=True)
