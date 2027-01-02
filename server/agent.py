"""Local stdio MCP adapter. The active editor owns its draft and all decisions."""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time

if __package__:
    from . import site_plan
    from .ai_gateway import design_guide
else:  # Standalone stdio adapter only needs the protocol schema.
    import site_plan

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MOTION = {"soft":"轻盈", "crisp":"清晰", "glow":"微光", "off":"关闭", "inherit":"跟随项目"}
LAYOUTS = {
    "z": "Z-Pattern 产品首屏", "f": "F-Pattern 资讯列表", "grail": "Holy Grail 圣杯三栏",
    "article": "Single Column 单栏阅读", "dashboard": "Dashboard 数据仪表盘",
    "hero": "Feature 图文介绍", "faq": "Accordion 手风琴", "matrix": "Small Multiples 指标卡矩阵",
    "story": "Scrollytelling 滚动故事", "scene": "Parallax 分层场景",
}
SERIES_CHARTS = {
    "candles":"K 线", "turnover":"成交量", "average":"五期均线", "nav":"归一化净值",
    "drawdown":"回撤", "returns":"涨跌幅", "spark":"迷你趋势", "micro-bar":"迷你柱形", "micro-ring":"占比环图"
}
CHARTS = {
    "ranked-bar":"排名", "yield-curve":"期限曲线", "valuation-trend":"指标走势",
    "spread-diverging":"偏离度", "attribution-waterfall":"瀑布图", "maturity-stack":"堆叠",
    "tenor-scatter":"散点", "dual-volume-rate":"量价双联", "spread-histogram":"分布", "rating-matrix":"气泡矩阵",
    **SERIES_CHARTS,
}
OPS = {
    "group_blocks": ("id","neighbor","edge"),
    "group_axis": ("id","axis"),
    "group_width": ("id","span"),
    "group_weights": ("id","weights"),
    "detach_block": ("id",),
    "ungroup": ("id",),
    "delete_block": ("id",),
    "distribute": ("id","members"),
    "copy_style": ("id","source"),
    "link_master": ("id","sourcePage","source"),
    "sync_master": ("id","sourcePage","source"),
    "unlink_master": ("id",),
    "auto_layout": ("id","members","columns"),
    "plan_site": ("home","layout","pages"),
    "plan_demo": ("steps",),
    "set_property": ("id", "property", "part", "value"),
    "add_layout": ("id", "title", "layout"),
    "add_scene": ("id", "title", "palette", "far", "mid", "near"),
    "set_chart": ("id", "chart"),
    "set_color": ("id", "region", "channel", "color"),
    "set_palette": ("id", "scope", "scheme"),
    "set_density": ("id", "density"),
    "set_visibility": ("id", "visibility"),
    "set_motion": ("id", "part", "recipe"),
    "rename_page": ("title",),
    "rename": ("id", "title"),
    "resize": ("id", "span"),
    "canvas_insets": ("id", "top", "right", "bottom", "left"),
    "place_block": ("id", "x", "y", "width"),
    "move": ("id", "position"),
    "add_table": ("id", "title", "source"),
    "add_component": ("id", "title", "target", "parts"),
    "add_preset": ("id", "title", "target", "preset", "version", "params", "bindings"),
    "add_search": ("id", "title", "target"),
    "add_count": ("id", "title", "target"),
    "add_chart": ("id", "title", "target"),
    "connect": ("id", "target"),
}


def tool(name, desc, props=None):
    return dict(name=name, description=desc, inputSchema=dict(type="object",
        properties=props or {}, required=list(props or {}), additionalProperties=False))


TOOLS = [
    tool("canvas_measure", "Latest editor geometry in CSS pixels and reviewed device checks. Use canvas_inspect for authorized IDs and property choices."),
    tool("canvas_inspect", "Read shared layout, control types, links, editable properties, paint and source IDs. Optional annotation is the user’s request for this selection and revision only. Static text and fields require separate consent. No records or code."),
    tool("project_pages", "List saved pages in this project only if explicitly shared. Includes names, groups, "
         "home, visibility, blocks, explicit links (links) and effectiveLinks including inferred controls. No page content or records. Directory access alone never grants edits. Check canvas_inspect for additional explicitly selected pages."),
    tool("block_catalog", "Read editRules, available CanvasDesk capabilities and supported edit operations before planning changes."),
    tool("material_inspect", "Infer an editable ledger schema from supplied base64 bytes, never a path. No rows are imported. Submit plan_site separately with structure.data authorization.", {
        "format":{"type":"string","enum":["xlsx","csv","tsv","docx","txt","md"]},"content":{"type":"string","maxLength":5592408}}),
    tool("component_reference", "Read offline documentation and mappings for mounted components. No remote requests. Use add_preset or add_component.",{
        "query":{"type":"string","maxLength":160}}),
    tool("preset_search", "Search reviewed CanvasDesk presets by ID, category or use case. Returns version, availability, parameter types and allowed bindings. No code.", {
        "query":{"type":"string","maxLength":160}}),
    tool("canvas_propose", "Use one plan_site for an authorized site, see block_catalog.siteUsage. Propose edits against canvas_inspect.revision. Optional page must match page or extraPages[].page. A reviewer may select a subset. A person reviews it in CanvasDesk. "
         "Use fresh IDs for add operations. target is a table ID. connect binds a chart, counter or search bar to a table. "
         "move uses one-based positions. No direct saves, code execution or business data access.", {
             "revision": {"type":"string"},
             "changes": {"type":"array","minItems":1,"maxItems":20,"items":{
                 "type":"object","required":["op"],"additionalProperties":False,"properties":{
                     "op":{"type":"string","enum":list(OPS)}, "id":{"type":"string"},
                     "scope":{"type":"string","enum":["project","page","block","chart"]},
                     "scheme":{"type":"string","maxLength":40},
                     **{k:{"type":"integer","minimum":0,"maximum":4096} for k in ("top","right","bottom","left")},
                     "x":{"type":"number","minimum":0,"maximum":11}, "width":{"type":"number","minimum":1,"maximum":12},
                     "y":{"type":"number","minimum":0,"maximum":1000000},
                     "steps":{"type":"array","minItems":1,"maxItems":6,"items":{"type":"object",
                         "required":["page","table","source","expected","selection"],"additionalProperties":False,
                         "properties":{"page":{"type":"string"},"table":{"type":"string"},"source":{"type":"string"},
                          "expected":{"type":"integer","minimum":0},"metric":{"type":"string"},"minimum":{"type":"number"},
                          "selection":{"type":"object","required":["args"],"properties":{"args":{"type":"array","maxItems":24,
                            "items":{"type":"object","required":["field","op"],"properties":{"field":{"type":"string"},
                            "op":{"type":"string","enum":["contains","equal","minimum","between","oneOf","year"]}},"additionalProperties":False}},
                            "sort":{"type":["object","null"]}},"additionalProperties":False}}}},
                     "axis":{"type":"string","enum":["row","stack"]},
                     "columns":{"type":"integer","enum":[0,1,2,3]},
                     "weights":{"type":"array","minItems":2,"maxItems":20,"items":{"type":"number","minimum":0.01,"maximum":12}},
                     "neighbor":{"type":"string"}, "edge":{"enum":["left","right","top","bottom"],"type":"string"},
                     "members":{"type":"array","minItems":2,"maxItems":20,"items":{"type":"string"}},
                     "home":{"type":"string"}, "purpose":{"type":"string","enum":list(site_plan.PURPOSES)},
                     "pages":site_plan.PAGE_SCHEMA, "models":site_plan.workbench_plan.MODELS,
                     "parts":{"type":"array","minItems":2,"maxItems":4,"items":{"type":"object","additionalProperties":False,
                         "required":["preset","version","params"],"properties":{"preset":{"type":"string"},
                         "version":{"type":"integer","minimum":1},"params":{"type":"object","additionalProperties":{"type":"string"}}}}},
                     "preset":{"type":"string"}, "version":{"type":"integer","minimum":1},
                     "params":{"type":"object","additionalProperties":{"type":"string"}},
                     "bindings":{"type":"object","additionalProperties":{"type":"object","additionalProperties":False,
                         "required":["preset","version","output"],"properties":{"preset":{"type":"string"},
                         "version":{"type":"integer","minimum":1},"output":{"type":"string"}}}},
                     "property":{"type":"string"}, "value":{"type":["string","integer","object"],
                         "additionalProperties":{"type":["integer","string"]},"maxProperties":20},
                     "page":{"type":"string"},"sourcePage":{"type":"string"}, "region":{"type":"string"},
                     "color":{"type":"string","pattern":"^(#[a-fA-F0-9]{6}([a-fA-F0-9]{2})?|inherit)$"},
                     "channel":{"type":"string","enum":["bg","text","edge"]},
                     "density":{"type":"string","enum":["inherit","compact","standard","comfortable"]},
                     "visibility":{"type":"string","enum":["show","hide"]},
                     "layout":{"type":"string","enum":sorted(set(LAYOUTS).union(site_plan.LAYOUTS))},
                     "chart":{"type":"string","enum":list(CHARTS)},
                     "palette":{"type":"string","enum":["pine","sand","night"]},
                     **{layer:{"type":"array","minItems":9,"maxItems":9,
                               "items":{"type":"integer","minimum":5,"maximum":95}} for layer in ("far","mid","near")},
                     "part":{"type":"string"}, "recipe":{"type":"string","enum":list(MOTION)},
                     "title":{"type":"string","maxLength":80}, "source":{"type":"string"},
                     "target":{"type":"string"}, "position":{"type":"integer","minimum":1},
                     "span":{"type":"integer","minimum":1,"maximum":12}}}}}),
    tool("canvas_check_status", "Poll a canvas_check ID every 2 seconds. Review warnings, size changes and business checks on synthetic records. A skip is not a pass. No proposal is created.",{"id":{"type":"string"}}),
    tool("proposal_status", "Read the latest outcome. Applied is a draft. When saved, check verification separately for pass, attention, stale or unavailable.")
]


_check=deepcopy(next(t for t in TOOLS if t["name"]=="canvas_propose"))
_check.update(name="canvas_check",description="If canvas_inspect.checkEnabled, use changes: [] for business checks on the current scope or supply candidate changes to check layout and business behavior. Poll canvas_check_status using the returned id. Review business items by page, block, kind and status. No proposal or write.")
_check["inputSchema"]["properties"]["changes"]["minItems"]=0
TOOLS.append(_check)


@lru_cache(maxsize=1)
def property_spec():
    return json.loads((Path(__file__).resolve().parents[1]/"docs/block-capabilities.json").read_text("utf-8"))["properties"]


def plain(value, limit):
    from .source_docs import sensitive, URL
    return (isinstance(value,str) and len(value)<=limit and not sensitive(value)
            and not URL.search(value) and not re.search(r"[<>\x00-\x08\x0b-\x1f]|\{\{",value))


def valid_part_style(value, fields, *, patch=False):
    """Only structured appearance parameters. Never accept CSS, selectors or content."""
    if not isinstance(value,dict):
        return patch and value=="inherit"
    if patch and not value:
        return False
    for k,v in value.items():
        if k not in fields:
            return False
        if patch and v=="inherit":
            continue
        f=fields[k]
        if "integer" in f:
            if type(v) is not int or not f["integer"][0]<=v<=f["integer"][1]:
                return False
        elif "choices" in f:
            if type(v) not in (int,str) or v not in f["choices"]:
                return False
        elif not f.get("hex") or not isinstance(v,str) or not re.fullmatch(r"#[a-fA-F0-9]{6}",v):
            return False
    return True


def check_property(c, scope, page, added, specs):
    key, part, value=c["property"], c["part"], c["value"]
    spec=specs.get(key) if isinstance(key,str) else None
    if not spec or (spec.get("shared") and not scope.get("shareProperties")):
        raise ValueError("属性未开放，请核对 block_catalog.properties 或单独授权共享文字与字段。")
    if scope.get("appearanceOnly") and not spec.get("appearance"):
        raise ValueError("仅外观模式禁止调整此属性。")
    if (not isinstance(part,str) or not re.fullmatch(r"[\w-]{1,80}",part)
            or part in ("constructor","prototype","__proto__")
            or (spec["part"]=="self" and part!="self")
            or (spec["part"]=="slot" and not re.fullmatch(r"text\d{1,3}",part))):
        raise ValueError("属性目标应使用画布返回的 part。")
    item=next((b for b in page.get("blocks",[]) if b.get("id")==c["id"]),None)
    kind=item.get("type") if item else added.get((page.get("page"),c["id"]))
    if not item and not kind:
        raise ValueError("请先核对积木编号。")
    if "*" not in spec["types"] and kind not in spec["types"]:
        raise ValueError("此类积木没有该属性。")
    if key=="partStyle":
        if not item or not valid_part_style(value,spec["fields"],patch=True):
            raise ValueError("请使用已共享的精修部位和范围内的样式参数。")
    elif "integer" in spec:
        lo,hi=spec["integer"]
        if type(value) is not int or not lo<=value<=hi:
            raise ValueError(f"{spec['label']}应为 {lo} 到 {hi} 的整数。")
    elif not plain(value,spec.get("maxLength",80)) or (not value.strip() and key not in ("placeholder","label","cardUnit","headerBand")):
        raise ValueError(spec["label"]+"只接受限长纯文本，不接受模板变量、网址或认证信息。")
    elif "choices" in spec and value not in spec["choices"]:
        raise ValueError(spec["label"]+"选项无效。")
    if (key in ("cardDecor","cardPeer","buttonFeedback","stateArt","taskPresentation","rankStyle") or key=="tablePreset" and value in ("T11","T12","T13","T14")
            or key=="fieldView" and value not in ("plain","tag","percent","lines")):
        if scope.get("presetVersions",{}).get("table-clean") != 1:
            raise ValueError("请先挂载工作台样式预设。")
    if key in ("iconRef","iconOnly"):
        if not item or key == "iconRef" and (value.startswith("own-") or value == "personal"):
            raise ValueError("请选择当前积木提供的通用图标。个人图标请在图标库手动选择。")
    if key=="groupView" and scope.get("selection"):
        raise ValueError("组合呈现会影响同组积木，请在页面范围审核。")
    if key in ("rangeView","rangeStep","rangeApply") and (not item or scope.get("presetVersions",{}).get("distribution-filter") != 1):
        raise ValueError("请先挂载支持分布筛选的通用库并共享当前属性。")
    if spec.get("studio") and (not item or item.get("locked") or not scope.get("paletteVersion")
            or not any(r.get("property")==key and r.get("part")==part and not r.get("locked")
                       and value in r.get("choices", []) for r in item.get("properties", []))):
        raise ValueError("附属预设或字段在当前积木不可用，请核对已挂载版本和选择范围。")
    if key=="familyPreset":
        preset=preset_registry().get(value)
        if (not item or not preset or not preset.get("family") or preset.get("requires")!=kind
                or scope.get("presetVersions",{}).get(value)!=preset["version"] or item.get("locked")
                or not any(r.get("property")==key and r.get("part")==part and value in r.get("choices",[]) for r in item.get("properties",[]))):
            raise ValueError("请从当前积木返回的已挂载预设中选择。")
    if key=="chart" and value not in scope.get("charts",[]):
        raise ValueError("未挂载该图表。")
    if item:
        if key=="span" and item.get("grouped"):
            raise ValueError("组合成员请先调整组合。")
        if spec.get("shared") or key in ("agg","tablePreset","stateArt","taskPresentation","rankStyle","rangeView","rangeApply","selectionTools"):
            row=next((r for r in item.get("properties",[]) if r.get("property")==key and r.get("part")==part),None)
            if key in ("treeFirst","treeSecond") and value!="-" and value not in item.get("presetFields",{}):
                raise ValueError("层级仅允许使用可见的已授权字段。")
            if not row or row.get("locked") or ("choices" in row and value not in row["choices"]):
                raise ValueError("属性不存在、被锁定或字段不可用，请刷新后核对。")


def public_properties(rows, shared, specs):
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get("property"),str):
            continue
        spec=specs.get(row["property"])
        if not spec or (spec.get("shared") and not shared):
            continue
        part,value=row.get("part"),row.get("value")
        if not isinstance(part,str) or not re.fullmatch(r"[\w-]{1,80}",part):
            continue
        if row["property"]=="partStyle":
            if not valid_part_style(value,spec["fields"]):
                continue
        elif type(value) is not int and not plain(value,spec.get("maxLength",80)):
            continue
        result=dict(property=row["property"],part=part,value=value)
        if row.get("origin") in ("configured","default","source","template","override"):
            result["origin"]=row["origin"]
        if row.get("locked") is True:
            result["locked"]=True
        if shared and plain(row.get("label"),80):
            result["label"]=row["label"]
        if spec.get("options") and isinstance(row.get("choices"), list):
            result["choices"]=[s for s in row["choices"] if isinstance(s,str) and re.fullmatch(r"[\w-]{1,80}",s)]
        if (row["property"] in ("tablePreset","fieldView") and not result.get("locked")
                and row.get("suggested") in result.get("choices",[]) and row["suggested"] in spec.get("choices",[])):
            result["suggested"]=row["suggested"]
        yield result


CHART_PAINT = ("plot", "bars", "negative", *(f"slice{i}" for i in range(1,7)))
PAINT_REGION = re.compile(r"whole|title|actions|tools|head|base|rows|sum|foot|canvas|nav|heading|header|footer|(?:item|column):[\w-]{1,80}" + "|" + "|".join(CHART_PAINT))


def public_paint(styles, shared):
    if not isinstance(styles,dict):
        return {}
    clean={}
    for key, colors in styles.items():
        if (not isinstance(colors,dict) or not PAINT_REGION.fullmatch(key)
                or (key.startswith("column:") and not shared)):
            continue
        values={k:v for k,v in colors.items() if k in ("bg","text","edge") and isinstance(v,str)
                and re.fullmatch(r"#[\da-fA-F]{6}(?:[\da-fA-F]{2})?",v)}
        if values:
            clean[key]=values
    return clean


@lru_cache(maxsize=1)
def preset_registry():
    return json.loads((Path(__file__).resolve().parents[1]/"docs/block-capabilities.json").read_text("utf-8"))["presets"]


PRESET_USAGE = ("按 preset_search 或 presets 的编号和 version 引用，禁止返回实现代码。available=false 需先挂载。"
    "property 类型使用 set_property，part=self。source 只作为参数来源。其他使用 add_preset，新 id、title、已有可见表 target、preset、整数 version、params 和 bindings 必填。文档收件和任务看板等 target=none 的预设填空字符串。看板默认只读，写入或流程绑定须由用户确认。新 id 为 2–56 位英文开头编号。"
    "params 严格使用所列键，字段取目标表 presetFields 的键，数组为枚举。字段须授权。bindings 逐项复制 bind，把其输出连入对应入参，params 中同名值为默认。"
    "指定字段搜索用 search 的 bind.field 引用 field-picker，trigger=input 实时或 submit 回车。固定列用空对象。试算器必须绑定滑块。"
    "文档组件从 component_reference 或 componentReferences 查询，reference.props 只供理解，params 仅用 CanvasDesk 列出的字段键。"
    "family 是基础积木入口。单项用 add_preset。已有积木有 familyPreset 时，用 set_property、part=self 和其 choices 内的已挂载编号切换，保留映射。"
    "按文档生成可复用高级积木时用 add_component，id 最长48、title、target、parts。"
    "parts 含 2 至 4 项，每项只有 preset、version 和 params，均需 reference 或带 sample 的 surface 且已挂载。上下级字段不同。"
    "section 是一组已映射的子预设，可直接 add_preset，id 最长48。优先选择可用且符合 use 的项，遵守 avoid 和 fallback。"
    "用户要求自动搭配时优先使用 properties 的 suggested。仍须提交 set_property，保留手工覆盖、业务动作和数据绑定。"
    "只提交配置，人工审核后可将组合保存到附属库。")


def preset_search(query, state, limit=None):
    """Only reviewed metadata, never executable templates or private assets."""
    words=re.findall(r"[a-z0-9_-]+|[\u3400-\u9fff]+",query.lower())
    def score(item):
        key,spec=item
        title=spec["name"].lower()
        ref=spec.get("reference",{})
        text=" ".join([title,key,spec["category"],spec.get("family",""),spec.get("requires",""),spec.get("hint",""),ref.get("component",""),ref.get("library",""),spec.get("use","")]).lower()
        return sum(100 if w in (key,title) else 30 if w in text or title in w else
                   sum(1 for i in range(len(w)-1) if w[i:i+2] in text) for w in words)
    registry=preset_registry()
    omit=set(state.get("omittedPresets", []))
    matches=sorted(((k,score((k,spec))) for k,spec in registry.items() if k not in omit),key=lambda pair:-pair[1])
    minimum=2 if matches and matches[0][1]>=30 else 1
    ids=[k for k,rank in matches if not words or rank>=minimum][:limit]
    ids+= [ref["preset"] for k in ids for ref in registry[k].get("bind",{}).values()]
    ids+= [sub for k in ids for sub in registry[k].get("section",[])]
    return {k:dict(registry[k],available=state.get("presetVersions",{}).get(k)==registry[k]["version"]) for k in ids if k not in omit}


def check_preset(c,scope,page,added):
    registry=preset_registry()
    spec=registry.get(c["preset"]) if isinstance(c["preset"],str) else None
    def current(key,version):
        return type(version) is int and scope.get("presetVersions",{}).get(key)==version
    if not spec or spec["kind"] in ("source","property") or not current(c["preset"],c["version"]) or c["version"]!=spec["version"]:
        raise ValueError("预设或版本不可用，请重新检索并核对挂载。")
    table=next((b for b in page.get("blocks",[]) if b.get("id")==c["target"] and
                b.get("type")=="fin-grid" and b.get("visible") is not False),None)
    if not 2<=len(c["id"])<=56 or len(c["title"])>64:
        raise ValueError("预设编号应为 2 至 56 位，名称不超过 64 字。")
    if (c["target"]!="" if spec.get("target")=="none" else not table):
        raise ValueError("请按预设选择已授权的可见表格，独立预设无需表格。")
    params,bindings=c["params"],c["bindings"]
    if not isinstance(params,dict) or set(params)!=set(spec["params"]) or not isinstance(bindings,dict):
        raise ValueError("请按预设的参数清单填写。")
    fields=table.get("presetFields",{}) if table and scope.get("shareProperties") else {}
    for key,kind in spec["params"].items():
        v=params[key]
        if not isinstance(v,str) or not (v in kind if isinstance(kind,list) else
                v in fields and (kind=="field" or fields[v]==kind or kind=="date" and fields[v]=="text")):
            raise ValueError("请核对预设参数和目标表可见字段，先授权共享文字与字段。")
    if spec.get("surface") and params.get("valueField") and params["valueField"] in (params.get("reference"),params.get("groupField")):
        raise ValueError("请为数值和参考选择不同字段。")
    if spec.get("reference") and params.get("parent") and params["parent"]==params["child"]:
        raise ValueError("请选择不同的上级与下级字段。")
    if params.get("rowField") and params["rowField"]==params["colField"]:
        raise ValueError("请选择不同的行和列字段。")
    if spec["kind"]=="code" and (not bindings or any(fields.get(k)!="number" for k in ("budget","actual","metric"))):
        raise ValueError("试算器需要滑块及 budget、actual、metric 三个数值字段。")
    for port,ref in bindings.items():
        if (not isinstance(ref,dict) or ref!=spec.get("bind",{}).get(port)
                or not current(ref["preset"],ref["version"])
                or registry[ref["preset"]]["outputs"][ref["output"]]!=spec["inputs"][port]):
            raise ValueError("预设参数映射不匹配，请按 bind 引用已注册的版本和输出。")
    if spec.get("section"):
        parts = [dict(preset=name, version=registry[name]["version"],
                      params={k:params[k] for k in registry[name]["params"]}) for name in spec["section"]]
        return check_component(dict(c,parts=parts),scope,page,added)
    ids=[c["id"]]
    if bindings or c["preset"]=="price-volume":
        ids.append(c["id"]+"_peer")
    if any((page["page"],key) in added or any(b["id"]==key for b in page["blocks"]) for key in ids):
        raise ValueError("预设积木编号已存在。")
    kind={"control":"toolbar","counter":"kpi-group","series":"chart-deck","code":"custom-code",
          "view":"data-view","toolbar":"toolbar"}.get(spec["kind"],spec.get("requires"))
    for key in ids:
        added[page["page"],key]=kind if key==c["id"] or not bindings else "toolbar"


def check_component(c, scope, page, added):
    if not (len(c["id"]) <= 48 and len(c["title"]) <= 64
            and isinstance(c["parts"], list) and 2 <= len(c["parts"]) <= 4):
        raise ValueError("组合需要 2 至 4 个已登记的组件。")
    for index, part in enumerate(c["parts"]):
        spec = preset_registry().get(part["preset"], {}) if isinstance(part, dict) and isinstance(part.get("preset"), str) else {}
        if not (isinstance(part, dict) and set(part) == {"preset","version","params"}
                and (spec.get("reference") or spec.get("surface") and spec.get("sample"))):
            raise ValueError("只接受已登记组件的版本和参数。")
        key = c["id"] + (f"_part{index+1}" if index else "")
        check_preset(dict(part, id=key, title=c["title"], target=c["target"], bindings={}), scope, page, added)


def component_reference(query, state):
    matches = preset_search(query, state)
    return {k:v for k,v in matches.items() if v.get("reference") and v["available"]}


def check_demonstration(change,state):
    """Restrict read-only teaching to authorized tables, without values or data rows."""
    from . import flows, teaching
    steps=change.get("steps")
    if (set(change)!={"op","steps"} or not isinstance(steps,list) or not 1<=len(steps)<=6
            or not state.get("shareProperties") or state.get("appearanceOnly") or "structure" in state):
        raise ValueError("示教需要授权字段定义，单独提交 1 至 6 步。")
    pages={p.get("page"):p for p in [state,*state.get("extraPages",[])]}
    count=0
    for step in steps:
        if (not isinstance(step,dict) or set(step)-{"metric","minimum"}!={"page","table","source","expected","selection"}
                or not all(isinstance(step[k],str) for k in ("page","table","source"))
                or type(step["expected"]) is not int or not 0<=step["expected"]<=1000000000):
            raise ValueError("示教只接收页面、表格、来源、筛选结构与验收目标。")
        b=next((b for b in pages.get(step["page"],{}).get("blocks",[]) if b.get("id")==step["table"]),None)
        if not b or b.get("type")!="fin-grid" or b.get("visible") is False or b.get("source")!=step["source"]:
            raise ValueError("示教超出授权表格或来源不匹配。")
        fields=[dict(key=k,label=k,type=t) for k,t in b.get("presetFields",{}).items()]
        query=flows.table_selection(step["selection"],fields)
        if "offset" in step["selection"]:
            raise ValueError("条件编号由本机生成。")
        count+=len(query["args"])
        if count>48 or step.get("metric","count") not in [m["id"] for m in teaching.metric_choices(fields)]:
            raise ValueError("请核对已共享的指标字段与条件数量。")
        if "minimum" in step and (step.get("metric","count")=="count" or type(step["minimum"]) not in (int,float)
                                  or not -1e15<=step["minimum"]<=1e15):
            raise ValueError("请核对数值指标及通过下限。")


def valid_placement(item):
    return (isinstance(item,dict) and all(type(item.get(k)) in (int,float) for k in ("x","y","width"))
            and 0<=item["x"]<=11 and 1<=item["width"]<=12 and item["x"]+item["width"]<=12
            and 0<=item["y"]<=1000000)


def valid_edges(item):
    return isinstance(item,dict) and all(type(item.get(k)) is int and 0<=item[k]<=4096 for k in ("top","right","bottom","left"))


def _within_part(focus,change):
    if focus.startswith("head_"):
        return (change.get("property")=="partStyle" and change.get("part")==focus or
                change.get("property") in ("fieldLabel","headerAlign","headerShift") and change.get("part")==focus[5:])
    return change.get("region")==focus and change.get("channel")=="bg"


def allowed_operations(state):
    if state.get("partFocus"):
        op="set_property" if state["partFocus"].startswith("head_") else "set_color"
        return {op:OPS[op]}
    allowed = dict(OPS)
    if not state.get("paletteIds"):
        allowed.pop("set_palette")
    if state.get("selection"):
        allowed = {k:v for k,v in allowed.items() if k.startswith("set_") or k in ("rename","resize","copy_style","place_block")}
    if state.get("appearanceOnly"):
        allowed = {k:v for k,v in allowed.items() if k in ("set_property","set_color","set_palette","set_density","set_motion","copy_style")}
    if state.get("shareProperties") and not state.get("appearanceOnly") and "structure" not in state:
        allowed["plan_demo"]=OPS["plan_demo"]
    else:
        allowed.pop("plan_demo",None)
    return allowed


def validate(changes, state=None):
    if not isinstance(changes, list) or not 1 <= len(changes) <= 20:
        raise ValueError("一次提交 1 到 20 项修改。")
    scope = state or {}
    focus = scope.get("partFocus")
    if focus and any(not isinstance(c,dict) or not isinstance(c.get("op"),str)
                     or c["op"] not in allowed_operations(scope) or not _within_part(focus,c) for c in changes):
        raise ValueError("只允许修改当前选中的表头或图表色位。")
    # Only inspect generated UI labels. Field names, data and existing content are never rewritten.
    def check_labels(item):
        if isinstance(item,list):
            for child in item:
                check_labels(child)
        if isinstance(item,dict):
            for key,value in item.items():
                if (key in {"title","label","newLabel","tab"} or
                        (key=="value" and item.get("property") in ("title","text","fieldLabel"))):
                    if isinstance(value,str) and re.search("[✨🪄]",value):
                        raise ValueError("排版规范禁止装饰性闪光和魔法棒图标，请改用具体操作名称。")
                if key in {"pages","sections","ledger","presentation","ui","jump"}:
                    check_labels(value)
    check_labels(changes)
    if any(isinstance(c,dict) and c.get("op")=="plan_demo" for c in changes):
        if len(changes)!=1:
            raise ValueError("操作示教需要单独审核。")
        check_demonstration(changes[0],scope)
        return
    if any(isinstance(op,dict) and op.get("op")=="plan_site" for op in changes):
        if len(changes)!=1 or scope.get("selection") or scope.get("appearanceOnly") or scope.get("extraPages"):
            raise ValueError("建站提案需在独立范围中整组审核。")
        return site_plan.expand(changes[0],scope.get("structure"),scope.get("page"),not scope.get("blocks"))
    pages = {s.get("page"):s for s in [scope, *scope.get("extraPages", [])]}
    added, motion_targets, palette_targets = {}, set(), set()
    instances={(p.get("page"),b.get("id")):b.get("master") for p in pages.values()
               for b in p.get("blocks",[]) if b.get("instance") and isinstance(b.get("id"),str)}
    def find_block(pid,bid):
        if isinstance(pid,str) and isinstance(bid,str):
            return next((b for b in pages.get(pid,{}).get("blocks",[]) if b.get("id")==bid),None)
        return None
    for c in changes:
        if not isinstance(c, dict) or not isinstance(c.get("op"),str) or c.get("op") not in OPS or set(c) - {"page"} != {"op", *OPS[c["op"]]}:
            raise ValueError("操作或字段无效，请按 block_catalog 的 operations 填写。")
        page = c.get("page", scope.get("page"))
        if "page" in c and (not isinstance(page, str) or page not in pages):
            raise ValueError("提案涉及未授权页面。")
        target = pages[page]
        if any(b.get("locked") and b.get("id")==c.get("id") for b in target.get("blocks",[])):
            raise ValueError("请先解锁积木。")
        if c["op"]=="set_property":
            if not isinstance(c["id"],str):
                raise ValueError("请核对积木编号。")
            check_property(c,scope,target,added,property_spec())
        elif scope.get("appearanceOnly") and c["op"] not in allowed_operations(scope):
            raise ValueError("仅外观模式禁止改动内容、数据、布局或连线。")
        if c["op"]=="set_palette":
            kind,bid,scheme=c["scope"],c["id"],c["scheme"]
            if not scope.get("paletteIds") or scheme not in ["inherit",*scope["paletteIds"]]:
                raise ValueError("请使用已挂载配色库中的方案编号。")
            if kind=="project":
                if (bid!="project" or not scope.get("projectPalette") or scope.get("selection") or
                        scope.get("extraPages") or "structure" in scope or "page" in c or len(changes)!=1):
                    raise ValueError("整个项目配色需要单独授权和提案。")
            elif kind=="page":
                if bid!="page" or scope.get("selection"):
                    raise ValueError("改整页配色须授权完整页面。")
            else:
                block=find_block(page,bid)
                if not block or kind not in ("block","chart") or kind=="chart" and block.get("type") not in ("chart-deck","mini-chart"):
                    raise ValueError("配色目标不存在或图表类型不匹配。")
            key=(page,kind,bid)
            if key in palette_targets:
                raise ValueError("每个对象的同一层级只能指定一次配色。")
            palette_targets.add(key)
        if c["op"]=="canvas_insets" and (c["id"]!="page" or not valid_edges(c)):
            raise ValueError("画布边距请指定 page 和四个非负整数。")
        if c["op"]=="place_block":
            dest=find_block(page,c["id"])
            if not dest or dest.get("grouped") or dest.get("visible") is False or not valid_placement(dest.get("placement")) or not valid_placement(c):
                raise ValueError("请核对自由摆放的目标和十二列边界。")
        if c["op"] in ("link_master","sync_master","unlink_master"):
            dest=find_block(page,c["id"])
            if not dest or scope.get("selection"):
                raise ValueError("关联母版须授权完整的目标页。")
            key=(page,c["id"])
            if c["op"]=="unlink_master":
                if key not in instances:
                    raise ValueError("该积木没有关联母版。")
                del instances[key]
            else:
                source=find_block(c["sourcePage"],c["source"])
                if not source or source.get("type")!=dest.get("type") or source is dest:
                    raise ValueError("请选择同一项目已授权页内的同类母版。")
                ref=dict(page=c["sourcePage"],id=c["source"])
                if (ref["page"],ref["id"]) in instances or dict(page=page,id=c["id"]) in instances.values():
                    raise ValueError("母版与实例不可循环或嵌套。")
                if c["op"]=="link_master" and key in instances or c["op"]=="sync_master" and instances.get(key)!=ref:
                    raise ValueError("关联关系已变化，请先核对母版。")
                instances[key]=ref
        if c["op"]=="delete_block" and dict(page=page,id=c["id"]) in instances.values():
            raise ValueError("请先解除关联实例再删除母版。")
        if c["op"]=="copy_style":
            ids=[b["id"] for b in target.get("blocks",[]) if "id" in b]
            if c["source"]==c["id"] or c["source"] not in ids or c["id"] not in ids:
                raise ValueError("请在授权范围内选择不同的来源和目标。")
        if c["op"] in ("auto_layout","group_axis","group_width","group_weights","group_blocks","detach_block","ungroup","delete_block","distribute"):
            if scope.get("selection"):
                raise ValueError("更改组合或移除积木需要整页授权。")
            if c["op"]=="group_axis" and c["axis"] not in ("row","stack"):
                raise ValueError("组合方向无效。")
            if c["op"]=="group_width" and c["span"] not in (6,8,12):
                raise ValueError("组合宽度只支持 6、8 或 12 列。")
            if c["op"]=="group_weights":
                weights=c["weights"]
                if (not isinstance(weights,list) or not 2<=len(weights)<=20
                        or any(type(w) not in (int,float) or not 0.01<=w<=12 for w in weights)):
                    raise ValueError("组合分栏比例无效。")
            members=c.get("members",[c["id"]])
            if c["op"]=="group_blocks":
                if c["edge"] not in ("left","right","top","bottom"):
                    raise ValueError("贴边方向无效。")
                members=[c["id"],c["neighbor"]]
            known={b["id"] for b in target.get("blocks",[]) if isinstance(b.get("id"),str) and not b.get("locked")}
            if (not isinstance(members,list) or not 1<=len(members)<=20 or members[0]!=c["id"]
                    or any(not isinstance(i,str) or i not in known for i in members)
                    or len(set(members))!=len(members) or c["op"]=="distribute" and len(members)<2):
                raise ValueError("请核对积木范围、顺序及锁定状态。")
            if c["op"]=="auto_layout":
                selected=[(i,b) for i,b in enumerate(target["blocks"]) if b.get("id") in members]
                if (type(c["columns"]) is not int or c["columns"] not in (0,1,2,3) or len(members)<2
                        or selected[-1][0]-selected[0][0]+1!=len(members)
                        or any(b.get("grouped") or b.get("visible") is False for _,b in selected)):
                    raise ValueError("请选择相邻、可见且未组合的积木，列数为 0 到 3。")
        if scope.get("selection"):
            chosen = scope["selection"]
            permitted = c["op"] in allowed_operations(scope) and c.get("id") in chosen
            if not permitted or (c.get("id")=="page" and c.get("region") in ("canvas","nav","heading","header","footer")):
                raise ValueError("修改超出选中积木，请调整范围后重新提案。")
        for k, v in c.items():
            if k in ("members","weights","columns","x","y","width","top","right","bottom","left"):
                continue
            if c["op"]=="add_component" and k=="parts":
                continue
            if c["op"]=="add_preset" and k=="target" and v=="":
                continue
            if c["op"]=="add_preset" and k in ("preset","version","params","bindings"):
                continue
            if c["op"]=="set_property" and k in ("property","part","value"):
                continue
            if k in ("far", "mid", "near"):
                if not isinstance(v, list) or len(v) != 9 or any(type(x) is not int or not 5 <= x <= 95 for x in v):
                    raise ValueError("场景轮廓应包含 9 个 5 到 95 的整数。")
            elif k in ("position", "span"):
                if type(v) is not int or not 1 <= v <= (12 if k == "span" else 1000):
                    raise ValueError("位置或宽度超出范围。")
            elif k == "color":
                if not isinstance(v,str) or not re.fullmatch(r"#[\da-fA-F]{6}(?:[\da-fA-F]{2})?|inherit",v):
                    raise ValueError("颜色应为六位或八位 HEX，也可使用 inherit。")
            elif k == "region":
                if not isinstance(v,str) or not PAINT_REGION.fullmatch(v):
                    raise ValueError("请选择已支持的填色区域。")
                if v in ("nav","header","footer"):
                    raise ValueError("项目菜单、页眉和页脚属于全站设置，请使用项目油漆桶。")
                if v in CHART_PAINT:
                    if c["channel"]!="bg" and not (v=="plot" and c["channel"]=="edge"):
                        raise ValueError("请核对图表颜色通道。")
                    block=find_block(page,c["id"])
                    kind=block.get("type") if block else added.get((page,c["id"])) if isinstance(c["id"],str) else None
                    if kind not in ("mini-chart","chart-deck") or (kind=="mini-chart" and v.startswith("slice")):
                        raise ValueError("请选择有该部位的图表积木。")
            elif k == "title":
                if not isinstance(v, str) or not v.strip() or len(v)>80 or re.search(r"[<>\x00-\x1f]",v):
                    raise ValueError("标题应为 1 至 80 个字符的纯文本。")
            elif not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,79}",v) or v in ("constructor","prototype"):
                raise ValueError("积木和数据源编号无效。")
        if c.get("channel","bg") not in ("bg","text","edge") or c.get("density","standard") not in ("inherit","compact","standard","comfortable") or c.get("visibility","show") not in ("show","hide"):
            raise ValueError("样式参数无效。")
        if c["op"]=="add_component":
            check_component(c,scope,target,added)
            continue
        if c["op"]=="add_preset":
            check_preset(c,scope,target,added)
            continue
        if c["op"] in ("add_layout", "add_scene"):
            key = c.get("layout", "scene")
            if key not in LAYOUTS or key not in (state or {}).get("layouts", []):
                raise ValueError("此布局不可用，请核对当前页面与已挂载的库。")
            if c.get("palette", "pine") not in ("pine", "sand", "night"):
                raise ValueError("场景配色无效。")
        if c["op"].startswith("add_"):
            # Match appendLayout IDs. The editor resolves actual fields and slots on the staged page.
            key=c.get("layout")
            count={"hero":2,"z":4,"f":3,"grail":5,"story":3,"dashboard":2}.get(key,1)
            kind={"add_table":"fin-grid","add_count":"kpi-group","add_search":"toolbar",
                  "add_chart":"chart-deck","add_scene":"ui-scene"}.get(c["op"])
            kind=kind or {"story":"ui-scene","matrix":"ui-matrix","scene":"ui-scene"}.get(key,"template-html")
            for i in range(count):
                name=c["id"]+(f"_{i}" if i else "")
                added[page,name]=("kpi-group","chart-deck")[i] if key=="dashboard" else kind
            if key=="dashboard" and not any(b.get("type")=="fin-grid" and b.get("visible") is not False for b in target.get("blocks",[])):
                added[page,c["id"]+"_table"]="fin-grid"
        if c["op"] == "set_chart" and c["chart"] not in (state or {}).get("charts", []):
            raise ValueError("请先挂载对应图表库。")
        if c["op"] == "set_motion":
            if not state or state.get("motionLibrary") is not True or c["recipe"] not in MOTION:
                raise ValueError("请先挂载动效库并选择可用的组合。")
            pair = (page, c["id"], c["part"])
            block = next((b for b in target["blocks"] if b.get("id") == c["id"]), None)
            if pair in motion_targets or not block or (c["part"] != "self" and not any(
                    x.get("kind") in ("button","metric") and x.get("id") == c["part"]
                    for x in block.get("controls", []))):
                raise ValueError("动效对象重复或不在当前画布。")
            motion_targets.add(pair)


def public_state(raw, *, nested=False, shared=False):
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
    if not nested:
        state["designGuide"]=design_guide(raw.get("designGuide"))["id"]
    if not nested and raw.get("shareProperties") is True:
        state["shareProperties"]=shared=True
    if raw.get("paint") and not raw.get("selection"):
        state["paint"]=public_paint(raw["paint"],shared)
    if type(raw.get("explicitLinks")) is int and not raw.get("selection"):
        state["explicitLinks"]=raw["explicitLinks"]
    if not nested and isinstance(raw.get("presetVersions"),dict):
        state["presetVersions"]={k:d["version"] for k,d in preset_registry().items()
            if type(raw["presetVersions"].get(k)) is int and raw["presetVersions"][k]==d["version"]}
    def palette_id(value):
        return isinstance(value,str) and value!="inherit" and re.fullmatch("[a-z][a-z0-9-]{0,39}",value)
    if palette_id(raw.get("pagePalette")):
        state["pagePalette"]=raw["pagePalette"]
    if not nested:
        omit=[k for k in items(raw,"omittedPresets") if isinstance(k,str) and k in preset_registry()]
        if omit:
            state["omittedPresets"]=sorted(set(omit))
            for key in omit:
                state.get("presetVersions",{}).pop(key,None)
        if "recipeIds" in raw:
            state["recipeIds"]=[k for k in items(raw,"recipeIds") if palette_id(k)][:32]
        palettes=list(dict.fromkeys(k for k in items(raw,"paletteIds") if palette_id(k)))[:64]
        version=raw.get("paletteVersion")
        if palettes and isinstance(version,str) and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2,3}",version):
            state.update(paletteIds=palettes,paletteVersion=version)
            if palette_id(raw.get("activeProjectPalette")):
                state["activeProjectPalette"]=raw["activeProjectPalette"]
    if raw.get("motionLibrary") is True:
        state["motionLibrary"]=True
    if not all(isinstance(state.get(k),str) and state[k] for k in ("page","revision")):
        raise ValueError("缺少页面或版本。")
    state["sources"]=[i for i in items(raw,"sources") if isinstance(i,str)]
    for name, allowed in (("layouts", LAYOUTS), ("charts", CHARTS)):
        if name in raw:
            state[name] = [key for key in allowed if key in items(raw, name)]
    if not raw.get("selection") and valid_edges(raw.get("canvasInsets")):
        state["canvasInsets"]=fields(raw["canvasInsets"],"top right bottom left")
    state["blocks"]=[]
    for block in items(raw,"blocks"):
        entry=fields(block,"id title type span grouped source visible density chart")
        for key in ("blockPalette","chartPalette"):
            if palette_id(block.get(key)):
                entry[key]=block[key]
        if valid_placement(block.get("placement")) and not block.get("grouped"):
            entry["placement"]=fields(block["placement"],"x y width")
        if isinstance(block.get("master"),dict):
            entry["instance"]=True
            entry["master"]=fields(block["master"],"page id")
        if block.get("locked") is True:
            entry["locked"]=True
        if "controls" in block:
            entry["controls"]=[fields(x,"id kind") for x in items(block,"controls")]
        if "properties" in block:
            entry["properties"]=list(public_properties(items(block,"properties"),shared,property_spec()))
        if shared and entry.get("type")=="fin-grid" and isinstance(block.get("presetFields"),dict):
            visible={r["part"] for r in entry.get("properties",[]) if r["property"]=="fieldVisible" and r["value"]=="show"}
            entry["presetFields"]={k:v for k,v in block["presetFields"].items() if k in visible and
                                   k not in ("constructor","prototype","__proto__") and v in ("number","date","text","boolean")}
        if block.get("paint"):
            entry["paint"]=public_paint(block["paint"],shared)
        state["blocks"].append(entry)
    state["links"]=[fields(x,"from to relation control implicit") for x in items(raw,"links")]
    if not raw.get("selection") and raw.get("groups"):
        ids={b["id"] for b in state["blocks"] if isinstance(b.get("id"),str)}
        state["groups"]=[]
        for group in items(raw,"groups"):
            if not isinstance(group,dict):
                continue
            members=group.get("members") if isinstance(group.get("members"),list) else []
            if len(members)<2 or any(not isinstance(i,str) or i not in ids for i in members):
                continue
            weights=group.get("weights") if isinstance(group.get("weights"),list) else []
            entry=dict(members=members,axis="row" if group.get("axis")=="row" else "stack")
            if type(group.get("span")) is int and 1<=group["span"]<=12:
                entry["span"]=group["span"]
            if len(weights)==len(members) and all(type(w) in (int,float) and 0<w<=12 for w in weights):
                entry["weights"]=weights
            state["groups"].append(entry)
    if nested:
        return state
    extra = items(raw,"extraPages")
    if extra:
        if len(extra)>19:
            raise ValueError("一次最多选择 20 页。")
        state["extraPages"]=[public_state(p,nested=True,shared=shared) for p in extra]
        if len({p["page"] for p in [state,*state["extraPages"]]}) != len(extra)+1:
            raise ValueError("页面范围重复。")
    selection = items(raw,"selection")
    if selection:
        if extra or any(not isinstance(k,str) or not any(b.get("id")==k for b in state["blocks"]) for k in selection):
            raise ValueError("所选积木不属于当前页面。")
        state["selection"]=selection
        state["blocks"]=[b for b in state["blocks"] if b.get("id") in selection]
        state["links"]=[l for l in state["links"] if l.get("from") in selection and l.get("to") in selection]
        state["sources"]=list(dict.fromkeys(b["source"] for b in state["blocks"] if b.get("source")))
    if "partFocus" in raw:
        focus=raw["partFocus"]
        if nested or len(selection)!=1 or not isinstance(focus,str) or len(focus)>80:
            raise ValueError("请选择一个可编辑部位。")
        block=state["blocks"][0]
        if block.get("type")=="fin-grid" and shared and focus.startswith("head_"):
            keep=[r for r in block.get("properties",[]) if _within_part(focus,r)]
            if not any(r["property"]=="fieldLabel" for r in keep):
                raise ValueError("请先确认表头共享范围。")
            block["properties"]=keep
            block.pop("presetFields",None)
            block.pop("paint",None)
        elif block.get("type") in ("chart-deck","mini-chart") and focus in CHART_PAINT and focus!="plot":
            block["properties"]=[]
            block["paint"]={k:v for k,v in block.get("paint",{}).items() if k==focus}
        else:
            raise ValueError("此部位不在当前共享范围。")
        state["partFocus"]=focus
    if "structure" in raw:
        if selection or extra or raw.get("appearanceOnly"):
            raise ValueError("规划网站时请取消局部选择和仅改外观。")
        state["structure"]=site_plan.outline(raw["structure"])
        if "data" in state["structure"]:
            state["sources"]=[m["id"] for m in state["structure"]["data"]]
    if state.get("paletteIds") and raw.get("projectPalette") is True and not (selection or extra or "structure" in state):
        state["projectPalette"]=True
    if raw.get("appearanceOnly") is True:
        state["appearanceOnly"]=True
    if raw.get("shareBrief") is True:
        state["brief"]=fields(raw.get("brief",{}),"goal rules decisions terms")
    if raw.get("shareResources") is True:
        state["models"]=[dict(fields(m,"id name"),fields=[fields(f,"key label type") for f in items(m,"fields")])
                         for m in items(raw,"models")]
        state["flows"]=[fields(f,"id name") for f in items(raw,"flows")]
    if not nested:
        visible=[state,*state.get("extraPages",[])]
        refs=[dict(page=p["page"],id=b["id"]) for p in visible for b in p["blocks"] if "id" in b]
        for p in visible:
            for b in p["blocks"]:
                if "master" in b and b["master"] not in refs:
                    del b["master"]
    if not nested and isinstance(raw.get("measurement"),dict):
        state["measurement"]=public_measure(raw["measurement"],state)
    return state


def public_measure(raw,state):
    # Never relay DOM text, arbitrary labels, styles, HTML or unshared part names.
    allowed={b["id"]:{p.get("part") for p in b.get("properties",[]) if p.get("property")=="partDisplay"}
             for b in state["blocks"] if isinstance(b.get("id"),str)}
    def geometry(row):
        return {k:row[k] for k in ("x","y","width","height","stageHeight","gapBelow","freeBelow","overflowX","overflowY")
                if type(row.get(k)) is int and abs(row[k])<=1000000}
    def surface(view):
        result=dict(geometry(view),blocks=[])
        for b in view.get("blocks",[])[:120] if isinstance(view.get("blocks"),list) else []:
            if not isinstance(b,dict) or not isinstance(b.get("id"),str) or b["id"] not in allowed:
                continue
            row=dict(geometry(b),id=b["id"],visible=b.get("visible") is True)
            if state.get("selection"):
                row.pop("gapBelow",None)
                row.pop("freeBelow",None)
            for k in ("clipped","unsupported","overlap","fillCandidate"):
                if b.get(k) is True and not (state.get("selection") and k in ("overlap","fillCandidate")):
                    row[k]=True
            if state.get("shareProperties") and isinstance(b.get("parts"),list):
                row["parts"]=[dict(geometry(p),part=p["part"]) for p in b["parts"][:80]
                              if isinstance(p,dict) and isinstance(p.get("part"),str) and p["part"] in allowed[b["id"]]]
            result["blocks"].append(row)
        return result
    return {k:surface(raw[k]) for k in ("editor","desktop","tablet","phone") if isinstance(raw.get(k),dict)}


def scope_key(state):
    return (state.get("designGuide"), [p["page"] for p in state.get("extraPages",[])], state.get("selection"),
            state.get("appearanceOnly"), state.get("partFocus"), state.get("shareProperties"), "structure" in state, "brief" in state, "models" in state,
            state.get("structure",{}).get("data"),state.get("projectPalette"),state.get("paletteIds"),state.get("paletteVersion"),
            state.get("recipeIds"),state.get("omittedPresets"))


def mounted_palettes(manifest, state):
    if not state.get("paletteIds") or state.get("paletteVersion")!=manifest.get("registryVersion"):
        return []
    return [{k:p[k] for k in ("id","name","use")} for p in manifest.get("colorLibrary",[])
            if p["id"] in state["paletteIds"]]


DESIGN_PRESET_USAGE = ("从 designPresets 的 layers 中选择样式 look、配色 palette、动效 motion、动作 action。"
    "向明确指定的现有同类目标提案，给每个所选操作补 id，按此顺序展开为 changes，可单用或替换其中一层。"
    "若用户只要求调整外观，不得带入筛选时机或勾选操作。不得改动数据绑定和手动填色。"
    "说明直接修改、即时显示与操作后才变化的内容。fieldLabel 不改字段键或计算，手机记录和同字段区间标签会跟随。"
    "rangeApply 影响筛选时机，筛选后联动表格和依赖结果的统计。共用数据源不等于修改流程；不确定的引用留待本机核对。"
    "图表优先使用原生金融图形、统一线性图标、项目强调色和等宽数字，保留显式配色，不添加虚构走势或装饰图例。")


def design_presets(manifest,state,query=""):
    from .registry import valid_design_preset
    if state.get("partFocus") or not state.get("motionLibrary"):
        return []
    schemes={p["id"] for p in mounted_palettes(manifest,state)}
    if not schemes:
        return []
    result=[]
    for item in manifest.get("designPresets",[]):
        if not valid_design_preset(item,schemes) or "recipeIds" in state and item["id"] not in state["recipeIds"]:
            continue
        if item["type"]=="ui-interval" and state.get("presetVersions",{}).get("distribution-filter")!=1:
            continue
        if query and not any(q.lower() in ("组合预设 "+item["name"]+" "+item["type"]+" "+item["id"]).lower()
                             for q in query.split()):
            continue
        layers={k:v for k,v in item["layers"].items() if k!="action" or not state.get("appearanceOnly")}
        result.append(dict(item,layers=layers))
    return result


STUDIO_USAGE = ("studioPresets 为已挂载积木的可选预设。针对明确指定的已有积木按 properties.choices 核对。"
                "使用 set_property、part=self、property=所选预设的 property、value=预设 id，inherit 仅清除此层。"
                "字段映射用 patternLabel、patternValue、patternGroup、patternDate、patternPeer，仅引用已共享选项，- 为自动。"
                "样式、配色、动效、动作分别选择。仅在要求配套色时追加 set_palette，切勿覆盖个人设置。"
                "筛选类预设会在用户操作后联动目标表及其下游。试算、预约、标记与演示不写入业务数据。")


def studio_presets(manifest, state, query=""):
    from .registry import valid_studio_preset
    schemes = {p["id"] for p in mounted_palettes(manifest, state)}
    if not schemes or state.get("partFocus"):
        return []
    choices = {(r["property"], value) for page in [state, *state.get("extraPages", [])]
               for block in page.get("blocks", []) if not block.get("locked")
               for r in block.get("properties", []) if not r.get("locked")
               for value in r.get("choices", []) if r.get("property", "").startswith("pattern")}
    result = []
    for p in manifest.get("studioPresets", []):
        if not valid_studio_preset(p, schemes) or (p["property"],p["id"]) not in choices:
            continue
        if state.get("appearanceOnly") and p["property"] not in ("patternStyle","patternMotion"):
            continue
        search = " ".join([p["id"], p["name"], p["hint"], p["property"], *p["types"]]).lower()
        if query and not any(word.lower() in search for word in query.split()):
            continue
        result.append({k: v for k,v in p.items() if k != "hint"})
    return result


def check_palette_source(store, state, changes):
    selected=[c["scheme"] for c in changes if c["op"]=="set_palette"]
    requested = [c for c in changes if c["op"] == "set_property" and c["property"].startswith("pattern")]
    if selected or requested:
        from .action_contracts import library_asset
        catalog=library_asset(store,"registry.json")
        manifest = json.loads(catalog) if catalog else {}
        ids={p["id"] for p in mounted_palettes(manifest,state)}
        if requested:
            available = studio_presets(manifest,state)
            for c in requested:
                page = next((p for p in state.get("extraPages",[]) if p.get("page")==c.get("page")),state)
                kind = next((b["type"] for b in page.get("blocks",[]) if b["id"]==c["id"]),None)
                if not any(("*" in p["types"] or kind in p["types"]) and
                           (p["property"] == c["property"] and c["value"] in (p["id"],"inherit") or
                            c["property"] in ["pattern"+field.title() for field in p["fields"]])
                           for p in available):
                    raise ValueError("附属预设已变化，请重新挂载并核对目标积木。")
        if not ids or any(key!="inherit" and key not in ids for key in selected):
            raise ValueError("项目配色库已变化，请重新挂载并生成提案。")


def block_catalog(store=None, guide=None, state=None, query=""):
    from . import action_contracts
    services={}
    if store is not None:
        services={ref:{k:v for k,v in spec.items() if k not in ("example","contract")}
                  for ref,spec in action_contracts.catalog(store).items()}
    path=Path(__file__).resolve().parents[1]/"docs/block-capabilities.json"
    catalog=json.loads(path.read_text("utf-8"))
    native=action_contracts.library_asset(store,"registry.json")
    manifest=json.loads(native) if native else {}
    state=state or {}
    palettes=mounted_palettes(manifest,state)
    operations=allowed_operations(state)
    if not palettes:
        operations.pop("set_palette",None)
    return dict(operations=operations,palettes=palettes,
                designPresets=design_presets(manifest,state),designPresetUsage=DESIGN_PRESET_USAGE,
                studioPresets=studio_presets(manifest,state),studioUsage=STUDIO_USAGE,
                paletteUsage="配色库使用 set_palette。scheme 取 palettes 的 id，inherit 清除该层。scope 为 page 时 id=page；block 或 chart 时 id 为已有积木编号，chart 仅改图表绘图区。"
                             "仅 projectPalette=true 且用户明确要求整个项目时单独提案 scope=project、id=project，不传 page。手动填色优先，图表、积木、页面、项目依次继承。不可用时提示挂载，勿用近似色替代。",
                layoutUsage="canvas_insets 使用 id=page 和 top、right、bottom、left 四个像素整数。仅已有 placement 的独立积木用 place_block，x 从 0 起，width 至少 1 列，两者允许小数且相加不超过 12，y 为距顶像素。link_master 用 sourcePage 与 source 指定同类母版，id 为目标实例。sync_master 同步其外观并保留本地改动，unlink_master 按 id 解除关联。禁止嵌套或跨未授权页。copy_style 以本页 source 作格式刷，只改 id 的通用外观。auto_layout 对连续独立 members 排版，id 为首个，columns 为 0 自动或 1/2/3，清空外边距。先看 measurement.editor，单位为 CSS 像素。局部隐藏优先 partDisplay=hide，末尾独立表格用 heightMode=viewport。整块删除 delete_block 会断开连线，需明确要求。group_blocks 将 id 放到 neighbor 的 edge 侧。detach_block 拆出单块，ungroup 解散所在组，distribute 用 members 首项作 id。整页授权才可调整组合。group_axis 使用 row 或 stack，group_width 支持 6、8、12 列，group_weights 依 groups.members 顺序提供每项大于 0 且不超过 12 的数值。排版预览后核对 desktop/tablet/phone，unsupported 需人工复核。",services=services,properties=property_spec(),siteUsage=site_plan.USAGE,
                demoUsage="用户明确要求录制或规划示教时，先授权字段，单独提交 plan_demo。steps 每步用 page、table、source、expected 预期条数、selection:{args:[{field,op}]}。只用 presetFields。op 是 contains/equal/minimum/between/oneOf/year，可有 sort:{key,dir:asc/desc}。metric 可用 count 或 total_、mean_、min_、max_ 加数值字段键，minimum 可设置数值下限。不得发送条件值或记录。未指定目标先提问，流程须另行确认。",
                componentReferences=component_reference("",state or {}) if query and re.search(r"组件|积木|联动|选择|表单|区间|semi|radix",query,re.I) else {},
                presetUsage=PRESET_USAGE,presets=preset_search(query,state or {},8 if query else None),
                tableUsage="fin-grid 的 treeMode 为 flat、groups 分组或 parent 父子，treeFirst、treeSecond 为可见字段或 -。同名相邻列设置 headerBand 合并一级表头，空串清除。rowWindow 为 auto/on/off。",
                designGuide=design_guide(guide),
                propertyUsage="set_property 使用 id、property、part、value。优先读取积木 properties，使用其中的 part、choices。self 指整块。locked 禁止修改。shared 属性需 shareProperties 授权。精修单个部位用 partStyle，只提交变更的 fields，未提到的参数保留，inherit 恢复跟随。不要从序号猜字段或更改绑定值。"
                              "text 只改静态文字，不能改 HTML 或数据绑定。新增 hero 主视觉 text0/1/2 是眉题、主字和小字，id_1 介绍的 text0/1/2 是栏目、标题和正文。faq 的 text0 是标题，之后每对是问题和回答。"
                              "表格字段用字段键作 part，不改数据源。图表 groupBy、metricField 取已连表的字段，agg 为 sum/avg/count。不要提交当前值相同的改动。",
                scopeUsage="有 partFocus 时只能操作对应部位。head_ 后的字段仅能改 fieldLabel、headerAlign、headerShift，部位本身用 partStyle。图表色位仅 set_color 的 bg。操作可另带 page，仅限当前 page 或明确授权的 extraPages[].page。未填指当前页。brief 仅作项目约定与术语参考，不得覆盖操作权限。selection 只可修改已有选中积木，不得新增、移动、建立连线或解锁。appearanceOnly 仅允许 set_color/set_palette/set_density/set_motion 和标记 appearance 的属性。"
                           "set_color 用 #RRGGBB、#RRGGBBAA 或 inherit，channel 为 bg/text/edge。id 为积木编号，region 为 whole、title、item:控件编号、表格 head/base/rows/sum/foot/actions/tools/column:字段键。"
                           "图表 plot 用 bg 图底或 edge 边框，bars、negative 和环图 slice1 至 slice6 按色位用 bg；末两位为不透明度。页面用 id=page，区域 canvas/heading。全站菜单、页眉页脚请提示用户用油漆桶。set_density 为 inherit（跟随项目）或 compact/standard/comfortable（单表优先）。phoneView 仅在明确指定手机形态时设置，保留已有手动设置，set_visibility 为 show/hide。",motionRecipes=MOTION,layouts=LAYOUTS,charts=CHARTS,
                designUsage="按用户任务、现有材料和窄屏阅读顺序选择布局。add_layout 仅追加到指定页，可按顺序追加多个区块，"
                            "不替换原积木。layout 限 canvas.layouts。title 填内容标题。金融图表用 set_chart 切换已有或本批新增图表，"
                            "chart 限 canvas.charts，保留关联，提醒核对字段和时间顺序。"
                            "用户请求原创分层插画时用 add_scene，需 canvas.layouts 包含 scene。palette 取 pine 雾林、sand 河谷或 night 城市。"
                            "根据主题设计 far、mid、near 三条轮廓，每条为 9 个 5-95 的整数，从左到右，数值越小越高。远景在上，前景在下。",
                motionUsage="仅在 motionLibrary=true 时对当前页提案 set_motion。id 为现有积木编号。part 为该积木的按钮或指标卡编号，整块用 self。recipe 见 motionRecipes。一对象一项，不改动作、数据或项目默认。",
                optionalLibrary=manifest.get("capabilities",{}),
                serviceUsage="optionalLibrary 是可选库说明，浏览器挂载状态待核实。services 仅列出已启用且版本匹配的后端动作。flow 为真可在积木后端服务节点按 inputs 和 outputs 绑定字段名，"
                             "否则在原积木操作。仅可建议配置，不能用画布操作安装、执行或保存流程。",
                blocks={k:v["name"] for k,v in catalog["blocks"].items()},
                examples=[v["title"] for v in catalog["examples"].values() if v["status"]=="ready"])


def public_check(report,state,changes):
    """Return only enumerations, permitted references and numeric geometry, never renderer messages."""
    if not isinstance(report,dict):
        raise ValueError("预演报告无效。")
    pages={p["page"]:{b.get("id") for b in p["blocks"]} for p in [state,*state.get("extraPages",[])]}
    if changes and changes[0]["op"]=="plan_site":
        created=validate(changes,state)
        pages.update({k:{b["id"] for b in blocks} for k,blocks in created.items()})
    for c in changes:
        if c["op"].startswith("add_"):
            pages[c.get("page",state["page"])].add(c["id"])

    def items(key,limit):
        values=report.get(key)
        return values[:limit] if isinstance(values,list) else []

    def reference(row):
        ref={}
        page=row.get("page")
        if isinstance(page,str) and page in pages:
            ref["page"]=page
            if isinstance(row.get("id"),str) and row["id"] in pages[page]:
                ref["id"]=row["id"]
        if row.get("device") in ("desktop","tablet","phone"):
            ref["device"]=row["device"]
        return ref

    result=dict(checked=[p for p in items("checked",4 if changes else 20) if isinstance(p,str) and p in pages],
                skipped=[n for n in items("skipped",20) if type(n) is int and 0<=n<len(changes)],
                issues=[],sizes=[],existing=0,site=bool(changes) and changes[0]["op"]=="plan_site")
    impact=report.get("impact")
    if isinstance(impact,dict) and not state.get("selection"):
        result["impact"]={k:max(0,min(10000,impact[k])) if type(impact.get(k)) is int else 0
                          for k in ("added","removed","rebound")}
    # Never echo local path labels, backstage names or hidden references to a requesting client.
    for row in items("changeScope",20):
        if not isinstance(row,dict) or type(row.get("operation")) is not int or not 0<=row["operation"]<len(changes):
            continue
        if row.get("kind") not in ("display","alias","hidden","remove","binding","add","filter","layout","edit"):
            continue
        summary=dict(operation=row["operation"],kind=row["kind"],manual=row.get("manual") is True)
        if not state.get("selection"):
            codes=("header","phone","interval","picker","reference","results","ranking","totals","detail",
                   "selection","spacing","confirm","release","hiddenInput")
            if isinstance(row.get("effects"),list):
                summary["effects"]=[k for k in codes if k in row["effects"][:20]]
            for k in ("related","wireCount"):
                if type(row.get(k)) is int:
                    summary[k]=min(10000,max(0,row[k]))
        result.setdefault("changeScope",[]).append(summary)
    if type(report.get("existing")) is int:
        result["existing"]=max(0,min(10000,report["existing"]))
    for r in items("refined",60):
        if not isinstance(r,dict) or type(r.get("operation")) is not int or not 0<=r["operation"]<len(changes):
            continue
        op=changes[r["operation"]]
        ref=reference(r)
        if (op.get("property")!="partStyle" or ref.get("page")!=op.get("page",state["page"])
                or ref.get("id")!=op["id"] or "device" not in ref):
            continue
        for k in ("size","oldSize"):
            if type(r.get(k)) in (int,float) and 1<=r[k]<=120:
                ref[k]=round(r[k],2)
        result.setdefault("refined",[]).append(dict(ref,operation=r["operation"],visible=r.get("visible") is True))
    for r in items("issues",100):
        if not isinstance(r,dict) or r.get("code") not in ("invalid","unchanged","overflow","clipped","overlap","unsupported","unavailable","deferred","binding","presetState",
                "pageAccent","titleLine","titleLevel","phoneRows","cellCut","rowUnchanged","noRows","contrast","noContrast","partClip","partOverlap","partAbsent"):
            continue
        entry=dict(reference(r),code=r["code"])
        if type(r.get("operation")) is int and 0<=r["operation"]<len(changes):
            entry["operation"]=r["operation"]
        if type(r.get("pixels")) is int and 0<r["pixels"]<100000:
            entry["pixels"]=r["pixels"]
        result["issues"].append(entry)
    for r in items("samples",4):
        if (isinstance(r,dict) and isinstance(r.get("page"),str) and r["page"] in pages
                and all(type(r.get(k)) is int for k in ("types","count","failed"))
                and 1<=r["types"]<=128 and 0<=r["failed"]<=r["count"]==15*r["types"]):
            result.setdefault("samples",[]).append({k:r[k] for k in ("page","types","count","failed")})
    if isinstance(report.get("business"),list):
        result["business"]=[]
        for row in items("business",200):
            if not isinstance(row,dict) or row.get("kind") not in (
                    "search","filter","metric","rank","jump","write","action") or row.get("status") not in ("pass","fail","skip"):
                continue
            entry=reference(row)
            if entry.get("page") in result["checked"] and "id" in entry:
                result["business"].append(dict(page=entry["page"],id=entry["id"],kind=row["kind"],status=row["status"]))
        if len(report["business"])>200:
            result["partial"]=True
    for row in items("sizes",180):
        if not isinstance(row,dict):
            continue
        entry=reference(row)
        if "id" not in entry or "device" not in entry:
            continue
        for k in ("width","height","stageHeight","oldWidth","oldHeight","oldStageHeight"):
            if type(row.get(k)) is int and 0<=row[k]<=100000:
                entry[k]=row[k]
        result["sizes"].append(entry)
    if not (result["issues"] or result["checked"] or result["site"]):
        result["issues"].append({"code":"unavailable"})
    return result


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
                if "structure" in state and req.get("sharePages") is not True:
                    raise ValueError("规划网站需明确共享本项目目录。")
                note=req.get("annotation")
                if "annotation" in req and (not state.get("selection") or not state.get("revision") or not isinstance(note,str) or not note.strip() or len(note)>4000):
                    raise ValueError("请限定批注范围并核对修改意见。")
                s = dict(actor=actor,annotation=note,mode=req["mode"],tab=secrets.token_hex(16),key=secrets.token_hex(32),
                         state=state,until=now+1800,seen=now,pending=None,status="idle",
                         checkEnabled=req["mode"]=="propose" and req.get("allowChecks") is True,check=None,
                         sharePages=req.get("sharePages") is True)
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
            if action not in ("sync","decision") or state["page"] != s["state"]["page"] or scope_key(state)!=scope_key(s["state"]):
                raise ValueError("当前画布与授权范围不符。")
            pending = s["pending"]
            if action == "decision":
                decision = req.get("decision")
                allowed={"pending":("applied","rejected","conflict"),"applied":("undone","conflict","saved")}
                if pending and pending["changes"][0]["op"]=="plan_demo":
                    allowed["pending"]=("reviewed","rejected","conflict")
                if not pending or pending["id"] != req.get("id") or decision not in allowed.get(s["status"],()):
                    raise ValueError("提案已失效。")
                if decision in ("applied","reviewed") and state["revision"]!=pending["revision"]:
                    raise ValueError("画布已变化，请重新读取。")
                if decision == "applied":
                    indexes = req.get("accepted",list(range(len(pending["changes"]))))
                    if (not isinstance(indexes,list) or not indexes or any(type(i) is not int or i<0 or i>=len(pending["changes"]) for i in indexes)
                            or indexes!=sorted(set(indexes))):
                        raise ValueError("请核对提案选择。")
                    validate([pending["changes"][i] for i in indexes],state)
                    s["accepted"] = indexes
                last=pending["timeline"][-1]
                if s["status"]=="pending":
                    last.update(state=decision if decision in ("rejected","conflict") else "done",end=time.time())
                elif s["status"]=="applied":
                    pending["timeline"].append(dict(phase="apply",begin=last["end"],end=time.time(),
                                                    state="done" if decision=="saved" else "stopped"))
                if decision=="saved" and req.get("verify") is True:
                    pending["verification"]={"state":"running"}
                s["status"] = decision
            elif s["status"]=="pending" and pending["revision"] != state["revision"]:
                pending["timeline"][-1].update(state="conflict",end=time.time())
                s["status"]="conflict"
            if s.get("annotation") and state.get("revision")!=s["state"].get("revision"):
                s["annotation"]=None
            s.update(state=state,seen=now)
            result=dict(pending=s["pending"] if s["status"]=="pending" else None,status=s["status"])
            receipt=req.get("verification")
            if (action=="sync" and s["status"]=="saved" and pending and pending.get("verification")=={"state":"running"}
                    and isinstance(receipt,dict) and receipt.get("id")==pending["id"]
                    and receipt.get("state") in ("pass","attention","stale","unavailable")):
                # A receipt is local to this proposal. Never echo labels, sample values or page content.
                safe={"state":receipt["state"]}
                for k in ("pages","passed","failed","skipped"):
                    if type(receipt.get(k)) is int:
                        safe[k]=max(0,min(10000,receipt[k]))
                pending["verification"]=safe
            check=s["check"]
            if check and (check["revision"]!=state["revision"] or now>check["until"]):
                s["check"]=None
            elif check and not check.get("report"):
                if req.get("checkId")==check["id"] and "report" in req:
                    check["report"]=public_check(req["report"],state,check["changes"])
                    check["timeline"][-1].update(end=time.time(),state="failed" if check["report"]["issues"] else "done")
                    check["until"]=now+300
                else:
                    if check["timeline"][-1]["phase"]=="queue":
                        at=time.time()
                        check["timeline"][-1].update(end=at,state="done")
                        check["timeline"].append(dict(phase="check",begin=at,state="running"))
                    result["check"]={k:check[k] for k in ("id","revision","changes")}
            return result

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

    def call(self, req, stores=None, directory=None):
        pid = req.get("pid")
        with self.lock:
            s = self.sessions.get(pid)
            now = time.monotonic()
            if (not s or not secrets.compare_digest(s["key"],str(req.get("key","")))
                    or now >= s["until"] or now-s["seen"] > 30):
                raise ValueError("尚未授权或画布已离线，请在搭建页打开 Agent 接入。")
            name, args = req["name"], req["arguments"]
            if not isinstance(args,dict) or (name not in ("canvas_propose","canvas_check","canvas_check_status","preset_search","component_reference","material_inspect") and args):
                raise ValueError("工具参数无效。")
            if name == "canvas_measure":
                return dict(revision=s["state"]["revision"],page=s["state"]["page"],**s["state"].get("measurement",{}))
            if name == "canvas_inspect":
                result=dict(mode=s["mode"],checkEnabled=s["checkEnabled"],**s["state"])
                if s.get("annotation"):
                    result["annotation"]=s["annotation"]
                return result
            if name == "project_pages":
                if not s["sharePages"] or not directory:
                    raise ValueError("请先在 Agent 接入中勾选共享本项目页面目录并重新授权。")
                return dict(pages=directory(pid)["pages"])
            if name == "block_catalog":
                return block_catalog(stores.get(pid) if stores else None,s["state"]["designGuide"],s["state"])
            if name == "material_inspect":
                from .materials import inspect
                return dict(template=inspect(args))
            if name in ("preset_search","component_reference"):
                if set(args)!={"query"} or not isinstance(args["query"],str) or len(args["query"])>160:
                    raise ValueError("请提供 160 字以内的预设检索词。")
                search=component_reference if name=="component_reference" else preset_search
                result=dict(presets=search(args["query"],s["state"]),usage=PRESET_USAGE)
                if name=="preset_search" and stores and stores.get(pid):
                    from .action_contracts import library_asset
                    data=library_asset(stores[pid],"registry.json")
                    manifest=json.loads(data) if data else {}
                    patterns=studio_presets(manifest,s["state"],args["query"])
                    if patterns:
                        result.update(studioPresets=patterns,studioUsage=STUDIO_USAGE)
                    matches=design_presets(manifest,s["state"],args["query"])
                    if matches:
                        result.update(designPresets=matches,designPresetUsage=DESIGN_PRESET_USAGE)
                return result
            if name=="canvas_check_status":
                check=s["check"]
                if set(args)!={"id"} or not check or check["id"]!=args["id"] or now>check["until"]:
                    raise ValueError("预演已失效，请重新读取画布。")
                return dict(id=check["id"],revision=check["revision"],status="ready" if check.get("report") else "checking",
                            report=check.get("report"),timeline=check["timeline"])
            if name in ("canvas_propose","canvas_check"):
                if s["mode"] != "propose":
                    raise ValueError("当前授权为只读。")
                if s["status"] in ("pending","applied"):
                    raise ValueError("请先在画布处理上一份提案。")
                if set(args)!={"revision","changes"} or args["revision"] != s["state"]["revision"]:
                    raise ValueError("画布已变化，请重新读取后提交。")
                if name!="canvas_check" or args["changes"]!=[]:
                    validate(args["changes"],s["state"])
                    check_palette_source(stores.get(pid) if stores else None,s["state"],args["changes"])
                check=s["check"]
                if check and not check.get("report") and now<check["until"]:
                    raise ValueError("请等待当前预演完成。")
                if name=="canvas_check":
                    if not s["checkEnabled"]:
                        raise ValueError("请在搭建页明确勾选允许预演后重新授权。")
                    s["check"]=dict(id=secrets.token_hex(8),until=now+100,
                                    timeline=[dict(phase="queue",begin=time.time(),state="waiting")],**args)
                    return dict(id=s["check"]["id"],status="checking",revision=args["revision"])
                pending=dict(id=secrets.token_hex(8),timeline=[dict(phase="review",begin=time.time(),state="waiting")],**args)
                if check and check.get("report") and now<check["until"] and check["changes"]==args["changes"]:
                    if any(r["code"] in ("invalid","unchanged") for r in check["report"]["issues"]):
                        raise ValueError("请先修正无法执行或没有变化的操作。")
                    pending["preflight"]=check["report"]
                    pending["timeline"][:0]=check["timeline"]
                s.update(status="pending",accepted=None,pending=pending,check=None)
            elif name != "proposal_status":
                raise ValueError("未知工具。")
            return dict(status=s["status"],id=(s["pending"] or {}).get("id"),accepted=s.get("accepted"),
                        timeline=(s["pending"] or {}).get("timeline",[]),
                        **({"verification":s["pending"]["verification"]} if s["status"]=="saved"
                           and s["pending"] and "verification" in s["pending"] else {}))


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
                    capabilities={"tools":{}},serverInfo={"name":"canvasdesk","version":"0.9.0"})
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
