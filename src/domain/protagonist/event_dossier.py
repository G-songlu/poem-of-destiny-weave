"""从主控开局与叙事节拍派生独立事件档案。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.domain.dossier.dossier_workflow import view_url
from src.domain.event.event_builder import generate_safe_event_ejs, sanitize_event_graph_ir
from src.core.safety import sha256_text

from .store import update_protagonist


# ==================== 一键派生开局关联事件档案 ====================


def spawn_event_dossier(
    service: Any,
    protagonist: dict[str, Any],
    *,
    protagonists_dir: Path | None = None,
    expected_revision: int | None = None,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """将主控开局设定与前中期节奏节拍派生为标准 EventGraphIR 事件档案，并回写 linked_event_dossier_id。"""
    pid = str(protagonist.get("protagonist_id") or "").strip()
    if not pid:
        raise ValueError("主控档案缺少 protagonist_id。")
    name = str(protagonist.get("name") or "未命名主控").strip()
    opening = protagonist.get("opening") if isinstance(protagonist.get("opening"), dict) else {}
    cs = protagonist.get("custom_start") if isinstance(protagonist.get("custom_start"), dict) else {}

    event_title = str(opening.get("title") or "").strip() or f"{name}的开局事件链"
    greeting = str(opening.get("greeting_text") or "").strip()
    companion_hooks = str(opening.get("companion_hooks") or "").strip()
    arc_beats = [b for b in (opening.get("arc_beats") or []) if isinstance(b, dict)]
    start_location = str(cs.get("start_location") or "").strip()
    partners = [p for p in (cs.get("partners") or []) if isinstance(p, dict) and str(p.get("name") or "").strip()]

    # 提取地点尾段用于延迟门控（如 “...-雾晶港” -> “雾晶港”）
    loc_tail = start_location.split("-")[-1].strip() if start_location else ""
    gate_conditions: list[dict[str, str]] = []
    if loc_tail:
        gate_conditions.append(
            {
                "kind": "location",
                "target_path": "stat_data.世界.地点",
                "operator": "includes",
                "value": loc_tail,
                "raw_expr": "",
            }
        )
    gate_conditions.append(
        {
            "kind": "keyword",
            "target_path": "",
            "operator": "includes",
            "value": event_title,
            "raw_expr": "",
        }
    )

    actors = []
    for idx, p in enumerate(partners, start=1):
        pname = str(p.get("name") or "").strip()
        actors.append(
            {
                "id": f"actor_{idx}",
                "name": pname,
                "role": "开局同行伙伴",
                "short_motive": str(p.get("opening_relation") or "随同主控展开初期行动").strip(),
                "long_motive": str(p.get("backgroundInfo") or "延续自身既有履历与目标").strip()[:160],
                "true_thought": str(p.get("comment") or "").strip()[:120],
                "absent_route": "若玩家暂时分头行动，按其原有身份与生活轨迹自行活动。",
            }
        )

    nodes: list[dict[str, Any]] = [
        {
            "id": "node_entry",
            "kind": "entry",
            "title": f"开场：{event_title}",
            "cue": f"起始地点：{start_location or '由开场场景确立'}",
            "fact": (greeting[:240] if greeting else f"{name}在当前地点正式踏入主线开场。"),
            "outcome": "玩家可自由决定是否介入、延后或另辟蹊径。",
            "exit_ramp": "暂不介入，保持行动自由并转向其他探索。",
            "text": greeting or f"{name}的开场情境确立。",
            "condition": "",
            "signal_emit": "",
            "pos": {"x": 80, "y": 80},
        }
    ]

    if arc_beats:
        for idx, beat in enumerate(arc_beats, start=1):
            btitle = str(beat.get("title") or f"阶段节拍 {idx}").strip()
            bstage = str(beat.get("stage") or f"阶段 {idx}").strip()
            ramp = str(beat.get("exit_ramp") or "允许玩家随时改道、搁置或另行收束。").strip()
            nodes.append(
                {
                    "id": f"beat_{idx}",
                    "kind": "checkpoint",
                    "title": f"{bstage} · {btitle}",
                    "cue": str(beat.get("hooks") or f"随前序线索自然触发（{bstage}）").strip(),
                    "fact": str(beat.get("goal") or btitle).strip(),
                    "outcome": ramp,
                    "exit_ramp": ramp,
                    "text": str(beat.get("goal") or "").strip(),
                    "condition": "",
                    "signal_emit": f"beat_{idx}_reached",
                    "pos": {"x": 80 + (idx % 3) * 280, "y": 80 + (idx // 3) * 180},
                }
            )
    else:
        default_ramp = "玩家可随时改道、搁置或另行收束，不锁死主线。"
        nodes.append(
            {
                "id": "beat_1",
                "kind": "checkpoint",
                "title": "初段线索展开",
                "cue": companion_hooks or f"围绕「{event_title}」在当地浮现的初步变故",
                "fact": f"围绕「{event_title}」的局势开始显现，各方势力与知情者各自行动。",
                "outcome": "玩家可主动追查、借力同行伙伴、置身事外或改写当前局势。",
                "exit_ramp": default_ramp,
                "text": companion_hooks or greeting[:240],
                "condition": "",
                "signal_emit": "opening_hook_triggered",
                "pos": {"x": 360, "y": 80},
            }
        )

    end_idx = len(nodes)
    nodes.append(
        {
            "id": "node_end",
            "kind": "end",
            "title": "阶段收束与自由延展",
            "cue": "本阶段关键悬念落地或玩家主动转向新目的地",
            "fact": "记录本阶段结果并向后续章节移交余波。",
            "outcome": "开启下一阶段自由冒险。",
            "text": "无论采取介入、妥协或偏航策略，世界都将依据玩家真实抉择沉淀后续回响。",
            "condition": "",
            "signal_emit": "",
            "pos": {"x": 80 + (end_idx % 3) * 280, "y": 80 + (end_idx // 3) * 180},
        }
    )

    edges: list[dict[str, Any]] = []
    for i in range(len(nodes) - 1):
        src_node = nodes[i]
        dst_node = nodes[i + 1]
        is_last = i + 1 == len(nodes) - 1
        edge: dict[str, Any] = {
            "id": f"edge_{i + 1}",
            "from": src_node["id"],
            "to": dst_node["id"],
            "kind": "exit" if is_last else "advance",
            "label": f"收束至：{dst_node['title']}" if is_last else f"推进至：{dst_node['title']}",
            "exit_condition": "",
        }
        if src_node.get("signal_emit"):
            edge["signal_wait"] = src_node["signal_emit"]
        edges.append(edge)

    keys = list(
        dict.fromkeys(
            k
            for k in (event_title, loc_tail, name, *(str(p.get("name") or "").strip() for p in partners))
            if k
        )
    )

    raw_ir = {
        "title": event_title,
        "slug": f"pro_{pid[-8:]}",
        "comment": f"[自建][事件]{event_title}",
        "keys": keys,
        "paradigm": "story_collection",
        "namespace": "stat_data.事件.信号",
        "tone": "西幻写实、高自由度、允许随时偏航",
        "lazy_gate": {
            "enabled": True,
            "logic": "OR",
            "conditions": gate_conditions,
        },
        "story_meta": {
            "entry_scene": greeting[:600] or f"起始于 {start_location or '阿斯塔利亚大陆'} 的开场情境。",
            "absent_if_line": "若玩家未主动介入，相关线索与人物仍按各自既定动机自然推进，绝不强行锁死在原地等待。",
            "freedom_boundary": "玩家拥有完全行动自由，可随时介入、延迟、改道或彻底放弃；严禁为拉回大纲强行催促。",
            "stakes": companion_hooks[:300] or (str(arc_beats[0].get("goal") or "") if arc_beats else f"围绕「{event_title}」展开的开局变局。"),
            "extra_rules": "派生自主控档案，请结合主控专属世界书中的《心之壁》可见度规则推进。",
            "actors": actors,
        },
        "nodes": nodes,
        "edges": edges,
    }
    event_graph = sanitize_event_graph_ir(raw_ir)
    rendered_ejs = generate_safe_event_ejs(event_graph)

    # 在 service.dossiers 中创建或更新关联事件档案
    existing_did = str(opening.get("linked_event_dossier_id") or "").strip()
    target_did = ""
    current_rev = 0
    if existing_did:
        try:
            ctx = service.dossiers.context(existing_did, "main")
            target_did = ctx["dossier_id"]
            current_rev = int(ctx["revision"])
        except (FileNotFoundError, ValueError):
            target_did = ""

    op_seed = str(operation_id or f"spawn_{pid}_{sha256_text(rendered_ejs)[:10]}")
    if not target_did:
        opened = service.dossiers.open(
            {
                "name": event_title,
                "tagline": f"主控「{name}」的开局关联事件链",
                "expectedRevision": 0,
                "operationId": f"{op_seed}_open",
            }
        )
        target_did = opened["dossierId"]
        current_rev = int(opened["revision"])

    service.dossiers.change(
        {
            "dossierId": target_did,
            "branchId": "main",
            "expectedRevision": current_rev,
            "operationId": f"{op_seed}_revise",
            "action": "revise",
            "data": {
                "eventGraph": event_graph,
                "entry": {
                    "comment": event_graph["comment"],
                    "key": event_graph["keys"],
                    "content": rendered_ejs,
                },
                "reason": f"由主控档案「{name}」同步生成开局关联事件",
                "userQuote": f"为主控「{name}」派生开局关联事件《{event_title}》",
            },
        },
        origin="chat",
    )

    updated_protagonist = update_protagonist(
        pid,
        {"opening": {"linked_event_dossier_id": target_did}},
        reason=f"绑定开局关联事件档案：{event_title}",
        expected_revision=expected_revision,
        operation_id=f"{op_seed}_link" if operation_id else None,
        protagonists_dir=protagonists_dir,
    )

    return {
        "protagonist": updated_protagonist,
        "eventDossierId": target_did,
        "eventTitle": event_title,
        "eventViewURL": view_url(target_did, port=service.port, view="graph"),
        "eventGraph": event_graph,
    }
