"""Compatible HTTP operations for the original audit, EJS, event and merge APIs."""

from __future__ import annotations

import json
import os
import re
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from src.core.safety import (
    PROJECT_ROOT,
    SecurityViolationError,
    get_source_paths,
    get_database_worldbook_path,
    load_config,
    resolve_local_path,
)

from src.core.ai_gateway import (
    autofill_character_from_text,
    autofill_event_from_text,
    fetch_remote_models,
    load_ai_config_public,
    review_entry_semantics_with_ai,
    save_ai_config,
)
from src.protocol.auditor import audit_all
from src.domain.character.character_builder import (
    build_standalone_character_worldbook,
    extract_character_draft_from_entry,
    generate_safe_character_ejs,
    quick_audit_character,
    sanitize_ai_character_payload,
    simulate_three_states,
)
from src.domain.workshop.compiler import DIST_DIR, compile_compatible_dlc, list_compile_backups, rollback_last_compile
from src.domain.dossier.dossier_store import list_dossiers, load_dossier
from src.domain.event.event_builder import (
    audit_event_graph,
    build_standalone_event_worldbook,
    extract_event_graph_from_entry,
    generate_safe_event_ejs,
    sanitize_event_graph_ir,
    simulate_event_states,
)
from src.domain.knowledge_base import search_local_knowledge
from src.domain.workshop.merger import (
    MERGE_REPORT_PATH,
    THEIRS_STAGING_PATH,
    resolve_merge_conflict,
    stage_and_compare_theirs,
    three_way_compare,
)
from src.domain.workshop.patches import (
    create_content_patch,
    create_field_patch,
    create_meta_patch,
    create_new_entry_patch,
    create_span_patch,
    delete_patch,
    list_patches,
    set_patch_status,
)
from src.interface.reporter import generate_reports
from src.domain.save_advisor import inspect_live_save
from src.core.scanner import invoke_node_ejs_parser, scan_all

from .legacy_queries import _build_entries, _build_entry_detail, _build_overview, _export_shareable_patches
from .dossier_routes import LegacyDossierRoutes


_SHARED_PATCH_ACTIONS = {
    "/api/ejs/validate", "/api/patches/content-draft", "/api/patches/meta-draft",
    "/api/patches/create-entry-draft", "/api/rollback",
}


def _norm_path(path: Path) -> Path:
    return Path(os.path.normcase(str(resolve_local_path(path))))


def _validate_theirs_path(raw_path: str, ctx: Any) -> Path:
    if not raw_path or not str(raw_path).strip():
        raise SecurityViolationError("不允许读取工作区与已配置世界书目录之外的文件。")
    resolved = resolve_local_path(raw_path)
    if resolved.suffix.lower() != ".json":
        raise SecurityViolationError("不允许读取工作区与已配置世界书目录之外的文件。")

    allowed_roots: list[Path] = [
        _norm_path(THEIRS_STAGING_PATH).parent,
        _norm_path(PROJECT_ROOT / "data"),
        _norm_path(PROJECT_ROOT / "dist"),
    ]
    if getattr(ctx, "patches_dir", None) is not None:
        allowed_roots.append(_norm_path(ctx.patches_dir).parent)
    if getattr(ctx, "source_dlc_path", None) is not None:
        allowed_roots.append(_norm_path(ctx.source_dlc_path).parent)
    try:
        sources = get_source_paths(load_config())
        for role in (
            "official_worldbook",
            "candlc_framework",
            "primary_dlc",
            "char_archive_book",
            "database_worldbook",
            "summary_worldbook",
        ):
            book_path = get_database_worldbook_path(sources) if role == "database_worldbook" else sources.get(role)
            if book_path is not None:
                allowed_roots.append(_norm_path(book_path).parent)
    except (OSError, ValueError, KeyError):
        pass

    norm_target = _norm_path(resolved)
    if not any(norm_target.is_relative_to(root) for root in allowed_roots):
        raise SecurityViolationError("不允许读取工作区与已配置世界书目录之外的文件。")
    return resolved


class LegacyApiRoutes(LegacyDossierRoutes):
    def _patch_action(self, path):
        if path == "/api/ejs/validate":
            body = self._read_json_body()
            uid = int(body.get("uid") or 0)
            content = str(body.get("content") or "")
            parsed = invoke_node_ejs_parser([{"uid": uid, "content": content}]).get(uid, {})
            self._send_json(
                HTTPStatus.OK,
                {
                    "syntax_ok": bool(parsed.get("syntax_ok", True)),
                    "syntax_error": parsed.get("syntax_error"),
                    "macro_hazards": parsed.get("macro_hazards", []),
                    "init_risks": parsed.get("init_risks", []),
                    "json_patches": parsed.get("json_patches", []),
                    "event_blocks": parsed.get("event_blocks", []),
                },
            )
            return
        if path == "/api/patches/content-draft":
            body = self._read_json_body()
            pfile = create_content_patch(
                uid=int(body["uid"]),
                revised_content=str(body["revised_content"]),
                rationale=str(body.get("rationale") or "通用条目源码修订"),
                minimal_change_note=str(body.get("minimal_change_note") or "保留原作者其余信息，仅修订当前条目文本/脚本"),
                severity=str(body.get("severity") or "P2"),
                db_path=self.ctx.db_path,
                patches_dir=self.ctx.patches_dir,
                proposed_by="web_ui_user",
                allow_protected_oc=bool(body.get("allow_protected_oc", False)),
            )
            self._send_json(HTTPStatus.OK, {"patch": json.loads(pfile.read_text(encoding="utf-8")), "file": str(pfile)})
            return
        if path == "/api/patches/meta-draft":
            body = self._read_json_body()
            pfile = create_meta_patch(
                uid=int(body["uid"]),
                source_book_path=self.ctx.source_dlc_path,
                meta_updates=dict(body.get("meta_updates") or {}),
                rationale=str(body.get("rationale") or "调整条目触发词、开关或插入设置"),
                db_path=self.ctx.db_path,
                patches_dir=self.ctx.patches_dir,
                proposed_by="web_ui_user",
                allow_protected_oc=bool(body.get("allow_protected_oc", False)),
            )
            self._send_json(HTTPStatus.OK, {"patch": json.loads(pfile.read_text(encoding="utf-8")), "file": str(pfile)})
            return
        if path == "/api/patches/create-entry-draft":
            body = self._read_json_body()
            pfile = create_new_entry_patch(
                comment=str(body.get("comment") or ""),
                content=str(body.get("content") or ""),
                keys=list(body.get("keys") or []),
                keysecondary=list(body.get("keysecondary") or []),
                entry_type=str(body.get("entry_type") or "其他"),
                disable=bool(body.get("disable", False)),
                constant=bool(body.get("constant", False)),
                order=int(body.get("order") or 600),
                position=int(body.get("position") if body.get("position") is not None else 4),
                depth=int(body.get("depth") if body.get("depth") is not None else 4),
                exclude_recursion=bool(body.get("excludeRecursion", True)),
                prevent_recursion=bool(body.get("preventRecursion", True)),
                delay_until_recursion=bool(body.get("delayUntilRecursion", False)),
                rationale=str(body.get("rationale") or "本地新建 DLC 条目"),
                db_path=self.ctx.db_path,
                patches_dir=self.ctx.patches_dir,
                proposed_by="web_ui_user",
            )
            self._send_json(HTTPStatus.OK, {"patch": json.loads(pfile.read_text(encoding="utf-8")), "file": str(pfile)})
            return
        if path == "/api/rollback":
            restored_from = rollback_last_compile(self.ctx.dist_output_path)
            self._send_json(HTTPStatus.OK, {"restored_from": str(restored_from), "backup_name": restored_from.name})
            return

    def _legacy_get(self, path, qs):
        if path == "/api/overview":
            self._send_json(HTTPStatus.OK, _build_overview(self.ctx))
            return
        if path == "/api/entries":
            filt = (qs.get("filter") or ["benchmark"])[0]
            q = (qs.get("q") or [""])[0]
            pid = (qs.get("project_id") or [""])[0]
            self._send_json(HTTPStatus.OK, {"entries": _build_entries(self.ctx, filt, q, pid)})
            return
        if path.startswith("/api/entry/"):
            uid_str = path[len("/api/entry/") :].strip("/")
            detail = _build_entry_detail(self.ctx, int(uid_str))
            if not detail:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未找到 UID={uid_str}"})
            else:
                self._send_json(HTTPStatus.OK, detail)
            return
        if path == "/api/patches":
            self._send_json(HTTPStatus.OK, {"patches": list_patches(self.ctx.patches_dir)})
            return
        if path == "/api/patches/export":
            bundle = _export_shareable_patches(self.ctx)
            headers = {}
            if (qs.get("download") or ["0"])[0] == "1":
                headers["Content-Disposition"] = 'attachment; filename="mingding_compat_patches.json"'
            self._send_json(HTTPStatus.OK, bundle, extra_headers=headers)
            return
        if path in _SHARED_PATCH_ACTIONS:
            self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "此写操作仅支持 POST 请求。"})
            return
        if path == "/api/ai/config":
            self._send_json(HTTPStatus.OK, load_ai_config_public())
            return
        if path == "/api/backups":
            self._send_json(HTTPStatus.OK, {"backups": list_compile_backups(self.ctx.dist_output_path)})
            return
        if path == "/api/merge/report":
            if MERGE_REPORT_PATH.exists():
                rep = json.loads(MERGE_REPORT_PATH.read_text(encoding="utf-8"))
                rep["has_report"] = True
                self._send_json(HTTPStatus.OK, rep)
            else:
                self._send_json(HTTPStatus.OK, {"has_report": False})
            return
        if path == "/api/knowledge/search":
            q = (qs.get("q") or [""])[0]
            src_raw = (qs.get("sources") or [""])[0]
            srcs = [s.strip() for s in src_raw.split(",") if s.strip()] if src_raw else None
            lim = int((qs.get("limit") or ["8"])[0] or 8)
            self._send_json(HTTPStatus.OK, {"hits": search_local_knowledge(q, sources=srcs, limit=lim)})
            return
        if path == "/api/dossiers":
            self._send_json(HTTPStatus.OK, {"dossiers": list_dossiers(dossiers_dir=self.ctx.dossiers_dir)})
            return
        m_dos = re.fullmatch(r"/api/dossiers/([a-zA-Z0-9_-]+)", path)
        if m_dos:
            self._send_json(HTTPStatus.OK, load_dossier(m_dos.group(1), dossiers_dir=self.ctx.dossiers_dir))
            return
        m_char = re.fullmatch(r"/api/char/from-entry/(\d+)", path)
        if m_char:
            uid = int(m_char.group(1))
            draft = extract_character_draft_from_entry(uid, db_path=self.ctx.db_path)
            ejs = generate_safe_character_ejs(draft)
            self._send_json(
                HTTPStatus.OK,
                {
                    "draft": draft,
                    "rendered_ejs": ejs,
                    "preview": simulate_three_states(draft, ejs),
                    "audit": quick_audit_character(draft, ejs),
                },
            )
            return
        m_evt = re.fullmatch(r"/api/event/from-entry/(\d+)", path)
        if m_evt:
            uid = int(m_evt.group(1))
            draft = extract_event_graph_from_entry(uid, db_path=self.ctx.db_path, source_dlc_path=self.ctx.source_dlc_path)
            ejs = generate_safe_event_ejs(draft)
            self._send_json(
                HTTPStatus.OK,
                {
                    "draft": draft,
                    "rendered_ejs": ejs,
                    "preview": simulate_event_states(draft, ejs),
                    "audit": audit_event_graph(draft, ejs),
                },
            )
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"})

    def _legacy_post(self, path):
        if path == "/api/rescan":
            self.ctx.preserve_installed_sources()
            scan_res = scan_all(db_path=self.ctx.db_path)
            audit_res = audit_all(db_path=self.ctx.db_path)
            save_res = inspect_live_save(db_path=self.ctx.db_path)
            generate_reports(pilot_only=True, db_path=self.ctx.db_path)
            self._send_json(
                HTTPStatus.OK,
                {"scan": scan_res, "audit": audit_res, "save": save_res},
            )
            return
        if path == "/api/patches/draft":
            body = self._read_json_body()
            pfile = create_field_patch(
                uid=int(body["uid"]),
                ability_kind=str(body["ability_kind"]),
                ability_name=str(body["ability_name"]),
                field_key=str(body["field_key"]),
                revised_text=str(body["revised_text"]),
                severity=str(body.get("severity") or "P1"),
                rule_ids=list(body.get("rule_ids") or ["MANUAL-TUNING"]),
                rationale=str(body.get("rationale") or "玩家在本地界面手动微调"),
                minimal_change_note=str(body.get("minimal_change_note") or "保留原创意，仅约束强度与交互边界"),
                db_path=self.ctx.db_path,
                patches_dir=self.ctx.patches_dir,
                proposed_by="web_ui_user",
                allow_protected_oc=bool(body.get("allow_protected_oc", False)),
            )
            patch_data = json.loads(pfile.read_text(encoding="utf-8"))
            self._send_json(HTTPStatus.OK, {"patch": patch_data, "file": str(pfile)})
            return
        if path in _SHARED_PATCH_ACTIONS:
            return self._patch_action(path)
        if path == "/api/ai/config":
            body = self._read_json_body()
            temperature = body.get("temperature")
            saved = save_ai_config(
                provider=body.get("provider"),
                endpoint=str(body.get("endpoint") or ""),
                model=str(body.get("model") or ""),
                api_key=body["api_key"] if "api_key" in body else None,
                temperature=float(temperature if temperature not in (None, "") else 0.7),
                noise_enabled=bool(body.get("noise_enabled", False)),
                noise_chars=int(body.get("noise_chars") or 0),
                depth_profile=body.get("depth_profile"),
            )
            self._send_json(HTTPStatus.OK, saved)
            return
        if path == "/api/ai/models":
            body = self._read_json_body()
            models = fetch_remote_models(
                endpoint=body.get("endpoint"),
                api_key=body.get("api_key"),
            )
            self._send_json(HTTPStatus.OK, {"models": models})
            return
        if path == "/api/ai/char-autofill":
            body = self._read_json_body()
            overrides = {
                k: body[k]
                for k in ("endpoint", "model", "api_key", "temperature", "noise_enabled", "noise_chars", "depth_profile")
                if k in body and body[k] not in (None, "")
            }
            if "noise_enabled" in body:
                overrides["noise_enabled"] = bool(body["noise_enabled"])
            if "noise_chars" in body and body["noise_chars"] is not None:
                overrides["noise_chars"] = int(body["noise_chars"])
            result = autofill_character_from_text(
                str(body.get("source_text") or ""),
                overrides=overrides or None,
                stream=bool(body.get("stream", False)),
            )
            draft = result["draft"]
            ejs = generate_safe_character_ejs(draft)
            audit = quick_audit_character(draft, ejs)
            run = result.get("ai_run")
            if run is not None:
                run["localChecks"]["ejsSyntax"] = "passed" if audit["syntax_ok"] else "failed"
            self._send_json(
                HTTPStatus.OK,
                {
                    "draft": draft,
                    "model": result["model"],
                    "ai_run": run,
                    "rendered_ejs": ejs,
                    "preview": simulate_three_states(draft, ejs),
                    "audit": audit,
                },
            )
            return
        if path == "/api/char/render":
            body = self._read_json_body()
            raw_draft = body.get("draft") if isinstance(body.get("draft"), dict) else body
            draft = sanitize_ai_character_payload(raw_draft)
            ejs = generate_safe_character_ejs(draft)
            self._send_json(
                HTTPStatus.OK,
                {
                    "draft": draft,
                    "rendered_ejs": ejs,
                    "preview": simulate_three_states(draft, ejs),
                    "audit": quick_audit_character(draft, ejs),
                    "standalone_worldbook": build_standalone_character_worldbook(draft, ejs),
                },
            )
            return
        if path == "/api/char/save-draft":
            body = self._read_json_body()
            raw_draft = body.get("draft") if isinstance(body.get("draft"), dict) else body
            draft = sanitize_ai_character_payload(raw_draft)
            ejs = generate_safe_character_ejs(draft)
            patch_path = create_new_entry_patch(
                comment=draft.get("comment") or f"人物：{draft['name']}",
                content=ejs,
                keys=draft.get("keys") or [draft["name"]],
                entry_type="角色/NPC",
                order=int(body.get("order") or 600),
                position=int(body.get("position") or 4),
                depth=int(body.get("depth") or 4),
                rationale=str(body.get("rationale") or f"从角色档案保存新建角色「{draft['name']}」草案"),
                db_path=self.ctx.db_path,
                patches_dir=self.ctx.patches_dir,
                proposed_by="char_studio",
            )
            self._send_json(
                HTTPStatus.CREATED,
                {
                    "patch_path": str(patch_path),
                    "patch_id": patch_path.stem,
                    "draft": draft,
                    "rendered_ejs": ejs,
                },
            )
            return
        if path == "/api/event/render":
            body = self._read_json_body()
            raw_draft = body.get("draft") if isinstance(body.get("draft"), dict) else body
            draft = sanitize_event_graph_ir(raw_draft)
            ejs = generate_safe_event_ejs(draft)
            self._send_json(
                HTTPStatus.OK,
                {
                    "draft": draft,
                    "rendered_ejs": ejs,
                    "preview": simulate_event_states(draft, ejs),
                    "audit": audit_event_graph(draft, ejs),
                    "standalone_worldbook": build_standalone_event_worldbook(draft, ejs),
                },
            )
            return
        if path == "/api/event/save-draft":
            body = self._read_json_body()
            raw_draft = body.get("draft") if isinstance(body.get("draft"), dict) else body
            draft = sanitize_event_graph_ir(raw_draft)
            ejs = generate_safe_event_ejs(draft)
            patch_path = create_new_entry_patch(
                comment=draft.get("comment") or f"事件：{draft['title']}",
                content=ejs,
                keys=draft.get("keys") or [draft["title"]],
                entry_type="事件",
                order=int(body.get("order") or 600),
                position=int(body.get("position") or 4),
                depth=int(body.get("depth") or 4),
                rationale=str(body.get("rationale") or f"从事件档案保存新建事件「{draft['title']}」草案"),
                db_path=self.ctx.db_path,
                patches_dir=self.ctx.patches_dir,
                proposed_by="event_studio",
            )
            self._send_json(
                HTTPStatus.CREATED,
                {
                    "patch_path": str(patch_path),
                    "patch_id": patch_path.stem,
                    "draft": draft,
                    "rendered_ejs": ejs,
                },
            )
            return
        if path == "/api/event/save-span-patch":
            body = self._read_json_body()
            patch_path = create_span_patch(
                uid=int(body["uid"]),
                span_start=int(body["span_start"]),
                span_end=int(body["span_end"]),
                revised_text=str(body.get("revised_text") or ""),
                node_label=str(body.get("node_label") or "事件片段"),
                rationale=str(body.get("rationale") or "在事件档案局部修订事件节点"),
                db_path=self.ctx.db_path,
                patches_dir=self.ctx.patches_dir,
                proposed_by="event_studio",
                allow_protected_oc=bool(body.get("allow_protected_oc", False)),
            )
            self._send_json(
                HTTPStatus.CREATED,
                {
                    "patch_path": str(patch_path),
                    "patch_id": patch_path.stem,
                },
            )
            return
        if path == "/api/ai/event-autofill":
            body = self._read_json_body()
            overrides = {
                k: body[k]
                for k in ("endpoint", "model", "api_key", "temperature", "noise_enabled", "noise_chars", "depth_profile")
                if k in body and body[k] not in (None, "")
            }
            if "noise_enabled" in body:
                overrides["noise_enabled"] = bool(body["noise_enabled"])
            if "noise_chars" in body and body["noise_chars"] is not None:
                overrides["noise_chars"] = int(body["noise_chars"])
            result = autofill_event_from_text(
                str(body.get("source_text") or ""),
                overrides=overrides or None,
                stream=bool(body.get("stream", False)),
            )
            draft = result["draft"]
            ejs = generate_safe_event_ejs(draft)
            audit = audit_event_graph(draft, ejs)
            run = result.get("ai_run")
            if run is not None:
                run["localChecks"]["ejsSyntax"] = "passed" if audit["syntax_ok"] else "failed"
            self._send_json(
                HTTPStatus.OK,
                {
                    "draft": draft,
                    "model": result["model"],
                    "ai_run": run,
                    "rendered_ejs": ejs,
                    "preview": simulate_event_states(draft, ejs),
                    "audit": audit,
                },
            )
            return
        if path.startswith("/api/patches/") and path.endswith("/status"):
            inner = path[len("/api/patches/") : -len("/status")].strip("/")
            patch_id = unquote(inner)
            body = self._read_json_body()
            new_status = str(body["status"])
            fp = set_patch_status(patch_id, new_status, reviewer="user_ui", patches_dir=self.ctx.patches_dir)
            self._send_json(HTTPStatus.OK, {"patch_id": patch_id, "status": new_status, "file": str(fp)})
            return
        if path == "/api/compile":
            manifest = compile_compatible_dlc(
                source_dlc_path=self.ctx.source_dlc_path,
                output_path=self.ctx.dist_output_path,
                patches_dir=self.ctx.patches_dir,
            )
            out_file = Path(manifest["output_dlc"])
            diff_file = out_file.with_suffix(".diff.txt")
            diff_text = diff_file.read_text(encoding="utf-8") if diff_file.exists() else ""
            self._send_json(HTTPStatus.OK, {"manifest": manifest, "diff_text": diff_text})
            return
        if path == "/api/audit/semantic-review":
            body = self._read_json_body()
            uid = int(body["uid"])
            detail = _build_entry_detail(self.ctx, uid)
            if not detail:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未找到条目 uid={uid}"})
                return
            res = review_entry_semantics_with_ai(
                detail,
                extra_note=str(body.get("extra_note") or ""),
            )
            self._send_json(HTTPStatus.OK, res)
            return
        if path == "/api/merge/compare":
            body = self._read_json_body()
            if isinstance(body.get("theirs_json"), dict):
                rep = stage_and_compare_theirs(
                    base_dlc_path=self.ctx.source_dlc_path,
                    theirs_data=body["theirs_json"],
                    patches_dir=self.ctx.patches_dir,
                )
            else:
                theirs_path = _validate_theirs_path(str(body.get("theirs_path") or THEIRS_STAGING_PATH), self.ctx)
                if not theirs_path.exists():
                    raise FileNotFoundError(f"找不到作者新版 DLC 文件: {theirs_path}")
                rep = three_way_compare(
                    base_dlc_path=self.ctx.source_dlc_path,
                    theirs_dlc_path=theirs_path,
                    patches_dir=self.ctx.patches_dir,
                )
            rep["has_report"] = True
            self._send_json(HTTPStatus.OK, rep)
            return
        if path == "/api/merge/resolve":
            body = self._read_json_body()
            t_path = _validate_theirs_path(str(body.get("theirs_path") or THEIRS_STAGING_PATH), self.ctx)
            res = resolve_merge_conflict(
                patch_id=str(body["patch_id"]),
                resolution=str(body["resolution"]),
                custom_text=body.get("custom_text"),
                theirs_dlc_path=t_path,
                patches_dir=self.ctx.patches_dir,
            )
            rep = three_way_compare(
                base_dlc_path=self.ctx.source_dlc_path,
                theirs_dlc_path=t_path,
                patches_dir=self.ctx.patches_dir,
            )
            rep["has_report"] = True
            self._send_json(HTTPStatus.OK, {"resolved": res, "report": rep})
            return
        if path == "/api/merge/compile-theirs":
            body = self._read_json_body()
            t_path = _validate_theirs_path(str(body.get("theirs_path") or THEIRS_STAGING_PATH), self.ctx)
            if not t_path.exists():
                raise FileNotFoundError("尚未载入作者新版 DLC 文件，请先上传作者新版进行三方对比")
            if self.ctx.dist_output_path is None:
                out_merged = DIST_DIR / f"{t_path.stem}_merged.json"
            elif _norm_path(self.ctx.dist_output_path.parent) != _norm_path(DIST_DIR):
                out_merged = self.ctx.dist_output_path.parent / f"{self.ctx.dist_output_path.stem}_merged.json"
            else:
                out_merged = DIST_DIR / f"{self.ctx.dist_output_path.stem}_merged.json"
            manifest = compile_compatible_dlc(
                source_dlc_path=t_path,
                output_path=out_merged,
                patches_dir=self.ctx.patches_dir,
            )
            diff_file = Path(manifest["output_dlc"]).with_suffix(".diff.txt")
            diff_text = diff_file.read_text(encoding="utf-8") if diff_file.exists() else ""
            self._send_json(HTTPStatus.OK, {"manifest": manifest, "diff_text": diff_text})
            return
        if path == "/api/dossiers" or path.startswith("/api/dossiers/"):
            return self._dossier_post(path)
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})

    def _legacy_delete(self, path, parsed):
        if path.startswith("/api/patches/"):
            patch_id = unquote(path[len("/api/patches/") :].strip("/"))
            if not patch_id:
                raise ValueError("缺少 patch_id")
            removed = delete_patch(patch_id, patches_dir=self.ctx.patches_dir)
            self._send_json(HTTPStatus.OK, {"deleted_patch_id": patch_id, "file": str(removed)})
            return

        if path.startswith("/api/dossiers/"):
            return self._dossier_delete(path, parsed)
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})
