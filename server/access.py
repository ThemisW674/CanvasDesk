"""Project-scoped identities and audit. Kept outside the publishable project database."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .app import _json_response
from .db import utc_now_iso
from . import policy

RIGHTS = ("write", "export", "service", "flow", "approve", "audit")
ADMIN = "管理员"
LOCAL = dict(login="本机管理员", job=ADMIN, dept="本机", permissions=[*RIGHTS,"admin"], team=False)


def password_digest(password, salt):
    if not isinstance(password,str) or not 10 <= len(password) <= 192:
        raise ValueError("密码需要 10 至 192 个字符。")
    return hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()


def fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Directory:
    def __init__(self, root):
        self.path=Path(root) / "accounts.db"
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS members(project TEXT,login TEXT,dept TEXT,job TEXT,
                    salt TEXT,digest TEXT,active INTEGER,PRIMARY KEY(project,login));
                CREATE TABLE IF NOT EXISTS jobs(project TEXT,name TEXT,rights TEXT,PRIMARY KEY(project,name));
                CREATE TABLE IF NOT EXISTS system_install(project TEXT PRIMARY KEY,version INTEGER);
                CREATE TABLE IF NOT EXISTS system_settings(project TEXT PRIMARY KEY,revision INTEGER,config TEXT);
                CREATE TABLE IF NOT EXISTS sessions(project TEXT,token TEXT PRIMARY KEY,login TEXT,expires INTEGER);
                CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,project TEXT,at TEXT,actor TEXT,
                    action TEXT,target TEXT,status INTEGER);
                CREATE INDEX IF NOT EXISTS events_by_project ON events(project,id);
            """)

    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        db.row_factory=sqlite3.Row
        return db

    def enabled(self,pid):
        with closing(self.connect()) as db:
            return bool(db.execute("SELECT 1 FROM members WHERE project=? LIMIT 1",(pid,)).fetchone())

    def audit(self,pid,actor,action,target,status):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO events(project,at,actor,action,target,status) VALUES(?,?,?,?,?,?)",
                       (pid,utc_now_iso(),actor,action[:120],target[:150],status))

    def identity(self,pid,token):
        if not self.enabled(pid):
            return LOCAL
        with closing(self.connect()) as db:
            row=db.execute("""SELECT m.login,m.dept,m.job,j.rights FROM members m
                JOIN sessions s USING(project,login) JOIN jobs j ON j.project=m.project AND j.name=m.job
                WHERE s.project=? AND s.token=? AND s.expires>? AND m.active=1""",
                (pid,fingerprint(token),time.time())).fetchone()
            if row:
                return dict(login=row["login"],dept=row["dept"],job=row["job"],team=True,
                            permissions=json.loads(row["rights"]))

    def settings(self,pid):
        with closing(self.connect()) as db:
            return policy.load(db,pid)

    def start(self,pid,password):
        salt=secrets.token_hex(16)
        digest=password_digest(password,salt)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM members WHERE project=?",(pid,)).fetchone():
                raise ValueError("项目已启用团队模式。")
            db.executemany("INSERT INTO jobs VALUES(?,?,?)",[
                (pid,ADMIN,json.dumps(LOCAL["permissions"])),(pid,"只读成员","[]"),
                (pid,"业务经办",'["write","export","flow"]'),(pid,"独立复核",'["approve","audit"]')])
            db.execute("INSERT INTO members VALUES(?,?,?,?,?,?,1)",(pid,"admin","管理组",ADMIN,salt,digest))

    def login(self,pid,data):
        name=str(data.get("login",""))[:40]
        with closing(self.connect()) as db, db:
            recent=db.execute("SELECT COUNT(*) FROM events WHERE project=? AND actor=? AND action='登录' AND status=401 AND at>=?",
                              (pid,name,time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(time.time()-60)))).fetchone()[0]
            if recent>=8:
                raise ValueError("短时间内尝试次数过多，请稍后再试。")
            row=db.execute("SELECT * FROM members WHERE project=? AND login=? AND active=1",(pid,name)).fetchone()
            try:
                actual=password_digest(data.get("password"),row["salt"] if row else "00"*16)
            except ValueError:
                return None
            if not row or not hmac.compare_digest(actual,row["digest"]):
                return None
            token=secrets.token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)",(pid,fingerprint(token),name,int(time.time())+28800))
            return token

    def manage(self,pid,action,data):
        with closing(self.connect()) as db, db:
            if action=="policy":
                policy.update(db,pid,data)
            elif action=="job":
                job=str(data.get("job","")).strip()
                rights=data.get("permissions",[])
                if (not 1<=len(job)<=30 or job==ADMIN or not isinstance(rights,list)
                        or not set(rights)<=set(RIGHTS)):
                    raise ValueError("检查岗位名和授权项。")
                db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?)",(pid,job,json.dumps(rights)))
                db.execute("DELETE FROM sessions WHERE project=? AND login IN (SELECT login FROM members WHERE project=? AND job=?)",(pid,pid,job))
            elif action=="member":
                name,dept,job=(str(data.get(k,"")).strip() for k in ("login","dept","job"))
                if not re.fullmatch(r"[\w.-]{1,40}",name) or name.casefold()=="admin" or not 1<=len(dept)<=40:
                    raise ValueError("请填写账号和部门，admin 为保留账号。")
                if job==ADMIN or not db.execute("SELECT 1 FROM jobs WHERE project=? AND name=?",(pid,job)).fetchone():
                    raise ValueError("请选择普通岗位。")
                old=db.execute("SELECT * FROM members WHERE project=? AND login=?",(pid,name)).fetchone()
                if bool(old)!=bool(data.get("editing")):
                    raise ValueError("账号已存在或已变更，请重新选择。")
                if old and not data.get("password"):
                    salt,digest=old["salt"],old["digest"]
                else:
                    salt=secrets.token_hex(16)
                    digest=password_digest(data.get("password"),salt)
                db.execute("INSERT OR REPLACE INTO members VALUES(?,?,?,?,?,?,?)",(pid,name,dept,job,salt,digest,int(data.get("active") is True)))
                db.execute("DELETE FROM sessions WHERE project=? AND login=?",(pid,name))
            elif action=="password":
                salt=secrets.token_hex(16)
                db.execute("UPDATE members SET salt=?,digest=? WHERE project=? AND login='admin'",
                           (salt,password_digest(data.get("password"),salt),pid))
                db.execute("DELETE FROM sessions WHERE project=? AND login='admin'",(pid,))
            else:
                raise ValueError("无此管理操作。")

    def team(self,pid,who,method,endpoint,body,token,set_cookie):
        data=json.loads(body or b"{}") if method=="POST" else {}
        if not isinstance(data,dict):
            return _json_response(400,{"error":"无效请求。"})
        actor=who["login"] if who else "访客"
        action=endpoint.split("/")[-1]
        def result(status,info):
            if method=="POST":
                target=data.get("job") if action=="job" else data.get("login","")
                if action=="policy":
                    target=str(data.get("kind"))+"/"+str(data.get("key"))+(" 删除" if data.get("remove") else " 保存")
                self.audit(pid,str(target)[:40] if action=="login" else actor,"登录" if action=="login" else action,str(target),status)
            return _json_response(status,info)
        try:
            if method=="POST" and action=="login":
                session=self.login(pid,data)
                if not session:
                    return result(401,{"error":"账号或密码无效。"})
                set_cookie(session)
                return result(200,{"ok":True})
            if not who:
                return result(401,{"error":"请先登录。"})
            rights=who["permissions"]
            if method=="POST" and action=="logout":
                with closing(self.connect()) as db, db:
                    db.execute("DELETE FROM sessions WHERE token=?",(fingerprint(token),))
                set_cookie("")
                return result(200,{"ok":True})
            if method=="GET" and action=="context":
                return result(200,{k:who[k] for k in ("login","job","dept","team","permissions","groups","portfolios","params")})
            if method=="GET" and action=="events" and "audit" in rights:
                with closing(self.connect()) as db:
                    rows=db.execute("SELECT at,actor,action,target,status FROM events WHERE project=? ORDER BY id DESC LIMIT 200",(pid,))
                    return result(200,{"events":[dict(r) for r in rows]})
            if "admin" not in rights:
                return result(403,{"error":"需要管理员权限。"})
            if method=="GET" and action=="policy":
                return result(200,self.settings(pid))
            if method=="GET" and action=="team":
                with closing(self.connect()) as db:
                    users=[dict(r) for r in db.execute("SELECT login,dept,job,active FROM members WHERE project=? ORDER BY login",(pid,))]
                    jobs={r["name"]:json.loads(r["rights"]) for r in db.execute("SELECT * FROM jobs WHERE project=?",(pid,))}
                return result(200,dict(members=users,jobs=jobs))
            if method!="POST" or data.get("confirmed") is not True:
                return result(400,{"error":"请确认授权范围。"})
            if action=="enable":
                self.start(pid,data.get("password"))
                set_cookie(self.login(pid,dict(login="admin",password=data["password"])))
            else:
                self.manage(pid,action,data)
            return result(200,{"ok":True})
        except (TypeError, ValueError, KeyError) as exc:
            return result(400,{"error":str(exc)})


def permitted(who,view,suffix,method,data):
    rights=who["permissions"]
    if suffix=="/api/v1/audit" and method=="DELETE" and who["team"]:
        return False
    if "admin" in rights:
        return True
    if view in ("edit","publish") or suffix=="/package":
        return False
    if suffix and suffix.startswith("/api/v1/services/"):
        return "export" in rights and "api:"+suffix.split("/")[-1] not in who.get("blocked",())
    if suffix and suffix.startswith("/api/v1/actions/") and "action:"+suffix.split("/")[-1].replace(
        "write:issuance.","write:projects.") in who.get("blocked",()):
        return False
    if method=="GET":
        if suffix and re.fullmatch(r"/api/v1/media/im_[a-f0-9]{32}",suffix):
            return True  # The project media handler also verifies page access.
        if suffix and re.fullmatch(r"/api/v1/flows/cards(?:/[a-f0-9]{20})?",suffix):
            return bool({"flow","approve","audit"}.intersection(rights))
        if suffix in ("/api/v1/audit","/api/v1/capabilities/reviews","/api/v1/capabilities/workflow/history"):
            return "audit" in rights
        return suffix in ("",None,"/library","/application","/api/v1/health","/api/v1/datasources","/api/v1/pages",
                          "/api/v1/assets","/api/v1/plugins","/api/v1/ai/config","/api/v1/actions","/api/v1/models","/api/v1/flows")
    if method!="POST" or not suffix:
        return False
    if re.fullmatch(r"/api/v1/ledger/[\w-]+",suffix) or re.fullmatch(r"/api/v1/datasources/[\w-]+/query",suffix):
        return True
    if suffix.endswith(("/csv","/xlsx")):
        return "export" in rights
    if suffix.startswith("/api/v1/flows/"):
        return not suffix.endswith("/schedule") and ("approve" if suffix.endswith("/approve") else "flow") in rights
    if suffix=="/api/v1/capabilities/docx-text":
        return True
    if suffix=="/api/v1/capabilities/extract":
        return not data.get("preferAi") or "service" in rights
    if suffix=="/api/v1/blocks/run":
        return "service" in rights and "write" in rights
    if suffix.startswith("/api/v1/plugins/"):
        return bool(re.fullmatch(r"/api/v1/plugins/[\w.:-]+/actions/[\w.:-]+",suffix)) and "service" in rights and "write" in rights
    if suffix=="/api/v1/capabilities/workflow/transition":
        return "approve" in rights
    return "write" in rights and (suffix=="/api/v1/capabilities/reviews" or suffix.startswith(("/api/v1/models/","/api/v1/actions/")))


def login_page():
    return 200,"text/html; charset=utf-8",Path(__file__).with_name("login.html").read_bytes()
