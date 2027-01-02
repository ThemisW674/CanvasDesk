"""
CanvasDesk Registry Source & Version Update Engine (`server/registry.py`)
-------------------------------------------------------------------------
Supports subscribing to external & local `registry.json` feeds:
  - `builtin_core`: built-in neutral core starter samples (`extensions/core-registry.json`)
  - `github_raw`: GitHub repositories (auto-normalizes github.com -> raw.githubusercontent.com)
  - `http_json`: enterprise internal GitLab / HTTP artifact servers (masked Bearer token)
  - `local_dir`: local directory or private registry folder (e.g. `extensions/private-registry.json`)

Enforces:
  - Strict SHA-256 checksum verification when declared in manifest
  - Full AST & service_bridge security gate before activating remote packs/adapters
  - Local-edit conflict protection (`locallyModified=True` never silently overwritten)
  - Supports capability packs, programmable connector adapters, style/motion/SVG assets, and bundles
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .db import ROOT_DIR
from .plugins import validate_connector_adapter_code, validate_plugin_pack


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def normalize_registry_url(raw_url: str, kind: str) -> str:
    u = str(raw_url or "").strip()
    if kind == "github_raw" or u.startswith("https://github.com/"):
        # https://github.com/org/repo -> https://raw.githubusercontent.com/org/repo/main/registry.json
        m_repo = re.match(r"^https://github\.com/([^/\s]+)/([^/\s#?]+?)(?:\.git)?/?$", u)
        if m_repo:
            return f"https://raw.githubusercontent.com/{m_repo.group(1)}/{m_repo.group(2)}/main/registry.json"
        # https://github.com/org/repo/blob/branch/path/file.json -> raw.githubusercontent.com
        m_blob = re.match(r"^https://github\.com/([^/\s]+)/([^/\s]+)/blob/([^/\s]+)/(.+)$", u)
        if m_blob:
            return f"https://raw.githubusercontent.com/{m_blob.group(1)}/{m_blob.group(2)}/{m_blob.group(3)}/{m_blob.group(4)}"
    return u


def _resolve_local_manifest_path(raw_path: str) -> Path:
    s = str(raw_path or "").strip()
    if s.startswith("local://"):
        s = s[len("local://"):]
    # Existing databases can keep the original relative registry URLs.
    aliases = {
        "plugins/core-registry.json": "extensions/core-registry.json",
        "private-registry": "extensions/private-registry.json",
        "extensions/official/registry.json": "extensions/core-registry.json",
        "extensions/private": "extensions/private-registry.json",
        "extensions/private/registry.json": "extensions/private-registry.json",
        "private-registry/registry.json": "extensions/private-registry.json",
    }
    p = Path(aliases.get(s.rstrip("/"), s))
    if not p.is_absolute():
        p = (ROOT_DIR / p).resolve()
    else:
        p = p.resolve()
    if p.is_dir():
        p = p / "registry.json"
    return p


def legacy_source(source):
    return (source.get("enabled") and source.get("kind") == "local_dir" and
            _resolve_local_manifest_path(source["url"]) == ROOT_DIR / "extensions/private-registry.json")


def is_private_pack(store: Any, record: dict[str, Any]) -> bool:
    """Only a matching installation from the enabled local private registry gets its helpers."""
    if record.get("locallyModified") or not record.get("installedSha256"):
        return False
    source = store.get_registry_source_secret(record["sourceId"])
    siblings = getattr(store, "side_libraries", None)
    if siblings is not None and (record["sourceId"] in siblings or getattr(store, "isolated_libraries", False)):
        library = siblings.get(record["sourceId"])
        return bool(library and (not source or legacy_source(source)) and library.matches(record))
    if not source or not legacy_source(source):
        return False
    manifest = _resolve_local_manifest_path(source["url"])
    if manifest != ROOT_DIR / "extensions/private-registry.json" or not manifest.is_file():
        return False
    for item in json.loads(manifest.read_text(encoding="utf-8")).get("items", []):
        if item["id"] == record["id"] and item.get("sha256") == record["installedSha256"]:
            path = (manifest.parent / item["file"]).resolve()
            if path.parent != manifest.parent or not path.name.startswith("private-") or not path.is_file():
                return False
            data = path.read_bytes()
            return sha256_bytes(data) == record["installedSha256"] and json.loads(data) == record["pack"]
    return False


def _fetch_bytes(source: dict[str, Any], rel_or_url: str = "") -> tuple[bytes, str]:
    kind = source["kind"]
    base_url = normalize_registry_url(source["url"], kind)
    token = source.get("authToken") or ""

    if kind in {"builtin_core", "local_dir"}:
        manifest_path = _resolve_local_manifest_path(base_url)
        if not rel_or_url:
            if not manifest_path.is_file():
                raise FileNotFoundError(f"未找到本地源清单文件：{manifest_path}")
            return manifest_path.read_bytes(), str(manifest_path)
        target = (manifest_path.parent / rel_or_url).resolve()
        if manifest_path.parent not in target.parents:
            raise ValueError("安全拦截：本地源清单条目禁止路径穿越出源目录")
        if not target.is_file():
            raise FileNotFoundError(f"未找到本地源资源文件：{rel_or_url}")
        return target.read_bytes(), str(target)

    # Remote HTTP / GitHub Raw
    if not base_url.startswith(("http://", "https://")):
        raise ValueError("远程源地址必须以 http:// 或 https:// 开头")
    target_url = base_url if not rel_or_url else urllib.parse.urljoin(base_url, rel_or_url)
    if not target_url.startswith(("http://", "https://")):
        raise ValueError("安全拦截：仅允许 http/https 资源地址")
    headers = {"Accept": "application/json", "User-Agent": "CanvasDesk-Registry/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(target_url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read(8 * 1024 * 1024)
    return raw, target_url


def _annotate_items(store: Any, source_id: str, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    installed_plugins = {p["id"]: p for p in store.list_plugins()}
    installed_assets = {a["id"]: a for a in store.list_assets()}
    installed_adapters = {a["id"]: a for a in store.list_connector_adapters()}
    out: list[dict[str, Any]] = []
    for raw_item in (manifest.get("items") or []):
        if not isinstance(raw_item, dict) or not raw_item.get("id"):
            continue
        it = dict(raw_item)
        iid = str(it["id"])
        kind = str(it.get("kind") or "universal_pack")
        remote_ver = str(it.get("version") or "1.0.0")
        remote_sha = str(it.get("sha256") or "")
        status = "not_installed"
        local_ver = ""
        locally_modified = False

        if kind == "universal_pack" and iid in installed_plugins:
            loc = installed_plugins[iid]
            local_ver = loc.get("version") or "1.0.0"
            locally_modified = bool(loc.get("locallyModified"))
            same = (local_ver == remote_ver) and (not remote_sha or loc.get("installedSha256") == remote_sha)
            status = "up_to_date" if same else ("conflict_local_edit" if locally_modified else "update_available")
        elif kind == "style_asset" and iid in installed_assets:
            loc = installed_assets[iid]
            local_ver = loc.get("version") or "1.0.0"
            status = "up_to_date" if local_ver == remote_ver else "update_available"
        elif kind == "connector_adapter" and iid in installed_adapters:
            loc = installed_adapters[iid]
            local_ver = loc.get("version") or "1.0.0"
            status = "up_to_date" if local_ver == remote_ver else "update_available"
        elif kind == "bundle":
            pack_ids = it.get("packIds") or []
            if pack_ids and all(pid in installed_plugins for pid in pack_ids):
                status = "up_to_date"

        it["sourceId"] = source_id
        it["installStatus"] = status
        it["localVersion"] = local_ver
        it["locallyModified"] = locally_modified
        out.append(it)
    return out


def sync_registry_source(store: Any, source_id: str) -> dict[str, Any]:
    src = store.get_registry_source_secret(source_id)
    if not src:
        return {"ok": False, "error": f"未找到源：{source_id}"}
    try:
        raw, resolved = _fetch_bytes(src)
        manifest = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(manifest, dict) or not isinstance(manifest.get("items"), list):
            return {"ok": False, "error": "源清单格式非法：必须包含 items 数组"}
        store.update_registry_cache(source_id, manifest)
        annotated = _annotate_items(store, source_id, manifest)
        return {
            "ok": True,
            "source": store.get_registry_source_secret(source_id)["name"],
            "sourceId": source_id,
            "resolvedUrl": resolved,
            "registryName": manifest.get("name") or src["name"],
            "registryVersion": manifest.get("registryVersion") or "1.0.0",
            "items": annotated,
            "updateCount": sum(1 for i in annotated if i["installStatus"] in {"update_available", "conflict_local_edit"}),
        }
    except Exception as exc:
        return {"ok": False, "error": f"拉取源清单失败：{exc}"}


def list_all_registry_catalog(store: Any) -> dict[str, Any]:
    sources = store.list_registry_sources()
    all_items: list[dict[str, Any]] = []
    for s in sources:
        if not s.get("enabled"):
            continue
        sec = store.get_registry_source_secret(s["id"])
        if not sec:
            continue
        manifest = sec.get("cachedManifest") or {}
        if not manifest.get("items") and sec["kind"] in {"builtin_core", "local_dir"}:
            # Auto-hydrate local/builtin manifest cleanly on first read
            synced = sync_registry_source(store, s["id"])
            if synced.get("ok"):
                all_items.extend(synced.get("items") or [])
                continue
        if isinstance(manifest, dict) and isinstance(manifest.get("items"), list):
            all_items.extend(_annotate_items(store, s["id"], manifest))
    return {"sources": store.list_registry_sources(), "items": all_items}


def install_registry_item(
    store: Any,
    source_id: str,
    item_id: str,
    *,
    force: bool = False,
    operator: str = "管理员",
) -> dict[str, Any]:
    src = store.get_registry_source_secret(source_id)
    if not src:
        return {"ok": False, "error": f"未找到源：{source_id}"}
    manifest = src.get("cachedManifest") or {}
    if not manifest.get("items"):
        sync_res = sync_registry_source(store, source_id)
        if not sync_res.get("ok"):
            return sync_res
        src = store.get_registry_source_secret(source_id) or src
        manifest = src.get("cachedManifest") or {}

    item = next((i for i in (manifest.get("items") or []) if isinstance(i, dict) and i.get("id") == item_id), None)
    if not item:
        return {"ok": False, "error": f"源 {source_id} 中未找到条目：{item_id}"}

    kind = str(item.get("kind") or "universal_pack")
    ver = str(item.get("version") or "1.0.0")
    expected_sha = str(item.get("sha256") or "").strip().lower()

    if kind == "bundle":
        pack_ids = [str(pid) for pid in (item.get("packIds") or [])]
        if not pack_ids:
            return {"ok": False, "error": "组合清单缺少 packIds"}
        installed, failed = [], []
        for pid in pack_ids:
            sub = install_registry_item(store, source_id, pid, force=force, operator=operator)
            if sub.get("ok"):
                installed.append(sub)
            else:
                failed.append({"id": pid, "error": sub.get("error")})
        return {"ok": len(installed) > 0 and len(failed) == 0, "kind": "bundle", "bundleId": item_id, "installedCount": len(installed), "failed": failed}

    # Fetch payload (inline or relative file/URL)
    if isinstance(item.get("payload"), dict):
        raw_bytes = json.dumps(item["payload"], ensure_ascii=False, sort_keys=True).encode("utf-8")
        obj = item["payload"]
    else:
        rel = str(item.get("file") or item.get("downloadUrl") or "").strip()
        if not rel:
            return {"ok": False, "error": f"条目 {item_id} 缺少 payload / file / downloadUrl"}
        raw_bytes, _ = _fetch_bytes(src, rel)
        actual_sha = sha256_bytes(raw_bytes)
        if expected_sha and actual_sha != expected_sha:
            return {"ok": False, "error": f"安全门禁拦截：SHA-256 校验不一致（期望 {expected_sha[:12]}…，实际 {actual_sha[:12]}…）"}
        obj = json.loads(raw_bytes.decode("utf-8-sig"))
    actual_sha = sha256_bytes(raw_bytes)

    if kind == "style_asset":
        asset = store.save_asset(
            asset_id=str(obj.get("id") or item_id),
            category=str(obj.get("category") or item.get("assetCategory") or "motion"),
            name=str(obj.get("name") or item.get("name") or item_id),
            desc=str(obj.get("desc") or item.get("desc") or ""),
            payload=obj.get("payload") if isinstance(obj.get("payload"), dict) else obj,
            version=ver,
            source_id=source_id,
        )
        return {"ok": True, "kind": "style_asset", "asset": asset, "version": ver}

    if kind == "connector_adapter":
        code = str(obj.get("adapterCode") or "")
        errs = validate_connector_adapter_code(code)
        if errs:
            return {"ok": False, "error": "数据源适配器 AST 门禁拦截：" + "；".join(errs[:3])}
        saved = store.save_connector_adapter(
            str(obj.get("id") or item_id),
            {
                "name": obj.get("name") or item.get("name") or item_id,
                "adapterKind": obj.get("adapterKind") or "rest_json",
                "version": ver,
                "sourceId": source_id,
                "endpointUrl": obj.get("endpointUrl") or "",
                "authHeader": obj.get("authHeader") or "Authorization",
                "targetNamespace": obj.get("targetNamespace") or item_id,
                "adapterCode": code,
            },
            operator=operator,
        )
        return {"ok": True, "kind": "connector_adapter", "adapter": saved, "version": ver}

    return _install_pack(store, source_id, item_id, obj, ver, actual_sha, force, operator)


def _install_pack(store, source_id, item_id, obj, ver, actual_sha, force, operator):
    existing = store.get_plugin(str(obj.get("id") or item_id))
    if existing and existing.get("locallyModified") and not force:
        return {
            "ok": False,
            "conflict": True,
            "error": f"保护拦截：本地已修改过「{existing['name']}」代码，为防止覆盖请先导出备份或勾选「强制覆盖更新」",
        }
    val = validate_plugin_pack(obj, check_env_policy=True)
    if not val.get("ok"):
        return {"ok": False, "error": "安全门禁拦截：" + "；".join(val.get("errors") or ["校验失败"])}
    res = store.install_plugin(obj, tier=val["tier"], operator=operator, version=ver, source_id=source_id, sha256=actual_sha, locally_modified=False)
    # If pack declares service_bridge and endpoint doesn't exist yet, register a safe fallback_demo endpoint automatically!
    be = obj.get("backend") if isinstance(obj.get("backend"), dict) else {}
    if be.get("kind") == "service_bridge" and be.get("serviceRef"):
        sref = str(be["serviceRef"])
        if not store.get_service_endpoint_secret(sref):
            store.save_service_endpoint(
                sref,
                {
                    "name": f"{obj.get('name', sref)} · 桥接服务",
                    "workbench": obj.get("sourceWorkbench") or "custom",
                    "mode": "fallback_demo",
                    "baseUrl": be.get("defaultBaseUrl") or "",
                    "healthPath": be.get("healthPath") or "/api/health",
                    "allowFallback": True,
                },
                operator=operator,
            )
    return {"ok": True, "kind": "universal_pack", "plugin": res["plugin"], "audit": res.get("audit"), "version": ver}


def library_files() -> dict[str, str]:
    """Serve only the browser assets listed by the local library, never Python, SQL or user files."""
    folder = ROOT_DIR / "extensions"

    def read(name):
        path = folder / name
        if path.parent != folder or path.is_symlink() or path.suffix not in {".js", ".json", ".html", ".sig", ".css"}:
            raise ValueError("进阶库清单包含无效文件")
        return path.read_bytes().decode("utf-8")

    files = {"registry.json": read("registry.json"), "runtime.sig": read("runtime.sig")}
    runtime = json.loads(files["registry.json"])["runtime"]
    for name in runtime["hashes"]:
        files[name] = read(name)
    for part in runtime["catalogs"]:
        name = part["file"]
        if part.get("optional") and not (folder / name).exists():
            continue
        files[name] = read(name)
        for item in json.loads(files[name])["items"]:
            if item["kind"] == "universal_pack":
                files[item["file"]] = read(item["file"])
    return files


def enable_local_pack(store, item_id, digest):
    """Match an explicitly selected block against the server's own manifests; never accept client code."""
    for filename, kind in (("core-registry.json", "builtin_core"), ("private-registry.json", "local_dir")):
        url = "extensions/" + filename
        path = ROOT_DIR / url
        if not path.is_file() or path.is_symlink():
            continue
        catalog = json.loads(path.read_text("utf-8"))
        item = next((i for i in catalog["items"] if i["kind"] == "universal_pack" and i["id"] == item_id), None)
        if not item:
            continue
        src = catalog["registryId"]
        old = store.get_registry_source_secret(src)
        installed = store.get_plugin(item_id)
        if old and (not old["enabled"] or old["kind"] != kind or _resolve_local_manifest_path(old["url"]) != path):
            raise ValueError("项目已停用该来源或同名来源指向其他位置，请先检查扩展源。")
        if installed and (installed.get("locallyModified") or installed.get("sourceId") != src or not installed["enabled"]):
            raise ValueError("保留了项目内已修改、已停用或来自其他来源的同名积木。")
        asset = path.parent / item["file"]
        if (asset.parent != path.parent or asset.is_symlink() or not digest or item.get("sha256") != digest
                or sha256_bytes(asset.read_bytes()) != digest):
            raise ValueError("项目服务和进阶库版本不同，请刷新挂载后再启用。")
        if not old:
            store.save_registry_source(src, {"name": catalog["name"], "url": url, "kind": kind})
        sync = sync_registry_source(store, src)
        if not sync["ok"]:
            return sync
        result = install_registry_item(store, src, item_id)
        return {"ok": True} if result.get("ok") else result
    raise ValueError("服务端未提供同版组件，不能从浏览器安装代码。")


def authenticated_manifest(files):
    """Authenticate bytes before interpreting any asset metadata."""
    import base64
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.exceptions import InvalidSignature
    except ImportError:
        raise ValueError("在线安装需要 cryptography，请安装 server/requirements.txt 中的依赖。") from None
    if not isinstance(files, dict) or not all(isinstance(v, str) for v in files.values()):
        raise ValueError("组件内容无效")
    try:
        raw = files["registry.json"].encode()
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode("6omDiznzQM/A2QpIfo03ajbH84wqVBqrHCOgMtAn9Ok="))
        key.verify(base64.b64decode(files["runtime.sig"].strip(), validate=True), raw)
        return json.loads(raw)
    except (InvalidSignature, KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("进阶库签名、宿主版本或文件校验失败，请核对来源及客户端版本。") from exc


def valid_color_set(item):
    """A saved palette is inert data and remains usable without its signed source."""
    if not isinstance(item, dict) or set(item) != {"id", "name", "use", "colors", "series"}:
        return False
    key, colors, series = item["id"], item["colors"], item["series"]
    return (isinstance(key, str) and key != "inherit" and re.fullmatch(r"[a-z][a-z0-9-]{0,39}", key) is not None
            and all(isinstance(item[k], str) and re.fullmatch(r"[^<>\x00-\x1f]{1,30}", item[k]) for k in ("name", "use"))
            and isinstance(colors, dict) and set(colors) == {"accentColor", "sidebarBg", "canvasBg", "surfaceBg"}
            and isinstance(series, list) and len(series) == 6
            and all(isinstance(h, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", h) for h in [*colors.values(), *series]))


def valid_studio_preset(item, schemes):
    """Declarative choices only. Renderers are part of the signed runtime, never the project."""
    required = {"id", "name", "property", "types", "fields", "version", "hint"}
    if not isinstance(item, dict) or not required <= item.keys() <= required | {"palette"}:
        return False
    kinds, fields = item["types"], item["fields"]
    return (item["property"] in ("patternView", "patternStyle", "patternMotion", "patternAction")
            and isinstance(item["id"], str) and item["id"] != "inherit"
            and re.fullmatch("[a-z][a-z0-9-]{0,39}", item["id"]) is not None
            and type(item["version"]) is int and item["version"] == 1
            and all(isinstance(item[k], str) and re.fullmatch(r"[^<>\x00-\x1f]{1,120}", item[k]) for k in ("name", "hint"))
            and isinstance(kinds, list) and 1 <= len(kinds) <= 32
            and all(isinstance(k, str) and re.fullmatch(r"\*|[a-z][a-z0-9-]{0,47}", k) for k in kinds)
            and isinstance(fields, list) and all(k in ("label","value","group","date","peer") for k in fields)
            and len(fields) == len(set(fields))
            and ("palette" not in item or item["property"] == "patternStyle" and isinstance(item["palette"], str)
                 and item["palette"] in schemes))


def valid_design_preset(item, schemes):
    """Only existing UI operations without IDs, records, bindings, actions with side effects or scripts."""
    if (not isinstance(item,dict) or set(item)!={"id","type","name","version","layers"}
            or not isinstance(item["id"],str) or not re.fullmatch("[a-z][a-z0-9-]{0,39}",item["id"])
            or not isinstance(item["name"],str) or not re.fullmatch(r"[^<>\x00-\x1f]{1,30}",item["name"])
            or type(item["version"]) is not int or item["version"]!=1 or item["type"] not in ("fin-grid","ui-interval")):
        return False
    layers=item["layers"]
    if not isinstance(layers,dict) or set(layers)!={"look","palette","motion","action"}:
        return False
    def props(key,*values):
        return [dict(op="set_property",property=key,part="self",value=v) for v in values]
    table=item["type"]=="fin-grid"
    look=([dict(op="set_density",density=d) for d in ("compact","standard","comfortable")]
          if table else props("rangeView","plain","bars","line"))
    action=props("selectionTools","auto","off") if table else props("rangeApply","release","confirm")
    return (layers["look"] in look and layers["action"] in action
            and layers["palette"] in [dict(op="set_palette",scope="block",scheme=s) for s in schemes]
            and layers["motion"] in [dict(op="set_motion",part="self",recipe=m)
                                     for m in ("soft","crisp","glow","inherit","off")])


def signed_manifest(files):
    """Public installs accept a single core catalog and never accept server helpers."""
    manifest = authenticated_manifest(files)
    try:
        runtime = manifest["runtime"]
        minimum = tuple(map(int, manifest.get("minHostVersion", "0.0.0").split(".")))
        if (manifest["registryId"] != "canvasdesk_advanced" or runtime["apiVersion"] != 1
                or len(minimum) != 3 or minimum > (0, 9, 52)):
            raise ValueError("请升级 CanvasDesk 后再安装此版本")
        colors = manifest.get("colorLibrary", [])
        if (not isinstance(colors, list) or len(colors) > 64 or not all(map(valid_color_set, colors))
                or len({c["id"] for c in colors}) != len(colors)):
            raise ValueError("配色库无效。")
        patterns = manifest.get("studioPresets", [])
        if (not isinstance(patterns, list) or len(patterns) > 96
                or patterns and "studio-presets.js" not in runtime["modules"]
                or not all(valid_studio_preset(p, {c["id"] for c in colors}) for p in patterns)
                or len({p["id"] for p in patterns}) != len(patterns)):
            raise ValueError("附属预设目录无效。")
        recipes = manifest.get("designPresets", [])
        if (not isinstance(recipes,list) or len(recipes)>32
                or not all(valid_design_preset(r,{p["id"] for p in colors}) for r in recipes)
                or len({r["id"] for r in recipes})!=len(recipes)):
            raise ValueError("组合预设无效。")
        catalog, = runtime["catalogs"]
        if catalog.get("optional") or catalog["file"] != "core-registry.json":
            raise ValueError("仅支持公开目录")
        return manifest
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("进阶库签名、宿主版本或文件校验失败，请核对来源及客户端版本。") from exc


def public_asset_name(name):
    return bool(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(?:js|css|html|json)", name)
                and not name.lower().startswith("private"))


def verify_library(files):
    """Accept only a complete signed public release. Never accept helper modules or private catalogs."""
    runtime = signed_manifest(files)["runtime"]
    try:
        hashes = dict(runtime["hashes"])
        catalog, = runtime["catalogs"]
        hashes[catalog["file"]] = catalog["sha256"]
        if sha256_bytes(files[catalog["file"]].encode()) != catalog["sha256"]:
            raise ValueError("服务目录摘要不匹配")
        for item in json.loads(files[catalog["file"]])["items"]:
            if item.get("file"):
                if item["file"] in hashes:
                    raise ValueError("组件文件重复")
                hashes[item["file"]] = item["sha256"]
        if set(files) != set(hashes) | {"registry.json", "runtime.sig"}:
            raise ValueError("文件集合不匹配")
        for name, digest in hashes.items():
            if not public_asset_name(name) or sha256_bytes(files[name].encode()) != digest:
                raise ValueError("组件摘要不匹配")
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("进阶库签名、宿主版本或文件校验失败，请核对来源及客户端版本。") from exc


def enable_pinned_pack(store, files, item_id, digest, operator):
    """Use the project snapshot, never fetch an unrelated newer payload at activation time."""
    catalog = json.loads(files["core-registry.json"])
    src = catalog["registryId"]
    item = next((i for i in catalog["items"] if i["kind"] == "universal_pack" and i["id"] == item_id), None)
    if not item or item["sha256"] != digest:
        raise ValueError("当前项目锁定的进阶库与所选积木不一致，请刷新后重试。")
    old = store.get_registry_source_secret(src)
    if old and (not old["enabled"] or old["kind"] != "builtin_core" or
                _resolve_local_manifest_path(old["url"]) != ROOT_DIR / "extensions/core-registry.json"):
        raise ValueError("原来源已停用或发生变动，请检查扩展源。")
    installed = store.get_plugin(item_id)
    if installed and (installed.get("sourceId") != src or not installed["enabled"]):
        raise ValueError("已保留停用或不同来源的同名积木。")
    raw = files[item["file"]].encode()
    obj = json.loads(raw)
    if sha256_bytes(raw) != digest or obj["id"] != item_id:
        raise ValueError("后端积木校验失败。")
    return _install_pack(store, src, item_id, obj, item["version"], digest, False, operator)
