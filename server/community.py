"""Opt-in, isolated inbox for design submissions. There are no routes to a project or Git."""
import hmac
import json
import re
import sqlite3
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .designs import check_kit, fields, require
from .submission import MAX_BODY, content, encode, redact


class Inbox:
    def __init__(self, path, users, review=None, kit=None):
        self.kit = check_kit(kit) if kit else None
        require(len(encode(self.kit)) < MAX_BODY-1024, "团队包太大，请精简样板。")
        self.review = review
        self.path = path
        self.users = users
        require(isinstance(users, dict) and users and all(
            re.fullmatch("[a-z0-9_-]{2,40}", alias) and
            isinstance(u, dict) and u.get("role") in ("member", "reviewer") and
            re.fullmatch("[a-f0-9]{64}", u["key"]) for alias, u in users.items()))
        require(len({u["key"] for u in users.values()}) == len(users))
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS entries (
                  id INTEGER PRIMARY KEY, owner TEXT NOT NULL, ticket TEXT NOT NULL, kind TEXT NOT NULL,
                  title TEXT NOT NULL, payload TEXT NOT NULL, created INTEGER NOT NULL,
                  state TEXT NOT NULL DEFAULT 'waiting', verdict TEXT NOT NULL DEFAULT '', remark TEXT NOT NULL DEFAULT '',
                  UNIQUE(owner, ticket));
                CREATE TABLE IF NOT EXISTS history (
                  entry INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, created INTEGER NOT NULL);
            """)

    def request(self, key, req):
        require(isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key))
        actor = next((a for a, user in self.users.items() if hmac.compare_digest(user["key"], key)), None)
        if not actor:
            raise PermissionError
        admin = self.users[actor]["role"] == "reviewer"
        require(isinstance(req, dict))
        op = req.get("op")
        if op == "kit":
            fields(req, ("op",))
            return {"kit": self.kit}
        now = int(time.time())
        with closing(sqlite3.connect(self.path, timeout=4)) as db, db:
            db.row_factory = sqlite3.Row
            def audit(idx, action):
                db.execute("INSERT INTO history VALUES (?,?,?,?)", (idx, actor, action, now))

            if op == "list":
                fields(req, ("op", "scope"), ("before",))
                scope, before = req["scope"], req.get("before", 2**63-1)
                require(type(before) is int and 0 < before < 2**63)
                if scope == "mine":
                    where, args = "owner=?", (actor,)
                elif scope == "showcase":
                    where, args = "state='featured' AND kind='template'", ()
                elif scope == "review" and admin:
                    where, args = "state='waiting'", ()
                elif scope == "history" and admin:
                    where, args = "state!='waiting'", ()
                else:
                    raise PermissionError
                rows = db.execute("SELECT id,kind,title,created,state,owner,verdict,payload FROM entries WHERE "+where+
                                  " AND id<? ORDER BY id DESC LIMIT 41", (*args, before)).fetchall()
                entries = [dict(id=r["id"], kind=r["kind"], title=r["title"], state=r["state"],
                                created=r["created"], mine=r["owner"] == actor, verdict=r["verdict"]) for r in rows[:40]]
                if scope == "showcase":
                    for entry, row in zip(entries, rows):
                        design = json.loads(row["payload"])["design"]
                        units = design["pages"][design["home"]][:8]
                        entry["preview"] = dict(v=1, layout=design["layout"], theme=design["theme"], gap=design["gap"], home=0, pages=[
                            [dict(kind=b["kind"], span=b["span"]) for b in units]])
                return dict(entries=entries, more=len(rows) > 40, reviewer=admin, actor=actor)

            if op == "submit":
                fields(req, ("op", "ticket", "doc", "confirm"))
                ticket = req["ticket"]
                require(req["confirm"] is True and isinstance(ticket, str) and re.fullmatch("[0-9a-f]{32}", ticket))
                doc = content(req["doc"])
                require(doc == req["doc"], "文字尚需检查，请重新预览。")
                payload = encode(doc).decode()
                cur = db.execute("""INSERT INTO entries(owner,ticket,kind,title,payload,created)
                                    VALUES(?,?,?,?,?,?) ON CONFLICT(owner,ticket) DO NOTHING""",
                                 (actor, ticket, doc["kind"], doc["title"], payload, now))
                row = db.execute("SELECT id,state,payload FROM entries WHERE owner=? AND ticket=?", (actor, ticket)).fetchone()
                require(row["payload"] == payload, "此稿件已经提交，请另存新稿。")
                if cur.rowcount:
                    audit(row["id"], "submit")
                return dict(id=row["id"], state=row["state"])

            idx = req.get("id")
            require(type(idx) is int and 0 < idx < 2**63)
            if op not in ("detail", "inspect"):
                db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM entries WHERE id=?", (idx,)).fetchone()
            mine = bool(row and row["owner"] == actor)
            if not row or not (mine or admin or row["state"] == "featured"):
                raise PermissionError
            if op == "detail":
                fields(req, ("op", "id"))
                return dict(id=idx, mine=mine, reviewer=admin, doc=content(json.loads(row["payload"])),
                            author=row["owner"] if admin else "", state=row["state"], verdict=row["verdict"], remark=row["remark"] if mine or admin else "")
            if op == "withdraw" and mine:
                fields(req, ("op", "id", "confirm"))
                require(req["confirm"] is True and row["state"] in ("waiting", "featured"))
                db.execute("UPDATE entries SET state='withdrawn' WHERE id=?", (idx,))
                audit(idx, "withdraw")
                return {"state": "withdrawn"}
            if not admin or mine:
                raise PermissionError
            if op == "inspect":
                fields(req, ("op", "id", "confirm"))
                require(row["state"] == "waiting" and req["confirm"] is True)
                if not self.review:
                    raise RuntimeError("需要在收件端开启审核模型。")
                try:
                    # Review immutable server-side content. The sender cannot supply a verdict.
                    report = self.review(content(json.loads(row["payload"])))
                    verdict = report["verdict"]
                    require(verdict in ("pass", "review"))
                except (ValueError, TypeError, KeyError):
                    raise RuntimeError("请检查收件端的 AI 连接。") from None
                cursor = db.execute("UPDATE entries SET verdict=? WHERE id=? AND state='waiting'",
                                    (verdict, idx))
                require(cursor.rowcount == 1, "稿件状态已改变。")
                audit(idx, "ai-"+verdict)
                return {"verdict": verdict, "reason": redact(report["reason"], 160, True)}
            if op == "decide":
                fields(req, ("op", "id", "state", "remark", "confirm"))
                state = req["state"]
                require(req["confirm"] is True and row["state"] in ("waiting", "featured"), "请刷新投稿状态。")
                if state == "featured":
                    require(row["state"] == "waiting" and row["kind"] == "template" and row["verdict"] == "pass",
                            "只有独立审核者复检通过的设计才可展示。")
                elif state == "done":
                    require(row["kind"] != "template" and row["state"] == "waiting")
                else:
                    require(state == "returned")
                remark = redact(req["remark"], 320)
                require(state != "returned" or remark, "请说明退回原因。")
                db.execute("UPDATE entries SET state=?,remark=? WHERE id=?", (state, remark, idx))
                audit(idx, state)
                return {"state": state}
            raise ValueError("未知操作。")


def listen(inbox, port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/v1/community":
                return self.send_error(404)
            if self.headers.get_content_type() != "application/json" or self.headers.get("Origin"):
                return self.send_error(403)
            key = self.headers.get("Authorization", "")
            if not re.fullmatch(r"Bearer [a-f0-9]{64}", key):
                return self.send_error(401)
            try:
                self.connection.settimeout(10)
                n = int(self.headers.get("Content-Length", "0"))
                require(0 < n <= MAX_BODY)
                result = inbox.request(key[7:], json.loads(self.rfile.read(n)))
                status, body = 200, encode(result)
            except PermissionError:
                status, body = 403, encode({"error": "当前投稿身份无权执行此操作。"})
            except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
                status, body = 400, encode({"error": "请求未通过检查，请核对投稿状态、说明和复检结果。"})
            except RuntimeError:
                status, body = 422, encode({"error": "请检查收件端审核设置。"})
            except (OSError, sqlite3.Error):
                status, body = 503, encode({"error": "收件服务暂不可用。"})
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
