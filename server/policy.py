"""Per-installation team settings. Only structural restrictions travel with a release."""
import json
import math
import re

KINDS = ("groups", "portfolios", "grants", "scopes", "params")
TARGET = re.compile(r"(?:page:[\w-]+|button:[\w-]+:[\w-]+:[\w-]+|flow:[\w-]+|action:write:[\w.-]+|(?:read|write|export):md_[a-f0-9]+|(?:field|editField|exportField):md_[a-f0-9]+:[a-z][a-z0-9_]{0,39}|api:[a-z][a-z0-9_]{0,39})")


def load(db, pid):
    row = db.execute("SELECT revision,config FROM system_settings WHERE project=?", (pid,)).fetchone()
    result = {k: {} for k in KINDS}
    if row:
        result.update(json.loads(row["config"]))
    return dict(result, revision=row["revision"] if row else 0)


def save(db, pid, config):
    revision = config["revision"] + 1
    body = json.dumps({k: config[k] for k in KINDS}, ensure_ascii=False)
    if len(body.encode()) > 1024 * 1024:
        raise ValueError("项目管理配置过大。")
    db.execute("INSERT OR REPLACE INTO system_settings VALUES(?,?,?)", (pid, revision, body))


def definitions(config):
    return dict(scopes=config["scopes"], grants={
        k: dict(name=v["name"], targets=v["targets"], groups=[], jobs=[])
        for k, v in config["grants"].items()
    })


def install(db, pid, version, defaults):
    """Keep local membership and grants, add new restrictions without importing identities."""
    db.execute("BEGIN IMMEDIATE")
    previous = db.execute("SELECT version FROM system_install WHERE project=?", (pid,)).fetchone()
    if previous and previous["version"] >= version:
        return
    config = load(db, pid)
    before = definitions(config)
    for key, item in defaults.get("scopes", {}).items():
        if key in config["scopes"] and config["scopes"][key] != item:
            raise ValueError("投组字段与运行库冲突，请先核对模型 " + key)
        config["scopes"][key] = item
    for key, item in defaults.get("grants", {}).items():
        rule = config["grants"].setdefault(key, dict(name=item["name"], jobs=[], groups=[], targets=[]))
        rule["targets"] = sorted(set(rule["targets"]) | set(item["targets"]))
    db.execute("INSERT OR REPLACE INTO system_install VALUES(?,?)", (pid,version))
    if before != definitions(config):
        save(db, pid, config)


def update(db, pid, data):
    db.execute("BEGIN IMMEDIATE")
    config = load(db, pid)
    if config["revision"] != data.get("revision"):
        raise ValueError("管理设置已变化，请刷新后再试。")
    kind, key = data.get("kind"), data.get("key")
    if kind not in KINDS or not isinstance(key, str) or not re.fullmatch(r"[\w][\w.-]{0,63}", key) or key in (
        "__proto__", "constructor", "prototype"
    ):
        raise ValueError("请检查分类和标识。")
    if kind != "params" and not db.execute("SELECT 1 FROM members WHERE project=?", (pid,)).fetchone():
        raise ValueError("请先开启团队模式。")
    if kind == "grants" and not key.startswith("biz."):
        raise ValueError("业务权限标识须以 biz. 开头。")
    if data.get("remove") is True:
        if key not in config[kind]:
            raise ValueError("记录不存在。")
        if kind == "groups" and any(key in r["groups"] for k in ("portfolios","grants") for r in config[k].values()):
            raise ValueError("请先解除此用户组的授权。")
        del config[kind][key]
    else:
        item = data.get("item")
        if not isinstance(item, dict):
            raise ValueError("缺少设置内容。")
        name = item.get("name", "")
        if not isinstance(name, str) or not name.strip() or len(name)>64 or re.search(r"[<>\x00-\x1f]", name):
            raise ValueError("请填写有效名称。")
        record = {"name": name.strip()}

        def selection(field, choices):
            values = item.get(field, [])
            if not isinstance(values, list) or not all(isinstance(v, str) and v in choices for v in values):
                raise ValueError("成员、岗位或组已变化，请重新选择。")
            record[field] = sorted(set(values))

        if kind in ("groups", "portfolios"):
            selection("members", {r[0] for r in db.execute("SELECT login FROM members WHERE project=?", (pid,))})
        if kind in ("portfolios", "grants"):
            selection("groups", config["groups"])
        if kind == "grants":
            selection("jobs", {r[0] for r in db.execute("SELECT name FROM jobs WHERE project=?", (pid,))})
            targets = item.get("targets", [])
            if not isinstance(targets,list) or not all(isinstance(t,str) and len(t)<=256 and TARGET.fullmatch(t) for t in targets):
                raise ValueError("权限目标无效。")
            record["targets"] = sorted(set(targets))
        elif kind == "scopes":
            field = item.get("field")
            if not re.fullmatch(r"md_[a-f0-9]+",key) or not isinstance(field,str) or not re.fullmatch("[a-z][a-z0-9_]{0,39}",field):
                raise ValueError("请选择自建模型和投组字段。")
            record["field"] = field
            if item.get("match","portfolio") not in ("portfolio","login","dept","job"):
                raise ValueError("请核对范围匹配方式。")
            if item.get("match","portfolio")!="portfolio":
                record["match"]=item["match"]
        elif kind == "params":
            value = item.get("value")
            if not (isinstance(value,str) and len(value)<=2048 or isinstance(value,int) and abs(value)<=2**53-1 or isinstance(value,float) and math.isfinite(value)):
                raise ValueError("参数仅支持文本、数字和开关。")
            record["value"] = value
        config[kind][key] = record
    save(db, pid, config)


def resolve(config, who):
    admin = "admin" in who["permissions"]
    groups = {k for k,g in config["groups"].items() if who["login"] in g["members"]}
    portfolios = {k:v["name"] for k,v in config["portfolios"].items()
                  if admin or who["login"] in v["members"] or groups.intersection(v["groups"])}
    rights = list(who["permissions"])
    blocked = set()
    for key, grant in config["grants"].items():
        if admin or who["job"] in grant["jobs"] or groups.intersection(grant["groups"]):
            rights.append(key)
        else:
            blocked.update(grant["targets"])
    return dict(who, permissions=rights, groups=sorted(groups), portfolios=portfolios, blocked=blocked,
                scopeValues={} if admin else {mid:([who[s["match"]]] if who.get(s["match"]) else [])
                    for mid,s in config["scopes"].items() if s.get("match","portfolio")!="portfolio"},
                scopes={} if admin else {mid:item["field"] for mid,item in config["scopes"].items()},
                params={k:v["value"] for k,v in config["params"].items()})


def filter_pages(pages, who):
    if "admin" in who["permissions"]:
        return pages
    blocked = who["blocked"]
    result = {}
    for pid, page in pages.items():
        if "page:"+pid in blocked or page.get("systemPage") and page["systemPage"] != "audit":
            continue
        if page.get("systemPage") == "audit" and "audit" not in who["permissions"]:
            continue
        hidden = set()
        for block in page["blocks"]:
            if block.get("type") == "toolbar":
                controls = block["config"]["controls"]
                for c in controls:
                    if "button:"+pid+":"+block["id"]+":"+c["id"] in blocked or "action:"+str(c.get("action")) in blocked:
                        hidden.add((block["id"],c["id"]))
                block["config"]["controls"] = [c for c in controls if (block["id"],c["id"]) not in hidden]
        if hidden:
            page["links"] = [l for l in page.get("links", []) if (l.get("fromBlockId"),l.get("controlId")) not in hidden]
        result[pid] = page
    return result
