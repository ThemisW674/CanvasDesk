"""Data plans expand to existing native blocks and links. No records or executable settings."""
from datetime import date
import json
import math
import re
import secrets

KEY = {"type":"string","pattern":"^[a-z][a-z0-9_]{0,39}$"}
FIELD = {"type":"object","required":["key","label","type"],"additionalProperties":False,
         "properties":{"key":KEY, "label":{"type":"string","maxLength":40},
                       "type":{"enum":["text","number","date","boolean"]},"required":{"type":"boolean"}}}
MODELS = {"type":"array","minItems":1,"maxItems":4,"items":{
    "type":"object","required":["alias","name","fields"],"additionalProperties":False,"properties":{
        "alias":KEY,"name":{"type":"string","maxLength":60},
        "fields":{"type":"array","minItems":1,"maxItems":50,"items":FIELD}}}}
OPS = ("eq", "ne", "empty", "filled", "gt", "gte", "lt", "lte")
WHEN = {"type":"object","required":["field","op"],"additionalProperties":False,"properties":{
    "field":KEY,"op":{"enum":list(OPS)},"value":{"type":"string","maxLength":120},
    "message":{"type":"string","maxLength":100}}}
JUMP = {"type":"object","required":["label","to","sourceField","targetField"],"additionalProperties":False,
        "properties":{"label":{"type":"string","maxLength":40},"to":{"type":"string"},
                      "sourceField":KEY,"targetField":KEY,"when":WHEN}}
COLUMN_LAYOUT = {"type":"array","maxItems":50,"items":{
    "type":"object","required":["field"],"additionalProperties":False,"properties":{
        "field":KEY,"width":{"type":"integer","minimum":40,"maximum":420},"pinned":{"type":"boolean"},
        "view":{"enum":["plain","tag","percent","lines"]},"detail":KEY}}}
FILTER_VIEWS = ["select","segments","radio","multi","switch","tags","range"]
PRESENTATION = {"type":"object","additionalProperties":False,"required":["mode"],"properties":{
    "mode":{"enum":["sheet","lanes","intake"]},"combined":{"type":"boolean"},"period":KEY,
    "tab":{"type":"string","maxLength":24},"newLabel":{"type":"string","maxLength":24},
    "menuGroup":{"type":"string","maxLength":24},"decimalFields":{"type":"array","maxItems":50,"items":KEY},
    "fixedLeft":{"type":"integer","minimum":0,"maximum":960},
    "split":{"type":"integer","minimum":3,"maximum":9},
    "gap":{"type":"integer","minimum":0,"maximum":28},
    "padding":{"type":"integer","minimum":0,"maximum":28},
    "radius":{"type":"integer","minimum":0,"maximum":24},
    "lanes":{"type":"array","minItems":2,"maxItems":3,"items":{
        "type":"object","required":["value","label"],"additionalProperties":False,
        "properties":{"value":{"type":"string","maxLength":60},"label":{"type":"string","maxLength":40},
                      "columnLayout":COLUMN_LAYOUT,"columns":{"type":"array","minItems":1,"maxItems":50,"uniqueItems":True,"items":KEY}}}}
}}
FORMAT = {"type":"object","required":["label","color","field","op"],"additionalProperties":False,"properties":{
    "label":{"type":"string","maxLength":24},"field":KEY,"op":{"enum":[*OPS,"duplicate","contains"]},
    "value":{"type":"string","maxLength":80},"color":{"type":"string","pattern":"^#[0-9a-fA-F]{6}$"},
    "target":{"type":"string"},"blend":{"type":"boolean"},"enabled":{"type":"boolean"}}}
LEDGER = {"type":"object","required":["source","columns"],"additionalProperties":False,"properties":{
    "columnLayout":COLUMN_LAYOUT,"filterView":{"enum":FILTER_VIEWS},
    "loadingView":{"enum":["status","spinner","skeleton"]},"recordView":{"enum":["table","cards","list"]},
    "formatRules":{"type":"array","maxItems":16,"items":FORMAT},
    "source":KEY,"columns":{"type":"array","minItems":1,"maxItems":50,"items":KEY,"uniqueItems":True},
    "search":KEY,"filter":KEY,"total":KEY,"chart":{"type":"boolean"},"jump":JUMP,"presentation":PRESENTATION}}
USAGE = ("仅当 structure 中有 data 键时能规划数据工作台。空数组仅允许新建，已有模型只能用 data 里勾选的 id。"
         "plan_site 顶层可加 models:[{alias,name,fields:[{key,label,type,required}]}]，最多新建 4 张空表。"
         "alias 和 key 用小写字母开头的英文键，类型 text/number/date/boolean，required 布尔可省略。"
         "每页可用 ledger 取代 sections，例 {source:'orders',columns:['code','kind','fee'],search:'code',filter:'kind',total:'fee'}。"
         "source 是新表 alias 或勾选的模型 id。只用显示列做搜索、筛选和数值合计，三项均可省略。filter 默认生成排名，chart:false 可关闭。"
         "ledger.presentation 可选 {mode,gap:12,padding:14,radius:10}。mode=sheet 铺满台账，lanes 并排队列，intake 左选右录。"
         "presentation.combined=true 可将可编辑工具栏与指标贴边组合，附加表格/卡片切换，允许 tab、menuGroup、newLabel、decimalFields。sheet 可用 period 指定本年度/全部日期字段。"
         "ledger 与 lanes 中每栏可附 columnLayout:[{field,width:58,pinned:true,view:'tag'}]，宽度 40–420，按 columns 排序。"
         "view 可为 plain/tag/percent/lines，lines 可用 detail 指定副行可见列。左选右录可选 presentation.fixedLeft 像素宽度。"
         "ledger.filterView 为 select/segments/radio/multi/switch/tags/range，range 仅用于数字。"
         "recordView 为 table/cards/list，loadingView 为 status/spinner/skeleton。"
         "ledger.formatRules 为至多 16 项 {field,op,label,color,value?,target?,blend?,enabled?}。颜色为六位 HEX，target 默认整行或填列键，blend 叠加下一种色。"
         "empty/filled/duplicate 免填比较值，eq/ne/contains/gt/gte/lt/lte 须填 value 字符串。只允许已授权的字段。"
         "gap 和 padding 为 0–28，radius 为 0–24。后两种要有文本 filter，可指定 split 为左栏 3–9 列。"
         "lanes 还须传 lanes:[{label,value,columns?},...]，2 或 3 个互异文本值，按 filter 等值分栏，第三栏为折叠区。仅用用户明确给出的值。"
         "分栏不用跳转、排名。intake 按 filter 分组操作同一模型，导入仍须用户确认。勿编造工作流或输入脚本。"
         "ledger 可加 jump:{label,to,sourceField,targetField,when}。to 为同一方案中的另一台账页 id，关联字段须可见且同类型。"
         "when 可省略。设条件时用 {field,op,value,message}，field 为来源页可见列，eq/ne 比较纯文本（布尔用是或否），"
         "数值还支持 gt/gte/lt/lte，值用字符串。filled/empty 不传 value。不满足时的 message 可省略。"
         "不要传数据行、SQL、脚本、连接信息或权限设置。")


def _model(item):
    from .ledger import model_schema
    from .site_plan import text
    fields=item.get("fields")
    if (not isinstance(fields,list) or len(fields)>50 or
            any(not isinstance(f,dict) or not {"key","label","type"}<=set(f)
                or not isinstance(f["key"],str) or type(f.get("required",False)) is not bool for f in fields)):
        raise ValueError("每个字段都需要英文键、显示名和类型。")
    name,fields=model_schema(dict(name=text(item.get("name"),60),
                                 fields=[dict(f,label=text(f["label"],40)) for f in fields]))
    return dict(name=name,fields=fields)


def outline(items):
    if not isinstance(items,list) or len(items)>8:
        raise ValueError("一次最多选择 8 个项目模型。")
    result=[]
    for item in items:
        mid=item.get("id") if isinstance(item,dict) else None
        if (not isinstance(mid,str) or not re.fullmatch("md_[a-f0-9]{12}",mid)
                or any(m["id"]==mid for m in result) or type(item.get("revision")) is not int or item["revision"]<1):
            raise ValueError("模型编号或版本无效，请刷新授权。")
        result.append(dict(_model(item),id=mid,revision=item["revision"]))
    return result


def sources(plan,structure):
    if "data" not in structure:
        raise ValueError("请先允许规划数据工作台，引用已有模型还需逐张勾选。")
    models={m["id"]:m for m in structure["data"]}
    new=plan.get("models",[])
    if not isinstance(new,list) or len(new)>4 or ("models" in plan and not new):
        raise ValueError("一次可以新建 1 到 4 张空表。")
    for item in new:
        if not isinstance(item,dict) or set(item)!={"alias","name","fields"}:
            raise ValueError("新模型只接受别名、名称和字段，不得附带其他内容。")
        key=item["alias"]
        if (not isinstance(key,str) or not re.fullmatch(KEY["pattern"],key) or key in models
                or key.startswith(("md_","ds_")) or key in ("constructor","prototype")):
            raise ValueError("请为新模型指定唯一的小写英文别名，不得使用已有数据源编号。")
        model=_model(item)
        if any(set(f)-FIELD["properties"].keys() for f in item["fields"]):
            raise ValueError("字段只接受英文键、显示名、类型和必填设置。")
        if any(m["name"]==model["name"] for m in models.values()):
            raise ValueError("数据模型重名，请改名或直接选择已有模型。")
        models[key]=model
    return models


def apply_columns(table, specs, fields, per_lane=False):
    """Apply explicit columns last, after preset widths and each lane's own visibility."""
    if not isinstance(specs, list) or len(specs)>50:
        raise ValueError("每张表最多设置 50 列。")
    seen=set()
    visible=table["order"]
    for spec in specs:
        if (not isinstance(spec,dict) or set(spec)-COLUMN_LAYOUT["items"]["properties"].keys()
                or not isinstance(spec.get("field"), str) or spec["field"] not in fields or spec["field"] in seen):
            raise ValueError("列排版包含未知字段或重复的字段。")
        key=spec["field"]
        seen.add(key)
        if key not in visible:
            if per_lane:
                continue
            raise ValueError("列排版仅允许显示列。")
        if "width" in spec:
            w=spec["width"]
            if type(w) is not int or not 40<=w<=420:
                raise ValueError("列宽必须为 40 至 420 像素。")
            table["widths"][key]=w
        if "pinned" in spec:
            if type(spec["pinned"]) is not bool:
                raise ValueError("固定列必须为布尔值。")
            if spec["pinned"]:
                table["pinned"][key]="left"
            else:
                table["pinned"].pop(key,None)
        if "view" in spec:
            mode=spec["view"]
            if mode not in ("plain","tag","percent","lines") or (mode=="percent" and fields[key]["type"]!="number"):
                raise ValueError("请核对显示方式，进度只接受数值列。")
            table.setdefault("fieldViews",{})[key]=mode
        if "detail" in spec:
            if spec.get("view")!="lines" or spec["detail"] not in visible or spec["detail"]==key:
                raise ValueError("副行需要选择另一个可见字段。")
            table.setdefault("fieldDetails",{})[key]=spec["detail"]


def blocks(page,models):
    cfg=page["ledger"]
    if (not isinstance(cfg,dict) or set(cfg)-LEDGER["properties"].keys() or type(cfg.get("chart",True)) is not bool
            or not isinstance(cfg.get("source"),str) or cfg["source"] not in models):
        raise ValueError("请为「"+page["label"]+"」选择已授权的模型，或在同一方案中定义新模型。")
    source=cfg["source"]
    fields={c["key"]:c for c in models[source]["fields"]}
    keys=cfg.get("columns")
    if (not isinstance(keys,list) or not 1<=len(keys)<=len(fields) or any(not isinstance(k,str) or k not in fields for k in keys)
            or len(set(keys))!=len(keys)):
        raise ValueError("请核对「"+page["label"]+"」的显示列，至少一列且不能重复。")
    for prop,title in (("search","搜索"),("filter","筛选"),("total","合计")):
        if prop in cfg and cfg[prop] not in keys:
            raise ValueError(page["label"]+"的"+title+"字段须在所选列中。")
    total,group,search=cfg.get("total"),cfg.get("filter"),cfg.get("search")
    if total and fields[total]["type"]!="number":
        raise ValueError("「"+fields[total]["label"]+"」不是数值字段，无法合计。")
    if cfg.get("chart") and not group:
        raise ValueError("请先选择筛选字段作为排名的分组。")
    pid=page["id"]
    tid=pid+"_grid"
    result=[]
    def add(kind,suffix,title,**config):
        result.append(dict(id=pid+"_"+suffix,type=kind,title=title,span=12,visible=True,config=config))
    controls=[]
    if search:
        label=fields[search]["label"]
        controls.append(dict(id=pid+"_search",kind="search",label="搜索",zone="row1-left",width=224,
                             targetTableId=tid,placeholder="搜索"+label))
    if group:
        controls.append(dict(id=pid+"_filter",kind="select",label=fields[group]["label"],zone="row1-left",
                             targetTableId=tid,fieldKey=group,width=148))
    if controls:
        add("toolbar","tools","检索与筛选",controls=controls)
    cards=[dict(id=pid+"_count",label="记录数",metric="count",unit="条",tone="accent")]
    if total:
        name=fields[total]["label"]
        cards.extend([dict(id=pid+"_sum",label=name+"合计",metric="total_"+total,tone="good"),
                      dict(id=pid+"_avg",label="平均"+name,metric="mean_"+total,tone="accent")])
    add("kpi-group","summary","记录概况",cards=cards,targetTableId=tid)
    if group and cfg.get("chart",True):
        add("chart-deck","rank","按"+fields[group]["label"]+"排名",targetTableId=tid,chartType="ranked-bar",
            groupBy=group,metricField=total or "",agg="sum" if total else "count",summaryScope="filtered")
    add("fin-grid","grid",page["label"].strip(),dataSourceId=source,height=340,density="standard",tablePreset="T02",
        stickyRef=False,summaryRow=bool(total),rangeSelection=True,allowInlineEdit=False,order=keys,
        hidden=[k for k in fields if k not in keys],pinned={keys[0]:"left"},formulaCols=[],
        tableWidth="fill",widths={k:min(260,len(f["label"])*16+42) for k,f in fields.items() if len(f["label"])>=6},
        aggs={k:"sum" if k==total else "none" for k in fields})
    if "formatRules" in cfg:
        result[-1]["config"]["formatRules"]=format_rules(cfg["formatRules"],fields)
    if "filterView" in cfg:
        view=cfg["filterView"]
        if (view not in FILTER_VIEWS or not group or (view=="range" and fields[group]["type"]!="number")
                or isinstance(cfg.get("presentation"),dict) and cfg["presentation"].get("mode") in ("lanes","intake")):
            raise ValueError("筛选预设需要普通台账的筛选字段，滑块须绑定数值列。")
        if view!="select":
            controls[-1]["switchMode"]=view
    for key in ("loadingView","recordView"):
        if key in cfg:
            if cfg[key] not in LEDGER["properties"][key]["enum"]:
                raise ValueError("请核对表格展示预设。")
            result[-1]["config"][key]=cfg[key]
    if "presentation" in cfg:
        result=present(page,fields,result)
    ui=cfg.get("presentation",{})
    lanes=ui.get("lanes",[])
    if lanes and "columnLayout" in cfg:
        apply_columns(dict(order=keys,widths={},pinned={}),cfg["columnLayout"],fields)
    for i,table in enumerate(b for b in result if b["type"]=="fin-grid"):
        apply_columns(table["config"],cfg.get("columnLayout",[]),fields,bool(lanes))
        if lanes:
            apply_columns(table["config"],lanes[i].get("columnLayout",[]),fields)
    return result


def format_rules(rules, fields):
    from .site_plan import text
    if not isinstance(rules,list) or len(rules)>16:
        raise ValueError("每张表最多配置 16 条格式规则。")
    out=[]
    for r in rules:
        if (not isinstance(r,dict) or set(r)-FORMAT["properties"].keys()
                or not isinstance(r.get("field"),str) or r["field"] not in fields
                or not isinstance(r.get("target",""),str) or r.get("target") and r["target"] not in fields
                or r.get("op") not in FORMAT["properties"]["op"]["enum"]
                or not isinstance(r.get("color"),str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",r["color"])
                or any(type(r[k]) is not bool for k in ("blend","enabled") if k in r)):
            raise ValueError("请核对规则字段、目标列、条件和六位色值。")
        item=dict(r,label=text(r.get("label"),24))
        op=r["op"]
        if op in ("filled","empty","duplicate"):
            if r.get("value","")!="":
                raise ValueError("判空或查重不需要比较值。")
        else:
            value=item["value"]=text(r.get("value"),80)
            if op in ("gt","lt","gte","lte") and (fields[r["field"]]["type"]!="number"
                    or not re.fullmatch(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?",value)
                    or not math.isfinite(float(value))):
                raise ValueError("大小比较只能使用数值字段和有效数字。")
        out.append(item)
    if len({r["field"] for r in out if r["op"]=="duplicate"})>8:
        raise ValueError("重复值检查最多支持 8 个字段。")
    return out


def combine(page,fields,items,grid,tools,summary):
    """Nested controls remain individually bound, editable and reviewable."""
    from .site_plan import text
    cfg=page["ledger"]
    ui=cfg["presentation"]
    mode,tid,pid=ui["mode"],grid["id"],page["id"]
    for name in ("tab","newLabel","menuGroup"):
        if name in ui:
            text(ui[name],24)
    period=ui.get("period")
    if "period" in ui and (mode!="sheet" or not isinstance(period,str) or period not in cfg["columns"]
                           or fields[period]["type"]!="date" or period==cfg.get("filter")):
        raise ValueError("年度分段需要台账中可见且未用作普通筛选的日期列。")
    decimals=ui.get("decimalFields",[])
    if (not isinstance(decimals,list) or len(decimals)>50 or
            any(not isinstance(k,str) or k not in cfg["columns"] or fields[k]["type"]!="number" for k in decimals)):
        raise ValueError("两位小数显示仅适用于可见的数值列。")
    for b in items:
        if b["type"]=="fin-grid":
            c=b["config"]
            # The compact header is smaller than a standard grid. Leave ordinary
            # labels flexible to keep numeric columns inside the viewport.
            c.update(frameMode="joined",decimalFields=decimals,
                     widths={k:w for k,w in c.get("widths",{}).items() if len(fields[k]["label"])>9})
    def bar(suffix,title,view,controls):
        return dict(id=pid+"_"+suffix,type="toolbar",title=title,visible=True,span=12,
                    config=dict(controlView=view,controls=controls,targetTableId=tid))
    def button(action,label,zone="row1-right"):
        return dict(id=pid+"_"+action,kind="button",label=label,zone=zone,action=action,targetTableId=tid)
    views=bar("views",page["label"],"views",[
        button("viewTable",ui.get("tab","表格视图"),"row1-left"),button("viewCards","卡片视图","row1-left")])
    if mode=="intake":
        tools["config"]["controls"].append(button("newRecord",ui.get("newLabel","＋ 新增")))
    else:
        if not tools:
            tools=bar("tools","筛选","bar",[])
            items.insert(0,tools)
        tools["config"].update(controlView="bar",targetTableId=tid)
        controls=tools["config"]["controls"]
        if period:
            controls.insert(0,dict(id=pid+"_year",kind="select",zone="row1-left",switchMode="year",
                                   targetTableId=tid,fieldKey=period,label=fields[period]["label"]))
        actions=[button("importRecords","批量导入"),button("newRecord",ui.get("newLabel","＋ 新增记录"))]
        actions[1]["color"]="#2454c7"
        if mode=="sheet":
            summary["config"]["cards"]=summary["config"]["cards"][:2]
            summary["config"]["cards"][0]["label"]="当前记录"
            summary["config"]["cards"][0]["unit"]="条"
            for b in (tools,summary):
                b["span"]=4
            right=bar("actions","操作","bar",actions)
            right["span"]=4
            status=bar("state","查询摘要","status",[
                button("foldRows","一键折叠"),button("expandRows","一键展开"),button("exportXlsx","导出 Excel")])
            pos=items.index(summary)+1
            items[pos:pos]=[right,status]
        else:
            controls.extend(actions)
        grid["config"]["pageSize"]=100
    return [views,*items]


def groups(page,items):
    ui=page["ledger"].get("presentation",{})
    if not ui.get("combined") or ui["mode"]!="sheet":
        return []
    members=[b["id"] for b in items if b["type"]=="kpi-group" or b["config"].get("controlView")=="bar"]
    return [dict(id=page["id"]+"_strip",name="查询与指标",axis="row",span=12,
                 members=members,weights=[4]*len(members),strip=True)]


def present(page, fields, blocks):
    """Expand a vetted layout to ordinary editable blocks, without storing a screenshot."""
    from copy import deepcopy
    from .site_plan import text
    cfg=page["ledger"]
    ui=cfg["presentation"]
    props=PRESENTATION["properties"]
    if (not isinstance(ui,dict) or ui.keys()-props.keys() or ui.get("mode") not in props["mode"]["enum"]):
        raise ValueError("请选择铺满台账、分栏或左选右录。")
    for key in ("split","gap","padding","radius","fixedLeft"):
        if key in ui and (type(ui[key]) is not int or not props[key]["minimum"]<=ui[key]<=props[key]["maximum"]):
            raise ValueError("分栏或间距超出范围，请核对 "+key)
    mode=ui["mode"]
    if type(ui.get("combined",False)) is not bool or (not ui.get("combined") and
            set(ui)&{"tab","period","newLabel","decimalFields","menuGroup"}):
        raise ValueError("请先启用工具栏组合。")
    field=cfg.get("filter")
    if mode!="sheet" and (not field or fields[field]["type"]!="text"):
        raise ValueError("请用已显示的文本列作为分栏或左侧选择字段。")
    if mode=="sheet" and "split" in ui or mode!="lanes" and "lanes" in ui or mode!="intake" and "fixedLeft" in ui:
        raise ValueError("当前布局不支持该分栏设置。")
    pid=page["id"]
    grid=blocks[-1]
    tools=next((b for b in blocks if b["type"]=="toolbar"),None)
    summary=next(b for b in blocks if b["type"]=="kpi-group")
    split=ui.get("split",6 if mode=="lanes" else 4)
    grid["config"].update(density="compact",tablePreset="T08",heightMode="viewport",
                          toolDisplay="compact",rowMenu="enabled",summaryRow=False)
    if mode=="lanes":
        parts=ui.get("lanes")
        if (not isinstance(parts,list) or len(parts) not in (2,3) or "jump" in cfg or cfg.get("chart")):
            raise ValueError("分栏需要两个分组，可增加第三个折叠分组。请关闭排名和跨页按钮。")
        tools["config"]["controls"]=[c for c in tools["config"]["controls"] if c["kind"]=="search"]
        tools["config"].update(targetTableId=grid["id"],controlView="actions")
        blocks=[tools]
        seen=set()
        for i,part in enumerate(parts):
            if not isinstance(part,dict) or set(part)-{"columns","columnLayout"}!={"label","value"}:
                raise ValueError("每一栏需要名称和筛选值。")
            value=text(part["value"],60)
            if value in seen:
                raise ValueError("各栏的筛选值不能重复。")
            seen.add(value)
            cols=part.get("columns",cfg["columns"])
            if (not isinstance(cols,list) or not cols or any(not isinstance(k,str) or k not in cfg["columns"] for k in cols)
                    or len(set(cols))!=len(cols)):
                raise ValueError("分栏只能选取当前台账的可见列。")
            child=deepcopy(grid)
            child.update(title=text(part["label"],40),span=[split,12-split,12][i])
            if i:
                child["id"]=pid+"_lane_"+str(i)
                child["config"]["searchSource"]=grid["id"]
            child["config"].update(scopeField=field,scopeValue=value,order=cols,pinned={cols[0]:"left"},
                                   hidden=[k for k in fields if k not in cols],widths={},
                                   layoutZone="fold" if i==2 else "flow",heightMode="fixed" if i==2 else "viewport")
            blocks.append(child)
    elif mode=="intake":
        tools.update(span=split,title=fields[field]["label"]+"列表")
        tools["config"].update(layoutZone="left",controlView="selector",targetTableId=grid["id"])
        if ui.get("fixedLeft"):
            tools["config"]["fixedLeft"]=ui["fixedLeft"]
        entry=dict(id=pid+"_entry",type="toolbar",title=page["label"],visible=True,span=12,
                   config=dict(controls=[],targetTableId=grid["id"],controlView="intake",groupBy=field))
        blocks.insert(1,entry)
        for b in blocks[1:]:
            b["config"]["layoutZone"]="right"
        summary["config"].update(metricView="tiles")
        grid["config"]["heightMode"]="fixed"
    else:
        summary["config"].update(metricView="chips")
        if tools:
            tools.update(span=7)
            tools["config"].update(controlView="actions",targetTableId=grid["id"])
            summary.update(span=5)
        for b in blocks:
            if b["type"]=="chart-deck":
                b["config"]["layoutZone"]="fold"
        blocks.sort(key=lambda b:b["config"].get("layoutZone")=="fold")
    for b in blocks:
        b["config"].update(inset=ui.get("padding",14),corner=ui.get("radius",10),
                           layoutGap=ui.get("gap",12),edgeStyle="line")
    return combine(page,fields,blocks,grid if mode!="lanes" else blocks[1],tools,summary) if ui.get("combined") else blocks


def condition(rule,fields,*,signature=False):
    from .site_plan import text
    if (not isinstance(rule,dict) or set(rule)-WHEN["properties"].keys()
            or not isinstance(rule.get("field"),str) or rule["field"] not in fields or rule.get("op") not in OPS):
        raise ValueError("跳转条件必须使用来源表的可见列和支持的比较方式。")
    op=rule["op"]
    kind=fields[rule["field"]]
    result=dict(field=rule["field"],op=op)
    if kind!="number" and op not in ("eq","ne","empty","filled"):
        raise ValueError("只有数值列可以比较大小。")
    if signature:
        if set(rule)!={"field","op"}:
            raise ValueError("跨项目仅保留条件字段和比较方式，具体值与提示须重新填写。")
        return result
    if op in ("empty","filled"):
        if "value" in rule:
            raise ValueError("判断是否为空无需填写比较值。")
    else:
        value=text(rule.get("value"),120)
        if kind=="number" and (not re.fullmatch(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?",value)
                               or not math.isfinite(float(value))):
            raise ValueError("请填写有效的比较数值。")
        if kind=="date":
            try:
                if date.fromisoformat(value).isoformat()!=value:
                    raise ValueError()
            except ValueError:
                raise ValueError("日期条件请使用年-月-日。") from None
        if kind=="boolean" and value not in ("是","否"):
            raise ValueError("是非字段请选择是或否。")
        result["value"]=value
    if "message" in rule:
        result["message"]=text(rule["message"],100)
    return result


def checked_template(data):
    """Validate only portable, visible structure. No IDs, data, code, values or credentials."""
    from .site_plan import text
    sheets=data.get("sheets")
    if (set(data)-{"jump"}!={"format","version","sheets"} or data.get("format")!="canvasdesk.ledger"
            or type(data.get("version")) is not int or data["version"]!=1 or not isinstance(sheets,list)
            or len(sheets)!=(2 if "jump" in data else 1)):
        raise ValueError("请选择一张台账或一组主表与明细的 CanvasDesk 结构文件（版本 1）。")
    clean=[]
    for sheet in sheets:
        if (not isinstance(sheet,dict) or set(sheet)-{"search","filter","total","chart"}!={"label","fields"}
                or not isinstance(sheet["fields"],list)
                or any(not isinstance(f,dict) or set(f)-{"required"}!={"label","type","key"} for f in sheet["fields"])):
            raise ValueError("结构文件只能包含页面标题、可见字段和筛选统计设置。")
        label=text(sheet["label"],40)
        model=_model(dict(name=label,fields=sheet["fields"]))
        roles={k:sheet[k] for k in ("search","filter","total","chart") if k in sheet}
        cfg=dict(roles,source="table",columns=[f["key"] for f in model["fields"]])
        blocks(dict(id="preview",label=label,ledger=cfg),{"table":model})
        clean.append(dict(roles,label=label,fields=model["fields"]))
    result=dict(format="canvasdesk.ledger",version=1,sheets=clean)
    if "jump" in data:
        link=data["jump"]
        if (not isinstance(link,dict) or set(link)-{"when"}!={"label","sourceField","targetField"}
                or not all(isinstance(link[k],str) for k in ("sourceField","targetField"))):
            raise ValueError("关联只保留按钮名称、两边的字段与条件类型。")
        left,right=link["sourceField"],link["targetField"]
        src,dst=({f["key"]:f["type"] for f in s["fields"]} for s in clean)
        if left not in src or src[left]!=dst.get(right):
            raise ValueError("请核对主表与明细的关联列和字段类型。")
        result["jump"]=dict(label=text(link["label"],40),sourceField=left,targetField=right)
        if "when" in link:
            rule=condition(link["when"],src,signature=True)
            if rule["field"]==left and rule["op"]=="empty":
                raise ValueError("不能要求关联字段为空。")
            result["jump"]["when"]=rule
    if re.search(r"md_[a-f0-9]{12}",json.dumps(result)):
        raise ValueError("请去掉实际的模型编号再导出。")
    return result


def attach_jumps(pages,models,created):
    from .site_plan import text
    by_id={p["id"]:p["ledger"] for p in pages if "ledger" in p}

    def visible(cfg):
        return {f["key"]:f["type"] for f in models[cfg["source"]]["fields"] if f["key"] in cfg["columns"]}

    for pid,cfg in by_id.items():
        if "jump" not in cfg:
            continue
        jump=cfg["jump"]
        if (not isinstance(jump,dict) or set(jump)-{"when"}!=set(JUMP["required"])
                or any(not isinstance(jump[k],str) for k in JUMP["required"])):
            raise ValueError("请填写明细按钮、目标页面和两边的关联字段。")
        target=jump["to"]
        if target not in by_id or target==pid:
            raise ValueError("明细按钮只能打开本次方案中的另一张台账。")
        if by_id[target].get("presentation",{}).get("mode")=="lanes":
            raise ValueError("分栏含多张表，请将明细指向单表页。")
        left,right=jump["sourceField"],jump["targetField"]
        fields=visible(cfg)
        if left not in fields or fields[left]!=visible(by_id[target]).get(right):
            raise ValueError("两张台账的关联字段必须已显示且类型一致。")
        ctrl=dict(id=pid+"_open",kind="button",label=text(jump["label"],40),zone="row1-right",
                  action="page:"+target,targetTableId=pid+"_grid",sourceField=left,
                  jumpTable=target+"_grid",targetField=right)
        if "when" in jump:
            ctrl["jumpWhen"]=condition(jump["when"],fields)
            if ctrl["jumpWhen"]["op"]=="empty" and ctrl["jumpWhen"]["field"]==left:
                raise ValueError("关联字段为空时无法带值跳转，请选择其他检查字段。")
        items=created[pid]
        if items[0]["type"]!="toolbar":
            items.insert(0,dict(id=pid+"_tools",type="toolbar",title="操作",span=12,visible=True,config={"controls":[]}))
        dest=next(b for b in items if b["type"]=="toolbar" and b["config"].get("controlView")!="views")
        dest["config"]["controls"].append(ctrl)



def links(page,items):
    tid=page["id"]+"_grid"
    out=[]
    for block in items:
        if block["type"]=="toolbar":
            if block["config"].get("controlView")=="intake":
                out.append(dict(id="wire_"+block["id"],fromBlockId=tid,toBlockId=block["id"],relation="data-bind",label="数据联动"))
            for ctrl in block["config"]["controls"]:
                if ctrl["kind"]=="button":
                    out.append(dict(id="wire_"+ctrl["id"],fromBlockId=block["id"],toBlockId=tid,controlId=ctrl["id"],
                                    relation="action-trigger",label="动作触发",trigger="click"))
                    continue
                search=ctrl["kind"]=="search"
                out.append(dict(id="wire_"+ctrl["id"],fromBlockId=block["id"],toBlockId=tid,controlId=ctrl["id"],
                                relation="filter-drive",label="筛选控制",trigger="input" if search else "change",
                                field=page["ledger"]["search"] if search else ctrl["fieldKey"]))
        elif block["type"] in ("kpi-group","chart-deck"):
            out.append(dict(id="wire_"+block["id"],fromBlockId=tid,toBlockId=block["id"],relation="data-bind",label="数据联动"))
    return out



def dependencies(plan,structure):
    used={p["ledger"]["source"] for p in plan["pages"] if "ledger" in p}
    if any(m["alias"] not in used for m in plan.get("models",[])):
        raise ValueError("请移除没有被页面使用的新模型。")
    return {m["id"]:m["revision"] for m in structure.get("data",[]) if m["id"] in used}


def checked_models(store,db,plan,versions):
    if store.engine=="postgresql":
        db.execute("LOCK TABLE cd_models IN SHARE ROW EXCLUSIVE MODE")
    result=[]
    for mid,revision in versions.items():
        row=store._fetchone(db,"SELECT id,name,fields,revision FROM cd_models WHERE id=?",(mid,))
        if not row or row["revision"]!=revision:
            raise ValueError("引用的模型已变化。请刷新核对字段后重新规划。")
        result.append(dict(row,fields=json.loads(row["fields"])))
    for new in plan.get("models",[]):
        if store._fetchone(db,"SELECT id FROM cd_models WHERE name=?",(new["name"].strip(),)):
            raise ValueError("项目中已有同名模型，请改名或选择已有模型。")
    return outline(result)


def create_models(store,db,actor,plan):
    from .ledger import insert_model
    mapping={}
    for item in plan.get("models",[]):
        mid="md_"+secrets.token_hex(6)
        model=_model(item)
        insert_model(store,db,mid,model["name"],model["fields"],actor)
        mapping[item["alias"]]=mid
    return mapping
