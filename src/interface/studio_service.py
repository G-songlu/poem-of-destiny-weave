"""宿主工具与本地网页复用的创作台入口。"""

from __future__ import annotations

import inspect
import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from functools import cache
from pathlib import Path
from urllib.parse import urlencode

from src.domain.workshop.compiler import DIST_DIR
from src.core.db import DEFAULT_DB_PATH
from src.domain.dossier.dossier_lookup import DEFAULT_LIMIT
from src.domain.dossier.dossier_store import (
    DOSSIERS_DIR,
    DossierConflict,
    _atomic_write,
    _dossier_write_lock,
    _record_version,
    delete_dossier,
    dossier_edit_version,
    draft_dossier,
    iter_dossiers,
    load_dossier,
    save_dossier,
)
from src.domain.dossier.dossier_workflow import DossierWorkflow, _catalog_kind, _direction, exact_text, view_url
from src.domain.dossier.dossier_worldbook import (
    _REFERENCE_ONLY,
    apply_external_portraits_to_design,
    capture_binding,
    collection_eligible,
    collection_entry,
    compare_entry,
    current_entry,
    current_source_books,
    export_artifact,
    exportable_entry,
    portrait_export_summary,
    publish_worldbook,
    resolve_export_portrait_override,
)
from src.domain.character.portrait_overrides import (
    all_overrides as all_portrait_overrides,
    get_target_override as get_portrait_override,
    reset_target as reset_portrait_override,
)
from src.core.portrait_cache import _portrait_url, portrait_key
from src.domain.entry_reader import readable_preview_markdown, reading_view
from src.domain.knowledge_base import SOURCE_LABELS, _normalized_character_name, authored_characters, build_stage_rule_pack, entry_page, inspect_local_reference, installed_character_portraits, installed_character_shortcuts, search_local_knowledge, worldbook_entry
from src.domain.character.oc_export import export_oc
from src.domain.workshop.patches import PATCHES_DIR
from src.domain.preferences_store import PreferencesStore
from src.core.safety import (
    resolve_active_chat,
    assert_writable_path,
    entry_name,
    filesystem_path,
    get_source_paths,
    is_protected_oc,
    load_config,
    resolve_local_path,
    sha256_text,
)
from src.domain.studio_scripts import audit_patch, event_preview, export_dossier, inspect_graph, make_ejs_draft, package_compat, read_entry


_PROTAGONIST_WRITE_ACTIONS = frozenset({
    "create", "update", "delete", "delete_version", "rollback", "version_snapshot",
    "adopt_tavern_save", "import_partner", "remove_partner",
    "save_to_opening_archive", "apply_opening_archive", "delete_opening_archive",
    "spawn_event_dossier", "set_portrait",
    "rumor_set_state", "rumor_upsert", "rumor_delete",
    "decision_upsert", "decision_delete",
    "discussion_import", "save_bind", "save_sync", "plan_save", "plan_delete",
    "legacy_derive",
})
_ERA_LEGACY_WRITE_ACTIONS = frozenset({"save", "delete", "update", "archive", "import", "compile"})
_WORKSHOP_WRITE_ACTIONS = frozenset({
    "draft_save", "draft_delete", "draft_entry_upsert", "draft_entry_delete",
    "update_apply", "update_adopt", "submission_save", "submission_delete",
})
_REHEARSAL_WRITE_ACTIONS = frozenset({"adopt", "save", "record", "delete", "reset"})
_EVENT_SUMMARY_FIELDS = (
    "id", "dossierId", "branchId", "branch", "sourceRef", "title", "name",
    "kind", "summary", "sourceLabel", "dlcGroup", "nodeCount",
    "url", "viewURL", "status", "revision",
)
_DOSSIER_MCP_META_FIELDS = (
    "dossier_id", "dossierId", "branchId", "name", "kind", "tagline", "revision",
    "status", "viewURL", "combat_enabled", "life_tier", "lifeTier", "race", "identity",
    "standalone_generic", "reference_entry_uid", "templateSpec", "template_spec",
    "templateCompleteness", "tavernStatus", "directions", "includeInCollection",
    "battleReportCount", "formalContentSHA256", "manuscript_needs_review",
    "lastChangeSummary", "updated_at", "created_at",
    "origin_source_ref", "origin_source_label", "origin_source_name", "lineage_origin",
    "design_anchors", "accepted_exceptions",
    "combat_guardrail_card", "creative_guardrails",
    "exportContent", "exportContentError", "manuscriptSkills",
)


class StudioService:
    def __init__(
        self, *, dossiers_dir: Path = DOSSIERS_DIR, db_path: Path = DEFAULT_DB_PATH,
        patches_dir: Path = PATCHES_DIR, dist_dir: Path = DIST_DIR, source_dlc_path: Path | None = None,
        port: int = 18473, report_blocks_path: Path | None = None,
        protagonists_dir: Path | None = None, opening_archive_dir: Path | None = None,
        workshop_updates=None,
    ):
        from src.domain.protagonist.opening_archive import default_opening_archive_dir
        from src.domain.protagonist.store import default_protagonists_dir

        self.dossiers = DossierWorkflow(dossiers_dir, port, source_dlc_path)
        self.db_path = db_path
        self.patches_dir = patches_dir
        self.dist_dir = dist_dir
        self.source_dlc_path = source_dlc_path
        self.port = port
        self.preferences = PreferencesStore(dossiers_dir.parent / "studio_preferences.json")
        self.report_blocks_path = report_blocks_path if report_blocks_path is not None else dossiers_dir.parent / "report_block_library.json"
        self.protagonists_dir = protagonists_dir if protagonists_dir is not None else default_protagonists_dir(dossiers_dir)
        self.opening_archive_dir = opening_archive_dir if opening_archive_dir is not None else default_opening_archive_dir(dossiers_dir)
        self._workshop_updates = workshop_updates

    @staticmethod
    def _attach_base_snapshot(binding: dict, entry: dict, filename: str, content_sha: str) -> dict:
        """在 tavern_binding 上留存原件基准快照与工坊身份键，供三方合并与原条停用复燃巡检使用。"""
        enriched = dict(binding)
        enriched["base_entry"] = deepcopy(entry)
        enriched["base_sha256"] = content_sha.lower()
        enriched["source_file"] = filename
        extra = entry.get("extra") if isinstance(entry.get("extra"), dict) else {}
        ext = entry.get("extensions") if isinstance(entry.get("extensions"), dict) else {}
        cw_project_id = extra.get("cw_project_id") or ext.get("cw_project_id") or entry.get("cw_project_id") or ""
        cw_entry_key = extra.get("cw_entry_key") or ext.get("cw_entry_key") or entry.get("cw_entry_key") or ""
        if cw_project_id:
            enriched["cw_project_id"] = str(cw_project_id)
        if cw_entry_key:
            enriched["cw_entry_key"] = str(cw_entry_key)
        return enriched

    def workshop_updates_instance(self):
        if self._workshop_updates is not None:
            return self._workshop_updates
        from src.core.scanner import DLC_RAW_SNAPSHOT_PATH
        from src.domain.workshop.workshop_updates import WorkshopUpdates

        live_dlc = self.source_dlc_path
        if live_dlc is None:
            try:
                live_dlc = get_source_paths().get("primary_dlc")
            except (OSError, ValueError, KeyError):
                live_dlc = None
        root = self.dossiers.dossiers_dir.parent / "snapshots" / "workshop-updates"
        dist_root = self.dist_dir / "workshop-updates"
        params = inspect.signature(WorkshopUpdates.__init__).parameters
        kwargs: dict = {"initial_snapshot": DLC_RAW_SNAPSHOT_PATH if self.source_dlc_path is None else None}
        if "dossiers_dir" in params:
            kwargs["dossiers_dir"] = self.dossiers.dossiers_dir
        if "discover_books" in params:
            kwargs["discover_books"] = self.source_dlc_path is None
        return WorkshopUpdates(live_dlc, self.patches_dir, root, dist_root, **kwargs)

    def adopt_manual_workshop_edit(self, args: dict) -> dict:
        workshop = self.workshop_updates_instance()
        book_key = str(args.get("bookKey") or args.get("book_key") or "").strip()
        uid = args.get("uid")
        if not book_key or uid is None or str(uid).strip() == "":
            raise ValueError("收编旧酒馆手改条目需要指定 bookKey 与 uid。")
        old_book = args.get("oldOriginalBook") or args.get("payload")
        if isinstance(old_book, dict) and "oldOriginalBook" in old_book and isinstance(old_book["oldOriginalBook"], dict):
            old_book = old_book["oldOriginalBook"]
        return workshop.adopt_manual_edit(
            book_key,
            uid,
            old_original_book=old_book if isinstance(old_book, dict) else None,
            name=args.get("name"),
        )

    def _with_preferences(
        self,
        result: dict,
        dossier_id: str | None,
        *,
        stage_rules: bool = False,
        hash_only: bool = False,
    ) -> dict:
        if not isinstance(result, dict):
            return result
        text = self.preferences.active_text(dossier_id)
        if text:
            if hash_only:
                result["preferencesHash"] = sha256_text(text)[:12]
                return result
            field = "combat_guardrail_card" if result.get("combat_guardrail_card") else (
                "rules_text" if stage_rules else "creative_guardrails")
            previous = result.get(field)
            if not (isinstance(previous, str) and text in previous):
                result[field] = f"{previous}\n\n{text}" if previous else text
        return result

    @staticmethod
    def _slim_preflight(raw_pf: dict | None, active_protocol: dict | None = None) -> dict | None:
        if not isinstance(raw_pf, dict):
            return None
        kept_findings: list[dict] = []
        red_n = 0
        yellow_n = 0
        exempted_n = 0
        for item in raw_pf.get("findings") or ():
            if not isinstance(item, dict):
                continue
            lvl = str(item.get("level") or item.get("status") or "").strip().lower()
            is_exempt = bool(item.get("exempted") or item.get("exception") or lvl == "exempted")
            if is_exempt:
                exempted_n += 1
                kept_findings.append(item)
            elif lvl in {"red", "error"}:
                red_n += 1
                kept_findings.append(item)
            elif lvl in {"yellow", "warn", "warning"}:
                yellow_n += 1
                kept_findings.append(item)
        proto_red = int(raw_pf.get("protocolRed") or red_n)
        proto_yellow = int(raw_pf.get("protocolYellow") or yellow_n)
        counts = raw_pf.get("counts")
        if not isinstance(counts, dict):
            counts = {"red": max(proto_red, red_n), "yellow": max(proto_yellow, yellow_n), "exempted": exempted_n}
        else:
            counts = {k: counts[k] for k in ("red", "yellow", "exempted") if k in counts}
        level = raw_pf.get("level")
        if not isinstance(level, str) or not level:
            level = "red" if counts.get("red", 0) > 0 else ("yellow" if counts.get("yellow", 0) > 0 else "green")
        out: dict = {
            "status": str(raw_pf.get("status") or ("error" if level == "red" else ("warn" if level == "yellow" else "ok"))),
            "level": level,
            "counts": counts,
            "protocolRed": proto_red,
            "protocolYellow": proto_yellow,
            "consistencyCount": int(raw_pf.get("consistencyCount") or 0),
            "conflictCount": int(raw_pf.get("conflictCount") or 0),
            "findings": kept_findings,
        }
        if raw_pf.get("checkedAt"):
            out["checkedAt"] = raw_pf["checkedAt"]
        if "elapsedMs" in raw_pf:
            out["elapsedMs"] = raw_pf["elapsedMs"]
        ap = raw_pf.get("active_protocol") or active_protocol
        if isinstance(ap, dict) and ap:
            out["active_protocol"] = ap
        return out

    @staticmethod
    def _summarize_structured_draft(draft: dict) -> dict:
        if len(json.dumps(draft, ensure_ascii=False)) <= 4096:
            return draft
        skills = [s for s in (draft.get("skills") or []) if isinstance(s, dict)]
        return {
            "summaryOnly": True,
            "lifeTier": draft.get("lifeTier") or draft.get("life_tier"),
            "skillCount": len(skills),
            "skillNames": [str(s.get("name") or "") for s in skills[:20] if s.get("name")],
            "equipmentCount": len(draft.get("equipment") or []),
            "itemCount": len(draft.get("items") or []),
            "ascensionCount": len(draft.get("ascensions") or []) + len(draft.get("laws") or []),
            "keys": sorted(draft.keys()),
        }

    @staticmethod
    def _summarize_event_graph(graph: dict) -> dict:
        if len(json.dumps(graph, ensure_ascii=False)) <= 4096:
            return graph
        nodes = [n for n in (graph.get("nodes") or []) if isinstance(n, dict)]
        edges = [e for e in (graph.get("edges") or []) if isinstance(e, dict)]
        return {
            "summaryOnly": True,
            "title": graph.get("title"),
            "nodeCount": len(nodes),
            "edgeCount": len(edges),
            "nodeTitles": [str(n.get("title") or n.get("id") or "") for n in nodes[:20]],
            "keys": sorted(graph.keys()),
        }

    @classmethod
    def _slim_dossier_context(cls, ctx: dict) -> dict:
        """MCP 出口精简投影：仅留 1 份正文、1 份去绿灯排雷与核心元数据，剥离 5 份冗余正文副本。"""
        if not isinstance(ctx, dict) or "dossier_id" not in ctx:
            return ctx
        out: dict = {}
        for key in _DOSSIER_MCP_META_FIELDS:
            if key in ctx:
                out[key] = ctx[key]

        # 仅保留 1 份正文：优先 formal_markdown，为空时回退 rawEntryPreview
        formal = ctx.get("formal_markdown")
        has_formal = isinstance(formal, str) and bool(formal.strip())
        if "formal_markdown" in ctx:
            out["formal_markdown"] = formal
        if not has_formal and isinstance(ctx.get("rawEntryPreview"), str) and ctx["rawEntryPreview"].strip():
            out["rawEntryPreview"] = ctx["rawEntryPreview"]

        # tavern_binding 剥离 base_entry 与 fields.content 等大正文副本，保留元字段
        if isinstance(ctx.get("tavern_binding"), dict):
            tb = {k: v for k, v in ctx["tavern_binding"].items() if k != "base_entry"}
            if isinstance(tb.get("fields"), dict) and "content" in tb["fields"]:
                tb["fields"] = {fk: fv for fk, fv in tb["fields"].items() if fk != "content"}
            out["tavern_binding"] = tb

        # 版本与分支摘要
        if isinstance(ctx.get("versions"), list):
            out["versions"] = [
                {
                    k: v[k]
                    for k in ("version_id", "edit_version", "created_at", "reason", "confirmed_by_user", "preflight", "changeSummary")
                    if k in v
                }
                for v in ctx["versions"]
                if isinstance(v, dict)
            ]
        if isinstance(ctx.get("branches"), dict):
            out["branches"] = {
                bid: {k: b[k] for k in ("branch_name", "parent_branch_id", "updated_at") if k in b}
                for bid, b in ctx["branches"].items()
                if isinstance(b, dict)
            }

        # completeness 去掉内嵌重复 preflight
        active_proto = None
        if isinstance(ctx.get("completeness"), dict):
            comp = {k: v for k, v in ctx["completeness"].items() if k != "preflight"}
            out["completeness"] = comp
            if isinstance(comp.get("activeProtocol"), dict):
                active_proto = comp["activeProtocol"]

        # 单份精简 preflight（仅红/黄/豁免）
        raw_pf = (
            ctx.get("preflight")
            or ctx.get("latest_preflight")
            or (ctx.get("completeness") or {}).get("preflight")
        )
        slim_pf = cls._slim_preflight(raw_pf, active_proto)
        if slim_pf is not None:
            out["preflight"] = slim_pf

        # structured_draft 与 event_graph 超大时仅保留摘要
        if isinstance(ctx.get("structured_draft"), dict) and ctx["structured_draft"]:
            out["structured_draft"] = cls._summarize_structured_draft(ctx["structured_draft"])
        if isinstance(ctx.get("event_graph"), dict) and ctx["event_graph"]:
            out["event_graph"] = cls._summarize_event_graph(ctx["event_graph"])

        out["detailHint"] = "需要完整前端上下文时传 detail=full。"
        return out

    @staticmethod
    def _slim_event_row(row: dict) -> dict:
        slim = {
            k: row[k]
            for k in _EVENT_SUMMARY_FIELDS
            if k in row and row[k] is not None and (row[k] != "" or k in {"id", "title"})
        }
        if isinstance(slim.get("summary"), str) and len(slim["summary"]) > 48:
            slim["summary"] = slim["summary"][:48] + "…"
        return slim

    def source_project_state(self, ref_id: str) -> dict:
        if not isinstance(ref_id, str) or not ref_id.strip():
            return {}
        source_projects = self.preferences.read().get("source_projects") or {}
        if not isinstance(source_projects, dict):
            return {}
        seen: list[str] = []
        for cand in [ref_id.strip(), *self._candidate_refs(ref_id.strip())]:
            key = "src_" + sha256_text(cand)[:16]
            if key in seen:
                continue
            seen.append(key)
            stored = source_projects.get(key)
            if isinstance(stored, dict):
                return stored
        return {}

    def _source_project(self, args):
        ref = args.get("sourceRef")
        state = self.preferences.read()
        did = args.get("dossierId")
        if not ref:
            stored = (state.get("source_projects") or {}).get(did)
            if stored or not isinstance(did, str) or not re.fullmatch(r"src_[0-9a-f]{16}", did):
                return stored
            ref = next((item["sourceRef"] for item in self.tavern_characters(include_build=False)["characters"]
                        if "src_" + sha256_text(item["sourceRef"])[:16] == did), None)
            if not ref:
                return None
        if not isinstance(ref, str) or len(ref) > 512 or any(part in ref for part in ("..", "/", chr(92))):
            raise ValueError("请选择有效的酒馆角色。")
        candidates = self._candidate_refs(ref)
        candidate_set = set(candidates)
        candidate_keys = {"src_" + sha256_text(cand)[:16] for cand in candidates}
        key = "src_" + sha256_text(ref)[:16]
        if did and did not in candidate_keys:
            raise ValueError("酒馆来源与本地豁免标识不一致。")
        source_projects = state.get("source_projects") or {}
        for cand_key in ([did] if did else []) + [key, *sorted(candidate_keys)]:
            stored = source_projects.get(cand_key)
            if stored:
                return stored
        row = next(
            (
                item
                for item in self.tavern_characters(include_build=False)["characters"]
                if item["sourceRef"] in candidate_set
                or any(cand in candidate_set for cand in self._candidate_refs(item["sourceRef"]))
            ),
            None,
        )
        if row is None:
            raise FileNotFoundError("找不到这份酒馆现装角色。")
        canonical_ref = row["sourceRef"]
        canonical_key = did if did in candidate_keys else ("src_" + sha256_text(canonical_ref)[:16])
        return {"sourceRef": canonical_ref, "dossierId": canonical_key, "label": row["name"] + "（酒馆现装）"}

    def preference_page(self, args, *, update=False):
        source = self._source_project(args)
        key = source["dossierId"] if source else args.get("dossierId")
        changes = {k: v for k, v in args.items() if k != "sourceRef"}
        if key:
            changes["dossierId"] = key
        if update and isinstance(key, str) and key.startswith("src_") and not source:
            raise ValueError("请先选择酒馆现装角色。")
        state = self.preferences.update(changes, source_project=source) if update else self.preferences.read(key)
        overrides = state["dossier_overrides"]
        projects = {}
        for did, rules in overrides.items():
            if rules:
                projects[did, "main"] = {"dossierId": did, "label": did, "overrides": rules, "accepted_exceptions": []}
        for did, record in (state.get("source_projects") or {}).items():
            projects[did, "main"] = {"overrides": overrides.get(did, {}), "accepted_exceptions": [], **record}
        for dossier in iter_dossiers(dossiers_dir=self.dossiers.dossiers_dir):
            did = dossier["dossier_id"]
            for branch, direction in [("main", dossier), *(dossier.get("branches") or {}).items()]:
                exceptions = direction.get("accepted_exceptions") or []
                if exceptions or (did, branch) in projects:
                    label = dossier["name"]
                    if branch != "main":
                        label += " · " + str(direction.get("branch_name") or branch)
                    projects[did, branch] = {"dossierId": did, "branchId": branch, "label": label,
                                             "overrides": overrides.get(did, {}) if branch == "main" else {},
                                             "accepted_exceptions": exceptions}
        for project in projects.values():
            if project["label"] == project["dossierId"]:
                try:
                    other = self._other_project_context(project["dossierId"])
                    if other:
                        project["label"] = other["name"]
                except (KeyError, ValueError, FileNotFoundError):
                    pass
        return {**state, "projectId": key, "projects": list(projects.values()),
                "active_protocol": self.dossiers.protocol_baseline()["active_protocol"]}

    def chat_preferences(self, args: dict) -> dict:
        from src.domain.memory_library import OC_ACTIONS, MemoryLibrary

        action = args.get("action", "view")
        dossier_id = args.get("dossierId")
        if action in OC_ACTIONS:
            return MemoryLibrary(self).dispatch(action, args, created_by="agent")
        if action == "set_inbox_enabled":
            from src.domain.memory_library import set_preference_pool_enabled

            return set_preference_pool_enabled(self, args["enabled"])
        if action == "view":
            return self.preference_page(args)
        if action == "source_exception":
            if not args.get("sourceRef") and not str(args.get("dossierId") or "").startswith("src_"):
                raise ValueError("请指定酒馆现装角色 sourceRef。")
            if args.get("confirmed") is not True:
                raise ValueError("记录或撤销现装角色构筑豁免前，请先取得玩家明确确认。")
            quote = exact_text(args.get("userQuote"), "玩家确认构筑豁免的原话", 3000)
            rule_id = args.get("ruleId") or args.get("rule_id")
            if not isinstance(rule_id, str) or not rule_id.strip():
                raise ValueError("请指定要豁免或撤销的规则 ruleId。")
            raw_exc_action = str(args.get("exceptionAction") or "add").strip().lower()
            exc_action = "add" if raw_exc_action in {"", "add", "accept"} else raw_exc_action
            exc_body = {
                "action": exc_action,
                "rule_id": rule_id.strip(),
                "reason": str(args.get("reason") or quote).strip(),
            }
            if args.get("scope") is not None:
                exc_body["scope"] = args["scope"]
            if args.get("topic") is not None:
                exc_body["topic"] = args["topic"]
            elif exc_action == "add":
                exc_body["topic"] = str(args.get("scope") or rule_id).strip()
            for src_key in ("sourceRef", "dossierId", "saveId", "expectedRevision"):
                if args.get(src_key) is not None:
                    exc_body[src_key] = args[src_key]
            return self.dossier_exception(exc_body)
        if action == "save_override" and args.get("sourceRef"):
            dossier_id = self._source_project(args)["dossierId"]
        if action in {"list_inbox", "upsert_inbox", "delete_inbox", "promote_inbox"}:
            from src.domain.memory_library import (
                delete_preference_inbox,
                list_preference_inbox,
                promote_preference_to_rule,
                upsert_preference_inbox,
            )

            if action == "list_inbox":
                return list_preference_inbox(self)
            if action == "upsert_inbox":
                change = {
                    k: args[k]
                    for k in ("title", "content", "enabled")
                    if k in args
                }
                if args.get("preferenceId"):
                    change["id"] = args["preferenceId"]
                return upsert_preference_inbox(self, change)
            if action == "delete_inbox":
                return delete_preference_inbox(self, str(args.get("preferenceId") or ""))
            if args.get("confirmed") is not True:
                raise ValueError("升格为正式创作准则前，请先取得玩家明确确认。")
            exact_text(args.get("userQuote"), "玩家确认升格为正式准则的原话", 3000)
            return promote_preference_to_rule(
                self,
                str(args.get("preferenceId") or ""),
                expected_revision=args.get("expectedRevision"),
            )
        if args.get("confirmed") is not True:
            raise ValueError("请先取得玩家对此项创作偏好的明确确认。")
        exact_text(args.get("userQuote"), "玩家确认偏好的原话", 3000)
        state = self.preferences.read(dossier_id)
        change = {"expectedRevision": args.get("expectedRevision", state["revision"])}
        if action == "save_rule":
            rule = {"id": args.get("ruleId"), "title": args.get("title"), "content": args.get("content"),
                    "enabled": args.get("enabled", True)}
            rules = list(state["global_custom"]["rules"])
            for index, old in enumerate(rules):
                if old["id"] == rule["id"]:
                    rules[index] = {**rule, "enabled": args.get("enabled", old["enabled"])}
                    break
            else:
                rules.append(rule)
            change["global_custom"] = {"rules": rules}
            if dossier_id:
                change["dossierId"] = dossier_id
        elif action == "save_override":
            if not dossier_id:
                raise ValueError("请指定此例外适用的档案。")
            reason, rule_id = args.get("reason"), args.get("ruleId")
            if not isinstance(reason, str) or not isinstance(rule_id, str) or not rule_id:
                raise ValueError("请指定规则并填写档案例外说明，清除时传空正文。")
            overrides = dict(state["dossier_overrides"].get(dossier_id, {}))
            if reason.strip():
                overrides[rule_id] = reason
            else:
                overrides.pop(rule_id, None)
            change.update(dossierId=dossier_id, overrides=overrides)
        else:
            raise ValueError("请选择查看、保存偏好或保存档案例外。")
        if args.get("sourceRef"):
            change["sourceRef"] = args["sourceRef"]
        return self.preference_page(change, update=True)

    def _other_project_context(self, project_id: str) -> dict | None:
        if project_id.startswith("pro_"):
            from src.domain.protagonist.store import load_protagonist

            record = load_protagonist(project_id, protagonists_dir=self.protagonists_dir)
            kind = "protagonist"
        elif project_id.startswith("exp_"):
            from src.domain.expansion.draft_store import _read_draft

            folder = self.dossiers.dossiers_dir.parent.resolve() / "expansions"
            record = _read_draft(folder, project_id.removeprefix("exp_"))
            kind = "expansion"
        else:
            return None
        return {"projectId": project_id, "kind": kind, "name": record["name"],
                "revision": record["revision"], kind: record}

    @staticmethod
    def _candidate_refs(*refs: object) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in refs:
            if not isinstance(raw, str):
                continue
            cleaned = raw.strip()
            if not cleaned:
                continue
            if cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
            m = re.fullmatch(r"([a-z_]+):file:[^:]+:(uid:(?:0|[1-9][0-9]*))", cleaned)
            if m and m[1] != "bound_worldbook":
                canon = f"{m[1]}:{m[2]}"
                if canon not in seen:
                    seen.add(canon)
                    out.append(canon)
        return out

    def _dossier_portrait_media(self, context: dict) -> tuple[dict | None, list[dict], dict]:
        from src.domain.character.character_panel import _authored_objects, _gallery, _portrait

        did = context["dossier_id"]
        name = context.get("name") or "角色"
        own_override = get_portrait_override(self.dossiers.dossiers_dir, f"dossier:{did}")
        linked_refs = self._candidate_refs(
            (context.get("tavern_binding") or {}).get("ref"),
            (context.get("tavernStatus") or {}).get("sourceRef"),
            context.get("origin_source_ref"),
        )
        linked_override = None
        for cand_ref in linked_refs:
            try:
                cand = get_portrait_override(self.dossiers.dossiers_dir, cand_ref)
                if cand.get("hasOverride"):
                    linked_override = cand
                    break
            except ValueError:
                continue

        portrait = None
        gallery: list[dict] = []
        text = context.get("formal_markdown") or ""
        if isinstance(text, str) and "<%" in text:
            profile, _, _ = _authored_objects(text)
            if profile:
                raw_portrait = _portrait(profile, name)
                if raw_portrait:
                    portrait = {
                        "url": raw_portrait.get("url"),
                        "key": raw_portrait.get("key") or portrait_key(raw_portrait.get("url")),
                        "kind": "url",
                        "title": "主立绘",
                        "alt": f"{name}立绘",
                    }
                gallery = _gallery(profile)

        if portrait is None and linked_refs:
            chars = self.tavern_characters(include_build=False)["characters"]
            matched = next((row for row in chars if row["sourceRef"] in linked_refs), None)
            if matched and (matched.get("portraitKey") or matched.get("portraitUrl")):
                portrait = {
                    "url": matched.get("portraitUrl"),
                    "key": matched.get("portraitKey") or portrait_key(matched.get("portraitUrl")) or "",
                    "kind": "url" if matched.get("portraitUrl") else "local",
                    "title": "现装立绘",
                    "alt": f"{name}立绘",
                }
            if not gallery:
                all_gal = self.installed_gallery_urls()
                urls = next((all_gal[r] for r in linked_refs if r in all_gal), ())
                for idx, url in enumerate(urls):
                    key = portrait_key(url)
                    if key:
                        gallery.append({
                            "title": "主立绘" if idx == 0 else f"立绘 {idx + 1}",
                            "sources": [{"url": url, "key": key, "kind": "url"}],
                        })

        effective_override = own_override if own_override.get("hasOverride") else linked_override
        if effective_override and effective_override.get("hasOverride") and effective_override.get("active"):
            active = effective_override["active"]
            active_key = str(active.get("portraitKey") or active.get("key") or "")
            portrait = {
                "url": active.get("url"),
                "key": active_key,
                "kind": active.get("kind"),
                "title": active.get("title") or "",
                "alt": f"{name}立绘",
            }
            raw_items = effective_override.get("items") or []
            ordered = [active, *(it for it in raw_items if it.get("id") != active.get("id"))]
            override_gallery = []
            seen_urls: set[str] = set()
            for idx, item in enumerate(ordered):
                item_url = item.get("url")
                item_key = str(item.get("portraitKey") or item.get("key") or "")
                if isinstance(item_url, str) and item_url:
                    seen_urls.add(item_url)
                override_gallery.append({
                    "title": item.get("title") or ("主立绘" if idx == 0 else f"自定义立绘 {idx + 1}"),
                    "sources": [{"url": item_url, "key": item_key, "kind": item.get("kind")}],
                })
            for photo in gallery:
                sources = [src for src in (photo.get("sources") or []) if src.get("url") not in seen_urls]
                if sources:
                    override_gallery.append({**photo, "sources": sources})
            gallery = override_gallery
        elif portrait and not gallery:
            gallery = [{
                "title": portrait.get("title") or "主立绘",
                "sources": [{"url": portrait.get("url"), "key": portrait.get("key") or "", "kind": portrait.get("kind") or "url"}],
            }]
        return portrait, gallery, own_override

    def context(self, args: dict) -> dict:
        project = self._other_project_context(args["dossierId"])
        if project is not None:
            return self._with_preferences(project, args["dossierId"])
        context = self.dossiers.context(args["dossierId"], args.get("branchId", "main"))
        text = context.get("formal_markdown")
        if isinstance(text, str) and text.strip():
            if not context.get("manuscript_needs_review"):
                context["formalContentSHA256"] = sha256_text(text)
            reading = reading_view(context["name"], text)
            if context.get("kind") == "character":
                from src.domain.character.character_panel import _authored_traits
                from src.core.scanner import extract_life_tier_and_race, parse_life_tier
                context["manuscriptSections"] = reading["sections"]
                traits, _ = _authored_traits(reading["sections"], context["name"])
                tier, _, _, _, race = extract_life_tier_and_race(text)
                context.update(lifeTier=tier or parse_life_tier(traits.get("生命层级")) or context.get("lifeTier"),
                               race=traits.get("种族") or race or context.get("race"),
                               identity=next((traits[k] for k in ("身份", "职业", "称号") if traits.get(k)), context.get("identity")),
                               traits={**(context.get("traits") or {}), **traits})
            if reading["partial"]:
                context["manuscriptReading"] = reading
            if args.get("stage") == "combat" and "<%" in text:
                from src.domain.character.character_panel import draft_skills
                context["manuscriptSkills"] = draft_skills(text)
        if context.get("kind") == "character":
            portrait, gallery, own_override = self._dossier_portrait_media(context)
            context["portrait"] = portrait
            context["gallery"] = gallery
            context["portraitOverride"] = own_override
        if isinstance(context.get("tavernStatus"), dict) and context["tavernStatus"].get("workshopManaged"):
            try:
                dossier_obj, direction_obj = self.dossiers.load_direction(args)
                inst_obj, _ = current_entry(dossier_obj, direction_obj, self.source_dlc_path)
                bind_obj = direction_obj.get("tavern_binding") or {}
                src_book = (inst_obj.filename if inst_obj else None) or bind_obj.get("source_file") or bind_obj.get("filename") or ""
                src_uid = (inst_obj.entry.get("uid") if inst_obj else None) if inst_obj else bind_obj.get("uid")
                src_title = (
                    (inst_obj.entry.get("comment") or inst_obj.entry.get("name")) if inst_obj else None
                ) or bind_obj.get("title") or context.get("name") or ""
                src_disabled = bool(inst_obj.entry.get("disable")) if inst_obj else False
                context["tavernStatus"] = {
                    **context["tavernStatus"],
                    "workshopDeliveryMode": "overlay_a",
                    "workshopSourceBook": src_book,
                    "workshopSourceUid": src_uid,
                    "workshopSourceTitle": str(src_title),
                    "workshopSourceDisabled": src_disabled,
                }
            except (OSError, ValueError, KeyError):
                context["tavernStatus"] = {
                    **context["tavernStatus"],
                    "workshopDeliveryMode": "overlay_a",
                }
        if args.get("stage") == "export":
            try:
                entry, _, export_meta = self._prepare_whole_entry_with_meta(
                    {**args, "expectedRevision": context["revision"]}
                )
                context["exportContent"] = entry["content"]
                context.update(export_meta)
            except ValueError as exc:
                context.update(exportContent=None, exportContentError=str(exc))
        if "lastChangeSummary" not in context and isinstance(context.get("last_change_summary"), dict):
            context["lastChangeSummary"] = context["last_change_summary"]
        return self._with_preferences(context, args["dossierId"])

    def worldlines(self, args: dict | None = None) -> dict:
        from src.domain.character.character_panel import list_worldlines

        params = args or {}
        return list_worldlines(
            service=self,
            char_name=params.get("name"),
            source_ref=params.get("sourceRef") or params.get("refId"),
            dossier_id=params.get("dossierId"),
        )

    def character_books(self):
        config = load_config()
        if self.source_dlc_path:
            books = [("primary_dlc", self.source_dlc_path, False)]
        else:
            paths = get_source_paths(config)
            from src.core.worldbook_discovery import attached_content_paths
            books = [(role, path, path != paths.get(role))
                     for role in ("primary_dlc", "official_worldbook", "char_archive_book")
                     for path in current_source_books(role, None, config, None)]
            books.extend(("bound_worldbook", path, True) for path in attached_content_paths(config))
        return config, books

    def installed_portraits(self) -> dict[str, str]:
        portraits = installed_character_portraits(*self.character_books())
        for target, ov in all_portrait_overrides(self.dossiers.dossiers_dir).items():
            active = ov.get("active") if isinstance(ov, dict) else None
            if not isinstance(active, dict):
                continue
            kind = active.get("kind")
            if kind == "url":
                url = active.get("url")
                if isinstance(url, str) and _portrait_url(url) is not None:
                    portraits[target] = url
            elif kind == "local":
                pkey = str(active.get("portraitKey") or active.get("key") or "").strip()
                if re.fullmatch(r"[a-f0-9]{64}", pkey):
                    portraits[target] = f"http://127.0.0.1:{self.port}/api/studio/portrait?key={pkey}&variant=full"
        return portraits

    def installed_gallery_urls(self) -> dict[str, tuple[str, ...]]:
        from src.domain.knowledge_base import installed_character_gallery_urls

        gallery = installed_character_gallery_urls(*self.character_books())
        for target, ov in all_portrait_overrides(self.dossiers.dossiers_dir).items():
            ext = [u for u in (ov.get("externalUrls") or ()) if _portrait_url(u) is not None]
            if ext:
                existing = gallery.get(target, ())
                gallery[target] = tuple(dict.fromkeys([*ext, *existing]))
        return gallery

    def tavern_characters(self, *, include_build: bool = True) -> dict:
        from src.domain.character.character_panel import primary_chat_identity
        from src.protocol.combat_guardrail import _panel_tier

        config, books = self.character_books()
        chat = resolve_active_chat(get_source_paths(config)) if include_build and not self.source_dlc_path else None
        relations, _, _ = primary_chat_identity(chat)
        baseline = cache(self.dossiers.protocol_baseline)
        items = installed_character_shortcuts(config, books, include_build=include_build, save_relations=relations,
                                             tier_for_level=lambda level: _panel_tier(level, baseline()))
        overrides = all_portrait_overrides(self.dossiers.dossiers_dir)
        for item in items:
            item["url"] = view_url(port=self.port, sourceRef=item["sourceRef"], panelFrom="entry")
            ov = overrides.get(item["sourceRef"])
            if ov and ov.get("active"):
                active = ov["active"]
                item["portraitUrl"] = active.get("url")
                item["portraitKey"] = active.get("portraitKey")
                item["hasPortraitOverride"] = True
            else:
                item["hasPortraitOverride"] = False
        return {"characters": items}

    @staticmethod
    def _dossier_origin(status: dict, character: dict) -> str | None:
        ref = status.get("sourceRef")
        if ref:
            return "local" if character.get("sourceRef") == ref and character.get("ownership") == "original" else "dlc"
        return None if status.get("reason") == "ambiguous_source" else "local"

    def dossier_catalog(self, query: str = "") -> dict:
        catalog = self.dossiers.list(query)
        overrides = all_portrait_overrides(self.dossiers.dossiers_dir)
        origin_refs = {
            d["dossier_id"]: d.get("origin_source_ref")
            for d in iter_dossiers(dossiers_dir=self.dossiers.dossiers_dir)
            if d.get("origin_source_ref")
        }
        characters = {}
        if any(
            row.get("tavernStatus", {}).get("sourceRef") or row.get("dossier_id") in origin_refs
            for row in catalog["dossiers"]
        ):
            characters = {row["sourceRef"]: row for row in self.tavern_characters(include_build=False)["characters"]}
        for row in catalog["dossiers"]:
            did = row["dossier_id"]
            status = row["tavernStatus"]
            cand_refs = self._candidate_refs(status.get("sourceRef"), origin_refs.get(did))
            character = next((characters[r] for r in cand_refs if r in characters), {})
            row["originKind"] = self._dossier_origin(status, character)
            own_ov = overrides.get(f"dossier:{did}")
            if own_ov and own_ov.get("active"):
                active = own_ov["active"]
                row["portraitUrl"] = active.get("url")
                row["portraitKey"] = active.get("portraitKey")
                row["hasPortraitOverride"] = True
            elif character and (character.get("portraitUrl") or character.get("portraitKey")):
                row["portraitUrl"] = character.get("portraitUrl")
                row["portraitKey"] = character.get("portraitKey")
                row["hasPortraitOverride"] = bool(character.get("hasPortraitOverride"))
            else:
                row["portraitUrl"] = None
                row["portraitKey"] = None
                row["hasPortraitOverride"] = False
        return catalog

    def home_overview(self) -> dict:
        """动态双世界首页只读轻量聚合与精选立绘池（零写入，全容错兼容纯官书最小安装）。"""
        from src.domain.studio.home_summary import build_home_overview

        return build_home_overview(self)

    def find_dossier_by_source(
        self,
        source_ref: str,
        *,
        char_name: str | None = None,
        content_sha256: str | None = None,
    ) -> dict | None:
        from src.domain.character.character_panel import resolve_linked_dossier

        return resolve_linked_dossier(
            self.dossiers.dossiers_dir,
            source_ref,
            char_name=char_name,
            content_sha256=content_sha256,
        )

    @staticmethod
    def _source_lock_reason(dossier, direction):
        protected, reason = is_protected_oc({"character_name": dossier.get("name")})
        if protected or dossier.get("protected") or (direction.get("tavern_binding") or {}).get("protected"):
            return "受保护角色已加锁。" + reason
        return ""

    @classmethod
    def _require_editable_source(cls, dossier, direction):
        if reason := cls._source_lock_reason(dossier, direction):
            raise ValueError(reason)

    def delete_dossier_draft(self, body: dict, *, enforce_protected: bool = False) -> dict:
        dossier_id = str(body.get("dossierId") or "").strip()
        if not dossier_id:
            raise ValueError("请指定要删除的角色档案。")
        if body.get("confirmed") is not True:
            raise ValueError("删除本地角色草稿前，请先明确确认。")
        expected_revision = body.get("expectedRevision")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("请提供档案当前的 expectedRevision 以防并发误删。")
        dossier = load_dossier(dossier_id, dossiers_dir=self.dossiers.dossiers_dir, expected_revision=expected_revision)
        # 删除本地草稿绝不触碰酒馆只读原件，解除对受保护角色草稿的误拦截（WO-68）
        delete_dossier(
            dossier_id,
            dossiers_dir=self.dossiers.dossiers_dir,
            expected_revision=expected_revision,
        )
        assets_root = resolve_local_path(self.dossiers.dossiers_dir / "assets")
        assets_dir = resolve_local_path(assets_root / dossier_id)
        try:
            if assets_dir.parent == assets_root:
                checked = assert_writable_path(assets_dir)
                fs_dir = filesystem_path(checked)
                if fs_dir.is_dir() and not any(fs_dir.iterdir()):
                    fs_dir.rmdir()
        except (OSError, ValueError, RuntimeError):
            pass
        try:
            reset_portrait_override(self.dossiers.dossiers_dir, f"dossier:{dossier_id}")
        except (OSError, ValueError, RuntimeError):
            pass
        return {"deleted": True, "dossierId": dossier_id}

    def open_dossier_from_source(self, body: dict) -> dict:
        from src.core.scanner import extract_life_tier_and_race
        from src.domain.character.character_panel import _authored_objects, _authored_traits, character_name_from_title
        from src.protocol.combat_guardrail import has_combat_content
        from src.protocol.dossier_guardrail import check_dossier_revision

        source_ref = str(body.get("sourceRef") or "").strip()
        if not source_ref:
            raise ValueError("请指定要开启修订的酒馆现装角色 sourceRef。")
        force_new = bool(body.get("forceNew", False))
        if not force_new:
            existing = self.find_dossier_by_source(source_ref)
            if existing is not None:
                return {
                    "dossierId": existing["dossierId"],
                    "created": False,
                    "name": existing["name"],
                    "sourceRef": source_ref,
                    "url": f"/?{urlencode({'dossier': existing['dossierId']})}",
                }

        paths = (
            {"primary_dlc": self.source_dlc_path}
            if self.source_dlc_path and source_ref.startswith("primary_dlc:uid:")
            else None
        )
        role, filename, _, entry = worldbook_entry(source_ref, source_paths=paths)
        if role == "candlc_framework":
            raise ValueError("《更复杂与全面的战斗协议》条目仅供只读引用，请选择具体角色条目。")
        content = entry.get("content")
        if not isinstance(content, str):
            content = str(content or "")
        content_sha = sha256_text(content)
        title = str(entry.get("comment") or entry.get("name") or "")

        from src.core.scanner import guess_entry_type
        from src.domain.knowledge_base import classify_role_tagged_entry
        is_event = (guess_entry_type(title) == "事件" or classify_role_tagged_entry(title, content) == "event"
                    or re.search(r"<event(?:\s|>)", content, re.I) is not None)
        custom_name = body.get("name")
        if custom_name is not None and str(custom_name).strip():
            char_name = exact_text(str(custom_name).strip(), "角色名", 160).strip()
        else:
            matched_row = next(
                (row for row in self.tavern_characters(include_build=False)["characters"] if row["sourceRef"] == source_ref),
                None,
            )
            profile_obj, _, _ = _authored_objects(content) if "<%" in content else ({}, {}, {})
            char_name = (
                (matched_row.get("name") if matched_row else None)
                or (profile_obj.get("characterName") if isinstance(profile_obj.get("characterName"), str) else None)
                or character_name_from_title(title, role)
                or entry_name(title)
                or "未命名角色"
            ).strip()

        if not force_new:
            existing = self.find_dossier_by_source(source_ref, char_name=char_name, content_sha256=content_sha)
            if existing is not None:
                return {
                    "dossierId": existing["dossierId"],
                    "created": False,
                    "name": existing["name"],
                    "sourceRef": source_ref,
                    "url": f"/?{urlencode({'dossier': existing['dossierId']})}",
                }

        reading = reading_view(title or char_name, content)
        traits, _ = _authored_traits(reading["sections"], char_name)
        ext_tier, _, _, _, ext_race = extract_life_tier_and_race(content)
        tagline_parts: list[str] = []
        race = traits.get("种族") or ext_race
        if isinstance(race, str) and race.strip():
            tagline_parts.append(race.strip())
        identity_desc = traits.get("身份") or traits.get("职业") or traits.get("称号")
        if isinstance(identity_desc, str) and identity_desc.strip():
            tagline_parts.append(identity_desc.strip())
        tier_val = traits.get("生命层级") or (f"第{ext_tier}层级" if ext_tier else None)
        if isinstance(tier_val, str) and tier_val.strip():
            tagline_parts.append(tier_val.strip())
        tagline = " · ".join(tagline_parts)[:120] if tagline_parts else f"基于酒馆现装「{char_name}」"

        combat_enabled = not is_event and bool(has_combat_content(content, {}))
        literal = "<%" in content

        initial_payload = {**(body.get("data") or {}), **body} if isinstance(body.get("data"), dict) else body
        raw_content = (
            initial_payload.get("content")
            if initial_payload.get("content") is not None
            else (
                initial_payload.get("manuscript")
                if initial_payload.get("manuscript") is not None
                else initial_payload.get("formal_markdown")
            )
        )
        raw_edits = initial_payload.get("edits")
        raw_draft = (
            initial_payload.get("structuredDraft")
            if initial_payload.get("structuredDraft") is not None
            else initial_payload.get("structured_draft")
        )
        raw_event_graph = (
            initial_payload.get("eventGraph")
            if initial_payload.get("eventGraph") is not None
            else initial_payload.get("event_graph")
        )
        has_init_content = isinstance(raw_content, str) and bool(raw_content.strip())
        has_init_edits = isinstance(raw_edits, list) and len(raw_edits) > 0
        has_init_draft = isinstance(raw_draft, dict) and bool(raw_draft)
        has_init_ev = isinstance(raw_event_graph, dict) and bool(raw_event_graph)
        if has_init_content or has_init_edits:
            from src.core.text_edits import ensure_exclusive_content_edits

            ensure_exclusive_content_edits(
                has_init_content,
                has_init_edits,
                content_field="content/manuscript",
                edits_field="edits",
            )
        has_initial_changes = has_init_content or has_init_edits or has_init_draft or has_init_ev

        dossier = draft_dossier(
            char_name,
            tagline=tagline,
            standalone_generic=True,
            combat_enabled=combat_enabled,
            record_initial_version=False,
        )
        dossier["formal_markdown"] = content
        if is_event:
            from src.domain.event.event_builder import extract_event_graph
            dossier["kind"] = "event"
            dossier["worldbook_fields"] = {k: v for k, v in entry.items() if k not in {"content", "uid"}}
            dossier["event_graph"] = extract_event_graph(int(entry["uid"]), title, entry.get("key"), content)
        else:
            dossier.update(lifeTier=ext_tier, race=race, identity=identity_desc, traits=traits)
        if literal:
            dossier["worldbook_body_literal"] = True
        from src.domain.character.lineage_engine import build_source_lineage_origin

        origin_label = "官方原件基线" if role in _REFERENCE_ONLY else "酒馆原件"
        lineage_origin, lineage_anchor_entry = build_source_lineage_origin(
            source_ref,
            name=char_name,
            content=content,
            content_sha256=content_sha,
            label=origin_label,
        )
        dossier["lineage_origin"] = lineage_origin
        dossier.setdefault("lineage_anchors", {}).update(lineage_anchor_entry)

        if role not in _REFERENCE_ONLY:
            binding, _ = capture_binding(source_ref, content_sha, self.source_dlc_path)
            dossier["tavern_binding"] = self._attach_base_snapshot(binding, entry, filename, content_sha)
        else:
            dossier["origin_source_ref"] = source_ref
            dossier["origin_source_label"] = f"{SOURCE_LABELS.get(role, '官方世界书')} · {filename}"
            dossier["origin_source_name"] = char_name
            dossier["origin_content_sha256"] = content_sha

        source_state = self.source_project_state(source_ref)
        inherited_exceptions = [
            dict(row) for row in (source_state.get("accepted_exceptions") or []) if isinstance(row, dict)
        ]
        if inherited_exceptions:
            dossier["accepted_exceptions"] = inherited_exceptions

        if has_initial_changes:
            if has_init_content:
                dossier["formal_markdown"] = exact_text(raw_content, "初始正文")
                dossier.pop("worldbook_body_literal", None)
                dossier["manuscript_needs_review"] = False
            elif has_init_edits:
                from src.core.text_edits import apply_text_edits

                expected_sha = initial_payload.get("expectedEntrySHA256") or initial_payload.get("expected_sha256")
                patched, _ = apply_text_edits(
                    content,
                    raw_edits,
                    expected_sha256=str(expected_sha).strip() if isinstance(expected_sha, str) and expected_sha.strip() else None,
                )
                dossier["formal_markdown"] = patched
                dossier["manuscript_needs_review"] = False

            if has_init_draft:
                from src.domain.studio_scripts import review_script_proposal

                if not dossier.get("combat_enabled") and initial_payload.get("combatEnabled") is not False:
                    dossier["combat_enabled"] = True
                seed_draft = dict(raw_draft)
                if ext_tier is not None and "lifeTier" not in seed_draft:
                    seed_draft["lifeTier"] = ext_tier
                draft_key, draft_payload = review_script_proposal(
                    {**dossier, "name": char_name, "combat_enabled": True},
                    "character_script",
                    json.dumps(seed_draft, ensure_ascii=False),
                )
                dossier[draft_key] = draft_payload

            if has_init_ev:
                from src.domain.studio_scripts import review_script_proposal

                ev_key, ev_payload = review_script_proposal(
                    {**dossier, "name": char_name, "combat_enabled": bool(dossier.get("combat_enabled"))},
                    "event_graph",
                    json.dumps(raw_event_graph, ensure_ascii=False),
                )
                dossier[ev_key] = ev_payload

            init_reason = str(initial_payload.get("reason") or f"基于酒馆现装「{char_name}」开启修订").strip()
            _record_version(dossier, init_reason, parent_version_id="__origin__")
            first = dossier["versions"][0]
            first["parent_version_id"] = "__origin__"
            dossier.setdefault("version_parents", {})[first["version_id"]] = "__origin__"
            first.update({key: deepcopy(dossier[key]) for key in ("kind", "event_graph", "worldbook_fields", "lifeTier", "race", "identity", "traits") if key in dossier})
            first["formal_markdown"] = dossier["formal_markdown"]
            first["combat_enabled"] = bool(dossier.get("combat_enabled"))
            if dossier.get("worldbook_body_literal"):
                first["worldbook_body_literal"] = True
            else:
                first.pop("worldbook_body_literal", None)
            if "tavern_binding" in dossier:
                first["tavern_binding"] = dict(dossier["tavern_binding"])
            if inherited_exceptions:
                first["accepted_exceptions"] = [dict(row) for row in inherited_exceptions]
            compliance = check_dossier_revision(dossier, self.dossiers.protocol_baseline)
            if compliance is not None:
                first["compliance"] = compliance
        else:
            dossier["versions"] = []
            dossier["active_version_id"] = None
            dossier["version_parents"] = {}
            dossier["edit_version"] = "酒馆现装基线"

        save_dossier(dossier, dossiers_dir=self.dossiers.dossiers_dir, new=True, combat_prechecked=True)
        preflight = None
        first_vid = dossier["versions"][0]["version_id"] if dossier.get("versions") else None
        try:
            from src.domain.dossier.dossier_store import attach_version_preflight
            from src.simulation.consistency_playtest import preflight_single_entry

            preflight = preflight_single_entry(
                self.dossiers.dossiers_dir,
                dossier,
                dossier,
                self.dossiers.protocol_baseline(),
                source_dlc_path=self.source_dlc_path,
            )
            attach_version_preflight(
                dossier["dossier_id"],
                "main",
                first_vid,
                preflight,
                dossiers_dir=self.dossiers.dossiers_dir,
            )
        except Exception:
            preflight = None
        return {
            "dossierId": dossier["dossier_id"],
            "created": True,
            "name": dossier["name"],
            "sourceRef": source_ref,
            "versionId": first_vid,
            "edit_version": dossier_edit_version(dossier),
            "url": f"/?{urlencode({'dossier': dossier['dossier_id']})}",
            "viewURL": view_url(dossier["dossier_id"], port=self.port),
            **({"preflight": preflight} if preflight is not None else {}),
        }

    def bind_dossier_source(self, body: dict, *, enforce_protected: bool = False) -> dict:
        dossier_id = str(body.get("dossierId") or "").strip()
        if not dossier_id:
            raise ValueError("请指定要绑定来源的角色档案。")
        branch_id = str(body.get("branchId") or "main").strip() or "main"
        expected_revision = body.get("expectedRevision")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("请提供档案当前的 expectedRevision。")
        raw_ref = body.get("sourceRef")
        source_ref = raw_ref.strip() if isinstance(raw_ref, str) else ""

        dossier = load_dossier(
            dossier_id,
            dossiers_dir=self.dossiers.dossiers_dir,
            expected_revision=expected_revision,
        )
        direction = _direction(dossier, branch_id)
        # 绑定/解绑本地草稿对照来源绝不修改酒馆原件，解除对受保护角色的误拦截（WO-68）

        if source_ref:
            paths = (
                {"primary_dlc": self.source_dlc_path}
                if self.source_dlc_path and source_ref.startswith("primary_dlc:uid:")
                else None
            )
            role, filename, _, entry = worldbook_entry(source_ref, source_paths=paths)
            if role == "official_worldbook":
                raise ValueError("官方世界书条目仅供只读参考，不可绑定为原条覆盖目标；如需以官方角色为基底修订，请导出为独立条目或合集。")
            if role in _REFERENCE_ONLY:
                raise ValueError("只读参考条目不可绑定为原条覆盖目标。")
            content = entry.get("content") if isinstance(entry.get("content"), str) else ""
            content_sha = sha256_text(content)
            binding, _ = capture_binding(source_ref, content_sha, self.source_dlc_path)
            direction["tavern_binding"] = self._attach_base_snapshot(binding, entry, filename, content_sha)
            for key in ("origin_source_ref", "origin_source_label", "origin_source_name", "origin_content_sha256"):
                direction.pop(key, None)
                dossier.pop(key, None)
            _record_version(direction, f"绑定酒馆现装来源「{binding['title']}」", confirmed_by_user=True)
            bound = True
            ref_out = binding["ref"]
        else:
            direction.pop("tavern_binding", None)
            for key in ("origin_source_ref", "origin_source_label", "origin_source_name", "origin_content_sha256"):
                direction.pop(key, None)
                dossier.pop(key, None)
            _record_version(direction, "解除酒馆现装来源绑定", confirmed_by_user=True)
            bound = False
            ref_out = None

        save_dossier(dossier, dossiers_dir=self.dossiers.dossiers_dir)
        status = compare_entry(dossier, direction, self.source_dlc_path)
        return {
            "bound": bound,
            "dossierId": dossier_id,
            "sourceRef": ref_out,
            "revision": dossier["revision"],
            "tavernStatus": status,
        }

    def player_portraits(self) -> dict[str, dict]:
        from src.domain.character.character_panel import primary_chat_identity
        from src.core.portrait_cache import local_persona_portrait

        if self.source_dlc_path:
            return {}
        paths = get_source_paths(load_config())
        persona = local_persona_portrait(paths["live_data_root"], paths.get("settings_file"))
        if persona is None:
            return {}
        _, saved_name, message_names = primary_chat_identity(resolve_active_chat(paths))
        names = dict.fromkeys(name for name in ("玩家主角", persona.username, saved_name) if name)
        # Older saves may omit 主角.姓名. Accept one previous player-turn name only when
        # the current persona is also an author in this same chat.
        authors = {_normalized_character_name(name): name for name in sorted(message_names)}
        if not saved_name and persona.username and len(authors) == 2 and _normalized_character_name(persona.username) in authors:
            names.update(dict.fromkeys(authors.values()))
        return {_normalized_character_name(name): {"name": name, "portraitKey": persona.key,
                                                   "portraitUrl": None, "sourceRef": None} for name in names}

    def optional_context(self, args: dict) -> dict:
        return self.context(args) if args.get("dossierId") else {}

    @property
    def showcase_cache(self) -> Path:
        return self.dossiers.dossiers_dir.parent / "cache" / "showcase"

    @staticmethod
    def _report_block_id(block: dict) -> str:
        return sha256_text(json.dumps(block, ensure_ascii=False, allow_nan=False, sort_keys=True))

    def _read_report_blocks(self, path: Path) -> dict[str, dict]:
        from src.simulation.battle_simulation import validate_custom_block

        try:
            saved = json.loads(path.read_bytes())
        except FileNotFoundError:
            return {}
        if not isinstance(saved, dict):
            raise ValueError("积木库文件格式不正确。")
        items = {}
        for key, block in saved.items():
            normalized = validate_custom_block(block)
            if self._report_block_id(normalized) != key:
                raise ValueError("积木库的模板标识与内容不一致。")
            items[key] = normalized
        return items

    def report_blocks(self) -> dict:
        path = filesystem_path(assert_writable_path(self.report_blocks_path))
        return {"items": [{"id": key, "block": block} for key, block in self._read_report_blocks(path).items()]}

    def save_report_block(self, args: dict) -> dict:
        from src.simulation.battle_simulation import validate_custom_block

        block = validate_custom_block(args.get("block"))
        key = self._report_block_id(block)
        path = filesystem_path(assert_writable_path(self.report_blocks_path))
        with _dossier_write_lock(path.parent):
            items = self._read_report_blocks(path)
            if key not in items:
                items[key] = block
                _atomic_write(path, json.dumps(items, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8"))
        return {"id": key, "block": block}

    def delete_report_block(self, args: dict) -> dict:
        key = args.get("id")
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ValueError("积木标识无效。")
        path = filesystem_path(assert_writable_path(self.report_blocks_path))
        with _dossier_write_lock(path.parent):
            items = self._read_report_blocks(path)
            if key not in items:
                raise FileNotFoundError("积木库中没有这项模板。")
            del items[key]
            _atomic_write(path, json.dumps(items, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8"))
        return {"id": key}

    def _tactics_sources(self, *, include_saved=False):
        from src.domain.character.character_panel import _save_snapshot
        from src.protocol.combat_guardrail import _panel_level, _panel_text, role_tier
        from src.protocol.dossier_guardrail import _combat_fields
        from src.simulation.gambit_engine import _profile_forms
        from src.domain.knowledge_base import _worldbook_rows

        sources = {}
        config, books = self.character_books()
        paths = get_source_paths(config)
        if not self.source_dlc_path and (official := paths.get("official_worldbook")):
            books.append(("official_worldbook", official, False))
        chats = {} if self.source_dlc_path else paths
        active_chat = resolve_active_chat(chats)
        snapshot = _save_snapshot(active_chat, None, None) if active_chat else None
        relations = {name: value for name, value in (snapshot[0].items() if snapshot else ())
                     if isinstance(value, dict) and isinstance(name, str) and name}
        save_label = f"当前存档第 {snapshot[1]} 行" if snapshot else "当前存档"
        installed_names = set()
        entries = {}
        for role, path, use_file in books:
            try:
                rows = _worldbook_rows(path)
            except (OSError, ValueError):
                continue
            prefix = f"{role}:file:{path.name}" if use_file else role
            for index, item in enumerate(rows):
                if isinstance(item, dict) and not item.get("disable"):
                    entries[f"{prefix}:uid:{item.get('uid', index)}"] = (path.name, item.get("content") or "")
        overrides = all_portrait_overrides(self.dossiers.dossiers_dir)
        for row in installed_character_shortcuts(config, books, include_build=True):
            ref = row["sourceRef"]
            book, source_text = entries.get(ref, ("", ""))
            name = re.split(r"[（(]", row["name"], maxsplit=1)[0].strip()
            saved = relations.get(name, {})
            panel = _panel_text(source_text)
            level = _panel_level(panel) or row.get("panelLevel")
            tier = row.get("lifeTier") or self._tactics_tier(panel.get("lifeTier"), level) or role_tier(saved)
            if not tier or not (row.get("skillCount") or any(panel.get("attributes", {}).values()) or saved.get("技能")
                                or saved.get("属性") or any(panel.get("resources", {}).values())):
                continue
            forms, _ = _profile_forms({}, source_text)
            matches = re.findall(r'["「“]([^"「“\]\s]{1,16}(?:形|型|态|体|模式|式))限定["」”]', source_text)
            forms = list(dict.fromkeys([*forms, *matches]))
            save_ref = f"primary_chat:actor:{name}"
            identity = {**row, "lifeTier": tier, "forms": forms, "sourceFile": book,
                        **({"savedSourceRef": save_ref} if saved else {})}
            ov = overrides.get(ref)
            if ov and ov.get("active"):
                identity["portraitUrl"] = ov["active"].get("url")
                identity["portraitKey"] = ov["active"].get("portraitKey")
            elif ref.startswith("official_worldbook:"):
                identity.pop("portraitKey", None)
            installed_names.add(name)
            from_save = saved if not row.get("skillCount") else None
            save_source = ({"sourceFile": active_chat.name, "baseSourceFile": book, "saveLine": snapshot[1]}
                           if saved else {})
            actual = {**identity, **save_source} if from_save else identity
            sources[ref] = (actual, source_text, from_save, save_label if from_save else row["sourceLabel"])
            if saved and include_saved:
                sources[save_ref] = ({**identity, **save_source, "sourceRef": save_ref, "sourceLabel": save_label},
                                     source_text, saved, save_label)
        for name, saved in relations.items():
            if name in installed_names:
                continue
            tier = role_tier(saved) or self._tactics_tier(None, saved.get("等级"))
            if tier and (saved.get("属性") or saved.get("技能")):
                ref = f"primary_chat:actor:{name}"
                protected, _ = is_protected_oc({"character_name": name}, config)
                identity = {"sourceRef": ref, "name": name, "lifeTier": tier, "forms": [], "sourceLabel": save_label,
                            "sourceFile": active_chat.name, "saveLine": snapshot[1],
                            "ownership": "original" if protected else "dlc"}
                sources[ref] = (identity, "", saved, save_label)
        from src.core.scanner import extract_life_tier_and_race
        from src.domain.character.character_panel import _authored_objects

        for dossier in iter_dossiers(dossiers_dir=self.dossiers.dossiers_dir):
            for branch, direction in [("main", dossier), *(dossier.get("branches") or {}).items()]:
                if _catalog_kind(direction) != "character":
                    continue
                content, draft = _combat_fields(direction)
                panel = _panel_text(content)
                authored_profile, authored_skills, _ = _authored_objects(content) if isinstance(content, str) and "<%" in content else ({}, {}, {})
                has_ejs_combat = bool(
                    authored_skills
                    or (isinstance(authored_profile, dict) and (authored_profile.get("attributes") or authored_profile.get("resources")))
                )
                tier = (
                    role_tier(draft)
                    or role_tier(direction)
                    or self._tactics_tier(panel.get("lifeTier"), _panel_level(panel))
                    or (self._tactics_tier(authored_profile.get("lifeTier"), authored_profile.get("level")) if isinstance(authored_profile, dict) else None)
                    or (extract_life_tier_and_race(content)[0] if has_ejs_combat and isinstance(content, str) else None)
                )
                if not tier or not (
                    any(panel.get("attributes", {}).values())
                    or any(panel.get("resources", {}).values())
                    or has_ejs_combat
                    or any(key in draft for key in ("attributes", "属性", "skills", "技能", "resources", "资源"))
                ):
                    continue
                ref = f"dossier:{dossier['dossier_id']}:{branch}"
                name = dossier["name"]
                label = f"本地编辑稿 · {direction.get('branch_name') or '主线'}"
                forms, _ = _profile_forms(draft, content)
                versions = direction.get("versions") or []
                active_vid = direction.get("active_version_id")
                active_ver = next((v for v in versions if v.get("version_id") == active_vid), versions[-1] if versions else None)
                row = {"sourceRef": ref, "name": name, "lifeTier": tier, "forms": list(forms), "sourceLabel": label,
                       "ownership": "original",
                       "versionId": active_ver["version_id"] if active_ver else None,
                       "version": active_ver.get("edit_version") if active_ver else None}
                own_ov = overrides.get(f"dossier:{dossier['dossier_id']}")
                if own_ov and own_ov.get("active"):
                    row["portraitUrl"] = own_ov["active"].get("url")
                    row["portraitKey"] = own_ov["active"].get("portraitKey")
                sources[ref] = (row, content, draft, label)
        return sources

    @staticmethod
    def _tactics_tier(text, level):
        if type(level) in (int, float) and 1 <= level <= 25:
            return min(7, (int(level) - 1) // 4 + 1)
        match = re.match(r"(?:第)?([一二三四五六七1-7])(?=层|\s|$)", text or "") if isinstance(text, str) else None
        if match:
            digit = match[1]
            return int(digit) if digit.isascii() else "零一二三四五六七".index(digit)
        return None

    def tactics_actors(self):
        from src.simulation.gambit_engine import CONDITIONS

        return {"actors": [row for row, _, _, _ in self._tactics_sources().values()],
                "conditions": [{"id": key, "label": label} for key, label in CONDITIONS.items()]}

    def _tactics_resolver(self):
        from src.protocol.combat_guardrail import _panel_level, _panel_text, revision_board, role_tier
        from src.protocol.dossier_guardrail import _combat_fields
        from src.simulation.gambit_engine import _profile_forms, build_profile

        sources = self._tactics_sources(include_saved=True)
        baseline = self.dossiers.protocol_baseline()

        @cache
        def resolve(ref, form, version_id=None):
            if version_id is not None:
                if not ref.startswith("dossier:"):
                    raise ValueError("指定历史版本时须使用本地档案来源。")
                _, did, branch = ref.split(":", 2)
                dossier, _ = self.dossiers.load_direction({"dossierId": did, "branchId": branch})
                revision = self.dossiers.version(did, version_id, branch)
                content, draft = _combat_fields(revision)
                panel = _panel_text(content)
                tier = role_tier(draft) or role_tier(revision) or self._tactics_tier(panel.get("lifeTier"), _panel_level(panel))
                if not tier:
                    raise ValueError("所选历史版本缺少可用战斗面板。")
                label = f"本地编辑稿 · {revision['edit_version']}"
                forms, _ = _profile_forms({}, content)
                row = {"sourceRef": ref, "name": dossier["name"], "lifeTier": tier, "forms": list(forms),
                       "versionId": version_id, "version": revision["edit_version"]}
            else:
                if ref not in sources:
                    raise FileNotFoundError("没有找到具备战斗数据的角色。")
                row, content, draft, label = sources[ref]
            if label.startswith("当前存档"):
                board_content = ""
            else:
                board_content = content
            board, _ = revision_board(row["name"], label, board_content, baseline,
                                      {"lifeTier": row["lifeTier"]}, draft)
            plan = board["plans"][0] if board["plans"] else {}
            if "level" not in plan and (match := re.search(r"生命层级\s*[:：][^\n]{0,85}?\bLv\.?\s*(\d+)", content, re.I)):
                plan["level"] = int(match[1])
            digest = sha256_text(json.dumps({"content": content, "data": draft}, ensure_ascii=False, sort_keys=True))
            provenance = {key: row[key] for key in ("sourceFile", "baseSourceFile", "saveLine", "versionId", "version")
                          if row.get(key) is not None}
            provenance.update(label=label, contentSHA256=sha256_text(content), panelSHA256=digest)
            return build_profile({**row, "provenance": provenance}, plan, tier=row["lifeTier"], source_text=content,
                                 form=form, source_label=label, baseline=baseline)

        return resolve

    def tactics_actor(self, ref, form=None, version_id=None):
        from src.simulation.gambit_engine import profile_data

        return profile_data(self._tactics_resolver()(ref, form, version_id))

    def tactics_simulate(self, args, *, prior_report=None, replaced=(), previous_key=None, differences=None,
                         retain_recipe=False):
        from copy import deepcopy

        from src.simulation.gambit_engine import simulate
        from src.domain.studio_showcase import present_tactics
        from src.simulation.tactical_report import protocol_stamp, report_description

        save = args.get("saveToCabinet", True)
        if type(save) is not bool:
            raise ValueError("保存至战报柜须用布尔值。")
        resolver = self._tactics_resolver()
        baseline = self.dossiers.protocol_baseline()
        changes = differences if differences is not None else []
        if prior_report:
            prior_protocol = prior_report["comparison"]["protocol"]
            active = protocol_stamp(baseline)
            if active != prior_protocol:
                changes.append({"field": "协议或推演实现", "before": prior_protocol, "after": active})
            pinned = {}
            previous = {row["id"]: row for row in prior_report["simulation"]["participants"]}
            for members in args["teams"].values():
                for member in members:
                    identity = member["id"]
                    old_actor = previous[identity]
                    ref, form, revision = (member.get(key) for key in ("sourceRef", "form", "versionId"))
                    profile = resolver(ref, form, revision)
                    source = profile.provenance
                    old_source = old_actor["provenance"]
                    if identity not in replaced and source.get("panelSHA256") != old_source.get("panelSHA256"):
                        raise DossierConflict(f"「{old_actor['name']}」的先前面板已无法确认。请明确选择替换版本后再跑。")
                    if identity in replaced and source != old_source:
                        changes.append({"field": f"{old_actor['name']}参战来源", "before": old_source, "after": source})
                    pinned[(ref, form, revision)] = profile
            get_profile = lambda ref, form, revision=None: pinned[(ref, form, revision)]
        else:
            get_profile = resolver
        from src.simulation.battle_skill_glossary import battle_glossary_receipt

        title, simulation = simulate(args, get_profile)
        report = {"title": title, "createdAt": datetime.now(timezone.utc).isoformat(),
                  "origin": "tactics", "simulation": simulation}
        if retain_recipe:
            report["comparison"] = report_description(args, simulation, baseline, previous=previous_key, differences=changes)
            recipe = deepcopy({key: value for key, value in args.items() if key != "saveToCabinet"})
            recipe.update(seed=simulation["seedRange"]["start"], games=simulation["strategies"][0]["battles"],
                          focusId=simulation["focusId"])
            report["replayRecipe"] = recipe
        glossary_receipt = battle_glossary_receipt(self, report, freeze=True)
        result = present_tactics(report, port=self.port, cache=self.showcase_cache) if save else {
            "viewURL": view_url(port=self.port, view="report"),
        }
        return {**result, **glossary_receipt, "report": report, "simulation": simulation}

    def dossier_exception(self, body: dict) -> dict:
        from src.protocol.dossier_guardrail import human_exception_change

        if body.get("sourceRef") or str(body.get("dossierId") or "").startswith("src_"):
            source = self._source_project(body)
            if not source:
                raise ValueError("请选择酒馆现装角色。")
            state = self.preferences.change_source_exception(source, body)
            records = (state.get("source_projects", {}).get(source["dossierId"]) or {}).get("accepted_exceptions", [])
            try:
                showcase_args = {"view": "build", "sourceRef": source["sourceRef"]}
                if body.get("saveId") is not None and str(body.get("saveId")).strip():
                    showcase_args["saveId"] = body["saveId"]
                board = self.showcase(showcase_args)
            except FileNotFoundError:
                board = None
            return {"revision": state["revision"], "accepted_exceptions": records,
                    "review": board["compliance"] if board else None, "board": board}
        if not isinstance(body.get("dossierId"), str) or not body["dossierId"]:
            raise ValueError("请先选择本地角色草稿。")
        dossier, direction = self.dossiers.load_direction(body)
        if _catalog_kind(direction) != "character":
            raise ValueError("请选择本地角色构筑。")
        # 构筑页单条豁免仅记录于本地草稿，不修改酒馆原件（WO-68）
        revision = dossier["revision"]
        expected = body.get("expectedRevision", revision)
        if type(expected) is not int or expected != revision:
            raise DossierConflict("构筑已更新，请重新读取后再操作。")
        records = human_exception_change(direction, body)
        if records != direction.get("accepted_exceptions", []):
            operation = sha256_text(json.dumps([body["dossierId"], body.get("branchId", "main"), revision, records],
                                               ensure_ascii=False, sort_keys=True))
            self.dossiers.change({"dossierId": body["dossierId"], "branchId": body.get("branchId", "main"),
                                  "action": "guardrails", "expectedRevision": revision, "operationId": operation,
                                  "data": {"accepted_exceptions": records, "userQuote": "网页一键豁免",
                                           "reason": "更新构筑准则豁免"}}, origin="human")
            dossier, direction = self.dossiers.load_direction(body)
        board = self._dossier_build(dossier, direction, self.dossiers.protocol_baseline)
        return {"revision": dossier["revision"], "accepted_exceptions": direction.get("accepted_exceptions", []),
                "review": board["compliance"], "board": board}

    def _dossier_build(self, dossier: dict, direction: dict, baseline_loader, *, catalog: bool = False) -> dict | None:
        from src.protocol.combat_guardrail import _summary, has_combat_content
        from src.protocol.dossier_guardrail import _combat_fields
        from src.domain.studio_showcase import build_page, build_revision_page, showcase_badge

        content, draft = _combat_fields(direction)
        if catalog and not has_combat_content(content, draft):
            return None
        name = dossier["name"]
        plan = direction.get("branch_name") or "主线构筑"
        title = direction.get("showcase_title") or f"{name} · {plan}"
        baseline = baseline_loader()
        page = build_revision_page(title, plan, content, baseline, dossier={**direction, "name": name}, draft=draft)
        for current_plan in page["value"]["plans"]:
            current_plan["exceptionEditable"] = True

        def display(result):
            result["badge"] = direction["showcase_badge"] if "showcase_badge" in direction else showcase_badge(result)
            return result

        if catalog:
            return display(page)
        installed, _ = current_entry(dossier, direction, self.source_dlc_path)
        if not installed:
            return display(page)
        original = installed.entry.get("content") or ""
        candidates = [page] if original != content or draft else []
        candidates = [candidate for candidate in candidates if candidate["value"]["plans"]]
        if not candidates:
            return display(page)
        baseline_name = "官方原件基线" if installed.reference_only else "酒馆现装"
        source_state = self.source_project_state(installed.ref)
        current = build_revision_page(name, baseline_name, original, baseline, dossier=source_state)
        if not current["value"]["plans"]:
            return display(page)

        plans, cards, cover_exemptions = [], [], []
        for index, version in enumerate((current, *candidates)):
            plan, = version["value"]["plans"]
            plans.append({**plan, "lifeTier": version["value"]["lifeTier"]})
            review = version["compliance"]
            cards.extend({**row, "planIndex": index} for row in review["cards"])
            cover_exemptions.extend({**row, "plan": plan["name"], "planIndex": index}
                                    for row in review["accepted_exceptions"] if row["rule_id"] == "CORE-COVER")
        summary = _summary(cards, baseline, direction)
        summary["accepted_exceptions"].extend(cover_exemptions)
        compliance = {**page["compliance"], **summary, "cards": cards}
        return display(build_page(title, {**page["value"], "plans": plans}, compliance))

    def showcase(self, args: dict) -> dict:
        from src.domain.character.character_panel import has_build_abilities, read_character_panel
        from src.domain.studio_showcase import build_page, build_revision_page, read_page

        kind = args.get("view", "")
        sheet, did, ref = (args.get(key) for key in ("sheet", "dossierId", "sourceRef"))
        if sum(value is not None for value in (sheet, did, ref)) > 1 or ("branchId" in args and did is None):
            raise ValueError("请选择一份展板快照、创作方向或酒馆角色。")
        if did is not None or ref is not None:
            if kind != "build":
                raise ValueError("请选择要体检的构筑。")
            if did is not None:
                dossier, direction = self.dossiers.load_direction(args)
                if _catalog_kind(direction) != "character":
                    raise ValueError("请选择角色档案。")
                return self._dossier_build(dossier, direction, self.dossiers.protocol_baseline)
            character = next((row for row in self.tavern_characters(include_build=False)["characters"] if row["sourceRef"] == ref), None)
            if character is None:
                raise FileNotFoundError("没有找到这个现装酒馆角色。")
            paths = {"primary_dlc": self.source_dlc_path} if self.source_dlc_path else None
            _, _, _, entry = worldbook_entry(ref, source_paths=paths)
            baseline = self.dossiers.protocol_baseline()
            key = "src_" + sha256_text(ref)[:16]
            source_state = self.source_project_state(ref)
            page = build_revision_page(character["name"], "酒馆现装", entry.get("content") or "", baseline,
                                       dossier=source_state)
            requested_save = args.get("saveId")
            if not has_build_abilities(page["value"]) or (requested_save is not None and str(requested_save).strip()):
                panel_args = {"refId": ref}
                if requested_save is not None and str(requested_save).strip():
                    panel_args["saveId"] = requested_save
                panel = read_character_panel(panel_args, source_paths=paths, baseline_loader=lambda: baseline,
                                             installed_build=True, source_state=source_state, service=self)
                if origin := panel.get("buildFallback"):
                    saved = panel["saved"]
                    from src.protocol.combat_guardrail import check_board
                    review = check_board(saved["build"], baseline, source_state)
                    page = {**build_page(character["name"], saved["build"], review), **origin}
                elif requested_save is not None and str(requested_save).strip() and isinstance(panel.get("saved"), dict) and panel["saved"].get("build"):
                    saved = panel["saved"]
                    from src.protocol.combat_guardrail import check_board
                    review = check_board(saved["build"], baseline, source_state)
                    page = {**build_page(character["name"], saved["build"], review), "saveId": requested_save}
            for plan in page["value"]["plans"]:
                plan["exceptionEditable"] = True
            page.update(sourceRef=ref, projectId=key, active_protocol=baseline["active_protocol"])
            if requested_save is not None and str(requested_save).strip():
                page["saveId"] = requested_save
            return page
        result = read_page(kind, sheet, self.showcase_cache, baseline_loader=self.dossiers.protocol_baseline)
        if kind == "report":
            result = self.enrich_battle_page(result)
            if sheet is None:
                result["recent"] = self.recent_battles()
        elif kind == "build":
            result.setdefault("active_protocol", self.dossiers.protocol_baseline()["active_protocol"])
        return result

    def cabinet(self, kind: str) -> dict:
        from src.domain.studio_showcase import build_cabinet_metadata, report_cabinet_metadata, showcase_badge, showcase_sheets

        if kind not in {"build", "report"}:
            raise ValueError("请选择构筑或战报档案柜。")

        @cache
        def characters():
            return self.tavern_characters(include_build=kind == "build")["characters"]

        @cache
        def character_index():
            exact, short = {}, {}
            for row in characters():
                name = _normalized_character_name(row["name"])
                exact.setdefault(name, []).append(row)
                short.setdefault(name.split("·", 1)[0], []).append(row)
            return {row["sourceRef"]: row for row in characters()}, exact, short

        player_portraits = cache(self.player_portraits)

        def linked_character(actor, *, report_actor=False):
            by_ref, by_name, by_short = character_index()
            ref = actor.get("sourceRef")
            if not ref and actor.get("source") == "installed" and type(actor.get("uid")) is int:
                ref = f"primary_dlc:uid:{actor['uid']}"
            if isinstance(ref, str) and ref in by_ref:
                return by_ref[ref]
            name = _normalized_character_name(actor["name"])
            matches = by_name.get(name)
            if not matches and report_actor:
                if portrait := player_portraits().get(name):
                    return portrait
                matches = by_short.get(name.split("·", 1)[0])
            return matches[0] if matches and len(matches) == 1 else None

        def report_metadata(value):
            return report_cabinet_metadata(value, portrait_for=lambda actor: linked_character(actor, report_actor=True))

        baseline = cache(self.dossiers.protocol_baseline)
        overrides = all_portrait_overrides(self.dossiers.dossiers_dir)
        local = []
        for dossier in iter_dossiers(dossiers_dir=self.dossiers.dossiers_dir):
            for branch_id, direction in [("main", dossier), *(dossier.get("branches") or {}).items()]:
                base = {"kind": "dossier", "id": dossier["dossier_id"], "branchId": branch_id}
                if kind == "report":
                    source = " · ".join(filter(None, (dossier["name"], direction.get("branch_name"))))
                    for report_id, report in (direction.get("_battle_reports") or {}).items():
                        local.append({**base, "reportId": report_id, "title": report.get("title") or "战斗回放",
                                      "badge": showcase_badge({"kind": "report", "value": report}),
                                      "sourceLabel": f"档案保存 · {source}", "updatedAt": report.get("createdAt"),
                                      "reportTime": report.get("createdAt"),
                                      **report_metadata(report)})
                elif _catalog_kind(direction) == "character" and (page := self._dossier_build(dossier, direction, baseline, catalog=True)):
                    status = compare_entry(dossier, direction, self.source_dlc_path)
                    title = dossier["name"] if branch_id == "main" else page["title"]
                    character = linked_character({"name": dossier["name"], "sourceRef": status["sourceRef"] or dossier.get("origin_source_ref")}) or {}
                    if author := direction.get("author") or dossier.get("author"):
                        character = {**character, "author": author}
                    own_ov = overrides.get(f"dossier:{dossier['dossier_id']}")
                    if own_ov and own_ov.get("active"):
                        character = {
                            **character,
                            "portraitUrl": own_ov["active"].get("url"),
                            "portraitKey": own_ov["active"].get("portraitKey"),
                        }
                    local.append({**base, "title": title, "badge": page["badge"], "sourceLabel": "角色档案",
                                  "updatedAt": direction.get("updated_at") or dossier.get("updated_at"),
                                  "status": status["label"],
                                  **build_cabinet_metadata(page, dossier["name"], character=character,
                                                           origin=self._dossier_origin(status, character))})
        sheets = []
        for stamp, key, page in showcase_sheets(self.showcase_cache, kind):
            stamp_text = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
            source_label = "聊天快照"
            if kind == "report":
                metadata = report_metadata(page.get("value"))
                value = page.get("value")
                saved = value.get("report", value) if isinstance(value, dict) else {}
                metadata["reportTime"] = saved.get("createdAt") or stamp_text
                if saved.get("origin") == "tactics":
                    source_label = "战术演练"
            else:
                board = page.get("value") or {}
                name = board.get("characterName")
                name = name if isinstance(name, str) and name.strip() else page["title"]
                character = linked_character({"name": name, "sourceRef": board.get("sourceRef")})
                origin = {"original": "local", "dlc": "dlc"}.get((character or {}).get("ownership"))
                metadata = build_cabinet_metadata(page, name, character=character, origin=origin)
            sheets.append({"kind": "sheet", "id": key, "title": page["title"], "sourceLabel": source_label,
                           "badge": showcase_badge(page),
                           "updatedAt": stamp_text, **({"originalTitle": page["originalTitles"]["title"]} if "originalTitles" in page else {}), **metadata})
        def sort_time(item):
            try:
                return datetime.fromisoformat(item.get("reportTime") or item.get("updatedAt") or "").timestamp()
            except (ValueError, TypeError, OverflowError):
                return 0
        if kind == "report":
            return {"items": sorted([*local, *sheets], key=sort_time, reverse=True),
                    "active_protocol": (self.dossiers.protocol_baseline() or {}).get("active_protocol") or {}}
        origins = {"original": "local", "dlc": "dlc"}
        tavern = [{"kind": "tavern", "id": row["sourceRef"], "title": row["name"], "updatedAt": None,
                   "sourceLabel": row["sourceLabel"], "status": "酒馆现装",
                   **build_cabinet_metadata({}, row["name"], character=row, origin=origins.get(row["ownership"]))}
                  for row in characters()]
        return {"items": [*sorted(local, key=sort_time, reverse=True), *sheets, *tavern],
                "active_protocol": (self.dossiers.protocol_baseline() or {}).get("active_protocol") or {}}

    def recent_battles(self) -> list[dict]:
        from src.domain.studio_showcase import recent_report_sheets

        recent = recent_report_sheets(self.showcase_cache, self.port, 8)
        for dossier in iter_dossiers(dossiers_dir=self.dossiers.dossiers_dir):
            for branch, direction in [("main", dossier), *(dossier.get("branches") or {}).items()]:
                for rid, report in (direction.get("_battle_reports") or {}).items():
                    try:
                        stamp = datetime.fromisoformat(report["createdAt"]).timestamp()
                    except (ValueError, TypeError, KeyError):
                        stamp = 0
                    recent.append({"title": report.get("title") or "战斗回放", "origin": dossier["name"],
                                   "timestamp": stamp, "url": view_url(dossier["dossier_id"], port=self.port,
                                   branch=branch, battle=rid)})
        return sorted(recent, key=lambda item: item["timestamp"], reverse=True)[:8]

    def with_battle_portraits(self, page: dict) -> dict:
        if page.get("kind") != "report":
            return page
        # Pass only matching identities into the chat, including possible same-name matches.
        text = json.dumps(page["value"], ensure_ascii=False)
        characters = self.tavern_characters(include_build=False)["characters"]
        page["portraits"] = [
            {key: row[key] for key in ("name", "portraitUrl", "sourceRef", "portraitKey")} for row in characters
            if (row.get("portraitUrl") or row.get("portraitKey")) and (row["sourceRef"] in text or re.split(r"[·(（]", row["name"], maxsplit=1)[0] in text)
        ]
        indexed_names = {_normalized_character_name(row["name"]) for row in characters}
        page["portraits"].extend(portrait for name, portrait in self.player_portraits().items()
                                 if name not in indexed_names and portrait["name"] in text)
        return page

    def enrich_battle_page(self, page: dict) -> dict:
        from src.simulation.battle_skill_glossary import skill_glossary
        from src.domain.studio_showcase import showcase_badge

        if page["kind"] == "report":
            self.with_battle_portraits(page)
            page["skillGlossary"] = skill_glossary(self, page["value"])
            page["badge"] = showcase_badge(page)
            page.setdefault("active_protocol", self.dossiers.protocol_baseline()["active_protocol"])
        return page

    def stage_rules(self, args: dict) -> dict:
        from src.protocol.dossier_guardrail import dossier_guardrail_card

        baseline = self.dossiers.protocol_baseline()
        combat_enabled = False
        standalone_generic = True
        reference_entry_uid = None
        guardrail_card: str | None = None
        if project_id := args.get("dossierId"):
            other = self._other_project_context(project_id)
            if other is not None:
                combat_enabled = bool(other.get("combat_enabled"))
                standalone_generic = other.get("standalone_generic", True)
                reference_entry_uid = other.get("reference_entry_uid")
                guardrail_card = other.get("combat_guardrail_card")
            else:
                dossier, direction = self.dossiers.load_direction(args)
                combat_enabled = bool(direction.get("combat_enabled"))
                standalone_generic = dossier.get("standalone_generic", True)
                reference_entry_uid = dossier.get("reference_entry_uid")
                guardrail_card = dossier_guardrail_card(
                    {**direction, "name": dossier["name"]},
                    lambda: baseline,
                )
        phase = args.get("stage", "free")
        rules = build_stage_rule_pack(focus_stage=phase, include_combat=combat_enabled,
            standalone_generic=standalone_generic,
            reference_entry_uid=reference_entry_uid, db_path=self.db_path, include_web_bridge=False, baseline=baseline)
        if guardrail_card is not None:
            rules["combat_guardrail_card"] = guardrail_card
        self._with_preferences(rules, args.get("dossierId"), stage_rules=True)
        return {**rules, "stage": phase, "combatActive": phase == "combat" and combat_enabled}

    def source_page(self, args: dict) -> dict:
        if args["refId"].startswith("history:"):
            record = self.call("md_inspect_history", args)
            return {"ref_id": record["refId"], "title": record["source"]["title"],
                    "source_label": f'{record["evidenceRole"]} · {record["locator"]}',
                    "content": record["text"], "nextOffset": record["nextOffset"],
                    "bodyFormat": "markdown",
                    "contentSHA256": record["source"]["sha256"], "sourceIncomplete": record.get("truncated", False)}
        from src.domain.reading_arrangement import attach_reading_arrangement

        page = attach_reading_arrangement(self, self.reference(args, include_reading=True))
        ref = str(args.get("refId") or "")
        if ":uid:" in ref:
            source_paths = {"primary_dlc": self.source_dlc_path} if self.source_dlc_path and ref.startswith("primary_dlc:uid:") else None
            try:
                _, filename, _, wb_entry = worldbook_entry(ref, source_paths=source_paths)
                raw_uid = wb_entry.get("uid")
                uid = raw_uid if raw_uid is not None else ref.rsplit(":", 1)[-1]
                keys = [str(k).strip() for k in (wb_entry.get("key") or []) if str(k).strip()] if isinstance(wb_entry.get("key"), list) else []
                keys_sec = [str(k).strip() for k in (wb_entry.get("keysecondary") or []) if str(k).strip()] if isinstance(wb_entry.get("keysecondary"), list) else []
                page["entryMeta"] = {
                    "sourceFile": filename,
                    "uid": uid,
                    "comment": str(wb_entry.get("comment") or wb_entry.get("name") or ""),
                    "key": keys,
                    "keysecondary": keys_sec,
                    "constant": bool(wb_entry.get("constant")),
                    "disable": bool(wb_entry.get("disable")),
                }
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return page

    def reference(self, args: dict, *, include_reading: bool = False) -> dict:
        ref = args["refId"]
        source_paths = {"primary_dlc": self.source_dlc_path} if self.source_dlc_path and ref.startswith("primary_dlc:uid:") else None
        return {**inspect_local_reference(ref, offset=args.get("offset", 0), limit=args.get("limit"),
                                          include_reading=include_reading, source_paths=source_paths),
                "viewURL": view_url(port=self.port, sourceRef=ref, dossier=args.get("dossierId"),
                                    branch=args.get("branchId"), stage=args.get("stage"))}

    def protagonist_tavern_persona(self) -> dict | None:
        from src.core.portrait_cache import local_persona_portrait

        if self.source_dlc_path:
            return None
        try:
            paths = get_source_paths(load_config())
            persona = local_persona_portrait(paths["live_data_root"], paths.get("settings_file"))
        except (OSError, ValueError):
            return None
        if persona is None:
            return None
        return {"username": persona.username or "", "portraitKey": persona.key}

    @staticmethod
    def _override_gallery_items(override: dict | None) -> tuple[list[dict], int]:
        if not isinstance(override, dict) or not override.get("hasOverride"):
            return [], 0
        raw_items = override.get("items") if isinstance(override.get("items"), list) else []
        active_item = override.get("active") if isinstance(override.get("active"), dict) else None
        active_id = active_item.get("id") if active_item else None
        gallery: list[dict] = []
        active_idx = 0
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "")
            pkey = str(item.get("portraitKey") or item.get("key") or "").strip()
            ext_url = item.get("url") if isinstance(item.get("url"), str) else None
            title = str(item.get("title") or ("主立绘" if idx == 0 else f"自定义立绘 {idx + 1}")).strip()
            if kind == "local":
                if not re.fullmatch(r"[a-f0-9]{64}", pkey):
                    continue
                card_url = f"/api/studio/portrait?key={pkey}&variant=card"
                full_url = f"/api/studio/portrait?key={pkey}&variant=full"
            elif kind == "url":
                if not ext_url or not ext_url.startswith(("http://", "https://")):
                    continue
                if _portrait_url(ext_url) is not None and re.fullmatch(r"[a-f0-9]{64}", pkey):
                    card_url = f"/api/studio/portrait?key={pkey}&variant=card"
                    full_url = f"/api/studio/portrait?key={pkey}&variant=full"
                else:
                    card_url = ext_url
                    full_url = ext_url
            else:
                continue
            if active_id is not None and item.get("id") == active_id:
                active_idx = len(gallery)
            gallery.append({
                "title": title,
                "cardUrl": card_url,
                "fullUrl": full_url,
                "source": "override",
                "kind": kind,
                "url": ext_url,
                "portraitKey": pkey,
                "id": item.get("id"),
                "customIndex": None,
            })
        if not gallery:
            return [], 0
        if not (0 <= active_idx < len(gallery)):
            active_idx = 0
        return gallery, active_idx

    def _lookup_portrait_override(self, target_key: str, overrides: dict[str, dict] | None = None) -> dict | None:
        if not target_key:
            return None
        if isinstance(overrides, dict):
            return overrides.get(target_key)
        try:
            return get_portrait_override(self.dossiers.dossiers_dir, target_key)
        except ValueError:
            return None

    def _copy_portrait_override(self, source_target: str, dest_target: str) -> None:
        from src.domain.character.portrait_overrides import (
            add_url as add_override_url,
            custom_local_portraits,
            set_cover as set_override_cover,
            upload_local as upload_override_local,
        )

        try:
            src_ov = get_portrait_override(self.dossiers.dossiers_dir, source_target)
            dst_ov = get_portrait_override(self.dossiers.dossiers_dir, dest_target)
        except ValueError:
            return
        if not src_ov.get("hasOverride") or dst_ov.get("hasOverride"):
            return
        src_items = src_ov.get("items") or []
        active_id = (src_ov.get("active") or {}).get("id")
        local_by_key = {p.key: p for p in custom_local_portraits(self.dossiers.dossiers_dir)}
        copied_active_id: str | None = None
        copied_any = False
        for item in src_items:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind")
            title = str(item.get("title") or "")
            is_active = active_id is not None and item.get("id") == active_id
            res = None
            if kind == "url" and item.get("url"):
                try:
                    res = add_override_url(
                        self.dossiers.dossiers_dir,
                        dest_target,
                        item["url"],
                        title=title,
                        set_cover=is_active,
                    )
                except ValueError:
                    continue
            elif kind == "local":
                pkey = str(item.get("portraitKey") or item.get("key") or "")
                local_obj = local_by_key.get(pkey)
                if local_obj is None:
                    continue
                try:
                    raw_bytes = filesystem_path(local_obj.path).read_bytes()
                    res = upload_override_local(
                        self.dossiers.dossiers_dir,
                        dest_target,
                        raw_bytes,
                        filename=local_obj.path.name,
                        title=title,
                        set_cover=is_active,
                    )
                except (OSError, ValueError):
                    continue
            if isinstance(res, dict) and res.get("items"):
                copied_any = True
                if is_active:
                    copied_active_id = (res.get("active") or {}).get("id")
        if copied_any and copied_active_id:
            try:
                set_override_cover(self.dossiers.dossiers_dir, dest_target, item_id=copied_active_id)
            except (FileNotFoundError, ValueError):
                pass

    def _resolve_protagonist_portraits(
        self,
        record: dict,
        tavern_persona: dict | None,
        *,
        overrides: dict[str, dict] | None = None,
    ) -> dict:
        from urllib.parse import quote

        pid = str(record.get("protagonist_id") or "").strip()
        own_target = f"protagonist:{pid}" if pid else ""
        portrait = record.get("portrait") if isinstance(record.get("portrait"), dict) else {}
        mode = str(portrait.get("mode") or "tavern_persona")
        raw_gallery = portrait.get("gallery") if isinstance(portrait.get("gallery"), list) else []
        custom_gallery: list[dict] = []
        for idx, item in enumerate(raw_gallery):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or f"立绘 {idx + 1}").strip()
            local_file = str(item.get("local_file") or item.get("filename") or "").strip()
            pkey = str(item.get("portrait_key") or "").strip()
            ext_url = str(item.get("url") or "").strip()
            if local_file:
                asset_url = f"/api/studio/protagonist/asset?id={quote(pid, safe='')}&file={quote(local_file, safe='')}"
                custom_gallery.append({"title": title, "cardUrl": asset_url, "fullUrl": asset_url, "source": "custom", "customIndex": idx})
            elif re.fullmatch(r"[a-f0-9]{64}", pkey):
                custom_gallery.append({
                    "title": title,
                    "cardUrl": f"/api/studio/portrait?key={pkey}&variant=card",
                    "fullUrl": f"/api/studio/portrait?key={pkey}&variant=full",
                    "source": "custom",
                    "customIndex": idx,
                })
            elif ext_url.startswith("https://"):
                custom_gallery.append({"title": title, "cardUrl": ext_url, "fullUrl": ext_url, "source": "custom", "customIndex": idx})
        tavern_photo = None
        if tavern_persona and re.fullmatch(r"[a-f0-9]{64}", tavern_persona.get("portraitKey") or ""):
            tkey = tavern_persona["portraitKey"]
            tavern_photo = {
                "title": f"酒馆人设 · {tavern_persona['username']}" if tavern_persona.get("username") else "酒馆主控头像",
                "cardUrl": f"/api/studio/portrait?key={tkey}&variant=card",
                "fullUrl": f"/api/studio/portrait?key={tkey}&variant=full",
                "source": "tavern_persona",
                "customIndex": None,
            }

        # 优先顺序：protagonist:<pid> 覆写 > record.portrait(custom本地图) > 绑定 tavern_save:<save_id> 覆写 > 酒馆默认头像
        own_override = self._lookup_portrait_override(own_target, overrides)
        own_gallery, own_active_idx = self._override_gallery_items(own_override)
        if own_gallery:
            gallery = [
                *own_gallery,
                *custom_gallery,
                *([tavern_photo] if tavern_photo and mode != "none" else []),
            ]
            chosen = gallery[own_active_idx]
            return {
                "cardUrl": chosen["cardUrl"],
                "fullUrl": chosen["fullUrl"],
                "gallery": gallery,
                "activeGalleryIndex": own_active_idx,
                "overrideTargetKey": own_target,
                "hasPortraitOverride": True,
                "overridden": True,
            }

        bound_save_gallery: list[dict] = []
        bound_save_active_idx = 0
        save_ids = record.get("save_ids") or [
            b["save_id"]
            for b in (record.get("save_bindings") or [])
            if isinstance(b, dict) and b.get("save_id")
        ]
        for save_id in save_ids:
            sid = str(save_id or "").strip()
            if not sid:
                continue
            sv_ov = self._lookup_portrait_override(f"tavern_save:{sid}", overrides)
            sv_gallery, sv_active_idx = self._override_gallery_items(sv_ov)
            if sv_gallery:
                bound_save_gallery = sv_gallery
                bound_save_active_idx = sv_active_idx
                break

        active = int(portrait.get("active_index") or 0) if isinstance(portrait.get("active_index"), int) else 0
        if mode == "custom" and custom_gallery:
            gallery = [
                *custom_gallery,
                *bound_save_gallery,
                *([tavern_photo] if tavern_photo else []),
            ]
            chosen_idx = next(
                (i for i, photo in enumerate(gallery) if photo.get("source") == "custom" and photo.get("customIndex") == active),
                None,
            )
            if chosen_idx is None:
                chosen_idx = active if 0 <= active < len(gallery) else 0
            chosen = gallery[chosen_idx]
            return {
                "cardUrl": chosen["cardUrl"],
                "fullUrl": chosen["fullUrl"],
                "gallery": gallery,
                "activeGalleryIndex": chosen_idx,
                "overrideTargetKey": own_target,
                "hasPortraitOverride": False,
                "overridden": False,
            }

        if mode != "none" and bound_save_gallery:
            gallery = [
                *bound_save_gallery,
                *custom_gallery,
                *([tavern_photo] if tavern_photo else []),
            ]
            chosen = gallery[bound_save_active_idx]
            return {
                "cardUrl": chosen["cardUrl"],
                "fullUrl": chosen["fullUrl"],
                "gallery": gallery,
                "activeGalleryIndex": bound_save_active_idx,
                "overrideTargetKey": own_target,
                "hasPortraitOverride": False,
                "overridden": False,
            }

        gallery = list(custom_gallery)
        if tavern_photo is not None:
            if mode == "tavern_persona":
                gallery.insert(0, tavern_photo)
            elif mode != "none":
                gallery.append(tavern_photo)
        if mode == "none" or not gallery:
            return {
                "cardUrl": None,
                "fullUrl": None,
                "gallery": [],
                "activeGalleryIndex": 0,
                "overrideTargetKey": own_target,
                "hasPortraitOverride": False,
                "overridden": False,
            }
        if mode == "tavern_persona":
            chosen_idx = next((i for i, photo in enumerate(gallery) if photo.get("source") == "tavern_persona"), 0)
        else:
            chosen_idx = next(
                (i for i, photo in enumerate(gallery) if photo.get("source") == "custom" and photo.get("customIndex") == active),
                None,
            )
            if chosen_idx is None:
                chosen_idx = active if 0 <= active < len(gallery) else 0
        chosen = gallery[chosen_idx]
        return {
            "cardUrl": chosen["cardUrl"],
            "fullUrl": chosen["fullUrl"],
            "gallery": gallery,
            "activeGalleryIndex": chosen_idx,
            "overrideTargetKey": own_target,
            "hasPortraitOverride": False,
        }

    def _save_portrait_persona(self, row: dict, fallback: dict | None) -> dict | None:
        from src.core.portrait_cache import named_persona_portrait

        filename = row.get("player_avatar_file")
        if not self.source_dlc_path and filename:
            root = get_source_paths(load_config())["live_data_root"]
            image = named_persona_portrait(root, filename)
            if image:
                return {"username": row.get("name") or "", "portraitKey": image.key}
        return fallback

    def _bound_portrait_persona(
        self,
        record: dict,
        fallback: dict | None,
        *,
        saves_by_id: dict[str, dict] | None = None,
    ) -> dict | None:
        from src.domain.protagonist.tavern_saves import get_tavern_save_protagonist

        if self.source_dlc_path:
            return fallback
        ids = record.get("save_ids") or [b["save_id"] for b in record.get("save_bindings", [])
                                         if isinstance(b, dict) and b.get("save_id")]
        for save_id in ids:
            if isinstance(saves_by_id, dict):
                save = saves_by_id.get(save_id)
                if save is None:
                    continue
                return self._save_portrait_persona(save, fallback)
            try:
                save = get_tavern_save_protagonist(save_id)
            except FileNotFoundError:
                continue
            return self._save_portrait_persona(save, fallback)
        return fallback

    def protagonist_portrait_url(self, *, save: dict | None = None, record: dict | None = None) -> str | None:
        """The very same selected card image shown by the read-only or local detail page."""
        persona = self.protagonist_tavern_persona()
        if save is not None:
            return self._enrich_tavern_save_protagonist(save, persona)["portrait_preview_url"]
        if record is not None:
            return self._resolve_protagonist_portraits(record, self._bound_portrait_persona(record, persona))["cardUrl"]
        return None

    def _enrich_tavern_save_protagonist(
        self,
        row: dict,
        tavern_persona: dict | None,
        *,
        overrides: dict[str, dict] | None = None,
    ) -> dict:
        tavern_persona = self._save_portrait_persona(row, tavern_persona)
        tkey = tavern_persona.get("portraitKey") if isinstance(tavern_persona, dict) else ""
        has_key = bool(tkey and re.fullmatch(r"[a-f0-9]{64}", tkey))
        save_id = str(row.get("save_id") or "").strip()
        target_key = f"tavern_save:{save_id}" if save_id else ""
        default_card = f"/api/studio/portrait?key={tkey}&variant=card" if has_key else None
        default_full = f"/api/studio/portrait?key={tkey}&variant=full" if has_key else None
        default_photo = (
            {
                "title": f"酒馆人设 · {tavern_persona['username']}" if tavern_persona and tavern_persona.get("username") else "酒馆主控头像",
                "cardUrl": default_card,
                "fullUrl": default_full,
                "source": "tavern_persona",
                "kind": "local",
                "url": None,
                "portraitKey": tkey,
                "id": None,
                "customIndex": None,
            }
            if has_key
            else None
        )
        override = self._lookup_portrait_override(target_key, overrides)
        ov_gallery, ov_active_idx = self._override_gallery_items(override)
        if ov_gallery:
            gallery = [*ov_gallery, *([default_photo] if default_photo else [])]
            chosen = ov_gallery[ov_active_idx]
            return {
                **row,
                "portrait_preview_url": chosen["cardUrl"],
                "portrait_full_url": chosen["fullUrl"],
                "portrait_gallery": gallery,
                "active_portrait_index": ov_active_idx,
                "hasPortraitOverride": True,
                "portraitTargetKey": target_key,
                "viewURL": view_url(port=self.port, view="protagonist", save=row["save_id"]),
            }
        gallery = [default_photo] if default_photo else []
        return {
            **row,
            "portrait_preview_url": default_card,
            "portrait_full_url": default_full,
            "portrait_gallery": gallery,
            "active_portrait_index": 0,
            "hasPortraitOverride": False,
            "portraitTargetKey": target_key,
            "viewURL": view_url(port=self.port, view="protagonist", save=row["save_id"]),
        }

    def protagonist_tavern_saves(self) -> list[dict]:
        from src.domain.protagonist.tavern_saves import discover_tavern_save_protagonists

        if self.source_dlc_path is not None:
            return []
        tavern_persona = self.protagonist_tavern_persona()
        try:
            saves = discover_tavern_save_protagonists()
        except (OSError, ValueError):
            saves = []
        overrides = all_portrait_overrides(self.dossiers.dossiers_dir)
        return [self._enrich_tavern_save_protagonist(row, tavern_persona, overrides=overrides) for row in saves]

    def protagonist_tavern_save_detail(self, save_id: str) -> dict:
        from src.domain.protagonist.tavern_saves import get_tavern_save_protagonist

        if not save_id or not str(save_id).strip():
            raise ValueError("请提供酒馆存档主控编号。")
        tavern_persona = self.protagonist_tavern_persona()
        row = get_tavern_save_protagonist(str(save_id).strip())
        from src.domain.character.character_relations import protagonist_relations
        from src.domain.protagonist.growth_legacy import _check_growth_board
        from src.domain.protagonist.save_payload import (
            build_protagonist_payload_from_tavern_save,
            protagonist_build_board,
        )
        from src.domain.protagonist.store import bound_protagonist_id
        enriched = self._enrich_tavern_save_protagonist(row, tavern_persona)
        enriched["relations_preview"] = protagonist_relations(self, save=row, with_worldbook=False)["relations_preview"]
        payload = build_protagonist_payload_from_tavern_save(row)
        board = protagonist_build_board(payload)
        orig_attrs = [
            dict(plan.get("attributes") or {}) if isinstance(plan, dict) else {}
            for plan in (board.get("plans") or [])
        ]
        cs = payload.get("custom_start") or {}
        save_tier = cs.get("life_tier") or row.get("life_tier")
        save_level = cs.get("level") or row.get("level")
        if save_tier is not None:
            board["lifeTier"] = save_tier
        if board.get("plans") and isinstance(board["plans"][0], dict):
            if save_tier is not None:
                board["plans"][0].setdefault("lifeTier", save_tier)
            if save_level is not None:
                board["plans"][0].setdefault("level", save_level)
        baseline = self.dossiers.protocol_baseline()
        compliance = _check_growth_board(board, baseline)
        for plan, attrs in zip(board.get("plans") or [], orig_attrs):
            if isinstance(plan, dict) and attrs:
                plan["attributes"] = attrs
        board["compliance"] = compliance
        from src.domain.protagonist.save_payload import build_tavern_save_health_summary
        health_summary = build_tavern_save_health_summary(
            row, payload=payload, compliance=compliance, baseline=baseline,
        )
        return {
            "tavernSave": enriched,
            "board": board,
            "compliance": compliance,
            "healthSummary": health_summary,
            "linkedProtagonistId": bound_protagonist_id(save_id, self.protagonists_dir),
            "tavernPersona": tavern_persona,
            "viewURL": enriched["viewURL"],
        }

    def protagonists_overview(self) -> dict:
        from src.domain.protagonist.catalog import load_official_catalog
        from src.domain.protagonist.opening_archive import list_opening_archive
        from src.domain.protagonist.store import list_protagonists

        tavern_persona = self.protagonist_tavern_persona()
        tavern_saves = self.protagonist_tavern_saves()
        saves_by_id = {row["save_id"]: row for row in tavern_saves if isinstance(row, dict) and row.get("save_id")}
        overrides = all_portrait_overrides(self.dossiers.dossiers_dir)
        rows = list_protagonists(protagonists_dir=self.protagonists_dir)
        enriched = []
        status_counts = {"drafting": 0, "ready": 0, "playing": 0, "archived": 0}
        for row in rows:
            st = row.get("status")
            if st in status_counts:
                status_counts[st] += 1
            resolved = self._resolve_protagonist_portraits(
                row,
                self._bound_portrait_persona(row, tavern_persona, saves_by_id=saves_by_id),
                overrides=overrides,
            )
            enriched.append({
                **row,
                "portrait_preview_url": resolved["cardUrl"],
                "portrait_full_url": resolved["fullUrl"],
                "hasPortraitOverride": resolved["hasPortraitOverride"],
                "portraitTargetKey": resolved["overrideTargetKey"],
                "viewURL": view_url(port=self.port, view="protagonist", protagonist=row["protagonist_id"]),
            })
        archive_items = list_opening_archive(archive_dir=self.opening_archive_dir)
        catalog = load_official_catalog(dossiers_dir=self.dossiers.dossiers_dir, source_dlc_path=self.source_dlc_path)
        return {
            "protagonists": enriched,
            "tavernSaves": tavern_saves,
            "stats": {
                "total": len(enriched),
                **status_counts,
                "tavern_save_count": len(tavern_saves),
                "archive_count": len(archive_items),
                "official_count": catalog["total"],
            },
            "tavernPersona": tavern_persona,
        }

    def _existing_worldbook_titles(self) -> set[str]:
        from src.domain.knowledge_base import _worldbook_rows

        titles: set[str] = set()
        seen_paths: set[Path] = set()
        config, books = self.character_books()
        paths = get_source_paths(config)
        candidates: list[Path] = [path for _, path, _ in books if isinstance(path, Path)]
        for role in ("official_worldbook", "candlc_framework", "primary_dlc"):
            candidate = paths.get(role)
            if isinstance(candidate, Path):
                candidates.append(candidate)
        for path in candidates:
            try:
                resolved = path.resolve()
            except OSError:
                resolved = path
            if resolved in seen_paths or not path.exists():
                continue
            seen_paths.add(resolved)
            try:
                rows = _worldbook_rows(path)
            except (OSError, ValueError):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                for key in ("comment", "title", "name"):
                    val = row.get(key)
                    if isinstance(val, str) and val.strip():
                        titles.add(val.strip())
        return titles

    def protagonist_detail(self, protagonist_id: str) -> dict:
        from src.domain.dossier.dossier_store import load_dossier
        from src.domain.protagonist.audit import audit_protagonist
        from src.domain.protagonist.preset_export import export_official_preset, preset_export_warnings
        from src.domain.protagonist.exports import export_session_worldbook, export_user_persona
        from src.domain.protagonist.store import load_protagonist

        from src.domain.character.character_relations import protagonist_relations
        from src.domain.protagonist.save_payload import protagonist_build_board
        record = load_protagonist(protagonist_id, protagonists_dir=self.protagonists_dir)
        tavern_persona = self.protagonist_tavern_persona()
        saves_list = self.protagonist_tavern_saves()
        saves_by_id = {row["save_id"]: row for row in saves_list if isinstance(row, dict) and row.get("save_id")}
        tavern_persona = self._bound_portrait_persona(record, tavern_persona, saves_by_id=saves_by_id)
        resolved = self._resolve_protagonist_portraits(record, tavern_persona)
        baseline = self.dossiers.protocol_baseline()
        existing_titles = self._existing_worldbook_titles()
        try:
            audit = audit_protagonist(record, baseline, existing_titles=existing_titles)
        except TypeError:
            audit = audit_protagonist(record, baseline)
        preset = export_official_preset(record)
        preset_warnings = preset_export_warnings(record)
        wb = export_session_worldbook(record)
        persona = export_user_persona(record)
        linked_event = None
        linked_id = (record.get("opening") or {}).get("linked_event_dossier_id") or ""
        if linked_id:
            try:
                ev_dos = load_dossier(linked_id, dossiers_dir=self.dossiers.dossiers_dir)
                linked_event = {
                    "dossier_id": linked_id,
                    "title": ev_dos.get("name") or linked_id,
                    "url": view_url(linked_id, port=self.port, view="graph" if ev_dos.get("event_graph") else "manuscript"),
                }
            except (FileNotFoundError, ValueError):
                linked_event = None
        base_detail = {
            "protagonist": record,
            "board": protagonist_build_board(record),
            "relations_preview": (
                protagonist_relations(self, record=record, with_worldbook=False, saves_by_id=saves_by_id)["relations_preview"]
                if record.get("save_bindings") or record["custom_start"].get("partners") or record.get("causal_web") else []
            ),
            "portraitResolved": resolved,
            "portrait_preview_url": resolved["cardUrl"],
            "portrait_full_url": resolved["fullUrl"],
            "hasPortraitOverride": resolved["hasPortraitOverride"],
            "portraitTargetKey": resolved["overrideTargetKey"],
            "audit": audit,
            "healthSummary": audit.get("healthSummary"),
            "worldbookPreflight": audit.get("worldbookPreflight"),
            "preflight": audit.get("preflight"),
            "exportsPreview": {
                "presetFilename": preset["filename"],
                "presetWarnings": preset_warnings,
                "worldbookFilename": wb["filename"],
                "worldbookEntries": wb["entries_preview"],
                "personaText": persona["content"],
            },
            "linkedEvent": linked_event,
            "tavernPersona": tavern_persona,
            "viewURL": view_url(port=self.port, view="protagonist", protagonist=record["protagonist_id"]),
        }
        from src.domain.protagonist import actions
        enrich_fn = getattr(actions, "enrich_protagonist_detail", None)
        if callable(enrich_fn):
            extra = enrich_fn(self, record, base_detail, baseline=baseline, saves_by_id=saves_by_id)
            if isinstance(extra, dict):
                base_detail.update(extra)
        return base_detail

    def protagonist_official_catalog(self, *, category: str = "", support: str = "", query: str = "") -> dict:
        from src.domain.protagonist.catalog import load_official_catalog

        catalog = load_official_catalog(dossiers_dir=self.dossiers.dossiers_dir, source_dlc_path=self.source_dlc_path)
        items = catalog["backgrounds"]
        if category and category != "all":
            items = [row for row in items if row.get("category") == category]
        if support in {"supported", "bare_hook"}:
            items = [row for row in items if (row.get("eventSupport") or {}).get("status") == support]
        if needle := query.strip().casefold():
            items = [
                row for row in items
                if needle in f"{row.get('name', '')} {row.get('description', '')} {row.get('author', '')} {row.get('requiredIdentity', '')} {row.get('requiredRace', '')} {row.get('requiredLocation', '')}".casefold()
            ]
        return {**catalog, "backgrounds": items}

    def protagonist_opening_archive(self) -> dict:
        from src.domain.protagonist.opening_archive import list_opening_archive

        return {"items": list_opening_archive(archive_dir=self.opening_archive_dir)}

    def protagonist_partner_candidates(self, query: str = "") -> dict:
        from src.domain.protagonist.partner_import import list_partner_candidates

        return {"candidates": list_partner_candidates(self, query=query)}

    def protagonist_export(self, protagonist_id: str, fmt: str = "preset") -> dict:
        from src.domain.protagonist import exports
        from src.domain.protagonist.preset_export import export_official_preset
        from src.domain.protagonist.exports import export_session_worldbook, export_user_persona
        from src.domain.protagonist.store import load_protagonist

        record = load_protagonist(protagonist_id, protagonists_dir=self.protagonists_dir)
        if fmt == "preset":
            return export_official_preset(record)
        if fmt == "worldbook":
            return export_session_worldbook(record)
        if fmt == "persona":
            return export_user_persona(record)
        ext_fn = getattr(exports, "export_extended_protagonist", None)
        if callable(ext_fn):
            return ext_fn(self, record, fmt)
        raise ValueError("请选择 preset、worldbook 或 persona 导出格式。")

    def protagonist_asset_path(self, protagonist_id: str, filename: str) -> Path:
        from src.domain.protagonist.store import resolve_protagonist_asset_path

        return resolve_protagonist_asset_path(protagonist_id, filename, protagonists_dir=self.protagonists_dir)

    @staticmethod
    def _with_protagonist_preferences(fn):
        def _wrapped(self, args: dict, *, origin: str = "web") -> dict:
            result = fn(self, args, origin=origin)
            if origin == "chat" and isinstance(result, dict):
                pid = args.get("protagonistId") or result.get("protagonistId")
                if not pid and isinstance(result.get("protagonist"), dict):
                    pid = result["protagonist"].get("protagonist_id")
                action = str(args.get("action") or "").strip()
                self._with_preferences(
                    result,
                    pid if isinstance(pid, str) and pid else None,
                    hash_only=action in _PROTAGONIST_WRITE_ACTIONS,
                )
            return result
        return _wrapped

    @_with_protagonist_preferences
    def protagonist_action(self, args: dict, *, origin: str = "web") -> dict:
        import base64
        from src.domain.protagonist.audit import audit_protagonist
        from src.domain.protagonist.partner_import import build_partner_from_source
        from src.domain.protagonist.event_dossier import spawn_event_dossier
        from src.domain.protagonist.opening_archive import (
            anonymize_opening_for_archive,
            delete_opening_archive_item,
            list_opening_archive,
            load_opening_archive_item,
            save_opening_archive_item,
        )
        from src.domain.protagonist.store import (
            create_protagonist,
            delete_protagonist,
            load_protagonist,
            rollback_protagonist,
            save_protagonist_portrait_asset,
            update_protagonist,
        )

        action = str(args.get("action") or "").strip()
        pid = str(args.get("protagonistId") or args.get("id") or "").strip()
        expected_rev = args.get("expectedRevision")
        op_id = args.get("operationId")
        data = args.get("data") if isinstance(args.get("data"), dict) else {}

        if action == "list":
            return self.protagonists_overview()
        if action == "tavern_saves":
            return {"tavernSaves": self.protagonist_tavern_saves(), "tavernPersona": self.protagonist_tavern_persona()}
        if action == "open_tavern_save":
            save_id = str(args.get("saveId") or data.get("saveId") or "").strip()
            return self.protagonist_tavern_save_detail(save_id)
        if action == "adopt_tavern_save":
            from src.domain.protagonist.save_payload import build_protagonist_payload_from_tavern_save
            from src.domain.protagonist.tavern_saves import get_tavern_save_protagonist

            save_id = str(args.get("saveId") or data.get("saveId") or "").strip()
            if not save_id:
                raise ValueError("请提供 saveId。")
            save_record = get_tavern_save_protagonist(save_id)
            payload = build_protagonist_payload_from_tavern_save(save_record)
            created = create_protagonist(payload, protagonists_dir=self.protagonists_dir, operation_id=op_id, adopt_save_id=save_id)
            self._copy_portrait_override(f"tavern_save:{save_id}", f"protagonist:{created['protagonist_id']}")
            detail = self.protagonist_detail(created["protagonist_id"])
            return {
                **detail,
                "protagonistId": created["protagonist_id"],
                "revision": created["revision"],
                "adoptedFromSaveId": save_id,
            }
        if action == "open":
            if not pid:
                raise ValueError("请提供 protagonistId。")
            return self.protagonist_detail(pid)
        if action == "official_openings":
            return self.protagonist_official_catalog(
                category=str(args.get("category") or data.get("category") or ""),
                support=str(args.get("support") or data.get("support") or ""),
                query=str(args.get("query") or data.get("query") or ""),
            )
        if action == "get_opening_archive":
            return {"item": load_opening_archive_item(args["openingId"], archive_dir=self.opening_archive_dir)}
        if action == "list_opening_archive":
            return self.protagonist_opening_archive()
        if action == "create":
            payload = data if data else {k: v for k, v in args.items() if k not in {"action", "operationId", "expectedRevision"}}
            created = create_protagonist(payload, protagonists_dir=self.protagonists_dir, operation_id=op_id)
            detail = self.protagonist_detail(created["protagonist_id"])
            return {**detail, "protagonistId": created["protagonist_id"], "revision": created["revision"]}
        if action == "update":
            if not pid:
                raise ValueError("请提供 protagonistId。")
            from src.domain.protagonist.actions import apply_protagonist_text_edits

            patch = dict(data) if data else {k: v for k, v in args.items() if k not in {"action", "protagonistId", "id", "expectedRevision", "operationId", "reason", "amend"}}
            amend_flag = bool(args.get("amend") or patch.pop("amend", False))
            reason = str(args.get("reason") or patch.pop("reason", None) or "更新主控档案")
            edit_receipts: list[dict] = []
            if any(k in patch and patch[k] is not None for k in ("edits", "textEdits", "text_edits")):
                existing = load_protagonist(pid, protagonists_dir=self.protagonists_dir, expected_revision=expected_rev)
                patch, edit_receipts = apply_protagonist_text_edits(existing, patch)
            updated = update_protagonist(
                pid, patch, reason=reason, expected_revision=expected_rev, operation_id=op_id,
                amend=amend_flag,
                protagonists_dir=self.protagonists_dir,
            )
            detail = self.protagonist_detail(updated["protagonist_id"])
            out = {**detail, "protagonistId": updated["protagonist_id"], "revision": updated["revision"]}
            if edit_receipts:
                out["editReceipts"] = edit_receipts
            return out
        if action == "delete":
            if not pid:
                raise ValueError("请提供 protagonistId。")
            removed = delete_protagonist(pid, expected_revision=expected_rev, protagonists_dir=self.protagonists_dir)
            try:
                reset_portrait_override(self.dossiers.dossiers_dir, f"protagonist:{pid}")
            except (OSError, ValueError, RuntimeError):
                pass
            return {"deleted": pid, "file": str(removed)}
        if action == "delete_version":
            from src.domain.protagonist.store import delete_protagonist_version
            version_id = args.get("versionId") or args.get("version_id") or data.get("versionId") or data.get("version_id")
            deleted = delete_protagonist_version(pid, version_id, expected_revision=expected_rev, protagonists_dir=self.protagonists_dir)
            return {**self.protagonist_detail(pid), "protagonistId": pid, "revision": deleted["revision"]}
        if action == "rollback":
            version_id = str(args.get("versionId") or data.get("versionId") or "").strip()
            if not pid or not version_id:
                raise ValueError("请提供 protagonistId 与 versionId。")
            rolled = rollback_protagonist(
                pid, version_id, expected_revision=expected_rev, operation_id=op_id,
                protagonists_dir=self.protagonists_dir,
            )
            detail = self.protagonist_detail(rolled["protagonist_id"])
            return {**detail, "protagonistId": rolled["protagonist_id"], "revision": rolled["revision"]}
        if action == "import_partner":
            source_ref = str(args.get("sourceRef") or data.get("sourceRef") or "").strip()
            if not pid or not source_ref:
                raise ValueError("请提供 protagonistId 与 sourceRef。")
            record = load_protagonist(pid, protagonists_dir=self.protagonists_dir, expected_revision=expected_rev)
            built = build_partner_from_source(
                self,
                source_ref,
                opening_relation=str(args.get("openingRelation") or data.get("openingRelation") or ""),
                visibility=str(args.get("visibility") or data.get("visibility") or "public"),
                is_contract=bool(args.get("isContract") if "isContract" in args else data.get("isContract", False)),
                affinity=args.get("affinity") if "affinity" in args else data.get("affinity"),
                cost=args.get("cost") if "cost" in args else data.get("cost"),
            )
            partner = built["partner"]
            suggested_causal = built.get("suggestedCausal")
            partners = [p for p in (record.get("custom_start", {}).get("partners") or []) if p.get("name") != partner["name"]]
            partners.append(partner)
            causal_web = list(record.get("causal_web") or [])
            if suggested_causal and not any(
                c.get("item_kind") == "partner" and c.get("item_name") == partner["name"] for c in causal_web
            ):
                causal_web.append(suggested_causal)
            updated = update_protagonist(
                pid,
                {"custom_start": {"partners": partners}, "causal_web": causal_web},
                reason=f"导入同行伙伴：{partner['name']}",
                expected_revision=record["revision"],
                operation_id=op_id,
                protagonists_dir=self.protagonists_dir,
            )
            detail = self.protagonist_detail(updated["protagonist_id"])
            return {
                **detail,
                "protagonistId": updated["protagonist_id"],
                "revision": updated["revision"],
                "importedPartner": partner,
                "suggestedCausal": suggested_causal,
            }
        if action == "remove_partner":
            partner_name = str(args.get("partnerName") or data.get("partnerName") or "").strip()
            if not pid or not partner_name:
                raise ValueError("请提供 protagonistId 与 partnerName。")
            record = load_protagonist(pid, protagonists_dir=self.protagonists_dir, expected_revision=expected_rev)
            partners = [p for p in (record.get("custom_start", {}).get("partners") or []) if p.get("name") != partner_name]
            causal_web = [
                c for c in (record.get("causal_web") or [])
                if not (c.get("item_kind") == "partner" and c.get("item_name") == partner_name)
            ]
            updated = update_protagonist(
                pid,
                {"custom_start": {"partners": partners}, "causal_web": causal_web},
                reason=f"移除同行伙伴：{partner_name}",
                expected_revision=record["revision"],
                operation_id=op_id,
                protagonists_dir=self.protagonists_dir,
            )
            detail = self.protagonist_detail(updated["protagonist_id"])
            return {**detail, "protagonistId": updated["protagonist_id"], "revision": updated["revision"], "removedPartner": partner_name}
        if action == "save_to_opening_archive":
            if pid:
                record = load_protagonist(pid, protagonists_dir=self.protagonists_dir)
                anonymize = args.get("anonymizeUser") if "anonymizeUser" in args else data.get("anonymizeUser", True)
                raw_tags = args.get("tags") if "tags" in args else data.get("tags")
                if isinstance(raw_tags, str):
                    tags_arg = [t.strip() for t in re.split(r"[\n,，、；;]+", raw_tags) if t.strip()]
                elif isinstance(raw_tags, list):
                    tags_arg = raw_tags
                else:
                    tags_arg = None
                item_payload = anonymize_opening_for_archive(
                    record,
                    title=str(args.get("title") or data.get("title") or ""),
                    category=str(args.get("category") or data.get("category") or "原创开局"),
                    tags=tags_arg,
                    anonymize_user=bool(anonymize),
                    notes=str(args.get("notes") or data.get("notes") or ""),
                )
                saved = save_opening_archive_item(item_payload, archive_dir=self.opening_archive_dir)
                updated = update_protagonist(
                    pid,
                    {"opening": {"archived_opening_id": saved["opening_id"]}},
                    reason=f"收录开局至通用开局模组档案馆：{saved['title']}",
                    expected_revision=record["revision"],
                    protagonists_dir=self.protagonists_dir,
                )
                return {
                    "opening": saved,
                    "items": list_opening_archive(archive_dir=self.opening_archive_dir),
                    "protagonist": updated,
                    "protagonistId": updated["protagonist_id"],
                    "revision": updated["revision"],
                    "viewURL": view_url(port=self.port, view="protagonist", section="archive"),
                }

            def _pick(*keys: str, default=None):
                for src in (data, args):
                    for k in keys:
                        if k in src and src[k] is not None:
                            return src[k]
                return default

            opening_id = str(_pick("opening_id", "openingId", default="") or "").strip()
            archive_payload: dict = {}
            if opening_id:
                archive_payload["opening_id"] = opening_id
            for field in (
                "title",
                "description",
                "greeting_text",
                "companion_hooks",
                "arc_beats",
                "notes",
                "origin_mode",
                "base_official_name",
            ):
                val = _pick(field)
                if val is not None:
                    archive_payload[field] = val
            cat_val = _pick("category")
            if cat_val is not None:
                archive_payload["category"] = cat_val
            elif not opening_id:
                archive_payload["category"] = "原创开局"
            loc_val = _pick("recommended_location", "start_location", "required_location")
            if loc_val is not None:
                archive_payload["recommended_location"] = loc_val
            id_val = _pick("recommended_identity", "required_identity")
            if id_val is not None:
                archive_payload["recommended_identity"] = id_val
            race_val = _pick("recommended_race", "required_race")
            if race_val is not None:
                archive_payload["recommended_race"] = race_val
            raw_tags = _pick("tags")
            if isinstance(raw_tags, str):
                archive_payload["tags"] = [t.strip() for t in re.split(r"[\n,，、；;]+", raw_tags) if t.strip()]
            elif isinstance(raw_tags, list):
                archive_payload["tags"] = raw_tags
            anon_val = _pick("anonymized", "anonymizeUser")
            if anon_val is not None:
                archive_payload["anonymized"] = bool(anon_val)
            elif not opening_id:
                archive_payload["anonymized"] = True
            saved = save_opening_archive_item(archive_payload, archive_dir=self.opening_archive_dir)
            return {
                "opening": saved,
                "items": list_opening_archive(archive_dir=self.opening_archive_dir),
                "viewURL": view_url(port=self.port, view="protagonist", section="archive"),
            }
        if action == "apply_opening_archive":
            opening_id = str(args.get("openingId") or data.get("openingId") or "").strip()
            if not pid or not opening_id:
                raise ValueError("请提供 protagonistId 与 openingId。")
            record = load_protagonist(pid, protagonists_dir=self.protagonists_dir, expected_revision=expected_rev)
            item = load_opening_archive_item(opening_id, archive_dir=self.opening_archive_dir)
            opening_patch = {
                "title": item.get("title") or "",
                "origin_mode": "archive_based",
                "base_archive_id": item["opening_id"],
                "base_official_name": item.get("base_official_name") or "",
                "greeting_text": item.get("greeting_text") or "",
                "companion_hooks": item.get("companion_hooks") or [],
                "arc_beats": item.get("arc_beats") or [],
            }
            patch: dict = {"opening": opening_patch}
            rec_loc = (
                item.get("recommended_location")
                or item.get("start_location")
                or item.get("required_location")
                or ""
            )
            if rec_loc and not (record.get("custom_start") or {}).get("start_location"):
                patch["custom_start"] = {"start_location": rec_loc}
            updated = update_protagonist(
                pid,
                patch,
                reason=f"套用开局模组：{item['title']}",
                expected_revision=record["revision"],
                operation_id=op_id,
                protagonists_dir=self.protagonists_dir,
            )
            detail = self.protagonist_detail(updated["protagonist_id"])
            return {**detail, "protagonistId": updated["protagonist_id"], "revision": updated["revision"], "appliedOpening": item}
        if action == "delete_opening_archive":
            opening_id = str(args.get("openingId") or args.get("opening_id") or data.get("openingId") or data.get("opening_id") or "").strip()
            if not opening_id:
                raise ValueError("请提供 openingId。")
            removed = delete_opening_archive_item(opening_id, archive_dir=self.opening_archive_dir)
            return {
                "deleted": opening_id,
                "file": str(removed),
                "items": list_opening_archive(archive_dir=self.opening_archive_dir),
                "viewURL": view_url(port=self.port, view="protagonist", section="archive"),
            }
        if action == "spawn_event_dossier":
            if not pid:
                raise ValueError("请提供 protagonistId。")
            record = load_protagonist(pid, protagonists_dir=self.protagonists_dir, expected_revision=expected_rev)
            spawned = spawn_event_dossier(
                self, record, protagonists_dir=self.protagonists_dir,
                expected_revision=record["revision"], operation_id=op_id,
            )
            detail = self.protagonist_detail(pid)
            return {**detail, **spawned, "protagonistId": pid, "revision": detail["protagonist"]["revision"]}
        if action == "set_portrait":
            if not pid:
                raise ValueError("请提供 protagonistId。")
            img_b64 = args.get("imageBase64") or data.get("imageBase64")
            saved_asset = None
            if isinstance(img_b64, str) and img_b64.strip():
                raw_b64 = img_b64.split(",", 1)[1] if "," in img_b64 and img_b64.startswith("data:") else img_b64
                raw_bytes = base64.b64decode(raw_b64)
                saved = save_protagonist_portrait_asset(
                    pid,
                    str(args.get("filename") or data.get("filename") or "portrait.png"),
                    raw_bytes,
                    title=str(args.get("title") or data.get("title") or ""),
                    protagonists_dir=self.protagonists_dir,
                    expected_revision=expected_rev,
                    operation_id=op_id,
                )
                updated = saved["protagonist"]
                saved_asset = saved.get("asset")
            else:
                portrait_patch = {}
                if "mode" in args or "mode" in data:
                    portrait_patch["mode"] = str(args.get("mode") if "mode" in args else data.get("mode"))
                if "activeIndex" in args or "activeIndex" in data:
                    portrait_patch["active_index"] = int(args.get("activeIndex") if "activeIndex" in args else data.get("activeIndex"))
                updated = update_protagonist(
                    pid,
                    {"portrait": portrait_patch},
                    reason="切换主控立绘封面",
                    expected_revision=expected_rev,
                    operation_id=op_id,
                    protagonists_dir=self.protagonists_dir,
                )
            detail = self.protagonist_detail(updated["protagonist_id"])
            res = {**detail, "protagonistId": updated["protagonist_id"], "revision": updated["revision"]}
            if saved_asset is not None:
                res["asset"] = saved_asset
            return res
        if action == "export":
            if not pid:
                raise ValueError("请提供 protagonistId。")
            fmt = str(args.get("format") or data.get("format") or "preset").strip()
            save_id = str(args.get("saveId") or data.get("saveId") or data.get("save_id") or "").strip()
            if fmt in {"active_save_worldbook", "active_save_pack"} and save_id and ":" not in fmt:
                fmt = f"{fmt}:{save_id}"
            exported = self.protagonist_export(pid, fmt)
            return {**exported, "protagonistId": pid, "viewURL": view_url(port=self.port, view="protagonist", protagonist=pid, tab="causal")}
        from src.domain.protagonist import actions
        extra_handler = getattr(actions, "dispatch_extended_protagonist_action", None)
        if callable(extra_handler):
            handled = extra_handler(self, action, args, origin=origin)
            if handled is not None:
                return handled
        raise ValueError(f"不支持的主控档案操作：{action or '空'}")

    def presentation(self, args: dict) -> dict:
        if any(key in args for key in ("draftId", "draft", "packId")):
            from .domain_tools import navigation

            return navigation(self, {**args, "pageView": "expansions"})
        if "protagonistId" in args or "saveId" in args:
            if "protagonistId" in args and "saveId" in args:
                raise ValueError("请勿同时指定主控 protagonistId 与酒馆存档 saveId。")
            if "protagonistTab" in args and "tab" in args and args["protagonistTab"] != args["tab"]:
                raise ValueError("protagonistTab 与 tab 取值不一致。")
            allowed_tabs = {"persona", "combat", "opening", "growth", "build", "causal", "rumors"}
            raw_tab = args.get("protagonistTab") if "protagonistTab" in args else args.get("tab")
            tab = str(raw_tab or "persona").strip()
            if raw_tab is not None and tab not in allowed_tabs:
                raise ValueError("主控档案没有所选页签，可选 persona / combat / opening / growth。")
            if tab not in allowed_tabs:
                tab = "persona"
            if "saveId" in args:
                sid = str(args.get("saveId") or "").strip()
                if not sid:
                    raise ValueError("请提供有效的酒馆存档编号 saveId。")
                detail = self.protagonist_tavern_save_detail(sid)
                save = detail.get("tavernSave") or detail.get("save") or detail
                url = view_url(port=self.port, view="protagonist", save=sid, tab=tab)
                title = str(save.get("name") or "酒馆存档主控")
                body = (
                    save.get("appearance")
                    or save.get("current_location")
                    or save.get("world_time")
                    or f"酒馆存档主控：{title}"
                )
                label = f"打开酒馆存档主控 · {title}"
                return {
                    "kind": "protagonist",
                    "saveId": sid,
                    "tab": tab,
                    "title": title,
                    "body": str(body)[:1800],
                    "tavernSave": save,
                    "board": detail.get("board"),
                    "linkLabel": label,
                    "viewURL": url,
                    "markdownLink": f"[{label}]({url})",
                }
            pid = str(args.get("protagonistId") or "").strip()
            detail = self.protagonist_detail(pid)
            record = detail["protagonist"]
            url = view_url(port=self.port, view="protagonist", protagonist=pid, tab=tab)
            title = record.get("name") or "主控档案"
            persona = record.get("persona") or {}
            opening = record.get("opening") or {}
            body = opening.get("greeting_text") or persona.get("personality_core") or record.get("epithet") or "主控档案已就绪。"
            label = f"打开主控档案 · {title}"
            return {
                "kind": "protagonist",
                "protagonistId": pid,
                "tab": tab,
                "title": title,
                "body": body[:1800],
                "protagonist": record,
                "portraitResolved": detail["portraitResolved"],
                "audit": detail["audit"],
                "linkLabel": label,
                "viewURL": url,
                "markdownLink": f"[{label}]({url})",
            }
        if "rehearsal" in args:
            if args.keys() != {"rehearsal"} or not isinstance(args["rehearsal"], dict):
                raise ValueError("请一次打开一个角色的试戏房。")
            page = self.call("md_rehearsal", {**args["rehearsal"], "action": "context"})
            actor, url = page["actor"], page["viewURL"]
            title = f"{actor['name']} · 试戏房"
            label = "打开角色试戏房"
            return {"kind": "rehearsal", "title": title, "body": title, "viewURL": url,
                    "linkLabel": label, "markdownLink": f"[{label}]({url})"}
        if "reportKey" in args:
            from src.simulation.tactical_report import open_tactics_report

            if args.keys() - {"reportKey", "caseId", "round"}:
                raise ValueError("请一次打开一份战报。")
            return open_tactics_report(self, args)
        if "reportId" in args and args["reportId"] is not None:
            if not args.get("dossierId"):
                raise ValueError("打开已保存战报需要同时提供 dossierId 与 reportId。")
            if args.keys() - {"dossierId", "branchId", "reportId", "round"}:
                raise ValueError("请一次打开一份战报。")
            dossier, direction = self.dossiers.load_direction(args)
            report_id = str(args["reportId"]).strip()
            report = (direction.get("_battle_reports") or {}).get(report_id)
            if not isinstance(report, dict):
                raise FileNotFoundError("找不到该档案下的指定战报。")
            round_no = args.get("round")
            if round_no is not None:
                rounds = report.get("rounds") or []
                if isinstance(round_no, bool) or not isinstance(round_no, int) or not (1 <= round_no <= max(1, len(rounds))):
                    raise ValueError("所选回放回合超出战报范围。")
            branch_id = args.get("branchId") or "main"
            url = view_url(args["dossierId"], port=self.port, branch=branch_id, battle=report_id, round=round_no)
            title = str(report.get("title") or "战斗回放")
            label = "查看档案战报"
            page = {
                "kind": "report",
                "title": title,
                "value": report,
                "dossierId": args["dossierId"],
                "branchId": branch_id,
                "reportId": report_id,
                "viewURL": url,
                "linkLabel": label,
                "markdownLink": f"[{label}]({url})",
                "body": title,
            }
            if round_no is not None:
                page["displayedRound"] = round_no
            return self.enrich_battle_page(page)
        if any(key in args for key in ("buildBoard", "actionInfo", "battleReport")):
            from src.domain.studio_showcase import present
            direction = None
            if "buildBoard" in args and ("dossierId" in args or "branchId" in args):
                dossier, direction = self.dossiers.load_direction(args)
                direction = {**direction, "name": dossier["name"]}
            present_kwargs = {
                "port": self.port,
                "cache": self.showcase_cache,
                "baseline_loader": self.dossiers.protocol_baseline,
                "dossier": direction,
            }
            if "service" in inspect.signature(present).parameters:
                present_kwargs["service"] = self
            page = present(args, **present_kwargs)
            return self.enrich_battle_page(page)
        if "sourceRef" in args:
            if "refId" in args and args["refId"] != args["sourceRef"]:
                raise ValueError("请只指定一个来源条目。")
            args = {**args, "refId": args["sourceRef"]}
        did, ref = args.get("dossierId"), args.get("refId")
        branch = args.get("branchId", "main")
        if args.get("proposalId"):
            raise ValueError("旧版提案审阅已下线，请直接打开档案并在「版本与演化」中对比版本。")
        if "branchId" in args and not did:
            raise ValueError("请选择一份档案或一个来源条目。")
        if args.get("versionId") and not did:
            raise ValueError("指定历史版本 versionId 时须同时提供 dossierId。")
        detail = {}
        if ref:
            entry = self.source_page(args)
            kind, title, body = "source", entry["title"], entry["content"]
            detail = {"sourceLabel": entry["source_label"], "truncated": entry["nextOffset"] is not None,
                      "bodyFormat": entry.get("bodyFormat", "text"),
                      "sourceIncomplete": entry.get("sourceIncomplete", False)}
            if detail["sourceIncomplete"]:
                detail["sourceLabel"] += " · 留存记录有截断"
            arrangement = entry.get("readingArrangement") or {}
            reading = arrangement.get("readingView") or entry.get("readingView")
            if reading is not None:
                if not ref.startswith("candlc_framework:"):
                    from src.domain.character.character_panel import read_character_panel
                    panel = read_character_panel(args, source_entry=entry, installed_portraits=self.installed_portraits(),
                                                 installed_gallery_urls=self.installed_gallery_urls(),
                                                 baseline_loader=self.dossiers.protocol_baseline,
                                                 dossiers_dir=self.dossiers.dossiers_dir,
                                                 source_state=self.source_project_state(ref),
                                                 service=self)
                    if panel["available"] and panel["source"]["contentSHA256"] == entry["contentSHA256"]:
                        # Send one confirmed edition. The local page offers all editions and the full skill list.
                        facts = dict(panel["saved"] or panel["static"])
                        facts.pop("build", None)
                        facts.pop("buildCompliance", None)
                        omitted = []
                        for field in ("skills", "equipment", "profile", "identity", "quote"):
                            if len(json.dumps(facts, ensure_ascii=False)) <= 12_000:
                                break
                            if facts.get(field):
                                omitted.append(field)
                                facts.pop(field)
                        detail["characterPanel"] = {"characterName": panel["characterName"],
                            "portrait": panel["portrait"], "edition": "save" if panel["saved"] else "entry",
                            "facts": facts, "omitted": omitted, "gallery": panel["gallery"]}
                # Bound the embedded card. The local source page has the complete reading view and original.
                sections, available = [], 18_000
                for section in reading["sections"]:
                    cost = len(section["heading"]) + len(section["text"]) + 48
                    if cost > available:
                        if available > len(section["heading"]) + 48:
                            sections.append({**section, "text": section["text"][:available - len(section["heading"]) - 48]})
                        break
                    sections.append(section)
                    available -= cost
                limited = sections != reading["sections"]
                title = reading["title"]
                detail.update(readingView={**reading, "sections": sections}, readingLimited=limited, truncated=limited)
                body = "\n\n".join("\n".join(filter(None, (s["heading"], s["text"]))) for s in sections)[:1800]
            tab = args.get("tab")
            if tab is not None and tab not in {"persona", "combat", "raw", "evolution", "overview", "story", "flow", "graph"}:
                raise ValueError("该来源条目没有所选页签。")
            url = view_url(port=self.port, sourceRef=ref, dossier=did, branch=branch if did else None, stage=args.get("stage"), tab=tab)
            label = "查看来源条目" if reading is not None else "查看来源原文"
        elif did:
            ctx = self.context(args)
            tab = args.get("tab")
            allowed_dossier_tabs = (
                {"overview", "story", "flow", "graph", "raw", "evolution"}
                if ctx.get("kind") == "event"
                else {"persona", "combat", "raw", "evolution"}
            )
            if tab is not None and tab not in allowed_dossier_tabs:
                raise ValueError("这个档案没有所选页签。")
            kind, title = "dossier", ctx["name"]
            version_id = str(args.get("versionId") or "").strip() or None
            detail = {"dossierId": did, "branchId": branch, "tavernStatus": ctx["tavernStatus"]}
            if tab:
                detail["tab"] = tab
            if version_id:
                ver = self.dossiers.version(did, version_id, branch)
                cleaned_ver_md = readable_preview_markdown(ctx.get("name") or "", ver.get("formal_markdown") or "")
                body = cleaned_ver_md or ctx.get("tagline") or "该历史版本尚未起草正文。"
                detail["versionId"] = version_id
                if ver.get("edit_version"):
                    detail["editVersion"] = ver["edit_version"]
            else:
                body = ctx.get("formal_markdown") or ctx.get("rawEntryPreview") or ctx.get("tagline") or "尚未起草正文。"
                if (reading := ctx.get("manuscriptReading")) is not None:
                    body = "\n\n".join("\n".join(filter(None, (section["heading"], section["text"])))
                                        for section in reading["sections"]) or "完整模板可在档案的「原始条目」查看。"
            url = view_url(did, port=self.port, branch=branch, tab=tab, version=version_id)
            label = "查看事件档案" if ctx.get("kind") == "event" else "查看角色档案"
        else:
            kind, title, body = "catalog", "角色档案", "可在命定织谱打开已收录的人物和故事。"
            url, label = view_url(port=self.port), "打开角色档案"
        # AGY limits the stored result size. The link always targets the full original.
        if len(body) > 48_000:
            body, detail["truncated"] = body[:48_000], True
        return {"kind": kind, "title": title, "body": body, "linkLabel": label, "viewURL": url,
                "markdownLink": f"[{label}]({url})", **detail}

    def graph(self, args: dict) -> dict:
        action = args["action"]
        if action == "extract":
            return inspect_graph(
                args.get("uid"),
                db_path=self.db_path,
                port=self.port,
                source_dlc_path=self.source_dlc_path,
                source_ref=args.get("sourceRef") or args.get("refId"),
            )
        context = self.optional_context(args)
        if action == "read":
            if not context.get("event_graph"):
                raise ValueError("此方向尚无已采用的事件图。")
            return {"draft": context["event_graph"], "viewURL": view_url(context["dossier_id"], port=self.port,
                    branch=context["branchId"], view="graph"), "source": "confirmed"}
        return event_preview(args["draft"], combat_enabled=bool(context.get("combat_enabled")))

    def audit_export(self, args: dict) -> dict:
        fmt = args.get("format", "whole_entry")
        if fmt == "voice_worldbook" or "triggerNames" in args:
            raise ValueError("voice_worldbook 已正式下线，请改用 whole_entry 整条替换或 collection 自建合集导出。")
        if fmt == "whole_entry":
            return self._whole_entry(args)
        if fmt == "collection":
            return self._collection()
        if fmt == "independent_oc":
            exact_text(args.get("userQuote"), "要求导出独立世界书的玩家原话")
            ref = args.get("refId")
            paths = {"primary_dlc": self.source_dlc_path} if self.source_dlc_path and str(ref).startswith("primary_dlc:uid:") else None
            role, filename, _, entry = worldbook_entry(ref, paths)
            if role == "candlc_framework":
                raise ValueError("所选条目来自战斗协议，请选择角色所在的世界书。")
            receipt = export_oc(entry, args.get("entrySHA256"), dist=self.dist_dir, port=self.port)
            return {**receipt, "refId": ref, "sourceFile": filename}
        if fmt in {"patches", "approve_patch"}:
            return audit_patch(
                args,
                patches_dir=self.patches_dir,
                db_path=self.db_path,
                port=self.port,
                source_dlc_path=self.source_dlc_path,
            )
        if fmt == "compat":
            exact_text(args.get("userQuote"), "要求打包兼容版的用户原话")
            manifest = package_compat(patches_dir=self.patches_dir, source_dlc_path=self.source_dlc_path, dist_dir=self.dist_dir)
            return {"format": fmt, "path": manifest["output_dlc"], "manifest": manifest,
                    "viewURL": view_url(port=self.port, view="workshop")}
        if fmt == "patch":
            exact_text(args.get("userQuote"), "要求生成待审补丁的用户原话")
        context = self.context(args)
        if args.get("expectedRevision", context["revision"]) != context["revision"]:
            raise DossierConflict("档案已更新，请重新读取要导出的版本。")
        portrait_meta = {}
        override = None
        try:
            dossier, direction = self.dossiers.load_direction(args)
            installed, _ = current_entry(dossier, direction, self.source_dlc_path)
            override = resolve_export_portrait_override(self.dossiers.dossiers_dir, dossier, direction, installed)
            portrait_meta = portrait_export_summary(override)
            if fmt in {"json", "ejs"} and context.get("combat_enabled") and context.get("structured_draft") and portrait_meta.get("portraitExternalCount"):
                context = {
                    **context,
                    "structured_draft": apply_external_portraits_to_design(
                        {"name": context["name"], **context["structured_draft"]}, override
                    ),
                }
        except (FileNotFoundError, ValueError, KeyError):
            portrait_meta = {}
            override = None
        exported = export_dossier(context, fmt, db_path=self.db_path, patches_dir=self.patches_dir,
            dist_dir=self.dist_dir, port=self.port)
        if (
            fmt == "json"
            and portrait_meta.get("portraitExternalCount")
            and not (context.get("combat_enabled") and context.get("structured_draft"))
            and not context.get("event_graph")
            and override is not None
        ):
            from src.domain.dossier.dossier_worldbook import _inject_external_portraits_into_body, _ordered_external_items
            from src.protocol.ejs_auditor import static_check

            external_items = _ordered_external_items(override)
            if external_items and exported.get("path"):
                art_path = filesystem_path(Path(exported["path"]))
                wb = json.loads(art_path.read_text(encoding="utf-8"))
                entries = wb.get("entries") if isinstance(wb, dict) else None
                if isinstance(entries, dict) and entries:
                    first_entry = next(iter(entries.values()))
                    if isinstance(first_entry, dict):
                        updated_body = _inject_external_portraits_into_body(
                            str(first_entry.get("content") or ""), context["name"], external_items
                        )
                        audit_res = static_check(updated_body)
                        if audit_res.get("ok"):
                            first_entry["content"] = updated_body
                            raw_text = json.dumps(wb, ensure_ascii=False, indent=2)
                            digest = sha256_text(raw_text)
                            relative = Path(context["dossier_id"]) / context["branchId"] / digest[:20] / "worldbook.json"
                            new_path = assert_writable_path(self.dist_dir / "studio" / relative)
                            raw_bytes = raw_text.encode("utf-8")
                            if not new_path.exists() or new_path.read_bytes() != raw_bytes:
                                _atomic_write(new_path, raw_bytes)
                            exported = {
                                **exported,
                                "path": str(new_path),
                                "sha256": digest,
                                "downloadURL": view_url(port=self.port, artifact=relative.as_posix()),
                            }
        return {**exported, **portrait_meta}

    def dossier_diff(self, args: dict) -> dict:
        return self.dossiers.compare(args)

    def dossier_export_artifact(self, fmt: str, digest: str) -> Path:
        return export_artifact(self.dist_dir, fmt, digest)

    @staticmethod
    def _strip_workshop_overlay_entry(entry: dict) -> tuple[dict, list[str]]:
        """为绑定第三方工坊条目的方式 A 导出剥离工坊标记与 [WS] 前缀，生成独立覆盖条目。"""
        from src.domain.character.independent_oc import build_independent_worldbook

        warnings: list[str] = []
        sig = inspect.signature(build_independent_worldbook).parameters
        try:
            kwargs: dict = {"all_workshop_fields": True}
            if "allow_title_mention" in sig:
                kwargs["allow_title_mention"] = True
            built = build_independent_worldbook(entry, **kwargs)
            entries_map = (built.get("worldbook") or built).get("entries") or {}
            cleaned = next(iter(entries_map.values()))
            if isinstance(built.get("warnings"), list):
                warnings.extend(str(w) for w in built["warnings"] if w)
            return deepcopy(cleaned), warnings
        except ValueError as exc:
            warnings.append(str(exc))
            cleaned = deepcopy(entry)
            for container_key in ("extra", "extensions"):
                box = cleaned.get(container_key)
                if isinstance(box, dict):
                    for key in list(box):
                        if str(key).startswith("cw_") or key in {"workshop", "workshop_id", "workshop_meta"}:
                            box.pop(key, None)
            for key in list(cleaned):
                if str(key).startswith("cw_"):
                    cleaned.pop(key, None)
            comment = str(cleaned.get("comment") or "")
            cleaned["comment"] = re.sub(r"^\s*\[WS\]\s*", "", comment, flags=re.I)
            content = str(cleaned.get("content") or "")
            cleaned["content"] = re.sub(
                r"<!--\s*poem-workshop-meta[\s\S]*?-->\s*", "", content, flags=re.I
            )
            cleaned["uid"] = int(sha256_text(f"overlay:{cleaned.get('comment')}:{cleaned.get('uid')}")[:12], 16)
            return cleaned, warnings

    def _prepare_whole_entry_with_meta(self, args: dict):
        dossier, direction = self.dossiers.load_direction(args)
        if args.get("expectedRevision", dossier["revision"]) != dossier["revision"]:
            raise DossierConflict("档案已更新，请重新读取要导出的版本。")
        installed, _ = current_entry(dossier, direction, self.source_dlc_path)
        binding = direction.get("tavern_binding") or {}
        is_workshop = bool(binding.get("workshop") or (installed and installed.workshop))
        override = resolve_export_portrait_override(self.dossiers.dossiers_dir, dossier, direction, installed)
        entry = exportable_entry(
            dossier,
            direction,
            installed,
            dossiers_dir=self.dossiers.dossiers_dir,
            portrait_override=override,
        )
        meta = dict(portrait_export_summary(override))
        if is_workshop:
            entry, overlay_warnings = self._strip_workshop_overlay_entry(entry)
            src_book = (installed.filename if installed else None) or binding.get("source_file") or binding.get("filename") or ""
            src_uid = (installed.entry.get("uid") if installed else None) if installed else binding.get("uid")
            src_title = (
                (installed.entry.get("comment") or installed.entry.get("name")) if installed else None
            ) or binding.get("title") or dossier.get("name") or ""
            src_disabled = bool(installed.entry.get("disable")) if installed else False
            src_ref = (installed.ref if installed else None) or binding.get("ref") or ""
            checklist = [{
                "bookName": src_book,
                "uid": src_uid,
                "title": str(src_title),
                "disabled": src_disabled,
                "relapsed": not src_disabled,
                "sourceRef": src_ref,
            }]
            meta.update(
                deliveryMode="overlay_a",
                disableChecklist=checklist,
                recommendation={
                    "mode": "overlay_a",
                    "modeLabel": "方式 A · 独立去标覆盖包",
                    "hint": "已自动剥离工坊标记生成独立覆盖包（方式 A），请在酒馆原书中停用对应旧条；如同时魔改多条或整本深改，可前往「工坊更新对比」合打覆写包或生成方式 B 整本兼容版。",
                    "workshopUpdateURL": "/?view=workshop&tab=updates",
                },
            )
            if overlay_warnings:
                meta["warnings"] = overlay_warnings
        return entry, installed, meta

    def _prepare_whole_entry(self, args: dict):
        entry, installed, _ = self._prepare_whole_entry_with_meta(args)
        return entry, installed

    def _whole_entry(self, args: dict) -> dict:
        entry, installed, export_meta = self._prepare_whole_entry_with_meta(args)
        result = publish_worldbook({str(entry["uid"]): entry}, "whole_entry", dist=self.dist_dir, port=self.port)
        is_overlay = export_meta.get("deliveryMode") == "overlay_a"
        target = (
            {"uid": installed.entry["uid"], "title": installed.entry.get("comment"),
             "sourceRef": installed.ref, "sourceFile": installed.filename,
             "protected": installed.protected, "disabled": bool(installed.entry.get("disable"))}
            if installed and not installed.reference_only
            else None
        )
        return {
            **result,
            "content": entry["content"],
            "uid": entry["uid"],
            "sourceRef": installed.ref if installed else None,
            "replacementTarget": None if is_overlay else target,
            **export_meta,
        }

    def _collection(self) -> dict:
        entries, used = {}, set()
        external_total = 0
        has_local_only = False
        local_only_note = ""
        for dossier in iter_dossiers(dossiers_dir=self.dossiers.dossiers_dir):
            directions = {"main": dossier, **(dossier.get("branches") or {})}
            for branch, direction in sorted(directions.items()):
                if not direction.get("include_in_collection"):
                    continue
                try:
                    installed, _ = current_entry(dossier, direction, self.source_dlc_path)
                    if not collection_eligible(direction, installed):
                        raise ValueError("该来源属于工坊维护或只读引用。")
                    override = resolve_export_portrait_override(self.dossiers.dossiers_dir, dossier, direction, installed)
                    meta = portrait_export_summary(override)
                    external_total += int(meta.get("portraitExternalCount") or 0)
                    if meta.get("portraitLocalOnly"):
                        has_local_only = True
                        local_only_note = meta.get("portraitExportNote") or local_only_note
                    entry = exportable_entry(
                        dossier,
                        direction,
                        installed,
                        dossiers_dir=self.dossiers.dossiers_dir,
                        portrait_override=override,
                    )
                    entry = collection_entry(entry, f"{dossier['dossier_id']}:{branch}", used)
                except ValueError as exc:
                    branch_name = direction.get("branch_name")
                    title = dossier["name"] + (f" · {branch_name}" if branch_name else "")
                    raise ValueError(f"自建合集的「{title}」无法导出。{exc}") from exc
                entries[str(entry["uid"])] = entry
        if not entries:
            raise ValueError("自建合集还没有已标记纳入的完整条目。")
        receipt = publish_worldbook(entries, "collection", dist=self.dist_dir, port=self.port)
        if external_total:
            receipt["portraitExternalCount"] = external_total
            receipt["portraitLocalOnly"] = False
        if has_local_only:
            receipt["portraitLocalOnly"] = True
            receipt["portraitExportNote"] = local_only_note
        return receipt

    def call(self, name: str, args: dict) -> dict:
        from .domain_tools import DOMAIN_TOOLS, call_domain, navigation

        if name in DOMAIN_TOOLS:
            result = call_domain(self, name, args)
            if isinstance(result, dict):
                dom_action = str(args.get("action") or "").strip()
                if name == "md_era_legacy":
                    pid = args.get("protagonist_id") or result.get("protagonist_id")
                    if not pid and isinstance(result.get("chronicle"), dict):
                        pid = result["chronicle"].get("protagonist_id")
                    self._with_preferences(
                        result,
                        pid if isinstance(pid, str) and pid else None,
                        hash_only=dom_action in _ERA_LEGACY_WRITE_ACTIONS,
                    )
                elif name == "md_workshop_pack":
                    eid = args.get("id") or result.get("id")
                    if not eid and isinstance(result.get("draft"), dict):
                        eid = result["draft"].get("id")
                    proj_id = (
                        f"exp_{eid}"
                        if isinstance(eid, str) and eid and not eid.startswith("exp_")
                        else (eid if isinstance(eid, str) and eid else None)
                    )
                    self._with_preferences(
                        result,
                        proj_id,
                        hash_only=dom_action in _WORKSHOP_WRITE_ACTIONS,
                    )
            return result
        if name == "md_open_page" and args.get("buildBoard") is not None and args.get("pageView") in {"build", "characters"}:
            cleaned_args = {k: v for k, v in args.items() if k not in {"pageView", "tab"}}
            return self.presentation(cleaned_args)
        if name == "md_open_page" and "pageView" in args:
            return navigation(self, args)
        if name == "md_open_page":
            return self.presentation(args)
        if name == "md_protagonist":
            return self.protagonist_action(args, origin="chat")
        if name == "md_reading_arrangement":
            from src.domain.reading_arrangement import reading_arrangement

            return reading_arrangement(self, args)
        if name == "md_condensed_arrangement":
            from src.domain.condensed_arrangement import condensed_arrangement_action

            return condensed_arrangement_action(self, args)
        if name == "md_lorebook_sim":
            from src.interface.routes.lorebook_sim_routes import lorebook_sim_action

            return lorebook_sim_action(self, args)
        if name == "md_consistency_playtest":
            from src.simulation.consistency_playtest import consistency_playtest_action

            return consistency_playtest_action(self, args)
        if name == "md_rehearsal":
            from src.domain.character.rehearsal import rehearsal

            result = rehearsal(self, args, origin="chat")
            if isinstance(result, dict):
                did = args.get("dossierId")
                if not did and isinstance(result.get("actor"), dict):
                    did = result["actor"].get("dossierId")
                if not did:
                    ref = args.get("sourceRef") or (
                        result["actor"].get("sourceRef") if isinstance(result.get("actor"), dict) else None
                    )
                    if isinstance(ref, str) and ref.strip():
                        did = "src_" + sha256_text(ref.strip())[:16]
                reh_action = str(args.get("action") or "").strip()
                self._with_preferences(
                    result,
                    did if isinstance(did, str) and did else None,
                    hash_only=reh_action in _REHEARSAL_WRITE_ACTIONS,
                )
            return result
        if name in {"md_search_history", "md_inspect_history"}:
            from src.core.history_search import HistorySearch

            archive = HistorySearch()
            if name == "md_inspect_history":
                item = archive.inspect(args["refId"], as_of=args.get("asOf"), offset=args.get("offset", 0))
                item["viewURL"] = view_url(port=self.port, sourceRef=item["refId"])
                return item
            return archive.search(args["query"], sources=args.get("sources"), as_of=args.get("asOf"),
                                  source_id=args.get("sourceId"), limit=args.get("limit", 8))
        if name == "md_search_knowledge":
            if args.get("mode") == "authored_characters":
                return authored_characters(args.get("author"))
            if not args.get("query"):
                raise ValueError("请提供检索词，或选择按作者清点。")
            stages = args.get("sources") or list(SOURCE_LABELS)
            hits = search_local_knowledge(args["query"], sources=stages, limit=args.get("limit", 8))
            return {"results": hits, "nextAction": (
                "读命中条目的原文和归属。玩家确认的作者优先；复制条目可能沿用模板署名和工坊键。"
                "有多个版本且差异影响本轮时，沿用已定版本或只问一次。"
                "搜索命中仅表示词语相近。给玩家展示实际引用的原文时，用 md_open_page 的 refId。"
                if hits else "没有找到对应条目。可换人物、地点或规则的原名查找；创作设想保留为提议。")}
        if name == "md_inspect_entry":
            from src.domain.knowledge_base import MCP_ENTRY_PAGE_SIZE

            effective_limit = args.get("limit") if args.get("limit") is not None else MCP_ENTRY_PAGE_SIZE
            if "refId" in args:
                return self.reference({**args, "limit": effective_limit})
            entry = read_entry(args["uid"], self.db_path, source_dlc_path=self.source_dlc_path)
            page = entry_page(entry.pop("content"), args.get("offset", 0), effective_limit)
            return {**page, **entry}
        if name == "md_stage_rules":
            return self.stage_rules(args)
        if name == "md_preferences":
            return self.chat_preferences(args)
        if name == "md_dossier_list":
            action = args.get("action", "list")
            if action == "tavern_characters":
                all_rows = self.tavern_characters(include_build=False)["characters"]
                raw_query = str(args.get("query") or "").strip()
                raw_clues = [str(c).strip() for c in (args.get("clues") or []) if isinstance(c, str) and c.strip()]
                limit = args.get("limit") if isinstance(args.get("limit"), int) and args.get("limit") > 0 else None
                rows = all_rows
                if raw_query or raw_clues:
                    q_lower = raw_query.casefold()
                    q_terms = [t for t in q_lower.split() if t]
                    c_terms = [c.casefold() for c in raw_clues]

                    def _matches_tavern_char(row: dict) -> bool:
                        haystack = " ".join(
                            str(part) for part in (
                                row.get("name"),
                                row.get("sourceRef"),
                                row.get("sourceLabel"),
                                row.get("author"),
                                *(row.get("aliases") or ()),
                            ) if part
                        ).casefold()
                        if q_terms and not (q_lower in haystack or all(term in haystack for term in q_terms)):
                            return False
                        if c_terms and not any(term in haystack for term in c_terms):
                            return False
                        return True

                    rows = [row for row in all_rows if _matches_tavern_char(row)]
                matched_total = len(rows)
                if limit is not None:
                    rows = rows[:limit]
                projected = [
                    {k: row[k] for k in ("name", "sourceRef", "lifeTier", "sourceLabel", "url") if k in row}
                    for row in rows
                ]
                if raw_query or raw_clues or limit is not None:
                    return {"characters": projected, "total": matched_total, "totalInstalled": len(all_rows)}
                return {"characters": projected}
            if action == "events":
                from src.domain.event.event_showcase import event_catalog

                catalog = event_catalog(self.dossiers.dossiers_dir, port=self.port, source_dlc=self.source_dlc_path)
                all_events = catalog.get("events") or []
                raw_query = str(args.get("query") or "").strip()
                raw_clues = [str(c).strip() for c in (args.get("clues") or []) if isinstance(c, str) and c.strip()]
                raw_limit = args.get("limit")
                limit = raw_limit if isinstance(raw_limit, int) and not isinstance(raw_limit, bool) and raw_limit > 0 else None
                detail = args.get("detail", "summary")
                rows = all_events
                if raw_query or raw_clues:
                    q_lower = raw_query.casefold()
                    q_terms = [t for t in q_lower.split() if t]
                    c_terms = [c.casefold() for c in raw_clues]

                    def _matches_event(row: dict) -> bool:
                        haystack = " ".join(
                            str(part) for part in (
                                row.get("title"),
                                row.get("name"),
                                row.get("sourceRef"),
                                row.get("summary"),
                                row.get("dossierId"),
                                row.get("id"),
                                row.get("dlcGroup"),
                                row.get("sourceLabel"),
                                *(row.get("keywords") or ()),
                                *(row.get("locations") or ()),
                                *(row.get("characters") or ()),
                            ) if part
                        ).casefold()
                        if q_terms and not (q_lower in haystack or all(term in haystack for term in q_terms)):
                            return False
                        if c_terms and not any(term in haystack for term in c_terms):
                            return False
                        return True

                    rows = [row for row in all_events if _matches_event(row)]
                matched_total = len(rows)
                if limit is not None:
                    rows = rows[:limit]
                projected = rows if detail == "full" else [self._slim_event_row(row) for row in rows if isinstance(row, dict)]
                if raw_query or raw_clues or limit is not None:
                    return {"events": projected, "total": matched_total, "totalAvailable": len(all_events)}
                return {"events": projected}
            if action == "character_relations":
                from src.domain.character.character_relations import character_relations
                return character_relations(self, args)
            return self.dossiers.list(args.get("query", ""), lookup=True, clues=args.get("clues"),
                                      limit=args.get("limit", DEFAULT_LIMIT))
        if name in {"md_dossier_open", "md_dossier_record"}:
            clean_args = {k: v for k, v in args.items() if v is not None} if name == "md_dossier_open" else args
            action = clean_args.get("action")
            if name == "md_dossier_open" and (clean_args.get("fromSourceRef") or action == "open_from_source"):
                return self.open_dossier_from_source({**clean_args, "sourceRef": clean_args.get("fromSourceRef") or clean_args.get("sourceRef")})
            if action in {"bind_source", "delete_dossier"}:
                body = {**(clean_args.get("data") or {}), **clean_args}
                if action == "bind_source" and "sourceRef" not in body:
                    raise ValueError("请指定 sourceRef，解除绑定时传空字符串。")
                return (
                    self.bind_dossier_source(body, enforce_protected=True)
                    if action == "bind_source"
                    else self.delete_dossier_draft(body, enforce_protected=True)
                )
            if name == "md_dossier_open":
                result = self.dossiers.open(clean_args)
                name = str(clean_args.get("name") or "").strip()
                if name and not clean_args.get("dossierId"):
                    from src.domain.event.event_showcase import _installed_events
                    try:
                        characters = self.tavern_characters(include_build=False)["characters"]
                        events, _ = _installed_events(self.source_dlc_path, self.port)
                    except (OSError, ValueError, RuntimeError):
                        # Existing creations remain usable when the optional tavern inventory is unavailable.
                        return result
                    matches = [{"sourceRef": row["sourceRef"], "name": label} for row in [*characters, *events]
                               if (label := row.get("name") or row.get("title")) and
                               (name == label or (len(name) >= 2 and (name in label or label in name)))]
                    if matches:
                        result.update(matchedInstalledCandidates=matches,
                                      warning="酒馆里已有相近名称的作品。如要修订原作，请用 fromSourceRef 从原件开启修订。")
                return result
        if name == "md_dossier_context":
            if args.get("versionId"):
                version = self.dossiers.version(args["dossierId"], args["versionId"], args.get("branchId", "main"))
                return self._with_preferences(version, args["dossierId"])
            if args.get("compareInstalled"):
                return self._with_preferences(self.dossier_diff(args), args["dossierId"])
            full_ctx = self.context(args)
            if args.get("detail") == "full":
                return full_ctx
            return self._slim_dossier_context(full_ctx)
        if name == "md_dossier_record":
            return self._with_preferences(self.dossiers.change(args), args.get("dossierId"), hash_only=True)
        if name == "md_ejs_draft":
            return make_ejs_draft(args, self.optional_context(args), db_path=self.db_path,
                patches_dir=self.patches_dir, port=self.port, source_dlc_path=self.source_dlc_path)
        if name == "md_event_graph":
            return self.graph(args)
        if name == "md_audit_and_export":
            return self.audit_export(args)
        raise ValueError("未知工具。")
