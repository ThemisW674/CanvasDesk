"""Logical model migrations. Never drop a business table or rewrite historical rows."""
import hashlib
import json
import re
from pathlib import Path
from . import ledger
from .db import utc_now_iso


def compare(old,fields):
    before={f["key"]:f for f in json.loads(old["fields"])}
    after={f["key"]:f for f in fields}
    added=[k for k in after if k not in before]
    changed=[k for k in after if k in before and (before[k]["type"]!=after[k]["type"] or
                                                  before[k]["required"]!=after[k]["required"])]
    return dict(added=added,hidden=[k for k in before if k not in after],
                renamed=[k for k in after if k in before and before[k]["label"]!=after[k]["label"]],
                reordered=list(before)!=[k for k in after if k in before],
                incompatible=changed+[k for k in added if after[k]["required"]])


def review(store,req,actor,apply=False):
    mid=req.get("id")
    with ledger.transaction(store,apply) as db:
        old=store._fetchone(db,"SELECT * FROM cd_models WHERE id=?",(mid,))
        if not old or old["revision"]!=req.get("revision"):
            raise ValueError("表结构已变化，请刷新。")
        revisions=store._fetchall(db,"SELECT revision,name,created FROM cd_model_revisions WHERE model=? ORDER BY revision DESC",(mid,))
        if not req.get("target") and not req.get("fields"):
            if apply:
                raise ValueError("请选择恢复版本。")
            return dict(history=revisions)
        if req.get("target"):
            target=store._fetchone(db,"SELECT name,fields FROM cd_model_revisions WHERE model=? AND revision=?",(mid,req["target"]))
            if not target:
                raise ValueError("历史版本不存在。")
            name=target["name"]
            fields=json.loads(target["fields"])
        else:
            if apply:
                raise ValueError("请从字段编辑器保存变更。")
            name,fields=ledger.model_schema(req)
        diff=compare(old,fields)
        if diff["incompatible"] or (diff["hidden"] and not req.get("target")):
            raise ValueError("不能改变原字段类型、必填性或直接移除字段。")
        users=[]
        hidden=set(diff["hidden"])
        blocked=[]
        for page in store._fetchall(db,"SELECT id,name,schema_json FROM cd_pages"):
            if mid in page["schema_json"]:
                users.append("页面 · "+page["name"])
        for flow in store._fetchall(db,"SELECT name,definition FROM cd_flows"):
            if mid in flow["definition"]:
                users.append("流程 · "+flow["name"])
                for n in json.loads(flow["definition"])["nodes"]:
                    if n.get("source")==mid and (n.get("column") in hidden or hidden.intersection(n.get("inputs",{}))):
                        blocked.append(flow["name"])
        for row in store._fetchall(db,"SELECT name,spec FROM cd_contracts"):
            item=json.loads(row["spec"])
            for side,prefix in (("parent","p_"),("detail","d_"),("source","")):
                if item.get(side)!=mid:
                    continue
                users.append("关联或接口 · "+row["name"])
                if item.get(side+"Key") in hidden or any(prefix+k in item["columns"] for k in hidden):
                    blocked.append(row["name"])
        count=store._fetchone(db,"SELECT COUNT(*) AS n FROM cd_model_rows WHERE model=?",(mid,))["n"]
        report=dict(diff,rows=count,references=users,blockers=blocked,name=name,revision=old["revision"])
        if not apply:
            return report
        if blocked or req.get("confirmed") is not True:
            raise ValueError("请先处理字段依赖并确认恢复。")
        ledger.remember(store,db,old)
        if not store._execute(db,"UPDATE cd_models SET name=?,fields=?,revision=revision+1 WHERE id=? AND revision=?",
                              (name,json.dumps(fields,ensure_ascii=False),mid,old["revision"])):
            raise ValueError("表结构已变化，请刷新。")
        store._insert_audit(db,utc_now_iso(),actor,"model.rollback",mid,[mid],"恢复字段版本 "+str(req["target"]))
        return dict(id=mid,revision=old["revision"]+1)


def fingerprint(release):
    frozen={k:release.get(k) for k in ("id","version","mode","pages","application","config","connectors","system","protected")}
    return hashlib.sha256(json.dumps(frozen,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def upgrade(store,db,release,old,*,events=True):
    changes=[]
    blockers=[]
    current={v["id"]:v for v in store._fetchall(db,"SELECT * FROM cd_models")}
    target={v["id"]:v for v in release["config"]["cd_models"]}
    for key,model in target.items():
        if key not in current:
            changes.append(dict(name=model["name"],new=True))
        else:
            diff=compare(current[key],json.loads(model["fields"]))
            if diff["incompatible"]:
                blockers.append(model["name"]+" 的类型或必填规则不兼容")
            if any(diff.values()) or current[key]["revision"]!=model["revision"]:
                changes.append(dict(diff,name=model["name"]))
    for key in current.keys()-target.keys():
        if store._fetchone(db,"SELECT 1 FROM cd_model_rows WHERE model=? LIMIT 1",(key,)):
            blockers.append(current[key]["name"]+" 仍含业务记录，不能移除")
        else:
            changes.append(dict(name=current[key]["name"],removed=True))
    if old and old["project"]!=release["id"]:
        blockers.append("不是同一项目")
    if old and (store._fetchone(db,"SELECT 1 FROM cd_active LIMIT 1") or
                events and store._fetchone(db,"SELECT 1 FROM cd_events LIMIT 1")):
        blockers.append("运行中或排队中的批次尚未处理")
    return dict(current=old and old["version"],target=release["version"],models=changes,blockers=blockers)


def check_storage(root,release):
    pg=release["mode"]=="link" and release["engine"]=="postgresql"
    present=(root/"application.db").exists() if pg else (root/"runtime-schema").exists()
    if present:
        raise RuntimeError("此目录已有其他类型的运行库。请核对项目版本或另选数据目录。")


def preview(root,release):
    """Do not open a normal store here. Its bootstrap is allowed to change schemas."""
    import os
    import sqlite3
    from contextlib import closing
    from .db import CanvasStore
    check_storage(root,release)
    if release["mode"]=="link" and release["engine"]=="postgresql":
        import psycopg
        from psycopg.rows import dict_row
        marker=root/"runtime-schema"
        namespace=marker.read_text().strip()
        if not re.fullmatch("cd_[0-9a-f]{24}",namespace) or namespace=="cd_"+release["id"]:
            raise ValueError("请核对控制模式。")
        db=psycopg.connect(os.environ["CANVASDESK_ORIGINAL_DATABASE"],row_factory=dict_row,
              options="-cdefault_transaction_read_only=on -csearch_path="+namespace,connect_timeout=5)
        engine="postgresql"
    else:
        db=sqlite3.connect((root/"application.db").absolute().as_uri()+"?mode=ro",uri=True)
        db.row_factory=sqlite3.Row
        engine="sqlite"
    with closing(db):
        store=CanvasStore.__new__(CanvasStore)
        store.engine=engine
        if release["mode"]=="link":
            pid=release["id"]
            if not re.fullmatch("[0-9a-f]{24}",pid):
                raise ValueError("共用业务库缺少有效项目编号。")
            schema="cd_"+pid
            if engine=="sqlite":
                url=os.getenv("CANVASDESK_ORIGINAL_DATABASE","")
                path=Path(url[10:])
                if not url.startswith("sqlite:///") or not path.is_absolute() or not path.is_file():
                    raise ValueError("请先指定共享业务库。")
                db.execute("ATTACH DATABASE ? AS business",(path.resolve().as_uri()+"?mode=ro",))
                schema="business"
            store.business=(schema,"",pid)
        db.execute("BEGIN" if engine=="sqlite" else "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if store.business:
            owner=store._fetchone(db,f"SELECT project FROM {schema}.cd_business_owner")
            if not owner or owner["project"]!=pid:
                raise ValueError("共享业务库项目标识不匹配。")
        old=store._fetchone(db,"SELECT * FROM cd_release")
        # SQLite installations predating the runtime registry are local. Never
        # bootstrap the newer control tables just to preview an upgrade.
        if engine=="sqlite":
            tables={row[0] for row in db.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
        else:
            tables={"cd_events","cd_runtime_source","cd_installed"}
        report=upgrade(store,db,release,old,events="cd_events" in tables)
        kind=store._fetchone(db,"SELECT * FROM cd_runtime_source") if "cd_runtime_source" in tables else None
        if bool(kind and kind["kind"]=="shared")!=(release["mode"]=="link"):
            report["blockers"].append("不能直接更换业务库类型")
        mark=None
        if "cd_installed" in tables:
            mark=store._fetchone(db,"SELECT fingerprint FROM cd_installed WHERE version=?",(release["version"],))
        if mark and mark["fingerprint"]!=fingerprint(release) or old and old["version"]>release["version"] and not mark:
            report["blockers"].append("旧包未在此目录安装或内容不一致")
        return report
