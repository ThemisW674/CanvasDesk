"""Compare design snapshots. The exported digest contains counts and instructions, never secrets or data."""
import hashlib
import json
from . import ledger
from .db import EDITOR_ASSETS


def mark(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()


def index(store,pages,app,sources,policy,library):
    result={"页面":{k:mark(v) for k,v in pages.items()},"菜单与布局":{"application":mark(app)},
            "接入器":{c["id"]:mark(c) for c in sources},"权限规则":{"policy":mark(policy)},
            "附属库":{"library":mark(library.get("current"))}}
    with ledger.transaction(store) as db:
        for kind,sql in (
            ("模型","SELECT id,name,fields FROM cd_models"),
            ("流程","SELECT id,name,definition FROM cd_flows"),
            ("关联视图","SELECT id,name,spec FROM cd_contracts WHERE kind='view'"),
            ("查询接口","SELECT id,name,spec FROM cd_contracts WHERE kind='api'"),
            ("积木","SELECT id,name,pack_json,enabled FROM cd_plugins"),
            ("配置与代码","SELECT id,category,name,payload_json FROM cd_assets")):
            group=result[kind]={}
            for row in store._fetchall(db,sql):
                if row.get("category") not in EDITOR_ASSETS:
                    group[row["id"]]=mark(row)
    return result


def compare(db,pid,mode,now):
    latest=db.execute("SELECT version,mode,environment,pages FROM releases WHERE project=? ORDER BY version DESC LIMIT 1",
                      (pid,)).fetchone()
    version=latest["version"] if latest else 0
    before=json.loads(latest["environment"] or "{}").get("inventory") if latest else {}
    summary=[]
    if before is None:
        before={"页面":{k:mark(v) for k,v in json.loads(latest["pages"]).items()}}
        summary.append("上个版本缺少完整索引，仅比较页面。")
    for kind,group in now.items():
        if latest and kind not in before:
            continue
        old=before.get(kind,{})
        add=len(group.keys()-old.keys())
        remove=len(old.keys()-group.keys())
        changed=sum(group[key]!=old[key] for key in group.keys()&old.keys())
        if add+changed+remove:
            details=[label+str(n) for label,n in (("新增 ",add),("修改 ",changed),("移除 ",remove)) if n]
            summary.append(kind+" · "+"，".join(details))
    if latest and latest["mode"]!=mode:
        summary.append("发布数据方式已变更。")
    separate=bool(latest and (latest["mode"]=="link")!=(mode=="link"))
    plan=[]
    if separate:
        plan.append("共享与独立储存不能直接互换，请另选新的运行目录。")
    elif version:
        plan.extend(["先备份原运行目录及业务数据库，在新包执行 python -B -m server.launch --check-upgrade。",
                     "等待运行与排队任务结束，停止旧应用，沿用原目录启动新版。升级不重新导入附带的数据。"])
    else:
        plan.append("首次安装请选择独立目录，核对凭据和本地管理员。")
    if mode=="link":
        plan.append("确认原项目标识及调度归属。共用模式的业务修改将同步。")
    if any(s.startswith(("接入器","流程","配置与代码","积木")) for s in summary):
        plan.append("复核接入器、代码版本和运行计划，先试取并比对最近有效批次。")
    if any(s.startswith(("查询接口","权限规则","关联视图")) for s in summary):
        plan.append("用普通成员核对范围、导出字段和查询结果。")
    plan.append("核对首页、关键统计和管理入口，再按需启用自动执行。")
    if version and not separate:
        plan.append("如需回退，在曾安装的兼容旧包内核对 --check-upgrade，再确认 --rollback-from "+str(version+1)+" --confirm。")
    return dict(base=version,version=version+1,changes=summary or ["没有检测到配置差异。"],steps=plan,
                check=mark([version,mode,now]))


def notes_text(notes):
    return "\n".join(["版本 v"+str(notes["version"])+"  ·  对比 v"+str(notes["base"]),"",
                      *notes["changes"],"","运行与升级",*("%d. %s"%(i,line) for i,line in enumerate(notes["steps"],1))])

def metadata(db,pages):
    """Admin-only names and field signatures. No source bodies, endpoints or field values."""
    titles={"页面":{key:page.get("name") or key for key,page in pages.items()}}
    for kind,table in (("配置与代码","cd_assets"),("流程","cd_flows"),("积木","cd_plugins"),
                       ("模型","cd_models"),("接入器","cd_connector_adapters")):
        titles[kind]=dict(db.execute("SELECT id,name FROM "+table))
    for key,kind,name in db.execute("SELECT id,kind,name FROM cd_contracts"):
        titles.setdefault("查询接口" if kind=="api" else "关联视图",{})[key]=name
    models={key:[{k:f.get(k) for k in ("key","label","type","required")} for f in json.loads(raw)]
            for key,raw in db.execute("SELECT id,fields FROM cd_models")}
    return dict(titles=titles,models=models)


def compatibility(db,pid,mode,meta,warnings,setup):
    from . import migrations
    previous=db.execute("SELECT mode,environment FROM releases WHERE project=? ORDER BY version DESC LIMIT 1",
                        (pid,)).fetchone()
    if not previous:
        return
    if (previous["mode"]=="link")!=(mode=="link"):
        warnings.append("原库和独立库不能就地互换，请保留原目录并另选空目录。")
    baseline=json.loads(previous["environment"] or "{}").get("design")
    if not baseline:
        setup.append("旧版没有字段签名，请在目标电脑运行升级检查后再切换。")
        return
    affected=[]
    for key,prior in baseline["models"].items():
        current=meta["models"].get(key)
        name=meta["titles"]["模型"].get(key) or baseline["titles"]["模型"].get(key) or key
        if current is None:
            affected.append(name+" 已移除，运行库仍有记录时无法升级")
            continue
        forward=migrations.compare({"fields":json.dumps(prior)},current)
        backward=migrations.compare({"fields":json.dumps(current)},prior)
        if forward["incompatible"]:
            affected.append(name+" 的字段类型或必填规则不兼容，不能直接升级")
        if backward["incompatible"] or forward["hidden"] or forward["added"]:
            affected.append(name+" 字段范围变化，回退前请在副本中试读新旧记录")
    warnings.extend(affected)


def version_diff(db,pid,first,second):
    """Compare two immutable snapshots, keeping hashes and arbitrary content on the server."""
    if any(type(v) is not int or not 0<v<2**63 for v in (first,second)) or first==second:
        raise ValueError("请选择两个不同的发布版本。")
    def load(version):
        row=db.execute("SELECT pages,environment,mode FROM releases WHERE project=? AND version=?",(pid,version)).fetchone()
        if not row:
            raise ValueError("所选版本不存在。")
        pages=json.loads(row["pages"])
        env=json.loads(row["environment"] or "{}")
        index=env.get("inventory",{"页面":{key:mark(page) for key,page in pages.items()}})
        design=env.get("design",{})
        labels=design.get("titles",{})
        if "models" in design:
            index["模型字段"],labels["模型字段"]={},{}
            types={"number":"数字","date":"日期","text":"文本","boolean":"布尔值"}
            for model,fields in design["models"].items():
                for field in fields:
                    ref=mark([model,field["key"]])
                    index["模型字段"][ref]=mark(field)
                    suffix=" · 必填" if field.get("required") else ""
                    labels["模型字段"][ref]=labels["模型"][model]+" / "+str(field["label"])+" · "+types.get(field["type"],field["type"])+suffix
        labels["页面"]={k:p.get("name") or k for k,p in pages.items()}
        index["页面积木"]={}
        labels["页面积木"]={}
        for key,p in pages.items():
            for order,b in enumerate(p.get("blocks",[])):
                ref=mark([key,b.get("id")])
                index["页面积木"][ref]=mark([order,b])
                labels["页面积木"][ref]=str(labels["页面"][key])+" / "+str(b.get("title") or b.get("type"))
        return index,labels,row["mode"]
    old,a,x=load(first)
    new,b,y=load(second)
    changes=[]
    if x!=y:
        changes.append(dict(kind="数据方式",before=x,after=y,state="修改"))
    for kind in sorted(old.keys() & new.keys()):
        for key in sorted(old[kind].keys() | new[kind].keys()):
            if old[kind].get(key)==new[kind].get(key):
                continue
            left=key in old[kind]
            right=key in new[kind]
            def title(labels):
                return str(labels.get(kind,{}).get(key) or key)[:120]
            changes.append(dict(kind=kind,before=title(a) if left else "",after=title(b) if right else "",
                                state="新增" if not left else "移除" if not right else "修改"))
    return dict(changes=changes,partial="模型字段" not in old or "模型字段" not in new)


def dependencies(db,pages,library,addons=None):
    """Read saved references, not a browser's currently mounted folders."""
    from . import flows, tasks
    from .registry import library_files
    from .connectors import PREFIX, source_refs
    names={"ds_projects":"项目主台账"}
    for table in ("cd_models","cd_datasources","cd_contracts"):
        names.update(db.execute("SELECT id,name FROM "+table))
    names.update({PREFIX+k:v for k,v in db.execute("SELECT id,name FROM cd_connector_adapters")})
    refs=[]
    def add(kind,name,owner,page="",problem=""):
        refs.append(dict(kind=kind,name=str(name)[:100],owner=str(owner)[:100],page=page,problem=problem))
    plugins={p:dict(id=p,name=name,pack=json.loads(raw),enabled=bool(enabled))
             for p,name,raw,enabled in db.execute("SELECT id,name,pack_json,enabled FROM cd_plugins")}
    codes=tasks.blocks(pages,db)
    from .db import CanvasStore
    actions=flows.installed_services(plugins.values())
    for disabled in CanvasStore.disabled_interfaces(db):
        actions.pop(disabled,None)
    definitions=list(db.execute("SELECT id,name,definition FROM cd_flows"))
    flow_names={k:name for k,name,_ in definitions}
    revisions=dict(db.execute("SELECT id,revision FROM cd_flows"))
    def edge(action,owner,pid,control=None):
        if isinstance(action,str) and action.startswith("flow:"):
            target=action[5:]
            problem="" if target in flow_names else "请重新选择流程"
            if not problem and control and flows.board_stale(control,revisions.get(target)):
                problem="流程已更新，请在看板设置中重新确认"
            add("流程",flow_names.get(target,"未找到流程"),owner,pid,problem)
        elif isinstance(action,str) and action.startswith("page:"):
            target=action[5:]
            add("页面",pages.get(target,{}).get("name") or target,owner,pid,"" if target in pages else "请重新选择页面")
    manifest={}
    try:
        files=library["files"] if library else library_files()
        manifest=json.loads(files["registry.json"])
        packs={i["id"] for section in manifest["runtime"]["catalogs"] if section["file"] in files
               for i in json.loads(files[section["file"]])["items"]}
    except (KeyError,OSError,ValueError,TypeError):
        packs=set()
    known=[manifest.get("registryId"),*manifest.get("runtime",{}).get("replaces",[])]
    for pid,page in pages.items():
        title=str(page.get("name") or pid)
        for link in page.get("links") or []:
            for step in link.get("steps") or []:
                edge(step.get("action"),title+" / 连线",pid)
        for block in page.get("blocks",[]):
            cfg=block.get("config") or {}
            key=block.get("type")
            name=block.get("title") or key
            source=cfg.get("folderId")
            plugin=cfg.get("pluginId")
            if source or cfg.get("externalView") or cfg.get("visualView"):
                issue=""
                if source in (addons or {}):
                    if not addons[source] or plugin not in addons[source].items:
                        issue="请恢复本机附属包或重新绑定"
                elif source and source not in known:
                    issue="来自本地目录，运行包未包含该目录"
                elif plugin and plugin not in packs:
                    issue="附属库中找不到该插件"
                elif key not in ("custom-code","template-html","chart-deck") and key not in manifest.get("capabilities",{}):
                    issue="当前库未提供此积木"
                add("附属积木",name,title,pid,issue)
            elif plugin:
                add("插件",name,title,pid,"" if plugins.get(plugin,{}).get("enabled") else "插件未启用或已移除")
            elif key=="custom-code":
                add("代码",name,title,pid)
            for _,source_key in source_refs(cfg):
                missing=source_key.startswith(("md_","view_",PREFIX)) and source_key not in names
                add("数据",names.get(source_key,source_key),title+" / "+str(name),pid,"请重新绑定数据源" if missing else "")
            for control in flows.page_actions(block):
                edge(control.get("action"),title+" / "+str(control.get("label") or name),pid,control)
        for group in page.get("groups",[]):
            if isinstance(group,dict) and group.get("recipe"):
                add("组合",group.get("title") or group.get("name") or "未命名组合",title,pid)
    for _,title,raw in definitions:
        for n in flows.read_spec(json.loads(raw))["nodes"]:
            kind,action=n.get("type"),n.get("action")
            if kind=="code":
                add("流程代码",codes.get(action,["已失效的代码"])[0],title,problem="" if action in codes else "需重新绑定代码版本")
            elif kind=="service":
                add("服务",actions.get(action,"已失效的服务"),title,problem="" if action in actions else "需重新启用或绑定")
            elif n.get("source"):
                add("数据",names.get(n["source"],n["source"]),title)
    return dict(items=refs,version=manifest.get("registryVersion",""))
