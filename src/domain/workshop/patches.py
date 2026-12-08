"""独立补丁层管理（JSON 声明式字段级补丁，支持草案与审批流）。"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from src.core.db import DEFAULT_DB_PATH, get_connection
from src.core.safety import (
    PROJECT_ROOT,
    ProtectedEntryLockedError,
    assert_writable_path,
    entry_name,
    get_source_paths,
    is_protected_oc,
    load_config,
    sha256_text,
)
from src.core.scanner import DLC_RAW_SNAPSHOT_PATH, extract_character_name, invoke_node_ejs_parser
from src.protocol.workshop_identity import DERIVED, NATIVE, VERIFIED, book_identities

PATCHES_DIR = PROJECT_ROOT / "data" / "patches"

ALLOWED_META_FIELDS = (
    "comment",
    "key",
    "keysecondary",
    "disable",
    "constant",
    "order",
    "position",
    "depth",
    "excludeRecursion",
    "preventRecursion",
    "delayUntilRecursion",
)


def source_span_from_utf16(content: str, start: int, end: int) -> tuple[int, int]:
    """Convert Acorn's JavaScript offsets to Python string offsets."""
    if not any(ord(char) > 0xffff for char in content[:end]):
        return start, end
    raw = content.encode("utf-16-le")
    return len(raw[:start * 2].decode("utf-16-le")), len(raw[:end * 2].decode("utf-16-le"))


def source_span_context(content: str, start: int, end: int) -> dict[str, str]:
    return {"context_before": content[max(0, start - 64) : start], "context_after": content[end : end + 64]}


def _slug(s: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "_", s).strip("_")
    return cleaned[:48] or "project"


def list_patches(patches_dir: Path | None = None, status: str | None = None) -> list[dict[str, Any]]:
    root = patches_dir or PATCHES_DIR
    if not root.exists():
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(root.rglob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        data["_file_path"] = str(p)
        if status is None or data.get("status") == status:
            out.append(data)
    return out


def _save_new_patch(path: Path, patch: dict, preserve_existing: bool) -> None:
    target = assert_writable_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, suffix=".tmp", delete=False) as handle:
        pending = Path(handle.name)
        try:
            json.dump(patch, handle, ensure_ascii=False, indent=2)
            handle.close()
            if not preserve_existing:
                os.replace(pending, target)
                return
            try:
                os.link(pending, target)
            except FileExistsError:
                existing = json.loads(target.read_text(encoding="utf-8"))
                if existing.get("target") != patch["target"] or existing.get("operation") != patch["operation"]:
                    raise ValueError("同一条目已有不同的补丁草稿，先到补丁审批箱核对。")
        finally:
            handle.close()
            pending.unlink(missing_ok=True)


def _book_entries_list(data: Any) -> list[dict[str, Any]]:
    raw = data.get("entries") if isinstance(data, dict) else None
    if isinstance(raw, dict):
        return [e for e in raw.values() if isinstance(e, dict)]
    if isinstance(raw, list):
        return [e for e in raw if isinstance(e, dict)]
    return []


def _read_book_rows(path: Path) -> list[dict[str, Any]]:
    from src.core.worldbook_discovery import read_worldbook

    try:
        return _book_entries_list(read_worldbook(path))
    except Exception:
        try:
            return _book_entries_list(json.loads(path.read_text(encoding="utf-8-sig")))
        except Exception:
            return []


def _protocol_baseline_label(db_path: Path | None = None) -> str:
    try:
        from src.protocol.rules_baseline import load_rules_baseline

        rules = load_rules_baseline()
        ver = rules.get("protocol_version") or rules.get("version")
        digest = rules.get("file_sha256") or rules.get("sha256")
        if ver and digest:
            return f"{ver}#{str(digest)[:12]}"
        if ver:
            return str(ver)
    except Exception:
        pass
    target_db = db_path or DEFAULT_DB_PATH
    if target_db and Path(target_db).is_file():
        conn = get_connection(target_db)
        try:
            snap = conn.execute(
                "SELECT protocol_version, file_sha256 FROM snapshots WHERE file_role = 'candlc_framework' ORDER BY snapshot_id DESC LIMIT 1"
            ).fetchone()
            if snap:
                return f"{snap['protocol_version']}#{snap['file_sha256'][:12]}"
        except Exception:
            pass
        finally:
            conn.close()
    return "unknown"


def _entry_record_from_raw(
    raw_entry: dict[str, Any],
    all_rows: list[dict[str, Any]],
    *,
    need_abilities: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]:
    uid = int(raw_entry["uid"])
    raw_content = str(raw_entry.get("content") or "")
    comment = str(raw_entry.get("comment") or "")
    extra = raw_entry.get("extra") if isinstance(raw_entry.get("extra"), dict) else {}
    identities = book_identities([r for r in all_rows if isinstance(r, dict) and r.get("uid") is not None])
    identity = identities.get(raw_entry["uid"], NATIVE)
    if identity == VERIFIED:
        project_id = str(extra.get("cw_project_id") or "LOCAL_NATIVE")
        cw_entry_key = extra.get("cw_entry_key")
    elif identity == DERIVED:
        project_id = "LOCAL_ORPHAN"
        cw_entry_key = extra.get("cw_entry_key")
    else:
        project_id = "LOCAL_NATIVE"
        cw_entry_key = None

    parsed_entry = invoke_node_ejs_parser([{"uid": uid, "content": raw_content}]).get(uid, {}) if need_abilities else None
    char_name = extract_character_name(comment, parsed_entry or {}, raw_content) or entry_name(comment)
    display_name = str(extra.get("cw_project_name_display") or project_id)
    version = str(extra.get("cw_project_version") or "-")
    content_sha = sha256_text(raw_content)
    record = {
        "composite_id": f"{project_id}::{cw_entry_key or 'NO_VERIFIED_WS_KEY'}::uid={uid}::{comment}",
        "uid": uid,
        "comment": comment,
        "raw_content": raw_content,
        "content_sha256": content_sha,
        "project_id": project_id,
        "cw_entry_key": cw_entry_key,
        "character_name": char_name,
        "display_name": display_name,
        "version": version,
        "disable": bool(raw_entry.get("disable", False)),
        "constant": bool(raw_entry.get("constant", False)),
        "order_num": raw_entry.get("order"),
        "position": raw_entry.get("position"),
        "keys_json": json.dumps(raw_entry.get("key") or [], ensure_ascii=False),
        "recursion_json": json.dumps(
            {
                "excludeRecursion": bool(raw_entry.get("excludeRecursion", False)),
                "preventRecursion": bool(raw_entry.get("preventRecursion", False)),
                "delayUntilRecursion": bool(raw_entry.get("delayUntilRecursion", False)),
            },
            ensure_ascii=False,
        ),
    }
    return record, raw_entry, parsed_entry


def _load_entry_from_db(
    uid: int,
    db_path: Path,
    *,
    ability_kind: str | None = None,
    ability_name: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
    if not db_path.is_file():
        return None, None, None
    conn = get_connection(db_path)
    try:
        entry = conn.execute("SELECT * FROM entries WHERE uid = ?", (uid,)).fetchone()
        if not entry:
            return None, None, None
        proj = conn.execute(
            "SELECT * FROM projects WHERE project_id = ?",
            (entry["project_id"],),
        ).fetchone()
        snap = conn.execute(
            "SELECT protocol_version, file_sha256 FROM snapshots WHERE file_role = 'candlc_framework' ORDER BY snapshot_id DESC LIMIT 1"
        ).fetchone()
        ab = None
        if ability_kind is not None and ability_name is not None:
            ab_row = conn.execute(
                "SELECT * FROM abilities WHERE uid = ? AND obj_kind = ? AND ability_name = ?",
                (uid, ability_kind, ability_name),
            ).fetchone()
            ab = dict(ab_row) if ab_row else None
        record = dict(entry)
        record["display_name"] = proj["display_name"] if proj else entry["project_id"]
        record["version"] = proj["version"] if proj else "-"
        baseline = f"{snap['protocol_version']}#{snap['file_sha256'][:12]}" if snap else None
        return record, ab, baseline
    finally:
        conn.close()


def _resolve_live_entry(
    uid: int,
    *,
    source_book_path: Path | None = None,
    source_ref: str | None = None,
    db_path: Path | None = None,
    ability_kind: str | None = None,
    ability_name: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None, str]:
    """优先从实时世界书读取条目与字段，仅在明确传入旧测试 db_path 或实时书不可用时回退 studio.db。"""
    need_abilities = ability_kind is not None and ability_name is not None

    # 1. 显式 source_ref：直接通过 worldbook_entry 读取实时世界书
    if source_ref:
        from src.domain.knowledge_base import worldbook_entry

        _, _, rows, raw_entry = worldbook_entry(source_ref)
        record, raw, parsed = _entry_record_from_raw(raw_entry, list(rows), need_abilities=need_abilities)
        ab = _extract_ability_from_parsed(parsed, ability_kind, ability_name) if need_abilities else None
        return record, raw, ab, _protocol_baseline_label(db_path)

    # 2. 显式 source_book_path：直接从目标世界书文件读取
    if source_book_path is not None:
        rows = _read_book_rows(source_book_path)
        raw_entry = next((r for r in rows if str(r.get("uid")) == str(uid)), None)
        if raw_entry is not None:
            record, raw, parsed = _entry_record_from_raw(raw_entry, rows, need_abilities=need_abilities)
            ab = _extract_ability_from_parsed(parsed, ability_kind, ability_name) if need_abilities else None
            return record, raw, ab, _protocol_baseline_label(db_path)

    # 3. 兼容旧测试：显式传入非默认隔离 db_path 且文件存在时优先查该测试库
    explicit_custom_db = db_path is not None and Path(db_path) != DEFAULT_DB_PATH and Path(db_path).is_file()
    if explicit_custom_db:
        db_rec, db_ab, db_base = _load_entry_from_db(uid, Path(db_path), ability_kind=ability_kind, ability_name=ability_name)
        if db_rec is not None:
            return db_rec, None, db_ab, db_base or _protocol_baseline_label(db_path)

    # 4. 默认优先读取实时世界书（已配置的 primary_dlc -> 本地快照 DLC_RAW_SNAPSHOT_PATH）
    candidate_books: list[Path] = []
    try:
        live_primary = get_source_paths(load_config()).get("primary_dlc")
        if live_primary is not None and Path(live_primary).is_file():
            candidate_books.append(Path(live_primary))
    except Exception:
        pass
    if DLC_RAW_SNAPSHOT_PATH.is_file() and DLC_RAW_SNAPSHOT_PATH not in candidate_books:
        candidate_books.append(DLC_RAW_SNAPSHOT_PATH)

    for book_path in candidate_books:
        rows = _read_book_rows(book_path)
        raw_entry = next((r for r in rows if str(r.get("uid")) == str(uid)), None)
        if raw_entry is not None:
            record, raw, parsed = _entry_record_from_raw(raw_entry, rows, need_abilities=need_abilities)
            ab = _extract_ability_from_parsed(parsed, ability_kind, ability_name) if need_abilities else None
            return record, raw, ab, _protocol_baseline_label(db_path)

    # 5. 最后兜底：若 studio.db 存在则兼容回退
    fallback_db = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    if fallback_db.is_file():
        db_rec, db_ab, db_base = _load_entry_from_db(uid, fallback_db, ability_kind=ability_kind, ability_name=ability_name)
        if db_rec is not None:
            return db_rec, None, db_ab, db_base or _protocol_baseline_label(fallback_db)

    raise ValueError(f"未找到目标条目: uid={uid}")


def _extract_ability_from_parsed(
    parsed: dict[str, Any] | None,
    ability_kind: str | None,
    ability_name: str | None,
) -> dict[str, Any] | None:
    if not isinstance(parsed, dict) or not ability_kind or not ability_name:
        return None
    items = (parsed.get("objects") or {}).get(ability_kind) or []
    match = next((it for it in items if isinstance(it, dict) and it.get("name") == ability_name), None)
    if not match:
        return None
    return {
        "ability_name": ability_name,
        "obj_kind": ability_kind,
        "field_spans_json": json.dumps(match.get("field_spans") or {}, ensure_ascii=False),
    }


def _existing_uids_from_sources(
    *,
    source_book_path: Path | None = None,
    db_path: Path | None = None,
) -> set[int]:
    if source_book_path is not None:
        rows = _read_book_rows(source_book_path)
        return {int(r["uid"]) for r in rows if str(r.get("uid", "")).isdigit()}
    explicit_custom_db = db_path is not None and Path(db_path) != DEFAULT_DB_PATH and Path(db_path).is_file()
    if explicit_custom_db:
        conn = get_connection(Path(db_path))
        try:
            return {int(r["uid"]) for r in conn.execute("SELECT uid FROM entries")}
        finally:
            conn.close()
    candidate_books: list[Path] = []
    try:
        live_primary = get_source_paths(load_config()).get("primary_dlc")
        if live_primary is not None and Path(live_primary).is_file():
            candidate_books.append(Path(live_primary))
    except Exception:
        pass
    if DLC_RAW_SNAPSHOT_PATH.is_file() and DLC_RAW_SNAPSHOT_PATH not in candidate_books:
        candidate_books.append(DLC_RAW_SNAPSHOT_PATH)
    for book_path in candidate_books:
        rows = _read_book_rows(book_path)
        if rows:
            return {int(r["uid"]) for r in rows if str(r.get("uid", "")).isdigit()}
    fallback_db = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    if fallback_db.is_file():
        conn = get_connection(fallback_db)
        try:
            return {int(r["uid"]) for r in conn.execute("SELECT uid FROM entries")}
        finally:
            conn.close()
    return set()


def create_field_patch(
    *,
    uid: int,
    ability_kind: str,
    ability_name: str,
    field_key: str,
    revised_text: str,
    severity: str,
    rule_ids: list[str],
    rationale: str,
    minimal_change_note: str,
    db_path: Path | None = None,
    patches_dir: Path | None = None,
    source_book_path: Path | None = None,
    source_ref: str | None = None,
    proposed_by: str = "human_or_llm",
    allow_protected_oc: bool = False,
) -> Path:
    """根据实时世界书（或兼容旧索引）中的精确 AST span 创建字段级草稿补丁（默认 draft，未审批不生效）。"""
    entry, _, ab, protocol_baseline = _resolve_live_entry(
        uid,
        source_book_path=source_book_path,
        source_ref=source_ref,
        db_path=db_path,
        ability_kind=ability_kind,
        ability_name=ability_name,
    )

    locked, lock_reason = is_protected_oc(dict(entry))
    if locked and not allow_protected_oc:
        raise ProtectedEntryLockedError(f"受保护的本地自建角色默认锁定只读（{lock_reason}），需用户显式解锁二次确认后才能创建补丁")

    if not ab:
        raise ValueError(f"未找到目标能力: uid={uid}, kind={ability_kind}, ability={ability_name}")

    field_spans = json.loads(ab["field_spans_json"] or "{}")
    # 支持直接字段名（如 "描述"）或 "效果.<子键>"
    target_span = None
    if field_key.startswith("效果."):
        sub_key = field_key[len("效果.") :]
        target_span = (field_spans.get("效果_subspans") or {}).get(sub_key)
    else:
        target_span = field_spans.get(field_key)

    if not target_span:
        raise ValueError(f"未找到字段级 AST span: uid={uid}, ability={ability_name}, field={field_key}")
    if target_span.get("node_type") not in ("Literal", "TemplateLiteral"):
        raise ValueError(f"字段不是纯静态字符串字面量，拒绝盲改: {target_span.get('node_type')}")

    raw_content = entry["raw_content"]
    val_start, val_end = source_span_from_utf16(raw_content, target_span["val_start"], target_span["val_end"])
    orig_literal = raw_content[val_start:val_end]
    orig_sha = sha256_text(orig_literal)
    if orig_sha != target_span["val_sha256"]:
        raise ValueError("字段源码哈希校验不一致，请先重新扫描索引")

    # 还原原始字符串文本用于人类可读对比
    try:
        orig_text = json.loads(orig_literal) if orig_literal.startswith('"') else orig_literal
    except Exception:
        orig_text = orig_literal

    proj_slug = _slug(entry.get("display_name") or entry["project_id"])
    patch_id = f"pat_{uid}_{_slug(ability_name)}_{_slug(field_key)}"
    patch_obj = {
        "patch_id": patch_id,
        "schema_version": "1.0",
        "status": "draft",
        "target": {
            "composite_id": entry["composite_id"],
            "source_worldbook": "现装 DLC",
            "source_uid": uid,
            "source_cw_project_id": entry["project_id"],
            "source_cw_entry_key": entry["cw_entry_key"],
            "source_dlc_version": entry.get("version") or "-",
            "source_entry_sha256": entry["content_sha256"],
            "source_entry_comment": entry["comment"],
            "character_name": entry["character_name"],
            "ability_kind": ability_kind,
            "ability_name": ability_name,
            "field_path": f"{ability_kind}['{ability_name}'].{field_key}",
            "field_key": field_key,
        },
        "operation": {
            "mode": "ast_string_literal_replace",
            "val_start": val_start,
            "val_end": val_end,
            "expected_original_text": orig_text,
            "expected_span_sha256": orig_sha,
            "revised_text": revised_text,
        },
        "audit_meta": {
            "severity": severity,
            "rule_ids": rule_ids,
            "protocol_baseline": protocol_baseline,
            "rationale": rationale,
            "minimal_change_note": minimal_change_note,
            "scope": "combat_effect_only",
            "proposed_by": proposed_by,
            "unlocked_protected_oc": bool(locked and allow_protected_oc),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "reviewed_by": None,
            "reviewed_at": None,
        },
    }

    target_file = (patches_dir or PATCHES_DIR) / proj_slug / f"{patch_id}.json"
    _save_new_patch(target_file, patch_obj, preserve_existing=False)
    return target_file


def set_patch_status(
    patch_id: str,
    new_status: str,
    *,
    reviewer: str = "user",
    patches_dir: Path | None = None,
) -> Path:
    if new_status not in ("draft", "approved", "rejected", "obsolete_deleted", "superseded_by_author", "conflict"):
        raise ValueError(f"非法补丁状态: {new_status}")
    for p in list_patches(patches_dir):
        if p.get("patch_id") == patch_id:
            fp = Path(p.pop("_file_path"))
            p["status"] = new_status
            p["audit_meta"]["reviewed_by"] = reviewer
            p["audit_meta"]["reviewed_at"] = datetime.now(timezone.utc).isoformat()
            _save_new_patch(fp, p, preserve_existing=False)
            return fp
    raise FileNotFoundError(f"未找到补丁: {patch_id}")


def _load_raw_entry_snapshot(uid: int, source_book_path: Path | None = None) -> dict[str, Any] | None:
    source = source_book_path if source_book_path is not None else DLC_RAW_SNAPSHOT_PATH
    if not source.exists():
        return None
    try:
        rows = _read_book_rows(source)
        return next((r for r in rows if str(r.get("uid")) == str(uid)), None)
    except Exception:
        return None


def _deterministic_new_uid(title: str, existing_uids: set[int]) -> int:
    digest = sha256_text(title.strip())
    uid = 700000 + (int(digest[:8], 16) % 290000)
    while uid in existing_uids:
        uid += 1
    return uid


def create_content_patch(
    *,
    uid: int,
    revised_content: str,
    rationale: str,
    minimal_change_note: str = "通用条目源码局部或全文修订",
    severity: str = "P2",
    rule_ids: list[str] | None = None,
    db_path: Path | None = None,
    patches_dir: Path | None = None,
    source_book_path: Path | None = None,
    source_ref: str | None = None,
    proposed_by: str = "web_ui_user",
    allow_protected_oc: bool = False,
) -> Path:
    """为任意条目正文/EJS 源码创建全文替换草稿补丁（优先直读实时世界书，强制零执行静态语法校验）。"""
    entry, _, _, protocol_baseline = _resolve_live_entry(
        uid,
        source_book_path=source_book_path,
        source_ref=source_ref,
        db_path=db_path,
    )

    locked, lock_reason = is_protected_oc(dict(entry))
    if locked and not allow_protected_oc:
        raise ProtectedEntryLockedError(f"受保护的本地自建角色默认锁定只读（{lock_reason}），需用户显式解锁二次确认后才能创建补丁")

    orig_content = entry["raw_content"]
    if revised_content == orig_content:
        raise ValueError("源码内容未发生任何改动")

    parsed = invoke_node_ejs_parser([{"uid": uid, "content": revised_content}]).get(uid, {})
    if not parsed.get("syntax_ok", True):
        raise ValueError(f"EJS 语法校验未通过，拒绝保存补丁: {parsed.get('syntax_error')}")

    proj_slug = _slug(entry.get("display_name") or entry["project_id"])
    patch_id = f"pat_content_{uid}"
    patch_obj = {
        "patch_id": patch_id,
        "schema_version": "1.0",
        "status": "draft",
        "target": {
            "composite_id": entry["composite_id"],
            "source_worldbook": "现装 DLC",
            "source_uid": uid,
            "source_cw_project_id": entry["project_id"],
            "source_cw_entry_key": entry["cw_entry_key"],
            "source_dlc_version": entry.get("version") or "-",
            "source_entry_sha256": entry["content_sha256"],
            "source_entry_comment": entry["comment"],
            "character_name": entry["character_name"] or entry["comment"],
            "ability_kind": "entry_content",
            "ability_name": entry["comment"],
            "field_path": "entry.content",
            "field_key": "正文与EJS源码",
        },
        "operation": {
            "mode": "entry_content_replace",
            "expected_entry_sha256": sha256_text(orig_content),
            "expected_original_text": orig_content,
            "revised_text": revised_content,
            "revised_content": revised_content,
        },
        "audit_meta": {
            "severity": severity,
            "rule_ids": rule_ids or ["MANUAL-CONTENT-EDIT"],
            "protocol_baseline": protocol_baseline,
            "rationale": rationale or "玩家在通用条目编辑器中修改正文或脚本",
            "minimal_change_note": minimal_change_note,
            "scope": "entry_content",
            "proposed_by": proposed_by,
            "unlocked_protected_oc": bool(locked and allow_protected_oc),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "reviewed_by": None,
            "reviewed_at": None,
        },
    }
    target_file = (patches_dir or PATCHES_DIR) / proj_slug / f"{patch_id}.json"
    _save_new_patch(target_file, patch_obj, preserve_existing=False)
    return target_file


def create_meta_patch(
    *,
    uid: int,
    meta_updates: dict[str, Any],
    rationale: str = "修改条目触发词、开关或插入位置",
    db_path: Path | None = None,
    patches_dir: Path | None = None,
    source_book_path: Path | None = None,
    source_ref: str | None = None,
    proposed_by: str = "web_ui_user",
    allow_protected_oc: bool = False,
) -> Path:
    """为条目白名单元数据（触发词/禁用开关/位置/排序/递归）创建草稿补丁。"""
    for k in meta_updates:
        if k not in ALLOWED_META_FIELDS:
            raise ValueError(f"不允许通过元数据补丁修改受保护字段: {k}")

    entry, raw_live, _, protocol_baseline = _resolve_live_entry(
        uid,
        source_book_path=source_book_path,
        source_ref=source_ref,
        db_path=db_path,
    )

    locked, lock_reason = is_protected_oc(dict(entry))
    if locked and not allow_protected_oc:
        raise ProtectedEntryLockedError(f"受保护的本地自建角色默认锁定只读（{lock_reason}），需用户显式解锁二次确认后才能创建补丁")

    raw_snap = raw_live if raw_live is not None else _load_raw_entry_snapshot(uid, source_book_path)
    if raw_snap is not None and sha256_text(str(raw_snap.get("content", ""))) != entry["content_sha256"]:
        if source_book_path is not None:
            raise ValueError("读取到的原版已更新。请先重新载入条目，再修改设置。")
        raw_snap = None
    rec = json.loads(entry["recursion_json"] or "{}")
    db_fallback: dict[str, Any] = {
        "comment": entry["comment"],
        "key": json.loads(entry["keys_json"] or "[]"),
        "keysecondary": [],
        "disable": bool(entry["disable"]),
        "constant": bool(entry["constant"]),
        "order": entry["order_num"],
        "position": entry["position"],
        "depth": None,
        "excludeRecursion": bool(rec.get("excludeRecursion", False)),
        "preventRecursion": bool(rec.get("preventRecursion", False)),
        "delayUntilRecursion": bool(rec.get("delayUntilRecursion", False)),
    }

    changes: dict[str, dict[str, Any]] = {}
    for fld, new_val in meta_updates.items():
        orig_val = raw_snap.get(fld) if raw_snap is not None else db_fallback.get(fld)
        if orig_val != new_val:
            changes[fld] = {"expected_original": orig_val, "revised": new_val}

    if not changes:
        raise ValueError("未检测到元数据变更")

    orig_summary = json.dumps({k: v["expected_original"] for k, v in changes.items()}, ensure_ascii=False, indent=2)
    rev_summary = json.dumps({k: v["revised"] for k, v in changes.items()}, ensure_ascii=False, indent=2)

    proj_slug = _slug(entry.get("display_name") or entry["project_id"])
    patch_id = f"pat_meta_{uid}"
    patch_obj = {
        "patch_id": patch_id,
        "schema_version": "1.0",
        "status": "draft",
        "target": {
            "composite_id": entry["composite_id"],
            "source_worldbook": "现装 DLC",
            "source_uid": uid,
            "source_cw_project_id": entry["project_id"],
            "source_cw_entry_key": entry["cw_entry_key"],
            "source_dlc_version": entry.get("version") or "-",
            "source_entry_sha256": entry["content_sha256"],
            "source_entry_comment": entry["comment"],
            "character_name": entry["character_name"] or entry["comment"],
            "ability_kind": "entry_meta",
            "ability_name": entry["comment"],
            "field_path": "entry.meta",
            "field_key": ", ".join(changes.keys()),
        },
        "operation": {
            "mode": "entry_meta_patch",
            "changes": changes,
            "expected_original_text": orig_summary,
            "revised_text": rev_summary,
        },
        "audit_meta": {
            "severity": "P2",
            "rule_ids": ["MANUAL-META-EDIT"],
            "protocol_baseline": protocol_baseline,
            "rationale": rationale or "调整条目触发词、启用状态或注入位置",
            "minimal_change_note": "仅更新条目元数据，不改动正文与脚本",
            "scope": "entry_meta",
            "proposed_by": proposed_by,
            "unlocked_protected_oc": bool(locked and allow_protected_oc),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "reviewed_by": None,
            "reviewed_at": None,
        },
    }
    target_file = (patches_dir or PATCHES_DIR) / proj_slug / f"{patch_id}.json"
    _save_new_patch(target_file, patch_obj, preserve_existing=False)
    return target_file


def create_new_entry_patch(
    *,
    comment: str,
    content: str,
    keys: list[str] | None = None,
    keysecondary: list[str] | None = None,
    entry_type: str = "其他",
    disable: bool = False,
    constant: bool = False,
    order: int = 600,
    position: int = 4,
    depth: int = 4,
    exclude_recursion: bool = True,
    prevent_recursion: bool = True,
    delay_until_recursion: bool = False,
    rationale: str = "本地新建 DLC 条目",
    db_path: Path | None = None,
    patches_dir: Path | None = None,
    source_book_path: Path | None = None,
    proposed_by: str = "web_ui_user",
    preserve_existing: bool = False,
) -> Path:
    """为新建本地条目创建草稿补丁（生成确定性 UID 并校验 EJS 语法，不强依赖 studio.db）。"""
    clean_comment = comment.strip()
    if not clean_comment:
        raise ValueError("新条目标题 (comment) 不能为空")

    existing_uids = _existing_uids_from_sources(source_book_path=source_book_path, db_path=db_path)
    protocol_baseline = _protocol_baseline_label(db_path)

    new_uid = _deterministic_new_uid(clean_comment, existing_uids)
    parsed = invoke_node_ejs_parser([{"uid": new_uid, "content": content}]).get(new_uid, {})
    if not parsed.get("syntax_ok", True):
        raise ValueError(f"新条目 EJS 语法校验未通过，拒绝创建: {parsed.get('syntax_error')}")

    tag_prefix = f"[{entry_type}]" if entry_type and not clean_comment.startswith("[") else ""
    final_comment = f"{tag_prefix}{clean_comment}"
    entry_payload = {
        "uid": new_uid,
        "key": [str(k).strip() for k in (keys or []) if str(k).strip()],
        "keysecondary": [str(k).strip() for k in (keysecondary or []) if str(k).strip()],
        "comment": final_comment,
        "content": content,
        "constant": bool(constant),
        "vectorized": False,
        "selective": True,
        "selectiveLogic": 0,
        "addMemo": True,
        "order": int(order),
        "position": int(position),
        "disable": bool(disable),
        "excludeRecursion": bool(exclude_recursion),
        "preventRecursion": bool(prevent_recursion),
        "delayUntilRecursion": bool(delay_until_recursion),
        "probability": 100,
        "useProbability": True,
        "depth": int(depth),
        "group": "",
        "groupOverride": False,
        "groupWeight": 100,
        "scanDepth": None,
        "caseSensitive": None,
        "matchWholeWords": None,
        "useGroupScoring": None,
        "automationId": "",
        "role": 0,
        "characterFilter": {"isExclude": False, "names": [], "tags": []},
    }

    patch_id = f"pat_new_{new_uid}"
    patch_obj = {
        "patch_id": patch_id,
        "schema_version": "1.0",
        "status": "draft",
        "target": {
            "composite_id": f"LOCAL_CREATED::NO_VERIFIED_WS_KEY::uid={new_uid}::{entry_type or '其他'}::{clean_comment}",
            "source_worldbook": "现装 DLC",
            "source_uid": new_uid,
            "source_cw_project_id": "LOCAL_CREATED",
            "source_cw_entry_key": None,
            "source_dlc_version": "local",
            "source_entry_sha256": None,
            "character_name": final_comment,
            "ability_kind": "entry_create",
            "ability_name": final_comment,
            "field_path": f"entries.{new_uid}",
            "field_key": "新建本地条目",
        },
        "operation": {
            "mode": "entry_create",
            "entry_payload": entry_payload,
            "expected_original_text": "(新条目，原文件无此条目)",
            "revised_text": f"UID={new_uid} | 标题={final_comment}\n\n{content}",
        },
        "audit_meta": {
            "severity": "P3",
            "rule_ids": ["LOCAL-NEW-ENTRY"],
            "protocol_baseline": protocol_baseline,
            "rationale": rationale or "玩家在本地新建独立条目",
            "minimal_change_note": "仅附加本地新条目，不修改任何原作者条目",
            "scope": "entry_create",
            "proposed_by": proposed_by,
            "unlocked_protected_oc": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "reviewed_by": None,
            "reviewed_at": None,
        },
    }
    target_file = (patches_dir or PATCHES_DIR) / "LOCAL_CREATED" / f"{patch_id}.json"
    _save_new_patch(target_file, patch_obj, preserve_existing)
    return target_file


def create_span_patch(
    *,
    uid: int,
    span_start: int,
    span_end: int,
    revised_text: str,
    node_label: str = "事件片段",
    rationale: str = "事件/源码局部手术修改",
    severity: str = "P2",
    db_path: Path | None = None,
    patches_dir: Path | None = None,
    source_book_path: Path | None = None,
    source_ref: str | None = None,
    proposed_by: str = "event_studio",
    allow_protected_oc: bool = False,
    expected_entry_sha256: str | None = None,
    expected_span_sha256: str | None = None,
    preserve_existing: bool = False,
) -> Path:
    """为任意条目的精确字符区间 [span_start, span_end) 创建局部替换补丁（绝不改动区间外源码）。"""
    entry, _, _, protocol_baseline = _resolve_live_entry(
        uid,
        source_book_path=source_book_path,
        source_ref=source_ref,
        db_path=db_path,
    )

    locked, lock_reason = is_protected_oc(dict(entry))
    if locked and not allow_protected_oc:
        raise ProtectedEntryLockedError(f"受保护的本地自建角色默认锁定只读（{lock_reason}），需用户显式解锁二次确认后才能创建补丁")

    orig_content = entry["raw_content"]
    s = int(span_start)
    e = int(span_end)
    if s < 0 or e <= s or e > len(orig_content):
        raise ValueError(f"局部区间越界或无效: [{s}, {e}) / 总长 {len(orig_content)}")

    orig_slice = orig_content[s:e]
    if expected_entry_sha256 is not None and sha256_text(orig_content) != expected_entry_sha256:
        raise ValueError("原条目已更新，请重新读取。")
    if expected_span_sha256 is not None and sha256_text(orig_slice) != expected_span_sha256:
        raise ValueError("原片段已更新，请重新审阅。")
    if revised_text == orig_slice:
        raise ValueError("局部片段内容未发生任何改动")

    candidate = orig_content[:s] + revised_text + orig_content[e:]
    parsed = invoke_node_ejs_parser([{"uid": uid, "content": candidate}]).get(uid, {})
    if not parsed.get("syntax_ok", True):
        raise ValueError(f"局部替换后整条目 EJS 语法校验未通过，拒绝保存补丁: {parsed.get('syntax_error')}")

    proj_slug = _slug(entry.get("display_name") or entry["project_id"])
    patch_id = f"pat_span_{uid}_{s}_{e}"
    patch_obj = {
        "patch_id": patch_id,
        "schema_version": "1.0",
        "status": "draft",
        "target": {
            "composite_id": entry["composite_id"],
            "source_worldbook": "现装 DLC",
            "source_uid": uid,
            "source_cw_project_id": entry["project_id"],
            "source_cw_entry_key": entry["cw_entry_key"],
            "source_dlc_version": entry.get("version") or "-",
            "source_entry_sha256": entry["content_sha256"],
            "source_entry_comment": entry["comment"],
            "character_name": entry["character_name"] or entry["comment"],
            "ability_kind": "event_span",
            "ability_name": node_label or entry["comment"],
            "field_path": f"entry.content[{s}:{e}]",
            "field_key": f"局部片段:{node_label}",
        },
        "operation": {
            "mode": "source_span_replace",
            "span_start": s,
            "span_end": e,
            "expected_span_sha256": sha256_text(orig_slice),
            "expected_entry_sha256": sha256_text(orig_content),
            "expected_original_text": orig_slice,
            "revised_text": revised_text,
            **source_span_context(orig_content, s, e),
        },
        "audit_meta": {
            "severity": severity,
            "rule_ids": ["MANUAL-SPAN-EDIT"],
            "protocol_baseline": protocol_baseline,
            "rationale": rationale or f"在事件档案局部修订「{node_label}」",
            "minimal_change_note": "仅替换目标 Span 区间，其余幕与脚本逐字节原样保留",
            "scope": "source_span",
            "proposed_by": proposed_by,
            "unlocked_protected_oc": bool(locked and allow_protected_oc),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "reviewed_by": None,
            "reviewed_at": None,
        },
    }
    target_file = (patches_dir or PATCHES_DIR) / proj_slug / f"{patch_id}.json"
    _save_new_patch(target_file, patch_obj, preserve_existing)
    return target_file


def delete_patch(patch_id: str, *, patches_dir: Path | None = None) -> Path:
    """删除指定草稿或已有补丁文件（受项目路径安全护栏约束）。"""
    for p in list_patches(patches_dir):
        if p.get("patch_id") == patch_id:
            fp = assert_writable_path(Path(p["_file_path"]))
            fp.unlink()
            return fp
    raise FileNotFoundError(f"未找到补丁: {patch_id}")
