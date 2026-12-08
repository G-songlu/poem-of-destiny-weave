"""生成安装指引并编译可独立使用的扩展世界书。"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.core.safety import assert_writable_path, safe_write_text, sha256_text
from src.domain.character.independent_oc import _EXTRA_FIELDS as WORKSHOP_EXTRA_FIELDS

from .conflict_rules import CANDLC_WARNING_SUFFIX, _WORKSHOP_BODY_STRIP_RE, _WS_PREFIX_RE
from .conflict_scanner import scan_expansion_conflicts
from .directives import generate_enable_replace_entry, parse_expansion_directives
from .reference_books import _extract_raw_entries
from .worldbook_entries import (
    ExpansionCompileError,
    SCHEMA_VERSION,
    _clean_tag_token,
    _dedupe_clean_list,
    _deterministic_uid,
    _normalize_worldbook_entry,
    _validate_uid,
    verify_expansion_entries_ejs,
)


# ============================================================================
# 四、独立兼容扩展世界书整包编译器 (`compile_expansion_worldbook`)
# ============================================================================


def _strip_workshop_metadata_from_entry(entry: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """安全剥离单条目中的第三方 `poem-workshop-meta` 正文头、`extra.cw_*` 键与 `[WS]` 前缀。"""
    cleaned = copy.deepcopy(entry)
    changed = False

    content = str(cleaned.get("content") or "")
    stripped_content = _WORKSHOP_BODY_STRIP_RE.sub("", content)
    if stripped_content != content:
        cleaned["content"] = stripped_content
        changed = True

    from src.domain.expansion.installed_catalog import strip_ws_prefix

    for field in ("comment", "name"):
        val = cleaned.get(field)
        if isinstance(val, str) and val:
            stripped_val = strip_ws_prefix(val)
            if stripped_val != val:
                cleaned[field] = stripped_val
                changed = True

    extra = cleaned.get("extra")
    if isinstance(extra, dict):
        removed_keys = [k for k in tuple(extra) if k in WORKSHOP_EXTRA_FIELDS or str(k).startswith("cw_")]
        for k in removed_keys:
            del extra[k]
            changed = True
        if not extra:
            del cleaned["extra"]

    extensions = cleaned.get("extensions")
    if isinstance(extensions, dict):
        removed_ext = [k for k in tuple(extensions) if str(k).startswith("cw_") or k == "fate_project_name"]
        for k in removed_ext:
            del extensions[k]
            changed = True

    for key in tuple(cleaned):
        if str(key).startswith("cw_") or key == "fate_project_name":
            del cleaned[key]
            changed = True

    return cleaned, changed


def apply_recommended_directives(
    expansion_name: str,
    entries: Sequence[dict[str, Any]] | dict[str, Any],
    scan_report: dict[str, Any],
    *,
    extra_disable_targets: Sequence[str] = (),
    extra_replace_targets: Sequence[str] = (),
    control_order: int = 10,
    content_notes: str = "",
    preserve_control_fields: bool = False,
) -> list[dict[str, Any]]:
    """根据冲突扫描报告自动补全或升级扩展包中的 `启用替换` 控制条目（不原地修改入参）。"""
    clean_name = _clean_tag_token(expansion_name or scan_report.get("expansion_name") or "")
    if not clean_name:
        raise ValueError("自动补全启用替换时必须提供有效的扩展名称。")

    entry_list = [copy.deepcopy(e) for e in _extract_raw_entries(entries)]
    rec = scan_report.get("recommended_directives") or {}
    directives = scan_report.get("directives") or {}

    merged_disables = _dedupe_clean_list(
        [
            *(directives.get("declared_disable_targets") or ()),
            *(rec.get("disable_targets") or ()),
            *extra_disable_targets,
        ],
        strip_prefixes="!！",
    )
    merged_replaces = _dedupe_clean_list(
        [
            *(directives.get("declared_replace_targets") or ()),
            *(rec.get("replace_targets") or ()),
            *extra_replace_targets,
        ],
        strip_prefixes=">＞",
    )

    existing_idx = None
    existing_uid = None
    existing_order = control_order
    for idx, entry in enumerate(entry_list):
        parsed = parse_expansion_directives(str(entry.get("comment") or ""))
        if preserve_control_fields and entry.get("disable"):
            continue
        if parsed["is_enable_replace"]:
            existing_idx = idx
            existing_uid = _validate_uid(entry.get("uid"))
            if isinstance(entry.get("order"), (int, float)):
                existing_order = int(entry["order"])
            break

    control_entry = generate_enable_replace_entry(
        clean_name,
        disable_targets=merged_disables,
        replace_targets=merged_replaces,
        order=existing_order,
        content_notes=content_notes,
        uid=existing_uid,
        validate_ejs=True,
    )

    if existing_idx is not None:
        if preserve_control_fields:
            current = entry_list[existing_idx]
            control_entry = {**current, "comment": control_entry["comment"],
                             **({"content": control_entry["content"]} if content_notes else {})}
        entry_list[existing_idx] = control_entry
    else:
        entry_list.insert(0, control_entry)
    return entry_list


def _build_install_guide(
    expansion_name: str,
    compiled_entries: list[dict[str, Any]],
    conflict_report: dict[str, Any],
) -> dict[str, Any]:
    """生成给玩家与前端展板直接阅读的安装/开关指引摘要。"""
    control = next(
        (e for e in compiled_entries if parse_expansion_directives(e["comment"])["is_enable_replace"]),
        None,
    )
    manual_disable_entries: list[dict[str, Any]] = []
    seen_manual: set[tuple[str, str]] = set()
    for v in conflict_report["directives"]["verifications"]:
        if v["directive_kind"] in ("replace", "disable") and v["status"] == "resolved":
            for m in v["matched_entries"]:
                key = (m["source_book"], str(m["uid"]))
                if key not in seen_manual:
                    seen_manual.add(key)
                    manual_disable_entries.append(m)

    mvu_entries = [
        {"uid": e["uid"], "comment": e["comment"], "order": e["order"]}
        for e in compiled_entries
        if parse_expansion_directives(e["comment"])["is_mvu_update"]
    ]

    steps = [
        f"1. 将独立世界书导入 SillyTavern / TauriTavern 并作为附加世界书挂载（严禁覆盖修改官方 `世界书` 或 `canDLC` 原件）。",
    ]
    if control is not None:
        steps.append(
            f"2. 保持控制条目「{control['comment']}」（uid={control['uid']}）处于常驻启用状态（constant=true, disable=false）。"
        )
        if manual_disable_entries:
            steps.append(
                f"3. 若未启用自动替换脚本，请在原世界书中手动关闭本次接管的 {len(manual_disable_entries)} 条旧条目，避免同主题双份注入。"
            )
    else:
        steps.append("2. 本扩展未附带 `启用替换` 控制条，将与官方世界书纯增量共存。")

    if mvu_entries:
        steps.append(
            "4. 本扩展包含 `[mvu_update]` 变量规则，请确保已开启官方 `[本体][变量]公共函数` 与 ST-Prompt-Template 模板支持。"
        )

    if conflict_report["summary"]["has_candlc_conflict"]:
        steps.append(
            f"协议确认提醒：扫描到 {len(conflict_report['candlc_alerts'])} 项 `canDLC` 协议冲突/耦合项；{CANDLC_WARNING_SUFFIX}。"
        )
    else:
        steps.append("`canDLC` 协议兼容性：未检测到对默认战斗协议、核心数值表、品质效果限定或心之壁的冲突覆写。")

    return {
        "expansion_name": expansion_name,
        "recommended_filename": f"独立扩展-{re.sub(r'[<>:\"/\\\\|?*\\x00-\\x1f]', '_', expansion_name)[:60]}.json",
        "mount_mode": "standalone_additional_worldbook",
        "control_entry": (
            {"uid": control["uid"], "comment": control["comment"], "order": control["order"]}
            if control is not None
            else None
        ),
        "manual_disable_targets": manual_disable_entries,
        "mvu_entries": mvu_entries,
        "candlc_compatible": not conflict_report["summary"]["has_candlc_conflict"],
        "steps": steps,
    }


def compile_expansion_worldbook(
    expansion_name: str,
    entries: Sequence[dict[str, Any]] | dict[str, Any],
    *,
    output_path: str | Path | None = None,
    disable_targets: Sequence[str] = (),
    replace_targets: Sequence[str] = (),
    auto_complete_replace: bool = False,
    auto_complete_disable: bool = False,
    ensure_enable_replace: bool = True,
    strip_workshop_meta: bool = True,
    control_order: int = 10,
    control_notes: str = "",
    allow_candlc_override: bool = False,
    strict_candlc_guard: bool = False,
    scan_disabled: bool = True,
    official_worldbook: Path | str | dict[str, Any] | Sequence[dict[str, Any]] | None = None,
    candlc_framework: Path | str | dict[str, Any] | Sequence[dict[str, Any]] | None = None,
    primary_dlc: Path | str | dict[str, Any] | Sequence[dict[str, Any]] | None = None,
    bound_worldbook: Any = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """将多条目扩展树 + `启用替换` 控制条编译为标准独立兼容扩展世界书 `.json`（`{"entries": {...}}`）。

    所有磁盘写入强制经 `assert_writable_path` 校验，所有 EJS 经 `parse_ejs.mjs` 静态校验通过后方可写出。
    """
    clean_name = _clean_tag_token(expansion_name)
    if not clean_name:
        raise ValueError("编译扩展世界书时扩展名称不能为空。")

    raw_list = [copy.deepcopy(e) for e in _extract_raw_entries(entries)]
    if not raw_list:
        raise ValueError("待编译的扩展条目列表为空。")

    # 1. 可选剥离第三方工坊头与 [WS] 前缀
    stripped_uids: list[Any] = []
    if strip_workshop_meta:
        cleaned_list: list[dict[str, Any]] = []
        for entry in raw_list:
            cleaned, changed = _strip_workshop_metadata_from_entry(entry)
            if changed:
                stripped_uids.append(entry.get("uid"))
            cleaned_list.append(cleaned)
        working_entries = cleaned_list
    else:
        working_entries = raw_list

    # 2. 预扫描冲突与指令
    pre_report = scan_expansion_conflicts(
        {"expansion_name": clean_name, "entries": working_entries},
        official_worldbook=official_worldbook,
        candlc_framework=candlc_framework,
        primary_dlc=primary_dlc,
        bound_worldbook=bound_worldbook,
        config_path=config_path,
        run_ejs_check=False,
        scan_disabled=scan_disabled,
    )

    # 3. 合成或补全 `启用替换` 控制条
    existing_ctrl_idx = next(
        (i for i, e in enumerate(working_entries) if parse_expansion_directives(str(e.get("comment") or ""))["is_enable_replace"]),
        None,
    )
    auto_added_replaces = (
        list(pre_report["recommended_directives"]["replace_targets"]) if auto_complete_replace else []
    )
    auto_added_disables = (
        list(pre_report["recommended_directives"]["disable_targets"])
        if (auto_complete_disable or auto_complete_replace)
        else []
    )

    existing_disables: list[str] = []
    existing_replaces: list[str] = []
    existing_ctrl_uid: int | None = None
    effective_ctrl_order = control_order
    if existing_ctrl_idx is not None:
        existing_parsed = parse_expansion_directives(str(working_entries[existing_ctrl_idx].get("comment") or ""))
        existing_disables = existing_parsed["disable_targets"]
        existing_replaces = existing_parsed["replace_targets"]
        existing_ctrl_uid = _validate_uid(working_entries[existing_ctrl_idx].get("uid"))
        if isinstance(working_entries[existing_ctrl_idx].get("order"), (int, float)):
            effective_ctrl_order = int(working_entries[existing_ctrl_idx]["order"])

    final_disables = _dedupe_clean_list(
        [*existing_disables, *disable_targets, *auto_added_disables],
        strip_prefixes="!！",
    )
    final_replaces = _dedupe_clean_list(
        [*existing_replaces, *replace_targets, *auto_added_replaces],
        strip_prefixes=">＞",
    )

    need_control_update = (
        existing_ctrl_idx is not None
        and bool(disable_targets or replace_targets or auto_added_disables or auto_added_replaces or control_notes)
    )
    need_control_create = existing_ctrl_idx is None and (
        ensure_enable_replace or bool(final_disables or final_replaces)
    )

    if need_control_update or need_control_create:
        ctrl_entry = generate_enable_replace_entry(
            clean_name,
            disable_targets=final_disables,
            replace_targets=final_replaces,
            order=effective_ctrl_order,
            content_notes=control_notes,
            uid=existing_ctrl_uid,
            validate_ejs=True,
        )
        if existing_ctrl_idx is not None:
            working_entries[existing_ctrl_idx] = ctrl_entry
        else:
            working_entries.insert(0, ctrl_entry)

    # 4. 标准化所有条目字段并保障包内 UID 全局唯一
    used_uids: set[int] = set()
    reassigned_uids: list[dict[str, Any]] = []
    normalized_entries: list[dict[str, Any]] = []

    for idx, entry in enumerate(working_entries):
        raw_uid = _validate_uid(entry.get("uid"))
        if raw_uid is None or raw_uid in used_uids:
            new_uid = _deterministic_uid(
                f"compile:{clean_name}:{idx}:{entry.get('comment', '')}",
                used_uids,
            )
            reassigned_uids.append(
                {
                    "index": idx,
                    "comment": str(entry.get("comment") or ""),
                    "old_uid": entry.get("uid"),
                    "new_uid": new_uid,
                }
            )
            final_uid = new_uid
        else:
            used_uids.add(raw_uid)
            final_uid = raw_uid

        norm = _normalize_worldbook_entry(entry, fallback_uid=final_uid, display_index=idx)
        norm["uid"] = final_uid
        normalized_entries.append(norm)

    # 按 (order, uid) 排好序并刷新 displayIndex
    normalized_entries.sort(key=lambda item: (int(item.get("order", 0)), int(item["uid"])))
    for idx, entry in enumerate(normalized_entries):
        entry["displayIndex"] = idx

    # 5. 终态静态 EJS 预检（严禁产出损坏脚本）
    ejs_validation = verify_expansion_entries_ejs(normalized_entries)
    if not ejs_validation["ok"]:
        err_msg = "; ".join(f"uid={e['uid']}: {e['detail']}" for e in ejs_validation["errors"])
        raise ExpansionCompileError(f"编译阻断：扩展包存在静态 EJS 语法错误（{err_msg}）")

    # 6. 组装标准酒馆世界书 JSON
    worldbook = {
        "entries": {str(entry["uid"]): entry for entry in normalized_entries},
    }

    # 7. 终态冲突体检
    conflict_report = scan_expansion_conflicts(
        {"expansion_name": clean_name, "entries": normalized_entries},
        official_worldbook=official_worldbook,
        candlc_framework=candlc_framework,
        primary_dlc=primary_dlc,
        bound_worldbook=bound_worldbook,
        config_path=config_path,
        run_ejs_check=True,
        scan_disabled=scan_disabled,
    )

    if (
        strict_candlc_guard
        and not allow_candlc_override
        and conflict_report["summary"]["candlc_critical_count"] > 0
    ):
        raise ExpansionCompileError(
            f"编译阻断：检测到 {conflict_report['summary']['candlc_critical_count']} 项 `canDLC` 核心协议冲突，"
            "需显式传入 `allow_candlc_override=True` 确认其为独立战斗扩展后方可导出。"
        )

    install_guide = _build_install_guide(clean_name, normalized_entries, conflict_report)

    # 8. 序列化与受保护写盘
    serialized = json.dumps(worldbook, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    worldbook_sha256 = sha256_text(serialized)

    written_path: str | None = None
    if output_path is not None:
        safe_target = assert_writable_path(output_path)
        safe_write_text(safe_target, serialized)
        written_path = str(safe_target)

    return {
        "ok": True,
        "schema_version": SCHEMA_VERSION,
        "expansion_name": clean_name,
        "entry_count": len(normalized_entries),
        "worldbook": worldbook,
        "worldbook_sha256": worldbook_sha256,
        "output_path": written_path,
        "auto_completed_directives": {
            "replace_targets": auto_added_replaces,
            "disable_targets": auto_added_disables,
        },
        "stripped_workshop_meta_uids": stripped_uids,
        "reassigned_uids": reassigned_uids,
        "requires_combat_extension_confirmation": bool(
            conflict_report["summary"]["requires_combat_extension_confirmation"] and not allow_candlc_override
        ),
        "ejs_validation": {
            "ok": ejs_validation["ok"],
            "checked_count": ejs_validation["checked_count"],
            "ejs_entry_count": ejs_validation["ejs_entry_count"],
            "errors": ejs_validation["errors"],
            "warnings": ejs_validation["warnings"],
        },
        "conflict_report": conflict_report,
        "install_guide": install_guide,
    }
