"""汇总单个条目或一批条目的叙事与 MVU 校验结果。"""

from __future__ import annotations

import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from src.core.scanner import guess_entry_type, invoke_node_ejs_parser

from .guardrail_sources import _SEVERITY_RANK
from .mvu_guardrail import audit_mvu_paths
from .mvu_schema import (
    _EVENT_CORE_KEYS,
    _extract_extension_namespaces_from_rule_entry,
    _looks_like_event_core_typo,
    _split_mvu_path,
)
from .narrative_guardrail import audit_narrative_scale


# ---------------------------------------------------------------------------
# 模块 C：统一聚合入口（audit_entry_narrative_and_mvu）
# ---------------------------------------------------------------------------
def audit_entry_narrative_and_mvu(
    content: str,
    *,
    meta: dict[str, Any] | None = None,
    worldbook_path: str | Path | None = None,
    dlc_path: str | Path | None = None,
    candlc_path: str | Path | None = None,
    extra_allowed_prefixes: Iterable[str] | None = None,
    parsed_ejs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """一键运行生命层级叙事标尺（uid=62）与 MVU 变量路径静态校验（uid=7），返回标准聚合报告。"""
    m = dict(meta or {})
    scale_res = audit_narrative_scale(
        content,
        level=m.get("level"),
        life_tier=m.get("life_tier") if m.get("life_tier") is not None else m.get("lifeTier"),
        race=m.get("race"),
        age=m.get("age"),
        is_protagonist=bool(m.get("is_protagonist", False)),
        entry_type=m.get("entry_type"),
        comment=str(m.get("comment") or ""),
        worldbook_path=worldbook_path,
    )
    merged_extra: list[str] = []
    for source_prefixes in (extra_allowed_prefixes, m.get("extra_allowed_prefixes")):
        if source_prefixes:
            for item in source_prefixes:
                if item and item not in merged_extra:
                    merged_extra.append(item)
    mvu_res = audit_mvu_paths(
        content,
        extra_allowed_prefixes=merged_extra or None,
        worldbook_path=worldbook_path,
        candlc_path=candlc_path,
        dlc_path=dlc_path,
        comment=str(m.get("comment") or ""),
        parsed_ejs=parsed_ejs,
    )

    findings = sorted(
        [*scale_res["findings"], *mvu_res["findings"]],
        key=lambda f: (-_SEVERITY_RANK.get(f["severity"], 0), f.get("line") or 0, f["rule_id"]),
    )
    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    infos = sum(1 for f in findings if f["severity"] == "info")
    status = "error" if errors > 0 else ("warning" if warnings > 0 else "ok")
    level_color = "red" if errors > 0 else ("yellow" if warnings > 0 else "green")

    return {
        "summary": {
            "errors": errors,
            "warnings": warnings,
            "infos": infos,
            "status": status,
            "level": level_color,
        },
        "meta": scale_res["meta"],
        "scale_reference": scale_res["scale_reference"],
        "mvu_paths_checked": mvu_res["mvu_paths_checked"],
        "findings": findings,
        "sources": {
            "scale_baseline_source": scale_res["source"],
            "mvu_schema_source": mvu_res["source"],
            "extension_namespaces": mvu_res["extension_namespaces"],
        },
    }


def _collect_batch_declared_prefixes(entries: list[dict[str, Any]]) -> set[str]:
    """静态汇总本批 [mvu_update] / variables_update_rules 条目中合法声明的扩展命名空间。"""
    prefixes: set[str] = set()
    for entry in entries:
        uid = entry.get("uid")
        if str(uid) == "7":
            continue
        cmt = str(entry.get("comment") or "")
        content = str(entry.get("content") or "")
        if not content:
            continue
        is_rule = (
            "mvu_update" in cmt.lower()
            or "variables_update_rules:" in content
            or "变量更新规则补充" in content
            or "变量更新规则" in cmt
        )
        if not is_rule:
            continue
        _, declared, _ = _extract_extension_namespaces_from_rule_entry(content, cmt, cmt or "当前批量条目")
        for pref in declared:
            segs, canon, _ = _split_mvu_path(pref)
            if not segs or not canon:
                continue
            if segs[0] == "事件":
                if len(segs) < 2 or segs[1] in _EVENT_CORE_KEYS or _looks_like_event_core_typo(segs[1]) is not None:
                    continue
            prefixes.add(canon)
    return prefixes


def audit_entries_batch(
    entries: list[dict[str, Any]],
    *,
    worldbook_path: str | Path | None = None,
    dlc_path: str | Path | None = None,
    candlc_path: str | Path | None = None,
    extra_allowed_prefixes: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """批量校验世界书/DLC 条目列表（单次 Node AST 批解析，显著提速全库体检）。"""
    # 不污染调用方传入的集合：合并外部白名单与本批规则条目声明的合法扩展命名空间
    batch_extra_set: set[str] = set(str(p) for p in (extra_allowed_prefixes or ()) if p)
    batch_extra_set.update(_collect_batch_declared_prefixes(entries))
    merged_extra_prefixes: list[str] | None = sorted(batch_extra_set) if batch_extra_set else None

    need_parse = [
        {"uid": idx, "content": str(e.get("content", ""))}
        for idx, e in enumerate(entries)
        if "<%" in str(e.get("content", "")) or '"op"' in str(e.get("content", ""))
    ]
    parsed_by_idx: dict[int, dict[str, Any]] = {}
    if need_parse:
        try:
            parsed_by_idx = invoke_node_ejs_parser(need_parse)
        except (OSError, ValueError, subprocess.SubprocessError):
            parsed_by_idx = {}

    results: list[dict[str, Any]] = []
    for idx, entry in enumerate(entries):
        cmt = str(entry.get("comment", ""))
        content = str(entry.get("content", ""))
        meta = dict(entry.get("meta") or {})
        meta.setdefault("comment", cmt)
        meta.setdefault("entry_type", guess_entry_type(cmt) if cmt else "通用")
        report = audit_entry_narrative_and_mvu(
            content,
            meta=meta,
            worldbook_path=worldbook_path,
            dlc_path=dlc_path,
            candlc_path=candlc_path,
            extra_allowed_prefixes=merged_extra_prefixes,
            parsed_ejs=parsed_by_idx.get(idx, {}),
        )
        results.append(
            {
                "uid": entry.get("uid"),
                "comment": cmt,
                **report,
            }
        )
    return results
