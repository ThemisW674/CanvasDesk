"""Non-executable, self-contained icon snapshots. Personal collections stay on this device."""
import json
import re

KEY = re.compile(r"[a-zA-Z][\w-]{0,78}", re.ASCII)
PATH = re.compile(r"[Mm][\dMmZzLlHhVvCcSsQqTtAa., +\n\t\r-]{3,2047}", re.ASCII)


def _title(value):
    return (isinstance(value, str) and 0 < len(value) <= 40 and value == value.strip()
            and not re.search(r"[<>\x00-\x1f\ud800-\udfff]", value))


def valid_symbol(value):
    return (isinstance(value, dict) and set(value) == {"key", "d", "shape"}
            and isinstance(value["key"], str) and KEY.fullmatch(value["key"]) is not None
            and value["shape"] in ("round", "square", "solid")
            and isinstance(value["d"], str) and PATH.fullmatch(value["d"]) is not None
            and not re.search(r"\d{8}", value["d"]))


def _valid_set(items, key, limit):
    return (isinstance(items, dict) and len(items) <= limit
            and all(isinstance(k, str) and re.fullmatch(key, k) and valid_symbol(symbol)
                    for k, symbol in items.items()))


def valid_menu(items):
    return _valid_set(items, r"(?:brand|menu-[a-z][a-z0-9_-]{1,63})", 256)


def valid_collection(data):
    if (not isinstance(data, dict) or set(data) != {"personal", "packs"}
            or not _valid_set(data["personal"], r"[A-Za-z][A-Za-z0-9_-]{0,160}", 160)
            or not isinstance(data["packs"], list) or len(data["packs"]) > 16
            or len(json.dumps(data, ensure_ascii=True)) > 1_000_000):
        return False
    ids = set()
    for pack in data["packs"]:
        if (not isinstance(pack, dict) or set(pack) != {"id", "name", "items"}
                or not _title(pack["name"]) or not isinstance(pack["id"], str)
                or not re.fullmatch("[a-z][a-z0-9-]{0,21}", pack["id"])
                or pack["id"] in ids or not isinstance(pack["items"], list)
                or not 1 <= len(pack["items"]) <= 100):
            return False
        ids.add(pack["id"])
        keys = set()
        for item in pack["items"]:
            if (not isinstance(item, dict) or not _title(item.get("name"))
                    or not valid_symbol({k: v for k, v in item.items() if k != "name"})
                    or not re.fullmatch("[a-z][a-z0-9-]{0,31}", item["key"]) or item["key"] in keys):
                return False
            keys.add(item["key"])
    return True
