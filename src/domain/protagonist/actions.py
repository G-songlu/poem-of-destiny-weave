"""主控详情富化与存档绑定、成长规划动作入口。"""

from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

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
