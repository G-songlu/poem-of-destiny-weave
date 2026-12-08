"""Read authored character panel literals and an independently sourced save snapshot."""

from __future__ import annotations

import json
import math
import re
import subprocess
from collections.abc import Callable, Mapping
from functools import lru_cache
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode, urlsplit

from src.domain.entry_reader import _FENCE, _NON_READING, is_display_text, reading_view
from src.domain.knowledge_base import (
    SOURCE_LABELS,
    _TITLE_NOTE,
    _directory_profile_matches,
    _normalized_character_name,
    archive_character_portrait,
    classify_role_tagged_entry,
    inspect_local_reference,
)
from src.core.portrait_cache import _portrait_url, portrait_key
from src.core.safety import resolve_active_chat, entry_name, filesystem_path, get_source_paths, sha256_bytes
from src.core.scanner import invoke_node_ejs_parser


_SOURCE_LIMIT = 96_000
_BOOK_ROLES = {*SOURCE_LABELS} - {"primary_chat", "candlc_framework"}
_SAVE_REF = re.compile(r"primary_chat:line:([1-9][0-9]{0,8})")
_ROLE_TITLE = re.compile(r"^(?:\s*\[[^\]\n］]+[\]］])*\s*\[角色[\]］]")
_ARCHIVE_TITLE = re.compile(r"^(?:\s*\[[^\]\n］]+[\]］])*\s*\[角色档案[\]］]")
_ARCHIVE_SUFFIX = re.compile(r"\s*(?:[·—–:：-]\s*)?角色档案$")
_VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
_NAME = re.compile(r"[^\r\n<>]{1,120}")
_TRAITS = ("种族", "身份", "职业", "称号", "生命层级", "等级")
_PROFILE_FIELDS = {
    "性格": ("性格", "性格特征", "性格特质", "核心性格"),
    "外貌特质": ("外貌特质", "外貌", "外貌描写", "容貌", "外观"),
    "喜爱": ("喜爱", "喜好", "个人喜好"),
    "衣物装饰": ("衣物装饰", "衣着装饰", "衣着", "着装", "服饰", "服装", "装束"),
}
_PROFILE_KEYS = {name for alternatives in _PROFILE_FIELDS.values() for name in alternatives}
_EJS_PROFILE_KEY_MAP = {
    "race": "种族", "种族": "种族",
    "identity": "身份", "身份": "身份",
    "profession": "职业", "career": "职业", "职业": "职业",
    "title": "称号", "称号": "称号",
    "lifeTier": "生命层级", "life_tier": "生命层级", "生命层级": "生命层级",
    "level": "等级", "等级": "等级",
    "personality": "性格", "性格": "性格",
    "likes": "喜爱", "like": "喜爱", "喜爱": "喜爱", "喜好": "喜爱",
    "appearance": "外貌特质", "app": "外貌特质", "外貌特质": "外貌特质", "外貌": "外貌特质",
    "attire": "衣物装饰", "clothing": "衣物装饰", "cloth": "衣物装饰", "衣物装饰": "衣物装饰", "着装": "衣物装饰",
}
_ATTRIBUTES = ("力量", "敏捷", "体质", "智力", "精神")
_ATTR_ALIASES = {
    "力量": ("力量", "力"),
    "敏捷": ("敏捷", "敏"),
    "体质": ("体质", "体"),
    "智力": ("智力", "智"),
    "精神": ("精神", "精"),
}
_RESOURCES = {"生命值": "HP", "法力值": "MP", "体力值": "SP"}


def _clean_stat_number(raw) -> int | float | None:
    if isinstance(raw, Mapping):
        for k in ("total", "value", "val", "当前", "max", "上限", "base", "基础"):
            if k in raw:
                n = _clean_stat_number(raw[k])
                if n is not None:
                    return n
        return None
    val = _number(raw)
    if val is None:
        return None
    return int(val) if isinstance(val, float) and val.is_integer() else val


def _plan_overview_attributes(raw) -> list[dict]:
    if not isinstance(raw, Mapping):
        return []
    rows = []
    for label in _ATTRIBUTES:
        val = None
        for alias in _ATTR_ALIASES[label]:
            if alias in raw:
                val = _clean_stat_number(raw[alias])
                if val is not None:
                    break
        if val is not None:
            rows.append({"label": label, "value": val})
    return rows


def _plan_overview_resources(raw) -> list[dict]:
    if not isinstance(raw, Mapping):
        return []
    ordered = (("HP", ("HP", "hp", "生命值", "生命")), ("MP", ("MP", "mp", "法力值", "魔力值", "魔力")), ("SP", ("SP", "sp", "体力值", "体力")))
    rows = []
    for label, aliases in ordered:
        entry = None
        for alias in aliases:
            if alias in raw and raw[alias] is not None:
                entry = raw[alias]
                break
        if entry is None:
            continue
        cur = None
        mx = None
        if isinstance(entry, Mapping):
            cur = _clean_stat_number(entry.get("current", entry.get("当前")))
            mx = _clean_stat_number(entry.get("max", entry.get("上限", entry.get("base", entry.get("基础")))))
        else:
            mx = _clean_stat_number(entry)
        if cur is not None or mx is not None:
            rows.append({"label": label, "current": cur, "max": mx})
    return rows
_HEADINGS = {"基本信息", "基础信息", "基本资料", "人物信息", "角色信息"}
_LABEL = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?([^:*：\n]{1,12})\s*[:：](?:\*\*)?\s*(\S.*)$")
_LEVEL = re.compile(r"(第[一二三四五六七1-7]层级)\s*[（(]\s*Lv\.?\s*(\d+)\s*[）)]", re.I)
_NUMBER = r"\d+(?:\.\d+)?"
_COST = re.compile(rf"(?<![\d.,+-])([+-]?{_NUMBER}(?:\s*[-~～—至]\s*{_NUMBER})?)\s*(HP|MP|SP)\b", re.I)
_SEPARATOR = re.compile(r"\s*,\s*(?:/\*[\s\S]*?\*/\s*|//[^\n]*\n\s*)*\Z")
_SAVED_BUILD_LABEL = "来源：当前存档（世界书未写静态面板）"
_FILE_REF_RE = re.compile(r"^([a-z_]+):file:[^:]+:(uid:(?:0|[1-9][0-9]*))$")
WORLDLINE_ENTRY_ONLY = "__entry_only__"


@lru_cache(maxsize=64)
def _count_chat_floors_cached(path_str: str, mtime_ns: int, size: int) -> int:
    count = 0
    with Path(path_str).open("rb") as stream:
        for raw in stream:
            if raw.strip():
                count += 1
    # 首行通常为酒馆聊天元信息头，楼层数为实际消息数
    return max(0, count - 1) if count > 1 else count


def _count_chat_floors(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        disk = filesystem_path(path)
        info = disk.stat()
        return _count_chat_floors_cached(str(disk.resolve()), int(info.st_mtime_ns), int(info.st_size))
    except OSError:
        return 0


def _worldline_short_tag(chat_file: str, protagonist_name: str) -> str:
    stem = Path(chat_file or "").stem.strip()
    if not stem:
        return "存档"
    cleaned = re.sub(r"^命定之诗与黄昏之歌\s*", "", stem).strip(" -_·")
    cleaned = re.sub(r"\s+imported$", "", cleaned, flags=re.I).strip(" -_·")
    if not cleaned:
        return stem[:20]
    if protagonist_name and cleaned == protagonist_name:
        return "存档"
    return cleaned[:24]


def _character_match_tokens(raw_names: list[str] | set[str] | tuple[str, ...]) -> tuple[set[str], set[str]]:
    """返回 (完整规范名集合, 长度>=2 的首段规范名集合)。"""
    full_norms: set[str] = set()
    first_norms: set[str] = set()
    for raw in raw_names:
        cleaned = _TITLE_NOTE.sub("", str(raw or "")).strip()
        norm = _normalized_character_name(cleaned)
        if not norm:
            continue
        full_norms.add(norm)
        first = norm.split("·", 1)[0]
        if len(first) >= 2:
            first_norms.add(first)
    return full_norms, first_norms


def _actor_matches_tokens(actor_name: str | None, full_norms: set[str], first_norms: set[str]) -> bool:
    if not full_norms and not first_norms:
        return False
    cleaned = _TITLE_NOTE.sub("", str(actor_name or "")).strip()
    actor_norm = _normalized_character_name(cleaned)
    if not actor_norm:
        return False
    if actor_norm in full_norms or actor_norm in first_norms:
        return True
    actor_first = actor_norm.split("·", 1)[0]
    if len(actor_first) >= 2 and (actor_first in full_norms or actor_first in first_norms):
        return True
    return False


def _worldline_has_character(
    save_rec: Mapping | None,
    char_names: str | list[str] | set[str] | tuple[str, ...] | None,
    *,
    chat_path: Path | None = None,
) -> bool:
    if not isinstance(save_rec, Mapping) and chat_path is None:
        return False
    if char_names is None:
        return bool(isinstance(save_rec, Mapping) and save_rec.get("relations_preview"))
    raw_list = [char_names] if isinstance(char_names, str) else list(char_names)
    full_norms, first_norms = _character_match_tokens(raw_list)
    if not full_norms and not first_norms:
        return False

    # 1. 优先核对真实存档最新 MVU 快照（stat_data.主角 与完整 stat_data.关系列表）
    if chat_path is not None:
        relations, protag_name, _ = primary_chat_identity(chat_path)
        if _actor_matches_tokens(protag_name, full_norms, first_norms):
            return True
        for actor_key in relations.keys():
            if _actor_matches_tokens(str(actor_key), full_norms, first_norms):
                return True

    # 2. 补充核对已解析摘要记录（兼容无物理路径或测试注入记录）
    if isinstance(save_rec, Mapping):
        if _actor_matches_tokens(str(save_rec.get("name") or ""), full_norms, first_norms):
            return True
        for item in save_rec.get("relations_preview") or ():
            if not isinstance(item, Mapping):
                continue
            if _actor_matches_tokens(str(item.get("name") or ""), full_norms, first_norms):
                return True
    return False


def _resolve_char_aliases_hint(
    service,
    *,
    char_name: str | None = None,
    source_ref: str | None = None,
    dossier_id: str | None = None,
    source_paths: Mapping | None = None,
) -> set[str]:
    names: set[str] = set()
    if isinstance(char_name, str) and char_name.strip():
        names.add(char_name.strip())

    def _add_aliases(raw: object) -> None:
        if isinstance(raw, str) and raw.strip():
            names.add(raw.strip())
        elif isinstance(raw, (list, tuple, set)):
            for item in raw:
                if isinstance(item, str) and item.strip():
                    names.add(item.strip())

    if dossier_id and service is not None:
        try:
            from src.domain.dossier.dossier_store import load_dossier

            dos = load_dossier(dossier_id, dossiers_dir=service.dossiers.dossiers_dir)
            if isinstance(dos, dict):
                _add_aliases(dos.get("name"))
                _add_aliases(dos.get("aliases"))
                draft = dos.get("structured_draft") if isinstance(dos.get("structured_draft"), dict) else {}
                _add_aliases(draft.get("name"))
                vp = draft.get("viewerProfile") if isinstance(draft.get("viewerProfile"), dict) else {}
                _add_aliases(vp.get("characterName"))
                binding = dos.get("tavern_binding") if isinstance(dos.get("tavern_binding"), dict) else {}
                if not source_ref and isinstance(binding.get("ref"), str) and binding["ref"].strip():
                    source_ref = binding["ref"].strip()
        except Exception:
            pass

    if source_ref and service is not None:
        try:
            chars = (service.tavern_characters(include_build=False) or {}).get("characters") or []
            canon = _canonical_source_ref(source_ref)
            for row in chars:
                if isinstance(row, dict) and (row.get("sourceRef") == source_ref or _canonical_source_ref(row.get("sourceRef")) == canon):
                    _add_aliases(row.get("name"))
                    _add_aliases(row.get("aliases"))
                    _add_aliases(row.get("portraitName"))
        except Exception:
            pass

    if source_ref and not names:
        try:
            from src.domain.knowledge_base import worldbook_entry

            role, _, _, entry = worldbook_entry(source_ref, source_paths=source_paths)
            title = str(entry.get("comment") or entry.get("name") or "")
            content = str(entry.get("content") or "")
            titled = character_name_from_title(title, role) or entry_name(title)
            _add_aliases(titled)
            if "<%" in content:
                profile, _, _ = _authored_objects(content)
                _add_aliases(profile.get("characterName"))
        except Exception:
            pass
    return names


def _resolve_char_name_hint(service, *, char_name: str | None = None, source_ref: str | None = None, dossier_id: str | None = None) -> str | None:
    aliases = _resolve_char_aliases_hint(service, char_name=char_name, source_ref=source_ref, dossier_id=dossier_id)
    if isinstance(char_name, str) and char_name.strip():
        return char_name.strip()
    return next(iter(sorted(aliases)), None)


def _resolve_worldline_chat_paths(service=None, source_paths: Mapping | None = None) -> dict:
    if source_paths is not None and any(k in source_paths for k in ("primary_chat", "chats_dir", "live_data_root", "database_worldbook", "haewood_db")):
        return dict(source_paths)
    if service is not None and getattr(service, "source_dlc_path", None):
        return {}
    try:
        return dict(get_source_paths())
    except (OSError, ValueError, KeyError):
        return {}


def _find_save_file_path(rec: Mapping, paths: Mapping) -> Path | None:
    chat_file = str(rec.get("chat_file") or "").strip()
    if not chat_file:
        return None
    if isinstance(rec.get("_chat_path"), Path):
        return rec["_chat_path"]
    chats_dir = paths.get("chats_dir")
    chat_dir_name = str(rec.get("chat_dir") or "").strip()
    candidates: list[Path] = []
    if isinstance(chats_dir, Path):
        if chat_dir_name and chat_dir_name != chats_dir.name:
            candidates.append(chats_dir.parent / chat_dir_name / chat_file)
        candidates.append(chats_dir / chat_file)
        try:
            from src.domain.asset_index import chat_files

            for fp in chat_files(chats_dir):
                if fp.name == chat_file and (not chat_dir_name or fp.parent.name == chat_dir_name):
                    candidates.insert(0, fp)
                    break
        except OSError:
            pass
    primary = paths.get("primary_chat")
    if isinstance(primary, Path) and primary.name == chat_file:
        candidates.append(primary)
    for cand in candidates:
        try:
            if filesystem_path(cand).is_file():
                return cand
        except OSError:
            continue
    return None


def _protagonist_avatar_for_save(service, rec: Mapping, is_default: bool) -> str:
    if service is not None and hasattr(service, "protagonist_portrait_url"):
        try:
            url = service.protagonist_portrait_url(save=dict(rec))
            if isinstance(url, str) and url.strip():
                return url.strip()
        except Exception:
            pass
    if is_default and service is not None and hasattr(service, "player_portraits"):
        try:
            portrait = (service.player_portraits() or {}).get("玩家主角")
            if isinstance(portrait, dict):
                if portrait.get("portraitUrl"):
                    return str(portrait["portraitUrl"])
                if portrait.get("portraitKey"):
                    return f"/api/studio/portrait?key={portrait['portraitKey']}&variant=card"
        except Exception:
            pass
    return ""


def _discover_worldlines_internal(
    service=None,
    *,
    source_paths: Mapping | None = None,
    char_name: str | None = None,
    source_ref: str | None = None,
    dossier_id: str | None = None,
) -> dict:
    from src.domain.protagonist.tavern_saves import _parse_single_tavern_save, discover_tavern_save_protagonists
    from src.core.safety import get_database_worldbook_path, sha256_text

    paths = _resolve_worldline_chat_paths(service, source_paths)
    chats_dir = paths.get("chats_dir")
    primary_chat = resolve_active_chat(paths) if paths else None
    db_book = get_database_worldbook_path(paths) if paths else None

    raw_records: list[dict] = []
    if chats_dir is not None:
        try:
            raw_records = discover_tavern_save_protagonists(chats_dir=chats_dir, database_worldbook_path=db_book)
        except Exception:
            raw_records = []

    resolved_by_real: dict[str, dict] = {}
    enriched_records: list[tuple[dict, Path | None]] = []
    for rec in raw_records:
        fp = _find_save_file_path(rec, paths)
        enriched_records.append((rec, fp))
        if fp is not None:
            try:
                resolved_by_real[str(filesystem_path(fp).resolve()).casefold()] = rec
            except OSError:
                pass

    if primary_chat is not None:
        try:
            primary_real = str(filesystem_path(primary_chat).resolve()).casefold()
        except OSError:
            primary_real = ""
        if primary_real and primary_real not in resolved_by_real:
            parsed = _parse_single_tavern_save(primary_chat)
            if parsed is not None:
                parsed["save_id"] = "tavern-save-" + sha256_text(primary_chat.name)[:12]
                parsed["chat_dir"] = primary_chat.parent.name
                parsed["_chat_path"] = primary_chat
                enriched_records.insert(0, (parsed, primary_chat))
                resolved_by_real[primary_real] = parsed
            else:
                # 兜底：极简测试存档可能没有完整开局头，但含 stat_data.主角
                _, p_name, authors = primary_chat_identity(primary_chat)
                fallback_name = p_name or next(iter(sorted(authors)), "") or primary_chat.stem
                minimal = {
                    "save_id": "tavern-save-" + sha256_text(primary_chat.name)[:12],
                    "chat_file": primary_chat.name,
                    "chat_dir": primary_chat.parent.name,
                    "name": fallback_name,
                    "relations_preview": [],
                    "_chat_path": primary_chat,
                }
                enriched_records.insert(0, (minimal, primary_chat))
                resolved_by_real[primary_real] = minimal

    default_save_id = WORLDLINE_ENTRY_ONLY
    if primary_chat is not None:
        try:
            primary_real = str(filesystem_path(primary_chat).resolve()).casefold()
            if primary_real in resolved_by_real:
                default_save_id = str(resolved_by_real[primary_real].get("save_id") or WORLDLINE_ENTRY_ONLY)
        except OSError:
            pass
    if default_save_id == WORLDLINE_ENTRY_ONLY and enriched_records:
        default_save_id = str(enriched_records[0][0].get("save_id") or WORLDLINE_ENTRY_ONLY)

    filter_requested = bool(
        (isinstance(char_name, str) and char_name.strip())
        or (isinstance(source_ref, str) and source_ref.strip())
        or (isinstance(dossier_id, str) and dossier_id.strip())
    )
    hint_aliases = (
        _resolve_char_aliases_hint(
            service,
            char_name=char_name,
            source_ref=source_ref,
            dossier_id=dossier_id,
            source_paths=source_paths,
        )
        if filter_requested
        else set()
    )

    name_counts: dict[str, int] = {}
    for rec, _ in enriched_records:
        pname = str(rec.get("name") or "").strip()
        if pname:
            name_counts[pname] = name_counts.get(pname, 0) + 1

    all_save_items: list[dict] = []
    record_map: dict[str, tuple[dict, Path | None]] = {}
    for rec, fp in enriched_records:
        sid = str(rec.get("save_id") or "").strip()
        if not sid:
            continue
        pname = str(rec.get("name") or "").strip()
        chat_file = str(rec.get("chat_file") or "")
        is_def = sid == default_save_id
        if is_def:
            label = f"{pname} · 当前存档" if pname else "当前存档"
        else:
            short = _worldline_short_tag(chat_file, pname)
            if pname and name_counts.get(pname, 0) > 1:
                label = f"{pname} · {short}"
            elif pname:
                label = f"{pname} · 存档（{short}）" if short and short != "存档" else f"{pname} · 存档"
            else:
                label = short or chat_file
        avatar_url = _protagonist_avatar_for_save(service, rec, is_def)
        has_char = (
            _worldline_has_character(rec, hint_aliases, chat_path=fp)
            if filter_requested
            else _worldline_has_character(rec, None, chat_path=fp)
        )
        item = {
            "saveId": sid,
            "label": label,
            "kind": "tavern_save",
            "protagonistName": pname,
            "avatarUrl": avatar_url,
            "chatFile": chat_file,
            "floorCount": _count_chat_floors(fp),
            "hasCharacter": has_char,
            "isDefault": is_def,
        }
        all_save_items.append(item)
        record_map[sid] = (rec, fp)

    # 默认存档置顶（紧跟在 __entry_only__ 之后）
    all_save_items.sort(key=lambda row: (not row["isDefault"],))

    if filter_requested:
        save_items = [row for row in all_save_items if row["hasCharacter"]]
        matched_ids = {row["saveId"] for row in save_items}
        if default_save_id not in matched_ids:
            default_save_id = save_items[0]["saveId"] if save_items else WORLDLINE_ENTRY_ONLY
            for row in save_items:
                row["isDefault"] = row["saveId"] == default_save_id
    else:
        save_items = all_save_items

    has_save_data = len(save_items) > 0
    worldlines = [
        {
            "saveId": WORLDLINE_ENTRY_ONLY,
            "label": "仅看世界书原设",
            "kind": "entry_only",
            "protagonistName": "",
            "avatarUrl": "",
            "isDefault": default_save_id == WORLDLINE_ENTRY_ONLY,
        },
        *save_items,
    ]
    return {
        "defaultSaveId": default_save_id,
        "hasSaveData": has_save_data,
        "filteredByCharacter": filter_requested,
        "totalSaveCount": len(all_save_items),
        "worldlines": worldlines,
        "_allItems": {row["saveId"]: row for row in all_save_items},
        "_records": record_map,
    }


def list_worldlines(
    service=None,
    *,
    source_paths: Mapping | None = None,
    char_name: str | None = None,
    source_ref: str | None = None,
    dossier_id: str | None = None,
) -> dict:
    """列出可用酒馆存档世界线与「仅看世界书原设」选项（传入角色标识时按该角色过滤）。"""
    data = _discover_worldlines_internal(
        service,
        source_paths=source_paths,
        char_name=char_name,
        source_ref=source_ref,
        dossier_id=dossier_id,
    )
    return {
        "defaultSaveId": data["defaultSaveId"],
        "hasSaveData": data["hasSaveData"],
        "worldlines": data["worldlines"],
    }


def resolve_worldline(
    save_id: str | None = None,
    *,
    service=None,
    source_paths: Mapping | None = None,
    char_name: str | None = None,
    source_ref: str | None = None,
    dossier_id: str | None = None,
) -> dict:
    """根据 saveId（空=默认主存档，__entry_only__=仅看原设，或指定存档 ID）解析世界线路径与真实主控信息。"""
    data = _discover_worldlines_internal(
        service,
        source_paths=source_paths,
        char_name=char_name,
        source_ref=source_ref,
        dossier_id=dossier_id,
    )
    worldlines = data["worldlines"]
    default_save_id = data["defaultSaveId"]
    has_save_data = data["hasSaveData"]
    filtered_by_character = data["filteredByCharacter"]
    total_save_count = data["totalSaveCount"]
    all_items = data["_allItems"]
    record_map = data["_records"]

    def _entry_only_result() -> dict:
        return {
            "activeSaveId": WORLDLINE_ENTRY_ONLY,
            "chatPath": None,
            "record": None,
            "worldline": worldlines[0],
            "protagonistName": "",
            "protagonistAvatar": "",
            "worldlines": worldlines,
            "defaultSaveId": default_save_id,
            "hasSaveData": has_save_data,
            "filteredByCharacter": filtered_by_character,
            "totalSaveCount": total_save_count,
        }

    requested = str(save_id or "").strip()
    if requested == WORLDLINE_ENTRY_ONLY:
        return _entry_only_result()

    chosen_id = requested or default_save_id
    if chosen_id == WORLDLINE_ENTRY_ONLY:
        return _entry_only_result()

    matched_wl = next((w for w in worldlines if w["saveId"] == chosen_id or (requested and w.get("chatFile") == requested)), None)
    if matched_wl is None and requested:
        matched_wl = all_items.get(requested) or next(
            (w for w in all_items.values() if w.get("chatFile") == requested),
            None,
        )
    if matched_wl is None:
        if requested:
            raise FileNotFoundError(f"未找到指定的存档世界线：{requested}")
        return _entry_only_result()

    sid = matched_wl["saveId"]
    rec, chat_path = record_map.get(sid, (None, None))
    protag_name = str(matched_wl.get("protagonistName") or "").strip()
    if not protag_name and chat_path is not None:
        _, live_name, _ = primary_chat_identity(chat_path)
        if live_name:
            protag_name = live_name
    return {
        "activeSaveId": sid,
        "chatPath": chat_path,
        "record": rec,
        "worldline": matched_wl,
        "protagonistName": protag_name,
        "protagonistAvatar": str(matched_wl.get("avatarUrl") or ""),
        "worldlines": worldlines,
        "defaultSaveId": default_save_id,
        "hasSaveData": has_save_data,
        "filteredByCharacter": filtered_by_character,
        "totalSaveCount": total_save_count,
    }


def _canonical_source_ref(ref: str | None) -> str:
    if not isinstance(ref, str):
        return ""
    cleaned = ref.strip()
    if not cleaned:
        return ""
    match = _FILE_REF_RE.fullmatch(cleaned)
    if match and match[1] != "bound_worldbook":
        return f"{match[1]}:{match[2]}"
    return cleaned


def _ref_candidates(*refs: object) -> set[str]:
    result: set[str] = set()
    for raw in refs:
        if not isinstance(raw, str):
            continue
        cleaned = raw.strip()
        if not cleaned:
            continue
        result.add(cleaned)
        canon = _canonical_source_ref(cleaned)
        if canon:
            result.add(canon)
    return result


def _normalize_linked_dossier(linked: Mapping | None) -> dict | None:
    if not isinstance(linked, Mapping):
        return None
    did = str(linked.get("dossierId") or "").strip()
    if not did:
        return None
    branch_id = str(linked.get("branchId") or "main").strip() or "main"
    raw_state = linked.get("state")
    state = raw_state.strip() if isinstance(raw_state, str) and raw_state.strip() else "editing"
    query = {"dossier": did}
    if branch_id != "main":
        query["branch"] = branch_id
    url = str(linked.get("url") or "").strip() or ("/?" + urlencode(query))
    has_tree = True if linked.get("hasEvolutionTree") is None else bool(linked.get("hasEvolutionTree"))
    return {
        **dict(linked),
        "dossierId": did,
        "branchId": branch_id,
        "name": str(linked.get("name") or ""),
        "version": str(linked.get("version") or "v1.0"),
        "revision": linked.get("revision", 0),
        "url": url,
        "state": state,
        "hasEvolutionTree": has_tree,
    }


def resolve_linked_dossier(
    dossiers_dir: Path | None,
    source_ref: str,
    *,
    char_name: str | None = None,
    content_sha256: str | None = None,
) -> dict | None:
    """按归一化 sourceRef（含 tavern_binding / lineage_origin）或唯一规范角色名匹配本地关联角色档。"""
    if dossiers_dir is None or not isinstance(source_ref, str) or not source_ref.strip():
        return None
    from src.domain.asset_index import iter_dossiers
    from src.domain.dossier.dossier_store import dossier_edit_version
    from src.domain.dossier.dossier_workflow import _catalog_kind
    from src.core.safety import sha256_text

    needles = _ref_candidates(source_ref)
    dossiers = sorted(
        (d for d in iter_dossiers(dossiers_dir=dossiers_dir) if _catalog_kind(d) == "character"),
        key=lambda item: str(item.get("updated_at") or ""),
        reverse=True,
    )

    def _package(dossier: dict, branch_id: str = "main") -> dict:
        did = dossier["dossier_id"]
        binding = dossier.get("tavern_binding") or {}
        formal = dossier.get("formal_markdown") or ""
        formal_sha = sha256_text(formal) if isinstance(formal, str) and formal else None
        binding_sha = binding.get("content_sha256") or binding.get("sha256")
        if content_sha256 and (formal_sha == content_sha256 or (binding_sha == content_sha256 and not formal)):
            state = "synced"
        else:
            state = "editing"
        return _normalize_linked_dossier({
            "dossierId": did,
            "branchId": branch_id,
            "name": dossier.get("name") or "",
            "version": dossier_edit_version(dossier),
            "revision": dossier.get("revision", 0),
            "url": "/?" + urlencode({"dossier": did, **({"branch": branch_id} if branch_id != "main" else {})}),
            "state": state,
            "hasEvolutionTree": True,
        })

    # 1. 显式引用匹配（主线及分支的 tavern_binding / origin_source_ref / lineage_origin / lineage_anchors）
    for dossier in dossiers:
        directions = [("main", dossier), *((dossier.get("branches") or {}).items())]
        for branch_id, direction in directions:
            if not isinstance(direction, dict):
                continue
            binding = direction.get("tavern_binding") or {}
            origin = direction.get("lineage_origin") if isinstance(direction.get("lineage_origin"), dict) else {}
            anchor_refs = [
                (entry.get("node") or {}).get("sourceRef")
                for entry in (direction.get("lineage_anchors") or {}).values()
                if isinstance(entry, dict)
            ]
            refs = _ref_candidates(
                binding.get("ref"),
                binding.get("sourceRef"),
                direction.get("origin_source_ref"),
                origin.get("source_ref"),
                *anchor_refs,
            )
            if refs & needles:
                return _package(dossier, branch_id)

    # 2. 次按唯一规范角色名匹配已转正本地档（仅匹配无其他外部酒馆绑定的本地角色）
    norm_target = _normalized_character_name(_TITLE_NOTE.sub("", char_name or "").strip())
    if norm_target:
        name_matches = []
        for dossier in dossiers:
            binding = dossier.get("tavern_binding") or {}
            origin = dossier.get("lineage_origin") if isinstance(dossier.get("lineage_origin"), dict) else {}
            explicit_refs = _ref_candidates(
                binding.get("ref"),
                binding.get("sourceRef"),
                dossier.get("origin_source_ref"),
                origin.get("source_ref"),
            )
            if explicit_refs:
                continue
            d_norm = _normalized_character_name(_TITLE_NOTE.sub("", str(dossier.get("name") or "")).strip())
            if d_norm == norm_target:
                name_matches.append(dossier)
        if len(name_matches) == 1:
            return _package(name_matches[0], "main")
    return None


def _text(value) -> str | None:
    return value if isinstance(value, str) and is_display_text(value) else None


def _name(value) -> str | None:
    name = value.strip() if isinstance(value, str) else ""
    return name if _NAME.fullmatch(name) and is_display_text(name) else None


def _number(value):
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return value
    return None


def _literal_number(value: str):
    if re.fullmatch(r"[+-]?\d{1,12}(?:\.\d{1,8})?", value):
        return float(value) if "." in value else int(value)
    return None


def _url(ref_id: str, args: dict, *, raw: bool = False) -> str:
    query = {"sourceRef": ref_id}
    for arg, key in (("dossierId", "dossier"), ("branchId", "branch"), ("stage", "stage")):
        if args.get(arg):
            query[key] = args[arg]
    if raw:
        query["sourceMode"] = "raw"
    return "/?" + urlencode(query)


def _image_sources(candidates):
    seen = set()
    for value in candidates:
        url = _portrait_url(value)
        if url and value not in seen and PurePosixPath(url.path).suffix.lower() not in _VIDEO_SUFFIXES:
            seen.add(value)
            yield {"url": value, "key": portrait_key(value)}


def _gallery(profile: dict) -> list[dict]:
    photos = profile.get("gallery")
    if not isinstance(photos, list):
        return []
    gallery = []
    for photo in photos:
        if isinstance(photo, dict):
            sources = photo.get("sources")
            candidates = [*(sources if isinstance(sources, list) else []), photo.get("url"), photo.get("src")]
            title = _text(photo.get("title"))
        else:
            candidates, title = [photo], None
        if sources := list(_image_sources(candidates)):
            gallery.append({"title": title, "sources": sources})
    return gallery


def _portrait(profile: dict, name: str | None) -> dict | None:
    photos = profile.get("gallery")
    if isinstance(photos, list):
        # Keep the established identity image selection independent of the author's gallery order.
        described = [photo for photo in photos if isinstance(photo, dict)]
        described.sort(key=lambda photo: photo.get("title") != "主立绘")
        gallery = _gallery({"gallery": [*described, *(photo for photo in photos if isinstance(photo, str))]})
        if gallery:
            return {**gallery[0]["sources"][0], "alt": f"{name or '角色'}立绘"}
    if source := next(_image_sources(profile.get(key) for key in ("coverUrl", "avatarUrl")), None):
        return {**source, "alt": f"{name or '角色'}立绘"}
    return None


def _object_literals(records: list[dict], utf16: bytes) -> dict:
    """The scanner reports properties with offsets. Keep one object, never join separate declarations."""
    ordered = sorted(records, key=lambda rec: rec["prop_start"])
    names = {rec["name"] for rec in ordered}
    if len(names) != len(ordered):
        return {}
    for left, right in zip(ordered, ordered[1:]):
        between = utf16[left["prop_end"] * 2:right["prop_start"] * 2].decode("utf-16-le")
        if not _SEPARATOR.fullmatch(between):
            return {}
    literals = {rec["name"]: rec["value"] for rec in ordered if rec.get("dynamic") is False}
    for rec in ordered:
        if "gallery_literals" in rec:
            literals["gallery"] = rec["gallery_literals"]
    return literals


def _authored_objects(content: str) -> tuple[dict, dict, dict]:
    source = _NON_READING.sub("\n", _FENCE.sub("\n", content))
    if "<%" not in source or not any(token in source for token in ("profile", "skillObj", "技能", "gearObj", "装备")):
        return {}, {}, {}
    try:
        parsed = invoke_node_ejs_parser([{"uid": 1, "content": source}]).get(1, {})
        if parsed.get("syntax_ok") is not True:
            return {}, {}, {}
        utf16 = source.encode("utf-16-le")
        objects = parsed.get("objects", {})
        return (_object_literals(objects.get("profile", []), utf16),
                _object_literals(objects.get("skillObj", []), utf16),
                _object_literals(objects.get("gearObj", []), utf16))
    except (ValueError, OSError, subprocess.SubprocessError):
        return {}, {}, {}


def character_name_from_title(title: str, role: str) -> str | None:
    name = entry_name(title)
    if role == "char_archive_book":
        if _ROLE_TITLE.match(title) or _ARCHIVE_TITLE.match(title) or _ARCHIVE_SUFFIX.search(name):
            return _name(_ARCHIVE_SUFFIX.sub("", name))
    elif _ROLE_TITLE.match(title):
        return _name(name)
    return None


def _authored_traits(sections: list[dict], char_name: str) -> tuple[dict, dict]:
    fields: dict[str, set[str]] = {}
    visible = {*_TRAITS, *_ATTRIBUTES, *_PROFILE_KEYS, "属性"}

    def add(key, value):
        if _text(value) and all(marker not in value for marker in ("〔酒馆动态值〕", "<%", "{{")):
            fields.setdefault(key, set()).add(value)

    for idx, section in enumerate(sections):
        heading = section["heading"]
        if section.get("conditional"):
            continue
        if heading in _PROFILE_KEYS:
            section_text = (section.get("text") or "").strip()
            if section_text:
                add(heading, section["text"])
            elif idx + 1 < len(sections):
                nxt = sections[idx + 1]
                nxt_head = str(nxt.get("heading") or "").strip()
                nxt_text = (nxt.get("text") or "").strip()
                if (
                    not nxt.get("conditional")
                    and nxt_head not in _PROFILE_KEYS
                    and nxt_head not in _HEADINGS
                    and nxt_text
                ):
                    add(heading, f"{nxt_head}：{nxt_text}" if nxt_head else nxt_text)
            continue
        if heading and heading != char_name and heading not in _HEADINGS:
            continue
        found = [(match[1].strip(), match[2]) for line in section["text"].splitlines()
                 if (match := _LABEL.fullmatch(line))]
        names = {_name(value) for key, value in found if key == "姓名"}
        if (names and names != {char_name}) or not (heading or names):
            continue
        for key, value in found:
            if key in visible:
                add(key, value.strip())
    literals = {key: next(iter(values)) for key, values in fields.items() if len(values) == 1}
    if match := _LEVEL.search(literals.get("生命层级", "")):
        literals["生命层级"] = literals["生命层级"].replace(match[0], match[1], 1)
        literals.setdefault("等级", match[2])
    if "等级" in literals:
        literals["等级"] = _literal_number(literals["等级"])
    attributes = {key: _literal_number(literals.get(key, "")) for key in _ATTRIBUTES}
    compact = literals.get("属性", "")
    for key in _ATTRIBUTES:
        if key not in fields:
            match = re.search(rf"(?:^|[/／、，,])\s*{key}\s*[:：]?\s*({_NUMBER})\s*(?=$|[/／、，,])", compact)
            if match:
                attributes[key] = _literal_number(match[1])
    return literals, attributes


def _identity_value(value):
    if isinstance(value, list) and value and all(_text(part) for part in value):
        return "、".join(value)
    if isinstance(value, bool):
        return value
    return _text(value) if isinstance(value, str) else _number(value)


def _profile_details(data: dict) -> list[dict]:
    result = []
    for label, names in _PROFILE_FIELDS.items():
        field = next((name for name in names if data.get(name) is not None), None)
        value = data.get(field)
        if isinstance(value, list) and all(_text(part) for part in value):
            value = "，".join(value)
        if text := _text(value):
            result.append({"label": label, "field": field, "text": text})
    return result


def _skills(obj) -> list[dict]:
    from src.domain.character.build_fields import _effect_data

    if not isinstance(obj, dict):
        return []
    skills = []
    for name, skill in obj.items():
        if name.startswith(("$", "_")) or not _name(name) or not isinstance(skill, dict):
            continue
        cost = _text(skill.get("消耗"))
        breakdown = []
        if cost:
            for amount, resource in _COST.findall(cost):
                magnitude = _literal_number(amount)
                breakdown.append({"resource": resource.upper(), "amount": amount if magnitude is None else magnitude})
        tags = skill.get("标签")
        effects = skill.get("效果")
        if isinstance(effects, str):
            effects = {"效果": effects}
        elif isinstance(effects, dict):
            effects = _effect_data(effects)
        card = {"name": name, "quality": _text(skill.get("品质")), "type": _text(skill.get("类型")),
                "tags": [tag for tag in tags if _text(tag)] if isinstance(tags, list) else [],
                "costText": cost, "costs": breakdown, "description": _text(skill.get("描述")),
                "effects": [{"name": title, "text": text} for title, text in effects.items() if _text(title) and _text(text)]
                if isinstance(effects, dict) else []}
        power = skill.get("威力")
        if _text(power) or _number(power) is not None:
            card["power"] = power
        skills.append(card)
    return skills


def draft_skills(content: str) -> list[dict]:
    """Read the same static skill literals from a locally edited complete entry."""
    _, skills, _ = _authored_objects(content)
    return _skills(skills)


def _equipment(obj) -> list[dict]:
    equipment = _skills(obj)
    for row in equipment:
        item = obj[row["name"]]
        for field, key in (("攻击", "attack"), ("防御", "defense")):
            value = item.get(field)
            value = _literal_number(value.strip()) if isinstance(value, str) else _number(value)
            if value is not None:
                row[key] = value
    return equipment


def _resources(data: dict) -> list[dict]:
    values = []
    for field, label in _RESOURCES.items():
        source = data.get(field)
        if not isinstance(source, dict):
            continue
        current = _number(source.get("当前"))
        maximum = source.get("上限")
        if isinstance(maximum, dict):
            base, extra = _number(maximum.get("_基础")), _number(maximum.get("额外"))
            maximum = _number(base + extra) if base is not None and extra is not None else None
        else:
            maximum = _number(maximum)
        if current is not None or maximum is not None:
            values.append({"label": label, "current": current, "max": maximum})
    return values


def _details(identity: dict, quote, attributes, skills, equipment=None, *, saved: bool = False) -> dict:
    attrs = attributes if isinstance(attributes, dict) else {}
    identity_fields = (*_TRAITS, "在场", "好感度") if saved else _TRAITS
    return {"identity": [{"label": key, "value": value} for key in identity_fields
                        if (value := _identity_value(identity.get(key))) is not None],
            "quote": _text(quote), "profile": _profile_details(identity),
            "attributes": [{"label": key, "value": value} for key in _ATTRIBUTES
                           if (value := _number(attrs.get(key))) is not None],
            "resources": _resources(identity) if saved else [], "skills": _skills(skills),
            "equipment": _equipment(equipment)}


def _stat_snapshot(data: dict, selected_swipe: int | None) -> tuple[dict, int | None] | None:
    variables = data.get("variables")
    active = data.get("swipe_id")
    if selected_swipe is None and active is not None and (type(active) is not int or active < 0):
        return None
    if isinstance(variables, list):
        chosen = selected_swipe if selected_swipe is not None else active
        if chosen is None and len(variables) == 1:
            chosen = 0
        if chosen is None or chosen >= len(variables):
            return None
        variables, active = variables[chosen], chosen
    elif selected_swipe is not None and selected_swipe != active:
        return None
    state = variables.get("stat_data") if isinstance(variables, dict) else None
    if not isinstance(state, dict) and selected_swipe is None:
        meta = data.get("chat_metadata")
        if isinstance(meta, dict):
            meta_vars = meta.get("variables")
            if isinstance(meta_vars, dict) and isinstance(meta_vars.get("stat_data"), dict):
                state = meta_vars["stat_data"]
            elif isinstance(meta.get("stat_data"), dict):
                state = meta["stat_data"]
    return (state, active) if isinstance(state, dict) else None


def _snapshot(data: dict, selected_swipe: int | None) -> tuple[dict, int | None] | None:
    if (snapshot := _stat_snapshot(data, selected_swipe)) and isinstance(relations := snapshot[0].get("关系列表"), dict):
        return relations, snapshot[1]
    return None


@lru_cache(maxsize=4)
def _primary_chat_identity(path: Path, stamp: tuple[int, ...]) -> tuple[dict, str | None, frozenset[str]]:
    latest_relations = None
    latest_protagonist = None
    authors = set()
    with filesystem_path(path).open("rb") as stream:
        for raw in stream:
            try:
                row = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if not isinstance(row, dict):
                continue
            if row.get("is_user") is True and (name := _name(row.get("name"))):
                authors.add(name)
            if snapshot := _stat_snapshot(row, None):
                state = snapshot[0]
                if isinstance(state.get("关系列表"), dict):
                    latest_relations = state.get("关系列表")
                if isinstance(state.get("主角"), dict):
                    latest_protagonist = state.get("主角")
    actors, protagonist = latest_relations, latest_protagonist
    relations = {name: {key: actor.get(key) for key in ("生命层级", "等级")}
                 for name, actor in actors.items() if not name.startswith("$") and isinstance(actor, dict)} if isinstance(actors, dict) else {}
    name = _name(protagonist.get("姓名")) if isinstance(protagonist, dict) else None
    return relations, name, frozenset(authors)


def primary_chat_identity(chat: Path | None) -> tuple[dict, str | None, frozenset[str]]:
    """Project only identity fields from the latest active MVU snapshot and player turns."""
    if chat is not None:
        try:
            info = filesystem_path(chat).stat()
            return _primary_chat_identity(chat, (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size))
        except OSError:
            pass
    return {}, None, frozenset()


def _save_snapshot(chat: Path, selected_line: int | None, selected_swipe: int | None) -> tuple | None:
    latest = None
    try:
        with filesystem_path(chat).open("rb") as stream:
            for line, raw in enumerate(stream, start=1):
                if selected_line is not None and line < selected_line:
                    continue
                try:
                    row = json.loads(raw)
                    snapshot = _snapshot(row, selected_swipe) if isinstance(row, dict) else None
                except (ValueError, RecursionError):
                    snapshot = None
                if snapshot is not None:
                    relations, swipe = snapshot
                    latest = (relations, line, swipe, raw)
                if selected_line is not None:
                    break
    except OSError:
        return None
    return latest


def _merge_profile_object_traits(traits: dict, profile: dict) -> dict:
    if not isinstance(profile, dict) or not profile:
        return traits
    merged = dict(traits)
    for raw_key, target_key in _EJS_PROFILE_KEY_MAP.items():
        if merged.get(target_key) is not None:
            continue
        raw_val = profile.get(raw_key)
        if raw_val is None:
            continue
        if target_key == "等级":
            num = _literal_number(raw_val.strip()) if isinstance(raw_val, str) else _number(raw_val)
            if num is not None:
                merged[target_key] = num
            continue
        val = _identity_value(raw_val)
        if isinstance(val, str) and any(marker in val for marker in ("〔酒馆动态值〕", "<%", "{{")):
            continue
        if val is not None and not isinstance(val, bool):
            merged[target_key] = val
    return merged


def _saved_details(char_name: str, selected_line: int | None, selected_swipe: int | None,
                   args: dict, baseline_loader: Callable[[], dict], source_paths=None,
                   *, source_state: Mapping | None = None, chat_path: Path | None = None,
                   save_id: str = "", protagonist_name: str = "") -> tuple[dict | None, str]:
    if chat_path is not None:
        chat = chat_path
    else:
        chat_paths = (
            source_paths
            if source_paths is not None and any(k in source_paths for k in ("primary_chat", "chats_dir", "live_data_root"))
            else get_source_paths()
        )
        chat = resolve_active_chat(chat_paths)
    found = _save_snapshot(chat, selected_line, selected_swipe) if chat else None
    if found is None:
        return None, "unavailable"
    relations, line, swipe, raw = found
    actor = relations.get(char_name)
    if not isinstance(actor, dict):
        norm_target = _normalized_character_name(_TITLE_NOTE.sub("", char_name).strip())
        if norm_target:
            actor = next(
                (
                    val
                    for key, val in relations.items()
                    if isinstance(val, dict) and _normalized_character_name(str(key)) == norm_target
                ),
                None,
            )
    if not isinstance(actor, dict):
        return None, "missing_character"
    mode = "selected" if selected_line is not None else "current"
    ref = f"primary_chat:line:{line}"
    label = "选定存档" if mode == "selected" else (f"{protagonist_name} · 存档" if protagonist_name else "当前存档")
    provenance = {
        "refId": ref,
        "label": f"{label} · {chat.name}",
        "title": f"聊天第 {line} 行",
        "line": line,
        "floor": line,
        "swipe": swipe,
        "sha256": sha256_bytes(raw),
        "mode": mode,
        "viewURL": _url(ref, args),
        **({"saveId": save_id} if save_id else {}),
        **({"protagonistName": protagonist_name} if protagonist_name else {}),
    }
    return {**_details(actor, actor.get("心里话"), actor.get("属性"), actor.get("技能"), actor.get("装备"), saved=True),
            **_build_details(char_name, label, "", actor, baseline_loader, source_state=source_state),
            "source": provenance}, "matched"


def _build_details(name: str, plan_name: str, content: str, structured: dict | None,
                   baseline_loader: Callable[[], dict], *, source_state: Mapping | None = None) -> dict:
    from src.protocol.combat_guardrail import has_combat_content, revision_board

    if not has_combat_content(content, structured):
        return {}
    dossier_state = dict(source_state) if isinstance(source_state, Mapping) else {}
    board, review = revision_board(name, plan_name, content, baseline_loader(), dossier_state, structured)
    for plan in board.get("plans", ()):
        if isinstance(plan, dict):
            plan["exceptionEditable"] = True
    return {"build": board, "buildCompliance": review} if board["plans"] else {}


def has_build_abilities(board: dict | None) -> bool:
    return any(plan.get("skills") or plan.get("ascensions") for plan in (board or {}).get("plans", ()))


def _bounded_sections(sections: list[dict]) -> tuple[list[dict], bool]:
    available, shown = 24_000, []
    for section in sections:
        cost = len(section["heading"]) + len(section["text"]) + 48
        if cost > available:
            return shown, True
        shown.append(section)
        available -= cost
    return shown, False


def _with_stories(sections: list[dict], profile: dict) -> list[dict]:
    metadata = profile.get("metadata")
    stories = metadata.get("story_sections") if isinstance(metadata, dict) else None
    if not isinstance(stories, list):
        return sections
    pairs = {(story["title"], story["content"]) for story in stories
             if isinstance(story, dict) and _text(story.get("title")) and _text(story.get("content"))}
    labeled = []
    for section in sections:
        pair = (section["heading"], section["text"])
        if pair in pairs:
            section = {**section, "kind": "story"}
            pairs.remove(pair)
        labeled.append(section)
    return labeled


def read_character_panel(args: dict, *, source_page: Callable[[dict], dict] | None = None,
                         source_entry: dict | None = None, source_paths=None,
                         installed_portraits: Mapping[str, str] | None = None,
                         installed_gallery_urls: Mapping[str, tuple[str, ...]] | None = None,
                         baseline_loader: Callable[[], dict] | None = None,
                         installed_build: bool = False,
                         portrait_override: Mapping | None = None,
                         linked_dossier: Mapping | None = None,
                         dossiers_dir: Path | None = None,
                         source_state: Mapping | None = None,
                         service=None) -> dict:
    from src.protocol.rules_baseline import load_rules_baseline

    active_baseline = None

    def baseline():
        nonlocal active_baseline
        if active_baseline is None:
            active_baseline = (baseline_loader or load_rules_baseline)()
        return active_baseline

    ref = args.get("refId", "")
    if not ref or len(ref) > 512:
        raise ValueError("请使用来源阅读页的资料标识。")
    requested_save_id = str(args.get("saveId") or "").strip()
    save_ref = args.get("saveRef", "current")
    if requested_save_id == WORLDLINE_ENTRY_ONLY:
        save_ref = "none"
    selected = _SAVE_REF.fullmatch(save_ref)
    if not selected and save_ref not in {"none", "current"}:
        raise ValueError("请选择配置中的主聊天及有效存档行。")
    swipe = args.get("swipe")
    if swipe is not None and (selected is None or not re.fullmatch(r"[0-9]{1,6}", swipe)):
        raise ValueError("明确选择一行存档后再指定滑选。")

    role = ref.split(":", 1)[0]
    supported = role in _BOOK_ROLES
    if source_entry is not None and source_entry["ref_id"] == ref and source_entry["nextOffset"] is None:
        source = source_entry
    elif not supported and source_page is not None:
        source = source_page({**args, "offset": 0})
    else:
        source = inspect_local_reference(ref, limit=_SOURCE_LIMIT, source_paths=source_paths)
    portrait, saved, char_name = None, None, None
    gallery = []
    static = _details({}, None, {}, {})
    sections, limited = [], False
    save_state = "not_requested" if save_ref == "none" else "unresolved_identity"
    wl_info = resolve_worldline(
        WORLDLINE_ENTRY_ONLY if save_ref == "none" else requested_save_id,
        service=service,
        source_paths=source_paths,
        source_ref=ref,
    )
    if supported and source["nextOffset"] is None:
        content = source["content"]
        reading = source.get("readingView")
        authored = (reading if reading is not None else reading_view(source["title"], content))["sections"]
        profile, skills, equipment = _authored_objects(content)
        title_text = source["title"]
        is_reclassified_event = (
            ("[角色]" in title_text or "【角色】" in title_text)
            and classify_role_tagged_entry(title_text, content) == "event"
        )
        titled = None if is_reclassified_event else character_name_from_title(title_text, role)
        embedded_name = None if is_reclassified_event else _name(profile.get("characterName"))
        # Use the same evidence as the directory to distinguish a decorated title from another character.
        if not is_reclassified_event and (not (titled and embedded_name) or _directory_profile_matches({
            "name": titled, "title": title_text, "provenance": source.get("provenance_status"),
        }, embedded_name, _TITLE_NOTE.sub("", titled).rstrip())):
            char_name = embedded_name or titled
        if char_name:
            wl_info = resolve_worldline(
                WORLDLINE_ENTRY_ONLY if save_ref == "none" else requested_save_id,
                service=service,
                source_paths=source_paths,
                char_name=char_name,
                source_ref=ref,
            )
            traits, attrs = _authored_traits(authored, char_name)
            if embedded_name or "characterName" not in profile:
                traits = _merge_profile_object_traits(traits, profile)
                portrait = _portrait(profile, char_name)
                gallery = _gallery(profile)
                if installed_gallery_urls is not None:
                    indexed = set(installed_gallery_urls.get(ref, ()))
                    for photo in gallery:
                        photo["sources"] = [source for source in photo["sources"] if source["url"] in indexed]
                    gallery = [photo for photo in gallery if photo["sources"]]
            if portrait is None and role == "primary_dlc":
                if installed_portraits is None:
                    paths = get_source_paths() if source_paths is None else source_paths
                    fallback = archive_character_portrait(paths.get("char_archive_book"), char_name)
                else:
                    fallback = installed_portraits.get(ref)
                portrait = _portrait({"avatarUrl": fallback}, char_name)
            if portrait and installed_portraits is not None and installed_portraits.get(ref) != portrait["url"]:
                portrait.pop("key")
            static = _details(traits, profile.get("entranceQuote") if embedded_name else None, attrs, skills, equipment)
            build_content = _NON_READING.sub("\n", _FENCE.sub("\n", content))
            build = _build_details(char_name, "酒馆现装", build_content, None, baseline, source_state=source_state)
            static.update(build)
            if build:
                plans = (build.get("build") or {}).get("plans") or []
                plan0 = plans[0] if plans and isinstance(plans[0], dict) else {}
                if not static["skills"]:
                    static["skills"] = plan0.get("skills", [])
                if not static["attributes"]:
                    static["attributes"] = _plan_overview_attributes(plan0.get("attributes"))
                if not static["resources"]:
                    static["resources"] = _plan_overview_resources(plan0.get("resources"))
            if embedded_name:
                authored = _with_stories(authored, profile)
            if save_ref == "current" and ":file:" in ref and not installed_build and not requested_save_id:
                save_state = "selection_required"
            elif save_ref != "none":
                active_wl_id = wl_info.get("activeSaveId") or ""
                if (
                    selected is None
                    and not requested_save_id
                    and active_wl_id == WORLDLINE_ENTRY_ONLY
                    and wl_info.get("totalSaveCount")
                ):
                    saved = None
                    save_state = "missing_character"
                else:
                    saved, save_state = _saved_details(
                        char_name,
                        int(selected[1]) if selected else None,
                        int(swipe) if swipe is not None else None,
                        args,
                        baseline,
                        source_paths,
                        source_state=source_state,
                        chat_path=wl_info.get("chatPath"),
                        save_id="" if active_wl_id == WORLDLINE_ENTRY_ONLY else active_wl_id,
                        protagonist_name=wl_info.get("protagonistName") or "",
                    )
        sections, limited = _bounded_sections(authored)

    if isinstance(portrait_override, Mapping) and portrait_override.get("hasOverride") and portrait_override.get("active"):
        active = portrait_override["active"]
        override_key = str(active.get("portraitKey") or active.get("key") or "")
        portrait = {
            "url": active.get("url"),
            "key": override_key,
            "kind": active.get("kind"),
            "title": active.get("title") or "",
            "alt": f"{char_name or '角色'}立绘",
        }
        raw_items = portrait_override.get("items") or []
        ordered_items = [active, *(item for item in raw_items if item.get("id") != active.get("id"))]
        override_gallery = []
        seen_urls: set[str] = set()
        for idx, item in enumerate(ordered_items):
            item_key = str(item.get("portraitKey") or item.get("key") or "")
            item_url = item.get("url")
            if not item_key and not item_url:
                continue
            if isinstance(item_url, str) and item_url:
                seen_urls.add(item_url)
            override_gallery.append({
                "title": item.get("title") or ("主立绘" if idx == 0 else f"自定义立绘 {idx + 1}"),
                "sources": [{"url": item_url, "key": item_key, "kind": item.get("kind")}],
            })
        merged_gallery = [*override_gallery]
        for photo in gallery:
            photo_sources = [src for src in (photo.get("sources") or []) if src.get("url") not in seen_urls]
            if photo_sources:
                merged_gallery.append({**photo, "sources": photo_sources})
        gallery = merged_gallery

    narrative = char_name and any(section["heading"] not in _HEADINGS and is_display_text(section["text"]) for section in sections)
    available = bool(portrait or gallery or saved or any(static.values()) or narrative)
    label = {"refId": ref, "label": source["source_label"], "title": source["title"],
             "contentSHA256": source["contentSHA256"], "viewURL": _url(ref, args), "rawURL": _url(ref, args, raw=True)}
    fallback = {}
    if (save_ref == "current" and saved and not static["skills"]
            and not has_build_abilities(static.get("build")) and has_build_abilities(saved.get("build"))):
        fallback["buildFallback"] = {"sourceLabel": _SAVED_BUILD_LABEL, "source": saved["source"]}
    extras = {}
    if portrait_override is not None:
        extras["portraitOverride"] = dict(portrait_override)
    normalized_linked = _normalize_linked_dossier(linked_dossier)
    if normalized_linked is None and dossiers_dir is not None and supported:
        normalized_linked = resolve_linked_dossier(
            dossiers_dir,
            ref,
            char_name=char_name,
            content_sha256=source.get("contentSHA256"),
        )
    if normalized_linked is not None or linked_dossier is not None or portrait_override is not None:
        extras["linkedDossier"] = normalized_linked
    return {"available": available, "reason": None if available else ("no_panel" if supported else "unsupported_source"),
            "characterName": char_name, "source": label, "portrait": portrait, "gallery": gallery, "static": static,
            "saved": saved, "saveState": save_state, "sections": sections, "sectionsLimited": limited,
            "activeSaveId": wl_info.get("activeSaveId") or WORLDLINE_ENTRY_ONLY,
            "protagonistName": wl_info.get("protagonistName") or "",
            "protagonistAvatar": wl_info.get("protagonistAvatar") or "",
            "hasSaveData": bool(wl_info.get("hasSaveData")),
            "worldlines": wl_info.get("worldlines") or [],
            **fallback, **extras}
