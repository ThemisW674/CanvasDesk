"""Per-install identity and explicitly approved, origin-bound delivery for the public inbox."""
import hashlib
import os
import re
import secrets
import sys
import threading
from pathlib import Path

from . import submission
from .db import ROOT_DIR
from .designs import require

OUTBOX = "community-outbox.json"
# Keep the queue intact while the gallery is open for browsing only.
SUBMISSIONS_ENABLED = False


class Offline(ValueError):
    pass


def identity(center):
    # Only a verified distribution can select where the automatic identity is used.
    marker = ROOT_DIR / "desktop-inbox.txt"
    if getattr(sys, "frozen", False):
        url = marker.read_text("ascii").strip() if marker.is_file() and not marker.is_symlink() else ""
    else:
        url = os.environ.get("CANVASDESK_OFFICIAL_INBOX", "")
    if not url:
        return {}
    require(re.fullmatch(r"https://[a-z0-9][a-z0-9.-]+[a-z0-9]", url)
            or (not getattr(sys, "frozen", False) and re.fullmatch(r"http://127\.0\.0\.1:\d+", url)))
    folder = Path.home()/".canvasdesk"
    with center.lock:
        folder.mkdir(mode=0o700, exist_ok=True)
        require(not folder.is_symlink())
        path = folder/("community-"+hashlib.sha256(url.encode()).hexdigest()[:24]+".key")
        require(not path.is_symlink())
        if not path.exists():
            with os.fdopen(os.open(path, os.O_WRONLY|os.O_EXCL|os.O_CREAT, 0o600), "w") as f:
                f.write(secrets.token_hex(32))
        require(path.is_file() and path.stat().st_size == 64)
        return dict(url=url, key=path.read_text("ascii"), official=True)


def queued(center):
    def valid(rows):
        return isinstance(rows, dict) and len(rows) <= 30 and all(
            re.fullmatch("[a-f0-9]{32}", k) and set(v) == {"peer", "digest"} and
            re.fullmatch("[a-f0-9]{24}", v["peer"]) and re.fullmatch("[a-f0-9]{64}", v["digest"])
            for k, v in rows.items())
    stored = center.read_personal(OUTBOX, "queue", valid, "投稿待发清单")
    require("error" not in stored, stored.get("error"))
    return stored.get("queue") or {}


def approval(cfg, draft):
    return dict(peer=cfg["peer"], digest=hashlib.sha256(submission.encode(draft["doc"])).hexdigest())


def cancel(center, ticket):
    queue = queued(center)
    if queue.pop(ticket, None):
        center.write_personal(OUTBOX, queue=queue)


def deliver(center, cfg, draft, *, retry=False):
    from . import design_hub as hub
    key = draft["id"]
    approved = approval(cfg, draft)
    with center.lock:
        if key in center.sending:
            return {"queued": True}
        queue = queued(center)
        if retry and queue.get(key) != approved:
            return
        require(draft in hub.library(center)[1]["drafts"], "草稿已变化。")
        if not retry:
            queue[key] = approved
            center.write_personal(OUTBOX, queue=queue)
        center.sending.add(key)
    try:
        try:
            receipt = hub.remote(cfg, dict(op="submit", ticket=key, doc=draft["doc"], confirm=True))
            require(receipt.get("ticket") == key, "未收到对应回执，保留草稿。")
        except Offline:
            center.wake_delivery.set()
            return {"queued": True}
        except ValueError:
            with center.lock:
                cancel(center, key)
            raise
        with center.lock:
            _, state = hub.library(center)
            if draft in state["drafts"]:
                state["drafts"].remove(draft)
                center.write_personal(hub.FILE, studio=state)
            cancel(center, key)
        return receipt
    finally:
        with center.lock:
            center.sending.discard(key)


def retry_pending(center):
    if not SUBMISSIONS_ENABLED:
        return
    from . import design_hub as hub
    cfg = hub.profile(center)
    if not cfg.get("official"):
        return
    with center.lock:
        queue = queued(center)
        drafts = hub.library(center)[1]["drafts"]
    for key, approved in queue.items():
        if center.stop_timers.is_set():
            return
        draft = next((d for d in drafts if d["id"] == key), None)
        if draft is None:
            with center.lock:
                cancel(center, key)
        elif approval(cfg, draft) == approved:
            try:
                result = deliver(center, cfg, draft, retry=True)
                if result and result.get("queued"):
                    return
            except ValueError:
                continue


def start(center):
    center.sending = set()
    if not SUBMISSIONS_ENABLED:
        return
    center.wake_delivery = threading.Event()
    if (center.root/OUTBOX).is_file():
        center.wake_delivery.set()

    def loop():
        delay = 15
        while not center.stop_timers.is_set():
            center.wake_delivery.wait()
            if center.stop_timers.is_set():
                break
            center.wake_delivery.clear()
            if center.stop_timers.wait(delay):
                break
            try:
                retry_pending(center)
            except (ValueError, OSError, KeyError, TypeError):
                pass  # A damaged local file must never trigger another submission.
            delay = min(delay*2, 900) if center.wake_delivery.is_set() else 15
    center.delivery_thread = threading.Thread(target=loop, daemon=True, name="community-outbox")
    center.delivery_thread.start()


def close(center):
    if not hasattr(center, "delivery_thread"):
        return
    center.wake_delivery.set()
    center.delivery_thread.join()
