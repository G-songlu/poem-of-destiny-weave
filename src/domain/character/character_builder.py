"""角色工作台构造与静态安全生成模块（M3）。

提供确定性、零执行（Zero-Execution）的角色 EJS 模板生成、
CharInfo Viewer v2 名片块生成、AI 自动填表结果清洗、
三态静态省流预览、快速合规预检、现有条目反向提取以及独立单条目导出。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.protocol.auditor import BAD_DAMAGE_SUBTYPE_RE, DIRECT_ATTR_RE
from src.core.db import DEFAULT_DB_PATH, get_connection
from src.protocol.rules_baseline import QUALITY_ORDER, TIER_ORDER, extract_rules_baseline
from src.core.safety import sha256_text
from src.core.scanner import invoke_node_ejs_parser

STAIR_TYPES = ("无", "要素", "权能", "法则")
QUALITY_SET = set(QUALITY_ORDER)
LAW_PREFIX_RE = re.compile(r"^(?:被动|主动)\s*[·:：]\s*")
ACTION_COST_HINT_RE = re.compile(r"(攻击|动作|反应|免费动作|次要动作|被动|无消耗|^无$)")
MACRO_PATTERNS_RE = re.compile(r"\{\{.*?\}\}|<(?:user|char)>", re.IGNORECASE)
SAFE_IDENT_RE = re.compile(r"[^a-zA-Z0-9_]")
LIFE_TIER_RE = re.compile(r"(?:第\s*|T\s*)?([1-7一二三四五六七])\s*(?:层级|层|阶)?(?:[\s_（(\[].*)?", re.IGNORECASE)
LEVEL_RE = re.compile(r"(?:Lv\.?\s*)?(\d+)(?:\s*级)?", re.IGNORECASE)
ASCENSION_KIND_TO_CN = {
    "element": "要素",
    "要素": "要素",
    "power": "权能",
    "权能": "权能",
    "law": "法则",
    "法则": "法则",
    "divinity": "神位",
    "神位": "神位",
    "godly_rank": "神位",
    "godlyRank": "神位",
    "domain": "神国",
    "神国": "神国",
    "god_kingdom": "神国",
    "godKingdom": "神国",
}
ASCENSION_VALID_KINDS = {"element", "要素", "power", "权能", "law", "法则", "divinity", "神位", "domain", "神国"}


def _strip_macro_delimiters(text: str) -> str:
    """移除不适合出现在 JS 标识或脚本中的模板定界符与宏。"""
    s = str(text or "")
    s = s.replace("<%", "").replace("%>", "").replace("{{", "").replace("}}", "")
    return s.strip()


def _sanitize_role_var(raw: Any, fallback_seed: str = "") -> str:
    """规范化 `_role_<var>` 标识，确保为合法安全的 JS 标识符片段。"""
    s = SAFE_IDENT_RE.sub("_", str(raw or "").strip()).strip("_")
    if not s:
        if fallback_seed:
            s = "char_" + sha256_text(fallback_seed)[:8]
        else:
            s = "custom"
    if s[0].isdigit():
        s = "r_" + s
    return s[:48]


def _default_character_comment(char_name: Any) -> str:
    clean_name = _strip_macro_delimiters(char_name or "") or "未命名角色"
    if re.match(r"^(?:\[[^\]\n］]+[\]］]|【[^】\n]+】)*[\[【]角色(?:档案)?[\]】］]", clean_name):
        return clean_name
    return f"[角色]{clean_name}"


def _normalize_quality(val: Any) -> str:
    q = str(val or "").strip()
    if q == "唯一" or q.casefold() in {"unique", "only"}:
        return "唯一"
    if q in QUALITY_SET:
        return q
    if "唯一" in q:
        return "唯一"
    for candidate in QUALITY_ORDER:
        if candidate in q:
            return candidate
    return "普通"


def _normalize_tags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    elif isinstance(raw, str):
        items = [x.strip() for x in raw.replace("，", ",").split(",")]
    else:
        items = []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        clean = _strip_macro_delimiters(item)
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _clean_nested_value(val: Any) -> Any:
    """递归剥离嵌套字典/列表字符串中的模板定界符与宏。"""
    if isinstance(val, str):
        return _strip_macro_delimiters(val)
    if isinstance(val, list):
        return [_clean_nested_value(item) for item in val]
    if isinstance(val, dict):
        cleaned: dict[str, Any] = {}
        for k, v in val.items():
            ck = _strip_macro_delimiters(k)
            if ck:
                cleaned[ck] = _clean_nested_value(v)
        return cleaned
    return val


def _normalize_life_tier(val: Any) -> int | None:
    """将 1..7 整数、数字串或中文层级（如“第三层级”“3阶”“三层”）归一化为 1..7 整数。"""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val if 1 <= val <= 7 else None
    if isinstance(val, float):
        if val.is_integer() and 1 <= int(val) <= 7:
            return int(val)
        return None
    if isinstance(val, str):
        s = _strip_macro_delimiters(val)
        m = LIFE_TIER_RE.fullmatch(s)
        if m:
            token = m.group(1)
            tier = TIER_ORDER.get(token) or int(token)
            return tier if 1 <= tier <= 7 else None
    return None


def _normalize_level(val: Any) -> int | None:
    """将正整数或“Lv.10”“10级”等归一化为正整数。"""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val if val >= 1 else None
    if isinstance(val, float):
        if val.is_integer() and int(val) >= 1:
            return int(val)
        return None
    if isinstance(val, str):
        s = _strip_macro_delimiters(val)
        m = LEVEL_RE.fullmatch(s)
        if m:
            num = int(m.group(1))
            return num if num >= 1 else None
    return None


def _clean_scalar_metric(val: Any) -> int | float | str | None:
    """清洗威力/攻防/距离等数值或短文本字段。"""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        return val if val == val and abs(val) != float("inf") else None
    if isinstance(val, str):
        s = _strip_macro_delimiters(val)
        return s or None
    return None


def _clean_text_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        out: list[str] = []
        for item in raw:
            s = _strip_macro_delimiters(item)
            if s:
                out.append(s)
        return out
    if isinstance(raw, str):
        s = _strip_macro_delimiters(raw)
        return [s] if s else []
    return []


def _normalize_effects(item: dict[str, Any], default_key: str = "核心效果") -> dict[str, Any] | list[dict[str, str]]:
    """同时支持列表型 [{name, text}] / [{key, val}]、字典型 {k: v} 与字符串型。"""
    raw_eff = item.get("effects")
    if raw_eff is None:
        raw_eff = item.get("效果")

    if isinstance(raw_eff, list):
        rows: list[dict[str, str]] = []
        for row in raw_eff:
            if isinstance(row, dict):
                ename = _strip_macro_delimiters(row.get("name") or row.get("key") or row.get("名称") or "")
                has_text_field = any(k in row for k in ("text", "val", "value", "描述"))
                if ename or has_text_field:
                    raw_text = row.get("text")
                    if raw_text is None:
                        raw_text = row.get("val")
                    if raw_text is None:
                        raw_text = row.get("value")
                    if raw_text is None:
                        raw_text = row.get("描述")
                    if isinstance(raw_text, str):
                        etext = _strip_macro_delimiters(raw_text)
                    elif isinstance(raw_text, (dict, list)):
                        etext = json.dumps(_clean_nested_value(raw_text), ensure_ascii=False)
                    elif raw_text is not None:
                        etext = _strip_macro_delimiters(str(raw_text))
                    else:
                        etext = ""
                    if ename or etext:
                        rows.append({"name": ename or default_key, "text": etext})
                else:
                    for k, v in row.items():
                        ck = _strip_macro_delimiters(k)
                        if not ck:
                            continue
                        if isinstance(v, str):
                            cv = _strip_macro_delimiters(v)
                        elif isinstance(v, (dict, list)):
                            cv = json.dumps(_clean_nested_value(v), ensure_ascii=False)
                        elif v is not None:
                            cv = _strip_macro_delimiters(str(v))
                        else:
                            cv = ""
                        if cv:
                            rows.append({"name": ck, "text": cv})
            elif isinstance(row, str):
                etext = _strip_macro_delimiters(row)
                if etext:
                    rows.append({"name": default_key, "text": etext})
        if rows:
            return rows

    effs: dict[str, Any] = {}
    eff_list = item.get("effectsList")
    if isinstance(eff_list, list) and eff_list:
        for row in eff_list:
            if not isinstance(row, dict):
                continue
            k = _strip_macro_delimiters(row.get("key") or row.get("name") or "")
            v = row.get("val") if "val" in row else row.get("text", "")
            if k:
                effs[k] = _clean_nested_value(v)
        if effs:
            return effs

    if isinstance(raw_eff, dict):
        for k, v in raw_eff.items():
            ck = _strip_macro_delimiters(k)
            if ck:
                effs[ck] = _clean_nested_value(v)
        if effs:
            return effs

    if isinstance(raw_eff, str):
        clean_str = _strip_macro_delimiters(raw_eff)
        if clean_str:
            return {default_key: clean_str}

    desc = _strip_macro_delimiters(item.get("description") or item.get("desc") or item.get("描述") or "")
    if desc:
        return {default_key: desc}
    return {}


def _effects_to_ejs_dict(effects: Any, default_key: str = "效果") -> dict[str, Any]:
    """将列表型或字典型 effects 转为 EJS 对象字典，同名词条自动加序号避免覆盖。"""
    if isinstance(effects, dict):
        return {k: v for k, v in effects.items() if str(k).strip()}
    if isinstance(effects, list):
        out: dict[str, Any] = {}
        counts: dict[str, int] = {}
        for row in effects:
            if isinstance(row, dict):
                base_name = _strip_macro_delimiters(row.get("name") or row.get("key") or "") or default_key
                val = row.get("text") if "text" in row else row.get("val", "")
            elif isinstance(row, str) and row.strip():
                base_name = default_key
                val = _strip_macro_delimiters(row)
            else:
                continue
            key = base_name
            if key in out:
                idx = counts.get(base_name, 1) + 1
                while f"{base_name}({idx})" in out:
                    idx += 1
                counts[base_name] = idx
                key = f"{base_name}({idx})"
            else:
                counts[base_name] = 1
            out[key] = val
        return out
    if isinstance(effects, str) and effects.strip():
        return {default_key: _strip_macro_delimiters(effects)}
    return {}


def _effects_as_pairs(effects: Any) -> list[tuple[str, str]]:
    """统一读取 dict/list 形态 effects 为 (name, text) 列表，供登神回填使用。"""
    pairs: list[tuple[str, str]] = []
    if isinstance(effects, list):
        for row in effects:
            if isinstance(row, dict):
                k = str(row.get("name") or row.get("key") or "").strip()
                v = row.get("text") if "text" in row else row.get("val", "")
                vs = v.strip() if isinstance(v, str) else (json.dumps(v, ensure_ascii=False) if v is not None else "")
                if k or vs:
                    pairs.append((k, vs))
            elif isinstance(row, str) and row.strip():
                pairs.append(("", row.strip()))
    elif isinstance(effects, dict):
        for k, v in effects.items():
            ks = str(k).strip()
            vs = v.strip() if isinstance(v, str) else (json.dumps(v, ensure_ascii=False) if v is not None else "")
            if ks or vs:
                pairs.append((ks, vs))
    elif isinstance(effects, str) and effects.strip():
        pairs.append(("", effects.strip()))
    return pairs


def _strip_law_prefix(text: Any) -> str:
    s = _strip_macro_delimiters(text or "")
    while LAW_PREFIX_RE.match(s):
        s = LAW_PREFIX_RE.sub("", s, count=1).strip()
    return s


def _safe_int(val: Any, default: int = 1, minimum: int = 1) -> int:
    try:
        num = int(float(val))
    except (TypeError, ValueError):
        return default
    return max(minimum, num)


def extract_json_from_ai_text(raw_text: str) -> dict[str, Any]:
    """从 AI 回复文本中健壮提取 JSON 对象（容忍 Markdown 代码围栏与前后说明）。"""
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("AI 返回内容为空")

    # 优先剥离 ```json ... ``` 或 ``` ... ```
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("未能从 AI 回复中解析出有效的 JSON 对象")
        parsed = json.loads(text[start : end + 1])

    if not isinstance(parsed, dict):
        raise ValueError("AI 返回的 JSON 顶层必须是对象")
    return parsed


def _normalize_ascension_item(asc: dict[str, Any], fallback_stair: str = "无") -> tuple[str, dict[str, Any]] | None:
    """清洗单条现代登神项，返回 (中文kind, 标准化dict)。"""
    aname = _strip_macro_delimiters(asc.get("name") or asc.get("名称") or "")
    if not aname:
        return None
    raw_kind = _strip_macro_delimiters(asc.get("kind") or asc.get("type") or asc.get("类型") or "")
    kind_cn = ASCENSION_KIND_TO_CN.get(raw_kind, "")
    if not kind_cn and fallback_stair in ("要素", "权能", "法则"):
        kind_cn = fallback_stair
        preserved_kind = fallback_stair
    elif kind_cn:
        preserved_kind = raw_kind if raw_kind in ASCENSION_VALID_KINDS else kind_cn
    else:
        return None

    cost_val = _strip_macro_delimiters(asc.get("costText") or asc.get("cost") or asc.get("消耗") or "")
    desc_val = _strip_macro_delimiters(asc.get("description") or asc.get("desc") or asc.get("描述") or "")
    tags_val = _normalize_tags(asc.get("tagsList") or asc.get("tags") or asc.get("标签"))

    has_explicit_effects = any(asc.get(k) is not None for k in ("effects", "effectsList", "效果"))
    effects_val: dict[str, Any] | list[dict[str, str]]
    if has_explicit_effects:
        raw_e = asc.get("effects")
        if isinstance(raw_e, list) and not raw_e and not asc.get("effectsList") and not asc.get("效果"):
            effects_val = []
        else:
            effects_val = _normalize_effects(asc, default_key="效果")
    else:
        built_effs: list[dict[str, str]] = []
        if kind_cn == "法则":
            p_name = _strip_law_prefix(asc.get("passiveName") or "")
            p_val = _strip_macro_delimiters(asc.get("passiveVal") or asc.get("passive") or "")
            a_name = _strip_law_prefix(asc.get("activeName") or "")
            a_val = _strip_macro_delimiters(asc.get("activeVal") or asc.get("active") or "")
            if p_val:
                built_effs.append({"name": f"被动·{p_name}" if p_name else "被动", "text": p_val})
            if a_val:
                built_effs.append({"name": f"主动·{a_name}" if a_name else "主动", "text": a_val})
        elif kind_cn == "要素":
            p_val = _strip_macro_delimiters(asc.get("passive") or asc.get("passiveVal") or "")
            if p_val:
                built_effs.append({"name": "被动效果", "text": p_val})
        elif kind_cn == "权能":
            a_val = _strip_macro_delimiters(asc.get("activeVal") or asc.get("active") or "")
            if a_val:
                built_effs.append({"name": "主动效果", "text": a_val})
        effects_val = built_effs

    item_out: dict[str, Any] = {
        "kind": preserved_kind,
        "name": aname,
    }
    raw_quality = asc.get("quality") or asc.get("品质")
    if raw_quality:
        item_out["quality"] = _normalize_quality(raw_quality)
    raw_type = _strip_macro_delimiters(asc.get("type") or asc.get("类型") or "")
    if raw_type and raw_type not in ASCENSION_KIND_TO_CN:
        item_out["type"] = raw_type
    if cost_val:
        item_out["costText"] = cost_val
        item_out["cost"] = cost_val
    if tags_val:
        item_out["tags"] = tags_val
    item_out["effects"] = effects_val
    item_out["description"] = desc_val
    item_out["desc"] = desc_val

    form_val = _strip_macro_delimiters(asc.get("form") or "")
    if form_val:
        item_out["form"] = form_val
    forms_val = _clean_text_list(asc.get("forms"))
    if forms_val:
        item_out["forms"] = forms_val
    exc_reason = _strip_macro_delimiters(
        asc.get("exceptionReason") or asc.get("承载依据") or asc.get("附加依据") or asc.get("越阶说明") or ""
    )
    if exc_reason:
        item_out["exceptionReason"] = exc_reason
    return kind_cn, item_out


def _infer_stair_type(
    stair_type: str,
    ascensions_pairs: list[tuple[str, dict[str, Any]]],
    elements_out: list[dict[str, str]],
    power_name: str,
    laws_out: list[dict[str, str]],
    throne_name: str,
    domain_name: str,
) -> str:
    if stair_type in STAIR_TYPES and stair_type != "无":
        return stair_type
    kinds = {k for k, _ in ascensions_pairs}
    if kinds & {"法则", "神位", "神国"}:
        return "法则"
    if "权能" in kinds:
        return "权能"
    if "要素" in kinds:
        return "要素"
    if laws_out or throne_name or domain_name:
        return "法则"
    if power_name:
        return "权能"
    if elements_out:
        return "要素"
    return "无"


def sanitize_ai_character_payload(payload: Any) -> dict[str, Any]:
    """清洗并标准化角色表单草稿（支持字符串或 dict），消除注入风险与畸形字段。"""
    data = extract_json_from_ai_text(payload) if isinstance(payload, str) else payload
    if not isinstance(data, dict):
        raise ValueError("角色数据必须是对象或 JSON 字符串")

    name = _strip_macro_delimiters(data.get("name") or "") or "未命名角色"
    role_var = _sanitize_role_var(data.get("roleVar"), fallback_seed=name)

    stair_type = str(data.get("stairType") or "无").strip()
    if stair_type not in STAIR_TYPES:
        stair_type = "无"

    elements_out: list[dict[str, str]] = []
    for elem in (data.get("elementsList") or []):
        if not isinstance(elem, dict):
            continue
        ename = _strip_macro_delimiters(elem.get("name") or "")
        if not ename:
            continue
        elements_out.append(
            {
                "name": ename,
                "passive": _strip_macro_delimiters(elem.get("passive") or ""),
                "desc": _strip_macro_delimiters(elem.get("desc") or elem.get("description") or ""),
            }
        )

    power_name = _strip_macro_delimiters(data.get("powerName") or data.get("stairName") or "")
    power_active = _strip_macro_delimiters(data.get("powerActive") or data.get("stairActive") or "")
    power_desc = _strip_macro_delimiters(data.get("powerDesc") or data.get("stairDesc") or "")

    laws_in = data.get("lawsList")
    if not isinstance(laws_in, list):
        laws_in = []
    if not laws_in and data.get("lawName"):
        laws_in = [
            {
                "name": data.get("lawName"),
                "passiveName": data.get("passiveName", ""),
                "passiveVal": data.get("lawPassive", ""),
                "activeName": data.get("activeName", ""),
                "activeVal": data.get("lawActive", ""),
                "desc": data.get("lawDesc", ""),
            }
        ]
    laws_out: list[dict[str, str]] = []
    for law in laws_in:
        if not isinstance(law, dict):
            continue
        lname = _strip_macro_delimiters(law.get("name") or "")
        if not lname:
            continue
        laws_out.append(
            {
                "name": lname,
                "passiveName": _strip_law_prefix(law.get("passiveName") or ""),
                "passiveVal": _strip_macro_delimiters(law.get("passiveVal") or ""),
                "activeName": _strip_law_prefix(law.get("activeName") or ""),
                "activeVal": _strip_macro_delimiters(law.get("activeVal") or ""),
                "desc": _strip_macro_delimiters(law.get("desc") or law.get("description") or ""),
            }
        )

    throne_name = _strip_macro_delimiters(data.get("throneName") or "")
    domain_name = _strip_macro_delimiters(data.get("domainName") or "")
    domain_desc = _strip_macro_delimiters(data.get("domainDesc") or "")

    # 现代 ascensions 列表清洗与双向兼容回填
    asc_pairs: list[tuple[str, dict[str, Any]]] = []
    raw_asc = data.get("ascensions")
    if isinstance(raw_asc, list):
        for row in raw_asc:
            if not isinstance(row, dict):
                continue
            normalized = _normalize_ascension_item(row, fallback_stair=stair_type)
            if normalized is not None:
                asc_pairs.append(normalized)

    stair_type = _infer_stair_type(
        stair_type, asc_pairs, elements_out, power_name, laws_out, throne_name, domain_name
    )

    if asc_pairs:
        # 现代 ascensions -> 自动回填未填写的旧字段
        if not elements_out:
            for kind_cn, asc in asc_pairs:
                if kind_cn != "要素":
                    continue
                pairs = _effects_as_pairs(asc.get("effects"))
                passive_parts = [v for _, v in pairs if v]
                elements_out.append(
                    {
                        "name": asc["name"],
                        "passive": "\n".join(passive_parts),
                        "desc": asc.get("description") or "",
                    }
                )
        if not power_name:
            for kind_cn, asc in asc_pairs:
                if kind_cn != "权能":
                    continue
                pairs = _effects_as_pairs(asc.get("effects"))
                active_parts = [v for _, v in pairs if v]
                power_name = asc["name"]
                power_active = "\n".join(active_parts)
                power_desc = asc.get("description") or ""
                break
        if not laws_out:
            for kind_cn, asc in asc_pairs:
                if kind_cn != "法则":
                    continue
                p_name, a_name = "", ""
                p_vals: list[str] = []
                a_vals: list[str] = []
                for ek, ev in _effects_as_pairs(asc.get("effects")):
                    if ek.startswith("被动"):
                        if not p_name:
                            p_name = _strip_law_prefix(ek)
                        if ev:
                            p_vals.append(ev)
                    elif ek.startswith("主动"):
                        if not a_name:
                            a_name = _strip_law_prefix(ek)
                        if ev:
                            a_vals.append(ev)
                    elif ev:
                        if asc.get("type") == "被动" and not p_vals:
                            p_vals.append(ev)
                        else:
                            a_vals.append(ev)
                laws_out.append(
                    {
                        "name": asc["name"],
                        "passiveName": p_name,
                        "passiveVal": "\n".join(p_vals),
                        "activeName": a_name,
                        "activeVal": "\n".join(a_vals),
                        "desc": asc.get("description") or "",
                    }
                )
        if not throne_name:
            for kind_cn, asc in asc_pairs:
                if kind_cn == "神位":
                    throne_name = asc["name"]
                    break
        if not domain_name:
            for kind_cn, asc in asc_pairs:
                if kind_cn == "神国":
                    domain_name = asc["name"]
                    if not domain_desc:
                        domain_desc = asc.get("description") or "\n".join(
                            v for _, v in _effects_as_pairs(asc.get("effects")) if v
                        )
                    break
        ascensions_out = [item for _, item in asc_pairs]
    else:
        # 旧字段 -> 自动映射填充现代 ascensions 列表
        ascensions_out = []
        if stair_type == "要素":
            for elem in elements_out:
                ascensions_out.append(
                    {
                        "kind": "要素",
                        "name": elem["name"],
                        "type": "被动",
                        "costText": "无",
                        "cost": "无",
                        "effects": [{"name": "被动效果", "text": elem["passive"]}] if elem["passive"] else [],
                        "description": elem["desc"],
                        "desc": elem["desc"],
                    }
                )
        elif stair_type == "权能" and power_name:
            ascensions_out.append(
                {
                    "kind": "权能",
                    "name": power_name,
                    "type": "主动",
                    "effects": [{"name": "主动效果", "text": power_active}] if power_active else [],
                    "description": power_desc,
                    "desc": power_desc,
                }
            )
        elif stair_type == "法则":
            for law in laws_out:
                law_effs: list[dict[str, str]] = []
                if law["passiveVal"]:
                    p_key = f"被动·{law['passiveName']}" if law["passiveName"] else "被动"
                    law_effs.append({"name": p_key, "text": law["passiveVal"]})
                if law["activeVal"]:
                    a_key = f"主动·{law['activeName']}" if law["activeName"] else "主动"
                    law_effs.append({"name": a_key, "text": law["activeVal"]})
                ascensions_out.append(
                    {
                        "kind": "法则",
                        "name": law["name"],
                        "effects": law_effs,
                        "description": law["desc"],
                        "desc": law["desc"],
                    }
                )
            if throne_name:
                ascensions_out.append(
                    {
                        "kind": "神位",
                        "name": throne_name,
                        "effects": [],
                        "description": "",
                        "desc": "",
                    }
                )
            if domain_name:
                ascensions_out.append(
                    {
                        "kind": "神国",
                        "name": domain_name,
                        "effects": [],
                        "description": domain_desc,
                        "desc": domain_desc,
                    }
                )

    skills_out: list[dict[str, Any]] = []
    for sk in (data.get("skills") or []):
        if not isinstance(sk, dict):
            continue
        sname = _strip_macro_delimiters(sk.get("name") or sk.get("名称") or "")
        if not sname:
            continue
        stype = _strip_macro_delimiters(sk.get("type") or sk.get("类型") or "主动") or "主动"
        cost = _strip_macro_delimiters(sk.get("costText") or sk.get("cost") or sk.get("消耗") or "")
        if not cost:
            cost = "无" if "被动" in stype else "动作: 无消耗"
        desc_val = _strip_macro_delimiters(sk.get("description") or sk.get("desc") or sk.get("描述") or "")
        skill_card: dict[str, Any] = {
            "name": sname,
            "quality": _normalize_quality(sk.get("quality") or sk.get("品质")),
            "type": stype,
            "costText": cost,
            "cost": cost,
            "tags": _normalize_tags(sk.get("tagsList") or sk.get("tags") or sk.get("标签")),
            "effects": _normalize_effects(sk, default_key="核心效果"),
            "description": desc_val,
            "desc": desc_val,
        }
        power_val = _clean_scalar_metric(sk.get("power") if sk.get("power") is not None else sk.get("威力"))
        if power_val is not None:
            skill_card["power"] = power_val
        damage_type = sk.get("damageType") if sk.get("damageType") is not None else sk.get("伤害类型")
        if isinstance(damage_type, str) and _strip_macro_delimiters(damage_type):
            skill_card["damageType"] = _strip_macro_delimiters(damage_type)
        elif isinstance(damage_type, list):
            cleaned_dt = _clean_text_list(damage_type)
            if cleaned_dt:
                skill_card["damageType"] = cleaned_dt
        if isinstance(sk.get("damageTypes"), list):
            cleaned_dts = _clean_text_list(sk.get("damageTypes"))
            if cleaned_dts:
                skill_card["damageTypes"] = cleaned_dts
        for str_key in ("form", "actionType", "target", "targetType", "powerQuality"):
            sval = _strip_macro_delimiters(sk.get(str_key) or "")
            if sval:
                skill_card[str_key] = sval
        range_val = _clean_scalar_metric(sk.get("range"))
        if range_val is not None:
            skill_card["range"] = range_val
        forms_val = _clean_text_list(sk.get("forms"))
        if forms_val:
            skill_card["forms"] = forms_val
        raw_control = sk.get("control")
        if isinstance(raw_control, list):
            cleaned_ctrl = _clean_text_list(raw_control)
            if cleaned_ctrl:
                skill_card["control"] = cleaned_ctrl
        elif isinstance(raw_control, str) and _strip_macro_delimiters(raw_control):
            skill_card["control"] = _strip_macro_delimiters(raw_control)
        exc_reason = _strip_macro_delimiters(
            sk.get("exceptionReason") or sk.get("承载依据") or sk.get("附加依据") or sk.get("越阶说明") or ""
        )
        if exc_reason:
            skill_card["exceptionReason"] = exc_reason
        if isinstance(sk.get("costs"), list) and sk["costs"]:
            cleaned_costs = [_clean_nested_value(c) for c in sk["costs"] if isinstance(c, dict) and c]
            if cleaned_costs:
                skill_card["costs"] = cleaned_costs
        if isinstance(sk.get("powerInTags"), bool):
            skill_card["powerInTags"] = sk["powerInTags"]
        skills_out.append(skill_card)

    def _iter_named_dicts(raw_group: Any) -> list[dict[str, Any]]:
        if isinstance(raw_group, list):
            return [row for row in raw_group if isinstance(row, dict)]
        if isinstance(raw_group, dict):
            return [{"name": k, **v} for k, v in raw_group.items() if isinstance(v, dict)]
        return []

    equip_out: list[dict[str, Any]] = []
    primary_equip_names: set[str] = set()
    for is_legacy, raw_group in ((False, data.get("equipment")), (True, data.get("gears"))):
        for gr in _iter_named_dicts(raw_group):
            gname = _strip_macro_delimiters(gr.get("name") or gr.get("名称") or "")
            if not gname:
                continue
            if is_legacy and gname in primary_equip_names:
                continue
            if not is_legacy:
                primary_equip_names.add(gname)
            gdesc = _strip_macro_delimiters(gr.get("description") or gr.get("desc") or gr.get("描述") or "")
            gear_card: dict[str, Any] = {
                "name": gname,
                "quality": _normalize_quality(gr.get("quality") or gr.get("品质")),
                "type": _strip_macro_delimiters(gr.get("type") or gr.get("类型") or ""),
                "slot": _strip_macro_delimiters(
                    gr.get("slot") or gr.get("位置") or gr.get("部位") or gr.get("穿戴部位") or ""
                ),
                "tags": _normalize_tags(gr.get("tagsList") or gr.get("tags") or gr.get("标签")),
                "effects": _normalize_effects(gr, default_key="属性效果"),
                "description": gdesc,
                "desc": gdesc,
            }
            atk_val = _clean_scalar_metric(gr.get("attack") if gr.get("attack") is not None else gr.get("攻击"))
            if atk_val is not None:
                gear_card["attack"] = atk_val
            def_val = _clean_scalar_metric(gr.get("defense") if gr.get("defense") is not None else gr.get("防御"))
            if def_val is not None:
                gear_card["defense"] = def_val
            form_val = _strip_macro_delimiters(gr.get("form") or "")
            if form_val:
                gear_card["form"] = form_val
            forms_val = _clean_text_list(gr.get("forms"))
            if forms_val:
                gear_card["forms"] = forms_val
            exc_reason = _strip_macro_delimiters(
                gr.get("exceptionReason") or gr.get("承载依据") or gr.get("附加依据") or gr.get("越阶说明") or ""
            )
            if exc_reason:
                gear_card["exceptionReason"] = exc_reason
            equip_out.append(gear_card)

    items_out: list[dict[str, Any]] = []
    for it in _iter_named_dicts(data.get("items")):
        iname = _strip_macro_delimiters(it.get("name") or it.get("名称") or "")
        if not iname:
            continue
        raw_qty = it.get("quantity")
        if raw_qty is None or raw_qty == "":
            raw_qty = it.get("count")
        if raw_qty is None or raw_qty == "":
            raw_qty = it.get("数量")
        qty = _safe_int(raw_qty, default=1, minimum=1)
        idesc = _strip_macro_delimiters(it.get("description") or it.get("desc") or it.get("描述") or "")
        item_card: dict[str, Any] = {
            "name": iname,
            "quality": _normalize_quality(it.get("quality") or it.get("品质")),
            "type": _strip_macro_delimiters(it.get("type") or it.get("类型") or ""),
            "quantity": qty,
            "count": qty,
            "tags": _normalize_tags(it.get("tagsList") or it.get("tags") or it.get("标签")),
            "effects": _normalize_effects(it, default_key="效果"),
            "description": idesc,
            "desc": idesc,
        }
        exc_reason = _strip_macro_delimiters(
            it.get("exceptionReason") or it.get("承载依据") or it.get("附加依据") or it.get("越阶说明") or ""
        )
        if exc_reason:
            item_card["exceptionReason"] = exc_reason
        items_out.append(item_card)

    assets_out: list[dict[str, Any]] = []
    for ast in _iter_named_dicts(data.get("assets")):
        aname = _strip_macro_delimiters(ast.get("name") or ast.get("名称") or "")
        if not aname:
            continue
        children_out: list[dict[str, Any]] = []
        sub_assets: dict[str, Any] = {}
        raw_children = (
            ast.get("children")
            or ast.get("internalAssetsList")
            or ast.get("subAssets")
            or ast.get("内部资产")
        )
        for ia in _iter_named_dicts(raw_children):
            ianame = _strip_macro_delimiters(ia.get("name") or ia.get("名称") or "")
            if not ianame:
                continue
            ia_raw_qty = ia.get("quantity")
            if ia_raw_qty is None or ia_raw_qty == "":
                ia_raw_qty = ia.get("count")
            if ia_raw_qty is None or ia_raw_qty == "":
                ia_raw_qty = ia.get("数量")
            ia_qty = _safe_int(ia_raw_qty, default=1, minimum=1)
            ia_quality = _normalize_quality(ia.get("quality") or ia.get("品质"))
            ia_tags = _normalize_tags(ia.get("tagsList") or ia.get("tags") or ia.get("标签"))
            ia_effects = _normalize_effects(ia, default_key="效果")
            ia_desc = _strip_macro_delimiters(ia.get("description") or ia.get("desc") or ia.get("描述") or "")
            ia_space = _strip_macro_delimiters(
                ia.get("space") or ia.get("totalSpace") or ia.get("总占用空间") or ia.get("总空间") or ""
            )
            child_card: dict[str, Any] = {
                "name": ianame,
                "quality": ia_quality,
                "tags": ia_tags,
                "quantity": ia_qty,
                "count": ia_qty,
                "effects": ia_effects,
                "description": ia_desc,
                "desc": ia_desc,
                "space": ia_space,
                "totalSpace": ia_space,
            }
            ia_type = _strip_macro_delimiters(ia.get("type") or ia.get("类型") or "")
            if ia_type:
                child_card["type"] = ia_type
            children_out.append(child_card)
            sub_assets[ianame] = {
                "品质": ia_quality,
                "标签": ia_tags,
                "数量": ia_qty,
                "效果": _effects_to_ejs_dict(ia_effects, default_key="效果"),
                "描述": ia_desc,
                "总占用空间": ia_space,
            }

        space_val = _strip_macro_delimiters(ast.get("space") or ast.get("totalSpace") or ast.get("总空间") or "")
        adesc = _strip_macro_delimiters(ast.get("description") or ast.get("desc") or ast.get("描述") or "")
        assets_out.append(
            {
                "name": aname,
                "quality": _normalize_quality(ast.get("quality") or ast.get("品质")),
                "type": _strip_macro_delimiters(ast.get("type") or ast.get("类型") or ""),
                "tags": _normalize_tags(ast.get("tagsList") or ast.get("tags") or ast.get("标签")),
                "space": space_val,
                "totalSpace": space_val,
                "settlement": _strip_macro_delimiters(ast.get("settlement") or ast.get("结算") or ""),
                "description": adesc,
                "desc": adesc,
                "location": _strip_macro_delimiters(ast.get("location") or ast.get("位置") or ""),
                "children": children_out,
                "subAssets": sub_assets,
            }
        )

    vp_in = data.get("viewerProfile") if isinstance(data.get("viewerProfile"), dict) else {}
    gallery_out: list[dict[str, Any]] = []
    for idx, img in enumerate(vp_in.get("gallery") or []):
        if not isinstance(img, dict):
            continue
        sources = [
            _strip_macro_delimiters(s)
            for s in (img.get("sources") or [])
            if str(s or "").strip()
        ]
        title = _strip_macro_delimiters(img.get("title") or "") or (
            "主立绘" if idx == 0 else f"备用立绘 {idx + 1}"
        )
        if sources or img.get("title"):
            gallery_out.append({"title": title, "sources": sources})

    meta_in = vp_in.get("metadata") if isinstance(vp_in.get("metadata"), dict) else {}
    meta_out: dict[str, Any] = {}
    for mk in ("author", "version", "author_note", "sex", "race"):
        val = str(meta_in.get(mk) or "").strip()
        if val:
            meta_out[mk] = val.replace("<%", "").replace("%>", "").replace("{{", "").replace("}}", "")
    stories = []
    for sec in (meta_in.get("story_sections") or []):
        if not isinstance(sec, dict):
            continue
        stitle = _strip_macro_delimiters(sec.get("title") or "")
        scontent = str(sec.get("content") or "").strip().replace("<%", "").replace("%>", "").replace("{{", "").replace("}}", "")
        if stitle or scontent:
            stories.append({"title": stitle, "content": scontent})
    if stories:
        meta_out["story_sections"] = stories

    viewer_out = {
        "characterName": _strip_macro_delimiters(vp_in.get("characterName") or "") or name,
        "avatarUrl": _strip_macro_delimiters(vp_in.get("avatarUrl") or ""),
        "coverUrl": _strip_macro_delimiters(vp_in.get("coverUrl") or ""),
        "raceColor": _strip_macro_delimiters(vp_in.get("raceColor") or ""),
        "tierColor": _strip_macro_delimiters(vp_in.get("tierColor") or ""),
        "entranceQuote": _strip_macro_delimiters(vp_in.get("entranceQuote") or ""),
        "galleryPackUrl": _strip_macro_delimiters(vp_in.get("galleryPackUrl") or ""),
        "gallery": gallery_out,
        "metadata": meta_out,
    }

    result: dict[str, Any] = {
        "name": name,
        "roleVar": role_var,
        "comment": _strip_macro_delimiters(data.get("comment") or "") or _default_character_comment(name),
        "keys": _normalize_tags(data.get("keys")) or [name],
        "mainContent": str(data.get("mainContent") or "").strip(),
        "foldedContent": str(data.get("foldedContent") or "").strip(),
        "hasViewerProfile": bool(data.get("hasViewerProfile")),
        "viewerProfile": viewer_out,
        "stairType": stair_type,
        "elementsList": elements_out,
        "powerName": power_name,
        "powerActive": power_active,
        "powerDesc": power_desc,
        "lawsList": laws_out,
        "throneName": throne_name,
        "domainName": domain_name,
        "domainDesc": domain_desc,
        "ascensions": ascensions_out,
        "skills": skills_out,
        "equipment": equip_out,
        "gears": [dict(x) for x in equip_out],
        "items": items_out,
        "assets": assets_out,
        "extractNotes": str(data.get("extractNotes") or "").strip(),
    }

    # 现代顶层面板字段：仅在入参提供且有效时清洗保留，不破坏旧 M3 表单结构
    raw_tier = next(
        (data.get(k) for k in ("lifeTier", "life_tier", "tier", "生命层级") if data.get(k) is not None),
        None,
    )
    life_tier = _normalize_life_tier(raw_tier)
    if life_tier is not None:
        result["lifeTier"] = life_tier

    raw_level = data.get("level") if data.get("level") is not None else data.get("等级")
    level = _normalize_level(raw_level)
    if level is not None:
        result["level"] = level

    raw_attrs = next(
        (data.get(k) for k in ("attributes", "属性", "五维属性") if data.get(k) is not None),
        None,
    )
    if isinstance(raw_attrs, dict):
        cleaned_attrs = {
            k: v for k, v in _clean_nested_value(raw_attrs).items() if v is not None and v != ""
        }
        if cleaned_attrs:
            result["attributes"] = cleaned_attrs
    elif isinstance(raw_attrs, list):
        cleaned_attr_list = [
            _clean_nested_value(item) for item in raw_attrs if isinstance(item, dict) and item
        ]
        cleaned_attr_list = [item for item in cleaned_attr_list if item]
        if cleaned_attr_list:
            result["attributes"] = cleaned_attr_list

    raw_attr_details = data.get("attributeDetails")
    if isinstance(raw_attr_details, (dict, list)) and raw_attr_details:
        cleaned_details = _clean_nested_value(raw_attr_details)
        if cleaned_details:
            result["attributeDetails"] = cleaned_details

    raw_res = data.get("resources") if data.get("resources") is not None else data.get("资源")
    if isinstance(raw_res, dict):
        cleaned_res = {
            k: v for k, v in _clean_nested_value(raw_res).items() if v is not None and v != ""
        }
        if cleaned_res:
            result["resources"] = cleaned_res
    elif isinstance(raw_res, list):
        cleaned_res_list = [
            _clean_nested_value(item) for item in raw_res if isinstance(item, dict) and item
        ]
        cleaned_res_list = [item for item in cleaned_res_list if item]
        if cleaned_res_list:
            result["resources"] = cleaned_res_list
    else:
        cn_res: dict[str, Any] = {}
        for cn_key, res_key in (("生命值", "HP"), ("法力值", "MP"), ("体力值", "SP")):
            if data.get(cn_key) is not None and data.get(cn_key) != "":
                cn_res[res_key] = _clean_nested_value(data[cn_key])
        if cn_res:
            result["resources"] = cn_res

    raw_style = data.get("battleStyle") or data.get("战斗风格") or data.get("战斗风格与战术")
    if isinstance(raw_style, str):
        style_text = _strip_macro_delimiters(raw_style)
        if style_text:
            result["battleStyle"] = style_text
    elif isinstance(raw_style, dict):
        style_parts = [
            f"{k}：{v}" for k, v in _clean_nested_value(raw_style).items()
            if isinstance(v, str) and v
        ]
        if style_parts:
            result["battleStyle"] = "\n".join(style_parts)

    raw_race = data.get("race") or data.get("种族")
    if isinstance(raw_race, str):
        race_text = _strip_macro_delimiters(raw_race)
        if race_text:
            result["race"] = race_text

    raw_forms = data.get("forms") if data.get("forms") is not None else data.get("形态")
    if isinstance(raw_forms, list):
        cleaned_forms: list[Any] = []
        for f in raw_forms:
            if isinstance(f, str):
                fs = _strip_macro_delimiters(f)
                if fs:
                    cleaned_forms.append(fs)
            elif isinstance(f, dict) and f:
                cf = _clean_nested_value(f)
                if cf:
                    cleaned_forms.append(cf)
        if cleaned_forms:
            result["forms"] = cleaned_forms

    for bool_key in ("completeLoadout", "strictCover"):
        if isinstance(data.get(bool_key), bool):
            result[bool_key] = data[bool_key]
    for opt_key, aliases in (
        ("bodyLength", ("bodyLength", "体长", "BL")),
        ("beastCoefficient", ("beastCoefficient", "巨兽系数", "MC")),
        ("summonCount", ("summonCount", "初始召唤总数", "N_s")),
        ("divinityStage", ("divinityStage", "神祇阶段")),
    ):
        raw_opt = next((data.get(k) for k in aliases if data.get(k) is not None), None)
        cleaned_opt = _clean_scalar_metric(raw_opt)
        if cleaned_opt is not None:
            result[opt_key] = cleaned_opt
    raw_statuses = data.get("statuses") if data.get("statuses") is not None else data.get("状态效果")
    if isinstance(raw_statuses, (list, dict)) and raw_statuses:
        cleaned_statuses = _clean_nested_value(raw_statuses)
        if cleaned_statuses:
            result["statuses"] = cleaned_statuses
    if isinstance(data.get("specialAdditions"), dict) and data["specialAdditions"]:
        cleaned_additions = _clean_nested_value(data["specialAdditions"])
        if cleaned_additions:
            result["specialAdditions"] = cleaned_additions

    return result


def _safe_json_for_script(obj: Any, indent: int = 2) -> str:
    """将对象序列化为适合放入 EJS `<% ... %>` 脚本内的安全 JSON，阻断宏误触与定界符逃逸。"""
    text = json.dumps(obj, ensure_ascii=False, indent=indent)
    text = text.replace("<%", "<\\%").replace("%>", "%\\>")
    text = text.replace("{{", "{\\{").replace("}}", "}\\}")
    text = re.sub(r"<(user|char)>", r"&lt;\1&gt;", text, flags=re.IGNORECASE)
    return text


def generate_viewer_profile_block(char: dict[str, Any]) -> str:
    """生成 CharInfo Viewer v2 前端名片注入块。"""
    if not char.get("hasViewerProfile"):
        return ""
    vp = char.get("viewerProfile") or {}
    c_name = _strip_macro_delimiters(vp.get("characterName") or char.get("name") or "未命名角色") or "未命名角色"

    profile: dict[str, Any] = {
        "characterName": c_name,
        "avatarUrl": str(vp.get("avatarUrl") or "").strip(),
        "coverUrl": str(vp.get("coverUrl") or "").strip(),
        "raceColor": str(vp.get("raceColor") or "").strip(),
        "tierColor": str(vp.get("tierColor") or "").strip(),
        "entranceQuote": str(vp.get("entranceQuote") or "").strip(),
        "gallery": vp.get("gallery") or [],
    }
    pack_url = str(vp.get("galleryPackUrl") or "").strip()
    if pack_url:
        profile["galleryPackUrl"] = pack_url
    if vp.get("metadata"):
        profile["metadata"] = vp["metadata"]

    profile_json = _safe_json_for_script(profile, indent=2)
    indented = "\n".join("  " + line for line in profile_json.splitlines()).strip()

    lines = [
        "<%# char-info-ejs-builder:start:v2 %>",
        "<%_",
        "{",
        f"  const profile = {indented};",
        "  const npcName = profile.characterName;",
        "  setLocalVar(`char_info.profiles[${JSON.stringify(npcName)}]`, {",
        "    schema_version: 2,",
        "    ...(profile.galleryPackUrl ? { gallery_pack_url: profile.galleryPackUrl } : {}),",
        "    ...(profile.coverUrl ? { cover_url: profile.coverUrl } : {}),",
        "    ...(profile.raceColor ? { custom_racecolor: profile.raceColor } : {}),",
        "    ...(profile.tierColor ? { custom_tiercolor: profile.tierColor } : {}),",
        "    ...(profile.entranceQuote ? { '登场台词': profile.entranceQuote } : {}),",
        "    gallery: profile.gallery.map((image) => ({ title: image.title, sources: image.sources })),",
    ]
    if "metadata" in profile:
        lines.append("    metadata: profile.metadata,")
    lines.extend(
        [
            "  });",
            "  if (profile.avatarUrl) {",
            "    setLocalVar(`status.externalAvatars.partners[${JSON.stringify(npcName)}].url`, profile.avatarUrl);",
            "  }",
            "}",
            "_%>",
            "<%# char-info-ejs-builder:end:v2 %>",
        ]
    )
    return "\n".join(lines)


def _build_structured_payloads(clean: dict[str, Any]) -> dict[str, Any]:
    """将标准化后的草稿转换为世界书变量字典（skillObj / elementObj / gearObj / bagObj / houseObj）。"""
    asc_list = [a for a in (clean.get("ascensions") or []) if isinstance(a, dict) and str(a.get("name") or "").strip()]
    asc_by_kind: dict[str, list[dict[str, Any]]] = {}
    for asc in asc_list:
        raw_kind = str(asc.get("kind") or asc.get("type") or "").strip()
        kind_cn = ASCENSION_KIND_TO_CN.get(raw_kind, "")
        if kind_cn:
            asc_by_kind.setdefault(kind_cn, []).append(asc)

    stair_type = str(clean.get("stairType") or "无").strip()
    if stair_type not in STAIR_TYPES:
        stair_type = "无"
    if stair_type == "无":
        if any(k in asc_by_kind for k in ("法则", "神位", "神国")):
            stair_type = "法则"
        elif "权能" in asc_by_kind:
            stair_type = "权能"
        elif "要素" in asc_by_kind:
            stair_type = "要素"
        elif clean.get("lawsList") or clean.get("throneName") or clean.get("domainName"):
            stair_type = "法则"
        elif clean.get("powerName"):
            stair_type = "权能"
        elif clean.get("elementsList"):
            stair_type = "要素"

    element_obj: dict[str, Any] = {}
    throne_val = ""
    domain_obj: dict[str, str] | None = None

    def _compile_asc_entry(asc: dict[str, Any], default_key: str) -> dict[str, Any]:
        edata = _effects_to_ejs_dict(asc.get("effects"), default_key=default_key)
        cost_text = str(asc.get("costText") or asc.get("cost") or "").strip()
        if cost_text and not (default_key == "被动效果" and cost_text == "无"):
            edata["消耗"] = cost_text
        if asc.get("tags"):
            edata["标签"] = list(asc["tags"])
        desc_text = str(asc.get("description") or asc.get("desc") or "").strip()
        if desc_text:
            edata["描述"] = desc_text
        return edata

    if stair_type == "要素":
        if asc_by_kind.get("要素"):
            for asc in asc_by_kind["要素"]:
                element_obj[asc["name"]] = _compile_asc_entry(asc, default_key="被动效果")
        else:
            for elem in (clean.get("elementsList") or []):
                edata: dict[str, Any] = {}
                if elem.get("passive"):
                    edata["被动效果"] = elem["passive"]
                if elem.get("desc") or elem.get("description"):
                    edata["描述"] = elem.get("desc") or elem.get("description")
                element_obj[elem["name"]] = edata
    elif stair_type == "权能":
        if asc_by_kind.get("权能"):
            for asc in asc_by_kind["权能"]:
                element_obj[asc["name"]] = _compile_asc_entry(asc, default_key="主动效果")
        else:
            pname = clean.get("powerName") or ""
            if pname:
                pdata: dict[str, Any] = {}
                if clean.get("powerActive"):
                    pdata["主动效果"] = clean["powerActive"]
                if clean.get("powerDesc"):
                    pdata["描述"] = clean["powerDesc"]
                element_obj[pname] = pdata
    elif stair_type == "法则":
        if asc_by_kind.get("法则"):
            for asc in asc_by_kind["法则"]:
                element_obj[asc["name"]] = _compile_asc_entry(asc, default_key="效果")
        else:
            for law in (clean.get("lawsList") or []):
                ldata: dict[str, Any] = {}
                p_key = f"被动·{law['passiveName']}" if law.get("passiveName") else "被动"
                a_key = f"主动·{law['activeName']}" if law.get("activeName") else "主动"
                if law.get("passiveVal"):
                    ldata[p_key] = law["passiveVal"]
                if law.get("activeVal"):
                    ldata[a_key] = law["activeVal"]
                if law.get("desc") or law.get("description"):
                    ldata["描述"] = law.get("desc") or law.get("description")
                element_obj[law["name"]] = ldata
        throne_val = str(clean.get("throneName") or "").strip()
        if not throne_val and asc_by_kind.get("神位"):
            throne_val = str(asc_by_kind["神位"][0].get("name") or "").strip()
        domain_name = str(clean.get("domainName") or "").strip()
        domain_desc = str(clean.get("domainDesc") or "").strip()
        if not domain_name and asc_by_kind.get("神国"):
            dom = asc_by_kind["神国"][0]
            domain_name = str(dom.get("name") or "").strip()
            if not domain_desc:
                domain_desc = str(dom.get("description") or dom.get("desc") or "").strip() or "\n".join(
                    v for _, v in _effects_as_pairs(dom.get("effects")) if v
                )
        if domain_name:
            domain_obj = {
                "名称": domain_name,
                "描述": domain_desc,
            }

    skill_obj: dict[str, Any] = {}
    for sk in (clean.get("skills") or []):
        entry: dict[str, Any] = {
            "品质": sk.get("quality", "普通"),
            "类型": sk.get("type", "主动"),
            "消耗": sk.get("costText") or sk.get("cost") or "",
            "标签": sk.get("tags") or [],
            "效果": _effects_to_ejs_dict(sk.get("effects"), default_key="核心效果"),
            "描述": sk.get("description") or sk.get("desc") or "",
        }
        if sk.get("power") is not None and sk.get("power") != "":
            entry["威力"] = sk["power"]
        if sk.get("damageType"):
            entry["伤害类型"] = sk["damageType"]
        skill_obj[sk["name"]] = entry

    gear_obj: dict[str, Any] = {}
    for gr in (clean.get("equipment") or clean.get("gears") or []):
        gentry: dict[str, Any] = {
            "品质": gr.get("quality", "普通"),
            "类型": gr.get("type") or "",
            "标签": gr.get("tags") or [],
            "效果": _effects_to_ejs_dict(gr.get("effects"), default_key="属性效果"),
            "描述": gr.get("description") or gr.get("desc") or "",
            "位置": gr.get("slot") or "",
        }
        if gr.get("attack") is not None and gr.get("attack") != "":
            gentry["攻击"] = gr["attack"]
        if gr.get("defense") is not None and gr.get("defense") != "":
            gentry["防御"] = gr["defense"]
        gear_obj[gr["name"]] = gentry

    bag_obj: dict[str, Any] = {}
    for it in (clean.get("items") or []):
        qty = it.get("quantity")
        if qty is None:
            qty = it.get("count", 1)
        bag_obj[it["name"]] = {
            "品质": it.get("quality", "普通"),
            "类型": it.get("type") or "",
            "数量": qty,
            "标签": it.get("tags") or [],
            "效果": _effects_to_ejs_dict(it.get("effects"), default_key="效果"),
            "描述": it.get("description") or it.get("desc") or "",
        }

    house_obj: dict[str, Any] = {}
    for ast in (clean.get("assets") or []):
        sub_map: dict[str, Any] = {}
        if isinstance(ast.get("subAssets"), dict) and ast["subAssets"]:
            sub_map = dict(ast["subAssets"])
        elif isinstance(ast.get("children"), list) and ast["children"]:
            for child in ast["children"]:
                if not isinstance(child, dict) or not child.get("name"):
                    continue
                c_qty = child.get("quantity") if child.get("quantity") is not None else child.get("count", 1)
                sub_map[child["name"]] = {
                    "品质": child.get("quality", "普通"),
                    "标签": child.get("tags") or [],
                    "数量": c_qty,
                    "效果": _effects_to_ejs_dict(child.get("effects"), default_key="效果"),
                    "描述": child.get("description") or child.get("desc") or "",
                    "总占用空间": child.get("space") or child.get("totalSpace") or "",
                }
        house_obj[ast["name"]] = {
            "品质": ast.get("quality", "普通"),
            "类型": ast.get("type") or "",
            "标签": ast.get("tags") or [],
            "总空间": ast.get("space") or ast.get("totalSpace") or "",
            "结算": ast.get("settlement") or "",
            "描述": ast.get("description") or ast.get("desc") or "",
            "位置": ast.get("location") or "",
            "内部资产": sub_map,
        }

    return {
        "stair_type": stair_type,
        "skill_obj": skill_obj,
        "element_obj": element_obj,
        "throne_val": throne_val,
        "domain_obj": domain_obj,
        "gear_obj": gear_obj,
        "bag_obj": bag_obj,
        "house_obj": house_obj,
    }


def generate_safe_character_ejs(char: dict[str, Any]) -> str:
    """生成安全、幂等、精确匹配、不覆盖旧档数据的角色 EJS。

    关键防护：
    1. 精确边界匹配 `matchCharKey` 替代脆弱的 `includes` 模糊匹配；
    2. 优先使用 `getMessageVar / setMessageVar`（附 `scope: 'message', index: message_id, noCache: true`）防楼层缓存串层，兼容旧宿主回退 `getvar / setvar`；
    3. 幂等标记落位官方唯一合法自定义命名空间 `stat_data.事件._角色初始化.<roleVar>`（向下兼容旧档 `stat_data.系统初始化记录.<roleVar>`）+ `mergeMissing` 仅补缺不覆盖；
    4. 绝不生成 `skillCount` 判断或空 `{}` 背包覆写；脚本块内零 `{{...}}` / `<user>` / `<char>` 宏。
    """
    clean = sanitize_ai_character_payload(char)
    payloads = _build_structured_payloads(clean)

    char_name = clean["name"]
    role_var = clean["roleVar"]
    flag_name = f"_role_{role_var}"
    stair_type = payloads["stair_type"]
    skill_obj = payloads["skill_obj"]
    element_obj = payloads["element_obj"]
    throne_val = payloads["throne_val"]
    domain_obj = payloads["domain_obj"]
    gear_obj = payloads["gear_obj"]
    bag_obj = payloads["bag_obj"]
    house_obj = payloads["house_obj"]

    has_any_inject = bool(
        skill_obj
        or (stair_type != "无" and element_obj)
        or (stair_type == "法则" and (throne_val or domain_obj))
        or gear_obj
        or bag_obj
        or house_obj
    )

    lines: list[str] = []
    viewer_block = generate_viewer_profile_block(clean)
    if viewer_block:
        lines.append(viewer_block)

    lines.extend(
        [
            "<%_{",
            f"  const targetName = {_safe_json_for_script(char_name)};",
            f"  const roleVarKey = {_safe_json_for_script(role_var)};",
            "  const _msgIdx = typeof message_id === 'number' ? message_id : undefined;",
            "  const _varOpt = _msgIdx !== undefined ? { scope: 'message', index: _msgIdx, noCache: true } : { scope: 'message', noCache: true };",
            "  const _readVar = (p, def) => (typeof getMessageVar === 'function' ? getMessageVar(p, { ..._varOpt, defaults: def }) : getvar(p, { defaults: def }));",
            "  const _writeVar = (p, v) => (typeof setMessageVar === 'function' ? setMessageVar(p, v, _varOpt) : setvar(p, v));",
            "  const relations = _readVar('stat_data.关系列表', {}) || {};",
            "  const matchCharKey = (k, target) => {",
            "    const s = String(k || '').trim();",
            "    if (!s || !target) return false;",
            "    if (s === target) return true;",
            "    const escRe = target.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&');",
            "    return new RegExp('(?:^|[\\\\s·・/\\\\-_(（【])' + escRe + '(?:$|[\\\\s·・/\\\\-)）】:：])').test(s);",
            "  };",
            "  const herKey = Object.keys(relations).find((k) => matchCharKey(k, targetName));",
            f"  let {flag_name} = false;",
        ]
    )

    if has_any_inject:
        lines.extend(
            [
                "  if (herKey) {",
                f"    {flag_name} = true;",
                "    const initFlagPath = 'stat_data.事件._角色初始化.' + roleVarKey;",
                "    const legacyFlagPath = 'stat_data.系统初始化记录.' + roleVarKey;",
                "    const alreadyInitialized = Boolean(_readVar(initFlagPath, false) || _readVar(legacyFlagPath, false));",
                "    if (!alreadyInitialized) {",
                "      const herData = (relations[herKey] && typeof relations[herKey] === 'object') ? relations[herKey] : {};",
                "      const mergeMissing = (existing, templateObj) => {",
                "        const base = (existing && typeof existing === 'object' && !Array.isArray(existing)) ? existing : {};",
                "        const merged = Object.assign({}, base);",
                "        for (const [k, v] of Object.entries(templateObj || {})) {",
                "          if (!(k in merged) || merged[k] === undefined || merged[k] === null) {",
                "            merged[k] = v;",
                "          }",
                "        }",
                "        return merged;",
                "      };",
            ]
        )

        if skill_obj:
            lines.append(f"      const skillObj = {_safe_json_for_script(skill_obj, indent=2)};")
            lines.append("      _writeVar('stat_data.关系列表.' + herKey + '.技能', mergeMissing(herData['技能'], skillObj));")

        if stair_type != "无" and element_obj:
            lines.append(f"      const elementObj = {_safe_json_for_script(element_obj, indent=2)};")
            lines.append("      const herAsc = (herData['登神长阶'] && typeof herData['登神长阶'] === 'object') ? herData['登神长阶'] : {};")
            lines.append(
                f"      _writeVar('stat_data.关系列表.' + herKey + '.登神长阶.{stair_type}', mergeMissing(herAsc[{_safe_json_for_script(stair_type)}], elementObj));"
            )

        if stair_type == "法则" and throne_val:
            lines.append("      const herAscThrone = (herData['登神长阶'] && typeof herData['登神长阶'] === 'object') ? herData['登神长阶'] : {};")
            lines.append("      if (!herAscThrone['神位']) {")
            lines.append(
                f"        _writeVar('stat_data.关系列表.' + herKey + '.登神长阶.神位', {_safe_json_for_script(throne_val)});"
            )
            lines.append("      }")

        if stair_type == "法则" and domain_obj:
            lines.append("      const herAscDomain = (herData['登神长阶'] && typeof herData['登神长阶'] === 'object') ? herData['登神长阶'] : {};")
            lines.append(
                f"      _writeVar('stat_data.关系列表.' + herKey + '.登神长阶.神国', mergeMissing(herAscDomain['神国'], {_safe_json_for_script(domain_obj)}));"
            )

        if gear_obj:
            lines.append(f"      const gearObj = {_safe_json_for_script(gear_obj, indent=2)};")
            lines.append("      _writeVar('stat_data.关系列表.' + herKey + '.装备', mergeMissing(herData['装备'], gearObj));")

        if bag_obj:
            lines.append(f"      const bagObj = {_safe_json_for_script(bag_obj, indent=2)};")
            lines.append("      _writeVar('stat_data.关系列表.' + herKey + '.背包', mergeMissing(herData['背包'], bagObj));")

        if house_obj:
            lines.append(f"      const houseObj = {_safe_json_for_script(house_obj, indent=2)};")
            lines.append("      _writeVar('stat_data.关系列表.' + herKey + '.资产', mergeMissing(herData['资产'], houseObj));")

        lines.extend(
            [
                "      _writeVar(initFlagPath, true);",
                "    }",
                "  }",
            ]
        )
    else:
        lines.extend(
            [
                "  if (herKey) {",
                f"    {flag_name} = true;",
                "  }",
            ]
        )

    lines.append("_%>")
    lines.append(f"{char_name}:")
    if clean["mainContent"]:
        for ml in clean["mainContent"].splitlines():
            lines.append(f"  {ml}" if ml.strip() else "")

    lines.append(f"<%_ if (!{flag_name}) {{ _%>")
    if clean["foldedContent"]:
        for fl in clean["foldedContent"].splitlines():
            lines.append(fl)
        lines.append("")

    def _emit_static_block(header: str, mapping: dict[str, Any]) -> None:
        if not mapping:
            return
        lines.append(f"    {header}:")
        items_list = list(mapping.items())
        for idx, (k, v) in enumerate(items_list):
            comma = "," if idx < len(items_list) - 1 else ""
            lines.append(f"      {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False, indent=8).strip()}{comma}")
        lines.append("")

    _emit_static_block("技能", skill_obj)
    if element_obj or (stair_type == "法则" and (throne_val or domain_obj)):
        lines.append("    登神长阶:")
        for k, v in element_obj.items():
            lines.append(f"      {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False, indent=8).strip()}")
        if stair_type == "法则" and throne_val:
            lines.append(f"      神位: {json.dumps(throne_val, ensure_ascii=False)}")
        if stair_type == "法则" and domain_obj:
            lines.append(f"      神国: {json.dumps(domain_obj, ensure_ascii=False, indent=8).strip()}")
        lines.append("")
    _emit_static_block("装备", gear_obj)
    _emit_static_block("背包", bag_obj)
    _emit_static_block("资产", house_obj)

    lines.append("<%_ } } _%>")
    return "\n".join(lines)


def _strip_ejs_script_tags(text: str) -> str:
    """静态剥离 `<%# ... %>` 与 `<% ... %>` 标签，仅保留可见自然语言文本。"""
    cleaned = re.sub(r"<%#[\s\S]*?%>", "", text)
    cleaned = re.sub(r"<%_?[\s\S]*?_?%>", "", cleaned)
    lines = [line for line in cleaned.splitlines()]
    # 压缩连续空行
    out: list[str] = []
    prev_blank = False
    for line in lines:
        is_blank = not line.strip()
        if is_blank and prev_blank:
            continue
        out.append(line)
        prev_blank = is_blank
    return "\n".join(out).strip()


def simulate_three_states(char: dict[str, Any], rendered_ejs: str | None = None) -> dict[str, Any]:
    """纯静态三态对比预览：完整源代码、未入列展开态、已入列折叠省流态。"""
    raw = rendered_ejs if rendered_ejs is not None else generate_safe_character_ejs(char)

    # 折叠标记切分点：从 `<%_ if (!_role_...) { _%>` 到结尾 `<%_ } } _%>`
    fold_start = re.search(r"<%_\s*if\s*\(\s*!_role_[a-zA-Z0-9_]+\s*\)\s*\{\s*_%>", raw)
    fold_end = re.search(r"<%_\s*\}\s*\}\s*_%>", raw)

    sim_unfolded = _strip_ejs_script_tags(raw)
    if fold_start and fold_end and fold_end.start() > fold_start.end():
        head_only = raw[: fold_start.start()] + raw[fold_end.end() :]
        sim_folded = _strip_ejs_script_tags(head_only)
    else:
        sim_folded = sim_unfolded

    raw_chars = len(raw)
    unfolded_chars = len(sim_unfolded)
    folded_chars = len(sim_folded)
    saved_chars = max(0, unfolded_chars - folded_chars)
    raw_saved_chars = max(0, raw_chars - folded_chars)

    return {
        "raw": raw,
        "sim_unfolded": sim_unfolded,
        "sim_folded": sim_folded,
        "stats": {
            "raw_chars": raw_chars,
            "unfolded_chars": unfolded_chars,
            "folded_chars": folded_chars,
            "saved_chars": saved_chars,
            "saved_pct": round((saved_chars / max(unfolded_chars, 1)) * 100, 1),
            "raw_saved_chars": raw_saved_chars,
            "raw_saved_pct": round((raw_saved_chars / max(raw_chars, 1)) * 100, 1),
        },
    }


def quick_audit_character(char: dict[str, Any], rendered_ejs: str | None = None) -> dict[str, Any]:
    """用 Acorn 静态解析器 + canDLC 基线规则对角色草案做快速安全预检。"""
    clean = sanitize_ai_character_payload(char)
    ejs = rendered_ejs if rendered_ejs is not None else generate_safe_character_ejs(clean)
    baseline = extract_rules_baseline()

    parsed_map = invoke_node_ejs_parser([{"uid": 0, "comment": clean["comment"], "content": ejs}])
    parsed = parsed_map.get(0) or {}
    syntax_ok = bool(parsed.get("syntax_ok", False))
    syntax_error = parsed.get("syntax_error")
    macro_hazards = parsed.get("macro_hazards") or []
    init_risks = parsed.get("init_risks") or []

    warnings: list[dict[str, str]] = []
    if not syntax_ok:
        warnings.append(
            {
                "severity": "P0",
                "code": "EJS-SYNTAX",
                "title": "模板语法错误",
                "detail": str(syntax_error or "Node Acorn 语法校验未通过"),
            }
        )
    for hz in macro_hazards:
        warnings.append(
            {
                "severity": "P0",
                "code": "EJS-01-MACRO-IN-SCRIPT",
                "title": "脚本内检测到宏语法",
                "detail": str(hz),
            }
        )
    for ir in init_risks:
        warnings.append(
            {
                "severity": "P0",
                "code": f"INIT-RISK-{ir.get('kind', 'UNKNOWN')}",
                "title": "初始化存在覆盖旧档风险",
                "detail": str(ir),
            }
        )

    elem_tier_info = (baseline.get("ascension_tiers") or {}).get("要素") or {}
    elem_cap = int(elem_tier_info.get("max_count_at_tier4", elem_tier_info.get("max_slots", 3)))
    asc_elements = [
        a for a in (clean.get("ascensions") or [])
        if isinstance(a, dict)
        and ASCENSION_KIND_TO_CN.get(str(a.get("kind") or a.get("type") or "").strip()) == "要素"
    ]
    elem_count = len(asc_elements) if asc_elements else (len(clean["elementsList"]) if clean["stairType"] == "要素" else 0)
    if elem_count > elem_cap:
        warnings.append(
            {
                "severity": "P1",
                "code": "D-01-ELEMENT-CAP",
                "title": f"要素数量超过基线建议上限（{elem_cap}个）",
                "detail": f"当前填写了 {elem_count} 个要素，建议保留不超过 {elem_cap} 个以符合战斗协议规范。",
            }
        )

    dmg_cats = "/".join(baseline.get("damage_major_categories") or ["物理", "能量", "精神", "真实"])
    for sk in clean["skills"]:
        sk_cost = str(sk.get("costText") or sk.get("cost") or "")
        sk_desc = str(sk.get("description") or sk.get("desc") or "")
        if "被动" not in sk["type"] and not ACTION_COST_HINT_RE.search(sk_cost):
            warnings.append(
                {
                    "severity": "P2",
                    "code": "B-01-MISSING-ACTION-TYPE",
                    "title": f"技能「{sk['name']}」缺少行动类型前缀",
                    "detail": f"当前消耗为「{sk_cost}」，主动技能建议写明「攻击:」「动作:」「反应:」或「免费动作:」等行动经济消耗。",
                }
            )
        blob = json.dumps({"effects": sk["effects"], "desc": sk_desc}, ensure_ascii=False)
        if DIRECT_ATTR_RE.search(blob):
            warnings.append(
                {
                    "severity": "P2",
                    "code": "V2-DIRECT-ATTR",
                    "title": f"技能「{sk['name']}」疑似直改裸属性",
                    "detail": "canDLC v1.3 建议通过状态效果/临时加值等标准机制承载属性增益。",
                }
            )
        if BAD_DAMAGE_SUBTYPE_RE.search(blob):
            warnings.append(
                {
                    "severity": "P2",
                    "code": "D-03-DAMAGE-CATEGORY",
                    "title": f"技能「{sk['name']}」包含非标准伤害细分词",
                    "detail": f"请优先使用{dmg_cats}等标准伤害大类。",
                }
            )

    has_p0 = any(w["severity"] == "P0" for w in warnings)
    return {
        "ok": syntax_ok and not has_p0,
        "syntax_ok": syntax_ok,
        "syntax_error": syntax_error,
        "protocol_version": baseline.get("protocol_version"),
        "warnings": warnings,
        "counts": {
            "total": len(warnings),
            "p0": sum(1 for w in warnings if w["severity"] == "P0"),
            "p1": sum(1 for w in warnings if w["severity"] == "P1"),
            "p2": sum(1 for w in warnings if w["severity"] == "P2"),
        },
    }


def _strip_all_char_scripts_for_lore(content: str) -> str:
    """从现有条目正文中提取纯文本部分作为主设置草稿参考。"""
    no_viewer = re.sub(
        r"<%#\s*char-info-ejs-builder:start:v2\s*%>[\s\S]*?<%#\s*char-info-ejs-builder:end:v2\s*%>",
        "",
        content,
    )
    fold_start = re.search(r"<%_\s*if\s*\(\s*!_role_[a-zA-Z0-9_]+\s*\)\s*\{\s*_%>", no_viewer)
    if fold_start:
        no_viewer = no_viewer[: fold_start.start()]
    plain = _strip_ejs_script_tags(no_viewer)
    return plain.strip()


def _extract_viewer_from_content(content: str) -> tuple[bool, dict[str, Any]]:
    m = re.search(
        r"const\s+profile\s*=\s*(\{[\s\S]*?\})\s*;\s*\n\s*(?:const|let|var)\s+npcName",
        content,
    )
    if not m:
        return False, {}
    try:
        parsed = json.loads(m.group(1))
        if isinstance(parsed, dict):
            return True, parsed
    except json.JSONDecodeError:
        pass
    return False, {}


def extract_character_draft_from_entry(uid: int, db_path: Path | None = None) -> dict[str, Any]:
    """从已索引的数据库条目反推出结构化角色草稿（兼容 JS 对象与纯文本能力条目）。"""
    conn = get_connection(db_path or DEFAULT_DB_PATH)
    try:
        row = conn.execute(
            "SELECT uid, comment, entry_type, character_name, keys_json, raw_content FROM entries WHERE uid = ?",
            (int(uid),),
        ).fetchone()
        if not row:
            raise KeyError(f"未找到条目 uid={uid}")
        abilities = conn.execute(
            "SELECT obj_kind, power_subtype, ability_name, quality, action_type, cost_text, "
            "tags_json, effects_json, description, raw_json "
            "FROM abilities WHERE uid = ? ORDER BY ability_id ASC",
            (int(uid),),
        ).fetchall()
    finally:
        conn.close()

    keys = json.loads(row["keys_json"] or "[]")
    comment = str(row["comment"] or "").strip()
    content = str(row["raw_content"] or "")
    guess_name = (
        str(row["character_name"] or "").strip()
        or (keys[0] if keys else "")
        or re.sub(r"^(?:人物|角色|NPC)[：:\-\s]*", "", comment).strip()
        or f"角色_{uid}"
    )

    has_vp, vp_raw = _extract_viewer_from_content(content)
    if has_vp and vp_raw.get("characterName"):
        guess_name = str(vp_raw["characterName"])

    skills: list[dict[str, Any]] = []
    gears: list[dict[str, Any]] = []
    elements_list: list[dict[str, str]] = []
    laws_list: list[dict[str, str]] = []
    power_data: dict[str, str] = {}
    stair_type = "无"
    prose_notes: list[str] = []

    for ab in abilities:
        kind = str(ab["obj_kind"] or "")
        subtype = str(ab["power_subtype"] or "")
        ab_name = str(ab["ability_name"] or "").strip()
        raw_obj: dict[str, Any] = {}
        try:
            parsed_raw = json.loads(ab["raw_json"] or "{}")
            if isinstance(parsed_raw, dict):
                raw_obj = parsed_raw
        except json.JSONDecodeError:
            raw_obj = {}

        effects_parsed: dict[str, Any] = {}
        try:
            ef = json.loads(ab["effects_json"] or "{}")
            if isinstance(ef, dict):
                effects_parsed = ef
        except json.JSONDecodeError:
            effects_parsed = {}
        if not effects_parsed and isinstance(raw_obj.get("效果"), dict):
            effects_parsed = raw_obj["效果"]

        tags = json.loads(ab["tags_json"] or "[]")
        desc = str(ab["description"] or raw_obj.get("描述") or "").strip()

        if kind == "skillObj":
            skills.append(
                {
                    "name": ab_name,
                    "quality": ab["quality"] or raw_obj.get("品质") or "普通",
                    "type": ab["action_type"] or raw_obj.get("类型") or "主动",
                    "cost": ab["cost_text"] or raw_obj.get("消耗") or "无消耗",
                    "tags": tags,
                    "effects": effects_parsed,
                    "desc": desc,
                }
            )
        elif kind == "gearObj":
            gears.append(
                {
                    "name": ab_name,
                    "quality": ab["quality"] or raw_obj.get("品质") or "普通",
                    "type": ab["action_type"] or raw_obj.get("类型") or "",
                    "slot": str(raw_obj.get("位置") or "").strip(),
                    "tags": tags,
                    "effects": effects_parsed,
                    "desc": desc,
                }
            )
        elif kind == "elementObj":
            if "主动效果" in raw_obj or subtype == "权能":
                stair_type = "权能"
                power_data = {
                    "powerName": ab_name,
                    "powerActive": str(raw_obj.get("主动效果") or ""),
                    "powerDesc": desc,
                }
            elif subtype == "法则" or any(str(k).startswith(("被动·", "主动·")) for k in raw_obj.keys()):
                stair_type = "法则"
                p_name, p_val, a_name, a_val = "", "", "", ""
                for k, v in raw_obj.items():
                    ks = str(k)
                    if ks.startswith("被动"):
                        p_name = _strip_law_prefix(ks)
                        p_val = str(v)
                    elif ks.startswith("主动"):
                        a_name = _strip_law_prefix(ks)
                        a_val = str(v)
                laws_list.append(
                    {
                        "name": ab_name,
                        "passiveName": p_name,
                        "passiveVal": p_val,
                        "activeName": a_name,
                        "activeVal": a_val,
                        "desc": desc,
                    }
                )
            else:
                if stair_type == "无":
                    stair_type = "要素"
                elements_list.append(
                    {
                        "name": ab_name,
                        "passive": str(raw_obj.get("被动效果") or ""),
                        "desc": desc,
                    }
                )
        elif kind == "prose_power":
            snippet = desc or (json.dumps(raw_obj, ensure_ascii=False) if raw_obj else "")
            if snippet:
                prose_notes.append(f"[{ab_name}] {snippet}")

    main_lore = _strip_all_char_scripts_for_lore(content)
    # 去掉开头的 "<角色名>:" 避免重生成时重复叠加
    main_lore = re.sub(rf"^{re.escape(guess_name)}\s*:\s*", "", main_lore, count=1).strip()

    draft_raw: dict[str, Any] = {
        "name": guess_name,
        "roleVar": _sanitize_role_var("", fallback_seed=f"{uid}_{guess_name}"),
        "comment": comment or _default_character_comment(guess_name),
        "keys": keys or [guess_name],
        "mainContent": main_lore,
        "foldedContent": "\n".join(prose_notes) if prose_notes else "",
        "hasViewerProfile": has_vp,
        "viewerProfile": vp_raw,
        "stairType": stair_type,
        "elementsList": elements_list,
        "powerName": power_data.get("powerName", ""),
        "powerActive": power_data.get("powerActive", ""),
        "powerDesc": power_data.get("powerDesc", ""),
        "lawsList": laws_list,
        "skills": skills,
        "gears": gears,
        "items": [],
        "assets": [],
        "extractNotes": (
            "该条目原为散文文本结构（prose_power），已安全提取正文与能力片段至折叠区/备注，供对照修改。"
            if prose_notes and not (skills or gears or elements_list or laws_list or power_data)
            else ""
        ),
    }
    clean = sanitize_ai_character_payload(draft_raw)
    clean["source_uid"] = int(uid)
    clean["source_entry_type"] = str(row["entry_type"] or "")
    return clean


def build_standalone_character_worldbook(char: dict[str, Any], rendered_ejs: str | None = None) -> dict[str, Any]:
    """构建可直接导入 SillyTavern 的单条目世界书 JSON。"""
    clean = sanitize_ai_character_payload(char)
    ejs = rendered_ejs if rendered_ejs is not None else generate_safe_character_ejs(clean)
    char_name = clean["name"]
    uid_num = 100000 + (int(sha256_text(char_name)[:8], 16) % 899999)
    entry_keys = clean.get("keys") or [char_name]

    return {
        "entries": {
            str(uid_num): {
                "uid": uid_num,
                "key": entry_keys,
                "keysecondary": [],
                "comment": clean.get("comment") or _default_character_comment(char_name),
                "content": ejs,
                "constant": False,
                "vectorized": False,
                "selective": True,
                "selectiveLogic": 0,
                "addMemo": True,
                "order": 601,
                "position": 1,
                "disable": False,
                "excludeRecursion": True,
                "preventRecursion": True,
                "delayUntilRecursion": False,
                "probability": 100,
                "useProbability": True,
                "depth": 4,
                "group": "",
                "groupOverride": False,
                "groupWeight": 100,
                "scanDepth": None,
                "caseSensitive": None,
                "matchWholeWords": None,
                "useGroupScoring": None,
                "automationId": "",
                "role": 0,
                "sticky": 0,
                "cooldown": 0,
                "delay": 0,
                "displayIndex": 0,
            }
        }
    }
