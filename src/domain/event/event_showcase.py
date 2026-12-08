"""Index local directions and the events actually installed in the current books."""

from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import re
import threading

from src.domain.entry_reader import event_reading_sections
from src.domain.event.event_builder import extract_event_graph
from src.domain.dossier.dossier_store import iter_dossiers
from src.domain.dossier.dossier_workflow import _catalog_kind, view_url
from src.domain.dossier.dossier_worldbook import compare_entry, current_source_books
from src.domain.knowledge_base import SOURCE_LABELS, classify_role_tagged_entry, pinyin_initial, worldbook_entry
from src.core.safety import entry_name, get_source_paths, load_config, sha256_text
from src.core.worldbook_discovery import _entries, attached_content_paths
from src.protocol.workshop_identity import _markers

_DEFAULT_EXTRACT_EVENT_GRAPH = extract_event_graph
_GRAPH_CACHE_LOCK = threading.Lock()
_GRAPH_CACHE: dict[tuple, dict] = {}
_GRAPH_CACHE_MAX = 256


def _safe_uid(raw_uid, ref_id: str = "") -> int:
    try:
        return int(raw_uid)
    except (TypeError, ValueError):
        if isinstance(ref_id, str) and ":uid:" in ref_id:
            tail = ref_id.rsplit(":uid:", 1)[-1]
            if tail.isdigit():
                return int(tail)
        return 0


def _is_meaningful_event_graph(graph) -> bool:
    if not isinstance(graph, dict):
        return False
    nodes = graph.get("nodes")
    if not isinstance(nodes, list) or len(nodes) < 2:
        return False
    edges = graph.get("edges")
    has_edges = isinstance(edges, list) and len(edges) >= 1
    has_story_node = any(isinstance(node, dict) and not node.get("readonly") for node in nodes)
    return has_edges or has_story_node


def _graph_cache_key(uid: int, comment: str, keys: list[str], content: str) -> tuple:
    payload_hash = sha256_text(f"{comment}\0{json.dumps(keys, ensure_ascii=False)}\0{content}")
    return (uid, payload_hash)


def _extract_cached_event_graph(uid: int, comment: str, keys: list[str], content: str) -> dict:
    """Extract an event graph with content-hash memoization so updated books never serve stale data."""
    use_cache = extract_event_graph is _DEFAULT_EXTRACT_EVENT_GRAPH
    key = _graph_cache_key(uid, comment, keys, content) if use_cache else None
    if use_cache:
        with _GRAPH_CACHE_LOCK:
            cached = _GRAPH_CACHE.get(key)
            if cached is not None:
                return cached
    graph = extract_event_graph(uid, comment, keys, content)
    if use_cache and isinstance(graph, dict):
        with _GRAPH_CACHE_LOCK:
            if len(_GRAPH_CACHE) >= _GRAPH_CACHE_MAX and key not in _GRAPH_CACHE:
                _GRAPH_CACHE.pop(next(iter(_GRAPH_CACHE)))
            _GRAPH_CACHE[key] = graph
    return graph


def _extract_graphs_batch(specs: list[tuple[int, str, list[str], str]]) -> list[dict]:
    """Batch-warm uncached installed events concurrently while keeping cache hits sub-millisecond."""
    use_cache = extract_event_graph is _DEFAULT_EXTRACT_EVENT_GRAPH
    results: list[dict | None] = [None] * len(specs)
    misses: list[tuple[int, tuple | None, tuple[int, str, list[str], str]]] = []
    for idx, spec in enumerate(specs):
        uid, comment, keys, content = spec
        if use_cache:
            key = _graph_cache_key(uid, comment, keys, content)
            with _GRAPH_CACHE_LOCK:
                cached = _GRAPH_CACHE.get(key)
            if cached is not None:
                results[idx] = cached
                continue
            misses.append((idx, key, spec))
        else:
            misses.append((idx, None, spec))

    if len(misses) == 1:
        idx, key, spec = misses[0]
        graph = extract_event_graph(*spec)
        results[idx] = graph
        if use_cache and key is not None and isinstance(graph, dict):
            with _GRAPH_CACHE_LOCK:
                if len(_GRAPH_CACHE) >= _GRAPH_CACHE_MAX and key not in _GRAPH_CACHE:
                    _GRAPH_CACHE.pop(next(iter(_GRAPH_CACHE)))
                _GRAPH_CACHE[key] = graph
    elif len(misses) > 1:
        workers = min(6, len(misses))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            extracted = list(pool.map(lambda item: extract_event_graph(*item[2]), misses))
        for (idx, key, _spec), graph in zip(misses, extracted):
            results[idx] = graph
            if use_cache and key is not None and isinstance(graph, dict):
                with _GRAPH_CACHE_LOCK:
                    if len(_GRAPH_CACHE) >= _GRAPH_CACHE_MAX and key not in _GRAPH_CACHE:
                        _GRAPH_CACHE.pop(next(iter(_GRAPH_CACHE)))
                    _GRAPH_CACHE[key] = graph

    return [g if isinstance(g, dict) else {} for g in results]


def installed_event_graph(ref_id: str, *, source_dlc=None) -> dict | None:
    """On-demand read-only topology extraction for an installed worldbook event entry."""
    if not isinstance(ref_id, str) or not ref_id.strip():
        raise ValueError("请提供事件来源标识。")
    ref_id = ref_id.strip()
    if ":uid:" not in ref_id:
        raise ValueError("请使用合法的世界书事件来源标识。")
    role = ref_id.partition(":")[0]
    if role not in SOURCE_LABELS or role == "primary_chat":
        raise ValueError("请使用合法的世界书事件来源标识。")

    source_paths = None
    if source_dlc is not None and ref_id.startswith("primary_dlc:uid:"):
        source_paths = {**get_source_paths(load_config()), "primary_dlc": Path(source_dlc)}

    _role, _filename, _rows, entry = worldbook_entry(ref_id, source_paths=source_paths)
    uid = _safe_uid(entry.get("uid"), ref_id)
    raw_comment = str(entry.get("comment") or entry.get("name") or f"条目 #{uid}")
    keys = _terms([*(entry.get("key") or []), *(entry.get("keysecondary") or [])])
    content = str(entry.get("content") or "")
    graph = _extract_cached_event_graph(uid, raw_comment, keys, content)
    if not _is_meaningful_event_graph(graph):
        return None
    return copy.deepcopy(graph)


def _terms(value):
    if isinstance(value, str):
        value = re.split(r"[、,，;；|\n]", value)
    return list(dict.fromkeys(x.strip() for x in value or () if isinstance(x, str) and x.strip()))


_PLACE = re.compile(r"(?:港口?|市集|集市|营地|王庭|王国|城门|公会|酒馆|学院|领地|寺院|广场|森林|山脉|堡|镇|河|湾|城|岛|村|谷|街|殿|站)$")
_EVENT = re.compile(r"\[(?:事件|事件链)\]|\[扩展\].*事件(?:入口)?$")
_EXPLICIT_EVENT_TITLE = re.compile(r"\[(?:事件|事件链)\]")
_EVENT_BODY = re.compile(r"<event\b|<checkPoint\b|stat_data\.事件|事件信号|事件\.信号", re.I)
_CHARACTER_TITLE = re.compile(r"_info\b|[\[【]角色[\]】]", re.I)
_CHARACTER_BODY = re.compile(r"<[\w-]+_info\s*>|</?char_info\b|^\s*life_tier\s*[:：]", re.I | re.M)
_EVENT_TAGS = re.compile(r"^(?:\[(?:WS|DLC|扩展|事件链?)\])+")
_GROUP_PREFIX = re.compile(r"^(魔王[.·・]?阿尔娜|[^\s\[\]【】《》()（），,：:·・—–-]{1,24}扩展)(?=$|[\s：:·・—–-])")
_PROJECT_EDITION = re.compile(r"(?:[（(](?:\d{1,2}[/.-]\d{1,2}|EJS\s*版|v?\d+(?:\.\d+)+)[）)])+$", re.I)


def _project_name(value):
    if not isinstance(value, str):
        return ""
    name = _EVENT_TAGS.sub("", value.strip())
    name = re.sub(r"^[（(](?:\d|[vV]\d|[大小]更|更新)[^）)]*[）)]\s*", "", name)
    name = _PROJECT_EDITION.sub("", name).strip().strip("《》【】")
    if re.fullmatch(r"魔王[.·・]?阿尔娜", name):
        return "魔王阿尔娜"
    if name == "学院内容扩展":
        return "学院扩展"
    return "" if name in {"DLC", "WS", "扩展", "事件", "事件链"} else name


def _dlc_facet(title, entry, content, default):
    extra = entry.get("extra")
    extras = extra if isinstance(extra, dict) else {}
    project_fields = [entry.get("cw_project_name_display"), extras.get("cw_project_name_display"),
                      *[marker.get("cw_project_name_display") for marker in _markers(content)]]
    group = next((name for value in project_fields if (name := _project_name(value))), "")
    if not group:
        trimmed = _EVENT_TAGS.sub("", title)
        tags = re.findall(r"\[([^\]\n]+)\]|【([^】\n]+)】", trimmed)
        brackets = [left or right for left, right in tags if not left.startswith(("<", "!", ">"))]
        notes = re.findall(r"[（(]([^()（）]+)[）)]", trimmed)
        for value in (*brackets, *(part for note in notes for part in re.split(r"[，,、]", note)), trimmed):
            if prefix := _GROUP_PREFIX.match(value.strip()):
                group = _project_name(prefix[1])
                break
        group = group or next((_project_name(label) for label in brackets if _project_name(label)), default)
    return {"dlcGroup": group, "dlcInitial": pinyin_initial(group)}


def _facets(keywords, title, content, names, locations=(), characters=()):
    places = [*locations, *(k for k in keywords if _PLACE.search(k) and len(k) <= 24)]
    # Read literal location tests from the installed trigger without evaluating EJS.
    places.extend(re.findall(r"""(?:location|_loc)\.includes\(\s*['"]([\w·]{2,24})['"]\s*\)""", content))
    for test in re.findall(r"/([\w·|]{2,96})/\.test\(\s*(?:location|_loc)\s*\)", content):
        places.extend(k for k in test.split("|") if "|" not in test or (len(k) > 1 and _PLACE.search(k)))
    actors = [*characters, *(k for k in keywords if k in names)]
    actors.extend(name for name in sorted(names) if len(name) >= 2 and name in title)
    actors.extend(re.findall(r"stat_data\.关系列表\.([\w·]{1,32})\.", content))
    return {"locations": _terms(places), "characters": _terms(actors), "keywords": keywords, "initial": pinyin_initial(title)}


def _installed_events(source_dlc, port):
    config = load_config()
    paths = get_source_paths(config)
    books = ([("primary_dlc", source_dlc)] if source_dlc else [
        (role, path) for role in ("primary_dlc", "official_worldbook")
        for path in current_source_books(role, None, config, None)])
    if not source_dlc:
        books.extend(("bound_worldbook", path) for path in attached_content_paths(config))
    official_only = not any(role == "primary_dlc" and path.is_file() for role, path in books)
    sources, names = [], set()
    for role, path in books:
        if not path.is_file():
            continue
        for entry in _entries(path):
            if entry.get("disable") and not (role == "official_worldbook" and official_only):
                continue
            title = entry.get("comment") or entry.get("name") or ""
            content = entry.get("content") or ""
            role_reclassified_event = False
            if "[角色]" in title:
                role_kind = classify_role_tagged_entry(title, content)
                if role_kind == "character":
                    name = re.split(r"[（(]", entry_name(title))[0].strip()
                    if name:
                        names.update((name, name.split("·")[0]))
                elif role_kind == "event":
                    role_reclassified_event = True
            explicit_event_with_body = (
                bool(_EXPLICIT_EVENT_TITLE.search(title))
                and not _CHARACTER_TITLE.search(title)
                and bool(_EVENT_BODY.search(content))
            )
            if role_reclassified_event or (
                _EVENT.search(title)
                and not title.startswith("[本体]")
                and not _CHARACTER_TITLE.search(title)
                and (explicit_event_with_body or not _CHARACTER_BODY.search(content))
            ):
                sources.append((role, path, entry, title, role_reclassified_event))
    events = []
    prepared = []
    graph_specs = []
    for role, path, entry, title, role_reclassified_event in sources:
        prefix = role if source_dlc or path == paths.get(role) else f"{role}:file:{path.name}"
        ref = f"{prefix}:uid:{entry['uid']}"
        content = str(entry.get("content") or "")
        raw_comment = str(entry.get("comment") or entry.get("name") or title or "")
        cleaned_title = re.sub(r"[\[【]角色[\]】]", "", title) if role_reclassified_event else title
        dlc = _dlc_facet(cleaned_title, entry, content, "官方世界书" if role == "official_worldbook" else path.stem)
        stripped = _EVENT_TAGS.sub("", cleaned_title)
        if role_reclassified_event:
            m_group = re.match(r"^\[([^\]]+)\]", stripped)
            if m_group:
                tag_group = _project_name(m_group.group(1))
                if tag_group:
                    dlc = {"dlcGroup": tag_group, "dlcInitial": pinyin_initial(tag_group)}
        display_title = re.sub(r"^\[([^\]]+)\]", r"\1 · ", stripped).strip() or entry_name(entry["comment"])
        keys = _terms([*(entry.get("key") or []), *(entry.get("keysecondary") or [])])
        facets = _facets(keys, display_title, content, names)
        uid = _safe_uid(entry.get("uid"), ref)
        graph_specs.append((uid, raw_comment, keys, content))
        prepared.append((path, entry, ref, display_title, content, keys, facets, dlc))

    graphs = _extract_graphs_batch(graph_specs)
    for (path, entry, ref, display_title, content, keys, facets, dlc), graph in zip(prepared, graphs):
        has_graph = _is_meaningful_event_graph(graph)
        node_count = len(graph.get("nodes") or []) if has_graph else 0
        edge_count = len(graph.get("edges") or []) if has_graph else 0
        events.append({"kind": "tavern", "originKind": "dlc", "sourceRef": ref, "id": ref, "title": display_title,
                       "sourceLabel": path.stem, "status": "原书未启用" if entry.get("disable") else "酒馆现装",
                       "enabled": not entry.get("disable", False), "summary": "、".join(keys[:6]),
                       "updatedAt": None, "hasGraph": has_graph, "nodeCount": node_count, "edgeCount": edge_count,
                       "readingSections": event_reading_sections(content),
                       "url": view_url(port=port, view="events", sourceRef=ref), **facets, **dlc})
    return events, names


def _event_graph(direction):
    value = direction.get("event_graph")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = None
    return value if isinstance(value, dict) else {}


def _iter_leaf_gate_conditions(items, depth: int = 0):
    if depth > 16 or not items:
        return
    if isinstance(items, dict):
        if "not" in items:
            yield from _iter_leaf_gate_conditions(items.get("not"), depth + 1)
        elif isinstance(items.get("conditions"), list):
            yield from _iter_leaf_gate_conditions(items.get("conditions"), depth + 1)
        else:
            yield items
    elif isinstance(items, list):
        for item in items:
            yield from _iter_leaf_gate_conditions(item, depth + 1)


def event_catalog(dossiers_dir, *, port, source_dlc=None):
    events = []
    installed, names = _installed_events(source_dlc, port)
    linked_by_ref: dict[str, dict] = {}
    for dossier in iter_dossiers(dossiers_dir=dossiers_dir):
        directions = [("main", dossier), *(dossier.get("branches") or {}).items()]
        for branch_id, direction in directions:
            if _catalog_kind(direction) != "event":
                continue
            graph = _event_graph(direction)
            branch = direction.get("branch_name") if branch_id != "main" else None
            story = graph.get("story_meta")
            story = story if isinstance(story, dict) else {}
            summary = story.get("entry_scene") or graph.get("tone") or direction.get("tagline") or dossier.get("tagline") or ""
            summary = " ".join(summary.split()) if isinstance(summary, str) else ""
            nodes = graph.get("nodes")
            nodes = nodes if isinstance(nodes, list) else []
            edges = graph.get("edges")
            edges = edges if isinstance(edges, list) else []
            branch_count = sum(edge.get("kind") in {"branch", "parallel_fork"} for edge in edges if isinstance(edge, dict))
            title = graph.get("title") or dossier.get("name") or "未命名事件"
            fields = direction.get("worldbook_fields") or {}
            gate = graph.get("lazy_gate") or {}
            conditions = list(_iter_leaf_gate_conditions(gate.get("conditions"))) if isinstance(gate, dict) else []
            keys = _terms([*_terms(fields.get("key")), *_terms(graph.get("keys")), *_terms(graph.get("trigger_keyword")),
                           *(x.get("value") for x in conditions if x.get("kind") == "keyword")])
            locations = _terms(graph.get("trigger_location") or story.get("location"))
            locations.extend(x.get("value") for x in conditions if x.get("kind") == "location")
            actors = [item.get("name") for item in story.get("actors") or [] if isinstance(item, dict)]
            actors.extend(x.get("value") for x in conditions if x.get("kind") == "npc_present")
            facets = _facets(keys, title, "", names, locations, actors)
            dlc = _dlc_facet(title, fields, "", "自建事件")
            preflight = direction.get("latest_preflight")
            binding_ref = str((direction.get("tavern_binding") or {}).get("ref") or "").strip()
            origin_ref = str(dossier.get("origin_source_ref") or "").strip()
            for candidate_ref in (binding_ref, origin_ref):
                if candidate_ref and candidate_ref not in linked_by_ref:
                    linked_by_ref[candidate_ref] = {
                        "dossierId": dossier["dossier_id"],
                        "branchId": branch_id,
                        "name": title,
                        "hasEvolutionTree": True,
                    }
            event_row = {"kind": "dossier", "originKind": "local", **facets, **dlc, "sourceLabel": "我的原创",
                         "id": dossier["dossier_id"], "branch": branch, "branchId": branch_id, "title": title,
                         "summary": summary[:120] + ("…" if len(summary) > 120 else ""),
                         "updatedAt": direction.get("updated_at") or dossier.get("updated_at"),
                         "nodeCount": len(nodes), "branchCount": branch_count,
                         "status": compare_entry(dossier, direction, source_dlc)["label"],
                         "hasGraph": bool(graph), "url": view_url(dossier["dossier_id"], port=port, branch=branch_id,
                                                                   view="graph" if graph else "manuscript")}
            if isinstance(preflight, dict):
                event_row["preflight"] = preflight
            events.append(event_row)
    if linked_by_ref:
        for row in installed:
            ref = str(row.get("sourceRef") or "").strip()
            if ref and ref in linked_by_ref:
                row["linkedDossier"] = linked_by_ref[ref]
                row["hasEvolution"] = True
    return {"events": sorted(events, key=lambda row: str(row["updatedAt"] or ""), reverse=True) + installed}
