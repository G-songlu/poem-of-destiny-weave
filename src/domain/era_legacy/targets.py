"""只读索引原书里的精确目标，拒绝会连带改写整组原条的指令。"""
import re
from functools import lru_cache

from src.core.readonly_assets import file_info
from src.core.safety import get_source_paths
from src.domain.asset_index import service_source_paths, worldbook_rows
from src.domain.expansion.reference_books import (
    _build_reference_index,
    _dedupe_descriptors,
    _match_directive_target,
)

ROLES = ("official_worldbook", "candlc_framework", "primary_dlc")
_CORE_ANCHORS = {
    5: ("世界初始设定", "任务列表: {}\n主角:"),
    7: ("变量更新规则", "variables_update_rules:"),
    8: ("公共函数", "公共函数索引"),
    60: ("世界规则", "<虚海规则>"),
    61: ("世界主设定", "<世界主设定>"),
    62: ("生命层级与社会阶级", "<生命层级与社会构成>"),
}
_UNSAFE_DIRECTIVE_CHARS_RE = re.compile(r"[\[\]［］\r\n]")
_NO_UNIQUE_TAG_HINT = "该原条无唯一酒馆指令名，请在挂载核对单手动停用。"


def reference_data(service):
    config = getattr(getattr(service, "dossiers", None), "protocol_config", None)
    paths = service_source_paths(service, paths=get_source_paths(config) if config else None)
    stamps = []
    for role in ROLES:
        path = paths.get(role)
        if path is None:
            if role != "official_worldbook":
                continue
            raise ValueError(f"无法核对来源 {role}，请检查原书配置。")
        info = file_info(path)
        if info is None:
            if role != "official_worldbook":
                continue
            raise ValueError(f"无法核对原书 {path.name}，请检查来源。")
        stamps.append((role, path, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size))
    return _read(tuple(stamps))


@lru_cache(maxsize=2)
def _read(stamps):
    paths = {role: path for role, path, *_ in stamps}
    books = {role: worldbook_rows(paths[role]) if role in paths else [] for role in ROLES}
    index = _build_reference_index(books)
    rows = {"factions": [], "events": []}
    anchors = {}
    for d in index["descriptors"]:
        raw, role = d["raw"], d["source_book"]
        if role == "candlc_framework":
            continue
        group = d["expansion_name"]
        if role == "official_worldbook" and d["category"] == "事件":
            for place in re.findall(r"""location\.includes\(\s*['"]([^'"\r\n]+)['"]\s*\)""", raw.get("content", "")):
                anchors.setdefault(place, set()).add(d["uid"])
        # Event-wide adapters have no named storyline. A workshop metadata
        # comment alone does not make an entry a running event either.
        if (d["category"] == "事件" and group and d["constant"]
                and re.search(r"<%(?![#%])", raw.get("content", ""))):
            bucket = "events"
        elif d["category"] in ("势力", "组织", "冒险区域") or (
                d["category"] == "扩展" and any(t in d["parsed"]["all_brackets"] for t in ("地块", "城市", "势力", "城镇"))):
            bucket = "factions"
        else:
            continue
        options = sorted(
            (
                n
                for n in d["real_directive_tags"]
                if not _UNSAFE_DIRECTIVE_CHARS_RE.search(n)
                and len(_dedupe_descriptors(index["by_real_directive"][n])) == 1
            ),
            key=lambda n: (n != group if bucket == "events" else n != d["base_title"], len(n), n),
        )
        directive_tag = next(iter(options), "")
        entry_row = {
            "source_book": role,
            "uid": d["uid"],
            "comment": d["comment"],
            "title": d["base_title"] or group,
            "group": group or d["base_title"],
            "directive_tag": directive_tag,
            "currently_disabled": d["disable"],
        }
        if not directive_tag:
            entry_row["directive_note"] = _NO_UNIQUE_TAG_HINT
        rows[bucket].append(entry_row)
    return paths, books, index, rows, anchors


def official_catalog(service):
    return {key: [dict(row) for row in rows] for key, rows in reference_data(service)[3].items()}


def _protected_official_ids(descriptors):
    official = [d for d in descriptors if d["source_book"] == "official_worldbook"]
    result = set()
    for old_uid, (title, signature) in _CORE_ANCHORS.items():
        titled = [d for d in official if d["comment"].endswith(title)]
        matches = titled or [d for d in official if signature in d["raw"].get("content", "")[:250]]
        if matches:
            result.update(str(d["uid"]) for d in matches)
        else:
            result.add(str(old_uid))
    return result


def check_targets(project, entries, ref, report):
    paths, _, index, catalog, anchors = ref
    candidates = {(r["source_book"], str(r["uid"])): (bucket, r)
                  for bucket, rows in catalog.items() for r in rows}
    affected = []
    handled = set()
    core_aliases = set()
    protected_ids = _protected_official_ids(index["descriptors"])

    def protected(desc):
        return desc["source_book"] == "candlc_framework" or (
            desc["source_book"] == "official_worldbook" and str(desc["uid"]) in protected_ids)

    for desc in index["descriptors"]:
        if protected(desc):
            core_aliases.update(desc["parsed"]["all_brackets"])
            core_aliases.update(desc["target_names"])
            core_aliases.update([desc["comment"], desc["tail_title"]])

    def resolve(tag, mode, entry=None, claimed=None):
        if isinstance(tag, dict):
            claimed = tag
            tag = claimed.get("directive_tag", "")
        tag = str(tag).strip()
        matches, match_mode = _match_directive_target(tag, index)
        claimed = claimed or {}
        role = claimed.get("source_book")
        uid = str(claimed.get("uid", ""))
        entry_id = (entry or {}).get("entry_id")
        uid_ref = re.fullmatch(r"(?:(?:official_worldbook|官方世界书)[:：/ ])?(?:uid\s*[=:：#]?\s*)?(\d+)", tag, re.I)
        if (tag in core_aliases or any(protected(d) for d in matches) or "candlc" in tag.casefold()
                or "candlc" in str(role).casefold()
                or (role in ("official_worldbook", paths["official_worldbook"].name) and uid in protected_ids)
                or uid_ref and uid_ref[1] in protected_ids):
            report("protected_target", "red", "核心原条受保护", f"禁止以「{tag}」替换或停用官方核心或 canDLC 原条。", entry_id)
            return
        real_matches = _dedupe_descriptors(index["by_real_directive"].get(tag, []))
        if (
            not tag
            or _UNSAFE_DIRECTIVE_CHARS_RE.search(tag)
            or len(real_matches) != 1
            or tag not in real_matches[0]["real_directive_tags"]
        ):
            if matches and all(tag not in m["real_directive_tags"] for m in matches):
                report(
                    "synthetic_target",
                    "red",
                    "指令名非原条真实标签",
                    f"「{tag}」不是原件真实存在的酒馆标签，无法用于自动替换或停用；请改选原书真实唯一标签，或按挂载核对单手动停用。",
                    entry_id,
                )
            else:
                report(
                    "ambiguous_target",
                    "red",
                    "目标未精确对应单条",
                    f"「{tag}」命中 {len(real_matches)} 条原件真实标签；请从原书候选中选取唯一目标，或按挂载核对单手动停用。",
                    entry_id,
                )
            return
        d = real_matches[0]
        identity = d["source_book"], str(d["uid"])
        expected = "events" if mode == "disable_event" else "factions"
        bucket, row = candidates.get(identity, ("", {}))
        is_event_replacement = bucket == "events" and mode == "surgical_replace" and entry is not None
        if (bucket != expected and not is_event_replacement or role and role not in (identity[0], paths[identity[0]].name)
                or uid and uid != identity[1] or claimed.get("comment") and claimed["comment"] != d["comment"]):
            report("wrong_target", "red", "处置与原条不符", f"「{tag}」的来源、UID、标题或处置策略与原书不符。", entry_id)
            return
        if mode == "disable_event":
            handled.add(identity)
        if any(other["source_book"] == identity[0] and str(other["uid"]) == identity[1]
               and other["mode"] != "coexist" and other["mode"] != mode for other in affected):
            report("target_strategy", "red", "同一原条的处置相冲", f"「{tag}」同时被列入替换和停用，请保留一项。", entry_id)
        disposition = dict(row, directive_tag=tag, mode=mode, entry_id=entry_id)
        if disposition not in affected:
            affected.append(disposition)
        if mode == "surgical_replace":
            for anchor, dependents in anchors.items():
                if anchor in d["comment"] and anchor not in (entry or {}).get("content", ""):
                    ids = "、".join(str(v) for v in sorted(dependents))
                    report("place_anchor", "yellow", "保留事件依赖的地名", f"替换正文未提及「{anchor}」，官方事件 uid={ids} 仍按此地名触发。", entry_id)

    for entry in entries:
        if not entry.get("enabled", True):
            continue
        mode = entry.get("override_mode", "coexist")
        directives = entry.get("target_directives") or {}
        entry_id = entry.get("entry_id")
        if mode == "coexist":
            if entry.get("layer") == "L2_region_faction":
                names = set(entry.get("key", [])) | {entry.get("title", "")}
                for row in catalog["factions"]:
                    if row["directive_tag"] and row["title"] in names:
                        affected.append(dict(row, mode=mode, entry_id=entry_id))
            continue
        field = "replace_targets" if mode == "surgical_replace" else "disable_targets"
        targets = directives.get(field, [])
        other = directives.get("disable_targets" if field == "replace_targets" else "replace_targets", [])
        if (mode not in ("surgical_replace", "disable_event") or not isinstance(targets, list)
                or not targets or other or mode == "surgical_replace" and (
                    len(set(map(str, targets))) > 2)):
            report("target_strategy", "red", "处置策略需要核对", "地域变迁每条最多替换两个原条，事件停用需选择对应的常驻大事件。", entry_id)
        for tag in targets if isinstance(targets, list) else []:
            resolve(tag, mode, entry)
    for choice in project.get("event_disables", []):
        if choice.get("enabled", True):
            if any(choice.get(field) in (None, "") for field in ("source_book", "uid", "comment", "directive_tag")):
                report("wrong_target", "red", "停用清单缺少原书信息", "请从本机事件候选选择来源、UID、标题及指令。")
            mode = choice.get("override_mode", "disable_event")
            if mode == "coexist":
                continue
            if mode == "surgical_replace":
                bound = next((e for e in entries if e.get("entry_id") == choice.get("entry_id")
                              and e["layer"].startswith("L2_") and e.get("content", "").strip()), None)
                if bound:
                    if bound.get("enabled", True):
                        resolve(choice["directive_tag"], mode, bound, choice)
                elif not any(r["mode"] == mode and r["source_book"] == choice.get("source_book")
                             and str(r["uid"]) == str(choice.get("uid")) and r["directive_tag"] == choice.get("directive_tag")
                             and r["comment"] == choice.get("comment") for r in affected):
                    report("target_strategy", "red", "缺少事件替换正文", "请先选中承接同一常驻事件的后世替换条目。")
                continue
            if mode != "disable_event":
                report("target_strategy", "red", "事件处置不明", "请从三种处置中选择。")
            resolve(choice.get("directive_tag", ""), "disable_event", claimed=choice)

    # Explicitly tracked originals remain visible after returning to coexistence,
    # even when their title does not appear verbatim among the chronicle keywords.
    identities = {(row["source_book"], str(row["uid"])) for row in affected}
    for chosen in project.get("tracked_targets", []):
        identity = chosen["source_book"], str(chosen["uid"])
        if identity not in identities and identity in candidates:
            affected.append(dict(candidates[identity][1], mode="coexist", entry_id=None))
            identities.add(identity)
    overrides = {(r["source_book"], str(r["uid"])) for r in affected if r["mode"] != "coexist"}
    affected = [r for r in affected if r["mode"] != "coexist" or (r["source_book"], str(r["uid"])) not in overrides]

    pending = []
    for row in _completed_rows(catalog, project):
        if row["currently_disabled"] or (row["source_book"], str(row["uid"])) in handled:
            continue
        pending.append(dict(row))
        source = "官方世界书" if row["source_book"] == "official_worldbook" else "现装 DLC"
        hint = "（该原条无唯一酒馆指令名，请在挂载核对单手动停用）。" if not row["directive_tag"] else "，请列入停用清单。"
        report("event_not_disabled", "yellow", "已终结事件仍在运行",
               f"{source} · uid={row['uid']} · {row['comment']} 仍为常驻原条{hint}")
    return affected, pending


def completed_events(project):
    completed = set()
    identities = set()
    for gen in project.get("generations", []):
        for item in gen.get("completed_events", []):
            completed.add(str(item))
        for item in gen.get("unresolved_events_resolutions", []):
            if isinstance(item, dict):
                status = str(item.get("status", "")).lower()
                resolution = str(item.get("resolution", ""))
                if resolution in {"已结束", "已终结", "已平定", "已完成"} or status in {"completed", "resolved", "ended", "closed", "finished", "终结", "已终结", "已结束", "已平定", "已完成", "已解决"}:
                    completed.add(str(item.get("title") or item.get("name") or item.get("comment") or ""))
                    if item.get("uid") is not None and item.get("source_book"):
                        identities.add((item["source_book"], str(item["uid"])))
    completed.discard("")
    return completed, identities


def _completed_rows(catalog, project):
    completed, identities = completed_events(project)
    return [row for row in catalog["events"]
            if (row["source_book"], str(row["uid"])) in identities or completed.intersection({row["title"], row["group"], row["comment"], row["directive_tag"]} - {""})]


def completed_event_choices(service, project):
    return [dict(row, enabled=True) for row in _completed_rows(reference_data(service)[3], project)
            if row["directive_tag"] and not row["currently_disabled"]]
