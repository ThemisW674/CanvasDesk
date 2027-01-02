"""Local-only project center. Project pages and business writes use the existing gateway."""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import tempfile
import threading
import logging
from contextlib import closing, contextmanager
from datetime import date
from server.host import Host, ProjectError, HOST, workspace, check_server_blocks
from pathlib import Path
from urllib.parse import urlsplit

from server import ledger, access, flows, assistant, development, acceptance, connectors, datasets, source_docs, policy, project_health, site_plan, workbench_plan
from server.agent import AgentBridge, SERIES_CHARTS, plain, property_spec, valid_part_style
from server.ai_gateway import design_book
from server import icons, media, version_notes, designs, design_hub, public_resources, community_outbox, curation
from server.registry import sha256_bytes, library_files, is_private_pack, verify_library, enable_pinned_pack, valid_color_set
from server.local_library import Shelf, digest
from server.app import _json_response
from server.db import CanvasStore, EDITOR_ASSETS, ROOT_DIR, utc_now_iso, valid_feedback

BUSINESS = ("cd_source_data", "cd_source_batches", "cd_model_rows", "core_projects", "core_metric_watch", "core_ext_records", "cd_workflow_runs")
CONFIG = ("cd_flows", "cd_models", "cd_contracts", "cd_assets", "cd_plugins", "cd_datasources")


def effective_link_count(page):
    """Saved-page equivalent of collectEffectiveBlockLinks. Return counts, never block payloads."""
    blocks={b["id"]:b for b in (page.get("blocks") or []) if isinstance(b,dict) and isinstance(b.get("id"),str)}
    tables={key for key,b in blocks.items() if b.get("type")=="fin-grid"}
    controls={key:[c for c in (b.get("config") or {}).get("controls",[]) if isinstance(c,dict)]
              for key,b in blocks.items() if b.get("type")=="toolbar"}
    pairs=set()
    count=0
    for link in page.get("links") or []:
        if not isinstance(link,dict):
            continue
        a,b=link.get("fromBlockId"),link.get("toBlockId")
        if a not in blocks or b not in blocks or a==b:
            continue
        if link.get("peerId"):
            if not (any(c.get("id")==link.get("controlId") for c in controls.get(a,[]))
                    and any(c.get("id")==link["peerId"] for c in controls.get(b,[]))):
                continue
        elif link.get("controlId") or (a in tables and b in controls) or (b in tables and a in controls):
            continue
        count+=1
        pairs.add(frozenset((a,b)))
    for key,block in blocks.items():
        cfg=block.get("config") or {}
        if key in controls:
            for c in controls[key]:
                target=c.get("targetTableId")
                if not c.get("unbound"):
                    count+=sum(target==t or (target=="all" and t not in (c.get("exceptTables") or [])) for t in tables)
        else:
            target=cfg.get("targetTableId")
            pair=frozenset((key,target))
            if not cfg.get("unbound") and target in blocks and pair not in pairs:
                pairs.add(pair)
                count+=1
    return count


def application_json(app):
    if not isinstance(app, dict) or len(json.dumps(app)) > 512_000:
        raise ProjectError("项目设置格式错误或过大。")
    if "colorSet" in app and not valid_color_set(app["colorSet"]):
        raise ProjectError("项目配色无效。")
    shared = app.get("shellPaint", {})
    if (not isinstance(shared, dict) or set(shared) - {"nav", "header", "footer"} or
            any(not isinstance(style, dict) or set(style) - {"bg", "text", "edge"} or
                any(not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{8}|inherit", color)
                    for color in style.values()) for style in shared.values())):
        raise ProjectError("请检查项目菜单、页眉和页脚的填色。")
    if not icons.valid_menu(app.get("navigationIcons", {})):
        raise ProjectError("项目图标格式不正确，请从图标库重新选择。")
    if app.get("layout", "side") not in ("side", "top", "article", "float", "board", "split"):
        raise ProjectError("未知应用布局。")
    if type(app.get("revision", 0)) is not int:
        raise ProjectError("设置版本无效。")
    if app.get("theme", "classic_blue") not in (
        "minimal", "classic_blue", "ios_liquid", "navy_workbench", "issuance_glass", "midnight_liquid", "graphite", "pine", "paper"
    ):
        raise ProjectError("未知的基础主题。")
    if not isinstance(app.get("themeAddon",""),str) or not re.fullmatch(r"(?:[a-z][a-z0-9-]{1,47})?",app.get("themeAddon","")):
        raise ProjectError("请检查附属主题编号。")
    for key, choices in (("sidebarMode", ("divided", "floating", "inset")), ("textStyle", ("normal", "large", "bold")),
                         ("transparency", ("full", "custom", "reduce"))):
        if key in app and app[key] not in choices:
            raise ProjectError("无效的外观选项。")
    amount = app.get("glassAmount", 30)
    if type(amount) is not int or not 5 <= amount <= 45:
        raise ProjectError("透明度应为 5 至 45 之间的整数。")
    if "designGuide" in app and (not isinstance(app["designGuide"],str) or app["designGuide"] not in design_book()["profiles"]):
        raise ProjectError("请选择一套排版规范。")
    if "spacing" in app:
        spacing = app["spacing"]
        if (not isinstance(spacing, dict) or set(spacing) != {"x", "y"}
                or any(type(v) is not int or not 0 <= v <= 32 for v in spacing.values())):
            raise ProjectError("横向和纵向间距应为 0 至 32 之间的整数。")
    if type(app.get("breadcrumbs",False)) is not bool:
        raise ProjectError("面包屑导航只支持开启或关闭。")
    for key, limit in (("siteHeader", 80), ("siteFooter", 180)):
        if not isinstance(app.get(key, ""), str) or len(app.get(key, "")) > limit:
            raise ProjectError("请检查全站页眉、页脚长度。")
    defaults = app.get("motionDefaults", {})
    if not isinstance(defaults, dict) or any(kind not in ("button", "metric", "table") or
            not valid_feedback(kind, feedback) for kind, feedback in defaults.items()):
        raise ProjectError("请检查项目默认动效的对象类型和阶段。")
    palette = app.get("palette", {})
    if not isinstance(palette, dict) or any(not re.fullmatch(r"#[a-fA-F0-9]{6}", str(v)) for v in palette.values()):
        raise ProjectError("请检查配色。")
    menu = app.get("menu", [])
    if not isinstance(menu, list) or any(not isinstance(m, dict) or not isinstance(m.get("id"), str) or not re.fullmatch(
            r"[a-z][a-z0-9_-]{1,63}", str(m.get("id", ""))) for m in menu):
        raise ProjectError("请检查菜单的页面标识。")
    if menu:
        ids = {m["id"] for m in menu if not m.get("hidden")}
        if len({m["id"] for m in menu}) != len(menu) or app.get("home") not in ids:
            raise ProjectError("请选择可见的首页，每个页面只能出现一次。")
    fields = app.get("fields", [])
    if not isinstance(fields, list) or any(not isinstance(f, dict) or not isinstance(f.get("key"), str) or not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_]{0,39}", str(f.get("key", ""))) for f in fields):
        raise ProjectError("自定义设置的键名无效。")
    if len({f["key"] for f in fields}) != len(fields):
        raise ProjectError("自定义设置不能重名。")
    for field in fields:
        if field.get("type") == "date" and field.get("value", "") != "":
            value = field["value"]
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except (TypeError, ValueError):
                raise ProjectError("项目日期参数应为有效的 YYYY-MM-DD 日期。") from None
    return json.dumps(app, ensure_ascii=False)


def project_library(row, local_files):
    state = json.loads(row["block_library"] or "{}")
    if state.get("current"):
        return state["current"]
    if (local_files and not state.get("disabled") and
            json.loads(row["application"] or "{}").get("localLibrary") is True):
        return {"repo": "local/profile", "files": local_files}


def uses_workbench(cfg):
    """Recognise extension settings even when applied directly, without a preset ID."""
    return (cfg.get("tablePreset") in ("T11", "T12", "T13", "T14")
            or any(value in ("microbar", "sparkline", "tokens", "people", "change", "money", "inspect")
                   for value in (cfg.get("fieldViews") or {}).values())
            or "mediaItems" in cfg or cfg.get("rankStyle")=="ring" or "filterSet" in cfg or cfg.get("stateArt") in ("auto", "quiet")
            or isinstance(cfg.get("board"), dict) and cfg["board"].get("presentation") in ("track","inbox")
            or any(c.get("decoration") not in (None, "", "plain") for c in cfg.get("cards") or [] if isinstance(c, dict))
            or any(c.get("buttonFeedback") not in (None, "", "default")
                   for c in cfg.get("controls") or [] if isinstance(c, dict)))


def publication_library(row, pages, template, local_files=None):
    """Lock signed display components even when the desktop mount is browser-local."""
    pinned = project_library(row, local_files)
    if pinned and pinned["repo"] == "local/profile" and template:
        raise ProjectError("本机独立库不能随公开模板导出。请切换到通用库或移除依赖。")
    blocks, charts, workbench, distribution = [], [], False, False
    patterns = []
    for page in pages.values():
        for block in page.get("blocks", []):
            cfg = block.get("config") or {}
            workbench |= uses_workbench(cfg)
            patterns.extend((k, cfg[k], block.get("type")) for k in
                            ("patternView","patternStyle","patternMotion","patternAction") if cfg.get(k))
            if block.get("type")=="ui-interval" and (cfg.get("direction") or {}).get("params",{}).get("rangeView") in ("bars","line"):
                distribution = True
            if (cfg.get("externalView") is True or cfg.get("visualView") is True or
                    block.get("type")=="data-view" and (cfg.get("board") is not None or cfg.get("viewMode")=="task-board")):
                blocks.append(block)
            if block.get("type") == "chart-deck" and str(cfg.get("chartType")) in SERIES_CHARTS:
                charts.append(cfg["chartType"])
    if not blocks and not charts and not workbench and not distribution and not patterns:
        if pinned:
            verify_library(pinned.get("files"))
        return pinned
    if not pinned and local_files is not None:
        raise ProjectError("请在附属组件管理中挂载所需版本后再发布。")
    files = pinned["files"] if pinned else library_files()
    manifest = json.loads(files["registry.json"])
    capabilities = manifest.get("capabilities", {})
    if distribution and not any("rangeView" in g.get("directions",{}).get("ui-interval",{}).get("params",{})
                                for g in manifest.get("groups",[])):
        raise ProjectError("当前页面使用了分布筛选，请挂载支持该预设的通用库后再发布。")
    for prop, value, kind in patterns:
        if not any(p["property"] == prop and p["id"] == value and ("*" in p["types"] or kind in p["types"])
                   for p in manifest.get("studioPresets", [])):
            raise ProjectError("当前页面使用了附属预设，请挂载相应版本的通用库后再发布。")
    if workbench and "workbench-kit.js" not in manifest.get("runtime", {}).get("hashes", {}):
        raise ProjectError("当前项目使用了工作台样式预设，请先挂载支持这些预设的通用库。")
    for block in blocks:
        flag = "boardView" if block.get("type")=="data-view" else (
            "externalView" if block["config"].get("externalView") else "visualView")
        if not capabilities.get(block.get("type"), {}).get(flag):
            raise ProjectError("当前进阶库缺少展示积木，请先核对挂载版本。")
    if any("mediaItems" in (b.get("config") or {}) for p in pages.values() for b in p.get("blocks", [])):
        if "ui-kit.js" not in files:
            raise ProjectError("请挂载支持图片集合的通用库后再发布。")
    available = set(manifest.get("seriesCharts", []))
    if not available.issuperset(charts):
        raise ProjectError("当前进阶库缺少所需图表，请先核对挂载版本。")
    try:
        verify_library(files)
    except ValueError as exc:
        raise ProjectError("请为项目挂载签名的公开进阶库后再打包。") from exc
    if template:
        for block in blocks:
            params = block["config"].get("direction", {}).get("params", {})
            if "url" in params:
                params["url"] = ""
    return pinned or {"repo": "local/desktop", "files": files}


def transfer(source, target, include_data, definitions, pages=None):
    """Copy only approved tables, in one consistent read and one target transaction."""
    with source._lock, closing(source._connect()) as src, closing(target._connect()) as dst:
        src.execute("BEGIN" if source.engine == "sqlite" else "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for table in CONFIG + (BUSINESS if include_data else ()):
            where = " WHERE kind = 'db_table'" if table == "cd_datasources" else ""
            if table == "cd_assets":
                excluded = ",".join("?" for _ in EDITOR_ASSETS)
                cursor = src.execute(source._ph(f"SELECT * FROM cd_assets WHERE category NOT IN ({excluded})"), tuple(EDITOR_ASSETS))
            elif table in ("cd_source_data","cd_source_batches"):
                cursor = datasets.snapshot_cursor(source,src,table,definitions)
            else:
                cursor = src.execute(f"SELECT * FROM {table}{where}")
            columns = [field[0] for field in cursor.description]
            sql = f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})"
            while True:
                rows = cursor.fetchmany(500)
                if not rows:
                    break
                dst.cursor().executemany(target._ph(sql), [tuple(row[key] for key in columns) for row in rows])
            if target.engine == "postgresql" and table in ("core_ext_records", "cd_workflow_runs"):
                dst.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                            f"COALESCE(MAX(id), 1), COUNT(*) > 0) FROM {table}")
        dst.execute("UPDATE cd_flows SET seconds=0, next_at=0")
        media.freeze(source,src,target,dst,pages or {})
        ledger.restore_checks(target, dst)
        dst.commit()
    # Keep verified local helpers usable in a clean or copy release without copying connector secrets.
    for plugin in source.list_plugins():
        if plugin["sourceId"] not in (source.side_libraries or {}) and is_private_pack(source, plugin):
            target.save_registry_source(plugin["sourceId"], {
                "kind": "local_dir", "name": "本机业务积木", "url": "extensions/private-registry.json"
            })
            break


class ProjectCenter(Host):
    def __init__(self, directory, port=28600, pg_url="", *, local_files=None):
        self.root = Path(directory)
        self.shelf = Shelf(self.root)
        self.local_files = local_files  # None allows a development source tree, {} means a clean desktop.
        if local_files:
            verify_library(local_files)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory = access.Directory(self.root)
        self.catalog = self.root / "catalog.db"
        self.pg_url = pg_url
        self.lock = threading.RLock()
        self.stores = {}
        self.ports = {}
        self.unavailable = set()
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS timers(project TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS projects(
                  id TEXT PRIMARY KEY, name TEXT NOT NULL, engine TEXT NOT NULL,
                  port INTEGER, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS releases(
                  project TEXT NOT NULL, version INTEGER NOT NULL, mode TEXT NOT NULL,
                  storage TEXT NOT NULL, pages TEXT NOT NULL, created TEXT NOT NULL,
                  PRIMARY KEY(project, version));
            """)
            for table in ("projects", "releases"):
                columns = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                if "block_library" not in columns:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN block_library TEXT")
                if "application" not in columns:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN application TEXT NOT NULL DEFAULT '{{}}'")
                if table == "releases" and "connectors" not in columns:
                    db.execute("ALTER TABLE releases ADD COLUMN connectors TEXT")
                if table == "releases" and "environment" not in columns:
                    db.execute("ALTER TABLE releases ADD COLUMN environment TEXT")
            source_docs.initialize(db)
            self.main = self.listener(port)
            self.home = f"http://{HOST}:{self.main.server_port}/"
            self.agent = AgentBridge(self.root,self.main.server_port)
            self.development = development.Tasks()
            for pid, custom in db.execute("SELECT id, port FROM projects WHERE port IS NOT NULL"):
                try:
                    self.start_port(pid, custom)
                except OSError:
                    self.unavailable.add(pid)

        self.stop_timers = threading.Event()
        self.timers = threading.Thread(target=self.schedule, daemon=True, name="project-timers")
        self.timers.start()
        community_outbox.start(self)

    def schedule(self):
        while not self.stop_timers.wait(5):
            with closing(self.connect()) as db:
                items = db.execute("SELECT id,engine FROM projects JOIN timers ON timers.project=projects.id").fetchall()
            for pid,engine in items:
                if self.stop_timers.is_set():
                    return
                try:
                    with self.lock:
                        store = self.store(engine,pid)
                    flows.tick(store)
                except Exception:
                    logging.warning("项目 %s 暂时无法执行定时任务。",pid)

    def connect(self):
        db = sqlite3.connect(self.catalog)
        db.row_factory = sqlite3.Row
        return db

    def store(self, engine, key, create=False, demo=False):
        if engine == "sqlite" and not create and not (self.root / (key + ".db")).is_file():
            raise ProjectError("项目库文件不存在，请恢复后再打开。")
        if key not in self.stores:
            pg = engine == "postgresql"
            path = self.root / (key + ".db")
            if pg and not self.pg_url.startswith(("postgresql://", "postgres://")):
                raise ProjectError("请在启动项目中心前设置 CANVASDESK_PROJECT_PG，并安装 psycopg。")
            if not pg and create and path.exists():
                raise ProjectError("项目文件不存在或目标冲突，请检查项目目录。")
            try:
                self.stores[key] = CanvasStore(self.pg_url if pg else "sqlite:///" + str(path),
                    namespace="cd_" + key if pg else "", initialize=create, seed_demo=demo)
                self.stores[key].isolated_libraries = self.local_files is not None
                self.stores[key].side_libraries = {}
                ledger.initialize(self.stores[key])
                flows.initialize(self.stores[key])
                if not create:
                    with closing(self.connect()) as db:
                        row = db.execute("SELECT block_library, application FROM projects WHERE id=?", (key,)).fetchone()
                    if row:
                        self.stores[key].library_files = (project_library(row, self.local_files) or {}).get("files")
                        self.stores[key].side_libraries = self.shelf.addons.selected(json.loads(row["block_library"] or "{}"))
            except Exception as exc:
                self.stores.pop(key, None)
                raise ProjectError("数据库无法打开，请检查驱动、连接和独立模式创建权限。") from exc
        return self.stores[key]

    def start_port(self, pid, port):
        server = self.listener(port, pid)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.ports[pid] = server

    def read_personal(self, filename, key, valid, label):
        path = self.root/filename
        try:
            if path.is_symlink():
                raise ValueError()
            if not path.exists():
                return {"revision": "", key: None}
            data = json.loads(path.read_text("utf-8"))
            if (data["format"] != 1 or not re.fullmatch("[a-f0-9]{32}", data["revision"])
                    or not valid(data[key])):
                raise ValueError()
            return {"format": 1, "revision": data["revision"], key: data[key]}
        except (OSError, ValueError, KeyError, TypeError):
            return {"error": f"{label}损坏或版本不兼容，原文件已保留。"}

    def read_drafts(self):
        return self.read_personal("trial-drafts.json", "draft", self.valid_draft, "草稿")

    @staticmethod
    def valid_edit_rules(value):
        if not isinstance(value,dict) or set(value)!={"prompt","share"} or type(value["share"]) is not bool:
            return False
        prompt=value["prompt"]
        if prompt is None:
            return not value["share"]
        return (plain(prompt,2000) and bool(prompt.strip()) and "://" not in prompt
                and not re.search(r"[\ud800-\udfff]",prompt))

    def read_edit_rules(self):
        return self.read_personal("ai-edit-rules.json","rules",self.valid_edit_rules,"AI 编辑规则")

    def edit_prompt(self,external=False):
        rules=self.read_edit_rules().get("rules")
        if not rules or (external and not rules["share"]):
            return assistant.DEFAULT_EDIT_RULES
        return rules["prompt"] or assistant.DEFAULT_EDIT_RULES

    def edit_rules(self,method,body):
        with self.lock:
            current=self.read_edit_rules()
            if method=="GET":
                return _json_response(200,dict(current,default=assistant.DEFAULT_EDIT_RULES,order=assistant.EDIT_ORDER))
            if "error" in current:
                raise ProjectError(current["error"])
            data=json.loads(body)
            if (not isinstance(data,dict) or set(data)!={"revision","rules"}
                    or not self.valid_edit_rules(data["rules"])):
                raise ProjectError("请输入 1 至 2000 字纯文本，请移除网址、标记和凭据。")
            if data["revision"]!=current["revision"]:
                return _json_response(409,{"error":"其他窗口已更新规则，请复制未保存的文字后重新打开。"})
            rules=data["rules"]
            rules["prompt"]=(rules["prompt"] or assistant.DEFAULT_EDIT_RULES).strip()
            if rules["prompt"]==assistant.DEFAULT_EDIT_RULES:
                rules={"prompt":None,"share":False}
            return _json_response(200,self.write_personal("ai-edit-rules.json",rules=rules))

    @staticmethod
    def valid_part_presets(items):
        if not isinstance(items,list) or len(items)>32:
            return False
        fields=property_spec()["partStyle"]["fields"]
        names=set()
        for item in items:
            if not isinstance(item,dict) or set(item)!={"name","style"}:
                return False
            name=item["name"]
            if (not plain(name,32) or not name.strip() or name.strip()!=name or name in names
                    or re.search(r"[\x00-\x1f\ud800-\udfff]",name)
                    or not item["style"] or not valid_part_style(item["style"],fields)):
                return False
            names.add(name)
        return True

    def read_toolbar(self):
        return self.read_personal("toolbar-preferences.json", "toolbar", self.valid_toolbar, "工具栏偏好")

    @staticmethod
    def valid_toolbar(value):
        groups = {"deskAI", "deskPages", "deskAppearance", "deskData", "deskManage", "deskCapture", "deskHelp"}

        def ids(seq, limit=256):
            return (isinstance(seq, list) and len(seq) <= limit
                    and all(isinstance(i, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,160}", i) for i in seq)
                    and len(set(seq)) == len(seq))

        if not isinstance(value, dict):
            return False
        if "layout" in value:
            layout = value["layout"]
            if not (isinstance(layout, dict) and set(layout) == {"sidebarCollapsed", "sidebarWidth"}
                    and isinstance(layout["sidebarCollapsed"], bool)
                    and type(layout["sidebarWidth"]) is int and 176 <= layout["sidebarWidth"] <= 300):
                return False
        return (set(value) - {"layout"} == {"hover", "pins", "hidden", "groups", "order"}
                and isinstance(value["hover"], bool) and ids(value["pins"], 5) and ids(value["hidden"])
                and ids(value["groups"]) and set(value["groups"]) <= groups
                and isinstance(value["order"], dict) and value["order"].keys() <= groups
                and all(ids(items) for items in value["order"].values()))

    @staticmethod
    def valid_draft(draft):
        if draft is None:
            return True
        if not (isinstance(draft, dict) and isinstance(draft.get("pages"), dict)
                and isinstance(draft.get("current"), str) and draft["current"] in draft["pages"]
                and isinstance(draft.get("application"), dict) and isinstance(draft.get("studio"), dict)):
            return False
        for kind, key in (("flow", "nodes"), ("model", "fields")):
            items = draft["studio"].get(kind)
            if not isinstance(items, list) or not all(isinstance(item, dict) and isinstance(item.get(key), list)
                                                       for item in items):
                return False
        return True

    def save_drafts(self, data):
        # dispatch holds the project center lock. Keep a revision even after clearing.
        current = self.read_drafts()
        if "error" in current:
            raise ProjectError(current["error"])
        if not isinstance(data, dict) or data.get("revision") != current["revision"]:
            raise ProjectError("草稿已在其他窗口更改，请重新打开体验画布。")
        if "draft" not in data or not self.valid_draft(data["draft"]):
            raise ProjectError("体验草稿格式无效。")
        return self.write_personal("trial-drafts.json", draft=data["draft"])

    def write_personal(self, filename, **fields):
        revision = secrets.token_hex(16)
        value = dict(format=1, revision=revision, **fields)
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            temp = Path(folder)/filename
            with temp.open("w", encoding="utf-8") as stream:
                json.dump(value, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.root/filename)
        return {"revision": revision}

    @staticmethod
    def trial_definitions(data):
        # Validate before allocating a port or creating a project database.
        drafts = data.get("drafts", {})
        if not isinstance(drafts, dict) or drafts.keys() - {"model", "flow"}:
            raise ProjectError("体验草稿格式无效。")
        def items(kind):
            value = drafts.get(kind, [])
            return value if isinstance(value, list) else [value]

        models, plans = [], []
        try:
            for model in items("model"):
                model = dict(name=model["name"], fields=model["fields"])
                ledger.model_schema(model)
                models.append(model)
            for flow in items("flow"):
                flow = {k: flow[k] for k in ("name", "nodes", "schedule", "defaults")}
                if (not isinstance(flow["nodes"], list) or not isinstance(flow["schedule"], dict)
                        or flow["schedule"].get("kind") == "event"
                        or any(n["type"] not in ("formula", "condition", "approval", "log") for n in flow["nodes"])):
                    raise ProjectError("请在项目内配置后端节点和上游流程。")
                flows.design(None, flow, {}, preview=True)
                plans.append(flow)
            for group in (models, plans):
                if len({item["name"].strip().casefold() for item in group}) != len(group):
                    raise ProjectError("同类草稿名称重复，请先修改名称。")
        except (KeyError, TypeError, AttributeError) as exc:
            raise ProjectError("请补全流程节点和模型字段后重试。") from exc
        return models, plans

    def create(self, db, data, *, source_project=None):
        name = str(data.get("name") or "").strip()
        engine, port = data.get("engine"), data.get("port")
        if not 1 <= len(name) <= 60 or engine not in ("sqlite", "postgresql"):
            raise ProjectError("请输入项目名称并选择数据库。")
        if port is not None and (type(port) is not int or not 1024 <= port <= 65535):
            raise ProjectError("独立端口须为 1024 至 65535 的整数。")
        pinned = None
        choice = data.get("gallery")
        if isinstance(choice, dict) and "studio" in choice:
            if not source_project:
                raise ProjectError("请从已挂载通用样式的项目打开设计广场。")
            origin = db.execute("SELECT block_library, application FROM projects WHERE id=?", (source_project,)).fetchone()
            pinned = origin and project_library(origin, self.local_files)
            if not pinned or "workbench-kit.js" not in pinned["files"]:
                raise ProjectError("请先挂载含工作台样式的签名通用库。")
            verify_library(pinned["files"])
            if choice.get("version") != json.loads(pinned["files"]["registry.json"])["registryVersion"]:
                raise ProjectError("挂载版本已变化，请重新打开设计广场。")
        item = design_hub.template(self, data) if "gallery" in data else None
        initial = data.get("application", {})
        if not isinstance(initial, dict):
            raise ProjectError("项目设置格式错误。")
        pages = data.get("pages", {})
        if item:
            pages, initial = designs.build(item, "pending")
        if pages=={} and not data.get("demo") and not any(k in initial for k in ("home","menu","purpose")):
            home="workspace_home"
            initial=dict(initial,purpose="blank",omitExamples=True,home=home,
                         menu=[dict(id=home,label="首页",icon="home",hidden=False,group="")])
            pages={home:dict(id=home,name="首页",schemaVersion="1.0.0",pageMode="dashboard",
                             blocks=[],blockGroups=[],links=[],plugins={},pageState={},allowUserResize=True)}
        app = application_json(dict(initial, name=name, revision=0))
        if not isinstance(pages, dict) or any(
            not re.fullmatch(r"[a-z][a-z0-9_-]{1,63}", key) or not isinstance(page, dict)
            or page.get("id") != key or not isinstance(page.get("blocks"), list)
            for key, page in pages.items()
        ):
            raise ProjectError("画布格式无效，未创建项目。")
        models, plans = self.trial_definitions(data)
        pid = secrets.token_hex(12)
        if port:
            if db.execute("SELECT 1 FROM projects WHERE port=?", (port,)).fetchone():
                raise ProjectError("端口已被其他项目使用。")
            try:
                self.start_port(pid, port)
            except OSError as exc:
                raise ProjectError("该端口不可用，请更换或使用共享端口。") from exc
        try:
            store = self.store(engine, pid, True, item is None and data.get("demo") is True)
            if self.local_files and initial.get("localLibrary") is True:
                store.library_files = self.local_files
            if item:
                model = designs.seed_model(store, item, data.get("demo") is True)
                pages, _ = designs.build(item, model)
                if pinned:
                    store.library_files = pinned["files"]
            for key, page in pages.items():
                store.save_page(key, page, "工作区初始画布")
            for model in models:
                ledger.define(store, model, "trial")
            for flow in plans:
                flows.design(store, flow, {}, actor="trial", start_paused=True)
            db.execute("INSERT INTO projects (id,name,engine,port,created,application) VALUES (?,?,?,?,?,?)",
                       (pid, name, engine, port, utc_now_iso(), app))
            if pinned:
                # A fresh library lock. Never clone credentials, helper grants, private mounts or source rows.
                state = dict(current=pinned, revision=secrets.token_hex(12))
                db.execute("UPDATE projects SET block_library=? WHERE id=?",(json.dumps(state,ensure_ascii=False),pid))
            db.commit()
        except Exception:
            if pid in self.ports:
                server = self.ports.pop(pid)
                server.shutdown()
                server.server_close()
            raise
        return {"id": pid, "url": f"http://{HOST}:{port or self.main.server_port}/p/{pid}/"}

    def preflight(self, db, row, mode, frozen=None):
        """Read-only. Repeated under the project write lock before any snapshot."""
        pid = row["id"]
        if mode not in ("template","clean","copy","link"):
            raise ProjectError("请选择发布方式。")
        blockers, warnings, setup = [], [], []
        registered = bool(db.execute("SELECT 1 FROM timers WHERE project=?", (pid,)).fetchone())
        with self.project_reader(pid) as (conn, app):
            report = project_health.inspect(conn,registered,self.timers.is_alive())
        reasons = dict(model="找不到数据模型",source="数据源不可用",revision="表结构已变动，请核对写入字段",
                       code="代码积木缺失",service="接口尚未启用",collection="采集来源或映射已变化，请重新确认",
                       event="上游任务缺失",flow="流程不存在",page="页面跳转失效")
        for item in report["issues"]:
            if item["reason"] in reasons:
                blockers.append((item.get("name") or "项目")+" · "+reasons[item["reason"]])
        if report["running"] or report["waiting"]:
            warnings.append("正在执行或待复核的任务留在开发版。")
        if report["scheduled"]:
            setup.append("重新确认定时计划，独立运行包默认暂停自动执行。")
        if self.directory.enabled(pid):
            setup.append("初始化本地管理员并分配权限，账号和口令不会随包导出。")
        if mode == "link":
            setup.append("连接原项目业务库，流程、凭据及调度独立保存。")
        if mode=="copy":
            warnings.append("此版本包含业务记录，下载时再次选择是否携带数据。")
        store = self.store(row["engine"],pid)
        pages = store.list_pages(snapshots=False)["pages"]
        from . import teaching
        cases=teaching.inspect(store,pages)
        warnings.extend(cases["warnings"])
        blockers.extend(cases["blockers"])
        library=project_library(row, self.local_files)
        with self.project_reader(pid) as (conn,_):
            refs=version_notes.dependencies(conn,pages,library,store.side_libraries)
            if mode == "template" and (any(p["sourceId"].startswith("src_private_") for p in store.list_plugins())
                    or any(str((b.get("config") or {}).get("folderId", "")).startswith("src_private_")
                           for page in pages.values() for b in page.get("blocks", []))):
                blockers.append("纯净模板不能包含本机附属积木，请先移除依赖。")
            gallery=media.references(pages)
            inline=sum(bool(p.get("src")) for _,p in media.layers(pages))
            if gallery or inline:
                if mode=="template":
                    warnings.append("纯净模板保留图片位置，清空图库、内嵌图片和图片说明。")
                elif media.missing(store,conn,gallery):
                    blockers.append("请在项目图库中恢复或替换缺失图片。")
                else:
                    warnings.append(f"页面带有 {len(gallery)} 张图库图片和 {inline} 张内嵌图片。请核对使用范围。")
            meta=version_notes.metadata(conn,pages)
        for item in refs["items"]:
            if item["problem"]:
                blockers.append(item["owner"]+" / "+item["name"]+" · "+item["problem"])
        version_notes.compatibility(db,pid,mode,meta,warnings,setup)
        if not pages:
            warnings.append("项目尚无已保存的页面。")
        try:
            check_server_blocks(pages)
            library=publication_library(row,pages,mode=="template",self.local_files)
            defs = connectors.template_snapshot(store,pages) if mode=="template" else connectors.snapshot(store,pid)
            setup.extend("配置"+v["name"]+("的映射和地址" if mode=="template" else "的凭据")
                         for v in defs if mode=="template" or v.get("credentialEnv"))
            if mode=="template" and report["flows"]:
                warnings.append("模板保留流程结构，使用采集前需重新绑定并核对授权。")
        except (ProjectError,ValueError) as exc:
            blockers.append(str(exc))
        from . import contracts
        with ledger.transaction(store) as conn:
            entries=[contracts.unpack(r) for r in store._fetchall(conn,"SELECT * FROM cd_contracts")]
            views={c["id"] for c in entries if c["kind"]=="view"}
            for c in entries:
                try:
                    contracts.validate(store,conn,c)
                except ValueError as exc:
                    blockers.append(c["name"]+" · "+str(exc))
            for page in pages.values():
                for b in page.get("blocks",[]):
                    for _,key in connectors.source_refs(b.get("config") or {}):
                        if key.startswith("view_") and key not in views:
                            blockers.append("页面缺少关联视图。")
        notes=None
        if not blockers:
            env=dict(name=row["name"],protected=self.directory.enabled(pid),system=policy.definitions(self.directory.settings(pid)))
            inventory=version_notes.index(store,pages,app,defs,env,dict(current=library))
            notes=version_notes.compare(db,pid,mode,inventory)
            if frozen is not None:
                frozen.update(env,inventory=inventory,notes=notes,design=meta)
        return dict(ok=not blockers,blockers=list(dict.fromkeys(blockers)),warnings=warnings,setup=setup,notes=notes,
                    pages=len(pages),models=report["models"],flows=len(report["flows"]),checkedAt=report["checkedAt"])

    def publish(self, db, row, data):
        mode, pid = data.get("mode"), row["id"]
        if mode not in ("template", "clean", "copy", "link") or data.get("confirm") is not True:
            raise ProjectError("请选择并确认发布策略。")
        source = self.store(row["engine"], pid)
        key = secrets.token_hex(12)
        with source._lock:
            environment={}
            check = self.preflight(db,row,mode,environment)
            if not check["ok"]:
                raise ProjectError("发布检查未通过 · "+"；".join(check["blockers"][:4]))
            if "review" in data and data["review"]!=check["notes"]["check"]:
                raise ProjectError("项目自上次核对后已变化，请重新预览版本差异。")
            pages = source.list_pages(snapshots=False)["pages"]
            check_server_blocks(pages)
            library = publication_library(row, pages, mode == "template", self.local_files)
            media.hide_unused_sources(pages, mode == "template")
            app = row["application"]
            if mode == "template":
                media.strip_for_template(pages)
                definitions = connectors.template_snapshot(source, pages)
                settings = json.loads(app)
                for field in settings.get("fields", []):
                    field["value"] = ""
                app = json.dumps(settings, ensure_ascii=False)
            else:
                definitions = connectors.snapshot(source, pid)
            if mode == "link":
                with ledger.transaction(source, True) as conn:
                    conn.execute("CREATE TABLE IF NOT EXISTS cd_business_owner (project TEXT PRIMARY KEY)")
                    owner = conn.execute("SELECT project FROM cd_business_owner").fetchone()
                    if owner and owner["project"] != pid:
                        raise ProjectError("共享业务库与项目标识不一致。")
                    if not owner:
                        source._execute(conn,"INSERT INTO cd_business_owner VALUES (?)",(pid,))

                    source._execute(conn,"INSERT INTO cd_clock_gate VALUES(1,'center',1,0) ON CONFLICT DO NOTHING")
            transfer(source, self.store(row["engine"], key, True), mode == "copy", definitions, pages)
            version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM releases WHERE project=?", (pid,)).fetchone()[0]
            db.execute("INSERT INTO releases (project,version,mode,storage,pages,created,application,connectors,environment) VALUES (?,?,?,?,?,?,?,?,?)",
                       (pid, version, mode, key, json.dumps(pages, ensure_ascii=False), utc_now_iso(), app,
                        json.dumps(definitions, ensure_ascii=False), json.dumps(environment, ensure_ascii=False)))
            # Published versions never follow a change in the project's mounted library.
            addons = json.loads(row["block_library"] or "{}").get("addons") if mode != "template" else None
            if library or addons:
                with ledger.transaction(source) as conn:
                    plugins = source._fetchall(conn, "SELECT * FROM cd_plugins ORDER BY updated_at DESC")
                db.execute("UPDATE releases SET block_library=? WHERE project=? AND version=?",
                           (json.dumps({"current": library, "plugins":plugins, **({"addons":addons} if addons else {})},
                                       ensure_ascii=False), pid, version))
            if mode != "template":
                source_docs.snapshot(db, pid, version, definitions)
            db.commit()
        return {"id": pid, "version": version}

    def listing(self, db):
        projects = []
        for row in db.execute("SELECT id,name,engine,port,created FROM projects ORDER BY rowid DESC"):
            pid = row["id"]
            url = f"http://{HOST}:{row['port'] or self.main.server_port}/p/{pid}/"
            versions = [dict(v) for v in db.execute(
                "SELECT version,mode,created,connectors IS NOT NULL AS pinned FROM releases WHERE project=? ORDER BY version DESC", (pid,))]
            projects.append(dict(row, url=url, versions=versions, unavailable=pid in self.unavailable))
        return {"projects": projects, "postgres": bool(self.pg_url), "port": self.main.server_port}

    @contextmanager
    def project_reader(self, pid):
        # Browsing a project must not initialize a store, migrate tables or start its runtime.
        with closing(self.connect()) as catalog:
            row = catalog.execute("SELECT engine,application FROM projects WHERE id=?", (pid,)).fetchone()
        if not row or not re.fullmatch(r"[a-f0-9]{24}", pid):
            raise ValueError("项目不存在。")
        path = (self.root / (pid + ".db")).absolute()
        if row["engine"] == "sqlite" and not path.is_file():
            raise ValueError("项目数据库文件缺失。请核对存档位置或恢复原库，不要新建同名空库。")
        if row["engine"] == "postgresql" and not self.pg_url:
            raise ValueError("未配置 PostgreSQL。请核对本机项目服务的数据库连接设置。")
        try:
            if row["engine"] == "sqlite":
                conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            else:
                import psycopg
                conn = psycopg.connect(self.pg_url, connect_timeout=5,
                    options=f"-csearch_path=cd_{pid} -cdefault_transaction_read_only=on -cstatement_timeout=10000")
            with closing(conn):
                conn.execute("BEGIN" if row["engine"] == "sqlite" else "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                yield conn, json.loads(row["application"])
        except Exception as exc:
            raise ValueError("项目读取失败。请检查数据库连接、读取权限与存档版本。") from exc

    def save_site(self, pid, store, actor, data):
        """Publish the reviewed draft to the developer workspace, never to a release."""
        if not isinstance(data,dict) or data.get("confirmed") is not True or not isinstance(data.get("id"),str):
            raise ValueError("请在画布确认保存页面方案。")
        with self.lock, closing(self.connect()) as catalog, catalog, ledger.transaction(store,True) as db:
            # SQLite can commit pages and catalog settings in one multi-file transaction.
            if store.engine=="sqlite":
                db.execute("ATTACH DATABASE ? AS center",(str(self.catalog),))
                settings,table=db,"center.projects"
                if not db.execute("SELECT 1 FROM sqlite_master WHERE name='cd_edit_drafts'").fetchone():
                    raise ValueError("请先审核并暂存页面方案。")
            else:
                settings,table=catalog,"projects"
                catalog.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT to_regclass('cd_edit_drafts') AS draft").fetchone()["draft"]:
                    raise ValueError("请先审核并暂存页面方案。")
                db.execute("LOCK TABLE cd_pages IN SHARE ROW EXCLUSIVE MODE")
            args=(data["id"],actor)
            row=store._fetchone(db,"SELECT payload FROM cd_edit_drafts WHERE id=? AND actor=?",args)
            doc=json.loads(row["payload"]) if row else {}
            if "siteRevision" not in doc:
                raise ValueError("找不到本人的页面方案恢复点。请重新审核。")
            plan=doc["changes"][0]
            app=json.loads(settings.execute(f"SELECT application FROM {table} WHERE id=?",(pid,)).fetchone()["application"])
            versions={r["id"]:r["version"] for r in store._fetchall(db,"SELECT id,version FROM cd_pages")}
            if versions!=doc["versions"] or app.get("revision",0)!=doc["siteRevision"]:
                raise ValueError("项目页面或菜单已变化。未覆盖任何内容，请刷新后重新规划。")
            origin=doc["origin"]
            original=json.loads(store._fetchone(db,"SELECT schema_json FROM cd_pages WHERE id=?",(origin,))["schema_json"])
            items={m["id"]:m for m in app.get("menu",[])}
            visible=[items.get(k,{"id":k}) for k in versions]
            empty=not any(original.get(k) for k in ("blocks","links","blockGroups","systemPage"))
            scope={"menu":visible}
            if "modelVersions" in doc:
                scope["data"]=workbench_plan.checked_models(store,db,plan,doc["modelVersions"])
            proposal="工作台提案" if "modelVersions" in doc else "网站提案"
            created=site_plan.expand(plan,scope,origin,empty)
            mapping=workbench_plan.create_models(store,db,actor,plan)
            results={}
            menu=[]
            for page in plan["pages"]:
                key,name=page["id"],page["label"].strip()
                item=items.get(key,dict(id=key,hidden=False,group="",icon="home" if key==plan["home"] else "page"))
                menu.append(dict(item,label=name))
                if key in created:
                    base=original if key==origin else dict(id=key,schemaVersion="1.0.0",pageMode="dashboard",
                        links=[],blockGroups=[],plugins={},pageState={},allowUserResize=True)
                    schema=dict(base,name=name,blocks=created[key])
                    if "ledger" in page:
                        schema["links"]=workbench_plan.links(page,created[key])
                        schema["blockGroups"]=workbench_plan.groups(page,created[key])
                        group=page["ledger"].get("presentation",{}).get("menuGroup")
                        if group:
                            menu[-1]["group"]=group.strip()
                        source=page["ledger"]["source"]
                        for block in created[key]:
                            if block["type"]=="fin-grid":
                                block["config"]["dataSourceId"]=mapping.get(source,source)
                    results[key]=store.save_page_in(db,key,schema,proposal+" · 人工确认",versions.get(key,0))
                    results[key]["schema"]=schema
            # Hidden entries and menu settings of unloaded optional pages are not part of this grant.
            menu.extend(m for m in items.values() if m.get("hidden") or m["id"] not in versions)
            if "purpose" in plan and app.get("purpose")!="blank":
                raise ValueError("请在项目设置中修改已有项目的用途。")
            if empty and len(versions)==1 and app.get("purpose")=="blank" and origin in created:
                app.setdefault("designGuide",design_book()["default"])
                app["purpose"]=plan.get("purpose","work" if "modelVersions" in doc else "business")
            app.update(layout=plan["layout"],home=plan["home"],menu=menu,revision=doc["siteRevision"]+1)
            settings.execute(f"UPDATE {table} SET application=? WHERE id=?",(application_json(app),pid))
            store._insert_audit(db,utc_now_iso(),actor,"ai.site","agent/save-site",
                                [p["id"] for p in plan["pages"]],proposal+" · 已审核保存，首页 "+plan["home"])
            if "bundle" in doc:
                from . import intelligence
                intelligence.saved_bundle(store,db,actor,doc,results)
            store._execute(db,"DELETE FROM cd_edit_drafts WHERE id=? AND actor=?",args)
        return dict(pages=results,application=app)

    def page_directory(self, pid):
        with self.project_reader(pid) as (conn, app):
            models, flows_count = conn.execute(
                "SELECT (SELECT COUNT(*) FROM cd_models), (SELECT COUNT(*) FROM cd_flows)").fetchone()
            saved = {}
            for key, name, raw in conn.execute("SELECT id,name,schema_json FROM cd_pages ORDER BY updated_at,id"):
                page = json.loads(raw)
                saved[key] = dict(id=key, name=name, label=name, group="", hidden=False,
                                  blocks=len(page.get("blocks") or []), links=len(page.get("links") or []),
                                  effectiveLinks=effective_link_count(page))
        pages = []
        for item in app.get("menu", []):
            page = saved.pop(item["id"], None)
            if page:
                page.update(label=str(item.get("label") or page["name"]), group=str(item.get("group") or ""),
                            hidden=bool(item.get("hidden")))
                pages.append(page)
        pages.extend(saved.values())
        visible = [p["id"] for p in pages if not p["hidden"]]
        preferred = app.get("home") or ("workspace_home" if not app.get("menu") else None)
        home = preferred if preferred in visible else next(iter(visible), None)
        for page in pages:
            page["home"] = page["id"] == home
        return dict(pages=pages, models=models, flows=flows_count)

    def update_plan(self, db):
        """Only the shared desktop center can compare project locks. Do not open any project DB."""
        files, via, skipped = self.shelf.latest(public_resources.cached_library(self))
        offer = json.loads(files["registry.json"]) if files else {}
        target = offer.get("registryVersion", "")
        rows, changes, locks = [], {}, []
        protected = {r[0] for r in db.execute("SELECT DISTINCT project FROM accounts.members")}
        for row in db.execute("SELECT id, name, application, block_library FROM projects ORDER BY rowid DESC"):
            pid = row["id"]
            entry = dict(id=pid, name=row["name"], code="detached", version="")
            rows.append(entry)
            if pid in protected:
                entry["code"] = "team"
                continue
            try:
                state = json.loads(row["block_library"] or "{}")
                current = project_library(row, self.local_files)
                if not current or state.get("disabled"):
                    continue
                if current["repo"] not in ("local/desktop", "local/profile", "github/1502731292"):
                    entry["code"] = "custom"
                    continue
                original = current["files"]
                if original is not self.local_files:  # Legacy fallback was verified at startup.
                    verify_library(original)
                version = entry["version"] = json.loads(original["registry.json"])["registryVersion"]
                entry["code"] = self.shelf.compare(original, files)
                if entry["code"] != "update":
                    continue
                # A migrated local library remains private on export. Never change add-on grants.
                repo = "local/profile" if current["repo"] == "local/desktop" else current["repo"]
                new = dict(repo=repo, files=files)
                if state.get("addons"):
                    if not all(self.shelf.addons.selected(state).values()):
                        raise ValueError("附属包缺失")
                    if "core-registry.json" in files:
                        self.shelf.addons.change(state, {}, new)
                changes[pid] = dict(state, current=new, previous=current)
                locks.append((pid, sha256_bytes((row["block_library"] or "").encode()), digest(original)))
            except (ValueError, TypeError, KeyError, AttributeError, OSError):
                entry["code"] = "review"
        # Include every observed source, name and lock. A fresh selection always requires fresh consent.
        revision = sha256_bytes(json.dumps([digest(files) if files else "", locks, rows], ensure_ascii=False).encode())
        return dict(version=target, via=via, skipped=skipped, download=bool(files and "core-registry.json" not in files),
                    count=len(changes), rows=rows, revision=revision), changes, files

    def update_libraries(self, method, body):
        data = json.loads(body or b"{}")
        conflict = _json_response(409, {"error":"项目或通用库已变化，请重新核对后确认。"})
        if method == "POST" and (not isinstance(data, dict) or set(data) != {"revision", "confirm"}
                                 or data["confirm"] is not True):
            return conflict
        # A network fetch must not hold the project lock. Rebuild the plan under a write transaction.
        for attempt in range(2):
            with self.lock, closing(self.connect()) as db, db:
                if not self.directory.path.is_file():
                    raise ProjectError("无法核对团队权限，请检查项目数据目录。")
                db.execute("ATTACH DATABASE ? AS accounts", (str(self.directory.path),))
                db.execute("BEGIN IMMEDIATE" if method == "POST" else "BEGIN")
                plan, changes, files = self.update_plan(db)
                if method == "GET":
                    return _json_response(200, plan)
                if not changes or data["revision"] != plan["revision"]:
                    return conflict
                if not plan["download"]:
                    if plan["via"] == "cache":
                        self.shelf.install(files)
                    for pid, state in changes.items():
                        state["revision"] = secrets.token_hex(12)
                        db.execute("UPDATE projects SET block_library=? WHERE id=?",
                                   (json.dumps(state, ensure_ascii=False), pid))
                        db.execute("INSERT INTO accounts.events(project,at,actor,action,target,status) VALUES(?,?,?,?,?,?)",
                                   (pid, utc_now_iso(), access.LOCAL["login"], "library.update", plan["version"], 200))
                    db.commit()
                    for pid in changes:
                        if pid in self.stores:
                            self.stores[pid].library_files = files
                    return _json_response(200, dict(updated=list(changes), version=plan["version"]))
            if not attempt:
                public_resources.library(self, json.dumps(dict(op="download", digest=digest(files), confirm=True)))
        return conflict

    def shelf_response(self, method, body):
        try:
            return _json_response(200, self.shelf.handle(method,body))
        except (TypeError, ValueError, KeyError, OSError):
            return _json_response(400, {"error":"无法读取或保存该版本，请检查目录、签名和宿主兼容性。"})

    def dispatch(self, dedicated, method, url, body, who):
        path = urlsplit(url).path
        # Both loopback editor ports use the same directory. Standalone releases have no ProjectCenter.
        if self.bind == HOST and method in ("GET", "POST"):
            if path == "/library-visibility" and self.local_files is not None:
                return _json_response(*curation.handle(self, method, body, urlsplit(url).query=="items"))
            if not dedicated and path == "/library-updates" and self.local_files is not None:
                return self.update_libraries(method, body)
            if not dedicated and path == "/local-libraries" and self.local_files is not None:
                with self.lock:
                    return self.shelf_response(method,body)
            if not dedicated and path == "/resources" and method == "POST":
                return _json_response(200, public_resources.library(self, body))
            if not dedicated and path == "/design-hub":
                return _json_response(200, design_hub.handle(self, method, body))
            editor = re.fullmatch(r"/p/([a-f0-9]{24})/edit/(design-hub|resources|local-libraries)", path)
            if editor and "admin" in who["permissions"] and dedicated in (None, editor[1]):
                with self.lock, closing(self.connect()) as db:
                    row = db.execute("SELECT engine FROM projects WHERE id=?", (editor[1],)).fetchone()
                    if not row:
                        return _json_response(404, {"error": "项目不存在。"})
                    if editor[2] == "local-libraries":
                        return self.shelf_response(method,body)
                    if editor[2] == "design-hub":
                        store = self.store(row["engine"], editor[1])
                if editor[2] == "resources":
                    if method != "POST":
                        return _json_response(405, {"error": "请从组件管理检查更新。"})
                    return _json_response(200, public_resources.library(self, body))
                return _json_response(200, design_hub.handle(self, method, body, store, editor[1]))
        if self.bind==HOST and not dedicated and path=="/ai-edit-rules" and method in ("GET","POST"):
            return self.edit_rules(method,body)
        if self.bind == HOST and path == "/icon-library" and method in ("GET", "POST"):
            with self.lock:
                current = self.read_personal("icon-library.json", "collection", icons.valid_collection, "个人图标库")
                if method == "GET":
                    return _json_response(200, current)
                if "error" in current:
                    raise ProjectError(current["error"])
                data = json.loads(body)
                if (not isinstance(data, dict) or set(data) != {"revision", "collection"}
                        or not icons.valid_collection(data["collection"])):
                    raise ProjectError("图标库格式不正确或超过容量。请检查名称、路径及文件大小。")
                if current["revision"] != data["revision"]:
                    return _json_response(409, {"error": "图标库已在其他窗口修改。请重新打开图标库。"})
                return _json_response(200, self.write_personal("icon-library.json", collection=data["collection"]))
        if self.bind==HOST and path=="/part-presets" and method in ("GET","POST"):
            with self.lock:
                current=self.read_personal("part-presets.json","presets",self.valid_part_presets,"精修预设")
                if method=="GET":
                    return _json_response(200,current)
                if "error" in current:
                    raise ProjectError(current["error"])
                data=json.loads(body)
                if (not isinstance(data,dict) or set(data)!={"revision","presets"}
                        or not self.valid_part_presets(data["presets"])):
                    raise ProjectError("请检查预设名称及样式，只能保存外观参数。")
                if current["revision"]!=data["revision"]:
                    return _json_response(409,{"error":"其他窗口已修改预设，请收起并重新打开预设。"})
                return _json_response(200,self.write_personal("part-presets.json",presets=data["presets"]))
        if self.bind == HOST and path == "/toolbar-preferences" and method in ("GET", "POST"):
            with self.lock:
                current = self.read_toolbar()
                if method == "GET":
                    return _json_response(200, current)
                if "error" in current:
                    raise ProjectError(current["error"])
                data = json.loads(body)
                if not isinstance(data, dict) or not self.valid_toolbar(data.get("toolbar")):
                    raise ProjectError("工具栏偏好格式无效。")
                if data.get("revision") != current["revision"]:
                    return _json_response(409, {"error": "其他窗口已更新工具栏，请重新打开自定义工具栏。"})
                return _json_response(200, self.write_personal("toolbar-preferences.json", toolbar=data["toolbar"]))
        if not dedicated and method=="POST" and path=="/_agent":
            try:
                request=json.loads(body)
                result=self.agent.call(request,self.stores,self.page_directory)
                if request.get("name")=="block_catalog":
                    result["editRules"]=assistant.edit_instructions(self.edit_prompt(external=True))
                return _json_response(200,result)
            except (ValueError,KeyError,TypeError) as exc:
                return _json_response(400,{"error":str(exc) if type(exc) is ValueError else "请求格式无效"})
        if method == "GET" and path == "/templates/showcase.json":
            try:
                return 200, "application/json; charset=utf-8", (ROOT_DIR / "templates/showcase.json").read_bytes()
            except OSError:
                return _json_response(404, {"error": "未附带示例库，请选择本地文件或 GitHub 链接。"})
        if method == "GET" and path == "/library":
            if self.local_files is not None:
                if self.local_files and self.bind == HOST:
                    return _json_response(200, {"files": self.local_files})
                return _json_response(404, {"error": "请从附属组件管理导入签名库。"})
            try:
                return _json_response(200, {"files": library_files()})
            except (KeyError, ValueError, OSError):
                return _json_response(404, {"error": "本机没有完整的进阶库，请选择文件夹。"})
        if method == "GET" and path == "/docs/learn.html" and (ROOT_DIR / "docs/learn.html").is_file():
            return 200, "text/html; charset=utf-8", (ROOT_DIR / "docs/learn.html").read_bytes()
        if method == "GET" and path in ("/p/docs/block-capabilities.html", "/docs/block-capabilities.html"):
            return 200, "text/html; charset=utf-8", (ROOT_DIR / "docs/block-capabilities.html").read_bytes()
        if method == "GET" and path == "/" and not dedicated:
            return workspace(dict(view="trial", designHub=self.bind==HOST, draftStore=self.read_drafts(),
                                  visibility=curation.state(self) if self.bind==HOST and self.local_files is not None else None,
                                  profileLibrary=self.local_files is not None,
                                  toolbarStore=self.read_toolbar() if self.bind == HOST else None, home=self.home, port=self.main.server_port,
                                  guide=(ROOT_DIR / "docs/learn.html").is_file(),
                                  desktop=getattr(self, "desktop", False)))
        with self.lock, closing(self.connect()) as db:
            if not dedicated and path == "/trial-drafts" and method == "POST":
                return _json_response(200, self.save_drafts(json.loads(body)))
            if not dedicated and path == "/projects":
                if method == "GET":
                    return _json_response(200, self.listing(db))
                if method == "POST":
                    return _json_response(201, self.create(db, json.loads(body)))
            match = re.fullmatch(r"/p/([a-f0-9]{24})/(edit|run|publish|v[1-9][0-9]*)(/.*)?", path)
            if not match or (dedicated and dedicated != match[1]):
                return _json_response(404, {"error": "入口不存在"})
            pid, view, suffix = match.groups()
            if suffix in ("/directory", "/health"):
                if view != "edit" or method != "GET" or "admin" not in who["permissions"]:
                    return _json_response(403, {"error": "仅搭建管理员可检查项目。"})
                try:
                    if suffix == "/health":
                        registered = bool(db.execute("SELECT 1 FROM timers WHERE project=?", (pid,)).fetchone())
                        with self.project_reader(pid) as (conn, _):
                            report = project_health.inspect(conn, registered, self.timers.is_alive())
                        report["team"] = who["team"]
                        report["events"] = project_health.events(self.directory, pid) if "audit" in who["permissions"] else None
                        return _json_response(200, report)
                    return _json_response(200, self.page_directory(pid))
                except ValueError as exc:
                    return _json_response(400, {"error": str(exc)})
            row = db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
            if not row:
                return _json_response(404, {"error": "项目不存在"})
            if suffix in ("/dependencies","/version-diff"):
                if view!="edit" or "admin" not in who["permissions"]:
                    return _json_response(403,{"error":"仅搭建管理员可查看。"})
                try:
                    if suffix=="/dependencies" and method=="GET":
                        with self.project_reader(pid) as (conn,_):
                            pages={key:json.loads(raw) for key,raw in conn.execute("SELECT id,schema_json FROM cd_pages")}
                            library=project_library(row, self.local_files)
                            return _json_response(200,version_notes.dependencies(conn,pages,library,
                                self.shelf.addons.selected(json.loads(row["block_library"] or "{}"))))
                    if suffix=="/version-diff" and method=="POST":
                        req=json.loads(body)
                        if isinstance(req,dict):
                            return _json_response(200,version_notes.version_diff(db,pid,req.get("before"),req.get("after")))
                    return _json_response(400,{"error":"请核对查询条件。"})
                except ValueError as exc:
                    return _json_response(400,{"error":str(exc)})
            if suffix=="/ai-edit-rules":
                if self.bind!=HOST or view!="edit" or "admin" not in who["permissions"] or method not in ("GET","POST"):
                    return _json_response(403,{"error":"仅本机搭建管理员可设置 AI 编辑规则。"})
                return self.edit_rules(method,body)
            if view == "publish":
                if dedicated or method != "POST" or suffix not in (None,"/check"):
                    return _json_response(403, {"error": "仅能从项目中心发布"})
                if suffix == "/check":
                    return _json_response(200, self.preflight(db,row,json.loads(body).get("mode")))
                return _json_response(201, self.publish(db, row, json.loads(body)))
            release = None
            if view.startswith("v"):
                release = db.execute("SELECT * FROM releases WHERE project=? AND version=?", (pid, view[1:])).fetchone()
                if not release:
                    return _json_response(404, {"error": "版本不存在"})
                if release["mode"] == "link" and release["storage"] == pid:
                    return _json_response(409, {"error":"旧版共用库未保存独立流程快照。请核对并重新发布，原有数据保留。"})
            app = json.loads((release or row)["application"])
            if release and suffix == "/package" and method == "POST":
                from .release import package
                cfg = json.loads(body)
                frozen = json.loads(release["environment"] or "{}")
                cfg["notes"]=version_notes.notes_text(frozen["notes"]) if frozen.get("notes") else ""
                cfg["protected"]=frozen.get("protected",who["team"])
                cfg["system"]=frozen.get("system",policy.definitions(self.directory.settings(pid)))
                export_store = self.store(row["engine"], release["storage"])
                docs = source_docs.export(db, pid+"/"+view) if cfg.get("documents") is True else None
                return 200, "application/zip", package(dict(row,name=frozen.get("name",row["name"])), dict(release), export_store, cfg, docs)
            library = (release or row)["block_library"]
            if suffix == "/library":
                state = json.loads(library or "{}")
                if method == "GET":
                    if view == "edit" and urlsplit(url).query == "revision":
                        return _json_response(200, {"revision":state.get("revision", "")})
                    output = state if view == "edit" else {"current": state.get("current")}
                    if state.get("addons") and self.bind == HOST:
                        output["addonFiles"] = {src: lib.files if lib else None
                                                for src, lib in self.shelf.addons.selected(state).items()}
                    return _json_response(200, output)
                if method != "POST" or view != "edit" or "admin" not in who["permissions"]:
                    return _json_response(403, {"error":"仅搭建页管理员可更改进阶库。"})
                data = json.loads(body)
                if data.get("confirm") is not True or data.get("revision") != state.get("revision"):
                    return _json_response(409, {"error":"挂载状态已变更，请刷新后重新确认。"})
                if not ("current" in data or "addons" in data):
                    raise ProjectError("请指定要更改的来源。")
                if "addons" in data and self.bind != HOST:
                    return _json_response(403, {"error":"仅本机可管理附属包。"})
                current = data.get("current", state.get("current"))
                if current is not None:
                    if (not isinstance(current, dict) or set(current) != {"repo","files"}
                            or not isinstance(current["repo"], str)
                            or not re.fullmatch(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}", current["repo"])):
                        raise ProjectError("无效的公开来源")
                    verify_library(current["files"])
                    if current["repo"] == "local/profile" and self.bind != HOST:
                        raise ProjectError("请从本机搭建器选择本机版本。")
                active = current if "current" in data else project_library(row, self.local_files)
                addons = self.shelf.addons.change(state, data.get("addons", {}), active)
                if "current" in data:
                    state = dict(current=current, previous=project_library(row,self.local_files) if current else None)
                    if not current and self.local_files is not None:
                        state["disabled"] = True
                state["revision"] = secrets.token_hex(12)
                if addons:
                    state["addons"] = addons
                else:
                    state.pop("addons", None)
                db.execute("UPDATE projects SET block_library=? WHERE id=?", (json.dumps(state,ensure_ascii=False),pid))
                db.commit()
                if pid in self.stores:
                    self.stores[pid].library_files = active["files"] if active else None
                    if "addons" in data:
                        self.stores[pid].side_libraries = self.shelf.addons.selected(state)
                result = {"revision": state["revision"]}
                if "addons" in data:
                    result["addons"] = addons
                if "current" in data and state["previous"] and not json.loads(library or "{}").get("current"):
                    result["migrated"] = state["previous"]
                return _json_response(200, result)
            if suffix == "/application":
                if method == "GET":
                    return _json_response(200, app)
                if method != "PUT" or view != "edit":
                    return _json_response(403, {"error": "仅搭建页可修改项目设置"})
                updated = json.loads(body)
                if not isinstance(updated, dict):
                    raise ProjectError("项目设置格式错误。")
                name = str(updated.get("name") or "").strip()
                if not 1 <= len(name) <= 60:
                    raise ProjectError("请填写项目名称。")
                if updated.get("revision", 0) != app.get("revision", 0):
                    raise ProjectError("项目设置已在其他页面修改，请刷新后再试。")
                updated.update(name=name, revision=app.get("revision", 0) + 1)
                settings = application_json(updated)
                db.execute("UPDATE projects SET name=?, application=? WHERE id=?", (name, settings, pid))
                db.commit()
                if pid in self.stores and app.get("localLibrary") != updated.get("localLibrary"):
                    active = project_library(dict(row, application=settings), self.local_files)
                    self.stores[pid].library_files = (active or {}).get("files")
                return _json_response(200, updated)
            store = self.store(row["engine"], release["storage"] if release else pid)
            if release and release["mode"] == "link":
                store = store.with_business(self.store(row["engine"],pid).database_url, pid)
            if view == "edit" and method == "POST" and suffix == "/api/v1/library/enable":
                current = project_library(row,self.local_files)
                if "admin" not in who["permissions"]:
                    return _json_response(403, {"error":"仅管理员可启用后端。"})
                cfg = json.loads(body)
                ident, digest, source_id = cfg.get("id"), cfg.get("sha256"), cfg.get("sourceId")
                selected = json.loads(library or "{}").get("addons", {})
                matches = [src for src, pin in selected.items() if ident in pin["items"]]
                if matches or source_id in selected or str(source_id).startswith("src_private_"):
                    if self.bind != HOST or len(matches) != 1 or source_id not in (None, matches[0]):
                        raise ProjectError("请核对本项目中独立挂载的附属包。")
                    side = self.shelf.addons.load(selected[matches[0]]["id"])
                    if side.source != matches[0]:
                        raise ProjectError("附属包来源不匹配。")
                    result = side.enable(store, ident, digest, who["login"])
                elif current:
                    if source_id not in (None, "canvasdesk_advanced", "src_core_official"):
                        raise ProjectError("选中的积木来源与锁定版本不符。")
                    result = enable_pinned_pack(store,current["files"],ident,digest,who["login"])
                elif self.local_files is not None:
                    raise ProjectError("请先为当前项目挂载签名库。")
                else:
                    result = None  # development checkout with the legacy on-disk registry
                if result is not None:
                    return _json_response(200 if result.get("ok") else 400,result)
        location = (self.catalog, pid+"/"+view if release else pid)
        if release and release["connectors"] is not None:
            store = store.pinned_connectors(json.loads(release["connectors"]), location)
        if release and (library or store.library_files):
            # A linked release shares data, but never the editor's newer action catalog.
            frozen = json.loads(library or "{}")
            store = store.with_frozen_plugins(frozen.get("plugins"), (frozen.get("current") or {}).get("files"))
            store.side_libraries = self.shelf.addons.selected(frozen)
        if not suffix and method == "GET":
            return workspace(dict(viewer=who["login"],permissions=who["permissions"],team=who["team"],id=pid, name=app.get("name", row["name"]), view=view,
                                  designHub=view=="edit" and self.bind==HOST and "admin" in who["permissions"],
                                  visibility=curation.state(self) if view=="edit" and self.bind==HOST and not who["team"]
                                  and self.local_files is not None and "admin" in who["permissions"] else None,
                                  toolbarStore=self.read_toolbar() if view=="edit" and self.bind == HOST else None,
                                  guide=view=="edit" and (ROOT_DIR / "docs/learn.html").is_file(),
                                  blockLibrary=bool(library and (json.loads(library).get("current") or json.loads(library).get("addons"))),
                                  localDisabled=bool(release or (library and json.loads(library).get("disabled"))),
                                  profileLibrary=self.local_files is not None,
                                  application=app, home=self.home, dedicated=bool(dedicated),
                                  engine=row["engine"], port=row["port"],
                                  mode=release["mode"] if release else "dev"))
        if suffix and suffix.startswith("/api/v1/backend/"):
            if view!="edit" or "admin" not in who["permissions"]:
                return _json_response(403,{"error":"仅搭建管理员可操作后台积木。"})
            from . import backend_studio
            try:
                if suffix.startswith("/api/v1/backend/intelligence/"):
                    from . import intelligence
                    return _json_response(200,intelligence.route(store,who,suffix.rsplit("/",1)[-1],method,
                                          json.loads(body or b"{}"),app.get("designGuide")))
                return _json_response(200,backend_studio.route(store,who,suffix.removeprefix("/api/v1/backend/"),method,json.loads(body or b"{}")))
            except ValueError as exc:
                return _json_response(400,{"error":str(exc)})
        if suffix and suffix.startswith("/api/v1/agent/"):
            if view!="edit" or method!="POST" or "admin" not in who["permissions"]:
                return _json_response(403,{"error":"仅搭建页管理员可授权。"})
            data=json.loads(body)
            if isinstance(data,dict) and isinstance(data.get("state"),dict):
                active=app.get("designGuide",design_book()["default"])
                if data["state"].get("designGuide",active)!=active:
                    raise ValueError("项目排版规范已变化，请刷新后重新审核。")
                data["state"]["designGuide"]=active
            if suffix=="/api/v1/agent/acceptance":
                return _json_response(200,acceptance.exercise(data))
            if suffix.startswith("/api/v1/agent/task-"):
                return _json_response(200,self.development.dispatch(pid,who["login"],store,suffix.split("/")[-1],data,
                    app.get("designGuide",design_book()["default"]),app.get("revision",0),self.edit_prompt()))
            if suffix=="/api/v1/agent/save-site":
                return _json_response(200,self.save_site(pid,store,who["login"],data))
            if suffix in ("/api/v1/agent/draft-list","/api/v1/agent/draft-save","/api/v1/agent/draft-drop",
                          "/api/v1/agent/context","/api/v1/agent/material","/api/v1/agent/template","/api/v1/agent/brief","/api/v1/agent/review","/api/v1/agent/save-batch"):
                return _json_response(200,assistant.project_edit(store,who["login"],suffix.split("/")[-1],data))
            if suffix=="/api/v1/agent/channels":
                return _json_response(200,assistant.channels(store))
            if suffix=="/api/v1/agent/source":
                return _json_response(200,assistant.suggest_source(store,data))
            if suffix=="/api/v1/agent/flow":
                return _json_response(200,assistant.suggest_flow(store,data))
            if suffix=="/api/v1/agent/ink-tools":
                return _json_response(200,assistant.ink_tools(store,data,self.edit_prompt()))
            if suffix=="/api/v1/agent/ask":
                return _json_response(200,assistant.ask(store,data,self.edit_prompt()))
            if suffix=="/api/v1/agent/workbuddy":
                return _json_response(200,assistant.workbuddy(self.agent,pid,who["login"],data))
            return _json_response(200,self.agent.editor(pid,who["login"],suffix.split("/")[-1],data))
        if suffix=="/api/v1/ai/assist" and method=="POST":
            request=json.loads(body)
            if isinstance(request,dict):
                context=request.get("context")
                request["context"]=dict(context if isinstance(context,dict) else {},designGuide=app.get("designGuide"))
                body=json.dumps(request).encode()
        result=self.api(store, view, suffix, method, body, url, release, who, location)
        if (view=="edit" and method=="POST" and result[0]==200 and
                (suffix=="/api/v1/flows" or re.fullmatch(r"/api/v1/flows/[a-f0-9]{20}/schedule",suffix or ""))):
            with ledger.transaction(store) as src, closing(self.connect()) as db, db:
                plans=(json.loads(r["plan"]) for r in store._fetchall(src,"SELECT plan FROM cd_schedules"))
                if any(p["kind"]!="manual" and not p.get("paused") for p in plans):
                    db.execute("INSERT OR IGNORE INTO timers VALUES(?)",(pid,))
                else:
                    db.execute("DELETE FROM timers WHERE project=?",(pid,))
        return result

    def close(self):
        self.development.close()
        for pid in list(self.agent.sessions):
            self.agent.drop(pid)
        self.stop_timers.set()
        community_outbox.close(self)
        self.timers.join()
        for server in self.ports.values():
            server.shutdown()
            server.server_close()
        self.main.server_close()


def serve(port, trial=False):
    directory = ROOT_DIR / "data" / ("trial" if trial else "projects")
    center = ProjectCenter(directory, port, "" if trial else os.getenv("CANVASDESK_PROJECT_PG", ""))
    print("CanvasDesk 独立试用" if trial else "CanvasDesk 项目中心", center.home, flush=True)
    try:
        center.main.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        center.close()
    return 0
