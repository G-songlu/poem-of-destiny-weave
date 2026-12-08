"""跨书现装扩展出处索引与智能聚合（纯只读）。

严格遵守项目红线：
1. 所有世界书与官方原卡 PNG 全程严格只读，不写入真实用户目录；
2. 严禁执行任何第三方 EJS；
3. 出处排序与展示统一对齐「原创 → 工坊 → 官方」（兼容历史 `manual_dlc` 键平滑并入工坊展示），
   绝不把官方早期共创扩展误判为第三方工坊扩展，也绝不误伤 `[命定系统]`、`[势力]` 等合法扩展分类。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.core.safety import entry_name, get_source_paths, load_config, sha256_text
from src.core.worldbook_discovery import attached_content_paths, read_worldbook
from src.domain.asset_index import expansion_files, iter_dossiers, read_json, service_source_paths
from src.domain.character.independent_oc import _EXTRA_FIELDS as WORKSHOP_EXTRA_FIELDS
from src.domain.expansion.directives import parse_expansion_directives
from src.domain.knowledge_base import classify_role_tagged_entry
from src.protocol.workshop_identity import _MARKER as WORKSHOP_META_MARKER_RE, _markers as extract_workshop_markers

ORIGIN_WORKSHOP_DLC = "workshop_dlc"
ORIGIN_LOCAL_ORIGINAL = "local_original"
ORIGIN_OFFICIAL_EMBEDDED = "official_embedded"
ORIGIN_MANUAL_DLC = "manual_dlc"

ORIGIN_LABELS: dict[str, str] = {
    ORIGIN_LOCAL_ORIGINAL: "原创",
    ORIGIN_WORKSHOP_DLC: "工坊",
    ORIGIN_OFFICIAL_EMBEDDED: "官方",
    ORIGIN_MANUAL_DLC: "工坊",
}

_ORIGIN_SORT_ORDER: dict[str, int] = {
    ORIGIN_LOCAL_ORIGINAL: 0,
    ORIGIN_WORKSHOP_DLC: 1,
    ORIGIN_MANUAL_DLC: 1,
    ORIGIN_OFFICIAL_EMBEDDED: 2,
}

_ROLE_PRIORITY: dict[str, int] = {
    "official_worldbook": 0,
    "candlc_framework": 1,
    "primary_dlc": 2,
    "bound_worldbook": 3,
}

_EXTENSION_CATEGORIES: frozenset[str] = frozenset(
    {
        "扩展",
        "种族",
        "世界设定",
        "势力",
        "组织",
        "冒险区域",
        "产业",
        "怪物生态",
        "额外设定",
        "变量",
        "控制",
        "命定系统",
        "快捷功能",
    }
)

_RACE_COLLECTION_TITLES: dict[str, str] = {
    ORIGIN_OFFICIAL_EMBEDDED: "官方自带种族扩展",
    ORIGIN_WORKSHOP_DLC: "工坊单独种族扩展",
    ORIGIN_LOCAL_ORIGINAL: "本地原创种族扩展",
    ORIGIN_MANUAL_DLC: "手动挂载种族扩展",
}

_WS_TAG_HEAD_RE = re.compile(r"^\s*(?:[\[［]\s*WS\s*[\]］]\s*)+", re.IGNORECASE)
_WS_TAG_AFTER_DLC_RE = re.compile(
    r"^(\s*[\[［]\s*DLC\s*[\]］]\s*(?:[\[［][^\]］\r\n]+[\]］]\s*){1,2})(?:[\[［]\s*WS\s*[\]］]\s*)+",
    re.IGNORECASE,
)
_WS_TAG_ANY_HEAD_BRACKET_RE = re.compile(r"[\[［]\s*WS\s*[\]］]", re.IGNORECASE)
_HEAD_BRACKET_SCAN_RE = re.compile(r"\s*[\[［]([^\]］\r\n]+)[\]］]")
_TRAILING_PAREN_NOTE_RE = re.compile(r"\s*[（(][^()（）]{1,160}[)）]\s*$")
_VERSION_MARKER_RE = re.compile(r"^【?\s*版本标记\s*】?")
_STUDIO_EXPORT_MARKER_RE = re.compile(
    r"mingding[-_ ]?dlc[-_ ]?studio|命定织谱(?:导出|原创|自建)",
    re.IGNORECASE,
)
_RACE_BRACKET_PREFIX_RE = re.compile(r"^种族[-—·:：\s]+(.+)$")
_WORKSHOP_BODY_BLOCK_RE = re.compile(
    r"<%#\s*poem-workshop-meta:v1-start[\s\S]*?poem-workshop-meta:v1-end\s*%>(?:\r?\n){0,2}"
)
_WORKSHOP_BODY_FRAG_RE = re.compile(r"poem-workshop-meta:", re.IGNORECASE)
_EVENT_TAG_RE = re.compile(r"[\[【]事件(?:链)?[\]】]")


def _norm_key(text: str) -> str:
    return re.sub(r"[\s·•・\-_—–：:()（）\[\]【】《》<>]+", "", str(text or "")).casefold()


def _strip_paren_notes(text: str) -> str:
    cleaned = str(text or "").strip()
    while True:
        updated = _TRAILING_PAREN_NOTE_RE.sub("", cleaned).strip()
        if not updated or updated == cleaned:
            break
        cleaned = updated
    return cleaned


def strip_ws_prefix(title: str) -> str:
    """彻底剥离条目标题中的 `[WS]` 前缀（含多重 `[WS][WS]` 与 `[DLC][分类][WS]`），同时保留合法 `[DLC][...]` 前缀。"""
    raw = str(title or "").strip()
    if not raw:
        return ""
    cleaned = _WS_TAG_HEAD_RE.sub("", raw).strip()
    while True:
        updated = _WS_TAG_AFTER_DLC_RE.sub(r"\1", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = _WS_TAG_HEAD_RE.sub("", cleaned).strip()
    return cleaned


def has_ws_prefix(title: str) -> bool:
    """检测条目标题头部方括号前缀中是否包含 `[WS]` / `［WS］`。"""
    raw = str(title or "").strip()
    pos = 0
    while True:
        match = _HEAD_BRACKET_SCAN_RE.match(raw, pos)
        if not match:
            break
        if match.group(1).strip().casefold() == "ws":
            return True
        pos = match.end()
    return False


def _entry_extra(entry: Mapping[str, Any]) -> dict[str, Any]:
    val = entry.get("extra")
    return val if isinstance(val, dict) else {}


def _entry_extensions(entry: Mapping[str, Any]) -> dict[str, Any]:
    val = entry.get("extensions")
    return val if isinstance(val, dict) else {}


def strip_entry_workshop_markers(
    entry: Mapping[str, Any],
    *,
    strip_body_meta: bool = True,
) -> dict[str, Any]:
    """返回彻底剥离 `[WS]` 前缀、`cw_*` / `fate_project_name` 及可选正文 `poem-workshop-meta` 的干净条目副本。

    严格保留非 `[WS]` 合法前缀（如 `[DLC][角色]` / `[DLC][扩展]` / `[!旧条]` / `[>目标]`）。
    """
    cleaned: dict[str, Any] = dict(entry)
    for field in ("comment", "name"):
        val = cleaned.get(field)
        if isinstance(val, str) and val.strip():
            cleaned[field] = strip_ws_prefix(val)

    for box_field in ("extra", "extensions"):
        box = cleaned.get(box_field)
        if isinstance(box, Mapping):
            kept = {
                k: v
                for k, v in box.items()
                if str(k) not in WORKSHOP_EXTRA_FIELDS
                and not str(k).startswith("cw_")
                and str(k) != "fate_project_name"
            }
            if kept:
                cleaned[box_field] = kept
            else:
                cleaned.pop(box_field, None)

    for key in tuple(cleaned):
        k = str(key)
        if k.startswith("cw_") or k == "fate_project_name":
            cleaned.pop(key, None)

    if strip_body_meta and isinstance(cleaned.get("content"), str):
        content = cleaned["content"]
        stripped = _WORKSHOP_BODY_BLOCK_RE.sub("", content)
        if stripped != content:
            cleaned["content"] = stripped.lstrip("\r\n") if content.startswith("<%#") else stripped

    return cleaned


def has_workshop_metadata(entry: Mapping[str, Any]) -> bool:
    """检测条目是否携带创意工坊元数据（`extra.cw_*` / `extensions.cw_*` / 顶层 `cw_*` / `poem-workshop-meta`）。"""
    extra = _entry_extra(entry)
    extensions = _entry_extensions(entry)
    for box in (extra, extensions):
        for key in box:
            k = str(key)
            if k in WORKSHOP_EXTRA_FIELDS or k.startswith("cw_") or k == "fate_project_name":
                return True
    for key in entry:
        k = str(key)
        if k.startswith("cw_") or k == "fate_project_name":
            return True
    content = str(entry.get("content") or "")
    if WORKSHOP_META_MARKER_RE.search(content) or _WORKSHOP_BODY_FRAG_RE.search(content):
        return True
    return False


def extract_workshop_project(entry: Mapping[str, Any]) -> tuple[str, str]:
    """提取条目的 `(cw_project_id, cw_project_name_display)`（优先 `extra`，其次正文元数据头）。"""
    extra = _entry_extra(entry)
    proj_id = str(extra.get("cw_project_id") or "").strip()
    proj_name = str(extra.get("cw_project_name_display") or extra.get("fate_project_name") or "").strip()
    if proj_id and proj_name:
        return proj_id, proj_name
    content = str(entry.get("content") or "")
    for block in extract_workshop_markers(content):
        if not proj_id:
            proj_id = str(block.get("cw_project_id") or "").strip()
        if not proj_name:
            proj_name = str(block.get("cw_project_name_display") or "").strip()
        if proj_id and proj_name:
            break
    return proj_id, proj_name


def is_entry_disabled(entry: Mapping[str, Any]) -> bool:
    """统一解析酒馆世界书条目的启停状态（兼容 `disable` 与 CCv3 `enabled`）。"""
    if "disable" in entry and entry["disable"] is not None:
        return bool(entry["disable"])
    if "enabled" in entry and entry["enabled"] is not None:
        return not bool(entry["enabled"])
    return False


def _infer_role_from_path(path: Path) -> str:
    suffix = path.suffix.casefold()
    stem = path.stem.casefold()
    if suffix == ".png":
        return "official_worldbook"
    if stem.startswith("世界书") or "命定之诗与黄昏之歌" in path.stem:
        return "official_worldbook"
    if stem.startswith("candlc") or "更复杂与全面的战斗协议" in path.stem:
        return "candlc_framework"
    if stem.startswith("dlc"):
        return "primary_dlc"
    return "bound_worldbook"


def _extract_entries_from_wb(wb: Any) -> list[dict[str, Any]]:
    if isinstance(wb, list):
        return [row for row in wb if isinstance(row, dict)]
    if isinstance(wb, Mapping):
        entries = wb.get("entries")
        if isinstance(entries, Mapping):
            return [row for row in entries.values() if isinstance(row, dict)]
        if isinstance(entries, list):
            return [row for row in entries if isinstance(row, dict)]
    return []


def _collect_books(
    *,
    service: Any = None,
    source_paths: Mapping[str, Any] | None = None,
    books: Sequence[Any] | Path | str | None = None,
    config: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """收集全部只读挂载世界书，按物理文件去重并保留最高语义角色。"""
    collected: list[dict[str, Any]] = []

    if books is not None:
        raw_items = [books] if isinstance(books, (str, Path, Mapping)) else list(books)
        for item in raw_items:
            if isinstance(item, (str, Path)):
                path = Path(item)
                if path.is_file():
                    collected.append(
                        {
                            "role": _infer_role_from_path(path),
                            "path": path,
                            "filename": path.name,
                            "scoped": False,
                            "entries": None,
                            "origin_hint": None,
                        }
                    )
            elif isinstance(item, tuple) and len(item) == 2:
                role, target = item
                path = Path(target)
                if path.is_file():
                    collected.append(
                        {
                            "role": str(role),
                            "path": path,
                            "filename": path.name,
                            "scoped": str(role) == "bound_worldbook",
                            "entries": None,
                            "origin_hint": None,
                        }
                    )
            elif isinstance(item, tuple) and len(item) == 3:
                role, name_or_path, entries_or_scoped = item
                if isinstance(entries_or_scoped, bool):
                    path = Path(name_or_path)
                    if path.is_file():
                        collected.append(
                            {
                                "role": str(role),
                                "path": path,
                                "filename": path.name,
                                "scoped": entries_or_scoped,
                                "entries": None,
                                "origin_hint": None,
                            }
                        )
                else:
                    filename = Path(name_or_path).name if isinstance(name_or_path, Path) else str(name_or_path)
                    collected.append(
                        {
                            "role": str(role),
                            "path": None,
                            "filename": filename,
                            "scoped": str(role) == "bound_worldbook",
                            "entries": _extract_entries_from_wb(entries_or_scoped),
                            "origin_hint": None,
                        }
                    )
            elif isinstance(item, Mapping):
                path_val = item.get("path")
                path = Path(path_val) if path_val else None
                role = str(item.get("role") or (_infer_role_from_path(path) if path else "bound_worldbook"))
                filename = str(item.get("filename") or (path.name if path else "worldbook.json"))
                entries = _extract_entries_from_wb(item.get("entries")) if item.get("entries") is not None else None
                if entries is not None or (path is not None and path.is_file()):
                    collected.append(
                        {
                            "role": role,
                            "path": path,
                            "filename": filename,
                            "scoped": bool(item.get("scoped", role == "bound_worldbook")),
                            "entries": entries,
                            "origin_hint": item.get("originHint") or item.get("origin_hint"),
                        }
                    )
        return _dedupe_and_load_books(collected)

    cfg = config
    if cfg is None and service is not None:
        cfg = getattr(getattr(service, "dossiers", None), "protocol_config", None)
    if cfg is None:
        cfg = load_config()

    paths_map: dict[str, Any] = {}
    if source_paths is not None:
        paths_map.update(source_paths)
    elif service is not None:
        paths_map.update(service_source_paths(service, paths=get_source_paths(cfg)))
    else:
        paths_map.update(get_source_paths(cfg))

    for role in ("official_worldbook", "candlc_framework", "primary_dlc", "bound_worldbook"):
        target = paths_map.get(role)
        if target is None:
            continue
        targets = [target] if isinstance(target, (str, Path)) else list(target)
        for p in targets:
            if not isinstance(p, (str, Path)):
                continue
            path = Path(p)
            if path.is_file():
                collected.append(
                    {
                        "role": role,
                        "path": path,
                        "filename": path.name,
                        "scoped": role == "bound_worldbook",
                        "entries": None,
                        "origin_hint": None,
                    }
                )

    extra_bound = paths_map.get("bound_worldbooks")
    if isinstance(extra_bound, Sequence) and not isinstance(extra_bound, (str, bytes)):
        for p in extra_bound:
            if not isinstance(p, (str, Path)):
                continue
            path = Path(p)
            if path.is_file():
                collected.append(
                    {
                        "role": "bound_worldbook",
                        "path": path,
                        "filename": path.name,
                        "scoped": True,
                        "entries": None,
                        "origin_hint": None,
                    }
                )

    if service is not None and hasattr(service, "character_books"):
        try:
            _, char_books = service.character_books()
            for role, path, scoped in char_books:
                if role in {"official_worldbook", "candlc_framework", "primary_dlc", "bound_worldbook"} and Path(path).is_file():
                    collected.append(
                        {
                            "role": role,
                            "path": Path(path),
                            "filename": Path(path).name,
                            "scoped": bool(scoped),
                            "entries": None,
                            "origin_hint": None,
                        }
                    )
        except (OSError, ValueError, RuntimeError):
            pass
    elif cfg and source_paths is None:
        try:
            for path in attached_content_paths(cfg):
                if Path(path).is_file():
                    collected.append(
                        {
                            "role": "bound_worldbook",
                            "path": Path(path),
                            "filename": Path(path).name,
                            "scoped": True,
                            "entries": None,
                            "origin_hint": None,
                        }
                    )
        except (OSError, ValueError):
            pass

    return _dedupe_and_load_books(collected)


def collect_bound_worldbook_paths(
    source_paths: Mapping[str, Any] | None = None,
    *,
    service: Any = None,
    config: Mapping[str, Any] | None = None,
) -> list[Path]:
    """收集全部已挂载的独立第三方世界书路径（按物理文件去重，排除已登记的官方/canDLC/主 DLC）。"""
    excluded: set[Path] = set()
    candidates: list[Path] = []

    def _norm(p: Path) -> Path:
        try:
            return p.resolve()
        except OSError:
            return p

    if source_paths is not None:
        for base_role in ("official_worldbook", "candlc_framework", "primary_dlc"):
            raw = source_paths.get(base_role)
            if isinstance(raw, (str, Path)):
                excluded.add(_norm(Path(raw)))
        for key in ("bound_worldbook", "bound_worldbooks"):
            raw = source_paths.get(key)
            if raw is None:
                continue
            items = [raw] if isinstance(raw, (str, Path)) else (list(raw) if isinstance(raw, Sequence) else [])
            for item in items:
                if isinstance(item, (str, Path)):
                    p = Path(item)
                    if p.is_file():
                        candidates.append(p)

    if service is not None and hasattr(service, "character_books"):
        try:
            _, char_books = service.character_books()
            for role, path, _ in char_books:
                p = Path(path)
                if role in {"official_worldbook", "candlc_framework", "primary_dlc"}:
                    excluded.add(_norm(p))
                elif role == "bound_worldbook" and p.is_file():
                    candidates.append(p)
        except (OSError, ValueError, RuntimeError):
            pass
    elif source_paths is None:
        cfg = config
        if cfg is None:
            try:
                cfg = load_config()
            except (OSError, ValueError):
                cfg = None
        if cfg is not None:
            try:
                for p in attached_content_paths(cfg):
                    path = Path(p)
                    if path.is_file():
                        candidates.append(path)
            except (OSError, ValueError):
                pass

    seen: set[Path] = set()
    out: list[Path] = []
    for p in candidates:
        key = _norm(p)
        if key in excluded or key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out


def _dedupe_and_load_books(raw_books: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in raw_books:
        path = item["path"]
        if path is not None:
            try:
                key = f"path::{path.resolve()}"
            except OSError:
                key = f"path::{path}"
        else:
            key = f"mem::{item['role']}::{item['filename']}::{id(item['entries'])}"

        existing = by_key.get(key)
        if existing is None:
            by_key[key] = item
            order.append(key)
        else:
            old_rank = _ROLE_PRIORITY.get(existing["role"], 99)
            new_rank = _ROLE_PRIORITY.get(item["role"], 99)
            if new_rank < old_rank:
                by_key[key] = item

    loaded: list[dict[str, Any]] = []
    for key in order:
        item = by_key[key]
        entries = item["entries"]
        if entries is None and item["path"] is not None:
            try:
                wb = read_worldbook(item["path"])
                entries = _extract_entries_from_wb(wb)
            except (OSError, ValueError):
                continue
        loaded.append({**item, "book_key": key, "entries": entries or []})
    return loaded


def _collect_local_original_signals(
    *,
    service: Any = None,
    config: Mapping[str, Any] | None = None,
    dossiers_dir: Path | None = None,
    expansions_dir: Path | None = None,
) -> dict[str, set[str]]:
    """只读采集本地原创识别信号（保护 OC 名、本地草稿绑定引用、本地扩展草案名与条目标题）。"""
    cfg = config
    if cfg is None and service is not None:
        cfg = getattr(getattr(service, "dossiers", None), "protocol_config", None)
    if cfg is None:
        cfg = load_config()

    protected_names: set[str] = set()
    protected_cfg = cfg.get("protected_oc") if isinstance(cfg, Mapping) else None
    if isinstance(protected_cfg, Mapping):
        for name in protected_cfg.get("protected_names") or ():
            norm = _norm_key(str(name))
            if norm:
                protected_names.add(norm)

    authored_refs: set[tuple[str, str]] = set()
    if isinstance(cfg, Mapping):
        for row in cfg.get("character_authorship") or ():
            if isinstance(row, Mapping) and row.get("source") and row.get("uid") is not None:
                authored_refs.add((str(row["source"]), str(row["uid"])))

    dossier_refs: set[str] = set()
    d_dir = dossiers_dir
    if d_dir is None and service is not None and hasattr(service, "dossiers"):
        d_dir = getattr(service.dossiers, "dossiers_dir", None)
    if d_dir is not None and Path(d_dir).is_dir():
        for dossier in iter_dossiers(dossiers_dir=Path(d_dir)):
            for ref in (
                (dossier.get("tavern_binding") or {}).get("ref"),
                dossier.get("origin_source_ref"),
            ):
                if isinstance(ref, str) and ref.strip():
                    dossier_refs.add(ref.strip())

    draft_pack_names: set[str] = set()
    draft_entry_titles: set[str] = set()
    e_dir = expansions_dir
    if e_dir is None and d_dir is not None:
        candidate = Path(d_dir).parent / "expansions"
        if candidate.is_dir():
            e_dir = candidate
    if e_dir is not None and Path(e_dir).is_dir():
        for path in expansion_files(Path(e_dir)):
            try:
                draft = read_json(path, encoding="utf-8")
            except (OSError, ValueError):
                continue
            if not isinstance(draft, dict):
                continue
            name_norm = _norm_key(str(draft.get("name") or ""))
            if name_norm:
                draft_pack_names.add(name_norm)
            for row in draft.get("entries") or ():
                if isinstance(row, dict):
                    title_norm = _norm_key(str(row.get("comment") or ""))
                    if title_norm:
                        draft_entry_titles.add(title_norm)

    return {
        "protected_names": protected_names,
        "authored_refs": authored_refs,
        "dossier_refs": dossier_refs,
        "draft_pack_names": draft_pack_names,
        "draft_entry_titles": draft_entry_titles,
    }


def _has_studio_original_marker(entry: Mapping[str, Any]) -> bool:
    extra = _entry_extra(entry)
    extensions = _entry_extensions(entry)
    for box in (entry, extra, extensions):
        for key in ("exported_by", "exportedBy", "studio_origin", "studioOrigin", "generator", "source", "origin_kind", "originKind"):
            val = str(box.get(key) or "").strip()
            if not val:
                continue
            low = val.casefold()
            if low in {"local_original", "mingding-dlc-studio", "mingding_dlc_studio", "mingding_studio"}:
                return True
            if _STUDIO_EXPORT_MARKER_RE.search(val):
                return True
        if str(box.get("origin_type") or box.get("originType") or "").strip().casefold() in {"original", "local_original", "完全原创"}:
            return True
    content = str(entry.get("content") or "")
    if _STUDIO_EXPORT_MARKER_RE.search(content):
        return True
    return False


def _detect_local_original(
    entry: Mapping[str, Any],
    *,
    title: str,
    subpack_name: str,
    book_role: str,
    book_stem: str,
    uid_str: str,
    source_ref: str,
    book_origin_hint: str | None,
    signals: dict[str, set[Any]],
) -> bool:
    if book_origin_hint == ORIGIN_LOCAL_ORIGINAL:
        return True
    if _has_studio_original_marker(entry):
        return True
    if source_ref in signals["dossier_refs"] or f"{book_role}:uid:{uid_str}" in signals["dossier_refs"]:
        return True
    if (book_role, uid_str) in signals["authored_refs"]:
        return True
    title_norm = _norm_key(title)
    subpack_norm = _norm_key(subpack_name)
    stem_norm = _norm_key(book_stem)
    if title_norm and title_norm in signals["draft_entry_titles"]:
        return True
    if subpack_norm and subpack_norm in signals["draft_pack_names"]:
        return True
    if book_role != "official_worldbook" and stem_norm and stem_norm in signals["draft_pack_names"]:
        return True
    # 命中保护 OC 名称（用于玩家无 [WS] 的本地原创扩展/角色关联条目）
    protected = signals["protected_names"]
    if protected:
        clean_tail = _norm_key(entry_name(title))
        for pname in protected:
            if pname and (pname == clean_tail or (subpack_norm and pname == subpack_norm)):
                return True
    return False


def classify_origin_kind(
    entry: Mapping[str, Any],
    *,
    title: str,
    book_role: str,
    is_local_original: bool = False,
) -> str:
    """精确四元出处判定。

    1. `workshop_dlc`：跨全部世界书（含 `official_worldbook`），带 `[WS]` 或 `cw_*` / `poem-workshop-meta`；
    2. `local_original`：无 `[WS]` 且无工坊元数据，命中本地原创/保护 OC/本地草稿/创作台导出标记；
    3. `official_embedded`：位于 `official_worldbook` 且无 `[WS]`、无工坊元数据、非本地原创；
    4. `manual_dlc`：位于非官方独立扩展书、无 `[WS]`、无工坊元数据且非本地原创。
    """
    if has_ws_prefix(title) or has_workshop_metadata(entry):
        return ORIGIN_WORKSHOP_DLC
    if is_local_original:
        return ORIGIN_LOCAL_ORIGINAL
    if book_role == "official_worldbook":
        return ORIGIN_OFFICIAL_EMBEDDED
    return ORIGIN_MANUAL_DLC


def _extract_race_tag(parsed: Mapping[str, Any]) -> tuple[bool, str]:
    """判断是否为独立种族扩展条目并提取种族名。"""
    exp_name = str(parsed.get("expansion_name") or "").strip()
    if exp_name:
        m_exp = _RACE_BRACKET_PREFIX_RE.match(_strip_paren_notes(exp_name))
        if m_exp:
            return True, m_exp.group(1).strip()

    for bracket in parsed.get("all_brackets") or ():
        clean_b = _strip_paren_notes(str(bracket))
        m_b = _RACE_BRACKET_PREFIX_RE.match(clean_b)
        if m_b:
            return True, m_b.group(1).strip()

    if parsed.get("category") == "种族":
        if exp_name:
            return True, _strip_paren_notes(exp_name)
        tail = _strip_paren_notes(str(parsed.get("clean_tail_title") or parsed.get("tail_title") or ""))
        m_tail = _RACE_BRACKET_PREFIX_RE.match(tail)
        return True, (m_tail.group(1).strip() if m_tail else tail)

    return False, ""


def _classify_entry_role(
    entry: Mapping[str, Any],
    *,
    title: str,
    parsed: Mapping[str, Any],
    book_role: str,
    has_ws: bool,
    has_meta: bool,
    is_local_original: bool,
) -> str:
    """将单条世界书条目分流为 `'extension' | 'character' | 'event' | 'skip'`。"""
    content = str(entry.get("content") or "")
    cat = str(parsed.get("category") or "")
    is_race, _ = _extract_race_tag(parsed)

    if _VERSION_MARKER_RE.search(title) and not (parsed["has_dlc_prefix"] or has_ws or has_meta or cat == "扩展"):
        return "skip"

    if cat == "角色":
        role_kind = classify_role_tagged_entry(title, content)
        if role_kind == "character":
            return "character"
        if role_kind == "event":
            return "event"
        return "skip"

    if cat == "事件" or _EVENT_TAG_RE.search(title):
        return "event"

    # 普通 [本体] 条目绝不混入扩展（除非被混入了 [WS] 或工坊元数据）
    if parsed["has_official_prefix"] and not has_ws and not has_meta:
        return "skip"

    if is_race and (parsed["has_dlc_prefix"] or has_ws or has_meta or is_local_original or book_role != "official_worldbook"):
        return "extension"

    if cat in _EXTENSION_CATEGORIES and (
        parsed["has_dlc_prefix"] or has_ws or has_meta or is_local_original or book_role != "official_worldbook"
    ):
        return "extension"

    if book_role == "official_worldbook":
        if (has_ws or has_meta or is_local_original) and (title or content.strip()):
            return "extension"
        return "skip"

    # 非官方独立扩展书（如手动挂载 .json / canDLC / primary_dlc）中其余非空非角色非事件条目均为扩展条目
    if title or content.strip():
        return "extension"
    return "skip"


def _make_source_ref(book: Mapping[str, Any], uid_str: str) -> str:
    role = str(book["role"])
    if book["scoped"] or role == "bound_worldbook":
        return f"{role}:file:{book['filename']}:uid:{uid_str}"
    return f"{role}:uid:{uid_str}"


def _entry_summary_row(item: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "sourceRef": item["sourceRef"],
        "uid": item["uid"],
        "title": item["title"],
        "book": item["book"],
        "role": item["role"],
        "disable": item["disable"],
        "constant": item["constant"],
        "category": item["category"],
        "order": item["order"],
        "charCount": item["charCount"],
    }


def _entry_detail_row(item: Mapping[str, Any]) -> dict[str, Any]:
    content = item["content"]
    preview = re.sub(r"\s+", " ", content).strip()[:280]
    parsed = item["parsed"]
    return {
        **_entry_summary_row(item),
        "originKind": item["originKind"],
        "originLabel": ORIGIN_LABELS[item["originKind"]],
        "keys": list(item["keys"]),
        "keysecondary": list(item["keysecondary"]),
        "position": item["position"],
        "depth": item["depth"],
        "selective": item["selective"],
        "selectiveLogic": item["selectiveLogic"],
        "hasWsPrefix": item["hasWs"],
        "hasWorkshopMeta": item["hasMeta"],
        "workshopProject": item["workshopProjectName"] or None,
        "directives": {
            "disableTargets": list(parsed["disable_targets"]),
            "replaceTargets": list(parsed["replace_targets"]),
            "requireTargets": list(parsed["require_targets"]),
            "isEnableReplace": bool(parsed["is_enable_replace"]),
            "isMvuUpdate": bool(parsed["is_mvu_update"]),
        },
        "contentPreview": preview,
        "content": content,
    }


def _build_installed_catalog(
    *,
    service: Any = None,
    source_paths: Mapping[str, Any] | None = None,
    books: Sequence[Any] | Path | str | None = None,
    config: Mapping[str, Any] | None = None,
    dossiers_dir: Path | None = None,
    expansions_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    loaded_books = _collect_books(service=service, source_paths=source_paths, books=books, config=config)
    signals = _collect_local_original_signals(
        service=service,
        config=config,
        dossiers_dir=dossiers_dir,
        expansions_dir=expansions_dir,
    )

    extension_items: list[dict[str, Any]] = []
    character_records: list[dict[str, Any]] = []
    event_records: list[dict[str, Any]] = []
    scanned_books: list[dict[str, Any]] = []

    for book in loaded_books:
        role = str(book["role"])
        filename = str(book["filename"])
        book_stem = Path(filename).stem
        book_key = str(book["book_key"])
        book_entries = book["entries"]
        book_ext_count = 0

        for idx, raw in enumerate(book_entries):
            if not isinstance(raw, Mapping):
                continue
            title = str(raw.get("comment") or raw.get("name") or "").strip()
            content = str(raw.get("content") or "")
            raw_uid = raw.get("uid", idx)
            uid_str = str(raw_uid)
            uid_val: int | str = int(uid_str) if re.fullmatch(r"0|[1-9][0-9]*", uid_str) else uid_str
            source_ref = _make_source_ref(book, uid_str)

            parsed = parse_expansion_directives(title)
            ws_flag = has_ws_prefix(title)
            meta_flag = has_workshop_metadata(raw)
            proj_id, proj_name = extract_workshop_project(raw)
            is_race, race_name = _extract_race_tag(parsed)
            subpack_name = str(parsed.get("expansion_name") or "").strip()
            if not subpack_name and is_race and race_name:
                subpack_name = f"种族-{race_name}"

            local_orig = (
                False
                if (ws_flag or meta_flag)
                else _detect_local_original(
                    raw,
                    title=title,
                    subpack_name=subpack_name,
                    book_role=role,
                    book_stem=book_stem,
                    uid_str=uid_str,
                    source_ref=source_ref,
                    book_origin_hint=book.get("origin_hint"),
                    signals=signals,
                )
            )

            entry_role = _classify_entry_role(
                raw,
                title=title,
                parsed=parsed,
                book_role=role,
                has_ws=ws_flag,
                has_meta=meta_flag,
                is_local_original=local_orig,
            )

            if entry_role == "skip":
                continue

            disabled = is_entry_disabled(raw)
            if entry_role in ("character", "event"):
                rec = {
                    "dedupeKey": f"{book_key}::{uid_str}",
                    "sourceRef": source_ref,
                    "uid": uid_val,
                    "title": title,
                    "book": filename,
                    "role": role,
                    "disable": disabled,
                    "expNorm": _norm_key(parsed.get("expansion_name") or ""),
                    "expRaw": str(parsed.get("expansion_name") or "").strip(),
                    "requireNorms": {_norm_key(t) for t in parsed.get("require_targets") or () if _norm_key(t)},
                    "projectId": proj_id,
                    "projectNameNorm": _norm_key(proj_name),
                    "tailNorm": _norm_key(title),
                }
                if entry_role == "character":
                    character_records.append(rec)
                else:
                    event_records.append(rec)
                continue

            origin_kind = classify_origin_kind(
                raw,
                title=title,
                book_role=role,
                is_local_original=local_orig,
            )
            book_ext_count += 1
            keys = [str(k).strip() for k in (raw.get("key") or ()) if str(k).strip()]
            keysecondary = [str(k).strip() for k in (raw.get("keysecondary") or ()) if str(k).strip()]
            order_raw = raw.get("order")
            order_val = int(order_raw) if isinstance(order_raw, (int, float)) else 0
            pos_raw = raw.get("position")
            pos_val = int(pos_raw) if isinstance(pos_raw, (int, float)) else 0
            depth_raw = raw.get("depth")
            depth_val = int(depth_raw) if isinstance(depth_raw, (int, float)) else 4
            sel_logic_raw = raw.get("selectiveLogic")
            sel_logic_val = int(sel_logic_raw) if isinstance(sel_logic_raw, (int, float)) else 0

            extension_items.append(
                {
                    "sourceRef": source_ref,
                    "uid": uid_val,
                    "title": title or f"条目 #{uid_str}",
                    "book": filename,
                    "bookStem": book_stem,
                    "bookKey": book_key,
                    "role": role,
                    "originKind": origin_kind,
                    "disable": disabled,
                    "constant": bool(raw.get("constant")),
                    "category": str(parsed.get("category") or ("种族" if is_race else "扩展")),
                    "order": order_val,
                    "position": pos_val,
                    "depth": depth_val,
                    "selective": bool(raw.get("selective", True)),
                    "selectiveLogic": sel_logic_val,
                    "keys": keys,
                    "keysecondary": keysecondary,
                    "content": content,
                    "charCount": len(content),
                    "parsed": parsed,
                    "hasWs": ws_flag,
                    "hasMeta": meta_flag,
                    "workshopProjectId": proj_id,
                    "workshopProjectName": proj_name,
                    "subpackName": subpack_name,
                    "subpackNorm": _norm_key(subpack_name),
                    "isRace": is_race,
                    "raceName": race_name,
                }
            )

        scanned_books.append(
            {
                "role": role,
                "filename": filename,
                "entryCount": len(book_entries),
                "extensionEntryCount": book_ext_count,
            }
        )

    # 统计每本书有哪些子包名（用于区分合集书 vs 整本无第 3 段子包名的独立扩展书）
    book_subpack_sets: dict[str, set[str]] = defaultdict(set)
    subpack_counts: Counter[tuple[str, str]] = Counter()
    for item in extension_items:
        if item["subpackNorm"]:
            book_subpack_sets[item["bookKey"]].add(item["subpackNorm"])
            subpack_counts[(item["originKind"], item["subpackNorm"])] += 1

    # 智能聚合分桶
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in extension_items:
        origin_kind = item["originKind"]
        sub_name = item["subpackName"]
        sub_norm = item["subpackNorm"]
        is_single_race = item["isRace"] and (not sub_norm or subpack_counts[(origin_kind, sub_norm)] == 1)

        if is_single_race:
            bucket_key = ("race_collection", origin_kind, origin_kind)
            display_title = _RACE_COLLECTION_TITLES.get(origin_kind, "单独种族扩展")
            match_key = ""
        elif sub_norm:
            bucket_key = ("subpack", origin_kind, sub_norm)
            display_title = _strip_paren_notes(sub_name) or sub_name
            match_key = sub_norm
        else:
            # 无第 3 段子包名：
            # - candlc_framework 或整本无其他多子包的独立扩展书：按书名聚合；
            # - 多合集书（如 primary_dlc 含多个子包）若带有明确工坊项目名，按项目名聚合，否则按书名聚合。
            is_multi_subpack_anthology = (
                item["role"] in {"primary_dlc", "bound_worldbook"}
                and len(book_subpack_sets[item["bookKey"]]) >= 2
            )
            if is_multi_subpack_anthology and item["workshopProjectName"]:
                proj_title = item["workshopProjectName"]
                proj_norm = _norm_key(proj_title)
                bucket_key = ("project", origin_kind, proj_norm)
                display_title = proj_title
                match_key = proj_norm
            else:
                stem = item["bookStem"] or item["book"]
                stem_norm = _norm_key(stem)
                bucket_key = ("book", origin_kind, stem_norm)
                display_title = stem
                match_key = stem_norm

        bucket = grouped.get(bucket_key)
        if bucket is None:
            bucket = {
                "groupType": bucket_key[0],
                "originKind": origin_kind,
                "normKey": bucket_key[2],
                "title": display_title,
                "matchKeys": set(),
                "rawNames": set(),
                "projectIds": set(),
                "entries": [],
            }
            grouped[bucket_key] = bucket
        if match_key:
            bucket["matchKeys"].add(match_key)
        if bucket_key[0] == "subpack" and display_title:
            bucket["rawNames"].add(display_title)
        if bucket_key[0] == "subpack" and item["workshopProjectId"]:
            bucket["projectIds"].add(item["workshopProjectId"])
        elif bucket_key[0] == "project" and item["workshopProjectId"]:
            bucket["projectIds"].add(item["workshopProjectId"])
        bucket["entries"].append(item)

    # 仅在单个项目 ID 唯一指向该包时，用项目 ID 辅助关联角色/事件（防止合集书错绑）
    proj_id_pack_counts: Counter[str] = Counter()
    for bucket in grouped.values():
        for pid in bucket["projectIds"]:
            proj_id_pack_counts[pid] += 1

    packs: list[dict[str, Any]] = []
    for bucket_key, bucket in grouped.items():
        entries = bucket["entries"]
        entries.sort(key=lambda r: (r["book"], r["order"], str(r["uid"])))
        origin_kind = bucket["originKind"]
        group_type = bucket["groupType"]
        enabled_count = sum(1 for r in entries if not r["disable"])
        disabled_count = len(entries) - enabled_count

        if group_type == "race_collection":
            is_micro = True
            micro_category: str | None = "race_collection"
        elif len(entries) == 1:
            is_micro = True
            micro_category = "single_entry"
        else:
            is_micro = False
            micro_category = None

        books_list = list(dict.fromkeys(r["book"] for r in entries))
        roles_list = list(dict.fromkeys(r["role"] for r in entries))
        match_keys: set[str] = set(bucket["matchKeys"])
        raw_names: set[str] = set(bucket["rawNames"])
        unique_pids = {pid for pid in bucket["projectIds"] if proj_id_pack_counts[pid] == 1}

        related_chars = (
            _match_related_records(character_records, match_keys, raw_names, unique_pids)
            if group_type != "race_collection"
            else []
        )
        related_events = (
            _match_related_records(event_records, match_keys, raw_names, unique_pids)
            if group_type != "race_collection"
            else []
        )

        pack_seed = f"{origin_kind}:{group_type}:{bucket['normKey']}"
        pack_id = f"inst_{origin_kind}_{sha256_text(pack_seed)[:12]}"

        packs.append(
            {
                "packId": pack_id,
                "title": bucket["title"],
                "originKind": origin_kind,
                "originLabel": ORIGIN_LABELS[origin_kind],
                "groupType": group_type,
                "books": books_list,
                "bookRoles": roles_list,
                "entryCount": len(entries),
                "enabledCount": enabled_count,
                "disabledCount": disabled_count,
                "isMicro": is_micro,
                "microCategory": micro_category,
                "relatedCharacterCount": len(related_chars),
                "relatedEventCount": len(related_events),
                "_rawEntries": entries,
                "_relatedCharacters": related_chars,
                "_relatedEvents": related_events,
            }
        )

    packs.sort(
        key=lambda p: (
            p["isMicro"],
            _ORIGIN_SORT_ORDER.get(p["originKind"], 99),
            -p["entryCount"],
            p["title"].casefold(),
            p["packId"],
        )
    )
    return packs, scanned_books


def _match_related_records(
    records: list[dict[str, Any]],
    match_keys: set[str],
    raw_names: set[str],
    unique_project_ids: set[str],
) -> list[dict[str, Any]]:
    if not match_keys and not unique_project_ids:
        return []
    prefixes = tuple(
        f"{name}{sep}"
        for name in raw_names
        if len(name) >= 2
        for sep in ("-", "—", "·", ":", "：")
    )
    matched: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rec in records:
        if rec["dedupeKey"] in seen:
            continue
        hit = False
        exp_norm = rec["expNorm"]
        exp_raw = rec["expRaw"]
        if exp_norm and (exp_norm in match_keys or (prefixes and exp_raw.startswith(prefixes))):
            hit = True
        elif match_keys & rec["requireNorms"]:
            hit = True
        elif unique_project_ids and rec["projectId"] in unique_project_ids:
            hit = True

        if hit:
            seen.add(rec["dedupeKey"])
            matched.append(
                {
                    "sourceRef": rec["sourceRef"],
                    "uid": rec["uid"],
                    "title": rec["title"],
                    "book": rec["book"],
                    "role": rec["role"],
                    "disable": rec["disable"],
                }
            )
    matched.sort(key=lambda r: (r["book"], str(r["uid"]), r["title"]))
    return matched


def list_installed_expansions(
    *,
    service: Any = None,
    source_paths: Mapping[str, Any] | None = None,
    books: Sequence[Any] | Path | str | None = None,
    config: Mapping[str, Any] | None = None,
    dossiers_dir: Path | None = None,
    expansions_dir: Path | None = None,
    include_official_embedded: bool = False,
) -> dict[str, Any]:
    """跨书扫描现装扩展并返回四元出处聚合清单（列表项精简条目正文防膨胀）。"""
    all_packs, scanned_books = _build_installed_catalog(
        service=service,
        source_paths=source_paths,
        books=books,
        config=config,
        dossiers_dir=dossiers_dir,
        expansions_dir=expansions_dir,
    )

    by_origin: dict[str, int] = {k: 0 for k in ORIGIN_LABELS}
    by_origin_entries: dict[str, int] = {k: 0 for k in ORIGIN_LABELS}
    official_packs = 0
    official_entries = 0
    official_enabled = 0
    official_disabled = 0

    for pack in all_packs:
        ok = pack["originKind"]
        by_origin[ok] = by_origin.get(ok, 0) + 1
        by_origin_entries[ok] = by_origin_entries.get(ok, 0) + pack["entryCount"]
        if ok == ORIGIN_OFFICIAL_EMBEDDED:
            official_packs += 1
            official_entries += pack["entryCount"]
            official_enabled += pack["enabledCount"]
            official_disabled += pack["disabledCount"]

    visible_raw = [
        p for p in all_packs if include_official_embedded or p["originKind"] != ORIGIN_OFFICIAL_EMBEDDED
    ]
    visible_packs = [
        {
            "packId": p["packId"],
            "title": p["title"],
            "originKind": p["originKind"],
            "originLabel": p["originLabel"],
            "groupType": p["groupType"],
            "books": p["books"],
            "bookRoles": p["bookRoles"],
            "entryCount": p["entryCount"],
            "enabledCount": p["enabledCount"],
            "disabledCount": p["disabledCount"],
            "isMicro": p["isMicro"],
            "microCategory": p["microCategory"],
            "relatedCharacterCount": p["relatedCharacterCount"],
            "relatedEventCount": p["relatedEventCount"],
            "entries": [_entry_summary_row(row) for row in p["_rawEntries"]],
        }
        for p in visible_raw
    ]

    return {
        "packs": visible_packs,
        "includeOfficialEmbedded": bool(include_official_embedded),
        "summary": {
            "totalPacks": len(visible_packs),
            "allPacks": len(all_packs),
            "totalEntries": sum(p["entryCount"] for p in visible_packs),
            "allEntries": sum(p["entryCount"] for p in all_packs),
            "enabledEntries": sum(p["enabledCount"] for p in visible_packs),
            "disabledEntries": sum(p["disabledCount"] for p in visible_packs),
            "microPackCount": sum(1 for p in visible_packs if p["isMicro"]),
            "officialEmbeddedCount": official_packs,
            "officialEmbeddedEntryCount": official_entries,
            "officialEmbeddedEnabledCount": official_enabled,
            "officialEmbeddedDisabledCount": official_disabled,
            "byOrigin": by_origin,
            "byOriginEntries": by_origin_entries,
        },
        "scannedBooks": scanned_books,
    }


def get_installed_expansion(
    pack_id: str,
    *,
    service: Any = None,
    source_paths: Mapping[str, Any] | None = None,
    books: Sequence[Any] | Path | str | None = None,
    config: Mapping[str, Any] | None = None,
    dossiers_dir: Path | None = None,
    expansions_dir: Path | None = None,
) -> dict[str, Any]:
    """按 `packId` 读取单个现装扩展包的完整只读元数据、条目正文与关联角色/事件。"""
    target_id = str(pack_id or "").strip()
    if not target_id:
        raise ValueError("请指定要查看的现装扩展包编号。")

    all_packs, _ = _build_installed_catalog(
        service=service,
        source_paths=source_paths,
        books=books,
        config=config,
        dossiers_dir=dossiers_dir,
        expansions_dir=expansions_dir,
    )
    matched = next((p for p in all_packs if p["packId"] == target_id), None)
    if matched is None:
        raise FileNotFoundError("找不到指定的现装扩展包。")

    return {
        "packId": matched["packId"],
        "title": matched["title"],
        "originKind": matched["originKind"],
        "originLabel": matched["originLabel"],
        "groupType": matched["groupType"],
        "books": matched["books"],
        "bookRoles": matched["bookRoles"],
        "entryCount": matched["entryCount"],
        "enabledCount": matched["enabledCount"],
        "disabledCount": matched["disabledCount"],
        "isMicro": matched["isMicro"],
        "microCategory": matched["microCategory"],
        "relatedCharacterCount": matched["relatedCharacterCount"],
        "relatedEventCount": matched["relatedEventCount"],
        "entries": [_entry_detail_row(row) for row in matched["_rawEntries"]],
        "relatedCharacters": matched["_relatedCharacters"],
        "relatedEvents": matched["_relatedEvents"],
    }
