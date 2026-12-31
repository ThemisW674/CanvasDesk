"""Desktop release checks. Only the native shell can request a download."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from desktop.storage import StorageError, active_directory, check_databases, exclusive, read_marker

API = "https://api.github.com/repositories/1502156248/releases/latest"
SLUG = r"[A-Za-z0-9-]{1,39}/CanvasDesk"
KEY = bytes.fromhex("3a34184bc7baf2ba143876d1b01b6b23cbbef0c6d84ad0cee2a2271e615dafaa")
RECEIPT = ".canvasdesk-rollback.json"
BACK = "CanvasDesk Rollback"
MAC = sys.platform == "darwin"
MAX_ZIP = 160 * 1024 * 1024
BAD = "更新包校验失败，请稍后重新检查。"
NETWORK = "无法获取 GitHub 正式版，请检查网络后重试。"
PROTECTED = "当前为定制版或试用版。可查看公开版本，更新请使用同渠道安装包。"


def require(test, message=BAD):
    if not test:
        raise StorageError(message)


def version(text):
    require(isinstance(text, str) and re.fullmatch(r"(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}", text, re.ASCII))
    return tuple(map(int, text.split(".")))


def platform_id():
    machine = platform.machine().lower()
    if MAC and machine == "arm64":
        return "macos-arm64"
    if sys.platform == "win32" and machine in ("amd64", "x86_64"):
        return "windows-x64"
    raise StorageError("当前只提供 Apple 芯片 Mac 和 Windows x64 的更新。")


class GitHubRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        require(url.scheme == "https" and url.netloc in {
            "api.github.com", "github.com", "release-assets.githubusercontent.com",
            "objects.githubusercontent.com", "github-releases.githubusercontent.com"})
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit, output=None):
    request = urllib.request.Request(url, headers={"User-Agent": "CanvasDesk-Desktop", "Cache-Control": "no-cache"})
    try:
        deadline = time.monotonic() + (180 if output else 25)
        with urllib.request.build_opener(GitHubRedirects()).open(request, timeout=18) as res:
            require(res.status == 200 and int(res.headers.get("Content-Length", 0)) <= limit)
            if not output:
                data = res.read(limit + 1)
                require(len(data) <= limit)
                return data
            total = 0
            with output.open("xb") as f:
                while chunk := res.read(256 * 1024):
                    total += len(chunk)
                    require(time.monotonic() < deadline, NETWORK)
                    require(total <= limit)
                    f.write(chunk)
            require(total == limit)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise StorageError(NETWORK) from exc


def latest(current, platform_name, release):
    tag = release["tag_name"]
    require(not release["draft"] and not release["prerelease"] and isinstance(tag, str) and tag.startswith("v"))
    newest = tag[1:]
    available = version(newest) > version(current)
    info = dict(current=current, latest=newest, available=available, platform=platform_name)
    if not available:
        return info
    # Resolve the owner only from the response for the pinned repository ID.
    match = re.fullmatch(r"https://github.com/(" + SLUG + r")/releases/tag/" + re.escape(tag), release["html_url"])
    require(match)
    directory = f"https://github.com/{match[1]}/releases/download/{tag}/"
    name = f"CanvasDesk-{newest}-{platform_name}.zip"
    assets = [a for a in release["assets"] if a["name"] == name]
    require(len(assets) == 1, "对应平台的安装包尚未发布。")
    item = assets[0]
    require(item["state"] == "uploaded" and 0 < item["size"] <= MAX_ZIP
            and item["browser_download_url"] == directory + name
            and re.fullmatch(r"sha256:[a-f0-9]{64}", item.get("digest") or ""))
    return dict(info, directory=directory, name=name, size=item["size"], sha256=item["digest"][7:])


def verify_signature(manifest, signature, info):
    try:
        Ed25519PublicKey.from_public_bytes(KEY).verify(signature, manifest)
    except (InvalidSignature, ValueError) as exc:
        raise StorageError(BAD) from exc
    lines = manifest.decode("ascii").splitlines()
    require(len(lines) == 2 and lines.count(info["sha256"] + "  " + info["name"]) == 1)


def payload_names():
    return ("CanvasDesk.app",) if MAC else ("CanvasDesk.exe", "engine")


def host_at(folder):
    return (folder/"CanvasDesk.app/Contents/Resources/engine/canvasdesk-host" if MAC
            else folder/"engine/canvasdesk-host.exe")


def base_dir():
    host = Path(sys.executable).resolve()
    folder = host.parents[4 if MAC else 1]
    require(host == host_at(folder) and folder.name != BACK and "AppTranslocation" not in folder.parts,
            "请将正式程序完整放入可写目录并从主版本检查更新。")
    return folder


def validate_zip(archive, info):
    root = "CanvasDesk.app" if MAC else f"CanvasDesk-{info['latest']}-windows"
    seen = set()
    links = set()
    total = 0
    for entry in archive.infolist():
        path = entry.filename.rstrip("/")
        parts = path.split("/")
        total += entry.file_size
        require(len(seen) < 8000 and total < 512*1024*1024 and parts[0] == root
                and all(p and p.rstrip(" .") and "\\" not in p and ":" not in p for p in parts)
                and path.casefold() not in seen)
        seen.add(path.casefold())
        if len(parts) > 1:
            require(parts[1] in (("Contents",) if MAC else payload_names()))
        kind = stat.S_IFMT(entry.external_attr >> 16)
        if kind == stat.S_IFLNK:
            require(MAC and entry.file_size <= 512 and "/engine/_internal/" in path)
            target = archive.read(entry).decode()
            require(not target.startswith("/") and ".." not in target.split("/") and "\\" not in target)
            links.add(path.casefold())
        else:
            require(kind in (0, stat.S_IFDIR, stat.S_IFREG))
    require(not any(p.as_posix() in links for n in seen for p in Path(n).parents))
    return root


def check_package(folder, expected):
    host = host_at(folder)
    runtime = host.parent/"_internal"
    require((runtime/"desktop-version.txt").read_text("utf-8").strip() == expected
            and (runtime/"desktop-channel.txt").read_text("ascii") == "public")
    if MAC:
        import plistlib
        app = folder/"CanvasDesk.app"
        meta = plistlib.loads((app/"Contents/Info.plist").read_bytes())
        require(meta["CFBundleIdentifier"] == "app.canvasdesk.studio" and meta["CFBundleVersion"] == expected)
        subprocess.run(["/usr/bin/codesign","--verify","--deep","--strict",app], check=True, timeout=45)
    else:
        require((folder/"CanvasDesk.exe").is_file())
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.run([host,"--check-model-client"], check=True, timeout=45, env=env,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), stdout=subprocess.DEVNULL)


def unpack(stage, info):
    file = stage/"release.zip"
    require(file.stat().st_size == info["size"])
    digest = hashlib.sha256()
    with file.open("rb") as f:
        while chunk := f.read(256 * 1024):
            digest.update(chunk)
    require(digest.hexdigest() == info["sha256"])
    dst = stage/"new"
    dst.mkdir()
    with zipfile.ZipFile(file) as archive:
        root = validate_zip(archive, info)
        if MAC:
            subprocess.run(["/usr/bin/ditto","-x","-k",file,dst], check=True, timeout=90)
        else:
            archive.extractall(dst)
            dst = dst/root
    check_package(dst, info["latest"])
    return dst


def stamp(folder):
    """Seal the program only. Data and unrelated files are never swap targets."""
    digest = hashlib.sha256()
    for name in payload_names():
        root = folder/name
        require(root.exists() and not root.is_symlink())
        for path in [root, *sorted(root.rglob("*"))]:
            digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
            if path.is_symlink():
                digest.update(b"L" + os.readlink(path).encode())
            elif path.is_file():
                digest.update(b"F" + str(path.stat().st_size).encode() + b"\0")
                with path.open("rb") as stream:
                    while chunk := stream.read(262144):
                        digest.update(chunk)
            else:
                require(path.is_dir())
                digest.update(b"D")
    return digest.hexdigest()


def previous(base):
    path = base/BACK
    if not path.exists() and not path.is_symlink():
        return None
    note = "回退目录已被占用或修改，请先保留并移走原目录。"
    require(not path.is_symlink() and path.is_dir() and path.resolve() == path
            and {p.name for p in path.iterdir()} == {*payload_names(), RECEIPT}
            and not (path/RECEIPT).is_symlink(), note)
    record = json.loads((path/RECEIPT).read_text("utf-8"))
    require(record["app"] == "CanvasDesk" and record["stamp"] == stamp(path), note)
    return record["version"]


def check_storage(root, base):
    profile = root.parent if root.name == "Data" and root.parent.name == "CanvasDesk" else root
    with exclusive(profile):
        current = active_directory(root, read_marker(profile/"storage.json"))
        require((current/"catalog.db").is_file())
        for name in (*payload_names(), BACK):
            target = base/name
            require(not any(p.resolve().is_relative_to(target) for p in (profile, current)),
                    "请先将项目数据移出程序目录。")
        check_databases(current, True)


def prepare(base, info):
    previous(base)
    require(shutil.disk_usage(base).free >= info["size"]*3 + 512*1024**2, "程序所在磁盘空间不足。")
    url = info["directory"]
    verify_signature(fetch(url+"SHA256SUMS.txt", 2048), fetch(url+"SHA256SUMS.txt.sig", 64), info)
    stage = Path(tempfile.mkdtemp(prefix=".canvasdesk-update-", dir=base))
    try:
        fetch(url+info["name"], info["size"], stage/"release.zip")
        new = unpack(stage, info)
        return dict(stage=stage.name, info=info, stamp=stamp(new))
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def paths(base, ticket):
    require(re.fullmatch(r"\.canvasdesk-update-[a-z0-9_]{8}", ticket["stage"]))
    stage = base/ticket["stage"]
    require(stage.is_dir() and stage.resolve() == stage)
    info = ticket["info"]
    require(version(info["latest"]) > version(info["current"]))
    new = stage/"new"
    if not MAC:
        new /= f"CanvasDesk-{info['latest']}-windows"
    require(new.resolve() == new and stamp(new) == ticket["stamp"])
    return stage, new


def backup(base, stage, current):
    """The retained copy also runs the installer, so Windows can unlock the live engine."""
    path = base/BACK
    previous(base)
    dest = stage/"backup"
    dest.mkdir()
    original = stamp(base)
    for name in payload_names():
        if (base/name).is_dir():
            shutil.copytree(base/name, dest/name, symlinks=True)
        else:
            shutil.copy2(base/name, dest/name)
    require(stamp(dest) == original)
    (dest/RECEIPT).write_text(json.dumps(dict(app="CanvasDesk", version=current, stamp=original)), "utf-8")
    if path.exists():
        path.rename(stage/"prior")
    try:
        dest.rename(path)
    except OSError:
        if (stage/"prior").exists():
            (stage/"prior").rename(path)
        raise


def swap(base, stage, new, expected, launch):
    saved = stage/"replaced"
    saved.mkdir()
    moves = []
    try:
        for name in payload_names():
            for src, dst in [(base/name, saved/name), (new/name, base/name)]:
                require(not dst.exists() and not dst.is_symlink())
                src.rename(dst)
                moves.append((src, dst))
        require(stamp(base) == expected["stamp"])
        check_package(base, expected["info"]["latest"])
        launch(base)
    except Exception:
        for src, dst in reversed(moves):
            dst.rename(src)
        raise


def handoff(base, root, ticket, parent):
    stage, new = paths(base, ticket)
    check_storage(root, base)
    backup(base, stage, ticket["info"]["current"])
    child = subprocess.Popen([host_at(base/BACK), "--install-client"], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=base,
                             env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    child.stdin.write(json.dumps(dict(ticket=ticket, root=str(root), parent=parent)).encode())
    child.stdin.close()


def wait_exit(pid):
    if MAC:
        for _ in range(150):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(.1)
        raise StorageError("程序仍在运行。")
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x100000, False, pid)
    if handle:
        try:
            require(kernel.WaitForSingleObject(ctypes.c_void_p(handle), 15000) == 0)
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    else:
        require(ctypes.get_last_error() == 87)


def relaunch(base):
    if MAC:
        subprocess.run(["/usr/bin/open","-n",base/"CanvasDesk.app"], check=True)
    else:
        subprocess.Popen([base/"CanvasDesk.exe"], cwd=base)


def install(request):
    """No HTTP or model tools. Started by the old native client after a normal shutdown."""
    base = Path(sys.executable).resolve().parents[5 if MAC else 2]
    require(host_at(base/BACK) == Path(sys.executable).resolve())
    ticket = request["ticket"]
    try:
        wait_exit(request["parent"])
        stage, new = paths(base, ticket)
        require(previous(base) == ticket["info"]["current"] and stamp(base) == stamp(base/BACK))
        check_storage(Path(request["root"]), base)
        swap(base, stage, new, ticket, relaunch)
        shutil.rmtree(stage, ignore_errors=True)
    except Exception:
        msg = "更新未完成。请退出所有版本，检查磁盘权限。如有需要，请从 CanvasDesk Rollback 取回上一版程序。项目数据未被替换。"
        if MAC:
            subprocess.run(["/usr/bin/osascript", "-e", 'display alert "CanvasDesk" message "' + msg + '"'])
        else:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, "CanvasDesk", 16)


def dispatch(root, request):
    try:
        runtime = Path(sys._MEIPASS)
        current = (runtime/"desktop-version.txt").read_text(encoding="utf-8").strip()
        public = (runtime/"desktop-channel.txt").read_text("ascii") == "public"
        action = request["action"]
        if action == "client-finish":
            require(public and request["ticket"]["info"]["current"] == current)
            handoff(base_dir(), root, request["ticket"], request["parent"])
            return {}
        info = latest(current, platform_id(), json.loads(fetch(API, 1024*1024)))
        if action == "client-check":
            info["note"] = "" if public else PROTECTED
            if public:
                try:
                    base = base_dir()
                    info["rollback"] = previous(base)
                    require(os.access(base, os.W_OK), "请将程序移至可写目录。")
                except StorageError as exc:
                    info["note"] = str(exc)
            info.pop("directory", None)
            return info
        require(public and action == "client-download", PROTECTED)
        require(info["available"] and info["sha256"] == request["sha256"] and info["latest"] == request["latest"],
                "发布版本已变动，请重新检查。")
        return prepare(base_dir(), info)
    except StorageError:
        raise
    except Exception as exc:
        raise StorageError("无法完成更新。请检查正式版文件、目录权限和可用空间。") from exc
