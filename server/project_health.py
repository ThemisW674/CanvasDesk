"""Read-only summaries for one development project. Never run a task or contact an adapter."""
from contextlib import closing
import json
import sqlite3
import time

from . import flows, tasks
from .connectors import PREFIX, fingerprint, source_refs
from .db import CanvasStore


def events(directory, pid):
    # Audit is a separate store. Do not expose actors, URLs, payloads or another project's errors.
    try:
        with closing(directory.connect()) as db:
            rows = db.execute("SELECT at,status FROM events WHERE project=? ORDER BY id DESC LIMIT 200",
                              (pid,)).fetchall()
    except sqlite3.Error:
        return None
    return [dict(at=at, status=status) for at, status in rows if status >= 400]


def inspect(db, registered, scheduler):
    now = time.time()
    issues, templates, definitions = [], [], []
    models = dict(db.execute("SELECT id,revision FROM cd_models"))
    sources = db.execute("SELECT COUNT(*) FROM cd_datasources").fetchone()[0]
    adapters = db.execute("""SELECT id,name,version,adapter_kind,source_id,endpoint_url,auth_header,target_namespace,adapter_code
                           FROM cd_connector_adapters""")
    keys = [col[0] for col in adapters.description]
    bindings = {PREFIX + row[0]: fingerprint(CanvasStore._map_adapter_public(dict(zip(keys,row)))) for row in adapters}
    adapter_ids = set(bindings)
    adapters = len(adapter_ids)
    enabled = [dict(id=k, name=name, enabled=True, pack=json.loads(raw))
               for k, name, raw in db.execute("SELECT id,name,pack_json FROM cd_plugins WHERE enabled=1")]
    services = flows.installed_services(enabled).keys() - CanvasStore.disabled_interfaces(db)
    pages = {key: json.loads(raw) for key, raw in db.execute("SELECT id,schema_json FROM cd_pages")}
    code = tasks.blocks(pages, db)
    timers = {key: (json.loads(plan), due) for key, plan, due in
              db.execute("SELECT flow_id,plan,next_at FROM cd_schedules")}
    revisions=dict(db.execute("SELECT id,revision FROM cd_flows"))
    flow_ids = revisions.keys()
    scheduled = 0
    for fid, name, raw in db.execute("SELECT id,name,definition FROM cd_flows ORDER BY name,id"):
        nodes = flows.read_spec(json.loads(raw))["nodes"]
        plan, due = timers.get(fid, ({"kind": "manual"}, 0))
        kind = plan["kind"]
        if kind != "manual" and not plan.get("paused"):
            scheduled += 1
            if (not due and kind!="event") or (due and due < now - 60):
                issues.append(dict(flow=fid, name=name, reason="late"))
        if plan.get("failures",0)>=3:
            issues.append(dict(flow=fid,name=name,reason="paused"))
        definitions.append(dict(id=fid, name=name, kind=kind, paused=bool(plan.get("paused")),
                                steps=len(nodes), nextAt=due))
        for index, node in enumerate(nodes, 1):
            reason = None
            source = node.get("source")
            if node["type"] == "record" and source in models and node.get("revision") != models[source]:
                reason = "revision"
            elif "binding" in node and node["type"] in ("collect","summary"):
                if bindings.get(source)!=node["binding"]:
                    reason = "collection"
            elif node["type"] in ("summary", "record") and source not in models and not (
                    node["type"] == "summary" and source == "ds_projects"):
                reason = "model"
            elif node["type"] == "code" and node.get("action") not in code:
                reason = "code"
            elif node["type"] == "service" and node.get("action") not in services:
                reason = "service"
            if reason:
                issues.append(dict(flow=fid, name=name, step=index, reason=reason))
    for fid,(plan,_) in timers.items():
        if plan["kind"]=="event" and plan["after"] not in flow_ids:
            issues.append(dict(flow=fid,reason="event"))
    if scheduled and (not registered or not scheduler):
        issues.append(dict(reason="scheduler"))
    if timers.keys() - flow_ids:
        issues.append(dict(reason="orphan"))

    for key, page in pages.items():
        name = str(page.get("name") or key)
        if page.get("systemPage"):
            templates.append(dict(page=key, name=name, kind=page["systemPage"]))
        missing = set()
        for edge in page.get("links") or []:
            for step in edge.get("steps") or []:
                action = str(step.get("action",""))
                if action == "insertModel" and step.get("model") not in models:
                    missing.add("model")
                elif action == "insertModel" and step.get("revision") != models[step["model"]]:
                    missing.add("revision")
                if action.startswith("flow:") and action[5:] not in flow_ids:
                    missing.add("flow")
        for block in page["blocks"]:
            cfg = block.get("config") or {}
            for _, source in source_refs(cfg):
                if source.startswith("md_") and source not in models:
                    missing.add("model")
                if source.startswith(PREFIX) and source not in adapter_ids:
                    missing.add("source")
            for control in flows.page_actions(block):
                action = control.get("action")
                if isinstance(action, str) and action.startswith("page:") and action[5:] not in pages:
                    missing.add("page")
                if isinstance(action, str) and action.startswith("flow:"):
                    if action[5:] not in flow_ids:
                        missing.add("flow")
                    elif flows.board_stale(control,revisions[action[5:]]):
                        missing.add("revision")
        issues.extend(dict(page=key, name=name, reason=reason) for reason in sorted(missing))

    active = dict(db.execute("SELECT run_id,heartbeat FROM cd_active"))
    running = {row[0] for row in db.execute("SELECT id FROM cd_runs WHERE state='running'")}
    stale = sum(active.get(rid, 0) < now - tasks.LEASE for rid in running)
    if stale:
        issues.append(dict(reason="heartbeat", count=stale))
    waiting = db.execute("SELECT COUNT(*) FROM cd_runs WHERE state='waiting'").fetchone()[0]
    # Keep the same window as the editor's detail links, without returning step results or inputs.
    history = []
    for rid, fid, created, state, raw in db.execute(
            "SELECT id,flow_id,created,state,payload FROM cd_runs "
            "ORDER BY CASE WHEN state='waiting' THEN 0 ELSE 1 END,created DESC,id DESC LIMIT 100"):
        run = json.loads(raw)
        step = next((s for s in reversed(run.get("steps", [])) if "error" in s), {})
        history.append(dict(id=rid, flow=fid, name=run["spec"]["name"], created=created, state=state,
                            step=step.get("index"), node=step.get("type"), timed=run.get("trigger") == "timer",event=run.get("trigger") == "event",
                            zeroDivision=step.get("fault") == "zero_division"))
    return dict(checkedAt=tasks.timestamp(now), models=len(models), sources=sources, adapters=adapters,
                services=len(services), codes=len(code), templates=templates, flows=definitions,
                scheduled=scheduled, scheduler=scheduler, registered=registered, running=len(running),
                waiting=waiting, history=history, issues=issues)
