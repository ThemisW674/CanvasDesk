"""Discovery policy only. Do not filter installed files, saved pages or the runtime registry."""
import json
import os
import re
import tempfile
from urllib.error import HTTPError

from . import public_resources
from .registry import signed_manifest, sha256_bytes

FILE = "catalog/availability.json"
HIDDEN = "library-hidden.json"
CACHE = "library-archive.json"
KEY = re.compile(r"(?:block|pack|code|chart|pattern|palette|recipe|series|button|sample|plugin):[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}")
LIMIT = 128 * 1024


def valid_keys(keys):
    return (isinstance(keys, list) and len(keys) <= 1024 and
            all(isinstance(key, str) and KEY.fullmatch(key) for key in keys) and len(set(keys)) == len(keys))


def policy(data):
    if (not isinstance(data, dict) or set(data) != {"format", "revision", "archived"}
            or type(data["format"]) is not int or data["format"] != 1
            or type(data["revision"]) is not int or not 0 < data["revision"] < 2**53
            or not valid_keys(data["archived"])):
        raise ValueError("归档清单格式无效。")
    return data


def empty():
    return {"format": 1, "revision": 0, "archived": []}


def catalog(files):
    """Derive eligible keys from public signed metadata, never from a project or an addon."""
    m = signed_manifest(files)
    result = {}
    def add(kind, key, name, group):
        ident = f"{kind}:{key}"
        if KEY.fullmatch(ident):
            result[ident] = dict(key=ident, name=str(name or key)[:80], group=group)

    for group in m.get("groups", []):
        for key in group["keys"]:
            if key in m["capabilities"]:
                add("block", key, group.get("directions", {}).get(key, {}).get("name"), group["label"])
    for key, cap in m.get("capabilities", {}).items():
        if cap.get("section") in ("table", "canvas"):
            add("plugin", key, cap.get("output"), "插件")
    if m["runtime"].get("example"):
        add("sample", m["runtime"]["example"], m["runtime"].get("label"), "互动样稿")
    core = files.get("core-registry.json")
    if core is not None:
        if sha256_bytes(core.encode()) != m["runtime"]["catalogs"][0]["sha256"]:
            raise ValueError("通用积木包与签名清单不符。")
        for item in json.loads(core)["items"]:
            if item["kind"] == "universal_pack":
                add("pack", item["id"], item["name"], "通用积木包")
    for kind, section, label in (("chart", "charts", "图表"), ("palette", "colorLibrary", "配色"),
                                 ("recipe", "designPresets", "组合预设"), ("pattern", "studioPresets", "积木预设")):
        for item in m.get(section, []):
            group = {"patternView": "视图", "patternStyle": "样式", "patternMotion": "动效",
                     "patternAction": "动作"}.get(item.get("property"), label)
            add(kind, item["id"], item["name"], group)
    for key in m.get("seriesCharts", []):
        add("series", key, key, "序列图表")
    for kind, section, label in (("code", "presets", "代码"), ("button", "buttonScripts", "按钮脚本")):
        for key, item in m.get(section, {}).items():
            add(kind, key, item["name"], label)
    return list(result.values())


def cached(root):
    path = root / CACHE
    if path.is_symlink():
        raise ValueError("缓存路径无效。")
    if not path.exists():
        return empty()
    if path.stat().st_size > LIMIT:
        raise ValueError("归档缓存超限。")
    return policy(json.loads(path.read_bytes()))


def store(root, data):
    policy(data)
    try:
        previous = cached(root)
    except (ValueError, RecursionError):
        if (root / CACHE).is_symlink():
            raise
        previous = empty()  # Only replace an unreadable cache after validating a fresh download.
    if data == previous:
        return
    if data["revision"] <= previous["revision"]:
        raise ValueError("归档版本过旧或冲突。")
    with tempfile.TemporaryDirectory(dir=root) as folder:
        path = os.path.join(folder, CACHE)
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
        os.replace(path, root / CACHE)


def state(center):
    value = center.read_personal(HIDDEN, "hidden", valid_keys, "本机隐藏清单")
    try:
        value["policy"] = cached(center.root)
    except (ValueError, OSError, RecursionError):
        value["notice"] = "无法读取归档缓存，请重新同步。"
        value["policy"] = empty()
    return value


def refresh(center):
    # Only GitHub can publish policy. A 404 or offline response never clears an existing archive.
    try:
        raw = public_resources.download(public_resources.GITHUB + "/contents/" + FILE + "?ref=main", LIMIT,
                                        "application/vnd.github.raw+json")
        with center.lock:
            store(center.root, json.loads(raw))
        return "已同步官方目录"
    except HTTPError as exc:
        if exc.code == 404 and not state(center)["policy"]["revision"]:
            return "官方库尚未发布归档清单"
    except (ValueError, OSError, RecursionError):
        pass
    return "同步未完成，继续使用本机目录"


def handle(center, method, body, include_items):
    data = json.loads(body) if method == "POST" else {}
    if not isinstance(data, dict):
        raise ValueError("无效的组件选择。")
    notice = refresh(center) if data == {"op": "refresh"} else ""
    with center.lock:
        current = state(center)
        if method == "POST" and not notice:
            if (set(data) != {"key", "hide", "revision"} or type(data["hide"]) is not bool
                    or not valid_keys([data["key"]]) or current.get("error")):
                raise ValueError("无法修改本机隐藏清单。")
            if current["revision"] != data["revision"]:
                return 409, {"error": "其他窗口已修改隐藏清单，请重新打开。"}
            keys = set(current["hidden"] or [])
            (keys.add if data["hide"] else keys.discard)(data["key"])
            if not valid_keys(list(keys)):
                raise ValueError("本机隐藏清单已满。")
            current.update(center.write_personal(HIDDEN, hidden=sorted(keys)), hidden=sorted(keys))
        if notice:
            current["notice"] = notice
        if include_items:
            try:
                files, _, _ = center.shelf.latest(public_resources.cached_library(center))
                current["items"] = catalog(files or center.local_files) if files or center.local_files else []
            except (ValueError, KeyError, TypeError, OSError):
                current["notice"] = "无法核验本机通用库，仍可恢复已隐藏项。"
        return 200, current
