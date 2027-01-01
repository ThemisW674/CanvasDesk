"""Local signed libraries. Writes are immutable and scoped to the active data directory."""
from __future__ import annotations

from pathlib import Path
import json
import re
import tempfile

from .registry import public_asset_name, sha256_bytes, signed_manifest, verify_library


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

    def inventory(self):
        self.directory("legacy")
        result, skipped = [], 0
        if self.folder.is_dir():
            for folder in sorted(self.folder.iterdir()):
                key = folder.name
                if not re.fullmatch(r"legacy|[0-9a-f]{64}", key):
                    continue
                try:
                    files = self.load(key)
                    manifest = json.loads(files["registry.json"])
                    result.append(dict(id=key, version=manifest["registryVersion"], count=len(manifest["capabilities"])))
                except (KeyError, TypeError, OSError, ValueError):
                    skipped += 1
        return dict(items=result, skipped=skipped)

    def handle(self, method, body):
        if method == "GET":
            return self.inventory()
        payload = json.loads(body)
        if isinstance(payload, dict):
            if set(payload) == {"id"}:
                return {"files": self.load(payload["id"])}
            if set(payload) == {"files", "confirm"} and payload["confirm"] is True:
                return {"id": self.install(payload["files"])}
        raise ValueError("请确认后保存签名库")
