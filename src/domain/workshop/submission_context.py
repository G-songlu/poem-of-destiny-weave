"""汇合角色、事件、种族和扩展投稿的依赖及协议分析。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from src.core.safety import load_config
from src.core.scanner import invoke_node_ejs_parser
from src.protocol.combat_guardrail import check_revision, has_combat_content, role_tier

from .race_overview import (
    _extract_race_overview_from_content,
    _load_readonly_baseline,
    _read_worldbook_entries,
    _resolve_official_worldbook_path,
    format_race_overview_line,
    parse_race_overview_spec,
)
from .submission_entries import (
    SUBMISSION_KINDS,
    _infer_submission_title,
    _normalize_entries_from_payload,
    _normalize_str_list,
    _parse_origin_declaration,
    normalize_submission_taxonomy,
)


def _infer_author_from_parsed(parsed_map: dict[int, dict[str, Any]]) -> str:
    for parsed in parsed_map.values():
        for prop in (parsed.get("objects") or {}).get("profile") or []:
            if prop.get("name") == "metadata" and isinstance(prop.get("value"), dict):
                author = str(prop["value"].get("author") or "").strip()
                if author:
                    return author
    return ""


def _infer_portrait_url_from_parsed(parsed_map: dict[int, dict[str, Any]]) -> str:
    for parsed in parsed_map.values():
        for prop in (parsed.get("objects") or {}).get("profile") or []:
            if prop.get("name") == "avatarUrl" and isinstance(prop.get("value"), str):
                url = prop["value"].strip()
                if url.startswith(("https://", "http://")):
                    return url
    return ""


def _classify_event_entry_role(item: dict[str, Any]) -> str:
    if item.get("role"):
        return item["role"]
    title = item["raw_comment"]
    body = item["clean_content"]
    if re.search(r"_info\b|\[角色\]|关联角色", title) or re.search(r"<[^<>\s]+_info>|base_info:", body):
        return "character"
    if re.search(r"[-—·]入口\b|入口$|触发入口", title) or (
        "stat_data.事件.开启" in body and "stat_data.事件.阶段" not in body
    ):
        return "entry"
    if re.search(r"[-—·]本体\b|本体", title) or "<checkPoint" in body or "<!-- checkPoint -->" in body:
        return "body"
    if "<event>" in body:
        return "body"
    return "supplement"


def _analyze_event_protocol(entries: list[dict[str, Any]], parsed_map: dict[int, dict[str, Any]], payload: dict[str, Any]) -> dict[str, Any]:
    uses_signal = False
    uses_completed = False
    uses_active_flag = False
    uses_stage = False
    signal_names: list[str] = []
    completed_markers: list[str] = []
    regions: list[str] = _normalize_str_list(payload.get("regions") or payload.get("trigger_regions"))
    trigger_conditions: list[str] = _normalize_str_list(payload.get("trigger_conditions"))
    tier_req = str(payload.get("tier_requirement") or payload.get("level_requirement") or "").strip()
    prerequisites = _normalize_str_list(payload.get("prerequisite_events") or payload.get("prerequisites"))
    mutually_exclusive = _normalize_str_list(payload.get("mutually_exclusive_events") or payload.get("conflicts"))
    invalid_add_patches: list[dict[str, Any]] = []
    patch_paths: list[str] = []
    has_lazy_gate = False

    for item in entries:
        body = item["clean_content"]
        parsed = parsed_map.get(item["index"], {})
        if "事件.信号" in body or "/事件/信号" in body:
            uses_signal = True
        if "事件.已完成事件" in body or "/事件/已完成事件" in body:
            uses_completed = True
        if "事件.开启" in body or "/事件/开启" in body:
            uses_active_flag = True
        if "事件.阶段" in body or "/事件/阶段" in body or "_PHASE_SEQ" in body:
            uses_stage = True
        if re.search(r"<%\s*_?\s*[\s\S]{0,600}\bif\s*\(", body):
            has_lazy_gate = True

        for loc in re.findall(r"""(?:location|_loc)\.includes\(\s*['"]([^'"]{1,32})['"]\s*\)""", body):
            if loc not in regions:
                regions.append(loc)
        for comp in re.findall(r"""completedEvent\.includes\(\s*['"]([^'"]{2,80})['"]\s*\)""", body):
            if comp not in completed_markers:
                completed_markers.append(comp)
        for sig in re.findall(r"""(?:signals|eventSignals)\.includes\(\s*['"]([^'"]{2,80})['"]\s*\)""", body):
            if sig not in signal_names:
                signal_names.append(sig)
        for sig_decl in re.findall(r"SIG_[A-Z0-9_]+\s*=\s*['\"]([^'\"]{2,80})['\"]", body):
            if sig_decl not in signal_names:
                signal_names.append(sig_decl)

        if not tier_req:
            lvl_m = re.search(r"主角\.等级['\"]?[^\n]{0,30}(<=?|>=?|===?)\s*(\d+)", body)
            if lvl_m:
                op_txt = lvl_m.group(1)
                lvl_num = lvl_m.group(2)
                if ">" in op_txt:
                    tier_req = f"检测到等级门槛判定（主角.等级 {op_txt} {lvl_num}，高阶时可能失效或分支）"
                else:
                    tier_req = f"检测到等级门槛判定（主角.等级 {op_txt} {lvl_num}）"
            else:
                tier_m = re.search(r"第[一二三四五六七1-7]层级(?:以上|以下|及以上|及以下)?", body)
                if tier_m:
                    tier_req = tier_m.group(0)

        for dep in item["brackets"]["required_dependencies"]:
            if dep not in prerequisites:
                prerequisites.append(dep)
        for exc in item["brackets"]["disabled_targets"]:
            if exc not in mutually_exclusive:
                mutually_exclusive.append(exc)

        for jp in parsed.get("json_patches") or []:
            path = str(jp.get("path") or "")
            if path and path not in patch_paths:
                patch_paths.append(path)
            if jp.get("invalid_official_op"):
                invalid_add_patches.append({"entry": item["display_name"], "patch": jp})
            if path.startswith("/事件/信号") and isinstance(jp.get("value"), str):
                if jp["value"] not in signal_names:
                    signal_names.append(jp["value"])

    if not trigger_conditions:
        if regions:
            trigger_conditions.append(f"地域触发：进入或位于「{' / '.join(regions)}」")
        if any(item["key"] for item in entries):
            entry_keys = _normalize_str_list([k for item in entries for k in item["key"]])
            trigger_conditions.append(f"关键词触发：命中 {'、'.join(entry_keys[:8])}")
        if uses_signal and signal_names:
            trigger_conditions.append(f"信号触发：读取/写入 `事件.信号`（{', '.join(signal_names[:6])}）")

    return {
        "uses_event_signal": uses_signal,
        "uses_completed_events": uses_completed,
        "uses_event_active_lock": uses_active_flag,
        "uses_stage_machine": uses_stage,
        "has_lazy_gate": has_lazy_gate,
        "signal_names": signal_names,
        "completed_markers": completed_markers,
        "regions": regions,
        "tier_requirement": tier_req,
        "trigger_conditions": trigger_conditions,
        "prerequisite_events": prerequisites,
        "mutually_exclusive_events": mutually_exclusive,
        "patch_paths": patch_paths,
        "invalid_add_patches": invalid_add_patches,
    }


def _match_official_targets(
    targets: list[str],
    official_worldbook_path: str | Path | None,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """将 `[!旧条目]` / `[>挂接目标]` 与本机只读官方世界书条目名做匹配对照。"""
    if not targets:
        return []
    path = _resolve_official_worldbook_path(official_worldbook_path, config=config)
    official_rows: list[dict[str, Any]] = []
    if path is not None:
        try:
            official_rows = _read_worldbook_entries(path)
        except (OSError, ValueError):
            official_rows = []

    matched: list[dict[str, Any]] = []
    for target in targets:
        hits = []
        for row in official_rows:
            comment = str(row.get("comment") or "")
            if target in comment:
                hits.append({"uid": row.get("uid"), "comment": comment})
        matched.append({
            "target": target,
            "official_matches": hits[:8],
            "matched_count": len(hits),
        })
    return matched


def _analyze_expansion(
    entries: list[dict[str, Any]],
    payload: dict[str, Any],
    official_worldbook_path: str | Path | None,
    *,
    expansion_title: str = "",
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    disabled_targets = _normalize_str_list(payload.get("disabled_targets"))
    replaced_targets = _normalize_str_list(payload.get("replaced_targets"))
    required_deps = _normalize_str_list(payload.get("dependencies"))
    internal_refs: list[str] = []
    override_switch_entries: list[dict[str, Any]] = []

    detected_ui = False
    detected_regex = False
    version = str(payload.get("version") or "").strip()

    for item in entries:
        br = item["brackets"]
        for t in br["disabled_targets"]:
            if t not in disabled_targets:
                disabled_targets.append(t)
        for t in br["replaced_targets"]:
            if t not in replaced_targets:
                replaced_targets.append(t)
        for d in br["required_dependencies"]:
            if expansion_title and d == expansion_title:
                if d not in internal_refs:
                    internal_refs.append(d)
            elif d not in required_deps:
                required_deps.append(d)
        if br["is_override_switch"]:
            override_switch_entries.append({
                "uid": item["uid"],
                "comment": item["clean_comment"],
                "disabled_targets": br["disabled_targets"],
                "replaced_targets": br["replaced_targets"],
            })

        body = item["clean_content"]
        if re.search(r"<style\b|<script\b|<div\s+class=|TavernHelper\.|createHtml", body, re.I):
            detected_ui = True
        if re.search(r"美化正则|regex-|正则表达式|替换正则", body, re.I):
            detected_regex = True

        if not version:
            for meta in item["strip_info"]["stripped_markers"]:
                ver = str(meta.get("cw_project_version") or "").strip()
                if ver:
                    version = ver
                    break

    has_custom_regex = bool(payload.get("has_custom_regex", detected_regex))
    has_frontend_ui = bool(payload.get("has_frontend_ui", detected_ui))
    regex_notes = str(payload.get("regex_notes") or "").strip() or (
        "检测到条目内含正则/渲染提示，请在投稿贴附上配套正则 JSON 与适用范围。"
        if has_custom_regex else "无额外自定义正则依赖。"
    )
    ui_notes = str(payload.get("ui_notes") or "").strip() or (
        "检测到前端界面/样式标签，请说明兼容的酒馆客户端及是否影响官方状态栏。"
        if has_frontend_ui else "纯世界书文本/EJS 扩展，无独立前端界面依赖。"
    )

    orders = [item["placement"]["order"] for item in entries]
    mount_order_note = str(payload.get("mount_order") or "").strip()
    if not mount_order_note:
        if override_switch_entries:
            mount_order_note = (
                f"共 {len(entries)} 条（order 区间 {min(orders)}–{max(orders)}）。"
                "挂载于官方世界书之后；含 `启用替换` 控制条，启用后将自动屏蔽对应旧条目，请勿在开局填数据阶段开启。"
            )
        else:
            mount_order_note = (
                f"共 {len(entries)} 条（order 区间 {min(orders)}–{max(orders)}）。"
                "建议作为独立扩展世界书挂载在官方世界书与 canDLC 之后，并避开开局填数据阶段。"
            )

    return {
        "version": version,
        "disabled_targets": disabled_targets,
        "replaced_targets": replaced_targets,
        "required_dependencies": required_deps,
        "internal_references": internal_refs,
        "override_switch_entries": override_switch_entries,
        "official_disabled_matches": _match_official_targets(disabled_targets, official_worldbook_path, config=config),
        "official_replaced_matches": _match_official_targets(replaced_targets, official_worldbook_path, config=config),
        "has_custom_regex": has_custom_regex,
        "has_frontend_ui": has_frontend_ui,
        "regex_notes": regex_notes,
        "ui_notes": ui_notes,
        "mount_order": mount_order_note,
    }


def _run_character_combat_audit(
    clean_content: str,
    *,
    baseline: dict[str, Any] | None,
) -> dict[str, Any]:
    tier = role_tier({"formal_markdown": clean_content})
    combat_detected = has_combat_content(clean_content)
    if not combat_detected:
        return {
            "checked": False,
            "combat_detected": False,
            "life_tier": tier,
            "protocol_version": (baseline or {}).get("protocol_version"),
            "counts": {"green": 0, "yellow": 0, "red": 0},
            "panel": None,
            "red_findings": [],
            "yellow_findings": [],
            "summary_text": "纯叙事/非战斗静态面板条目（未检测到静态技能或战斗数值面板）。",
        }
    if baseline is None:
        return {
            "checked": False,
            "combat_detected": True,
            "life_tier": tier,
            "protocol_version": None,
            "counts": {"green": 0, "yellow": 0, "red": 0},
            "panel": None,
            "red_findings": [],
            "yellow_findings": [],
            "summary_text": "检测到战斗面板内容，但当前环境未加载到 canDLC 战斗协议基线，建议连接本机酒馆后复检。",
        }

    result = check_revision(clean_content, baseline)
    counts = dict(result.get("counts") or {"green": 0, "yellow": 0, "red": 0})
    red_findings = []
    yellow_findings = []
    for card in result.get("cards") or []:
        cname = str(card.get("name") or card.get("kind") or "")
        for finding in (card.get("compliance") or {}).get("findings") or []:
            row = {
                "card": cname,
                "kind": card.get("kind"),
                "rule_id": finding.get("rule_id"),
                "reason": finding.get("reason"),
                "hint": finding.get("hint"),
            }
            if finding.get("level") == "red":
                red_findings.append(row)
            elif finding.get("level") == "yellow":
                yellow_findings.append(row)

    proto_ver = str(baseline.get("protocol_version") or "canDLC")
    tier_txt = f"第{tier}层级" if tier else "未标层级"
    if counts.get("red", 0) == 0:
        summary_text = (
            f"已通过 {proto_ver} 战斗协议预检（{tier_txt}）："
            f"绿灯 {counts.get('green', 0)} / 黄灯 {counts.get('yellow', 0)} / 红灯 0。"
        )
    else:
        summary_text = (
            f"{proto_ver} 战斗协议预检发现 {counts.get('red', 0)} 项红灯（{tier_txt}，"
            f"绿灯 {counts.get('green', 0)} / 黄灯 {counts.get('yellow', 0)}），建议投稿前按协议校准。"
        )
    return {
        "checked": True,
        "combat_detected": True,
        "life_tier": tier,
        "protocol_version": proto_ver,
        "counts": counts,
        "panel": result.get("character_panel"),
        "red_findings": red_findings,
        "yellow_findings": yellow_findings,
        "summary_text": summary_text,
    }


def _detect_character_dependencies(entries: list[dict[str, Any]], payload: dict[str, Any], combat_audit: dict[str, Any]) -> dict[str, Any]:
    explicit = _normalize_str_list(payload.get("dependencies"))
    brackets_deps = _normalize_str_list([d for item in entries for d in item["brackets"]["required_dependencies"]])
    all_body = "\n".join(item["clean_content"] for item in entries)
    explicit_candlc = payload.get("depends_on_candlc")
    inferred_candlc = bool(
        combat_audit.get("combat_detected")
        or re.search(r"canDLC|\[攻击[:：]|\[动作[:：]|巨兽系数|登神长阶", all_body)
    )
    uses_candlc = bool(explicit_candlc) if explicit_candlc is not None else inferred_candlc
    ext_deps = _normalize_str_list([*explicit, *brackets_deps])
    return {
        "uses_candlc": uses_candlc,
        "extension_dependencies": ext_deps,
        "summary": (
            ("依赖/兼容 canDLC 战斗协议" if uses_candlc else "不强依赖 canDLC（纯官方世界书可用）")
            + (f"；前置扩展/种族：{'、'.join(ext_deps)}" if ext_deps else "；无特定第三方扩展前置依赖")
        ),
    }


def _collect_private_names(
    title: str,
    entries: list[dict[str, Any]],
    payload: dict[str, Any],
    config: dict[str, Any] | None = None,
) -> list[str]:
    names: list[str] = _normalize_str_list(payload.get("private_names"))
    cfg = config
    if cfg is None:
        try:
            cfg = load_config()
        except (OSError, ValueError):
            cfg = {}
    protected = _normalize_str_list((cfg.get("protected_oc") or {}).get("protected_names"))
    for name in protected:
        if name not in names:
            names.append(name)

    # 排除当前投稿角色自身的名字，避免误报。
    self_tokens = {title}
    for part in re.split(r"[·・\s\-_/（()）]+", title):
        if len(part.strip()) >= 2:
            self_tokens.add(part.strip())
    for item in entries:
        dn = item["display_name"]
        self_tokens.add(dn)
        for part in re.split(r"[·・\s\-_/（()）]+", dn):
            if len(part.strip()) >= 2:
                self_tokens.add(part.strip())

    filtered: list[str] = []
    for candidate in names:
        if len(candidate) < 2:
            continue
        if any(candidate == tok or candidate in tok or tok in candidate for tok in self_tokens if len(tok) >= 2):
            continue
        filtered.append(candidate)
    return filtered


def _prepare_context(
    kind: str,
    payload: dict[str, Any],
    *,
    official_worldbook_path: str | Path | None = None,
    baseline: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if kind not in SUBMISSION_KINDS:
        raise ValueError(f"不支持的投稿类型: {kind!r}，仅支持 {', '.join(SUBMISSION_KINDS)}。")
    if not isinstance(payload, dict):
        raise ValueError("投稿载荷 payload 须为字典对象。")

    entries = _normalize_entries_from_payload(kind, payload)
    if not entries:
        raise ValueError("至少需要提供一条世界书条目或正文内容。")

    # 统一零执行 Node Acorn 静态解析（所有条目一次批处理）
    parser_inputs = [{"uid": item["index"], "content": item["clean_content"]} for item in entries]
    parsed_map = invoke_node_ejs_parser(parser_inputs)

    first = entries[0]
    first_parsed = parsed_map.get(first["index"], {})

    # 自动推断标题/名称
    explicit_name = str(payload.get("name") or payload.get("title") or "").strip()
    title = explicit_name or _infer_submission_title(kind, entries, parsed_map)

    author = str(payload.get("author") or "").strip() or _infer_author_from_parsed(parsed_map)
    summary = str(payload.get("summary") or payload.get("intro") or payload.get("description") or "").strip()
    origin = _parse_origin_declaration(payload)
    taxonomy = normalize_submission_taxonomy(kind, payload, strict=False)
    detected_portrait_url = _infer_portrait_url_from_parsed(parsed_map)
    if not taxonomy["cover_portrait_url"] and detected_portrait_url:
        taxonomy = {**taxonomy, "detected_portrait_url": detected_portrait_url}
    else:
        taxonomy = {**taxonomy, "detected_portrait_url": detected_portrait_url or taxonomy["cover_portrait_url"]}

    # 按类型做专项分析
    race_spec = parse_race_overview_spec(official_worldbook_path, config=config) if kind == "race" else None
    race_overview = None
    if kind == "race":
        extracted_race = _extract_race_overview_from_content(first["clean_content"], title)
        race_overview = format_race_overview_line(
            title,
            lifespan=str(payload.get("lifespan") or extracted_race.get("lifespan") or ""),
            traits=str(payload.get("traits") or extracted_race.get("traits") or ""),
            habitat=str(payload.get("habitat") or extracted_race.get("habitat") or ""),
            society=str(payload.get("society") or extracted_race.get("society") or ""),
            weakness=str(payload.get("weakness") or extracted_race.get("weakness") or ""),
            positioning=str(payload.get("positioning") or ""),
            habit=str(payload.get("habit") or ""),
            examples=str(payload.get("examples") or ""),
            classification=str(payload.get("classification") or ""),
            overview_line=str(payload.get("overview_line") or payload.get("overviewLine") or extracted_race.get("overview_line") or ""),
            spec=race_spec,
        )

    combat_audit = None
    character_deps = None
    if kind == "character":
        loaded_baseline = _load_readonly_baseline(
            baseline=baseline,
            official_worldbook_path=official_worldbook_path,
            config=config,
        )
        combat_audit = _run_character_combat_audit(first["clean_content"], baseline=loaded_baseline)
        character_deps = _detect_character_dependencies(entries, payload, combat_audit)

    event_info = None
    if kind == "event":
        for item in entries:
            item["role"] = _classify_event_entry_role(item)
        event_info = _analyze_event_protocol(entries, parsed_map, payload)

    expansion_info = None
    if kind == "expansion":
        expansion_info = _analyze_expansion(
            entries,
            payload,
            official_worldbook_path,
            expansion_title=title,
            config=config,
        )

    return {
        "kind": kind,
        "title": title,
        "author": author,
        "summary": summary,
        "origin": origin,
        "taxonomy": taxonomy,
        "entries": entries,
        "parsed_map": parsed_map,
        "race_spec": race_spec,
        "race_overview": race_overview,
        "combat_audit": combat_audit,
        "character_deps": character_deps,
        "event_info": event_info,
        "expansion_info": expansion_info,
        "payload": payload,
        "config": config,
    }
