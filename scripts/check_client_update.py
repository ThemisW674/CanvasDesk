"""Offline contracts for release selection, signed downloads and program-only replacement."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop import client_update as u


def release(number="1.10.0"):
    name = f"CanvasDesk-{number}-windows-x64.zip"
    url = "https://github.com/example/CanvasDesk/releases/"
    asset = dict(state="uploaded", name=name, size=100, digest="sha256:"+"a"*64,
                 browser_download_url=url+"download/v"+number+"/"+name)
    return dict(draft=False, prerelease=False, tag_name="v"+number, assets=[asset], html_url=url+"tag/v"+number)


class ClientUpdate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.info = u.latest("1.9.9", "windows-x64", release())

    def test_exact_stable_platform(self):
        self.assertTrue(self.info["available"])
        for number in ["1.9.9", "1.1.0"]:
            self.assertFalse(u.latest("1.9.9", "windows-x64", release(number))["available"])
        for key, value in [("draft",True), ("prerelease",True), ("tag_name","v1.2.3-rc"), ("assets",[]),
                           ("html_url","https://other.invalid/")]:
            with self.assertRaises(u.StorageError):
                u.latest("1.9.9","windows-x64",dict(release(), **{key:value}))
        with self.assertRaises(u.StorageError):
            u.latest("1.9.9","macos-arm64",release())

    def test_signature_and_integrity(self):
        key = Ed25519PrivateKey.generate()
        manifest = (self.info["sha256"]+"  "+self.info["name"]+"\nsecond line\n").encode()
        sig = key.sign(manifest)
        with patch.object(u,"KEY",key.public_key().public_bytes_raw()):
            u.verify_signature(manifest, sig, self.info)
            for data, info in [(manifest+b" ",self.info),(manifest,dict(self.info,name="other.zip"))]:
                with self.assertRaises(u.StorageError):
                    u.verify_signature(data,sig,info)
        (self.base/"release.zip").write_bytes(b"x"*100)
        with self.assertRaises(u.StorageError):
            u.unpack(self.base,self.info)

    def test_check_never_fetches_zip_and_custom_is_protected(self):
        (self.base/"desktop-version.txt").write_text("1.0.0")
        (self.base/"desktop-channel.txt").write_text("custom")
        with patch.object(sys,"_MEIPASS",str(self.base),create=True), patch.object(u,"platform_id",return_value="windows-x64"), \
             patch.object(u,"fetch",return_value=json.dumps(release()).encode()) as get, patch.object(u,"prepare") as prepare:
            self.assertTrue(u.dispatch(self.base,dict(action="client-check"))["note"])
            get.assert_called_once_with(u.API,1024*1024)
            with self.assertRaises(u.StorageError):
                u.dispatch(self.base,dict(action="client-download",sha256="a"*64,latest="1.10.0"))
            (self.base/"desktop-channel.txt").write_text("public")
            with self.assertRaises(u.StorageError):
                u.dispatch(self.base,dict(action="client-download",sha256="b"*64,latest="1.10.0"))
            prepare.assert_not_called()

    @patch.object(u,"MAC",False)
    def test_unsafe_archive(self):
        for name in ("../data","engine/../../other","engine/C:bad","engine\\..\\bad","CanvasDesk Data/test"):
            with zipfile.ZipFile(io.BytesIO(),"w") as archive:
                archive.writestr("CanvasDesk-1.10.0-windows/"+name,b"content")
                with self.assertRaises(u.StorageError):
                    u.validate_zip(archive,self.info)
        with self.assertRaises(u.StorageError):
            u.GitHubRedirects().redirect_request(None,None,302,"",{},"https://github.com.example.org/a")

    @staticmethod
    def build(root, value):
        for name in u.payload_names():
            path = root/name
            if not name.endswith(".exe"):
                path /= "test"
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(value)

    def test_rotation_failure_and_retry(self):
        for mac in (True,False):
            with self.subTest(mac=mac),patch.object(u,"MAC",mac),patch.object(u,"check_package"):
                base = self.base/str(mac)
                self.build(base,"1")
                data = base/"CanvasDesk Data"
                data.mkdir()
                (data/"unchanged").write_text("saved")
                for step,fail in [(1,True),(1,False),(2,False)]:
                    new = Path(tempfile.mkdtemp(dir=base))/"new"
                    self.build(new,str(step+1))
                    old = u.stamp(base)
                    ticket = dict(stamp=u.stamp(new),info=self.info)
                    u.backup(base,new.parent,str(step))
                    if fail:
                        with self.assertRaises(OSError):
                            u.swap(base,new.parent,new,ticket,lambda _: (_ for _ in ()).throw(OSError("locked")))
                        self.assertEqual(u.stamp(base),old)
                    else:
                        u.swap(base,new.parent,new,ticket,lambda _: None)
                        self.assertEqual(u.stamp(base),ticket["stamp"])
                    self.assertEqual(u.previous(base),str(step))
                    self.assertEqual(u.stamp(base/u.BACK),old)
                    self.assertEqual((data/"unchanged").read_text(),"saved")
                (base/u.BACK/"my-notes").write_text("keep")
                with self.assertRaises(u.StorageError):
                    u.previous(base)


if __name__ == "__main__":
    unittest.main()
