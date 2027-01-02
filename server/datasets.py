"""A mapped connector is one versioned, read-only dataset. Only an approved flow may refresh it."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import math
import hashlib
import json
import re
import secrets
import time
import urllib.parse

from . import connectors, ledger, tasks


def is_collection(nodes):
    return len(nodes) == 1 and nodes[0]["type"] == "collect"


def binding(store, source, expected):
    if not isinstance(source, str) or not source.startswith(connectors.PREFIX):
        raise ValueError("请选择已保存的映射数据源。")
    rec = store.get_connector_adapter_secret(source[len(connectors.PREFIX):])
    if not rec or rec["adapterKind"] != "mapped" or "localRows" in rec or not rec["endpointUrl"]:
        raise ValueError("请选择已配置只读接口的映射源。离线文件、局部映射和代码接入器不能自动采集。")
    if connectors.fingerprint(rec) != expected:
        raise ValueError("接入器已变化，请重新核对来源、映射和授权。")
    connectors.check_endpoint(rec["endpointUrl"], rec["authHeader"])
    if rec.get("hasSecret") and not rec["secretToken"]:
        raise ValueError("当前运行环境未配置接入器凭据。")
    return rec, connectors.validate(json.loads(rec["adapterCode"]))


def configure(store, node):
    if set(node) - {"type","source","binding","rules"}:
        raise ValueError("采集任务只接受已登记的来源和校验规则。")
    rec, plan = binding(store, node["source"], node["binding"])
    columns = {f["key"]: f["type"] for f in plan["fields"]}
    r = node.get("rules")
    if not isinstance(r,dict) or set(r)-{"mode","keys","required","dateField","datePolicy","minRows",
                                      "retries","retryMinutes","sinceParam","paging","coverage","limits","retain","calendar"}:
        raise ValueError("请检查采集规则。")
    rules = dict(mode="replace", keys=[], required=[], dateField="", datePolicy="none",
                 minRows=1, retries=0, retryMinutes=10, sinceParam="", paging=None)
    rules.update(r)
    if rules["mode"] not in ("replace","merge") or rules["datePolicy"] not in ("none","same","today","business"):
        raise ValueError("请选择更新方式和数据日规则。")
    for k in ("keys","required"):
        fields = rules[k]
        if (not isinstance(fields,list) or not all(isinstance(f,str) and f in columns for f in fields)
                or len(set(fields)) != len(fields)):
            raise ValueError("请核对唯一键和必填字段，不能重复或引用其他来源。")
    if rules["mode"] == "merge" and not rules["keys"]:
        raise ValueError("增量更新需设置唯一键。")
    coverage=rules.get("coverage",{})
    if not isinstance(coverage,dict) or any(k not in columns or type(v) not in (int,float) or
                                          not 0<v<=100 for k,v in coverage.items()):
        raise ValueError("最低覆盖率需大于 0 且不超过 100%，不限制请留空。")
    if not coverage:
        rules.pop("coverage",None)
    limits=rules.get("limits",{})
    if not isinstance(limits,dict):
        raise ValueError("请按数值字段填写范围。")
    for k, bounds in limits.items():
        if (columns.get(k)!="number" or not isinstance(bounds,dict) or not bounds or set(bounds)-{"min","max","delta"}
                or any(type(n) not in (float,int) or abs(n)>1e100 or not math.isfinite(n) for n in bounds.values())
                or bounds.get("min",-math.inf)>bounds.get("max",math.inf)
                or "delta" in bounds and (not rules["keys"] or bounds["delta"]<0)):
            raise ValueError("请检查数值上下限。最大变动量应非负，且须设置唯一键。")
    if not limits:
        rules.pop("limits",None)
    if "retain" in rules and (type(rules["retain"]) not in (int,float) or not 0<rules["retain"]<=100):
        raise ValueError("与上批行数的最低比例须大于 0 且不超过 100%。")
    cal=rules.get("calendar",{})
    if (not isinstance(cal,dict) or set(cal)-{"cutoff","closed","open"}
            or cal and rules["datePolicy"]!="business" or not isinstance(cal.get("cutoff",""),str)
            or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",cal.get("cutoff","00:00"))
            or any(not isinstance(ds,list) or len(ds)>366 or any(not day_of(d) or d!=day_of(d) for d in ds)
                   for ds in (cal.get("closed",[]),cal.get("open",[])))
            or set(cal.get("closed",[])) & set(cal.get("open",[]))):
        raise ValueError("核对工作日截止时间及日期例外，使用 YYYY-MM-DD，开放和休息日不能冲突。")
    day, param = rules["dateField"], rules["sinceParam"]
    if not isinstance(day,str) or not isinstance(param,str):
        raise ValueError("请核对日期字段与增量参数。")
    if (day and columns.get(day) != "text") or (rules["datePolicy"] != "none" and not day):
        raise ValueError("请选择文本类型的数据日字段。")
    for k, limit, low in (("minRows",100000,1),("retries",2,0),("retryMinutes",1440,1)):
        if type(rules[k]) is not int or not low <= rules[k] <= limit:
            raise ValueError("请检查最低条数、重试次数（0 至 2）和等待分钟数（1 至 1440）。")
    if param:
        if (not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,39}",param) or not day or rules["mode"]!="merge"
                or param in urllib.parse.parse_qs(urllib.parse.urlsplit(rec["endpointUrl"]).query,keep_blank_values=True)):
            raise ValueError("增量参数须为未占用的查询参数名，并指定日期字段和增量模式。")
        connectors.check_endpoint(cursor_url(rec["endpointUrl"],param,"2000-01-01"),rec["authHeader"])
    paging=rules["paging"]
    if paging is not None:
        if (not isinstance(paging,dict) or set(paging)!={"page","size","limit","total"}
                or not rules["keys"] or plan["format"]!="json"
                or type(paging["limit"]) is not int or not 1<=paging["limit"]<=300
                or not isinstance(paging["total"],str) or len(paging["total"])>120
                or not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*",paging["total"])):
            raise ValueError("分页仅用于有唯一键的 JSON 来源，请填写总数路径和每页 1 至 300 条。")
        names=(paging["page"],paging["size"])
        existing=urllib.parse.parse_qs(urllib.parse.urlsplit(rec["endpointUrl"]).query,keep_blank_values=True)
        if names[0]==names[1] or any(not isinstance(k,str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,39}",k) or
                                    k in existing or k==param for k in names):
            raise ValueError("请填写不重复的页码、页大小参数名。")
        url=cursor_url(rec["endpointUrl"],param,"2000-01-01") if param else rec["endpointUrl"]
        connectors.check_endpoint(cursor_url(cursor_url(url,names[0],"400"),names[1],"300"),rec["authHeader"])
    return dict(type="collect", source=node["source"], binding=node["binding"], rules=rules)


def grant(nodes):
    # A schedule carries the local approval. Never serialize that approval into a reusable flow.
    return hashlib.sha256(json.dumps(nodes,sort_keys=True).encode()).hexdigest()


def approve(nodes, schedule, data):
    if is_collection(nodes) and schedule["kind"]!="manual" and not schedule.get("paused"):
        if data.get("collectionConfirmed") is not True:
            raise ValueError("请单独确认允许该数据源按计划取数并更新项目快照。")
        schedule["collectionGrant"] = grant(nodes)


def cursor_url(url, key, day):
    return url + ("&" if "?" in url else "?") + urllib.parse.urlencode({key:day})


def day_of(value):
    text = str(value or "")
    if re.fullmatch(r"\d{8}",text):
        text = text[:4]+"-"+text[4:6]+"-"+text[6:]
    if not re.fullmatch(r"\d{4}-\d\d-\d\d",text):
        return ""
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return ""


def due_day(today,cal,clock):
    d = date.fromisoformat(today)-timedelta(days=int(clock<cal.get("cutoff","00:00")))
    while d.isoformat() not in cal.get("open",[]) and (d.weekday()>4 or d.isoformat() in cal.get("closed",[])):
        d -= timedelta(days=1)
    return d.isoformat()


def inspect_rows(rows, previous, rules, today):
    """Validate incoming rows first, then validate coverage on the candidate without touching the head."""
    keys, field = rules["keys"], rules["dateField"]
    required = set(keys+rules["required"])
    merge = rules["mode"] == "merge"
    prior, seen, days, problems = {}, set(), set(), []
    def key(row):
        return tuple(row.get(k) for k in keys)
    def issue(line, name):
        if len(problems)<12:
            problems.append(f"第 {line} 行{name}")
    if merge:
        for row in previous:
            if any(not str(row.get(k) if row.get(k) is not None else "").strip() for k in keys) or key(row) in prior:
                raise ValueError("已有数据的唯一键缺失或重复，请先全量校准。")
            prior[key(row)] = row
    updates = 0
    failed = 0
    for index, row in enumerate(rows,1):
        error = ""
        missing = sorted(k for k in required if row[k] is None or not str(row[k]).strip())
        if missing:
            error = "缺少 "+", ".join(missing)
        elif keys and key(row) in seen:
            error = "唯一键重复"
        if keys:
            seen.add(key(row))
        if field:
            day = day_of(row[field])
            if not day or day > today:
                error = "数据日无效或晚于今天"
            elif rules["datePolicy"]=="today" and day!=today:
                error = "数据日不是今天"
            elif merge and key(row) in prior and day < day_of(prior[key(row)].get(field)):
                error = "数据日早于已生效记录"
            if day:
                days.add(day)
        if error:
            failed += 1
            issue(index,error)
        if merge:
            was = prior.get(key(row))
            if was:
                updates += 1
                row["id"] = was["id"]
            else:
                row["id"] = "row_"+secrets.token_hex(10)
            prior[key(row)] = row
    result = list(prior.values()) if merge else rows
    if field and merge:
        # The data day belongs to the whole snapshot, including an empty incremental check.
        days.update(day_of(r.get(field)) for r in result)
        if not failed and ("" in days or any(day>today for day in days)):
            problems.append("已有数据日无效，请先全量校准")
    if field and rules["datePolicy"] != "none":
        if len(days)!=1 or "" in days:
            problems.append("数据日不一致")
        if not rows and rules["datePolicy"]=="today" and days!={today}:
            problems.append("尚未收到今天的数据")
        previous_day = max((day_of(r.get(field)) for r in previous),default="")
        if days and min(days)<previous_day:
            problems.append("数据日早于上次快照")
        if rules["datePolicy"]=="business":
            due = due_day(today,rules.get("calendar",{}),tasks.timestamp()[11:16])
            if not days or min(days)<due:
                problems.append("未达到应到数据日 "+due)
    if merge and any(any(r.get(k) is None or not str(r[k]).strip() for k in required) for r in result):
        problems.append("合并后仍有必填项缺失")
    if len(result)<rules["minRows"]:
        problems.append(f"合并后不足 {rules['minRows']} 条")
    if len(result)*100 < len(previous)*rules.get("retain",0):
        problems.append(f"总行数较上批下降过多 · {len(result)}/{len(previous)}")
    limits=rules.get("limits",{})
    if limits:
        before={key(row):row for row in previous} if keys else {}
        for k,bounds in limits.items():
            bad=0
            for row in result:
                value, old = row.get(k),before.get(key(row),{}).get(k)
                if value is not None and (not bounds.get("min",-math.inf)<=value<=bounds.get("max",math.inf)
                        or old is not None and abs(value-old)>bounds.get("delta",math.inf)):
                    bad+=1
            if bad:
                problems.append(f"{k} 有 {bad} 条超出范围或变动上限")
    if len(result)>100000 or len(json.dumps(result,ensure_ascii=False).encode())>16*1024*1024:
        problems.append("数据集超过 100000 行或 16 MB，请按范围拆分")
    missing = {k:sum(row[k] is None or not str(row[k]).strip() for row in result)
               for k in (result[0] if result else ()) if k!="id"}
    for k,percent in rules.get("coverage",{}).items():
        present = len(result)-missing.get(k,0)
        if present*100 < percent*len(result):
            problems.append(f"{k} 有值 {present}/{len(result)}，未达到 {percent:g}%")
    report = dict(fetched=len(rows), invalid=failed, count=len(result), updated=updates,
                  day=max(days,default=""), datePolicy=rules["datePolicy"], issues=problems,
                  missing={k:n for k,n in missing.items() if n})
    if rules["datePolicy"]=="business":
        report.update(calendar=rules.get("calendar",{}),expectedDay=due)
    if not rows and not problems:
        report["unchanged"]=True
    return result, report


def fetch_pages(rec, plan, url, paging, allow_empty=False):
    # A short page alone does not prove completion. Require a stable, explicit total.
    rows, expected, started, received = [], None, time.monotonic(), 0
    for page in range(1,401):
        if time.monotonic()-started > 100:
            raise ValueError("分页取数超时，未发布部分数据。")
        target = url
        if paging:
            target = cursor_url(cursor_url(url,paging["page"],str(page)),paging["size"],str(paging["limit"]))
        raw = connectors.fetch(target,rec["authHeader"],rec["secretToken"])
        items = connectors.parse(plan,raw,allow_empty=allow_empty and page==1)
        if not paging:
            return items, 1
        try:
            total = json.loads(raw)
            for part in paging["total"].split("."):
                total = total[part]
        except (KeyError,TypeError,ValueError):
            raise ValueError("未返回分页总数，请检查总数路径。") from None
        if type(total) is int and total==0 and not items and allow_empty and page==1:
            return [],1
        if type(total) is not int or not 1<=total<=min(100000,paging["limit"]*400):
            raise ValueError("总数须为正整数，不超过 400 页或 100000 条。")
        if expected is not None and total!=expected:
            raise ValueError("取数期间总数变化，本批未生效。")
        expected = total
        if len(items)!=min(paging["limit"],total-len(rows)):
            raise ValueError(f"第 {page} 页条数与总数不符，未发布部分数据。")
        received += len(json.dumps(items,ensure_ascii=False).encode())
        if received>16*1024*1024:
            raise ValueError("数据集超过 16 MB，请按范围拆分")
        for item in items:
            item["id"] = f"row_{len(rows)+1}"
            rows.append(item)
        if len(rows)==total:
            return rows, page
    raise ValueError("超过分页上限，请缩小范围。")


# Transient, process-local phase. A preview has no run id and never enters the board.
validating = {}


def prepare(store, node, run_id=None, on_check=None):
    rec, plan = binding(store,node["source"],node["binding"])
    rules = node["rules"]
    previous, base = store.read_source_rows(node["binding"])
    url = rec["endpointUrl"]
    cursor = ""
    if rules["sinceParam"] and previous:
        cursor = max(day_of(row.get(rules["dateField"])) for row in previous)
        if not cursor:
            raise ValueError("缺少有效的增量日期，请先全量采集。")
        url = cursor_url(url,rules["sinceParam"],cursor)
    rows, pages = fetch_pages(rec,plan,url,rules["paging"],allow_empty=bool(cursor))
    if run_id:
        validating[run_id]=time.time()
    try:
        if run_id and on_check:
            on_check(validating[run_id])
        result, report = inspect_rows(rows,previous,rules,tasks.timestamp()[:10])
    finally:
        if run_id:
            validating.pop(run_id,None)
    report.update(cursor=cursor,pages=pages)
    return dict(rows=result, base=base, report=report)


def import_rows(store, db, spec, rows, actor):
    """Manual imports on the same mapping obey its saved rules, including when the timer is paused."""
    key=connectors.fingerprint(spec)
    node=dict(source=connectors.PREFIX+spec["id"],binding=key)
    rules=dict(mode="replace",keys=[],required=[],minRows=1,dateField="",datePolicy="none")
    # The single-file gateway can exist without the project workflow tables.
    exists=("SELECT 1 FROM sqlite_master WHERE name='cd_flows'" if store.engine=="sqlite" else
            "SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name='cd_flows'")
    if store._fetchone(db,exists):
        for row in store._fetchall(db,"SELECT definition FROM cd_flows"):
            nodes=json.loads(row["definition"])["nodes"]
            if is_collection(nodes) and nodes[0]["binding"]==key:
                rules=nodes[0]["rules"]
                if rules.get("paging"):
                    raise ValueError("该数据集需要完整分页，请取消导入预览行，改用任务中的运行一次。")
                break
    old=store._fetchone(db,"SELECT * FROM cd_source_data WHERE fingerprint=?",(key,))
    previous=json.loads(old["rows_json"]) if old else []
    result,report=inspect_rows(rows,previous,rules,tasks.timestamp()[:10])
    report["manualImport"]=True
    if not report["issues"]:
        record(store,db,node,dict(rows=result,base=old["updated_at"] if old else "",report=report),actor,"import")
    if report["issues"]:
        raise ValueError("导入未生效，"+report["issues"][0])


def read_info(store, db, fingerprint, updated):
    last = store._fetchone(db,"SELECT created,report FROM cd_source_batches WHERE fingerprint=? ORDER BY created DESC LIMIT 1",(fingerprint,))
    current = store._fetchone(db,"SELECT id,report FROM cd_source_batches WHERE fingerprint=? AND created=? AND rows_json IS NOT NULL",
                              (fingerprint,updated)) if updated else None
    report = json.loads(current["report"]) if current else {}
    info = dict(batch=current["id"] if current else "", day=report.get("day",""), updatedAt=updated,
                checkedAt=last["created"] if last else "", warning="")
    if last and last["created"]>updated:
        last_report=json.loads(last["report"])
        if not last_report.get("unchanged") or last_report["issues"]:
            info["warning"] = (last_report.get("issues") or ["请核对当前数据版本"])[0]
    if report.get("datePolicy")=="today" and info["day"]!=tasks.timestamp()[:10]:
        info["warning"] = info["warning"] or "尚未更新到今日"
    if report.get("datePolicy")=="business":
        now=tasks.timestamp()
        due=due_day(now[:10],report.get("calendar",{}),now[11:16])
        if info["day"]<due:
            info["warning"]=info["warning"] or "应到 "+due+"，当前仍为旧批次"
    info.update(quality="warning" if info["warning"] else "ok" if current else "unknown",
                source=report.get("source",""),total=report.get("count"))
    return info


def ledger_source(store, db, source, expected=None, event=None):
    """Project the active JSON snapshot into the existing paged ledger, in one read transaction."""
    rec = store.get_connector_adapter_secret(source[len(connectors.PREFIX):])
    if not rec or rec["adapterKind"]!="mapped":
        raise ValueError("数据源不可用，请检查绑定。")
    plan = connectors.validate(json.loads(rec["adapterCode"]))
    key = connectors.fingerprint(rec)
    if expected is not None and (key!=expected or "localRows" in rec):
        raise ValueError("统计来源或本地映射已变化，请重新核对。")
    if event and event.get("batch") and key==event["binding"]:
        args = (key,event["batch"])
        row = store._fetchone(db,"SELECT created,report FROM cd_source_batches WHERE fingerprint=? AND id=? AND rows_json IS NOT NULL",args)
        if not row:
            raise ValueError("上游批次缺失，未改用最新数据。")
        stamp=row["created"]
        info=dict(batch=event["batch"],day=json.loads(row["report"]).get("day",""),updatedAt=stamp)
        data="(SELECT rows_json FROM cd_source_batches WHERE fingerprint=? AND id=?)"
    elif "localRows" in rec:
        args = (json.dumps(rec["localRows"]),)
        data = "?"
        info = connectors.local_status(rec)
        stamp = "本地映射 · "+rec["localUpdated"]
    else:
        head = store._fetchone(db,"SELECT updated_at FROM cd_source_data WHERE fingerprint=?",(key,))
        stamp = head["updated_at"] if head else ""
        info = read_info(store,db,key,stamp)
        args = (key,)
        data = "(SELECT rows_json FROM cd_source_data WHERE fingerprint=?)"
    pg = store.engine=="postgresql"
    source_sql = ("jsonb_array_elements("+data+"::jsonb) WITH ORDINALITY AS j(value,seq)" if pg
                  else "json_each("+data+") AS j")
    parts = ["j.seq AS _cd_order" if pg else "j.key AS _cd_order"]
    columns, aliases = [], {}
    for f in [dict(key="id",type="text"),*plan["fields"]]:
        # The mapping validator limits every key to an ASCII identifier.
        name = f["key"]
        expr = f"(j.value ->> '{name}')" if pg else f"json_extract(j.value,'$.{name}')"
        if f["type"]=="number":
            expr = f"CAST({expr} AS DOUBLE PRECISION)"
        # SQLite aliases are case-insensitive, while JSON keys (including ID vs id) are not.
        alias="id" if name=="id" else "_cd_field_"+str(len(columns))
        parts.append(f'{expr} AS "{alias}"')
        if name!="id":
            aliases[name]=alias
            columns.append(dict(key=name,label=f["label"],type=f["type"],width=144,agg="none"))
    meta = dict(name=rec["name"],columns=columns,version=rec["version"],kind="connector",
                dataset=info,updatedAt=stamp,writable=False,_mappedKeys=aliases)
    return "SELECT "+",".join(parts)+" FROM "+source_sql,args,meta


def snapshot_cursor(store, db, table, definitions):
    """Include only active versions of declared sources, even when a preview has been run again."""
    keys=[connectors.fingerprint(item) for item in definitions or [] if item["adapterKind"]=="mapped"]
    head="SELECT * FROM cd_source_data WHERE fingerprint IN ("+",".join("?" for _ in keys)+")" if keys else "SELECT * FROM cd_source_data WHERE 1=0"
    if table=="cd_source_batches":
        head=("SELECT b.* FROM cd_source_batches b JOIN ("+head+") d ON "
              "d.fingerprint=b.fingerprint AND d.updated_at=b.created WHERE b.rows_json IS NOT NULL")
    return db.execute(store._ph(head),tuple(keys))


def compare(store, req):
    """Read two retained batches in one transaction. Never fetch or republish the source."""
    source, fingerprint = req["source"], req["binding"]
    ids, keys = (req["before"], req["after"]), req["keys"]
    if not isinstance(source,str) or not source.startswith(connectors.PREFIX):
        raise ValueError("请重新选择数据集。")
    rec = store.get_connector_adapter_secret(source[len(connectors.PREFIX):])
    if not rec or rec["adapterKind"]!="mapped" or "localRows" in rec or connectors.fingerprint(rec)!=fingerprint:
        raise ValueError("快照映射已变化，请刷新。")
    fields = [f["key"] for f in connectors.validate(json.loads(rec["adapterCode"]))["fields"]]
    if (not isinstance(keys,list) or not 1<=len(keys)<=8 or not all(k in fields for k in keys)
            or len(set(keys))!=len(keys) or ids[0]==ids[1] or not all(isinstance(i,str) for i in ids)):
        raise ValueError("请选择两个不同批次和 1 至 8 个匹配字段。")
    def index(rows):
        result = {}
        for row in rows:
            key = tuple(row.get(k) for k in keys)
            if any(v is None or not str(v).strip() for v in key) or key in result:
                raise ValueError("匹配字段有空值或重复，请选择能唯一标识每条记录的组合。")
            result[key] = row
        return result
    with ledger.transaction(store) as db:
        data = store._fetchall(db, """SELECT id,rows_json FROM cd_source_batches
            WHERE fingerprint=? AND id IN (?,?) AND rows_json IS NOT NULL""",(fingerprint,*ids))
    if len(data)!=2:
        raise ValueError("快照已过期或不属于此来源。")
    old, new = (index(json.loads(next(d["rows_json"] for d in data if d["id"]==i))) for i in ids)
    offset = req.get("offset",0)
    if type(offset) is not int or offset<0:
        raise ValueError("分页无效。")
    counts = dict(added=0,removed=0,changed=0,cleared=0,unchanged=0)
    details = []
    total = 0
    def diff(kind, key, column="", start=None, end=None):
        nonlocal total
        if offset<=total<offset+50:
            details.append(dict(kind=kind,key=list(key),column=column,before=start,after=end))
        total+=1
    for key, row in new.items():
        if key not in old:
            counts["added"]+=1
            diff("added",key)
            continue
        changes = [k for k in fields if row.get(k)!=old[key].get(k)]
        counts["changed" if changes else "unchanged"]+=1
        for k in changes:
            before, after = old[key].get(k), row.get(k)
            empty = after in (None,"") and before not in (None,"")
            counts["cleared"]+=int(empty)
            diff("cleared" if empty else "changed",key,k,before,after)
    for key in old:
        if key not in new:
            counts["removed"]+=1
            diff("removed",key)
    return dict(counts=counts,details=details,total=total,offset=offset)


def restore(store, req, actor):
    key = req["binding"]
    with ledger.transaction(store,True) as db:
        binding(store,req["source"],key)
        previous = store._fetchone(db,"SELECT * FROM cd_source_batches WHERE fingerprint=? AND id=? AND rows_json IS NOT NULL",
                                   (key,req["batch"]))
        if not previous or not req.get("expected"):
            raise ValueError("该快照已不可用，请刷新核对版本。")
        report = dict(json.loads(previous["report"]), restoredFrom=previous["id"])
        candidate = dict(base=req["expected"],report=report,rows=json.loads(previous["rows_json"]))
        batch = record(store,db,req,candidate,actor,"restore")
        if report["issues"]:
            raise ValueError(report["issues"][0])
    return dict(batch=batch)


def catalog(store):
    items = []
    for rec in store.list_connector_adapters():
        if rec["adapterKind"]!="mapped":
            continue
        key = connectors.fingerprint(rec)
        source = connectors.PREFIX + rec["id"]
        plan = connectors.validate(json.loads(rec["adapterCode"]))
        with ledger.transaction(store) as db:
            head = store._fetchone(db,"SELECT updated_at FROM cd_source_data WHERE fingerprint=?",(key,))
            info = read_info(store,db,key,head["updated_at"] if head else "")
            versions = store._fetchall(db,"SELECT id,created,report FROM cd_source_batches WHERE fingerprint=? AND rows_json IS NOT NULL ORDER BY created DESC LIMIT 10",(key,))
            attempt = store._fetchone(db,"SELECT report FROM cd_source_batches WHERE fingerprint=? ORDER BY created DESC LIMIT 1",(key,))
        current = store.get_connector_adapter_secret(rec["id"])
        local = bool(current and "localRows" in current)
        if local:
            info=connectors.local_status(current)
            plan=connectors.validate(json.loads(current["adapterCode"]))
            attempt=None
        missing_secret = not current or current.get("hasSecret") and not current["secretToken"]
        items.append(dict(source=source,name=rec["name"],binding=key,version=rec["version"],
                          fields=plan["fields"],ready=bool(rec["endpointUrl"]) and not local and not missing_secret,
                          needsCredential=bool(missing_secret),status=info,
                          host=urllib.parse.urlsplit(rec["endpointUrl"]).hostname or "",format=plan["format"],
                          last=json.loads(attempt["report"]) if attempt else None,
                          versions=[dict(batch=v["id"],at=v["created"],**json.loads(v["report"])) for v in versions]))
    return dict(datasets=items)


def execute_check(store, db, ctx):
    spec = ctx["spec"]
    node = spec["nodes"][0]
    lock = " FOR UPDATE" if store.engine=="postgresql" else ""
    row = store._fetchone(db,"SELECT revision,definition FROM cd_flows WHERE id=?"+lock,(spec["id"],))
    if not row or row["revision"]!=spec["revision"] or json.loads(row["definition"])["nodes"]!=spec["nodes"]:
        return "任务已变更，请按新版本重新运行"
    if "planAtStart" in ctx:
        timer = store._fetchone(db,"SELECT plan FROM cd_schedules WHERE flow_id=?"+lock,(spec["id"],))
        if not timer or timer["plan"]!=ctx["planAtStart"]:
            return "授权或时间已变化，本批未生效"
    if time.time()-ctx["started"]>120:
        return "采集超时，本批未生效"
    if store._pinned is None:
        source = store._fetchone(db,"SELECT * FROM cd_connector_adapters WHERE id=?"+lock,
                                 (node["source"][len(connectors.PREFIX):],))
        if not source or connectors.fingerprint(store._map_adapter_public(source))!=node["binding"]:
            return "采集期间来源已变更，本批未生效"
    else:
        try:
            binding(store,node["source"],node["binding"])
        except ValueError as exc:
            return str(exc)
    return ""


def record(store, db, node, candidate, actor, run_id):
    """Commit the validated batch, audit, and run outcome in the caller's transaction."""
    key = node["binding"]
    now = datetime.now(tasks.CST).strftime("%Y-%m-%d %H:%M:%S.%f")
    batch = secrets.token_hex(8)
    report = candidate["report"]
    report.update(source=node["source"], run=run_id, ruleVersion=grant([node])[:12])
    payload = None
    if report.get("unchanged") and not report["issues"]:
        cur=store._fetchone(db,"SELECT updated_at FROM cd_source_data WHERE fingerprint=?",(key,))
        if not cur or cur["updated_at"]!=candidate["base"]:
            report["issues"].append("增量检查期间快照已变化，请重试")
    elif not report["issues"]:
        payload = json.dumps(candidate["rows"],ensure_ascii=False)
        if candidate["base"]:
            ok = store._execute(db,"UPDATE cd_source_data SET rows_json=?,updated_at=? WHERE fingerprint=? AND updated_at=?",
                                (payload,now,key,candidate["base"]))
        else:
            ok = store._execute(db,"INSERT INTO cd_source_data VALUES(?,?,?) ON CONFLICT DO NOTHING",(key,payload,now))
        if not ok:
            report["issues"].append("采集期间快照已变化，已保留较新的数据")
            payload = None
    store._execute(db,"INSERT INTO cd_source_batches VALUES(?,?,?,?,?)",
                   (batch,key,now,json.dumps(report,ensure_ascii=False),payload))
    for match in ("IS NULL","IS NOT NULL"):
        store._execute(db,f"""DELETE FROM cd_source_batches WHERE fingerprint=? AND rows_json {match}
            AND id NOT IN (SELECT batch FROM cd_source_holds)
            AND id NOT IN (SELECT id FROM cd_source_batches WHERE fingerprint=? AND rows_json {match}
                           ORDER BY created DESC LIMIT 10)""",(key,key))
    action = ("dataset.restore" if run_id=="restore" else "dataset.publish" if payload else
              "dataset.hold" if report["issues"] else "dataset.check")
    store._insert_audit(db,now[:19],actor,action,node["source"],[batch,run_id],
                        f"{report.get('fetched',0)} 条 · "+(report["issues"] or ["校验通过"])[0])
    return batch
