"""把各代史稿投影到当前时代，工程中的历史记录始终保留。"""

from collections import Counter, defaultdict
import re

from src.domain.expansion.directives import _GENERIC_KEYWORDS, _norm_compare_key
from src.domain.expansion.worldbook_entries import _clean_tag_token

from .store import OPENING
from .targets import completed_events


ANCHOR = "L1_era_anchor"
REGION = "L2_region_faction"


def target_tag(value):
    if isinstance(value, dict):
        value = value.get("directive_tag", "")
    return _clean_tag_token(value, strip_prefixes="!！>＞<＜")


def directive_targets(project, entries=None):
    """沿用明确选定的处置，不把碰撞扫描的建议自动写成替换指令。"""
    if entries is None:
        entries = fused_entries(project)
    targets = {"replace_targets": [], "disable_targets": []}
    for row in entries:
        if not row.get("enabled", True) or row.get("override_mode", "coexist") == "coexist":
            continue
        directives = row.get("target_directives") or {}
        for field, values in targets.items():
            values.extend(target_tag(item) for item in directives.get(field, []))
    for event in project.get("event_disables", []):
        if not event.get("enabled", True):
            continue
        mode = event.get("override_mode", "disable_event")
        if mode == "coexist":
            continue
        if mode == "surgical_replace" and event.get("entry_id") and not any(
                row["entry_id"] == event["entry_id"] and row.get("enabled", True) for row in entries):
            continue
        field = "replace_targets" if mode == "surgical_replace" else "disable_targets"
        targets[field].append(target_tag(event))
    return {field: list(dict.fromkeys(filter(None, values))) for field, values in targets.items()}


def _identity_evidence(row):
    """老史稿可能只有原条目标、地名主词或标题。通用场景词不能代表实体。"""
    directives = row.get("target_directives") or {}
    origin = []
    for field in ("replace_targets", "disable_targets"):
        for target in directives.get(field, []):
            if isinstance(target, dict) and target.get("uid") is not None and target.get("source_book"):
                origin.append(f"{target['source_book']}/{target['uid']}")
            else:
                origin.append(target_tag(target))
    evidence = []
    if any(origin):
        evidence.append(("target", tuple(sorted(set(filter(None, origin))))))
    if row["layer"] == REGION:
        land = next((word for word in row.get("key", [])
                     if word and word not in _GENERIC_KEYWORDS and not word.startswith("/")), "")
        if land:
            evidence.append(("landmark", _norm_compare_key(land)))
    title = re.sub(r"^[（(【\[]?第\s*[\d一二三四五六七八九十百]+\s*代[）)】\]]?[\s·：:—-]*", "", row.get("title", ""))
    if title:
        evidence.append(("title", _norm_compare_key(title)))
    evidence.append(("entry", row.get("entry_id", "")))
    return evidence


def current_generations(project):
    """同一主角重复接力时，其当代归宿只由最后一代决定。"""
    generations = sorted(project.get("generations", []), key=lambda item: item["gen_index"])
    owners = defaultdict(set)
    for g in generations:
        if g.get("source_save_id") and g.get("source_protagonist_id"):
            owners[g["source_save_id"]].add(g["source_protagonist_id"])
    latest = {}
    for g in generations:
        sid = g.get("source_save_id")
        pid = g.get("source_protagonist_id")
        if not pid and sid and len(owners[sid]) == 1:
            pid = next(iter(owners[sid]))
        if pid:
            identity = ("protagonist", pid)
        elif sid:
            identity = ("save", sid)
        else:
            # 史传里的称号可能重名；缺少可追溯来源时保留两代。
            identity = ("generation", g["gen_index"])
        latest[identity] = g
    return sorted(latest.values(), key=lambda g: g["gen_index"])


def _latest_entries(project):
    history = {g["gen_index"] for g in project.get("generations", [])}
    superseded = history - {g["gen_index"] for g in current_generations(project)}
    rows = sorted((r for r in project.get("entries", [])
                   if not (r["layer"].startswith("L3_") and r.get("generation_index") in superseded)),
                  key=lambda row: row.get("generation_index", 0))
    evidence = [_identity_evidence(row) for row in rows]
    named = defaultdict(set)
    counts = Counter()
    for row, hints in zip(rows, evidence):
        for hint in hints:
            key = (row["layer"], hint)
            counts[(key, row.get("generation_index", 0))] += 1
            if row.get("fusion_key"):
                named[key].add(row["fusion_key"])
    # 同代多个街区可共享主词，遇到这类歧义只按更具体的标题/原条归并。
    ambiguous = {key for (key, _), count in counts.items() if count > 1}
    latest = {}
    aliases = {}
    for row, hints in zip(rows, evidence):
        layer = row["layer"]
        identity = row.get("fusion_key")
        if layer == ANCHOR:
            identity = "era_anchor"
        if not identity:
            specific = [hint for hint in hints if (layer, hint) not in ambiguous]
            for hint in specific:
                candidates = named[(layer, hint)]
                if len(candidates) == 1:
                    identity = next(iter(candidates))
                    break
                if not candidates and (layer, hint) in aliases:
                    identity = aliases[(layer, hint)]
                    break
            if not identity:
                kind, value = next(iter(specific), hints[-1])
                identity = f"{kind}:{value}"
        for hint in hints:
            if (layer, hint) not in ambiguous:
                aliases[(layer, hint)] = identity
        # 排除同主角的旧归宿后，每个有效世代代表不同的人，同名史传不可相互吞并。
        actor_generation = row.get("generation_index") if layer.startswith("L3_") else None
        latest[(layer, actor_generation, identity)] = {"constant": layer == ANCHOR, **row, "fusion_key": identity}
    return list(latest.values())


def _anchor_text(project, anchor, entries):
    opening = str(project.get("opening_time_text", "")).strip()
    prose = str(anchor.get("content") or project.get("summary") or "").strip()
    generations = sorted(project.get("generations", []), key=lambda item: item["gen_index"])
    # 提取骨架自带一个开局句。玩家修改时间后，让该句采用新值，并保留亲写的其余段落。
    opening_label = r"^(?:本局|新局)?(?:开篇|开端|开局时间)(?:为|是|：|:)\s*"
    prose = re.sub(opening_label + OPENING.pattern + r"[。.]?\s*", "", prose).strip()
    for g in generations:
        if g["gen_index"] == anchor.get("generation_index"):
            prose = prose.removeprefix(f"第{g['gen_index']}代：{g.get('headline', '')}。").strip()
            break
    parts = [f"本局开局时间为{opening}。"] if opening and opening not in prose else []
    if prose:
        parts.append(prose)
    for generation in generations:
        headline = str(generation.get("headline") or "").strip()
        if headline and headline not in prose:
            parts.append(f"第{generation['gen_index']}代 · {headline}")
    regions = list(dict.fromkeys(row["title"] for row in entries
                                 if row["layer"] == REGION and row.get("enabled", True)))
    if regions:
        parts.append("变迁地标：" + "、".join(regions))
    finished, _ = completed_events(project)
    events = sorted(finished)
    for event in project.get("event_disables", []):
        if event.get("enabled", True) and event.get("override_mode", "disable_event") == "disable_event":
            events.append(event.get("group") or target_tag(event))
    events = list(dict.fromkeys(events))
    if any(events):
        parts.append("已终结事件：" + "、".join(filter(None, events)))
    return "\n".join(parts)


def fused_entries(project):
    entries = _latest_entries(project)
    anchor = next((row for row in entries if row["layer"] == ANCHOR), None)
    if anchor is None:
        anchor = {"entry_id": "era_anchor", "fusion_key": "era_anchor", "layer": ANCHOR,
                  "generation_index": max((g["gen_index"] for g in project.get("generations", [])), default=0),
                  "title": "时代总纲", "constant": True, "order": 35}
        entries.insert(0, anchor)
    anchor["content"] = _anchor_text(project, anchor, entries)
    return entries
