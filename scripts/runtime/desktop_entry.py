"""Standalone project entry. No builder host, authoring routes or agent bridge."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

from server import launch, tasks
from server.runtime import RuntimeInUse


def main():
    os.environ.pop("CANVASDESK_CONTAINER",None)
    if sys.argv[1:]==["--compute"]:
        tasks.compute()
        return
    if sys.argv[1:]==["--inspect"]:
        from server.db import ROOT_DIR
        import ssl
        ssl.create_default_context()
        release=json.loads((ROOT_DIR/"release.json").read_text("utf-8"))
        print(json.dumps(dict(id=release["id"],version=release["version"],mode=release["mode"])))
        return
    if sys.argv[1:]==["--local-test"]:
        from server.runtime import Runtime
        if not os.getenv("CANVASDESK_DATA"):
            raise ValueError("请设置独立验收目录")
        app=Runtime(0)
        print(launch.address(app),flush=True)
        try:
            app.main.serve_forever()
        finally:
            app.close()
        return
    if sys.platform=="darwin":
        closed=None
        if sys.argv[1:2]==["--viewer"]:
            del sys.argv[1]
            closed=threading.Event()
            # EOF also arrives when the Mac viewer is force-quit before its
            # termination delegate runs. Stop the wizard or the running host.
            def watch_viewer():
                try:
                    os.read(0,1)
                finally:
                    closed.set()
            threading.Thread(target=watch_viewer,daemon=True).start()
        launch.main(lambda url:print("OPEN "+url,flush=True),closed)
    elif sys.platform=="win32":
        closed=threading.Event()
        def window(url):
            edge=next((Path(os.environ[k])/"Microsoft/Edge/Application/msedge.exe"
                       for k in ("ProgramFiles(x86)","ProgramFiles","LOCALAPPDATA") if k in os.environ and
                       (Path(os.environ[k])/"Microsoft/Edge/Application/msedge.exe").is_file()),None)
            if not edge:
                import ctypes
                os.startfile(url)
                def wait():
                    ctypes.windll.user32.MessageBoxW(0,"项目已在默认浏览器打开。\n单击确定退出项目服务。","项目正在运行",64)
                    closed.set()
                threading.Thread(target=wait,daemon=True).start()
                return
            process=subprocess.Popen([str(edge),"--no-first-run","--disable-sync",
                "--user-data-dir="+str(Path(os.environ["CANVASDESK_DATA"])/"viewer"),"--app="+url])
            def watch():
                process.wait()
                closed.set()
            threading.Thread(target=watch,daemon=True).start()
        launch.main(window,closed)


if __name__=="__main__":
    try:
        main()
    except RuntimeInUse as exc:
        if sys.platform=="win32" and "--local-test" not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0,str(exc),"项目运行中",16)
        raise SystemExit(73)
    except Exception:
        if sys.platform=="win32" and "--compute" not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0,"请核对项目目录、版本与运行设置。","无法启动",16)
        raise
