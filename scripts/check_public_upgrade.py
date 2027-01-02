"""Exercise published clients and the online library using only a disposable profile."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import build_opener, ProxyHandler, Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop import client_update as updater
from server.curation import catalog
from server.registry import verify_library


@contextmanager
def center(app, data, env):
    child = subprocess.Popen([updater.host_at(app), "--desktop-preview", data], cwd=data.parent,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
    try:
        origin = "http://127.0.0.1:" + str(int(child.stdout.readline()))
        local = build_opener(ProxyHandler({}))

        def request(path, body=None):
            req = Request(origin + path, None if body is None else json.dumps(body).encode(),
                          headers={"Origin": origin, "Content-Type": "application/json"})
            with local.open(req, timeout=160) as response:
                return json.load(response)

        yield request
    finally:
        child.stdin.close()
        assert child.wait(timeout=30) == 0


def exercise(tmp):
    previous = "0.9.46"
    version = json.loads((ROOT / "desktop/tauri.conf.json").read_bytes())["version"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GH_", "GITHUB_", "CANVASDESK_"))}
    env.update(HOME=str(tmp), USERPROFILE=str(tmp), CFFIXED_USER_HOME=str(tmp))
    data = tmp / "CanvasDesk" / "Data"
    data.mkdir(parents=True)
    (data / "port.txt").write_text("0")
    url = updater.API.rsplit("/", 1)[0] + "/tags/v" + previous
    old = updater.latest("0.0.0", updater.platform_id(), json.loads(updater.fetch(url, 1024**2)))
    assert old["latest"] == previous
    _, source = updater.paths(tmp, updater.prepare(tmp, old))
    app = tmp / "Program"
    source.rename(app)
    original = updater.stamp(app)
    with center(app, data, env) as call:
        assert not call("/projects")["projects"]
        project = call("/projects", dict(name="Upgrade test", engine="sqlite", demo=False))["id"]
    print("Clean signed release", previous, old["platform"], flush=True)

    def command(action, **params):
        return json.loads(subprocess.check_output([updater.host_at(app), "--storage", data],
                          input=json.dumps(dict(action=action, **params)).encode(), env=env, timeout=270))

    check = command("client-check")
    assert check["available"] and check["current"] == previous and check["latest"] == version and not check["note"]
    ticket = command("client-download", latest=version, sha256=check["sha256"])
    stage, new = updater.paths(app, ticket)
    updater.check_storage(data, app)
    updater.backup(app, stage, previous)
    # Relaunch the packaged host directly instead of opening the OS window on the runner.
    updater.swap(app, stage, new, ticket, lambda path: updater.check_package(path, version))
    assert updater.stamp(app / updater.BACK) == original
    check = command("client-check")
    assert not check["available"] and not check["note"] and check["rollback"] == previous and check["current"] == version
    assert not (updater.host_at(app).parent / "_internal" / "extensions").exists()
    print("Verified online upgrade", version, "and rollback", previous, flush=True)

    path = "/p/" + project
    with center(app, data, env) as call:
        assert not call(path + "/edit/library")
        index = call("/resources", dict(op="check"))
        digest = hashlib.sha256(index["files"]["registry.json"].encode()).hexdigest()
        result = call("/resources", dict(op="download", digest=digest, confirm=True))
        assert result["via"] in ("github", "cdn")
        files = result["files"]
        verify_library(files)
        library = dict(repo="github/1502731292", files=files)
        call(path + "/edit/library", dict(current=library, confirm=True))
        assert call(path + "/run/library")["current"] == library
    with center(app, data, env) as call:
        assert call(path + "/run/library")["current"] == library
    print("Verified project, signed download, mount and reopen", result["via"],
          json.loads(files["registry.json"])["registryVersion"], len(files), "files", len(catalog(files)), "entries")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        exercise(Path(directory).resolve())
