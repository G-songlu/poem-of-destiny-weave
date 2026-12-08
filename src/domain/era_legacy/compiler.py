"""编译面向最新时代的一份独立酒馆世界书；本模块不写入酒馆或工程档案。"""

from src.domain.expansion.directives import generate_enable_replace_entry
from src.domain.expansion.packager import _strip_workshop_metadata_from_entry
from src.domain.expansion.worldbook_entries import (
    ExpansionCompileError, _build_worldbook_entry, _clean_tag_token, _deterministic_uid,
    verify_expansion_entries_ejs,
)
from src.domain.protagonist.custom_start import _safe_filename_stem

from .fusion import ANCHOR, directive_targets, fused_entries


def _book_name(project):
    # 名称嵌在方括号里，起首的指令符也不能交给酒馆解释。
    return _clean_tag_token(project.get("title"), strip_prefixes="!！>＞<＜") or "后世编年"


def build_worldbook(project, *, entry_ids=None):
    """产出尚待审阅的标准 World Info，也作为排雷、触发试测的唯一输入。"""
    rows = fused_entries(project)
    name = _book_name(project)
    project_key = project.get("chronicle_id") or name
    used = set()
    entries = []
    targets = directive_targets(project, rows)
    if project.get("include_control_entry", True) and any(targets.values()):
        entries.append(generate_enable_replace_entry(
            name, **targets, uid=_deterministic_uid(f"{project_key}:control", used), validate_ejs=False,
        ))
    for row in rows:
        anchor = row["layer"] == ANCHOR
        title = str(row["title"]).translate(str.maketrans("[]［］", "【】【】")).strip()
        if title.startswith("启用替换"):
            title = "编年 · " + title
        uid = _deterministic_uid(f"{project_key}:{row['layer']}:{row['fusion_key']}", used)
        entry = _build_worldbook_entry(
            uid=uid, comment=f"[DLC][扩展][{name}]{title}", content=row.get("content", ""),
            order=row.get("order", 35 if anchor else 100), position=row.get("position", 0),
            depth=row.get("depth", 4), disable=not row.get("enabled", True),
            constant=row.get("constant", anchor), selective=row.get("selective", not anchor),
            key=row.get("key", []), keysecondary=row.get("keysecondary", []),
            prevent_recursion=row.get("prevent_recursion", True),
            exclude_recursion=row.get("exclude_recursion", True),
        )
        clean_entry, _ = _strip_workshop_metadata_from_entry(entry)
        entries.append(clean_entry)
        if entry_ids is not None:
            entry_ids[uid] = row["entry_id"]
    entries.sort(key=lambda entry: (entry["order"], entry["uid"]))
    for index, entry in enumerate(entries):
        entry["displayIndex"] = index
    return {"entries": {str(entry["uid"]): entry for entry in entries}}


_SOURCE_LABEL = {"official_worldbook": "官方世界书", "primary_dlc": "现装 DLC", "candlc_framework": "canDLC"}


def _mount_checklist(project, book, audit, filename, omitted_directives=None):
    title = project.get("title") or "后世编年"
    lines = [f"# {title} · 二周目挂载核对单", ""]
    omitted_tags = list((omitted_directives or {}).get("tags") or [])
    if omitted_tags:
        lines.extend([
            f"> **警告：当前已关闭自动控制条（`启用替换`），本次导出的世界书未包含 {len(omitted_tags)} 项已声明的停用/替换指令（{'、'.join(omitted_tags)}）。导入酒馆后请务必按下方清单逐条手动关闭对应旧条！**",
            "",
        ])
    lines.extend([
        f"1. 在酒馆导入 `{filename}`，把它挂为新局的附加世界书，同时启用官方世界书与 canDLC。",
        f"2. 将新局的世界时间设为 `{project['opening_time_text']}`。",
    ])
    selected = [target for target in audit["affected_targets"]
                if target.get("mode") in ("disable_event", "surgical_replace")]
    missed = audit.get("pending_event_disables", [])
    control = next((e for e in book["entries"].values() if e["comment"].endswith("]启用替换")), None)
    if control:
        lines.append(f"3. 保持控制条「{control['comment']}」（UID {control['uid']}）启用，逐条核对下面的旧条。")
    elif selected or missed:
        lines.append("3. 逐条核对下面的旧条，在本局挂载设置中完成停用。")
    lines.extend(["", "## 酒馆需手动核对的旧条与常驻大事件", ""])
    seen = set()
    for target in selected:
        source, uid = target.get("source_book"), target.get("uid")
        identity = (source, uid, target.get("directive_tag")) if uid is None else (source, uid)
        if identity in seen:
            continue
        seen.add(identity)
        book_label = _SOURCE_LABEL.get(source, source) or "来源待定位"
        name = target.get("comment") or target.get("directive_tag") or "待核对原条"
        if uid is None:
            lines.append(f"- [ ] {book_label} · {name}。请先核实对应的原条 UID。")
            continue
        action = "停用已终结事件" if target["mode"] == "disable_event" else "关闭由编年接管的旧条"
        lines.append(f"- [ ] {book_label} · UID {uid} · {name}。{action}。")
    if missed:
        lines.extend(["", "已结案但仍需手动停用的常驻事件", ""])
        for target in missed:
            label = _SOURCE_LABEL.get(target["source_book"], target["source_book"])
            lines.append(f"- [ ] {label} · UID {target['uid']} · {target['comment']}。请在本局手动停用。")
    if not selected and not missed:
        lines.append("本次没有需要手动关闭的旧条。")
    return "\n".join(lines)


def compile_project(service, project):
    from .audit import audit_project

    rows = fused_entries(project)
    targets = directive_targets(project, rows)
    if project.get("include_control_entry", True) is False and any(targets.values()):
        omitted_directives = {
            "replace_targets": list(targets["replace_targets"]),
            "disable_targets": list(targets["disable_targets"]),
            "tags": [f"[>{t}]" for t in targets["replace_targets"]]
                    + [f"[!{t}]" for t in targets["disable_targets"]],
        }
    else:
        omitted_directives = {"replace_targets": [], "disable_targets": [], "tags": []}

    book = build_worldbook(project)
    audit = audit_project(service, project)
    if audit["blocked"]:
        errors = [f.get("message") for f in audit["findings"]
                  if f.get("severity") in ("critical", "error", "red") or f.get("level") == "red"]
        raise ExpansionCompileError("编年导出受阻。" + "；".join(filter(None, errors)))
    entries = list(book["entries"].values())
    validation = verify_expansion_entries_ejs(entries)
    if set(validation["results_by_uid"]) != {entry["uid"] for entry in entries}:
        raise ExpansionCompileError("世界书中有条目未完成 EJS 检查，请重新导出。")
    if not validation["ok"]:
        detail = "；".join(f"UID {error['uid']} {error['comment']}：{error['detail']}"
                          for error in validation["errors"])
        raise ExpansionCompileError(f"世界书 EJS 检查失败。{detail}")
    filename = f"后世编年-{_safe_filename_stem(_book_name(project), '后世编年')}.json"
    return {
        "ok": True, "worldbook": book, "filename": filename, "token_summary": audit["token_summary"],
        "audit": audit, "omitted_directives": omitted_directives,
        "mount_checklist_markdown": _mount_checklist(project, book, audit, filename, omitted_directives=omitted_directives),
        "ejs_validation": {field: result for field, result in validation.items() if field != "results_by_uid"},
    }
