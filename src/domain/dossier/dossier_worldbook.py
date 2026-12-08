"""Resolve installed counterparts and package the complete entries from local dossiers."""

from __future__ import annotations

import difflib
import json
import re
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

from src.domain.character.character_builder import (
    _safe_json_for_script,
    build_standalone_character_worldbook,
    generate_viewer_profile_block,
)
from src.domain.character.portrait_overrides import get_target_override, validate_external_url
from src.domain.dossier.dossier_store import DEFAULT_CHARACTER_DRAFT_NAME, DossierConflict, _atomic_write, dossier_edit_version
from src.domain.event.event_builder import build_standalone_event_worldbook
from src.domain.character.independent_oc import build_independent_worldbook
from src.domain.knowledge_base import worldbook_entry
from src.core.safety import (
    assert_writable_path, character_author, entry_name, filesystem_path, get_source_paths,
    is_protected_oc, load_config, sha256_bytes, sha256_text,
)
from src.core.studio_runtime import studio_url
from src.protocol.workshop_identity import NATIVE, VERIFIED, book_identities
from src.core.worldbook_discovery import _attached_role, _bound_paths, _entries, _version

_SERIES = {"official_worldbook", "primary_dlc", "candlc_framework"}
_REFERENCE_ONLY = {"official_worldbook", "candlc_framework"}
_EXPORT_NAMES = {"whole_entry": "完整世界书条目.json", "collection": "我的自建合集.json"}
_MAX_UID = 2**53
PORTRAIT_LOCAL_ONLY_NOTE = "本地图片仅作命定织谱预览，需带入酒馆请填写图床外链"
_PROFILE_DECL_RE = re.compile(r"\b(?:const|let|var)\s+profile\s*=\s*\{")


_FILE_REF_RE = re.compile(r"^([a-z_]+):file:[^:]+:(uid:(?:0|[1-9][0-9]*))$")


def _candidate_source_refs(*refs: object) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()
    for raw in refs:
        if not isinstance(raw, str):
            continue
        cleaned = raw.strip()
        if not cleaned:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            candidates.append(cleaned)
        if m := _FILE_REF_RE.fullmatch(cleaned):
            canonical = f"{m[1]}:{m[2]}"
            if canonical not in seen:
                seen.add(canonical)
                candidates.append(canonical)
    return candidates


def resolve_export_portrait_override(
    dossiers_dir: Path | None,
    dossier: dict,
    direction: dict,
    installed: InstalledEntry | None = None,
) -> dict | None:
    """按 档案自身覆写 -> 绑定/基底现装角色覆写 的顺序解析导出可用的立绘覆写状态。"""
    if dossiers_dir is None:
        return None
    did = dossier.get("dossier_id")
    if isinstance(did, str) and did.strip():
        try:
            own = get_target_override(dossiers_dir, f"dossier:{did}")
            if own.get("hasOverride"):
                return own
        except ValueError:
            pass
    refs = _candidate_source_refs(
        (direction.get("tavern_binding") or {}).get("ref"),
        installed.ref if installed is not None else None,
        direction.get("origin_source_ref"),
        dossier.get("origin_source_ref"),
    )
    for source_ref in refs:
        try:
            inherited = get_target_override(dossiers_dir, source_ref)
            if inherited.get("hasOverride"):
                return inherited
        except ValueError:
            continue
    return None


def _ordered_external_items(override: dict | None) -> list[dict]:
    if not isinstance(override, dict) or not override.get("hasOverride"):
        return []
    raw_items = override.get("items") or []
    active = override.get("active") if isinstance(override.get("active"), dict) else None
    ordered: list[dict] = []
    seen_urls: set[str] = set()
    candidates = [active, *raw_items] if active else list(raw_items)
    for item in candidates:
        if not isinstance(item, dict) or item.get("kind") != "url":
            continue
        raw_url = item.get("url")
        try:
            clean_url, _ = validate_external_url(raw_url)
        except ValueError:
            continue
        if clean_url in seen_urls:
            continue
        seen_urls.add(clean_url)
        ordered.append({"url": clean_url, "title": str(item.get("title") or "").strip()})
    return ordered


def portrait_export_summary(override: dict | None) -> dict:
    """生成导出回执中的外链立绘提示元数据（绝不包含本地路径）。"""
    if not isinstance(override, dict) or not override.get("hasOverride"):
        return {}
    external = _ordered_external_items(override)
    if external:
        return {"portraitExternalCount": len(external), "portraitLocalOnly": False}
    if override.get("hasLocalOnly"):
        return {
            "portraitExternalCount": 0,
            "portraitLocalOnly": True,
            "portraitExportNote": PORTRAIT_LOCAL_ONLY_NOTE,
        }
    return {}


def _gallery_entries_from_external(external_items: list[dict]) -> list[dict]:
    return [
        {
            "title": item["title"] or ("主立绘" if idx == 0 else f"备用立绘 {idx + 1}"),
            "sources": [item["url"]],
        }
        for idx, item in enumerate(external_items)
    ]


def _merge_gallery_entries(external_items: list[dict], existing_gallery: object) -> list[dict]:
    merged = _gallery_entries_from_external(external_items)
    seen = {item["url"] for item in external_items}
    if isinstance(existing_gallery, list):
        for photo in existing_gallery:
            if isinstance(photo, dict):
                sources = [s for s in (photo.get("sources") or []) if isinstance(s, str) and s not in seen]
                if sources:
                    merged.append({**photo, "sources": sources})
            elif isinstance(photo, str) and photo not in seen:
                merged.append({"title": f"备用立绘 {len(merged) + 1}", "sources": [photo]})
    return merged


def _find_matching_delimiter(text: str, open_pos: int, open_ch: str, close_ch: str) -> int:
    """字符串与注释感知的 JS 定界符（{} / []）配对查找（零执行）。"""
    if open_pos < 0 or open_pos >= len(text) or text[open_pos] != open_ch:
        return -1
    depth = 0
    i = open_pos
    n = len(text)
    in_str: str | None = None
    in_line_comment = False
    in_block_comment = False
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_str is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch in ('"', "'", "`"):
            in_str = ch
            i += 1
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _find_matching_brace(text: str, open_pos: int) -> int:
    """字符串与注释感知的 JS 对象花括号配对查找（零执行）。"""
    return _find_matching_delimiter(text, open_pos, "{", "}")


def _find_matching_bracket(text: str, open_pos: int) -> int:
    """字符串与注释感知的 JS 数组方括号配对查找（零执行）。"""
    return _find_matching_delimiter(text, open_pos, "[", "]")


def _find_top_level_array_prop(obj_text: str, prop_name: str) -> tuple[int, int] | None:
    """在 JS 对象字面量顶层（depth == 1）查找 `prop_name: [ ... ]` 的方括号起止下标。"""
    i = 0
    n = len(obj_text)
    brace_depth = 0
    bracket_depth = 0
    paren_depth = 0
    in_str: str | None = None
    in_line_comment = False
    in_block_comment = False
    prop_re = re.compile(rf'(?:"{re.escape(prop_name)}"|\'{re.escape(prop_name)}\'|(?<![$\w]){re.escape(prop_name)}(?![$\w]))\s*:\s*\[')

    while i < n:
        ch = obj_text[i]
        nxt = obj_text[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_str is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if brace_depth == 1 and bracket_depth == 0 and paren_depth == 0:
            if m := prop_re.match(obj_text, i):
                bracket_start = m.end() - 1
                bracket_end = _find_matching_bracket(obj_text, bracket_start)
                if bracket_end != -1:
                    return bracket_start, bracket_end
        if ch in ('"', "'", "`"):
            in_str = ch
            i += 1
            continue
        if ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth -= 1
        elif ch == "[":
            bracket_depth += 1
        elif ch == "]":
            bracket_depth -= 1
        elif ch == "(":
            paren_depth += 1
        elif ch == ")":
            paren_depth -= 1
        i += 1
    return None


def _inject_external_portraits_into_body(body: str, char_name: str, external_items: list[dict]) -> str:
    """将用户配置的公网图床外链同步到导出的条目正文（保留既有 EJS 语法与其他字段）。"""
    if not external_items:
        return body
    cover_url = external_items[0]["url"]
    match = _PROFILE_DECL_RE.search(body)
    if match:
        brace_start = match.end() - 1
        brace_end = _find_matching_brace(body, brace_start)
        if brace_end != -1:
            raw_obj = body[brace_start : brace_end + 1]
            line_start = body.rfind("\n", 0, match.start()) + 1
            base_indent = " " * (len(body[line_start : match.start()]) - len(body[line_start : match.start()].lstrip(" ")))
            try:
                parsed = json.loads(raw_obj)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                parsed["coverUrl"] = cover_url
                parsed["avatarUrl"] = cover_url
                parsed["gallery"] = _merge_gallery_entries(external_items, parsed.get("gallery"))
                formatted = _safe_json_for_script(parsed, indent=2)
                lines = formatted.splitlines()
                reindented = "\n".join([lines[0], *(base_indent + line for line in lines[1:])])
                return body[:brace_start] + reindented + body[brace_end + 1 :]
            # JS 对象字面量含非标准 JSON 写法时，保守更新/注入 coverUrl、avatarUrl 与 gallery
            updated_obj = raw_obj
            cover_lit = _safe_json_for_script(cover_url)
            raw_gallery_lit = _safe_json_for_script(_gallery_entries_from_external(external_items), indent=2)
            gal_lines = raw_gallery_lit.splitlines()
            gallery_lit = "\n".join([gal_lines[0], *(base_indent + "  " + line for line in gal_lines[1:])])
            for key in ("coverUrl", "avatarUrl"):
                prop_re = re.compile(rf'(["\']?{key}["\']?\s*:\s*)(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')')
                if prop_re.search(updated_obj):
                    updated_obj = prop_re.sub(lambda m, lit=cover_lit: m.group(1) + lit, updated_obj, count=1)
                else:
                    updated_obj = updated_obj[0] + f'\n{base_indent}  "{key}": {cover_lit},' + updated_obj[1:]
            gal_span = _find_top_level_array_prop(updated_obj, "gallery")
            if gal_span is not None:
                b_start, b_end = gal_span
                updated_obj = updated_obj[:b_start] + gallery_lit + updated_obj[b_end + 1 :]
            else:
                updated_obj = updated_obj[0] + f'\n{base_indent}  "gallery": {gallery_lit},' + updated_obj[1:]
            return body[:brace_start] + updated_obj + body[brace_end + 1 :]

    block = generate_viewer_profile_block(
        {
            "name": char_name,
            "hasViewerProfile": True,
            "viewerProfile": {
                "characterName": char_name,
                "coverUrl": cover_url,
                "avatarUrl": cover_url,
                "gallery": _gallery_entries_from_external(external_items),
            },
        }
    )
    return f"{block}\n\n{body}" if body.strip() else block


def apply_external_portraits_to_design(design: dict, override: dict | None) -> dict:
    """将外链立绘注入结构化角色设计字典（用于 structured_draft 导出）。"""
    external_items = _ordered_external_items(override)
    if not external_items:
        return design
    updated = deepcopy(design)
    vp = updated.get("viewerProfile") if isinstance(updated.get("viewerProfile"), dict) else {}
    cover_url = external_items[0]["url"]
    vp["characterName"] = vp.get("characterName") or updated.get("name") or "未命名角色"
    vp["coverUrl"] = cover_url
    vp["avatarUrl"] = cover_url
    vp["gallery"] = _merge_gallery_entries(external_items, vp.get("gallery"))
    updated["hasViewerProfile"] = True
    updated["viewerProfile"] = vp
    return updated


def _uid(value: object) -> int:
    if isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,15}", value):
        value = int(value)
    if type(value) is not int or not 0 <= value < _MAX_UID:
        raise ValueError("世界书条目 UID 须为酒馆可无损保存的非负整数。")
    return value


def _title(entry: dict) -> str:
    return entry_name(str(entry.get("comment") or entry.get("name") or ""))


def _metadata(entry: dict) -> dict:
    return {key: deepcopy(value) for key, value in entry.items() if key != "content"}


_REFERENCE_INTERNAL_FIELDS = frozenset({
    "uid", "displayIndex", "matchPersonaDescription", "matchCharacterDescription",
    "matchCharacterPersonality", "matchCharacterDepthPrompt", "matchScenario",
    "matchCreatorNotes", "useGroupScoring", "extensions", "extra", "ignoreBudget",
    "outletName", "triggers", "automationId",
})


def validate_entry_fields(entry: object) -> dict:
    if not isinstance(entry, dict) or not entry or "entries" in entry:
        raise ValueError("请提供一条世界书条目的字段。")
    fields = _metadata(entry)
    if "uid" in fields:
        fields["uid"] = _uid(fields["uid"])
    for key in ("key", "keysecondary", "triggers"):
        if key in fields and (not isinstance(fields[key], list) or not all(isinstance(x, str) for x in fields[key])):
            raise ValueError(f"条目 {key} 须为字符串列表。")
    for key in ("comment", "name"):
        if key in fields and not isinstance(fields[key], str):
            raise ValueError(f"条目 {key} 须为文本。")
    for key in ("extra", "extensions", "characterFilter"):
        if key in fields and fields[key] is not None and not isinstance(fields[key], dict):
            raise ValueError(f"条目 {key} 须为 JSON 对象。")
    return fields


def _origin(entry: dict, rows, role: str, config: dict) -> tuple[bool, bool]:
    uid = entry["uid"]
    comment = str(entry.get("comment") or "")
    identity = book_identities([row for row in rows if isinstance(row, dict) and "uid" in row]).get(uid)
    authored = bool(character_author(role, uid, comment, config))
    protected, _ = is_protected_oc({"project_id": "LOCAL_NATIVE" if identity == NATIVE else "",
                                    "character_name": _title(entry), "comment": comment}, config)
    return protected or authored or role in _REFERENCE_ONLY, identity == VERIFIED and not authored


def capture_binding(ref: str, digest: str, source_dlc: Path | None) -> tuple[dict, str]:
    if not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise ValueError("绑定条目时请提供查阅原件返回的 contentSHA256。")
    config = load_config()
    paths = get_source_paths(config)
    if source_dlc is not None:
        paths["primary_dlc"] = source_dlc
    role, filename, rows, entry = worldbook_entry(ref, paths)
    if role in _REFERENCE_ONLY:
        raise ValueError("官方世界书与 canDLC 仅供引用，请绑定实际要编辑的人物或事件条目。")
    content = entry.get("content")
    if not isinstance(content, str) or sha256_text(content) != digest.lower():
        raise DossierConflict("来源正文已变化，请重新读取完整条目。")
    title = _title(entry)
    if not title:
        raise ValueError("来源条目缺少可用于核对身份的标题。")
    uid = _uid(entry.get("uid"))
    if str(uid) != ref.rsplit(":", 1)[-1]:
        raise ValueError("来源条目的 UID 与来源标识不一致。")
    protected, workshop = _origin(entry, rows, role, config)
    return {"ref": ref, "role": role, "filename": filename, "uid": uid, "title": title,
            "fields": _metadata(entry), "protected": protected, "workshop": workshop}, content


@dataclass(frozen=True)
class InstalledEntry:
    ref: str
    filename: str
    entry: dict
    protected: bool
    workshop: bool
    reference_only: bool = False


def current_source_books(role: str, filename: str | None, config: dict, source_dlc: Path | None) -> list[Path]:
    configured = get_source_paths(config).get(role)
    if role == "primary_dlc" and source_dlc is not None:
        configured = source_dlc
    if role == "bound_worldbook":
        return [path for path in _bound_paths(config) if path.name == filename]
    if role in _SERIES:
        attached = [path for path in _bound_paths(config) if _attached_role(path, config) == role]
        if configured is not None:
            attached = [path for path in attached if path.parent == configured.parent]
        if attached:
            return attached
    return [configured] if configured is not None else []


def current_entry(dossier: dict, direction: dict, source_dlc: Path | None) -> tuple[InstalledEntry | None, str]:
    binding = direction.get("tavern_binding")
    legacy_uid = dossier.get("reference_entry_uid")
    if not binding and legacy_uid is None:
        origin_ref = direction.get("origin_source_ref") or dossier.get("origin_source_ref")
        if isinstance(origin_ref, str) and origin_ref.strip():
            ref = origin_ref.strip()
            try:
                config = load_config()
                paths = get_source_paths(config)
                if source_dlc is not None:
                    paths["primary_dlc"] = source_dlc
                _, filename, _, entry = worldbook_entry(ref, source_paths=paths)
                return InstalledEntry(
                    ref=ref,
                    filename=filename,
                    entry=entry,
                    protected=True,
                    workshop=False,
                    reference_only=True,
                ), ""
            except (OSError, ValueError, KeyError, TypeError):
                return None, "source_unavailable"
        return None, "unbound"
    try:
        config = load_config()
        if binding:
            role, uid, title, filename = (binding[k] for k in ("role", "uid", "title", "filename"))
        else:
            # This legacy field was also used to sample a different character. Match the title exactly.
            role, uid, title, filename = "primary_dlc", _uid(legacy_uid), _title({"name": dossier.get("name")}), None
        found = []
        for path in current_source_books(role, filename, config, source_dlc):
            rows = _entries(path)
            candidates = [row for row in rows if str(row["uid"]) == str(uid) and _title(row) == title]
            if len(candidates) != 1:
                continue
            entry = candidates[0]
            ref = (f"{role}:file:{path.name}:uid:{uid}" if role == "bound_worldbook" or _version(role, path.name)
                   else f"{role}:uid:{uid}")
            protected, workshop = _origin(entry, rows, role, config)
            found.append(InstalledEntry(ref, path.name, entry, protected, workshop))
    except (OSError, ValueError, KeyError, TypeError):
        return None, "source_unavailable"
    if len(found) == 1:
        return found[0], ""
    return None, "ambiguous_source" if found else "source_unavailable" if binding else "unbound"


def _dossier_entry(service, dossier, direction):
    installed, _ = current_entry(dossier, direction, service.source_dlc_path)
    return build_entry(dossier, direction, installed)


_CN_TIER_ORDINALS = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七"}


def _yaml_block_lines(key: str, text: str, indent: str = "") -> list[str]:
    clean = str(text or "").strip()
    if not clean:
        return []
    lines = clean.splitlines()
    if len(lines) == 1 and ":" not in clean and len(clean) <= 80:
        return [f"{indent}{key}: {clean}"]
    return [f"{indent}{key}: |", *(f"{indent}  {ln}" for ln in lines)]


def _format_effect_lines(effects: object, indent: str = "      ") -> list[str]:
    out: list[str] = []
    if isinstance(effects, dict):
        for k, v in effects.items():
            val = str(v or "").strip()
            if val:
                out.append(f"{indent}{k}: {val}")
    elif isinstance(effects, list):
        for row in effects:
            if isinstance(row, dict):
                k = str(row.get("name") or row.get("key") or "效果").strip()
                v = str(row.get("text") or row.get("val") or row.get("value") or "").strip()
                if v:
                    out.append(f"{indent}{k}: {v}")
            elif isinstance(row, str) and row.strip():
                out.append(f"{indent}{row.strip()}")
    elif isinstance(effects, str) and effects.strip():
        for ln in effects.strip().splitlines():
            if ln.strip():
                out.append(f"{indent}{ln.strip()}")
    return out


def _format_tags_bracket(tags: object) -> str:
    if isinstance(tags, list):
        items = [str(t).strip() for t in tags if str(t).strip()]
    elif isinstance(tags, str) and tags.strip():
        items = [tags.strip()]
    else:
        items = []
    if not items:
        return ""
    return "".join(t if (t.startswith("[") and t.endswith("]")) else f"[{t}]" for t in items)


def synthesize_entry_skeleton(dossier: dict, direction: dict) -> str:
    """当 formal_markdown 暂空而 structured_draft 非空时，合成合法可读的官方 UID=42 <char_info> YAML 条目骨架。"""
    from src.protocol.combat_guardrail import role_tier

    draft = direction.get("structured_draft") if isinstance(direction.get("structured_draft"), dict) else {}
    profile = draft.get("viewerProfile") if isinstance(draft.get("viewerProfile"), dict) else {}
    meta = profile.get("metadata") if isinstance(profile.get("metadata"), dict) else {}
    panel = draft.get("panel") if isinstance(draft.get("panel"), dict) else {}

    name = str(dossier.get("name") or draft.get("name") or DEFAULT_CHARACTER_DRAFT_NAME).strip()
    tier = role_tier({**direction, "name": name}) or role_tier(dossier)
    level = draft.get("level") or panel.get("level") or panel.get("等级")

    lines: list[str] = ["<char_info>", f"姓名: {name}"]
    if tier in _CN_TIER_ORDINALS:
        lines.append(f"生命层级: 第{_CN_TIER_ORDINALS[tier]}层级")
    if isinstance(level, (int, float)) and not isinstance(level, bool):
        lines.append(f"等级: {int(level)}")
    elif isinstance(level, str) and level.strip():
        lines.append(f"等级: {level.strip()}")

    def _pick(*keys: str) -> str:
        for container in (draft, panel, profile, meta):
            for k in keys:
                val = container.get(k)
                if isinstance(val, list):
                    joined = "、".join(str(x).strip() for x in val if str(x).strip())
                    if joined:
                        return joined
                elif isinstance(val, str) and val.strip():
                    return val.strip()
        return ""

    for label, keys in (
        ("种族", ("race", "种族")),
        ("身份", ("identity", "身份")),
        ("职业", ("career", "profession", "职业", "职业定位")),
    ):
        if val := _pick(*keys):
            lines.append(f"{label}: {val}")

    for label, keys in (
        ("性格", ("personality", "性格")),
        ("喜爱", ("like", "likes", "喜爱", "喜好")),
        ("外貌特质", ("app", "appearance", "外貌特质", "外貌")),
        ("衣物装饰", ("cloth", "clothing", "衣物装饰", "着装", "衣着")),
        ("背景故事", ("backgroundInfo", "background", "背景故事", "背景")),
    ):
        val = _pick(*keys)
        if not val and label == "背景故事":
            val = str(dossier.get("tagline") or draft.get("mainContent") or "").strip()
        if val:
            lines.extend(_yaml_block_lines(label, val))

    attrs = draft.get("attributes") or panel.get("attributes") or panel.get("属性")
    if isinstance(attrs, dict) and attrs:
        attr_rows: list[str] = []
        attr_map = (
            ("力量", ("力量", "力", "strength")),
            ("敏捷", ("敏捷", "敏", "agility", "dexterity")),
            ("体质", ("体质", "体", "constitution")),
            ("智力", ("智力", "智", "intelligence")),
            ("精神", ("精神", "精", "spirit", "mind")),
        )
        for cn, aliases in attr_map:
            for al in aliases:
                if al in attrs and attrs[al] not in (None, ""):
                    attr_rows.append(f"  {cn}: {attrs[al]}")
                    break
        if attr_rows:
            lines.append("属性:")
            lines.extend(attr_rows)

    resources = draft.get("resources") or panel.get("resources") or panel.get("资源")
    if isinstance(resources, dict) and resources:
        res_rows: list[str] = []
        for cn, aliases in (("HP", ("HP", "hp", "生命值")), ("MP", ("MP", "mp", "法力值")), ("SP", ("SP", "sp", "体力值"))):
            for al in aliases:
                if al in resources and resources[al] not in (None, ""):
                    res_rows.append(f"  {cn}: {resources[al]}")
                    break
        if res_rows:
            lines.append("资源:")
            lines.extend(res_rows)

    skills = draft.get("skills") if isinstance(draft.get("skills"), list) else []
    if skills:
        lines.append("技能:")
        for sk in skills:
            if not isinstance(sk, dict):
                continue
            sk_name = str(sk.get("name") or sk.get("名称") or "").strip()
            if not sk_name:
                continue
            lines.append(f"  - 名称: {sk_name}")
            if q := str(sk.get("quality") or sk.get("品质") or "").strip():
                lines.append(f"    品质: {q}")
            if st := str(sk.get("type") or sk.get("类型") or "").strip():
                lines.append(f"    类型: {st}")
            raw_power = sk.get("power") if sk.get("power") is not None else sk.get("威力")
            if raw_power is not None and not isinstance(raw_power, bool) and str(raw_power).strip() != "":
                power_str = str(int(raw_power)) if isinstance(raw_power, float) and raw_power.is_integer() else str(raw_power).strip()
                lines.append(f"    威力: {power_str}")
            cost = str(sk.get("costText") or sk.get("cost") or sk.get("消耗") or "").strip()
            if cost:
                lines.append(f"    消耗: {cost}")
            tags_str = _format_tags_bracket(sk.get("tags") or sk.get("标签"))
            if tags_str:
                lines.append(f"    标签: {tags_str}")
            eff_lines = _format_effect_lines(sk.get("effects") or sk.get("效果"))
            if eff_lines:
                lines.append("    效果: |")
                lines.extend(eff_lines)
            desc = str(sk.get("description") or sk.get("desc") or sk.get("描述") or "").strip()
            if desc:
                lines.extend(_yaml_block_lines("描述", desc, indent="    "))

    gears = draft.get("gears") or draft.get("equipment") or []
    if isinstance(gears, list) and gears:
        lines.append("装备:")
        for gr in gears:
            if not isinstance(gr, dict):
                continue
            gr_name = str(gr.get("name") or gr.get("名称") or "").strip()
            if not gr_name:
                continue
            lines.append(f"  - 名称: {gr_name}")
            if q := str(gr.get("quality") or gr.get("品质") or "").strip():
                lines.append(f"    品质: {q}")
            if gt := str(gr.get("type") or gr.get("类型") or "").strip():
                lines.append(f"    类型: {gt}")
            raw_atk = gr.get("attack") if gr.get("attack") is not None else gr.get("攻击")
            if raw_atk is not None and not isinstance(raw_atk, bool) and str(raw_atk).strip() != "":
                atk_str = str(int(raw_atk)) if isinstance(raw_atk, float) and raw_atk.is_integer() else str(raw_atk).strip()
                lines.append(f"    攻击: {atk_str}")
            raw_def = gr.get("defense") if gr.get("defense") is not None else gr.get("防御")
            if raw_def is not None and not isinstance(raw_def, bool) and str(raw_def).strip() != "":
                def_str = str(int(raw_def)) if isinstance(raw_def, float) and raw_def.is_integer() else str(raw_def).strip()
                lines.append(f"    防御: {def_str}")
            tags_str = _format_tags_bracket(gr.get("tags") or gr.get("标签"))
            if tags_str:
                lines.append(f"    标签: {tags_str}")
            eff_lines = _format_effect_lines(gr.get("effects") or gr.get("效果"))
            if eff_lines:
                lines.append("    效果: |")
                lines.extend(eff_lines)
            desc = str(gr.get("description") or gr.get("desc") or gr.get("描述") or "").strip()
            if desc:
                lines.extend(_yaml_block_lines("描述", desc, indent="    "))
            if pos := str(gr.get("slot") or gr.get("position") or gr.get("位置") or "").strip():
                lines.append(f"    位置: {pos}")

    items = draft.get("items") if isinstance(draft.get("items"), list) else []
    if items:
        lines.append("道具:")
        for it in items:
            if not isinstance(it, dict):
                continue
            it_name = str(it.get("name") or it.get("名称") or "").strip()
            if not it_name:
                continue
            lines.append(f"  - 名称: {it_name}")
            if q := str(it.get("quality") or it.get("品质") or "").strip():
                lines.append(f"    品质: {q}")
            if it_t := str(it.get("type") or it.get("类型") or "").strip():
                lines.append(f"    类型: {it_t}")
            if it.get("count") is not None:
                lines.append(f"    数量: {it['count']}")
            tags_str = _format_tags_bracket(it.get("tags") or it.get("标签"))
            if tags_str:
                lines.append(f"    标签: {tags_str}")
            eff_lines = _format_effect_lines(it.get("effects") or it.get("效果"))
            if eff_lines:
                lines.append("    效果: |")
                lines.extend(eff_lines)
            desc = str(it.get("description") or it.get("desc") or it.get("描述") or "").strip()
            if desc:
                lines.extend(_yaml_block_lines("描述", desc, indent="    "))

    # 登神长阶：整合 elementsList / powerName / lawsList / throneName / domainName / ascensions
    elements: list[dict] = []
    powers: list[dict] = []
    laws: list[dict] = []
    divinity_name = str(draft.get("throneName") or "").strip()
    domain_name = str(draft.get("domainName") or "").strip()
    domain_desc = str(draft.get("domainDesc") or "").strip()

    for el in draft.get("elementsList") or []:
        if isinstance(el, dict) and str(el.get("name") or "").strip():
            elements.append(el)
    if p_name := str(draft.get("powerName") or "").strip():
        powers.append({"name": p_name, "effect": str(draft.get("powerActive") or "").strip(), "desc": str(draft.get("powerDesc") or "").strip()})
    for lw in draft.get("lawsList") or []:
        if isinstance(lw, dict) and str(lw.get("name") or "").strip():
            laws.append(lw)
    for asc in draft.get("ascensions") or []:
        if not isinstance(asc, dict):
            continue
        aname = str(asc.get("name") or "").strip()
        if not aname:
            continue
        akind = str(asc.get("kind") or asc.get("type") or "").strip()
        if akind in ("element", "要素") and not any(e.get("name") == aname for e in elements):
            elements.append(asc)
        elif akind in ("power", "权能") and not any(p.get("name") == aname for p in powers):
            powers.append(asc)
        elif akind in ("law", "法则") and not any(l.get("name") == aname for l in laws):
            laws.append(asc)
        elif akind in ("divinity", "神位") and not divinity_name:
            divinity_name = aname
        elif akind in ("domain", "神国") and not domain_name:
            domain_name = aname
            domain_desc = str(asc.get("description") or asc.get("desc") or "").strip()

    if elements or powers or laws or divinity_name or domain_name:
        lines.append("登神长阶:")
        if elements:
            lines.append("  要素:")
            for el in elements:
                lines.append(f"    - 名称: {str(el.get('name')).strip()}")
                eff = el.get("passive") or el.get("effects") or el.get("effect") or el.get("desc") or el.get("description")
                eff_lines = _format_effect_lines(eff, indent="        ")
                if eff_lines:
                    lines.append("      效果: |")
                    lines.extend(eff_lines)
        if powers:
            lines.append("  权能:")
            for pw in powers:
                lines.append(f"    - 名称: {str(pw.get('name')).strip()}")
                eff = pw.get("effect") or pw.get("effects") or pw.get("active") or pw.get("desc") or pw.get("description")
                eff_lines = _format_effect_lines(eff, indent="        ")
                if eff_lines:
                    lines.append("      效果: |")
                    lines.extend(eff_lines)
        if laws:
            lines.append("  法则:")
            for lw in laws:
                lines.append(f"    - 名称: {str(lw.get('name')).strip()}")
                if p_val := str(lw.get("passiveVal") or "").strip():
                    p_key = str(lw.get("passiveName") or "常驻").strip()
                    lines.extend(_yaml_block_lines(f"被动·{p_key}", p_val, indent="      "))
                if a_val := str(lw.get("activeVal") or "").strip():
                    a_key = str(lw.get("activeName") or "解放").strip()
                    lines.extend(_yaml_block_lines(f"主动·{a_key}", a_val, indent="      "))
                if not lw.get("passiveVal") and not lw.get("activeVal"):
                    eff_lines = _format_effect_lines(lw.get("effects") or lw.get("effect"), indent="        ")
                    if eff_lines:
                        lines.append("      效果: |")
                        lines.extend(eff_lines)
                if l_desc := str(lw.get("desc") or lw.get("description") or "").strip():
                    lines.extend(_yaml_block_lines("描述", l_desc, indent="      "))
        if divinity_name:
            lines.append(f"  神位: {divinity_name}")
        if domain_name:
            lines.append("  神国:")
            lines.append(f"    名称: {domain_name}")
            if domain_desc:
                lines.extend(_yaml_block_lines("描述", domain_desc, indent="    "))

    lines.append("</char_info>")
    return "\n".join(lines)


def build_entry(
    dossier: dict,
    direction: dict,
    installed: InstalledEntry | None,
    *,
    audited: bool = False,
    dossiers_dir: Path | None = None,
    portrait_override: dict | None = None,
) -> dict | None:
    formal = direction.get("formal_markdown") or ""
    has_graph = bool(direction.get("event_graph"))
    has_combat = bool((direction.get("combat_enabled") or direction.get("structured_draft")) and direction.get("structured_draft"))
    if not (formal.strip() or has_graph or has_combat):
        return None

    name = dossier["name"]
    override = portrait_override if portrait_override is not None else resolve_export_portrait_override(
        dossiers_dir, dossier, direction, installed
    )
    external_items = _ordered_external_items(override) if not has_graph else []

    ctx = {**direction, "name": name, "tagline": dossier.get("tagline", "")}
    body = formal if formal.strip() else (synthesize_entry_skeleton(dossier, direction) if has_combat else "")
    binding = direction.get("tavern_binding") or {}
    supplied = direction.get("worldbook_fields") or {}
    literal = bool(direction.get("worldbook_body_literal") or "<%" in body)
    if not literal and (has_graph or has_combat):
        if audited:
            from src.domain.studio_scripts import prepare_export
            export_ctx = ctx
            if has_combat and external_items:
                export_ctx = {
                    **ctx,
                    "structured_draft": apply_external_portraits_to_design(
                        {"name": name, **direction["structured_draft"]}, override
                    ),
                }
            _, data, _ = prepare_export(export_ctx, "json")
            generated = next(iter(json.loads(data)["entries"].values()))
        elif has_graph:
            generated = next(iter(build_standalone_event_worldbook(direction["event_graph"])["entries"].values()))
        else:
            design = {"name": name, **direction["structured_draft"],
                      "mainContent": body or synthesize_entry_skeleton(dossier, direction)}
            if external_items:
                design = apply_external_portraits_to_design(design, override)
            generated = next(iter(build_standalone_character_worldbook(design)["entries"].values()))
        body = generated["content"]
        if has_graph and formal:
            body = f"{formal}\n\n{body}"
    else:
        if external_items:
            body = _inject_external_portraits_into_body(body, name, external_items)
        generated = next(iter(build_standalone_character_worldbook({"name": name}, body)["entries"].values()))
    base = binding.get("fields") or (
        _metadata(installed.entry) if installed is not None and not installed.reference_only else None
    )
    entry = {**(base if base is not None else _metadata(generated)), **supplied, "content": body}
    if base is not None:
        entry["uid"] = base["uid"]
    entry["uid"] = _uid(entry["uid"])
    if (
        installed is not None
        and installed.reference_only
        and "uid" not in supplied
        and str(entry["uid"]) == str(installed.entry.get("uid"))
    ):
        entry["uid"] = _uid(entry["uid"] + 1)
    return entry


def compare_entry(dossier: dict, direction: dict, source_dlc: Path | None, *, full: bool = False) -> dict:
    installed, reason = current_entry(dossier, direction, source_dlc)
    draft = build_entry(dossier, direction, installed)
    binding = direction.get("tavern_binding") or {}
    version = dossier_edit_version(direction)
    old = installed.entry if installed else None
    old_body = old["content"] if old is not None else None
    new_body = draft["content"] if draft is not None else ""
    is_ref_baseline = bool(installed and installed.reference_only)
    baseline_label = "官方原件基线" if is_ref_baseline else "酒馆现装"
    fields = []
    if old is not None and draft is not None:
        base = {**old, "uid": _uid(old["uid"])}
        fields = [key for key in sorted(base.keys() | draft.keys())
                  if key != "content" and (not is_ref_baseline or key not in _REFERENCE_INTERNAL_FIELDS)
                  and (key not in base or key not in draft or
                  json.dumps(base[key], sort_keys=True) != json.dumps(draft[key], sort_keys=True))]
    synced = (old is not None and draft is not None and not is_ref_baseline and new_body == old_body and not fields
              and not direction.get("manuscript_needs_review"))
    if is_ref_baseline and old is not None and draft is not None:
        ahead = "基于官方修订 · " if new_body != old_body else "对照官方基线 · "
    else:
        ahead = "超前于酒馆 · " if old is not None and draft is not None else ""
    status = {"state": "synced" if synced else "editing",
              "label": "与酒馆一致" if synced else f"编辑中（{ahead}{version}）",
              "version": version, "sourceRef": installed.ref if installed else binding.get("ref"),
              "sourceFile": installed.filename if installed else None, "canCompare": installed is not None,
              "isReferenceBaseline": is_ref_baseline,
              "baselineLabel": baseline_label,
              "sourceDisabled": bool(old and old.get("disable")),
              "sourceProtected": bool(binding.get("protected") or (installed and installed.protected)),
              "workshopManaged": bool(binding.get("workshop") or (installed and installed.workshop)),
              "collectionEligible": bool(draft is not None and collection_eligible(direction, installed)
                                         and not direction.get("manuscript_needs_review")),
              "reason": "matches" if synced else reason or ("different" if draft is not None else "no_draft")}
    if full:
        lines = difflib.unified_diff((old_body or "").splitlines(keepends=True), new_body.splitlines(keepends=True),
                                    fromfile=baseline_label, tofile=f"编辑中 {version}") if installed else ()
        difference = "".join(line if line.endswith("\n") else line + "\n\\ 末尾没有换行\n" for line in lines)
        status.update(installedContent=old_body, editingContent=new_body, unifiedDiff=difference, changedFields=fields)
    return status


def export_artifact(dist: Path, fmt: str, digest: str) -> Path:
    if fmt not in _EXPORT_NAMES or not re.fullmatch(r"[0-9a-f]{64}", str(digest or "")):
        raise FileNotFoundError("找不到这份世界书导出。")
    return assert_writable_path(dist / "studio-worldbook" / fmt / digest / _EXPORT_NAMES[fmt])


def publish_worldbook(entries: dict, fmt: str, *, dist: Path, port: int) -> dict:
    blob = (json.dumps({"entries": entries}, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    digest = sha256_bytes(blob)
    path = export_artifact(dist, fmt, digest)
    file = filesystem_path(path)
    if not file.is_file() or file.read_bytes() != blob:
        _atomic_write(path, blob)
    query = urlencode({"format": fmt, "version": digest})
    return {"format": fmt, "filename": path.name, "path": str(path), "sha256": digest, "count": len(entries),
            "downloadURL": studio_url(port) + "api/studio/worldbook-export?" + query}


def exportable_entry(
    dossier: dict,
    direction: dict,
    installed: InstalledEntry | None,
    *,
    dossiers_dir: Path | None = None,
    portrait_override: dict | None = None,
) -> dict:
    if direction.get("manuscript_needs_review"):
        raise ValueError("这份文稿还有刚撤回或已修改的设定。请先采用修订后的完整稿。")
    entry = build_entry(
        dossier,
        direction,
        installed,
        audited=True,
        dossiers_dir=dossiers_dir,
        portrait_override=portrait_override,
    )
    if entry is None:
        raise ValueError("这个方向还没有可导出的条目正文。")
    return entry


def collection_entry(entry: dict, identity: str, used: set[int]) -> dict:
    cleaned = next(iter(build_independent_worldbook(entry)["entries"].values()))
    # These prefixes are used by Creative Workshop metadata in each supported wrapper.
    for fields in (cleaned, cleaned.get("extra"), cleaned.get("extensions")):
        if isinstance(fields, dict):
            for key in tuple(fields):
                if key.startswith("cw_") or key == "fate_project_name":
                    del fields[key]
    # Allocate independently of the source UID so the collection has no ownership ties to the old book.
    uid = 1_000_000 + int(sha256_text(identity)[:12], 16)
    while uid in used:
        uid += 1
    used.add(uid)
    return {**cleaned, "uid": uid, "displayIndex": len(used) - 1}


def collection_eligible(direction: dict, installed: InstalledEntry | None) -> bool:
    binding = direction.get("tavern_binding") or {}
    return (binding.get("role") not in _REFERENCE_ONLY and not binding.get("workshop") and
            (installed is None or not installed.workshop))
