"""Runtime-owned schedules and read-only computation for saved page blocks."""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import secrets
import subprocess
import sys
import time

from .db import ROOT_DIR
from .plugins import execute_plugin_action, validate_plugin_python_code

CST = timezone(timedelta(hours=8))
LEASE = 150

# A linked database has one scheduler. No plan, code, clock identity or credentials
# are copied from development into the independently installed application.
def clock_id(store,db):
    if not store.business:
        return "center"
    row=store._fetchone(db,"SELECT instance FROM cd_instance WHERE id=1")
    return row and row["instance"]


def clock_gate(store,db):
    row=store._fetchone(db,"SELECT * FROM cd_clock_gate WHERE id=1")
    if not row:
        return None
    return dict(mine=clock_id(store,db)==row["owner"],revision=row["revision"],
                owner="开发版" if row["owner"]=="center" else "独立应用",busy=row["busy_until"]>time.time())


def take_clock(store,req,actor):
    from .ledger import transaction
    with transaction(store,True) as db:
        ident=clock_id(store,db)
        if (not ident or type(req.get("revision")) is not int or req.get("confirmed") is not True or
                not store._execute(db,"""UPDATE cd_clock_gate SET owner=?,revision=revision+1
                    WHERE id=1 AND owner<>? AND revision=? AND busy_until<=?""",
                    (ident,ident,req["revision"],time.time()))):
            raise ValueError("调度归属已变化或有任务运行中，请刷新确认。")
        store._insert_audit(db,timestamp(),actor,"schedule.owner","clock",[],"接管自动调度")
        return clock_gate(store,db)


def hold_clock(store,db,release=False):
    return store._execute(db,"UPDATE cd_clock_gate SET busy_until=? WHERE id=1 AND owner=?",
                          (0 if release else time.time()+LEASE,clock_id(store,db)))


def initialize(store,db):

    db.execute("""CREATE TABLE IF NOT EXISTS cd_clock_gate (
        id INTEGER PRIMARY KEY,owner TEXT NOT NULL,revision INTEGER NOT NULL,busy_until DOUBLE PRECISION NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS cd_instance (id INTEGER PRIMARY KEY,instance TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS cd_alerts (id TEXT PRIMARY KEY,seen TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS cd_schedules (
        flow_id TEXT PRIMARY KEY, plan TEXT, next_at DOUBLE PRECISION)""")
    db.execute("""CREATE TABLE IF NOT EXISTS cd_active (
        flow_id TEXT PRIMARY KEY, run_id TEXT UNIQUE, heartbeat DOUBLE PRECISION)""")
    db.execute("""CREATE TABLE IF NOT EXISTS cd_events (
        id TEXT PRIMARY KEY,flow_id TEXT NOT NULL,parent TEXT NOT NULL,upstream TEXT NOT NULL,
        batch TEXT NOT NULL,binding TEXT NOT NULL,created DOUBLE PRECISION NOT NULL,
        state TEXT NOT NULL,run_id TEXT NOT NULL,attempt INTEGER NOT NULL,
        UNIQUE(flow_id,upstream))""")
    db.execute("CREATE INDEX IF NOT EXISTS cd_events_queue ON cd_events(flow_id,created)")
    # Import old builder intervals once. Release copies have seconds=0.
    for r in db.execute("""SELECT id,seconds,next_at FROM cd_flows WHERE seconds>0
                          AND id NOT IN (SELECT flow_id FROM cd_schedules)""").fetchall():
        store._execute(db, "INSERT INTO cd_schedules VALUES(?,?,?) ON CONFLICT DO NOTHING", (r["id"],json.dumps(dict(kind="interval",seconds=r["seconds"])),r["next_at"]))


def timestamp(epoch=None):
    return datetime.fromtimestamp(time.time() if epoch is None else epoch,CST).strftime("%Y-%m-%d %H:%M:%S")


def compatible(params,defaults):
    def kind(value):
        return "number" if type(value) in (int,float) else type(value)
    return all(k in defaults and kind(v)==kind(defaults[k]) for k,v in params.items())


def plan(raw):
    if not isinstance(raw,dict):
        raise ValueError("请检查运行计划。")
    kind = raw.get("kind")
    if kind=="event" and re.fullmatch("[0-9a-f]{20}",str(raw.get("after",""))):
        if raw.get("delivery")=="all":
            return dict(kind="event",after=raw["after"],delivery="all")
        return dict(kind="event",after=raw["after"])
    if kind == "manual":
        return dict(kind=kind)
    if kind == "interval" and type(raw.get("seconds")) is int and 60 <= raw["seconds"] <= 31536000:
        return dict(kind=kind,seconds=raw["seconds"])
    if kind in ("daily","weekly") and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",raw.get("at","")):
        if kind == "daily":
            return dict(kind=kind,at=raw["at"])
        if type(raw.get("weekday")) is int and 0 <= raw["weekday"] <= 6:
            return dict(kind=kind,at=raw["at"],weekday=raw["weekday"])
    raise ValueError("请检查北京时间、星期或执行间隔（60 秒至一年）。")


def following(p, now):
    if p["kind"] in ("manual","event") or p.get("paused"):
        return 0
    if p["kind"] == "interval":
        return now + p["seconds"]
    date = datetime.fromtimestamp(now, CST)
    h,m = map(int,p["at"].split(":"))
    target = date.replace(hour=h,minute=m,second=0,microsecond=0)
    weekly = p["kind"] == "weekly"
    if weekly:
        target += timedelta(days=(p["weekday"] - date.weekday()) % 7)
    if target <= date:
        target += timedelta(days=7 if weekly else 1)
    return target.timestamp()


def save(store,db,fid,p):
    first=head(store,db,fid)
    if first and (p.get("delivery")!="all" or p.get("after")!=first["parent"]):
        raise ValueError("还有待处理批次，请先完成或在队列中逐项确认跳过。")
    due=following(p,time.time())
    if first and not p.get("paused") and first["state"]=="pending":
        due=time.time()
    store._execute(db, """INSERT INTO cd_schedules (flow_id,plan,next_at) VALUES (?,?,?)
        ON CONFLICT(flow_id) DO UPDATE SET plan=excluded.plan,next_at=excluded.next_at""",
        (fid,json.dumps(p),due))


def check_event(store, db, fid, plan):
    if plan["kind"]!="event":
        return
    parent=plan["after"]
    if parent==fid or not store._fetchone(db,"SELECT id FROM cd_flows WHERE id=?",(parent,)):
        raise ValueError("请选择另一个已保存的上游流程。")
    # Serialize changes to the dependency graph, including concurrent edits to different rows.
    if store.engine=="postgresql":
        db.execute("LOCK TABLE cd_schedules IN SHARE ROW EXCLUSIVE MODE")
    plans={r["flow_id"]:json.loads(r["plan"]) for r in store._fetchall(db,"SELECT flow_id,plan FROM cd_schedules")}
    seen={fid}
    while True:
        if parent in seen:
            raise ValueError("完成事件会形成循环，请选择其他上游流程。")
        seen.add(parent)
        upstream=plans.get(parent,{})
        if upstream.get("kind")!="event":
            break
        parent=upstream["after"]


def head(store,db,fid):
    return store._fetchone(db,"SELECT * FROM cd_events WHERE flow_id=? ORDER BY created,id LIMIT 1",(fid,))


def notify_done(store, db, fid, rid=None, batch="", binding=""):
    # Only identifiers cross the boundary. No event payload or authority is inherited.
    for row in store._fetchall(db,"SELECT flow_id,plan FROM cd_schedules"):
        p=json.loads(row["plan"])
        if p["kind"]=="event" and p["after"]==fid and not p.get("paused"):
            child=row["flow_id"]
            if p.get("delivery")=="all":
                if not rid:
                    raise ValueError("逐批执行需要上游运行编号。")
                event=secrets.token_hex(12)
                if not store._execute(db,"""INSERT INTO cd_events VALUES(?,?,?,?,?,?,?,'pending','',0)
                        ON CONFLICT(flow_id,upstream) DO NOTHING""",(event,child,fid,rid,batch,binding,time.time())):
                    continue
                if batch:
                    store._execute(db,"INSERT INTO cd_source_holds VALUES(?,?)",(event,batch))
                if head(store,db,child)["id"]!=event:
                    continue
            store._execute(db,"UPDATE cd_schedules SET next_at=? WHERE flow_id=? AND plan=? AND next_at=0",
                           (time.time(),row["flow_id"],row["plan"]))


def claim(store,db,fid,rid):
    event=head(store,db,fid)
    if not event or not store._execute(db,"""UPDATE cd_events SET state='running',run_id=?,attempt=attempt+1
                                             WHERE id=? AND state='pending'""",(rid,event["id"])):
        raise ValueError("当前批次未就绪。")
    return {k:event[k] for k in ("id","upstream","batch","binding")}


def settle(store,db,event,result):
    if result in ("done","skip"):
        store._execute(db,"DELETE FROM cd_source_holds WHERE event_id=?",(event["id"],))
        store._execute(db,"DELETE FROM cd_events WHERE id=?",(event["id"],))
    else:
        state="blocked" if event["attempt"]>=3 and result!="retry" else "pending"
        attempts=0 if result=="retry" else event["attempt"]
        store._execute(db,"UPDATE cd_events SET state=?,attempt=? WHERE id=?",(state,attempts,event["id"]))
    fid=event["flow_id"]
    first=head(store,db,fid)
    timer=store._fetchone(db,"SELECT plan FROM cd_schedules WHERE flow_id=?",(fid,))
    if first and first["state"]=="pending" and timer and not json.loads(timer["plan"]).get("paused"):
        due=time.time()+(60 if result in ("failed","interrupted") else 0)
        store._execute(db,"UPDATE cd_schedules SET next_at=? WHERE flow_id=?",(due,fid))


def finish_event(store,db,rid,result):
    event=store._fetchone(db,"SELECT * FROM cd_events WHERE run_id=? AND state='running'",(rid,))
    if event:
        settle(store,db,event,result)


def resolve(store,req,actor):
    from .ledger import transaction
    with transaction(store,True) as db:
        command=req.get("command")
        item=head(store,db,req.get("flow"))
        if (not item or item["id"]!=req.get("event") or item["attempt"]!=req.get("attempt")
                or item["run_id"]!=req.get("run_id") or item["state"]=="running"
                or command not in ("retry","skip") or command=="retry" and item["state"]!="blocked"):
            raise ValueError("队列状态已变化，请刷新后重试。")
        if not store._execute(db,"UPDATE cd_events SET state='resolving' WHERE id=? AND state=? AND run_id=?",
                              (item["id"],item["state"],item["run_id"])):
            raise ValueError("该批次已在处理中。")
        settle(store,db,item,command)
        store._insert_audit(db,timestamp(),actor,"queue."+command,item["flow_id"],[item["id"],item["batch"]],"手动处理队列")
    return dict(ok=True)


def key(page,block,code):
    return hashlib.sha256(json.dumps([page,block,code]).encode()).hexdigest()


def project_codes(db):
    # The reserved ":" namespace cannot be changed through the general assets API.
    for row in db.execute(
            "SELECT id,name,version,payload_json FROM cd_assets WHERE category='backend_code' ORDER BY updated_at DESC"):
        aid,name,revision,raw=row.values() if isinstance(row,dict) else row
        code=json.loads(raw)["code"]
        yield dict(id=aid, name=name, revision=int(revision), code=code, action=key("backend",aid,code))


def available(store,pages):
    from . import ledger
    with ledger.transaction(store) as db:
        return blocks(pages,db)


def blocks(pages,db=None):
    from .host import server_blocks
    result = {}
    if db is not None:
        for item in project_codes(db):
            result[item["action"]]=(f'项目 / {item["name"]} · v{item["revision"]}',item["code"])
    for page,bid,cfg,code in server_blocks(pages):
        title = next((b.get("title") for b in pages[page]["blocks"] if b.get("id")==bid),None)
        label = str(pages[page].get("name") or page)+" / "+str(title or bid)
        result[key(page,bid,code)] = (label,code)
    return result


def pure(code):
    # Only a small expression-oriented subset may run unattended. No imports,
    # attribute traversal, helpers with side effects, loops or dynamic calls.
    if validate_plugin_python_code(code):
        return False
    tree = ast.parse(code)
    for n in ast.walk(tree):
        if not isinstance(n,(ast.Module,ast.FunctionDef,ast.arguments,ast.arg,ast.Return,ast.Name,
                              ast.Load,ast.Store,ast.Assign,ast.If,ast.IfExp,ast.Compare,ast.cmpop,
                              ast.BinOp,ast.Add,ast.Sub,ast.Mult,ast.Div,ast.FloorDiv,ast.Mod,ast.Dict,
                              ast.Constant,ast.Subscript,ast.UnaryOp,ast.unaryop,ast.BoolOp,ast.boolop,
                              ast.Call,ast.Attribute)):
            return False
        if isinstance(n,ast.Attribute) and n.attr != "get":
            return False
        if isinstance(n,ast.Call) and not (isinstance(n.func,ast.Attribute) or
                isinstance(n.func,ast.Name) and n.func.id in ("min","max","round","abs","int","float","len","str","bool")):
            return False
        if isinstance(n,ast.FunctionDef) and (n.name != "handle" or n.decorator_list):
            return False
    return True


def automatic(nodes, available):
    if len(nodes)==1 and nodes[0]["type"]=="collect":
        return True  # The dispatcher also requires a local collection grant for this exact definition.
    for n in nodes:
        if n["type"] == "code":
            found = available.get(n["action"])
            if not found or not pure(found[1]):
                return False
        elif n["type"] not in ("summary","condition","formula","log","group"):
            return False
    return True


def invoke(code,fields,actor,store):
    if pure(code):
        try:
            args = ["--compute"] if getattr(sys,"frozen",False) else ["-B","-m","server.tasks"]
            proc = subprocess.run([sys.executable,*args],cwd=ROOT_DIR,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                input=json.dumps([code,fields,actor]).encode(),capture_output=True,timeout=10)
        except subprocess.TimeoutExpired:
            raise ValueError("计算超过 10 秒，已终止。")
        if proc.returncode or len(proc.stdout)>1000000:
            raise ValueError("计算进程异常或返回内容过大。")
        result = json.loads(proc.stdout)
    else:
        result = execute_plugin_action(code=code,payload=fields,operator=actor,store=store)
    if not result["ok"]:
        raise ValueError("代码积木执行失败，请检查输入、权限和代码。")
    return result["result"]


def compute():
    if sys.platform.startswith("linux"):
        import resource
        resource.setrlimit(resource.RLIMIT_AS,(256*1024*1024,256*1024*1024))
    source,inputs,operator = json.load(sys.stdin.buffer)
    if not pure(source):
        sys.exit(1)
    output = execute_plugin_action(code=source,payload=inputs,store=None,operator=operator,compute_only=True)
    raw = json.dumps(output)
    if len(raw)>1000000:
        sys.exit(1)
    print(raw)


if __name__ == "__main__":
    compute()
