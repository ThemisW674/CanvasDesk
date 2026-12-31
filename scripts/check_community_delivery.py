"""Offline delivery and reviewer permission regressions. No personal profiles or outbound calls."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.check_design_hub import request
from server import community_outbox as outbox, design_hub, designs, submission
from server.projects import ProjectCenter


class TransportTests(unittest.TestCase):
    def test_official_application_header(self):
        with patch.object(design_hub.request, "build_opener") as transport:
            client = transport.return_value
            client.open.return_value.__enter__.return_value.read.return_value = b'{"entries":[]}'
            cfg = dict(url="https://inbox.invalid", key="0"*64, official=True, peer="1"*24)
            design_hub.remote(cfg, dict(op="list", scope="mine"))
            req = client.open.call_args.args[0]
            self.assertEqual(req.get_header("User-agent"), "CanvasDesk-Gallery")
            self.assertNotIn(cfg["key"], req.full_url)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(outbox, "SUBMISSIONS_ENABLED", True))
        home = self.enterContext(tempfile.TemporaryDirectory(prefix="cd-inbox-test-"))
        self.root = Path(home)/"project"
        self.enterContext(patch.dict(os.environ, HOME=home, CANVASDESK_COMMUNITY_FILE=home+"/no-team",
                                     CANVASDESK_OFFICIAL_INBOX="http://127.0.0.1:18333"))
        self.sender = self.enterContext(patch.object(design_hub, "remote", side_effect=outbox.Offline()))
        self.doc = dict(kind="issue", title="快捷操作", note="保存后未刷新")
        self.center = ProjectCenter(self.root, 0)
        self.addCleanup(lambda: self.center.close())
        self.addr = request(self.center)["connection"]
        self.assertNotIn("key", self.addr)
        self.ticket = self.post("save", doc=self.doc)["id"]
        self.sender.assert_not_called()

    def post(self, op, **params):
        state = request(self.center)
        return request(self.center, data=dict(revision=state["revision"], confirm=True, op=op, **params))

    def queue(self):
        self.assertTrue(self.post("send", id=self.ticket, peer=self.addr["peer"])["queued"])
        self.assertEqual(request(self.center)["pending"], [self.ticket])
        self.assertNotIn(self.doc["title"], (self.root/outbox.OUTBOX).read_text())

    def test_browsing_preserves_pending_and_hides_review(self):
        self.assertTrue(self.post("send", id=self.ticket, peer=self.addr["peer"])["queued"])
        queued = (self.root/outbox.OUTBOX).read_bytes()
        self.sender.reset_mock()
        with patch.object(outbox, "SUBMISSIONS_ENABLED", False):
            readonly = self.enterContext(closing(ProjectCenter(self.root, 0)))
            self.assertFalse(hasattr(readonly, "delivery_thread"))
            state = request(readonly)
            self.assertFalse(state["submissions"])
            self.assertFalse(state["drafts"] or state["pending"])
            for op in ("send", "save", "remove", "inspect", "publish", "withdraw", "decide", "sync"):
                with self.assertRaises(ValueError):
                    request(readonly, data=dict(op=op, id=self.ticket, confirm=True))
            for scope in ("mine", "history", "review"):
                with self.assertRaises(ValueError):
                    request(readonly, data=dict(op="list", scope=scope, peer=self.addr["peer"]))
            outbox.retry_pending(readonly)
            self.sender.assert_not_called()
            request(readonly, data=dict(op="mount", kit="builtin", revision=state["revision"], confirm=True))
            self.assertTrue(request(readonly, data=dict(op="samples"))["samples"])
            self.sender.side_effect = None
            self.sender.return_value = dict(entries=[dict(state="featured", kind="template", id=5, mine=True)],
                                            reviewer=True, more=False, actor="moderator")
            data = request(readonly, data=dict(op="list", scope="showcase", peer=self.addr["peer"]))
            self.assertFalse(data["reviewer"] or data["entries"][0]["mine"])
            self.sender.return_value = dict(state="waiting", reviewer=True, doc=self.doc)
            with self.assertRaises(ValueError):
                request(readonly, data=dict(op="detail", id=5, peer=self.addr["peer"]))
        self.assertEqual((self.root/outbox.OUTBOX).read_bytes(), queued)
        self.assertEqual(request(self.center)["drafts"][0]["id"], self.ticket)

    def test_restart_and_receipt(self):
        self.queue()
        first = self.sender.call_args
        self.sender.side_effect = None
        self.sender.return_value = dict(id=7, ticket=self.ticket)
        self.center.close()
        self.center = ProjectCenter(self.root, 0)
        self.assertEqual(request(self.center)["connection"], self.addr)
        outbox.retry_pending(self.center)
        outbox.retry_pending(self.center)
        self.assertEqual(self.sender.call_count, 2)
        self.assertEqual(self.sender.call_args, first)
        state = request(self.center)
        self.assertFalse(state["pending"] or state["drafts"])

    def test_confirmation_and_cancel(self):
        with self.assertRaises(ValueError):
            self.post("send", id=self.ticket, peer="other")
        self.sender.assert_not_called()
        self.queue()
        self.post("cancel-send", id=self.ticket)
        outbox.retry_pending(self.center)
        self.assertEqual(self.sender.call_count, 1)
        self.assertFalse(request(self.center)["pending"])
        self.assertEqual(request(self.center)["drafts"][0]["doc"], self.doc)

    def test_origin_and_body_pinned(self):
        self.queue()
        with patch.dict(os.environ, CANVASDESK_OFFICIAL_INBOX="http://127.0.0.1:18334"):
            self.assertFalse(request(self.center)["pending"])
            outbox.retry_pending(self.center)
        _, data = design_hub.library(self.center)
        data["drafts"][0]["doc"]["title"] = "其他内容"
        self.center.write_personal(design_hub.FILE, studio=data)
        outbox.retry_pending(self.center)
        self.assertEqual(self.sender.call_count, 1)

    def test_refusal_keeps_local_copy(self):
        self.sender.side_effect = ValueError("拒绝")
        with self.assertRaises(ValueError):
            self.post("send", id=self.ticket, peer=self.addr["peer"])
        outbox.retry_pending(self.center)
        state = request(self.center)
        self.assertFalse(state["pending"])
        self.assertEqual(len(state["drafts"]), 1)
        self.assertEqual(self.sender.call_count, 1)

    def test_only_independent_reviewer(self):
        self.sender.side_effect = None
        msg = dict(id=5, peer=self.addr["peer"], confirm=True)
        with patch.object(submission, "inspect_draft") as model:
            for reviewer, mine in [(False, False), (True, True)]:
                self.sender.return_value = dict(reviewer=reviewer, mine=mine, state="waiting", doc=self.doc)
                for op in ("inspect", "publish"):
                    with self.assertRaises(ValueError):
                        request(self.center, data=dict(msg, op=op))
            model.assert_not_called()
        for row in designs.bundled()["templates"]:
            doc = dict(self.doc, kind="template", design=row["design"])
            kit = submission.contribution(doc, 5)
            self.assertEqual(kit["templates"][0]["design"], doc["design"])
            self.assertNotIn(doc["note"], str(kit))


if __name__ == "__main__":
    unittest.main()
