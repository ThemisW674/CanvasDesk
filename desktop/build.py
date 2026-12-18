"""Build on macOS or Windows. Use an isolated Python environment with requirements.txt."""
from pathlib import Path
import json
import os
import plistlib
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"desktop"
MAC=sys.platform=="darwin"
CONFIG=json.loads((SRC/"tauri.conf.json").read_text("utf-8"))
WORK=ROOT/"build"/"desktop"
OUT=ROOT/"dist"/("CanvasDesk-"+CONFIG["version"]+("-mac" if MAC else "-windows"))
BUNDLE=OUT/"CanvasDesk.app" if MAC else OUT


def run(*cmd):
    subprocess.run(cmd,check=True,cwd=ROOT)


def engine():
    run(sys.executable,"-m","PyInstaller","--noconfirm","--clean","--onedir","--console",
        "--name","canvasdesk-host","--paths",ROOT,"--workpath",WORK/"freeze","--specpath",WORK,
        "--distpath",WORK/"bin","--collect-submodules","psycopg_binary",
        "--exclude-module","tkinter","--exclude-module","pytest",SRC/"host.py")


def assets(target):
    # Runtime export needs its own Python sources. Do not recursively copy the workspace.
    files=["prototypes/canvasdesk-builder-v1.html","docs/block-capabilities.html","docs/block-capabilities.json"]
    files+=["server/"+s for s in ("__init__.py","policy.py","access.py","action_contracts.py","document_flow.py","flows.py","tasks.py","login.html","host.py",
        "runtime.py","app.py","plugins.py","registry.py","pack_services.py","capabilities.py",
        "ai_gateway.py","ledger.py","connectors.py", "model_client.py", "source_docs.py", "source_designer.js", "db.py","studio.js","system.js","project_center.html","agent.js","flow_designer.js")]
    files+=["scripts/runtime/"+s for s in ("Dockerfile",".dockerignore","build.sh","README.md")]
    library=ROOT/"templates"/"showcase.json"
    if library.is_file() and not library.is_symlink():
        files.append("templates/showcase.json")
    ext=ROOT/"extensions"
    manifest=json.loads((ext/"registry.json").read_text("utf-8"))["runtime"]
    names=["registry.json","runtime.sig",*manifest["hashes"]]
    for catalog in manifest["catalogs"]:
        if catalog.get("optional"):
            continue
        names.append(catalog["file"])
        names.extend(i["file"] for i in json.loads((ext/catalog["file"]).read_text("utf-8"))["items"] if i.get("file"))
    for name in names:
        if Path(name).name!=name or name.startswith("private") or (ext/name).is_symlink():
            raise ValueError("Unexpected external asset")
        files.append("extensions/"+name)
    for rel in files:
        dest=target/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/rel,dest)


def package():
    run("cargo","build","--manifest-path",SRC/"Cargo.toml","--release","--locked")
    release=Path(os.environ.get("CARGO_TARGET_DIR",SRC/"target")).resolve()/"release"
    assemble(release/("canvasdesk" if MAC else "canvasdesk.exe"))


def assemble(executable):
    if BUNDLE.exists():
        if not MAC:
            raise FileExistsError("Move the previous Windows build directory before rebuilding.")
        shutil.rmtree(BUNDLE)
    resources=BUNDLE/"Contents"/"Resources" if MAC else BUNDLE
    shutil.copytree(WORK/"bin"/"canvasdesk-host",resources/"engine",symlinks=True)
    assets(resources/"engine"/"_internal")
    if MAC:
        bin_dir=BUNDLE/"Contents"/"MacOS"
        bin_dir.mkdir()
        shutil.copy2(executable,bin_dir/"CanvasDesk")
        icon=(SRC/"icons"/"icon.png").read_bytes()
        (resources/"CanvasDesk.icns").write_bytes(b"icns"+(len(icon)+16).to_bytes(4,"big")+b"ic08"+(len(icon)+8).to_bytes(4,"big")+icon)
        with (bin_dir.parent/"Info.plist").open("wb") as fp:
            plistlib.dump(dict(CFBundleExecutable="CanvasDesk",CFBundleDisplayName="CanvasDesk",CFBundleName="CanvasDesk",
                CFBundleIdentifier=CONFIG["identifier"],CFBundlePackageType="APPL",CFBundleVersion=CONFIG["version"],
                CFBundleShortVersionString=CONFIG["version"],CFBundleIconFile="CanvasDesk.icns",
                NSHighResolutionCapable=True,LSMinimumSystemVersion="12.0"),fp)
        run("codesign","--force","--deep","--sign","-",BUNDLE)
        run("codesign","--verify","--strict","--deep",BUNDLE)
        run("ditto","-c","-k","--keepParent","--norsrc",BUNDLE,str(OUT)+".zip")
    else:
        shutil.copy2(executable,BUNDLE/"CanvasDesk.exe")
        shutil.make_archive(str(OUT),"zip",OUT.parent,OUT.name)
    print(BUNDLE)


if __name__=="__main__":
    if not MAC and sys.platform!="win32":
        sys.exit("Build locally on macOS or Windows.")
    WORK.mkdir(parents=True,exist_ok=True)
    if "--shell-only" not in sys.argv:
        engine()
    if "--engine-only" not in sys.argv:
        package()
