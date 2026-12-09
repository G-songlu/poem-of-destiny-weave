"""从生效的扩展战斗协议与官方世界书只读提取战斗协议快照。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any

from src.core.safety import (PROJECT_ROOT, assert_writable_path, filesystem_path, get_source_paths,
                             load_config, sha256_bytes)
from src.core.worldbook_discovery import (_normalized_entries, _version, _version_order, discover_worldbooks,
                                          active_extension, decode_worldbook, protocol_section, stable_worldbook_anchors, worldbook_folder)

BASELINE_SNAPSHOT_PATH = PROJECT_ROOT / "data" / "snapshots" / "rules_baseline.json"
_SCHEMA = 9
_SNAPSHOT_LOCK = RLock()
_ROLES = {"candlc_framework": ("candlc", "扩展战斗协议"), "official_worldbook": ("official_worldbook", "官方世界书")}

# 品质标准化顺序
QUALITY_ORDER = ["普通", "优良", "稀有", "史诗", "传说", "神话"]
SHORT_TO_FULL_QUALITY = {
    "普": "普通",
    "优": "优良",
    "稀": "稀有",
    "史": "史诗",
    "传": "传说",
    "神": "神话",
}
TIER_ORDER = {label: i for i, label in enumerate("一二三四五六七", 1)}
DEFAULT_TIER_QUALITIES = {str(i): quality for i, quality in enumerate([*QUALITY_ORDER, QUALITY_ORDER[-1]], 1)}


def _source_paths(cfg: dict[str, Any], cached: dict) -> tuple[dict[str, Path], Path, dict[str, str]]:
    configured = get_source_paths(cfg)
    paths = {role: configured[role] for role in _ROLES if role in configured}
    configured_paths = {role: str(path) for role, path in paths.items()}
    root = configured["live_data_root"]
    discovery_cfg = cfg
    prior_anchors = {}
    for role, (key, _) in _ROLES.items():
        # If the originally configured book disappeared, an already verified successor
        # still in the same directory can anchor future automatically discovered versions.
        current = paths.get(role)
        previous_path = (cached.get("sources") or {}).get(f"{key}_path")
        if current is None or filesystem_path(current).is_file():
            continue
        same_configuration = (cached.get("source_configuration") or {}).get(role) == str(current)
        if same_configuration:
            prior_anchors[role] = {tuple(pair) for pair in (cached.get("source_anchors") or {}).get(role, [])
                                   if isinstance(pair, list) and len(pair) == 2 and all(isinstance(value, str) for value in pair)}
        previous = Path(previous_path) if isinstance(previous_path, str) else None
        if (same_configuration and previous and _version(role, previous.name)
                and previous.parent == worldbook_folder(cfg, role) and previous.is_relative_to(root)
                and filesystem_path(previous).is_file()):
            paths[role] = previous
            discovery_cfg = {**discovery_cfg, "sources": {**discovery_cfg["sources"], role: str(previous.relative_to(root))}}
    candidates = discover_worldbooks(discovery_cfg, roles=_ROLES, previous_anchors=prior_anchors)
    for role in _ROLES:
        successors = [book for book in candidates if book.role == role]
        if successors:
            latest = max(successors, key=lambda book: (_version_order(book.version) if book.version else (), book.filename))
            current = paths.get(role)
            current_version = _version(role, current.name) if current else None
            # Discovery restricts same-series candidates and attached books to this read-only location.
            if (current is None or not filesystem_path(current).is_file() or
                    (latest.version and (not current_version or _version_order(latest.version) > _version_order(current_version)))):
                paths[role] = worldbook_folder(discovery_cfg, role) / latest.filename
    extension, scope, authoritative = active_extension(cfg, paths.get("official_worldbook"))
    if extension:
        paths["candlc_framework"] = extension
    elif authoritative:
        paths.pop("candlc_framework", None)
    configured_paths["protocol_scope"] = scope or ("configured" if "candlc_framework" in paths else "official")
    if authoritative:
        configured_paths["tavern_mount"] = str(extension or "")
    return paths, root, configured_paths


def _file_stamp(path: Path) -> dict:
    stat = filesystem_path(path).stat()
    return {"path": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _read_source(path: Path, expected: dict) -> tuple[dict, dict]:
    raw = filesystem_path(path).read_bytes()
    if expected != _file_stamp(path) or expected["size"] != len(raw):
        raise OSError("读取时文件发生变化")
    book = decode_worldbook(raw)
    if not isinstance(book, dict) or not isinstance(book.get("entries"), (dict, list)):
        raise ValueError("缺少有效的世界书条目")
    return book, {**expected, "sha256": sha256_bytes(raw)}


def _read_snapshot(target: Path) -> dict:
    try:
        baseline = json.loads(filesystem_path(target).read_bytes())
    except (OSError, ValueError):
        return {}
    return baseline if (isinstance(baseline, dict) and isinstance(baseline.get("quality_limits"), dict)
                        and isinstance(baseline.get("protocol_version"), str)) else {}


def _active_protocol(baseline: dict, status: str, warnings: list[str]) -> dict:
    sources = baseline.get("sources") or {}
    result = {"version": baseline["protocol_version"], "status": status, "warnings": warnings}
    for key, _ in _ROLES.values():
        path = sources.get(f"{key}_path")
        sha = sources.get(f"{key}_sha256")
        result[key] = {"filename": Path(path).name, "fingerprint": sha[:12]} if path and sha else None
    extended = bool(result["candlc"])
    source = result["candlc"] if extended else result["official_worldbook"]
    scope = (baseline.get("source_configuration") or {}).get("protocol_scope", "configured") if extended else "official"
    result.update(
        mode="extended" if extended else "official",
        display_name="更复杂与全面的战斗协议" if extended else "官方战斗协议",
        filename=source["filename"] if source else "",
        source_scope=scope,
        mount_source={"global": "酒馆全局世界书", "char_extra": "角色附加世界书", "char_main": "角色主绑定世界书",
                      "configured": "配置文件", "official": "官方角色卡/世界书"}[scope],
        coord_mode="2d" if baseline.get("coord_mode") == "2d" else "1d",
        has_2d_switch=bool(baseline.get("has_2d_switch", False)),
        protocol_display_version=str(baseline.get("protocol_display_version") or ""),
        internal_version=str(baseline.get("protocol_internal_version") or ""),
        protocol_entry_uids=dict(baseline.get("protocol_entry_uids") or {}),
    )
    return result


def _write_snapshot(target: Path, root: Path, baseline: dict) -> None:
    from src.domain.dossier.dossier_store import _atomic_write

    target = assert_writable_path(target)
    if target.is_relative_to(root):
        raise ValueError("规则快照不能写入酒馆数据目录。")
    _atomic_write(target, json.dumps(baseline, ensure_ascii=False, indent=2).encode("utf-8"))


def load_rules_baseline(cfg: dict[str, Any] | None = None, out_path: Path | None = None) -> dict[str, Any]:
    """发现生效来源、校验快照，缺源时保留最后一份可用快照并公开状态。"""
    target = out_path or BASELINE_SNAPSHOT_PATH
    with _SNAPSHOT_LOCK:
        cached = _read_snapshot(target)
        try:
            return _refresh_baseline(cfg if cfg is not None else load_config(), target, cached)
        except (OSError, ValueError, KeyError) as exc:
            return _degraded(cached, [f"战斗协议来源暂不可用（{exc}）。"])


def _degraded(cached: dict, warnings: list[str], partial: dict | None = None) -> dict:
    result = cached or partial or _build_baseline({}, {})
    return {**result, "active_protocol": _active_protocol(result, "stale" if cached else "unavailable", warnings)}


def _refresh_baseline(cfg: dict, target: Path, cached: dict) -> dict:
    paths, root, configured_paths = _source_paths(cfg, cached)
    stamps = {}
    previous_config = cached.get("source_configuration") or {}
    if any(previous_config.get(role) != configured_paths.get(role) for role in _ROLES) or (
            "tavern_mount" in configured_paths and any(previous_config.get(key) != configured_paths[key]
                                                       for key in ("tavern_mount", "protocol_scope"))):
        cached = {}
    warnings = []
    for role, (_, label) in _ROLES.items():
        try:
            if role == "candlc_framework" and role not in paths:
                continue
            if role not in paths:
                raise FileNotFoundError()
            stamps[role] = _file_stamp(paths[role])
        except OSError:
            if role == "candlc_framework":
                continue
            warnings.append(f"未能读取{label}（{paths[role].name if role in paths else '未配置'}）。")

    metadata = cached.get("source_files") or {}
    cached_schema = cached.get("snapshot_schema") == _SCHEMA and cached.get("source_configuration") == configured_paths
    if not warnings and cached_schema and metadata.keys() == stamps.keys() and all(
        all(metadata.get(role, {}).get(k) == v for k, v in stamp.items()) for role, stamp in stamps.items()
    ):
        return cached
    if warnings and cached:
        return _degraded(cached, warnings)

    books, checked = {}, {}
    for role, stamp in stamps.items():
        try:
            books[role], checked[role] = _read_source(paths[role], stamp)
        except (OSError, ValueError) as exc:
            warnings.append(f"无法核对{_ROLES[role][1]} {paths[role].name}（{exc}）。")
    if warnings and cached:
        return _degraded(cached, warnings)
    if (not warnings and cached_schema and metadata.keys() == checked.keys() and all(
        all(metadata.get(role, {}).get(key) == stamp[key] for key in ("sha256", "path"))
        for role, stamp in checked.items()
    )):
        result = {**cached, "source_files": checked}
    else:
        result = _build_baseline(books, checked, configured_paths)
    if warnings:
        return _degraded({}, warnings, result)
    if not result.get("quality_table_complete"):
        return _degraded(cached, ["生效协议的技能威力与消耗表无法完整提取。"], result)
    if "candlc_framework" not in checked and (
            result.get("character_generation", {}).get("status") != "active"
            or not result.get("official_combat_active")
            or any(not result["quality_limits"][q].get("gear_stat") for q in QUALITY_ORDER)
            or any(len(result["resource_multipliers"].get(k, {})) != 7 for k in ("HP", "MP/SP"))):
        return _degraded(cached, ["官方角色生成、战斗协议或层级数值表缺失或未启用。"], result)
    if any(_file_stamp(paths[role]) != stamp for role, stamp in stamps.items()):
        return _degraded(cached, ["协议来源在刷新期间发生变化。"], result)
    return _persist_baseline(target, root, result)


def _persist_baseline(target: Path, root: Path, result: dict) -> dict:
    result = {**result, "active_protocol": _active_protocol(result, "current", [])}
    try:
        _write_snapshot(target, root, result)
    except OSError as exc:
        return {**result, "active_protocol": _active_protocol(result, "current", [f"当前规则可用，未能更新本地快照（{exc}）。"])}
    return result


def _parse_range_token(tok: str) -> tuple[float, float] | None:
    tok = tok.strip()
    if tok in ("—", "-", "无", ""):
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-~～]\s*(\d+(?:\.\d+)?)", tok)
    if m:
        return (float(m.group(1)), float(m.group(2)))
    m2 = re.search(r"(\d+(?:\.\d+)?)", tok)
    if m2:
        v = float(m2.group(1))
        return (v, v)
    return None


def _parse_piped_quality_map(line: str) -> dict[str, tuple[float, float] | None]:
    out: dict[str, tuple[float, float] | None] = {}
    for seg in line.split("|"):
        seg = seg.strip()
        m = re.match(r"^(普|优|稀|史|传|神)\s*:\s*(.+)$", seg)
        if m:
            out[SHORT_TO_FULL_QUALITY[m.group(1)]] = _parse_range_token(m.group(2))
    return out


def extract_rules_baseline(cfg: dict[str, Any] | None = None, out_path: Path | None = None) -> dict[str, Any]:
    """供扫描器、角色工作台等入口读取当前共同基线。"""
    return load_rules_baseline(cfg, out_path)


_RESOURCE_RE = re.compile(r"(?<![a-z])(?:MP|SP)(?![a-z])", re.I)
_PERCENT_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*[%％]")
_RESOURCE_BASIS_RE = re.compile(r"最大|上限|当前")
_PER_BATTLE_RE = re.compile(r"每场(?:战斗)?[^。；;，,\n]{0,14}?(\d+|[一二三四五六七])\s*次")
_DISTANCE_ROW_RE = re.compile(r"^\s*([\u4e00-\u9fff/／]+)\s*[(（]\s*(\d+)\s*(?:[-~～—–]\s*(\d+|∞)|\+)?\s*[)）]\s*[:：]")


def law_cost_details(text: str) -> dict:
    resources, basis = {}, {}
    for clause in re.split(r"[，,。；;\n]", text):
        tokens = list(_RESOURCE_RE.finditer(clause))
        percentages = list(_PERCENT_RE.finditer(clause))
        if not percentages:
            continue
        for index, token in enumerate(tokens):
            value = (percentages[index] if len(tokens) == len(percentages)
                     else min(percentages, key=lambda pct: abs(token.start() - pct.start())))
            key = token.group(0).upper()
            if key not in resources:
                resources[key] = float(value[1])
                start = tokens[index - 1].end() if index > 0 else 0
                end = max(token.end(), value.end())
                local_basis = (_RESOURCE_BASIS_RE.search(clause[token.end():end])
                               or _RESOURCE_BASIS_RE.search(clause[start:token.start()]))
                if local_basis is None and len(percentages) == 1:
                    local_basis = _RESOURCE_BASIS_RE.search(clause)
                basis[key] = (("current" if local_basis[0] == "当前" else "maximum") if local_basis else None)
    once = _PER_BATTLE_RE.search(text)
    return {
        "resource_percent": resources,
        "resource_basis": basis,
        "actions": [action for action in ("攻击", "动作") if action in text],
        "per_battle": (TIER_ORDER.get(once[1]) or int(once[1])) if once else None,
    }


def _official_entry(rows, title, signature, uid=None):
    for row in rows:
        if str(row.get("comment", "")).rstrip("]").endswith(title):
            return row
    for row in rows:
        if str(row.get("content", "")).lstrip().startswith(signature):
            return row
    return next((row for row in rows if uid is not None and str(row["uid"]) == str(uid)), None)


def _character_generation(book: dict) -> dict:
    entry = _official_entry(_normalized_entries(book), "角色生成", "<角色生成>", 42)
    if entry is None:
        return {"status": "missing"}
    content = entry["content"]
    rules = {"uid": entry["uid"], "sha256": sha256_bytes(content.encode("utf-8")), "status": "disabled"}
    if entry.get("disable"):
        return rules

    rows = dict(re.findall(r"^\s*-\s*(ATTR|HP|MP|SP|ASCEND|GOD|SKILL_N|WEAPONS|ARMOR|ITEMS|COVER)\s*=\s*([^\n]+)", content, re.M))
    loadout = {}
    if skill := re.search(r"基础\((\d+)-(\d+)取值\)\+ceil\(\(T-(\d+)\)/(\d+)\)\+额外\((\d+)-(\d+)取值\)", rows.get("SKILL_N", "")):
        first, last, offset, divisor, extra_first, extra_last = map(int, skill.groups())
        if divisor:
            loadout["skill"] = {"base": [first, last], "offset": offset, "divisor": divisor,
                                "extra": [extra_first, extra_last]}
    for field, name in (("WEAPONS", "weapon"), ("ARMOR", "armor"), ("ITEMS", "item")):
        if capacity := re.search(r"取(\d+)-(\d+)\+特殊追加", rows.get(field, "")):
            loadout[name] = list(map(int, capacity.groups()))
    coverage = {}
    if cover := re.search(r"→([^；]+)；([^；]+)", rows.get("COVER", "")):
        coverage["groups"] = [group.split("/") for group in cover[1].split("|")]
        coverage["thresholds"] = [{"tier": int(tier), "higher": bool(higher), "minimum": int(minimum)}
                                  for tier, higher, minimum in re.findall(r"T(\d+)(\+)?(?:各组?|组)?(?:≥)?(\d+)", cover[2])]
    attr = re.search(
        r"每项(\d+)-(\d+),总和(\d+)-(\d+)；分配D总和=Lv-(\d+)；五维逐项=B\+\(T-(\d+)\)\+D",
        rows.get("ATTR", ""),
    )
    formulas = {}
    for resource, term in (("HP", r"(体)"), ("MP", r"\(([力敏体智精])\+([力敏体智精])\)"),
                           ("SP", r"\(([力敏体智精])\+([力敏体智精])\)")):
        multiplier = "HP乘数" if resource == "HP" else "MP/SP乘数"
        suffix = r"\+五维总和" if resource == "HP" else ""
        if match := re.fullmatch(rf"CALC\({term}×(\d+)×{multiplier}{suffix}\)", rows.get(resource, "").strip()):
            formulas[resource] = {"attributes": list(match.groups()[:-1]), "scale": int(match.groups()[-1]),
                                  "add_attribute_total": resource == "HP"}
    ascension_row = rows.get("ASCEND", "")
    level_bands = [{"levels": [int(first), int(last)],
                    "kind": kind, "min": int(lo or 0), "max": int(hi or lo or 0)}
                   for first, last, kind, lo, hi in re.findall(
                       r"(\d+)-(\d+):(NONE|要素|权能|法则)(\d+)?(?:-(\d+))?", ascension_row)]
    exclusive = re.search(r"\[([要素权能法则/]+)互斥", ascension_row)
    god = re.search(r"Lv(\d+):法则(\d+)\+神位；IF明确新晋:法则(\d+)\+神位；IF巅峰:法则≥(\d+)\(无上限\)\+神位\+神国",
                    rows.get("GOD", ""))
    if not (attr and len(formulas) == 3 and len(level_bands) == 4 and exclusive and god):
        return {**rules, "status": "unparsed"}
    minimum, maximum, total_min, total_max, level_offset, tier_offset = map(int, attr.groups())
    level, normal, newly_ascended, peak = map(int, god.groups())
    return {**rules, "status": "active",
            "attributes": {"base": [minimum, maximum], "base_total": [total_min, total_max],
                           "level_offset": level_offset, "tier_offset": tier_offset},
            "resource_formulas": formulas, "ascension_bands": level_bands, "exclusive": exclusive[1].split("/"),
            "loadout": loadout, "coverage": coverage, "forbid_damage_stacking": "纯伤害堆叠" in content,
            "action_power_forbidden": "动作技禁用" in content,
            "divinity": {"level": level, "law_count": normal, "new_law_count": newly_ascended, "peak_law_min": peak}}


def _build_baseline(books: dict, checked: dict, configured_paths: dict | None = None) -> dict[str, Any]:
    candlc_entries = books.get("candlc_framework", {}).get("entries", {})
    wb_entries = books.get("official_worldbook", {}).get("entries", {})
    sources = {"official_worldbook_entries": len(wb_entries)}
    for role, (key, _) in _ROLES.items():
        if role in checked:
            sources.update({f"{key}_path": checked[role]["path"], f"{key}_sha256": checked[role]["sha256"]})

    proto_ver = Path(sources.get("candlc_path") or sources.get("official_worldbook_path") or "unknown").stem
    version = None
    official = _normalized_entries(books.get("official_worldbook", {}))

    def active_entry(title, signature, uid=None):
        row = _official_entry(official, title, signature, uid)
        return row if row and not row.get("disable") else None

    protocol_entry_uids: dict[str, int] = {}

    def active_text(title, signature, uid=None, role_key=None):
        row = active_entry(title, signature, uid)
        if row is not None and role_key and str(row.get("uid", "")).isdigit():
            protocol_entry_uids[role_key] = int(row["uid"])
        return str(row["content"]) if row else ""

    core_table_text = active_text("核心数值表", "<核心数值总表>", 49, "core_table")
    combat_text = active_text("战斗协议", "<战斗协议>", 45, "battle_protocol")
    quality_cap_text = active_text("品质效果限定", "<品质效果限定规则>", role_key="quality_limits")
    status_rule_text = active_text("状态规则", "<状态规则>", role_key="status")
    ascension_text = active_text("登神长阶", "<登神长阶>", role_key="ascension")
    role_guide_text = active_text("角色辅助指导", "<角色辅助指导>", role_key="role_guide")
    gear_skill_text = active_text("技能装备道具生成规则", "<技能装备道具生成规则>", role_key="generation")
    inscription_text = ""
    has_2d_switch = False
    coord_2d_enabled = False

    _section_role_keys = {
        "核心数值表": "core_table",
        "战斗协议": "battle_protocol",
        "品质效果限定": "quality_limits",
        "状态规则": "status",
        "登神长阶": "ascension",
        "角色辅助指导": "role_guide",
        "技能装备道具生成规则": "generation",
    }

    for e in candlc_entries.values() if isinstance(candlc_entries, dict) else candlc_entries:
        if not isinstance(e, dict):
            continue
        cmt = str(e.get("comment", ""))
        uid_val = e.get("uid")
        uid_int = int(uid_val) if str(uid_val).isdigit() else None
        ex = e.get("extra") or {}
        if "更复杂与全面的战斗协议" in cmt and isinstance(ex, dict) and ex.get("cw_project_version"):
            version = ex['cw_project_version']
        if "二维战场坐标" in cmt:
            has_2d_switch = True
            coord_2d_enabled = not bool(e.get("disable"))
            if uid_int is not None:
                protocol_entry_uids["coord_2d_switch"] = uid_int
            continue
        if e.get("disable"):
            continue
        content_str = str(e.get("content", ""))
        section = protocol_section(e)
        if section in _section_role_keys and uid_int is not None:
            protocol_entry_uids[_section_role_keys[section]] = uid_int
        if section == "核心数值表":
            core_table_text = content_str
        elif section == "战斗协议":
            combat_text = content_str
        elif section == "品质效果限定":
            quality_cap_text = content_str
        elif section == "状态规则":
            status_rule_text = content_str
        elif section == "登神长阶":
            ascension_text = content_str
        elif section == "角色辅助指导":
            role_guide_text = content_str
        elif section == "技能装备道具生成规则":
            gear_skill_text = content_str
        elif "[铭文规则]" in cmt or cmt.strip() == "铭文规则" or content_str.lstrip().startswith("<铭文规则>"):
            inscription_text = content_str
            if uid_int is not None:
                protocol_entry_uids["inscription"] = uid_int
        elif "[战斗协议概览]" in cmt or "[战斗协议总览]" in cmt:
            if uid_int is not None:
                protocol_entry_uids["battle_overview"] = uid_int
        elif "[战前资源推演]" in cmt or "[战前状态]" in cmt:
            if uid_int is not None:
                protocol_entry_uids["pre_battle"] = uid_int

    internal_ver_match = re.search(r"@version\s+([0-9]+(?:\.[0-9]+)+)", combat_text)
    protocol_internal_version = internal_ver_match.group(1) if internal_ver_match else ""
    protocol_display_version = f"v{version}" if version else (f"v{protocol_internal_version}" if protocol_internal_version else "")
    coord_mode = "2d" if coord_2d_enabled else "1d"

    if version:
        proto_ver = f"{proto_ver}@v{version}"
    # 解析核心数值表（按小节标题精确匹配，避免被后续生产消耗行覆盖）
    gear_power: dict[str, Any] = {}
    skill_power: dict[str, Any] = {}
    skill_cost: dict[str, Any] = {}
    formation_extra_power: dict[str, Any] = {}
    formation_min_members: dict[str, int] = {}
    tier_qualities: dict[str, str] = {}
    tier_levels: dict[str, list[int]] = {}
    distance_layers: dict[str, tuple[int, int | None]] = {}
    distance_restricted_quality: str | None = None
    ascension_costs: dict[str, str] = {}
    resource_multipliers: dict[str, dict] = {}
    tier_scales = {}
    basic_attack_power = None
    core_section = ""

    for line in core_table_text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            core_section = s
            continue
        if core_section.startswith("# 装备值") and s.startswith("普:"):
            gear_power = _parse_piped_quality_map(s)
        elif core_section.startswith(("# 技能威力", "# 攻击技威力")) and ("普攻:" in s or s.startswith("普:")):
            skill_power = _parse_piped_quality_map(s)
            if basic := re.search(r"普攻\s*[:：]\s*(\d+(?:\.\d+)?)", s):
                basic_attack_power = float(basic[1])
        elif core_section.startswith("# 技能消耗") and s.startswith("普:"):
            skill_cost = _parse_piped_quality_map(s)
        elif core_section.startswith("# 战阵技能每人额外威力") and s.startswith("普:"):
            formation_extra_power = _parse_piped_quality_map(s)
        elif core_section.startswith("# 战阵最低需求人数") and s.startswith("普:"):
            parsed_members = _parse_piped_quality_map(s)
            formation_min_members = {q: int(bounds[0]) for q, bounds in parsed_members.items() if bounds is not None}
        elif core_section.startswith("# 层级/等级/品质对照"):
            for tier, levels, quality in re.findall(r"([一二三四五六七])层\s*=\s*([^|=]+?)(?:\s*=\s*([^|]+))?(?=\s*\||\s*$)", s):
                if quality.strip() in QUALITY_ORDER:
                    tier_qualities[str(TIER_ORDER[tier])] = quality.strip()
                if level_range := re.fullmatch(r"Lv\.?\s*(\d+)(?:-(\d+))?", levels.strip(), re.I):
                    tier_levels[str(TIER_ORDER[tier])] = [int(level_range[1]), int(level_range[2] or level_range[1])]
        elif core_section.startswith("# 战斗层级系数"):
            tier_scales.update({str(TIER_ORDER[tier]): float(number) for tier, number in
                                re.findall(r"([一二三四五六七])\s*[:：]\s*(\d+(?:\.\d+)?)", s)})
        elif core_section.startswith("# 层级乘数表"):
            match = re.match(r"(?:基础)?(HP|MP/SP)乘数\s*[:：]\s*(.+)", s)
            if match:
                resource_multipliers[match[1]] = {str(TIER_ORDER[tier]): float(number) for tier, number in
                                                 re.findall(r"([一二三四五六七])\s*[:：]\s*(\d+(?:\.\d+)?)", match[2])}
            elif match := re.search(r"BL\)?<(\d+)m:\s*MC=(\d+).*?BL≥\1m:\s*MC=(\d+)\+floor\(log2\(BL/\1\)\)", s):
                threshold, small, large = map(int, match.groups())
                resource_multipliers["beast"] = {"threshold_m": threshold, "small": small, "large_offset": large}
            elif match := re.search(r"(HP|MP/SP)乘数=基础\1乘数(?:×巨兽系数)?/N_s", s):
                resource_multipliers.setdefault("summon_divisors", []).append(match[1])
        elif core_section.startswith("# 距离层次映射"):
            if match := _DISTANCE_ROW_RE.match(s):
                lo = int(match[2])
                hi = None if match[3] == "∞" or "+" in match[0] else int(match[3] or lo)
                for name in re.split(r"[/／]", match[1]):
                    distance_layers[name] = (lo, hi)
                if restriction := re.search(r"(普通|优良|稀有|史诗|传说|神话)\s*(?:及|和)?以下品质禁止", s):
                    distance_restricted_quality = restriction[1]
        elif core_section.startswith("# 登神长阶"):
            if match := re.match(r"^(要素|权能|法则)\s*[:：]\s*(.+)$", s):
                ascension_costs[match[1]] = match[2]

    # 解析品质数值总表、固定修正表、附加效果表、特殊机制表
    quality_limits: dict[str, dict[str, Any]] = {q: {} for q in QUALITY_ORDER}
    section = ""
    for line in quality_cap_text.splitlines():
        s = line.strip()
        if s.startswith("# 品质数值总表"):
            section = "numeric"
            continue
        if s.startswith(("# 固定修正表", "# 检定修正表")):
            section = "fixed_mod"
            continue
        if s.startswith("# 附加效果表"):
            section = "extra_eff"
            continue
        if s.startswith("# 特殊机制表"):
            section = "special"
            continue
        if s.startswith("# "):
            section = ""
            continue

        m = re.match(r"^(普|优|稀|史|传|神)\s*:\s*(.+)$", s)
        if not m:
            continue
        q = SHORT_TO_FULL_QUALITY[m.group(1)]
        cols = [c.strip() for c in m.group(2).split("|")]

        if section == "numeric" and len(cols) >= 8 and cols[0].isdigit():
            quality_limits[q].update(
                {
                    "affix_max": int(cols[0]),
                    "flat_dmg": _parse_range_token(cols[1]),
                    "flat_dr": _parse_range_token(cols[2]),
                    "pct_mod": _parse_range_token(cols[3]),
                    "resource_base": _parse_range_token(cols[4]),
                    "save_base_dc": _parse_range_token(cols[6]),
                    "move_max": _parse_range_token(cols[7]),
                }
            )
        elif section == "numeric" and len(cols) == 6 and cols[0].isdigit():
            quality_limits[q].update(affix_max=int(cols[0]), flat_dmg=_parse_range_token(cols[1]),
                                     pct_mod=_parse_range_token(cols[2]), resource_base=_parse_range_token(cols[3]),
                                     save_base_dc=_parse_range_token(cols[5]))
        elif section == "fixed_mod" and len(cols) >= 6:
            quality_limits[q].update(
                {
                    "hit_dodge_mod": _parse_range_token(cols[0]),
                    "attr_check_mod": _parse_range_token(cols[1]),
                    "init_mod": _parse_range_token(cols[2]),
                    "generic_status_mod": _parse_range_token(cols[3]),
                    "escape_mod": _parse_range_token(cols[4]),
                }
            )
        elif section == "extra_eff" and len(cols) >= 4:
            quality_limits[q].update(
                {
                    "buff_debuff_rounds": _parse_range_token(cols[0]),
                    "env_rounds": _parse_range_token(cols[1]),
                    "weak_ctrl_rounds": _parse_range_token(cols[2]),
                    "strong_ctrl_rounds": _parse_range_token(cols[3]),
                }
            )

    # 补充装备攻防、技能威力、消耗、DR%、穿透% 映射
    for q in QUALITY_ORDER:
        if q in gear_power:
            quality_limits[q]["gear_stat"] = gear_power[q]
        if q in skill_power:
            quality_limits[q]["skill_power"] = skill_power[q]
        if q in skill_cost:
            quality_limits[q]["skill_cost"] = skill_cost[q]

    # 特殊机制 DR% / 穿透% 从品质效果限定正文动态提取（同时校验原文存在）
    dr_match = re.findall(r"(史|传|神):\s*DR\s*\[(\d+)-(\d+)\]%;\s*穿透\s*\[(\d+)-(\d+)\]%", quality_cap_text)
    for short_q, dr_lo, dr_hi, pen_lo, pen_hi in dr_match:
        q = SHORT_TO_FULL_QUALITY[short_q]
        quality_limits[q]["dr_pct"] = (float(dr_lo), float(dr_hi))
        quality_limits[q]["pen_pct"] = (float(pen_lo), float(pen_hi))

    # 解析战阵、铭文与五维动机性格码规则（v1.3.50+）
    formation_rules = {
        "present": bool(formation_min_members or formation_extra_power),
        "min_members": formation_min_members or {"普通": 12, "优良": 10, "稀有": 8, "史诗": 7, "传说": 6, "神话": 3},
        "extra_power_per_member": formation_extra_power or {
            "普通": (30.0, 60.0), "优良": (80.0, 150.0), "稀有": (200.0, 400.0),
            "史诗": (500.0, 1000.0), "传说": (1200.0, 2000.0), "神话": (5000.0, 6000.0),
        },
    }

    insc_qualities = [q for q in ("传说", "神话", "唯一") if q in inscription_text] or ["传说", "神话", "唯一"]
    insc_words_m = re.search(r"词数控制在\s*(\d+)\s*[-~～]\s*(\d+)\s*个拉丁词", inscription_text)
    inscription_rules = {
        "enabled": bool(inscription_text),
        "qualities": insc_qualities,
        "word_range": [int(insc_words_m.group(1)), int(insc_words_m.group(2))] if insc_words_m else [4, 12],
        "forbid_translation": "不附带译文或注释" in inscription_text if inscription_text else True,
        "forbid_english": "禁止混用现代英语" in inscription_text if inscription_text else True,
    }

    p_dims: list[dict[str, Any]] = []
    p_stability: dict[str, dict[str, str]] = {}
    if p_block_m := re.search(r"#\s*角色性格指导([\s\S]*?)(?=\n#\s|\Z)", role_guide_text):
        p_block = p_block_m.group(1)
        for line in p_block.splitlines():
            dm = re.match(r"^\s*(\d+)\.\s*([^\s—-]+)\s*[—-]+\s*(.+)$", line)
            if dm:
                codes_map = {}
                for code, label, desc in re.findall(r"([A-Z][a-z])\(([^)]+)\)\s*[:：]\s*([^|]+)", dm.group(3)):
                    codes_map[code] = {"label": label.strip(), "desc": desc.strip()}
                if codes_map:
                    p_dims.append({"index": int(dm.group(1)), "name": dm.group(2).strip(), "codes": codes_map})
            elif line.strip().startswith("稳定性"):
                for code, label, desc in re.findall(r"([A-Z][a-z])\(([^)]+)\)\s*[:：]\s*([^|]+)", line):
                    p_stability[code] = {"label": label.strip(), "desc": desc.strip()}
    personality_code_rules = {
        "present": bool(p_dims and p_stability),
        "dimensions": p_dims,
        "stability": p_stability,
        "pattern": r"\b(?:Rc|Rr|Rh|Rf)(?:Eu|Ed|Et|Ep)(?:Ap|Ac|Ai|Aw)(?:Cp|Cr|Ct|Cm)(?:Pf|Pw|Pv|Ps)-(?:Sk|Sm|Sf)\b",
    }

    generation = _character_generation(books.get("official_worldbook", {}))
    if guide := re.search(r"NPC生成层级对应极值[^\n]*\n([^\n]+)", role_guide_text):
        generation["npc_attribute_max"] = {str(TIER_ORDER[tier]): int(cap)
                                           for tier, cap in re.findall(r"([一二三四五六七])\s*[:：]\s*(\d+)", guide[1])}
    if hard_top := re.search(r"单项逻辑上限\s*(\d+)", role_guide_text):
        generation["attribute_hard_max"] = int(hard_top[1])
    if dice := re.search(r"- 一/二/三层：[^\n]*\n((?:[ \t]+- [四五六七][^\n]*\n)+)", role_guide_text):
        new_budgets = {}
        for tiers, formula in re.findall(r"- ([四五六七/]+)层：([^\n]+)", dice[1]):
            if rolled := re.fullmatch(r"(\d+)d(\d+)\+(\d+)", formula):
                count, sides, offset = map(int, rolled.groups())
                bounds = [count + offset, count * sides + offset]
            elif constant := re.fullmatch(r"固定为(\d+)", formula):
                bounds = [int(constant[1])] * 2
            else:
                continue
            new_budgets.update((str(TIER_ORDER[tier]), bounds) for tier in tiers.split("/"))
        generation["new_npc_base_totals"] = new_budgets
    ascension_tiers = {}
    previous_limits = {"要素": (4, 13, 3), "权能": (5, 17, 1), "法则": (6, 21, 1), "神位": (7, 25, 1)}
    sourced_bands = {band["kind"]: band for band in generation.get("ascension_bands", ())}
    for label, (tier, level, limit) in previous_limits.items():
        if label in sourced_bands:
            band = sourced_bands[label]
            level, limit = band["levels"][0], band["max"]
        elif label == "神位" and generation.get("divinity"):
            level = generation["divinity"]["level"]
        tier = next((int(key) for key, (lo, hi) in tier_levels.items() if lo <= level <= hi), tier)
        source_cost = ascension_costs.get(label, "")
        entry = {"min_tier": tier, "min_level": level, f"max_count_at_tier{tier}": limit,
                 "source_cost": source_cost, "cost": source_cost, "active_cost": law_cost_details(source_cost)}
        if label in ("要素", "权能"):
            entry["type"] = "被动" if label == "要素" else "主动"
        ascension_tiers[label] = entry
    for label, count in re.findall(r"每个(要素|权能|法则)有且仅有(一个|两个)效果名", ascension_text):
        ascension_tiers[label]["effect_count"] = {"一个": 1, "两个": 2}[count]
    if prefixes := re.findall(r"\[(被动·|主动·)\{[^}]+\}\]", ascension_text):
        ascension_tiers["法则"]["required_effect_prefixes"] = list(dict.fromkeys(prefixes))
    special_multiplier = re.search(r"最大值的(\d+(?:\.\d+)?)倍", quality_cap_text)
    actions = re.search(r"每单位拥有(\d+)\[攻击\](\d+)\[动作\]", combat_text)
    baseline = {
        "snapshot_schema": _SCHEMA,
        "protocol_version": proto_ver,
        "protocol_display_version": protocol_display_version,
        "protocol_internal_version": protocol_internal_version,
        "coord_mode": coord_mode,
        "has_2d_switch": has_2d_switch,
        "protocol_entry_uids": protocol_entry_uids,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": sources,
        "source_files": checked,
        "source_configuration": configured_paths or {},
        "source_anchors": {role: [list(pair) for pair in sorted(stable_worldbook_anchors(book))] for role, book in books.items()},
        "quality_table_complete": all(skill_power.get(q) and skill_cost.get(q) for q in QUALITY_ORDER),
        "tier_qualities": {**DEFAULT_TIER_QUALITIES, **tier_qualities},
        "tier_levels": tier_levels,
        "quality_limits": quality_limits,
        "formation_rules": formation_rules,
        "inscription_rules": inscription_rules,
        "personality_code_rules": personality_code_rules,
        "distance_layers": distance_layers,
        "distance_restricted_quality": distance_restricted_quality,
        "character_generation": generation,
        "resource_multipliers": resource_multipliers,
        "tier_scales": tier_scales,
        "basic_attack_power": basic_attack_power,
        "hard_caps": {
            "overlimit_multiplier": float(special_multiplier[1]) if special_multiplier else 1,
            "unique_quality_does_not_bypass_caps": True,
            "forbid_direct_five_attr_mod": True,
            "require_save_formula_on_enemy_effect": True,
            "unit_actions_per_turn": {"attack": int(actions[1]), "action": int(actions[2])} if actions else {"attack": 1, "action": 1},
            "max_resource_reset_per_combat": 1,
        },
        "ascension_tiers": ascension_tiers,
        "unique_quality_rules": {"provenance_required": "唯一物品必须说明其为何独一无二" in gear_skill_text
                                 or "唯一品质" in quality_cap_text,
                                 "must_not_be_craftable": "无法生产制作获得" in quality_cap_text},
        "damage_major_categories": ["物理", "能量", "精神", "真实"],
        "official_combat_active": bool(combat_text),
        "status_rules_present": bool(status_rule_text),
        "ascension_rules_present": bool(ascension_text),
    }

    return baseline
