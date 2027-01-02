"""
CanvasDesk Core Dual-Driver Database Layer (100% Domain-Agnostic)
-----------------------------------------------------------------
- Default: Python stdlib sqlite3 (zero third-party installs) at CanvasDesk/data/canvasdesk.db
- Production: Set DATABASE_URL=postgresql://user:pass@host:5432/dbname (psycopg v3)
- Ships ONLY neutral generic enterprise sample tables (`core_projects`,
  `v_core_group_summary`, `core_metric_watch`, `core_ext_records`) plus core
  studio metadata tables (`cd_pages`, `cd_plugins`, `cd_assets`, `cd_service_endpoints`,
  `cd_connector_adapters`, `cd_registry_sources`, `cd_audit_logs`, etc.).
- Zero industry-specific hardcoding inside Core; specialized domain packs are
  installed on demand via external/private Registry Sources (`cd_registry_sources`).
"""

from __future__ import annotations

import copy
import json
import os
import re
import sqlite3
import threading
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import connectors
from .ai_gateway import same_origin

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT_DIR / "data" / "canvasdesk.db"

SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
CYCLE_BASELINES = {"Q1": 2.05, "Q2": 2.18, "Q3": 2.32, "Q4": 2.46}
VALID_GRADES = {"A+", "A", "B+"}
VALID_CATEGORIES = ["核心战略", "效能优化", "常规交付", "创新试点"]
VALID_TEAMS = ["总部中台", "华东一组", "华东二组", "华南运营", "华北交付", "华中生态", "西南创新"]
VALID_STATUSES = ["待启动", "进行中", "待验收", "已完成"]

SAMPLE_ORGS = [
    ("星辰数字科技集团", "星辰"),
    ("远景智能制造中心", "远景"),
    ("明途云算服务公司", "明途"),
    ("蓝海数据基础设施部", "蓝海"),
    ("启航企业协同实验室", "启航"),
    ("智汇供应链研究院", "智汇"),
    ("聚力运营效能团队", "聚力"),
    ("领航平台工程事业部", "领航"),
    ("新锐产业数字化中心", "新锐"),
    ("华曜绿色能源事业群", "华曜"),
    ("云起创新业务孵化部", "云起"),
    ("衡远企业架构委员会", "衡远"),
]

PROJECTS_COLUMNS = [
    {"key": "name", "label": "项目名称", "width": 172, "align": "left", "req": True, "type": "text"},
    {"key": "org", "label": "负责主体", "width": 184, "align": "left", "type": "text"},
    {"key": "budget", "label": "计划规模(万)", "width": 112, "align": "right", "type": "number", "agg": "sum", "editable": True, "step": 0.5},
    {"key": "actual", "label": "已落地(万)", "width": 110, "align": "right", "type": "number", "agg": "sum", "editable": True, "step": 0.5},
    {"key": "metric", "label": "达成指数(%)", "width": 106, "align": "right", "type": "number", "agg": "avg", "editable": True, "step": 0.01},
    {"key": "baseline", "label": "基准线(%)", "width": 98, "align": "right", "type": "number", "agg": "avg"},
    {"key": "delta", "label": "偏离值", "width": 88, "align": "right", "type": "number", "agg": "avg"},
    {"key": "cycle", "label": "周期", "width": 72, "align": "center", "type": "text"},
    {"key": "grade", "label": "优先级", "width": 74, "align": "center", "type": "text"},
    {"key": "category", "label": "业务分类", "width": 106, "align": "left", "type": "text", "agg": "distinct", "editable": True, "editType": "select", "options": VALID_CATEGORIES},
    {"key": "team", "label": "所属团队", "width": 102, "align": "left", "type": "text", "agg": "distinct", "editable": True, "editType": "select", "options": VALID_TEAMS},
    {"key": "status", "label": "状态", "width": 84, "align": "center", "type": "text", "editable": True, "editType": "select", "options": VALID_STATUSES},
    {"key": "dueDate", "label": "目标日期", "width": 104, "align": "center", "type": "text"},
]

GROUP_SUMMARY_COLUMNS = [
    {"key": "team", "label": "团队名称", "width": 132, "align": "left", "req": True, "type": "text"},
    {"key": "count", "label": "项目数量", "width": 92, "align": "right", "type": "number", "agg": "sum"},
    {"key": "budget", "label": "计划总额(万)", "width": 122, "align": "right", "type": "number", "agg": "sum"},
    {"key": "actual", "label": "落地合计(万)", "width": 116, "align": "right", "type": "number", "agg": "sum"},
    {"key": "metric", "label": "均值指数(%)", "width": 100, "align": "right", "type": "number", "agg": "avg"},
    {"key": "delta", "label": "均值偏离", "width": 96, "align": "right", "type": "number", "agg": "avg"},
]

METRIC_WATCH_COLUMNS = [
    {"key": "name", "label": "指标项名称", "width": 152, "align": "left", "req": True, "type": "text"},
    {"key": "org", "label": "来源系统/团队", "width": 180, "align": "left", "type": "text"},
    {"key": "cycle", "label": "周期", "width": 70, "align": "center", "type": "text"},
    {"key": "grade", "label": "级别", "width": 72, "align": "center", "type": "text"},
    {"key": "metric", "label": "当前观测(%)", "width": 104, "align": "right", "type": "number", "agg": "avg"},
    {"key": "highVal", "label": "区间上沿", "width": 88, "align": "right", "type": "number", "agg": "avg"},
    {"key": "lowVal", "label": "区间下沿", "width": 88, "align": "right", "type": "number", "agg": "avg"},
    {"key": "delta", "label": "偏离度", "width": 88, "align": "right", "type": "number", "agg": "avg"},
    {"key": "activity", "label": "活跃度", "width": 84, "align": "center", "type": "text"},
]

EXT_RECORDS_COLUMNS = [
    {"key": "recordId", "label": "记录键", "width": 116, "align": "left", "req": True, "type": "text"},
    {"key": "namespace", "label": "接入通道", "width": 132, "align": "left", "type": "text"},
    {"key": "title", "label": "记录标题", "width": 180, "align": "left", "type": "text"},
    {"key": "category", "label": "分类", "width": 104, "align": "center", "type": "text"},
    {"key": "status", "label": "同步状态", "width": 96, "align": "center", "type": "text"},
    {"key": "updatedAt", "label": "更新时间", "width": 148, "align": "center", "type": "text"},
]

DEFAULT_ADAPTER_REST_CODE = """def fetch_and_map(config, ctx):
    \"\"\"通用 REST JSON 数据源适配器示范（可自由改码，自动升级版本号）\"\"\"
    url = str(config.get("endpointUrl") or "").strip()
    if url and config.get("liveFetch"):
        hdrs = config.get("headers") or {}
        resp = ctx["http_fetch"](url=url, method="GET", headers=hdrs)
        raw = resp.get("data")
        arr = raw if isinstance(raw, list) else (raw.get("items") or raw.get("data") or [] if isinstance(raw, dict) else [])
        mapped = []
        for idx, it in enumerate(arr):
            if isinstance(it, dict):
                mapped.append({
                    "recordId": str(it.get("id") or f"API-{idx + 1}"),
                    "title": str(it.get("name") or it.get("title") or f"外部记录 {idx + 1}"),
                    "category": str(it.get("category") or it.get("type") or "REST接入"),
                    "status": str(it.get("status") or "已拉取"),
                    "payload": it,
                })
        return {"source": "live_rest", "items": mapped, "summary": f"从外部接口拉取 {len(mapped)} 条记录"}

    # 未配置外部实连地址时，返回可预览的通用仿真记录，便于调试字段映射
    base = ctx["query_datasource"]("ds_projects").get("rows") or []
    sample = []
    for idx, r in enumerate(base[:5]):
        sample.append({
            "recordId": f"SYNC-{idx + 101}",
            "title": f"{r.get('name', '项目')} · 外部同步快照",
            "category": str(r.get("category") or "通用同步"),
            "status": "待入库",
            "payload": {"sourceId": r.get("id"), "budget": r.get("budget"), "actual": r.get("actual"), "metric": r.get("metric")},
        })
    return {"source": "adapter_demo", "items": sample, "summary": f"适配器预检完成：映射 {len(sample)} 条待入库记录"}
"""

DEFAULT_ADAPTER_CSV_CODE = """def fetch_and_map(config, ctx):
    \"\"\"通用 CSV / 粘贴文本解析适配器示范（可自定义分隔符与列映射）\"\"\"
    raw_text = str(config.get("rawText") or "").strip()
    if not raw_text:
        raw_text = "PRJ-901,智能看板二期,核心战略,进行中,18.5\\nPRJ-902,数据中台治理,效能优化,待验收,12.0"
    items = []
    for idx, line in enumerate([l.strip() for l in raw_text.splitlines() if l.strip()]):
        parts = [p.strip() for p in line.replace("\\t", ",").split(",")]
        rid = parts[0] if len(parts) > 0 else f"ROW-{idx + 1}"
        title = parts[1] if len(parts) > 1 else rid
        cat = parts[2] if len(parts) > 2 else "批量导入"
        st = parts[3] if len(parts) > 3 else "已导入"
        val = float(parts[4]) if len(parts) > 4 and parts[4].replace(".", "", 1).isdigit() else 0.0
        items.append({
            "recordId": rid, "title": title, "category": cat, "status": st,
            "payload": {"code": rid, "title": title, "value": val}
        })
    return {"source": "csv_parser", "items": items, "summary": f"文本解析完成：共 {len(items)} 条规范化记录"}
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def mask_secret(secret: str) -> str:
    s = (secret or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "*" * len(s)
    return s[:4] + "****" + s[-4:]


def bump_semver(ver: str) -> str:
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)$", str(ver or "1.0.0").strip())
    if not m:
        return "1.0.1"
    return f"{m.group(1)}.{m.group(2)}.{int(m.group(3)) + 1}"


def parse_project_id(raw_id: Any) -> int | None:
    s = str(raw_id or "").strip()
    m = re.match(r"^(?:PRJ|ISS)?(\d+)$", s, re.IGNORECASE)
    if not m:
        return None
    val = int(m.group(1))
    return val if val > 0 else None


def resolve_json_path(obj: Any, path_expr: str) -> Any:
    if not path_expr or not path_expr.strip():
        return obj
    cur = obj
    for part in path_expr.strip().split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return []
    return cur


def infer_columns_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not rows:
        return [{"key": "id", "label": "ID", "width": 120, "align": "left", "req": True, "type": "text"}]
    keys: list[str] = []
    for r in rows[:20]:
        if isinstance(r, dict):
            for k in r.keys():
                if k not in keys and not str(k).startswith("_"):
                    keys.append(str(k))
    cols: list[dict[str, Any]] = []
    for idx, k in enumerate(keys[:24]):
        sample = next((r.get(k) for r in rows[:20] if isinstance(r, dict) and r.get(k) is not None), None)
        is_num = isinstance(sample, (int, float)) and not isinstance(sample, bool)
        col: dict[str, Any] = {
            "key": k,
            "label": k,
            "width": 116 if is_num else 148,
            "align": "right" if is_num else "left",
            "type": "number" if is_num else "text",
        }
        if idx == 0:
            col["req"] = True
        if is_num:
            col["agg"] = "sum"
        cols.append(col)
    return cols


EDITOR_ASSETS = {"graph_layout", "composition", "wire_data", "code_template", "button_script", "motion_recipe"}


def valid_feedback(kind, feedback):
    """Validate declarative slots only. The mounted library resolves effect identifiers."""
    if kind not in ("button", "metric", "table", "block") or not isinstance(feedback, dict) or not feedback:
        return False
    allowed = {"hover": None, "press": None, "rest": None}
    if kind == "block":
        allowed["scroll"] = ("rise", "zoom", "parallax", "pin", "fade")
    if kind == "button":
        allowed.update(pending=("waiting",), success=("check", "glow"), error=("shake", "warn"))
    elif kind in ("metric", "table"):
        allowed["change"] = ("roll",) if kind == "metric" else ("row-flash",)
    return all(k in allowed and isinstance(v, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", v)
               and (allowed[k] is None or v in allowed[k]) for k, v in feedback.items())


# Only these business tables can cross a version boundary. Schedules, workflow
# history, credentials, source documents, model definitions and code stay local.
SHARED_TABLES = ("cd_model_rows", "core_projects", "core_ext_records", "core_metric_watch",
                 "cd_source_data", "cd_source_batches", "cd_workflow_runs", "cd_source_holds", "cd_clock_gate")
SHARED_VIEWS = ("v_core_projects", "v_core_group_summary")
_BUSINESS_SQL = re.compile(r"\b(FROM|JOIN|UPDATE|INTO)(\s+)(" + "|".join(SHARED_TABLES + SHARED_VIEWS) + r")\b", re.I)


class CanvasStore:
    """Thread-safe repository supporting SQLite (zero-install) and PostgreSQL (psycopg v3)."""

    def __init__(self, database_url: str | None = None, *, namespace: str = "",
                 seed_demo: bool = True, initialize: bool = True) -> None:
        if namespace and not re.fullmatch(r"cd_[0-9a-f]{24}", namespace):
            raise ValueError("Invalid project namespace")
        self.namespace = namespace
        self.seed_demo = seed_demo
        self.database_url = (database_url or os.environ.get("DATABASE_URL") or "").strip()
        self._lock = threading.RLock()
        if self.database_url.startswith(("postgresql://", "postgres://")):
            self.engine = "postgresql"
            self.db_display = re.sub(r"://([^:]+):([^@]+)@", r"://\1:****@", self.database_url)
            try:
                import psycopg  # type: ignore
                from psycopg.rows import dict_row  # type: ignore

                self._psycopg = psycopg
                self._pg_dict_row = dict_row
            except ImportError as exc:
                raise RuntimeError(
                    "PostgreSQL mode requires psycopg[binary]. Run: pip install -r server/requirements.txt"
                ) from exc
            self.db_path: Path | None = None
        else:
            self.engine = "sqlite"
            if self.database_url.startswith("sqlite:///"):
                raw_path = self.database_url[len("sqlite:///"):]
                self.db_path = Path(raw_path) if raw_path != ":memory:" else None
                self._sqlite_uri = raw_path
            elif self.database_url == ":memory:":
                self.db_path = None
                self._sqlite_uri = ":memory:"
            else:
                self.db_path = DEFAULT_DB_PATH
                self._sqlite_uri = str(DEFAULT_DB_PATH)
            if self.db_path is not None:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self.db_display = self._sqlite_uri
            self._mem_conn: sqlite3.Connection | None = None
            if self._sqlite_uri == ":memory:":
                self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._mem_conn.row_factory = sqlite3.Row

        if namespace:
            self.db_display = namespace
        if initialize:
            self.init_schema_and_seed()
        else:
            conn = self._connect()
            try:
                self._fetchone(conn, "SELECT COUNT(*) AS n FROM cd_pages")
                self._ensure_source_data(conn)
                conn.commit()
            finally:
                conn.close()

    business = None

    def with_business(self, url, project):
        """Use a fixed control database. Qualify only server-owned business SQL."""
        if not re.fullmatch("[0-9a-f]{24}", project):
            raise ValueError("共用业务库缺少有效项目编号。")
        view = copy.copy(self)
        if self.engine == "sqlite":
            path = Path(url[10:])
            if not url.startswith("sqlite:///") or not path.is_absolute() or not path.is_file() or path.samefile(self.db_path):
                raise ValueError("原业务库不存在或与运行目录冲突。")
            view.business = ("business", path.resolve().as_uri()+"?mode=rw", project)
        else:
            if self.database_url != url or self.namespace == "cd_"+project:
                raise ValueError("请使用独立的运行模式连接原业务库。")
            view.business = ("cd_"+project, "", project)
        view._connect().close()
        return view

    def _connect(self) -> Any:
        if self.engine == "postgresql":
            options = {"options": "-csearch_path=" + self.namespace, "connect_timeout": 5} if self.namespace else {}
            conn = self._psycopg.connect(self.database_url, row_factory=self._pg_dict_row, **options)
        elif self._mem_conn is not None:
            return self._mem_conn
        else:
            conn = sqlite3.connect(self._sqlite_uri, check_same_thread=False, uri=bool(self.business))
            conn.row_factory = sqlite3.Row
        if self.business:
            schema, uri, pid = self.business
            try:
                if uri:
                    conn.execute("ATTACH DATABASE ? AS business", (uri,))
                owner = conn.execute(f"SELECT project FROM {schema}.cd_business_owner").fetchone()
                if not owner or owner["project"] != pid:
                    raise ValueError("项目不一致")
                conn.commit()
            except Exception as exc:
                conn.close()
                raise ValueError("请检查业务库的项目编号、共享授权和读写权限。") from exc
        return conn

    def _close_if_needed(self, conn: Any) -> None:
        if self.engine == "sqlite" and self._mem_conn is not None:
            return
        conn.close()

    def _ph(self, sql: str) -> str:
        if self.business:
            sql = _BUSINESS_SQL.sub(lambda m: m[1]+m[2]+self.business[0]+"."+m[3], sql)
        return sql.replace("?", "%s") if self.engine == "postgresql" else sql

    def _fetchall(self, conn: Any, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        cur = conn.cursor()
        cur.execute(self._ph(sql), params)
        return [dict(r) for r in cur.fetchall()]

    def _fetchone(self, conn: Any, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        cur = conn.cursor()
        cur.execute(self._ph(sql), params)
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def _execute(self, conn: Any, sql: str, params: tuple[Any, ...] = ()) -> int:
        cur = conn.cursor()
        cur.execute(self._ph(sql), params)
        return int(cur.rowcount if cur.rowcount is not None else 0)

    def init_schema_and_seed(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                if self.engine == "sqlite":
                    self._init_sqlite(conn)
                else:
                    if self.namespace:
                        conn.execute(f"CREATE SCHEMA {self.namespace}")
                    self._init_postgres(conn)
                self._ensure_source_data(conn)
                self._seed_if_empty(conn)
                conn.commit()
            finally:
                self._close_if_needed(conn)

    @staticmethod
    def _ensure_source_data(conn):
        conn.execute("CREATE TABLE IF NOT EXISTS cd_source_data (fingerprint TEXT PRIMARY KEY, "
                     "rows_json TEXT NOT NULL, updated_at TEXT NOT NULL)")
        conn.execute("""CREATE TABLE IF NOT EXISTS cd_source_batches (
            id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, created TEXT NOT NULL,
            report TEXT NOT NULL, rows_json TEXT)""")
        conn.execute("CREATE INDEX IF NOT EXISTS cd_source_batch_time ON cd_source_batches(fingerprint, created)")
        conn.execute("CREATE TABLE IF NOT EXISTS cd_source_holds (event_id TEXT PRIMARY KEY, batch TEXT NOT NULL)")

    def _init_sqlite(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS core_projects (
                id INTEGER PRIMARY KEY,
                item_code TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                owner_org TEXT NOT NULL,
                budget REAL,
                actual REAL,
                metric_rate REAL NOT NULL,
                baseline_rate REAL NOT NULL,
                delta_val REAL NOT NULL,
                cycle_label TEXT NOT NULL,
                grade_label TEXT NOT NULL,
                due_date TEXT NOT NULL,
                category_tag TEXT NOT NULL,
                team_name TEXT NOT NULL,
                status_label TEXT NOT NULL,
                is_reference INTEGER NOT NULL DEFAULT 0,
                row_version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS core_metric_watch (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                owner_org TEXT NOT NULL,
                cycle_label TEXT NOT NULL,
                grade_label TEXT NOT NULL,
                metric_rate REAL NOT NULL,
                baseline_rate REAL NOT NULL,
                high_val REAL NOT NULL,
                low_val REAL NOT NULL,
                delta_val REAL NOT NULL,
                budget REAL NOT NULL,
                actual REAL NOT NULL,
                activity_label TEXT NOT NULL,
                team_name TEXT NOT NULL,
                category_tag TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS core_ext_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                namespace TEXT NOT NULL,
                record_id TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL DEFAULT '{}',
                row_version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL,
                UNIQUE(namespace, record_id)
            );

            CREATE VIEW IF NOT EXISTS v_core_projects AS
            SELECT * FROM core_projects WHERE is_reference = 0;

            CREATE VIEW IF NOT EXISTS v_core_group_summary AS
            SELECT
                team_name AS team,
                COUNT(*) AS count,
                ROUND(SUM(budget), 2) AS budget,
                ROUND(SUM(actual), 2) AS actual,
                ROUND(AVG(metric_rate), 2) AS metric,
                ROUND(AVG(delta_val), 1) AS delta
            FROM core_projects
            WHERE is_reference = 0
            GROUP BY team_name;

            CREATE TABLE IF NOT EXISTS cd_pages (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                schema_json TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_page_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                page_id TEXT NOT NULL,
                ver TEXT NOT NULL,
                note TEXT NOT NULL,
                schema_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_datasources (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                config_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_ai_config (
                id TEXT PRIMARY KEY,
                provider TEXT NOT NULL DEFAULT 'openai-compatible',
                base_url TEXT NOT NULL DEFAULT '',
                api_key TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                temperature REAL NOT NULL DEFAULT 0.2,
                enabled INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                operator TEXT NOT NULL,
                action_id TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                target_count INTEGER NOT NULL DEFAULT 0,
                target_ids_json TEXT NOT NULL DEFAULT '[]',
                summary TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_workflow_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                workflow_name TEXT NOT NULL DEFAULT '',
                from_stage TEXT NOT NULL,
                to_stage TEXT NOT NULL,
                checklist_json TEXT NOT NULL DEFAULT '[]',
                note TEXT NOT NULL DEFAULT '',
                operator TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_plugins (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                tier TEXT NOT NULL DEFAULT 'frontend',
                version TEXT NOT NULL DEFAULT '1.0.0',
                source_id TEXT NOT NULL DEFAULT 'local',
                installed_sha256 TEXT NOT NULL DEFAULT '',
                locally_modified INTEGER NOT NULL DEFAULT 0,
                pack_json TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_assets (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                version TEXT NOT NULL DEFAULT '1.0.0',
                source_id TEXT NOT NULL DEFAULT 'local',
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_connector_configs (
                id TEXT PRIMARY KEY,
                mode TEXT NOT NULL DEFAULT 'offline_demo',
                base_url TEXT NOT NULL DEFAULT '',
                app_key TEXT NOT NULL DEFAULT '',
                secret_token TEXT NOT NULL DEFAULT '',
                timeout_seconds INTEGER NOT NULL DEFAULT 25,
                extra_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_connector_adapters (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                adapter_kind TEXT NOT NULL DEFAULT 'rest_json',
                version TEXT NOT NULL DEFAULT '1.0.0',
                source_id TEXT NOT NULL DEFAULT 'core',
                endpoint_url TEXT NOT NULL DEFAULT '',
                auth_header TEXT NOT NULL DEFAULT 'Authorization',
                secret_token TEXT NOT NULL DEFAULT '',
                target_namespace TEXT NOT NULL DEFAULT 'default_sync',
                adapter_code TEXT NOT NULL DEFAULT '',
                history_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_service_endpoints (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                workbench TEXT NOT NULL DEFAULT 'custom',
                mode TEXT NOT NULL DEFAULT 'fallback_demo',
                base_url TEXT NOT NULL DEFAULT '',
                health_path TEXT NOT NULL DEFAULT '/api/health',
                auth_type TEXT NOT NULL DEFAULT 'none',
                auth_header TEXT NOT NULL DEFAULT 'Authorization',
                secret_token TEXT NOT NULL DEFAULT '',
                timeout_seconds INTEGER NOT NULL DEFAULT 25,
                allow_fallback INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cd_registry_sources (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'github_raw',
                url TEXT NOT NULL,
                auth_token TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                last_sync_at TEXT NOT NULL DEFAULT '',
                cached_manifest_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL
            );
            """
        )
        # Safe schema upgrades for existing SQLite files created before v2
        for tbl, col, ddl in (
            ("cd_plugins", "version", "ALTER TABLE cd_plugins ADD COLUMN version TEXT NOT NULL DEFAULT '1.0.0'"),
            ("cd_plugins", "source_id", "ALTER TABLE cd_plugins ADD COLUMN source_id TEXT NOT NULL DEFAULT 'local'"),
            ("cd_plugins", "installed_sha256", "ALTER TABLE cd_plugins ADD COLUMN installed_sha256 TEXT NOT NULL DEFAULT ''"),
            ("cd_plugins", "locally_modified", "ALTER TABLE cd_plugins ADD COLUMN locally_modified INTEGER NOT NULL DEFAULT 0"),
            ("cd_assets", "version", "ALTER TABLE cd_assets ADD COLUMN version TEXT NOT NULL DEFAULT '1.0.0'"),
            ("cd_assets", "source_id", "ALTER TABLE cd_assets ADD COLUMN source_id TEXT NOT NULL DEFAULT 'local'"),
        ):
            cols = {c["name"] for c in self._fetchall(conn, f"PRAGMA table_info({tbl})")}
            if col not in cols:
                conn.execute(ddl)

    def _init_postgres(self, conn: Any) -> None:
        ddls = [
            """
            CREATE TABLE IF NOT EXISTS core_projects (
                id INTEGER PRIMARY KEY,
                item_code VARCHAR(32) NOT NULL UNIQUE,
                title VARCHAR(96) NOT NULL,
                owner_org VARCHAR(120) NOT NULL,
                budget NUMERIC(10, 2),
                actual NUMERIC(10, 2),
                metric_rate NUMERIC(6, 2) NOT NULL,
                baseline_rate NUMERIC(6, 2) NOT NULL,
                delta_val NUMERIC(8, 1) NOT NULL,
                cycle_label VARCHAR(16) NOT NULL,
                grade_label VARCHAR(16) NOT NULL,
                due_date VARCHAR(16) NOT NULL,
                category_tag VARCHAR(32) NOT NULL,
                team_name VARCHAR(48) NOT NULL,
                status_label VARCHAR(24) NOT NULL,
                is_reference INTEGER NOT NULL DEFAULT 0,
                row_version INTEGER NOT NULL DEFAULT 1,
                updated_at VARCHAR(32) NOT NULL DEFAULT ''
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS core_metric_watch (
                id VARCHAR(24) PRIMARY KEY,
                title VARCHAR(96) NOT NULL,
                owner_org VARCHAR(120) NOT NULL,
                cycle_label VARCHAR(16) NOT NULL,
                grade_label VARCHAR(16) NOT NULL,
                metric_rate NUMERIC(6, 2) NOT NULL,
                baseline_rate NUMERIC(6, 2) NOT NULL,
                high_val NUMERIC(6, 2) NOT NULL,
                low_val NUMERIC(6, 2) NOT NULL,
                delta_val NUMERIC(8, 1) NOT NULL,
                budget NUMERIC(10, 2) NOT NULL,
                actual NUMERIC(10, 2) NOT NULL,
                activity_label VARCHAR(24) NOT NULL,
                team_name VARCHAR(48) NOT NULL,
                category_tag VARCHAR(32) NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS core_ext_records (
                id SERIAL PRIMARY KEY,
                namespace VARCHAR(64) NOT NULL,
                record_id VARCHAR(64) NOT NULL,
                title VARCHAR(160) NOT NULL,
                category VARCHAR(64) NOT NULL DEFAULT '',
                status VARCHAR(48) NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL DEFAULT '{}',
                row_version INTEGER NOT NULL DEFAULT 1,
                updated_at VARCHAR(32) NOT NULL,
                UNIQUE(namespace, record_id)
            )
            """,
            "CREATE OR REPLACE VIEW v_core_projects AS SELECT * FROM core_projects WHERE is_reference = 0",
            """
            CREATE OR REPLACE VIEW v_core_group_summary AS
            SELECT team_name AS team, COUNT(*)::INTEGER AS count, ROUND(SUM(budget), 2) AS budget,
                   ROUND(SUM(actual), 2) AS actual, ROUND(AVG(metric_rate), 2) AS metric, ROUND(AVG(delta_val), 1) AS delta
            FROM core_projects WHERE is_reference = 0 GROUP BY team_name
            """,
            "CREATE TABLE IF NOT EXISTS cd_pages (id VARCHAR(64) PRIMARY KEY, name VARCHAR(120) NOT NULL, schema_json TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, updated_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_page_snapshots (id SERIAL PRIMARY KEY, page_id VARCHAR(64) NOT NULL, ver VARCHAR(32) NOT NULL, note VARCHAR(240) NOT NULL, schema_json TEXT NOT NULL, created_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_datasources (id VARCHAR(64) PRIMARY KEY, name VARCHAR(120) NOT NULL, kind VARCHAR(32) NOT NULL, config_json TEXT NOT NULL, updated_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_ai_config (id VARCHAR(32) PRIMARY KEY, provider VARCHAR(48) NOT NULL DEFAULT 'openai-compatible', base_url VARCHAR(256) NOT NULL DEFAULT '', api_key TEXT NOT NULL DEFAULT '', model VARCHAR(128) NOT NULL DEFAULT '', temperature DOUBLE PRECISION NOT NULL DEFAULT 0.2, enabled INTEGER NOT NULL DEFAULT 0, updated_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_audit_logs (id SERIAL PRIMARY KEY, created_at VARCHAR(32) NOT NULL, operator VARCHAR(64) NOT NULL, action_id VARCHAR(64) NOT NULL, endpoint VARCHAR(160) NOT NULL, target_count INTEGER NOT NULL DEFAULT 0, target_ids_json TEXT NOT NULL DEFAULT '[]', summary TEXT NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_workflow_runs (id SERIAL PRIMARY KEY, entity_id VARCHAR(64) NOT NULL, block_id VARCHAR(64) NOT NULL, workflow_name VARCHAR(96) NOT NULL DEFAULT '', from_stage VARCHAR(64) NOT NULL, to_stage VARCHAR(64) NOT NULL, checklist_json TEXT NOT NULL DEFAULT '[]', note TEXT NOT NULL DEFAULT '', operator VARCHAR(64) NOT NULL, created_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_plugins (id VARCHAR(64) PRIMARY KEY, name VARCHAR(120) NOT NULL, description TEXT NOT NULL DEFAULT '', tier VARCHAR(24) NOT NULL DEFAULT 'frontend', version VARCHAR(24) NOT NULL DEFAULT '1.0.0', source_id VARCHAR(64) NOT NULL DEFAULT 'local', installed_sha256 VARCHAR(64) NOT NULL DEFAULT '', locally_modified INTEGER NOT NULL DEFAULT 0, pack_json TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, updated_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_assets (id VARCHAR(64) PRIMARY KEY, category VARCHAR(32) NOT NULL, name VARCHAR(120) NOT NULL, description TEXT NOT NULL DEFAULT '', version VARCHAR(24) NOT NULL DEFAULT '1.0.0', source_id VARCHAR(64) NOT NULL DEFAULT 'local', payload_json TEXT NOT NULL, updated_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_connector_configs (id VARCHAR(64) PRIMARY KEY, mode VARCHAR(32) NOT NULL DEFAULT 'offline_demo', base_url VARCHAR(256) NOT NULL DEFAULT '', app_key VARCHAR(128) NOT NULL DEFAULT '', secret_token TEXT NOT NULL DEFAULT '', timeout_seconds INTEGER NOT NULL DEFAULT 25, extra_json TEXT NOT NULL DEFAULT '{}', updated_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_connector_adapters (id VARCHAR(64) PRIMARY KEY, name VARCHAR(120) NOT NULL, adapter_kind VARCHAR(32) NOT NULL DEFAULT 'rest_json', version VARCHAR(24) NOT NULL DEFAULT '1.0.0', source_id VARCHAR(64) NOT NULL DEFAULT 'core', endpoint_url VARCHAR(256) NOT NULL DEFAULT '', auth_header VARCHAR(64) NOT NULL DEFAULT 'Authorization', secret_token TEXT NOT NULL DEFAULT '', target_namespace VARCHAR(64) NOT NULL DEFAULT 'default_sync', adapter_code TEXT NOT NULL DEFAULT '', history_json TEXT NOT NULL DEFAULT '[]', updated_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_service_endpoints (id VARCHAR(64) PRIMARY KEY, name VARCHAR(120) NOT NULL, workbench VARCHAR(32) NOT NULL DEFAULT 'custom', mode VARCHAR(32) NOT NULL DEFAULT 'fallback_demo', base_url VARCHAR(256) NOT NULL DEFAULT '', health_path VARCHAR(128) NOT NULL DEFAULT '/api/health', auth_type VARCHAR(24) NOT NULL DEFAULT 'none', auth_header VARCHAR(64) NOT NULL DEFAULT 'Authorization', secret_token TEXT NOT NULL DEFAULT '', timeout_seconds INTEGER NOT NULL DEFAULT 25, allow_fallback INTEGER NOT NULL DEFAULT 1, updated_at VARCHAR(32) NOT NULL)",
            "CREATE TABLE IF NOT EXISTS cd_registry_sources (id VARCHAR(64) PRIMARY KEY, name VARCHAR(120) NOT NULL, kind VARCHAR(32) NOT NULL DEFAULT 'github_raw', url VARCHAR(320) NOT NULL, auth_token TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1, last_sync_at VARCHAR(32) NOT NULL DEFAULT '', cached_manifest_json TEXT NOT NULL DEFAULT '{}', updated_at VARCHAR(32) NOT NULL)",
        ]
        for stmt in ddls:
            self._execute(conn, stmt)

    def _seed_if_empty(self, conn: Any) -> None:
        now = utc_now_iso()
        cnt_row = self._fetchone(conn, "SELECT COUNT(*) AS cnt FROM core_projects")
        if self.seed_demo and (not cnt_row or int(cnt_row["cnt"]) == 0):
            self._seed_core_projects(conn, now)

        m_row = self._fetchone(conn, "SELECT COUNT(*) AS cnt FROM core_metric_watch")
        if self.seed_demo and (not m_row or int(m_row["cnt"]) == 0):
            self._seed_metric_watch(conn)

        ai_row = self._fetchone(conn, "SELECT id FROM cd_ai_config WHERE id = ?", ("default",))
        if not ai_row:
            self._execute(
                conn,
                "INSERT INTO cd_ai_config (id, provider, base_url, api_key, model, temperature, enabled, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("default", "openai-compatible", "", "", "", 0.2, 0, now),
            )

        # Seed ONLY pure-neutral core Registry Source (zero private/industry sources pre-loaded!)
        if (ROOT_DIR / "extensions/core-registry.json").is_file() and not self._fetchone(
            conn, "SELECT id FROM cd_registry_sources WHERE id = ?", ("src_core_official",)
        ):
            self._execute(
                conn,
                "INSERT INTO cd_registry_sources (id, name, kind, url, auth_token, enabled, last_sync_at, cached_manifest_json, updated_at) VALUES (?, ?, ?, ?, '', 1, '', '{}', ?)",
                ("src_core_official", "CanvasDesk 核心通用样板源（内置）", "builtin_core", "extensions/core-registry.json", now),
            )

        # Seed 2 pure-neutral programmable Data Connector starter adapters
        for cid, cname, ckind, ns, code in (
            ("conn_rest_json_demo", "通用 REST JSON 数据接入器", "rest_json", "rest_sync", DEFAULT_ADAPTER_REST_CODE),
            ("conn_csv_paste_demo", "通用 CSV / 文本解析接入器", "csv_text", "csv_import", DEFAULT_ADAPTER_CSV_CODE),
        ):
            if not self._fetchone(conn, "SELECT id FROM cd_connector_adapters WHERE id = ?", (cid,)):
                self._execute(
                    conn,
                    """
                    INSERT INTO cd_connector_adapters (
                        id, name, adapter_kind, version, source_id, endpoint_url,
                        auth_header, secret_token, target_namespace, adapter_code, history_json, updated_at
                    ) VALUES (?, ?, ?, '1.0.0', 'src_core_official', '', 'Authorization', '', ?, ?, '[]', ?)
                    """,
                    (cid, cname, ckind, ns, code, now),
                )

    def _seed_core_projects(self, conn: Any, now: str) -> None:
        # Row 0: Reference baseline row (is_reference=1)
        self._execute(
            conn,
            """
            INSERT INTO core_projects (
                id, item_code, title, owner_org, budget, actual, metric_rate, baseline_rate, delta_val,
                cycle_label, grade_label, due_date, category_tag, team_name, status_label, is_reference, row_version, updated_at
            ) VALUES (0, 'REF-000', '标准参考基线（Q3 A+）', '平台基准指标库', NULL, NULL, 2.32, 2.32, 0.0, 'Q3', 'A+', '2026-12-08', '基准参考', '全平台', '基线参考', 1, 1, ?)
            """,
            (now,),
        )
        cycles = [("Q1", 2.05), ("Q2", 2.18), ("Q3", 2.32), ("Q4", 2.46)]
        grades = ["A+", "A+", "A", "A+", "B+"]
        for i in range(1, 36):
            org, pfx = SAMPLE_ORGS[(i - 1) % len(SAMPLE_ORGS)]
            cyc, base = cycles[(i - 1) % 4]
            budget = round(8.0 + ((i * 3) % 16) * 1.5, 1)
            actual = round(min(budget, max(2.0, budget * (0.28 + ((i * 7) % 5) * 0.11))), 1)
            metric = round(base + (((i * 11) % 48) - 10) / 100.0, 2)
            delta = round((metric - base) * 100.0, 1)
            grade = grades[(i - 1) % len(grades)]
            cat = VALID_CATEGORIES[(i - 1) % len(VALID_CATEGORIES)]
            team = VALID_TEAMS[(i - 1) % len(VALID_TEAMS)]
            status = VALID_STATUSES[(i - 1) % len(VALID_STATUSES)]
            due = f"2026-12-{10 + (i % 19):02d}"
            self._execute(
                conn,
                """
                INSERT INTO core_projects (
                    id, item_code, title, owner_org, budget, actual, metric_rate, baseline_rate, delta_val,
                    cycle_label, grade_label, due_date, category_tag, team_name, status_label, is_reference, row_version, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?)
                """,
                (
                    i, f"PRJ-2026-{i:03d}", f"26{pfx}专项{i:03d}", org, budget, actual,
                    metric, base, delta, cyc, grade, due, cat, team, status, now,
                ),
            )

    def _seed_metric_watch(self, conn: Any) -> None:
        cycles = [("Q1", 2.05), ("Q2", 2.18), ("Q3", 2.32), ("Q4", 2.46)]
        activities = ["高频", "常规", "重点"]
        for i in range(18):
            org, pfx = SAMPLE_ORGS[i % len(SAMPLE_ORGS)]
            cyc, base = cycles[i % 4]
            metric = round(base + (((i * 9) % 45) - 15) / 100.0, 2)
            hi = round(metric + 0.02, 2)
            lo = round(metric - 0.01, 2)
            delta = round((hi - base) * 100.0, 1)
            budget = round(5.0 + (i % 6) * 2.5, 1)
            actual = round(2.0 + (i % 4) * 1.2, 1)
            self._execute(
                conn,
                """
                INSERT INTO core_metric_watch (
                    id, title, owner_org, cycle_label, grade_label, metric_rate, baseline_rate,
                    high_val, low_val, delta_val, budget, actual, activity_label, team_name, category_tag
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"MW{i + 1}", f"26{pfx}指标{101 + i}", org, cyc, "A+" if i % 2 == 0 else "A",
                    metric, base, hi, lo, delta, budget, actual,
                    activities[i % 3], VALID_TEAMS[i % len(VALID_TEAMS)], VALID_CATEGORIES[i % len(VALID_CATEGORIES)],
                ),
            )

    def _map_project_row(self, r: dict[str, Any]) -> dict[str, Any]:
        rid = int(r["id"])
        return {
            "id": f"PRJ{rid}" if rid > 0 else "REF0",
            "_version": int(r.get("row_version") or 1),
            "code": r["item_code"],
            "name": r["title"],
            "org": r["owner_org"],
            "budget": float(r["budget"]) if r["budget"] is not None else None,
            "actual": float(r["actual"]) if r["actual"] is not None else None,
            "metric": float(r["metric_rate"]),
            "baseline": float(r["baseline_rate"]),
            "delta": float(r["delta_val"]),
            "cycle": r["cycle_label"],
            "grade": r["grade_label"],
            "category": r["category_tag"],
            "team": r["team_name"],
            "dueDate": str(r["due_date"])[:10],
            "status": r["status_label"],
        }

    def _map_metric_row(self, r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": r["id"],
            "name": r["title"],
            "org": r["owner_org"],
            "cycle": r["cycle_label"],
            "grade": r["grade_label"],
            "metric": float(r["metric_rate"]),
            "baseline": float(r["baseline_rate"]),
            "highVal": float(r["high_val"]),
            "lowVal": float(r["low_val"]),
            "delta": float(r["delta_val"]),
            "budget": float(r["budget"]),
            "actual": float(r["actual"]),
            "activity": r["activity_label"],
            "team": r["team_name"],
            "category": r["category_tag"],
        }

    def _query_group_summary(self, conn: Any) -> list[dict[str, Any]]:
        rows = self._fetchall(conn, "SELECT team, count, budget, actual, metric, delta FROM v_core_group_summary")
        by_t = {r["team"]: r for r in rows}
        out: list[dict[str, Any]] = []
        for idx, tm in enumerate(VALID_TEAMS):
            hit = by_t.get(tm)
            if hit:
                out.append({
                    "id": f"GRP{idx + 1}", "team": tm, "count": int(hit["count"]),
                    "budget": round(float(hit["budget"] or 0), 2), "actual": round(float(hit["actual"] or 0), 2),
                    "metric": round(float(hit["metric"] or 0), 2), "delta": round(float(hit["delta"] or 0), 1),
                })
            else:
                out.append({"id": f"GRP{idx + 1}", "team": tm, "count": 0, "budget": 0.0, "actual": 0.0, "metric": 0.0, "delta": 0.0})
        return out

    # ===== DataSource Catalog, Inspection & Query =====
    def list_datasources(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                p_cnt = int((self._fetchone(conn, "SELECT COUNT(*) AS cnt FROM core_projects WHERE is_reference = 0") or {}).get("cnt", 0))
                m_cnt = int((self._fetchone(conn, "SELECT COUNT(*) AS cnt FROM core_metric_watch") or {}).get("cnt", 0))
                e_cnt = int((self._fetchone(conn, "SELECT COUNT(*) AS cnt FROM core_ext_records") or {}).get("cnt", 0))
                builtins = [
                    {"id": "ds_projects", "name": f"通用项目台账（{self.engine.upper()} 实库 · {p_cnt}条）", "kind": "builtin_db", "engine": self.engine, "sqlPreview": "SELECT * FROM v_core_projects ORDER BY id DESC", "rowCount": p_cnt, "writable": True, "builtin": True},
                    {"id": "ds_group_summary", "name": f"团队分组汇总（{self.engine.upper()} 聚合视图 · {len(VALID_TEAMS)}条）", "kind": "builtin_db", "engine": self.engine, "sqlPreview": "SELECT * FROM v_core_group_summary", "rowCount": len(VALID_TEAMS), "writable": False, "builtin": True},
                    {"id": "ds_metric_watch", "name": f"实时指标监控（{self.engine.upper()} 实库 · {m_cnt}条）", "kind": "builtin_db", "engine": self.engine, "sqlPreview": "SELECT * FROM core_metric_watch ORDER BY delta_val DESC", "rowCount": m_cnt, "writable": False, "builtin": True},
                    {"id": "ds_ext_records", "name": f"通用接入扩展台账（{self.engine.upper()} 实库 · {e_cnt}条）", "kind": "builtin_db", "engine": self.engine, "sqlPreview": "SELECT * FROM core_ext_records ORDER BY id DESC", "rowCount": e_cnt, "writable": True, "builtin": True},
                ]
                for cr in self._fetchall(conn, "SELECT id, name, kind, config_json, updated_at FROM cd_datasources ORDER BY updated_at DESC"):
                    cfg = json.loads(cr["config_json"] or "{}")
                    builtins.append({
                        "id": cr["id"], "name": cr["name"], "kind": cr["kind"],
                        "engine": self.engine if cr["kind"] == "db_table" else "rest_api",
                        "sqlPreview": f"SELECT * FROM {cfg.get('tableName', '')}" if cr["kind"] == "db_table" else f"GET {cfg.get('url', '')}",
                        "config": {k: v for k, v in cfg.items() if k != "headers"},
                        "hasHeaders": bool(cfg.get("headers")), "writable": False, "builtin": False, "updatedAt": cr["updated_at"],
                    })
                for item in self.list_connector_adapters():
                    if item["adapterKind"] == "mapped":
                        from .datasets import read_info
                        fingerprint = connectors.fingerprint(item)
                        current = self._fetchone(conn,"SELECT updated_at FROM cd_source_data WHERE fingerprint=?",(fingerprint,))
                        info = read_info(self,conn,fingerprint,current["updated_at"] if current else "")
                        if self._document_location:
                            local = self.get_connector_adapter_secret(item["id"])
                            if "localRows" in local:
                                info = connectors.local_status(local)
                        builtins.append(dict(id=connectors.PREFIX + item["id"], name=item["name"],
                                             engine=self.engine, kind="connector", writable=False,
                                             adapterId=item["id"], version=item["version"],dataset=info))
                return builtins
            finally:
                self._close_if_needed(conn)

    def inspect_tables_and_views(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                out: list[dict[str, Any]] = []
                if self.engine == "sqlite":
                    objs = self._fetchall(conn, "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY type, name")
                    for obj in objs:
                        tname = obj["name"]
                        if not SAFE_IDENT_RE.match(tname) or tname.lower().startswith("cd_"):
                            continue
                        cols = self._fetchall(conn, f"PRAGMA table_info({tname})")
                        cnt = int((self._fetchone(conn, f"SELECT COUNT(*) AS cnt FROM {tname}") or {}).get("cnt", 0))
                        out.append({"name": tname, "kind": obj["type"], "rowCount": cnt, "columns": [{"name": c["name"], "type": c["type"] or "TEXT"} for c in cols]})
                else:
                    objs = self._fetchall(conn, "SELECT table_name AS name, LOWER(table_type) AS type FROM information_schema.tables WHERE table_schema = current_schema() ORDER BY table_type, table_name")
                    for obj in objs:
                        tname = obj["name"]
                        if not SAFE_IDENT_RE.match(tname) or tname.lower().startswith("cd_"):
                            continue
                        cols = self._fetchall(conn, "SELECT column_name AS name, data_type AS type FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ? ORDER BY ordinal_position", (tname,))
                        cnt = int((self._fetchone(conn, f"SELECT COUNT(*) AS cnt FROM {tname}") or {}).get("cnt", 0))
                        out.append({"name": tname, "kind": "view" if "view" in obj["type"] else "table", "rowCount": cnt, "columns": cols})
                return out
            finally:
                self._close_if_needed(conn)

    def register_datasource(self, ds_id: str, name: str, kind: str, config: dict[str, Any]) -> dict[str, Any]:
        ds_id = str(ds_id or "").strip()
        name = str(name or "").strip()
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9_-]{2,48}$", ds_id):
            raise ValueError("数据源 ID 需以字母开头，3–49 位字母/数字/下划线")
        if ds_id.startswith(("md_", connectors.PREFIX)) or ds_id in {"ds_projects", "ds_group_summary", "ds_metric_watch", "ds_ext_records"}:
            raise ValueError("内置数据源 ID 不可覆盖，请使用新的自定义 ID")
        if not name:
            raise ValueError("数据源名称不能为空")
        if kind == "db_table":
            tname = str(config.get("tableName") or "").strip()
            if not SAFE_IDENT_RE.match(tname) or tname.lower().startswith("cd_"):
                raise ValueError("非法表/视图名称（不可指向系统元数据表 cd_*）")
            if tname not in {t["name"] for t in self.inspect_tables_and_views()}:
                raise ValueError(f"当前数据库中未找到表或视图：{tname}")
            clean_cfg = {"tableName": tname, "limit": max(10, min(500, int(config.get("limit") or 200)))}
        elif kind == "rest_api":
            url = str(config.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                raise ValueError("外部接口地址必须以 http:// 或 https:// 开头")
            headers = config.get("headers") if isinstance(config.get("headers"), dict) else {}
            clean_cfg = {"url": url, "dataPath": str(config.get("dataPath") or "").strip(), "headers": {str(k): str(v) for k, v in headers.items() if str(k).strip()}}
        else:
            raise ValueError("仅支持 db_table 或 rest_api 类型数据源")

        with self._lock:
            conn = self._connect()
            try:
                now = utc_now_iso()
                if self._fetchone(conn, "SELECT id FROM cd_datasources WHERE id = ?", (ds_id,)):
                    self._execute(conn, "UPDATE cd_datasources SET name = ?, kind = ?, config_json = ?, updated_at = ? WHERE id = ?", (name, kind, json.dumps(clean_cfg, ensure_ascii=False), now, ds_id))
                else:
                    self._execute(conn, "INSERT INTO cd_datasources (id, name, kind, config_json, updated_at) VALUES (?, ?, ?, ?, ?)", (ds_id, name, kind, json.dumps(clean_cfg, ensure_ascii=False), now))
                conn.commit()
            finally:
                self._close_if_needed(conn)
        return self.query_datasource(ds_id)

    def delete_datasource(self, ds_id: str) -> bool:
        if ds_id.startswith("md_") or ds_id in {"ds_projects", "ds_group_summary", "ds_metric_watch", "ds_ext_records"}:
            raise ValueError("内置核心数据源不可删除")
        with self._lock:
            conn = self._connect()
            try:
                n = self._execute(conn, "DELETE FROM cd_datasources WHERE id = ?", (ds_id,))
                conn.commit()
                return n > 0
            finally:
                self._close_if_needed(conn)

    def query_datasource(self, ds_id: str, *, rest_limit=500) -> dict[str, Any]:
        if ds_id.startswith(connectors.PREFIX):
            rec = self.get_connector_adapter_secret(ds_id[len(connectors.PREFIX):])
            if rec and rec["adapterKind"] == "mapped":
                return connectors.table(self, rec)
        # Allow legacy/external pack alias resolution cleanly without hardcoding domain schemas
        alias_map = {"ds_issuance": "ds_projects", "ds_branch_summary": "ds_group_summary", "ds_quote_watch": "ds_metric_watch", "ds_special_biz": "ds_ext_records"}
        eff_id = alias_map.get(ds_id, ds_id)
        with self._lock:
            conn = self._connect()
            try:
                if eff_id == "ds_projects":
                    ref_raw = self._fetchone(conn, "SELECT * FROM core_projects WHERE is_reference = 1 LIMIT 1")
                    biz_raw = self._fetchall(conn, "SELECT * FROM core_projects WHERE is_reference = 0 ORDER BY id DESC")
                    rows = [self._map_project_row(r) for r in biz_raw]
                    ref = self._map_project_row(ref_raw) if ref_raw else None
                    return {
                        "id": "ds_projects", "name": f"通用项目台账（{self.engine.upper()} 实库 · {len(rows)}条）",
                        "sqlPreview": "SELECT * FROM v_core_projects ORDER BY id DESC", "engine": self.engine,
                        "writable": True, "referenceRow": ref, "columns": PROJECTS_COLUMNS,
                        "defaultPinned": {"name": "left"}, "rows": rows, "total": len(rows),
                    }
                if eff_id == "ds_group_summary":
                    rows = self._query_group_summary(conn)
                    return {
                        "id": "ds_group_summary", "name": f"团队分组汇总（{self.engine.upper()} 聚合视图 · {len(rows)}条）",
                        "sqlPreview": "SELECT * FROM v_core_group_summary", "engine": self.engine,
                        "writable": False, "referenceRow": None, "columns": GROUP_SUMMARY_COLUMNS,
                        "defaultPinned": {"team": "left"}, "rows": rows, "total": len(rows),
                    }
                if eff_id == "ds_metric_watch":
                    raw = self._fetchall(conn, "SELECT * FROM core_metric_watch ORDER BY delta_val DESC")
                    rows = [self._map_metric_row(r) for r in raw]
                    return {
                        "id": "ds_metric_watch", "name": f"实时指标监控（{self.engine.upper()} 实库 · {len(rows)}条）",
                        "sqlPreview": "SELECT * FROM core_metric_watch ORDER BY delta_val DESC", "engine": self.engine,
                        "writable": False,
                        "referenceRow": {"name": "指标基线（Q3）", "org": "平台基准", "cycle": "Q3", "grade": "A+", "metric": 2.32, "baseline": 2.32, "highVal": 2.33, "lowVal": 2.31, "delta": 1.0, "activity": "基准"} if rows else None,
                        "columns": METRIC_WATCH_COLUMNS, "defaultPinned": {"name": "left"}, "rows": rows, "total": len(rows),
                    }
                if eff_id == "ds_ext_records":
                    raw = self._fetchall(conn, "SELECT * FROM core_ext_records ORDER BY id DESC LIMIT 300")
                    rows = [
                        {
                            "id": f"EXT{r['id']}", "recordId": r["record_id"], "namespace": r["namespace"],
                            "title": r["title"], "category": r["category"], "status": r["status"],
                            "updatedAt": r["updated_at"], "_version": int(r.get("row_version") or 1),
                            "payload": json.loads(r["payload_json"] or "{}"),
                        }
                        for r in raw
                    ]
                    return {
                        "id": "ds_ext_records", "name": f"通用接入扩展台账（{self.engine.upper()} 实库 · {len(rows)}条）",
                        "sqlPreview": "SELECT * FROM core_ext_records ORDER BY id DESC", "engine": self.engine,
                        "writable": True, "referenceRow": None, "columns": EXT_RECORDS_COLUMNS,
                        "defaultPinned": {"recordId": "left"}, "rows": rows, "total": len(rows),
                    }

                meta = self._fetchone(conn, "SELECT id, name, kind, config_json FROM cd_datasources WHERE id = ?", (ds_id,))
                if not meta:
                    raise KeyError(f"未找到数据源：{ds_id}")
                cfg = json.loads(meta["config_json"] or "{}")
                if meta["kind"] == "db_table":
                    tname = str(cfg.get("tableName") or "")
                    if not SAFE_IDENT_RE.match(tname) or tname.lower().startswith("cd_"):
                        raise ValueError("非法数据表名称")
                    lim = max(10, min(500, int(cfg.get("limit") or 200)))
                    raw_rows = self._fetchall(conn, f"SELECT * FROM {tname} LIMIT ?", (lim,))
                    rows = []
                    for idx, r in enumerate(raw_rows):
                        item = {k: (float(v) if type(v).__name__ == "Decimal" else v) for k, v in r.items()}
                        if "id" not in item:
                            item["id"] = f"{ds_id}_{idx + 1}"
                        rows.append(item)
                    cols = infer_columns_from_rows(rows)
                    return {"id": ds_id, "name": meta["name"], "sqlPreview": f"SELECT * FROM {tname} LIMIT {lim}", "engine": self.engine, "writable": False, "referenceRow": None, "columns": cols, "defaultPinned": {cols[0]["key"]: "left"} if cols else {}, "rows": rows, "total": len(rows)}

                if meta["kind"] == "rest_api":
                    url = str(cfg.get("url") or "")
                    headers = cfg.get("headers") if isinstance(cfg.get("headers"), dict) else {}
                    req = urllib.request.Request(url, headers={"Accept": "application/json", **headers}, method="GET")
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
                    arr = resolve_json_path(parsed, str(cfg.get("dataPath") or ""))
                    if not isinstance(arr, list):
                        arr = [arr] if isinstance(arr, dict) else []
                    rows = [{**item, "id": item.get("id", f"{ds_id}_{i + 1}")} for i, item in enumerate(arr[:rest_limit]) if isinstance(item, dict)]
                    cols = infer_columns_from_rows(rows)
                    return {"id": ds_id, "name": meta["name"], "sqlPreview": f"GET {url}", "engine": "rest_api", "writable": False, "referenceRow": None, "columns": cols, "defaultPinned": {cols[0]["key"]: "left"} if cols else {}, "rows": rows, "total": len(rows)}

                raise ValueError(f"不支持的数据源类型：{meta['kind']}")
            finally:
                self._close_if_needed(conn)

    def test_connection(self, kind: str, target: str, headers: dict[str, str] | None = None, data_path: str = "") -> dict[str, Any]:
        if kind == "rest_api":
            if not target.startswith(("http://", "https://")):
                return {"ok": False, "error": "URL 必须以 http:// 或 https:// 开头"}
            try:
                req = urllib.request.Request(target, headers={"Accept": "application/json", **(headers or {})}, method="GET")
                with urllib.request.urlopen(req, timeout=10) as resp:
                    status = resp.status
                    parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
                arr = resolve_json_path(parsed, data_path)
                count = len(arr) if isinstance(arr, list) else (1 if isinstance(arr, dict) else 0)
                return {"ok": True, "status": status, "sampleCount": count, "message": f"HTTP {status} 连通成功，解析到 {count} 条记录"}
            except Exception as exc:
                return {"ok": False, "error": f"外部 API 请求失败：{exc}"}
        if kind == "database":
            url = (target or "").strip()
            if not url:
                return {"ok": True, "engine": self.engine, "message": f"当前内置 {self.engine.upper()} 数据库运行正常（{self.db_display}）"}
            if url.startswith("sqlite:///"):
                try:
                    with sqlite3.connect(url[len("sqlite:///"):]) as c:
                        cnt = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type IN ('table','view')").fetchone()[0]
                    return {"ok": True, "engine": "sqlite", "message": f"SQLite 连通成功（发现 {cnt} 个表/视图）"}
                except Exception as exc:
                    return {"ok": False, "error": f"SQLite 打开失败：{exc}"}
            if url.startswith(("postgresql://", "postgres://")):
                try:
                    import psycopg  # type: ignore

                    with psycopg.connect(url, connect_timeout=5) as c:
                        ver = c.execute("SELECT version()").fetchone()[0]
                    return {"ok": True, "engine": "postgresql", "message": f"PostgreSQL 连通成功：{str(ver)[:72]}"}
                except Exception as exc:
                    return {"ok": False, "error": f"PostgreSQL 连接失败：{exc}"}
            return {"ok": False, "error": "仅支持 sqlite:///... 或 postgresql://... 连接串"}
        return {"ok": False, "error": "未知测试类型"}

    # ===== Generic Extensible Records Store (used by Programmable Data Connectors & Private Packs) =====
    def list_ext_records(self, namespace: str = "") -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                if namespace:
                    rows = self._fetchall(conn, "SELECT * FROM core_ext_records WHERE namespace = ? ORDER BY id DESC", (namespace,))
                else:
                    rows = self._fetchall(conn, "SELECT * FROM core_ext_records ORDER BY id DESC LIMIT 300")
                return [
                    {
                        "id": f"EXT{r['id']}", "namespace": r["namespace"], "recordId": r["record_id"],
                        "title": r["title"], "category": r["category"], "status": r["status"],
                        "_version": int(r.get("row_version") or 1), "updatedAt": r["updated_at"],
                        "payload": json.loads(r["payload_json"] or "{}"),
                    }
                    for r in rows
                ]
            finally:
                self._close_if_needed(conn)

    def upsert_ext_record(
        self,
        *,
        namespace: str,
        record_id: str,
        title: str,
        category: str = "",
        status: str = "",
        payload: dict[str, Any] | None = None,
        operator: str = "管理员",
        skip_audit: bool = False,
    ) -> dict[str, Any]:
        ns = re.sub(r"[^a-zA-Z0-9_-]", "_", str(namespace or "default"))[:64]
        rid = str(record_id or "").strip()[:64]
        if not rid:
            raise ValueError("record_id 不能为空")
        now = utc_now_iso()
        ptxt = json.dumps(payload or {}, ensure_ascii=False, default=str)
        with self._lock:
            conn = self._connect()
            try:
                cur = self._fetchone(conn, "SELECT id, row_version FROM core_ext_records WHERE namespace = ? AND record_id = ?", (ns, rid))
                if cur:
                    ver = int(cur["row_version"]) + 1
                    self._execute(conn, "UPDATE core_ext_records SET title = ?, category = ?, status = ?, payload_json = ?, row_version = ?, updated_at = ? WHERE id = ?", (str(title)[:160], str(category)[:64], str(status)[:48], ptxt, ver, now, cur["id"]))
                else:
                    ver = 1
                    self._execute(conn, "INSERT INTO core_ext_records (namespace, record_id, title, category, status, payload_json, row_version, updated_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)", (ns, rid, str(title)[:160], str(category)[:64], str(status)[:48], ptxt, now))
                if not skip_audit:
                    self._insert_audit(conn, now, operator, "ext_record:upsert", f"connector:{ns}", [rid], f"写入扩展台账 [{ns}] {rid} ({title})")
                conn.commit()
                return {"namespace": ns, "recordId": rid, "title": str(title)[:160], "_version": ver, "updatedAt": now}
            finally:
                self._close_if_needed(conn)

    def delete_ext_record(self, namespace: str, record_id: str, operator: str = "管理员") -> bool:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                n = self._execute(conn, "DELETE FROM core_ext_records WHERE namespace = ? AND record_id = ?", (namespace, record_id))
                if n > 0:
                    self._insert_audit(conn, now, operator, "ext_record:delete", f"connector:{namespace}", [record_id], f"删除扩展台账 [{namespace}] {record_id}")
                conn.commit()
                return n > 0
            finally:
                self._close_if_needed(conn)

    # ===== Transactional Write Actions (@canvas_action on core_projects) =====
    def execute_write_action(
        self,
        action_id: str,
        payload: dict[str, Any] | None = None,
        selected_ids: list[str] | None = None,
        operator: str = "管理员",
    ) -> dict[str, Any]:
        p = payload or {}
        sel = selected_ids or []
        now = utc_now_iso()
        norm_act = action_id.replace("write:issuance.", "write:projects.")
        if "action:"+norm_act in getattr(self,"blocked",()):
            return {"ok":False,"error":"当前成员没有该业务动作的权限。"}

        with self._lock:
            conn = self._connect()
            try:
                if norm_act == "write:projects.create":
                    name = str(p.get("name") or p.get("bond") or "").strip()
                    org = str(p.get("org") or p.get("issuer") or "").strip()
                    try:
                        budget = float(p.get("budget") if "budget" in p else p.get("amount"))
                        actual = float(p.get("actual") if "actual" in p else p.get("own"))
                        metric = float(p.get("metric") if "metric" in p else p.get("rate"))
                    except (TypeError, ValueError):
                        return {"ok": False, "error": "校验失败：计划规模、已落地与达成指数必须为有效数字"}
                    if not name:
                        return {"ok": False, "error": "校验失败：项目名称不能为空"}
                    if not org:
                        return {"ok": False, "error": "校验失败：负责主体不能为空"}
                    if budget <= 0:
                        return {"ok": False, "error": "校验失败：计划规模必须大于 0"}
                    if actual < 0:
                        return {"ok": False, "error": "校验失败：已落地规模不可为负数"}
                    if actual > budget:
                        return {"ok": False, "error": f"校验拦截：已落地 ({actual}) 不可大于计划规模 ({budget})"}
                    if metric <= 0 or metric > 100:
                        return {"ok": False, "error": "校验失败：达成指数需在 (0, 100]% 之间"}

                    cycle = p.get("cycle") if p.get("cycle") in CYCLE_BASELINES else "Q3"
                    baseline = CYCLE_BASELINES[cycle]
                    delta = round((metric - baseline) * 100.0, 1)
                    grade = p.get("grade") if p.get("grade") in VALID_GRADES else "A+"
                    cat = p.get("category") if p.get("category") in VALID_CATEGORIES else VALID_CATEGORIES[0]
                    team = p.get("team") if p.get("team") in VALID_TEAMS else VALID_TEAMS[0]
                    status = p.get("status") if p.get("status") in VALID_STATUSES else VALID_STATUSES[0]
                    due = str(p.get("dueDate") or "2026-12-25")[:10]

                    max_row = self._fetchone(conn, "SELECT COALESCE(MAX(id), 0) AS mx FROM core_projects")
                    next_id = int((max_row or {}).get("mx") or 0) + 1
                    code = str(p.get("code") or f"PRJ-2026-{next_id:03d}")
                    self._execute(
                        conn,
                        """
                        INSERT INTO core_projects (
                            id, item_code, title, owner_org, budget, actual, metric_rate, baseline_rate, delta_val,
                            cycle_label, grade_label, due_date, category_tag, team_name, status_label, is_reference, row_version, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?)
                        """,
                        (next_id, code, name, org, round(budget, 2), round(actual, 2), round(metric, 2), baseline, delta, cycle, grade, due, cat, team, status, now),
                    )
                    ext_id = f"PRJ{next_id}"
                    summary = f"新增项目 {name}（计划 {round(budget, 2)} / 指数 {round(metric, 2)}%）"
                    audit = self._insert_audit(conn, now, operator, norm_act, "POST /api/v1/actions/projects.create", [ext_id], summary)
                    conn.commit()
                    return self._pack_write_response(conn, [ext_id], summary, audit)

                if norm_act == "write:projects.update":
                    num_id = parse_project_id(p.get("id"))
                    if num_id is None:
                        return {"ok": False, "error": f"无效记录 ID：{p.get('id')}"}
                    cur = self._fetchone(conn, "SELECT * FROM core_projects WHERE id = ? AND is_reference = 0", (num_id,))
                    if not cur:
                        return {"ok": False, "error": f"未找到待更新记录：{p.get('id')}"}
                    cur_ver = int(cur.get("row_version") or 1)
                    if p.get("_version") is not None and int(p.get("_version")) != cur_ver:
                        return {"ok": False, "error": f"乐观锁冲突：记录 {cur['title']} 当前版本为 v{cur_ver}（提交为 v{p.get('_version')}），请刷新后重试"}

                    next_name = str(p.get("name", p.get("bond", cur["title"]))).strip()
                    next_org = str(p.get("org", p.get("issuer", cur["owner_org"]))).strip()
                    try:
                        next_budget = float(p["budget"]) if "budget" in p else float(cur["budget"])
                        next_actual = float(p["actual"]) if "actual" in p else float(cur["actual"])
                        next_metric = float(p["metric"]) if "metric" in p else float(cur["metric_rate"])
                    except (TypeError, ValueError):
                        return {"ok": False, "error": "校验失败：数值字段格式不正确"}
                    if not next_name or not next_org or next_budget <= 0 or next_actual < 0 or next_actual > next_budget or next_metric <= 0 or next_metric > 100:
                        return {"ok": False, "error": "校验拦截：字段为空或已落地不可大于计划规模"}

                    next_cyc = p["cycle"] if p.get("cycle") in CYCLE_BASELINES else cur["cycle_label"]
                    next_base = CYCLE_BASELINES[next_cyc] if "cycle" in p else float(cur["baseline_rate"])
                    next_delta = round((next_metric - next_base) * 100.0, 1)
                    next_grade = p["grade"] if p.get("grade") in VALID_GRADES else cur["grade_label"]
                    next_cat = p["category"] if p.get("category") in VALID_CATEGORIES else cur["category_tag"]
                    next_team = p["team"] if p.get("team") in VALID_TEAMS else cur["team_name"]
                    next_status = p["status"] if p.get("status") in VALID_STATUSES else cur["status_label"]
                    next_due = str(p["dueDate"])[:10] if "dueDate" in p else str(cur["due_date"])[:10]
                    next_ver = cur_ver + 1

                    updated = self._execute(
                        conn,
                        """
                        UPDATE core_projects
                        SET title = ?, owner_org = ?, budget = ?, actual = ?, metric_rate = ?, baseline_rate = ?, delta_val = ?,
                            cycle_label = ?, grade_label = ?, category_tag = ?, team_name = ?, status_label = ?, due_date = ?,
                            row_version = ?, updated_at = ?
                        WHERE id = ? AND row_version = ? AND is_reference = 0
                        """,
                        (next_name, next_org, round(next_budget, 2), round(next_actual, 2), round(next_metric, 2), next_base, next_delta, next_cyc, next_grade, next_cat, next_team, next_status, next_due, next_ver, now, num_id, cur_ver),
                    )
                    if updated == 0:
                        return {"ok": False, "error": "乐观锁冲突：记录已被并发更新"}
                    ext_id = f"PRJ{num_id}"
                    summary = f"更新 {next_name} → v{next_ver}（计划 {round(next_budget, 2)} / 落地 {round(next_actual, 2)} / {next_status}）"
                    audit = self._insert_audit(conn, now, operator, norm_act, "POST /api/v1/actions/projects.update", [ext_id], summary)
                    conn.commit()
                    return self._pack_write_response(conn, [ext_id], summary, audit)

                if norm_act == "write:projects.batch_status":
                    num_ids = [nid for nid in (parse_project_id(x) for x in sel) if nid is not None]
                    if not num_ids:
                        return {"ok": False, "error": "请先在表格勾选至少 1 条记录"}
                    target_status = str(p.get("targetStatus") or "")
                    if target_status not in VALID_STATUSES:
                        return {"ok": False, "error": f"非法目标状态：{target_status}"}
                    mutated_ext: list[str] = []
                    for nid in num_ids:
                        if self._execute(conn, "UPDATE core_projects SET status_label = ?, row_version = row_version + 1, updated_at = ? WHERE id = ? AND is_reference = 0", (target_status, now, nid)) > 0:
                            mutated_ext.append(f"PRJ{nid}")
                    if not mutated_ext:
                        return {"ok": False, "error": "未匹配到可更新记录"}
                    remark = str(p.get("remark") or "").strip()
                    summary = f"批量将 {len(mutated_ext)} 项状态更新为「{target_status}」" + (f"（{remark}）" if remark else "")
                    audit = self._insert_audit(conn, now, operator, norm_act, "POST /api/v1/actions/projects.batch_status", mutated_ext, summary)
                    conn.commit()
                    return self._pack_write_response(conn, mutated_ext, summary, audit)

                if norm_act == "write:projects.delete":
                    num_ids = [nid for nid in (parse_project_id(x) for x in sel) if nid is not None]
                    if not num_ids:
                        return {"ok": False, "error": "请先勾选至少 1 条要删除的记录"}
                    removed_names, removed_ext = [], []
                    for nid in num_ids:
                        row = self._fetchone(conn, "SELECT title FROM core_projects WHERE id = ? AND is_reference = 0", (nid,))
                        if row:
                            self._execute(conn, "DELETE FROM core_projects WHERE id = ? AND is_reference = 0", (nid,))
                            removed_names.append(row["title"])
                            removed_ext.append(f"PRJ{nid}")
                    if not removed_ext:
                        return {"ok": False, "error": "未匹配到可删除记录"}
                    reason = str(p.get("reason") or "").strip()
                    summary = f"删除 {len(removed_ext)} 条记录（{'、'.join(removed_names[:3])}）" + (f" · 原因：{reason}" if reason else "")
                    audit = self._insert_audit(conn, now, operator, norm_act, "POST /api/v1/actions/projects.delete", removed_ext, summary)
                    conn.commit()
                    return self._pack_write_response(conn, removed_ext, summary, audit)

                return {"ok": False, "error": f"未注册的写库动作：{action_id}"}
            finally:
                self._close_if_needed(conn)

    def _insert_audit(self, conn: Any, now: str, operator: str, action_id: str, endpoint: str, ids: list[str], summary: str) -> dict[str, Any]:
        self._execute(
            conn,
            "INSERT INTO cd_audit_logs (created_at, operator, action_id, endpoint, target_count, target_ids_json, summary) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (now, operator, action_id, endpoint, len(ids), json.dumps(ids, ensure_ascii=False), summary),
        )
        return {"time": now.split(" ")[-1], "createdAt": now, "operator": operator, "actionId": action_id, "endpoint": endpoint, "count": len(ids), "ids": ids, "summary": summary}

    def _pack_write_response(self, conn: Any, mutated_ids: list[str], summary: str, audit: dict[str, Any]) -> dict[str, Any]:
        biz_raw = self._fetchall(conn, "SELECT * FROM core_projects WHERE is_reference = 0 ORDER BY id DESC")
        return {"ok": True, "mutatedIds": mutated_ids, "summary": summary, "rows": [self._map_project_row(r) for r in biz_raw], "groupSummary": self._query_group_summary(conn), "audit": audit}

    # ===== Page Schema Persistence & Snapshots =====
    def list_pages(self, *, snapshots: bool = True) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                rows=self._fetchall(conn,"SELECT id, schema_json, version FROM cd_pages ORDER BY updated_at ASC, id")
                pages = {pr["id"]: json.loads(pr["schema_json"]) for pr in rows}
                snaps: dict[str, list[dict[str, Any]]] = {}
                if not snapshots:
                    return {"pages": pages, "snapshots": {}, "versions":{r["id"]:r["version"] for r in rows}}
                for sr in self._fetchall(conn, "SELECT page_id, ver, note, schema_json, created_at FROM cd_page_snapshots ORDER BY id ASC"):
                    snaps.setdefault(sr["page_id"], []).append({"ver": sr["ver"], "time": sr["created_at"], "note": sr["note"], "schema": json.loads(sr["schema_json"])})
                return {"pages": pages, "snapshots": snaps, "versions":{r["id"]:r["version"] for r in rows}}
            finally:
                self._close_if_needed(conn)

    def save_page(self, page_id: str, schema: dict[str, Any], note: str = "", expected=None) -> dict[str, Any]:
        from .ledger import transaction
        with transaction(self, True) as conn:
            return self.save_page_in(conn, page_id, schema, note, expected)

    def save_page_in(self, conn, page_id, schema, note, expected):
        if not re.match(r"^[a-z][a-z0-9_-]{1,63}$", str(page_id or "")):
            raise ValueError("页面 ID 格式不合法")
        if not isinstance(schema, dict) or not isinstance(schema.get("blocks"), list):
            raise ValueError("页面 Schema 缺少 blocks 数组")
        from .registry import valid_color_set
        for owner in [schema, *schema["blocks"]]:
            if not isinstance(owner, dict):
                continue
            if "colorSet" in owner and not valid_color_set(owner["colorSet"]):
                raise ValueError("页面或积木配色无效。")
            if "chartPalette" in owner and (owner is schema or owner.get("type") not in ("chart-deck", "mini-chart")
                                             or not valid_color_set(owner["chartPalette"])):
                raise ValueError("图表配色无效。")
        if any(isinstance(b,dict) and b.get("type") in ("layer-canvas","ui-collection") for b in schema["blocks"]):
            from . import media
            media.check_page(self,conn,page_id,schema)
        now = utc_now_iso()
        name = str(schema.get("name") or page_id)[:80]
        schema_txt = json.dumps(schema, ensure_ascii=False)
        cur = self._fetchone(conn, "SELECT version FROM cd_pages WHERE id = ?", (page_id,))
        conflict = "此页已在其他窗口保存。当前草稿已保留，请先核对另一窗口的版本。"
        if expected is not None and expected != (cur["version"] if cur else 0):
            raise ValueError(conflict)
        if cur:
            ver_num = int(cur["version"]) + 1
            if not self._execute(conn, "UPDATE cd_pages SET name = ?, schema_json = ?, version = ?, updated_at = ? WHERE id = ? AND version = ?", (name, schema_txt, ver_num, now, page_id, cur["version"])):
                raise ValueError(conflict)
        else:
            ver_num = 1
            self._execute(conn, "INSERT INTO cd_pages (id, name, schema_json, version, updated_at) VALUES (?, ?, ?, ?, ?)", (page_id, name, schema_txt, ver_num, now))
        ver_label = f"v1.{ver_num}"
        self._execute(conn, "INSERT INTO cd_page_snapshots (page_id, ver, note, schema_json, created_at) VALUES (?, ?, ?, ?, ?)", (page_id, ver_label, note.strip() or f"保存发布 {len(schema['blocks'])} 个画布块", schema_txt, now))
        return {"ok": True, "pageId": page_id, "version": ver_num, "ver": ver_label, "updatedAt": now}

    # ===== Audit Logs =====
    def list_audit_logs(self, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = self._fetchall(conn, "SELECT * FROM cd_audit_logs ORDER BY id DESC LIMIT ?", (max(1, min(200, limit)),))
                return [
                    {"id": r["id"], "time": str(r["created_at"]).split(" ")[-1], "createdAt": r["created_at"], "operator": r["operator"], "actionId": r["action_id"], "endpoint": r["endpoint"], "count": int(r["target_count"]), "ids": json.loads(r["target_ids_json"] or "[]"), "summary": r["summary"]}
                    for r in rows
                ]
            finally:
                self._close_if_needed(conn)

    def clear_audit_logs(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                self._execute(conn, "DELETE FROM cd_audit_logs")
                conn.commit()
            finally:
                self._close_if_needed(conn)

    # ===== AI Config (Masked) =====
    def get_ai_config_secret(self) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                row = self._fetchone(conn, "SELECT * FROM cd_ai_config WHERE id = ?", ("default",))
                base_url = (row["base_url"] if row else "") or os.environ.get("CANVASDESK_AI_BASE_URL", "")
                api_key = (row["api_key"] if row else "") or ""
                if not api_key and same_origin(base_url,os.environ.get("CANVASDESK_AI_BASE_URL","")):
                    api_key = os.environ.get("CANVASDESK_AI_API_KEY","")
                model = (row["model"] if row else "") or os.environ.get("CANVASDESK_AI_MODEL", "")
                return {
                    "provider": (row["provider"] if row else "openai-compatible") or "openai-compatible",
                    "baseUrl": base_url, "apiKey": api_key, "model": model,
                    "temperature": float(row["temperature"] if row and row["temperature"] is not None else 0.2),
                    "enabled": bool(row and row["enabled"]) or bool(base_url and model),
                    "updatedAt": (row["updated_at"] if row else ""),
                }
            finally:
                self._close_if_needed(conn)

    def get_ai_config_public(self) -> dict[str, Any]:
        sec = self.get_ai_config_secret()
        return {"provider": sec["provider"], "baseUrl": sec["baseUrl"], "apiKeyMasked": mask_secret(sec["apiKey"]), "hasApiKey": bool(sec["apiKey"]), "model": sec["model"], "temperature": sec["temperature"], "enabled": bool(sec["enabled"]), "configured": bool(sec["baseUrl"] and sec["model"]), "updatedAt": sec.get("updatedAt", "")}

    def save_ai_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        cur = self.get_ai_config_secret()
        provider = str(payload.get("provider") or cur["provider"] or "openai-compatible")[:48]
        base_url = str(payload.get("baseUrl") if "baseUrl" in payload else cur["baseUrl"]).strip().rstrip("/")
        model = str(payload.get("model") if "model" in payload else cur["model"]).strip()
        try:
            temp = max(0.0, min(1.5, float(payload.get("temperature", cur["temperature"]))))
        except (TypeError, ValueError):
            temp = 0.2
        existing = cur["apiKey"] if same_origin(base_url,cur["baseUrl"]) else ""
        api_key = "" if payload.get("clearApiKey") else (str(payload.get("apiKey") or "").strip() or existing)
        enabled = 1 if payload.get("enabled", bool(base_url and model)) else 0
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                self._execute(conn, "UPDATE cd_ai_config SET provider = ?, base_url = ?, api_key = ?, model = ?, temperature = ?, enabled = ?, updated_at = ? WHERE id = ?", (provider, base_url, api_key, model, temp, enabled, now, "default"))
                conn.commit()
            finally:
                self._close_if_needed(conn)
        return self.get_ai_config_public()

    # ===== Generic Workflow Engine =====
    def list_workflow_history(self, entity_id: str = "", block_id: str = "", limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                clauses, params = [], []
                if entity_id:
                    clauses.append("entity_id = ?"); params.append(entity_id)
                if block_id:
                    clauses.append("block_id = ?"); params.append(block_id)
                where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
                params.append(max(1, min(100, limit)))
                rows = self._fetchall(conn, f"SELECT * FROM cd_workflow_runs {where} ORDER BY id DESC LIMIT ?", tuple(params))
                return [
                    {"id": r["id"], "entityId": r["entity_id"], "blockId": r["block_id"], "workflowName": r["workflow_name"], "fromStage": r["from_stage"], "toStage": r["to_stage"], "checklist": json.loads(r["checklist_json"] or "[]"), "note": r["note"], "operator": r["operator"], "time": str(r["created_at"]).split(" ")[-1], "createdAt": r["created_at"]}
                    for r in rows
                ]
            finally:
                self._close_if_needed(conn)

    def execute_workflow_transition(
        self, *, entity_id: str, block_id: str, workflow_name: str, from_stage: str, to_stage: str,
        required_checklist: list[str], checked_items: list[str], is_rollback: bool = False,
        expected_version: int | None = None, note: str = "", operator: str = "管理员",
    ) -> dict[str, Any]:
        num_id = parse_project_id(entity_id)
        if num_id is None:
            return {"ok": False, "error": f"无效实体 ID：{entity_id}"}
        if not to_stage or from_stage == to_stage:
            return {"ok": False, "error": "目标阶段非法或与当前阶段相同"}
        if not is_rollback and required_checklist:
            missing = [item for item in required_checklist if item not in set(checked_items or [])]
            if missing:
                return {"ok": False, "error": f"前置检查项未完成（还差 {len(missing)} 项）：{missing[0]}"}
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = self._fetchone(conn, "SELECT * FROM core_projects WHERE id = ? AND is_reference = 0", (num_id,))
                if not cur:
                    return {"ok": False, "error": f"未找到记录：{entity_id}"}
                cur_ver = int(cur.get("row_version") or 1)
                if expected_version is not None and int(expected_version) != cur_ver:
                    return {"ok": False, "error": f"乐观锁冲突：{cur['title']} 当前版本为 v{cur_ver}"}
                if to_stage in VALID_STATUSES:
                    self._execute(conn, "UPDATE core_projects SET status_label = ?, row_version = ?, updated_at = ? WHERE id = ? AND row_version = ?", (to_stage, cur_ver + 1, now, num_id, cur_ver))
                else:
                    self._execute(conn, "UPDATE core_projects SET row_version = ?, updated_at = ? WHERE id = ? AND row_version = ?", (cur_ver + 1, now, num_id, cur_ver))
                self._execute(
                    conn,
                    "INSERT INTO cd_workflow_runs (entity_id, block_id, workflow_name, from_stage, to_stage, checklist_json, note, operator, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (entity_id, block_id or "wf_default", workflow_name or "通用流程", from_stage, to_stage, json.dumps(checked_items or [], ensure_ascii=False), str(note or "").strip(), operator, now),
                )
                summary = f"流程{'退回' if is_rollback else '推进'} {cur['title']}：{from_stage} → {to_stage}"
                audit = self._insert_audit(conn, now, operator, "capability:workflow.transition", "POST /api/v1/capabilities/workflow/transition", [entity_id], summary)
                conn.commit()
                resp = self._pack_write_response(conn, [entity_id], summary, audit)
                resp["transition"] = {"entityId": entity_id, "blockId": block_id or "wf_default", "workflowName": workflow_name, "fromStage": from_stage, "toStage": to_stage, "checklist": checked_items or [], "note": str(note or "").strip(), "operator": operator, "time": now.split(" ")[-1], "createdAt": now}
                return resp
            finally:
                self._close_if_needed(conn)

    # ===== Versioned Capability Plugins (cd_plugins) =====
    _frozen_plugins = None

    library_files = None
    side_libraries = None
    isolated_libraries = False

    def with_frozen_plugins(self, rows, files=None):
        view = copy.copy(self)
        view._frozen_plugins = rows
        view.library_files = files
        return view

    @staticmethod
    def disabled_interfaces(conn):
        rows = conn.execute("SELECT payload_json FROM cd_assets WHERE category='interface_off'")
        return {json.loads(row["payload_json"] if isinstance(row,dict) else row[0])["action"] for row in rows}

    def disabled_actions(self):
        with self._lock:
            conn = self._connect()
            try:
                return self.disabled_interfaces(conn)
            finally:
                self._close_if_needed(conn)

    def list_plugins(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = self._frozen_plugins
                if rows is None:
                    rows = self._fetchall(conn, "SELECT * FROM cd_plugins ORDER BY updated_at DESC")
                return [
                    {
                        "id": r["id"], "name": r["name"], "desc": r["description"], "tier": r["tier"],
                        "version": r.get("version") or "1.0.0", "sourceId": r.get("source_id") or "local",
                        "installedSha256": r.get("installed_sha256") or "", "locallyModified": bool(r.get("locally_modified", 0)),
                        "enabled": bool(r["enabled"]), "updatedAt": r["updated_at"], "pack": json.loads(r["pack_json"] or "{}"),
                    }
                    for r in rows
                ]
            finally:
                self._close_if_needed(conn)

    def get_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        if self._frozen_plugins is not None:
            return next((p for p in self.list_plugins() if p["id"] == plugin_id), None)
        with self._lock:
            conn = self._connect()
            try:
                r = self._fetchone(conn, "SELECT * FROM cd_plugins WHERE id = ?", (plugin_id,))
                if not r:
                    return None
                return {
                    "id": r["id"], "name": r["name"], "desc": r["description"], "tier": r["tier"],
                    "version": r.get("version") or "1.0.0", "sourceId": r.get("source_id") or "local",
                    "installedSha256": r.get("installed_sha256") or "", "locallyModified": bool(r.get("locally_modified", 0)),
                    "enabled": bool(r["enabled"]), "updatedAt": r["updated_at"], "pack": json.loads(r["pack_json"] or "{}"),
                }
            finally:
                self._close_if_needed(conn)

    def install_plugin(
        self,
        pack: dict[str, Any],
        tier: str,
        operator: str = "管理员",
        *,
        version: str = "",
        source_id: str = "local",
        sha256: str = "",
        locally_modified: bool = False,
    ) -> dict[str, Any]:
        pid = str(pack["id"]).strip()
        name = str(pack["name"]).strip()
        desc = str(pack.get("desc") or "").strip()
        ver = str(version or pack.get("version") or "1.0.0").strip()[:24]
        now = utc_now_iso()
        pack_txt = json.dumps(pack, ensure_ascii=False)
        with self._lock:
            conn = self._connect()
            try:
                exists = self._fetchone(conn, "SELECT id FROM cd_plugins WHERE id = ?", (pid,))
                if exists:
                    self._execute(
                        conn,
                        "UPDATE cd_plugins SET name = ?, description = ?, tier = ?, version = ?, source_id = ?, installed_sha256 = ?, locally_modified = ?, pack_json = ?, enabled = 1, updated_at = ? WHERE id = ?",
                        (name, desc, tier, ver, source_id, sha256, 1 if locally_modified else 0, pack_txt, now, pid),
                    )
                    verb = "热更新"
                else:
                    self._execute(
                        conn,
                        "INSERT INTO cd_plugins (id, name, description, tier, version, source_id, installed_sha256, locally_modified, pack_json, enabled, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
                        (pid, name, desc, tier, ver, source_id, sha256, 1 if locally_modified else 0, pack_txt, now),
                    )
                    verb = "热安装"
                summary = f"{verb}能力积木包「{name}」({pid} · v{ver} · {tier})"
                audit = self._insert_audit(conn, now, operator, "plugin:install", "POST /api/v1/plugins/install", [pid], summary)
                conn.commit()
                return {
                    "ok": True,
                    "plugin": {"id": pid, "name": name, "desc": desc, "tier": tier, "version": ver, "sourceId": source_id, "installedSha256": sha256, "locallyModified": locally_modified, "enabled": True, "updatedAt": now, "pack": pack},
                    "summary": summary, "audit": audit,
                }
            finally:
                self._close_if_needed(conn)

    def mark_plugin_locally_modified(self, plugin_id: str, modified: bool = True) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                n = self._execute(conn, "UPDATE cd_plugins SET locally_modified = ?, updated_at = ? WHERE id = ?", (1 if modified else 0, utc_now_iso(), plugin_id))
                conn.commit()
                return n > 0
            finally:
                self._close_if_needed(conn)

    def delete_plugin(self, plugin_id: str, operator: str = "管理员") -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                cur = self._fetchone(conn, "SELECT name FROM cd_plugins WHERE id = ?", (plugin_id,))
                if not cur:
                    return {"ok": False, "error": f"未找到已安装能力积木：{plugin_id}"}
                self._execute(conn, "DELETE FROM cd_plugins WHERE id = ?", (plugin_id,))
                summary = f"卸载能力积木包「{cur['name']}」({plugin_id})"
                audit = self._insert_audit(conn, now, operator, "plugin:uninstall", f"DELETE /api/v1/plugins/{plugin_id}", [plugin_id], summary)
                conn.commit()
                return {"ok": True, "deleted": plugin_id, "summary": summary, "audit": audit}
            finally:
                self._close_if_needed(conn)

    # ===== Versioned Visual / Style / Motion / SVG Assets (cd_assets) =====
    def list_assets(self, category: str = "") -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = self._fetchall(conn, "SELECT * FROM cd_assets WHERE category = ? ORDER BY updated_at DESC", (category,)) if category else self._fetchall(conn, "SELECT * FROM cd_assets ORDER BY updated_at DESC")
                return [
                    {"id": r["id"], "category": r["category"], "name": r["name"], "desc": r["description"], "version": r.get("version") or "1.0.0", "sourceId": r.get("source_id") or "local", "payload": json.loads(r["payload_json"] or "{}"), "updatedAt": r["updated_at"]}
                    for r in rows if r["category"] not in ("model_checks", "backend_code", "interface_off", "graph_layout")
                ]
            finally:
                self._close_if_needed(conn)

    def save_asset(self, asset_id: str, category: str, name: str, desc: str, payload: dict[str, Any], *, version: str = "1.0.0", source_id: str = "local") -> dict[str, Any]:
        aid = str(asset_id or "").strip()
        cat = str(category or "").strip()
        nm = str(name or "").strip()[:80]
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9_-]{2,48}$", aid):
            raise ValueError("资产 ID 需以字母开头，3–49 位字母/数字/下划线/连字符")
        if cat == "graph_layout" or cat not in {"look", "shape", "motion", "chart_svg", "table_preset", "text_snippet", "wire_actions", *EDITOR_ASSETS}:
            raise ValueError(f"不支持的资产分类：{cat}")
        if not nm:
            raise ValueError("资产名称不能为空")
        clean_payload = dict(payload or {})
        if cat == "motion_recipe" and (set(clean_payload) != {"kind", "feedback"} or
                not valid_feedback(clean_payload["kind"], clean_payload["feedback"])):
            raise ValueError("动效组合只接受匹配对象的阶段配置。")
        for k in ("css", "svg", "html"):
            if k in clean_payload and isinstance(clean_payload[k], str):
                clean_payload[k] = re.sub(r"<\s*/?\s*script[^>]*>", "", clean_payload[k], flags=re.IGNORECASE)
                clean_payload[k] = re.sub(r"<\s*/\s*style[^>]*>", "", clean_payload[k], flags=re.IGNORECASE)
        now = utc_now_iso()
        p_txt = json.dumps(clean_payload, ensure_ascii=False)
        with self._lock:
            conn = self._connect()
            try:
                if self._fetchone(conn, "SELECT id FROM cd_assets WHERE id = ?", (aid,)):
                    self._execute(conn, "UPDATE cd_assets SET category = ?, name = ?, description = ?, version = ?, source_id = ?, payload_json = ?, updated_at = ? WHERE id = ?", (cat, nm, str(desc or "")[:200], version, source_id, p_txt, now, aid))
                else:
                    self._execute(conn, "INSERT INTO cd_assets (id, category, name, description, version, source_id, payload_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (aid, cat, nm, str(desc or "")[:200], version, source_id, p_txt, now))
                conn.commit()
            finally:
                self._close_if_needed(conn)
        return {"id": aid, "category": cat, "name": nm, "desc": str(desc or "")[:200], "version": version, "sourceId": source_id, "payload": clean_payload, "updatedAt": now}

    def delete_asset(self, asset_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                n = self._execute(conn, "DELETE FROM cd_assets WHERE id = ? AND category NOT IN ('model_checks','backend_code','interface_off','graph_layout')", (asset_id,))
                conn.commit()
                return n > 0
            finally:
                self._close_if_needed(conn)

    # ===== Generic Connector Configs (arbitrary IDs, Masked Secrets) =====
    def get_connector_config_secret(self, conn_id: str, default_url: str = "") -> dict[str, Any]:
        cid = re.sub(r"[^a-zA-Z0-9_-]", "", str(conn_id or "").strip().lower())[:48]
        if not cid:
            raise ValueError("连接器 ID 不能为空")
        with self._lock:
            conn = self._connect()
            try:
                row = self._fetchone(conn, "SELECT * FROM cd_connector_configs WHERE id = ?", (cid,))
                if not row:
                    return {"id": cid, "mode": "offline_demo", "baseUrl": default_url, "appKey": "", "secretToken": "", "timeoutSeconds": 25, "extra": {}, "updatedAt": ""}
                return {"id": cid, "mode": row["mode"] or "offline_demo", "baseUrl": row["base_url"] or default_url, "appKey": row["app_key"] or "", "secretToken": row["secret_token"] or "", "timeoutSeconds": int(row["timeout_seconds"] or 25), "extra": json.loads(row["extra_json"] or "{}"), "updatedAt": row["updated_at"] or ""}
            finally:
                self._close_if_needed(conn)

    def get_connector_config_public(self, conn_id: str, default_url: str = "") -> dict[str, Any]:
        sec = self.get_connector_config_secret(conn_id, default_url=default_url)
        return {"id": sec["id"], "mode": sec["mode"], "baseUrl": sec["baseUrl"], "appKey": sec["appKey"], "secretMasked": mask_secret(sec["secretToken"]), "hasSecret": bool(sec["secretToken"]), "timeoutSeconds": sec["timeoutSeconds"], "extra": sec["extra"], "updatedAt": sec["updatedAt"]}

    def save_connector_config(self, conn_id: str, payload: dict[str, Any], default_url: str = "") -> dict[str, Any]:
        cid = re.sub(r"[^a-zA-Z0-9_-]", "", str(conn_id or "").strip().lower())[:48]
        cur = self.get_connector_config_secret(cid, default_url=default_url)
        mode = str(payload.get("mode") or cur["mode"]).strip()[:32]
        base_url = str(payload.get("baseUrl") if "baseUrl" in payload else cur["baseUrl"]).strip()
        app_key = str(payload.get("appKey") if "appKey" in payload else cur["appKey"]).strip()[:120]
        raw_secret = payload.get("secretToken") if "secretToken" in payload else (payload.get("appSecret") if "appSecret" in payload else payload.get("apiKey"))
        secret_token = "" if payload.get("clearSecret") else (str(raw_secret).strip() if raw_secret not in (None, "") else cur["secretToken"])
        try:
            timeout = max(5, min(300, int(payload.get("timeoutSeconds", cur["timeoutSeconds"]))))
        except (TypeError, ValueError):
            timeout = 25
        extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else cur["extra"]
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                if self._fetchone(conn, "SELECT id FROM cd_connector_configs WHERE id = ?", (cid,)):
                    self._execute(conn, "UPDATE cd_connector_configs SET mode = ?, base_url = ?, app_key = ?, secret_token = ?, timeout_seconds = ?, extra_json = ?, updated_at = ? WHERE id = ?", (mode, base_url, app_key, secret_token, timeout, json.dumps(extra, ensure_ascii=False), now, cid))
                else:
                    self._execute(conn, "INSERT INTO cd_connector_configs (id, mode, base_url, app_key, secret_token, timeout_seconds, extra_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (cid, mode, base_url, app_key, secret_token, timeout, json.dumps(extra, ensure_ascii=False), now))
                conn.commit()
            finally:
                self._close_if_needed(conn)
        return self.get_connector_config_public(cid, default_url=default_url)

    # ===== Programmable Universal Data Connector Adapters (cd_connector_adapters · Versioned!) =====
    _pinned = None
    _runner = False

    def as_runner(self):
        view = copy.copy(self)
        view._runner = True
        return view

    def connector_catalog(self):
        items = self.list_connector_adapters()
        if self._runner or self._pinned is not None:
            return [{k: rec[k] for k in ("id", "name", "adapterKind", "version")} for rec in items]
        return items

    _document_location = None

    def published_definition(self, adapter_id):
        return self._pinned[adapter_id]

    def pinned_connectors(self, definitions, location=None):
        # Isolate versioned definitions even when release and editor share one database.
        view = copy.copy(self)
        view._document_location = location
        view._pinned = {rec["id"]: dict(rec, history=[], secretMasked="",
                                      hasSecret=bool(rec.get("credentialEnv"))) for rec in definitions}
        return view

    def read_source_rows(self, fingerprint, *, with_status=False):
        with self._lock:
            conn = self._connect()
            try:
                if with_status:
                    from .datasets import read_info
                    conn.execute("BEGIN" if self.engine=="sqlite" else "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
                row = self._fetchone(conn, "SELECT * FROM cd_source_data WHERE fingerprint=?", (fingerprint,))
                rows, stamp = (json.loads(row["rows_json"]), row["updated_at"]) if row else ([], "")
                if with_status:
                    try:
                        return rows, stamp, read_info(self,conn,fingerprint,stamp)
                    finally:
                        conn.rollback()
                return rows, stamp
            finally:
                self._close_if_needed(conn)

    @staticmethod
    def _map_adapter_public(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": r["id"], "name": r["name"], "adapterKind": r["adapter_kind"], "version": r["version"],
            "sourceId": r.get("source_id") or "local", "endpointUrl": r.get("endpoint_url") or "",
            "authHeader": r.get("auth_header") or "Authorization", "secretMasked": mask_secret(r.get("secret_token") or ""),
            "hasSecret": bool(r.get("secret_token")), "targetNamespace": r.get("target_namespace") or "default_sync",
            "adapterCode": r.get("adapter_code") or "", "history": json.loads(r.get("history_json") or "[]"),
            "updatedAt": r.get("updated_at") or "",
        }

    def list_connector_adapters(self) -> list[dict[str, Any]]:
        if self._pinned is not None:
            return copy.deepcopy(list(self._pinned.values()))
        with self._lock:
            conn = self._connect()
            try:
                return [self._map_adapter_public(r) for r in self._fetchall(conn, "SELECT * FROM cd_connector_adapters ORDER BY updated_at DESC")]
            finally:
                self._close_if_needed(conn)

    def get_connector_adapter_secret(self, adapter_id: str) -> dict[str, Any] | None:
        if self._pinned is not None:
            item = self._pinned.get(adapter_id)
            if item is None:
                return None
            if self._document_location and item["adapterKind"] == "mapped":
                from .source_docs import local_mapping
                item = local_mapping(self._document_location, item)
            return dict(item, secretToken=os.getenv(item["credentialEnv"], "") if item.get("credentialEnv") else "")
        with self._lock:
            conn = self._connect()
            try:
                r = self._fetchone(conn, "SELECT * FROM cd_connector_adapters WHERE id = ?", (adapter_id,))
                if not r:
                    return None
                pub = self._map_adapter_public(r)
                pub["secretToken"] = r.get("secret_token") or ""
                return pub
            finally:
                self._close_if_needed(conn)

    def save_connector_adapter(self, adapter_id: str, payload: dict[str, Any], operator: str = "管理员") -> dict[str, Any]:
        if self._runner or self._pinned is not None:
            raise ValueError("请在搭建页管理接入器。")
        with self._lock:
            return self._save_connector_adapter(adapter_id, payload, operator)

    def _save_connector_adapter(self, adapter_id, payload, operator):
        aid = str(adapter_id or "").strip()
        if not re.match(r"^[a-z][a-z0-9_-]{2,48}$", aid):
            raise ValueError("接入器 ID 需以小写字母开头，3–49 位小写字母/数字/下划线/连字符")
        cur = self.get_connector_adapter_secret(aid)
        name = str(payload.get("name") or (cur["name"] if cur else aid)).strip()[:120]
        kind = str(payload.get("adapterKind") or (cur["adapterKind"] if cur else "rest_json")).strip()[:32]
        endpoint_url = str(payload.get("endpointUrl") if "endpointUrl" in payload else (cur["endpointUrl"] if cur else "")).strip()
        auth_header = str(payload.get("authHeader") or (cur["authHeader"] if cur else "Authorization")).strip()[:64]
        secret_token = "" if payload.get("clearSecret") else (str(payload["secretToken"]).strip() if payload.get("secretToken") not in (None, "") else (cur["secretToken"] if cur else ""))
        target_ns = re.sub(r"[^a-zA-Z0-9_-]", "_", str(payload.get("targetNamespace") or (cur["targetNamespace"] if cur else aid)))[:64]
        code = str(payload.get("adapterCode") if "adapterCode" in payload else (cur["adapterCode"] if cur else DEFAULT_ADAPTER_REST_CODE))
        source_id = str(payload.get("sourceId") or (cur["sourceId"] if cur else "local"))[:64]
        now = utc_now_iso()

        if "expectedVersion" in payload and payload["expectedVersion"] != (cur["version"] if cur else ""):
            raise ValueError("接入器已更新，请重新打开后再保存。")
        connectors.check_endpoint(endpoint_url, auth_header)
        if re.search(r"[\r\n]", secret_token):
            raise ValueError("认证值须为单行。")
        if cur and (endpoint_url, auth_header) != (cur["endpointUrl"], cur["authHeader"]) and not payload.get("secretToken"):
            secret_token = ""
        rows = None
        if cur and (kind == "mapped") != (cur["adapterKind"] == "mapped"):
            raise ValueError("请另建接入器，不能在字段映射和代码模式间覆盖。")
        if kind == "mapped":
            plan = connectors.validate(json.loads(code))
            code = json.dumps(plan, sort_keys=True, ensure_ascii=False)
            if payload.get("confirmed") is not True:
                raise ValueError("请先预览并确认保存。")
            if payload.get("importRows") is True:
                rows = connectors.parse(plan, payload.get("rawText"))
        spec = dict(id=aid, name=name, adapterKind=kind, endpointUrl=endpoint_url, authHeader=auth_header,
                    targetNamespace=target_ns, adapterCode=code, sourceId=source_id)
        history = list(cur["history"]) if cur else []
        supplied = str(payload.get("version") or "")
        if supplied and not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", supplied):
            raise ValueError("版本号需要采用 1.0.0 形式。")
        next_ver = supplied or "1.0.0"
        if cur:
            changed = any(cur[k] != value for k, value in spec.items())
            previous = cur["version"] if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", cur["version"]) else "0.0.0"
            newer = supplied and tuple(map(int, supplied.split("."))) > tuple(map(int, previous.split(".")))
            next_ver = supplied if newer else (bump_semver(cur["version"]) if changed else cur["version"])
            if next_ver != cur["version"]:
                history.insert(0, dict(connectors.definition(cur), savedAt=cur["updatedAt"] or now,
                                       note=str(payload.get("versionNote") or "配置快照")[:120]))
                history = history[:10]
        spec["version"] = next_ver

        with self._lock:
            conn = self._connect()
            try:
                if cur:
                    self._execute(
                        conn,
                        "UPDATE cd_connector_adapters SET name = ?, adapter_kind = ?, version = ?, source_id = ?, endpoint_url = ?, auth_header = ?, secret_token = ?, target_namespace = ?, adapter_code = ?, history_json = ?, updated_at = ? WHERE id = ?",
                        (name, kind, next_ver, source_id, endpoint_url, auth_header, secret_token, target_ns, code, json.dumps(history, ensure_ascii=False), now, aid),
                    )
                else:
                    self._execute(
                        conn,
                        "INSERT INTO cd_connector_adapters (id, name, adapter_kind, version, source_id, endpoint_url, auth_header, secret_token, target_namespace, adapter_code, history_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (aid, name, kind, next_ver, source_id, endpoint_url, auth_header, secret_token, target_ns, code, json.dumps(history, ensure_ascii=False), now),
                    )
                if rows is not None:
                    from .datasets import import_rows
                    import_rows(self,conn,spec,rows,operator)
                    self._insert_audit(conn, now, operator, "connector:import", f"connector:{aid}", [aid],
                                       f"导入 v{next_ver} 共 {len(rows)} 条")
                self._insert_audit(conn, now, operator, "connector:save", f"PUT /api/v1/connectors/{aid}", [aid], f"保存数据源接入器「{name}」v{next_ver}")
                conn.commit()
                return self._map_adapter_public(self._fetchone(conn, "SELECT * FROM cd_connector_adapters WHERE id = ?", (aid,)) or {})
            except Exception:
                conn.rollback()
                raise
            finally:
                self._close_if_needed(conn)

    def delete_connector_adapter(self, adapter_id: str) -> bool:
        if self._runner or self._pinned is not None:
            raise ValueError("请在搭建页管理接入器。")
        with self._lock:
            conn = self._connect()
            try:
                n = self._execute(conn, "DELETE FROM cd_connector_adapters WHERE id = ?", (adapter_id,))
                conn.commit()
                return n > 0
            finally:
                self._close_if_needed(conn)

    # ===== Tier-3 Service Bridge Endpoints (cd_service_endpoints · Empty by default in Pure Core) =====
    def _map_service_public(self, r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": r["id"], "name": r["name"], "workbench": r.get("workbench") or "custom",
            "mode": r.get("mode") or "fallback_demo", "baseUrl": r.get("base_url") or "",
            "healthPath": r.get("health_path") or "/api/health", "authType": r.get("auth_type") or "none",
            "authHeader": r.get("auth_header") or "Authorization", "secretMasked": mask_secret(r.get("secret_token") or ""),
            "hasSecret": bool(r.get("secret_token")), "timeoutSeconds": int(r.get("timeout_seconds") or 25),
            "allowFallback": bool(r.get("allow_fallback", 1)), "updatedAt": r.get("updated_at") or "",
        }

    def list_service_endpoints_public(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                return [self._map_service_public(r) for r in self._fetchall(conn, "SELECT * FROM cd_service_endpoints ORDER BY id ASC")]
            finally:
                self._close_if_needed(conn)

    def get_service_endpoint_secret(self, service_id: str) -> dict[str, Any] | None:
        sid = str(service_id or "").strip()
        if not sid:
            return None
        with self._lock:
            conn = self._connect()
            try:
                r = self._fetchone(conn, "SELECT * FROM cd_service_endpoints WHERE id = ?", (sid,))
                if not r:
                    return None
                pub = self._map_service_public(r)
                pub["secretToken"] = r.get("secret_token") or ""
                return pub
            finally:
                self._close_if_needed(conn)

    def save_service_endpoint(self, service_id: str, payload: dict[str, Any], operator: str = "管理员") -> dict[str, Any]:
        sid = str(service_id or "").strip()
        if not re.match(r"^[a-z][a-z0-9_-]{2,48}$", sid):
            raise ValueError("服务端点 ID 需以小写字母开头，3–49 位小写字母/数字/下划线/连字符")
        cur = self.get_service_endpoint_secret(sid) or {}
        name = str(payload.get("name") or cur.get("name") or sid).strip()[:120]
        workbench = str(payload.get("workbench") or cur.get("workbench") or "custom").strip()[:32]
        mode = str(payload.get("mode") or cur.get("mode") or "fallback_demo").strip()
        if mode not in {"fallback_demo", "live_http"}:
            mode = "fallback_demo"
        base_url = str(payload.get("baseUrl") if "baseUrl" in payload else cur.get("baseUrl", "")).strip().rstrip("/")
        if base_url and not base_url.startswith(("http://", "https://")):
            raise ValueError("服务地址必须以 http:// 或 https:// 开头")
        health_path = str(payload.get("healthPath") if "healthPath" in payload else cur.get("healthPath", "/api/health")).strip() or "/api/health"
        if not health_path.startswith("/") or ".." in health_path or "://" in health_path:
            raise ValueError("健康检查路径不合法")
        auth_type = str(payload.get("authType") or cur.get("authType") or "none").strip()
        if auth_type not in {"none", "bearer", "header", "cookie"}:
            auth_type = "none"
        auth_header = str(payload.get("authHeader") or cur.get("authHeader") or "Authorization").strip()[:64]
        secret_token = "" if payload.get("clearSecret") else (str(payload["secretToken"]).strip() if payload.get("secretToken") not in (None, "") else cur.get("secretToken", ""))
        timeout = max(3, min(120, int(payload.get("timeoutSeconds", cur.get("timeoutSeconds", 25)) or 25)))
        allow_fallback = 1 if bool(payload.get("allowFallback", cur.get("allowFallback", True))) else 0
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                if self._fetchone(conn, "SELECT id FROM cd_service_endpoints WHERE id = ?", (sid,)):
                    self._execute(conn, "UPDATE cd_service_endpoints SET name = ?, workbench = ?, mode = ?, base_url = ?, health_path = ?, auth_type = ?, auth_header = ?, secret_token = ?, timeout_seconds = ?, allow_fallback = ?, updated_at = ? WHERE id = ?", (name, workbench, mode, base_url, health_path, auth_type, auth_header, secret_token, timeout, allow_fallback, now, sid))
                else:
                    self._execute(conn, "INSERT INTO cd_service_endpoints (id, name, workbench, mode, base_url, health_path, auth_type, auth_header, secret_token, timeout_seconds, allow_fallback, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (sid, name, workbench, mode, base_url, health_path, auth_type, auth_header, secret_token, timeout, allow_fallback, now))
                self._insert_audit(conn, now, operator, "service:endpoint.save", f"PUT /api/v1/services/{sid}", [sid], f"保存桥接端点 {sid} ({mode})")
                conn.commit()
                return self._map_service_public(self._fetchone(conn, "SELECT * FROM cd_service_endpoints WHERE id = ?", (sid,)) or {})
            finally:
                self._close_if_needed(conn)

    def test_service_endpoint(self, service_id: str) -> dict[str, Any]:
        ep = self.get_service_endpoint_secret(service_id)
        if not ep:
            return {"ok": False, "error": f"未找到服务端点：{service_id}"}
        if ep["mode"] == "fallback_demo":
            return {"ok": True, "mode": "fallback_demo", "message": f"「{ep['name']}」当前为本地仿真降级模式（零外部依赖即可体验）"}
        base_url = ep["baseUrl"].rstrip("/")
        if not base_url:
            return {"ok": False, "error": "实连模式必须填写外部服务 Base URL"}
        target_url = base_url + ep["healthPath"]
        headers = {"Accept": "application/json"}
        if ep["authType"] == "bearer" and ep["secretToken"]:
            headers["Authorization"] = f"Bearer {ep['secretToken']}"
        elif ep["authType"] == "header" and ep["secretToken"]:
            headers[ep["authHeader"]] = ep["secretToken"]
        elif ep["authType"] == "cookie" and ep["secretToken"]:
            headers["Cookie"] = ep["secretToken"]
        try:
            req = urllib.request.Request(target_url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=min(10, ep["timeoutSeconds"])) as resp:
                return {"ok": True, "mode": "live_http", "status": resp.status, "message": f"外部服务 {target_url} 连通正常 (HTTP {resp.status})"}
        except Exception as exc:
            return {"ok": False, "mode": "live_http", "error": f"无法连通 {target_url}：{exc}"}

    # ===== Registry Sources (cd_registry_sources · GitHub / HTTP / Local) =====
    def _map_registry_public(self, r: dict[str, Any]) -> dict[str, Any]:
        cached = json.loads(r.get("cached_manifest_json") or "{}")
        items = cached.get("items") if isinstance(cached.get("items"), list) else []
        return {
            "id": r["id"], "name": r["name"], "kind": r["kind"], "url": r["url"],
            "tokenMasked": mask_secret(r.get("auth_token") or ""), "hasToken": bool(r.get("auth_token")),
            "enabled": bool(r.get("enabled", 1)), "lastSyncAt": r.get("last_sync_at") or "",
            "itemCount": len(items), "manifestVersion": cached.get("registryVersion") or "",
            "updatedAt": r.get("updated_at") or "",
        }

    def list_registry_sources(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                return [self._map_registry_public(r) for r in self._fetchall(conn, "SELECT * FROM cd_registry_sources ORDER BY id ASC")]
            finally:
                self._close_if_needed(conn)

    def get_registry_source_secret(self, source_id: str) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                r = self._fetchone(conn, "SELECT * FROM cd_registry_sources WHERE id = ?", (source_id,))
                if not r:
                    return None
                pub = self._map_registry_public(r)
                pub["authToken"] = r.get("auth_token") or ""
                pub["cachedManifest"] = json.loads(r.get("cached_manifest_json") or "{}")
                return pub
            finally:
                self._close_if_needed(conn)

    def save_registry_source(self, source_id: str, payload: dict[str, Any], operator: str = "管理员") -> dict[str, Any]:
        sid = str(source_id or "").strip()
        if not re.match(r"^[a-z][a-z0-9_-]{2,48}$", sid):
            raise ValueError("源 ID 需以小写字母开头，3–49 位小写字母/数字/下划线/连字符")
        cur = self.get_registry_source_secret(sid)
        name = str(payload.get("name") or (cur["name"] if cur else sid)).strip()[:120]
        kind = str(payload.get("kind") or (cur["kind"] if cur else "github_raw")).strip()
        if kind not in {"builtin_core", "github_raw", "http_json", "local_dir"}:
            raise ValueError(f"不支持的源类型：{kind}")
        url = str(payload.get("url") if "url" in payload else (cur["url"] if cur else "")).strip()
        if not url:
            raise ValueError("源地址 URL 或本地清单路径不能为空")
        auth_token = "" if payload.get("clearToken") else (str(payload["authToken"]).strip() if payload.get("authToken") not in (None, "") else (cur["authToken"] if cur else ""))
        enabled = 1 if bool(payload.get("enabled", cur["enabled"] if cur else True)) else 0
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                if cur:
                    self._execute(conn, "UPDATE cd_registry_sources SET name = ?, kind = ?, url = ?, auth_token = ?, enabled = ?, updated_at = ? WHERE id = ?", (name, kind, url, auth_token, enabled, now, sid))
                else:
                    self._execute(conn, "INSERT INTO cd_registry_sources (id, name, kind, url, auth_token, enabled, last_sync_at, cached_manifest_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, '', '{}', ?)", (sid, name, kind, url, auth_token, enabled, now))
                self._insert_audit(conn, now, operator, "registry:save", f"PUT /api/v1/registries/{sid}", [sid], f"保存扩展源「{name}」({kind})")
                conn.commit()
                return self._map_registry_public(self._fetchone(conn, "SELECT * FROM cd_registry_sources WHERE id = ?", (sid,)) or {})
            finally:
                self._close_if_needed(conn)

    def update_registry_cache(self, source_id: str, manifest: dict[str, Any]) -> None:
        now = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                self._execute(conn, "UPDATE cd_registry_sources SET last_sync_at = ?, cached_manifest_json = ?, updated_at = ? WHERE id = ?", (now, json.dumps(manifest, ensure_ascii=False), now, source_id))
                conn.commit()
            finally:
                self._close_if_needed(conn)

    def delete_registry_source(self, source_id: str) -> bool:
        if source_id == "src_core_official":
            raise ValueError("内置核心通用源不可删除")
        with self._lock:
            conn = self._connect()
            try:
                n = self._execute(conn, "DELETE FROM cd_registry_sources WHERE id = ?", (source_id,))
                conn.commit()
                return n > 0
            finally:
                self._close_if_needed(conn)
