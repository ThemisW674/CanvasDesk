"""No network, live users or signing key. Run with a checked-out signed public Blocks folder."""
import hashlib
import json
import os
import socket
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import designs, public_resources as resources
from server.projects import ProjectCenter
from check_design_hub import request
from check_library import snapshot


class Resources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.center = ProjectCenter(self.root, 0)
        self.addCleanup(self.center.close)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, CANVASDESK_BLOCKS_REPO="sample/CanvasDesk-Blocks").start()
        self.out = patch.object(resources, "download", side_effect=self.download).start()
        self.kit = designs.bundled()
        self.files = dict(release)
        self.digest = hashlib.sha256(self.files["registry.json"].encode()).hexdigest()
        self.down = set()
        self.cache = self.root / resources.CACHE

    def download(self, url, limit, mime=None):
        cdn = url.startswith(resources.mirror())
        if ("cdn" if cdn else "github") in self.down or url.split("/")[-1] in self.down and not cdn:
            raise resources.Unavailable("test failure")
        if url == resources.GITHUB:
            return b'{"id":1502731292,"full_name":"sample/CanvasDesk-Blocks"}'
        if "workbenches.cdkit.json" in url:
            return json.dumps(self.kit).encode()
        self.assertTrue(cdn or url.startswith("https://raw.githubusercontent.com/sample/CanvasDesk-Blocks/main/"))
        return self.files[url.split("/")[-1]].encode()

    def gallery(self):
        current = request(self.center)
        return request(self.center, data=dict(op="import-network", confirm=True, revision=current["revision"], via="auto"))

    def fetch(self, check=False):
        cmd = dict(op="check") if check else dict(op="download", confirm=True, digest=self.digest)
        return request(self.center, "/resources", cmd)

    def test_gallery_priority_cache_and_recovery(self):
        self.down.update(["github", "cdn"])
        self.assertEqual(self.gallery()["via"], "builtin")
        self.assertFalse((self.root/"design-hub.json").exists())
        self.down.clear()
        self.out.reset_mock()
        self.assertEqual(self.gallery()["via"], "github")
        self.out.assert_called_once()
        self.down.add("github")
        self.assertEqual(self.gallery()["via"], "cdn")
        before = request(self.center)
        self.kit["name"] = "较旧的样板"
        self.assertEqual(self.gallery()["via"], "stale")
        self.down.add("cdn")
        self.assertEqual(self.gallery()["via"], "cache")
        self.assertEqual(request(self.center), before)
        self.down.clear()
        self.assertEqual(self.gallery()["via"], "github")
        self.assertEqual(request(self.center)["kit"]["name"], self.kit["name"])

    def test_invalid_kit_does_not_retry(self):
        self.kit["secret"] = "fixture"
        with self.assertRaisesRegex(ValueError, "校验"):
            self.gallery()
        self.out.assert_called_once()

    def test_download_restarts_from_mirror(self):
        self.assertEqual(set(self.fetch(True)["files"]), set(resources.INDEX))
        self.assertFalse(self.cache.exists())
        self.down.add("charts.js")
        result = self.fetch()
        self.assertEqual(result, dict(via="cdn", files=release))
        urls = [c.args[0] for c in self.out.call_args_list if c.args[0].startswith(resources.mirror())]
        self.assertEqual({u.split("/")[-1] for u in urls}, set(release))
        previous = self.cache.read_bytes()
        self.down.update(["github", "cdn"])
        self.assertEqual(self.fetch(True)["via"], "cache")
        self.assertEqual(self.fetch(), dict(via="cache", files=release))
        self.assertEqual(previous, self.cache.read_bytes())
        self.down.clear()
        self.assertEqual(self.fetch(True)["via"], "github")

    def test_no_cache_poisoning(self):
        self.fetch()
        valid = self.cache.read_bytes()
        for name in ["registry.json", "runtime.sig", "charts.js", "core-registry.json"]:
            self.files[name] += "x"
            self.out.reset_mock()
            with self.assertRaises(ValueError):
                self.fetch()
            self.assertFalse(any(c.args[0].startswith(resources.mirror()) for c in self.out.call_args_list))
            self.assertEqual(valid, self.cache.read_bytes())
            self.files[name] = release[name]
        self.down.update(["github", "cdn"])
        broken = json.loads(valid)
        broken["files"]["charts.js"] += "x"
        self.cache.write_text(json.dumps(broken))
        with self.assertRaisesRegex(ValueError, "无可用"):
            self.fetch()
        self.cache.unlink()
        self.cache.symlink_to(self.root/"catalog.db")
        with self.assertRaises(ValueError):
            self.fetch()

    def test_reject_unconfirmed_invalid_and_stale(self):
        for payload in (dict(op="check", url="https://example.org"), dict(op="download", digest=self.digest),
                        dict(op="download", confirm=True, digest="x"), dict(op="check", files=["private-registry.json"])):
            with self.assertRaises(ValueError):
                request(self.center, "/resources", payload)
        self.out.assert_not_called()
        self.digest = "0" * 64
        with self.assertRaisesRegex(ValueError, "版本已变更"):
            self.fetch()
        self.assertFalse(self.cache.exists())

    def test_editor_only(self):
        pid = request(self.center, "/projects", dict(name="示例", engine="sqlite", demo=False), status=201)["id"]
        prefix = "/p/"+pid+"/"
        request(self.center, prefix+"run/resources", dict(op="check"), status=404)
        self.out.assert_not_called()
        self.assertEqual(request(self.center, prefix+"edit/resources", dict(op="check"), dedicated=pid)["via"], "github")
        self.assertFalse(self.cache.exists())


class NetworkPolicy(unittest.TestCase):
    def test_transport(self):
        with patch.object(resources.request, "build_opener") as build:
            opener = build.return_value.open
            response = opener.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b"ok"
            def fetch(via):
                return resources.download(resources.CDN if via=="cdn" else resources.GITHUB, 5)
            for exc in (URLError(socket.timeout()), HTTPError("url", 503, "", {}, None),
                        HTTPError("url", 403, "", {"X-RateLimit-Remaining": "0"}, None),
                        HTTPError("url", 429, "", {}, None)):
                opener.reset_mock()
                opener.side_effect = [exc, opener.return_value]
                self.assertEqual(resources.automatic(fetch), ("cdn", b"ok"))
                self.assertEqual([c.kwargs["timeout"] for c in opener.call_args_list], [3, 5])
                self.assertEqual(build.call_args.args[0].proxies, {})
                self.assertIsInstance(build.call_args.args[1], resources.NoRedirect)
                for call in opener.call_args_list:
                    req = call.args[0]
                    self.assertIsNone(req.data)
                    self.assertEqual({h.lower() for h in req.headers}, {"user-agent", "accept"})
            for err in (URLError(ssl.SSLCertVerificationError()), HTTPError("url", 404, "", {}, None),
                        HTTPError("url", 302, "", {}, None), HTTPError("url", 403, "", {}, None)):
                opener.reset_mock()
                opener.side_effect = err
                with self.assertRaises((ValueError, HTTPError)):
                    resources.automatic(fetch)
                opener.assert_called_once()


if __name__ == "__main__":
    release = snapshot(Path(sys.argv.pop(1)))["files"]
    resources.verify_library(release)
    unittest.main()
