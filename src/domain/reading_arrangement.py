"""Store local reading arrangements as references to an unchanged worldbook entry."""

from __future__ import annotations

import json
import re

from src.domain.dossier.dossier_store import DossierConflict, _atomic_write, _dossier_write_lock
from src.domain.dossier.dossier_workflow import view_url
from src.domain.entry_reader import _ROUTING, arrangement_fragments, event_reading_sections, is_display_text
from src.domain.knowledge_base import classify_role_tagged_entry, worldbook_entry
from src.core.safety import assert_writable_path, filesystem_path, sha256_text


_CHARACTER = re.compile(r"[\[【]角色(?:档案)?[\]】］]")
_EVENT = re.compile(r"\[(?:事件|事件链)\]|\[扩展\].*事件(?:入口)?$")
_NOTES = {"runtime", "damaged", "source"}
_ANNOTATION_KINDS = {"trigger", "branch", "signal"}
_VERSION = 1


def _identity(ref_id, title, filename, digest, source):
    if not isinstance(ref_id, str) or not re.fullmatch(r"[a-z_]+(?::file:[^:]+)?:uid:\d+", ref_id):
        return None
    if _CHARACTER.search(title):
        kind = "event" if classify_role_tagged_entry(title, source) == "event" else "character"
    elif _EVENT.search(title):
        kind = "event"
    else:
        kind = "lore"
    return {"refId": ref_id, "contentSHA256": digest, "sourceFile": filename,
            "uid": int(ref_id.rsplit(":", 1)[1]), "kind": kind, "title": title}


def _read_source(service, ref_id):
    override = service.source_dlc_path
    paths = {"primary_dlc": override} if override and ref_id.startswith("primary_dlc:uid:") else None
    _, filename, _, entry = worldbook_entry(ref_id, paths)
    title = str(entry.get("comment") or entry.get("name") or "")
    source = str(entry.get("content") or "")
    identity = _identity(ref_id, title, filename, sha256_text(source), source)
    if identity is None:
        raise ValueError("请选择当前酒馆来源中的有效世界书条目。")
    return identity, source


def _record_path_for_root(data_root, ref_id):
    return data_root / "reading-arrangements" / (sha256_text(ref_id) + ".json")


def _record_path(service, ref_id):
    return _record_path_for_root(service.dossiers.dossiers_dir.parent, ref_id)


def _load_record(path):
    try:
        with filesystem_path(path).open(encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except FileNotFoundError:
        return None
    except (UnicodeError, ValueError):
        return {}


def _copy_instruction(identity):
    subject = "事件脉络" if identity["kind"] == "event" else "本机阅读版"
    kind_hint = (
        "事件条目可分清剧情、触发、分支与信号写入，动态或损坏处用带原文行号的注释说明。"
        if identity["kind"] == "event"
        else "可按内容自然划出清晰易读的章节、目录、段落与注释（不强求固定模板或角色语料顺序），忠实保留原文片段不凭空捏造；遇到动态脚本或损坏处用带原文行号的注释说明。"
    )
    return (f"请整理{subject}。\n"
            f"条目：{json.dumps(identity['title'], ensure_ascii=False)}\n"
            f"来源：{identity['sourceFile']} · UID {identity['uid']}\n"
            f"refId：{identity['refId']}\n"
            f"contentSHA256：{identity['contentSHA256']}\n\n"
            "在命定织谱调用 md_inspect_entry，按上述 refId 一直续读到 nextOffset 为空，核对 contentSHA256。"
            "然后调用 md_reading_arrangement(action=prepare, refId, contentSHA256)，用返回的片段编号编排章节、目录和段落。"
            f"{kind_hint}"
            f"按原文实际支持的内容整理，已好读的排版可沿用。完成后调用同一工具的 apply 并回报{subject}地址。"
            "只处理本机阅读排版，不改动酒馆原件与正式稿。")


def _clean_label(value, limit):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= limit
            and len(value.splitlines()) == 1 and is_display_text(value))


def _suggested_sections(fragments):
    sections = []
    current = {"heading": "正文", "depth": 0, "parts": []}
    for fragment in fragments:
        if fragment["kind"] in _NOTES:
            continue
        if fragment["kind"] == "heading":
            if current["parts"]:
                sections.append(current)
            heading = fragment["label"]
            current = {"heading": heading if _clean_label(heading, 120) else "原文章节", "depth": 0, "parts": []}
        current["parts"].append(fragment["id"])
    if current["parts"]:
        sections.append(current)
    return sections


def _validated_sections(sections, annotations, fragments, kind):
    by_id = {item["id"]: item for item in fragments}
    required = [item["id"] for item in fragments if item["kind"] not in _NOTES]
    if not isinstance(annotations, list) or len(annotations) > len(fragments):
        raise ValueError("请填写与动态或损坏原段对应的注释。")
    checked_notes = {}
    for note in annotations:
        if not isinstance(note, dict) or set(note) - {"fragmentId", "text", "kind"}:
            raise ValueError("注释需要片段编号和说明。")
        key, hint, note_kind = note.get("fragmentId"), note.get("text"), note.get("kind")
        if (not isinstance(key, str) or key not in by_id or by_id[key]["kind"] not in _NOTES
                or key in checked_notes or not _clean_label(hint, 400)):
            raise ValueError("只可给控制、动态或损坏原段添加一条可读注释。")
        if "kind" in note and (not isinstance(note_kind, str) or note_kind not in _ANNOTATION_KINDS):
            raise ValueError("逻辑注释类型仅支持 trigger（触发条件）、branch（分支）或 signal（信号写入）。")
        checked_notes[key] = {"fragmentId": key, "text": hint.strip(), **({"kind": note_kind} if note_kind else {})}
    placed = {key for key, note in checked_notes.items() if note.get("kind")}
    selectable = set(required) | placed
    source_order = {key: index for index, key in enumerate(required)}
    if not isinstance(sections, list) or not 1 <= len(sections) <= len(selectable):
        raise ValueError("请提交引用原文片段的阅读章节。")
    checked, seen = [], []
    prior_depth = -1
    for section in sections:
        if not isinstance(section, dict) or set(section) - {"heading", "depth", "parts"}:
            raise ValueError("章节只接受目录名、层级和片段编号。")
        heading, depth, parts = section.get("heading"), section.get("depth", 0), section.get("parts")
        if not _clean_label(heading, 120) or type(depth) is not int or not 0 <= depth <= min(4, prior_depth + 1):
            raise ValueError("请填写单行目录名，层级从 0 开始且逐层递进。")
        if not isinstance(parts, list) or not parts or len(parts) > len(selectable):
            raise ValueError("每个章节至少要引用一个正文片段。")
        for part in parts:
            if isinstance(part, dict):
                if set(part) != {"fragmentId", "paragraphBreaks"}:
                    raise ValueError("片段内分段需要片段编号和段落断点。")
                ids = [part["fragmentId"]]
            else:
                ids = [part] if isinstance(part, str) else part
            if not isinstance(ids, list) or not ids or len(ids) > len(selectable) or any(
                    not isinstance(key, str) or key not in selectable for key in ids):
                raise ValueError("请使用 prepare 返回的静态片段编号，或已标注类型的事件逻辑片段编号。")
            first = by_id[ids[0]]
            if isinstance(part, dict):
                breaks = part["paragraphBreaks"]
                if (first["kind"] in {"heading", *_NOTES} or not isinstance(breaks, list) or not 1 <= len(breaks) <= 100
                        or any(type(point) is not int or not 0 < point < len(first["text"]) for point in breaks)
                        or sorted(set(breaks)) != breaks):
                    raise ValueError("段落断点须按顺序填入正文片段内有效的字符位置。")
            if len(ids) > 1 and (first["kind"] == "heading" or ids[0] in placed or any(
                    key in placed or by_id[key]["kind"] != first["kind"] or by_id[key].get("conditional") != first.get("conditional")
                    or source_order[key] != source_order[ids[0]] + index for index, key in enumerate(ids[1:], 1))):
                raise ValueError("合段只适用于相邻、同类型且条件一致的非标题原段。")
            seen.extend(ids)
        prior_depth = depth
        checked.append({"heading": heading.strip(), "depth": depth, "parts": parts})
    if len(seen) != len(set(seen)) or set(required) - set(seen):
        raise ValueError("所有静态片段都必须出现一次，请检查遗漏或重复。")
    return checked, checked_notes, by_id


def _arranged_sections(sections, by_id, notes):
    for section in sections:
        heading = section["heading"]
        pieces = []
        for index, part in enumerate(section["parts"]):
            ids = [part["fragmentId"]] if isinstance(part, dict) else [part] if isinstance(part, str) else part
            first, last = by_id[ids[0]], by_id[ids[-1]]
            if first["kind"] in _NOTES:
                note = notes[first["id"]]
                pieces.append({"kind": note["kind"], "lineStart": first["lineStart"], "lineEnd": first["lineEnd"],
                               "text": note["text"], "annotation": True})
                continue
            # If the original heading is also the section title, its span is available on the title.
            original_heading = re.sub(r"^#{1,6}\s+", "", first["text"]).rstrip(":：")
            title = index == 0 and first["kind"] == "heading" and original_heading == heading
            paragraphs = []
            if isinstance(part, dict):
                text = first["text"]
                points = [0, *part["paragraphBreaks"], len(text)]
                paragraphs = [text[start:end] for start, end in zip(points, points[1:])]
            pieces.append({"kind": "title" if title else first["kind"], "lineStart": first["lineStart"],
                           "lineEnd": last["lineEnd"], "text": "\n".join(by_id[item]["text"] for item in ids),
                           **({"paragraphs": paragraphs} if paragraphs else {}),
                           **({"label": first["label"]} if first.get("label") else {}),
                           **({"conditional": True} if first.get("conditional") else {})})
        yield {"heading": heading, "depth": section["depth"], "parts": pieces,
               "text": "\n\n".join(piece["text"] for piece in pieces)}


def _presentation(record, identity, source):
    if record is None:
        return {"state": "default"}
    if (record.get("version") != _VERSION or record.get("contentSHA256") != identity["contentSHA256"]
            or record.get("sourceFile") != identity["sourceFile"] or record.get("kind") != identity["kind"]):
        return {"state": "stale"}
    fragments = arrangement_fragments(identity["title"], source, event=identity["kind"] == "event")
    try:
        sections, notes, by_id = _validated_sections(record.get("sections"), record.get("annotations", []),
                                                      fragments, identity["kind"])
    except ValueError:
        return {"state": "stale"}
    sources = [{"kind": item["kind"], "lineStart": item["lineStart"], "lineEnd": item["lineEnd"],
                "label": item["label"], **({"annotation": notes[item["id"]]["text"]} if item["id"] in notes else {})}
               for item in fragments if item["kind"] in _NOTES]
    view = list(_arranged_sections(sections, by_id, notes))
    return {"state": "arranged", "sections": view, "sourceNotes": sources,
            "readingView": {"title": _ROUTING.sub("", identity["title"]).strip() or identity["title"],
                            "sections": view, "partial": bool(sources), "arranged": True}}


def _result(service, identity, record, source):
    route = {"view": "events"} if identity["kind"] == "event" else {"sourceMode": "reading"}
    subject = "事件脉络" if identity["kind"] == "event" else "本机阅读版"
    return {**identity, **_presentation(record, identity, source), "instruction": _copy_instruction(identity),
            "playerInstruction": (
                f"请为《{identity['title']}》整理{subject}。来源是 {identity['sourceFile']} 的 UID {identity['uid']}，"
                f"条目标识 {identity['refId']}。请逐段读完并核对原文版本 {identity['contentSHA256']}。"
                "忠实保留原文片段，按内容自然划出易读的章节、目录与段落。遇到动态内容请注明原文位置，完成后给我阅读链接。"
            ),
            "viewURL": view_url(port=service.port, sourceRef=identity["refId"], **route)}


def check_reading_arrangement_staleness(
    dossiers_dir,
    *,
    dossier_id: str = "",
    source_ref: str = "",
    current_content: str | None = None,
    source_dlc=None,
) -> list[dict]:
    """只读检查关联的已保存阅读版是否因正文变动而变为 stale（SHA-256 过期）。"""
    data_root = dossiers_dir.parent
    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(ref_key: str, ref_kind: str) -> None:
        cleaned = str(ref_key or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            candidates.append((cleaned, ref_kind))

    if source_ref:
        _add(source_ref, "source_ref")
    if dossier_id:
        _add(f"dossier:{dossier_id}", "dossier")
        _add(dossier_id, "dossier")

    has_draft_content = isinstance(current_content, str) and bool(current_content)
    draft_sha = sha256_text(current_content) if isinstance(current_content, str) else ""
    stale_items: list[dict] = []

    for ref_key, ref_kind in candidates:
        record = _load_record(_record_path_for_root(data_root, ref_key))
        if not isinstance(record, dict) or not record:
            continue
        saved_sha = str(record.get("contentSHA256") or "")
        version_mismatch = record.get("version") != _VERSION
        title = str(record.get("title") or "")

        if ref_kind == "source_ref":
            source_sha = ""
            try:
                paths = {"primary_dlc": source_dlc} if source_dlc and ref_key.startswith("primary_dlc:uid:") else None
                _, _, _, entry = worldbook_entry(ref_key, paths)
                source_sha = sha256_text(str(entry.get("content") or ""))
            except Exception:
                source_sha = ""

            if version_mismatch:
                stale_items.append({
                    "refId": ref_key,
                    "state": "stale",
                    "savedSHA256": saved_sha,
                    "currentSHA256": draft_sha if has_draft_content else source_sha,
                    "title": title,
                    "reason": "version_mismatch",
                })
            elif has_draft_content and saved_sha != draft_sha:
                stale_items.append({
                    "refId": ref_key,
                    "state": "stale",
                    "savedSHA256": saved_sha,
                    "currentSHA256": draft_sha,
                    "title": title,
                    "reason": "draft_content_changed",
                })
            elif source_sha and saved_sha != source_sha:
                stale_items.append({
                    "refId": ref_key,
                    "state": "stale",
                    "savedSHA256": saved_sha,
                    "currentSHA256": source_sha,
                    "title": title,
                    "reason": "source_content_changed",
                })
        else:
            if version_mismatch or saved_sha != draft_sha:
                stale_items.append({
                    "refId": ref_key,
                    "state": "stale",
                    "savedSHA256": saved_sha,
                    "currentSHA256": draft_sha,
                    "title": title,
                    "reason": "version_mismatch" if version_mismatch else "draft_content_changed",
                })

    return stale_items


def attach_reading_arrangement(service, entry):
    source = entry.get("content", "")
    identity = _identity(entry.get("ref_id"), entry.get("title", ""), entry.get("source_file"),
                         entry.get("contentSHA256"), source)
    if identity is None:
        return entry
    record = _load_record(_record_path(service, identity["refId"]))
    if (_CHARACTER.search(identity["title"]) or record) and sha256_text(source) != identity["contentSHA256"]:
        latest, source = _read_source(service, identity["refId"])
        if latest["contentSHA256"] != identity["contentSHA256"]:
            return entry
        identity = latest
    return {**entry, "readingArrangement": _result(service, identity, record, source)}


def reading_arrangement(service, args):
    ref_id = args.get("refId")
    if not isinstance(ref_id, str) or not ref_id:
        raise ValueError("请指定要整理的世界书条目。")
    action = args.get("action", "status")
    if action not in ("status", "prepare", "apply", "reset"):
        raise ValueError("请选择查看、准备、保存或恢复默认阅读版。")
    identity, source = _read_source(service, ref_id)
    path = _record_path(service, ref_id)
    record = _load_record(path) if action in ("status", "prepare") else None
    if action == "status":
        result = _result(service, identity, record, source)
        if identity["kind"] == "event" and result["state"] != "arranged":
            result["defaultEventSections"] = event_reading_sections(source)
        return {"readingArrangement": result, "viewURL": result["viewURL"]}
    if action == "prepare":
        supplied_sha = args.get("contentSHA256")
        if supplied_sha is not None and supplied_sha != identity["contentSHA256"]:
            raise DossierConflict("来源正文已变化，请重新打开原条目，再委托整理。")
        fragments = arrangement_fragments(identity["title"], source, event=identity["kind"] == "event")
        result = _result(service, identity, record, source)
        return {"readingArrangement": result, "viewURL": result["viewURL"], "fragments": fragments,
                "suggestedSections": _suggested_sections(fragments),
                "instructions": ("每个静态片段须忠实出现一次（不可遗漏、重复或凭空捏造）；章节顺序与层级可按内容自然组织，不强制固定模板或角色语料顺序。"
                                 "parts 可以含片段编号，或把若干相邻、同类型且条件一致的非标题片段编号放在一组以合成段落。"
                                 "要在一个片段内分段，可传 {fragmentId,paragraphBreaks:[字符位置,...]}，从 0 数 Unicode 字符，在对应字符前换段。"
                                 "runtime、damaged、source 保留原文行号，可用 annotations 给其加可读注释；若含触发条件、分支或信号写入，注释可标 kind（trigger、branch、signal）并排入对应章节。")}
    if args.get("contentSHA256") != identity["contentSHA256"]:
        raise DossierConflict("来源正文已变化，请重新打开原条目，再委托整理。")
    if action == "reset":
        with _dossier_write_lock(path.parent):
            latest, _ = _read_source(service, ref_id)
            if latest != identity:
                raise DossierConflict("来源正文已变化，请重新打开原条目。")
            filesystem_path(assert_writable_path(path)).unlink(missing_ok=True)
        result = _result(service, identity, None, source)
        return {"readingArrangement": result, "viewURL": result["viewURL"]}
    fragments = arrangement_fragments(identity["title"], source, event=identity["kind"] == "event")
    sections, notes, _ = _validated_sections(args.get("sections"), args.get("annotations", []), fragments, identity["kind"])
    record = {"version": _VERSION, **identity, "sections": sections, "annotations": list(notes.values())}
    with _dossier_write_lock(path.parent):
        latest, _ = _read_source(service, ref_id)
        if latest != identity:
            raise DossierConflict("来源正文已变化，请用当前原文重新整理。")
        _atomic_write(assert_writable_path(path), json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"))
    result = _result(service, identity, record, source)
    return {"readingArrangement": result, "viewURL": result["viewURL"]}
