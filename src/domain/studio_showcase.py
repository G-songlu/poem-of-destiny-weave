"""Chat display snapshots shared by the MCP process and the local HTTP reader."""

import json
import re
from collections import Counter
from copy import deepcopy
from itertools import combinations
from pathlib import Path

from src.core.readonly_assets import read_bytes
from src.domain.asset_index import showcase_files
from src.domain.character.build_diff import build_diff, with_comparisons
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock, load_dossier, save_dossier
from src.domain.dossier.dossier_workflow import view_url
from src.core.safety import ProtectedEntryLockedError, is_protected_oc, PROJECT_ROOT, assert_writable_path, filesystem_path, sha256_bytes


CACHE = PROJECT_ROOT / "data" / "cache" / "showcase"
KINDS = {"buildBoard": "build", "battleReport": "report", "actionInfo": "report"}
SHOWCASE_BADGE_ICONS = ("history", "skill", "compare", "panel", "battle", "book", "branch", "spark")
ASCENSION_KINDS = {"要素", "权能", "法则", "神位", "神国", "element", "power", "law", "divinity", "domain", "kingdom"}
BUILD_GROUPS = {"skills": "skill", "laws": "law", "ascensions": "", "equipment": "equipment", "items": "item", "assets": "asset"}
OPEN_CARD_DETAILS = {
    "costText", "cost", "消耗", "tags", "tagsList", "标签", "slot", "位置", "部位", "穿戴部位",
    "description", "描述", "desc", "text", "active", "passive", "activeVal", "passiveVal", "settlement", "结算",
}
OPEN_CARD_NUMBERS = {"power", "威力", "attack", "攻击", "defense", "防御", "quantity", "数量"}
OPEN_CARD_FIELDS = OPEN_CARD_DETAILS | OPEN_CARD_NUMBERS | {
    "name", "名称", "type", "类型", "kind", "quality", "品质", "powerQuality", "powerInTags", "control", "purpose",
    "costs", "effects", "effectsList", "效果", "activeName", "passiveName", "nestedEffects", "sourceRef", "compliance",
    "origin", "source", "来源", "exceptionReason", "承载依据", "附加依据", "越阶说明",
    "damageType", "damageTypes", "伤害类型", "range", "范围", "actionType", "target", "targetType", "目标类型", "replaces",
    "function", "核心功能", "form", "forms", "形态", "限定形态", "location", "children", "内部资产", "space", "总空间",
    "inscription",
}


def validate_showcase_badge(value) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or value.keys() - {"label", "icon"} or not isinstance(value.get("label"), str):
        raise ValueError("用途徽章需要填写文案与图标。")
    label = value["label"].strip()
    if not label:
        return None
    if len(label) > 20 or value.get("icon") not in SHOWCASE_BADGE_ICONS:
        raise ValueError("用途徽章需要 1 至 20 个字符与已登记的图标。")
    return {"label": label, "icon": value["icon"]}


def showcase_badge(page: dict) -> dict | None:
    if "badge" in page:
        return page["badge"]
    value = page.get("value")
    if page["kind"] == "build":
        plans = value.get("plans") or []
        if len(plans) > 1:
            return {"label": "多版演进", "icon": "history"}
        if len(plans) == 1 and len(plans[0].get("skills") or []) == 1 and not any(
            row.get(field) for row in (value, plans[0]) for field in (
                "attributes", "resources", "panel", "statuses", "battleStyle", "ascensions", "laws", "equipment", "items", "assets"
            )
        ):
            return {"label": "局部技能", "icon": "skill"}
        return {"label": "单版构筑", "icon": "panel"}
    report = value.get("report", value) if isinstance(value, dict) else {}
    if "badge" in report:
        return validate_showcase_badge(report["badge"])
    if len((report.get("simulation") or {}).get("strategies") or []) > 1:
        return {"label": "多策略对照", "icon": "compare"}
    return {"label": "战报回放", "icon": "battle"}


def _concrete(value) -> bool:
    if isinstance(value, str):
        return value.strip() not in {"", "—"}
    if isinstance(value, dict):
        return any(_concrete(item) for item in value.values())
    if isinstance(value, list):
        return any(_concrete(item) for item in value)
    return type(value) in (int, float)


from html import unescape as _html_unescape

_NOTE_HIGHLIGHT_MARKUP = re.compile(r"<\s*(?:/?\s*[a-z]|[!?])|(?:java|vb)script\s*:", re.I)


def _validate_notes(source: dict, field: str) -> None:
    def text(value) -> bool:
        return isinstance(value, str) and bool(value.strip())

    def validate_highlights(items) -> None:
        if not isinstance(items, list) or len(items) > 6:
            raise ValueError(f"{field} 的 highlights 需要 0 至 6 条纯文本。")
        for item in items:
            if not text(item) or len(item.strip()) > 48 or _NOTE_HIGHLIGHT_MARKUP.search(_html_unescape(item)):
                raise ValueError(f"{field} 的 highlights 每条需要 1 至 48 字纯文本。")

    if field not in source:
        return
    rows = source[field]
    if not isinstance(rows, list):
        raise ValueError(f"{field} 需要使用文字或 {{topic, summary, highlights?}} 对象组成的列表。")
    for row in rows:
        if text(row):
            continue
        if isinstance(row, dict) and {"topic", "summary"} <= row.keys() <= {"topic", "summary", "highlights"} and text(row.get("topic")) and text(row.get("summary")):
            if "highlights" in row:
                validate_highlights(row["highlights"])
            continue
        raise ValueError(f"{field} 需要使用文字或 {{topic, summary, highlights?}} 对象组成的列表。")


def _validate_open_plan(plan: dict) -> None:
    from src.domain.character.build_fields import normalize_named
    from src.protocol.combat_guardrail import (
        _ASCENSION_ALIASES, _ATTR_ALIASES, _PANEL_ATTRS, _PANEL_RESOURCES, _attribute_values, _effects,
        _number, _panel_data, _resource_amounts, _resource_display,
    )

    context = [plan.get(key) for key in ("purpose", "benefit", "tradeoff")]
    if not any(isinstance(value, str) and _concrete(value) for value in context):
        raise ValueError("共创的每项方案至少需要写明用途、核心收益或代价。")

    panel_keys = {"attributes": set(_PANEL_ATTRS) | set(_PANEL_ATTRS.values()) | set(_ATTR_ALIASES.values()),
                  "resources": set(_PANEL_RESOURCES) | set(_PANEL_RESOURCES.values())}
    for group, allowed in panel_keys.items():
        fields = plan.get(group, {})
        if fields.keys() - allowed:
            raise ValueError("共创面板只能提交协议中的五维属性与 HP / MP / SP。自定义机制可写入对应卡片的效果。")
    panel = _panel_data(plan)
    attributes, _ = _attribute_values(panel)
    if len(attributes) != len(plan.get("attributes", {})):
        raise ValueError("共创的五维属性需要实际数值或完整的面板算式。")
    resources = [_resource_display(value) for value in panel["resources"].values() if value is not None]
    if len(resources) != len(plan.get("resources", {})) or any(value is None for value in resources):
        raise ValueError("共创的 HP / MP / SP 需要实际资源数值。")

    for group, kind in BUILD_GROUPS.items():
        for card in plan.get(group, []):
            card_kind = kind or next((_ASCENSION_ALIASES[field.strip()] for field in (card.get("kind"), card.get("type"))
                                      if isinstance(field, str) and field.strip() in _ASCENSION_ALIASES), None)
            if card_kind is None:
                raise ValueError("共创登神能力需使用协议现行类别。")
            normalized = normalize_named(dict(card), card_kind)
            effects = _effects(normalized)
            if unsupported := card.keys() - OPEN_CARD_FIELDS - effects.keys():
                raise ValueError(f"共创卡「{card['name']}」包含未知的结构字段 {', '.join(sorted(unsupported))}。"
                                 "自定义机制可写入效果。")
            details = (value for key, value in card.items() if key in OPEN_CARD_DETAILS)
            numeric = any(_number(card[key]) is not None for key in OPEN_CARD_NUMBERS & card.keys())
            if not _concrete(card["name"]) or not (numeric or _resource_amounts(normalized)
                                                   or any(map(_concrete, (*effects.values(), *details)))):
                raise ValueError("共创的每张实体卡需要名称和具体数值、标签、消耗或效果。自定义机制可写入效果。")
    if not (attributes or resources or any(plan.get(group) for group in BUILD_GROUPS)):
        raise ValueError("共创的每项方案需要实际的面板、技能、持有或登神改动。")


def _checked_build(page: dict, baseline_loader, dossier: dict | None = None) -> dict:
    from src.protocol.auditor import _load_baseline
    from src.protocol.combat_guardrail import check_board

    board = deepcopy(page["value"])
    baseline = (baseline_loader or _load_baseline)()
    summary = check_board(board, baseline, dossier)
    if board.get("coCreate") is True and summary["red_cards"]:
        violations = [f"「{card['plan']}」的「{card['name']}」{card['findings'][0]['reason']}"
                      for card in summary["red_cards"]]
        extra = f" 另有 {len(violations) - 3} 项。" if len(violations) > 3 else ""
        raise ValueError("共创方案协议预检未通过。" + " ".join(violations[:3]) + extra)
    result = {**page, "value": board, "compliance": summary}
    if "example" in page:
        example = deepcopy(page["example"])
        check_board({"lifeTier": board["lifeTier"], "plans": [example]}, baseline)
        result["example"] = example
    return result


def demo(kind: str, *, baseline_loader=None) -> dict:
    if kind == "report":
        from src.simulation.battle_simulation_demo import demo_report

        report = demo_report()
        return {"kind": "report", "title": report["title"], "value": report}
    if kind != "build":
        raise ValueError("请选择构筑或战报。")
    from src.protocol.auditor import _load_baseline

    baseline = (baseline_loader or _load_baseline)()
    return with_comparisons(_checked_build(_build_demo(baseline), lambda: baseline))


def _is_official_only_protocol(baseline: dict | None) -> bool:
    if not isinstance(baseline, dict):
        return False
    active = baseline.get("active_protocol") or {}
    if active.get("mode") == "official":
        return True
    sources = baseline.get("sources") or {}
    if sources.get("candlc_path") or active.get("candlc"):
        return False
    return bool(baseline.get("official_combat_active"))


def _build_demo(baseline: dict | None = None) -> dict:
    official_only = _is_official_only_protocol(baseline)
    law_percent = 30 if official_only else 50
    if isinstance(baseline, dict):
        law_cost_meta = ((baseline.get("ascension_tiers") or {}).get("法则") or {}).get("active_cost") or {}
        res_pct = law_cost_meta.get("resource_percent") or {}
        if isinstance(res_pct.get("MP"), (int, float)) and res_pct["MP"] > 0:
            law_percent = int(res_pct["MP"])

    longbow = {
        "name": "穿林一矢", "type": "主动", "quality": "神话", "power": 6400,
        "costText": "[攻击: 10800 SP]",
        "tags": ["敏捷", "单体", "伤害", "战技", "物理"] if official_only else ["敏捷", "单体", "有效距离: 远程(8)", "伤害", "战技", "物理"],
        "effects": [{"name": "截击", "text": "对一名敌人射箭，命中后造成物理伤害。"}],
    }
    watch = {
        "name": "踏叶听风", "type": "被动", "quality": "神话", "tags": ["敏捷", "自身", "增益"],
        "effects": [{"name": "守望", "text": "若上一回合结束时未移动，本回合首次远程射击的命中检定 +8。"}],
    }
    law = {
        "name": "林径折返", "kind": "法则",
        "costText": f"消耗{law_percent}%最大MP与SP，消耗[攻击]与[动作]，每场战斗限用1次",
        "effects": [
            {"name": "被动·记路", "text": "每回合结束时记下自己的站位，替换先前记录。"},
            {"name": "主动·归径", "text": (
                "若上一次记录的站位未被占据，可立刻瞬移折返至该处，并解除常规地形阻滞。"
                if official_only else
                "[位移: 6] 上一次记录的站位若无人占据且与自己相距不超过 6 格，可瞬移至该处。"
            )},
        ],
    }
    board = {"title": "构筑样板 · 第六层级巡林弓手（守隘）", "lifeTier": 6, "coCreate": True, "plans": [
        {"name": "林缘截击", "purpose": "依靠远程射击压制先头敌人，夹击时回到前一处掩体。",
         "benefit": "在远程先手压制，保留一项撤回旧站位的手段。",
         "tradeoff": "主攻依赖 SP，法则主动每场只可使用一次。",
         "skills": [
             longbow,
             {"name": "裂羽贯云", "type": "主动", "quality": "神话", "power": 6200,
              "costText": "[攻击: 12400 SP]",
              "tags": ["敏捷", "单体", "伤害", "战技", "物理"] if official_only else ["敏捷", "单体", "有效距离: 远程(10)", "伤害", "战技", "物理"],
              "effects": [{"name": "破甲", "text": "命中后造成物理伤害，本次伤害结算获得 16% 物理穿透。"}]},
             watch,
             {"name": "沿脊转位", "type": "被动", "quality": "神话",
              "tags": ["敏捷", "自身", "功能"] if official_only else ["敏捷", "自身", "功能", "位移"],
              "effects": [{"name": "换位", "text": (
                  "若射击未命中，本回合下一次主动移动时可借地形顺势转位抢占掩体。"
                  if official_only else
                  "[位移: 1] 若射击未命中，本回合下一次主动移动时可沿该方向多移动 1 格。"
              )}]},
         ], "ascensions": [law]},
        {"name": "窄道迟滞", "purpose": "在隘口缠住追兵，以护阵争取同伴撤离的时间。",
         "benefit": "减慢追兵的下一次移动，以护阵保护撤离中的同伴。",
         "tradeoff": "牵制射程缩至中程，护阵另占一次动作并支付 MP。",
         "skills": [
             {"name": "绊枝箭", "type": "主动", "quality": "神话", "power": 5250,
              "costText": "[攻击: 10800 SP]",
              "tags": ["敏捷", "单体", "伤害", "减益", "战技", "物理"] if official_only else ["敏捷", "单体", "有效距离: 中程(5)", "伤害", "减益", "战技", "物理"],
              "effects": [{"name": "缠足", "text": (
                  "命中后造成物理伤害。令目标进行一次敏捷DC检定(敏捷+d20≥DC[28])，"
                  "失败则获得[缠足]（闪避检定 -4、行动受阻），持续 3 回合。"
                  if official_only else
                  "命中后造成物理伤害。令目标进行一次敏捷属性检定，"
                  "初始DC=24+10+1×施加者敏捷，失败则获得[缠足]，移动距离每次减少 1 格（最低为 0），持续 4 回合。"
              )}]},
             {"name": "枝幕护阵", "type": "主动", "quality": "神话",
              "costText": "[动作: 7200 MP]",
              "tags": ["精神", "单体", "增益", "防护", "法术"] if official_only else ["精神", "单体", "有效距离: 中程(4)", "增益", "防护", "法术"],
              "effects": [{"name": "枝幕", "text": "给一名友方覆上枝幕，护盾吸收最多 6400 点物理伤害，持续 4 回合或至耗尽。"}]},
             watch,
             {"name": "收拢队形", "type": "被动", "quality": "神话",
              "tags": ["单体", "功能"] if official_only else ["单体", "功能", "位移"],
              "effects": [{"name": "掩护", "text": (
                  "每回合首次有友方从施加者身侧撤离时，为其提供掩护，令其本次撤离逃跑检定 +4。"
                  if official_only else
                  "[位移: 1] 每回合首次有友方从施加者所在位置主动撤离时，"
                  "该友方本次移动可沿撤离方向多移动 1 格。"
              )}]},
         ], "ascensions": [law]},
    ]}
    example_skill = {**longbow, "quality": "稀有", "power": 460, "costText": "[攻击: 480 SP]"}
    example = {"name": "协议灯号图例", "skills": [
        example_skill,
        {**example_skill, "power": 560},
        {**example_skill, "power": 760, "costText": "[攻击: 1200 SP]"},
    ]}
    return {"kind": "build", "title": board["title"], "value": board, "example": example}


def _strip_none_notes(rows):
    if not isinstance(rows, list):
        return rows
    cleaned = []
    for row in rows:
        if isinstance(row, dict):
            cleaned.append({k: v for k, v in row.items() if not (k == "highlights" and v is None)})
        else:
            cleaned.append(row)
    return cleaned


def _clean_build_board(board: dict) -> dict:
    # Strip JSON null-padded optional fields emitted by strict tool-calling hosts
    # while keeping explicit `"badge": None` (which hides the default badge).
    cleaned = {k: v for k, v in board.items() if v is not None or k == "badge"}
    if "evolutionSummary" in cleaned:
        cleaned["evolutionSummary"] = _strip_none_notes(cleaned["evolutionSummary"])
    plans = cleaned.get("plans")
    if isinstance(plans, list):
        new_plans = []
        for plan in plans:
            if not isinstance(plan, dict):
                new_plans.append(plan)
                continue
            item = {k: v for k, v in plan.items() if v is not None}
            if "reviewNotes" in item:
                item["reviewNotes"] = _strip_none_notes(item["reviewNotes"])
            for group in BUILD_GROUPS:
                rows = item.get(group)
                if isinstance(rows, list):
                    item[group] = [
                        {rk: rv for rk, rv in row.items() if rv is not None} if isinstance(row, dict) else row
                        for row in rows
                    ]
            new_plans.append(item)
        cleaned["plans"] = new_plans
    return cleaned


def presentation_data(args: dict) -> dict:
    keys = {k for k in (args.keys() & KINDS.keys()) if args[k] is not None}
    if len(keys) != 1 or any(args.get(k) is not None for k in ("proposalId", "refId")):
        raise ValueError("一次打开一份构筑、战报或来源。")
    key = next(iter(keys))
    value = args[key]
    if key == "buildBoard":
        if isinstance(value, dict):
            value = _clean_build_board(value)
        plans = value.get("plans") if isinstance(value, dict) else None
        if not isinstance(plans, list) or not 1 <= len(plans) <= 12:
            raise ValueError("构筑需要 1 至 12 个方案。")
        _validate_notes(value, "evolutionSummary")
        choice = "choice" in value
        if choice and (value["choice"] is not True or len(plans) != 3):
            raise ValueError("构筑三选一需要 choice 为 true，并提供恰好三项方案。")
        open_build = "coCreate" in value
        if open_build and value.get("coCreate") is True and len(plans) == 1:
            value.pop("coCreate", None)
            open_build = False
        if open_build and (value["coCreate"] is not True or not 2 <= len(plans) <= 6):
            raise ValueError("开放共创需要 coCreate 为 true，并提供 2 至 6 项方案。")
        for plan in plans:
            if not isinstance(plan, dict) or not isinstance(plan.get("name"), str) or not plan["name"].strip():
                raise ValueError("每个方案需要名称。")
            _validate_notes(plan, "reviewNotes")
            if choice and not all(isinstance(plan.get(field), str) and plan[field].strip()
                                  for field in ("benefit", "tradeoff")):
                raise ValueError("三选一的每项方案都需要写明收益和代价。")
            for group in BUILD_GROUPS:
                rows = plan.get(group, [])
                if not isinstance(rows, list) or not all(isinstance(row, dict) and isinstance(row.get("name"), str) for row in rows):
                    raise ValueError("技能、持有和登神能力需要使用带名称的列表。")
                if group == "skills" and any("replaces" in row and (
                    not isinstance(row["replaces"], str) or not 1 <= len(row["replaces"].strip()) <= 120
                ) for row in rows):
                    raise ValueError("技能的原名需要 1 至 120 个字符。")
            for group in ("attributes", "resources"):
                if group in plan and not isinstance(plan[group], dict):
                    raise ValueError("五维属性和资源需要按名称提供数值。")
            if "statuses" in plan and (not isinstance(plan["statuses"], list) or not all(
                    isinstance(item, str) or (isinstance(item, dict) and isinstance(item.get("name"), str))
                    for item in plan["statuses"])):
                raise ValueError("角色状态需要使用带名称的列表。")
            for card in plan.get("ascensions", []):
                declared = (card.get("kind"), card.get("type"))
                valid_kind = any(isinstance(kind, str) and kind.strip() in ASCENSION_KINDS for kind in declared)
                if card["name"].strip() in {"", "—"} or not valid_kind:
                    raise ValueError("登神能力需要名称，并注明要素、权能、法则、神位或神国。")
            if open_build:
                _validate_open_plan(plan)
            elif not any(plan.get(k) for k in (*BUILD_GROUPS, "attributes", "resources", "statuses", "battleStyle")):
                raise ValueError("每个方案至少需要一项面板、持有、技能或登神内容。")
        if choice or open_build:
            mode = "开放共创" if open_build else "三选一"
            if len({plan["name"].strip().casefold() for plan in plans}) != len(plans):
                raise ValueError(f"{mode}的方案需要不同的名称。")
            for first, second in combinations(plans, 2):
                if open_build:
                    first, second = ({key: plan[key] for key in ("name", *BUILD_GROUPS, "attributes", "resources")
                                      if key in plan} for plan in (first, second))
                counts = build_diff(first, second)["summary"]
                if not any(counts[status] for status in ("added", "removed", "changed")):
                    raise ValueError(f"{mode}的任意两项方案都需要有实际差异。")
        title = value.get("title") or "战斗构筑"
    elif key == "actionInfo":
        if not isinstance(value, str) or not re.search(r"<action_info>.+?</action_info>", value, re.S | re.I):
            raise ValueError("请提供完整的 <action_info> 战报。")
        title = "战斗战报"
    else:
        from src.simulation.battle_report import validate_presentation_report

        report = validate_presentation_report(value)
        title = report.get("title") or "战斗战报"
    if not isinstance(title, str):
        raise ValueError("标题需要使用文字。")
    page = {"kind": KINDS[key], "title": title, "value": value}
    if isinstance(value, dict) and ("badge" in value or key == "battleReport" and "badge" in report):
        page["badge"] = validate_showcase_badge(value["badge"] if "badge" in value else report["badge"])
    return page


def _parse_from_ref(raw_ref) -> tuple[str, dict]:
    if isinstance(raw_ref, dict):
        did = raw_ref.get("dossierId") if raw_ref.get("dossierId") is not None else raw_ref.get("dossier_id")
        src = (
            raw_ref.get("sourceRef") if raw_ref.get("sourceRef") is not None else (
                raw_ref.get("source_ref") if raw_ref.get("source_ref") is not None else (
                    raw_ref.get("refId") if raw_ref.get("refId") is not None else raw_ref.get("ref_id")
                )
            )
        )
        if did is not None and str(did).strip():
            branch = raw_ref.get("branchId") if raw_ref.get("branchId") is not None else raw_ref.get("branch_id")
            version = raw_ref.get("versionId") if raw_ref.get("versionId") is not None else raw_ref.get("version_id")
            return "dossier", {
                "dossierId": str(did).strip(),
                "branchId": str(branch or "main").strip() or "main",
                "versionId": str(version).strip() if isinstance(version, str) and version.strip() else None,
            }
        if src is not None and str(src).strip():
            ref_text = str(src).strip()
            if ref_text.startswith("tavern:"):
                ref_text = ref_text[len("tavern:"):]
            return "source", {"sourceRef": ref_text}
        raise ValueError(
            "fromRef 对象须提供 dossierId（可选 branchId / versionId）或 sourceRef。"
        )
    if isinstance(raw_ref, str):
        text = raw_ref.strip()
        if not text:
            raise ValueError("fromRef 不能为空。")
        if text.startswith("dossier:"):
            parts = text.split(":")
            if len(parts) < 2 or not parts[1].strip():
                raise ValueError("fromRef 档案格式无效，应为 dossier:<dossierId>[:<branchId>]。")
            did = parts[1].strip()
            branch = parts[2].strip() if len(parts) >= 3 and parts[2].strip() else "main"
            version = parts[3].strip() if len(parts) >= 4 and parts[3].strip() else None
            return "dossier", {"dossierId": did, "branchId": branch, "versionId": version}
        if text.startswith("dos_"):
            return "dossier", {"dossierId": text, "branchId": "main", "versionId": None}
        if text.startswith("tavern:"):
            text = text[len("tavern:"):]
        return "source", {"sourceRef": text}
    raise ValueError(
        "fromRef 需为来源引用字符串（如 dossier:<id>:main 或 primary_dlc:uid:<n>）"
        "或包含 dossierId / sourceRef 的对象。"
    )


def _sanitize_hydrated_card(card: dict) -> dict:
    cleaned = {}
    for key, value in card.items():
        if key == "compliance" or value is None:
            continue
        if key in OPEN_CARD_FIELDS:
            cleaned[key] = deepcopy(value)
    return cleaned


def _load_from_ref_plan(ref_kind: str, ref_info: dict, *, service, baseline_loader) -> tuple[dict, int | None]:
    from src.protocol.auditor import _load_baseline
    from src.protocol.combat_guardrail import revision_board

    baseline = (baseline_loader or (service.dossiers.protocol_baseline if hasattr(service, "dossiers") else _load_baseline))()
    content = ""
    draft: dict = {}
    role_meta: dict = {}
    title = ""

    if ref_kind == "dossier":
        did = ref_info["dossierId"]
        branch_id = ref_info["branchId"]
        version_id = ref_info.get("versionId")
        try:
            dossier_obj, direction = service.dossiers.load_direction({"dossierId": did, "branchId": branch_id})
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"fromRef 未找到本地角色档案「{did}」（分支 {branch_id}）。") from exc
        if version_id:
            try:
                source_obj = service.dossiers.version(did, version_id, branch_id)
            except FileNotFoundError as exc:
                raise FileNotFoundError(f"fromRef 未找到档案「{did}」的历史版本「{version_id}」。") from exc
        else:
            source_obj = direction
        title = str(dossier_obj.get("name") or did).strip()
        content = str(source_obj.get("formal_markdown") or "")
        draft = source_obj.get("structured_draft") if isinstance(source_obj.get("structured_draft"), dict) else {}
        role_meta = {**source_obj, "name": title}
        if role_meta.get("life_tier") is None and dossier_obj.get("life_tier") is not None:
            role_meta["life_tier"] = dossier_obj["life_tier"]
    else:
        from src.core.scanner import extract_character_name
        from src.domain.knowledge_base import worldbook_entry

        source_ref = ref_info["sourceRef"]
        source_paths = (
            {"primary_dlc": service.source_dlc_path}
            if getattr(service, "source_dlc_path", None) and source_ref.startswith("primary_dlc:uid:")
            else None
        )
        entry = None
        try:
            _, _, _, entry = worldbook_entry(source_ref, source_paths=source_paths)
        except (FileNotFoundError, ValueError, OSError) as exc:
            if hasattr(service, "source_page"):
                try:
                    page = service.source_page({"refId": source_ref})
                    entry = {"comment": page.get("title") or source_ref, "content": page.get("content") or ""}
                except Exception:
                    entry = None
            if entry is None:
                raise FileNotFoundError(f"fromRef 未找到来源条目「{source_ref}」，请核对 sourceRef 或先检索来源目录。") from exc
        content = str(entry.get("content") or "")
        raw_title = str(entry.get("comment") or entry.get("name") or source_ref).strip()
        title = (extract_character_name(raw_title, {}, content) or raw_title or source_ref).strip()
        role_meta = {"name": title}

    base_board, _ = revision_board(title, title, content, baseline, role_meta, draft)
    base_tier = base_board.get("lifeTier") or role_meta.get("life_tier")
    if base_board.get("plans"):
        base_plan = deepcopy(base_board["plans"][0])
    else:
        base_plan = {"name": title}
    for transient in ("coverage", "attributeDetails", "compliance"):
        base_plan.pop(transient, None)
    for group in BUILD_GROUPS:
        if isinstance(base_plan.get(group), list):
            base_plan[group] = [
                _sanitize_hydrated_card(card) for card in base_plan[group] if isinstance(card, dict)
            ]
    if base_tier is not None and "lifeTier" not in base_plan:
        base_plan["lifeTier"] = base_tier
    return base_plan, base_tier


def _merge_card_group(base_list: list, overlay_list: list, *, fallback_list: list | None = None) -> list:
    merged = deepcopy(base_list)
    for raw_item in overlay_list:
        if not isinstance(raw_item, dict):
            merged.append(deepcopy(raw_item))
            continue
        item_name = str(raw_item.get("name") or "").strip()
        is_remove = raw_item.get("remove") is True or raw_item.get("removed") is True
        clean_item = {k: deepcopy(v) for k, v in raw_item.items() if k not in {"remove", "removed"} and v is not None}

        if is_remove:
            if item_name:
                merged = [c for c in merged if not (isinstance(c, dict) and str(c.get("name") or "").strip() == item_name)]
                if fallback_list is not None:
                    fallback_list[:] = [
                        c for c in fallback_list
                        if not (isinstance(c, dict) and str(c.get("name") or "").strip() == item_name)
                    ]
            continue

        match_idx = next(
            (i for i, c in enumerate(merged) if isinstance(c, dict) and str(c.get("name") or "").strip() == item_name and item_name),
            None,
        )
        if match_idx is not None:
            merged[match_idx] = {**merged[match_idx], **clean_item}
            continue

        if fallback_list is not None and item_name:
            fb_idx = next(
                (i for i, c in enumerate(fallback_list) if isinstance(c, dict) and str(c.get("name") or "").strip() == item_name),
                None,
            )
            if fb_idx is not None:
                fallback_list[fb_idx] = {**fallback_list[fb_idx], **clean_item}
                continue

        replaces = str(clean_item.get("replaces") or "").strip()
        if replaces:
            merged = [c for c in merged if not (isinstance(c, dict) and str(c.get("name") or "").strip() == replaces)]
        merged.append(clean_item)
    return merged


def _merge_hydrated_plan(base_plan: dict, overlay: dict) -> dict:
    merged = deepcopy(base_plan)
    for key, val in overlay.items():
        if key in {"fromRef", "from_ref"} or val is None:
            continue
        if key in {"attributes", "resources"} and isinstance(val, dict):
            existing = merged.get(key) if isinstance(merged.get(key), dict) else {}
            merged[key] = {**existing, **deepcopy(val)}
        elif key in BUILD_GROUPS and isinstance(val, list):
            existing = merged.get(key) if isinstance(merged.get(key), list) else []
            fallback = merged.get("ascensions") if key == "laws" and isinstance(merged.get("ascensions"), list) else None
            updated = _merge_card_group(existing, val, fallback_list=fallback)
            if updated or key in merged:
                merged[key] = updated
        elif key == "name":
            if isinstance(val, str) and val.strip():
                merged["name"] = val
        else:
            merged[key] = deepcopy(val)
    # 清理合并后产生的空列表（避免无意义的空 laws/equipment 字段干扰 diff）
    for group in BUILD_GROUPS:
        if group in merged and merged[group] == [] and group not in overlay:
            merged.pop(group, None)
    return merged


def _hydrate_build_board(args: dict, *, baseline_loader, service) -> dict:
    board = args.get("buildBoard")
    if not isinstance(board, dict):
        return args
    plans = board.get("plans")
    if not isinstance(plans, list):
        return args

    has_any_from_ref = any(
        isinstance(plan, dict) and (plan.get("fromRef") is not None or plan.get("from_ref") is not None)
        for plan in plans
    )
    if not has_any_from_ref:
        return args
    if service is None:
        raise ValueError("buildBoard.plans[].fromRef 水合基准构筑需要服务端上下文（service 未传入）。")

    hydrated_board = deepcopy(board)
    hydrated_plans = []
    inferred_tier = hydrated_board.get("lifeTier")
    for plan in hydrated_board["plans"]:
        if not isinstance(plan, dict):
            hydrated_plans.append(plan)
            continue
        has_camel = plan.get("fromRef") is not None
        has_snake = plan.get("from_ref") is not None
        if has_camel and has_snake and plan["fromRef"] != plan["from_ref"]:
            raise ValueError("方案中的 fromRef 与 from_ref 取值不一致。")
        raw_ref = plan.get("fromRef") if has_camel else plan.get("from_ref")
        if raw_ref is None:
            hydrated_plans.append(plan)
            continue
        ref_kind, ref_info = _parse_from_ref(raw_ref)
        base_plan, base_tier = _load_from_ref_plan(ref_kind, ref_info, service=service, baseline_loader=baseline_loader)
        if inferred_tier is None and base_tier is not None:
            inferred_tier = base_tier
        hydrated_plans.append(_merge_hydrated_plan(base_plan, plan))

    hydrated_board["plans"] = hydrated_plans
    if hydrated_board.get("lifeTier") is None and inferred_tier is not None:
        hydrated_board["lifeTier"] = inferred_tier
    return {**args, "buildBoard": hydrated_board}


def present(args: dict, *, port: int, cache: Path | None = None, baseline_loader=None, dossier: dict | None = None,
            service=None) -> dict:
    if baseline_loader is None and service is not None and hasattr(service, "dossiers"):
        baseline_loader = service.dossiers.protocol_baseline
    args = _hydrate_build_board(args, baseline_loader=baseline_loader, service=service)
    page = presentation_data(args)
    raw = _snapshot_bytes(page)
    if len(raw) > 160_000:
        raise ValueError("本页内容过长，请按构筑或回合分别展示。")
    if page["kind"] == "build":
        page = _checked_build(page, baseline_loader, dossier)
        raw = _snapshot_bytes(page)
    digest, page = _publish_snapshot(cache or CACHE, page, raw)
    url = view_url(port=port, view=page["kind"], sheet=digest)
    label = "查看战报"
    if page["kind"] == "build":
        page = with_comparisons(page)
        label = "查看构筑方案"
    return {**page, "badge": showcase_badge(page), "viewURL": url, "linkLabel": label,
            "markdownLink": f"[{label}]({url})", "body": page["title"]}


def present_tactics(report: dict, *, port: int, cache: Path) -> dict:
    """Validate and atomically publish a generated replay to the report cabinet."""
    page = presentation_data({"battleReport": report})
    raw = _snapshot_bytes(page)
    if len(raw) > 2_000_000:
        raise ValueError("演练战报超过单页上限，请减少代表战局规模。")
    key, _ = _publish_snapshot(cache, page, raw)
    return {"reportKey": key, "viewURL": view_url(port=port, view="report", sheet=key)}


def _snapshot_bytes(page: dict) -> bytes:
    return json.dumps(page, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _publish_snapshot(cache: Path, page: dict, raw: bytes) -> tuple[str, dict]:
    key = sha256_bytes(raw)
    with _dossier_write_lock(cache):
        path = cache / (key + ".json")
        if path.is_symlink():
            raise ValueError("展板地址无效。")
        target = filesystem_path(assert_writable_path(path))
        if target.exists():
            page = _verified_snapshot(target, key)
            if page["kind"] == "report":
                target.touch()
        else:
            _atomic_write(target, raw)
    return key, page


def _verified_snapshot(path: Path, key: str) -> dict:
    if path.is_symlink():
        raise ValueError("展板地址无效。")
    raw = read_bytes(path)
    page = json.loads(raw)
    if isinstance(page, dict) and sha256_bytes(raw) == key:
        return page
    # Restore the published title and badge before hashing every authenticated field.
    origin = page.get("originalTitles") if isinstance(page, dict) else None
    if isinstance(origin, dict) and set(origin) <= {"title", "valueTitle", "badge", "badgeEdited"} and isinstance(origin.get("title"), str):
        original = {k: v for k, v in page.items() if k != "originalTitles"}
        title = original.get("title")
        original["title"] = origin["title"]
        if "badgeEdited" in origin:
            if origin["badgeEdited"] is not True or "badge" not in page or validate_showcase_badge(page["badge"]) != page["badge"]:
                raise ValueError("快照用途徽章无效。")
            if "badge" in origin:
                original["badge"] = origin["badge"]
            else:
                original.pop("badge", None)
        elif "badge" in origin:
            raise ValueError("快照用途徽章无效。")
        if isinstance(original.get("value"), dict):
            if original["value"].get("title") != title:
                raise ValueError("快照标题不一致。")
            value = original["value"].copy()
            if "valueTitle" in origin:
                value["title"] = origin["valueTitle"]
            else:
                value.pop("title", None)
            original["value"] = value
        if isinstance(title, str) and title.strip() and len(title) <= 120 and sha256_bytes(_snapshot_bytes(original)) == key:
            return page
    raise ValueError("这份展板与打开的链接不一致。")


def rename_showcase(service, args: dict) -> dict:
    kind, key, title = (args.get(field) for field in ("kind", "id", "title"))
    if kind not in ("sheet", "dossier"):
        raise ValueError("仅可修改本地快照或本地档案标题，酒馆来源只读。")
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 120:
        raise ValueError("标题需要 1 至 120 个字符。")
    title = title.strip()
    changes = {"badge": validate_showcase_badge(args["badge"])} if "badge" in args else {}
    if kind == "sheet":
        if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ValueError("展板地址无效。")
        cache = service.showcase_cache
        with _dossier_write_lock(cache):
            path = cache / (key + ".json")
            if path.is_symlink() or path.resolve().parent != cache.resolve():
                raise ValueError("展板地址无效。")
            target = filesystem_path(assert_writable_path(path))
            page = _verified_snapshot(target, key)
            value = page["value"]
            if page.get("kind") not in {"build", "report"}:
                raise ValueError("不支持此快照类型。")
            if "originalTitles" not in page:
                origin = {"title": page["title"]}
                if isinstance(value, dict) and "title" in value:
                    origin["valueTitle"] = value["title"]
                page["originalTitles"] = origin
            page["title"] = title
            if isinstance(value, dict):
                value["title"] = title
            if changes:
                origin = page["originalTitles"]
                if "badgeEdited" not in origin:
                    if "badge" in page:
                        origin["badge"] = page["badge"]
                    origin["badgeEdited"] = True
                page.update(changes)
            _atomic_write(target, _snapshot_bytes(page))
    else:
        if not isinstance(key, str) or not re.fullmatch(r"dos_[a-zA-Z0-9_-]{1,76}", key):
            raise ValueError("档案地址无效。")
        folder = service.dossiers.dossiers_dir
        if (folder / (key + ".json")).is_symlink():
            raise ValueError("档案地址无效。")
        dossier = load_dossier(key, dossiers_dir=folder)
        if dossier["dossier_id"] != key:
            raise ValueError("档案来源不一致。")
        branch = args.get("branchId", "main")
        if not isinstance(branch, str):
            raise ValueError("档案方向无效。")
        direction = dossier if branch == "main" else dossier.get("branches", {}).get(branch)
        if direction is None:
            raise ValueError("未找到所选档案方向。")
        protected = (dossier.get("protectedTitle") or is_protected_oc({"character_name": dossier["name"]})[0]
                     or any((row.get("tavern_binding") or {}).get("protected") for row in (dossier, direction)))
        if protected and args.get("confirmed") is not True:
            raise ProtectedEntryLockedError("这份档案属于受保护本地角色，请明确确认改名。")
        if protected:
            dossier["protectedTitle"] = True
        if "reportId" in args:
            report_id = args["reportId"]
            report = (direction.get("_battle_reports") or {}).get(report_id) if isinstance(report_id, str) else None
            if not isinstance(report, dict):
                raise FileNotFoundError("未找到所选档案的战报。")
            report.update(title=title, **changes)
        else:
            if branch == "main":
                dossier["name"] = title
            direction["showcase_title"] = title
            if changes:
                direction["showcase_badge"] = changes["badge"]
        save_dossier(dossier, dossiers_dir=folder)
    return {"title": title, **changes}


def read_page(kind: str, key: str | None, cache: Path | None = None, *, baseline_loader=None) -> dict:
    if key is None:
        page = demo(kind, baseline_loader=baseline_loader)
        return {**page, "badge": showcase_badge(page)}
    if not re.fullmatch("[a-f0-9]{64}", key) or kind not in KINDS.values():
        raise ValueError("展板地址无效。")
    path = (cache or CACHE) / (key + ".json")
    if path.is_symlink():
        raise ValueError("展板地址无效。")
    result = _verified_snapshot(filesystem_path(assert_writable_path(path)), key)
    if result.get("kind") != kind:
        raise ValueError("这份展板与打开的链接不一致。")
    result["badge"] = showcase_badge(result)
    if kind == "build":
        if "compliance" not in result:
            result = _checked_build(result, baseline_loader)
        return with_comparisons(_normalize_legacy_coverage(result))
    return result


def _normalize_legacy_coverage(page: dict) -> dict:
    """Apply the reference-only default to earlier snapshots without rewriting them."""
    from src.protocol.combat_guardrail import _COVER_NOTE, _board_coverage_applies, _merge_panel, _panel_data, _structured_cards

    reviewed = page.get("compliance") or {}
    board = page.get("value") or {}
    shared_panel = _panel_data(board)
    legacy_plans = {}
    for index, plan in enumerate(board.get("plans") or []):
        coverage = plan.get("coverage")
        if not isinstance(coverage, dict) or "strict" in coverage:
            continue
        panel = _merge_panel(shared_panel, _panel_data(plan))
        if not _board_coverage_applies(plan, _structured_cards(plan), panel=panel):
            plan.pop("coverage")
        else:
            basis_uid = re.search(r"uid=(\d+)", str(coverage.get("basis") or ""))
            coverage.update(strict=False, note=_COVER_NOTE.format(uid=basis_uid.group(1) if basis_uid else 42), findings=[])
        legacy_plans[index] = plan["name"]
    if legacy_plans and (cards := reviewed.get("cards")):
        cards = [card for card in cards if card["kind"] != "coverage"
                 or (card["planIndex"] not in legacy_plans if "planIndex" in card
                     else card.get("plan") not in legacy_plans.values())]
        counts = Counter(card["compliance"]["level"] for card in cards)
        reviewed.update(cards=cards, counts={level: counts[level] for level in reviewed["counts"]})
    return page


def showcase_sheets(cache: Path, kind: str):
    """Yield verified chat snapshots in newest-first order."""
    candidates = []
    for path in showcase_files(cache):
        try:
            candidates.append((path.stat().st_mtime, path))
        except FileNotFoundError:
            continue
    for stamp, path in sorted(candidates, reverse=True):
        try:
            page = _verified_snapshot(path, path.stem)
        except (OSError, ValueError):
            continue
        if isinstance(page, dict) and page.get("kind") == kind and isinstance(page.get("title"), str):
            if kind == "build":
                page = _normalize_legacy_coverage(page)
            yield stamp, path.stem, page


def recent_report_sheets(cache: Path, port: int, limit: int) -> list[dict]:
    items = []
    for stamp, key, page in showcase_sheets(cache, "report"):
        value = page.get("value")
        origin = "战术演练" if isinstance(value, dict) and value.get("origin") == "tactics" else "聊天推送"
        items.append({"title": page["title"], "origin": origin, "timestamp": stamp,
                      "url": view_url(port=port, view="report", sheet=key)})
        if len(items) >= limit:
            break
    return items


def review_badge(compliance: dict | None) -> dict:
    counts = (compliance or {}).get("counts", {})
    if not any(counts.values()):
        return {"review": "暂无可审阅机制"}
    display = (("green", "绿"), ("exempted", "豁免"), ("yellow", "黄"), ("red", "红"))
    level = next((color for color in ("red", "yellow", "green") if counts.get(color)), "green")
    return {
        "review": " · ".join(f"{counts[color]}{label}" for color, label in display if counts.get(color)),
        "reviewLevel": level,
    }


def build_cabinet_metadata(page: dict, name: str, *, character: dict | None = None, origin: str | None = None,
                           baseline_loader=None) -> dict:
    from src.protocol.combat_guardrail import _panel_tier, role_tier
    from src.domain.knowledge_base import pinyin_initial, static_tier_color

    board = page.get("value") or {}
    character = character or {}
    review = review_badge(page.get("compliance"))
    author = character.get("author") or board.get("author")
    skill_count = sum(len(plan.get("skills") or ()) for plan in board.get("plans") or ())
    life_tier = role_tier(board) if board else character.get("lifeTier")
    if not board and life_tier is None and character.get("panelLevel") is not None and baseline_loader:
        life_tier = _panel_tier(character["panelLevel"], baseline_loader())
    return {**review, "portraitKey": character.get("portraitKey"), "portraitUrl": character.get("portraitUrl"),
            "author": author if isinstance(author, str) and author.strip() else None,
            "skillCount": skill_count if board else character.get("skillCount"),
            "lifeTier": life_tier,
            "tierColor": static_tier_color(board.get("tierColor"), character.get("tierColor")),
            "complianceLevel": review.get("reviewLevel"), "initial": character.get("initial") or pinyin_initial(name),
            "originKind": origin}


def build_sample_metadata() -> dict:
    sample = _build_demo()
    return build_cabinet_metadata(sample, "巡林弓手")


def build_revision_page(title: str, plan_name: str, content: str, baseline: dict, *, dossier: dict | None = None,
                        draft: dict | None = None) -> dict:
    from src.protocol.combat_guardrail import revision_board

    board, compliance = revision_board(title, plan_name, content, baseline, dossier or {}, draft)
    return build_page(title, board, compliance)


def build_page(title: str, board: dict, compliance: dict) -> dict:
    page = {"kind": "build", "title": title, "value": board, "compliance": compliance}
    if not board["plans"]:
        page["emptyMessage"] = "这份内容没有可静态读取的技能或登神能力。"
    return with_comparisons(page)


_RAW_SIDE = re.compile(r"[【\[［]\s*(蓝方|藍方|红方|紅方)\s*[】\]］]")


def _raw_battle_participants(action: str) -> tuple[list[str], list[list[str]] | None]:
    # Use the named sides and position axis in the 1D/2D combat protocol's action rows.
    names = re.findall(r"(?:^|[|｜])\s*(?:攻方|守方|受方|单位|單位)\s*[:：]\s*([^|｜\r\n]+)", action, re.M)
    sides = [set(), set()]
    for axis in re.findall(r"(?:^|[|｜])\s*位置轴\s*[:：]\s*([^|｜\r\n]+)", action, re.M):
        for unit in re.split(r"\s*(?:[—–]+|→|->)\s*", axis):
            if re.search(r"[（(]\s*位置", unit):
                head = re.split(r"[（(]\s*位置", unit, maxsplit=1)[0]
                head = re.sub(r"[（(]\s*(?:MC\s*[=＝]\s*\d+(?:\.\d+)?|\d+\s*/\s*\d+)\s*[)）]", "", head, flags=re.I)
                units = re.split(r"[、/／]", head)
                names.extend(units)
                side = None
                for name in units:
                    if match := _RAW_SIDE.search(name):
                        side = 0 if match[1][0] in "蓝藍" else 1
                    if side is not None:
                        sides[side].add(_RAW_SIDE.sub("", name).strip(" []【】［］"))
    names = list(dict.fromkeys(filter(None, (_RAW_SIDE.sub("", name).strip(" []【】［］") for name in names))))
    grouped = ([[name for name in names if name in side] for side in sides]
               if all(sides) and not sides[0] & sides[1] and sides[0] | sides[1] == set(names) else None)
    return names, grouped


def _round_count(report: dict) -> int | None:
    count = report.get("roundCount")
    if type(count) is int and count >= 0:
        return count
    rounds = report.get("rounds")
    return len(rounds) if isinstance(rounds, list) else None


def _shared_round_count(reports) -> int | None:
    if not isinstance(reports, list) or not all(isinstance(report, dict) for report in reports):
        return None
    counts = {_round_count(report) for report in reports}
    return counts.pop() if len(counts) == 1 else None


def _side_name(names: list[str]) -> str:
    return " / ".join(names) + (f"（{len(names)}人小队）" if len(names) > 1 else "")


def _side_short_name(names: list[str]) -> str:
    return names[0] + ("小队" if len(names) > 1 else "")


def _report_card(actors, *, summary, portrait_for, sides=None, side_names=None, rates=None, rounds=None, batch=False):
    participants = [actor["name"] for actor in actors]
    if sides is None and len(participants) == 2:
        sides = [[participants[0]], [participants[1]]]
    if side_names is None and sides:
        side_names = [_side_name(side) for side in sides]
    portraits = []
    for actor in actors:
        portrait = (portrait_for(actor) if portrait_for else None) or {}
        portraits.append({"name": actor["name"], "portraitKey": portrait.get("portraitKey"),
                          "portraitUrl": portrait.get("portraitUrl")})
    return {"participants": participants, "reportType": "batch" if batch else "single",
            "participantPortraits": portraits, "sideNames": side_names,
            "sideParticipants": sides, "winSummary": summary, "roundCount": rounds,
            "winRates": rates or {"first": None, "second": None, "unresolved": None}}


def report_cabinet_metadata(value, *, portrait_for=None) -> dict:
    raw_action = value if isinstance(value, str) else ""
    report = value.get("report", value) if isinstance(value, dict) else {}
    if not isinstance(report, dict):
        report = {}
    simulation = report.get("simulation") or {}
    if simulation:
        actors = simulation["participants"]
        names = {row["id"]: row["name"] for row in actors}
        participants = list(names.values())
        sides = None
        if declared_sides := simulation.get("strategySides"):
            sides = [[names[pid] for pid in declared_sides[side]] for side in ("protagonist", "opponent")]
        elif len(participants) == 2:
            # Older 1v1 reports can declare the strategy owner in prose; match the replay labels.
            notes = simulation.get("assumptions") or []
            declared = [name for name in participants if any(
                f"结果以{label}为准" in note for label in (name, re.split(r"[·・]", name, maxsplit=1)[0]) for note in notes
            )]
            ordered = reversed(participants) if declared == [participants[1]] else participants
            sides = [[name] for name in ordered]
        first, second = map(_side_name, sides) if sides else ("策略方", "对手方")
        strategies = simulation["strategies"]
        total = sum(row["battles"] for row in strategies)
        result, rates = "未记录胜率", None
        if total:
            wins = sum(row["wins"] for row in strategies)
            unresolved = sum(row["unresolved"] for row in strategies)
            rates = {"first": wins / total, "second": (total - wins - unresolved) / total, "unresolved": unresolved / total}
            first_short, second_short = map(_side_short_name, sides) if sides else (first, second)
            result = f"综合 {first_short} 胜 {rates['first']:.1%} · {second_short} 胜 {rates['second']:.1%} · 未决 {rates['unresolved']:.1%}"
        rounds = _round_count(report)
        return _report_card(actors, summary=result, portrait_for=portrait_for, sides=sides, side_names=[first, second],
                            rates=rates, batch=(total > 1 or len(strategies) > 1), rounds=rounds if rounds is not None else _shared_round_count(simulation.get("representatives")))
    setup = report.get("setup")
    raw_actors = setup.get("actors") if isinstance(setup, dict) else None
    actors = {}
    for row in raw_actors if isinstance(raw_actors, list) else ():
        if isinstance(row, dict) and isinstance(row.get("name"), str) and row["name"]:
            actors.setdefault(row["name"], row)
    action = report.get("action_info") or raw_action
    names, sides = _raw_battle_participants(action) if action and isinstance(action, str) else ([], None)
    if not actors:
        actors = {name: {"name": name} for name in names}
    elif set(names) != actors.keys():
        sides = None
    variants = report.get("variants")
    outcomes = [row["outcome"] for row in variants if isinstance(row, dict) and isinstance(row.get("outcome"), str)] if isinstance(variants, list) else []
    outcome = report.get("outcome")
    summary = outcome if isinstance(outcome, str) and outcome.strip() else " · ".join(outcomes)
    summary = " ".join(summary.split())
    summary = (summary[:120] + ("…" if len(summary) > 120 else "")) or "未记录胜率"
    rounds = _round_count(report)
    return _report_card(actors.values(), summary=summary, portrait_for=portrait_for, sides=sides,
                        rounds=rounds if rounds is not None else _shared_round_count(variants))
