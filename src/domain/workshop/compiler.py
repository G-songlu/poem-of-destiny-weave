"""兼容版 DLC 编译器：仅应用 approved 补丁，执行手术刀式 AST span 替换与四重编译校验。"""

from __future__ import annotations

import copy
import difflib
import json
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.domain.workshop.patches import ALLOWED_META_FIELDS, PATCHES_DIR, list_patches
from src.core.safety import PROJECT_ROOT, get_source_paths, load_config, resolve_local_path, safe_write_json, safe_write_text, sha256_text
from src.core.scanner import invoke_node_ejs_parser

DIST_DIR = PROJECT_ROOT / "dist"
ROLLBACK_DIR = PROJECT_ROOT / "data" / "snapshots" / "compile_backups"


def _resolve_rollback_dir(output_path: Path, rollback_dir: Path | None = None) -> Path:
    """仅当输出位于项目 dist/ 内时写入全局 ROLLBACK_DIR；其他输出目录（含测试临时目录）隔离到同级 .compile_backups。"""
    if rollback_dir is not None:
        return Path(rollback_dir)
    resolved_out = resolve_local_path(output_path)
    norm_out = Path(os.path.normcase(str(resolved_out)))
    norm_dist = Path(os.path.normcase(str(resolve_local_path(DIST_DIR))))
    if norm_out.is_relative_to(norm_dist):
        return ROLLBACK_DIR
    return resolved_out.parent / ".compile_backups"


def _default_output(source: Path | None) -> Path:
    return DIST_DIR / f"{source.stem if source else 'DLC'}.compat.json"


def compile_compatible_dlc(
    *,
    source_dlc_path: Path | None = None,
    output_path: Path | None = None,
    patches_dir: Path | None = None,
    require_all_patches: bool = False,
    rollback_dir: Path | None = None,
    dossier_overrides: list[dict[str, Any]] | None = None,
    selected_patches: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """基于原始 DLC + 已批准补丁（及可选档案修订）编译生成独立兼容版，不修改原文件。"""
    if source_dlc_path is None:
        paths = get_source_paths(load_config())
        source_dlc_path = paths.get("primary_dlc")

    raw_data = json.loads(source_dlc_path.read_text(encoding="utf-8-sig")) if source_dlc_path else {"entries": {}}
    if isinstance(raw_data.get("entries"), list):
        raw_data = {**raw_data, "entries": {str(e["uid"]): e for e in raw_data["entries"] if isinstance(e, dict) and e.get("uid") is not None}}
    compat_data = copy.deepcopy(raw_data)

    approved = list_patches(patches_dir or PATCHES_DIR, status="approved") if selected_patches is None else list(selected_patches)
    by_uid: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for pat in approved:
        by_uid[int(pat["target"]["source_uid"])].append(pat)

    entries_dict = compat_data.get("entries", {})
    raw_entries_dict = raw_data.get("entries", {})
    applied_patches: list[dict[str, Any]] = []
    applied_dossiers: list[dict[str, Any]] = []
    skipped_patches: list[dict[str, Any]] = []
    modified_uids: list[int] = []
    authorized_new_uids: set[int] = set()
    authorized_meta_changes: set[tuple[str, str]] = set()
    diff_chunks: list[str] = []

    # 0. 应用档案修订覆写 (dossier_overrides)
    for override in dossier_overrides or []:
        if not isinstance(override, dict) or override.get("uid") is None:
            continue
        uid_int = int(override["uid"])
        uid_key = str(uid_int)
        dossier_id = str(override.get("dossier_id") or override.get("dossierId") or "")
        branch_id = str(override.get("branch_id") or override.get("branchId") or "main")
        title = str(override.get("title") or "")
        if uid_key not in entries_dict:
            payload = override.get("entry_payload")
            if isinstance(payload, dict):
                new_entry = copy.deepcopy(payload)
                new_entry["uid"] = uid_int
                entries_dict[uid_key] = new_entry
                authorized_new_uids.add(uid_int)
                if uid_int not in modified_uids:
                    modified_uids.append(uid_int)
                applied_dossiers.append({"dossier_id": dossier_id, "branch_id": branch_id, "uid": uid_int, "title": title or new_entry.get("comment", "")})
                diff_chunks.append(
                    f"--- raw/(new)\n+++ compat/{uid_key} ({new_entry.get('comment', '')})\n"
                    + "".join(f"+ {ln}\n" for ln in str(new_entry.get("content", "")).splitlines())
                )
            continue

        entry = entries_dict[uid_key]
        changed = False
        meta_updates = override.get("meta_updates")
        if isinstance(meta_updates, dict):
            for fld, new_val in meta_updates.items():
                if fld not in ALLOWED_META_FIELDS or fld in ("uid", "extra"):
                    continue
                if entry.get(fld) != new_val:
                    old_val = entry.get(fld)
                    entry[fld] = copy.deepcopy(new_val)
                    authorized_meta_changes.add((uid_key, fld))
                    diff_chunks.append(f"--- raw/{uid_key}.meta\n+++ compat/{uid_key}.meta\n- {fld}: {json.dumps(old_val, ensure_ascii=False)}\n+ {fld}: {json.dumps(new_val, ensure_ascii=False)}\n")
                    changed = True

        new_content = override.get("content")
        if isinstance(new_content, str):
            orig_content = str(entry.get("content", ""))
            if new_content != orig_content:
                entry["content"] = new_content
                diff_chunks.extend(
                    difflib.unified_diff(
                        orig_content.splitlines(keepends=True),
                        new_content.splitlines(keepends=True),
                        fromfile=f"raw/{uid_key} ({entry.get('comment', '')})",
                        tofile=f"compat/{uid_key} ({entry.get('comment', '')})",
                    )
                )
                changed = True

        if changed:
            if uid_int not in modified_uids:
                modified_uids.append(uid_int)
            applied_dossiers.append({"dossier_id": dossier_id, "branch_id": branch_id, "uid": uid_int, "title": title or entry.get("comment", "")})

    for uid_int, plist in by_uid.items():
        uid_key = str(uid_int)

        # 1. 处理新建条目补丁 (entry_create)
        create_pats = [p for p in plist if p["operation"].get("mode") == "entry_create"]
        other_pats = [p for p in plist if p["operation"].get("mode") != "entry_create"]
        for pat in create_pats:
            if uid_key in entries_dict:
                skipped_patches.append({"patch_id": pat["patch_id"], "reason": f"新建条目 UID {uid_int} 已存在，跳过创建"})
                continue
            payload = copy.deepcopy(pat["operation"]["entry_payload"])
            payload["uid"] = uid_int
            entries_dict[uid_key] = payload
            authorized_new_uids.add(uid_int)
            modified_uids.append(uid_int)
            applied_patches.append(
                {
                    "patch_id": pat["patch_id"],
                    "uid": uid_int,
                    "character_name": pat["target"].get("character_name"),
                    "field_path": pat["target"].get("field_path"),
                    "severity": pat["audit_meta"].get("severity"),
                    "rationale": pat["audit_meta"].get("rationale"),
                }
            )
            diff_chunks.append(
                f"--- raw/(new)\n+++ compat/{uid_key} ({payload.get('comment', '')})\n"
                + "".join(f"+ {ln}\n" for ln in str(payload.get("content", "")).splitlines())
            )

        if not other_pats:
            continue

        if uid_key not in entries_dict:
            for pat in other_pats:
                skipped_patches.append({"patch_id": pat["patch_id"], "reason": f"UID {uid_int} 在源 DLC 中不存在"})
            continue

        entry = entries_dict[uid_key]
        orig_content = str(entry.get("content", ""))
        new_content = orig_content
        entry_modified = False

        # 2. 处理元数据补丁 (entry_meta_patch)
        meta_pats = [p for p in other_pats if p["operation"].get("mode") == "entry_meta_patch"]
        for pat in meta_pats:
            changes = pat["operation"].get("changes") or {}
            conflict_fld = None
            for fld, ch in changes.items():
                if fld in ("uid", "extra"):
                    conflict_fld = f"禁止修改受保护字段 {fld}"
                    break
                if entry.get(fld) != ch.get("expected_original"):
                    conflict_fld = f"元数据字段 `{fld}` 原值已变化"
                    break
            if conflict_fld:
                skipped_patches.append({"patch_id": pat["patch_id"], "reason": conflict_fld})
                continue
            meta_diff_lines = [f"--- raw/{uid_key}.meta\n", f"+++ compat/{uid_key}.meta\n"]
            for fld, ch in changes.items():
                entry[fld] = ch["revised"]
                authorized_meta_changes.add((uid_key, fld))
                meta_diff_lines.append(f"- {fld}: {json.dumps(ch.get('expected_original'), ensure_ascii=False)}\n")
                meta_diff_lines.append(f"+ {fld}: {json.dumps(ch.get('revised'), ensure_ascii=False)}\n")
            diff_chunks.extend(meta_diff_lines)
            entry_modified = True
            applied_patches.append(
                {
                    "patch_id": pat["patch_id"],
                    "uid": uid_int,
                    "character_name": pat["target"].get("character_name"),
                    "field_path": pat["target"].get("field_path"),
                    "severity": pat["audit_meta"].get("severity"),
                    "rationale": pat["audit_meta"].get("rationale"),
                }
            )

        # 3. 处理正文/源码全量替换 (entry_content_replace)、AST 字段替换 (ast_string_literal_replace) 与局部 Span 手术替换 (source_span_replace)
        content_pats = [p for p in other_pats if p["operation"].get("mode") == "entry_content_replace"]
        span_pats = [p for p in other_pats if p["operation"].get("mode") == "source_span_replace"]
        ast_pats = [p for p in other_pats if p["operation"].get("mode", "ast_string_literal_replace") == "ast_string_literal_replace"]

        if content_pats and (ast_pats or span_pats):
            for pat in content_pats:
                skipped_patches.append({"patch_id": pat["patch_id"], "reason": "同条目存在局部能力微调或局部Span补丁，已跳过全量源码补丁以防冲突"})
            content_pats = []

        if content_pats:
            # 若存在多个 content 补丁，仅应用最后一个匹配基线的补丁
            chosen = content_pats[-1]
            for extra_cp in content_pats[:-1]:
                skipped_patches.append({"patch_id": extra_cp["patch_id"], "reason": "同条目存在更新的源码补丁，已跳过旧版"})
            op = chosen["operation"]
            if sha256_text(orig_content) != op.get("expected_entry_sha256"):
                skipped_patches.append({"patch_id": chosen["patch_id"], "reason": "目标条目源码哈希已变化，拒绝盲目替换"})
            else:
                new_content = str(op.get("revised_content", ""))
                entry_modified = True
                applied_patches.append(
                    {
                        "patch_id": chosen["patch_id"],
                        "uid": uid_int,
                        "character_name": chosen["target"].get("character_name"),
                        "field_path": chosen["target"].get("field_path"),
                        "severity": chosen["audit_meta"].get("severity"),
                        "rationale": chosen["audit_meta"].get("rationale"),
                    }
                )
        else:
            # 将 ast_string_literal_replace 与 source_span_replace 统一转为精确字符区间操作，并按起始位置倒序应用
            valid_ops: list[tuple[int, int, str, dict[str, Any]]] = []
            for pat in ast_pats:
                op = pat["operation"]
                s = int(op["val_start"])
                e = int(op["val_end"])
                if s < 0 or e > len(orig_content):
                    skipped_patches.append({"patch_id": pat["patch_id"], "reason": "字符偏移越界"})
                    continue
                seg = orig_content[s:e]
                if sha256_text(seg) != op["expected_span_sha256"]:
                    skipped_patches.append({"patch_id": pat["patch_id"], "reason": "目标字段源码哈希已变化，拒绝盲目替换"})
                    continue
                encoded = json.dumps(op["revised_text"], ensure_ascii=False)
                valid_ops.append((s, e, encoded, pat))

            for pat in span_pats:
                op = pat["operation"]
                s = int(op["span_start"])
                e = int(op["span_end"])
                expected_hash = op.get("expected_span_sha256", "")
                expected_orig = op.get("expected_original_text")
                matched_range: tuple[int, int] | None = None
                if 0 <= s < e <= len(orig_content) and sha256_text(orig_content[s:e]) == expected_hash:
                    matched_range = (s, e)
                elif isinstance(expected_orig, str) and expected_orig:
                    cnt = orig_content.count(expected_orig)
                    if cnt == 1:
                        pos = orig_content.index(expected_orig)
                        if sha256_text(expected_orig) == expected_hash:
                            matched_range = (pos, pos + len(expected_orig))
                if not matched_range:
                    skipped_patches.append({"patch_id": pat["patch_id"], "reason": "局部Span源码哈希已变化且无法唯一定位，拒绝盲目替换"})
                    continue
                ms, me = matched_range
                valid_ops.append((ms, me, str(op["revised_text"]), pat))

            if valid_ops:
                valid_ops.sort(key=lambda x: x[0])
                non_overlap_ops: list[tuple[int, int, str, dict[str, Any]]] = []
                last_end = -1
                for s, e, rep_text, pat in valid_ops:
                    if s < last_end:
                        skipped_patches.append({"patch_id": pat["patch_id"], "reason": "与其他局部补丁区间重叠，已跳过"})
                        continue
                    non_overlap_ops.append((s, e, rep_text, pat))
                    last_end = e

                if non_overlap_ops:
                    non_overlap_ops.sort(key=lambda x: x[0], reverse=True)
                    for s, e, rep_text, pat in non_overlap_ops:
                        new_content = new_content[:s] + rep_text + new_content[e:]
                        applied_patches.append(
                            {
                                "patch_id": pat["patch_id"],
                                "uid": uid_int,
                                "character_name": pat["target"].get("character_name"),
                                "field_path": pat["target"].get("field_path"),
                                "severity": pat["audit_meta"].get("severity"),
                                "rationale": pat["audit_meta"].get("rationale"),
                            }
                        )
                    entry_modified = True

        if new_content != orig_content:
            entry["content"] = new_content
            diff_lines = list(
                difflib.unified_diff(
                    orig_content.splitlines(keepends=True),
                    new_content.splitlines(keepends=True),
                    fromfile=f"raw/{uid_key} ({entry.get('comment', '')})",
                    tofile=f"compat/{uid_key} ({entry.get('comment', '')})",
                )
            )
            diff_chunks.extend(diff_lines)
        if entry_modified and uid_int not in modified_uids:
            modified_uids.append(uid_int)

    # --- 四重编译校验 ---
    # 1. 条目数量、UID 集合一致性校验（仅允许已授权的新建条目增加）
    expected_keys = set(raw_entries_dict.keys()) | {str(u) for u in authorized_new_uids}
    if set(entries_dict.keys()) != expected_keys:
        raise RuntimeError("编译校验失败：条目 UID 集合发生未授权漂移！")

    preserved_fields = ("uid", "comment", "disable", "constant", "key", "keysecondary", "order", "position", "depth", "excludeRecursion", "preventRecursion", "delayUntilRecursion", "extra")
    for k in raw_entries_dict:
        for fld in preserved_fields:
            if (k, fld) in authorized_meta_changes and fld not in ("uid", "extra"):
                continue
            if entries_dict[k].get(fld) != raw_entries_dict[k].get(fld):
                raise RuntimeError(f"编译校验失败：条目 {k} 的受保护元数据字段 `{fld}` 发生未授权改变！")

    # 2. 对修改过或新建的条目执行 Node acorn 静态 EJS 语法校验
    if modified_uids:
        parsed = invoke_node_ejs_parser([entries_dict[str(u)] for u in modified_uids])
        for u in modified_uids:
            if not parsed[u]["syntax_ok"]:
                raise RuntimeError(f"编译校验失败：修改后条目 uid={u} EJS 语法损坏 -> {parsed[u]['syntax_error']}")

    if require_all_patches and skipped_patches:
        skipped_ids = "、".join(patch["patch_id"] for patch in skipped_patches)
        raise ValueError(f"这些已批准补丁未能合入，请先查看冲突。{skipped_ids}")

    # 3. 序列化与 JSON 往返校验
    out_file = output_path or _default_output(source_dlc_path)
    serialized = json.dumps(compat_data, ensure_ascii=False, indent=2)
    json.loads(serialized)  # verify valid JSON

    # 留存旧编译产物备份以支持回滚（微秒精度避免同一秒连续编译覆盖备份）
    backup_root = _resolve_rollback_dir(out_file, rollback_dir)
    if out_file.exists():
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        safe_write_text(backup_root / f"{out_file.stem}.{ts}.bak.json", out_file.read_text(encoding="utf-8"))

    safe_write_text(out_file, serialized)
    diff_path = out_file.with_suffix(".diff.txt")
    manifest_path = out_file.with_suffix(".manifest.json")

    safe_write_text(diff_path, "".join(diff_chunks) or "(无改动)\n")
    manifest = {
        "compiled_at": datetime.now(timezone.utc).isoformat(),
        "source_dlc": str(source_dlc_path) if source_dlc_path else None,
        "output_dlc": str(out_file),
        "total_entries": len(entries_dict),
        "modified_uids": modified_uids,
        "applied_patches": applied_patches,
        "skipped_patches": skipped_patches,
        "checks": {
            "json_valid": True,
            "metadata_zero_drift": True,
            "ejs_syntax_valid": True,
        },
    }
    if applied_dossiers:
        manifest["applied_dossiers"] = applied_dossiers
    safe_write_json(manifest_path, manifest)
    return manifest


def list_compile_backups(output_path: Path | None = None, *, rollback_dir: Path | None = None) -> list[dict[str, Any]]:
    """列出指定兼容输出文件的全部可用回滚备份（由新到旧）。"""
    target = output_path or _default_output(get_source_paths(load_config()).get("primary_dlc"))
    backup_root = _resolve_rollback_dir(target, rollback_dir)
    if not backup_root.exists():
        return []
    backups = sorted(backup_root.glob(f"{target.stem}.*.bak.json"), reverse=True)
    return [
        {
            "filename": b.name,
            "size_bytes": b.stat().st_size,
            "modified_at": datetime.fromtimestamp(b.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for b in backups
    ]


def rollback_last_compile(output_path: Path | None = None, *, rollback_dir: Path | None = None) -> Path:
    """将兼容输出文件回滚到最近一次编译前备份。"""
    target = output_path or _default_output(get_source_paths(load_config()).get("primary_dlc"))
    backup_root = _resolve_rollback_dir(target, rollback_dir)
    if not backup_root.exists():
        raise FileNotFoundError("没有可用的编译回滚备份")
    backups = sorted(backup_root.glob(f"{target.stem}.*.bak.json"))
    if not backups:
        raise FileNotFoundError(f"未找到 {target.name} 的回滚备份")
    latest = backups[-1]
    safe_write_text(target, latest.read_text(encoding="utf-8"))
    return latest
