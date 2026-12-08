"""通用开局模组档案馆与 <user> 姓名替换。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock, _new_id, _now_iso
from src.core.safety import assert_writable_path, filesystem_path, PROJECT_ROOT

from .normalization import VALID_ORIGIN_MODES, _clean_str, _clean_str_list, _normalize_arc_beats

OPENING_ARCHIVE_DIR = PROJECT_ROOT / "data" / "opening_archive"
_OPENING_ID_RE = re.compile(r"opn_[a-zA-Z0-9_-]{6,32}")


def default_opening_archive_dir(dossiers_dir: Path) -> Path:
    """按隔离工作目录推导通用开局模组档案馆目录。"""
    return dossiers_dir.parent / "opening_archive"


def _opening_path(opening_id: str, archive_dir: Path | None = None) -> Path:
    oid = str(opening_id or "").strip()
    if not _OPENING_ID_RE.fullmatch(oid):
        raise ValueError(f"无效的开局模组 ID: {opening_id}")
    return (archive_dir or OPENING_ARCHIVE_DIR) / f"{oid}.json"


# ==================== 通用开局模组档案馆 CRUD ====================


def _normalize_opening_archive_payload(
    payload: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("开局模组条目必须为 JSON 对象。")
    now = _now_iso()
    base = deepcopy(existing) if isinstance(existing, dict) else {}

    raw_id = _clean_str(payload.get("opening_id")) or _clean_str(base.get("opening_id"))
    if raw_id:
        if not _OPENING_ID_RE.fullmatch(raw_id):
            raise ValueError("opening_id 格式须为 opn_<6-32位字母数字下划线连字符>。")
        opening_id = raw_id
    else:
        opening_id = _new_id("opn")

    title = _clean_str(payload.get("title"), _clean_str(base.get("title")))
    if not title:
        raise ValueError("开局模组标题不能为空。")

    greeting_text = (
        _clean_str(payload.get("greeting_text"))
        if "greeting_text" in payload
        else _clean_str(base.get("greeting_text"))
    )
    description = (
        _clean_str(payload.get("description"))
        if "description" in payload
        else _clean_str(base.get("description"), greeting_text[:200])
    )
    origin_mode = _clean_str(payload.get("origin_mode"), _clean_str(base.get("origin_mode"), "original"))
    if origin_mode == "official_remix":
        origin_mode = "official_based"
    if origin_mode not in VALID_ORIGIN_MODES:
        origin_mode = "original"

    rec_location = (
        _clean_str(payload.get("recommended_location") or payload.get("start_location") or payload.get("required_location"))
        if any(k in payload for k in ("recommended_location", "start_location", "required_location"))
        else _clean_str(base.get("recommended_location") or base.get("start_location") or base.get("required_location"))
    )
    rec_identity = (
        _clean_str(payload.get("recommended_identity") or payload.get("required_identity"))
        if any(k in payload for k in ("recommended_identity", "required_identity"))
        else _clean_str(base.get("recommended_identity") or base.get("required_identity"))
    )
    rec_race = (
        _clean_str(payload.get("recommended_race") or payload.get("required_race"))
        if any(k in payload for k in ("recommended_race", "required_race"))
        else _clean_str(base.get("recommended_race") or base.get("required_race"))
    )

    return {
        "schema_version": "1.0",
        "opening_id": opening_id,
        "title": title,
        "category": _clean_str(payload.get("category"), _clean_str(base.get("category"), "原创开局")),
        "description": description,
        "greeting_text": greeting_text,
        "companion_hooks": (
            _clean_str(payload.get("companion_hooks"))
            if "companion_hooks" in payload
            else _clean_str(base.get("companion_hooks"))
        ),
        "arc_beats": (
            _normalize_arc_beats(payload.get("arc_beats"))
            if "arc_beats" in payload
            else _normalize_arc_beats(base.get("arc_beats"))
        ),
        "recommended_location": rec_location,
        "recommended_identity": rec_identity,
        "recommended_race": rec_race,
        "start_location": rec_location,
        "required_identity": rec_identity,
        "required_race": rec_race,
        "required_location": rec_location,
        "tags": _clean_str_list(payload.get("tags")) if "tags" in payload else _clean_str_list(base.get("tags")),
        "notes": _clean_str(payload.get("notes")) if "notes" in payload else _clean_str(base.get("notes")),
        "origin_mode": origin_mode,
        "base_official_name": (
            _clean_str(payload.get("base_official_name"))
            if "base_official_name" in payload
            else _clean_str(base.get("base_official_name"))
        ),
        "source_protagonist_id": (
            _clean_str(payload.get("source_protagonist_id"))
            if "source_protagonist_id" in payload
            else _clean_str(base.get("source_protagonist_id"))
        ),
        "source_protagonist_name": (
            _clean_str(payload.get("source_protagonist_name"))
            if "source_protagonist_name" in payload
            else _clean_str(base.get("source_protagonist_name"))
        ),
        "anonymized": bool(payload.get("anonymized", base.get("anonymized", True))),
        "created_at": _clean_str(base.get("created_at"), now),
        "updated_at": now,
    }


def list_opening_archive(*, archive_dir: Path | None = None) -> list[dict[str, Any]]:
    """按 updated_at 倒序返回通用开局模组档案馆列表。"""
    root = filesystem_path(archive_dir or OPENING_ARCHIVE_DIR)
    if not root.exists():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(root.glob("opn_*.json")):
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(row, dict) and row.get("opening_id") == path.stem:
            items.append(row)
    return sorted(items, key=lambda item: str(item.get("updated_at") or ""), reverse=True)


def load_opening_archive_item(opening_id: str, *, archive_dir: Path | None = None) -> dict[str, Any]:
    """读取单条通用开局模组。"""
    fp = _opening_path(opening_id, archive_dir)
    disk = filesystem_path(fp)
    if not disk.exists():
        raise FileNotFoundError(f"未找到开局模组: {opening_id}")
    return json.loads(disk.read_text(encoding="utf-8"))


def save_opening_archive_item(payload: dict[str, Any], *, archive_dir: Path | None = None) -> dict[str, Any]:
    """新建或更新单条通用开局模组（同 opening_id 覆盖更新 updated_at）。"""
    root = archive_dir or OPENING_ARCHIVE_DIR
    raw = dict(payload or {})
    oid = _clean_str(raw.get("opening_id")) or _new_id("opn")
    raw["opening_id"] = oid
    fp = assert_writable_path(_opening_path(oid, root))

    with _dossier_write_lock(root):
        disk = filesystem_path(fp)
        existing = json.loads(disk.read_text(encoding="utf-8")) if disk.exists() else None
        record = _normalize_opening_archive_payload(raw, existing=existing)
        _atomic_write(fp, json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"))
    return record


def delete_opening_archive_item(opening_id: str, *, archive_dir: Path | None = None) -> Path:
    """删除单条通用开局模组（仅删除自建 opn_*.json，绝不触碰官方 70 开局）。"""
    root = archive_dir or OPENING_ARCHIVE_DIR
    fp = assert_writable_path(_opening_path(opening_id, root))
    with _dossier_write_lock(root):
        disk = filesystem_path(fp)
        if not disk.exists():
            raise FileNotFoundError(f"未找到开局模组: {opening_id}")
        disk.unlink()
    return fp


delete_opening_archive = delete_opening_archive_item


def _replace_names_with_user(text: str, names: list[str]) -> str:
    if not text or not names:
        return text
    result = text
    # 按长度倒序替换，先替换全名再替换短名，避免留下碎片（如“·诺因”）
    for token in sorted({n.strip() for n in names if n and n.strip()}, key=len, reverse=True):
        result = result.replace(token, "<user>")
    return result


def anonymize_opening_for_archive(
    protagonist: dict[str, Any],
    *,
    title: str = "",
    category: str = "原创开局",
    tags: list[str] | None = None,
    anonymize_user: bool = True,
    notes: str = "",
) -> dict[str, Any]:
    """将主控档案中的开局脚本提炼为可跨存档复用的通用开局模组（支持将主控姓名安全脱敏为 <user>）。"""
    if not isinstance(protagonist, dict):
        raise ValueError("请提供有效的主控档案对象。")
    opening = protagonist.get("opening") if isinstance(protagonist.get("opening"), dict) else {}
    persona = protagonist.get("persona") if isinstance(protagonist.get("persona"), dict) else {}
    cs = protagonist.get("custom_start") if isinstance(protagonist.get("custom_start"), dict) else {}

    names_to_mask: list[str] = []
    if anonymize_user:
        main_name = _clean_str(protagonist.get("name"))
        if main_name:
            names_to_mask.append(main_name)
            # 若为“名·姓”格式，长度 >= 2 的名部分也一并脱敏
            parts = [p.strip() for p in re.split(r"[·・\s]+", main_name) if p.strip()]
            if len(parts) >= 2 and len(parts[0]) >= 2:
                names_to_mask.append(parts[0])
        for alias in _clean_str_list(persona.get("aliases")):
            if len(alias) >= 2:
                names_to_mask.append(alias)

    def mask(s: Any) -> str:
        text = _clean_str(s)
        return _replace_names_with_user(text, names_to_mask) if anonymize_user else text

    greeting = mask(opening.get("greeting_text"))
    companion_hooks = mask(opening.get("companion_hooks"))
    arc_beats: list[dict[str, str]] = []
    for beat in _normalize_arc_beats(opening.get("arc_beats")):
        arc_beats.append(
            {
                "id": beat["id"],
                "stage": mask(beat["stage"]),
                "title": mask(beat["title"]),
                "goal": mask(beat["goal"]),
                "hooks": mask(beat["hooks"]),
                "exit_ramp": mask(beat["exit_ramp"]),
            }
        )

    final_title = _clean_str(title) or _clean_str(opening.get("title")) or f"{_clean_str(protagonist.get('name'), '主控')}的开局模组"
    if anonymize_user and names_to_mask and not _clean_str(title):
        final_title = mask(final_title)

    rec_location = _clean_str(cs.get("start_location"))
    rec_identity = (_clean_str_list(persona.get("visible_identities")) or [""])[0]
    rec_race = _clean_str(persona.get("race"))

    return {
        "title": final_title,
        "category": _clean_str(category, "原创开局"),
        "description": greeting[:220] if greeting else mask(opening.get("title")),
        "greeting_text": greeting,
        "companion_hooks": companion_hooks,
        "arc_beats": arc_beats,
        "recommended_location": rec_location,
        "recommended_identity": rec_identity,
        "recommended_race": rec_race,
        "start_location": rec_location,
        "required_identity": rec_identity,
        "required_race": rec_race,
        "required_location": rec_location,
        "tags": _clean_str_list(tags),
        "notes": _clean_str(notes),
        "origin_mode": _clean_str(opening.get("origin_mode"), "original"),
        "base_official_name": _clean_str(opening.get("base_official_name")),
        "source_protagonist_id": _clean_str(protagonist.get("protagonist_id")),
        "source_protagonist_name": "" if anonymize_user else _clean_str(protagonist.get("name")),
        "anonymized": bool(anonymize_user),
    }
