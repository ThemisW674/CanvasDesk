"""Frozen desktop host and stdio tools. Only the native parent starts the UI."""
from pathlib import Path
import os
import sys
import threading

from server import agent, projects, tasks


def desktop(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    port_file = root/"port.txt"
    port = int(port_file.read_text()) if port_file.is_file() else 28620
    try:
        app = projects.ProjectCenter(root,port,os.getenv("CANVASDESK_PROJECT_PG",""))
    except OSError as exc:
        if exc.errno not in (48,98,10048):
            raise
        app = projects.ProjectCenter(root,0,os.getenv("CANVASDESK_PROJECT_PG",""))
    port_file.write_text(str(app.main.server_port))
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
    if sys.argv[1:]==["--compute"]:
        tasks.compute()
    elif len(sys.argv)==3 and sys.argv[1]=="--mcp":
        agent.serve(Path(sys.argv[2]))
    elif len(sys.argv)==3 and sys.argv[1]=="--desktop":
        desktop(Path(sys.argv[2]))
    else:
        sys.exit("Use CanvasDesk or --mcp SESSION")
