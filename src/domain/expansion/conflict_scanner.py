"""对照参考世界书汇总扩展兼容性与替换建议。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .conflict_rules import _detect_candlc_alerts, _detect_structural_findings
from .directives import _GENERIC_SUBCHAPTER_TITLES, _norm_compare_key, build_enable_replace_comment
from .reference_books import (
    _build_reference_index,
    _extract_entry_descriptor,
    _infer_pack_expansion_name,
    _load_entries_from_source,
    _match_directive_target,
    _recommended_tag_for_official_desc,
    _resolve_reference_books,
    _suggest_similar_targets,
)
from .worldbook_entries import SCHEMA_VERSION, _dedupe_clean_list, verify_expansion_entries_ejs


def scan_expansion_conflicts(
    expansion_source: Path | str | dict[str, Any] | Sequence[dict[str, Any]],
    *,
    official_worldbook: Path | str | dict[str, Any] | Sequence[dict[str, Any]] | None = None,
    candlc_framework: Path | str | dict[str, Any] | Sequence[dict[str, Any]] | None = None,
    primary_dlc: Path | str | dict[str, Any] | Sequence[dict[str, Any]] | None = None,
    bound_worldbook: Any = None,
    config_path: Path | None = None,
    run_ejs_check: bool = True,
    scan_disabled: bool = True,
) -> dict[str, Any]:
    """只读扫描扩展包与本机官方世界书、`canDLC` 和现装 DLC 的四类冲突，并给出推荐替换标签清单。"""
    raw_entries, source_info = _load_entries_from_source(expansion_source, label="待扫描扩展包")
    if isinstance(expansion_source, dict) and expansion_source.get("expansion_name"):
        fallback_name = str(expansion_source["expansion_name"])
    elif isinstance(expansion_source, (str, Path)):
        fallback_name = Path(expansion_source).stem
    else:
        fallback_name = ""
    expansion_name = _infer_pack_expansion_name(raw_entries, fallback=fallback_name)

    books, sources_checked = _resolve_reference_books(
        official_worldbook=official_worldbook,
        candlc_framework=candlc_framework,
        primary_dlc=primary_dlc,
        **({"bound_worldbook": bound_worldbook} if bound_worldbook is not None else {}),
        config_path=config_path,
    )
    index = _build_reference_index(books, self_expansion_name=expansion_name)

    all_descs = [_extract_entry_descriptor(e, "expansion") for e in raw_entries]
    exp_descs = all_descs if scan_disabled else [desc for desc in all_descs if not desc["disable"]]

    # ------------------------------------------------------------------
    # 维度 1：显式替换/互斥/依赖声明核验
    # ------------------------------------------------------------------
    control_entries: list[dict[str, Any]] = []
    inline_directive_entries: list[dict[str, Any]] = []
    declared_disable: list[str] = []
    declared_replace: list[str] = []
    declared_require: list[str] = []
    verifications: list[dict[str, Any]] = []

    declared_replace_hits: dict[str, list[dict[str, Any]]] = {}
    declared_disable_hits: dict[str, list[dict[str, Any]]] = {}
    covered_ref_keys: set[tuple[str, str]] = set()

    pack_self_names: set[str] = set()
    if expansion_name:
        pack_self_names.add(expansion_name)
    for d in exp_descs:
        if d["expansion_name"]:
            pack_self_names.add(d["expansion_name"])
        if d["base_title"]:
            pack_self_names.add(d["base_title"])

    for desc in exp_descs:
        parsed = desc["parsed"]
        if parsed["is_enable_replace"]:
            control_entries.append(
                {
                    "uid": desc["uid"],
                    "comment": desc["comment"],
                    "order": desc["order"],
                    "constant": desc["constant"],
                    "disable": desc["disable"],
                    "disable_targets": list(parsed["disable_targets"]),
                    "replace_targets": list(parsed["replace_targets"]),
                }
            )
        elif parsed["directive_mode"] == "inline_replace":
            inline_directive_entries.append(
                {
                    "uid": desc["uid"],
                    "comment": desc["comment"],
                    "disable_targets": list(parsed["disable_targets"]),
                    "replace_targets": list(parsed["replace_targets"]),
                }
            )

        for target in parsed["replace_targets"]:
            if target not in declared_replace:
                declared_replace.append(target)
            hits, match_mode = _match_directive_target(target, index)
            declared_replace_hits[target] = hits
            for h in hits:
                covered_ref_keys.add((h["source_book"], str(h["uid"])))
            if hits:
                verifications.append(
                    {
                        "directive_kind": "replace",
                        "syntax": f"[>{target}]",
                        "target": target,
                        "declared_in_uid": desc["uid"],
                        "declared_in_comment": desc["comment"],
                        "status": "resolved",
                        "severity": "info",
                        "match_mode": match_mode,
                        "match_count": len(hits),
                        "matched_entries": [
                            {
                                "source_book": h["source_book"],
                                "uid": h["uid"],
                                "comment": h["comment"],
                                "currently_disabled": h["disable"],
                            }
                            for h in hits
                        ],
                        "suggestions": [],
                    }
                )
            else:
                suggestions = _suggest_similar_targets(target, index)
                verifications.append(
                    {
                        "directive_kind": "replace",
                        "syntax": f"[>{target}]",
                        "target": target,
                        "declared_in_uid": desc["uid"],
                        "declared_in_comment": desc["comment"],
                        "status": "unresolved",
                        "severity": "warning",
                        "match_mode": "none",
                        "match_count": 0,
                        "matched_entries": [],
                        "suggestions": suggestions,
                        "message": (
                            f"替换目标 `[>{target}]` 在本机官方世界书/现装 DLC 中未找到精确匹配。"
                            + (
                                f"最相近候选：{suggestions[0]['target_name']} (uid={suggestions[0]['sample_uids'][:3]})"
                                if suggestions
                                else ""
                            )
                        ),
                    }
                )

        for target in parsed["disable_targets"]:
            if target not in declared_disable:
                declared_disable.append(target)
            hits, match_mode = _match_directive_target(target, index)
            declared_disable_hits[target] = hits
            for h in hits:
                covered_ref_keys.add((h["source_book"], str(h["uid"])))
            if hits:
                verifications.append(
                    {
                        "directive_kind": "disable",
                        "syntax": f"[!{target}]",
                        "target": target,
                        "declared_in_uid": desc["uid"],
                        "declared_in_comment": desc["comment"],
                        "status": "resolved",
                        "severity": "info",
                        "match_mode": match_mode,
                        "match_count": len(hits),
                        "matched_entries": [
                            {
                                "source_book": h["source_book"],
                                "uid": h["uid"],
                                "comment": h["comment"],
                                "currently_disabled": h["disable"],
                            }
                            for h in hits
                        ],
                        "suggestions": [],
                    }
                )
            else:
                suggestions = _suggest_similar_targets(target, index)
                top_cand = suggestions[0] if suggestions else None
                top_score = top_cand["score"] if top_cand else 0.0
                looks_like_legacy_version = bool(re.search(r"[0-9一二三四五六七]+$", target))
                exp_stem = re.sub(r"[0-9vV.\-_一二三四五六七]+$", "", expansion_name).strip()
                target_stem = re.sub(r"[0-9vV.\-_一二三四五六七]+$", "", target).strip()
                is_self_predecessor = bool(exp_stem and target_stem and exp_stem == target_stem)
                top_already_replaced = bool(
                    top_cand and top_cand["target_name"] in parsed["replace_targets"]
                )
                if top_score >= 0.72 and not looks_like_legacy_version and not is_self_predecessor and not top_already_replaced:
                    status = "suspected_typo"
                    severity = "warning"
                    msg = (
                        f"禁用目标 `[!{target}]` 未精确命中，疑似拼写失配；"
                        f"最相近真实条目：{top_cand['target_name']} (uid={top_cand['sample_uids'][:3]})"
                    )
                else:
                    status = "external_or_uninstalled"
                    severity = "info"
                    msg = f"互斥声明 `[!{target}]` 指向本机当前未安装的旧版或外部扩展，属于安全预防性互斥标签。"
                verifications.append(
                    {
                        "directive_kind": "disable",
                        "syntax": f"[!{target}]",
                        "target": target,
                        "declared_in_uid": desc["uid"],
                        "declared_in_comment": desc["comment"],
                        "status": status,
                        "severity": severity,
                        "match_mode": "none",
                        "match_count": 0,
                        "matched_entries": [],
                        "suggestions": suggestions,
                        "message": msg,
                    }
                )

        for target in parsed["require_targets"]:
            if target not in declared_require:
                declared_require.append(target)
            if target in pack_self_names:
                verifications.append(
                    {
                        "directive_kind": "require",
                        "syntax": f"[<{target}]",
                        "target": target,
                        "declared_in_uid": desc["uid"],
                        "declared_in_comment": desc["comment"],
                        "status": "resolved_internal",
                        "severity": "info",
                        "match_mode": "internal_pack",
                        "match_count": 1,
                        "matched_entries": [],
                        "suggestions": [],
                    }
                )
                continue
            hits, match_mode = _match_directive_target(target, index)
            if hits:
                verifications.append(
                    {
                        "directive_kind": "require",
                        "syntax": f"[<{target}]",
                        "target": target,
                        "declared_in_uid": desc["uid"],
                        "declared_in_comment": desc["comment"],
                        "status": "resolved",
                        "severity": "info",
                        "match_mode": match_mode,
                        "match_count": len(hits),
                        "matched_entries": [
                            {
                                "source_book": h["source_book"],
                                "uid": h["uid"],
                                "comment": h["comment"],
                                "currently_disabled": h["disable"],
                            }
                            for h in hits[:8]
                        ],
                        "suggestions": [],
                    }
                )
            else:
                suggestions = _suggest_similar_targets(target, index)
                verifications.append(
                    {
                        "directive_kind": "require",
                        "syntax": f"[<{target}]",
                        "target": target,
                        "declared_in_uid": desc["uid"],
                        "declared_in_comment": desc["comment"],
                        "status": "missing_dependency",
                        "severity": "warning",
                        "match_mode": "none",
                        "match_count": 0,
                        "matched_entries": [],
                        "suggestions": suggestions,
                        "message": f"前置依赖 `[<{target}]` 在本机世界书与扩展包内均未找到。",
                    }
                )

    # ------------------------------------------------------------------
    # 维度 2：隐性标题/关键词碰撞检测 & 推荐追加替换标签
    # ------------------------------------------------------------------
    implicit_collisions: list[dict[str, Any]] = []
    seen_collisions: set[tuple[Any, str, Any]] = set()
    recommended_replace_targets: list[str] = []
    recommended_disable_targets: list[str] = []

    # 重点扫描官方世界书（以及非同扩展现装 DLC），跳过 canDLC（由第 3 维独立预警）
    compare_targets = [
        d for d in index["descriptors"]
        if d["source_book"] in ("official_worldbook", "primary_dlc")
        or str(d["source_book"]).startswith("bound_worldbook")
    ]

    for desc in exp_descs:
        if desc["parsed"]["is_enable_replace"]:
            continue
        exp_base = desc["base_title"]
        exp_keys = set(desc["specific_keys"])
        exp_sub_tags = set(desc["parsed"]["sub_tags"])

        for ref in compare_targets:
            ref_key = (ref["source_book"], str(ref["uid"]))
            if ref_key in covered_ref_keys:
                continue

            collision_reasons: list[str] = []
            shared_keys = sorted(exp_keys & set(ref["specific_keys"]))

            # A. 精确标题碰撞（排除不同势力下的通用子章节如 `政治与社会`）
            if exp_base and ref["base_title"] and len(exp_base) >= 2:
                exp_norm = _norm_compare_key(exp_base)
                ref_norm = _norm_compare_key(ref["base_title"])
                if exp_norm and exp_norm == ref_norm:
                    if exp_base in _GENERIC_SUBCHAPTER_TITLES:
                        # 通用子章节仅在同势力/同实体或共享专有关键词时判为碰撞
                        same_group = bool(
                            desc["entity_prefix"]
                            and (desc["entity_prefix"] in ref["group_brackets"] or desc["entity_prefix"] == ref["entity_prefix"])
                        )
                        if same_group or len(shared_keys) >= 2:
                            collision_reasons.append("title_exact_contextual")
                    else:
                        # 若均为种族/组织/区域条目，核查分类不冲突
                        if ref["category"] == "种族" and ("种族" in exp_sub_tags or desc["category"] == "种族" or shared_keys):
                            collision_reasons.append("title_exact")
                        elif ref["category"] != "种族":
                            collision_reasons.append("title_exact")

            # B. 复合标题前缀实体直接碰撞官方势力群组（如 `精灵王庭-总览` 忘记声明 `[>精灵王庭]`）
            if (
                not collision_reasons
                and desc["entity_prefix"]
                and ref["source_book"] == "official_worldbook"
                and desc["entity_prefix"] in ref["group_brackets"]
            ):
                # 仅对官方群组内同名或同章节条目报碰撞，避免每条重复匹配 34 次
                sub_tail = exp_base.split("-", 1)[1].strip() if "-" in exp_base else ""
                if sub_tail and (
                    sub_tail == ref["base_title"]
                    or ref["base_title"].endswith(sub_tail)
                    or sub_tail.endswith(ref["base_title"])
                ):
                    collision_reasons.append("entity_group_collision")

            # C. 专有核心关键词高度重合
            if not collision_reasons and exp_keys and ref["specific_keys"] and shared_keys:
                min_len = min(len(exp_keys), len(ref["specific_keys"]))
                overlap_ratio = len(shared_keys) / min_len if min_len else 0.0
                # 仅当官方条目单主词精确重合（如 `['精灵']`/`['无尽地城']` 且为专有词且处于首触发词），或 >=2 个专有词高度重合
                single_anchor_hit = (
                    len(ref["specific_keys"]) == 1
                    and len(shared_keys) == 1
                    and ref["specific_keys"][0] in exp_keys
                    and (
                        ref["specific_keys"][0] == (desc["specific_keys"][0] if desc["specific_keys"] else "")
                        or ref["specific_keys"][0] in exp_base
                    )
                )
                if (len(shared_keys) >= 2 and overlap_ratio >= 0.5) or single_anchor_hit:
                    # 仅对官方世界书或明显同主题外部条目报关键词碰撞
                    if ref["source_book"] == "official_worldbook":
                        collision_reasons.append("keyword_overlap")

            if not collision_reasons:
                continue

            ckey = (desc["uid"], ref["source_book"], ref["uid"])
            if ckey in seen_collisions:
                continue
            seen_collisions.add(ckey)

            rec_target = _recommended_tag_for_official_desc(ref)
            if ref["source_book"] == "official_worldbook":
                rec_directive = f"[>{rec_target}]"
                if rec_target and rec_target not in declared_replace and rec_target not in recommended_replace_targets:
                    recommended_replace_targets.append(rec_target)
            else:
                rec_directive = f"[!{rec_target}]"
                if rec_target and rec_target not in declared_disable and rec_target not in recommended_disable_targets:
                    recommended_disable_targets.append(rec_target)

            implicit_collisions.append(
                {
                    "severity": "warning" if ref["source_book"] == "official_worldbook" else "info",
                    "collision_types": collision_reasons,
                    "entry_uid": desc["uid"],
                    "entry_comment": desc["comment"],
                    "entry_disabled": desc["disable"],
                    "target_source_book": ref["source_book"],
                    "target_uid": ref["uid"],
                    "target_comment": ref["comment"],
                    "target_currently_disabled": ref["disable"],
                    "shared_keywords": shared_keys,
                    "recommended_directive": rec_directive,
                    "recommended_target": rec_target,
                }
            )

    merged_replace_targets = _dedupe_clean_list([*declared_replace, *recommended_replace_targets], strip_prefixes=">＞")
    merged_disable_targets = _dedupe_clean_list([*declared_disable, *recommended_disable_targets], strip_prefixes="!！")
    recommended_tags = [f"[>{t}]" for t in recommended_replace_targets] + [f"[!{t}]" for t in recommended_disable_targets]
    suggested_comment = (
        build_enable_replace_comment(
            expansion_name or "未命名扩展",
            disable_targets=merged_disable_targets,
            replace_targets=merged_replace_targets,
        )
        if (merged_replace_targets or merged_disable_targets or expansion_name)
        else ""
    )

    # ------------------------------------------------------------------
    # 维度 3：canDLC 协议红线预警
    # ------------------------------------------------------------------
    candlc_descs = [d for d in index["descriptors"] if d["source_book"] == "candlc_framework"]
    candlc_alerts = _detect_candlc_alerts(
        exp_descs,
        candlc_descs,
        declared_replace_hits,
        declared_disable_hits,
    )

    # ------------------------------------------------------------------
    # 维度 4：UID / order / MVU 命名空间 / 工坊头残留体检
    # ------------------------------------------------------------------
    structural_findings, workshop_residue_count = _detect_structural_findings(
        raw_entries,
        all_descs,
        books.get("official_worldbook", []),
        scan_disabled=scan_disabled,
    )

    # ------------------------------------------------------------------
    # 维度 5（伴随静态校验）：EJS 零执行 AST 预检
    # ------------------------------------------------------------------
    ejs_validation = (
        verify_expansion_entries_ejs(raw_entries)
        if run_ejs_check
        else {"ok": True, "checked_count": 0, "ejs_entry_count": 0, "errors": [], "warnings": [], "results_by_uid": {}}
    )

    # 汇总统一扁平化 findings
    findings: list[dict[str, Any]] = []
    for v in verifications:
        if v["severity"] in ("critical", "warning"):
            findings.append(
                {
                    "dimension": "directive_verification",
                    "severity": v["severity"],
                    "code": f"DIR-{v['status'].upper()}",
                    "title": f"替换/互斥声明 `{v['syntax']}` 核验异常（{v['status']}）",
                    "detail": v.get("message") or "",
                    "entry_uid": v["declared_in_uid"],
                    "suggestions": v.get("suggestions") or [],
                }
            )
    for col in implicit_collisions:
        findings.append(
            {
                "dimension": "implicit_collision",
                "severity": col["severity"],
                "code": "IMP-COLLISION-" + "+".join(col["collision_types"]).upper(),
                "title": f"隐性碰撞：「{col['entry_comment']}」与「{col['target_comment']}」",
                "detail": (
                    f"未在启用替换中声明接管官方/已装条目 uid={col['target_uid']}（类型：{','.join(col['collision_types'])}）；"
                    f"建议追加 `{col['recommended_directive']}`。"
                ),
                "entry_uid": col["entry_uid"],
                "target_uid": col["target_uid"],
                "recommended_directive": col["recommended_directive"],
            }
        )
    for alert in candlc_alerts:
        findings.append(
            {
                "dimension": "candlc_protocol",
                "severity": alert["severity"],
                "code": alert["rule_id"],
                "title": f"canDLC 协议预警：{alert['entry_comment']}",
                "detail": alert["message"],
                "entry_uid": alert["entry_uid"],
                "affected_candlc_uids": alert["affected_candlc_uids"],
                "evidence": alert["evidence"],
            }
        )
    for st in structural_findings:
        findings.append(
            {
                "dimension": "structural",
                "severity": st["severity"],
                "code": st["code"],
                "title": st["title"],
                "detail": st["detail"],
                "entry_uid": st.get("uid"),
            }
        )
    for err in ejs_validation.get("errors") or []:
        findings.append(
            {
                "dimension": "ejs_static",
                "severity": "critical",
                "code": "EJS-SYNTAX-ERROR",
                "title": f"静态 EJS 语法错误（uid={err['uid']}）",
                "detail": err["detail"],
                "entry_uid": err["uid"],
            }
        )
    for warn in ejs_validation.get("warnings") or []:
        findings.append(
            {
                "dimension": "ejs_static",
                "severity": "warning",
                "code": "EJS-" + str(warn.get("kind") or "WARNING").upper(),
                "title": f"静态 EJS 安全提示（uid={warn['uid']}）",
                "detail": warn["detail"],
                "entry_uid": warn["uid"],
            }
        )

    critical_count = sum(1 for f in findings if f["severity"] == "critical")
    warning_count = sum(1 for f in findings if f["severity"] == "warning")
    info_count = sum(1 for f in findings if f["severity"] == "info")
    status = "critical" if critical_count > 0 else "warning" if warning_count > 0 else "clean"

    return {
        "schema_version": SCHEMA_VERSION,
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "expansion_name": expansion_name,
        "source": source_info,
        "entry_count": len(raw_entries),
        "enabled_entry_count": sum(1 for d in exp_descs if not d["disable"]),
        "sources_checked": sources_checked,
        "summary": {
            "status": status,
            "critical_count": critical_count,
            "warning_count": warning_count,
            "info_count": info_count,
            "has_enable_replace_entry": len(control_entries) > 0,
            "has_candlc_conflict": len(candlc_alerts) > 0,
            "candlc_critical_count": sum(1 for a in candlc_alerts if a["severity"] == "critical"),
            "candlc_warning_count": sum(1 for a in candlc_alerts if a["severity"] == "warning"),
            "requires_combat_extension_confirmation": len(candlc_alerts) > 0,
            "implicit_collision_count": len(implicit_collisions),
            "workshop_meta_residue_count": workshop_residue_count,
            "ejs_ok": bool(ejs_validation["ok"]),
        },
        "directives": {
            "control_entries": control_entries,
            "inline_directive_entries": inline_directive_entries,
            "declared_disable_targets": declared_disable,
            "declared_replace_targets": declared_replace,
            "declared_require_targets": declared_require,
            "verifications": verifications,
        },
        "implicit_collisions": implicit_collisions,
        "recommended_directives": {
            "replace_targets": recommended_replace_targets,
            "disable_targets": recommended_disable_targets,
            "tags": recommended_tags,
            "merged_replace_targets": merged_replace_targets,
            "merged_disable_targets": merged_disable_targets,
            "suggested_enable_replace_comment": suggested_comment,
        },
        "candlc_alerts": candlc_alerts,
        "structural_findings": structural_findings,
        "installed_counterparts": index["installed_counterparts"],
        "ejs_validation": {
            "ok": ejs_validation["ok"],
            "checked_count": ejs_validation["checked_count"],
            "ejs_entry_count": ejs_validation["ejs_entry_count"],
            "errors": ejs_validation["errors"],
            "warnings": ejs_validation["warnings"],
        },
        "findings": findings,
    }
