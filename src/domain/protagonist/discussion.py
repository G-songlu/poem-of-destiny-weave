"""只读提取酒馆讨论表并按选择导入决策台账。"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from unicodedata import normalize

from src.domain import asset_index
from src.domain.dossier.dossier_store import DossierConflict, _atomic_write, _dossier_write_lock, _now_iso
from src.core.safety import assert_writable_path, filesystem_path, get_database_worldbook_path, get_source_paths, load_config, sha256_text

from .normalization import decision_status, DECISION_STATUSES, _clean_str
from .store import (
    load_protagonist,
    _append_version,
    _archive_action_result,
    _check_replay,
    _digest_payload,
    _protagonist_path,
    _public_protagonist,
    _record_operation,
    _validate_operation_id,
)

_DISCUSSION_SHEET = "sheet_tao_lun_biao"
_DISCUSSION_COLUMNS = {
    "row_id": ("row_id", "id", "编号"),
    "category": ("category", "分类"),
    "topic": ("topic", "主题", "议题"),
    "decision": ("decision", "已敲定结论", "决策", "结论"),
    "rationale": ("rationale", "理由", "依据"),
    "status": ("status", "状态"),
}


def _discussion_cells(content: Any) -> tuple[dict, ...] | None:
    if not isinstance(content, list) or not content or not isinstance(content[0], list):
        return None
    header = [_clean_str(cell).casefold() for cell in content[0]]
    columns = {key: next((i for i, cell in enumerate(header) if cell in aliases), None)
               for key, aliases in _DISCUSSION_COLUMNS.items()}
    if any(columns[key] is None for key in ("topic", "decision", "status")):
        return None
    rows = []
    for values in content[1:]:
        if not isinstance(values, list):
            continue
        row = {key: _clean_str(values[i]) if i is not None and i < len(values) else "" for key, i in columns.items()}
        if row["topic"] and not re.fullmatch(r":?-{3,}:?", row["topic"]):
            rows.append(row)
    return tuple(rows)


def _discussion_from_tables(data: Any) -> tuple[str | None, tuple[dict, ...]]:
    for key, sheet in data.items() if isinstance(data, dict) else ():
        if not isinstance(sheet, dict):
            continue
        if key != _DISCUSSION_SHEET and sheet.get("uid") != _DISCUSSION_SHEET and "讨论" not in _clean_str(sheet.get("name")):
            continue
        if (rows := _discussion_cells(sheet.get("content"))) is not None:
            return key, rows
    return None, ()


def _edit_discussion_rows(rows: tuple[dict, ...], table: str, statement: str) -> tuple[dict, ...]:
    from src.domain.character.chat_relation_table import (
        _COMMA,
        _INSERT_ROW,
        _literal,
        _SQL_PAIR,
        _SQL_VALUE,
        _sql_values,
    )

    if not isinstance(statement, str):
        return rows
    table = re.escape(table)
    sql = statement.strip().removesuffix(";").strip()
    insert = re.fullmatch(rf"INSERT\s+INTO\s+{table}\s*\(([^()]+)\)\s+VALUES\s*(.+)", sql, re.I | re.S)
    if insert:
        columns = [col.strip().lower() for col in insert[1].split(",")]
        if "topic" not in columns or not set(columns) <= _DISCUSSION_COLUMNS.keys() or len(columns) != len(set(columns)):
            return rows
        result = list(rows)
        raw, pos = insert[2], 0
        while pos < len(raw):
            if (match := _INSERT_ROW.match(raw, pos)) is None:
                return rows
            values = _sql_values(match[1])
            if values is None or len(values) != len(columns):
                return rows
            row = dict.fromkeys(_DISCUSSION_COLUMNS, "")
            row.update(zip(columns, values))
            if not row["topic"] or any(row["topic"] == old["topic"] or (row["row_id"] and row["row_id"] == old["row_id"])
                                       for old in result):
                return rows
            result.append(row)
            if match.end() == len(raw):
                return tuple(result)
            separator = _COMMA.match(raw, match.end())
            if separator is None:
                break
            pos = separator.end()
    update = re.fullmatch(rf"UPDATE\s+{table}\s+SET\s+(.+)\s+WHERE\s+((?:row_id|topic)\s*=\s*{_SQL_VALUE})", sql, re.I | re.S)
    delete = re.fullmatch(rf"DELETE\s+FROM\s+{table}(?:\s+WHERE\s+((?:row_id|topic)\s*=\s*{_SQL_VALUE}))?", sql, re.I)
    if not update and not delete:
        return rows
    if delete and not delete[1]:
        return ()
    field, raw_value = _SQL_PAIR.fullmatch(update[2] if update else delete[1]).groups()
    field, value = field.lower(), _literal(raw_value)
    if delete:
        return tuple(row for row in rows if row[field] != value)
    patch = dict(_sql_values(update[1], pairs=True) or ())
    if not patch or not patch.keys() <= _DISCUSSION_COLUMNS.keys() or patch.get("topic") == "":
        return rows
    return tuple({**row, **patch} if row[field] == value else row for row in rows)


@lru_cache(maxsize=16)
def _discussion_from_chat(path: Path, stamp: tuple[int, int, int]) -> tuple[dict, ...] | None:
    from src.domain.character.chat_relation_table import _active_frames

    states = {}
    current = (None, ())
    for _, frame in _active_frames(path):
        checkpoint = frame.get("checkpoint")
        full = isinstance(checkpoint, dict) and isinstance(checkpoint.get("data"), dict) and checkpoint.get("kind", "full") == "full"
        if full:
            current = _discussion_from_tables(checkpoint["data"])
        head = frame.get("headRevision")
        entries = {e["commitRevision"]: e for e in frame.get("logEntries") or [] if isinstance(e, dict)
                   and isinstance(e.get("commitRevision"), str)}
        chain, seen = [], set()
        cursor = head
        while isinstance(cursor, str) and cursor in entries and cursor not in seen:
            seen.add(cursor)
            entry = entries[cursor]
            chain.append(entry)
            cursor = entry.get("parentRevision")
        if not full and head:
            current = states.get(cursor, (None, ()))
        for entry in reversed(chain):
            for op in entry.get("operations") or []:
                if not isinstance(op, dict):
                    continue
                if op.get("kind") == "data_replace":
                    current = _discussion_from_tables(op.get("data"))
                elif (current[0] and op.get("kind") == "sql_sheet_batch" and op.get("sheetKey") == current[0]
                      and isinstance(op.get("tableName"), str)):
                    key, rows = current
                    for statement in op.get("statements") or []:
                        rows = _edit_discussion_rows(rows, op["tableName"], statement)
                    current = key, rows
            states[entry["commitRevision"]] = current
        for event in frame.get("sheetTimelineEvents") or []:
            cp = event.get("checkpoint") if isinstance(event, dict) else None
            if not isinstance(cp, dict) or cp.get("kind") != "sheet_full":
                continue
            key = cp.get("sheetKey")
            updated = _discussion_from_tables({key: cp.get("data")})
            if updated[0] is not None or key == current[0]:
                current = updated
        if isinstance(head, str):
            states[head] = current
    return current[1] if current[0] is not None else None


def _discussion_from_worldbook(path: Path, name: str) -> tuple[dict, ...] | None:
    from src.domain.knowledge_base import _normalized_character_name, _worldbook_rows
    from .tavern_saves import _load_haewood_protagonist_profiles

    # A shared installation can contain multiple protagonists. Only use an
    # unlinked worldbook when its own protagonist profile identifies this one.
    if _normalized_character_name(name) not in _load_haewood_protagonist_profiles(path):
        return None
    found = []
    for entry in _worldbook_rows(path):
        if not isinstance(entry, dict) or entry.get("disable"):
            continue
        content = _clean_str(entry.get("content"))
        if "讨论" not in (content + _clean_str(entry.get("comment"))) and _DISCUSSION_SHEET not in content:
            continue
        table = []
        for line in content.splitlines() + [""]:
            line = line.strip()
            if line.startswith("|") and line.endswith("|"):
                table.append([cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", line[1:-1])])
            elif table:
                rows = _discussion_cells(table)
                if rows is not None:
                    found.extend(rows)
                table = []
    return tuple(found) if found else None


def _decision_key(row: dict) -> tuple[str, str]:
    return tuple(" ".join(normalize("NFKC", _clean_str(row.get(key))).casefold().split()) for key in ("topic", "decision"))


def tavern_discussion_preview(record: dict, *, config: dict | None = None) -> dict:
    """Detect attached TavernDB sheets and return selectable discussion rows."""
    result = {"available": False, "count": 0, "rows": []}
    try:
        paths = get_source_paths(load_config() if config is None else config)
    except (OSError, ValueError, KeyError):
        return result
    sources = []
    chats = paths.get("chats_dir")
    if chats:
        chats_root = filesystem_path(chats)
        all_chats = asset_index.chat_files(chats)
        by_save_id = {asset_index.chat_save_id(p, chats): p for p in all_chats}
        for bind in record.get("save_bindings") or []:
            if not isinstance(bind, dict):
                continue
            save_id = _clean_str(bind.get("save_id"))
            filename = _clean_str(bind.get("chat_file"))
            path = by_save_id.get(save_id) if save_id else None
            if path is None and filename and "/" not in filename and "\\" not in filename and filename.casefold().endswith(".jsonl"):
                candidates = [p for p in all_chats if p.name == filename]
                if save_id:
                    legacy_sid = "tavern-save-" + sha256_text(filename)[:12]
                    if save_id == legacy_sid:
                        path = next((p for p in candidates if filesystem_path(p).parent == chats_root),
                                    candidates[0] if len(candidates) == 1 else None)
                elif len(candidates) == 1:
                    path = candidates[0]
                elif candidates:
                    path = next((p for p in candidates if filesystem_path(p).parent == chats_root), None)
            if path is None:
                continue
            disk = filesystem_path(path)
            try:
                info = disk.stat()
                rows = _discussion_from_chat(disk, (info.st_ino, info.st_size, info.st_mtime_ns))
            except (OSError, ValueError, RecursionError):
                continue
            if rows is not None:
                sources.append(("酒馆讨论表", path.name, rows))
    if not sources and (worldbook := get_database_worldbook_path(paths)):
        try:
            rows = _discussion_from_worldbook(worldbook, record.get("name", ""))
        except (OSError, ValueError, KeyError):
            rows = None
        if rows is not None:
            sources.append(("酒馆讨论表", worldbook.name, rows))
    known_ids, known_text, listed = set(), set(), set()
    for row in record.get("decision_ledger") or []:
        if isinstance(row, dict):
            known_ids.add(row.get("id"))
            known_text.add(_decision_key(row))
    for source, filename, rows in sources:
        for row in rows:
            key = _decision_key(row)
            identity = row["row_id"] or key
            row_id = "discussion_" + _digest_payload(filename, identity)[:20]
            if row_id in listed:
                continue
            listed.add(row_id)
            status = decision_status(row["status"])
            if status not in DECISION_STATUSES or (status == "confirmed" and not row["decision"]):
                status = "pending"
            duplicate = row_id in known_ids or key in known_text
            result["rows"].append({**row, "id": row_id, "source": source,
                                   "source_status": row["status"], "status": status, "duplicate": duplicate})
    result["available"] = bool(sources)
    result["count"] = len(result["rows"])
    return result


def _import_discussions(protagonist_id: str, row_ids: list, *, root: Path, expected_revision, operation_id) -> dict:
    if not isinstance(row_ids, list) or not all(isinstance(row, str) and row for row in row_ids):
        raise ValueError("请勾选需要导入的讨论记录。")
    selected = set(row_ids)
    if not selected:
        raise ValueError("请至少勾选一条讨论记录。")
    op_id = _validate_operation_id(operation_id)
    digest = _digest_payload("discussion_import", sorted(selected))
    initial = load_protagonist(protagonist_id, protagonists_dir=root)
    preview = tavern_discussion_preview(initial)
    path = assert_writable_path(_protagonist_path(protagonist_id, root))
    with _dossier_write_lock(root):
        record = load_protagonist(protagonist_id, protagonists_dir=root, include_internal=True)
        if (replayed := _check_replay(record, op_id, digest)) is not None:
            return _archive_action_result(replayed, imported_count=0)
        if record["revision"] != initial["revision"] or (expected_revision is not None and record["revision"] != expected_revision):
            raise DossierConflict("主控档案已更新，请刷新讨论表后重试。")
        if not selected <= {row["id"] for row in preview["rows"]}:
            raise ValueError("酒馆讨论表已变化，请重新查看并勾选。")
        ledger = record["decision_ledger"]
        known = {_decision_key(row) for row in ledger if isinstance(row, dict)}
        additions = []
        for row in preview["rows"]:
            key = _decision_key(row)
            if row["id"] not in selected or row["duplicate"] or key in known:
                continue
            additions.append({key: value for key, value in row.items() if key not in {"row_id", "duplicate"}})
            known.add(key)
        if additions:
            now = _now_iso()
            record["decision_ledger"].extend({**row, "updated_at": now} for row in additions)
            record["revision"] += 1
            record["updated_at"] = now
            _append_version(record, "从酒馆讨论表导入决策")
        if additions or op_id:
            _record_operation(record, op_id, digest)
            _atomic_write(path, json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"))
    return _archive_action_result(_public_protagonist(record), imported_count=len(additions))
