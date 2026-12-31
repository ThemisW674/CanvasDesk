"""Select by immutable project ID. Only modify a stopped store's private staging copy."""
from contextlib import closing
from pathlib import Path
import re
import shutil
import sqlite3

from desktop.storage import StorageError, read_db


def projects(source, current):
    with read_db(current/"catalog.db") as live, read_db(source/"catalog.db") as db:
        existing = dict(live.execute("SELECT id,engine FROM projects"))
        rows = []
        for pid,name,engine in db.execute("SELECT id,name,engine FROM projects ORDER BY rowid DESC"):
            if not isinstance(pid,str) or not re.fullmatch("[0-9a-f]{24}",pid):
                raise StorageError("项目编号无效。")
            versions = db.execute("SELECT count(*) FROM releases WHERE project=?",(pid,)).fetchone()[0]
            item = dict(id=pid,name=name,engine=engine,versions=versions,missing=pid not in existing)
            if engine!="sqlite" or existing.get(pid,engine)!=engine:
                item["error"] = "外部数据库需单独恢复" if engine!="sqlite" else "当前数据库类型不同"
            else:
                with read_db(source/(pid+".db")) as project:
                    item["pages"] = project.execute("SELECT count(*) FROM cd_pages").fetchone()[0]
            rows.append(item)
    return rows


def storage_keys(db, pid):
    return {pid, *(row[0] for row in db.execute("SELECT storage FROM releases WHERE project=?",(pid,)))}


def validate_ownership(source, current, pid):
    with read_db(source/"catalog.db") as src, read_db(current/"catalog.db") as dst:
        old, new = storage_keys(dst,pid), storage_keys(src,pid)
        for db in (src,dst):
            other = db.execute("SELECT id FROM projects WHERE id<>? UNION SELECT storage FROM releases WHERE project<>?",(pid,pid))
            if any(key in old|new for key, in other):
                raise StorageError("项目与其他项目共用数据库，已停止恢复。")
        if not dst.execute("SELECT 1 FROM projects WHERE id=?",(pid,)).fetchone():
            old.clear()
        if any((current/(key+".db")).exists() for key in new-old):
            raise StorageError("发现归属不明的同名数据库，已停止恢复。")
        return old,new


def replace_project(staged, source, item):
    pid = item["id"]
    old,new = validate_ownership(source,staged,pid)
    for key in old|new:
        if not re.fullmatch("[0-9a-f]{24}",key):
            raise StorageError("项目数据库编号无效。")
        path = staged/(key+".db")
        for suffix in ("-journal","-wal","-shm"):
            if Path(str(path)+suffix).exists():
                raise StorageError("项目库仍有未完成的写入，请检查后重试。")
        if key in new:
            shutil.copy2(source/path.name,path)
        else:
            path.unlink()
    with closing(sqlite3.connect((staged/"catalog.db").as_uri(),uri=True)) as db,db:
        db.execute("ATTACH DATABASE ? AS saved",((source/"catalog.db").as_uri()+"?mode=ro",))
        if item["missing"]:
            db.execute("""INSERT INTO projects(id,name,engine,created,application,block_library)
                SELECT id,name,engine,created,application,block_library FROM saved.projects WHERE id=?""",(pid,))
        else:
            db.execute("""UPDATE projects SET (name,application,block_library)=
                (SELECT name,application,block_library FROM saved.projects WHERE id=?) WHERE id=?""",(pid,pid))
        for table in ("releases","timers","source_documents","source_document_events"):
            if table.startswith("source_"):
                where, args = "scope=? OR scope GLOB ?", (pid,pid+"/v[0-9]*")
            else:
                where, args = "project=?", (pid,)
            db.execute(f"DELETE FROM main.{table} WHERE {where}",args)
            if table=="releases":
                # Earlier backups have no frozen environment. Match columns by name, also
                # when restoring a newer single project immediately after a full rollback.
                saved={r[1] for r in db.execute("PRAGMA saved.table_info(releases)")}
                current={r[1] for r in db.execute("PRAGMA main.table_info(releases)")}
                fields=["project","version","mode","storage","pages","created","block_library","application"]
                optional=["connectors","environment"]
                if not set(fields)<=saved&current or (saved|current)-set(fields+optional):
                    raise StorageError("发布记录版本不兼容，未恢复项目。")
                for key in optional:
                    if key in saved:
                        if key not in current:
                            db.execute(f"ALTER TABLE main.releases ADD COLUMN {key} TEXT")
                        fields.append(key)
                names=",".join(fields)
                db.execute(f"INSERT INTO main.releases({names}) SELECT {names} FROM saved.releases WHERE {where}",args)
            else:
                db.execute(f"INSERT INTO main.{table} SELECT * FROM saved.{table} WHERE {where}",args)
    # Existing access policy, accounts, sessions and audit records remain current.
    # For a missing project bring its own restrictions back, never stale login sessions.
    if item["missing"]:
        with closing(sqlite3.connect((staged/"accounts.db").as_uri(),uri=True)) as db,db:
            db.execute("ATTACH DATABASE ? AS saved",((source/"accounts.db").as_uri()+"?mode=ro",))
            for table in ("members","jobs","system_settings","system_install","sessions"):
                if db.execute(f"SELECT 1 FROM main.{table} WHERE project=?",(pid,)).fetchone():
                    raise StorageError("该项目仍有关联账号或权限，请先核对。")
                if table!="sessions":
                    db.execute(f"INSERT INTO main.{table} SELECT * FROM saved.{table} WHERE project=?",(pid,))
