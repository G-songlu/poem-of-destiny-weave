"""Assemble installed and editable books, sample saves and prepare offline simulation input."""

from __future__ import annotations

import json
import re
from collections import deque
from functools import lru_cache

from src.core.live_tavern_history import _chat_name, _signature
from src.core.safety import filesystem_path, source_role
from src.core.worldbook_discovery import active_tavern_worldbooks, discover_worldbooks, worldbook_fields
from src.domain import asset_index
from src.domain.asset_index import WORLDBOOK_ROLES as _ROLES, iter_dossiers
from src.domain.dossier.dossier_worldbook import _dossier_entry
from src.domain.expansion.directives import parse_expansion_directives
from src.domain.expansion.draft_store import _read_draft, resolve_entries_for_compile
from src.domain.expansion.reference_books import _build_reference_index, _match_directive_target
from src.domain.knowledge_base import SOURCE_LABELS, _worldbook_rows
from src.domain.protagonist.exports import export_extended_protagonist
from src.domain.protagonist.store import list_protagonists, load_protagonist
from src.simulation.lorebook_simulator import simulate


def _integer(value, label, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"请核对{label}。")
    try:
        number = int(value)
    except ValueError:
        raise ValueError(f"请核对{label}。") from None
    if not minimum <= number <= maximum:
        raise ValueError(f"{label}可选 {minimum} 至 {maximum}。")
    return number


def _entries(book):
    if not isinstance(book, dict):
        raise ValueError("请选择含有 entries 的世界书 JSON。")
    if isinstance(book.get("data"), dict) and "character_book" in book["data"]:
        book = book["data"]["character_book"]
    rows = book.get("entries") if isinstance(book, dict) else None
    if isinstance(rows, dict):
        return list(rows.items())
    if isinstance(rows, (list, tuple)):
        return list(enumerate(rows))
    raise ValueError("世界书缺少条目列表 entries。")


def _source(source_id, name, kind, pairs, *, world="", filename=""):
    rows, ids = [], set()
    for key, raw in pairs:
        if not isinstance(raw, dict) or not isinstance(raw.get("content", ""), str):
            raise ValueError(f"《{name}》第 {key} 条的正文格式不正确。")
        fields = worldbook_fields(raw)
        for field in ("key", "keysecondary"):
            keys = fields.get(field)
            if keys is not None and (not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)):
                raise ValueError(f"《{name}》第 {key} 条的关键词须为文本列表。")
        uid = raw.get("uid", raw.get("id", key))
        identity = key if kind == "dossiers" else uid
        entry_id = f"{source_id}:{identity}"
        if entry_id in ids:
            raise ValueError(f"《{name}》存在重复的条目编号 {identity}。")
        ids.add(entry_id)
        title = str(raw.get("comment") or raw.get("name") or f"条目 {uid}")
        fields.pop("replacementBy", None)
        rows.append({**fields, "title": title, "comment": title, "id": entry_id, "uid": uid,
                     "world": world, "sourceId": source_id, "sourceName": name,
                     "content": raw.get("content", "")})
    return {"id": source_id, "name": name, "kind": kind, "world": world, "filename": filename, "rows": rows}


def _books(service, config, paths, selected=None, *, warnings=None):
    def wanted(key):
        return selected is None or key in selected

    def record_warning(source_id, name, exc):
        if warnings is not None:
            warnings.append({"sourceId": source_id, "name": name, "reason": str(exc)})

    roles = [resolved for role in _ROLES if wanted(resolved := source_role(role, paths))]
    discover = selected is None or any(key.startswith("book:") for key in selected)
    for book in asset_index.worldbooks(config, paths=paths, roles=roles, include_discovered=discover,
                                      find_discovered=discover_worldbooks):
        role, path = book.role, book.path
        if book.discovered:
            key = "book:" + path.name
            if wanted(key):
                try:
                    yield _source(key, path.stem, "discovered", enumerate(book.entries), world=path.stem, filename=path.name)
                except (OSError, ValueError, KeyError, RecursionError) as exc:
                    if selected is not None:
                        raise
                    record_warning(key, path.stem, exc)
        else:
            label = SOURCE_LABELS[role]
            name = label if path.stem == label else f"{label} · {path.stem}"
            try:
                yield _source(role, name, "installed", enumerate(_worldbook_rows(path)), world=path.stem, filename=path.name)
            except (OSError, ValueError, KeyError, RecursionError) as exc:
                if selected is not None:
                    raise
                record_warning(role, name, exc)

    if wanted("dossiers"):
        try:
            pairs = []
            for dossier in iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir):
                directions = {"main": dossier, **(dossier.get("branches") or {})}
                for branch, direction in directions.items():
                    entry = _dossier_entry(service, dossier, direction)
                    if entry:
                        pairs.append((f"{dossier['dossier_id']}:{branch}", entry))
            yield _source("dossiers", "编辑中角色与事件", "dossiers", pairs)
        except (OSError, ValueError, KeyError, RecursionError) as exc:
            if selected is not None:
                raise
            record_warning("dossiers", "编辑中角色与事件", exc)

    if selected is None or any(k.startswith("protagonist:") for k in selected):
        for item in list_protagonists(protagonists_dir=service.protagonists_dir):
            pid = item["protagonist_id"]
            record = load_protagonist(pid, protagonists_dir=service.protagonists_dir)
            bindings = record.get("save_bindings") or [{}]
            for binding in bindings:
                save_id = binding.get("save_id") or ""
                key = "protagonist:" + pid
                name = f"{record['name']} · 主控热世界书"
                if len(bindings) > 1:
                    key += ":" + save_id
                    name += " · " + (binding.get("chat_file") or save_id)
                if wanted(key):
                    try:
                        fmt = "active_save_worldbook" + (":" + save_id if save_id else "")
                        exported = export_extended_protagonist(service, record, fmt)
                        yield _source(key, name, "protagonist", _entries(exported["data"]))
                    except (OSError, ValueError, KeyError, RecursionError) as exc:
                        if selected is not None:
                            raise
                        record_warning(key, name, exc)

    folder = service.dossiers.dossiers_dir.parent.resolve() / "expansions"
    if folder.is_dir() and not folder.is_symlink() and (selected is None or any(k.startswith("expansion:") for k in selected)):
        for path in asset_index.expansion_files(folder):
            if path.is_symlink() or not re.fullmatch(r"[0-9a-f]{32}", path.stem):
                continue
            key = "expansion:" + path.stem
            if wanted(key):
                try:
                    resolved_entries, draft = resolve_entries_for_compile(
                        None, service, folder=folder, draft_id=path.stem
                    )
                    draft_name = (draft or {}).get("name") or path.stem
                    yield _source(key, draft_name + " · 扩展草案", "expansion", _entries({"entries": resolved_entries}))
                except (OSError, ValueError, KeyError, RecursionError) as exc:
                    if selected is not None:
                        raise
                    record_warning(key, path.stem, exc)


def _chat_files(paths):
    directory = paths.get("chats_dir")
    if not directory:
        return {}
    return {asset_index.chat_save_id(path, directory): path
            for path in asset_index.chat_files(directory)
            if _chat_name(path.name) and _signature(path.lstat()) is not None}


def _saves(service, paths):
    names = {key: p["name"] for p in list_protagonists(protagonists_dir=service.protagonists_dir)
             for key in p.get("save_ids", [])}
    result = [{"id": key, "name": (names[key] + " · " if key in names else "") + path.stem,
               "primary": path == paths.get("primary_chat")} for key, path in _chat_files(paths).items()]
    return sorted(result, key=lambda row: not row["primary"])


def _sample(paths, args):
    depth = _integer(args.get("depth", 6), "取样楼数", 1, 1000)
    path = _chat_files(paths).get(args.get("saveId"))
    if path is None:
        raise FileNotFoundError("找不到这份酒馆存档，请重新选择。")
    messages, metadata = deque(maxlen=depth), {}
    count = chat_length = 0
    # Keep just the selected tail. Swipe history, variable snapshots and hidden
    # alternatives in each JSONL record never enter the player's scan buffer.
    with filesystem_path(path).open("rb") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except (UnicodeError, ValueError):
                if not line.endswith(b"\n"):
                    break  # A live save can end in a partially written record.
                raise ValueError("存档中有无法读取的楼层。") from None
            if not isinstance(row, dict):
                continue
            if "chat_metadata" in row:
                metadata = row["chat_metadata"] or {}
            if not isinstance(row.get("mes"), str) or type(row.get("is_user")) is not bool:
                continue
            chat_length += 1
            if row.get("is_system"):
                continue
            count += 1
            messages.append({"floor": count, "text": row["mes"], "name": str(row.get("name") or ""),
                             "isUser": row["is_user"]})
    context = {"chatLength": chat_length, "timedWorldInfo": metadata.get("timedWorldInfo") or {},
               "chatWorld": metadata.get("world_info") or ""}
    return {"saveId": args["saveId"], "messages": list(messages),
            "text": "\n\n".join(m["text"] for m in messages), "sampleContext": context}


def _apply_replacements(books):
    rows = [row for book in books for row in book["rows"]]
    controls = [(row, parse_expansion_directives(row["title"])) for row in rows
                if not row.get("disable") and ("[!" in row["title"] or "[！" in row["title"])]
    if controls:
        # Drafts from different directions may deliberately retain the same Tavern UID.
        # The reference index can use their assembly IDs without changing original data.
        entries = {b["id"]: [{**r, "uid": r["id"]} for r in b["rows"]] for b in books}
        index = _build_reference_index(entries)
        targets = {r["id"]: r for r in rows}
        for control, directive in controls:
            for name in directive["disable_targets"]:
                hits, _ = _match_directive_target(name, index)
                for hit in hits:
                    target = targets.get(hit["uid"])
                    if target is not None and target is not control and target.get("sourceId") != control.get("sourceId"):
                        target["replacementBy"] = control["sourceName"] + " / " + control["title"]
    return rows


_EJS_CONSTANT_MODES = ("static_estimate", "raw", "exclude_budget")


def _safe_nonneg_int(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


@lru_cache(maxsize=4)
def _scan_defaults(settings_file, stamp):
    if not settings_file:
        return {}
    document = asset_index.read_json(settings_file)
    if not isinstance(document, dict):
        return {}
    from src.core.worldbook_discovery import world_info_settings
    settings = world_info_settings(document)
    keys = {"caseSensitive": "case_sensitive", "matchWholeWords": "match_whole_words",
            "includeNames": "include_names", "useGroupScoring": "use_group_scoring", "scanDepth": "depth"}
    defaults = {k: settings["world_info_" + v] for k, v in keys.items() if "world_info_" + v in settings}
    if "world_info_budget_cap" in settings:
        cap = _safe_nonneg_int(settings["world_info_budget_cap"])
        if cap is not None:
            defaults["tavernBudgetCap"] = cap
            defaults["budget"] = cap if cap > 0 else None
    if "world_info_recursive" in settings:
        defaults["recursive"] = bool(settings["world_info_recursive"])
    if "world_info_max_recursion_steps" in settings:
        steps = _safe_nonneg_int(settings["world_info_max_recursion_steps"])
        if steps is not None:
            defaults["tavernMaxRecursionSteps"] = steps
    if defaults.get("recursive") is False:
        defaults["recursionDepth"] = 0
    elif defaults.get("tavernMaxRecursionSteps"):
        defaults["recursionDepth"] = min(100, defaults["tavernMaxRecursionSteps"])
    elif "world_info_max_recursion_steps" in settings or "world_info_recursive" in settings:
        defaults["recursionDepth"] = 3
    defaults["fromTavernSettings"] = bool(settings)
    info = settings.get("world_info") or {}
    defaults.update(globalBooks=info.get("globalSelect") or [], strategy=settings.get("world_info_character_strategy", 1),
                    personaWorld=(document.get("power_user") or {}).get("persona_description_lorebook"))
    return defaults


def _sim_defaults(paths):
    settings = paths.get("settings_file") if isinstance(paths, dict) else None
    info = settings.stat() if settings and settings.is_file() else None
    stamp = (info.st_mtime_ns, info.st_size) if info else None
    raw = dict(_scan_defaults(settings if stamp is not None else None, stamp))
    scan_depth = _safe_nonneg_int(raw.get("scanDepth"))
    if scan_depth is None:
        scan_depth = 2
    scan_depth = min(1000, scan_depth)
    recursion_depth = _safe_nonneg_int(raw.get("recursionDepth"))
    if recursion_depth is None:
        recursion_depth = 3
    recursion_depth = min(100, recursion_depth)
    budget = raw.get("budget") if "budget" in raw else None
    public = {
        "scanDepth": scan_depth,
        "recursionDepth": recursion_depth,
        "budget": budget,
        "ejsConstantMode": "static_estimate",
        "fromTavernSettings": bool(raw.get("fromTavernSettings")),
        "recursive": raw.get("recursive", True),
        "tavernBudgetCap": raw.get("tavernBudgetCap"),
        "tavernMaxRecursionSteps": raw.get("tavernMaxRecursionSteps"),
    }
    return public, raw


def _public_defaults(paths):
    return _sim_defaults(paths)[0]


def _primary_chat_world(paths):
    chat = paths.get("primary_chat") if isinstance(paths, dict) else None
    if not chat:
        return ""
    try:
        fs = filesystem_path(chat)
        if not fs.is_file():
            return ""
        with fs.open("rb") as stream:
            for raw in stream:
                if not raw.strip():
                    continue
                row = json.loads(raw)
                if isinstance(row, dict):
                    meta = row.get("chat_metadata") or {}
                    world = meta.get("world_info") if isinstance(meta, dict) else ""
                    if isinstance(world, str) and world.strip():
                        return world.strip()
                break
    except (OSError, UnicodeError, ValueError):
        return ""
    return ""


def _tavern_mount_labels(config, paths):
    """只读汇总酒馆 settings.json 与主存档中真实启用的世界书及其大白话标注。"""
    state = active_tavern_worldbooks(config) if isinstance(config, dict) else {}
    labels_by_name = {}
    labels_by_stem = {}

    def mark(items, label):
        for item in items or ():
            if hasattr(item, "name"):
                fname, stem = item.name, item.stem
            elif isinstance(item, str) and item.strip():
                text = item.strip()
                fname = text if text.endswith(".json") else text + ".json"
                stem = text[:-5] if text.endswith(".json") else text
            else:
                continue
            labels_by_name.setdefault(fname.casefold(), label)
            labels_by_stem.setdefault(stem.casefold(), label)

    mark(state.get("char_main_books"), "角色卡主世界书")
    mark(state.get("char_extra_books"), "角色卡附加启用")
    mark(state.get("global_books"), "酒馆全局启用")
    _, raw_defaults = _sim_defaults(paths)
    if raw_defaults.get("personaWorld"):
        mark([raw_defaults["personaWorld"]], "当前人设启用")
    chat_world = _primary_chat_world(paths)
    if chat_world:
        mark([chat_world], "当前存档绑定")
    return labels_by_name, labels_by_stem


def _source_catalog(service, config, paths, *, warnings=None):
    """构建世界书来源清单与默认勾选列表（自动涵盖酒馆真实启用书与全部已装配现装书）。"""
    from src.simulation.lorebook_simulator import count_tokens

    labels_by_name, labels_by_stem = _tavern_mount_labels(config, paths)
    sources = []
    for book in _books(service, config, paths, warnings=warnings):
        rows = book["rows"]
        fname = (book.get("filename") or "").casefold()
        world = (book.get("world") or "").casefold()
        mount_label = labels_by_name.get(fname) or labels_by_stem.get(world) or ""
        tavern_enabled = bool(mount_label)
        if not mount_label and book["kind"] == "installed":
            mount_label = "已装配世界书"
        sources.append({
            "id": book["id"],
            "name": book["name"],
            "kind": book["kind"],
            "count": len(rows),
            "constantCount": sum(bool(r.get("constant") and not r.get("disable")) for r in rows),
            "tokens": sum(count_tokens(r["content"]) for r in rows),
            "tavernEnabled": tavern_enabled,
            "tavernMountLabel": mount_label,
        })
    # 同组内将酒馆已启用的书排在前面，方便辨认
    kind_order = {"installed": 0, "discovered": 1, "dossiers": 2, "protagonist": 3, "expansion": 4}
    sources.sort(key=lambda s: (kind_order.get(s["kind"], 9), not s["tavernEnabled"] if s["kind"] == "discovered" else False))
    default_selected_ids = [
        s["id"] for s in sources if s["tavernEnabled"] or s["kind"] == "installed"
    ]
    if not default_selected_ids and sources:
        default_selected_ids = [sources[0]["id"]]
    return sources, default_selected_ids


def _run(service, config, paths, args):
    selected = args.get("sourceIds")
    if selected is not None and (not isinstance(selected, list) or not all(isinstance(k, str) for k in selected)):
        raise ValueError("请从来源清单中选择世界书。")
    books = list(_books(service, config, paths, None if selected is None else set(selected)))
    if selected and set(selected).difference(book["id"] for book in books):
        raise ValueError("所选世界书已变更，请刷新来源后再试。")
    custom = args.get("customBooks", [])
    if not isinstance(custom, list):
        raise ValueError("请选择要临时加入的世界书。")
    for i, item in enumerate(custom):
        if not isinstance(item, dict):
            raise ValueError("请核对临时世界书的 JSON 格式。")
        name = str(item.get("name") or f"临时世界书 {i + 1}")
        books.append(_source(f"custom:{i}", name, "custom", _entries(item.get("book"))))
    messages = args.get("messages", [])
    if not isinstance(messages, list):
        raise ValueError("请按楼层提供对话。")
    messages = [{"floor": i, "text": m} if isinstance(m, str) else m for i, m in enumerate(messages, 1)]
    if not all(isinstance(m, dict) and isinstance(m.get("text"), str) for m in messages):
        raise ValueError("每层对话都需要一段正文。")
    if not all(type(m.get("floor", 1)) in (int, str) for m in messages):
        raise ValueError("楼号须为数字或文字。")
    defaults, raw_defaults = _sim_defaults(paths)
    options = dict(raw_defaults)
    raw_scan = args.get("scanDepth")
    options["scanDepth"] = _integer(defaults["scanDepth"] if raw_scan is None else raw_scan, "扫描楼数", 0, 1000)
    raw_rec = args.get("recursionDepth")
    options["recursionDepth"] = _integer(defaults["recursionDepth"] if raw_rec is None else raw_rec, "递归步数", 0, 100)
    limit = args["budget"] if "budget" in args else defaults["budget"]
    if limit == "":
        limit = None
    options["budget"] = None if limit is None else _integer(limit, "Token 预算", 0, 2**31 - 1)
    ejs_mode = args.get("ejsConstantMode")
    if ejs_mode is None or ejs_mode == "":
        ejs_mode = defaults["ejsConstantMode"]
    if ejs_mode not in _EJS_CONSTANT_MODES:
        raise ValueError("请核对 EJS 常驻条口径设置。")
    options["ejsConstantMode"] = ejs_mode
    options["seed"] = _integer(args.get("seed", 0), "抽签种子", 0, 2**53 - 1)
    context = args.get("sampleContext") or {}
    if not isinstance(context, dict):
        raise ValueError("存档取样信息格式不正确。")
    if "chatLength" in context:
        options["chatLength"] = _integer(context["chatLength"], "存档楼数", 0, 2**31 - 1)
    if "timedWorldInfo" in context:
        history = context["timedWorldInfo"]
        if not isinstance(history, dict) or any(
            not isinstance(intervals, dict) or not all(isinstance(r, dict) for r in intervals.values())
            for intervals in (history.get("sticky", {}), history.get("cooldown", {}))
        ):
            raise ValueError("存档中的持续与冷却记录格式不正确。")
        options["timedWorldInfo"] = history
    global_books = set(options.get("globalBooks", []))
    for row in (r for book in books for r in book["rows"]):
        world = row["world"]
        rank = 0
        if world and world not in global_books and world == context.get("chatWorld"):
            rank = -2
        elif world and world not in global_books and world == options.get("personaWorld"):
            rank = -1
        elif options.get("strategy") in (1, 2):
            # Books manually attached for the simulation join the character collection.
            rank = int((world in global_books) == (options["strategy"] == 1))
        row["sourceRank"] = rank
    return simulate(_apply_replacements(books), messages, options)


def _diagnoses(result):
    return {row["id"]: {k: v for k, v in row.items() if k != "content"}
            for group in ("droppedByBudget", "inactiveSample", "activated") for row in result[group]}
