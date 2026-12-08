"""官方 .preset.json 开局预设编译与导出。"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from src.domain.character.build_fields import normalize_ascension_entries

from .catalog import _load_static_catalog_fixture
from .custom_start import (
    normalize_rarity_code,
    TIER_DEFAULT_PARTNER_COST,
    TIER_TO_LIFE_LEVEL,
    _convert_effects_to_dict,
    _default_attributes_for_tier,
    _safe_filename_stem,
    _split_attributes_to_points,
)
from .normalization import (
    FIVE_ATTR_KEYS,
    INJECTION_KEYS,
    level_to_life_tier,
    VALID_TALENT_LEVELS,
)

_PARTNER_META_FIELDS = frozenset(
    {
        "source_ref",
        "source_dossier_id",
        "source_label",
        "portrait_key",
        "portrait_url",
        "worldbook_keys",
        "opening_relation",
        "visibility",
        "missing_fields",
    }
)


# ==================== 三轨导出器 ====================


def _clean_preset_equipment(item: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": str(item.get("name") or "").strip(),
        "cost": int(item.get("cost") or 0),
        "type": str(item.get("type") or "武器").strip() or "武器",
        "tag": [str(t).strip() for t in (item.get("tag") or item.get("tags") or []) if str(t).strip()],
        "rarity": normalize_rarity_code(item.get("rarity") or item.get("quality")),
        "effect": _convert_effects_to_dict(item.get("effect") or item.get("effects")),
        "description": str(item.get("description") or "").strip(),
    }
    pos = str(item.get("position") or item.get("位置") or "").strip()
    if pos:
        out["position"] = pos
    return out


def _clean_preset_item(item: dict[str, Any]) -> dict[str, Any]:
    try:
        qty = max(1, int(round(float(item.get("quantity", 1)))))
    except (TypeError, ValueError):
        qty = 1
    return {
        "name": str(item.get("name") or "").strip(),
        "cost": int(item.get("cost") or 0),
        "type": str(item.get("type") or "消耗品").strip() or "消耗品",
        "tag": [str(t).strip() for t in (item.get("tag") or item.get("tags") or []) if str(t).strip()],
        "rarity": normalize_rarity_code(item.get("rarity") or item.get("quality")),
        "quantity": qty,
        "effect": _convert_effects_to_dict(item.get("effect") or item.get("effects")),
        "description": str(item.get("description") or "").strip(),
    }


def _clean_preset_asset(item: dict[str, Any]) -> dict[str, Any]:
    raw_internal = item.get("内部资产") if isinstance(item.get("内部资产"), dict) else {}
    internal_out: dict[str, Any] = {}
    for sub_name, sub_val in raw_internal.items():
        if not isinstance(sub_val, dict):
            continue
        try:
            sub_qty = max(1, int(round(float(sub_val.get("数量", 1)))))
        except (TypeError, ValueError):
            sub_qty = 1
        internal_out[str(sub_name)] = {
            "品质": normalize_rarity_code(sub_val.get("品质") or sub_val.get("rarity")),
            "标签": [str(t).strip() for t in (sub_val.get("标签") or []) if str(t).strip()],
            "数量": sub_qty,
            "效果": _convert_effects_to_dict(sub_val.get("效果")),
            "描述": str(sub_val.get("描述") or "").strip(),
            "总占用空间": str(sub_val.get("总占用空间") or "").strip(),
        }
    out: dict[str, Any] = {
        "name": str(item.get("name") or "").strip(),
        "cost": int(item.get("cost") or 0),
        "rarity": normalize_rarity_code(item.get("rarity") or item.get("品质")),
        "类型": str(item.get("类型") or item.get("type") or "资产").strip() or "资产",
        "标签": [str(t).strip() for t in (item.get("标签") or item.get("tag") or []) if str(t).strip()],
        "总空间": str(item.get("总空间") or "").strip(),
        "结算": str(item.get("结算") or "").strip(),
        "位置": str(item.get("位置") or "").strip(),
        "描述": str(item.get("描述") or item.get("description") or "").strip(),
        "内部资产": internal_out,
    }
    if isinstance(item.get("_隐藏"), bool):
        out["_隐藏"] = item["_隐藏"]
    return out


def _clean_preset_skill(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": str(item.get("name") or "").strip(),
        "cost": int(item.get("cost") or 0),
        "type": str(item.get("type") or "主动").strip() or "主动",
        "consume": str(item.get("consume") or item.get("costText") or "").strip(),
        "tag": [str(t).strip() for t in (item.get("tag") or item.get("tags") or []) if str(t).strip()],
        "rarity": normalize_rarity_code(item.get("rarity") or item.get("quality")),
        "effect": _convert_effects_to_dict(item.get("effect") or item.get("effects")),
        "description": str(item.get("description") or "").strip(),
    }


def _clean_preset_partner(partner: dict[str, Any]) -> dict[str, Any]:
    """剥离创作台溯源元数据，输出纯净可被 custom_start v1.2.2 ia()/ca() 直接注入的伙伴对象。"""
    cleaned = {k: deepcopy(v) for k, v in partner.items() if k not in _PARTNER_META_FIELDS}
    attrs = cleaned.get("attributes") if isinstance(cleaned.get("attributes"), dict) else {}
    tier = level_to_life_tier(cleaned.get("level") or 1)
    default_attrs = _default_attributes_for_tier(tier)
    cleaned_attrs = {
        k: int(attrs.get(k, default_attrs[k]) or default_attrs[k])
        for k in ("strength", "dexterity", "constitution", "intelligence", "mind")
    }
    stairway_in = cleaned.get("stairway") if isinstance(cleaned.get("stairway"), dict) else {}
    god_kingdom = stairway_in.get("godKingdom") if isinstance(stairway_in.get("godKingdom"), dict) else {}
    stairway = {
        "isOpen": bool(stairway_in.get("isOpen", False)),
        "elements": deepcopy(stairway_in.get("elements") or {}),
        "powers": deepcopy(stairway_in.get("powers") or {}),
        "laws": deepcopy(stairway_in.get("laws") or {}),
        "godlyRank": str(stairway_in.get("godlyRank") or ""),
        "godKingdom": {
            "name": str(god_kingdom.get("name") or ""),
            "description": str(god_kingdom.get("description") or ""),
        },
    }
    equip_clean = []
    for eq in cleaned.get("equip") or []:
        if isinstance(eq, dict) and str(eq.get("name") or "").strip():
            item_eq = _clean_preset_equipment(eq)
            item_eq.pop("cost", None)
            equip_clean.append(item_eq)
    skills_clean = []
    for sk in cleaned.get("skills") or []:
        if isinstance(sk, dict) and str(sk.get("name") or "").strip():
            item_sk = _clean_preset_skill(sk)
            item_sk.pop("cost", None)
            skills_clean.append(item_sk)

    return {
        "name": str(cleaned.get("name") or "").strip(),
        "cost": int(cleaned.get("cost") or TIER_DEFAULT_PARTNER_COST.get(tier, 200)),
        "lifeLevel": str(cleaned.get("lifeLevel") or TIER_TO_LIFE_LEVEL.get(tier, "第一层级/普通层级")),
        "level": max(1, min(25, int(cleaned.get("level") or 1))),
        "race": str(cleaned.get("race") or "人类"),
        "identity": [str(x).strip() for x in (cleaned.get("identity") or []) if str(x).strip()],
        "career": [str(x).strip() for x in (cleaned.get("career") or []) if str(x).strip()],
        "personality": str(cleaned.get("personality") or ""),
        "like": str(cleaned.get("like") or ""),
        "app": str(cleaned.get("app") or ""),
        "cloth": str(cleaned.get("cloth") or ""),
        "attributes": cleaned_attrs,
        "equip": equip_clean,
        "skills": skills_clean,
        "stairway": stairway,
        "isContract": bool(cleaned.get("isContract", False)),
        "affinity": int(cleaned.get("affinity") if cleaned.get("affinity") is not None else 20),
        "comment": str(cleaned.get("comment") or ""),
        "backgroundInfo": str(cleaned.get("backgroundInfo") or ""),
    }


def _parse_iso_to_ms(iso_str: str | None) -> int:
    if iso_str:
        try:
            return int(datetime.fromisoformat(iso_str).timestamp() * 1000)
        except ValueError:
            pass
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _safe_nonneg_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value in (None, ""):
        return max(0, default)
    try:
        return max(0, int(round(float(value))))
    except (TypeError, ValueError):
        return max(0, default)


def _resolve_destiny_points(protagonist: dict[str, Any], cs: dict[str, Any]) -> int:
    raw = cs.get("destiny_points")
    if raw not in (None, ""):
        val = _safe_nonneg_int(raw, 0)
        if val > 0:
            return val
    src_save = protagonist.get("source_tavern_save")
    if isinstance(src_save, dict) and src_save.get("destiny_points") not in (None, ""):
        val = _safe_nonneg_int(src_save.get("destiny_points"), 0)
        if val > 0:
            return val
    bindings = protagonist.get("save_bindings")
    if isinstance(bindings, list):
        for binding in bindings:
            if not isinstance(binding, dict):
                continue
            snapshots = binding.get("snapshots")
            if isinstance(snapshots, list) and snapshots and isinstance(snapshots[-1], dict):
                snap_cs = snapshots[-1].get("custom_start")
                if isinstance(snap_cs, dict) and snap_cs.get("destiny_points") not in (None, ""):
                    val = _safe_nonneg_int(snap_cs.get("destiny_points"), 0)
                    if val > 0:
                        return val
                if snapshots[-1].get("destiny_points") not in (None, ""):
                    val = _safe_nonneg_int(snapshots[-1].get("destiny_points"), 0)
                    if val > 0:
                        return val
            if binding.get("destiny_points") not in (None, ""):
                val = _safe_nonneg_int(binding.get("destiny_points"), 0)
                if val > 0:
                    return val
    return _safe_nonneg_int(raw, 0)


def preset_export_warnings(protagonist: dict[str, Any]) -> list[dict[str, str]]:
    """返回导出官方开局预设 .preset.json 时的温和语义提醒（登神长阶缺槽 / 中途高阶存档）。"""
    if not isinstance(protagonist, dict):
        return []
    cs = protagonist.get("custom_start") if isinstance(protagonist.get("custom_start"), dict) else {}
    warnings: list[dict[str, str]] = []

    raw_asc = cs.get("ascensions")
    if raw_asc is None:
        raw_asc = protagonist.get("ascensions")
    asc_items: list[Any] = []
    if isinstance(raw_asc, list):
        asc_items = [x for x in raw_asc if (isinstance(x, dict) and str(x.get("name") or x.get("名称") or "").strip()) or (isinstance(x, str) and x.strip())]
        if not asc_items:
            asc_items = [x for x in raw_asc if x]
    elif isinstance(raw_asc, dict):
        asc_items = normalize_ascension_entries(raw_asc)

    if asc_items:
        warnings.append(
            {
                "code": "ascensions_omitted",
                "level": "yellow",
                "title": f"登神长阶（{len(asc_items)} 项）不会写入官方开局预设",
                "detail": "官方开局预设 .preset.json 不含登神长阶槽位，登神长阶不会写入该文件，需通过本局专属世界书或局内记录携带。",
            }
        )

    level = max(1, min(25, _safe_nonneg_int(cs.get("level"), 1)))
    source_save = protagonist.get("source_tavern_save")
    save_bindings = protagonist.get("save_bindings")
    from_tavern_save = bool(
        cs.get("attribute_source") == "tavern_save"
        or (isinstance(source_save, dict) and bool(source_save))
        or (isinstance(save_bindings, list) and any(isinstance(b, dict) and b.get("save_id") for b in save_bindings))
    )
    if from_tavern_save and (level > 4 or cs.get("attribute_source") == "tavern_save"):
        warnings.append(
            {
                "code": "mid_save_preset",
                "level": "yellow" if level > 4 else "info",
                "title": f"当前主控源自中途游玩存档（Lv.{level}）",
                "detail": f"当前主控源自中途游玩存档（Lv.{level}），优化当前存档请优先用左侧热挂载；下载此预设将作为高起点新档开局。",
            }
        )
    elif level > 4:
        warnings.append(
            {
                "code": "mid_save_preset",
                "level": "info",
                "title": f"高起点开局预设（Lv.{level}）",
                "detail": f"当前主控等级为 Lv.{level}，下载此预设将作为高起点新档开局；若要优化正在游玩的存档，请优先使用左侧热挂载。",
            }
        )

    return warnings


def export_official_preset(protagonist: dict[str, Any], *, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    """导出 100% 兼容官方 custom_start v1.2.2 Qe()/at()/st()/ia()/da() 的 .preset.json 文件。"""
    cat = catalog if isinstance(catalog, dict) else _load_static_catalog_fixture()
    persona = protagonist.get("persona") if isinstance(protagonist.get("persona"), dict) else {}
    opening = protagonist.get("opening") if isinstance(protagonist.get("opening"), dict) else {}
    cs = protagonist.get("custom_start") if isinstance(protagonist.get("custom_start"), dict) else {}

    name = str(protagonist.get("name") or "未命名主控").strip()
    genders = set(cat.get("genders") or ())
    races = set((cat.get("raceCosts") or {}).keys())
    identities = set((cat.get("identityCosts") or {}).keys())
    locations = set(cat.get("startLocations") or ())

    raw_gender = str(persona.get("gender") or "").strip()
    if not raw_gender:
        gender, custom_gender = "男", ""
    elif raw_gender in genders:
        gender, custom_gender = raw_gender, ""
    else:
        gender, custom_gender = "自定义", raw_gender

    try:
        age = max(1, int(persona.get("age"))) if str(persona.get("age") or "").strip() else 18
    except (TypeError, ValueError):
        age = 18

    raw_race = str(persona.get("race") or "").strip()
    if not raw_race:
        race, custom_race = "人类", ""
    elif raw_race in races:
        race, custom_race = raw_race, ""
    else:
        race, custom_race = "自定义", raw_race

    vis_ids = [str(x).strip() for x in (persona.get("visible_identities") or []) if str(x).strip()]
    raw_identity = vis_ids[0] if vis_ids else "非贵族平民"
    if raw_identity in identities:
        identity, custom_identity = raw_identity, ""
    else:
        identity, custom_identity = "自定义", raw_identity

    raw_loc = str(cs.get("start_location") or "").strip()
    if not raw_loc:
        start_loc, custom_start_loc = "", ""
    elif raw_loc in locations:
        start_loc, custom_start_loc = raw_loc, ""
    else:
        start_loc, custom_start_loc = "自定义", raw_loc

    talent_level = str(cs.get("talent_level") or "出众").strip()
    if talent_level not in VALID_TALENT_LEVELS:
        talent_level = "出众"

    level = max(1, min(25, int(cs.get("level") or 1)))
    base_points = {k: int((cs.get("base_points") or {}).get(k, 5) or 0) for k in FIVE_ATTR_KEYS}
    attr_points = {k: int((cs.get("attribute_points") or {}).get(k, 0) or 0) for k in FIVE_ATTR_KEYS}

    if cs.get("attribute_source") == "tavern_save" and isinstance(cs.get("attributes"), dict):
        base_points, attr_points = _split_attributes_to_points(
            cs["attributes"],
            level=level,
            talent_level=talent_level,
        )

    character_obj = {
        "name": name,
        "gender": gender,
        "customGender": custom_gender,
        "age": age,
        "race": race,
        "customRace": custom_race,
        "identity": identity,
        "customIdentity": custom_identity,
        "startLocation": start_loc,
        "customStartLocation": custom_start_loc,
        "level": level,
        "talentLevel": talent_level,
        "basePoints": base_points,
        "attributePoints": attr_points,
        "reincarnationPoints": _safe_nonneg_int(cs.get("reincarnation_points"), 1000) if cs.get("reincarnation_points") is not None else 1000,
        "destinyPoints": _resolve_destiny_points(protagonist, cs),
        "money": _safe_nonneg_int(cs.get("money"), 0),
    }

    equipments = [_clean_preset_equipment(x) for x in (cs.get("equipments") or []) if isinstance(x, dict) and str(x.get("name") or "").strip()]
    items = [_clean_preset_item(x) for x in (cs.get("items") or []) if isinstance(x, dict) and str(x.get("name") or "").strip()]
    assets = [_clean_preset_asset(x) for x in (cs.get("assets") or []) if isinstance(x, dict) and str(x.get("name") or "").strip()]
    skills = [_clean_preset_skill(x) for x in (cs.get("skills") or []) if isinstance(x, dict) and str(x.get("name") or "").strip()]
    raw_partners = [x for x in (cs.get("partners") or []) if isinstance(x, dict) and str(x.get("name") or "").strip()]
    partners = [_clean_preset_partner(x) for x in raw_partners]

    # 开局背景拼接（纯官方未改走官方对象；魔改/原创走【自定义开局】并自然附带同行衔接注记）
    origin_mode = str(opening.get("origin_mode") or "original")
    base_official_name = str(opening.get("base_official_name") or "").strip()
    greeting_text = str(opening.get("greeting_text") or "").strip()
    companion_hooks = str(opening.get("companion_hooks") or "").strip()

    official_bg = next(
        (b for b in (cat.get("backgrounds") or []) if b.get("name") == base_official_name),
        None,
    ) if base_official_name else None

    partner_hook_lines: list[str] = []
    for rp in raw_partners:
        pname = str(rp.get("name") or "").strip()
        rel = str(rp.get("opening_relation") or "").strip()
        wkeys = [str(k).strip() for k in (rp.get("worldbook_keys") or []) if str(k).strip()]
        seg = f"- {pname}"
        if rel:
            seg += f"：{rel}"
        if wkeys:
            seg += f"（世界书触发词：{'、'.join(wkeys[:6])}）"
        partner_hook_lines.append(seg)

    is_pure_official = (
        origin_mode == "official_based"
        and official_bg is not None
        and (not greeting_text or greeting_text == str(official_bg.get("description") or "").strip())
        and not companion_hooks
        and not partner_hook_lines
    )

    if is_pure_official and official_bg is not None:
        background_obj: dict[str, Any] = {
            "name": official_bg["name"],
            "description": official_bg["description"],
        }
        for req_k in ("requiredIdentity", "requiredRace", "requiredLocation"):
            if official_bg.get(req_k):
                background_obj[req_k] = official_bg[req_k]
        custom_bg_desc = ""
    else:
        desc_parts: list[str] = []
        if greeting_text:
            desc_parts.append(greeting_text)
        elif official_bg is not None:
            desc_parts.append(str(official_bg.get("description") or "").strip())
        if companion_hooks:
            desc_parts.append(f"【同行与人际衔接】\n{companion_hooks}")
        if partner_hook_lines:
            desc_parts.append("【开局同行伙伴与触发注记】\n" + "\n".join(partner_hook_lines))
        custom_bg_desc = "\n\n".join(p for p in desc_parts if p).strip() or f"{name}在阿斯塔利亚大陆开启了新的旅程。"
        background_obj = {
            "name": "【自定义开局】",
            "description": custom_bg_desc,
        }

    raw_inj = cs.get("custom_injection_settings") if isinstance(cs.get("custom_injection_settings"), dict) else {}
    inj_settings = {k: bool(raw_inj.get(k, True)) for k in INJECTION_KEYS}

    preset_dict: dict[str, Any] = {
        "name": name,
        "createdAt": _parse_iso_to_ms(protagonist.get("created_at")),
        "updatedAt": _parse_iso_to_ms(protagonist.get("updated_at")),
        "character": character_obj,
        "equipments": equipments,
        "items": items,
        "assets": assets,
        "skills": skills,
        "partners": partners,
        "background": background_obj,
        "customBackgroundDescription": custom_bg_desc,
        "customInjectionSettings": inj_settings,
    }

    filename = f"destiny_{_safe_filename_stem(name, 'protagonist')}.preset.json"
    return {
        "filename": filename,
        "format": "preset",
        "data": preset_dict,
        "content": json.dumps(preset_dict, ensure_ascii=False, indent=2),
    }
