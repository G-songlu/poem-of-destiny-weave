"""流式只读扫描聊天存档并提取最新主控状态与立绘。"""

from __future__ import annotations

import json
import re
import stat
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

from src.domain.character.build_fields import ASCENSION_GROUPS, normalize_ascension_entries
from src.domain.knowledge_base import _normalized_character_name, _worldbook_rows
from src.core.safety import filesystem_path, get_database_worldbook_path, get_source_paths, load_config, sha256_text
from src.core.scanner import parse_life_tier

from .. import asset_index as _asset_index
from .custom_start import (
    normalize_rarity_code,
    rarity_code_to_cn,
    _convert_effects_to_dict,
    _split_list_field,
)
from .normalization import FIVE_ATTR_KEYS, level_to_life_tier

# ==================== 酒馆存档主控流式只读发现与建档接管 ====================

TIER_DISPLAY_LABELS: dict[int, str] = {
    1: "第一层级 · 普通",
    2: "第二层级 · 中坚",
    3: "第三层级 · 精英",
    4: "第四层级 · 史诗",
    5: "第五层级 · 传说",
    6: "第六层级 · 神话",
    7: "第七层级 · 神祇",
}
_TAVERN_SAVE_CACHE_LOCK = Lock()
_TAVERN_SAVE_CACHE: dict[str, tuple[tuple[int, int], dict[str, Any] | None]] = {}
_DATABASE_WORLDBOOK_CACHE: dict[str, tuple[tuple[int, int], dict[str, dict[str, Any]]]] = {}
_HAEWOOD_DB_CACHE = _DATABASE_WORLDBOOK_CACHE
_TAIL_WINDOW_SIZES = (1 * 1024 * 1024, 4 * 1024 * 1024, 8 * 1024 * 1024, 16 * 1024 * 1024)
_STAT_DATA_BYTES = b"stat_data"
_HERO_BYTES = "主角".encode("utf-8")
_SAVE_HEADER_FIELD_RE = re.compile(r"^\s*(姓名|身份|性别|年龄|天赋水平|起始地点)\s*[:：]\s*(.+?)\s*$")
_TP_BLOCK_RE = re.compile(r"<tp>\s*([\s\S]*?)\s*</tp>", re.IGNORECASE)
_GAMETXT_BLOCK_RE = re.compile(r"<gametxt>\s*([\s\S]*?)\s*</gametxt>", re.IGNORECASE)
_STRIP_SYSTEM_BLOCKS_RE = re.compile(
    r"<(?P<system_tag>UpdateVariable|recorder_after_format|thoughts|summary|options|Analysis|JSONPatch|style|lilith)\b[^>]*>[\s\S]*?</(?P=system_tag)\s*>"
    r"|<!--[\s\S]*?-->"
    r"|<StatusPlaceHolderImpl\s*/?>",
    re.IGNORECASE,
)
_SHELL_TAG_RE = re.compile(r"</?(?:recorder_output|recorder_body|gametxt|tp|customized|item_info|char_info|scene_info)\b[^>]*>", re.IGNORECASE)
_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_INLINE_HTML_TAG_RE = re.compile(r"</?(?:span|strong|em|b|i|u|div|p)\b[^>]*>", re.IGNORECASE)


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if isinstance(value, bool):
            return default
        if isinstance(value, (int, float)):
            return int(round(value))
        text = str(value or "").strip()
        if not text:
            return default
        m = re.search(r"-?\d+(?:\.\d+)?", text)
        if m:
            return int(round(float(m.group(0))))
    except (TypeError, ValueError):
        pass
    return default


def _parse_age_value(raw: Any) -> int | str:
    if raw is None or raw == "":
        return ""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return max(0, int(round(raw)))
    text = str(raw).strip()
    if not text:
        return ""
    m = re.fullmatch(r"(\d{1,4})\s*岁?", text)
    if m:
        return int(m.group(1))
    return text


def _clean_save_greeting(raw_mes: str) -> str:
    """剥离酒馆首楼 AI 回复的外壳与系统标签，保留 <tp> 时间地点摘要与干净叙事正文。"""
    text = str(raw_mes or "").strip()
    if not text:
        return ""
    tp_match = _TP_BLOCK_RE.search(text)
    tp_line = " ".join(tp_match.group(1).split()).strip() if tp_match else ""

    game_match = _GAMETXT_BLOCK_RE.search(text)
    if game_match:
        body = game_match.group(1)
    else:
        body = _TP_BLOCK_RE.sub("", text)
        body = _STRIP_SYSTEM_BLOCKS_RE.sub("", body)
        body = _SHELL_TAG_RE.sub("", body)

    body = _STRIP_SYSTEM_BLOCKS_RE.sub("", body)
    body = _SHELL_TAG_RE.sub("", body)
    body = _BR_TAG_RE.sub("\n", body)
    body = _INLINE_HTML_TAG_RE.sub("", body)
    body = re.sub(r"[ \t]+\n", "\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()

    if tp_line and body:
        return f"{tp_line}\n\n{body}"
    return body or tp_line


def _parse_start_context_message(mes: str) -> dict[str, Any]:
    """从首条用户开局上下文消息解析起始设定、开局标题与开局剧情描述。"""
    info: dict[str, Any] = {
        "name": "",
        "identity": "",
        "gender": "",
        "age": "",
        "talent_level": "",
        "start_location": "",
        "opening_title": "",
        "opening_context": "",
    }
    text = str(mes or "")
    for line in text.splitlines():
        if m := _SAVE_HEADER_FIELD_RE.match(line):
            key, val = m.group(1), m.group(2).strip()
            if key == "姓名":
                info["name"] = val
            elif key == "身份":
                info["identity"] = val
            elif key == "性别":
                info["gender"] = val
            elif key == "年龄":
                info["age"] = _parse_age_value(val)
            elif key == "天赋水平":
                info["talent_level"] = val
            elif key == "起始地点":
                info["start_location"] = val

    if "【初始开局剧情】" in text:
        tail = text.split("【初始开局剧情】", 1)[1].strip()
        tail = re.split(r"(?m)^\s*---\s*\n(?=\s*根据\s*<status_current_variables>)", tail, maxsplit=1)[0]
        tail_lines = [ln.rstrip() for ln in tail.splitlines()]
        title_line = ""
        desc_lines: list[str] = []
        in_desc = False
        for ln in tail_lines:
            stripped = ln.strip()
            if not stripped:
                if in_desc and desc_lines:
                    desc_lines.append("")
                continue
            if not title_line and not stripped.startswith(("描述:", "描述：")):
                title_line = stripped
                continue
            if not in_desc and stripped.startswith(("描述:", "描述：")):
                in_desc = True
                rest = re.sub(r"^描述\s*[:：]\s*", "", stripped)
                if rest:
                    desc_lines.append(rest)
                continue
            if in_desc:
                desc_lines.append(stripped)
            elif title_line:
                desc_lines.append(stripped)
        info["opening_title"] = title_line.strip("【】").strip()
        info["opening_context"] = re.sub(r"\n{3,}", "\n\n", "\n".join(desc_lines)).strip()
    return info


def _extract_stat_data_from_message(obj: dict[str, Any]) -> dict[str, Any] | None:
    vs = obj.get("variables")
    if isinstance(vs, list) and vs:
        swipe_id = obj.get("swipe_id")
        # A missing snapshot in the elected swipe must fall back to an earlier
        # message, never to a different reply to this same turn.
        eligible = reversed(vs)
        if type(swipe_id) is int:
            eligible = [vs[swipe_id]] if 0 <= swipe_id < len(vs) else []
        for slot in eligible:
            if isinstance(slot, dict) and isinstance(slot.get("stat_data"), dict):
                return slot["stat_data"]
    elif isinstance(vs, dict) and isinstance(vs.get("stat_data"), dict):
        return vs["stat_data"]

    extra = obj.get("extra")
    if isinstance(extra, dict):
        if isinstance(extra.get("stat_data"), dict):
            return extra["stat_data"]
        extra_vars = extra.get("variables")
        if isinstance(extra_vars, dict) and isinstance(extra_vars.get("stat_data"), dict):
            return extra_vars["stat_data"]

    meta = obj.get("chat_metadata")
    if isinstance(meta, dict):
        meta_vars = meta.get("variables")
        if isinstance(meta_vars, dict) and isinstance(meta_vars.get("stat_data"), dict):
            return meta_vars["stat_data"]
        if isinstance(meta.get("stat_data"), dict):
            return meta["stat_data"]
    return None


def _read_latest_stat_data(source_path: Path, file_size: int) -> dict[str, Any] | None:
    """反向分块 seek 读取 .jsonl 尾部，毫秒级定位含 stat_data.主角 的最新楼层（绝不整文件 read_text）。"""
    if file_size <= 0:
        return None
    windows: list[int] = [w for w in _TAIL_WINDOW_SIZES if w < file_size]
    windows.append(file_size)

    with source_path.open("rb") as fb:
        for win in windows:
            seek_pos = max(0, file_size - win)
            fb.seek(seek_pos)
            chunk = fb.read(win)
            lines = chunk.splitlines()
            if seek_pos > 0 and lines:
                lines = lines[1:]
            for raw_line in reversed(lines):
                if _STAT_DATA_BYTES not in raw_line or _HERO_BYTES not in raw_line:
                    continue
                try:
                    obj = json.loads(raw_line.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                sd = _extract_stat_data_from_message(obj)
                if isinstance(sd, dict) and isinstance(sd.get("主角"), dict):
                    return sd
            if seek_pos == 0:
                break
    return None


def _parse_resource_bar(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        val = _safe_int(raw, 0)
        return {"current": val, "max": val, "base_max": val, "bonus_max": 0}
    current = _safe_int(raw.get("当前") if "当前" in raw else raw.get("current"), 0)
    raw_max = raw.get("上限") if "上限" in raw else raw.get("max")
    if isinstance(raw_max, dict):
        base_max = _safe_int(raw_max.get("_基础") if "_基础" in raw_max else raw_max.get("基础"), 0)
        bonus_max = _safe_int(raw_max.get("额外") if "额外" in raw_max else raw_max.get("bonus"), 0)
        total_max = max(0, base_max + bonus_max)
    else:
        total_max = max(0, _safe_int(raw_max, current))
        base_max = total_max
        bonus_max = 0
    return {
        "current": current,
        "max": total_max,
        "base_max": base_max,
        "bonus_max": bonus_max,
    }


def _iter_named_entries(raw: Any) -> list[tuple[str, dict[str, Any]]]:
    rows: list[tuple[str, dict[str, Any]]] = []
    if isinstance(raw, dict):
        for key, val in raw.items():
            k = str(key or "").strip()
            if not k or k.startswith(("$", "__")):
                continue
            if isinstance(val, dict):
                rows.append((k, val))
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("名称") or "").strip()
            if name:
                rows.append((name, item))
    return rows


def _normalize_save_tags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if x is not None and str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        return [x.strip() for x in re.split(r"[,，、;；]+", raw) if x.strip()]
    return []


def _normalize_save_equipment(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name, item in _iter_named_entries(raw):
        rarity = normalize_rarity_code(item.get("品质") or item.get("rarity") or item.get("quality"))
        out.append(
            {
                "name": name,
                "type": str(item.get("类型") or item.get("type") or "装备").strip() or "装备",
                "position": str(item.get("位置") or item.get("部位") or item.get("position") or "").strip(),
                "rarity": rarity,
                "rarity_cn": rarity_code_to_cn(rarity),
                "tags": _normalize_save_tags(item.get("标签") or item.get("tag") or item.get("tags")),
                "effects": _convert_effects_to_dict(item.get("效果") or item.get("effect") or item.get("effects")),
                "description": str(item.get("描述") or item.get("description") or "").strip(),
                "hidden": bool(item.get("_隐藏", False)),
            }
        )
    return out


def _normalize_save_skills(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name, item in _iter_named_entries(raw):
        rarity = normalize_rarity_code(item.get("品质") or item.get("rarity") or item.get("quality"))
        consume = str(item.get("消耗") or item.get("consume") or item.get("costText") or "").strip()
        skill_type = str(item.get("类型") or item.get("type") or ("被动" if consume in {"", "无", "无消耗"} else "主动")).strip()
        out.append(
            {
                "name": name,
                "type": skill_type or "主动",
                "consume": consume,
                "rarity": rarity,
                "rarity_cn": rarity_code_to_cn(rarity),
                "tags": _normalize_save_tags(item.get("标签") or item.get("tag") or item.get("tags")),
                "effects": _convert_effects_to_dict(item.get("效果") or item.get("effect") or item.get("effects")),
                "description": str(item.get("描述") or item.get("description") or "").strip(),
                "hidden": bool(item.get("_隐藏", False)),
            }
        )
    return out


def _normalize_save_backpack(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name, item in _iter_named_entries(raw):
        rarity = normalize_rarity_code(item.get("品质") or item.get("rarity") or item.get("quality"))
        qty = max(1, _safe_int(item.get("数量") if "数量" in item else item.get("quantity"), 1))
        out.append(
            {
                "name": name,
                "type": str(item.get("类型") or item.get("type") or "道具").strip() or "道具",
                "quantity": qty,
                "rarity": rarity,
                "rarity_cn": rarity_code_to_cn(rarity),
                "tags": _normalize_save_tags(item.get("标签") or item.get("tag") or item.get("tags")),
                "effects": _convert_effects_to_dict(item.get("效果") or item.get("effect") or item.get("effects")),
                "description": str(item.get("描述") or item.get("description") or "").strip(),
                "hidden": bool(item.get("_隐藏", False)),
            }
        )
    return out


def _normalize_save_assets(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name, item in _iter_named_entries(raw):
        rarity = normalize_rarity_code(item.get("品质") or item.get("rarity") or item.get("quality"))
        raw_internal = item.get("内部资产") if isinstance(item.get("内部资产"), dict) else {}
        internal_clean: dict[str, Any] = {}
        for sub_name, sub_val in raw_internal.items():
            sub_k = str(sub_name or "").strip()
            if not sub_k or sub_k.startswith(("$", "__")) or not isinstance(sub_val, dict):
                continue
            sub_rarity = normalize_rarity_code(sub_val.get("品质") or sub_val.get("rarity"))
            internal_clean[sub_k] = {
                **deepcopy(sub_val),
                "品质": sub_rarity,
                "标签": _normalize_save_tags(sub_val.get("标签") or sub_val.get("tag")),
                "数量": max(1, _safe_int(sub_val.get("数量"), 1)),
                "效果": _convert_effects_to_dict(sub_val.get("效果") or sub_val.get("effect")),
                "描述": str(sub_val.get("描述") or sub_val.get("description") or "").strip(),
                "总占用空间": str(sub_val.get("总占用空间") or "").strip(),
            }
        out.append(
            {
                "name": name,
                "type": str(item.get("类型") or item.get("type") or "资产").strip() or "资产",
                "rarity": rarity,
                "rarity_cn": rarity_code_to_cn(rarity),
                "tags": _normalize_save_tags(item.get("标签") or item.get("tag") or item.get("tags")),
                "total_space": str(item.get("总空间") or item.get("total_space") or "").strip(),
                "settlement": str(item.get("结算") or item.get("settlement") or "").strip(),
                "location": str(item.get("位置") or item.get("location") or "").strip(),
                "description": str(item.get("描述") or item.get("description") or "").strip(),
                "internal_assets": internal_clean,
                "effects": _convert_effects_to_dict(item.get("效果") or item.get("effects") or item.get("effect")),
                "hidden": bool(item.get("_隐藏", False)),
            }
        )
    return out


def _normalize_save_status_effects(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name, item in _iter_named_entries(raw):
        out.append(
            {
                "name": name,
                "type": str(item.get("类型") or item.get("type") or "").strip(),
                "effect": str(item.get("效果") or item.get("effect") or "").strip(),
                "stacks": item.get("层数") if "层数" in item else item.get("stacks"),
                "remaining": str(item.get("剩余时间") or item.get("remaining") or "").strip(),
                "source": str(item.get("来源") or item.get("source") or "").strip(),
            }
        )
    return out


def _normalize_save_ascension(raw: Any) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    # Keep the old dictionary view for existing callers, and retain every authored field.
    fields = {aliases[1]: deepcopy(next((src[k] for k in aliases if k in src), {}))
              for aliases in ASCENSION_GROUPS.values()}
    return {**fields, "is_open": bool(src.get("是否开启") or src.get("isOpen") or normalize_ascension_entries(src))}


def _load_database_protagonist_profiles(database_worldbook_path: Path | None) -> dict[str, dict[str, Any]]:
    """只读解析扩展数据库 uid=297（或含 # 主角信息 Markdown 表）的人物补充资料并缓存。"""
    if database_worldbook_path is None:
        return {}
    disk = filesystem_path(database_worldbook_path)
    try:
        st = disk.stat()
    except OSError:
        return {}
    if not stat.S_ISREG(st.st_mode):
        return {}
    cache_key = str(disk.resolve())
    stamp = (int(st.st_mtime_ns), int(st.st_size))
    with _TAVERN_SAVE_CACHE_LOCK:
        cached = _DATABASE_WORLDBOOK_CACHE.get(cache_key)
        if cached and cached[0] == stamp:
            return cached[1]

    profiles: dict[str, dict[str, Any]] = {}
    try:
        rows = _worldbook_rows(database_worldbook_path)
    except (OSError, ValueError):
        rows = []

    for item in rows:
        if not isinstance(item, dict) or item.get("disable"):
            continue
        content = str(item.get("content") or "")
        if str(item.get("uid")) != "297" and "# 主角信息" not in content:
            continue
        section = content.split("# 主角信息", 1)[1] if "# 主角信息" in content else content
        table_lines = [ln.strip() for ln in section.splitlines() if ln.strip().startswith("|") and ln.strip().endswith("|")]
        if len(table_lines) < 3:
            continue
        headers = [cell.strip() for cell in table_lines[0].strip("|").split("|")]
        for row_line in table_lines[2:]:
            cells = [cell.strip() for cell in row_line.strip("|").split("|")]
            if len(cells) < 2:
                continue
            row_map = {headers[i]: cells[i] for i in range(min(len(headers), len(cells)))}
            char_name = str(row_map.get("人物名称") or row_map.get("姓名") or "").strip()
            if not char_name:
                continue
            gender_age = str(row_map.get("性别/年龄") or "").strip()
            gender_val = ""
            age_val: int | str = ""
            if gender_age:
                parts = [p.strip() for p in re.split(r"[/／]", gender_age, maxsplit=1)]
                if parts:
                    gender_val = parts[0]
                if len(parts) > 1:
                    age_val = _parse_age_value(parts[1])
            profiles[_normalized_character_name(char_name)] = {
                "name": char_name,
                "gender": gender_val,
                "age": age_val,
                "important_dates": str(row_map.get("重要日期") or "").strip(),
                "appearance": str(row_map.get("外貌特征") or "").strip(),
                "reputation": str(row_map.get("声誉") or "").strip(),
            }

    with _TAVERN_SAVE_CACHE_LOCK:
        _DATABASE_WORLDBOOK_CACHE[cache_key] = (stamp, profiles)
    return profiles


_load_haewood_protagonist_profiles = _load_database_protagonist_profiles


def chat_player_avatar(path: Path) -> str | None:
    """Read the most recent player turn, independent of assistant names and swipes."""
    try:
        disk = filesystem_path(path)
        info = disk.stat()
        return _latest_player_avatar(disk, info.st_ino, info.st_size, info.st_mtime_ns)
    except OSError:
        return None


@lru_cache(maxsize=64)
def _latest_player_avatar(path: Path, inode: int, size: int, mtime_ns: int) -> str | None:
    from src.core.portrait_cache import persona_avatar_filename

    with path.open("rb") as stream:
        remainder = b""
        position = size
        while position:
            chunk_size = min(position, 128 * 1024)
            position -= chunk_size
            stream.seek(position)
            lines = (stream.read(chunk_size) + remainder).split(b"\n")
            remainder = lines.pop(0) if position else b""
            for line in reversed(lines):
                if b'"is_user"' not in line:
                    continue
                try:
                    message = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(message, dict) and message.get("is_user") is True:
                    return (persona_avatar_filename(message.get("force_avatar"))
                            or persona_avatar_filename(message.get("original_avatar")))
    return None


def _parse_single_tavern_save(file_path: Path) -> dict[str, Any] | None:
    """流式只读解析单个酒馆 .jsonl 存档并按 (path, mtime_ns, size) 缓存。"""
    disk = filesystem_path(file_path)
    try:
        st = disk.stat()
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None

    cache_key = str(disk.resolve())
    stamp = (int(st.st_mtime_ns), int(st.st_size))
    with _TAVERN_SAVE_CACHE_LOCK:
        cached = _TAVERN_SAVE_CACHE.get(cache_key)
        if cached is not None and cached[0] == stamp:
            return deepcopy(cached[1]) if cached[1] is not None else None

    # 1. 顺序读取前 6 行
    head_objs: list[dict[str, Any]] = []
    try:
        with disk.open("r", encoding="utf-8-sig", errors="replace") as f:
            for _ in range(6):
                line = f.readline()
                if not line:
                    break
                raw = line.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    head_objs.append(obj)
    except OSError:
        return None

    l1_user_name = ""
    if head_objs:
        raw_un = str(head_objs[0].get("user_name") or "").strip()
        if raw_un and raw_un.lower() not in {"unused", "user", "you"}:
            l1_user_name = raw_un

    start_ctx: dict[str, Any] = {
        "name": "",
        "identity": "",
        "gender": "",
        "age": "",
        "talent_level": "",
        "start_location": "",
        "opening_title": "",
        "opening_context": "",
    }
    start_user_idx = -1
    fallback_user_name = ""
    for idx, obj in enumerate(head_objs):
        if obj.get("is_user") is True:
            mes = str(obj.get("mes") or "")
            cand_name = str(obj.get("name") or "").strip()
            if cand_name and cand_name.lower() not in {"unused", "user", "you"} and not fallback_user_name:
                fallback_user_name = cand_name
            if "【剧情生成上下文】" in mes or re.search(r"^\s*姓名\s*[:：]", mes, re.M):
                start_ctx = _parse_start_context_message(mes)
                start_user_idx = idx
                break

    opening_greeting = ""
    ai_search_start = start_user_idx + 1 if start_user_idx >= 0 else 1
    for obj in head_objs[ai_search_start:]:
        if obj.get("is_user") is False:
            mes = str(obj.get("mes") or "")
            if "<customized>" in mes and "自定义开局开始" in mes and "<gametxt>" not in mes:
                continue
            cleaned = _clean_save_greeting(mes)
            if cleaned:
                opening_greeting = cleaned
                break

    # 2. 尾部反向分块 seek 读取最新 stat_data.主角（无消息级快照时兜底回读首部 chat_metadata.variables）
    try:
        stat_data = _read_latest_stat_data(disk, int(st.st_size))
    except OSError:
        stat_data = None
    if stat_data is None:
        for obj in head_objs:
            cand_sd = _extract_stat_data_from_message(obj)
            if isinstance(cand_sd, dict) and isinstance(cand_sd.get("主角"), dict):
                stat_data = cand_sd
                break

    hero = stat_data.get("主角") if isinstance(stat_data, dict) and isinstance(stat_data.get("主角"), dict) else {}
    world = stat_data.get("世界") if isinstance(stat_data, dict) and isinstance(stat_data.get("世界"), dict) else {}
    relations = stat_data.get("关系列表") if isinstance(stat_data, dict) and isinstance(stat_data.get("关系列表"), dict) else {}

    name = str(start_ctx["name"] or fallback_user_name or l1_user_name or "").strip()
    if not name and not hero:
        with _TAVERN_SAVE_CACHE_LOCK:
            _TAVERN_SAVE_CACHE[cache_key] = (stamp, None)
        return None
    if not name:
        name = file_path.stem

    raw_identities = hero.get("身份")
    identities = _split_list_field(raw_identities)
    if not identities and start_ctx["identity"]:
        identities = [start_ctx["identity"]]
    identity_summary = identities[0] if identities else str(start_ctx["identity"] or "").strip()

    professions = _split_list_field(hero.get("职业"))

    level = max(1, min(25, _safe_int(hero.get("等级"), 1)))
    raw_tier_text = str(hero.get("生命层级") or "").strip()
    life_tier = parse_life_tier(raw_tier_text) if raw_tier_text else None
    if life_tier is None:
        life_tier = level_to_life_tier(level)
    life_tier = max(1, min(7, int(life_tier)))
    life_tier_label = TIER_DISPLAY_LABELS.get(life_tier, f"第{life_tier}层级")

    raw_attrs = hero.get("属性") if isinstance(hero.get("属性"), dict) else {}
    attributes = {k: _safe_int(raw_attrs[k]) for k in FIVE_ATTR_KEYS if raw_attrs.get(k) is not None}

    resources = {
        "hp": _parse_resource_bar(hero.get("生命值")),
        "mp": _parse_resource_bar(hero.get("法力值") if "法力值" in hero else hero.get("魔力值")),
        "sp": _parse_resource_bar(hero.get("体力值")),
    }

    money = max(0, _safe_int(hero.get("金钱"), 0))
    raw_destiny_points = stat_data.get("命运点数") if isinstance(stat_data, dict) else None
    if raw_destiny_points in (None, ""):
        raw_destiny_points = hero.get("命运点数")
    destiny_points = max(0, _safe_int(raw_destiny_points, 0))
    equipment = _normalize_save_equipment(hero.get("装备"))
    skills = _normalize_save_skills(hero.get("技能"))
    assets = _normalize_save_assets(hero.get("资产"))
    backpack = _normalize_save_backpack(hero.get("背包"))
    ascension = _normalize_save_ascension(hero.get("登神长阶"))
    status_effects = _normalize_save_status_effects(hero.get("状态效果"))

    relation_names = [str(k).strip() for k in relations.keys() if str(k).strip() and not str(k).startswith(("$", "__"))]
    relations_count = len(relation_names)
    relation_fields = ("关系", "关系定位", "身份", "好感度", "命定契约", "在场", "心里话", "状态备注", "备注", "背景故事", "人物关系", "人际关系", "角色关系")
    relations_preview = [{"name": actor, "lifeTier": parse_life_tier(row.get("生命层级")),
                          "fields": {key: row[key] for key in relation_fields if row.get(key) not in (None, "", [])}}
                         for actor in relation_names if isinstance(row := relations[actor], dict)]

    updated_at = datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")
    record: dict[str, Any] = {
        "save_id": "tavern-save-" + sha256_text(file_path.name)[:12],
        "source": "tavern_save",
        "has_stat_data": bool(hero),
        "read_only": True,
        "chat_file": file_path.name,
        "player_avatar_file": chat_player_avatar(file_path),
        "file_size_mb": round(st.st_size / (1024 * 1024), 2),
        "updated_at": updated_at,
        "name": name,
        "race": str(hero.get("种族") or "人类").strip() or "人类",
        "gender": str(start_ctx["gender"] or "").strip(),
        "age": start_ctx["age"],
        "talent_level": str(start_ctx["talent_level"] or "出众").strip() or "出众",
        "identity": identity_summary,
        "identities": identities,
        "professions": professions,
        "life_tier": life_tier,
        "life_tier_label": life_tier_label,
        "level": level,
        "attributes": attributes,
        "resources": resources,
        "money": money,
        "destiny_points": destiny_points,
        "start_location": str(start_ctx["start_location"] or "").strip(),
        "current_location": str(world.get("地点") or start_ctx["start_location"] or "").strip(),
        "world_time": str(world.get("时间") or "").strip(),
        "opening_title": str(start_ctx["opening_title"] or "").strip(),
        "opening_context": str(start_ctx["opening_context"] or "").strip(),
        "opening_greeting": opening_greeting,
        "appearance": "",
        "important_dates": "",
        "reputation": "",
        "equipment": equipment,
        "skills": skills,
        "assets": assets,
        "backpack": backpack,
        "ascension": ascension,
        "status_effects": status_effects,
        "relations_count": relations_count,
        "relations_preview": relations_preview,
        "summary_counts": {
            "equipment": len(equipment),
            "skills": len(skills),
            "assets": len(assets),
            "backpack": len(backpack),
            "status_effects": len(status_effects),
            "relations": relations_count,
        },
    }

    with _TAVERN_SAVE_CACHE_LOCK:
        _TAVERN_SAVE_CACHE[cache_key] = (stamp, deepcopy(record))
    return record


def discover_tavern_save_protagonists(
    config: dict | None = None,
    *,
    chats_dir: Path | None = None,
    database_worldbook_path: Path | None = None,
    haewood_db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """只读流式扫描酒馆聊天存档中的主控状态与开场白，并结合扩展数据库 uid=297 补全外貌与声誉。"""
    target_chats_dir = chats_dir
    target_db_path = database_worldbook_path if database_worldbook_path is not None else haewood_db_path
    if target_chats_dir is None or target_db_path is None:
        try:
            cfg = load_config() if config is None else config
            paths = get_source_paths(cfg)
        except (OSError, ValueError, KeyError):
            paths = {}
        if target_chats_dir is None:
            target_chats_dir = paths.get("chats_dir")
        if target_db_path is None:
            target_db_path = get_database_worldbook_path(paths)

    if target_chats_dir is None:
        return []

    db_profiles = _load_database_protagonist_profiles(target_db_path)
    results: list[dict[str, Any]] = []
    try:
        save_files = _asset_index.chat_files(target_chats_dir)
    except OSError:
        return []

    for save_path in save_files:
        record = _parse_single_tavern_save(save_path)
        if record is None:
            continue
        record["save_id"] = _asset_index.chat_save_id(save_path, target_chats_dir)
        record["chat_dir"] = save_path.parent.name
        extra_profile = db_profiles.get(_normalized_character_name(record["name"]))
        if extra_profile:
            record["external_db_source"] = Path(target_db_path).stem
            if extra_profile.get("appearance") and not record["appearance"]:
                record["appearance"] = extra_profile["appearance"]
            if extra_profile.get("important_dates") and not record["important_dates"]:
                record["important_dates"] = extra_profile["important_dates"]
            if extra_profile.get("reputation") and not record["reputation"]:
                record["reputation"] = extra_profile["reputation"]
            if extra_profile.get("gender") and not record["gender"]:
                record["gender"] = extra_profile["gender"]
            if extra_profile.get("age") not in ("", None) and record["age"] in ("", None):
                record["age"] = extra_profile["age"]
        results.append(record)

    results.sort(key=lambda row: (str(row.get("updated_at") or ""), str(row.get("chat_file") or "")), reverse=True)
    return results


def get_tavern_save_protagonist(
    save_id: str,
    config: dict | None = None,
    *,
    chats_dir: Path | None = None,
    database_worldbook_path: Path | None = None,
    haewood_db_path: Path | None = None,
) -> dict[str, Any]:
    """按 save_id 只读查询单个酒馆存档主控，不存在时抛出 FileNotFoundError。"""
    target_id = str(save_id or "").strip()
    if not target_id:
        raise FileNotFoundError("未提供有效的酒馆存档主控 save_id。")
    for item in discover_tavern_save_protagonists(
        config,
        chats_dir=chats_dir,
        database_worldbook_path=database_worldbook_path,
        haewood_db_path=haewood_db_path,
    ):
        if item.get("save_id") == target_id:
            return item
    raise FileNotFoundError(f"未找到酒馆存档主控: {target_id}")
