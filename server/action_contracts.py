"""Field bindings for the local library's versioned service actions."""
from __future__ import annotations

import json
import math
import re

from .registry import ROOT_DIR, is_private_pack, sha256_bytes


def library_asset(store, name):
    """Read only from the verified project snapshot when pinned, including for linked releases."""
    files = getattr(store, "library_files", None)
    if files is not None:
        return files.get(name, "").encode()
    root = ROOT_DIR / "extensions"
    path = root / name
    return path.read_bytes() if path.parent == root and path.is_file() and not path.is_symlink() else b""


def catalog(store, records=None):
    """Only advertise reviewed contracts matching the enabled installation, never user-supplied descriptions."""
    if records is None:
        records = store.list_plugins()
    enabled = {r["id"]:r for r in records if r and r["enabled"] and not r["locallyModified"]}
    result = {}
    manifest = library_asset(store, "registry.json")
    if not enabled:
        return result
    catalogs = []
    addons = getattr(store, "side_libraries", None) or {}
    if manifest:
        for part in json.loads(manifest)["runtime"]["catalogs"]:
            raw = library_asset(store, part["file"])
            if sha256_bytes(raw) == part["sha256"]:
                data = json.loads(raw)
                if data["registryId"] not in addons:
                    catalogs.append((data, part.get("optional")))
    catalogs.extend((lib.doc, True) for lib in addons.values() if lib)
    for registry, private in catalogs:
        for item in registry["items"]:
            record = enabled.get(item["id"])
            if not record or not item.get("contracts") or record["sourceId"] != registry["registryId"]:
                continue
            if private:
                if not is_private_pack(store, record):
                    continue
            else:
                pack = library_asset(store, item["file"])
                if (record["installedSha256"] != item["sha256"] or sha256_bytes(pack) != item["sha256"]
                        or json.loads(pack) != record["pack"]):
                    continue
            for action in record["pack"]["backend"]["actions"]:
                spec = item["contracts"].get(action["id"])
                if spec:
                    pin = sha256_bytes(json.dumps([1,item["sha256"],spec],sort_keys=True).encode())
                    result[item["id"]+"/"+action["id"]] = dict(spec, contract=pin, version=item["version"],
                        name=action.get("label") or action.get("name") or action["id"], pack=item["name"])
    return result


class BindingError(ValueError):
    """Only local binding diagnostics may be shown in the run log."""


def resolve(store, node, record=None):
    ref = node["action"]
    record = record or store.get_plugin(ref.split("/")[0])
    spec = catalog(store, [record]).get(ref)
    if "contract" in node and (not spec or node["contract"] != spec["contract"]):
        raise BindingError("积木版本或接口已变化，请重新选择动作并核对字段。")
    return spec


def field_names(spec, bindings, key):
    return [part.strip() for part in re.split("[，,]", bindings.get(key, spec.get("bindings",{}).get(key, key)))]


def configure(store, node, scalar_map):
    spec = resolve(store, node)
    if not spec:
        if "inputs" in node or "outputs" in node:
            raise ValueError("缺少匹配的接口说明，请检查已启用的积木版本。")
        return {}  # Unmodified legacy service
    if not spec["flow"]:
        raise ValueError("此动作须在原积木中核对并操作。")
    clean = dict(contract=spec["contract"],label=spec["name"]+" · "+spec["effect"])
    for side in ("inputs","outputs"):
        fields = spec[side]
        bindings = node.get(side, {})
        if not isinstance(bindings,dict) or set(bindings)-set(fields):
            raise ValueError("包含接口未声明的字段。")
        clean[side] = {}
        targets = set()
        for key, meta in fields.items():
            if key in bindings and not isinstance(bindings[key],str):
                raise ValueError("请填写字段名。")
            if side == "inputs":
                names = field_names(spec, bindings, key)
                if meta["type"] not in ("fields","numbers") and len(names)!=1:
                    raise ValueError("单个输入只能绑定一个字段。")
                if len(names)>80 or len(names)!=len(set(names)):
                    raise ValueError("成组输入须选择至多 80 个不同字段。")
            else:
                names = [bindings.get(key, key.split(".")[-1]).strip()]
                if names[0] in targets:
                    raise ValueError("同一步的输出字段不能重名。")
                targets.add(names[0])
            scalar_map(dict.fromkeys(names))
            if any(re.search(r"secret|passw|token|auth|base64|apiKey|adapterCode", name, re.I) for name in names):
                raise ValueError("请勿绑定凭据、附件或源码字段。")
            if key in bindings:
                clean[side][key] = ",".join(names)
    return clean


def valid(value, kind):
    if kind == "number?" and value is None:
        return True
    if kind in ("number","number?","count"):
        return type(value) in (float,int) and math.isfinite(value)
    if kind == "boolean":
        return type(value) is bool
    return kind == "text" and isinstance(value,str) and len(value)<=2000 and "\0" not in value


def payload(spec, node, fields):
    result = {}
    for key, meta in spec["inputs"].items():
        names = field_names(spec, node["inputs"], key)
        kind = meta["type"]
        if kind == "fields":
            result[key] = {k:fields.get(k) for k in names}
        elif kind == "numbers":
            if not all(valid(fields.get(k),"number") for k in names):
                raise BindingError(meta["label"]+" 需要一组数值字段。")
            result[key] = [fields[k] for k in names]
        else:
            name = names[0]
            if name not in fields and not meta.get("required") and key not in node["inputs"]:
                continue
            value = fields.get(name)
            if not valid(value,kind) or (meta.get("required") and kind=="text" and not value.strip()):
                raise BindingError("请核对输入字段 "+name+" 的值和类型。")
            result[key] = value
    return result


def outputs(spec, node, answer):
    result = {}
    for path, meta in spec["outputs"].items():
        value = answer
        for key in path.split("."):
            if not isinstance(value,dict) or key not in value:
                raise BindingError("缺少约定的返回字段 "+path+"。")
            value = value[key]
        if meta["type"]=="count":
            if not isinstance(value,list):
                raise BindingError(path+" 应返回列表。")
            value = len(value)
        if not valid(value,meta["type"]):
            raise BindingError("请核对返回字段 "+path+" 的类型或长度。")
        result[node["outputs"].get(path,key)] = value
    return result
