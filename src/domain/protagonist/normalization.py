"""主控档案、人设、开局与自定义构筑字段校验和归一化。"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from src.domain.dossier.dossier_store import _new_id, _now_iso
from src.core.safety import sha256_text

VALID_STATUSES = ("drafting", "ready", "playing", "archived")
VALID_PORTRAIT_MODES = ("tavern_persona", "custom", "none")
VALID_ORIGIN_MODES = ("official_based", "archive_based", "original")
VALID_VISIBILITIES = ("public", "discerning", "hidden")
VALID_TALENT_LEVELS = ("平庸", "普通", "出众", "卓越", "天纵奇才")
FIVE_ATTR_KEYS = ("力量", "敏捷", "体质", "智力", "精神")
INJECTION_KEYS = ("equipment", "item", "asset", "skill", "partner")
WO26_RESERVED_FIELDS = ("rumor_pool", "decision_ledger", "save_bindings", "legacy_snapshots")
_ARCHIVE_LIST_FIELDS = (*WO26_RESERVED_FIELDS, "build_plans")
RUMOR_STATES = ("idea", "rumor", "ready", "active", "done")
DECISION_STATUSES = ("pending", "confirmed", "implemented", "discarded", "superseded", "archived")
_TAVERN_DECISION_STATUS = {
    "待定": "pending", "待落地": "confirmed", "已拍板": "confirmed", "已拍板生效": "confirmed",
    "生效中": "confirmed", "active": "confirmed", "已实现": "implemented", "已废弃": "discarded",
    "已调整替换": "superseded", "已替换": "superseded", "已完结": "archived", "已归档": "archived",
}
_PROTAGONIST_ID_RE = re.compile(r"pro_[a-zA-Z0-9_-]{8,20}")
DEFAULT_UID60_BOUNDARY = (
    "严守官方世界书 uid=60《虚海规则》输入权限边界：仅在玩家给出简略指令或发送「继续」时补全<user>言行与动作尝试；"
    "绝不越权改写玩家明确声明的意图、台词与行动，也不替玩家擅自确立权限外的世界事实、NPC思想与客观结果。"
)


def level_to_life_tier(level: Any) -> int:
    """按官方世界书 uid=62 生命层级标尺由等级推算 1..7 生命层级。"""
    try:
        lv = int(level)
    except (TypeError, ValueError):
        lv = 1
    lv = max(1, min(25, lv))
    if lv >= 25:
        return 7
    return (lv - 1) // 4 + 1


def _clean_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def _clean_int(value: Any, default: int = 0, *, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError("bool")
        num = int(round(float(value)))
    except (TypeError, ValueError):
        num = default
    if minimum is not None:
        num = max(minimum, num)
    if maximum is not None:
        num = min(maximum, num)
    return num


def _clean_str_list(raw: Any) -> list[str]:
    if isinstance(raw, str):
        items = [x.strip() for x in re.split(r"[\n,，、；;]+", raw) if x.strip()]
    elif isinstance(raw, list):
        items = [str(x).strip() for x in raw if x is not None and str(x).strip()]
    else:
        items = []
    return list(dict.fromkeys(items))


def decision_status(raw: Any) -> str:
    status = _clean_str(raw)
    return _TAVERN_DECISION_STATUS.get(status, status)


def _normalize_points(raw: Any, defaults: dict[str, int]) -> dict[str, int]:
    src = raw if isinstance(raw, dict) else {}
    alias_map = {
        "力量": ("力量", "strength", "str", "STR"),
        "敏捷": ("敏捷", "dexterity", "agility", "dex", "DEX"),
        "体质": ("体质", "constitution", "con", "CON"),
        "智力": ("智力", "intelligence", "int", "INT"),
        "精神": ("精神", "mind", "spirit", "wis", "spi", "SPI"),
    }
    out: dict[str, int] = {}
    for key in FIVE_ATTR_KEYS:
        val = None
        for alias in alias_map[key]:
            if alias in src and src[alias] is not None:
                val = src[alias]
                break
        out[key] = _clean_int(val, defaults[key], minimum=0, maximum=20)
    return out


def _normalize_arc_beats(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    beats: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        bid = _clean_str(item.get("id")) or _new_id("beat")
        if bid in seen_ids:
            bid = f"{bid}_{idx + 1}"
        seen_ids.add(bid)
        beats.append(
            {
                "id": bid,
                "stage": _clean_str(item.get("stage"), f"阶段 {idx + 1}"),
                "title": _clean_str(item.get("title"), f"主线节拍 {idx + 1}"),
                "goal": _clean_str(item.get("goal")),
                "hooks": _clean_str(item.get("hooks")),
                "exit_ramp": _clean_str(item.get("exit_ramp")),
            }
        )
    return beats


def _normalize_causal_web(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    items: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for idx, row in enumerate(raw):
        if not isinstance(row, dict):
            continue
        cid = _clean_str(row.get("id")) or _new_id("cau")
        if cid in seen_ids:
            cid = f"{cid}_{idx + 1}"
        seen_ids.add(cid)
        vis = _clean_str(row.get("visibility"), "public")
        if vis not in VALID_VISIBILITIES:
            vis = "public"
        items.append(
            {
                "id": cid,
                "item_kind": _clean_str(row.get("item_kind"), "other"),
                "item_name": _clean_str(row.get("item_name")),
                "origin_cause": _clean_str(row.get("origin_cause")),
                "cost_or_limit": _clean_str(row.get("cost_or_limit")),
                "visibility": vis,
                "npc_reaction_anchor": _clean_str(row.get("npc_reaction_anchor")),
            }
        )
    return items


def _normalize_causal_ignored(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


def _normalize_portrait(raw: Any, existing_portrait: dict[str, Any] | None = None) -> dict[str, Any]:
    base = deepcopy(existing_portrait) if isinstance(existing_portrait, dict) else {
        "mode": "tavern_persona",
        "active_index": 0,
        "gallery": [],
    }
    if isinstance(raw, dict):
        if "mode" in raw:
            mode = _clean_str(raw.get("mode"), "tavern_persona")
            base["mode"] = mode if mode in VALID_PORTRAIT_MODES else "tavern_persona"
        if "gallery" in raw and isinstance(raw["gallery"], list):
            gallery = []
            for item in raw["gallery"]:
                if isinstance(item, dict):
                    gallery.append(deepcopy(item))
                elif isinstance(item, str) and item.strip():
                    gallery.append({"filename": item.strip(), "title": item.strip()})
            base["gallery"] = gallery
        if "active_index" in raw:
            base["active_index"] = _clean_int(raw.get("active_index"), 0, minimum=0)
    if base["mode"] not in VALID_PORTRAIT_MODES:
        base["mode"] = "tavern_persona"
    if not isinstance(base.get("gallery"), list):
        base["gallery"] = []
    max_idx = max(0, len(base["gallery"]) - 1)
    base["active_index"] = max(0, min(_clean_int(base.get("active_index"), 0, minimum=0), max_idx))
    return base


def _normalize_persona(raw: Any, existing_persona: dict[str, Any] | None = None, *, is_new: bool = False) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "gender": "",
        "age": "",
        "race": "人类",
        "visible_identities": [],
        "hidden_identities": [],
        "careers": [],
        "appearance": "",
        "reputation": "",
        "important_dates": "",
        "external_db_source": "",
        "attire": "",
        "personality_core": "",
        "speech_style": "",
        "emotional_thresholds": "",
        "combat_temperament": "",
        "continue_anchors": [],
        "forbidden_ooc": [DEFAULT_UID60_BOUNDARY] if is_new else [],
    }
    merged = deepcopy(existing_persona) if isinstance(existing_persona, dict) else deepcopy(defaults)
    for k, v in defaults.items():
        merged.setdefault(k, deepcopy(v))
    if isinstance(raw, dict):
        for k in (
            "gender",
            "race",
            "appearance", "reputation", "important_dates", "external_db_source",
            "attire",
            "personality_core",
            "speech_style",
            "emotional_thresholds",
            "combat_temperament",
        ):
            if k in raw:
                merged[k] = _clean_str(raw.get(k))
        if "age" in raw:
            age_val = raw.get("age")
            if age_val is None or age_val == "":
                merged["age"] = ""
            elif isinstance(age_val, (int, float)) and not isinstance(age_val, bool):
                merged["age"] = int(age_val)
            else:
                age_s = str(age_val).strip()
                merged["age"] = int(age_s) if age_s.isdigit() else age_s
        for k in ("visible_identities", "hidden_identities", "careers", "continue_anchors", "forbidden_ooc"):
            if k in raw:
                merged[k] = _clean_str_list(raw.get(k))
        # 若保留别名扩展字段，透传
        if "aliases" in raw:
            merged["aliases"] = _clean_str_list(raw.get("aliases"))
    # 确保类型干净
    for k in ("visible_identities", "hidden_identities", "careers", "continue_anchors", "forbidden_ooc"):
        merged[k] = _clean_str_list(merged.get(k))
    if is_new and not merged["forbidden_ooc"]:
        merged["forbidden_ooc"] = [DEFAULT_UID60_BOUNDARY]
    return merged


def _normalize_opening(raw: Any, existing_opening: dict[str, Any] | None = None) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "title": "",
        "origin_mode": "original",
        "base_official_name": "",
        "base_archive_id": "",
        "greeting_text": "",
        "first_ai_reply": "",
        "companion_hooks": "",
        "arc_beats": [],
        "linked_event_dossier_id": "",
        "linked_event_uid": None,
        "archived_opening_id": "",
    }
    merged = deepcopy(existing_opening) if isinstance(existing_opening, dict) else deepcopy(defaults)
    for k, v in defaults.items():
        merged.setdefault(k, deepcopy(v))
    if isinstance(raw, dict):
        for k in (
            "title",
            "base_official_name",
            "base_archive_id",
            "greeting_text", "first_ai_reply",
            "companion_hooks",
            "linked_event_dossier_id",
            "archived_opening_id",
        ):
            if k in raw:
                merged[k] = _clean_str(raw.get(k))
        if "origin_mode" in raw:
            om = _clean_str(raw.get("origin_mode"), "original")
            merged["origin_mode"] = om if om in VALID_ORIGIN_MODES else "original"
        if "arc_beats" in raw:
            merged["arc_beats"] = _normalize_arc_beats(raw.get("arc_beats"))
        if "linked_event_uid" in raw:
            uid_val = raw.get("linked_event_uid")
            merged["linked_event_uid"] = None if uid_val in (None, "") else _clean_int(uid_val, 0, minimum=0)
    if merged["origin_mode"] not in VALID_ORIGIN_MODES:
        merged["origin_mode"] = "original"
    merged["arc_beats"] = _normalize_arc_beats(merged.get("arc_beats"))
    return merged


def _normalize_custom_start(raw: Any, existing_cs: dict[str, Any] | None = None) -> dict[str, Any]:
    default_base = {k: 5 for k in FIVE_ATTR_KEYS}
    default_attr = {k: 0 for k in FIVE_ATTR_KEYS}
    default_inj = {k: True for k in INJECTION_KEYS}
    defaults: dict[str, Any] = {
        "start_location": "",
        "level": 1,
        "talent_level": "出众",
        "base_points": deepcopy(default_base),
        "attribute_points": deepcopy(default_attr),
        "reincarnation_points": 1000,
        "destiny_points": 0,
        "money": 0,
        "equipments": [],
        "items": [],
        "assets": [],
        "skills": [],
        "ascensions": [],
        "partners": [],
        "custom_injection_settings": deepcopy(default_inj),
    }
    merged = deepcopy(existing_cs) if isinstance(existing_cs, dict) else deepcopy(defaults)
    for k, v in defaults.items():
        merged.setdefault(k, deepcopy(v))
    if isinstance(raw, dict):
        has_manual_points = (
            ("base_points" in raw and isinstance(raw["base_points"], dict))
            or ("attribute_points" in raw and isinstance(raw["attribute_points"], dict))
        )
        was_tavern_save = merged.get("attribute_source") == "tavern_save"
        if "attribute_source" in raw:
            explicit_src = raw.get("attribute_source")
            if explicit_src == "tavern_save":
                merged["attribute_source"] = "tavern_save"
            else:
                src_str = _clean_str(explicit_src)
                if src_str:
                    merged["attribute_source"] = src_str
                else:
                    merged.pop("attribute_source", None)
                if was_tavern_save and "attributes" not in raw:
                    merged.pop("attributes", None)
        elif has_manual_points and was_tavern_save:
            merged["attribute_source"] = "custom"
            if "attributes" not in raw:
                merged.pop("attributes", None)
        if isinstance(raw.get("attributes"), dict):
            merged["attributes"] = {k: _clean_int(raw["attributes"][k]) for k in FIVE_ATTR_KEYS if k in raw["attributes"]}
        if isinstance(raw.get("resources"), dict):
            merged["resources"] = deepcopy(raw["resources"])
        if isinstance(raw.get("statuses"), list):
            merged["statuses"] = deepcopy(raw["statuses"])
        if "start_location" in raw:
            merged["start_location"] = _clean_str(raw.get("start_location"))
        if "level" in raw:
            merged["level"] = _clean_int(raw.get("level"), 1, minimum=1, maximum=25)
        if "talent_level" in raw:
            tl = _clean_str(raw.get("talent_level"), "出众")
            merged["talent_level"] = tl if tl in VALID_TALENT_LEVELS else "出众"
        if "base_points" in raw and isinstance(raw["base_points"], dict):
            merged["base_points"] = _normalize_points({**merged["base_points"], **raw["base_points"]}, default_base)
        if "attribute_points" in raw and isinstance(raw["attribute_points"], dict):
            merged["attribute_points"] = _normalize_points(
                {**merged["attribute_points"], **raw["attribute_points"]}, default_attr
            )
        if "reincarnation_points" in raw:
            merged["reincarnation_points"] = _clean_int(raw.get("reincarnation_points"), 1000)
        if "destiny_points" in raw:
            merged["destiny_points"] = _clean_int(raw.get("destiny_points"), 0, minimum=0)
        if "money" in raw:
            merged["money"] = _clean_int(raw.get("money"), 0, minimum=0)
        for list_key in ("equipments", "items", "assets", "skills", "ascensions", "partners"):
            if list_key in raw:
                val = raw.get(list_key)
                merged[list_key] = [deepcopy(item) for item in val if isinstance(item, dict)] if isinstance(val, list) else []
        if "custom_injection_settings" in raw and isinstance(raw["custom_injection_settings"], dict):
            inj = dict(merged["custom_injection_settings"])
            for k in INJECTION_KEYS:
                if k in raw["custom_injection_settings"]:
                    inj[k] = bool(raw["custom_injection_settings"][k])
            merged["custom_injection_settings"] = inj

    merged["level"] = _clean_int(merged.get("level"), 1, minimum=1, maximum=25)
    if merged["talent_level"] not in VALID_TALENT_LEVELS:
        merged["talent_level"] = "出众"
    merged["base_points"] = _normalize_points(merged.get("base_points"), default_base)
    merged["attribute_points"] = _normalize_points(merged.get("attribute_points"), default_attr)
    if merged.get("attribute_source") == "tavern_save":
        merged.pop("base_points", None)
        merged.pop("attribute_points", None)
    inj_final = {}
    raw_inj = merged.get("custom_injection_settings") if isinstance(merged.get("custom_injection_settings"), dict) else {}
    for k in INJECTION_KEYS:
        inj_final[k] = bool(raw_inj.get(k, True))
    merged["custom_injection_settings"] = inj_final
    for list_key in ("equipments", "items", "assets", "skills", "ascensions", "partners"):
        if not isinstance(merged.get(list_key), list):
            merged[list_key] = []
    return merged


def normalize_protagonist_payload(
    data: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """严格规范化主控档案结构；支持基于 existing 做局部深度合并，且完整透传 WO-26 四项预留字段。"""
    if not isinstance(data, dict):
        raise ValueError("主控档案提交内容必须为 JSON 对象。")

    is_new = existing is None
    now = _now_iso()
    base = deepcopy(existing) if isinstance(existing, dict) else {}

    # ID 校验与生成
    if is_new:
        raw_id = _clean_str(data.get("protagonist_id"))
        if raw_id:
            if not _PROTAGONIST_ID_RE.fullmatch(raw_id):
                raise ValueError("protagonist_id 格式须为 pro_<8-20位字母数字下划线连字符>。")
            protagonist_id = raw_id
        else:
            protagonist_id = f"pro_{sha256_text(_new_id('pro') + now)[:12]}"
    else:
        protagonist_id = str(base["protagonist_id"])

    # 名称必填
    if "name" in data:
        name = _clean_str(data.get("name"))
    else:
        name = _clean_str(base.get("name"))
    if not name:
        raise ValueError("主控姓名不能为空。")

    epithet = _clean_str(data["epithet"]) if "epithet" in data else _clean_str(base.get("epithet"))

    status = _clean_str(data["status"], "drafting") if "status" in data else _clean_str(base.get("status"), "drafting")
    if status not in VALID_STATUSES:
        raise ValueError(f"不支持的档案状态「{status}」，可选：{', '.join(VALID_STATUSES)}")

    old_level = (base.get("custom_start") or {}).get("level", 1) if isinstance(base.get("custom_start"), dict) else 1
    custom_start = _normalize_custom_start(data.get("custom_start"), base.get("custom_start"))

    # life_tier 推算与覆盖逻辑
    if "life_tier" in data and data.get("life_tier") is not None:
        life_tier = _clean_int(data.get("life_tier"), level_to_life_tier(custom_start["level"]), minimum=1, maximum=7)
    elif is_new:
        life_tier = level_to_life_tier(custom_start["level"])
    else:
        prev_tier = _clean_int(base.get("life_tier"), level_to_life_tier(old_level), minimum=1, maximum=7)
        if custom_start["level"] != old_level and prev_tier == level_to_life_tier(old_level):
            life_tier = level_to_life_tier(custom_start["level"])
        else:
            life_tier = prev_tier

    portrait = _normalize_portrait(data.get("portrait"), base.get("portrait"))
    persona = _normalize_persona(data.get("persona"), base.get("persona"), is_new=is_new)
    opening = _normalize_opening(data.get("opening"), base.get("opening"))

    if "causal_web" in data:
        causal_web = _normalize_causal_web(data.get("causal_web"))
    else:
        causal_web = _normalize_causal_web(base.get("causal_web"))

    if "causal_ignored" in data:
        causal_ignored = _normalize_causal_ignored(data.get("causal_ignored"))
    else:
        causal_ignored = _normalize_causal_ignored(base.get("causal_ignored"))

    # WO-26 预留四字段严格原样透传（绝不丢失未知子键）
    reserved: dict[str, list[Any]] = {}
    for field in _ARCHIVE_LIST_FIELDS:
        if field in data:
            val = data.get(field)
            if val is None:
                reserved[field] = []
            elif isinstance(val, list):
                reserved[field] = deepcopy(val)
            else:
                raise ValueError(f"预留字段 {field} 必须为列表。")
        else:
            prev_val = base.get(field)
            reserved[field] = deepcopy(prev_val) if isinstance(prev_val, list) else []

    out: dict[str, Any] = {
        "schema_version": "1.0",
        "protagonist_id": protagonist_id,
        "name": name,
        "epithet": epithet,
        "life_tier": life_tier,
        "status": status,
        "portrait": portrait,
        "revision": _clean_int(base.get("revision"), 0, minimum=0),
        "version_label": _clean_str(base.get("version_label"), "v1.0"),
        "versions": deepcopy(base.get("versions")) if isinstance(base.get("versions"), list) else [],
        "created_at": _clean_str(base.get("created_at"), now),
        "updated_at": _clean_str(base.get("updated_at"), now),
        "persona": persona,
        "opening": opening,
        "custom_start": custom_start,
        "causal_web": causal_web,
        "causal_ignored": causal_ignored,
        **reserved,
    }
    if isinstance(base.get("_operations"), dict):
        out["_operations"] = deepcopy(base["_operations"])
    return out
