"""
CanvasDesk HTTP API Router & Dual Runtime Server
------------------------------------------------
- Shares one pure HTTP dispatcher (`CanvasDeskAPI`) across BOTH:
  1) Zero-install Python stdlib `ThreadingHTTPServer` (runs anywhere with Python 3.10+)
  2) FastAPI / Uvicorn ASGI app (`create_fastapi_app`) when installed for production.
"""

from __future__ import annotations

import json
import math
import re
import secrets
import mimetypes
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .ai_gateway import run_ai_assist, test_ai_connection, same_origin
from .pack_services import read_docx_text
from .capabilities import extract_structured_entity
from .db import ROOT_DIR, CanvasStore
from .plugins import (
    backend_plugins_allowed,
    execute_connector_adapter,
    execute_plugin_action,
    execute_service_bridge_action,
    load_example_bundles,
    load_example_plugin_packs,
    validate_connector_adapter_code,
    validate_plugin_pack,
    validate_plugin_python_code,
)
from .registry import (
    enable_local_pack,
    install_registry_item,
    is_private_pack,
    list_all_registry_catalog,
    normalize_registry_url,
    sync_registry_source,
)

PROTOTYPES_DIR = ROOT_DIR / "prototypes"
DOCS_DIR = ROOT_DIR / "docs"

WRITE_ACTION_CATALOG = [
    {
        "id": "write:projects.create",
        "label": "新增项目记录（自动生成表单抽屉）",
        "endpoint": "POST /api/v1/actions/write:projects.create",
        "dataSourceId": "ds_projects",
        "mode": "create",
        "risk": "normal",
    },
    {
        "id": "write:projects.update",
        "label": "编辑当前项目记录（带乐观锁 _version）",
        "endpoint": "POST /api/v1/actions/write:projects.update",
        "dataSourceId": "ds_projects",
        "mode": "update",
        "risk": "normal",
    },
    {
        "id": "write:projects.batch_status",
        "label": "批量更新已选记录状态",
        "endpoint": "POST /api/v1/actions/write:projects.batch_status",
        "dataSourceId": "ds_projects",
        "mode": "batch",
        "risk": "medium",
    },
    {
        "id": "write:projects.delete",
        "label": "删除已勾选记录（高危二次确认）",
        "endpoint": "POST /api/v1/actions/write:projects.delete",
        "dataSourceId": "ds_projects",
        "mode": "delete",
        "risk": "high",
    },
]


def _json_response(status: int, payload: Any) -> tuple[int, str, bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return status, "application/json; charset=utf-8", body


class CanvasDeskAPI:
    """Framework-agnostic API & static asset dispatcher for CanvasDesk."""

    def __init__(self, store: CanvasStore) -> None:
        self.store = store

    def handle(
        self,
        method: str,
        raw_path: str,
        body_bytes: bytes = b"",
    ) -> tuple[int, str, bytes]:
        parsed = urlparse(raw_path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        m = method.upper()

        if m == "OPTIONS":
            return 204, "text/plain; charset=utf-8", b""

        data: dict[str, Any] = {}
        if body_bytes and m in {"POST", "PUT", "PATCH"}:
            try:
                loaded = json.loads(body_bytes.decode("utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except json.JSONDecodeError as exc:
                return _json_response(400, {"ok": False, "error": f"非法 JSON 请求体：{exc}"})

        # ===== 1. Health =====
        if path == "/api/v1/health" and m == "GET":
            ai_pub = self.store.get_ai_config_public()
            return _json_response(
                200,
                {
                    "ok": True,
                    "service": "CanvasDesk Core Gateway",
                    "serverTimeMs": int(time.time()*1000),
                    "version": "2.0.0",
                    "mode": "live",
                    "dbEngine": self.store.engine,
                    "dbTarget": self.store.db_display,
                    "aiConfigured": ai_pub["configured"],
                },
            )

        # ===== 2. DataSources =====
        if path == "/api/v1/datasources" and m == "GET":
            return _json_response(200, {"ok": True, "engine": self.store.engine, "datasources": self.store.list_datasources()})

        if path == "/api/v1/datasources/inspect" and m == "GET":
            return _json_response(
                200,
                {
                    "ok": True,
                    "engine": self.store.engine,
                    "dbTarget": self.store.db_display,
                    "objects": self.store.inspect_tables_and_views(),
                },
            )

        if path == "/api/v1/datasources/test-connection" and m == "POST":
            res = self.store.test_connection(
                kind=str(data.get("kind") or "database"),
                target=str(data.get("target") or ""),
                headers=data.get("headers") if isinstance(data.get("headers"), dict) else None,
                data_path=str(data.get("dataPath") or ""),
            )
            return _json_response(200 if res.get("ok") else 400, res)

        if path == "/api/v1/datasources" and m == "POST":
            try:
                ds_res = self.store.register_datasource(
                    ds_id=str(data.get("id") or ""),
                    name=str(data.get("name") or ""),
                    kind=str(data.get("kind") or ""),
                    config=data.get("config") if isinstance(data.get("config"), dict) else {},
                )
                return _json_response(200, {"ok": True, "datasource": ds_res})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        if path.startswith("/api/v1/datasources/") and path.endswith("/query") and m in {"POST", "GET"}:
            ds_id = path[len("/api/v1/datasources/") : -len("/query")].strip("/")
            try:
                res = self.store.query_datasource(ds_id)
                return _json_response(200, {"ok": True, **res})
            except KeyError as exc:
                return _json_response(404, {"ok": False, "error": str(exc)})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        if path.startswith("/api/v1/datasources/") and m == "DELETE":
            ds_id = path[len("/api/v1/datasources/") :].strip("/")
            try:
                deleted = self.store.delete_datasource(ds_id)
                if not deleted:
                    return _json_response(404, {"ok": False, "error": f"未找到自定义数据源：{ds_id}"})
                return _json_response(200, {"ok": True, "deleted": ds_id})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        # ===== 3. Transactional Write Actions =====
        if path == "/api/v1/actions" and m == "GET":
            return _json_response(200, {"ok": True, "actions": WRITE_ACTION_CATALOG})

        if path.startswith("/api/v1/actions/") and m == "POST":
            action_id = path[len("/api/v1/actions/") :].strip("/")
            payload = data.get("payload") if isinstance(data.get("payload"), dict) else data
            selected_ids = data.get("selectedIds") if isinstance(data.get("selectedIds"), list) else []
            operator = str(data.get("operator") or "管理员")[:48]
            res = self.store.execute_write_action(action_id, payload, selected_ids, operator)
            return _json_response(200 if res.get("ok") else 400, res)

        # ===== 4. Pages & Snapshots =====
        if path == "/api/v1/pages" and m == "GET":
            return _json_response(200, {"ok": True, **self.store.list_pages()})

        if path.startswith("/api/v1/pages/") and m in {"PUT", "POST"}:
            page_id = path[len("/api/v1/pages/") :].strip("/")
            schema = data.get("schema") if isinstance(data.get("schema"), dict) else data
            note = str(data.get("note") or "")
            try:
                res = self.store.save_page(page_id, schema, note, data.get("expectedVersion"))
                return _json_response(200, res)
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        # ===== 5. Audit Logs =====
        if path == "/api/v1/audit" and m == "GET":
            lim = int((query.get("limit") or ["80"])[0]) if (query.get("limit") or ["80"])[0].isdigit() else 80
            return _json_response(200, {"ok": True, "logs": self.store.list_audit_logs(lim)})

        if path == "/api/v1/audit" and m == "DELETE":
            self.store.clear_audit_logs()
            return _json_response(200, {"ok": True})

        # ===== 6. AI Gateway Config & Assist =====
        if path == "/api/v1/ai/config" and m == "GET":
            return _json_response(200, {"ok": True, "config": self.store.get_ai_config_public()})

        if path == "/api/v1/ai/config" and m in {"PUT", "POST"}:
            try:
                cfg = self.store.save_ai_config(data)
                return _json_response(200, {"ok": True, "config": cfg})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        if path == "/api/v1/ai/test" and m == "POST":
            saved = self.store.get_ai_config_secret()
            base = str(data.get("baseUrl") or saved["baseUrl"]).strip()
            existing = saved["apiKey"] if same_origin(base,saved["baseUrl"]) else ""
            effective = {
                "baseUrl": base,
                "apiKey": str(data.get("apiKey") or existing).strip(),
                "model": str(data.get("model") or saved["model"]).strip(),
            }
            res = test_ai_connection(effective)
            return _json_response(200 if res.get("ok") else 400, res)

        if path == "/api/v1/ai/assist" and m == "POST":
            saved = self.store.get_ai_config_secret()
            res = run_ai_assist(
                cfg=saved,
                task=str(data.get("task") or ""),
                prompt=str(data.get("prompt") or ""),
                context=data.get("context") if isinstance(data.get("context"), dict) else {},
            )
            return _json_response(200 if res.get("ok") else 400, res)

        # ===== 6b. Generic Core Capability Engines (AI Extract & Workflow) =====
        if path == "/api/v1/capabilities/docx-text" and m == "POST":
            res = read_docx_text(str(data.get("base64") or ""))
            return _json_response(200 if res["ok"] else 400, res)

        if path == "/api/v1/capabilities/reviews" and m in {"GET", "POST"}:
            block = data.get("block") if m == "POST" else query.get("block", [""])[0]
            if not isinstance(block, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", block):
                return _json_response(400, {"error": "请选择记录所在积木。"})
            if m == "GET":
                history = [item for item in self.store.list_ext_records("document_reviews")
                           if item["payload"].get("block") == block]
                return _json_response(200, {"ok": True, "history": history[:30]})
            fields, extracted = data.get("fields"), data.get("extracted")
            allowed = {"name", "org", "budget", "actual", "metric", "cycle", "grade", "category", "team", "status", "dueDate"}
            if (data.get("confirmed") is not True or not fields or not extracted or
                    any(not isinstance(obj, dict) or set(obj) - allowed or
                        any(type(v) not in (str, float, int) or len(str(v)) > 250 or
                            (isinstance(v, float) and not math.isfinite(v)) for v in obj.values())
                        for obj in (fields, extracted)) or data.get("mode") not in ("ai", "rule_engine") or
                    not isinstance(data.get("formula"), str) or not 1 <= len(data["formula"].strip()) <= 240 or
                    type(data.get("result")) not in (float, int) or len(str(data["result"])) > 250 or
                    not math.isfinite(data["result"])):
                return _json_response(400, {"error": "请复核提取字段与公式结果后再保存。"})
            record = {key: data[key] for key in ("block", "extracted", "fields", "mode", "formula", "result")}
            saved = self.store.upsert_ext_record(namespace="document_reviews", record_id=secrets.token_hex(12),
                title=str(fields.get("name") or "文档复核"), category=data["mode"], status="已复核", payload=record)
            return _json_response(200, {"ok": True, "record": saved})

        if path == "/api/v1/capabilities/extract" and m == "POST":
            saved = self.store.get_ai_config_secret()
            res = extract_structured_entity(
                raw_text=str(data.get("text") or ""),
                ai_cfg=saved,
                prompt_hint=str(data.get("promptHint") or ""),
                prefer_ai=data.get("preferAi") is True,
            )
            return _json_response(200 if res.get("ok") else 400, res)

        if path == "/api/v1/capabilities/workflow/transition" and m == "POST":
            res = self.store.execute_workflow_transition(
                entity_id=str(data.get("entityId") or ""),
                block_id=str(data.get("blockId") or ""),
                workflow_name=str(data.get("workflowName") or ""),
                from_stage=str(data.get("fromStage") or ""),
                to_stage=str(data.get("toStage") or ""),
                required_checklist=data.get("requiredChecklist") if isinstance(data.get("requiredChecklist"), list) else [],
                checked_items=data.get("checkedItems") if isinstance(data.get("checkedItems"), list) else [],
                is_rollback=bool(data.get("isRollback", False)),
                expected_version=data.get("expectedVersion"),
                note=str(data.get("note") or ""),
                operator=str(data.get("operator") or "管理员")[:48],
            )
            return _json_response(200 if res.get("ok") else 400, res)

        if path == "/api/v1/capabilities/workflow/history" and m == "GET":
            entity_id = (query.get("entityId") or [""])[0]
            block_id = (query.get("blockId") or [""])[0]
            return _json_response(
                200,
                {"ok": True, "history": self.store.list_workflow_history(entity_id=entity_id, block_id=block_id)},
            )

        # ===== 6c. Hot-Loadable Capability Plugins (.cdblock.json) =====
        if path == "/api/v1/plugins" and m == "GET":
            reg_cat = list_all_registry_catalog(self.store)
            return _json_response(
                200,
                {
                    "ok": True,
                    "allowBackendPlugins": backend_plugins_allowed(),
                    "plugins": self.store.list_plugins(),
                    "examples": load_example_plugin_packs(),
                    "bundles": load_example_bundles(),
                    "services": self.store.list_service_endpoints_public(),
                    "connectors": self.store.connector_catalog(),
                    "registries": reg_cat["sources"],
                    "registryItems": reg_cat["items"],
                },
            )

        if path == "/api/v1/plugins/validate" and m == "POST":
            pack = data.get("pack") if isinstance(data.get("pack"), dict) else data
            res = validate_plugin_pack(pack, check_env_policy=True)
            return _json_response(200 if res.get("ok") else 400, res)

        if path == "/api/v1/plugins/install" and m == "POST":
            pack = data.get("pack") if isinstance(data.get("pack"), dict) else data
            operator = str(data.get("operator") or "管理员")[:48]
            locally_modified = bool(data.get("locallyModified", False))
            source_id = str(data.get("sourceId") or "local")
            val = validate_plugin_pack(pack, check_env_policy=True)
            if not val.get("ok"):
                return _json_response(400, {"ok": False, "error": "；".join(val.get("errors") or ["校验未通过"]), **val})
            res = self.store.install_plugin(
                pack,
                tier=val["tier"],
                operator=operator,
                source_id=source_id,
                locally_modified=locally_modified,
            )
            return _json_response(200, res)

        if path == "/api/v1/plugins/install-example" and m == "POST":
            ex_id = str(data.get("id") or "").strip()
            operator = str(data.get("operator") or "管理员")[:48]
            examples = load_example_plugin_packs()
            hit = next((p for p in examples if p.get("id") == ex_id), None)
            if not hit:
                return _json_response(404, {"ok": False, "error": f"未找到核心通用样板包：{ex_id}"})
            val = validate_plugin_pack(hit, check_env_policy=True)
            if not val.get("ok"):
                return _json_response(400, {"ok": False, "error": "；".join(val.get("errors") or ["校验未通过"]), **val})
            res = self.store.install_plugin(hit, tier=val["tier"], operator=operator, source_id="src_core_official")
            return _json_response(200, res)

        if path == "/api/v1/plugins/batch-install" and m == "POST":
            operator = str(data.get("operator") or "管理员")[:48]
            svc_overrides = data.get("serviceOverrides")
            if isinstance(svc_overrides, dict):
                for sid, scfg in svc_overrides.items():
                    if isinstance(scfg, dict):
                        try:
                            self.store.save_service_endpoint(str(sid), scfg, operator=operator)
                        except Exception:
                            pass

            examples_by_id = {p["id"]: p for p in load_example_plugin_packs() if isinstance(p, dict) and p.get("id")}
            candidate_packs: list[dict[str, Any]] = []
            seen_ids: set[str] = set()

            def _enqueue(p_obj: Any) -> None:
                if isinstance(p_obj, dict) and p_obj.get("id"):
                    pid = str(p_obj["id"])
                    if pid not in seen_ids:
                        seen_ids.add(pid)
                        candidate_packs.append(p_obj)

            for ex_id in (data.get("ids") if isinstance(data.get("ids"), list) else []):
                if str(ex_id) in examples_by_id:
                    _enqueue(examples_by_id[str(ex_id)])
            bundle = data.get("bundle")
            if isinstance(bundle, dict):
                for pid in (bundle.get("packIds") if isinstance(bundle.get("packIds"), list) else []):
                    if str(pid) in examples_by_id:
                        _enqueue(examples_by_id[str(pid)])
                for p_obj in (bundle.get("packs") if isinstance(bundle.get("packs"), list) else []):
                    _enqueue(p_obj)
            for p_obj in (data.get("packs") if isinstance(data.get("packs"), list) else []):
                _enqueue(p_obj)

            if not candidate_packs:
                return _json_response(400, {"ok": False, "error": "批量导入列表为空，请至少勾选 1 个能力积木包"})

            installed: list[dict[str, Any]] = []
            failed: list[dict[str, Any]] = []
            audits: list[dict[str, Any]] = []
            for pk in candidate_packs:
                val = validate_plugin_pack(pk, check_env_policy=True)
                if not val.get("ok"):
                    failed.append({"id": pk.get("id"), "name": pk.get("name"), "errors": val.get("errors", [])})
                    continue
                res = self.store.install_plugin(pk, tier=val["tier"], operator=operator)
                installed.append(res["plugin"])
                if res.get("audit"):
                    audits.append(res["audit"])

            ok = len(installed) > 0 and len(failed) == 0
            return _json_response(
                200 if len(installed) > 0 else 400,
                {
                    "ok": ok,
                    "installedCount": len(installed),
                    "failedCount": len(failed),
                    "installed": installed,
                    "failed": failed,
                    "audits": audits,
                    "plugins": self.store.list_plugins(),
                    "services": self.store.list_service_endpoints_public(),
                },
            )

        if path.startswith("/api/v1/plugins/") and path.endswith("/mark-modified") and m == "POST":
            plugin_id = path[len("/api/v1/plugins/") : -len("/mark-modified")].strip("/")
            modified = bool(data.get("locallyModified", True))
            ok = self.store.mark_plugin_locally_modified(plugin_id, modified=modified)
            return _json_response(200 if ok else 404, {"ok": ok, "pluginId": plugin_id, "locallyModified": modified})

        if path.startswith("/api/v1/plugins/") and "/actions/" in path and m == "POST":
            tail = path[len("/api/v1/plugins/") :]
            parts = tail.split("/actions/", 1)
            if len(parts) == 2:
                plugin_id = parts[0].strip("/")
                action_id = parts[1].strip("/")
                rec = self.store.get_plugin(plugin_id)
                if not rec or not rec.get("enabled"):
                    return _json_response(404, {"ok": False, "error": f"未找到已启用的能力积木：{plugin_id}"})
                if plugin_id+"/"+action_id in self.store.disabled_actions():
                    return _json_response(403, {"ok": False, "error": "管理员已停用此接口。"})
                if "expectedContract" in data:
                    from .action_contracts import resolve, BindingError
                    try:
                        resolve(self.store, dict(action=plugin_id+"/"+action_id,contract=data["expectedContract"]),rec)
                    except BindingError as exc:
                        return _json_response(409, {"ok": False, "error": str(exc)})
                backend_cfg = rec.get("pack", {}).get("backend") or {}
                actions = backend_cfg.get("actions") or []
                hit = next((a for a in actions if a.get("id") == action_id), None)
                if not hit:
                    return _json_response(404, {"ok": False, "error": f"积木 {plugin_id} 未注册后端动作：{action_id}"})
                payload = data.get("payload") if isinstance(data.get("payload"), dict) else data
                operator = str(data.get("operator") or "管理员")[:48]
                if hit.get("confirm") and data.get("confirmed") is not True:
                    return _json_response(400, {"ok": False, "error": "操作需要人工确认。"})
                private = is_private_pack(self.store, rec)
                if rec["sourceId"].startswith("src_private_") and not private:
                    return _json_response(409, {"ok": False, "error": "请挂载匹配的本机附属库并确认启用。"})
                if private:
                    private = (getattr(self.store, "side_libraries", None) or {}).get(rec["sourceId"]) or True
                if private and not hit.get("localOnly") and backend_cfg.get("kind") == "service_bridge":
                    endpoint = self.store.get_service_endpoint_secret(backend_cfg["serviceRef"]) or {}
                    if endpoint.get("mode") == "live_http" and data.get("externalConfirmed") is not True:
                        return _json_response(400, {"ok": False, "error": "外发前请确认项目服务地址。"})

                if str(backend_cfg.get("kind") or "").lower() == "service_bridge":
                    res = execute_service_bridge_action(
                        backend_cfg=backend_cfg,
                        private=private,
                        action=hit,
                        payload=payload,
                        store=self.store,
                        operator=operator,
                    )
                else:
                    res = execute_plugin_action(code=str(hit.get("code") or ""), payload=payload, store=self.store, operator=operator, private=private)
                return _json_response(200 if res.get("ok") else 400, res)

        if path.startswith("/api/v1/plugins/") and m == "DELETE":
            plugin_id = path[len("/api/v1/plugins/") :].strip("/")
            operator = str((query.get("operator") or ["管理员"])[0])[:48]
            res = self.store.delete_plugin(plugin_id, operator=operator)
            return _json_response(200 if res.get("ok") else 404, res)

        # ===== 6c-2. Registry Sources (GitHub / HTTP / Local Live Updates) =====
        if path == "/api/v1/library/enable" and m == "POST":
            try:
                res = enable_local_pack(self.store, data.get("id"), data.get("sha256"))
                return _json_response(200 if res.get("ok") else 400, res)
            except (ValueError, OSError) as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        if path == "/api/v1/registries" and m == "GET":
            return _json_response(200, {"ok": True, **list_all_registry_catalog(self.store)})

        if path.startswith("/api/v1/registries/") and path.endswith("/sync") and m == "POST":
            sid = path[len("/api/v1/registries/") : -len("/sync")].strip("/")
            res = sync_registry_source(self.store, sid)
            return _json_response(200 if res.get("ok") else 400, res)

        if path.startswith("/api/v1/registries/") and path.endswith("/install") and m == "POST":
            sid = path[len("/api/v1/registries/") : -len("/install")].strip("/")
            item_id = str(data.get("itemId") or "").strip()
            force = bool(data.get("force", False))
            operator = str(data.get("operator") or "管理员")[:48]
            res = install_registry_item(self.store, sid, item_id, force=force, operator=operator)
            status_code = 200 if res.get("ok") else (409 if res.get("conflict") else 400)
            return _json_response(status_code, res)

        if path.startswith("/api/v1/registries/") and m == "PUT":
            sid = path[len("/api/v1/registries/") :].strip("/")
            operator = str(data.get("operator") or "管理员")[:48]
            try:
                payload_copy = dict(data)
                if "url" in payload_copy:
                    payload_copy["url"] = normalize_registry_url(
                        str(payload_copy.get("url") or ""),
                        str(payload_copy.get("kind") or "github_raw"),
                    )
                saved = self.store.save_registry_source(sid, payload_copy, operator=operator)
                sync_res = sync_registry_source(self.store, sid) if data.get("autoSync") else None
                return _json_response(200, {"ok": True, "source": saved, "sync": sync_res})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        if path.startswith("/api/v1/registries/") and m == "DELETE":
            sid = path[len("/api/v1/registries/") :].strip("/")
            try:
                ok = self.store.delete_registry_source(sid)
                return _json_response(200 if ok else 404, {"ok": ok, "deleted": sid} if ok else {"ok": False, "error": f"未找到源：{sid}"})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        # ===== 6c-3. Programmable Universal Data Connector Adapters (/api/v1/connectors) =====
        if path == "/api/v1/connectors" and m == "GET":
            return _json_response(200, {"ok": True, "connectors": self.store.connector_catalog()})

        if path == "/api/v1/connectors/preview" and m == "POST":
            from . import connectors
            try:
                return _json_response(200, connectors.preview(self.store, data))
            except ValueError as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        if path.startswith("/api/v1/connectors/") and path.endswith("/run") and m == "POST":
            aid = path[len("/api/v1/connectors/") : -len("/run")].strip("/")
            mode = str(data.get("mode") or "preview")
            overrides = data.get("overrides") if isinstance(data.get("overrides"), dict) else None
            operator = str(data.get("operator") or "管理员")[:48]
            res = execute_connector_adapter(self.store, aid, mode=mode, runtime_overrides=overrides, operator=operator)
            return _json_response(200 if res.get("ok") else 400, res)

        if path.startswith("/api/v1/connectors/") and m == "PUT":
            aid = path[len("/api/v1/connectors/") :].strip("/")
            operator = str(data.get("operator") or "管理员")[:48]
            if "adapterCode" in data and data.get("adapterKind") != "mapped":
                errs = validate_connector_adapter_code(str(data.get("adapterCode") or ""))
                if errs:
                    return _json_response(400, {"ok": False, "error": "数据源适配器 AST 门禁拦截：" + "；".join(errs[:3]), "errors": errs})
            try:
                saved = self.store.save_connector_adapter(aid, data, operator=operator)
                return _json_response(200, {"ok": True, "connector": saved})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        if path.startswith("/api/v1/connectors/") and m == "DELETE":
            aid = path[len("/api/v1/connectors/") :].strip("/")
            ok = self.store.delete_connector_adapter(aid)
            return _json_response(200 if ok else 404, {"ok": ok, "deleted": aid} if ok else {"ok": False, "error": f"未找到接入器：{aid}"})

        # ===== 6c-4. External Service Bridge Endpoints (/api/v1/services) =====
        if path == "/api/v1/services" and m == "GET":
            return _json_response(200, {"ok": True, "services": self.store.list_service_endpoints_public()})

        if path.startswith("/api/v1/services/") and path.endswith("/test") and m == "POST":
            sid = path[len("/api/v1/services/") : -len("/test")].strip("/")
            res = self.store.test_service_endpoint(sid)
            return _json_response(200 if res.get("ok") else 400, res)

        if path.startswith("/api/v1/services/") and m == "PUT":
            sid = path[len("/api/v1/services/") :].strip("/")
            operator = str(data.get("operator") or "管理员")[:48]
            try:
                saved = self.store.save_service_endpoint(sid, data, operator=operator)
                return _json_response(200, {"ok": True, "service": saved})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        # ===== 6d. Reusable Style / Motion / Button / Chart SVG Assets Library =====
        if path == "/api/v1/assets" and m == "GET":
            cat = (query.get("category") or [""])[0]
            return _json_response(200, {"ok": True, "assets": self.store.list_assets(category=cat)})

        if path == "/api/v1/assets" and m == "POST":
            try:
                rec = self.store.save_asset(
                    asset_id=str(data.get("id") or ""),
                    category=str(data.get("category") or ""),
                    name=str(data.get("name") or ""),
                    desc=str(data.get("desc") or ""),
                    payload=data.get("payload") if isinstance(data.get("payload"), dict) else {},
                    version=str(data.get("version") or "1.0.0"),
                    source_id=str(data.get("sourceId") or "local"),
                )
                return _json_response(200, {"ok": True, "asset": rec})
            except Exception as exc:
                return _json_response(400, {"ok": False, "error": str(exc)})

        if path.startswith("/api/v1/assets/") and m == "DELETE":
            aid = path[len("/api/v1/assets/") :].strip("/")
            ok = self.store.delete_asset(aid)
            return _json_response(200 if ok else 404, {"ok": ok, "deleted": aid} if ok else {"ok": False, "error": "未找到该自定义资产"})

        # ===== 6e. Universal Code Block Inline Python Execution (AST-Gated + Env Policy) =====
        if path == "/api/v1/universal-code/validate" and m == "POST":
            code = str(data.get("code") or "")
            if not backend_plugins_allowed():
                return _json_response(400, {"ok": False, "errors": ["服务端已通过 CANVASDESK_ALLOW_BACKEND_PLUGINS=false 禁止运行自定义 Python 后端代码"]})
            errs = validate_plugin_python_code(code)
            return _json_response(200 if not errs else 400, {"ok": not errs, "errors": errs})

        if path == "/api/v1/universal-code/run" and m == "POST":
            if not backend_plugins_allowed():
                return _json_response(400, {"ok": False, "error": "服务端已禁用后端热代码执行（CANVASDESK_ALLOW_BACKEND_PLUGINS=false）"})
            code = str(data.get("code") or "")
            payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
            operator = str(data.get("operator") or "管理员")[:48]
            res = execute_plugin_action(code=code, payload=payload, store=self.store, operator=operator)
            return _json_response(200 if res.get("ok") else 400, res)

        # ===== 7. Static Prototype Serving (strict path confinement) =====
        if m == "GET":
            return self._serve_static(path)

        return _json_response(404, {"ok": False, "error": f"未知接口路径：{m} {path}"})

    def _serve_static(self, path: str) -> tuple[int, str, bytes]:
        if path in {"/", "", "/index.html", "/builder", "/canvasdesk-builder-v1.html"}:
            target = PROTOTYPES_DIR / "canvasdesk-builder-v1.html"
        elif path in {"/fingrid-kernel-v1.html", "/prototypes/fingrid-kernel-v1.html"}:
            target = PROTOTYPES_DIR / "fingrid-kernel-v1.html"
        elif path.startswith("/prototypes/"):
            rel = path[len("/prototypes/") :].lstrip("/")
            target = (PROTOTYPES_DIR / rel).resolve()
            if not str(target).startswith(str(PROTOTYPES_DIR.resolve())):
                return _json_response(403, {"ok": False, "error": "禁止访问目录外文件"})
        elif path.startswith("/docs/"):
            rel = path[len("/docs/") :].lstrip("/")
            target = (DOCS_DIR / rel).resolve()
            if not str(target).startswith(str(DOCS_DIR.resolve())):
                return _json_response(403, {"ok": False, "error": "禁止访问目录外文件"})
        else:
            return _json_response(404, {"ok": False, "error": f"资源不存在：{path}"})

        if not target.is_file():
            return _json_response(404, {"ok": False, "error": f"文件不存在：{target.name}"})
        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith(("text/", "application/json", "application/javascript")):
            ctype = f"{ctype}; charset=utf-8"
        return 200, ctype, target.read_bytes()


def create_stdlib_server(api: CanvasDeskAPI, host: str = "127.0.0.1", port: int = 28600) -> ThreadingHTTPServer:
    """Zero-dependency HTTP server backed by Python's standard library."""

    class Handler(BaseHTTPRequestHandler):
        def _dispatch(self) -> None:
            length = int(self.headers.get("Content-Length") or "0")
            body = self.rfile.read(length) if length > 0 else b""
            status, ctype, payload = api.handle(self.command, self.path, body)
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if payload and self.command != "HEAD":
                self.wfile.write(payload)

        def do_GET(self) -> None:
            self._dispatch()

        def do_POST(self) -> None:
            self._dispatch()

        def do_PUT(self) -> None:
            self._dispatch()

        def do_DELETE(self) -> None:
            self._dispatch()

        def do_OPTIONS(self) -> None:
            self._dispatch()

        def log_message(self, format: str, *args: Any) -> None:
            return

    return ThreadingHTTPServer((host, port), Handler)


def create_fastapi_app(store: CanvasStore | None = None) -> Any:
    """Optional FastAPI ASGI binding (for Uvicorn / Docker / PostgreSQL production)."""
    from fastapi import FastAPI, Request  # type: ignore
    from fastapi.middleware.cors import CORSMiddleware  # type: ignore
    from fastapi.responses import Response  # type: ignore

    st = store or CanvasStore()
    api = CanvasDeskAPI(st)
    app = FastAPI(title="CanvasDesk Core Gateway", version="2.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
    async def catch_all(full_path: str, request: Request) -> Response:
        raw_path = "/" + full_path
        if request.url.query:
            raw_path += "?" + request.url.query
        body = await request.body()
        status, ctype, payload = api.handle(request.method, raw_path, body)
        return Response(content=payload, status_code=status, media_type=ctype.split(";")[0])

    return app
