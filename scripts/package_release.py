"""Download an explicitly selected local published version without touching Docker."""
import argparse
from getpass import getpass
from http.cookiejar import CookieJar
import json
import re
from pathlib import Path
from urllib.request import Request, HTTPCookieProcessor, build_opener
from urllib.error import HTTPError


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("url", help="http://127.0.0.1:28600/p/<project>/v1")
    ap.add_argument("output",type=Path)
    ap.add_argument("--data",action="store_true",help="include current records in data/")
    ap.add_argument("--internal",action="store_true",help="include internal packs")
    ap.add_argument("--admin",action="store_true",help="prompt for this project's admin password")
    ap.add_argument("--confirm",action="store_true",required=True)
    args=ap.parse_args()
    if not re.fullmatch(r"http://127\.0\.0\.1:\d+/p/[a-f0-9]{24}/v[1-9]\d*",args.url):
        ap.error("请输入本机发布版本地址。")
    data=json.dumps(dict(confirm=True,internal=args.internal,data=args.data)).encode()
    client=build_opener(HTTPCookieProcessor(CookieJar()))
    def post(path,body):
        return client.open(Request(args.url+path,body,{"Content-Type":"application/json"}),timeout=120)
    try:
        if args.admin:
            login=json.dumps(dict(login="admin",password=getpass("项目管理员密码 "))).encode()
            with post("/api/v1/team/login",login):
                pass
        try:
            with post("/package",data) as r:
                if r.headers.get_content_type()!="application/zip":
                    ap.error("没有收到运行包")
                blob=r.read()
        finally:
            if args.admin:
                with post("/api/v1/team/logout",b"{}"):
                    pass
    except HTTPError as exc:
        ap.error(json.load(exc).get("error","下载失败"))
    with args.output.open("xb") as f:
        f.write(blob)
    print(args.output)


if __name__=="__main__":
    main()
