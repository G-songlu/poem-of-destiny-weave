"""Rehearse a pinned character draft and adopt only a reviewed voice excerpt."""

from __future__ import annotations

import json
import re
from sys import maxsize

from urllib.parse import urlencode

from src.domain.character.character_panel import _authored_objects, _authored_traits, _gallery, _portrait, primary_chat_identity
from src.domain.character.portrait_overrides import get_target_override
from src.protocol.combat_guardrail import _panel_level, _panel_text, role_tier
from src.domain.dossier.dossier_store import (
    DossierConflict,
    _atomic_write,
    _dossier_write_lock,
    _now_iso,
    active_dossier_version_id,
    dossier_version_labels,
)
from src.domain.dossier.dossier_workflow import exact_text, view_url
from src.domain.dossier.dossier_worldbook import compare_entry, synthesize_entry_skeleton
from src.domain.entry_reader import _MARKUP, reading_view
from src.domain.knowledge_base import inspect_local_reference
from src.core.portrait_cache import portrait_key
from src.domain.character.rehearsal_preset import inspect_preset
from src.domain.character.rehearsal_connection import (CONNECTION_ACTIONS, complete, connection_action, request_envelope, resolve_provider)
from src.domain.character.rehearsal_library import PRESET_ACTIONS, SCENE_ACTIONS, preset_action, scene_action, selected_preset
from src.core.safety import resolve_active_chat, assert_writable_path, entry_name, filesystem_path, get_source_paths, sha256_text
from src.core.scanner import extract_life_tier_and_race, parse_life_tier


_TEXT = {"type": "string"}
_INT = {"type": "integer"}
_BOOL = {"type": "boolean"}
_REF = {name: _TEXT for name in ("dossierId", "branchId", "versionId", "sourceRef", "contentSHA256")}
REHEARSAL_SCHEMA = {
    "action": {
        "type": "string",
        "enum": [
            "context", "preset", "preview", "preview_adoption", "adopt",
            "agent_context", "record_turn", "session_get", "session_save",
            "session_clear", "actor_reference", "scenes_list",
        ],
    },
    **_REF, "scene": _TEXT, "message": _TEXT, "presetText": _TEXT, "orderId": _INT,
    "user": _TEXT, "reply": _TEXT, "pendingUserMessage": _TEXT, "by": _TEXT,
    "turns": {"type": "array", "items": {"type": "object"}},
    "presetEdits": {"type": "array", "items": {"type": "object"}},
    "baseVersionId": _TEXT, "expectedRevision": _INT, "voiceId": _TEXT, "newVoiceLabel": _TEXT,
    "selection": {"type": "object"},
    "previewSHA256": _TEXT, "operationId": _TEXT, "confirmed": _BOOL, "userQuote": _TEXT,
}

CREATE_NEW_VOICE_ID = "create-new"
_READ_ONLY_REASON = "酒馆现装角色只读。选中台词后，可以从当前角色开修订稿，直接收进本地编辑稿。"
_LIFE_TIER_LABELS = {
    1: "第一层级 · 普通",
    2: "第二层级 · 中坚",
    3: "第三层级 · 精英",
    4: "第四层级 · 史诗",
    5: "第五层级 · 传说",
    6: "第六层级 · 神话",
    7: "第七层级 · 神祇",
}
_CN_DIGITS = ("零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十")
_VOICE = re.compile(r"^[ \t]*(?:#{1,6}[ \t]+)?[【\[]?(?P<label>(?:(?:角色)?语料|声部)(?:[一二三四五六七八九十0-9]+(?:[·・、：: \t][^\r\n】\]]{0,52}|[（(][^\r\n】\]]{0,52})?|(?:稿|台词|示例|[·・][^\r\n】\]]{1,52})?))[】\]]?[：:]?[ \t]*\r?$", re.M)
_LOCKED_EXCERPT = re.compile(r"<[%/!]|<\w+[^>]*>|\{\{|\}\}|\$\{|^\s*(?:@@|#{1,6}\s|`{3,}|~{3,}|(?:(?:(?:角色)?语料|声部)[一二三四五六七八九十0-9]|【(?:(?:角色)?语料|声部)))", re.M)
_UNSAFE_VOICE_LABEL = re.compile(r"[\r\n<>`~]|<[%/!]|\{\{|\}\}|\$\{|@@")
_FULL_VOICE_TEXT = re.compile(r"^(?:[“\"「『（(]|[-*]\s*[“\"「『（(])")
_THIRD_VOICE = re.compile(r"(?:(?:角色)?语料|声部)[三3]|他者(?:语料|声部)")
_FIXED_CORE = re.compile(
    r"(?:^|[\s·・_-])(?:战斗|装备|持有|道具|资产|登神|属性|面板|力量与日常生活|首次生成|初次生成|性相关|身体数据|参数|机制|技能)"
    r"|战斗|装备|力量与日常生活|首次生成|初次生成|性相关|身体数据|能力属性|人物面板|登神长阶|参数|机制|技能"
)
_PIN_FIELDS = tuple(_REF)
_SCENE_LIMIT = 1_000
_MESSAGE_LIMIT = 8_000
_REPLY_LIMIT = 24_000
_MAX_TURNS = 20
_VOICE_LABEL_LIMIT = 52
_TURN_SOURCES = ("api", "agent", "manual")
_SESSION_ACTIONS = {"session_get", "session_save", "session_clear"}
_AGENT_GUIDANCE = (
    "请严格按角色设定与当前场景入戏回复这一轮；"
    "回复后立即调用 md_rehearsal(action='record_turn', ...) 把本轮对话回填进试戏房。"
)


def _cn_number(number: int) -> str:
    if 1 <= number <= 10:
        return _CN_DIGITS[number]
    if 11 <= number <= 19:
        return "十" + _CN_DIGITS[number - 10]
    return str(number)


def _default_new_voice_label(existing_targets: list[dict]) -> str:
    return f"角色语料{_cn_number(len(existing_targets) + 1)} · 试戏台词"


def _normalize_new_voice_label(raw_label, existing_targets: list[dict]) -> str:
    if raw_label is None:
        return _default_new_voice_label(existing_targets)
    if not isinstance(raw_label, str):
        raise ValueError("新语料标题须为纯文本。")
    if _UNSAFE_VOICE_LABEL.search(raw_label):
        raise ValueError("新语料标题请使用纯文本，不要包含换行、脚本或标签。")
    cleaned = raw_label.strip().strip("【】[]#：: \t")
    if not cleaned:
        return _default_new_voice_label(existing_targets)
    if not re.match(r"^(?:(?:角色)?语料|声部)", cleaned):
        cleaned = f"角色语料{_cn_number(len(existing_targets) + 1)} · {cleaned}"
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > _VOICE_LABEL_LIMIT:
        raise ValueError(f"新语料标题请控制在 {_VOICE_LABEL_LIMIT} 字以内。")
    if not _VOICE.match(f"【{cleaned}】"):
        raise ValueError("新语料标题格式无效，请使用如「角色语料一 · 对话示例」的简洁标题。")
    return cleaned


def _clip_hint(text: str | None, limit: int) -> str | None:
    if not isinstance(text, str):
        return None
    compact = re.sub(r"\s+", " ", text).strip()
    if not compact:
        return None
    return compact if len(compact) <= limit else compact[:limit - 1].rstrip() + "…"


def _tier_from_level(level) -> int | None:
    if isinstance(level, (int, float)) and not isinstance(level, bool) and 1 <= level <= 25:
        return min(7, max(1, (int(level) - 1) // 4 + 1))
    return None


def _portrait_entry(url: str | None, key: str | None, alt: str) -> dict | None:
    if not key and not url:
        return None
    entry = {"url": url, "alt": alt}
    if key:
        entry.update(
            key=key,
            cardUrl=f"/api/studio/portrait?key={key}&variant=card",
            fullUrl=f"/api/studio/portrait?key={key}&variant=full",
        )
    return entry


def _extract_stage_media(service, actor: dict, body: str, metadata: dict) -> tuple[dict | None, list[dict], dict]:
    profile, _, _ = _authored_objects(body)
    try:
        installed_portraits = service.installed_portraits()
        installed_gallery = service.installed_gallery_urls()
    except (OSError, ValueError):
        installed_portraits, installed_gallery = {}, {}
    indexed_urls = set(installed_portraits.values())
    for urls in installed_gallery.values():
        indexed_urls.update(urls)

    alt = f"{actor['name']}立绘"
    ref = actor.get("sourceRef")
    linked_ref = ref
    if not linked_ref and metadata.get("dossier") and metadata.get("direction"):
        try:
            linked_ref = compare_entry(metadata["dossier"], metadata["direction"], service.source_dlc_path).get("sourceRef")
        except (OSError, ValueError):
            linked_ref = None

    def normalize_gallery(raw_profile: dict, fallback_ref: str | None) -> tuple[dict | None, list[dict]]:
        portrait = _portrait(raw_profile, actor["name"])
        gallery = []
        for photo in _gallery(raw_profile):
            sources = []
            for src in photo["sources"]:
                if src["url"] in indexed_urls:
                    sources.append({
                        "url": src["url"],
                        "key": src["key"],
                        "cardUrl": f"/api/studio/portrait?key={src['key']}&variant=card",
                        "fullUrl": f"/api/studio/portrait?key={src['key']}&variant=full",
                    })
            if sources:
                gallery.append({"title": photo.get("title"), "sources": sources})
        resolved_portrait = None
        if portrait and portrait.get("url") in indexed_urls:
            resolved_portrait = _portrait_entry(portrait["url"], portrait.get("key") or portrait_key(portrait["url"]), alt)
        if resolved_portrait is None and fallback_ref and (fallback_url := installed_portraits.get(fallback_ref)):
            key = portrait_key(fallback_url)
            resolved_portrait = _portrait_entry(fallback_url, key, alt)
        if resolved_portrait and not gallery and resolved_portrait.get("key"):
            gallery = [{"title": "主立绘", "sources": [{
                "url": resolved_portrait.get("url"),
                "key": resolved_portrait["key"],
                "cardUrl": resolved_portrait["cardUrl"],
                "fullUrl": resolved_portrait["fullUrl"],
            }]}]
        if resolved_portrait and gallery:
            main_url = resolved_portrait.get("url")
            gallery.sort(key=lambda item: (
                item.get("title") != "主立绘",
                not any(src.get("url") == main_url for src in item.get("sources") or []),
            ))
        return resolved_portrait, gallery

    if actor.get("dossierId"):
        try:
            override = get_target_override(service.dossiers.dossiers_dir, f"dossier:{actor['dossierId']}")
        except (OSError, ValueError):
            override = None
        if isinstance(override, dict) and override.get("hasOverride"):
            active = override.get("active")
            override_portrait = _portrait_entry(active.get("url"), active.get("key"), alt) if isinstance(active, dict) else None
            override_gallery = []
            for idx, item in enumerate(override.get("items") or []):
                if not isinstance(item, dict):
                    continue
                entry = _portrait_entry(item.get("url"), item.get("key"), alt)
                if entry:
                    override_gallery.append({
                        "title": item.get("title") or ("主立绘" if idx == 0 else f"备用立绘 {idx + 1}"),
                        "sources": [entry],
                    })
            if override_portrait is None and override_gallery:
                override_portrait = override_gallery[0]["sources"][0]
            if override_portrait is not None or override_gallery:
                if override_portrait and override_gallery:
                    active_key = override_portrait.get("key")
                    active_url = override_portrait.get("url")
                    override_gallery.sort(key=lambda item: (
                        not any(
                            (active_key and src.get("key") == active_key) or (active_url and src.get("url") == active_url)
                            for src in item.get("sources") or []
                        ),
                    ))
                return override_portrait, override_gallery, profile

    portrait, gallery = normalize_gallery(profile, linked_ref)
    if portrait is None and linked_ref and not ref:
        try:
            paths = {"primary_dlc": service.source_dlc_path} if service.source_dlc_path and linked_ref.startswith("primary_dlc:uid:") else None
            linked = inspect_local_reference(linked_ref, limit=maxsize, source_paths=paths)
            linked_profile, _, _ = _authored_objects(linked["content"])
            portrait, gallery = normalize_gallery(linked_profile, linked_ref)
        except (OSError, ValueError, KeyError):
            pass

    return portrait, gallery, profile


def _enrich_actor_context(service, actor: dict, body: str, metadata: dict) -> dict:
    reading = metadata.get("reading") or reading_view(f"[角色]{actor['name']}", body)
    sections = reading.get("sections") or []
    portrait, gallery, profile = _extract_stage_media(service, actor, body, metadata)

    trait_name = (profile.get("characterName").strip()
                  if isinstance(profile, dict) and isinstance(profile.get("characterName"), str)
                  and profile.get("characterName").strip()
                  else re.split(r"[（(]", actor["name"], maxsplit=1)[0].strip() or actor["name"])
    traits, _ = _authored_traits(sections, trait_name)
    if not traits and trait_name != actor["name"]:
        traits, _ = _authored_traits(sections, actor["name"])
    panel = _panel_text(body)
    inferred_tier, inferred_level, _, _, inferred_race = extract_life_tier_and_race(body)
    level = _panel_level(panel)
    if level is None and isinstance(traits.get("等级"), (int, float)):
        level = int(traits["等级"])
    if level is None and isinstance(inferred_level, int):
        level = inferred_level

    tier = None
    if metadata.get("direction"):
        tier = role_tier(metadata["direction"])
    if tier is None:
        tier = parse_life_tier(panel.get("lifeTier")) or parse_life_tier(traits.get("生命层级"))
    if tier is None:
        tier = inferred_tier
    if tier is None:
        tier = _tier_from_level(level)

    if tier is None and level is None and actor.get("sourceRef") and not service.source_dlc_path:
        try:
            chat = resolve_active_chat(get_source_paths())
            relations, _, _ = primary_chat_identity(chat)
            short_name = re.split(r"[（(·]", actor["name"], maxsplit=1)[0].strip()
            saved = relations.get(actor["name"]) or relations.get(trait_name) or relations.get(short_name) or {}
            if level is None and isinstance(saved.get("等级"), (int, float)):
                level = int(saved["等级"])
            if tier is None:
                tier = parse_life_tier(saved.get("生命层级")) or _tier_from_level(level)
        except (OSError, ValueError):
            pass

    race = _clip_hint(traits.get("种族") or inferred_race, 48)
    raw_identity = []
    for key in ("身份", "职业", "称号"):
        val = traits.get(key)
        if isinstance(val, str) and val.strip():
            cleaned_val = val.strip()
            if not any(cleaned_val in existing for existing in raw_identity):
                raw_identity = [existing for existing in raw_identity if existing not in cleaned_val]
                raw_identity.append(cleaned_val)
    identity = _clip_hint(" · ".join(raw_identity), 90)

    raw_personality = traits.get("性格")
    if not raw_personality:
        for sec in sections:
            if sec.get("conditional"):
                continue
            if "性格" in (sec.get("heading") or "") and (sec.get("text") or "").strip():
                raw_personality = sec["text"]
                break
    if isinstance(raw_personality, str):
        raw_personality = re.sub(r"(?m)^\s*[-*+]\s+", "", raw_personality)
        raw_personality = re.sub(r"\*\*([^*]+)\*\*", r"\1", raw_personality)
    personality = _clip_hint(raw_personality, 120)

    quote = _clip_hint(profile.get("entranceQuote") if isinstance(profile, dict) else None, 120)
    existing_targets = metadata.get("targets")
    if existing_targets is None:
        existing_targets = _voice_targets(body, literal=True)
    voice_sections = [item["label"] for item in existing_targets]

    return {
        **actor,
        "lifeTier": tier,
        "lifeTierLabel": _LIFE_TIER_LABELS.get(tier),
        "level": level,
        "portrait": portrait,
        "gallery": gallery,
        "profileHints": {
            "race": race,
            "identity": identity,
            "personality": personality,
            "quote": quote,
            "voiceSections": voice_sections,
            "voiceCount": len(voice_sections),
        },
    }


def _digest(value) -> str:
    return sha256_text(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def _voice_targets(body: str, *, literal: bool) -> list[dict]:
    masked = _MARKUP.sub(lambda match: re.sub(r"[^\r\n]", "\x00", match[0]), body)
    targets = []
    for match in _VOICE.finditer(masked):
        line_end = match.end()
        if body[line_end:line_end + 1] == "\r":
            line_end += 1
        offset = line_end + (body[line_end:line_end + 1] == "\n")
        heading = match.group(0).lstrip(" \t")
        indent = match.group(0)[:len(match.group(0)) - len(heading)]
        following = masked[offset:].splitlines()
        if following and following[0].strip() and not following[0].lstrip().startswith(("角色语料", "语料", "声部", "#", "【", "\x00")):
            line = following[0]
            next_indent = line[:len(line) - len(line.lstrip(" \t"))]
            if next_indent.startswith(indent):
                indent = next_indent
        targets.append({"id": f"voice-{len(targets) + 1}", "label": match["label"].rstrip(" \t:："),
                        "offset": offset, "indent": indent, "atEnd": offset == line_end})
    if not targets and not literal and body.strip() and all(_FULL_VOICE_TEXT.match(line.strip())
                                                             for line in body.splitlines() if line.strip()):
        targets.append({"id": "voice-draft", "label": "独立语料稿", "offset": len(body), "indent": "", "atEnd": True})
    return targets


def _source(service, ref: str, content_hash: str | None) -> tuple[dict, str, dict]:
    paths = {"primary_dlc": service.source_dlc_path} if service.source_dlc_path and ref.startswith("primary_dlc:uid:") else None
    original = inspect_local_reference(ref, limit=maxsize, include_reading=True, source_paths=paths)
    if not re.search(r"[\[【]角色(?:档案)?[\]】］]", original["title"]):
        raise ValueError("请选择角色档案或酒馆角色条目进入试戏房。")
    if content_hash is not None and content_hash != original["contentSHA256"]:
        raise DossierConflict("来源角色已经变化，请从人物页重新进入试戏房。")
    body = original["content"]
    actor = {"name": entry_name(original["title"]), "sourceRef": original["ref_id"],
             "contentSHA256": original["contentSHA256"], "version": "酒馆来源原文",
             "voiceTargets": [], "versions": [],
             "isReadOnlySource": True, "readOnlyReason": _READ_ONLY_REASON,
             "canCreateVoiceSection": False, "hasExistingVoiceSections": bool(_voice_targets(body, literal=True))}
    return actor, body, {"reading": original["readingView"], "literal": True}


def _actor(service, args: dict) -> tuple[dict, str, dict]:
    dossier_id, ref, version_id = (args.get(key) for key in ("dossierId", "sourceRef", "versionId"))
    content_hash = args.get("contentSHA256")
    if ref is not None:
        if dossier_id or version_id:
            raise ValueError("试戏来源请选择一份档案版本或一条酒馆角色原文。")
        return _source(service, exact_text(ref, "角色来源", 400), content_hash)
    if not dossier_id:
        raise ValueError("请从角色的人物页进入试戏房。")
    branch_id = args.get("branchId", "main")
    dossier, direction = service.dossiers.load_direction({"dossierId": dossier_id, "branchId": branch_id})
    versions = direction.get("versions") or []
    if not versions:
        raise ValueError("当前方向尚无可选的草稿版本。")
    head_id = active_dossier_version_id(direction) or versions[-1]["version_id"]
    version_id = version_id or head_id
    labels = dossier_version_labels(direction)
    position = next((idx for idx, version in enumerate(versions) if version["version_id"] == version_id), None)
    if position is None:
        raise FileNotFoundError("找不到选定的角色草稿版本。")
    version = direction if version_id == head_id else versions[position]
    fields = version.get("worldbook_fields") or (version.get("tavern_binding") or {}).get("fields") or {}
    if version.get("event_graph") or re.search(r"\[事件[\]］]", fields.get("comment") or ""):
        raise ValueError("试戏房从角色稿读取人设和语料。")
    body = version.get("formal_markdown") or ""
    draft = version.get("structured_draft") if isinstance(version.get("structured_draft"), dict) else {}
    tagline = str(dossier.get("tagline") or "").strip()
    actor_hash = sha256_text(body)
    if content_hash is not None and content_hash != actor_hash:
        raise DossierConflict("角色稿内容已经变化，请重新读取这版。")
    if not body.strip() and not draft and not tagline:
        raise ValueError("选定版本暂时没有正文或设定内容。")
    literal = bool(version.get("worldbook_body_literal"))
    targets = _voice_targets(body, literal=literal)
    default_new_label = _default_new_voice_label(targets)
    voice_targets = [{"id": target["id"], "label": target["label"]} for target in targets]
    voice_targets.append({"id": CREATE_NEW_VOICE_ID, "label": f"新建角色语料（{default_new_label}）", "kind": "create"})
    actor = {"name": dossier["name"], "dossierId": dossier_id, "branchId": branch_id, "versionId": version_id,
             "version": labels[position], "contentSHA256": actor_hash, "expectedRevision": dossier["revision"],
             "headVersionId": head_id, "direction": direction.get("branch_name") or "主线",
             "voiceTargets": voice_targets,
             "hasExistingVoiceSections": bool(targets),
             "canCreateVoiceSection": True,
             "defaultNewVoiceLabel": default_new_label,
             "isReadOnlySource": False,
             "readOnlyReason": None,
             "versions": [{"id": ver["version_id"], "label": label, "reason": ver.get("reason") or ""}
                          for ver, label in reversed(list(zip(versions, labels)))
                          if ver.get("formal_markdown") or ver.get("structured_draft") or tagline]}
    return actor, body, {"literal": literal, "targets": targets, "structured_draft": draft,
                         "tagline": tagline, "dossier": dossier, "direction": direction}


def _profile(actor: dict, body: str, metadata: dict) -> str:
    read = metadata.get("reading") or reading_view(f"[角色]{actor['name']}", body)
    picked, allowed, limit = [], True, 24_000
    for row in read["sections"]:
        if row.get("conditional"):
            continue
        heading, fragment = row["heading"], row["text"]
        if not row.get("depth"):
            clean_heading = heading.strip("【】[] \t")
            allowed = not (_THIRD_VOICE.search(clean_heading) or _FIXED_CORE.search(clean_heading))
        if not allowed or not fragment.strip():
            continue
        text = (f"【{heading}】\n" if heading else "") + fragment
        if len(text) <= limit:
            picked.append(text)
            limit -= len(text)
    # 若正文尚未覆盖定位/构筑人设字段，从 tagline 与 structured_draft 补足人设与口吻参考
    extras: list[str] = []
    tagline = str(metadata.get("tagline") or "").strip()
    if tagline and tagline not in body:
        extras.append(f"定位简介：{tagline}")
    draft = metadata.get("structured_draft") if isinstance(metadata.get("structured_draft"), dict) else {}
    if draft:
        profile = draft.get("viewerProfile") if isinstance(draft.get("viewerProfile"), dict) else {}
        for label, val in (
            ("种族", draft.get("race") or draft.get("种族")),
            ("身份", draft.get("identity") or draft.get("身份")),
            ("职业", draft.get("career") or draft.get("职业")),
            ("性格", draft.get("personality") or draft.get("性格")),
            ("喜爱", draft.get("like") or draft.get("喜爱")),
            ("外貌", draft.get("app") or draft.get("外貌")),
            ("着装", draft.get("cloth") or draft.get("着装")),
            ("登场原话", draft.get("entranceQuote") or profile.get("entranceQuote")),
            ("背景摘要", draft.get("backgroundInfo") or draft.get("mainContent")),
            ("补充背景", draft.get("foldedContent")),
        ):
            if isinstance(val, list):
                val = "、".join(str(x).strip() for x in val if str(x).strip())
            if isinstance(val, str) and val.strip() and not _MARKUP.search(val) and val.strip() not in body:
                extras.append(f"{label}：{val.strip()}")
    if extras:
        block = "【角色档案设定补充】\n" + "\n".join(extras)
        if len(block) <= limit:
            picked.append(block)
    return "\n\n".join(picked)


def _scene(value) -> str:
    return exact_text(value, "试戏场景", _SCENE_LIMIT)


def _preset(args: dict) -> dict | None:
    text = args.get("presetText")
    if text is None:
        if args.get("presetEdits") or args.get("orderId") is not None:
            raise ValueError("请先导入酒馆预设。")
        return None
    return inspect_preset(text, args.get("orderId"), args.get("presetEdits"))


def _messages(actor: dict, profile: str, args: dict, style: str) -> list[dict]:
    scene = _scene(args.get("scene"))
    role = (f"你正在试演角色「{actor['name']}」。每轮只写该角色当下的反应、台词和动作。"
            "由玩家扮演来人，保留对方下一步的选择。按角色的身份、关系和说话习惯演绎，直接接戏。\n"
            "角色当前能知道的信息以场景、他的亲历、可观察到的事和互动中实际传达的内容为限。"
            "角色稿内的其他视角、示例、内心和作者说明只供演绎参考，不能当作本场已经发生或对方已经知道的事实。"
            "单凭“是熟人”等关系描述不能推定身份、隐情或具体共同经历。按场景决定角色愿意透露多少。\n\n"
            f"【本场景前提】\n{scene}\n\n【角色资料与语料参考】\n{profile or actor['name']}")
    if style:
        role += "\n\n【本场所选文风】\n以下只提供写法，场景事实和角色知识范围以上文为准。\n" + style
    messages = [{"role": "system", "content": role}]
    turns = args.get("turns", [])
    if not isinstance(turns, list) or len(turns) > _MAX_TURNS:
        raise ValueError(f"同场先前回合最多可带入 {_MAX_TURNS} 轮。")
    for turn in turns:
        if not isinstance(turn, dict):
            raise ValueError("请提交玩家来话和角色回复。")
        messages.extend(({"role": "user", "content": exact_text(turn.get("user"), "先前玩家来话", _MESSAGE_LIMIT)},
                         {"role": "assistant", "content": exact_text(turn.get("reply"), "先前角色回复", _REPLY_LIMIT)}))
    messages.append({"role": "user", "content": exact_text(args.get("message"), "本轮玩家来话", _MESSAGE_LIMIT)})
    return messages


def _adopt(service, args: dict, *, origin: str, commit: bool) -> dict:
    dossier_id = exact_text(args.get("dossierId"), "目标本地编辑稿", 200)
    branch_id = args.get("branchId", "main")
    base_id = exact_text(args.get("baseVersionId"), "语料草稿版本", 200)
    revision = args.get("expectedRevision")
    if type(revision) is not int or revision < 0:
        raise ValueError("请先读取目标语料草稿的修订号。")
    target_actor, body, metadata = _actor(service, {"dossierId": dossier_id, "branchId": branch_id, "versionId": base_id})
    if not commit and (revision != target_actor["expectedRevision"] or base_id != target_actor["headVersionId"]):
        raise DossierConflict("采用位置已变化，请更新至当前版本后重新预览。")
    base_body = body
    if not base_body.strip():
        dossier_meta = metadata.get("dossier") or {"name": target_actor["name"]}
        direction_meta = metadata.get("direction") or {}
        if metadata.get("structured_draft"):
            base_body = synthesize_entry_skeleton(dossier_meta, direction_meta)
        else:
            tagline = str(metadata.get("tagline") or "").strip()
            base_body = f"# {target_actor['name']}" + (f"\n> {tagline}" if tagline else "")
    voice_id = args.get("voiceId")
    if voice_id == CREATE_NEW_VOICE_ID:
        if base_body.rfind("<%") > base_body.rfind("%>"):
            raise ValueError("当前草稿末尾存在未闭合的脚本标签，请先闭合后再新建角色语料。")
        new_label = _normalize_new_voice_label(args.get("newVoiceLabel"), metadata["targets"])
        target = {"id": CREATE_NEW_VOICE_ID, "label": new_label, "offset": len(base_body),
                  "indent": "", "atEnd": True, "isNewSection": True}
    else:
        target = next((item for item in metadata["targets"] if item["id"] == voice_id), None)
    if target is None:
        raise ValueError("当前草稿中没有选定的语料位置。")
    selection = args.get("selection")
    if not isinstance(selection, dict):
        raise ValueError("请从本轮角色回复中选中要采用的台词或动作。")
    scene = _scene(selection.get("scene"))
    reply = exact_text(selection.get("reply"), "本轮角色回复", _REPLY_LIMIT)
    start, end = selection.get("start"), selection.get("end")
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(reply):
        raise ValueError("请选择回复里实际存在的一段连续文字。")
    chosen = exact_text(reply[start:end], "选中的台词或动作", 8_000)
    if _LOCKED_EXCERPT.search(chosen):
        raise ValueError("选段包含脚本或结构标签。请另选纯台词或动作。")
    pin = {key: selection[key] for key in _PIN_FIELDS if key in selection}
    if not pin.get("sourceRef"):
        if pin.get("dossierId", dossier_id) != dossier_id or pin.get("branchId", branch_id) != branch_id:
            raise ValueError("请把试演选段写回同一角色方向。")
        pin.update(dossierId=dossier_id, branchId=branch_id)
        exact_text(pin.get("versionId"), "试演时的角色版本", 200)
    elif not commit:
        original, _, _ = _actor(service, pin)
        if original["name"] != target_actor["name"]:
            raise ValueError("当前角色来源与目标档案不一致。")
    if not re.fullmatch(r"[a-f0-9]{64}", str(pin.get("contentSHA256"))):
        raise ValueError("请带上生成该回复时的角色正文校验值。")
    if not commit and not pin.get("sourceRef"):
        _actor(service, pin)
    offset = target["offset"]
    line = "\r\n" if "\r\n" in base_body else "\n"
    if target.get("isNewSection"):
        excerpt = line.join(chosen.splitlines())
        if not base_body.strip():
            prefix = ""
        elif base_body.endswith(line * 2):
            prefix = ""
        elif base_body.endswith(line):
            prefix = line
        else:
            prefix = line * 2
        trailing = line if base_body.endswith(("\n", "\r\n")) else ""
        insertion = f"{prefix}【{target['label']}】{line}{excerpt}{trailing}"
        updated = base_body + insertion
    else:
        excerpt = line.join(target["indent"] + part if part else part for part in chosen.splitlines())
        separator = line * 2 if target["id"] == "voice-draft" else line
        insertion = separator + excerpt if target["atEnd"] else excerpt + separator
        updated = base_body[:offset] + insertion + base_body[offset:]
    basis = {"dossierId": dossier_id, "branchId": branch_id, "baseVersionId": base_id,
             "expectedRevision": revision, "voiceId": target["id"],
             **({"newVoiceLabel": target["label"]} if target.get("isNewSection") else {}),
             "selection": {**pin, "scene": scene,
             "replySHA256": sha256_text(reply), "start": start, "end": end}, "contentSHA256": sha256_text(updated)}
    preview = {"previewSHA256": _digest(basis),
               "target": {"label": target["label"], "name": target_actor["name"],
                          "version": target_actor["version"], "direction": target_actor["direction"],
                          **({"isNewSection": True, "voiceId": CREATE_NEW_VOICE_ID} if target.get("isNewSection") else {})},
               "selection": chosen,
               "before": base_body[max(0, offset - 250):offset], "insertion": insertion, "after": base_body[offset:offset + 250],
               "scene": scene, "source": pin, "newContentSHA256": basis["contentSHA256"]}
    if not commit:
        return preview
    if args.get("confirmed") is not True or args.get("previewSHA256") != preview["previewSHA256"]:
        raise DossierConflict("请预览同一选段的实际落点并明确采用。")
    quote = exact_text(args.get("userQuote"), "玩家明确采用的原话", 3_000) if origin == "chat" else "网页选择"
    source_version = pin.get("versionId") or pin.get("sourceRef")
    prefix_reason = "试戏新建语料" if target.get("isNewSection") else "试戏采用"
    reason = f"{prefix_reason} · {target['label']} · 来源 {source_version} · 场景「{scene}」"
    change = {"reason": reason, "userQuote": quote, **(
        {"entry": {"content": updated}} if metadata["literal"] else {"content": updated})}
    return service.dossiers.change({"action": "revise", "dossierId": dossier_id, "branchId": branch_id,
                                   "expectedRevision": revision, "operationId": args.get("operationId"),
                                   "data": change}, origin=origin)


def _actor_session_key(actor: dict) -> str:
    if actor.get("sourceRef"):
        basis = f"source:{actor['sourceRef']}"
    else:
        basis = f"dossier:{actor.get('dossierId') or ''}:{actor.get('branchId') or 'main'}"
    return sha256_text(basis)[:24]


def _sessions_root(service):
    return service.dossiers.dossiers_dir.parent / "rehearsal" / "sessions"


def _empty_session(actor_key: str) -> dict:
    return {
        "actorKey": actor_key,
        "scene": "",
        "pendingUserMessage": "",
        "turns": [],
        "updatedAt": None,
    }


def _normalize_turn_source(value, *, default: str | None = None) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if not isinstance(value, str) or value not in _TURN_SOURCES:
        raise ValueError("回合来源须为 api、agent 或 manual。")
    return value


def _normalize_session_turns(raw_turns) -> list[dict]:
    if raw_turns is None:
        return []
    if not isinstance(raw_turns, list):
        raise ValueError("试戏对话记录须为列表。")
    normalized = []
    for item in raw_turns:
        if not isinstance(item, dict):
            raise ValueError("请提交玩家来话和角色回复。")
        entry = {
            "user": exact_text(item.get("user"), "先前玩家来话", _MESSAGE_LIMIT).replace("\r\n", "\n").replace("\r", "\n"),
            "reply": exact_text(item.get("reply"), "先前角色回复", _REPLY_LIMIT).replace("\r\n", "\n").replace("\r", "\n"),
        }
        by = _normalize_turn_source(item.get("by"))
        if by is not None:
            entry["by"] = by
        created_at = item.get("createdAt")
        if isinstance(created_at, str) and 1 <= len(created_at.strip()) <= 64:
            entry["createdAt"] = created_at.strip()
        normalized.append(entry)
    return normalized[-_MAX_TURNS:]


def _load_session(service, actor: dict) -> dict:
    actor_key = _actor_session_key(actor)
    path = assert_writable_path(_sessions_root(service) / f"{actor_key}.json")
    try:
        with filesystem_path(path).open(encoding="utf-8") as stream:
            raw = json.load(stream)
    except (FileNotFoundError, OSError, ValueError):
        return _empty_session(actor_key)
    if not isinstance(raw, dict):
        return _empty_session(actor_key)
    scene = raw.get("scene") if isinstance(raw.get("scene"), str) else ""
    pending = raw.get("pendingUserMessage") if isinstance(raw.get("pendingUserMessage"), str) else ""
    try:
        turns = _normalize_session_turns(raw.get("turns"))
    except ValueError:
        turns = []
    updated_at = raw.get("updatedAt") if isinstance(raw.get("updatedAt"), str) else None
    return {
        "actorKey": actor_key,
        "scene": scene[:_SCENE_LIMIT],
        "pendingUserMessage": pending[:_MESSAGE_LIMIT],
        "turns": turns,
        "updatedAt": updated_at,
    }


def _write_session(service, actor_key: str, session: dict) -> dict:
    path = assert_writable_path(_sessions_root(service) / f"{actor_key}.json")
    _atomic_write(path, (json.dumps(session, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return session


def _rehearsal_view_url(service, actor: dict, scene: str | None = None) -> str:
    route = {"view": "rehearsal"}
    if actor.get("sourceRef"):
        route.update(sourceRef=actor["sourceRef"], contentSHA256=actor["contentSHA256"])
    else:
        route.update(branch=actor["branchId"], version=actor["versionId"])
    if scene:
        route["scene"] = scene
    return view_url(actor.get("dossierId"), port=service.port, **route)


def _active_style(service) -> tuple[str, str]:
    try:
        current = preset_action(service, {"action": "preset_selection"})
    except (OSError, ValueError, KeyError, TypeError):
        return "", ""
    selection = current.get("selection")
    preset = current.get("preset")
    if not isinstance(selection, dict) or not isinstance(preset, dict):
        return "", ""
    style_name = selection.get("name") if isinstance(selection.get("name"), str) else ""
    style_text = preset.get("finalText") if isinstance(preset.get("finalText"), str) else ""
    return style_name, style_text


def _optional_text(value, label: str, limit: int) -> str:
    if value is None:
        return ""
    if isinstance(value, str) and not value.strip():
        return ""
    return exact_text(value, label, limit).replace("\r\n", "\n").replace("\r", "\n")


def rehearsal(service, args: dict, *, origin: str = "chat") -> dict:
    action = args.get("action", "context")
    if action in CONNECTION_ACTIONS | PRESET_ACTIONS:
        if origin != "web":
            raise ValueError("连接和预设选择请在本机试戏房操作。")
        return connection_action(service, args) if action in CONNECTION_ACTIONS else preset_action(service, args)
    if action in SCENE_ACTIONS:
        if action != "scenes_list" and origin != "web":
            raise ValueError("试戏情境的新增、修改、删除和恢复请在本机试戏房操作。")
        return scene_action(service, args)
    if action == "preset":
        if args.get("presetText") is not None:
            return inspect_preset(args["presetText"], args.get("orderId"), args.get("presetEdits"))
        current = preset_action(service, {"action": "preset_selection"})
        selection = current.get("selection")
        preset_data = current.get("preset")
        if not isinstance(preset_data, dict):
            from src.domain.character.rehearsal_library import _library, _text
            paths, default_id, _ = _library(service)
            if default_id and default_id in paths:
                name, source_label, _ = paths[default_id]
                raw_text = _text(paths, default_id)
                preset_data = inspect_preset(raw_text, args.get("orderId"), args.get("presetEdits"))
                selection = {
                    "id": default_id,
                    "name": name,
                    "source": source_label,
                    "contentSHA256": sha256_text(raw_text),
                    "orderId": preset_data.get("orderId"),
                    "presetEdits": args.get("presetEdits") or [],
                }
        elif (args.get("orderId") is not None or args.get("presetEdits")) and isinstance(selection, dict) and selection.get("id"):
            from src.domain.character.rehearsal_library import _library, _text
            paths, _, _ = _library(service)
            raw_text = _text(paths, selection["id"])
            preset_data = inspect_preset(
                raw_text,
                args.get("orderId") if args.get("orderId") is not None else selection.get("orderId"),
                args.get("presetEdits") if args.get("presetEdits") is not None else selection.get("presetEdits"),
            )
        if not isinstance(preset_data, dict):
            raise ValueError("当前未检测到可用的酒馆激活预设；可传入 presetText 清洗指定预设，或先在试戏房导入酒馆预设。")
        return {
            **preset_data,
            "name": selection.get("name") if isinstance(selection, dict) else "",
            "source": selection.get("source") if isinstance(selection, dict) else "酒馆当前预设",
            "selection": selection,
        }
    if action in {"preview_adoption", "adopt"}:
        return _adopt(service, args, origin=origin, commit=action == "adopt")
    allowed = {"context", "preview", "generate", "agent_context", "record_turn", "actor_reference", *_SESSION_ACTIONS}
    if action not in allowed or action == "generate" and origin != "web":
        raise ValueError("请选择试戏房操作。API 连接请在本机试戏房填写。")
    actor, body, metadata = _actor(service, args)
    if action == "context":
        enriched = _enrich_actor_context(service, actor, body, metadata)
        scene = _scene(args["scene"]) if args.get("scene") is not None else None
        return {"actor": enriched, "viewURL": _rehearsal_view_url(service, enriched, scene)}
    if action == "actor_reference":
        reading = metadata.get("reading") or reading_view(f"[角色]{actor['name']}", body)
        targets = metadata.get("targets")
        if targets is None:
            targets = _voice_targets(body, literal=bool(metadata.get("literal", True)))
        return {
            "actor": {
                "name": actor["name"],
                "version": actor.get("version"),
                "direction": actor.get("direction"),
                "sourceRef": actor.get("sourceRef"),
                "dossierId": actor.get("dossierId"),
                "branchId": actor.get("branchId"),
                "isReadOnlySource": bool(actor.get("isReadOnlySource")),
            },
            "readingView": reading,
            "rawContent": body,
            "voiceLabels": [target["label"] for target in targets],
        }
    if action == "session_get":
        return {"actor": actor, "session": _load_session(service, actor)}
    if action == "session_save":
        with _dossier_write_lock(_sessions_root(service)):
            session = _load_session(service, actor)
            if "scene" in args:
                session["scene"] = _optional_text(args.get("scene"), "试戏场景", _SCENE_LIMIT)
            if "pendingUserMessage" in args:
                session["pendingUserMessage"] = _optional_text(
                    args.get("pendingUserMessage"), "待回复的玩家来话", _MESSAGE_LIMIT
                )
            if "turns" in args:
                session["turns"] = _normalize_session_turns(args.get("turns"))
            session["updatedAt"] = _now_iso()
            saved = _write_session(service, session["actorKey"], session)
        return {"actor": actor, "session": saved}
    if action == "session_clear":
        with _dossier_write_lock(_sessions_root(service)):
            session = _load_session(service, actor)
            session["turns"] = []
            session["pendingUserMessage"] = ""
            session["updatedAt"] = _now_iso()
            saved = _write_session(service, session["actorKey"], session)
        return {"actor": actor, "session": saved}
    if action == "agent_context":
        enriched = _enrich_actor_context(service, actor, body, metadata)
        profile_text = _profile(actor, body, metadata)
        style_name, style_text = _active_style(service)
        session = _load_session(service, actor)
        if "scene" in args and args["scene"] is not None:
            scene = _optional_text(args["scene"], "试戏场景", _SCENE_LIMIT)
        else:
            scene = session["scene"]
        raw_message = args.get("message") if "message" in args and args["message"] is not None else args.get("pendingUserMessage")
        if raw_message is not None:
            pending_message = _optional_text(raw_message, "本轮玩家来话", _MESSAGE_LIMIT)
        else:
            pending_message = session["pendingUserMessage"]
        if "turns" in args and args["turns"] is not None:
            turns = _normalize_session_turns(args["turns"])
        else:
            turns = list(session["turns"])
        return {
            "actor": enriched,
            "profileText": profile_text,
            "styleName": style_name,
            "styleText": style_text,
            "scene": scene,
            "pendingUserMessage": pending_message,
            "turns": turns,
            "session": session,
            "guidance": _AGENT_GUIDANCE,
            "viewURL": _rehearsal_view_url(service, enriched, scene or None),
        }
    if action == "record_turn":
        with _dossier_write_lock(_sessions_root(service)):
            session = _load_session(service, actor)
            raw_user = args.get("user") if args.get("user") is not None else args.get("message")
            if raw_user is None or (isinstance(raw_user, str) and not raw_user.strip()):
                raw_user = session.get("pendingUserMessage")
            user_msg = exact_text(raw_user, "本轮玩家来话", _MESSAGE_LIMIT).replace("\r\n", "\n").replace("\r", "\n")
            reply_text = exact_text(args.get("reply"), "本轮角色回复", _REPLY_LIMIT).replace("\r\n", "\n").replace("\r", "\n")
            if args.get("scene") is not None and (not isinstance(args.get("scene"), str) or args["scene"].strip()):
                session["scene"] = _scene(args["scene"])
            by = _normalize_turn_source(args.get("by"), default="agent" if origin == "chat" else "api")
            now = _now_iso()
            new_turn = {"user": user_msg, "reply": reply_text, "by": by, "createdAt": now}
            session["turns"] = (session["turns"] + [new_turn])[-_MAX_TURNS:]
            session["pendingUserMessage"] = ""
            session["updatedAt"] = now
            saved = _write_session(service, session["actorKey"], session)
        return {
            "actor": actor,
            "turn": new_turn,
            "turns": saved["turns"],
            "session": saved,
            "viewURL": _rehearsal_view_url(service, actor, saved["scene"] or None),
        }
    selection = args.get("presetSelection") if origin == "web" else None
    preset = selected_preset(service, selection) if selection is not None else _preset(args)
    messages = _messages(actor, _profile(actor, body, metadata), args, preset["finalText"] if preset else "")
    if action == "preview" and (origin != "web" or not (args.get("connectionId") or args.get("provider"))):
        return {"actor": actor, "messages": messages, "presetCount": preset["includedCount"] if preset else 0}
    provider = resolve_provider(service, args, with_secret=action != "preview")
    payload = request_envelope(provider, messages)
    if action == "preview":
        return {"actor": actor, "messages": payload["messages"], "presetCount": preset["includedCount"] if preset else 0,
                "request": {"endpoint": provider["endpoint"], "compatibility": provider["compatibility"], **payload}}
    return {"actor": actor, "reply": complete(provider, payload)}
