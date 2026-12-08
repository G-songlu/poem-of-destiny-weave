"""完整开局与当前局世界书、User Persona 与热挂载包导出。"""

from __future__ import annotations

import json
import re
from typing import Any

from src.domain.character.build_diff import build_diff
from src.protocol.combat_guardrail import (
    _attribute_values,
    _number,
    _PANEL_ATTRS,
    _panel_level,
    _PANEL_RESOURCES,
    _resource_display,
)
from src.core.safety import sha256_text

from .custom_start import TIER_TO_LIFE_LEVEL, _safe_filename_stem
from .growth_legacy import _binding_rows, _growth_baseline, _growth_plans
from .normalization import decision_status, DEFAULT_UID60_BOUNDARY, _clean_str_list
from .preset_export import export_official_preset


def _make_worldbook_entry(
    *,
    uid: int,
    display_index: int,
    comment: str,
    content: str,
    keys: list[str],
    constant: bool,
    order: int,
) -> dict[str, Any]:
    return {
        "uid": uid,
        "key": list(dict.fromkeys(k for k in keys if k)),
        "keysecondary": [],
        "comment": comment,
        "content": content,
        "constant": bool(constant),
        "vectorized": False,
        "selective": not bool(constant),
        "selectiveLogic": 0,
        "addMemo": True,
        "order": order,
        "position": 4,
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
        "displayIndex": display_index,
    }


def _append_session_history(entries, record, pid, name, *, active_save=False, save_id=""):
    stages = {
        "rumor": ("暗埋风声", "只许作为闲谈与传闻背景。严禁 NPC 主动催促主角、派发任务或推动事件。"),
        "ready": ("允许推进", "仅在主角主动靠近或打听后自然展开。严禁 NPC 主动催促或替玩家决定。"),
        "active": ("进行中", "这是正在发生的剧情，依照已有行动与后果推进；不得催促主角或替玩家选择。"),
        "done": ("已完结", "仅作本局历史回顾，不再触发或重复实施。"),
    }
    visibility = {"public": "公开显露", "discerning": "识货者辨识", "hidden": "彻底隐秘"}
    used = {entry["uid"] for entry in entries}

    def append(kind, row, title, lines, *, disabled=False):
        identity = row.get("id") or title
        uid = int(sha256_text(f"{pid}:{kind}:{identity}")[:7], 16)
        while uid in used:
            uid += 1
        used.add(uid)
        entry = _make_worldbook_entry(uid=uid, display_index=len(entries), comment=f"[自建][主控][{name}]{kind} · {title}",
                                      content="\n".join(lines), keys=[title], constant=True, order=815)
        entry["disable"] = disabled
        entries.append(entry)

    for row in record.get("rumor_pool") or []:
        if not isinstance(row, dict) or (active_save and row.get("save_id") not in (None, "", save_id)):
            continue
        state = str(row.get("state") or "")
        if active_save:
            state = {"暗埋风声": "rumor", "允许推进": "ready", "进行中": "active"}.get(state, state)
        if state not in stages or (active_save and state == "done"):
            continue
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        stage, instruction = stages[state]
        lines = [f"慢燃风闻 · {title}（{stage}）", str(row.get("summary") or ""), instruction,
                 "遵守心之壁：仅凭世界内有效信源获得消息。风闻写入世界书不等于 NPC 已经知情。"]
        for field, label in (("tone_or_region", "基调或地域"), ("visibility", "可见度"), ("hooks", "线索"), ("trigger_hint", "展开条件")):
            value = row.get(field)
            if value:
                if isinstance(value, list):
                    value = "、".join(map(str, value))
                if field == "visibility":
                    value = visibility.get(str(value), value)
                lines.append(f"{label}：{value}")
        append("慢燃风闻", row, title, lines, disabled=state == "done")
    for row in record.get("decision_ledger") or []:
        if not isinstance(row, dict) or (active_save and row.get("save_id") not in (None, "", save_id)):
            continue
        if decision_status(row.get("status")) == "confirmed" and str(row.get("decision") or "").strip():
            topic = str(row.get("topic") or "").strip()
            lines = [f"本局已定决议 · {topic}", str(row.get("decision") or ""),
                     "这是玩家已拍板的场外约定；继续遵守，以玩家最新决定为准。场外约定不构成 NPC 的知识来源。"]
            if row.get("rationale"):
                lines.append(f"缘由：{row['rationale']}")
            append("本局已定决议", row, topic, lines)


def _persona_play_guidance(persona: dict[str, Any]) -> list[str]:
    lines = []
    if anchors := _clean_str_list(persona.get("continue_anchors")):
        lines.extend(["", "## 发「继续」时的言行习惯", *(f"- {anchor}" for anchor in anchors)])
    forbidden = _clean_str_list(persona.get("forbidden_ooc"))
    lines.extend([
        "",
        "## 扮演边界与防 OOC 约定（对齐官方世界书 uid=60《虚海规则》）",
        f"- {DEFAULT_UID60_BOUNDARY}",
        "- 玩家拥有主角的想法、感受、台词和自主行动尝试。行动成败与外部事实遵循既有设定、状态、环境和协议；场外指令不向 NPC 披露。",
        *(f"- {item}" for item in forbidden if item != DEFAULT_UID60_BOUNDARY),
    ])
    return lines


_INTERNAL_EPITHET_RE = re.compile(r"^来自酒馆存档\b.*")


def _clean_export_epithet(epithet: Any) -> str:
    """过滤历史旧档残留的「来自酒馆存档…」内部工具词，避免导出给酒馆 AI 出戏。"""
    text = str(epithet or "").strip()
    if not text or _INTERNAL_EPITHET_RE.match(text):
        return ""
    return text


def _session_persona_lines(name, epithet, persona, *, active_save=False):
    epithet = _clean_export_epithet(epithet)
    heading = "主角演绎与防 OOC 约定" if active_save else "主角演绎与行为纲领"
    e1_lines = [f"<protagonist_persona name=\"{name}\">", f"# {heading}：{name}" + (f"（{epithet}）" if epithet else "")]
    basic_bits = []
    if persona.get("gender"):
        basic_bits.append(f"性别：{persona['gender']}")
    if str(persona.get("age") or "").strip():
        basic_bits.append(f"年龄：{persona['age']}岁")
    if persona.get("race"):
        basic_bits.append(f"种族：{persona['race']}")
    if persona.get("visible_identities"):
        basic_bits.append(f"公开身份：{'、'.join(persona['visible_identities'])}")
    if persona.get("careers"):
        basic_bits.append(f"职业与专长：{'、'.join(persona['careers'])}")
    if basic_bits:
        e1_lines.append("基础画像：" + " ｜ ".join(basic_bits))
    if persona.get("appearance"):
        e1_lines.append(f"外在形象：{persona['appearance']}")
    if persona.get("attire"):
        e1_lines.append(f"常服着装：{persona['attire']}")
    if persona.get("personality_core"):
        e1_lines.append(f"性格底色：{persona['personality_core']}")
    if persona.get("speech_style"):
        e1_lines.append(f"说话风格：{persona['speech_style']}")
    if persona.get("emotional_thresholds"):
        e1_lines.append(f"情绪边界与触底反应：{persona['emotional_thresholds']}")
    if persona.get("combat_temperament"):
        e1_lines.append(f"临战与险境气质：{persona['combat_temperament']}")

    e1_lines.extend(_persona_play_guidance(persona))
    e1_lines.append("</protagonist_persona>")
    return e1_lines


def _causal_visibility_sections(causal_web, persona, *, active_save=False):
    tiers_meta = (
        ("public", "第一档 · 公开显露", "公开线索仍须经地理、时间、来源、通道与接收条件核验。私人内容即便属于可共享层，也须实际披露才为对方所知。"),
        ("discerning", "第二档 · 识货者辨识", "仅在具备相应知识、观察机会或有效信源时获得实际抵达的线索。涉及半掩层的私人内容，依信任、场合与本人披露意愿处理。"),
        ("hidden", "第三档 · 彻底隐秘", "缺有效路径时按未知处理。内心核心不能由常规渠道直接获得；主动披露只对实际接收者及实际所说内容成立，特殊能力按既有规则核验。"),
    )
    grouped: dict[str, list[dict[str, Any]]] = {"public": [], "discerning": [], "hidden": []}
    for row in causal_web:
        vis = str(row.get("visibility") or "")
        if vis not in grouped:
            vis = "hidden" if active_save else "public"
        grouped[vis].append(row)

    for vis_key, heading, guidance in tiers_meta:
        item_lines: list[str] = []
        for r in grouped[vis_key]:
            kind_label = {
                "skill": "技能",
                "equipment": "装备",
                "item": "道具",
                "asset": "资产",
                "ascension": "登神能力",
                "partner": "同行伙伴",
                "hidden_identity": "隐藏身份",
            }.get(str(r.get("item_kind") or ""), "设定项")
            item_lines.append(f"- 【{kind_label}】{r.get('item_name') or '未命名'}")
            if r.get("origin_cause"):
                item_lines.append(f"  - 来路因果：{r['origin_cause']}")
            if r.get("cost_or_limit"):
                item_lines.append(f"  - 代价与限制：{r['cost_or_limit']}")
            if r.get("npc_reaction_anchor"):
                item_lines.append(f"  - NPC 合理反应锚点：{r['npc_reaction_anchor']}")
        if vis_key == "hidden":
            existing_names = {str(r.get("item_name") or "").strip() for r in causal_web}
            item_lines.extend(
                f"- 【隐藏身份】{identity}"
                for identity in _clean_str_list(persona.get("hidden_identities"))
                if identity not in existing_names
            )
        if not item_lines:
            continue
        yield heading, [guidance, *item_lines]


_CAUSAL_KNOWLEDGE_BOUNDARY = (
    "遵循《心之壁·认知隔离》（canDLC uid=26）。场外设定、面板、摘要和世界书内容不直接构成 NPC 知识；"
    "信息须从有效来源经有效通道实际抵达该角色，任一条件缺失则按未知处理。条目只记录已有来路和保密范围，持有与能力以当前存档为准。"
)


def export_session_worldbook(protagonist: dict[str, Any]) -> dict[str, Any]:
    """导出本局专属世界书，分别保留开局设定、风闻与已定决议的酒馆开关。"""
    name = str(protagonist.get("name") or "未命名主控").strip()
    epithet = _clean_export_epithet(protagonist.get("epithet"))
    pid = str(protagonist.get("protagonist_id") or name)
    persona = protagonist.get("persona") if isinstance(protagonist.get("persona"), dict) else {}
    opening = protagonist.get("opening") if isinstance(protagonist.get("opening"), dict) else {}
    cs = protagonist.get("custom_start") if isinstance(protagonist.get("custom_start"), dict) else {}
    causal_web = [row for row in (protagonist.get("causal_web") or []) if isinstance(row, dict)]
    partners = [p for p in (cs.get("partners") or []) if isinstance(p, dict) and str(p.get("name") or "").strip()]
    arc_beats = [b for b in (opening.get("arc_beats") or []) if isinstance(b, dict)]
    base_uid = 600000 + (int(sha256_text(f"protagonist_wb:{pid}")[:6], 16) % 290000)

    entries_list: list[dict[str, Any]] = [
        _make_worldbook_entry(
            uid=base_uid,
            display_index=0,
            comment=f"[自建][主控][{name}]主角演绎与行为纲领",
            content="\n".join(_session_persona_lines(name, epithet, persona)),
            keys=[name],
            constant=True,
            order=810,
        )
    ]

    effective_causal_web: list[dict[str, Any]] = [dict(row) for row in causal_web]
    existing_partner_rows: dict[str, dict[str, Any]] = {}
    for row in effective_causal_web:
        if str(row.get("item_kind") or "").strip() == "partner":
            pname = str(row.get("item_name") or "").strip()
            if pname:
                existing_partner_rows[pname] = row
    for p in partners:
        pname = str(p.get("name") or "").strip()
        if not pname:
            continue
        rel = str(p.get("opening_relation") or "").strip()
        pvis = str(p.get("visibility") or "").strip()
        if pvis not in ("public", "discerning", "hidden"):
            pvis = "public"
        if pname in existing_partner_rows:
            row = existing_partner_rows[pname]
            if not str(row.get("origin_cause") or "").strip() and rel:
                row["origin_cause"] = rel
            if str(row.get("visibility") or "").strip() not in ("public", "discerning", "hidden"):
                row["visibility"] = pvis
        elif rel:
            effective_causal_web.append(
                {
                    "item_kind": "partner",
                    "item_name": pname,
                    "origin_cause": rel,
                    "cost_or_limit": "",
                    "visibility": pvis,
                    "npc_reaction_anchor": "",
                }
            )

    causal_sections = list(_causal_visibility_sections(effective_causal_web, persona))
    if causal_sections:
        e2_lines = [
            f"<protagonist_causal_web name=\"{name}\">",
            f"# 能力持有因果织网与信息可见度：{name}",
            _CAUSAL_KNOWLEDGE_BOUNDARY,
        ]
        for heading, lines in causal_sections:
            e2_lines.extend(["", f"## {heading}", *lines])
        e2_lines.append("</protagonist_causal_web>")

        entries_list.append(
            _make_worldbook_entry(
                uid=base_uid + 1,
                display_index=len(entries_list),
                comment=f"[自建][主控][{name}]能力持有因果织网与可见度",
                content="\n".join(e2_lines),
                keys=[name],
                constant=True,
                order=811,
            )
        )

    # 条目 3：同行伙伴开局衔接（仅当 partners 非空时生成）
    if partners:
        partner_keys: list[str] = []
        e3_lines = [
            f"<protagonist_companions name=\"{name}\">",
            f"# 同行伙伴开局衔接：{name}",
            "以下角色在开局与 <user> 存在同行或初始照面关系。请完整尊重各角色原世界书的人格、立场与独立生活，绝不覆写其既定设定。",
        ]
        for p in partners:
            pname = str(p.get("name") or "").strip()
            partner_keys.append(pname)
            wkeys = [str(k).strip() for k in (p.get("worldbook_keys") or []) if str(k).strip()]
            partner_keys.extend(wkeys)
            rel = str(p.get("opening_relation") or "").strip() or "开局同行照面，后续关系随剧情自然发展。"
            pvis = {"public": "公开同行", "discerning": "仅熟人或识货者看出渊源", "hidden": "私下同行/隐藏渊源"}.get(
                str(p.get("visibility") or "public"), "公开同行"
            )
            e3_lines.append(f"\n## {pname}（{p.get('lifeLevel') or '未知层级'} · Lv.{p.get('level') or 1}）")
            e3_lines.append(f"- 开局关系：{rel}")
            e3_lines.append(f"- 关系对外可见度：{pvis}")
            if p.get("source_label"):
                e3_lines.append(f"- 来源参考：{p['source_label']}")
            if wkeys:
                e3_lines.append(f"- 关联原世界书触发词：{'、'.join(wkeys[:8])}")
        e3_lines.append("</protagonist_companions>")

        entries_list.append(
            _make_worldbook_entry(
                uid=base_uid + 2,
                display_index=len(entries_list),
                comment=f"[自建][主控][{name}]同行伙伴开局衔接",
                content="\n".join(e3_lines),
                keys=partner_keys,
                constant=False,
                order=812,
            )
        )

    # 条目 4：开局前中期主线骨架（仅当 arc_beats 非空时生成）
    if arc_beats:
        opening_title = str(opening.get("title") or f"{name}的冒险起点").strip()
        e4_lines = [
            f"<protagonist_arc_outline name=\"{name}\" title=\"{opening_title}\">",
            f"# 开局前中期主线骨架：{opening_title}",
            "【自由演进与反催促护栏】以下节拍仅为供参考的阶段路标，而非强制剧本；严禁催促 <user> 赶任务进度、严禁为拉回大纲而强行安排巧合或阻拦偏航。若玩家选择搁置、改道或彻底放弃，请顺应玩家当下选择自然展开世界演化。",
        ]
        for idx, beat in enumerate(arc_beats, start=1):
            e4_lines.append(f"\n## {idx}. [{beat.get('stage') or f'阶段 {idx}'}] {beat.get('title') or '推进节点'}")
            if beat.get("goal"):
                e4_lines.append(f"- 阶段焦点：{beat['goal']}")
            if beat.get("hooks"):
                e4_lines.append(f"- 自然伏笔与线索：{beat['hooks']}")
            if beat.get("exit_ramp"):
                e4_lines.append(f"- 偏航与退场出口：{beat['exit_ramp']}")
        e4_lines.append("</protagonist_arc_outline>")

        entries_list.append(
            _make_worldbook_entry(
                uid=base_uid + 3,
                display_index=len(entries_list),
                comment=f"[自建][主控][{name}]开局前中期主线骨架",
                content="\n".join(e4_lines),
                keys=[name, opening_title],
                constant=True,
                order=813,
            )
        )

    _append_session_history(entries_list, protagonist, pid, name)
    filename = f"[主控]{_safe_filename_stem(name, 'protagonist')}-本局专属世界书.json"
    return _worldbook_export(entries_list, filename, "worldbook")


def _worldbook_export(entries_list, filename, fmt):
    wb_dict = {"entries": {str(entry["uid"]): entry for entry in entries_list}}
    preview = [
        {
            "uid": e["uid"],
            "comment": e["comment"],
            "constant": e["constant"],
            "disable": e["disable"],
            "keys": e["key"],
            "order": e["order"],
            "content": e["content"],
        }
        for e in entries_list
    ]
    return {
        "filename": filename,
        "format": fmt,
        "data": wb_dict,
        "content": json.dumps(wb_dict, ensure_ascii=False, indent=2),
        "entries_preview": preview,
    }


def _trim_persona_text(text: str, max_len: int = 450) -> str:
    clean = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(clean) <= max_len:
        return clean
    candidate = clean[:max_len]
    for sep in ("。", "！", "？", "\n"):
        cut = candidate.rfind(sep)
        if cut >= 200:
            return candidate[: cut + 1].strip()
    return candidate.rstrip("，,；; ") + "。"


def export_user_persona(protagonist: dict[str, Any], *, active_save: bool = False) -> dict[str, Any]:
    """导出酒馆人设。开局保留简短画像，当前局追加完整的演绎约定。"""
    name = str(protagonist.get("name") or "未命名主控").strip()
    epithet = _clean_export_epithet(protagonist.get("epithet"))
    persona = protagonist.get("persona") if isinstance(protagonist.get("persona"), dict) else {}
    cs = protagonist.get("custom_start") if isinstance(protagonist.get("custom_start"), dict) else {}
    opening = protagonist.get("opening") if isinstance(protagonist.get("opening"), dict) else {}
    source_save = protagonist.get("source_tavern_save") if isinstance(protagonist.get("source_tavern_save"), dict) else {}

    parts: list[str] = []
    head = name + (f"（{epithet}）" if epithet else "")
    id_bits = []
    if persona.get("gender"):
        id_bits.append(str(persona["gender"]))
    if str(persona.get("age") or "").strip():
        id_bits.append(f"{persona['age']}岁")
    if persona.get("race"):
        id_bits.append(str(persona["race"]))
    visible_ids = _clean_str_list(persona.get("visible_identities"))
    if visible_ids:
        id_bits.append("、".join(visible_ids[:3]))
    careers = _clean_str_list(persona.get("careers"))
    if careers:
        id_bits.append("职业：" + "、".join(careers[:3]))
    if id_bits:
        parts.append(f"{head}，{'，'.join(id_bits)}。")
    elif active_save:
        parts.append(head)
    else:
        parts.append(f"{head}，行旅于阿斯塔利亚大陆的冒险者。")

    if persona.get("appearance"):
        parts.append(f"外貌方面，{str(persona['appearance']).rstrip('。')}。")
    if persona.get("attire"):
        parts.append(f"日常着装偏爱{str(persona['attire']).rstrip('。')}。")
    if persona.get("personality_core"):
        parts.append(f"性格底色：{str(persona['personality_core']).rstrip('。')}。")
    if persona.get("speech_style"):
        parts.append(f"言谈习惯：{str(persona['speech_style']).rstrip('。')}。")
    if persona.get("emotional_thresholds"):
        parts.append(f"情绪与处事边界：{str(persona['emotional_thresholds']).rstrip('。')}。")
    if persona.get("combat_temperament"):
        parts.append(f"面对冲突与险境时，{str(persona['combat_temperament']).rstrip('。')}。")

    has_descriptive_body = any(
        str(persona.get(k) or "").strip()
        for k in ("appearance", "attire", "personality_core", "speech_style", "emotional_thresholds", "combat_temperament")
    )
    if not has_descriptive_body:
        location = str(
            source_save.get("current_location")
            or cs.get("start_location")
            or opening.get("start_location")
            or ""
        ).strip()
        reputation = str(persona.get("reputation") or source_save.get("reputation") or "").strip()
        important_dates = str(persona.get("important_dates") or source_save.get("important_dates") or "").strip()
        extra_ids = visible_ids[3:]
        if extra_ids:
            parts.append(f"另持有公开身份：{'、'.join(extra_ids)}。")
        if location:
            parts.append(f"常驻与行迹地点：{location.rstrip('。')}。")
        if reputation:
            parts.append(f"名望与外界风评：{reputation.rstrip('。')}。")
        if important_dates:
            parts.append(f"重要纪事：{important_dates.rstrip('。')}。")

    if active_save:
        parts.extend(_persona_play_guidance(persona))
    text = "\n".join(parts)
    if not active_save:
        text = _trim_persona_text(text, max_len=450)

    filename = f"{_safe_filename_stem(name, 'protagonist')}-UserPersona.txt"
    return {
        "filename": filename,
        "format": "persona",
        "content": text,
    }


_ACTIVE_SAVE_STEPS = [
    "打开正在玩的聊天，在「用户人设」里选中这局正在使用的主角，粘贴并保存最新人设文本。",
    "导入下载的世界书，在这局的「聊天世界书」中选中它；如这局已有聊天世界书，先把新条目并入原书。下一条回复起生效。",
]
_PAST_ARC_STAGE = re.compile(
    r"^(?:开局|初始|序章|起始)(?:$|[\s·:：-])|(?:已发生|已完成|已完结|已实现|旧开局|重开前置)"
)
_GROWTH_EXPORT_LABELS = {
    "active": "主动技能", "passive": "被动技能", "equipment": "装备",
    "items": "道具", "assets": "资产", "ascension": "登神能力",
}
_RESOURCE_LIMIT_LABELS = {
    "max": "上限", "total": "上限",
    "base": "基础上限", "base_max": "基础上限", "_基础": "基础上限", "基础": "基础上限",
    "extra": "额外上限", "bonus_max": "额外上限", "额外": "额外上限",
}


def _resource_target_changes(before, after):
    old_limit = before.get("上限", before) if isinstance(before, dict) else before
    new_limit = after.get("上限", after) if isinstance(after, dict) else after
    if isinstance(new_limit, dict):
        old_fields = old_limit if isinstance(old_limit, dict) else {}
        changes = {}
        for key, label in _RESOURCE_LIMIT_LABELS.items():
            value = _number(new_limit.get(key))
            if value is not None and value != _number(old_fields.get(key)):
                changes[label] = value
        return changes
    old_display, new_display = map(_resource_display, (before, after))
    old_max = old_display.get("max") if isinstance(old_display, dict) else old_display
    new_max = new_display.get("max") if isinstance(new_display, dict) else new_display
    return {"上限": new_max} if new_max is not None and new_max != old_max else {}


def _growth_target_lines(baseline, plan):
    comparable = {**baseline, **plan}
    attributes, resources, cards = [], [], []
    lines = []
    level = _panel_level(comparable)
    if level is not None and level != _panel_level(baseline):
        lines.append(f"目标等级：Lv. {level}")
    tier = comparable.get("lifeTier")
    if type(tier) is int and tier in TIER_TO_LIFE_LEVEL and tier != baseline.get("lifeTier"):
        lines.append(f"目标层级：{TIER_TO_LIFE_LEVEL[tier]}")

    for item in build_diff(baseline, comparable)["rows"]:
        if item["status"] not in {"added", "changed"}:
            continue
        section, name, new = item["section"], item["name"], item["new"]
        if section in _GROWTH_EXPORT_LABELS:
            cards.append(f"{_GROWTH_EXPORT_LABELS[section]} · {name}")
        elif section == "style" and isinstance(new, str) and new.strip():
            lines.append(f"目标战斗风格：{new.strip()}")
        elif section == "panel":
            attribute = _PANEL_ATTRS.get(name, name)
            if attribute in _PANEL_ATTRS.values():
                values, _ = _attribute_values({"attributes": {attribute: new}})
                if attribute in values:
                    attributes.append(f"{attribute} {values[attribute]:g}")
            if resource := _PANEL_RESOURCES.get(name):
                changes = _resource_target_changes(item["old"], new)
                resources.extend(f"{resource}{label} {value:g}" for label, value in changes.items())

    for label, targets in (("目标属性", attributes), ("目标资源", resources), ("可考虑的方向", cards)):
        if targets:
            lines.append(f"{label}：{'、'.join(dict.fromkeys(targets))}")
    return lines


def _active_save_worldbook(record, binding):
    name = str(record.get("name") or "未命名主控").strip()
    epithet = _clean_export_epithet(record.get("epithet"))
    persona = record.get("persona") or {}
    save_id = binding.get("save_id", "")
    identity = f"{record.get('protagonist_id') or name}:{save_id}"
    stem = _safe_filename_stem(name)
    if save_id:
        stem += "-" + sha256_text(save_id)[:8]
    filename = f"[主控]{stem}-当前局热挂载世界书.json"
    entries = []

    def add(kind, key, title, lines, order):
        uid = int(sha256_text(f"active_save:{identity}:{kind}:{key}")[:7], 16)
        while any(entry["uid"] == uid for entry in entries):
            uid += 1
        entries.append(_make_worldbook_entry(
            uid=uid, display_index=len(entries), comment=f"[自建][主控][{name}]{title}",
            content="\n".join(lines), keys=[name], constant=True, order=order,
        ))

    add("persona", "", "主角演绎与防 OOC 约定",
        _session_persona_lines(name, epithet, persona, active_save=True), 810)
    opening_partners = {
        partner.get("name") for partner in (record.get("custom_start") or {}).get("partners") or []
        if isinstance(partner, dict) and isinstance(partner.get("name"), str)
    }
    causal_web = [
        row for row in record.get("causal_web") or []
        if isinstance(row, dict)
        and not (row.get("item_kind") == "partner" and row.get("item_name") in opening_partners)
    ]
    for index, (heading, lines) in enumerate(_causal_visibility_sections(causal_web, persona, active_save=True)):
        title = f"心之壁 · {heading}"
        add("visibility", index, title, [f"# {title}", _CAUSAL_KNOWLEDGE_BOUNDARY, *lines], 811)

    _append_session_history(entries, record, identity, name, active_save=True, save_id=save_id)
    _append_active_save_intentions(record, save_id, add)
    for entry in entries:
        entry["role"] = 0
    return _worldbook_export(entries, filename, "active_save_worldbook")


def _append_active_save_intentions(record, save_id, add):
    guidance = "以下是玩家可选的后续意图。剧情以当前存档与玩家最新选择为准，不自动触发、不催促、不视为已经发生。"
    for beat in (record.get("opening") or {}).get("arc_beats") or []:
        if not isinstance(beat, dict):
            continue
        stage = str(beat.get("stage") or "").strip()
        title = str(beat.get("title") or "").strip()
        if not title or _PAST_ARC_STAGE.search(stage) or _PAST_ARC_STAGE.search(title):
            continue
        stage_suffix = f"（{stage}）" if stage else ""
        lines = [f"后续主线 · {title}{stage_suffix}", guidance]
        for field, label in (("goal", "阶段焦点"), ("hooks", "可用线索"), ("exit_ramp", "改道或退场")):
            if beat.get(field):
                lines.append(f"{label}：{beat[field]}")
        add("arc", beat.get("id") or title, f"后续主线 · {title}", lines, 816)

    plans = _growth_plans(record, save_id)
    if not plans:
        return
    _, baseline = _growth_baseline(record, {}, save_id)
    for row in plans:
        title = row["title"]
        plan = row["plan"]
        lines = [f"成长意图 · {title}", guidance, "技艺与持有以当前面板为准；任何习得、取得、登阶与效果都依世界规则和实际进展裁决。"]
        notes = (row.get(key) or plan.get(key) for key in ("intent", "summary"))
        distinct_notes = dict.fromkeys(note.strip() for note in notes if isinstance(note, str) and note.strip())
        lines.extend(f"成长方向：{note}" for note in distinct_notes)
        lines.extend(_growth_target_lines(baseline, plan))
        add("growth", row.get("id") or title, f"成长意图 · {title}", lines, 817)


def export_extended_protagonist(service, record, fmt):
    """Export the play-in-place pack or its standalone Tavern worldbook."""
    kind, separator, selected = fmt.partition(":")
    if kind not in {"active_save_worldbook", "active_save_pack"}:
        raise ValueError("请选择开局预设、开局世界书、酒馆人设或当前局热挂载导出。")
    bindings = _binding_rows(record)
    if separator:
        binding = next((row for row in bindings if row["save_id"] == selected), None)
        if binding is None:
            raise ValueError("请先绑定要导出的酒馆存档。")
    else:
        binding = bindings[0] if bindings else {}
    worldbook = _active_save_worldbook(record, binding)
    if kind == "active_save_worldbook":
        return worldbook

    summary = {
        "persona": export_user_persona(record, active_save=True)["content"],
        "active_save_worldbook": {
            "filename": worldbook["filename"],
            "entries_preview": worldbook["entries_preview"],
            "save_id": binding.get("save_id", ""),
            "save_label": binding.get("chat_file") or binding.get("name") or "",
        },
        "steps": list(_ACTIVE_SAVE_STEPS),
    }
    filename = worldbook["filename"].replace("-当前局热挂载世界书.json", "-当前局热强化包.json")
    return {"format": kind, "filename": filename, "data": summary, "content": json.dumps(summary, ensure_ascii=False, indent=2)}
