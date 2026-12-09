"""主控详情富化与存档绑定、成长规划动作入口。"""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

from src.core.text_edits import apply_text_edits, ensure_exclusive_content_edits
from src.protocol.combat_guardrail import check_board

from .exports import export_extended_protagonist
from .growth_legacy import (
    merge_growth_plan,
    _binding_rows,
    _growth_baseline,
    _growth_saves,
    _growth_view,
    _sync_bindings,
)
from .store import get_protagonist_version_snapshot, update_protagonist


_PROTAGONIST_TEXT_FIELDS: dict[str, tuple[str, ...]] = {
    "opening.greeting_text": ("opening", "greeting_text"),
    "opening.first_ai_reply": ("opening", "first_ai_reply"),
    "opening.companion_hooks": ("opening", "companion_hooks"),
    "persona.personality_core": ("persona", "personality_core"),
    "persona.speech_style": ("persona", "speech_style"),
    "persona.appearance": ("persona", "appearance"),
    "persona.attire": ("persona", "attire"),
    "persona.reputation": ("persona", "reputation"),
    "persona.important_dates": ("persona", "important_dates"),
    "persona.emotional_thresholds": ("persona", "emotional_thresholds"),
    "persona.combat_temperament": ("persona", "combat_temperament"),
    "persona.background": ("persona", "background"),
    "notes": ("notes",),
    "epithet": ("epithet",),
}

_PROTAGONIST_TEXT_FIELD_ALIASES: dict[str, str] = {
    "greeting_text": "opening.greeting_text",
    "greetingText": "opening.greeting_text",
    "opening.greetingText": "opening.greeting_text",
    "first_ai_reply": "opening.first_ai_reply",
    "firstAiReply": "opening.first_ai_reply",
    "opening.firstAiReply": "opening.first_ai_reply",
    "companion_hooks": "opening.companion_hooks",
    "companionHooks": "opening.companion_hooks",
    "opening.companionHooks": "opening.companion_hooks",
    "personality_core": "persona.personality_core",
    "personalityCore": "persona.personality_core",
    "persona.personalityCore": "persona.personality_core",
    "speech_style": "persona.speech_style",
    "speechStyle": "persona.speech_style",
    "persona.speechStyle": "persona.speech_style",
    "appearance": "persona.appearance",
    "attire": "persona.attire",
    "reputation": "persona.reputation",
    "important_dates": "persona.important_dates",
    "importantDates": "persona.important_dates",
    "emotional_thresholds": "persona.emotional_thresholds",
    "emotionalThresholds": "persona.emotional_thresholds",
    "combat_temperament": "persona.combat_temperament",
    "combatTemperament": "persona.combat_temperament",
    "background": "persona.background",
}


def _resolve_protagonist_text_field(raw_field: str) -> str:
    cleaned = str(raw_field or "").strip()
    canonical = _PROTAGONIST_TEXT_FIELD_ALIASES.get(cleaned, cleaned)
    if canonical not in _PROTAGONIST_TEXT_FIELDS:
        valid = ", ".join(sorted(_PROTAGONIST_TEXT_FIELDS))
        raise ValueError(f"不支持的主控局部编辑字段「{cleaned}」。支持的长文段字段：{valid}。")
    return canonical


def _get_nested_text(obj: dict, path: tuple[str, ...]) -> str:
    cur = obj
    for key in path:
        if not isinstance(cur, dict):
            return ""
        cur = cur.get(key)
    return cur if isinstance(cur, str) else ""


def _has_nested_key(obj: dict, path: tuple[str, ...]) -> bool:
    cur = obj
    for key in path[:-1]:
        if not isinstance(cur, dict) or key not in cur or not isinstance(cur[key], dict):
            return False
        cur = cur[key]
    return isinstance(cur, dict) and path[-1] in cur and cur[path[-1]] is not None


def _set_nested_text(obj: dict, path: tuple[str, ...], value: str) -> None:
    cur = obj
    for key in path[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[key] = nxt
        cur = nxt
    cur[path[-1]] = value


def apply_protagonist_text_edits(record: dict, patch: dict) -> tuple[dict, list[dict]]:
    """对主控长文段（开场白、人设核心、说话风格、外貌/背景、备注等）应用局部文本替换。

    支持 ``patch["edits"]`` 或 ``patch["textEdits"]``（兼收 ``text_edits``），每项形如
    ``{field?, oldText, newText, replaceAll?}``；与对应字段的全量覆写互斥。
    """
    if not isinstance(patch, dict):
        return patch, []
    present_keys = [k for k in ("edits", "textEdits", "text_edits") if k in patch and patch[k] is not None]
    if not present_keys:
        return patch, []
    if len(present_keys) > 1:
        raise ValueError(f"{' 与 '.join(present_keys)} 不能同时传入，请仅使用 edits 或 textEdits 之一。")

    edit_key = present_keys[0]
    raw_edits = patch[edit_key]
    if not isinstance(raw_edits, list) or not raw_edits:
        raise ValueError(f"{edit_key} 必须为非空列表，每项需包含 oldText 与 newText（可选 field / replaceAll）。")

    new_patch = deepcopy(patch)
    for k in ("edits", "textEdits", "text_edits"):
        new_patch.pop(k, None)

    working: dict[str, str] = {
        field_name: _get_nested_text(record, path)
        for field_name, path in _PROTAGONIST_TEXT_FIELDS.items()
    }
    touched_fields: set[str] = set()
    receipts: list[dict] = []

    for idx, item in enumerate(raw_edits):
        if not isinstance(item, dict):
            raise ValueError(f"第 {idx + 1} 项局部替换必须为对象（含 oldText / newText，可选 field）。")
        raw_field = item.get("field") if item.get("field") is not None else item.get("path")
        old_text = item.get("oldText") if item.get("oldText") is not None else item.get("old_text")
        if not isinstance(old_text, str) or not old_text:
            raise ValueError(f"第 {idx + 1} 项局部替换缺少非空字符串 oldText。")

        if raw_field is not None and str(raw_field).strip():
            target_field = _resolve_protagonist_text_field(str(raw_field))
        else:
            hits = [fname for fname, text in working.items() if text and old_text in text]
            if not hits:
                populated = [fname for fname, text in working.items() if text]
                pop_desc = ", ".join(populated) if populated else "（当前所有长文段均为空）"
                raise ValueError(
                    f"第 {idx + 1} 项局部替换未指定 field，且在主控现有长文段中均未命中 oldText。"
                    f"当前非空字段：{pop_desc}；支持字段：{', '.join(sorted(_PROTAGONIST_TEXT_FIELDS))}。"
                )
            if len(hits) > 1:
                raise ValueError(
                    f"第 {idx + 1} 项局部替换未指定 field，但 oldText 同时命中了多个字段：{', '.join(hits)}。"
                    "请显式指定 field 后重试。"
                )
            target_field = hits[0]

        path = _PROTAGONIST_TEXT_FIELDS[target_field]
        if target_field not in touched_fields:
            ensure_exclusive_content_edits(
                _has_nested_key(new_patch, path),
                True,
                content_field=target_field,
                edits_field=edit_key,
            )

        single_edit = {k: v for k, v in item.items() if k not in {"field", "path"}}
        updated_text, single_receipts = apply_text_edits(working[target_field], [single_edit])
        working[target_field] = updated_text
        touched_fields.add(target_field)
        for rec in single_receipts:
            receipts.append({**rec, "index": idx, "field": target_field})

    for field_name in touched_fields:
        _set_nested_text(new_patch, _PROTAGONIST_TEXT_FIELDS[field_name], working[field_name])

    return new_patch, receipts


def enrich_protagonist_detail(service, record, base_detail, *, baseline=None, saves_by_id=None):
    from .discussion import tavern_discussion_preview

    discussion = (tavern_discussion_preview(record) if service.source_dlc_path is None
                  else {"available": False, "count": 0, "rows": []})
    saves = saves_by_id if isinstance(saves_by_id, dict) else _growth_saves(service)
    return {
        "growth": _growth_view(service, record, saves, baseline=baseline),
        "discussion_preview": discussion,
        "activeSaveExport": export_extended_protagonist(service, record, "active_save_pack")["data"],
    }


def dispatch_extended_protagonist_action(service, action, args, origin="web"):
    from src.domain.dossier.dossier_store import DossierConflict
    from .store import load_protagonist, _check_replay, _digest_payload, _validate_operation_id
    from .archive_actions import dispatch_protagonist_archive_action

    if action == "version_snapshot":
        data = {**args, **(args.get("data") if isinstance(args.get("data"), dict) else {})}
        pid = str(data.get("protagonistId") or data.get("protagonist_id") or data.get("id") or "").strip()
        vid = str(data.get("versionId") or data.get("version_id") or "").strip()
        if not pid or not vid:
            raise ValueError("请提供 protagonistId 与 versionId。")
        return get_protagonist_version_snapshot(pid, vid, protagonists_dir=service.protagonists_dir)
    if action not in {"save_bind", "save_sync", "growth_view", "plan_save", "plan_delete"}:
        return dispatch_protagonist_archive_action(service, action, args, origin=origin)
    data = {**args, **(args.get("data") if isinstance(args.get("data"), dict) else {})}
    pid = data.get("protagonistId") or data.get("protagonist_id") or data.get("id")
    expected = data.get("expectedRevision", data.get("expected_revision"))
    operation_id = _validate_operation_id(data.get("operationId", data.get("operation_id")))
    record = load_protagonist(pid, protagonists_dir=service.protagonists_dir, include_internal=True)
    saves = _growth_saves(service)
    baseline_protocol = service.dossiers.protocol_baseline()
    save_id = str(data.get("save_id") or data.get("saveId") or "").strip()
    plan_id = str(data.get("plan_id") or data.get("planId") or "").strip()
    digest = (_digest_payload(action, [pid, save_id, plan_id]) if action == "plan_delete"
              else _digest_payload(action, [pid, save_id, data.get("title"), data.get("plan"), plan_id]))
    replay = _check_replay(record, operation_id, digest)
    operations = record.pop("_operations", {})
    if replay is not None:
        if action == "plan_delete":
            save_id = operations[operation_id].get("context", {}).get("save_id", save_id)
        return {"protagonistId": pid, "revision": replay["revision"], "record": replay,
                "growth": _growth_view(service, replay, saves, save_id, baseline=baseline_protocol)}
    if expected is not None and (type(expected) is not int or expected != record["revision"]):
        raise DossierConflict("主控档案已更新，请刷新后再操作。")
    patch, reason = {}, ""
    operation_context = None
    if action in {"save_bind", "save_sync"}:
        bindings = _sync_bindings(record, saves, save_id, bind=action == "save_bind")
        if operation_id or bindings != record.get("save_bindings"):
            patch, reason = {"save_bindings": bindings}, "同步酒馆存档进度"
    elif action == "plan_save":
        save_id, baseline = _growth_baseline(record, saves, save_id)
        title = str(data.get("title") or "").strip()
        if not title:
            raise ValueError("请给下一阶段规划起个名字。")
        override = data.get("plan", {})
        plans = deepcopy(record.get("build_plans") or [])
        old = next((row for row in plans if row.get("id") == plan_id), None) if plan_id else None
        if plan_id and not old:
            raise ValueError("没有找到要更新的构筑规划。")
        if old and old.get("save_id") not in (None, "", save_id):
            raise ValueError("这份规划属于另一个存档。")
        plan = merge_growth_plan(old["plan"] if old else baseline, override)
        plan["name"] = title
        # Review before persisting so malformed cards cannot break the detail page.
        check_board({"plans": [deepcopy(plan)]}, baseline_protocol)
        if old:
            old.update(title=title, plan=plan)
        else:
            plans.append({"id": "plan_" + uuid4().hex[:12], "save_id": save_id, "title": title, "plan": plan})
        patch, reason = {"build_plans": plans}, "保存下一阶段构筑规划"
    elif action == "plan_delete":
        if not plan_id:
            raise ValueError("请选择要删除的成长规划稿。")
        plan = next((row for row in record.get("build_plans") or []
                     if isinstance(row, dict) and row.get("id") == plan_id), None)
        if plan is None:
            raise ValueError("没有找到要删除的成长规划稿。")
        plan_save_id = str(plan.get("save_id") or "")
        if save_id and plan_save_id and save_id != plan_save_id:
            raise ValueError("这份规划属于另一个存档。")
        bound_ids = [row["save_id"] for row in _binding_rows(record)]
        if save_id and save_id not in bound_ids:
            raise ValueError("请先绑定所选酒馆存档。")
        if not save_id and bound_ids:
            save_id = plan_save_id if plan_save_id in bound_ids else bound_ids[0]
        patch, reason = {"plan_delete": plan_id}, "删除下一阶段构筑规划"
        operation_context = {"save_id": save_id}
    if patch:
        record = update_protagonist(pid, patch, reason=reason, expected_revision=record["revision"],
                                    operation_id=operation_id, operation_digest=digest, operation_context=operation_context,
                                    protagonists_dir=service.protagonists_dir)
    return {"protagonistId": pid, "revision": record["revision"], "record": record,
            "growth": _growth_view(service, record, saves, save_id, baseline=baseline_protocol),
            "activeSaveExport": export_extended_protagonist(service, record, "active_save_pack")["data"]}
