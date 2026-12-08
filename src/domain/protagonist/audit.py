"""主控开局构筑的战斗协议与因果审阅。"""

from __future__ import annotations

from collections.abc import Iterable
import re
from typing import Any

from src.domain.expansion.directives import _GENERIC_KEYWORDS
from src.protocol.combat_guardrail import (
    _ASCENSION_TYPES,
    _card_compliance,
    _compliance,
    _finding,
    _quality_name,
)
from src.protocol.dossier_guardrail import sanitize_finding_title
from src.protocol.rules_baseline import QUALITY_ORDER, load_rules_baseline
from src.simulation.lorebook_simulator import count_tokens

from .custom_start import (
    normalize_rarity_code,
    rarity_code_to_cn,
    _ATK_TAG_SCAN_RE,
    _convert_effects_to_dict,
    _DEF_TAG_SCAN_RE,
    _POWER_TAG_SCAN_RE,
)
from .normalization import FIVE_ATTR_KEYS, level_to_life_tier

_HIGH_RARITY_CODES = frozenset({"rare", "epic", "legendary", "mythic", "only"})
_MYTHIC_TIER_RARITY_CODES = frozenset({"mythic", "only"})
_HIGH_CONCEPT_RE = re.compile(r"神国|神位|法则|权能|异神|神器|终焉|创世")

# 主控本局世界书幕后自动轻排雷常量与阈值
_WB_CONSTANT_ENTRY_CHAR_LIMIT = 1500
_WB_CONSTANT_ENTRY_TOKEN_LIMIT = 1200
_WB_CONSTANT_TOTAL_CHAR_LIMIT = 3500
_WB_CONSTANT_TOTAL_TOKEN_LIMIT = 2800

_WB_BROAD_TWO_CHAR_KEYWORDS: frozenset[str] = frozenset(
    {w.casefold() for w in _GENERIC_KEYWORDS if len(w) == 2}
    | {
        "魔法", "世界", "战斗", "故事", "大陆", "人类", "怪物", "冒险", "任务", "酒馆",
        "武器", "装备", "技能", "角色", "伙伴", "敌人", "国家", "城市", "村庄", "森林",
        "帝国", "王国", "公会", "学院", "神明", "女神", "贵族", "骑士", "法师", "战士",
        "少女", "少年", "女孩", "男孩", "女人", "男人", "孩子", "老人", "声音", "眼神",
        "主角", "事件", "精灵", "魔物", "神殿", "教会", "历史", "传说", "命运", "记忆",
        "秘密", "朋友", "老师", "队长",
        "of", "to", "in", "on", "at", "by", "is", "it", "he", "we", "me", "my", "as", "or", "an", "no", "so", "up",
    }
)

_WB_TITLE_PREFIX_RE = re.compile(
    r"^(?:\[(?:WS|DLC|本体|自建|主控|扩展|角色|事件|世界设定|额外设定|工坊记录|可选|变量|控制)\]\s*)+",
    re.IGNORECASE,
)


def _clean_wb_keys(raw: Any) -> list[str]:
    if isinstance(raw, str):
        parts = [p.strip() for p in re.split(r"[,，\n]+", raw) if p.strip()]
        return list(dict.fromkeys(parts))
    if isinstance(raw, (list, tuple, set)):
        return list(dict.fromkeys(str(item).strip() for item in raw if isinstance(item, str) and item.strip()))
    return []


def _normalize_wb_title(raw: Any) -> tuple[str, str]:
    """返回 (精确归一化标题, 去除常见前缀后的归一化标题)，空标题或纯前缀均返回空串。"""
    if not isinstance(raw, str):
        return "", ""
    collapsed = re.sub(r"\s+", " ", raw.strip())
    if not collapsed:
        return "", ""
    exact = collapsed.casefold()
    stripped = _WB_TITLE_PREFIX_RE.sub("", collapsed).strip()
    stripped = re.sub(r"\s+", " ", stripped).casefold()
    if not stripped:
        return "", ""
    return exact, stripped


def _extract_worldbook_entries(protagonist: dict[str, Any] | None, entries: Iterable[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if entries is not None:
        return [dict(item) for item in entries if isinstance(item, dict)]
    from .exports import export_session_worldbook

    safe_record = protagonist if isinstance(protagonist, dict) else {}
    exported = export_session_worldbook(safe_record)
    raw_entries = ((exported.get("data") or {}).get("entries")) if isinstance(exported, dict) else None
    if isinstance(raw_entries, dict):
        return [dict(item) for item in raw_entries.values() if isinstance(item, dict)]
    if isinstance(raw_entries, list):
        return [dict(item) for item in raw_entries if isinstance(item, dict)]
    return []


def audit_protagonist_worldbook(
    protagonist: dict[str, Any] | None,
    existing_titles: Iterable[str] | None = None,
    *,
    entries: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """对主控导出的本局/热挂载世界书条目执行纯内存静态轻排雷（绝不对 <user> 扣 NPC 红灯）。"""
    entry_list = _extract_worldbook_entries(protagonist, entries)

    exact_existing: dict[str, str] = {}
    stripped_existing: dict[str, str] = {}
    if existing_titles is not None:
        for raw_title in existing_titles:
            if not isinstance(raw_title, str):
                continue
            display_title = raw_title.strip()
            if not display_title:
                continue
            exact_key, stripped_key = _normalize_wb_title(display_title)
            if exact_key and exact_key not in exact_existing:
                exact_existing[exact_key] = display_title
            if stripped_key and stripped_key not in stripped_existing:
                stripped_existing[stripped_key] = display_title

    findings: list[dict[str, Any]] = []
    enabled_entries = 0
    constant_entries = 0
    constant_chars = 0
    constant_tokens = 0

    for entry in entry_list:
        entry_title = str(entry.get("comment") or entry.get("title") or "").strip()
        display_entry_title = entry_title or "未命名世界书条目"
        content = str(entry.get("content") or "")
        disabled = bool(entry.get("disable"))
        is_constant = bool(entry.get("constant"))

        # 3. 与酒馆现装/官方世界书重名撞车预警（全部导出条目均检查，空名绝不误报）
        if entry_title and (exact_existing or stripped_existing):
            exact_key, stripped_key = _normalize_wb_title(entry_title)
            matched_existing = ""
            if exact_key and exact_key in exact_existing:
                matched_existing = exact_existing[exact_key]
            elif stripped_key and stripped_key in stripped_existing:
                matched_existing = stripped_existing[stripped_key]
            if matched_existing:
                findings.append(
                    {
                        "code": "PRO-WB-TITLE-CONFLICT",
                        "level": "yellow",
                        "title": "世界书条目名与现装条目重名",
                        "entryTitle": display_entry_title,
                        "message": f"条目「{display_entry_title}」与酒馆现装/官方世界书条目「{matched_existing}」重名，可能造成条目定位混淆或指令覆盖冲突。",
                        "suggestion": "建议为本局主控条目加上主控名或更明确的区分后缀，避免与官方或现装世界书重名。",
                    }
                )

        if disabled:
            continue
        enabled_entries += 1

        # 1. 绿灯/条件触发条目的宽泛触发词预警
        if not is_constant:
            primary_keys = _clean_wb_keys(entry.get("key") if "key" in entry else entry.get("keys"))
            secondary_keys = _clean_wb_keys(
                entry.get("keysecondary") if "keysecondary" in entry else entry.get("secondary_keys")
            )
            selective = entry.get("selective", True) is not False
            has_secondary_guard = bool(selective and secondary_keys)
            if primary_keys and not has_secondary_guard:
                broad_hits: list[str] = []
                for kw in primary_keys:
                    if len(kw) == 1 or (len(kw) == 2 and kw.casefold() in _WB_BROAD_TWO_CHAR_KEYWORDS):
                        broad_hits.append(kw)
                if broad_hits:
                    hits_text = "、".join(f"「{k}」" for k in broad_hits)
                    findings.append(
                        {
                            "code": "PRO-WB-BROAD-KEY",
                            "level": "yellow",
                            "title": "绿灯条目包含过宽触发词",
                            "entryTitle": display_entry_title,
                            "message": f"绿灯条目「{display_entry_title}」的主触发词包含宽泛词 {hits_text}，且未配置次要关键词保护，容易在普通对话中频繁误触发。",
                            "suggestion": "建议改为更具辨识度的专名，或开启 selective 并补充次要关键词（keysecondary）收窄触发范围。",
                        }
                    )

        # 2. 常驻蓝灯单条字数 / Token 膨胀提醒
        if is_constant:
            constant_entries += 1
            char_count = len(content)
            token_count = count_tokens(content)
            constant_chars += char_count
            constant_tokens += token_count
            if char_count > _WB_CONSTANT_ENTRY_CHAR_LIMIT or token_count > _WB_CONSTANT_ENTRY_TOKEN_LIMIT:
                findings.append(
                    {
                        "code": "PRO-WB-CONSTANT-ENTRY-BLOAT",
                        "level": "yellow",
                        "title": "常驻蓝灯单条正文偏长",
                        "entryTitle": display_entry_title,
                        "message": (
                            f"常驻蓝灯条目「{display_entry_title}」当前约 {char_count} 字（估算 {token_count} Tokens），"
                            f"超过单条建议上限（{_WB_CONSTANT_ENTRY_CHAR_LIMIT} 字 / {_WB_CONSTANT_ENTRY_TOKEN_LIMIT} Tokens），每轮对话都会持续占用上下文。"
                        ),
                        "suggestion": "建议精简重复叙述，或将阶段性背景拆分为绿灯按需触发条目。",
                    }
                )

    # 2b. 常驻蓝灯合计字数 / Token 膨胀提醒
    if constant_chars > _WB_CONSTANT_TOTAL_CHAR_LIMIT or constant_tokens > _WB_CONSTANT_TOTAL_TOKEN_LIMIT:
        findings.append(
            {
                "code": "PRO-WB-CONSTANT-TOTAL-BLOAT",
                "level": "yellow",
                "title": "常驻蓝灯合计正文偏长",
                "entryTitle": "全部常驻蓝灯条目",
                "message": (
                    f"全部启用中的常驻蓝灯条目（共 {constant_entries} 条）合计约 {constant_chars} 字（估算 {constant_tokens} Tokens），"
                    f"超过建议总量（{_WB_CONSTANT_TOTAL_CHAR_LIMIT} 字 / {_WB_CONSTANT_TOTAL_TOKEN_LIMIT} Tokens），长期游玩会挤压对话记忆空间。"
                ),
                "suggestion": "建议关闭已过时的风闻/旧阶段主线，或把非核心常驻条目改为绿灯触发。",
            }
        )

    yellow_count = sum(1 for item in findings if item.get("level") == "yellow")
    reminder_count = len(findings)
    warning_count = yellow_count
    summary_text = (
        f"本局世界书排雷通过（共 {len(entry_list)} 条，常驻蓝灯 {constant_chars} 字 / 约 {constant_tokens} Tokens）。"
        if not findings
        else f"本局世界书发现 {reminder_count} 项温和优化提醒（共 {len(entry_list)} 条，常驻蓝灯 {constant_chars} 字 / 约 {constant_tokens} Tokens）。"
    )

    return {
        "ok": len(findings) == 0,
        "level": "yellow" if findings else "green",
        "summary": {
            "counts": {
                "red": 0,
                "yellow": yellow_count,
                "reminder": reminder_count,
                "total": len(findings),
            },
            "totalEntries": len(entry_list),
            "enabledEntries": enabled_entries,
            "constantEntries": constant_entries,
            "constantChars": constant_chars,
            "constantTokens": constant_tokens,
            "reminderCount": reminder_count,
            "warningCount": warning_count,
            "text": summary_text,
        },
        "findings": findings,
    }

CATEGORY_LABELS = {
    "attributes": "五维面板",
    "skill": "技能",
    "equipment": "装备",
    "item": "道具",
    "asset": "资产",
    "ascension": "登神长阶",
    "partner": "同行伙伴",
    "causal_web": "来路因果",
    "worldbook": "本局世界书",
}

_HEALTH_SECTION_BY_CATEGORY = {
    "attributes": "combat",
    "panel": "combat",
    "skill": "combat",
    "equipment": "combat",
    "item": "combat",
    "asset": "combat",
    "ascension": "combat",
    "element": "combat",
    "power": "combat",
    "law": "combat",
    "divinity": "combat",
    "domain": "combat",
    "partner": "combat",
    "loadout": "combat",
    "combat": "combat",
    "causal_web": "opening",
    "worldbook": "opening",
    "opening": "opening",
    "persona": "persona",
    "identity": "persona",
    "growth": "growth",
    "plan": "growth",
    "legacy": "growth",
}


def _resolve_health_section(category: str, code: str) -> str:
    cat = str(category or "").strip().casefold()
    if cat in _HEALTH_SECTION_BY_CATEGORY:
        return _HEALTH_SECTION_BY_CATEGORY[cat]
    upper_code = str(code or "").strip().upper()
    if upper_code.startswith(("PRO-WB-", "CAUSAL-", "HEART-WALL-")):
        return "opening"
    if upper_code.startswith("GROWTH-"):
        return "growth"
    if upper_code.startswith("PERSONA-"):
        return "persona"
    return "combat"


def _format_health_label(error_count: int, warning_count: int) -> str:
    if error_count <= 0 and warning_count <= 0:
        return ""
    if error_count > 0 and warning_count > 0:
        return f"{error_count} 项越界 · {warning_count} 项提醒"
    if error_count > 0:
        return f"{error_count} 项越界"
    return f"{warning_count} 项提醒"


def _assemble_protagonist_health_summary(raw_items: Iterable[dict[str, Any]]) -> dict[str, Any]:
    findings: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in raw_items or ():
        if not isinstance(raw, dict):
            continue
        lvl = str(raw.get("level") or "").strip().lower()
        if lvl not in {"red", "yellow"}:
            continue
        code = str(raw.get("code") or raw.get("rule_id") or "").strip()
        category = str(raw.get("category") or "combat").strip() or "combat"
        target = str(raw.get("target") or raw.get("entryTitle") or "").strip()
        message = str(raw.get("message") or raw.get("reason") or "").strip()
        if not message:
            continue
        dedupe_key = (code, target, message)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        raw_title = str(raw.get("title") or "").strip()
        if not raw_title:
            cat_label = CATEGORY_LABELS.get(category, "")
            raw_title = f"{cat_label} · {target}" if (cat_label and target) else (target or cat_label or "合规提醒")
        clean_title = sanitize_finding_title(raw_title, rule_id=code, card_name=target)
        section = _resolve_health_section(category, code)
        findings.append(
            {
                "code": code,
                "level": lvl,
                "category": category,
                "title": clean_title,
                "message": message,
                "section": section,
                "target": target,
            }
        )

    error_count = sum(1 for item in findings if item["level"] == "red")
    warning_count = sum(1 for item in findings if item["level"] == "yellow")
    issue_count = error_count + warning_count
    level = "red" if error_count > 0 else ("yellow" if warning_count > 0 else "green")
    return {
        "hasIssues": issue_count > 0,
        "level": level,
        "issueCount": issue_count,
        "errorCount": error_count,
        "warningCount": warning_count,
        "label": _format_health_label(error_count, warning_count),
        "findings": findings,
    }


def _findings_from_compliance_board(compliance: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(compliance, dict):
        return []
    out: list[dict[str, Any]] = []
    for card in compliance.get("cards") or ():
        if not isinstance(card, dict):
            continue
        kind = str(card.get("kind") or "combat").strip()
        target = str(card.get("name") or "").strip()
        card_comp = card.get("compliance") if isinstance(card.get("compliance"), dict) else {}
        card_findings = card.get("findings") if isinstance(card.get("findings"), list) else card_comp.get("findings")
        for f in card_findings or ():
            if not isinstance(f, dict):
                continue
            if f.get("exempted") or f.get("level") == "exempted":
                continue
            lvl = str(f.get("level") or "").strip().lower()
            if lvl not in {"red", "yellow"}:
                continue
            code = str(f.get("rule_id") or f.get("code") or "").strip()
            cat_label = CATEGORY_LABELS.get(kind, "登神长阶" if kind in _ASCENSION_TYPES else "战斗构筑")
            title = f"{cat_label} · {target}" if target else cat_label
            out.append(
                {
                    "code": code,
                    "level": lvl,
                    "category": "ascension" if kind in _ASCENSION_TYPES else kind,
                    "title": title,
                    "message": str(f.get("reason") or f.get("message") or "").strip(),
                    "target": target,
                }
            )
    return out


def build_protagonist_health_summary(
    protagonist_or_audit: dict[str, Any] | None = None,
    *,
    audit_result: dict[str, Any] | None = None,
    compliance: dict[str, Any] | None = None,
    worldbook_preflight: dict[str, Any] | None = None,
    baseline: dict[str, Any] | None = None,
    existing_titles: Iterable[str] | None = None,
    include_worldbook: bool = True,
    include_causal: bool = True,
) -> dict[str, Any]:
    """构建主控统一紧凑体检摘要（仅聚合确定性校验发现，无雷隐藏、有雷简明提示）。"""
    raw_items: list[dict[str, Any]] = []
    resolved_audit = audit_result
    if resolved_audit is None and isinstance(protagonist_or_audit, dict):
        if "protocolVersion" in protagonist_or_audit and "findings" in protagonist_or_audit:
            resolved_audit = protagonist_or_audit
        elif compliance is None and any(
            key in protagonist_or_audit for key in ("custom_start", "persona", "opening", "protagonist_id", "name")
        ):
            resolved_audit = audit_protagonist(
                protagonist_or_audit,
                baseline,
                existing_titles=existing_titles,
            )

    if isinstance(resolved_audit, dict):
        for f in resolved_audit.get("findings") or ():
            if not isinstance(f, dict):
                continue
            cat = str(f.get("category") or "combat")
            if not include_causal and cat == "causal_web":
                continue
            target = str(f.get("target") or "").strip()
            cat_label = str(f.get("category_label") or CATEGORY_LABELS.get(cat, cat))
            raw_items.append(
                {
                    "code": str(f.get("rule_id") or f.get("code") or "").strip(),
                    "level": str(f.get("level") or "").strip().lower(),
                    "category": cat,
                    "title": f"{cat_label} · {target}" if target else cat_label,
                    "message": str(f.get("reason") or f.get("message") or "").strip(),
                    "target": target,
                }
            )
        if include_worldbook and worldbook_preflight is None:
            wb_pf = resolved_audit.get("worldbookPreflight")
            if isinstance(wb_pf, dict):
                worldbook_preflight = wb_pf

    if isinstance(compliance, dict):
        raw_items.extend(_findings_from_compliance_board(compliance))

    if include_worldbook and isinstance(worldbook_preflight, dict):
        for wf in worldbook_preflight.get("findings") or ():
            if not isinstance(wf, dict):
                continue
            raw_items.append(
                {
                    "code": str(wf.get("code") or "").strip(),
                    "level": str(wf.get("level") or "").strip().lower(),
                    "category": "worldbook",
                    "title": str(wf.get("title") or "本局世界书提醒").strip(),
                    "message": str(wf.get("message") or "").strip(),
                    "target": str(wf.get("entryTitle") or wf.get("target") or "").strip(),
                }
            )

    return _assemble_protagonist_health_summary(raw_items)

# Tab 3 与 Tab 5 共用的 <user> 审阅口径常量：
# 1. 隐藏的纯 NPC 规则（绝不对玩家主控报错）
PROTAGONIST_HIDDEN_NPC_RULES = frozenset(
    {"CORE-COVER", "CORE-ATTRIBUTE-BUDGET", "CORE-SKILL-COUNT", "CORE-HOLDING-LIMIT", "CORE-EQUIPMENT-CLASS"}
)
# 2. 对玩家主控补充温和说明的 NPC 层级极值/品质封顶规则（所有主控自身项均统一柔化为 yellow 参考提醒）
PROTAGONIST_SOFTENED_NPC_RULES = frozenset(
    {"A-TIER-QUALITY-CAP", "A-HOLDING-TIER", "D-01-TIER-MISMATCH", "CORE-ASCENSION-COUNT", "CORE-RESOURCE-FORMULA"}
)


def adapt_protagonist_findings(
    findings: list[dict[str, Any]],
    *,
    causal_entry: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """统一过滤/适配 <user> 主控审阅意见，使 Tab 3 与 Tab 5 口径 100% 自洽。

    保留 combat_guardrail 检出的全部协议规则 rule_id（含直改五维、缺豁免、绝对词、缺伤害大类等），
    并将主控自身项的所有 red 统一柔化为温和的 yellow 参考提醒，不再对主控亮红灯阻断。
    """
    has_cause = bool(causal_entry and str(causal_entry.get("origin_cause") or "").strip())
    adapted: list[dict[str, Any]] = []
    for raw in findings or []:
        rid = str(raw.get("rule_id") or "")
        if rid in PROTAGONIST_HIDDEN_NPC_RULES:
            continue
        item = dict(raw)
        if item.get("level") == "red":
            item["level"] = "yellow"
            if rid in PROTAGONIST_SOFTENED_NPC_RULES:
                reason = str(item.get("reason") or "")
                if rid in {"A-TIER-QUALITY-CAP", "A-HOLDING-TIER"}:
                    suffix = (
                        "（已在因果织网注明来路，开局与局内按设定执行）"
                        if has_cause
                        else "（主控不受 NPC 层级品质封顶强制约束，建议在因果织网补全来路与代价）"
                    )
                    if "因果织网" not in reason and "主控不受" not in reason:
                        item["reason"] = reason + suffix
                elif rid == "D-01-TIER-MISMATCH" and "主控不受" not in reason:
                    item["reason"] = reason + "（主控不受 NPC 层级极值强制约束，若为奇遇或特殊设定请在因果织网注明来路）"
                elif rid == "CORE-RESOURCE-FORMULA" and "主控" not in reason:
                    item["reason"] = reason + "（主控受装备、形态或局内成长加成影响，仅供参考）"
        adapted.append(item)
    return adapted


def is_protagonist_over_tier_card(
    card: dict[str, Any],
    kind: str,
    baseline: dict[str, Any],
    tier: int | None,
) -> tuple[bool, str | None, str]:
    """判定主控单卡声明品质是否高于当前生命层级常规档位。"""
    tier_quality = (baseline.get("tier_qualities") or {}).get(str(tier)) if tier is not None else None
    declared_quality = _quality_name(card)
    if declared_quality == "唯一":
        pq = _quality_name({"quality": card.get("powerQuality")})
        if pq in QUALITY_ORDER:
            declared_quality = pq
    over_tier = (
        kind in {"skill", "equipment", "item"}
        and tier is not None
        and tier_quality in QUALITY_ORDER
        and declared_quality in QUALITY_ORDER
        and QUALITY_ORDER.index(declared_quality) > QUALITY_ORDER.index(tier_quality)
    )
    return over_tier, tier_quality, declared_quality


def review_protagonist_card(
    card: dict[str, Any],
    kind: str,
    baseline: dict[str, Any],
    *,
    tier: int | None = None,
    causal_entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tab 3 与 Tab 5 共享的 <user> 单卡合规审阅：

    - 完整保留战斗协议各类检出规则（直改五维、对敌无豁免、绝对词、缺四大伤害大类、超距等），统一柔化为温和参考提醒；
    - 当 <user> 持有跨阶高品质技能/装备时，按卡面自身声明品质校验数值，仅给出温和黄灯跨阶提示，
      避免 NPC 层级封顶截断导致连带误报。
    """
    eval_card = dict(card)
    if causal_entry and causal_entry.get("origin_cause"):
        eval_card.setdefault("exceptionReason", causal_entry["origin_cause"])

    over_tier, tier_quality, declared_quality = is_protagonist_over_tier_card(eval_card, kind, baseline, tier)
    if over_tier:
        comp = _card_compliance(eval_card, kind, baseline, {}, None, scopeable=False, full_card=False)
        extra_rule = "A-TIER-QUALITY-CAP" if kind == "skill" else "A-HOLDING-TIER"
        has_cause = bool(causal_entry and str(causal_entry.get("origin_cause") or "").strip())
        note = (
            f"已在因果织网注明来路，数值已按{declared_quality}档核对"
            if has_cause
            else f"主控不受 NPC 层级品质封顶强制约束，数值已按{declared_quality}档核对；建议在因果织网补全来路"
        )
        over_finding = _finding(
            extra_rule,
            "yellow",
            f"{declared_quality}档高于第{tier}层级常规{tier_quality}档（{note}）。",
            "保留主控成长或奇遇成果，在因果织网中写清来路、代价与心之壁可见度。",
        )
        raw_findings = [over_finding, *(comp.get("findings") or [])]
    else:
        comp = _card_compliance(eval_card, kind, baseline, {}, tier, scopeable=False, full_card=False)
        raw_findings = list(comp.get("findings") or [])

    return _compliance(adapt_protagonist_findings(raw_findings, causal_entry=causal_entry))


# ==================== 主控协议审阅与因果织网体检 ====================


def _to_guardrail_card(item: dict[str, Any], kind: str) -> dict[str, Any]:
    """将主控或伙伴的 custom_start 项转换为 combat_guardrail 统一卡片结构。"""
    name = str(item.get("name") or "未命名项").strip()
    quality_cn = rarity_code_to_cn(item.get("rarity") or item.get("quality") or item.get("品质") or "common")
    tags = [str(t).strip() for t in (item.get("tag") or item.get("tags") or item.get("标签") or []) if str(t).strip()]
    effects = _convert_effects_to_dict(item.get("effect") or item.get("effects") or item.get("效果"))
    desc = str(item.get("description") or item.get("描述") or "").strip()

    card: dict[str, Any] = {
        "name": name,
        "quality": quality_cn,
        "type": str(item.get("type") or item.get("类型") or "").strip(),
        "tags": tags,
        "effects": effects,
        "description": desc,
        "costText": str(item.get("consume") or item.get("costText") or item.get("消耗") or "").strip(),
    }
    if item.get("power") is not None:
        card["power"] = item["power"]
    else:
        for t in tags:
            if m := _POWER_TAG_SCAN_RE.search(t):
                card["power"] = float(m.group(1))
                break
    if kind == "equipment":
        for t in tags:
            if m := _ATK_TAG_SCAN_RE.search(t):
                card["attack"] = float(m.group(1))
            if m := _DEF_TAG_SCAN_RE.search(t):
                card["defense"] = float(m.group(1))
    if kind == "item" and item.get("quantity") is not None:
        card["quantity"] = item["quantity"]
    if kind in _ASCENSION_TYPES:
        card["kind"] = kind
        for k in ("activeVal", "passiveVal", "active", "passive", "activeName", "passiveName"):
            if item.get(k):
                card[k] = item[k]
    return card


def _find_causal_entry(causal_web: list[dict[str, Any]], item_kind: str, item_name: str) -> dict[str, Any] | None:
    target_name = item_name.strip()
    if not target_name:
        return None
    for row in causal_web:
        if row.get("item_name", "").strip() == target_name and row.get("item_kind", "").strip() == item_kind:
            return row
    for row in causal_web:
        if row.get("item_name", "").strip() == target_name:
            return row
    return None


def audit_protagonist(
    protagonist: dict[str, Any],
    baseline: dict[str, Any] | None = None,
    *,
    existing_titles: Iterable[str] | None = None,
) -> dict[str, Any]:
    """按官方世界书 uid=62 / canDLC uid=516989 / canDLC uid=26 对主控能力与因果织网执行协议审阅。

    明确遵守：
    - 绝不对 <user> 强扣 NPC 年龄、层级五维极值或 CORE-COVER 红灯；
    - 保留战斗协议硬底线（直接改五维、对敌控制无豁免、绝对词无反制、缺四大伤害大类）；
    - 执行因果织网覆盖率与低阶高危项心之壁可见度体检。
    """
    active_baseline = baseline if isinstance(baseline, dict) and baseline.get("quality_limits") else load_rules_baseline()
    proto_ver = str(active_baseline.get("protocol_version") or (active_baseline.get("active_protocol") or {}).get("version") or "unknown")

    cs = protagonist.get("custom_start") if isinstance(protagonist.get("custom_start"), dict) else {}
    persona = protagonist.get("persona") if isinstance(protagonist.get("persona"), dict) else {}
    causal_web = [row for row in (protagonist.get("causal_web") or []) if isinstance(row, dict)]

    level = int(cs.get("level") or 1)
    tier = int(protagonist.get("life_tier") or level_to_life_tier(level))

    findings: list[dict[str, str]] = []

    def add_finding(rule_id: str, level_str: str, category: str, target: str, reason: str, hint: str) -> None:
        effective_level = "yellow" if level_str == "red" else level_str
        findings.append(
            {
                "rule_id": rule_id,
                "level": effective_level,
                "category": category,
                "category_label": CATEGORY_LABELS.get(category, category),
                "target": target,
                "reason": reason,
                "hint": hint,
            }
        )

    # 1. 五维逻辑硬顶检查（仅提醒单项 > 20 硬顶，绝不强扣 NPC 层级极值）
    base_pts = cs.get("base_points") if isinstance(cs.get("base_points"), dict) else {}
    attr_pts = cs.get("attribute_points") if isinstance(cs.get("attribute_points"), dict) else {}
    hard_max = int((active_baseline.get("character_generation") or {}).get("attribute_hard_max") or 20)
    for k in FIVE_ATTR_KEYS:
        final_val = (cs.get("attributes") or {}).get(k, int(base_pts.get(k, 0) or 0) + int(attr_pts.get(k, 0) or 0))
        if final_val > hard_max:
            add_finding(
                "USER-ATTR-HARDCAP",
                "yellow",
                "attributes",
                f"五维属性·{k}",
                f"{k} 最终值 {final_val} 超过协议单项逻辑上限 {hard_max}（uid=516989 硬顶参考）。",
                f"建议将 {k} 的天赋底点与等级加点合计收回 {hard_max} 以内；<user>不受 NPC 层级极值约束。",
            )

    # 2. 主控自设技能 / 装备 / 道具 / 登神长阶协议审阅
    def audit_item_group(items: list[dict[str, Any]], kind: str, category_label: str, *, owner_prefix: str = "", owner_tier: int = tier, is_user: bool = True) -> None:
        for raw_item in items or []:
            if not isinstance(raw_item, dict):
                continue
            item_name = str(raw_item.get("name") or "").strip()
            if not item_name:
                continue
            card = _to_guardrail_card(raw_item, kind)
            causal = _find_causal_entry(causal_web, kind, item_name) if is_user else None
            if is_user:
                comp = review_protagonist_card(card, kind, active_baseline, tier=owner_tier, causal_entry=causal)
            else:
                comp = _card_compliance(card, kind, active_baseline, {}, owner_tier, scopeable=False, full_card=False)
            target_label = f"{owner_prefix}{item_name}"
            for f in comp.get("findings") or []:
                add_finding(f["rule_id"], f["level"], category_label, target_label, f["reason"], f["hint"])

    audit_item_group(cs.get("skills") or [], "skill", "skill", owner_tier=tier, is_user=True)
    audit_item_group(cs.get("equipments") or [], "equipment", "equipment", owner_tier=tier, is_user=True)
    audit_item_group(cs.get("items") or [], "item", "item", owner_tier=tier, is_user=True)

    for asc in cs.get("ascensions") or []:
        if not isinstance(asc, dict) or not str(asc.get("name") or "").strip():
            continue
        raw_kind = str(asc.get("kind") or asc.get("type") or "element").strip()
        kind_map = {"要素": "element", "权能": "power", "法则": "law", "神位": "divinity", "神国": "domain"}
        asc_kind = kind_map.get(raw_kind, raw_kind if raw_kind in _ASCENSION_TYPES else "element")
        audit_item_group([asc], asc_kind, "ascension", owner_tier=tier, is_user=True)

    # 3. 同行伙伴技能与装备协议审阅
    for partner in cs.get("partners") or []:
        if not isinstance(partner, dict):
            continue
        pname = str(partner.get("name") or "同行伙伴").strip()
        ptier = level_to_life_tier(partner.get("level") or 1)
        audit_item_group(partner.get("skills") or [], "skill", "partner", owner_prefix=f"伙伴·{pname}/", owner_tier=ptier, is_user=False)
        audit_item_group(partner.get("equip") or [], "equipment", "partner", owner_prefix=f"伙伴·{pname}/", owner_tier=ptier, is_user=False)

    # 4. 因果织网体检与心之壁可见度审查（对齐 canDLC uid=26）
    is_active_save = bool(protagonist.get("save_bindings") or cs.get("attribute_source") == "tavern_save")
    raw_ignored = list(
        dict.fromkeys(
            str(x).strip()
            for x in (protagonist.get("causal_ignored") or [])
            if isinstance(x, str) and str(x).strip()
        )
    )
    ignored_set = set(raw_ignored)
    tier_quality = (active_baseline.get("tier_qualities") or {}).get(str(tier))

    def is_ignored(item_kind: str, item_name: str) -> bool:
        return f"{item_kind}:{item_name}" in ignored_set or item_name in ignored_set

    def is_over_tier_rarity(rarity_code: str) -> bool:
        rarity_cn = rarity_code_to_cn(rarity_code)
        return (
            tier_quality in QUALITY_ORDER
            and rarity_cn in QUALITY_ORDER
            and QUALITY_ORDER.index(rarity_cn) > QUALITY_ORDER.index(tier_quality)
        )

    tracked_items: list[dict[str, Any]] = []

    def maybe_track(item_kind: str, item_name: str, *, rarity_code: str = "common", always_track: bool = False, high_concept: bool = False) -> None:
        nm = str(item_name or "").strip()
        if not nm:
            return
        is_concept = high_concept or bool(_HIGH_CONCEPT_RE.search(nm))
        over_tier = is_over_tier_rarity(rarity_code)
        is_unique = rarity_code == "only"
        if is_active_save:
            should_track = always_track or over_tier or is_unique or is_concept
        else:
            should_track = always_track or rarity_code in _HIGH_RARITY_CODES or over_tier or is_unique or is_concept
        if not should_track:
            return
        if is_ignored(item_kind, nm):
            return
        tracked_items.append(
            {
                "item_kind": item_kind,
                "item_name": nm,
                "rarity_code": rarity_code,
                "high_concept": is_concept or rarity_code in _MYTHIC_TIER_RARITY_CODES,
            }
        )

    partners_by_name: dict[str, dict[str, Any]] = {}
    for sk in cs.get("skills") or []:
        if isinstance(sk, dict):
            maybe_track("skill", sk.get("name"), rarity_code=normalize_rarity_code(sk.get("rarity")))
    for eq in cs.get("equipments") or []:
        if isinstance(eq, dict):
            maybe_track("equipment", eq.get("name"), rarity_code=normalize_rarity_code(eq.get("rarity")))
    for it in cs.get("items") or []:
        if isinstance(it, dict):
            maybe_track("item", it.get("name"), rarity_code=normalize_rarity_code(it.get("rarity")))
    for ast in cs.get("assets") or []:
        if isinstance(ast, dict):
            maybe_track("asset", ast.get("name"), rarity_code=normalize_rarity_code(ast.get("rarity")))
    for asc in cs.get("ascensions") or []:
        if isinstance(asc, dict):
            maybe_track("ascension", asc.get("name"), rarity_code="mythic", always_track=True, high_concept=True)
    for partner in cs.get("partners") or []:
        if isinstance(partner, dict):
            pname = str(partner.get("name") or "").strip()
            if pname:
                partners_by_name[pname] = partner
                maybe_track("partner", pname, rarity_code="rare", always_track=True)
    for hid in persona.get("hidden_identities") or []:
        if isinstance(hid, str) and hid.strip():
            maybe_track("hidden_identity", hid.strip(), rarity_code="rare", always_track=True)

    missing_causal: list[dict[str, str]] = []
    woven_count = 0
    for item in tracked_items:
        causal = _find_causal_entry(causal_web, item["item_kind"], item["item_name"])
        has_causal_origin = bool(causal is not None and str(causal.get("origin_cause") or "").strip())
        if item["item_kind"] == "partner":
            partner_obj = partners_by_name.get(item["item_name"]) or {}
            has_partner_rel = bool(str(partner_obj.get("opening_relation") or "").strip())
            if not has_causal_origin and not has_partner_rel:
                reason_msg = f"同行伙伴「{item['item_name']}」尚未写明相识与同行缘由。"
                missing_causal.append(
                    {
                        "item_kind": item["item_kind"],
                        "item_name": item["item_name"],
                        "reason": reason_msg,
                    }
                )
                add_finding(
                    "CAUSAL-MISSING",
                    "yellow",
                    "causal_web",
                    item["item_name"],
                    reason_msg,
                    "建议在同行伙伴卡或因果织网中写明相识与同行缘由及可见度档位，让角色入场和关系衔接更自然。",
                )
            else:
                woven_count += 1
                vis = (
                    causal.get("visibility")
                    if has_causal_origin and causal is not None
                    else partner_obj.get("visibility") or "public"
                )
                if tier <= 2 and item["high_concept"] and vis == "public":
                    add_finding(
                        "HEART-WALL-VISIBILITY",
                        "yellow",
                        "causal_web",
                        item["item_name"],
                        f"当前主控为第 {tier} 层级，高格调/高危持有物「{item['item_name']}」设为公开显露（public），容易引发世界观合理性断裂与高阶势力过度注视。",
                        "参照 canDLC uid=26《心之壁·认知隔离》，建议将可见度改为「识货者辨识 (discerning)」或「彻底隐秘 (hidden)」。",
                    )
            continue

        if not has_causal_origin:
            reason_msg = f"高阶/关键项「{item['item_name']}」尚未在因果织网中填写来路原因。"
            missing_causal.append(
                {
                    "item_kind": item["item_kind"],
                    "item_name": item["item_name"],
                    "reason": reason_msg,
                }
            )
            add_finding(
                "CAUSAL-MISSING",
                "yellow",
                "causal_web",
                item["item_name"],
                reason_msg,
                "建议补充来路因果、代价或限制与可见度档位，避免开局出现突兀的白嫖高阶物或 NPC 合理性断层。",
            )
        else:
            woven_count += 1
            if tier <= 2 and item["high_concept"] and causal.get("visibility") == "public":
                add_finding(
                    "HEART-WALL-VISIBILITY",
                    "yellow",
                    "causal_web",
                    item["item_name"],
                    f"当前主控为第 {tier} 层级，高格调/高危持有物「{item['item_name']}」设为公开显露（public），容易引发世界观合理性断裂与高阶势力过度注视。",
                    "参照 canDLC uid=26《心之壁·认知隔离》，建议将可见度改为「识货者辨识 (discerning)」或「彻底隐秘 (hidden)」。",
                )

    vis_breakdown = {"public": 0, "discerning": 0, "hidden": 0}
    for row in causal_web:
        v = row.get("visibility") if row.get("visibility") in vis_breakdown else "public"
        vis_breakdown[v] += 1

    red_count = sum(1 for f in findings if f["level"] == "red")
    yellow_count = sum(1 for f in findings if f["level"] == "yellow")
    overall = "yellow" if yellow_count > 0 else "green"
    if overall == "green":
        summary = f"规格参考与因果织网体检全部通过（已覆盖 {woven_count}/{len(tracked_items)} 项关键因果）。"
    else:
        summary = (
            f"发现 {yellow_count} 项超出常规 NPC / 同阶协议规格的参考提醒"
            f"（主控如有奇遇、核心外挂或自定义设定可放心保留，仅作数值与防崩参考；"
            f"因果覆盖 {woven_count}/{len(tracked_items)}）。"
        )

    wb_preflight = audit_protagonist_worldbook(protagonist, existing_titles=existing_titles)
    preflight_findings: list[dict[str, Any]] = [
        {
            "code": f["rule_id"],
            "level": "yellow" if f["level"] == "red" else f["level"],
            "source": "causal_web" if f["category"] == "causal_web" else "combat_protocol",
            "category": f["category"],
            "title": f"{f['category_label']} · {f['target']}",
            "entryTitle": f["target"],
            "message": f["reason"],
            "suggestion": f["hint"],
        }
        for f in findings
    ] + [
        {
            "code": wf["code"],
            "level": "yellow" if wf["level"] == "red" else wf["level"],
            "source": "worldbook",
            "category": "worldbook",
            "title": wf["title"],
            "entryTitle": wf["entryTitle"],
            "message": wf["message"],
            "suggestion": wf["suggestion"],
        }
        for wf in wb_preflight["findings"]
    ]
    preflight_yellow = sum(1 for item in preflight_findings if item["level"] == "yellow")
    preflight_total = len(preflight_findings)
    preflight_text = (
        "主控协议、因果织网与本局世界书排雷全部通过。"
        if preflight_total == 0
        else (
            f"共发现 {preflight_total} 项温和提醒"
            f"（协议与因果 {len(findings)} 项 · 本局世界书 {len(wb_preflight['findings'])} 项；均仅供主控参考，不阻断创作）。"
        )
    )
    unified_preflight = {
        "ok": preflight_total == 0,
        "level": "yellow" if preflight_total > 0 else "green",
        "summary": {
            "counts": {
                "red": 0,
                "yellow": preflight_yellow,
                "reminder": preflight_total,
                "total": preflight_total,
            },
            "protocolCount": len(findings),
            "worldbookCount": len(wb_preflight["findings"]),
            "totalEntries": wb_preflight["summary"]["totalEntries"],
            "constantChars": wb_preflight["summary"]["constantChars"],
            "constantTokens": wb_preflight["summary"]["constantTokens"],
            "reminderCount": preflight_total,
            "warningCount": preflight_yellow,
            "text": preflight_text,
        },
        "findings": preflight_findings,
        "worldbook": wb_preflight["summary"],
    }

    health_summary = _assemble_protagonist_health_summary(
        [
            {
                "code": f["rule_id"],
                "level": f["level"],
                "category": f["category"],
                "title": f"{f['category_label']} · {f['target']}" if f.get("target") else f["category_label"],
                "message": f["reason"],
                "target": f["target"],
            }
            for f in findings
        ]
        + [
            {
                "code": wf["code"],
                "level": wf["level"],
                "category": "worldbook",
                "title": wf["title"],
                "message": wf["message"],
                "target": wf["entryTitle"],
            }
            for wf in wb_preflight["findings"]
        ]
    )

    return {
        "level": overall,
        "summary": summary,
        "redCount": red_count,
        "yellowCount": yellow_count,
        "protocolVersion": proto_ver,
        "findings": findings,
        "causalCoverage": {
            "tracked": len(tracked_items),
            "woven": woven_count,
            "missing": missing_causal,
            "visibilityBreakdown": vis_breakdown,
            "ignoredCount": len(raw_ignored),
            "ignoredKeys": raw_ignored,
            "isActiveSave": is_active_save,
        },
        "worldbookPreflight": wb_preflight,
        "preflight": unified_preflight,
        "healthSummary": health_summary,
    }
