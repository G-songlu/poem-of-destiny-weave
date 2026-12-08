"""本地只读文件变更监测器（1.5s 防抖 + 双次稳定校验 + 增量入队，绝不自动改文件）。"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.core.db import DEFAULT_DB_PATH, get_connection
from src.core.safety import get_source_paths, load_config, sha256_file, sha256_text, source_role


def _monitored_targets(cfg: dict[str, Any] | None = None) -> list[tuple[str, Path]]:
    paths = get_source_paths(cfg or load_config())
    targets = [(role, paths[role]) for role in ("primary_dlc", "official_worldbook", "candlc_framework") if role in paths]
    for extra_role in ("char_archive_book", "database_worldbook", "summary_worldbook"):
        extra_role = source_role(extra_role, paths)
        ep = paths.get(extra_role)
        if ep and ep.exists():
            targets.append((extra_role, ep))
    if (chats_dir := paths.get("chats_dir")) is not None and chats_dir.is_dir():
        for p in sorted(chats_dir.glob("*.jsonl")):
            targets.append(("chat_jsonl", p))
    return targets


def _stable_read_meta(p: Path, settle_sec: float = 0.3) -> tuple[int, int, str] | None:
    """确认文件不是半成品：间隔 settle_sec 两次观测 size 与 mtime_ns 完全一致再算哈希。"""
    if not p.exists():
        return None
    s1 = p.stat()
    time.sleep(settle_sec)
    if not p.exists():
        return None
    s2 = p.stat()
    if s1.st_size != s2.st_size or s1.st_mtime_ns != s2.st_mtime_ns:
        return None
    return s2.st_size, s2.st_mtime_ns, sha256_file(p)


def poll_once(cfg: dict[str, Any] | None = None, db_path: Path | None = None, settle_sec: float = 0.05) -> list[dict[str, Any]]:
    """执行一次只读增量变更检测并将受影响条目推入 review_queue。"""
    c = cfg or load_config()
    targets = _monitored_targets(c)
    now = datetime.now(timezone.utc).isoformat()
    events: list[dict[str, Any]] = []

    conn = get_connection(db_path or DEFAULT_DB_PATH)
    try:
        prev_rows = {r["file_path"]: dict(r) for r in conn.execute("SELECT * FROM watch_state")}
        seen_paths = set()

        for role, p in targets:
            sp = str(p)
            seen_paths.add(sp)
            meta = _stable_read_meta(p, settle_sec=settle_sec)
            if meta is None:
                continue
            size_b, mtime_ns, fsha = meta
            prev = prev_rows.get(sp)
            if prev and prev["file_sha256"] == fsha:
                continue

            change_type = "added" if prev is None else "modified"
            conn.execute(
                """
                INSERT INTO watch_state (file_path, file_role, file_sha256, size_bytes, mtime_ns, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    file_sha256=excluded.file_sha256,
                    size_bytes=excluded.size_bytes,
                    mtime_ns=excluded.mtime_ns,
                    updated_at=excluded.updated_at
                """,
                (sp, role, fsha, size_b, mtime_ns, now),
            )

            if prev is None:
                # 首次基线记录，仅入日志不误报旧文件为新变更
                events.append({"file": sp, "role": role, "change": "baseline_recorded"})
                continue

            if role == "primary_dlc":
                # 精确识别变化涉及的 UID 并入队
                dlc_data = json.loads(p.read_text(encoding="utf-8"))
                new_entries = {int(k): v for k, v in (dlc_data.get("entries") or {}).items()}
                old_hashes = {
                    int(r["uid"]): (r["content_sha256"], r["composite_id"])
                    for r in conn.execute("SELECT uid, content_sha256, composite_id FROM entries")
                }
                for uid, e in new_entries.items():
                    nsha = sha256_text(str(e.get("content", "")))
                    if uid not in old_hashes:
                        conn.execute(
                            "INSERT INTO review_queue (file_role, uid, composite_id, change_type, reason, detected_at) VALUES (?, ?, ?, ?, ?, ?)",
                            (role, uid, None, "entry_added", f"新增条目: {e.get('comment', '')}", now),
                        )
                    elif old_hashes[uid][0] != nsha:
                        conn.execute(
                            "INSERT INTO review_queue (file_role, uid, composite_id, change_type, reason, detected_at) VALUES (?, ?, ?, ?, ?, ?)",
                            (role, uid, old_hashes[uid][1], "entry_modified", f"内容变更: {e.get('comment', '')}", now),
                        )
                for uid, (_, comp_id) in old_hashes.items():
                    if uid not in new_entries:
                        conn.execute(
                            "INSERT INTO review_queue (file_role, uid, composite_id, change_type, reason, detected_at) VALUES (?, ?, ?, ?, ?, ?)",
                            (role, uid, comp_id, "entry_deleted", f"原条目 UID={uid} 已删除", now),
                        )
            elif role in ("official_worldbook", "candlc_framework"):
                # 世界书或 canDLC 变动：将旧审查结论标记为可能失效，不自动修改规则文件
                conn.execute("UPDATE findings SET status = 'stale_protocol_updated' WHERE status = 'open'")
                conn.execute(
                    "INSERT INTO review_queue (file_role, uid, composite_id, change_type, reason, detected_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (role, None, None, "protocol_updated", f"{p.name} 已更新，现有审查结果需复核", now),
                )
            elif role == "chat_jsonl":
                conn.execute(
                    "INSERT INTO review_queue (file_role, uid, composite_id, change_type, reason, detected_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (role, None, None, "save_progressed", f"聊天存档 {p.name} 有新进度", now),
                )

            events.append({"file": sp, "role": role, "change": change_type})

        # 检测删除
        for old_path, old_row in prev_rows.items():
            if old_path not in seen_paths:
                conn.execute("DELETE FROM watch_state WHERE file_path = ?", (old_path,))
                conn.execute(
                    "INSERT INTO review_queue (file_role, uid, composite_id, change_type, reason, detected_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (old_row["file_role"], None, None, "file_deleted", f"受监测文件已移除: {old_path}", now),
                )
                events.append({"file": old_path, "role": old_row["file_role"], "change": "deleted"})

        conn.commit()
    finally:
        conn.close()
    return events


def watch_loop(interval_sec: float = 2.0, max_cycles: int | None = None) -> None:
    """持续本地只读轮询监听（Ctrl+C 退出）。"""
    cycles = 0
    while max_cycles is None or cycles < max_cycles:
        ev = poll_once(settle_sec=0.3)
        if ev:
            print(json.dumps({"detected": ev}, ensure_ascii=False), flush=True)
        cycles += 1
        if max_cycles is None or cycles < max_cycles:
            time.sleep(interval_sec)
