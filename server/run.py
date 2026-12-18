#!/usr/bin/env python3
"""
CanvasDesk Local Server Launcher
--------------------------------
Zero-install default:
    python server/run.py
    -> Boots SQLite at CanvasDesk/data/canvasdesk.db (auto-seeded from fixtures/seed-issuance.sql)
    -> Opens live HTTP gateway at http://127.0.0.1:28600

PostgreSQL / FastAPI production mode:
    set DATABASE_URL=postgresql://user:pass@127.0.0.1:5432/canvasdesk
    pip install -r server/requirements.txt
    python server/run.py --port 28600
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from server.app import CanvasDeskAPI, create_fastapi_app, create_stdlib_server
from server.db import CanvasStore


def main() -> int:
    parser = argparse.ArgumentParser(description="Start CanvasDesk local data gateway & web studio.")
    parser.add_argument("--host", default=os.environ.get("CANVASDESK_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("CANVASDESK_PORT", "28600")))
    parser.add_argument("--db", default=os.environ.get("DATABASE_URL", ""), help="SQLite path or postgresql:// URL")
    parser.add_argument("--engine", choices=["auto", "stdlib", "fastapi"], default="auto")
    parser.add_argument("--trial", action="store_true", help="Use the isolated SQLite project center in data/trial")
    parser.add_argument("--projects", action="store_true", help="Run the local multi-project center on loopback")
    args = parser.parse_args()
    if args.projects or args.trial:
        from server.projects import serve
        return serve(args.port, trial=args.trial)

    store = CanvasStore(database_url=args.db or None)

    use_fastapi = False
    if args.engine in {"auto", "fastapi"}:
        try:
            import fastapi  # noqa: F401
            import uvicorn  # type: ignore

            use_fastapi = True
        except ImportError:
            if args.engine == "fastapi":
                print("[ERROR] FastAPI/Uvicorn not installed. Run: pip install -r server/requirements.txt", file=sys.stderr)
                return 1
            use_fastapi = False

    url = f"http://{args.host}:{args.port}/"
    print("=" * 68)
    print("  CanvasDesk Data Gateway & Visual Workbench Studio")
    print(f"  Web URL     : {url}")
    print(f"  HTTP Engine : {'FastAPI + Uvicorn' if use_fastapi else 'Python stdlib ThreadingHTTPServer (zero-install)'}")
    print(f"  DB Driver   : {store.engine.upper()} ({store.db_display})")
    print("  Press Ctrl+C to stop.")
    print("=" * 68)

    if use_fastapi:
        import uvicorn  # type: ignore

        app = create_fastapi_app(store)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    api = CanvasDeskAPI(store)
    httpd = create_stdlib_server(api, host=args.host, port=args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nCanvasDesk server stopped.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
