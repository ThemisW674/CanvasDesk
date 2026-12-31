"""One reviewed navigation plan with native text or data blocks."""
from html import escape
import re

if __package__:
    from . import workbench_plan
else:
    import workbench_plan

PURPOSES = ("blog", "business", "portal", "work")

LAYOUTS = ("top", "side", "article", "board", "float", "split")
KINDS = ("cover", "feature", "text", "faq", "contact")
ART = ("tide", "orbit", "bars", "none")
PAGE_SCHEMA = {
    "type":"array","minItems":1,"maxItems":20,
    "items":{"type":"object","required":["id","label"],"additionalProperties":False,"properties":{
        "id":{"type":"string"},"label":{"type":"string","maxLength":40},
        "ledger":workbench_plan.LEDGER,
        "sections":{"type":"array","minItems":1,"maxItems":12,"items":{
            "type":"object","required":["kind","title","body"],"additionalProperties":False,"properties":{
                "kind":{"type":"string","enum":list(KINDS)},"title":{"type":"string","maxLength":80},
                "body":{"type":"string","maxLength":800},"art":{"type":"string","enum":list(ART)},
                "to":{"type":"string"},"action":{"type":"string","maxLength":32},"email":{"type":"string"}
            }}}}}
}
USAGE = ("仅 canvas.structure 存在时允许。整站只提一个 plan_site，home 为可见首页编号，layout 可选 top、side、article、board、float、split，网站推荐 top。"
         "pages 按菜单顺序，列全原可见页和新增页，每页 {id,label}，保留隐藏页不列出。"
         "单页空白项目可选 purpose=blog/business/portal/work。新页必须有 sections 或已授权的 ledger，原有页禁止改正文，例外是当前空白页可填充。空白开站请直接填 workspace_home。"
         "每段 {kind,title,body} 生成一个可编辑图文积木。cover 封面、feature 作品、text 正文、faq 单条问答、contact 联系。"
         "cover 和 feature 可选 art=tide/orbit/bars/none。站内跳转同时给 action 和 to（其他可见页 id）。"
         "contact 仅可附 email 邮箱，未给地址用 example.com 示例并告知。只接受纯文字，不传脚本、链接、CSS 或模板。"+workbench_plan.USAGE)


def page_id(key):
    if (not isinstance(key,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,63}",key)
            or key in ("constructor","prototype","empty_access")):
        raise ValueError("页面编号应为小写字母开头的 2 至 64 位字母、数字、横线或下划线。")
    return key


def text(value, limit):
    from .source_docs import sensitive
    if (not isinstance(value,str) or not value.strip() or len(value)>limit or sensitive(value)
            or re.search(r"[<>\x00-\x08\x0b-\x1f]|\{\{|://",value)):
        raise ValueError(f"请提供不超过 {limit} 字的纯文字，不含 HTML、网址、变量或认证信息。")
    return value.strip()


def outline(raw):
    """Filter the menu shared with the model. Do not include application settings or page bodies."""
    if not isinstance(raw,dict) or type(raw.get("revision")) is not int or raw.get("layout") not in LAYOUTS:
        raise ValueError("请刷新项目设置后重新授权。")
    items=raw.get("menu")
    if not isinstance(items,list) or not 1<=len(items)<=1000:
        raise ValueError("请先保存项目页面。")
    menu=[]
    for item in items:
        if not isinstance(item,dict) or type(item.get("version")) is not int or item["version"]<1:
            raise ValueError("页面目录缺少已保存版本。")
        menu.append(dict(id=page_id(item.get("id")),label=text(item.get("label"),120),version=item["version"],
                         hidden=item.get("hidden") is True,group=text(item["group"],80) if item.get("group") else ""))
    result=dict(revision=raw["revision"],home=page_id(raw.get("home")),layout=raw["layout"],menu=menu)
    if "data" in raw:
        result["data"]=workbench_plan.outline(raw["data"])
    return result


def section(item, current, ids):
    if (not isinstance(item,dict) or item.get("kind") not in KINDS or
            set(item)-{"kind","title","body","art","to","action","email"}):
        raise ValueError("请按建站清单填写栏目。")
    kind=item["kind"]
    title,body=text(item.get("title"),80),text(item.get("body"),800)
    art=item.get("art","none")
    if art not in ART or (art!="none" and kind not in ("cover","feature")):
        raise ValueError("仅封面和作品栏目支持内置插图。")
    tag="h1" if kind=="cover" else "h2"
    content=f"<{tag}>{escape(title)}</{tag}><p>{escape(body)}</p>"
    if "email" in item:
        address=text(item["email"],160)
        if kind!="contact" or not re.fullmatch(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",address):
            raise ValueError("仅联系栏目可填写一个有效的联系邮箱。")
        content+=f'<a href="mailto:{address}">{address}</a>'
    if "to" in item or "action" in item:
        dest=page_id(item.get("to"))
        if dest==current or dest not in ids or kind in ("faq","contact"):
            raise ValueError("栏目链接只能指向其他可见页面，问答和联系栏目不支持跳转。")
        content+=f'<a href="#page={dest}">{escape(text(item.get("action"),32))}</a>'
    if kind=="faq":
        content=f"<details><summary>{escape(title)}</summary><p>{escape(body)}</p></details>"
    visual=f'<div class="cd-art cd-art-{art}" aria-hidden="true"></div>' if art!="none" else ""
    html=f'<div class="cd-paper cd-site cd-site-{kind}">{visual}<div class="cd-site-copy">{content}</div></div>'
    return dict(type="template-html",title=title,span=12,visible=True,config=dict(html=html))


def expand(plan, structure, current, empty):
    """Return only the new section blocks. A menu-only change never rewrites an existing page."""
    if not structure or not isinstance(plan,dict) or set(plan)-{"purpose","models"}!={"op","home","layout","pages"} or plan["op"]!="plan_site":
        raise ValueError("请单独授权规划页面、菜单和首页。")
    if "purpose" in plan and (plan["purpose"] not in PURPOSES or not empty or len(structure["menu"])!=1):
        raise ValueError("只有从单页空白项目起步时可指定用途。")
    pages=plan["pages"]
    if plan["layout"] not in LAYOUTS or not isinstance(pages,list) or not 1<=len(pages)<=20:
        raise ValueError("请选择应用布局，菜单一次支持 1 至 20 个可见页面。")
    old={m["id"]:m for m in structure["menu"]}
    ids=set()
    for page in pages:
        if not isinstance(page,dict) or set(page)-{"id","label","sections","ledger"}:
            raise ValueError("页面只能包含编号、菜单名、栏目或台账。")
        key=page_id(page.get("id"))
        text(page.get("label"),40)
        if key in ids or old.get(key,{}).get("hidden"):
            raise ValueError("菜单编号重复或与隐藏页冲突。")
        ids.add(key)
    if page_id(plan["home"]) not in ids or any(k not in ids and not m["hidden"] for k,m in old.items()):
        raise ValueError("请保留已有可见页面，首页必须在菜单中。")
    data="models" in plan or any("ledger" in p for p in pages)
    models=workbench_plan.sources(plan,structure) if data else {}
    created={}
    for page in pages:
        key=page["id"]
        if key in old and "sections" not in page and "ledger" not in page:
            continue
        if key in old and not (key==current and empty):
            raise ValueError("已有内容的页面不可覆盖。请新建页面或单独编辑积木。")
        if "ledger" in page:
            if "sections" in page:
                raise ValueError("同一页请选择图文或台账其中一种模板。")
            created[key]=workbench_plan.blocks(page,models)
            continue
        sections=page.get("sections")
        if not isinstance(sections,list) or not 1<=len(sections)<=12:
            raise ValueError("每个新页面须有 1 至 12 个栏目。")
        created[key]=[dict(section(item,key,ids),id=f"site_{i}") for i,item in enumerate(sections,1)]
    if data:
        workbench_plan.dependencies(plan,structure)
        workbench_plan.attach_jumps(pages,models,created)
    if "purpose" in plan and current not in created:
        raise ValueError("指定用途时请填充当前空白页。")
    if sum(map(len,created.values()))>60:
        raise ValueError("一次最多生成 60 个栏目。")
    return created
