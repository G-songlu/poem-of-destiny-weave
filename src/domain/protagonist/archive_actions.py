"""主控风闻、决议与功成归档动作分发。"""

from __future__ import annotations

from .discussion import tavern_discussion_preview, _import_discussions
from .exports import export_extended_protagonist, export_session_worldbook
from .legacy_archive import _build_legacy_preview, _legacy_options, _save_legacy_character
from .normalization import RUMOR_STATES, _clean_str
from .store import load_protagonist, update_protagonist, _archive_action_result


def _archive_export_extras(service, record: dict) -> dict:
    wb = export_session_worldbook(record)
    return {
        "worldbookEntries": wb["entries_preview"],
        "activeSaveExport": export_extended_protagonist(service, record, "active_save_pack")["data"],
    }


def dispatch_protagonist_archive_action(service, action: str, args: dict, origin: str = "web") -> dict | None:
    edits = {"rumor_upsert": "rumor", "rumor_delete": "rumor_id",
             "decision_upsert": "decision", "decision_delete": "decision_id"}
    if action not in edits and action not in {"rumor_set_state", "discussion_preview", "discussion_import", "legacy_preview", "legacy_derive"}:
        return None
    data = {**args, **(args.get("data") if isinstance(args.get("data"), dict) else {})}
    pid = _clean_str(data.get("protagonistId") or data.get("protagonist_id") or data.get("id"))
    if not pid:
        raise ValueError("请选择主控档案。")
    root = service.protagonists_dir
    expected = data.get("expectedRevision", data.get("expected_revision"))
    operation = data.get("operationId", data.get("operation_id"))
    if expected is not None and (type(expected) is not int or expected < 0):
        raise ValueError("主控档案修订号无效，请刷新后重试。")
    if action == "rumor_set_state":
        rumor_id = _clean_str(
            data.get("rumorId")
            or data.get("rumor_id")
            or args.get("rumorId")
            or args.get("rumor_id")
        )
        state = data.get("state") if data.get("state") is not None else args.get("state")
        if not rumor_id or state not in RUMOR_STATES:
            raise ValueError("请选择一条已有风闻及其状态。")
        record = update_protagonist(
            pid, {"rumor_upsert": {"id": rumor_id, "state": state}},
            reason="调整风闻状态", expected_revision=expected, operation_id=operation, protagonists_dir=root,
        )
        return _archive_action_result(record, **_archive_export_extras(service, record))
    if action in edits:
        key = edits[action]
        raw = data.get(key)
        if key.endswith("_id"):
            raw = raw or data.get("rumorId" if key == "rumor_id" else "decisionId")
        if action.endswith("upsert"):
            id_keys = ("rumorId", "rumor_id") if key == "rumor" else ("decisionId", "decision_id")
            item_id = _clean_str(next((data.get(k) for k in id_keys if data.get(k)), ""))
            if raw is None or (key == "decision" and isinstance(raw, str)):
                keys = ("id", "title", "summary", "tone_or_region", "state", "visibility", "hooks", "trigger_hint") if key == "rumor" else (
                    "id", "topic", "decision", "rationale", "status", "source")
                has_pid = bool(data.get("protagonistId") or data.get("protagonist_id"))
                raw = {field: data[field] for field in keys if field in data and (field != "id" or has_pid)}
            if isinstance(raw, dict) and item_id and not _clean_str(raw.get("id")):
                raw = {**raw, "id": item_id}
        reason = {"rumor_upsert": "更新慢燃风闻", "rumor_delete": "移除慢燃风闻",
                  "decision_upsert": "更新讨论决策", "decision_delete": "移除讨论决策"}[action]
        receipt = {} if action.endswith("_upsert") else None
        record = update_protagonist(pid, {action: raw}, reason=reason, expected_revision=expected,
                                    operation_id=operation, protagonists_dir=root, row_receipt=receipt)
        return _archive_action_result(record, **_archive_export_extras(service, record), **(receipt or {}))
    if action == "discussion_preview":
        return tavern_discussion_preview(load_protagonist(pid, protagonists_dir=root))
    if action == "discussion_import":
        res = _import_discussions(pid, data.get("row_ids", data.get("rowIds")), root=root,
                                  expected_revision=expected, operation_id=operation)
        if isinstance(res, dict) and isinstance(res.get("protagonist"), dict):
            res.update(_archive_export_extras(service, res["protagonist"]))
            if service.source_dlc_path is None:
                res["discussion_preview"] = tavern_discussion_preview(res["protagonist"])
        return res
    options = _legacy_options(data)
    if action == "legacy_derive":
        return _save_legacy_character(service, pid, options, expected_revision=expected, operation_id=operation)
    record = load_protagonist(pid, protagonists_dir=root, expected_revision=expected)
    preview, _, _ = _build_legacy_preview(record, options, service.dossiers.protocol_baseline())
    return {"preview": preview}
