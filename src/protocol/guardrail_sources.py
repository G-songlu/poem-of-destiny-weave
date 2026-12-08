"""叙事和 MVU 校验共用的只读来源缓存、位置与诊断格式。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import RLock
from typing import Any

from src.core.worldbook_discovery import read_worldbook
from src.core.safety import CONFIG_PATH, filesystem_path, get_source_paths, load_config


# ---------------------------------------------------------------------------
# 内部缓存（按文件 path + mtime_ns + size 失效，保证原件更新时自动跟进；线程安全且有界）
# ---------------------------------------------------------------------------
_CACHE_LOCK = RLock()
_CACHE_MAX_ENTRIES = 32
_CACHE_MISSING = object()
_SCALE_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}
_MVU_CACHE: dict[tuple[tuple[str, int, int], ...], dict[str, Any]] = {}
_BOOK_ENTRIES_CACHE: dict[tuple[str, int, int], list[dict[str, Any]]] = {}


def _cache_get(cache: dict, key: Any, default: Any = _CACHE_MISSING) -> Any:
    """线程安全读取有界缓存（命中时刷新 LRU 顺位）。"""
    with _CACHE_LOCK:
        if key not in cache:
            return default
        value = cache.pop(key)
        cache[key] = value
        return value


def _cache_set(cache: dict, key: Any, value: Any, *, max_size: int = _CACHE_MAX_ENTRIES) -> Any:
    """线程安全写入有界缓存，超过上限时按最久未使用顺序淘汰旧键。"""
    with _CACHE_LOCK:
        if key in cache:
            cache.pop(key)
        while len(cache) >= max_size:
            cache.pop(next(iter(cache)))
        cache[key] = value
        return value

_SEVERITY_TO_LEVEL = {"error": "red", "warning": "yellow", "info": "info"}
_SEVERITY_RANK = {"error": 3, "warning": 2, "info": 1}

_EJS_BLOCK_RE = re.compile(r"<%[\s\S]*?%>")


# ---------------------------------------------------------------------------
# 通用辅助函数
# ---------------------------------------------------------------------------
def _make_finding(
    rule_id: str,
    severity: str,
    category: str,
    title: str,
    reason: str,
    hint: str,
    *,
    evidence: str = "",
    line: int | None = None,
    source_ref: str = "",
    suggestion: str | None = None,
    path: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "rule_id": rule_id,
        "severity": severity,
        "level": _SEVERITY_TO_LEVEL.get(severity, "yellow"),
        "category": category,
        "title": title,
        "reason": reason,
        "hint": hint,
        "evidence": evidence.strip()[:240],
        "line": line,
        "source_ref": source_ref,
    }
    if suggestion is not None:
        item["suggestion"] = suggestion
    if path is not None:
        item["path"] = path
    return item


def _offset_to_line(text: str, offset: int) -> int:
    if offset <= 0:
        return 1
    return text.count("\n", 0, min(offset, len(text))) + 1


def _mask_ejs_preserve_lines(content: str) -> str:
    """将 EJS 标签块等行数替换为空白，保持行号 1:1 对应。"""
    return _EJS_BLOCK_RE.sub(lambda m: "\n" * m.group(0).count("\n"), content)


def _file_cache_key(path: Path) -> tuple[str, int, int] | None:
    try:
        st = filesystem_path(path).stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _read_book_entries(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    key = _file_cache_key(path)
    if key is None:
        return []
    cached = _cache_get(_BOOK_ENTRIES_CACHE, key)
    if cached is not _CACHE_MISSING:
        return cached
    try:
        raw = read_worldbook(path)
    except (OSError, ValueError):
        return []
    entries = raw.get("entries", {}) if isinstance(raw, dict) else {}
    elist = list(entries.values()) if isinstance(entries, dict) else (list(entries) if isinstance(entries, list) else [])
    cleaned = [e for e in elist if isinstance(e, dict)]
    return _cache_set(_BOOK_ENTRIES_CACHE, key, cleaned)


_SESSION_SOURCES = ContextVar("guardrail_source_paths", default=None)


@contextmanager
def guardrail_source_paths(paths):
    """Keep optional sources within the selected installation during nested audits."""
    token = _SESSION_SOURCES.set(paths)
    try:
        yield
    finally:
        _SESSION_SOURCES.reset(token)


def _resolve_default_source_paths() -> dict[str, Path]:
    if (selected := _SESSION_SOURCES.get()) is not None:
        return selected
    if not filesystem_path(CONFIG_PATH).is_file():
        return {}
    try:
        cfg = load_config()
        return get_source_paths(cfg)
    except (OSError, ValueError, KeyError):
        return {}


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _best_candidate(
    token: str,
    candidates: Iterable[str],
    aliases: dict[str, str] | None = None,
) -> tuple[str | None, int]:
    """结合别名表与编辑距离查找最接近的合法候选键。"""
    if aliases and token in aliases:
        return aliases[token], 0
    cand_list = list(dict.fromkeys(candidates))
    if not cand_list:
        return None, 999
    best_name: str | None = None
    best_dist = 999
    for cand in cand_list:
        d = _levenshtein(token, cand)
        # 优先子串包含命中（如 "完成事件" vs "已完成事件"，"法力" vs "法力值"）
        if d < best_dist or (d == best_dist and best_name and token in cand and token not in best_name):
            best_dist = d
            best_name = cand
    # 控制误匹配上限：短词允许距离 <=1，中长词允许距离 <=2（避免把「法则本源」误猜成「法力值」）
    threshold = 1 if len(token) <= 2 else 2
    if best_name is not None:
        if best_dist <= threshold:
            return best_name, best_dist
        # 额外支持明确包含关系（如 "基础" in "_基础"、"法力" in "法力值"）
        if len(token) >= 2 and (token in best_name or best_name in token):
            return best_name, best_dist
    return None, best_dist
