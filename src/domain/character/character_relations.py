"""Read one-hop and multi-hop relationships from literal character, event, draft, and save evidence."""

from __future__ import annotations

import json
import re
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from src.domain.character.character_panel import (
    WORLDLINE_ENTRY_ONLY,
    _SAVE_REF,
    _save_snapshot,
    character_name_from_title,
    resolve_worldline,
)
from src.domain.dossier.dossier_store import iter_dossiers
from src.core.scanner import extract_life_tier_and_race
from src.domain.dossier.dossier_workflow import _catalog_kind, view_url
from src.domain.dossier.dossier_worldbook import current_entry, current_source_books
from src.domain.entry_reader import _EVENT_CONTROL_KEYS, _MACHINE, _MARKUP
from src.domain.event.event_showcase import _CHARACTER_BODY, _CHARACTER_TITLE, _EVENT, _EVENT_TAGS
from src.domain.knowledge_base import SOURCE_LABELS, _TITLE_NOTE, classify_role_tagged_entry, _indexed_character_book, _normalized_character_name, _worldbook_rows, worldbook_entry
from src.core.portrait_cache import portrait_key
from src.core.safety import resolve_active_chat, filesystem_path, get_source_paths, sha256_bytes


_RELATION_HEAD = {"人物关系", "角色关系", "人际关系", "主要关系", "重要关系", "关键人物关系", "背景与关系", "目标与关系"}
_BACKGROUND_HEAD = {"背景故事", "人物背景", "关键经历", "背景与关系", "经历", "出身", "身世"}
_CAST_HEAD = {"参与者", "事件参与者", "出场人物", "登场人物", "登场角色", "主要人物"}
_AFFILIATION_HEAD = {"势力", "所属势力"}
_UNDECLARED_AFFILIATION = {"无", "暂无", "未知", "未注明", "未公开", "不明", "-", "—"}
_EVENT_META = _EVENT_CONTROL_KEYS | {"触发条件", "前置条件", "关键词", "触发", "要求", "requirements", "checkpoint"}
_NAMED_RELATION = re.compile(r"^(?:与|同)(.{2,36}?)(?:的关系|相识|结识|结盟|决裂)$")
_RELATION_WORD = re.compile(r"相识|结识|初遇|挚友|好友|亲生|托孤|监护|并肩|效忠|臣服|师徒|宿敌|造主|遗痕|"
                            r"留下.{0,12}残痕|破坏|背叛|救援|重创|眷属|夫妻|血亲|收养|母亲|父亲|结盟|决裂")
_RELATION_LEAD = re.compile(r"(?:遇见|认识|结识|效忠|臣服于|由|被|遭|救下|收养|跟随|向|与|同)$")
_RELATION_TAIL = re.compile(r"^(?:两人|二人)?(?:相识|结识|曾是|成为|是她的|是他的|重创|击败|主动救援)")
_DECLARED_ALIAS = re.compile(r"^\s*(?:[-*]\s+)?(?:称号|别名|别称|化名|曾用名)\s*[:：]\s*([^。；;]+)$")
_GROUP = re.compile(r"^(?:其他|所有|当地|麾下|镇压她的|战俘|玩家以外|暂无|未知)|(?:等人|[诸众]神|与子民|与部下)$")
_FIELD = re.compile(r"^(?P<indent>[ \t]*)(?P<md>#{1,6}[ \t]+)?(?P<bullet>[-*][ \t]+)?(?P<heading>[^:：。！？；]{1,38}?)[：:]\s*(?P<value>.*)$")
_MARKDOWN_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*#*\s*$")
_BRACKET_HEADING = re.compile(r"^(\s*)【([^】]{1,38})】\s*(.*)$")
_SYSTEM_BLOCK = re.compile(r"<!--\s*SYSTEM_COMMAND_START\s*-->[\s\S]*?(?:<!--\s*SYSTEM_COMMAND_END\s*-->|\Z)", re.I)
_SIGNAL_BLOCK = re.compile(r"<UpdateVariable\b[^>]*>[\s\S]*?(?:</UpdateVariable\s*>|\Z)", re.I)
_EVENT_OPEN = re.compile(r"^\s*<event\b[^>]*>\s*$", re.I)
_EVENT_CLOSE = re.compile(r"^\s*</event\s*>\s*$", re.I)
_ACTOR_CLAUSE = re.compile(r"^[^，。；！？：:]{0,12}?(?:已借|亲率|亲自|整肃|统筹|现身|出面|率领|带领|负责|"
                           r"接受|闯入|遭遇|参加|指挥|袭击|会见|救出|赶到|加入|下令|抵达|埋伏|撤离|交战|护送|接管|"
                           r"冲入|陷落|接应|持剑|在场|登场|守住|迎战|踏入|参与|破坏)")
_NON_APPEARANCE = re.compile(r"不|未|禁|只提到")
_RELATION_LABEL = re.compile(
    r"^(?:(?:彼此|两人|二人)?(?:是|曾是|成为|成了)(?:彼此|对方|她|他)?(?:多年|多年的|的)?|绝对效忠的)?"
    r"(挚友|好友|宿敌|造主|上下级|同僚|主君|师徒|亲生父母|血亲|夫妻|监护人|眷属|同伴)"
    r"(?=$|[，。；、！？（(]|之间|关系)"
)
_MAX_GRAPH_NODES = 18
_ADJACENCY_CACHE_MAX = 8
_ROLE_PRIORITY = {
    "primary_dlc": 0,
    "official_worldbook": 1,
    "bound_worldbook": 2,
    "char_archive_book": 3,
    "local_dossier": 4,
}
_GENERIC_EDGE_LABEL_RE = re.compile(r"^(?:原文 \d+ 处|同场事件|关联人物|.+记载)$")
_PLAYER_NODE_ID = "player:protagonist"


@dataclass(frozen=True)
class _Entry:
    ref: str
    role: str
    file: str
    uid: int
    title: str
    name: str
    aliases: tuple[str, ...]
    text: str
    disabled: bool = False
    dossier_id: str | None = None

    def identity(self) -> dict:
        if self.dossier_id:
            return {"name": self.name, "sourceRef": self.ref, "dossierId": self.dossier_id,
                    "sourceLabel": "本地编辑稿", "sourceFile": self.file, "uid": None}
        return {"name": self.name, "sourceRef": self.ref, "sourceLabel": SOURCE_LABELS[self.role],
                "sourceFile": self.file, "uid": self.uid}

    def source(self, port: int) -> dict:
        if self.dossier_id:
            return {**self.identity(), "kind": "draft", "title": self.title, "branchId": "main",
                    "viewURL": view_url(self.dossier_id, port=port)}
        return {**self.identity(), "kind": "worldbook", "title": self.title,
                "viewURL": view_url(port=port, sourceRef=self.ref, sourceMode="raw")}


_FILE_REF_RE = re.compile(r"^([a-z_]+):file:([^:]+):uid:(0|[1-9][0-9]*)$")
_PLAIN_REF_RE = re.compile(r"^([a-z_]+):uid:(0|[1-9][0-9]*)$")


def _canonical_ref(ref: str | None) -> str:
    if not isinstance(ref, str):
        return ""
    cleaned = ref.strip()
    if not cleaned:
        return ""
    match = _FILE_REF_RE.fullmatch(cleaned)
    if match and match[1] != "bound_worldbook":
        return f"{match[1]}:uid:{match[3]}"
    return cleaned


def _real_path_key(path: Path) -> str:
    return str(filesystem_path(path).resolve()).casefold()


def _uid_key(value) -> int | str:
    parsed = _uid(value)
    return parsed if parsed is not None else str(value)


def _uid(value):
    return int(value) if re.fullmatch(r"0|[1-9][0-9]*", str(value), re.ASCII) else None


def _declared_aliases(content):
    for _, line in _literal_lines(content):
        if match := _DECLARED_ALIAS.fullmatch(line):
            for name in re.split(r"[、，,/／]", match[1]):
                yield _normalized_character_name(name.strip(" \t“”「」《》"))


def _catalog_rows(role, filename, prefix, rows, indexed=()):
    profiles = {item["uid"]: item for item in indexed}
    by_uid = defaultdict(list)
    for offset, row in enumerate(rows):
        if isinstance(row, dict) and (uid := _uid(row.get("uid", offset))) is not None:
            by_uid[uid].append(row)
    for uid, entries in by_uid.items():
        # The original page also requires each UID to identify exactly one entry in its own file.
        if len(entries) != 1:
            continue
        raw = entries[0]
        disabled = bool(raw.get("disable"))
        title = str(raw.get("comment") or "")
        content = str(raw.get("content") or "")
        profile = profiles.get(uid, {})
        name = profile.get("portraitName") or character_name_from_title(title, role)
        ref = f"{prefix}:uid:{uid}"
        if name and classify_role_tagged_entry(title, content) != "character":
            continue
        if name:
            name = _TITLE_NOTE.sub("", name).strip()
            title_name = _TITLE_NOTE.sub("", character_name_from_title(title, role) or "").strip()
            variants = {name, title_name} - {""}
            # The book can establish a shortened name by using a name component as a trigger.
            # Other trigger keys are often places, skills, or unrelated story elements.
            parts = {word for value in variants for word in _normalized_character_name(value).split("·")}
            parts.update(_declared_aliases(content))
            for field in ("key", "keysecondary"):
                values = raw.get(field)
                if isinstance(values, list):
                    variants.update(key.strip() for key in values if isinstance(key, str)
                                    and len(key.strip()) >= 2 and _normalized_character_name(key) in parts)
            yield _Entry(ref, role, filename, uid, title, name, tuple(sorted(variants)), content, disabled)
        elif not disabled and _EVENT.search(title) and not title.startswith("[本体]") and (
            not _CHARACTER_TITLE.search(title) and not _CHARACTER_BODY.search(content)
        ):
            event_name = re.sub(r"^\[([^\]]+)\]", r"\1 · ", _EVENT_TAGS.sub("", title)).strip()
            yield _Entry(ref, role, filename, uid, title, event_name or title, (), content)


@lru_cache(maxsize=20)
def _index_book(role: str, path: Path, prefix: str, stamp: tuple[int, ...]) -> tuple[_Entry, ...]:
    return tuple(_catalog_rows(role, path.name, prefix, _worldbook_rows(path), _indexed_character_book(role, path)))


def _resolve_selected_path_key(
    selected_ref: str,
    config,
    paths: dict,
    paths_by_role_file: dict[tuple[str, str], str],
    paths_by_role_default: dict[str, str],
) -> tuple[str | None, int | str | None]:
    if match := _FILE_REF_RE.fullmatch(selected_ref):
        role, filename, uid_str = match.groups()
        uid_k = _uid_key(uid_str)
        if existing := paths_by_role_file.get((role, filename.casefold())):
            return existing, uid_k
        configured = paths.get(role)
        if configured is not None and configured.name.casefold() == filename.casefold():
            return _real_path_key(configured), uid_k
        try:
            from src.core.worldbook_discovery import worldbook_folder

            folder = worldbook_folder(config, role)
            if folder is not None:
                candidate = folder / filename
                if filesystem_path(candidate).is_file():
                    return _real_path_key(candidate), uid_k
        except (OSError, ValueError):
            pass
        return None, uid_k
    if match := _PLAIN_REF_RE.fullmatch(selected_ref):
        role, uid_str = match.groups()
        uid_k = _uid_key(uid_str)
        if existing := paths_by_role_default.get(role):
            return existing, uid_k
        configured = paths.get(role)
        if configured is not None:
            return _real_path_key(configured), uid_k
        return None, uid_k
    return None, None


def _load_books_with_stamps(
    service, config, paths, selected_ref
) -> tuple[dict[str, _Entry], dict[str, str], tuple[tuple[str, int, int, int], ...]]:
    _, books = service.character_books()
    if not service.source_dlc_path:
        books = list(books) + [
            ("official_worldbook", path, path != paths.get("official_worldbook"))
            for path in current_source_books("official_worldbook", None, config, None)
        ]

    entries: dict[str, _Entry] = {}
    ref_aliases: dict[str, str] = {}
    seen_files: set[str] = set()
    stamps: list[tuple[str, int, int, int]] = []
    by_real_key: dict[tuple[str, int | str], _Entry] = {}
    paths_by_role_file: dict[tuple[str, str], str] = {}
    paths_by_role_default: dict[str, str] = {}

    for role, path, versioned in books:
        try:
            real_key = _real_path_key(path)
        except OSError:
            continue
        paths_by_role_file.setdefault((role, path.name.casefold()), real_key)
        if not versioned:
            paths_by_role_default.setdefault(role, real_key)
        if real_key in seen_files:
            continue
        seen_files.add(real_key)
        prefix = f"{role}:file:{path.name}" if versioned else role
        try:
            info = filesystem_path(path).stat()
            stamp = (info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            stamps.append((real_key, *stamp))
            indexed = _index_book(role, path, prefix, stamp)
        except (OSError, ValueError):
            continue
        for entry in indexed:
            rkey = (real_key, _uid_key(entry.uid))
            if rkey in by_real_key:
                continue
            by_real_key[rkey] = entry
            entries[entry.ref] = entry

    if selected_ref and selected_ref not in entries:
        sel_path_key, sel_uid_key = _resolve_selected_path_key(
            selected_ref, config, paths, paths_by_role_file, paths_by_role_default
        )
        if sel_path_key is not None and sel_uid_key is not None:
            if existing := by_real_key.get((sel_path_key, sel_uid_key)):
                ref_aliases[selected_ref] = existing.ref
                return entries, ref_aliases, tuple(sorted(stamps))
            if sel_path_key in seen_files:
                # 该物理世界书已经完整索引过，此 UID 非有效角色/事件条目，无需重复加载整本书。
                return entries, ref_aliases, tuple(sorted(stamps))

        role, file, rows, raw_entry = worldbook_entry(selected_ref, paths)
        if role == "candlc_framework":
            raise ValueError("请打开角色条目查看关系。")
        existing_file_key = paths_by_role_file.get((role, file.casefold()))
        if existing_file_key is not None:
            raw_uid_key = _uid_key(raw_entry.get("uid", sel_uid_key))
            if existing := by_real_key.get((existing_file_key, raw_uid_key)):
                ref_aliases[selected_ref] = existing.ref
                return entries, ref_aliases, tuple(sorted(stamps))
            if existing_file_key in seen_files:
                return entries, ref_aliases, tuple(sorted(stamps))
        prefix = selected_ref.rsplit(":uid:", 1)[0]
        file_key = sel_path_key or f"{role}:{file.casefold()}"
        stamps.append((file_key, len(rows), 0, 0))
        for entry in _catalog_rows(role, file, prefix, rows):
            rkey = (file_key, _uid_key(entry.uid))
            if rkey in by_real_key:
                continue
            by_real_key[rkey] = entry
            entries[entry.ref] = entry
    return entries, ref_aliases, tuple(sorted(stamps))


def _load_books(service, config, paths, selected_ref) -> tuple[dict[str, _Entry], dict[str, str]]:
    entries, ref_aliases, _ = _load_books_with_stamps(service, config, paths, selected_ref)
    return entries, ref_aliases


def _books(service, config, paths, selected_ref):
    entries, _ = _load_books(service, config, paths, selected_ref)
    return entries


class _Names:
    def __init__(self, entries):
        self.by_name = defaultdict(dict)
        variants = set()
        for entry in entries:
            for name in entry.aliases:
                if not entry.disabled:
                    self.by_name[_normalized_character_name(name)][entry.ref] = entry
                    variants.add(name)
        alternatives = sorted(variants, key=lambda item: (-len(item), item))
        self.pattern = re.compile("|".join(map(re.escape, alternatives)), re.I) if alternatives else None

    def candidates(self, name):
        return tuple(self.by_name.get(_normalized_character_name(name), {}).values())

    def mentions(self, text):
        return self.pattern.finditer(text) if self.pattern else ()


def _named_prose(text, names):
    if not _RELATION_WORD.search(text):
        return
    for match in names.mentions(text):
        raw = match[0]
        lead = text[max(0, match.start() - 5):match.start()]
        tail = text[match.end():]
        if _RELATION_LEAD.search(lead) or _RELATION_TAIL.match(tail) or _ACTOR_CLAUSE.match(tail):
            yield raw


def _literal_lines(text):
    def blank(match):
        return "\n" * match[0].count("\n")

    plain = _MARKUP.sub(blank, _SIGNAL_BLOCK.sub(blank, _SYSTEM_BLOCK.sub(blank, text)))
    for number, (raw, visible) in enumerate(zip(text.splitlines(), plain.splitlines()), 1):
        stripped = raw.strip()
        if stripped and stripped == visible.strip():
            yield number, raw


def _field(line):
    if match := _BRACKET_HEADING.fullmatch(line):
        indent, heading, body = match.groups()
        return heading, body, len(indent), None, False
    if match := _FIELD.fullmatch(line):
        value = match.groupdict()
        return (value["heading"].strip("* \t【】"), value["value"], len(value["indent"]),
                len(value["md"].strip()) if value["md"] else None, bool(value["bullet"]))
    if match := _MARKDOWN_HEADING.fullmatch(line):
        level, heading = match.groups()
        return heading, "", 0, len(level), False
    heading = line.strip().strip("*【】")
    if heading in _RELATION_HEAD | _BACKGROUND_HEAD | _CAST_HEAD or _NAMED_RELATION.fullmatch(heading):
        return heading, "", len(line) - len(line.lstrip()), None, False
    return None


def _quote(line, raw):
    return {"line": line, "text": raw}


def _affiliation(text):
    explicit = {}
    for line, raw in _literal_lines(text):
        field = _field(raw)
        if field and field[0] in _AFFILIATION_HEAD:
            name = field[1].strip()
            if name and name not in _UNDECLARED_AFFILIATION:
                explicit.setdefault(name, _quote(line, raw))
    if len(explicit) == 1:
        name, quote = next(iter(explicit.items()))
        return {"name": name, "evidence": quote}
    return None


def _display_identity(entry, portraits, *, service=None, local_dossier=None):
    identity = {}
    url = portraits.get(entry.ref) or portraits.get(_canonical_ref(entry.ref))
    if url:
        identity.update(portraitKey=portrait_key(url), portraitUrl=url)
    if local_dossier is not None and service is not None:
        try:
            portrait, _, own_override = service._dossier_portrait_media(local_dossier)
        except Exception:
            portrait, own_override = None, {}
        has_own_override = isinstance(own_override, dict) and bool(own_override.get("hasOverride"))
        if portrait and (entry.dossier_id or has_own_override or not identity.get("portraitKey")):
            pkey = portrait.get("key") or portrait.get("portraitKey") or (
                portrait_key(portrait.get("url")) if portrait.get("url") else None
            )
            if pkey or portrait.get("url"):
                identity["portraitKey"] = pkey
                identity["portraitUrl"] = portrait.get("url")
    if entry.dossier_id:
        identity.setdefault("dossierId", entry.dossier_id)
    if affiliation := _affiliation(entry.text):
        identity["affiliation"] = {
            **affiliation, "sourceRef": entry.ref, "sourceFile": entry.file, "uid": entry.uid,
        }
    return identity


def _leaves_section(section, indent, md, bullet):
    section_indent, section_md = section
    if md is not None:
        return section_md is None or md <= section_md
    return section_md is None and not bullet and indent <= section_indent


def _relation_mentions(text, names):
    """Exact authored relationship passages; a name in an unrelated field is insufficient."""
    relation = background = None
    last_named = []
    for number, line in _literal_lines(text):
        field = _field(line)
        quote = _quote(number, line)
        if field is None:
            if relation and relation[2]:
                last_named.append(quote)
            elif background:
                for raw in _named_prose(line, names):
                    yield raw, [quote]
            continue
        label, value, indent, md, bullet = field
        if relation and _leaves_section(relation[:2], indent, md, bullet):
            if last_named:
                yield relation[2], last_named
                last_named = []
            relation = None
        if background and _leaves_section(background, indent, md, bullet):
            background = None
        named = _NAMED_RELATION.fullmatch(label)
        if named or label in _RELATION_HEAD:
            if last_named:
                yield relation[2], last_named
            if named and value:
                yield named[1], [quote]
                relation, last_named = None, []
                continue
            relation = (indent, md, named[1] if named else None)
            last_named = [quote] if named else []
            if value:
                for match in names.mentions(value):
                    yield match[0], [quote]
            continue
        if label in _BACKGROUND_HEAD:
            background = (indent, md)
        elif relation and relation[2]:
            last_named.append(quote)
        elif relation and (bullet or indent > relation[0]) and value and not _GROUP.search(label):
            yield label, [quote]
            continue
        if background:
            for raw in _named_prose(value or line, names):
                yield raw, [quote]
    if last_named:
        yield relation[2], last_named


def _event_occurrences(text, names):
    """Require cast fields or acting participants in the same written event stage."""
    lines = tuple(_literal_lines(text))
    has_stages = any(_EVENT_OPEN.fullmatch(raw) for _, raw in lines)
    stage = {} if not has_stages else None
    cast = skip = False
    for number, raw in lines:
        if _EVENT_OPEN.fullmatch(raw):
            stage, cast, skip = {}, False, False
            continue
        if _EVENT_CLOSE.fullmatch(raw):
            if stage:
                yield stage
            stage = None
            continue
        if stage is None or _MACHINE.match(raw):
            continue
        field = _field(raw)
        if field:
            label, value, _, _, bullet = field
            if label in _CAST_HEAD:
                cast, skip = True, False
            elif not bullet:
                cast = False
                skip = label.lower() in _EVENT_META
        else:
            value = raw
        if skip:
            continue
        if cast:
            for match in names.mentions(raw):
                stage.setdefault(match[0], _quote(number, raw))
            continue
        for match in names.mentions(value):
            if (action := _ACTOR_CLAUSE.match(value[match.end():])) and not _NON_APPEARANCE.search(action[0]):
                stage.setdefault(match[0], _quote(number, raw))
    if stage:
        yield stage


def _target(raw, candidates, port):
    result = {"mentionedName": raw}
    if len(candidates) == 1:
        entry = candidates[0]
        dest = (view_url(entry.dossier_id, port=port) if entry.dossier_id
                else view_url(port=port, sourceRef=entry.ref, panelFrom="entry") + "#character-relations")
        return {**result, "resolution": "matched", "target": {**entry.identity(), "viewURL": dest}}
    if candidates:
        return {**result, "resolution": "ambiguous", "candidates": [entry.identity() for entry in candidates]}
    return {**result, "resolution": "missing"}


def _record(edges, key, payload, evidence):
    item = edges.setdefault(key, {**payload, "evidence": []})
    for quote in evidence:
        if quote not in item["evidence"]:
            item["evidence"].append(quote)


def _same_character(left, right):
    return left.ref == right.ref or _normalized_character_name(left.name) == _normalized_character_name(right.name)


def _matches_subject(candidates, subject):
    return candidates and all(_same_character(entry, subject) for entry in candidates)


def _self_link(edge, subject, identity):
    if edge["resolution"] == "player":
        return False
    raw_identity_name = _TITLE_NOTE.sub("", str(identity.get("name") or "")).strip()
    names = {_normalized_character_name(raw_identity_name)} - {""}
    for part in _normalized_character_name(raw_identity_name).split("·"):
        if len(part) >= 2:
            names.add(part)
    if subject:
        names.update(_normalized_character_name(name) for name in subject.aliases)
    identity_did = identity.get("dossierId")
    for target in (edge.get("target", {}), *edge.get("candidates", ())):
        if (subject and target.get("sourceRef") == subject.ref
                or (identity_did and target.get("dossierId") == identity_did)
                or _normalized_character_name(target.get("name", "")) in names):
            return True
    return _normalized_character_name(edge["mentionedName"]) in names


def _edge_label(edge):
    if "event" in edge:
        return "同场事件"
    if edge["resolution"] == "player":
        for quote in edge["evidence"]:
            if quote["field"].endswith(".好感度"):
                return f'好感 {quote["text"]}'
        return "命定契约" if any(quote["text"] == "true" for quote in edge["evidence"]) else "命定契约未建立"
    if edge["source"]["kind"] != "save":
        for quote in edge["evidence"]:
            field = _field(quote["text"])
            text = (field[1] or field[0]) if field else quote["text"]
            if match := _RELATION_LABEL.match(text.strip().strip("*").replace("**", "")):
                return match[1]
    return f'原文 {len(edge["evidence"])} 处'


def _collect_relations(subject, draft, entries, names, port):
    edges = {}
    draft_did = draft[0].get("dossierId") if draft else None
    for entry in (item for item in entries.values() if item.aliases and not item.disabled):
        if draft_did and entry.dossier_id == draft_did:
            continue
        source = entry.source(port)
        for raw, evidence in _relation_mentions(entry.text, names):
            candidates = names.candidates(raw)
            if subject and entry.ref == subject.ref:
                if subject in candidates:
                    continue
                direction, other = "outgoing", _target(raw, candidates, port)
            elif subject and not _same_character(entry, subject) and _matches_subject(candidates, subject):
                direction, other = "incoming", _target(entry.name, (entry,), port)
            else:
                continue
            key = (source.get("sourceRef") or source.get("dossierId"), direction, other.get("target", {}).get("sourceRef") or raw)
            _record(edges, key, {**other, "direction": direction, "source": source}, evidence)
    if draft:
        source, body = draft
        for raw, evidence in _relation_mentions(body, names):
            candidates = names.candidates(raw)
            if subject and subject in candidates:
                continue
            other = _target(raw, candidates, port)
            key = (source["dossierId"], "outgoing", other.get("target", {}).get("sourceRef") or raw)
            _record(edges, key, {**other, "direction": "outgoing", "source": source}, evidence)
    return list(edges.values())


def _collect_events(subject, entries, names, port):
    if not subject:
        return []
    edges = {}
    for entry in (item for item in entries.values() if not item.aliases and not item.disabled):
        title_label = re.match(r"^\[([^\]]+)\]", _EVENT_TAGS.sub("", entry.title))
        for stage in _event_occurrences(entry.text, names):
            found = [quote for raw, quote in stage.items() if _matches_subject(names.candidates(raw), subject)]
            if not found:
                continue
            subject_quote = found[0]
            for raw, quote in stage.items():
                candidates = names.candidates(raw)
                if subject in candidates:
                    continue
                other = _target(raw, candidates, port)
                source = entry.source(port)
                key = (entry.ref, other.get("target", {}).get("sourceRef") or other["mentionedName"])
                _record(edges, key, {**other, "source": source,
                                     "event": {"name": entry.name, "sourceRef": entry.ref,
                                               "label": title_label[1] if title_label else entry.name,
                                               "viewURL": view_url(port=port, view="events", sourceRef=entry.ref)}}, (subject_quote, quote))
    return list(edges.values())


def _save_relations(
    subject,
    names,
    path,
    selected,
    swipe,
    port,
    *,
    fallback_protagonist_name: str = "",
    save_id: str = "",
):
    if not path or not (snapshot := _save_snapshot(path, int(selected[1]) if selected else None, swipe)):
        return []
    actors, line, active_swipe, raw_record = snapshot
    ref = f"primary_chat:line:{line}"
    source = {
        "kind": "save",
        "title": f"聊天第 {line} 行",
        "sourceLabel": "选定存档" if selected else "当前存档",
        "sourceFile": path.name,
        "sourceRef": ref,
        "line": line,
        "floor": line,
        "swipe": active_swipe,
        "sha256": sha256_bytes(raw_record),
        "viewURL": view_url(port=port, sourceRef=ref, sourceMode="raw"),
        **({"saveId": save_id} if save_id else {}),
    }
    raw_obj = json.loads(raw_record)
    variables = raw_obj.get("variables")
    if isinstance(variables, list):
        variables = variables[active_swipe]
    if not isinstance(variables, dict) or not isinstance(variables.get("stat_data"), dict):
        meta = raw_obj.get("chat_metadata")
        if isinstance(meta, dict) and isinstance(meta.get("variables"), dict):
            variables = meta["variables"]
    protagonist = (variables or {}).get("stat_data", {}).get("主角") if isinstance(variables, dict) else None
    real_player_name = ""
    if isinstance(protagonist, dict) and isinstance(name := protagonist.get("姓名"), str) and name.strip():
        real_player_name = name.strip()
    elif isinstance(fallback_protagonist_name, str) and fallback_protagonist_name.strip():
        real_player_name = fallback_protagonist_name.strip()
    player = {"mentionedName": real_player_name or "玩家主角", "resolution": "player"}
    if real_player_name:
        player["playerName"] = real_player_name
    edges = {}
    for actor, row in actors.items():
        if not isinstance(actor, str) or not isinstance(row, dict):
            continue
        owners = names.candidates(actor)
        is_subject = subject in owners
        if is_subject:
            evidence = [{"line": line, "floor": line, "field": f"stat_data.关系列表.{actor}.{field}", "text": json.dumps(value)}
                        for field in ("好感度", "命定契约") if (value := row.get(field)) is not None
                        and type(value) in ((int, float) if field == "好感度" else (bool,))]
            if evidence:
                _record(edges, (actor, "player"), {**player, "direction": "outgoing", "source": source}, evidence)
        for field in ("身份", "背景故事"):
            body = row.get(field)
            if not isinstance(body, str):
                continue
            for _, raw in _literal_lines(body):
                for mentioned in _named_prose(raw, names):
                    candidates = names.candidates(mentioned)
                    if _matches_subject(owners, subject) and subject not in candidates:
                        direction = "outgoing"
                        other = _target(mentioned, candidates, port)
                    elif not is_subject and _matches_subject(candidates, subject):
                        direction = "incoming"
                        other = _target(actor, owners, port)
                    else:
                        continue
                    key = (actor, direction, other.get("target", {}).get("sourceRef") or other["mentionedName"])
                    quote = {**_quote(line, raw), "floor": line, "field": f"stat_data.关系列表.{actor}.{field}"}
                    _record(edges, key, {**other, "direction": direction, "source": source}, (quote,))
    return list(edges.values())


def _graph_record(edges, owner, other, label, source, evidence):
    key = (owner["id"], other["id"], source.get("sourceRef") or source.get("dossierId"), label)
    _record(edges, key, {"from": owner["id"], "to": other["id"], "mentionedName": other["name"],
                         "resolution": "matched", "direction": "outgoing", "target": other,
                         "label": label, "source": source}, evidence)


def _table_relationships(text):
    # The cell describes its row owner: “乙的上司” in 甲's row means 甲 supervises 乙.
    for clause in re.split(r"[；;\n]+", text):
        clause = clause.strip()
        target, sep, role = clause.partition("的")
        if sep and target.strip() and role.strip():
            yield target.strip(), role.strip(), clause


def _save_peer_mentions(owner, fields, names):
    for key in ("人物关系", "角色关系", "人际关系", "关系"):
        record = fields.get(key)
        if isinstance(record, dict):
            for other, relation in record.items():
                if isinstance(relation, str) and relation.strip():
                    yield other, relation.strip(), {"field": f"关系列表.{owner}.{key}.{other}", "text": relation}

    for key in ("身份", "背景故事", "心里话", "状态备注", "备注"):
        value = fields.get(key)
        for body in value if isinstance(value, list) else [value]:
            if not isinstance(body, str):
                continue
            for _, raw in _literal_lines(body):
                for sentence in filter(None, re.split(r"(?<=[。！？；])", raw)):
                    evidence = {"field": f"关系列表.{owner}.{key}", "text": sentence}
                    if key in ("身份", "背景故事"):
                        for name in _named_prose(sentence, names):
                            yield name, key + "记载", evidence
                    for match in names.mentions(sentence):
                        # Only an explicit first-person collaboration in this actor's own voice.
                        if (key == "心里话" and re.search(r"我(?:与|和|跟|同)$", sentence[:match.start()])
                                and re.match(r"(?:姑娘|先生|女士|阁下)?(?:配合|合作|协作|并肩)", sentence[match.end():])):
                            yield match[0], "协作", evidence


@dataclass
class _GlobalRelationIndex:
    fingerprint: tuple
    entries: dict[str, _Entry]
    ref_aliases: dict[str, str]
    local_dossiers_by_ref: dict[str, dict]
    names: _Names
    canonical_ref_by_ref: dict[str, str]
    player_node: dict | None
    adjacency: dict[str, list[dict]]


_ADJACENCY_CACHE: OrderedDict[tuple, _GlobalRelationIndex] = OrderedDict()


def clear_relation_index_cache() -> None:
    """清空全库关系邻接表缓存（主要用于测试或显式重置）。"""
    _ADJACENCY_CACHE.clear()


def _dossier_stamps(dossiers_dir: Path | None) -> tuple[tuple[str, int, int, int], ...]:
    if not dossiers_dir:
        return ()
    root = filesystem_path(dossiers_dir)
    if not root.is_dir():
        return ()
    stamps: list[tuple[str, int, int, int]] = []
    try:
        for path in root.glob("*.json"):
            try:
                info = path.stat()
                stamps.append((path.name, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
            except OSError:
                continue
    except OSError:
        return ()
    stamps.sort()
    return tuple(stamps)


def _chat_stamp(
    chat_path: Path | None,
    selected_line: int | None,
    swipe: int | None,
    include_acu: bool,
) -> tuple | None:
    if not chat_path:
        return None
    try:
        real_key = _real_path_key(chat_path)
        info = filesystem_path(chat_path).stat()
        return (real_key, info.st_size, info.st_mtime_ns, info.st_ctime_ns, selected_line, swipe, bool(include_acu))
    except OSError:
        return None


def _merge_local_dossiers_into_entries(
    entries: dict[str, _Entry],
    ref_aliases: dict[str, str],
    dossiers_dir: Path | None,
    *,
    active_dossier_id: str | None = None,
    active_subject: _Entry | None = None,
) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """将本地角色草稿纳入关系条目集合（已绑定现装条目的不重复建节点，返回本地草稿索引）。"""
    local_dossiers_by_ref: dict[str, dict] = {}
    bound_drafts_by_ref: dict[str, list[dict]] = defaultdict(list)
    worldbook_by_canon_ref: dict[str, _Entry] = {}
    worldbook_by_norm_name: dict[str, list[_Entry]] = defaultdict(list)
    for wb_entry in entries.values():
        if wb_entry.aliases and not wb_entry.disabled:
            worldbook_by_canon_ref[wb_entry.ref] = wb_entry
            worldbook_by_canon_ref[_canonical_ref(wb_entry.ref)] = wb_entry
            worldbook_by_norm_name[_normalized_character_name(wb_entry.name)].append(wb_entry)

    for local_dossier in iter_dossiers(dossiers_dir=dossiers_dir):
        if _catalog_kind(local_dossier) != "character":
            continue
        did = local_dossier["dossier_id"]
        clean_name = _TITLE_NOTE.sub("", str(local_dossier.get("name") or "")).strip()
        if not clean_name:
            continue
        norm_name = _normalized_character_name(clean_name)
        binding_ref = (local_dossier.get("tavern_binding") or {}).get("ref") or (
            local_dossier.get("tavern_binding") or {}
        ).get("sourceRef")
        origin_ref = local_dossier.get("origin_source_ref") or (
            (local_dossier.get("lineage_origin") or {}).get("source_ref")
            if isinstance(local_dossier.get("lineage_origin"), dict) else None
        )
        matched_wb = None
        for cand_ref in (binding_ref, origin_ref):
            if isinstance(cand_ref, str) and cand_ref.strip():
                resolved_cand = ref_aliases.get(cand_ref.strip(), cand_ref.strip())
                matched_wb = (
                    worldbook_by_canon_ref.get(resolved_cand)
                    or worldbook_by_canon_ref.get(_canonical_ref(resolved_cand))
                )
                if matched_wb is not None:
                    break
        if matched_wb is None and active_dossier_id and did == active_dossier_id and active_subject is not None:
            matched_wb = active_subject
        if matched_wb is None and norm_name in worldbook_by_norm_name:
            if len(worldbook_by_norm_name[norm_name]) == 1:
                matched_wb = worldbook_by_norm_name[norm_name][0]
            else:
                continue
        if matched_wb is not None:
            local_dossiers_by_ref.setdefault(matched_wb.ref, local_dossier)
            bound_drafts_by_ref[matched_wb.ref].append(local_dossier)
            continue

        body = local_dossier.get("formal_markdown") or ""
        variants = {clean_name}
        for part in norm_name.split("·"):
            if len(part) >= 2 and part not in worldbook_by_norm_name:
                variants.add(part)
        for alias in _declared_aliases(body):
            if len(alias) >= 2 and alias not in worldbook_by_norm_name:
                variants.add(alias)
        local_ref = f"dossier:{did}"
        local_entry = _Entry(
            ref=local_ref,
            role="local_dossier",
            file="本地编辑稿",
            uid=0,
            title=clean_name,
            name=clean_name,
            aliases=tuple(sorted(variants)),
            text=body,
            disabled=False,
            dossier_id=did,
        )
        entries[local_ref] = local_entry
        local_dossiers_by_ref[local_ref] = local_dossier

    return local_dossiers_by_ref, bound_drafts_by_ref


def _build_canonical_ref_map(entries: dict[str, _Entry]) -> dict[str, str]:
    """仅对跨书规范化主名完全一致的角色条目建立代表节点映射（保留不同名角色的歧义语义）。"""
    by_norm_name: dict[str, list[_Entry]] = defaultdict(list)
    for entry in entries.values():
        if entry.aliases and not entry.disabled:
            norm = _normalized_character_name(entry.name)
            if norm:
                by_norm_name[norm].append(entry)
    mapping: dict[str, str] = {}
    for group in by_norm_name.values():
        group.sort(key=lambda e: (_ROLE_PRIORITY.get(e.role, 9), e.ref))
        primary = group[0].ref
        for entry in group:
            mapping[entry.ref] = primary
    return mapping


def _extract_affinity_and_contract(evidence: list[dict]) -> tuple[float | None, bool]:
    affinity: float | None = None
    contract = False
    for quote in evidence:
        field = str(quote.get("field") or "")
        text = str(quote.get("text") or "").strip()
        if field.endswith(".好感度") or field == "好感度":
            try:
                val = float(text)
                if affinity is None or abs(val) > abs(affinity):
                    affinity = val
            except ValueError:
                pass
        elif field.endswith(".命定契约") or field == "命定契约":
            if text.lower() in {"true", "是", "1"}:
                contract = True
    return affinity, contract


def _get_relation_index(
    service,
    config,
    paths,
    selected_ref: str | None,
    *,
    chat_path: Path | None = None,
    selected_line: int | None = None,
    swipe: int | None = None,
    include_acu: bool = False,
    fallback_protagonist_name: str = "",
    protagonist_avatar: str = "",
    save_id: str = "",
) -> _GlobalRelationIndex:
    """构建或命中带缓存失效校验的轻量全库关系邻接表（世界书 + 本地草稿 + 事件 + 存档关系表）。"""
    entries, ref_aliases, book_stamps = _load_books_with_stamps(service, config, paths, selected_ref)
    dossiers_dir = getattr(service.dossiers, "dossiers_dir", None)
    d_stamps = _dossier_stamps(dossiers_dir)
    c_stamp = _chat_stamp(chat_path, selected_line, swipe, include_acu)
    fingerprint = (book_stamps, d_stamps, c_stamp, int(service.port), str(save_id or ""), str(fallback_protagonist_name or ""))

    cached = _ADJACENCY_CACHE.get(fingerprint)
    if cached is not None:
        _ADJACENCY_CACHE.move_to_end(fingerprint)
        return cached

    port = service.port
    merged_entries = dict(entries)
    local_dossiers_by_ref, bound_drafts_by_ref = _merge_local_dossiers_into_entries(
        merged_entries, ref_aliases, dossiers_dir
    )
    names = _Names(merged_entries.values())
    canonical_ref_by_ref = _build_canonical_ref_map(merged_entries)

    def canon(ref_id: str) -> str:
        return canonical_ref_by_ref.get(ref_id, ref_id)

    def resolve_unique(raw: str) -> str | None:
        cands = names.candidates(raw)
        if not cands:
            return None
        canon_ids = {canon(c.ref) for c in cands}
        if len(canon_ids) == 1:
            return next(iter(canon_ids))
        exact = [c for c in cands if _normalized_character_name(c.name) == _normalized_character_name(raw)]
        exact_ids = {canon(c.ref) for c in exact}
        if len(exact_ids) == 1:
            return next(iter(exact_ids))
        return None

    edge_map: dict[tuple, dict] = {}

    def add_edge(
        u_id: str,
        v_id: str,
        label: str,
        source: dict,
        evidence: list[dict] | tuple[dict, ...],
        *,
        channel: str,
        event: dict | None = None,
    ) -> None:
        if not u_id or not v_id or u_id == v_id:
            return
        u_entry = merged_entries.get(u_id)
        v_entry = merged_entries.get(v_id)
        if u_entry and v_entry and _same_character(u_entry, v_entry):
            return
        src_key = source.get("sourceRef") or source.get("dossierId") or source.get("sourceFile") or ""
        key = (u_id, v_id, channel, src_key, label)
        item = edge_map.get(key)
        if item is None:
            item = {
                "from": u_id,
                "to": v_id,
                "label": label,
                "source": source,
                "evidence": [],
                "channel": channel,
                "affinity": None,
                "contract": False,
                **({"event": event} if event else {}),
            }
            edge_map[key] = item
        for quote in evidence:
            if quote not in item["evidence"]:
                item["evidence"].append(quote)
        aff, contract = _extract_affinity_and_contract(item["evidence"])
        if aff is not None and (item["affinity"] is None or abs(aff) > abs(item["affinity"])):
            item["affinity"] = aff
        if contract:
            item["contract"] = True

    # 1) 世界书角色关系 + 纯本地草稿关系
    for entry in merged_entries.values():
        if not entry.aliases or entry.disabled:
            continue
        u_id = canon(entry.ref)
        source = entry.source(port)
        channel = "draft" if entry.dossier_id else "worldbook"
        for raw, evidence in _relation_mentions(entry.text, names):
            v_id = resolve_unique(raw)
            if not v_id or v_id == u_id:
                continue
            label = _edge_label({"source": source, "resolution": "matched", "evidence": evidence})
            add_edge(u_id, v_id, label, source, evidence, channel=channel)

    # 2) 绑定到现装条目的本地草稿关系
    for wb_ref, dossiers in bound_drafts_by_ref.items():
        u_id = canon(wb_ref)
        for dossier in dossiers:
            body = dossier.get("formal_markdown") or ""
            if not body:
                continue
            source = {
                "kind": "draft",
                "sourceLabel": "本地编辑稿",
                "name": dossier.get("name") or "",
                "title": dossier.get("name") or "",
                "dossierId": dossier["dossier_id"],
                "branchId": "main",
                "revision": dossier.get("revision"),
                "viewURL": view_url(dossier["dossier_id"], port=port),
            }
            for raw, evidence in _relation_mentions(body, names):
                v_id = resolve_unique(raw)
                if not v_id or v_id == u_id:
                    continue
                label = _edge_label({"source": source, "resolution": "matched", "evidence": evidence})
                add_edge(u_id, v_id, label, source, evidence, channel="draft")

    # 3) 事件同场关联
    for entry in merged_entries.values():
        if entry.aliases or entry.disabled:
            continue
        title_label = re.match(r"^\[([^\]]+)\]", _EVENT_TAGS.sub("", entry.title))
        event_info = {
            "name": entry.name,
            "sourceRef": entry.ref,
            "label": title_label[1] if title_label else entry.name,
            "viewURL": view_url(port=port, view="events", sourceRef=entry.ref),
        }
        source = entry.source(port)
        for stage in _event_occurrences(entry.text, names):
            resolved_stage: dict[str, dict] = {}
            for raw, quote in stage.items():
                uid_node = resolve_unique(raw)
                if uid_node:
                    resolved_stage.setdefault(uid_node, quote)
            stage_nodes = sorted(resolved_stage.items())
            for idx in range(len(stage_nodes)):
                u_id, u_quote = stage_nodes[idx]
                for jdx in range(idx + 1, len(stage_nodes)):
                    v_id, v_quote = stage_nodes[jdx]
                    ev_quotes = [u_quote] if u_quote == v_quote else [u_quote, v_quote]
                    add_edge(u_id, v_id, "同场事件", source, ev_quotes, channel="event", event=event_info)

    # 4) 存档关系（stat_data.关系列表 + ACU 重要角色表）
    player_node: dict | None = None
    if chat_path and c_stamp is not None:
        snapshot = _save_snapshot(chat_path, selected_line, swipe)
        protag_name = str(fallback_protagonist_name or "").strip()
        if snapshot:
            actors, line, active_swipe, raw_record = snapshot
            ref = f"primary_chat:line:{line}"
            save_source = {
                "kind": "save",
                "title": f"聊天第 {line} 行",
                "sourceLabel": "选定存档" if selected_line is not None else "当前存档",
                "sourceFile": chat_path.name,
                "sourceRef": ref,
                "line": line,
                "floor": line,
                "swipe": active_swipe,
                "sha256": sha256_bytes(raw_record),
                "viewURL": view_url(port=port, sourceRef=ref, sourceMode="raw"),
                **({"saveId": save_id} if save_id else {}),
            }
            variables = json.loads(raw_record).get("variables")
            if isinstance(variables, list):
                variables = variables[active_swipe]
            protagonist = (variables or {}).get("stat_data", {}).get("主角") if isinstance(variables, dict) else None
            if isinstance(protagonist, dict) and isinstance(pname := protagonist.get("姓名"), str) and pname.strip():
                protag_name = pname.strip()
            player_node = {
                "id": _PLAYER_NODE_ID,
                "name": protag_name or "玩家主角",
                "resolution": "player",
                "nodeKind": "protagonist",
                **({"playerName": protag_name} if protag_name else {}),
                **({"portraitUrl": protagonist_avatar} if protagonist_avatar else {}),
            }
            for actor, row in actors.items():
                if not isinstance(actor, str) or not isinstance(row, dict):
                    continue
                owner_id = resolve_unique(actor)
                if not owner_id:
                    continue
                evidence = [
                    {"line": line, "floor": line, "field": f"stat_data.关系列表.{actor}.{field}", "text": json.dumps(value)}
                    for field in ("好感度", "命定契约")
                    if (value := row.get(field)) is not None
                    and type(value) in ((int, float) if field == "好感度" else (bool,))
                ]
                if evidence:
                    p_label = _edge_label({"source": save_source, "resolution": "player", "evidence": evidence})
                    add_edge(owner_id, _PLAYER_NODE_ID, p_label, save_source, evidence, channel="save")
                for mentioned, m_label, m_evidence in _save_peer_mentions(actor, row, names):
                    target_id = resolve_unique(mentioned)
                    if target_id and target_id != owner_id:
                        add_edge(
                            owner_id,
                            target_id,
                            m_label,
                            save_source,
                            [{**m_evidence, "line": line, "floor": line}],
                            channel="save",
                        )

        if include_acu:
            from src.domain.character.chat_relation_table import read_chat_relation_table

            norm_protag = _normalized_character_name(protag_name) if protag_name else ""

            def resolve_table_actor(raw_name: str) -> str | None:
                norm_raw = _normalized_character_name(raw_name)
                if norm_protag and norm_raw == norm_protag:
                    return _PLAYER_NODE_ID
                return resolve_unique(raw_name)

            for row in read_chat_relation_table(filesystem_path(chat_path)):
                owner_id = resolve_table_actor(row["owner"])
                if not owner_id:
                    continue
                table_ref = f"primary_chat:line:{row['line']}"
                table_source = {
                    "kind": "save",
                    "title": f"聊天第 {row['line']} 行",
                    "sourceLabel": "当前存档",
                    "sourceFile": chat_path.name,
                    "sourceRef": table_ref,
                    "line": row["line"],
                    "floor": row["line"],
                    "swipe": 0,
                    "viewURL": view_url(port=port, sourceRef=table_ref, sourceMode="raw"),
                    **({"saveId": save_id} if save_id else {}),
                }
                for raw_target, t_label, clause in _table_relationships(row["text"]):
                    target_id = resolve_table_actor(raw_target)
                    if not target_id or target_id == owner_id:
                        continue
                    if _PLAYER_NODE_ID in (owner_id, target_id) and player_node is None:
                        player_node = {
                            "id": _PLAYER_NODE_ID,
                            "name": protag_name or "玩家主角",
                            "resolution": "player",
                            "nodeKind": "protagonist",
                            **({"playerName": protag_name} if protag_name else {}),
                            **({"portraitUrl": protagonist_avatar} if protagonist_avatar else {}),
                        }
                    ev = {"field": row["field"], "line": row["line"], "floor": row["line"], "text": clause}
                    add_edge(owner_id, target_id, t_label, table_source, [ev], channel="table")

    adjacency: dict[str, list[dict]] = defaultdict(list)
    for edge in edge_map.values():
        adjacency[edge["from"]].append(edge)
        adjacency[edge["to"]].append(edge)

    result = _GlobalRelationIndex(
        fingerprint=fingerprint,
        entries=merged_entries,
        ref_aliases=ref_aliases,
        local_dossiers_by_ref=local_dossiers_by_ref,
        names=names,
        canonical_ref_by_ref=canonical_ref_by_ref,
        player_node=player_node,
        adjacency=dict(adjacency),
    )
    _ADJACENCY_CACHE[fingerprint] = result
    while len(_ADJACENCY_CACHE) > _ADJACENCY_CACHE_MAX:
        _ADJACENCY_CACHE.popitem(last=False)
    return result


def _entry_to_graph_node(
    entry: _Entry,
    port: int,
    *,
    hop: int,
    portraits: dict,
    service=None,
    local_dossier: dict | None = None,
) -> dict:
    dest = (
        view_url(entry.dossier_id, port=port)
        if entry.dossier_id
        else view_url(port=port, sourceRef=entry.ref, panelFrom="entry") + "#character-relations"
    )
    disp = _display_identity(entry, portraits, service=service, local_dossier=local_dossier)
    return {
        **entry.identity(),
        **disp,
        "id": entry.ref,
        "hop": hop,
        "viewURL": dest,
    }


def _player_graph_node(
    base: dict | None,
    service,
    *,
    hop: int,
    player_name: str | None = None,
    protagonist_avatar: str | None = None,
) -> dict:
    resolved_name = (player_name or (base or {}).get("playerName") or (base or {}).get("name") or "").strip()
    name = resolved_name or "玩家主角"
    node: dict = {
        "id": _PLAYER_NODE_ID,
        "name": name,
        "resolution": "player",
        "nodeKind": "protagonist",
        "hop": hop,
    }
    if resolved_name and resolved_name != "玩家主角":
        node["playerName"] = resolved_name
    avatar = (protagonist_avatar or (base or {}).get("portraitUrl") or "").strip()
    if avatar:
        node["portraitUrl"] = avatar
        if key_match := re.search(r"[?&]key=([a-f0-9]{64})\b", avatar):
            node["portraitKey"] = key_match.group(1)
    elif portrait := service.player_portraits().get("玩家主角"):
        node["portraitKey"] = portrait.get("portraitKey")
        node["portraitUrl"] = portrait.get("portraitUrl")
    return node


_DATABASE_BOOK_HINT_RE = re.compile(r"(?:数据库|TavernDB|重要角色表|数据表)", re.I)


def _classify_evidence_kind(source: dict | None, *, edge: dict | None = None) -> str:
    src = source if isinstance(source, dict) else {}
    kind = str(src.get("kind") or "").strip().lower()
    channel = str((edge or {}).get("channel") or "").strip().lower()
    if kind in ("save", "protagonist_save") or channel in ("save", "table"):
        return "save_stat"
    if (edge and edge.get("event")) or channel == "event" or kind == "event":
        return "event_entry"
    if kind in ("draft", "protagonist"):
        return "dossier"
    src_ref = str(src.get("sourceRef") or "")
    src_file = str(src.get("sourceFile") or "")
    src_title = str(src.get("title") or src.get("name") or "")
    if (
        src_ref.startswith(("database_worldbook:", "haewood_db:"))
        or _DATABASE_BOOK_HINT_RE.search(src_file)
        or _DATABASE_BOOK_HINT_RE.search(src_title)
    ):
        return "database_entry"
    return "worldbook_entry"


def _tag_edge_evidence_provenance(edge: dict, *, active_save_id: str = "") -> None:
    if not isinstance(edge, dict):
        return
    src = edge.get("source") if isinstance(edge.get("source"), dict) else {}
    ev_kind = _classify_evidence_kind(src, edge=edge)
    edge["evidenceKind"] = ev_kind
    ev_list = edge.get("evidence")
    if not isinstance(ev_list, list):
        return
    book_name = str(src.get("sourceFile") or "")
    entry_name_val = str(
        ((edge.get("event") or {}).get("name") if isinstance(edge.get("event"), dict) else "")
        or src.get("title")
        or src.get("name")
        or ""
    )
    save_id_val = str(src.get("saveId") or active_save_id or "")
    for quote in ev_list:
        if not isinstance(quote, dict):
            continue
        quote["evidenceKind"] = ev_kind
        if ev_kind == "save_stat":
            floor_val = quote.get("floor") or quote.get("line") or src.get("floor") or src.get("line")
            if floor_val is not None:
                try:
                    quote["floor"] = int(floor_val)
                except (TypeError, ValueError):
                    pass
            if book_name:
                quote.setdefault("chatFile", book_name)
            if save_id_val and save_id_val != WORLDLINE_ENTRY_ONLY:
                quote.setdefault("saveId", save_id_val)
        elif ev_kind in ("database_entry", "worldbook_entry", "event_entry"):
            quote["bookName"] = book_name
            quote["entryName"] = entry_name_val
        elif ev_kind == "dossier":
            quote["dossierId"] = str(src.get("dossierId") or "")
            quote["entryName"] = entry_name_val


def _enrich_result_evidence(result: dict, *, active_save_id: str = "") -> dict:
    for edge in result.get("relations") or ():
        _tag_edge_evidence_provenance(edge, active_save_id=active_save_id)
    for edge in result.get("eventLinks") or ():
        _tag_edge_evidence_provenance(edge, active_save_id=active_save_id)
    graph = result.get("graph")
    if isinstance(graph, dict):
        for edge in graph.get("edges") or ():
            _tag_edge_evidence_provenance(edge, active_save_id=active_save_id)
        sh = graph.get("secondHop")
        if isinstance(sh, dict):
            for edge in sh.get("edges") or ():
                _tag_edge_evidence_provenance(edge, active_save_id=active_save_id)
    return result


def _dedupe_pair_edges(edges: list[dict]) -> list[dict]:
    """同一对节点优先保留人物/存档/ACU直接关系边；无直接关系边时再保留事件同场边。"""
    by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for edge in edges:
        pair = tuple(sorted((edge["from"], edge["to"])))
        by_pair[pair].append(edge)
    selected: list[dict] = []
    for pair_edges in by_pair.values():
        non_event = [e for e in pair_edges if e.get("channel") != "event"]
        chosen = non_event if non_event else pair_edges
        merged: dict[tuple, dict] = {}
        for e in chosen:
            src_key = e["source"].get("sourceRef") or e["source"].get("dossierId") or e["source"].get("sourceFile") or ""
            mkey = (e["from"], e["to"], src_key, e["label"])
            if mkey not in merged:
                merged[mkey] = {**e, "evidence": list(e["evidence"])}
            else:
                for q in e["evidence"]:
                    if q not in merged[mkey]["evidence"]:
                        merged[mkey]["evidence"].append(q)
        selected.extend(merged.values())
    return selected


def _select_second_hop(
    index: _GlobalRelationIndex,
    *,
    center_canon_ids: set[str],
    one_hop_canon_to_node: dict[str, dict],
    used_norm_names: set[str],
    budget: int,
    port: int,
    portraits: dict,
    service,
    exclude_player: bool = False,
) -> dict:
    """按共享度/亲密度/提及频次择优筛选二跳关联节点与边，严格控制在总上限内。"""
    if budget <= 0 or not one_hop_canon_to_node:
        return {"nodes": [], "edges": []}

    one_hop_canon_ids = set(one_hop_canon_to_node.keys())
    candidates: dict[str, dict] = {}

    for u_canon, u_node in one_hop_canon_to_node.items():
        for adj_edge in index.adjacency.get(u_canon, ()):
            w_canon = adj_edge["to"] if adj_edge["from"] == u_canon else adj_edge["from"]
            if w_canon in center_canon_ids or w_canon in one_hop_canon_ids:
                continue
            if exclude_player and w_canon == _PLAYER_NODE_ID:
                continue
            if w_canon == _PLAYER_NODE_ID:
                w_name = (index.player_node or {}).get("name") or "玩家主角"
            else:
                w_entry = index.entries.get(w_canon)
                if w_entry is None or w_entry.disabled or not w_entry.aliases:
                    continue
                w_name = w_entry.name
            w_norm = _normalized_character_name(w_name)
            if not w_norm or w_norm in used_norm_names:
                continue

            info = candidates.get(w_canon)
            if info is None:
                info = {
                    "id": w_canon,
                    "name": w_name,
                    "norm": w_norm,
                    "bridges": {},
                    "edges": [],
                    "max_affinity": 0.0,
                    "has_contract": False,
                    "has_non_event": False,
                    "has_explicit_label": False,
                    "evidence_count": 0,
                }
                candidates[w_canon] = info
            info["bridges"][u_node["id"]] = u_node["name"]
            info["edges"].append((u_canon, u_node, adj_edge))
            if adj_edge.get("affinity") is not None:
                info["max_affinity"] = max(info["max_affinity"], abs(float(adj_edge["affinity"])))
            if adj_edge.get("contract"):
                info["has_contract"] = True
            if adj_edge.get("channel") != "event":
                info["has_non_event"] = True
            if adj_edge.get("label") and not _GENERIC_EDGE_LABEL_RE.match(adj_edge["label"]):
                info["has_explicit_label"] = True
            info["evidence_count"] += len(adj_edge.get("evidence") or ())

    ranked: list[tuple[float, int, int, str, dict]] = []
    for info in candidates.values():
        score = (
            len(info["bridges"]) * 25.0
            + min(info["max_affinity"], 100.0) * 0.4
            + (20.0 if info["has_contract"] else 0.0)
            + (12.0 if info["has_explicit_label"] else 0.0)
            + (10.0 if info["has_non_event"] else 4.0)
            + min(info["evidence_count"], 10) * 3.0
        )
        ranked.append((score, len(info["bridges"]), info["evidence_count"], info["name"], info))

    ranked.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3]))

    chosen_nodes: list[dict] = []
    chosen_by_id: dict[str, dict] = {}
    chosen_raw_edges: list[dict] = []
    taken_norms = set(used_norm_names)

    for score, _, _, _, info in ranked:
        if len(chosen_nodes) >= budget:
            break
        if info["norm"] in taken_norms:
            continue
        taken_norms.add(info["norm"])
        w_canon = info["id"]
        if w_canon == _PLAYER_NODE_ID:
            node = _player_graph_node(index.player_node, service, hop=2)
        else:
            entry = index.entries[w_canon]
            node = _entry_to_graph_node(
                entry,
                port,
                hop=2,
                portraits=portraits,
                service=service,
                local_dossier=index.local_dossiers_by_ref.get(w_canon),
            )
        node["viaIds"] = list(info["bridges"].keys())
        node["viaNames"] = list(info["bridges"].values())
        node["score"] = round(score, 2)
        chosen_nodes.append(node)
        chosen_by_id[w_canon] = node

        for u_canon, u_node, adj_edge in info["edges"]:
            if adj_edge["from"] == u_canon:
                frm, to = u_node["id"], node["id"]
                target_node = node
            else:
                frm, to = node["id"], u_node["id"]
                target_node = u_node
            if frm == to:
                continue
            chosen_raw_edges.append({
                "from": frm,
                "to": to,
                "kind": "second_hop",
                "hop": 2,
                "mentionedName": target_node["name"],
                "resolution": "player" if target_node.get("resolution") == "player" else "matched",
                "direction": "outgoing",
                "target": target_node,
                "label": adj_edge["label"],
                "source": adj_edge["source"],
                "evidence": list(adj_edge["evidence"]),
                "channel": adj_edge.get("channel"),
                **({"event": adj_edge["event"]} if adj_edge.get("event") else {}),
            })

    deduped = _dedupe_pair_edges(chosen_raw_edges)
    for edge in deduped:
        edge.pop("channel", None)
    return {"nodes": chosen_nodes, "edges": deduped}


def _build_character_graph(
    *,
    subject_id: str,
    subject_canon_id: str | None,
    identity: dict,
    relations: list[dict],
    index: _GlobalRelationIndex,
    port: int,
    portraits: dict,
    service,
    max_nodes: int = _MAX_GRAPH_NODES,
) -> dict:
    """为普通角色（现装与本地草稿）统一生成含 1 跳 + 邻居 peer 互连边 + 精选二跳的 graph。"""
    center = {**identity, "id": subject_id, "isSubject": True, "hop": 0}
    subject_norm_names: set[str] = set()
    for name_val in (
        identity.get("name"),
        (identity.get("installedIdentity") or {}).get("name"),
    ):
        norm = _normalized_character_name(name_val or "")
        if norm:
            subject_norm_names.add(norm)
    if subject_canon_id and (subj_entry := index.entries.get(subject_canon_id)):
        norm = _normalized_character_name(subj_entry.name)
        if norm:
            subject_norm_names.add(norm)

    center_canon_ids = {subject_id}
    if subject_canon_id:
        center_canon_ids.add(subject_canon_id)

    def canon(ref_id: str) -> str:
        return index.canonical_ref_by_ref.get(ref_id, ref_id)

    # 收集全部 1 跳直连目标及其权重，超出 17 人时择优截断
    candidate_nodes: dict[str, dict] = {}
    candidate_canon_id: dict[str, str | None] = {}
    candidate_scores: dict[str, float] = defaultdict(float)
    raw_direct_edges: list[tuple[str, dict]] = []

    for edge in relations:
        res = edge.get("resolution")
        if res == "player":
            nid = _PLAYER_NODE_ID
            c_id: str | None = _PLAYER_NODE_ID
            if nid not in candidate_nodes:
                node = _player_graph_node(
                    index.player_node, service, hop=1, player_name=edge.get("playerName")
                )
                if edge.get("playerPortrait"):
                    node.setdefault("portraitKey", edge["playerPortrait"].get("portraitKey"))
                    node.setdefault("portraitUrl", edge["playerPortrait"].get("portraitUrl"))
                candidate_nodes[nid] = node
                candidate_canon_id[nid] = c_id
            aff, contract = _extract_affinity_and_contract(edge.get("evidence") or [])
            candidate_scores[nid] += 35.0 + min(abs(aff or 0.0), 100.0) * 0.4 + (20.0 if contract else 0.0)
        elif target := edge.get("target"):
            tref = target.get("sourceRef") or (f"dossier:{target['dossierId']}" if target.get("dossierId") else "")
            if not tref:
                continue
            c_id = canon(tref)
            if c_id in center_canon_ids:
                continue
            tnorm = _normalized_character_name(target.get("name") or "")
            if tnorm in subject_norm_names:
                continue
            nid = tref
            # 若同一规范化角色已出现（不同书分身），合并到已选 ID
            existing_nid = next((k for k, v in candidate_canon_id.items() if v == c_id), None)
            if existing_nid is not None:
                nid = existing_nid
            elif nid not in candidate_nodes:
                node = {**target, "id": nid, "hop": 1}
                candidate_nodes[nid] = node
                candidate_canon_id[nid] = c_id
            candidate_scores[nid] += 20.0 + min(len(edge.get("evidence") or []), 10) * 3.0
            if edge.get("label") and not _GENERIC_EDGE_LABEL_RE.match(edge["label"]):
                candidate_scores[nid] += 10.0
        else:
            raw_name = edge.get("mentionedName") or ""
            norm_raw = _normalized_character_name(raw_name)
            if not norm_raw or norm_raw in subject_norm_names:
                continue
            nid = f"name:{res}:{norm_raw}"
            c_id = None
            if nid not in candidate_nodes:
                candidate_nodes[nid] = {
                    "id": nid,
                    "name": raw_name,
                    "resolution": res,
                    "hop": 1,
                    **({"candidates": edge["candidates"]} if edge.get("candidates") else {}),
                }
                candidate_canon_id[nid] = None
            candidate_scores[nid] += 5.0 + len(edge.get("evidence") or [])

        raw_direct_edges.append((nid, edge))

    max_one_hop = max(0, max_nodes - 1)
    ordered_ids = sorted(
        candidate_nodes.keys(),
        key=lambda k: (-candidate_scores[k], candidate_nodes[k].get("name") or "", k),
    )[:max_one_hop]
    kept_ids = set(ordered_ids)

    base_nodes: dict[str, dict] = {subject_id: center}
    used_norm_names = set(subject_norm_names)
    one_hop_canon_to_node: dict[str, dict] = {}
    for nid in ordered_ids:
        node = candidate_nodes[nid]
        base_nodes[nid] = node
        nnorm = _normalized_character_name(node.get("name") or "")
        if nnorm:
            used_norm_names.add(nnorm)
        c_id = candidate_canon_id.get(nid)
        if c_id is not None:
            one_hop_canon_to_node[c_id] = node

    # 构建 1 跳直连边
    base_edges: list[dict] = []
    direct_seen: set[tuple] = set()
    for nid, edge in raw_direct_edges:
        if nid not in kept_ids or nid == subject_id:
            continue
        is_incoming = edge.get("direction") == "incoming"
        frm = nid if is_incoming else subject_id
        to = subject_id if is_incoming else nid
        src_key = edge["source"].get("sourceRef") or edge["source"].get("dossierId") or ""
        ekey = (frm, to, src_key, edge.get("label") or "")
        if ekey in direct_seen:
            continue
        direct_seen.add(ekey)
        base_edges.append({
            **edge,
            "from": frm,
            "to": to,
            "kind": "direct",
            "hop": 1,
        })

    # 提取 1 跳邻居之间的 peer 互连边（来自全库邻接索引）
    peer_raw: list[dict] = []
    peer_pair_seen: set[tuple] = set()
    one_hop_canon_ids = set(one_hop_canon_to_node.keys())
    for u_canon, u_node in one_hop_canon_to_node.items():
        for adj_edge in index.adjacency.get(u_canon, ()):
            v_canon = adj_edge["to"] if adj_edge["from"] == u_canon else adj_edge["from"]
            if v_canon not in one_hop_canon_ids or v_canon == u_canon:
                continue
            v_node = one_hop_canon_to_node[v_canon]
            if u_node["id"] == v_node["id"]:
                continue
            frm_node = u_node if adj_edge["from"] == u_canon else v_node
            to_node = v_node if adj_edge["from"] == u_canon else u_node
            src_key = adj_edge["source"].get("sourceRef") or adj_edge["source"].get("dossierId") or ""
            pkey = (frm_node["id"], to_node["id"], adj_edge.get("channel"), src_key, adj_edge["label"])
            if pkey in peer_pair_seen:
                continue
            peer_pair_seen.add(pkey)
            peer_raw.append({
                "from": frm_node["id"],
                "to": to_node["id"],
                "kind": "peer",
                "hop": 1,
                "mentionedName": to_node["name"],
                "resolution": "player" if to_node.get("resolution") == "player" else "matched",
                "direction": "outgoing",
                "target": to_node,
                "label": adj_edge["label"],
                "source": adj_edge["source"],
                "evidence": list(adj_edge["evidence"]),
                "channel": adj_edge.get("channel"),
                **({"event": adj_edge["event"]} if adj_edge.get("event") else {}),
            })
    peer_deduped = _dedupe_pair_edges(peer_raw)
    for edge in peer_deduped:
        edge.pop("channel", None)
        base_edges.append(edge)

    # 精选二跳关联人（严格受 max_nodes=18 总上限约束）
    budget = max(0, max_nodes - len(base_nodes))
    second_hop = _select_second_hop(
        index,
        center_canon_ids=center_canon_ids,
        one_hop_canon_to_node=one_hop_canon_to_node,
        used_norm_names=used_norm_names,
        budget=budget,
        port=port,
        portraits=portraits,
        service=service,
        exclude_player=False,
    )

    return {
        "subjectId": subject_id,
        "nodes": list(base_nodes.values()),
        "edges": base_edges,
        "secondHop": second_hop,
        "maxNodes": max_nodes,
    }


def protagonist_relations(service, *, save=None, record=None, with_worldbook=True, saves_by_id=None):
    from src.domain.protagonist.tavern_saves import get_tavern_save_protagonist

    port = service.port
    config, _ = service.character_books()
    paths = get_source_paths(config)
    entries = _books(service, config, paths, None)
    installed = {row["sourceRef"] for row in service.tavern_characters(include_build=False)["characters"]}
    names = _Names(entry for ref, entry in entries.items() if ref in installed)
    portraits = service.installed_portraits()
    local = {}
    local_names = defaultdict(list)
    for dossier in iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir):
        if _catalog_kind(dossier) == "character":
            local[dossier["dossier_id"]] = dossier
            local_names[_normalized_character_name(dossier["name"])].append(dossier["dossier_id"])

    @lru_cache(maxsize=512)
    def resolve(raw, ref=None, dossier_id=None):
        if ref not in installed:
            candidates = names.candidates(raw)
            exact = [e for e in candidates if _normalized_character_name(e.name) == _normalized_character_name(raw)]
            matches = exact or candidates
            ref = matches[0].ref if len(matches) == 1 else None
        ids = local_names.get(_normalized_character_name(raw), [])
        if dossier_id not in local:
            dossier_id = ids[0] if len(ids) == 1 else None
        if ref in installed and ref in entries:
            entry = entries[ref]
            return {**entry.identity(), **_display_identity(entry, portraits), "id": ref,
                    "lifeTier": extract_life_tier_and_race(entry.text)[0],
                    "viewURL": view_url(port=port, sourceRef=ref, sourceMode="reading"),
                    **({"dossierId": dossier_id} if dossier_id else {})}
        if dossier_id:
            from src.domain.character.rehearsal import _extract_stage_media

            dossier = local[dossier_id]
            actor = {"id": dossier_id, "name": dossier["name"], "dossierId": dossier_id,
                     "branchId": "main", "viewURL": view_url(dossier_id, port=port)}
            portrait, _, _ = _extract_stage_media(service, actor, dossier.get("formal_markdown") or "",
                                                   {"dossier": dossier, "direction": dossier})
            if portrait:
                actor.update(portraitKey=portrait.get("key"), portraitUrl=portrait.get("cardUrl") or portrait.get("url"))
            return actor
        return None

    rows = []
    record = record or {}
    saves = [save] if save else []
    for binding in record.get("save_bindings", []):
        if isinstance(binding, dict) and binding.get("save_id"):
            sid = binding["save_id"]
            if isinstance(saves_by_id, dict):
                if sid in saves_by_id:
                    saves.append(saves_by_id[sid])
                continue
            try:
                saves.append(get_tavern_save_protagonist(sid))
            except FileNotFoundError:
                pass
    subject = record or save
    subject_id = subject.get("protagonist_id") or subject["save_id"]
    subject_url = view_url(port=port, view="protagonist", **({"protagonist": subject_id} if record else {"save": subject_id}))
    identity = {"name": subject["name"], "sourceRef": subject_id, "viewURL": subject_url}
    if with_worldbook:
        portrait_url = service.protagonist_portrait_url(save=save, record=record or None)
        if portrait_url:
            identity["portraitUrl"] = portrait_url
    save_sources = {}
    for saved in saves:
        source = {"kind": "protagonist_save", "sourceRef": saved["save_id"], "sourceFile": saved["chat_file"],
                  "sourceLabel": "酒馆存档", "viewURL": view_url(port=port, view="protagonist", save=saved["save_id"])}
        save_sources[saved["save_id"]] = source
        rows.extend((item, source) for item in saved.get("relations_preview", []))
    source = {"kind": "protagonist", "sourceLabel": "主控编辑稿", **identity}
    for partner in record.get("custom_start", {}).get("partners", []):
        if isinstance(partner, dict) and partner.get("name"):
            fields = {label: partner[key] for key, label in (("opening_relation", "关系定位"), ("affinity", "好感度"),
                      ("comment", "备注")) if partner.get(key) not in (None, "")}
            rows.append(({"name": partner["name"], "fields": fields, "ref": partner.get("source_ref"),
                          "dossier": partner.get("source_dossier_id")}, source))
    for link in record.get("causal_web", []):
        if isinstance(link, dict) and link.get("item_kind") == "partner" and link.get("item_name"):
            rows.append(({"name": link["item_name"], "fields": {"同行缘由": link.get("origin_cause", "")}}, source))

    center = {**identity, "id": subject_id, "isSubject": True, "hop": 0}
    nodes = {subject_id: center}
    edges, preview = {}, {}
    for item, source in rows:
        name = item["name"]
        if _normalized_character_name(name) == _normalized_character_name(identity["name"]):
            continue
        target = resolve(name, item.get("ref"), item.get("dossier"))
        fields = item.get("fields", {})
        label = fields.get("关系定位") or fields.get("关系") or (f"好感 {fields['好感度']}" if "好感度" in fields else "关联人物")
        if not isinstance(label, str):
            label = "关联人物"
        preview[name] = {**item, "label": label, "matchedSourceRef": (target or {}).get("sourceRef"),
                         "matchedDossierId": (target or {}).get("dossierId"),
                         "portraitUrl": (target or {}).get("portraitUrl"), "portraitKey": (target or {}).get("portraitKey"),
                         "lifeTier": (target or {}).get("lifeTier") or item.get("lifeTier"), "viewURL": (target or {}).get("viewURL")}
        if not target:
            continue
        nodes[target["id"]] = {**target, "hop": 1}
        evidence = [{"field": k, "text": ("、".join(map(str, v)) if isinstance(v, list) else
                     ("是" if v else "否") if isinstance(v, bool) else str(v))} for k, v in fields.items()
                    if k not in _RELATION_HEAD and k != "背景故事" and not isinstance(v, dict)]
        _graph_record(edges, center, nodes[target["id"]], label, source, evidence or [{"field": "关联人物", "text": name}])

    second_hop = {"nodes": [], "edges": []}
    if with_worldbook:
        from src.domain.character.chat_relation_table import read_chat_relation_table

        primary_chat_path = None
        # Each selected chat contributes its own snapshot. A database in a different chat
        # (or an external database worldbook) does not establish a relationship in this one.
        for saved in saves:
            filename = saved.get("chat_file", "")
            chats_dir = paths.get("chats_dir")
            if not chats_dir or not filename or Path(filename).name != filename:
                continue
            candidate_chat = chats_dir / filename
            if primary_chat_path is None and filesystem_path(candidate_chat).is_file():
                primary_chat_path = candidate_chat
            source = save_sources[saved["save_id"]]
            for row in read_chat_relation_table(filesystem_path(candidate_chat)):
                owner = center if _normalized_character_name(row["owner"]) == _normalized_character_name(saved["name"]) else resolve(row["owner"])
                if not owner:
                    continue
                for raw, label, clause in _table_relationships(row["text"]):
                    target = center if _normalized_character_name(raw) == _normalized_character_name(saved["name"]) else resolve(raw)
                    if not target or owner["id"] == target["id"]:
                        continue
                    owner_node = center if owner["id"] == subject_id else {**owner, "hop": 1}
                    target_node = center if target["id"] == subject_id else {**target, "hop": 1}
                    nodes.update({owner_node["id"]: owner_node, target_node["id"]: target_node})
                    evidence = {"field": row["field"], "line": row["line"], "text": clause}
                    _graph_record(edges, owner_node, target_node, label, source, [evidence])

        # Restrict the 1-hop book parser to this roster; worldbook/draft second-hop neighbors
        # are surfaced cleanly in graph.secondHop under the global 18-node cap.
        roster = []
        for node in nodes.values():
            entry = entries.get(node["id"])
            roster.append(entry or _Entry(node["id"], "", "", 0, node["name"], node["name"], (node["name"],), ""))
        roster_names = _Names(roster)

        def record_mention(owner, raw, source, evidence, label=None):
            candidates = roster_names.candidates(raw)
            if len(candidates) != 1 or candidates[0].ref == owner["id"]:
                return
            target = nodes[candidates[0].ref]
            label = label or _edge_label({"source": source, "resolution": "matched", "evidence": evidence})
            _graph_record(edges, owner, target, label, source, evidence)

        for entry in entries.values():
            if entry.disabled or not entry.aliases:
                continue
            owners = roster_names.candidates(entry.name)
            if len(owners) == 1:
                for raw, evidence in _relation_mentions(entry.text, roster_names):
                    record_mention(nodes[owners[0].ref], raw, entry.source(port), evidence)
        for node in nodes.values():
            if dossier := local.get(node.get("dossierId")):
                source = {"kind": "draft", "sourceLabel": "本地编辑稿", "dossierId": dossier["dossier_id"],
                          "branchId": "main", "revision": dossier.get("revision"), "viewURL": view_url(dossier["dossier_id"], port=port)}
                for raw, evidence in _relation_mentions(dossier.get("formal_markdown") or "", roster_names):
                    record_mention(node, raw, source, evidence)
        for item, source in rows:
            if source["kind"] != "protagonist_save":
                continue
            owner = resolve(item["name"])
            if owner:
                for raw, label, evidence in _save_peer_mentions(item["name"], item.get("fields", {}), roster_names):
                    record_mention(owner, raw, source, [evidence], label)

        # 通过轻量全库邻接索引补齐主控的精选二跳世界书/草稿关联（总上限 18 人）
        rel_index = _get_relation_index(
            service,
            config,
            paths,
            None,
            chat_path=primary_chat_path,
            selected_line=None,
            swipe=None,
            include_acu=bool(primary_chat_path),
        )
        one_hop_canon_to_node: dict[str, dict] = {}
        used_norm_names = {_normalized_character_name(identity["name"]), _normalized_character_name("玩家主角")} - {""}
        for nid, node in nodes.items():
            if nid == subject_id:
                continue
            nnorm = _normalized_character_name(node.get("name") or "")
            if nnorm:
                used_norm_names.add(nnorm)
            lookup_ref = node.get("sourceRef") or (f"dossier:{node['dossierId']}" if node.get("dossierId") else nid)
            c_id = rel_index.canonical_ref_by_ref.get(lookup_ref, lookup_ref)
            if c_id in rel_index.entries:
                one_hop_canon_to_node[c_id] = node
        budget = max(0, _MAX_GRAPH_NODES - len(nodes))
        second_hop = _select_second_hop(
            rel_index,
            center_canon_ids={subject_id, _PLAYER_NODE_ID},
            one_hop_canon_to_node=one_hop_canon_to_node,
            used_norm_names=used_norm_names,
            budget=budget,
            port=port,
            portraits=portraits,
            service=service,
            exclude_player=True,
        )

    graph_edges = []
    for edge in edges.values():
        is_direct = subject_id in (edge["from"], edge["to"])
        graph_edges.append({**edge, "kind": "direct" if is_direct else "peer", "hop": 1})
    relations = []
    for edge in graph_edges:
        if subject_id == edge["from"]:
            relations.append(edge)
        elif subject_id == edge["to"]:
            other = nodes[edge["from"]]
            relations.append({**edge, "direction": "incoming", "target": other, "mentionedName": other["name"]})
    all_edges_for_sources = (*graph_edges, *second_hop["edges"])
    return {"subject": identity, "relations": relations, "eventLinks": [],
            "graph": {
                "subjectId": subject_id,
                "nodes": list(nodes.values()),
                "edges": graph_edges,
                "secondHop": second_hop,
                "maxNodes": _MAX_GRAPH_NODES,
            },
            "sources": list({e["source"].get("sourceRef") or e["source"].get("dossierId"): e["source"] for e in all_edges_for_sources}.values()),
            "relations_preview": list(preview.values())}


def character_relations(service, args: dict) -> dict:
    if "protagonistId" in args or "protagonistSave" in args:
        from src.domain.protagonist.store import load_protagonist
        from src.domain.protagonist.tavern_saves import get_tavern_save_protagonist
        if sum(bool(args.get(k)) for k in ("protagonistId", "protagonistSave", "refId", "dossierId")) != 1:
            raise ValueError("请选择一份主控或角色档案。")
        if args.get("protagonistId"):
            res = protagonist_relations(service, record=load_protagonist(args["protagonistId"], protagonists_dir=service.protagonists_dir))
            return _enrich_result_evidence(res)
        save_rec = get_tavern_save_protagonist(args["protagonistSave"])
        res = protagonist_relations(service, save=save_rec)
        return _enrich_result_evidence(res, active_save_id=str(save_rec.get("save_id") or ""))

    ref, dossier_id = args.get("refId"), args.get("dossierId")
    branch, version = args.get("branchId", "main"), args.get("versionId")
    if any(value is not None and not isinstance(value, str) for value in (ref, dossier_id, branch, version)) \
            or bool(ref) == bool(dossier_id) or (ref and ("branchId" in args or version)):
        raise ValueError("请选择一个酒馆角色，或一个档案的方向与版本。")
    requested_save_id = str(args.get("saveId") or "").strip()
    save_ref, swipe = args.get("saveRef") or "current", args.get("swipe")
    if requested_save_id == WORLDLINE_ENTRY_ONLY:
        save_ref = "none"
    selected = _SAVE_REF.fullmatch(str(save_ref))
    if not selected and save_ref not in ("none", "current"):
        raise ValueError("请选择配置中的主聊天及有效存档行。")
    if swipe is not None and (not selected or not re.fullmatch(r"[0-9]{1,6}", str(swipe))):
        raise ValueError("明确选择一行存档后再指定滑选。")

    port = service.port
    config, _ = service.character_books()
    paths = get_source_paths(config)
    if service.source_dlc_path:
        paths = {"primary_dlc": service.source_dlc_path}
    draft = None
    active_dossier = None
    char_name_hint = None
    if dossier_id:
        dossier, direction = service.dossiers.load_direction({"dossierId": dossier_id, "branchId": branch})
        active_dossier = dossier
        char_name_hint = dossier.get("name")
        if version:
            direction = service.dossiers.version(dossier_id, version, branch)
        if _catalog_kind(direction) != "character":
            raise ValueError("请打开角色档案查看关系。")
        installed, _ = current_entry(dossier, direction, service.source_dlc_path)
        ref = installed.ref if installed else None
        source = {"kind": "draft", "sourceLabel": "本地编辑稿", "name": dossier["name"],
                  "title": dossier["name"], "dossierId": dossier_id, "branchId": branch,
                  "versionId": version, "revision": dossier["revision"],
                  "viewURL": view_url(dossier_id, port=port, branch=branch, version=version,
                                      view="versions" if version else None)}
        draft = source, direction.get("formal_markdown") or ""

    wl_info = resolve_worldline(
        WORLDLINE_ENTRY_ONLY if save_ref == "none" else requested_save_id,
        service=service,
        source_paths=paths,
        char_name=char_name_hint,
        source_ref=ref,
        dossier_id=dossier_id,
    )
    active_save_id = wl_info.get("activeSaveId") or WORLDLINE_ENTRY_ONLY
    active_chat_path = wl_info.get("chatPath") if save_ref != "none" else None
    if active_chat_path is None and save_ref != "none" and not requested_save_id and not wl_info.get("filteredByCharacter"):
        active_chat_path = resolve_active_chat(paths)
    protag_name = str(wl_info.get("protagonistName") or "").strip()
    protag_avatar = str(wl_info.get("protagonistAvatar") or "").strip()
    worldlines = wl_info.get("worldlines") or []
    has_save_data = bool(wl_info.get("hasSaveData"))

    selected_line = int(selected[1]) if selected else None
    selected_swipe = int(swipe) if swipe is not None else None
    allow_save = save_ref != "none" and (bool(selected) or bool(requested_save_id) or not (ref and ":file:" in str(ref)))
    include_acu = bool(active_chat_path) and allow_save and not selected

    rel_index = _get_relation_index(
        service,
        config,
        paths,
        ref,
        chat_path=active_chat_path if allow_save else None,
        selected_line=selected_line,
        swipe=selected_swipe,
        include_acu=include_acu,
        fallback_protagonist_name=protag_name,
        protagonist_avatar=protag_avatar,
        save_id=active_save_id,
    )
    if not protag_name and rel_index.player_node and rel_index.player_node.get("playerName"):
        protag_name = str(rel_index.player_node["playerName"]).strip()
    entries = rel_index.entries
    ref_aliases = rel_index.ref_aliases
    local_dossiers_by_ref = rel_index.local_dossiers_by_ref
    resolved_ref = ref_aliases.get(ref, ref) if ref else None
    subject = entries.get(resolved_ref) if resolved_ref else None
    if not draft and (subject is None or not subject.aliases):
        raise ValueError("请打开角色条目查看关系。")
    if subject and not subject.aliases:
        subject = None
    if dossier_id and subject is None:
        subject = entries.get(f"dossier:{dossier_id}")

    names = rel_index.names
    relations = _collect_relations(subject, draft, entries, names, port)
    # 补通本地草稿读取存档关系（不再跳过 subject.dossier_id）
    if subject and save_ref != "none" and allow_save:
        relations.extend(
            _save_relations(
                subject,
                names,
                active_chat_path,
                selected,
                selected_swipe,
                port,
                fallback_protagonist_name=protag_name,
                save_id=active_save_id,
            )
        )
        # 当使用当前存档（非锁定历史行）时，合并 ACU 重要角色表中与本角色直接相关的关系边
        if include_acu:
            subj_canon = rel_index.canonical_ref_by_ref.get(subject.ref, subject.ref)
            for adj_edge in rel_index.adjacency.get(subj_canon, ()):
                if adj_edge.get("channel") != "table":
                    continue
                other_canon = adj_edge["to"] if adj_edge["from"] == subj_canon else adj_edge["from"]
                if other_canon == subj_canon:
                    continue
                direction = "outgoing" if adj_edge["from"] == subj_canon else "incoming"
                if other_canon == _PLAYER_NODE_ID:
                    p_name = (rel_index.player_node or {}).get("playerName") or protag_name
                    p_payload = {"mentionedName": p_name or "玩家主角", "resolution": "player",
                                 **({"playerName": p_name} if p_name else {})}
                    relations.append({
                        **p_payload,
                        "direction": direction,
                        "source": adj_edge["source"],
                        "evidence": list(adj_edge["evidence"]),
                        "label": adj_edge["label"],
                    })
                elif other_entry := entries.get(other_canon):
                    other_payload = _target(other_entry.name, (other_entry,), port)
                    relations.append({
                        **other_payload,
                        "direction": direction,
                        "source": adj_edge["source"],
                        "evidence": list(adj_edge["evidence"]),
                        "label": adj_edge["label"],
                    })
    events = _collect_events(subject, entries, names, port)
    identity = draft[0] if draft else subject.identity()
    if subject and draft and not subject.dossier_id:
        identity = {**identity, "installedIdentity": subject.identity()}
    relations = [edge for edge in relations if not _self_link(edge, subject, identity)]
    events = [edge for edge in events if not _self_link(edge, subject, identity)]
    for edge in (*relations, *events):
        if not edge.get("label"):
            edge["label"] = _edge_label(edge)
    player_edges = [edge for edge in relations if edge["resolution"] == "player"]
    if player_edges:
        if protag_avatar:
            p_key_match = re.search(r"[?&]key=([a-f0-9]{64})\b", protag_avatar)
            p_media = {
                "portraitUrl": protag_avatar,
                **({"portraitKey": p_key_match.group(1)} if p_key_match else {}),
            }
            for edge in player_edges:
                edge["playerPortrait"] = p_media
        elif portrait := service.player_portraits().get("玩家主角"):
            for edge in player_edges:
                edge["playerPortrait"] = {"portraitKey": portrait["portraitKey"], "portraitUrl": portrait["portraitUrl"]}
    targets = {edge["target"]["sourceRef"] for edge in (*relations, *events) if "target" in edge}
    if subject:
        targets.add(subject.ref)
    portraits = service.installed_portraits() if (targets or active_dossier is not None or subject) else {}
    if targets or active_dossier is not None:
        displays = {
            tref: _display_identity(
                entries[tref],
                portraits,
                service=service,
                local_dossier=local_dossiers_by_ref.get(tref),
            )
            for tref in targets
            if tref in entries
        }
        if subject and subject.ref in displays:
            identity = {**identity, **displays[subject.ref]}
        if active_dossier is not None:
            try:
                own_portrait, _, own_override = service._dossier_portrait_media(active_dossier)
            except Exception:
                own_portrait, own_override = None, {}
            has_own_override = isinstance(own_override, dict) and bool(own_override.get("hasOverride"))
            if own_portrait and (has_own_override or not identity.get("portraitKey")):
                pkey = own_portrait.get("key") or own_portrait.get("portraitKey") or (
                    portrait_key(own_portrait.get("url")) if own_portrait.get("url") else None
                )
                if pkey or own_portrait.get("url"):
                    identity["portraitKey"] = pkey
                    identity["portraitUrl"] = own_portrait.get("url")
        for edge in (*relations, *events):
            if target := edge.get("target"):
                if disp := displays.get(target["sourceRef"]):
                    target.update(disp)

    subject_id = (
        subject.ref
        if subject is not None
        else (f"dossier:{dossier_id}" if dossier_id else str(identity.get("sourceRef") or "subject"))
    )
    subject_canon_id = rel_index.canonical_ref_by_ref.get(subject.ref, subject.ref) if subject else None
    graph = _build_character_graph(
        subject_id=subject_id,
        subject_canon_id=subject_canon_id,
        identity=identity,
        relations=relations,
        index=rel_index,
        port=port,
        portraits=portraits,
        service=service,
        max_nodes=_MAX_GRAPH_NODES,
    )
    all_edges_for_sources = (*relations, *events, *graph["edges"], *graph["secondHop"]["edges"])
    sources = {item["source"].get("sourceRef") or item["source"].get("dossierId"): item["source"]
               for item in all_edges_for_sources if isinstance(item.get("source"), dict)}
    result = {
        "subject": identity,
        "center": identity,
        "relations": relations,
        "eventLinks": events,
        "graph": graph,
        "sources": list(sources.values()),
        "activeSaveId": active_save_id,
        "protagonistName": protag_name,
        "protagonistAvatar": protag_avatar,
        "hasSaveData": has_save_data,
        "worldlines": worldlines,
    }
    return _enrich_result_evidence(result, active_save_id=active_save_id)


def _parse_bool_flag(raw, *, default: bool = True) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in ("0", "false", "no", "off"):
        return False
    if s in ("1", "true", "yes", "on"):
        return True
    return default


def _summarize_event_text(text: str, graph: dict | None = None) -> str:
    if isinstance(graph, dict):
        story = graph.get("story_meta") if isinstance(graph.get("story_meta"), dict) else {}
        for key in ("entry_scene", "stakes", "summary"):
            val = str(story.get(key) or "").strip()
            if val:
                return val[:240]
        for node in graph.get("nodes") or ():
            if isinstance(node, dict):
                val = str(node.get("summary") or node.get("text") or "").strip()
                if val:
                    return val[:240]
    lines: list[str] = []
    for _, raw in _literal_lines(str(text or "")):
        cleaned = raw.strip()
        if not cleaned or cleaned.startswith(("<", "<!--", "---", "```")):
            continue
        lines.append(cleaned)
        if sum(len(x) for x in lines) >= 220:
            break
    summary = " ".join(lines).strip()
    return summary[:240] + ("…" if len(summary) > 240 else "")


def _focus_protagonist_node(
    service,
    *,
    rel_index: _GlobalRelationIndex,
    wl_info: dict,
    protagonist_id: str | None,
    port: int,
    portraits: dict,
    include_second_hop: bool,
) -> dict:
    active_save_id = wl_info.get("activeSaveId") or WORLDLINE_ENTRY_ONLY
    protag_name = str(wl_info.get("protagonistName") or "").strip()
    protag_avatar = str(wl_info.get("protagonistAvatar") or "").strip()
    worldlines = wl_info.get("worldlines") or []

    if protagonist_id:
        from src.domain.protagonist.store import load_protagonist

        record = load_protagonist(protagonist_id, protagonists_dir=service.protagonists_dir)
        res = protagonist_relations(service, record=record, with_worldbook=True)
        if not include_second_hop and isinstance(res.get("graph"), dict):
            res["graph"]["secondHop"] = {"nodes": [], "edges": []}
        center = {
            **res["subject"],
            "id": protagonist_id,
            "nodeKind": "protagonist",
            "isSubject": True,
            "hop": 0,
        }
        return _enrich_result_evidence(
            {
                **res,
                "center": center,
                "activeSaveId": active_save_id,
                "protagonistName": record.get("name") or protag_name,
                "protagonistAvatar": res["subject"].get("portraitUrl") or protag_avatar,
                "hasSaveData": bool(wl_info.get("hasSaveData")),
                "worldlines": worldlines,
                "nodeKind": "protagonist",
                "unindexedMention": False,
                "isEventNode": False,
                "canOpenCard": True,
                "openCardTarget": {
                    "kind": "protagonist",
                    "protagonistId": protagonist_id,
                    "viewURL": view_url(port=port, view="protagonist", protagonist=protagonist_id),
                },
            },
            active_save_id=active_save_id,
        )

    # 基于当前世界线存档的邻接索引构建主控中心子图（兼容真实多存档与隔离测试存档）
    player_base = rel_index.player_node or {}
    real_name = (protag_name or player_base.get("playerName") or "").strip()
    center = _player_graph_node(
        player_base,
        service,
        hop=0,
        player_name=real_name or None,
        protagonist_avatar=protag_avatar or None,
    )
    center["isSubject"] = True
    if active_save_id and active_save_id != WORLDLINE_ENTRY_ONLY:
        center["saveId"] = active_save_id
        center["viewURL"] = view_url(port=port, view="protagonist", save=active_save_id)

    direct_relations: list[dict] = []
    entries = rel_index.entries
    local_by_ref = rel_index.local_dossiers_by_ref

    for adj_edge in rel_index.adjacency.get(_PLAYER_NODE_ID, ()):
        other_canon = adj_edge["to"] if adj_edge["from"] == _PLAYER_NODE_ID else adj_edge["from"]
        if other_canon == _PLAYER_NODE_ID:
            continue
        direction = "outgoing" if adj_edge["from"] == _PLAYER_NODE_ID else "incoming"
        other_entry = entries.get(other_canon)
        if other_entry is not None:
            target = _entry_to_graph_node(
                other_entry,
                port,
                hop=1,
                portraits=portraits,
                service=service,
                local_dossier=local_by_ref.get(other_canon),
            )
            direct_relations.append(
                {
                    "mentionedName": other_entry.name,
                    "resolution": "matched",
                    "target": target,
                    "direction": direction,
                    "source": adj_edge["source"],
                    "evidence": list(adj_edge["evidence"]),
                    "label": adj_edge["label"],
                }
            )

    # 若存档 record 里还带有未建档关系预览人物，也补充进 1 跳列表（避免漏掉纯存档 NPC）
    save_rec = wl_info.get("record")
    if isinstance(save_rec, dict) and active_save_id != WORLDLINE_ENTRY_ONLY:
        existing_norms = {_normalized_character_name(e.get("mentionedName") or "") for e in direct_relations}
        save_src = {
            "kind": "save",
            "sourceLabel": "当前存档",
            "sourceFile": str(save_rec.get("chat_file") or ""),
            "sourceRef": active_save_id,
            "saveId": active_save_id,
            "viewURL": view_url(port=port, view="protagonist", save=active_save_id),
        }
        for item in save_rec.get("relations_preview") or ():
            if not isinstance(item, dict):
                continue
            actor_name = str(item.get("name") or "").strip()
            anorm = _normalized_character_name(actor_name)
            if not anorm or anorm in existing_norms or anorm == _normalized_character_name(real_name):
                continue
            existing_norms.add(anorm)
            fields = item.get("fields") if isinstance(item.get("fields"), dict) else {}
            label = (
                fields.get("关系定位")
                or fields.get("关系")
                or (f"好感 {fields['好感度']}" if "好感度" in fields else "存档关联")
            )
            ev = [
                {"field": f"stat_data.关系列表.{actor_name}.{k}", "text": str(v)}
                for k, v in fields.items()
                if k in ("好感度", "命定契约", "关系定位", "关系", "身份") and not isinstance(v, (dict, list))
            ] or [{"field": f"stat_data.关系列表.{actor_name}", "text": actor_name}]
            cands = rel_index.names.candidates(actor_name)
            if len(cands) == 1:
                other_entry = cands[0]
                target = _entry_to_graph_node(
                    other_entry,
                    port,
                    hop=1,
                    portraits=portraits,
                    service=service,
                    local_dossier=local_by_ref.get(other_entry.ref),
                )
                direct_relations.append(
                    {
                        "mentionedName": other_entry.name,
                        "resolution": "matched",
                        "target": target,
                        "direction": "outgoing",
                        "source": save_src,
                        "evidence": ev,
                        "label": str(label),
                    }
                )
            else:
                direct_relations.append(
                    {
                        "mentionedName": actor_name,
                        "resolution": "missing",
                        "direction": "outgoing",
                        "source": save_src,
                        "evidence": ev,
                        "label": str(label),
                    }
                )

    graph = _build_character_graph(
        subject_id=_PLAYER_NODE_ID,
        subject_canon_id=_PLAYER_NODE_ID,
        identity=center,
        relations=direct_relations,
        index=rel_index,
        port=port,
        portraits=portraits,
        service=service,
        max_nodes=_MAX_GRAPH_NODES,
    )
    if not include_second_hop:
        graph["secondHop"] = {"nodes": [], "edges": []}

    all_edges = (*direct_relations, *graph["edges"], *graph["secondHop"]["edges"])
    sources = {
        e["source"].get("sourceRef") or e["source"].get("dossierId") or e["source"].get("sourceFile"): e["source"]
        for e in all_edges
        if isinstance(e.get("source"), dict)
    }
    can_open = bool(active_save_id and active_save_id != WORLDLINE_ENTRY_ONLY)
    return _enrich_result_evidence(
        {
            "subject": center,
            "center": center,
            "relations": direct_relations,
            "eventLinks": [],
            "graph": graph,
            "sources": list(sources.values()),
            "activeSaveId": active_save_id,
            "protagonistName": real_name,
            "protagonistAvatar": protag_avatar,
            "hasSaveData": bool(wl_info.get("hasSaveData")),
            "worldlines": worldlines,
            "nodeKind": "protagonist",
            "unindexedMention": False,
            "isEventNode": False,
            "canOpenCard": can_open,
            "openCardTarget": (
                {
                    "kind": "protagonist",
                    "saveId": active_save_id,
                    "viewURL": view_url(port=port, view="protagonist", save=active_save_id),
                }
                if can_open
                else None
            ),
        },
        active_save_id=active_save_id,
    )


def _focus_event_node(
    service,
    *,
    rel_index: _GlobalRelationIndex,
    wl_info: dict,
    event_entry: _Entry | None,
    event_dossier: dict | None,
    port: int,
    portraits: dict,
    include_second_hop: bool,
) -> dict:
    active_save_id = wl_info.get("activeSaveId") or WORLDLINE_ENTRY_ONLY
    protag_name = str(wl_info.get("protagonistName") or "").strip()
    protag_avatar = str(wl_info.get("protagonistAvatar") or "").strip()
    worldlines = wl_info.get("worldlines") or []

    names = rel_index.names
    entries = rel_index.entries
    local_by_ref = rel_index.local_dossiers_by_ref

    if event_dossier is not None:
        did = event_dossier["dossier_id"]
        ev_graph = event_dossier.get("event_graph") if isinstance(event_dossier.get("event_graph"), dict) else {}
        ev_name = str(ev_graph.get("title") or event_dossier.get("name") or "未命名事件").strip()
        ev_body = str(event_dossier.get("formal_markdown") or "")
        ev_summary = _summarize_event_text(ev_body, ev_graph)
        event_node_id = f"event:dossier:{did}"
        ev_view_url = view_url(did, port=port, view="events")
        ev_source = {
            "kind": "draft",
            "sourceLabel": "本地事件稿",
            "name": ev_name,
            "title": ev_name,
            "dossierId": did,
            "branchId": "main",
            "viewURL": ev_view_url,
        }
        open_target = {"kind": "event", "dossierId": did, "viewURL": ev_view_url}
        center = {
            "id": event_node_id,
            "name": ev_name,
            "dossierId": did,
            "nodeKind": "event",
            "isEventNode": True,
            "summary": ev_summary,
            "sourceLabel": "本地事件稿",
            "viewURL": ev_view_url,
            "isSubject": True,
            "hop": 0,
        }
    else:
        assert event_entry is not None
        ev_name = event_entry.name
        ev_body = event_entry.text
        ev_graph = None
        ev_summary = _summarize_event_text(ev_body)
        event_node_id = f"event:{event_entry.ref}"
        ev_view_url = view_url(port=port, view="events", sourceRef=event_entry.ref)
        ev_source = {
            **event_entry.source(port),
            "kind": "event",
            "viewURL": ev_view_url,
        }
        open_target = {"kind": "event", "sourceRef": event_entry.ref, "viewURL": ev_view_url}
        center = {
            **event_entry.identity(),
            "id": event_node_id,
            "nodeKind": "event",
            "isEventNode": True,
            "summary": ev_summary,
            "viewURL": ev_view_url,
            "isSubject": True,
            "hop": 0,
        }

    actor_edges: dict[str, dict] = {}
    event_meta = {"name": ev_name, "sourceRef": center.get("sourceRef") or center.get("dossierId"), "viewURL": ev_view_url}

    def _add_actor(raw_name: str, quote: dict, role_label: str = "事件关联", explicit_ref: str | None = None) -> None:
        clean = str(raw_name or "").strip()
        if not clean:
            return
        matched_entry = None
        if explicit_ref:
            resolved = rel_index.ref_aliases.get(explicit_ref, explicit_ref)
            matched_entry = entries.get(resolved) or entries.get(_canonical_ref(resolved))
        if matched_entry is None:
            cands = names.candidates(clean)
            if len(cands) == 1:
                matched_entry = cands[0]
            elif len(cands) > 1:
                canon_set = {rel_index.canonical_ref_by_ref.get(c.ref, c.ref) for c in cands}
                if len(canon_set) == 1:
                    matched_entry = entries.get(next(iter(canon_set)))
        if matched_entry is not None and matched_entry.aliases:
            canon_ref = rel_index.canonical_ref_by_ref.get(matched_entry.ref, matched_entry.ref)
            entry_obj = entries.get(canon_ref) or matched_entry
            target = _entry_to_graph_node(
                entry_obj,
                port,
                hop=1,
                portraits=portraits,
                service=service,
                local_dossier=local_by_ref.get(entry_obj.ref),
            )
            key = entry_obj.ref
            payload = {
                "mentionedName": entry_obj.name,
                "resolution": "matched",
                "target": target,
                "direction": "outgoing",
                "source": ev_source,
                "label": role_label,
                "event": event_meta,
            }
        else:
            norm = _normalized_character_name(clean)
            if not norm:
                return
            key = f"name:missing:{norm}"
            payload = {
                "mentionedName": clean,
                "resolution": "missing",
                "direction": "outgoing",
                "source": ev_source,
                "label": role_label,
                "event": event_meta,
            }
        _record(actor_edges, key, payload, [quote])

    if isinstance(ev_graph, dict):
        story = ev_graph.get("story_meta") if isinstance(ev_graph.get("story_meta"), dict) else {}
        for act in story.get("actors") or ():
            if not isinstance(act, dict):
                continue
            aname = str(act.get("name") or "").strip()
            role = str(act.get("role") or "登场角色").strip() or "登场角色"
            _add_actor(
                aname,
                {"field": "story_meta.actors", "text": f"{aname}：{role}"},
                role_label=role,
                explicit_ref=act.get("source_ref") or act.get("sourceRef"),
            )

    for stage in _event_occurrences(ev_body, names):
        for raw, quote in stage.items():
            _add_actor(raw, quote, role_label="事件登场")

    if not actor_edges and ev_body:
        for line_no, raw_line in _literal_lines(ev_body):
            for match in names.mentions(raw_line):
                _add_actor(match[0], _quote(line_no, raw_line), role_label="事件提及")

    relations = list(actor_edges.values())
    graph = _build_character_graph(
        subject_id=event_node_id,
        subject_canon_id=None,
        identity=center,
        relations=relations,
        index=rel_index,
        port=port,
        portraits=portraits,
        service=service,
        max_nodes=_MAX_GRAPH_NODES,
    )
    if not include_second_hop:
        graph["secondHop"] = {"nodes": [], "edges": []}

    all_edges = (*relations, *graph["edges"], *graph["secondHop"]["edges"])
    sources = {
        e["source"].get("sourceRef") or e["source"].get("dossierId") or e["source"].get("sourceFile"): e["source"]
        for e in all_edges
        if isinstance(e.get("source"), dict)
    }
    return _enrich_result_evidence(
        {
            "subject": center,
            "center": center,
            "eventSummary": ev_summary,
            "relations": relations,
            "eventLinks": [],
            "graph": graph,
            "sources": list(sources.values()),
            "activeSaveId": active_save_id,
            "protagonistName": protag_name,
            "protagonistAvatar": protag_avatar,
            "hasSaveData": bool(wl_info.get("hasSaveData")),
            "worldlines": worldlines,
            "nodeKind": "event",
            "unindexedMention": False,
            "isEventNode": True,
            "canOpenCard": True,
            "openCardTarget": open_target,
        },
        active_save_id=active_save_id,
    )


def _focus_unindexed_mention_node(
    service,
    *,
    mention_name: str,
    rel_index: _GlobalRelationIndex,
    wl_info: dict,
    port: int,
    portraits: dict,
    include_second_hop: bool,
) -> dict:
    clean_name = str(mention_name or "").strip()
    norm_target = _normalized_character_name(clean_name)
    if not norm_target:
        raise ValueError("请提供要聚焦的人物名称或节点标识。")

    active_save_id = wl_info.get("activeSaveId") or WORLDLINE_ENTRY_ONLY
    protag_name = str(wl_info.get("protagonistName") or "").strip()
    protag_avatar = str(wl_info.get("protagonistAvatar") or "").strip()
    worldlines = wl_info.get("worldlines") or []
    chat_path = wl_info.get("chatPath")

    center_id = f"name:missing:{norm_target}"
    center = {
        "id": center_id,
        "name": clean_name,
        "resolution": "missing",
        "nodeKind": "unindexed_mention",
        "unindexedMention": True,
        "isSubject": True,
        "hop": 0,
    }

    entries = rel_index.entries
    local_by_ref = rel_index.local_dossiers_by_ref
    names = rel_index.names
    reverse_edges: dict[tuple, dict] = {}
    event_links: list[dict] = []
    mention_re = re.compile(re.escape(clean_name), re.I)

    # 1) 扫描世界书角色条目与纯本地草稿（优先精准关系段，其次正文提及）
    seen_canon_chars: set[str] = set()
    for entry in entries.values():
        if entry.disabled:
            continue
        if entry.aliases:
            canon_ref = rel_index.canonical_ref_by_ref.get(entry.ref, entry.ref)
            if canon_ref in seen_canon_chars:
                continue
            source = entry.source(port)
            matched_quotes: list[dict] = []
            for raw, evs in _relation_mentions(entry.text, names):
                if _normalized_character_name(raw) == norm_target or mention_re.search(raw):
                    matched_quotes.extend(evs)
            if not matched_quotes:
                for line_no, raw_line in _literal_lines(entry.text):
                    if mention_re.search(raw_line):
                        matched_quotes.append(_quote(line_no, raw_line))
                        if len(matched_quotes) >= 3:
                            break
            if matched_quotes:
                seen_canon_chars.add(canon_ref)
                canon_entry = entries.get(canon_ref) or entry
                target = _entry_to_graph_node(
                    canon_entry,
                    port,
                    hop=1,
                    portraits=portraits,
                    service=service,
                    local_dossier=local_by_ref.get(canon_entry.ref),
                )
                label = _edge_label({"source": source, "resolution": "matched", "evidence": matched_quotes})
                _record(
                    reverse_edges,
                    (canon_entry.ref, source.get("sourceRef") or source.get("dossierId")),
                    {
                        "mentionedName": canon_entry.name,
                        "resolution": "matched",
                        "target": target,
                        "direction": "incoming",
                        "source": source,
                        "label": label,
                    },
                    matched_quotes,
                )
        else:
            # 2) 事件条目中提及
            ev_quotes: list[dict] = []
            for line_no, raw_line in _literal_lines(entry.text):
                if mention_re.search(raw_line):
                    ev_quotes.append(_quote(line_no, raw_line))
                    if len(ev_quotes) >= 3:
                        break
            if ev_quotes:
                ev_view_url = view_url(port=port, view="events", sourceRef=entry.ref)
                ev_source = {**entry.source(port), "kind": "event", "viewURL": ev_view_url}
                event_links.append(
                    {
                        "mentionedName": entry.name,
                        "resolution": "matched",
                        "direction": "incoming",
                        "source": ev_source,
                        "evidence": ev_quotes,
                        "label": "事件提及",
                        "event": {"name": entry.name, "sourceRef": entry.ref, "viewURL": ev_view_url},
                    }
                )

    # 3) 绑定到现装角色的本地草稿（未独立入 entries）也可能提及该人物
    for dossier in iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir):
        if _catalog_kind(dossier) != "character":
            continue
        did = dossier["dossier_id"]
        if f"dossier:{did}" in entries:
            continue
        body = str(dossier.get("formal_markdown") or "")
        if not body or not mention_re.search(body):
            continue
        d_quotes: list[dict] = []
        for line_no, raw_line in _literal_lines(body):
            if mention_re.search(raw_line):
                d_quotes.append(_quote(line_no, raw_line))
                if len(d_quotes) >= 3:
                    break
        if d_quotes:
            d_source = {
                "kind": "draft",
                "sourceLabel": "本地编辑稿",
                "name": dossier.get("name") or "",
                "title": dossier.get("name") or "",
                "dossierId": did,
                "branchId": "main",
                "viewURL": view_url(did, port=port),
            }
            target = {
                "id": f"dossier:{did}",
                "name": dossier.get("name") or "",
                "dossierId": did,
                "sourceRef": f"dossier:{did}",
                "sourceLabel": "本地编辑稿",
                "viewURL": view_url(did, port=port),
                "hop": 1,
            }
            _record(
                reverse_edges,
                (f"dossier:{did}", did),
                {
                    "mentionedName": target["name"],
                    "resolution": "matched",
                    "target": target,
                    "direction": "incoming",
                    "source": d_source,
                    "label": f"草稿提及 {len(d_quotes)} 处",
                },
                d_quotes,
            )

    # 4) 当前世界线存档提及（stat_data.关系列表 + ACU 表）
    if chat_path is not None and active_save_id != WORLDLINE_ENTRY_ONLY:
        snapshot = _save_snapshot(chat_path, None, None)
        if snapshot:
            actors, line, active_swipe, raw_record = snapshot
            save_ref = f"primary_chat:line:{line}"
            save_source = {
                "kind": "save",
                "title": f"聊天第 {line} 行",
                "sourceLabel": "当前存档",
                "sourceFile": chat_path.name,
                "sourceRef": save_ref,
                "line": line,
                "floor": line,
                "swipe": active_swipe,
                "saveId": active_save_id,
                "sha256": sha256_bytes(raw_record),
                "viewURL": view_url(port=port, sourceRef=save_ref, sourceMode="raw"),
            }
            for actor, row in actors.items():
                if not isinstance(actor, str) or not isinstance(row, dict):
                    continue
                if _normalized_character_name(actor) == norm_target:
                    p_ev = [
                        {"line": line, "floor": line, "field": f"stat_data.关系列表.{actor}.{f}", "text": json.dumps(v)}
                        for f in ("好感度", "命定契约", "身份")
                        if (v := row.get(f)) is not None
                    ] or [{"line": line, "floor": line, "field": f"stat_data.关系列表.{actor}", "text": actor}]
                    _record(
                        reverse_edges,
                        (_PLAYER_NODE_ID, save_ref),
                        {
                            "mentionedName": protag_name or "玩家主角",
                            "resolution": "player",
                            "direction": "incoming",
                            "source": save_source,
                            "label": _edge_label({"source": save_source, "resolution": "player", "evidence": p_ev})
                            if any(q["field"].endswith((".好感度", ".命定契约")) for q in p_ev)
                            else "存档关系",
                            **({"playerName": protag_name} if protag_name else {}),
                        },
                        p_ev,
                    )
                    continue
                hit_quotes: list[dict] = []
                for field_name in ("身份", "背景故事", "心里话", "状态备注", "备注"):
                    val = row.get(field_name)
                    texts = val if isinstance(val, list) else ([val] if isinstance(val, str) else [])
                    for txt in texts:
                        if isinstance(txt, str) and mention_re.search(txt):
                            hit_quotes.append({"line": line, "floor": line, "field": f"stat_data.关系列表.{actor}.{field_name}", "text": txt[:160]})
                if hit_quotes:
                    cands = names.candidates(actor)
                    if len(cands) == 1:
                        owner_entry = cands[0]
                        target = _entry_to_graph_node(
                            owner_entry,
                            port,
                            hop=1,
                            portraits=portraits,
                            service=service,
                            local_dossier=local_by_ref.get(owner_entry.ref),
                        )
                        _record(
                            reverse_edges,
                            (owner_entry.ref, save_ref),
                            {
                                "mentionedName": owner_entry.name,
                                "resolution": "matched",
                                "target": target,
                                "direction": "incoming",
                                "source": save_source,
                                "label": "存档提及",
                            },
                            hit_quotes,
                        )
                    else:
                        _record(
                            reverse_edges,
                            (f"name:missing:{_normalized_character_name(actor)}", save_ref),
                            {
                                "mentionedName": actor,
                                "resolution": "missing",
                                "direction": "incoming",
                                "source": save_source,
                                "label": "存档提及",
                            },
                            hit_quotes,
                        )

    relations = list(reverse_edges.values())
    graph = _build_character_graph(
        subject_id=center_id,
        subject_canon_id=None,
        identity=center,
        relations=relations,
        index=rel_index,
        port=port,
        portraits=portraits,
        service=service,
        max_nodes=_MAX_GRAPH_NODES,
    )
    if not include_second_hop:
        graph["secondHop"] = {"nodes": [], "edges": []}

    all_edges = (*relations, *event_links, *graph["edges"], *graph["secondHop"]["edges"])
    sources = {
        e["source"].get("sourceRef") or e["source"].get("dossierId") or e["source"].get("sourceFile"): e["source"]
        for e in all_edges
        if isinstance(e.get("source"), dict)
    }
    return _enrich_result_evidence(
        {
            "subject": center,
            "center": center,
            "relations": relations,
            "eventLinks": event_links,
            "graph": graph,
            "sources": list(sources.values()),
            "activeSaveId": active_save_id,
            "protagonistName": protag_name,
            "protagonistAvatar": protag_avatar,
            "hasSaveData": bool(wl_info.get("hasSaveData")),
            "worldlines": worldlines,
            "nodeKind": "unindexed_mention",
            "unindexedMention": True,
            "isEventNode": False,
            "canOpenCard": False,
            "openCardTarget": None,
        },
        active_save_id=active_save_id,
    )


def focus_character_relations(service, args: dict) -> dict:
    """关系图双击漫游统一后端：无缝聚焦 5 类异构节点（现装角色 / 编辑草稿 / 世界线主控 / 纯提及无条目人物 / 事件节点）。"""
    node_id = str(args.get("nodeId") or "").strip()
    source_ref = str(args.get("sourceRef") or args.get("refId") or "").strip()
    dossier_id = str(args.get("dossierId") or "").strip()
    name = str(args.get("name") or "").strip()
    requested_save_id = str(args.get("saveId") or "").strip()
    branch_id = str(args.get("branchId") or "main").strip() or "main"
    include_second_hop = _parse_bool_flag(args.get("includeSecondHop"), default=True)

    port = service.port
    config, _ = service.character_books()
    paths = get_source_paths(config)
    if service.source_dlc_path:
        paths = {"primary_dlc": service.source_dlc_path}

    wl_info = resolve_worldline(
        requested_save_id,
        service=service,
        source_paths=paths,
        char_name=name or None,
        source_ref=source_ref or None,
        dossier_id=dossier_id or None,
    )
    active_save_id = wl_info.get("activeSaveId") or WORLDLINE_ENTRY_ONLY
    active_chat_path = wl_info.get("chatPath")
    protag_name = str(wl_info.get("protagonistName") or "").strip()
    protag_avatar = str(wl_info.get("protagonistAvatar") or "").strip()

    # 预处理 nodeId 前缀拆解
    explicit_event = False
    explicit_mention_name = ""
    explicit_protagonist_id = str(args.get("protagonistId") or "").strip() or None
    is_protagonist_target = bool(explicit_protagonist_id or args.get("protagonistSave"))

    if node_id:
        if node_id == _PLAYER_NODE_ID or node_id.startswith(("player:", "protagonist:", "tavern-save-")):
            is_protagonist_target = True
            if node_id.startswith("tavern-save-") and not requested_save_id:
                requested_save_id = node_id
                wl_info = resolve_worldline(requested_save_id, service=service, source_paths=paths)
                active_save_id = wl_info.get("activeSaveId") or WORLDLINE_ENTRY_ONLY
                active_chat_path = wl_info.get("chatPath")
                protag_name = str(wl_info.get("protagonistName") or "").strip()
                protag_avatar = str(wl_info.get("protagonistAvatar") or "").strip()
        elif node_id.startswith("pro_"):
            is_protagonist_target = True
            explicit_protagonist_id = node_id
        elif node_id.startswith("event:dossier:"):
            explicit_event = True
            if not dossier_id:
                dossier_id = node_id.removeprefix("event:dossier:").strip()
        elif node_id.startswith("event:"):
            explicit_event = True
            if not source_ref:
                source_ref = node_id.removeprefix("event:").strip()
        elif node_id.startswith("dossier:"):
            if not dossier_id:
                dossier_id = node_id.removeprefix("dossier:").strip()
        elif node_id.startswith("name:"):
            parts = node_id.split(":", 2)
            explicit_mention_name = name or (parts[2] if len(parts) == 3 else "")
        elif node_id.startswith("mention:"):
            explicit_mention_name = name or node_id.removeprefix("mention:").strip()
        elif ":uid:" in node_id and not source_ref:
            source_ref = node_id

    # 若未指定明确 ID 但 name 精确命中当前世界线主控名或「玩家主角」
    if not is_protagonist_target and not source_ref and not dossier_id and not explicit_mention_name and name:
        norm_in = _normalized_character_name(name)
        if norm_in in {_normalized_character_name("玩家主角"), _normalized_character_name(protag_name)} - {""}:
            is_protagonist_target = True

    rel_index = _get_relation_index(
        service,
        config,
        paths,
        source_ref or None,
        chat_path=active_chat_path,
        selected_line=None,
        swipe=None,
        include_acu=bool(active_chat_path),
        fallback_protagonist_name=protag_name,
        protagonist_avatar=protag_avatar,
        save_id=active_save_id,
    )
    portraits = service.installed_portraits()

    # 节点类型 ③：世界线主控
    if is_protagonist_target:
        return _focus_protagonist_node(
            service,
            rel_index=rel_index,
            wl_info=wl_info,
            protagonist_id=explicit_protagonist_id,
            port=port,
            portraits=portraits,
            include_second_hop=include_second_hop,
        )

    # 节点类型 ②（编辑中角色草稿）或 ⑤（本地事件草稿）
    if dossier_id:
        dossier, direction = service.dossiers.load_direction({"dossierId": dossier_id, "branchId": branch_id})
        if explicit_event or _catalog_kind(direction) == "event":
            return _focus_event_node(
                service,
                rel_index=rel_index,
                wl_info=wl_info,
                event_entry=None,
                event_dossier=direction if direction is not dossier else dossier,
                port=port,
                portraits=portraits,
                include_second_hop=include_second_hop,
            )
        rel_args = {"dossierId": dossier_id, "branchId": branch_id, "saveId": active_save_id}
        if args.get("versionId"):
            rel_args["versionId"] = args["versionId"]
        res = character_relations(service, rel_args)
        if not include_second_hop and isinstance(res.get("graph"), dict):
            res["graph"]["secondHop"] = {"nodes": [], "edges": []}
        res["center"] = {**res["subject"], "nodeKind": "dossier_character"}
        res["nodeKind"] = "dossier_character"
        res["unindexedMention"] = False
        res["isEventNode"] = False
        res["canOpenCard"] = True
        res["openCardTarget"] = {
            "kind": "dossier",
            "dossierId": dossier_id,
            "branchId": branch_id,
            "viewURL": view_url(dossier_id, port=port, branch=branch_id),
        }
        return res

    # 节点类型 ①（现装角色）或 ⑤（现装事件条目）
    if source_ref:
        resolved_ref = rel_index.ref_aliases.get(source_ref, source_ref)
        entry = rel_index.entries.get(resolved_ref) or rel_index.entries.get(_canonical_ref(resolved_ref))
        if entry is not None:
            if explicit_event or not entry.aliases:
                return _focus_event_node(
                    service,
                    rel_index=rel_index,
                    wl_info=wl_info,
                    event_entry=entry,
                    event_dossier=None,
                    port=port,
                    portraits=portraits,
                    include_second_hop=include_second_hop,
                )
            if entry.dossier_id:
                return focus_character_relations(
                    service,
                    {**args, "dossierId": entry.dossier_id, "sourceRef": "", "nodeId": ""},
                )
            res = character_relations(service, {"refId": entry.ref, "saveId": active_save_id})
            if not include_second_hop and isinstance(res.get("graph"), dict):
                res["graph"]["secondHop"] = {"nodes": [], "edges": []}
            res["center"] = {**res["subject"], "nodeKind": "installed_character"}
            res["nodeKind"] = "installed_character"
            res["unindexedMention"] = False
            res["isEventNode"] = False
            res["canOpenCard"] = True
            res["openCardTarget"] = {
                "kind": "installed_character",
                "sourceRef": entry.ref,
                "viewURL": view_url(port=port, sourceRef=entry.ref, panelFrom="entry"),
            }
            return res

    # 仅传 name 且非显式 name:/mention: 时，优先尝试解析到唯一已收录角色或事件
    if not explicit_mention_name and name:
        cands = rel_index.names.candidates(name)
        canon_ids = {rel_index.canonical_ref_by_ref.get(c.ref, c.ref) for c in cands}
        if len(canon_ids) == 1:
            matched = rel_index.entries[next(iter(canon_ids))]
            if matched.dossier_id:
                return focus_character_relations(
                    service,
                    {**args, "dossierId": matched.dossier_id, "sourceRef": "", "nodeId": ""},
                )
            return focus_character_relations(
                service,
                {**args, "sourceRef": matched.ref, "dossierId": "", "nodeId": ""},
            )
        norm_name = _normalized_character_name(name)
        event_match = next(
            (e for e in rel_index.entries.values() if not e.aliases and not e.disabled and _normalized_character_name(e.name) == norm_name),
            None,
        )
        if event_match is not None:
            return _focus_event_node(
                service,
                rel_index=rel_index,
                wl_info=wl_info,
                event_entry=event_match,
                event_dossier=None,
                port=port,
                portraits=portraits,
                include_second_hop=include_second_hop,
            )

    # 节点类型 ④：纯提及无独立条目人物（反向邻接子图）
    fallback_mention = explicit_mention_name or name or (node_id if node_id and ":uid:" not in node_id else "")
    if not fallback_mention:
        raise ValueError("请提供要聚焦的节点标识（nodeId / sourceRef / dossierId / name）。")
    return _focus_unindexed_mention_node(
        service,
        mention_name=fallback_mention,
        rel_index=rel_index,
        wl_info=wl_info,
        port=port,
        portraits=portraits,
        include_second_hop=include_second_hop,
    )
