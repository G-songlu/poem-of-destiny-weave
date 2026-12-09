"""角色与事件档案（Dossier）独立存储与版本链管理系统。

职责边界：
- 创作台围绕正文（formal_markdown）、结构化战斗构筑（structured_draft）、事件图（event_graph）、模板声明（template_spec）与版本链（versions）进行直写演进；
- 绝不改写官方世界书、canDLC、第三方 DLC 原件与聊天存档。
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

from src.domain.asset_index import iter_dossiers
from src.domain.character.character_builder import build_standalone_character_worldbook, generate_safe_character_ejs, sanitize_ai_character_payload
from src.protocol.dossier_guardrail import (
    GUARDRAIL_FIELDS,
    check_dossier_revision,
    load_protocol_baseline,
    normalize_template_spec,
)
from src.domain.knowledge_base import build_stage_rule_pack, search_local_knowledge
from src.domain.workshop.patches import PATCHES_DIR, create_new_entry_patch
from src.core.safety import PROJECT_ROOT, assert_writable_path, filesystem_path, sha256_bytes

DOSSIERS_DIR = PROJECT_ROOT / "data" / "dossiers"
DEFAULT_CHARACTER_DRAFT_NAME = "未命名角色草稿"
DEFAULT_EVENT_DRAFT_NAME = "未命名事件草稿"
VALID_SOURCE_TYPES = (
    "user_provided",
    "official_worldbook",
    "dlc_existing",
    "chat_history",
    "ai_inferred",
    "ai_creative_confirmed",
)
VALID_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_VERSIONED_WORLDBOOK_FIELDS = ("tavern_binding", "worldbook_fields", "worldbook_body_literal", "template_spec")
_LEGACY_DROPPED_MESSAGE = "旧提案与零散资料功能已下线，请改用档案修订版本链或全局创作准则。"


class DossierConflict(ValueError):
    """另一个窗口已更新档案，调用方需要读回当前内容。"""


@contextmanager
def _dossier_write_lock(root: Path):
    lock_path = filesystem_path(assert_writable_path(root / ".write-lock.sqlite3"))
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(lock_path, timeout=8)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        yield


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:8]}"


def _dossier_path(dossier_id: str, dossiers_dir: Path | None = None) -> Path:
    safe_id = str(dossier_id or "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", safe_id):
        raise ValueError("无效的角色档案 ID")
    return (dossiers_dir or DOSSIERS_DIR) / f"{safe_id}.json"


def _replace_file(temporary: Path, target: Path) -> None:
    deadline = monotonic() + 0.5
    while True:
        try:
            os.replace(filesystem_path(temporary), filesystem_path(target))
            return
        except PermissionError as exc:
            # Windows 上其他窗口短暂打开文件读取时，替换可能被占用。
            if getattr(exc, "winerror", None) not in {5, 32, 33} or monotonic() >= deadline:
                raise
            sleep(0.02)


def _atomic_write(path: Path, payload: bytes) -> None:
    parent = filesystem_path(path.parent)
    parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=parent, suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_file(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def reference_image_write(dossier_id: str, extension: str, raw: bytes, root: Path) -> tuple[Path, bytes]:
    if extension not in VALID_IMAGE_EXTS:
        raise ValueError("不支持这种参考图格式。")
    dossier = _dossier_path(dossier_id, root)
    target = assert_writable_path(root / "assets" / dossier.stem / f"{sha256_bytes(raw)}{extension}")
    return target, raw


def _relocate_image_paths(dossier: dict, root: Path, dossier_id: str) -> None:
    # 仅对历史旧档可能遗留的 raw_materials 图片路径做只读安全兼容，无该字段时静默跳过。
    branches = dossier.get("branches")
    directions = (dossier, *branches.values()) if isinstance(branches, dict) else (dossier,)
    for direction in directions:
        if not isinstance(direction, dict):
            continue
        materials = direction.get("raw_materials")
        if not isinstance(materials, list):
            continue
        for item in materials:
            if not isinstance(item, dict):
                continue
            path = item.get("image_path")
            if item.get("kind") != "image" or not isinstance(path, str):
                continue
            parts = path.replace("\\", "/").split("/")
            if (len(parts) >= 3 and parts[-3:-1] == ["assets", dossier_id]
                    and re.fullmatch(r"[a-z0-9_]+\.[a-z0-9]+", parts[-1], re.I)):
                item["image_path"] = str((root / "assets" / dossier_id / parts[-1]).absolute())


def _check_revision(dossier: dict, expected_revision: int | None) -> None:
    if expected_revision is not None and dossier.get("revision", 0) != expected_revision:
        raise DossierConflict(f"档案当前是修订号 {dossier.get('revision', 0)}，请读回变更再操作。")


def _normalize_direction_versions(direction: dict[str, Any]) -> str | None:
    """向下兼容旧线性历史：为缺少 parent_version_id / active_version_id 的记录平滑补齐。"""
    versions = direction.get("versions")
    if not isinstance(versions, list) or not versions:
        direction["active_version_id"] = None
        direction["version_parents"] = {}
        return None
    valid_ids: list[str] = []
    parents_map: dict[str, str | None] = {}
    for idx, item in enumerate(versions):
        if not isinstance(item, dict):
            continue
        vid = str(item.get("version_id") or "").strip()
        if not vid:
            continue
        if "parent_version_id" in item:
            raw_parent = item.get("parent_version_id")
            parent_vid = str(raw_parent).strip() if isinstance(raw_parent, str) and raw_parent.strip() and raw_parent != vid else None
        else:
            parent_vid = valid_ids[-1] if valid_ids else None
        item["parent_version_id"] = parent_vid
        valid_ids.append(vid)
        parents_map[vid] = parent_vid
    if not valid_ids:
        direction["active_version_id"] = None
        direction["version_parents"] = {}
        return None
    raw_active = direction.get("active_version_id")
    active_vid = str(raw_active).strip() if isinstance(raw_active, str) and raw_active in parents_map else valid_ids[-1]
    direction["active_version_id"] = active_vid
    direction["version_parents"] = parents_map
    return active_vid


def _normalize_dossier_lineage(dossier: dict[str, Any]) -> None:
    _normalize_direction_versions(dossier)
    branches = dossier.get("branches")
    if isinstance(branches, dict):
        for direction in branches.values():
            if isinstance(direction, dict):
                _normalize_direction_versions(direction)


def active_dossier_version_id(dossier: dict[str, Any]) -> str | None:
    versions = dossier.get("versions") or []
    if not versions:
        return None
    valid_ids = {v.get("version_id") for v in versions if isinstance(v, dict) and v.get("version_id")}
    raw_active = dossier.get("active_version_id")
    if isinstance(raw_active, str) and raw_active in valid_ids:
        return raw_active
    return versions[-1].get("version_id") if isinstance(versions[-1], dict) else None


def dossier_version_labels(dossier: dict) -> list[str]:
    versions = dossier.get("versions") or []
    first_labeled = next(((index, label) for index, item in enumerate(versions)
                          if (label := re.fullmatch(r"v(\d+)\.(\d+)", str(item.get("edit_version", ""))))), None)
    major, offset = 1, 0
    if first_labeled:
        index, label = first_labeled
        major, offset = int(label[1]), max(0, int(label[2]) - index)
    return [item.get("edit_version") or f"v{major}.{index + offset}" for index, item in enumerate(versions)]


def _next_dossier_edit_version(dossier: dict) -> str:
    versions = dossier.get("versions") or []
    if not versions:
        return "v1.0"
    labels = dossier_version_labels(dossier)
    best_major, best_minor = 1, -1
    for idx, label in enumerate(labels):
        m = re.fullmatch(r"v(\d+)\.(\d+)", str(label or "").strip())
        if m:
            maj, mn = int(m.group(1)), int(m.group(2))
        else:
            maj, mn = 1, idx
        if (maj, mn) > (best_major, best_minor):
            best_major, best_minor = maj, mn
    return f"v{best_major}.{max(0, best_minor) + 1}"


def dossier_edit_version(dossier: dict) -> str:
    versions = dossier.get("versions") or []
    labels = dossier_version_labels(dossier)
    if not versions or not labels:
        return str(dossier.get("edit_version") or "").strip() or "v0.0"
    active_vid = active_dossier_version_id(dossier)
    if active_vid:
        for item, label in zip(versions, labels):
            if isinstance(item, dict) and item.get("version_id") == active_vid:
                return label
    return labels[-1]


def _record_version(
    dossier: dict[str, Any],
    reason: str,
    *,
    confirmed_by_user: bool = True,
    parent_version_id: str | None = None,
) -> None:
    versions = dossier.setdefault("versions", [])
    _normalize_direction_versions(dossier)
    if parent_version_id is not None:
        parent_vid = str(parent_version_id).strip() or None
    else:
        parent_vid = active_dossier_version_id(dossier) if versions else None
    next_label = _next_dossier_edit_version(dossier)
    snap = {
        "version_id": _new_id("ver"),
        "parent_version_id": parent_vid,
        "edit_version": next_label,
        "created_at": _now_iso(),
        "reason": str(reason or "更新档案").strip(),
        "confirmed_by_user": bool(confirmed_by_user),
        "formal_markdown": str(dossier.get("formal_markdown") or ""),
        "structured_draft": json.loads(json.dumps(dossier.get("structured_draft") or {}, ensure_ascii=False)),
        "event_graph": json.loads(json.dumps(dossier.get("event_graph"), ensure_ascii=False)),
        "combat_enabled": bool(dossier.get("combat_enabled")),
        **{key: deepcopy(dossier.get(key) or []) for key in GUARDRAIL_FIELDS},
        **{key: deepcopy(dossier[key]) for key in _VERSIONED_WORLDBOOK_FIELDS if key in dossier},
    }
    if dossier.get("life_tier") is not None:
        snap["life_tier"] = dossier["life_tier"]
    versions.append(snap)
    if len(versions) > 40:
        dossier["versions"] = versions[-40:]
    dossier["active_version_id"] = snap["version_id"]
    dossier.pop("edit_version", None)
    _normalize_direction_versions(dossier)


def draft_dossier(
    name: str | None = None,
    *,
    dossier_id: str | None = None,
    tagline: str = "",
    standalone_generic: bool = True,
    combat_enabled: bool | None = None,
    reference_entry_uid: int | None = None,
    kind: str = "character",
    formal_markdown: str = "",
    structured_draft: dict[str, Any] | None = None,
    event_graph: dict[str, Any] | None = None,
    template_spec: dict[str, Any] | None = None,
    life_tier: int | None = None,
    worldbook_fields: dict[str, Any] | None = None,
    record_initial_version: bool = True,
) -> dict[str, Any]:
    now = _now_iso()
    is_event = kind == "event" or bool(event_graph)
    default_name = DEFAULT_EVENT_DRAFT_NAME if is_event else DEFAULT_CHARACTER_DRAFT_NAME
    clean_name = str(name or "").strip() or default_name
    draft_obj = deepcopy(structured_draft) if isinstance(structured_draft, dict) else {}
    effective_combat = bool(combat_enabled) if combat_enabled is not None else bool(draft_obj)
    if draft_obj and combat_enabled is None:
        effective_combat = True
    if life_tier is not None and isinstance(draft_obj, dict) and draft_obj and "lifeTier" not in draft_obj:
        draft_obj["lifeTier"] = life_tier

    dossier: dict[str, Any] = {
        "schema_version": "2.0",
        "dossier_id": dossier_id or _new_id("dos"),
        "revision": 0,
        "name": clean_name,
        "tagline": str(tagline or "").strip(),
        "standalone_generic": bool(standalone_generic),
        "combat_enabled": effective_combat,
        "reference_entry_uid": int(reference_entry_uid) if reference_entry_uid is not None else None,
        "created_at": now,
        "updated_at": now,
        "messages": [],
        "versions": [],
        "formal_markdown": str(formal_markdown or ""),
        "structured_draft": draft_obj,
        **{key: [] for key in GUARDRAIL_FIELDS},
    }
    if event_graph is not None:
        dossier["event_graph"] = deepcopy(event_graph)
    if template_spec is not None:
        dossier["template_spec"] = normalize_template_spec(template_spec)
    if life_tier is not None:
        dossier["life_tier"] = int(life_tier)
    if isinstance(worldbook_fields, dict) and worldbook_fields:
        dossier["worldbook_fields"] = deepcopy(worldbook_fields)
    if record_initial_version:
        init_reason = "初始化事件档案" if is_event else "初始化角色档案"
        if formal_markdown or draft_obj or event_graph:
            init_reason = "新建档案并写入初始草稿"
        _record_version(dossier, init_reason, confirmed_by_user=True)
    return dossier


def create_dossier(
    name: str | None = None,
    *,
    tagline: str = "",
    standalone_generic: bool = True,
    combat_enabled: bool | None = None,
    reference_entry_uid: int | None = None,
    kind: str = "character",
    formal_markdown: str = "",
    structured_draft: dict[str, Any] | None = None,
    event_graph: dict[str, Any] | None = None,
    template_spec: dict[str, Any] | None = None,
    life_tier: int | None = None,
    dossiers_dir: Path | None = None,
) -> dict[str, Any]:
    dossier = draft_dossier(
        name,
        tagline=tagline,
        standalone_generic=standalone_generic,
        combat_enabled=combat_enabled,
        reference_entry_uid=reference_entry_uid,
        kind=kind,
        formal_markdown=formal_markdown,
        structured_draft=structured_draft,
        event_graph=event_graph,
        template_spec=template_spec,
        life_tier=life_tier,
    )
    save_dossier(dossier, dossiers_dir=dossiers_dir, new=True)
    return dossier


def load_dossier(
    dossier_id: str, *, dossiers_dir: Path | None = None, expected_revision: int | None = None,
) -> dict[str, Any]:
    fp = _dossier_path(dossier_id, dossiers_dir)
    source = filesystem_path(fp)
    if not source.exists():
        raise FileNotFoundError(f"未找到角色档案: {dossier_id}")
    dossier = json.loads(source.read_text(encoding="utf-8"))
    dossier.setdefault("revision", 0)
    dossier.setdefault("formal_markdown", "")
    dossier.setdefault("structured_draft", {})
    dossier.setdefault("versions", [])
    dossier.setdefault("messages", [])
    _check_revision(dossier, expected_revision)
    _default_guardrail_fields(dossier)
    _normalize_dossier_lineage(dossier)
    _relocate_image_paths(dossier, fp.parent, fp.stem)
    return dossier


def _default_guardrail_fields(dossier: dict) -> None:
    branches = dossier.get("branches")
    directions = (dossier, *branches.values()) if isinstance(branches, dict) else (dossier,)
    for direction in directions:
        if not isinstance(direction, dict):
            continue
        for field in GUARDRAIL_FIELDS:
            direction.setdefault(field, [])


def save_dossier(
    dossier: dict[str, Any], *, dossiers_dir: Path | None = None, new: bool = False,
    image: tuple[Path, bytes] | None = None, combat_prechecked: bool = False,
) -> Path:
    root = dossiers_dir or DOSSIERS_DIR
    fp = assert_writable_path(_dossier_path(dossier["dossier_id"], root))
    with _dossier_write_lock(root):
        original = filesystem_path(fp)
        current = json.loads(original.read_text(encoding="utf-8")) if original.exists() else None
        expected_revision = dossier.get("revision", 0)
        if (new and current is not None) or (
            not new and (current is None or current.get("revision", 0) != expected_revision)
        ):
            raise DossierConflict("档案已在另一个窗口更新，请重新读取后再决定。")
        if not combat_prechecked:
            versions = dossier.get("versions") or []
            previous_versions = (current or {}).get("versions") or []
            if versions and (not previous_versions or versions[-1]["version_id"] != previous_versions[-1]["version_id"]):
                compliance = check_dossier_revision(dossier, lambda: load_protocol_baseline(root, DOSSIERS_DIR))
                if compliance is not None:
                    versions[-1]["compliance"] = compliance
        updated = {**dossier, "updated_at": _now_iso(), "revision": expected_revision + 1}
        payload = json.dumps(updated, ensure_ascii=False, indent=2).encode("utf-8")
        if image is not None:
            target, raw = image
            target = assert_writable_path(target)
            if target.parent != fp.parent / "assets" / fp.stem:
                raise ValueError("参考图不属于当前档案。")
            original_image = filesystem_path(target)
            if not original_image.is_file() or original_image.read_bytes() != raw:
                _atomic_write(target, raw)
        _atomic_write(fp, payload)
        dossier.update(updated_at=updated["updated_at"], revision=updated["revision"])
    return fp


def attach_version_preflight(
    dossier_id: str,
    branch_id: str,
    version_id: str | None,
    preflight: dict[str, Any],
    *,
    dossiers_dir: Path | None = None,
) -> bool:
    """锁外完成自动排雷后轻量回写版本摘要与 latest_preflight，不递增 revision。"""
    root = dossiers_dir or DOSSIERS_DIR
    fp = assert_writable_path(_dossier_path(dossier_id, root))
    with _dossier_write_lock(root):
        source = filesystem_path(fp)
        if not source.exists():
            return False
        current = json.loads(source.read_text(encoding="utf-8"))
        target = current if branch_id == "main" else (current.get("branches") or {}).get(branch_id)
        if not isinstance(target, dict):
            return False
        versions = target.get("versions") or []
        updated = False
        is_latest = False
        if version_id and versions:
            active_vid = active_dossier_version_id(target)
            for idx, ver in enumerate(versions):
                if isinstance(ver, dict) and ver.get("version_id") == version_id:
                    ver["preflight"] = deepcopy(preflight)
                    updated = True
                    is_latest = (idx == len(versions) - 1) or (version_id == active_vid)
                    break
        elif not versions:
            is_latest = True
            updated = True
        if is_latest:
            target["latest_preflight"] = deepcopy(preflight)
            updated = True
        if not updated:
            return False
        payload = json.dumps(current, ensure_ascii=False, indent=2).encode("utf-8")
        _atomic_write(fp, payload)
        return True


def dossier_summary(dossier: dict[str, Any]) -> dict[str, Any]:
    from src.protocol.combat_guardrail import role_tier
    from src.domain.knowledge_base import pinyin_initial, static_tier_color

    name = dossier.get("name") or DEFAULT_CHARACTER_DRAFT_NAME
    versions = dossier.get("versions") or []
    latest_pf = dossier.get("latest_preflight") or (versions[-1].get("preflight") if versions and isinstance(versions[-1], dict) else None)
    summary: dict[str, Any] = {
        "dossier_id": dossier.get("dossier_id"),
        "name": name,
        "initial": pinyin_initial(name) if isinstance(name, str) else "#",
        "tagline": dossier.get("tagline") or "",
        "standalone_generic": bool(dossier.get("standalone_generic", True)),
        "combat_enabled": bool(dossier.get("combat_enabled", False)),
        "version_count": len(versions),
        "active_version_id": active_dossier_version_id(dossier),
        "has_manuscript": bool(str(dossier.get("formal_markdown") or "").strip()),
        "message_count": len(dossier.get("messages") or []),
        "revision": dossier.get("revision", 0),
        "edit_version": dossier_edit_version(dossier),
        "branch_count": len(dossier.get("branches") or {}),
        "updated_at": dossier.get("updated_at"),
    }
    if isinstance(latest_pf, dict) and latest_pf.get("status"):
        summary["preflightStatus"] = latest_pf["status"]
    if tier := role_tier(dossier):
        summary["lifeTier"] = tier
    draft = dossier.get("structured_draft")
    if isinstance(draft, dict):
        profile = draft.get("viewerProfile")
        if color := static_tier_color(draft.get("tierColor"), profile.get("tierColor") if isinstance(profile, dict) else None):
            summary["tierColor"] = color
    return summary


def list_dossiers(*, dossiers_dir: Path | None = None) -> list[dict[str, Any]]:
    return sorted((dossier_summary(dossier) for dossier in iter_dossiers(dossiers_dir=dossiers_dir)),
                  key=lambda entry: str(entry.get("updated_at") or ""), reverse=True)


def delete_dossier(
    dossier_id: str, *, dossiers_dir: Path | None = None, expected_revision: int | None = None,
) -> Path:
    fp = assert_writable_path(_dossier_path(dossier_id, dossiers_dir))
    with _dossier_write_lock(fp.parent):
        original = filesystem_path(fp)
        if not original.exists():
            raise FileNotFoundError(f"未找到角色档案: {dossier_id}")
        _check_revision(json.loads(original.read_text(encoding="utf-8")), expected_revision)
        original.unlink()
    return fp


# ==================== 已下线的旧提案/零散资料兼容桩（防止锁外旧路由 ImportError） ====================


def add_raw_material(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def save_reference_image(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def add_confirmed_fact(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def update_confirmed_fact(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def remove_confirmed_fact(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def add_pending_proposals(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def append_pending_proposals(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def accept_proposal(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def reject_proposal(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def add_rejected_item(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def remove_rejected_item(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def add_linked_ref(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def remove_linked_ref(*args, **kwargs):
    raise ValueError(_LEGACY_DROPPED_MESSAGE)


def update_dossier_settings(
    dossier_id: str,
    *,
    name: str | None = None,
    tagline: str | None = None,
    standalone_generic: bool | None = None,
    combat_enabled: bool | None = None,
    reference_entry_uid: int | None = None,
    clear_reference_uid: bool = False,
    formal_markdown: str | None = None,
    structured_draft: dict[str, Any] | None = None,
    template_spec: dict[str, Any] | None = None,
    reason: str = "更新角色档案配置/正式文稿",
    dossiers_dir: Path | None = None,
    expected_revision: int | None = None,
) -> dict[str, Any]:
    d = load_dossier(dossier_id, dossiers_dir=dossiers_dir, expected_revision=expected_revision)
    record_ver = False
    if name is not None and name.strip():
        d["name"] = name.strip()
    if tagline is not None:
        d["tagline"] = tagline.strip()
    if standalone_generic is not None:
        d["standalone_generic"] = bool(standalone_generic)
    if combat_enabled is not None:
        d["combat_enabled"] = bool(combat_enabled)
    if clear_reference_uid:
        d["reference_entry_uid"] = None
    elif reference_entry_uid is not None:
        d["reference_entry_uid"] = int(reference_entry_uid)
    if formal_markdown is not None and formal_markdown != d.get("formal_markdown"):
        d["formal_markdown"] = formal_markdown
        d.pop("worldbook_body_literal", None)
        record_ver = True
    if structured_draft is not None:
        d["structured_draft"] = structured_draft
        if structured_draft and combat_enabled is None:
            d["combat_enabled"] = True
        record_ver = True
    if template_spec is not None:
        d["template_spec"] = normalize_template_spec(template_spec)
        record_ver = True
    if record_ver:
        _record_version(d, reason, confirmed_by_user=True)
    save_dossier(d, dossiers_dir=dossiers_dir)
    return d


def rollback_dossier_version(
    dossier_id: str, version_id: str, *, dossiers_dir: Path | None = None, expected_revision: int | None = None,
) -> dict[str, Any]:
    d = load_dossier(dossier_id, dossiers_dir=dossiers_dir, expected_revision=expected_revision)
    restore_version(d, version_id)
    save_dossier(d, dossiers_dir=dossiers_dir)
    return d


def restore_version(d: dict[str, Any], version_id: str) -> None:
    """将档案当前生效指针切回指定版本并同步工作副本（零假版本号，保留后续枝梢随时可切回）。"""
    _normalize_direction_versions(d)
    ver = next((v for v in d.get("versions") or [] if isinstance(v, dict) and v.get("version_id") == version_id), None)
    if not ver:
        raise KeyError(f"未找到版本记录: {version_id}")
    d["formal_markdown"] = str(ver.get("formal_markdown") or "")
    d["manuscript_needs_review"] = False
    d["structured_draft"] = json.loads(json.dumps(ver.get("structured_draft") or {}, ensure_ascii=False))
    d["event_graph"] = json.loads(json.dumps(ver.get("event_graph"), ensure_ascii=False))
    if "combat_enabled" in ver:
        d["combat_enabled"] = ver["combat_enabled"]
    if "life_tier" in ver:
        d["life_tier"] = ver["life_tier"]
    for key in GUARDRAIL_FIELDS:
        d[key] = deepcopy(ver.get(key) or [])
    for key in _VERSIONED_WORLDBOOK_FIELDS:
        if key in ver:
            d[key] = deepcopy(ver[key])
        else:
            d.pop(key, None)
    if isinstance(ver.get("preflight"), dict):
        d["latest_preflight"] = deepcopy(ver["preflight"])
    d["active_version_id"] = version_id
    _normalize_direction_versions(d)


def _summarize_version_snapshot_panel(ver: dict[str, Any]) -> dict[str, Any]:
    """提取版本快照的关键设定与战斗面板/事件图轻量摘要，供只读预览使用。"""
    draft = ver.get("structured_draft") if isinstance(ver.get("structured_draft"), dict) else {}
    event_graph = ver.get("event_graph") if isinstance(ver.get("event_graph"), dict) else None
    summary: dict[str, Any] = {
        "hasCombat": bool(ver.get("combat_enabled") or draft),
        "hasEventGraph": bool(event_graph),
        "lifeTier": ver.get("life_tier") or draft.get("lifeTier") or draft.get("生命层级"),
        "level": draft.get("level") or draft.get("等级"),
        "attributes": deepcopy(draft.get("attributes") or draft.get("属性") or {}),
        "resources": deepcopy(draft.get("resources") or draft.get("资源") or {}),
        "skillCount": len(draft.get("skills") or draft.get("技能") or []) if isinstance(draft.get("skills") or draft.get("技能"), list) else 0,
        "equipmentCount": len(draft.get("equipment") or draft.get("gears") or draft.get("装备") or []) if isinstance(draft.get("equipment") or draft.get("gears") or draft.get("装备"), list) else 0,
        "ascensionCount": len(draft.get("ascensions") or []) if isinstance(draft.get("ascensions"), list) else 0,
    }
    if event_graph is not None:
        nodes = event_graph.get("nodes") if isinstance(event_graph.get("nodes"), list) else []
        edges = event_graph.get("edges") if isinstance(event_graph.get("edges"), list) else []
        summary["eventNodeCount"] = len(nodes)
        summary["eventEdgeCount"] = len(edges)
    return summary


def get_dossier_version_snapshot(
    dossier_id: str,
    version_id: str,
    *,
    branch_id: str = "main",
    dossiers_dir: Path | None = None,
) -> dict[str, Any]:
    """只读读取角色或事件档案任意历史版本的完整正文、构筑/事件图与面板摘要。"""
    dossier = load_dossier(dossier_id, dossiers_dir=dossiers_dir)
    clean_branch = str(branch_id or "main").strip() or "main"
    if clean_branch == "main":
        direction = dossier
    else:
        branches = dossier.get("branches") or {}
        if clean_branch not in branches or not isinstance(branches[clean_branch], dict):
            raise FileNotFoundError(f"找不到分支: {clean_branch}")
        direction = branches[clean_branch]
    _normalize_direction_versions(direction)
    versions = direction.get("versions") or []
    labels = dossier_version_labels(direction)
    active_vid = active_dossier_version_id(direction)
    for item, label in zip(versions, labels):
        if isinstance(item, dict) and item.get("version_id") == version_id:
            return {
                "dossier_id": dossier["dossier_id"],
                "branch_id": clean_branch,
                "name": dossier.get("name") or DEFAULT_CHARACTER_DRAFT_NAME,
                "version_id": item["version_id"],
                "edit_version": label,
                "parent_version_id": item.get("parent_version_id"),
                "active_version_id": active_vid,
                "is_active": item["version_id"] == active_vid,
                "created_at": item.get("created_at") or "",
                "reason": item.get("reason") or "",
                "formal_markdown": str(item.get("formal_markdown") or ""),
                "structured_draft": deepcopy(item.get("structured_draft") or {}),
                "event_graph": deepcopy(item.get("event_graph")),
                "combat_enabled": bool(item.get("combat_enabled")),
                "worldbook_fields": deepcopy(item.get("worldbook_fields")) if "worldbook_fields" in item else None,
                "template_spec": deepcopy(item.get("template_spec")) if "template_spec" in item else None,
                "preflight": deepcopy(item.get("preflight")) if isinstance(item.get("preflight"), dict) else None,
                "panel_summary": _summarize_version_snapshot_panel(item),
            }
    raise FileNotFoundError(f"未找到历史版本: {version_id}")


def render_confirmed_facts_markdown(dossier: dict[str, Any]) -> str:
    """兼容兜底：返回当前正文或基础标题摘要（不再读取已下线的 confirmed_facts）。"""
    formal = str(dossier.get("formal_markdown") or "").strip()
    if formal:
        return formal
    lines = [f"# {dossier.get('name') or DEFAULT_CHARACTER_DRAFT_NAME}"]
    if dossier.get("tagline"):
        lines.append(f"> {dossier['tagline']}")
    return "\n".join(lines).strip()


def build_dossier_context_bundle(
    dossier_id: str,
    user_message: str,
    *,
    focus_stage: str = "free",
    auto_retrieve: bool = True,
    dossiers_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """根据当前档案正文、构筑草稿、世界书按需检索与分阶段规范拼装统一上下文包。"""
    d = load_dossier(dossier_id, dossiers_dir=dossiers_dir)
    rule_pack = build_stage_rule_pack(
        focus_stage=focus_stage,
        include_combat=bool(d.get("combat_enabled") or d.get("structured_draft")),
        standalone_generic=bool(d.get("standalone_generic", True)),
        reference_entry_uid=d.get("reference_entry_uid"),
        db_path=db_path,
    )

    retrieved: list[dict[str, Any]] = []
    if auto_retrieve and str(user_message or "").strip():
        query_seed = str(user_message).strip()
        if d.get("name") and d["name"] not in {DEFAULT_CHARACTER_DRAFT_NAME, DEFAULT_EVENT_DRAFT_NAME, "未命名新角色"} and d["name"] not in query_seed:
            query_seed = f"{d['name']} {query_seed}"
        retrieved = search_local_knowledge(query_seed, limit=4)

    parts: list[str] = [rule_pack["rules_text"], "", f"【当前角色档案：{d['name']}】"]
    if d.get("tagline"):
        parts.append(f"定位简介：{d['tagline']}")

    if d.get("formal_markdown"):
        parts.append(f"\n【当前正式条目文稿（若需局部修改请以此为底稿）】\n{d['formal_markdown'][:4000]}")
    else:
        parts.append("\n【当前正文状态】尚未起草人物正文，可根据讨论直接起草或先设计战斗构筑。")

    if d.get("structured_draft"):
        draft_preview = json.dumps(d["structured_draft"], ensure_ascii=False)[:2000]
        parts.append(f"\n【当前结构化战斗构筑】\n{draft_preview}")

    if d.get("event_graph"):
        event_preview_str = json.dumps(d["event_graph"], ensure_ascii=False)[:2000]
        parts.append(f"\n【当前事件结构图】\n{event_preview_str}")

    if retrieved:
        parts.append("\n【本地世界书/DLC/聊天自动检索参考】")
        for hit in retrieved:
            parts.append(f"- [{hit['source_label']}] {hit['title']}：{hit['excerpt']}")

    history = d.get("messages") or []
    if history:
        parts.append("\n【近期创作对话摘录】")
        for msg in history[-8:]:
            who = "用户" if msg.get("role") == "user" else "AI"
            parts.append(f"{who}：{str(msg.get('content') or '')[:800]}")

    parts.append(f"\n【本轮用户输入】\n{user_message.strip()}")
    full_prompt = "\n".join(parts)

    return {
        "dossier_id": d["dossier_id"],
        "protocol_version": rule_pack["protocol_version"],
        "loaded_modules": rule_pack["loaded_modules"],
        "retrieved_refs": retrieved,
        "image_paths": [],
        "full_prompt": full_prompt,
    }


def export_dossier_output(
    dossier_id: str,
    *,
    fmt: str = "markdown",
    dossiers_dir: Path | None = None,
    db_path: Path | None = None,
    patches_dir: Path | None = None,
) -> dict[str, Any]:
    """按用户需要输出纯文本、Markdown、安全 EJS、独立 JSON 或提交到补丁审批箱。"""
    d = load_dossier(dossier_id, dossiers_dir=dossiers_dir)
    return build_dossier_output(d, fmt=fmt, db_path=db_path, patches_dir=patches_dir)


def build_dossier_output(
    d: dict[str, Any], *, fmt: str = "markdown", db_path: Path | None = None, patches_dir: Path | None = None,
) -> dict[str, Any]:
    from src.domain.dossier.dossier_worldbook import synthesize_entry_skeleton

    md_text = str(d.get("formal_markdown") or "").strip()
    if not md_text and d.get("structured_draft"):
        md_text = synthesize_entry_skeleton(d, d)
    if not md_text:
        md_text = render_confirmed_facts_markdown(d)
    f = str(fmt or "markdown").lower().strip()

    if f in ("txt", "markdown", "md"):
        return {
            "format": f,
            "filename": f"{d['name']}.{'txt' if f == 'txt' else 'md'}",
            "content": md_text,
        }

    base_struct = dict(d.get("structured_draft") or {})
    base_struct.setdefault("name", d["name"])
    base_struct.setdefault("mainContent", md_text)
    if not d.get("combat_enabled") and not d.get("structured_draft"):
        base_struct["skills"] = []
        base_struct["gears"] = []
        base_struct["items"] = []
        base_struct["assets"] = []
        base_struct["stairType"] = "无"

    clean_char = sanitize_ai_character_payload(base_struct)
    ejs = generate_safe_character_ejs(clean_char)

    if f == "ejs":
        return {
            "format": "ejs",
            "filename": f"{clean_char['name']}_safe.ejs.txt",
            "content": ejs,
            "char_payload": clean_char,
        }

    wb = build_standalone_character_worldbook(clean_char, ejs)
    if f == "json":
        return {
            "format": "json",
            "filename": f"{clean_char['name']}_独立世界书.json",
            "content": json.dumps(wb, ensure_ascii=False, indent=2),
            "worldbook": wb,
        }

    if f == "patch":
        patch_path = create_new_entry_patch(
            comment=clean_char.get("comment") or f"人物：{clean_char['name']}",
            content=ejs,
            keys=clean_char.get("keys") or [clean_char["name"]],
            entry_type="角色/NPC",
            rationale=f"从角色档案「{clean_char['name']}」整理导出为新建条目补丁",
            db_path=db_path,
            patches_dir=patches_dir or PATCHES_DIR,
            proposed_by="character_dossier",
        )
        return {
            "format": "patch",
            "patch_path": str(patch_path),
            "patch_id": patch_path.stem,
            "content": ejs,
        }

    raise ValueError(f"不支持的导出格式: {fmt}")
