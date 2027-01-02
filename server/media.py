"""Per-project raster artwork. Bytes never enter page schemas, generic assets, or prompts."""
import base64
import binascii
import hashlib
import json
import re
import struct
import zlib

from . import ledger, policy
from .db import utc_now_iso

KEY = re.compile(r"im_[a-f0-9]{32}")
MAX_IMAGE = 4 * 1024 * 1024
MAX_PROJECT = 96 * 1024 * 1024
MAX_COUNT = 300
PNG = b"\x89PNG\r\n\x1a\n"


def _chunk(kind, body):
    return struct.pack(">I", len(body))+kind+body+struct.pack(">I", zlib.crc32(kind+body))


def raster(raw, thumb=False):
    """Accept only a complete RGB/RGBA PNG. Check a bounded scan stream and discard metadata."""
    limit = 192*1024 if thumb else MAX_IMAGE
    if not raw.startswith(PNG) or not 40 <= len(raw) <= limit:
        raise ValueError("请使用有效的 PNG。单图最多 4 MB。")
    pos, pixels, header, end = len(PNG), bytearray(), None, False
    while pos+12 <= len(raw):
        size, kind = struct.unpack_from(">I4s", raw, pos)
        tail = pos+8+size
        if tail+4 > len(raw) or zlib.crc32(raw[pos+4:tail]) != struct.unpack_from(">I", raw, tail)[0]:
            raise ValueError("图片不完整或校验失败。")
        part, pos = raw[pos+8:tail], tail+4
        if not header:
            if kind != b"IHDR" or size != 13:
                raise ValueError("图片头不正确。")
            header = part
            w,h,depth,color,compress,flt,interlace = struct.unpack(">IIBBBBB", header)
            if (depth != 8 or color not in (2,6) or compress or flt or interlace
                    or min(w,h) < 1 or max(w,h) > (360 if thumb else 4096) or w*h > 8_500_000):
                raise ValueError("请使用非隔行的 RGB 或 RGBA 图片，最长边不超过 4096 像素。")
        elif kind == b"IDAT":
            pixels.extend(part)
        elif kind == b"IEND" and not size:
            end = True
            break
        elif kind in (b"acTL", b"fcTL", b"fdAT", b"tRNS") or not 97 <= kind[0] <= 122:
            raise ValueError("请先将图片转为静态 RGB 或 RGBA 格式。")
    if not end or not pixels or pos != len(raw):
        raise ValueError("缺少图像内容或包含多余数据。")
    stride = 1+w*(3 if color == 2 else 4)
    try:
        decoder = zlib.decompressobj()
        stream = decoder.decompress(pixels, stride*h+1)
    except zlib.error as exc:
        raise ValueError("无法读取图像像素。") from exc
    if (len(stream) != stride*h or not decoder.eof or decoder.unused_data or
            decoder.unconsumed_tail or max(stream[::stride]) > 4):
        raise ValueError("图像尺寸和内容不匹配。")
    return PNG+_chunk(b"IHDR",header)+_chunk(b"IDAT",bytes(pixels))+_chunk(b"IEND",b""), w, h


def _decode(data, thumb=False):
    if not isinstance(data,str) or not data.startswith("data:image/png;base64,") or len(data)>MAX_IMAGE*4//3+40:
        raise ValueError("上传内容必须是栅格图片。")
    try:
        return raster(base64.b64decode(data.split(",",1)[1], validate=True),thumb)
    except binascii.Error as exc:
        raise ValueError("图片编码不正确。") from exc


def identifier(raw):
    return "im_"+hashlib.sha256(raw).hexdigest()[:32]


def ensure(db):
    # Lazy creation. Opening an older project or just listing its library performs no DDL.
    db.execute("""CREATE TABLE IF NOT EXISTS cd_media (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, folder TEXT NOT NULL, alt TEXT NOT NULL,
        w INTEGER NOT NULL, h INTEGER NOT NULL, size INTEGER NOT NULL, revision INTEGER NOT NULL,
        archived INTEGER NOT NULL, changed TEXT NOT NULL, pixels BYTEA NOT NULL, thumb BYTEA)""")


def available(store, db):
    query = ("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cd_media'" if store.engine=="sqlite"
             else "SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name='cd_media'")
    return db.execute(query).fetchone() is not None


def layers(pages, visible=False):
    for pid, page in pages.items():
        for block in page.get("blocks") or []:
            if not isinstance(block,dict) or visible and block.get("visible") is False:
                continue
            if block.get("type") not in ("ui-collection","layer-canvas"):
                continue
            cfg=block.get("config") or {}
            if not isinstance(cfg,dict):
                raise ValueError("图片设置应为对象。")
            if block.get("type")=="ui-collection" and "mediaItems" in cfg:
                items=cfg["mediaItems"]
                if not isinstance(items,list) or not 1<=len(items)<=60:
                    raise ValueError("图片集合应有 1 至 60 张图片。")
                for item in items:
                    if (not isinstance(item,dict) or not isinstance(item.get("alt",""),str) or len(item.get("alt",""))>120
                            or not (item=={"placeholder":True} or "mediaId" in item and not set(item)-{"mediaId","alt"})):
                        raise ValueError("图片集合只接受图库标识和替代文字。")
                    yield pid,item
            if block.get("type")!="layer-canvas":
                continue
            if not isinstance(cfg.get("layers",[]),list):
                raise ValueError("图层设置应为列表。")
            for item in cfg.get("layers",[]):
                if isinstance(item,dict) and item.get("kind")=="image":
                    yield pid,item


def references(pages, visible=False):
    result = {}
    for pid,item in layers(pages,visible):
        if "mediaId" not in item:
            continue
        key=item["mediaId"]
        if not isinstance(key,str) or not KEY.fullmatch(key) or "src" in item:
            raise ValueError("图片引用无效，请从项目图库重新选择。")
        result.setdefault(key,set()).add(pid)
    return result


def hide_unused_sources(pages, template=False):
    """Keep previous image sources in the editor only, including URL-backed albums."""
    for page in pages.values():
        for block in page.get("blocks", []):
            if block.get("type")!="ui-collection":
                continue
            cfg=block.get("config") or {}
            if template or "mediaItems" in cfg:
                direction=cfg.get("direction")
                params=direction.get("params") if isinstance(direction,dict) else None
                if isinstance(params,dict) and "urls" in params:
                    params["urls"]=""


def strip_for_template(pages):
    for _,item in layers(pages):
        for field in ("src","mediaId","alt"):
            item.pop(field,None)
        item.update(placeholder=True)
        if "kind" in item:
            item["locked"]=False


def missing(store, db, refs):
    if not refs:
        return set()
    # The preflight reader yields plain tuples. The live store uses named rows.
    active = {r[0] if isinstance(r,tuple) else r["id"]
              for r in db.execute("SELECT id FROM cd_media WHERE archived=0")} if available(store,db) else set()
    return set(refs)-active


def check_page(store,db,key,schema):
    if missing(store,db,references({key:schema})):
        raise ValueError("页面引用了不存在或已归档的图片，请在项目图库恢复或替换图片。")


def _text(data,key,limit):
    s = data.get(key,"")
    if (not isinstance(s,str) or len(s)>limit or re.search(r"[<>\x00-\x1f\ud800-\udfff]",s)
            or key=="name" and not s.strip()):
        raise ValueError("请检查图片名称、分组与替代文字。")
    return s.strip()


def _pages(db):
    return {r["id"]:json.loads(r["schema_json"]) for r in db.execute("SELECT id,schema_json FROM cd_pages")}


def catalog(store,db):
    refs=references(_pages(db))
    items=[]
    if available(store,db):
        items=store._fetchall(db,"SELECT id,name,folder,alt,w,h,size,revision,archived,changed FROM cd_media ORDER BY changed DESC,id")
        for row in items:
            row["pages"]=sorted(refs.get(row["id"],()))
    return dict(items=items,limit=MAX_PROJECT,capacity=MAX_COUNT,used=sum(r["size"] for r in items))


def change(store,db,data,actor):
    if not isinstance(data,dict) or data.get("confirmed") is not True:
        raise ValueError("请先确认图库操作。")
    op=data.get("op")
    if op not in ("upload","rename","archive","restore","delete"):
        raise ValueError("未知图库操作。")
    now=utc_now_iso()
    if op in ("upload","rename"):
        name,folder,alt=(_text(data,k,n) for k,n in (("name",72),("folder",32),("alt",120)))
    if op=="upload":
        raw,w,h=_decode(data.get("image"))
        thumb=_decode(data["thumb"],True)[0] if data.get("thumb") else None
        key=identifier(raw)
        ensure(db)
        old=store._fetchone(db,"SELECT archived FROM cd_media WHERE id=?",(key,))
        if old:
            if old["archived"]:
                raise ValueError("同一图片已归档，请先在已归档列表中还原。")
            return dict(id=key,reused=True)
        size=store._fetchone(db,"SELECT COUNT(*) AS n,COALESCE(SUM(size),0) AS used FROM cd_media")
        if size["n"]>=MAX_COUNT or size["used"]+len(raw)>MAX_PROJECT:
            raise ValueError("项目图库已满，请清理未引用的图片。")
        store._execute(db,"INSERT INTO cd_media VALUES (?,?,?,?,?,?,?,1,0,?,?,?)",
                       (key,name,folder,alt,w,h,len(raw),now,raw,thumb))
    else:
        key=data.get("id")
        if not isinstance(key,str) or not KEY.fullmatch(key) or not available(store,db):
            raise ValueError("请从项目图库选择图片。")
        prev=store._fetchone(db,"SELECT archived,revision FROM cd_media WHERE id=?",(key,))
        if not prev or type(data.get("revision")) is not int or data["revision"]!=prev["revision"]:
            raise ValueError("图库已有变化，请刷新后重试。")
        where=" WHERE id=? AND revision=?"
        cond=(key,prev["revision"])
        if op=="rename":
            n=store._execute(db,"UPDATE cd_media SET name=?,folder=?,alt=?,changed=?,revision=revision+1"+where,
                             (name,folder,alt,now,*cond))
        else:
            if (op=="archive")==bool(prev["archived"]):
                raise ValueError("请核对归档状态。永久删除前需先归档。")
            if op!="restore" and key in references(_pages(db)):
                raise ValueError("图片仍在页面中使用，请先解除引用。")
            if op=="delete":
                if store._fetchone(db,"SELECT page_id FROM cd_page_snapshots WHERE schema_json LIKE ? LIMIT 1",("%"+key+"%",)):
                    raise ValueError("画布历史仍引用这张图片，请保留归档以便恢复。")
                n=store._execute(db,"DELETE FROM cd_media"+where,cond)
            else:
                n=store._execute(db,"UPDATE cd_media SET archived=?,changed=?,revision=revision+1"+where,
                                 (int(op=="archive"),now,*cond))
        if n!=1:
            raise ValueError("图片已更改，请刷新后重试。")
    store._insert_audit(db,now,actor,"media."+op,"project-media",[key],"项目图库")
    return dict(id=key)


def fetch(store,db,key,thumb=False):
    if available(store,db):
        row=store._fetchone(db,"SELECT "+("COALESCE(thumb,pixels)" if thumb else "pixels")+" AS content FROM cd_media WHERE id=?",(key,))
        if row:
            return bytes(row["content"])


def serve(store,view,suffix,method,body,release,who):
    from .app import _json_response
    editor=view=="edit" and "admin" in who["permissions"]
    match=re.fullmatch(r"/api/v1/media/(im_[0-9a-f]{32})(/thumb)?",suffix)
    if match and method=="GET":
        with ledger.transaction(store) as db:
            if not editor:
                pages=json.loads(release["pages"]) if release else _pages(db)
                if match[2] or match[1] not in references(policy.filter_pages(pages,who),visible=True):
                    return _json_response(404,{"error":"图片不存在。"})
            raw=fetch(store,db,match[1],bool(match[2]))
            return (200,"image/png",raw) if raw else _json_response(404,{"error":"图片不存在。"})
    if not editor or suffix!="/api/v1/media" or method not in ("GET","POST"):
        return _json_response(403,{"error":"请在项目编辑器中管理图库。"})
    with ledger.transaction(store,method=="POST") as db:
        info=change(store,db,json.loads(body),who["login"]) if method=="POST" else {}
        return _json_response(200,{**info,**catalog(store,db)})


def _insert_frozen(store,db,key,raw):
    # Neither original names, groups, user ids, library thumbnails nor EXIF are public content.
    pixels,w,h=raster(raw)
    if pixels!=raw or identifier(raw)!=key:
        raise ValueError("发布图片与页面引用不匹配。")
    store._execute(db,"INSERT INTO cd_media VALUES (?,'','','',?,?,?,1,0,'',?,NULL)",(key,w,h,len(raw),raw))


def freeze(source,src,target,dst,pages):
    refs=references(pages)
    if not refs:
        return
    if missing(source,src,refs):
        raise ValueError("引用的图片缺失或已归档。")
    ensure(dst)
    for key in refs:
        _insert_frozen(target,dst,key,fetch(source,src,key))


def packaged(store,db,pages,archive):
    for key in references(pages):
        raw=fetch(store,db,key)
        if not raw or identifier(raw)!=key:
            raise ValueError("图库内容不完整，请重新发布。")
        archive.writestr("media/"+key+".png",raw)


def restore(store,db,pages,root):
    # Executed inside the same transaction as upgrading/rolling back the runtime definition.
    keys=references(pages)
    if available(store,db):
        db.execute("DELETE FROM cd_media")
    if not keys:
        return
    ensure(db)
    for key in keys:
        asset=root/"media"/(key+".png")
        if not asset.is_file() or asset.is_symlink() or asset.stat().st_size>MAX_IMAGE:
            raise ValueError("缺少发布图片，请重新下载完整版本。")
        _insert_frozen(store,db,key,asset.read_bytes())
