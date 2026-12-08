"""编年工程的只读发现、数据校验及跨进程修订锁。"""

import json
import re
from calendar import monthrange
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from src.core.safety import assert_writable_path
from src.domain.dossier.dossier_store import DossierConflict, _atomic_write, _dossier_write_lock
from .probes import validate_probes


CHRONICLE_ID = re.compile(r"era_[a-zA-Z0-9_-]{6,32}")
OPENING = re.compile(r"([^\s0-9-]+纪元)([0-9]+)年-([0-9]{1,2})月-([0-9]{1,2})日-星期[一二三四五六日天]-([0-9]{2}):([0-9]{2})")
LAYERS = {
    "L1_era_anchor", "L2_region_faction", "L2_rumor_relic", "L2_legacy_retainers",
    "L3_protagonist_posthumous", "L3_protagonist_legend", "L3_servant_hook", "L3_servant_panel",
}
MODES = {"coexist", "surgical_replace", "disable_event"}
FATES = {"discuss", "posthumous", "legend", "servant"}


def parse_opening_time(value):
    match = OPENING.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError("请按官方历法填写开局时间，例如「复兴纪元538年-05月-08日-星期一-10:22」。")
    era, *digits = match.groups()
    year, month, day, hour, minute = map(int, digits)
    if (not 1 <= year <= 2**53 - 1 or not 1 <= month <= 12
            or not 1 <= day <= monthrange(year, month)[1] or hour > 23 or minute > 59
            or (year, month, day, hour, minute) > (275760, 9, 13, 0, 0)):
        raise ValueError("开局时间超出官方历法允许的日期或时分。")
    return era, year


def new_id():
    return "era_" + uuid4().hex[:12]


def _folder(service):
    return Path(service.dossiers.dossiers_dir).parent / "era-legacy"


def _path(service, chronicle_id):
    if not isinstance(chronicle_id, str) or not CHRONICLE_ID.fullmatch(chronicle_id):
        raise ValueError("编年工程编号无效。")
    base = _folder(service)
    path = base / (chronicle_id + ".json")
    if base.is_symlink() or path.is_symlink() or base.resolve() != base.parent.resolve() / base.name:
        raise ValueError("编年目录和档案须为本地普通文件。")
    return path


def load_project(service, chronicle_id):
    path = _path(service, chronicle_id)
    if not path.is_file():
        raise FileNotFoundError("找不到这部编年。")
    data = json.loads(path.read_text("utf-8"))
    if data.get("chronicle_id") != chronicle_id:
        raise ValueError("编年文件中的编号与文件名不符。")
    for generation in data.get("generations", []):
        _remove_retired_sources(generation)
    return data


def list_projects(service):
    fields = ("chronicle_id", "title", "era_name", "current_year", "opening_time_text", "revision", "updated_at")
    rows = []
    for path in _folder(service).glob("era_*.json"):
        if CHRONICLE_ID.fullmatch(path.stem):
            try:
                data = load_project(service, path.stem)
            except FileNotFoundError:  # A second window deleted it during listing.
                continue
            rows.append({**{key: data.get(key) for key in fields}, "generation_count": len(data["generations"])})
    return sorted(rows, key=lambda row: (row["updated_at"], row["chronicle_id"]), reverse=True)


def rows_of(data, field):
    rows = data.get(field)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"编年字段 {field} 应是一组记录。")
    return rows


def require_bool(value):
    if type(value) is not bool:
        raise ValueError("开关应为 true 或 false。")
    return value


def _safe_count(value) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return max(0, int(value))
    try:
        return max(0, int(str(value).strip()))
    except (TypeError, ValueError):
        return 0


def _remove_retired_sources(generation):
    for field, key in (("narrative_sources", "kind"), ("narrative_chronicle", "source")):
        rows = generation.get(field)
        if isinstance(rows, list):
            generation[field] = [row for row in rows if not isinstance(row, dict) or row.get(key) != "chat_summary"]


def normalize_narrative_fields(generation: dict) -> dict:
    """规范化世代中的多源叙事与因果字段，保证新旧编年工程及 extract/save 幂等一致。"""
    for field in ("narrative_sources", "narrative_chronicle", "open_threads"):
        raw = generation.setdefault(field, [])
        if not isinstance(raw, list):
            raise ValueError(f"世代字段 {field} 须为列表。")
        if any(not isinstance(item, dict) for item in raw):
            raise ValueError(f"世代字段 {field} 的每项须为记录。")

    _remove_retired_sources(generation)
    generation["narrative_sources"] = [
        {
            "kind": str(row.get("kind") or "").strip(),
            "label": str(row.get("label") or "").strip(),
            "count": _safe_count(row.get("count", 0)),
            "detail": str(row.get("detail") or "").strip(),
        }
        for row in generation["narrative_sources"]
    ]
    chronicle_rows = []
    for row in generation["narrative_chronicle"]:
        item = {
            "source": str(row.get("source") or "").strip(),
            "code": str(row.get("code") or "").strip(),
            "title": str(row.get("title") or "").strip(),
            "time_span": str(row.get("time_span") or "").strip(),
            "location": str(row.get("location") or "").strip(),
            "summary": str(row.get("summary") or "").strip(),
            "participants": str(row.get("participants") or "").strip(),
        }
        if type(row.get("floor_start")) is int:
            item["floor_start"] = row["floor_start"]
        if type(row.get("floor_end")) is int:
            item["floor_end"] = row["floor_end"]
        chronicle_rows.append(item)
    generation["narrative_chronicle"] = chronicle_rows
    generation["open_threads"] = [
        {
            "kind": str(row.get("kind") or "").strip(),
            "id": str(row.get("id") or "").strip(),
            "title": str(row.get("title") or "").strip(),
            "parties": str(row.get("parties") or "").strip(),
            "importance": str(row.get("importance") or "").strip(),
            "status": str(row.get("status") or "").strip(),
            "detail": str(row.get("detail") or "").strip(),
            "source": str(row.get("source") or "").strip(),
        }
        for row in generation["open_threads"]
    ]
    return generation


def normalize_project(raw):
    if not isinstance(raw, dict):
        raise ValueError("请提供完整的编年工程。")
    project = deepcopy(raw)
    if not project.get("chronicle_id"):
        project["chronicle_id"] = new_id()
    title = project.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("请填写编年名。")
    project["title"] = title.strip()
    project["era_name"], project["current_year"] = parse_opening_time(project.get("opening_time_text"))
    require_bool(project.setdefault("include_control_entry", True))
    project.setdefault("event_disables", [])
    validate_probes(project.setdefault("probe_cases", []))
    project.setdefault("tracked_targets", [])
    references = set()
    for row in rows_of(project, "tracked_targets"):
        ref = (row.get("source_book"), str(row.get("uid", "")))
        if ref[0] not in {"official_worldbook", "primary_dlc"} or not ref[1].isdigit() or ref in references:
            raise ValueError("关注的原条须有独立的来源与 UID。")
        references.add(ref)
    project.setdefault("summary", "")
    generations = rows_of(project, "generations")
    if not generations:
        raise ValueError("编年至少要有一代。")
    for idx, generation in enumerate(generations, 1):
        if type(generation.get("gen_index")) is not int or generation["gen_index"] != idx:
            raise ValueError("世代须从第一代起依次排列。")
        if generation.get("fate_mode") in (None, ""):
            generation["fate_mode"] = "discuss"
        if generation["fate_mode"] not in FATES:
            raise ValueError("前代主角归宿无效。")
        for field in ("completed_events", "unresolved_events_resolutions", "assets_snapshot", "companion_lifespan_hints"):
            if not isinstance(generation.setdefault(field, []), list):
                raise ValueError(f"世代字段 {field} 须为列表。")
        normalize_narrative_fields(generation)
    latest = generations[-1]
    old_opening = latest.get("opening_time_text")
    latest.update({key: project[key] for key in ("era_name", "current_year", "opening_time_text")})

    entry_ids = set()
    for entry in rows_of(project, "entries"):
        entry.pop("tokens", None)
        eid = entry.get("entry_id")
        if not isinstance(eid, str) or not eid.strip() or eid in entry_ids:
            raise ValueError("每条史稿都需要独立的条目编号。")
        entry_ids.add(eid)
        if entry.get("layer") not in LAYERS or entry.get("override_mode", "coexist") not in MODES:
            raise ValueError("条目分层或处置策略无效。")
        gen = entry.get("generation_index")
        if type(gen) is not int or not 1 <= gen <= len(generations):
            raise ValueError("条目所属世代无效。")
        if not isinstance(entry.get("title"), str) or not entry["title"].strip() or not isinstance(entry.get("content"), str):
            raise ValueError("条目标题和正文须为文字。")
        if "fusion_key" in entry and (not isinstance(entry["fusion_key"], str) or not entry["fusion_key"].strip()):
            raise ValueError("同一地标或人物的接续标识须为非空文字。")
        for field, default in (("position", 0), ("depth", 4)):
            if type(entry.setdefault(field, default)) is not int:
                raise ValueError("注入位置与深度须为整数。")
        if entry["layer"] == "L1_era_anchor" and gen == len(generations) and old_opening and old_opening != project["opening_time_text"]:
            for prefix in ("本局开篇为", "本局开局时间为", "新局开端为"):
                phrase = prefix + old_opening
                if entry["content"].startswith(phrase):
                    entry["content"] = prefix + project["opening_time_text"] + entry["content"][len(phrase):]
                    break
        for field, default in (("enabled", True), ("constant", entry["layer"] == "L1_era_anchor"),
                               ("selective", False), ("prevent_recursion", True), ("exclude_recursion", True)):
            require_bool(entry.setdefault(field, default))
        for field in ("key", "keysecondary"):
            keys = entry.setdefault(field, [])
            if not isinstance(keys, list) or any(not isinstance(word, str) or not word.strip() for word in keys):
                raise ValueError("关键词须为非空词语列表。")
            entry[field] = list(dict.fromkeys(word.strip() for word in keys))
        if type(entry.setdefault("order", 35 if entry["layer"] == "L1_era_anchor" else 100)) is not int:
            raise ValueError("条目顺序须为整数。")
        directives = entry.setdefault("target_directives", {})
        if not isinstance(directives, dict):
            raise ValueError("处置目标须按替换和停用分组。")
        for field in ("replace_targets", "disable_targets"):
            targets = directives.setdefault(field, [])
            if not isinstance(targets, list) or any(not isinstance(t, (str, dict)) for t in targets):
                raise ValueError("替换与停用目标须为列表。")
    for generation in generations:
        if "entry_snapshots" not in generation:
            generation["entry_snapshots"] = [deepcopy(row) for row in project["entries"]
                                              if row["generation_index"] == generation["gen_index"]]
    seen = set()
    for row in rows_of(project, "event_disables"):
        require_bool(row.setdefault("enabled", True))
        ref = (row.get("source_book"), str(row.get("uid", "")))
        if not isinstance(ref[0], str) or not all(ref) or ref in seen:
            raise ValueError("常驻事件需要唯一的来源书与 UID。")
        seen.add(ref)
        if row.get("override_mode", "disable_event") not in MODES:
            raise ValueError("常驻事件处置策略无效。")
    return project


def _revision(current, expected):
    actual = current["revision"] if current else 0
    if expected is None and not current:
        return
    if type(expected) is not int or expected != actual:
        raise DossierConflict("这部编年已经更新，请重新打开后再保存。")


def commit(service, project, expected_revision):
    path = assert_writable_path(_path(service, project["chronicle_id"]))
    with _dossier_write_lock(path.parent):
        current = load_project(service, path.stem) if path.exists() else None
        _revision(current, expected_revision)
        result = dict(project, revision=(current["revision"] if current else 0) + 1,
                      updated_at=datetime.now(timezone.utc).isoformat())
        _atomic_write(path, json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"))
        return result


def delete_project(service, chronicle_id, expected_revision):
    path = assert_writable_path(_path(service, chronicle_id))
    with _dossier_write_lock(path.parent):
        _revision(load_project(service, chronicle_id), expected_revision)
        path.unlink()
    return {"deleted": True, "chronicle_id": chronicle_id}
