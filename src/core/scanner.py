"""DLC 全量扫描、复合身份识别、EJS/JSON Patch 静态解析与能力数据库入库。"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.core.db import DEFAULT_DB_PATH, get_connection
from src.core.worldbook_discovery import read_worldbook
from src.protocol.rules_baseline import extract_rules_baseline
from src.protocol.workshop_identity import NATIVE, VERIFIED, book_identities
from src.core.safety import (
    PROJECT_ROOT,
    get_source_paths,
    load_config,
    safe_write_json,
    sha256_file,
    sha256_text,
)

NODE_PARSER = PROJECT_ROOT / "node_helper" / "parse_ejs.mjs"
DLC_RAW_SNAPSHOT_PATH = PROJECT_ROOT / "data" / "snapshots" / "dlc_latest_raw.json"

CHINESE_TIER_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}
QUALITY_TIER_MAP = {"普通": 1, "优良": 2, "稀有": 3, "史诗": 4, "传说": 5, "神话": 6}
_TIER_COMPARE_PREFIX = r"(?<!低于)(?<!高于)(?<!小于)(?<!大于)(?<!原)(?<!曾)"
_TIER_COMPARE_SUFFIX = r"(?!\s*(?:以下|以上|以内|以外|及以下|及以上))"
_TIER_VALUE = re.compile(r"^\s*(?:第\s*)?([一二三四五六七1-7])(?:\s*层级|(?=\s|[_/／（(，,。；;｜|]|$))")
_QUALITY_TIER_VALUE = re.compile(r"^\s*(普通|优良|稀有|史诗|传说|神话)(?:层级|级)(?=\s|[_/／（(，,。；;｜|]|$)")
_TIER_FIELD = re.compile(r'^\s*(?:[-*]\s+)?["\']?(?:(?:初始)?生命层级|层级)["\']?\s*[:：]\s*(.*)$')
_IDENTITY_FIELD = re.compile(
    r"^\s*(?:[-*]\s+)?(?:基本信息|基础信息|基本资讯|档案|身份与外貌|身份|人物简介|简介|等级|种族)\s*[:：]\s*(.*)$"
)
_IDENTITY_TIER = re.compile(
    rf"(?:^|[|｜/／（(）)])\s*{_TIER_COMPARE_PREFIX}"
    rf"(?:第([一二三四五六七1-7])层级|(普通|优良|稀有|史诗|传说|神话)(?:层级|级))"
    rf"{_TIER_COMPARE_SUFFIX}"
)
_ABILITY_SECTION = re.compile(r"^\s*(?:#{1,6}\s+|[-*]\s+)?(?:技能|主动技能|被动技能|被动|装备|登神长阶|持有)(?:\s*[:：]|\s*$)")
_LEVEL_SUFFIX = re.compile(
    r"[（(]\s*(?:(?:具体等级|[^（）()\r\n/／]+[/／])\s*)?(?:Lv\.?\s*(\d+)|(\d+)\s*级)\s*[）)]"
    r"|[/／]\s*Lv\.?\s*(\d+)\b",
    re.I,
)
_EJS_TAG = re.compile(r"<%[\s\S]*?%>")

EVENT_RISK_PATTERNS = {
    "forced_victory": re.compile(r"强制(?:剧情)?胜利|必定胜利|自动获胜|必胜"),
    "forced_defeat": re.compile(r"强制(?:剧情)?(?:战败|失败)|必败|无法战胜|不可战胜"),
    "ignore_combat_result": re.compile(r"无视(?:实际)?战斗结果|无论(?:胜负|战斗结果)"),
    "irreversible_death": re.compile(r"不可逆.*死亡|彻底陨落|永久死亡|无法被复活|禁止复活"),
    "unconditional_resurrection": re.compile(r"无条件复活|立即在.*复活.*无法被阻止|绝对免疫.*禁止复活"),
    "unstoppable_railroad": re.compile(r"无法干预|强制推进|强制结束|本事件随即结束|直接进入.*结局"),
}


def guess_entry_type(comment: str) -> str:
    for tag in ("[角色]", "[角色］", "[事件]", "[扩展]", "[势力]", "[世界设定]", "[种族", "[地城"):
        if tag in comment:
            if "角色" in tag:
                return "角色"
            return tag.strip("[]［］")
    if "角色" in comment:
        return "角色"
    return "其他"


def extract_character_name(comment: str, parsed: dict[str, Any], content: str) -> str | None:
    prof_list = parsed.get("objects", {}).get("profile", [])
    for item in prof_list:
        if item.get("name") == "characterName" and isinstance(item.get("value"), str):
            return item["value"].strip()
    m = re.search(r"姓名\s*[:：]\s*([^\r\n]+)", content)
    if m:
        return m.group(1).strip()
    m2 = re.search(r"\[角色[］\]]\s*(?:\[[^\]]+\]\s*)*([^\(（\r\n]+)", comment)
    if m2:
        return m2.group(1).strip()
    return None


def _match_identity_tier(text: str) -> tuple[int, str] | None:
    if match := _IDENTITY_TIER.search(text):
        tier = (CHINESE_TIER_MAP.get(match[1]) or int(match[1])) if match[1] else QUALITY_TIER_MAP[match[2]]
        return tier, text[match.start():]
    return None


def parse_life_tier(value: object) -> int | None:
    if type(value) is int:
        return value if 1 <= value <= 7 else None
    if isinstance(value, str):
        if match := _TIER_VALUE.match(value):
            tail = value[match.end():].lstrip()
            if not tail.startswith(("以下", "以上", "以内", "以外", "及以下", "及以上")):
                return CHINESE_TIER_MAP.get(match[1]) or int(match[1])
        if match := _QUALITY_TIER_VALUE.match(value):
            tail = value[match.end():].lstrip()
            if not tail.startswith(("以下", "以上", "以内", "以外", "及以下", "及以上")):
                return QUALITY_TIER_MAP[match[1]]
    return None


def extract_life_tier_and_race(content: str) -> tuple[int | None, int | None, int | None, int, str | None]:
    tier: int | None = None
    level: int | None = None
    lore_max_tier: int | None = None
    has_seal_bg: int = 0
    race: str | None = None

    prose = _EJS_TAG.sub("\n", content)
    tier_line = ""
    in_abilities = False
    for line in prose.splitlines():
        if _ABILITY_SECTION.match(line):
            in_abilities = True
        if field := _TIER_FIELD.match(line):
            # 技能/装备块之后不再采信泛化的「层级:」行，避免误抓技能说明里的条件层级
            if in_abilities and not re.match(r'^\s*(?:[-*]\s+)?["\']?(?:初始)?生命层级["\']?\s*[:：]', line):
                continue
            if parsed := parse_life_tier(field[1]):
                tier = parsed
                tier_line = field[1]
                break
            if matched := _match_identity_tier(field[1]):
                tier, tier_line = matched
                break
    if tier is None:
        for literal in re.finditer(r'"tier"\s*:\s*"([^"\r\n]+)"', content):
            if tier := parse_life_tier(literal[1]):
                tier_line = literal[1]
                break
    if tier is None:
        for line in prose.splitlines():
            if _ABILITY_SECTION.match(line):
                break
            if (field := _IDENTITY_FIELD.match(line)) and (matched := _match_identity_tier(field[1])):
                tier, tier_line = matched
                break
    if match := _LEVEL_SUFFIX.search(tier_line):
        level = int(next(g for g in match.groups() if g is not None))

    # 识别封印/衰退/多阶段形态导致的背景最高位阶（如阿尔娜被封印前为第六/七层级）
    all_tiers = [
        CHINESE_TIER_MAP.get(x) or int(x)
        for x in re.findall(r"(?:提升为|则为|原为|曾(?:经)?(?:处于|是)|本源|恢复为)[^\r\n]{0,16}?第([一二三四五六七1-7])层级", content)
    ]
    if all_tiers:
        lore_max_tier = max([t for t in ([tier] + all_tiers) if t is not None])
    elif tier is not None:
        lore_max_tier = tier

    if re.search(r"封印|力量衰退|遭到.*限制|被诸神限制|等级-3|暂时失效", content):
        has_seal_bg = 1

    m_race = re.search(r"(?:种族|\"race\")\s*[:：]\s*\"?([^\"\r\n,]+)", content)
    if m_race:
        race = m_race.group(1).strip()
    return tier, level, lore_max_tier, has_seal_bg, race


def invoke_node_ejs_parser(entries: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    payload = json.dumps(
        {"entries": [{"uid": e["uid"], "content": e.get("content", "")} for e in entries]},
        ensure_ascii=False,
    )
    try:
        proc = subprocess.run(
            ["node", str(NODE_PARSER)],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            input=payload.encode("utf-8"),
            capture_output=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("本机未检测到 Node.js，请安装 Node.js LTS 并重新打开命定织谱后再执行 EJS 解析或体检。") from exc
    data = json.loads(proc.stdout.decode("utf-8"))
    return {int(r["uid"]): r for r in data.get("results", [])}


def infer_element_subtype(parsed: dict[str, Any], life_tier: int | None) -> str:
    for call in parsed.get("var_calls", []):
        if call.get("fn") == "setvar" and call.get("arg1_ident") == "elementObj":
            expr = str(call.get("path_expr") or "")
            for sub in ("神位", "法则", "权能", "要素"):
                if sub in expr:
                    return sub
    if life_tier is not None:
        if life_tier >= 7:
            return "神位"
        if life_tier == 6:
            return "法则"
        if life_tier == 5:
            return "权能"
        if life_tier == 4:
            return "要素"
    return "登神能力"


def _parse_yaml_tag_list(raw: str) -> list[str]:
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [p.strip().strip("\"'") for p in inner.split(",") if p.strip()]
    return [raw] if raw else []


def extract_prose_abilities(content: str) -> list[dict[str, Any]]:
    """对非 skillObj/gearObj 的纯文本/缩进 YAML 角色条目补充提取技能、装备与登神能力。"""
    results: list[dict[str, Any]] = []
    lines = content.splitlines()
    # 识别顶层或缩进块内的 技能: / 装备: / 登神长阶: / 法则: / 权能: / 要素: / 神位:
    sec_re = re.compile(r"^(\s*)(技能|装备|登神长阶|法则|权能|要素|神位)\s*[:：]\s*$")

    # 跳过资产/兵种内部（如 资产: 下的 沉岳连盾阵）避免与角色本体技能混淆
    i = 0
    while i < len(lines):
        m = sec_re.match(lines[i])
        if not m:
            i += 1
            continue
        base_indent = len(m.group(1))
        sec_title = m.group(2)
        # 若该节位于 `资产:` 下（前面有更浅缩进的 `资产:`），跳过
        is_under_assets = False
        for back in range(i - 1, -1, -1):
            bl = lines[back]
            if not bl.strip() or bl.lstrip().startswith("<%"):
                continue
            b_ind = len(bl) - len(bl.lstrip())
            if b_ind < base_indent:
                if re.match(r"^\s*资产\s*[:：]", bl):
                    is_under_assets = True
                break
        if is_under_assets:
            i += 1
            continue

        # 收集到同级或更浅非空非EJS行结束
        j = i + 1
        sec_lines: list[tuple[int, str]] = []
        while j < len(lines):
            ln = lines[j]
            if not ln.strip():
                sec_lines.append((999, ""))
                j += 1
                continue
            stripped_ln = ln.strip()
            if stripped_ln.startswith("<%") and stripped_ln.endswith("%>") and not stripped_ln.startswith(("<%=", "<%-")):
                j += 1
                continue
            if ln.lstrip().startswith("<%"):
                break
            ind = len(ln) - len(ln.lstrip())
            if ind <= base_indent:
                break
            sec_lines.append((ind, ln))
            j += 1

        if sec_title == "登神长阶":
            # 查找子层级 要素/权能/法则/神位 -> 再下一层能力名
            k = 0
            while k < len(sec_lines):
                ind_k, ln_k = sec_lines[k]
                sub_m = re.match(r"^\s*(要素|权能|法则|神位)\s*[:：]\s*$", ln_k)
                if sub_m:
                    sub_type = sub_m.group(1)
                    k += 1
                    while k < len(sec_lines):
                        ind_item, ln_item = sec_lines[k]
                        if not ln_item.strip():
                            k += 1
                            continue
                        if ind_item <= ind_k:
                            break
                        ab_m = re.match(r"^\s*([^:\r\n]+?)\s*[:：]\s*$", ln_item)
                        if ab_m:
                            ab_name = ab_m.group(1).strip()
                            effects: dict[str, Any] = {}
                            k += 1
                            while k < len(sec_lines):
                                ind_ef, ln_ef = sec_lines[k]
                                if not ln_ef.strip():
                                    k += 1
                                    continue
                                if ind_ef <= ind_item:
                                    break
                                ef_m = re.match(r"^\s*([^:\r\n]+?)\s*[:：]\s*(.+)$", ln_ef)
                                if ef_m:
                                    effects[ef_m.group(1).strip()] = ef_m.group(2).strip().strip('"')
                                k += 1
                            raw_block = json.dumps(effects, ensure_ascii=False)
                            results.append(
                                {
                                    "obj_kind": "prose_power",
                                    "power_subtype": sub_type,
                                    "ability_name": ab_name,
                                    "quality": None,
                                    "action_type": "主动" if sub_type == "权能" else None,
                                    "cost_text": None,
                                    "tags": [],
                                    "effects": effects,
                                    "description": "",
                                    "span_start": 0,
                                    "span_end": 0,
                                    "span_sha256": sha256_text(raw_block),
                                    "field_spans": {},
                                    "raw_json": {"prose_section": sub_type, "effects": effects},
                                }
                            )
                            continue
                        k += 1
                    continue
                k += 1
            i = j
            continue

        # 常规 `技能:` / `装备:` 块：找到首个实际缩进作为 item_indent
        item_indent = None
        for ind_l, ln_l in sec_lines:
            if ln_l.strip():
                item_indent = ind_l
                break
        if item_indent is None:
            i = j
            continue

        k = 0
        while k < len(sec_lines):
            ind_k, ln_k = sec_lines[k]
            if ind_k == item_indent and re.match(r"^\s*([^:\r\n]+?)\s*[:：]\s*$", ln_k):
                ab_name = ln_k.strip().rstrip(":：").strip()
                k += 1
                quality = None
                action_type = None
                cost_text = None
                tags: list[str] = []
                effects = {}
                desc = ""
                in_effects = False
                eff_indent = None
                while k < len(sec_lines):
                    ind_f, ln_f = sec_lines[k]
                    if not ln_f.strip():
                        k += 1
                        continue
                    if ind_f <= item_indent:
                        break
                    s_f = ln_f.strip()
                    if in_effects and eff_indent is not None and ind_f >= eff_indent:
                        ef_m = re.match(r"^([^:\r\n]+?)\s*[:：]\s*(.+)$", s_f)
                        if ef_m:
                            effects[ef_m.group(1).strip()] = ef_m.group(2).strip().strip('"')
                        k += 1
                        continue
                    in_effects = False
                    if re.match(r"^品质\s*[:：]", s_f):
                        quality = s_f.split(":", 1)[-1].split("：", 1)[-1].strip()
                    elif re.match(r"^类型\s*[:：]", s_f):
                        action_type = s_f.split(":", 1)[-1].split("：", 1)[-1].strip()
                    elif re.match(r"^消耗\s*[:：]", s_f):
                        cost_text = s_f.split(":", 1)[-1].split("：", 1)[-1].strip().strip('"')
                    elif re.match(r"^标签\s*[:：]", s_f):
                        tags = _parse_yaml_tag_list(s_f.split(":", 1)[-1].split("：", 1)[-1])
                    elif re.match(r"^描述\s*[:：]", s_f):
                        desc = s_f.split(":", 1)[-1].split("：", 1)[-1].strip().strip('"')
                    elif re.match(r"^效果\s*[:：]\s*$", s_f):
                        in_effects = True
                        # 下一非空行确定 eff_indent
                        for kk in range(k + 1, len(sec_lines)):
                            if sec_lines[kk][1].strip():
                                eff_indent = sec_lines[kk][0]
                                break
                    k += 1
                subtype = "gear" if sec_title == "装备" else (sec_title if sec_title in ("要素", "权能", "法则", "神位") else "skill")
                raw_block = json.dumps({"quality": quality, "type": action_type, "cost": cost_text, "effects": effects}, ensure_ascii=False)
                results.append(
                    {
                        "obj_kind": "prose_power",
                        "power_subtype": subtype,
                        "ability_name": ab_name,
                        "quality": quality,
                        "action_type": action_type,
                        "cost_text": cost_text,
                        "tags": tags,
                        "effects": effects,
                        "description": desc,
                        "span_start": 0,
                        "span_end": 0,
                        "span_sha256": sha256_text(raw_block),
                        "field_spans": {},
                        "raw_json": {"prose_section": sec_title, "effects": effects},
                    }
                )
                continue
            k += 1
        i = j
    return results


def scan_all(cfg: dict[str, Any] | None = None, db_path: Path | None = None) -> dict[str, Any]:
    """全量扫描实时世界书、canDLC、DLC 与角色档案并写入 SQLite 索引库。"""
    c = cfg or load_config()
    paths = get_source_paths(c)
    now = datetime.now(timezone.utc).isoformat()

    # 1. 更新规则基准快照
    baseline = extract_rules_baseline(c)

    # 合集和官书的 UID 各自编号，不能混在同一份工坊补丁基线中。
    dlc_path = paths.get("primary_dlc")
    use_dlc = dlc_path is not None and dlc_path.is_file()
    source_path = dlc_path if use_dlc else paths.get("official_worldbook")
    if source_path is None:
        raise ValueError("请先接入官方世界书或现装 DLC 合集。")
    dlc_data = read_worldbook(source_path)
    dlc_sha = sha256_file(source_path) if use_dlc else None
    if use_dlc:
        safe_write_json(DLC_RAW_SNAPSHOT_PATH, dlc_data)

    entries_dict = dlc_data.get("entries", {})
    elist = list(entries_dict.values()) if isinstance(entries_dict, dict) else list(entries_dict)

    # 3. 批量调用 Node acorn 静态解析全部条目
    parsed_by_uid = invoke_node_ejs_parser(elist)

    # 4. 统计工坊 key 碰撞与双源一致性
    identities = book_identities(elist, parsed_by_uid)

    conn = get_connection(db_path or DEFAULT_DB_PATH)
    try:
        # 记录只读数据源快照元信息
        for role, p_key in [
            ("official_worldbook", "official_worldbook"),
            ("candlc_framework", "candlc_framework"),
            ("primary_dlc", "primary_dlc"),
        ]:
            sp = paths.get(p_key)
            if sp is None or not sp.is_file():
                continue
            st = sp.stat()
            snap_file = str(DLC_RAW_SNAPSHOT_PATH if role == "primary_dlc" else PROJECT_ROOT / "data" / "snapshots" / "rules_baseline.json")
            conn.execute(
                """
                INSERT INTO snapshots (file_role, source_path, file_sha256, mtime_ns, protocol_version, snapshot_path, captured_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (role, str(sp), sha256_file(sp), st.st_mtime_ns, baseline["protocol_version"], snap_file, now),
            )

        # 清空旧索引重建（补丁与审查队列不受影响）
        conn.execute("DELETE FROM event_hooks")
        conn.execute("DELETE FROM abilities")
        conn.execute("DELETE FROM entries")
        conn.execute("DELETE FROM projects")

        project_stats: dict[str, dict[str, Any]] = {}
        syntax_errors: list[dict[str, Any]] = []
        collisions: list[dict[str, Any]] = []
        total_abilities = 0
        total_events = 0

        for e in elist:
            uid = int(e["uid"])
            comment = str(e.get("comment", ""))
            content = str(e.get("content", ""))
            ex = e.get("extra") or {}
            p = parsed_by_uid[uid]

            cw_pid = ex.get("cw_project_id")
            cw_pname = ex.get("cw_project_name_display")
            cw_ver = ex.get("cw_project_version")
            cw_rver = ex.get("cw_remote_version")
            cw_ekey = ex.get("cw_entry_key")

            cmeta_list = [m for m in p.get("workshop_metas", []) if not m.get("parse_error")]
            cmeta_key = cmeta_list[0].get("cw_entry_key") if cmeta_list else None

            provenance = identities[e["uid"]]
            if not use_dlc:
                provenance = "official_worldbook"
                proj_id, proj_name, is_local = "OFFICIAL_WORLDBOOK", "官方世界书", 0
            elif provenance == NATIVE:
                proj_id = "LOCAL_NATIVE"
                proj_name = "(本地自建角色/无工坊元数据)"
                is_local = 1
            elif provenance == VERIFIED:
                proj_id = str(cw_pid)
                proj_name = str(cw_pname or cw_pid)
                is_local = 0
            else:
                proj_id = "LOCAL_ORPHAN"
                proj_name = "(本地克隆派生/禁用工坊合并)"
                is_local = 1
                collisions.append(
                    {
                        "uid": uid,
                        "comment": comment,
                        "extra_cw_entry_key": cw_ekey,
                        "content_meta_key": cmeta_key,
                        "claimed_project": cw_pname,
                    }
                )

            entry_type = guess_entry_type(comment)
            char_name = extract_character_name(comment, p, content)
            life_tier, life_level, lore_max_tier, has_seal_bg, race = extract_life_tier_and_race(content)
            verified_key = cmeta_key if provenance == "verified_workshop" else "NO_VERIFIED_WS_KEY"
            composite_id = f"{proj_id}::{verified_key}::uid={uid}::{entry_type}::{char_name or '-'}"

            if proj_id not in project_stats:
                project_stats[proj_id] = {
                    "project_id": proj_id,
                    "display_name": proj_name,
                    "version": str(cw_ver or "-") if not is_local else "-",
                    "remote_version": str(cw_rver or "-") if not is_local else "-",
                    "entry_count": 0,
                    "enabled_count": 0,
                    "is_local": is_local,
                }
            project_stats[proj_id]["entry_count"] += 1
            if not e.get("disable", False):
                project_stats[proj_id]["enabled_count"] += 1

            objs = p.get("objects", {})
            has_skill = 1 if objs.get("skillObj") else 0
            has_gear = 1 if objs.get("gearObj") else 0
            has_elem = 1 if objs.get("elementObj") else 0
            has_patch = 1 if p.get("json_patches") else 0

            if not p.get("syntax_ok", True):
                syntax_errors.append({"uid": uid, "comment": comment, "error": p.get("syntax_error")})

            recursion_meta = {
                "excludeRecursion": bool(e.get("excludeRecursion", False)),
                "preventRecursion": bool(e.get("preventRecursion", False)),
                "delayUntilRecursion": bool(e.get("delayUntilRecursion", False)),
            }

            conn.execute(
                """
                INSERT INTO entries (
                    composite_id, uid, display_index, comment, disable, constant, keys_json,
                    order_num, position, recursion_json, project_id, cw_entry_key, content_meta_key,
                    provenance_status, entry_type, character_name, content_sha256, ejs_syntax_ok,
                    ejs_error, raw_len, has_skill_obj, has_gear_obj, has_element_obj, has_json_patch,
                    life_tier, life_level, lore_max_tier, has_seal_bg, race, raw_content,
                    macro_hazards_json, init_risks_json, event_blocks_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    composite_id,
                    uid,
                    e.get("displayIndex"),
                    comment,
                    1 if e.get("disable", False) else 0,
                    1 if e.get("constant", False) else 0,
                    json.dumps(e.get("key", []), ensure_ascii=False),
                    e.get("order"),
                    e.get("position"),
                    json.dumps(recursion_meta, ensure_ascii=False),
                    proj_id,
                    cw_ekey,
                    cmeta_key,
                    provenance,
                    entry_type,
                    char_name,
                    sha256_text(content),
                    1 if p.get("syntax_ok", True) else 0,
                    p.get("syntax_error"),
                    len(content),
                    has_skill,
                    has_gear,
                    has_elem,
                    has_patch,
                    life_tier,
                    life_level,
                    lore_max_tier,
                    has_seal_bg,
                    race,
                    content,
                    json.dumps(p.get("macro_hazards", []), ensure_ascii=False),
                    json.dumps(p.get("init_risks", []), ensure_ascii=False),
                    json.dumps(p.get("event_blocks", []), ensure_ascii=False),
                ),
            )

            # 写入能力库（skillObj / gearObj / elementObj）
            elem_subtype = infer_element_subtype(p, life_tier)
            for obj_kind in ("skillObj", "gearObj", "elementObj"):
                for item in objs.get(obj_kind, []):
                    ab_name = item["name"]
                    val = item.get("value")
                    val_dict = val if isinstance(val, dict) else {}
                    subtype = (
                        "skill"
                        if obj_kind == "skillObj"
                        else ("gear" if obj_kind == "gearObj" else (item.get("inferred_subtype") or elem_subtype))
                    )
                    effects = val_dict.get("效果")
                    if not isinstance(effects, dict):
                        # elementObj 常见结构直接平铺 "被动·..." / "主动·..." / "主动效果"
                        effects = {
                            k: v
                            for k, v in val_dict.items()
                            if k not in ("描述", "名称", "品质", "类型", "标签")
                        }
                    tags = val_dict.get("标签") if isinstance(val_dict.get("标签"), list) else []
                    ab_id = f"{uid}::{obj_kind}::{ab_name}"
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO abilities (
                            ability_id, composite_id, uid, character_name, obj_kind, power_subtype,
                            ability_name, quality, action_type, cost_text, tags_json, effects_json,
                            description, span_start, span_end, span_sha256, field_spans_json, raw_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ab_id,
                            composite_id,
                            uid,
                            char_name,
                            obj_kind,
                            subtype,
                            ab_name,
                            val_dict.get("品质"),
                            val_dict.get("类型"),
                            val_dict.get("消耗"),
                            json.dumps(tags, ensure_ascii=False),
                            json.dumps(effects, ensure_ascii=False),
                            str(val_dict.get("描述", "")),
                            item.get("prop_start"),
                            item.get("prop_end"),
                            item.get("span_sha256"),
                            json.dumps(item.get("field_spans", {}), ensure_ascii=False),
                            json.dumps(val_dict, ensure_ascii=False),
                        ),
                    )
                    total_abilities += 1

            # 若角色条目无 skillObj/gearObj，尝试静态抽取文本段落
            if not has_skill and not has_gear and entry_type == "角色":
                for pa in extract_prose_abilities(content):
                    ab_id = f"{uid}::prose::{pa['ability_name']}"
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO abilities (
                            ability_id, composite_id, uid, character_name, obj_kind, power_subtype,
                            ability_name, quality, action_type, cost_text, tags_json, effects_json,
                            description, span_start, span_end, span_sha256, field_spans_json, raw_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ab_id,
                            composite_id,
                            uid,
                            char_name,
                            pa["obj_kind"],
                            pa["power_subtype"],
                            pa["ability_name"],
                            pa["quality"],
                            pa["action_type"],
                            pa["cost_text"],
                            json.dumps(pa["tags"], ensure_ascii=False),
                            json.dumps(pa["effects"], ensure_ascii=False),
                            pa["description"],
                            pa["span_start"],
                            pa["span_end"],
                            pa["span_sha256"],
                            "{}",
                            json.dumps(pa["raw_json"], ensure_ascii=False),
                        ),
                    )
                    total_abilities += 1

            # 写入事件钩子与风险标记
            if entry_type == "事件" or has_patch:
                risk_flags = [
                    flag for flag, pat in EVENT_RISK_PATTERNS.items() if pat.search(content)
                ]
                hook_id = f"ev::{uid}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO event_hooks (
                        hook_id, composite_id, uid, event_name, patches_json, risk_flags_json, summary
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        hook_id,
                        composite_id,
                        uid,
                        comment,
                        json.dumps(p.get("json_patches", []), ensure_ascii=False),
                        json.dumps(risk_flags, ensure_ascii=False),
                        content[:300],
                    ),
                )
                total_events += 1

        for ps in project_stats.values():
            conn.execute(
                """
                INSERT INTO projects (project_id, display_name, version, remote_version, entry_count, enabled_count, is_local)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ps["project_id"],
                    ps["display_name"],
                    ps["version"],
                    ps["remote_version"],
                    ps["entry_count"],
                    ps["enabled_count"],
                    ps["is_local"],
                ),
            )

        conn.commit()
    finally:
        conn.close()

    return {
        "dlc_sha256": dlc_sha,
        "protocol_version": baseline["protocol_version"],
        "total_entries": len(elist),
        "total_projects": len(project_stats),
        "total_abilities": total_abilities,
        "total_events": total_events,
        "ejs_syntax_errors": syntax_errors,
        "collisions_isolated": collisions,
    }
