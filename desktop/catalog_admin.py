"""GitHub access is confined to the desktop helper. No tokens or CLI output go to the webview."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess

from desktop.data_manager import manage
from desktop.storage import StorageError
from server import curation

REPO = "repositories/1502731292"


def cli(*args, payload=None, timeout=20):
    paths = ([Path(os.environ.get("ProgramFiles", r"C:\Program Files"))/"GitHub CLI"/"gh.exe"]
             if os.name == "nt" else [Path(p)/"gh" for p in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")])
    exe = next((p for p in paths if p.is_file()), None)
    if not exe:
        raise StorageError("管理员需先安装 GitHub CLI (gh)。本机隐藏不需要登录。")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GH_", "GITHUB_"))}
    env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")
    try:
        return subprocess.run([str(exe), *args], env=env, input=json.dumps(payload).encode() if payload else b"",
                              capture_output=True, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        raise StorageError("GitHub 请求未完成，请重新登录并核对目录后再试。") from None


def api(path, *, payload=None, optional=False):
    args = ["api", "--hostname", "github.com", path]
    if payload:
        if not re.fullmatch("repos/" + curation.public_resources.SLUG + "/contents/" + re.escape(curation.FILE), path):
            raise StorageError("只允许更新官方归档清单。")
        args.extend(["--method", "PUT", "--input", "-"])
    result = cli(*args, payload=payload)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        data = None
    if isinstance(data, dict):
        if not result.returncode:
            return data
        if optional and str(data.get("status")) == "404":
            return None
    raise StorageError("GitHub 拒绝或未完成请求，请检查网络、仓库权限和分支保护，重新登录核对。")


def read_file(path, optional=False):
    data = api(REPO + "/contents/" + path + "?ref=main", optional=optional)
    if data is None:
        return "", ""
    if (data.get("type") != "file" or data.get("encoding") != "base64" or data.get("path") != path
            or not re.fullmatch("[0-9a-f]{40}", data["sha"]) or data["size"] > 1024 * 1024):
        raise StorageError("官方目录文件不符合预期，已停止操作。")
    raw = base64.b64decode(data["content"].replace("\n", ""), validate=True)
    if len(raw) != data["size"]:
        raise StorageError("官方目录文件不完整。")
    return raw.decode(), data["sha"]


def identity():
    login = api("user")["login"]
    repo = api(REPO)
    if (not re.fullmatch(curation.public_resources.SLUG, repo.get("full_name", "")) or repo.get("id") != 1502731292 or repo.get("archived")
            or repo.get("default_branch") != "main" or repo.get("permissions", {}).get("admin") is not True
            or not isinstance(login, str) or not re.fullmatch("[a-zA-Z0-9-]{1,39}", login)):
        raise StorageError("只允许 CanvasDesk-Blocks 的 GitHub 仓库管理员登录。")
    return login, repo["full_name"]


def snapshot():
    login, _ = identity()
    files = {name: read_file(name)[0] for name in ("registry.json", "runtime.sig", "core-registry.json")}
    items = curation.catalog(files)
    raw, sha = read_file(curation.FILE, True)
    policy = curation.policy(json.loads(raw)) if sha else curation.empty()
    return dict(account=login, items=items, sha=sha, policy=policy,
                version=json.loads(files["registry.json"])["registryVersion"])


def change(view, req):
    key = req.get("key")
    if (req.get("account") != view["account"] or req.get("sha") != view["sha"]
            or req.get("version") != view["version"] or not curation.valid_keys([key])):
        raise StorageError("账号、目录或版本已变化，请重新登录核对。")
    listed = {item["key"] for item in view["items"]}
    archive = req["action"] == "catalog-archive"
    old = view["policy"]
    keys = set(old["archived"])
    if key not in listed or archive == (key in keys):
        raise StorageError("组件不在官方目录内或状态已变化。")
    (keys.add if archive else keys.remove)(key)
    policy = curation.policy(dict(format=1, revision=old["revision"]+1, archived=sorted(keys)))
    content = (json.dumps(policy, indent=2) + "\n").encode()
    data = dict(branch="main", message=("Archive " if archive else "Restore ") + key,
                content=base64.b64encode(content).decode("ascii"))
    if view["sha"]:
        data["sha"] = view["sha"]
    login, repo = identity()
    if login != view["account"]:
        raise StorageError("GitHub 账号已变化，请重新登录。")
    result = api("repos/" + repo + "/contents/" + curation.FILE, payload=data)
    sha = result["content"]["sha"]
    if not re.fullmatch("[0-9a-f]{40}", sha) or result["content"].get("path") != curation.FILE:
        raise StorageError("未能确认提交结果，请重新登录核对。")
    return dict(view, sha=sha, policy=policy)


def dispatch(base, req):
    action = req["action"]
    if action not in ("catalog-login", "catalog-browser", "catalog-archive", "catalog-restore"):
        raise StorageError("未知的目录操作。")
    if action == "catalog-browser":
        if cli("auth", "login", "--hostname", "github.com", "--web", "--clipboard",
               "--git-protocol", "https", "--skip-ssh-key", timeout=180).returncode:
            raise StorageError("未完成浏览器授权，请检查 GitHub CLI 版本或稍后重试。")
    elif action == "catalog-login" and cli("auth", "status", "--hostname", "github.com", "--active").returncode:
        return dict(needsLogin=True)
    try:
        view = snapshot()
        root = Path(manage(base, {"action": "path"})["path"])
        cached = curation.cached(root)
        if (cached["revision"] > view["policy"]["revision"] or
                cached["revision"] == view["policy"]["revision"] and cached != view["policy"]):
            raise StorageError("官方目录与缓存版本冲突，未提交更改。")
        if action in ("catalog-archive", "catalog-restore"):
            view = change(view, req)
    except (TypeError, KeyError, AttributeError, ValueError, RecursionError):
        raise StorageError("官方目录或签名未通过校验，请重新登录核对。") from None
    try:
        if view["policy"]["revision"]:
            curation.store(root, view["policy"])
    except (ValueError, OSError, RecursionError):
        view["notice"] = "线上目录已读取，本机缓存尚未同步。"
    return view
