"""同一套战斗协议即时检查展板卡片及档案修订。"""

from __future__ import annotations

import math
import re
import subprocess
from typing import Any

from src.protocol.auditor import (ABSOLUTE_WORD_RE, COST_NUM_RE, DAMAGE_SUBTYPES, DIRECT_ATTR_RE,
                      DRAWBACK_P3_RE, ENEMY_DEBUFF_TRIGGER_RE, POWER_TAG_RE, PURE_MODIFIER_CLAUSE_RE,
                      SAVE_FORMULA_RE, _effective_quality_cap)
from src.domain.character.build_fields import (GROUP_KEYS, authored_build_fields, battle_style, build_group,
                                              extract_inscription, named_rows, normalize_ascension_entries,
                                              normalize_named, split_bracket_tags)
from src.protocol.rules_baseline import QUALITY_ORDER, SHORT_TO_FULL_QUALITY, TIER_ORDER, law_cost_details
from src.core.scanner import extract_life_tier_and_race, extract_prose_abilities, infer_element_subtype, invoke_node_ejs_parser

_LEVEL_ORDER = {"green": 0, "exempted": 1, "yellow": 2, "red": 3}
_TIER_RE = re.compile(r"(?:第\s*)?([1-7一二三四五六七])\s*(?:层级|阶)?(?:[_（(\s].*)?")
_DAMAGE_FIELD_RE = re.compile(r"(?:伤害类型|伤害大类)\s*[:：=]\s*([^；;。\n，,]+)")
_TYPED_DAMAGE_RE = re.compile(r"(?:造成|受到|承受|追加)\s*(?:额外)?\s*\d+(?:\.\d+)?\s*(?:点\s*)?(?:的\s*)?([\u4e00-\u9fff]{1,12})伤害")
_DAMAGE_MODIFIERS = r"持续|额外|固定|范围|溅射|反射|附加|混合|普通|最终|类型|\s|的"
_DAMAGE_MODIFIER_RE = re.compile(_DAMAGE_MODIFIERS)
_PROSE_DAMAGE_SUBTYPE_RE = re.compile(rf"(?:{DAMAGE_SUBTYPES})(?:{_DAMAGE_MODIFIERS})*伤害")
_DISTANCE_LABEL_RE = re.compile(r"(?<![超视])(?P<label>超视距|超距|贴身|近程|中程|远程)(?:\s*[(（]\s*(?P<lo>-?\d+(?:\.\d+)?)\s*(?:[~～—–-]\s*(?P<hi>-?\d+(?:\.\d+)?|∞)|(?P<up>\+))?\s*[)）])?")
_DISTANCE_VALUE_RE = re.compile(r"(?:有效距离|距离|射程|半径|范围)\s*[:：=为]?\s*(?:≥\s*)?(\d+(?:\.\d+)?)(?![\d.%％])\s*(?:[~～—–-]\s*(\d+(?:\.\d+)?|∞))?")
_MOVE_RE = re.compile(r"位移\s*[:：]\s*(\d+(?:\.\d+)?)")
_RANGE_RE = re.compile(r"\bAoE\b|范围(?:技|攻击|伤害|[:：(（\]]|$)|所有敌方|半径\s*\d+", re.I | re.M)
_TARGET_FILTER_RE = re.compile(r"友伤|敌我|友军|友方|盟友|仅(?:影响|命中|作用于|对)?敌|(?:只|仅)选敌|[（(]\s*(?:敌方|环境|所有)\s*[)）]")
_EJS_COMBAT_RE = re.compile(r'''\b(?:skillObj|elementObj|gearObj|bagObj|houseObj|statusObj)\b|["'](?:技能|装备|道具|背包|资产|状态效果|登神长阶)["']''')
_EJS_TAG_RE = re.compile(r"<%[\s\S]*?%>")
_COMBAT_HEADER_RE = re.compile(
    r"^战斗|^(?:技能|主动技能|被动技能|技能面板|装备|持有装备|武器|防具|饰品|要素|权能|法则|神位|登神长阶|战斗构筑|战斗技能|战斗装备|战斗机制)$"
)
_EQUIPMENT_HEADER_RE = re.compile(r"^(?:装备|持有装备|武器|防具|饰品|战斗装备)$")
_COMBAT_LINE_RE = re.compile(r"战斗机制|战斗技能|技能面板|(?:使用|主动|被动)效果|(?:技能|装备|要素|权能|法则|威力|品质|消耗|范围|战阵需求|铭文)\s*[:：]|[力敏智体精]检定|(?:物理|能量|精神|真实)伤害")
_MAIN_POWER_RE = re.compile(r"(?<!额外)威力\s*[:：]\s*(\d+(?:\.\d+)?)")
_FORMATION_NEED_COUNT_RE = re.compile(
    r"战阵需求\s*[:：]?\s*(?:至少|不少于|≥|>=)?\s*(\d+)\s*(?:名|人|个)?|至少\s*(\d+)\s*名(?:存活)?成员"
)
_FORMATION_EXTRA_POWER_RE = re.compile(r"每人额外威力\s*(?:为|[:：=])?\s*(\d+(?:\.\d+)?)")
_INSCRIPTION_INLINE_RE = re.compile(r"\[\s*铭文\s*[:：]\s*([^\]]+)\]")
_LATIN_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-ž]+(?:'[A-Za-z]+)?")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_DEFAULT_PERSONALITY_CODE_RE = re.compile(
    r"\b(?:Rc|Rr|Rh|Rf)(?:Eu|Ed|Et|Ep)(?:Ap|Ac|Ai|Aw)(?:Cp|Cr|Ct|Cm)(?:Pf|Pw|Pv|Ps)-(?:Sk|Sm|Sf)\b"
)
_SLASH_DISTANCE_BLOCK_RE = re.compile(
    r"(?:有效距离|单体\s*/\s*范围|范围)\s*[:：]\s*([^\]\n]+)"
)
_MARKDOWN_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_ASCENSION_EFFECT_RE = re.compile(r"^\s*(?:[-*+]\s*)?(?:\*\*|__)?((?:主动|被动)(?:[·・]?[\u4e00-\u9fff]+)?)(?:\*\*|__)?\s*[:：]\s*([^\n]+)", re.M)
_POWER_SECTION_HEAD_RE = re.compile(
    r"^\s*(?:[-*+]\s*)?(?:\*\*|__)?(?P<kind>常驻继承|被动继承|常驻被动|常驻|被动|主动)"
    r"(?:[·・\-—\s]?[^\n:：]{0,28})?(?:\*\*|__)?\s*[:：]\s*(?P<body>.*)$"
)
_COST_NEGATION_RE = re.compile(r"(?:免|无需|不必|不消耗|不占(?:用)?)\s*(?:\d+\s*(?:个|次)?\s*)?(?:[\[【]\s*)?(?:攻击|动作|MP|SP)|(?:零|无)消耗|消耗\s*[:：]\s*无", re.I)
_COST_CLAUSE_RE = re.compile(r"(?:消耗|花费|耗费|支付|占用|代价)\s*[:：]?.*")
_ASCENSION_TYPES = {"element": "要素", "power": "权能", "law": "法则", "divinity": "神位", "domain": "神国"}
_ASCENSION_KINDS = {label: kind for kind, label in _ASCENSION_TYPES.items()}
_ASCENSION_ALIASES = {**_ASCENSION_KINDS, **{kind: kind for kind in _ASCENSION_TYPES}}
_COVER_CARD_KINDS = {"skill", "equipment", *_ASCENSION_TYPES}
_ASCENSION_TIER_HINT = "4 阶用要素，5 阶用权能，6 阶才用法则。"
_SHARED_SAVE_RE = re.compile(r"(?:所有|下列|各项|统一)[^。；;\n]{0,25}(?:豁免|对抗|检定)")
_COMBAT_CONTEXT_RE = re.compile(r"技能|招式|战斗|攻击|目标|护盾|战技|法则|主动|被动")
_PANEL_ATTRS = dict(zip("力敏体智精", ("力量", "敏捷", "体质", "智力", "精神")))
_ATTR_ALIASES = dict(zip(_PANEL_ATTRS, ("strength", "agility", "constitution", "intelligence", "spirit")))
_PANEL_RESOURCES = {"HP": "生命值", "MP": "法力值", "SP": "体力值"}
_PANEL_FIELD_RE = re.compile(r"^\s*(?:[-*+]\s*)?(?:\*\*|__)?([\w/]+?)(?:\*\*|__)?\s*[:：]\s*(?:\*\*|__)?(.*)$")
_PANEL_ATTR_RE = re.compile(r"(\d+)\s*\+\s*(\d+)\s*\+\s*(\d+)\s*=\s*(\d+)")
_PANEL_LEVEL_RE = re.compile(r"(?:Lv\.?\s*)?(\d+)(?:\s*级)?", re.I)
_PANEL_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:m|米)?", re.I)
_EMPTY_ASCENSION = {"无", "无登神", "暂无", "未获得", "—", "NONE", "{}", "[]"}
_DEFAULT_EXCEPTION_NOTES = frozenset({"玩家已在网页直接豁免", "网页一键豁免"})


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _tier(value: Any) -> int | None:
    if type(value) is int and 1 <= value <= 7:
        return value
    match = _TIER_RE.fullmatch(_string(value))
    return (TIER_ORDER.get(match[1]) or int(match[1])) if match else None


def role_tier(dossier: dict | None) -> int | None:
    if not isinstance(dossier, dict):
        return None
    for source in (dossier, dossier.get("structured_draft"), dossier.get("viewerProfile")):
        if not isinstance(source, dict):
            continue
        for key in ("lifeTier", "life_tier", "tier", "生命层级"):
            if tier := _tier(source.get(key)):
                return tier
    structured = dossier.get("structured_draft") or {}
    if isinstance(structured, dict) and (tier := role_tier(structured.get("viewerProfile"))):
        return tier
    return extract_life_tier_and_race(_string(dossier.get("formal_markdown")))[0]


def _finding(rule_id: str, level: str, reason: str, hint: str) -> dict:
    return {"rule_id": rule_id, "level": level, "reason": reason, "hint": hint}


def _effects(card: dict) -> dict[str, str]:
    raw = card.get("effects") if card.get("kind") in _ASCENSION_TYPES and card.get("effects") else card.get("effectsList") or card.get("effects")
    if isinstance(raw, dict):
        return {str(name): value for name, value in raw.items() if isinstance(value, str) and name != "描述"}
    if isinstance(raw, list):
        return {_string(row.get("name") or row.get("key")) or str(index): _string(row.get("text") or row.get("val"))
                for index, row in enumerate(raw) if isinstance(row, dict)}
    if isinstance(raw, str):
        return {"效果": raw}
    return {}


def _cost(card: dict) -> str:
    return _string(card.get("costText") or card.get("cost"))


def _tags(card: dict) -> str:
    tags = card.get("tagsList") or card.get("tags")
    return "\n".join(_string(tag) for tag in tags) if isinstance(tags, list) else _string(tags)


def _damages(card: dict, text: str, allowed: list[str]) -> str | None:
    if not allowed:
        return None
    value = card.get("damageType") or card.get("damageTypes")
    supplied = value if isinstance(value, list) else [_string(value)]
    supplied = [*supplied, *_DAMAGE_FIELD_RE.findall(text)]
    for written in supplied:
        for part in re.split(r"[/／、+＋|&和与]", _string(written)):
            raw_category = re.sub(r"[\W\d]+$", "", part).strip().removesuffix("伤害")
            category = _DAMAGE_MODIFIER_RE.sub("", raw_category)
            if category and not any(item in category for item in allowed):
                return raw_category
    for match in _TYPED_DAMAGE_RE.finditer(text):
        category = _DAMAGE_MODIFIER_RE.sub("", match[1])
        if category and not any(item in category for item in allowed):
            return match[1]
    for match in _PROSE_DAMAGE_SUBTYPE_RE.finditer(text):
        preceding = re.search(r"[\u4e00-\u9fff\s]{1,16}$", text[:match.start()])
        prefix = _DAMAGE_MODIFIER_RE.sub("", preceding[0]) if preceding else ""
        if not any(prefix.endswith(item) for item in allowed):
            return match[0]
    return None


def _damage_finding(card: dict, text: str, baseline: dict) -> dict | None:
    if damage := _damages(card, text, baseline.get("damage_major_categories") or []):
        return _finding("A-04-DAMAGE-CATEGORY", "red", f"「{damage}」缺少物理、能量、精神或真实伤害的大类。",
                        "保留伤害的原名与表现，补上结算大类，例如火焰能量伤害。")
    return None


def _text_findings(card: dict, text: str, descriptions: list[str], effects: dict[str, str], baseline: dict) -> list[dict]:
    findings = []
    if baseline.get("hard_caps", {}).get("forbid_direct_five_attr_mod", True) and (match := DIRECT_ATTR_RE.search(text)):
        findings.append(_finding("A-01-DIRECT-ATTR-MOD", "red", f"「{match[0]}」直接改了基础五维。",
                                 "保留强化或压制效果，改成限定时机的属性检定修正，或写成可对抗的状态。"))
    if (baseline.get("hard_caps", {}).get("require_save_formula_on_enemy_effect", True)
            and not any(_SHARED_SAVE_RE.search(value) for value in descriptions)):
        for label, segment in [("卡面", "\n".join(descriptions)), *effects.items()]:
            if SAVE_FORMULA_RE.search(segment):
                continue
            if any(ENEMY_DEBUFF_TRIGGER_RE.search(clause) and not PURE_MODIFIER_CLAUSE_RE.search(clause)
                   for clause in re.split(r"[；;。\n]", segment)):
                findings.append(_finding("C-01-NO-SAVE-CHECK", "red", f"「{label}」对敌减益或控制缺少对抗、豁免或检定。",
                                         "保留原有控制与叠层，让目标用明确属性对抗，写清成功与失败各发生什么。"))
    if match := ABSOLUTE_WORD_RE.search(text):
        findings.append(_finding("D-03-ABSOLUTE-WORDING", "red", f"「{match[0]}」没有留下反制机会。",
                                 "保留效果主题，写清同阶如何对抗、高阶如何破解，或增加触发条件。"))
    if finding := _damage_finding(card, text, baseline):
        findings.append(finding)
    return findings


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(value) else None
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", _string(value)):
        number = float(value)
        return number if math.isfinite(number) else None
    return None


def _panel_text(content: str) -> dict:
    """读取完整正文里公开的固定面板声明，忽略 EJS 和无法确定的动态值。"""
    prose = _EJS_TAG_RE.sub(lambda match: "\n" * match[0].count("\n"), content)
    values: dict[str, set[str]] = {}
    for line in prose.splitlines():
        if match := _PANEL_FIELD_RE.fullmatch(line):
            value = match[2].split("#", 1)[0].strip().strip("*_")
            if value:
                values.setdefault(match[1], set()).add(value)
    fields = {key: next(iter(options)) for key, options in values.items() if len(options) == 1}
    tier_text = fields.get("生命层级") or fields.get("初始生命层级") or ""
    level = fields.get("等级") or fields.get("初始等级")
    if not level and (match := re.search(r"\bLv\.?\s*(\d+)", tier_text, re.I)):
        level = match[1]
    attributes = {}
    for short, label in _PANEL_ATTRS.items():
        if label in fields:
            attributes[short] = fields[label]
        elif short in fields:
            attributes[short] = fields[short]
    if not attributes and (match := re.search(r"力/敏/体/智/精为\[(\d+(?:\s*,\s*\d+){4})\]", prose)):
        attributes = dict(zip(_PANEL_ATTRS, match[1].split(",")))
    resources = {key: fields.get(f"基础{key}") or fields.get(key) or fields.get(f"{key}上限")
                 or fields.get(f"{label}上限") or fields.get(label) for key, label in _PANEL_RESOURCES.items()}
    if match := re.search(r"^[ \t]*人形HP=.*?；基础HP=(\d+)[，；][^；\n]+；MP=[^；\n]*=(\d+)；SP=[^。\n]*=(\d+)(?=。|$)", prose, re.M):
        written = {"HP": {"base": match[1]}, "MP": match[2], "SP": match[3]}
        resources = {key: value or written[key] for key, value in resources.items()}
    domain = fields.get("神国")
    if not domain and (match := re.search(r"^([ \t]*)神国\s*[:：][ \t]*\n\1[ \t]+名称\s*[:：][ \t]*(\S[^\n]*)", prose, re.M)):
        domain = match[2]
    return {"level": level, "lifeTier": tier_text or None, "attributes": attributes, "resources": resources,
            "bodyLength": fields.get("体长") or fields.get("BL"), "beastCoefficient": fields.get("巨兽系数") or fields.get("MC"),
            "summonCount": fields.get("初始召唤总数") or fields.get("N_s"), "神国": _present_name(domain),
            "divinityStage": fields.get("神祇阶段") or fields.get("登神阶段")}


def _present_name(value: object) -> str:
    name = _string((value.get("名称") or value.get("name")) if isinstance(value, dict) else value).strip("\"'")
    return "" if name in _EMPTY_ASCENSION else name


def _field_map(data: object, value_field: str | None = None) -> dict:
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        return {row["label"]: row.get(value_field) if value_field else row for row in data if isinstance(row, dict)
                and isinstance(row.get("label"), str)}
    return {}


def _panel_data(data: dict | None) -> dict:
    if not isinstance(data, dict):
        return {}
    panel = data.get("面板") or data.get("panel")
    if isinstance(panel, dict):
        data = {**panel, **data}
    stats = _field_map(data.get("attributes") or data.get("属性") or data.get("五维属性") or data.get("stats"), "value")
    attributes = {short: stats.get(label, stats.get(short, stats.get(_ATTR_ALIASES[short])))
                  for short, label in _PANEL_ATTRS.items()}
    details = _field_map(data.get("attributeDetails"), "value")
    for key, expression in details.items():
        if key in attributes and (match := _PANEL_ATTR_RE.fullmatch(_string(expression))):
            if attributes[key] is None or _number(attributes[key]) == int(match[4]):
                attributes[key] = expression
    resources = _field_map(data.get("resources") or data.get("资源"))
    return {"level": data.get("level") or data.get("等级"), "lifeTier": role_tier(data),
            "attributes": {key: value for key, value in attributes.items() if value is not None},
            "resources": {key: resources.get(key, resources.get(label, data.get(label, data.get(key))))
                          for key, label in _PANEL_RESOURCES.items()},
            "bodyLength": data.get("bodyLength") or data.get("体长") or data.get("BL"),
            "beastCoefficient": data.get("beastCoefficient") or data.get("巨兽系数") or data.get("MC"),
            "summonCount": data.get("summonCount") or data.get("初始召唤总数") or data.get("N_s"),
            "神国": _present_name(data.get("domainName") or data.get("神国")) or None,
            "divinityStage": data.get("divinityStage") or data.get("神祇阶段")}


def _panel_level(panel: dict) -> int | None:
    match = _PANEL_LEVEL_RE.fullmatch(str(panel.get("level")).strip())
    return int(match[1]) if match else None


def _panel_tier(level: int | None, baseline: dict) -> int | None:
    return next((int(tier) for tier, (lo, hi) in (baseline.get("tier_levels") or {}).items()
                 if level is not None and lo <= level <= hi), None)


def _resource_base(raw: object) -> tuple[float | None, bool]:
    if isinstance(raw, dict):
        limit = raw.get("上限", raw)
        if isinstance(limit, dict):
            base = _number(limit.get("_基础", limit.get("base")))
            if base is not None:
                return base, True
            total = _number(limit.get("max") if "max" in limit else limit.get("total"))
            extra = _number(limit.get("额外", limit.get("extra")))
            return (total - extra, True) if total is not None and extra is not None else (total, False)
        return _number(limit), False
    if (match := re.fullmatch(r"(?:\d+(?:\.\d+)?\s*/\s*)?(\d+(?:\.\d+)?)", _string(raw))):
        return _number(match[1]), False
    return _number(raw), False


def _attribute_values(panel: dict) -> tuple[dict, dict]:
    attributes, details = {}, {}
    for key, raw in panel.get("attributes", {}).items():
        if match := _PANEL_ATTR_RE.fullmatch(_string(raw)):
            details[key] = tuple(map(int, match.groups()[:3]))
            attributes[key] = int(match[4])
        elif (value := _number(raw)) is not None:
            attributes[key] = value
    return attributes, details


def _attribute_finding(attributes: dict, details: dict, rules: dict, level: int, tier: int,
                       *, hard_max: int | None = None, npc_max: int | None = None) -> dict | None:
    tier_points = tier - rules["tier_offset"]
    allocation = level - rules["level_offset"]
    low, high = rules["base"]
    total_low, total_high = rules["base_total"]
    fixed = len(_PANEL_ATTRS) * tier_points + allocation
    total = sum(attributes.values())
    budget = f"五维总和 = 天赋总和({total_low}–{total_high}) + 5×{tier_points} + {allocation}，上限 {total_high + fixed}"
    invalid = [f"{_PANEL_ATTRS[key]} {value:g}" for key, value in attributes.items()
               if not (low + tier_points <= value <= min(high + tier_points + allocation,
                                                        hard_max if hard_max is not None else math.inf,
                                                        npc_max if npc_max is not None else math.inf))
               or not float(value).is_integer()]
    invalid.extend(f"{_PANEL_ATTRS[key]}分项 {base}+{step}+{points}={attributes[key]:g}"
                   for key, (base, step, points) in details.items()
                   if not (low <= base <= high and step == tier_points and 0 <= points <= allocation
                           and base + step + points == attributes[key]))
    if len(details) == len(_PANEL_ATTRS) and (
        not total_low <= sum(row[0] for row in details.values()) <= total_high
        or sum(row[2] for row in details.values()) != allocation
    ):
        invalid.append(f"天赋合计 {sum(row[0] for row in details.values())}、等级分配合计 {sum(row[2] for row in details.values())}")
    full = len(attributes) == len(_PANEL_ATTRS)
    # With totals alone, check whether enough level points could have been allocated to all five values.
    minimum_allocation = sum(max(0, value - tier_points - high) for value in attributes.values())
    if minimum_allocation > allocation:
        invalid.append(f"至少需分配 {minimum_allocation:g} 点，只有 {allocation} 点")
    if (full and not total_low + fixed <= total <= total_high + fixed) or invalid:
        reason = f"五维总和 {total:g} 超出守恒规则。" if not invalid else f"{'、'.join(invalid)}超出五维守恒规则。"
        return _finding("CORE-ATTRIBUTE-BUDGET", "red", reason,
                        f"{budget}；单项为天赋({low}–{high}) + {tier_points} + 该项等级分配。")
    return None


def _resource_findings(panel: dict, attributes: dict, formulas: dict, multipliers: dict, tier: int) -> tuple[list[str], list[dict]]:
    checked, findings = [], []
    mc = _number(panel.get("beastCoefficient"))
    beast = multipliers.get("beast")
    raw_length = panel.get("bodyLength")
    length = _PANEL_SIZE_RE.fullmatch(str(raw_length).strip())
    if length and beast and beast["threshold_m"] > 0 and float(length[1]) > 0:
        threshold = beast["threshold_m"]
        mc = beast["small"] if float(length[1]) < threshold else beast["large_offset"] + math.floor(math.log2(float(length[1]) / threshold))
    raw_count = panel.get("summonCount")
    summon_count = _number(raw_count)
    if raw_count is not None and (summon_count is None or summon_count < 1 or not summon_count.is_integer()):
        return checked, findings
    for resource, formula in formulas.items():
        group = "HP" if resource == "HP" else "MP/SP"
        multiplier = (multipliers.get(group) or {}).get(str(tier))
        actual, explicit_base = _resource_base(panel.get("resources", {}).get(resource))
        if multiplier is None or actual is None or (resource == "HP" and raw_length is not None and mc is None):
            continue
        divisor = summon_count if group in multipliers.get("summon_divisors", ()) and summon_count else 1
        factor = mc if resource == "HP" and mc is not None and mc >= 1 else 1
        if not all(key in attributes for key in formula["attributes"]) or (
                formula["add_attribute_total"] and len(attributes) != len(_PANEL_ATTRS)):
            continue
        base = sum(attributes[key] for key in formula["attributes"]) * formula["scale"] * multiplier / divisor
        bonus = sum(attributes.values()) if formula["add_attribute_total"] else 0
        expected = base * factor + bonus
        # 酒馆可把变形 HP 差额记到「额外」，显式基础项仍使用常态乘数。
        candidates = (expected, base + bonus) if explicit_base and factor > 1 else (expected,)
        checked.append(resource)
        deviation = min(abs(actual - candidate) for candidate in candidates)
        if deviation > 1:
            attr_text = "+".join(f"{key}{attributes[key]:g}" for key in formula["attributes"])
            expression = f"({attr_text})×{formula['scale']}×{multiplier:g}"
            expression += f"×{factor:g}" if factor != 1 else ""
            expression += f"÷{divisor:g}" if divisor != 1 else ""
            expression += f"+五维总和{bonus:g}" if formula["add_attribute_total"] else ""
            # A reported maximum may incorporate upper-limit modifiers; only the explicit base or
            # authored base-value shorthand establishes an exact input to this calculation.
            raw = panel["resources"][resource]
            severity = "yellow" if isinstance(raw, dict) and not explicit_base else "red"
            findings.append(_finding("CORE-RESOURCE-FORMULA", severity, f"{resource}面板值 {actual:g} 与公式结果 {expected:g} 有偏差。",
                                     f"{resource} = {expression} = {expected:g}；装备与形态的额外上限单列。"))
    return checked, findings


def _resource_amounts(card: dict) -> dict[str, float]:
    amounts = {}
    for left, right, prefix, amount in COST_NUM_RE.findall(_cost(card)):
        resource = (right or prefix).upper()
        if resource in {"MP", "SP", "HP"}:
            amounts[resource] = amounts.get(resource, 0) + float(left or amount)
    if isinstance(card.get("costs"), list):
        for item in card["costs"]:
            if isinstance(item, dict) and (resource := _string(item.get("resource")).upper()) in {"MP", "SP", "HP"}:
                value = _number(item.get("amount"))
                if value is not None and resource not in amounts:
                    amounts[resource] = value
    return amounts


def _range_finding(rule_id: str, label: str, value: float, limit: list | tuple, quality: str,
                   remedy: str, *, allow_lower: bool = False, conditional: bool = False, headroom: float = 1) -> dict | None:
    lo, hi = limit
    if value > hi or (value < lo and not allow_lower):
        return _finding(rule_id, "yellow" if conditional and hi < value <= hi * headroom else "red",
                        f"{label} {value:g} 超出{quality}常规区间 {lo:g}–{hi:g}。", remedy)
    if hi > 0 and value >= hi * .9:
        return _finding(rule_id, "yellow", f"{label} {value:g} 已贴近{quality}上限 {hi:g}。", remedy)
    return None


def _low_quality_plan(cards: list[dict], baseline: dict) -> str | None:
    quality_indexes = {quality: index for index, quality in enumerate(QUALITY_ORDER)}
    qualities = [_string(card.get("quality")) for card in cards]
    if qualities and all(quality in quality_indexes for quality in qualities):
        highest = max(qualities, key=quality_indexes.__getitem__)
        third_tier_quality = (baseline.get("tier_qualities") or {}).get("3", "稀有")
        if quality_indexes[highest] <= quality_indexes.get(third_tier_quality, quality_indexes["稀有"]):
            return highest
    return None


def _distance_findings(text: str, quality: str, baseline: dict) -> list[dict]:
    layers = baseline.get("distance_layers") or {}
    if not layers:
        return []
    findings: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()

    def _push(item: dict) -> None:
        k = (item["rule_id"], item["reason"])
        if k not in seen_keys:
            seen_keys.add(k)
            findings.append(item)

    limit_quality = baseline.get("distance_restricted_quality")
    extended_names = {name for name, (_, upper) in layers.items() if upper is None}
    restrict_extended = (
        quality in QUALITY_ORDER
        and limit_quality in QUALITY_ORDER
        and QUALITY_ORDER.index(quality) <= QUALITY_ORDER.index(limit_quality)
        and bool(extended_names)
    )
    cutoff = min(layers[name][0] for name in extended_names) if extended_names else None

    def _check_segment(segment: str) -> None:
        seg_labels = list(_DISTANCE_LABEL_RE.finditer(segment))
        for match in seg_labels:
            name = match["label"]
            if name not in layers or match["lo"] is None:
                continue
            lower, upper = layers[name]
            lo = float(match["lo"])
            hi = (math.inf if match["hi"] == "∞" or match["up"]
                  else float(match["hi"] or match["lo"]))
            if lo >= lower and hi >= lo and (upper is None or hi <= upper):
                continue
            allowed = f"{lower}+" if upper is None else (f"{lower}–{upper}" if upper != lower else str(lower))
            matching_layer = next((layer for layer, (start, end) in layers.items()
                                   if start <= lo <= hi and (end is None or hi <= end)), None)
            hint = f"按协议把{name}写成 {allowed}。"
            if matching_layer:
                hint = f"若保留这个距离，请把层次改为{matching_layer}。"
            _push(_finding("A-DISTANCE-LAYER", "red", f"「{match[0]}」的数字不在{name}的 {allowed} 范围。", hint))
        if restrict_extended and cutoff is not None:
            extended_label = next((match[0] for match in seg_labels if match["label"] in extended_names
                                   or any(value and (value == "∞" or float(value) >= cutoff)
                                          for value in (match["lo"], match["hi"]))), None)
            extended_value = next((match[0] for match in _DISTANCE_VALUE_RE.finditer(segment)
                                   if any(value and (value == "∞" or float(value) >= cutoff) for value in match.groups())), None)
            if not extended_label and not extended_value:
                bare_num = re.search(r"(?<![a-z\d_.%％])(\d+(?:\.\d+)?)(?![\d.%％])", segment)
                if bare_num and float(bare_num.group(1)) >= cutoff and re.fullmatch(r"[\s\d.~～—–+∞()（）-]+", segment):
                    extended_value = segment.strip()
            if evidence := extended_label or extended_value:
                _push(_finding("A-DISTANCE-QUALITY-CAP", "red", f"「{evidence}」是超距，{quality}技能禁止使用。",
                               f"保留用途，把技能的有效距离和范围收回 {cutoff - 1} 以内。"))

    # 先按斜杠拆段检查多独立目标距离表达式（如 `[有效距离: 贴身(0)/中程(4)]`、`[单体/范围: 近程(2)+圆(敌方)]`）
    for blk in _SLASH_DISTANCE_BLOCK_RE.finditer(text):
        raw_expr = blk.group(1)
        if "/" in raw_expr or "／" in raw_expr:
            for seg in re.split(r"[/／]", raw_expr):
                if seg.strip():
                    _check_segment(seg.strip())

    # 全文距离标签与数值核对（_push 自动去重）
    labels = list(_DISTANCE_LABEL_RE.finditer(text))
    for match in labels:
        name = match["label"]
        if name not in layers or match["lo"] is None:
            continue
        lower, upper = layers[name]
        lo = float(match["lo"])
        hi = (math.inf if match["hi"] == "∞" or match["up"]
              else float(match["hi"] or match["lo"]))
        if lo >= lower and hi >= lo and (upper is None or hi <= upper):
            continue
        allowed = f"{lower}+" if upper is None else (f"{lower}–{upper}" if upper != lower else str(lower))
        matching_layer = next((layer for layer, (start, end) in layers.items()
                               if start <= lo <= hi and (end is None or hi <= end)), None)
        hint = f"按协议把{name}写成 {allowed}。"
        if matching_layer:
            hint = f"若保留这个距离，请把层次改为{matching_layer}。"
        _push(_finding("A-DISTANCE-LAYER", "red", f"「{match[0]}」的数字不在{name}的 {allowed} 范围。", hint))
    if restrict_extended and cutoff is not None:
        extended_label = next((match[0] for match in labels if match["label"] in extended_names
                               or any(value and (value == "∞" or float(value) >= cutoff)
                                      for value in (match["lo"], match["hi"]))), None)
        extended_value = next((match[0] for match in _DISTANCE_VALUE_RE.finditer(text)
                               if any(value and (value == "∞" or float(value) >= cutoff) for value in match.groups())), None)
        if evidence := extended_label or extended_value:
            _push(_finding("A-DISTANCE-QUALITY-CAP", "red", f"「{evidence}」是超距，{quality}技能禁止使用。",
                           f"保留用途，把技能的有效距离和范围收回 {cutoff - 1} 以内。"))
    return findings


def _quality_table_findings(text: str, effects: dict[str, str], quality: str, limits: dict, *, gear: bool = False) -> list[dict]:
    findings = []
    if move := limits.get("move_max"):
        maximum = move[-1]
        oversized = max(_MOVE_RE.finditer(text), key=lambda match: float(match[1]), default=None)
        if oversized and float(oversized[1]) > maximum:
            findings.append(_finding("A-MOVE-CAP", "red", f"「{oversized[0]}」超出{quality}位移上限 {maximum:g}。",
                                     f"保留移动方向和触发条件，把位移收回 {maximum:g} 以内。"))
    counted_effects = {k: v for k, v in effects.items() if k.strip() != "战阵需求"}
    if (maximum := limits.get("affix_max")) is not None and len(counted_effects) > maximum:
        findings.append(_finding("A-03-AFFIX-CAP", "red" if gear else "yellow", f"有 {len(counted_effects)} 条效果，超过{quality}词条上限 {maximum} 条。",
                                 "合并相近效果，把纯背景描写归入描述。"))
    return findings


def _quality_name(card: dict) -> str:
    quality = _string(card.get("quality") or card.get("品质"))
    return SHORT_TO_FULL_QUALITY.get(quality, quality)


def _inscription_findings(card: dict, raw_quality: str, text: str, baseline: dict) -> list[dict]:
    inscription = extract_inscription(card)
    if not inscription:
        if m := _INSCRIPTION_INLINE_RE.search(text):
            inscription = m.group(1).strip()
    if not inscription:
        return []
    rules = baseline.get("inscription_rules") or {}
    allowed_qualities = set(rules.get("qualities") or ("传说", "神话", "唯一"))
    word_range = rules.get("word_range") or [4, 12]
    word_min, word_max = int(word_range[0]), int(word_range[1])
    forbid_translation = rules.get("forbid_translation", True)

    findings: list[dict] = []
    quality_allowed = True
    if raw_quality in QUALITY_ORDER and raw_quality not in allowed_qualities:
        quality_allowed = False
        findings.append(_finding(
            "B-INSCRIPTION-QUALITY",
            "yellow",
            f"「{raw_quality}」品质装备携带了铭文，协议仅允许传说、神话、唯一品质装备镌刻铭文。",
            "移除该铭文标签，或把刻字意象移入「描述」字段。",
        ))
    if quality_allowed:
        if forbid_translation and _CJK_CHAR_RE.search(inscription):
            findings.append(_finding(
                "B-INSCRIPTION-FORMAT",
                "yellow",
                "装备铭文包含中文字符或译文注释，协议要求采用纯古典拉丁文碑铭体短句。",
                "保留纯古典拉丁碑铭短句，不要在铭文标签内附带中文译文或注释。",
            ))
        else:
            words = _LATIN_WORD_RE.findall(inscription)
            if len(words) < word_min or len(words) > word_max:
                findings.append(_finding(
                    "B-INSCRIPTION-FORMAT",
                    "yellow",
                    f"装备铭文拉丁词数为 {len(words)} 词，建议控制在 {word_min}–{word_max} 词。",
                    f"精炼或补足为 {word_min}–{word_max} 个古典拉丁词的碑铭短句。",
                ))
    return findings


def _formation_findings(card: dict, text: str, declared_quality: str, baseline: dict) -> list[dict]:
    tag_items = [t.strip("[] ") for t in (card.get("tags") or ()) if isinstance(t, str)]
    eff_pairs = "\n".join(f"{k}: {v}" for k, v in _effects(card).items())
    scan_text = "\n".join(filter(None, [text, eff_pairs]))
    is_formation = bool(card.get("isFormation")) or ("战阵" in tag_items) or bool(re.search(r"战阵需求", scan_text))
    if not is_formation:
        return []
    rules = baseline.get("formation_rules") or {}
    min_members = rules.get("min_members") or {
        "普通": 12, "优良": 10, "稀有": 8, "史诗": 7, "传说": 6, "神话": 3,
    }
    extra_power_map = rules.get("extra_power_per_member") or {
        "普通": (30.0, 60.0), "优良": (80.0, 150.0), "稀有": (200.0, 400.0),
        "史诗": (500.0, 1000.0), "传说": (1200.0, 2000.0), "神话": (5000.0, 6000.0),
    }
    findings: list[dict] = []
    if declared_quality in min_members:
        required = int(min_members[declared_quality])
        need_m = _FORMATION_NEED_COUNT_RE.search(scan_text)
        if need_m:
            actual_members = int(need_m.group(1) or need_m.group(2))
            if actual_members < required:
                findings.append(_finding(
                    "A-FORMATION-MEMBERS",
                    "red",
                    f"战阵需求至少 {actual_members} 名成员，低于{declared_quality}品质最低要求 {required} 名。",
                    f"按核心数值表将{declared_quality}战阵最低人数调整至至少 {required} 名成员。",
                ))
        elif "战阵" in tag_items:
            findings.append(_finding(
                "A-FORMATION-MEMBERS",
                "yellow",
                f"战阵技能未写明最低成员数，{declared_quality}品质要求至少 {required} 名成员。",
                f"在效果首行写明「战阵需求: 至少{required}名成员」。",
            ))
    if declared_quality in extra_power_map and extra_power_map[declared_quality]:
        lo, hi = extra_power_map[declared_quality]
        for em in _FORMATION_EXTRA_POWER_RE.finditer(scan_text):
            val = float(em.group(1))
            if val < lo or val > hi:
                findings.append(_finding(
                    "A-FORMATION-EXTRA-POWER",
                    "red",
                    f"战阵每人额外威力 {val:g} 超出{declared_quality}区间 {lo:g}–{hi:g}。",
                    f"将战阵每人额外威力调整至 {lo:g}–{hi:g}。",
                ))
    return findings


def extract_personality_code(
    content: str = "",
    structured_draft: dict | None = None,
    dossier: dict | None = None,
    baseline: dict | None = None,
) -> str | None:
    """从角色结构化字段或文本中提取合法五维动机性格码（如 RcEuApCpPf-Sk）。"""
    raw_pattern = ((baseline or {}).get("personality_code_rules") or {}).get("pattern")
    pattern = re.compile(raw_pattern) if isinstance(raw_pattern, str) and raw_pattern else _DEFAULT_PERSONALITY_CODE_RE
    candidates: list[str] = []
    for source in (structured_draft, dossier):
        if not isinstance(source, dict):
            continue
        for key in ("personalityCode", "personality_code", "性格码", "性格", "personality"):
            val = source.get(key)
            if isinstance(val, str) and val.strip():
                candidates.append(val)
            elif isinstance(val, dict):
                for sub_v in val.values():
                    if isinstance(sub_v, str) and sub_v.strip():
                        candidates.append(sub_v)
    if content:
        prose = _EJS_TAG_RE.sub(lambda match: "\n" * match[0].count("\n"), content)
        candidates.append(prose)
    for text in candidates:
        if m := pattern.search(text):
            return m.group(0)
    return None


def _unique_findings(card: dict, text: str, baseline: dict) -> list[dict]:
    rules = baseline.get("unique_quality_rules") or {}
    findings = []
    if rules.get("provenance_required") and not any(
            _string(card.get(key)) for key in ("origin", "exceptionReason", "description", "desc")):
        findings.append(_finding("A-UNIQUE-ORIGIN", "yellow", "唯一品质缺少来源或独一无二的依据。",
                                 "写清特殊出处。战斗强度仍按实际对应的普通至神话档位审核。"))
    if rules.get("must_not_be_craftable") and re.search(r"(?:可|能够)(?:批量|重复)?(?:生产|制作|量产)|(?:量产|制作)获得", text):
        if not re.search(r"(?:不|无法|禁止)(?:可|能)?(?:被)?(?:批量|重复)?(?:生产|制作|量产)", text):
            findings.append(_finding("A-UNIQUE-CRAFT", "red", "唯一品质被写成可生产制作取得。",
                                     "明确唯一出处，或改为可生产的常规品质。"))
    return findings


def _damage_stack_finding(effects: dict[str, str], baseline: dict) -> dict | None:
    if not (baseline.get("character_generation") or {}).get("forbid_damage_stacking"):
        return None
    damage = [name for name, text in effects.items()
              if re.search(r"(?:伤害(?:增幅|加成|提升)\s*[+＋]|额外造成|追加(?:固定)?\d|附加\d+点|增伤\s*[+＋])", text)
              and not re.search(r"命中[+＋]|闪避|先手|先攻|豁免|检定|减伤|抗性|控制|剥夺|护盾|位移|恢复", text)]
    if len(damage) > 1:
        return _finding("CORE-AFFIX-DAMAGE-STACK", "yellow", f"「{'、'.join(damage)}」均表现为单纯叠加伤害。",
                        "核对数值是否属于同一结算；保留主题关联的防护、控制或战术效用。")
    return None


def _holding_findings(card: dict, kind: str, text: str, baseline: dict, tier: int | None,
                      *, unverified: bool) -> list[dict]:
    quality = _quality_name(card)
    raw_quality = quality
    quantity = _number(card.get("quantity"))
    findings = []
    if quantity is not None and (quantity < 0 or not quantity.is_integer()):
        findings.append(_finding("CORE-HOLDING-QUANTITY", "red", f"持有数量 {quantity:g} 无效。", "数量填写非负整数。"))
    if kind in {"asset", "status"}:
        return findings
    if unverified:
        return [*findings, _source_warning()]
    limits = baseline.get("quality_limits") or {}
    tier_quality = (baseline.get("tier_qualities") or {}).get(str(tier))
    unique_unknown_grade = False
    if quality == "唯一":
        findings.extend(_unique_findings(card, text, baseline))
        declared = _string(card.get("powerQuality"))
        quality = SHORT_TO_FULL_QUALITY.get(declared, declared)
        unique_unknown_grade = quality not in QUALITY_ORDER
        if quality not in QUALITY_ORDER and (card.get("attack") is not None or card.get("defense") is not None or _effects(card)):
            findings.append(_finding("A-UNIQUE-POWER-QUALITY", "yellow", "唯一品质仅代表稀缺或出处特殊，不代表固定强度；如需核对攻防与词条上限，可顺手标明它大约相当于普通～神话中的哪一档。",
                                     "注明普通至神话中的实际强度，以核对词条、攻防和层级上限。"))
    elif quality not in QUALITY_ORDER:
        findings.append(_finding("A-HOLDING-QUALITY", "yellow", "缺少可识别的持有物品质。", "补齐品质以核对词条与数值。"))
    if tier_quality in QUALITY_ORDER and quality in QUALITY_ORDER and QUALITY_ORDER.index(quality) > QUALITY_ORDER.index(tier_quality):
        reason = _string(card.get("exceptionReason"))
        findings.append(_finding("A-HOLDING-TIER", "yellow" if reason else "red",
                                 f"{quality}持有物超过第{tier}层级对应的{tier_quality}档。" + (f"所列依据：{reason}" if reason else ""),
                                 "补充承载、传承或特殊追加的实际依据，并保留越阶限制。"))
    quality_limits = limits.get(quality) or {}
    findings.extend(_quality_table_findings(text, _effects(card), quality, quality_limits, gear=True))
    stat_grade = tier_quality if unique_unknown_grade else quality
    if kind == "equipment" and (limit := (limits.get(stat_grade) or {}).get("gear_stat")):
        for key, label in (("attack", "攻击"), ("defense", "防御")):
            if (value := _number(card.get(key))) is not None and (value > limit[1] or (not unique_unknown_grade and value < limit[0])):
                bounds = f"{stat_grade}上限 {limit[1]:g}" if unique_unknown_grade else f"{stat_grade}区间 {limit[0]:g}–{limit[1]:g}"
                findings.append(_finding("A-GEAR-STAT-RANGE", "red", f"{label} {value:g} 超出{bounds}。",
                                         "检查攻防标签是否反映了单件装备的固有攻防值。"))
    if kind == "equipment":
        findings.extend(_inscription_findings(card, raw_quality, text, baseline))
    return findings


def _quality_tier_finding(quality: str, effective: str, tier: int | None) -> dict | None:
    if quality in QUALITY_ORDER and quality != effective:
        return _finding("A-TIER-QUALITY-CAP", "red", f"第{tier}层级的普通品质上限是{effective}，此卡填了{quality}。",
                        "保留招式用途与主题，把常规数值收回当前层级。若当前战斗协议允许这项例外，玩家确认后可在卡上点「豁免此条」。")
    return None


def _skill_findings(card: dict, text: str, baseline: dict, tier: int | None, *, unverified: bool) -> list[dict]:
    findings = []
    if card.get("powerInTags"):
        generation_uid = baseline.get("character_generation", {}).get("uid")
        source = f"角色生成 uid={generation_uid}" if generation_uid is not None else "角色生成"
        findings.append(_finding("A-SKILL-POWER-FORMAT", "yellow", "格式规范建议：技能威力目前写在面板的「标签」数组里，已按原值读出。",
                                 f"EJS 或存档面板建议把数值移到技能的独立「威力」字段，标签数组保留分类。若写成官方「{source}」的 <char_info> YAML，则把威力写入「技能 → 标签」的方括号串。"))
    quality = _quality_name(card)
    recognized = quality in QUALITY_ORDER or quality == "唯一"
    if quality and not recognized:
        findings.append(_finding("A-QUALITY-NAME", "red", f"「{quality}」不在协议品质表。",
                                 "保留设定里的称号，面板品质填普通、优良、稀有、史诗、传说、神话或唯一。"))
    effective, _ = _effective_quality_cap(quality, tier, baseline, cap_by_tier=True)
    unique_unknown_grade = False
    if quality == "唯一" and not unverified:
        findings.extend(_unique_findings(card, text, baseline))
        declared = _quality_name({"quality": card.get("powerQuality")})
        unique_unknown_grade = declared not in QUALITY_ORDER
        if declared in QUALITY_ORDER:
            effective, _ = _effective_quality_cap(declared, tier, baseline, cap_by_tier=True)
            if finding := _quality_tier_finding(declared, effective, tier):
                findings.append(finding)
    if finding := _quality_tier_finding(quality, effective, tier):
        findings.append(finding)
    qlimit = {} if unverified or (not recognized and tier is None) or (unique_unknown_grade and tier is None) else (
        (baseline.get("quality_limits") or {}).get(effective) or {})
    power = _number(card.get("power"))
    if power is None:
        power_scan = _FORMATION_EXTRA_POWER_RE.sub("", _tags(card) + "\n" + text)
        if match := _MAIN_POWER_RE.search(power_scan):
            power = float(match[1])
    action = _string(card.get("actionType")) or _cost(card)
    action_only = ((baseline.get("character_generation") or {}).get("action_power_forbidden")
                   and (bool(re.search(r"动作(?:技|\s*[:：]|\s*\])", action)) and not re.search(r"攻击", action)
                        or _string(card.get("type")) in {"动作", "动作技"}))
    if not unverified and power is not None and action_only:
        findings.append(_finding("A-ACTION-POWER", "red", "动作技填写了攻击威力。",
                                 "动作技的治疗、护盾、控制等效果按词条数值结算。"))
    if power is not None and qlimit.get("skill_power") and not action_only and (finding := _range_finding(
            "A-02-SKILL-POWER", "威力", power, qlimit["skill_power"], effective,
            "调整威力，保留叠层、引爆或阶段推进等关键玩法；需要超限时写明触发或承受的代价。",
            allow_lower=unique_unknown_grade,
            conditional=bool(DRAWBACK_P3_RE.search(text)), headroom=baseline.get("hard_caps", {}).get("overlimit_multiplier", 1))):
        findings.append(finding)
    if qlimit.get("skill_cost") and "被动" not in _string(card.get("type")):
        mp_sp = {r: amt for r, amt in _resource_amounts(card).items() if r != "HP"}
        if len(mp_sp) >= 2:
            if finding := _range_finding("A-02-SKILL-COST", "MP+SP 合计消耗", sum(mp_sp.values()), qlimit["skill_cost"], effective,
                                         "把基础消耗调进该档区间，再单独说明范围、友伤或额外代价。",
                                         allow_lower=unique_unknown_grade):
                findings.append(finding)
            for resource, amount in mp_sp.items():
                if amount > qlimit["skill_cost"][1]:
                    if finding := _range_finding("A-02-SKILL-COST", f"{resource} 消耗", amount, qlimit["skill_cost"], effective,
                                                 "把基础消耗调进该档区间，再单独说明范围、友伤或额外代价。",
                                                 allow_lower=True):
                        findings.append(finding)
        else:
            for resource, amount in mp_sp.items():
                if finding := _range_finding("A-02-SKILL-COST", f"{resource} 消耗", amount, qlimit["skill_cost"], effective,
                                             "把基础消耗调进该档区间，再单独说明范围、友伤或额外代价。",
                                             allow_lower=unique_unknown_grade):
                    findings.append(finding)
    if not unverified:
        declared_quality = quality if quality in QUALITY_ORDER else effective
        findings.extend(_distance_findings(text, quality or (effective if tier is not None else ""), baseline))
        findings.extend(_formation_findings(card, text, declared_quality, baseline))
        table_limits = (baseline.get("quality_limits") or {}).get(declared_quality, {}) if qlimit and not unique_unknown_grade else {}
        findings.extend(_quality_table_findings(text, _effects(card), declared_quality, table_limits))
        if unique_unknown_grade and (power is not None or _effects(card)):
            findings.append(_finding("A-UNIQUE-POWER-QUALITY", "yellow", "唯一品质仅代表稀缺或出处特殊，不代表固定强度；如需核对数值区间，可顺手标明它大约相当于普通～神话中的哪一档。",
                                     "注明普通至神话中的实际强度，以核对完整区间与词条。"))
    return findings


def _split_power_sections(text: str) -> tuple[list[str], list[str], bool]:
    """将合并书写常驻继承/被动与主动段落的权能文本按段切分，防止常驻段免动作说明误报主动消耗。"""
    if not text:
        return [], [], False
    active_lines: list[str] = []
    passive_lines: list[str] = []
    intro_lines: list[str] = []
    current_bucket = "intro"
    has_markers = False
    for line in text.splitlines():
        match = _POWER_SECTION_HEAD_RE.match(line)
        if match:
            has_markers = True
            current_bucket = "active" if match.group("kind") == "主动" else "passive"
            (active_lines if current_bucket == "active" else passive_lines).append(line)
        elif current_bucket == "active":
            active_lines.append(line)
        elif current_bucket == "passive":
            passive_lines.append(line)
        else:
            intro_lines.append(line)
    if not has_markers:
        return [text], [], False
    active_parts = ["\n".join(active_lines).strip()] if active_lines else []
    if not active_parts and intro_lines:
        active_parts = ["\n".join(intro_lines).strip()]
    passive_parts = ["\n".join(passive_lines).strip()] if passive_lines else []
    return [part for part in active_parts if part], [part for part in passive_parts if part], True


def _ascension_findings(card: dict, kind: str, baseline: dict, tier: int | None, plan_quality: str | None,
                        *, unverified: bool, full_card: bool = False) -> list[dict]:
    label = _ASCENSION_TYPES[kind]
    details = (baseline.get("ascension_tiers") or {}).get(label, {})
    findings = []
    required_tier = details.get("min_tier")
    hint = f"{_ASCENSION_TIER_HINT} 保留主题，改成符合角色当前阶位的能力。"
    if required_tier is not None and tier is not None and tier < required_tier:
        findings.append(_finding("D-01-TIER-MISMATCH", "red", f"角色当前只有 {tier} 阶，{label}要到 {required_tier} 阶才能用。", hint))
    elif kind == "law" and tier is None and plan_quality:
        findings.append(_finding("D-01-TIER-MISMATCH", "red", f"方案未标层级，整套技能最高只有{plan_quality}，法则要到 {required_tier or 6} 阶才能用。", hint))
    effects = _effects(card)
    if kind == "power" and card.get("nestedEffects"):
        findings.append(_finding("D-POWER-NESTED-FORMAT", "yellow", "格式规范建议：权能的命名子效果写在自定义子键里，酒馆资料库可能显示为「无」。",
                                 "按官方「角色生成」中的「登神长阶 → 权能 → 效果」填写一段文本，保留现有小标题和自定义叙述。"))
    if kind in {"element", "power"} and effects and details.get("effect_count") and len(effects) != details["effect_count"]:
        findings.append(_finding("D-ASCENSION-EFFECT-COUNT", "red", f"{label}有 {len(effects)} 条命名效果，规则要求 {details['effect_count']} 条。",
                                 "将同一主题的触发、代价与效果归在一个命名条目下。"))
    active_effects = [value for name, value in effects.items() if name.startswith("主动") and value]
    passive_effects = [value for name, value in effects.items() if name.startswith("被动") and value]
    active_val = _string(card.get("activeVal") or card.get("active"))
    passive_val = _string(card.get("passiveVal") or card.get("passive"))
    active = ([active_val] if active_val and active_val not in active_effects else []) + active_effects
    passive = ([passive_val] if passive_val and passive_val not in passive_effects else []) + passive_effects
    description = "\n".join(filter(None, (_string(card.get("description") or card.get("desc")), _string(card.get("text")))))
    if written_sections := dict(_ASCENSION_EFFECT_RE.findall(description)):
        if not any(active):
            active.extend(value for name, value in written_sections.items() if name.startswith("主动"))
        if not any(passive):
            passive.extend(value for name, value in written_sections.items() if name.startswith("被动"))
        description = _ASCENSION_EFFECT_RE.sub("", description)
    cost = _cost(card)
    action_type = _string(card.get("type"))
    if kind == "element" and (("主动" in action_type or any(active)) or (cost and not _no_cost(cost))):
        findings.append(_finding("D-ELEMENT-PASSIVE-COST", "red", "要素应常驻被动，无需主动发动或支付消耗。",
                                 "把要素的效果写成常驻被动，并将消耗写为无。"))
    if kind not in {"law", "power"}:
        return findings
    if kind == "law":
        is_complete = full_card or effects or any(active) or any(passive) or action_type not in ("被动", "主动")
        if is_complete and (len(effects) > 2 or any(sum(bool(value) for value in section) != 1 for section in (passive, active))):
            findings.append(_finding("D-02-LAW-FORMAT", "red", "完整法则须各有一条被动和主动效果。",
                                     "将原文拆成「被动·名称」和「主动·名称」两段。"))
    else:
        for name, value in effects.items():
            if name.startswith(("主动", "被动")):
                continue
            if name.startswith("常驻"):
                passive.append(value)
                continue
            act_parts, pas_parts, split_hit = _split_power_sections(value)
            if split_hit:
                active.extend(act_parts)
                passive.extend(pas_parts)
            else:
                active.append(value)
        if description:
            desc_act, desc_pas, desc_split = _split_power_sections(description)
            if desc_split:
                active.extend(part for part in desc_act if part not in active)
                passive.extend(part for part in desc_pas if part not in passive)
                description = ""
    explicit_active = "主动" in action_type or any(active) or _string(card.get("activeName"))
    is_active = kind == "power" or explicit_active or ("被动" not in action_type and cost and not _no_cost(cost))
    if not is_active:
        return findings
    if unverified:
        return [*findings, _source_warning()]
    # 主动段、消耗字段与总说明才可提供发动代价。被动维持与效果结算不能充当发动成本。
    prose = "\n".join(filter(None, [*active, description]))
    clauses = re.split(r"[。；;，,\n]", prose)
    cost_clauses = [match[0] for clause in clauses if (match := _COST_CLAUSE_RE.search(clause))]
    use_limits = [clause for clause in clauses if re.search(r"每场(?:战斗)?\s*(?:限用|最多|仅可)?\s*[一二三四五六七\d]+\s*次", clause)]
    text = "\n".join(filter(None, [cost, *cost_clauses, *use_limits]))
    expected = details.get("active_cost") or law_cost_details(_string(details.get("cost")))
    if not any(expected.values()):
        return [*findings, _finding(f"D-{kind.upper()}-COST-SOURCE", "yellow", f"当前快照中没有可核对的{label}主动消耗。",
                                    f"补齐{label}的主动消耗说明，待生效协议可读后再复核。")]
    actual = law_cost_details(text)
    missing = []
    wrong = []
    for resource, pct in expected["resource_percent"].items():
        actual_pct = actual["resource_percent"].get(resource)
        actual_basis = actual["resource_basis"].get(resource)
        expected_basis = expected["resource_basis"].get(resource)
        resource_label = f"{pct:g}%{'最大' if expected_basis == 'maximum' else ''}{resource}"
        if actual_pct is None or (actual_basis is None and expected_basis):
            missing.append(resource_label)
        if ((actual_pct is not None and actual_pct != pct) or
                (actual_basis is not None and expected_basis and actual_basis != expected_basis)):
            wrong.append(resource_label)
    missing.extend(action for action in expected["actions"] if action not in actual["actions"])
    if expected.get("per_battle") is not None and actual["per_battle"] != expected["per_battle"]:
        (wrong if actual["per_battle"] is not None else missing).append(f"每场 {expected['per_battle']} 次")
    if (_no_cost(cost) or _COST_NEGATION_RE.search(cost) or any(_COST_NEGATION_RE.search(clause) for clause in clauses)
            or (kind == "law" and re.search(r"不限(?:次数|使用)", cost + "\n" + prose))
            or COST_NUM_RE.search(cost) or (kind == "power" and action_type == "被动")):
        wrong.append("主动资源与行动代价")
    hint = f"保留{label}的主动效果，按协议补齐「{details.get('cost') or '主动资源、行动与每场次数'}」。"
    rule_id = f"D-{kind.upper()}-ACTIVE-COST"
    if wrong:
        findings.append(_finding(rule_id, "red", f"{label}主动消耗与协议冲突，须核对{'、'.join(wrong)}。", hint))
    elif missing:
        level = "red" if kind == "power" or full_card or cost else "yellow"
        findings.append(_finding(rule_id, level, f"{label}主动仍缺{'、'.join(missing)}的消耗说明。", hint))
    return findings


def _no_cost(cost: str) -> bool:
    return cost.strip("[]【】 ") in {"无", "0", "免费", "无消耗"}


def _source_warning() -> dict:
    return _finding("PROTOCOL-SOURCE-UNVERIFIED", "yellow", "当前协议来源暂不可核实，本轮数值还不能确认。",
                    "保留这张卡的机制，恢复协议来源后重新核对数值和消耗。")


def _anchor_texts(dossier: dict) -> list[str]:
    values = dossier.get("design_anchors")
    return [value for raw in values if (value := _string(raw))] if isinstance(values, list) else []


def _accepted_exception(dossier: dict, rule_id: str, kind: str, name: str) -> dict | None:
    records = dossier.get("accepted_exceptions")
    if not isinstance(records, list):
        return None
    title = _ASCENSION_TYPES.get(
        kind,
        {
            "equipment": "装备",
            "item": "道具",
            "asset": "资产",
            "status": "状态",
            "panel": "面板",
            "loadout": "配置",
            "coverage": "覆盖",
        }.get(kind, "技能"),
    )
    valid_scopes = {name, f"{title}:{name}", f"{title}：{name}", f"{kind}:{name}"}
    if kind == "panel":
        base_name = re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", name).strip()
        for candidate in filter(None, {base_name, "面板总览审阅"}):
            valid_scopes.update({candidate, f"{title}:{candidate}", f"{title}：{candidate}", f"{kind}:{candidate}"})
    if kind == "coverage" and rule_id == "CORE-COVER":
        matched = next(
            (row for row in records if isinstance(row, dict) and _string(row.get("rule_id")) == "CORE-COVER"),
            None,
        )
        if matched is not None:
            return {
                **matched,
                "scope": _string(matched.get("scope")) or f"coverage:{name}",
                "topic": _string(matched.get("topic")) or "高阶机制覆盖",
                "reason": _string(matched.get("reason")) or "特化流派豁免高阶机制覆盖",
                "user_quote": _string(matched.get("user_quote")) or "已确认高阶机制覆盖豁免",
            }
    return next((row for row in records if isinstance(row, dict) and _string(row.get("rule_id")) == rule_id
                 and _string(row.get("scope")) in valid_scopes and all(_string(row.get(field))
                     for field in ("topic", "reason", "user_quote"))), None)


def _apply_exceptions(findings, dossier, kind, name):
    if not name or not dossier.get("accepted_exceptions"):
        return findings
    result = []
    for finding in findings:
        if finding["level"] in {"red", "yellow"} and (record := _accepted_exception(dossier, finding["rule_id"], kind, name)):
            note = _string(record.get("reason"))
            is_default_note = note in _DEFAULT_EXCEPTION_NOTES
            finding = {
                **finding,
                "level": "exempted",
                "originalLevel": finding["level"],
                "exception": True,
                "exceptionNote": note,
                "isDefaultExceptionNote": is_default_note,
                "displayExceptionNote": "" if is_default_note else note,
                "scope": record["scope"],
                "user_quote": record["user_quote"],
            }
        result.append(finding)
    return result


def _card_compliance(card: dict, kind: str, baseline: dict, dossier: dict, tier: int | None,
                     *, scopeable: bool = True, plan_quality: str | None = None, full_card: bool = False) -> dict:
    effects = _effects(card)
    descriptions = _descriptions(card)
    text = "\n".join(filter(None, [*descriptions, *effects.values(), _tags(card), _cost(card)]))
    findings = _text_findings(card, text, descriptions, effects, baseline) if kind not in {"status", "asset"} else []
    unverified = (baseline.get("active_protocol") or {}).get("status") in {"stale", "unavailable"}
    if kind == "skill":
        findings.extend(_skill_findings(card, text, baseline, tier, unverified=unverified))
        if unverified and (_number(card.get("power")) is not None or POWER_TAG_RE.search(text) or _resource_amounts(card)):
            findings.append(_source_warning())
    if kind in _ASCENSION_TYPES:
        findings.extend(_ascension_findings(card, kind, baseline, tier, plan_quality,
                                            unverified=unverified, full_card=full_card))
    if kind in GROUP_KEYS and kind != "skill":
        findings.extend(_holding_findings(card, kind, text, baseline, tier, unverified=unverified))
    if kind in {"skill", "equipment", "item"} and not unverified and (finding := _damage_stack_finding(effects, baseline)):
        findings.append(finding)
    if _RANGE_RE.search(text) and not _TARGET_FILTER_RE.search(text):
        findings.append(_finding("SOFT-RANGE-TARGETS", "yellow", "范围效果还没说会不会波及友方。",
                                 "写清范围形状与生效对象；若会误伤，把它保留为战术代价。"))
    if len(effects) > 4 or sum(text.count(word) for word in ("每层", "同时记录", "自行记录", "分别累计", "依次乘算")) >= 3:
        findings.append(_finding("SOFT-COMPLEXITY", "yellow", "这张卡需要频繁同时记录多个数值或状态。",
                                 "保留关键层数、阶段与爆发点，把重复记账合并到统一触发时点。"))
    if scopeable:
        findings = _apply_exceptions(findings, dossier, kind, _string(card.get("name")))
    return _compliance(findings)


def _descriptions(card: dict) -> list[str]:
    return [_string(card.get(key)) for key in ("description", "desc", "purpose", "activeVal", "passiveVal", "active", "passive", "text")]


def _compliance(findings: list[dict]) -> dict:
    ordered = sorted(findings, key=lambda item: (_LEVEL_ORDER.get(item.get("level"), 0), bool(item.get("exception", False))), reverse=True)
    level = ordered[0]["level"] if ordered else "green"
    result: dict[str, Any] = {"level": level, "findings": ordered}
    exempted_items = [item for item in ordered if item.get("exception")]
    exempted_count = len(exempted_items)
    if exempted_count > 0:
        has_partial = level in {"red", "yellow"}
        result["exception"] = True
        result["hasPartialException"] = has_partial
        result["exemptedCount"] = exempted_count
        first_exc = exempted_items[0]
        if first_exc.get("originalLevel"):
            result["originalLevel"] = first_exc["originalLevel"]
        if first_exc.get("exceptionNote"):
            result["exceptionNote"] = first_exc["exceptionNote"]
        if "isDefaultExceptionNote" in first_exc:
            result["isDefaultExceptionNote"] = bool(first_exc["isDefaultExceptionNote"])
        if "displayExceptionNote" in first_exc:
            result["displayExceptionNote"] = first_exc["displayExceptionNote"]
    else:
        result["hasPartialException"] = False
        result["exemptedCount"] = 0
    return result


def _summary(cards: list[dict], baseline: dict, dossier: dict) -> dict:
    counts = {"green": 0, "yellow": 0, "red": 0, "exempted": 0}
    red_cards = []
    exceptions = []
    for row in cards:
        lvl = row["compliance"]["level"]
        counts[lvl] = counts.get(lvl, 0) + 1
        identity = {key: row[key] for key in ("name", "kind", "plan", "planIndex") if key in row}
        if lvl == "red":
            red_cards.append({**identity,
                              "findings": [item for item in row["compliance"]["findings"] if item["level"] == "red"]})
        for item in row["compliance"]["findings"]:
            if item.get("exception"):
                evidence = {**identity, "rule_id": item["rule_id"], "user_quote": item["user_quote"],
                            **({"scope": item["scope"]} if "scope" in item else {}),
                            **({"exceptionNote": item["exceptionNote"]} if item.get("exceptionNote") else {}),
                            **({"isDefaultExceptionNote": item["isDefaultExceptionNote"]} if "isDefaultExceptionNote" in item else {}),
                            **({"displayExceptionNote": item["displayExceptionNote"]} if "displayExceptionNote" in item else {}),
                            **({"originalLevel": item["originalLevel"]} if item.get("originalLevel") else {})}
                if evidence not in exceptions:
                    exceptions.append(evidence)
    overall_level = "red" if counts["red"] > 0 else ("yellow" if counts["yellow"] > 0 else "green")
    return {"level": overall_level, "counts": counts, "red_cards": red_cards, "design_anchors": _anchor_texts(dossier),
            "active_protocol": baseline.get("active_protocol") or {}, "accepted_exceptions": exceptions}


def _ascension_group(cards: list[tuple[str, dict]], rules: dict, panel: dict, levels: list[int], *, full: bool = False) -> list[dict]:
    counts = {kind: len({_string(card["name"]) for card_kind, card in cards if card_kind == kind}) for kind in _ASCENSION_TYPES}
    present = {_ASCENSION_TYPES[kind] for kind, count in counts.items() if count}
    if len(present.intersection(rules["exclusive"])) > 1 or ("神位" in present and present & {"要素", "权能"}):
        return [_finding("CORE-ASCENSION-EXCLUSIVE", "red",
                         f"同一角色同时持有互斥登神项{'、'.join(sorted(present))}。",
                         "要素、权能、法则互斥。晋升时把旧效果归入新能力；神位可与法则共存。")]
    limits: dict[str, tuple[int, int | None]] = {}
    for band in rules["ascension_bands"]:
        if levels and all(band["levels"][0] <= level <= band["levels"][1] for level in levels):
            if kind := _ASCENSION_KINDS.get(band["kind"]):
                limits[kind] = (band["min"], band["max"])
            break
    else:
        divinity = rules["divinity"]
        if not levels or any(level != divinity["level"] for level in levels):
            return []
        stage = _string(panel.get("divinityStage"))
        peak = stage == "巅峰" or counts["law"] >= divinity["peak_law_min"]
        normal_laws = divinity["new_law_count"] if stage in {"新晋", "新晋神明"} else divinity["law_count"]
        limits = {"divinity": (1, 1), "law": ((divinity["peak_law_min"], None) if peak else (normal_laws, normal_laws))}
        if peak and full and not (panel.get("神国") or counts["domain"]):
            return [_finding("CORE-ASCENSION-COUNT", "red", f"Lv.{divinity['level']} 巅峰神祇须同时具有法则、神位与神国。",
                             "补齐神国名称，或按实际神祇阶段修订法则数量。")]
        if peak or counts["law"] >= divinity["law_count"]:
            limits["domain"] = (0, 1)
    findings = []
    for kind, count in counts.items():
        low, high = limits.get(kind, (0, 0))
        if (high is not None and count > high) or (full and count < low):
            bounds = f"至少 {low}" if high is None else (str(low) if low == high else f"{low}–{high}")
            level_text = str(levels[0]) if min(levels) == max(levels) else f"{min(levels)}–{max(levels)}"
            label = _ASCENSION_TYPES[kind]
            findings.append(_finding("CORE-ASCENSION-COUNT", "red", f"Lv.{level_text} 当前有 {count} 项{label}，规则要求 {bounds} 项。",
                                     "按角色当前等级和神祇阶段调整持有的登神能力。"))
    return findings


def check_board(board: dict, baseline: dict, dossier: dict | None = None) -> dict:
    """将服务端检查结果写进每张卡，并返回给 MCP 的简明摘要。"""
    dossier = dossier or {}
    plans = board.get("plans")
    cards, cover_exceptions = [], []
    for index, plan in enumerate(plans if isinstance(plans, list) else []):
        if not isinstance(plan, dict):
            continue
        panel = _merge_panel(_panel_data(board), _panel_data(plan))
        level = (_panel_level(panel) or _panel_level(_panel_data(dossier))
                 or _panel_level(_panel_text(_string(dossier.get("formal_markdown")))))
        plan_tier = role_tier(plan) or role_tier(board) or role_tier(dossier) or _panel_tier(level, baseline)
        plan_cards = _structured_cards(plan, in_place=True)
        draft = [(kind, card, True) for kind, card in plan_cards]
        source = {**plan, "strictCover": plan.get("strictCover") is True or board.get("strictCover") is True}
        review = _review_revision(baseline, dossier, panel, level, plan_tier, draft, None, source=source, authored=False)
        for (_, card), row in zip(plan_cards, review["cards"]):
            card["compliance"] = row["compliance"]
        _fill_plan(plan, panel, plan_cards, review.get("coverage"), display=False)
        cards.extend({**row, "plan": plan.get("name", ""), "planIndex": index} for row in review["cards"])
        cover_exceptions.extend({**item, "plan": plan.get("name", ""), "planIndex": index}
                                for item in review["accepted_exceptions"] if item["rule_id"] == "CORE-COVER")
    summary = _summary(cards, baseline, dossier)
    summary["accepted_exceptions"].extend(cover_exceptions)
    return {**summary, "cards": cards}


def _mark_tag_power(card: dict) -> None:
    tags = card.get("标签", card.get("tags"))
    if (_number(card.get("power")) is None and isinstance(tags, list)
            and any(POWER_TAG_RE.search(tag) for tag in tags if isinstance(tag, str))):
        card["powerInTags"] = True


def _structured_cards(data: dict | None, *, in_place: bool = False, yaml_fields: bool = False) -> list[tuple[str, dict]]:
    if not isinstance(data, dict):
        return []
    cards = [(_ASCENSION_ALIASES.get(_string(card.get("type")), "skill") if kind == "skill" else kind, card)
             for kind in GROUP_KEYS for card in build_group(data, kind, in_place=in_place)]
    if not yaml_fields:
        for kind, card in cards:
            if kind == "skill":
                _mark_tag_power(card)
    modern = set()
    ascensions = data.get("ascensions")
    for row in ascensions if isinstance(ascensions, list) else []:
        if isinstance(row, dict) and (name := _string(row.get("name"))):
            kind = _ASCENSION_ALIASES.get(_string(row.get("kind"))) or _ASCENSION_ALIASES.get(_string(row.get("type")))
            if kind and (kind, name) not in modern:
                modern.add((kind, name))
                cards.append((kind, normalize_named(row if in_place else dict(row), kind)))
    staircase = data.get("登神长阶") or data.get("ascension") or {}
    for source in (data, staircase):
        for row in normalize_ascension_entries(source, in_place=in_place):
            canon_kind = _ASCENSION_ALIASES.get(_string(row.get("kind")), _string(row.get("kind")))
            key = (canon_kind, row["name"])
            if key not in modern:
                modern.add(key)
                cards.append((canon_kind, normalize_named(row, canon_kind)))
    power_name = _string(data.get("powerName") or (data.get("stairName") if data.get("stairType") == "权能" else ""))
    if not any(kind == "power" for kind, _ in cards) and power_name:
        cards.append(("power", {"name": power_name, "activeVal": data.get("powerActive") or data.get("stairActive"),
                                 "description": data.get("powerDesc") or data.get("stairDesc")}))
    if not any(kind == "law" for kind, _ in cards) and _string(data.get("lawName")):
        cards.append(("law", {"name": data["lawName"], "activeVal": data.get("lawActive"),
                               "passiveVal": data.get("lawPassive"), "description": data.get("lawDesc"),
                               "activeName": data.get("activeName"), "passiveName": data.get("passiveName")}))
    for label, kind, name_field, desc_field in (("神位", "divinity", "throneName", "throneDesc"),
                                                ("神国", "domain", "domainName", "domainDesc")):
        raw = data.get(name_field)
        if name := _present_name(raw):
            if not any(existing_kind == kind for existing_kind, _ in cards):
                fields = raw if isinstance(raw, dict) else {"描述": data.get(desc_field)}
                cards.append((kind, normalize_named({**fields, "name": name}, kind)))
    return cards


def has_combat_content(content: str | None, structured_draft: dict | None = None) -> bool:
    content = content or ""
    prose = _EJS_TAG_RE.sub(lambda match: "\n" * match[0].count("\n"), content)
    fields = authored_build_fields(prose)
    return (bool(_structured_cards(structured_draft)) or bool(battle_style(structured_draft or {}))
            or ("<%" in content and bool(_EJS_COMBAT_RE.search(content)))
            or _has_mechanic_text(content) or bool(_structured_cards(fields)) or bool(battle_style(fields))
            or any(_COMBAT_HEADER_RE.search(match[2]) for line in content.splitlines()
                   if (match := _MARKDOWN_HEADING_RE.match(line)))
            or _panel_has_values(_panel_text(content)) or _panel_has_values(_panel_data(structured_draft)))


def _panel_has_values(panel: dict) -> bool:
    return bool(_attribute_values(panel)[0] or any(value is not None for value in panel.get("resources", {}).values()))


def _has_mechanic_text(content: str) -> bool:
    return (any(pattern.search(content) for pattern in (_COMBAT_LINE_RE, DIRECT_ATTR_RE, ENEMY_DEBUFF_TRIGGER_RE,
                                                        _PROSE_DAMAGE_SUBTYPE_RE))
            or bool(_COMBAT_CONTEXT_RE.search(content) and ABSOLUTE_WORD_RE.search(content)))


def _static_card(name: str, data: dict) -> dict:
    return {"name": name, **data}


def _ejs_cards(content: str, tier: int | None) -> tuple[list[tuple[str, dict]], dict | None]:
    if "<%" not in content or not _EJS_COMBAT_RE.search(content):
        return [], None
    try:
        block = invoke_node_ejs_parser([{"uid": 1, "content": content}]).get(1, {})
    except (OSError, ValueError, subprocess.SubprocessError):
        return [], _finding("STATIC-COMBAT-UNAVAILABLE", "yellow", "这份 EJS 的战斗字段暂时无法静态读取。",
                            "可同时提供独立的技能与法则面板，让机制先过预检。")
    if block.get("syntax_ok") is not True:
        return [], _finding("SYNTAX-EJS-ERR", "red", "战斗 EJS 未通过静态语法解析。",
                            "检查模板分隔符与括号。修好结构后重新核对完整技能和法则。")
    cards = []
    dynamic = False
    objects = block.get("objects") or {}
    groups = {"skillObj": "skill", "gearObj": "equipment", "bagObj": "item",
              "houseObj": "asset", "statusObj": "status", "elementObj": "law"}
    source = content.encode("utf-16-le")
    for key, default_kind in groups.items():
        items = objects.get(key, [])
        if key != "elementObj" and any(
                not re.fullmatch(r"\s*,\s*(?:/\*[\s\S]*?\*/\s*|//[^\n]*\n\s*)*",
                                 source[left["prop_end"] * 2:right["prop_start"] * 2].decode("utf-16-le"))
                for left, right in zip(items, items[1:])):
            dynamic = True
            continue
        for item in items:
            name, data = _string(item.get("name")), item.get("value")
            kind = default_kind
            if key == "elementObj":
                subtype = item.get("inferred_subtype")
                if not subtype and isinstance(data, dict):
                    fields = data.get("效果") if isinstance(data.get("效果"), dict) else data
                    if any(field.startswith(("主动·", "被动·")) for field in fields):
                        subtype = "法则"
                subtype = subtype or infer_element_subtype(block, tier)
                kind = _ASCENSION_KINDS.get(subtype, "law")
            if name and not item.get("dynamic"):
                if isinstance(data, dict):
                    card = normalize_named(_static_card(name, data), kind)
                    if kind == "skill" and isinstance(data.get("标签", data.get("tags")), list):
                        _mark_tag_power(card)
                    cards.append((kind, card))
                elif isinstance(data, str) and kind in _ASCENSION_TYPES:
                    cards.append((kind, normalize_named({"name": name, "效果": data}, kind)))
            dynamic |= bool(item.get("dynamic"))
    warning = None
    if dynamic:
        warning = _finding("STATIC-COMBAT-DYNAMIC", "yellow", "EJS 含动态生成字段，当前只能核对直接可读部分。",
                           "提供实际会生成的数值、消耗及效果，覆盖这部分静态预检空缺。")
    return cards, warning


_TEXT_FIELD_RE = re.compile(
    r"(?:^|\n)\s*(?:[-*+]\s*)?(?:\*\*|__)?(品质|类型|消耗|伤害类型|标签|威力|攻击|防御|部位|穿戴部位|位置|铭文)(?:\*\*|__)?\s*[:：]\s*(?:\*\*|__)?([^\n]+)"
)
_NAMED_MECHANIC_RE = re.compile(r"^(技能|装备|武器|防具|饰品|要素|权能|法则|神位)\s*[:：]\s*(.+)$")
_PLAIN_META_KEYS = frozenset({"品质", "类型", "消耗", "伤害类型", "标签", "威力", "攻击", "防御", "部位", "穿戴部位", "位置", "铭文", "效果", "描述"})


def _parse_plain_effects_and_desc(lines: list[str]) -> tuple[dict[str, str], str]:
    effects: dict[str, str] = {}
    desc_lines: list[str] = []
    mode = ""
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        header_m = re.match(r"^(?:[-*+]\s*)?(?:\*\*|__)?(效果|描述)(?:\*\*|__)?\s*[:：]\s*(.*)$", stripped)
        if header_m:
            mode = header_m.group(1)
            body = header_m.group(2).strip()
            if mode == "描述" and body:
                desc_lines.append(body)
            elif mode == "效果" and body:
                sub_m = re.match(r"^(?:\*\*|__)?([^:：\n]{1,24}?)(?:\*\*|__)?\s*[:：]\s*(.+)$", body)
                if sub_m:
                    effects[sub_m.group(1).strip()] = sub_m.group(2).strip()
                else:
                    effects["效果"] = body
            continue
        meta_m = re.match(r"^(?:[-*+]\s*)?(?:\*\*|__)?([\u4e00-\u9fff]{1,6})(?:\*\*|__)?\s*[:：]", stripped)
        if meta_m and meta_m.group(1) in _PLAIN_META_KEYS:
            mode = ""
            continue
        if mode == "效果":
            item_s = re.sub(r"^(?:[-*+]\s*)", "", stripped)
            sub_m = re.match(r"^(?:\*\*|__)?([^:：\n]{1,28}?)(?:\*\*|__)?\s*[:：]\s*(.+)$", item_s)
            if sub_m:
                effects[sub_m.group(1).strip()] = sub_m.group(2).strip()
            elif effects:
                last_k = next(reversed(effects))
                effects[last_k] = f"{effects[last_k]}\n{item_s}"
            else:
                effects["效果"] = item_s
        elif mode == "描述":
            desc_lines.append(stripped)
    return effects, "\n".join(desc_lines).strip()


def _plain_card(name: str, lines: list[str], kind: str = "skill") -> dict:
    text = "\n".join(lines)
    fields: dict[str, Any] = {
        key: value.strip().strip("`\"'*")
        for key, value in _TEXT_FIELD_RE.findall(text)
    }
    asc_effects = dict(_ASCENSION_EFFECT_RE.findall(text))
    structured_effects, parsed_desc = _parse_plain_effects_and_desc(lines)
    merged_effects = {**structured_effects, **asc_effects}
    if merged_effects:
        fields["效果"] = merged_effects
    if parsed_desc:
        fields["描述"] = parsed_desc
    else:
        fields["描述"] = text
    raw = _static_card(name, fields)
    return normalize_named(raw, kind)


def _markdown_cards(text: str) -> list[tuple[str, dict, bool]]:
    cards = []
    lines: list[str] = []
    name, kind, explicit = "稿件战斗机制", "skill", False
    combat_depth = 0
    default_kind = "skill"

    def flush():
        body = "\n".join(lines)
        if body.strip() and ((explicit and name != "稿件战斗机制") or _has_mechanic_text(body)):
            cards.append((kind, _plain_card(name, lines, kind=kind), name != "稿件战斗机制"))
        lines.clear()

    for line in text.splitlines():
        heading = _MARKDOWN_HEADING_RE.match(line)
        label = heading[2].strip("*_ ") if heading else line.strip().lstrip("-*+ ").strip("*_ ")
        named = _NAMED_MECHANIC_RE.fullmatch(label)
        if named and named[2].strip().strip("\"'") not in _EMPTY_ASCENSION:
            flush()
            prefix = named[1]
            mapped_kind = "equipment" if prefix in {"装备", "武器", "防具", "饰品"} else _ASCENSION_KINDS.get(prefix, "skill")
            name, kind, explicit = named[2].strip(), mapped_kind, True
            if prefix in {"武器", "防具", "饰品"}:
                lines.append(f"类型: {prefix}")
        elif heading:
            flush()
            depth = len(heading[1])
            if _COMBAT_HEADER_RE.search(label):
                default_kind = "equipment" if _EQUIPMENT_HEADER_RE.search(label) else _ASCENSION_KINDS.get(label, "skill")
                name, kind, explicit, combat_depth = "稿件战斗机制", default_kind, True, depth
            elif combat_depth and depth > combat_depth:
                name, kind, explicit = label, default_kind, True
            else:
                name, kind, explicit, combat_depth = "稿件战斗机制", "skill", False, 0
        else:
            lines.append(line)
    flush()
    return cards


def _yaml_ascensions(prose: str) -> list[tuple[str, dict, bool]]:
    """Read the official char_info list syntax alongside the legacy named-key form."""
    section = None
    cards = []
    lines: list[str] = []
    name = ""
    scope_indent = 0
    for line in prose.splitlines():
        indent = len(line) - len(line.lstrip())
        if not line.strip():
            continue
        if section and name and (indent <= scope_indent or re.match(r"\s*-\s*名称\s*[:：]", line)):
            cards.append((section, _plain_card(name, lines, kind=section), True))
            name, lines = "", []
        if indent <= scope_indent:
            section = None
        if header := re.fullmatch(r"\s*(要素|权能|法则|神位)\s*[:：]\s*(.*)", line):
            section = _ASCENSION_KINDS[header[1]]
            scope_indent = indent
            if section == "divinity":
                name = _present_name(header[2])
        elif section:
            if item := re.fullmatch(r"\s*-\s*名称\s*[:：]\s*(\S.*)", line):
                name = _present_name(item[1])
            elif name:
                lines.append(line)
    if section and name:
        cards.append((section, _plain_card(name, lines, kind=section), True))
    return cards


def _draft_cards(content: str, tier: int | None, authored: dict | None = None) -> tuple[list[tuple[str, dict, bool]], dict | None]:
    ejs, warning = _ejs_cards(content, tier)
    cards = [(kind, card, True) for kind, card in ejs]
    prose = _EJS_TAG_RE.sub(lambda match: "\n" * match[0].count("\n"), content)
    if authored is None:
        authored = authored_build_fields(prose)
    existing = {(kind, card["name"]) for kind, card, _ in cards}
    cards.extend((kind, card, True) for kind, card in _structured_cards(authored, yaml_fields=True)
                 if (kind, card["name"]) not in existing)
    existing = {(kind, card["name"]) for kind, card, _ in cards}
    for item in extract_prose_abilities(prose):
        subtype = item["power_subtype"]
        if subtype == "skill" or subtype in _ASCENSION_KINDS:
            kind = _ASCENSION_KINDS.get(subtype, "skill")
            name = item["ability_name"]
            if (kind, name) not in existing:
                cards.append((kind, normalize_named({"name": name, "quality": item["quality"], "type": item["action_type"],
                                                     "costText": item["cost_text"], "tags": item["tags"], "effects": item["effects"],
                                                     "description": item["description"]}, kind), True))
    existing = {(kind, card["name"]) for kind, card, _ in cards}
    cards.extend((kind, card, scopeable) for kind, card, scopeable in _yaml_ascensions(prose) if (kind, card["name"]) not in existing)
    if not cards or _MARKDOWN_HEADING_RE.search(prose.splitlines()[0] if prose.splitlines() else "") or "\n#" in prose:
        existing = {(kind, card["name"]) for kind, card, _ in cards}
        markdown = _markdown_cards(prose)
        cards.extend((kind, card, scopeable) for kind, card, scopeable in markdown
                     if (kind, card["name"]) not in existing and (scopeable or not existing))
    return cards, warning


def _merge_panel(prose: dict, structured: dict) -> dict:
    result = {**prose, **{key: value for key, value in structured.items() if value is not None}}
    for key in ("attributes", "resources"):
        result[key] = {**prose.get(key, {}), **{name: value for name, value in structured.get(key, {}).items() if value is not None}}
    return result


def _resource_display(raw: object):
    if isinstance(raw, dict):
        current = _number(raw.get("current", raw.get("当前")))
        base, explicit = _resource_base(raw)
        limit = raw.get("上限", raw)
        extra = _number(limit.get("额外", limit.get("extra"))) if isinstance(limit, dict) else None
        stated_max = _number(raw.get("max"))
        maximum = stated_max if stated_max is not None else (base + (extra or 0) if explicit and base is not None else base)
        result = {key: value for key, value in (("current", current), ("max", maximum)) if value is not None}
        if explicit:
            result["base"] = base
        return result or None
    if match := re.fullmatch(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", _string(raw)):
        return {"current": float(match[1]), "max": float(match[2])}
    return _resource_base(raw)[0]


def _current_resource_findings(panel: dict) -> list[dict]:
    findings = []
    for key, raw in panel.get("resources", {}).items():
        display = _resource_display(raw)
        if not isinstance(display, dict) or "max" not in display or "current" not in display:
            continue
        if not 0 <= display["current"] <= display["max"]:
            findings.append(_finding("CORE-RESOURCE-CURRENT", "red",
                                     f"{key} 当前值 {display['current']:g} 不在 0–{display['max']:g} 内。",
                                     "核对当前值、基础上限与额外上限。"))
    return findings


def _fill_plan(plan: dict, panel: dict, cards: list[tuple[str, dict]], coverage: dict | None, *, display: bool) -> None:
    attributes, details = _attribute_values(panel)
    resources = {key: value for key, raw in panel.get("resources", {}).items()
                 if (value := _resource_display(raw)) is not None}
    if attributes:
        plan["attributes"] = attributes
    if details:
        plan["attributeDetails"] = panel["attributes"]
    if resources:
        plan["resources"] = resources
    if coverage:
        plan["coverage"] = coverage
    else:
        plan.pop("coverage", None)
    if style := battle_style(plan):
        plan["battleStyle"] = style
    destinations = {"skill": "skills", "equipment": "equipment", "item": "items", "asset": "assets",
                    "status": "statuses", **dict.fromkeys(_ASCENSION_TYPES, "ascensions")}
    result = {}
    for kind, card in cards:
        if display:
            if kind in _ASCENSION_TYPES:
                card = normalize_named(dict(card), kind)
            card["effects"] = [{"name": key, "text": value} for key, value in _effects(card).items()]
            card["tags"] = _tags(card).splitlines()
            card["kind"] = kind
            if kind == "skill" and _number(card.get("power")) is None and (power := _MAIN_POWER_RE.search(_FORMATION_EXTRA_POWER_RE.sub("", _tags(card)))):
                card["power"] = float(power[1])
            if kind == "equipment" and not card.get("inscription"):
                if insc := extract_inscription(card):
                    card["inscription"] = insc
            if (quantity := _number(card.get("quantity"))) is not None:
                card["quantity"] = quantity
        result.setdefault(destinations[kind], []).append(card)
    plan.update(result)


def _complete_loadout(source: dict) -> bool:
    return source.get("completeLoadout") is True or source.get("完整角色生成") is True


def _board_coverage_applies(plan: dict, cards: list[tuple[str, dict]], *, panel: dict | None = None) -> bool:
    if _complete_loadout(plan) or sum(kind in _COVER_CARD_KINDS for kind, _ in cards) >= 4:
        return True
    if panel is None:
        panel = _panel_data(plan)
    return bool(_attribute_values(panel)[0] or any(
        _resource_display(value) is not None for value in panel["resources"].values()))


def _equipment_family(card: dict) -> str:
    family = _string(card.get("type"))
    if family == "武器" or card.get("attack") is not None:
        return "weapon"
    if family in {"防具", "饰品"} or card.get("defense") is not None:
        return "armor"
    return ""


def _loadout_findings(cards: list[tuple[str, dict]], source: dict, rules: dict, tier: int | None) -> list[dict]:
    if not rules:
        return []
    groups: dict[str, list[dict]] = {}
    for kind, card in cards:
        key = _equipment_family(card) if kind == "equipment" else kind
        groups.setdefault(key, []).append(card)
    additions = source.get("specialAdditions") or {}
    additions = additions if isinstance(additions, dict) else {}
    full = _complete_loadout(source)
    findings = []
    for kind, label in (("skill", "技能"), ("weapon", "武器"), ("armor", "防具/饰品"), ("item", "道具")):
        group = groups.get(kind, [])
        count = len({card["name"] for card in group})
        if not (bounds := rules.get(kind)):
            continue
        if kind == "skill":
            if tier is None:
                continue
            fixed = math.ceil((tier - bounds["offset"]) / bounds["divisor"])
            bounds = [bounds["base"][i] + fixed + bounds["extra"][i] for i in range(2)]
        documented_cards = sum(bool(_string(card.get("exceptionReason"))) for card in group)
        extra = additions.get(kind)
        explicit = 0
        if isinstance(extra, dict) and _string(extra.get("reason")):
            credit = _number(extra.get("count"))
            if credit is not None and credit >= 0 and credit.is_integer():
                explicit = int(credit)
        credited = max(documented_cards, explicit)
        if count > bounds[1] + credited or (full and count < bounds[0]):
            rule, hint = (("CORE-SKILL-COUNT", "据实记录血脉觉醒、种族特质或特殊追加依据。") if kind == "skill"
                          else ("CORE-HOLDING-LIMIT", "据实记录特殊追加依据；背包一类物品的堆叠数量单列。"))
            findings.append(_finding(rule, "red" if full else "yellow",
                                     f"共有 {count} 项{label}，常规 {bounds[0]}–{bounds[1]} 项，已注明特殊追加 {credited} 项。",
                                     hint))
    if groups.get(""):
        findings.append(_finding("CORE-EQUIPMENT-CLASS", "yellow", "部分装备缺少类型，无法核对对应栏位数量。",
                                 "填武器、防具或饰品，键位或攻防标签可作辅助依据。"))
    return findings


_COVER_PATTERNS = {
    "命中": r"(?:提高|提升|增加|必定|绝对)命中|必中|命中(?:率|检定|修正)?\s*(?:[+＋]|获得|提高)",
    "闪避": r"(?:提高|提升|增加|绝对)闪避|闪避(?:检定|修正)?\s*(?:[+＋]|获得|提高)|自动闪避",
    "先攻": r"先(?:攻|手)(?:值|检定|修正)?\s*(?:[+＋]|获得|提高)|(?:提高|提升|增加)先(?:攻|手)",
    "抵抗": r"抵抗(?:值|检定|修正)?\s*(?:[+＋]|获得|提高)|(?:抗性|免疫|解除|驱散).{0,4}(?:状态|控制|中毒|灼烧|减益|负面)",
    "控制": r"(?:无法|不能|禁止)(?:移动|行动|施法|攻击)|(?:陷入|施加|造成)(?:.{0,8})?(?:眩晕|禁锢|冻结|沉默|迟缓|擒抱|震慑)|^控制$",
    "减伤": r"固定减伤|减伤(?:增幅)?\s*[+＋:]|DR\s*[+＋:：%]?\s*\d|降低.{0,6}(?:受到|所受)?.{0,3}伤害|(?:受到|所受)[^。；，\n]{0,14}伤害(?:降低|减少)|(?:获得|生成|赋予|恢复)[^。；，\n]{0,12}护盾|^减伤$",
    "剥夺": (r"(?:护盾|具现储能|防御基值|增益|耐久)[^。；，\n]{0,18}(?:减少|降低|削减|逸散)"
             r"|(?:移除|剥离|剥除|剥夺|削减|驱散|瓦解)[^。；，\n]{0,12}(?:护盾|增益|抗性|行动资源|防御基值|蓄电|储能|构造)"
             r"|(?:构造崩解|解体构造|崩解构造)|^剥夺$"),
    "规则压制": (r"(?:扭曲|改写|重写|压制|覆盖)[^。；，\n]{0,25}(?:规则|法则|现实|概念)"
                 r"|(?:现实|概念)(?:被|的)?(?:改写|重写)|法则[^。；，\n]{0,18}(?:对抗|失效|中断)"
                 r"|领域[^。；，\n]{0,22}(?:失效|中断)|(?:中断|阻断)[^。；，\n]{0,16}(?:法则|领域|规则)"
                 r"|(?<!不)(?:禁疗|减疗压制)|高位阻断|^规则压制$"),
}


_COVER_NOTE = "世界书 uid={uid} 高阶 NPC 防偏科参考（特化流派可忽略）"
_COVER_NAME = "高阶机制覆盖"


def _coverage_summary(cards: list[tuple[str, dict]], rules: dict, tier: int | None, *,
                      strict: bool, exception: dict | None, uid=42) -> dict | None:
    if tier is None:
        return None
    needed = next((row["minimum"] for row in reversed(rules.get("thresholds", []))
                   if tier == row["tier"] or (tier >= row["tier"] and row["higher"])), None)
    sources = [(card["name"], "\n".join([_tags(card), *_effects(card).values(), *(_descriptions(card) if kind in _ASCENSION_TYPES else [])]))
               for kind, card in cards if kind in _COVER_CARD_KINDS]
    if needed is None:
        return None
    groups, findings = [], []
    basis = f"世界书 uid={uid} COVER（高阶 NPC 防偏科参考）"
    for labels in rules["groups"]:
        coverage = {label: list(dict.fromkeys(name for name, text in sources if re.search(_COVER_PATTERNS.get(label, rf"^{re.escape(label)}$"), text, re.M)))
                    for label in labels}
        detected = sum(bool(owners) for owners in coverage.values())
        groups.append({"categories": [{"name": label, "sources": owners} for label, owners in coverage.items()],
                       "detected": detected, "required": needed})
        if (strict or exception) and detected < needed:
            missing = "、".join(f"「{label}」" for label, owners in coverage.items() if not owners)
            covered = "、".join(f"「{label}」" for label, owners in coverage.items() if owners)
            progress = f"本组已覆盖{covered}（{detected} 项，至少需 {needed} 项）。" if covered else f"本组尚无覆盖，至少需 {needed} 项。"
            findings.append(_finding("CORE-COVER", "yellow", f"第 {tier} 层级覆盖缺口：当前未检测到{missing}的来源。{progress}",
                                     f"依据 {basis}。补写能提供缺项的具体技能、装备或登神能力。"))
    if exception and not findings:
        findings.append(_finding("CORE-COVER", "yellow", f"第 {tier} 层级高阶机制覆盖已记录豁免。",
                                 f"依据 {basis}。"))
    return {"tier": tier, "groups": groups, "findings": findings, "basis": basis, "note": _COVER_NOTE.format(uid=uid),
            "strict": strict, **({"exception": exception} if exception else {})}


def _coverage_exception(dossier: dict) -> dict | None:
    records = dossier.get("accepted_exceptions")
    if not isinstance(records, list):
        return None
    # The dossier identifies the character. These exceptions govern all of their versions.
    return next((item for item in records if isinstance(item, dict) and item.get("rule_id") == "CORE-COVER"), None)


def _revision_inputs(content: str, baseline: dict, dossier: dict, structured_draft: dict | None):
    panel = _merge_panel(_panel_text(content), _panel_data(structured_draft))
    level = _panel_level(panel)
    tier = role_tier(structured_draft) or extract_life_tier_and_race(content)[0] or role_tier(dossier) or _panel_tier(level, baseline)
    authored = authored_build_fields(_EJS_TAG_RE.sub(lambda match: "\n" * match[0].count("\n"), content))
    draft, warning = _draft_cards(content, tier, authored)
    if structured_draft:
        structured = _structured_cards(structured_draft)
        edited = {(kind, card["name"]) for kind, card in structured}
        draft = [row for row in draft if (row[0], row[1]["name"]) not in edited]
        draft.extend((kind, card, True) for kind, card in structured)
    return panel, level, tier, draft, warning, {**authored, **(structured_draft or {})}


def check_revision(content: str | None, baseline: dict, dossier: dict | None = None, *,
                   structured_draft: dict | None = None) -> dict:
    """从创作稿的已知静态结构中读卡、核对变更，并返回同一套合规摘要。"""
    dossier = dossier or {}
    text = content or ""
    result = _review_revision(baseline, dossier, *_revision_inputs(text, baseline, dossier, structured_draft))
    if pcode := extract_personality_code(text, structured_draft, dossier, baseline):
        result["personalityCode"] = pcode
    return result


def revision_board(title: str, plan_name: str, content: str, baseline: dict, dossier: dict,
                   structured_draft: dict | None = None) -> tuple[dict, dict]:
    """Present authored cards with the same review used for dossier and source text."""
    panel, level, tier, draft, warning, source = _revision_inputs(content, baseline, dossier, structured_draft)
    summary = _review_revision(baseline, dossier, panel, level, tier, draft, warning, source)
    pcode = extract_personality_code(content, structured_draft, dossier, baseline)
    if pcode:
        summary["personalityCode"] = pcode
    for row in summary["cards"]:
        row.update(plan=plan_name, planIndex=0)
    for row in summary["red_cards"]:
        row.update(plan=plan_name, planIndex=0)
    review = {(row["kind"], row["name"]): row["compliance"] for row in summary["cards"]}
    cards = {(kind, card["name"]): card for kind, card, scopeable in draft if scopeable}
    plan = {"name": plan_name, "skills": [], "ascensions": []}
    for key in ("bodyLength", "beastCoefficient", "summonCount", "divinityStage"):
        if panel.get(key) is not None:
            plan[key] = panel[key]
    if level is not None:
        plan["level"] = level
    if pcode:
        plan["personalityCode"] = pcode
    if style := battle_style(source):
        plan["battleStyle"] = style
    displayed = []
    for (kind, name), card in cards.items():
        displayed.append((kind, {**card, "compliance": review[kind, name]}))
    _fill_plan(plan, panel, displayed, summary.get("coverage"), display=True)
    available = bool(cards or plan.get("attributes") or plan.get("resources") or plan.get("battleStyle"))
    board: dict[str, Any] = {"title": title, "lifeTier": tier, "plans": [plan] if available else []}
    if pcode:
        board["personalityCode"] = pcode
    return board, summary


def _review_revision(baseline: dict, dossier: dict, panel: dict, level: int | None, tier: int | None,
                     draft: list[tuple[str, dict, bool]], warning: dict | None, source: dict,
                     *, authored: bool = True) -> dict:
    cards = []
    plan_quality = _low_quality_plan([card for kind, card, _ in draft if kind == "skill"], baseline)
    findings_by_card = {}
    exception_targets = set()
    for index, (kind, card, scopeable) in enumerate(draft):
        name = card["name"]
        found = _card_compliance(card, kind, baseline, dossier, tier or role_tier(card), scopeable=False,
                                 plan_quality=plan_quality, full_card=authored and scopeable)
        key = (kind, name) if authored else (kind, name, index)
        if scopeable and name:
            exception_targets.add(key)
        merged = findings_by_card.setdefault(key, [])
        merged.extend(item for item in found["findings"] if item not in merged)

    panel_checks = None
    panel_key = "panel", f"面板总览审阅（第 {tier} 层级）" if tier is not None else "面板总览审阅"
    rules = baseline.get("character_generation") or {}
    coverage = None
    unverified = (baseline.get("active_protocol") or {}).get("status") in {"stale", "unavailable"}
    if rules.get("status") == "active" and not unverified:
        levels = [level] if level is not None else (baseline.get("tier_levels") or {}).get(str(tier), [])
        attributes, details = _attribute_values(panel)
        full = level is not None and tier is not None and len(attributes) == len(_PANEL_ATTRS)
        explicit_full = _complete_loadout(source) or (authored and full and warning is None)
        scoped = [(kind, card) for kind, card, scopeable in draft if scopeable]
        ascension_findings = _ascension_group(scoped, rules, panel, levels, full=explicit_full)
        if ascension_findings:
            matches = [key for key in findings_by_card if key[0] in _ASCENSION_TYPES]
            for key in matches or [panel_key]:
                findings_by_card.setdefault(key, []).extend(ascension_findings)
        panel_findings = []
        if tier is not None and level is not None and (attributes or any(panel.get("resources", {}).values())):
            panel_checks = {"level": level, "tier": tier, "attributes_checked": full, "resources_checked": []}
            if (expected_tier := _panel_tier(level, baseline)) and expected_tier != tier:
                panel_findings.append(_finding("CORE-LEVEL-TIER", "red", f"Lv.{level} 对应第{expected_tier}层级，面板声明第{tier}层级。",
                                               "对照当前生效核心数值表的等级和生命层级。"))
            attribute_rule = dict(rules["attributes"])
            if _complete_loadout(source) and (tier_budget := (rules.get("new_npc_base_totals") or {}).get(str(tier))):
                attribute_rule["base_total"] = tier_budget
            attribute_finding = _attribute_finding(attributes, details, attribute_rule, level, tier,
                                                   hard_max=rules.get("attribute_hard_max"),
                                                   npc_max=(rules.get("npc_attribute_max") or {}).get(str(tier)))
            if attributes and attribute_finding:
                panel_findings.append(attribute_finding)
            else:
                resources_checked, resource_findings = _resource_findings(panel, attributes, rules["resource_formulas"],
                                                                         baseline.get("resource_multipliers") or {}, tier)
                panel_checks["resources_checked"] = resources_checked
                panel_findings.extend(resource_findings)
            if not full:
                panel_findings.append(_finding("CORE-PARTIAL-PANEL", "yellow", "五维面板数据不全，无法核对完整分配守恒。",
                                               "填齐五维与基础资源上限。"))
        elif attributes or any(panel.get("resources", {}).values()):
            panel_findings.append(_finding("CORE-PARTIAL-PANEL", "yellow", "缺少等级或生命层级，无法核对面板公式。",
                                           "补齐角色等级与生命层级。"))
        panel_findings.extend(_current_resource_findings(panel))
        if panel_findings or panel_checks:
            findings_by_card.setdefault(panel_key, []).extend(panel_findings)
            exception_targets.add(panel_key)
        loadout_rules = rules.get("loadout") or {}
        has_loadout = _board_coverage_applies(source, scoped, panel=panel)
        limits = _loadout_findings(scoped, source, loadout_rules, tier)
        if limits or (loadout_rules and has_loadout and tier is not None):
            loadout_key = ("loadout", "持有与技能数量")
            findings_by_card[loadout_key] = limits
            exception_targets.add(loadout_key)
        if has_loadout:
            coverage = _coverage_summary(scoped, rules.get("coverage") or {}, tier,
                                         strict=source.get("strictCover") is True or dossier.get("strict_cover") is True,
                                         exception=_coverage_exception(dossier), uid=rules.get("uid", 42))
            if coverage and coverage["findings"]:
                findings_by_card["coverage", _COVER_NAME] = coverage["findings"]
                exception_targets.add(("coverage", _COVER_NAME))
    elif any((panel.get("attributes"), any(panel.get("resources", {}).values()))):
        findings_by_card[panel_key] = [_source_warning()]
        exception_targets.add(panel_key)
    for key, findings in findings_by_card.items():
        kind, name = key[:2]
        if key in exception_targets or kind in {"panel", "loadout", "item", "asset", "status", "coverage"}:
            findings = _apply_exceptions(findings, dossier, kind, name)
        compliance = _compliance(findings)
        if kind == "coverage" and coverage is not None:
            coverage["findings"] = compliance["findings"]
        cards.append({"kind": kind, "name": name, "compliance": compliance, "findings": compliance["findings"]})
    if warning:
        cards.append({"kind": "skill", "name": "战斗 EJS", "compliance": _compliance([warning]), "findings": [warning]})
    result = {**_summary(cards, baseline, dossier), "cards": cards}
    if panel_checks is not None:
        result["character_panel"] = panel_checks
    if coverage:
        result["coverage"] = coverage
        if exception := coverage.get("exception"):
            already = any(
                row.get("kind") == "coverage" and row.get("rule_id") == "CORE-COVER"
                for row in result["accepted_exceptions"]
            )
            if not already:
                result["accepted_exceptions"].append({"kind": "coverage", "name": _COVER_NAME, "rule_id": "CORE-COVER",
                                                      "scope": _string(exception.get("scope")),
                                                      "user_quote": _string(exception.get("user_quote"))})
    return result


def role_guardrail(baseline: dict, dossier: dict) -> str:
    """给角色的随身规则卡。每项自由文字压成一行，避免确认摘录挤掉红线。"""
    def line(text: str, limit: int = 160) -> str:
        value = " ".join(text.split())
        return value if len(value) <= limit else value[:limit] + "…"

    active = baseline.get("active_protocol") or {}
    sources = [f"{item['filename']} #{item['fingerprint']}" for key in ("candlc", "official_worldbook")
               if (item := active.get(key))]
    status = {"stale": "（最后可用快照）", "unavailable": "（来源待恢复）"}.get(active.get("status"), "")
    lines = [f"生效协议：{active.get('version') or baseline.get('protocol_version') or '待确认'}{status}"
             + (f"，{' / '.join(sources)}" if sources else "")]
    if tier := role_tier(dossier):
        quality, _ = _effective_quality_cap(None, tier, baseline)
        caps = (baseline.get("quality_limits") or {}).get(quality) or {}
        values = [f"{label} {span[0]:g}–{span[1]:g}" for field, label in (("skill_power", "威力"), ("skill_cost", "MP/SP 消耗"))
                  if (span := caps.get(field))]
        lines.append(f"第{tier}层级，常规品质上限{quality}，" + ("，".join(values) if values else "数值区间待核对") + "。")
    else:
        lines.append("角色层级待确认，写明品质再核对该档威力与 MP/SP 消耗。")
    if categories := baseline.get("damage_major_categories"):
        lines.append(f"伤害大类为{'、'.join(categories)}。")
    lines.append("效果不得直改基础五维；对敌减益或控制须写对抗、豁免或检定并保留反制。登神互斥：要素、权能、法则不可混带；25 级神位可与法则共存。")
    if law_cost := (baseline.get("ascension_tiers") or {}).get("法则", {}).get("cost"):
        lines.append(f"法则主动消耗按协议：{line(law_cost)}。")
    if anchors := _anchor_texts(dossier):
        lines.extend(f"保魂锚点：{line(anchor)}" for anchor in anchors[:5])
    records = dossier.get("accepted_exceptions")
    if isinstance(records, list):
        accepted = [f"{line(_string(row.get('scope')), 56)}／{line(_string(row.get('rule_id')), 42)}「{line(_string(row.get('user_quote')), 100)}」"
                    for row in records if isinstance(row, dict) and all(_string(row.get(field)) for field in ("rule_id", "scope", "user_quote"))]
        if accepted:
            lines.extend(f"确认例外：{item}" for item in accepted[:3])
            if len(accepted) > 3:
                lines.append(f"还有 {len(accepted) - 3} 条已确认例外，见角色档案。")
    if warnings := active.get("warnings"):
        lines.append("来源提醒：" + " ".join(map(line, warnings)))
    return "\n".join(lines)
