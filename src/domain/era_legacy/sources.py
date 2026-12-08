"""编年工程只读来源：使用主控档案与所选酒馆存档的最新状态，并多源只读提取自由叙事与因果线索。"""

from copy import deepcopy
import inspect
from io import StringIO
import json
import re
from pathlib import Path

from src.core.safety import filesystem_path, get_database_worldbook_path, get_source_paths, load_config, resolve_local_path
from src.domain import asset_index
from src.domain.protagonist.save_payload import build_protagonist_payload_from_tavern_save
from src.domain.protagonist.store import list_protagonists, load_protagonist
from src.domain.protagonist.tavern_saves import (
    discover_tavern_save_protagonists, _parse_single_tavern_save, _read_latest_stat_data,
)

_UNSAFE_BOOK_CHARS_RE = re.compile(r"[\\/:\x00-\x1f*?\"<>|]")
_ACTOR_STRIP_RE = re.compile(r"[\s·•・‧･.\-_—~`'\"“”‘’()（）\[\]【】《》,，、;；:：!！?？]+")
_FLOOR_RANGE_RE = re.compile(r"总结\s*(\d+)\s*[-~—至到]\s*(\d+)\s*楼?")
_BLOCK_SPLIT_RE = re.compile(r"(?m)^\s*---+\s*$")
_TIME_LINE_RE = re.compile(
    r"^(?:\d{1,2}[:：]\d{2}(?:\s*(?:到|至|-|—|~)\s*\d{1,2}[:：]\d{2})?"
    r"|(?:凌晨|清晨|早晨|上午|中午|下午|傍晚|晚上|夜间|深夜).{0,18})$"
)
_SUMMARY_TAG_RE = re.compile(r"<(?P<tag>summary(?:_result)?)(?:\s+[^<>]*)?>\s*(?P<body>[\s\S]*?)\s*</(?P=tag)\s*>", re.I)
_SUMMARY_FIELD = re.compile(r"^【([^】]+)】\s*[:：]?\s*(.*)$")
_ARCHIVE_EVENT = re.compile(r"^(.*?)\s*[｜|]\s*(.+?)\s*[:：]\s*(.+)$")
_THREAD_FIELDS = {"约定与未决事项", "未决事项"}
_SUMMARY_TIME_PREFIX_RE = re.compile(
    r"(?:^|^.{0,18}?于)\s*((?:[^\s，。；,于在自至到从]{1,6}纪元)?\d+年\d{1,2}月\d{1,2}日"
    r"(?:\s*(?:凌晨|清晨|早晨|上午|中午|下午|傍晚|晚上|夜间|深夜)?\s*"
    r"(?:\d{1,2}[:：]\d{2}(?:\s*(?:至|到|-|—|~)\s*\d{1,2}[:：]\d{2})?)?)?)"
)
_MD_SEP_ROW_RE = re.compile(r"^\|[\s:\-|]+\|$")
_AM_CODE_RE = re.compile(r"AM(\d+)", re.I)
_RESOLVED_FORESHADOW_RE = re.compile(
    r"(?:已回收|已解决|已揭晓|已终结|已完成|已完结|已闭环|已失效|已取消|已作废|closed|resolved|done)",
    re.I,
)
_FULFILLED_PROMISE_RE = re.compile(
    r"(?:已履行|已履约|已完成|已兑现|已解除|已失效|已取消|已作废|已违约终结|fulfilled|completed|done|closed)",
    re.I,
)
_ACU_WRAPPER_MARKERS = ("-包裹-上", "-包裹-下", "WrapperStart", "WrapperEnd")
_MD_HEADER_FIRST_CELLS = {"编码索引", "档案id", "id", "人物名称", "姓名"}
_IMPORTANCE_RANK = {"high": 0, "高": 0, "critical": 0, "medium": 1, "中": 1, "low": 2, "低": 2}
_MAX_CHRONICLE_SUMMARY_CHARS = 260
_MAX_THREAD_DETAIL_CHARS = 220
_MAX_CHRONICLE_ITEMS = 120
_SOURCE_KINDS = ("summary_worldbook", "acu_db")
_SOURCE_ALIASES = {"database_worldbook": "acu_db"}


def _paths(service):
    override = getattr(service, "era_source_paths", None)
    if override is not None:
        return override
    if config := getattr(service.dossiers, "protocol_config", None):
        return get_source_paths(config)
    return {} if service.source_dlc_path else get_source_paths(load_config())


def _database_worldbook_path(paths: dict) -> Path | None:
    """优先读取通用配置键 database_worldbook，并只读向下兼容旧键 haewood_db。"""
    raw = get_database_worldbook_path(paths)
    return Path(raw) if raw is not None else None


def _saves(paths):
    if not paths.get("chats_dir"):
        return []
    config = {"tauritavern": {"live_data_root": str(Path(paths["chats_dir"]).parent)}, "sources": {}}
    db_path = _database_worldbook_path(paths)
    params = inspect.signature(discover_tavern_save_protagonists).parameters
    if "database_worldbook_path" in params:
        return discover_tavern_save_protagonists(
            config=config, chats_dir=paths["chats_dir"], database_worldbook_path=db_path)
    return discover_tavern_save_protagonists(
        config=config, chats_dir=paths["chats_dir"], haewood_db_path=db_path)


def _archives(record):
    return [{k: row.get(k) for k in ("kind", "name", "title", "dossier_id", "life_tier", "level", "source")}
            for row in record.get("legacy_snapshots", []) if isinstance(row, dict) and row.get("dossier_id")]


def _binding(record, save_id=""):
    rows = [row for row in record.get("save_bindings", []) if isinstance(row, dict)
            and row.get("save_id") and (not save_id or row["save_id"] == save_id)]
    return max(rows, key=lambda row: str(row.get("updated_at") or ""), default={})


def source_catalog(service):
    paths = _paths(service)
    saves = _saves(paths)
    by_id = {row["save_id"]: row for row in saves}
    protagonists, owners = [], {}
    for row in list_protagonists(protagonists_dir=service.protagonists_dir):
        record = load_protagonist(row["protagonist_id"], protagonists_dir=service.protagonists_dir)
        binding = _binding(record)
        source = by_id.get(binding.get("save_id"), binding)
        card = {**row, "save_id": binding.get("save_id", ""), "legacy_snapshots": _archives(record),
                "world_time": source.get("world_time", ""),
                "current_location": source.get("current_location") or row.get("start_location", "")}
        for field in ("level", "life_tier", "life_tier_label"):
            if source.get(field):
                card[field] = source[field]
        protagonists.append(card)
        for sid in row["save_ids"]:
            owners[sid] = card
    cards = []
    primary_path = paths.get("primary_chat")
    primary_id = asset_index.chat_save_id(Path(primary_path), paths["chats_dir"]) if primary_path and paths.get("chats_dir") else ""
    for row in saves:
        owner = owners.get(row["save_id"], {})
        card = {k: row.get(k) for k in ("save_id", "name", "chat_file", "life_tier", "life_tier_label", "level",
                                          "world_time", "current_location", "has_stat_data", "updated_at")}
        cards.append({**card, "protagonist_id": owner.get("protagonist_id", ""),
                      "legacy_snapshots": owner.get("legacy_snapshots", []),
                      "is_primary": row["save_id"] == primary_id})
    return {"protagonists": protagonists, "saves": cards}


def _matching_chat(files, directory, source):
    candidates = [p for p in files if p.name == source.get("chat_file")]
    if save_id := source.get("save_id"):
        return next((p for p in candidates if asset_index.chat_save_id(p, directory) == save_id), None)
    return candidates[0] if len(candidates) == 1 else None


def _selected_floor(paths, live):
    directory = paths["chats_dir"]
    path = _matching_chat(asset_index.chat_files(directory), directory, live)
    if path is None:
        raise FileNotFoundError("所选酒馆存档已移走。")
    disk = filesystem_path(path)
    # A tavern append between the hero summary and event read must not produce a
    # generation belonging to two different floors. Retry a changing file once.
    for _ in range(2):
        before = disk.stat()
        source = _parse_single_tavern_save(path)
        state = _read_latest_stat_data(disk, before.st_size)
        after = disk.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            continue
        if not state or not source or not source.get("has_stat_data"):
            raise ValueError("这份存档尚无主角面板，请选择已有生涯记录的存档。")
        source["save_id"] = live["save_id"]
        for key in ("important_dates", "reputation", "gender", "age", "appearance", "external_db_source"):
            if not source.get(key) and live.get(key):
                source[key] = live[key]
        return source, state
    raise ValueError("酒馆正在写入所选存档，请稍后再提取。")


def read_source(service, args):
    paths = _paths(service)
    pid, sid = (str(args.get(k) or "").strip() for k in ("protagonist_id", "save_id"))
    if not pid and not sid:
        raise ValueError("请选择前代主控或酒馆存档。")
    record = load_protagonist(pid, protagonists_dir=service.protagonists_dir) if pid else {}
    binding = _binding(record)
    sid = sid or binding.get("save_id", "")
    saves = _saves(paths) if sid else []
    if sid == "primary_chat":
        primary = paths.get("primary_chat")
        primary_id = asset_index.chat_save_id(Path(primary), paths["chats_dir"]) if primary and paths.get("chats_dir") else ""
        sid = next((row["save_id"] for row in saves if row["save_id"] == primary_id), "")
        if not sid:
            raise FileNotFoundError("找不到配置中的主要酒馆存档。")
    live = next((row for row in saves if row["save_id"] == sid), None)
    binding = _binding(record, sid)
    if pid and sid and not binding:
        raise ValueError("所选主控没有关联这份存档，请选择档案中的存档或单独指定存档。")
    if not record and live:
        owner = next((row for row in list_protagonists(protagonists_dir=service.protagonists_dir)
                      if sid in row["save_ids"]), None)
        if owner:
            pid = owner["protagonist_id"]
            record = load_protagonist(pid, protagonists_dir=service.protagonists_dir)
    if sid and not live and not binding:
        raise FileNotFoundError("找不到所选酒馆存档。")
    state = {}
    if live:
        live, state = _selected_floor(paths, live)
        imported = build_protagonist_payload_from_tavern_save(live)
        if not record:
            record = {**imported, "protagonist_id": "", "version_label": "", "revision": 0}
        custom = imported["custom_start"]
        source = live
    else:
        history = binding.get("snapshots") or []
        source = {**binding, **(history[-1] if history else {})}
        custom = source.get("custom_start") or record["custom_start"]
    # Supplying this in-memory snapshot stops the legacy reader from looking up
    # another file, and keeps selected live statistics ahead of older bindings.
    snapshot = {**source, "custom_start": custom}
    safe_record = {**record, "custom_start": custom,
                   "save_bindings": [{"save_id": sid or "local", "snapshots": [snapshot]}]}
    return safe_record, source, state


def _clip_text(text: str, limit: int) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def _first_clause(text: str, limit: int = 28) -> str:
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return ""
    head = re.split(r"[。！？!?；;\n]", cleaned, maxsplit=1)[0].strip() or cleaned
    return _clip_text(head, limit)


def _normalize_actor_name(name: str) -> str:
    return _ACTOR_STRIP_RE.sub("", str(name or "")).casefold()


def _sample_preserve_ends(items: list, limit: int) -> list:
    total = len(items)
    if total <= limit:
        return list(items)
    if limit <= 1:
        return [items[-1]] if items else []
    indices: list[int] = []
    seen: set[int] = set()
    step = (total - 1) / (limit - 1)
    for i in range(limit):
        idx = total - 1 if i == limit - 1 else round(i * step)
        idx = max(0, min(total - 1, idx))
        if idx not in seen:
            indices.append(idx)
            seen.add(idx)
    return [items[i] for i in indices]


def _worlds_dir(paths: dict) -> Path | None:
    candidates: list[Path] = []
    if paths.get("live_data_root"):
        candidates.append(Path(paths["live_data_root"]) / "worlds")
    if database_book := _database_worldbook_path(paths):
        candidates.append(database_book.parent)
    if paths.get("summary_worldbook"):
        candidates.append(Path(paths["summary_worldbook"]).parent)
    if paths.get("official_worldbook"):
        candidates.append(Path(paths["official_worldbook"]).parent)
    if paths.get("chats_dir"):
        chats_path = Path(paths["chats_dir"])
        candidates.append(chats_path.parent.parent / "worlds")
        candidates.append(chats_path.parent / "worlds")
    for cand in candidates:
        try:
            disk = filesystem_path(cand)
            if disk.is_dir() and not disk.is_symlink():
                return resolve_local_path(cand)
        except OSError:
            continue
    return None


def _settings_path(paths: dict) -> Path | None:
    candidates: list[Path] = []
    if paths.get("settings_file"):
        candidates.append(Path(paths["settings_file"]))
    if paths.get("live_data_root"):
        candidates.append(Path(paths["live_data_root"]) / "settings.json")
    for cand in candidates:
        try:
            disk = filesystem_path(cand)
            if disk.is_file() and not disk.is_symlink():
                return resolve_local_path(cand)
        except OSError:
            continue
    return None


def _safe_worldbook_path(worlds_dir: Path | None, book_name: str) -> Path | None:
    """校验世界书叶子文件名安全并限定在 <live_data_root>/worlds/ 目录内，严防路径穿越。"""
    if worlds_dir is None or not isinstance(book_name, str):
        return None
    raw = book_name.strip()
    if not raw:
        return None
    stem = raw[:-5] if raw.lower().endswith(".json") else raw
    if not stem or stem in (".", "..") or ".." in stem or _UNSAFE_BOOK_CHARS_RE.search(stem):
        return None
    try:
        base_resolved = resolve_local_path(worlds_dir)
        base_disk = filesystem_path(base_resolved)
        if not base_disk.is_dir() or base_disk.is_symlink():
            return None
        candidate = base_resolved / f"{stem}.json"
        cand_disk = filesystem_path(candidate)
        if cand_disk.is_symlink() or not cand_disk.is_file():
            return None
        resolved = resolve_local_path(candidate)
        if resolved.parent != base_resolved:
            return None
        return resolved
    except OSError:
        return None


def _read_worldbook_entries(path: Path) -> list[dict]:
    try:
        payload = json.loads(filesystem_path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    return _book_entries(payload)


def _book_entries(payload):
    raw_entries = payload.get("entries") if isinstance(payload, dict) else payload
    if isinstance(raw_entries, dict):
        return [row for row in raw_entries.values() if isinstance(row, dict)]
    if isinstance(raw_entries, list):
        return [row for row in raw_entries if isinstance(row, dict)]
    return []


def _parse_md_table_rows(content: str) -> list[list[str]]:
    """解析 Markdown 表格数据行，兼容单行导出条目（无表头）与带表头完整表格。"""
    rows: list[list[str]] = []
    for raw_line in str(content or "").splitlines():
        line = raw_line.strip()
        if not (line.startswith("|") and line.endswith("|")):
            continue
        if _MD_SEP_ROW_RE.match(line):
            continue
        cells = [cell.strip() for cell in line[1:-1].split("|")]
        if not cells or not any(cells):
            continue
        if cells[0].casefold() in _MD_HEADER_FIRST_CELLS:
            continue
        rows.append(cells)
    return rows


_SHEET_SQL_ID = r'[`"]?[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*[`"]?'
_SHEET_SQL_ALIASES = {
    "id": ("row_id", "档案ID", "编码索引"),
    "row_id": ("row_id",),
    "code": ("编码索引", "关联编码"),
    "related_code": ("关联编码", "编码索引"),
    "time_span": ("时间跨度",),
    "time": ("时间跨度",),
    "location": ("地点",),
    "place": ("地点",),
    "summary": ("纪要", "详细内容"),
    "memo": ("纪要",),
    "participants": ("参与人员",),
    "actors": ("参与人员",),
    "archive_id": ("档案ID",),
    "theme": ("伏笔主题", "约定主题"),
    "topic": ("伏笔主题", "约定主题"),
    "title": ("伏笔主题", "约定主题"),
    "parties": ("约定双方",),
    "detail": ("详细内容", "纪要"),
    "content": ("详细内容", "纪要"),
    "importance": ("重要度",),
    "status": ("状态",),
    "source": ("信息来源",),
    "info_source": ("信息来源",),
}


def _resolve_sheet_col(header: list[str], raw_col: str) -> int | None:
    cleaned = str(raw_col or "").strip().strip('`"')
    if not cleaned:
        return None
    norm = cleaned.casefold()
    for idx, cell in enumerate(header):
        if str(cell or "").strip().casefold() == norm:
            return idx
    for alias in _SHEET_SQL_ALIASES.get(norm, ()):
        alias_cf = alias.casefold()
        for idx, cell in enumerate(header):
            if str(cell or "").strip().casefold() == alias_cf:
                return idx
    return None


def _parse_sheet_sql_pairs(text: str, _sql_value: str, _comma, _literal) -> list[tuple[str, str]] | None:
    pair_re = re.compile(rf"\s*({_SHEET_SQL_ID})\s*=\s*({_sql_value})\s*", re.I)
    values: list[tuple[str, str]] = []
    body = text.strip()
    pos = 0
    while pos < len(body):
        match = pair_re.match(body, pos)
        if not match:
            return None
        values.append((match[1].strip('`"'), _literal(match[2])))
        pos = match.end()
        if not body[pos:].strip():
            return values
        sep = _comma.match(body, pos)
        if not sep:
            return None
        pos = sep.end()
    return None


def _edit_sheet_content(content: Any, table: str, statement: str) -> list:
    from src.domain.character.chat_relation_table import (
        _COMMA,
        _INSERT_ROW,
        _SQL_VALUE,
        _literal,
        _sql_values,
    )

    if not isinstance(content, list) or not content or not isinstance(content[0], list) or not isinstance(statement, str):
        return content if isinstance(content, list) else []
    header = [str(c or "").strip() for c in content[0]]
    rows = [list(r) if isinstance(r, list) else [] for r in content[1:]]
    escaped_table = re.escape(table)
    sql = statement.strip().removesuffix(";").strip()

    insert = re.fullmatch(rf"INSERT\s+INTO\s+{escaped_table}\s*\(([^()]+)\)\s+VALUES\s*(.+)", sql, re.I | re.S)
    if insert:
        cols = [c.strip().strip('`"') for c in insert[1].split(",")]
        col_indices = [_resolve_sheet_col(header, c) for c in cols]
        if not any(idx is not None for idx in col_indices):
            return content
        row_id_idx = _resolve_sheet_col(header, "row_id")
        result = list(rows)
        raw, pos = insert[2], 0
        while pos < len(raw):
            match = _INSERT_ROW.match(raw, pos)
            if match is None:
                return content
            values = _sql_values(match[1])
            if values is None or len(values) != len(cols):
                return content
            new_row = [""] * len(header)
            for idx, val in zip(col_indices, values):
                if idx is not None:
                    new_row[idx] = val
            if row_id_idx is not None and new_row[row_id_idx]:
                if any(row_id_idx < len(old) and str(old[row_id_idx]) == str(new_row[row_id_idx]) for old in result):
                    return content
            result.append(new_row)
            pos = match.end()
            if pos == len(raw):
                return [header, *result]
            sep = _COMMA.match(raw, pos)
            if sep is None:
                return content
            pos = sep.end()
        return content

    update = re.fullmatch(
        rf"UPDATE\s+{escaped_table}\s+SET\s+(.+)\s+WHERE\s+({_SHEET_SQL_ID}\s*=\s*{_SQL_VALUE})",
        sql,
        re.I | re.S,
    )
    delete = re.fullmatch(
        rf"DELETE\s+FROM\s+{escaped_table}(?:\s+WHERE\s+({_SHEET_SQL_ID}\s*=\s*{_SQL_VALUE}))?",
        sql,
        re.I,
    )
    if not update and not delete:
        return content
    if delete and not delete[1]:
        return [header]
    cond_pairs = _parse_sheet_sql_pairs(update[2] if update else delete[1], _SQL_VALUE, _COMMA, _literal)
    if not cond_pairs or len(cond_pairs) != 1:
        return content
    cond_col, cond_val = cond_pairs[0]
    cond_idx = _resolve_sheet_col(header, cond_col)
    if cond_idx is None:
        return content
    if delete:
        kept = [r for r in rows if not (cond_idx < len(r) and str(r[cond_idx]) == str(cond_val))]
        return [header, *kept]
    set_pairs = _parse_sheet_sql_pairs(update[1], _SQL_VALUE, _COMMA, _literal)
    if not set_pairs:
        return content
    resolved_sets = [(idx, val) for col, val in set_pairs if (idx := _resolve_sheet_col(header, col)) is not None]
    if not resolved_sets:
        return content
    updated_rows: list[list] = []
    for r in rows:
        row_copy = list(r)
        if cond_idx < len(row_copy) and str(row_copy[cond_idx]) == str(cond_val):
            max_idx = max(idx for idx, _ in resolved_sets)
            if len(row_copy) <= max_idx:
                row_copy.extend([""] * (max_idx + 1 - len(row_copy)))
            for idx, val in resolved_sets:
                row_copy[idx] = val
        updated_rows.append(row_copy)
    return [header, *updated_rows]


def _apply_write_set(current: dict, write_set: Any) -> None:
    if not isinstance(write_set, dict):
        return
    if isinstance(write_set.get("sheetKey"), str) and isinstance(write_set.get("data"), dict):
        current[write_set["sheetKey"]] = deepcopy(write_set["data"])
        return
    source = write_set.get("sheets") if isinstance(write_set.get("sheets"), dict) else write_set
    for sk, sv in source.items():
        if not isinstance(sk, str):
            continue
        if isinstance(sv, dict) and ("content" in sv or sk == "mate" or sk.startswith("sheet_")):
            current[sk] = deepcopy(sv)
        elif isinstance(sv, list) and isinstance(current.get(sk), dict):
            current[sk] = {**current[sk], "content": deepcopy(sv)}


def _scope_partitions(container: Any, marker_keys: tuple[str, ...]) -> dict[str, dict]:
    if not isinstance(container, dict):
        return {}
    if any(k in container for k in marker_keys):
        return {"": container}
    return {str(k): v for k, v in container.items() if isinstance(v, dict)}


def _read_chat_snapshots(stream):
    metadata = {}
    frames_by_key: dict[str, dict[int, dict]] = {}
    has_header = False
    for index, line in enumerate(stream):
        if index and "TavernDB_ACU_IsolatedData" not in line and "TavernDB_ACU_NativeSwipeState" not in line:
            continue
        try:
            message = json.loads(line.lstrip("\ufeff"))
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        meta = message.get("chat_metadata")
        if index == 0 and isinstance(meta, dict):
            has_header = True
            if isinstance(meta.get("variables"), dict):
                metadata = meta["variables"]
        if "chat_metadata" in message or message.get("is_user") is True:
            continue
        swipes = message.get("swipes")
        active = message.get("swipe_id", 0)
        if isinstance(swipes, list) and swipes:
            if type(active) is not int or not 0 <= active < len(swipes):
                continue
            body = swipes[active]
        else:
            body = message.get("mes")
        isolated_parts = _scope_partitions(message.get("TavernDB_ACU_IsolatedData"), ("storageFrame",))
        native_parts = _scope_partitions(message.get("TavernDB_ACU_NativeSwipeState"), ("entries", "activeBody"))
        if not isolated_parts and not native_parts:
            continue
        msg_idx = index - 1 if has_header else index
        for key in isolated_parts.keys() | native_parts.keys():
            direct = isolated_parts.get(key)
            native = native_parts.get(key)
            active_direct = not isinstance(swipes, list) or len(swipes) <= 1 or body == message.get("mes")
            if isinstance(native, dict) and native.get("activeBody") != body:
                active_direct = False
            if active_direct and isinstance(direct, dict) and isinstance(direct.get("storageFrame"), dict):
                frames_by_key.setdefault(key, {})[msg_idx] = direct["storageFrame"]
            if not isinstance(native, dict):
                continue
            entries = native.get("entries")
            if not isinstance(entries, list):
                continue
            selected = [entry for entry in entries if isinstance(entry, dict) and entry.get("body") == body]
            if len(selected) != 1 or not isinstance(selected[0].get("frames"), dict):
                continue
            for f_idx, value in selected[0]["frames"].items():
                if not str(f_idx).isdigit() or int(f_idx) > msg_idx:
                    continue
                bucket = frames_by_key.setdefault(key, {})
                if value is None:
                    bucket.pop(int(f_idx), None)
                elif isinstance(value, dict) and isinstance(value.get("storageFrame"), dict):
                    bucket[int(f_idx)] = value["storageFrame"]

    latest = {}
    for key, idx_frames in frames_by_key.items():
        states: dict[str, dict] = {}
        current: dict = {}
        for msg_idx in sorted(idx_frames):
            frame = idx_frames[msg_idx]
            checkpoint = frame.get("checkpoint")
            full = isinstance(checkpoint, dict) and isinstance(checkpoint.get("data"), dict) and checkpoint.get("kind", "full") == "full"
            if full:
                current = deepcopy(checkpoint["data"])
            head = frame.get("headRevision")
            logs = frame.get("logEntries") if isinstance(frame.get("logEntries"), list) else []
            entries_by_rev = {
                e["commitRevision"]: e for e in logs
                if isinstance(e, dict) and isinstance(e.get("commitRevision"), str)
            }
            if isinstance(head, str) and entries_by_rev:
                chain, seen = [], set()
                cursor = head
                while isinstance(cursor, str) and cursor in entries_by_rev and cursor not in seen:
                    seen.add(cursor)
                    entry = entries_by_rev[cursor]
                    chain.append(entry)
                    cursor = entry.get("parentRevision")
                if not full:
                    if isinstance(cursor, str) and cursor in states:
                        current = deepcopy(states[cursor])
                    elif cursor is not None or states:
                        current = {}
                ordered_entries = list(reversed(chain))
            else:
                ordered_entries = [e for e in logs if isinstance(e, dict)]

            _apply_write_set(current, frame.get("writeSet"))
            for entry in ordered_entries:
                _apply_write_set(current, entry.get("writeSet"))
                operations = entry.get("operations", [entry])
                if not isinstance(operations, list):
                    continue
                for op in operations:
                    if not isinstance(op, dict):
                        continue
                    kind = op.get("kind")
                    if kind == "data_replace":
                        data = op.get("data")
                        if isinstance(data, dict):
                            current = deepcopy(data)
                    elif kind == "sql_sheet_batch" and isinstance(op.get("sheetKey"), str) and isinstance(op.get("tableName"), str):
                        sheet_key = op["sheetKey"]
                        sheet_obj = current.get(sheet_key)
                        if isinstance(sheet_obj, dict) and isinstance(sheet_obj.get("content"), list):
                            new_content = sheet_obj["content"]
                            for statement in op.get("statements") or []:
                                new_content = _edit_sheet_content(new_content, op["tableName"], statement)
                            current[sheet_key] = {**sheet_obj, "content": new_content}
                    elif kind in ("write_set", "writeSet") or isinstance(op.get("writeSet"), dict):
                        _apply_write_set(current, op.get("writeSet") if isinstance(op.get("writeSet"), dict) else op.get("data"))
                if isinstance(entry.get("commitRevision"), str):
                    states[entry["commitRevision"]] = deepcopy(current)

            for event in frame.get("sheetTimelineEvents") or []:
                cp = event.get("checkpoint") if isinstance(event, dict) else None
                if not isinstance(cp, dict) or cp.get("kind") != "sheet_full":
                    continue
                sk = cp.get("sheetKey")
                if isinstance(sk, str) and isinstance(cp.get("data"), dict):
                    current[sk] = deepcopy(cp["data"])

            if isinstance(head, str):
                states[head] = deepcopy(current)
        if current:
            latest[key] = current
    return metadata, list(latest.values())


def _summary_sections(block: str) -> tuple[list[str], list[str]]:
    """按官方分项档案逐项保留事件；时间地点档案沿用原来的分段。"""
    events, narrative, changes, threads = [], [], [], []
    field = ""
    for raw in block.splitlines():
        line = re.sub(r"^[-*]\s+", "", raw.strip())
        if not line:
            continue
        marker = _SUMMARY_FIELD.match(line)
        if marker:
            field, line = marker.groups()
        if field in _THREAD_FIELDS:
            if line and line.strip("。 .") not in {"无", "暂无", "无未决事项"}:
                threads.append(line)
            if field == "未决事项" and marker and line:
                # 旧版每个时段以行内字段收尾，下一个时段仍属于经历正文。
                field = ""
        elif field == "时空与事件":
            match = _ARCHIVE_EVENT.match(line)
            if match:
                time, place, event = match.groups()
                events.append(f"{time} | {place}\n{event}")
            elif line and events:
                events[-1] += "\n" + line
            elif line:
                narrative.append(line)
        elif field == "信息与关系变化":
            if line:
                changes.append(line)
        else:
            narrative.append(raw.strip())
    if events:
        events[-1] = "\n".join([events[-1], *changes])
    elif changes:
        narrative.extend(changes)
    if narrative:
        events.insert(0, "\n".join(narrative))
    return events, threads


def _parse_summary_entry_blocks(
    entry: dict,
    *,
    floor_start: int | None,
    floor_end: int | None,
    threads: list[dict],
    source: str = "summary_worldbook",
    source_label: str = "",
    code: str = "",
) -> list[dict]:
    comment = str(entry.get("comment") or "").strip() or f"总结条目-{entry.get('uid', '')}"
    uid = entry.get("uid", "")
    raw_content = str(entry.get("content") or "").strip()
    if not raw_content:
        return []
    raw_content = _SUMMARY_TAG_RE.sub(lambda m: m["body"], raw_content)
    base_code = code or (f"F{floor_start}-{floor_end}" if floor_start is not None and floor_end is not None else f"WB-{uid}")
    raw_blocks = []
    for block_no, block in enumerate(_BLOCK_SPLIT_RE.split(raw_content), 1):
        events, pending = _summary_sections(block)
        raw_blocks.extend(events)
        for num, detail in enumerate(pending, 1):
            threads.append({
                "kind": "promise" if re.search(r"约定|约好|答应|承诺|履约", detail) else "foreshadowing",
                "id": f"{base_code}-{uid}-{block_no}-{num}", "title": _first_clause(detail, 64),
                "parties": "", "importance": "medium", "status": "未决",
                "detail": _clip_text(detail, _MAX_THREAD_DETAIL_CHARS), "source": source_label or comment,
            })
    records: list[dict] = []
    multi = len(raw_blocks) > 1
    for idx, block in enumerate(raw_blocks, 1):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        time_span = ""
        location = ""
        body_start = 0
        if re.search(r"[｜|]", lines[0]):
            left, right = re.split(r"[｜|]", lines[0], maxsplit=1)
            time_span = left.strip()
            location = right.strip().rstrip(":：").strip()
            body_start = 1
            if len(lines) > 1 and _TIME_LINE_RE.match(lines[1]):
                time_span = f"{time_span} {lines[1]}".strip()
                body_start = 2
        body_lines = lines[body_start:] if body_start < len(lines) else lines
        body_text = " ".join(body_lines).strip()
        if not body_text:
            continue
        if not time_span:
            m_time = _SUMMARY_TIME_PREFIX_RE.match(body_text)
            if m_time:
                time_span = m_time.group(1).strip()
        loc_leaf = re.split(r"[-—→至~]", location)[-1].strip() if location else ""
        title = f"{comment} · {loc_leaf}" if loc_leaf else (f"{comment} #{idx}" if multi else comment)
        row: dict = {
            "source": source,
            "code": f"{base_code}#{idx}" if multi else base_code,
            "title": _clip_text(title, 64),
            "time_span": _clip_text(time_span, 64),
            "location": _clip_text(location, 96),
            "summary": _clip_text(body_text, _MAX_CHRONICLE_SUMMARY_CHARS),
            "participants": "",
        }
        if floor_start is not None:
            row["floor_start"] = floor_start
        if floor_end is not None:
            row["floor_end"] = floor_end
        records.append(row)
    return records


def _safe_sort_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _extract_summary_worldbook(worlds_dir: Path | None, metadata_vars: dict, fallback: Path | None):
    """源 1：按存档首行 chat_metadata.variables 动态定位本局总结世界书并提取启用条目。"""
    if worlds_dir is None or not isinstance(metadata_vars, dict):
        return [], [], []

    chosen_name = ""
    chosen_entries: list[dict] = []

    primary_book = str(metadata_vars.get("summary_assistant_worldbook") or "").strip()
    if primary_book:
        book_path = _safe_worldbook_path(worlds_dir, primary_book)
        if book_path is not None:
            enabled = [
                e for e in _read_worldbook_entries(book_path)
                if not e.get("disable") and str(e.get("content") or "").strip()
            ]
            if enabled:
                chosen_name = book_path.stem
                chosen_entries = enabled

    if not chosen_entries:
        archive = metadata_vars.get("summary_assistant_archive")
        if isinstance(archive, dict):
            for book_name, meta in archive.items():
                if not isinstance(book_name, str) or not isinstance(meta, dict):
                    continue
                book_path = _safe_worldbook_path(worlds_dir, book_name)
                if book_path is None:
                    continue
                raw_records = meta.get("records")
                if isinstance(raw_records, dict):
                    record_keys = {str(k).strip() for k in raw_records.keys() if str(k).strip()}
                elif isinstance(raw_records, list):
                    record_keys = {str(k).strip() for k in raw_records if str(k).strip()}
                else:
                    record_keys = set()
                if not record_keys:
                    continue
                enabled = [
                    e for e in _read_worldbook_entries(book_path)
                    if not e.get("disable") and str(e.get("content") or "").strip()
                ]
                comments = {str(e.get("comment") or "").strip() for e in enabled}
                if comments & record_keys:
                    chosen_name = book_path.stem
                    chosen_entries = enabled
                    break

    if not chosen_entries and fallback and not primary_book:
        book_path = _safe_worldbook_path(worlds_dir, fallback.name)
        if book_path is not None and book_path == resolve_local_path(fallback):
            chosen_entries = [e for e in _read_worldbook_entries(book_path)
                              if not e.get("disable") and str(e.get("content") or "").strip()]
            chosen_name = book_path.stem
    if not chosen_entries:
        return [], [], []

    return _parse_summary_book(chosen_name, chosen_entries)


def _parse_summary_book(chosen_name, chosen_entries):
    parsed_entries = []
    max_covered_floor = 0
    for entry in chosen_entries:
        comment = str(entry.get("comment") or "").strip()
        m_floor = _FLOOR_RANGE_RE.search(comment)
        if m_floor:
            f_start, f_end = int(m_floor.group(1)), int(m_floor.group(2))
            max_covered_floor = max(max_covered_floor, f_end)
            sort_key = (0, f_start, f_end, _safe_sort_int(entry.get("order")), _safe_sort_int(entry.get("uid")))
        else:
            f_start, f_end = None, None
            sort_key = (1, 0, 0, _safe_sort_int(entry.get("order")), _safe_sort_int(entry.get("uid")))
        parsed_entries.append((sort_key, entry, f_start, f_end))

    parsed_entries.sort(key=lambda item: item[0])
    chronicle: list[dict] = []
    threads: list[dict] = []
    for _, entry, f_start, f_end in parsed_entries:
        chronicle.extend(_parse_summary_entry_blocks(entry, floor_start=f_start, floor_end=f_end,
                                                    threads=threads, source_label=chosen_name))

    if not chronicle and not threads:
        return [], [], []

    floor_hint = f"，覆盖至第 {max_covered_floor} 楼" if max_covered_floor else ""
    sources_meta = [{
        "kind": "summary_worldbook",
        "label": chosen_name,
        "count": len(chronicle),
        "detail": f"{len(chosen_entries)} 条启用总结{floor_hint}，解析 {len(chronicle)} 段经历",
    }]
    return sources_meta, chronicle, threads


def _is_acu_wrapper(comment: str) -> bool:
    return any(marker in comment for marker in _ACU_WRAPPER_MARKERS)


def _acu_readable_owners(entries: list[dict]) -> set[str]:
    """从 TavernDB-ACU-ReadableDataTable 的 # 主角信息 表格提取归一化主角名集合。"""
    owners: set[str] = set()
    for entry in entries:
        if entry.get("disable"):
            continue
        comment = str(entry.get("comment") or "").strip()
        content = str(entry.get("content") or "")
        if comment != "TavernDB-ACU-ReadableDataTable" and "# 主角信息" not in content:
            continue
        section = content.split("# 主角信息", 1)[1] if "# 主角信息" in content else content
        # 截断到下一个一级/二级标题，避免误读角色表里的其他人物
        next_heading = re.search(r"(?m)^#{1,2}\s+", section)
        if next_heading:
            section = section[: next_heading.start()]
        table_lines = [ln.strip() for ln in section.splitlines() if ln.strip().startswith("|") and ln.strip().endswith("|")]
        if len(table_lines) < 3:
            continue
        headers = [cell.strip() for cell in table_lines[0][1:-1].split("|")]
        name_col = next((i for i, h in enumerate(headers) if h in ("人物名称", "姓名")), 0)
        for row_line in table_lines[2:]:
            if _MD_SEP_ROW_RE.match(row_line):
                continue
            cells = [cell.strip() for cell in row_line[1:-1].split("|")]
            if name_col < len(cells) and cells[name_col]:
                norm = _normalize_actor_name(cells[name_col])
                if norm:
                    owners.add(norm)
    return owners


def _acu_matches_hero(book_stem: str, entries: list[dict], hero_norm: str) -> bool:
    """强制主角归属校验：严防不同存档主角串味挂载他人的数据库。"""
    if not hero_norm:
        return False
    owners = _acu_readable_owners(entries)
    if owners:
        return hero_norm in owners

    # 仅在缺少 # 主角信息 表时，兜底核查文件名或前 5 条纪要参与人员
    cleaned_stem = re.sub(r"(?:数据库|db|_db)$", "", book_stem, flags=re.I)
    if _normalize_actor_name(cleaned_stem) == hero_norm:
        return True

    sample_rows: list[list[str]] = []
    for entry in entries:
        if entry.get("disable"):
            continue
        comment = str(entry.get("comment") or "")
        if "TavernDB-ACU-CustomExport-纪要-" not in comment or _is_acu_wrapper(comment):
            continue
        for row in _parse_md_table_rows(str(entry.get("content") or "")):
            sample_rows.append(row)
            if len(sample_rows) >= 5:
                break
        if len(sample_rows) >= 5:
            break
    if not sample_rows:
        return False
    hits = 0
    for row in sample_rows:
        if len(row) >= 5:
            actors = {_normalize_actor_name(part) for part in re.split(r"[,，、/]+", row[4]) if part.strip()}
            if hero_norm in actors:
                hits += 1
    return hits >= max(1, (len(sample_rows) + 1) // 2)


def _extract_acu_databases(paths: dict, worlds_dir: Path | None, hero_name: str):
    """源 2：只读扫描 settings.json globalSelect 中的数据库，强制主角归属校验后解析纪要/伏笔/约定。"""
    hero_norm = _normalize_actor_name(hero_name)
    if not hero_norm:
        return

    candidate_paths: list[Path] = []
    seen_resolved: set[str] = set()

    def _add_candidate(path: Path | None):
        if path is None:
            return
        try:
            resolved = resolve_local_path(path)
            disk = filesystem_path(resolved)
            if disk.is_symlink() or not disk.is_file():
                return
            key = str(resolved).casefold()
            if key not in seen_resolved:
                seen_resolved.add(key)
                candidate_paths.append(resolved)
        except OSError:
            return

    selected_books: list[str] = []
    settings_file = _settings_path(paths)
    if settings_file is not None:
        try:
            settings_data = json.loads(filesystem_path(settings_file).read_text(encoding="utf-8-sig"))
            from src.core.worldbook_discovery import world_info_settings
            wi = world_info_settings(settings_data).get("world_info") or {}
            raw_select = wi.get("globalSelect")
            if isinstance(raw_select, list):
                selected_books.extend(str(item).strip() for item in raw_select if isinstance(item, str) and item.strip())
            raw_char_lore = wi.get("charLore")
            if isinstance(raw_char_lore, list):
                for row in raw_char_lore:
                    if not isinstance(row, dict):
                        continue
                    extra = row.get("extraBooks")
                    if isinstance(extra, list):
                        selected_books.extend(str(item).strip() for item in extra if isinstance(item, str) and item.strip())
        except (OSError, ValueError, AttributeError):
            selected_books = []

    if worlds_dir is not None:
        for book_name in dict.fromkeys(selected_books):
            _add_candidate(_safe_worldbook_path(worlds_dir, book_name))
    if db_path := _database_worldbook_path(paths):
        if worlds_dir is not None:
            _add_candidate(_safe_worldbook_path(worlds_dir, db_path.name))
        _add_candidate(db_path)

    for db_path in candidate_paths:
        entries = _read_worldbook_entries(db_path)
        if not entries:
            continue
        is_acu = any(
            "TavernDB-ACU-CustomExport-" in str(e.get("comment") or "")
            or str(e.get("comment") or "").strip() == "TavernDB-ACU-ReadableDataTable"
            for e in entries
        )
        if not is_acu:
            continue
        if not _acu_matches_hero(db_path.stem, entries, hero_norm):
            continue

        yield _parse_acu_entries(db_path.stem, entries)


def _acu_rows(entry):
    if "_cells" in entry:
        return entry["_cells"]
    return _parse_md_table_rows(entry.get("content") or "")


def _parse_acu_entries(label, entries):
    # 1) 纪要（明细优先，缺失明细时兜底 纪要索引）
    memo_rows: list[tuple[tuple, dict]] = []
    memo_seq = 0
    for entry in entries:
        comment = str(entry.get("comment") or "").strip()
        if entry.get("disable") or _is_acu_wrapper(comment):
            continue
        if not comment.startswith("TavernDB-ACU-CustomExport-纪要-"):
            continue
        for cells in _acu_rows(entry):
            if len(cells) < 4:
                continue
            code, time_span, location, summary_text = cells[0], cells[1], cells[2], cells[3]
            participants = cells[4] if len(cells) >= 5 else ""
            if not summary_text:
                continue
            memo_seq += 1
            m_am = _AM_CODE_RE.search(code)
            sort_key = (0, int(m_am.group(1)), memo_seq) if m_am else (1, 0, memo_seq)
            memo_rows.append((sort_key, {
                "source": "acu_db",
                "code": _clip_text(code, 24),
                "title": _clip_text(f"{code} · {_first_clause(summary_text, 28)}" if code else _first_clause(summary_text, 34), 64),
                "time_span": _clip_text(time_span, 64),
                "location": _clip_text(location, 96),
                "summary": _clip_text(summary_text, _MAX_CHRONICLE_SUMMARY_CHARS),
                "participants": _clip_text(participants, 96),
            }))
    if not memo_rows:
        for entry in entries:
            comment = str(entry.get("comment") or "").strip()
            if comment != "TavernDB-ACU-CustomExport-纪要索引":
                continue
            for cells in _acu_rows(entry):
                if len(cells) < 4:
                    continue
                code, time_span, location, summary_text = cells[0], cells[1], cells[2], cells[3]
                participants = cells[4] if len(cells) >= 5 else ""
                if not summary_text:
                    continue
                memo_seq += 1
                m_am = _AM_CODE_RE.search(code)
                sort_key = (0, int(m_am.group(1)), memo_seq) if m_am else (1, 0, memo_seq)
                memo_rows.append((sort_key, {
                    "source": "acu_db",
                    "code": _clip_text(code, 24),
                    "title": _clip_text(f"{code} · {_first_clause(summary_text, 28)}" if code else _first_clause(summary_text, 34), 64),
                    "time_span": _clip_text(time_span, 64),
                    "location": _clip_text(location, 96),
                    "summary": _clip_text(summary_text, _MAX_CHRONICLE_SUMMARY_CHARS),
                    "participants": _clip_text(participants, 96),
                }))
    memo_rows.sort(key=lambda item: item[0])
    db_chronicle = [item[1] for item in memo_rows]

    # 2) 伏笔与约定
    open_foreshadow = 0
    resolved_foreshadow = 0
    open_promises = 0
    fulfilled_promises = 0
    db_threads: list[dict] = []

    for entry in entries:
        comment = str(entry.get("comment") or "").strip()
        if entry.get("disable") or _is_acu_wrapper(comment):
            continue
        if comment.startswith("TavernDB-ACU-CustomExport-伏笔-"):
            for cells in _acu_rows(entry):
                if len(cells) < 4:
                    continue
                # | 档案ID | 关联编码 | 伏笔主题 | 详细内容 | 重要度 | 状态 | 信息来源 |
                arch_id = cells[0]
                theme = cells[2] if len(cells) >= 3 else ""
                detail = cells[3] if len(cells) >= 4 else ""
                importance = (cells[4] if len(cells) >= 5 else "").strip().lower()
                status = (cells[5] if len(cells) >= 6 else "").strip() or "持续中"
                info_src = (cells[6] if len(cells) >= 7 else "").strip() or label
                if not (theme or detail):
                    continue
                if _RESOLVED_FORESHADOW_RE.search(status):
                    resolved_foreshadow += 1
                    continue
                open_foreshadow += 1
                db_threads.append({
                    "kind": "foreshadowing",
                    "id": _clip_text(arch_id, 32),
                    "title": _clip_text(theme or _first_clause(detail, 32), 64),
                    "parties": "",
                    "importance": importance or "medium",
                    "status": _clip_text(status, 24),
                    "detail": _clip_text(detail, _MAX_THREAD_DETAIL_CHARS),
                    "source": _clip_text(info_src, 48),
                })
        elif comment.startswith("TavernDB-ACU-CustomExport-约定-"):
            for cells in _acu_rows(entry):
                if len(cells) < 5:
                    continue
                # | 档案ID | 关联编码 | 约定主题 | 约定双方 | 详细内容 | 重要度 | 状态 | 信息来源 |
                arch_id = cells[0]
                theme = cells[2]
                parties = cells[3]
                detail = cells[4]
                importance = (cells[5] if len(cells) >= 6 else "").strip().lower()
                status = (cells[6] if len(cells) >= 7 else "").strip() or "进行中"
                info_src = (cells[7] if len(cells) >= 8 else "").strip() or label
                if not (theme or detail):
                    continue
                if _FULFILLED_PROMISE_RE.search(status):
                    fulfilled_promises += 1
                    continue
                open_promises += 1
                db_threads.append({
                    "kind": "promise",
                    "id": _clip_text(arch_id, 32),
                    "title": _clip_text(theme or _first_clause(detail, 32), 64),
                    "parties": _clip_text(parties, 64),
                    "importance": importance or "medium",
                    "status": _clip_text(status, 24),
                    "detail": _clip_text(detail, _MAX_THREAD_DETAIL_CHARS),
                    "source": _clip_text(info_src, 48),
                })

    if not db_chronicle and not db_threads:
        return [], [], []
    parts = [f"纪要 {len(db_chronicle)} 条", f"未回收伏笔 {open_foreshadow} 条", f"未履约约定 {open_promises} 条"]
    if resolved_foreshadow + fulfilled_promises:
        parts.append(f"已结案线索 {resolved_foreshadow + fulfilled_promises} 条")
    return [{"kind": "acu_db", "label": label, "count": len(db_chronicle) + len(db_threads),
             "detail": " · ".join(parts)}], db_chronicle, db_threads


_TABLE_COLUMNS = {
    "纪要": ("编码索引", "时间跨度", "地点", "纪要", "参与人员"),
    "伏笔": ("档案ID", "关联编码", "伏笔主题", "详细内容", "重要度", "状态", "信息来源"),
    "约定": ("档案ID", "关联编码", "约定主题", "约定双方", "详细内容", "重要度", "状态", "信息来源"),
}


def _sheet_entries(snapshot):
    entries = []
    for sheet in snapshot.values():
        if not isinstance(sheet, dict):
            continue
        name = str(sheet.get("name") or "").removesuffix("表")
        columns = _TABLE_COLUMNS.get(name)
        content = sheet.get("content")
        if not columns or not isinstance(content, list) or not content or not isinstance(content[0], list):
            continue
        header = [str(key).strip() for key in content[0]]
        rows = []
        for row in content[1:]:
            if isinstance(row, list):
                cells = dict(zip(header, row))
                rows.append([str(cells.get(key) or "").strip() for key in columns])
        entries.append({"comment": "TavernDB-ACU-CustomExport-" + name + "-表格", "_cells": rows})
    return entries


def _configured_summary_for_chat(paths, chat_path, metadata_vars, chat_files):
    """配置兜底只给未绑定的存档，其他存档已认领的书不串用。"""
    path = paths.get("summary_worldbook")
    if not path or metadata_vars.get("summary_assistant_worldbook"):
        return None
    path = Path(path)
    for other in chat_files:
        if other == chat_path:
            continue
        try:
            with filesystem_path(other).open(encoding="utf-8-sig") as stream:
                header = json.loads(stream.readline())
        except (OSError, ValueError):
            continue
        meta = header.get("chat_metadata") if isinstance(header, dict) else None
        variables = meta.get("variables") if isinstance(meta, dict) else None
        if not isinstance(variables, dict):
            continue
        archive = variables.get("summary_assistant_archive")
        names = [variables.get("summary_assistant_worldbook"), *(archive if isinstance(archive, dict) else [])]
        if any(isinstance(n, str) and n.strip().casefold().removesuffix(".json") == path.stem.casefold() for n in names):
            return None
    return path


def _imported_sources(files, worlds_dir):
    if not isinstance(files, list):
        raise ValueError("请选择要导入的本地文件。")
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("filename"), str) or not isinstance(item.get("content"), str):
            raise ValueError("每个导入文件都需要文件名与正文。")
        filename = item["filename"]
        content = item["content"].lstrip("\ufeff")
        extension = Path(filename).suffix.lower()
        if extension == ".jsonl":
            metadata, snapshots = _read_chat_snapshots(StringIO(content))
            yield _extract_summary_worldbook(worlds_dir, metadata, None)
            for snapshot in snapshots:
                yield _parse_acu_entries(filename, _sheet_entries(snapshot))
        elif extension == ".json":
            try:
                payload = json.loads(content)
            except ValueError as exc:
                raise ValueError(f"《{filename}》的 JSON 格式有误。") from exc
            entries = _book_entries(payload)
            if entries:
                entries = [e for e in entries if not e.get("disable")]
                if any(str(e.get("comment") or "").startswith("TavernDB-ACU-") for e in entries):
                    yield _parse_acu_entries(filename, entries)
                else:
                    yield _parse_summary_book(filename, entries)
            elif isinstance(payload, dict):
                snapshot = payload.get("chatSheets", payload)
                if isinstance(snapshot, dict):
                    yield _parse_acu_entries(filename, _sheet_entries(snapshot))
        else:
            raise ValueError("请选择 .json 或 .jsonl 文件。")


def read_narrative_context(service, source: dict, hero_name="", *, enabled_sources=None, imported_files=None):
    if enabled_sources is None:
        normalized_sources = list(_SOURCE_KINDS)
    else:
        if not isinstance(enabled_sources, list):
            raise ValueError("可选叙事来源为总结世界书与数据库。")
        normalized_sources = []
        for item in enabled_sources:
            mapped = _SOURCE_ALIASES.get(item, item) if isinstance(item, str) else item
            if mapped not in _SOURCE_KINDS:
                raise ValueError("可选叙事来源为总结世界书与数据库。")
            if mapped not in normalized_sources:
                normalized_sources.append(mapped)
    enabled_sources = normalized_sources
    paths = _paths(service)
    worlds_dir = _worlds_dir(paths)
    groups = []
    chats_dir = paths.get("chats_dir")
    if chats_dir and source.get("chat_file"):
        files = list(asset_index.chat_files(chats_dir))
        path = _matching_chat(files, chats_dir, source)
        if path:
            with filesystem_path(path).open(encoding="utf-8-sig", errors="replace") as stream:
                metadata, snapshots = _read_chat_snapshots(stream)
            fallback = _configured_summary_for_chat(paths, path, metadata, files)
            groups.append(_extract_summary_worldbook(worlds_dir, metadata, fallback))
            for snapshot in snapshots:
                groups.append(_parse_acu_entries(path.name, _sheet_entries(snapshot)))
            groups.extend(_extract_acu_databases(paths, worlds_dir, hero_name or source.get("name", "")))
    groups.extend(_imported_sources(imported_files if imported_files is not None else [], worlds_dir))

    available = {kind: {"available": False, "count": 0} for kind in _SOURCE_KINDS}
    meta, chronicle, open_threads = [], [], []
    seen_ids, seen_text = set(), set()
    for sources, records, threads in groups:
        if not sources:
            continue
        kind = sources[0]["kind"]
        count = 0
        for rows, dest, content_key, id_key in ((records, chronicle, "summary", "code"),
                                               (threads, open_threads, "detail", "id")):
            for row in rows:
                category = (kind, row.get("kind", "chronicle"))
                identity = (*category, row[id_key])
                content = (*category, row[content_key])
                if (kind == "acu_db" and row[id_key] and identity in seen_ids) or content in seen_text:
                    continue
                seen_ids.add(identity)
                seen_text.add(content)
                count += 1
                if kind in enabled_sources:
                    dest.append(row)
        if count:
            available[kind]["count"] += count
            available[kind]["available"] = True
        if kind in enabled_sources:
            source_meta = dict(sources[0])
            duplicates = len(records) + len(threads) - count
            source_meta["count"] = count
            if duplicates:
                source_meta["detail"] += f" · 已合并 {duplicates} 条重复记录"
            meta.append(source_meta)
    open_threads.sort(key=lambda row: _IMPORTANCE_RANK.get(row.get("importance", "").casefold(), 3))
    return {"available_sources": available, "narrative_sources": meta,
            "narrative_chronicle": _sample_preserve_ends(chronicle, _MAX_CHRONICLE_ITEMS), "open_threads": open_threads}
