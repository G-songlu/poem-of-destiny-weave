"""官方离线开局目录与现装世界书的事件支撑匹配。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.domain.dossier.dossier_store import iter_dossiers
from src.domain.dossier.dossier_workflow import _catalog_kind
from src.domain.dossier.dossier_worldbook import current_source_books
from src.domain.knowledge_base import SOURCE_LABELS, _worldbook_rows
from src.core.safety import filesystem_path, get_source_paths, load_config

CATALOG_FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "official_custom_start_catalog.json"
_EVENT_COMMENT_RE = re.compile(r"\[(?:事件|事件链)\]")
_ROLE_COMMENT_RE = re.compile(r"\[角色\]")
_SEPARATOR_COMMENT_RE = re.compile(r"➡️|开始$|结束$")


# 经核验的官方开局 -> 本机真实世界书/DLC 专属玩法扩展或事件链核验规则
# 仅当目标规则所指条目在当前本机真实存在且未禁用时，才判定为命中；绝不凭印象虚报。
_VERIFIED_EVENT_SUPPORT_RULES: dict[str, list[dict[str, Any]]] = {
    "边陲之国": [
        {"role": "official_worldbook", "uids": {470, 471, 481}, "title_all": ("[边陲之国]",)},
    ],
    "圣战契约": [
        {"role": "official_worldbook", "uids": {541, 542}, "title_all": ("【血姬】",), "title_any": ("入口", "本体")},
    ],
    "踏星仪式": [
        {"role": "primary_dlc", "uids": {634183, 463716, 41666, 242806}, "title_all": ("[学院扩展]",), "title_any": ("入学分院", "雾晶学院", "学生证", "学院触发器")},
    ],
    "时钟塔学院": [
        {"role": "primary_dlc", "uids": {723565, 634183, 41666, 242806}, "title_all": ("[学院扩展]",), "title_any": ("时钟塔", "入学分院", "学生证", "学院触发器")},
    ],
    "无尽之雨和无尽之旅": [
        {"role": "primary_dlc", "uids": {638177, 929975, 501855, 114536}, "title_all": ("[冒险者扩展]",), "title_any": ("无尽地城-事件入口", "无尽地城-总览", "冒险者公会", "冒险者核心规则")},
    ],
    "历史的尘埃": [
        {"role": "primary_dlc", "uids": {638177, 929975, 116165}, "title_all": ("[冒险者扩展]",), "title_any": ("无尽地城-事件入口", "无尽地城-总览", "无尽树海-无尽地城")},
    ],
    "圣杯战争": [
        {"role": "primary_dlc", "uids": {417253, 18974, 779615}, "title_all": ("[圣灵教会扩展]",), "title_any": ("圣杯战争", "英灵召唤")},
    ],
    "小店主": [
        {"role": "primary_dlc", "uids": {769167, 956370, 277736}, "title_all": ("[酒馆扩展]",), "title_any": ("产业扩展", "经营与产权", "入口引导")},
    ],
    "庄园领主": [
        {"role": "primary_dlc", "uids": {812705, 23609, 979474}, "title_all": ("[领地扩展]",), "title_any": ("核心基准", "建设、资源点", "治理、人事")},
    ],
    "曾为西境歌者": [
        {"role": "primary_dlc", "uids": {812705, 979474, 551622}, "title_all": ("[领地扩展]",), "title_any": ("核心基准", "治理、人事", "规模晋升")},
    ],
}


@lru_cache(maxsize=2)
def _load_static_catalog_fixture() -> dict[str, Any]:
    raw = filesystem_path(CATALOG_FIXTURE_PATH).read_text(encoding="utf-8")
    return json.loads(raw)


def _scan_enabled_worldbook_entries(
    *,
    source_dlc_path: Path | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """只读收集官方世界书与现装 DLC 中已启用条目元数据（缺源时安全降级）。"""
    buckets: dict[str, list[dict[str, Any]]] = {"official_worldbook": [], "primary_dlc": []}
    config = None
    paths: dict[str, Path] = {}
    try:
        config = load_config()
        paths = get_source_paths(config)
    except (OSError, ValueError, KeyError):
        config = None
        paths = {}

    books: list[tuple[str, Path, bool]] = []
    if source_dlc_path is not None:
        if filesystem_path(source_dlc_path).is_file():
            books.append(("primary_dlc", source_dlc_path, False))
        # 若有本机官方世界书，仍只读补充官方世界书侧校验
        if (official := paths.get("official_worldbook")) and filesystem_path(official).is_file():
            books.append(("official_worldbook", official, False))
    elif config is not None:
        for role in ("official_worldbook", "primary_dlc"):
            for path in current_source_books(role, None, config, None):
                if filesystem_path(path).is_file():
                    books.append((role, path, path != paths.get(role)))

    for role, path, use_file in books:
        try:
            rows = _worldbook_rows(path)
        except (OSError, ValueError):
            continue
        prefix = f"{role}:file:{path.name}" if use_file else role
        source_label = f"{SOURCE_LABELS.get(role, role)} · {path.stem}"
        for idx, item in enumerate(rows):
            if not isinstance(item, dict) or item.get("disable"):
                continue
            uid = item.get("uid", idx)
            if not isinstance(uid, (int, str)):
                continue
            uid_int = int(uid) if str(uid).isdigit() else None
            comment = str(item.get("comment") or item.get("name") or "").strip()
            if not comment or _SEPARATOR_COMMENT_RE.search(comment):
                continue
            keys = [
                str(k).strip()
                for field in ("key", "keysecondary")
                for k in (item.get(field) or [])
                if str(k).strip()
            ]
            buckets[role].append(
                {
                    "role": role,
                    "uid": uid_int,
                    "title": comment,
                    "keys": keys,
                    "sourceLabel": source_label,
                    "sourceRef": f"{prefix}:uid:{uid}",
                    "kind": role,
                }
            )
    return buckets


def _scan_dossier_events(dossiers_dir: Path | None) -> list[dict[str, Any]]:
    if dossiers_dir is None or not filesystem_path(dossiers_dir).exists():
        return []
    out: list[dict[str, Any]] = []
    for dossier in iter_dossiers(dossiers_dir=dossiers_dir):
        for branch_id, direction in [("main", dossier), *(dossier.get("branches") or {}).items()]:
            if _catalog_kind(direction) != "event":
                continue
            graph = direction.get("event_graph") if isinstance(direction.get("event_graph"), dict) else {}
            title = str(graph.get("title") or dossier.get("name") or "").strip()
            comment = str((direction.get("worldbook_fields") or {}).get("comment") or graph.get("comment") or title)
            keys = [str(k).strip() for k in (graph.get("keys") or []) if str(k).strip()]
            out.append(
                {
                    "title": title or comment,
                    "comment": comment,
                    "keys": keys,
                    "uid": None,
                    "sourceLabel": "自建事件档案",
                    "sourceRef": f"dossier:{dossier['dossier_id']}:{branch_id}",
                    "kind": "dossier",
                }
            )
    return out


def _match_background_event_support(
    bg_name: str,
    wb_buckets: dict[str, list[dict[str, Any]]],
    dossier_events: list[dict[str, Any]],
) -> dict[str, Any]:
    matched: list[dict[str, Any]] = []
    seen_refs: set[str] = set()

    def add_match(entry: dict[str, Any]) -> None:
        ref = entry["sourceRef"]
        if ref in seen_refs:
            return
        seen_refs.add(ref)
        matched.append(
            {
                "title": entry["title"],
                "uid": entry.get("uid"),
                "sourceLabel": entry["sourceLabel"],
                "sourceRef": ref,
                "kind": entry["kind"],
            }
        )

    # 1. 显式核验映射表（必须命中当前本机真实存在的未禁用条目）
    for rule in _VERIFIED_EVENT_SUPPORT_RULES.get(bg_name, ()):
        role = rule["role"]
        target_uids = rule.get("uids") or set()
        title_all = rule.get("title_all") or ()
        title_any = rule.get("title_any") or ()
        candidates = wb_buckets.get(role) or []
        uid_hits = [e for e in candidates if e.get("uid") in target_uids]
        if uid_hits:
            for e in uid_hits:
                add_match(e)
        else:
            # 兜底：若未来工坊更新导致 UID 变动，按严格标题特征核验
            for e in candidates:
                t = e["title"]
                if all(tok in t for tok in title_all) and (not title_any or any(tok in t for tok in title_any)):
                    add_match(e)

    # 2. 动态识别已启用的专属 [事件] 条目（标题明确点名该开局）
    if len(bg_name) >= 3 and bg_name not in {"日常"}:
        for role in ("official_worldbook", "primary_dlc"):
            for e in wb_buckets.get(role) or []:
                if _EVENT_COMMENT_RE.search(e["title"]) and bg_name in e["title"]:
                    add_match(e)

    # 3. 动态识别创作台自建事件档案
    if len(bg_name) >= 2 and bg_name not in {"日常"}:
        for de in dossier_events:
            haystack = " ".join([de["title"], de["comment"], *de["keys"]])
            if bg_name in haystack:
                add_match(de)

    # 限制前端展示列表长度但保留完整计数语义
    total_hits = len(matched)
    if total_hits > 0:
        kinds = {m["kind"] for m in matched}
        parts = []
        if "official_worldbook" in kinds:
            parts.append("官方世界书")
        if "primary_dlc" in kinds:
            parts.append("现装 DLC")
        if "dossier" in kinds:
            parts.append("自建事件档案")
        note = f"已核验命中 {' / '.join(parts)} 共 {total_hits} 条相关事件或玩法扩展条目。"
        return {
            "status": "supported",
            "matchedEvents": matched[:8],
            "note": note,
        }
    return {
        "status": "bare_hook",
        "matchedEvents": [],
        "note": "仅提供开场剧情钩子，当前世界书/DLC 暂无专属后续事件链；可在命定织谱补充前中期主线骨架或一键派生关联事件。",
    }


def load_official_catalog(
    *,
    dossiers_dir: Path | None = None,
    source_dlc_path: Path | None = None,
) -> dict[str, Any]:
    """离线读取官方 custom_start v1.2.2 目录，并结合本机真实世界书/DLC/自建事件实时标注事件支撑度。"""
    fixture = deepcopy(_load_static_catalog_fixture())
    wb_buckets = _scan_enabled_worldbook_entries(source_dlc_path=source_dlc_path)
    dossier_events = _scan_dossier_events(dossiers_dir)

    categories = list(fixture.get("categories") or [])
    category_counts = {cat: 0 for cat in categories}
    support_counts = {"supported": 0, "bare_hook": 0}

    backgrounds: list[dict[str, Any]] = []
    for raw_bg in fixture.get("backgrounds") or []:
        cat = str(raw_bg.get("category") or "")
        if cat in category_counts:
            category_counts[cat] += 1
        support = _match_background_event_support(str(raw_bg.get("name") or ""), wb_buckets, dossier_events)
        support_counts[support["status"]] += 1
        backgrounds.append({**raw_bg, "eventSupport": support})

    return {
        "sourceVersion": fixture["sourceVersion"],
        "sourceNote": fixture["sourceNote"],
        "total": len(backgrounds),
        "categories": categories,
        "categoryCounts": category_counts,
        "supportCounts": support_counts,
        "genders": fixture["genders"],
        "talentLevels": fixture["talentLevels"],
        "rarityMap": fixture["rarityMap"],
        "raceCosts": fixture["raceCosts"],
        "identityCosts": fixture["identityCosts"],
        "startLocations": fixture["startLocations"],
        "backgrounds": backgrounds,
    }
