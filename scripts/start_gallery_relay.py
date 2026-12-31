"""Optional read-only mirror for one public CanvasDesk gallery. No project/inbox access."""
import argparse
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import design_hub, submission


def listen(port=0, *, get_kit=None):
    # A cold cache fetches the same fixed file, regardless of the client request.
    cache = b""
    expiry = 0
    error_status = 502
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 12

        def log_message(self, *args):
            pass

        def do_GET(self):
            nonlocal cache, expiry, error_status
            if self.path != design_hub.RELAY_PATH:
                return self.send_error(404)
            if any(k in self.headers for k in ("Authorization", "Cookie", "Transfer-Encoding", "Content-Length")):
                return self.send_error(400)
            with lock:
                if time.monotonic() >= expiry:
                    try:
                        cache = submission.encode((get_kit or design_hub.public_kit)())
                        expiry = time.monotonic()+300
                    except ValueError as exc:
                        error_status = exc.status if isinstance(exc, design_hub.GallerySourceError) else 502
                        cache = b""
                        expiry = time.monotonic()+10
                body, status = cache, error_status
            if not body:
                return self.send_error(status)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=28711)
    port = parser.parse_args().port
    if not 1024 <= port <= 65535:
        parser.error("端口范围 1024 至 65535。")
    with listen(port) as server:
        print(f"广场只读中转仅监听 http://127.0.0.1:{port}，按 Ctrl+C 停止。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
