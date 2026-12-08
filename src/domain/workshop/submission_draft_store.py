"""Persist editable workshop submissions alongside the local dossiers."""

from __future__ import annotations

import json
from pathlib import Path
import re
from uuid import uuid4

from src.core.safety import assert_writable_path
from src.domain.asset_index import read_json, regular_files
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock
from src.domain.expansion.installed_catalog import strip_ws_prefix
from .submission_entries import (
    CATEGORY_TO_DEFAULT_KIND,
    KIND_TO_CATEGORY,
    normalize_submission_taxonomy,
)


_ID = re.compile(r"[0-9a-f]{32}")
_KINDS = {"character", "race", "event", "expansion"}
_TOP_LEVEL_PAYLOAD_FIELDS = (
    "title", "summary", "install_notes", "discord_url", "version",
    "author", "origin_type", "origin_source", "origin_statement",
    "category", "preset_tags", "custom_tags", "cover_tags",
    "cover_portrait_url", "cover_portrait_key", "cover_source_ref", "cover_dossier_id",
    "entries", "entry", "content", "primary_keys", "secondary_keys", "keys",
    "lifespan", "traits", "habitat", "society", "weakness", "positioning", "habit", "examples", "classification", "overview_line",
)


def _safe_folder(folder: Path) -> Path:
    if folder.resolve() != folder:
        raise ValueError("投稿草稿目录无效。")
    return folder


def _draft_path(folder: Path, draft_id: str) -> Path:
    if not isinstance(draft_id, str) or not _ID.fullmatch(draft_id):
        raise ValueError("投稿草稿编号无效。")
    path = _safe_folder(folder) / f"{draft_id}.json"
    if path.resolve() != path:
        raise ValueError("投稿草稿位置无效。")
    return path


def _hydrate_draft(raw: dict) -> dict:
    """兼容旧版草稿（含旧 race 草稿自动归入「扩展」分类并保留 kind='race'），补齐 02 分类与标签字段。"""
    draft = dict(raw)
    kind = str(draft.get("kind") or "character")
    payload = dict(draft.get("payload") or {}) if isinstance(draft.get("payload"), dict) else {}
    if not payload.get("category") and draft.get("category"):
        payload["category"] = draft["category"]
    tax = normalize_submission_taxonomy(kind, payload, strict=False)
    category = tax["category"] if tax["category_valid"] else KIND_TO_CATEGORY.get(kind, "扩展")
    payload.setdefault("category", category)
    payload["category"] = category
    payload["preset_tags"] = tax["preset_tags"]
    payload["custom_tags"] = tax["custom_tags"]
    payload["cover_tags"] = tax["cover_tags"]
    payload["cover_portrait_url"] = tax["cover_portrait_url"]
    if tax["cover_portrait_key"]:
        payload["cover_portrait_key"] = tax["cover_portrait_key"]
    if tax["cover_source_ref"]:
        payload["cover_source_ref"] = tax["cover_source_ref"]
    if tax["cover_dossier_id"]:
        payload["cover_dossier_id"] = tax["cover_dossier_id"]
    draft["category"] = category
    if isinstance(draft.get("title"), str) and draft["title"].strip():
        draft["title"] = strip_ws_prefix(draft["title"]) or draft["title"].strip()
    if isinstance(payload.get("title"), str) and payload["title"].strip():
        payload["title"] = strip_ws_prefix(payload["title"]) or payload["title"].strip()
    draft["payload"] = payload
    return draft


def get_draft(folder: Path, draft_id: str) -> dict:
    path = _draft_path(folder, draft_id)
    if not path.is_file():
        raise FileNotFoundError("找不到这份投稿草稿。")
    return _hydrate_draft(read_json(path, encoding="utf-8"))


def list_drafts(folder: Path) -> dict:
    drafts = []
    for path in regular_files(_safe_folder(folder), "*.json"):
        if not _ID.fullmatch(path.stem):
            continue
        try:
            row = get_draft(folder, path.stem)
        except FileNotFoundError:  # 同时打开的另一个窗口可能已删除这份草稿。
            continue
        payload = row.get("payload") or {}
        preset_tags = payload.get("preset_tags") or {}
        preset_count = sum(len(v) for v in preset_tags.values() if isinstance(v, list)) if isinstance(preset_tags, dict) else 0
        custom_tags = payload.get("custom_tags") or []
        cover_tags = payload.get("cover_tags") or []
        drafts.append({
            "id": row["id"],
            "kind": row["kind"],
            "category": row["category"],
            "title": row["title"],
            "revision": row["revision"],
            "summary": str(payload.get("summary") or "")[:120],
            "preset_tag_count": preset_count,
            "custom_tag_count": len(custom_tags) if isinstance(custom_tags, list) else 0,
            "cover_tag_count": len(cover_tags) if isinstance(cover_tags, list) else 0,
            "has_cover_portrait": bool(
                payload.get("cover_portrait_url")
                or payload.get("cover_portrait_key")
                or payload.get("cover_source_ref")
                or payload.get("cover_dossier_id")
            ),
        })
    return {"drafts": drafts}


def _check_revision(previous: dict, expected_revision: int | None) -> None:
    if expected_revision is not None and previous["revision"] != expected_revision:
        raise ValueError("这份投稿草稿已有更新，请重新打开后再操作。")


def save_draft(folder: Path, body: dict, *, expected_revision: int | None = None) -> dict:
    with _dossier_write_lock(assert_writable_path(_safe_folder(folder))):
        draft_id = body.get("id")
        previous = get_draft(folder, draft_id) if draft_id is not None else {"revision": 0}
        if draft_id is not None:
            _check_revision(previous, expected_revision)
        else:
            draft_id = uuid4().hex

        raw_payload = body.get("payload")
        if raw_payload is not None and not isinstance(raw_payload, dict):
            raise ValueError("请提供角色、事件或扩展投稿的草稿内容。")
        payload = dict(raw_payload) if isinstance(raw_payload, dict) else dict(previous.get("payload") or {})

        # 允许调用方（如 MCP 助手）直接通过顶层参数传入投稿资料与 02 分类标签
        for field in _TOP_LEVEL_PAYLOAD_FIELDS:
            if field in body and body[field] is not None:
                payload[field] = body[field]

        raw_kind = body.get("kind")
        raw_category = payload.get("category")
        if isinstance(raw_kind, str) and raw_kind in _KINDS:
            kind = raw_kind
        elif isinstance(raw_category, str) and raw_category in CATEGORY_TO_DEFAULT_KIND:
            prev_kind = previous.get("kind")
            if raw_category == "扩展" and prev_kind == "race":
                kind = "race"
            else:
                kind = CATEGORY_TO_DEFAULT_KIND[raw_category]
        else:
            kind = previous.get("kind")

        if not isinstance(kind, str) or kind not in _KINDS or not isinstance(payload, dict):
            raise ValueError("请提供角色、事件或扩展投稿的草稿内容。")

        # 严格校验 02 分类（禁「系统核心」）、7 组官方预设标签白名单、封面标签 <= 5
        tax = normalize_submission_taxonomy(kind, payload, strict=True)
        payload["category"] = tax["category"]
        payload["preset_tags"] = tax["preset_tags"]
        payload["custom_tags"] = tax["custom_tags"]
        payload["cover_tags"] = tax["cover_tags"]
        payload["cover_portrait_url"] = tax["cover_portrait_url"]
        if tax["cover_portrait_key"]:
            payload["cover_portrait_key"] = tax["cover_portrait_key"]
        else:
            payload.pop("cover_portrait_key", None)
        if tax["cover_source_ref"]:
            payload["cover_source_ref"] = tax["cover_source_ref"]
        else:
            payload.pop("cover_source_ref", None)
        if tax["cover_dossier_id"]:
            payload["cover_dossier_id"] = tax["cover_dossier_id"]
        else:
            payload.pop("cover_dossier_id", None)

        title = body.get("title", payload.get("title") or previous.get("title") or "未命名投稿")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("请填写投稿草稿标题。")
        title_clean = strip_ws_prefix(title.strip())
        if not title_clean:
            raise ValueError("请填写投稿草稿标题。")
        if isinstance(payload.get("title"), str) and payload["title"].strip():
            payload["title"] = strip_ws_prefix(payload["title"].strip()) or title_clean
        else:
            payload["title"] = title_clean
        draft = {
            "id": draft_id,
            "kind": kind,
            "category": tax["category"],
            "title": title_clean,
            "payload": payload,
            "revision": previous["revision"] + 1,
        }
        path = assert_writable_path(_draft_path(folder, draft_id))
        _atomic_write(path, json.dumps(draft, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    return draft


def delete_draft(folder: Path, draft_id: str, *, expected_revision: int | None = None) -> dict:
    with _dossier_write_lock(assert_writable_path(_safe_folder(folder))):
        previous = get_draft(folder, draft_id)
        _check_revision(previous, expected_revision)
        assert_writable_path(_draft_path(folder, draft_id)).unlink()
    return {"ok": True, "deleted": True, "id": draft_id, "revision": previous["revision"]}
