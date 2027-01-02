"""Non-executable workbench blueprints. Community pages carry no free text or source identifiers."""
import json
import re
from functools import lru_cache
from pathlib import Path

from . import ledger

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("name", "team", "status", "budget", "actual", "date")
NAMES = ("示例清单", "条目", "小组", "进度", "计划量", "实际量", "日期")
THEMES = ("classic_blue", "ios_liquid", "minimal", "pine", "navy_workbench", "midnight_liquid",
          "paper", "graphite", "issuance_glass")
KINDS = ("table", "cards", "filters", "counts", "status", "team", "note", "placeholder")
COLORS = ("whole", "title", "head", "rows", "base", "sum", "actions", "tools", "foot",
          "plot", "bars", "negative", *(f"slice{i}" for i in range(1,7)))
SAMPLE_PRESETS = {"search", "segments", "linked-form", "conditional-form", "tree-select", "cascade-select",
                  "date-range", "date-single", "custom-board", "task-board", "flow-board", "pivot-values",
                  "value-review", "roll-total", "trend", "roll-mean", "record-drawer", "record-body",
                  "nav", "carousel", "gallery", "priority", "count", "batch", "select"}


def require(ok, message="样板格式无效。请检查版本、字段和数量。"):
    if not ok:
        raise ValueError(message)


def fields(obj, required, optional=()):
    require(isinstance(obj, dict) and set(required) <= obj.keys() <= set(required) | set(optional),
            "只接受约定的字段，不能携带额外数据或代码。")


def number(n, low, high):
    require(type(n) is int and low <= n <= high)


def label(text, size=36):
    require(isinstance(text, str) and 1 <= len(text.strip()) <= size and
            not re.search(r"[<>{}\x00-\x1f]|://", text))


def paint(colors, allowed=COLORS):
    fields(colors, (), allowed)
    for row in colors.values():
        fields(row, (), ("bg", "edge", "text"))
        for value in row.values():
            require(isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", value))


@lru_cache(maxsize=1)
def catalog():
    return json.loads((ROOT / "docs/block-capabilities.json").read_text("utf-8"))


def style(values):
    # Only scalar visual properties. Never transfer labels, item identifiers or arbitrary CSS.
    require(isinstance(values, dict))
    for key, value in values.items():
        spec = catalog()["properties"].get(key, {})
        require(spec.get("appearance") and spec.get("part") == "self" and key != "density")
        if "integer" in spec:
            number(value, *spec["integer"])
        else:
            require(isinstance(value, str) and value in spec.get("choices", ()))


def position(at):
    fields(at, ("x", "width", "y"), ("minHeight",))
    for v in at.values():
        require(type(v) in (int, float) and 0 <= v <= 1000000 and round(v, 3) == v)
    require(at["width"] >= 1 and at["x"]+at["width"] <= 12.00001 and at.get("minHeight", 1) > 0)


def frame(options, size):
    fields(options, (), ("insets", "paint", "groups"))
    if "insets" in options:
        fields(options["insets"], ("top", "right", "bottom", "left"))
        for n in options["insets"].values():
            number(n, 0, 4096)
    if "paint" in options:
        paint(options["paint"], ("canvas", "nav", "heading", "header", "footer"))
    groups = options.get("groups", [])
    require(isinstance(groups, list))
    used = set()
    for g in groups:
        fields(g, ("members", "span", "axis", "view"), ("weights", "at", "strip"))
        require(isinstance(g["members"], list) and 2 <= len(g["members"]) <= size)
        for i in g["members"]:
            number(i, 0, size-1)
            require(i not in used, "同一积木不能重复组合。")
            used.add(i)
        number(g["span"], 1, 12)
        require(g["axis"] in ("row", "stack") and type(g.get("strip", False)) is bool)
        require(g["view"] in ("inline", "tabs", "fold", "dialog", "drawer", "sheet", "bubble", "adaptive"))
        if "weights" in g:
            require(isinstance(g["weights"], list) and len(g["weights"]) == len(g["members"]) and
                    all(type(n) in (int, float) and .01 <= n <= 12 and round(n, 3) == n for n in g["weights"]))
        if "at" in g:
            position(g["at"])


CONTROL_MODES = ("search", "text", "multiline", "select", "radio", "multi", "switch", "range",
                 "segments", "tags", "field", "button", "reset")
ZONES = ("row1-left", "row1-right", "row2-left", "row2-right", "more")


def controls(items, page):
    require(isinstance(items, list) and len(items) <= 32)
    for c in items:
        fields(c, ("mode", "zone"), ("width", "from"))
        require(c["mode"] in CONTROL_MODES and c["zone"] in ZONES)
        if "width" in c:
            number(c["width"], 24, 960)
        if "from" in c:
            pos = c["from"]
            require(isinstance(pos, list) and len(pos) == 2 and c["mode"] in ("search", "text", "multiline"))
            number(pos[0], 0, len(page)-1)
            other = page[pos[0]]
            require(isinstance(other, dict) and isinstance(other.get("controls"), list))
            number(pos[1], 0, len(other["controls"])-1)
            peer = other["controls"][pos[1]]
            require(isinstance(peer, dict) and peer.get("mode") == "field")


def form(items, keys, key, target):
    """Restore only control shapes and safe local search. No original actions or preset values."""
    result = []
    for i, item in enumerate(items):
        mode = item["mode"]
        c = dict(id=key+"_c"+str(i), targetTableId=target or "", unbound=not target, zone=item["zone"])
        if "width" in item:
            c["width"] = item["width"]
        if mode in ("reset", "button"):
            reset = mode == "reset" and target
            c.update(kind="button", label="清空筛选" if reset else "待配置", action="clearFilter" if reset else "none")
        elif mode in ("search", "text", "multiline"):
            c.update(kind="search", label="搜索", placeholder="输入关键词")
            if mode != "search":
                c["inputView"] = mode
            if "from" in item:
                b, n = item["from"]
                c["fieldFrom"] = keys[b]+"_c"+str(n)
        elif mode == "field":
            c.update(kind="select", label="搜索字段", fieldPicker=True, fieldKey="name")
        else:
            c.update(kind="select", label="筛选", fieldKey="actual" if mode == "range" else ("team" if i%2 else "status"))
            if mode != "select":
                c["switchMode"] = mode
        result.append(c)
    return dict(controls=result)


def check_design(doc, *, studio=False):
    """This is also run by the independent inbox and on re-import, not just in the UI."""
    fields(doc, ("v", "theme", "layout", "gap", "home", "pages"), ("frames",))
    number(doc["v"], 1, 1)
    require(doc["theme"] in THEMES and doc["layout"] in ("side", "split", "board", "float", "top", "article"))
    require(isinstance(doc["gap"], list) and len(doc["gap"]) == 2)
    for n in doc["gap"]:
        number(n, 0, 32)
    pages = doc["pages"]
    require(isinstance(pages, list) and 1 <= len(pages) <= 32)
    number(doc["home"], 0, len(pages)-1)
    options = doc.get("frames", [{} for _ in pages])
    require(isinstance(options, list) and len(options) == len(pages))
    for page, settings in zip(pages, options):
        require(isinstance(page, list) and 1 <= len(page) <= 80, "每页选取 1 至 80 个可见积木。")
        frame(settings, len(page))
        for block in page:
            fields(block, ("kind", "span"), ("at", "skin", "height", "density", "paint", "target", "style", "controls", "slots", "agg"))
            kind = block["kind"]
            require(kind in KINDS)
            number(block["span"], 1, 12)
            if "agg" in block:
                require(kind in ("team", "status") and block["agg"] in ("count", "sum", "avg"))
            if "controls" in block:
                require(kind == "filters")
                controls(block["controls"], page)
            if "slots" in block:
                require(kind == "counts")
                number(block["slots"], 1, 24)
            if "target" in block:
                number(block["target"], 0, len(page)-1)
                dest = page[block["target"]]
                require(isinstance(dest, dict) and dest.get("kind") in ("table", "cards"))
            if "at" in block:
                position(block["at"])
            if "style" in block:
                style(block["style"])
            if "paint" in block:
                paint(block["paint"])
            if "height" in block:
                number(block["height"], 100, 2400)
            require(block.get("density", "standard") in ("compact", "standard", "comfortable"))
            require(isinstance(block.get("skin", ""), str) and
                    re.fullmatch(r"T(?:0[1-9]|1[0-4])" if studio else r"T(?:0[1-9]|10)", block.get("skin", "T02")))
    require(sum(map(len, pages)) <= 320, "请选择不超过 320 个积木。")
    return doc


def check_kit(kit, *, studio=False):
    fields(kit, ("format", "name", "samples", "templates"))
    require(kit["format"] == "canvasdesk.studio-1")
    label(kit["name"])
    presets = catalog()["presets"]
    for entries in (kit["templates"], kit["samples"]):
        require(isinstance(entries, list) and len(entries) <= 48)
        seen = set()
        for item in entries:
            require(isinstance(item, dict) and isinstance(item.get("id"), str)
                    and re.fullmatch("[a-z][a-z0-9-]{1,39}", item["id"]) and item["id"] not in seen)
            seen.add(item["id"])
            label(item.get("name"))
            label(item.get("desc"), 100)
    for unit in kit["samples"]:
        fields(unit, ("id", "name", "desc", "preset", "version", "params", "span"))
        key = unit["preset"]
        require(isinstance(key, str) and key in SAMPLE_PRESETS and key in presets)
        spec = presets[key]
        number(unit["version"], spec["version"], spec["version"])
        number(unit["span"], 1, 12)
        fields(unit["params"], spec["params"])
        for name, value in unit["params"].items():
            param = spec["params"][name]
            require(value in (param if isinstance(param, list) else (*FIELDS, "image")))
    for item in kit["templates"]:
        optional = ("stateColors", "examples", "symbols") if studio else ("stateColors",)
        fields(item, ("id", "name", "desc", "labels", "titles", "states", "design"), optional)
        if "stateColors" in item:
            colors = item["stateColors"]
            require(isinstance(colors, list) and len(colors) == 4 and
                    all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colors))
        doc = check_design(item["design"],studio=studio)
        if "symbols" in item:
            from .icons import valid_symbol
            require(isinstance(item["symbols"], list) and len(item["symbols"]) == 1+len(doc["pages"])
                    and all(valid_symbol(symbol) for symbol in item["symbols"]))
        if "examples" in item:
            sample = item["examples"]
            fields(sample, ("topics", "estimates"))
            for key in ("topics", "estimates"):
                require(isinstance(sample[key], list) and len(sample[key]) == 6)
            for value in sample["estimates"]:
                number(value, 1, 10000)
            for group in sample["topics"]:
                require(isinstance(group, list) and len(group) == 4)
                for title in group:
                    label(title, 18)
        for names, size in [(item["labels"], 7), (item["titles"], len(doc["pages"])), (item["states"], 4)]:
            require(isinstance(names, list) and len(names) == size)
            for name in names:
                label(name, 24)
            require(len(set(names)) == size)
    require(kit["templates"] or kit["samples"])
    return kit


def bundled():
    return check_kit(json.loads((ROOT / "templates/workbenches.cdkit.json").read_text("utf-8")))


def build(item, model):
    """Compile layouts to ordinary editable blocks. All identifiers and relationships are rebuilt."""
    design = check_design(item["design"],studio=True)
    titles = item.get("titles") or ["页面 %d" % (i+1) for i in range(len(design["pages"]))]
    labels = item.get("labels", NAMES)
    pages, menu = {}, []
    for i, units in enumerate(design["pages"]):
        pid = "workspace_home" if i == design["home"] else "studio_%02d" % (i+1)
        title = titles[i]
        menu.append(dict(id=pid, label=title, icon="home" if i == design["home"] else "page", group="", hidden=False))
        keys = [pid+"_item_%02d" % (j+1) for j in range(len(units))]
        default = next((n for n, u in enumerate(units) if u["kind"] in ("table", "cards")), None)
        blocks, free = [], []
        for unit, key in zip(units, keys):
            dest = unit.get("target", default)
            target = keys[dest] if dest is not None else None
            kind = unit["kind"]
            if kind in ("table", "cards"):
                typ, name = "fin-grid", labels[0]
                cfg = dict(dataSourceId=model, height=unit.get("height", 350), tablePreset=unit.get("skin", "T02"),
                           localDensity=True, density=unit.get("density", "standard"), rangeSelection=True,
                           summaryRow=True, stickyRef=False, allowInlineEdit=False, order=list(FIELDS), hidden=[],
                           pinned={}, widths={"name": 194}, tableWidth="fill",
                           aggs={f: "sum" if f in ("budget", "actual") else "none" for f in FIELDS},
                           formulaCols=[], recordView="cards" if kind == "cards" else "table")
                if cfg["tablePreset"] in ("T11","T12","T13","T14"):
                    cfg.update(fieldViews={"name":"inspect","status":"tag","budget":"microbar","actual":"change"},
                               fieldDetails={"actual":"budget"},stateArt="auto",filterTags="show")
                if "stateColors" in item:
                    cfg["formatRules"] = [
                        dict(label=v, field="status", op="eq", target="status", value=v, color=c, enabled=True)
                        for v, c in zip(item["states"], item["stateColors"])]
            elif kind == "filters" and "controls" in unit:
                typ, name = "toolbar", "查询与筛选"
                cfg = form(unit["controls"], keys, key, target)
            elif kind == "filters" and target:
                typ, name = "toolbar", "查询与筛选"
                cfg = dict(controls=[
                    dict(id=key+"_find", kind="search", label="搜索", targetTableId=target,
                         zone="row1-left", placeholder="搜索"+labels[1], width=220),
                    *[dict(id=key+"_"+f, kind="select", label=labels[n], fieldKey=f, targetTableId=target,
                           zone="row1-left", width=148) for n, f in [(2, "team"), (3, "status")]],
                    dict(id=key+"_clear", kind="button", label="清空筛选", action="clearFilter",
                         targetTableId=target, zone="row1-right")])
            elif kind == "counts" and target:
                typ, name = "kpi-group", "指标概览"
                cfg = dict(targetTableId=target, cards=[
                    dict(id=key+metric, label=title, unit=unit_name, metric=metric, tone=tone)
                    for title, metric, tone, unit_name in [("记录数", "count", "accent", "条"),
                        (labels[4], "sum_budget", "muted", ""), (labels[5], "sum_actual", "good", ""),
                        (labels[5]+" / "+labels[4], "ratio", "accent", "%")]])
                if "slots" in unit:
                    cfg["cards"] = [dict(cfg["cards"][n % 4], id=key+"_metric_"+str(n)) for n in range(unit["slots"])]
            elif kind in ("status", "team") and target:
                agg = unit.get("agg", "sum")
                metric = {"sum": labels[5]+"合计", "avg": "平均"+labels[5], "count": "记录数"}[agg]
                typ, name = "chart-deck", labels[2 if kind == "team" else 3]+" · "+metric
                cfg = dict(targetTableId=target, chartType="ranked-bar", groupBy=kind,
                           metricField="actual", agg=agg, summaryScope="filtered")
            else:
                # Unrecognized/custom parts have no renderer, URL, script or latent write binding.
                typ, name = "text-block", "内容位置"
                cfg = dict(displayMode="rich", text="双击编辑说明" if kind == "note" else "请在本项目重新选择积木和连接")
            if target and dest is not None and units[dest].get("skin") in ("T11","T12","T13","T14"):
                if kind in ("status","team") and cfg.get("agg")=="count":
                    cfg["rankStyle"]="ring"
                if kind=="counts" and "slots" not in unit:
                    cfg["cards"]=[
                        dict(id=key+"_metric_"+str(n),label=label,metric=metric,unit="",tone=tone,
                             decoration=decoration,peerField=peer)
                        for n,(label,metric,tone,decoration,peer) in enumerate([
                            ("记录数","count","muted","plain",""),
                            (labels[4],"total_budget","accent","trend",""),
                            (labels[5],"total_actual","good","progress","budget"),
                            ("按"+labels[2]+"分布","total_actual","accent","structure","team")])]
                if kind=="filters":
                    cfg["filterSet"]={"date":"date"}
                    for ctrl in cfg["controls"]:
                        if ctrl.get("action")=="clearFilter":
                            ctrl["buttonFeedback"]="quiet"
            cfg.update(unit.get("style", {}))
            block = dict(id=key, title=name, visible=True, type=typ, span=unit["span"], config=cfg)
            if unit.get("paint"):
                block["paint"] = unit["paint"]
            if "at" in unit:
                free.append(dict(key="b:"+key, **unit["at"]))
            blocks.append(block)
        page = dict(id=pid, schemaVersion="1.0.0", name=title, blocks=blocks, blockGroups=[],
                    links=[], plugins={}, pageState={}, pageMode="workspace", allowUserResize=True)
        if "frames" in design:
            options = design["frames"][i]
            if "insets" in options:
                page["canvasInsets"] = options["insets"]
            if options.get("paint"):
                page["paint"] = options["paint"]
            for n, g in enumerate(options.get("groups", [])):
                gid = pid+"_group_%02d" % (n+1)
                page["blockGroups"].append(dict(id=gid, members=[keys[j] for j in g["members"]],
                    axis=g["axis"], span=g["span"], groupView=g["view"], strip=g.get("strip", False),
                    weights=g.get("weights", [1]*len(g["members"]))))
                if "at" in g:
                    free.append(dict(key="g:"+gid, **g["at"]))
        if free:
            page["freeLayout"] = free
        pages[pid] = page
    x, y = design["gap"]
    app = dict(home=menu[design["home"]]["id"], menu=menu, omitExamples=True, layout=design["layout"],
               purpose="work", theme=design["theme"], spacing=dict(x=x, y=y))
    if "symbols" in item:
        brand, *symbols = item["symbols"]
        app["navigationIcons"] = {"brand":brand, **{"menu-"+m["id"]:s for m,s in zip(menu,symbols)}}
    return pages, app


def seed_model(store, item, examples):
    labels = item.get("labels", NAMES)
    columns = [dict(key=key, label=label, type=kind) for key, label, kind in
               zip(FIELDS, labels[1:], ["text", "text", "text", "number", "number", "date"])]
    model = ledger.define(store, dict(name=labels[0], fields=columns), "studio")["id"]
    if examples:
        statuses = item.get("states", ["待安排", "进行中", "待确认", "完成"])
        rows = [dict(name=labels[1]+" · 示例 %02d" % (i+1), team="小组 "+"ABCDE"[i % 5],
                     status=statuses[i % 4], budget=60+13*(i % 7), actual=17+(i*47 % 110),
                     date="2026-06-%02d" % (i+1)) for i in range(18)]
        if "examples" in item:
            for i, row in enumerate(rows):
                group = item["examples"]["topics"][i % 6]
                budget = item["examples"]["estimates"][(i+i//6) % 6]
                ratio = (0, .55, .85, 1)[i%4] + (i//6-1)*.15
                row.update(team=group[0], name=group[1+i//6], budget=budget,
                           actual=max(0, round(budget*ratio)), date="2027-01-%02d" % (i+1))
        ledger.write_rows(store, model, dict(op="insert", revision=1, rows=rows), "studio")
    return model
