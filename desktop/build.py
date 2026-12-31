"""Build on macOS or Windows. Use an isolated Python environment with requirements.txt."""
from pathlib import Path
import json
import os
import plistlib
import shutil
import ssl
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"desktop"
MAC=sys.platform=="darwin"
CONFIG=json.loads((SRC/"tauri.conf.json").read_text("utf-8"))
PREVIEW="--preview" in sys.argv
if PREVIEW:
    CONFIG.update(identifier="app.canvasdesk.studio.preview",productName="CanvasDesk 试用")
    os.environ["TAURI_CONFIG"]=json.dumps({k:CONFIG[k] for k in ("identifier","productName")})
WORK=ROOT/"build"/("desktop-preview" if PREVIEW else "desktop")
OUT=ROOT/"dist"/("CanvasDesk-"+CONFIG["version"]+("-preview" if PREVIEW else "")+("-mac" if MAC else "-windows"))
BUNDLE=OUT/(CONFIG["productName"]+".app") if MAC else OUT


def run(*cmd):
    subprocess.run(cmd,check=True,cwd=ROOT)


def engine():
    # Some Python distributions read this policy beside ssl.py on every SSLContext creation.
    policy=Path(ssl.__file__).with_name("codex-rejected-cas.pem")
    data=["--add-data",str(policy)+os.pathsep+"."] if policy.is_file() else []
    run(sys.executable,"-m","PyInstaller","--noconfirm","--clean","--onedir","--console",
        "--name","canvasdesk-host","--paths",ROOT,"--workpath",WORK/"freeze","--specpath",WORK,
        "--distpath",WORK/"bin","--collect-submodules","psycopg_binary",
        "--exclude-module","tkinter","--exclude-module","pytest",*data,SRC/"host.py")
    host=WORK/"bin"/"canvasdesk-host"/("canvasdesk-host" if MAC else "canvasdesk-host.exe")
    run(host,"--check-model-client")


def assets(target):
    # Runtime export needs its own Python sources. Do not recursively copy the workspace.
    files=["prototypes/canvasdesk-builder-v1.html","docs/block-capabilities.html","docs/block-capabilities.json"]
    files+=["server/"+s for s in ("__init__.py","policy.py","access.py","action_contracts.py","document_flow.py","flows.py","datasets.py","tasks.py","login.html","host.py",
        "runtime.py","migrations.py","contracts.py","operations.py","launch.py","app.py","plugins.py","registry.py","pack_services.py","capabilities.py",
        "ai_gateway.py","ledger.py","connectors.py", "model_client.py", "source_docs.py", "source_designer.js","datasets.js","task_board.js", "db.py","studio.js","system.js","project_center.html","project_health.js","layout_trial.js","movie.js","recorder.js","teaching.js","contracts.js","intelligence.js","backend_studio.js","project_design.js","graph_editor.js","graph_flows.js","backend_studio.py","acceptance.js","development.js","ai_entry.js","agent.js","planner.js","flow_designer.js")]
    files+=["server/design_hub.js","server/design_hub.css","templates/workbenches.cdkit.json"]
    files+=["scripts/runtime/"+s for s in ("Dockerfile",".dockerignore","build.sh","README.md","build-desktop.py","desktop_entry.py","viewer.swift")]
    library=ROOT/"templates"/"showcase.json"
    if library.is_file() and not library.is_symlink():
        files.append("templates/showcase.json")
    if (ROOT/"extensions/model_rules.py").is_symlink():
        raise ValueError("Unexpected external asset")
    files.append("extensions/model_rules.py")
    if __package__:
        from .guide import write_guide
    else:
        from guide import write_guide
    write_guide(ROOT, target/"docs/learn.html", CONFIG["version"])
    (target/"desktop-version.txt").write_text(CONFIG["version"], encoding="utf-8")
    public = os.environ.get("CANVASDESK_PUBLIC_RELEASE") == "1" and not PREVIEW and not os.environ.get("CANVASDESK_DESKTOP_LIBRARY")
    (target/"desktop-channel.txt").write_text("public" if public else "custom", encoding="ascii")
    copy_library(target)
    # Resolve the optional public CDN path before distribution. No secrets or repository URLs.
    repo = os.environ.get("CANVASDESK_BLOCKS_REPO", "ThemisW674/CanvasDesk-Blocks")
    if repo:
        import re
        if not re.fullmatch(r"[A-Za-z0-9-]{1,39}/CanvasDesk-Blocks", repo):
            raise ValueError("Invalid public Blocks slug")
        (target/"desktop-blocks.txt").write_text(repo, encoding="ascii")
    inbox = os.environ.get("CANVASDESK_OFFICIAL_INBOX", "https://canvasdesk-community.pages.dev")
    if inbox:
        import re
        if not re.fullmatch(r"https://[a-z0-9][a-z0-9.-]+[a-z0-9]", inbox):
            raise ValueError("Invalid verified HTTPS community origin")
        (target/"desktop-inbox.txt").write_text(inbox, encoding="ascii")
    for rel in files:
        dest=target/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/rel,dest)


def copy_library(target):
    dest=target/"extensions"
    dest.mkdir(parents=True,exist_ok=True)
    override=os.environ.get("CANVASDESK_DESKTOP_LIBRARY")
    if override:
        # Validate and write the same bytes. The optional library cannot supply backend code.
        sys.path.insert(0,str(ROOT))
        try:
            from server.registry import verify_library
        finally:
            sys.path.pop(0)
        entries={}
        for path in Path(override).iterdir():
            if path.name.startswith("."):
                continue
            if path.is_symlink() or not path.is_file() or path.stat().st_size>2*1024*1024:
                raise ValueError("Unexpected library entry")
            entries[path.name]=path.read_bytes().decode("utf-8")
        verify_library(entries)
        for name,text in entries.items():
            (dest/name).write_bytes(text.encode("utf-8"))
        return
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
        shutil.copyfile(ext/name,dest/name)


def package():
    run("cargo","build","--manifest-path",SRC/"Cargo.toml","--release","--locked",
        *(["--features","preview"] if PREVIEW else []))
    release=Path(os.environ.get("CARGO_TARGET_DIR",SRC/"target")).resolve()/"release"
    assemble(release/("canvasdesk" if MAC else "canvasdesk.exe"))


def assemble(executable):
    if BUNDLE.exists():
        raise FileExistsError("Move the previous desktop build before rebuilding. Keep CanvasDesk Data.")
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
            plistlib.dump(dict(CFBundleExecutable="CanvasDesk",CFBundleDisplayName=CONFIG["productName"],CFBundleName=CONFIG["productName"],
                CFBundleIdentifier=CONFIG["identifier"],CFBundlePackageType="APPL",CFBundleVersion=CONFIG["version"],
                CFBundleShortVersionString=CONFIG["version"],CFBundleIconFile="CanvasDesk.icns",
                NSMicrophoneUsageDescription="点击语音输入时使用麦克风，将需求转成可编辑文字。",
                NSSpeechRecognitionUsageDescription="将你说出的开发需求转成文字，确认后再发送给所选模型。",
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
        if not os.environ.get("CANVASDESK_BLOCKS_REPO"):
            sys.path.insert(0,str(ROOT))
            try:
                from server.public_resources import official_repo
                os.environ["CANVASDESK_BLOCKS_REPO"]=official_repo()
            except (OSError, ValueError, TypeError, KeyError):
                print("Building without CDN fallback. For offline builds set CANVASDESK_BLOCKS_REPO.",file=sys.stderr)
            finally:
                sys.path.pop(0)
        package()
