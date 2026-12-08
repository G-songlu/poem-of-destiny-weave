"""Read-only narrative playtests, entity references and expansion compatibility."""

import ast
from datetime import datetime, timezone
import json
import operator
import re
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from time import perf_counter

from src.domain.expansion import engine as _pack_engine
from src.protocol import entry_audits as _mvu_guard
from src.protocol.guardrail_sources import guardrail_source_paths
from src.domain.character.character_relations import _catalog_rows, _declared_aliases, _literal_lines
from src.domain.asset_index import chat_files, chat_save_id, expansion_files, iter_dossiers, neighboring_worldbooks
from src.domain.dossier.dossier_store import load_dossier
from src.domain.dossier.dossier_workflow import _catalog_kind
from src.domain.dossier.dossier_worldbook import current_source_books
from src.domain.entry_reader import _event_literals, event_reading_sections
from src.domain.event.event_builder import _guess_block_title
from src.domain.event.event_showcase import _event_graph, _terms, event_catalog
from src.domain.expansion.directives import _CATEGORY_TAGS, _GENERIC_KEYWORDS
from src.domain.expansion.reference_books import _extract_entry_descriptor
from src.domain.knowledge_base import _indexed_character_book, _worldbook_rows, classify_role_tagged_entry, worldbook_entry
from src.protocol.mvu_references import _extract_balanced_json_patches
from src.domain.protagonist.tavern_saves import _read_latest_stat_data, discover_tavern_save_protagonists
from src.core.scanner import parse_life_tier
from src.domain.protagonist.store import list_protagonists, load_protagonist
from src.core.safety import PROJECT_ROOT, filesystem_path, get_source_paths
from src.domain.expansion.draft_store import _list_drafts, _read_draft, resolve_entries_for_compile
from src.domain.asset_index import service_source_paths as _source_paths
from src.protocol.workshop_identity import _markers


@dataclass
class _LoreEntity:
    id: str
    name: str
    kind: str
    source: str
    text: str = ""
    aliases: set = field(default_factory=set)
    primary: list = field(default_factory=list)
    secondary: list = field(default_factory=list)
    triggerable: bool = False
    book: str = ""
    references: list = field(default_factory=list)  # (id/name, evidence, kind of reference)
    referenced_names: dict = field(default_factory=dict)
    old_names: set = field(default_factory=set)
    emits: set = field(default_factory=set)
    waits: set = field(default_factory=set)
    selective: bool = True
    selective_logic: int = 0
    expansion_name: str = ""
    readonly_baseline: bool = False
    dossier_id: str = ""
    bound_refs: set = field(default_factory=set)
    bound_file_uids: set = field(default_factory=set)
    source_file: str = ""
    uid: str = ""
    has_workshop_project: bool = False


_EJS_BLOCK_SCAN_RE = re.compile(r"<%[\s\S]*?%>")
_LOCAL_STR_CONST_RE = re.compile(
    r"""\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:(['"])([^'"\\\r\n]+)\2|`([^`\\$\r\n]+)`)"""
)
_PATCH_VALUE_EJS_VAR_RE = re.compile(
    r"""["']value["']\s*:\s*(?:["']\s*<%[=-]\s*([A-Za-z_$][\w$]*)\s*%>\s*["']|<%-\s*JSON\.stringify\(\s*([A-Za-z_$][\w$]*)\s*\)\s*%>)"""
)
_SIGNAL_WRITE_CALL_RE = re.compile(
    r"""\b(?:writeVar|setMessageVar|setvar)\(\s*(?:(['"])stat_data\.事件\.信号\1|([A-Za-z_$][\w$]*))\s*,\s*([^;\r\n)]+)"""
)
_ASCII_WORD_CHAR_RE = re.compile(r"[A-Za-z0-9_]")


def _extract_local_string_consts(body):
    """静态提取条目 EJS 代码块内的局部字符串字面量常量表（绝不执行 JS）。"""
    consts = {}
    if "<%" not in body:
        return consts
    for block in _EJS_BLOCK_SCAN_RE.finditer(body):
        for match in _LOCAL_STR_CONST_RE.finditer(block.group(0)):
            val = match[3] if match[3] is not None else match[4]
            if val:
                consts[match[1]] = val
    return consts


def _extract_signal_list_vars(body, local_consts):
    """静态找出绑定到 stat_data.事件.信号 的局部变量名。"""
    signal_lists = set(re.findall(
        r"""\b(?:const|let|var)\s+([\w$]+)\s*=\s*(?:getMessageVar|readVar|getvar|getVar)\(\s*['"]stat_data\.事件\.信号['"]""",
        body,
    ))
    path_vars = {name for name, val in local_consts.items() if val == "stat_data.事件.信号"}
    for path_var in path_vars:
        signal_lists.update(re.findall(
            rf"""\b(?:const|let|var)\s+([\w$]+)\s*=\s*(?:getMessageVar|readVar|getvar|getVar)\(\s*{re.escape(path_var)}\b""",
            body,
        ))
    return signal_lists, path_vars


_LORE_PLACE = re.compile(r"(?:城市|地区|王庭|王国|帝国|公国|群岛|领地|学院|山脉|森林|修道院|海峡|营地|广场|港|城|堡|镇|村|岛|谷|省|湾|河|街|殿|站)$")
_LORE_ORG_OR_PLACE = re.compile(
    r"(?:大学|学院|教会|公会|行会|协会|商会|议会|据点|树海|王庭|神殿|修道院|学派|宿舍|食堂|餐厅|书店|剧院|市集|广场|图书馆|教室|冰原|平原|山谷|河谷|海岸|港口|都市|王国|帝国|领地|地区)$"
)
_LORE_NOISE = _GENERIC_KEYWORDS | {"角色扮演", "入口", "本体", "启用替换", "已完成", "主角", "无名", "无", "暂无", "未知",
                                  "自然", "星辰", "希望", "混沌", "光明", "黑暗", "生命", "死亡", "时间", "空间", "命运"}


def _lore_words(value):
    return [s for s in _terms(value) if 1 < len(s) <= 80 and s not in _LORE_NOISE]


def _lore_text(value):
    """Read only fields selected by the caller, with one passage per line."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        value = [v for k, v in value.items() if k not in {
            "portrait", "portrait_url", "id", "source_ref", "updated_at", "signal_emit", "signal_wait",
            "emits", "waits", "from", "to", "key", "keysecondary", "keywords", "aliases"}]
    if isinstance(value, (tuple, list)):
        return "\n".join(filter(None, map(_lore_text, value)))
    return ""


def _lore_group(raw, parsed, book):
    extra = raw.get("extra") or {}
    if not isinstance(extra, dict):
        extra = {}
    for obj in (raw, extra, *_markers(raw.get("content") or "")):
        if project := obj.get("cw_project_id"):
            return f"{book}/{project}", True
    if parsed["category"] == "扩展" and parsed["expansion_name"]:
        return f"{book}/{parsed['expansion_name']}", True
    return book, False


def _safe_selective_logic(value):
    try:
        return int(value) if value is not None and not isinstance(value, bool) else 0
    except (TypeError, ValueError):
        return 0


def _entity_name_tokens(row):
    tokens = set()
    for raw in (row.name, *row.aliases):
        clean = str(raw or "").strip()
        if len(clean) >= 2:
            tokens.add(clean.casefold())
        for part in re.split(r"[·・－\-\s/（）()【】]+", clean):
            piece = part.strip()
            if len(piece) >= 2:
                tokens.add(piece.casefold())
    return tokens


def _solo_effective_triggers(row):
    """提取在酒馆里仅提及该词即可直接激活本条目的有效主触发词（兼顾 selective / selectiveLogic / 次词）。"""
    if not row.triggerable:
        return []
    secs = [s.strip().casefold() for s in row.secondary if isinstance(s, str) and s.strip()]
    guarded = bool(row.selective and secs)
    logic = row.selective_logic
    out, seen = [], set()
    for raw in row.primary:
        clean = str(raw or "").strip()
        if len(clean) < 2 or len(clean) > 80:
            continue
        if clean in _LORE_NOISE or clean in _GENERIC_KEYWORDS:
            continue
        if len(clean) >= 3 and clean.startswith("/") and "/" in clean[1:]:
            continue
        cf = clean.casefold()
        if cf in seen:
            continue
        if not guarded:
            solo = True
        elif logic == 0:
            solo = any(s in cf for s in secs)
        elif logic == 3:
            solo = all(s in cf for s in secs)
        elif logic == 1:
            solo = not all(s in cf for s in secs)
        elif logic == 2:
            solo = not any(s in cf for s in secs)
        else:
            solo = any(s in cf for s in secs)
        if solo:
            seen.add(cf)
            out.append((cf, clean))
    return out


def _same_logical_entity(a, b, names_by_ref, replacement_pairs):
    if a.id == b.id:
        return True
    if a.dossier_id and a.dossier_id == b.dossier_id:
        return True
    if (a.id, b.id) in replacement_pairs or (b.id, a.id) in replacement_pairs:
        return True
    for ref in a.bound_refs:
        if ref == b.id or names_by_ref.get(ref) == b.id:
            return True
    for ref in b.bound_refs:
        if ref == a.id or names_by_ref.get(ref) == a.id:
            return True
    if b.source_file and b.uid and (b.source_file, b.uid) in a.bound_file_uids:
        return True
    if a.source_file and a.uid and (a.source_file, a.uid) in b.bound_file_uids:
        return True
    return False


def _lore_entry(ref, raw, book, character=None, draft=False, *, source_file="", uid=""):
    title, body = str(raw.get("comment") or ""), str(raw.get("content") or "")
    desc = _extract_entry_descriptor(raw, book)
    parsed, name = desc["parsed"], desc["base_title"]
    if not name:
        name = title
    primary, secondary = _terms(raw.get("key")), _terms(raw.get("keysecondary"))
    prose = "\n".join(line for _, line in _literal_lines(body))
    kind, aliases = "条目", set()
    if character and character.aliases:
        kind, name = "角色", character.name
        aliases.update(character.aliases)
    elif parsed["category"] in {"角色", "事件", "事件链"}:
        kind = "事件" if parsed["category"] != "角色" or classify_role_tagged_entry(title, body) == "event" else "角色"
        if kind == "角色" and classify_role_tagged_entry(title, body) != "character":
            kind = "条目"
        if kind == "事件" and parsed["expansion_name"]:
            name = f"{parsed['expansion_name']} · {name}"
    elif _LORE_PLACE.search(name) or (
        {"城市", "地块", "地点", "城镇"}.intersection(parsed["all_brackets"]) and name not in _LORE_NOISE
    ):
        kind = "地点"
    elif parsed["category"] == "扩展" or draft:
        kind = "扩展条目"
    if kind == "角色":
        aliases.update(_declared_aliases(body))
        for match in re.finditer(r"(?m)^\s*(?:[-*]\s*)?(?:外号|绰号)\s*[:：]\s*([^\n。；;]+)", prose):
            aliases.update(_lore_words(match[1]))
    selective = raw.get("selective", True) is not False
    group_key, has_project = _lore_group(raw, parsed, book)
    row = _LoreEntity(ref, name, kind, book, prose, set(_lore_words(aliases)),
                      primary, secondary, not raw.get("constant"), group_key,
                      selective=selective, selective_logic=_safe_selective_logic(raw.get("selectiveLogic", 0)),
                      expansion_name=parsed["expansion_name"] or "",
                      source_file=source_file, uid=str(uid) if uid != "" else "",
                      has_workshop_project=has_project)
    for key, marker in (("disable_targets", "!"), ("replace_targets", ">"), ("require_targets", "<")):
        row.references.extend((target, f"[{marker}{target}]", "条目") for target in parsed[key])
    row.old_names.update(_lore_words(raw.get("former_names")))
    for match in re.finditer(r"(?m)^\s*(?:曾用名|旧名)\s*[:：]\s*([^。；;\n]+)", prose):
        row.old_names.update(_lore_words(match[1]))
    local_consts = _extract_local_string_consts(body)
    if "/事件/信号" in body:
        for operation in _extract_balanced_json_patches(body):
            value = operation.get("value")
            if operation["path"] in ("/事件/信号", "/事件/信号/-") and operation["op"] in ("insert", "add", "replace"):
                if not operation["value_dynamic"] and isinstance(value, (str, list)):
                    row.emits.update(_terms(value))
                elif operation["value_dynamic"] and local_consts:
                    raw_patch = str(operation.get("raw") or "")
                    if m_var := _PATCH_VALUE_EJS_VAR_RE.search(raw_patch):
                        var_name = m_var[1] or m_var[2]
                        if var_name in local_consts:
                            row.emits.add(local_consts[var_name])
    # 静态识别绑定到 stat_data.事件.信号 的数组读写与常量展开（绝不执行 JS）
    signal_lists, signal_path_vars = _extract_signal_list_vars(body, local_consts)
    for variable in signal_lists:
        reads = rf"""(?<![\w$]){re.escape(variable)}\.includes\(\s*(['"])([^'"\n]+)\1\s*\)"""
        row.waits.update(m[2] for m in re.finditer(reads, body))
        pushes = rf"""(?<![\w$]){re.escape(variable)}\.push\(\s*(?:(['"])([^'"\\\r\n]+)\1|([A-Za-z_$][\w$]*))\s*\)"""
        for m_push in re.finditer(pushes, body):
            if m_push[2]:
                row.emits.add(m_push[2])
            elif m_push[3] and m_push[3] in local_consts:
                row.emits.add(local_consts[m_push[3]])
    if "事件.信号" in body or signal_path_vars:
        for block in _EJS_BLOCK_SCAN_RE.finditer(body):
            for m_write in _SIGNAL_WRITE_CALL_RE.finditer(block.group(0)):
                if m_write[2] and m_write[2] not in signal_path_vars:
                    continue
                expr = m_write[3].strip()
                if expr in ("[]", "new Array()"):
                    continue
                for m_lit in re.finditer(r"""(['"])([^'"\\\r\n]+)\1""", expr):
                    if m_lit[2] != "stat_data.事件.信号":
                        row.emits.add(m_lit[2])
                if local_consts:
                    for ident in re.findall(r"\b([A-Za-z_$][\w$]*)\b", expr):
                        if ident in local_consts and local_consts[ident] != "stat_data.事件.信号":
                            row.emits.add(local_consts[ident])
    return row, desc


def _lore_signals(row, graph):
    for item in [graph, *(graph.get("nodes") or []), *(graph.get("edges") or [])]:
        if not isinstance(item, dict):
            continue
        for key in ("signal_emit", "emits", "emit_signals"):
            row.emits.update(_terms(item.get(key)))
        for key in ("signal_wait", "waits", "requires_signals"):
            row.waits.update(_terms(item.get(key)))
        gate = item.get("lazy_gate") or {}
        for condition in (gate.get("conditions") or []) if isinstance(gate, dict) else ():
            if isinstance(condition, dict) and condition.get("kind") in ("signal", "signal_present"):
                row.waits.update(_terms(condition.get("value")))


def _lore_actors(row, actors):
    for person in actors or ():
        if not isinstance(person, dict):
            continue
        ref = person.get("source_ref") or person.get("sourceRef")
        name = str(person.get("name") or "").strip()
        if ref:
            row.references.append((str(ref), f"角色来源 · {name or ref}", "编号"))
            if name:
                row.referenced_names[str(ref)] = name
        elif name:
            row.references.append((name, f"人物名单 · {name}", "角色"))


def _lore_collect(service):
    entities, targets, norm_targets, names_by_ref = {}, defaultdict(set), defaultdict(set), {}
    config, books = service.character_books()
    books = list(books)
    paths = get_source_paths(config)
    seen_books = set()
    for role, p, _ in books:
        if p and filesystem_path(p).is_file():
            try:
                seen_books.add((role, filesystem_path(p).resolve()))
            except OSError:
                pass
    for role in ("official_worldbook", "candlc_framework"):
        for p in current_source_books(role, None, config, None):
            if not p or not filesystem_path(p).is_file():
                continue
            try:
                key = (role, filesystem_path(p).resolve())
            except OSError:
                continue
            if key not in seen_books:
                seen_books.add(key)
                books.append((role, p, p != paths.get(role)))

    def register_targets(ref, desc):
        tokens = set(desc["target_names"]) | {desc["comment"]} | set(desc["specific_keys"])
        base = desc.get("base_title") or ""
        category = desc.get("category") or ""
        if base:
            tokens.add(base)
            if category and category != "扩展":
                tokens.add(f"{category}-{base}")
            if "-" in base:
                head, tail = base.split("-", 1)
                if head in _CATEGORY_TAGS and tail.strip():
                    tokens.add(tail.strip())
        for token in tokens:
            clean = str(token or "").strip()
            if not clean:
                continue
            targets[clean].add(ref)
            norm = _pack_engine._norm_compare_key(clean)
            if norm:
                norm_targets[norm].add(ref)

    def add_entry(ref, raw, book, character=None, draft=False, readonly_baseline=False, *, source_file="", uid=""):
        row, desc = _lore_entry(ref, raw, book, character, draft, source_file=source_file, uid=uid)
        row.readonly_baseline = readonly_baseline
        entities[ref] = row
        register_targets(ref, desc)
        return row

    for role, path, versioned in books:
        if not path.is_file():
            continue
        prefix = f"{role}:file:{path.name}" if versioned else role
        is_readonly_baseline = role in ("official_worldbook", "candlc_framework")
        raw_rows = _worldbook_rows(path)
        people = {}
        if role in ("primary_dlc", "char_archive_book", "official_worldbook", "bound_worldbook"):
            indexed = _indexed_character_book(role, path)
            people = {c.uid: c for c in _catalog_rows(role, path.name, prefix, raw_rows, indexed) if c.aliases}
        for offset, raw in enumerate(raw_rows):
            if not isinstance(raw, dict):
                continue
            uid = raw.get("uid", offset)
            ref = f"{prefix}:uid:{uid}"
            if raw.get("disable"):
                # 被 [>目标] 替换的原条目在酒馆中会被设为 disable=True，仍须建入目标索引防止假断链
                register_targets(ref, _extract_entry_descriptor(raw, path.stem))
                continue
            add_entry(
                ref,
                raw,
                path.stem,
                people.get(int(uid)) if str(uid).isdigit() else None,
                readonly_baseline=is_readonly_baseline,
                source_file=path.name,
                uid=str(uid),
            )
            names_by_ref[f"{role}:file:{path.name}:uid:{uid}"] = ref
            names_by_ref.setdefault(f"{role}:uid:{uid}", ref)

    # Standalone expansions can live beside the configured anthology. Reuse the
    # same source inventory as the conflict matrix and exclude already-read books.
    seen_files = {path.name for _, path, _ in books}
    for filename, extra_entries in _matrix_extra_books(_source_paths(service)):
        if filename in seen_files:
            continue
        prefix = f"book:{filename}"
        people = {c.uid: c for c in _catalog_rows("primary_dlc", filename, prefix, extra_entries) if c.aliases}
        for raw in extra_entries:
            uid = raw["uid"]
            ref = f"{prefix}:uid:{uid}"
            if raw.get("disable"):
                register_targets(ref, _extract_entry_descriptor(raw, filename))
                continue
            add_entry(
                ref,
                raw,
                filename,
                people.get(int(uid)) if str(uid).isdigit() else None,
                source_file=filename,
                uid=str(uid),
            )

    for dossier in iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir):
        for branch, direction in [("main", dossier), *(dossier.get("branches") or {}).items()]:
            graph = _event_graph(direction)
            binding = direction.get("tavern_binding") if isinstance(direction.get("tavern_binding"), dict) else {}
            root_binding = dossier.get("tavern_binding") if isinstance(dossier.get("tavern_binding"), dict) else {}
            fields = direction.get("worldbook_fields") or binding.get("fields") or {}
            kind = "事件" if _catalog_kind(direction) == "event" else "角色"
            ref = f"dossier:{dossier['dossier_id']}:{branch}"
            name = graph.get("title") or dossier["name"]
            if branch != "main" and direction.get("branch_name"):
                name += f"（{direction['branch_name']}）"
            story = graph.get("story_meta") or {}
            passages = [[node.get(k) for k in ("text", "cue", "fact", "outcome", "summary")]
                        for node in graph.get("nodes") or [] if isinstance(node, dict)]
            story_prose = [story.get(k) for k in ("entry_scene", "absent_if_line", "freedom_boundary", "stakes")]
            draft_obj = direction.get("structured_draft") if isinstance(direction.get("structured_draft"), dict) else {}
            draft_prose = [
                draft_obj.get(k)
                for k in ("mainContent", "foldedContent", "backgroundInfo", "personality", "race", "identity", "career")
                if draft_obj.get(k)
            ]
            text = _lore_text([direction.get("formal_markdown"), draft_prose, direction.get("tagline"),
                               fields.get("content"), story_prose, passages])
            selective = fields.get("selective", True) is not False
            bound_refs = set()
            bound_file_uids = set()
            for candidate_ref in (
                direction.get("origin_source_ref"),
                dossier.get("origin_source_ref"),
                binding.get("source_ref"),
                root_binding.get("source_ref"),
            ):
                if isinstance(candidate_ref, str) and candidate_ref.strip():
                    bound_refs.add(candidate_ref.strip())
            for binfo in (binding, root_binding):
                bfile = binfo.get("filename")
                buid = binfo.get("uid")
                if bfile and buid is not None and str(buid) != "":
                    bound_file_uids.add((str(bfile), str(buid)))
            row = entities[ref] = _LoreEntity(ref, name, kind, "本地编辑稿", text,
                set(_lore_words(direction.get("aliases"))) | set(_declared_aliases(text)),
                _terms(fields.get("key") or graph.get("keys")), _terms(fields.get("keysecondary")),
                not fields.get("constant") and not fields.get("disable"), f"本地编辑稿/{dossier['dossier_id']}",
                selective=selective, selective_logic=_safe_selective_logic(fields.get("selectiveLogic", 0)),
                dossier_id=str(dossier["dossier_id"]), bound_refs=bound_refs, bound_file_uids=bound_file_uids)
            row.old_names.update(_lore_words(direction.get("former_names")))
            _lore_actors(row, (graph.get("story_meta") or {}).get("actors"))
            _lore_signals(row, graph)
            if branch == "main":
                names_by_ref[dossier["dossier_id"]] = ref
                names_by_ref[f"dossier:{dossier['dossier_id']}"] = ref

    for person in list_protagonists(protagonists_dir=service.protagonists_dir):
        pid = person["protagonist_id"]
        record = load_protagonist(pid, protagonists_dir=service.protagonists_dir)
        opening, start = record.get("opening") or {}, record.get("custom_start") or {}
        text = _lore_text([record.get("persona"), opening, record.get("causal_web"),
                           start.get("start_location"), start.get("assets"), record.get("decision_ledger")])
        row = entities[pid] = _LoreEntity(pid, record["name"], "主控", "主控档案", text,
            set(_lore_words(record.get("aliases"))) | set(_lore_words((record.get("persona") or {}).get("aliases"))))
        _lore_actors(row, start.get("partners"))
        if linked := opening.get("linked_event_dossier_id"):
            row.references.append((linked, "开局关联事件", "编号"))
        for asset in start.get("assets") or ():
            name = asset.get("name") if isinstance(asset, dict) else ""
            if name and _LORE_PLACE.search(name) and name not in _LORE_NOISE:
                loc_id = f"place:{pid}:{name}"
                entities[loc_id] = _LoreEntity(loc_id, name, "地点", f"{row.name} · 持有", _lore_text(asset))
                row.references.append((loc_id, f"持有地点 · {name}", "编号"))
        for i, rumor in enumerate(record.get("rumor_pool") or ()):
            if not isinstance(rumor, dict):
                continue
            rid = f"{pid}:rumor:{rumor.get('id') or i}"
            name = rumor.get("title") or "未命名风闻"
            item = entities[rid] = _LoreEntity(rid, name, "风闻", f"{row.name} · 慢燃风闻",
                _lore_text([rumor.get(k) for k in ("summary", "tone_or_region", "trigger_hint", "hooks")]))
            row.references.append((rid, f"风闻池 · {name}", "编号"))
            _lore_actors(item, rumor.get("actors"))
            _lore_signals(item, rumor)

    folder = service.dossiers.dossiers_dir.parent.resolve() / "expansions"
    for brief in _list_drafts(folder)["drafts"]:
        resolved_entries, pack = resolve_entries_for_compile(None, service, folder=folder, draft_id=brief["id"])
        raw_links = {}
        for raw_orig in (pack or {}).get("entries", []):
            if isinstance(raw_orig, dict) and raw_orig.get("linkMode") == "reference" and raw_orig.get("linkedDossierId"):
                linked_branch = str(raw_orig.get("linkedBranchId") or "main")
                raw_links[str(raw_orig.get("uid"))] = f"dossier:{raw_orig['linkedDossierId']}:{linked_branch}"
        ref = f"draft:{pack['id']}"
        row = entities[ref] = _LoreEntity(ref, pack["name"], "扩展草案", "扩展工坊", _lore_text(pack.get("summary")),
                                          expansion_name=pack["name"])
        for key, marker in (("disable_targets", "!"), ("replace_targets", ">")):
            row.references.extend((v, f"[{marker}{v}]", "条目") for v in _terms(pack.get(key)))
        for raw in resolved_entries:
            item_ref = f"{ref}:uid:{raw['uid']}"
            if raw.get("disable"):
                register_targets(item_ref, _extract_entry_descriptor(raw, pack["name"]))
                continue
            item = add_entry(item_ref, raw, pack["name"], draft=True, uid=str(raw["uid"]))
            item.book = ref
            if not item.expansion_name:
                item.expansion_name = pack["name"]
            if linked_ref := raw_links.get(str(raw["uid"])):
                item.bound_refs.add(linked_ref)
                if linked_entity := entities.get(linked_ref):
                    if linked_entity.dossier_id:
                        item.dossier_id = linked_entity.dossier_id
                    item.bound_refs.update(linked_entity.bound_refs)
                    item.bound_file_uids.update(linked_entity.bound_file_uids)
            row.references.append((item.id, f"收录条目 · {item.name}", "编号"))
    return entities, targets, norm_targets, names_by_ref


def _lore_evidence(text, start, end):
    left = max(start - 28, text.rfind("\n", 0, start) + 1)
    newline = text.find("\n", end)
    right = min(end + 44, newline if newline >= 0 else len(text))
    return text[left:right].strip()


def consistency_scan(service, *, scope="editable"):
    scope = str(scope or "editable").strip().lower()
    if scope not in ("editable", "all"):
        raise ValueError("巡检范围仅支持 editable（可改目标）或 all（含只读原件全扫）。")
    entities, targets, norm_targets, names_by_ref = _lore_collect(service)
    aliases, old_names, primary, producers = (defaultdict(set) for _ in range(4))
    outgoing, incoming, alerts = (defaultdict(dict) for _ in range(3))
    long_proper_names = set()
    replacement_pairs = set()
    for row in entities.values():
        if row.kind != "条目":
            for term in _lore_words([row.name, *row.aliases]):
                aliases[term.casefold()].add(row.id)
            if row.kind in ("角色", "主控") and len(row.name) == 1:
                aliases[row.name.casefold()].add(row.id)
            for term in row.old_names:
                old_names[term.casefold()].add(row.id)
        if not row.name.startswith("TavernDB-"):
            for cand in (row.name, *row.aliases, *row.primary):
                clean = str(cand or "").strip()
                if 3 <= len(clean) <= 24 and not re.search(r"\s", clean) and clean not in _LORE_NOISE:
                    long_proper_names.add(clean.casefold())
        has_secondary_guard = bool(row.selective and row.secondary)
        if row.triggerable and not has_secondary_guard:
            for term in row.primary:
                clean = term.strip()
                if len(clean) == 1 or (clean in _GENERIC_KEYWORDS and len(clean) <= 2):
                    primary[clean].add(row.id)
        for term in row.emits:
            producers[term].add(row.id)

    def alert(row, category, title, detail, **extra):
        alerts[row.id][category, title] = dict(type=category, title=title, detail=detail,
                                               entity_id=row.id, entity_name=row.name, **extra)

    def link(row, target, evidence):
        if row.id == target.id:
            return
        def entry(entity):
            return dict(id=entity.id, name=entity.name, kind=entity.kind, evidence=evidence)
        outgoing[row.id][target.id] = entry(target)
        incoming[target.id][row.id] = entry(row)

    lookup_terms = aliases.keys() | old_names.keys()
    # 收集包含短别名的已收录长专名（如「卡拉什利亚斯」包含「卡拉什」），通过最长优先匹配屏蔽拆词误伤
    short_terms = [t for t in lookup_terms if 2 <= len(t) <= 6]
    shield_terms = {
        name for name in long_proper_names
        if name not in lookup_terms and any(len(short) < len(name) and short in name for short in short_terms)
    }
    terms = sorted(lookup_terms | shield_terms, key=lambda s: (-len(s), s))
    pattern = re.compile("|".join(map(re.escape, terms)), re.I) if terms else None
    replacement_pairs = set()
    for row in entities.values():
        mentions = defaultdict(list)
        for match in pattern.finditer(row.text) if pattern else ():
            term = match[0].casefold()
            if term not in lookup_terms:
                continue
            left = row.text[match.start() - 1] if match.start() > 0 else ""
            right = row.text[match.end()] if match.end() < len(row.text) else ""
            if len(term) == 1:
                # Single-character names need explicit boundaries in prose.
                if (left, right) not in (("「", "」"), ("『", "』"), ("“", "”"), ("【", "】")):
                    continue
            else:
                if _ASCII_WORD_CHAR_RE.match(term[0]) and left and _ASCII_WORD_CHAR_RE.match(left):
                    continue
                if _ASCII_WORD_CHAR_RE.match(term[-1]) and right and _ASCII_WORD_CHAR_RE.match(right):
                    continue
            choices = aliases.get(term, set())
            if not choices and term in old_names:
                choices = old_names[term]
            # A shared nickname alone is insufficient to distinguish different characters.
            if len({entities[i].name for i in choices}) > 1:
                continue
            for key in choices:
                target = entities[key]
                if row.name == target.name and row.kind == target.kind:
                    continue
                if target.kind in ("地点", "角色", "主控") or len(term) >= 3:
                    mentions[key].append(match)
        for key, occurrences in mentions.items():
            target, first = entities[key], occurrences[0]
            quote = _lore_evidence(row.text, *first.span())
            link(row, target, quote)
            former = next((m for m in occurrences if m[0].casefold() in old_names
                           and key in old_names[m[0].casefold()] and m[0] != target.name), None)
            if former:
                alert(row, "stale_rename", f"仍使用旧名「{former[0]}」",
                      f"现名「{target.name}」。原文“{_lore_evidence(row.text, *former.span())}”。请核对这里是否有意沿用旧称。")

        for value, evidence, kind in row.references:
            if kind == "编号":
                ref = names_by_ref.get(value, value)
                candidates = {ref} if ref in entities else set()
            elif kind == "条目":
                candidates = {i for i in targets.get(value, ()) if i != row.id}
                if not candidates:
                    norm_value = _pack_engine._norm_compare_key(value)
                    if norm_value:
                        candidates = {i for i in norm_targets.get(norm_value, ()) if i != row.id}
                if not candidates and evidence.startswith("[!") and _is_legacy_self_version(row.expansion_name or row.name, value):
                    continue
            else:
                candidates = {i for i in aliases.get(value.casefold(), ()) if entities[i].kind in ("角色", "主控")}
            if not candidates:
                alert(row, "broken_directive", f"找不到{kind}「{value}」",
                      f"来源为“{evidence}”。请核对名称、来源版本，或确认它是尚未收录的外部设定。")
            else:
                for key in sorted(candidates):
                    if key not in entities:
                        continue
                    target = entities[key]
                    link(row, target, evidence)
                    if evidence.startswith(("[!", "[>")):
                        replacement_pairs.add((row.id, target.id))
                    stated = row.referenced_names.get(value)
                    if stated and target.kind in ("角色", "主控") and stated not in {target.name, *target.aliases}:
                        alert(row, "stale_rename", f"来源中的名字已是「{target.name}」",
                              f"此处仍写「{stated}」，相同来源编号 {value} 当前指向「{target.name}」。请核对是否为改名或本局自用称呼。")
        for signal in sorted(row.waits):
            if signal not in producers:
                alert(row, "dangling_signal", f"信号「{signal}」缺少来源",
                      "此处明确等待该信号，已收录的结构化与静态常量声明中未找到发出端。请核对拼写或外部来源。")
            else:
                for key in sorted(producers[signal]):
                    link(row, entities[key], f"等待对方发出的信号「{signal}」")

    for term, ids in sorted(primary.items()):
        if len({entities[i].book for i in ids}) < 2:
            continue
        for key in sorted(ids):
            row = entities[key]
            others = sorted({f"{entities[i].source} · {entities[i].name}" for i in ids if entities[i].book != row.book})
            alert(row, "unprotected_broad_keyword", f"无次词保护的跨书过宽主词「{term}」",
                  f"本条未启用次要触发词过滤，另有 {len(others)} 个无次词保护的跨书同词条目，例如{'、'.join(others[:3])}。可换成专名或启用次要触发词保护。")

    # 真「别名/主触发词撞车」检测：不同独立角色/实体共用同一有效主触发词或简称（酒馆一提同时拉出两人）
    place_names = {r.name.casefold() for r in entities.values() if r.kind == "地点"}
    name_tokens = {r.id: _entity_name_tokens(r) for r in entities.values()}
    solo_by_kw = defaultdict(list)
    for row in entities.values():
        for cf, display_kw in _solo_effective_triggers(row):
            solo_by_kw[cf].append((row, display_kw))

    for cf, items in sorted(solo_by_kw.items()):
        if len(items) < 2:
            continue
        display_kw = items[0][1]
        is_place_or_org = bool(_LORE_PLACE.search(display_kw) or _LORE_ORG_OR_PLACE.search(display_kw) or cf in place_names)
        collisions_for = defaultdict(list)
        for i in range(len(items)):
            a, _ = items[i]
            for j in range(i + 1, len(items)):
                b, _ = items[j]
                if _same_logical_entity(a, b, names_by_ref, replacement_pairs):
                    continue
                if a.readonly_baseline and b.readonly_baseline:
                    continue
                a_char, b_char = a.kind in ("角色", "主控"), b.kind in ("角色", "主控")
                a_named, b_named = cf in name_tokens[a.id], cf in name_tokens[b.id]
                is_name_match = a_named or b_named
                if a_char and b_char:
                    if is_place_or_org and not is_name_match:
                        continue
                    if a.has_workshop_project and b.has_workshop_project and a.book == b.book and not is_name_match:
                        continue
                elif a_char or b_char:
                    other = b if a_char else a
                    if other.readonly_baseline and other.kind == "条目":
                        continue
                    if a.book == b.book or not is_name_match or is_place_or_org:
                        continue
                else:
                    if a.kind != b.kind or a.book == b.book or not (a_named and b_named) or is_place_or_org:
                        continue
                collisions_for[a.id].append(b)
                collisions_for[b.id].append(a)
        for entity_id, peers in sorted(collisions_for.items()):
            row = entities[entity_id]
            unique_peers = list({p.id: p for p in sorted(peers, key=lambda p: (p.source, p.name, p.id))}.values())
            peer_labels = [f"《{p.source}》· {p.name}" for p in unique_peers]
            tail = f"等 {len(peer_labels)} 个独立条目" if len(peer_labels) > 3 else ""
            alert(
                row,
                "trigger_alias_collision",
                f"主触发词/简称「{display_kw}」与其他条目撞车",
                f"对话提及「{display_kw}」时，酒馆会同时拉出本条（《{row.source}》· {row.name}）与{'、'.join(peer_labels[:3])}{tail}。请改用更具体的专名、区分简称或启用次要触发词保护。",
                keyword=display_kw,
                peers=[{"id": p.id, "name": p.name, "source": p.source, "kind": p.kind} for p in unique_peers],
            )

    suppressed_baseline = sum(len(alerts[row.id]) for row in entities.values() if row.readonly_baseline)
    rows, findings = [], []
    replacement_pairs = set()
    for row in entities.values():
        raw_issues = list(alerts[row.id].values())
        ins, outs = list(incoming[row.id].values()), list(outgoing[row.id].values())
        if scope == "editable" and row.readonly_baseline:
            # 官方只读世界书仅作引用基线：不将不可改的官方老条目告警混入待改列表，仅保留与可改目标直接相连的实体供跳转查阅
            linked_to_editable = any(
                not entities[edge["id"]].readonly_baseline
                for edge in (*ins, *outs)
                if edge["id"] in entities
            )
            if not linked_to_editable:
                continue
            issues = []
            repair = ""
        else:
            issues = raw_issues
            if row.kind == "条目" and not (ins or outs or issues):
                continue
            findings.extend(issues)
            label = f"《{row.name}》（{row.source}，{row.id}）"
            if issues:
                repair = (
                    f"请核对{label}的以下排雷提醒：\n"
                    + "\n".join(f"• {f['title']}。{f['detail']}" for f in issues)
                    + "\n请结合原文列出需要修正的条目与依据。"
                )
            else:
                repair = ""
        rows.append(dict(id=row.id, name=row.name, kind=row.kind, source=row.source,
                         readonlyBaseline=bool(row.readonly_baseline),
                         aliases=sorted(row.aliases - {row.name}), keywords=row.primary, secondary=row.secondary,
                         incoming=ins, outgoing=outs, findings=issues, repair_text=repair))
    # Present actionable author-owned records before reference-only worldbook entries.
    order = ["角色", "事件", "主控", "风闻", "扩展草案", "地点", "扩展条目", "条目"]
    rows.sort(key=lambda r: (r["readonlyBaseline"], order.index(r["kind"]), not r["findings"], -len(r["incoming"]), r["name"], r["id"]))
    alert_types = ("broken_directive", "dangling_signal", "trigger_alias_collision", "unprotected_broad_keyword", "stale_rename")
    counts = {t: sum(f["type"] == t for f in findings) for t in alert_types}
    suppressed_count = suppressed_baseline if scope == "editable" else 0
    counts.update(
        total_findings=len(findings),
        entities=len(rows),
        editable_entities=sum(not r["readonlyBaseline"] for r in rows),
        baseline_entities=sum(r["readonlyBaseline"] for r in rows),
        suppressed_baseline_findings=suppressed_count,
        links=sum(len(r["outgoing"]) for r in rows),
    )
    scope_label = (
        "用户可改目标（本地编辑中档案 + 已安装 DLC）"
        if scope == "editable"
        else "含只读原件全扫（含官方世界书与核心协议）"
    )
    return {
        "scope": scope,
        "scopeLabel": scope_label,
        "baselineSuppressedFindings": suppressed_count,
        "entities": rows,
        "findings": findings,
        "counts": counts,
    }


_MATRIX_REFERENCES = {
    "ref:elves": ("精灵王国 3", "精灵王国3扩展/命定拓展-精灵王国3.json"),
    "ref:dungeon": ("暗黑地牢道途与快速战斗", "暗黑地牢道途与快速战斗扩展/快速战斗与暗黑地牢道途扩展v0.3.json"),
}


def _matrix_read_book(path, stamp):
    return tuple(row for row in _worldbook_rows(path) if isinstance(row, dict) and "uid" in row)


def _matrix_book(path):
    if not path or not filesystem_path(path).is_file():
        return ()
    info = filesystem_path(path).stat()
    return _matrix_read_book(path, (info.st_mtime_ns, info.st_size))


def _matrix_extra_books(paths):
    for path in neighboring_worldbooks(paths):
        try:
            entries = _matrix_book(path)
        except (OSError, ValueError, RecursionError):
            continue
        if entries:
            yield path.name, entries


def _consistency_original(service, ref):
    match = re.fullmatch(r"book:([^:]+):uid:(\d+)", ref or "")
    if match:
        filename, uid = match.groups()
        for name, entries in _matrix_extra_books(_source_paths(service)):
            if name != filename:
                continue
            for entry in entries:
                if str(entry["uid"]) == uid:
                    return {"source": name, "title": entry.get("comment") or name,
                            "content": entry.get("content", "")}
            break
    raise FileNotFoundError("找不到巡检收录的这条原文。")


def _matrix_pending_directives(draft):
    # WO-27 会把尚未生成控制条的编排意图作为逗号/顿号/换行分隔的文本保存。
    entries = draft.get("entries", [])
    parsed_rows = [_pack_engine.parse_expansion_directives(e.get("comment")) for e in entries]
    pending = {}
    for kind, signs in (("disable_targets", "!！"), ("replace_targets", ">＞")):
        raw = draft.get(kind) or []
        values = re.split(r"[,，、\n]", raw) if isinstance(raw, str) else raw
        if not isinstance(values, list):
            continue
        declared = {target for parsed in parsed_rows for target in parsed[kind]}
        clean = _pack_engine._dedupe_clean_list(values, strip_prefixes=signs)
        pending[kind] = [value for value in clean if value not in declared]
    if any(pending.values()):
        comment = _pack_engine.build_enable_replace_comment(draft["name"], **pending)
        return [{"uid": None, "comment": comment, "pending": True}]
    return []


def _matrix_sources(service, paths):
    sources, packs, installed = [], {}, []

    def add(key, name, kind, entries):
        sources.append({"id": key, "name": name, "kind": kind, "isReference": key.startswith("ref:")})
        packs[key] = entries

    # 1. 最优先：用户本地编辑中的扩展草案
    drafts = Path(service.dossiers.dossiers_dir).parent.resolve() / "expansions"
    if not drafts.is_symlink():
        for path in expansion_files(drafts):
            if path.is_symlink() or not re.fullmatch(r"[0-9a-f]{32}", path.stem):
                continue
            resolved_entries, draft = resolve_entries_for_compile(None, service, folder=drafts, draft_id=path.stem)
            resolved_draft = {**draft, "entries": resolved_entries}
            add("draft:" + path.stem, draft["name"], "扩展草案", [*resolved_entries, *_matrix_pending_directives(resolved_draft)])

    # 2. 其次：玩家酒馆已安装扩展包
    # 合集中的项目以工坊项目编号分开；无工坊标记时，沿用扩展标签。
    # canDLC 属于底座协议标尺而非待检第三方扩展，不列入可检目录（始终在 core_books 参与冲突标尺）。
    for role in ("primary_dlc",):
        path = paths.get(role)
        groups, names, candidates = defaultdict(list), {}, set()
        for entry in _matrix_book(path):
            parsed = _pack_engine.parse_expansion_directives(entry.get("comment"))
            extra = entry.get("extra") or {}
            project = extra.get("cw_project_id") if isinstance(extra, dict) else None
            if not project:
                marker = next((m for m in _markers(str(entry.get("content") or "")) if m.get("cw_project_id")), {})
                project = marker.get("cw_project_id")
                if project:
                    extra = marker
            declared = parsed["expansion_name"]
            owner = project or (declared if parsed["category"] == "扩展" else "") or ("uid-" + str(entry["uid"]))
            key = f"installed:{role}:{owner}"
            names[key] = (extra.get("cw_project_name_display") if project else None) or declared or path.stem
            groups[key].append(entry)
            if parsed["category"] == "扩展" or parsed["is_enable_replace"]:
                candidates.add(key)
        for key, entries in groups.items():
            name = names[key]
            if key in candidates:
                add(key, name, "酒馆现装", entries)
            installed.append((key, name, path.name, entries))
    for filename, entries in _matrix_extra_books(paths):
        key = "book:" + filename
        add(key, filename[:-5], "酒馆现装", entries)
        installed.append((key, filename[:-5], filename, entries))

    # 3. 末尾：内置只读对照样例（绝不排在第一当默认选中项）
    for key, (name, relative) in _MATRIX_REFERENCES.items():
        entries = _matrix_book(PROJECT_ROOT / "references" / "第三方工具" / relative)
        if entries:
            add(key, name, "只读对照样例", entries)

    return sources, packs, installed


def _matrix_normal_title(entry):
    return str(entry.get("comment") or "").removeprefix("[WS]").strip()


def _matrix_peers(source, selected, installed):
    selected_titles = {_matrix_normal_title(e) for e in selected}
    for key, name, filename, entries in installed:
        if key == source["id"]:
            continue
        if source["id"].startswith("ref:"):
            # 参考包的工坊安装副本通常更换了 uid 和 [WS] 前缀。
            titles = {_matrix_normal_title(e) for e in entries}
            overlap = len(selected_titles & titles)
            if overlap >= 2 and overlap >= .8 * max(len(selected_titles), len(titles)):
                continue
        yield key, name, filename, entries


def _matrix_evidence(book, row):
    return {"book": book, "uid": row.get("uid"), "title": str(row.get("comment") or ""),
            "disabled": bool(row.get("disable"))}


def _is_legacy_self_version(source_name, target):
    def split(value):
        name = re.sub(r"^(?:\s*\[(?:WS|DLC|扩展)\])+","", str(value).strip(), flags=re.I).strip()
        name = name.removeprefix("[").removesuffix("]").strip()
        suffix = re.search(r"(?:[\s._-]*v?)(\d+(?:\.\d+)*|[一二三四五六七八九十]+)$", name, re.I)
        if not suffix:
            return name.casefold(), ()
        text = suffix[1]
        if text[0].isdigit():
            version = [int(n) for n in text.split(".")]
        else:
            digits = "零一二三四五六七八九"
            if "十" in text:
                tens, _, units = text.partition("十")
                if len(tens) > 1 or len(units) > 1 or "十" in units:
                    return name.casefold(), ()
                version = [(digits.index(tens) if tens else 1) * 10 + (digits.index(units) if units else 0)]
            else:
                version = [int("".join(str(digits.index(c)) for c in text))]
        while len(version) > 1 and version[-1] == 0:
            version.pop()
        return name[:suffix.start()].strip().casefold(), tuple(version)

    base, current = split(source_name)
    other, previous = split(target)
    return bool(base and base == other and current and previous < current)


def expansion_matrix(service, args):
    paths = _source_paths(service)
    sources, packs, installed = _matrix_sources(service, paths)
    has_drafts = any(s["id"].startswith("draft:") for s in sources)
    real_sources = [s for s in sources if not s.get("isReference")]
    recommended_id = real_sources[0]["id"] if real_sources else ""
    raw_source_id = args.get("sourceId")
    if raw_source_id in (None, ""):
        if not recommended_id:
            return {
                "sources": sources,
                "source": None,
                "rows": [],
                "summary": {"entries": 0, "red": 0, "yellow": 0, "green": 0},
                "hasDrafts": False,
                "recommendedSourceId": "",
                "emptyReason": "当前尚未新建扩展草案，也未检测到可核查的酒馆已装扩展。可在聊天中起草扩展草案，或从上方手动选择「只读对照样例」体验核查视图。",
            }
        source_id = recommended_id
    else:
        source_id = raw_source_id
    if isinstance(source_id, str) and (
        source_id.startswith("installed:candlc_framework:") or source_id in {"candlc", "candlc_framework"}
    ):
        raise ValueError("canDLC 是核心战斗与系统协议标尺，不作为第三方扩展接受自扫；请从目录中选择其他扩展。")
    source = next((s for s in sources if s["id"] == source_id), None)
    if not source:
        raise ValueError("找不到这份扩展，请从当前目录选择。")
    selected = packs[source_id]
    peers = list(_matrix_peers(source, selected, installed))
    official = list(_matrix_book(paths.get("official_worldbook")))
    can = list(_matrix_book(paths.get("candlc_framework")))
    core_books = {"official_worldbook": official, "candlc_framework": can}
    index = _pack_engine._build_reference_index(core_books)
    book_labels = {"official_worldbook": "官方世界书", "candlc_framework": "canDLC"}
    peer_index = _pack_engine._build_reference_index({key: entries for key, _, _, entries in peers})
    peer_labels = {key: f"{name}（{filename}）" for key, name, filename, _ in peers}
    peer_targets, peer_hits, peer_keys = defaultdict(list), defaultdict(list), defaultdict(list)
    hit_cache = {}

    def core_hits(target):
        if target not in hit_cache:
            hit_cache[target] = _pack_engine._match_directive_target(target, index)[0]
        return hit_cache[target]

    for desc in peer_index["descriptors"]:
        row = _matrix_evidence(peer_labels[desc["source_book"]], desc["raw"])
        parsed = desc["parsed"]
        for kind, symbol in (("disable_targets", "!"), ("replace_targets", ">")):
            for target in parsed[kind]:
                marker = f"[{symbol}{target}]"
                evidence = {**row, "reason": f"也声明 {marker}"}
                peer_targets[_pack_engine._norm_compare_key(target)].append(evidence)
                for hit in core_hits(target):
                    peer_hits[(hit["source_book"], hit["uid"])].append(evidence)
        for word in set(desc["keys"]):
            peer_keys[word].append(row)

    def dedupe(items):
        return list({(x["book"], x["uid"], x.get("reason")): x for x in items}.values())

    rows = []
    def append(entry, kind, target, syntax, level, status, matches=(), conflicts=()):
        if entry.get("pending"):
            status = "草案尚未编入条目 · " + status
        rows.append({"uid": entry["uid"], "title": "草案编排目标" if entry.get("pending") else entry.get("comment", ""),
                     "pending": bool(entry.get("pending")), "disabled": bool(entry.get("disable")),
                     "kind": kind, "target": target, "syntax": syntax, "level": level, "status": status,
                     "matches": dedupe(matches), "conflicts": dedupe(conflicts)})

    for entry in selected:
        parsed = _pack_engine.parse_expansion_directives(entry.get("comment"))
        for kind, symbol in (("disable_targets", "!"), ("replace_targets", ">")):
            for target in parsed[kind]:
                hits = core_hits(target)
                package_hits = _pack_engine._match_directive_target(target, peer_index)[0]
                matches = [_matrix_evidence(book_labels[h["source_book"]], h["raw"]) for h in hits]
                matches += [_matrix_evidence(peer_labels[h["source_book"]], h["raw"]) for h in package_hits
                            if not h["source_book"].startswith("installed:candlc_framework:")]
                conflicts = list(peer_targets[_pack_engine._norm_compare_key(target)])
                for h in hits:
                    conflicts.extend(peer_hits[(h["source_book"], h["uid"])])
                active_collision = any(not row["disabled"] for row in conflicts) and not entry.get("disable")
                hits_core_rule = any(
                    h["source_book"] == "candlc_framework"
                    or (
                        h["source_book"] == "official_worldbook"
                        and (
                            h["uid"] in {7, 42, 45, 60, 62}
                            or str(h.get("comment") or "").endswith(
                                ("变量更新规则", "角色生成", "战斗协议", "世界规则", "生命层级与社会阶级")
                            )
                        )
                    )
                    for h in hits
                )
                if not matches:
                    if symbol == ">":
                        level, status = "red", "找不到要替换的原版条目（可能缺少前置或名称写错）"
                    elif _is_legacy_self_version(parsed["expansion_name"] or source["name"], target):
                        level, status = "green", "旧版替代声明（本机未装旧版，无冲突）"
                    else:
                        level, status = "yellow", "声明停用的目标本机未安装（若为旧版兼容可忽略，否则核对拼写）"
                elif active_collision:
                    level, status = "red", "多个扩展同时争夺此原版条目"
                elif hits_core_rule:
                    level, status = "red", "停用或替换原版核心规则条目"
                elif symbol == "!":
                    level, status = "yellow", "停用原版普通条目" if hits else "停用已装条目"
                else:
                    level, status = "green", "已找到挂接点"
                append(entry, "声明停用旧条" if symbol == "!" else "声明替换原版", target, f"[{symbol}{target}]",
                       level, status, matches, conflicts)
        conflicts = []
        for word in dict.fromkeys(entry.get("key") or []):
            for hit in peer_keys.get(word, []):
                conflicts.append({**hit, "reason": f"共享主触发词「{word}」"})
        if conflicts:
            active = any(not h["disabled"] for h in conflicts) and not entry.get("disable")
            append(entry, "共享触发词", "主触发词交叉", "、".join(entry.get("key") or []),
                   "yellow" if active else "green", "触发词相同" if active else "涉及已关闭条目", conflicts=conflicts)

    # 直接复用 canDLC 护栏：未写 [>] 的快速战斗正文仍能定位被替代的协议及证据。
    real_entries = [entry for entry in selected if not entry.get("pending")]
    report = _pack_engine.scan_expansion_conflicts(real_entries, **core_books, primary_dlc=[], run_ejs_check=False)
    by_uid = {e["uid"]: e for e in real_entries}
    for alert in report["candlc_alerts"]:
        if alert["rule_id"].startswith("CANDLC-DIRECT-"):
            continue
        entry = by_uid[alert["entry_uid"]]
        matches = [{"book": "canDLC", "uid": uid, "title": title}
                   for uid, title in zip(alert["affected_candlc_uids"], alert["affected_candlc_titles"])]
        append(entry, "规则替代", alert["evidence"], "正文规则", "red" if alert["severity"] == "critical" else "yellow",
               "本条已关闭" if entry.get("disable") else alert["message"], matches)
    for hit in report["implicit_collisions"]:
        entry = by_uid[hit["entry_uid"]]
        append(entry, "相近条目", hit["recommended_target"], "标题或主触发词", "yellow", "可能接管同一条目",
               [{"book": book_labels[hit["target_source_book"]], "uid": hit["target_uid"], "title": hit["target_comment"]}])
    represented = {row["uid"] for row in rows}
    for entry in selected:
        if entry["uid"] not in represented:
            append(entry, "独立条目", "无停用或挂接声明", "—", "green", "本条已关闭" if entry.get("disable") else "未发现交叉")
    return {"sources": sources, "source": source, "rows": rows,
            "hasDrafts": has_drafts, "recommendedSourceId": recommended_id,
            "summary": {"entries": len(real_entries), **{c: sum(r["level"] == c for r in rows) for c in ("red", "yellow", "green")}}}

_MVU_NAME = re.compile(r"[A-Za-z0-9_\u3400-\u9fff-]{1,80}")
_MVU_TYPES = {"number": "number", "string": "string", "boolean": "boolean", "integer": "number",
              "数字": "number", "文本": "string", "开关": "boolean"}
_MVU_RESERVED_NAMES = {"type", "check", "format", "range", "note", "__proto__", "constructor", "prototype"}


def _matrix_mvu_template(name, tree):
    # 引号保护数值、true 等可能被 YAML 当作非文本键的字段名。
    import json
    def render(branch, indent):
        lines = []
        for key, value in branch.items():
            lines.append(" " * indent + json.dumps(key, ensure_ascii=False) + ":")
            if isinstance(value, dict):
                lines.extend(render(value, indent + 2))
            else:
                lines.extend([" " * (indent + 2) + "type: " + value,
                              " " * (indent + 2) + "check:",
                              " " * (indent + 4) + "- 仅在本扩展的剧情或结算明确改变此字段时更新。"])
        return lines
    return "\n".join(["---", "variables_update_rules:", "  事件:", *render({name: tree}, 4)])


def mvu_design(service, args):
    paths = _source_paths(service)
    with guardrail_source_paths(paths):
        baseline = _mvu_guard.load_mvu_schema_baseline()
    roots = baseline["schema"]["fields"]
    occupied = set(baseline["extension_prefixes"])
    for filename, entries in _matrix_extra_books(paths):
        for e in entries:
            body, title = str(e.get("content", "")), str(e.get("comment", ""))
            if "mvu_update" in title or "变量更新规则" in title + body or "variables_update_rules:" in body:
                _, declarations, _ = _mvu_guard._extract_extension_namespaces_from_rule_entry(body, title, filename)
                occupied.update(declarations)
            if not e.get("disable"):
                for pattern in (_mvu_guard._EVENT_VAR_PATH_RE, _mvu_guard._EVENT_PTR_PATH_RE):
                    for match in pattern.finditer(body):
                        key = match[1]
                        if key not in _mvu_guard._EVENT_CORE_KEYS and (match[2] or "[扩展]" in title or "[事件]" in title):
                            occupied.add("事件." + key)
    issues, fields, tree = [], [], {}
    def issue(path, message):
        issues.append({"path": path, "message": message})

    raw = args.get("namespace", "")
    namespace = raw.strip() if isinstance(raw, str) else ""
    parts = namespace.removeprefix("stat_data.").split(".")
    if len(parts) == 1 and not namespace.startswith("stat_data."):
        name = parts[0]
    elif len(parts) == 2 and parts[0] in {"事件", "扩展"}:
        name = parts[1]
    else:
        name = ""
    canonical = "事件." + name if name else ""
    event_fields = roots.get("事件", {}).get("fields", {})
    if baseline["source"].startswith("fallback:"):
        issue(namespace, "当前没有读到官方世界书 uid=7，无法核对变量规则。")
    if not _MVU_NAME.fullmatch(name) or name in _MVU_RESERVED_NAMES:
        issue(namespace, "请填写一个专属名称，例如「扩展.暗黑道途」。")
    elif name in roots or name in event_fields or name in {"stat_data", "扩展"}:
        issue(namespace, "这是官方保留字段，请另取扩展名称。")
    elif any(p == canonical or p.startswith(canonical + ".") or canonical.startswith(p + ".") for p in occupied):
        issue(namespace, f"「{canonical}」已有条目使用，请另取名称。")

    declarations = args.get("fields", [])
    if not isinstance(declarations, list) or not declarations:
        issue(namespace, "请至少填写一个字段。")
        declarations = []
    for item in declarations:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            issue("", "请给每个字段填写路径与类型。")
            continue
        original = item["path"].strip()
        segs = original.split(".")
        if segs[0] in {*roots, "扩展", "stat_data"}:
            if segs[0] == "stat_data":
                segs = segs[1:]
            if len(segs) < 3 or segs[0] not in {"扩展", "事件"} or segs[1] != name:
                issue(original, "此路径位于声明的扩展之外，会改动官方或其他扩展的数据。")
                continue
            segs = segs[2:]
        if len(segs) > 32 or any(not _MVU_NAME.fullmatch(seg) or seg in _MVU_RESERVED_NAMES for seg in segs):
            issue(original, "字段名可用中文、字母、数字、短横线和下划线，每层之间用点分隔。")
            continue
        raw_type = item.get("type")
        typ = _MVU_TYPES.get(raw_type) if isinstance(raw_type, str) else None
        if not typ:
            issue(original, "请选择 number、string 或 boolean 字段类型。")
            continue
        full = ".".join(["事件", name, *segs])
        if canonical:
            check = _mvu_guard._validate_single_path(full.split("."), full, baseline, self_declared_event_keys={name}, is_write_op=True)
            if not check["valid"]:
                issue(original, "当前路径未通过官方字段检查。")
                continue
        branch = tree
        for seg in segs[:-1]:
            branch = branch.setdefault(seg, {})
            if not isinstance(branch, dict):
                break
        if not isinstance(branch, dict) or segs[-1] in branch:
            issue(original, "此字段已声明，或与字段树中的父节点重叠。")
            continue
        branch[segs[-1]] = typ
        fields.append({"path": full, "type": typ})

    template = _matrix_mvu_template(name, tree) if not issues else ""
    if template:
        _, prefixes, _ = _mvu_guard._extract_extension_namespaces_from_rule_entry(template, "[mvu_update]", "本次设计")
        if canonical not in prefixes:
            issue(namespace, "生成的规则无法识别专属变量路径，请调整名称。")
            template = ""
    return {"valid": not issues, "namespace": namespace, "canonicalNamespace": canonical,
            "fields": fields, "issues": issues, "template": template, "occupied": sorted(occupied),
            "reservedRoots": list(roots), "source": baseline["source"]}


_PT_ALIASES = {
    "level": "stat_data.主角.等级", "lifeTier": "stat_data.主角.生命层级",
    "location": "stat_data.世界.地点", "time": "stat_data.世界.时间",
    "signals": "stat_data.事件.信号", "relations": "stat_data.关系列表",
}
_PT_MISSING = object()


def _pt_path(path):
    path = str(path).strip()
    if path.split(".",1)[0] in ("主角","世界","事件","关系列表","任务列表","扩展"):
        return "stat_data."+path
    if path.startswith("/"):
        return "stat_data." + ".".join(x.replace("~1", "/").replace("~0", "~") for x in path[1:].split("/"))
    return _PT_ALIASES.get(path, path)


def _pt_read(state, path, default=None):
    value = state
    for key in _pt_path(path).split("."):
        if not isinstance(value, dict) or key not in value:
            return default
        value = value[key]
    return value


def _pt_write(state, path, value):
    keys = _pt_path(path).split(".")
    if any(not key for key in keys) or len(keys) > 48:
        raise ValueError("请填写完整的变量路径。")
    cursor = state
    for key in keys[:-1]:
        if key not in cursor:
            cursor[key] = {}
        if not isinstance(cursor[key], dict):
            raise ValueError("变量路径经过了已有的数值或列表：" + str(path))
        cursor = cursor[key]
    cursor[keys[-1]] = deepcopy(value)


@lru_cache(maxsize=12)
def _pt_raw_save(path, stamp, size):
    return _read_latest_stat_data(Path(path), size) or {}


def _pt_local(service, pid):
    return load_protagonist(pid, protagonists_dir=service.protagonists_dir)


def _pt_mount(service, mount):
    state = {"stat_data": {}, "decisions": {}, "rumors": {}}
    if not mount:
        return state
    if mount.startswith("save:"):
        key = mount[5:]
        config = getattr(getattr(service, "dossiers", None), "protocol_config", None)
        chats_dir = get_source_paths(config).get("chats_dir")
        if not chats_dir:
            raise ValueError("当前没有配置酒馆存档。")
        row = next((r for r in discover_tavern_save_protagonists(config) if r["save_id"] == key), None)
        if row is None:
            raise ValueError("找不到选定的酒馆存档。")
        path = next((p for p in chat_files(chats_dir) if chat_save_id(p, chats_dir) == key), None)
        if path is None:
            raise ValueError("选定的酒馆存档已移走。")
        path = filesystem_path(path)
        st = path.stat()
        state["stat_data"] = deepcopy(_pt_raw_save(str(path), st.st_mtime_ns, st.st_size))
        state["name"] = row["name"]
        if row.get("has_stat_data"):
            _pt_write(state, "lifeTier", row["life_tier"])
            _pt_write(state, "level", row["level"])
        if row.get("current_location"):
            _pt_write(state, "location", row["current_location"])
    elif mount.startswith("local:"):
        row = _pt_local(service, mount[6:])
        start = row.get("custom_start") or {}
        state.update(name=row["name"], decisions={r["topic"]: r.get("decision") for r in row.get("decision_ledger", [])
                                                  if r.get("status") == "confirmed" and r.get("decision")},
                     rumors={r["id"]: r.get("state") for r in row.get("rumor_pool", [])})
        for key, value in (("lifeTier", row.get("life_tier")), ("level", start.get("level")),
                           ("location", start.get("start_location")), ("stat_data.主角.金钱", start.get("money")),
                           ("stat_data.主角.属性", start.get("attributes"))):
            if value is not None:
                _pt_write(state, key, value)
        for key, field in [("背包", "items"), ("技能", "skills"), ("装备", "equipments"), ("资产", "assets")]:
            _pt_write(state, "stat_data.主角." + key, {r["name"]: r for r in start.get(field) or []
                                                      if isinstance(r, dict) and r.get("name")})
        _pt_write(state, "relations", {r["name"]: {**r, **({"好感度": r["affinity"]} if "affinity" in r else {})}
                                       for r in start.get("partners") or [] if r.get("name")})
    else:
        raise ValueError("请从列表选择存档或编辑中主控。")
    return state


def playtest_catalog(service):
    catalog = event_catalog(service.dossiers.dossiers_dir, port=service.port, source_dlc=service.source_dlc_path)
    chains, mounts = [], []
    for row in catalog["events"]:
        cid = row["id"] if row["kind"] == "tavern" else "event:" + row["id"] + ":" + row["branchId"]
        mode = "inspector" if row["kind"] == "tavern" or not row.get("hasGraph") else "interactive"
        chains.append({"id": cid, "title": row["title"] + (" · " + row["branch"] if row.get("branch") else ""),
                       "kind": row["kind"], "sourceLabel": row["sourceLabel"], "mode": mode})
    for group in _pt_groups(service, catalog["events"]).values():
        chains.append({**group, "mode": "inspector"})
    for row in list_protagonists(protagonists_dir=service.protagonists_dir):
        pid = row["protagonist_id"]
        record = _pt_local(service, pid)
        mounts.append({"id": "local:"+pid, "title": row["name"], "kind": "local", "level": row["level"], "lifeTier": row["life_tier"]})
        if (record.get("opening") or {}).get("arc_beats"):
            chains.append({"id": "arc:"+pid, "title": row["name"]+" · 主线骨架", "kind": "arc",
                           "sourceLabel": "主控档案", "mode": "interactive"})
        for rumor in record.get("rumor_pool") or []:
            if isinstance(rumor, dict) and isinstance(rumor.get("event_graph"), dict) and rumor["event_graph"].get("nodes"):
                chains.append({"id": "rumor:"+pid+":"+rumor["id"], "title": rumor["title"], "kind": "rumor",
                               "sourceLabel": row["name"], "mode": "interactive"})
    config = getattr(getattr(service, "dossiers", None), "protocol_config", None)
    for row in discover_tavern_save_protagonists(config):
        mounts.append({"id": "save:"+row["save_id"], "title": row["name"], "kind": "save", "level": row["level"],
                       "lifeTier": row["life_tier"], "location": row.get("current_location", "")})
    interactive = [r for r in chains if r.get("mode") == "interactive"]
    if interactive:
        preferred = interactive[0]["id"]
    else:
        candidates = []
        for row in chains:
            if row["kind"] == "tavern":
                try:
                    g = _pt_graph(service, {"chainId": row["id"]})
                except (ValueError, FileNotFoundError, OSError):
                    continue
                edges = g.get("edges") or []
                verified = sum(1 for e in edges if "unverified" not in json.dumps(e.get("conditions") or [], ensure_ascii=False))
                candidates.append((verified, len(edges), row["id"]))
        preferred = max(candidates)[2] if candidates else (chains[0]["id"] if chains else "")
    saves = [r for r in mounts if r["kind"] == "save"]
    best = max(saves, key=lambda r: r.get("level") or 0, default=None)
    return {"chains": chains, "mounts": mounts, "recommendedChainId": preferred,
            "recommendedMountId": best["id"] if best else (mounts[0]["id"] if mounts else "")}


def _pt_hero_chain(service, cid):
    kind, pid, *rest = cid.split(":", 2)
    record = _pt_local(service, pid)
    if kind == "rumor":
        row = next((r for r in record.get("rumor_pool") or [] if rest and r["id"] == rest[0]), None)
        if row is None:
            raise ValueError("找不到所选风闻。")
        if isinstance(row.get("event_graph"), dict) and row["event_graph"].get("nodes"):
            return deepcopy(row["event_graph"])
        raise ValueError("该条风闻未挂载结构化事件图，请在「主控档案」中直接调整慢燃风闻阶段。")
    beats = (record.get("opening") or {}).get("arc_beats") or []
    nodes, edges = [], []
    for i, beat in enumerate(beats):
        nodes.append({**beat, "summary": " · ".join(filter(None, [beat.get("goal"), beat.get("hooks")])),
                      "kind": "end" if i == len(beats) - 1 else "checkpoint"})
        if i:
            edges.append({"from": beats[i - 1]["id"], "to": beat["id"], "label": beat["title"]})
    return {"title": record["name"] + " · 主线骨架", "nodes": nodes, "edges": edges}


def _pt_graph(service, args):
    if isinstance(args.get("graph"), dict):
        return deepcopy(args["graph"])
    cid = str(args.get("chainId") or "")
    if cid.startswith("chain:"):
        catalog = event_catalog(service.dossiers.dossiers_dir,port=service.port,source_dlc=service.source_dlc_path)
        group = _pt_groups(service,catalog["events"]).get(cid)
        if group is None:
            raise ValueError("这组事件已变化，请重新从目录选择。")
        return _pt_join(service,group)
    if cid.startswith(("rumor:", "arc:")):
        return _pt_hero_chain(service, cid)
    if cid.startswith("event:"):
        _, did, bid = cid.split(":", 2)
        dossier = load_dossier(did, dossiers_dir=service.dossiers.dossiers_dir)
        direction = dossier if bid == "main" else (dossier.get("branches") or {}).get(bid)
        if not isinstance(direction, dict):
            raise ValueError("找不到所选事件方向。")
        graph = _event_graph(direction)
        if graph:
            return deepcopy(graph)
        body = direction.get("formal_markdown") or direction.get("manuscript") or (direction.get("worldbook_fields") or {}).get("content") or ""
        return _pt_installed(dossier.get("name") or "本地事件", str(body))
    if not cid.startswith(("primary_dlc:", "official_worldbook:", "bound_worldbook:", "char_archive_book:")):
        raise ValueError("请先选择事件链或主控风闻。")
    entry = _pt_entry(service,cid)
    return _pt_installed(entry.get("comment") or cid, entry.get("content") or "")

def _pt_section_summary(section):
    lines = []
    for item in section.get("fields", []):
        if item.get("label") in ("名称", "后处理"):
            continue
        for line in (item.get("text") or "").splitlines():
            if line.strip(" ：:") not in ("", "后处理", "JSON Patch"):
                lines.append(line)
    return "\n".join(lines)[:1200]


def _pt_signal(name, absent=False):
    return {"kind": "signal", "value": name, "operator": "absent" if absent else "includes"}


_PT_DIALOGUE_QUOTE_RE = re.compile(
    r"""^[「『“‘"'（(]|["'”’」』]$|[:：]\s*[「『“‘"']"""
)
_PT_NARRATIVE_SENTENCE_RE = re.compile(
    r"[。？！?!…]|——|(?:^|[\s，,])(?:你需要|请引导|事件已失效|必须在|如果玩家|当玩家|在出发前|在玩家|玩家在)|"
    r"<UpdateVariable|JSON\s*Patch|<%|%>|\{\{|\}\}|[{}]"
)
_PT_GENERIC_BLOCK_TITLES = {"事件叙述", "说明", "阶段目标", "后处理", "剧情", "正文", "内容", "触发条件", "互动", "对话冲击"}
_PT_EXPLICIT_HEADING_RE = re.compile(
    r"(?m)^[ \t]*(?:"
    r"#{1,4}[ \t]+([^\r\n]+)"
    r"|【([^【】\r\n]{2,28})】[ \t]*$"
    r"|(?:阶段|分幕|场景|幕名|事件名称|名称|标题)[ \t]*[:：][ \t]*([^\r\n]+)"
    r")[ \t]*$"
)


def _is_clean_block_title(text):
    """严格判定文本是否为结构化分幕标题：排除引号对白、长叙述句与系统指令。"""
    if not isinstance(text, str):
        return False
    clean = re.sub(r"\s+", " ", text).strip().strip("#*-").strip()
    if not clean or len(clean) < 2 or len(clean) > 28:
        return False
    if clean in _PT_GENERIC_BLOCK_TITLES:
        return False
    if _PT_DIALOGUE_QUOTE_RE.search(clean):
        return False
    if _PT_NARRATIVE_SENTENCE_RE.search(clean):
        return False
    if clean.count("，") + clean.count(",") >= 2:
        return False
    return True


def _pt_guard_stage_title(guards):
    """从静态解析出的门控条件里提取显式阶段名（如 stat_data.事件.阶段 == '双王的宣告'）。"""
    def walk(node):
        if isinstance(node, list):
            for item in node:
                found = walk(item)
                if found:
                    return found
        elif isinstance(node, dict):
            if "not" in node:
                return None
            if "conditions" in node:
                return walk(node["conditions"])
            path = str(node.get("target_path") or node.get("path") or "")
            op = node.get("operator") or node.get("op") or ""
            val = node.get("value")
            if (
                op in ("==", "===")
                and isinstance(val, str)
                and val.strip()
                and (path.endswith(".阶段") or path.endswith(".stage") or path.endswith(".phase") or path in ("阶段", "stage", "phase"))
            ):
                cand = val.strip()
                if _is_clean_block_title(cand):
                    return cand
        return None
    return walk(guards)


def _pt_block_title(block_body, sec, guards, index):
    """只认结构化标题头或门控阶段名，绝不把正文引号对白或长叙述句当成分幕标题。"""
    for field in sec.get("fields", []):
        if field.get("label") in ("阶段", "名称") and _is_clean_block_title(field.get("text")):
            return field["text"].strip()
    cp = re.search(r"<!--\s*checkPoint\s*:\s*([^<>]+?)\s*-->", block_body, re.I)
    if cp and _is_clean_block_title(cp.group(1)):
        return cp.group(1).strip()
    for match in _PT_EXPLICIT_HEADING_RE.finditer(block_body):
        cand = next((g for g in match.groups() if g), "")
        if _is_clean_block_title(cand):
            return cand.strip()
    guard_stage = _pt_guard_stage_title(guards)
    if guard_stage:
        return guard_stage
    sec_title = sec.get("title")
    if _is_clean_block_title(sec_title) and not re.fullmatch(r"阶段\s*\d+", str(sec_title).strip()):
        return str(sec_title).strip()
    return f"原文分幕 {index + 1}"


def _pt_installed(title, source):
    return deepcopy(_pt_installed_cached(title, source))


@lru_cache(maxsize=36)
def _pt_installed_cached(title, source):
    """轨 2：现装手写 EJS 事件统一走诚实只读存档条件核查，不做任何特定 DLC 正则特化。"""
    title = re.sub(r"^(?:\[[^\]]+\])+", "", title).strip() or title
    sections = event_reading_sections(source)
    blocks = list(re.finditer(r"<event\b[^>]*>([\s\S]*?)</event\s*>", source, re.I))
    nodes = [{"id": "entry", "title": title, "summary": "对照当前挂载存档与上方临时条件，逐幕只读核查各 <event> 分幕的静态骨架与触发条件。"}]
    edges = []
    scopes = _pt_block_scopes(source)
    partial = False
    for i, block in enumerate(blocks):
        text = event_reading_sections(block.group(0))
        sec = text[0] if text else {}
        guards = scopes[i] if i < len(scopes) else [_PT_UNKNOWN_GATE]
        node_title = _pt_block_title(block[1], sec, guards, i)
        nid = "section_" + str(i + 1)
        field_labels = list(dict.fromkeys(
            str(f.get("label") or "").strip()
            for f in sec.get("fields", [])
            if str(f.get("label") or "").strip() and f.get("label") not in ("名称", "后处理")
        ))[:6]
        signal_writes = []
        for patch in sec.get("signalPatches") or []:
            code_s = str(patch.get("code") or "")
            vals = re.findall(r'"value"\s*:\s*"([^"]+)"', code_s)
            if vals:
                signal_writes.extend(vals)
            elif patch.get("condition"):
                signal_writes.append(str(patch["condition"])[:48])
        skeleton = {
            "fieldLabels": field_labels,
            "signalWrites": list(dict.fromkeys(signal_writes))[:5],
            "hasEventTag": True,
        }
        nodes.append({"id": nid, "title": node_title, "summary": _pt_section_summary(sec), "kind": "end", "skeleton": skeleton})
        partial |= any("unverified" in json.dumps(g, ensure_ascii=False) for g in guards)
        edges.append({"from": "entry", "to": nid, "conditions": guards})
    if not blocks:
        nodes[0]["summary"] = "\n".join(_pt_section_summary(s) for s in sections)[:2000]
    notes = []
    if not blocks:
        notes.append("本条目为现装手写只读条目，未划分标准 <event> 分幕；已展示静态可读摘要，不伪造状态机推演。")
    elif partial:
        notes.append("本条目为现装手写 EJS 只读事件，含动态脚本；下方已展示静态可读骨架与已提取触发条件，动态判定部分不强行模拟推演。")
    else:
        notes.append("本条目为现装手写 EJS 只读事件；已提取全部 <event> 分幕的静态可读骨架与触发条件，并与当前挂载存档逐条对照。")
    return {"title": title, "nodes": nodes, "edges": edges, "partial": partial or not blocks,
            "notes": notes, "documentary": True, "mode": "inspector", "eventStructure": "handwritten_ejs"}


_PT_OPS = {">":operator.gt,">=":operator.ge,"<":operator.lt,"<=":operator.le,
           "==":operator.eq,"!=":operator.ne}
_PT_OP_NAMES = {"gte":">=","lte":"<=","gt":">","lt":"<","eq":"==","equals":"==","=":"==","===":"==",
                "ne":"!=","!==":"!=","contains":"includes","has":"includes","not_contains":"absent"}
_PT_FIELDS = {"signal":"signals","location":"location","time":"time","keyword":"keywords","item":"stat_data.主角.背包",
              "npc_present":"relations","stat_expr":"level","life_tier":"lifeTier","tier":"lifeTier","level":"level"}


def _pt_expr(text):
    text = text.strip()
    if not text:
        return True
    if text.lower() in ("true","false"):
        return text.lower()=="true"
    if len(text)>4096:
        return {"kind":"unverified","value":"条件较长，请核对原文。"}
    # Split boolean operators only at the top level, outside quotes.
    for token in ("||","&&"):
        start, quote, depth, parts = 0, "", 0, []
        for i,ch in enumerate(text):
            if quote:
                if ch == quote and (i==0 or text[i-1]!="\\"):
                    quote = ""
            elif ch in "'\"":
                quote = ch
            elif ch=="(":
                depth += 1
            elif ch==")":
                depth -= 1
            elif depth==0 and text.startswith(token,i):
                parts.append(text[start:i]); start = i+2
        if parts:
            return {"logic":"OR" if token=="||" else "AND","conditions":[_pt_expr(x) for x in [*parts,text[start:]]]}
    if text.startswith("(") and text.endswith(")"):
        return _pt_expr(text[1:-1])
    if text.startswith("!"):
        return {"not":_pt_expr(text[1:])}
    text = re.sub(
        r"(?:Number\(|String\()?(?:getMessageVar|getvar|getVar|readVar)\(\s*(['\"])([\w.·-]+)\1\s*(?:,\s*(?:\{\s*defaults:\s*(?:-?\d+(?:\.\d+)?|true|false|null|''|\"\"|\[\]|\{\})\s*\}|(?:-?\d+(?:\.\d+)?|true|false|null|''|\"\"|\[\]|\{\})))?\s*\)\)?",
        r"\2",
        text,
    )
    sig = re.fullmatch(r"(?:eventSignals|signals|stat_data\.事件\.信号)\.includes\(\s*(['\"])(.+?)\1\s*\)|(?:signal|信号)[:：]\s*(.+)",text)
    if sig:
        return _pt_signal(sig[2] or sig[3])
    inc = re.fullmatch(r"([\w.·-]+)\.includes\(\s*(['\"])(.+?)\2\s*\)", text)
    if inc:
        return {"path": inc[1], "operator": "includes", "value": inc[3]}
    parts = re.fullmatch(r"([\w.·-]+)\s*(===|!==|>=|<=|==|!=|=|>|<)\s*(.+)",text)
    if parts:
        val = parts[3].strip()
        try:
            val = ast.literal_eval(val) if val not in ("true","false","null") else json.loads(val)
        except (ValueError,SyntaxError):
            if not re.fullmatch(r"[\w·-]+",val):
                return {"kind":"unverified","value":text}
        return {"path":parts[1],"operator":parts[2],"value":val}
    return {"kind":"unverified","value":text}


def _pt_check(cond, state, depth=0):
    """Return (True / False / unknown, specific evidence)."""
    if depth>32:
        return None, ["条件嵌套过深，需核对原文"]
    if isinstance(cond,str):
        if cond.count("(")>45 or cond.count("!")>45:
            return None, ["条件嵌套过深，需核对原文"]
        cond = _pt_expr(cond)
    if cond is None or isinstance(cond,bool):
        return (False,["条件为假"]) if cond is False else (True,[])
    if isinstance(cond,list):
        cond = {"conditions":cond}
    if not isinstance(cond,dict):
        return None, ["条件写法需核对"]
    if "not" in cond:
        result, reasons = _pt_check(cond["not"], state, depth+1)
        return (None,reasons) if result is None else ((False,["需排除「"+_pt_constraint(cond["not"])+"」"]) if result else (True,[]))
    if "conditions" in cond:
        values = [_pt_check(c,state,depth+1) for c in cond["conditions"]]
        if not values:
            return True,[]
        outcomes = [r for r,_ in values]
        if str(cond.get("logic","AND")).upper()=="OR":
            flag = True if True in outcomes else None if None in outcomes else False
        else:
            flag = False if False in outcomes else None if None in outcomes else True
        return flag, [] if flag else [msg for ok, reasons in values if not ok for msg in reasons]
    kind = cond.get("kind") or ""
    if kind=="custom_js":
        return _pt_check(cond.get("raw_expr") or {"kind":"unverified","value":"空白手写条件"}, state,depth+1)
    if kind=="unverified":
        expr = str(cond.get("value","")).replace("stat_data.","")
        return None, ["需核对原文："+expr]
    path = cond.get("target_path") or cond.get("path") or _PT_FIELDS.get(kind)
    if not path:
        return None, ["条件没有可辨认的变量路径"]
    want = cond.get("value")
    raw_op = cond.get("operator") or cond.get("op")
    op = _PT_OP_NAMES.get(raw_op, raw_op) or ("includes" if kind in ("signal","location","time","keyword","item","npc_present") else "==")
    raw = _pt_read(state, path, _PT_MISSING)
    if kind == "keyword":
        if raw is _PT_MISSING or raw is None:
            return True, []
        label = str(cond.get("label") or "世界书触发关键词")
        if isinstance(raw, str):
            flag = str(want) in raw
        elif isinstance(raw, (list, tuple, set, dict)):
            flag = want in raw
        else:
            flag = False
        if op == "absent":
            flag = not flag
        if flag:
            return True, []
        return False, [f"{label} 需{_pt_symbols(op)} {_pt_value_label(want)}（当前：{_pt_value_label(raw)[:72]}）"]
    if raw is _PT_MISSING and "default" in cond:
        raw = cond["default"]
    if op == "is_list":
        return (True, []) if isinstance(raw, list) else (False, [f"「{_pt_path_label(path)}」须记录为清单"])
    if op in ("truthy", "missing", "present"):
        flag = (
            (raw is _PT_MISSING or raw is None) if op == "missing"
            else (raw is not _PT_MISSING and raw is not None) if op == "present"
            else (raw is not _PT_MISSING and raw is not None and (isinstance(raw, (dict, list)) or bool(raw)))
        )
        return (True, []) if flag else (False, [f"「{_pt_path_label(path)}」需{_pt_symbols(op)}"])
    if raw is _PT_MISSING and cond.get("js_read"):
        if want is None:
            if op == "==":
                return True, []
            if op == "!=":
                return False, [f"「{_pt_path_label(path)}」尚未记录，需已记录非空值"]
        if op == "!=":
            return True, []
        return False, [f"「{_pt_path_label(path)}」尚未记录，需{_pt_symbols(op)}{_pt_value_label(want)}"]
    if raw is _PT_MISSING and kind == "signal":
        raw = []
    label = str(cond.get("label") or _pt_path_label(path))
    if raw is _PT_MISSING:
        return False, [f"缺少「{label}」的记录，需{_pt_symbols(op)} {_pt_value_label(want)}"]
    if op in ("includes", "absent"):
        if not isinstance(raw, (dict, list, tuple, str)) or isinstance(raw, str) and not isinstance(want, str):
            return False, [f"{label} 无法检查是否包含 {want}"]
        flag = want in raw
        flag = (not flag) if op == "absent" else flag
    elif op in _PT_OPS:
        actual = raw
        if _pt_path(path) == _PT_ALIASES["lifeTier"] and not isinstance(actual, (int, float)):
            actual = parse_life_tier(actual)
        if op in (">", ">=", "<", "<=") or isinstance(raw, (float, int)) and not isinstance(raw, bool) and isinstance(want, str):
            try:
                actual, want = float(actual), float(want)
            except (TypeError, ValueError, OverflowError):
                return False, [f"{label} 的值 {raw} 无法按数值与 {want} 比较"]
        flag = _PT_OPS[op](actual, want)
    else:
        return None, [f"需核对 {label} 的比较方式 {op}"]
    if flag:
        return True, []
    if kind == "signal" or _pt_path(path) == _PT_ALIASES["signals"] and op in ("includes", "absent"):
        return False, ["尚缺信号「" + str(want) + "」" if op == "includes" else "本局已写入「" + str(want) + "」，此分支要求该信号尚未出现"]
    expected = str(int(want)) if isinstance(want, float) and want.is_integer() else _pt_value_label(want)
    return False, [f"{label} 需{_pt_symbols(op)} {expected}（当前：{_pt_value_label(raw)[:72]}）"]


def _pt_conditions(row):
    result = []
    for key in ("condition","exit_condition"):
        if row.get(key) not in ("",None):
            result.append(row[key])
    if row.get("conditions"):
        result.append({"logic":row.get("logic","AND"), "conditions":row["conditions"]})
    result.extend(_pt_signal(s) for s in _pt_names(row.get("signal_wait") or row.get("requires_signals")))
    return result


def _pt_names(value):
    if isinstance(value,list):
        return [s for s in value if isinstance(s,str) and s]
    return [value] if isinstance(value,str) and value else []


def _pt_prepare(graph):
    nodes, edges = {}, []
    sources = graph.get("nodes") or []
    if len(sources)>1500 or len(graph.get("edges") or [])>10000:
        raise ValueError("这条事件链超出单次试跑容量。")
    for n in sources:
        if not isinstance(n,dict) or not isinstance(n.get("id"),str) or n["id"] in nodes:
            raise ValueError("每个节点都需要唯一的文字编号。")
        nodes[n["id"]] = n
    if not nodes:
        raise ValueError("事件中尚无可试跑的节点。")
    entry = graph.get("entry") or graph.get("entry_id") or next((k for k,n in nodes.items() if n.get("kind")=="entry"),next(iter(nodes)))
    if entry not in nodes:
        raise ValueError("事件链声明的入口不存在。")
    raw_edges = list(graph.get("edges") or [])
    for nid,n in list(nodes.items()):
        if n.get("exit_ramp") and not any(e.get("from")==nid and e.get("kind")=="exit" for e in raw_edges):
            target = "__exit_"+nid
            while target in nodes:
                target += "_"
            nodes[target] = {"id":target,"title":"退出此线","summary":str(n["exit_ramp"]),"kind":"end"}
            raw_edges.append({"from":nid,"to":target,"label":str(n["exit_ramp"]),"kind":"exit"})
    ids = set()
    for i,ed in enumerate(raw_edges,1):
        eid = ed.get("id") or f"e{i}"
        if not isinstance(eid,str) or eid in ids:
            raise ValueError("每条分支都需要唯一的文字编号。")
        ids.add(eid)
        edges.append({**ed,"id":eid})
    return entry,nodes,edges


def _pt_effects(row,state,graph):
    _pt_patches(state,row.get("patches") or [])
    for path,value in (row.get("writes") or {}).items():
        _pt_write(state,path,value)
    for dst,src in (row.get("copy_fields") or {}).items():
        val = _pt_read(state,src,_PT_MISSING)
        if val is not _PT_MISSING:
            _pt_write(state,dst,val)
    names = _pt_names(row.get("signal_emit") or row.get("emit_signals"))
    if names:
        namespace = graph.get("namespace") or "signals"
        current = _pt_read(state,namespace,[])
        if not isinstance(current,list):
            raise ValueError("信号路径当前不是列表，无法演练写入。")
        _pt_write(state,namespace,list(dict.fromkeys([*current,*names])))
        if namespace not in ("signals",_PT_ALIASES["signals"]):
            _pt_write(state,"signals",_pt_read(state,namespace))


def _pt_summary(row):
    return {"id":row["id"],"title":row.get("title") or row["id"],
            "summary":row.get("summary") or " · ".join(str(row.get(k) or "") for k in ("cue","fact","outcome","text") if row.get(k))[:1800]}


def _pt_reach(starts, adjacency):
    pending, seen = list(starts),set()
    while pending:
        v = pending.pop()
        if v not in seen:
            seen.add(v)
            pending.extend(adjacency[v])
    return seen


def _pt_components(adjacency,reverse):
    """Iterative Kosaraju. Reject a closed cycle only after checking all its exits."""
    order, visited = [],set()
    for nid in adjacency:
        stack = [(nid,False)]
        while stack:
            u,leaving = stack.pop()
            if leaving:
                order.append(u)
            elif u not in visited:
                visited.add(u)
                stack.append((u,True))
                stack.extend((v,False) for v in adjacency[u] if v not in visited)
    visited.clear()
    for nid in reversed(order):
        if nid in visited:
            continue
        stack, group = [nid],set()
        while stack:
            u = stack.pop()
            if u not in visited:
                group.add(u); visited.add(u); stack.extend(reverse[u])
        yield group


def _pt_signal_tests(condition):
    if isinstance(condition,str):
        condition = _pt_expr(condition)
    if isinstance(condition,list):
        for c in condition:
            yield from _pt_signal_tests(c)
    elif isinstance(condition,dict):
        if condition.get("kind")=="signal" and isinstance(condition.get("value"),str):
            yield condition["value"]
        elif _pt_path(condition.get("path",""))==_PT_ALIASES["signals"] and isinstance(condition.get("value"),str):
            yield condition["value"]
        for k in ("conditions","not"):
            if k in condition:
                yield from _pt_signal_tests(condition[k])


def _pt_lint(graph,entry,nodes,edges,state):
    issues = []
    def add(code,title,detail,nid,level="warning"):
        issues.append({"code":code,"level":level,"title":title,"detail":detail,"nodeId":nid})
    adj, rev = {k:[] for k in nodes},{k:[] for k in nodes}
    for ed in edges:
        src, dst = ed.get("from"),ed.get("to")
        if src in nodes and dst in nodes:
            adj[src].append(dst); rev[dst].append(src)
        else:
            add("broken_edge","分支指向缺失节点",f"{src} → {dst}",src or "","error")
    seen = _pt_reach([entry],adj)
    for k in nodes.keys()-seen:
        add("unreachable","从入口无法抵达",nodes[k].get("title") or k,k,"error")
    if not graph.get("partial") and not graph.get("documentary"):
        for group in _pt_components(adj,rev):
            if (len(group)>1 or any(u in adj[u] for u in group)) and not any(
                    v not in group for u in group for v in adj[u]) and not any(nodes[u].get("kind")=="end" for u in group):
                labels = [nodes[k].get("title") or k for k in nodes if k in group]
                add("dead_loop","循环没有出口"," → ".join(labels),next(k for k in nodes if k in group),"error")
        for k,n in nodes.items():
            if rev[k] and not adj[k] and n.get("kind") not in ("end","exit","terminal","ending") and not n.get("terminal"):
                add("missing_exit","节点缺少后续或退路",f"「{n.get('title') or k}」收到前序分支，但没有下一步、自由退场或明确结局。",k)
    gate = graph.get("lazy_gate") or {}
    if gate and gate.get("enabled",True):
        outcome, missing = _pt_check(gate,state)
        if not outcome:
            add("unverified" if outcome is None else "blocked","入口条件待核对" if outcome is None else "当前状态无法入场","；".join(missing),entry)
    emitted, waited = {},{}
    for i,row in [*nodes.items(),*((ed.get("from",""),ed) for ed in edges)]:
        for patch in row.get("patches") or []:
            if patch.get("path")=="/事件/信号/-" and isinstance(patch.get("value"),str):
                emitted[patch["value"]] = i
        for s in _pt_names(row.get("signal_emit") or row.get("emit_signals")):
            emitted[s] = i
        conditions = _pt_conditions(row)
        for s in _pt_signal_tests(conditions):
            waited[s] = i
    for s in _pt_signal_tests(gate if gate.get("enabled",True) else {}):
        waited[s] = entry
    if not graph.get("partial") and not graph.get("documentary"):
        for s in sorted(waited.keys()-emitted.keys()):
            add("dangling_signal","链内没有发出此信号","等待「"+s+"」，在已解析节点中未见写入端，也可由外部事件提供。",waited[s])
        for s in sorted(emitted.keys()-waited.keys()):
            add("dangling_signal","链内没有消费此信号","写入「"+s+"」，在已解析节点中未见接收端，可核对是否供别的事件使用。",emitted[s])
    return issues


def _pt_collect_keywords(cond):
    if isinstance(cond, list):
        for item in cond:
            yield from _pt_collect_keywords(item)
    elif isinstance(cond, dict):
        if cond.get("kind") == "keyword" and cond.get("value"):
            yield str(cond["value"])
        if "not" in cond:
            yield from _pt_collect_keywords(cond["not"])
        if "conditions" in cond:
            yield from _pt_collect_keywords(cond["conditions"])


def _pt_visible(state, watched):
    rel = _pt_read(state,"relations",{})
    return {"name":state.get("name",""),"level":_pt_read(state,"level"),"lifeTier":_pt_read(state,"lifeTier"),
            "location":_pt_read(state,"location",""),"signals":_pt_read(state,"signals",[]),
            "relations":{k:{field:row[field] for field in ("好感度","在场","关系","生命层级") if field in row}
                         for k,row in rel.items() if isinstance(row,dict) and not k.startswith(("$","__"))} if isinstance(rel,dict) else {},
            "variables":{p:_pt_read(state,p) for p in sorted(watched) if _pt_read(state,p,_PT_MISSING) is not _PT_MISSING},
            "rumors":state["rumors"],"decisions":state["decisions"],"time":_pt_read(state,"time","")}


def _pt_run(service, args, step):
    graph = _pt_graph(service, args)
    entry, nodes, edges = _pt_prepare(graph)
    is_inspector = bool(graph.get("documentary") or graph.get("mode") == "inspector")
    mode = "inspector" if is_inspector else "interactive"
    event_structure = graph.get("eventStructure") or ("handwritten_ejs" if is_inspector else "structured_graph")
    mode_label = "现装手写 EJS 只读事件 · 静态骨架与触发条件核查" if is_inspector else "结构化事件图 · 可交互分支试跑"
    state = _pt_mount(service, str(args.get("mountId") or ""))
    for p, v in (graph.get("defaults") or {}).items():
        if _pt_read(state, p, _PT_MISSING) is _PT_MISSING:
            _pt_write(state, p, v)
    overrides = args.get("overrides") or {}
    if not isinstance(overrides, dict) or len(overrides) > 256:
        raise ValueError("临时变量应为路径与值组成的对象，最多 256 项。")
    for path, value in overrides.items():
        _pt_write(state, path, value)
    if graph.get("namespace") and graph["namespace"] not in ("signals", _PT_ALIASES["signals"]):
        _pt_write(state, "signals", _pt_read(state, graph["namespace"], []))
    findings = _pt_lint(graph, entry, nodes, edges, state)

    gate = graph.get("lazy_gate") or {}
    gate_checks = [gate] if gate.get("conditions") and gate.get("enabled", True) else []
    entry_checks = [*gate_checks, *_pt_conditions(nodes[entry])]
    gate_ok, gate_missing = _pt_check(entry_checks, state)

    run_notes = list(graph.get("notes") or [])
    if "keywords" not in overrides and _pt_read(state, "keywords", _PT_MISSING) is _PT_MISSING:
        assumed_kws = list(dict.fromkeys(_pt_collect_keywords(entry_checks)))
        for kw in assumed_kws:
            run_notes.append(f"已假定触发世界书关键词「{kw}」（可在「临时调整试跑条件」填写 keywords = [] 测试未命中关键词场景）。")

    watched = set(overrides)
    for row in [*nodes.values(), *edges]:
        for cond in _pt_paths(_pt_conditions(row)):
            if _pt_read(state, cond, _PT_MISSING) is not _PT_MISSING and not isinstance(_pt_read(state, cond), (dict, list)):
                watched.add(cond)

    outgoing = {nid: [] for nid in nodes}
    for ed in edges:
        if ed.get("from") in outgoing and ed.get("to") in nodes:
            outgoing[ed["from"]].append(ed)

    # 轨 2：现装第三方手写 EJS 事件统一走诚实只读存档条件核查器
    if is_inspector:
        if step and args.get("command", "advance") == "advance":
            raise ValueError("现装手写 EJS 事件仅支持只读存档条件核查，不支持交互式状态机推演。")
        sections = []
        for ed in outgoing[entry]:
            dst = nodes[ed["to"]]
            conds = _pt_conditions(ed)
            ok, miss = _pt_check(conds, state)
            if ok is True:
                status, status_label = "matched", "当前存档已满足"
            elif ok is None:
                status, status_label = "dynamic", "含动态脚本，已展示静态可读骨架与触发条件"
            else:
                status, status_label = "unmatched", "当前存档未满足"
            base_skeleton = dst.get("skeleton") if isinstance(dst.get("skeleton"), dict) else {}
            sections.append({
                "id": ed["to"],
                "title": ed.get("label") or dst.get("title") or ed["to"],
                "summary": _pt_summary(dst)["summary"],
                "status": status,
                "statusLabel": status_label,
                "available": bool(ok is True),
                "unknown": ok is None,
                "missing": list(dict.fromkeys(miss)),
                "conditions": [_pt_constraint(c) for c in conds],
                "staticSkeleton": {
                    "fieldLabels": list(base_skeleton.get("fieldLabels") or []),
                    "signalWrites": list(base_skeleton.get("signalWrites") or []),
                    "hasDynamicScript": status == "dynamic",
                },
                "sourceRef": dst.get("sourceRef") or "",
            })
        if not sections:
            sections.append({
                "id": entry,
                "title": nodes[entry].get("title") or "原文摘要",
                "summary": _pt_summary(nodes[entry])["summary"],
                "status": "dynamic",
                "statusLabel": "含动态脚本，已展示静态可读骨架与触发条件",
                "available": False,
                "unknown": True,
                "missing": ["该条目未划分标准 <event> 分幕，已展示静态可读摘要。"],
                "conditions": [],
                "staticSkeleton": {"fieldLabels": [], "signalWrites": [], "hasDynamicScript": True},
                "sourceRef": "",
            })
        inspector_summary = {
            "total": len(sections),
            "matched": sum(1 for s in sections if s["status"] == "matched"),
            "unmatched": sum(1 for s in sections if s["status"] == "unmatched"),
            "dynamic": sum(1 for s in sections if s["status"] == "dynamic"),
        }
        if inspector_summary["dynamic"] > 0:
            mode_label = "含动态脚本，已展示静态可读骨架与触发条件"
        return {
            "title": graph.get("title") or "事件条件核查",
            "mode": mode,
            "modeLabel": mode_label,
            "eventStructure": event_structure,
            "documentary": True,
            "current": _pt_summary(nodes[entry]),
            "state": _pt_visible(state, watched),
            "branches": [],
            "sections": sections,
            "inspectorSummary": inspector_summary,
            "history": [],
            "trail": [_pt_summary(nodes[entry])],
            "findings": findings,
            "notes": run_notes,
            "entryReady": bool(gate_ok),
            "entryMissing": gate_missing,
        }

    # 轨 1：结构化 event_graph / 主控主线骨架 完整交互式状态机推演
    history = args.get("history") or []
    if not isinstance(history, list) or len(history) > 512 or any(not isinstance(x, str) for x in history):
        raise ValueError("试跑轨迹格式不正确，或超过了 512 步。")
    history = list(history) if step else []
    if step:
        command = args.get("command", "advance")
        if command == "advance":
            if not isinstance(args.get("branchId"), str):
                raise ValueError("请先选择一步分支。")
            history.append(args["branchId"])
        elif command == "reset":
            history = []
        elif command == "back":
            history = history[:-1]
        else:
            raise ValueError("未知的推演动作。")

    current = entry
    trail = [_pt_summary(nodes[current])]

    def apply(row):
        _pt_effects(row, state, graph)
        watched.update(_pt_path(p["path"].removesuffix("/-")) for p in row.get("patches") or [])
        watched.update(row.get("writes") or {})
        watched.update(row.get("copy_fields") or {})

    if gate_ok:
        apply(nodes[entry])

    def choices():
        result = []
        for ed in outgoing[current]:
            dst = nodes[ed["to"]]
            edge_ok, miss = _pt_check(_pt_conditions(ed), state)
            prepared = state
            if edge_ok and _pt_conditions(dst) and (ed.get("patches") or ed.get("writes") or ed.get("signal_emit") or ed.get("copy_fields") or ed.get("emit_signals")):
                prepared = deepcopy(state)
                _pt_effects(ed, prepared, graph)
            ok, node_missing = _pt_check(_pt_conditions(dst), prepared)
            missing = [*(gate_missing if not gate_ok else []), *miss, *node_missing]
            result.append({"id": ed["id"], "target": ed["to"], "title": ed.get("label") or dst.get("title") or dst["id"],
                           "available": bool(gate_ok and edge_ok and ok), "unknown": None in (gate_ok, edge_ok, ok),
                           "missing": list(dict.fromkeys(missing))})
        return result

    for edge_id in history:
        opt = next((o for o in choices() if o["id"] == edge_id), None)
        if not opt or not opt["available"]:
            raise ValueError("这一步当前不能通行：" + ("；".join(opt["missing"]) if opt else "不属于当前节点"))
        ed = next(e for e in outgoing[current] if e["id"] == edge_id)
        apply(ed)
        current = ed["to"]
        apply(nodes[current])
        trail.append(_pt_summary(nodes[current]))
    current_choices = choices()
    for branch in current_choices:
        if not branch["available"]:
            findings.append({"code": "unverified" if branch["unknown"] else "blocked", "level": "info",
                             "title": "条件待核对" if branch["unknown"] else "这一步尚未开通",
                             "detail": branch["title"] + " · " + "；".join(branch["missing"]), "nodeId": branch["target"]})
    return {
        "title": graph.get("title") or "事件试跑",
        "mode": mode,
        "modeLabel": mode_label,
        "eventStructure": event_structure,
        "documentary": False,
        "current": _pt_summary(nodes[current]),
        "state": _pt_visible(state, watched),
        "branches": current_choices,
        "sections": [],
        "history": history,
        "trail": trail,
        "findings": findings,
        "notes": run_notes,
        "entryReady": bool(gate_ok),
        "entryMissing": gate_missing,
    }


def playtest_analyze(service,args):
    return _pt_run(service,args,False)


def playtest_step(service,args):
    return _pt_run(service,args,True)


_PT_JS_TOKEN = re.compile(r"""/\*[\s\S]*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|/(?![/*])(?:\\.|\[(?:\\.|[^\]\\])*\]|[^/\\\n])+/[igmuy]*""")
_PT_UNKNOWN_GATE = {"kind":"unverified","value":"该控制条件包含未展开的手写逻辑"}


def _pt_parens(value):
    while value.startswith("(") and value.endswith(")"):
        depth = 0
        for i,ch in enumerate(_PT_JS_TOKEN.sub(lambda m:" "*len(m[0]),value)):
            depth += (ch=="(")-(ch==")")
            if depth==0:
                break
        if i != len(value)-1:
            break
        value = value[1:-1].strip()
    return value


_PT_DYNAMIC_MARKER = "__PT_DYNAMIC_VAR__"


def _pt_strip_js_comments(code):
    return _PT_JS_TOKEN.sub(lambda m: " " * len(m[0]) if m[0].startswith(("//", "/*")) else m[0], code)


def _pt_js_parts(value, op):
    masked = _PT_JS_TOKEN.sub(lambda m: " " * len(m[0]), value)
    depth, start, parts = 0, 0, []
    op_len = len(op)
    i = 0
    n = len(masked)
    while i < n:
        ch = masked[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0 and masked.startswith(op, i):
            prev_ch = masked[i - 1] if i > 0 else ""
            next_ch = masked[i + op_len] if i + op_len < n else ""
            # 防止 == 误切 ===/!==，防止 < > 误切 <= >= =>，防止 + 误切 ++
            if op == "==" and (prev_ch in "!=<>=" or next_ch == "="):
                i += 1
                continue
            if op == "!=" and next_ch == "=":
                i += 1
                continue
            if op in ("<", ">") and (next_ch == "=" or (op == ">" and prev_ch == "=")):
                i += 1
                continue
            if op == "+" and (prev_ch == "+" or next_ch in "+="):
                i += 1
                continue
            parts.append(value[start:i].strip())
            i += op_len
            start = i
            continue
        i += 1
    return [*parts, value[start:].strip()] if parts else []


def _pt_resolve_literal(expr, aliases, trail=()):
    """静态展开字符串、数值、布尔、模板字符串与 '+' 字符串常量拼接，不执行任意脚本。"""
    if len(trail) > 18 or not isinstance(expr, str):
        return False, None
    expr = _pt_parens(expr.strip())
    if not expr:
        return False, None
    if expr in ("true", "false", "null"):
        return True, json.loads(expr)
    if (expr.startswith("'") and expr.endswith("'")) or (expr.startswith('"') and expr.endswith('"')):
        try:
            return True, ast.literal_eval(expr)
        except (ValueError, SyntaxError):
            return False, None
    if expr.startswith("`") and expr.endswith("`") and len(expr) >= 2:
        inner = expr[1:-1]
        out = []
        pos = 0
        for m in re.finditer(r"\$\{([^{}]+)\}", inner):
            out.append(inner[pos:m.start()])
            ok, sub_val = _pt_resolve_literal(m.group(1), aliases, (*trail, expr))
            if not ok or sub_val is None or isinstance(sub_val, (dict, list)):
                return False, None
            out.append(str(sub_val))
            pos = m.end()
        if "${" in inner[pos:]:
            return False, None
        out.append(inner[pos:])
        return True, "".join(out)
    if re.fullmatch(r"-?\d+(?:\.\d+)?", expr):
        try:
            return True, json.loads(expr)
        except ValueError:
            return False, None
    if re.fullmatch(r"[A-Za-z_$][\w$]*", expr):
        if expr in aliases and expr not in trail and aliases[expr] != _PT_DYNAMIC_MARKER:
            return _pt_resolve_literal(aliases[expr], aliases, (*trail, expr))
        return False, None
    plus_parts = _pt_js_parts(expr, "+")
    if len(plus_parts) >= 2:
        resolved = []
        for part in plus_parts:
            ok, val = _pt_resolve_literal(part, aliases, (*trail, expr))
            if not ok or val is None or isinstance(val, (dict, list)):
                return False, None
            resolved.append(val)
        if any(isinstance(v, str) for v in resolved):
            return True, "".join(str(v) for v in resolved)
    return False, None


def _pt_js_path(expr, aliases, trail=()):
    """Resolve a literal property read and its author's explicit default."""
    if len(trail) > 18:
        return None
    expr = _pt_parens(expr.strip())
    if not expr or expr == _PT_DYNAMIC_MARKER:
        return None
    # 识别安全数组兜底：Array.isArray(x) ? x : []
    arr_ternary = re.fullmatch(r"Array\.isArray\(\s*([\w$]+)\s*\)\s*\?\s*\1\s*:\s*\[\s*\]", expr)
    if arr_ternary:
        res = _pt_js_path(arr_ternary[1], aliases, (*trail, expr))
        return (res[0], []) if res else None
    if expr.endswith(".trim()"):
        return _pt_js_path(expr[:-7].strip(), aliases, (*trail, expr))
    cast_arr = re.fullmatch(r"_\.castArray\(([\s\S]*)\)", expr)
    if cast_arr:
        return _pt_js_path(cast_arr[1].strip(), aliases, (*trail, expr))
    fallback = _PT_MISSING
    for sep in ("??", "||"):
        options = _pt_js_parts(expr, sep)
        if len(options) == 2:
            ok, fb = _pt_resolve_literal(options[1], aliases, (*trail, expr))
            if not ok:
                try:
                    fb = ast.literal_eval(options[1]) if options[1].startswith(("[", "{")) else json.loads(options[1])
                    ok = True
                except (ValueError, SyntaxError):
                    ok = False
            if ok:
                fallback = fb
                expr = _pt_parens(options[0])
                break
            return None
    seq = _pt_js_parts(expr, "&&")
    if seq:
        if not all(seq[-1].startswith(x + ".") or seq[-1].startswith(x + "[") for x in seq[:-1]):
            return None
        expr = seq[-1]
    wrapper = re.fullmatch(r"(?:Number|String|Boolean)\(([\s\S]*)\)", expr)
    if wrapper:
        res = _pt_js_path(wrapper[1].strip(), aliases, (*trail, expr))
        if res:
            return res[0], fallback if fallback is not _PT_MISSING else res[1]
        return None
    get_m = re.fullmatch(r"(?:getMessageVar|getvar|getVar|readVar)\(([\s\S]+)\)", expr)
    if get_m:
        args_list = _pt_js_parts(get_m[1].strip(), ",")
        if not args_list:
            args_list = [get_m[1].strip()]
        ok_p, resolved_path = _pt_resolve_literal(args_list[0], aliases, (*trail, expr))
        if ok_p and isinstance(resolved_path, str) and resolved_path.strip():
            if len(args_list) >= 2 and fallback is _PT_MISSING:
                arg2 = args_list[1].strip()
                def_m = re.search(r"defaults\s*:\s*([\s\S]+?)\s*\}$", arg2)
                raw_def = def_m[1].strip() if def_m else (arg2 if (not arg2.startswith("{") or arg2 == "{}") else "")
                if raw_def:
                    ok_d, def_val = _pt_resolve_literal(raw_def, aliases, (*trail, expr))
                    if ok_d:
                        fallback = def_val
                    else:
                        try:
                            fallback = ast.literal_eval(raw_def) if raw_def.startswith(("[", "{")) else json.loads(raw_def)
                        except (ValueError, SyntaxError):
                            pass
            return (resolved_path.strip(), fallback)
    expr = re.sub(r"\?\.\s*", ".", expr)
    expr = re.sub(r"""\[\s*(['"])([\w·-]+)\1\s*\]""", r".\2", expr)
    match = re.fullmatch(r"([A-Za-z_$][\w$]*)((?:\.[\w·-]+)*)", expr)
    if not match or match[1] not in aliases or match[1] in trail or aliases[match[1]] == _PT_DYNAMIC_MARKER:
        return None
    result = _pt_js_path(aliases[match[1]], aliases, (*trail, match[1]))
    if not result:
        return None
    return result[0] + match[2], fallback if fallback is not _PT_MISSING or match[2] else result[1]


def _pt_js_guard(expr, aliases, trail=()):
    if len(trail) > 30 or len(expr) > 4096:
        return _PT_UNKNOWN_GATE
    expr = _pt_parens(expr.strip())
    if not expr or expr == _PT_DYNAMIC_MARKER:
        return _PT_UNKNOWN_GATE
    for sep, logic in (("||", "OR"), ("&&", "AND")):
        parts = _pt_js_parts(expr, sep)
        if parts:
            return {"logic": logic, "conditions": [_pt_js_guard(p, aliases, trail) for p in parts]}
    if expr.startswith("!"):
        return {"not": _pt_js_guard(expr[1:], aliases, (*trail, "!"))}
    array = re.fullmatch(r"Array\.isArray\(([\s\S]+)\)", expr)
    if array and (array_path := _pt_js_path(array[1], aliases)):
        rule = {"path": array_path[0], "operator": "is_list"}
        if array_path[1] is not _PT_MISSING:
            rule["default"] = array_path[1]
        return rule
    if re.fullmatch(r"[A-Za-z_$][\w$]*", expr) and expr in aliases and expr not in trail:
        if aliases[expr] == _PT_DYNAMIC_MARKER:
            return {"kind": "unverified", "value": expr[:170]}
        return _pt_js_guard(aliases[expr], aliases, (*trail, expr))

    # 顶层比较运算（优先 3 字符、再 2 字符、再 1 字符，避免误切字符串内符号）
    for cmp_op in ("===", "!==", ">=", "<=", "==", "!=", ">", "<"):
        cmp_parts = _pt_js_parts(expr, cmp_op)
        if len(cmp_parts) == 2:
            left_s, right_s = cmp_parts
            if right_s == "undefined":
                path = _pt_js_path(left_s, aliases)
                if path:
                    out = {"path": path[0], "operator": "missing" if cmp_op in ("==", "===") else "present", "value": None, "js_read": True}
                    if path[1] is not _PT_MISSING:
                        out["default"] = path[1]
                    return out
                return {"kind": "unverified", "value": expr[:170]}
            ok_r, val_r = _pt_resolve_literal(right_s, aliases, trail)
            if ok_r:
                path = _pt_js_path(left_s, aliases)
                if path:
                    if val_r is None and cmp_op in ("==", "!=", "===", "!=="):
                        op_out = "missing" if cmp_op in ("==", "===") else "present"
                    else:
                        op_out = cmp_op
                    out = {"path": path[0], "operator": op_out, "value": val_r, "js_read": True}
                    if path[1] is not _PT_MISSING:
                        out["default"] = path[1]
                    return out
            ok_l, val_l = _pt_resolve_literal(left_s, aliases, trail)
            if ok_l:
                path = _pt_js_path(right_s, aliases)
                if path:
                    flip = {">": "<", "<": ">", ">=": "<=", "<=": ">="}.get(cmp_op, cmp_op)
                    if val_l is None and flip in ("==", "!=", "===", "!=="):
                        op_out = "missing" if flip in ("==", "===") else "present"
                    else:
                        op_out = flip
                    out = {"path": path[0], "operator": op_out, "value": val_l, "js_read": True}
                    if path[1] is not _PT_MISSING:
                        out["default"] = path[1]
                    return out
            return {"kind": "unverified", "value": expr[:170]}

    # 支持 target.includes(literal_or_const)（含变量展开与字符串拼接常量）
    inc_m = re.fullmatch(r"([\s\S]+?)\.includes\(([\s\S]+)\)", expr)
    if inc_m:
        ok_arg, inc_val = _pt_resolve_literal(inc_m[2].strip(), aliases, trail)
        path = _pt_js_path(inc_m[1].strip(), aliases)
        if ok_arg and path and isinstance(inc_val, str):
            out = {"path": path[0], "operator": "includes", "value": inc_val, "js_read": True}
            if path[1] is not _PT_MISSING:
                out["default"] = path[1]
            return out
        return {"kind": "unverified", "value": expr[:170]}

    if rx := re.fullmatch(r"/([\w\u4e00-\u9fff·| -]+)/\.test\(([\s\S]+)\)", expr):
        path = _pt_js_path(rx[2].strip(), aliases)
        if path:
            return {"logic": "OR", "conditions": [{"path": path[0], "value": v, "operator": "includes"} for v in rx[1].split("|")]}

    path = _pt_js_path(expr, aliases)
    if not path:
        return {"kind": "unverified", "value": expr[:170]}
    out = {"path": path[0], "operator": "truthy", "value": None, "js_read": True}
    if path[1] is not _PT_MISSING:
        out["default"] = path[1]
    return out


def _pt_extract_js_decls(clean_code):
    """提取 const / let / var 变量初始化声明（支持跨行表达式与无分号行尾）。"""
    masked = _PT_JS_TOKEN.sub(lambda m: " " * len(m[0]), clean_code)
    decls = []
    n = len(clean_code)
    for m in re.finditer(r"(?:^|[;\n{}])\s*(const|let|var)\s+([A-Za-z_$][\w$]*)\s*=(?!=)", masked):
        kind, name = m.group(1), m.group(2)
        rhs_start = m.end()
        i = rhs_start
        depth = 0
        while i < n:
            ch = masked[i]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and ch == ";":
                break
            elif depth == 0 and ch == "\n":
                # 若下一非空行不是运算符续行，则视为语句结束
                rest = masked[i + 1:].lstrip(" \t")
                if rest and not re.match(r"^(?:&&|\|\||\?|:|\+|\.|===|!==|==|!=|>=|<=|>|<|\))", rest):
                    break
            i += 1
        rhs = clean_code[rhs_start:i].strip()
        if rhs:
            decls.append((kind, name, rhs))
    return decls


def _pt_find_mutated_vars(code_blocks):
    """识别在脚本中被动态重新赋值的 let/var 变量（豁免安全数组初始化兜底）。"""
    mutated = set()
    for code in code_blocks:
        clean = _pt_strip_js_comments(code)
        masked = _PT_JS_TOKEN.sub(lambda m: " " * len(m[0]), clean)
        for m in re.finditer(r"(?<![.\w$])([A-Za-z_$][\w$]*)\s*(?:\+|-|\*|\/)?=(?!=)", masked):
            name = m.group(1)
            prefix = masked[max(0, m.start() - 16):m.start()].rstrip()
            if re.search(r"\b(?:const|let|var)$", prefix):
                continue
            # 豁免 `if (!Array.isArray(x)) { ... x = []; ... }` 安全数组兜底初始化
            tail = clean[m.end():m.end() + 12].lstrip()
            ctx_before = clean[max(0, m.start() - 120):m.start()]
            if tail.startswith("[]") and f"!Array.isArray({name})" in ctx_before:
                continue
            mutated.add(name)
    return mutated


def _pt_block_scopes(source, marker=r"<event\b[^>]*>", with_positions=False):
    """Record surrounding static JS guards, supporting const/let/var and constant expansion."""
    tokens = list(re.finditer(r"<%(?P<kind>[#=_-]?)(?P<js>[\s\S]*?)%>|" + marker, source, re.I))
    code_blocks = [
        t["js"].strip().rstrip("_").rstrip()
        for t in tokens
        if t["js"] is not None and t["kind"] not in ("#", "=", "-")
    ]
    mutated = _pt_find_mutated_vars(code_blocks)

    aliases, stack, previous, scopes = {}, [], None, []
    for token in tokens:
        if token["js"] is None:
            guards = [item[0] for item in stack if item[0] is not True]
            scopes.append((token.start(), guards) if with_positions else guards)
            continue
        code = token["js"].strip().rstrip("_").rstrip()
        if token["kind"] in ("#", "=", "-"):
            continue
        clean = _pt_strip_js_comments(code)
        for kind, name, rhs in _pt_extract_js_decls(clean):
            if kind in ("let", "var") and name in mutated:
                aliases[name] = _PT_DYNAMIC_MARKER
            elif name in aliases and aliases[name] != rhs:
                aliases[name] = _PT_DYNAMIC_MARKER
            else:
                aliases[name] = rhs
        masked = _PT_JS_TOKEN.sub(lambda m: " " * len(m[0]), code)
        for m in re.finditer(r"[{}]", masked):
            if m[0] == "}":
                previous = stack.pop()[1] if stack else None
                continue
            prefix = masked[:m.start()].rstrip()
            condition, group = True, []
            if prefix.endswith(")"):
                idx, depth = len(prefix) - 2, 1
                while idx >= 0:
                    depth += (prefix[idx] == ")") - (prefix[idx] == "(")
                    if not depth:
                        break
                    idx -= 1
                stem = prefix[:idx].rstrip()
                if re.search(r"\bif$", stem) and idx >= 0:
                    raw = code[idx + 1:len(prefix) - 1]
                    guard = _pt_js_guard(raw, aliases)
                    old = (previous or []) if re.search(r"\belse\s+if$", stem) else []
                    condition = {"conditions": [*[{"not": g} for g in old], guard]}
                    group = [*old, guard]
                else:
                    condition = _PT_UNKNOWN_GATE
            elif re.search(r"\belse$", prefix):
                condition = {"not": {"logic": "OR", "conditions": previous}} if previous else _PT_UNKNOWN_GATE
            elif re.search(r"(?:\b(?:for|while|try|catch|switch|function)|=>)\s*$", prefix):
                condition = _PT_UNKNOWN_GATE
            stack.append((condition, group))
    return scopes


def _pt_patches(state,patches):
    for p in patches:
        raw = p["path"]
        append = raw.endswith("/-")
        path = _pt_path(raw[:-2] if append else raw)
        value = p.get("value")
        if append:
            old = _pt_read(state,path,[])
            if not isinstance(old,list):
                raise ValueError("原文写入的目标当前不是列表："+raw)
            _pt_write(state,path,[*old,value])
        elif p["op"]=="remove":
            parent,_,last=path.rpartition(".")
            obj = _pt_read(state,parent)
            if isinstance(obj,dict):
                obj.pop(last,None)
        elif p["op"]=="delta":
            old = _pt_read(state,path,0)
            if type(old) not in (int,float) or type(value) not in (int,float):
                raise ValueError("原文增减的字段缺少有效数值："+raw)
            _pt_write(state,path,old+value)
        else:
            _pt_write(state,path,value)


def _pt_paths(cond):
    if isinstance(cond,dict):
        if path:=cond.get("target_path") or cond.get("path") or _PT_FIELDS.get(cond.get("kind")):
            yield path
        yield from _pt_paths(cond.get("not"))
        yield from _pt_paths(cond.get("conditions"))
    elif isinstance(cond,list):
        for c in cond:
            yield from _pt_paths(c)


def _pt_constraint(cond):
    if isinstance(cond, dict):
        if "not" in cond:
            return "排除「" + _pt_constraint(cond["not"]) + "」"
        if "conditions" in cond:
            return (" 或 " if cond.get("logic") == "OR" else " 且 ").join(_pt_constraint(c) for c in cond["conditions"])
        if cond.get("kind") == "unverified":
            return "动态手写条件（需对照原文）：" + str(cond.get("value") or "").replace("stat_data.", "")
        p = cond.get("label") or cond.get("target_path") or cond.get("path") or _PT_FIELDS.get(cond.get("kind"), "")
        op = cond.get("operator") or cond.get("op", "==")
        if op in ("truthy", "missing", "present", "is_list"):
            return _pt_path_label(p) + " " + _pt_symbols(op)
        return _pt_path_label(p) + " " + _pt_symbols(op) + " " + _pt_value_label(cond.get("value", ""))
    return str(cond)


def _pt_symbols(op):
    return {"includes":"包含","absent":"不含","==":"等于","===":"等于","!=":"不等于",">=":"至少达到","<=":"不超过",">":"高于","<":"低于",
            "truthy":"有值","missing":"尚未记录","present":"已记录","is_list":"为列表"}.get(op,op)


def _pt_entry(service, ref):
    paths = _source_paths(service)
    role = ref.split(":",1)[0]
    if ":file:" not in ref and paths.get(role):
        path = filesystem_path(paths[role])
        st = path.stat()
        return _pt_bound_entry(ref,path,st.st_mtime_ns,st.st_size)
    return worldbook_entry(ref, paths)[3]


def _pt_groups(service, rows):
    """A presentation tag alone is insufficient. Require the same physical book,
    project, explicit event name, entrance/body roles and a shared MVU event path."""
    buckets = {}
    for row in rows:
        if row.get("kind")!="tavern":
            continue
        try:
            entry = _pt_entry(service,row["id"])
        except (ValueError, FileNotFoundError, OSError):
            continue
        title = entry.get("comment") or ""
        match = re.search(r"\[事件(?:链)?\]\[([^\[\]<>!]+)\]",title)
        if not match:
            continue
        source = str(entry.get("content") or "")
        projects = {m["cw_project_id"] for m in _markers(source) if m.get("cw_project_id")}
        if len(projects)>1:
            continue
        tag, scope = match[1], row["id"].rsplit(":uid:",1)[0]
        bucket = buckets.setdefault((scope, next(iter(projects),""), tag), [])
        visible = re.sub(r"\([^)]*\)|（[^）]*）","",title[match.end():])
        role = "入口" if "入口" in visible else "本体" if "本体" in visible else "附录"
        bucket.append((row["id"],role,source,row.get("sourceLabel","")))
    groups = {}
    for key,items in buckets.items():
        if len(items)<2:
            continue
        inputs = [s for _,role,s,_ in items if role=="入口"]
        bodies = [s for _,role,s,_ in items if role=="本体"]
        if not inputs or not bodies:
            continue
        writes = { _pt_path(p) for s in inputs for p in re.findall(r'"path"\s*:\s*"(/事件/[^"]+)"',s) }
        reads = {p for s in bodies for p in re.findall(r"""(?:getMessageVar|getvar|getVar|readVar)\(\s*['"](stat_data\.事件\.[^'"]+)['"]""",s)}
        shared = writes.intersection(reads)-{_PT_ALIASES["signals"]}
        if not shared:
            sends = set()
            waits = set()
            for ref, role, source, _ in items:
                if role not in ("入口", "本体"):
                    continue
                if role == "入口":
                    sends.update(re.findall(r'"path"\s*:\s*"/事件/信号/-"[^}]*"value"\s*:\s*"([^"]+)"', source))
                    for sec in event_reading_sections(source):
                        for patch in sec.get("signalPatches") or []:
                            code_s = str(patch.get("code") or "")
                            sends.update(re.findall(r'"value"\s*:\s*"([^"]+)"', code_s))
                else:
                    g = _pt_installed(key[2], source)
                    for edge in g["edges"]:
                        waits.update(_pt_signal_tests(_pt_conditions(edge)))
            if not sends.intersection(waits):
                continue
        group_id = "chain:"+sha256(json.dumps(key,ensure_ascii=False).encode()).hexdigest()[:24]
        items.sort(key=lambda r:({"入口":0,"本体":1,"附录":2}[r[1]],r[0]))
        groups[group_id] = {"id":group_id,"kind":"installed_chain","title":key[2],"sourceLabel":items[0][3]+" · 跨条目事件链",
                            "members":[ref for ref,*_ in items],"roles":{ref:role for ref,role,_,_ in items}}
    return groups


def _pt_join(service, group):
    nodes = [{"id": "entry", "title": group["title"], "summary": "对照当前挂载存档，一次性只读核查同一事件链各份原件的当前分幕条件。"}]
    edges, notes = [], []
    partial = False
    for ref in group["members"]:
        raw = _pt_entry(service, ref)
        graph = _pt_installed(raw.get("comment") or ref, raw.get("content") or "")
        role = group["roles"][ref] + " · UID " + ref.rsplit(":", 1)[1]
        root = graph["nodes"][0]["id"]

        def scoped(nid):
            return "entry" if nid == root else ref + "#" + nid

        for n in graph["nodes"][1:]:
            nodes.append({**n, "id": scoped(n["id"]), "title": role + " · " + n["title"], "sourceRef": ref})
        for i, edge in enumerate(graph["edges"], 1):
            target = edge["to"]
            if target != root and edge["from"] == root:
                label = next(n["title"] for n in graph["nodes"] if n["id"] == target)
                label = role + " · " + label
            else:
                label = edge.get("label") or "按原文核对后续"
            edges.append({**edge, "id": ref + "#" + str(edge.get("id") or i),
                          "from": scoped(edge["from"]), "to": scoped(target), "label": label})
        if not graph["edges"]:
            notes.append(role + " 作为同组设定参考，未划分标准 <event> 分幕。")
        elif graph.get("partial"):
            notes.append(role + " 含动态手写条件，需对照原文。")
        partial |= bool(graph.get("partial"))
    return {"title": group["title"], "nodes": nodes, "edges": edges, "notes": notes,
            "partial": partial, "documentary": True, "joined": True, "mode": "inspector"}


def _pt_value_label(value):
    if value is True:
        return "是"
    if value is False:
        return "否"
    if value is None or value is _PT_MISSING or value=="":
        return "未记录"
    if isinstance(value,(list,dict)):
        return "、".join(str(s) for s in list(value)[:6]) or "空"
    return str(value)


def _pt_path_label(path):
    raw = _pt_path(path)
    return raw.removeprefix("stat_data.").replace("."," › ")


@lru_cache(maxsize=96)
def _pt_bound_entry(ref,path,mtime,size):
    return worldbook_entry(ref,{ref.split(":")[0]:path})[3]


def consistency_playtest_action(service, args):
    """Same action and payload for the local HTTP views and the eventual MCP binding."""
    route = args.get("action")
    if route == "playtest/catalog":
        return playtest_catalog(service)
    if route == "playtest/analyze":
        return playtest_analyze(service, args)
    if route == "playtest/step":
        return playtest_step(service, args)
    if route == "consistency/original":
        return _consistency_original(service, args.get("ref"))
    if route == "consistency/scan":
        return consistency_scan(service, scope=args.get("scope", "editable"))
    if route == "expansion/matrix":
        return expansion_matrix(service, args)
    if route == "expansion/mvu-design":
        return mvu_design(service, args)
    raise ValueError("请选择目录、干跑、巡检、覆写或变量检查操作。")


_PREFLIGHT_INDEX_CACHE: dict[tuple, dict] = {}
_PREFLIGHT_ROLE_VAR_RE = re.compile(r"\b(_role_[A-Za-z0-9_]{2,48})\b")
_PREFLIGHT_STAT_ROLE_WRITE_RE = re.compile(
    r"""(?:writeVar|setMessageVar|setvar)\(\s*['"]stat_data\.(?:角色|NPC)\.([^'"\.]+)['"]"""
    r"""|['"]path['"]\s*:\s*['"]/(?:角色|NPC)/([^'"/]+)['"]"""
)
_PREFLIGHT_EJS_MACRO_RE = re.compile(r"\{\{\s*(?:user|char)\s*\}\}|<\s*(?:user|char)\s*>", re.I)
_PREFLIGHT_FORBIDDEN_PATCH_OP_RE = re.compile(r"""["']op["']\s*:\s*["']add["']""")
_PREFLIGHT_VAR_CALL_RE = re.compile(
    r"""\b(setLocalVar|setvar|getvar|setMessageVar|getMessageVar)\s*\(\s*(['"`])([^'"`\r\n]+)\2"""
)
_PREFLIGHT_MVU_HINT_TOKENS = (
    "<UpdateVariable",
    "stat_data",
    "setvar",
    "getvar",
    "setMessageVar",
    "getMessageVar",
    "setLocalVar",
    "_.set",
    "_.get",
    '"path"',
    "'path'",
    '"op"',
    "'op'",
)
_EVENT_END_KINDS = frozenset({"end", "ending"})
_EVENT_NON_DEAD_KINDS = frozenset({"end", "ending", "opaque_block"})


def _preflight_offset_to_line(text: str, offset: int | None) -> int | None:
    if offset is None or offset < 0:
        return None
    clamped = min(len(text), offset)
    return text[:clamped].count("\n") + 1


def _preflight_parse_syntax_line(body: str, syntax_error: str) -> int | None:
    if not syntax_error:
        return None
    if m := re.search(r"\((\d+):(\d+)\)", syntax_error):
        return int(m.group(1))
    if m := re.search(r"\b(?:offset|pos)\s+(\d+)\b", syntax_error, re.I):
        return _preflight_offset_to_line(body, int(m.group(1)))
    return None


def _preflight_ejs_syntax_check(body: str) -> tuple[dict | None, list[dict]]:
    """对正文进行零执行 EJS 静态语法校验（复用 node_helper/parse_ejs.mjs）。"""
    findings: list[dict] = []
    if not body:
        return None, findings
    has_open = "<%" in body
    has_close = "%>" in body
    if not has_open and not has_close:
        return None, findings
    if not has_open and has_close:
        pos = body.find("%>")
        line_no = _preflight_offset_to_line(body, pos)
        findings.append(
            {
                "level": "red",
                "category": "syntax",
                "rule_id": "SYNTAX-EJS-ERR",
                "line": line_no,
                "title": f"EJS 语法错误：孤立闭合标签 %>（第 {line_no} 行）" if line_no else "EJS 语法错误：孤立闭合标签 %>",
                "detail": "检测到未配对的 EJS 结束标签 `%>`，请检查是否漏写了 `<%` 开标签。",
            }
        )
        return None, findings

    from src.core.scanner import invoke_node_ejs_parser

    try:
        parsed = invoke_node_ejs_parser([{"uid": 1, "content": body}]).get(1, {})
    except Exception as exc:
        # 极端情况下 Node 解析器不可用时，仍做静态标签闭合兜底检查
        unclosed = body.rfind("<%") > body.rfind("%>")
        if unclosed:
            line_no = _preflight_offset_to_line(body, body.rfind("<%"))
            findings.append(
                {
                    "level": "red",
                    "category": "syntax",
                    "rule_id": "SYNTAX-EJS-ERR",
                    "line": line_no,
                    "title": f"EJS 静态语法错误：标签未闭合（第 {line_no} 行）" if line_no else "EJS 静态语法错误：标签未闭合",
                    "detail": f"检测到未闭合的 `<%` 标签（静态解析器回退：{exc}）。",
                }
            )
        return None, findings

    if parsed.get("syntax_ok") is not True:
        raw_err = str(parsed.get("syntax_error") or "EJS 静态语法解析失败").strip()
        line_no = _preflight_parse_syntax_line(body, raw_err)
        loc_text = f"（第 {line_no} 行）" if line_no else ""
        findings.append(
            {
                "level": "red",
                "category": "syntax",
                "rule_id": "SYNTAX-EJS-ERR",
                "line": line_no,
                "title": f"EJS 静态语法错误{loc_text}",
                "detail": f"静态解析未通过：{raw_err}。请检查模板反引号、<% %> 闭合与括号配对。",
            }
        )

    for hz in parsed.get("macro_hazards") or ():
        if not isinstance(hz, dict):
            continue
        line_no = _preflight_offset_to_line(body, hz.get("start"))
        token = str(hz.get("token") or "酒馆宏")
        findings.append(
            {
                "level": "red",
                "category": "syntax",
                "rule_id": "EJS-MACRO-HAZARD",
                "line": line_no,
                "title": f"EJS 代码块内包含酒馆宏 {token}" + (f"（第 {line_no} 行）" if line_no else ""),
                "detail": str(hz.get("reason") or "检测到 <% ... %> 块内存在 {{user}} / <user> / <char>，易触发酒馆脚本报错。"),
            }
        )
        break

    return parsed, findings


def _preflight_mvu_check(
    body: str,
    comment: str,
    parsed_ejs: dict | None,
    source_dlc_path: Path | None,
) -> list[dict]:
    """基于官方 uid=7 MVU 路径树对正文与脚本变量调用做静态校验。"""
    if not body or not any(tok in body for tok in _PREFLIGHT_MVU_HINT_TOKENS):
        return []
    from src.protocol.mvu_constraints import _validate_single_path
    from src.protocol.mvu_guardrail import audit_mvu_paths
    from src.protocol.mvu_schema import _split_mvu_path, load_mvu_schema_baseline

    out: list[dict] = []
    seen: set[tuple[str, int | None, str]] = set()

    def _add(item: dict) -> None:
        key = (str(item.get("rule_id") or ""), item.get("line"), str(item.get("path") or item.get("title") or ""))
        if key not in seen:
            seen.add(key)
            out.append(item)

    # 若 EJS 本身已报语法错，传入空 dict 避免 audit_mvu_paths 再次启动 Node 进程
    reused_ejs = parsed_ejs if (isinstance(parsed_ejs, dict) and parsed_ejs.get("syntax_ok") is True) else {}
    try:
        report = audit_mvu_paths(
            body,
            comment=comment,
            dlc_path=source_dlc_path,
            parsed_ejs=reused_ejs,
        )
    except Exception:
        report = {"findings": [], "mvu_paths_checked": []}

    checked_line_paths: set[tuple[int | None, str]] = set()
    for row in report.get("mvu_paths_checked") or ():
        if isinstance(row, dict):
            checked_line_paths.add((row.get("line"), str(row.get("raw_path") or "").strip()))

    for item in report.get("findings") or ():
        if not isinstance(item, dict):
            continue
        sev = str(item.get("severity") or "warning").lower()
        lvl = "red" if sev == "error" else "yellow"
        line_no = item.get("line")
        title = str(item.get("title") or "MVU 路径校验异常").strip()
        if line_no and f"第 {line_no} 行" not in title:
            title = f"{title}（第 {line_no} 行）"
        detail_parts = [str(item.get("detail") or "").strip(), str(item.get("hint") or "").strip()]
        _add(
            {
                "level": lvl,
                "category": "mvu",
                "rule_id": str(item.get("rule_id") or "MVU-PATH-ERR"),
                "line": line_no,
                "path": item.get("path"),
                "suggestion": item.get("suggestion"),
                "title": title,
                "detail": " ".join(p for p in detail_parts if p),
            }
        )

    # 补查 setLocalVar 误写 MVU 路径，以及 EJS 语法错时漏检的 setvar / getvar / setMessageVar / getMessageVar 字面量路径
    try:
        mvu_baseline = load_mvu_schema_baseline(dlc_path=source_dlc_path)
    except Exception:
        mvu_baseline = None

    if mvu_baseline is not None:
        for m in _PREFLIGHT_VAR_CALL_RE.finditer(body):
            fn, raw_path = m.group(1), m.group(3).strip()
            if not raw_path or raw_path == "stat_data":
                continue
            line_no = _preflight_offset_to_line(body, m.start())
            if fn != "setLocalVar" and (line_no, raw_path) in checked_line_paths:
                continue
            is_mvu_like = raw_path.startswith("stat_data.") or raw_path.startswith(
                ("世界.", "任务列表.", "主角.", "命运点数", "关系列表.", "新闻.", "事件.", "/主角/", "/世界/", "/事件/", "/关系列表/")
            )
            if not is_mvu_like:
                continue
            segs, canonical, _ = _split_mvu_path(raw_path)
            if not segs:
                continue
            is_write = fn in ("setvar", "setMessageVar", "setLocalVar")
            res = _validate_single_path(
                segs,
                canonical,
                mvu_baseline,
                self_declared_event_keys=set(),
                is_write_op=is_write,
            )
            if not res.get("valid"):
                sugg = res.get("suggestion")
                sugg_text = f"建议改为 `{sugg}`。" if sugg else "请对照官方世界书 uid=7 核对变量路径。"
                rule_id = "MVU-UNKNOWN-ROOT" if res.get("issue") == "unknown_root" else "MVU-TYPO-PATH"
                sev = "red" if (res.get("severity", "error") == "error" or res.get("issue") == "unknown_root") else "yellow"
                _add(
                    {
                        "level": sev,
                        "category": "mvu",
                        "rule_id": rule_id,
                        "line": line_no,
                        "path": canonical,
                        "suggestion": sugg,
                        "title": f"{fn} 引用非法 MVU 路径 `{canonical}`（第 {line_no} 行）",
                        "detail": f"路径 `{canonical}` 不符合官方 uid=7 MVU 结构定义。{sugg_text}",
                    }
                )
            elif fn == "setLocalVar":
                _add(
                    {
                        "level": "yellow",
                        "category": "mvu",
                        "rule_id": "MVU-SETLOCALVAR-MISUSE",
                        "line": line_no,
                        "path": canonical,
                        "title": f"setLocalVar 误用于 MVU 路径 `{canonical}`（第 {line_no} 行）",
                        "detail": "setLocalVar 仅用于本地视图缓存，不会持久化到酒馆 MVU 变量；如需写入 stat_data 请改用 setvar 或 setMessageVar。",
                    }
                )
    return out


def _eg_iter_condition_atoms(cond: Any, *, negated: bool = False):
    """展开 AND 条件组为可静态判定冲突的原子约束列表（OR 组不强行合并以防误报）。"""
    if cond is None or cond == "":
        return
    if isinstance(cond, list):
        for item in cond:
            yield from _eg_iter_condition_atoms(item, negated=negated)
        return
    if isinstance(cond, str):
        text = cond.strip()
        if not text:
            return
        if "||" in text:
            return
        for part in re.split(r"\s*&&\s*", text):
            clause = part.strip().strip("()")
            if not clause:
                continue
            neg = negated
            if clause.startswith("!"):
                neg = not neg
                clause = clause[1:].strip().strip("()")
            if m := re.fullmatch(r"([A-Za-z0-9_.\u4e00-\u9fff]+)\s*(===|==|!==|!=|>=|<=|>|<)\s*(.+)", clause):
                yield {"path": m.group(1).strip(), "op": m.group(2), "value": m.group(3).strip().strip("'\""), "negated": neg}
        return
    if not isinstance(cond, dict):
        return
    if "not" in cond:
        yield from _eg_iter_condition_atoms(cond["not"], negated=not negated)
        return
    if "conditions" in cond and isinstance(cond["conditions"], list):
        logic = str(cond.get("logic") or "AND").upper()
        if (logic == "AND" and not negated) or (logic == "OR" and negated):
            for sub in cond["conditions"]:
                yield from _eg_iter_condition_atoms(sub, negated=negated)
        return
    kind = str(cond.get("kind") or "").strip().lower()
    raw_path = str(cond.get("target_path") or cond.get("path") or "").strip()
    if not raw_path and kind:
        raw_path = f"__kind__:{kind}"
    op = str(cond.get("operator") or cond.get("op") or ("includes" if kind == "signal" else "==")).strip().lower()
    val = cond.get("value")
    if not raw_path and cond.get("raw_expr"):
        yield from _eg_iter_condition_atoms(str(cond.get("raw_expr")), negated=negated)
        return
    if raw_path:
        yield {"path": raw_path, "op": op, "value": val, "negated": negated}


def _eg_to_float(val: Any) -> float | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str) and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", val.strip()):
        return float(val.strip())
    return None


def _eg_detect_contradiction(cond: Any) -> str | None:
    """静态检测同一 AND 条件集合中的矛盾约束（必然恒假，构成门控死锁）。"""
    atoms = list(_eg_iter_condition_atoms(cond))
    if len(atoms) < 2:
        return None
    eq_vals: dict[str, set[str]] = defaultdict(set)
    neq_vals: dict[str, set[str]] = defaultdict(set)
    inc_vals: dict[str, set[str]] = defaultdict(set)
    abs_vals: dict[str, set[str]] = defaultdict(set)
    lower_bounds: dict[str, tuple[float, bool]] = {}  # path -> (val, inclusive)
    upper_bounds: dict[str, tuple[float, bool]] = {}

    for atom in atoms:
        path = atom["path"]
        op = atom["op"]
        neg = bool(atom["negated"])
        raw_val = atom["value"]
        sval = json.dumps(raw_val, ensure_ascii=False, sort_keys=True) if isinstance(raw_val, (dict, list, bool)) else str(raw_val if raw_val is not None else "").strip()
        if neg:
            op = {
                "==": "!=", "===": "!=", "!=": "==", "!==": "==",
                "includes": "absent", "contains": "absent", "absent": "includes", "not_includes": "includes",
                ">=": "<", "<=": ">", ">": "<=", "<": ">=",
                "present": "missing", "missing": "present",
            }.get(op, f"not:{op}")

        if op in ("==", "==="):
            eq_vals[path].add(sval)
            num = _eg_to_float(raw_val)
            if num is not None:
                if path not in lower_bounds or num > lower_bounds[path][0]:
                    lower_bounds[path] = (num, True)
                if path not in upper_bounds or num < upper_bounds[path][0]:
                    upper_bounds[path] = (num, True)
        elif op in ("!=", "!=="):
            neq_vals[path].add(sval)
        elif op in ("includes", "contains", "present"):
            inc_vals[path].add(sval)
        elif op in ("absent", "not_includes", "missing"):
            abs_vals[path].add(sval)
        elif op in (">=", ">"):
            num = _eg_to_float(raw_val)
            if num is not None:
                inc = op == ">="
                prev = lower_bounds.get(path)
                if prev is None or num > prev[0] or (num == prev[0] and not inc):
                    lower_bounds[path] = (num, inc)
        elif op in ("<=", "<"):
            num = _eg_to_float(raw_val)
            if num is not None:
                inc = op == "<="
                prev = upper_bounds.get(path)
                if prev is None or num < prev[0] or (num == prev[0] and not inc):
                    upper_bounds[path] = (num, inc)

    for path, vals in eq_vals.items():
        if len(vals) > 1:
            return f"字段「{path}」同时要求等于 {' 与 '.join(sorted(vals)[:2])}"
        for v in vals:
            if v in neq_vals.get(path, ()):
                return f"字段「{path}」同时要求等于且不等于「{v}」"
    for path, vals in inc_vals.items():
        overlap = vals & abs_vals.get(path, set())
        if overlap:
            item = next(iter(overlap))
            return f"条件「{path}」同时要求包含与排除「{item}」"
    for path in set(lower_bounds) & set(upper_bounds):
        lo, lo_inc = lower_bounds[path]
        hi, hi_inc = upper_bounds[path]
        if lo > hi or (lo == hi and not (lo_inc and hi_inc)):
            return f"数值条件「{path}」下界 {lo:g} 与上界 {hi:g} 互相矛盾"
    return None


def _eg_extract_signals_from_cond(cond: Any) -> set[str]:
    signals: set[str] = set()
    if isinstance(cond, dict):
        kind = str(cond.get("kind") or "").strip().lower()
        op = str(cond.get("operator") or cond.get("op") or "includes").strip().lower()
        if kind in ("signal", "signal_present") and op not in ("absent", "not_includes", "!="):
            signals.update(_terms(cond.get("value")))
        if "not" not in cond:
            for sub in cond.get("conditions") or ():
                signals.update(_eg_extract_signals_from_cond(sub))
    elif isinstance(cond, list):
        for item in cond:
            signals.update(_eg_extract_signals_from_cond(item))
    return signals


def _preflight_event_graph_topology(graph: dict) -> list[dict]:
    """对自建事件图（event_graph）执行静态拓扑体检：断裂引用、不可达节点、孤立结局、死分支、门控死锁。"""
    if not isinstance(graph, dict):
        return []
    raw_nodes = graph.get("nodes")
    raw_edges = graph.get("edges")
    nodes = [n for n in (raw_nodes if isinstance(raw_nodes, list) else []) if isinstance(n, dict) and str(n.get("id") or "").strip()]
    edges = [e for e in (raw_edges if isinstance(raw_edges, list) else []) if isinstance(e, dict)]
    findings: list[dict] = []

    # 1. 门控条件矛盾检测（即使节点很少也能检出）
    gate = graph.get("lazy_gate") if isinstance(graph.get("lazy_gate"), dict) else {}
    if gate.get("conditions"):
        if conflict := _eg_detect_contradiction(gate):
            findings.append(
                {
                    "level": "red",
                    "category": "event_graph",
                    "rule_id": "EVT-GATE-DEADLOCK",
                    "title": "事件入口门控存在矛盾条件（死锁）",
                    "detail": f"入口 lazy_gate 条件永不可能同时满足：{conflict}。",
                }
            )

    if not nodes and not edges:
        return findings

    node_by_id: dict[str, dict] = {str(n["id"]).strip(): n for n in nodes}
    node_title = lambda nid: str((node_by_id.get(nid) or {}).get("title") or nid)
    node_kind = lambda nid: str((node_by_id.get(nid) or {}).get("kind") or (node_by_id.get(nid) or {}).get("type") or "scene").strip().lower()

    out_edges: dict[str, list[dict]] = {nid: [] for nid in node_by_id}
    in_edges: dict[str, list[dict]] = {nid: [] for nid in node_by_id}

    # 2. 断裂引用检测 + 边门控矛盾检测
    for idx, ed in enumerate(edges, 1):
        src = str(ed.get("from") or ed.get("source") or "").strip()
        dst = str(ed.get("to") or ed.get("target") or "").strip()
        ed_label = str(ed.get("label") or ed.get("id") or f"连线 #{idx}")
        if not src or src not in node_by_id or not dst or dst not in node_by_id:
            missing_parts = []
            if not src or src not in node_by_id:
                missing_parts.append(f"起点「{src or '空'}」")
            if not dst or dst not in node_by_id:
                missing_parts.append(f"终点「{dst or '空'}」")
            findings.append(
                {
                    "level": "red",
                    "category": "event_graph",
                    "rule_id": "EVT-BROKEN-EDGE",
                    "title": f"断裂引用：连线「{ed_label}」指向不存在的节点",
                    "detail": f"事件图连线引用了未定义的{'与'.join(missing_parts)}，会导致分支悬空失效。",
                }
            )
            continue
        out_edges[src].append(ed)
        in_edges[dst].append(ed)
        for cond_key in ("condition", "guard", "conditions", "gate"):
            if ed.get(cond_key):
                if conflict := _eg_detect_contradiction(ed[cond_key]):
                    findings.append(
                        {
                            "level": "red",
                            "category": "event_graph",
                            "rule_id": "EVT-GATE-DEADLOCK",
                            "title": f"分支连线「{ed_label}」门控条件矛盾（死锁）",
                            "detail": f"从「{node_title(src)}」到「{node_title(dst)}」的条件永不可能满足：{conflict}。",
                        }
                    )
                    break

    # 检查节点显式 next / targets 断裂引用
    for nid, nd in node_by_id.items():
        raw_next = nd.get("next") or nd.get("targets")
        next_ids = [raw_next] if isinstance(raw_next, str) else (raw_next if isinstance(raw_next, list) else [])
        for target_id in next_ids:
            tid = str(target_id or "").strip()
            if tid and tid not in node_by_id:
                findings.append(
                    {
                        "level": "red",
                        "category": "event_graph",
                        "rule_id": "EVT-BROKEN-EDGE",
                        "title": f"断裂引用：节点「{node_title(nid)}」引用了不存在的目标「{tid}」",
                        "detail": f"节点「{nid}」的后续跳转指向未定义节点「{tid}」。",
                    }
                )

    # 3. 可达性 BFS（区分不可达普通节点 vs 孤立结局）
    if nodes:
        roots = [nid for nid in node_by_id if node_kind(nid) == "entry"]
        if not roots:
            roots = [nid for nid in node_by_id if len(in_edges[nid]) == 0 and node_kind(nid) not in _EVENT_END_KINDS]
        if not roots:
            non_ends = [nid for nid in node_by_id if node_kind(nid) not in _EVENT_END_KINDS]
            if non_ends:
                roots = [non_ends[0]]

        visited: set[str] = set(roots)
        queue = list(roots)
        while queue:
            cur = queue.pop(0)
            for ed in out_edges.get(cur, ()):
                nxt = str(ed.get("to") or ed.get("target") or "").strip()
                if nxt in node_by_id and nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)

        for nid in node_by_id:
            if nid not in visited:
                if node_kind(nid) in _EVENT_END_KINDS:
                    findings.append(
                        {
                            "level": "red",
                            "category": "event_graph",
                            "rule_id": "EVT-ORPHAN-ENDING",
                            "title": f"孤立结局：「{node_title(nid)}」无法从入口到达",
                            "detail": f"结局节点「{nid}」没有来自主流程的可达连线，玩家永远无法触发该结局。",
                        }
                    )
                else:
                    findings.append(
                        {
                            "level": "red",
                            "category": "event_graph",
                            "rule_id": "EVT-UNREACHABLE-NODE",
                            "title": f"不可达节点：「{node_title(nid)}」无法从入口到达",
                            "detail": f"从起始入口无法沿有效连线到达节点「{nid}」，请补全上游连线或删除孤立节点。",
                        }
                    )

        # 4. 死分支检测（结构化分支图中非结局节点缺少出边）
        is_directed_flow = bool(edges) or any(
            node_kind(nid) in {"entry", "end", "ending", "branch", "condition"} for nid in node_by_id
        )
        if is_directed_flow and len(node_by_id) > 1:
            for nid, nd in node_by_id.items():
                kind_v = node_kind(nid)
                if kind_v in _EVENT_NON_DEAD_KINDS or nd.get("is_ending") or nd.get("terminal"):
                    continue
                if len(out_edges[nid]) == 0:
                    findings.append(
                        {
                            "level": "yellow",
                            "category": "event_graph",
                            "rule_id": "EVT-DEAD-BRANCH",
                            "title": f"死分支：非结局节点「{node_title(nid)}」缺少后续出边",
                            "detail": f"节点「{nid}」（类型 {kind_v}）既未标记为结局也没有通往下一节点的连线，分支会在此卡死。",
                        }
                    )

        # 5. 无退出条件的死循环检测
        color: dict[str, int] = {}
        stack: list[str] = []
        reported_cycles: set[tuple[str, ...]] = set()

        def _dfs_cycle(u: str) -> None:
            color[u] = 1
            stack.append(u)
            for ed in out_edges.get(u, ()):
                v = str(ed.get("to") or ed.get("target") or "").strip()
                if v not in node_by_id:
                    continue
                if color.get(v, 0) == 0:
                    _dfs_cycle(v)
                elif color.get(v) == 1:
                    cyc = stack[stack.index(v):]
                    key = tuple(sorted(cyc))
                    if key not in reported_cycles:
                        reported_cycles.add(key)
                        cyc_set = set(cyc)
                        has_exit = any(
                            str(e2.get("to") or e2.get("target") or "").strip() not in cyc_set
                            or bool(str(e2.get("exit_condition") or "").strip())
                            for cn in cyc
                            for e2 in out_edges.get(cn, ())
                        )
                        if not has_exit:
                            chain = " -> ".join(node_title(cn) for cn in cyc)
                            findings.append(
                                {
                                    "level": "red",
                                    "category": "event_graph",
                                    "rule_id": "EVT-GATE-DEADLOCK",
                                    "title": "门控死锁：检测到无退出出口的死循环",
                                    "detail": f"环路（{chain}）既无环外出口也未声明退出条件，流程将永久卡死在循环内。",
                                }
                            )
            stack.pop()
            color[u] = 2

        for nid in node_by_id:
            if color.get(nid, 0) == 0:
                _dfs_cycle(nid)

        # 6. 信号循环锁与入口自等死锁
        node_emits: dict[str, set[str]] = defaultdict(set)
        node_waits: dict[str, set[str]] = defaultdict(set)
        for nid, nd in node_by_id.items():
            for k in ("signal_emit", "emits", "emit_signals"):
                node_emits[nid].update(_terms(nd.get(k)))
            for k in ("signal_wait", "waits", "requires_signals"):
                node_waits[nid].update(_terms(nd.get(k)))
            for cond_k in ("condition", "guard", "lazy_gate"):
                if nd.get(cond_k):
                    node_waits[nid].update(_eg_extract_signals_from_cond(nd[cond_k]))
        for ed in edges:
            src = str(ed.get("from") or ed.get("source") or "").strip()
            dst = str(ed.get("to") or ed.get("target") or "").strip()
            if src in node_by_id:
                for k in ("signal_emit", "emits", "emit_signals"):
                    node_emits[src].update(_terms(ed.get(k)))
            if dst in node_by_id:
                for k in ("signal_wait", "waits", "requires_signals"):
                    node_waits[dst].update(_terms(ed.get(k)))
                for cond_k in ("condition", "guard", "conditions", "gate"):
                    if ed.get(cond_k):
                        node_waits[dst].update(_eg_extract_signals_from_cond(ed[cond_k]))

        all_internal_emits = set().union(*node_emits.values()) if node_emits else set()
        if str(gate.get("logic") or "AND").upper() != "OR":
            gate_waits = _eg_extract_signals_from_cond(gate)
            for sig in sorted(gate_waits & all_internal_emits):
                findings.append(
                    {
                        "level": "red",
                        "category": "event_graph",
                        "rule_id": "EVT-GATE-DEADLOCK",
                        "title": f"门控死锁：入口依赖本事件内部才发出的信号「{sig}」",
                        "detail": f"入口 lazy_gate 等待信号「{sig}」，但该信号只能由进入事件后的内部节点发出，导致事件永远无法启动。",
                    }
                )

        # 节点间信号循环等待（如 A 等 S_B 发 S_A，B 等 S_A 发 S_B，或单节点自等自发）
        emitters_by_sig: dict[str, set[str]] = defaultdict(set)
        for nid, sigs in node_emits.items():
            for sig in sigs:
                emitters_by_sig[sig].add(nid)
        sig_dep: dict[str, set[str]] = defaultdict(set)
        for nid, waits in node_waits.items():
            for sig in waits:
                for em in emitters_by_sig.get(sig, ()):
                    sig_dep[nid].add(em)
        sig_color: dict[str, int] = {}
        sig_stack: list[str] = []
        reported_sig_cycles: set[tuple[str, ...]] = set()

        def _dfs_sig(u: str) -> None:
            sig_color[u] = 1
            sig_stack.append(u)
            for v in sig_dep.get(u, ()):
                if sig_color.get(v, 0) == 0:
                    _dfs_sig(v)
                elif sig_color.get(v) == 1:
                    cyc = sig_stack[sig_stack.index(v):]
                    key = tuple(sorted(cyc))
                    if key not in reported_sig_cycles:
                        reported_sig_cycles.add(key)
                        chain = " ⇄ ".join(node_title(cn) for cn in cyc)
                        findings.append(
                            {
                                "level": "red",
                                "category": "event_graph",
                                "rule_id": "EVT-GATE-DEADLOCK",
                                "title": f"门控死锁：节点存在信号循环锁（{chain}）",
                                "detail": f"节点之间相互等待对方发出的信号（{chain}），在静态拓扑下永远无法解锁。",
                            }
                        )
            sig_stack.pop()
            sig_color[u] = 2

        for nid in list(sig_dep.keys()):
            if sig_color.get(nid, 0) == 0:
                _dfs_sig(nid)

    return findings


def _extract_var_claims(body: str, structured_draft: dict | None = None) -> tuple[set[str], set[str]]:
    """轻量静态提取 _role_* 标识与角色变量写入目标名（零 Node 解析）。"""
    role_vars: set[str] = set()
    stat_roles: set[str] = set()
    if isinstance(structured_draft, dict):
        rv = str(structured_draft.get("roleVar") or "").strip()
        if rv:
            role_vars.add(rv if rv.startswith("_role_") else f"_role_{rv}")
    if body:
        if "_role_" in body:
            role_vars.update(_PREFLIGHT_ROLE_VAR_RE.findall(body))
        if "stat_data" in body or '"path"' in body or "'path'" in body:
            for m in _PREFLIGHT_STAT_ROLE_WRITE_RE.finditer(body):
                target = (m.group(1) or m.group(2) or "").strip()
                if target and not target.startswith(("$", "<%")):
                    stat_roles.add(target)
    return role_vars, stat_roles


def _preflight_worldbook_index(source_dlc_path: Path | None = None) -> dict:
    """只读构建带 (path, mtime_ns, size) 缓存的轻量世界书目标/指令/变量索引。"""
    try:
        from src.core.safety import load_config

        config = load_config()
        paths = get_source_paths(config)
    except (OSError, ValueError, KeyError):
        return {"targets": set(), "norm_targets": set(), "directive_claims": {}, "role_vars": {}, "stat_roles": {}}

    if source_dlc_path is not None:
        paths["primary_dlc"] = source_dlc_path

    book_paths: list[tuple[str, Path]] = []
    seen_resolved: set[Path] = set()
    for role in ("official_worldbook", "candlc_framework", "primary_dlc", "char_archive_book"):
        candidates = current_source_books(role, None, config, source_dlc_path if role == "primary_dlc" else None)
        if not candidates and paths.get(role):
            candidates = [paths[role]]
        for p in candidates:
            if not p:
                continue
            fs = filesystem_path(p)
            if not fs.is_file():
                continue
            resolved = fs.resolve()
            if resolved in seen_resolved:
                continue
            seen_resolved.add(resolved)
            book_paths.append((role, p))

    stamp_items = []
    for role, p in book_paths:
        try:
            st = filesystem_path(p).stat()
            stamp_items.append((role, str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            continue
    cache_key = tuple(stamp_items)
    if cache_key in _PREFLIGHT_INDEX_CACHE:
        return _PREFLIGHT_INDEX_CACHE[cache_key]

    targets: set[str] = set()
    norm_targets: set[str] = set()
    directive_claims: dict[str, list[tuple[str, object, str, str]]] = defaultdict(list)
    role_vars: dict[str, list[tuple[str, object, str]]] = defaultdict(list)
    stat_roles: dict[str, list[tuple[str, object, str]]] = defaultdict(list)

    for role, p in book_paths:
        try:
            rows = _worldbook_rows(p)
        except (OSError, ValueError):
            continue
        book_name = p.name
        for idx, raw in enumerate(rows):
            if not isinstance(raw, dict):
                continue
            uid = raw.get("uid", idx)
            comment = str(raw.get("comment") or "")
            desc = _extract_entry_descriptor(raw, p.stem)
            tokens = set(desc.get("target_names") or ()) | {comment} | set(desc.get("specific_keys") or ())
            base = desc.get("base_title") or ""
            if base:
                tokens.add(base)
            for token in tokens:
                clean = str(token or "").strip()
                if clean:
                    targets.add(clean)
                    nk = _pack_engine._norm_compare_key(clean)
                    if nk:
                        norm_targets.add(nk)

            if raw.get("disable"):
                continue

            parsed = desc.get("parsed") or {}
            for kind_key, symbol in (("disable_targets", "!"), ("replace_targets", ">")):
                for target in parsed.get(kind_key) or ():
                    nk = _pack_engine._norm_compare_key(target)
                    if nk:
                        directive_claims[nk].append((book_name, uid, comment, symbol))

            content = str(raw.get("content") or "")
            if content and (role in ("primary_dlc", "char_archive_book") or "_role_" in content):
                rv_set, sr_set = _extract_var_claims(content)
                for rv in rv_set:
                    role_vars[rv].append((book_name, uid, comment))
                for sr in sr_set:
                    stat_roles[sr].append((book_name, uid, comment))

    index = {
        "targets": targets,
        "norm_targets": norm_targets,
        "directive_claims": dict(directive_claims),
        "role_vars": dict(role_vars),
        "stat_roles": dict(stat_roles),
    }
    if len(_PREFLIGHT_INDEX_CACHE) >= 4:
        _PREFLIGHT_INDEX_CACHE.clear()
    _PREFLIGHT_INDEX_CACHE[cache_key] = index
    return index


def preflight_single_entry(
    dossiers_dir: Path,
    dossier: dict,
    direction: dict,
    baseline: dict,
    *,
    source_dlc_path: Path | None = None,
) -> dict:
    """小版本迭代单条轻量增量排雷（锁外执行，目标 < 150ms）。"""
    from src.protocol.combat_guardrail import has_combat_content
    from src.protocol.dossier_guardrail import (
        check_dossier_revision,
        localize_rule_title,
        sanitize_finding_title,
    )

    started = perf_counter()
    checked_at = datetime.now(timezone.utc).isoformat()
    findings: list[dict] = []
    protocol_red = 0
    protocol_yellow = 0
    consistency_count = 0
    conflict_count = 0

    body = str(direction.get("formal_markdown") or "")
    draft = direction.get("structured_draft") if isinstance(direction.get("structured_draft"), dict) else {}
    graph = direction.get("event_graph") if isinstance(direction.get("event_graph"), dict) else {}
    kind = _catalog_kind(direction)
    wb_fields = direction.get("worldbook_fields") or (direction.get("tavern_binding") or {}).get("fields") or {}
    if not isinstance(wb_fields, dict):
        wb_fields = {}

    # 1. 生效战斗协议核查
    if kind == "character" and has_combat_content(body, draft):
        try:
            compliance = check_dossier_revision(
                {**direction, "name": dossier.get("name") or ""},
                lambda: baseline,
                force=False,
            )
        except Exception:
            compliance = None
        if isinstance(compliance, dict):
            counts = compliance.get("counts") or {}
            protocol_red = int(counts.get("red") or 0)
            protocol_yellow = int(counts.get("yellow") or 0)
            for card in compliance.get("cards") or []:
                if not isinstance(card, dict):
                    continue
                card_comp = card.get("compliance") if isinstance(card.get("compliance"), dict) else {}
                if card.get("exempted") is True or card_comp.get("exempted") is True:
                    continue
                if str(card.get("status") or card_comp.get("status") or "").strip().lower() == "exempted":
                    continue
                card_name = str(card.get("name") or "战斗项")
                raw_items = card_comp.get("findings")
                if not isinstance(raw_items, list):
                    raw_items = card.get("findings") if isinstance(card.get("findings"), list) else []
                for item in raw_items:
                    if not isinstance(item, dict):
                        continue
                    if item.get("exempted") is True or item.get("exception") is True:
                        continue
                    lvl = item.get("level")
                    if lvl not in ("red", "yellow"):
                        continue
                    rule_code = str(item.get("rule_id") or item.get("ruleId") or item.get("code") or "").strip()
                    raw_title = str(item.get("title") or "").strip()
                    cn_title = (
                        sanitize_finding_title(raw_title, rule_id=rule_code, card_name=card_name)
                        if raw_title
                        else localize_rule_title(rule_code, card_name=card_name)
                    )
                    findings.append(
                        {
                            "level": lvl,
                            "category": "protocol",
                            "rule_id": rule_code,
                            "ruleId": rule_code,
                            "cardName": card_name,
                            "title": cn_title,
                            "detail": str(item.get("reason") or item.get("hint") or "").strip(),
                        }
                    )
                    if len(findings) >= 12:
                        break
                if len(findings) >= 12:
                    break

    # 2. 单条确定性触发词检查（仅保留空白触发词与常驻冗余提示，不再用通用词表猜过宽词或强迫事件开 lazy_gate）
    raw_keys = wb_fields.get("key") if "key" in wb_fields else (graph.get("keys") if graph else None)
    secondary_keys = [
        str(k).strip()
        for k in (wb_fields.get("keysecondary") or [])
        if isinstance(k, str) and k.strip()
    ]
    is_constant = bool(wb_fields.get("constant"))
    if isinstance(raw_keys, list):
        blank_count = sum(1 for item in raw_keys if not isinstance(item, str) or not item.strip())
        if blank_count:
            consistency_count += 1
            findings.append(
                {
                    "level": "yellow",
                    "category": "trigger",
                    "title": "主触发词包含空白项",
                    "detail": f"检测到 {blank_count} 个空触发词，建议清理避免意外匹配。",
                }
            )
    if is_constant and secondary_keys:
        findings.append(
            {
                "level": "info",
                "category": "trigger",
                "title": "常驻条目同时填写了次要触发词",
                "detail": "条目已设为常驻（constant），次要关键词门控不会生效。",
            }
        )

    # 3. 与酒馆现装世界书的 [!] / [>] 指令断链、覆写冲突与变量冲突检查
    comment = str(wb_fields.get("comment") or "")
    parsed_dir = _pack_engine.parse_expansion_directives(comment) if comment else {}
    has_directives = bool(
        parsed_dir.get("disable_targets") or parsed_dir.get("replace_targets") or parsed_dir.get("require_targets")
    )
    own_role_vars, own_stat_roles = _extract_var_claims(body, draft)
    need_index = has_directives or bool(own_role_vars) or bool(own_stat_roles)

    binding = direction.get("tavern_binding") if isinstance(direction.get("tavern_binding"), dict) else {}
    own_uid = binding.get("uid")
    own_file = binding.get("filename")

    if need_index:
        index = _preflight_worldbook_index(source_dlc_path)
        has_indexed_books = bool(index["targets"])
        if has_directives and has_indexed_books:
            source_name = parsed_dir.get("expansion_name") or str(dossier.get("name") or "")
            for kind_key, symbol in (("disable_targets", "!"), ("replace_targets", ">"), ("require_targets", "<")):
                for target in parsed_dir.get(kind_key) or ():
                    nk = _pack_engine._norm_compare_key(target)
                    found = (target in index["targets"]) or (nk in index["norm_targets"])
                    if not found and not (symbol == "!" and _is_legacy_self_version(source_name, target)):
                        consistency_count += 1
                        findings.append(
                            {
                                "level": "yellow",
                                "category": "trigger",
                                "title": f"指令 [{symbol}{target}] 未命中现装条目",
                                "detail": f"当前酒馆已装世界书中未找到「{target}」，请核对目标标题或版本。",
                            }
                        )
                    if symbol in ("!", ">") and nk in index["directive_claims"]:
                        peers = [
                            (bk, uid, ttl, sym)
                            for bk, uid, ttl, sym in index["directive_claims"][nk]
                            if not (own_uid is not None and str(uid) == str(own_uid) and (not own_file or bk == own_file))
                        ]
                        if peers:
                            conflict_count += 1
                            sample = "、".join(f"{bk}#{uid}" for bk, uid, _, _ in peers[:3])
                            findings.append(
                                {
                                    "level": "yellow",
                                    "category": "conflict",
                                    "title": f"指令 [{symbol}{target}] 与现装条目覆写目标冲突",
                                    "detail": f"现装世界书中 {sample} 也对该目标声明了覆写/禁用指令。",
                                }
                            )

        for rv in sorted(own_role_vars):
            peers = [
                (bk, uid, ttl)
                for bk, uid, ttl in index["role_vars"].get(rv, ())
                if not (own_uid is not None and str(uid) == str(own_uid) and (not own_file or bk == own_file))
            ]
            if peers:
                conflict_count += 1
                sample = "、".join(f"{bk}#{uid}({ttl[:24]})" for bk, uid, ttl in peers[:2])
                findings.append(
                    {
                        "level": "yellow",
                        "category": "conflict",
                        "title": f"初始化标记变量 {rv} 与现装条目重名",
                        "detail": f"现装 {sample} 已使用同一变量名，可能互相覆盖初始化状态。",
                    }
                )

        for sr in sorted(own_stat_roles):
            peers = [
                (bk, uid, ttl)
                for bk, uid, ttl in index["stat_roles"].get(sr, ())
                if not (own_uid is not None and str(uid) == str(own_uid) and (not own_file or bk == own_file))
            ]
            if peers:
                conflict_count += 1
                sample = "、".join(f"{bk}#{uid}" for bk, uid, _ in peers[:2])
                findings.append(
                    {
                        "level": "yellow",
                        "category": "conflict",
                        "title": f"角色变量路径 stat_data.角色.{sr} 与现装条目重名",
                        "detail": f"现装 {sample} 也写入该角色变量路径，请确认是修订同一角色还是避免命名冲突。",
                    }
                )

    # 4. 真实 EJS 静态语法检验 + uid=7 MVU 路径校验 + 事件图拓扑体检
    parsed_ejs, syntax_findings = _preflight_ejs_syntax_check(body)
    for sf in syntax_findings:
        if sf.get("level") == "red":
            conflict_count += 1
        elif sf.get("level") == "yellow":
            consistency_count += 1
        findings.append(sf)

    # 兜底检测未走 Node 时的裸酒馆宏（与语法校验结果去重）
    if "<%" in body and not any(f.get("rule_id") == "EJS-MACRO-HAZARD" for f in syntax_findings):
        for block in _EJS_BLOCK_SCAN_RE.findall(body):
            if _PREFLIGHT_EJS_MACRO_RE.search(block):
                conflict_count += 1
                findings.append(
                    {
                        "level": "red",
                        "category": "conflict",
                        "rule_id": "EJS-MACRO-HAZARD",
                        "title": "EJS 代码块内直接包含酒馆宏",
                        "detail": "检测到 <% ... %> 块内存在 {{user}} / <user> / <char>，易触发官方变量红线报错。",
                    }
                )
                break
    if '"op"' in body or "'op'" in body:
        if _PREFLIGHT_FORBIDDEN_PATCH_OP_RE.search(body):
            conflict_count += 1
            findings.append(
                {
                    "level": "red",
                    "category": "conflict",
                    "rule_id": "PATCH-INVALID-ADD-OP",
                    "title": "检测到不兼容的 JSON Patch 操作 op: add",
                    "detail": "官方 MVU 变量更新仅支持 insert / replace / delta / remove / move，请替换 add。",
                }
            )

    mvu_findings = _preflight_mvu_check(body, comment, parsed_ejs, source_dlc_path)
    for mf in mvu_findings:
        if mf.get("level") == "red":
            conflict_count += 1
        elif mf.get("level") == "yellow":
            consistency_count += 1
        findings.append(mf)

    if graph:
        topo_findings = _preflight_event_graph_topology(graph)
        for tf in topo_findings:
            if tf.get("level") == "red":
                conflict_count += 1
            elif tf.get("level") == "yellow":
                consistency_count += 1
            findings.append(tf)

    # 统一清洗所有 findings 标题，确保绝无英文 rule_id 残留
    for item in findings:
        if not isinstance(item, dict):
            continue
        code = str(item.get("ruleId") or item.get("rule_id") or item.get("code") or "").strip()
        cname = str(item.get("cardName") or "").strip()
        item["title"] = sanitize_finding_title(item.get("title"), rule_id=code, card_name=cname)

    # 按严重度排序（红灯置顶、黄灯次之、提示垫底），避免关键红灯被截断
    level_rank = {"red": 0, "yellow": 1, "info": 2}
    findings.sort(key=lambda item: level_rank.get(str(item.get("level") or "info"), 3))

    red_finding_count = sum(1 for f in findings if f.get("level") == "red")
    yellow_finding_count = sum(1 for f in findings if f.get("level") == "yellow")
    red_total = max(protocol_red, red_finding_count)
    yellow_total = max(protocol_yellow, yellow_finding_count)
    has_red = red_total > 0
    has_warn = (
        yellow_total > 0
        or consistency_count > 0
        or conflict_count > 0
    )
    status = "error" if has_red else ("warn" if has_warn else "ok")
    elapsed_ms = round((perf_counter() - started) * 1000, 1)

    return {
        "status": status,
        "checkedAt": checked_at,
        "elapsedMs": elapsed_ms,
        "protocolRed": protocol_red,
        "protocolYellow": protocol_yellow,
        "redCount": red_total,
        "yellowCount": yellow_total,
        "consistencyCount": consistency_count,
        "conflictCount": conflict_count,
        "findings": findings[:30],
    }
