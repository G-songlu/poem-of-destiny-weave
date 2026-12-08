"""根据主控生涯与所选存档派生 NPC 或英灵草案并归档。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from typing import Any

from src.domain.dossier.dossier_store import (
    DossierConflict,
    draft_dossier,
    load_dossier,
    save_dossier,
    _atomic_write,
    _dossier_write_lock,
    _now_iso,
    _record_version,
)
from src.core.safety import assert_writable_path

from .normalization import (
    FIVE_ATTR_KEYS,
    level_to_life_tier,
    _clean_int,
    _clean_str,
    _clean_str_list,
)
from .store import (
    load_protagonist,
    _append_version,
    _archive_action_result,
    _check_replay,
    _digest_payload,
    _protagonist_path,
    _public_protagonist,
    _record_operation,
    _validate_operation_id,
)


def _legacy_options(raw: dict) -> dict:
    kind = _clean_str(raw.get("kind"))
    if kind not in {"legend", "servant"}:
        raise ValueError("请选择在世传奇 NPC 或英灵从者。")
    options = {
        "name": _clean_str(raw.get("name")),
        "title": _clean_str(raw.get("title")),
        "historical_deeds": _clean_str(raw.get("historical_deeds") or raw.get("historicalDeeds")),
        "save_id": _clean_str(raw.get("save_id") or raw.get("saveId")),
    }
    if any(len(options[key].splitlines()) > 1 or len(options[key]) > 100 for key in ("name", "title")):
        raise ValueError("派生姓名和称号请各填一行短句。")
    soul_tier = raw.get("soul_tier") if raw.get("soul_tier") not in (None, "") else raw.get("soulTier")
    if soul_tier in (None, ""):
        soul_tier = None
    elif str(soul_tier) in {"4", "5", "6"}:
        soul_tier = int(soul_tier)
    else:
        raise ValueError("英灵本体须为第四至第六层级。")
    return {"kind": kind, "soul_tier": soul_tier, **options}


def _legacy_source(record: dict, save_id: str) -> dict:
    bindings = [row for row in record.get("save_bindings") or [] if isinstance(row, dict)]
    if save_id and not any(row.get("save_id") == save_id for row in bindings):
        raise ValueError("所选存档还没有绑定到这位主控。")
    snapshots = [row["snapshots"][-1] for row in bindings if (not save_id or row.get("save_id") == save_id)
                 and isinstance(row.get("snapshots"), list) and row["snapshots"]
                 and isinstance(row["snapshots"][-1], dict)]
    latest = max(snapshots, key=lambda row: row.get("updated_at") or row.get("captured_at") or "", default=None)
    if latest is not None:
        return latest
    binding = next((row for row in bindings if row.get("save_id") and (not save_id or row["save_id"] == save_id)), None)
    if binding is None:
        return {}
    from .save_payload import build_protagonist_payload_from_tavern_save
    from .tavern_saves import get_tavern_save_protagonist

    try:
        save = get_tavern_save_protagonist(binding["save_id"])
    except (OSError, ValueError):
        if save_id:
            raise ValueError("找不到所选酒馆存档，请先同步或改用其他存档。") from None
        return {}
    return {**save, "custom_start": build_protagonist_payload_from_tavern_save(save)["custom_start"]}


def _derive_battle_panel(record: dict, custom_start: dict, baseline: dict, level: int, tier: int) -> dict:
    from .save_payload import protagonist_build_board

    source = protagonist_build_board({**record, "custom_start": custom_start})["plans"][0]
    rules = baseline.get("character_generation") or {}
    if rules.get("status") != "active" or (baseline.get("active_protocol") or {}).get("status") in {"stale", "unavailable"}:
        raise ValueError("当前未能核对官方角色面板规则，请先恢复规则原件。")
    attr_rules = rules["attributes"]
    low, high = attr_rules["base"]
    tier_gain = tier - attr_rules["tier_offset"]
    remaining_points = level - attr_rules["level_offset"]
    cap = min(rules.get("attribute_hard_max") or 20, (rules.get("npc_attribute_max") or {}).get(str(tier), 20))
    desired = {key: _clean_int(source["attributes"].get(key), low + tier_gain) for key in FIVE_ATTR_KEYS}
    pool_low, pool_high = attr_rules["base_total"]
    base_total = max(pool_low, min(pool_high, sum(desired.values()) - (5 * tier_gain + remaining_points)))
    attributes = dict.fromkeys(FIVE_ATTR_KEYS, low + tier_gain)
    bases = dict.fromkeys(FIVE_ATTR_KEYS, low)
    gains = dict.fromkeys(FIVE_ATTR_KEYS, 0)
    for _ in range(base_total - sum(bases.values())):
        stat = max((key for key in FIVE_ATTR_KEYS if bases[key] < high and attributes[key] < cap),
                   key=lambda key: desired[key] - attributes[key])
        bases[stat] += 1
        attributes[stat] += 1
    for _ in range(remaining_points):
        stat = max((key for key in FIVE_ATTR_KEYS if attributes[key] < cap),
                   key=lambda key: desired[key] - attributes[key])
        gains[stat] += 1
        attributes[stat] += 1
    attributes_short = dict(zip("力敏体智精", attributes.values()))
    resources = {}
    for key, formula in rules["resource_formulas"].items():
        bracket = "HP" if key == "HP" else "MP/SP"
        multiplier = baseline["resource_multipliers"][bracket][str(tier)]
        total = sum(attributes_short[attr] for attr in formula["attributes"]) * formula["scale"] * multiplier
        if formula["add_attribute_total"]:
            total += sum(attributes.values())
        resources[key] = int(round(total))
    details = {short: f"{bases[full]} + {tier_gain} + {gains[full]} = {attributes[full]}"
               for short, full in zip("力敏体智精", FIVE_ATTR_KEYS)}
    return {**source, "level": level, "lifeTier": tier, "attributes": attributes,
            "attributeDetails": details, "resources": resources}


def _plain_legacy_text(raw: Any) -> str:
    return _clean_str(raw).replace("<%", "＜％").replace("%>", "％＞").replace("{{", "｛｛").replace("}}", "｝｝").replace(
        "<char_info>", "＜char_info＞").replace("</char_info>", "＜/char_info＞")


def _legacy_title(record: dict, visible_identities: list[str], requested: str) -> str:
    for candidate in (requested, record.get("epithet")):
        title = _plain_legacy_text(candidate)
        if title and not re.match(r"^来自酒馆存档\s*·", title):
            return title.removeprefix("『").removesuffix("』")
    return next((match[1] for identity in visible_identities if (match := re.search(r"『([^』]+)』", identity))), "")


def _legacy_card_name(raw: str) -> str:
    """Use one unquoted identity in the official panel and the editable build."""
    name = " ".join(_plain_legacy_text(raw).split()).replace(": ", "：").replace(" #", " ＃")
    if name and name[0] in "'\"&*!|>{}[]@%?-`#":
        name = chr(ord(name[0]) + 0xFEE0) + name[1:]
    return name


def _legacy_identity(record: dict, snapshot: dict, options: dict, custom_start: dict) -> tuple[dict, list[str], str]:
    persona = record.get("persona") or {}
    known_identity = _clean_str_list(persona.get("visible_identities"))
    title = _legacy_title(record, known_identity, options["title"])
    identities = list(dict.fromkeys([*known_identity, f"『{title}』"] if title else known_identity))
    known_relations = []
    for partner in custom_start.get("partners") or []:
        if isinstance(partner, dict) and partner.get("visibility", "public") == "public" and partner.get("name"):
            relation = _clean_str(partner.get("opening_relation"))
            known_relations.append(f"{partner['name']}（{relation}）" if relation else partner["name"])
    for relation in snapshot.get("relations_preview") or []:
        if isinstance(relation, dict) and relation.get("name"):
            fields = relation.get("fields") or {}
            text = _clean_str(fields.get("身份"))
            if text:
                known_relations.append(f"{relation['name']}（{text}）")
    profile = {
        "姓名": _plain_legacy_text(options["name"] or record["name"]),
        "种族": "英灵（从者）" if options["kind"] == "servant" else persona.get("race"),
        "身份": "、".join(identities),
        "职业": "、".join(_clean_str_list(persona.get("careers"))),
        "性格": persona.get("personality_core"),
        "外貌特质": persona.get("appearance"),
        "衣物装饰": persona.get("attire"),
    }
    return profile, list(dict.fromkeys(known_relations)), title


def _char_info_cards(field: str, cards: list[dict]) -> list[str]:
    from src.protocol.combat_guardrail import _effects

    lines = []
    for card in cards:
        values = {
            "名称": card.get("name"), "品质": card.get("quality"), "类型": card.get("type"),
            "消耗": card.get("costText") if field == "技能" else None,
            "数量": card.get("quantity") if field == "道具" else None,
            "标签": "".join(f"[{_plain_legacy_text(tag).strip('[]')}]" for tag in (card.get("tags") or [])),
            "描述": card.get("description"), "位置": card.get("slot") if field == "装备" else None,
        }
        entries = [(key, _plain_legacy_text(value)) for key, value in values.items() if value not in ("", None)]
        for index, (key, value) in enumerate(entries):
            prefix = "  - " if index == 0 else "    "
            literal = value if key == "名称" else json.dumps(value, ensure_ascii=False)
            lines.append(f"{prefix}{key}: {literal}")
        if effects := _effects(card):
            lines.append("    效果: |")
            for key, value in effects.items():
                lines.extend(f"      {part}" for part in _plain_legacy_text(f"{key}: {value}").splitlines())
    return [f"{field}:", *lines] if lines else []


_LEGACY_ASCENSION_LABELS = {"element": "要素", "power": "权能", "law": "法则", "divinity": "神位", "domain": "神国"}
_LEGACY_RARITY_RANK = {
    "唯一": 7, "only": 7, "unique": 7,
    "神话": 6, "mythic": 6,
    "传说": 5, "legendary": 5,
    "史诗": 4, "epic": 4,
    "稀有": 3, "rare": 3,
    "优良": 2, "uncommon": 2,
    "普通": 1, "common": 1,
}
_LEGACY_MAX_LEGEND_ITEMS = 8
_LEGACY_MAX_PENDING_LISTED = 6
_LEGACY_TRIVIAL_ITEM_TYPES = frozenset({"消耗品", "凭证", "杂物", "材料", "食物", "补给", "药剂"})


def _legacy_rarity_rank(card: dict) -> int:
    raw = str(card.get("quality") or card.get("rarity") or card.get("品质") or "").strip()
    return _LEGACY_RARITY_RANK.get(raw, _LEGACY_RARITY_RANK.get(raw.lower(), 1))


def _is_iconic_legend_item(card: dict, effects: dict) -> bool:
    rank = _legacy_rarity_rank(card)
    if rank >= 3:
        return True
    item_type = str(card.get("type") or card.get("类型") or "").strip()
    return bool(effects) and item_type not in _LEGACY_TRIVIAL_ITEM_TYPES


def _legacy_markdown(profile: dict, draft: dict, story: str, known_relations: list[str], *, soul_tier: int | None,
                     source_level: int, review: list[str]) -> str:
    from src.protocol.combat_guardrail import _effects

    panel = ["<char_info>"]
    tier = draft["lifeTier"]
    for label in ("姓名", "种族", "身份", "职业", "性格", "外貌特质", "衣物装饰", "背景故事"):
        value = _plain_legacy_text(story if label == "背景故事" else profile.get(label))
        if not value:
            continue
        if label in {"性格", "外貌特质", "衣物装饰", "背景故事"}:
            panel.extend([f"{label}: |", *(f"  {line}" for line in value.splitlines())])
        else:
            panel.append(f"{label}: {json.dumps(value, ensure_ascii=False)}")
    panel[2:2] = [f"生命层级: 第{'一二三四五六七'[tier - 1]}层级", f"等级: {draft['level']}"]
    panel.extend(["属性:", *(f"  {full}: {draft['attributeDetails'][short]}" for short, full in zip("力敏体智精", FIVE_ATTR_KEYS)),
                  "资源:", *(f"  {key}: {value}" for key, value in draft["resources"].items())])
    for label, key in (("技能", "skills"), ("装备", "equipment"), ("道具", "items")):
        panel.extend(_char_info_cards(label, draft[key]))
    if draft["ascensions"]:
        panel.append("登神长阶:")
        for kind, label in _LEGACY_ASCENSION_LABELS.items():
            cards = [card for card in draft["ascensions"] if card["kind"] == kind]
            if not cards:
                continue
            panel.append(f"  {label}:")
            for card in cards:
                panel.append(f"    - 名称: {card['name']}")
                if effects := _effects(card):
                    panel.append("      效果: |")
                    for key, value in effects.items():
                        panel.extend(f"        {part}" for part in _plain_legacy_text(f"{key}: {value}").splitlines())
    panel.append("</char_info>")
    heading = "英灵从者" if soul_tier is not None else "在世传奇 NPC"
    lines = [f"# {profile['姓名']} · {heading}", "", *panel]
    if soul_tier is not None:
        numeral = "一二三四五六七"
        lines.extend(["", "## 生平铭刻", story or "现有档案尚未记载足以收录于英灵座的伟业或概念。",
                      "", "## 英灵座与现界（世界书 uid=124）",
                      f"- 生前记录：第{numeral[level_to_life_tier(source_level) - 1]}层级，{source_level} 级。"
                      f"上方面板为第{numeral[tier - 1]}层级从者灵基的拟定配置。",
                      f"- 英灵本体：恒居意识海深层英灵座，拟定为第{numeral[soul_tier - 1]}层级，经认可方可借从者灵基降临。",
                      "- 英灵召唤：具备强烈渴望、高灵魂相性、巨量魔力与大型法阵，由英灵认可并缔结双向契约。",
                      "- 从者灵基：保留人格与战斗技巧。现界持续消耗 MP，维持时长取决于御主魔力；魔力可缓慢自然恢复，或按补魔协议补充。",
                      "- 传说弱点：从者受其生平传说中的概念弱点制约。具体弱点须由生平记载支持。",
                      "- 真名解放：加速消耗从者魔力，可临时将面板提高到英灵本体层级。生前登神能力仅在真名解放或灵基达到对应层级时可用。",
                      "- 宝具：由生平传说凝成的传说或更高品质特殊技能。真名解放后可用，消耗一道令咒或巨量魔力，魔力不足时抽取御主生命力；实际宝具效果待考定。",
                      "- 御主层级低于从者时，每相差一层，从者可发挥的攻防数值及检定降低 20%。灵核破碎时，灵基解体并回归英灵座。"])
    if known_relations:
        lines.extend(["", "## 知名关系", *(f"- {_plain_legacy_text(row)}" for row in known_relations)])
    if review:
        lines.extend(["", "## 待补的生平与配置", *(f"- {_plain_legacy_text(row)}" for row in review)])
    return "\n".join(lines)


def _build_legacy_preview(record: dict, options: dict, baseline: dict) -> tuple[dict, dict, dict]:
    from src.protocol.combat_guardrail import (
        check_revision,
        _card_compliance,
        _compliance,
        _effects,
        _summary,
    )

    snapshot = _legacy_source(record, options["save_id"])
    custom_start = snapshot.get("custom_start") or record["custom_start"]
    source_level = _clean_int(snapshot.get("level", custom_start.get("level")), 1, minimum=1, maximum=25)
    source_tier = level_to_life_tier(source_level)
    servant = options["kind"] == "servant"
    # UID 124 restricts the seat's original spirit. Manifestation preserves
    # the recorded capabilities within that ceiling.
    soul_tier = (options["soul_tier"] or max(4, min(6, source_tier))) if servant else None
    level = min(source_level, soul_tier * 4) if soul_tier is not None else source_level
    tier = level_to_life_tier(level)
    profile, known_relations, title = _legacy_identity(record, snapshot, options, custom_start)
    deeds = _plain_legacy_text(options["historical_deeds"])
    if not deeds:
        persona = record.get("persona") or {}
        deeds = "\n".join(value for value in (_plain_legacy_text(persona.get("important_dates")),
                                                _plain_legacy_text(persona.get("reputation"))) if value)
    review = []
    if servant:
        review.append("核定英灵座收录所依据的伟业或概念，以及具体宝具。")
        if source_tier != soul_tier:
            review.append("补写座上本体的层级依据与解放面板，再决定可解放的配置。")
    elif not deeds:
        review.append("补记成名事迹与取得现有实力的经历。")
    missing = [key for key in ("身份", "职业", "性格", "外貌特质", "衣物装饰") if not profile.get(key)]
    if missing:
        review.append(f"从主控生涯补齐{'、'.join(missing)}。")
    panel = _derive_battle_panel(record, custom_start, baseline, level, tier)
    panel["name"] = profile["姓名"]
    pending_entries: list[tuple[int, int, int, str]] = []
    stripped_ascensions: list[str] = []
    omitted_legend_items = 0
    seq = 0
    bands = baseline["character_generation"]["ascension_bands"]
    band = next((item for item in bands if item["levels"][0] <= level <= item["levels"][1]), None)
    for key, kind in (("skills", "skill"), ("equipment", "equipment"), ("items", "item"), ("ascensions", "")):
        approved = []
        for card in panel[key]:
            if not card.get("name"):
                continue
            card = {**card, "name": _legacy_card_name(card["name"])}
            label = _LEGACY_ASCENSION_LABELS.get(card.get("kind"))
            is_possession = servant and key in {"equipment", "items"}
            outside_ascension = key == "ascensions" and band is not None and (
                band["kind"] != label or len(approved) >= band["max"]
            )
            finding = _card_compliance(card, kind or card["kind"], baseline, {}, tier, full_card=True)
            if outside_ascension:
                stripped_ascensions.append(card["name"])
            if is_possession or outside_ascension or finding["level"] == "red":
                rank = _legacy_rarity_rank(card)
                if key == "ascensions":
                    weight = 5
                elif key == "equipment":
                    weight = 4
                elif key == "skills":
                    weight = 3
                else:
                    weight = 2 if rank >= 4 else 1
                pending_entries.append((weight, rank, seq, card["name"]))
                seq += 1
                continue
            if key == "ascensions" and not _effects(card) and label not in {"神位", "神国"}:
                pending_entries.append((5, 7, seq, card["name"]))
                seq += 1
                continue
            approved.append(card)

        if key == "items" and not servant and approved:
            iconic_candidates: list[tuple[int, int, int, dict]] = []
            for idx, item_card in enumerate(approved):
                eff = _effects(item_card)
                if _is_iconic_legend_item(item_card, eff):
                    iconic_candidates.append((_legacy_rarity_rank(item_card), len(eff), idx, item_card))
            iconic_candidates.sort(key=lambda row: (-row[0], -row[1], row[2]))
            kept = [row[3] for row in iconic_candidates[:_LEGACY_MAX_LEGEND_ITEMS]]
            omitted_legend_items = len(approved) - len(kept)
            panel[key] = kept
        else:
            panel[key] = approved

    if omitted_legend_items > 0:
        review.append(f"另携常规旅途物资与凭证 {omitted_legend_items} 件（已自动收敛，未逐条写入面板）。")

    if pending_entries:
        pending_entries.sort(key=lambda row: (-row[0], -row[1], row[2]))
        ordered_pending = list(dict.fromkeys(row[3] for row in pending_entries))
        if len(ordered_pending) <= _LEGACY_MAX_PENDING_LISTED:
            review.append(f"逐项审定原档配置「{'、'.join(ordered_pending)}」。")
        else:
            featured = ordered_pending[:_LEGACY_MAX_PENDING_LISTED]
            rest_count = len(ordered_pending) - len(featured)
            review.append(
                f"优先审定标志性高阶装备、技能或宝具候选「{'、'.join(featured)}」（其余 {rest_count} 件常规随身物品与配置已自动略去）。"
            )
    if band and len(panel["ascensions"]) < band["min"]:
        review.append(f"根据生平补记第{'一二三四五六七'[tier - 1]}层级对应的{band['kind']}。")
    draft = {key: panel[key] for key in ("name", "level", "lifeTier", "attributes", "attributeDetails", "resources",
                                         "skills", "equipment", "items", "ascensions")}
    markdown = _legacy_markdown(profile, draft, deeds, known_relations, soul_tier=soul_tier,
                                source_level=source_level, review=review)
    dossier_stub = {"name": profile["姓名"], "combat_enabled": True}
    compliance = check_revision(markdown, baseline, dossier_stub, structured_draft=draft)

    needs_completion: list[dict[str, str]] = []
    if servant and compliance.get("cards"):
        mutated = False
        tier_cn = "一二三四五六七"[tier - 1]
        band_kind = band["kind"] if band else "登神能力"
        stripped_note = (
            f"生前登神能力（{'、'.join(dict.fromkeys(stripped_ascensions[:3]))}）因从者灵基降阶暂未启用"
            if stripped_ascensions
            else f"当前第{tier_cn}层级从者灵基尚未填写对应{band_kind}"
        )
        for row in compliance["cards"]:
            new_findings = []
            row_changed = False
            for f in row.get("findings") or []:
                if f.get("rule_id") == "CORE-ASCENSION-COUNT" and f.get("level") == "red":
                    soft = {
                        **f,
                        "level": "yellow",
                        "reason": (
                            f"{stripped_note}（依官方世界书 uid=124，生前登神仅在真名解放或灵基达对应层级时恢复）。"
                        ),
                        "hint": f"不影响先派生角色档案；派生后可在角色档案中补写第{tier_cn}层级从者{band_kind}与宝具。",
                    }
                    new_findings.append(soft)
                    needs_completion.append({
                        "rule_id": soft["rule_id"],
                        "name": row.get("name") or "从者灵基待补",
                        "reason": soft["reason"],
                        "hint": soft["hint"],
                    })
                    row_changed = True
                    mutated = True
                else:
                    new_findings.append(f)
            if row_changed:
                comp = _compliance(new_findings)
                row["compliance"] = comp
                row["findings"] = comp["findings"]
        if mutated:
            refreshed = _summary(compliance["cards"], baseline, dossier_stub)
            compliance.update(refreshed)

    preview = {"kind": options["kind"], "name": profile["姓名"],
               "title": title,
               "markdown": markdown, "level": level, "life_tier": tier, "soul_tier": soul_tier,
               "source_level": source_level, "source_life_tier": source_tier,
               "unknown_fields": review, "needs_completion": needs_completion, "compliance": compliance}
    source = {"protagonist_id": record["protagonist_id"], "protagonist_name": record["name"],
              "revision": record["revision"], "version_label": record["version_label"],
              "save_id": snapshot.get("save_id") or options["save_id"], "save_updated_at": snapshot.get("updated_at"),
              "life_tier": source_tier, "level": source_level, "read_only": True}
    return preview, draft, source


def _save_legacy_character(service, protagonist_id: str, options: dict, *, expected_revision, operation_id) -> dict:
    from src.domain.dossier.dossier_workflow import view_url

    root = service.protagonists_dir
    dossiers_dir = service.dossiers.dossiers_dir
    op_id = _validate_operation_id(operation_id)
    digest = _digest_payload("legacy_derive", options)
    dossier_id = "dos_" + _digest_payload(protagonist_id, op_id or digest)[:20]
    path = assert_writable_path(_protagonist_path(protagonist_id, root))
    if root.resolve() == dossiers_dir.resolve():
        raise ValueError("主控和角色档案需要分别保存。")
    with _dossier_write_lock(root):
        current = load_protagonist(protagonist_id, protagonists_dir=root, include_internal=True)
        replayed = _check_replay(current, op_id, digest)
        try:
            dossier = load_dossier(dossier_id, dossiers_dir=dossiers_dir)
        except FileNotFoundError:
            dossier = None
        archive = (dossier or {}).get("protagonist_legacy") or {}
        if dossier is not None and (archive.get("source", {}).get("protagonist_id") != protagonist_id
                                    or archive.get("request_digest") != digest):
            raise DossierConflict("档案编号已被另一份记录使用，请改用新的操作标识。")
        prior = next((row for row in current["legacy_snapshots"] if isinstance(row, dict)
                      and row.get("dossier_id") == dossier_id), None)
        if dossier is None:
            if prior is not None or replayed is not None:
                raise ValueError("这次派生的角色档案已移除。可新开一次派生。")
            if expected_revision is not None and current["revision"] != expected_revision:
                raise DossierConflict("主控档案已更新，请刷新后重新预览派生内容。")
            preview, draft, source = _build_legacy_preview(current, options, service.dossiers.protocol_baseline())
            if preview["compliance"]["red_cards"]:
                problems = "；".join(row["findings"][0]["reason"] for row in preview["compliance"]["red_cards"])
                raise ValueError(f"派生面板须先通过协议校验。{problems}")
            archive = {"kind": preview["kind"], "name": preview["name"], "dossier_id": dossier_id,
                       "title": preview["title"], "life_tier": preview["life_tier"], "level": preview["level"],
                       "soul_tier": preview["soul_tier"], "created_at": _now_iso(), "source": source,
                       "request_digest": digest}
            dossier = draft_dossier(preview["name"], dossier_id=dossier_id, tagline=preview["title"],
                                    standalone_generic=False, combat_enabled=True)
            dossier.update(formal_markdown=preview["markdown"], structured_draft=draft, protagonist_legacy=archive)
            _record_version(dossier, "从主控生涯派生角色草案", confirmed_by_user=False)
            save_dossier(dossier, dossiers_dir=dossiers_dir, new=True)
        # Write the child first. If the second atomic replace is interrupted,
        # the same operation can link the existing child without re-creating it.
        if prior is None and replayed is None:
            public_archive = {key: deepcopy(value) for key, value in archive.items() if key != "request_digest"}
            current["legacy_snapshots"].append(public_archive)
            current["revision"] += 1
            current["updated_at"] = _now_iso()
            _append_version(current, "功成归档：派生角色档案")
            _record_operation(current, op_id, digest)
            _atomic_write(path, json.dumps(current, ensure_ascii=False, indent=2).encode("utf-8"))
        else:
            public_archive = prior or {key: deepcopy(value) for key, value in archive.items() if key != "request_digest"}
    url = view_url(dossier_id, port=service.port, view="manuscript")
    return _archive_action_result(_public_protagonist(current), legacy={**public_archive, "url": url},
                                  dossier={"dossier_id": dossier_id, "name": dossier["name"], "url": url})
