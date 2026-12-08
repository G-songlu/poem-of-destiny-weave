"""开局预设共用的品质、层级、属性与词条转换。"""

from __future__ import annotations

import re
from typing import Any

from src.protocol.rules_baseline import QUALITY_ORDER, SHORT_TO_FULL_QUALITY

VALID_RARITY_CODES = ("common", "uncommon", "rare", "epic", "legendary", "mythic", "only")
RARITY_CODE_TO_CN: dict[str, str] = {
    "common": "普通",
    "uncommon": "优良",
    "rare": "稀有",
    "epic": "史诗",
    "legendary": "传说",
    "mythic": "神话",
    "only": "唯一",
}
_RARITY_ALIASES: dict[str, str] = {
    "common": "common",
    "普通": "common",
    "普": "common",
    "uncommon": "uncommon",
    "优良": "uncommon",
    "优": "uncommon",
    "rare": "rare",
    "稀有": "rare",
    "稀": "rare",
    "epic": "epic",
    "史诗": "epic",
    "史": "epic",
    "legendary": "legendary",
    "传说": "legendary",
    "传": "legendary",
    "mythic": "mythic",
    "神话": "mythic",
    "神": "mythic",
    "only": "only",
    "unique": "only",
    "唯一": "only",
}
TIER_TO_LIFE_LEVEL: dict[int, str] = {
    1: "第一层级/普通层级",
    2: "第二层级/中坚层级",
    3: "第三层级/精英层级",
    4: "第四层级/史诗层级",
    5: "第五层级/传说层级",
    6: "第六层级/神话层级",
    7: "第七层级/神祇层级",
}
TIER_DEFAULT_PARTNER_COST: dict[int, int] = {
    1: 100,
    2: 200,
    3: 400,
    4: 800,
    5: 1500,
    6: 3000,
    7: 5000,
}
_POWER_TAG_SCAN_RE = re.compile(r"威力\s*[:：]\s*(\d+(?:\.\d+)?)")
_ATK_TAG_SCAN_RE = re.compile(r"攻击\s*[:：]\s*(\d+(?:\.\d+)?)")
_DEF_TAG_SCAN_RE = re.compile(r"防御\s*[:：]\s*(\d+(?:\.\d+)?)")


def normalize_rarity_code(raw: Any, default: str = "common") -> str:
    """将中英文品质统一归一化到 custom_start v1.2.2 合法 7 枚举值（绝不输出 unique）。"""
    text = str(raw or "").strip()
    if not text:
        return default
    low = text.lower()
    if low in _RARITY_ALIASES:
        return _RARITY_ALIASES[low]
    for cn_key, code in (
        ("唯一", "only"),
        ("神话", "mythic"),
        ("传说", "legendary"),
        ("史诗", "epic"),
        ("稀有", "rare"),
        ("优良", "uncommon"),
        ("普通", "common"),
    ):
        if cn_key in text:
            return code
    return default


def rarity_code_to_cn(raw: Any) -> str:
    """将品质编码或简称转为中文正式品质名。"""
    text = str(raw or "").strip()
    if text in QUALITY_ORDER or text == "唯一":
        return text
    if text in SHORT_TO_FULL_QUALITY:
        return SHORT_TO_FULL_QUALITY[text]
    return RARITY_CODE_TO_CN[normalize_rarity_code(text)]


def _convert_effects_to_dict(raw_effects: Any) -> dict[str, str]:
    if isinstance(raw_effects, dict):
        return {str(k).strip(): str(v).strip() for k, v in raw_effects.items() if str(k).strip() and str(v).strip()}
    if isinstance(raw_effects, list):
        out: dict[str, str] = {}
        for idx, row in enumerate(raw_effects):
            if not isinstance(row, dict):
                continue
            k = str(row.get("name") or row.get("key") or f"效果{idx + 1}").strip()
            v = str(row.get("text") or row.get("val") or "").strip()
            if k and v:
                out[k] = v
        return out
    if isinstance(raw_effects, str) and raw_effects.strip():
        return {"效果": raw_effects.strip()}
    return {}


def _default_attributes_for_tier(tier: int) -> dict[str, int]:
    base = max(4, min(16, 4 + (tier - 1) * 2))
    return {
        "strength": base,
        "dexterity": base,
        "constitution": base,
        "intelligence": base,
        "mind": base,
    }


def _split_list_field(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        return [x.strip() for x in re.split(r"[/／、,，；;]+", raw) if x.strip()]
    return []


TALENT_BASE_POINT_CAPS: dict[str, int] = {
    "平庸": 20,
    "普通": 22,
    "出众": 25,
    "卓越": 28,
    "天纵奇才": 30,
}
BASE_POINT_SINGLE_MAX = 10


def _split_attributes_to_points(
    attributes: dict,
    *,
    level: int = 1,
    talent_level: str = "出众",
) -> tuple[dict, dict]:
    """按官方 custom_start v1.2.2 天赋总点池与 uid=42 层级成长公式无溢拆点。"""
    from .normalization import level_to_life_tier

    keys = list(attributes.keys())
    if not keys:
        return {}, {}
    tier_growth = max(0, level_to_life_tier(level) - 1)
    remaining = {k: max(1, int(round(float(attributes[k] or 0))) - tier_growth) for k in keys}
    cap = TALENT_BASE_POINT_CAPS.get(str(talent_level or "").strip(), 25)
    upper = {k: min(BASE_POINT_SINGLE_MAX, remaining[k]) for k in keys}
    target_total = min(cap, sum(upper.values()))
    rem_total = sum(remaining.values())

    floor_each = 1 if target_total >= len(keys) else 0
    base = {k: min(floor_each, upper[k]) for k in keys}
    left_budget = target_total - sum(base.values())

    while left_budget > 0:
        avail = [k for k in keys if base[k] < upper[k]]
        if not avail:
            break
        weight_sum = sum(remaining[k] for k in avail)
        if weight_sum <= 0 or rem_total <= 0:
            for k in avail:
                if left_budget <= 0:
                    break
                add = min(left_budget, upper[k] - base[k])
                base[k] += add
                left_budget -= add
            break
        quotas = {k: left_budget * remaining[k] / weight_sum for k in avail}
        gained = 0
        for k in avail:
            inc = min(upper[k] - base[k], int(quotas[k]))
            if inc > 0:
                base[k] += inc
                left_budget -= inc
                gained += inc
        if left_budget <= 0:
            break
        if gained == 0:
            order = sorted(
                [k for k in avail if base[k] < upper[k]],
                key=lambda k: (quotas[k] - int(quotas[k]), remaining[k] - base[k], remaining[k]),
                reverse=True,
            )
            for k in order:
                if left_budget <= 0:
                    break
                base[k] += 1
                left_budget -= 1

    attr = {k: max(0, remaining[k] - base[k]) for k in keys}
    return base, attr


_SAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def _safe_filename_stem(name: str, fallback: str = "protagonist") -> str:
    cleaned = _SAFE_FILENAME_RE.sub("_", str(name or "").strip()).strip(" ._")
    return cleaned[:64] or fallback
