"""Interactive first run for one exported application, never for the builder."""
import argparse
import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
import time
import threading

from . import access
from .db import ROOT_DIR
from .runtime import Runtime

HOST = "127.0.0.1"
ORIGINAL = "CANVASDESK_ORIGINAL_DATABASE"
ADMIN = "CANVASDESK_ADMIN_PASSWORD"


def data_root(project, profile):
    if os.getenv("CANVASDESK_DATA"):
        return Path(os.environ["CANVASDESK_DATA"]).expanduser().resolve()
    parent = (Path(os.environ.get("LOCALAPPDATA",Path.home())) if sys.platform=="win32" else
              Path.home()/("Library/Application Support" if sys.platform=="darwin" else ".local/share"))
    return parent/"CanvasDesk Projects"/project/profile


def required(release, root):
    fields = {}
    if release["mode"]=="link":
        fields[ORIGINAL] = "原项目数据库 · "+release["engine"]+" URI"
    if release.get("protected") and not access.Directory(root).enabled(release["id"]):
        fields[ADMIN] = "首次管理员密码 · 10 至 192 个字符"
    for item in release.get("connectors") or []:
        if item.get("credentialEnv"):
            fields[item["credentialEnv"]] = item["name"]+" · 认证值"
    return fields


def form(release, fields, profile, port):
    inputs = "".join('<label>'+html.escape(title)+'<input type="password" autocomplete="off" name="'+
                     html.escape(key)+'" required maxlength="4096"></label>' for key,title in fields.items())
    return ("""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>应用设置</title>
<style>
*{box-sizing:border-box}body{background:#eef2f6;color:#202c40;font:15px/1.65 system-ui;margin:0}
main{max-width:490px;margin:8vh auto;padding:29px;background:#ffffffed;box-shadow:0 12px 56px #28395412;border-radius:24px}
h1{margin:4px 0;font-size:24px;overflow-wrap:anywhere}small,p{color:#57677c}label{display:block;margin:14px 0;font-size:14px}
input,button{display:block;width:100%;border:0;background:#f0f4f9;padding:12px;border-radius:12px;font:inherit}
input{margin-top:5px}button{background:#1467d8;color:white;cursor:pointer}#msg{color:#af4533}
</style><main><small>应用设置　·　"""+("正式环境" if profile=="live" else "测试环境")+
            "　·　v"+str(int(release["version"]))+"</small><h1>"+html.escape(release["name"])+
            '</h1><p>本机运行。'+("与原项目共用业务数据，增删改都会同步。" if release["mode"]=="link" else
            "业务数据保存在此环境的独立目录。")+
            '定时任务须在运行中心单独启用。凭据仅本次使用，端口保存在本机。</p><form method="post">'+
            '<label>本机端口 · 0 自动分配<input type="number" min="0" max="65535" name="port" required value="'+
            str(int(port))+'"></label>'+inputs+"""<p id="msg" role="status"></p><button>确认并打开应用</button>
</form></main><script>
const key=location.hash.slice(1);history.replaceState(null,'','/');
const f=document.forms[0],msg=document.querySelector('#msg');
f.onsubmit=async e=>{
 e.preventDefault();f.querySelector('button').disabled=true;msg.textContent='正在核对运行环境…';
 try{
 const r=await fetch('/apply',{method:'POST',headers:{'X-Setup':key,'Content-Type':'application/json'},
 body:JSON.stringify(Object.fromEntries(new FormData(f)))});
 const v=await r.json();if(!r.ok)throw Error(v.error);f.reset();location.replace(v.url);
 }catch(err){msg.textContent=err.message;f.querySelector('button').disabled=false}
};
</script></html>""").encode()


def wizard(release, fields, profile, port, start, show, closed=None):
    token = secrets.token_urlsafe(32)
    page = form(release,fields,profile,port)
    result = []

    class Setup(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self, status, value):
            raw = value if isinstance(value,bytes) else json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8" if isinstance(value,bytes) else "application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path!="/" or self.headers.get("Host")!=host:
                return self.reply(404,{})
            self.reply(200,page)

        def do_POST(self):
            if (self.path!="/apply" or self.headers.get("Host")!=host or self.headers.get("Origin")!="http://"+host
                    or self.headers.get("X-Setup")!=token):
                return self.reply(403,{})
            try:
                size = int(self.headers.get("Content-Length","0"))
                if not 0<size<=65536:
                    raise ValueError
                values = json.loads(self.rfile.read(size))
                if not isinstance(values,dict) or set(values)!=set(fields)|{"port"}:
                    raise ValueError
                chosen = int(values.pop("port"))
                if not 0<=chosen<=65535 or any(not isinstance(v,str) or not v.strip() or len(v)>4096 or
                                               any(c in v for c in "\r\n\0") for v in values.values()):
                    raise ValueError
                if ADMIN in values and not 10<=len(values[ADMIN])<=192:
                    raise ValueError
                result.append(start(chosen,values))
            except Exception:
                return self.reply(400,{"error":"请检查端口、版本、数据库与管理员密码，或核对数据目录。"})
            self.reply(200,{"url":address(result[0])})

    with HTTPServer((HOST,0),Setup) as listener:
        host = HOST+":"+str(listener.server_port)
        listener.timeout=1
        show("http://"+host+"/#"+token)
        until=time.monotonic()+900
        while not result and time.monotonic()<until and not (closed and closed.is_set()):
            listener.handle_request()
    return result[0] if result else None


def address(app):
    return f"http://{HOST}:{app.main.server_port}/"


def main(show=None,closed=None):
    if not show:
        import webbrowser
        show=webbrowser.open
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile",choices=("live","test"),default="live")
    parser.add_argument("--port",type=int)
    parser.add_argument("--setup",action="store_true")
    parser.add_argument("--check-upgrade",action="store_true")
    parser.add_argument("--rollback-from",type=int)
    parser.add_argument("--confirm",action="store_true")
    args = parser.parse_args()
    release = json.loads((ROOT_DIR/"release.json").read_text("utf-8"))
    root = data_root(release["id"],args.profile)
    if args.check_upgrade or args.rollback_from is not None:
        from . import migrations
        from .runtime import open_store, installation_lock
        if args.check_upgrade:
            print(json.dumps(migrations.preview(root,release),ensure_ascii=False,indent=2))
            return
        with installation_lock(root):
            report=migrations.preview(root,release)
            print(json.dumps(report,ensure_ascii=False,indent=2))
            if not args.confirm or report["blockers"] or report["current"]!=args.rollback_from:
                raise RuntimeError("请先核对环境与版本，并明确确认回退。")
            open_store(root,release,rollback_from=args.rollback_from)
        print("回退完成。业务记录保留，请重新确认运行计划。")
        return
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    os.environ["CANVASDESK_DATA"]=str(root)
    settings = root/"launch.json"
    saved = json.loads(settings.read_text()) if settings.is_file() else {}
    if saved and (saved["project"]!=release["id"] or saved["profile"]!=args.profile):
        raise RuntimeError("项目或运行环境与保存目录不一致。")
    port = int(saved.get("port",0) if args.port is None else args.port)
    fields = {k:v for k,v in required(release,root).items() if not os.getenv(k)}

    def start(chosen, values):
        os.environ.update(values)
        try:
            app=Runtime(chosen)
        except Exception:
            for key in values:
                os.environ.pop(key,None)
            raise
        os.environ.pop(ADMIN,None)
        settings.write_text(json.dumps(dict(project=release["id"],port=chosen,profile=args.profile)))
        return app

    if args.setup or fields or not saved:
        app=wizard(release,fields,args.profile,port,start,show,closed)
    else:
        app=start(port,{})
        show(address(app))
    if app:
        if closed:
            def stop():
                closed.wait()
                app.main.shutdown()
            threading.Thread(target=stop,daemon=True).start()
        try:
            app.main.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            app.close()


if __name__=="__main__":
    main()
