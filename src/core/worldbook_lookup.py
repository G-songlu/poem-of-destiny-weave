"""只读世界书条目按 UID 统一查询：优先已有 SQLite 索引（不创建空库），未命中时只读回退真实世界书原件。"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from src.core.db import DEFAULT_DB_PATH
from src.core.safety import filesystem_path, get_source_paths, load_config, resolve_local_path, sha256_text

_FALLBACK_ROLES = ("primary_dlc", "official_worldbook", "char_archive_book")


def _norm_key(path: Path) -> str:
    return os.path.normcase(str(resolve_local_path(path)))


def _query_sqlite_entry(uid: int, db_path: Path) -> dict[str, Any] | None:
    """仅在索引库文件真实存在、非空且含 entries 表时只读查询；绝不创建空库文件。"""
    fs_db = filesystem_path(db_path)
    try:
        if not fs_db.is_file() or fs_db.stat().st_size == 0:
            return None
    except OSError:
        return None
    try:
        with closing(sqlite3.connect(str(fs_db), timeout=4)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON")
            has_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'entries'"
            ).fetchone()
            if not has_table:
                return None
            row = conn.execute("SELECT * FROM entries WHERE uid = ?", (int(uid),)).fetchone()
            return dict(row) if row is not None else None
    except (sqlite3.Error, OSError):
        return None


def _iter_worldbook_candidates(db_path: Path, source_dlc_path: Path | None) -> list[tuple[str, Path]]:
    candidates: list[tuple[str, Path]] = []
    seen: set[str] = set()

    def _add(role: str, path: Path | None) -> None:
        if path is None:
            return
        resolved = resolve_local_path(path)
        key = _norm_key(resolved)
        if key in seen:
            return
        try:
            if not filesystem_path(resolved).is_file():
                return
        except OSError:
            return
        seen.add(key)
        candidates.append((role, resolved))

    if source_dlc_path is not None:
        _add("primary_dlc", Path(source_dlc_path))

    try:
        config = load_config()
        sources = get_source_paths(config)
    except (OSError, ValueError, KeyError):
        sources = {}

    is_default_db = _norm_key(db_path) == _norm_key(DEFAULT_DB_PATH)
    for role in _FALLBACK_ROLES:
        # 调用方显式传入了自定义隔离 source_dlc_path 且并非默认索引库时，优先使用该自定义源，不拿真实 primary_dlc 越权覆盖
        if role == "primary_dlc" and source_dlc_path is not None and not is_default_db:
            continue
        _add(role, sources.get(role))
    if sources and (is_default_db or source_dlc_path is None):
        from src.core.worldbook_discovery import attached_content_paths
        for path in attached_content_paths(config):
            _add("bound_worldbook", path)
    return candidates


def _find_entry_in_book(book_path: Path, uid: int) -> dict[str, Any] | None:
    try:
        from src.core.worldbook_discovery import read_worldbook
        raw = read_worldbook(book_path)
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    entries = raw.get("entries")
    uid_str = str(int(uid))
    if isinstance(entries, dict):
        direct = entries.get(uid_str)
        if isinstance(direct, dict) and (direct.get("uid") is None or str(direct.get("uid")) == uid_str):
            return direct
        for item in entries.values():
            if isinstance(item, dict) and str(item.get("uid")) == uid_str:
                return item
    elif isinstance(entries, list):
        for item in entries:
            if isinstance(item, dict) and str(item.get("uid")) == uid_str:
                return item
    return None


def resolve_entry_source_ref(uid: int, *, db_path: Path | None = None, source_dlc_path: Path | None = None) -> str | None:
    """只读扫描候选世界书，返回条目对应的标准 sourceRef（如 official_worldbook:uid:550）。"""
    target_uid = int(uid)
    resolved_db = db_path or DEFAULT_DB_PATH
    match = _lookup_uid(target_uid, resolved_db, source_dlc_path)
    return match[3] if match else None


def _lookup_uid(uid, db_path, source_dlc_path):
    mounted = []
    for role, path in _iter_worldbook_candidates(db_path, source_dlc_path):
        entry = _find_entry_in_book(path, uid)
        if entry is None:
            continue
        if role != "bound_worldbook":
            return role, path, entry, f"{role}:uid:{uid}"
        mounted.append((role, path, entry, f"{role}:file:{path.name}:uid:{uid}"))
    return mounted[0] if len(mounted) == 1 else None


def load_entry_record(
    uid: int,
    db_path: Path | None = None,
    *,
    source_dlc_path: Path | None = None,
) -> dict[str, Any] | None:
    """按 UID 读取条目：先查已有索引库（绝不创建空库），未命中再只读扫描真实世界书原件。"""
    target_uid = int(uid)
    resolved_db = db_path or DEFAULT_DB_PATH

    row = _query_sqlite_entry(target_uid, resolved_db)
    if row is not None:
        try:
            keys = json.loads(row.get("keys_json") or "[]")
            if not isinstance(keys, list):
                keys = []
        except ValueError:
            keys = []
        raw_content = str(row.get("raw_content") or "")
        return {
            "from_db": True,
            "uid": target_uid,
            "row": row,
            "comment": str(row.get("comment") or ""),
            "keys": [str(k) for k in keys if str(k)],
            "raw_content": raw_content,
            "content_sha256": str(row.get("content_sha256") or sha256_text(raw_content)),
            "source_role": "primary_dlc",
            "source_ref": f"primary_dlc:uid:{target_uid}",
        }

    if match := _lookup_uid(target_uid, resolved_db, source_dlc_path):
        role, book_path, entry, ref = match
        raw_content = str(entry.get("content") or "")
        raw_keys = entry.get("key")
        keys = [str(k) for k in raw_keys if str(k)] if isinstance(raw_keys, list) else []
        return {
            "from_db": False,
            "uid": target_uid,
            "entry": entry,
            "comment": str(entry.get("comment") or ""),
            "keys": keys,
            "raw_content": raw_content,
            "content_sha256": sha256_text(raw_content),
            "source_role": role,
            "source_file": book_path.name,
            "source_ref": ref,
        }
    return None
