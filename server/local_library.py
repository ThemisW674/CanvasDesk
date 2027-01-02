"""Local signed libraries. Writes are immutable and scoped to the active data directory."""
from __future__ import annotations

from pathlib import Path
import json
import re
import tempfile

from .registry import public_asset_name, sha256_bytes, signed_manifest, verify_library


def version_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8}){2,3}", value):
        raise ValueError("通用库版本无效。")
    return (tuple(map(int, value.split("."))) + (0,))[:4]


def digest(files):
    return sha256_bytes(files["registry.json"].encode())


def verified_files(folder):
    """Trust the signature before following names. Never copy server code from an old client."""
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("本机积木目录不可用")
    files = {}

    def read(name):
        if not isinstance(name, str) or (name != "runtime.sig" and not public_asset_name(name)):
            raise ValueError("积木文件名无效")
        path = folder/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2*1024*1024:
            raise ValueError("积木文件缺失或过大")
        files[name] = path.read_bytes().decode("utf-8")
        return files[name]

    read("registry.json")
    read("runtime.sig")
    runtime = signed_manifest(files)["runtime"]
    for name in runtime["hashes"]:
        read(name)
    raw = read("core-registry.json")
    if sha256_bytes(raw.encode()) != runtime["catalogs"][0]["sha256"]:
        raise ValueError("积木目录摘要不符")
    for item in json.loads(raw)["items"]:
        if item.get("file"):
            read(item["file"])
    verify_library(files)
    return files


class Shelf:
    def __init__(self, root):
        from .side_libraries import Addons
        self.addons = Addons(root)
        self.checked = None
        self.folder = Path(root)/"Extensions"

    def directory(self, key):
        if (not isinstance(key, str) or not re.fullmatch(r"legacy|[0-9a-f]{64}", key)
                or self.folder.is_symlink()):
            raise ValueError("请检查积木库目录")
        return self.folder/key

    def load(self, key):
        files = verified_files(self.directory(key))
        if key != "legacy" and digest(files) != key:
            raise ValueError("本机积木版本不匹配")
        return files

    def install(self, files, legacy=False):
        verify_library(files)
        key = "legacy" if legacy else digest(files)
        dest = self.directory(key)
        if dest.exists() or dest.is_symlink():
            if self.load(key) != files:
                raise ValueError("已保留原有本机版本")
            return key
        self.folder.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            for name, text in files.items():
                (Path(tmp)/name).write_bytes(text.encode())
            if verified_files(Path(tmp)) != files:
                raise ValueError("写入校验失败")
            Path(tmp).rename(dest)
        return key

    def migrate(self, candidates):
        """At most one import. Never repair, replace, or downgrade an existing shelf implicitly."""
        dest = self.directory("legacy")
        if dest.exists() or dest.is_symlink():
            return self.load("legacy")
        for folder in candidates:
            if (folder/"registry.json").is_file():
                files = verified_files(folder)
                self.install(files, legacy=True)
                return files
        return {}

    def _installed(self):
        self.directory("legacy")
        if not self.folder.is_dir():
            return
        for folder in sorted(self.folder.iterdir()):
            key = folder.name
            if re.fullmatch(r"legacy|[0-9a-f]{64}", key):
                try:
                    files = self.load(key)
                    manifest = json.loads(files["registry.json"])
                    version_key(manifest["registryVersion"])
                    yield dict(id=key, version=manifest["registryVersion"], count=len(manifest["capabilities"])), files
                except (KeyError, TypeError, OSError, ValueError):
                    yield None, None

    def inventory(self):
        items = [item for item, _ in self._installed()]
        return dict(items=list(filter(None, items)), skipped=items.count(None))

    def latest(self, cached):
        """Prefer a complete local copy. A checked online index is only an offer until confirmation."""
        best, via, skipped, highest = None, "", 0, ()

        def consider(files, source):
            nonlocal best, via, highest
            version = version_key(json.loads(files["registry.json"])["registryVersion"])
            if version == highest and digest(files) != digest(best):
                raise ValueError("同一版本的签名清单不同，请先核对通用库来源。")
            if version > highest:
                best, via, highest = files, source, version

        for info, files in self._installed():
            if not info:
                skipped += 1
            elif info["id"] != "legacy":
                consider(files, "local")
        if cached:
            consider(cached, "cache")
        if self.checked:
            consider(*self.checked)
        return best, via, skipped

    @staticmethod
    def compare(current, target):
        if not target:
            return "installed"
        old, new = [json.loads(f["registry.json"]) for f in (current, target)]
        a, b = [version_key(m["registryVersion"]) for m in (old, new)]
        if a == b:
            return "current" if digest(current) == digest(target) else "review"
        if a > b:
            return "newer"
        # Keep the older lock if an upgrade would remove an existing component or preset.
        for key in ("capabilities", "seriesCharts", "presets", "buttonScripts", "workflows"):
            if set(old.get(key, [])) - set(new.get(key, [])):
                return "review"
        for key in ("charts", "colorLibrary", "designPresets", "studioPresets"):
            if {i["id"] for i in old.get(key, [])} - {i["id"] for i in new.get(key, [])}:
                return "review"
        def pattern_slots(doc):
            return {(item["id"],item["property"],kind,item["version"])
                    for item in doc.get("studioPresets", []) for kind in item["types"]}
        if pattern_slots(old) - pattern_slots(new):
            return "review"
        def bindings(doc):
            return {(name, kind, key) for group in doc.get("groups", [])
                    for name, direction in group.get("directions", {}).items()
                    for kind in ("fields", "params") for key in direction.get(kind, {})}
        if bindings(old) - bindings(new):
            return "review"
        # Publishing a project with workbench presets also requires this renderer.
        if "workbench-kit.js" in old["runtime"]["hashes"] and "workbench-kit.js" not in new["runtime"]["hashes"]:
            return "review"
        if "core-registry.json" in target:
            def items(files):
                return {i["id"]: i for i in json.loads(files["core-registry.json"])["items"]}
            updated = items(target)
            for key, item in items(current).items():
                if key not in updated or set(item.get("contracts", {})) - set(updated[key].get("contracts", {})):
                    return "review"
        return "update"

    def handle(self, method, body):
        if method == "GET":
            return self.inventory()
        payload = json.loads(body)
        if isinstance(payload, dict):
            if payload == {"addons": True}:
                return self.addons.inventory()
            if set(payload) == {"addon"}:
                return {"files": self.addons.load(payload["addon"]).files}
            if set(payload) == {"localBundle", "confirm"} and payload["confirm"] is True:
                return self.addons.install(payload["localBundle"])
            if set(payload) == {"id"}:
                return {"files": self.load(payload["id"])}
            if set(payload) == {"files", "confirm"} and payload["confirm"] is True:
                return {"id": self.install(payload["files"])}
        raise ValueError("请确认后保存签名库")
