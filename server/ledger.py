"""Project-owned typed records, server-side FinGrid queries and filtered downloads."""
from __future__ import annotations

import csv
import io
import json
import math
import re
import secrets
import sqlite3
import zipfile
from contextlib import contextmanager, nullcontext
from datetime import date
from xml.sax.saxutils import escape

from .db import PROJECTS_COLUMNS, SAFE_IDENT_RE, utc_now_iso


@contextmanager
def transaction(store, write=False):
    with store._lock:
        db = store._connect()
        try:
            if store.engine == "sqlite":
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            else:
                db.execute("BEGIN" if write else "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
                db.execute("SET LOCAL statement_timeout='45s'")
            yield db
            db.commit()
        except Exception as exc:
            db.rollback()
            if isinstance(exc, sqlite3.IntegrityError) and str(exc).startswith("写入校验 · "):
                raise ValueError(str(exc)) from exc
            raise
        finally:
            store._close_if_needed(db)


def restore_checks(store, db):
    if store.engine == "sqlite":
        row = db.execute("SELECT payload_json FROM cd_assets WHERE id='_model_checks_v1'").fetchone()
        if row:
            from server.model_rules import install
            install(db, json.loads(row[0])["rules"])


def initialize(store):
    with transaction(store, True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS cd_models (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, fields TEXT NOT NULL, revision INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS cd_model_rows (
            model TEXT NOT NULL, id TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
            PRIMARY KEY(model,id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS cd_contracts (
            id TEXT PRIMARY KEY,kind TEXT NOT NULL,name TEXT NOT NULL,revision INTEGER NOT NULL,spec TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS cd_model_revisions (
            model TEXT NOT NULL,revision INTEGER NOT NULL,name TEXT NOT NULL,fields TEXT NOT NULL,created TEXT NOT NULL,
            PRIMARY KEY(model,revision))""")


def _scope(store, mid, fields):
    if "read:"+mid in getattr(store, "blocked", ()):
        return " AND 1=0", ()
    field = getattr(store, "scope_fields", {}).get(mid)
    if not field:
        return "", ()
    codes = getattr(store,"scope_values",{}).get(mid,store.scope_codes)
    if not codes or not any(f["key"]==field and f["type"]=="text" for f in fields):
        return " AND 1=0", ()
    expr = f"json_extract(data,'$.{field}')" if store.engine == "sqlite" else f"(data::jsonb ->> '{field}')"
    return " AND " + expr + " IN (" + ",".join("?" for _ in codes) + ")", codes


def _writable(store, mid):
    return not {"write:"+mid,"read:"+mid}.intersection(getattr(store,"blocked",()))


def restricted(store,mid,action):
    prefix=action+":"+mid+":"
    return {s[len(prefix):] for s in getattr(store,"blocked",()) if s.startswith(prefix)}


def permitted_fields(store,mid,fields):
    hidden=restricted(store,mid,"field")
    locked=restricted(store,mid,"editField")
    return [dict(f,readOnly=True) if f["key"] in locked else f for f in fields if f["key"] not in hidden]


def models(store):
    with transaction(store) as db:
        out = store._fetchall(db, """SELECT m.*,(SELECT COUNT(*) FROM cd_model_rows r WHERE r.model=m.id) AS n
                                  FROM cd_models m ORDER BY m.name""")
        for m in out:
            where, args = _scope(store, m["id"], json.loads(m["fields"]))
            if where:
                m["n"] = store._fetchone(db, "SELECT COUNT(*) AS n FROM cd_model_rows WHERE model=?"+where,
                                         (m["id"], *args))["n"]
        return [dict(id=m["id"], name=m["name"], kind="model", fields=permitted_fields(store,m["id"],json.loads(m["fields"])),
                     revision=m["revision"], rowCount=m["n"], writable=_writable(store,m["id"])) for m in out]


def model_schema(req):
    name = str(req.get("name", "")).strip()
    fields = req.get("fields")
    if not 1 <= len(name) <= 60 or re.search(r'[<>]', name) or not isinstance(fields, list) or not 1 <= len(fields) <= 50:
        raise ValueError("请填写名称，保留 1 至 50 个字段。")
    keys, labels, columns = set(), set(), []
    for f in fields:
        k, label, kind = str(f["key"]), str(f["label"]).strip(), f["type"]
        if (not re.fullmatch("[a-z][a-z0-9_]{0,39}", k) or k in keys | {"id", "constructor", "prototype"}
                or not label or len(label) > 40 or re.search(r'[<>]', label) or label in labels
                or kind not in ("text", "number", "date", "boolean")):
            raise ValueError("检查字段名称和英文键，需唯一且由小写字母开头。")
        keys.add(k)
        labels.add(label)
        columns.append(dict(key=k, label=label, type=kind, required=f.get("required") is True))
    return name, columns


def define(store, req, actor):
    name, columns = model_schema(req)
    mid = req.get("id") or "md_" + secrets.token_hex(6)
    with transaction(store, True) as db:
        if req.get("id"):
            raw = json.dumps(columns, ensure_ascii=False)
            old = store._fetchone(db, "SELECT * FROM cd_models WHERE id=?", (mid,))
            if not old:
                raise ValueError("找不到模型。")
            before = {f["key"]: (f["type"], f["required"]) for f in json.loads(old["fields"])}
            after = {f["key"]: (f["type"], f["required"]) for f in columns}
            if not before.items() <= after.items() or any(f["required"] for f in columns if f["key"] not in before):
                raise ValueError("已有字段可改显示名和顺序，新增字段需允许为空。")
            remember(store,db,old)
            if not store._execute(db, "UPDATE cd_models SET name=?,fields=?,revision=revision+1 WHERE id=? AND revision=?",
                                  (name, raw, mid, req.get("revision"))):
                raise ValueError("模型已更新，请重新打开。")
        else:
            insert_model(store,db,mid,name,columns,actor)
            return {"id": mid}
        store._insert_audit(db, utc_now_iso(), actor, "model.define", "models", [mid], name)
    return {"id": mid}


def remember(store,db,model):
    store._execute(db,"INSERT INTO cd_model_revisions VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                   (model["id"],model["revision"],model["name"],model["fields"],utc_now_iso()))


def insert_model(store,db,mid,name,columns,actor):
    store._execute(db, "INSERT INTO cd_models VALUES(?,?,?,1)", (mid, name, json.dumps(columns,ensure_ascii=False)))
    store._insert_audit(db, utc_now_iso(), actor, "model.define", "models", [mid], name)


def typed(fields, row):
    if not isinstance(row, dict) or set(row) - {f["key"] for f in fields}:
        raise ValueError("导入列与模型不一致。")
    result = {}
    for f in fields:
        k, kind = f["key"], f["type"]
        value = str(row[k]).strip() if row.get(k) is not None else ""
        try:
            if len(value) > 4000 or "\0" in value or not value and f["required"]:
                raise ValueError()
            if not value:
                value = None
            elif kind == "number":
                value = float(value)
                if not math.isfinite(value):
                    raise ValueError()
            elif kind == "date":
                value = date.fromisoformat(value).isoformat()
            elif kind == "boolean":
                value = {"true":"是", "false":"否", "是":"是", "否":"否", "1":"是", "0":"否"}[value.lower()]
        except (ValueError, KeyError):
            raise ValueError("请检查字段「" + f["label"] + "」的类型或必填项。")
        result[k] = value
    return json.dumps(result, ensure_ascii=False)


def write_rows(store, mid, req, actor, connection=None):
    op = req.get("op")
    with (transaction(store, True) if connection is None else nullcontext(connection)) as db:
        model = store._fetchone(db, "SELECT * FROM cd_models WHERE id=?", (mid,))
        if not model or model["revision"] != req.get("revision"):
            raise ValueError("模型已变更，请刷新。")
        fields = json.loads(model["fields"])
        where, args = _scope(store, mid, fields)
        field = getattr(store, "scope_fields", {}).get(mid)
        if not _writable(store,mid) or where==" AND 1=0":
            raise ValueError("缺少模型或投组权限。")

        locked=restricted(store,mid,"field") | restricted(store,mid,"editField")
        if op=="delete" and locked:
            raise ValueError("存在受保护的字段，不能删除整行。")

        def checked(row,existing=None):
            if not isinstance(row,dict) or any(k in row and row[k]!=(existing or {}).get(k) for k in locked):
                raise ValueError("不能改写受保护的字段。")
            value = typed(fields,{**{f["key"]:existing.get(f["key"]) for f in fields if existing},**row})
            if field and json.loads(value).get(field) not in args:
                raise ValueError("记录不在授权投组中，本次修改已撤销。")
            return value

        if op == "insert":
            rows = req.get("rows")
            if req.get("csv"):
                sample = req["csv"].lstrip("\ufeff").strip()
                reader = csv.reader(io.StringIO(sample), delimiter="\t" if "\t" in sample.split("\n")[0] else ",", strict=True)
                labels = {f["label"]: f["key"] for f in fields}
                keys = [labels.get(v.strip(), v.strip()) for v in next(reader, [])]
                if len(set(keys)) != len(keys) or not keys or not set(keys) <= set(labels.values()):
                    raise ValueError("首行请使用模型字段名或英文键，不可重复。")
                rows = []
                for line in reader:
                    if not line:
                        continue
                    if len(line) != len(keys):
                        raise ValueError(f"第 {reader.line_num} 行列数不符。")
                    rows.append(dict(zip(keys, line)))
            if not isinstance(rows, list) or not 1 <= len(rows) <= 100000:
                raise ValueError("每次导入 1 至 100000 行。")
            ids = [secrets.token_hex(10) for _ in rows]
            sql = store._ph("INSERT INTO cd_model_rows(model,id,revision,data) VALUES(?,?,1,?)")
            db.cursor().executemany(sql, ((mid, rid, checked(row)) for rid, row in zip(ids, rows)))
        elif op in ("update", "delete"):
            records = req.get("records", [])
            if not 1 <= len(records) <= 500:
                raise ValueError("请选择需要处理的行。")
            ids = []
            for rec in records:
                ids.append(rec["id"])
                params = (mid, rec["id"], rec["version"])
                sql = "DELETE FROM cd_model_rows"
                if op == "update":
                    sql = "UPDATE cd_model_rows SET data=?, revision=revision+1"
                    current = store._fetchone(db, "SELECT data FROM cd_model_rows WHERE model=? AND id=? AND revision=?"+where, (*params,*args))
                    if not current:
                        raise ValueError("记录已变化，本次修改全部撤销。请刷新。")
                    existing = json.loads(current["data"])
                    # Preserve fields unknown to this schema revision or private to another role.
                    value = json.dumps({**existing,**json.loads(checked(rec["data"],existing))},ensure_ascii=False)
                    params = (value, *params)
                if not store._execute(db, sql + " WHERE model=? AND id=? AND revision=?"+where, (*params,*args)):
                    raise ValueError("记录已变化，本次修改全部撤销。请刷新。")
        else:
            raise ValueError("未知操作。")
        store._insert_audit(db, utc_now_iso(), actor, "model."+op, mid, ids, f"{model['name']} · {len(ids)} 行")
    return {"count": len(ids)}


def _source(store, db, key, binding=None, event=None):
    if key.startswith("view_"):
        from . import contracts
        return contracts.fusion(store,db,contracts.get(store,db,key,"view"),event)
    if key.startswith("ds_conn_"):
        from .datasets import ledger_source
        return ledger_source(store,db,key,binding,event)
    if key == "ds_projects":
        base = """SELECT 'PRJ'||CAST(id AS TEXT) AS id,row_version AS _version,item_code AS code,
               title AS name,owner_org AS org,budget,actual,metric_rate AS metric,baseline_rate AS baseline,
               delta_val AS delta,cycle_label AS cycle,grade_label AS grade,category_tag AS category,
               team_name AS team,due_date AS "dueDate",status_label AS status,id AS seq
               FROM core_projects WHERE is_reference=0"""
        ref = store._fetchone(db, "SELECT * FROM core_projects WHERE is_reference=1 LIMIT 1")
        return base, (), dict(name="通用项目台账", columns=PROJECTS_COLUMNS, writable=True,
                              referenceRow=store._map_project_row(ref) if ref else None)
    model = store._fetchone(db, "SELECT * FROM cd_models WHERE id=?", (key,))
    if model:
        fields = json.loads(model["fields"])
        parts, columns = [], []
        for f in permitted_fields(store,key,fields):
            k = f["key"]
            numeric = f["type"] == "number"
            expr = f"json_extract(data,'$.{k}')" if store.engine == "sqlite" else f"(data::jsonb ->> '{k}')"
            if numeric:
                expr = f"CAST({expr} AS DOUBLE PRECISION)"
            parts.append(f'{expr} AS "{k}"')
            columns.append(dict(f, width=135, align="right" if numeric else "left", agg="sum" if numeric else "none"))
        if not columns:
            raise ValueError("没有可读取的字段。")
        where, args = _scope(store, key, fields)
        return ("SELECT id,revision AS _version," + ",".join(parts) + " FROM cd_model_rows WHERE model=?"+where,
                (key,*args), dict(name=model["name"], columns=columns, revision=model["revision"], writable=_writable(store,key)))
    src = store._fetchone(db, "SELECT * FROM cd_datasources WHERE id=? AND kind='db_table'", (key,))
    if not src:
        raise ValueError("请选择模型或数据库表。")
    table = json.loads(src["config_json"])["tableName"]
    if not SAFE_IDENT_RE.fullmatch(table) or table.lower().startswith("cd_"):
        raise ValueError("数据表不可用。")
    if store.engine == "sqlite":
        info = store._fetchall(db, f'PRAGMA table_info("{table}")')
    else:
        info = store._fetchall(db, """SELECT column_name AS name,data_type AS type FROM information_schema.columns
                  WHERE table_schema=current_schema() AND table_name=? ORDER BY ordinal_position""", (table,))
    cols = [dict(key=f["name"], label=f["name"], width=135,
                 type="number" if re.search("int|float|real|double|numeric|decimal", f["type"], re.I) else "text")
            for f in info if SAFE_IDENT_RE.fullmatch(f["name"])]
    if not cols:
        raise ValueError("请检查数据表及列定义。")
    return f'SELECT * FROM "{table}"', (), dict(name=src["name"], columns=cols, writable=False)


def _plain(value):
    if value is None or isinstance(value, (int, float, str)):
        return value
    return float(value) if type(value).__name__ == "Decimal" else str(value)


def field_stats(store, key, column):
    """Whole local dataset, independent of the canvas page and its filters."""
    from . import connectors
    if not isinstance(key, str) or not isinstance(column, str) or not column:
        raise ValueError("请指定数据源和数值字段。")
    if key.startswith(connectors.PREFIX):
        rec = store.get_connector_adapter_secret(key[len(connectors.PREFIX):])
        if not rec or rec["adapterKind"] != "mapped":
            raise ValueError("未找到已映射的接入器。")
        data = connectors.table(store, rec)
        if not any(c["key"] == column and c["type"] == "number" for c in data["columns"]):
            raise ValueError("请核对接入器数值字段。")
        values = [r[column] for r in data["rows"] if r.get(column) is not None]
        count = len(values)
        total = math.fsum(values) if count else None
        return dict(rowCount=data["total"], validCount=count, missingCount=data["total"]-count,
                    total=total, average=total/count if count else None,
                    minimum=min(values, default=None), maximum=max(values, default=None))
    data = query(store, key, {"size":1, "missingField":column})
    stats = data["totals"][column]
    if "sum" not in stats:
        raise ValueError("请核对台账数值字段。")
    return dict(rowCount=data["total"], validCount=data["total"]-stats["missing"], missingCount=stats["missing"],
                total=stats["sum"], average=stats["avg"], minimum=stats["min"], maximum=stats["max"])


def _rankings(store, db, specs, names, numbers, source, params):
    # Same source, row permissions and filters as the grid. Never group the page slice.
    if not isinstance(specs, list) or len(specs) > 8:
        raise ValueError("每张表最多同时统计 8 种排名。")
    out = []
    for spec in specs:
        if not isinstance(spec, dict) or set(spec) - {"groupBy", "metricField", "agg"}:
            raise ValueError("排名配置无效。")
        group, metric, agg = spec.get("groupBy"), spec.get("metricField", ""), spec.get("agg")
        if (not isinstance(group, str) or group not in names or agg not in ("count", "sum", "avg")
                or not isinstance(metric, str) or (agg != "count" or metric) and metric not in numbers):
            raise ValueError("请核对排名的分组字段、数值字段和统计方式。")
        column = names[group]
        expr = "COUNT(*)" if agg == "count" else f"{agg}({names[metric]})"
        sql = (f"SELECT {column} AS bucket, {expr} AS score" + source +
               f" GROUP BY {column} HAVING {expr} IS NOT NULL ORDER BY 2 DESC, 1 ASC NULLS LAST LIMIT 7")
        rows = store._fetchall(db, sql, tuple(params))
        out.append(dict(groupBy=group, metricField=metric, agg=agg,
                        entries=[[_plain(r["bucket"]), _plain(r["score"])] for r in rows]))
    return out


def _distribution(store, db, col, source, params):
    """Count the authorized, filtered population, with bounded output even for a continuous series."""
    stats = store._fetchone(db, f"SELECT MIN({col}) AS lo,MAX({col}) AS hi,COUNT({col}) AS n,COUNT(*) AS total"+source,
                            tuple(params))
    missing = stats["total"]-stats["n"]
    if not stats["n"]:
        return dict(values=[], bins=[], missing=missing)
    lo, hi = _plain(stats["lo"]), _plain(stats["hi"])
    if lo == hi:
        return dict(values=[lo, hi], bins=[[lo, hi, stats["n"]]], missing=missing)
    # Keep small populations exact. For larger ones report both edges of each bucket,
    # so partial intersections can be identified without sending individual rows.
    if stats["n"] <= 256:
        bucket = col
    else:
        expr = f"((CAST({col} AS DOUBLE PRECISION) - ?) / ? * 127)"
        bucket = f"CAST({expr} AS INTEGER)" if store.engine=="sqlite" else f"FLOOR({expr})"
        params = [lo, hi-lo, *params]
    groups = store._fetchall(db, f"SELECT {bucket} AS bucket,MIN({col}) AS lo,MAX({col}) AS hi,COUNT(*) AS n"+
                             source+" GROUP BY 1 ORDER BY 1", tuple(params))
    return dict(values=[lo, hi], missing=missing,
                bins=[[_plain(r["lo"]), _plain(r["hi"]), r["n"]] for r in groups if r["lo"] is not None])


def _choice_sets(store, db, specs, base, args, names, numbers, profile_source):
    """Ordinary choices stay unfiltered. A histogram excludes only its own range."""
    if not isinstance(specs, list) or len(specs) > 16:
        raise ValueError("每张表最多请求 16 组不同的候选项。")
    result = []
    for spec in specs:
        keys = spec.get("keys") if isinstance(spec, dict) else None
        if not (isinstance(keys, list) and 1 <= len(keys) <= 2
                and all(isinstance(k, str) and k in names for k in keys) and len(set(keys)) == len(keys)):
            raise ValueError("请检查候选项字段。")
        if "profile" in spec and (spec.get("bounds") is not True or not isinstance(spec["profile"],str)
                                  or not 1 <= len(spec["profile"]) <= 128):
            raise ValueError("请指定区间筛选器。")
        if spec.get("bounds"):
            if len(keys) != 1 or keys[0] not in numbers:
                raise ValueError("区间需要一个数值字段。")
            col = names[keys[0]]
            if "profile" in spec:
                profile = spec["profile"]
                stats = _distribution(store, db, col, *profile_source(profile, keys[0]))
                result.append(dict(keys=keys, bounds=True, profile=profile, **stats))
                continue
            row = store._fetchall(db, f"SELECT MIN({col}) AS lo, MAX({col}) AS hi FROM ({base}) AS src", args)[0]
            bounds = [_plain(row["lo"]), _plain(row["hi"])] if row["lo"] is not None else []
            result.append(dict(keys=keys, bounds=True, values=bounds))
            continue
        columns = [names[k] for k in keys]
        fields = ",".join(f"{col} AS v{i}" for i, col in enumerate(columns))
        valid = " AND ".join(f"{col} IS NOT NULL AND LENGTH(CAST({col} AS TEXT)) BETWEEN 1 AND 512" for col in columns)
        order = "1,2" if len(columns) == 2 else "1"
        rows = store._fetchall(db, f"SELECT DISTINCT {fields} FROM ({base}) AS src WHERE {valid} ORDER BY {order} LIMIT 501", args)
        values = [[str(row[f"v{i}"]) for i in range(len(columns))] for row in rows[:500]]
        result.append(dict(keys=keys, values=values, truncated=len(rows) > 500))
    return result


def _selected_rows(store, db, key, opts, ordered, params):
    # Re-read the actual page using its normal scope and order. The browser sends
    # only IDs and revisions. It cannot supply exported values or widen a query.
    page, size = opts.get("page",1), opts.get("size",50)
    records = opts["selection"]["records"]
    if (type(page) is not int or not 1 <= page <= 10**8 or type(size) is not int or not 1 <= size <= 500
            or not isinstance(records,list) or not 1 <= len(records) <= size):
        raise ValueError("请重新选择本页记录。")
    pick = set()
    for r in records:
        if (not isinstance(r,dict) or set(r)!={"id","version"} or type(r["id"]) not in (str,int)
                or type(r["version"]) is not int or r["id"] in pick):
            raise ValueError("记录编号或版本无效。")
        pick.add(r["id"])
    versions = {r["id"]:r["version"] for r in records}
    offset = (page-1)*size
    current = store._fetchall(db, "SELECT *"+ordered+" LIMIT ? OFFSET ?", (*params,size,offset))
    selected = []
    for i, row in enumerate(current):
        rid = _plain(row.get("id", f"{key}_{offset+i}"))
        if rid in versions:
            if rid not in pick or versions[rid]!=row.get("_version",1):
                raise ValueError("已选记录已变化，请刷新后重新选择。")
            pick.remove(rid)
            selected.append(row)
    if pick:
        raise ValueError("所选记录不在本页，请刷新后重新选择。")
    return selected


def query(store, key, opts, export=None, *, binding=None, event=None, projection=None):
    with transaction(store) as db:
        base, args, meta = _source(store, db, key, binding,event)
        if export or projection is not None:
            protected = set(meta.pop("_noExport",[])) | restricted(store,key,"exportField")
            if "export:"+key in getattr(store,"blocked",()) or "*" in protected:
                raise ValueError("当前成员没有来源导出权限。")
            meta["columns"]=[c for c in meta["columns"] if c["key"] not in protected
                             and (projection is None or c["key"] in projection)]
            if not meta["columns"]:
                raise ValueError("没有可输出字段。")
        denied = set(meta.pop("_noExport",[])) | restricted(store,key,"exportField")
        meta["canExport"] = "export:"+key not in getattr(store,"blocked",()) and "*" not in denied and any(
            col["key"] not in denied for col in meta["columns"])
        meta["canDelete"] = bool(meta.get("writable") and meta.get("revision") and not (
            restricted(store,key,"field") or restricted(store,key,"editField")))
        cols = meta["columns"]
        fields = meta.pop("_mappedKeys",None) or {c["key"]:c["key"] for c in cols}
        fields = {c["key"]:fields[c["key"]] for c in cols}
        names = {k:'"'+alias+'"' for k,alias in fields.items()}
        numbers = {c["key"] for c in cols if c["type"] == "number"}
        parts, params = [], list(args)
        ranges = {}
        searches = opts.get("searches", [])
        if not isinstance(searches, list) or len(searches) > 64:
            raise ValueError("字段搜索条件无效。")
        for search in [{"field": "", "value": opts.get("kw", "")}, *searches]:
            field = search.get("field") if isinstance(search, dict) else None
            if not isinstance(field, str) or (field and field not in names):
                raise ValueError("搜索字段不可用，请检查连线。")
            if "pairs" in search:
                parent, pairs = search.get("parent"), search["pairs"]
                if not (field and isinstance(parent, str) and parent in names and parent != field
                        and isinstance(pairs, list) and 1 <= len(pairs) <= 100
                        and all(isinstance(p, list) and len(p) == 2
                                and all(isinstance(v, str) and 1 <= len(v) <= 512 for v in p) for p in pairs)):
                    raise ValueError("请选择有效的上下级路径，最多 100 项。")
                # Keep the two keys together. Independent IN lists also match unselected cross-pairs.
                pair = f"({names[parent]} = ? AND {names[field]} = ?)"
                parts.append("(" + " OR ".join(pair for _ in pairs) + ")")
                for path in pairs:
                    for name, value in zip((parent, field), path):
                        if name in numbers:
                            value = float(value)
                            if not math.isfinite(value):
                                raise ValueError("数值选项无效。")
                        params.append(value)
                continue
            if "values" in search:
                values = search["values"]
                if not (field and isinstance(values, list) and 1 <= len(values) <= 100
                        and all(isinstance(v, str) and len(v) <= 512 for v in values)):
                    raise ValueError("请检查多选字段，最多选 100 项。")
                if field in numbers:
                    values = [float(v) for v in values]
                    if not all(math.isfinite(v) for v in values):
                        raise ValueError("数值选项无效。")
                parts.append(names[field] + " IN (" + ",".join("?" for _ in values) + ")")
                params.extend(values)
                continue
            if "maxValue" in search and "minValue" not in search:
                raise ValueError("区间缺少下限。")
            if "minValue" in search:
                minimum = search["minValue"]
                if field not in numbers or type(minimum) not in (int, float) or not math.isfinite(minimum):
                    raise ValueError("滑块需要数值字段和有效下限。")
                if search.get("slot") == "amount" and isinstance(search.get("owner"), str) and "maxValue" in search:
                    ranges[search["owner"], field] = len(parts), len(params)
                parts.append(names[field] + " >= ?")
                params.append(minimum)
                if "maxValue" in search:
                    maximum = search["maxValue"]
                    if type(maximum) not in (int, float) or not math.isfinite(maximum) or maximum < minimum:
                        raise ValueError("数值区间无效。")
                    parts.append(names[field] + " <= ?")
                    params.append(maximum)
                continue
            if "from" in search or "to" in search:
                start, end = search.get("from"), search.get("to")
                try:
                    valid = (field and field not in numbers and date.fromisoformat(start).isoformat() == start
                             and date.fromisoformat(end).isoformat() == end and start <= end)
                except (ValueError, TypeError):
                    valid = False
                if not valid:
                    raise ValueError("请检查日期字段及起止日期。")
                parts.append(f"SUBSTR(CAST({names[field]} AS TEXT), 1, 10) BETWEEN ? AND ?")
                params.extend([start, end])
                continue
            kw = str(search.get("value", "")).strip().lower()
            if kw:
                targets = [names[field]] if field else names.values()
                needle = "%" + kw.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
                parts.append("(" + " OR ".join(f"LOWER(CAST({n} AS TEXT)) LIKE ? ESCAPE '!'" for n in targets) + ")")
                params += [needle] * len(targets)
        for k, v in (opts.get("filters") or {}).items():
            if v != "" and k in names:
                parts.append(names[k] + "=?")
                params.append(float(v) if k in numbers else str(v))
        source = " FROM (" + base + ") AS src" + (" WHERE " + " AND ".join(parts) if parts else "")
        # Counts for the two period buttons share all filters except the period itself.
        period = opts.get("period")
        period_counts = None
        if period is not None:
            if (not isinstance(period, dict) or not isinstance(period.get("field"), str)
                    or not any(c["key"] == period["field"] and c["type"] == "date" for c in cols)
                    or not re.fullmatch(r"[0-9]{4}", str(period.get("year", ""))) or type(period.get("all")) is not bool):
                raise ValueError("请检查年度筛选字段和年份。")
            test = f"SUBSTR(CAST({names[period['field']]} AS TEXT), 1, 4)=?"
            year = str(period["year"])
            if not export:
                period_counts = store._fetchone(db, "SELECT COUNT(*) AS n, COUNT(CASE WHEN "+test+
                                                " THEN 1 END) AS yr"+source, (year, *params))
            if not period["all"]:
                source += (" AND " if parts else " WHERE ") + test
                parts.append(test)
                params.append(year)

        def profile_source(owner, field):
            if (owner, field) not in ranges:
                return source, params
            i, j = ranges[owner, field]
            rest = parts[:i]+parts[i+2:]
            sql = " FROM (" + base + ") AS src" + (" WHERE "+" AND ".join(rest) if rest else "")
            return sql, params[:j]+params[j+2:]

        sort = opts.get("sort") or {}
        order = []
        if opts.get("group") in names:
            order.append(names[opts["group"]])
        if sort.get("key") in names:
            order.append(names[sort["key"]] + (" DESC" if sort.get("dir") == "desc" else " ASC"))
        order.append("_cd_order" if meta.get("kind")=="connector" else "seq DESC" if key == "ds_projects" else '"id"' if "id" in names or meta.get("revision") else "1")
        ordered = source + " ORDER BY " + ",".join(order)
        if export:
            keys = [k for k in opts.get("keys", names) if k in names]
            if not keys:
                raise ValueError("请选择要导出的数据列。")
            labels = {c["key"]: c["label"] for c in cols}
            if "selection" in opts:
                sel = opts["selection"]
                if not isinstance(sel,dict) or set(sel) not in ({"total"},{"records"}):
                    raise ValueError("请选择本页记录或全部筛选结果。")
                if meta.get("kind")=="connector":
                    stamp = meta["dataset"]
                    if opts.get("snapshot") != [stamp.get("batch") or "",stamp.get("updatedAt") or "",stamp.get("revision")]:
                        raise ValueError("数据快照已变化，请刷新后重新选择。")
                elif key!="ds_projects" and not meta.get("revision"):
                    raise ValueError("当前来源不支持核对所选记录版本。")
                if "records" in sel:
                    selected = _selected_rows(store, db, key, opts, ordered, params)
                    return download(export, [labels[k] for k in keys], ([r[fields[k]] for k in keys] for r in selected))
                if (type(sel["total"]) is not int or sel["total"]<1 or sel["total"] !=
                        store._fetchone(db,"SELECT COUNT(*) AS n"+source,tuple(params))["n"]):
                    raise ValueError("筛选数量已变化，请刷新后重新确认。")
            cur = db.cursor()
            cur.execute(store._ph("SELECT "+",".join(names[k] for k in keys) + ordered), tuple(params))
            return download(export, [labels[k] for k in keys], ([r[fields[k]] for k in keys] for r in cur))
        aggs = ["COUNT(*) AS n"]
        targets = []
        for k, name in names.items():
            modes = ("sum","avg","min","max","distinct") if k in numbers else ("distinct",)
            for mode in modes:
                expr = f"COUNT(DISTINCT {name})" if mode == "distinct" else f"{mode}({name})"
                aggs.append(f"{expr} AS a{len(targets)}")
                targets.append((k, mode))
        missing = opts.get("missingField")
        if missing:
            if missing not in names:
                raise ValueError("请核对统计缺失值的字段键。")
            aggs.append(f"COUNT(*) - COUNT(NULLIF(TRIM(CAST({names[missing]} AS TEXT)), '')) AS missing_count")
        counts = store._fetchone(db, "SELECT "+",".join(aggs)+source, tuple(params))
        totals = {k:{} for k in names}
        for idx, (k, mode) in enumerate(targets):
            totals[k][mode] = _plain(counts["a"+str(idx)])
        if missing:
            totals[missing]["missing"] = counts["missing_count"]
        rankings = _rankings(store, db, opts.get("rankings", []), names, numbers, source, params)
        size = min(500, max(1, int(opts.get("size", 50))))
        page = min(max(1, int(opts.get("page", 1))), max(1, math.ceil(counts["n"]/size)))
        offset = (page-1)*size
        duplicate_keys = opts.get("duplicateKeys", [])
        if (not isinstance(duplicate_keys, list) or len(duplicate_keys)>8
                or any(not isinstance(k,str) or k not in names for k in duplicate_keys)):
            raise ValueError("重复值检查最多支持 8 个有效字段。")
        duplicates, extra = {}, []
        for k in dict.fromkeys(duplicate_keys):
            # Evaluate before LIMIT. Empty values are handled by their own rule.
            value = f"LOWER(TRIM(CAST({names[k]} AS TEXT)))"
            alias = "__cd_dup_"+str(len(extra))
            extra.append(f",CASE WHEN {value}<>'' THEN COUNT(*) OVER (PARTITION BY {value}) ELSE 0 END AS {alias}")
            duplicates[k] = []
        rows = store._fetchall(db, "SELECT *"+"".join(extra)+ordered+" LIMIT ? OFFSET ?", (*params, size, offset))
        clean = []
        for i, r in enumerate(rows):
            row = {k:_plain(r[alias]) for k,alias in fields.items()}
            row.update(id=_plain(r.get("id", f"{key}_{offset+i}")), _version=r.get("_version", 1))
            if key == "ds_projects":
                row["code"] = r["code"]
            for idx, k in enumerate(duplicates):
                if r["__cd_dup_"+str(idx)]>1:
                    duplicates[k].append(row["id"])
            clean.append(row)
        facets = {}
        for k in set(opts.get("facets", [])) & names.keys():
            facets[k] = [str(r["val"]) for r in store._fetchall(db,
                f"SELECT DISTINCT {names[k]} AS val FROM ({base}) AS src WHERE {names[k]} IS NOT NULL ORDER BY 1 LIMIT 500", args)]
        return dict(meta, id=key, engine=store.engine, defaultPinned={cols[0]["key"]:"left"}, sqlPreview="服务端分页",
                    rows=clean, total=counts["n"], page=page, size=size, totals=totals, facets=facets, rankings=rankings,
                    duplicates=duplicates, periodCounts=period_counts,
                    choiceSets=_choice_sets(store, db, opts.get("choiceSets", []), base, args, names, numbers, profile_source))


def download(fmt, labels, rows):
    out = io.BytesIO()
    if fmt == "csv":
        stream = io.TextIOWrapper(out, encoding="utf-8-sig", newline="")
        writer = csv.writer(stream)
        writer.writerow(labels)
        for row in rows:
            writer.writerow(["'"+v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v for v in row])
        stream.flush()
        return out.getvalue()
    ns = "http://schemas.openxmlformats.org/"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'<Types xmlns="{ns}package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        for file, kind, target in [("_rels/.rels","officeDocument","xl/workbook.xml"),("xl/_rels/workbook.xml.rels","worksheet","worksheets/sheet1.xml")]:
            z.writestr(file, f'<Relationships xmlns="{ns}package/2006/relationships"><Relationship Id="rId1" Type="{ns}officeDocument/2006/relationships/{kind}" Target="{target}"/></Relationships>')
        sheet = ns+"spreadsheetml/2006/main"
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{sheet}" xmlns:r="{ns}officeDocument/2006/relationships"><sheets><sheet name="台账" sheetId="1" r:id="rId1"/></sheets></workbook>')
        with z.open("xl/worksheets/sheet1.xml","w") as xml:
            xml.write(f'<worksheet xmlns="{sheet}"><sheetData>'.encode())
            def emit(row):
                cells = []
                for val in row:
                    val = _plain(val)
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        cells.append(f"<c><v>{val}</v></c>")
                    else:
                        text = escape(re.sub(r"[\x00-\x08\x0b-\x1f]", "", "" if val is None else str(val)))
                        cells.append(f'<c t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>')
                xml.write(("<row>"+"".join(cells)+"</row>").encode())
            emit(labels)
            for row in rows:
                emit(row)
            xml.write(b"</sheetData></worksheet>")
    return out.getvalue()


def route(store, method, suffix, body, actor):
    """Return None for unrelated API calls."""
    from .app import _json_response
    match = re.fullmatch(r"/api/v1/(models|ledger)(?:/([a-zA-Z0-9_-]+))?(?:/(csv|xlsx))?", suffix)
    if not match:
        return None
    kind, mid, export = match.groups()
    try:
        if kind == "models" and not mid and method == "GET":
            return _json_response(200, dict(ok=True, models=models(store)))
        data = json.loads(body or b"{}")
        if method != "POST" or not isinstance(data, dict):
            raise ValueError("请检查操作方式。")
        if mid and (export and "export:"+mid in getattr(store,"blocked",()) or
                    kind=="models" and not _writable(store,mid)):
            return _json_response(403,{"error":"当前成员没有该模型的操作权限。"})
        if kind == "models":
            if data.get("confirmed") is not True:
                raise ValueError("请先确认数据变更。")
            res = write_rows(store, mid, data, actor) if mid else define(store, data, actor)
        elif not mid:
            raise ValueError("请指定数据源。")
        elif data.get("rest") is True:
            if not any(s["id"] == mid and s["kind"] == "rest_api" for s in store.list_datasources()):
                raise ValueError("请选择已登记接口。")
            # Only the response returned by the upstream service is available.
            res = store.query_datasource(mid, rest_limit=100001)
            if len(res["rows"]) > 100000:
                raise ValueError("接口单次返回超过十万行，请改用数据库或缩小范围。")
            res["sqlPreview"] = "接口返回记录"
        elif export:
            mime = "text/csv" if export == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            return 200, mime, query(store, mid, data, export)
        else:
            res = query(store, mid, data)
        return _json_response(200, dict(ok=True, **res))
    except (ValueError, TypeError, AttributeError, KeyError, csv.Error) as exc:
        return _json_response(400, {"ok":False, "error":str(exc)})
