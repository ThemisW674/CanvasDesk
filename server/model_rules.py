"""Local SQLite write guards. Only declarations travel between projects, never SQL."""
import json
import math
import re
import secrets

from server import ledger
from server.db import utc_now_iso

ASSET = "_model_checks_v1"


def compile_rule(db, models, rule):
    def require(ok):
        if not ok:
            raise ValueError("请检查校验类型、数据模型、字段映射和参数。")

    def literal(v):
        require((isinstance(v, str) and len(v) <= 160 and '\x00' not in v)
                or (type(v) in (int, float) and abs(v) <= 1e15 and math.isfinite(v)))
        return db.execute("SELECT quote(?)", (v,)).fetchone()[0]

    tables = {"c": rule["model"]}
    if rule.get("source"):
        tables["p"] = rule["source"]
    for mid in tables.values():
        require(mid in models and re.fullmatch(r"md_[a-f0-9]+", mid))

    def field(key, side="c", numeric=False):
        require(isinstance(key, str) and re.fullmatch("[a-z][a-z0-9_]{0,39}", key))
        kind = models[tables[side]].get(key)
        require(kind and (not numeric or kind == "number"))
        return f"json_extract({side}.data,'$.{key}')"

    def test(item, side="c"):
        key, op, value = item
        left = field(key, side)
        if value is None:
            require(op in ("=", "!="))
            return left + (" IS NULL" if op == "=" else " IS NOT NULL")
        require(op in ("=", "!=", ">", ">=", "<", "<="))
        right = field(value[1:], side) if isinstance(value, str) and value.startswith("@") else literal(value)
        return f"{left} {op} {right}"

    kind = rule["kind"]
    base = "SELECT 1 FROM cd_model_rows c WHERE c.model=" + literal(tables["c"])
    if kind == "unique":
        key = field(rule["key"])
        query = base + f" AND {key} IS NOT NULL GROUP BY upper({key}) HAVING count(*)>1"
    elif kind == "check":
        # A row is rejected if all comparisons match. @name denotes another field.
        require(1 <= len(rule["when"]) <= 8)
        query = base + " AND " + " AND ".join(test(item) for item in rule["when"])
    elif kind == "percent":
        value, total, rate = (field(rule[k], numeric=True) for k in ("value", "total", "rate"))
        query = base + f" AND ({value} IS NULL OR {total} IS NULL OR {rate} IS NULL OR abs({value}-round({total}*{rate}/100,6))>0.00000001)"
    elif kind in ("related", "quota"):
        parent = "cd_model_rows p WHERE p.model=" + literal(tables["p"])
        link = field(rule["key"]) + "=" + field(rule["parentKey"], "p")
        if rule.get("ignoreCase"):
            link += " COLLATE NOCASE"
        if kind == "related":
            match = [link]
            for child, other in rule.get("pairs", {}).items():
                match.append(field(child) + "=" + field(other, "p"))
            match.extend(test(item, "p") for item in rule.get("where", []))
            optional = f" AND EXISTS(SELECT 1 FROM {parent} AND {link})" if rule.get("ifPresent") else ""
            query = base + optional + " AND NOT EXISTS(SELECT 1 FROM " + parent + " AND " + " AND ".join(match) + ")"
        else:
            scale = rule.get("scale", 1)
            require(type(scale) in (int, float) and scale > 0)
            total, limit = field(rule["value"], numeric=True), field(rule["limit"], "p", True)
            query = base + f" AND NOT EXISTS(SELECT 1 FROM {parent} AND {link} AND {limit} IS NOT NULL)"
            query += f" UNION ALL SELECT 1 FROM {parent} AND round((SELECT sum({total}) FROM cd_model_rows c WHERE c.model={literal(tables['c'])} AND {link}),4)>round({limit}*{literal(scale)},4)"
    else:
        raise ValueError("未知写入校验类型。")
    message = rule["message"]
    require(isinstance(message, str) and message.strip() and len(message) <= 100)
    return query, literal("写入校验 · " + message), set(tables.values())


def install(db, rules):
    """Validate existing rows before replacing only our own triggers, in the caller's transaction."""
    models = {mid: {f["key"]: f["type"] for f in json.loads(raw)}
              for mid, raw in db.execute("SELECT id,fields FROM cd_models")}
    if not isinstance(rules, list) or len(rules) > 128:
        raise ValueError("每个项目至多启用 128 条校验。")
    checks = []
    for rule in rules:
        try:
            query, warning, ids = compile_rule(db, models, rule)
        except (KeyError, AttributeError, TypeError, IndexError, OverflowError) as exc:
            raise ValueError("请重新选择校验字段和关联模型。") from exc
        if db.execute(query).fetchone():
            raise ValueError("现有记录未通过校验 · " + rule["message"])
        scope = ",".join("'" + k + "'" for k in sorted(ids))
        checks.append((warning, scope, query))
    for op in ("INSERT", "UPDATE", "DELETE"):
        db.execute("DROP TRIGGER IF EXISTS cd_checks_" + op)
        if checks:
            row = "OLD" if op == "DELETE" else "NEW"
            actions = "\n".join(f"SELECT RAISE(ABORT,{msg}) WHERE {row}.model IN ({ids}) AND EXISTS ({query});"
                                for msg, ids, query in checks)
            db.execute(f"CREATE TRIGGER cd_checks_{op} AFTER {op} ON cd_model_rows BEGIN\n{actions}\nEND")


def configure(store, actor, change=None):
    if store.engine != "sqlite":
        raise ValueError("此版本的写入校验仅支持 SQLite。")
    with ledger.transaction(store, change is not None) as db:
        row = db.execute("SELECT payload_json FROM cd_assets WHERE id=?", (ASSET,)).fetchone()
        state = json.loads(row[0]) if row else dict(revision="", rules=[])
        if change is None:
            return state
        if (not isinstance(change, dict) or change.get("confirmed") is not True
                or change.get("revision") != state["revision"]):
            raise ValueError("请刷新规则并确认本次修改。")
        rules = state["rules"]
        if "add" in change:
            new = change["add"]
            if not isinstance(new, list) or not new or len(json.dumps(new)) > 100000:
                raise ValueError("请检查规则清单。")
            for rule in new:
                if rule in rules:
                    raise ValueError("该校验已启用。")
                rules.append(rule)
        elif type(change.get("remove")) is int and 0 <= change["remove"] < len(rules):
            rules.pop(change["remove"])
        else:
            raise ValueError("请选择要启用或停用的校验。")
        install(db, rules)
        state["revision"] = secrets.token_hex(12)
        db.execute("INSERT OR REPLACE INTO cd_assets(id,category,name,payload_json,updated_at) VALUES(?,?,?,?,?)",
                   (ASSET, "model_checks", "写入校验", json.dumps(state, ensure_ascii=False), utc_now_iso()))
        store._insert_audit(db, utc_now_iso(), actor, "model.checks", ASSET, [state["revision"]],
                            "启用 "+str(len(new))+" 条" if "add" in change else "停用第 "+str(change["remove"]+1)+" 条")
        return state
