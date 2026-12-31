"""Exercise signed library installation against an isolated center or a packaged desktop host."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile


def snapshot(folder):
    registry = json.loads((folder / "registry.json").read_bytes())
    catalog = json.loads((folder / "core-registry.json").read_bytes())
    names = ["registry.json", "runtime.sig", "core-registry.json", *registry["runtime"]["hashes"]]
    names.extend(i["file"] for i in catalog["items"] if "file" in i)
    return {"repo": "github/1502731292", "files": {n: (folder / n).read_text("utf-8") for n in names}}


def exercise(port, directory, source, previous=None):
    def request(path, data=None, expected=200):
        req = Request(f"http://127.0.0.1:{port}"+path, None if data is None else json.dumps(data).encode(),
                      headers={"Content-Type": "application/json"})
        try:
            res = urlopen(req, timeout=15)
        except HTTPError as error:
            res = error
        with res:
            raw = res.read()
            assert res.status == expected, (path,res.status,raw[:200])
            return raw if raw.startswith(b"PK") else json.loads(raw)
    pid = request("/projects", dict(name="Library test", engine="sqlite"), 201)["id"]
    root = "/p/"+pid+"/"
    path = root+"edit/library"
    assert not request(path)
    first = snapshot(source)
    for key in ["registry.json","runtime.sig","charts.js","core-registry.json","core-universal-analytics.cdblock.json"]:
        files = dict(first["files"])
        files[key] += "!"
        request(path,dict(current=dict(first,files=files),confirm=True),400)
    assert not request(path)
    old = snapshot(previous) if previous else first
    revision = request(path,dict(current=old,confirm=True))["revision"]
    update = dict(current=first,revision=revision,confirm=True)
    revision = request(path,update)["revision"]
    request(path,update,409)
    assert request(path)["previous"] == old
    assert request(root+"run/library") == {"current":first}
    request(root+"run/library",update,403)
    item = next(i for i in json.loads(first["files"]["core-registry.json"])["items"] if i["id"]=="core_universal_analytics")
    enable = root+"edit/api/v1/library/enable"
    request(enable,dict(id=item["id"],sha256="0"*64),400)
    assert request(enable,dict(id=item["id"],sha256=item["sha256"]))["ok"]
    rules = next((i for i in json.loads(first["files"]["core-registry.json"])["items"]
                  if i["id"] == "core_scenario_rules"), None)
    action = "core_scenario_rules/project_balance"
    if rules:
        assert request(enable,dict(id=rules["id"],sha256=rules["sha256"]))["ok"]
        assert action in request(root+"edit/api/v1/flows")["contracts"]
        flow = request(root+"edit/api/v1/flows",dict(name="Balance",confirmed=True,
                       nodes=[dict(type="service",action=action)],defaults=rules["contracts"]["project_balance"]["example"]))
    for mode in ("link","copy","clean"):
        request(root+"publish",dict(mode=mode,confirm=True),201)
    revision = request(path,dict(current=old,revision=revision,confirm=True))["revision"]
    assert request(path)["previous"] == first
    if rules and rules["file"] not in old["files"]:
        assert action not in request(root+"edit/api/v1/flows")["contracts"]
    request(path,dict(current=None,revision=revision,confirm=True))
    assert not request(path)["current"] and not request(path)["previous"]
    for view in ("v1","v2","v3"):
        assert request(root+view+"/library")=={"current":first}
        request(root+view+"/library",update,403)
        if rules:
            run = request(root+view+"/api/v1/flows/"+flow["id"]+"/run",dict(confirmed=True,externalConfirmed=True,revision=1))
            assert run["state"] == "done" and run["fields"]["available"] == 5, run.get("steps")
        archive=request(root+view+"/package",{"confirm":True})
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            for name,text in first["files"].items():
                assert z.read("extensions/"+name)==text.encode()
            assert not any(n.startswith("extensions/private") for n in z.namelist())
            installed = {row["id"] for row in json.loads(z.read("release.json"))["config"]["cd_plugins"]}
            assert installed == ({item["id"],rules["id"]} if rules else {item["id"]})
            if rules:
                with tempfile.TemporaryDirectory() as runtime:
                    z.extractall(runtime)
                    env={k:v for k,v in os.environ.items() if not k.startswith(("CANVASDESK_","PYTHON"))}
                    if view=="v1":
                        # Connect only to this test's disposable database, then simulate a later edit.
                        env["CANVASDESK_ORIGINAL_DATABASE"]="sqlite:///"+str(directory/(pid+".db"))
                    subprocess.run([sys.executable,"-E","-s","-B","-c","""
import json,os,sys
from server.db import CanvasStore
from server.runtime import Runtime
url=os.getenv('CANVASDESK_ORIGINAL_DATABASE')
if url:
    CanvasStore(url,initialize=False).mark_plugin_locally_modified('core_scenario_rules')
app=Runtime(0)
try:
    body=json.dumps(dict(confirmed=True,revision=1,externalConfirmed=True)).encode()
    status,_,raw=app.route(None,"POST","/api/v1/flows/"+sys.argv[1]+"/run",body)
    result=json.loads(raw)
    assert status==200 and result.get("fields",{}).get("available")==5, result.get("steps")
finally:
    app.close()
""",flow["id"]],cwd=runtime,env=env,check=True,timeout=30)
    print("Verified signature, assets, conflict, rollback, backend, release locks and three exported ZIPs.")


if __name__=="__main__":
    root=Path(__file__).resolve().parents[1]
    args=sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp,"port.txt").write_text("0")
        env=dict(os.environ,PYTHONPATH=str(root))
        env.pop("CANVASDESK_PROJECT_PG",None)
        cmd=[args[1]] if len(args)>1 and args[1]!="-" else [sys.executable,"-B",str(root/"desktop/host.py")]
        child=subprocess.Popen(cmd+["--desktop",tmp],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        try:
            exercise(int(child.stdout.readline()), Path(tmp), Path(args[0]) if args else root/"extensions",
                     Path(args[2]) if len(args)>2 else root/"extensions" if args and not (root/"extensions/private-registry.json").exists() else None)
        finally:
            child.stdin.close()
            child.wait(timeout=15)
