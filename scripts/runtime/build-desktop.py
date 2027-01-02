"""Run inside a reviewed release ZIP, on the OS to deliver. No project directory scans."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import zlib

ROOT=Path(__file__).resolve().parent


def assets(release):
    selected=[Path("release.json")]
    for name,metadata in release["resources"].items():
        rel=Path(name)
        if (len(rel.parts)>2 or rel.as_posix()!=name or ".." in rel.parts or ":" in name or "\\" in name or
                not (name=="connector-documents.json" and release.get("sourceDocuments") or
                     len(rel.parts)==2 and (rel.parts[0] in {"extensions","docs","prototypes","server"} or
                     rel.parts[0]=="media" and re.fullmatch(r"im_[a-f0-9]{32}\.png",rel.name) or
                     rel.parts[0]=="data" and release.get("hasData") and rel.suffix==".jsonl"))):
            raise ValueError("运行资源路径无效")
        src=ROOT/rel
        if src.resolve()!=src or not src.is_file() or [src.stat().st_size,zlib.crc32(src.read_bytes())]!=metadata:
            raise ValueError("资源与下载包不符 · "+name)
        selected.append(rel)
    return selected


def run(*args):
    subprocess.run(args,cwd=ROOT,check=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--plan",action="store_true",help="仅核对资源和输出范围")
    parser.add_argument("--out",type=Path,default=ROOT/"dist")
    opts=parser.parse_args()
    release=json.loads((ROOT/"release.json").read_text(encoding="utf-8"))
    pid=release["id"]
    if not re.fullmatch("[a-zA-Z0-9_-]{1,80}",pid):
        raise ValueError("项目编号无效")
    mac=sys.platform=="darwin"
    name="Project-"+pid[:10]+"-v"+str(int(release["version"]))
    files=assets(release)
    print(name,len(files),"files",release["mode"],"含数据" if release["hasData"] else "不附带数据")
    if opts.plan:
        return
    if sys.platform not in ("darwin","win32"):
        raise RuntimeError("请在目标 Mac 或 Windows 电脑运行")
    out=opts.out.resolve()
    bundle=out/(name+".app" if mac else name)
    archive=out/(name+".zip")
    if bundle.exists() or archive.exists():
        raise FileExistsError("输出已存在，请指定不同的 --out 目录")
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        root=Path(tmp)
        args=["--hide-console","hide-early"] if not mac else []
        policy=Path(ssl.__file__).with_name("codex-rejected-cas.pem")
        if policy.is_file():
            args+=["--add-data",str(policy)+os.pathsep+"."]
        for rel in files:
            args+=["--add-data",str(ROOT/rel)+os.pathsep+str(rel.parent)]
        run(sys.executable,"-m","PyInstaller","--noconfirm","--clean","--onedir","--console",
            "--name","ProjectHost","--paths",ROOT,"--workpath",root/"work","--distpath",root/"bin",
            "--specpath",root,"--collect-submodules","psycopg_binary","--exclude-module","tkinter",
            "--exclude-module","pytest",*args,ROOT/"desktop_entry.py")
        host=root/"bin/ProjectHost"
        stage=root/bundle.name
        if mac:
            contents=stage/"Contents"
            (contents/"Resources").mkdir(parents=True)
            (contents/"MacOS").mkdir()
            host.rename(contents/"Resources/engine")
            executable=contents/"Resources/engine/ProjectHost"
            info=dict(CFBundleName=release["name"],CFBundleDisplayName=release["name"],CFBundleExecutable="Viewer",
                      CFBundlePackageType="APPL",CFBundleVersion=str(release["version"]),
                      CFBundleIdentifier="local.canvasdesk.p"+pid.replace("_","-"),NSHighResolutionCapable=True,
                      LSMinimumSystemVersion="13.0")
            (contents/"Info.plist").write_bytes(plistlib.dumps(info))
            run("xcrun","swiftc","-O","-target",os.uname().machine+"-apple-macosx13.0",
                "viewer.swift","-o",contents/"MacOS/Viewer")
            run("codesign","--force","--deep","-s","-",stage)
            run("codesign","--verify","--strict","--deep",stage)
        else:
            host.rename(stage)
            executable=stage/"ProjectHost.exe"
        run(executable,"--inspect")
        if mac:
            run("ditto","-c","-k","--keepParent",stage,root/archive.name)
        else:
            shutil.make_archive(str(root/name),"zip",root,stage.name)
        stage.rename(bundle)
        (root/archive.name).rename(archive)
    print(archive)


if __name__=="__main__":
    main()
