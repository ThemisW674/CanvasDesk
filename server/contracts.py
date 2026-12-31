"""Read-only published views and endpoints. All projections use the caller's scoped ledger."""
import json
import re
import secrets

from . import ledger
from .db import utc_now_iso


def unpack(row):
    return dict(json.loads(row["spec"]),id=row["id"],kind=row["kind"],name=row["name"],revision=row["revision"])


def get(store,db,key,kind):
    row=store._fetchone(db,"SELECT * FROM cd_contracts WHERE id=? AND kind=?",(key,kind))
    if not row:
        raise ValueError("找不到已保存的视图或接口。")
    return unpack(row)


def inventory(store,kind=None):
    with ledger.transaction(store) as db:
        return [unpack(r) for r in store._fetchall(db,"SELECT * FROM cd_contracts ORDER BY name,id")
                if not kind or r["kind"]==kind]


def view_sources(store):
    return [dict(id=r["id"],name=r["name"],kind="relation",writable=False) for r in inventory(store,"view")]


def sources(store):
    return {spec[k] for spec in inventory(store) for k in ("parent","detail","source") if k in spec}


def source(store,db,key,event=None,allow_view=False):
    if not isinstance(key,str) or not (key.startswith(("md_","ds_conn_")) or allow_view and key.startswith("view_")):
        raise ValueError("请选择已登记的项目模型或采集快照。")
    return ledger._source(store,db,key,event=event)


def fusion(store,db,item,event=None):
    """Validate cardinality and enforce both underlying scopes before joining."""
    if item["parent"]==item["detail"] or item["join"] not in ("left","inner") or item["one"] not in ("parent","detail"):
        raise ValueError("请选择两个不同的来源、关联方式和唯一侧。")
    sql,params,keys,projection,columns,no_export=[],[],[],[],[],[]
    visible=set()
    for side,prefix in (("parent","p"),("detail","d")):
        key=item[side]
        raw,args,meta=source(store,db,key,event)
        fields={c["key"]:c for c in meta["columns"]}
        aliases=meta.get("_mappedKeys",{})
        match=item[side+"Key"]
        if not isinstance(match,str) or match not in fields:
            raise ValueError("关联字段不可见或已失效。")
        datatype=fields[match]["type"]
        if keys and datatype!=first_type:
            raise ValueError("两侧关联字段的类型需相同。")
        first_type=datatype
        col='"'+aliases.get(match,match)+'"'
        if item["one"]==side:
            check=f'SELECT 1 AS n FROM ({raw}) AS u GROUP BY {col} HAVING COUNT(*)>1 OR {col} IS NULL LIMIT 1'
            if store._fetchone(db,check,args):
                raise ValueError("关联的唯一侧有重复或空键，已停止以避免重复统计。")
        sql.append(f"({raw}) AS {prefix}")
        params.extend(args)
        keys.append(prefix+"."+col)
        blocked=ledger.restricted(store,key,"exportField")
        if "export:"+key in getattr(store,"blocked",()) or match in blocked:
            no_export.append("*")
        for k,c in fields.items():
            name=prefix+"_"+k
            visible.add(name)
            if name not in item["columns"]:
                continue
            projection.append(f'{prefix}."{aliases.get(k,k)}" AS "{name}"')
            columns.append(dict(c,key=name,label=("主表 · " if prefix=="p" else "明细 · ")+c["label"]))
            if k in blocked:
                no_export.append(name)
    if not columns or not set(item["columns"])<=visible and not getattr(store,"blocked",()):
        raise ValueError("请检查关联视图的可见字段。")
    join=" LEFT JOIN " if item["join"]=="left" else " INNER JOIN "
    query="SELECT CAST(p.id AS TEXT)||':'||COALESCE(CAST(d.id AS TEXT),'') AS id,"+",".join(projection)
    query+=" FROM "+join.join(sql)+" ON "+"=".join(keys)
    return query,tuple(params),dict(name=item["name"],columns=columns,kind="relation",revision=item.get("revision",1),
                                   writable=False,_noExport=no_export)


def validate(store,db,item):
    cols=item.get("columns")
    if not isinstance(cols,list) or not 1<=len(cols)<=64 or any(not isinstance(k,str) for k in cols) or len(set(cols))!=len(cols):
        raise ValueError("选择 1 至 64 个不重复的输出字段。")
    if item["kind"]=="view":
        sql,args,meta=fusion(store,db,item)
        count=store._fetchone(db,"SELECT COUNT(*) AS n FROM ("+sql+") AS v",args)["n"]
        return dict(count=count,fields=meta["columns"])
    _,_,meta=source(store,db,item["source"],allow_view=True)
    if not set(cols)<={f["key"] for f in meta["columns"]}:
        raise ValueError("接口字段不存在或超出可见范围。")
    if type(item["limit"]) is not int or not 1<=item["limit"]<=500 or type(item["enabled"]) is not bool:
        raise ValueError("请核对接口开关与单页上限 1 到 500。")
    return dict(fields=[f for f in meta["columns"] if f["key"] in cols])


def design(store,req,actor,save=False):
    name=str(req.get("name","")).strip()
    kind=req.get("kind")
    if not 1<=len(name)<=60 or re.search(r'[<>]',name) or kind not in ("view","api"):
        raise ValueError("请填写视图或接口名称。")
    editing=bool(req.get("id"))
    if kind=="view":
        key=req.get("id") or "view_"+secrets.token_hex(8)
        props=("parent","parentKey","detail","detailKey","join","one","columns")
    else:
        slug=req.get("slug","")
        if not isinstance(slug,str) or not re.fullmatch("[a-z][a-z0-9_]{0,39}",slug):
            raise ValueError("路径请用小写字母开头，限英文、数字和下划线。")
        key="api_"+slug
        props=("slug","enabled","source","columns","limit")
    if editing and req["id"]!=key:
        raise ValueError("修改接口不能替换路径。")
    spec={k:req.get(k) for k in props}
    raw=json.dumps(spec,ensure_ascii=False)
    with ledger.transaction(store,save) as db:
        report=validate(store,db,dict(spec,name=name,kind=kind))
        if not save:
            return report
        if editing:
            changed=store._execute(db,"UPDATE cd_contracts SET name=?,spec=?,revision=revision+1 WHERE id=? AND kind=? AND revision=?",
                                   (name,raw,key,kind,req.get("revision")))
        else:
            changed=store._execute(db,"INSERT INTO cd_contracts VALUES(?,?,?,1,?) ON CONFLICT DO NOTHING",(key,kind,name,raw))
        if not changed:
            raise ValueError("标识已存在或定义已更新，请刷新。")
        store._insert_audit(db,utc_now_iso(),actor,kind+".save",key,[key],name)
        return get(store,db,key,kind)


def invoke(store,slug,params,who):
    if "api:"+slug in who.get("blocked",()) or "export" not in who["permissions"]:
        raise ValueError("当前身份未获接口与导出授权。")
    with ledger.transaction(store) as db:
        item=get(store,db,"api_"+slug,"api")
    if not item["enabled"]:
        raise ValueError("该接口未启用。")
    if not isinstance(params,dict) or set(params)-{"filters","page","size","sort"}:
        raise ValueError("只接受分页、排序与固定字段筛选。")
    filters=params.get("filters",{})
    sort=params.get("sort",{})
    page=params.get("page",1)
    size=params.get("size",item["limit"])
    if (not isinstance(filters,dict) or not set(filters)<=set(item["columns"]) or not isinstance(sort,dict)
            or sort and sort.get("key") not in item["columns"] or type(page) is not int or page<1
            or type(size) is not int or not 1<=size<=item["limit"]):
        raise ValueError("请核对允许字段和页大小。")
    result=ledger.query(store,item["source"],dict(filters=filters,page=page,size=size,sort=sort),projection=item["columns"])
    visible={f["key"] for f in result["columns"]}
    if not set(filters)<=visible or sort and sort.get("key") not in visible:
        raise ValueError("不可使用受限字段筛选。")
    return dict(version=item["revision"],page=result["page"],total=result["total"],
                rows=[{k:r[k] for k in item["columns"] if k in visible} for r in result["rows"]])
