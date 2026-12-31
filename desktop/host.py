"""Frozen desktop host and stdio tools. Only the native parent starts the UI."""
from contextlib import redirect_stderr
from pathlib import Path
import json
import sqlite3
import os
import sys
import threading

from desktop.storage import StorageError, open_store
from desktop.data_manager import manage
from desktop import client_update
from server import agent, projects, tasks


def desktop(root):
    if getattr(sys,"frozen",False):
        version = (Path(sys._MEIPASS)/"desktop-version.txt").read_text(encoding="utf-8")
    else:
        version = json.loads(Path(__file__).with_name("tauri.conf.json").read_text("utf-8"))["version"]
    with open_store(root, version) as (root, ready):
        with (root/"desktop.log").open("w", encoding="utf-8") as log, redirect_stderr(log):
            serve(root, ready)


def serve(root, ready):
    port_file = root/"port.txt"
    port = int(port_file.read_text()) if port_file.is_file() else (0 if "--desktop-preview" in sys.argv else 28620)
    try:
        app = projects.ProjectCenter(root,port,os.getenv("CANVASDESK_PROJECT_PG",""))
    except OSError as exc:
        if exc.errno not in (48,98,10048):
            raise
        app = projects.ProjectCenter(root,0,os.getenv("CANVASDESK_PROJECT_PG",""))
    app.desktop = True
    port_file.write_text(str(app.main.server_port))
    ready()
    # EOF also tears down the backend if the desktop exits unexpectedly.
    def watch():
        for line in sys.stdin.buffer:
            app.agent.drop(line.strip().decode("ascii"))
        app.main.shutdown()
    threading.Thread(target=watch,daemon=True).start()
    print(app.main.server_port,flush=True)
    try:
        app.main.serve_forever()
    finally:
        app.close()


if __name__=="__main__":
    # Frozen Python may still point at the build machine's OpenSSL installation.
    if sys.platform == "darwin" and getattr(sys, "frozen", False) and Path("/etc/ssl/cert.pem").is_file():
        os.environ.setdefault("SSL_CERT_FILE", "/etc/ssl/cert.pem")
    if sys.argv[1:]==["--check-model-client"]:
        # Offline build check. Fail the build if the frozen HTTPS client cannot initialize.
        import ssl
        if not ssl.create_default_context().cert_store_stats()["x509_ca"]:
            sys.exit("No HTTPS root certificates found")
    elif sys.argv[1:]==["--install-client"]:
        client_update.install(json.load(sys.stdin.buffer))
    elif sys.argv[1:]==["--compute"]:
        tasks.compute()
    elif len(sys.argv)==3 and sys.argv[1]=="--storage":
        try:
            request = json.load(sys.stdin.buffer)
            handler = client_update.dispatch if request.get("action") in ("client-check","client-download","client-finish") else manage
            result = handler(Path(sys.argv[2]), request)
        except StorageError as exc:
            result = {"error":str(exc)}
        except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):
            result = {"error":"操作未完成，请检查存档、磁盘空间和文件夹权限。"}
        sys.stdout.buffer.write(json.dumps(result).encode("utf-8"))
    elif len(sys.argv)==3 and sys.argv[1]=="--mcp":
        agent.serve(Path(sys.argv[2]))
    elif len(sys.argv)==3 and sys.argv[1] in ("--desktop","--desktop-preview"):
        try:
            desktop(Path(sys.argv[2]))
        except (StorageError, OSError, sqlite3.Error, ValueError) as exc:
            message = str(exc) if isinstance(exc,StorageError) else "无法打开项目存档，请检查数据库、备份空间和目录权限。"
            sys.stdout.buffer.write(("!"+message+"\n").encode("utf-8"))
            sys.stdout.buffer.flush()
            sys.exit(1)
    else:
        sys.exit("Use CanvasDesk or --mcp SESSION")
