"""识别与官方 MVU 根键、canDLC 核心协议及条目结构有关的冲突。"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from src.domain.character.independent_oc import _EXTRA_FIELDS as WORKSHOP_EXTRA_FIELDS
from src.protocol.workshop_identity import _MARKER as WORKSHOP_META_MARKER_RE

from .reference_books import CANDLC_CORE_PROTOCOLS
from .worldbook_entries import _validate_uid


_WORKSHOP_BODY_STRIP_RE = re.compile(
    r"<%#\s*poem-workshop-meta:v1-start[\s\S]*?poem-workshop-meta:v1-end\s*%>(?:\r?\n){0,2}"
)


_WS_PREFIX_RE = re.compile(r"^\s*[\[［]WS[\]］]")
_MVU_TOP_KEY_RE = re.compile(r"(?m)^variables_update_rules\s*:\s*\n((?:[ \t]+.*\n?)*)")
_MVU_ROOT_REPLACE_RE = re.compile(
    r'"op"\s*:\s*"(?:replace|remove)"[\s\S]{0,80}?"path"\s*:\s*"/(主角|世界|任务列表|关系列表|新闻|命运点数|事件)"'
)

# canDLC 正文/标题冲突规则模式（纯只读静态匹配，不执行任何脚本）
_CANDLC_CONTENT_RULES: tuple[dict[str, Any], ...] = (
    {
        "rule_id": "CANDLC-OVERRIDE-COMBAT-PROTOCOL",
        "severity": "critical",
        "category": "combat_protocol",
        "pattern": re.compile(
            r"(?:强制)?覆写\s*[《<【「]?\s*战斗协议|战斗规则覆写|移动消耗覆写|覆写常规战斗(?!每轮)",
            re.IGNORECASE,
        ),
        "summary": "显式声明覆写《战斗协议》或其核心行动/回合结算规则",
    },
    {
        "rule_id": "CANDLC-OVERRIDE-DISTANCE-POSITION",
        "severity": "critical",
        "category": "combat_protocol",
        "pattern": re.compile(
            r"废除有效距离|免写\s*`?\[?有效距离\]?`?|覆写[^\r\n]{0,20}站位与距离|1\s*[~～-]\s*8\s*固定战列轴",
            re.IGNORECASE,
        ),
        "summary": "废除或改写《战斗协议》默认的有效距离与站位距离体系",
    },
    {
        "rule_id": "CANDLC-OVERRIDE-FAST-COMBAT",
        "severity": "critical",
        "category": "combat_protocol",
        "pattern": re.compile(
            r"fast_combat_protocol|覆写常规战斗每轮仅推进1回合|禁止输出[^\r\n]{0,36}action_info|面板全面静默",
            re.IGNORECASE,
        ),
        "summary": "覆写常规逐回合战斗流程、`<action_info>` 战报面板或战前资源推演输出",
    },
    {
        "rule_id": "CANDLC-OVERRIDE-CORE-NUMBERS",
        "severity": "critical",
        "category": "core_numbers",
        "pattern": re.compile(
            r"(?:覆写|重定义|替代)\s*[《<【「]?\s*(?:核心数值表|状态规则)|防具减免系数\s*E\s*=\s*2000\s*/",
            re.IGNORECASE,
        ),
        "summary": "直接重写或内置硬编码覆盖《核心数值表》/防具承伤公式",
    },
    {
        "rule_id": "CANDLC-OVERRIDE-HEART-WALL",
        "severity": "critical",
        "category": "heart_wall",
        "pattern": re.compile(
            r"(?:覆写|禁用|解除|替代)\s*[《<【「]?\s*心之壁|认知隔离[^\r\n]{0,16}(?:覆写|关闭|替换)|思维链替换",
            re.IGNORECASE,
        ),
        "summary": "涉及《心之壁》认知隔离或预设思维链替换协议冲突",
    },
    {
        "rule_id": "CANDLC-MODIFY-SKILL-CAP",
        "severity": "warning",
        "category": "quality_and_generation",
        "pattern": re.compile(
            r"五主动上限|技能栏硬顶|最多同时拥有并装备\s*\d+\s*个[^\r\n]{0,16}主动|覆写[^\r\n]{0,16}(?:技能上限|技能装备道具生成规则)",
            re.IGNORECASE,
        ),
        "summary": "施加自定义技能栏硬顶或改写常规技能学习/装配上限规则",
    },
    {
        "rule_id": "CANDLC-CUSTOM-UNIQUE-QUALITY",
        "severity": "warning",
        "category": "quality_and_generation",
        "pattern": re.compile(
            r"品质\s*[:：]\s*`?唯一`?|天生唯一技能|唯一灵魂|暗金(?:区域)?词条|唯一变异(?:敌人|强敌)",
            re.IGNORECASE,
        ),
        "summary": "引入超出扩展战斗协议常规六档品质框架的「唯一」品质/暗金词条机制",
    },
    {
        "rule_id": "CANDLC-HOOK-PROTOCOL-RULES",
        "severity": "warning",
        "category": "combat_protocol",
        "pattern": re.compile(
            r"调用\s*《?\s*技能装备道具与登神长阶效果多样化规则\s*》?|在战前资源推演(?:算出|中)|<action_info>|tactical_formation_and_resolve_system|darkest_dungeon",
            re.IGNORECASE,
        ),
        "summary": "深度耦合或叠加《更复杂与全面的战斗协议》战斗推演、敌人倍率、区域词条或状态结算协议",
    },
)

CANDLC_WARNING_SUFFIX = "将影响默认《更复杂与全面的战斗协议》，需作者显式确认是否为独立战斗扩展"


def _resolve_candlc_refs(category: str, candlc_descs: list[dict[str, Any]]) -> tuple[list[Any], list[str]]:
    spec = CANDLC_CORE_PROTOCOLS.get(category) or CANDLC_CORE_PROTOCOLS["combat_protocol"]
    known_uids = set(spec["known_uids"])
    tokens = set(spec["title_tokens"])
    matched = []
    for d in candlc_descs:
        if d["uid"] in known_uids:
            matched.append(d)
            continue
        sub_brackets = [b for b in d["parsed"]["all_brackets"] if b != "更复杂与全面的战斗协议"]
        if any(tok in sub_brackets for tok in tokens) or any(tok in d["base_title"] for tok in tokens):
            matched.append(d)
    if matched:
        return [d["uid"] for d in matched], [d["comment"] for d in matched]
    return list(spec["known_uids"]), [f"{spec['label']} (uid={u})" for u in spec["known_uids"]]


_CANDLC_NEGATION_PREFIX_RE = re.compile(
    r"(?:不擅自|不得|不会|不要|不可|绝不|严禁|禁止|并非|无意|避免|无需|切勿|勿|不)\s*$"
)


def _first_unnegated_match(pattern: re.Pattern[str], text: str) -> re.Match[str] | None:
    """在正文中查找首个未被紧邻否定前缀反转的规则命中。"""
    for match in pattern.finditer(text):
        prefix_window = text[max(0, match.start() - 10) : match.start()]
        if _CANDLC_NEGATION_PREFIX_RE.search(prefix_window):
            continue
        return match
    return None


def _detect_candlc_alerts(
    exp_descs: list[dict[str, Any]],
    candlc_descs: list[dict[str, Any]],
    declared_replace_hits: dict[str, list[dict[str, Any]]],
    declared_disable_hits: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    seen_keys: set[tuple[Any, str]] = set()

    def _push(
        *,
        severity: str,
        rule_id: str,
        entry_desc: dict[str, Any],
        category: str,
        evidence: str,
        summary: str,
        explicit_refs: list[dict[str, Any]] | None = None,
    ) -> None:
        key = (entry_desc["uid"], rule_id)
        if key in seen_keys:
            return
        seen_keys.add(key)
        if explicit_refs:
            uids = [d["uid"] for d in explicit_refs]
            titles = [d["comment"] for d in explicit_refs]
        else:
            uids, titles = _resolve_candlc_refs(category, candlc_descs)
        alerts.append(
            {
                "severity": severity,
                "rule_id": rule_id,
                "category": category,
                "entry_uid": entry_desc["uid"],
                "entry_comment": entry_desc["comment"],
                "entry_disabled": entry_desc["disable"],
                "affected_candlc_uids": uids,
                "affected_candlc_titles": titles,
                "evidence": evidence,
                "message": f"{summary}；{CANDLC_WARNING_SUFFIX}。",
                "requires_author_confirmation": True,
            }
        )

    # 1. 显式指令 `[>...]` / `[!...]` 直接指向 canDLC 条目
    for desc in exp_descs:
        parsed = desc["parsed"]
        for target in parsed["replace_targets"]:
            hits = [d for d in declared_replace_hits.get(target, []) if d["source_book"] == "candlc_framework"]
            if hits:
                _push(
                    severity="critical",
                    rule_id="CANDLC-DIRECT-REPLACE-TARGET",
                    entry_desc=desc,
                    category="combat_protocol",
                    evidence=f"[>{target}]",
                    summary=f"替换指令 `[>{target}]` 直接指向 `canDLC` 协议条目",
                    explicit_refs=hits,
                )
        for target in parsed["disable_targets"]:
            hits = [d for d in declared_disable_hits.get(target, []) if d["source_book"] == "candlc_framework"]
            if hits:
                _push(
                    severity="critical",
                    rule_id="CANDLC-DIRECT-DISABLE-TARGET",
                    entry_desc=desc,
                    category="combat_protocol",
                    evidence=f"[!{target}]",
                    summary=f"禁用指令 `[!{target}]` 直接指向 `canDLC` 协议条目",
                    explicit_refs=hits,
                )

    # 2. 标题或正文显式覆写/耦合 canDLC 核心战斗/品质/数值/心之壁规则
    candlc_core_titles = {
        "战斗协议": "combat_protocol",
        "战斗协议概览": "combat_protocol",
        "战前资源推演": "combat_protocol",
        "战斗生产规则": "combat_protocol",
        "核心数值表": "core_numbers",
        "品质效果限定": "quality_and_generation",
        "状态规则": "core_numbers",
        "技能装备道具生成规则": "quality_and_generation",
        "心之壁": "heart_wall",
    }

    for desc in exp_descs:
        if desc["parsed"]["is_enable_replace"]:
            continue
        comment = desc["comment"]
        content = str(desc["raw"].get("content") or "")

        # 标题直接撞 canDLC 核心协议条目名
        for tok, cat in candlc_core_titles.items():
            if tok in comment:
                _push(
                    severity="critical",
                    rule_id="CANDLC-TITLE-PROTOCOL-COLLISION",
                    entry_desc=desc,
                    category=cat,
                    evidence=comment,
                    summary=f"条目标题直接涉及 `canDLC` 核心协议「{tok}」",
                )

        # 正文静态规则扫描（仅读正文，绝不执行；自动排除紧邻否定语境以防误报）
        for rule in _CANDLC_CONTENT_RULES:
            match = _first_unnegated_match(rule["pattern"], content)
            if not match:
                continue
            start = max(0, match.start() - 24)
            end = min(len(content), match.end() + 48)
            snippet = content[start:end].replace("\n", " ").strip()
            _push(
                severity=rule["severity"],
                rule_id=rule["rule_id"],
                entry_desc=desc,
                category=rule["category"],
                evidence=snippet,
                summary=rule["summary"],
            )

        # 3. 同槽位高优先级常驻战斗注入风险（position=4, depth in (2, 3), constant=True 且正文围绕战斗/战列/行动结算）
        if (
            desc["constant"]
            and not desc["disable"]
            and desc["position"] == 4
            and desc["depth"] in (2, 3)
            and any(k in comment for k in ("战斗", "站位", "移动和攻击", "敌人", "道途"))
            and not any(a["entry_uid"] == desc["uid"] for a in alerts)
        ):
            _push(
                severity="warning",
                rule_id="CANDLC-INJECTION-SLOT-CONFLICT",
                entry_desc=desc,
                category="combat_protocol",
                evidence=f"position={desc['position']}, depth={desc['depth']}, order={desc['order']}, constant=True",
                summary="在 `canDLC` 核心战斗协议同一深度槽位（position=4, depth=2~3）常驻注入战斗/敌人规则",
            )

    severity_rank = {"critical": 0, "warning": 1, "info": 2}
    alerts.sort(key=lambda item: (severity_rank.get(item["severity"], 9), str(item["entry_uid"]), item["rule_id"]))
    return alerts


def _detect_structural_findings(
    raw_entries: list[dict[str, Any]],
    exp_descs: list[dict[str, Any]],
    official_entries: list[dict[str, Any]],
    *,
    scan_disabled: bool = True,
) -> tuple[list[dict[str, Any]], int]:
    """执行第 4 维体检：UID 唯一性与区间、`order` 与官方锚点顺序、MVU 命名空间污染、工坊头残留。"""
    findings: list[dict[str, Any]] = []
    workshop_residue_count = 0

    # 1. 包内 UID 唯一性与合法性
    uid_counts: Counter[int] = Counter()
    invalid_uid_indices: list[int] = []
    low_uids: list[int] = []
    for idx, entry in enumerate(raw_entries):
        uid = _validate_uid(entry.get("uid"))
        if uid is None:
            invalid_uid_indices.append(idx)
        else:
            uid_counts[uid] += 1
            if uid < 1000:
                low_uids.append(uid)

    if invalid_uid_indices:
        findings.append(
            {
                "severity": "critical",
                "code": "STRUCT-INVALID-UID",
                "title": "存在缺失或非法的条目 UID",
                "detail": f"共有 {len(invalid_uid_indices)} 条条目缺少合法的非负整数 UID（0 <= uid < 2^53）。",
                "entry_indices": invalid_uid_indices,
            }
        )

    dup_uids = sorted(uid for uid, count in uid_counts.items() if count > 1)
    if dup_uids:
        findings.append(
            {
                "severity": "critical",
                "code": "STRUCT-DUPLICATE-UID",
                "title": "扩展包内存在重复 UID",
                "detail": f"包内检测到重复 UID：{dup_uids}，导入酒馆时后者将覆盖前者。",
                "uids": dup_uids,
            }
        )

    # 低位 UID 与官方世界书核心 UID 重叠提示
    official_uids = {
        uid for e in official_entries if (uid := _validate_uid(e.get("uid"))) is not None and uid < 1000
    }
    overlap_low = sorted(set(low_uids) & official_uids)
    if overlap_low:
        findings.append(
            {
                "severity": "info",
                "code": "STRUCT-LOW-UID-OVERLAP",
                "title": "扩展包使用低位 UID（与官方核心段重叠）",
                "detail": (
                    f"包内有 {len(overlap_low)} 条使用低位 UID（如 {overlap_low[:8]}），独立世界书可运行，"
                    "但在合并进合集书或追踪差异时建议通过编译器重分配 200000+ 唯一高位 UID。"
                ),
                "uids": overlap_low[:20],
            }
        )

    # 2. 包内重复标题检查
    title_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for desc in exp_descs:
        key_title = desc["comment"].strip()
        if key_title:
            title_groups[key_title].append(desc)
    for title, group in title_groups.items():
        if len(group) > 1:
            enabled_cnt = sum(1 for d in group if not d["disable"])
            findings.append(
                {
                    "severity": "warning" if enabled_cnt > 1 else "info",
                    "code": "STRUCT-DUPLICATE-TITLE",
                    "title": f"包内存在同名条目「{title}」",
                    "detail": (
                        f"共 {len(group)} 条同名条目（UID: {[d['uid'] for d in group]}，当前启用 {enabled_cnt} 条）；"
                        "若为互斥变体，建议在标题明确注明二选一开关说明。"
                    ),
                    "uids": [d["uid"] for d in group],
                }
            )

    # 3. 官方控制锚点顺序与控制条状态检查
    official_by_uid = {
        uid: e for e in official_entries if (uid := _validate_uid(e.get("uid"))) is not None
    }
    public_functions = next((row for row in official_by_uid.values()
                             if str(row.get("comment", "")).endswith("公共函数") or
                             ("@@generate_before" in str(row.get("content", "")) and
                              "公共函数索引" in str(row.get("content", "")))), official_by_uid.get(8, {}))
    try:
        public_fn_order = int(public_functions.get("order", -2))
    except (TypeError, ValueError):
        public_fn_order = -2

    for desc in exp_descs:
        order_val = desc["order"]
        pos_val = desc["position"]
        parsed = desc["parsed"]
        content = str(desc["raw"].get("content") or "")

        if not isinstance(order_val, (int, float)):
            findings.append(
                {
                    "severity": "warning",
                    "code": "STRUCT-MISSING-ORDER",
                    "title": f"条目 uid={desc['uid']} 缺少数字 order 排序值",
                    "detail": f"条目「{desc['comment']}」的 order={order_val!r} 非数字，可能影响酒馆注入顺序。",
                    "uid": desc["uid"],
                }
            )
            continue

        order_int = int(order_val)

        # 若使用公共函数却排在公共函数之前
        if order_int <= public_fn_order and ("destinyVisibleState" in content or parsed["is_mvu_update"]):
            findings.append(
                {
                    "severity": "warning" if desc["disable"] and not scan_disabled else "critical",
                    "code": "STRUCT-BEFORE-PUBLIC-FUNC",
                    "title": f"条目 uid={desc['uid']} 排在官方公共函数锚点之前",
                    "detail": (
                        f"条目「{desc['comment']}」order={order_int} <= 官方公共函数 `uid={public_functions.get('uid', 8)}` (order={public_fn_order})，"
                        "将导致依赖函数尚未初始化。"
                    ),
                    "uid": desc["uid"],
                }
            )
        elif order_int <= 0 and not parsed["is_enable_replace"]:
            findings.append(
                {
                    "severity": "warning",
                    "code": "STRUCT-ORDER-CORE-COLLISION",
                    "title": f"非控制条目 uid={desc['uid']} 占用官方负/零号锚点区",
                    "detail": f"条目「{desc['comment']}」order={order_int}，建议移至正数区段以免抢占官方版本标记与世界规则。",
                    "uid": desc["uid"],
                }
            )

        # 启用替换控制条自身配置检查
        if parsed["is_enable_replace"]:
            if not desc["constant"]:
                findings.append(
                    {
                        "severity": "warning",
                        "code": "STRUCT-CONTROL-NOT-CONSTANT",
                        "title": f"启用替换控制条 uid={desc['uid']} 未设为常驻（constant=True）",
                        "detail": f"控制条「{desc['comment']}」应保持 `constant=True` 才能作为可靠替换开关生效。",
                        "uid": desc["uid"],
                    }
                )
            if desc["disable"]:
                findings.append(
                    {
                        "severity": "warning",
                        "code": "STRUCT-CONTROL-DISABLED",
                        "title": f"启用替换控制条 uid={desc['uid']} 当前处于禁用状态",
                        "detail": f"控制条「{desc['comment']}」`disable=True`，挂载后不会自动触发替换声明。",
                        "uid": desc["uid"],
                    }
                )

        # [mvu_update] 条目锚点与官方根键污染检查
        if parsed["is_mvu_update"] or "variables_update_rules:" in content:
            if pos_val != 4 or order_int < 9000:
                findings.append(
                    {
                        "severity": "warning",
                        "code": "STRUCT-MVU-ORDER-MISALIGNED",
                        "title": f"MVU 变量更新条目 uid={desc['uid']} 未对齐官方变量注入区",
                        "detail": (
                            f"条目「{desc['comment']}」当前 position={pos_val}, order={order_int}；"
                            "官方 `uid=7`（order=99997, pos=4）及社区扩展（如冒险者扩展 order=99995, pos=4）均位于 `position=4` 且 `order>=99990` 区间。"
                        ),
                        "uid": desc["uid"],
                    }
                )
            # 检测是否在 variables_update_rules 顶层污染非 `事件` 官方根键或散落新根键
            mvu_block = _MVU_TOP_KEY_RE.search(content)
            if mvu_block:
                body_lines = mvu_block.group(1).splitlines()
                indents = [
                    len(ln) - len(ln.lstrip(" "))
                    for ln in body_lines
                    if ln.strip() and not ln.lstrip().startswith("#") and ":" in ln
                ]
                if indents:
                    min_ind = min(indents)
                    top_keys = []
                    for ln in body_lines:
                        if not ln.strip() or ln.lstrip().startswith("#"):
                            continue
                        if (len(ln) - len(ln.lstrip(" "))) == min_ind:
                            m_k = re.match(r"^\s*([^:\s]+)\s*:", ln)
                            if m_k:
                                top_keys.append(m_k.group(1).strip().strip("\"'"))
                    polluting = [k for k in top_keys if k != "事件"]
                    if polluting:
                        findings.append(
                            {
                                "severity": "warning",
                                "code": "STRUCT-MVU-ROOT-POLLUTION",
                                "title": f"MVU 规则条目 uid={desc['uid']} 直接写入官方核心根键或顶层命名空间",
                                "detail": (
                                    f"检测到顶层变量键 {polluting}；建议将扩展专属变量收敛至 `stat_data.事件.<扩展命名空间>` 下，"
                                    "避免污染官方核心根键（世界/主角/任务列表/关系列表/新闻/命运点数）。"
                                ),
                                "uid": desc["uid"],
                                "polluting_keys": polluting,
                            }
                        )
            root_replace = _MVU_ROOT_REPLACE_RE.search(content)
            if root_replace:
                findings.append(
                    {
                        "severity": "warning",
                        "code": "STRUCT-MVU-ROOT-OVERWRITE",
                        "title": f"条目 uid={desc['uid']} 存在整块覆写官方 MVU 根对象的 JSON Patch",
                        "detail": f"检测到对 `/{root_replace.group(1)}` 根路径执行 replace/remove，极易清空玩家存档数据。",
                        "uid": desc["uid"],
                    }
                )

        # 4. 第三方私有 poem-workshop-meta 残留检测
        has_body_meta = bool(WORKSHOP_META_MARKER_RE.search(content))
        extra = desc["raw"].get("extra") if isinstance(desc["raw"].get("extra"), dict) else {}
        extensions = desc["raw"].get("extensions") if isinstance(desc["raw"].get("extensions"), dict) else {}
        extra_cw_keys = sorted(k for k in extra if k in WORKSHOP_EXTRA_FIELDS or str(k).startswith("cw_"))
        ext_cw_keys = sorted(k for k in extensions if str(k).startswith("cw_"))
        has_ws_prefix = parsed["has_ws_prefix"]

        if has_body_meta or extra_cw_keys or ext_cw_keys or has_ws_prefix:
            workshop_residue_count += 1
            residue_parts = []
            if has_body_meta:
                residue_parts.append("正文残留 `poem-workshop-meta:v1` 头")
            if extra_cw_keys:
                residue_parts.append(f"`extra` 残留工坊键 {extra_cw_keys}")
            if ext_cw_keys:
                residue_parts.append(f"`extensions` 残留工坊键 {ext_cw_keys}")
            if has_ws_prefix:
                residue_parts.append("标题残留 `[WS]` 工坊前缀")
            findings.append(
                {
                    "severity": "warning",
                    "code": "STRUCT-WORKSHOP-META-RESIDUE",
                    "title": f"条目 uid={desc['uid']} 残留第三方私有创意工坊元数据",
                    "detail": (
                        f"条目「{desc['comment']}」存在{'、'.join(residue_parts)}；"
                        "独立编译发布前请剥离，避免被酒馆工坊误认覆盖。"
                    ),
                    "uid": desc["uid"],
                    "has_body_meta": has_body_meta,
                    "extra_cw_keys": extra_cw_keys,
                    "ext_cw_keys": ext_cw_keys,
                    "has_ws_prefix": has_ws_prefix,
                }
            )

    return findings, workshop_residue_count
