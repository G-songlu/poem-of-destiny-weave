"""本地只读知识库检索（7 本世界书+聊天）与分阶段规范包构建器。"""

from __future__ import annotations

import json
import re
import stat
import subprocess
import unicodedata
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

from src.core.db import DEFAULT_DB_PATH, get_connection
from src.domain.asset_index import worldbook_rows as _worldbook_rows
from src.domain.entry_reader import _FENCE, _NON_READING, reading_view, signed_profile_author
from src.core.portrait_cache import portrait_key
from src.protocol.rules_baseline import QUALITY_ORDER, load_rules_baseline
from src.core.safety import character_author, entry_name, filesystem_path, get_source_paths, load_config, resolve_active_chat, sha256_text, source_role
from src.protocol.workshop_identity import VERIFIED, book_identities, source_identity

SOURCE_LABELS: dict[str, str] = {
    "official_worldbook": "官方世界书",
    "candlc_framework": "扩展战斗协议",
    "primary_dlc": "已安装 DLC",
    "bound_worldbook": "本作挂载世界书",
    "char_archive_book": "角色档案",
    "database_worldbook": "扩展数据库",
    "haewood_db": "扩展数据库",  # 旧键保留只读兼容
    "summary_worldbook": "剧情总结",
    "primary_chat": "聊天记录",
}

_KNOWLEDGE_CACHE: dict[str, tuple[tuple[int, int], list[dict[str, Any]]]] = {}
_UPDATE_VAR_RE = re.compile(r"<UpdateVariable>[\s\S]*?(?:</UpdateVariable>|$)", re.IGNORECASE)
_EJS_COMMENT_RE = re.compile(r"<%#[\s\S]*?%>")
_DIRECTORY_CACHE_LOCK = Lock()
_PINYIN_LETTERS = "ABCDEFGHJKLMNOPQRSTWXYZ"
# GB2312 first-level Han characters are stored in pinyin order. These are the first of each group.
_PINYIN_STARTS = tuple(char.encode("gb2312") for char in "啊芭擦搭蛾发噶哈击喀垃妈拿哦啪期然撒塌挖昔压匝")
_PINYIN_EXTRA = {"薇": "W", "黛": "D", "翎": "L", "霁": "J", "瑾": "J", "翊": "Y", "珏": "J", "龘": "D"}
_TITLE_NOTE = re.compile(r"\s*(?:（[^（）\r\n]+）|\([^()\r\n]+\))$")
_TITLE_PARTS = re.compile(r"\s*[·・－-]\s*")
_TITLE_TAG = re.compile(r"\[([^\]\n］]+)[\]］]")
_PROSE_SIGNATURE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?(?:作者署名|作者|署名)(?:\*\*)?[ \t]*[:：][ \t]*(.{1,120})$", re.M)
_ROLE_TAG_RE = re.compile(r"[\[【]角色[\]】]")
_CHAR_INFO_TAG_RE = re.compile(r"<[\w-]+_info\s*>|</?char_info\b", re.I)
_CHAR_NAME_PROP_RE = re.compile(r"""["']?characterName["']?\s*:""")
_EJS_BLOCK_RE = re.compile(r"<%[\s\S]*?%>")
_CHAR_ARCHIVE_SECTION_RES = (
    re.compile(r"(?:^|\n)[ \t]*(?:[-*][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?性别(?:\*\*)?[ \t]*[:：]"),
    re.compile(r"(?:^|\n)[ \t]*(?:[-*][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?年龄(?:\*\*)?[ \t]*[:：]"),
    re.compile(r"(?:^|\n)[ \t]*(?:[-*][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?种族(?:\*\*)?[ \t]*[:：]"),
    re.compile(r"(?:^|\n)[ \t]*(?:[-*][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?身份(?:\*\*)?[ \t]*[:：]"),
    re.compile(r"(?:^|\n)[ \t]*(?:#+[ \t]*)?(?:\*\*)?(?:外貌描写|外貌特征|衣着装饰|身体数据)(?:\*\*)?[ \t]*(?:[:：]|$)", re.M),
    re.compile(r"(?:^|\n)[ \t]*(?:#+[ \t]*)?(?:\*\*)?(?:背景故事|性格特征|核心特质|性格编码)(?:\*\*)?[ \t]*(?:[:：]|$)", re.M),
    re.compile(r"(?:^|\n)[ \t]*(?:#+[ \t]*)?(?:\*\*)?性格(?:\*\*)?[ \t]*(?:[:：]|$)", re.M),
)
_ENCOUNTER_TRIGGER_RE = re.compile(r"stat_data\.事件\.信号|stat_data\.世界\.地点|地城[^\n]{0,20}(?:L\d+|第?\d+层)")
_ENCOUNTER_TEMPLATE_RE = re.compile(
    r"生成\s*\d+\s*[~～\-－]\s*\d+\s*个[^\n]{0,24}法则"
    r"|额外补全\s*\d+\s*[~～\-－]\s*\d+\s*个[^\n]{0,24}技能"
    r"|不会进行任何对话[^\n]{0,40}即刻发起攻击"
)
_EVENT_STATE_MACHINE_RE = re.compile(r"stat_data\.事件\.信号|stat_data\.事件\.[\w\u4e00-\u9fff]+|[\"']/事件/信号[\"']|[\"']/事件/[\w\u4e00-\u9fff]+")
_EVENT_STRUCTURE_RE = re.compile(
    r"<event\b|事件名称\s*[:：]|分支演出|事件阶段|事件分支|setMessageVar\s*\(\s*['\"]stat_data\.事件|<UpdateVariable>",
    re.I,
)
_XML_BOUNDARY_ONLY_RE = re.compile(r"^(?:</?[\w\u4e00-\u9fff-]+(?:\s[^<>]*)?/?>|\s|[-=*_—–·]){1,}$")
_TEMPLATE_MACRO_RE = re.compile(r"\{\{[\s\S]*?\}\}")
_NON_CHARACTER_TITLE_RE = re.compile(r"(?:^[➡️➡→▶►◀◄⬅←\s]*(?:角色开始|角色结束)$|部分补充$)")


def classify_role_tagged_entry(title: str, content: str, *, profile: dict | None = None) -> str:
    """对标题含 [角色] 的条目执行纯静态语义分类（绝不执行 EJS，绝不按 UID 或角色名特化）。

    返回值：
    - "character": 正常人物条目；
    - "divider": 仅含 XML 开闭边界标签或角色边界标题的结构分隔条；
    - "supplement": 仅含变量宏且无角色主体描述，或标题明确为部分补充的补充条；
    - "event": 误标 [角色] 的事件状态机/分支演出条目；
    - "encounter_template": 误标 [角色] 的地城/事件触发随机 Boss 生成模板条目。
    """
    title_text = str(title or "")
    body = str(content or "")
    if not _ROLE_TAG_RE.search(title_text):
        return "character"

    body_no_comments = _EJS_COMMENT_RE.sub("", body)
    stripped_body = body_no_comments.strip()

    # 0. 纯 XML 边界开闭标签分隔条 / 仅含模板变量宏且无角色主体描述的补充条
    if stripped_body and _XML_BOUNDARY_ONLY_RE.fullmatch(stripped_body):
        return "divider"
    if _TEMPLATE_MACRO_RE.search(body_no_comments):
        without_macros = _TEMPLATE_MACRO_RE.sub("", body_no_comments).strip()
        if not without_macros or _XML_BOUNDARY_ONLY_RE.fullmatch(without_macros):
            return "supplement"

    # 1. 若已具备明确的人物面板或常规角色档案结构，一律归为正常角色
    if isinstance(profile, dict) and str(profile.get("characterName") or "").strip():
        return "character"
    if _CHAR_NAME_PROP_RE.search(body_no_comments) or _CHAR_INFO_TAG_RE.search(body_no_comments):
        return "character"
    prose = _EJS_BLOCK_RE.sub("\n", body_no_comments)
    archive_hits = sum(1 for pat in _CHAR_ARCHIVE_SECTION_RES if pat.search(prose))
    if archive_hits >= 2:
        return "character"

    # 1.5 标题明确为结构分隔或部分补充，且正文不具备人物面板/角色档案结构
    core_title = _TITLE_NOTE.sub("", entry_name(title_text)).strip()
    if _NON_CHARACTER_TITLE_RE.search(core_title):
        return "supplement" if core_title.endswith("部分补充") else "divider"

    # 2. 随机 Boss 遭遇生成模板（事件信号/地城层数触发 + 随机法则/技能补全或无对话即刻攻击指令）
    if _ENCOUNTER_TRIGGER_RE.search(body_no_comments) and _ENCOUNTER_TEMPLATE_RE.search(prose):
        return "encounter_template"

    # 3. 事件状态机/信号分支驱动条目
    if _EVENT_STATE_MACHINE_RE.search(body_no_comments) and _EVENT_STRUCTURE_RE.search(body_no_comments):
        return "event"

    return "character"


def _clean_excerpt_source(text: str) -> str:
    s = _EJS_COMMENT_RE.sub("", str(text or ""))
    s = _UPDATE_VAR_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _book_record(role, item, uid, ref_id, provenance=None):
    title = str(item.get("comment") or f"条目 #{uid}").strip()
    keys = [str(x).strip() for field in ("key", "keysecondary") for x in (item.get(field) or []) if str(x).strip()]
    content = str(item.get("content") or "")
    signature = signed_profile_author(content, entry_name(title)) if role in {"primary_dlc", "bound_worldbook", "char_archive_book"} else None
    return {"source_role": role, "source_label": SOURCE_LABELS[role], "ref_id": ref_id,
            **({"provenance_status": provenance} if provenance else {}), **({"profileAuthor": signature} if signature else {}),
            "uid": int(uid) if str(uid).isdigit() else None, "title": title, "keys": keys,
            "text": _clean_excerpt_source(content)[:8000], "raw_content": content[:8000], "disable": bool(item.get("disable"))}


def _load_source_records(role: str, path: Path) -> list[dict[str, Any]]:
    source_path = filesystem_path(path)
    st = source_path.stat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("来源不是普通文件。")
    sig = (int(st.st_mtime_ns), int(st.st_size))
    cache_key = f"{role}::{path.resolve()}"
    cached = _KNOWLEDGE_CACHE.get(cache_key)
    if cached and cached[0] == sig:
        return cached[1]

    records: list[dict[str, Any]] = []
    if path.suffix.lower() == ".jsonl":
        with source_path.open("r", encoding="utf-8-sig", errors="replace") as f:
            for idx, line in enumerate(f, start=1):
                raw_line = line.strip()
                if not raw_line:
                    continue
                try:
                    obj = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                mes = str(obj.get("mes") or obj.get("text") or "").strip()
                if not mes:
                    continue
                speaker = str(obj.get("name") or ("玩家" if obj.get("is_user") else "旁白")).strip()
                cleaned = _clean_excerpt_source(mes)
                if not cleaned:
                    continue
                records.append({
                    "source_role": role,
                    "source_label": SOURCE_LABELS.get(role, role),
                    "ref_id": f"{role}:line:{idx}",
                    "uid": None,
                    "title": f"聊天第 {idx} 楼 · {speaker}",
                    "keys": [speaker],
                    "text": cleaned[:8000],
                    "disable": False,
                })
    else:
        iter_items = _worldbook_rows(path)
        identities = _entry_identities(role, iter_items)
        for idx, item in enumerate(iter_items):
            if not isinstance(item, dict):
                continue
            uid = item.get("uid", idx)
            if not isinstance(uid, (int, str)):
                continue
            records.append(_book_record(role, item, uid, f"{role}:uid:{uid}", identities.get(uid)))

    _KNOWLEDGE_CACHE[cache_key] = (sig, records)
    return records


def _tokenize_query(query: str) -> list[str]:
    q = str(query or "").strip()
    if not q:
        return []
    parts = [p.strip().lower() for p in re.split(r"[\s,，、；;]+", q) if p.strip()]
    out: list[str] = []
    seen: set[str] = set()
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
        # 对无空格中文长句做适度二字切片兜底
        if len(p) >= 4 and re.fullmatch(r"[\u4e00-\u9fff]+", p):
            for i in range(0, len(p) - 1, 2):
                sub = p[i : i + 2]
                if sub not in seen:
                    seen.add(sub)
                    out.append(sub)
    return out[:16]


def _make_excerpt(text: str, tokens: list[str], max_len: int = 340) -> str:
    if not text:
        return ""
    low = text.lower()
    pos = -1
    for tok in tokens:
        idx = low.find(tok)
        if idx >= 0:
            pos = idx
            break
    if pos <= 40:
        return text[:max_len] + ("..." if len(text) > max_len else "")
    start = max(0, pos - 60)
    end = min(len(text), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return prefix + text[start:end] + suffix


def _entry_identities(role, entries):
    if role != "primary_dlc":
        return {}
    return book_identities([e for e in entries if isinstance(e, dict) and isinstance(e.get("uid"), (int, str))])


def _search_books(paths, config, roles, discover, source_issues=None):
    for role in dict.fromkeys(source_role(key, paths) for key in roles):
        path = resolve_active_chat(paths) if role == "primary_chat" else paths.get(role)
        if path:
            try:
                records = _load_source_records(role, path)
            except (OSError, ValueError, RecursionError) as exc:
                if source_issues is not None:
                    source_issues.append({"source": role, "file": path.name,
                                          "status": "missing" if isinstance(exc, FileNotFoundError) else "unreadable"})
            else:
                yield path.name, None, records
    if discover:
        from src.core.worldbook_discovery import discover_worldbooks
        for book in discover_worldbooks(config, roles=roles):
            identities = _entry_identities(book.role, book.entries)
            records = [_book_record(book.role, item, item["uid"], book.ref_id(item["uid"]), identities.get(item["uid"]))
                       for item in book.entries if "uid" in item]
            yield book.filename, book.version, records


def pinyin_initial(name: str) -> str:
    for char in unicodedata.normalize("NFKD", name):
        if char in _PINYIN_EXTRA:
            return _PINYIN_EXTRA[char]
        if "a" <= char.lower() <= "z" and char.isascii():
            return char.upper()
        if not char.isalnum():
            continue
        try:
            encoded = char.encode("gb2312")
        except UnicodeEncodeError:
            return "#"
        if _PINYIN_STARTS[0] <= encoded <= b"\xd7\xf9":
            return _PINYIN_LETTERS[bisect_right(_PINYIN_STARTS, encoded) - 1]
        return "#"
    return "#"


def _directory_ejs(entries: list[dict]) -> dict[int, tuple[str, dict, list[str]]]:
    from src.domain.character.character_panel import _SOURCE_LIMIT
    from src.protocol.combat_guardrail import _EJS_COMBAT_RE
    from src.core.scanner import invoke_node_ejs_parser

    batch = []
    for index, row in enumerate(entries):
        content = row["content"]
        if (len(content) <= _SOURCE_LIMIT and "<%" in content
                and ("profile" in content or "custom_tiercolor" in content or _EJS_COMBAT_RE.search(content))):
            source = _NON_READING.sub("\n", _FENCE.sub("\n", content))
            batch.append({"uid": index, "content": source})
    if not batch:
        return {}
    try:
        parsed = invoke_node_ejs_parser(batch)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    return {row["uid"]: (row["content"], parsed[row["uid"]]["objects"], parsed[row["uid"]].get("custom_tiercolors", []))
            for row in batch if parsed.get(row["uid"], {}).get("syntax_ok") is True}


def static_tier_color(*values: object) -> str | None:
    return next((value.upper() for value in values
                 if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)), None)


def _directory_build_metadata(content: str, objects: dict | None, profile: dict, custom_colors: list[str]) -> dict:
    from src.protocol.combat_guardrail import (_EJS_COMBAT_RE, _EJS_TAG_RE, _MARKDOWN_HEADING_RE, _draft_cards,
                                   _panel_level, _panel_text, role_tier)
    from src.core.scanner import extract_life_tier_and_race, extract_prose_abilities

    tier = extract_life_tier_and_race(content)[0] or role_tier(profile)
    level = None if tier is not None else _panel_level(_panel_text(content))
    custom_colors = {color for value in custom_colors if (color := static_tier_color(value))}
    tier_color = static_tier_color(profile.get("tierColor"), profile.get("custom_tiercolor"))
    if not tier_color and len(custom_colors) == 1:
        tier_color = custom_colors.pop()
    prose = _EJS_TAG_RE.sub(lambda match: "\n" * match[0].count("\n"), content).partition("<%")[0]
    objects = objects or {}
    names = {item["name"].strip() for item in objects.get("skillObj", [])
             if isinstance(item.get("value"), dict) and item["name"].strip()}
    has_static_cards = names or any(isinstance(item.get("value"), dict) and item["name"].strip()
                                    for item in objects.get("elementObj", []))
    if has_static_cards and "\n#" not in prose and not _MARKDOWN_HEADING_RE.match(prose.partition("\n")[0]):
        # As in the detailed board, an existing card suppresses Markdown fallback in unheaded prose.
        names.update(ability["ability_name"] for ability in extract_prose_abilities(prose) if ability["power_subtype"] == "skill")
    else:
        cards, _ = _draft_cards(prose, tier)
        names.update(card["name"] for kind, card, scopeable in cards if kind == "skill" and scopeable)
    unknown = not names and not objects and "<%" in content and _EJS_COMBAT_RE.search(content)
    return {"lifeTier": tier, "tierColor": tier_color, "panelLevel": level, "skillCount": None if unknown else len(names)}


def _directory_profile_matches(entry: dict, embedded: str, expected: str, *, role: str = "") -> bool:
    if not isinstance(embedded, str) or not embedded:
        return False
    emb_norm = _normalized_character_name(embedded)
    exp_norm = _normalized_character_name(expected)
    if emb_norm in {_normalized_character_name(entry["name"]), exp_norm}:
        return True
    if role == "official_worldbook":
        tags = {_normalized_character_name(tag) for tag in _TITLE_TAG.findall(entry["title"]) if tag}
        if emb_norm in tags:
            return True
        emb_parts = [part for part in _TITLE_PARTS.split(emb_norm) if part]
        if len(exp_norm) >= 2 and (exp_norm in emb_parts or emb_norm.endswith(exp_norm)):
            return True
        if len(emb_norm) >= 2 and exp_norm.endswith(emb_norm):
            return True
    if entry["provenance"] != VERIFIED:
        return False
    title_parts = _TITLE_PARTS.split(expected)
    profile_parts = _TITLE_PARTS.split(embedded)
    tail = title_parts[-1]
    if len(title_parts) < 2 or len(profile_parts) < 2 or not re.fullmatch(r"[\u3400-\u9fff]{2,}", tail):
        return False
    # A verified entry may label a character with a title followed by the same name,
    # or explicitly tag a short given name while the authored profile uses the full name.
    return tail == profile_parts[-1] or (tail == profile_parts[0] and tail in _TITLE_TAG.findall(entry["title"]))


def _normalized_character_name(name: str) -> str:
    name = unicodedata.normalize("NFKC", name).strip()
    name = _TITLE_NOTE.sub("", name).translate(str.maketrans("・‧∙", "···"))
    name = re.sub(r"\s*·\s*", "·", name)
    return " ".join(name.split()).casefold()


@lru_cache(maxsize=16)
def _directory_book(role: str, path: Path, stamp: tuple[int, ...]) -> tuple[dict, ...]:
    """Index a single unchanged edition and batch its EJS through the read-only AST parser."""
    from src.domain.character.character_panel import _gallery, _name, _object_literals, _portrait, character_name_from_title

    rows = _worldbook_rows(path)
    identities = _entry_identities(role, rows)
    entries = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or (row.get("disable") and role != "char_archive_book"):
            continue
        title = str(row.get("comment") or "").strip()
        name = character_name_from_title(title, role)
        content = str(row.get("content") or "")
        uid = row.get("uid", index)
        if not re.fullmatch(r"0|[1-9][0-9]*", str(uid), re.ASCII):
            continue
        if not name and (role != "char_archive_book" or "characterName" not in content):
            continue
        extra = row.get("extra")
        project = extra.get("cw_project_name_display") if isinstance(extra, dict) and identities.get(uid) == VERIFIED else None
        entries.append({"name": name, "title": title, "uid": int(uid), "content": content, "disabled": bool(row.get("disable")),
                        "provenance": identities.get(uid), "sourceName": project if isinstance(project, str) else None})

    parsed = _directory_ejs(entries)
    indexed = []
    for index, entry in enumerate(entries):
        content = entry.pop("content")
        source, objects, custom_colors = parsed.get(index, ("", None, []))
        profile = _object_literals(objects.get("profile", []), source.encode("utf-16-le")) if objects else {}
        if classify_role_tagged_entry(entry["title"], content, profile=profile) != "character":
            continue
        embedded = _name(profile.get("characterName"))
        name = entry["name"] = entry["name"] or embedded
        if not name:
            continue
        expected = _TITLE_NOTE.sub("", name).rstrip()
        matches = _directory_profile_matches(entry, embedded, expected, role=role)
        matched_profile = profile if matches or "characterName" not in profile else {}
        portrait = _portrait(matched_profile, name)
        gallery_urls = tuple(dict.fromkeys(source["url"] for photo in _gallery(matched_profile)
                                          for source in photo["sources"]))
        alternate = embedded if matches else expected
        signature = signed_profile_author(content, name)
        if not signature and alternate != name:
            signature = signed_profile_author(content, alternate)
        if not signature:
            prose = _NON_READING.sub("\n", _FENCE.sub("\n", content))
            prose = re.sub(r"<%[\s\S]*?%>", "\n", prose)
            signatures = {value.strip("* \t\r") for value in _PROSE_SIGNATURE.findall(prose)} - {""}
            signature = signatures.pop() if len(signatures) == 1 else None
        entry.update(profileAuthor=signature, portraitName=alternate, galleryUrls=gallery_urls,
                     portraitUrl=portrait["url"] if portrait else None, initial=pinyin_initial(name),
                     **_directory_build_metadata(content, objects, matched_profile, custom_colors if matches or not embedded else []))
        indexed.append(entry)
    return tuple(indexed)


def _indexed_character_book(role: str, path: Path) -> tuple[dict, ...]:
    try:
        info = filesystem_path(path).stat()
        if not stat.S_ISREG(info.st_mode):
            return ()
        stamp = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
        with _DIRECTORY_CACHE_LOCK:
            return _directory_book(role, path, stamp)
    except (OSError, ValueError, RecursionError):
        return ()


def _archive_portrait_index(records) -> dict[str, str]:
    urls_by_name = {}
    for record in records:
        if not record["disabled"] and (url := record["portraitUrl"]):
            for name in {record["name"], record["portraitName"]}:
                normalized = _normalized_character_name(name)
                if normalized:
                    urls_by_name.setdefault(normalized, set()).add(url)
    return {name: next(iter(urls)) for name, urls in urls_by_name.items() if len(urls) == 1}


def archive_character_portrait(path: Path | None, name: str) -> str | None:
    """Resolve one exact normalized character name from the configured archive."""
    if path is None:
        return None
    return _archive_portrait_index(_indexed_character_book("char_archive_book", path)).get(_normalized_character_name(name))


def _installed_character_rows(config, books, *, include_build=False, include_gallery=False,
                              save_relations=None, tier_for_level=None):
    from src.protocol.combat_guardrail import _panel_level
    from src.core.scanner import parse_life_tier

    options = config.get("protected_oc") or {}
    protected = {_normalized_character_name(name) for name in options.get("protected_names", ()) if name}
    known_authors = {row["author"] for row in config.get("character_authorship", ()) if row.get("author")}
    player = options.get("player_author") or (next(iter(known_authors)) if len(known_authors) == 1 else None)
    indexed = [(role, path, file_ref, _indexed_character_book(role, path)) for role, path, file_ref in books]
    archives = [row for role, _, _, records in indexed if role == "char_archive_book" for row in records]
    archive = _archive_portrait_index(archives)
    archived_names = {_normalized_character_name(name) for row in archives for name in (row["name"], row["portraitName"])}
    saved_tiers, dlc_tiers = {}, {}
    if include_build:
        unresolved_archives = {_normalized_character_name(name) for row in archives
                               if not row["disabled"] and row["lifeTier"] is None
                               for name in (row["name"], row["portraitName"])}
        for name, state in (save_relations or {}).items():
            name = _normalized_character_name(name)
            if name not in unresolved_archives:
                continue
            tier = parse_life_tier(state["生命层级"])
            if tier is None and tier_for_level and (level := _panel_level({"level": state["等级"]})):
                tier = tier_for_level(level)
            if tier is not None:
                saved_tiers.setdefault(name, set()).add(tier)
        for role, _, _, records in indexed:
            if role != "primary_dlc":
                continue
            for record in records:
                if not record["disabled"]:
                    for name in (record["name"], record["portraitName"]):
                        normalized = _normalized_character_name(name)
                        if normalized in unresolved_archives:
                            dlc_tiers.setdefault(normalized, set()).add((record["lifeTier"], record["panelLevel"]))
    for role, path, file_ref, records in indexed:
        for record in records:
            if record["disabled"]:
                continue
            name, uid = record["name"], record["uid"]
            author = character_author(role, uid, record["title"], config)
            provenance = record["provenance"]
            signature = record["profileAuthor"]
            identity = source_identity(SOURCE_LABELS[role], provenance, author, signature)
            character_names = {_normalized_character_name(name), _normalized_character_name(record["portraitName"])}
            given_names = {name.split("·", 1)[0] for name in character_names}
            original = bool(role == "char_archive_book" or author or (player and signature == player)
                            or character_names & archived_names or (character_names | given_names) & protected)
            if role == "primary_dlc" and not (original or provenance == VERIFIED or identity.get("author")):
                continue
            ref = f"{role}:file:{path.name}:uid:{uid}" if file_ref else f"{role}:uid:{uid}"
            ownership = "original" if original else "dlc"
            url = record["portraitUrl"]
            if not url and role in ("primary_dlc", "official_worldbook"):
                url = archive.get(_normalized_character_name(record["portraitName"]))
                if not url:
                    url = archive.get(_normalized_character_name(name))
            row = {"name": name, "sourceRef": ref, "sourceLabel": SOURCE_LABELS[role], "sourceFile": path.name,
                   "author": identity.get("author"), "ownership": ownership, "sourceName": record["sourceName"],
                   "portraitUrl": url, "portraitKey": portrait_key(url) or None, "initial": record["initial"]}
            if include_build:
                tier, level = record["lifeTier"], record["panelLevel"]
                if tier is None and role == "char_archive_book":
                    matches = set().union(*(saved_tiers.get(name, ()) for name in character_names))
                    if len(matches) == 1:
                        tier = matches.pop()
                    else:
                        candidates = set().union(*(dlc_tiers.get(name, ()) for name in character_names))
                        if len(candidates) == 1:
                            tier, dlc_level = candidates.pop()
                            level = level or dlc_level
                if tier is None and level is not None and tier_for_level:
                    tier = tier_for_level(level)
                row.update(lifeTier=tier, tierColor=record["tierColor"], panelLevel=level, skillCount=record["skillCount"])
            if include_gallery:
                row["galleryUrls"] = record["galleryUrls"]
            yield role, row


def installed_character_portraits(config, books) -> dict[str, str]:
    """Allowed proxy URLs include archive entries collapsed out of the directory."""
    return {row["sourceRef"]: row["portraitUrl"] for _, row in _installed_character_rows(config, books) if row["portraitKey"]}


def installed_character_gallery_urls(config, books) -> dict[str, tuple[str, ...]]:
    """Index authored gallery URLs by the same installed source reference as the identity portrait."""
    return {row["sourceRef"]: row["galleryUrls"] for _, row in _installed_character_rows(config, books, include_gallery=True)
            if row["galleryUrls"]}


def _dedupe_character_keys(name: str) -> set[str]:
    stripped = _TITLE_NOTE.sub("", name).rstrip()
    return {key for key in (_normalized_character_name(name), _normalized_character_name(stripped)) if key}


_ROLE_SHORTCUT_PRIORITY = ("primary_dlc", "bound_worldbook", "official_worldbook", "char_archive_book")


def installed_character_shortcuts(config, books, *, include_build=False, save_relations=None, tier_for_level=None):
    """首页仅读取指定角色书的缓存索引。按 primary_dlc > official_worldbook > char_archive_book 优先级去重。"""
    rows = list(_installed_character_rows(config, books, include_build=include_build,
                                          save_relations=save_relations, tier_for_level=tier_for_level))
    by_role: dict[str, list[dict]] = {}
    for role, row in rows:
        by_role.setdefault(role, []).append(row)
    ordered_roles = [role for role in _ROLE_SHORTCUT_PRIORITY if role in by_role]
    ordered_roles.extend(role for role in by_role if role not in _ROLE_SHORTCUT_PRIORITY)

    seen_names: set[str] = set()
    items: list[dict] = []
    for role in ordered_roles:
        role_keys: set[str] = set()
        for row in by_role[role]:
            keys = _dedupe_character_keys(row["name"])
            if seen_names and not keys.isdisjoint(seen_names):
                continue
            items.append(row)
            role_keys.update(keys)
        seen_names.update(role_keys)
    return sorted(items, key=lambda row: (row["initial"] == "#", row["initial"],
                                         unicodedata.normalize("NFKC", row["name"]).casefold(), row["sourceRef"]))


def authored_characters(author=None, *, config=None, paths=None):
    """按已确认的署名完整点名，同时呈现缺失条目和仍待确认的面板署名。"""
    config = load_config() if config is None else config
    registrations = config.get("character_authorship", [])
    authors = sorted({row["author"] for row in registrations if row.get("author")})
    if not author:
        if len(authors) != 1:
            return {"authors": authors, "nextAction": "请选择要核对的作者姓名。"}
        author = authors[0]
    owned = {(row["source"], str(row["uid"]), row["name"]): {"name": row["name"], "entries": []}
             for row in registrations if row.get("author") == author}
    labels = {"primary_dlc", "char_archive_book", "bound_worldbook", *(key[0] for key in owned)}
    discover = paths is None
    paths = get_source_paths(config) if paths is None else paths
    signed, source_issues = [], []
    for file, version, records in _search_books(paths, config, sorted(labels), discover, source_issues):
        for rec in records:
            name = entry_name(rec["title"])
            key = rec["source_role"], str(rec["uid"]), name
            item = {"refId": rec["ref_id"], "file": file, "uid": rec["uid"], "name": name}
            if version:
                item["version"] = version
            if provenance := rec.get("provenance_status"):
                item["provenance"] = provenance
            if key in owned:
                owned[key]["entries"].append(item)
            elif rec.get("profileAuthor") == author:
                signed.append(item)
    found_count = sum(bool(item["entries"]) for item in owned.values())
    next_action = "按 confirmed 逐位列出，entries 为空表示已确认但本次未定位。signatureCandidates 单列供核对。"
    if source_issues:
        next_action += "同时说明 sourceIssues 中缺失或无法读取的世界书。"
    return {"author": author, "confirmedCount": len(owned), "confirmed": list(owned.values()),
            "foundCount": found_count, "missingCount": len(owned) - found_count, "sourceIssues": source_issues,
            "signatureCandidates": signed, "nextAction": next_action}


def search_local_knowledge(
    query: str,
    *,
    sources: list[str] | None = None,
    limit: int = 8,
    source_paths: dict[str, Path] | None = None,
) -> list[dict[str, Any]]:
    """从官方世界书、canDLC、第三方 DLC、角色档案、扩展数据库、总结及聊天存档中只读检索资料。"""
    q = str(query or "").strip()
    if not q:
        return []
    tokens = _tokenize_query(q)
    config = load_config()
    paths = source_paths if source_paths is not None else get_source_paths(config)
    selected_roles = sources or list(SOURCE_LABELS.keys())

    hits: list[dict[str, Any]] = []
    q_low = q.lower()
    editions = {}
    for filename, version, records in _search_books(paths, config, selected_roles, source_paths is None):
        for rec in records:
            role = rec["source_role"]
            if role in ("primary_dlc", "official_worldbook", "candlc_framework") and rec["uid"] is not None:
                editions.setdefault((role, rec["uid"], rec["title"]), []).append(
                    {"file": filename, "title": rec["title"], "refId": rec["ref_id"]})
            author = character_author(role, rec["uid"], rec["title"], config)
            title_low = rec["title"].lower()
            keys_low = " ".join(rec["keys"]).lower()
            text_low = rec["text"].lower()
            signature = rec.get("profileAuthor")
            score = 36 if (author or signature or "").casefold() == q_low else 0
            if q_low in title_low or q_low in keys_low:
                score += 36
            if q_low in text_low:
                score += 14
            for tok in tokens:
                if tok in title_low:
                    score += 12
                if tok in keys_low:
                    score += 10
                if tok in text_low:
                    score += 4
            if score <= 0:
                continue
            if rec.get("disable"):
                score = max(1, score - 2)
            hits.append(
                {
                    "source_role": rec["source_role"],
                    **source_identity(SOURCE_LABELS[role], rec.get("provenance_status"), author, signature),
                    "source_file": filename, **({"source_version": version} if version else {}),
                    "ref_id": rec["ref_id"],
                    "uid": rec["uid"],
                    "title": rec["title"],
                    "keys": rec["keys"][:8],
                    "disable": rec["disable"],
                    "score": score,
                    "excerpt": _make_excerpt(rec["text"], tokens),
                }
            )

    hits.sort(key=lambda x: (-x["score"], x["source_role"], str(x["title"])))
    selected = hits[: max(1, min(30, int(limit)))]
    for hit in selected:
        variants = editions.get((hit["source_role"], hit["uid"], hit["title"]), [])
        if len(variants) > 1:
            hit["availableEditions"] = variants
    return selected


def full_entry_hash(entry: dict) -> str:
    return sha256_text(json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def worldbook_entry(ref_id: str, source_paths=None):
    """回读精确到文件与 UID 的完整条目，同时提供核验来源所需的同版条目。"""
    if not isinstance(ref_id, str):
        raise ValueError("请先选定一个世界书条目。")
    if ":file:" in ref_id:
        from src.core.worldbook_discovery import resolve_worldbook_reference
        resolved = resolve_worldbook_reference(ref_id, load_config())
        if resolved:
            book, entry = resolved
            return book.role, book.filename, book.entries, entry
        raise FileNotFoundError("找不到这个版本的来源条目。")
    match = re.fullmatch(r"([a-z_]+):uid:(0|[1-9][0-9]*)", ref_id)
    if not match or match[1] not in SOURCE_LABELS or match[1] == "primary_chat":
        raise ValueError("请使用检索结果中的世界书条目标识。")
    role, uid = match.groups()
    paths = source_paths if source_paths is not None else get_source_paths()
    path = paths.get(source_role(role, paths))
    if path is None:
        raise FileNotFoundError("当前未配置该世界书。")
    rows = _worldbook_rows(path)
    matches = [row for i, row in enumerate(rows) if isinstance(row, dict) and str(row.get("uid", i)) == uid]
    if len(matches) != 1:
        raise FileNotFoundError("无法在该世界书中唯一找到所选条目。")
    return role, path.name, rows, matches[0]


ENTRY_PAGE_SIZE = 24_000
MCP_ENTRY_PAGE_SIZE = 12_000
ENTRY_PAGE_MAX_LIMIT = 48_000


def entry_page(text: str, offset: int = 0, limit: int | None = None) -> dict:
    page_limit = ENTRY_PAGE_SIZE if limit is None else limit
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("续读位置须为非负整数。")
    if isinstance(page_limit, bool) or not isinstance(page_limit, int) or page_limit < 1:
        raise ValueError("分页长度须为正整数。")
    page_limit = min(page_limit, ENTRY_PAGE_MAX_LIMIT)
    end = offset + page_limit
    incomplete = end < len(text)
    result = {"truncated": incomplete, "nextOffset": end if incomplete else None}
    if incomplete:
        result["nextAction"] = (f"正文未读完，严禁直接用截断内容覆写或判灯。"
                                f"请用相同来源和 offset={end} 继续调用 md_inspect_entry，直至 nextOffset 为空。")
    return {**result, "content": text[offset:end]}


def inspect_local_reference(ref_id: str, *, offset: int = 0, limit: int | None = None,
                            include_reading: bool = False, source_paths=None) -> dict[str, Any]:
    """按检索返回的来源标识读取原文；较长条目明确返回下段位置。"""
    if ":uid:" in ref_id:
        role, filename, rows, entry = worldbook_entry(ref_id, source_paths)
        uid = entry.get("uid", int(ref_id.rsplit(":", 1)[1]))
        title = str(entry.get("comment") or f"条目 #{uid}")
        return {**_source_result(ref_id, role, uid, title, str(entry.get("content") or ""),
                                 filename, load_config(), offset, limit, include_reading,
                                 _entry_identities(role, rows).get(uid)), "entrySHA256": full_entry_hash(entry)}
    match = re.fullmatch(r"([a-z_]+):(uid|line):([a-zA-Z0-9_-]+)", ref_id)
    if not match or match[1] not in SOURCE_LABELS:
        raise ValueError("请使用检索结果中的原始资料标识。")
    role, kind, item_id = match.groups()
    paths = source_paths if source_paths is not None else get_source_paths()
    path = resolve_active_chat(paths) if role == "primary_chat" else paths.get(source_role(role, paths))
    if path is None:
        raise FileNotFoundError("当前未配置该来源。")
    found = next((item for item in _load_source_records(role, path) if item["ref_id"] == ref_id), None)
    if not found:
        raise FileNotFoundError("找不到该来源中的条目。")

    title, provenance = found["title"], None
    if kind == "line" and role == "primary_chat":
        with filesystem_path(path).open("r", encoding="utf-8-sig", errors="replace") as source:
            line = next((line for i, line in enumerate(source, 1) if i == int(item_id)), None)
        if line is None:
            raise FileNotFoundError("所选聊天行已变化。")
        data = json.loads(line)
        text = str(data.get("mes") or data.get("text") or "")
    else:
        raise ValueError("资料标识与来源类型不匹配。")
    return _source_result(ref_id, role, found["uid"], title, text, path.name, load_config(),
                          offset, limit, include_reading and kind == "uid", provenance)


def _source_result(ref_id, role, uid, title, text, filename, config, offset, limit, include_reading, provenance=None):
    author = character_author(role, uid, title, config)
    signature = signed_profile_author(text, entry_name(title)) if role == "primary_dlc" else None
    identity = source_identity(SOURCE_LABELS[role], provenance, author, signature)
    source_label = f"{identity['source_label']} · {filename}"
    if author:
        source_label += f" · 作者 {author}"
    if signature and signature != author:
        source_label += f" · 面板署名 {signature}"
    return {**identity, "ref_id": ref_id, "source_label": source_label, "source_file": filename, "title": title,
            **entry_page(text, offset, limit), "contentSHA256": sha256_text(text),
            **({"readingView": reading_view(title, text)} if include_reading and offset == 0 else {})}


def _load_reference_entry_sample(uid: int | None, db_path: Path | None = None) -> dict[str, str] | None:
    if uid is None:
        return None
    dbp = db_path or DEFAULT_DB_PATH
    if dbp.exists():
        conn = get_connection(dbp)
        try:
            row = conn.execute(
                "SELECT uid, comment, entry_type, raw_content FROM entries WHERE uid = ?",
                (int(uid),),
            ).fetchone()
            if row:
                return {
                    "uid": str(row["uid"]),
                    "comment": str(row["comment"] or ""),
                    "entry_type": str(row["entry_type"] or ""),
                    "excerpt": str(row["raw_content"] or "")[:2800],
                }
        finally:
            conn.close()
    return None


def _ascension_max_slots(info: dict, default: int = 1) -> int:
    if not isinstance(info, dict):
        return default
    if isinstance(info.get("max_slots"), int):
        return info["max_slots"]
    for key, val in info.items():
        if key.startswith("max_count_") and isinstance(val, int):
            return val
    return default


def _combat_numeric_tables(baseline: dict) -> dict[str, Any]:
    """从生效协议基线提取 7 张紧凑数值硬表，供战斗阶段直接查表。"""
    tier_qualities = dict(baseline.get("tier_qualities") or {})
    tier_levels = {str(k): list(v) for k, v in (baseline.get("tier_levels") or {}).items() if isinstance(v, (list, tuple))}
    distance_layers = {
        str(k): [v[0], v[1]] if isinstance(v, (list, tuple)) and len(v) >= 2 else v
        for k, v in (baseline.get("distance_layers") or {}).items()
    }
    raw_gen = baseline.get("character_generation") or {}
    char_gen = {
        k: raw_gen[k]
        for k in (
            "status", "uid", "attributes", "resource_formulas", "ascension_bands",
            "exclusive", "loadout", "coverage", "divinity",
            "npc_attribute_max", "attribute_hard_max", "new_npc_base_totals",
        )
        if k in raw_gen
    }
    resource_multipliers = dict(baseline.get("resource_multipliers") or {})
    hard_caps = dict(baseline.get("hard_caps") or {})
    raw_asc = baseline.get("ascension_tiers") or {}
    ascension_tiers: dict[str, dict[str, Any]] = {}
    for label, info in raw_asc.items():
        if not isinstance(info, dict):
            continue
        compact: dict[str, Any] = {
            "min_tier": info.get("min_tier"),
            "min_level": info.get("min_level"),
            "max_slots": _ascension_max_slots(info, 3 if label == "要素" else 1),
        }
        if info.get("type"):
            compact["type"] = info["type"]
        if info.get("cost"):
            compact["cost"] = info["cost"]
        if info.get("effect_count") is not None:
            compact["effect_count"] = info["effect_count"]
        if info.get("required_effect_prefixes"):
            compact["required_effect_prefixes"] = list(info["required_effect_prefixes"])
        ascension_tiers[label] = compact
    return {
        "tier_qualities": tier_qualities,
        "tier_levels": tier_levels,
        "distance_layers": distance_layers,
        "character_generation": char_gen,
        "resource_multipliers": resource_multipliers,
        "hard_caps": hard_caps,
        "ascension_tiers": ascension_tiers,
    }


def _format_combat_tables_text(baseline: dict, tables: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    tq = tables["tier_qualities"]
    tl = tables["tier_levels"]
    rm = tables["resource_multipliers"]
    hp_m = rm.get("HP") or {}
    mp_m = rm.get("MP/SP") or {}
    tier_parts = []
    for t in ("1", "2", "3", "4", "5", "6", "7"):
        q = tq.get(t, "")
        lv = tl.get(t)
        lv_str = f"Lv.{lv[0]}-{lv[1]}" if isinstance(lv, list) and len(lv) == 2 and lv[0] != lv[1] else (f"Lv.{lv[0]}" if isinstance(lv, list) and lv else "")
        hm = hp_m.get(t)
        mm = mp_m.get(t)
        mul_str = f" HP×{hm:g}/MP×{mm:g}" if isinstance(hm, (int, float)) and isinstance(mm, (int, float)) else ""
        if q or lv_str or mul_str:
            tier_parts.append(f"T{t}({lv_str},{q}{mul_str})")
    if tier_parts:
        lines.append("- 层级/等级/品质/资源乘数：" + " | ".join(tier_parts))

    dist = tables["distance_layers"]
    if dist:
        dist_parts = []
        for name, bounds in dist.items():
            if isinstance(bounds, list) and len(bounds) >= 2:
                lo, hi = bounds[0], bounds[1]
                rng = f"{lo}" if hi == lo else (f"{lo}+" if hi is None else f"{lo}-{hi}")
                dist_parts.append(f"{name}({rng})")
        restricted = baseline.get("distance_restricted_quality")
        suffix = f"（{restricted}及以下禁超距）" if restricted else ""
        if dist_parts:
            lines.append("- 距离层次：" + " | ".join(dist_parts) + suffix)

    gen = tables["character_generation"]
    if gen:
        gen_parts = []
        if attrs := gen.get("attributes"):
            b_lo, b_hi = attrs.get("base", [1, 10])
            t_lo, t_hi = attrs.get("base_total", [20, 30])
            gen_parts.append(f"基础五维单{b_lo}-{b_hi}/总{t_lo}-{t_hi}，逐项=B+(T-{attrs.get('tier_offset', 1)})+D，ΣD=Lv-{attrs.get('level_offset', 1)}")
        if rf := gen.get("resource_formulas"):
            f_parts = []
            for rname in ("HP", "MP", "SP"):
                f = rf.get(rname)
                if isinstance(f, dict):
                    a_expr = "+".join(f.get("attributes") or [])
                    if len(f.get("attributes") or []) > 1:
                        a_expr = f"({a_expr})"
                    add_tot = "+五维总和" if f.get("add_attribute_total") else ""
                    f_parts.append(f"{rname}={a_expr}×{f.get('scale', 1)}×乘数{add_tot}")
            if f_parts:
                gen_parts.append("；".join(f_parts))
        if npc_max := gen.get("npc_attribute_max"):
            cap_str = "/".join(f"T{k}:{v}" for k, v in npc_max.items())
            hard_max = gen.get("attribute_hard_max")
            gen_parts.append(f"NPC五维上限({cap_str}" + (f",逻辑顶{hard_max}" if hard_max else "") + ")")
        if loadout := gen.get("loadout"):
            l_parts = []
            if sk := loadout.get("skill"):
                l_parts.append(f"技能=基{sk['base'][0]}-{sk['base'][1]}+ceil((T-{sk['offset']})/{sk['divisor']})+额外{sk['extra'][0]}-{sk['extra'][1]}")
            for k, lbl in (("weapon", "武器"), ("armor", "防具"), ("item", "道具")):
                if rng := loadout.get(k):
                    l_parts.append(f"{lbl}{rng[0]}-{rng[1]}")
            if l_parts:
                gen_parts.append("配置(" + "，".join(l_parts) + ")")
        if gen_parts:
            lines.append("- 角色生成公式：" + "；".join(gen_parts) + "。")

    asc = tables["ascension_tiers"]
    if asc:
        asc_parts = []
        for label in ("要素", "权能", "法则", "神位"):
            info = asc.get(label)
            if not info:
                continue
            meta = f"T{info['min_tier']}/Lv.{info['min_level']} ≤{info['max_slots']}"
            if info.get("type"):
                meta += f" {info['type']}"
            if info.get("required_effect_prefixes"):
                meta += " " + "/".join(info["required_effect_prefixes"])
            if info.get("cost"):
                meta += f" 耗:{info['cost']}"
            asc_parts.append(f"{label}({meta})")
        if asc_parts:
            lines.append("- 登神长阶（要素/权能/法则互斥，Lv.25神位与法则共存）：" + " | ".join(asc_parts))

    hc = tables["hard_caps"]
    if hc:
        ua = hc.get("unit_actions_per_turn") or {}
        lines.append(
            f"- 硬性上限：每回合{ua.get('attack', 1)}[攻击]+{ua.get('action', 1)}[动作]，"
            f"超限倍率≤{hc.get('overlimit_multiplier', 1):g}×，唯一品质不破上限，"
            f"每战资源重置≤{hc.get('max_resource_reset_per_combat', 1)}次；"
            "禁直改裸五维（改走状态/检定修正），对敌减益/控制须写明对抗/豁免检定与反制空间。"
        )
    return lines


def build_stage_rule_pack(
    *,
    focus_stage: str = "free",
    include_combat: bool = False,
    standalone_generic: bool = True,
    reference_entry_uid: int | None = None,
    db_path: Path | None = None,
    include_web_bridge: bool = True,
    baseline: dict | None = None,
) -> dict[str, Any]:
    """按创作阶段动态组装《命定之诗》官方世界书与生效战斗协议创作规范，支持任意起手与自由模板。"""
    if baseline is None:
        baseline = load_rules_baseline()
    active_proto = baseline.get("active_protocol") or {}
    proto_mode = active_proto.get("mode") or ("extended" if active_proto.get("candlc") else "official")
    proto_display = active_proto.get("display_name") or (
        "更复杂与全面的战斗协议" if proto_mode == "extended" else "官方战斗协议"
    )
    proto_filename = (
        active_proto.get("filename")
        or ((active_proto.get("candlc") or {}).get("filename") if proto_mode == "extended" else None)
        or (active_proto.get("official_worldbook") or {}).get("filename")
        or ""
    )
    raw_proto_ver = str(baseline.get("protocol_version") or "").strip()
    proto_ver = "" if raw_proto_ver.lower() == "unknown" else raw_proto_ver
    proto = proto_ver or (proto_display if proto_mode == "extended" else "官方基础战斗协议")
    combat_detail = bool(focus_stage == "combat" or (include_combat and focus_stage not in ("appearance", "voices")))
    loaded_modules: list[str] = ["角色创作核心协作原则", f"生效战斗协议·{proto_display}"]

    dmg_cats = " / ".join(baseline.get("damage_major_categories") or ["物理", "能量", "精神", "真实"])
    asc = baseline.get("ascension_tiers") or {}
    elem_max = _ascension_max_slots(asc.get("要素") or {}, 3)
    sections: list[str] = [
        "【《命定之诗》角色自然创作协作规范】",
        "写到本作的人物、地点或旧事，先看当前作品的依据。让实际经历影响人物此刻怎样说话、作选择。"
        "区分世界书通用设定、本存档已发生的事和这次提出的可能性。检索结果要核对条目正文、扩展和启用状态；"
        "通用条目可以保留塑造人物的性格来由，给其他存档留出建立关系的机会。",
        "1. 只要进入角色创作（无论原创/改编、已起名/未起名，或人设起手、战斗机制起手、人设与战斗同步起手），当轮即可建档并在自然对话中持续小版本迭代，绝不强迫用户一上来填满整表。",
        "2. 修改直接沉淀到档案版本链（或同档分支 `fork` 对照不同路线）；长期避雷与创作口癖统一遵守全局「创作准则 / 偏好与避雷池」。",
        "3. 禁止把推理/脑洞包装成已发生的剧情事实；禁止只靠堆砌几个性格标签写空洞扩写，应通过具体过去经历、日常小习惯、旧决定与生活张力来体现性格。",
        "4. 禁止把一切经历都简化为创伤/复仇/警惕/讨好主角；除非用户明确要求，否则人物应有属于自己的独立生活与旧识。",
        "5. 用户要求局部修改（如只改服装、只改某条技能或一段经历）时，只调整被点名部分，其余已定内容保持原封不动。",
    ]

    if standalone_generic:
        sections.append("6. 【独立通用人物约束】当前角色保持独立通用身份，不要强行把经历绑定到玩家/当前主角身上。")
        loaded_modules.append("独立通用人物防强绑")
    else:
        sections.append("6. 【融入当前剧情】用户允许该角色与当前剧情/主角建立直接关联，但仍须保留其独立人格。")
        loaded_modules.append("剧情关联允许")

    # 当前生效战斗协议摘要（动态对齐酒馆实际挂载；战斗阶段细则区统一给出硬表与红线，避免重复）
    proto_source_hint = f"（来源：{proto_filename}）" if proto_filename else ""
    proto_block = [
        "",
        f"【当前酒馆生效战斗协议：{proto_display}{proto_source_hint}】",
        f"- 协议模式：`{proto_mode}`｜版本基线：{proto}；人设起手、战斗机制起手或同步起手均可随时起草与记录战斗面板及技能。",
    ]
    if not combat_detail:
        proto_block.append(
            f"- 通用红线：伤害大类仅限 {dmg_cats}；不得直接永久修改基础五维属性；对敌减益与控制须写明对抗/豁免检定与反制空间；"
            f"登神长阶中要素（最多 {elem_max} 个）、权能、法则互斥，Lv.25 神位可与法则共存。"
        )
    sections.extend(proto_block)

    sample = _load_reference_entry_sample(reference_entry_uid, db_path=db_path)
    if sample:
        loaded_modules.append(f"参考模板 UID #{sample['uid']}")
        sections.extend(
            [
                "",
                f"【参考模板：条目 #{sample['uid']}（{sample['comment']}）】",
                "- 请按用户要求参考该条目的行文层次与栏目组织（保留作者风格并对齐当前生效协议）：",
                f"```text\n{sample['excerpt']}\n```",
            ]
        )
    else:
        loaded_modules.append("官方通用角色模板（UID=42）")
        sections.extend(
            [
                "",
                "【默认通用角色模板：官方世界书 UID=42（[本体][额外设定]角色生成 `<char_info>`）】",
                "- 默认遵循官方通用 `<char_info>` 结构（绝不把某位社区作者的私有格式当成默认标准）：",
                "  · 人设字段：`姓名` / `生命层级` / `等级` / `种族` / `身份` / `职业` / `性格` / `喜爱` / `外貌特质` / `衣物装饰` / `背景故事`",
                "  · 战斗字段：`属性（力量/敏捷/体质/智力/精神）` / `资源（HP/MP/SP）` / `技能` / `装备` / `道具` / `登神长阶（要素/权能/法则/神位/神国）`",
                "- 【模板完全自由】玩家随时可以要求学习并套用酒馆中任意其他作者的模板，或按需求自拟全新模板（建档或修订时传入 `templateSpec` 声明章节结构，系统完整度将动态按该模板核算）。",
            ]
        )

    if focus_stage == "appearance":
        loaded_modules.append("阶段4·外貌与着装专项规范")
        sections.extend(
            [
                "",
                "【当前焦点：外貌与着装描写（仅处理视觉维度）】",
                "- 只讨论与描写外貌特质、衣物装饰细节、种族视觉特征、身体数据与辨识标志，不要擅自改写背景经历、人际关系或剧情。",
                "- 若用户附带了立绘/参考图：严格区分「图片里能确认看到的事实」与「你对未画出细节的合理推测」，保留用户指定的画风、神态与特征。",
            ]
        )
    elif focus_stage == "voices":
        loaded_modules.append("阶段5·角色语料可选参考")
        sections.extend(
            [
                "",
                "【当前焦点：说话方式与角色语料（可选创作工具，不必强求写全）】",
                "- 可按需要分角度打磨角色语料与台词质感：对外语料（不同场合如何开口）、内心语料（独处犹豫与私心）、他者视角（旧识同伴怎么评价她）、演绎边界（希望守住的性格与口吻底线）。",
            ]
        )
    elif focus_stage == "formal_entry":
        loaded_modules.append("阶段6·正式条目格式与变量红线")
        sections.extend(
            [
                "",
                "【当前焦点：整理正式人物条目】",
                "- 将已定稿的人设与战斗配置整理为清晰完整的世界书人物条目；暂缺栏目可先留待续写，不许为了填满栏目编造空话。",
                "- 严禁擅自改写已确认的人物关系；不重复堆砌已在档案里写明过的同一事实。",
                "- 遵守官方世界书变量/宏红线：EJS `<% ... %>` 代码块内绝不能直接出现 `{{user}}`、`<user>` 或 `<char>` 宏；初始化必须采用幂等标记 + 缺键补齐，绝不用 `skillCount < N` 覆盖玩家存档。",
            ]
        )

    numeric_tables: dict[str, Any] | None = None
    if combat_detail:
        loaded_modules.append(f"战斗面板细则·{proto_display}")
        numeric_tables = _combat_numeric_tables(baseline)
        q_limits = baseline.get("quality_limits") or {}
        caps_lines = []
        for q in QUALITY_ORDER:
            info = q_limits.get(q)
            if not info:
                continue
            limits = []
            for label, key in (("威力", "skill_power"), ("消耗", "skill_cost"), ("常规百分比", "pct_mod"),
                               ("减伤百分比", "dr_pct"), ("装备攻防", "gear_stat")):
                if interval := info.get(key):
                    limits.append(f"{label}≤{interval[1]:g}")
            if limits:
                caps_lines.append(f"  · {q}：" + "，".join(limits))
        sections.extend(
            [
                "",
                f"【当前焦点：战斗面板细则与核心数值表（{proto_display} · {proto}）】",
                "- 战斗设计绝不反过来破坏已定的人物经历与性格；先战斗起手时，后续人设也应与构筑风味相呼应。",
                *_format_combat_tables_text(baseline, numeric_tables),
                "- 品质上限约束：\n" + ("\n".join(caps_lines) if caps_lines else "  · 按当前生效协议档位核对品质上限。"),
                f"- 行动经济与伤害大类：伤害大类仅限 {dmg_cats}；主动技能须标明消耗前缀（`攻击/动作/反应/免费动作: XX MP/SP`），被动技能注明 `无`。",
            ]
        )

    sections.extend(["", "【回复形式】", "- 请直接以自然中文对话回复。闲聊、推敲或局部微调时，围绕当前话题，定稿修改直接落入档案版本链。"])
    _ = include_web_bridge  # 保留参数签名向下兼容；旧版桥接提案块已下线

    pack: dict[str, Any] = {
        "protocol_version": proto_ver,
        "active_protocol": baseline["active_protocol"],
        "loaded_modules": loaded_modules,
        "rules_text": "\n".join(sections),
    }
    if numeric_tables is not None:
        pack["numeric_tables"] = numeric_tables
    return pack
