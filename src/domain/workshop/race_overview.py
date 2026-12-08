"""只读加载投稿基线，按官方 uid=89 的格式生成与检查种族概览。"""

from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.core.safety import (
    filesystem_path,
    get_source_paths,
    load_config,
    resolve_local_path,
    sha256_text,
)
from src.protocol.rules_baseline import (
    _ROLES,
    _build_baseline,
    _file_stamp, _read_source, _source_paths,
)

from .submission_entries import _EJS_BLOCK_RE


# 依据官方世界书 uid=89 与社区种族条目核对的默认格式规范（当外部原件不可用时回退）
_FALLBACK_RACE_OVERVIEW_SPEC = {
    "uid": 89,
    "comment": "[本体][种族]种族概览",
    "header": "# 主要种族与生物:",
    "indent": "  - ",
    "colon": ": ",
    "delimiter": " | ",
    "known_field_labels": ["特质", "居所", "社会", "弱点", "定位", "习性", "示例", "分类"],
    "existing_races": [
        "人类", "兽族", "精灵", "翼民", "矮人", "半身人", "人鱼", "北境龙裔",
        "血族", "光翅妖精", "构装体", "魔造生物", "元素生物", "植物生物",
        "不定形生物", "不死生物", "能量生物", "霜巨人", "亚龙", "巨龙",
        "魔物", "独特魔物", "异域生物", "古龙", "神明",
        "半巨人", "黑角民", "边境精灵", "眷蕊精灵", "木灵", "羽民",
        "东方龙裔", "汐海妖精", "花灵", "英灵", "诗灵", "泰坦人族", "奶龙",
    ],
    "sample_lines": [
        "  - 人类: 寿命~70年 | 特质: 适应性强 | 社会: 分布最广，结构多样",
        "  - 精灵: 寿命~1000年 | 特质: 尖耳修长，魔力亲和极高，分高等/木/黑暗精灵等主要支系 | 居所: 精灵王庭(卢森提亚)",
        "  - 翼民: 寿命~200年 | 特质: 有翼，辉煌女神虔诚信徒 | 居所: 神迹山脉翼民圣国梵尼亚",
    ],
}


_DESTINY_WI_VAR_RE = re.compile(r"<%[-=]\s*destinyWiVar\(\s*['\"]([^'\"]+)['\"]\s*\)\s*%>")
_SETVAR_RACE_RE = re.compile(r"\{\{setvar::([^:{}]+)::([\s\S]*?)\}\}")

_RACE_FIELD_ORDER = (
    ("traits", "特质"),
    ("habitat", "居所"),
    ("society", "社会"),
    ("weakness", "弱点"),
    ("positioning", "定位"),
    ("habit", "习性"),
    ("examples", "示例"),
)
_LIFESPAN_PREFIX_SKIP = (
    "寿命", "永生", "极长寿", "与世界同寿", "永恒", "随", "现界", "无限", "不定", "不明", "分类:", "分类："
)


def _read_worldbook_entries(path: Path) -> list[dict[str, Any]]:
    from src.core.worldbook_discovery import read_worldbook
    raw = read_worldbook(path)
    entries = raw.get("entries", {}) if isinstance(raw, dict) else {}
    rows = list(entries.values()) if isinstance(entries, dict) else list(entries)
    return [row for row in rows if isinstance(row, dict)]


def _resolve_official_worldbook_path(
    official_worldbook_path: str | Path | None = None,
    config: dict[str, Any] | None = None,
) -> Path | None:
    if official_worldbook_path is not None:
        candidate = resolve_local_path(official_worldbook_path)
        return candidate if filesystem_path(candidate).is_file() else None
    try:
        cfg = config if config is not None else load_config()
        paths = get_source_paths(cfg)
        candidate = paths.get("official_worldbook")
        if candidate is not None and filesystem_path(candidate).is_file():
            return candidate
    except (OSError, ValueError, KeyError):
        return None
    return None


def _load_readonly_baseline(
    *,
    baseline: dict[str, Any] | None = None,
    official_worldbook_path: str | Path | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """纯只读加载战斗协议基线，绝不向 `data/` 写入或覆盖快照。"""
    if isinstance(baseline, dict) and baseline.get("quality_limits"):
        return baseline

    try:
        cfg = config if config is not None else load_config()
        if official_worldbook_path is not None:
            cfg = {**cfg, "sources": {**cfg["sources"], "official_worldbook": str(resolve_local_path(official_worldbook_path))}}
        paths, _, configured = _source_paths(cfg, {})
        books, checked = {}, {}
        for role in _ROLES:
            if (path := paths.get(role)) and filesystem_path(path).is_file():
                books[role], checked[role] = _read_source(path, _file_stamp(path))
        if books:
            return _build_baseline(books, checked, configured)
    except (OSError, ValueError, KeyError):
        return None
    return None


def parse_race_overview_spec(
    official_worldbook_path: str | Path | None = None,
    *,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """只读解析官方世界书 `uid=89`《种族概览》的实际排版格式与现有种族名录。"""
    path = _resolve_official_worldbook_path(official_worldbook_path, config=config)
    if path is None:
        return {
            **deepcopy(_FALLBACK_RACE_OVERVIEW_SPEC),
            "source_mode": "fallback",
            "source_path": None,
            "sha256": None,
        }

    try:
        rows = _read_worldbook_entries(path)
    except (OSError, ValueError):
        return {
            **deepcopy(_FALLBACK_RACE_OVERVIEW_SPEC),
            "source_mode": "fallback",
            "source_path": str(path),
            "sha256": None,
        }

    entry_89 = next((row for row in rows if str(row.get("uid")) == "89"), None)
    if entry_89 is None or not isinstance(entry_89.get("content"), str):
        return {
            **deepcopy(_FALLBACK_RACE_OVERVIEW_SPEC),
            "source_mode": "fallback",
            "source_path": str(path),
            "sha256": None,
        }

    content = entry_89["content"]
    lines = content.splitlines()
    header = next((line.strip() for line in lines if line.strip().startswith("#")), "# 主要种族与生物:")

    indent = "  - "
    existing_races: list[str] = []
    seen_races: set[str] = set()
    known_labels: list[str] = []
    seen_labels: set[str] = set()
    sample_lines: list[str] = []

    item_re = re.compile(r"^(?P<indent>[ \t]*-\s+)(?P<name>[^:\r\n|]+?)(?P<colon>:\s*)(?P<rest>.*)$")

    for line in lines:
        match = item_re.match(line)
        if not match:
            continue
        raw_name = match.group("name").strip()
        if raw_name.startswith("主流物种"):
            continue
        if not sample_lines:
            indent = match.group("indent")
        clean_rest = _DESTINY_WI_VAR_RE.sub("", match.group("rest")).strip()
        clean_line = f"{match.group('indent')}{raw_name}: {clean_rest}"

        base_race = re.split(r"[（(]", raw_name, maxsplit=1)[0].strip()
        if base_race and base_race not in seen_races:
            seen_races.add(base_race)
            existing_races.append(base_race)

        # 提取行尾挂载的 destinyWiVar('种族名') 社区种族
        for dyn_name in _DESTINY_WI_VAR_RE.findall(match.group("rest")):
            dn = dyn_name.strip()
            if dn and dn not in seen_races:
                seen_races.add(dn)
                existing_races.append(dn)

        # 提取竖线分隔的真实字段标签（特质/居所/社会/弱点/定位/习性/示例）
        segments = [seg.strip() for seg in clean_rest.split("|") if seg.strip()]
        for seg in segments[1:]:
            lbl_match = re.match(r"^([\u4e00-\u9fffA-Za-z0-9_]{1,12})\s*[:：]", seg)
            if lbl_match:
                lbl = lbl_match.group(1)
                if lbl not in seen_labels:
                    seen_labels.add(lbl)
                    known_labels.append(lbl)

        if " | " in clean_line and len(sample_lines) < 5:
            sample_lines.append(clean_line)

    if not known_labels:
        known_labels = list(_FALLBACK_RACE_OVERVIEW_SPEC["known_field_labels"])
    if "分类" not in known_labels:
        known_labels.append("分类")

    return {
        "uid": 89,
        "comment": str(entry_89.get("comment") or "[本体][种族]种族概览"),
        "header": header,
        "indent": indent,
        "colon": ": ",
        "delimiter": " | ",
        "known_field_labels": known_labels,
        "existing_races": existing_races,
        "sample_lines": sample_lines or list(_FALLBACK_RACE_OVERVIEW_SPEC["sample_lines"]),
        "source_mode": "official_worldbook",
        "source_path": str(path),
        "sha256": sha256_text(content),
    }


def _extract_race_overview_from_content(content: str, race_name: str) -> dict[str, str]:
    """从种族条目正文的 `{{setvar::...}}` 或 YAML 概述中只读提取概览字段。"""
    extracted: dict[str, str] = {}
    for var_name, var_val in _SETVAR_RACE_RE.findall(content):
        candidate = var_val.strip()
        if not candidate:
            continue
        for line in candidate.splitlines():
            stripped = line.strip()
            if stripped.startswith("- "):
                if not race_name or race_name in stripped or var_name.strip() == race_name:
                    extracted["overview_line"] = line.rstrip()
                    return extracted

    prose = _EJS_BLOCK_RE.sub("\n", content)
    field_patterns = {
        "lifespan": re.compile(r"^\s*(?:平均)?寿命\s*[:：]\s*(.+)$", re.M),
        "traits": re.compile(r"^\s*(?:特质|核心特质|体质)\s*[:：]\s*(.+)$", re.M),
        "habitat": re.compile(r"^\s*(?:居所|栖息地|分布)\s*[:：]\s*(.+)$", re.M),
        "society": re.compile(r"^\s*(?:社会|社会制度|社会结构)\s*[:：]\s*(.+)$", re.M),
        "weakness": re.compile(r"^\s*(?:弱点|禁忌)\s*[:：]\s*(.+)$", re.M),
    }
    for key, pat in field_patterns.items():
        m = pat.search(prose)
        if m:
            val = m.group(1).strip().strip("\"'")
            if val and not val.endswith(":"):
                extracted[key] = val[:100]
    return extracted


def validate_race_overview_line(
    line: str, spec: dict[str, Any] | None = None, *, preserve_spacing: bool = False,
) -> tuple[bool, list[str]]:
    """校验单行种族概览文本是否严格对齐官方 `uid=89`《种族概览》排版规范。"""
    ref = spec or _FALLBACK_RACE_OVERVIEW_SPEC
    indent = str(ref.get("indent") or "  - ")
    issues: list[str] = []
    if not isinstance(line, str) or not line.strip():
        return False, ["缺少对齐《种族概览》(uid=89) 的单行概览文本。"]
    if "\n" in line or "\r" in line:
        issues.append("概览文本必须为单行，不可包含换行符。")
    if not line.startswith(indent):
        issues.append(f"行首缩进应严格对齐 uid=89 的 `{indent}`（两空格 + 短横线 + 空格）。")
    if not re.match(rf"^{re.escape(indent)}[^:\r\n|]+:\s+\S", line):
        issues.append("种族名后须使用英文半角冒号加空格（例如 `  - 种族名: ...`）。")
    if "｜" in line:
        issues.append("字段分隔符须使用英文竖线 ` | `，不要使用全角 `｜`。")
    body = line[len(indent):] if line.startswith(indent) else line.strip()
    if ": " in body:
        _, rest = body.split(": ", 1)
        if " | " not in rest and not rest.startswith("分类:"):
            issues.append("概览内容建议按 uid=89 使用 ` | ` 划分寿命与「特质: ...」「居所/社会/弱点: ...」等字段。")
        elif " | " in rest:
            parts = [part.strip() for part in rest.split(" | ")]
            if any(not part for part in parts):
                issues.append("竖线分隔符 ` | ` 之间存在空段。")
            if not any(re.match(r"^(?:特质|分类|居所|社会|弱点|定位|习性|示例)\s*:", part) for part in parts[1:]):
                issues.append("第二段起应使用官方标准字段前缀（如 `特质: ...`、`居所: ...`、`社会: ...`、`弱点: ...`）。")
    if any(marker in line for marker in ("**", "##", "TODO", "待补充", "待填写")):
        issues.append("概览文本不可包含 Markdown 粗体/标题语法或未填完占位词。")
    if preserve_spacing and line not in (ref.get("sample_lines") or ()) and line.startswith(indent) and ": " in body:
        name, _, fields = body.partition(": ")
        if name != name.strip() or any(mark in name for mark in (":", "：")) or fields != fields.strip():
            issues.append("种族名与概览首项之间须使用一个英文冒号和一个空格。")
        parts = [part.strip() for part in fields.split("|")]
        if " | ".join(parts) != fields.strip():
            issues.append("英文竖线的两侧须各保留一个空格。")
        labels = set(ref.get("known_field_labels") or _FALLBACK_RACE_OVERVIEW_SPEC["known_field_labels"])
        for part in parts[1:]:
            label, separator, value = part.partition(": ")
            if label not in labels or not separator or not value or value != value.strip():
                issues.append("各字段按「官方字段名: 内容」填写，冒号后留一个空格。")
                break
    return len(issues) == 0, issues


def format_race_overview_line(
    race_name: str,
    *,
    lifespan: str = "",
    traits: str = "",
    habitat: str = "",
    society: str = "",
    weakness: str = "",
    positioning: str = "",
    habit: str = "",
    examples: str = "",
    classification: str = "",
    overview_line: str = "",
    spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """生成严格对齐官方 `uid=89`《种族概览》的单行概览文本及 `setvar` 注入片段。"""
    ref = spec or _FALLBACK_RACE_OVERVIEW_SPEC
    indent = str(ref.get("indent") or "  - ")
    colon = str(ref.get("colon") or ": ")
    delim = str(ref.get("delimiter") or " | ")
    clean_name = " ".join(str(race_name or "").split()).strip(":：")

    def _clean_piece(val: Any) -> str:
        return " ".join(str(val or "").split()).replace("｜", "|").strip()

    formatted_line = ""
    raw_override = str(overview_line or "").strip()
    if raw_override:
        single = " ".join(raw_override.splitlines()).strip()
        single = re.sub(r"^\s*[-*•]\s*", "", single)
        # 规范化中文分隔竖线与紧贴冒号
        parts = [re.sub(r"\s*[:：]\s*", ": ", part.strip(), count=1) for part in re.split(r"\s*[|｜]\s*", single) if part.strip()]
        if parts:
            if not re.match(r"^[^:]+:\s*", parts[0]) and clean_name:
                parts[0] = f"{clean_name}{colon}{parts[0]}"
            formatted_line = f"{indent}{delim.join(parts)}"
    else:
        segments: list[str] = []
        ls = _clean_piece(lifespan)
        cls = _clean_piece(classification)
        if ls:
            if not ls.startswith(_LIFESPAN_PREFIX_SKIP):
                ls = f"寿命{ls}"
            segments.append(ls)
        elif cls:
            segments.append(f"分类: {cls}")

        field_values = {
            "traits": _clean_piece(traits),
            "habitat": _clean_piece(habitat),
            "society": _clean_piece(society),
            "weakness": _clean_piece(weakness),
            "positioning": _clean_piece(positioning),
            "habit": _clean_piece(habit),
            "examples": _clean_piece(examples),
        }
        for key, label in _RACE_FIELD_ORDER:
            val = field_values[key]
            if val:
                if val.startswith(f"{label}:") or val.startswith(f"{label}："):
                    val = re.sub(rf"^{re.escape(label)}\s*[:：]\s*", "", val)
                segments.append(f"{label}{colon}{val}")

        if clean_name and segments:
            formatted_line = f"{indent}{clean_name}{colon}{delim.join(segments)}"

    valid, issues = validate_race_overview_line(formatted_line, ref)
    setvar_snippet = (
        f"{{{{setvar::{clean_name}::\n{formatted_line}}}}}"
        if clean_name and formatted_line
        else ""
    )
    return {
        "race_name": clean_name,
        "line": formatted_line,
        "setvar_snippet": setvar_snippet,
        "destiny_var_placeholder": f"<%- destinyWiVar('{clean_name}') %>" if clean_name else "",
        "format_valid": valid,
        "format_issues": issues,
        "spec_source": {
            "uid": ref.get("uid", 89),
            "comment": ref.get("comment"),
            "source_mode": ref.get("source_mode", "fallback"),
            "source_path": ref.get("source_path"),
            "sha256": ref.get("sha256"),
            "indent": indent,
            "delimiter": delim,
            "sample_lines": list(ref.get("sample_lines") or []),
        },
    }
