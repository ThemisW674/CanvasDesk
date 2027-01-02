"""Desktop-only downloads from the public CanvasDesk-Blocks repository."""
import json
import os
import re
import ssl
import sys
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from urllib import error, request

from .db import ROOT_DIR
from .local_library import version_key
from .registry import public_asset_name, sha256_bytes, signed_manifest, verify_library

GALLERY_AGENT = "CanvasDesk-Gallery"
GITHUB = "https://api.github.com/repositories/1502731292"
CDN = "https://cdn.jsdelivr.net/gh/"
SLUG = r"[A-Za-z0-9-]{1,39}/CanvasDesk-Blocks"
CACHE = "public-library-cache.json"
INDEX = ("registry.json", "runtime.sig")
MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 12 * 1024 * 1024


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Unavailable(ValueError):
    """Only transient failures qualify for a second origin."""


def mirror():
    # Only the publisher supplies the slug. The desktop ignores shell and project overrides.
    if getattr(sys, "frozen", False):
        path = ROOT_DIR / "desktop-blocks.txt"
        repo = path.read_text("ascii").strip() if path.is_file() and not path.is_symlink() else ""
    else:
        repo = os.environ.get("CANVASDESK_BLOCKS_REPO", "")
    if not re.fullmatch(SLUG, repo):
        raise Unavailable("此发行包没有配置公开镜像。")
    return CDN + repo + "@main/"


def download(url, limit, mime="application/octet-stream"):
    req = request.Request(url, headers={"Accept": mime, "User-Agent": GALLERY_AGENT})
    timeout = 5 if url.startswith(CDN) else 3
    try:
        with request.build_opener(request.ProxyHandler({}), NoRedirect()).open(req, timeout=timeout) as res:
            if res.status != 200:
                raise ValueError("资源响应无效。")
            raw = res.read(limit + 1)
    except error.HTTPError as exc:
        exc.close()
        if (exc.code in (408, 429) or 500 <= exc.code <= 599 or
                exc.code == 403 and exc.headers and (exc.headers.get("X-RateLimit-Remaining") == "0" or exc.headers.get("Retry-After"))):
            raise Unavailable("资源来源繁忙或限制访问。") from exc
        raise
    except (OSError, HTTPException) as exc:
        if isinstance(getattr(exc, "reason", exc), ssl.SSLError):
            raise ValueError("无法验证资源连接，已停止下载。") from None
        raise Unavailable("连接失败或超时。") from None
    if len(raw) > limit:
        raise ValueError("资源超过大小限制，已保留当前内容。")
    return raw


def automatic(load):
    # One retry for the complete operation, never mix two versions file by file.
    try:
        return "github", load("github")
    except Unavailable:
        return "cdn", load("cdn")


def official_repo():
    repo = json.loads(download(GITHUB, 128 * 1024, "application/json"))
    if repo["id"] != 1502731292 or not re.fullmatch(SLUG, repo["full_name"]):
        raise ValueError("官方仓库身份不符。")
    return repo["full_name"]


def _fetch_library(via, expected):
    if via == "github":
        base = "https://raw.githubusercontent.com/" + official_repo() + "/main/"
    else:
        base = mirror()

    files = {}
    def load(name):
        if name not in INDEX and not public_asset_name(name):
            raise ValueError("清单含不支持的资源名称。")
        return download(base + name, MAX_FILE).decode("utf-8")

    def group(names):
        names = list(names)
        if len(names) > 64 or len(names) != len(set(names)) or files.keys() & set(names):
            raise ValueError("进阶库的文件清单无效。")
        with ThreadPoolExecutor(max_workers=4) as pool:
            for name, value in zip(names, pool.map(load, names)):
                files[name] = value
                if sum(len(v.encode()) for v in files.values()) > MAX_TOTAL:
                    raise ValueError("进阶库超过大小限制。")

    group(INDEX)
    manifest = signed_manifest(files)
    if expected is None:
        return files
    if sha256_bytes(files["registry.json"].encode()) != expected:
        raise ValueError("版本已变更，请重新检查。")
    runtime = manifest["runtime"]
    catalog = runtime["catalogs"][0]
    group([catalog["file"], *runtime["hashes"]])
    raw = files[catalog["file"]].encode()
    if sha256_bytes(raw) != catalog["sha256"]:
        raise ValueError("进阶库服务目录校验失败。")
    group(i["file"] for i in json.loads(raw)["items"] if i.get("file"))
    verify_library(files)
    return files


def cached_library(center):
    path = center.root / CACHE
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_TOTAL * 2:
        return None
    def valid(files):
        verify_library(files)
        return True
    return center.read_personal(CACHE, "files", valid, "公开进阶库缓存").get("files")


def _version(files):
    return version_key(json.loads(files["registry.json"])["registryVersion"])


def library(center, body):
    """Check just the signed index. Only cache a complete release after explicit install."""
    data = json.loads(body)
    if data == {"op": "check"}:
        expected = None
    elif (isinstance(data, dict) and set(data) == {"op", "confirm", "digest"} and data["op"] == "download"
          and data["confirm"] is True and isinstance(data["digest"], str) and re.fullmatch("[0-9a-f]{64}", data["digest"])):
        expected = data["digest"]
    else:
        raise ValueError("请先检查版本并确认安装。")
    try:
        via, files = automatic(lambda source: _fetch_library(source, expected))
    except Unavailable:
        via, files = "cache", None
    except (error.HTTPError, TypeError, KeyError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("官方资源无效或暂不可用，保留现有版本。") from None

    with center.lock:
        saved = cached_library(center)
        if saved and (not files or _version(saved) > _version(files)):
            if expected and sha256_bytes(saved["registry.json"].encode()) != expected:
                raise ValueError("缓存与所选版本不同，请重新检查。")
            via, files = "cache", saved
        if not files:
            raise ValueError("已离线，无可用的公开库缓存。可继续使用现有挂载或本机进阶库。")
        if expected is None:
            files = {name: files[name] for name in INDEX}
            center.shelf.checked = (files, via)
        elif via != "cache" and files != saved:
            center.write_personal(CACHE, files=files)
    return dict(via=via, files=files)
