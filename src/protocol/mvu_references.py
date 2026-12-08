"""从世界书正文与静态解析结果中提取变量引用及 JSON Patch。"""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any

from src.core.scanner import invoke_node_ejs_parser

from .guardrail_sources import _EJS_BLOCK_RE, _mask_ejs_preserve_lines, _offset_to_line
from .mvu_schema import _ROOT_ALIASES, _normalize_path_str


def _extract_balanced_json_patches(content: str) -> list[dict[str, Any]]:
    """纯文本静态扫描完整平衡花括号的 JSON Patch 对象（支持嵌套对象值与模板占位符）。"""
    patches: list[dict[str, Any]] = []
    n = len(content)
    # 先快速定位所有含 "op" 键的对象起点
    for m in re.finditer(r"\{", content):
        start = m.start()
        # 粗过滤：前 120 字符内不含 "op" 则跳过，极大提速
        head = content[start:min(n, start + 120)]
        if '"op"' not in head and "'op'" not in head:
            continue
        # 平衡扫描花括号（尊重引号与转义）
        depth = 0
        in_str: str | None = None
        escaped = False
        end = -1
        for i in range(start, min(n, start + 8000)):
            ch = content[i]
            if in_str is not None:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == in_str:
                    in_str = None
                continue
            if ch in ('"', "'"):
                in_str = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end == -1:
            continue
        raw = content[start:end]
        if not re.search(r'"op"\s*:\s*"(?:replace|delta|insert|remove|move|add|copy|test)"', raw):
            continue
        # 排除嵌套在更大 Patch 里的子对象（外层已包含）
        if any(p["start"] < start and end <= p["end"] for p in patches):
            continue

        # 把裸露的 EJS 输出占位（例如 "value": <%- JSON.stringify(now) %> 或 "<%= SIG %>"）转为静态标记以便 json.loads
        # 注意：占位标记不得以 `_` 开头，避免触发「`_` 开头为只读字段」误报
        has_ejs_val = "<%" in raw
        sanitized = re.sub(r":\s*<%[-=]?[\s\S]*?%>", ': "<EJS_DYNAMIC>"', raw)
        sanitized = re.sub(r"<%[\s\S]*?%>", "<EJS_DYNAMIC>", sanitized)
        try:
            obj = json.loads(sanitized)
        except ValueError:
            # 容错提取 op / path / from
            op_m = re.search(r'"op"\s*:\s*"([^"]+)"', raw)
            path_m = re.search(r'"path"\s*:\s*"([^"]+)"', raw)
            from_m = re.search(r'"from"\s*:\s*"([^"]+)"', raw)
            if op_m and (path_m or from_m):
                patches.append(
                    {
                        "op": op_m.group(1),
                        "path": path_m.group(1) if path_m else None,
                        "from": from_m.group(1) if from_m else None,
                        "has_value": '"value"' in raw,
                        "value": None,
                        "value_dynamic": True,
                        "start": start,
                        "end": end,
                        "line": _offset_to_line(content, start),
                        "raw": raw,
                    }
                )
            continue

        if not isinstance(obj, dict) or "op" not in obj:
            continue
        val = obj.get("value")
        val_dyn = has_ejs_val or (isinstance(val, str) and "<EJS_DYNAMIC>" in val)
        patches.append(
            {
                "op": obj.get("op"),
                "path": obj.get("path"),
                "from": obj.get("from"),
                "has_value": "value" in obj,
                "value": val,
                "value_dynamic": val_dyn,
                "start": start,
                "end": end,
                "line": _offset_to_line(content, start),
                "raw": raw,
            }
        )
    return patches


_LODASH_VAR_RE = re.compile(
    r"_\.(get|set|unset|has)\s*\(\s*([A-Za-z0-9_$.]+)\s*,\s*(['\"`])([^'\"`]+)\3(?:\s*,\s*([^)]+))?\)"
)
_SETVAR_LITERAL_RE = re.compile(
    r"\b(setMessageVar|setvar)\s*\(\s*(['\"`])([^'\"`]+)\2\s*,\s*([^,\)\n]+)"
)
_PROSE_PATH_EXPLICIT_RE = re.compile(
    r"(?:路径为|写入路径|变量路径|更新路径|目标路径)\s*[:：]?\s*[`'「“\"']([^`'」”\"'\s，,。；;]+)[`'」”\"']?"
)
_PROSE_UPDATE_INSTR_RE = re.compile(
    r"(?:将|把)\s*['\"`]((?:stat_data\.)?(?:世界|任务列表|主角|命运点数|关系列表|新闻|事件|角色|玩家|好感度|属性|背包|装备|技能)[^'\"`\r\n]{1,64})['\"`]\s*"
    r"(?:的?(?:布尔值|数值|值|内容))?\s*(?:设置为|设为|改为|更新为|修改为)\s*(?:[`'\"“「]([^`'\"”」\r\n]{1,40})[`'\"”」]|([^\s\(\（\r\n。；;，,]{1,40}))"
)
_PROSE_LIST_INSTR_RE = re.compile(
    r"在\s*['\"`]((?:stat_data\.)?(?:世界|任务列表|主角|命运点数|关系列表|新闻|事件|角色|玩家)[^'\"`\r\n]{1,64})['\"`]\s*中(添加|追加|插入|删除|移除|清空)"
)
_BARE_STAT_DATA_RE = re.compile(r"\bstat_data\.([A-Za-z0-9_\u4e00-\u9fff.\-]+)")


def _parse_js_literal(raw: str) -> tuple[Any, bool]:
    """纯静态解析简单 JS 字面量，返回 (value, is_dynamic)。"""
    s = raw.strip()
    if s == "true":
        return True, False
    if s == "false":
        return False, False
    if s == "null":
        return None, False
    if s == "[]":
        return [], False
    if s == "{}":
        return {}, False
    if re.fullmatch(r"[+-]?\d+", s):
        return int(s), False
    if re.fullmatch(r"[+-]?\d+\.\d+", s):
        return float(s), False
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1], False
    return s, True


def _extract_mvu_references(
    content: str,
    *,
    parsed_ejs: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """零执行多源静态提取正文与 EJS 中所有 MVU 路径引用与写操作。"""
    refs: list[dict[str, Any]] = []
    parsed: dict[str, Any] = parsed_ejs if parsed_ejs is not None else {}

    # 1. 复用 src.scanner.invoke_node_ejs_parser（仅在存在 <% 或 "op" 且未传入预解析结果时调用 Node 解析器）
    if parsed_ejs is None and ("<%" in content or '"op"' in content):
        try:
            parsed = invoke_node_ejs_parser([{"uid": 1, "content": content}]).get(1, {})
        except (OSError, ValueError, subprocess.SubprocessError):
            parsed = {}

    # 记录通过 setvar/setMessageVar 显式传入的静态值，便于判定只读/单向布尔改写
    setvar_literals: dict[tuple[int, str], tuple[Any, bool]] = {}
    for m in _SETVAR_LITERAL_RE.finditer(content):
        line_no = _offset_to_line(content, m.start())
        val, is_dyn = _parse_js_literal(m.group(4))
        setvar_literals[(line_no, m.group(3))] = (val, is_dyn)

    # 1a. Node AST var_calls
    for vc in parsed.get("var_calls", []):
        fn = str(vc.get("fn") or "")
        if fn == "setLocalVar":
            # setLocalVar 用于 char_info.profiles / status.externalAvatars 等本地视图变量，非 MVU stat_data
            continue
        pe = vc.get("path_expr")
        if not isinstance(pe, str) or not pe.strip():
            continue
        # 仅校验 stat_data 路径或以中文 MVU 根键开头的路径（过滤非 MVU 本地变量键）
        trimmed = pe.strip().strip("\"'`")
        if trimmed == "stat_data":
            continue
        is_mvu_like = (
            "stat_data." in trimmed
            or trimmed.startswith(("世界.", "任务列表.", "主角.", "命运点数", "关系列表.", "新闻.", "事件."))
            or any(trimmed.startswith(k + ".") for k in _ROOT_ALIASES)
        )
        if not is_mvu_like:
            continue
        # 若整条都是纯动态拼接如 `'stat_data.' + _path` 无法静态确定根键，跳过
        if re.fullmatch(r"['\"`]stat_data\.['\"`]\s*\+\s*[A-Za-z0-9_$.]+", pe.strip()):
            continue
        start = int(vc.get("start") or 0)
        line_no = _offset_to_line(content, start)
        is_write = fn in ("setvar", "setMessageVar")
        val, val_dyn = setvar_literals.get((line_no, trimmed), (None, True))
        refs.append(
            {
                "source": f"ejs:{fn}",
                "op": "write" if is_write else "read",
                "raw_path": pe,
                "has_value": (line_no, trimmed) in setvar_literals,
                "value": val,
                "value_dynamic": val_dyn,
                "line": line_no,
                "start": start,
                "evidence": content[start:min(len(content), start + 140)].replace("\n", " "),
            }
        )

    # 2. 平衡括号 JSON Patch（覆盖嵌套对象，并与 Node json_patches 去重合并）
    balanced_patches = _extract_balanced_json_patches(content)
    seen_patch_spans: set[tuple[int, str]] = set()
    balanced_ranges: list[tuple[int, int, str]] = []
    for jp in balanced_patches:
        op = str(jp.get("op") or "")
        for field_name in ("path", "from"):
            p_val = jp.get(field_name)
            if not isinstance(p_val, str) or not p_val.strip():
                continue
            # 排除 `uid=6` 格式模板占位如 `${/path/to/variable}`
            if p_val.startswith("${"):
                continue
            key_sig = f"{op}:{field_name}:{p_val}"
            span_key = (jp["line"], key_sig)
            if span_key in seen_patch_spans:
                continue
            seen_patch_spans.add(span_key)
            balanced_ranges.append((jp["start"], jp["end"], key_sig))
            refs.append(
                {
                    "source": "json_patch",
                    "op": op if field_name == "path" else f"{op}:from",
                    "raw_path": p_val,
                    "has_value": jp["has_value"] if field_name == "path" else False,
                    "value": jp["value"] if field_name == "path" else None,
                    "value_dynamic": jp["value_dynamic"],
                    "line": jp["line"],
                    "start": jp["start"],
                    "evidence": jp["raw"][:200].replace("\n", " "),
                }
            )

    # 补充 Node json_patches 中可能漏网的简单 Patch（按偏移区间与 ±1 行双重去重）
    for jp in parsed.get("json_patches", []):
        if jp.get("parse_error"):
            continue
        op = str(jp.get("op") or "")
        start = int(jp.get("start") or 0)
        line_no = _offset_to_line(content, start)
        for field_name in ("path", "from"):
            p_val = jp.get(field_name)
            if not isinstance(p_val, str) or not p_val.strip() or p_val.startswith("${"):
                continue
            key_sig = f"{op}:{field_name}:{p_val}"
            if any(
                (abs(ln - line_no) <= 4 and sig == key_sig) for ln, sig in seen_patch_spans
            ) or any(
                bs <= start <= be and sig == key_sig for bs, be, sig in balanced_ranges
            ):
                continue
            seen_patch_spans.add((line_no, key_sig))
            refs.append(
                {
                    "source": "json_patch",
                    "op": op if field_name == "path" else f"{op}:from",
                    "raw_path": p_val,
                    "has_value": "value" in jp if field_name == "path" else False,
                    "value": jp.get("value") if field_name == "path" else None,
                    "value_dynamic": isinstance(jp.get("value"), str) and "<%" in jp.get("value"),
                    "line": line_no,
                    "start": start,
                    "evidence": json.dumps(
                        {k: jp[k] for k in ("op", "path", "from", "value") if k in jp}, ensure_ascii=False
                    )[:200],
                }
            )

    # 3. EJS 块内 _.get / _.set / _.unset / _.has 静态扫描
    for blk in _EJS_BLOCK_RE.finditer(content):
        btext = blk.group(0)
        bstart = blk.start()
        for lm in _LODASH_VAR_RE.finditer(btext):
            op_name, target_obj, _, p_expr, raw_val = lm.groups()
            target_low = target_obj.lower()
            is_stat_root = (
                target_low in ("stat_data", "stat", "statdata", "vars", "data")
                or target_obj.endswith(".stat_data")
                or p_expr.startswith("stat_data.")
            )
            if not is_stat_root:
                continue
            # 确认路径看起来像 MVU（中文或 stat_data. 开头）
            if not p_expr.startswith("stat_data.") and not re.search(r"[\u4e00-\u9fff]", p_expr):
                continue
            abs_pos = bstart + lm.start()
            val, val_dyn = _parse_js_literal(raw_val) if raw_val else (None, True)
            refs.append(
                {
                    "source": f"ejs:_.{op_name}",
                    "op": "write" if op_name in ("set", "unset") else "read",
                    "raw_path": p_expr,
                    "has_value": raw_val is not None and op_name == "set",
                    "value": val,
                    "value_dynamic": val_dyn,
                    "line": _offset_to_line(content, abs_pos),
                    "start": abs_pos,
                    "evidence": lm.group(0)[:180],
                }
            )

    # 4. 正文显式声明路径 & 文本更新指令（在剥离 EJS 后的正文上提取）
    prose = _mask_ejs_preserve_lines(content)
    existing_lines_paths = {(r["line"], _normalize_path_str(r["raw_path"])) for r in refs}

    for m in _PROSE_UPDATE_INSTR_RE.finditer(prose):
        p_raw = m.group(1)
        val_raw = m.group(2) if m.group(2) is not None else (m.group(3) or "")
        line_no = _offset_to_line(prose, m.start())
        val, val_dyn = _parse_js_literal(val_raw)
        if val_dyn and val_raw.strip():
            # 文本指令里的普通中文字符串可视作字符串字面量（非模板）
            if not any(ch in val_raw for ch in ("<", "$", "{", "}")):
                val = val_raw.strip()
                val_dyn = False
        refs.append(
            {
                "source": "prose_instruction",
                "op": "replace",
                "raw_path": p_raw,
                "has_value": True,
                "value": val,
                "value_dynamic": val_dyn,
                "line": line_no,
                "start": m.start(),
                "evidence": m.group(0)[:180],
            }
        )
        existing_lines_paths.add((line_no, _normalize_path_str(p_raw)))

    for m in _PROSE_LIST_INSTR_RE.finditer(prose):
        p_raw, verb = m.group(1), m.group(2)
        line_no = _offset_to_line(prose, m.start())
        op = "remove" if verb in ("删除", "移除", "清空") else "insert"
        refs.append(
            {
                "source": "prose_instruction",
                "op": op,
                "raw_path": p_raw,
                "has_value": False,
                "value": None,
                "value_dynamic": True,
                "line": line_no,
                "start": m.start(),
                "evidence": m.group(0)[:180],
            }
        )
        existing_lines_paths.add((line_no, _normalize_path_str(p_raw)))

    for m in _PROSE_PATH_EXPLICIT_RE.finditer(prose):
        p_raw = m.group(1).strip().rstrip("。，；;：:")
        if not p_raw or p_raw.startswith("${"):
            continue
        if not (
            p_raw.startswith("/")
            or p_raw.startswith("stat_data.")
            or "." in p_raw
        ):
            continue
        norm = _normalize_path_str(p_raw)
        line_no = _offset_to_line(prose, m.start())
        if norm and (line_no, norm) not in existing_lines_paths:
            refs.append(
                {
                    "source": "prose_path_decl",
                    "op": "declare",
                    "raw_path": p_raw,
                    "has_value": False,
                    "value": None,
                    "value_dynamic": True,
                    "line": line_no,
                    "start": m.start(),
                    "evidence": m.group(0)[:180],
                }
            )
            existing_lines_paths.add((line_no, norm))

    # 补充扫描正文/EJS 中残留的裸 `stat_data.<路径>`（如 const RECORD = 'stat_data.事件.统一阿斯塔利亚'）
    for m in _BARE_STAT_DATA_RE.finditer(content):
        full = m.group(0).rstrip(".")
        if full == "stat_data":
            continue
        # 跳过中文自然语言粘连（例如注释中的 `stat_data.关系列表中已有`）
        tail_seg = full.rsplit(".", 1)[-1]
        if re.search(r"(?:中已有|里的|下的|中的|是否|存在|为空)$", tail_seg):
            continue
        line_no = _offset_to_line(content, m.start())
        norm = _normalize_path_str(full)
        if not norm or (line_no, norm) in existing_lines_paths:
            continue
        # 若同行已经有更长前缀包含此路径，跳过（例如 `stat_data.主角.属性.力量` 已包含 `stat_data.主角`）
        if any(ln == line_no and (ep.startswith(norm + ".") or norm == ep) for ln, ep in existing_lines_paths):
            continue
        refs.append(
            {
                "source": "raw_stat_data",
                "op": "reference",
                "raw_path": full,
                "has_value": False,
                "value": None,
                "value_dynamic": True,
                "line": line_no,
                "start": m.start(),
                "evidence": content[max(0, m.start() - 16):min(len(content), m.end() + 24)].replace("\n", " "),
            }
        )
        existing_lines_paths.add((line_no, norm))

    return refs, parsed
