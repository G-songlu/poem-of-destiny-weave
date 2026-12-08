"""编年工程内存草稿：按存档实据提取遗产，并为每一代保留独立史稿。"""

import calendar
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import re

from src.core.scanner import parse_life_tier
from src.domain.protagonist.legacy_archive import _plain_legacy_text
from .fates import fate_entries
from .sources import read_narrative_context, read_source, source_catalog
from .store import OPENING, new_id, normalize_narrative_fields, parse_opening_time
from .targets import reference_data


_FATES = {"discuss": "", "posthumous": "后日谈", "legend": "在世传奇", "servant": "英灵从者"}
_LIFESPAN = {2: 15, 3: 30, 4: 80, 5: 200, 6: 500}
_FINISHED = {"已完成", "结束", "已结束", "完成", "已终结"}
_DONE_VAR_RE = re.compile(r"(?:done|ended|completed|finished|cleared|final|end)", re.I)
_SIGNAL_DONE_EN_RE = re.compile(
    r"^(?P<head>.+?)[_\-./:](?:done|ended|completed|finished|cleared|final|end|resolved|closed|succeeded)(?:[0-9x]+)?$",
    re.I,
)
_SIGNAL_DONE_ZH_RE = re.compile(
    r"^(?P<head>.+?)(?:[_\-./:])?(?:已?结束|已?完结|已?完成|已?通关|已?终结|已?解决|成功|落幕)$"
)
_CONST_STR_RE = re.compile(r"""(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(['"`])([^'"`\r\n]{1,120})\2""")
_CONST_CONCAT_RE = re.compile(
    r"""(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\+\s*(['"])([^'"\r\n]{1,80})\3"""
)
_STAGE_ID_RE = re.compile(
    r"""(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*(?:final|done|end|complete)\w*)\s*=\s*\{[^}\r\n]{0,160}?\bid\s*:\s*['"]([^'"\r\n]{2,40})['"]""",
    re.I,
)
_DONE_INCLUDES_RE = re.compile(
    r"""(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*[^\r\n;]{0,60}?\.includes\(\s*['"]([^'"\r\n]{2,100})['"]\s*\)"""
)
_PATCH_SIGNAL_VAL_RE = re.compile(
    r"""['"]path['"]\s*:\s*['"]/事件/信号(?:/-)?['"][^\r\n}]{0,120}?['"]value['"]\s*:\s*['"]([^'"\r\n]{2,100})['"]"""
)
_PATCH_SIGNAL_VAR_RE = re.compile(
    r"""['"]path['"]\s*:\s*['"]/事件/信号(?:/-)?['"][^\r\n}]{0,120}?['"]value['"]\s*:\s*['"]<%[=\-]\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*%>['"]"""
)


def _expand_template_expr(expr: str, consts: dict[str, str]) -> str:
    def _sub(match):
        name = match.group(1)
        return consts.get(name, match.group(0))

    value = expr
    for _ in range(3):
        updated = re.sub(r"\$\{\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\}", _sub, value)
        if updated == value:
            break
        value = updated
    return value


def _book_signal_index(service) -> dict:
    """只读扫描官方世界书与现装 DLC 事件条目，静态提取 `事件.信号` 到规范事件名的映射。"""
    exact_done: dict[str, str] = {}
    prefix_done_rules: list[tuple[str, str, str]] = []
    prefix_to_event: dict[str, str] = {}
    if service is None:
        return {"exact_done": exact_done, "prefix_done_rules": prefix_done_rules, "prefix_to_event": prefix_to_event}
    try:
        ref = reference_data(service)
    except (ValueError, OSError, KeyError):
        return {"exact_done": exact_done, "prefix_done_rules": prefix_done_rules, "prefix_to_event": prefix_to_event}

    index = ref[2]
    for desc in index["descriptors"]:
        if desc["source_book"] not in ("official_worldbook", "primary_dlc"):
            continue
        content = str((desc.get("raw") or {}).get("content") or "")
        if "事件.信号" not in content and "/事件/信号" not in content:
            continue
        if desc["category"] == "事件" and desc["expansion_name"]:
            event_label = desc["expansion_name"]
        else:
            event_label = desc["base_title"] or desc["expansion_name"] or desc["comment"]
        if not event_label:
            continue

        consts: dict[str, str] = {}
        template_vars: dict[str, str] = {}
        for var_name, quote, raw_val in _CONST_STR_RE.findall(content):
            if quote == "`" and "${" in raw_val:
                template_vars[var_name] = raw_val
            else:
                consts[var_name] = raw_val
        for var_name, left_var, _quote, suffix in _CONST_CONCAT_RE.findall(content):
            if left_var in consts:
                consts[var_name] = consts[left_var] + suffix
        for _ in range(2):
            for var_name, raw_tpl in list(template_vars.items()):
                expanded = _expand_template_expr(raw_tpl, consts)
                if "${" not in expanded:
                    consts[var_name] = expanded

        # 收集前缀映射（如 SIGNAL_PREFIX = '密室' / signalPrefix = '斯芬克斯支线_'）
        dynamic_prefixes: list[str] = []
        for var_name, val in consts.items():
            if "prefix" in var_name.lower() and len(val.strip("_")) >= 2:
                prefix_to_event.setdefault(val.strip("_"), event_label)
        for var_name, raw_tpl in template_vars.items():
            if "prefix" in var_name.lower():
                head = raw_tpl.split("${", 1)[0]
                if len(head.strip("_")) >= 2:
                    dynamic_prefixes.append(head)
                    prefix_to_event.setdefault(head.strip("_"), event_label)

        # 模式 A：变量名本身带完结语义且静态展开为具体信号串
        for var_name, val in consts.items():
            if _DONE_VAR_RE.search(var_name) and ("_" in val or any(c >= "\u4e00" for c in val)):
                exact_done.setdefault(val, event_label)

        # 模式 B：动态分支前缀 + 终局阶段 id（如 branchPrefix = `神选支线_${god.key}_` + finalStage = { id: "finalxxx" }）
        for _, stage_id in _STAGE_ID_RE.findall(content):
            for head in dynamic_prefixes:
                rule = (head, stage_id, event_label)
                if rule not in prefix_done_rules:
                    prefix_done_rules.append(rule)

        # 模式 C：条目的自身完结判定变量或自身写入的完结信号字面量
        for var_name, sig_lit in _DONE_INCLUDES_RE.findall(content):
            if _DONE_VAR_RE.search(var_name) and not sig_lit.startswith("_"):
                exact_done.setdefault(sig_lit, event_label)

        written_signals: list[str] = []
        for lit in _PATCH_SIGNAL_VAL_RE.findall(content):
            if "${" not in lit and "<%" not in lit:
                written_signals.append(lit)
        for var_name in _PATCH_SIGNAL_VAR_RE.findall(content):
            if var_name in consts:
                written_signals.append(consts[var_name])
        unique_written = list(dict.fromkeys(written_signals))
        for sig_val in unique_written:
            if _SIGNAL_DONE_EN_RE.match(sig_val) or _SIGNAL_DONE_ZH_RE.match(sig_val):
                exact_done.setdefault(sig_val, event_label)
        # 一次性单信号事件条目（仅写入单一门控信号且标题明确为事件，如学生证发放事件 / 入学分院事件）
        if len(unique_written) == 1 and ("事件" in event_label or desc["category"] == "事件"):
            only_sig = unique_written[0]
            if not re.search(r"(?:^|[_\-./:])(?:started|active|init|in_event|triggered)$", only_sig, re.I):
                exact_done.setdefault(only_sig, event_label)

    return {
        "exact_done": exact_done,
        "prefix_done_rules": prefix_done_rules,
        "prefix_to_event": prefix_to_event,
    }


def _completed_from_signals(signals, signal_index=None) -> list[str]:
    if not isinstance(signals, list):
        return []
    sig_idx = signal_index or {}
    exact_done = sig_idx.get("exact_done") or {}
    prefix_done_rules = sig_idx.get("prefix_done_rules") or []
    prefix_to_event = sig_idx.get("prefix_to_event") or {}
    found: list[str] = []

    def _map_head(head: str) -> str:
        cleaned = head.strip(" _-./:")
        if not cleaned:
            return ""
        if cleaned in prefix_to_event:
            return prefix_to_event[cleaned]
        for pref, label in prefix_to_event.items():
            if cleaned.startswith(pref + "_") or cleaned.startswith(pref + "-"):
                return label
        return cleaned

    for raw in signals:
        if not isinstance(raw, str):
            continue
        sig = raw.strip()
        if not sig or sig.upper() == "SEED_INIT":
            continue
        if sig in exact_done:
            found.append(exact_done[sig])
            continue
        matched_rule = False
        for head_prefix, final_id, label in prefix_done_rules:
            if sig.startswith(head_prefix) and (sig.endswith("_" + final_id) or sig.endswith(final_id)):
                found.append(label)
                matched_rule = True
                break
        if matched_rule:
            continue
        m_en = _SIGNAL_DONE_EN_RE.match(sig)
        if m_en:
            name = _map_head(m_en.group("head"))
            if name:
                found.append(name)
            continue
        m_zh = _SIGNAL_DONE_ZH_RE.match(sig)
        if m_zh:
            name = _map_head(m_zh.group("head"))
            if name:
                found.append(name)
    return list(dict.fromkeys(found))


def _short(value, limit=130):
    text = " ".join(_plain_legacy_text(value).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _clean_deed_tag(text: str, limit: int = 24) -> str:
    cleaned = re.sub(r"[\[\]【】;；\r\n]+", " ", str(text or "")).strip()
    cleaned = " ".join(cleaned.split())
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1].rstrip() + "…"


def _deed_cue(item: dict) -> str:
    ts = str(item.get("time_span") or "").strip()
    if ts:
        m_day = re.search(r"(?:[^\s，。；,于在自至到从]{1,6}纪元)?\d+年\d{1,2}月\d{1,2}日", ts)
        if m_day:
            return m_day.group(0)
        return ts
    return str(item.get("title") or item.get("code") or "").strip()


def _summarize_deeds_from_chronicle(chronicle: list[dict]) -> str:
    """当传统纪念日/声誉/已完结事件均为空时，从多源自由叙事经历提炼有血有肉的生涯概括。"""
    valid = [row for row in chronicle if isinstance(row, dict) and str(row.get("summary") or "").strip()]
    if not valid:
        return ""
    if len(valid) == 1:
        item = valid[0]
        prefix = f"{item['time_span']}，" if item.get("time_span") else ""
        return _short(prefix + item["summary"], 180)
    if len(valid) >= 5:
        picks = [("初章", valid[0]), ("途程", valid[len(valid) // 2]), ("近况", valid[-1])]
    else:
        picks = [("初章", valid[0]), ("近况", valid[-1])]
    segments: list[str] = []
    for stage, item in picks:
        cue = _deed_cue(item)
        label = f"{stage} · {_clean_deed_tag(cue, 20)}" if cue else stage
        detail = _short(item["summary"], 108)
        segments.append(f"[{label}]: {detail}")
    return "；".join(segments)


def _elapsed(raw):
    value = str(raw).strip()
    if not re.fullmatch(r"\+?[1-9]\d{0,5}", value):
        raise ValueError("时间跨度请填正整数年。")
    return int(value)


def _opening(source_time, previous, args, elapsed):
    base = (previous or {}).get("opening_time_text") or source_time
    match = OPENING.fullmatch(base or "")
    era, year, month, day, hour, minute = match.groups() if match else ("复兴纪元", "488", "1", "1", "00", "00")
    # A successor may itself have lived beyond the last chronicle opening.
    saved = OPENING.fullmatch(source_time or "")
    if saved and saved[1] == era and int(saved[2]) > int(year):
        era, year, month, day, hour, minute = saved.groups()
    era = str(args.get("era_name") or era).strip()
    if not re.fullmatch(r"[^\s\d-]+纪元", era):
        raise ValueError("纪元名须以「纪元」结尾。")
    year, month = int(year) + elapsed, int(month)
    if not 1 <= month <= 12 or not 1 <= year <= 275760:
        raise ValueError("存档年月超出了官方历法范围。")
    day = min(int(day), calendar.monthrange(year, month)[1])
    weekday = "一二三四五六日"[calendar.weekday(year, month, day)]
    opening = f"{era}{year}年-{month:02}月-{day:02}日-星期{weekday}-{hour}:{minute}"
    parse_opening_time(opening)
    return era, year, opening


def _events(state, record, signal_index=None):
    events = state.get("事件") or {}
    completed, pending = [], {}
    for item in events.get("已完成事件") or []:
        name = (item.get("标题") or item.get("name")) if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip():
            completed.append(name.strip())
    completed.extend(_completed_from_signals(events.get("信号") or [], signal_index))

    def pending_row(title, status, note):
        title = _plain_legacy_text(title)
        if title and title not in completed:
            pending[title] = {"name": title, "title": title, "status": status or "待定",
                              "source_note": _plain_legacy_text(note), "resolution": ""}

    if title := events.get("标题"):
        if events.get("结束") is True:
            completed.append(str(title))
        elif events.get("开启") is True:
            pending_row(title, "进行中", events.get("阶段"))
    for title, task in (state.get("任务列表") or {}).items():
        if not isinstance(task, dict) or str(title).startswith(("$", "_")):
            continue
        status = task.get("状态")
        if status in _FINISHED:
            completed.append(str(title))
        else:
            pending_row(title, status, task.get("进展") or task.get("目标"))
    decisions = {"pending": "待定", "confirmed": "待落实"}
    for row in record.get("decision_ledger", []):
        if isinstance(row, dict) and row.get("topic") and row.get("status") in decisions:
            pending_row(row["topic"], decisions[row["status"]], row.get("decision") or row.get("rationale"))
    return list(dict.fromkeys(completed)), [r for k, r in pending.items() if k not in completed]


def _companions(record, source, state, elapsed):
    raw = state.get("关系列表") or {}
    companions = {r["name"]: r for r in record["custom_start"].get("partners") or []
                  if isinstance(r, dict) and r.get("name") and r.get("visibility", "public") == "public"}
    for r in source.get("relations_preview") or []:
        if isinstance(r, dict) and r.get("name"):
            companions[r["name"]] = r
    result = []
    for name, row in companions.items():
        original = raw.get(name) or {}
        if original.get("_隐藏") is True:
            continue
        tier = parse_life_tier(original.get("生命层级") or row.get("lifeTier") or row.get("life_tier"))
        race = _plain_legacy_text(original.get("种族") or row.get("race"))
        bonus = _LIFESPAN.get(tier)
        if bonus is None:
            hint = "原书未列这一层级的固定延寿年数，后世行踪待考。"
        else:
            hint = f"若为非长生种，寿命为常人基准加{bonus}年。相隔{elapsed}年，仍需结合原有年龄与种族判断。"
        result.append({"name": name, "life_tier": tier, "race": race, "bonus_years": bonus, "hint": hint})
    return result


def _entries(service, record, generation):
    g = generation
    idx, name = g["gen_index"], g["protagonist_name"]
    origin = g["source_save_id"] or g["source_protagonist_id"]

    def entry(layer, topic, title, content, keys, secondary, order):
        digest = sha256(f"{layer}/{topic}".encode()).hexdigest()[:14]
        return {"entry_id": f"g{idx}_{digest}", "generation_index": idx, "fusion_key": topic, "layer": layer,
                "title": title, "content": content, "enabled": True, "constant": layer == "L1_era_anchor",
                "selective": bool(secondary), "key": list(dict.fromkeys(keys)), "keysecondary": secondary,
                "order": order, "position": 0, "depth": 4, "prevent_recursion": True, "exclude_recursion": True,
                "override_mode": "coexist", "target_directives": {"replace_targets": [], "disable_targets": []},
                "source_notes": [origin, g["source_time"]] if g["source_time"] else [origin]}

    timeline = entry("L1_era_anchor", "era:current", "时代总纲",
                     f"本局开篇为{g['opening_time_text']}。第{idx}代：{g['headline']}。", [], [], 35)
    rows = [timeline]
    places = []
    for a in g["assets_snapshot"]:
        if not (place := _plain_legacy_text(a.get("name"))):
            continue
        location = _short(a.get("location") or a.get("位置"), 90)
        detail = _short(a.get("description") or a.get("描述"), 240)
        text = f"{name}在前代留有「{place}」的记录。"
        if location:
            text += f"存档所记位置：{location}。"
        if detail:
            text += f"当时状况：{detail}"
        rows.append(entry("L2_region_faction", "place:" + place, place, text,
                          [place], ["领地", "旧址", "变迁", "现状", "抵达", "到访", "遗产"], 52))
        places.append(place)
    if not places and g["source_location"]:
        location = _plain_legacy_text(g["source_location"])
        place = location.rsplit("-", 1)[-1].strip() or location
        rows.append(entry("L2_region_faction", "place:" + place, place,
                          f"前代档案将{name}最后所在记作「{location}」。这片地方后来的治理与风貌尚待查证。",
                          [place], ["旧址", "变迁", "现状", "抵达", "到访"], 52))
        places.append(place)
    relics = [r for r in record["custom_start"].get("items", []) if r.get("name")]
    if relics or g["deeds_summary"]:
        mentions = "、".join(_short(r["name"], 35) for r in relics[:5])
        text = f"前代关于{name}的记载：{_plain_legacy_text(g['deeds_summary'])}"
        if mentions:
            text += f"\n前代持有记录包括{mentions}。后世藏处尚待考证。"
        rows.append(entry("L2_rumor_relic", "rumor:" + origin, f"{name} · 后世风闻", text,
                          [name, *[_short(r["name"], 35) for r in relics[:3]]],
                          ["风闻", "传说", "遗物", "旧闻", "打听"], 59))
    if g["companion_lifespan_hints"]:
        names = [r["name"] for r in g["companion_lifespan_hints"]]
        title = f"{name} · 旧部与故交"
        # Group the source's acquaintances without assigning them all to a fief.
        rows.append(entry("L2_legacy_retainers", "retainers:" + origin, title,
                          f"{name}的旧档中可查到{'、'.join(names)}。各人的去留与传承须另据后世记载核定。",
                          [name, *places], ["旧部", "故交", "家族", "世家"], 63))
    rows.extend(fate_entries(service, record, g, entry))
    return rows


def extract_generation(service, args, previous=None):
    """Add a generation to an independent working copy; persistence belongs to the caller."""
    elapsed = _elapsed(args.get("years_elapsed", 50))
    mode = args.get("fate_mode") or "discuss"
    if mode not in _FATES:
        raise ValueError("请选择已故后日谈、在世传奇或英灵从者，也可暂不选择。")
    record, source, state = read_source(service, args)
    name, pid, sid = record["name"], record["protagonist_id"], source.get("save_id", "")
    source_time = source.get("world_time") or ""
    era, year, opening = _opening(source_time, previous, args, elapsed)
    project = deepcopy(previous) if previous else {
        "chronicle_id": new_id(), "title": args.get("title") or f"{name}后世编年",
        "revision": 0, "include_control_entry": True, "generations": [], "entries": [], "event_disables": []}
    history = project["generations"]
    old = project["entries"]
    if history:
        index = history[-1]["gen_index"]
        history[-1]["entry_snapshots"] = deepcopy([r for r in old if r.get("generation_index") == index])
    idx = history[-1]["gen_index"] + 1 if history else 1
    custom = record["custom_start"]
    completed, pending = _events(state, record, _book_signal_index(service))
    narrative = read_narrative_context(service, source, name, enabled_sources=args.get("enabled_sources"),
                                       imported_files=args.get("imported_files"))
    assets = deepcopy(source.get("assets", custom.get("assets", [])))
    persona = record.get("persona") or {}
    deed = source.get("important_dates") or persona.get("important_dates") or source.get("reputation") or persona.get("reputation")
    if not deed and completed:
        deed = "旧档登记已完成：" + "、".join(completed)
    if not deed and narrative["narrative_chronicle"]:
        deed = _summarize_deeds_from_chronicle(narrative["narrative_chronicle"])
    location = source.get("current_location") or custom.get("start_location") or ""
    if not deed:
        deed = f"存档最后记于{location}。" if location else "这段生涯的具体功绩仍待补记。"
    anchors = "、".join(_short(a["name"], 24) for a in assets[:3] if a.get("name"))
    headline = f"{name}留名于前代史册" if mode == "posthumous" else f"{name}以{_FATES[mode]}留传后世"
    if mode == "discuss":
        headline = f"{name}的前代事迹"
    if anchors:
        headline += f"，旧档所载遗产有{anchors}"
    gen = normalize_narrative_fields({
        "gen_index": idx, "source_protagonist_id": pid, "source_save_id": sid, "protagonist_name": name,
        "source_time": source_time, "years_elapsed": elapsed, "fate_mode": mode,
        "life_tier": source.get("life_tier") or record.get("life_tier") or 1,
        "level": source.get("level") or custom.get("level") or 1, "headline": headline,
        "deeds_summary": deed, "assets_snapshot": assets, "unresolved_events_resolutions": pending,
        "companion_lifespan_hints": _companions(record, source, state, elapsed), "legacy_dossier_id": "",
        "completed_events": completed, "current_year": year, "era_name": era, "opening_time_text": opening,
        "source_location": location,
        "narrative_sources": narrative["narrative_sources"],
        "narrative_chronicle": narrative["narrative_chronicle"],
        "open_threads": narrative["open_threads"],
    })
    fresh = _entries(service, record, gen)
    gen["entry_snapshots"] = deepcopy(fresh)
    history.append(gen)
    superseded = {r["fusion_key"] for r in fresh}
    superseded.add(f"person:{pid or sid}:hook")
    project["entries"] = [r for r in old if r.get("layer") != "L1_era_anchor"
                          and r.get("fusion_key") not in superseded] + fresh
    project.update(era_name=era, current_year=year, opening_time_text=opening,
                   summary=project.get("summary") or headline, updated_at=datetime.now(timezone.utc).isoformat())
    project["available_sources"] = narrative["available_sources"]
    return project
