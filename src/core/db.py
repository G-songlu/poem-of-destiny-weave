"""SQLite 索引与审查数据库管理模块。"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep

from src.core.safety import PROJECT_ROOT, assert_writable_path

DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "index.sqlite"
_SCHEMA_VERSION = 1
_LOCK_TIMEOUT = 8

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_role TEXT NOT NULL,
    source_path TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    mtime_ns INTEGER NOT NULL,
    protocol_version TEXT,
    snapshot_path TEXT NOT NULL,
    captured_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    version TEXT,
    remote_version TEXT,
    entry_count INTEGER NOT NULL DEFAULT 0,
    enabled_count INTEGER NOT NULL DEFAULT 0,
    is_local INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS entries (
    composite_id TEXT PRIMARY KEY,
    uid INTEGER NOT NULL,
    display_index INTEGER,
    comment TEXT NOT NULL,
    disable INTEGER NOT NULL,
    constant INTEGER NOT NULL,
    keys_json TEXT NOT NULL,
    order_num INTEGER,
    position INTEGER,
    recursion_json TEXT NOT NULL,
    project_id TEXT NOT NULL,
    cw_entry_key TEXT,
    content_meta_key TEXT,
    provenance_status TEXT NOT NULL,
    entry_type TEXT NOT NULL,
    character_name TEXT,
    content_sha256 TEXT NOT NULL,
    ejs_syntax_ok INTEGER NOT NULL,
    ejs_error TEXT,
    raw_len INTEGER NOT NULL,
    has_skill_obj INTEGER NOT NULL DEFAULT 0,
    has_gear_obj INTEGER NOT NULL DEFAULT 0,
    has_element_obj INTEGER NOT NULL DEFAULT 0,
    has_json_patch INTEGER NOT NULL DEFAULT 0,
    life_tier INTEGER,
    life_level INTEGER,
    lore_max_tier INTEGER,
    has_seal_bg INTEGER NOT NULL DEFAULT 0,
    race TEXT,
    raw_content TEXT NOT NULL,
    macro_hazards_json TEXT NOT NULL DEFAULT '[]',
    init_risks_json TEXT NOT NULL DEFAULT '[]',
    event_blocks_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS abilities (
    ability_id TEXT PRIMARY KEY,
    composite_id TEXT NOT NULL,
    uid INTEGER NOT NULL,
    character_name TEXT,
    obj_kind TEXT NOT NULL,
    power_subtype TEXT NOT NULL,
    ability_name TEXT NOT NULL,
    quality TEXT,
    action_type TEXT,
    cost_text TEXT,
    tags_json TEXT NOT NULL,
    effects_json TEXT NOT NULL,
    description TEXT,
    span_start INTEGER,
    span_end INTEGER,
    span_sha256 TEXT,
    field_spans_json TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    FOREIGN KEY (composite_id) REFERENCES entries(composite_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS event_hooks (
    hook_id TEXT PRIMARY KEY,
    composite_id TEXT NOT NULL,
    uid INTEGER NOT NULL,
    event_name TEXT NOT NULL,
    patches_json TEXT NOT NULL,
    risk_flags_json TEXT NOT NULL,
    summary TEXT,
    FOREIGN KEY (composite_id) REFERENCES entries(composite_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS findings (
    finding_id TEXT PRIMARY KEY,
    composite_id TEXT NOT NULL,
    uid INTEGER NOT NULL,
    project_id TEXT NOT NULL,
    character_name TEXT,
    ability_name TEXT,
    field_key TEXT,
    severity TEXT NOT NULL,
    dimension TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    evidence_text TEXT,
    baseline_ref TEXT NOT NULL,
    suggested_direction TEXT,
    classification TEXT NOT NULL DEFAULT 'balance_or_loop_risk',
    priority_step INTEGER NOT NULL DEFAULT 6,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_queue (
    queue_id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_role TEXT NOT NULL,
    uid INTEGER,
    composite_id TEXT,
    change_type TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    detected_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watch_state (
    file_path TEXT PRIMARY KEY,
    file_role TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")


def _enable_wal(conn: sqlite3.Connection) -> None:
    deadline = monotonic() + _LOCK_TIMEOUT
    while True:
        try:
            if conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
                return
            if conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal":
                return
        except sqlite3.OperationalError as exc:
            if (exc.sqlite_errorcode & 0xFF) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            if monotonic() >= deadline:
                raise
        if monotonic() >= deadline:
            raise sqlite3.OperationalError("未能启用本地索引的 WAL 模式。")
        sleep(0.03)


def _prepare_schema(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA user_version").fetchone()[0] >= _SCHEMA_VERSION:
        return
    with conn:
        conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_SQL)
        _ensure_column(conn, "entries", "lore_max_tier", "INTEGER")
        _ensure_column(conn, "entries", "has_seal_bg", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "entries", "macro_hazards_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "entries", "init_risks_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "entries", "event_blocks_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "findings", "classification", "TEXT NOT NULL DEFAULT 'balance_or_loop_risk'")
        _ensure_column(conn, "findings", "priority_step", "INTEGER NOT NULL DEFAULT 6")
        conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    p = assert_writable_path(db_path or DEFAULT_DB_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, timeout=_LOCK_TIMEOUT)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _enable_wal(conn)
        _prepare_schema(conn)
        return conn
    except BaseException:
        conn.close()
        raise


def backup_database(source: sqlite3.Connection, destination: Path) -> None:
    """复制已提交的内容，包括仍在 WAL 里的数据。"""
    destination = assert_writable_path(destination)
    deadline = monotonic() + 30

    def check_deadline(status: int, _remaining: int, _total: int) -> None:
        if status != sqlite3.SQLITE_DONE and monotonic() >= deadline:
            raise TimeoutError("索引正在更新，暂时无法取得完整备份。")

    with closing(sqlite3.connect(destination)) as copy:
        source.backup(copy, pages=256, progress=check_deadline, sleep=0.05)
        copy.execute("PRAGMA journal_mode = DELETE").fetchone()
        if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError(f"数据库备份校验失败：{destination.name}")
