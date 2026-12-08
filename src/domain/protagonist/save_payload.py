"""将只读酒馆存档投影为主控建档载荷与共用构筑展板。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.domain.character.build_fields import normalize_ascension_entries, normalize_named

from .audit import build_protagonist_health_summary
from .custom_start import normalize_rarity_code, rarity_code_to_cn, _convert_effects_to_dict
from .normalization import (
    DEFAULT_UID60_BOUNDARY,
    FIVE_ATTR_KEYS,
    INJECTION_KEYS,
    level_to_life_tier,
    VALID_TALENT_LEVELS,
)
from .tavern_saves import TIER_DISPLAY_LABELS, _normalize_save_tags, _parse_age_value, _safe_int


def protagonist_build_board(record):
    cs = record["custom_start"]
    base = cs.get("base_points") or {}
    add = cs.get("attribute_points") or {}
    attributes = cs.get("attributes", {}) if cs.get("attribute_source") == "tavern_save" else {key: base.get(key, 5) + add.get(key, 0) for key in FIVE_ATTR_KEYS}
    plan = {"name": record["name"], "attributes": attributes,
            "resources": {key.upper(): val for key, val in cs.get("resources", {}).items()},
            "ascensions": normalize_ascension_entries(cs.get("ascensions") or [])}
    if cs.get("attribute_source") != "tavern_save" and any(add.values()):
        plan["attributeBreakdown"] = {k: {"base": base.get(k, 5), "add": add[k]} for k in FIVE_ATTR_KEYS if add.get(k)}
    for field, target, kind in (("equipments", "equipment", "equipment"), ("skills", "skills", "skill"),
                                ("assets", "assets", "asset"), ("items", "items", "item"), ("statuses", "statuses", "status")):
        plan[target] = []
        for raw in cs.get(field, []):
            card = dict(raw)
            for old, new in (("position", "slot"), ("consume", "costText"), ("tag", "tags"),
                             ("remaining", "duration"), ("effect", "effects")):
                if old in raw:
                    card.setdefault(new, raw[old])
            if "rarity" in raw:
                card["quality"] = rarity_code_to_cn(raw["rarity"])
            plan[target].append(normalize_named(card, kind))
    return {"title": "当前构筑与持有", "plans": [plan]}


def build_tavern_save_health_summary(
    save_record: dict[str, Any] | None,
    *,
    payload: dict[str, Any] | None = None,
    compliance: dict[str, Any] | None = None,
    baseline: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建只读酒馆存档主控的统一体检摘要（仅直读结构化字段，不强塞自由文本或伪造世界书告警）。"""
    if isinstance(compliance, dict):
        return build_protagonist_health_summary(compliance=compliance, include_worldbook=False, include_causal=False)
    if not isinstance(save_record, dict) or save_record.get("has_stat_data") is False:
        return build_protagonist_health_summary(None, include_worldbook=False, include_causal=False)
    target_payload = payload if isinstance(payload, dict) else build_protagonist_payload_from_tavern_save(save_record)
    return build_protagonist_health_summary(
        target_payload,
        baseline=baseline,
        include_worldbook=False,
        include_causal=False,
    )


def build_protagonist_payload_from_tavern_save(save_record: dict[str, Any]) -> dict[str, Any]:
    """将只读酒馆存档主控记录转换为可直接传入 protagonist_store.create_protagonist(payload) 的规范建档载荷。"""
    if not isinstance(save_record, dict):
        raise ValueError("save_record 必须为字典对象。")
    name = str(save_record.get("name") or "").strip()
    if not name:
        raise ValueError("酒馆存档主控缺少有效姓名。")

    level = max(1, min(25, _safe_int(save_record.get("level"), 1)))
    life_tier = max(1, min(7, _safe_int(save_record.get("life_tier"), level_to_life_tier(level))))
    life_tier_label = str(save_record.get("life_tier_label") or TIER_DISPLAY_LABELS.get(life_tier, f"第{life_tier}层级")).strip()
    tagline = f"来自酒馆存档 · {life_tier_label} Lv.{level}"

    race = str(save_record.get("race") or "人类").strip() or "人类"
    gender = str(save_record.get("gender") or "").strip()
    age = _parse_age_value(save_record.get("age"))
    talent_raw = str(save_record.get("talent_level") or "出众").strip()
    talent_level = talent_raw if talent_raw in VALID_TALENT_LEVELS else "出众"

    identities = [str(x).strip() for x in (save_record.get("identities") or []) if str(x).strip()]
    identity_summary = str(save_record.get("identity") or (identities[0] if identities else "")).strip()
    if not identities and identity_summary:
        identities = [identity_summary]
    professions = [str(x).strip() for x in (save_record.get("professions") or []) if str(x).strip()]

    appearance = str(save_record.get("appearance") or "").strip()
    reputation = str(save_record.get("reputation") or "").strip()
    important_dates = str(save_record.get("important_dates") or "").strip()

    start_location = str(save_record.get("start_location") or save_record.get("current_location") or "").strip()
    raw_opening_title = str(save_record.get("opening_title") or "").strip()
    opening_title = raw_opening_title if raw_opening_title and raw_opening_title != "自定义开局" else f"{name}的酒馆存档开局"
    greeting_text = str(save_record.get("opening_context") or "").strip()

    raw_attrs = save_record.get("attributes") if isinstance(save_record.get("attributes"), dict) else {}
    attributes = {k: _safe_int(raw_attrs[k]) for k in FIVE_ATTR_KEYS if k in raw_attrs}
    money = max(0, _safe_int(save_record.get("money"), 0))
    destiny_points = max(0, _safe_int(save_record.get("destiny_points"), 0))

    equipments: list[dict[str, Any]] = []
    for eq in save_record.get("equipment") or []:
        if not isinstance(eq, dict) or not str(eq.get("name") or "").strip():
            continue
        rarity = normalize_rarity_code(eq.get("rarity") or eq.get("quality") or eq.get("品质"))
        item_eq: dict[str, Any] = {
            "name": str(eq["name"]).strip(),
            "cost": 0,
            "type": str(eq.get("type") or "装备").strip() or "装备",
            "tag": _normalize_save_tags(eq.get("tags") or eq.get("tag")),
            "rarity": rarity,
            "effect": _convert_effects_to_dict(eq.get("effects") or eq.get("effect")),
            "description": str(eq.get("description") or "").strip(),
        }
        pos = str(eq.get("position") or "").strip()
        if pos:
            item_eq["position"] = pos
        equipments.append(item_eq)

    skills: list[dict[str, Any]] = []
    for sk in save_record.get("skills") or []:
        if not isinstance(sk, dict) or not str(sk.get("name") or "").strip():
            continue
        rarity = normalize_rarity_code(sk.get("rarity") or sk.get("quality") or sk.get("品质"))
        skills.append(
            {
                "name": str(sk["name"]).strip(),
                "cost": 0,
                "type": str(sk.get("type") or "主动").strip() or "主动",
                "consume": str(sk.get("consume") or "").strip(),
                "tag": _normalize_save_tags(sk.get("tags") or sk.get("tag")),
                "rarity": rarity,
                "effect": _convert_effects_to_dict(sk.get("effects") or sk.get("effect")),
                "description": str(sk.get("description") or "").strip(),
            }
        )

    assets: list[dict[str, Any]] = []
    for ast in save_record.get("assets") or []:
        if not isinstance(ast, dict) or not str(ast.get("name") or "").strip():
            continue
        rarity = normalize_rarity_code(ast.get("rarity") or ast.get("品质"))
        raw_internal = ast.get("internal_assets") if isinstance(ast.get("internal_assets"), dict) else {}
        internal_clean: dict[str, Any] = {}
        for sub_name, sub_val in raw_internal.items():
            if not isinstance(sub_val, dict):
                continue
            internal_clean[str(sub_name)] = {
                **deepcopy(sub_val),
                "品质": normalize_rarity_code(sub_val.get("品质") or sub_val.get("rarity")),
                "标签": _normalize_save_tags(sub_val.get("标签") or sub_val.get("tag")),
                "数量": max(1, _safe_int(sub_val.get("数量"), 1)),
                "效果": _convert_effects_to_dict(sub_val.get("效果") or sub_val.get("effect")),
                "描述": str(sub_val.get("描述") or sub_val.get("description") or "").strip(),
                "总占用空间": str(sub_val.get("总占用空间") or "").strip(),
            }
        assets.append(
            {
                "name": str(ast["name"]).strip(),
                "cost": 0,
                "rarity": rarity,
                "类型": str(ast.get("type") or ast.get("类型") or "资产").strip() or "资产",
                "标签": _normalize_save_tags(ast.get("tags") or ast.get("标签")),
                "总空间": str(ast.get("total_space") or ast.get("总空间") or "").strip(),
                "结算": str(ast.get("settlement") or ast.get("结算") or "").strip(),
                "位置": str(ast.get("location") or ast.get("位置") or "").strip(),
                "描述": str(ast.get("description") or ast.get("描述") or "").strip(),
                "内部资产": internal_clean,
                "效果": deepcopy(ast.get("effects") or {}),
            }
        )

    items: list[dict[str, Any]] = []
    for bp in save_record.get("backpack") or []:
        if not isinstance(bp, dict) or not str(bp.get("name") or "").strip():
            continue
        rarity = normalize_rarity_code(bp.get("rarity") or bp.get("quality") or bp.get("品质"))
        items.append(
            {
                "name": str(bp["name"]).strip(),
                "cost": 0,
                "type": str(bp.get("type") or "道具").strip() or "道具",
                "quantity": max(1, _safe_int(bp.get("quantity"), 1)),
                "tag": _normalize_save_tags(bp.get("tags") or bp.get("tag")),
                "rarity": rarity,
                "effect": _convert_effects_to_dict(bp.get("effects") or bp.get("effect")),
                "description": str(bp.get("description") or "").strip(),
            }
        )

    ascensions = normalize_ascension_entries(save_record.get("ascension") or {})

    source_tavern_save = {
        "save_id": str(save_record.get("save_id") or ""),
        "chat_file": str(save_record.get("chat_file") or ""),
        "file_size_mb": save_record.get("file_size_mb"),
        "updated_at": str(save_record.get("updated_at") or ""),
        "world_time": str(save_record.get("world_time") or ""),
        "current_location": str(save_record.get("current_location") or ""),
        "life_tier": life_tier,
        "life_tier_label": life_tier_label,
        "level": level,
        "destiny_points": destiny_points,
        "relations_count": _safe_int(save_record.get("relations_count"), 0),
        "reputation": reputation,
        "important_dates": important_dates,
    }

    payload = {
        "name": name,
        "epithet": "",
        "tagline": tagline,
        "life_tier": life_tier,
        "status": "playing",
        "persona": {
            "gender": gender,
            "age": age,
            "race": race,
            "visible_identities": identities,
            "hidden_identities": [],
            "careers": professions,
            "appearance": appearance,
            "reputation": reputation,
            "important_dates": important_dates,
            "continue_anchors": [],
            "external_db_source": save_record.get("external_db_source", ""),
            "forbidden_ooc": [DEFAULT_UID60_BOUNDARY],
        },
        "opening": {
            "title": opening_title,
            "origin_mode": "custom",
            "greeting_text": greeting_text,
            "first_ai_reply": save_record.get("opening_greeting", ""),
            "start_location": start_location,
        },
        "custom_start": {
            "name": name,
            "race": race,
            "gender": gender,
            "age": age,
            "talent": talent_level,
            "talent_level": talent_level,
            "identity": identity_summary,
            "startLocation": start_location,
            "start_location": start_location,
            "level": level,
            "attributes": attributes,
            "attribute_source": "tavern_save",
            "resources": deepcopy(save_record.get("resources", {})),
            "statuses": deepcopy(save_record.get("status_effects", [])),
            "money": money,
            "destiny_points": destiny_points,
            "equipment": deepcopy(equipments),
            "equipments": equipments,
            "skills": skills,
            "assets": assets,
            "items": items,
            "ascensions": ascensions,
            "partners": [],
            "custom_injection_settings": {k: True for k in INJECTION_KEYS},
        },
        "save_bindings": [deepcopy(source_tavern_save)],
        "source_tavern_save": source_tavern_save,
    }
    payload["healthSummary"] = build_tavern_save_health_summary(save_record, payload=payload)
    return payload
