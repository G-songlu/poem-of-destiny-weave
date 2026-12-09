"""<user> 主控档案（Protagonist）与通用开局模组档案馆独立存储与版本管理。

职责边界：
- 仅读写项目 data/protagonists/ 与 data/opening_archive/（或测试隔离目录），受 assert_writable_path 物理护栏保护；
- 严格采用 SQLite 写锁 + 原子替换写入 + 乐观锁（expected_revision）+ 操作幂等（operation_id）；
- 完整保留并透传 WO-26 预留扩展字段（rumor_pool / decision_ledger / save_bindings / legacy_snapshots）；
- 严禁修改任何酒馆原件、官方世界书、canDLC 或现装 DLC。
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any
from urllib.parse import quote

from src.domain.dossier.dossier_store import (
    DossierConflict,
    VALID_IMAGE_EXTS,
    _atomic_write,
    _dossier_write_lock,
    _new_id,
    _now_iso,
)
from src.core.safety import (
    assert_writable_path,
    filesystem_path,
    PROJECT_ROOT,
    resolve_local_path,
    sha256_bytes,
    sha256_text,
)

from .. import asset_index as _asset_index
from .normalization import (
    decision_status,
    DECISION_STATUSES,
    FIVE_ATTR_KEYS,
    normalize_protagonist_payload,
    RUMOR_STATES,
    VALID_VISIBILITIES,
    _ARCHIVE_LIST_FIELDS,
    _clean_int,
    _clean_str,
    _clean_str_list,
    _normalize_portrait,
    _PROTAGONIST_ID_RE,
)

PROTAGONISTS_DIR = PROJECT_ROOT / "data" / "protagonists"
_OPERATION_ID_RE = re.compile(r"[a-zA-Z0-9_.:-]{1,140}")
_ASSET_FILENAME_RE = re.compile(r"[a-zA-Z0-9_-]{1,80}\.(?:png|jpg|jpeg|webp|gif)", re.IGNORECASE)
_SNAPSHOT_FIELDS = (
    "name",
    "epithet",
    "life_tier",
    "status",
    "portrait",
    "persona",
    "opening",
    "custom_start",
    "causal_web",
    "causal_ignored",
    *_ARCHIVE_LIST_FIELDS,
)
_MAX_VERSIONS = 40
_MAX_OPERATIONS = 80
_MAX_IMAGE_BYTES = 8 * 1024 * 1024


def default_protagonists_dir(dossiers_dir: Path) -> Path:
    """按隔离工作目录推导主控档案目录。"""
    return dossiers_dir.parent / "protagonists"


def _validate_operation_id(operation_id: str | None) -> str | None:
    if operation_id is None:
        return None
    op = str(operation_id).strip()
    if not op or not _OPERATION_ID_RE.fullmatch(op):
        raise ValueError("无效的 operationId，仅支持 1–140 位字母、数字、下划线、点、冒号或连字符。")
    return op


def _digest_payload(tag: str, payload: Any) -> str:
    encoded = json.dumps({"tag": tag, "payload": payload}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text(encoded)


def _protagonist_path(protagonist_id: str, protagonists_dir: Path | None = None) -> Path:
    pid = str(protagonist_id or "").strip()
    if not _PROTAGONIST_ID_RE.fullmatch(pid):
        raise ValueError(f"无效的主控档案 ID: {protagonist_id}")
    return (protagonists_dir or PROTAGONISTS_DIR) / f"{pid}.json"


def _public_protagonist(
    record: dict[str, Any],
    *,
    include_internal: bool = False,
    include_health: bool = True,
) -> dict[str, Any]:
    out = deepcopy(record)
    if not include_internal:
        out.pop("_operations", None)
        if include_health:
            from .audit import build_protagonist_health_summary

            out["healthSummary"] = build_protagonist_health_summary(out)
    else:
        out.pop("healthSummary", None)
    return out


def _core_snapshot(record: dict[str, Any]) -> dict[str, Any]:
    return {field: deepcopy(record.get(field)) for field in _SNAPSHOT_FIELDS}


def _normalize_protagonist_versions(record: dict[str, Any]) -> str | None:
    """向下兼容旧线性历史：平滑补齐 parent_version_id 与 active_version_id。"""
    versions = record.get("versions")
    if not isinstance(versions, list) or not versions:
        record["active_version_id"] = None
        return None
    valid_ids: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in versions:
        if not isinstance(item, dict):
            continue
        vid = _clean_str(item.get("version_id"))
        if not vid:
            continue
        if "parent_version_id" in item:
            raw_parent = item.get("parent_version_id")
            parent_vid = _clean_str(raw_parent) if isinstance(raw_parent, str) and _clean_str(raw_parent) != vid else None
            if parent_vid == "":
                parent_vid = None
        else:
            parent_vid = valid_ids[-1] if valid_ids else None
        item["parent_version_id"] = parent_vid
        valid_ids.append(vid)
        by_id[vid] = item
    if not valid_ids:
        record["active_version_id"] = None
        return None
    raw_active = _clean_str(record.get("active_version_id"))
    if raw_active and raw_active in by_id:
        active_vid = raw_active
    else:
        raw_label = _clean_str(record.get("version_label"))
        matched = [vid for vid in valid_ids if _clean_str(by_id[vid].get("version_label")) == raw_label] if raw_label else []
        active_vid = matched[-1] if matched else valid_ids[-1]
    record["active_version_id"] = active_vid
    active_label = _clean_str(by_id[active_vid].get("version_label"))
    if active_label:
        record["version_label"] = active_label
    return active_vid


def _next_version_label(current_label: str, versions: list[dict[str, Any]] | None = None) -> str:
    best_major, best_minor = 1, -1
    candidates = [str(v.get("version_label") or "").strip() for v in (versions or []) if isinstance(v, dict)]
    if current_label:
        candidates.append(str(current_label).strip())
    for raw in candidates:
        match = re.fullmatch(r"v(\d+)\.(\d+)", raw)
        if match:
            pair = (int(match.group(1)), int(match.group(2)))
            if pair > (best_major, best_minor):
                best_major, best_minor = pair
    if best_minor < 0:
        return "v1.1"
    return f"v{best_major}.{best_minor + 1}"


def _append_version(record: dict[str, Any], reason: str, *, initial: bool = False) -> dict[str, Any]:
    versions = list(record.get("versions") or [])
    record["versions"] = versions
    parent_vid = None if (initial or not versions) else _normalize_protagonist_versions(record)
    if initial or not versions:
        label = "v1.0"
    else:
        label = _next_version_label(record.get("version_label") or versions[-1].get("version_label") or "v1.0", versions)
    snap = {
        "version_id": _new_id("ver"),
        "parent_version_id": parent_vid,
        "version_label": label,
        "created_at": _now_iso(),
        "reason": _clean_str(reason, "更新主控档案"),
        "snapshot": _core_snapshot(record),
    }
    versions.append(snap)
    if len(versions) > _MAX_VERSIONS:
        versions = versions[-_MAX_VERSIONS:]
    record["versions"] = versions
    record["version_label"] = label
    record["active_version_id"] = snap["version_id"]
    return snap


def _record_operation(record: dict[str, Any], operation_id: str | None, digest: str, context: dict | None = None) -> None:
    if not operation_id:
        return
    ops = dict(record.get("_operations") or {})
    ops[operation_id] = {
        "digest": digest,
        "revision": record["revision"],
        "recorded_at": _now_iso(),
    }
    if context:
        ops[operation_id]["context"] = context
    if len(ops) > _MAX_OPERATIONS:
        keys = list(ops.keys())[-_MAX_OPERATIONS:]
        ops = {k: ops[k] for k in keys}
    record["_operations"] = ops


def _check_replay(record: dict[str, Any], operation_id: str | None, digest: str) -> dict[str, Any] | None:
    if not operation_id:
        return None
    op_entry = (record.get("_operations") or {}).get(operation_id)
    if op_entry is None:
        return None
    if op_entry.get("digest") != digest:
        raise DossierConflict(f"operationId「{operation_id}」已用于另一项主控档案操作，请使用新标识。")
    return _public_protagonist(record, include_internal=False)


def create_protagonist(
    payload: dict[str, Any],
    *,
    protagonists_dir: Path | None = None,
    operation_id: str | None = None,
    adopt_save_id: str | None = None,
) -> dict[str, Any]:
    """新建主控档案（支持 operation_id 幂等防重与原子写盘）。"""
    root = protagonists_dir or PROTAGONISTS_DIR
    op_id = _validate_operation_id(operation_id)
    raw = dict(payload or {})
    if op_id and not _clean_str(raw.get("protagonist_id")):
        raw["protagonist_id"] = "pro_" + sha256_text(op_id)[:12]

    normalized = normalize_protagonist_payload(raw, existing=None)
    digest = _digest_payload("create", raw)
    fp = assert_writable_path(_protagonist_path(normalized["protagonist_id"], root))

    with _dossier_write_lock(root):
        if adopt_save_id and (existing_id := bound_protagonist_id(adopt_save_id, root)):
            return load_protagonist(existing_id, protagonists_dir=root)
        disk_path = filesystem_path(fp)
        if disk_path.exists():
            current = json.loads(disk_path.read_text(encoding="utf-8"))
            replayed = _check_replay(current, op_id, digest)
            if replayed is not None:
                return replayed
            raise DossierConflict(f"主控档案 {normalized['protagonist_id']} 已存在。")

        now = _now_iso()
        normalized["created_at"] = now
        normalized["updated_at"] = now
        normalized["revision"] = 1
        _append_version(normalized, "初始化主控档案", initial=True)
        _record_operation(normalized, op_id, digest)
        _atomic_write(fp, json.dumps(normalized, ensure_ascii=False, indent=2).encode("utf-8"))

    return _public_protagonist(normalized, include_internal=False)


def _upgrade_bound_save(record):
    """Recover the old importer’s fields on read; disk writes still require an explicit action."""
    cs = record.get("custom_start") or {}
    binding = next((b for b in record.get("save_bindings", []) if isinstance(b, dict) and b.get("chat_file") and b.get("save_id")), None)
    if not binding or cs.get("attribute_source") in {"tavern_save", "custom"} or "first_ai_reply" in (record.get("opening") or {}):
        return
    from .tavern_saves import get_tavern_save_protagonist, _clean_save_greeting
    from .save_payload import build_protagonist_payload_from_tavern_save

    try:
        source = get_tavern_save_protagonist(binding["save_id"])
    except (OSError, ValueError):
        source = {}
    same_snapshot = bool(source and source.get("updated_at") == binding.get("updated_at"))
    restored = build_protagonist_payload_from_tavern_save(source) if same_snapshot else {}
    initial = next((v.get("snapshot", {}) for v in record.get("versions", []) if v.get("version_label") == "v1.0"), {})
    original_cs = initial.get("custom_start", cs)
    if all(cs.get(k) == original_cs.get(k) for k in ("base_points", "attribute_points")):
        # In old records each sum was final minus tier growth.
        growth = max(0, int(binding.get("life_tier") or 1) - 1)
        cs["attributes"] = restored.get("custom_start", {}).get("attributes") or {
            k: cs.get("base_points", {}).get(k, 0) + cs.get("attribute_points", {}).get(k, 0) + growth
            for k in FIVE_ATTR_KEYS}
        cs["attribute_source"] = "tavern_save"
        cs.pop("base_points", None)
        cs.pop("attribute_points", None)
    if restored:
        for k in ("statuses", "resources"):
            cs.setdefault(k, restored["custom_start"][k])
        if cs.get("ascensions") == original_cs.get("ascensions"):
            cs["ascensions"] = restored["custom_start"]["ascensions"]
    persona = record.get("persona", {})
    for k, prefix in (("reputation", "当前声誉："), ("important_dates", "重要日期：")):
        if value := binding.get(k):
            persona.setdefault(k, value)
            persona["continue_anchors"] = [v for v in _clean_str_list(persona.get("continue_anchors")) if v != prefix + value]
    if restored:
        persona.setdefault("external_db_source", restored["persona"]["external_db_source"])
    opening = record.get("opening", {})
    greeting = opening.get("greeting_text", "")
    if greeting and greeting == initial.get("opening", opening).get("greeting_text"):
        opening["first_ai_reply"] = _clean_save_greeting(greeting)
        opening["greeting_text"] = source.get("opening_context", "")
    else:
        opening["first_ai_reply"] = source.get("opening_greeting", "")


def load_protagonist(
    protagonist_id: str,
    *,
    protagonists_dir: Path | None = None,
    expected_revision: int | None = None,
    include_internal: bool = False,
) -> dict[str, Any]:
    """读取主控档案并可选校验乐观锁修订号。"""
    fp = _protagonist_path(protagonist_id, protagonists_dir)
    disk = filesystem_path(fp)
    if not disk.exists():
        raise FileNotFoundError(f"未找到主控档案: {protagonist_id}")
    raw = json.loads(disk.read_text(encoding="utf-8"))
    if expected_revision is not None and raw.get("revision", 0) != expected_revision:
        raise DossierConflict(f"主控档案当前修订号为 {raw.get('revision', 0)}，与预期 {expected_revision} 不一致，请先刷新。")
    # 读出时确保 WO-26 四字段与基础结构补齐（不改写原盘）
    for field in _ARCHIVE_LIST_FIELDS:
        raw.setdefault(field, [])
    raw.setdefault("causal_ignored", [])
    if isinstance(persona := raw.get("persona"), dict):
        for key in ("continue_anchors", "forbidden_ooc"):
            if key in persona:
                persona[key] = _clean_str_list(persona[key])
    _upgrade_bound_save(raw)
    _normalize_protagonist_versions(raw)
    return _public_protagonist(raw, include_internal=include_internal)


def _protagonist_summary(record: dict[str, Any]) -> dict[str, Any]:
    persona = record.get("persona") if isinstance(record.get("persona"), dict) else {}
    opening = record.get("opening") if isinstance(record.get("opening"), dict) else {}
    cs = record.get("custom_start") if isinstance(record.get("custom_start"), dict) else {}
    versions = record.get("versions") if isinstance(record.get("versions"), list) else []
    active_vid = _clean_str(record.get("active_version_id")) or (
        _clean_str(versions[-1].get("version_id")) if versions and isinstance(versions[-1], dict) else None
    )
    return {
        "protagonist_id": record.get("protagonist_id"),
        "name": record.get("name") or "未命名主控",
        "epithet": record.get("epithet") or "",
        "life_tier": _clean_int(record.get("life_tier"), 1, minimum=1, maximum=7),
        "status": record.get("status") or "drafting",
        "portrait": deepcopy(record.get("portrait") or {"mode": "tavern_persona", "active_index": 0, "gallery": []}),
        "revision": _clean_int(record.get("revision"), 0, minimum=0),
        "version_label": record.get("version_label") or "v1.0",
        "active_version_id": active_vid,
        "race": persona.get("race") or "",
        "save_ids": [b["save_id"] for b in record.get("save_bindings", []) if isinstance(b, dict) and b.get("save_id")],
        "start_location": cs.get("start_location") or "",
        "level": _clean_int(cs.get("level"), 1, minimum=1, maximum=25),
        "opening_title": opening.get("title") or "",
        "origin_mode": opening.get("origin_mode") or "original",
        "partner_count": len(cs.get("partners") or []),
        "causal_count": len(record.get("causal_web") or []),
        "arc_beat_count": len(opening.get("arc_beats") or []),
        "linked_event_dossier_id": opening.get("linked_event_dossier_id") or "",
        "created_at": record.get("created_at") or "",
        "updated_at": record.get("updated_at") or "",
    }


def list_protagonists(*, protagonists_dir: Path | None = None) -> list[dict[str, Any]]:
    """按 updated_at 倒序返回主控档案摘要列表。"""
    rows: list[dict[str, Any]] = []
    for path in _asset_index.protagonist_files(protagonists_dir or PROTAGONISTS_DIR):
        try:
            record = _asset_index.read_json(path, encoding="utf-8")
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("protagonist_id") == path.stem:
            rows.append(_protagonist_summary(record))
    return sorted(rows, key=lambda item: str(item.get("updated_at") or ""), reverse=True)


def bound_protagonist_id(save_id, protagonists_dir):
    return next((item["protagonist_id"] for item in list_protagonists(protagonists_dir=protagonists_dir)
                 if save_id in item["save_ids"]), None)


def _replace_archive_row(record: dict, field: str, raw: dict, *, delete: bool = False) -> list:
    if not isinstance(raw, dict):
        raise ValueError("请提供一条可编辑的记录。")
    rows = record.get(field) or []
    row_id = _clean_str(raw.get("id"))
    if row_id and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,140}", row_id):
        raise ValueError("记录编号无效。")
    index = next((i for i, row in enumerate(rows) if isinstance(row, dict) and row.get("id") == row_id), None) if row_id else None
    if delete:
        if index is None:
            raise ValueError("这条记录已经不存在。")
        return rows[:index] + rows[index + 1:]
    previous = rows[index] if index is not None else {}
    row = {**previous, **raw}
    if field == "rumor_pool":
        row.update({key: _clean_str(row.get(key)) for key in ("title", "summary", "tone_or_region", "trigger_hint")})
        row["hooks"] = _clean_str_list(row.get("hooks"))
        row["state"] = _clean_str(row.get("state"), "idea")
        row["visibility"] = _clean_str(row.get("visibility"), "public")
        if not row["title"] or row["state"] not in RUMOR_STATES or row["visibility"] not in VALID_VISIBILITIES:
            raise ValueError("请填写风闻标题，并选择有效的阶段和知情范围。")
    elif field == "decision_ledger":
        row.update({key: _clean_str(row.get(key)) for key in ("topic", "decision", "rationale")})
        row["status"] = decision_status(row.get("status")) or "pending"
        row["source"] = _clean_str(row.get("source")) or "手动记录"
        if not row["topic"] or row["status"] not in DECISION_STATUSES:
            raise ValueError("请填写决策主题并选择有效状态。")
        if row["status"] == "confirmed" and not row["decision"]:
            raise ValueError("请先填写要生效的决议。")
    else:
        from .growth_legacy import merge_growth_plan, _growth_baseline

        row["title"] = _clean_str(row.get("title"))
        if not row["title"]:
            raise ValueError("请填写构筑规划标题。")
        selected = _clean_str(row.get("save_id"))
        if previous and selected != _clean_str(previous.get("save_id")):
            raise ValueError("这份规划属于另一个存档。")
        if previous:
            baseline = previous["plan"]
        else:
            selected, baseline = _growth_baseline(record, {}, selected)
        row["save_id"] = selected
        row["plan"] = merge_growth_plan(baseline, raw.get("plan", {}))
        row["plan"]["name"] = row["title"]
    row["id"] = row_id or _new_id({"rumor_pool": "rumor", "decision_ledger": "decision", "build_plans": "plan"}[field])
    row["updated_at"] = previous.get("updated_at")
    if index is not None and row == previous:
        return rows
    row["updated_at"] = _now_iso()
    if index is None:
        return [*rows, row]
    return [*rows[:index], row, *rows[index + 1:]]


def _extended_update_patch(record: dict, patch: dict) -> dict:
    updated = dict(patch)
    for prefix, field in (("rumor", "rumor_pool"), ("decision", "decision_ledger"), ("plan", "build_plans")):
        upsert_key, delete_key = f"{prefix}_upsert", f"{prefix}_delete"
        if upsert_key not in updated and delete_key not in updated:
            continue
        if field in updated or (upsert_key in updated and delete_key in updated):
            raise ValueError("同一份清单请一次只修改一条记录。")
        deleting = delete_key in updated
        raw = {"id": updated.pop(delete_key)} if deleting else updated.pop(upsert_key)
        updated[field] = _replace_archive_row(record, field, raw, delete=deleting)
    return updated


def _archive_action_result(record: dict, **extra) -> dict:
    return {"record": record, "protagonist": record, "protagonistId": record["protagonist_id"],
            "revision": record["revision"], **extra}


def update_protagonist(
    protagonist_id: str,
    patch: dict[str, Any],
    *,
    reason: str = "更新主控档案",
    expected_revision: int | None = None,
    operation_id: str | None = None,
    operation_digest: str | None = None,
    operation_context: dict | None = None,
    row_receipt: dict | None = None,
    amend: bool = False,
    protagonists_dir: Path | None = None,
) -> dict[str, Any]:
    """局部深度合并更新主控档案；仅实质变更时追加版本快照与递增 version_label（amend=True 时原地更新当前激活版本）。"""
    if not isinstance(patch, dict):
        raise ValueError("更新内容必须为 JSON 对象。")
    root = protagonists_dir or PROTAGONISTS_DIR
    op_id = _validate_operation_id(operation_id)
    digest_payload: dict[str, Any] = {"protagonist_id": protagonist_id, "patch": patch, "reason": reason}
    if amend:
        digest_payload["amend"] = True
    digest = operation_digest or _digest_payload("update", digest_payload)
    fp = assert_writable_path(_protagonist_path(protagonist_id, root))

    with _dossier_write_lock(root):
        disk = filesystem_path(fp)
        if not disk.exists():
            raise FileNotFoundError(f"未找到主控档案: {protagonist_id}")
        current = json.loads(disk.read_text(encoding="utf-8"))
        replayed = _check_replay(current, op_id, digest)
        if replayed is not None:
            if row_receipt is not None:
                row_receipt.update(current["_operations"][op_id].get("context", {}).get("row_receipt", {}))
            return replayed
        if expected_revision is not None and current.get("revision", 0) != expected_revision:
            raise DossierConflict(
                f"主控档案已在其他窗口更新（当前修订号 {current.get('revision', 0)}，预期 {expected_revision}），请先刷新。"
            )

        _upgrade_bound_save(current)
        _normalize_protagonist_versions(current)
        before_snap = _core_snapshot(current)
        updated = normalize_protagonist_payload(_extended_update_patch(current, patch), existing=current)
        updated["active_version_id"] = current.get("active_version_id")
        _normalize_protagonist_versions(updated)
        after_snap = _core_snapshot(updated)
        substantive_change = after_snap != before_snap

        updated["updated_at"] = _now_iso()
        updated["revision"] = _clean_int(current.get("revision"), 0, minimum=0) + 1
        if substantive_change:
            if amend and updated.get("versions"):
                active_vid = _normalize_protagonist_versions(updated)
                versions_list = updated["versions"]
                target_ver = next(
                    (v for v in versions_list if isinstance(v, dict) and v.get("version_id") == active_vid),
                    versions_list[-1] if versions_list else None,
                )
                if isinstance(target_ver, dict):
                    target_ver["snapshot"] = after_snap
                    target_ver["created_at"] = _now_iso()
                    if isinstance(reason, str) and reason.strip() and reason.strip() != "更新主控档案":
                        target_ver["reason"] = _clean_str(reason, target_ver.get("reason") or "更新主控档案")
                    elif not target_ver.get("reason"):
                        target_ver["reason"] = _clean_str(reason, "更新主控档案")
                else:
                    _append_version(updated, reason, initial=False)
            else:
                _append_version(updated, reason, initial=False)
        if row_receipt is not None:
            for kind, field in (("rumor", "rumor_pool"), ("decision", "decision_ledger")):
                if kind + "_upsert" in patch:
                    item = patch[kind + "_upsert"]
                    row_receipt[kind + "Id"] = _clean_str(item.get("id")) or updated[field][-1]["id"]
            operation_context = {**(operation_context or {}), "row_receipt": row_receipt}
        _record_operation(updated, op_id, digest, operation_context)
        _atomic_write(fp, json.dumps(updated, ensure_ascii=False, indent=2).encode("utf-8"))

    return _public_protagonist(updated, include_internal=False)


def rollback_protagonist(
    protagonist_id: str,
    version_id: str,
    *,
    expected_revision: int | None = None,
    operation_id: str | None = None,
    protagonists_dir: Path | None = None,
) -> dict[str, Any]:
    """将主控档案当前生效指针切回指定历史版本并同步工作副本（零假版本号，保留后续枝梢随时可切回）。"""
    vid = _clean_str(version_id)
    if not vid:
        raise ValueError("请指定要切回的 version_id。")
    root = protagonists_dir or PROTAGONISTS_DIR
    op_id = _validate_operation_id(operation_id)
    digest = _digest_payload("rollback", {"protagonist_id": protagonist_id, "version_id": vid})
    fp = assert_writable_path(_protagonist_path(protagonist_id, root))

    with _dossier_write_lock(root):
        disk = filesystem_path(fp)
        if not disk.exists():
            raise FileNotFoundError(f"未找到主控档案: {protagonist_id}")
        current = json.loads(disk.read_text(encoding="utf-8"))
        _normalize_protagonist_versions(current)
        replayed = _check_replay(current, op_id, digest)
        if replayed is not None:
            return replayed
        if expected_revision is not None and current.get("revision", 0) != expected_revision:
            raise DossierConflict(
                f"主控档案当前修订号为 {current.get('revision', 0)}，预期 {expected_revision}，请先刷新后再切回。"
            )

        target_ver = next((v for v in (current.get("versions") or []) if isinstance(v, dict) and v.get("version_id") == vid), None)
        if target_ver is None or not isinstance(target_ver.get("snapshot"), dict):
            raise FileNotFoundError(f"未找到历史版本记录: {vid}")

        snapshot = deepcopy(target_ver["snapshot"])
        snapshot.setdefault("causal_ignored", [])
        _upgrade_bound_save(snapshot)
        # A prior version can rewind the protagonist's authored material.
        # Its independently editable descendants still exist and keep their links.
        known_children = {row.get("dossier_id") for row in (snapshot.get("legacy_snapshots") or [])
                          if isinstance(row, dict) and row.get("dossier_id")}
        descendants = [deepcopy(row) for row in (current.get("legacy_snapshots") or [])
                       if isinstance(row, dict) and row.get("dossier_id") and row["dossier_id"] not in known_children]
        if descendants:
            snapshot["legacy_snapshots"] = [*(snapshot.get("legacy_snapshots") or []), *descendants]
        restored = normalize_protagonist_payload(snapshot, existing=current)
        restored["versions"] = deepcopy(current.get("versions") or [])
        restored["active_version_id"] = vid
        target_label = _clean_str(target_ver.get("version_label")) or _clean_str(current.get("version_label"), "v1.0")
        restored["version_label"] = target_label
        _normalize_protagonist_versions(restored)
        restored["updated_at"] = _now_iso()
        restored["revision"] = _clean_int(current.get("revision"), 0, minimum=0) + 1
        _record_operation(restored, op_id, digest)
        _atomic_write(fp, json.dumps(restored, ensure_ascii=False, indent=2).encode("utf-8"))

    return _public_protagonist(restored, include_internal=False)


def get_protagonist_version_snapshot(
    protagonist_id: str,
    version_id: str,
    *,
    protagonists_dir: Path | None = None,
) -> dict[str, Any]:
    """只读读取主控档案指定历史版本的完整快照，供版本弹窗原地只读预览。"""
    vid = _clean_str(version_id)
    if not vid:
        raise ValueError("请指定要查看的 versionId。")
    record = load_protagonist(protagonist_id, protagonists_dir=protagonists_dir, include_internal=False)
    versions = record.get("versions") or []
    active_vid = _normalize_protagonist_versions(record)
    target = next((v for v in versions if isinstance(v, dict) and v.get("version_id") == vid), None)
    if target is None:
        raise FileNotFoundError(f"未找到历史版本记录: {vid}")
    snapshot = deepcopy(target.get("snapshot") if isinstance(target.get("snapshot"), dict) else {})
    return {
        "protagonistId": record["protagonist_id"],
        "versionId": target["version_id"],
        "activeVersionId": active_vid,
        "version": {
            "version_id": target["version_id"],
            "version_label": _clean_str(target.get("version_label"), "v1.0"),
            "parent_version_id": target.get("parent_version_id"),
            "created_at": _clean_str(target.get("created_at")),
            "reason": _clean_str(target.get("reason")),
            "is_active": target["version_id"] == active_vid,
        },
        "snapshot": snapshot,
    }


def delete_protagonist_version(protagonist_id, version_id, *, expected_revision=None, protagonists_dir=None):
    root = protagonists_dir or PROTAGONISTS_DIR
    path = assert_writable_path(_protagonist_path(protagonist_id, root))
    with _dossier_write_lock(root):
        record = load_protagonist(protagonist_id, expected_revision=expected_revision,
                                  protagonists_dir=root, include_internal=True)
        versions = record.get("versions") or []
        active_vid = _normalize_protagonist_versions(record)
        version = next((item for item in versions if isinstance(item, dict) and item.get("version_id") == version_id), None)
        if not version:
            raise ValueError("这份历史留档已经不存在。")
        if len(versions) <= 1 or version.get("version_id") == active_vid:
            raise ValueError("当前生效版本或唯一留档需要保留。")
        removed_parent = version.get("parent_version_id")
        for item in versions:
            if isinstance(item, dict) and item.get("parent_version_id") == version_id:
                item["parent_version_id"] = removed_parent
        versions.remove(version)
        _normalize_protagonist_versions(record)
        record["revision"] += 1
        record["updated_at"] = _now_iso()
        _atomic_write(path, json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"))
    return _public_protagonist(record)


def delete_protagonist(
    protagonist_id: str,
    *,
    expected_revision: int | None = None,
    protagonists_dir: Path | None = None,
) -> Path:
    """删除主控档案（支持乐观锁校验）。"""
    root = protagonists_dir or PROTAGONISTS_DIR
    fp = assert_writable_path(_protagonist_path(protagonist_id, root))
    with _dossier_write_lock(root):
        disk = filesystem_path(fp)
        if not disk.exists():
            raise FileNotFoundError(f"未找到主控档案: {protagonist_id}")
        current = json.loads(disk.read_text(encoding="utf-8"))
        if expected_revision is not None and current.get("revision", 0) != expected_revision:
            raise DossierConflict(
                f"主控档案当前修订号为 {current.get('revision', 0)}，预期 {expected_revision}，请先刷新后再删除。"
            )
        disk.unlink()
    return fp


def _detect_image_extension(filename: str, raw_bytes: bytes) -> str:
    if not raw_bytes or len(raw_bytes) > _MAX_IMAGE_BYTES:
        raise ValueError("立绘图片大小须在 1 字节至 8MB 之间。")
    ext = Path(filename or "").suffix.lower()
    if ext not in VALID_IMAGE_EXTS:
        raise ValueError(f"不支持的图片格式「{ext or '未知'}」，仅允许 {', '.join(sorted(VALID_IMAGE_EXTS))}。")
    # 校验常见图片魔数，阻止伪造非图片文件
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg" if ext == ".jpg" else ".jpeg"
    if raw_bytes.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if raw_bytes.startswith(b"RIFF") and raw_bytes[8:12] == b"WEBP":
        return ".webp"
    raise ValueError("文件内容不是有效的 PNG/JPEG/GIF/WebP 图片。")


def resolve_protagonist_asset_path(
    protagonist_id: str,
    filename: str,
    *,
    protagonists_dir: Path | None = None,
) -> Path:
    """严格解析主控立绘资产路径，阻断任何路径穿越与非法后缀。"""
    pid = _clean_str(protagonist_id)
    if not _PROTAGONIST_ID_RE.fullmatch(pid):
        raise ValueError("无效的主控档案 ID。")
    fname = _clean_str(filename)
    if not fname or "/" in fname or "\\" in fname or ".." in fname or not _ASSET_FILENAME_RE.fullmatch(fname):
        raise ValueError("无效的立绘文件名。")
    root = protagonists_dir or PROTAGONISTS_DIR
    expected_dir = resolve_local_path(root / "assets" / pid)
    candidate = resolve_local_path(expected_dir / fname)
    if candidate.parent != expected_dir:
        raise ValueError("立绘路径越界，已拒绝访问。")
    return candidate


def save_protagonist_portrait_asset(
    protagonist_id: str,
    filename: str,
    raw_bytes: bytes,
    *,
    title: str = "",
    protagonists_dir: Path | None = None,
    expected_revision: int | None = None,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """原子保存主控自定义立绘原图并登记至档案画廊。"""
    root = protagonists_dir or PROTAGONISTS_DIR
    op_id = _validate_operation_id(operation_id)
    ext = _detect_image_extension(filename, raw_bytes)
    img_sha = sha256_bytes(raw_bytes)
    stored_name = f"{img_sha[:24]}{ext}"
    target_path = assert_writable_path(resolve_protagonist_asset_path(protagonist_id, stored_name, protagonists_dir=root))
    asset_url = f"/api/studio/protagonist/asset?id={quote(protagonist_id, safe='')}&file={quote(stored_name, safe='')}"

    digest = _digest_payload(
        "portrait_asset",
        {"protagonist_id": protagonist_id, "sha256": img_sha, "ext": ext, "title": title},
    )
    fp = assert_writable_path(_protagonist_path(protagonist_id, root))

    with _dossier_write_lock(root):
        disk = filesystem_path(fp)
        if not disk.exists():
            raise FileNotFoundError(f"未找到主控档案: {protagonist_id}")
        current = json.loads(disk.read_text(encoding="utf-8"))
        replayed = _check_replay(current, op_id, digest)
        if replayed is not None:
            return {
                "protagonist": replayed,
                "asset": {"filename": stored_name, "local_file": stored_name, "url": asset_url, "sha256": img_sha},
            }
        if expected_revision is not None and current.get("revision", 0) != expected_revision:
            raise DossierConflict(
                f"主控档案当前修订号为 {current.get('revision', 0)}，预期 {expected_revision}，请先刷新后再上传立绘。"
            )

        # 先原子写入图片文件，再发布引用它的主控档案
        disk_img = filesystem_path(target_path)
        if not disk_img.is_file() or disk_img.read_bytes() != raw_bytes:
            _atomic_write(target_path, raw_bytes)

        portrait = _normalize_portrait(current.get("portrait"))
        gallery = list(portrait["gallery"])
        existing_idx = next(
            (i for i, row in enumerate(gallery) if (row.get("local_file") or row.get("filename")) == stored_name),
            None,
        )
        entry = {
            "filename": stored_name,
            "local_file": stored_name,
            "title": _clean_str(title) or Path(filename).stem or "自定义立绘",
            "url": asset_url,
            "sha256": img_sha,
            "added_at": _now_iso(),
        }
        if existing_idx is not None:
            gallery[existing_idx] = entry
            active_idx = existing_idx
        else:
            gallery.append(entry)
            active_idx = len(gallery) - 1

        _normalize_protagonist_versions(current)
        updated = normalize_protagonist_payload(
            {"portrait": {"mode": "custom", "active_index": active_idx, "gallery": gallery}},
            existing=current,
        )
        updated["active_version_id"] = current.get("active_version_id")
        _normalize_protagonist_versions(updated)
        updated["updated_at"] = _now_iso()
        updated["revision"] = _clean_int(current.get("revision"), 0, minimum=0) + 1
        _append_version(updated, f"上传自定义立绘：{entry['title']}", initial=False)
        _record_operation(updated, op_id, digest)
        _atomic_write(fp, json.dumps(updated, ensure_ascii=False, indent=2).encode("utf-8"))

    return {
        "protagonist": _public_protagonist(updated, include_internal=False),
        "asset": entry,
    }
