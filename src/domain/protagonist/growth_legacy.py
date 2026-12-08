"""存档绑定、进度快照、成长规划与当前局构筑审阅。"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone

from src.domain.character.build_diff import with_comparisons
from src.protocol.combat_guardrail import (
    check_board,
    _ASCENSION_TYPES,
    _attribute_values,
    _compliance,
    _finding,
    _PANEL_ATTRS,
    _panel_data,
    _resource_findings,
    _structured_cards,
    _summary,
)

from .audit import (
    PROTAGONIST_HIDDEN_NPC_RULES,
    adapt_protagonist_findings,
    is_protagonist_over_tier_card,
    review_protagonist_card,
    _find_causal_entry,
)
from .save_payload import build_protagonist_payload_from_tavern_save, protagonist_build_board

_SAVE_LABEL_FIELDS = ("save_id", "name", "chat_file", "level", "life_tier", "life_tier_label",
                      "world_time", "current_location", "destiny_points", "updated_at")


def _save_labels(row):
    return {key: row[key] for key in _SAVE_LABEL_FIELDS if key in row}


def _save_growth_snapshot(row):
    if row.get("has_stat_data") is False:
        raise ValueError("这个存档还没有主角面板，请在酒馆中完成首轮变量更新后再同步。")
    payload = build_protagonist_payload_from_tavern_save(row)
    return {**_save_labels(row), "custom_start": payload["custom_start"],
            "relations_preview": deepcopy(row.get("relations_preview", []))}


def _binding_rows(record):
    return [row for row in record.get("save_bindings", []) if isinstance(row, dict) and row.get("save_id")]


def _growth_plans(record, save_id):
    return [
        row for row in record.get("build_plans") or []
        if isinstance(row, dict) and row.get("save_id") in (None, "", save_id)
        and row.get("title") and isinstance(row.get("plan"), dict)
    ]


def _growth_baseline(record, saves, selected):
    bindings = _binding_rows(record)
    if selected and not any(row["save_id"] == selected for row in bindings):
        raise ValueError("请先绑定所选酒馆存档。")
    binding = next((row for row in bindings if row["save_id"] == selected), bindings[0] if bindings else {})
    save_id = binding.get("save_id") or ""
    history = binding.get("snapshots") or []
    latest = history[-1] if history and isinstance(history[-1], dict) else None
    if latest is None and save_id in saves and saves[save_id].get("has_stat_data") is not False:
        latest = _save_growth_snapshot(saves[save_id])
    source = latest or record
    plan = protagonist_build_board(source)["plans"][0]
    plan.update(name="局内现状" if save_id else "档案构筑", level=source["custom_start"].get("level"),
                lifeTier=source.get("life_tier"))
    for bar in plan["resources"].values():
        if isinstance(bar, dict) and "base_max" in bar:
            bar.update(base=bar["base_max"], extra=bar.get("bonus_max", 0))
    return save_id, plan


def _check_growth_board(board, protocol, *, causal_web=None):
    # Tab 5 与 Tab 3 共享同一套 <user> 主控审阅适配层：
    # 保留战斗协议硬底线红灯，豁免或温和化 NPC 专属层级/品质/覆盖/五维极值红灯。
    causal_rows = [row for row in (causal_web or []) if isinstance(row, dict)]
    panels = [_panel_data(plan) for plan in board["plans"]]
    review = check_board(board, protocol)
    rules = protocol.get("character_generation") or {}

    plan_card_lookup: list[dict[tuple[str, str], list[dict]]] = []
    for plan in board["plans"]:
        bucket: dict[tuple[str, str], list[dict]] = {}
        for kind, card in _structured_cards(plan, in_place=True):
            bucket.setdefault((kind, card.get("name", "")), []).append(card)
        plan_card_lookup.append(bucket)

    card_cursors: dict[tuple[int, str, str], int] = {}
    cards = []
    for row in review["cards"]:
        kind = row["kind"]
        if kind == "coverage":
            continue
        if kind == "loadout":
            findings = adapt_protagonist_findings(row["findings"])
            if not findings:
                continue
            comp = _compliance(findings)
            row = {**row, "findings": comp["findings"], "compliance": comp}
        elif kind == "panel":
            panel = panels[row["planIndex"]]
            attributes, _ = _attribute_values(panel)
            findings = [f for f in row["findings"] if f["rule_id"] not in PROTAGONIST_HIDDEN_NPC_RULES]
            if any(f["rule_id"] == "CORE-ATTRIBUTE-BUDGET" for f in row["findings"]):
                _, resources = _resource_findings(panel, attributes, rules["resource_formulas"],
                                                  protocol.get("resource_multipliers") or {}, panel["lifeTier"])
                findings.extend(resources)
            cap = rules.get("attribute_hard_max")
            if cap and rules.get("status") == "active" and protocol.get("active_protocol", {}).get("status") not in {"unavailable", "stale"}:
                hard_invalid = [f"{_PANEL_ATTRS[key]} {value:g}" for key, value in attributes.items()
                                if value < 0 or not float(value).is_integer()]
                over_cap = [f"{_PANEL_ATTRS[key]} {value:g}" for key, value in attributes.items()
                            if value > cap or (value == cap and panel["lifeTier"] and panel["lifeTier"] < 7)]
                if hard_invalid:
                    findings.append(_finding("CORE-ATTRIBUTE-CAP", "red", f"主控五维数值无效：{'、'.join(hard_invalid)}。",
                                             "五维属性须为非负整数。"))
                elif over_cap:
                    findings.append(_finding("USER-ATTR-HARDCAP", "yellow", f"主控五维超过单项逻辑上限参考：{'、'.join(over_cap)}。",
                                             f"canDLC 角色辅助指导：单项逻辑硬顶 {cap}（仅第七层级可达）；<user>不受 NPC 层级极值强制约束。"))
            findings = adapt_protagonist_findings(findings)
            comp = _compliance(findings)
            row = {**row, "findings": comp["findings"], "compliance": comp}
        elif kind in {"skill", "equipment", "item", *_ASCENSION_TYPES}:
            pidx = row["planIndex"]
            tier = panels[pidx].get("lifeTier")
            key = (kind, row["name"])
            cursor_key = (pidx, kind, row["name"])
            idx_in_bucket = card_cursors.get(cursor_key, 0)
            card_cursors[cursor_key] = idx_in_bucket + 1
            matches = plan_card_lookup[pidx].get(key) or []
            src_card = matches[idx_in_bucket] if idx_in_bucket < len(matches) else None
            causal_kind = "ascension" if kind in _ASCENSION_TYPES else kind
            causal_entry = _find_causal_entry(causal_rows, causal_kind, row["name"])
            if src_card is not None and is_protagonist_over_tier_card(src_card, kind, protocol, tier)[0]:
                comp = review_protagonist_card(src_card, kind, protocol, tier=tier, causal_entry=causal_entry)
                src_card["compliance"] = comp
            else:
                comp = _compliance(adapt_protagonist_findings(row["findings"], causal_entry=causal_entry))
                if src_card is not None:
                    src_card["compliance"] = comp
            row = {**row, "findings": comp["findings"], "compliance": comp}
        cards.append(row)
    return {**_summary(cards, protocol, {}), "cards": cards}


def _growth_view(service, record, saves, selected="", *, baseline=None):
    save_id, baseline_plan = _growth_baseline(record, saves, selected)
    plans = _growth_plans(record, save_id)
    board = {"title": "局内成长与构筑", "plans": [baseline_plan]}
    for row in plans:
        board["plans"].append({**deepcopy(row["plan"]), "name": row["title"], "strictCover": False})
    active_protocol = baseline if isinstance(baseline, dict) and baseline.get("quality_limits") else service.dossiers.protocol_baseline()
    compliance = _check_growth_board(board, active_protocol, causal_web=record.get("causal_web"))
    current_counts = {"green": 0, "yellow": 0, "red": 0}
    for card in compliance["cards"]:
        if card["planIndex"] == 0:
            current_counts[card["compliance"]["level"]] += 1
    for plan in board["plans"]:
        plan["attributes"] = {_PANEL_ATTRS.get(key, key): value for key, value in (plan.get("attributes") or {}).items()}
    compared = with_comparisons({"value": board, "compliance": compliance})
    bindings = []
    for binding in _binding_rows(record):
        history = binding.get("snapshots") or []
        head = history[-1] if history and isinstance(history[-1], dict) else {}
        live = saves.get(binding["save_id"], {})
        bindings.append({**_save_labels(live), **_save_labels(binding), **_save_labels(head),
                         "snapshot_count": len(history), "captured_at": head.get("captured_at", ""),
                         "available": bool(live)})
    return {"bindings": bindings, "available_saves": [_save_labels(row) for row in saves.values()],
            "current_save_id": save_id, "board": board, "compliance": compliance, "current_counts": current_counts,
            "diffs": compared.get("diffs", []), "plans": [{k: row.get(k) for k in ("id", "title", "save_id")} for row in plans]}


def _growth_saves(service):
    return {row["save_id"]: row for row in service.protagonist_tavern_saves() if row.get("save_id")}


def _sync_bindings(record, saves, save_id, *, bind):
    bindings = deepcopy(record.get("save_bindings", []))
    by_id = {row["save_id"]: row for row in _binding_rows({"save_bindings": bindings})}
    if bind and not save_id:
        raise ValueError("请选择要绑定的存档。")
    if save_id and save_id not in by_id:
        if not bind:
            raise ValueError("请先绑定所选酒馆存档。")
        binding = {"save_id": save_id}
        bindings.append(binding)
        by_id[save_id] = binding
    targets = [save_id] if save_id else list(by_id)
    if not targets:
        raise ValueError("请先绑定一个酒馆存档。")
    for target in targets:
        if target not in saves:
            raise ValueError("本机未找到绑定的存档，已有快照仍可查阅。")
        row = saves[target]
        snapshot = _save_growth_snapshot(row)
        binding = by_id[target]
        binding.update(_save_labels(row))
        history = binding.setdefault("snapshots", [])
        previous = history[-1] if history else {}
        if {k: v for k, v in previous.items() if k != "captured_at"} != snapshot:
            history.append({**snapshot, "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return bindings


def merge_growth_plan(base, updates):
    """Copy a build independently, accepting partial updates to its panel."""
    if not isinstance(updates, dict):
        raise ValueError("构筑规划必须是面板与技能组成的对象。")
    plan = {**deepcopy(base), **deepcopy(updates), "strictCover": False}
    for field in ("attributes", "resources"):
        if field not in updates:
            continue
        if not isinstance(updates[field], dict):
            raise ValueError("请按属性名或资源名提供面板改动。")
        values = dict(base.get(field) or {})
        for key, value in updates[field].items():
            if field == "attributes":
                key = _PANEL_ATTRS.get(key, key)
            if field == "resources" and isinstance(value, dict) and isinstance(values.get(key), dict):
                value = {**values[key], **value}
            values[key] = value
        plan[field] = values
    for field in ("skills", "equipment", "assets", "items", "statuses", "ascensions"):
        if field in plan and (not isinstance(plan[field], list) or any(not isinstance(row, dict) or not row.get("name") for row in plan[field])):
            raise ValueError("规划中的技能、持有与登神能力请逐条提供名称。")
    return plan
