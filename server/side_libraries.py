"""Project-pinned, offline add-ons. The public downloader never calls this installer."""
from __future__ import annotations

from functools import lru_cache
from importlib.abc import SourceLoader
from importlib.util import module_from_spec, spec_from_loader
import json
from pathlib import Path
import re
import tempfile

from .registry import authenticated_manifest, sha256_bytes, _install_pack, legacy_source

FORMAT = "canvasdesk.local-library-1"
ID = re.compile(r"src_private_[a-z0-9_]{1,54}")
KEY = re.compile(r"[a-f0-9]{64}")


class VerifiedSource(SourceLoader):
    """Never consult sys.path, the filesystem or bytecode caches for the signed helper."""
    def __init__(self, source):
        self.source = source

    def get_filename(self, fullname):
        return "<signed-addon>"

    def get_data(self, path):
        if path != "<signed-addon>":
            raise OSError("资源不可用")
        return self.source


@lru_cache(maxsize=12)
def _register(source):
    loader = VerifiedSource(source)
    mod = module_from_spec(spec_from_loader("cd_addon_" + sha256_bytes(source), loader))
    loader.exec_module(mod)
    return mod.register_ext_ctx


class Library:
    def __init__(self, files):
        # The same trusted issuer signs two deliberately disjoint envelopes.
        doc = authenticated_manifest(files)
        source = doc["registryId"]
        if (doc.get("format") != FORMAT or not ID.fullmatch(source)
                or doc.get("schemaVersion") != "1.0" or "runtime" in doc
                or not re.fullmatch(r"\d{1,8}(?:\.\d{1,8}){2,3}", doc["registryVersion"])):
            raise ValueError("请选择本机附属包")
        names = {"registry.json", "runtime.sig"}
        self.items = {}

        def checked(item, pattern):
            name = item["file"]
            if not re.fullmatch(pattern, name) or name in names:
                raise ValueError("本机包资源不匹配")
            raw = files[name].encode()
            if len(raw) > 2 * 1024**2 or sha256_bytes(raw) != item["sha256"]:
                raise ValueError("本机包资源校验失败")
            names.add(name)
            return raw

        for item in doc["items"]:
            ident = item["id"]
            if (item.get("kind") != "universal_pack" or not re.fullmatch("[a-z][a-z0-9_-]{2,48}", ident)
                    or ident in self.items):
                raise ValueError("附属包编号不重复且只能包含通用服务")
            raw = checked(item, r"private-[a-z0-9_-]+\.cdblock\.json")
            if json.loads(raw)["id"] != ident:
                raise ValueError("附属包编号不一致")
            self.items[ident] = item
        self.helper = checked(doc["helper"], r"private_[a-z0-9_]+_ext\.py") if doc.get("helper") else None
        if not self.items or set(files) != names:
            raise ValueError("本机包未列出所有文件")
        self.doc, self.source = doc, source
        self.key = sha256_bytes(files["registry.json"].encode())
        self.files = {n: files[n] for n in names if not n.endswith(".py")}

    def summary(self):
        return dict(id=self.key, source=self.source, title=self.doc["name"],
                    version=self.doc["registryVersion"], count=len(self.items))

    def matches(self, record):
        item = self.items.get(record["id"])
        return bool(item and record["sourceId"] == self.source and not record["locallyModified"]
                    and record["installedSha256"] == item["sha256"]
                    and record["pack"] == json.loads(self.files[item["file"]]))

    def register(self, ctx, store, operator):
        if self.helper:
            _register(self.helper)(ctx, store, operator)

    def enable(self, store, ident, digest, operator):
        item = self.items.get(ident)
        if not item or item["sha256"] != digest:
            raise ValueError("本机附属库版本已变化，请重新确认。")
        old = store.get_registry_source_secret(self.source)
        if old and not legacy_source(old):
            raise ValueError("已保留停用或指向其他位置的本机来源。")
        old = store.get_plugin(ident)
        if old and (not old["enabled"] or old["sourceId"] != self.source or old["locallyModified"]):
            raise ValueError("已保留停用、已修改或不同来源的同名积木。")
        return _install_pack(store, self.source, ident, json.loads(self.files[item["file"]]),
                             item["version"], digest, False, operator)


class Addons:
    """Immutable local versions shared by projects, selected independently by digest."""
    def __init__(self, root):
        self.root = Path(root) / "Extensions" / "Local"

    def check(self):
        if self.root.parent.is_symlink() or self.root.is_symlink():
            raise ValueError("本机包目录不可用")

    def load(self, key):
        self.check()
        if not KEY.fullmatch(key):
            raise ValueError("本机包标识无效")
        path = self.root / (key + ".cdlocal")
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * 1024**2:
            raise ValueError("本机包缺失或过大")
        library = Library(json.loads(path.read_text("utf-8")))
        if library.key != key:
            raise ValueError("本机附属包版本不匹配")
        return library

    def install(self, files):
        self.check()
        lib = Library(files)
        target = self.root / (lib.key + ".cdlocal")
        if not target.exists() and not target.is_symlink():
            raw = json.dumps(files, ensure_ascii=False).encode()
            if len(raw) > 8 * 1024**2:
                raise ValueError("本机包过大")
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                staging = Path(tmp) / target.name
                staging.write_bytes(raw)
                # Never replace an existing version (including a damaged one).
                target.hardlink_to(staging)
        return self.load(lib.key).summary()

    def inventory(self):
        self.check()
        items, skipped = [], 0
        for path in sorted(self.root.glob("*.cdlocal")):
            try:
                items.append(self.load(path.stem).summary())
            except (OSError, ValueError, TypeError, KeyError):
                skipped += 1
        return dict(items=items, skipped=skipped)

    def selected(self, state):
        # Isolate unavailable add-ons from the public library and from one another.
        result = {}
        for src, pin in state.get("addons", {}).items():
            try:
                library = self.load(pin["id"])
                if library.source != src:
                    raise ValueError("附属来源已变化")
                result[src] = library
            except (OSError, ValueError, TypeError, KeyError):
                result[src] = None
        return result

    def change(self, state, changes, public):
        if not isinstance(changes, dict) or len(changes) > 24:
            raise ValueError("请核对本机附属库")
        pins = dict(state.get("addons", {}))
        for src, key in changes.items():
            if not ID.fullmatch(src):
                raise ValueError("本机来源不匹配")
            if key is None:
                pins.pop(src, None)
            elif self.load(key).source != src:
                raise ValueError("本机来源不匹配")
            elif (pins.get(src) or {}).get("id") != key:
                pins[src] = dict(id=key, previous=(pins.get(src) or {}).get("id"))
        if len(pins) > 24:
            raise ValueError("本机附属库过多")
        used = set()
        if public:
            doc = json.loads(public["files"]["core-registry.json"])
            used.update(i["id"] for i in doc["items"])
        for src, pin in pins.items():
            if src in changes:
                pin["items"] = sorted(self.load(pin["id"]).items)
            if used.intersection(pin["items"]):
                raise ValueError("存在同名积木，已保留原有版本")
            used.update(pin["items"])
        return pins
