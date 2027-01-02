"""Personal design library and a narrow desktop-only relay to an optional team inbox."""
import hashlib
import ipaddress
import json
import os
import re
import secrets
import webbrowser
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from urllib import error, request
from urllib.parse import urlsplit

from . import designs, submission, public_resources, community_outbox as outbox
from .public_resources import NoRedirect
from .designs import fields, require

FILE = "design-hub.json"
REFS = [
    ("VibeFather", "网站模板、组件与动效", "https://vibefather.ai/"),
    ("设计志", "版式试改与分层设计", "https://finiyang.com/design/"),
    ("模型实测馆", "AI 方案对比", "https://lab.finiyang.com/"),
    ("OP Studio", "图层与设计稿", "https://github.com/ZSeven-W/op-studio"),
    ("OP Design Skills", "排版规范与配色", "https://github.com/ZSeven-W/op-design-skills"),
    ("Semi Design", "筛选与表单", "https://semi.design/zh-CN/"),
    ("Ant Design Pro", "管理工作台", "https://pro.ant.design/zh-CN/"),
    ("Apple HIG", "层次与导航", "https://developer.apple.com/design/human-interface-guidelines/"),
    ("IBM Carbon", "数据表格", "https://carbondesignsystem.com/components/data-table/usage/"),
    ("Fluent 2", "布局与组件", "https://fluent2.microsoft.design/"),
    ("Ant Design", "设计原则", "https://ant.design/docs/spec/introduce-cn"),
]


def web_url(url, inbox=False):
    require(isinstance(url, str) and len(url) <= 400 and url.isascii() and
            not re.search(r'[\s\\<>"\x00-\x1f\x7f]', url), "请填写完整的 HTTPS 网址。")
    parsed = urlsplit(url)
    host = parsed.hostname
    require(host and re.fullmatch(r"[a-zA-Z0-9.-]+", host) and parsed.username is None
            and parsed.password is None and (parsed.port or 0) <= 65535)
    require(parsed.scheme == "https" or (inbox and parsed.scheme == "http" and host == "127.0.0.1"),
            "远程服务和设计参考只允许 HTTPS。")
    if inbox:
        require(not parsed.query and not parsed.fragment and ".." not in parsed.path
                and re.fullmatch(r"[/a-zA-Z0-9_-]*", parsed.path))
    else:
        require("." in host and not parsed.query and not host.endswith((".local", ".internal", ".localhost")),
                "请填写不含查询参数的公开设计网址。")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            require(re.search(r"\.[a-zA-Z]{2,}$", host))
        else:
            raise ValueError("请使用公开设计网站的域名。")
    return url


def profile(center):
    """Not a per-project preference. Neither templates nor restored projects can change this address."""
    try:
        if hasattr(center, "community_profile"):
            cfg = center.community_profile
        else:
            path = Path(os.environ.get("CANVASDESK_COMMUNITY_FILE") or Path.home()/".canvasdesk"/"community.json")
            if path.exists():
                require(not path.is_symlink() and path.stat().st_size <= 4096)
                cfg = json.loads(path.read_text("utf-8"))
            else:
                cfg = outbox.identity(center)
        if not cfg:
            return {}
        fields(cfg, ("key", "url"), ("repo", "official"))
        require(type(cfg.get("official", False)) is bool)
        require(isinstance(cfg["key"], str) and re.fullmatch("[0-9a-f]{64}", cfg["key"]))
        if cfg.get("repo"):
            require(isinstance(cfg["repo"], str) and re.fullmatch("[a-zA-Z0-9-]{1,39}/CanvasDesk(?:-Blocks)?", cfg["repo"]))
        endpoint = web_url(cfg["url"], True).rstrip("/")
        return dict(cfg, url=endpoint, peer=hashlib.sha256((endpoint+" "+cfg["key"]).encode()).hexdigest()[:24])
    except (KeyError, ValueError, OSError, TypeError, RecursionError):
        return {"error": "连接文件无效，请联系管理员。仍可离线使用。"}


# Public downloads are deliberately separate from the authenticated team inbox.
# GitHub repository 1502731292 is CanvasDesk-Blocks. Resolve by stable ID across renames.
KIT_FILE = "templates/workbenches.cdkit.json"
GITHUB_KIT = public_resources.GITHUB + "/contents/" + KIT_FILE + "?ref=main"
RELAY_PATH = "/v1/gallery/workbenches.cdkit.json"
KIT_LIMIT = 360 * 1024


def gallery_url(relay):
    if relay is None:
        return GITHUB_KIT
    try:
        base = web_url(relay, True).rstrip("/")
        addr = urlsplit(base)
        require(not addr.netloc.endswith(":") and addr.port != 0 and "?" not in relay and "#" not in relay and
                (addr.scheme == "https" or addr.port and addr.port >= 1024))
    except (ValueError, TypeError):
        raise ValueError("请输入可信的 HTTPS 中转地址，本机可用 http://127.0.0.1:28711。") from None
    return base + RELAY_PATH


class GallerySourceError(ValueError):
    """Only pass safe status codes to the optional public relay, never GitHub response bodies."""
    def __init__(self, code):
        self.status = 404 if code == 404 else 429
        super().__init__("此来源尚未提供广场文件，可手动导入或使用当前内容。" if self.status == 404 else
                         "来源暂时限制访问，可稍后再试或切换渠道。")


def public_kit(relay=None, *, automatic=False, cdn=False):
    """Team credentials and project data never enter the public downloader."""
    address = public_resources.mirror() + KIT_FILE if cdn else gallery_url(relay)
    mime = "application/json" if relay or cdn else "application/vnd.github.raw+json"
    try:
        raw = public_resources.download(address, KIT_LIMIT, mime)
    except public_resources.Unavailable as exc:
        if automatic:
            raise
        if getattr(exc.__cause__, "code", None) in (403, 429):
            raise GallerySourceError(429) from None
        if isinstance(exc.__cause__, error.HTTPError):
            raise ValueError("广场来源暂不可用，请检查渠道或手动导入。") from None
        message = "中转连接失败，请检查地址或手动导入。" if relay else "GitHub 连接失败，请稍后重试或手动导入。"
        raise ValueError(message) from None
    except error.HTTPError as exc:
        if exc.code in (403, 404, 429):
            raise GallerySourceError(exc.code) from None
        raise ValueError("广场来源暂不可用，请检查渠道或手动导入。") from None
    try:
        return designs.check_kit(json.loads(raw.decode("utf-8-sig")))
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise ValueError("广场文件未通过样板校验，已保留当前内容。") from None


def remote(cfg, msg):
    """No arbitrary routes, environment proxies, automatic redirects, Git or token forwarding."""
    require(cfg.get("peer"), "请先配置团队收件地址，离线时可导出文件。")
    payload = submission.encode(msg)
    require(len(payload) <= submission.MAX_BODY)
    req = request.Request(cfg["url"]+"/v1/community", data=payload, headers={
        "User-Agent": public_resources.GALLERY_AGENT, "Content-Type": "application/json",
        "Authorization": "Bearer "+cfg["key"]})
    try:
        with request.build_opener(request.ProxyHandler({}), NoRedirect()).open(req, timeout=12 if msg["op"]!="inspect" else 150) as resp:
            result = json.loads(resp.read(submission.MAX_BODY+8192))
            require(isinstance(result, dict))
            if msg["op"] == "kit" and result["kit"] is not None:
                designs.check_kit(result["kit"])
            if msg["op"] == "detail":
                if cfg.get("official"):
                    require(submission.content(result["doc"]) == result["doc"], "稿件未通过复核。")
                result["doc"] = submission.content(result["doc"])
            if msg["op"] == "list" and msg.get("scope") == "showcase":
                for entry in result["entries"]:
                    designs.check_design(entry["preview"])
            if msg["op"] == "submit":
                require(type(result.get("id")) is int and result["id"] > 0)
            return result
    except error.HTTPError as exc:
        exc.close()
        if cfg.get("official"):
            if exc.code == 429:
                raise ValueError("提交过于频繁。稿件已保留，请稍后再试。") from None
            if exc.code in (408, 502, 503, 504):
                raise outbox.Offline("社区暂不可用。") from None
            if exc.code == 409:
                raise ValueError("状态已变化或正在处理，请刷新详情后重试。") from None
            if exc.code == 424:
                raise ValueError("仓库尚未连接或无法确认操作。请在审核中核对后再同步。") from None
            if exc.code == 403 and not (exc.headers or {}).get("Content-Type", "").startswith("application/json"):
                raise ValueError("收件服务暂时拒绝访问，请稍后重试。稿件仍保存在本机。") from None
            if exc.code in (401, 403):
                raise ValueError("当前身份无权操作这份稿件。") from None
        if exc.code in (401, 403):
            raise ValueError("当前身份无权访问，请检查邀请文件。") from None
        if exc.code == 400:
            raise ValueError("操作未通过审核，请检查内容、权限或刷新状态。") from None
        if exc.code == 422:
            raise ValueError("审核端 AI 暂不可用，设计仍待审核。") from None
    except (OSError, HTTPException) as exc:
        import ssl
        if isinstance(getattr(exc, "reason", exc), ssl.SSLError):
            raise ValueError("收件地址证书校验失败，已停止发送。") from None
        raise outbox.Offline("无法确认收件结果。保留本机原稿，请稍后重试。") from None
    except (ValueError, KeyError, TypeError, RecursionError):
        pass
    raise ValueError("无法确认收件结果。请保留草稿，恢复连接后检查我的提交或用原稿重试。")


def valid(value):
    fields(value, ("kit", "refs", "drafts"), ("origin",))
    if "origin" in value:
        origin = value["origin"]
        fields(origin, ("via",), ("relay",))
        require(origin["via"] in ("github", "relay", "team", "file", "builtin"))
        require(("relay" in origin) == (origin["via"] == "relay"))
        if "relay" in origin:
            require(isinstance(origin["relay"], str))
            gallery_url(origin["relay"])
    require(isinstance(value["refs"], list) and len(value["refs"]) <= 60)
    require(isinstance(value["drafts"], list) and len(value["drafts"]) <= 30)
    if value["kit"] is not None:
        designs.check_kit(value["kit"])
    for ref in value["refs"]:
        fields(ref, ("name", "url"))
        designs.label(ref["name"])
        web_url(ref["url"])
    for draft in value["drafts"]:
        fields(draft, ("id", "doc"))
        require(re.fullmatch("[a-f0-9]{32}", draft["id"]) and submission.content(draft["doc"]) == draft["doc"])
    return True


def library(center):
    data = center.read_personal(FILE, "studio", valid, "设计广场")
    if "error" in data:
        raise ValueError(data["error"])
    return data["revision"], data["studio"] or dict(kit=None, refs=[], drafts=[])


def template(center, data):
    fields(data, ("gallery", "confirm", "name", "engine"), ("demo", "port", "revision"))
    require(data["confirm"] is True and type(data.get("demo", False)) is bool)
    selection = data["gallery"]
    if isinstance(selection, dict) and "kit" in selection:
        fields(selection, ("kit",))
        revision, state = library(center)
        require(data.get("revision") == revision and state["kit"], "样板包已变化，请重新选择。")
        for item in state["kit"]["templates"]:
            if item["id"] == selection["kit"]:
                return item
        raise ValueError("请重新选择已加载的工作台。")
    if isinstance(selection,dict) and "studio" in selection:
        fields(selection, ("studio","version"))
        item=selection["studio"]
        designs.check_kit(dict(format="canvasdesk.studio-1",name="工作台模板",samples=[],templates=[item]),studio=True)
        return item
    fields(selection, ("design",))
    return dict(design=designs.check_design(selection["design"]))


def handle(center, method, body, store=None, source_project=None):
    if method == "GET":
        cfg = profile(center)
        with center.lock:
            revision, state = library(center)
            if outbox.SUBMISSIONS_ENABLED:
                pending = [k for k, v in outbox.queued(center).items() if v["peer"] == cfg.get("peer")]
            else:
                # Only redact the response. Saving a kit or a reference must preserve drafts.
                state, pending = dict(state, drafts=[]), []
        return dict(revision=revision, **state, builtin=designs.bundled(), references=REFS, pending=pending,
                    submissions=outbox.SUBMISSIONS_ENABLED,
                    demo=bool(getattr(center, "community_demo", False)), project=store is not None,
                    connection={k: cfg[k] for k in ("url", "peer", "repo", "error", "official") if k in cfg})
    require(method == "POST" and 0 < len(body) <= 384*1024, "请使用小于 384 KB 的样板文件。")
    data = json.loads(body)
    require(isinstance(data, dict))
    op = data.get("op")
    if not outbox.SUBMISSIONS_ENABLED:
        require(op in ("samples", "create", "import-network", "mount", "kit", "open", "add-ref", "remove-ref", "detail")
                or (op == "list" and data.get("scope") == "showcase"), "投稿与审核暂未开放。")
    if op == "samples":
        with center.lock:
            _, state = library(center)
            return dict(samples=(state["kit"] or {}).get("samples", []))
    if op in ("preview", "ai"):
        if op == "preview":
            fields(data, ("op", "doc"))
            doc = submission.content(data["doc"])
            return dict(doc=doc, input=submission.analysis_input(doc))
        fields(data, ("op", "doc", "provider", "confirm"))
        doc = submission.content(data["doc"])
        require(data["confirm"] is True and doc == data["doc"], "请先检查模型将收到的匿名内容。")
        return submission.inspect_draft(store, data["provider"], doc)
    if op == "create":
        fields(data, ("op", "project"))
        require(isinstance(data["project"], dict) and "gallery" in data["project"])
        with center.lock, closing(center.connect()) as db:
            if isinstance(data["project"].get("gallery"),dict) and "studio" in data["project"]["gallery"]:
                return center.create(db, data["project"], source_project=source_project)
            return center.create(db, data["project"])
    cfg = profile(center) if op in ("import-network", "kit", "list", "detail", "send", "repository",
                                    "decide", "inspect", "withdraw", "publish", "sync", "reconcile") else {}
    if op == "import-network":
        fields(data, ("op", "revision", "confirm", "via"), ("relay", "peer"))
        via = data["via"]
        require(via in ("auto", "github", "relay", "team") and data["confirm"] is True)
        require(("peer" in data) == (via == "team") and ("relay" in data) == (via == "relay"))
        with center.lock:
            require(data["revision"] == library(center)[0], "广场已变化，请重新打开。")
        # Do not hold the project lock during network access. Recheck the revision before committing.
        # Persist the logical GitHub subscription, not a transport choice. Older clients can reopen it.
        origin = dict(via="github" if via == "auto" else via)
        if via == "auto":
            try:
                via, received = public_resources.automatic(
                    lambda source: public_kit(automatic=True, cdn=source == "cdn"))
            except public_resources.Unavailable:
                via = "offline"
        elif via == "team":
            require(cfg.get("peer") and not cfg.get("official") and data["peer"] == cfg["peer"], "团队地址已变化，请重新打开广场。")
            received = remote(cfg, {"op": "kit"})["kit"]
            require(received is not None, "此团队还没有提供样板。")
        else:
            if via == "relay":
                require(isinstance(data["relay"], str), "请输入中转地址。")
                origin["relay"] = data["relay"].strip().rstrip("/")
            received = public_kit(origin.get("relay"))
    if op in ("publish", "sync", "reconcile"):
        fields(data, ("op", "peer", "id", "confirm"))
        require(cfg.get("official") and data.pop("peer") == cfg["peer"] and data["confirm"] is True)
        designs.number(data["id"], 1, 2**53-1)
        entry = remote(cfg, dict(op="detail", id=data["id"]))
        require(op == "sync" or (entry["reviewer"] and not entry["mine"]))
        if op == "publish":
            require(entry["verdict"] == "pass")
            if entry["doc"]["kind"] == "template":
                # Reconstruct a portable template from the immutable anonymous shape.
                data["kit"] = submission.contribution(entry["doc"], data["id"])
        return remote(cfg, data)
    if op in ("kit", "list", "detail", "withdraw", "decide", "inspect"):
        if op == "list":
            fields(data, ("op", "peer", "scope"), ("before",))
            require(data["scope"] in ("review", "showcase", "mine", "history"))
            if "before" in data:
                designs.number(data["before"], 1, 2**63-1)
        elif op == "kit":
            fields(data, ("op", "peer"))
        else:
            designs.number(data.get("id"), 1, 2**63-1)
            if op == "detail":
                fields(data, ("op", "peer", "id"))
            else:
                require(data.get("confirm") is True)
                if op == "decide":
                    fields(data, ("op", "peer", "id", "state", "remark", "confirm"))
                    require(data["state"] in ("featured", "returned", "done"))
                    data["remark"] = submission.redact(data["remark"], 320)
                else:
                    fields(data, ("op", "peer", "id", "confirm"))
        require(cfg.get("peer") and cfg["peer"] == data.pop("peer", None),
                "收件地址已变化，请重新打开设计广场。")
        if not outbox.SUBMISSIONS_ENABLED and op in ("list", "detail"):
            result = remote(cfg, data)
            if op == "list":
                return dict(entries=[dict(r, mine=False) for r in result["entries"]
                                     if r["state"] == "featured" and r["kind"] == "template"],
                            more=result["more"], reviewer=False, actor="")
            require(result["state"] == "featured" and result["doc"]["kind"] == "template",
                    "只能查看已展示的作品。")
            return dict(id=data["id"], doc=result["doc"], state="featured", reviewer=False, mine=False)
        if cfg.get("official") and op == "inspect":
            item = remote(cfg, dict(op="detail", id=data["id"]))
            require(item["reviewer"] and not item["mine"] and item["state"] == "waiting")
            report = submission.inspect_draft(None, "cli", item["doc"], reviewer=True)
            result = remote(cfg, dict(data, verdict=report["verdict"]))
            return dict(result, reason=report["reason"])
        return remote(cfg, data)
    if op == "repository":
        fields(data, ("op", "id", "peer", "confirm"))
        require(data["confirm"] is True and cfg.get("repo") and cfg.get("peer") == data["peer"])
        designs.number(data["id"], 1, 2**63-1)
        entry = remote(cfg, dict(op="detail", id=data["id"]))
        doc = entry["doc"]
        require((entry["mine"] or entry["reviewer"]) and doc["kind"] != "template")
        page = "compare/main..."+doc["head"] if doc["kind"] == "pr" else "issues/new"
        require(webbrowser.open("https://github.com/"+cfg["repo"]+"/"+page), "请在浏览器里手动打开仓库。")
        return {"ok": True}
    if op == "open":
        fields(data, ("op", "url", "confirm"))
        require(data["confirm"] is True)
        url = web_url(data["url"])
        with center.lock:
            _, state = library(center)
            require(url in {r["url"] for r in state["refs"]} | {t[2] for t in REFS})
        require(webbrowser.open(url), "请复制网址到浏览器。")
        return {"ok": True}
    with center.lock:
        revision, state = library(center)
        require(revision == data.get("revision") and data.get("confirm") is True,
                "请确认操作。若其他窗口有更新，请重新打开设计广场。")
        drafts, refs = state["drafts"], state["refs"]
        result = {}
        if op == "import-network":
            if via == "offline":
                return dict(via="cache" if state["kit"] else "builtin", revision=revision)
            if via == "cdn" and state.get("origin") == {"via": "github"} and state.get("kit") != received:
                # The CDN may still serve an older main. Never replace a saved copy on disagreement.
                return dict(via="stale", revision=revision)
            result["via"] = via
            state.update(kit=received, origin=origin)
        elif op == "mount":
            fields(data, ("op", "kit", "revision", "confirm"))
            choice = data["kit"]
            state["kit"] = designs.bundled() if choice == "builtin" else (
                designs.check_kit(choice) if choice is not None else None)
            state["origin"] = {"via": "file" if isinstance(choice, dict) else "builtin"}
        elif op == "add-ref":
            ref = data.get("ref")
            fields(ref, ("name", "url"))
            designs.label(ref["name"])
            url = web_url(ref["url"])
            require(len(refs) < 60 and url not in {r["url"] for r in refs} | {t[2] for t in REFS}, "网址重复或收藏已满。")
            refs.insert(0, ref)
        elif op == "remove-ref":
            ref = next((r for r in refs if r["url"] == data.get("url")), None)
            require(ref)
            refs.remove(ref)
        elif op == "save":
            doc = submission.content(data.get("doc"))
            require(doc == data["doc"] and len(drafts) < 30, "请先检查脱敏结果，最多可保存 30 份本机草稿。")
            result["id"] = secrets.token_hex(16)
            drafts.insert(0, dict(id=result["id"], doc=doc))
        elif op in ("remove", "send", "cancel-send"):
            draft = next((d for d in drafts if d["id"] == data.get("id")), None)
            require(draft, "草稿不存在。")
            require(draft["id"] not in center.sending, "正在提交，请稍后查看收件状态。")
            if op in ("remove", "cancel-send"):
                outbox.cancel(center, draft["id"])
                if op == "cancel-send":
                    return {"stopped": True}
                drafts.remove(draft)
        else:
            raise ValueError("请检查广场操作。")
        if op != "send":
            return dict(**result, **center.write_personal(FILE, studio=state))
    # No project/database lock during network calls. Retry the same immutable ticket after a timeout.
    require(cfg.get("peer") and data.get("peer") == cfg["peer"], "请重新核对收件地址。")
    if cfg.get("official"):
        return outbox.deliver(center, cfg, draft)
    receipt = remote(cfg, dict(op="submit", ticket=draft["id"], doc=draft["doc"], confirm=True))
    with center.lock:
        _, current = library(center)
        if draft in current["drafts"]:
            current["drafts"].remove(draft)
            center.write_personal(FILE, studio=current)
    return receipt
