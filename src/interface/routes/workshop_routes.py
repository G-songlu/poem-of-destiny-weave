"""工坊工具箱的本机只读接口和浏览器下载。"""

from __future__ import annotations

import io
import json
import re
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from src.core.module_compat import bind_legacy_module as _bind_legacy
from src.domain.asset_index import service_source_paths
from src.domain.dossier.dossier_worldbook import _dossier_entry, _uid
from src.domain.expansion import draft_store as _draft_store
from src.domain.expansion.draft_store import (
    _delete_draft,
    _list_drafts,
    _read_draft,
    _save_draft,
    delete_draft_entry,
    diff_draft_versions,
    get_draft_version_snapshot,
    inspect_linked_entries,
    link_dossier_to_draft,
    list_draft_versions,
    resolve_entries_for_compile,
    rollback_draft,
    sync_linked_entries,
)
from src.domain.expansion.preflight import run_expansion_preflight
from src.domain.expansion.worldbook_entries import _deterministic_uid, _validate_uid
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock, iter_dossiers, load_dossier
from src.domain.dossier.dossier_workflow import _catalog_kind, _direction
from src.domain.dossier.dossier_worldbook import build_entry, current_entry
from src.domain.expansion.engine import (
    EXPANSION_TEMPLATES,
    apply_recommended_directives,
    build_enable_replace_comment,
    compile_expansion_worldbook,
    parse_expansion_directives,
    scaffold_expansion_tree,
    scan_expansion_conflicts,
    verify_expansion_entries_ejs,
)
from src.domain.expansion.installed_catalog import (
    get_installed_expansion,
    list_installed_expansions,
    strip_entry_workshop_markers,
    strip_ws_prefix,
)
from src.domain.knowledge_base import _worldbook_rows, classify_role_tagged_entry, worldbook_entry
from src.protocol import combat_guardrail
from src.protocol.dossier_guardrail import RULE_TITLE_MAP, localize_rule_title, sanitize_finding_title
from src.protocol.entry_audits import audit_entries_batch, audit_entry_narrative_and_mvu, load_life_tier_scale_baseline
from src.protocol.entry_guardrail import _collect_batch_declared_prefixes
from src.core.safety import assert_writable_path, entry_name, get_source_paths, load_config, sha256_text
from src.core.text_edits import apply_text_edits, ensure_exclusive_content_edits
from src.core.portrait_cache import PortraitCache, PortraitUnavailable, portrait_key
from src.domain.character import portrait_overrides
from src.domain.workshop.submission import (
    CATEGORY_TO_DEFAULT_KIND,
    build_workshop_submission,
    export_submission_bundle,
    format_race_overview_line,
    parse_race_overview_spec,
    preflight_workshop_submission,
    submission_tag_spec,
    validate_race_overview_line,
)
from src.domain.workshop import submission_draft_store

_PREFIX = "/api/studio/wo27"
_TYPES = {"角色": "character", "事件": "event", "种族": "race", "扩展": "expansion"}
_AUDIT_TYPES = {kind: tag for tag, kind in _TYPES.items()}
_RACE_FIELDS = (
    "lifespan", "traits", "habitat", "society", "weakness", "positioning",
    "habit", "examples", "classification", "overview_line",
)
_RACE_QUERY_KEYS = frozenset({"race_name", "raw_line", *_RACE_FIELDS})
_BOOK_ROLES = ("official_worldbook", "candlc_framework", "primary_dlc", "bound_worldbook")
_COMBAT_LEVEL_TO_SEVERITY = {"red": "error", "yellow": "warning", "exempted": "exempted", "green": "info"}
_SEVERITY_SORT_RANK = {"error": 3, "warning": 2, "exempted": 1, "info": 0}
_COMBAT_RULE_LABELS = {
    **RULE_TITLE_MAP,
    "D-LAW-ACTIVE-COST": "法则主动消耗与协议不符",
    "D-LAW-COST-SOURCE": "法则主动消耗暂缺核对依据",
    "D-POWER-ACTIVE-COST": "权能主动消耗与协议不符",
    "D-POWER-COST-SOURCE": "权能主动消耗暂缺核对依据",
}


def _bound_worldbook_paths(service, paths=None):
    seen = set()
    result = []
    if isinstance(paths, dict):
        raw_bound = paths.get("bound_worldbook")
        candidates = raw_bound if isinstance(raw_bound, (list, tuple)) else ([raw_bound] if raw_bound else [])
        for item in candidates:
            if hasattr(item, "is_file") and item.is_file():
                key = str(item.resolve())
                if key not in seen:
                    seen.add(key)
                    result.append(item)
    if service is not None and hasattr(service, "character_books"):
        try:
            _, books = service.character_books()
        except (OSError, ValueError, RuntimeError, KeyError):
            books = ()
        for role, path, _ in books:
            if role == "bound_worldbook" and hasattr(path, "is_file") and path.is_file():
                key = str(path.resolve())
                if key not in seen:
                    seen.add(key)
                    result.append(path)
    return result


def _paths_with_bound(service, paths):
    enriched = dict(paths or {})
    bound = _bound_worldbook_paths(service, enriched)
    if bound:
        enriched["bound_worldbook"] = bound
    return enriched


def _source_paths(service):
    return service_source_paths(service, paths=get_source_paths(load_config()))


def _title(entry):
    return str(entry.get("comment") or entry.get("name") or "")


def _entry_kind(entry):
    title = _title(entry)
    tag = parse_expansion_directives(title)["category"]
    if tag == "角色":
        return classify_role_tagged_entry(title, entry.get("content", ""))
    return _TYPES.get(tag)


def _installed_entries(service, *, all_entries=False):
    _, books = service.character_books()
    # The installed preflight batch covers DLCs, mounted books and char archives; falls back to official-only.
    candidates = [(role, path, scoped) for role, path, scoped in books
                  if role in {"primary_dlc", "bound_worldbook", "char_archive_book"}]
    if not candidates:
        candidates = [(role, path, scoped) for role, path, scoped in books if role == "official_worldbook"]
    entries = []
    for role, path, scoped in candidates:
        if not path.is_file():
            continue
        prefix = f"{role}:file:{path.name}" if scoped else role
        for index, entry in enumerate(_worldbook_rows(path)):
            if not isinstance(entry, dict) or not isinstance(entry.get("content"), str):
                continue
            uid = str(entry.get("uid", index))
            kind = _entry_kind(entry)
            if kind not in _AUDIT_TYPES:
                kind = "general"
            if re.fullmatch(r"0|[1-9][0-9]*", uid) and (all_entries or kind in _AUDIT_TYPES):
                entries.append(({"sourceRef": f"{prefix}:uid:{uid}", "title": _title(entry), "kind": kind}, entry))
    return entries


def _dossier_row(dossier, direction):
    return {"dossierId": dossier["dossier_id"], "title": dossier["name"], "kind": _catalog_kind(direction)}


def _catalog(service, paths):
    dossiers = sorted(iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir),
                      key=lambda dossier: str(dossier.get("updated_at") or ""), reverse=True)
    overrides = portrait_overrides.all_overrides(service.dossiers.dossiers_dir)
    installed_portraits = service.installed_portraits()

    installed_rows = []
    for item, _ in _installed_entries(service):
        row = dict(item)
        ref = row["sourceRef"]
        ov = overrides.get(ref)
        if ov and ov.get("active"):
            row["portraitUrl"] = ov["active"].get("url") or ""
            row["portraitKey"] = ov["active"].get("portraitKey") or ""
        elif ref in installed_portraits:
            url = installed_portraits[ref]
            row["portraitUrl"] = url
            row["portraitKey"] = portrait_key(url)
        installed_rows.append(row)

    dossier_rows = []
    for dossier in dossiers:
        did = dossier["dossier_id"]
        portrait_meta = {}
        ov = overrides.get(f"dossier:{did}")
        if ov and ov.get("active"):
            portrait_meta["portraitUrl"] = ov["active"].get("url") or ""
            portrait_meta["portraitKey"] = ov["active"].get("portraitKey") or ""
        else:
            origin_ref = (dossier.get("tavern_binding") or {}).get("ref") or dossier.get("origin_source_ref") or ""
            origin_ov = overrides.get(origin_ref) if origin_ref else None
            if origin_ov and origin_ov.get("active"):
                portrait_meta["portraitUrl"] = origin_ov["active"].get("url") or ""
                portrait_meta["portraitKey"] = origin_ov["active"].get("portraitKey") or ""
            elif origin_ref and origin_ref in installed_portraits:
                url = installed_portraits[origin_ref]
                portrait_meta["portraitUrl"] = url
                portrait_meta["portraitKey"] = portrait_key(url)
        branches = [("main", dossier), *(dossier.get("branches") or {}).items()]
        for branch_id, direction in branches:
            if not isinstance(direction, dict):
                continue
            row = {**_dossier_row(dossier, direction), "branchId": branch_id, **portrait_meta}
            if branch_id != "main":
                branch_label = str(direction.get("branch_name") or branch_id).strip()
                row["branchName"] = branch_label
                row["title"] = f"{dossier['name']}（{branch_label}）"
            dossier_rows.append(row)

    return {"installed": installed_rows, "dossiers": dossier_rows}


def _entry_portrait_info(service, *, source_ref=None, dossier=None):
    overrides = portrait_overrides.all_overrides(service.dossiers.dossiers_dir)
    installed_portraits = service.installed_portraits()
    candidates = []
    if dossier:
        candidates.append(f"dossier:{dossier['dossier_id']}")
        for ref in (
            (dossier.get("tavern_binding") or {}).get("ref"),
            dossier.get("origin_source_ref"),
        ):
            if isinstance(ref, str) and ref:
                candidates.append(ref)
    if isinstance(source_ref, str) and source_ref:
        candidates.append(source_ref)

    for target in candidates:
        ov = overrides.get(target)
        if ov and ov.get("active"):
            return {
                "portraitUrl": ov["active"].get("url") or "",
                "portraitKey": ov["active"].get("portraitKey") or "",
            }
    for target in candidates:
        if target in installed_portraits:
            url = installed_portraits[target]
            return {"portraitUrl": url, "portraitKey": portrait_key(url)}
    if dossier and hasattr(service, "_dossier_portrait_media"):
        try:
            portrait, _, _ = service._dossier_portrait_media(dossier)
            if portrait:
                return {
                    "portraitUrl": portrait.get("url") or "",
                    "portraitKey": portrait.get("key") or portrait.get("portraitKey") or "",
                }
        except (OSError, ValueError, RuntimeError, KeyError):
            pass
    return {"portraitUrl": "", "portraitKey": ""}


_SELECTOR_EXPECTED_KEYS_HINT = (
    "合法定位键（expectedKeys）：sourceRef（现装条目）、dossierId（本地编辑稿，可选 branchId）、"
    "id + uid / draftId + uid（扩展草稿单条目），或体检时直接传 content。"
)


def _selected_entry(service, paths, selector):
    ref = selector.get("sourceRef")
    dossier_id = selector.get("dossierId")
    draft_id = selector.get("id") or selector.get("draftId") or selector.get("draft_id")
    raw_uid = selector.get("uid")
    has_uid = raw_uid is not None and raw_uid != ""
    has_draft = bool(draft_id) or has_uid
    modes = int(bool(ref)) + int(bool(dossier_id)) + int(has_draft)
    if modes != 1:
        raise ValueError(f"请选择唯一一种条目定位方式。{_SELECTOR_EXPECTED_KEYS_HINT}")
    if has_draft:
        if not draft_id or not has_uid:
            raise ValueError(f"定位扩展草稿条目时请同时提供 id（或 draftId）与 uid。{_SELECTOR_EXPECTED_KEYS_HINT}")
        folder = service.dossiers.dossiers_dir.parent.resolve() / "expansions"
        draft = _read_draft(folder, draft_id)
        target_uid = _uid(raw_uid)
        matched = next(
            (row for row in (draft.get("entries") or [])
             if isinstance(row, dict) and _validate_uid(row.get("uid")) == target_uid),
            None,
        )
        if matched is None:
            raise FileNotFoundError(f"在扩展草稿「{draft['id']}」中找不到 UID={target_uid} 的条目。")
        entry = dict(matched)
        if entry.get("linkMode") == "reference" and entry.get("linkedDossierId"):
            resolved_entries, _ = resolve_entries_for_compile(None, service, folder=folder, draft_id=draft["id"])
            resolved = next(
                (row for row in resolved_entries
                 if isinstance(row, dict) and _validate_uid(row.get("uid")) == target_uid),
                None,
            )
            if isinstance(resolved, dict):
                entry = dict(resolved)
        kind = _entry_kind(entry)
        if kind not in _AUDIT_TYPES:
            kind = "expansion"
        return {
            "id": draft["id"],
            "draftId": draft["id"],
            "uid": target_uid,
            "title": _title(entry) or f"条目 #{target_uid}",
            "kind": kind,
            "entry": entry,
            "portraitUrl": "",
            "portraitKey": "",
        }
    if ref:
        if not isinstance(ref, str):
            raise ValueError("请选择一个世界书条目。")
        normalized_ref = ref
        if service.source_dlc_path is not None:
            source_prefix = f"primary_dlc:file:{service.source_dlc_path.name}:uid:"
            if normalized_ref.startswith(source_prefix):
                normalized_ref = "primary_dlc:uid:" + normalized_ref.removeprefix(source_prefix)
        _, _, _, entry = worldbook_entry(normalized_ref, paths)
        kind = _entry_kind(entry)
        if kind not in _AUDIT_TYPES:
            kind = "general"
        portrait = _entry_portrait_info(service, source_ref=normalized_ref)
        if not portrait["portraitKey"] and selector["sourceRef"] != normalized_ref:
            portrait = _entry_portrait_info(service, source_ref=selector["sourceRef"])
        return {"sourceRef": selector["sourceRef"], "title": _title(entry), "kind": kind, "entry": entry, **portrait}

    dossier = load_dossier(dossier_id, dossiers_dir=service.dossiers.dossiers_dir)
    branch = selector.get("branchId") or "main"
    if not isinstance(branch, str):
        raise ValueError("请选择一个创作方向。")
    direction = _direction(dossier, branch)
    entry = _dossier_entry(service, dossier, direction)
    if entry is None:
        raise ValueError("这份档案还没有可用的正文。")
    portrait = _entry_portrait_info(service, dossier=dossier)
    return {**_dossier_row(dossier, direction), "branchId": branch, "entry": entry, **portrait}


def _audit_paths(paths, *, service=None):
    result = {
        "worldbook_path": paths.get("official_worldbook"),
        "candlc_path": paths.get("candlc_framework"),
        "dlc_path": paths.get("primary_dlc"),
    }
    bound_paths = _bound_worldbook_paths(service, paths)
    if bound_paths:
        extra_prefixes = set()
        for book_path in bound_paths:
            try:
                rows = _worldbook_rows(book_path)
            except (OSError, ValueError, TypeError):
                continue
            extra_prefixes.update(_collect_batch_declared_prefixes([r for r in rows if isinstance(r, dict)]))
        if extra_prefixes:
            result["extra_allowed_prefixes"] = sorted(extra_prefixes)
    return result


def _localize_report_findings(report):
    findings = []
    for item in report.get("findings") or []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        row["title"] = sanitize_finding_title(row.get("title"), rule_id=row.get("rule_id"))
        findings.append(row)
    summary = dict(report.get("summary") or {})
    summary.setdefault("exempted", sum(1 for f in findings if f.get("severity") == "exempted" or f.get("level") == "exempted"))
    return {**report, "findings": findings, "summary": summary}


def _audit_meta(option, entry):
    return {"comment": _title(entry), "entry_type": _AUDIT_TYPES.get(option["kind"], "通用")}


def _should_merge_combat(kind, entry_content, draft=None, meta_entry_type=None):
    if kind == "character":
        return True
    if kind in ("event", "race", "expansion", "general", "protagonist"):
        return False
    if meta_entry_type in ("事件", "种族", "扩展", "主控"):
        return False
    if meta_entry_type in ("角色", "character"):
        return True
    return combat_guardrail.has_combat_content(entry_content, draft)


def _merge_combat_findings(
    report,
    entry_title,
    entry_content,
    kind,
    service,
    draft=None,
    baseline=None,
    *,
    dossier=None,
    meta_entry_type=None,
):
    report = _localize_report_findings(report)
    if not _should_merge_combat(kind, entry_content, draft, meta_entry_type=meta_entry_type):
        return report
    if baseline is None:
        baseline = service.dossiers.protocol_baseline()
    _, review = combat_guardrail.revision_board(
        entry_title,
        entry_title,
        entry_content,
        baseline,
        dossier or {},
        draft,
    )
    combat_findings = []
    seen = set()
    for card in review.get("cards") or []:
        card_name = str(card.get("name") or entry_title or "战斗面板")
        for item in card.get("findings") or []:
            level = str(item.get("level") or "").lower()
            if level not in ("red", "yellow", "exempted"):
                continue
            severity = _COMBAT_LEVEL_TO_SEVERITY[level]
            rule_id = str(item.get("rule_id") or "COMBAT-RULE")
            reason = str(item.get("reason") or "")
            hint = str(item.get("hint") or "")
            is_exempted = level == "exempted" or bool(item.get("exception"))
            if is_exempted and "已登记" not in reason and "豁免" not in reason and "例外" not in reason:
                reason = f"{reason}（已豁免）" if reason else "已登记单项豁免。"
            dedupe_key = (rule_id, card_name, level, reason)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            label = _COMBAT_RULE_LABELS.get(rule_id) or localize_rule_title(rule_id)
            finding_row = {
                "rule_id": rule_id,
                "severity": severity,
                "level": level,
                "category": "combat",
                "title": sanitize_finding_title(f"{card_name} · {label}", rule_id=rule_id, card_name=card_name),
                "reason": reason,
                "hint": hint,
                "evidence": card_name,
                "line": None,
                "source_ref": "《更复杂与全面的战斗协议》 / 官方 uid=42",
                "suggestion": None,
                "path": None,
            }
            if is_exempted:
                finding_row["exempted"] = True
                finding_row["exception"] = True
                finding_row["exceptionNote"] = str(item.get("exceptionNote") or "")
            combat_findings.append(finding_row)
    merged = sorted(
        [*(report.get("findings") or []), *combat_findings],
        key=lambda f: (
            -_SEVERITY_SORT_RANK.get(str(f.get("severity") or ""), 0),
            f.get("line") or 0,
            str(f.get("rule_id") or ""),
        ),
    )
    errors = sum(1 for f in merged if f.get("severity") == "error")
    warnings = sum(1 for f in merged if f.get("severity") == "warning")
    exempted = sum(1 for f in merged if f.get("severity") == "exempted" or f.get("level") == "exempted")
    infos = sum(1 for f in merged if f.get("severity") == "info")
    status = "error" if errors > 0 else ("warning" if warnings > 0 else ("exempted" if exempted > 0 else "ok"))
    level_color = "red" if errors > 0 else ("yellow" if warnings > 0 else ("exempted" if exempted > 0 else "green"))
    counts = review.get("counts") or {}
    combat_summary = {
        "cards": len(review.get("cards") or []),
        "red": int(counts.get("red", 0)),
        "yellow": int(counts.get("yellow", 0)),
        "exempted": int(counts.get("exempted", exempted)),
        "green": int(counts.get("green", 0)),
    }
    return {
        **report,
        "findings": merged,
        "summary": {
            "errors": errors,
            "warnings": warnings,
            "exempted": exempted,
            "infos": infos,
            "status": status,
            "level": level_color,
        },
        "combat_summary": combat_summary,
    }


_MVU_PROSE_PATH_RE = re.compile(
    r"(?:stat_data\.)?(?:世界\.(?:时间|地点|[\u4e00-\u9fffA-Za-z0-9_]+)|主角\.[\u4e00-\u9fffA-Za-z0-9_.]+|"
    r"关系列表(?:\.[\u4e00-\u9fffA-Za-z0-9_.]+)?|任务列表(?:\.[\u4e00-\u9fffA-Za-z0-9_.]+)?|"
    r"事件(?:\.[\u4e00-\u9fffA-Za-z0-9_.]+)?|命运点数|新闻(?:\.[\u4e00-\u9fffA-Za-z0-9_.]+)?)"
)


def _parse_include_combat(value) -> bool:
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in {"false", "0", "no", "off"}:
            return False
        if low in {"true", "1", "yes", "on", ""}:
            return True
    raise ValueError("includeCombat 须为布尔值。")


def _extract_checked_mvu_paths(report: dict, content: str) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for item in report.get("mvu_paths_checked") or []:
        if isinstance(item, dict):
            raw = item.get("normalized_path") or item.get("raw_path")
        elif isinstance(item, str):
            raw = item
        else:
            raw = None
        if isinstance(raw, str):
            cleaned = raw.strip().removeprefix("stat_data.")
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                paths.append(cleaned)
    if not paths and isinstance(content, str) and content:
        for match in _MVU_PROSE_PATH_RE.finditer(content):
            cleaned = match.group(0).removeprefix("stat_data.").strip(".")
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                paths.append(cleaned)
                if len(paths) >= 24:
                    break
    return paths


def _audit(service, paths, body):
    labels = {}
    dossier = None
    draft = None
    include_combat = _parse_include_combat(body.get("includeCombat", True))
    if "content" in body:
        if (
            body.get("sourceRef")
            or body.get("dossierId")
            or body.get("id")
            or body.get("draftId")
            or body.get("draft_id")
            or (body.get("uid") is not None and body.get("uid") != "")
        ):
            raise ValueError(f"请选择档案、选取条目、扩展草稿或粘贴正文，其中一种即可。{_SELECTOR_EXPECTED_KEYS_HINT}")
        content = body["content"]
        meta = body.get("meta", {})
        if not isinstance(content, str) or not content.strip() or not isinstance(meta, dict):
            raise ValueError("请粘贴要体检的正文。")
        raw_type = meta.get("entry_type")
        kind = "character" if raw_type == "character" else (_TYPES.get(raw_type) if isinstance(raw_type, str) else None)
        entry_title = str(meta.get("comment") or "粘贴草稿")
        meta_entry_type = raw_type if isinstance(raw_type, str) else None
    else:
        selected = _selected_entry(service, paths, body)
        entry = selected["entry"]
        labels = {key: value for key, value in selected.items() if key != "entry"}
        content = entry["content"]
        meta = _audit_meta(selected, entry)
        kind = selected["kind"]
        entry_title = selected["title"]
        meta_entry_type = meta.get("entry_type")
        if selected.get("dossierId"):
            loaded = load_dossier(selected["dossierId"], dossiers_dir=service.dossiers.dossiers_dir)
            direction = _direction(loaded, selected.get("branchId") or "main")
            dossier = direction if isinstance(direction, dict) else loaded
            draft = direction.get("structured_draft") if isinstance(direction, dict) else None
        elif selected.get("sourceRef"):
            dossier = service.source_project_state(selected["sourceRef"])
    report = audit_entry_narrative_and_mvu(content, meta=meta, **_audit_paths(paths, service=service))
    if include_combat:
        report = _merge_combat_findings(
            report,
            entry_title,
            content,
            kind,
            service,
            draft=draft,
            dossier=dossier,
            meta_entry_type=meta_entry_type,
        )
    else:
        report = _localize_report_findings(report)
    meta_info = report.get("meta") if isinstance(report.get("meta"), dict) else {}
    scale_ref = report.get("scale_reference") if isinstance(report.get("scale_reference"), dict) else {}
    checked_paths = _extract_checked_mvu_paths(report, content)
    checked_tier_scale = {
        "source": "官方世界书 uid=62《生命层级与社会阶级》",
        "detectedTier": meta_info.get("life_tier") if meta_info.get("life_tier") is not None else scale_ref.get("tier"),
        "detectedLevel": meta_info.get("level") if meta_info.get("level") is not None else scale_ref.get("level"),
        "tierName": scale_ref.get("tier_name"),
    }
    return {
        **report,
        **labels,
        "checkedPaths": checked_paths,
        "mvuRulesChecked": True,
        "checkedTierScale": checked_tier_scale,
        "combatIncluded": include_combat,
    }


def _batch(service, paths, scope):
    skipped = []
    combat_contexts = []
    if scope == "installed":
        pairs = _installed_entries(service, all_entries=True)
        combat_contexts = [(service.source_project_state(item["sourceRef"]), None) for item, _ in pairs]
    elif scope == "dossiers":
        pairs = []
        for dossier in iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir):
            branches = [("main", dossier), *(dossier.get("branches") or {}).items()]
            for branch_id, direction in branches:
                if not isinstance(direction, dict):
                    continue
                item = {**_dossier_row(dossier, direction), "branchId": branch_id}
                if branch_id != "main":
                    branch_label = str(direction.get("branch_name") or branch_id).strip()
                    item["title"] = f"{dossier['name']}（{branch_label}）"
                try:
                    entry = _dossier_entry(service, dossier, direction)
                except (OSError, ValueError, TypeError, KeyError):
                    skipped.append({**item, "reason": "这份档案的正文暂时无法读取。"})
                    continue
                if entry is None:
                    skipped.append({**item, "reason": "这份档案还没有可用的正文。"})
                else:
                    pairs.append((item, entry))
                    combat_contexts.append((direction, direction.get("structured_draft")))

        data_root = service.dossiers.dossiers_dir.parent.resolve()
        exp_folder = data_root / "expansions"
        if exp_folder.is_dir():
            listed_exp = _list_drafts(exp_folder)
            exp_rows = listed_exp.get("drafts") or [] if isinstance(listed_exp, dict) else (listed_exp or [])
            for exp_row in exp_rows:
                if not isinstance(exp_row, dict):
                    continue
                exp_id = exp_row.get("id")
                if not exp_id:
                    continue
                try:
                    resolved_entries, exp_draft = resolve_entries_for_compile(None, service, folder=exp_folder, draft_id=exp_id)
                except (OSError, ValueError, FileNotFoundError, KeyError):
                    continue
                pack_name = str((exp_draft or {}).get("name") or exp_row.get("name") or exp_id).strip()
                for row in resolved_entries:
                    if not isinstance(row, dict) or not isinstance(row.get("content"), str) or not row.get("content").strip():
                        continue
                    uid_val = row.get("uid")
                    entry_title = _title(row) or f"条目 #{uid_val}"
                    item = {
                        "expansionDraftId": exp_id,
                        "uid": uid_val,
                        "title": f"{pack_name} · {entry_title}",
                        "kind": "expansion",
                    }
                    pairs.append((item, row))
                    combat_contexts.append((None, None))

        pro_folder = data_root / "protagonists"
        if pro_folder.is_dir():
            try:
                from src.domain.protagonist.exports import _active_save_worldbook, _binding_rows
                from src.domain.protagonist.store import list_protagonists, open_protagonist

                for pro_row in list_protagonists(protagonists_dir=pro_folder):
                    pid = pro_row.get("protagonist_id")
                    if not pid:
                        continue
                    try:
                        record = open_protagonist(pid, protagonists_dir=pro_folder)
                        bindings = _binding_rows(record)
                        wb_bundle = _active_save_worldbook(record, bindings[0] if bindings else {})
                        wb_entries = ((wb_bundle.get("worldbook") or {}).get("entries") or {})
                    except (OSError, ValueError, FileNotFoundError, KeyError):
                        continue
                    pro_name = str(record.get("name") or "未命名主控").strip()
                    for row in (wb_entries.values() if isinstance(wb_entries, dict) else wb_entries):
                        if not isinstance(row, dict) or not isinstance(row.get("content"), str) or not row.get("content").strip():
                            continue
                        entry_title = _title(row) or "热挂载条目"
                        item = {
                            "protagonistId": pid,
                            "uid": row.get("uid"),
                            "title": f"{pro_name} · {entry_title}",
                            "kind": "protagonist",
                        }
                        pairs.append((item, row))
                        combat_contexts.append((None, None))
            except ImportError:
                pass
    else:
        raise ValueError("请选择巡检本地编辑稿或现装 DLC。")

    reports = audit_entries_batch(
        [{**entry, "meta": _audit_meta(item, entry)} for item, entry in pairs], **_audit_paths(paths, service=service)
    )
    baseline = (
        service.dossiers.protocol_baseline()
        if any(item.get("kind") == "character" for item, _ in pairs)
        else None
    )
    results = []
    for (item, entry), report, (dossier, draft) in zip(pairs, reports, combat_contexts, strict=True):
        merged = _merge_combat_findings(
            report,
            item["title"],
            entry["content"],
            item["kind"],
            service,
            draft=draft,
            baseline=baseline,
            dossier=dossier,
        )
        results.append({**merged, **item})
    summary = {color: sum(report["summary"]["level"] == color for report in results)
               for color in ("red", "yellow", "exempted", "green")}
    return {"scope": scope, "summary": {"total": len(results), **summary, "skipped": len(skipped)},
            "results": results, "skipped": skipped}


def _download(content, mime, filename):
    return {"_download": {"bytes": content if isinstance(content, bytes) else content.encode("utf-8"),
                          "mime": mime, "filename": filename}}


def _filename(value):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip("._ ")[:64] or "扩展"


def _parse_target_list(raw):
    if raw is None or raw == "":
        return []
    if isinstance(raw, str):
        items = re.split(r"[,，、;；\r\n]+", raw)
    elif isinstance(raw, (list, tuple)):
        if not all(isinstance(item, str) for item in raw):
            raise ValueError("旧条目和挂接目标须为名称列表或分隔文本。")
        items = raw
    else:
        raise ValueError("旧条目和挂接目标须为名称列表或分隔文本。")
    out = []
    seen = set()
    for item in items:
        token = item.strip()
        if token and token not in seen:
            seen.add(token)
            out.append(token)
    return out


def _parse_bool_flag(value, *, default: bool = False, field_name: str = "参数") -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low == "":
            return default
        if low in {"true", "1", "yes", "on"}:
            return True
        if low in {"false", "0", "no", "off"}:
            return False
    raise ValueError(f"{field_name}须为布尔值。")


def _sanitize_expansion_entries_for_export(entries: list[dict]) -> list[dict]:
    """扩展导出防 `[WS]` 护栏：彻底剥离 `[WS]`（含多重）、`cw_*` 与 `poem-workshop-meta`，保留合法非 `[WS]` 前缀。"""
    return [strip_entry_workshop_markers(entry, strip_body_meta=True) for entry in entries]


def _prepare_submission_ws_guard(payload: dict) -> tuple[dict, dict[str, str]]:
    """投稿入口防 `[WS]` 护栏：剥离标题中多重 `[WS]` 并记录合法非 `[WS]` 前缀，同时保留原稿元数据供 preflight 准确核查。"""
    prepared = dict(payload)
    expected_comments: dict[str, str] = {}

    if isinstance(prepared.get("title"), str) and prepared["title"].strip():
        prepared["title"] = strip_ws_prefix(prepared["title"])

    def _clean_title_only(raw_entry: dict, idx: int) -> dict:
        row = dict(raw_entry)
        raw_uid = row.get("uid")
        try:
            uid_key = str(int(raw_uid)) if raw_uid is not None else str(idx)
        except (TypeError, ValueError):
            uid_key = str(idx)
        raw_comment = str(row.get("comment") or row.get("name") or "").strip()
        if raw_comment:
            clean_comment = strip_ws_prefix(raw_comment)
            if clean_comment:
                expected_comments[uid_key] = clean_comment
            if isinstance(row.get("comment"), str):
                row["comment"] = clean_comment
            if isinstance(row.get("name"), str) and row["name"].strip():
                row["name"] = strip_ws_prefix(row["name"])
        return row

    if isinstance(prepared.get("entries"), list) and prepared["entries"]:
        prepared["entries"] = [
            _clean_title_only(item, idx) if isinstance(item, dict) else item
            for idx, item in enumerate(prepared["entries"])
        ]
    elif isinstance(prepared.get("entry"), dict):
        prepared["entry"] = _clean_title_only(prepared["entry"], 0)
    elif isinstance(prepared.get("comment"), str) and prepared["comment"].strip():
        clean_comment = strip_ws_prefix(prepared["comment"])
        prepared["comment"] = clean_comment
        raw_uid = prepared.get("uid", 0)
        try:
            uid_key = str(int(raw_uid)) if raw_uid is not None else "0"
        except (TypeError, ValueError):
            uid_key = "0"
        if clean_comment:
            expected_comments[uid_key] = clean_comment

    return prepared, expected_comments


def _enforce_submission_no_ws_guard(result: dict, expected_comments: dict[str, str]) -> dict:
    """投稿出口防 `[WS]` 护栏：确保导出世界书不含 `[WS]` / `cw_*` / `poem-workshop-meta`，且保留合法非 `[WS]` 前缀。"""
    preflight = result.get("preflight") or {}
    blocker_codes = {str(b.get("code") or "") for b in (preflight.get("blockers") or []) if isinstance(b, dict)}
    strip_body = "SUB-WS-META-RESIDUAL" not in blocker_codes

    if isinstance(result.get("title"), str) and result["title"].strip():
        result["title"] = strip_ws_prefix(result["title"])

    wb = result.get("worldbook_json")
    if isinstance(wb, dict) and isinstance(wb.get("entries"), dict):
        cleaned_entries = {}
        for uid_key, row in wb["entries"].items():
            if not isinstance(row, dict):
                cleaned_entries[uid_key] = row
                continue
            clean_row = strip_entry_workshop_markers(row, strip_body_meta=strip_body)
            expected = expected_comments.get(str(uid_key))
            if expected:
                clean_row["comment"] = expected
            elif isinstance(clean_row.get("comment"), str):
                clean_row["comment"] = strip_ws_prefix(clean_row["comment"])
            if isinstance(clean_row.get("name"), str) and clean_row["name"].strip():
                clean_row["name"] = strip_ws_prefix(clean_row["name"])
            cleaned_entries[uid_key] = clean_row
        wb["entries"] = cleaned_entries

        wb_text = json.dumps(wb, ensure_ascii=False, indent=2) + "\n"
        wb_sha = sha256_text(wb_text)
        for file_row in result.get("files") or []:
            if isinstance(file_row, dict) and file_row.get("format") == "json" and file_row.get("role") in {
                "worldbook",
                "expansion_worldbook",
            }:
                file_row["content"] = wb_text
                file_row["sha256"] = wb_sha

    return result


def _expansion(action, paths, body, *, service=None, folder=None):
    draft_id = body.get("id") or body.get("draftId") or body.get("draft_id")
    raw_entries = body.get("entries")
    resolved_draft = None
    if action in {"export", "scan", "apply", "verify"} and (
        draft_id
        or (
            isinstance(raw_entries, list)
            and any(isinstance(e, dict) and e.get("linkMode") == "reference" for e in raw_entries)
        )
    ):
        raw_entries, resolved_draft = resolve_entries_for_compile(
            raw_entries if isinstance(raw_entries, list) else None,
            service,
            folder=folder,
            draft_id=draft_id,
        )

    name = body.get("name") or body.get("expansion_name") or (resolved_draft.get("name") if resolved_draft else None)
    if not isinstance(name, str) or not name.strip():
        raise ValueError("请填写扩展包名称。")
    has_body_disables = "disable_targets" in body or "disableTargets" in body
    has_body_replaces = "replace_targets" in body or "replaceTargets" in body
    extra_disables = _parse_target_list(
        body.get("disable_targets") if "disable_targets" in body else body.get("disableTargets")
    )
    extra_replaces = _parse_target_list(
        body.get("replace_targets") if "replace_targets" in body else body.get("replaceTargets")
    )
    draft_disables = _parse_target_list(resolved_draft.get("disable_targets")) if isinstance(resolved_draft, dict) else []
    draft_replaces = _parse_target_list(resolved_draft.get("replace_targets")) if isinstance(resolved_draft, dict) else []
    merged_disables = list(dict.fromkeys([*([] if has_body_disables and not extra_disables else draft_disables), *extra_disables]))
    merged_replaces = list(dict.fromkeys([*([] if has_body_replaces and not extra_replaces else draft_replaces), *extra_replaces]))
    if action == "scaffold":
        kind = body.get("type") or "region_worldview"
        if kind == "region_realm":
            kind = "region_worldview"
        if kind not in EXPANSION_TEMPLATES:
            raise ValueError("请选择一种扩展包结构。")
        options = {key: body[key] for key in ("summary", "region_name", "era_name") if isinstance(body.get(key), str)}
        options["disable_targets"] = extra_disables
        options["replace_targets"] = extra_replaces
        return scaffold_expansion_tree(name, kind, **options)

    entries = raw_entries
    if not isinstance(entries, list) or not entries or not all(isinstance(entry, dict) for entry in entries):
        raise ValueError("请提供至少一条扩展条目。")
    if action == "verify":
        report = verify_expansion_entries_ejs(entries)
        return {key: value for key, value in report.items() if key != "results_by_uid"}
    enriched_paths = _paths_with_bound(service, paths)
    sources = {role: enriched_paths.get(role) or [] for role in _BOOK_ROLES if role != "bound_worldbook"}
    if enriched_paths.get("bound_worldbook"):
        sources["bound_worldbook"] = enriched_paths["bound_worldbook"]
    has_enabled_entry = any(not entry.get("disable") for entry in entries)
    if action == "export":
        clean_name = strip_ws_prefix(name) or name.strip()
        sanitized_entries = _sanitize_expansion_entries_for_export(entries)
        allow_override = _parse_bool_flag(
            body.get("allow_candlc_override") if "allow_candlc_override" in body else body.get("allowCandlcOverride"),
            default=False,
            field_name="allow_candlc_override",
        )
        result = compile_expansion_worldbook(
            clean_name,
            sanitized_entries,
            **sources,
            disable_targets=merged_disables,
            replace_targets=merged_replaces,
            strict_candlc_guard=True,
            scan_disabled=False,
            ensure_enable_replace=(has_enabled_entry and body.get("preserve_directory") is not True)
            or bool(merged_disables or merged_replaces),
            allow_candlc_override=allow_override,
        )
        wb_entries = (result.get("worldbook") or {}).get("entries")
        if isinstance(wb_entries, dict):
            result["worldbook"]["entries"] = {
                uid_k: strip_entry_workshop_markers(row, strip_body_meta=True) if isinstance(row, dict) else row
                for uid_k, row in wb_entries.items()
            }
        content = json.dumps(result["worldbook"], ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        return _download(content, "application/json; charset=utf-8", f"{_filename(result['expansion_name'])}.json")

    scan = scan_expansion_conflicts({"expansion_name": name, "entries": entries}, **sources, scan_disabled=False)
    if action == "scan":
        if merged_disables or merged_replaces:
            rec = dict(scan["recommended_directives"])
            declared_d = set(scan["directives"]["declared_disable_targets"])
            declared_r = set(scan["directives"]["declared_replace_targets"])
            add_d = [t for t in merged_disables if t not in declared_d and t not in rec["disable_targets"]]
            add_r = [t for t in merged_replaces if t not in declared_r and t not in rec["replace_targets"]]
            rec["disable_targets"] = [*rec["disable_targets"], *add_d]
            rec["replace_targets"] = [*rec["replace_targets"], *add_r]
            rec["merged_disable_targets"] = list(dict.fromkeys([*rec["merged_disable_targets"], *merged_disables]))
            rec["merged_replace_targets"] = list(dict.fromkeys([*rec["merged_replace_targets"], *merged_replaces]))
            rec["tags"] = [f"[>{t}]" for t in rec["replace_targets"]] + [f"[!{t}]" for t in rec["disable_targets"]]
            rec["suggested_enable_replace_comment"] = build_enable_replace_comment(
                scan["expansion_name"] or name,
                disable_targets=rec["merged_disable_targets"],
                replace_targets=rec["merged_replace_targets"],
            )
            scan = {**scan, "recommended_directives": rec}
        return scan
    controls = [entry for entry in entries if parse_expansion_directives(_title(entry))["is_enable_replace"]]
    message = ""
    if not has_enabled_entry:
        message = "请先勾选至少一个要启用的条目。"
    elif controls and all(entry.get("disable") for entry in controls):
        message = "请先勾选「启用替换」条目，再应用推荐指令。"
    if message:
        return {"entries": entries, "scan": scan, "ejs_validation": scan["ejs_validation"],
                "applied": False, "message": message}

    updated = apply_recommended_directives(
        name,
        entries,
        scan,
        extra_disable_targets=merged_disables,
        extra_replace_targets=merged_replaces,
        preserve_control_fields=True,
    )
    if updated == entries:
        return {"entries": entries, "scan": scan, "ejs_validation": scan["ejs_validation"],
                "applied": False, "message": "当前条目已包含本次扫描建议。"}
    after = scan_expansion_conflicts({"expansion_name": name, "entries": updated}, **sources, scan_disabled=False)
    return {"entries": updated, "scan": after, "ejs_validation": after["ejs_validation"], "applied": True}


def _race_overview(paths, body):
    spec = parse_race_overview_spec(paths.get("official_worldbook"))
    if body is None:
        return spec
    name = body.get("race_name", "")
    fields = {key: body[key] for key in _RACE_FIELDS if key in body}
    if "raw_line" in body:
        fields["overview_line"] = body["raw_line"]
    if not isinstance(name, str) or not all(isinstance(value, str) for value in fields.values()):
        raise ValueError("种族概览的名称和各项设定须为文字。")
    result = format_race_overview_line(name, spec=spec, **fields)
    if "overview_line" in fields:
        raw = fields["overview_line"]
        valid, issues = validate_race_overview_line(raw, spec, preserve_spacing=True)
        result.update(line=raw, format_valid=valid, format_issues=issues, setvar_snippet="")
        if valid and result["race_name"]:
            result["setvar_snippet"] = f"{{{{setvar::{result['race_name']}::\n{raw}}}}}"
    return result


_COVER_MIME_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}

_SUBMISSION_TOP_FIELDS = (
    "title", "summary", "install_notes", "discord_url", "version",
    "author", "origin_type", "origin_source", "origin_statement",
    "category", "preset_tags", "custom_tags", "cover_tags",
    "cover_portrait_url", "cover_portrait_key", "cover_source_ref", "cover_dossier_id",
)


def _resolve_cover_image(service, body, *, payload=None, result=None):
    """优先从本机自定义立绘或本地缓存读取封面原图，再经 PortraitCache 受控代理获取公网立绘。"""
    source_payload = dict(payload or {})
    if not source_payload and isinstance(body.get("payload"), dict):
        source_payload = dict(body["payload"])

    draft_id = body.get("id") or body.get("draft_id")
    if draft_id and not source_payload:
        folder = service.dossiers.dossiers_dir.parent.resolve() / "submission_drafts"
        draft = submission_draft_store.get_draft(folder, draft_id)
        source_payload = dict(draft.get("payload") or {})

    candidate_keys = []
    candidate_urls = []

    def _add_key(val):
        text = str(val or "").strip()
        if re.fullmatch(r"[0-9a-f]{64}", text) and text not in candidate_keys:
            candidate_keys.append(text)

    def _add_url(val):
        text = str(val or "").strip()
        if text.startswith(("https://", "http://")) and portrait_key(text) and text not in candidate_urls:
            candidate_urls.append(text)

    for src in (body, source_payload):
        _add_key(src.get("cover_portrait_key") or src.get("coverPortraitKey") or src.get("portraitKey"))
        _add_url(src.get("cover_portrait_url") or src.get("coverPortraitUrl") or src.get("portraitUrl"))

    dossier_id = (
        body.get("dossierId")
        or source_payload.get("cover_dossier_id")
        or source_payload.get("coverDossierId")
    )
    source_ref = (
        body.get("sourceRef")
        or source_payload.get("cover_source_ref")
        or source_payload.get("coverSourceRef")
    )

    dossier_obj = None
    if isinstance(dossier_id, str) and dossier_id.strip():
        try:
            dossier_obj = load_dossier(dossier_id.strip(), dossiers_dir=service.dossiers.dossiers_dir)
        except (OSError, ValueError, FileNotFoundError):
            dossier_obj = None
    if dossier_obj is not None or (isinstance(source_ref, str) and source_ref.strip()):
        info = _entry_portrait_info(service, source_ref=source_ref, dossier=dossier_obj)
        _add_key(info.get("portraitKey"))
        _add_url(info.get("portraitUrl"))

    if isinstance(result, dict):
        tax = result.get("taxonomy") or {}
        _add_url(tax.get("cover_portrait_url"))
        _add_url(tax.get("detected_portrait_url"))

    # 1. 优先查本地自定义立绘（零网络）
    if candidate_keys:
        local_map = {item.key: item for item in portrait_overrides.custom_local_portraits(service.dossiers.dossiers_dir)}
        for key in candidate_keys:
            if key in local_map:
                try:
                    raw, mime = local_map[key].read()
                    ext = _COVER_MIME_TO_EXT.get(mime, ".png")
                    return raw, mime, f"cover{ext}"
                except PortraitUnavailable:
                    continue

        # 2. 查本地立绘磁盘缓存（零网络）
        cache_dir = service.dossiers.dossiers_dir.parent.resolve() / "cache" / "portraits"
        for key in candidate_keys:
            for variant in ("full", "card"):
                cached = PortraitCache._read(cache_dir / f"{key}.{variant}")
                if cached is not None:
                    raw, mime = cached
                    ext = _COVER_MIME_TO_EXT.get(mime, ".png")
                    return raw, mime, f"cover{ext}"

    # 3. 通过受控 PortraitCache 安全拉取公网 HTTPS 立绘并缓存
    if candidate_urls:
        cache_dir = service.dossiers.dossiers_dir.parent.resolve() / "cache" / "portraits"
        cache = PortraitCache(cache_dir)
        try:
            for url in candidate_urls:
                key = cache.register(url)
                if not key:
                    continue
                try:
                    raw, mime = cache.get(key, "full")
                    ext = _COVER_MIME_TO_EXT.get(mime, ".png")
                    return raw, mime, f"cover{ext}"
                except (KeyError, PortraitUnavailable, ValueError, TimeoutError, OSError):
                    continue
        finally:
            cache.close()

    return None


def _submission_cover(service, body, *, result=None, paths=None):
    resolved_result = result
    if resolved_result is None:
        source_payload = dict(body.get("payload") or {}) if isinstance(body.get("payload"), dict) else {}
        draft_id = body.get("id") or body.get("draft_id")
        if draft_id and not source_payload:
            try:
                folder = service.dossiers.dossiers_dir.parent.resolve() / "submission_drafts"
                draft = submission_draft_store.get_draft(folder, draft_id)
                source_payload = dict(draft.get("payload") or {})
            except (OSError, ValueError, FileNotFoundError):
                source_payload = {}
        for field in ("entries", "entry", "content", "title", "category", *_SUBMISSION_TOP_FIELDS):
            if field in body and body[field] is not None and field not in source_payload:
                source_payload[field] = body[field]
        if any(source_payload.get(k) for k in ("entries", "entry", "content")):
            kind = body.get("kind")
            if kind not in ("character", "race", "event", "expansion"):
                cat = str(source_payload.get("category") or "").strip()
                kind = CATEGORY_TO_DEFAULT_KIND.get(cat, "character")
            try:
                resolved_result = build_workshop_submission(
                    kind,
                    source_payload,
                    official_worldbook_path=(paths or {}).get("official_worldbook"),
                    publication=False,
                )
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                resolved_result = None
    cover = _resolve_cover_image(service, body, result=resolved_result)
    if cover is None:
        raise FileNotFoundError("当前投稿暂无可用的角色立绘封面，请先在角色页上传立绘，或前往创意工坊自行上传封面图。")
    raw, mime, base_name = cover
    ext = "." + base_name.rsplit(".", 1)[-1] if "." in base_name else ".png"
    title = str(
        body.get("title")
        or (body.get("payload") or {}).get("title")
        or ((resolved_result or {}).get("title") if isinstance(resolved_result, dict) else "")
        or "作品"
    ).strip()
    return _download(raw, mime, f"{_filename(title)}-封面{ext}")


def _submission(service, action, paths, body):
    payload = body.get("payload", {})
    if not isinstance(payload, dict):
        raise ValueError("请填写投稿说明和条目。")
    payload = dict(payload)
    for field in _SUBMISSION_TOP_FIELDS:
        if field in body and body[field] is not None and field not in payload:
            payload[field] = body[field]

    kind = body.get("kind")
    if kind not in ("character", "race", "event", "expansion"):
        cat = str(payload.get("category") or "").strip()
        if cat in CATEGORY_TO_DEFAULT_KIND:
            kind = CATEGORY_TO_DEFAULT_KIND[cat]
        else:
            raise ValueError("请选择投稿类型。")

    origin = payload.pop("origin_declaration", None)
    if isinstance(origin, str):
        payload.setdefault("origin_statement", origin)
    elif isinstance(origin, dict):
        for key in ("type", "source", "statement"):
            if isinstance(origin.get(key), str):
                payload.setdefault("origin_" + key, origin[key])
    if body.get("sourceRef") or body.get("dossierId"):
        selected = _selected_entry(service, paths, body)
        payload.setdefault("title", entry_name(strip_ws_prefix(selected["title"])))
        if "entry" not in payload and "entries" not in payload:
            payload["entry"] = selected["entry"]
        if selected.get("sourceRef"):
            payload.setdefault("cover_source_ref", selected["sourceRef"])
        if selected.get("dossierId"):
            payload.setdefault("cover_dossier_id", selected["dossierId"])
        if selected.get("portraitUrl"):
            payload.setdefault("cover_portrait_url", selected["portraitUrl"])
        if selected.get("portraitKey"):
            payload.setdefault("cover_portrait_key", selected["portraitKey"])

    payload, expected_comments = _prepare_submission_ws_guard(payload)
    options = {"official_worldbook_path": paths.get("official_worldbook"), "publication": True}
    if action == "preflight":
        return preflight_workshop_submission(kind, payload, **options)
    result = build_workshop_submission(kind, payload, **options)
    result = _enforce_submission_no_ws_guard(result, expected_comments)
    if action == "build":
        return result

    format_name = body.get("format", "txt")
    if format_name == "cover":
        return _submission_cover(
            service,
            {**body, "payload": payload, "title": result["title"]},
            result=result,
            paths=paths,
        )
    if format_name not in ("txt", "bundle", "worldbook_json"):
        raise ValueError("请选择正文文本、世界书、封面图或投稿整包。")

    cover_image = None
    if format_name == "bundle":
        try:
            cover_image = _resolve_cover_image(service, body, payload=payload, result=result)
        except (OSError, ValueError, RuntimeError):
            cover_image = None

    bundle = export_submission_bundle(result, None, require_ready=True, cover_image=cover_image)
    if format_name == "worldbook_json":
        return _download(json.dumps(result["worldbook_json"], ensure_ascii=False, indent=2) + "\n",
                         "application/json; charset=utf-8", result["worldbook_filename"])
    if format_name == "txt":
        if not result["primary_txt_filename"]:
            raise ValueError("这份投稿没有可下载的正文。")
        filename = result["primary_txt_filename"].rsplit("/", 1)[-1]
        return _download(result["primary_txt_content"], "text/plain; charset=utf-8", filename)

    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for file in bundle["files"]:
            if "content_bytes" in file:
                archive.writestr(file["relative_path"], file["content_bytes"])
            else:
                archive.writestr(file["relative_path"], file["content"].encode("utf-8"))
    return _download(output.getvalue(), "application/zip", f"{_filename(result['title'])}-投稿包.zip")


_GET_ACTIONS = {
    "expansion/drafts": "draft_list", "expansion/draft": "draft_get",
    "expansion/draft/versions": "draft_versions", "expansion/draft/version": "draft_version",
    "expansion/draft/diff": "draft_diff",
    "expansion/installed": "installed_list", "expansion/installed/detail": "installed_get",
    "catalog": "catalog",
    "entry": "entry", "guardrail/baseline": "guardrail_baseline", "guardrail/audit": "guardrail_audit",
    "submission/race-overview": "race_overview_spec",
    "submission/tag-spec": "submission_tag_spec",
    "submission/cover": "submission_cover",
    "submission/drafts": "submission_draft_list", "submission/draft": "submission_draft_get",
}
_POST_ACTIONS = {
    "expansion/draft": "draft_save", "expansion/draft/delete": "draft_delete",
    "expansion/draft/entry": "draft_entry_upsert",
    "expansion/draft/entry/delete": "draft_entry_delete",
    "expansion/draft/link": "draft_link_dossier",
    "expansion/draft/sync-linked": "draft_sync_linked",
    "expansion/draft/rollback": "draft_rollback",
    "expansion/draft/fork-installed": "draft_fork_installed",
    "expansion/scaffold": "draft_scaffold", "expansion/scan": "draft_scan",
    "expansion/apply": "draft_apply", "expansion/verify": "draft_verify_ejs", "expansion/export": "draft_compile",
    "guardrail/audit": "guardrail_audit", "guardrail/batch": "guardrail_batch",
    "submission/race-overview": "submission_race_overview", "submission/preflight": "submission_preflight",
    "submission/worldbook-json": "submission_export", "submission/build": "submission_build", "submission/export": "submission_export",
    "submission/cover": "submission_cover",
    "submission/draft": "submission_draft_save", "submission/draft/delete": "submission_draft_delete",
}


def _safe_source_paths(service):
    try:
        return _paths_with_bound(service, _source_paths(service))
    except (OSError, ValueError, KeyError, RuntimeError):
        return {}


def _make_health_evaluator(paths):
    def _evaluate(draft_obj):
        return run_expansion_preflight(
            draft_obj.get("entries") or [],
            expansion_name=str(draft_obj.get("name") or ""),
            source_paths=paths,
        )

    return _evaluate


def _enrich_draft_response(folder, service, paths, draft, *, refresh_health=False):
    health = draft.get("healthSummary")
    if refresh_health or not isinstance(health, dict):
        health = _make_health_evaluator(paths)(draft)
    linked_status = inspect_linked_entries(draft, service)
    history_info = list_draft_versions(folder, draft["id"])
    active_rev = history_info.get("activeRevision", draft.get("active_revision", draft["revision"]))
    return {
        **draft,
        "activeRevision": active_rev,
        "active_revision": active_rev,
        "latestRevision": history_info.get("latestRevision", active_rev),
        "healthSummary": health,
        "linkedStatus": linked_status,
        "history": history_info["versions"],
    }


def _parse_optional_int(value, *, field_name="版本号"):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name}须为整数。")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"\d+", value.strip()):
        return int(value.strip())
    raise ValueError(f"{field_name}须为非负整数。")


def _resolve_expected_revision(body):
    candidates = [body[k] for k in ("expectedRevision", "expected_revision", "revision") if k in body and body[k] is not None]
    if not candidates:
        return None
    if any(type(value) is not int or value < 0 for value in candidates):
        raise ValueError("草案版本须为非负整数。")
    if len(set(candidates)) > 1:
        raise ValueError("两处填写的草案版本不一致。")
    return candidates[0]


def _upsert_expansion_entry(folder, body, *, health_evaluator=None):
    raw_entry = body.get("entry")
    top_edits = body.get("edits") if "edits" in body else None
    top_uid = body.get("uid")
    has_top_uid = top_uid is not None and top_uid != ""
    if raw_entry is None and top_edits is not None and has_top_uid:
        entry = {}
    elif not isinstance(raw_entry, dict) or "entries" in raw_entry:
        raise ValueError("请提供一条扩展条目。")
    else:
        entry = dict(raw_entry)

    entry_uid = entry.get("uid")
    has_entry_uid = entry_uid is not None and entry_uid != ""
    if has_top_uid and has_entry_uid:
        if _uid(top_uid) != _uid(entry_uid):
            raise ValueError("顶层 uid 与 entry.uid 取值不一致。")
    elif has_top_uid and not has_entry_uid:
        entry["uid"] = top_uid

    entry_edits = entry.pop("edits", None) if "edits" in entry else None
    if top_edits is not None and entry_edits is not None:
        raise ValueError("请只在顶层 edits 或 entry.edits 其中一处传入局部替换列表。")
    edits = top_edits if top_edits is not None else entry_edits
    has_edits = edits is not None

    has_top_content = "content" in body and body.get("content") is not None
    has_entry_content = "content" in entry and entry.get("content") is not None
    if has_top_content and has_entry_content and body.get("content") != entry.get("content"):
        raise ValueError("顶层 content 与 entry.content 取值不一致。")
    if has_top_content and not has_entry_content:
        entry["content"] = body["content"]
    has_content = has_top_content or has_entry_content
    ensure_exclusive_content_edits(has_content, has_edits, content_field="content", edits_field="edits")

    expected_sha = entry.pop("expectedContentSHA256", None)
    if expected_sha is None:
        expected_sha = entry.pop("expected_sha256", None)
    if expected_sha is None:
        expected_sha = body.get("expectedContentSHA256") or body.get("expected_sha256")

    draft = _read_draft(folder, body.get("id") or body.get("draft_id") or body.get("draftId"))
    expected_revision = _resolve_expected_revision(body)
    if expected_revision is not None and expected_revision != draft["revision"]:
        raise ValueError("这份草案已有更新，请重新打开后再修改。")
    entries = draft["entries"]
    raw_uid = entry.get("uid")
    if raw_uid is None or raw_uid == "":
        if has_edits:
            raise ValueError("局部替换 edits 仅适用于扩展草案中已存在的条目，请提供有效的 uid（顶层 uid 或 entry.uid）。")
        used_uids = {
            int(row["uid"]) for row in entries
            if isinstance(row, dict) and _validate_uid(row.get("uid")) is not None
        }
        uid = _deterministic_uid(
            f"entry:{draft['id']}:{len(entries)}:{entry.get('comment') or entry.get('name') or ''}",
            used=used_uids,
        )
    else:
        uid = _uid(raw_uid)
    previous = next((row for row in entries if row["uid"] == uid), None)
    edit_receipts: list[dict] = []
    if has_edits:
        if previous is None:
            raise ValueError(f"在扩展草案「{draft['id']}」中找不到 UID={uid} 的已有条目，无法应用局部替换 edits。")
        new_content, edit_receipts = apply_text_edits(
            str(previous.get("content") or ""),
            edits,
            expected_sha256=expected_sha,
        )
        entry["content"] = new_content

    updated = {**(previous or {}), **entry, "uid": uid}
    if previous is None:
        entries.append(updated)
    else:
        entries[entries.index(previous)] = updated
    if "group" in body:
        group = body["group"]
        if group is None or group == "":
            draft["entryGroups"].pop(str(uid), None)
        else:
            clean_group = str(group).strip()
            if clean_group and clean_group not in draft["groups"]:
                draft["groups"].append(clean_group)
            draft["entryGroups"][str(uid)] = clean_group
    title = str(updated.get("comment") or updated.get("name") or f"条目 #{uid}").strip()
    custom_summary = str(body.get("changeSummary") or body.get("change_summary") or "").strip()
    summary = custom_summary or (f"新增条目「{title}」" if previous is None else f"修改条目「{title}」")
    amend_flag = _parse_bool_flag(body.get("amend"), default=False, field_name="amend")
    saved = _save_draft(folder, draft, change_summary=summary, health_evaluator=health_evaluator, amend=amend_flag)
    return saved, uid, edit_receipts


def _fork_installed_expansion(folder, service, paths, body):
    pack_id = body.get("packId") or body.get("pack_id") or body.get("id")
    if not isinstance(pack_id, str) or not pack_id.strip():
        raise ValueError("请指定要衍生新建的现装扩展包编号。")
    pack = get_installed_expansion(pack_id.strip(), service=service, source_paths=paths)

    raw_name = body.get("name")
    base_title = strip_ws_prefix(pack["title"]) or pack["title"]
    if isinstance(raw_name, str) and raw_name.strip():
        draft_name = strip_ws_prefix(raw_name.strip()) or raw_name.strip()
    else:
        draft_name = f"{base_title}（衍生版）"

    used_uids: set[int] = set()
    entries: list[dict] = []
    groups: list[str] = []
    entry_groups: dict[str, str] = {}

    for idx, src in enumerate(pack.get("entries") or []):
        cand_uid = _validate_uid(src.get("uid"))
        if cand_uid is None or cand_uid in used_uids:
            uid = _deterministic_uid(f"fork:{pack['packId']}:{idx}:{src.get('title', '')}", used=used_uids)
        else:
            uid = cand_uid
            used_uids.add(uid)
        raw_entry = {
            "uid": uid,
            "comment": str(src.get("title") or f"条目 #{uid}"),
            "content": str(src.get("content") or ""),
            "key": list(src.get("keys") or []),
            "keysecondary": list(src.get("keysecondary") or []),
            "constant": bool(src.get("constant")),
            "disable": bool(src.get("disable")),
            "selective": bool(src.get("selective", True)),
            "selectiveLogic": int(src.get("selectiveLogic", 0)),
            "position": int(src.get("position", 0)),
            "depth": int(src.get("depth", 4)),
            "order": int(src.get("order", 100)),
        }
        cleaned = strip_entry_workshop_markers(raw_entry, strip_body_meta=True)
        entries.append(cleaned)
        cat = str(src.get("category") or "扩展").strip() or "扩展"
        if cat not in groups:
            groups.append(cat)
        entry_groups[str(uid)] = cat

    summary = str(body.get("summary") or f"由酒馆现装扩展「{base_title}」（{pack['originLabel']}）衍生新建。").strip()
    draft_payload = {
        "name": draft_name,
        "type": str(body.get("type") or "custom"),
        "summary": summary,
        "region_name": str(body.get("region_name") or ""),
        "disable_targets": "",
        "replace_targets": "",
        "groups": groups,
        "entryGroups": entry_groups,
        "entries": entries,
    }
    saved = _save_draft(
        folder,
        draft_payload,
        change_summary=f"从现装扩展「{base_title}」衍生新建",
        health_evaluator=_make_health_evaluator(paths),
    )
    enriched = _enrich_draft_response(folder, service, paths, saved)
    return {
        **enriched,
        "forkedFromPackId": pack["packId"],
        "forkedFromTitle": base_title,
        "forkedFromOrigin": pack["originKind"],
    }


def _installed_preflight_entries(entries):
    adapted = []
    for row in entries or []:
        if not isinstance(row, dict):
            continue
        adapted.append(
            {
                "uid": row.get("uid"),
                "comment": row.get("title") or "",
                "content": row.get("content") or "",
                "key": list(row.get("keys") or []),
                "keysecondary": list(row.get("keysecondary") or []),
                "constant": bool(row.get("constant")),
                "disable": bool(row.get("disable")),
                "selective": bool(row.get("selective", True)),
                "selectiveLogic": row.get("selectiveLogic", 0),
                "position": row.get("position", 0),
                "depth": row.get("depth", 4),
                "order": row.get("order", 100),
            }
        )
    return adapted


_DRAFT_ACTIONS = {
    "draft_list",
    "draft_get",
    "draft_save",
    "draft_delete",
    "draft_entry_upsert",
    "draft_entry_delete",
    "draft_link_dossier",
    "draft_sync_linked",
    "draft_versions",
    "draft_version",
    "draft_diff",
    "draft_rollback",
    "draft_fork_installed",
}


def workshop_pack_action(service, body):
    action = body["action"]
    if action in _DRAFT_ACTIONS:
        folder = service.dossiers.dossiers_dir.parent.resolve() / "expansions"
        paths = _safe_source_paths(service)
        health_eval = _make_health_evaluator(paths)
        draft_id = body.get("id") or body.get("draft_id") or body.get("draftId")

        if action == "draft_list":
            return _list_drafts(folder, health_fallback=health_eval)
        if action == "draft_get":
            draft = _read_draft(folder, draft_id)
            return _enrich_draft_response(folder, service, paths, draft, refresh_health=True)
        if action == "draft_entry_upsert":
            saved, changed_uid, edit_receipts = _upsert_expansion_entry(folder, body, health_evaluator=health_eval)
            enriched = _enrich_draft_response(folder, service, paths, saved)
            enriched["changedUid"] = changed_uid
            if edit_receipts:
                enriched["editReceipts"] = edit_receipts
            return enriched
        if action == "draft_entry_delete":
            saved = delete_draft_entry(
                folder,
                draft_id,
                body.get("uid"),
                expected_revision=_resolve_expected_revision(body),
                health_evaluator=health_eval,
            )
            return _enrich_draft_response(folder, service, paths, saved)
        if action == "draft_link_dossier":
            dossier_id = body.get("dossierId") or body.get("dossier_id")
            branch_id = body.get("branchId") or body.get("branch_id") or "main"
            mode = body.get("mode") or "reference"
            saved = link_dossier_to_draft(
                folder,
                draft_id,
                service,
                dossier_id=dossier_id,
                branch_id=branch_id,
                mode=mode,
                group=body.get("group"),
                expected_revision=_resolve_expected_revision(body),
                health_evaluator=health_eval,
            )
            return _enrich_draft_response(folder, service, paths, saved)
        if action == "draft_sync_linked":
            saved = sync_linked_entries(
                folder,
                draft_id,
                service,
                uids=body.get("uids"),
                expected_revision=_resolve_expected_revision(body),
                health_evaluator=health_eval,
            )
            return _enrich_draft_response(folder, service, paths, saved)
        if action == "draft_versions":
            return list_draft_versions(folder, draft_id)
        if action == "draft_version":
            rev_raw = next(
                (
                    body[k] for k in ("revision", "rev", "targetRevision", "target_revision", "expectedRevision", "expected_revision")
                    if body.get(k) is not None
                ),
                None,
            )
            rev_val = _parse_optional_int(rev_raw, field_name="修订号")
            if rev_val is None or rev_val < 1:
                raise ValueError("请指定要查看的修订号。")
            return get_draft_version_snapshot(folder, draft_id, rev_val)
        if action == "draft_diff":
            from_rev = _parse_optional_int(
                body.get("fromRevision")
                if body.get("fromRevision") is not None
                else body.get("from_revision")
                if body.get("from_revision") is not None
                else body.get("from"),
                field_name="起始修订号",
            )
            to_rev = _parse_optional_int(
                body.get("toRevision")
                if body.get("toRevision") is not None
                else body.get("to_revision")
                if body.get("to_revision") is not None
                else body.get("to"),
                field_name="目标修订号",
            )
            return diff_draft_versions(folder, draft_id, from_revision=from_rev, to_revision=to_rev)
        if action == "draft_rollback":
            target_rev = _parse_optional_int(
                body.get("targetRevision")
                if body.get("targetRevision") is not None
                else body.get("target_revision"),
                field_name="目标修订号",
            )
            if target_rev is None:
                raise ValueError("请指定要回滚的目标修订号。")
            saved = rollback_draft(
                folder,
                draft_id,
                target_rev,
                expected_revision=_resolve_expected_revision(body),
                health_evaluator=health_eval,
            )
            return _enrich_draft_response(folder, service, paths, saved)
        if action == "draft_fork_installed":
            return _fork_installed_expansion(folder, service, paths, body)
        if action == "draft_delete":
            return _delete_draft(folder, draft_id, expected_revision=_resolve_expected_revision(body))
        if action == "draft_save":
            if "expectedRevision" in body:
                if "revision" in body and body["revision"] != body["expectedRevision"]:
                    raise ValueError("两处填写的草案版本不一致。")
                body = {**body, "revision": body["expectedRevision"]}
            amend_flag = _parse_bool_flag(body.get("amend"), default=False, field_name="amend")
            saved = _save_draft(folder, body, health_evaluator=health_eval, amend=amend_flag)
            return _enrich_draft_response(folder, service, paths, saved)
        raise ValueError(f"暂不支持扩展草案动作：{action}")
    if action in {"submission_draft_list", "submission_draft_get", "submission_draft_save", "submission_draft_delete"}:
        folder = service.dossiers.dossiers_dir.parent.resolve() / "submission_drafts"
        if action == "submission_draft_list":
            return submission_draft_store.list_drafts(folder)
        draft_id = body.get("id") or body.get("draft_id")
        if action == "submission_draft_get":
            return submission_draft_store.get_draft(folder, draft_id)
        revision = _resolve_expected_revision(body)
        if action == "submission_draft_delete":
            return submission_draft_store.delete_draft(folder, draft_id, expected_revision=revision)
        return submission_draft_store.save_draft(folder, {**body, "id": draft_id}, expected_revision=revision)
    paths = _source_paths(service)
    if action == "installed_list":
        raw_include = (
            body["includeOfficialEmbedded"]
            if "includeOfficialEmbedded" in body
            else body.get("include_official_embedded")
        )
        include_official = _parse_bool_flag(raw_include, default=False, field_name="includeOfficialEmbedded")
        return list_installed_expansions(
            service=service,
            source_paths=paths,
            include_official_embedded=include_official,
        )
    if action == "installed_get":
        pack_id = body.get("packId") or body.get("pack_id") or body.get("id")
        if not isinstance(pack_id, str) or not pack_id.strip():
            raise ValueError("请指定要查看的现装扩展包编号。")
        detail = get_installed_expansion(pack_id.strip(), service=service, source_paths=paths)
        health = run_expansion_preflight(
            _installed_preflight_entries(detail.get("entries") or []),
            expansion_name=detail["title"],
            source_paths=_paths_with_bound(service, paths),
        )
        override_map = health.get("overrideTargetsByUid") or {}
        token_map = health.get("entryTokens") or {}
        enriched_entries = [
            {
                **row,
                "estimatedTokens": token_map.get(str(row.get("uid")), 0),
                "overrideTargets": override_map.get(str(row.get("uid")), []),
            }
            for row in (detail.get("entries") or [])
        ]
        return {**detail, "entries": enriched_entries, "healthSummary": health}
    if action == "catalog":
        return _catalog(service, paths)
    if action == "entry":
        return _selected_entry(service, paths, body)
    if action == "guardrail_baseline":
        return load_life_tier_scale_baseline(paths.get("official_worldbook"))
    if action == "guardrail_audit":
        return _audit(service, paths, body)
    if action == "guardrail_batch":
        return _batch(service, paths, body.get("scope"))
    if action in {"race_overview_spec", "submission_race_overview"}:
        has_race_input = any(body.get(key) is not None for key in _RACE_QUERY_KEYS)
        race_payload = None if (action == "race_overview_spec" or not has_race_input) else body
        return _race_overview(paths, race_payload)
    operations = {"draft_scaffold": "scaffold", "draft_scan": "scan", "draft_apply": "apply",
                  "draft_verify_ejs": "verify", "draft_compile": "export"}
    if action in operations:
        folder = service.dossiers.dossiers_dir.parent.resolve() / "expansions"
        return _expansion(operations[action], paths, body, service=service, folder=folder)
    if action == "submission_tag_spec":
        return submission_tag_spec()
    if action == "submission_cover":
        return _submission_cover(service, body, paths=paths)
    if action in {"submission_preflight", "submission_build", "submission_export"}:
        return _submission(service, action.removeprefix("submission_"), paths, body)
    if action == "update_check":
        return service.workshop_updates_instance().check_all(book_key=body.get("bookKey") or body.get("book_key"))
    if action == "update_diff":
        return service.workshop_updates_instance().diff_modifications(
            book_key=body.get("bookKey") or body.get("book_key"),
            item_id=body.get("id") or body.get("dossierId") or body.get("patchId"),
        )
    if action == "update_resolve":
        workshop = service.workshop_updates_instance()
        resolution = body.get("resolution")
        if not resolution:
            raise ValueError("请指定三方裁决方式 resolution（take_theirs / keep_mine / manual）。")
        book_key = body.get("bookKey") or body.get("book_key")
        if body.get("dossierId"):
            return workshop.resolve_dossier_update(
                body["dossierId"],
                body.get("branchId") or "main",
                resolution,
                text=body.get("content"),
                book_key=book_key,
            )
        if body.get("patchId"):
            state = workshop.read("workshop")
            review = state.get("review") or ""
            return workshop.choose("workshop", review, body["patchId"], resolution, body.get("content"))
        raise ValueError("提交三方裁决请指定 dossierId 或 patchId。")
    if action == "update_export_overlay":
        return service.workshop_updates_instance().export_overlay_a(
            book_key=body.get("bookKey") or body.get("book_key"),
            dossier_ids=body.get("dossierIds") or body.get("dossier_ids"),
            patch_ids=body.get("patchIds") or body.get("patch_ids"),
        )
    if action == "update_export_compat":
        return service.workshop_updates_instance().export_compat_b(
            book_key=body.get("bookKey") or body.get("book_key"),
        )
    if action == "update_adopt_manual":
        return service.adopt_manual_workshop_edit(body)
    raise FileNotFoundError("未找到工坊工具箱接口。")


def _dispatch(service, path, args, actions):
    action = actions.get(path.removeprefix(_PREFIX + "/"))
    if not path.startswith(_PREFIX + "/") or action is None:
        raise FileNotFoundError("未找到工坊工具箱接口。")
    if path.endswith("/submission/worldbook-json"):
        args = {**args, "format": "worldbook_json"}
    return workshop_pack_action(service, {**args, "action": action})


def handle_get(service, path, first, qs):
    return _dispatch(service, path, first, _GET_ACTIONS)


def handle_post(service, path, body):
    return _dispatch(service, path, body, _POST_ACTIONS)


_bind_legacy(__name__, _draft_store)
