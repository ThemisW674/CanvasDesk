"""Exclusive, versioned local project storage for the desktop host."""
from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile


# Independent of the app version. Bump before writing an incompatible schema or page format.
STORE_FORMAT = 1


class StorageError(Exception):
    pass


@contextmanager
def exclusive(folder):
    with (folder/".canvasdesk.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise StorageError("无法独占项目目录。请先在另一版本中选择「退出并停止后台」，再重试。") from exc
        yield  # Closing the handle releases the OS lock, including on process exit.


def read_db(path):
    return closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro", uri=True, timeout=2))


def check_databases(root, full):
    """Check before ProjectCenter can initialize tables or start scheduled work."""
    port = root/"port.txt"
    if port.is_symlink() or (port.exists() and not 0 <= int(port.read_text()) <= 65535):
        raise StorageError("存档端口配置无效。")
    if any(path.is_symlink() for path in root.glob("*.db")):
        raise StorageError("数据库不能指向其他目录，请检查项目存档。")
    with read_db(root/"catalog.db") as db:
        keys = {row[0] for row in db.execute("SELECT id FROM projects WHERE engine='sqlite'")}
        keys.update(row[0] for row in db.execute(
            "SELECT storage FROM releases JOIN projects ON projects.id=releases.project WHERE engine='sqlite'"))
    if any(not isinstance(key,str) or not re.fullmatch("[0-9a-f]{24}",key) for key in keys):
        raise StorageError("项目索引无效，请检查存档。")
    required = {"catalog.db", "accounts.db", *(key+".db" for key in keys)}
    if any(not (root/name).is_file() for name in required):
        raise StorageError("存档中缺少数据库，请先恢复完整数据目录。")
    for path in root.glob("*.db"):
        with read_db(path) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 0:
                raise StorageError("数据库版本不受支持。请用与此存档兼容的客户端打开。")
            if path.name == "accounts.db":
                db.execute("SELECT project,login FROM members LIMIT 0")
            if path.stem in keys:
                db.execute("SELECT id,schema_json,version FROM cd_pages LIMIT 0")
            if full and db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise StorageError("数据库完整性检查失败，请从备份恢复。")


def fingerprint(folder):
    """Cover both SQLite and attachments, including their relative names."""
    digest = hashlib.sha256()
    if folder.is_symlink() or not folder.is_dir():
        raise StorageError("找不到备份数据目录。")
    for path in sorted(folder.rglob("*"), key=lambda p:p.relative_to(folder).as_posix()):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise StorageError("数据目录内有链接或特殊文件，已停止操作。")
        if path.is_file() and path.name not in (".DS_Store","Thumbs.db"):
            digest.update(path.relative_to(folder).as_posix().encode("utf-8")+b"\0")
            with path.open("rb") as f:
                content = hashlib.sha256()
                for chunk in iter(lambda:f.read(1024*1024), b""):
                    content.update(chunk)
                digest.update(content.digest())
    return digest.hexdigest()


def snapshot(root, backups, previous, reason="version"):
    """Never publish a partial snapshot, or restore one automatically on rollback."""
    if backups.is_symlink() or any(p.is_symlink() for p in root.rglob("*") if backups not in p.parents):
        raise StorageError("存档目录含有符号链接，请检查数据目录和备份位置。")
    backups.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=backups) as temp:
        pending = Path(temp)
        data = pending/"Data"
        data.mkdir()
        for path in root.iterdir():
            if path == backups or path.name in (".canvasdesk.lock","desktop.log","storage.json",".canvasdesk-id"):
                continue
            if path.name.endswith((".db-shm",".db-wal",".db-journal")) or path.match("agent-*.json"):
                continue
            dest = data/path.name
            if path.is_dir():
                shutil.copytree(path,dest)
            elif path.suffix == ".db":
                with read_db(path) as source, closing(sqlite3.connect(dest)) as target:
                    source.backup(target)
            else:
                shutil.copy2(path,dest)
        check_databases(data, True)
        meta = {key:previous[key] for key in ("format","version")}
        (pending/"storage.json").write_text(json.dumps(meta), encoding="utf-8")
        info = {"reason":reason, "sha256":fingerprint(data)}
        (pending/"info.json").write_text(json.dumps(info), encoding="utf-8")
        final = backups/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        pending.rename(final)
        return final


def read_marker(marker):
    if marker.is_symlink():
        raise StorageError("存档版本记录不能是链接。")
    try:
        previous = json.loads(marker.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise StorageError("存档版本记录损坏，请检查 storage.json。") from exc
    if (not isinstance(previous,dict) or type(previous.get("format")) is not int
            or previous["format"] != STORE_FORMAT or not isinstance(previous.get("version"),str)):
        raise StorageError("存档格式与此版本不兼容。请使用可读取该格式的客户端，原数据已保留。")
    return previous


def save_marker(marker, value):
    with tempfile.NamedTemporaryFile(dir=marker.parent, delete=False) as pending:
        pending.write(json.dumps(value).encode("utf-8"))
        pending.flush()
        os.fsync(pending.fileno())
    Path(pending.name).replace(marker)


CUSTOM_FOLDER = "CanvasDesk 项目数据"


def active_directory(base, marker):
    if "directory" not in marker and "locationId" not in marker:
        return base
    value = marker.get("directory")
    key = marker.get("locationId")
    if not isinstance(value,str) or not isinstance(key,str) or not re.fullmatch("[0-9a-f]{32}",key):
        raise StorageError("项目数据位置记录损坏，请检查 storage.json。")
    path = Path(value)
    identity = path/".canvasdesk-id"
    if (not path.is_absolute() or path.name != CUSTOM_FOLDER or path.resolve() != path
            or not identity.is_file() or identity.is_symlink() or identity.read_text("utf-8") != key):
        raise StorageError("无法确认项目目录。请接回原磁盘并检查位置，未创建空项目库。")
    return path


@contextmanager
def open_store(root, version):
    if root.is_symlink():
        raise StorageError("项目目录不能是链接，请从数据管理选择保存位置。")
    root = root.resolve()
    profile = root.parent if root.name == "Data" and root.parent.name == "CanvasDesk" else root
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = profile/"storage.json"
    backups = profile/"Backups"
    with exclusive(profile):
        previous = None
        if marker.exists() or marker.is_symlink():
            previous = read_marker(marker)
            root = active_directory(root, previous)
        elif backups.exists():
            raise StorageError("已有备份但缺少存档版本记录，请检查 storage.json。")
        current = {**(previous or {}), "format":STORE_FORMAT, "version":version}
        if (root/"catalog.db").is_file():
            check_databases(root, False)
            if previous != current:
                snapshot(root, backups, previous or {"format":STORE_FORMAT,"version":"legacy"})
        elif previous or any(root.glob("*.db")):
            raise StorageError("找不到原项目索引。已停止启动，请检查数据目录或备份。")
        root.mkdir(mode=0o700, exist_ok=True)

        def ready():
            if previous != current:
                save_marker(marker, current)

        yield root, ready
