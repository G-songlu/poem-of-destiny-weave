"""为创作聊天发现同系列另存或由本作角色明确挂载的世界书。"""

from __future__ import annotations

import base64
import json
import os
import re
import stat
import struct
from copy import deepcopy
from functools import lru_cache
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.core.readonly_assets import (
    directory_members, file_info, read_bytes, read_json,
    unlinked_directory as _unlinked_directory, unlinked_stat as _unlinked_stat,
)
from src.core.safety import filesystem_path

_PREFIXES = {"official_worldbook": "世界书", "candlc_framework": "canDLC", "primary_dlc": "DLC"}
_NAMES = {role: re.compile(rf"(?i:{re.escape(prefix)})((?:[0-9]{{1,4}}\.){{1,3}}[0-9]{{1,4}})\.json")
          for role, prefix in _PREFIXES.items()}
_NAMES["official_worldbook"] = re.compile(
    r"(?:世界书|命定之诗与黄昏之歌)v?((?:[0-9]{1,4}\.){1,3}[0-9]{1,4})\.json", re.I)
_UID = re.compile(r"0|[1-9][0-9]{0,19}")
_ARCHIVE_DIRS = {"backup", "backups", "archive", "archives", "备份"}
_BOUND = "bound_worldbook"
_PROTOCOL = "candlc_framework"
_PROTOCOL_TITLE = "更复杂与全面的战斗协议"
_LEAF = re.compile(r'[^/\\:<>"|?*\x00-\x1f]+')


@dataclass(frozen=True)
class DiscoveredWorldbook:
    role: str
    filename: str
    version: str | None
    entries: tuple[dict[str, Any], ...]

    def ref_id(self, uid: int | str) -> str:
        if not _UID.fullmatch(str(uid)):
            raise ValueError("请选择世界书中的有效条目编号。")
        return f"{self.role}:file:{self.filename}:uid:{uid}"


def _version(role: str, name: str) -> str | None:
    pattern = _NAMES.get(role)
    match = pattern.fullmatch(name) if pattern else None
    return match[1] if match else None


def _version_order(version: str) -> tuple[int, ...]:
    numbers = [int(part) for part in version.split(".")]
    return tuple((numbers + [0] * 4)[:4])


def _live_root(config: Mapping[str, Any]) -> Path | None:
    root_value = (config.get("tauritavern") or config.get("tavern") or {}).get("live_data_root")
    return Path(root_value).absolute() if root_value else None


def _configured_path(config: Mapping[str, Any], role: str) -> Path | None:
    root = _live_root(config)
    path_value = (config.get("sources") or {}).get(role)
    if root is None or not path_value:
        return None
    configured = root / Path(path_value)
    if ".." in configured.parts or not configured.is_relative_to(root):
        return None
    subdirs = configured.relative_to(root).parts[:-1]
    if any(part.startswith(".") or part.casefold() in _ARCHIVE_DIRS for part in subdirs):
        return None
    return configured


def chat_directories(directory: Path | None) -> tuple[Path, ...]:
    """Limit sibling discovery to the same card series directly under chats/."""
    if directory is None:
        return ()
    directory = Path(directory)
    version = re.fullmatch(r"(.+?)v\d+(?:\.\d+)+", directory.name, re.I)
    if directory.parent.name.casefold() != "chats" or not version:
        return (directory,)
    pattern = re.compile(re.escape(version[1]) + r"v\d+(?:\.\d+)+", re.I)
    return tuple(sorted((p for p in directory_members(directory.parent)
                         if pattern.fullmatch(p.name) and _unlinked_directory(p)),
                        key=lambda p: (p != directory, p.name)))


def worldbook_folder(config: Mapping[str, Any], role: str) -> Path:
    configured = _configured_path(config, role)
    if configured is None or (role == "official_worldbook" and configured.parent.name.casefold() == "characters"):
        return _live_root(config) / "worlds"
    return configured.parent


def _scope(config: Mapping[str, Any], role: str, *, allow_missing: bool = False) -> tuple[Path, str] | None:
    configured = _configured_path(config, role)
    if configured is None:
        return None
    version = _version(role, configured.name)
    if not version and role == "official_worldbook" and configured.parent.name.casefold() == "characters":
        # Players may rename the PNG on import (e.g. v4.31 for a V4.3.4 card).
        card_version = ""
        info = file_info(configured)
        if info:
            try:
                if configured.suffix.casefold() == ".png":
                    _, card_version = _png_asset(configured, _file_stamp(info))
                elif configured.suffix.casefold() == ".json":
                    card_version = (read_json(configured).get("data") or {}).get("character_version") or ""
            except (OSError, ValueError, AttributeError):
                pass
        match = re.fullmatch(r"v?(\d+(?:\.\d+)+)", str(card_version).strip(), re.I)
        match = match or re.search(r"v(\d+(?:\.\d+)+)$", configured.stem, re.I)
        version = match[1] if match else "0"
    if version is None or not _unlinked_directory(configured.parent):
        return None
    info = _unlinked_stat(configured)
    if info is None and allow_missing:
        return configured, version
    if info is None or not stat.S_ISREG(info.st_mode):
        return None
    return configured, version


def _file_stamp(info: os.stat_result) -> tuple[int, ...]:
    # Windows 的路径和已打开句柄对 st_ctime 的含义可能不同。
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _read_json(path: Path) -> Any:
    try:
        return read_json(path)
    except (OSError, UnicodeError, ValueError):
        return None


def character_card(raw: bytes) -> dict:
    """Read the card document, preferring CCv3 over its CCv2 compatibility copy."""
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        card = json.loads(raw)
    else:
        cards = {}
        offset = 8
        while offset + 12 <= len(raw):
            size, kind = struct.unpack_from(">I4s", raw, offset)
            start = offset + 8
            offset += size + 12
            if offset > len(raw):
                raise ValueError("角色卡 PNG 的区块不完整。")
            if kind == b"IEND":
                break
            if kind == b"tEXt":
                key, _, value = raw[start:start + size].partition(b"\0")
                if key in (b"ccv3", b"chara"):
                    cards[key] = value
        for key in (b"ccv3", b"chara"):
            try:
                card = json.loads(base64.b64decode(cards[key], validate=True))
                if isinstance(card, dict) and isinstance(card.get("data"), dict):
                    return card
            except (KeyError, ValueError, UnicodeError):
                continue
        raise ValueError("角色卡 PNG 缺少可读的 CCv2/CCv3 卡片资料。")
    if not isinstance(card, dict):
        raise ValueError("世界书或角色卡需要 JSON 对象。")
    return card


_CARD_ALIASES = {"id": "uid", "keys": "key", "secondary_keys": "keysecondary", "insertion_order": "order",
                 "case_sensitive": "caseSensitive", "match_whole_words": "matchWholeWords",
                 "exclude_recursion": "excludeRecursion", "prevent_recursion": "preventRecursion",
                 "delay_until_recursion": "delayUntilRecursion", "scan_depth": "scanDepth",
                 "group_override": "groupOverride", "group_weight": "groupWeight", "display_index": "displayIndex",
                 "use_group_scoring": "useGroupScoring", "ignore_budget": "ignoreBudget",
                 "selective_logic": "selectiveLogic", "outlet_name": "outletName"}


def worldbook_fields(raw: dict) -> dict:
    ext = raw.get("extensions")
    fields = {**(ext if isinstance(ext, dict) else {}), **raw}
    for alias, native in _CARD_ALIASES.items():
        if alias in fields:
            fields.setdefault(native, fields[alias])
    if isinstance(ext, dict) and "position" in ext and "keys" in raw:
        fields["position"] = ext["position"]
    elif fields.get("position") in ("before_char", "after_char"):
        fields["position"] = int(fields["position"] == "after_char")
    if "enabled" in raw:
        fields.setdefault("disable", not raw["enabled"])
    return fields


def _worldbook(document: dict) -> dict:
    if "entries" in document:
        return document
    data = document.get("data")
    book = data.get("character_book") if isinstance(data, dict) else None
    if not isinstance(book, dict) or not isinstance(book.get("entries"), list):
        raise ValueError("角色卡缺少内嵌世界书。")
    entries = {}
    reserved = {str(row.get("uid", row.get("id"))) for row in book["entries"] if isinstance(row, dict)}
    next_uid = 0
    for row in book["entries"]:
        if not isinstance(row, dict):
            continue
        item = worldbook_fields(row)
        if "uid" not in item:
            while str(next_uid) in reserved:
                next_uid += 1
            item["uid"] = next_uid
            next_uid += 1
        uid = str(item.get("uid"))
        if not _UID.fullmatch(uid) or uid in entries:
            raise ValueError("角色卡内嵌世界书缺少有效或唯一的条目编号。")
        entries[uid] = item
    return {**book, "entries": entries}


def decode_worldbook(raw: bytes) -> dict:
    return _worldbook(character_card(raw))


@lru_cache(maxsize=4)
def _png_asset(path: Path, stamp: tuple) -> tuple[dict, str]:
    document = character_card(read_bytes(path))
    return _worldbook(document), (document.get("data") or {}).get("character_version") or ""


def read_worldbook(path: Path) -> dict:
    path = Path(path)
    if path.suffix.lower() == ".png":
        info = file_info(path)
        if info is None:
            raise FileNotFoundError(f"找不到角色卡：{path}")
        return deepcopy(_png_asset(path, _file_stamp(info))[0])
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError("世界书需要 JSON 对象。")
    return _worldbook(data)


def _normalized_entries(data: Any) -> tuple[dict[str, Any], ...]:
    collection = data.get("entries") if isinstance(data, dict) else None
    if isinstance(collection, dict):
        collection = collection.values()
    elif not isinstance(collection, list):
        return ()
    rows = [item for item in collection if isinstance(item, dict) and _UID.fullmatch(str(item.get("uid")))]
    counts = Counter(str(item["uid"]) for item in rows)
    return tuple(item for item in rows if counts[str(item["uid"])] == 1 and isinstance(item.get("content"), str))


def _anchors(items: Iterable[dict[str, Any]]) -> set[tuple[str, str]]:
    return {(str(item["uid"]), item["comment"].strip()) for item in items
            if isinstance(item.get("comment"), str) and item["comment"].strip()}


def _entries(path: Path) -> tuple[dict[str, Any], ...]:
    try:
        return _normalized_entries(read_worldbook(path))
    except (OSError, ValueError):
        return ()


def stable_worldbook_anchors(data: Any) -> set[tuple[str, str]]:
    """Extract the same UID/title pairs used for same-series discovery from an already-read book."""
    return _anchors(_normalized_entries(data))


def _safe_leaf(name: Any) -> bool:
    return (isinstance(name, str) and name == name.strip() and not name.startswith(".")
            and not name.endswith(".") and bool(_LEAF.fullmatch(name)))


def world_info_settings(document: Any) -> dict:
    if not isinstance(document, dict):
        return {}
    nested = document.get("world_info_settings")
    return {**{k: v for k, v in document.items() if k.startswith("world_info") and k != "world_info_settings"},
            **(nested if isinstance(nested, dict) else {})}


def resolve_settings_file(config: Mapping[str, Any]) -> Path | None:
    """优先使用显式配置的 settings_file，未填时自动探测 live_data_root/settings.json（兼容原版 SillyTavern）。"""
    configured = _configured_path(config, "settings_file")
    if configured is not None:
        return configured
    root = _live_root(config)
    if root is None:
        return None
    candidate = root / "settings.json"
    return candidate if file_info(candidate) else None


def _extract_version_tuple(raw_version: str, *fallbacks: str) -> tuple[int, ...]:
    for text in (raw_version, *fallbacks):
        if not text:
            continue
        match = re.search(r"v?((?:[0-9]{1,4}\.){1,3}[0-9]{1,4})", str(text), re.I)
        if match:
            return _version_order(match[1])
    return (0, 0, 0, 0)


_OFFICIAL_CORE_TITLES = frozenset({
    "[本体][额外设定]角色生成", "[本体]角色生成",
    "[本体][额外设定]核心数值表", "[本体]核心数值表",
    "[本体][额外设定]战斗协议", "[本体]战斗协议",
})


@lru_cache(maxsize=16)
def _card_meta(path: Path, stamp: tuple) -> tuple[str, str, str, bool, bool]:
    """返回 (card_name, main_worldbook, card_version, is_official_mingding, has_embedded_book)。"""
    try:
        doc = character_card(read_bytes(path))
        data = doc.get("data") if isinstance(doc, dict) else None
        if not isinstance(data, dict):
            return "", "", "", False, False
        cname = str(data.get("name") or "").strip()
        main = str((data.get("extensions") or {}).get("world") or "").strip()
        cver = str(data.get("character_version") or "").strip()
        book = data.get("character_book")
        entries_raw = book.get("entries") if isinstance(book, dict) else None
        has_book = isinstance(entries_raw, (list, dict)) and bool(entries_raw)
        is_official = ("命定之诗" in cname) or ("命定之诗" in main) or ("命定之诗" in path.stem)
        if not is_official and has_book:
            items = entries_raw.values() if isinstance(entries_raw, dict) else entries_raw
            core_hits = 0
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("comment") or item.get("name") or "").strip()
                content = str(item.get("content") or "").lstrip()
                if (title in _OFFICIAL_CORE_TITLES
                        or content.startswith(("<角色生成>", "<核心数值总表>", "<战斗协议>"))):
                    core_hits += 1
                    if core_hits >= 2:
                        is_official = True
                        break
        return cname, main, cver, is_official, has_book
    except (OSError, ValueError, AttributeError):
        return "", "", "", False, False


@lru_cache(maxsize=8)
def _card_mount(path: Path, stamp: tuple) -> tuple[str, str]:
    cname, main, _, _, _ = _card_meta(path, stamp)
    return cname, main


@lru_cache(maxsize=8)
def _mount_settings(path: Path, stamp: tuple):
    return world_info_settings(_read_json(path)).get("world_info")


def _series_prefix(name: str) -> str | None:
    match = re.fullmatch(r"(.+?)v\d+(?:\.\d+)*", name.strip(), re.I)
    return match[1] if match else None


def discover_official_character_card(config: Mapping[str, Any]) -> tuple[Path | None, str, str]:
    """定位或从 live_data_root/characters/ 自动反查本作绑定角色卡，返回 (path, card_name, main_worldbook)。"""
    root = _live_root(config)
    if root is None:
        return None, "", ""
    chars_dir = root / "characters"
    official = _configured_path(config, "official_worldbook")
    if official and official.parent == chars_dir and (stamp := file_info(official)):
        cname, main = _card_mount(official, _file_stamp(stamp))
        return official, cname, main

    chat = _configured_path(config, "chats_dir")
    if chat and _unlinked_directory(chars_dir):
        for suffix in (".png", ".json"):
            direct = chars_dir / (chat.name + suffix)
            if (stamp := file_info(direct)):
                cname, main = _card_mount(direct, _file_stamp(stamp))
                return direct, cname, main

    if not _unlinked_directory(chars_dir):
        return None, "", ""

    candidates: list[tuple[Path, os.stat_result, str, str, str, bool, bool]] = []
    for member in directory_members(chars_dir):
        if member.suffix.casefold() not in (".png", ".json"):
            continue
        stamp = file_info(member)
        if stamp is None:
            continue
        cname, main, cver, is_official, has_book = _card_meta(member, _file_stamp(stamp))
        if cname or main or has_book:
            candidates.append((member, stamp, cname, main, cver, is_official, has_book))

    if not candidates:
        return None, "", ""

    def _rank(row: tuple[Path, os.stat_result, str, str, str, bool, bool]):
        path, st, cname, main, cver, _, has_book = row
        return (
            _extract_version_tuple(cver, path.stem, cname),
            int(has_book),
            int(path.suffix.casefold() == ".png"),
            st.st_mtime_ns,
            path.name,
        )

    # 1. 按已配置 official_worldbook（如 worlds/命定之诗与黄昏之歌v4.3.json）反查绑定角色卡
    if official is not None:
        official_stem = official.stem.casefold()
        matched = [row for row in candidates
                   if row[3].casefold() == official_stem or row[2].casefold() == official_stem]
        if matched:
            best = max(matched, key=_rank)
            return best[0], best[2], best[3]

    # 2. 按已配置 chats_dir（如 chats/命定之诗与黄昏之歌v4.3，即便角色卡文件名为 v4.3.4.png）反查绑定角色卡
    if chat is not None:
        chat_cf = chat.name.casefold()
        chat_prefix = _series_prefix(chat.name)
        matched = [row for row in candidates
                   if row[2].casefold() == chat_cf or row[3].casefold() == chat_cf or row[0].stem.casefold() == chat_cf]
        if not matched and chat_prefix:
            pref_cf = chat_prefix.casefold()
            matched = [row for row in candidates
                       if (_series_prefix(row[2]) or "").casefold() == pref_cf
                       or (_series_prefix(row[3]) or "").casefold() == pref_cf
                       or (_series_prefix(row[0].stem) or "").casefold() == pref_cf]
        if matched:
            best = max(matched, key=_rank)
            return best[0], best[2], best[3]

    # 3. 零配置或官方世界书为本作系列时，自动探测 characters/ 中的《命定之诗》官方角色卡
    allow_official_auto = (
        official is None
        or "命定之诗" in official.stem
        or official.stem.startswith("世界书")
    )
    if allow_official_auto:
        official_cards = [row for row in candidates if row[5]]
        if official_cards:
            best = max(official_cards, key=_rank)
            return best[0], best[2], best[3]

    return None, "", ""


def discover_official_worldbook_path(config: Mapping[str, Any]) -> Path | None:
    """未显式配置 official_worldbook 时，自动从 characters/ 或 worlds/ 探测官方卡与世界书。"""
    root = _live_root(config)
    if root is None:
        return None
    card, _, main = discover_official_character_card(config)
    if card is not None:
        if main and _safe_leaf(main):
            world_path = root / "worlds" / (main if main.endswith(".json") else main + ".json")
            if file_info(world_path) and _entries(world_path):
                return world_path
        if _entries(card):
            return card
    worlds_dir = root / "worlds"
    if _unlinked_directory(worlds_dir):
        world_candidates: list[tuple[tuple[int, ...], str, Path]] = []
        for member in directory_members(worlds_dir):
            ver = _version("official_worldbook", member.name)
            if ver is not None and file_info(member) and _entries(member):
                world_candidates.append((_version_order(ver), member.name, member))
        if world_candidates:
            return max(world_candidates)[2]
    return None


def discover_chats_dir(config: Mapping[str, Any]) -> Path | None:
    """未显式配置 chats_dir 时，自动按官方角色卡 card.stem / card_name 定位 live_data_root/chats/ 对应目录。"""
    root = _live_root(config)
    if root is None:
        return None
    chats_root = root / "chats"
    if not _unlinked_directory(chats_root):
        return None

    card, card_name, main = discover_official_character_card(config)
    official = _configured_path(config, "official_worldbook")
    raw_names = [
        card.stem if card is not None else "",
        card_name,
        main,
        official.stem if official is not None else "",
    ]
    names = list(dict.fromkeys(name.strip() for name in raw_names if isinstance(name, str) and name.strip() and _safe_leaf(name.strip())))
    if not names:
        return None

    # 1. 精确目录名优先（原版 ST 通常以角色卡名或 card.stem 命名聊天目录）
    for name in names:
        candidate = chats_root / name
        if _unlinked_directory(candidate):
            return candidate

    # 2. 同系列版本目录兜底（例如卡名 v4.3 对应 chats/命定之诗与黄昏之歌v4.31）
    prefixes = list(dict.fromkeys(pref for name in names if (pref := _series_prefix(name))))
    if not prefixes:
        return None
    subdirs = [member for member in directory_members(chats_root) if _unlinked_directory(member)]
    for pref in prefixes:
        pattern = re.compile(re.escape(pref) + r"v\d+(?:\.\d+)*", re.I)
        matched = [folder for folder in subdirs if pattern.fullmatch(folder.name)]
        if matched:
            def _chat_folder_rank(folder: Path):
                latest_mtime = 0
                for child in directory_members(folder):
                    if child.suffix.casefold() == ".jsonl" and (info := file_info(child)):
                        latest_mtime = max(latest_mtime, info.st_mtime_ns)
                return (latest_mtime, _extract_version_tuple("", folder.name), folder.name)
            return max(matched, key=_chat_folder_rank)
    return None


def active_tavern_worldbooks(config: Mapping[str, Any]) -> dict:
    root = _live_root(config)
    settings = resolve_settings_file(config)
    info = _mount_settings(settings, _file_stamp(stamp)) if settings and (stamp := file_info(settings)) else None
    available = isinstance(info, dict) and any(isinstance(info.get(k), list) for k in ("globalSelect", "charLore"))
    info = info if isinstance(info, dict) else {}
    chat = _configured_path(config, "chats_dir")
    card, card_name, main = discover_official_character_card(config)
    preferred = [n for n in (card.stem if card else "", card_name, chat.name if chat else "") if n]
    names = set(preferred)
    card_names = {n for n in (card.stem if card else "", card_name) if n}
    matches = [row for row in info.get("charLore") or [] if isinstance(row, dict) and row.get("name") in names]
    extra: list[str] = []
    if len(matches) == 1:
        raw_extra = matches[0].get("extraBooks")
        if isinstance(raw_extra, list):
            extra = list(raw_extra)
    elif len(matches) > 1:
        by_name: dict[str, list[dict]] = {}
        for row in matches:
            by_name.setdefault(str(row.get("name") or ""), []).append(row)
        # 若同一精准名称在 charLore 中出现多条互相冲突的记录，则保持保守不擅自合并扩权
        if len(by_name) == 1:
            extra = []
        else:
            picked_rows: list[dict] = []
            for key in preferred:
                group = by_name.get(key)
                if not group:
                    continue
                if len(group) > 1:
                    picked_rows = []
                    break
                row = group[0]
                raw_extra = row.get("extraBooks")
                if key in card_names and isinstance(raw_extra, list) and raw_extra:
                    picked_rows = [row]
                    break
                picked_rows.append(row)
            for row in picked_rows:
                raw_extra = row.get("extraBooks")
                if isinstance(raw_extra, list):
                    for item in raw_extra:
                        if isinstance(item, str) and item not in extra:
                            extra.append(item)
    def paths(values):
        if not root or not isinstance(values, list):
            return ()
        files = []
        for name in values:
            if _safe_leaf(name):
                path = root / "worlds" / (name if name.endswith(".json") else name + ".json")
                if file_info(path) and path not in files:
                    files.append(path)
        return tuple(files)
    global_books, char_extra, main_books = paths(info.get("globalSelect")), paths(extra), paths([main])
    return {"settings_available": available, "global_books": global_books, "char_extra_books": char_extra,
            "char_main_books": main_books, "active_names": frozenset(p.name for p in (*global_books, *char_extra, *main_books))}


def _bound_paths(config: Mapping[str, Any]) -> tuple[Path, ...]:
    state = active_tavern_worldbooks(config)
    return tuple(dict.fromkeys((*state["global_books"], *state["char_extra_books"], *state["char_main_books"])))


_PROTOCOL_SECTIONS = {"核心数值表": "核心数值总表", "品质效果限定": "品质效果限定规则",
                      "战斗协议": "战斗协议", "状态规则": "状态规则", "登神长阶": "登神长阶",
                      "角色辅助指导": "角色辅助指导", "技能装备道具生成规则": "技能装备道具生成规则"}


def protocol_section(entry):
    title = str(entry.get("comment") or entry.get("name") or "").strip()
    if title.startswith("[本体]"):
        return ""
    content = str(entry.get("content") or "").lstrip()
    for label, tag in _PROTOCOL_SECTIONS.items():
        if title == label or f"[{label}]" in title or content.startswith("<" + tag + ">"):
            return label
    return ""


def _content_entry(row):
    return bool(re.search(r"[\[【](?:角色|事件|事件链)[\]】]", str(row.get("comment") or "")))


def _protocol_entry(items: Iterable[dict[str, Any]], filename="") -> bool:
    named = False
    sections = set()
    for item in items:
        title = str(item.get("comment") or "")
        if item.get("disable") or title.startswith("[本体]"):
            continue
        section = protocol_section(item)
        if section:
            sections.add(section)
        named |= _PROTOCOL_TITLE in title
    return named or bool(sections and _PROTOCOL_TITLE in filename) or (
        "核心数值表" in sections and bool(sections.intersection({"品质效果限定", "战斗协议"})))


@lru_cache(maxsize=64)
def _mounted_book_flags(path: Path, stamp: tuple):
    rows = _entries(path)
    content = any(_content_entry(row) for row in rows)
    return _protocol_entry(rows, path.stem), content


def active_extension(config, official: Path | None):
    state = active_tavern_worldbooks(config)
    candidates = [(p, scope) for key, scope in (("char_extra_books", "char_extra"), ("global_books", "global"),
                                                  ("char_main_books", "char_main")) for p in state[key]]
    if not state["settings_available"] and (combined := _configured_path(config, "primary_dlc")):
        candidates.append((combined, "configured"))
    for path, scope in candidates:
        stamp = file_info(path)
        if path != official and stamp and _mounted_book_flags(path, _file_stamp(stamp))[0]:
            return path, scope, state["settings_available"]
    return None, "", state["settings_available"]


def _attached_role(path: Path, config: Mapping[str, Any]) -> str:
    if (path.stem.casefold().startswith("candlc") or _PROTOCOL_TITLE in path.stem
            or path == _configured_path(config, _PROTOCOL)):
        return _PROTOCOL
    return next((role for role in _NAMES if _configured_path(config, role) and _version(role, path.name) is not None), _BOUND)


def _bound_book(path: Path, config: Mapping[str, Any], selected: Iterable[str]) -> DiscoveredWorldbook | None:
    role = _attached_role(path, config)
    if role not in selected and (role == _PROTOCOL or _PROTOCOL not in selected):
        return None
    entries = _entries(path)
    if role != _PROTOCOL and _protocol_entry(entries):
        role = _PROTOCOL
    if role not in selected or not entries:
        return None
    configured = _configured_path(config, role)
    if configured is not None and path.parent != worldbook_folder(config, role):
        # 现有同系列文件引用只存 basename，不能用另一目录中的同名项接管。
        return None
    return DiscoveredWorldbook(role, path.name, _version(role, path.name), entries)


def attached_content_paths(config):
    """The filename is part of a mounted book's identity, independent of its entry UIDs."""
    bound_paths = _bound_paths(config)
    if not bound_paths:
        return
    configured = {_configured_path(config, role) for role in ("official_worldbook", "primary_dlc", "char_archive_book",
                                                               "database_worldbook", "haewood_db", "summary_worldbook")}
    if _configured_path(config, "official_worldbook") is None:
        configured.add(discover_official_worldbook_path(config))
    for path in bound_paths:
        if path in configured:
            continue
        role = _attached_role(path, config)
        if role in ("primary_dlc", "official_worldbook"):
            continue
        if (info := file_info(path)) is None:
            continue
        protocol, contains_content = _mounted_book_flags(path, _file_stamp(info))
        if contains_content or (role != _PROTOCOL and not protocol):
            yield path


def _different_book(role: str, path: Path, version: str, anchors: set[tuple[str, str]]) -> DiscoveredWorldbook | None:
    entries = _entries(path)
    candidates = _anchors(entries)
    matches = bool(anchors & candidates)
    if not matches and role == "official_worldbook":
        core_titles = {"[本体][额外设定]角色生成", "[本体][额外设定]核心数值表", "[本体][额外设定]战斗协议"}
        matches = len(core_titles & {title for _, title in anchors} & {title for _, title in candidates}) >= 2
    if not matches or (role != _PROTOCOL and _protocol_entry(entries)):
        return None
    return DiscoveredWorldbook(role, path.name, version, entries)


def discover_worldbooks(config: Mapping[str, Any], *, roles: Iterable[str] | None = None,
                        previous_anchors: Mapping[str, set[tuple[str, str]]] | None = None) -> list[DiscoveredWorldbook]:
    """同时提供本作角色的明确挂载，以及同系列数字较新的可信候选。"""
    books = []
    selected = set(roles) if roles is not None else {*_NAMES, _BOUND}
    if not selected.intersection({*_NAMES, _BOUND}):
        return books
    bound = set(_bound_paths(config))
    configured = {_configured_path(config, role) for role in (config.get("sources") or {})}
    if bound and _configured_path(config, "official_worldbook") is None:
        configured.add(discover_official_worldbook_path(config))
    for path in sorted(bound - configured, key=lambda file: file.name):
        if (book := _bound_book(path, config, selected)) is not None:
            books.append(book)
    if _BOUND in selected:
        seen = {book.filename for book in books}
        for path in bound:
            if path.name in seen or _attached_role(path, config) in ("primary_dlc", "official_worldbook"):
                continue
            if path in configured and path != _configured_path(config, _PROTOCOL):
                continue
            info = file_info(path)
            if info and _mounted_book_flags(path, _file_stamp(info))[1]:
                rows = tuple(row for row in _entries(path) if _content_entry(row))
                books.append(DiscoveredWorldbook(_BOUND, path.name, None, rows))
    for role in _NAMES:
        previous = (previous_anchors or {}).get(role) or set()
        if role not in selected or (scope := _scope(config, role, allow_missing=bool(previous))) is None:
            continue
        configured, baseline = scope
        floor = _version_order(baseline)
        folder = worldbook_folder(config, role)
        try:
            paths = sorted(directory_members(folder), key=lambda p: p.name)
        except OSError:
            continue
        candidates = [(p, version) for p in paths
                      if p not in bound and (version := _version(role, p.name)) is not None
                      and _version_order(version) > floor]
        if not candidates:
            continue
        anchors = _anchors(_entries(configured)) or previous
        if anchors:
            for path, version in candidates:
                if (book := _different_book(role, path, version, anchors)) is not None:
                    books.append(book)
    return books


def resolve_worldbook_reference(ref_id: str, config: Mapping[str, Any]) -> tuple[DiscoveredWorldbook, dict[str, Any]] | None:
    """按命名文件回读。返回 None 让调用方沿用旧的来源引用。"""
    parts = ref_id.split(":")
    if parts[1:2] != ["file"]:
        return None
    if len(parts) != 5 or parts[3] != "uid" or not _UID.fullmatch(parts[-1]):
        raise ValueError("请选择检索结果中带明确文件名的世界书条目。")
    role, _, filename, _, uid = parts
    lower_name = filename.casefold()
    if role not in {*_NAMES, _BOUND} or not _safe_leaf(filename) or not (
        lower_name.endswith(".json") or (role == "official_worldbook" and lower_name.endswith(".png"))
    ):
        raise ValueError("请选择检索结果中带明确文件名的世界书条目。")
    configured = _configured_path(config, role)
    bound = next((path for path in _bound_paths(config) if path.name == filename
                  and (configured is None or worldbook_folder(config, role) == path.parent)), None)
    if bound is not None:
        if role == _BOUND and bound in attached_content_paths(config):
            rows = _entries(bound)
            if _attached_role(bound, config) == _PROTOCOL or _protocol_entry(rows, bound.stem):
                rows = tuple(row for row in rows if _content_entry(row))
            book = DiscoveredWorldbook(role, bound.name, None, rows)
        else:
            book = _bound_book(bound, config, {role})
    elif role == _BOUND:
        book = None
    elif role == "official_worldbook" and lower_name.endswith(".png"):
        discovered_official = discover_official_worldbook_path(config)
        png_path = None
        for cand in (configured, discovered_official):
            if cand is not None and cand.name == filename and file_info(cand):
                png_path = cand
                break
        if png_path is None and (root := _live_root(config)):
            cand = root / "characters" / filename
            if file_info(cand):
                png_path = cand
        book = None
        if png_path is not None:
            entries = _entries(png_path)
            if entries:
                card_ver = ""
                if info := file_info(png_path):
                    try:
                        _, card_ver = _png_asset(png_path, _file_stamp(info))
                    except (OSError, ValueError):
                        card_ver = ""
                book = DiscoveredWorldbook(role, png_path.name, card_ver or None, entries)
    else:
        version = _version(role, filename)
        if version is None:
            raise ValueError("请选择检索结果中带明确文件名的世界书条目。")
        scope = _scope(config, role)
        if scope is None:
            raise FileNotFoundError("无法核对该系列的配置世界书。")
        configured, _ = scope
        if filename == configured.name:
            book = DiscoveredWorldbook(role, filename, version, _entries(configured))
        else:
            anchors = _anchors(_entries(configured))
            book = _different_book(role, worldbook_folder(config, role) / filename, version, anchors) if anchors else None
    if book is not None:
        for item in book.entries:
            if str(item["uid"]) == uid:
                return book, item
    raise FileNotFoundError(f"在 {filename} 找不到可唯一确认的世界书条目。")
