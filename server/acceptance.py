"""Exercise the real ledger on generated records. This module never receives a project store."""
from contextlib import closing
from datetime import date

from . import ledger
from .db import CanvasStore, VALID_CATEGORIES, VALID_STATUSES, VALID_TEAMS


def fields_of(items):
    if (not isinstance(items,list) or not 1<=len(items)<=50 or
            any(not isinstance(f,dict) or set(f)-{"key","type","required"} or
                not isinstance(f.get("key"),str) or not isinstance(f.get("type"),str) or
                type(f.get("required",False)) is not bool for f in items)):
        raise ValueError("请提供表格的字段键、类型和必填标记。")
    return ledger.model_schema(dict(name="验收样表",fields=[dict(f,label=f["key"]) for f in items]))[1]


def sample(fields,i,grouped=()):
    year=date.today().year-(i%3==0)
    return {f["key"]:{"text":("类型 "+"ABC"[i%3]) if f["key"] in grouped else f"样例 {i+1}", "number":100+25*i+n,
            "date":f"{year}-01-{i+1:02d}", "boolean":"是" if i%2 else "否"}[f["type"]]
            for n,f in enumerate(fields)}


def project_row(i):
    return dict(name=f"样例项目_{i}",org="小组"+str(i%3),budget=100+i*25,actual=25+5*i,metric=10+i,
                cycle="Q"+str(1+i%4),grade=("A","A+","B+")[i%3],category=VALID_CATEGORIES[i%3],
                status=VALID_STATUSES[i%3],team=VALID_TEAMS[i%3],dueDate=f"2026-03-{i+1:02d}")


def probe_write(db,key,fields):
    """Insert, read, update, reject a stale writer, verify invalid input and remove only the trial row."""
    projects=key=="ds_projects"
    def snapshot():
        return {r["id"]:r for r in ledger.query(db,key,{})["rows"]}

    def write(op,record,values=None):
        if projects:
            payload=dict(values or {})
            if record:
                payload.update(id=record["id"],_version=record["_version"])
            result=db.execute_write_action("write:projects."+op,payload,[record["id"]] if record else [],"验收")
            return result["ok"]
        req=dict(op="insert" if op=="create" else op,revision=1)
        if record:
            req["records"]=[dict(id=record["id"],version=record["_version"],data=values)]
        else:
            req["rows"]=[values]
        try:
            return ledger.write_rows(db,key,req,"验收")["count"]==1
        except ValueError:
            return False

    first,second=(project_row(i) if projects else sample(fields,i) for i in (6,7))
    before=snapshot()
    if not write("create",None,first):
        return "insert"
    added=snapshot()
    new=set(added)-set(before)
    if len(new)!=1:
        return "read"
    uid=new.pop()
    old=added[uid]
    if any(old.get(k)!=v for k,v in first.items()):
        return "read"
    if not write("update",old,second):
        return "update"
    current=snapshot()
    changed=current.get(uid,{})
    if (changed.get("_version")!=old["_version"]+1 or any(changed.get(k)!=v for k,v in second.items())):
        return "update"
    if write("update",old,first) or snapshot()!=current:
        return "conflict"
    if projects:
        rejected=not write("create",None,dict(first,budget=-1))
    else:
        field=next((f for f in fields if f.get("required")),fields[0])
        invalid=dict(first,**{field["key"]:"" if field.get("required") else "x"*4001})
        try:
            ledger.write_rows(db,key,dict(op="insert",revision=1,rows=[first,invalid]),"验收")
            rejected=False
        except ValueError:
            rejected=True
    if not rejected or snapshot()!=current:
        return "validation"
    if not write("delete",changed) or snapshot()!=before:
        return "delete"
    return "passed"


def probe_mapping(db,index,target,rows):
    # The caller can map column keys only. The input is always one of this run's six generated rows.
    if not isinstance(target,dict) or set(target)!={"fields","mapping"} or not isinstance(target["mapping"],dict):
        raise ValueError("请提供目标字段及来源键。")
    fields=fields_of(target["fields"])
    mapping=target["mapping"]
    if not mapping or any(not isinstance(k,str) or k not in rows[0] for k in mapping.values()):
        return "field"
    if set(mapping)-{f["key"] for f in fields}:
        return "field"
    key=f"md_result{index}"
    with ledger.transaction(db,True) as tx:
        ledger.insert_model(db,tx,key,"验收写入"+str(index),fields,"验收")
    data=[{k:r[v] for k,v in mapping.items()} for r in rows]
    try:
        ledger.write_rows(db,key,dict(op="insert",revision=1,rows=data),"验收")
    except ValueError:
        return "validation"
    actual=ledger.query(db,key,{})["rows"]
    keys=[f["key"] for f in fields]
    def values(row):
        return tuple(row.get(k) for k in keys)
    return "passed" if sorted(map(values,actual))==sorted(map(values,data)) else "read"


def exercise(spec, *, summary=None):
    # Only structural descriptors are accepted. No connection, record, query text or action can be supplied.
    if (not isinstance(spec,dict) or set(spec)-{"kind","fields","probes","rankings","write","mappings"}
            or spec.get("kind") not in ("projects","model") or type(spec.get("write")) is not bool):
        raise ValueError("验收仅支持内置项目表和本地模型结构。")
    probes=spec.get("probes",[])
    ranks=spec.get("rankings",[])
    mappings=spec.get("mappings",[])
    if not isinstance(mappings,list) or len(mappings)>8:
        raise ValueError("单表最多检查 8 个写入映射。")
    if (not isinstance(probes,list) or len(probes)>32 or not isinstance(ranks,list) or len(ranks)>8 or
        any(not isinstance(p,dict) or set(p)!={"kind","field"} or p["kind"] not in ("search","filter","year","range")
            or not isinstance(p["field"],str) for p in probes)):
        raise ValueError("验收查询无效，单表最多检查 32 个条件和 8 种排名。")
    builtin=spec["kind"]=="projects"
    if builtin and "fields" in spec:
        raise ValueError("内置项目表使用固定字段。")
    fields=[] if builtin else fields_of(spec.get("fields"))
    db=CanvasStore(":memory:",seed_demo=False)
    with closing(db._connect()):
        ledger.initialize(db)
        if builtin:
            key="ds_projects"
            for i in range(6):
                if not db.execute_write_action("write:projects.create",project_row(i),[],"验收")["ok"]:
                    raise ValueError("项目表样例未创建。")
        else:
            key="md_preview"
            with ledger.transaction(db,True) as tx:
                ledger.insert_model(db,tx,key,"验收样表",fields,"验收")
            grouped={p["field"] for p in probes if p["kind"]=="filter"}
            grouped.update(r["groupBy"] for r in ranks if isinstance(r,dict) and isinstance(r.get("groupBy"),str))
            ledger.write_rows(db,key,dict(op="insert",revision=1,rows=[sample(fields,i,grouped) for i in range(6)]),"验收")
        base=ledger.query(db,key,{})
        rows=base["rows"]
        keys={c["key"] for c in base["columns"]}
        def batch(**params):
            reply=ledger.query(db,key,dict(params,rankings=ranks))
            return dict(total=reply["total"],ids=[row["id"] for row in reply["rows"]],
                        totals=reply["totals"],rankings=reply["rankings"],period=reply["periodCounts"])
        results=[]
        for case in probes:
            field=case["field"]
            if field not in keys and (field or case["kind"]!="search"):
                results.append(dict(error="field"))
                continue
            if case["kind"]=="range":
                if not all(type(row.get(field)) in (float,int) for row in rows):
                    results.append(dict(error="number"))
                    continue
                values=sorted(row[field] for row in rows)
                bounds=dict(minValue=values[1],maxValue=values[-2])
                results.append(dict(bounds=bounds,batch=batch(searches=[dict(field=field,**bounds)])))
                continue
            if case["kind"]=="year":
                current=dict(field=field,year=date.today().year,all=False)
                results.append(dict(batch=batch(period=current),restored=batch(period=dict(current,all=True))))
                continue
            column=field or ("name" if builtin else fields[0]["key"])
            raw=rows[0][column]
            value=str(int(raw) if isinstance(raw,float) and raw.is_integer() else raw)
            if case["kind"]=="filter":
                hit=batch(filters={field:value})
            else:
                hit=batch(searches=[dict(field=field,value=value)])
            results.append(dict(value=value,batch=hit))
        page=batch(page=2,size=2)
        empty=batch(kw="no_match_8bd6")
        cleared=batch()
        computed={}
        if summary:
            from . import flows
            for node in summary:
                if node["type"]=="summary":
                    flows.step(db,dict(node,source=key),computed,"","验收",{})
        return dict(rows=rows,page=page,empty=empty,cleared=cleared,results=results,**({"computed":computed} if summary else {}),
                    mappings=[probe_mapping(db,i,m,rows) for i,m in enumerate(mappings)],
                    write=probe_write(db,key,fields) if spec["write"] else "skipped")
