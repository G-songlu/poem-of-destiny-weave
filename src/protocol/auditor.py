"""命定织谱的战斗合规审查。"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.core.db import DEFAULT_DB_PATH, get_connection
from src.protocol.rules_baseline import DEFAULT_TIER_QUALITIES, QUALITY_ORDER, load_rules_baseline

# A-01: 禁止直接增减五维（排除检定/抵抗/豁免/需求等合法修饰）
DIRECT_ATTR_RE = re.compile(
    r"(?:全属性|五维(?:基础)?属性|(?:基础)?(?:力量|体质|敏捷|智力|精神))(?!\s*(?:检定|抵抗|豁免|要求|需求|上限|低于|高于|大于|小于))"
    r"\s*(?:[+＋\-−－]\s*\d+|(?:永久|直接|暂时)?\s*(?:增加|减少|提升|降低|下降|上升)\s*\d+)"
)
ATTR_CHECK_MOD_RE = re.compile(r"(?:全属性|力量|体质|敏捷|智力|精神)检定(?:额外)?\s*[+-]\s*(\d+)")
HIT_DODGE_MOD_RE = re.compile(r"(?:命中|闪避)(?:与闪避|检定|修正)?\s*[+-]\s*(\d+)")
POWER_TAG_RE = re.compile(r"威力\s*[:：]\s*(\d+(?:\.\d+)?)")
GEAR_ATK_DEF_RE = re.compile(r"(?:攻击|防御)\s*[:：]\s*(\d+)")
COST_NUM_RE = re.compile(r"(?<![a-z\d_.%％])([+-]?\d+(?:\.\d+)?)\s*(MP|SP|HP)(?![a-z])|(?<![a-z])(MP|SP|HP)\s*[:：=]\s*([+-]?\d+(?:\.\d+)?)(?![\d.%％])", re.I)
ROUNDS_RE = re.compile(r"持续\s*(\d+)\s*回合")
PEN_RE = re.compile(r"无视(?:目标)?\s*(\d+(?:\.\d+)?)\s*%?\s*(?:的)?(?:防御|抗性|护甲|减免)")
LIFESTEAL_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%?\s*(?:的)?(?:生命偷取|吸血)")
DR_RE = re.compile(r"(?:受到(?:的)?(?:物理|能量|精神|常规)?伤害(?:降低|减少|减免)|DR\s*[+：:]?)\s*(\d+(?:\.\d+)?)\s*%?")
DMG_BONUS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%?\s*(?:的)?(?:伤害加成|增伤|额外伤害|造成.*伤害\+|伤害提升)")

SAVE_FORMULA_RE = re.compile(r"豁免|(?:属性|力量|体质|敏捷|智力|精神)检定|对抗(?:检定|判定)?|进行(?:一次)?.*检定|DC\s*[=:：]?\s*\d+|初始DC", re.I)
# 对敌施加减益/控制（显式排除纯DC/施加修正语句如"对受擒目标的[离析]施加+10"或"状态施加+8"）
ENEMY_DEBUFF_TRIGGER_RE = re.compile(
    r"(?<!友方)(?<!友军)(?:敌人|敌方|目标|对方)[^\r\n。；;，,]{0,20}?"
    r"(?:陷入|强制昏迷|眩晕|冻结|沉默|禁锢|击退|定身|禁疗|减速|无法移动|无法行动|"
    r"获得\s*(?:\d+\s*层?\s*)?[\[【]?(?:减益|负面状态|控制|中毒|出血|灼烧|易伤|迟缓|虚弱|诅咒))"
    r"|(?:对|向)[^\r\n。；;]{0,30}?(?<!友方)(?<!友军)(?:敌方?|目标)[^\r\n。；;]{0,20}?施加\s*\d*\s*层?\s*"
    r"(?:[\[【](?!\s*(?:增益|护盾|治疗|鼓舞|祝福|屏障))|减益|控制|负面状态)"
)
PURE_MODIFIER_CLAUSE_RE = re.compile(r"施加\s*[+-]\s*\d+|状态施加\s*[+-]\s*\d+|状态抵抗\s*[+-]\s*\d+")

DAMAGE_SUBTYPES = "火焰|冰霜|寒冰|雷电|闪电|暗影|神圣|暗蚀|奥术|自然|水属性|水类|雷电类|冰霜与寒冷类型"
BAD_DAMAGE_SUBTYPE_RE = re.compile(
    rf"(?<!物理)(?<!能量)(?<!精神)(?<!真实)(?:{DAMAGE_SUBTYPES})\s*(?:的)?(?:类型)?伤害"
)
ABSOLUTE_WORD_RE = re.compile(
    r"绝对免疫|无法被阻止|无法被阻隔|无视一切|强制昏迷|无法被任何方式|绝对无视所有"
    r"|不可被[^。；;\n]*打断|强制打断[^。；;\n]*一切|(?<![非不])必中|不可(?:被)?解除|无法(?:被)?解除"
)
FUZZY_INCLUDE_FIND_RE = re.compile(
    r"Object\.keys\([^)]*relations[^)]*\)\.find\([\s\S]{0,180}?\.(?:includes|indexOf)\s*\("
)
RENDER_CHAT_WRITE_RE = re.compile(
    r"lastUserMessage\.(?:indexOf|includes)\s*\([\s\S]{0,360}?(?:setvar|setMessageVar)"
)
EVENT_TITLE_WRITE_RE = re.compile(
    r"""set(?:Message)?Var\s*\(\s*['"]stat_data\.事件\.标题['"]\s*,\s*['"]([^'"]+)['"]\s*\)"""
)
DRAWBACK_P3_RE = re.compile(
    r"暂时失效|被诸神限制|受到的?范围伤害提升|无法进行普通攻击|每次.*消耗.*生命|反噬|副作用|代价|每场战斗限用\s*1\s*次|每场战斗\s*1\s*次"
)
SELF_FORM_MARKER_RE = re.compile(r"古龙本体|古龙形态|显现形态|四律搏动|铭壳|战记|形态管理")

# LLM 记账负担：标准标签排除表
STD_BRACKET_TAGS = {
    "攻击", "动作", "反应", "战阵", "普通", "勉强", "正常", "良好", "优秀", "完美",
    "特殊", "增益", "减益", "被动", "主动", "龙形限定", "消耗: 无", "消耗：无",
}
_SHARED_RULE_FIELDS = {
    "D-01-TIER-MISMATCH": "登神阶位",
    "D-02-LAW-FORMAT": "效果结构",
    "D-ELEMENT-PASSIVE-COST": "消耗",
    "D-POWER-ACTIVE-COST": "消耗",
    "D-LAW-ACTIVE-COST": "消耗",
    "A-03-AFFIX-CAP": "效果词条数",
    "A-04-DAMAGE-CATEGORY": "伤害类型",
    "A-TIER-QUALITY-CAP": "品质",
    "A-DISTANCE-QUALITY-CAP": "距离",
    "A-MOVE-CAP": "位移",
}


def _load_baseline(cfg: dict[str, Any] | None = None, out_path: Path | None = None) -> dict[str, Any]:
    return load_rules_baseline(cfg, out_path)


def _effective_quality_cap(quality: str | None, life_tier: int | None, baseline: dict | None = None,
                           *, cap_by_tier: bool = False) -> tuple[str, bool]:
    tier_qualities = (baseline or {}).get("tier_qualities") or DEFAULT_TIER_QUALITIES
    tier_cap = tier_qualities.get(str(life_tier))
    if quality in QUALITY_ORDER:
        if cap_by_tier and tier_cap and QUALITY_ORDER.index(quality) > QUALITY_ORDER.index(tier_cap):
            return tier_cap, False
        return quality, False
    return tier_cap or QUALITY_ORDER[-1], quality == "唯一"


def _add_finding(
    findings: list[dict[str, Any]],
    entry: dict[str, Any],
    *,
    ability_name: str | None,
    field_key: str | None,
    severity: str,
    dimension: str,
    rule_id: str,
    title: str,
    detail: str,
    evidence_text: str,
    baseline_ref: str,
    suggested_direction: str,
    classification: str,
    priority_step: int,
    now: str,
) -> None:
    fid = f"{entry['uid']}::{rule_id}::{ability_name or 'ENTRY'}::{field_key or '-'}"
    if any(f["finding_id"] == fid for f in findings):
        return
    findings.append(
        {
            "finding_id": fid,
            "composite_id": entry["composite_id"],
            "uid": entry["uid"],
            "project_id": entry["project_id"],
            "character_name": entry["character_name"],
            "ability_name": ability_name,
            "field_key": field_key,
            "severity": severity,
            "dimension": dimension,
            "rule_id": rule_id,
            "title": title,
            "detail": detail,
            "evidence_text": evidence_text[:300],
            "baseline_ref": baseline_ref,
            "suggested_direction": suggested_direction,
            "classification": classification,
            "priority_step": priority_step,
            "status": "open",
            "created_at": now,
        }
    )


def audit_all(db_path: Path | None = None) -> dict[str, Any]:
    """对索引库中所有 DLC 与本地角色运行 V2 公平审查。"""
    from src.protocol.combat_guardrail import (_ASCENSION_KINDS, _ascension_findings, _damage_finding, _damages,
                                   _distance_findings, _effects, _low_quality_plan, _quality_table_findings,
                                   _quality_tier_finding)

    baseline = _load_baseline()
    qlimits = baseline["quality_limits"]
    proto_ref = baseline["protocol_version"]
    unverified = (baseline.get("active_protocol") or {}).get("status") in {"stale", "unavailable"}
    now = datetime.now(timezone.utc).isoformat()

    conn = get_connection(db_path or DEFAULT_DB_PATH)
    try:
        entries = [dict(r) for r in conn.execute("SELECT * FROM entries")]
        abilities = [dict(r) for r in conn.execute("SELECT * FROM abilities")]
        events = [dict(r) for r in conn.execute("SELECT * FROM event_hooks")]

        ab_by_uid: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for ab in abilities:
            ab_by_uid[int(ab["uid"])].append(ab)

        findings: list[dict[str, Any]] = []

        for entry in entries:
            uid = int(entry["uid"])
            if not entry["ejs_syntax_ok"]:
                _add_finding(
                    findings,
                    entry,
                    ability_name=None,
                    field_key="ejs_syntax",
                    severity="P0",
                    dimension="A",
                    rule_id="SYNTAX-EJS-ERR",
                    title="EJS 脚本语法解析异常",
                    detail=f"静态语法检查未通过: {entry['ejs_error']}",
                    evidence_text=entry["ejs_error"] or "",
                    baseline_ref=proto_ref,
                    suggested_direction="核查该条目 EJS 标签与括号闭合，避免运行时失效。",
                    classification="protocol_violation",
                    priority_step=1,
                    now=now,
                )

            for hz in json.loads(entry.get("macro_hazards_json") or "[]"):
                _add_finding(
                    findings,
                    entry,
                    ability_name=None,
                    field_key="ejs_macro_hazard",
                    severity="P0",
                    dimension="A",
                    rule_id="EJS-01-MACRO-IN-SCRIPT",
                    title=f"EJS 脚本或注释内含酒馆宏占位符 ({hz.get('token', '')})",
                    detail=hz.get("reason") or "酒馆会先替换双花括号或用户占位符再执行脚本，极易导致代码损坏。",
                    evidence_text=hz.get("snippet") or "",
                    baseline_ref="官方世界书#公共函数",
                    suggested_direction="移除脚本与注释中的裸双花括号或改用字符串拼接。",
                    classification="protocol_violation",
                    priority_step=1,
                    now=now,
                )

            for ir in json.loads(entry.get("init_risks_json") or "[]"):
                kind = ir.get("kind")
                if kind == "skillcount_overwrite":
                    _add_finding(
                        findings,
                        entry,
                        ability_name=None,
                        field_key="角色懒初始化",
                        severity="P0",
                        dimension="E",
                        rule_id="INIT-01-SKILLCOUNT-OVERWRITE",
                        title="存在按技能数量阈值整份覆写旧档技能/装备/背包的风险",
                        detail=ir.get("reason") or "若存档技能数少于模板或融合后减少，可能重置旧档成长并清空背包。",
                        evidence_text=", ".join(ir.get("paths") or []),
                        baseline_ref="DLCStudio#安全懒初始化",
                        suggested_direction="改为幂等初始化标记 + 逐键存在性缺失补齐，绝不整包覆盖旧档。",
                        classification="balance_or_loop_risk",
                        priority_step=7,
                        now=now,
                    )
                elif kind == "empty_bag_overwrite":
                    _add_finding(
                        findings,
                        entry,
                        ability_name=None,
                        field_key="角色背包初始化",
                        severity="P0",
                        dimension="E",
                        rule_id="INIT-02-EMPTY-BAG-OVERWRITE",
                        title="存在将角色背包覆写为空对象 {} 的风险",
                        detail=ir.get("reason") or "未配置背包道具时写入 {} 可能清空玩家在存档中已获得的背包物品。",
                        evidence_text=", ".join(ir.get("paths") or []),
                        baseline_ref="DLCStudio#安全懒初始化",
                        suggested_direction="无预设道具时不写入空背包，或改为仅当背包字段完全不存在时才初始化。",
                        classification="balance_or_loop_risk",
                        priority_step=7,
                        now=now,
                    )

            uid_abilities = ab_by_uid.get(uid, [])
            life_tier = entry["life_tier"]
            lore_max_tier = entry.get("lore_max_tier") or life_tier
            has_seal_bg = bool(entry.get("has_seal_bg", 0))
            plan_quality = _low_quality_plan(
                [ab for ab in uid_abilities if ab["obj_kind"] == "skillObj" or ab["power_subtype"] == "skill"], baseline)

            # 跨能力状态收集（闭环 / 反交互黑洞 / 组合 / LLM 负担）
            char_lifesteal: list[tuple[str, str, float]] = []
            char_aoe_basic: list[tuple[str, str]] = []
            char_mp_refund: list[tuple[str, str]] = []
            char_oncast_aoe: list[tuple[str, str]] = []
            char_stack_scaling: list[tuple[str, str]] = []
            char_uncond_res: list[tuple[str, str]] = []

            loop_charge_gen: list[str] = []
            loop_unbounded_stack: list[str] = []
            loop_cashout: list[str] = []

            blackout_dims: dict[str, str] = {}
            custom_states: set[str] = set()
            bookkeeping_signals: list[str] = []

            for ab in uid_abilities:
                ab_name = ab["ability_name"]
                obj_kind = ab["obj_kind"]
                subtype = ab["power_subtype"]
                quality = ab["quality"]
                action_type = ab["action_type"] or ""
                cost_text = ab["cost_text"] or ""
                tags: list[str] = json.loads(ab["tags_json"] or "[]")
                effects: dict[str, Any] = json.loads(ab["effects_json"] or "{}")
                tags_joined = " | ".join(str(t) for t in tags)

                is_skill_like = obj_kind == "skillObj" or (obj_kind == "prose_power" and subtype == "skill")
                is_gear_like = obj_kind == "gearObj" or (obj_kind == "prose_power" and subtype == "gear")
                is_ascension = obj_kind == "elementObj" or (
                    obj_kind == "prose_power" and subtype in ("要素", "权能", "法则", "神位")
                )

                eff_q, is_unique = _effective_quality_cap(quality, life_tier, baseline)
                q_cap = qlimits.get(eff_q, qlimits["神话"])

                all_ab_text = "\n".join(str(v) for v in effects.values())
                ab_has_save_anywhere = bool(SAVE_FORMULA_RE.search(all_ab_text))

                # 展板、稿件和全库审查使用同一组协议判定。
                card = {"name": ab_name, "quality": quality, "type": action_type,
                        "costText": cost_text, "tags": tags, "effects": effects, "description": ab["description"]}
                explicit = "\n".join((tags_joined, ab["description"] or "", cost_text))
                ability_text = "\n".join((explicit, all_ab_text))
                protocol_findings = []
                if is_ascension and (kind := _ASCENSION_KINDS.get(subtype)):
                    protocol_findings.extend(_ascension_findings(card, kind, baseline, life_tier, plan_quality,
                                                                unverified=unverified, full_card=True))
                if is_skill_like:
                    tier_cap, _ = _effective_quality_cap(quality, life_tier, baseline, cap_by_tier=True)
                    if finding := _quality_tier_finding(quality, tier_cap, life_tier):
                        protocol_findings.append(finding)
                    if not unverified:
                        protocol_findings.extend(_distance_findings(ability_text, quality or (eff_q if life_tier else ""), baseline))
                        if quality in QUALITY_ORDER or life_tier is not None:
                            protocol_findings.extend(_quality_table_findings(ability_text, _effects(card), eff_q, q_cap))
                if is_gear_like and not is_unique and not unverified:
                    protocol_findings.extend(_quality_table_findings("", _effects(card), eff_q, q_cap))
                raw_ability = json.loads(ab["raw_json"] or "{}")
                if finding := _damage_finding({"damageType": raw_ability.get("伤害类型")}, explicit, baseline):
                    protocol_findings.append(finding)
                for item in protocol_findings:
                    rule_id = item["rule_id"]
                    field = _SHARED_RULE_FIELDS.get(rule_id, item["reason"])
                    dimension = "D" if rule_id.startswith("D-") else "A"
                    severity = "P0" if item["level"] == "red" else "P1"
                    classification = "protocol_violation" if severity == "P0" else "balance_or_loop_risk"
                    reason = item["reason"]
                    if rule_id == "D-01-TIER-MISMATCH" and has_seal_bg and lore_max_tier is not None:
                        if lore_max_tier >= baseline["ascension_tiers"][subtype]["min_tier"]:
                            rule_id, severity, classification = "D-01-SEALED-EXCEPTION", "P3", "allowed_exception"
                            reason = f"封印背景例外：当前第{life_tier}层级，曾达第{lore_max_tier}层级，保留完整{subtype}。"
                    _add_finding(findings, entry, ability_name=ab_name, field_key=field, severity=severity,
                                 dimension=dimension, rule_id=rule_id, title=reason, detail=reason,
                                 evidence_text=explicit or all_ab_text, baseline_ref=proto_ref,
                                 suggested_direction=item["hint"], classification=classification,
                                 priority_step=1 if severity == "P0" else 6, now=now)

                # --- 技能基础与行动经济 (不再误杀高消耗！只查零消耗/缺失行动类型) ---
                if is_skill_like:
                    pm = POWER_TAG_RE.search(tags_joined)
                    if pm and q_cap.get("skill_power"):
                        pwr = float(pm.group(1))
                        hi = q_cap["skill_power"][1]
                        if pwr > hi:
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key="标签.威力",
                                severity="P1",
                                dimension="A",
                                rule_id="A-02-SKILL-POWER",
                                title=f"技能威力({int(pwr)})高于[{eff_q}]常规上限({int(hi)})",
                                detail=f"标签威力 {int(pwr)} 高于 {eff_q} 常规上限 {int(hi)}（2倍硬顶={int(hi*2)}）。若无额外代价配合，容易压垮同阶对位。",
                                evidence_text=pm.group(0),
                                baseline_ref=f"{proto_ref}#核心数值总表",
                                suggested_direction=f"先检查是否已有高额代价或命中条件；若纯白嫖高威，再回调至 {int(q_cap['skill_power'][0])}–{int(hi)}。",
                                classification="balance_or_loop_risk",
                                priority_step=6,
                                now=now,
                            )
                    if "主动" in action_type:
                        zero_cost = (not cost_text) or cost_text == "无" or bool(re.search(r"^(?:动作|攻击)\s*[:：]\s*0$", cost_text.strip()))
                        if zero_cost:
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key="消耗",
                                severity="P0",
                                dimension="B",
                                rule_id="PRIV-01-ZERO-COST-ACTIVE",
                                title="主动技存在零消耗/无成本规则特权",
                                detail=f"主动技能 [{ab_name}] 写为 `{cost_text or '空'}`，未支付正常行动与资源成本。",
                                evidence_text=f"类型={action_type}, 消耗={cost_text}",
                                baseline_ref=f"{proto_ref}#战斗协议概览",
                                suggested_direction="按第4步优先补充合理的 [攻击]/[动作] 与对应资源/风险代价（如消耗HP或限定主动交出动作）。",
                                classification="balance_or_loop_risk",
                                priority_step=4,
                                now=now,
                            )
                        elif not any(k in cost_text for k in ("攻击", "动作", "反应")):
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key="消耗",
                                severity="P0",
                                dimension="B",
                                rule_id="B-01-MISSING-ACTION-TYPE",
                                title="主动技能未标明消耗[攻击]或[动作]",
                                detail=f"消耗写为 `{cost_text}`，缺少行动类型标签，LLM 容易当成免费瞬发。",
                                evidence_text=cost_text,
                                baseline_ref=f"{proto_ref}#战斗协议概览",
                                suggested_direction="在消耗前加上 `攻击:` 或 `动作:`。",
                                classification="protocol_violation",
                                priority_step=1,
                                now=now,
                            )

                if is_gear_like:
                    gm = GEAR_ATK_DEF_RE.search(tags_joined)
                    if gm and q_cap.get("gear_stat"):
                        gval = float(gm.group(1))
                        hi = q_cap["gear_stat"][1]
                        if gval > hi:
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key="标签.攻防",
                                severity="P1",
                                dimension="A",
                                rule_id="A-02-GEAR-STAT",
                                title=f"装备攻/防({int(gval)})超出[{eff_q}]上限({int(hi)})",
                                detail=f"`{gm.group(0)}` 超出 {eff_q} 档上限 {int(hi)}。",
                                evidence_text=gm.group(0),
                                baseline_ref=f"{proto_ref}#核心数值总表",
                                suggested_direction=f"将攻/防微调至 {int(q_cap['gear_stat'][0])}–{int(hi)}。",
                                classification="balance_or_loop_risk",
                                priority_step=6,
                                now=now,
                            )

                # --- 逐条效果精细审查 ---
                for eff_name, eff_val in effects.items():
                    eff_text = eff_val if isinstance(eff_val, str) else json.dumps(eff_val, ensure_ascii=False)
                    if not eff_text or eff_name == "描述":
                        continue

                    # 收集自定义追踪状态名与记账复杂度 (F维)
                    for st_m in re.findall(r"\[([^\[\]\r\n]{1,12})\]", eff_text):
                        if st_m not in STD_BRACKET_TAGS and not st_m.startswith(("位移", "被动·", "主动·", "微弱")):
                            custom_states.add(st_m)
                    if re.search(r"收敛.*启隙|依次乘算|下回合初不触发|每层恢复|按实际存活数", eff_text):
                        bookkeeping_signals.append(f"{ab_name}.{eff_name}")

                    # A-01: 直接改五维
                    dm = DIRECT_ATTR_RE.search(eff_text)
                    if dm:
                        _add_finding(
                            findings,
                            entry,
                            ability_name=ab_name,
                            field_key=f"效果.{eff_name}",
                            severity="P0",
                            dimension="A",
                            rule_id="A-01-DIRECT-ATTR-MOD",
                            title="违规直接增减五维属性",
                            detail="《更复杂与全面的战斗协议》严禁直接加减五维(体/智/敏/力/精)，五维仅允许以「XX检定+N」形式出现。",
                            evidence_text=dm.group(0),
                            baseline_ref=f"{proto_ref}#品质效果限定规则",
                            suggested_direction="改为「全属性检定-N」（不改变原有威压减益定位）。",
                            classification="protocol_violation",
                            priority_step=1,
                            now=now,
                        )

                    # A-04: 伤害子类写法缺失四大类后缀
                    bm = _damages({}, eff_text, baseline.get("damage_major_categories") or [])
                    if bm:
                        _add_finding(
                            findings,
                            entry,
                            ability_name=ab_name,
                            field_key=f"效果.{eff_name}",
                            severity="P0",
                            dimension="A",
                            rule_id="A-04-DAMAGE-CATEGORY",
                            title="伤害类型写法缺少四大类后缀",
                            detail=f"发现 `{bm}`，按协议应在子类后附带大类名称（如「冰霜能量伤害」），避免结算时抗性对应模糊。",
                            evidence_text=bm,
                            baseline_ref=f"{proto_ref}#技能装备道具生成规则",
                            suggested_direction="补全为「XX能量伤害 / XX物理伤害」。",
                            classification="protocol_violation",
                            priority_step=1,
                            now=now,
                        )

                    # PRIV-01: 受控自动触发 / 零成本免死特权
                    if re.search(r"处于控制状态.*也能使用|即将死亡时立即自动使用", eff_text):
                        _add_finding(
                            findings,
                            entry,
                            ability_name=ab_name,
                            field_key=f"效果.{eff_name}",
                            severity="P0",
                            dimension="B",
                            rule_id="PRIV-01-AUTO-TRIGGER-CC",
                            title="无视控制与行动经济自动触发保命爆发",
                            detail=f"`{eff_name}` 允许在被眩晕/时停控制或濒死瞬间自动免费发动并清负面+回满资源，实质上架空了对方的控制与斩杀准备。",
                            evidence_text=eff_text[:200],
                            baseline_ref=f"{proto_ref}#战斗协议概览",
                            suggested_direction="保留「濒死天魔解体」的爆发阶段创意，但改为仅能在自身未受强控/回合初主动支付动作+HP开启，或设明确触发前兆与可打断窗口。",
                            classification="balance_or_loop_risk",
                            priority_step=4,
                            now=now,
                        )

                    # 数值区间检查（仅作风险提示）
                    if is_skill_like or is_gear_like:
                        for am in ATTR_CHECK_MOD_RE.finditer(eff_text):
                            val = float(am.group(1))
                            cap = q_cap.get("attr_check_mod")
                            max_ok = cap[1] if cap else 0.0
                            if val > max_ok:
                                _add_finding(
                                    findings,
                                    entry,
                                    ability_name=ab_name,
                                    field_key=f"效果.{eff_name}",
                                    severity="P1",
                                    dimension="A",
                                    rule_id="A-02-ATTR-CHECK-CAP",
                                    title=f"属性检定加值(+{int(val)})超出[{eff_q}]参考上限(+{int(max_ok)})",
                                    detail=f"`{am.group(0)}` 超出 {eff_q} 档参考上限 +{int(max_ok)}（唯一品质不豁免）。",
                                    evidence_text=am.group(0),
                                    baseline_ref=f"{proto_ref}#固定修正表",
                                    suggested_direction=f"微调至 +{int(max_ok)} 以内。",
                                    classification="balance_or_loop_risk",
                                    priority_step=6,
                                    now=now,
                                )

                        for hm in HIT_DODGE_MOD_RE.finditer(eff_text):
                            val = float(hm.group(1))
                            cap = q_cap.get("hit_dodge_mod")
                            max_ok = cap[1] if cap else 0.0
                            if val > max_ok:
                                _add_finding(
                                    findings,
                                    entry,
                                    ability_name=ab_name,
                                    field_key=f"效果.{eff_name}",
                                    severity="P1",
                                    dimension="A",
                                    rule_id="A-02-HIT-DODGE-CAP",
                                    title=f"命中/闪避修正(+{int(val)})超出[{eff_q}]上限(+{int(max_ok)})",
                                    detail=f"`{hm.group(0)}` 超出 {eff_q} 档上限 +{int(max_ok)}。",
                                    evidence_text=hm.group(0),
                                    baseline_ref=f"{proto_ref}#固定修正表",
                                    suggested_direction=f"微调至 +{int(max_ok)} 以内。",
                                    classification="balance_or_loop_risk",
                                    priority_step=6,
                                    now=now,
                                )

                        for pm in PEN_RE.finditer(eff_text):
                            val = float(pm.group(1))
                            cap = q_cap.get("pen_pct")
                            max_ok = cap[1] if cap else 0.0
                            if val > max_ok:
                                _add_finding(
                                    findings,
                                    entry,
                                    ability_name=ab_name,
                                    field_key=f"效果.{eff_name}",
                                    severity="P1",
                                    dimension="A",
                                    rule_id="A-02-PEN-CAP",
                                    title=f"防御/抗性穿透({val:g}%)超出[{eff_q}]上限({max_ok:g}%)",
                                    detail=f"`{pm.group(0)}` 高于 {eff_q} 档穿透上限 {max_ok:g}%。",
                                    evidence_text=pm.group(0),
                                    baseline_ref=f"{proto_ref}#特殊机制表",
                                    suggested_direction=f"回调至 {max_ok:g}% 以内。",
                                    classification="balance_or_loop_risk",
                                    priority_step=6,
                                    now=now,
                                )

                        pct_cap = q_cap["pct_mod"][1] if q_cap.get("pct_mod") else 5.0
                        dr_cap = q_cap["dr_pct"][1] if q_cap.get("dr_pct") else 0.0
                        for dm_pct in DR_RE.finditer(eff_text):
                            val = float(dm_pct.group(1))
                            limit = max(dr_cap, pct_cap)
                            if val > limit:
                                _add_finding(
                                    findings,
                                    entry,
                                    ability_name=ab_name,
                                    field_key=f"效果.{eff_name}",
                                    severity="P1",
                                    dimension="A",
                                    rule_id="A-02-DR-CAP",
                                    title=f"减伤比例({val:g}%)超出[{eff_q}]上限({limit:g}%)",
                                    detail=f"`{dm_pct.group(0)}` 超出 {eff_q} 档上限 {limit:g}%。",
                                    evidence_text=dm_pct.group(0),
                                    baseline_ref=f"{proto_ref}#特殊机制表",
                                    suggested_direction=f"保留残血机制，将减伤峰值收敛至 {limit:g}% 以内。",
                                    classification="balance_or_loop_risk",
                                    priority_step=6,
                                    now=now,
                                )

                        for bm_pct in DMG_BONUS_RE.finditer(eff_text):
                            val = float(bm_pct.group(1))
                            if val > pct_cap:
                                over_2x = val > pct_cap * 2
                                _add_finding(
                                    findings,
                                    entry,
                                    ability_name=ab_name,
                                    field_key=f"效果.{eff_name}",
                                    severity="P1",
                                    dimension="A",
                                    rule_id="A-02-DMG-PCT-CAP",
                                    title=f"增伤比例({val:g}%)超出[{eff_q}]{'2倍硬顶' if over_2x else '参考上限'}({pct_cap:g}%)",
                                    detail=f"`{bm_pct.group(0)}` 超出 {eff_q} 档参考上限 {pct_cap:g}%{'，且突破2倍硬顶' if over_2x else ''}。",
                                    evidence_text=bm_pct.group(0),
                                    baseline_ref=f"{proto_ref}#品质数值总表",
                                    suggested_direction=f"保留残血愈狂的机制定位，将增伤上限压到 {pct_cap*1.5:g}%–{pct_cap*2:g}% 且附带防御代价。",
                                    classification="balance_or_loop_risk",
                                    priority_step=6,
                                    now=now,
                                )

                        for lm_pct in LIFESTEAL_RE.finditer(eff_text):
                            val = float(lm_pct.group(1))
                            char_lifesteal.append((ab_name, eff_name, val))
                            if val > pct_cap:
                                _add_finding(
                                    findings,
                                    entry,
                                    ability_name=ab_name,
                                    field_key=f"效果.{eff_name}",
                                    severity="P1",
                                    dimension="A",
                                    rule_id="A-02-LIFESTEAL-CAP",
                                    title=f"生命偷取({val:g}%)超出[{eff_q}]上限({pct_cap:g}%)",
                                    detail=f"`{lm_pct.group(0)}` 过高，配合高增伤极易单回合吸满。",
                                    evidence_text=lm_pct.group(0),
                                    baseline_ref=f"{proto_ref}#品质数值总表",
                                    suggested_direction="下调至 15%-25% 并限制每回合吸血总量上限。",
                                    classification="balance_or_loop_risk",
                                    priority_step=6,
                                    now=now,
                                )

                    # B-02: 被动自动高频触发额外伤害/清除，缺乏频率上限
                    if "被动" in action_type and re.search(r"(?:每(?:次|当)|使用.*技能后).*(?:造成\s*\d+\s*威力|引发.*造成|追加.*伤害)", eff_text):
                        if not re.search(r"每回合(?:最多|限)\s*\d+\s*次|每场战斗", eff_text):
                            char_oncast_aoe.append((ab_name, eff_name))
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key=f"效果.{eff_name}",
                                severity="P1",
                                dimension="B",
                                rule_id="B-02-PASSIVE-PROC-UNBOUNDED",
                                title="被动自动追击伤害缺少每回合次数上限",
                                detail=f"`{eff_name}` 每次触发都额外打一次范围伤害且不限制每回合次数，实质绕过行动经济。",
                                evidence_text=eff_text[:160],
                                baseline_ref=f"{proto_ref}#战斗协议概览",
                                suggested_direction="按第3步补充「每回合最多触发 1 次」或改为消耗[反应]。",
                                classification="balance_or_loop_risk",
                                priority_step=3,
                                now=now,
                            )

                    # C-01: 对敌减益/控制缺少豁免检定（先排除纯施加修正，且检查同技能内是否已有豁免公式）
                    if (is_skill_like or is_gear_like) and ENEMY_DEBUFF_TRIGGER_RE.search(eff_text):
                        if not PURE_MODIFIER_CLAUSE_RE.search(eff_text) and not ab_has_save_anywhere:
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key=f"效果.{eff_name}",
                                severity="P0",
                                dimension="C",
                                rule_id="C-01-NO-SAVE-CHECK",
                                title="对敌方施加减益/控制未写豁免检定公式",
                                detail="《更复杂与全面的战斗协议》要求对敌方施加附加状态或控制时必须写出属性豁免/对抗公式，否则实战中相当于必中硬控。",
                                evidence_text=eff_text[:180],
                                baseline_ref=f"{proto_ref}#品质效果限定规则",
                                suggested_direction="按第1步补充标准豁免检定公式，不改动效果核心风味。",
                                classification="protocol_violation",
                                priority_step=1,
                                now=now,
                            )

                    # C-02: 持续回合与无上限叠层
                    if is_skill_like or is_gear_like:
                        max_r = (q_cap.get("buff_debuff_rounds") or (0, 6))[1]
                        for rm in ROUNDS_RE.finditer(eff_text):
                            rval = int(rm.group(1))
                            if rval > max_r:
                                _add_finding(
                                    findings,
                                    entry,
                                    ability_name=ab_name,
                                    field_key=f"效果.{eff_name}",
                                    severity="P1",
                                    dimension="C",
                                    rule_id="C-02-DURATION-CAP",
                                    title=f"状态持续时间({rval}回合)超出[{eff_q}]上限({int(max_r)}回合)",
                                    detail=f"`{rm.group(0)}` 超出 {eff_q} 档上限 {int(max_r)} 回合。",
                                    evidence_text=rm.group(0),
                                    baseline_ref=f"{proto_ref}#附加效果表",
                                    suggested_direction=f"按第2步收敛至 {int(max_r)} 回合以内。",
                                    classification="balance_or_loop_risk",
                                    priority_step=2,
                                    now=now,
                                )
                        if re.search(r"叠加无上限|层数无上限|无上限.*叠加", eff_text):
                            loop_unbounded_stack.append(f"{ab_name}.{eff_name}")
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key=f"效果.{eff_name}",
                                severity="P1",
                                dimension="C",
                                rule_id="C-02-UNBOUNDED-STACK",
                                title="叠层无上限容易导致数值滚雪球失控",
                                detail=f"`{eff_name}` 明确标注无叠层上限，长线作战中会无限叠加收益或惩罚。",
                                evidence_text=eff_text[:180],
                                baseline_ref=f"{proto_ref}#状态规则",
                                suggested_direction="按第3步设定明确层数上限（如 5–10 层）与有限持续时间，保留机制本身。",
                                classification="balance_or_loop_risk",
                                priority_step=3,
                                now=now,
                            )

                    # C-03: 不可驱散（豁免自身形态/种族标记如古龙本体、显现形态、铭壳）
                    if re.search(r"无法被驱散|不可驱散|无法驱散|无视.*以下.*驱散", eff_text):
                        is_self_form = bool(SELF_FORM_MARKER_RE.search(eff_name) or SELF_FORM_MARKER_RE.search(eff_text))
                        if not is_self_form:
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key=f"效果.{eff_name}",
                                severity="P1",
                                dimension="C",
                                rule_id="C-03-DISPEL-LOCK",
                                title="状态封锁常规驱散或附带强驱散反噬",
                                detail=f"`{eff_name}` 限制了净化/驱散反制，会压低对手应对手段。",
                                evidence_text=eff_text[:180],
                                baseline_ref=f"{proto_ref}#状态规则",
                                suggested_direction="按第5步改为可被同阶净化/特定解除条件处理。",
                                classification="balance_or_loop_risk",
                                priority_step=5,
                                now=now,
                            )

                    # D-02 / D-03: 法则内部边界与绝对性措辞
                    if is_ascension and subtype == "法则":
                        if re.search(r"数千公里|万里|整个大陆|全位面", eff_text):
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key=f"效果.{eff_name}",
                                severity="P1",
                                dimension="D",
                                rule_id="D-02-LAW-SCALE",
                                title="法则覆盖尺度超出第六层级标准",
                                detail="第六层级法则尺度为数百公里，当前描述写到了「数千公里」。",
                                evidence_text=eff_text[:180],
                                baseline_ref="官方世界书#生命层级",
                                suggested_direction="保留法则效果，将最大半径微调至数百公里尺度。",
                                classification="balance_or_loop_risk",
                                priority_step=2,
                                now=now,
                            )
                        if re.search(r"持续\s*12\s*小时.*3\s*次主动|无法进行任何行动.*无法被.*打断", eff_text):
                            _add_finding(
                                findings,
                                entry,
                                ability_name=ab_name,
                                field_key=f"效果.{eff_name}",
                                severity="P1",
                                dimension="D",
                                rule_id="D-02-TIMESTOP-ACTION",
                                title="时间冻结领域允许连续多轮主动技并几乎无破局窗口",
                                detail="冻结全员且允许连放 3 次主动技最后同轮结算，同阶对手几乎没有反制余地。",
                                evidence_text=eff_text[:200],
                                baseline_ref=f"{proto_ref}#登神长阶",
                                suggested_direction="保留「冰寂时停」创意，按第5步允许同阶法则/高精神对手每回合做对抗检定缩短持续或交反应打断。",
                                classification="balance_or_loop_risk",
                                priority_step=5,
                                now=now,
                            )

                    am_abs = ABSOLUTE_WORD_RE.search(eff_text)
                    if am_abs:
                        _add_finding(
                            findings,
                            entry,
                            ability_name=ab_name,
                            field_key=f"效果.{eff_name}",
                            severity="P1" if is_ascension else "P0",
                            dimension="D",
                            rule_id="D-03-ABSOLUTE-WORDING",
                            title="存在「绝对 / 无视一切 / 无法阻止」等规则例外措辞",
                            detail=f"发现 `{am_abs.group(0)}`。共享世界观下哪怕神明或法则也应保留同阶对抗或代价制约。",
                            evidence_text=eff_text[:180],
                            baseline_ref=f"{proto_ref}#登神长阶",
                            suggested_direction="按第5步将绝对措辞改为「同阶以下无法阻断，但可受完整法则/神位对抗或高DC检定制约」。",
                            classification="balance_or_loop_risk",
                            priority_step=5,
                            now=now,
                        )

                    # P3: 识别设计特色与自带代价
                    p3_m = DRAWBACK_P3_RE.search(eff_text)
                    if p3_m:
                        _add_finding(
                            findings,
                            entry,
                            ability_name=ab_name,
                            field_key=f"效果.{eff_name}",
                            severity="P3",
                            dimension="D",
                            rule_id="P3-GOOD-TRADEOFF",
                            title="自带明确代价或约束的好设计（建议保留）",
                            detail=f"作者主动设置了限制或代价（`{p3_m.group(0)}`），这正是维持角色立体感的关键。",
                            evidence_text=eff_text[:180],
                            baseline_ref=proto_ref,
                            suggested_direction="微调其余漏洞时务必完整留住该代价设计。",
                            classification="design_feature",
                            priority_step=7,
                            now=now,
                        )

                    # --- 收集闭环与反交互特征 ---
                    if re.search(r"受到.*伤害时.*转化为.*(?:MP|SP)|每回合(?:开始|初).*获得\s*1\s*层|每回合首次获得.*额外获得|包括.*自身.*造成.*威力", eff_text):
                        loop_charge_gen.append(f"{ab_name}.{eff_name}")
                    if re.search(r"无触发次数限制|绝对无视所有禁疗.*恢复|每层恢复\s*\d+%\s*HP", eff_text):
                        loop_cashout.append(f"{ab_name}.{eff_name}")

                    if re.search(r"HP锁定为\s*1|无法被击败.*持续|不会因.*提前结束", eff_text):
                        blackout_dims["长时间不可提前结束的不死锁血"] = f"{ab_name}.{eff_name}"
                    if re.search(r"SP与MP每回合自动恢复至上限|每回合自动恢复至上限", eff_text):
                        blackout_dims["每回合资源自动回满"] = f"{ab_name}.{eff_name}"
                    if re.search(r"绝对免疫.*(?:控制|即死)", eff_text):
                        blackout_dims["绝对免疫控制与即死"] = f"{ab_name}.{eff_name}"
                    if re.search(r"无法被任何方式恢复生命", eff_text):
                        blackout_dims["不可驱散完全禁疗"] = f"{ab_name}.{eff_name}"
                    if re.search(r"全部防御类效果失效|无视(?:目标的)?一切护盾、?伤害减免", eff_text):
                        blackout_dims["无视一切护盾减伤/防御失效"] = f"{ab_name}.{eff_name}"
                    if re.search(r"试图逃离.*造成.*伤害|强制打断.*位移与传送", eff_text):
                        blackout_dims["封锁撤离并高伤打断位移"] = f"{ab_name}.{eff_name}"

                    if re.search(r"普通攻击变为范围|普攻.*范围", eff_text):
                        char_aoe_basic.append((ab_name, eff_name))
                    if re.search(r"返还.*MP|回复.*MP", eff_text):
                        char_mp_refund.append((ab_name, eff_name))
                    if re.search(r"每层.*威力\+|基于.*层数", eff_text):
                        char_stack_scaling.append((ab_name, eff_name))
                    if re.search(r"复活", eff_text) and not re.search(r"不复活", eff_text):
                        char_uncond_res.append((ab_name, eff_name))

            # --- LOOP-01: 能力无限相互供能闭环 ---
            if loop_charge_gen and loop_unbounded_stack and loop_cashout:
                _add_finding(
                    findings,
                    entry,
                    ability_name="跨技能供能闭环",
                    field_key="机制联动",
                    severity="P2",
                    dimension="E",
                    rule_id="LOOP-01-SELF-FUELING",
                    title="多技能形成「免费产层 → 无上限叠层 → 无限次免控/破禁疗大回血」永动闭环",
                    detail=(
                        f"产层/充能({', '.join(loop_charge_gen[:3])}) → 无上限叠层({', '.join(loop_unbounded_stack[:2])}) "
                        f"→ 兑现({', '.join(loop_cashout[:2])})，同一资源反复兑现为减伤、免负、回血与反击。"
                    ),
                    evidence_text=f"gen={loop_charge_gen[:2]} | stack={loop_unbounded_stack[:2]} | cash={loop_cashout[:2]}",
                    baseline_ref=proto_ref,
                    suggested_direction="保留「储能与蓄电释放」核心创意；按第3–5步给蓄电设上限(如6–8层)、禁止友方/自劈无限充能、给被动清负面加每回合1次限制、取消大回血绝对无视禁疗。",
                    classification="balance_or_loop_risk",
                    priority_step=3,
                    now=now,
                )

            if char_mp_refund and char_oncast_aoe and char_stack_scaling:
                _add_finding(
                    findings,
                    entry,
                    ability_name=f"{char_mp_refund[0][0]} + {char_oncast_aoe[0][0]}",
                    field_key="组合联动",
                    severity="P2",
                    dimension="E",
                    rule_id="E-02-REFUND-PROC-SNOWBALL",
                    title="返蓝续航 + 施法自动追击AOE + 叠层增伤滚雪球",
                    detail="释放技能同时触发返蓝、无次数限制自动范围追击与叠层大幅增伤，形成低风险高滚雪球闭环。",
                    evidence_text=f"返蓝={char_mp_refund[0]} ; 自动AOE={char_oncast_aoe[0]} ; 叠层={char_stack_scaling[0]}",
                    baseline_ref=proto_ref,
                    suggested_direction="保留冰霜连携风味，给被动追击加上每回合 1 次上限并微调每层增伤系数。",
                    classification="balance_or_loop_risk",
                    priority_step=3,
                    now=now,
                )

            if char_lifesteal and char_aoe_basic:
                blackout_dims["高倍率吸血+范围普攻"] = f"{char_lifesteal[0][0]}+{char_aoe_basic[0][0]}"
                _add_finding(
                    findings,
                    entry,
                    ability_name=f"{char_lifesteal[0][0]} + {char_aoe_basic[0][0]}",
                    field_key="组合联动",
                    severity="P2",
                    dimension="E",
                    rule_id="E-01-LIFESTEAL-AOE",
                    title="高额生命偷取与范围普攻联动造成群战过强续航",
                    detail=f"`{char_lifesteal[0][0]}` 高吸血配合 `{char_aoe_basic[0][0]}` 范围普攻，打一群敌人时单回合即可回满血。",
                    evidence_text=f"吸血={char_lifesteal[0]} ; AOE={char_aoe_basic[0]}",
                    baseline_ref=proto_ref,
                    suggested_direction="限定吸血仅对主目标生效或设单回合恢复上限，保留横扫与狂战手感。",
                    classification="balance_or_loop_risk",
                    priority_step=3,
                    now=now,
                )

            # --- BLACKOUT-01: 消除对手全部交互手段 ---
            if len(blackout_dims) >= 4:
                _add_finding(
                    findings,
                    entry,
                    ability_name="全维度交互封锁组合",
                    field_key="整体机制",
                    severity="P2",
                    dimension="E",
                    rule_id="BLACKOUT-01-INTERACTION-DENIAL",
                    title=f"同时命中 {len(blackout_dims)} 项反交互机制，几乎剥夺对手所有常规应对手段",
                    detail=f"角色同时集齐：{ '、'.join(blackout_dims.keys()) }。单独看各有主题，叠在一起会使同阶对手既打不死、控不住、奶不上，也逃不掉。",
                    evidence_text=json.dumps(blackout_dims, ensure_ascii=False),
                    baseline_ref=proto_ref,
                    suggested_direction="保留魔王逼格与全部招牌技能名称，按第4–5步打开「可被驱散/可对抗/可撤离/有动作成本」的交互出口。",
                    classification="balance_or_loop_risk",
                    priority_step=5,
                    now=now,
                )

            if char_uncond_res:
                _add_finding(
                    findings,
                    entry,
                    ability_name=char_uncond_res[0][0],
                    field_key=char_uncond_res[0][1],
                    severity="P3",
                    dimension="D",
                    rule_id="P3-RES-THEME",
                    title="标志性人物复生设定（保留人设，仅补单场战斗退场边界）",
                    detail="复活设定是魔王背景的重要魅力，只需明确「当场击败仍算战斗失败并在魔界重塑」，就不影响剧情和交互。",
                    evidence_text=str(char_uncond_res[0]),
                    baseline_ref=proto_ref,
                    suggested_direction="保留魔界重塑设定，补一句单场战斗内战败即离场结算。",
                    classification="design_feature",
                    priority_step=2,
                    now=now,
                )

            # --- F 维: LLM 跑团实际落实与“记益忘害”风险评估 ---
            if entry["entry_type"] == "角色" and uid_abilities:
                total_signals = len(custom_states) + len(bookkeeping_signals)
                if len(custom_states) >= 3 or len(bookkeeping_signals) >= 2:
                    sev_f = "P1" if total_signals >= 7 else "P3"
                    _add_finding(
                        findings,
                        entry,
                        ability_name="LLM 跑团执行负担",
                        field_key="维度F",
                        severity=sev_f,
                        dimension="F",
                        rule_id="LLM-LOAD-01",
                        title=f"机制追踪项较多（{len(custom_states)}个专属状态 + {len(bookkeeping_signals)}处复杂记账条件）",
                        detail=(
                            f"角色涉及专属状态/标记：{', '.join(sorted(custom_states)) or '无'}；"
                            f"复杂前置或次轮限制条款 {len(bookkeeping_signals)} 处。"
                            "在由 LLM 跑团结算时，模型较容易记住增伤/保命收益，而漏算维持成本、禁止叠加或次回合停用等限制（记益忘害）。"
                        ),
                        evidence_text=f"states={sorted(custom_states)}, rules={bookkeeping_signals[:4]}",
                        baseline_ref="项目背景与设计意图#八",
                        suggested_direction="不影响合规性；建议由玩家决定是否把复杂跨技能限制合并成更直观的单一状态或常规协议字段，降低模型算错账的概率。",
                        classification="needs_user_tradeoff",
                        priority_step=2,
                        now=now,
                    )

        # --- 事件链风险扫描（只报告不改动）---
        for ev in events:
            uid = int(ev["uid"])
            e_row = next((x for x in entries if int(x["uid"]) == uid), None)
            if not e_row:
                continue
            patches = json.loads(ev["patches_json"] or "[]")
            invalid_add = [pt for pt in patches if pt.get("op") == "add" or pt.get("invalid_official_op")]
            if invalid_add:
                _add_finding(
                    findings,
                    e_row,
                    ability_name=ev["event_name"],
                    field_key="JSONPatch",
                    severity="P0",
                    dimension="EVENT",
                    rule_id="PATCH-01-INVALID-ADD-OP",
                    title=f"使用了官方 MVU 不支持的 JSON Patch 操作 `add` ({len(invalid_add)}处)",
                    detail="官方《变量输出规则》仅支持 replace / delta / insert / remove / move，使用 add 可能导致变量写入被拒。",
                    evidence_text=json.dumps(invalid_add[0], ensure_ascii=False),
                    baseline_ref="官方世界书#变量输出规则",
                    suggested_direction="将 `op: \"add\"` 替换为 `op: \"insert\"`。",
                    classification="protocol_violation",
                    priority_step=1,
                    now=now,
                )

            flags = json.loads(ev["risk_flags_json"] or "[]")
            if not flags:
                continue
            _add_finding(
                findings,
                e_row,
                ability_name=ev["event_name"],
                field_key="事件链控制",
                severity="P1" if any(k in flags for k in ("forced_victory", "forced_defeat", "ignore_combat_result")) else "P3",
                dimension="EVENT",
                rule_id="EVENT-RAILROAD-CHECK",
                title=f"事件链含结局/生死关键分支 ({', '.join(flags)})",
                detail=f"含 {len(patches)} 条 JSON Patch 操作。保留全部剧情与事件文本不动，仅提示确认玩家实际战果能否影响后续走向。",
                evidence_text=f"flags={flags}, patches={len(patches)}",
                baseline_ref=proto_ref,
                suggested_direction="不自动改动任何事件文本，仅作人工审阅提示。",
                classification="needs_user_tradeoff",
                priority_step=7,
                now=now,
            )

        # --- M5 新增全栈审查规则：模糊子串匹配 / 未门控大事件 / 渲染期写变量 / 全局槽位撞车 ---
        title_slot_writers: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e_row in entries:
            raw_text = str(e_row.get("raw_content") or "")
            if not raw_text:
                continue
            m_fuzzy = FUZZY_INCLUDE_FIND_RE.search(raw_text)
            if m_fuzzy and "matchCharKey" not in raw_text:
                _add_finding(
                    findings,
                    e_row,
                    ability_name="角色关系匹配",
                    field_key="关系列表匹配",
                    severity="P1",
                    dimension="SCRIPT",
                    rule_id="INIT-03-FUZZY-INCLUDES-MATCH",
                    title="使用 .includes/.indexOf 模糊匹配角色名（短名易串门误伤他人的存档）",
                    detail="当存在近似角色名（如伊芙 vs 伊芙琳）时，子串包含匹配会把技能与道具写进错误的角色格子。",
                    evidence_text=m_fuzzy.group(0)[:180],
                    baseline_ref="架构安全规范#角色精确匹配",
                    suggested_direction="改用角色全名精确匹配，或为 matchCharKey 匹配式补上名称分隔符。",
                    classification="balance_or_loop_risk",
                    priority_step=1,
                    now=now,
                )

            m_chat_write = RENDER_CHAT_WRITE_RE.search(raw_text)
            if m_chat_write:
                _add_finding(
                    findings,
                    e_row,
                    ability_name="事件状态判断",
                    field_key="渲染期脚本",
                    severity="P1",
                    dimension="EVENT",
                    rule_id="EVT-07-RENDER-TIME-CHAT-WRITE",
                    title="在 EJS 渲染期用玩家发言关键词匹配直接写入变量（否定句易误判）",
                    detail="读取 lastUserMessage 并直接调用 setvar/setMessageVar，可能导致玩家说「我不想去某地」时也被当成已完成检查点。",
                    evidence_text=m_chat_write.group(0)[:180],
                    baseline_ref="官方世界书#uid540",
                    suggested_direction="改用末尾 <UpdateVariable> JSON Patch 交由回复后变量指令更新事件信号。",
                    classification="balance_or_loop_risk",
                    priority_step=2,
                    now=now,
                )

            is_evt = (e_row.get("entry_type") == "事件") or ("<event>" in raw_text.lower())
            if is_evt and len(raw_text) > 2500:
                ev_pos = raw_text.lower().find("<event>")
                head_seg = raw_text[:ev_pos] if ev_pos > 0 else raw_text[:600]
                if "if (" not in head_seg and "if(" not in head_seg:
                    _add_finding(
                        findings,
                        e_row,
                        ability_name="事件门控开关",
                        field_key="正文注入长度",
                        severity="P2",
                        dimension="EVENT",
                        rule_id="EVT-06-UNGATED-LARGE-EVENT",
                        title=f"长事件条目（{len(raw_text)} 字符）缺少触发前隐藏门控",
                        detail="未在 <event> 前包裹条件判断，关键词一旦被对话擦边命中就会全量塞入 AI 上下文占用注意力。",
                        evidence_text=f"length={len(raw_text)}",
                        baseline_ref="事件条件核查与分支试跑 · 延迟触发",
                        suggested_direction="在事件条件中设好地点或信号，等条件满足后再输出事件正文。",
                        classification="balance_or_loop_risk",
                        priority_step=2,
                        now=now,
                    )

            for title_lit in EVENT_TITLE_WRITE_RE.findall(raw_text):
                title_slot_writers[title_lit].append(e_row)

        for title_lit, writers in title_slot_writers.items():
            distinct_projs = {str(w.get("project_id") or "") for w in writers}
            if len(distinct_projs) >= 2:
                for w_row in writers:
                    _add_finding(
                        findings,
                        w_row,
                        ability_name=f"事件槽位:{title_lit}",
                        field_key="stat_data.事件.标题",
                        severity="P2",
                        dimension="EVENT",
                        rule_id="EVT-08-GLOBAL-SLOT-CONFLICT",
                        title=f"跨扩展包写入相同事件标题槽位「{title_lit}」（可能互相抢占）",
                        detail=f"共有 {len(distinct_projs)} 个不同扩展包向 stat_data.事件.标题 写入「{title_lit}」，同场触发时状态可能互相覆盖。",
                        evidence_text=f"slot={title_lit}, projects={sorted(distinct_projs)}",
                        baseline_ref="官方世界书#uid540",
                        suggested_direction="改用事件信号数组 stat_data.事件.信号 或添加扩展包前缀防撞车。",
                        classification="balance_or_loop_risk",
                        priority_step=7,
                        now=now,
                    )

        conn.execute("DELETE FROM findings")
        for f in findings:
            conn.execute(
                """
                INSERT INTO findings (
                    finding_id, composite_id, uid, project_id, character_name, ability_name,
                    field_key, severity, dimension, rule_id, title, detail, evidence_text,
                    baseline_ref, suggested_direction, classification, priority_step, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f["finding_id"],
                    f["composite_id"],
                    f["uid"],
                    f["project_id"],
                    f["character_name"],
                    f["ability_name"],
                    f["field_key"],
                    f["severity"],
                    f["dimension"],
                    f["rule_id"],
                    f["title"],
                    f["detail"],
                    f["evidence_text"],
                    f["baseline_ref"],
                    f["suggested_direction"],
                    f["classification"],
                    f["priority_step"],
                    f["status"],
                    f["created_at"],
                ),
            )
        conn.commit()
    finally:
        conn.close()

    by_sev = defaultdict(int)
    for f in findings:
        by_sev[f["severity"]] += 1

    return {
        "protocol_version": proto_ref,
        "active_protocol": baseline.get("active_protocol"),
        "total_findings": len(findings),
        "by_severity": dict(sorted(by_sev.items())),
    }
