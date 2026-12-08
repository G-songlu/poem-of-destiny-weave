"""现装与编辑中角色的候选目录、静态提取与同行因果说明。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.domain.character.character_panel import read_character_panel, _authored_objects
from src.protocol.combat_guardrail import revision_board, role_tier, _panel_level, _panel_text
from src.domain.dossier.dossier_store import iter_dossiers
from src.domain.dossier.dossier_workflow import _catalog_kind
from src.domain.entry_reader import reading_view
from src.domain.knowledge_base import (
    SOURCE_LABELS,
    worldbook_entry,
    _normalized_character_name,
    _worldbook_rows,
)
from src.protocol.rules_baseline import load_rules_baseline
from src.core.safety import entry_name, filesystem_path, get_source_paths, load_config
from src.core.scanner import extract_life_tier_and_race

from .catalog import _ROLE_COMMENT_RE, _SEPARATOR_COMMENT_RE
from .custom_start import (
    normalize_rarity_code,
    TIER_DEFAULT_PARTNER_COST,
    TIER_TO_LIFE_LEVEL,
    _ATK_TAG_SCAN_RE,
    _convert_effects_to_dict,
    _DEF_TAG_SCAN_RE,
    _default_attributes_for_tier,
    _POWER_TAG_SCAN_RE,
    _split_list_field,
)
from .normalization import level_to_life_tier, VALID_VISIBILITIES


# ==================== 同行伙伴候选与静态导入 ====================


def _extract_quick_meta_from_text(content: str) -> tuple[str, int | None, str]:
    """轻量静态正则提取种族、等级和一句话摘要（不触发 Node 解析，确保列表毫秒级响应）。"""
    _, scan_level, _, _, race = extract_life_tier_and_race(content)
    level = scan_level or _panel_level(_panel_text(content))
    if level is None:
        if m := re.search(r"Lv\.?\s*(\d{1,2})\b", content, re.I):
            lv = int(m.group(1))
            if 1 <= lv <= 25:
                level = lv
    if not race:
        if m := re.search(r'"race"\s*:\s*"([^"\n]{1,40})"', content):
            race = m.group(1).strip()
        elif m := re.search(r"种族\s*[:：]\s*([^\n，,；;]{1,30})", content):
            race = m.group(1).strip()
    summary = ""
    if m := re.search(r'"entranceQuote"\s*:\s*"([^"\n]{1,120})"', content):
        summary = m.group(1).strip()
    elif m := re.search(r"(?:出身|职业定位|定位简介|简介)\s*[:：]\s*([^\n]{4,120})", content):
        summary = m.group(1).strip()
    return race or "", level, summary


def _build_entry_quick_index(service: Any) -> dict[str, tuple[list[str], str]]:
    """快速只读缓存各世界书条目 keys 与原文片段，供候选列表补充 metadata。"""
    index: dict[str, tuple[list[str], str]] = {}
    try:
        config, books = service.character_books()
    except (OSError, ValueError, KeyError):
        return index
    for role, path, use_file in books:
        try:
            rows = _worldbook_rows(path)
        except (OSError, ValueError):
            continue
        prefix = f"{role}:file:{path.name}" if use_file else role
        for idx, item in enumerate(rows):
            if not isinstance(item, dict):
                continue
            uid = item.get("uid", idx)
            keys = [
                str(k).strip()
                for field in ("key", "keysecondary")
                for k in (item.get(field) or [])
                if str(k).strip()
            ]
            index[f"{prefix}:uid:{uid}"] = (keys, str(item.get("content") or ""))
    return index


def list_partner_candidates(service: Any, *, query: str = "") -> list[dict[str, Any]]:
    """整合酒馆现装角色、自建角色档案与官方世界书角色作为同行伙伴候选清单（原创优先）。"""
    candidates: list[dict[str, Any]] = []
    seen_refs: set[str] = set()
    seen_names: set[str] = set()

    quick_index = _build_entry_quick_index(service)

    # 1. 酒馆现装角色（DLC 与角色档案）
    try:
        tavern_rows = service.tavern_characters(include_build=True).get("characters") or []
    except (OSError, ValueError, KeyError):
        tavern_rows = []

    for row in tavern_rows:
        ref = str(row.get("sourceRef") or "")
        if not ref or ref in seen_refs:
            continue
        seen_refs.add(ref)
        name = str(row.get("name") or "").strip()
        if name:
            seen_names.add(_normalized_character_name(name))
        keys, content = quick_index.get(ref, ([], ""))
        race, level, summary = _extract_quick_meta_from_text(content) if content else ("", None, "")
        level = level or row.get("panelLevel")
        tier = row.get("lifeTier") or (level_to_life_tier(level) if level else None)
        ownership = str(row.get("ownership") or "dlc")
        candidates.append(
            {
                "sourceRef": ref,
                "name": name,
                "lifeTier": tier,
                "level": level,
                "race": race,
                "portraitKey": row.get("portraitKey") or "",
                "portraitUrl": row.get("portraitUrl") or "",
                "sourceLabel": str(row.get("sourceLabel") or "已安装 DLC"),
                "ownership": ownership,
                "isOriginal": ownership == "original",
                "keys": list(dict.fromkeys(keys))[:12],
                "summary": summary or (str(row.get("sourceName") or "")),
            }
        )

    # 2. 创作台自建角色档案（dossiers_dir）
    dossiers_dir = getattr(getattr(service, "dossiers", None), "dossiers_dir", None)
    if dossiers_dir is not None and filesystem_path(dossiers_dir).exists():
        for dossier in iter_dossiers(dossiers_dir=dossiers_dir):
            for branch_id, direction in [("main", dossier), *(dossier.get("branches") or {}).items()]:
                if _catalog_kind(direction) != "character":
                    continue
                ref = f"dossier:{dossier['dossier_id']}:{branch_id}"
                if ref in seen_refs:
                    continue
                seen_refs.add(ref)
                base_name = str(dossier.get("name") or "未命名角色").strip()
                branch_name = str(direction.get("branch_name") or "").strip()
                display_name = base_name if branch_id == "main" or not branch_name else f"{base_name}（{branch_name}）"
                content = str(direction.get("formal_markdown") or "")
                draft = direction.get("structured_draft") if isinstance(direction.get("structured_draft"), dict) else {}
                race, level, summary = _extract_quick_meta_from_text(content)
                if not race:
                    race = str(draft.get("race") or draft.get("种族") or "")
                tier = role_tier(draft) or role_tier(direction) or (level_to_life_tier(level) if level else None)
                wb_fields = direction.get("worldbook_fields") if isinstance(direction.get("worldbook_fields"), dict) else {}
                keys = [str(k).strip() for k in (wb_fields.get("key") or [base_name]) if str(k).strip()]
                candidates.append(
                    {
                        "sourceRef": ref,
                        "name": display_name,
                        "lifeTier": tier,
                        "level": level,
                        "race": race,
                        "portraitKey": "",
                        "portraitUrl": "",
                        "sourceLabel": "自建角色档案",
                        "ownership": "local_dossier",
                        "isOriginal": True,
                        "keys": list(dict.fromkeys(keys))[:12],
                        "summary": str(dossier.get("tagline") or summary)[:120],
                    }
                )

    # 3. 补充官方世界书 [角色]（若未在前面出现）
    if getattr(service, "source_dlc_path", None) is None:
        try:
            official_path = get_source_paths(load_config()).get("official_worldbook")
        except (OSError, ValueError, KeyError):
            official_path = None
        if official_path and filesystem_path(official_path).is_file():
            try:
                rows = _worldbook_rows(official_path)
            except (OSError, ValueError):
                rows = []
            for idx, item in enumerate(rows):
                if not isinstance(item, dict) or item.get("disable"):
                    continue
                comment = str(item.get("comment") or "").strip()
                if not _ROLE_COMMENT_RE.search(comment) or _SEPARATOR_COMMENT_RE.search(comment):
                    continue
                uid = item.get("uid", idx)
                ref = f"official_worldbook:uid:{uid}"
                name = entry_name(comment)
                if not name or ref in seen_refs or _normalized_character_name(name) in seen_names:
                    continue
                seen_refs.add(ref)
                seen_names.add(_normalized_character_name(name))
                keys = [
                    str(k).strip()
                    for field in ("key", "keysecondary")
                    for k in (item.get(field) or [])
                    if str(k).strip()
                ]
                content = str(item.get("content") or "")
                race, level, summary = _extract_quick_meta_from_text(content)
                tier = extract_life_tier_and_race(content)[0] or (level_to_life_tier(level) if level else None)
                candidates.append(
                    {
                        "sourceRef": ref,
                        "name": name,
                        "lifeTier": tier,
                        "level": level,
                        "race": race,
                        "portraitKey": "",
                        "portraitUrl": "",
                        "sourceLabel": "官方世界书",
                        "ownership": "official",
                        "isOriginal": False,
                        "keys": list(dict.fromkeys(keys))[:12],
                        "summary": summary[:120],
                    }
                )

    q = str(query or "").strip().casefold()
    if q:
        filtered = []
        for item in candidates:
            hay = " ".join(
                [
                    item["name"],
                    item["sourceLabel"],
                    item["race"],
                    item["summary"],
                    item["sourceRef"],
                    *item["keys"],
                ]
            ).casefold()
            if q in hay:
                filtered.append(item)
        candidates = filtered

    # 排序：原创优先，同组按姓名排序
    candidates.sort(key=lambda x: (not x["isOriginal"], x["ownership"] != "local_dossier", x["name"].casefold(), x["sourceRef"]))
    return candidates


def _extract_static_json_array(raw_content: str, var_name: str) -> list[Any]:
    """零执行静态提取形如 `const elementsList = [...]` 的纯 JSON 数组字面量。"""
    pattern = re.compile(rf"(?:const|let|var)\s+{re.escape(var_name)}\s*=\s*\[")
    match = pattern.search(raw_content)
    if not match:
        return []
    start = match.end() - 1
    depth = 0
    in_str = False
    escape = False
    end = -1
    for i in range(start, len(raw_content)):
        ch = raw_content[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end <= start:
        return []
    try:
        parsed = json.loads(raw_content[start:end])
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []


def _extract_sections_fields(sections: list[dict[str, Any]]) -> dict[str, Any]:
    """从阅读版 sections 通用提取身份、职业、性格、喜好、外貌、着装与背景摘要。"""
    kv: dict[str, str] = {}
    app_parts: list[str] = []
    cloth_parts: list[str] = []
    like_parts: list[str] = []
    personality_parts: list[str] = []
    bg_parts: list[str] = []

    kv_re = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?([^\s:：*]{1,12})(?:\*\*)?\s*[:：]\s*(.+)$")

    for sec in sections:
        if sec.get("kind") == "story":
            continue
        heading = str(sec.get("heading") or "").strip()
        text = str(sec.get("text") or "").strip()
        if not text:
            continue

        if heading in {"基本信息", "基础信息", "基本资料", "人物信息", "角色信息", "初次生成约束"} or len(text) < 500:
            for line in text.splitlines():
                if m := kv_re.match(line):
                    k, v = m.group(1).strip(), m.group(2).strip()
                    if k in {"种族", "身份", "职业", "职业定位", "等级", "生命层级", "性格", "喜爱", "外貌", "着装", "出身"}:
                        kv.setdefault(k, v)

        if any(tok in heading for tok in ("外貌", "面部", "发色", "瞳色", "体型", "显著特征")):
            app_parts.append(text)
        elif any(tok in heading for tok in ("衣着", "着装", "服装", "装束", "穿戴")):
            cloth_parts.append(text)
        elif any(tok in heading for tok in ("喜好", "喜爱", "偏好")):
            like_parts.append(text)
        elif any(tok in heading for tok in ("性格", "核心特质", "人格", "脾性")):
            personality_parts.append(text)
        elif any(tok in heading for tok in ("背景", "出身", "经历", "履历")):
            bg_parts.append(text)

    def compact(parts: list[str], limit: int) -> str:
        joined = " ".join(" ".join(p.split()) for p in parts if p.strip()).strip()
        if len(joined) > limit:
            return joined[: limit - 1].rstrip("，,；; ") + "…"
        return joined

    return {
        "kv": kv,
        "app": compact(app_parts or ([kv["外貌"]] if "外貌" in kv else []), 360),
        "cloth": compact(cloth_parts or ([kv["着装"]] if "着装" in kv else []), 280),
        "like": compact(like_parts or ([kv["喜爱"]] if "喜爱" in kv else []), 260),
        "personality": compact(personality_parts or ([kv["性格"]] if "性格" in kv else []), 260),
        "backgroundInfo": compact(bg_parts or ([kv["出身"]] if "出身" in kv else []), 520),
    }


def _clean_partner_skill(card: dict[str, Any]) -> dict[str, Any]:
    tags = [str(t).strip() for t in (card.get("tags") or card.get("tag") or card.get("标签") or []) if str(t).strip()]
    power = card.get("power") if card.get("power") is not None else card.get("威力")
    if power is not None and not any(_POWER_TAG_SCAN_RE.search(t) for t in tags):
        tags.append(f"威力: {power}")
    consume = str(card.get("costText") or card.get("consume") or card.get("消耗") or "").strip()
    if consume.startswith("[") and consume.endswith("]"):
        consume = consume[1:-1].strip()
    skill_type = str(card.get("type") or card.get("类型") or ("被动" if consume in {"", "无", "无消耗"} else "主动")).strip()
    out: dict[str, Any] = {
        "name": str(card.get("name") or "").strip(),
        "type": skill_type or "主动",
        "tag": list(dict.fromkeys(tags)),
        "rarity": normalize_rarity_code(card.get("quality") or card.get("rarity") or card.get("品质")),
        "consume": consume,
        "effect": _convert_effects_to_dict(card.get("effects") or card.get("effect") or card.get("效果")),
        "description": str(card.get("description") or card.get("描述") or "").strip(),
    }
    return out


def _clean_partner_equipment(card: dict[str, Any]) -> dict[str, Any]:
    tags = [str(t).strip() for t in (card.get("tags") or card.get("tag") or card.get("标签") or []) if str(t).strip()]
    atk = card.get("attack") if card.get("attack") is not None else card.get("攻击")
    dfn = card.get("defense") if card.get("defense") is not None else card.get("防御")
    if atk is not None and not any(_ATK_TAG_SCAN_RE.search(t) for t in tags):
        tags.append(f"攻击: {atk}")
    if dfn is not None and not any(_DEF_TAG_SCAN_RE.search(t) for t in tags):
        tags.append(f"防御: {dfn}")
    out: dict[str, Any] = {
        "name": str(card.get("name") or "").strip(),
        "type": str(card.get("type") or card.get("类型") or "装备").strip() or "装备",
        "tag": list(dict.fromkeys(tags)),
        "rarity": normalize_rarity_code(card.get("quality") or card.get("rarity") or card.get("品质")),
        "effect": _convert_effects_to_dict(card.get("effects") or card.get("effect") or card.get("效果")),
        "description": str(card.get("description") or card.get("描述") or "").strip(),
    }
    pos = str(card.get("position") or card.get("位置") or card.get("部位") or "").strip()
    if pos:
        out["position"] = pos
    return out


def _build_stairway_from_cards(ascensions: list[dict[str, Any]], elements_fallback: list[dict[str, Any]]) -> dict[str, Any]:
    stairway: dict[str, Any] = {
        "isOpen": False,
        "elements": {},
        "powers": {},
        "laws": {},
        "godlyRank": "",
        "godKingdom": {"name": "", "description": ""},
    }
    for card in ascensions or []:
        if not isinstance(card, dict):
            continue
        name = str(card.get("name") or "").strip()
        if not name:
            continue
        kind = str(card.get("kind") or card.get("type") or "").strip()
        desc = str(card.get("description") or card.get("desc") or "").strip()
        effects = _convert_effects_to_dict(card.get("effects") or card.get("effect") or card.get("效果"))
        if kind in {"element", "要素"}:
            stairway["elements"][name] = {
                "类型": "被动",
                "效果": effects or ({"被动效果": desc} if desc else {}),
                "描述": desc,
            }
        elif kind in {"power", "权能"}:
            stairway["powers"][name] = {
                "类型": "主动",
                "效果": effects or ({"主动效果": desc} if desc else {}),
                "描述": desc,
            }
        elif kind in {"law", "法则"}:
            stairway["laws"][name] = {
                "效果": effects or ({"法则效果": desc} if desc else {}),
                "描述": desc,
            }
        elif kind in {"divinity", "神位"}:
            stairway["godlyRank"] = name
        elif kind in {"domain", "神国"}:
            stairway["godKingdom"] = {"name": name, "description": desc}

    if not stairway["elements"] and elements_fallback:
        for item in elements_fallback:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            passive = str(item.get("passive") or item.get("effect") or "").strip()
            desc = str(item.get("desc") or item.get("description") or "").strip()
            stairway["elements"][name] = {
                "类型": "被动",
                "效果": {name: passive} if passive else {},
                "描述": desc,
            }

    stairway["isOpen"] = bool(
        stairway["elements"]
        or stairway["powers"]
        or stairway["laws"]
        or stairway["godlyRank"]
        or stairway["godKingdom"].get("name")
    )
    return stairway


def build_partner_from_source(
    service: Any,
    source_ref: str,
    *,
    opening_relation: str = "",
    visibility: str = "public",
    is_contract: bool = False,
    affinity: int | None = None,
    cost: int | None = None,
) -> dict[str, Any]:
    """静态解析真实酒馆世界书/DLC角色或自建角色档案，映射为官方 custom_start v1.2.2 partners[] 对象与建议因果项。"""
    ref = str(source_ref or "").strip()
    if not ref:
        raise ValueError("请提供有效的同行伙伴来源标识 source_ref。")
    vis = visibility if visibility in VALID_VISIBILITIES else "public"

    missing_fields: list[str] = []
    source_dossier_id = ""
    source_label = ""
    portrait_key_val = ""
    portrait_url_val = ""
    worldbook_keys: list[str] = []

    raw_content = ""
    name = ""
    race = ""
    identities: list[str] = []
    careers: list[str] = []
    personality = ""
    like_text = ""
    app_text = ""
    cloth_text = ""
    comment_text = ""
    bg_info = ""
    tier: int | None = None
    level: int | None = None
    attrs_raw: dict[str, Any] = {}
    skills_raw: list[dict[str, Any]] = []
    equip_raw: list[dict[str, Any]] = []
    ascensions_raw: list[dict[str, Any]] = []
    elements_fallback: list[dict[str, Any]] = []

    if ref.startswith("dossier:"):
        parts = ref.split(":")
        if len(parts) < 2:
            raise ValueError(f"无效的自建档案引用: {ref}")
        did = parts[1]
        branch_id = parts[2] if len(parts) >= 3 and parts[2] else "main"
        dossier, direction = service.dossiers.load_direction({"dossierId": did, "branchId": branch_id})
        source_dossier_id = did
        source_label = f"自建角色档案 · {direction.get('branch_name') or '主线'}"
        name = str(dossier.get("name") or "未命名角色").strip()
        raw_content = str(direction.get("formal_markdown") or "")
        draft = direction.get("structured_draft") if isinstance(direction.get("structured_draft"), dict) else {}
        wb_fields = direction.get("worldbook_fields") if isinstance(direction.get("worldbook_fields"), dict) else {}
        worldbook_keys = [str(k).strip() for k in (wb_fields.get("key") or [name]) if str(k).strip()]

        baseline = service.dossiers.protocol_baseline()
        board, _ = revision_board(name, source_label, raw_content, baseline, {**direction, "name": name}, draft)
        plan = (board.get("plans") or [{}])[0]
        tier = board.get("lifeTier") or role_tier(draft) or role_tier(direction)
        level = plan.get("level") or _panel_level(_panel_text(raw_content))
        attrs_raw = plan.get("attributes") or draft.get("attributes") or {}
        skills_raw = list(plan.get("skills") or [])
        equip_raw = list(plan.get("equipment") or [])
        ascensions_raw = list(plan.get("ascensions") or [])
        elements_fallback = _extract_static_json_array(raw_content, "elementsList")

        sec_info = _extract_sections_fields(reading_view(f"[角色]{name}", raw_content).get("sections") or []) if raw_content.strip() else {
            "kv": {}, "app": "", "cloth": "", "like": "", "personality": "", "backgroundInfo": "",
        }
        sec_kv = sec_info["kv"]
        _, _, _, _, race_scan = extract_life_tier_and_race(raw_content)
        race = str(draft.get("race") or draft.get("种族") or sec_kv.get("种族") or race_scan or "").strip()
        identities = _split_list_field(draft.get("identity") or draft.get("身份") or sec_kv.get("身份"))
        careers = _split_list_field(draft.get("career") or draft.get("职业") or sec_kv.get("职业") or sec_kv.get("职业定位"))
        personality = str(draft.get("personality") or draft.get("性格") or sec_info["personality"] or "").strip()
        like_text = str(draft.get("like") or draft.get("喜爱") or sec_info["like"] or "").strip()
        app_text = str(draft.get("app") or draft.get("外貌") or sec_info["app"] or "").strip()
        cloth_text = str(draft.get("cloth") or draft.get("着装") or sec_info["cloth"] or "").strip()
        comment_text = str(draft.get("entranceQuote") or dossier.get("tagline") or "").strip()
        bg_info = str(draft.get("backgroundInfo") or sec_info["backgroundInfo"] or dossier.get("tagline") or "").strip()
        if not bg_info and raw_content.strip():
            plain = re.sub(r"<%[\s\S]*?%>", " ", raw_content)
            plain = re.sub(r"<[^>]+>", " ", plain)
            plain = " ".join(plain.split()).strip()
            bg_info = plain[:500]
    else:
        source_paths = (
            {"primary_dlc": service.source_dlc_path}
            if getattr(service, "source_dlc_path", None) and ref.startswith("primary_dlc:uid:")
            else None
        )
        role, filename, _, entry = worldbook_entry(ref, source_paths=source_paths)
        source_label = f"{SOURCE_LABELS.get(role, role)} · {Path(filename).stem}"
        raw_content = str(entry.get("content") or "")
        worldbook_keys = list(
            dict.fromkeys(
                str(k).strip()
                for field in ("key", "keysecondary")
                for k in (entry.get(field) or [])
                if str(k).strip()
            )
        )

        baseline_loader = getattr(getattr(service, "dossiers", None), "protocol_baseline", None) or load_rules_baseline
        panel = read_character_panel(
            {"refId": ref, "saveRef": "none"},
            source_paths=source_paths,
            baseline_loader=baseline_loader,
        )
        name = str(panel.get("characterName") or entry_name(str(entry.get("comment") or "")) or "未命名角色").strip()
        if portrait := panel.get("portrait"):
            portrait_key_val = str(portrait.get("key") or "")
            portrait_url_val = str(portrait.get("url") or "")

        static = panel.get("static") or {}
        profile_obj, _, _ = _authored_objects(raw_content)
        profile_meta = profile_obj.get("metadata") if isinstance(profile_obj.get("metadata"), dict) else {}

        id_map = {row["label"]: row["value"] for row in (static.get("identity") or []) if isinstance(row, dict)}
        prof_map = {row["label"]: row["text"] for row in (static.get("profile") or []) if isinstance(row, dict)}
        sec_info = _extract_sections_fields(panel.get("sections") or [])
        sec_kv = sec_info["kv"]

        plan = ((static.get("build") or {}).get("plans") or [{}])[0]
        tier_scan, level_scan, _, _, race_scan = extract_life_tier_and_race(raw_content)
        panel_txt = _panel_text(raw_content)

        tier = (static.get("build") or {}).get("lifeTier") or tier_scan
        level = plan.get("level") or id_map.get("等级") or level_scan or _panel_level(panel_txt)
        if level is None:
            if m := re.search(r"Lv\.?\s*(\d{1,2})\b", str(id_map.get("生命层级") or sec_kv.get("职业定位") or raw_content[:6000]), re.I):
                lv = int(m.group(1))
                if 1 <= lv <= 25:
                    level = lv

        race = str(
            id_map.get("种族")
            or profile_meta.get("race")
            or sec_kv.get("种族")
            or race_scan
            or ""
        ).strip()
        identities = _split_list_field(id_map.get("身份") or sec_kv.get("身份"))
        careers = _split_list_field(id_map.get("职业") or sec_kv.get("职业"))
        if not careers and sec_kv.get("职业定位"):
            # 取分号/句号前作为核心职业定位
            first_clause = re.split(r"[；;。]", sec_kv["职业定位"], maxsplit=1)[0].strip()
            if first_clause:
                careers = [first_clause]

        personality = str(prof_map.get("性格") or sec_info["personality"] or "").strip()
        like_text = str(prof_map.get("喜爱") or sec_info["like"] or "").strip()
        app_text = str(prof_map.get("外貌特质") or sec_info["app"] or "").strip()
        cloth_text = str(prof_map.get("衣物装饰") or sec_info["cloth"] or "").strip()
        comment_text = str(static.get("quote") or profile_obj.get("entranceQuote") or "").strip()
        bg_info = sec_info["backgroundInfo"]

        attrs_raw = {row["label"]: row["value"] for row in (static.get("attributes") or []) if isinstance(row, dict)}
        if not attrs_raw and isinstance(plan.get("attributes"), dict):
            attrs_raw = dict(plan["attributes"])

        # 优先使用 build.plans[0] 中的完整结构化卡片（含部位/位置），兜底用 static.skills / static.equipment
        skills_raw = list(plan.get("skills") or static.get("skills") or [])
        equip_raw = list(plan.get("equipment") or static.get("equipment") or [])
        ascensions_raw = list(plan.get("ascensions") or [])
        elements_fallback = _extract_static_json_array(raw_content, "elementsList")

    # 等级与层级互推与缺失标注
    if level is None and tier is not None:
        level = 25 if tier >= 7 else max(1, min(24, tier * 4 - 1))
        missing_fields.append("精确等级")
    elif level is not None and tier is None:
        tier = level_to_life_tier(level)
    elif level is None and tier is None:
        tier = 1
        level = 1
        missing_fields.extend(["生命层级", "精确等级"])

    tier = max(1, min(7, int(tier)))
    level = max(1, min(25, int(level)))

    # 五维映射
    attr_lookup = {
        "strength": ("力量", "力", "strength"),
        "dexterity": ("敏捷", "敏", "dexterity", "agility"),
        "constitution": ("体质", "体", "constitution"),
        "intelligence": ("智力", "智", "intelligence"),
        "mind": ("精神", "精", "mind", "spirit"),
    }
    defaults_attr = _default_attributes_for_tier(tier)
    attributes: dict[str, int] = {}
    parsed_attr_count = 0
    for en_key, aliases in attr_lookup.items():
        val = None
        for al in aliases:
            if al in attrs_raw and attrs_raw[al] is not None:
                try:
                    val = int(round(float(attrs_raw[al])))
                    parsed_attr_count += 1
                    break
                except (TypeError, ValueError):
                    pass
        attributes[en_key] = max(1, min(20, val)) if val is not None else defaults_attr[en_key]
    if parsed_attr_count < 5:
        missing_fields.append("五维属性")

    if not race:
        race = "人类"
        missing_fields.append("种族")
    if not identities:
        missing_fields.append("身份")
    if not careers:
        missing_fields.append("职业")
    if not personality:
        missing_fields.append("性格")
    if not app_text:
        missing_fields.append("外貌")
    if not cloth_text:
        missing_fields.append("着装")

    cleaned_skills = [_clean_partner_skill(s) for s in skills_raw if isinstance(s, dict) and str(s.get("name") or "").strip()]
    cleaned_equip = [_clean_partner_equipment(e) for e in equip_raw if isinstance(e, dict) and str(e.get("name") or "").strip()]
    stairway = _build_stairway_from_cards(ascensions_raw, elements_fallback)

    resolved_cost = int(cost) if cost is not None else TIER_DEFAULT_PARTNER_COST.get(tier, 200)
    resolved_affinity = int(affinity) if affinity is not None else 20
    if not worldbook_keys and name:
        worldbook_keys = [name]

    partner: dict[str, Any] = {
        "name": name,
        "cost": max(0, resolved_cost),
        "lifeLevel": TIER_TO_LIFE_LEVEL.get(tier, "第一层级/普通层级"),
        "level": level,
        "race": race,
        "identity": identities,
        "career": careers,
        "personality": personality,
        "like": like_text,
        "app": app_text,
        "cloth": cloth_text,
        "attributes": attributes,
        "equip": cleaned_equip,
        "skills": cleaned_skills,
        "stairway": stairway,
        "isContract": bool(is_contract),
        "affinity": resolved_affinity,
        "comment": comment_text,
        "backgroundInfo": bg_info,
        # 创作台溯源元数据（导出官方 .preset.json 时自动剥离）
        "source_ref": ref,
        "source_dossier_id": source_dossier_id,
        "source_label": source_label,
        "portrait_key": portrait_key_val,
        "portrait_url": portrait_url_val,
        "worldbook_keys": worldbook_keys,
        "opening_relation": str(opening_relation or "").strip(),
        "visibility": vis,
        "missing_fields": list(dict.fromkeys(missing_fields)),
    }

    suggested_causal = {
        "item_kind": "partner",
        "item_name": name,
        "origin_cause": str(opening_relation or "").strip() or f"开局与「{name}」结伴同行（来源：{source_label}）。",
        "cost_or_limit": "尊重对方独立意志、立场与既有世界书履历，不因开局同行而剥夺其自主判断。",
        "visibility": vis,
        "npc_reaction_anchor": f"外人通常只看到「{name}」的表面同行关系，不默认知晓其未公开的过往或底牌。",
    }

    return {
        "partner": partner,
        "suggestedCausal": suggested_causal,
    }
