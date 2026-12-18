"""Local stdio MCP adapter. The active editor owns its draft and all decisions."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
OPS = {
    "rename_page": ("title",),
    "rename": ("id", "title"),
    "resize": ("id", "span"),
    "move": ("id", "position"),
    "add_table": ("id", "title", "source"),
    "add_search": ("id", "title", "target"),
    "add_count": ("id", "title", "target"),
    "add_chart": ("id", "title", "target"),
    "connect": ("id", "target"),
}


def tool(name, desc, props=None):
    return dict(name=name, description=desc, inputSchema=dict(type="object",
        properties=props or {}, required=list(props or {}), additionalProperties=False))


TOOLS = [
    tool("canvas_inspect", "Read the currently shared page layout, control types, links and source IDs. No records or code."),
    tool("block_catalog", "Read available CanvasDesk capabilities and supported edit operations before planning changes."),
    tool("canvas_propose", "Propose an atomic batch against canvas_inspect.revision. A person reviews it in CanvasDesk. "
         "Use fresh IDs for add operations. target is a table ID. connect binds a chart, counter or search bar to a table. "
         "move uses one-based positions. No direct saves, code execution or business data access.", {
             "revision": {"type":"string"},
             "changes": {"type":"array","minItems":1,"maxItems":20,"items":{
                 "type":"object","required":["op"],"additionalProperties":False,"properties":{
                     "op":{"type":"string","enum":list(OPS)}, "id":{"type":"string"},
                     "title":{"type":"string","maxLength":80}, "source":{"type":"string"},
                     "target":{"type":"string"}, "position":{"type":"integer","minimum":1},
                     "span":{"type":"integer","minimum":1,"maximum":12}}}}}),
    tool("proposal_status", "Read the latest proposal outcome. Applied means a draft, not a saved page.")
]


def validate(changes):
    if not isinstance(changes, list) or not 1 <= len(changes) <= 20:
        raise ValueError("一次提交 1 到 20 项修改。")
    for c in changes:
        if not isinstance(c, dict) or not isinstance(c.get("op"),str) or c.get("op") not in OPS or set(c) != {"op", *OPS[c["op"]]}:
            raise ValueError("操作或字段无效，请按 block_catalog 的 operations 填写。")
        for k, v in c.items():
            if k in ("position", "span"):
                if type(v) is not int or not 1 <= v <= (12 if k == "span" else 1000):
                    raise ValueError("位置或宽度超出范围。")
            elif k == "title":
                if not isinstance(v, str) or not v.strip() or len(v)>80 or re.search(r"[<>\x00-\x1f]",v):
                    raise ValueError("标题应为 1 至 80 个字符的纯文本。")
            elif not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,79}",v) or v in ("constructor","prototype"):
                raise ValueError("积木和数据源编号无效。")


def public_state(raw):
    # Keep this allowlist independent of the UI serializer. Project data and code stay in the editor.
    def fields(item, names):
        if not isinstance(item,dict):
            raise ValueError("画布结构无效。")
        return {k:item[k] for k in names.split() if isinstance(item.get(k),(str,int,float,bool))}

    def items(item, name):
        value=item.get(name,[])
        if not isinstance(value,list):
            raise ValueError("画布列表无效。")
        return value

    state=fields(raw,"page title revision editing")
    if not all(isinstance(state.get(k),str) and state[k] for k in ("page","revision")):
        raise ValueError("缺少页面或版本。")
    state["sources"]=[i for i in items(raw,"sources") if isinstance(i,str)]
    state["blocks"]=[]
    for block in items(raw,"blocks"):
        entry=fields(block,"id title type span grouped source")
        if "controls" in block:
            entry["controls"]=[fields(x,"id kind") for x in items(block,"controls")]
        state["blocks"].append(entry)
    state["links"]=[fields(x,"from to relation control") for x in items(raw,"links")]
    return state


def block_catalog(store=None):
    services={}
    if store is not None:
        from .action_contracts import catalog
        services={ref:{k:v for k,v in spec.items() if k not in ("example","contract")}
                  for ref,spec in catalog(store).items()}
    path=Path(__file__).resolve().parents[1]/"docs/block-capabilities.json"
    catalog=json.loads(path.read_text("utf-8"))
    native=path.parents[1]/"extensions/registry.json"
    return dict(operations=OPS,services=services,
                optionalLibrary=json.loads(native.read_text("utf-8"))["capabilities"] if native.is_file() else {},
                serviceUsage="optionalLibrary 是可选库说明，浏览器挂载状态待核实。services 仅列出已启用且版本匹配的后端动作。flow 为真可在积木后端服务节点按 inputs 和 outputs 绑定字段名，"
                             "否则在原积木操作。仅可建议配置，不能用画布操作安装、执行或保存流程。",
                blocks={k:v["name"] for k,v in catalog["blocks"].items()},
                examples=[v["title"] for v in catalog["examples"].values() if v["status"]=="ready"])


class AgentBridge:
    def __init__(self, root, port):
        self.root, self.port = root, port
        self.lock = threading.Lock()
        self.sessions = {}

    def path(self, pid):
        return self.root.resolve()/("agent-"+pid+".json")

    def drop(self, pid):
        with self.lock:
            if self.sessions.pop(pid,None):
                self.path(pid).unlink(missing_ok=True)

    def editor(self, pid, actor, action, req):
        with self.lock:
            now = time.monotonic()
            s = self.sessions.get(pid)
            if action == "start":
                if req.get("mode") not in ("read","propose") or req.get("confirmed") is not True:
                    raise ValueError("请先选择授权范围。")
                state = public_state(req.get("state"))
                s = dict(actor=actor,mode=req["mode"],tab=secrets.token_hex(16),key=secrets.token_hex(32),
                         state=state,until=now+1800,seen=now,pending=None,status="idle")
                path = self.path(pid)
                tmp = path.with_suffix("."+secrets.token_hex(6))
                with os.fdopen(os.open(tmp, os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"w") as f:
                    json.dump(dict(pid=pid,port=self.port,key=s["key"]),f)
                tmp.replace(path)
                self.sessions[pid] = s
                args = [] if getattr(sys,"frozen",False) else ["-B",str(Path(__file__).resolve())]
                return dict(tab=s["tab"],config=dict(command=sys.executable,args=args+["--mcp",str(path)]))
            if s and now >= s["until"]:
                del self.sessions[pid]
                self.path(pid).unlink(missing_ok=True)
                s=None
            if not s or req.get("tab") != s["tab"] or actor != s["actor"]:
                raise ValueError("画布授权已结束，请重新连接。")
            if action == "stop":
                del self.sessions[pid]
                self.path(pid).unlink(missing_ok=True)
                return {"ok":True}
            state=public_state(req.get("state"))
            if action not in ("sync","decision") or state["page"] != s["state"]["page"]:
                raise ValueError("当前画布与授权范围不符。")
            pending = s["pending"]
            if action == "decision":
                decision = req.get("decision")
                allowed={"pending":("applied","rejected","conflict"),"applied":("undone","conflict","saved")}
                if not pending or pending["id"] != req.get("id") or decision not in allowed.get(s["status"],()):
                    raise ValueError("提案已失效。")
                if decision=="applied" and state["revision"]!=pending["revision"]:
                    raise ValueError("画布已变化，请重新读取。")
                s["status"] = decision
            elif s["status"]=="pending" and pending["revision"] != state["revision"]:
                s["status"]="conflict"
            s.update(state=state,seen=now)
            return dict(pending=s["pending"] if s["status"]=="pending" else None,status=s["status"])

    def handoff(self, pid, actor, tab, revision):
        with self.lock:
            current=self.sessions.get(pid)
            now=time.monotonic()
            if (not current or current["tab"]!=tab or current["actor"]!=actor
                    or current["until"]<=now or now-current["seen"]>30
                    or current["state"]["revision"]!=revision
                    or current["status"] in ("pending","applied")):
                raise ValueError("请核对画布和授权状态，处理已有提案后重试。")
            return current["mode"]

    def call(self, req, stores=None):
        pid = req.get("pid")
        with self.lock:
            s = self.sessions.get(pid)
            now = time.monotonic()
            if (not s or not secrets.compare_digest(s["key"],str(req.get("key","")))
                    or now >= s["until"] or now-s["seen"] > 30):
                raise ValueError("尚未授权或画布已离线，请在搭建页打开 Agent 接入。")
            name, args = req["name"], req["arguments"]
            if not isinstance(args,dict) or (name!="canvas_propose" and args):
                raise ValueError("工具参数无效。")
            if name == "canvas_inspect":
                return dict(mode=s["mode"],**s["state"])
            if name == "block_catalog":
                return block_catalog(stores.get(pid) if stores else None)
            if name == "canvas_propose":
                if s["mode"] != "propose":
                    raise ValueError("当前授权为只读。")
                if s["status"] in ("pending","applied"):
                    raise ValueError("请先在画布处理上一份提案。")
                if set(args)!={"revision","changes"} or args["revision"] != s["state"]["revision"]:
                    raise ValueError("画布已变化，请重新读取后提交。")
                validate(args["changes"])
                s.update(status="pending",pending=dict(id=secrets.token_hex(8), **args))
            elif name != "proposal_status":
                raise ValueError("未知工具。")
            return dict(status=s["status"],id=(s["pending"] or {}).get("id"))


def call_local(file, params):
    data = json.loads(file.read_text(encoding="utf-8"))
    conn = http.client.HTTPConnection("127.0.0.1",int(data["port"]),timeout=5)
    try:
        payload=dict(pid=data["pid"],key=data["key"],name=params["name"],arguments=params.get("arguments",{}))
        conn.request("POST","/_agent",json.dumps(payload).encode(),{"Content-Type":"application/json"})
        response=conn.getresponse()
        result=json.loads(response.read())
        if response.status!=200:
            raise ValueError(result.get("error","接入失败"))
        return result
    finally:
        conn.close()


def serve(file):
    ready=False
    for line in sys.stdin.buffer:
        reply={"jsonrpc":"2.0","id":None}
        try:
            req=json.loads(line)
            if "id" not in req:
                continue
            reply["id"]=req["id"]
            method=req["method"]
            params=req.get("params") or {}
            if method=="initialize":
                v=params.get("protocolVersion")
                reply["result"]=dict(protocolVersion=v if v in PROTOCOLS else PROTOCOLS[0],
                    capabilities={"tools":{}},serverInfo={"name":"canvasdesk","version":"0.8.0"})
                ready=True
            elif method=="ping":
                reply["result"]={}
            elif not ready:
                reply["error"]=dict(code=-32002,message="Initialize first")
            elif method=="tools/list":
                reply["result"]=dict(tools=TOOLS)
            elif method=="tools/call":
                try:
                    value=call_local(file,params)
                    text=json.dumps(value,ensure_ascii=False)
                    failed=False
                except (OSError,KeyError,ValueError,http.client.HTTPException) as exc:
                    text=str(exc) if type(exc) is ValueError else "请在 CanvasDesk 当前画布重新授权。"
                    failed=True
                reply["result"]=dict(content=[dict(type="text",text=text)],isError=failed)
            else:
                reply["error"]=dict(code=-32601,message="Method not found")
        except (TypeError,ValueError,KeyError,AttributeError):
            reply["error"]=dict(code=-32600,message="Invalid request")
        print(json.dumps(reply),flush=True)


if __name__=="__main__":
    if len(sys.argv)!=3 or sys.argv[1]!="--mcp":
        sys.exit("Usage: agent.py --mcp <session file>")
    serve(Path(sys.argv[2]))
