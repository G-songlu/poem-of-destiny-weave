"""作者更新三方比较、多粒度冲突裁决与基于新版编译引擎（M6）。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from src.domain.workshop.patches import ALLOWED_META_FIELDS, PATCHES_DIR, list_patches, source_span_context, source_span_from_utf16
from src.core.safety import PROJECT_ROOT, safe_write_json, sha256_text
from src.core.scanner import DLC_RAW_SNAPSHOT_PATH, invoke_node_ejs_parser
from src.protocol.workshop_identity import VERIFIED, book_identities

MERGE_REPORT_PATH = PROJECT_ROOT / "data" / "reports" / "three_way_merge_report.json"
THEIRS_STAGING_PATH = PROJECT_ROOT / "data" / "snapshots" / "theirs_staging.json"
ALLOWED_RESOLUTIONS = ("take_theirs", "keep_ours", "custom_merge")


def _build_verified_map(dlc_data: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
    entries = list((dlc_data.get("entries") or {}).values())
    parsed = invoke_node_ejs_parser(entries)
    identities = book_identities(entries, parsed)

    by_ws_key: dict[str, dict[str, Any]] = {}
    by_uid: dict[int, dict[str, Any]] = {}
    for e in entries:
        uid = int(e["uid"])
        by_uid[uid] = e
        if identities[e["uid"]] == VERIFIED:
            by_ws_key[e["extra"]["cw_entry_key"]] = e
    return by_ws_key, by_uid, parsed


def _locate_span_in_theirs(
    theirs_content: str,
    theirs_parse: dict[str, Any],
    op: dict[str, Any],
) -> tuple[int, int] | None:
    """只在原文、稳定 ID 或两侧上下文能唯一定位时移动补丁。"""
    s = int(op.get("span_start") or 0)
    e = int(op.get("span_end") or 0)
    expected_orig = str(op.get("expected_original_text") or "")
    expected_hash = str(op.get("expected_span_sha256") or "")

    if 0 <= s < e <= len(theirs_content) and sha256_text(theirs_content) == op.get("expected_entry_sha256") and sha256_text(theirs_content[s:e]) == expected_hash:
        return (s, e)
    if expected_orig and theirs_content.count(expected_orig) == 1 and sha256_text(expected_orig) == expected_hash:
        pos = theirs_content.index(expected_orig)
        return (pos, pos + len(expected_orig))

    blocks = list(theirs_parse.get("event_blocks") or [])
    checkpoint = re.match(r'''<checkPoint\b[^>]*\bid\s*=\s*["']([^"']+)["']''', expected_orig)
    if checkpoint and expected_orig.endswith("</checkPoint>"):
        matching = [block for block in blocks if block.get("id") == checkpoint.group(1)]
        if len(matching) == 1:
            block = matching[0]
            return source_span_from_utf16(theirs_content, block["start"], block["end"])

    left, right = op.get("context_before"), op.get("context_after")
    if left is None or right is None or not (left or right):
        return None
    if (left and theirs_content.count(left) != 1) or (right and theirs_content.count(right) != 1):
        return None
    start = theirs_content.index(left) + len(left) if left else 0
    end = theirs_content.index(right) if right else len(theirs_content)
    if start > end:
        return None
    if expected_orig.startswith("<event>") and expected_orig.endswith("</event>") and start != end:
        ranges = [source_span_from_utf16(theirs_content, block["start"], block["end"])
                  for block in blocks if block.get("kind") == "event"]
        if (start, end) not in ranges:
            return None
    return (start, end)


def _source_changes(base: list[str], edited: str) -> list[tuple[int, int, tuple[str, ...]]]:
    after = edited.splitlines(keepends=True)
    changes = []
    for tag, start, end, low, high in SequenceMatcher(None, base, after).get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace" and end - start == high - low:
            changes.extend((i, i + 1, (after[j],)) for i, j in zip(range(start, end), range(low, high)))
        else:
            changes.append((start, end, tuple(after[low:high])))
    return changes


def _merge_source_text(base: str, ours: str, theirs: str, *, favor_ours: bool = False) -> str | None:
    """合并互不重叠的完整行，遇同一行的不同改法留给用户选择。"""
    if base == theirs or ours == theirs:
        return ours
    if base == ours:
        return theirs
    base_lines = base.splitlines(keepends=True)
    our_changes = _source_changes(base_lines, ours)
    combined = list(our_changes)
    for change in _source_changes(base_lines, theirs):
        if change in our_changes:
            continue
        start, end, _ = change
        if any(
            left < end and start < right or left == right == start == end
            for left, right, _ in our_changes
        ):
            if not favor_ours:
                return None
        else:
            combined.append(change)
    for start, end, lines in sorted(combined, reverse=True):
        base_lines[start:end] = lines
    return "".join(base_lines)


def _ability_field(parsed: dict, source: str, kind: str, name: str, field: str) -> tuple[list, tuple | None]:
    items = [item for item in parsed.get("objects", {}).get(kind, []) if item["name"] == name]
    if len(items) != 1:
        return items, None
    subfield = field.removeprefix("效果.") if field.startswith("效果.") else None
    spans = items[0].get("field_spans", {})
    values = items[0].get("value", {})
    if subfield is not None:
        spans = spans.get("效果_subspans", {})
        values = values.get("效果") if isinstance(values, dict) else None
    key = subfield if subfield is not None else field
    span = spans.get(key)
    value = values.get(key) if isinstance(values, dict) else None
    if not span or span.get("node_type") not in {"Literal", "TemplateLiteral"} or not isinstance(value, str):
        return items, None
    start, end = source_span_from_utf16(source, span["val_start"], span["val_end"])
    literal = source[start:end]
    if sha256_text(literal) != span["val_sha256"] or value == literal:
        return items, None
    return items, (start, end, literal, value)


def _patch_text(operation: dict) -> tuple[str, str]:
    return str(operation.get("expected_original_text", "")), str(operation.get("revised_content", operation.get("revised_text", "")))


def _match_theirs_entry(
    pat: dict[str, Any],
    theirs_ws: dict[str, dict[str, Any]],
    theirs_uid: dict[int, dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """返回 (matched_theirs, blocked_decision_or_None)。"""
    pid = pat["patch_id"]
    tgt = pat["target"]
    uid = int(tgt["source_uid"])
    ws_key = tgt.get("source_cw_entry_key")
    project = str(tgt.get("source_cw_project_id") or "")
    old_label = tgt.get("source_entry_comment")
    revised = theirs_uid.get(uid)
    reason = ""
    if project.startswith("LOCAL_"):
        matched = revised
        if project == "LOCAL_ORPHAN" or revised and (revised.get("extra") or {}).get("cw_project_id"):
            reason = "本地克隆或编号与工坊条目重叠，暂时无法确认对应关系。"
    else:
        matched = theirs_ws.get(ws_key) if ws_key else None
        if matched and project and str(matched["extra"].get("cw_project_id")) != project:
            reason = "新版对应的是另一个工坊项目。"
        elif not matched and (revised or ws_key and any(
            (entry.get("extra") or {}).get("cw_entry_key") == ws_key for entry in theirs_uid.values()
        )):
            reason = "新版条目改名、拆分或工坊标记有歧义，暂时无法确认对应关系。"
    if matched and old_label is not None and old_label != matched.get("comment"):
        reason = "作者调整了条目名称，请先确认是否仍是你要改的条目。"
    if reason:
        return None, {"patch_id": pid, "action": "BLOCK_COLLISION", "can_keep": False, "reason": reason,
                      "theirs_text": str((matched or revised or {}).get("comment", ""))}
    return matched, None


def prepare_merge_patch(patch: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    """为已有补丁补齐它能在旧作者快照中验证的标签与上下文。"""
    effective = deepcopy(patch)
    effective.pop("_file_path", None)
    target = effective["target"]
    operation = effective["operation"]
    entry = base["entries"].get(str(target["source_uid"]))
    if entry is None:
        return effective
    content = str(entry.get("content", ""))
    if sha256_text(content) != target.get("source_entry_sha256"):
        return effective
    target.setdefault("source_entry_comment", entry.get("comment", ""))
    if operation.get("mode") == "source_span_replace" and "context_before" not in operation:
        operation.update(source_span_context(content, int(operation["span_start"]), int(operation["span_end"])))
    return effective


def three_way_compare(
    *,
    base_dlc_path: Path,
    theirs_dlc_path: Path,
    patches_dir: Path | None = None,
    report_out: Path | None = None,
    selected_patches: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    执行多粒度（字段 / Span / 全文 / 元数据 / 新建条目）三方比较，
    绝不自动覆盖新原版或插回作者已删内容。
    """
    base_data = json.loads(base_dlc_path.read_text(encoding="utf-8"))
    theirs_data = json.loads(theirs_dlc_path.read_text(encoding="utf-8"))

    base_ws, base_uid, _ = _build_verified_map(base_data)
    theirs_ws, theirs_uid, theirs_parsed = _build_verified_map(theirs_data)

    all_patches = list_patches(patches_dir or PATCHES_DIR) if selected_patches is None else selected_patches
    decisions: list[dict[str, Any]] = []

    for original_patch in all_patches:
        pat = prepare_merge_patch(original_patch, base_data)
        pid = pat["patch_id"]
        tgt = pat["target"]
        op = pat["operation"]
        mode = str(op.get("mode") or "ast_string_literal_replace")
        uid = int(tgt["source_uid"])
        char_name = tgt.get("character_name") or tgt.get("ability_name") or f"UID {uid}"
        fkey = tgt.get("field_key") or mode

        common_meta = {
            "patch_id": pid,
            "patch_status": pat.get("status", "draft"),
            "mode": mode,
            "uid": uid,
            "character_name": char_name,
            "field_key": fkey,
        }

        # 0. 本地新建条目 (entry_create)
        if mode == "entry_create":
            collided = theirs_uid.get(uid)
            ours_txt = str(op.get("revised_text") or "")
            if not collided:
                decisions.append(
                    {
                        **common_meta,
                        "action": "CARRY_FORWARD",
                        "new_status": pat["status"],
                        "base_text": "(原版无此条目)",
                        "ours_text": ours_txt,
                        "theirs_text": "(作者新版未占用该 UID)",
                        "reason": "本地新建条目 UID 未被作者新版占用，可安全顺延叠加",
                    }
                )
            else:
                decisions.append(
                    {
                        **common_meta,
                        "action": "CONFLICT_PAUSE",
                        "new_status": "conflict",
                        "base_text": "(原版无此条目)",
                        "ours_text": ours_txt,
                        "theirs_text": f"UID={uid} 已被作者新版条目占用：{collided.get('comment', '')}",
                        "reason": "作者新版新增条目占用了相同 UID，请裁决（保留我的将自动重分配新 UID）",
                    }
                )
            continue

        matched_theirs, blocked = _match_theirs_entry(pat, theirs_ws, theirs_uid)
        patch_before, patch_after = _patch_text(op)
        if blocked:
            decisions.append({**common_meta, "base_text": patch_before, "ours_text": patch_after, **blocked})
            continue

        if not matched_theirs:
            decisions.append(
                {
                    **common_meta,
                    "action": "RETIRE_DELETED",
                    "new_status": "obsolete_deleted",
                    "base_text": patch_before,
                    "ours_text": patch_after,
                    "theirs_text": "(作者在新版中已移除该条目)",
                    "reason": "作者在新版中已删除该条目，严禁通过补丁重新插入",
                }
            )
            continue

        t_uid = int(matched_theirs["uid"])
        t_content = str(matched_theirs.get("content", ""))
        t_parse = theirs_parsed[t_uid]

        # 1. 元数据补丁 (entry_meta_patch)
        if mode == "entry_meta_patch":
            changes = op.get("changes") or {}
            if changes:
                expected_meta = {k: ch.get("expected_original") for k, ch in changes.items()}
                updates = {k: ch.get("revised") for k, ch in changes.items()}
            else:
                expected_meta = dict(op.get("expected_original_meta") or {})
                updates = dict(op.get("meta_updates") or {})
            theirs_meta = {k: matched_theirs.get(k) for k in updates}
            base_s = json.dumps(expected_meta, ensure_ascii=False, indent=2)
            ours_s = json.dumps(updates, ensure_ascii=False, indent=2)
            theirs_s = json.dumps(theirs_meta, ensure_ascii=False, indent=2)
            if theirs_meta != updates and all(theirs_meta[k] in (expected_meta.get(k), updates[k]) for k in updates):
                decisions.append(
                    {
                        **common_meta,
                        "action": "CARRY_FORWARD",
                        "new_status": pat["status"],
                        "target_uid_in_theirs": t_uid,
                        "base_text": base_s,
                        "ours_text": ours_s,
                        "theirs_text": theirs_s,
                        "reason": "新版设置可和本地改动合并，已相同的设置只保留一份。",
                    }
                )
            elif theirs_meta == updates:
                decisions.append(
                    {
                        **common_meta,
                        "action": "SUPERSEDED_BY_AUTHOR",
                        "new_status": "superseded_by_author",
                        "base_text": base_s,
                        "ours_text": ours_s,
                        "theirs_text": theirs_s,
                        "reason": "作者新版条目设置已与我的修改一致，补丁自动退役",
                    }
                )
            else:
                decisions.append(
                    {
                        **common_meta,
                        "action": "CONFLICT_PAUSE",
                        "new_status": "conflict",
                        "target_uid_in_theirs": t_uid,
                        "base_text": base_s,
                        "ours_text": ours_s,
                        "theirs_text": theirs_s,
                        "reason": "作者调整了同一批触发词/顺序/开关设置，请三栏裁决",
                    }
                )
            continue

        # 2. 局部 Span 手术补丁 (source_span_replace)
        if mode == "source_span_replace":
            loc = _locate_span_in_theirs(t_content, t_parse, op)
            their_text = t_content[loc[0] : loc[1]] if loc else ""
            combined = _merge_source_text(patch_before, patch_after, their_text) if loc else None
            item = {**common_meta, "target_uid_in_theirs": t_uid,
                    "reanchored_span": loc, "base_text": patch_before,
                    "ours_text": patch_after, "theirs_text": their_text}
            if loc and combined == their_text:
                decisions.append({**item, "action": "SUPERSEDED_BY_AUTHOR", "new_status": "superseded_by_author",
                                  "reason": "作者新版对应位置已包含同一改动。"})
            elif loc and their_text and combined is not None:
                decisions.append({**item, "action": "CARRY_FORWARD", "new_status": pat["status"],
                                  "reason": "已在作者新版找到同一源码片段，两处改动可一并保留。"})
            else:
                decisions.append({**item, "action": "CONFLICT_PAUSE", "new_status": "conflict",
                                  "can_keep": bool(their_text and loc),
                                  "reason": "作者改过同一段源码。" if their_text and loc else "新版已删除这一段，或对应位置仍无法确认。"})
            continue

        # 3. 整条源码替换补丁 (entry_content_replace)
        if mode == "entry_content_replace":
            combined = (
                _merge_source_text(patch_before, patch_after, t_content)
                if sha256_text(patch_before) == op.get("expected_entry_sha256") else None
            )
            item = {**common_meta, "target_uid_in_theirs": t_uid, "base_text": patch_before,
                    "ours_text": patch_after, "theirs_text": t_content}
            if combined == t_content or patch_after == t_content:
                decisions.append({**item, "action": "SUPERSEDED_BY_AUTHOR", "new_status": "superseded_by_author",
                                  "reason": "作者新版正文已包含同一改动。"})
            elif combined is not None and (
                combined == patch_after or invoke_node_ejs_parser([{"uid": t_uid, "content": combined}])[t_uid]["syntax_ok"]
            ):
                decisions.append({**item, "action": "CARRY_FORWARD", "new_status": pat["status"],
                                  "reason": "作者和本地改动的位置互不重叠，可一并保留。"})
            else:
                decisions.append({**item, "action": "CONFLICT_PAUSE", "new_status": "conflict",
                                  "reason": "正文或源码有重叠改动，或合并后的源码需要复查。"})
            continue

        # 4. AST 字段级字面量补丁 (ast_string_literal_replace) —— 100% 保持原契约并补充三栏展示字段
        ab_kind = tgt["ability_kind"]
        ab_name = tgt["ability_name"]
        base_orig, ours_rev = patch_before, patch_after

        t_items, field = _ability_field(t_parse, t_content, ab_kind, ab_name, fkey)
        if not t_items and t_parse.get("syntax_ok"):
            decisions.append(
                {
                    **common_meta,
                    "action": "RETIRE_DELETED",
                    "new_status": "obsolete_deleted",
                    "base_text": base_orig,
                    "ours_text": ours_rev,
                    "theirs_text": f"(作者已移除能力 `{ab_name}`)",
                    "reason": f"新版已找不到能力「{ab_name}」，玩家原稿可暂存待处理。",
                }
            )
            continue

        if field is None:
            values = [item.get("value") for item in t_items]
            decisions.append(
                {
                    **common_meta,
                    "action": "CONFLICT_PAUSE",
                    "new_status": "conflict",
                    "can_keep": False,
                    "base_text": base_orig,
                    "ours_text": ours_rev,
                    "theirs_text": json.dumps(values[0] if len(values) == 1 else values, ensure_ascii=False, indent=2),
                    "reason": f"新版暂时找不到「{ab_name}」中唯一可编辑的「{fkey}」。",
                }
            )
            continue

        _, _, t_lit, t_val = field
        t_sha = sha256_text(t_lit)

        if t_val != ours_rev and (t_sha == op["expected_span_sha256"] or t_val == base_orig):
            decisions.append(
                {
                    **common_meta,
                    "action": "CARRY_FORWARD",
                    "new_status": pat["status"],
                    "target_uid_in_theirs": t_uid,
                    "base_text": base_orig,
                    "ours_text": ours_rev,
                    "theirs_text": str(t_val),
                    "reason": "该能力字段在作者新版中未变化，保留新版新增剧情/立绘并延续已批准补丁",
                }
            )
        elif t_val == ours_rev:
            decisions.append(
                {
                    **common_meta,
                    "action": "SUPERSEDED_BY_AUTHOR",
                    "new_status": "superseded_by_author",
                    "base_text": base_orig,
                    "ours_text": ours_rev,
                    "theirs_text": str(t_val),
                    "reason": "作者在新版中已采用等价合规修正，补丁退役",
                }
            )
        else:
            decisions.append(
                {
                    **common_meta,
                    "action": "CONFLICT_PAUSE",
                    "new_status": "conflict",
                    "target_uid_in_theirs": t_uid,
                    "base_text": base_orig,
                    "ours_text": ours_rev,
                    "theirs_text": t_val,
                    "reason": "作者修改了已打补丁的字段，暂停自动合并并交由用户确认",
                }
            )

    new_or_changed_entries = []
    for t_uid_int, te in theirs_uid.items():
        be = base_uid.get(t_uid_int)
        t_sha = sha256_text(str(te.get("content", "")))
        if not be:
            new_or_changed_entries.append({"uid": t_uid_int, "comment": te.get("comment"), "change": "added_in_theirs"})
        elif sha256_text(str(be.get("content", ""))) != t_sha:
            new_or_changed_entries.append({"uid": t_uid_int, "comment": te.get("comment"), "change": "modified_in_theirs"})

    summary = {
        "total_patches": len(decisions),
        "carry_forward": sum(1 for d in decisions if d["action"] == "CARRY_FORWARD"),
        "conflict": sum(1 for d in decisions if d["action"] == "CONFLICT_PAUSE"),
        "retired": sum(1 for d in decisions if d["action"] == "RETIRE_DELETED"),
        "superseded": sum(1 for d in decisions if d["action"] == "SUPERSEDED_BY_AUTHOR"),
        "blocked": sum(1 for d in decisions if d["action"] == "BLOCK_COLLISION"),
        "new_or_changed": len(new_or_changed_entries),
    }

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_path": str(base_dlc_path),
        "theirs_path": str(theirs_dlc_path),
        "summary": summary,
        "patch_decisions": decisions,
        "new_or_changed_entries": new_or_changed_entries,
        "workshop_changes": entry_changes(base_ws, theirs_ws),
        "verified_workshop_entries": len(theirs_ws),
    }
    safe_write_json(report_out or MERGE_REPORT_PATH, report)
    return report


def entry_changes(before: dict, after: dict) -> list[dict[str, Any]]:
    changes = []
    for key in before.keys() | after.keys():
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        entry = new or old
        extra = entry.get("extra") or {}
        changes.append({
            "title": entry.get("comment") or "未命名条目",
            "project": extra.get("cw_project_name_display") or "工坊条目",
            "change": "removed" if new is None else "added" if old is None else "updated",
            "before_uid": old.get("uid") if old else None,
            "after_uid": new.get("uid") if new else None,
        })
    return sorted(changes, key=lambda item: (item["project"], item["title"], item["change"]))


def stage_and_compare_theirs(
    *,
    base_dlc_path: Path | None = None,
    theirs_data: dict[str, Any],
    patches_dir: Path | None = None,
    staging_path: Path | None = None,
    report_out: Path | None = None,
) -> dict[str, Any]:
    """接收前端上传的作者新版世界书 JSON，安全暂存至项目内快照池后执行三方对比。"""
    if not isinstance(theirs_data, dict) or not isinstance(theirs_data.get("entries"), dict):
        raise ValueError("作者新版文件必须是合法的 SillyTavern 世界书 JSON（包含 entries 对象）")
    st_path = staging_path or THEIRS_STAGING_PATH
    safe_write_json(st_path, theirs_data)
    return three_way_compare(
        base_dlc_path=base_dlc_path or DLC_RAW_SNAPSHOT_PATH,
        theirs_dlc_path=st_path,
        patches_dir=patches_dir,
        report_out=report_out,
    )


def resolve_merge_conflict(
    *,
    patch_id: str,
    resolution: str,
    custom_text: str | None = None,
    theirs_dlc_path: Path | None = None,
    patches_dir: Path | None = None,
) -> dict[str, Any]:
    """根据用户在三栏裁决台的选择，裁决冲突并将补丁基线重锚定到作者新版。"""
    if resolution not in ALLOWED_RESOLUTIONS:
        raise ValueError(f"不支持的裁决方式: {resolution}")

    root_patches = patches_dir or PATCHES_DIR
    pat = next((p for p in list_patches(root_patches) if p.get("patch_id") == patch_id), None)
    if not pat:
        raise FileNotFoundError(f"未找到补丁: {patch_id}")

    t_path = theirs_dlc_path or THEIRS_STAGING_PATH
    if not t_path.exists():
        raise FileNotFoundError("尚未载入作者新版 DLC 文件，无法执行冲突重锚定")
    theirs_data = json.loads(t_path.read_text(encoding="utf-8"))
    updated = rebase_merge_patch(pat, resolution, _build_verified_map(theirs_data), custom_text=custom_text)
    safe_write_json(Path(pat["_file_path"]), updated)
    return {"patch_id": patch_id, "resolution": resolution, "new_status": updated["status"],
            "uid": updated["target"]["source_uid"]}


def rebase_merge_patch(
    patch: dict[str, Any],
    resolution: str,
    indexed_source: tuple[dict, dict, dict],
    *,
    custom_text: str | None = None,
    reserved_uids: set[int] | None = None,
) -> dict[str, Any]:
    """把已选择的改法对齐到新版副本，由调用者决定存放位置。"""
    if resolution not in ALLOWED_RESOLUTIONS:
        raise ValueError("请选择一个已有的合并方式。")
    theirs_ws, theirs_uid, theirs_parsed = indexed_source
    pat = deepcopy(patch)
    pat.pop("_file_path", None)

    now = datetime.now(timezone.utc).isoformat()
    tgt = pat["target"]
    op = pat["operation"]
    mode = str(op.get("mode") or "ast_string_literal_replace")

    if resolution == "take_theirs":
        pat["status"] = "superseded_by_author"
        pat["audit_meta"]["reviewed_by"] = "merge_resolver"
        pat["audit_meta"]["reviewed_at"] = now
        pat["audit_meta"]["merge_resolution"] = "take_theirs"
        return pat

    # keep_ours 或 custom_merge
    if resolution == "custom_merge" and not isinstance(custom_text, str):
        raise ValueError("选择「手工合并」时必须填写合并后的最终文本")

    if mode == "entry_create":
        uid_int = int(tgt["source_uid"])
        occupied = theirs_uid.keys() | (reserved_uids or set())
        if uid_int in occupied:
            # 避让作者占用的 UID，重新分配本地安全 UID
            new_uid = 900001
            while new_uid in occupied:
                new_uid += 1
            tgt["source_uid"] = new_uid
            op["entry_payload"]["uid"] = new_uid
            tgt["field_path"] = f"entries.{new_uid}"
        if resolution == "custom_merge":
            custom_s = str(custom_text)
            parsed = invoke_node_ejs_parser([{"uid": int(tgt["source_uid"]), "content": custom_s}]).get(int(tgt["source_uid"]), {})
            if not parsed.get("syntax_ok", True):
                raise ValueError(f"手工合并后条目 EJS 语法未通过: {parsed.get('syntax_error')}")
            op["entry_payload"]["content"] = custom_s
            op["revised_text"] = custom_s
        pat["status"] = "approved"
        pat["audit_meta"]["reviewed_by"] = "merge_resolver"
        pat["audit_meta"]["reviewed_at"] = now
        pat["audit_meta"]["merge_resolution"] = resolution
        return pat

    matched_theirs, blocked = _match_theirs_entry(pat, theirs_ws, theirs_uid)
    if blocked:
        raise ValueError(blocked["reason"])
    if not matched_theirs:
        raise ValueError("作者在新版中已删除该条目，不能通过保留补丁把已删内容插回")

    t_uid = int(matched_theirs["uid"])
    t_content = str(matched_theirs.get("content", ""))
    t_parse = theirs_parsed[t_uid]
    tgt["source_uid"] = t_uid
    tgt["source_entry_sha256"] = sha256_text(t_content)
    tgt["source_entry_comment"] = matched_theirs.get("comment", "")
    tgt["source_dlc_version"] = (matched_theirs.get("extra") or {}).get("cw_project_version", tgt.get("source_dlc_version"))

    if mode == "ast_string_literal_replace":
        ab_kind = tgt["ability_kind"]
        ab_name = tgt["ability_name"]
        fkey = tgt["field_key"]
        _, field = _ability_field(t_parse, t_content, ab_kind, ab_name, fkey)
        if field is None:
            raise ValueError(f"新版暂时找不到「{ab_name}」中唯一可编辑的「{fkey}」。")
        s, e, t_lit, t_val = field
        final_val = str(custom_text) if resolution == "custom_merge" else str(op["revised_text"])
        candidate = t_content[:s] + json.dumps(final_val, ensure_ascii=False) + t_content[e:]
        chk = invoke_node_ejs_parser([{"uid": t_uid, "content": candidate}]).get(t_uid, {})
        if not chk.get("syntax_ok", True):
            raise ValueError(f"合并后 EJS 语法校验未通过: {chk.get('syntax_error')}")
        op["val_start"] = s
        op["val_end"] = e
        op["expected_span_sha256"] = sha256_text(t_lit)
        op["expected_original_text"] = t_val
        op["revised_text"] = final_val

    elif mode == "source_span_replace":
        loc = _locate_span_in_theirs(t_content, t_parse, op)
        if not loc or loc[0] == loc[1]:
            raise ValueError("未能在作者新版中找到对应的事件幕次或区间，无法自动重锚定，建议采用新版")
        ts, te = loc
        t_slice = t_content[ts:te]
        before, ours = _patch_text(op)
        final_slice = custom_text if resolution == "custom_merge" else _merge_source_text(before, ours, t_slice, favor_ours=True)
        candidate = t_content[:ts] + final_slice + t_content[te:]
        chk = invoke_node_ejs_parser([{"uid": t_uid, "content": candidate}]).get(t_uid, {})
        if not chk.get("syntax_ok", True):
            raise ValueError(f"合并后 EJS 语法校验未通过: {chk.get('syntax_error')}")
        op["span_start"] = ts
        op["span_end"] = te
        op["expected_span_sha256"] = sha256_text(t_slice)
        op["expected_entry_sha256"] = sha256_text(t_content)
        op["expected_original_text"] = t_slice
        op["revised_text"] = final_slice
        op.update(source_span_context(t_content, ts, te))
        tgt["field_path"] = f"entry.content[{ts}:{te}]"

    elif mode == "entry_content_replace":
        before, ours = _patch_text(op)
        final_content = custom_text if resolution == "custom_merge" else ours
        if resolution == "keep_ours" and sha256_text(before) == op.get("expected_entry_sha256"):
            final_content = _merge_source_text(before, ours, t_content, favor_ours=True)
        chk = invoke_node_ejs_parser([{"uid": t_uid, "content": final_content}]).get(t_uid, {})
        if not chk.get("syntax_ok", True):
            raise ValueError(f"合并后整条 EJS 语法校验未通过: {chk.get('syntax_error')}")
        op["expected_entry_sha256"] = sha256_text(t_content)
        op["expected_original_text"] = t_content
        op["revised_text"] = final_content
        op["revised_content"] = final_content

    elif mode == "entry_meta_patch":
        changes = dict(op.get("changes") or {})
        if not changes and isinstance(op.get("meta_updates"), dict):
            changes = {
                k: {"expected_original": (op.get("expected_original_meta") or {}).get(k), "revised": v}
                for k, v in op["meta_updates"].items()
            }
        if resolution == "custom_merge":
            parsed_updates = json.loads(str(custom_text))
            if not isinstance(parsed_updates, dict):
                raise ValueError("元数据手工合并必须为 JSON 对象")
            for k in parsed_updates:
                if k not in ALLOWED_META_FIELDS:
                    raise ValueError(f"不允许修改受保护字段: {k}")
        else:
            parsed_updates = {k: change["revised"] for k, change in changes.items()}
        op["changes"] = {k: {"expected_original": matched_theirs.get(k), "revised": val}
                         for k, val in parsed_updates.items() if matched_theirs.get(k) != val}
        op["revised_text"] = json.dumps({k: change["revised"] for k, change in op["changes"].items()}, ensure_ascii=False, indent=2)
        op["expected_original_text"] = json.dumps({k: matched_theirs.get(k) for k in op["changes"]}, ensure_ascii=False, indent=2)
        op.pop("meta_updates", None)
        op.pop("expected_original_meta", None)

    pat["status"] = "approved"
    pat["audit_meta"]["reviewed_by"] = "merge_resolver"
    pat["audit_meta"]["reviewed_at"] = now
    pat["audit_meta"]["merge_resolution"] = resolution
    return pat


def _strip_workshop_header_soft(text: str) -> str:
    """在本地稿不含工坊头注释时，安全剥离底本/作者新版中的工坊头注释以避免误报首行冲突。"""
    if "poem-workshop-meta:v1-start" not in text:
        return text
    try:
        from src.domain.character.independent_oc import _without_body_metadata

        return _without_body_metadata(text, all_workshop_fields=True)
    except ValueError:
        return re.sub(
            r"<%#\s*poem-workshop-meta:v1-start[\s\S]*?poem-workshop-meta:v1-end\s*%>(?:\r?\n){0,2}",
            "",
            text,
        )


def compare_dossier_three_way(
    *,
    base_content: str | None,
    local_content: str,
    remote_content: str | None,
    uid: int = 0,
    has_base_snapshot: bool = True,
) -> dict[str, Any]:
    """对档案本地版、原件底本与作者新版执行三方比对与安全行级自动合并（含 EJS 静态语法校验）。"""
    if remote_content is None:
        return {
            "status": "RETIRE_DELETED",
            "hasBaseSnapshot": bool(has_base_snapshot and base_content is not None),
            "baseContent": base_content,
            "localContent": local_content,
            "remoteContent": None,
            "mergedContent": None,
            "reason": "作者在新版世界书中已移除该条目，请决定保留独立覆写或归档。",
        }

    local_has_meta = "poem-workshop-meta:v1-start" in local_content
    cmp_local = local_content
    cmp_remote = remote_content if local_has_meta else _strip_workshop_header_soft(remote_content)
    cmp_base = (
        None
        if base_content is None
        else (base_content if local_has_meta else _strip_workshop_header_soft(base_content))
    )

    if cmp_local == cmp_remote:
        return {
            "status": "UNCHANGED",
            "hasBaseSnapshot": bool(has_base_snapshot and base_content is not None),
            "baseContent": base_content,
            "localContent": local_content,
            "remoteContent": remote_content,
            "mergedContent": remote_content,
            "reason": "本地版本与作者当前版本一致。",
        }

    if not has_base_snapshot or cmp_base is None:
        return {
            "status": "NO_BASELINE",
            "hasBaseSnapshot": False,
            "baseContent": base_content,
            "localContent": local_content,
            "remoteContent": remote_content,
            "mergedContent": None,
            "reason": "缺少更新前原件底本，请对照左右正文或补传旧原版对齐基线。",
        }

    if cmp_base == cmp_remote:
        return {
            "status": "CLEAN",
            "hasBaseSnapshot": True,
            "baseContent": base_content,
            "localContent": local_content,
            "remoteContent": remote_content,
            "mergedContent": local_content,
            "reason": "作者新版未改动此条，可安全沿用你的本地改动。",
        }

    if cmp_base == cmp_local:
        return {
            "status": "CLEAN",
            "hasBaseSnapshot": True,
            "baseContent": base_content,
            "localContent": local_content,
            "remoteContent": remote_content,
            "mergedContent": remote_content,
            "reason": "本地未改动原件正文，可直接采用作者新版。",
        }

    merged = _merge_source_text(cmp_base, cmp_local, cmp_remote)
    if merged is not None:
        syntax_ok = True
        if "<%" in merged:
            try:
                parsed = invoke_node_ejs_parser([{"uid": int(uid or 0), "content": merged}]).get(int(uid or 0), {})
                syntax_ok = bool(parsed.get("syntax_ok", True))
            except Exception:
                syntax_ok = False
        if syntax_ok:
            return {
                "status": "AUTO_MERGED",
                "hasBaseSnapshot": True,
                "baseContent": base_content,
                "localContent": local_content,
                "remoteContent": remote_content,
                "mergedContent": merged,
                "reason": "作者与本地修改位于不同行且 EJS 语法通过，已自动三方合并。",
            }

    return {
        "status": "CONFLICT_PAUSE",
        "hasBaseSnapshot": True,
        "baseContent": base_content,
        "localContent": local_content,
        "remoteContent": remote_content,
        "mergedContent": None,
        "reason": "作者新版与本地修改存在重叠或脚本冲突，请三方对比后裁决。",
    }
