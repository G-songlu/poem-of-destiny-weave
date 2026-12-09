"""档案中的玩家确认护栏、战斗预检、中文规则名映射与完整度汇总入口。"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
import re
from typing import Any

from src.core.safety import sha256_text

GUARDRAIL_FIELDS = ("design_anchors", "accepted_exceptions")
_EXCEPTION_FIELDS = ("rule_id", "topic", "reason", "user_quote", "scope")
_COMBAT_SECTION = re.compile(r"战斗|技能|法则|战技|登神|生命层级|要素|权能")

OFFICIAL_UID42_TEMPLATE_SPEC: dict[str, Any] = {
    "id": "official_uid42",
    "label": "官方通用角色模板（UID=42）",
    "isCustom": False,
    "sections": [
        "姓名",
        "生命层级与等级",
        "种族",
        "身份与职业",
        "性格",
        "喜爱",
        "外貌特质",
        "衣物装饰",
        "背景故事",
    ],
}

# 全量规则码 -> 直观中文标题映射（覆盖 src/protocol/ 与 src/simulation/ 全部规则码）
RULE_TITLE_MAP: dict[str, str] = {
    # A 类：品质、数值、格式、装备、唯一
    "A-01-DIRECT-ATTR-MOD": "效果直接修改五维属性",
    "A-02-SKILL-COST": "技能资源消耗超出品质区间",
    "A-02-SKILL-POWER": "技能威力超出品质区间",
    "A-02-ATTR-CHECK-CAP": "属性检定修正超出品质上限",
    "A-02-DMG-PCT-CAP": "伤害百分比加成超出品质上限",
    "A-02-DR-CAP": "减伤比例超出品质上限",
    "A-02-GEAR-STAT": "装备攻防数值超出品质区间",
    "A-02-HIT-DODGE-CAP": "命中或闪避修正超出品质上限",
    "A-02-LIFESTEAL-CAP": "吸血回复比例超出品质上限",
    "A-02-PEN-CAP": "穿透比例超出品质上限",
    "A-03-AFFIX-CAP": "词条数量超出品质上限",
    "A-04-DAMAGE-CATEGORY": "伤害类型未对齐官方四大类",
    "A-ACTION-POWER": "动作类技能威力异常",
    "A-DISTANCE-LAYER": "射程距离层级不规范",
    "A-DISTANCE-QUALITY-CAP": "射程与范围超出品质上限",
    "A-GEAR-STAT-RANGE": "装备攻防数值超出品质区间",
    "A-HOLDING-QUALITY": "持有物品质超出允许范围",
    "A-HOLDING-TIER": "持有物与当前生命层级不匹配",
    "A-MOVE-CAP": "位移或移动格数超出上限",
    "A-QUALITY-NAME": "品质名称不在官方七档内",
    "A-SKILL-POWER-FORMAT": "技能威力格式不规范",
    "A-TIER-QUALITY-CAP": "品质超出当前生命层级上限",
    "A-UNIQUE-CRAFT": "唯一品质需写明专属来源或打造脉络",
    "A-UNIQUE-ORIGIN": "唯一品质缺少合理起源依据",
    "A-UNIQUE-POWER-QUALITY": "唯一品质与威力标尺不匹配",
    "A-FORMATION-MEMBERS": "战阵最低需求人数不足",
    "A-FORMATION-EXTRA-POWER": "战阵每人额外威力超出品质区间",
    # B / C / D / E / 战斗机制与交互类
    "B-01-MISSING-ACTION-TYPE": "技能缺少行动类型说明",
    "B-02-PASSIVE-PROC-UNBOUNDED": "被动触发缺少频率或次数约束",
    "B-INSCRIPTION-QUALITY": "低品质装备携带铭文",
    "B-INSCRIPTION-FORMAT": "装备铭文格式待规范",
    "C-01-NO-SAVE-CHECK": "强控效果缺少对抗检定",
    "C-02-DURATION-CAP": "控制或状态持续回合超出上限",
    "C-02-UNBOUNDED-STACK": "状态层数缺少叠加上限",
    "C-03-DISPEL-LOCK": "状态缺少解除或驱散途径",
    "D-01-TIER-MISMATCH": "登神能力与当前生命层级不匹配",
    "D-02-LAW-FORMAT": "法则格式不规范",
    "D-02-LAW-SCALE": "法则影响尺度越界",
    "D-02-TIMESTOP-ACTION": "时间暂停类动作回合异常",
    "D-03-ABSOLUTE-WORDING": "存在绝对化或无解措辞",
    "D-ASCENSION-EFFECT-COUNT": "登神能力词条数量异常",
    "D-ELEMENT-PASSIVE-COST": "要素被动消耗设定异常",
    "D-POWER-NESTED-FORMAT": "权能嵌套格式不规范",
    "E-01-LIFESTEAL-AOE": "范围伤害联动吸血缺少限额",
    "E-02-REFUND-PROC-SNOWBALL": "资源返还与连续触发存在滚雪球风险",
    "BLACKOUT-01-INTERACTION-DENIAL": "存在剥夺对手交互权的设计",
    "LOOP-01-SELF-FUELING": "存在自循环永动风险",
    "PRIV-01-AUTO-TRIGGER-CC": "自动触发强控缺少代价或限制",
    "PRIV-01-ZERO-COST-ACTIVE": "主动技能缺少资源或行动代价",
    "P3-GOOD-TRADEOFF": "代价与收益权衡参考",
    "P3-RES-THEME": "资源与主题契合度参考",
    "LLM-LOAD-01": "长文或复杂逻辑增加结算负担",
    # CORE / 基础面板与机制覆盖类
    "CORE-AFFIX-DAMAGE-STACK": "词条存在纯伤害堆叠",
    "CORE-ASCENSION-COUNT": "登神能力数量与等级不匹配",
    "CORE-ASCENSION-EXCLUSIVE": "要素、权能与法则不可并存",
    "CORE-ATTRIBUTE-BUDGET": "五维属性总和超出守恒预算",
    "CORE-COVER": "高阶核心机制覆盖不足",
    "COVER": "高阶核心机制覆盖不足",
    "CORE-EQUIPMENT-CLASS": "装备类型或穿戴槽位不规范",
    "CORE-HOLDING-LIMIT": "持有物数量超出上限",
    "CORE-HOLDING-QUANTITY": "持有物数量与层级配置不匹配",
    "CORE-LEVEL-TIER": "等级与生命层级不匹配",
    "CORE-PARTIAL-PANEL": "角色战斗面板信息不完整",
    "CORE-RESOURCE-CURRENT": "当前资源值高于上限或异常",
    "CORE-RESOURCE-FORMULA": "资源上限不符合官方换算公式",
    "CORE-SKILL-COUNT": "技能数量超出层级常规配置",
    "SKILL_N": "技能数量超出层级常规配置",
    # 软提示 / 静态提取 / 协议来源
    "PROTOCOL-SOURCE-UNVERIFIED": "生效战斗协议来源未核验",
    "SOFT-COMPLEXITY": "机制追踪项偏多，建议精简结算",
    "SOFT-RANGE-TARGETS": "射程或作用目标描述待明确",
    "STATIC-COMBAT-DYNAMIC": "战斗数值由动态脚本计算，需结合存档核对",
    "STATIC-COMBAT-UNAVAILABLE": "未提取到静态战斗面板数据",
    # 叙事与生命层级标尺
    "SCALE-AGE-LIFESPAN": "年龄与寿命标尺需核对",
    "SCALE-FLIGHT": "飞行能力与生命层级门槛需核对",
    "SCALE-POWER-STATUS": "战力描写与社会位格标尺需核对",
    "SCALE-VOID": "虚海存活能力与层级门槛需核对",
    "SCALE-WORLD-TERMS": "世界观术语与设定口径需核对",
    # EJS / Patch / MVU / 事件 / 初始化
    "SYNTAX-EJS-ERR": "EJS 模板静态语法错误",
    "EJS-01-MACRO-IN-SCRIPT": "EJS 代码块内混入酒馆宏",
    "EJS-MACRO-HAZARD": "EJS 代码块内混入酒馆宏",
    "PATCH-01-INVALID-ADD-OP": "变量更新使用了不兼容的 add 操作",
    "PATCH-INVALID-ADD-OP": "变量更新使用了不兼容的 add 操作",
    "MVU-PATH-ERR": "MVU 变量路径不合法",
    "MVU-UNKNOWN-ROOT": "MVU 变量根路径未定义",
    "MVU-TYPO-PATH": "MVU 变量路径疑似拼写错误",
    "MVU-READONLY-MUTATION": "尝试改写只读 MVU 变量",
    "MVU-RANGE-OR-TYPE": "MVU 变量值类型或范围越界",
    "MVU-EVENT-INIT-RISK": "事件初始化写入 MVU 变量存在风险",
    "MVU-SETLOCALVAR-MISUSE": "本地缓存写入误用于 MVU 变量路径",
    "EVT-BROKEN-EDGE": "事件图连线指向不存在的节点",
    "EVT-DEAD-BRANCH": "事件图非结局节点缺少后续出边",
    "EVT-GATE-DEADLOCK": "事件图门控存在死锁条件",
    "EVT-ORPHAN-ENDING": "事件图存在无法到达的孤立结局",
    "EVT-UNREACHABLE-NODE": "事件图存在无法到达的孤立节点",
    "EVENT-RAILROAD-CHECK": "事件流程存在强制单轨推进风险",
    "EVENT-PATCH-OP-ADD": "变量更新使用了不兼容的 add 操作",
    "EVENT-SIGNAL-DESTRUCTIVE": "禁止覆盖或删除事件信号列表",
    "EVENT-VAR-OUTSIDE-ROOT": "事件变量写入了未定义根路径",
    "EVENT-EJS-NOCACHE": "脚本写入事件状态缺少 noCache 选项",
    "EVENT-VAR-VISIBILITY-HINT": "自定义事件变量缺少展示与更新提示",
    "EVT-06-UNGATED-LARGE-EVENT": "大型事件缺少入口门控条件",
    "EVT-07-RENDER-TIME-CHAT-WRITE": "渲染阶段直接改写聊天状态存在风险",
    "EVT-08-GLOBAL-SLOT-CONFLICT": "全局槽位命名存在冲突风险",
    "INIT-01-SKILLCOUNT-OVERWRITE": "初始化逻辑可能覆盖既有技能",
    "INIT-02-EMPTY-BAG-OVERWRITE": "初始化逻辑可能覆盖既有背包道具",
    "INIT-03-FUZZY-INCLUDES-MATCH": "初始化判定使用宽泛包含匹配存在误判风险",
}

_RULE_PREFIX_FALLBACK: tuple[tuple[str, str], ...] = (
    ("A-", "战斗数值与格式待核对"),
    ("B-", "行动与触发机制待核对"),
    ("C-", "控制与状态约束待核对"),
    ("D-", "登神与法则边界待核对"),
    ("E-", "战斗联动机制待核对"),
    ("CORE-", "基础面板与配置约束待核对"),
    ("SOFT-", "构筑复杂度提醒"),
    ("STATIC-", "静态构筑提取提示"),
    ("PROTOCOL-", "战斗协议来源提醒"),
    ("SCALE-", "生命层级标尺待核对"),
    ("MVU-", "MVU 变量路径待核对"),
    ("EJS-", "模板脚本语法待核对"),
    ("SYNTAX-", "模板脚本语法待核对"),
    ("PATCH-", "变量更新指令待核对"),
    ("EVT-", "事件图结构待核对"),
    ("EVENT-", "事件流程待核对"),
    ("INIT-", "初始化脚本待核对"),
    ("BLACKOUT-", "战斗交互体验待核对"),
    ("LOOP-", "战斗循环机制待核对"),
    ("PRIV-", "技能代价与触发约束待核对"),
    ("P3-", "构筑权衡参考"),
    ("LLM-", "结算复杂度提示"),
)

_RAW_RULE_CODE_RE = re.compile(
    r"(?:\[\s*[A-Z]{1,12}(?:[-_][A-Z0-9]+)+\s*\]|\b[A-Z]{1,12}(?:-[A-Z0-9]+)+\b)"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def localize_rule_title(rule_id: str | None, *, card_name: str = "") -> str:
    """将内部英文规则码映射为 100% 直观中文标题（绝不返回英文 rule_id）。"""
    code = str(rule_id or "").strip().upper()
    cn = RULE_TITLE_MAP.get(code)
    if not cn and code:
        for prefix, fallback in _RULE_PREFIX_FALLBACK:
            if code.startswith(prefix):
                cn = fallback
                break
    if not cn:
        cn = "协议合规待核对"
    clean_card = str(card_name or "").strip()
    if clean_card and clean_card != cn:
        return f"{clean_card} · {cn}"
    return cn


def sanitize_finding_title(title: str | None, *, rule_id: str | None = "", card_name: str = "") -> str:
    """清洗审阅/排雷条目标题，彻底清除英文规则码残留。"""
    raw = str(title or "").strip()
    if not raw:
        return localize_rule_title(rule_id, card_name=card_name)

    detected_code = str(rule_id or "").strip()
    if not detected_code:
        if m := _RAW_RULE_CODE_RE.search(raw):
            detected_code = m.group(0).strip("[] ")

    # 若标题中包含规则码（如 "破魔刺 · A-02-SKILL-POWER" 或 "[A-SKILL-POWER-FORMAT] ..."）则替换为中文规则名
    if _RAW_RULE_CODE_RE.search(raw):
        cleaned = _RAW_RULE_CODE_RE.sub("", raw)
        cleaned = re.sub(r"\s*[·•|—\-:：]+\s*$", "", cleaned)
        cleaned = re.sub(r"^\s*[·•|—\-:：]+\s*", "", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        cn_rule = localize_rule_title(detected_code)
        clean_card = str(card_name or "").strip()
        if cleaned and _CJK_RE.search(cleaned):
            if clean_card and cleaned == clean_card:
                return f"{clean_card} · {cn_rule}"
            if cn_rule in cleaned:
                return cleaned
            return f"{cleaned} · {cn_rule}"
        return localize_rule_title(detected_code, card_name=clean_card)

    # 若标题本身是纯英文大写规则词（如 "COVER"、"SKILL_N"），同样转为中文
    upper_raw = raw.upper()
    if upper_raw in RULE_TITLE_MAP:
        return localize_rule_title(upper_raw, card_name=card_name)
    if not _CJK_RE.search(raw) and re.fullmatch(r"[A-Za-z0-9_.\-\s]+", raw):
        return localize_rule_title(detected_code or raw, card_name=card_name)
    return raw


def load_protocol_baseline(dossiers_dir: Path, default_dir: Path, *, config: dict | None = None,
                           path: Path | None = None) -> dict:
    from src.protocol.auditor import _load_baseline

    if path is None and dossiers_dir.resolve() != default_dir.resolve():
        path = dossiers_dir / ".rules-baseline.json"
    return _load_baseline(cfg=config, out_path=path)


def _nonempty_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}须为非空文本。")
    return value


def normalize_template_spec(spec: dict | None) -> dict[str, Any]:
    """规范化角色模板声明；未传或空时返回官方 UID=42 通用角色模板。"""
    if not spec:
        return deepcopy(OFFICIAL_UID42_TEMPLATE_SPEC)
    if isinstance(spec, str):
        cleaned_id = spec.strip()
        if not cleaned_id or cleaned_id == OFFICIAL_UID42_TEMPLATE_SPEC["id"]:
            return deepcopy(OFFICIAL_UID42_TEMPLATE_SPEC)
        raise ValueError("自定义模板 templateSpec 须为包含 label 与 sections 列表的对象。")
    if not isinstance(spec, dict):
        raise ValueError("模板声明 templateSpec 须为 JSON 对象。")

    raw_id = str(spec.get("id") or "").strip()
    raw_sections = spec.get("sections")
    if raw_id == OFFICIAL_UID42_TEMPLATE_SPEC["id"] and not raw_sections:
        return deepcopy(OFFICIAL_UID42_TEMPLATE_SPEC)
    if not isinstance(raw_sections, list):
        raise ValueError("自定义模板 templateSpec.sections 须为至少包含 1 项章节名的字符串列表。")

    sections: list[str] = []
    seen: set[str] = set()
    for item in raw_sections:
        if not isinstance(item, str):
            continue
        sec = item.strip()
        if not sec:
            continue
        if len(sec) > 80:
            raise ValueError("模板章节名称请控制在 80 字以内。")
        if sec not in seen:
            seen.add(sec)
            sections.append(sec)
    if not sections:
        raise ValueError("自定义模板 templateSpec.sections 至少需要 1 个有效章节名。")

    is_official = raw_id == OFFICIAL_UID42_TEMPLATE_SPEC["id"] and sections == OFFICIAL_UID42_TEMPLATE_SPEC["sections"]
    if is_official:
        return deepcopy(OFFICIAL_UID42_TEMPLATE_SPEC)

    label = str(spec.get("label") or "").strip() or (raw_id or "自定义角色模板")
    if len(label) > 120:
        raise ValueError("模板名称请控制在 120 字以内。")
    template_id = raw_id or ("custom_" + sha256_text(label + "|" + "|".join(sections))[:10])
    return {
        "id": template_id,
        "label": label,
        "isCustom": True,
        "sections": sections,
    }


def _extract_alias_field(mapping: dict, primary: str, alias: str, label: str) -> tuple[bool, Any]:
    has_primary = primary in mapping
    has_alias = alias in mapping
    if has_primary and has_alias and mapping[primary] != mapping[alias]:
        raise ValueError(f"{label} 的 {primary} 与 {alias} 取值不一致。")
    if has_primary:
        return True, mapping[primary]
    if has_alias:
        return True, mapping[alias]
    return False, None


def _normalize_exception_item(item: object) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError(
            "每条已确认例外须提供 rule_id、topic、reason、user_quote 和 scope"
            "（expectedKeys: rule_id/ruleId, topic, reason, user_quote/userQuote, scope）。"
        )
    normalized: dict[str, Any] = {}
    alias_map = {"ruleId": "rule_id", "userQuote": "user_quote"}
    for key, val in item.items():
        canon = alias_map.get(key, key)
        if canon in normalized and normalized[canon] != val:
            raise ValueError(f"已确认例外的 {key} 与 {canon} 取值不一致。")
        normalized[canon] = val
    if set(normalized) != set(_EXCEPTION_FIELDS):
        raise ValueError(
            "每条已确认例外须提供 rule_id、topic、reason、user_quote 和 scope"
            "（expectedKeys: rule_id/ruleId, topic, reason, user_quote/userQuote, scope）。"
        )
    return normalized


def update_confirmed_guardrails(direction: dict, data: dict, quote: str) -> bool:
    changes = {}
    has_anchors, raw_anchors = _extract_alias_field(data, "design_anchors", "designAnchors", "核心设计锚点")
    if has_anchors:
        raw = raw_anchors
        if not isinstance(raw, list) or len(raw) > 5:
            raise ValueError("核心设计锚点须为短句列表，最多 5 条。")
        anchors = [_nonempty_text(item, "核心设计锚点").strip() for item in raw]
        if any(len(anchor) > 160 or len(anchor.splitlines()) != 1 for anchor in anchors) or len(set(anchors)) != len(anchors):
            raise ValueError("每条核心设计锚点须为不重复的单行短句，最多 160 字符。")
        changes["design_anchors"] = anchors

    has_exceptions, raw_exceptions = _extract_alias_field(data, "accepted_exceptions", "acceptedExceptions", "已确认例外")
    if has_exceptions:
        raw = raw_exceptions
        if not isinstance(raw, list):
            raise ValueError("已确认例外须为列表。")
        existing = direction.get("accepted_exceptions") or []
        existing_by_id = {
            (str(row.get("rule_id") or "").strip(), str(row.get("scope") or "").strip()): row
            for row in existing
            if isinstance(row, dict)
        }
        effective_quote = quote if isinstance(quote, str) and quote.strip() else ""
        keys, exceptions = set(), []
        normalized_rows = [_normalize_exception_item(item) for item in raw]
        if not effective_quote:
            fallback_quotes = list(dict.fromkeys(
                str(row["user_quote"]).strip()
                for row in normalized_rows
                if isinstance(row.get("user_quote"), str) and row["user_quote"].strip()
            ))
            effective_quote = "\n".join(fallback_quotes)
        for item in normalized_rows:
            exception = {key: _nonempty_text(item[key], key) for key in _EXCEPTION_FIELDS}
            for key in ("rule_id", "topic", "scope"):
                exception[key] = exception[key].strip()
            identity = (exception["rule_id"], exception["scope"])
            prev = existing_by_id.get(identity)
            unchanged = (
                prev is not None
                and str(prev.get("topic") or "").strip() == exception["topic"]
                and str(prev.get("reason") or "").strip() == str(exception["reason"] or "").strip()
            )
            if unchanged:
                if exception["user_quote"] not in effective_quote:
                    prev_quote = prev.get("user_quote")
                    if isinstance(prev_quote, str) and prev_quote.strip():
                        exception["user_quote"] = prev_quote
            elif exception["user_quote"] not in effective_quote:
                raise ValueError("新增或修改例外时，user_quote 须逐字摘自本次提交的用户原话。")
            if identity in keys:
                raise ValueError("同一作用范围内的同一规则只需登记一次例外。")
            keys.add(identity)
            exceptions.append(exception)
        changes["accepted_exceptions"] = exceptions

    changed = any(direction.get(field, []) != value for field, value in changes.items())
    if changed:
        direction.update(changes)
    return changed


def human_exception_change(direction: dict, body: dict) -> list[dict]:
    rule = _nonempty_text(body.get("rule_id"), "规则").strip()
    scope = _nonempty_text(body.get("scope"), "作用范围").strip()
    action = body.get("action")
    if action not in ("add", "remove"):
        raise ValueError("请选择豁免或撤销豁免。")
    records = list(direction.get("accepted_exceptions") or [])
    matching = next((index for index, record in enumerate(records)
                     if record["rule_id"] == rule and record["scope"] == scope), None)
    if action == "remove":
        if matching is not None:
            records.pop(matching)
    else:
        reason = body.get("reason", "")
        if not isinstance(reason, str):
            raise ValueError("备注须为文本。")
        row = {"rule_id": rule, "scope": scope, "topic": _nonempty_text(body.get("topic"), "主题").strip(),
               "reason": reason.strip() or "玩家已在网页直接豁免", "user_quote": "网页一键豁免"}
        if matching is None:
            records.append(row)
        else:
            records[matching] = row
    return records


def _combat_fields(direction: dict) -> tuple[str, dict]:
    """统一从 formal_markdown 与 structured_draft 提取战斗核查输入。"""
    return str(direction.get("formal_markdown") or ""), direction.get("structured_draft") or {}


def dossier_guardrail_card(direction: dict, baseline: Callable[[], dict]) -> str | None:
    from src.protocol.combat_guardrail import has_combat_content, role_guardrail, role_tier

    content, draft = _combat_fields(direction)
    role = {**direction, "formal_markdown": content}
    if not (any(direction.get(field) for field in GUARDRAIL_FIELDS) or has_combat_content(content, draft)
            or (direction.get("combat_enabled") and draft) or role_tier(role) is not None):
        return None
    return role_guardrail(baseline(), role)


def check_dossier_revision(direction: dict, baseline: Callable[[], dict], *, force: bool = False,
                            submitted_draft: dict | None = None) -> dict | None:
    from src.protocol.combat_guardrail import check_revision, has_combat_content

    content, stored_draft = _combat_fields(direction)
    draft = submitted_draft if submitted_draft is not None else stored_draft
    if not force and not has_combat_content(content, draft):
        return None
    return check_revision(content, baseline(), {**direction, "formal_markdown": content}, structured_draft=draft)


def _active_protocol_summary(baseline: dict) -> dict[str, str]:
    active = baseline.get("active_protocol") or {}
    mode = str(active.get("mode") or ("extended" if active.get("candlc") else "official"))
    display_name = str(
        active.get("display_name")
        or ("更复杂与全面的战斗协议" if mode == "extended" else "官方战斗协议")
    )
    filename = str(
        active.get("filename")
        or ((active.get("candlc") or {}).get("filename") if mode == "extended" else None)
        or (active.get("official_worldbook") or {}).get("filename")
        or ""
    )
    return {
        "mode": mode,
        "display_name": display_name,
        "filename": filename,
    }


_PASSIVE_SKILL_RE = re.compile(r"^(?:被[动動]|passive\b)", re.I)
_ASCENSION_KINDS_SET = frozenset({"element", "power", "law", "divinity", "domain", "ascension"})
_HOLDING_KINDS_SET = frozenset({"equipment", "item", "asset", "holdings", "gear", "bag"})
_PANEL_KINDS_SET = frozenset({"panel", "loadout", "coverage", "status"})
_VALID_COMBAT_SECTIONS = frozenset({"panel", "active", "passive", "holdings", "ascension"})


def _is_passive_skill_card(card: dict | None) -> bool:
    if not isinstance(card, dict):
        return False
    candidates: list[str] = []
    for key in ("type", "kind", "actionType"):
        val = card.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())
    raw_tags = card.get("tagsList") or card.get("tags") or card.get("标签")
    if isinstance(raw_tags, list):
        candidates.extend(str(t).strip() for t in raw_tags if isinstance(t, str) and t.strip())
    elif isinstance(raw_tags, str) and raw_tags.strip():
        candidates.append(raw_tags.strip())
    return any(
        _PASSIVE_SKILL_RE.match(token) or "被动" in token or "被動" in token
        for token in candidates
    )


def _infer_combat_section(
    kind: str,
    card_name: str,
    raw_card_by_pair: dict[tuple[str, str], dict],
    raw_card_by_name: dict[str, dict],
    card_row: dict,
) -> str:
    explicit = str(card_row.get("section") or "").strip().lower()
    if explicit in _VALID_COMBAT_SECTIONS:
        return explicit
    norm_kind = str(kind or "").strip().lower()
    if norm_kind in _PANEL_KINDS_SET:
        return "panel"
    if norm_kind in _HOLDING_KINDS_SET:
        return "holdings"
    if norm_kind in _ASCENSION_KINDS_SET:
        return "ascension"
    if norm_kind == "passive":
        return "passive"
    if norm_kind == "active":
        return "active"
    if norm_kind == "skill":
        raw_card = raw_card_by_pair.get((norm_kind, card_name)) or raw_card_by_name.get(card_name) or card_row
        return "passive" if _is_passive_skill_card(raw_card) else "active"
    if any(token in card_name for token in ("面板", "五维", "层级", "覆盖", "持有与技能数量")):
        return "panel"
    return "active"


def _normalize_light_level(value: object) -> str | None:
    text = str(value or "").strip().lower()
    if text in {"red", "error"}:
        return "red"
    if text in {"yellow", "warn", "warning"}:
        return "yellow"
    return None


def _is_exempted_entry(obj: object) -> bool:
    if not isinstance(obj, dict):
        return False
    if obj.get("exempted") is True or obj.get("exception") is True:
        return True
    status = str(obj.get("status") or obj.get("light") or "").strip().lower()
    return status == "exempted"


def _extract_protocol_findings(
    compliance: dict | None,
    raw_cards: list[tuple[str, dict, bool]] | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    """从实时 compliance['cards'] 提取未豁免的红/黄灯协议明细，并返回 (findings, red_cards, yellow_cards)。"""
    if not isinstance(compliance, dict):
        return [], 0, 0

    raw_card_by_pair: dict[tuple[str, str], dict] = {}
    raw_card_by_name: dict[str, dict] = {}
    for raw_kind, raw_card, _ in raw_cards or []:
        if not isinstance(raw_card, dict):
            continue
        rname = str(raw_card.get("name") or "").strip()
        if not rname:
            continue
        raw_card_by_pair[(str(raw_kind or "").strip().lower(), rname)] = raw_card
        raw_card_by_name.setdefault(rname, raw_card)

    cards = compliance.get("cards")
    if not isinstance(cards, list):
        counts = compliance.get("counts") or {}
        return [], int(counts.get("red") or 0), int(counts.get("yellow") or 0)

    extracted: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str, str, str]] = set()
    red_card_count = 0
    yellow_card_count = 0

    for card in cards:
        if not isinstance(card, dict):
            continue
        card_comp = card.get("compliance") if isinstance(card.get("compliance"), dict) else {}
        if card.get("exempted") is True or card_comp.get("exempted") is True:
            continue
        if str(card.get("status") or card_comp.get("status") or "").strip().lower() == "exempted":
            continue

        kind = str(card.get("kind") or "").strip().lower()
        card_name = str(card.get("name") or card.get("cardName") or "战斗构筑").strip() or "战斗构筑"
        section = _infer_combat_section(kind, card_name, raw_card_by_pair, raw_card_by_name, card)

        raw_items = card_comp.get("findings")
        if not isinstance(raw_items, list):
            raw_items = card.get("findings") if isinstance(card.get("findings"), list) else card.get("issues")

        card_has_red = False
        card_has_yellow = False

        if isinstance(raw_items, list) and raw_items:
            for item in raw_items:
                if not isinstance(item, dict) or _is_exempted_entry(item):
                    continue
                lvl = _normalize_light_level(
                    item.get("level") or item.get("light") or item.get("severity") or item.get("status")
                )
                if not lvl:
                    continue
                if lvl == "red":
                    card_has_red = True
                else:
                    card_has_yellow = True
                rule_id = str(item.get("rule_id") or item.get("ruleId") or item.get("code") or "").strip()
                reason = str(item.get("reason") or item.get("detail") or item.get("message") or "").strip()
                hint = str(item.get("hint") or item.get("suggestion") or "").strip()
                raw_title = str(item.get("title") or "").strip()
                title = (
                    sanitize_finding_title(raw_title, rule_id=rule_id, card_name=card_name)
                    if raw_title
                    else localize_rule_title(rule_id, card_name=card_name)
                )
                dedup_key = (section, card_name, rule_id, lvl, reason)
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                extracted.append(
                    {
                        "level": lvl,
                        "category": "protocol",
                        "title": title,
                        "cardName": card_name,
                        "section": section,
                        "ruleId": rule_id,
                        "reason": reason,
                        "hint": hint,
                    }
                )
        else:
            # 兼容仅含卡片级 light/status/level 的精简结构（无 findings 明细数组）
            if card_comp.get("exception") is True:
                continue
            card_lvl = _normalize_light_level(
                card_comp.get("level") or card.get("light") or card.get("level") or card.get("status")
            )
            if card_lvl:
                if card_lvl == "red":
                    card_has_red = True
                else:
                    card_has_yellow = True
                rule_id = str(card.get("rule_id") or card.get("ruleId") or "").strip()
                reason = str(
                    card.get("reason") or card.get("detail") or card.get("message") or f"「{card_name}」存在待核查的协议项。"
                ).strip()
                hint = str(card.get("hint") or card.get("suggestion") or "").strip()
                raw_title = str(card.get("title") or "").strip()
                title = (
                    sanitize_finding_title(raw_title, rule_id=rule_id, card_name=card_name)
                    if raw_title
                    else localize_rule_title(rule_id, card_name=card_name)
                )
                dedup_key = (section, card_name, rule_id, card_lvl, reason)
                if dedup_key not in seen_keys:
                    seen_keys.add(dedup_key)
                    extracted.append(
                        {
                            "level": card_lvl,
                            "category": "protocol",
                            "title": title,
                            "cardName": card_name,
                            "section": section,
                            "ruleId": rule_id,
                            "reason": reason,
                            "hint": hint,
                        }
                    )

        if card_has_red:
            red_card_count += 1
        elif card_has_yellow:
            yellow_card_count += 1

    extracted.sort(key=lambda row: 0 if row["level"] == "red" else 1)
    return extracted, red_card_count, yellow_card_count


def _is_protocol_finding(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    cat = str(item.get("category") or item.get("kind") or "").strip().lower()
    return cat in {"protocol", "combat"}


def _normalize_preflight_summary(
    preflight: dict | None,
    *,
    fallback_checked_at: str,
    fallback_red: int,
    fallback_yellow: int,
    live_protocol_findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    live_findings = list(live_protocol_findings or [])
    live_red = sum(1 for item in live_findings if item.get("level") == "red")
    live_yellow = sum(1 for item in live_findings if item.get("level") == "yellow")

    if isinstance(preflight, dict) and "status" in preflight:
        existing_findings = [item for item in (preflight.get("findings") or []) if isinstance(item, dict)]
        existing_protocol = [item for item in existing_findings if _is_protocol_finding(item)]
        other_findings = [item for item in existing_findings if not _is_protocol_finding(item)]

        live_checked = live_protocol_findings is not None
        has_stale_protocol = (
            bool(existing_protocol)
            or int(preflight.get("protocolRed") or 0) > 0
            or int(preflight.get("protocolYellow") or 0) > 0
        )
        need_protocol_sync = live_checked and (
            (not live_findings and has_stale_protocol)
            or (bool(live_findings) and (
                not existing_findings
                or len(existing_protocol) != len(live_findings)
                or int(preflight.get("protocolRed") or 0) != live_red
                or int(preflight.get("protocolYellow") or 0) != live_yellow
                or any(not (item.get("cardName") and item.get("section")) for item in existing_protocol)
            ))
        )

        if need_protocol_sync:
            merged_findings = [*live_findings, *other_findings]
            protocol_red = live_red
            protocol_yellow = live_yellow
        else:
            merged_findings = existing_findings
            protocol_red = int(preflight.get("protocolRed") or 0)
            protocol_yellow = int(preflight.get("protocolYellow") or 0)

        sanitized_findings: list[dict[str, Any]] = []
        for item in merged_findings:
            rule_code = str(item.get("ruleId") or item.get("rule_id") or item.get("code") or "").strip()
            cname = str(item.get("cardName") or "").strip()
            clean_title = sanitize_finding_title(item.get("title"), rule_id=rule_code, card_name=cname)
            if clean_title != item.get("title"):
                sanitized_findings.append({**item, "title": clean_title})
            else:
                sanitized_findings.append(item)
        merged_findings = sanitized_findings

        consistency_count = int(preflight.get("consistencyCount") or 0)
        conflict_count = int(preflight.get("conflictCount") or 0)
        has_red = protocol_red > 0 or any(_normalize_light_level(item.get("level")) == "red" for item in merged_findings)
        has_yellow = (
            protocol_yellow > 0
            or consistency_count > 0
            or conflict_count > 0
            or any(_normalize_light_level(item.get("level")) == "yellow" for item in merged_findings)
        )
        raw_status = str(preflight.get("status") or "ok")
        status = "error" if has_red else ("warn" if has_yellow else ("ok" if raw_status in {"error", "warn"} else raw_status))
        out: dict[str, Any] = {
            "status": status,
            "checkedAt": str(preflight.get("checkedAt") or fallback_checked_at or ""),
            "protocolRed": protocol_red,
            "protocolYellow": protocol_yellow,
            "consistencyCount": consistency_count,
            "conflictCount": conflict_count,
            "findings": merged_findings,
        }
        if "elapsedMs" in preflight:
            out["elapsedMs"] = preflight["elapsedMs"]
        return out

    eff_red = live_red if live_findings else fallback_red
    eff_yellow = live_yellow if live_findings else fallback_yellow
    status = "error" if eff_red > 0 else ("warn" if eff_yellow > 0 else "ok")
    return {
        "status": status,
        "checkedAt": str(fallback_checked_at or ""),
        "protocolRed": eff_red,
        "protocolYellow": eff_yellow,
        "consistencyCount": 0,
        "conflictCount": 0,
        "findings": live_findings,
    }


def _trim_text(value: object, limit: int) -> str:
    text = str(value or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def compact_compliance_receipt(compliance: dict | None, *, max_findings: int = 24) -> dict[str, Any] | None:
    """瘦身写回执中的 compliance：去绿灯卡与重复 findings，仅保留红/黄/豁免摘要与核心统计。"""
    if not isinstance(compliance, dict):
        return None
    counts = dict(compliance.get("counts") or {})
    level = str(compliance.get("level") or "").strip().lower()
    if level not in {"red", "yellow", "green", "exempted"}:
        if int(counts.get("red") or 0) > 0:
            level = "red"
        elif int(counts.get("yellow") or 0) > 0:
            level = "yellow"
        else:
            level = "green"

    compact_findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for card in compliance.get("cards") or []:
        if not isinstance(card, dict):
            continue
        card_name = str(card.get("name") or card.get("cardName") or "").strip()
        card_comp = card.get("compliance") if isinstance(card.get("compliance"), dict) else {}
        card_exempted = _is_exempted_entry(card) or _is_exempted_entry(card_comp)
        raw_items = card_comp.get("findings")
        if not isinstance(raw_items, list):
            raw_items = card.get("findings") if isinstance(card.get("findings"), list) else []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            item_exempted = card_exempted or _is_exempted_entry(item)
            raw_lvl = _normalize_light_level(
                item.get("level") or item.get("light") or item.get("severity") or item.get("status")
            )
            if item_exempted:
                eff_lvl = "exempted"
            elif raw_lvl in {"red", "yellow"}:
                eff_lvl = raw_lvl
            else:
                continue
            rule_id = str(item.get("rule_id") or item.get("ruleId") or item.get("code") or "").strip()
            scope = str(item.get("scope") or card_name or "").strip()
            title = sanitize_finding_title(item.get("title"), rule_id=rule_id, card_name=card_name)
            message = _trim_text(item.get("reason") or item.get("message") or item.get("detail") or "", 240)
            dedup_key = (eff_lvl, rule_id, scope, message)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            row: dict[str, Any] = {
                "rule_id": rule_id,
                "level": eff_lvl,
                "scope": scope,
                "title": title,
                "message": message,
            }
            if hint := _trim_text(item.get("hint") or "", 160):
                row["hint"] = hint
            if user_quote := _trim_text(item.get("user_quote") or "", 200):
                row["user_quote"] = user_quote
            if item_exempted and item.get("originalLevel"):
                row["original_level"] = str(item["originalLevel"])
            compact_findings.append(row)

    order = {"red": 0, "yellow": 1, "exempted": 2}
    compact_findings.sort(key=lambda row: order.get(row["level"], 3))

    out: dict[str, Any] = {
        "level": level,
        "counts": counts,
        "active_protocol": compliance.get("active_protocol") or {},
        "findings": compact_findings[:max_findings],
    }
    if len(compact_findings) > max_findings:
        out["findingsTotal"] = len(compact_findings)
    if anchors := compliance.get("design_anchors"):
        out["design_anchors"] = list(anchors)
    if pcode := compliance.get("personalityCode"):
        out["personalityCode"] = pcode
    return out


def compute_dossier_completeness(
    dossier: dict,
    direction: dict,
    baseline_loader_or_dict: dict | Callable[[], dict],
    *,
    preflight: dict | None = None,
) -> dict[str, Any]:
    """汇总当前档案模板、生效战斗协议核查与排雷状态（程序不做人设 9 项同义词扫描）。"""
    from src.protocol.combat_guardrail import _revision_inputs, has_combat_content

    baseline = baseline_loader_or_dict() if callable(baseline_loader_or_dict) else (baseline_loader_or_dict or {})
    raw_spec = direction.get("template_spec") or dossier.get("template_spec")
    template = normalize_template_spec(raw_spec)
    active_protocol = _active_protocol_summary(baseline)

    name = str(dossier.get("name") or "").strip()
    content, draft = _combat_fields(direction)
    merged_role = {**direction, "name": name, "formal_markdown": content}

    # 自由文本人设由 Agent 按上下文语义核对，程序不再使用 9 项同义词表扫缺失或亮黄灯
    persona = {
        "disabled": True,
        "mode": "agent_only",
        "done": 0,
        "total": 0,
        "missing": [],
        "missingCount": 0,
        "items": [],
        "note": "自由文本人设由创作助手结合上下文语义核对，程序不做同义词缺失扫描。",
    }

    panel, _, _, cards, _, _ = _revision_inputs(content, baseline, merged_role, draft)
    has_panel = bool(
        panel.get("attributes")
        or any((panel.get("resources") or {}).values())
        or (isinstance(draft, dict) and (draft.get("attributes") or draft.get("resources")))
    )
    has_skills = bool(
        any(kind == "skill" for kind, _, _ in cards)
        or (isinstance(draft, dict) and draft.get("skills"))
    )
    has_holdings_or_asc = bool(
        any(kind != "skill" for kind, _, _ in cards)
        or (isinstance(draft, dict) and any(draft.get(k) for k in ("equipment", "items", "assets", "ascensions")))
    )

    red_count = 0
    yellow_count = 0
    live_protocol_findings: list[dict[str, Any]] = []
    combat_checked = bool(has_combat_content(content, draft) or has_panel or has_skills or has_holdings_or_asc)
    if combat_checked:
        compliance = check_dossier_revision(merged_role, lambda: baseline, force=False)
        if isinstance(compliance, dict):
            live_protocol_findings, red_count, yellow_count = _extract_protocol_findings(compliance, cards)

    if not combat_checked:
        protocol_item = {
            "label": "生效协议核查",
            "done": False,
            "tone": "muted",
            "detail": "写入战斗构筑后将按当前生效协议自动核查",
        }
    elif red_count > 0:
        protocol_item = {
            "label": "生效协议核查",
            "done": False,
            "tone": "red",
            "detail": f"发现 {red_count} 项越界红灯" + (f"、{yellow_count} 项提醒" if yellow_count else ""),
        }
    elif yellow_count > 0:
        protocol_item = {
            "label": "生效协议核查",
            "done": True,
            "tone": "yellow",
            "detail": f"无越界红灯，有 {yellow_count} 项参考提醒",
        }
    else:
        protocol_item = {
            "label": "生效协议核查",
            "done": True,
            "tone": "green",
            "detail": "符合当前生效战斗协议",
        }

    combat_items = [
        {
            "label": "五维与资源面板",
            "done": has_panel,
            "tone": "green" if has_panel else "muted",
            "detail": "已填写基础五维或资源上限" if has_panel else "待补五维与资源面板",
        },
        {
            "label": "技能与持有构筑",
            "done": has_skills,
            "tone": "green" if has_skills else ("yellow" if has_holdings_or_asc else "muted"),
            "detail": (
                "已写入技能构筑"
                if has_skills
                else ("已写持有/登神，待补技能表" if has_holdings_or_asc else "待补主动/被动技能与持有")
            ),
        },
        protocol_item,
    ]

    combat = {
        "ready": bool(has_panel and has_skills and red_count == 0),
        "hasPanel": has_panel,
        "hasSkills": has_skills,
        "redCount": red_count,
        "yellowCount": yellow_count,
        "items": combat_items,
        "highlights": [
            {
                "level": item["level"],
                "cardName": item["cardName"],
                "section": item["section"],
                "ruleId": item["ruleId"],
                "title": item["title"],
                "reason": item["reason"],
            }
            for item in live_protocol_findings
        ],
    }

    latest_pf = preflight
    if latest_pf is None:
        latest_pf = direction.get("latest_preflight")
    if latest_pf is None:
        versions = direction.get("versions") or []
        if versions and isinstance(versions[-1], dict):
            latest_pf = versions[-1].get("preflight")

    preflight_summary = _normalize_preflight_summary(
        latest_pf,
        fallback_checked_at=str(direction.get("updated_at") or dossier.get("updated_at") or ""),
        fallback_red=red_count,
        fallback_yellow=yellow_count,
        live_protocol_findings=live_protocol_findings,
    )

    return {
        "template": template,
        "activeProtocol": active_protocol,
        "persona": persona,
        "combat": combat,
        "preflight": preflight_summary,
    }
