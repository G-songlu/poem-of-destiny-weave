"""事件工作台构造、无损 IR 提取、延迟门控生成与图论静态体检模块（M4）。

支持：
1. 统一 EventGraphIR v2.0（故事集自由演化 + 多分支/回环/信号流拓扑图 + RawOpaqueBlock 源码保底）；
2. 从真实 DLC 世界书条目无损提取 `<event>` / `<checkPoint>` 精确 Span 映射；
3. 生成严格遵循 `官方世界书` `uid=540` 与 `uid=6` 的安全事件 EJS（延迟门控 0 上下文占用、合法 JSON Patch、无脚本宏）；
4. 确定性图论体检（不可达节点、无退出条件死循环、信号孤岛、未门控大事件）；
5. 纯静态零执行三态省流预览与单条目世界书导出。
"""

from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path
from typing import Any

from src.core.db import DEFAULT_DB_PATH
from src.core.worldbook_lookup import load_entry_record
from src.core.safety import sha256_text
from src.core.scanner import invoke_node_ejs_parser

PARADIGMS = ("story_collection", "signal_flow", "phase_machine", "hybrid")
NODE_KINDS = ("entry", "scene", "checkpoint", "condition", "branch", "parallel", "end", "opaque_block")
EDGE_KINDS = ("advance", "branch", "loop_back", "parallel_fork", "signal_emit", "exit")
GATE_COND_KINDS = ("time", "location", "item", "npc_present", "signal", "stat_expr", "keyword", "custom_js")
SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_]")


def _strip_script_hazards(text: Any) -> str:
    s = str(text or "")
    s = s.replace("<%", "").replace("%>", "").replace("{{", "").replace("}}", "")
    return s.strip()


def _sanitize_slug(raw: Any, seed: str = "") -> str:
    s = SAFE_SLUG_RE.sub("_", str(raw or "").strip()).strip("_")
    if not s:
        s = "evt_" + (sha256_text(seed)[:8] if seed else "custom")
    if s[0].isdigit():
        s = "e_" + s
    return s[:48]


def _normalize_tags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    elif isinstance(raw, str):
        items = [x.strip() for x in raw.replace("，", ",").split(",")]
    else:
        items = []
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        clean = _strip_script_hazards(it)
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _sanitize_signal_field(raw: Any) -> str | list[str]:
    """清洗信号字段：保留字符串或非空去重字符串列表。"""
    if isinstance(raw, list):
        out: list[str] = []
        seen: set[str] = set()
        for item in raw:
            clean = _strip_script_hazards(item)
            if clean and clean not in seen:
                seen.add(clean)
                out.append(clean)
        return out
    if isinstance(raw, str):
        return _strip_script_hazards(raw)
    return ""


def _signal_values(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [s for s in (_strip_script_hazards(x) for x in raw) if s]
    if isinstance(raw, str):
        clean = _strip_script_hazards(raw)
        return [clean] if clean else []
    return []


def _sanitize_scalar_or_value(val: Any, depth: int = 0) -> Any:
    if depth > 12:
        return ""
    if val is None or isinstance(val, (bool, int, float)):
        return val
    if isinstance(val, str):
        return _strip_script_hazards(val)
    if isinstance(val, list):
        return [_sanitize_scalar_or_value(item, depth + 1) for item in val]
    if isinstance(val, dict):
        return {
            ck: _sanitize_scalar_or_value(v, depth + 1)
            for k, v in val.items()
            if (ck := _strip_script_hazards(k))
        }
    return _strip_script_hazards(str(val))


def _sanitize_condition_item(cond: Any, depth: int = 0) -> Any:
    """递归清洗字符串、叶子条件对象或复合 AND/OR/not 条件对象。"""
    if depth > 16 or cond is None:
        return ""
    if isinstance(cond, bool):
        return cond
    if isinstance(cond, str):
        return _strip_script_hazards(cond)
    if not isinstance(cond, dict):
        return ""
    if "not" in cond:
        return {"not": _sanitize_condition_item(cond["not"], depth + 1)}
    if "conditions" in cond and isinstance(cond["conditions"], list):
        logic = "OR" if str(cond.get("logic") or "AND").upper() == "OR" else "AND"
        subs = [
            sub
            for item in cond["conditions"]
            if (sub := _sanitize_condition_item(item, depth + 1)) not in ("", None)
        ]
        return {"logic": logic, "conditions": subs}
    out: dict[str, Any] = {}
    if cond.get("kind") is not None:
        ckind = str(cond.get("kind") or "").strip()
        out["kind"] = ckind if ckind in GATE_COND_KINDS else "custom_js"
    if cond.get("target_path") is not None:
        out["target_path"] = _strip_script_hazards(cond.get("target_path"))
    if cond.get("path") is not None:
        out["path"] = _strip_script_hazards(cond.get("path"))
    if cond.get("operator") is not None:
        out["operator"] = _strip_script_hazards(cond.get("operator"))
    elif cond.get("op") is not None:
        out["operator"] = _strip_script_hazards(cond.get("op"))
    if "value" in cond:
        out["value"] = _sanitize_scalar_or_value(cond.get("value"))
    if cond.get("raw_expr") is not None:
        out["raw_expr"] = _strip_script_hazards(cond.get("raw_expr"))
    if cond.get("label") is not None:
        out["label"] = _strip_script_hazards(cond.get("label"))
    return out


def _sanitize_writes_dict(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in raw.items():
        clean_k = _strip_script_hazards(k)
        if not clean_k:
            continue
        out[clean_k] = _sanitize_scalar_or_value(v)
    return out


def _namespace_to_json_pointer(path: str, *, append: bool = False) -> str:
    """将 stat_data.事件.信号 等路径安全转为合法 RFC 6901 JSON Pointer。"""
    clean = _strip_script_hazards(path)
    if clean.startswith("/"):
        segs = [s.strip() for s in clean.lstrip("/").split("/") if s.strip() and s.strip() != "-"]
    else:
        if clean.startswith("stat_data."):
            clean = clean[len("stat_data."):]
        segs = [s.strip() for s in clean.split(".") if s.strip()]
    if not segs:
        segs = ["事件", "信号"]
    escaped = [s.replace("~", "~0").replace("/", "~1") for s in segs]
    return "/" + "/".join(escaped) + ("/-" if append else "")


def extract_json_object_from_text(raw_text: str) -> dict[str, Any]:
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("AI 返回内容为空")
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if m:
        text = m.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        s = text.find("{")
        e = text.rfind("}")
        if s == -1 or e <= s:
            raise ValueError("未能从 AI 回复中解析出合法的 JSON 对象")
        parsed = json.loads(text[s : e + 1])
    if not isinstance(parsed, dict):
        raise ValueError("事件 JSON 顶层必须是对象")
    return parsed


def sanitize_event_graph_ir(payload: Any) -> dict[str, Any]:
    """清洗并标准化 EventGraphIR v2.0 数据结构。"""
    data = extract_json_object_from_text(payload) if isinstance(payload, str) else payload
    if not isinstance(data, dict):
        raise ValueError("事件草案必须是对象或 JSON 字符串")

    title = _strip_script_hazards(data.get("title") or "") or "未命名事件"
    slug = _sanitize_slug(data.get("slug"), seed=title)
    paradigm = str(data.get("paradigm") or "story_collection").strip()
    if paradigm not in PARADIGMS:
        paradigm = "story_collection"

    namespace = _strip_script_hazards(data.get("namespace") or "stat_data.事件.信号") or "stat_data.事件.信号"
    namespace = re.sub(r"[^a-zA-Z0-9_\.\u4e00-\u9fff]", "", namespace) or "stat_data.事件.信号"

    # 1. 延迟门控
    lg_in = data.get("lazy_gate") if isinstance(data.get("lazy_gate"), dict) else {}
    lg_logic = "OR" if str(lg_in.get("logic") or "AND").upper() == "OR" else "AND"
    conds_out: list[dict[str, Any]] = []
    for cond in (lg_in.get("conditions") or []):
        if not isinstance(cond, dict):
            continue
        if "not" in cond or ("conditions" in cond and isinstance(cond.get("conditions"), list)):
            sanitized = _sanitize_condition_item(cond)
            if isinstance(sanitized, dict) and sanitized:
                conds_out.append(sanitized)
            continue
        ckind = str(cond.get("kind") or "location").strip()
        if ckind not in GATE_COND_KINDS:
            ckind = "custom_js"
        conds_out.append(
            {
                "kind": ckind,
                "target_path": _strip_script_hazards(cond.get("target_path") or cond.get("path") or ""),
                "operator": _strip_script_hazards(cond.get("operator") or cond.get("op") or "includes") or "includes",
                "value": _sanitize_scalar_or_value(cond.get("value") if "value" in cond else ""),
                "raw_expr": _strip_script_hazards(cond.get("raw_expr") or ""),
            }
        )

    # 2. 故事集元数据
    sm_in = data.get("story_meta") if isinstance(data.get("story_meta"), dict) else {}
    actors_out: list[dict[str, str]] = []
    for idx, act in enumerate(sm_in.get("actors") or []):
        if not isinstance(act, dict):
            continue
        aname = _strip_script_hazards(act.get("name") or "")
        if not aname:
            continue
        actors_out.append(
            {
                "id": _sanitize_slug(act.get("id") or f"actor_{idx + 1}", seed=aname),
                "name": aname,
                "role": str(act.get("role") or "").strip(),
                "short_motive": str(act.get("short_motive") or "").strip(),
                "long_motive": str(act.get("long_motive") or "").strip(),
                "true_thought": str(act.get("true_thought") or "").strip(),
                "absent_route": str(act.get("absent_route") or "").strip(),
            }
        )
    story_meta = {
        "entry_scene": str(sm_in.get("entry_scene") or "").strip(),
        "absent_if_line": str(sm_in.get("absent_if_line") or "").strip(),
        "freedom_boundary": str(sm_in.get("freedom_boundary") or "").strip(),
        "stakes": str(sm_in.get("stakes") or "").strip(),
        "extra_rules": str(sm_in.get("extra_rules") or "").strip(),
        "actors": actors_out,
    }

    # 3. 图节点
    nodes_out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, nd in enumerate(data.get("nodes") or []):
        if not isinstance(nd, dict):
            continue
        raw_id = _sanitize_slug(nd.get("id") or f"node_{idx + 1}", seed=f"n_{idx}")
        nid = raw_id
        suffix = 2
        while nid in seen_ids:
            nid = f"{raw_id}_{suffix}"
            suffix += 1
        seen_ids.add(nid)

        nkind = str(nd.get("kind") or "checkpoint").strip()
        if nkind not in NODE_KINDS:
            nkind = "checkpoint"

        pos_in = nd.get("pos") if isinstance(nd.get("pos"), dict) else {}
        try:
            px = int(float(pos_in["x"])) if "x" in pos_in else (80 + (idx % 3) * 280)
            py = int(float(pos_in["y"])) if "y" in pos_in else (70 + (idx // 3) * 165)
        except (TypeError, ValueError):
            px = 80 + (idx % 3) * 280
            py = 70 + (idx // 3) * 165

        span_in = nd.get("span") if isinstance(nd.get("span"), dict) else None
        span_out = None
        if span_in and "start" in span_in and "end" in span_in:
            span_out = {
                "start": int(span_in["start"]),
                "end": int(span_in["end"]),
                "sha256": str(span_in.get("sha256") or ""),
            }

        node_cond_raw = nd.get("condition")
        node_cond = _sanitize_condition_item(node_cond_raw) if node_cond_raw not in (None, "") else ""
        node_item: dict[str, Any] = {
            "id": nid,
            "kind": nkind,
            "title": str(nd.get("title") or f"节点 {idx + 1}").strip(),
            "cue": str(nd.get("cue") or "").strip(),
            "fact": str(nd.get("fact") or "").strip(),
            "outcome": str(nd.get("outcome") or "").strip(),
            "text": str(nd.get("text") or ""),
            "condition": node_cond,
            "signal_emit": _sanitize_signal_field(nd.get("signal_emit")),
            "pos": {"x": px, "y": py},
            "span": span_out,
            "readonly": bool(nd.get("readonly", nkind == "opaque_block")),
        }
        if nd.get("exit_ramp") not in (None, ""):
            node_item["exit_ramp"] = _strip_script_hazards(nd.get("exit_ramp"))
        if nd.get("signal_wait") not in (None, "", []):
            node_item["signal_wait"] = _sanitize_signal_field(nd.get("signal_wait"))
        nodes_out.append(node_item)

    # 4. 图边（完整保留分支条件、逻辑组合、信号收发与变量写入）
    edges_out: list[dict[str, Any]] = []
    valid_node_ids = {n["id"] for n in nodes_out}
    for idx, ed in enumerate(data.get("edges") or []):
        if not isinstance(ed, dict):
            continue
        src = str(ed.get("from") or "").strip()
        dst = str(ed.get("to") or "").strip()
        if not src or not dst or src not in valid_node_ids or dst not in valid_node_ids:
            continue
        ekind = str(ed.get("kind") or "advance").strip()
        if ekind not in EDGE_KINDS:
            ekind = "advance"
        edge_cond_raw = ed.get("condition")
        edge_cond = _sanitize_condition_item(edge_cond_raw) if edge_cond_raw not in (None, "") else ""
        edge_conds_raw = ed.get("conditions")
        edge_conds = (
            [
                sub
                for c in edge_conds_raw
                if (sub := _sanitize_condition_item(c)) not in ("", None)
            ]
            if isinstance(edge_conds_raw, list)
            else []
        )
        edge_logic = "OR" if str(ed.get("logic") or "AND").upper() == "OR" else "AND"
        edges_out.append(
            {
                "id": _sanitize_slug(ed.get("id") or f"edge_{idx + 1}", seed=f"{src}_{dst}_{idx}"),
                "from": src,
                "to": dst,
                "kind": ekind,
                "label": _strip_script_hazards(ed.get("label") or ""),
                "exit_condition": _strip_script_hazards(ed.get("exit_condition") or ""),
                "condition": edge_cond,
                "conditions": edge_conds,
                "logic": edge_logic,
                "signal_emit": _sanitize_signal_field(ed.get("signal_emit")),
                "signal_wait": _sanitize_signal_field(ed.get("signal_wait")),
                "writes": _sanitize_writes_dict(ed.get("writes")),
            }
        )

    return {
        "schema_version": "2.0",
        "title": title,
        "slug": slug,
        "comment": _strip_script_hazards(data.get("comment") or "") or f"事件：{title}",
        "keys": _normalize_tags(data.get("keys")) or [title],
        "paradigm": paradigm,
        "namespace": namespace,
        "tone": str(data.get("tone") or "").strip(),
        "lazy_gate": {
            "enabled": bool(lg_in.get("enabled", True)),
            "logic": lg_logic,
            "conditions": conds_out,
        },
        "story_meta": story_meta,
        "nodes": nodes_out,
        "edges": edges_out,
        "source_uid": int(data["source_uid"]) if data.get("source_uid") is not None else None,
        "detected_signals": [str(x) for x in (data.get("detected_signals") or []) if str(x).strip()],
        "detected_patches": list(data.get("detected_patches") or []),
        "extract_notes": str(data.get("extract_notes") or "").strip(),
    }


def _guess_block_title(raw_slice: str, fallback: str) -> str:
    for line in raw_slice.splitlines():
        s = re.sub(r"</?(?:event|checkPoint)\b[^>]*>", "", line, flags=re.IGNORECASE).strip()
        s = s.lstrip("-*# ").strip()
        if s and len(s) >= 2:
            return s[:36]
    return fallback


def extract_event_graph_from_entry(
    uid: int,
    db_path: Path | None = None,
    *,
    source_dlc_path: Path | None = None,
) -> dict[str, Any]:
    """从真实世界书条目无损反推出 EventGraphIR（保留精确字符区间 Span 与不可破坏脚本保底块）。"""
    record = load_entry_record(uid, db_path=db_path or DEFAULT_DB_PATH, source_dlc_path=source_dlc_path)
    if not record:
        raise KeyError(f"未找到条目 uid={uid}")

    return extract_event_graph(uid, record["comment"], record["keys"], record["raw_content"])


def extract_event_graph(uid: int, comment: str, keys, content: str) -> dict[str, Any]:
    """Extract from the selected entry itself, even when another book has the same UID."""
    comment = str(comment or "").strip()
    keys = list(keys or [])
    content = str(content or "")
    parsed = invoke_node_ejs_parser([{"uid": int(uid), "comment": comment, "content": content}]).get(int(uid), {})

    blocks = list(parsed.get("event_blocks") or [])
    var_calls = list(parsed.get("var_calls") or [])
    patches = list(parsed.get("json_patches") or [])

    # 提取脚本内声明过的信号线索
    signals: list[str] = []
    for sig_m in re.finditer(r"SIG_[A-Z0-9_]+\s*=\s*[^;\n]+", content):
        signals.append(sig_m.group(0).strip()[:80])
    for vc in var_calls:
        path_s = str(vc.get("path") or "")
        if "信号" in path_s or "事件." in path_s:
            if path_s not in signals:
                signals.append(path_s)

    title_guess = re.sub(r"^(\[[^\]]+\])+", "", comment).strip() or (keys[0] if keys else f"事件_{uid}")
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []

    if blocks:
        # 先按起止排序；同时记录覆盖区间以识别夹缝中的手写脚本/opaque_block
        blocks.sort(key=lambda b: (int(b["start"]), -int(b["end"])))
        covered: list[tuple[int, int]] = []
        for b in blocks:
            bs, be = int(b["start"]), int(b["end"])
            if not covered or bs > covered[-1][1]:
                covered.append((bs, be))
            else:
                covered[-1] = (covered[-1][0], max(covered[-1][1], be))

        # 收集非事件区块中的脚本/头部逻辑作为只读 opaque_block，避免结构化编辑破坏手写代码
        segments: list[tuple[int, int, str, dict[str, Any] | None]] = []
        cursor = 0
        for cs, ce in covered:
            if cs > cursor and content[cursor:cs].strip():
                segments.append((cursor, cs, "opaque", None))
            cursor = max(cursor, ce)
        if cursor < len(content) and content[cursor:].strip():
            segments.append((cursor, len(content), "opaque", None))
        for b in blocks:
            segments.append((int(b["start"]), int(b["end"]), "event_blk", b))
        segments.sort(key=lambda x: (x[0], 0 if x[2] == "opaque" else 1))

        # 判断主类型：若是大事件包含多段 <event>/<checkPoint> 或包含 _PHASE_SEQ，设为 phase_machine/signal_flow
        paradigm = "phase_machine" if "_PHASE_SEQ" in content or "阶段" in content else "signal_flow"

        opaque_idx = 0
        ev_idx = 0
        for s, e, seg_type, blk in segments:
            raw_slice = content[s:e]
            if seg_type == "opaque":
                if len(raw_slice.strip()) < 16:
                    continue
                opaque_idx += 1
                nodes.append(
                    {
                        "id": f"opaque_{opaque_idx}",
                        "kind": "opaque_block",
                        "title": f"原生脚本/控制逻辑区 #{opaque_idx}",
                        "cue": "不可自动重写的原生 EJS 控制流与变量处理",
                        "fact": f"含 {len(raw_slice)} 字符原有代码",
                        "outcome": "",
                        "text": raw_slice,
                        "condition": "",
                        "signal_emit": "",
                        "span": {"start": s, "end": e, "sha256": sha256_text(raw_slice)},
                        "readonly": True,
                    }
                )
            else:
                ev_idx += 1
                bkind = str(blk.get("kind") or "event")
                nkind = "checkpoint" if "checkPoint" in bkind else "scene"
                default_lbl = f"检查点 #{ev_idx}" if nkind == "checkpoint" else f"事件幕 #{ev_idx}"
                nodes.append(
                    {
                        "id": _sanitize_slug(blk.get("id") or f"blk_{ev_idx}", seed=f"{uid}_{s}_{e}"),
                        "kind": nkind,
                        "title": str(blk.get("id") or _guess_block_title(raw_slice, default_lbl)),
                        "cue": f"原文区间 [{s}, {e})",
                        "fact": "",
                        "outcome": "",
                        "text": raw_slice,
                        "condition": "",
                        "signal_emit": "",
                        "span": {"start": s, "end": e, "sha256": str(blk.get("sha256") or sha256_text(raw_slice))},
                        "readonly": False,
                    }
                )
    else:
        paradigm = "hybrid"
        if content.strip():
            nodes.append(
                {
                    "id": "opaque_full",
                    "kind": "opaque_block",
                    "title": "原生条目正文与脚本（无标准 <event> 标签）",
                    "cue": "支持整块只读查看；如需局部修改请点选下方文本或切换至源码编辑器",
                    "fact": f"共 {len(content)} 字符",
                    "outcome": "",
                    "text": content,
                    "condition": "",
                    "signal_emit": "",
                    "span": {"start": 0, "end": len(content), "sha256": sha256_text(content)},
                    "readonly": True,
                }
            )

    for idx in range(len(nodes) - 1):
        edges.append(
            {
                "id": f"e_{idx + 1}",
                "from": nodes[idx]["id"],
                "to": nodes[idx + 1]["id"],
                "kind": "advance",
                "label": "顺序流" if not nodes[idx]["readonly"] else "控制引导",
                "exit_condition": "",
            }
        )

    draft_raw = {
        "title": title_guess,
        "slug": _sanitize_slug("", seed=f"{uid}_{title_guess}"),
        "comment": comment,
        "keys": keys or [title_guess],
        "paradigm": paradigm,
        "namespace": "stat_data.事件.信号",
        "lazy_gate": {"enabled": "if (" in content, "logic": "AND", "conditions": []},
        "story_meta": {"entry_scene": "", "absent_if_line": "", "freedom_boundary": "", "stakes": "", "extra_rules": "", "actors": []},
        "nodes": nodes,
        "edges": edges,
        "source_uid": int(uid),
        "detected_signals": signals[:24],
        "detected_patches": patches[:24],
        "extract_notes": (
            f"已无损解析原条目 #{uid}：保留 {sum(1 for n in nodes if not n['readonly'])} 个可手术修改的 <event>/<checkPoint> 区块"
            f"与 {sum(1 for n in nodes if n['readonly'])} 个受保护原生逻辑区。修改任意可编辑节点只会生成精确局部补丁，绝不破坏其余代码。"
        ),
    }
    return sanitize_event_graph_ir(draft_raw)


_EDGE_KIND_LABELS = {
    "advance": "推进",
    "branch": "分支",
    "loop_back": "回环",
    "parallel_fork": "并行分支",
    "signal_emit": "信号触发",
    "exit": "收束/退出",
}
_MVU_SHORT_ROOTS = ("主角", "世界", "事件", "关系列表", "任务列表", "扩展", "命运点数", "新闻")


def _split_top_level_op(text: str, op: str) -> list[str]:
    quote = ""
    depth = 0
    start = 0
    parts: list[str] = []
    i = 0
    n = len(text)
    op_len = len(op)
    while i < n:
        ch = text[i]
        if quote:
            if ch == quote and (i == 0 or text[i - 1] != "\\"):
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and text.startswith(op, i):
            parts.append(text[start:i].strip())
            i += op_len
            start = i
            continue
        i += 1
    if not parts:
        return []
    parts.append(text[start:].strip())
    return parts


def _try_compile_str_condition_js(expr: str, depth: int = 0) -> str | None:
    """尝试将字符串条件编译为安全 JS 布尔表达式；纯自然语言描述返回 None。"""
    if depth > 16:
        return None
    text = _strip_script_hazards(expr)
    if not text:
        return None
    if text.lower() in ("true", "false"):
        return text.lower()

    for token, joiner in (("||", " || "), ("&&", " && ")):
        parts = _split_top_level_op(text, token)
        if parts:
            compiled: list[str] = []
            for p in parts:
                c = _try_compile_str_condition_js(p, depth + 1)
                if c is None:
                    return None
                compiled.append(f"({c})")
            return joiner.join(compiled)

    if text.startswith("(") and text.endswith(")"):
        depth_chk = 0
        wraps_all = True
        quote = ""
        for idx, ch in enumerate(text):
            if quote:
                if ch == quote and (idx == 0 or text[idx - 1] != "\\"):
                    quote = ""
            elif ch in ("'", '"'):
                quote = ch
            elif ch == "(":
                depth_chk += 1
            elif ch == ")":
                depth_chk -= 1
                if depth_chk == 0 and idx < len(text) - 1:
                    wraps_all = False
                    break
        if wraps_all and depth_chk == 0:
            return _try_compile_str_condition_js(text[1:-1], depth + 1)

    if text.startswith("!"):
        inner = _try_compile_str_condition_js(text[1:], depth + 1)
        return f"!({inner})" if inner is not None else None

    sig = re.fullmatch(r"(?:eventSignals|signals)\.includes\(\s*(['\"])(.+?)\1\s*\)|(?:signal|信号)\s*[:：]\s*(.+)", text)
    if sig:
        val = (sig.group(2) or sig.group(3) or "").strip()
        return f"eventSignals.includes({json.dumps(val, ensure_ascii=False)})" if val else None

    cmp_m = re.fullmatch(r"([\w.\u4e00-\u9fff·-]+)\s*(===|!==|>=|<=|==|!=|>|<)\s*(.+)", text)
    if cmp_m:
        raw_path, op, raw_val = cmp_m.group(1).strip(), cmp_m.group(2).strip(), cmp_m.group(3).strip()
        if "." in raw_path:
            target = (
                f"stat_data.{raw_path}"
                if raw_path.split(".", 1)[0] in _MVU_SHORT_ROOTS
                else raw_path
            )
            parsed_val: Any = raw_val
            if raw_val in ("true", "false"):
                parsed_val = raw_val == "true"
            else:
                try:
                    parsed_val = ast.literal_eval(raw_val)
                except (ValueError, SyntaxError):
                    if not re.fullmatch(r"[\w\u4e00-\u9fff·-]+", raw_val):
                        return None
            return _compile_condition_js(
                {"kind": "stat_expr", "target_path": target, "operator": op, "value": parsed_val},
                depth + 1,
            )
    return None


def _compile_condition_js(cond: Any, depth: int = 0) -> str:
    if depth > 16 or cond is None:
        return "true"
    if isinstance(cond, bool):
        return "true" if cond else "false"
    if isinstance(cond, str):
        compiled = _try_compile_str_condition_js(cond, depth + 1)
        if compiled is not None:
            return compiled
        note = _strip_script_hazards(cond).replace("*/", "")
        return f"true /* {note} */" if note else "true"
    if not isinstance(cond, dict):
        return "true"

    # 结构化复合条件：not / AND / OR
    if "not" in cond:
        return f"!({_compile_condition_js(cond['not'], depth + 1)})"
    if "conditions" in cond and isinstance(cond["conditions"], list):
        compiled_items = [
            _compile_condition_js(c, depth + 1)
            for c in cond["conditions"]
            if c not in ("", None)
        ]
        if not compiled_items:
            return "true"
        joiner = " || " if str(cond.get("logic") or "AND").upper() == "OR" else " && "
        return joiner.join(f"({item})" for item in compiled_items)

    tpath = _strip_script_hazards(cond.get("target_path") or cond.get("path") or "")
    kind = str(cond.get("kind") or "").strip()
    if not kind:
        if tpath:
            kind = "stat_expr"
        elif cond.get("raw_expr"):
            kind = "custom_js"
        else:
            kind = "location"
    raw_val = cond.get("value")
    val = _sanitize_scalar_or_value(raw_val if raw_val is not None else "")
    op_default = "includes" if kind in ("location", "time", "signal", "item", "npc_present", "keyword") else "=="
    op = _strip_script_hazards(cond.get("operator") or cond.get("op") or op_default) or op_default
    op_low = op.lower()
    raw_expr = _strip_script_hazards(cond.get("raw_expr") or "")
    negated = op_low in ("absent", "not_contains", "!=", "!==", "ne")

    if kind == "custom_js":
        return raw_expr or "true"
    if kind == "location":
        target = tpath or "stat_data.世界.地点"
        expr = f"String(getMessageVar({json.dumps(target, ensure_ascii=False)}, {{ defaults: '' }}) || '').includes({json.dumps(str(val), ensure_ascii=False)})"
        return f"!({expr})" if negated else expr
    if kind == "time":
        target = tpath or "stat_data.世界.时间"
        expr = f"String(getMessageVar({json.dumps(target, ensure_ascii=False)}, {{ defaults: '' }}) || '').includes({json.dumps(str(val), ensure_ascii=False)})"
        return f"!({expr})" if negated else expr
    if kind == "signal":
        expr = f"eventSignals.includes({json.dumps(str(val), ensure_ascii=False)})"
        return f"!{expr}" if negated else expr
    if kind == "item":
        bag_path = tpath or "stat_data.主角.背包"
        expr = f"Object.prototype.hasOwnProperty.call(getMessageVar({json.dumps(bag_path, ensure_ascii=False)}, {{ defaults: {{}} }}) || {{}}, {json.dumps(str(val), ensure_ascii=False)})"
        return f"!({expr})" if negated else expr
    if kind == "npc_present":
        rel_path = tpath or "stat_data.关系列表"
        expr = f"Object.keys(getMessageVar({json.dumps(rel_path, ensure_ascii=False)}, {{ defaults: {{}} }}) || {{}}).some((k) => String(k).trim() === {json.dumps(str(val), ensure_ascii=False)})"
        return f"!({expr})" if negated else expr
    if kind == "stat_expr":
        target = tpath or "stat_data.主角.等级"
        if target.split(".", 1)[0] in _MVU_SHORT_ROOTS:
            target = f"stat_data.{target}"
        t_js = json.dumps(target, ensure_ascii=False)

        # 判断是否可按数值比较
        is_num = False
        num_repr = ""
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
            is_num = True
            num_repr = str(val)
        elif isinstance(val, str) and val.strip():
            try:
                num_f = float(val.strip())
                if math.isfinite(num_f):
                    is_num = True
                    num_repr = str(int(num_f)) if num_f.is_integer() and "." not in val.strip() else str(num_f)
            except ValueError:
                pass

        if is_num:
            if op_low in ("gte", ">="):
                return f"Number(getMessageVar({t_js}, {{ defaults: 0 }})) >= {num_repr}"
            if op_low in ("lte", "<="):
                return f"Number(getMessageVar({t_js}, {{ defaults: 0 }})) <= {num_repr}"
            if op_low in ("gt", ">"):
                return f"Number(getMessageVar({t_js}, {{ defaults: 0 }})) > {num_repr}"
            if op_low in ("lt", "<"):
                return f"Number(getMessageVar({t_js}, {{ defaults: 0 }})) < {num_repr}"
            if op_low in ("ne", "!=", "!=="):
                return f"Number(getMessageVar({t_js}, {{ defaults: 0 }})) !== {num_repr}"
            if op_low in ("eq", "==", "===", "equals", "="):
                return f"Number(getMessageVar({t_js}, {{ defaults: 0 }})) === {num_repr}"

        if isinstance(val, bool):
            js_bool = "true" if val else "false"
            if op_low in ("ne", "!=", "!=="):
                return f"Boolean(getMessageVar({t_js}, {{ defaults: false }})) !== {js_bool}"
            return f"Boolean(getMessageVar({t_js}, {{ defaults: false }})) === {js_bool}"
        if op_low in ("ne", "!=", "!=="):
            return f"String(getMessageVar({t_js}, {{ defaults: '' }})) !== {json.dumps(str(val), ensure_ascii=False)}"
        if op_low in ("includes", "contains", "has"):
            return f"String(getMessageVar({t_js}, {{ defaults: '' }}) || '').includes({json.dumps(str(val), ensure_ascii=False)})"
        if op_low in ("absent", "not_contains"):
            return f"!String(getMessageVar({t_js}, {{ defaults: '' }}) || '').includes({json.dumps(str(val), ensure_ascii=False)})"
        return f"String(getMessageVar({t_js}, {{ defaults: '' }})) === {json.dumps(str(val), ensure_ascii=False)}"
    if kind == "keyword":
        return f"true /* 依赖世界书关键词匹配: {str(val).replace('*/', '')} */"
    return "true"


def _compile_edge_guard_and_notes(ed: dict[str, Any]) -> tuple[str | None, list[str]]:
    """为单条有向边提取结构化 JS 守卫表达式与可读触发说明。"""
    js_parts: list[str] = []
    prose_notes: list[str] = []

    raw_cond = ed.get("condition")
    if isinstance(raw_cond, dict) and raw_cond:
        compiled = _compile_condition_js(raw_cond)
        if compiled != "true":
            js_parts.append(compiled)
    elif isinstance(raw_cond, str) and raw_cond.strip():
        compiled = _try_compile_str_condition_js(raw_cond)
        if compiled is not None:
            js_parts.append(compiled)
        else:
            prose_notes.append(f"触发条件：{raw_cond.strip()}")

    raw_conds = ed.get("conditions") or []
    if isinstance(raw_conds, list) and raw_conds:
        sub_js: list[str] = []
        for item in raw_conds:
            if isinstance(item, dict) and item:
                c = _compile_condition_js(item)
                if c != "true":
                    sub_js.append(f"({c})")
            elif isinstance(item, str) and item.strip():
                c = _try_compile_str_condition_js(item)
                if c is not None:
                    sub_js.append(f"({c})")
                else:
                    prose_notes.append(f"触发条件：{item.strip()}")
        if sub_js:
            joiner = " || " if str(ed.get("logic") or "AND").upper() == "OR" else " && "
            js_parts.append(joiner.join(sub_js) if len(sub_js) > 1 else sub_js[0].strip("()"))

    waited = _signal_values(ed.get("signal_wait"))
    for sig in waited:
        js_parts.append(f"eventSignals.includes({json.dumps(sig, ensure_ascii=False)})")
    if waited:
        prose_notes.append("等待信号：" + "、".join(waited))

    exit_cond = str(ed.get("exit_condition") or "").strip()
    if exit_cond:
        compiled_exit = _try_compile_str_condition_js(exit_cond)
        if compiled_exit is not None:
            js_parts.append(compiled_exit)
        prose_notes.append(f"退出条件：{exit_cond}")

    dedup_js = list(dict.fromkeys(p for p in js_parts if p and p != "true"))
    if not dedup_js:
        return None, prose_notes
    if len(dedup_js) == 1:
        return dedup_js[0], prose_notes
    return " && ".join(f"({p})" for p in dedup_js), prose_notes


def _format_update_variable_block(patch_ops: list[dict[str, Any]], intro: str) -> list[str]:
    return [
        "<!-- SYSTEM_COMMAND_START -->",
        intro,
        "<UpdateVariable>",
        json.dumps(patch_ops, ensure_ascii=False, indent=2),
        "</UpdateVariable>",
        "<!-- SYSTEM_COMMAND_END -->",
    ]


def generate_safe_event_ejs(ir_in: Any) -> str:
    """生成符合世界书 uid=540/uid=6 规范、支持延迟门控、条件分支与合法 JSON Patch 的安全事件 EJS。"""
    ir = sanitize_event_graph_ir(ir_in)
    title = ir["title"]
    slug = ir["slug"]
    ns = ir["namespace"]
    lg = ir["lazy_gate"]
    sm = ir["story_meta"]
    signal_ptr = _namespace_to_json_pointer(ns, append=True)

    cond_exprs = [_compile_condition_js(c) for c in lg.get("conditions") or []]
    joiner = " || " if lg.get("logic") == "OR" else " && "
    gate_expr = joiner.join(f"({c})" for c in cond_exprs) if cond_exprs else "true"
    sig_done = f"{slug}_done"

    lines: list[str] = [
        "<%_{",
        f"  const EVT_TITLE = {json.dumps(title, ensure_ascii=False)};",
        f"  const EVT_SIG_DONE = {json.dumps(sig_done, ensure_ascii=False)};",
        f"  let eventSignals = getMessageVar({json.dumps(ns, ensure_ascii=False)}, {{ defaults: [] }});",
        "  if (!Array.isArray(eventSignals)) {",
        f"    setMessageVar({json.dumps(ns, ensure_ascii=False)}, []);",
        "    eventSignals = [];",
        "  }",
        "  const isEventDone = eventSignals.includes(EVT_SIG_DONE);",
        f"  const gateReady = {gate_expr};",
    ]
    if lg["enabled"]:
        lines.append("  if (gateReady && !isEventDone) {")
    else:
        lines.append("  if (!isEventDone) {")
    lines.append("_%>")

    lines.append("<event>")
    lines.append(f"【事件：{title}】")
    if ir["tone"]:
        lines.append(f"基调：{ir['tone']}")
    if sm["entry_scene"]:
        lines.append(f"入口场景：{sm['entry_scene']}")
    if sm["absent_if_line"]:
        lines.append(f"若玩家未介入的原本走向：{sm['absent_if_line']}")
    if sm["freedom_boundary"]:
        lines.append(f"玩家干预自由度：{sm['freedom_boundary']}")
    if sm["stakes"]:
        lines.append(f"核心赌注：{sm['stakes']}")
    if sm["extra_rules"]:
        lines.append(f"补充规则：{sm['extra_rules']}")

    if sm["actors"]:
        lines.append("")
        lines.append("【登场人物与双层动机】")
        for act in sm["actors"]:
            lines.append(f"- {act['name']}（{act['role'] or '参与者'}）")
            if act["short_motive"]:
                lines.append(f"  视线内短期动机：{act['short_motive']}")
            if act["long_motive"]:
                lines.append(f"  长远动机：{act['long_motive']}")
            if act["true_thought"]:
                lines.append(f"  真实想法：{act['true_thought']}")
            if act["absent_route"]:
                lines.append(f"  玩家缺席路线：{act['absent_route']}")

    editable_nodes = [n for n in ir["nodes"] if n["kind"] != "opaque_block"]
    node_by_id = {n["id"]: n for n in ir["nodes"]}
    outgoing: dict[str, list[dict[str, Any]]] = {n["id"]: [] for n in ir["nodes"]}
    for ed in ir["edges"]:
        if ed["from"] in outgoing and ed["to"] in node_by_id:
            outgoing[ed["from"]].append(ed)

    if editable_nodes:
        lines.append("")
        lines.append("【事件推进与必经检查点】")
        for nd in editable_nodes:
            node_guard: str | None = None
            raw_ncond = nd.get("condition")
            if isinstance(raw_ncond, dict) and raw_ncond:
                c = _compile_condition_js(raw_ncond)
                if c != "true":
                    node_guard = c
            elif isinstance(raw_ncond, str) and raw_ncond.strip():
                node_guard = _try_compile_str_condition_js(raw_ncond)

            node_waits = _signal_values(nd.get("signal_wait"))
            if node_waits:
                wait_expr = " && ".join(f"eventSignals.includes({json.dumps(s, ensure_ascii=False)})" for s in node_waits)
                node_guard = f"({node_guard}) && ({wait_expr})" if node_guard else wait_expr

            if node_guard:
                lines.append(f"<%_ if ({node_guard}) {{ _%>")

            node_emits = _signal_values(nd.get("signal_emit"))
            if nd["kind"] == "checkpoint":
                lines.append(f"<checkPoint id=\"{nd['id']}\">")
                lines.append(f"  检查点：{nd['title']}")
                if nd["cue"]:
                    lines.append(f"  触发线索：{nd['cue']}")
                if nd["fact"]:
                    lines.append(f"  必发生事实：{nd['fact']}")
                if nd["outcome"]:
                    lines.append(f"  玩家可改变分支：{nd['outcome']}")
                if nd.get("exit_ramp"):
                    lines.append(f"  自由偏航退路：{nd['exit_ramp']}")
                if nd["text"] and "<checkPoint" not in nd["text"]:
                    lines.append(f"  剧情指令：{nd['text']}")
                if node_emits:
                    node_ops = [{"op": "insert", "path": signal_ptr, "value": s} for s in node_emits]
                    lines.extend(
                        _format_update_variable_block(
                            node_ops,
                            f"当检查点「{nd['title']}」确立时，请在回复末尾的 <UpdateVariable> 中输出以下合法 JSON Patch：",
                        )
                    )
                lines.append("</checkPoint>")
            else:
                lines.append(f"• [{nd['kind']}] {nd['title']}")
                if isinstance(raw_ncond, str) and raw_ncond.strip() and not node_guard:
                    lines.append(f"  触发判定：{raw_ncond.strip()}")
                if nd.get("exit_ramp"):
                    lines.append(f"  自由偏航退路：{nd['exit_ramp']}")
                if nd["text"]:
                    lines.append(f"  内容：{nd['text']}")
                if node_emits:
                    lines.append(f"  完成后发出信号：{'、'.join(node_emits)}")
                    node_ops = [{"op": "insert", "path": signal_ptr, "value": s} for s in node_emits]
                    lines.extend(
                        _format_update_variable_block(
                            node_ops,
                            f"当节点「{nd['title']}」达成时，请在回复末尾的 <UpdateVariable> 中输出以下合法 JSON Patch：",
                        )
                    )

            # 编译当前节点的有向出边与分支专属指令（不再把全图信号堆到末尾）
            node_edges = outgoing.get(nd["id"]) or []
            for ed in node_edges:
                dst = node_by_id.get(ed["to"]) or {}
                dst_title = dst.get("title") or ed["to"]
                kind_label = _EDGE_KIND_LABELS.get(ed["kind"], ed["kind"])
                edge_label = ed.get("label") or f"前往「{dst_title}」"
                edge_guard, prose_notes = _compile_edge_guard_and_notes(ed)

                edge_ops: list[dict[str, Any]] = []
                for sig in _signal_values(ed.get("signal_emit")):
                    edge_ops.append({"op": "insert", "path": signal_ptr, "value": sig})
                for wpath, wval in (ed.get("writes") or {}).items():
                    edge_ops.append({"op": "replace", "path": _namespace_to_json_pointer(wpath, append=False), "value": wval})

                has_branch_semantics = (
                    len(node_edges) > 1
                    or ed["kind"] in ("branch", "loop_back", "parallel_fork", "signal_emit", "exit")
                    or edge_guard is not None
                    or bool(prose_notes)
                    or bool(edge_ops)
                )
                if not has_branch_semantics:
                    continue

                if edge_guard:
                    lines.append(f"<%_ if ({edge_guard}) {{ _%>")
                lines.append(f"  ↳ [{kind_label}] {edge_label} → 目标：{dst_title}（{ed['to']}）")
                for note in prose_notes:
                    lines.append(f"    {note}")
                if edge_ops:
                    lines.extend(
                        _format_update_variable_block(
                            edge_ops,
                            f"当分支「{edge_label}」触发并落定至「{dst_title}」时，请在回复末尾的 <UpdateVariable> 中输出该分支专属的合法 JSON Patch：",
                        )
                    )
                if edge_guard:
                    lines.append("<%_ } _%>")

            if node_guard:
                lines.append("<%_ } _%>")

    # 尾段仅保留事件总完结信号（各节点与分支的专属信号/写入已分别绑定在对应块内）
    done_ops: list[dict[str, Any]] = [
        {"op": "insert", "path": signal_ptr, "value": sig_done},
    ]
    lines.append("")
    lines.extend(
        _format_update_variable_block(
            done_ops,
            "当上述事件整体正式完结时，请严格在回复末尾的 <UpdateVariable> 中输出以下合法 JSON Patch：",
        )
    )
    lines.extend(
        [
            "</event>",
            "<%_ } } _%>",
        ]
    )
    return "\n".join(lines)


def _strip_ejs_tags(text: str) -> str:
    cleaned = re.sub(r"<%#[\s\S]*?%>", "", text)
    cleaned = re.sub(r"<%_?[\s\S]*?_?%>", "", cleaned)
    out: list[str] = []
    prev_blank = False
    for line in cleaned.splitlines():
        is_blank = not line.strip()
        if is_blank and prev_blank:
            continue
        out.append(line)
        prev_blank = is_blank
    return "\n".join(out).strip()


def simulate_event_states(ir_in: Any, rendered_ejs: str | None = None) -> dict[str, Any]:
    """纯静态三态对比预览：完整源码、门控未满足休眠态（0 字符省流）、事件激活展开态。"""
    ir = sanitize_event_graph_ir(ir_in)
    raw = rendered_ejs if rendered_ejs is not None else generate_safe_event_ejs(ir)
    gate_open = _strip_ejs_tags(raw)
    gate_closed = "" if ir["lazy_gate"]["enabled"] else gate_open

    raw_chars = len(raw)
    open_chars = len(gate_open)
    closed_chars = len(gate_closed)
    saved_chars = max(0, open_chars - closed_chars)
    saved_pct = round((saved_chars / max(open_chars, 1)) * 100, 1) if open_chars else (100.0 if closed_chars == 0 else 0.0)

    return {
        "raw": raw,
        "gate_closed": gate_closed,
        "gate_open": gate_open,
        "stats": {
            "raw_chars": raw_chars,
            "gate_closed_chars": closed_chars,
            "gate_open_chars": open_chars,
            "saved_when_closed_chars": saved_chars,
            "saved_when_closed_pct": saved_pct,
        },
    }


def audit_event_graph(ir_in: Any, rendered_ejs: str | None = None) -> dict[str, Any]:
    """确定性事件图论体检 + Acorn 语法校验 + 宏/Patch 合规检测。"""
    ir = sanitize_event_graph_ir(ir_in)
    ejs = rendered_ejs if rendered_ejs is not None else generate_safe_event_ejs(ir)
    preview = simulate_event_states(ir, ejs)

    parsed = invoke_node_ejs_parser([{"uid": 0, "comment": ir["comment"], "content": ejs}]).get(0, {})
    syntax_ok = bool(parsed.get("syntax_ok", False))
    syntax_error = parsed.get("syntax_error")
    macro_hazards = parsed.get("macro_hazards") or []
    json_patches = parsed.get("json_patches") or []

    warnings: list[dict[str, str]] = []
    if not syntax_ok:
        warnings.append(
            {
                "severity": "P0",
                "code": "EJS-SYNTAX",
                "title": "事件脚本存在语法错误",
                "detail": str(syntax_error or "Node Acorn 语法校验未通过"),
            }
        )
    for hz in macro_hazards:
        warnings.append(
            {
                "severity": "P0",
                "code": "EJS-01-MACRO-IN-SCRIPT",
                "title": "脚本代码块内检测到裸酒馆宏",
                "detail": str(hz),
            }
        )
    for jp in json_patches:
        if jp.get("invalid_official_op"):
            warnings.append(
                {
                    "severity": "P0",
                    "code": "PATCH-01-INVALID-ADD-OP",
                    "title": "使用了酒馆不兼容的 JSON Patch 'add' 操作",
                    "detail": "官方世界书仅支持 replace / insert / delta / remove / move，请替换掉 add。",
                }
            )

    nodes = ir["nodes"]
    edges = ir["edges"]
    adj: dict[str, list[dict[str, str]]] = {n["id"]: [] for n in nodes}
    indeg: dict[str, int] = {n["id"]: 0 for n in nodes}
    for ed in edges:
        adj.setdefault(ed["from"], []).append(ed)
        indeg[ed["to"]] = indeg.get(ed["to"], 0) + 1

    # 1. 可达性 BFS（以显式 entry 或入度为 0 的节点或首节点为起点）
    if nodes:
        roots = [n["id"] for n in nodes if n["kind"] == "entry"]
        if not roots:
            roots = [n["id"] for n in nodes if indeg.get(n["id"], 0) == 0]
        if not roots:
            roots = [nodes[0]["id"]]
        visited: set[str] = set(roots)
        queue = list(roots)
        while queue:
            cur = queue.pop(0)
            for ed in adj.get(cur, []):
                nxt = ed["to"]
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        unreachable = [n for n in nodes if n["id"] not in visited]
        for un in unreachable:
            warnings.append(
                {
                    "severity": "P1",
                    "code": "EVT-01-UNREACHABLE-NODE",
                    "title": f"节点「{un['title']}」不可达",
                    "detail": f"从起始节点无法沿着连线到达「{un['id']}」，请补全上游连线或删去孤立节点。",
                }
            )

    # 2. 有向环与死循环检查（若存在环且环上成员均无 exit_condition 或环外出口）
    state_map: dict[str, int] = {}  # 0/unvisited, 1/visiting, 2/done
    stack: list[str] = []
    reported_cycles: set[tuple[str, ...]] = set()

    def _dfs(u: str) -> None:
        state_map[u] = 1
        stack.append(u)
        for ed in adj.get(u, []):
            v = ed["to"]
            if state_map.get(v, 0) == 0:
                _dfs(v)
            elif state_map.get(v) == 1:
                idx = stack.index(v)
                cyc_nodes = stack[idx:]
                key = tuple(sorted(cyc_nodes))
                if key not in reported_cycles:
                    reported_cycles.add(key)
                    cyc_set = set(cyc_nodes)
                    has_exit = False
                    for cn in cyc_nodes:
                        for e2 in adj.get(cn, []):
                            if e2["to"] not in cyc_set or e2.get("exit_condition", "").strip():
                                has_exit = True
                                break
                        if has_exit:
                            break
                    if not has_exit:
                        warnings.append(
                            {
                                "severity": "P1",
                                "code": "EVT-02-UNBOUNDED-CYCLE",
                                "title": "检测到缺少退出条件的死循环",
                                "detail": f"环路节点 {' -> '.join(cyc_nodes)} 既没有标注退出条件，也没有通往环外的出口连线。",
                            }
                        )
        stack.pop()
        state_map[u] = 2

    for n in nodes:
        if state_map.get(n["id"], 0) == 0:
            _dfs(n["id"])

    # 3. 信号孤岛检测
    emitted: set[str] = set(ir.get("detected_signals") or [])
    for n in nodes:
        emitted.update(_signal_values(n.get("signal_emit")))
    for ed in edges:
        emitted.update(_signal_values(ed.get("signal_emit")))

    def _iter_gate_signal_values(item: Any):
        if isinstance(item, dict):
            if item.get("kind") == "signal" and item.get("value"):
                yield str(item["value"])
            if "not" in item:
                yield from _iter_gate_signal_values(item["not"])
            for sub in item.get("conditions") or []:
                yield from _iter_gate_signal_values(sub)

    for cond in ir["lazy_gate"]["conditions"]:
        for sig_val in _iter_gate_signal_values(cond):
            if sig_val not in emitted:
                warnings.append(
                    {
                        "severity": "P2",
                        "code": "EVT-03-SIGNAL-ISLAND",
                        "title": f"依赖的信号「{sig_val}」在本条目内未找到发出点",
                        "detail": "如果该信号由其他事件条目的成功结局写入，可忽略此提示；否则请检查信号拼写。",
                    }
                )

    # 4. 未开启门控的大事件提示
    open_chars = preview["stats"]["gate_open_chars"]
    if not ir["lazy_gate"]["enabled"] and open_chars > 1500:
        warnings.append(
            {
                "severity": "P1",
                "code": "EVT-04-LARGE-UNGATED-EVENT",
                "title": "未开启延迟门控的大事件可能浪费大量上下文",
                "detail": f"当前触发正文约 {open_chars} 字符且未启用触发前隐藏门控，只要关键词擦边就会全量注入 AI 上下文。",
            }
        )

    # 5. 检查点完整度
    for nd in nodes:
        if nd["kind"] == "checkpoint" and not nd.get("fact") and not nd.get("text"):
            warnings.append(
                {
                    "severity": "P2",
                    "code": "EVT-05-INCOMPLETE-CHECKPOINT",
                    "title": f"检查点「{nd['title']}」缺少必发生事实或剧情说明",
                    "detail": "建议补充至少一条必发生事实，防止 AI 把剧情拖偏。",
                }
            )

    has_p0 = any(w["severity"] == "P0" for w in warnings)
    return {
        "ok": syntax_ok and not has_p0,
        "syntax_ok": syntax_ok,
        "syntax_error": syntax_error,
        "warnings": warnings,
        "counts": {
            "total": len(warnings),
            "p0": sum(1 for w in warnings if w["severity"] == "P0"),
            "p1": sum(1 for w in warnings if w["severity"] == "P1"),
            "p2": sum(1 for w in warnings if w["severity"] == "P2"),
            "nodes": len(nodes),
            "edges": len(edges),
        },
    }


def build_standalone_event_worldbook(
    ir_in: Any,
    rendered_ejs: str | None = None,
    *,
    worldbook_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建可直接导入酒馆的独立单条目事件世界书 JSON。"""
    ir = sanitize_event_graph_ir(ir_in)
    ejs = rendered_ejs if rendered_ejs is not None else generate_safe_event_ejs(ir)
    uid_num = 100000 + (int(sha256_text(f"event:{ir['title']}:{ir['slug']}")[:8], 16) % 899999)
    entry_keys = ir.get("keys") or [ir["title"]]

    entry: dict[str, Any] = {
        "uid": uid_num,
        "key": entry_keys,
        "keysecondary": [],
        "comment": ir.get("comment") or f"事件：{ir['title']}",
        "content": ejs,
        "constant": False,
        "vectorized": False,
        "selective": True,
        "selectiveLogic": 0,
        "addMemo": True,
        "order": 600,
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
        "role": None,
        "sticky": 0,
        "cooldown": 0,
        "delay": 0,
        "displayIndex": 0,
    }
    if isinstance(worldbook_fields, dict) and worldbook_fields:
        for field_key, field_val in worldbook_fields.items():
            if field_key == "content":
                continue
            if field_key == "uid":
                if isinstance(field_val, int) and not isinstance(field_val, bool) and field_val >= 0:
                    uid_num = field_val
                elif isinstance(field_val, str) and field_val.strip().isdigit():
                    uid_num = int(field_val.strip())
                continue
            entry[field_key] = field_val
        entry["uid"] = uid_num

    return {
        "entries": {
            str(uid_num): entry,
        }
    }
