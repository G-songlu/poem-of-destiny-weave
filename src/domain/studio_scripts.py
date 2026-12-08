"""脚本预检、精确替换和本地导出。第三方模板只读取和静态解析。"""

from __future__ import annotations

import json
import re
from contextlib import closing
from pathlib import Path

from src.protocol.auditor import POWER_TAG_RE, _effective_quality_cap
from src.domain.character.character_builder import (
    build_standalone_character_worldbook, generate_safe_character_ejs,
    quick_audit_character, sanitize_ai_character_payload,
)
from src.domain.workshop.compiler import DIST_DIR, compile_compatible_dlc
from src.core.db import DEFAULT_DB_PATH
from src.core.worldbook_lookup import load_entry_record, resolve_entry_source_ref
from src.domain.dossier.dossier_store import DEFAULT_CHARACTER_DRAFT_NAME, _atomic_write
from src.domain.dossier.dossier_workflow import exact_text, view_url
from src.domain.dossier.dossier_worldbook import synthesize_entry_skeleton
from src.domain.event.event_builder import (
    audit_event_graph, build_standalone_event_worldbook, extract_event_graph_from_entry,
    generate_safe_event_ejs, sanitize_event_graph_ir, simulate_event_states,
)
from src.domain.entry_reader import signed_profile_author
from src.domain.workshop.patches import create_new_entry_patch, create_span_patch, list_patches, set_patch_status
from src.protocol.rules_baseline import extract_rules_baseline
from src.core.safety import ProtectedEntryLockedError, assert_writable_path, character_author, entry_name, is_protected_oc, load_config, sha256_text
from src.core.scanner import extract_character_name, invoke_node_ejs_parser
from src.protocol.workshop_identity import source_identity


_VOICE_SOURCE_MARKER = re.compile(
    r"<%|<\s*/?\s*script\b|^[ \t]{0,3}(?:`{3,}|~{3,})[ \t]*(?:ejs|js|javascript|ts|typescript|html)\b",
    re.IGNORECASE | re.MULTILINE,
)


def read_entry(uid: int, db_path: Path = DEFAULT_DB_PATH, *, source_dlc_path: Path | None = None) -> dict:
    record = load_entry_record(uid, db_path=db_path, source_dlc_path=source_dlc_path)
    if record is None:
        raise FileNotFoundError(f"索引与世界书中均未找到条目 {uid}。")
    try:
        config = load_config()
    except (OSError, ValueError):
        config = {}
    if record["from_db"]:
        raw = record["row"]
        locked, reason = is_protected_oc(raw, config)
        author = character_author("primary_dlc", uid, raw["comment"], config)
        signature = signed_profile_author(raw["raw_content"], entry_name(raw["comment"]))
        identity = source_identity("已安装 DLC 索引", raw["provenance_status"], author, signature)
        return {"uid": uid, "title": raw["comment"], "character_name": raw["character_name"],
                **identity, "source": identity["source_label"], "protected": locked, "protected_reason": reason,
                "content": raw["raw_content"], "contentSHA256": raw["content_sha256"],
                "event_blocks": json.loads(raw.get("event_blocks_json") or "[]")}

    raw_content = record["raw_content"]
    comment = record["comment"]
    entry = record["entry"]
    source_role = record["source_role"]
    if "<%" in raw_content or "<event" in raw_content.lower():
        parsed = invoke_node_ejs_parser([{"uid": uid, "comment": comment, "content": raw_content}]).get(uid, {})
        event_blocks = list(parsed.get("event_blocks") or [])
    else:
        parsed = {}
        event_blocks = []
    character_name = extract_character_name(comment, parsed, raw_content) or entry_name(comment)
    if source_role == "official_worldbook":
        source_label_base, provenance_status, project_id = "官方世界书", "OFFICIAL_WORLDBOOK", "OFFICIAL_WORLDBOOK"
    elif source_role == "char_archive_book":
        source_label_base, provenance_status, project_id = "角色档案", "CHAR_ARCHIVE", "CHAR_ARCHIVE"
    else:
        extra = entry.get("extra") if isinstance(entry.get("extra"), dict) else {}
        cw_pid = str(extra.get("cw_project_id") or "").strip()
        source_label_base = "已安装 DLC"
        provenance_status = "VERIFIED_WORKSHOP" if cw_pid else "LOCAL_NATIVE"
        project_id = cw_pid or "LOCAL_NATIVE"
    locked, reason = is_protected_oc(
        {"project_id": project_id, "comment": comment, "character_name": character_name},
        config,
    )
    author = character_author(source_role, uid, comment, config)
    signature = signed_profile_author(raw_content, entry_name(comment))
    identity = source_identity(source_label_base, provenance_status, author, signature)
    return {"uid": uid, "title": comment, "character_name": character_name,
            **identity, "source": identity["source_label"], "protected": locked, "protected_reason": reason,
            "content": raw_content, "contentSHA256": record["content_sha256"],
            "event_blocks": event_blocks}


def static_check(content: str) -> dict:
    result = invoke_node_ejs_parser([{"uid": 0, "content": content}]).get(0, {})
    warnings = []
    if not result.get("syntax_ok"):
        warnings.append(result.get("syntax_error") or "静态语法校验未返回结果。")
    warnings.extend(f"脚本中直接使用了酒馆宏。{item}" for item in result.get("macro_hazards", []))
    warnings.extend(f"初始化可能覆盖既有存档。{item}" for item in result.get("init_risks", []))
    if any(p.get("invalid_official_op") for p in result.get("json_patches", [])):
        warnings.append("脚本使用了酒馆不支持的写入操作。")
    return {"ok": not warnings, "warnings": warnings}


def _character_script(context: dict, supplied: dict) -> tuple[dict, str]:
    if not context.get("combat_enabled"):
        raise ValueError("此方向尚未开启「战斗能力与技术建档」。普通人物稿可直接导出文字或纯文本世界书。")
    draft = sanitize_ai_character_payload({"name": context["name"], **supplied})
    return draft, generate_safe_character_ejs(draft)


def _parse_power_number(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value == value and abs(value) != float("inf") else None
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text):
            return float(text)
        match = POWER_TAG_RE.search(text)
        if match:
            return float(match.group(1))
    return None


def _character_preview(context: dict, supplied: dict) -> tuple[dict, str, dict]:
    draft, ejs = _character_script(context, supplied)
    audit = quick_audit_character(draft, ejs)
    baseline = extract_rules_baseline()
    limits = baseline["quality_limits"]
    for skill in draft["skills"]:
        quality, _ = _effective_quality_cap(skill.get("quality"), draft.get("lifeTier"), baseline, cap_by_tier=True)
        cap = limits.get(quality, {})
        upper = cap.get("skill_power") or cap.get("power")
        powers: list[float] = []
        field_power = _parse_power_number(skill.get("power"))
        if field_power is not None:
            powers.append(field_power)
        match = POWER_TAG_RE.search(" ".join(str(t) for t in (skill.get("tags") or [])))
        if match:
            powers.append(float(match.group(1)))
        if upper and powers and max(powers) > upper[1]:
            audit["warnings"].append({"severity": "P0", "code": "SKILL-POWER", "title": f"「{skill['name']}」威力超出 {quality} 上限 {upper[1]:g}"})
            audit["counts"]["p0"] += 1
            audit["counts"]["total"] += 1
            audit["ok"] = False
    return draft, ejs, audit


def event_preview(supplied: dict, *, combat_enabled: bool = False) -> dict:
    if not isinstance(supplied, dict) or not isinstance(supplied.get("nodes"), list) or not supplied["nodes"]:
        raise ValueError("请提供带有场景节点的事件草稿。")
    draft = sanitize_event_graph_ir(supplied)
    gate = draft["lazy_gate"]
    if not combat_enabled and any(c["kind"] == "stat_expr" for c in gate["conditions"]):
        raise ValueError("战斗属性触发仅在开启战斗能力建档后使用。")
    ejs = generate_safe_event_ejs(draft)
    audit = audit_event_graph(draft, ejs)
    if not gate["enabled"] or not gate["conditions"]:
        audit["warnings"].append({"severity": "P0", "code": "EVENT-LAZY-GATE", "title": "请设定事件开始条件，避免每轮触发"})
        audit["counts"]["p0"] += 1
        audit["counts"]["total"] += 1
        audit["ok"] = False
    return {"draft": draft, "rendered_ejs": ejs, "audit": audit, "preview": simulate_event_states(draft, ejs)}


def _require_audit(audit: dict) -> None:
    if audit.get("ok"):
        return
    warnings = audit.get("warnings", [])
    details = [item.get("title", item.get("detail", "")) if isinstance(item, dict) else str(item) for item in warnings]
    raise ValueError("静态检查暂未通过。" + " / ".join(details[:8]))


def review_script_proposal(context: dict, target: str, content: str) -> tuple[str, dict]:
    raw = json.loads(content)
    if not isinstance(raw, dict):
        raise ValueError("脚本提案须为完整方案，不可只提交摘句。")
    if target == "event_graph":
        event = event_preview(raw, combat_enabled=bool(context.get("combat_enabled")))
        _require_audit(event["audit"])
        _require_audit(static_check(event["rendered_ejs"]))
        return "event_graph", event["draft"]
    # Combat findings are returned with the revision, including the player's scoped exceptions.
    draft, ejs = _character_script(context, raw)
    _require_audit(static_check(ejs))
    return "structured_draft", draft


def make_ejs_draft(
    args: dict,
    context: dict | None,
    *,
    db_path: Path,
    patches_dir: Path,
    port: int,
    source_dlc_path: Path | None = None,
) -> dict:
    action = args["action"]
    if action == "lint":
        return {"source": "static", **static_check(exact_text(args.get("content"), "脚本正文"))}
    if action == "character":
        draft, ejs, audit = _character_preview(context or {}, args["draft"])
        return {"draft": draft, "rendered_ejs": ejs, "audit": audit}
    if action == "event":
        return event_preview(args["draft"], combat_enabled=bool((context or {}).get("combat_enabled")))
    if action not in {"preview_span", "save_span"}:
        raise ValueError("未识别的脚本操作。")
    entry = read_entry(args["uid"], db_path, source_dlc_path=source_dlc_path)
    if entry["protected"]:
        raise ProtectedEntryLockedError("这个本地角色的源条目受保护。可继续只读查看。")
    raw = entry["content"]
    start, end = args["start"], args["end"]
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
        raise ValueError("请从同一份原文选择有效的替换区间。")
    old = raw[start:end]
    span_hash = sha256_text(old)
    updated = args.get("replacement")
    if not isinstance(updated, str) or len(updated) > 250_000 or updated == old:
        raise ValueError("请提供有实际改动的替换正文，删除片段可传空文本。")
    expected_span = args.get("expectedSpanSHA256", span_hash if action == "preview_span" else None)
    if args.get("expectedEntrySHA256") != entry["contentSHA256"] or expected_span != span_hash:
        raise ValueError("原文已变化，先重新读取目标条目和选定片段。")
    audit = static_check(raw[:start] + updated + raw[end:])
    receipt = {"uid": args["uid"], "start": start, "end": end, "before": old, "after": updated, "audit": audit,
               "expectedEntrySHA256": entry["contentSHA256"], "expectedSpanSHA256": span_hash}
    if action == "save_span":
        exact_text(args.get("userQuote"), "确认保存这段补丁的用户原话")
        if args.get("replacementSHA256") != sha256_text(updated):
            raise ValueError("确认的替换正文与草稿不一致。")
        _require_audit(audit)
        path = create_span_patch(uid=args["uid"], span_start=start, span_end=end, revised_text=updated,
            expected_entry_sha256=entry["contentSHA256"], expected_span_sha256=span_hash,
            preserve_existing=True, db_path=db_path, patches_dir=patches_dir, proposed_by="mingding_chat")
        receipt.update(patchId=path.stem, path=str(path), viewURL=view_url(port=port, view="workshop"))
    return {**receipt, "replacementSHA256": sha256_text(updated)}


def inspect_graph(uid: int, *, db_path: Path, port: int, source_dlc_path: Path | None = None) -> dict:
    graph = extract_event_graph_from_entry(uid, db_path=db_path, source_dlc_path=source_dlc_path)
    source_ref = resolve_entry_source_ref(uid, db_path=db_path, source_dlc_path=source_dlc_path)
    return {"draft": graph, "viewURL": view_url(port=port, view="events", sourceRef=source_ref), "source": "read-only"}


def _prepare_voice_worldbook(context: dict, trigger_names: list[str] | None) -> tuple[str, str, dict]:
    text = context.get("formal_markdown")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("这个方向还没有正式语料文稿，请先采用完整稿。")
    if _VOICE_SOURCE_MARKER.search(text):
        raise ValueError("正式文稿含脚本源码。请先采用纯文字语料，再导出配套世界书。")
    if not isinstance(trigger_names, list) or not trigger_names:
        raise ValueError("请用 triggerNames 指定至少一个在酒馆实际使用的角色称名。")
    keys = []
    for value in trigger_names:
        name = exact_text(value, "触发称名", 160).strip()
        if re.search(r"[\x00-\x1f\x7f]|<%|%>|\{\{|\}\}", name) or re.fullmatch(r"/.+/[a-z]*", name, re.I):
            raise ValueError("触发称名须为角色的实际称名。")
        if name not in keys:
            keys.append(name)
    title = f"配套语料：{context['name']}"
    worldbook = build_standalone_character_worldbook({"name": context["name"], "comment": title}, text)
    entry = worldbook["entries"]["0"]
    identity = f"voice_worldbook:{context['dossier_id']}:{context['branchId']}"
    uid = 1_000_000 + int(sha256_text(identity)[:7], 16)
    entry.update(uid=uid, key=keys, matchWholeWords=False)
    worldbook["entries"] = {str(uid): entry}
    return "voice-worldbook.json", json.dumps(worldbook, ensure_ascii=False, indent=2), {
        "ok": True, "kind": "voice_text", "triggerNames": keys, "contentSHA256": sha256_text(text),
    }


def prepare_export(context: dict, fmt: str, *, trigger_names: list[str] | None = None) -> tuple[str, str, dict]:
    if context.get("manuscript_needs_review"):
        raise ValueError("这份文稿还有刚撤回或已修改的设定。请先采用修订后的完整稿。")
    if fmt == "voice_worldbook":
        return _prepare_voice_worldbook(context, trigger_names)
    text = str(context.get("formal_markdown") or "")
    if not text.strip() and context.get("structured_draft"):
        text = synthesize_entry_skeleton(context, context)
    elif not text.strip() and not context.get("event_graph"):
        name = context.get("name") or DEFAULT_CHARACTER_DRAFT_NAME
        tagline = str(context.get("tagline") or "").strip()
        text = f"# {name}" + (f"\n> {tagline}" if tagline else "")
    event = context.get("event_graph")
    if fmt in {"md", "txt"}:
        return f"manuscript.{fmt}", text, {"ok": True, "kind": "text"}
    if event:
        prepared = event_preview(event, combat_enabled=bool(context.get("combat_enabled")))
        ejs, audit = prepared["rendered_ejs"], prepared["audit"]
        worldbook = build_standalone_event_worldbook(prepared["draft"], ejs)
    elif context.get("combat_enabled") and context.get("structured_draft"):
        draft, ejs, audit = _character_preview(context, {**context["structured_draft"], "mainContent": text})
        worldbook = build_standalone_character_worldbook(draft, ejs)
    else:
        if fmt == "ejs":
            raise ValueError("当前方向还没有采用过脚本草案。文字稿可导出为 Markdown、TXT 或纯文本世界书。")
        if "<%" in text:
            raise ValueError("正文有脚本起始标记，请单独审阅脚本或明确改为纯文字。")
        ejs, audit = text, {"ok": True, "kind": "text"}
        worldbook = build_standalone_character_worldbook({"name": context["name"]}, text)
    _require_audit(audit)
    _require_audit(static_check(ejs))
    if fmt == "ejs":
        return "script.ejs", ejs, audit
    return "worldbook.json", json.dumps(worldbook, ensure_ascii=False, indent=2), audit


def export_dossier(
    context: dict, fmt: str, *, db_path: Path, patches_dir: Path, dist_dir: Path = DIST_DIR, port: int = 18473,
    trigger_names: list[str] | None = None,
) -> dict:
    if fmt not in {"md", "txt", "ejs", "json", "patch", "voice_worldbook"}:
        raise ValueError("无法识别这个导出格式。")
    filename, content, audit = prepare_export(context, fmt, trigger_names=trigger_names)
    if fmt == "patch":
        entry = json.loads(content)["entries"]["0"]
        path = create_new_entry_patch(comment=entry["comment"], content=entry["content"], keys=entry["key"],
            entry_type="事件" if context.get("event_graph") else "角色/NPC", preserve_existing=True,
            db_path=db_path, patches_dir=patches_dir, proposed_by="mingding_chat")
        return {"format": fmt, "patchId": path.stem, "path": str(path), "audit": audit,
                "status": "patch_created", "viewURL": view_url(port=port, view="workshop")}
    digest = sha256_text(content)
    relative = Path(context["dossier_id"]) / context["branchId"] / digest[:20] / filename
    path = assert_writable_path(dist_dir / "studio" / relative)
    raw = content.encode("utf-8")
    if not path.exists() or path.read_bytes() != raw:
        _atomic_write(path, raw)
    return {"format": fmt, "filename": filename, "path": str(path), "sha256": digest, "audit": audit,
            "downloadURL": view_url(port=port, artifact=relative.as_posix()),
            "viewURL": view_url(context["dossier_id"], port=port, branch=context["branchId"], view="export")}


def _patch_digest(patch: dict) -> str:
    body = [patch["target"], patch["operation"]]
    return sha256_text(json.dumps(body, ensure_ascii=False, sort_keys=True))


def audit_patch(
    args: dict,
    *,
    patches_dir: Path,
    db_path: Path,
    port: int,
    source_dlc_path: Path | None = None,
) -> dict:
    patches = list_patches(patches_dir)
    patch_id = args.get("patchId")
    if not patch_id:
        return {"patches": [{"patchId": p["patch_id"], "status": p["status"],
                             "title": p["target"]["field_key"], "contentSHA256": _patch_digest(p)} for p in patches]}
    patch = next((p for p in patches if p["patch_id"] == patch_id), None)
    if patch is None:
        raise FileNotFoundError("找不到这份补丁。")
    digest = _patch_digest(patch)
    if args["format"] == "approve_patch":
        exact_text(args.get("userQuote"), "确认这份补丁的用户原话")
        if args.get("contentSHA256") != digest:
            raise ValueError("补丁已改动，请重新审阅。")
        if patch["status"] == "rejected":
            raise ValueError("此补丁已被否决。")
        if patch["status"] == "draft":
            if patch["operation"]["mode"] != "entry_create":
                entry = read_entry(patch["target"]["source_uid"], db_path, source_dlc_path=source_dlc_path)
                if entry["protected"]:
                    raise ProtectedEntryLockedError("受保护角色的补丁需要沿用原有人工解锁流程。")
            set_patch_status(patch_id, "approved", reviewer="user_via_chat", patches_dir=patches_dir)
            patch["status"] = "approved"
    return {"patch": patch, "contentSHA256": digest, "viewURL": view_url(port=port, view="workshop")}


def package_compat(*, patches_dir: Path, source_dlc_path: Path | None, dist_dir: Path) -> dict:
    return compile_compatible_dlc(patches_dir=patches_dir, source_dlc_path=source_dlc_path,
        output_path=dist_dir / "mingding_studio_compat.json", require_all_patches=True)
