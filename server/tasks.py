"""Runtime-owned schedules and read-only computation for saved page blocks."""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import subprocess
import sys
import time

from .db import ROOT_DIR
from .plugins import execute_plugin_action, validate_plugin_python_code

CST = timezone(timedelta(hours=8))
LEASE = 150


def initialize(store,db):
    db.execute("""CREATE TABLE IF NOT EXISTS cd_schedules (
        flow_id TEXT PRIMARY KEY, plan TEXT, next_at DOUBLE PRECISION)""")
    db.execute("""CREATE TABLE IF NOT EXISTS cd_active (
        flow_id TEXT PRIMARY KEY, run_id TEXT UNIQUE, heartbeat DOUBLE PRECISION)""")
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
    if p["kind"] == "manual" or p.get("paused"):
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
    store._execute(db, """INSERT INTO cd_schedules (flow_id,plan,next_at) VALUES (?,?,?)
        ON CONFLICT(flow_id) DO UPDATE SET plan=excluded.plan,next_at=excluded.next_at""",
        (fid,json.dumps(p),following(p,time.time())))


def key(page,block,code):
    return hashlib.sha256(json.dumps([page,block,code]).encode()).hexdigest()


def blocks(pages):
    from .host import server_blocks
    result = {}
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
    for n in nodes:
        if n["type"] == "code":
            found = available.get(n["action"])
            if not found or not pure(found[1]):
                return False
        elif n["type"] not in ("summary","condition","formula","log"):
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
