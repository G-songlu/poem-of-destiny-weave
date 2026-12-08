"""只读展开参考书，索引条目名称、关键字和指令目标。"""

from __future__ import annotations

import difflib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from src.core.safety import (
    entry_name,
    filesystem_path,
    get_source_paths,
    load_config,
    sha256_bytes,
)

from .directives import (
    _CATEGORY_TAGS,
    _GENERIC_KEYWORDS,
    _GENERIC_SUBCHAPTER_TITLES,
    _MODIFIER_TAGS,
    _SCOPE_TAGS,
    _norm_compare_key,
    _strip_author_note,
    parse_expansion_directives,
)
from .worldbook_entries import _clean_tag_token


# canDLC 核心协议条目分类锚点（核对真实 UID：109519/182309/583937/741753/26/567034/160142/398702/356501/371733/562969/516989/938089）
CANDLC_CORE_PROTOCOLS: dict[str, dict[str, Any]] = {
    "combat_protocol": {
        "label": "核心战斗协议",
        "known_uids": (109519, 182309, 567034, 938089),
        "title_tokens": ("战斗协议概览", "战斗协议", "战前资源推演", "战斗生产规则"),
    },
    "core_numbers": {
        "label": "核心数值表与状态规则",
        "known_uids": (741753, 356501, 371733),
        "title_tokens": ("核心数值表", "状态规则", "随机池"),
    },
    "quality_and_generation": {
        "label": "品质效果限定与技能装备生成规则",
        "known_uids": (583937, 160142, 398702, 516989, 562969),
        "title_tokens": (
            "品质效果限定",
            "技能装备道具生成规则",
            "技能装备道具与登神长阶效果多样化规则",
            "角色辅助指导",
            "登神长阶",
        ),
    },
    "heart_wall": {
        "label": "心之壁与思维链隔离协议",
        "known_uids": (23, 24, 25, 26, 27, 28),
        "title_tokens": ("心之壁", "思维链替换", "思维链替"),
    },
}


_ACU_ENTRY_RE = re.compile(r"^TavernDB-ACU-", re.IGNORECASE)
_DIVIDER_COMMENT_RE = re.compile(r"➡️.*(?:开始|结束|起|末)\s*$")


# ============================================================================
# 三、本机官方世界书 & canDLC 冲突扫描器 (`scan_expansion_conflicts`)
# ============================================================================


def _load_entries_from_source(
    source: Path | str | dict[str, Any] | Sequence[dict[str, Any]] | None,
    *,
    label: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """只读加载世界书条目（兼容路径、世界书 dict、骨架 dict 或条目列表）。"""
    if source is None:
        return [], {"label": label, "loaded": False, "path": None, "entry_count": 0, "sha256": None}

    if isinstance(source, (str, Path)):
        path = Path(source)
        fs_path = filesystem_path(path)
        if not fs_path.is_file():
            return [], {
                "label": label,
                "loaded": False,
                "path": str(path),
                "entry_count": 0,
                "sha256": None,
                "error": f"文件不存在：{path}",
            }
        raw_bytes = fs_path.read_bytes()
        data = json.loads(raw_bytes.decode("utf-8"))
        entries = list(_extract_raw_entries(data))
        return entries, {
            "label": label,
            "loaded": True,
            "path": str(path),
            "entry_count": len(entries),
            "sha256": sha256_bytes(raw_bytes),
        }

    if isinstance(source, dict):
        entries = list(_extract_raw_entries(source))
        return entries, {
            "label": label,
            "loaded": True,
            "path": "<memory:dict>",
            "entry_count": len(entries),
            "sha256": None,
        }

    if isinstance(source, Sequence):
        entries = [dict(row) for row in source if isinstance(row, dict)]
        return entries, {
            "label": label,
            "loaded": True,
            "path": "<memory:list>",
            "entry_count": len(entries),
            "sha256": None,
        }

    raise TypeError(f"无法识别的世界书来源类型：{type(source).__name__}")


def _extract_raw_entries(data: Any) -> list[dict[str, Any]]:
    """提取世界书中的原始条目列表（保留重复 UID 以便体检器检测）。"""
    if isinstance(data, dict):
        collection = data.get("entries")
        if isinstance(collection, dict):
            return [dict(v) for v in collection.values() if isinstance(v, dict)]
        if isinstance(collection, list):
            return [dict(v) for v in collection if isinstance(v, dict)]
    if isinstance(data, list):
        return [dict(v) for v in data if isinstance(v, dict)]
    return []


def _normalize_bound_worldbook_sources(
    raw_bound: Any,
    *,
    exclude_paths: set[Path] | None = None,
) -> list[tuple[str, Any, str]]:
    """将单个或多个第三方挂载世界书（Path / str / dict / list）展开为独立的 `(role_key, source, label)` 列表。"""
    if raw_bound is None:
        return []

    excluded = set(exclude_paths or ())
    seen_paths: set[Path] = set()
    used_roles: set[str] = set()
    results: list[tuple[str, Any, str]] = []
    loose_entry_rows: list[dict[str, Any]] = []

    def _unique_role(base_stem: str) -> str:
        clean_stem = str(base_stem or "").strip()
        base = f"bound_worldbook:{clean_stem}" if clean_stem else "bound_worldbook"
        cand = base
        idx = 2
        while cand in used_roles:
            cand = f"{base}#{idx}"
            idx += 1
        used_roles.add(cand)
        return cand

    def _add_path(p_val: str | Path, custom_name: str | None = None) -> None:
        path = Path(p_val)
        try:
            resolved = filesystem_path(path).resolve()
        except OSError:
            resolved = path
        if resolved in excluded or resolved in seen_paths:
            return
        seen_paths.add(resolved)
        stem = Path(custom_name).stem if custom_name else path.stem
        role_key = _unique_role(stem)
        label = f"挂载世界书（{stem}）" if stem else "挂载世界书"
        results.append((role_key, path, label))

    items: list[Any]
    if isinstance(raw_bound, (str, Path, dict)):
        items = [raw_bound]
    elif isinstance(raw_bound, Sequence):
        items = list(raw_bound)
    else:
        raise TypeError(f"无法识别的挂载世界书来源类型：{type(raw_bound).__name__}")

    for item in items:
        if item is None:
            continue
        if isinstance(item, (str, Path)):
            _add_path(item)
        elif isinstance(item, tuple) and len(item) == 2:
            name_or_role, src = item
            if isinstance(src, (str, Path)):
                _add_path(src, custom_name=str(name_or_role) if isinstance(name_or_role, str) else None)
            elif isinstance(src, (dict, Sequence)):
                stem = Path(str(name_or_role)).stem if isinstance(name_or_role, str) and name_or_role.strip() else ""
                role_key = _unique_role(stem)
                label = f"挂载世界书（{stem}）" if stem else "挂载世界书"
                results.append((role_key, src, label))
        elif isinstance(item, dict):
            if "entries" in item:
                book_name = str(item.get("name") or item.get("filename") or "").strip()
                stem = Path(book_name).stem if book_name else ""
                role_key = _unique_role(stem)
                label = f"挂载世界书（{stem}）" if stem else "挂载世界书"
                results.append((role_key, item, label))
            else:
                loose_entry_rows.append(item)

    if loose_entry_rows:
        role_key = _unique_role("")
        results.append((role_key, loose_entry_rows, "挂载世界书"))

    return results


def _resolve_reference_books(
    *,
    official_worldbook: Any = None,
    candlc_framework: Any = None,
    primary_dlc: Any = None,
    bound_worldbook: Any = None,
    config_path: Path | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    """只读解析基准世界书及全部第三方挂载世界书（显式传参优先，缺省时从 `config 目录中的 sources.toml` 自动定位）。"""
    cfg: dict[str, Any] | None = None
    source_paths: dict[str, Path] = {}
    if any(arg is None for arg in (official_worldbook, candlc_framework, primary_dlc)):
        try:
            cfg = load_config(config_path)
            source_paths = get_source_paths(cfg)
        except (OSError, ValueError, KeyError):
            cfg = None
            source_paths = {}

    inputs = {
        "official_worldbook": (
            official_worldbook if official_worldbook is not None else source_paths.get("official_worldbook"),
            "官方世界书",
        ),
        "candlc_framework": (
            candlc_framework if candlc_framework is not None else source_paths.get("candlc_framework"),
            "canDLC 战斗协议框架",
        ),
        "primary_dlc": (
            primary_dlc if primary_dlc is not None else source_paths.get("primary_dlc"),
            "本机现装 DLC 合集",
        ),
    }

    books: dict[str, list[dict[str, Any]]] = {}
    meta: dict[str, dict[str, Any]] = {}
    loaded_paths: set[Path] = set()
    for role, (src, label) in inputs.items():
        if isinstance(src, (str, Path)):
            try:
                loaded_paths.add(filesystem_path(Path(src)).resolve())
            except OSError:
                loaded_paths.add(Path(src))
        entries, info = _load_entries_from_source(src, label=label)
        books[role] = entries
        meta[role] = info

    effective_bound = bound_worldbook
    if effective_bound is None and cfg is not None:
        try:
            from src.core.worldbook_discovery import attached_content_paths

            effective_bound = list(attached_content_paths(cfg))
        except (OSError, ValueError, KeyError):
            effective_bound = []

    for role_key, src, label in _normalize_bound_worldbook_sources(effective_bound, exclude_paths=loaded_paths):
        entries, info = _load_entries_from_source(src, label=label)
        books[role_key] = entries
        meta[role_key] = info

    return books, meta


def _is_noise_reference_entry(comment: str) -> bool:
    return bool(_ACU_ENTRY_RE.match(comment.strip()) or _DIVIDER_COMMENT_RE.search(comment))


def _extract_entry_descriptor(entry: dict[str, Any], source_book: str) -> dict[str, Any]:
    comment = str(entry.get("comment") or "").strip()
    parsed = parse_expansion_directives(comment)
    base_title = _strip_author_note(parsed["tail_title"])
    raw_keys = entry.get("key") if isinstance(entry.get("key"), list) else []
    clean_keys = [str(k).strip() for k in raw_keys if isinstance(k, str) and str(k).strip()]
    specific_keys = [k for k in clean_keys if len(k) >= 2 and k not in _GENERIC_KEYWORDS]

    # 收集可被 [>目标] / [!目标] 命中的目标别名：
    # - real_directive_tags：仅收录原件上真实存在的方括号标签、真实基名与完整原 comment，
    #   绝不包含代码拼接的 `分类-基名` / `扩展名-基名` 合成别名；
    # - target_names：在 real_directive_tags 基础上保留宽容查重/冲突扫描别名。
    target_names: set[str] = set()
    real_directive_tags: set[str] = set()
    group_brackets: list[str] = []
    for br in parsed["all_brackets"]:
        if not br or br[0] in ("!", "！", ">", "＞", "<", "＜"):
            continue
        if br in _SCOPE_TAGS or br in _CATEGORY_TAGS or br in _MODIFIER_TAGS:
            continue
        group_brackets.append(br)
        target_names.add(br)
        real_directive_tags.add(br)

    if comment:
        real_directive_tags.add(comment)

    if base_title:
        target_names.add(base_title)
        real_directive_tags.add(base_title)
        if parsed["category"] and parsed["category"] != "扩展":
            target_names.add(f"{parsed['category']}-{base_title}")
        if parsed["expansion_name"]:
            target_names.add(parsed["expansion_name"])
            target_names.add(f"{parsed['expansion_name']}-{base_title}")

    # 剥离如 `精灵王庭-卢泰西亚` 的前缀实体与末段实体
    entity_prefix = ""
    if "-" in base_title:
        head, _ = base_title.split("-", 1)
        if len(head.strip()) >= 2:
            entity_prefix = head.strip()

    return {
        "source_book": source_book,
        "uid": entry.get("uid"),
        "comment": comment,
        "parsed": parsed,
        "category": parsed["category"],
        "expansion_name": parsed["expansion_name"],
        "group_brackets": group_brackets,
        "tail_title": parsed["tail_title"],
        "base_title": base_title,
        "entity_prefix": entity_prefix,
        "target_names": target_names,
        "real_directive_tags": real_directive_tags,
        "keys": clean_keys,
        "specific_keys": specific_keys,
        "disable": bool(entry.get("disable", False)),
        "constant": bool(entry.get("constant", False)),
        "order": entry.get("order"),
        "position": entry.get("position"),
        "depth": entry.get("depth"),
        "is_noise": _is_noise_reference_entry(comment),
        "raw": entry,
    }


def _build_reference_index(
    books: dict[str, list[dict[str, Any]]],
    *,
    self_expansion_name: str = "",
) -> dict[str, Any]:
    descriptors: list[dict[str, Any]] = []
    by_exact_target: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_real_directive: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_norm_target: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_base_title: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    installed_counterparts: list[dict[str, Any]] = []
    target_catalog: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for book_role, entries in books.items():
        for entry in entries:
            desc = _extract_entry_descriptor(entry, book_role)
            if desc["is_noise"]:
                continue
            if (
                (
                    book_role == "primary_dlc"
                    or book_role == "bound_worldbook"
                    or book_role.startswith("bound_worldbook:")
                )
                and self_expansion_name
                and (
                    (desc["expansion_name"] and desc["expansion_name"] == self_expansion_name)
                    or self_expansion_name in desc["parsed"]["require_targets"]
                )
            ):
                installed_counterparts.append(
                    {
                        "source_book": book_role,
                        "uid": desc["uid"],
                        "comment": desc["comment"],
                        "order": desc["order"],
                        "disable": desc["disable"],
                    }
                )
                continue

            descriptors.append(desc)
            for name in desc["target_names"]:
                by_exact_target[name].append(desc)
                by_norm_target[_norm_compare_key(name)].append(desc)
                target_catalog[name].append(desc)
            for real_tag in desc["real_directive_tags"]:
                by_real_directive[real_tag].append(desc)
            if desc["base_title"]:
                by_base_title[desc["base_title"]].append(desc)
            for grp in desc["group_brackets"]:
                by_group[grp].append(desc)

    return {
        "descriptors": descriptors,
        "by_exact_target": by_exact_target,
        "by_real_directive": by_real_directive,
        "by_norm_target": by_norm_target,
        "by_base_title": by_base_title,
        "by_group": by_group,
        "target_catalog": target_catalog,
        "installed_counterparts": installed_counterparts,
    }


def _match_directive_target(target: str, index: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    """按精确标签 -> 归一化标签 -> 分类前缀容错查找目标条目。"""
    clean = _clean_tag_token(target, strip_prefixes="!！>＞<＜")
    if not clean:
        return [], "empty"
    if clean in index["by_exact_target"]:
        return _dedupe_descriptors(index["by_exact_target"][clean]), "exact"
    norm = _norm_compare_key(clean)
    if norm and norm in index["by_norm_target"]:
        return _dedupe_descriptors(index["by_norm_target"][norm]), "normalized"
    # 支持如 `种族-精灵` 匹配 `[本体][种族][智慧生物]精灵`（已在 target_names 中覆盖）或剥离前缀匹配
    if "-" in clean:
        prefix, rest = clean.split("-", 1)
        if prefix in _CATEGORY_TAGS and rest in index["by_base_title"]:
            hits = [d for d in index["by_base_title"][rest] if d["category"] == prefix]
            if hits:
                return _dedupe_descriptors(hits), "category_title"
    return [], "unresolved"


def _dedupe_descriptors(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        key = (row["source_book"], str(row["uid"]))
        if key not in seen:
            seen.add(key)
            out.append(row)
    return out


def _suggest_similar_targets(target: str, index: dict[str, Any], *, limit: int = 5) -> list[dict[str, Any]]:
    """当 `[!...]` 或 `[>...]` 目标未命中时，给出最相近的真实条目名与 UID 候选。"""
    clean = _clean_tag_token(target, strip_prefixes="!！>＞<＜")
    if not clean:
        return []
    scored: list[tuple[float, str, list[dict[str, Any]]]] = []
    clean_norm = _norm_compare_key(clean)

    for cand_name, descs in index["target_catalog"].items():
        if len(cand_name) < 2 or cand_name in _GENERIC_SUBCHAPTER_TITLES:
            continue
        cand_norm = _norm_compare_key(cand_name)
        if not cand_norm:
            continue
        ratio = difflib.SequenceMatcher(None, clean_norm, cand_norm).ratio()
        if clean_norm in cand_norm or cand_norm in clean_norm:
            ratio = max(ratio, min(0.95, 0.55 + 0.4 * (min(len(clean_norm), len(cand_norm)) / max(len(clean_norm), len(cand_norm)))))
        if ratio >= 0.42:
            scored.append((ratio, cand_name, _dedupe_descriptors(descs)))

    scored.sort(key=lambda item: (-item[0], -len(item[2]), item[1]))
    suggestions: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for score, cand_name, descs in scored:
        if cand_name in seen_names:
            continue
        seen_names.add(cand_name)
        suggestions.append(
            {
                "target_name": cand_name,
                "score": round(score, 3),
                "match_count": len(descs),
                "source_books": sorted({d["source_book"] for d in descs}),
                "sample_uids": [d["uid"] for d in descs[:6]],
                "sample_comment": descs[0]["comment"],
            }
        )
        if len(suggestions) >= limit:
            break
    return suggestions


def _infer_pack_expansion_name(entries: Sequence[dict[str, Any]], fallback: str = "") -> str:
    counts: Counter[str] = Counter()
    for entry in entries:
        parsed = parse_expansion_directives(str(entry.get("comment") or ""))
        if parsed["is_enable_replace"] and parsed["expansion_name"]:
            return parsed["expansion_name"]
        if parsed["category"] == "扩展" and parsed["expansion_name"]:
            counts[parsed["expansion_name"]] += 1
    if counts:
        return counts.most_common(1)[0][0]
    return _clean_tag_token(fallback)


def _recommended_tag_for_official_desc(desc: dict[str, Any]) -> str:
    """为被隐性碰撞的官方条目推断最贴合社区惯例的 `[>目标]` 名称。"""
    # 若属于官方多条目势力/区域群组（如 `[本体][势力][精灵王庭]*`、`[DLC][扩展][无尽地城扩展]*`），优先取群组名
    if desc["category"] in ("势力", "扩展") and desc["group_brackets"]:
        return desc["group_brackets"][0]
    if desc["category"] == "种族" and desc["base_title"]:
        return f"种族-{desc['base_title']}"
    if desc["base_title"]:
        return desc["base_title"]
    if desc["group_brackets"]:
        return desc["group_brackets"][0]
    return entry_name(desc["comment"]) or str(desc["uid"])
