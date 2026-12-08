"""只读解析当前实时聊天存档 (.jsonl)，核对已入档的 DLC 角色与事件进度。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.core.db import DEFAULT_DB_PATH, get_connection
from src.core.safety import PROJECT_ROOT, get_source_paths, load_config, safe_write_json

SAVE_REPORT_PATH = PROJECT_ROOT / "data" / "reports" / "live_save_status.json"


def inspect_live_save(cfg: dict[str, Any] | None = None, db_path: Path | None = None) -> dict[str, Any]:
    """只读读取主存档最后一份 stat_data，比对已入档的 DLC 角色与事件。"""
    paths = get_source_paths(cfg or load_config())
    chat_path = paths.get("primary_chat")
    if chat_path is None or not chat_path.is_file():
        return {"chat_file": None, "total_lines": 0, "last_message_date": None,
                "save_relation_count": 0, "save_event_keys": [], "matched_dlc_characters": [],
                "matched_dlc_events": []}

    last_stat_data: dict[str, Any] | None = None
    last_msg_date: str | None = None
    line_count = 0

    with chat_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line_count += 1
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("send_date"):
                last_msg_date = obj["send_date"]
            v = obj.get("variables")
            if isinstance(v, list):
                for item in reversed(v):
                    if isinstance(item, dict) and isinstance(item.get("stat_data"), dict):
                        last_stat_data = item["stat_data"]
                        break
            elif isinstance(v, dict) and isinstance(v.get("stat_data"), dict):
                last_stat_data = v["stat_data"]

    rel = (last_stat_data or {}).get("关系列表", {})
    ev = (last_stat_data or {}).get("事件", {})
    rel_keys = [k for k in rel.keys() if not k.startswith("$")] if isinstance(rel, dict) else []
    ev_keys = [k for k in ev.keys() if not k.startswith("$")] if isinstance(ev, dict) else []

    conn = get_connection(db_path or DEFAULT_DB_PATH)
    try:
        dlc_chars = [
            dict(r)
            for r in conn.execute(
                "SELECT uid, character_name, project_id, provenance_status FROM entries WHERE entry_type = '角色' AND character_name IS NOT NULL"
            )
        ]
        dlc_events = [
            dict(r)
            for r in conn.execute("SELECT uid, comment, project_id FROM entries WHERE entry_type = '事件'")
        ]
    finally:
        conn.close()

    matched_chars = []
    for c in dlc_chars:
        cname = c["character_name"]
        hit_key = next((rk for rk in rel_keys if cname in rk or rk in cname), None)
        if hit_key:
            cdata = rel.get(hit_key, {}) if isinstance(rel, dict) else {}
            skills = list(cdata.get("技能", {}).keys()) if isinstance(cdata.get("技能"), dict) else []
            gears = list(cdata.get("装备", {}).keys()) if isinstance(cdata.get("装备"), dict) else []
            matched_chars.append(
                {
                    "uid": c["uid"],
                    "character_name": cname,
                    "save_key": hit_key,
                    "project_id": c["project_id"],
                    "saved_skill_count": len([s for s in skills if not str(s).startswith("$")]),
                    "saved_gear_count": len([g for g in gears if not str(g).startswith("$")]),
                }
            )

    matched_events = []
    for ek in ev_keys:
        for de in dlc_events:
            if ek in de["comment"]:
                matched_events.append({"event_key": ek, "uid": de["uid"], "comment": de["comment"], "state": ev.get(ek)})
                break

    result = {
        "chat_file": str(chat_path),
        "total_lines": line_count,
        "last_message_date": last_msg_date,
        "save_relation_count": len(rel_keys),
        "save_event_keys": ev_keys,
        "matched_dlc_characters": matched_chars,
        "matched_dlc_events": matched_events,
    }
    safe_write_json(SAVE_REPORT_PATH, result)
    return result
