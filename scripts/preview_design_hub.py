"""Disposable CanvasDesk design gallery with isolated editors and a fake AI. Never opens the installed profile."""
import argparse
import json
import secrets
import sys
import tempfile
import threading
import webbrowser
from contextlib import ExitStack, closing, contextmanager
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import community, designs, submission
from server.projects import ProjectCenter


def demo_reply(store, provider, messages):
    info = json.loads(messages[-1]["content"])
    flag = "待脱敏" in info["描述"] or "待脱敏" in info["标题"]
    return json.dumps(dict(verdict="review" if flag else "pass",
                           title="示例 · "+info["标题"][:50],
                           note="用途或问题　"+info["描述"][:600]+"\n涉及页面　"+str(len(info["页面"]))+" 页\n验收　待补充",
                           reason="模拟复检建议退回" if flag else "模拟复检完成，仍需人工确认"))


@contextmanager
def sandbox():
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="cd-hub-")))
        stack.enter_context(patch.object(BaseHTTPRequestHandler, "log_request", lambda *a: None))
        stack.enter_context(patch("server.model_client.reply", demo_reply))
        # This disposable, localhost-only demonstration also exercises the dormant tools.
        stack.enter_context(patch("server.community_outbox.SUBMISSIONS_ENABLED", True))

        def start(server):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.shutdown)
            return "http://127.0.0.1:"+str(server.server_port)

        roles = ("author", "reader", "reviewer")
        users = {k:dict(key=secrets.token_hex(32), role="reviewer" if k=="reviewer" else "member") for k in roles}
        inbox = community.Inbox(root/"inbox.sqlite3", users,
                                lambda doc:submission.inspect_draft(None, "cli", doc, reviewer=True), designs.bundled())
        addr = start(stack.enter_context(community.listen(inbox)))
        clients = {}
        for role in (*roles, "offline"):
            center = stack.enter_context(closing(ProjectCenter(root/role, 0)))
            center.stop_timers.set()
            center.community_demo = True
            center.community_profile = dict(url=addr, key=users[role]["key"]) if role in users else None
            start(center.main)
            clients[role] = center
        yield clients


def sample_project(center, folder):
    """Attach the signed optional renderers to one disposable project only."""
    def post(path, data):
        status, _, raw = center.route(None, "POST", path, json.dumps(data).encode())
        if status not in (200, 201):
            raise ValueError("无法创建演练，请检查样板和签名库。")
        return json.loads(raw)

    revision = post("/design-hub", dict(op="mount", revision="", kit="builtin", confirm=True))["revision"]
    project = post("/projects", dict(name="项目交付演练", engine="sqlite", demo=True, confirm=True,
                                     gallery=dict(kit="delivery"), revision=revision))
    files = {p.name:p.read_text("utf-8") for p in folder.iterdir()
             if p.is_file() and not p.is_symlink() and not p.name.startswith(".")}
    post("/p/"+project["id"]+"/edit/library", dict(confirm=True, current=dict(repo="local/desktop", files=files)))
    return project["url"]+"edit"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--library", type=Path, help="Optional signed samples for the author's temporary workspace")
    args = parser.parse_args()
    with sandbox() as clients, ExitStack() as services:
        urls = {k:v.home for k,v in clients.items()}
        if args.library:
            urls["author"] = sample_project(clients["author"], args.library)
        if args.open:
            for k, label in zip(urls, ("作者", "其他成员", "审核员", "离线")):
                print(label, urls[k]+"#gallery")
            from scripts.start_gallery_relay import listen
            demo = services.enter_context(listen(get_kit=designs.bundled))
            threading.Thread(target=demo.serve_forever, daemon=True).start()
            services.callback(demo.shutdown)
            print("演示中转", "http://127.0.0.1:"+str(demo.server_port))
            print("仅供本机演练。选「联网获取 → 指定中转」，粘贴上面的演示中转地址。演示中转读取内置样板，GitHub 直连会访问公网。")
            print("仅供虚构样例。模型为替身，输入「待脱敏」可模拟退回。")
            if args.library:
                print("作者页已预载项目交付、18 条虚构记录与签名进阶库。可从「积木样板」直接插入。")
            print("审核员先打开「我的提交 → 查看团队提交」，再进入「审核」。")
            print("试用结束请关闭以上页面，回到这里按回车清除临时数据。", flush=True)
            webbrowser.open(urls["author"]+"#gallery")
        else:
            print(json.dumps(urls), flush=True)
        sys.stdin.readline()


if __name__ == "__main__":
    main()
