"""Read NPC relationship sentences from the selected chat's ACU table snapshots."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from src.core.safety import filesystem_path


def _relation_sheet(data, line):
    for key, sheet in data.items() if isinstance(data, dict) else ():
        if not isinstance(sheet, dict):
            continue
        rows = sheet.get("content")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], list):
            continue
        header = rows[0]
        if "姓名" not in header or "角色间关系" not in header:
            continue
        owner, relation = header.index("姓名"), header.index("角色间关系")
        result = []
        for index, row in enumerate(rows[1:], 1):
            if not isinstance(row, list) or max(owner, relation) >= len(row):
                continue
            name, text = row[owner], row[relation]
            if isinstance(name, str) and name.strip():
                row_id = row[header.index("row_id")] if "row_id" in header and len(row) > header.index("row_id") else None
                field = f"{sheet.get('name') or key}[{index}].角色间关系"
                result.append((name.strip(), text if isinstance(text, str) else "", field, line, str(row_id)))
        return key, tuple(result)
    return None, ()


# Only literal cells and equality selectors are projected. No SQL engine evaluates chat text.
_SQL_ID = r'[A-Za-z_]\w*'
_SQL_VALUE = r"(?:'(?:''|[^'])*'|[+-]?\d+(?:\.\d+)?|NULL)"
_SQL_PAIR = re.compile(rf"\s*({_SQL_ID})\s*=\s*({_SQL_VALUE})\s*", re.I)
_SQL_LITERAL = re.compile(_SQL_VALUE, re.I)
_INSERT_ROW = re.compile(rf"\s*\(\s*({_SQL_VALUE}(?:\s*,\s*{_SQL_VALUE})*)\s*\)\s*", re.I)
_COMMA = re.compile(r"\s*,\s*")


def _literal(token):
    if token.upper() == "NULL":
        return ""
    return token[1:-1].replace("''", "'") if token.startswith("'") else token


def _sql_values(text, pairs=False):
    """Consume all tokens, including commas and escaped quotes inside string literals."""
    values = []
    pattern = _SQL_PAIR if pairs else _SQL_LITERAL
    text = text.strip()
    pos = 0
    while pos < len(text):
        match = pattern.match(text, pos)
        if not match:
            return None
        values.append((match[1].lower(), _literal(match[2])) if pairs else _literal(match[0]))
        pos = match.end()
        if not text[pos:].strip():
            return values
        separator = _COMMA.match(text, pos)
        if not separator:
            return None
        pos = separator.end()
    return None


def _edit_rows(rows, table, statement, line, title):
    if not isinstance(statement, str):
        return rows
    table = re.escape(table)
    sql = statement.strip().removesuffix(";").strip()
    insert = re.fullmatch(rf"INSERT\s+INTO\s+{table}\s*\(([^()]+)\)\s+VALUES\s*(.+)", sql, re.I | re.S)
    if insert:
        columns = [col.strip().lower() for col in insert[1].split(",")]
        if "name" not in columns or len(set(columns)) != len(columns):
            return rows
        result = list(rows)
        raw_rows, pos = insert[2], 0
        while pos < len(raw_rows):
            record = _INSERT_ROW.match(raw_rows, pos)
            if not record:
                return rows
            values = _sql_values(record[1])
            if not values or len(values) != len(columns):
                return rows
            cells = dict(zip(columns, values))
            owner, row_id = cells["name"].strip(), cells.get("row_id")
            if not owner or any(row_id is not None and row_id == row[4] for row in result):
                return rows
            result.append((owner, cells.get("relationships", ""), f"{title}[{row_id or owner}].角色间关系", line, row_id))
            pos = record.end()
            if pos == len(raw_rows):
                return tuple(result)
            separator = _COMMA.match(raw_rows, pos)
            if not separator:
                return rows
            pos = separator.end()
        return rows

    update = re.fullmatch(rf"UPDATE\s+{table}\s+SET\s+(.+)\s+WHERE\s+((?:row_id|name)\s*=\s*{_SQL_VALUE})", sql, re.I | re.S)
    delete = re.fullmatch(rf"DELETE\s+FROM\s+{table}(?:\s+WHERE\s+((?:row_id|name)\s*=\s*{_SQL_VALUE}))?", sql, re.I)
    if not update and not delete:
        return rows
    if delete and delete[1] is None:
        return ()
    key, value = _SQL_PAIR.fullmatch(update[2] if update else delete[1]).groups()
    target = _literal(value)
    patches = _sql_values(update[1], pairs=True) if update else None
    changed = []
    for row in rows:
        owner, text, field, source_line, row_id = row
        if target != (row_id if key.lower() == "row_id" else owner):
            changed.append(row)
        elif update:
            if patches is None:
                # An expression cannot prove the selected row's new relationship.
                changed.append((owner, "", field, source_line, row_id))
                continue
            changes = dict(patches)
            if any(k in changes for k in ("name", "relationships", "row_id")):
                changed.append((changes.get("name", owner), changes.get("relationships", text), field, line,
                                changes.get("row_id", row_id)))
            else:
                changed.append(row)
    return tuple(changed)


def _scope(container):
    if isinstance(container, dict):
        if "" in container:
            return container[""]
        if len(container) == 1:
            return next(iter(container.values()))
    return None


def _active_frames(path):
    # A native swipe may replace/remove frames attached to older message indices.
    # The transcript's metadata header precedes message zero by one physical line.
    frames = {}
    with filesystem_path(path).open("rb") as stream:
        for line, raw in enumerate(stream, 1):
            if b'"TavernDB_ACU_IsolatedData"' not in raw and b'"TavernDB_ACU_NativeSwipeState"' not in raw:
                continue
            try:
                msg = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if not isinstance(msg, dict) or "chat_metadata" in msg or msg.get("is_user") is True:
                continue
            swipes = msg.get("swipes")
            active = msg.get("swipe_id", 0)
            if isinstance(swipes, list) and swipes:
                if type(active) is not int or not 0 <= active < len(swipes):
                    continue
                body = swipes[active]
            else:
                body = msg.get("mes")
            native = _scope(msg.get("TavernDB_ACU_NativeSwipeState"))
            direct = _scope(msg.get("TavernDB_ACU_IsolatedData"))
            active_direct = not isinstance(swipes, list) or len(swipes) <= 1 or body == msg.get("mes")
            if isinstance(native, dict) and native.get("activeBody") != body:
                active_direct = False
            if active_direct and isinstance(direct, dict) and isinstance(direct.get("storageFrame"), dict):
                frames[line - 2] = (line, direct["storageFrame"])
            if not isinstance(native, dict):
                continue
            entries = native.get("entries")
            if not isinstance(entries, list):
                continue
            selected = [entry for entry in entries if isinstance(entry, dict) and entry.get("body") == body]
            if len(selected) != 1 or not isinstance(selected[0].get("frames"), dict):
                continue
            for index, value in selected[0]["frames"].items():
                if not str(index).isdigit() or int(index) > line - 2:
                    continue
                if value is None:
                    frames.pop(int(index), None)
                elif isinstance(value, dict) and isinstance(value.get("storageFrame"), dict):
                    frames[int(index)] = (line, value["storageFrame"])
    return [frames[index] for index in sorted(frames)]


@lru_cache(maxsize=8)
def _read(path, stamp):
    states = {}
    current = (None, ())
    for line, frame in _active_frames(path):
        checkpoint = frame.get("checkpoint")
        full = isinstance(checkpoint, dict) and isinstance(checkpoint.get("data"), dict) and checkpoint.get("kind", "full") == "full"
        if full:
            current = _relation_sheet(checkpoint["data"], line)
        head = frame.get("headRevision")
        entries = {e["commitRevision"]: e for e in frame.get("logEntries", [])
                   if isinstance(e, dict) and isinstance(e.get("commitRevision"), str)}
        # Resolve the elected revision, ignoring log entries on a different branch.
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
            for op in entry.get("operations", []):
                if not isinstance(op, dict):
                    continue
                if op.get("kind") == "data_replace":
                    current = _relation_sheet(op.get("data"), line)
                elif (op.get("kind") == "sql_sheet_batch" and op.get("sheetKey") == current[0]
                      and isinstance(op.get("tableName"), str) and current[0]):
                    key, rows = current
                    title = rows[0][2].split("[", 1)[0] if rows else key
                    for statement in op.get("statements", []):
                        rows = _edit_rows(rows, op["tableName"], statement, line, title)
                    current = key, rows
            states[entry["commitRevision"]] = current
        for event in frame.get("sheetTimelineEvents", []):
            cp = event.get("checkpoint") if isinstance(event, dict) else None
            if not isinstance(cp, dict) or cp.get("kind") != "sheet_full":
                continue
            key = cp.get("sheetKey")
            updated = _relation_sheet({key: cp.get("data")}, line)
            if updated[0] or key == current[0]:
                current = updated
        if isinstance(head, str):
            states[head] = current
    return current[1]


def read_chat_relation_table(path: Path) -> list[dict]:
    """Return original cell text and its physical JSONL line, scoped to one chat."""
    path = Path(path)
    try:
        stat = filesystem_path(path).stat()
        # Small and newly-created chats may be rewritten within one filesystem clock tick.
        reader = _read.__wrapped__ if stat.st_size < 128 * 1024 else _read
        rows = reader(path, (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
    except OSError:
        return []
    return [dict(owner=name, text=text, field=field, line=line) for name, text, field, line, _ in rows if name and text.strip()]
