"""聊天和网页共享同一组编年操作。"""

from copy import deepcopy

from src.core.text_edits import apply_text_edits, ensure_exclusive_content_edits

from .audit import audit_project, official_catalog, project_overview
from .compiler import compile_project
from .extraction import extract_generation, source_catalog
from .store import MODES, commit, delete_project, list_projects, load_project, normalize_project, require_bool
from .targets import completed_event_choices


def _ref(row):
    return row.get("source_book"), str(row.get("uid"))


def _find(rows, predicate, label):
    match = next((row for row in rows if predicate(row)), None)
    if match is None:
        raise ValueError("找不到" + label + "。")
    return match


def _fields(patch, allowed):
    allowed_list = sorted(allowed)
    if not isinstance(patch, dict) or not patch:
        raise ValueError(f"修改项为空或格式不正确。合法字段：{', '.join(allowed_list)}。")
    unknown = sorted(patch.keys() - allowed)
    if unknown:
        raise ValueError(
            f"修改项包含此处不能修改的字段：{', '.join(unknown)}。"
            f"合法字段：{', '.join(allowed_list)}。"
        )


def _detach_target(project, old):
    """一条原件改由另一篇承接时，撤掉原绑定的两类指令。"""
    for entry in project["entries"]:
        directives = entry.get("target_directives", {})
        changed = False
        for key in ("replace_targets", "disable_targets"):
            previous = directives.get(key, [])
            kept = [target for target in previous
                    if not (_ref(target) == _ref(old) if isinstance(target, dict)
                            else target == old["directive_tag"])]
            if len(kept) != len(previous):
                directives[key] = kept
                changed = True
        if changed:
            entry["override_mode"] = ("surgical_replace" if directives.get("replace_targets") else
                                      "disable_event" if directives.get("disable_targets") else "coexist")


def _patch_target(service, project, patch, *, event_only=False):
    _fields(patch, {"source_book", "uid", "entry_id", "override_mode"} | ({"enabled"} if event_only else set()))
    catalog = official_catalog(service)
    events = {_ref(row) for row in catalog["events"]}
    old = _find(catalog["events"] if event_only else catalog["factions"] + catalog["events"],
                lambda row: _ref(row) == _ref(patch), "指定的原条")
    is_event = _ref(old) in events
    mode = patch.get("override_mode", "disable_event" if event_only else None)
    if event_only and not require_bool(patch.get("enabled", True)):
        mode = "coexist"
    if mode not in MODES or mode == "disable_event" and not is_event:
        raise ValueError("请为势力或地域选择共存或局部替换，停用旧条只用于常驻事件。")
    if mode != "coexist" and not old["directive_tag"]:
        raise ValueError("酒馆指令无法唯一指向该原条，请保持共存。")
    _detach_target(project, old)
    entry = None
    if mode == "surgical_replace":
        entry = _find(project["entries"], lambda row: row["entry_id"] == patch.get("entry_id")
                      and row["layer"].startswith("L2_"), "承接替换的 L2 条目")
        directives = entry["target_directives"]
        if directives.get("disable_targets") or len(directives.get("replace_targets", [])) >= 2:
            raise ValueError("每篇变迁最多承接两条原件，且不能同时办理事件停用。")
        directives["replace_targets"].append({k: old[k] for k in ("source_book", "uid", "directive_tag")})
        entry["override_mode"] = mode
    if is_event:
        choice = dict(old, enabled=mode != "coexist", override_mode=mode)
        if entry:
            choice["entry_id"] = entry["entry_id"]
        project["event_disables"] = [row for row in project["event_disables"] if _ref(row) != _ref(old)] + [choice]
    else:
        tracked = project.setdefault("tracked_targets", [])
        if not any(_ref(row) == _ref(old) for row in tracked):
            tracked.append({k: old[k] for k in ("source_book", "uid")})


def _delete_entry(project, eid):
    entry = _find(project["entries"], lambda row: row["entry_id"] == eid, "要删除的条目")
    if entry["layer"] == "L1_era_anchor":
        raise ValueError("时代总纲不可删除。")
    project["entries"].remove(entry)
    for event in project["event_disables"]:
        if event.get("entry_id") == eid:
            event.pop("entry_id")
            event.update(enabled=False, override_mode="coexist")


def _patched(service, project, args):
    project = deepcopy(project)
    edit_receipts = []
    if "patch_entry" in args:
        patch = args["patch_entry"]
        _fields(patch, {"entry_id", "enabled", "key", "keysecondary", "selective", "constant", "order",
                        "override_mode", "content", "edits", "expected_sha256", "title",
                        "target_directives", "prevent_recursion", "exclude_recursion"})
        has_content = "content" in patch and patch.get("content") is not None
        has_edits = "edits" in patch and patch.get("edits") is not None
        ensure_exclusive_content_edits(
            has_content,
            has_edits,
            content_field="patch_entry.content",
            edits_field="patch_entry.edits",
        )
        entry = _find(project["entries"], lambda row: row["entry_id"] == patch.get("entry_id"), "要修改的条目")
        patch_copy = deepcopy(patch)
        edits = patch_copy.pop("edits", None)
        expected_sha = patch_copy.pop("expected_sha256", None)
        if has_edits:
            new_content, edit_receipts = apply_text_edits(
                str(entry.get("content") or ""),
                edits,
                expected_sha256=expected_sha,
            )
            patch_copy["content"] = new_content
        entry.update(patch_copy)
        flags = [require_bool(patch[k]) for k in ("prevent_recursion", "exclude_recursion") if k in patch]
        if flags:
            if len(set(flags)) > 1:
                raise ValueError("防递归保护的两个方向须一并开关。")
            entry.update(prevent_recursion=flags[0], exclude_recursion=flags[0])
    if "patch_probes" in args:
        project["probe_cases"] = deepcopy(args["patch_probes"])
    if "delete_entry_id" in args:
        _delete_entry(project, args["delete_entry_id"])
    if "patch_meta" in args:
        meta = args["patch_meta"]
        _fields(meta, {"title", "opening_time_text", "include_control_entry"})
        project.update(meta)
    if "patch_event_disable" in args:
        _patch_target(service, project, args["patch_event_disable"], event_only=True)
    if "patch_target" in args:
        _patch_target(service, project, args["patch_target"])
    return project, edit_receipts


def _envelope(service, project, *, persist=False, expected=None):
    audit = project_overview(service, project)
    if persist:
        project = commit(service, project, expected)
    return {"project": dict(project, entries=audit["entries"]), "audit": audit, "token_summary": audit["token_summary"]}


def _add_finished_events(service, project):
    known = {_ref(row) for row in project["event_disables"]}
    for choice in completed_event_choices(service, project):
        if _ref(choice) not in known:
            project["event_disables"].append(choice)
            known.add(_ref(choice))


def _save(service, args, cid):
    draft = args.get("project")
    if isinstance(draft, dict) and draft.get("summaryOnly"):
        raise ValueError('此处收到的是编年摘要。请用 detail="full" 提取完整初稿再保存，或提取时传 persist=true。')
    expected = args.get("expected_revision")
    edit_receipts = []
    has_patch = any(key in args for key in ("patch_entry", "patch_meta", "patch_event_disable", "patch_target", "patch_probes", "delete_entry_id"))
    if has_patch:
        if draft is not None:
            raise ValueError("整部史稿和单项修改请分别保存。")
        draft, edit_receipts = _patched(service, load_project(service, cid), args)
    elif not isinstance(draft, dict):
        raise ValueError("请选择要保存的史稿或修改项。")
    elif cid and draft.get("chronicle_id") not in (None, cid):
        raise ValueError("提交的编年编号不一致。")
    if cid:
        draft = dict(draft, chronicle_id=cid)
    project = normalize_project(draft)
    # The latest generation can still be edited by the assistant; earlier
    # snapshots stay readable as they stood when the following era began.
    if not has_patch:
        try:
            old = load_project(service, project["chronicle_id"])
        except FileNotFoundError:
            old = None
        if old:
            old_norm = normalize_project(old)
            history = old_norm["generations"][:-1]
            if len(project["generations"]) < len(old_norm["generations"]) or project["generations"][:len(history)] != history:
                raise ValueError("已归档世代须保留，请把新沿革写入最新一代。")
        _add_finished_events(service, project)
    result = _envelope(service, project, persist=True, expected=expected)
    if edit_receipts:
        result["editReceipts"] = edit_receipts
    return result


def _extract(service, args, cid):
    previous = load_project(service, cid) if cid else None
    project = normalize_project(extract_generation(service, args, previous))
    _add_finished_events(service, project)
    project.setdefault("revision", previous["revision"] if previous else 0)
    available = project.pop("available_sources")
    result = _envelope(service, project, persist=require_bool(args.get("persist", False)),
                       expected=args.get("expected_revision"))
    return {**result, "available_sources": available}


def era_legacy_action(service, args):
    if not isinstance(args, dict):
        raise ValueError("编年操作需要一组参数。")
    action = args.get("action")
    cid = args.get("chronicle_id") or args.get("id")
    if action == "catalog":
        return {"chronicles": list_projects(service), **source_catalog(service), **official_catalog(service)}
    if action == "get":
        return _envelope(service, load_project(service, cid))
    if action == "extract":
        return _extract(service, args, cid)
    if action == "save":
        return _save(service, args, cid)
    if action == "delete":
        return delete_project(service, cid, args.get("expected_revision"))
    if action in ("audit-sim", "compile"):
        draft = args.get("project", args.get("draft"))
        if draft is None and "entries" in args:
            draft = {k: v for k, v in args.items() if k != "action"}
        project = draft if draft is not None else load_project(service, cid)
        if not isinstance(project, dict):
            raise ValueError("请提供编年草稿。")
        if action == "audit-sim":
            return audit_project(service, project, args.get("dialogue"))
        return compile_project(service, normalize_project(project))
    raise ValueError("没有这项编年操作。")
