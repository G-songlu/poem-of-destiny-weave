"""Expansion draft persistence, revision snapshots, version diff/rollback, dossier links and folder listings."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import difflib
import json
from pathlib import Path
import re
from typing import Any, Callable
from uuid import uuid4

from src.core.safety import assert_writable_path, sha256_text
from src.domain.asset_index import expansion_files, read_json
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock, load_dossier
from src.domain.dossier.dossier_workflow import _catalog_kind, _direction
from src.domain.dossier.dossier_worldbook import _dossier_entry, _uid
from src.domain.expansion.installed_catalog import is_entry_disabled
from src.domain.expansion.worldbook_entries import _deterministic_uid, _validate_uid

MAX_HISTORY_VERSIONS = 30
_HISTORY_DIR_NAME = "_history"
_META_FIELDS = ("type", "summary", "region_name", "disable_targets", "replace_targets")
_LINK_META_KEYS = (
    "linkMode",
    "linkedDossierId",
    "linkedBranchId",
    "linkedRevision",
    "sourceSha",
    "linkedKind",
    "linkedTitle",
)
_SYNC_COPY_FIELDS = (
    "comment",
    "content",
    "key",
    "keysecondary",
    "constant",
    "selective",
    "selectiveLogic",
    "position",
    "depth",
    "order",
    "role",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _draft_path(folder: Path, draft_id: Any) -> Path:
    if not isinstance(draft_id, str) or not re.fullmatch(r"[0-9a-f]{32}", draft_id):
        raise ValueError("草案编号无效。")
    path = folder / f"{draft_id}.json"
    if path.resolve().parent != folder or folder.is_symlink():
        raise ValueError("草案位置无效。")
    return path


def _history_path(folder: Path, draft_id: str) -> Path:
    _draft_path(folder, draft_id)
    hist_dir = folder / _HISTORY_DIR_NAME
    if hist_dir.is_symlink():
        raise ValueError("草案历史目录无效。")
    path = hist_dir / f"{draft_id}.json"
    if path.resolve().parent != hist_dir.resolve():
        raise ValueError("草案历史位置无效。")
    return path


def _read_draft(folder: Path, draft_id: Any) -> dict[str, Any]:
    path = _draft_path(folder, draft_id)
    draft = read_json(path, encoding="utf-8")
    draft.update(id=draft_id, name=str(draft.get("name") or "").strip() or "未命名草案")
    draft.setdefault("revision", 0)
    raw_active = draft.get("active_revision")
    if type(raw_active) is not int or raw_active < 0:
        raw_active = draft.get("activeRevision")
    active_rev = raw_active if (type(raw_active) is int and raw_active >= 0) else int(draft["revision"])
    draft["active_revision"] = active_rev
    draft["activeRevision"] = active_rev
    draft.setdefault("entries", [])
    draft.setdefault("groups", [])
    draft.setdefault("entryGroups", {})
    for key in _META_FIELDS:
        draft.setdefault(key, "")
    if not draft.get("updatedAt"):
        try:
            mtime = path.stat().st_mtime
            draft["updatedAt"] = datetime.fromtimestamp(mtime, tz=timezone.utc).replace(microsecond=0).isoformat()
        except OSError:
            draft["updatedAt"] = ""
    draft.setdefault("healthSummary", None)
    draft.setdefault("lastChangeSummary", None)
    return draft


def _normalize_entry_link_fields(row: Any) -> Any:
    """规范化条目挂载模式：将 `copy` 转为 `independent` 并清理残留引用绑定，防止导出被源档案覆盖。"""
    if not isinstance(row, dict):
        return row
    item = deepcopy(row)
    link_mode = item.get("linkMode")
    if link_mode in ("copy", "independent"):
        item["linkMode"] = "independent"
        for meta_key in _LINK_META_KEYS:
            if meta_key != "linkMode":
                item.pop(meta_key, None)
    elif link_mode is None and not item.get("linkedDossierId"):
        for meta_key in _LINK_META_KEYS:
            if item.get(meta_key) is None:
                item.pop(meta_key, None)
    return item


def _valid_draft_entry(row: Any) -> bool:
    if not isinstance(row, dict) or type(row.get("uid")) is not int:
        return False
    if not isinstance(row.get("comment"), str) or not isinstance(row.get("content", ""), str):
        return False
    if not all(
        isinstance(keys, list) and all(isinstance(key, str) for key in keys)
        for keys in (row.get("key", []), row.get("keysecondary", []))
    ):
        return False
    link_mode = row.get("linkMode")
    if link_mode is not None and link_mode not in ("independent", "copy", "reference"):
        return False
    return True


def _entry_title(entry: dict[str, Any]) -> str:
    return str(entry.get("comment") or entry.get("name") or f"条目 #{entry.get('uid', '')}").strip()


def _entry_snapshot_sig(entry: dict[str, Any]) -> str:
    return json.dumps(entry, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _compute_entry_changes(
    prev_entries: list[dict[str, Any]],
    new_entries: list[dict[str, Any]],
) -> tuple[list[int], list[int], list[int], list[dict[str, Any]]]:
    prev_by_uid = {int(row["uid"]): row for row in prev_entries if isinstance(row, dict) and type(row.get("uid")) is int}
    new_by_uid = {int(row["uid"]): row for row in new_entries if isinstance(row, dict) and type(row.get("uid")) is int}

    added_uids: list[int] = []
    removed_uids: list[int] = []
    changed_uids: list[int] = []
    items: list[dict[str, Any]] = []

    for row in new_entries:
        uid = int(row["uid"])
        if uid not in prev_by_uid:
            added_uids.append(uid)
            changed_uids.append(uid)
            items.append(
                {
                    "uid": uid,
                    "title": _entry_title(row),
                    "kind": "added",
                    "beforeContent": "",
                    "afterContent": str(row.get("content") or ""),
                }
            )
        else:
            old = prev_by_uid[uid]
            if _entry_snapshot_sig(old) != _entry_snapshot_sig(row):
                changed_uids.append(uid)
                items.append(
                    {
                        "uid": uid,
                        "title": _entry_title(row),
                        "kind": "modified",
                        "beforeContent": str(old.get("content") or ""),
                        "afterContent": str(row.get("content") or ""),
                    }
                )

    for row in prev_entries:
        uid = int(row["uid"])
        if uid not in new_by_uid:
            removed_uids.append(uid)
            changed_uids.append(uid)
            items.append(
                {
                    "uid": uid,
                    "title": _entry_title(row),
                    "kind": "removed",
                    "beforeContent": str(row.get("content") or ""),
                    "afterContent": "",
                }
            )

    return changed_uids, added_uids, removed_uids, items


def _auto_change_summary(
    *,
    previous: dict[str, Any] | None,
    new_draft: dict[str, Any],
    added_uids: list[int],
    removed_uids: list[int],
    changed_uids: list[int],
    custom_summary: str | None = None,
) -> str:
    if isinstance(custom_summary, str) and custom_summary.strip():
        return custom_summary.strip()
    if previous is None:
        return f"新建扩展包（{len(new_draft.get('entries') or [])} 条条目）"
    modified_count = len(changed_uids) - len(added_uids) - len(removed_uids)
    parts: list[str] = []
    if added_uids:
        parts.append(f"新增 {len(added_uids)} 条")
    if modified_count > 0:
        parts.append(f"修改 {modified_count} 条")
    if removed_uids:
        parts.append(f"删除 {len(removed_uids)} 条")
    if not parts:
        meta_changed = any(
            previous.get(k) != new_draft.get(k)
            for k in ("name", *_META_FIELDS, "groups", "entryGroups")
        )
        return "更新扩展包概览或分组" if meta_changed else "保存扩展包"
    return "、".join(parts)


def _make_snapshot(
    draft: dict[str, Any],
    *,
    saved_at: str,
    summary: str,
    changed_uids: list[int],
    added_uids: list[int],
    removed_uids: list[int],
    parent_revision: int | None = None,
) -> dict[str, Any]:
    return {
        "revision": int(draft["revision"]),
        "parent_revision": parent_revision if (type(parent_revision) is int and parent_revision >= 1) else None,
        "savedAt": saved_at,
        "summary": summary,
        "entryCount": len(draft.get("entries") or []),
        "changedUids": list(changed_uids),
        "addedUids": list(added_uids),
        "removedUids": list(removed_uids),
        "meta": {
            "name": draft["name"],
            **{key: draft.get(key, "") for key in _META_FIELDS},
            "groups": list(draft.get("groups") or []),
            "entryGroups": dict(draft.get("entryGroups") or {}),
        },
        "entries": deepcopy(draft.get("entries") or []),
    }


def _normalize_history_lineage(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """向下兼容旧线性历史快照：为缺失 parent_revision 的记录平滑推导父修订号。"""
    ordered = sorted(
        [row for row in history if isinstance(row, dict) and type(row.get("revision")) is int],
        key=lambda row: int(row.get("revision") or 0),
    )
    normalized: list[dict[str, Any]] = []
    for idx, row in enumerate(ordered):
        snap = dict(row)
        rev = int(snap["revision"])
        if "parent_revision" in snap:
            raw_parent = snap.get("parent_revision")
            parent_rev = raw_parent if (type(raw_parent) is int and raw_parent >= 1 and raw_parent != rev) else None
        elif "parentRevision" in snap:
            raw_parent = snap.get("parentRevision")
            parent_rev = raw_parent if (type(raw_parent) is int and raw_parent >= 1 and raw_parent != rev) else None
        else:
            if idx > 0:
                parent_rev = int(ordered[idx - 1]["revision"])
            elif rev > 1:
                parent_rev = rev - 1
            else:
                parent_rev = None
        snap["parent_revision"] = parent_rev
        normalized.append(snap)
    return normalized


def _effective_active_revision(draft: dict[str, Any], history: list[dict[str, Any]] | None = None) -> int:
    revs = {int(snap["revision"]) for snap in (history or []) if isinstance(snap, dict) and type(snap.get("revision")) is int}
    for key in ("active_revision", "activeRevision", "revision"):
        val = draft.get(key)
        if type(val) is int and val >= 1:
            if not revs or val in revs:
                return val
    if revs:
        return max(revs)
    raw = draft.get("revision")
    return raw if (type(raw) is int and raw >= 0) else 0


def _snapshot_brief(snap: dict[str, Any], *, current_revision: int) -> dict[str, Any]:
    rev = int(snap.get("revision") or 0)
    parent_rev = snap.get("parent_revision")
    if type(parent_rev) is not int or parent_rev < 1:
        parent_rev = None
    return {
        "revision": rev,
        "parentRevision": parent_rev,
        "parent_revision": parent_rev,
        "savedAt": str(snap.get("savedAt") or ""),
        "summary": str(snap.get("summary") or ""),
        "entryCount": int(snap.get("entryCount") or len(snap.get("entries") or [])),
        "changedUids": list(snap.get("changedUids") or []),
        "addedUids": list(snap.get("addedUids") or []),
        "removedUids": list(snap.get("removedUids") or []),
        "isCurrent": rev == current_revision,
        "isActive": rev == current_revision,
    }


def _read_history_records(folder: Path, draft_id: str) -> list[dict[str, Any]]:
    path = _history_path(folder, draft_id)
    if not path.is_file():
        return []
    try:
        data = read_json(path, encoding="utf-8")
    except (OSError, ValueError):
        return []
    versions = data.get("versions") if isinstance(data, dict) else None
    if not isinstance(versions, list):
        return []
    return [row for row in versions if isinstance(row, dict) and isinstance(row.get("revision"), int)]


def _write_history_records(folder: Path, draft_id: str, versions: list[dict[str, Any]]) -> None:
    hist_path = _history_path(folder, draft_id)
    trimmed = versions[-MAX_HISTORY_VERSIONS:]
    payload = {
        "draftId": draft_id,
        "maxVersions": MAX_HISTORY_VERSIONS,
        "versions": trimmed,
    }
    _atomic_write(
        assert_writable_path(hist_path),
        json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"),
    )


def _save_draft(
    folder: Path,
    body: dict[str, Any],
    *,
    change_summary: str | None = None,
    health_evaluator: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    health_summary: dict[str, Any] | None = None,
    amend: bool = False,
) -> dict[str, Any]:
    name = body.get("name")
    raw_entries, groups, mapping = body.get("entries", []), body.get("groups", []), body.get("entryGroups", {})
    if not isinstance(name, str) or not name.strip():
        raise ValueError("请填写扩展包名称。")
    if not isinstance(groups, list) or not all(isinstance(g, str) and g.strip() for g in groups):
        raise ValueError("请填写分组名称。")
    if not isinstance(raw_entries, list):
        raise ValueError("请核对条目的编号、标题、触发词和正文。")
    entries = [_normalize_entry_link_fields(row) for row in raw_entries]
    if not all(_valid_draft_entry(row) for row in entries):
        raise ValueError("请核对条目的编号、标题、触发词和正文。")
    uids = {str(r["uid"]) for r in entries}
    if (
        len(uids) != len(entries)
        or not isinstance(mapping, dict)
        or not all(k in uids and v in groups for k, v in mapping.items())
    ):
        raise ValueError("请核对目录中的重复编号与条目分组。")
    draft_id = body.get("id")
    if folder.resolve() != folder:
        raise ValueError("草案目录无效。")

    with _dossier_write_lock(assert_writable_path(folder)):
        previous: dict[str, Any] | None = None
        history: list[dict[str, Any]] = []
        revision = 1
        parent_revision: int | None = None
        amended_idx: int | None = None
        amended_parent_snap: dict[str, Any] | None = None
        if draft_id is not None:
            previous = _read_draft(folder, draft_id)
            history = _normalize_history_lineage(_read_history_records(folder, draft_id))
            prev_rev = int(previous["revision"])
            prev_active = _effective_active_revision(previous, history)
            if body.get("revision") not in {prev_rev, prev_active}:
                raise ValueError("这份草案已有更新，请重新打开，或另存为新草案。")
            if amend:
                target_idx = next(
                    (idx for idx, s in enumerate(history) if int(s.get("revision") or 0) == prev_active),
                    None,
                )
                if target_idx is not None:
                    amended_idx = target_idx
                    target_snap = history[target_idx]
                    revision = int(target_snap["revision"])
                    raw_p = target_snap.get("parent_revision")
                    parent_revision = raw_p if (type(raw_p) is int and raw_p >= 1) else None
                    if parent_revision is not None:
                        amended_parent_snap = next(
                            (s for s in history if int(s.get("revision") or 0) == parent_revision),
                            None,
                        )
            if amended_idx is None:
                max_rev = max([prev_rev, prev_active, *(int(s["revision"]) for s in history)])
                revision = max_rev + 1
                parent_revision = prev_active if prev_active >= 1 else (prev_rev if prev_rev >= 1 else None)
        else:
            draft_id = uuid4().hex

        path = _draft_path(folder, draft_id)
        saved_at = _now_iso()
        draft: dict[str, Any] = {key: body.get(key, "") for key in _META_FIELDS}
        draft.update(
            id=draft_id,
            revision=revision,
            active_revision=revision,
            activeRevision=revision,
            name=name.strip(),
            entries=deepcopy(entries),
            groups=list(dict.fromkeys(groups)),
            entryGroups=dict(mapping),
            updatedAt=saved_at,
        )

        if amended_idx is not None:
            if amended_parent_snap is not None:
                prev_entries = amended_parent_snap.get("entries") or []
                summary_prev = {
                    **(amended_parent_snap.get("meta") if isinstance(amended_parent_snap.get("meta"), dict) else {}),
                    "entries": prev_entries,
                }
            elif parent_revision is None:
                prev_entries = []
                summary_prev = None
            else:
                prev_entries = previous.get("entries") if previous else []
                summary_prev = previous
        else:
            prev_entries = previous.get("entries") if previous else []
            summary_prev = previous

        changed_uids, added_uids, removed_uids, change_items = _compute_entry_changes(prev_entries, draft["entries"])
        summary_text = _auto_change_summary(
            previous=summary_prev,
            new_draft=draft,
            added_uids=added_uids,
            removed_uids=removed_uids,
            changed_uids=changed_uids,
            custom_summary=change_summary,
        )
        draft["lastChangeSummary"] = {
            "revision": revision,
            "previousRevision": int(parent_revision) if parent_revision else 0,
            "parentRevision": parent_revision,
            "savedAt": saved_at,
            "summary": summary_text,
            "changedUids": changed_uids,
            "addedUids": added_uids,
            "removedUids": removed_uids,
            "items": change_items,
        }

        if health_evaluator is not None:
            draft["healthSummary"] = health_evaluator(draft)
        elif health_summary is not None:
            draft["healthSummary"] = health_summary
        else:
            draft["healthSummary"] = body.get("healthSummary")

        # 维护包级轻量版本快照历史（存于 _history/<draft_id>.json，不污染 expansion_files）
        if amended_idx is not None:
            history[amended_idx] = _make_snapshot(
                draft,
                saved_at=saved_at,
                summary=summary_text,
                changed_uids=changed_uids,
                added_uids=added_uids,
                removed_uids=removed_uids,
                parent_revision=parent_revision,
            )
        else:
            if previous is not None and not history:
                prev_base_rev = int(previous["revision"])
                history.append(
                    _make_snapshot(
                        previous,
                        saved_at=str(previous.get("updatedAt") or saved_at),
                        summary="基线版本",
                        changed_uids=[],
                        added_uids=[],
                        removed_uids=[],
                        parent_revision=(prev_base_rev - 1) if prev_base_rev > 1 else None,
                    )
                )
            history = [snap for snap in history if snap.get("revision") != revision]
            history.append(
                _make_snapshot(
                    draft,
                    saved_at=saved_at,
                    summary=summary_text,
                    changed_uids=changed_uids,
                    added_uids=added_uids,
                    removed_uids=removed_uids,
                    parent_revision=parent_revision,
                )
            )
        _write_history_records(folder, draft_id, history)

        _atomic_write(
            assert_writable_path(path),
            json.dumps(draft, ensure_ascii=False, allow_nan=False).encode("utf-8"),
        )
        return draft


def _list_drafts(
    folder: Path,
    *,
    health_fallback: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    drafts = []
    for path in sorted(expansion_files(folder), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        row = _read_draft(folder, path.stem)
        entries = row.get("entries") or []
        constant_count = sum(1 for e in entries if isinstance(e, dict) and not is_entry_disabled(e) and bool(e.get("constant")))
        keyword_count = sum(1 for e in entries if isinstance(e, dict) and not is_entry_disabled(e) and not bool(e.get("constant")))
        disabled_count = sum(1 for e in entries if isinstance(e, dict) and is_entry_disabled(e))
        linked_count = sum(
            1
            for e in entries
            if isinstance(e, dict) and e.get("linkMode") == "reference" and bool(e.get("linkedDossierId"))
        )
        health = row.get("healthSummary")
        if health is None and health_fallback is not None:
            health = health_fallback(row)
        drafts.append(
            {
                "id": row["id"],
                "name": row["name"],
                "revision": row["revision"],
                "activeRevision": row["active_revision"],
                "active_revision": row["active_revision"],
                "type": row.get("type") or "",
                "summary": row.get("summary") or "",
                "region_name": row.get("region_name") or "",
                "entryCount": len(entries),
                "constantCount": constant_count,
                "keywordCount": keyword_count,
                "disabledCount": disabled_count,
                "linkedCount": linked_count,
                "updatedAt": row.get("updatedAt") or "",
                "healthSummary": health,
                "lastChangeSummary": row.get("lastChangeSummary"),
            }
        )
    return {"drafts": drafts}


def _delete_draft(folder: Path, draft_id: Any, expected_revision: Any = None) -> dict[str, Any]:
    if folder.resolve() != folder or folder.is_symlink():
        raise ValueError("草案目录无效。")
    path = _draft_path(folder, draft_id)
    if path.is_symlink():
        raise ValueError("草案位置无效。")
    with _dossier_write_lock(assert_writable_path(folder)):
        if not path.is_file():
            raise FileNotFoundError("找不到要删除的扩展草案。")
        previous = _read_draft(folder, draft_id)
        if expected_revision is not None:
            if isinstance(expected_revision, bool) or previous["revision"] != expected_revision:
                raise ValueError("这份草案已有更新，请刷新后再删除。")
        safe_path = assert_writable_path(path)
        safe_path.unlink()
        hist_path = _history_path(folder, draft_id)
        if hist_path.is_file() and not hist_path.is_symlink():
            assert_writable_path(hist_path).unlink()
        return {
            "ok": True,
            "deleted": True,
            "id": draft_id,
            "name": previous["name"],
            "revision": previous["revision"],
        }


# ============================================================================
# WO-66 扩展包级版本历史 / 任意两版 Diff / 回滚 / 单条删除 / 引用挂载与同步
# ============================================================================


def _load_snapshots_with_fallback(folder: Path, draft_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    draft = _read_draft(folder, draft_id)
    history = _read_history_records(folder, draft_id)
    cur_rev = int(draft["revision"])
    if not history:
        history = [
            _make_snapshot(
                draft,
                saved_at=str(draft.get("updatedAt") or ""),
                summary="当前版本",
                changed_uids=[],
                added_uids=[],
                removed_uids=[],
                parent_revision=(cur_rev - 1) if cur_rev > 1 else None,
            )
        ]
    elif not any(snap.get("revision") == cur_rev for snap in history):
        prev_max = max((int(s.get("revision") or 0) for s in history), default=0)
        history.append(
            _make_snapshot(
                draft,
                saved_at=str(draft.get("updatedAt") or ""),
                summary="当前版本",
                changed_uids=[],
                added_uids=[],
                removed_uids=[],
                parent_revision=prev_max if prev_max >= 1 and prev_max != cur_rev else None,
            )
        )
    history = _normalize_history_lineage(history)
    active_rev = _effective_active_revision(draft, history)
    draft["active_revision"] = active_rev
    draft["activeRevision"] = active_rev
    return draft, history


def list_draft_versions(folder: Path, draft_id: Any) -> dict[str, Any]:
    """返回扩展包的版本演化节点摘要（最新修订在前，含 active_revision 与 parent_revision）。"""
    draft, history = _load_snapshots_with_fallback(folder, draft_id)
    active_rev = _effective_active_revision(draft, history)
    latest_rev = max((int(snap["revision"]) for snap in history), default=active_rev)
    briefs = [_snapshot_brief(snap, current_revision=active_rev) for snap in reversed(history)]
    return {
        "draftId": draft["id"],
        "name": draft["name"],
        "currentRevision": active_rev,
        "activeRevision": active_rev,
        "active_revision": active_rev,
        "latestRevision": latest_rev,
        "versions": briefs,
    }


def get_draft_version_snapshot(folder: Path, draft_id: Any, revision: int) -> dict[str, Any]:
    """只读读取指定修订号的扩展包完整快照（含分组、条目原文、父修订号与当前生效指针）。"""
    if type(revision) is not int or revision < 1:
        raise ValueError("请指定有效的修订号。")
    draft, history = _load_snapshots_with_fallback(folder, draft_id)
    active_rev = _effective_active_revision(draft, history)
    snap = next((row for row in history if int(row["revision"]) == revision), None)
    if snap is None:
        raise FileNotFoundError(f"找不到修订 #{revision} 的历史快照。")
    meta = snap.get("meta") if isinstance(snap.get("meta"), dict) else {}
    entries = deepcopy(snap.get("entries") or [])
    parent_rev = snap.get("parent_revision")
    if type(parent_rev) is not int or parent_rev < 1:
        parent_rev = None
    reason_text = str(snap.get("summary") or "")
    saved_at = str(snap.get("savedAt") or "")
    return {
        "draftId": draft["id"],
        "id": draft["id"],
        "name": str(meta.get("name") or draft["name"]),
        "revision": revision,
        "parent_revision": parent_rev,
        "parentRevision": parent_rev,
        "active_revision": active_rev,
        "activeRevision": active_rev,
        "isCurrent": revision == active_rev,
        "isActive": revision == active_rev,
        "reason": reason_text,
        "summary": reason_text,
        "updated_at": saved_at,
        "savedAt": saved_at,
        "type": meta.get("type", draft.get("type", "")),
        "region_name": meta.get("region_name", draft.get("region_name", "")),
        "packSummary": meta.get("summary", draft.get("summary", "")),
        "disable_targets": meta.get("disable_targets", ""),
        "replace_targets": meta.get("replace_targets", ""),
        "groups": list(meta.get("groups") if isinstance(meta.get("groups"), list) else []),
        "entryGroups": dict(meta.get("entryGroups") if isinstance(meta.get("entryGroups"), dict) else {}),
        "entries": entries,
        "entryCount": len(entries),
        "changedUids": list(snap.get("changedUids") or []),
        "addedUids": list(snap.get("addedUids") or []),
        "removedUids": list(snap.get("removedUids") or []),
    }


def _build_line_diff(before_text: str, after_text: str) -> tuple[list[dict[str, Any]], str, int, int]:
    before_lines = before_text.splitlines()
    after_lines = after_text.splitlines()
    matcher = difflib.SequenceMatcher(None, before_lines, after_lines)
    rows: list[dict[str, Any]] = []
    added = 0
    removed = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                rows.append(
                    {
                        "type": "context",
                        "beforeLine": i1 + offset + 1,
                        "afterLine": j1 + offset + 1,
                        "text": before_lines[i1 + offset],
                    }
                )
        elif tag in ("delete", "replace"):
            for idx in range(i1, i2):
                removed += 1
                rows.append({"type": "del", "beforeLine": idx + 1, "afterLine": None, "text": before_lines[idx]})
            if tag == "replace":
                for idx in range(j1, j2):
                    added += 1
                    rows.append({"type": "add", "beforeLine": None, "afterLine": idx + 1, "text": after_lines[idx]})
        elif tag == "insert":
            for idx in range(j1, j2):
                added += 1
                rows.append({"type": "add", "beforeLine": None, "afterLine": idx + 1, "text": after_lines[idx]})
    unified = "".join(
        difflib.unified_diff(
            before_text.splitlines(keepends=True),
            after_text.splitlines(keepends=True),
            fromfile="旧修订",
            tofile="新修订",
        )
    )
    return rows, unified, added, removed


def diff_draft_versions(
    folder: Path,
    draft_id: Any,
    *,
    from_revision: int | None = None,
    to_revision: int | None = None,
) -> dict[str, Any]:
    """比较扩展包任意两版快照，返回受影响条目清单与逐条正文行级 Diff。"""
    draft, history = _load_snapshots_with_fallback(folder, draft_id)
    by_rev = {int(snap["revision"]): snap for snap in history}
    revs = sorted(by_rev)

    active_rev = _effective_active_revision(draft, history)
    if to_revision is None:
        target_to = active_rev if active_rev in by_rev else revs[-1]
    else:
        if to_revision not in by_rev:
            raise FileNotFoundError(f"找不到修订 #{to_revision} 的历史快照。")
        target_to = to_revision

    if from_revision is None:
        to_parent = by_rev[target_to].get("parent_revision")
        if type(to_parent) is int and to_parent in by_rev:
            from_snap = by_rev[to_parent]
        else:
            earlier = [r for r in revs if r < target_to]
            from_snap = by_rev[earlier[-1]] if earlier else {
                "revision": 0,
                "savedAt": "",
                "summary": "初始空白",
                "meta": {},
                "entries": [],
            }
    else:
        if from_revision == 0:
            from_snap = {"revision": 0, "savedAt": "", "summary": "初始空白", "meta": {}, "entries": []}
        elif from_revision not in by_rev:
            raise FileNotFoundError(f"找不到修订 #{from_revision} 的历史快照。")
        else:
            from_snap = by_rev[from_revision]

    to_snap = by_rev[target_to]
    from_entries = {int(e["uid"]): e for e in (from_snap.get("entries") or []) if isinstance(e, dict) and type(e.get("uid")) is int}
    to_entries = {int(e["uid"]): e for e in (to_snap.get("entries") or []) if isinstance(e, dict) and type(e.get("uid")) is int}

    ordered_uids = list(dict.fromkeys([*to_entries.keys(), *from_entries.keys()]))
    affected: list[dict[str, Any]] = []
    for uid in ordered_uids:
        old = from_entries.get(uid)
        new = to_entries.get(uid)
        if old is None and new is not None:
            after_content = str(new.get("content") or "")
            line_diff, unified, added_lines, removed_lines = _build_line_diff("", after_content)
            affected.append(
                {
                    "uid": uid,
                    "title": _entry_title(new),
                    "beforeTitle": "",
                    "afterTitle": _entry_title(new),
                    "kind": "added",
                    "fieldChanges": [],
                    "beforeContent": "",
                    "afterContent": after_content,
                    "lineDiff": line_diff,
                    "unifiedDiff": unified,
                    "stats": {"addedLines": added_lines, "removedLines": removed_lines},
                }
            )
        elif old is not None and new is None:
            before_content = str(old.get("content") or "")
            line_diff, unified, added_lines, removed_lines = _build_line_diff(before_content, "")
            affected.append(
                {
                    "uid": uid,
                    "title": _entry_title(old),
                    "beforeTitle": _entry_title(old),
                    "afterTitle": "",
                    "kind": "removed",
                    "fieldChanges": [],
                    "beforeContent": before_content,
                    "afterContent": "",
                    "lineDiff": line_diff,
                    "unifiedDiff": unified,
                    "stats": {"addedLines": added_lines, "removedLines": removed_lines},
                }
            )
        elif old is not None and new is not None and _entry_snapshot_sig(old) != _entry_snapshot_sig(new):
            before_content = str(old.get("content") or "")
            after_content = str(new.get("content") or "")
            line_diff, unified, added_lines, removed_lines = _build_line_diff(before_content, after_content)
            field_changes = [
                key
                for key in sorted((old.keys() | new.keys()) - {"content"})
                if json.dumps(old.get(key), sort_keys=True, ensure_ascii=False)
                != json.dumps(new.get(key), sort_keys=True, ensure_ascii=False)
            ]
            affected.append(
                {
                    "uid": uid,
                    "title": _entry_title(new),
                    "beforeTitle": _entry_title(old),
                    "afterTitle": _entry_title(new),
                    "kind": "modified",
                    "fieldChanges": field_changes,
                    "beforeContent": before_content,
                    "afterContent": after_content,
                    "lineDiff": line_diff,
                    "unifiedDiff": unified,
                    "stats": {"addedLines": added_lines, "removedLines": removed_lines},
                }
            )

    from_meta = from_snap.get("meta") or {}
    to_meta = to_snap.get("meta") or {}
    meta_changes = [
        {"field": key, "before": from_meta.get(key), "after": to_meta.get(key)}
        for key in ("name", *_META_FIELDS, "groups", "entryGroups")
        if from_meta.get(key) != to_meta.get(key)
    ]

    return {
        "draftId": draft["id"],
        "name": draft["name"],
        "fromRevision": int(from_snap["revision"]),
        "toRevision": int(to_snap["revision"]),
        "fromSavedAt": str(from_snap.get("savedAt") or ""),
        "toSavedAt": str(to_snap.get("savedAt") or ""),
        "metaChanges": meta_changes,
        "affectedEntries": affected,
        "summary": {
            "totalAffected": len(affected),
            "added": sum(1 for row in affected if row["kind"] == "added"),
            "modified": sum(1 for row in affected if row["kind"] == "modified"),
            "removed": sum(1 for row in affected if row["kind"] == "removed"),
            "metaChanged": len(meta_changes),
        },
    }


def rollback_draft(
    folder: Path,
    draft_id: Any,
    target_revision: int,
    *,
    expected_revision: int | None = None,
    health_evaluator: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """切换当前生效指针至目标修订并同步工作副本（零假版本号，保留后续历史枝梢随时可切回）。"""
    if type(target_revision) is not int or target_revision < 1:
        raise ValueError("请指定有效的目标修订号。")
    if folder.resolve() != folder:
        raise ValueError("草案目录无效。")

    with _dossier_write_lock(assert_writable_path(folder)):
        draft, history = _load_snapshots_with_fallback(folder, draft_id)
        prev_rev = int(draft["revision"])
        prev_active = _effective_active_revision(draft, history)
        if expected_revision is not None and expected_revision not in {prev_rev, prev_active}:
            raise ValueError("这份草案已有更新，请刷新后再切回。")
        target = next((snap for snap in history if int(snap["revision"]) == target_revision), None)
        if target is None:
            raise FileNotFoundError(f"找不到修订 #{target_revision} 的历史快照。")

        meta = target.get("meta") if isinstance(target.get("meta"), dict) else {}
        saved_at = _now_iso()
        switched: dict[str, Any] = {
            **draft,
            "id": draft["id"],
            "revision": target_revision,
            "active_revision": target_revision,
            "activeRevision": target_revision,
            "name": str(meta.get("name") or draft["name"]).strip() or draft["name"],
            **{key: meta.get(key, draft.get(key, "")) for key in _META_FIELDS},
            "groups": list(meta.get("groups") if isinstance(meta.get("groups"), list) else draft.get("groups", [])),
            "entryGroups": dict(meta.get("entryGroups") if isinstance(meta.get("entryGroups"), dict) else {}),
            "entries": deepcopy(target.get("entries") or []),
            "updatedAt": saved_at,
        }
        switched["lastChangeSummary"] = {
            "revision": target_revision,
            "previousRevision": prev_active,
            "parentRevision": target.get("parent_revision"),
            "savedAt": saved_at,
            "summary": str(target.get("summary") or f"当前生效版本：修订 #{target_revision}"),
            "changedUids": list(target.get("changedUids") or []),
            "addedUids": list(target.get("addedUids") or []),
            "removedUids": list(target.get("removedUids") or []),
            "items": [],
        }
        if health_evaluator is not None:
            switched["healthSummary"] = health_evaluator(switched)

        # 保持既有历史链与枝梢完整不变（绝不新增假版本号），同时落盘规范化后的历史以防旧单文件草稿丢失基线
        _write_history_records(folder, draft["id"], history)
        path = _draft_path(folder, draft["id"])
        _atomic_write(
            assert_writable_path(path),
            json.dumps(switched, ensure_ascii=False, allow_nan=False).encode("utf-8"),
        )
        return {**switched, "rolledBackFrom": target_revision, "switchedFrom": prev_active}


def delete_draft_entry(
    folder: Path,
    draft_id: Any,
    uid: Any,
    *,
    expected_revision: int | None = None,
    health_evaluator: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """按 UID 删除扩展包中的单条条目并记录新修订与历史快照。"""
    parsed_uid = _validate_uid(uid)
    if parsed_uid is None:
        raise ValueError("请提供有效的条目编号。")
    draft = _read_draft(folder, draft_id)
    if expected_revision is not None and expected_revision != draft["revision"]:
        raise ValueError("这份草案已有更新，请重新打开后再删除条目。")
    entries = list(draft.get("entries") or [])
    target = next((row for row in entries if row.get("uid") == parsed_uid), None)
    if target is None:
        raise FileNotFoundError("找不到要删除的条目。")
    remaining = [row for row in entries if row.get("uid") != parsed_uid]
    entry_groups = dict(draft.get("entryGroups") or {})
    entry_groups.pop(str(parsed_uid), None)
    title = _entry_title(target)
    updated_body = {
        **draft,
        "entries": remaining,
        "entryGroups": entry_groups,
    }
    return _save_draft(
        folder,
        updated_body,
        change_summary=f"删除条目「{title}」",
        health_evaluator=health_evaluator,
    )


def _build_entry_from_dossier(service: Any, dossier_id: str, branch_id: str = "main") -> tuple[dict[str, Any], dict[str, Any], str, int, str]:
    dossier = load_dossier(dossier_id, dossiers_dir=service.dossiers.dossiers_dir)
    direction = _direction(dossier, branch_id)
    entry = _dossier_entry(service, dossier, direction)
    if entry is None:
        raise ValueError("这份本地档案还没有可用的正文，请先完善后再收编。")
    kind = _catalog_kind(direction)
    source_rev = int(dossier.get("revision") or 0)
    source_sha = sha256_text(str(entry.get("content") or ""))
    return dossier, entry, kind, source_rev, source_sha


def _allocate_entry_uid(existing_entries: list[dict[str, Any]], preferred_uid: Any, seed: str) -> int:
    used = {int(row["uid"]) for row in existing_entries if isinstance(row, dict) and type(row.get("uid")) is int}
    cand = _validate_uid(preferred_uid)
    if cand is not None and cand not in used:
        return cand
    return _deterministic_uid(seed, used=used)


def link_dossier_to_draft(
    folder: Path,
    draft_id: Any,
    service: Any,
    *,
    dossier_id: str,
    branch_id: str = "main",
    mode: str = "reference",
    group: str | None = None,
    expected_revision: int | None = None,
    health_evaluator: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """将本地角色或事件档案收编进扩展包（支持引用挂载 reference 或独立拷贝 copy）。"""
    if mode not in ("reference", "copy"):
        raise ValueError("收编模式仅支持 reference（引用挂载）或 copy（独立拷贝）。")
    if not isinstance(dossier_id, str) or not dossier_id.strip():
        raise ValueError("请选择要收编的本地角色或事件档案。")
    clean_did = dossier_id.strip()
    clean_branch = str(branch_id or "main").strip() or "main"

    draft = _read_draft(folder, draft_id)
    if expected_revision is not None and expected_revision != draft["revision"]:
        raise ValueError("这份草案已有更新，请刷新后再收编。")

    dossier, source_entry, kind, source_rev, source_sha = _build_entry_from_dossier(service, clean_did, clean_branch)
    entries = deepcopy(draft.get("entries") or [])

    # 若以 reference 模式重复收编同一档案+方向，优先更新原挂载条
    existing_idx = None
    if mode == "reference":
        for idx, row in enumerate(entries):
            if (
                row.get("linkMode") == "reference"
                and row.get("linkedDossierId") == clean_did
                and (row.get("linkedBranchId") or "main") == clean_branch
            ):
                existing_idx = idx
                break

    entry_copy = deepcopy(source_entry)
    for k in _LINK_META_KEYS:
        entry_copy.pop(k, None)

    if existing_idx is not None:
        uid = int(entries[existing_idx]["uid"])
    else:
        uid = _allocate_entry_uid(entries, entry_copy.get("uid"), f"{draft['id']}:{clean_did}:{clean_branch}:{len(entries)}")

    entry_copy["uid"] = _uid(uid)
    if mode == "reference":
        entry_copy.update(
            {
                "linkMode": "reference",
                "linkedDossierId": clean_did,
                "linkedBranchId": clean_branch,
                "linkedRevision": source_rev,
                "sourceSha": source_sha,
                "linkedKind": kind,
                "linkedTitle": dossier["name"],
            }
        )
    else:
        entry_copy["linkMode"] = "independent"

    if existing_idx is not None:
        entries[existing_idx] = entry_copy
    else:
        entries.append(entry_copy)

    groups = list(draft.get("groups") or [])
    entry_groups = dict(draft.get("entryGroups") or {})
    if isinstance(group, str) and group.strip():
        clean_group = group.strip()
        if clean_group not in groups:
            groups.append(clean_group)
        entry_groups[str(entry_copy["uid"])] = clean_group

    mode_label = "引用挂载" if mode == "reference" else "独立拷贝"
    saved = _save_draft(
        folder,
        {**draft, "entries": entries, "groups": groups, "entryGroups": entry_groups},
        change_summary=f"以{mode_label}收编「{dossier['name']}」",
        health_evaluator=health_evaluator,
    )
    return {**saved, "linkedEntryUid": entry_copy["uid"], "linkMode": entry_copy["linkMode"]}


def inspect_linked_entries(draft: dict[str, Any], service: Any) -> list[dict[str, Any]]:
    """检查扩展包内所有引用挂载条目的源稿状态（是否已更新 stale 或源稿缺失）。"""
    rows: list[dict[str, Any]] = []
    if service is None:
        return rows
    for entry in draft.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("linkMode") != "reference" or not entry.get("linkedDossierId"):
            continue
        did = str(entry["linkedDossierId"])
        branch = str(entry.get("linkedBranchId") or "main")
        recorded_rev = entry.get("linkedRevision")
        recorded_sha = str(entry.get("sourceSha") or "")
        uid = entry.get("uid")
        try:
            dossier, latest_entry, kind, cur_rev, cur_sha = _build_entry_from_dossier(service, did, branch)
            stale = (recorded_sha != cur_sha) or (recorded_rev is not None and recorded_rev != cur_rev)
            rows.append(
                {
                    "uid": uid,
                    "entryTitle": _entry_title(entry),
                    "linkMode": "reference",
                    "linkedDossierId": did,
                    "linkedBranchId": branch,
                    "title": dossier["name"],
                    "kind": kind,
                    "linkedRevision": recorded_rev,
                    "currentRevision": cur_rev,
                    "linkedSha": recorded_sha,
                    "currentSha": cur_sha,
                    "missing": False,
                    "stale": bool(stale),
                }
            )
        except (OSError, ValueError, FileNotFoundError, KeyError):
            rows.append(
                {
                    "uid": uid,
                    "entryTitle": _entry_title(entry),
                    "linkMode": "reference",
                    "linkedDossierId": did,
                    "linkedBranchId": branch,
                    "title": str(entry.get("linkedTitle") or _entry_title(entry)),
                    "kind": str(entry.get("linkedKind") or "character"),
                    "linkedRevision": recorded_rev,
                    "currentRevision": None,
                    "linkedSha": recorded_sha,
                    "currentSha": None,
                    "missing": True,
                    "stale": False,
                }
            )
    return rows


def sync_linked_entries(
    folder: Path,
    draft_id: Any,
    service: Any,
    *,
    uids: list[int] | None = None,
    expected_revision: int | None = None,
    health_evaluator: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """将扩展包中全部或指定 UID 的引用挂载条目同步至源档案最新定稿。"""
    draft = _read_draft(folder, draft_id)
    if expected_revision is not None and expected_revision != draft["revision"]:
        raise ValueError("这份草案已有更新，请刷新后再同步引用。")

    target_uids: set[int] | None = None
    if uids is not None:
        if not isinstance(uids, list) or not all(type(u) is int for u in uids):
            raise ValueError("uids 须为条目编号整数列表。")
        target_uids = set(uids)

    entries = deepcopy(draft.get("entries") or [])
    synced_uids: list[int] = []
    skipped_uids: list[int] = []
    synced_names: list[str] = []

    for idx, entry in enumerate(entries):
        uid = entry.get("uid")
        if target_uids is not None and uid not in target_uids:
            continue
        if entry.get("linkMode") != "reference" or not entry.get("linkedDossierId"):
            if target_uids is not None:
                skipped_uids.append(uid)
            continue
        did = str(entry["linkedDossierId"])
        branch = str(entry.get("linkedBranchId") or "main")
        try:
            dossier, latest_entry, kind, cur_rev, cur_sha = _build_entry_from_dossier(service, did, branch)
        except (OSError, ValueError, FileNotFoundError, KeyError):
            skipped_uids.append(uid)
            continue

        updated = dict(entry)
        for field in _SYNC_COPY_FIELDS:
            if field in latest_entry:
                updated[field] = deepcopy(latest_entry[field])
        updated["uid"] = uid
        updated["linkMode"] = "reference"
        updated["linkedDossierId"] = did
        updated["linkedBranchId"] = branch
        updated["linkedRevision"] = cur_rev
        updated["sourceSha"] = cur_sha
        updated["linkedKind"] = kind
        updated["linkedTitle"] = dossier["name"]

        if _entry_snapshot_sig(updated) != _entry_snapshot_sig(entry):
            entries[idx] = updated
            synced_uids.append(uid)
            synced_names.append(dossier["name"])

    if not synced_uids:
        return {
            **draft,
            "syncedUids": [],
            "skippedUids": skipped_uids,
            "linkedStatus": inspect_linked_entries(draft, service),
        }

    names_text = "、".join(synced_names[:3]) + ("等" if len(synced_names) > 3 else "")
    saved = _save_draft(
        folder,
        {**draft, "entries": entries},
        change_summary=f"同步引用定稿：{names_text}（共 {len(synced_uids)} 条）",
        health_evaluator=health_evaluator,
    )
    return {
        **saved,
        "syncedUids": synced_uids,
        "skippedUids": skipped_uids,
        "linkedStatus": inspect_linked_entries(saved, service),
    }


def resolve_entries_for_compile(
    entries: list[dict[str, Any]] | None,
    service: Any = None,
    *,
    folder: Path | None = None,
    draft_id: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """编译导出前实时汇总引用挂载条目的最新源档案定稿，并剥离创作台内部挂载字段。"""
    draft_obj: dict[str, Any] | None = None
    source_entries = entries
    if draft_id and folder is not None:
        draft_obj = _read_draft(folder, draft_id)
        if not source_entries:
            source_entries = draft_obj.get("entries") or []

    resolved: list[dict[str, Any]] = []
    for raw in source_entries or []:
        if not isinstance(raw, dict):
            continue
        item = deepcopy(raw)
        if item.get("linkMode") == "reference" and item.get("linkedDossierId") and service is not None:
            did = str(item["linkedDossierId"])
            branch = str(item.get("linkedBranchId") or "main")
            try:
                _, latest_entry, _, _, _ = _build_entry_from_dossier(service, did, branch)
                preserved_uid = item.get("uid")
                for field in _SYNC_COPY_FIELDS:
                    if field in latest_entry:
                        item[field] = deepcopy(latest_entry[field])
                if preserved_uid is not None:
                    item["uid"] = preserved_uid
            except (OSError, ValueError, FileNotFoundError, KeyError):
                pass
        for meta_key in _LINK_META_KEYS:
            item.pop(meta_key, None)
        resolved.append(item)

    return resolved, draft_obj
