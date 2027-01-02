"""Native-only data management. No project HTTP route or scheduled restore."""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import tempfile

from desktop.storage import (CUSTOM_FOLDER, StorageError, active_directory, check_databases,
                             exclusive, fingerprint, read_db, read_marker, save_marker, snapshot)
from desktop.project_restore import projects, replace_project, validate_ownership


def backup_time(name):
    return datetime.strptime(name,"%Y%m%d-%H%M%S-%f").strftime("%Y-%m-%d %H:%M:%S")


def backup_entry(folder, verify=False):
    if folder.is_symlink() or not re.fullmatch(r"\d{8}-\d{6}-\d{6}",folder.name):
        raise StorageError("备份标识无效。")
    stamp = backup_time(folder.name)
    data, info = folder/"Data", folder/"info.json"
    if data.is_symlink() or info.is_symlink() or (data/"catalog.db").is_symlink():
        raise StorageError("备份目录不能包含链接。")
    meta = read_marker(folder/"storage.json")
    extra = json.loads(info.read_text("utf-8")) if info.exists() else {}
    if not isinstance(extra,dict):
        raise StorageError("备份记录损坏。")
    check_databases(data, verify)
    with read_db(data/"catalog.db") as db:
        count = db.execute("SELECT count(*) FROM projects").fetchone()[0]
    entry = dict(id=folder.name, time=stamp,
                 version=meta["version"], projects=count, reason=extra.get("reason","version"))
    if verify:
        entry["sha256"] = fingerprint(data)
        if info.exists() and entry["sha256"] != extra.get("sha256"):
            raise StorageError("备份校验值不符，无法恢复。")
    return entry


def history(backups):
    result = []
    if backups.is_symlink():
        raise StorageError("备份目录不能是链接。")
    if backups.exists():
        for item in sorted(backups.iterdir(),reverse=True):
            if not re.fullmatch(r"\d{8}-\d{6}-\d{6}",item.name):
                continue
            try:
                result.append(backup_entry(item))
            except (StorageError,OSError,ValueError,sqlite3.Error) as exc:
                error = str(exc) if isinstance(exc,StorageError) else "无法读取或文件不完整"
                try:
                    stamp = backup_time(item.name)
                except ValueError:
                    stamp = item.name
                result.append(dict(id=item.name,time=stamp,error=error))
    return result


def plan(base, root, request):
    action = request["action"]
    backups = base.parent/"Backups"
    if action in ("restore","projects","project"):
        key = request["id"]
        if not re.fullmatch(r"\d{8}-\d{6}-\d{6}",key) or backups.is_symlink():
            raise StorageError("请选择本机备份列表中的记录。")
        item = backup_entry(backups/key, action!="projects")
        if action!="restore":
            source = backups/key/"Data"
            rows = projects(source,root)
            if action=="projects":
                return dict(projects=rows)
            selected = next((row for row in rows if row["id"]==request["project"]),None)
            if not selected or selected.get("error"):
                raise StorageError("请选择此备份中的本机 SQLite 项目。")
            validate_ownership(source,root,selected["id"])
            return dict(action=action,source=str(root),backup=item,project=selected)
        return dict(action=action, source=str(root), backup=item)
    if action not in ("move","default"):
        raise StorageError("未知存储操作。")
    target = base
    if action=="move":
        parent = Path(request["folder"])
        if not parent.is_absolute() or not parent.is_dir():
            raise StorageError("请选择可用的本地目录。")
        target = parent.resolve()/CUSTOM_FOLDER
        if base.parent in target.parents or any(p.suffix.lower()==".app" for p in target.parents):
            raise StorageError("请选择应用和存档目录之外的位置。")
    if target==root or root in target.parents or target in root.parents:
        raise StorageError("请在当前项目目录之外选择新位置。")
    if os.path.lexists(target):
        raise StorageError("目标已存在，不能覆盖。请另选一个文件夹。")
    if not os.access(target.parent,os.W_OK):
        raise StorageError("目标目录不可写，请选择其他位置。")
    parent_stat = target.parent.stat()
    return dict(action=action,source=str(root),target=str(target),
                volume=parent_stat.st_dev,parentId=parent_stat.st_ino)


def replace_data(base, root, marker, operation):
    """Stage and verify on the target volume before changing the active folder."""
    backups = base.parent/"Backups"
    single = operation["action"]=="project"
    restoring = single or operation["action"]=="restore"
    target = root if restoring else Path(operation["target"])
    check_databases(root,True)
    before = snapshot(root,backups,marker,operation["action"] if restoring else "move")
    source = backups/operation["backup"]["id"] if restoring else before
    checksum = operation["backup"]["sha256"] if restoring else json.loads((before/"info.json").read_text())["sha256"]
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".canvasdesk-") as temp:
        staged = Path(temp)/"Data"
        origin = root if single else source/"Data"
        shutil.copytree(origin,staged,symlinks=True)
        if single:
            if fingerprint(staged)!=fingerprint(root):
                raise StorageError("本机项目在复制期间发生了变化，已停止恢复。")
            replace_project(staged,source/"Data",operation["project"])
        if fingerprint(source/"Data" if single else staged)!=checksum:
            raise StorageError("数据复制校验失败，已取消操作。")
        # Older snapshots may predate personal settings.
        if restoring and not single:
            for name in ("trial-drafts.json", "toolbar-preferences.json", "library-hidden.json", "ai-edit-rules.json", "part-presets.json", "icon-library.json", "design-hub.json"):
                if not (staged/name).exists() and (root/name).is_file():
                    shutil.copy2(root/name, staged/name)
        check_databases(staged,True)
        updated = {k:marker[k] for k in ("version","format")}
        if target!=base:
            location = marker["locationId"] if restoring else secrets.token_hex(16)
            (staged/".canvasdesk-id").write_text(location,"utf-8")
            updated.update(directory=str(target),locationId=location)
        # Keep the original on its own volume during a move. A restore has a verified local snapshot.
        saved = root.with_name(root.name+("-恢复前-" if restoring else "-迁移前-")+before.name)
        if os.path.lexists(saved) or (not restoring and os.path.lexists(target)):
            raise StorageError("目标已被占用，未切换目录。")
        if restoring:
            root.rename(saved)
            try:
                staged.rename(target)
            except BaseException:
                saved.rename(root)
                raise
            shutil.rmtree(saved,ignore_errors=True)
        else:
            staged.rename(target)
            try:
                save_marker(base.parent/"storage.json",updated)
            except OSError:
                target.rename(staged)
                raise
            try:
                root.rename(saved)
            except OSError:
                save_marker(base.parent/"storage.json",marker)
                target.rename(staged)
                raise


def manage(base, request):
    """Read-only while the editor is open. Apply only once, after its host has exited."""
    if base.is_symlink():
        raise StorageError("项目目录不能是链接。")
    base = base.resolve()
    fixed = base.name=="Data" and base.parent.name=="CanvasDesk"
    profile = base.parent if fixed else base
    marker = profile/"storage.json"
    action = request["action"]
    if action=="path":
        return dict(path=str(active_directory(base,read_marker(marker))))
    if not fixed:
        raise StorageError("当前为旧便携存档。请先按桌面说明迁入固定数据目录。")
    if action=="apply":
        with exclusive(profile):
            meta = read_marker(marker)
            root = active_directory(base,meta)
            approved = request["approved"]
            if plan(base,root,request["request"])!=approved:
                raise StorageError("数据位置或备份已变化，请重新确认。")
            replace_data(base,root,meta,approved)
            return dict(ok=True)
    root = active_directory(base,read_marker(marker))
    if action=="list":
        backups = profile/"Backups"
        return dict(path=str(root),custom=root!=base,backups=str(backups),history=history(backups))
    return plan(base,root,request)
