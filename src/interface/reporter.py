"""V2 报告生成器：核心对照角色+ 全量扩展总览。"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from src.core.db import DEFAULT_DB_PATH, get_connection
from src.core.safety import PROJECT_ROOT, safe_write_json, safe_write_text

REPORTS_DIR = PROJECT_ROOT / "data" / "reports"

BENCHMARK_UIDS = [118483, 682957, 611340, 2, 8]
PILOT_PROJECT_IDS = {
    "585ced49-ddcb-4358-bd50-c64085be8021",  # （11.20 小更）魔王.阿尔娜
    "4685ca9b-4968-443f-9cad-38d838cf429f",  # （11.21，大更）《龙姬扩展》
}
PILOT_EXTRA_UIDS = {2, 8}  # 本地对照条目

CLASS_LABELS = {
    "allowed_exception": "合法例外 / 必须保留的创意设计",
    "design_feature": "必须保留的角色特色与代价",
    "protocol_violation": "明确违背战斗协议的硬伤（建议第1步先改）",
    "balance_or_loop_risk": "影响战斗交互的规则特权 / 供能闭环 / 数值风险",
    "needs_user_tradeoff": "跑团执行难度与玩家设计取舍",
}

STEP_LABELS = {
    1: "第1步·修结算规则",
    2: "第2步·明时机与时长",
    3: "第3步·补次数与层数上限",
    4: "第4步·调资源与行动成本",
    5: "第5步·开反制与解除出口",
    6: "第6步·微调数值",
    7: "第7步·架构取舍",
}


def generate_reports(pilot_only: bool = False, db_path: Path | None = None) -> dict[str, Path]:
    conn = get_connection(db_path or DEFAULT_DB_PATH)
    try:
        projects = {r["project_id"]: dict(r) for r in conn.execute("SELECT * FROM projects")}
        entries = [dict(r) for r in conn.execute("SELECT * FROM entries ORDER BY uid")]
        abilities = [dict(r) for r in conn.execute("SELECT * FROM abilities")]
        findings = [dict(r) for r in conn.execute("SELECT * FROM findings ORDER BY priority_step, severity, uid")]
        events = [dict(r) for r in conn.execute("SELECT * FROM event_hooks ORDER BY uid")]
    finally:
        conn.close()

    # 1. 全量汇总报告
    sev_total = defaultdict(int)
    by_proj_sev: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for f in findings:
        sev_total[f["severity"]] += 1
        by_proj_sev[f["project_id"]][f["severity"]] += 1

    full_lines = [
        "# 命定织谱 · DLC 全量兼容审查总览",
        "",
        f"- 扫描条目总数：**{len(entries)}** 条（共提取战斗技能/装备/登神能力 **{len(abilities)}** 项，事件链 **{len(events)}** 条）",
        f"- 统计：P0 协议冲突 **{sev_total['P0']}** 条 | P1 机制/数值/LLM负担 **{sev_total['P1']}** 条 | P2 闭环/黑洞 **{sev_total['P2']}** 条 | P3 保留特色/合法例外 **{sev_total['P3']}** 条",
        "",
        "| 扩展包 / 渠道 | 条目数 | P0 冲突 | P1 风险 | P2 闭环/黑洞 | P3 保留/提示 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for pid, pinfo in sorted(projects.items(), key=lambda x: -x[1]["entry_count"]):
        ps = by_proj_sev[pid]
        full_lines.append(
            f"| {pinfo['display_name']} | {pinfo['entry_count']} | {ps['P0']} | {ps['P1']} | {ps['P2']} | {ps['P3']} |"
        )

    full_path = REPORTS_DIR / "full_dlc_summary.md"
    safe_write_text(full_path, "\n".join(full_lines) + "\n")

    # 2. 五位核心对照角色 + 首批两套扩展明细
    by_uid_entry = {int(e["uid"]): e for e in entries}
    f_by_uid: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for f in findings:
        f_by_uid[int(f["uid"])].append(f)
    ab_by_uid: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for a in abilities:
        ab_by_uid[int(a["uid"])].append(a)

    p_lines = [
        "# 命定织谱 · 体检报告（五大核心角色与两套扩展）",
        "",
        "> **核心原则**：保留创意，约束强度，尊重位阶，保证交互，隔离修改，继承更新。",
        "> 本报告采用同一把公平标尺同时体检第三方扩展角色与本地自建 OC。",
        "",
        "## 一、五大核心对照角色（同尺公平体检）",
        "",
    ]

    def _append_entry_block(e: dict[str, Any]) -> None:
        uid = int(e["uid"])
        ufs = f_by_uid.get(uid, [])
        ab_cnt = len(ab_by_uid.get(uid, []))
        tag_dis = "（当前在酒馆里已关闭）" if e["disable"] else ""
        tier_txt = f"第{e['life_tier']}层级 Lv.{e['life_level'] or '?'}" if e["life_tier"] else e["entry_type"]
        p_lines.append(f"### `{uid}` {e['character_name'] or e['comment']} — {tier_txt}（已提取 {ab_cnt} 项能力）{tag_dis}")
        if not ufs:
            p_lines.append("- 在当前标尺下未发现明显的协议违规、供能闭环或阻断交互的问题。")
            p_lines.append("")
            return
        for cls_key in ("allowed_exception", "design_feature", "protocol_violation", "balance_or_loop_risk", "needs_user_tradeoff"):
            clist = [x for x in ufs if x["classification"] == cls_key]
            if not clist:
                continue
            p_lines.append(f"- **{CLASS_LABELS[cls_key]}**")
            for item in clist:
                ab_tag = f"【{item['ability_name']}】" if item["ability_name"] else ""
                step_tag = STEP_LABELS.get(int(item.get("priority_step", 6)), "")
                p_lines.append(
                    f"  - `[{item['severity']} · {step_tag}]` {ab_tag}{item['title']}：{item['detail']}  \n"
                    f"    ↳ *微调建议*：{item['suggested_direction']}"
                )
        p_lines.append("")

    for buid in BENCHMARK_UIDS:
        if buid in by_uid_entry:
            _append_entry_block(by_uid_entry[buid])

    p_lines.append("## 二、两套扩展其余角色与事件")
    p_lines.append("")
    other_pilot = [
        e for e in entries
        if (e["project_id"] in PILOT_PROJECT_IDS or int(e["uid"]) in PILOT_EXTRA_UIDS)
        and int(e["uid"]) not in set(BENCHMARK_UIDS)
    ]
    for e in other_pilot:
        _append_entry_block(e)

    pilot_md_path = REPORTS_DIR / "pilot_arna_dragon_report.md"
    safe_write_text(pilot_md_path, "\n".join(p_lines) + "\n")

    pilot_entries = [e for e in entries if e["project_id"] in PILOT_PROJECT_IDS or int(e["uid"]) in PILOT_EXTRA_UIDS]
    pilot_uids = {int(e["uid"]) for e in pilot_entries}
    bundle = {
        "entries": [
            {
                "uid": e["uid"],
                "comment": e["comment"],
                "character_name": e["character_name"],
                "life_tier": e["life_tier"],
                "life_level": e["life_level"],
                "lore_max_tier": e.get("lore_max_tier"),
                "has_seal_bg": bool(e.get("has_seal_bg", 0)),
            }
            for e in pilot_entries
        ],
        "abilities": [
            {
                "uid": a["uid"],
                "character_name": a["character_name"],
                "obj_kind": a["obj_kind"],
                "power_subtype": a["power_subtype"],
                "ability_name": a["ability_name"],
                "quality": a["quality"],
                "action_type": a["action_type"],
                "cost_text": a["cost_text"],
            }
            for a in abilities
            if int(a["uid"]) in pilot_uids
        ],
        "findings": [f for f in findings if int(f["uid"]) in pilot_uids],
    }
    bundle_path = REPORTS_DIR / "pilot_arna_dragon_review_bundle.json"
    safe_write_json(bundle_path, bundle)

    return {
        "full_summary": full_path,
        "pilot_report": pilot_md_path,
        "pilot_bundle": bundle_path,
    }
