"""扩展包 100% 确定性排雷引擎（WO-66 支线 A）。

严格遵守项目红线：
1. 只做 100% 确定性硬校验：
   ① EJS 静态语法校验（仅经 node_helper/parse_ejs.mjs，绝不执行任何脚本）；
   ② 酒馆宏语法校验（未闭合 {{...}}、多余闭合符、空宏、非法宏名/缺参）；
   ③ 官方 uid=7 MVU 路径静态校验（复用 audit_mvu_paths）；
   ④ 覆写目标 [!old][>target][<dep] 缺失或包内自冲突（复用 parse_expansion_directives / scan_expansion_conflicts）；
   ⑤ 已启用绿灯（非 constant）条目空触发词；
   ⑥ 蓝灯常驻条目总 Token 预算超标提醒（默认阈值 4000）。
2. 绝对严禁宽词词表猜测或自然语言语义穷举；
3. 输出面向玩家的中文大白话，严禁暴露英文规则码；覆写目标同时返回条目标题与来源世界书名。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
import inspect
from pathlib import Path
import re
from typing import Any

from src.domain.expansion.conflict_scanner import scan_expansion_conflicts
from src.domain.expansion.directives import parse_expansion_directives
from src.domain.expansion.installed_catalog import is_entry_disabled, strip_ws_prefix
from src.domain.expansion.reference_books import (
    _build_reference_index,
    _match_directive_target,
    _resolve_reference_books,
)
from src.domain.expansion.worldbook_entries import _validate_uid, verify_expansion_entries_ejs
from src.protocol.entry_audits import audit_mvu_paths
from src.protocol.mvu_schema import _extract_extension_namespaces_from_rule_entry
from src.simulation.lorebook_simulator import count_tokens

DEFAULT_CONSTANT_TOKEN_BUDGET = 4000

_BOOK_ROLE_LABELS: dict[str, str] = {
    "official_worldbook": "官方世界书",
    "candlc_framework": "canDLC 战斗协议框架",
    "primary_dlc": "本机现装 DLC 合集",
    "bound_worldbook": "挂载世界书",
}

_EJS_BLOCK_RE = re.compile(r"<%[\s\S]*?%>")
_EJS_COMMENT_RE = re.compile(r"<%#[\s\S]*?%>")

# 酒馆（SillyTavern / TauriTavern）内置无参宏（小写匹配）
_KNOWN_SIMPLE_MACROS: frozenset[str] = frozenset(
    {
        "user",
        "char",
        "persona",
        "charprompt",
        "charinstruction",
        "description",
        "personality",
        "scenario",
        "mesexamples",
        "mesexamplesraw",
        "summary",
        "time",
        "date",
        "weekday",
        "isotime",
        "isodate",
        "idle_duration",
        "lastmessage",
        "lastusermessage",
        "lastcharmessage",
        "lastmessageid",
        "lastswipeid",
        "currentswipeid",
        "group",
        "groupnotmuted",
        "notchar",
        "charifnotgroup",
        "model",
        "maxprompt",
        "original",
        "input",
        "newline",
        "trim",
        "noop",
        "charversion",
        "chardepthprompt",
        "systemprompt",
        "jailbreak",
        "authorsnote",
        "lorebefore",
        "loreafter",
        "wiBefore".lower(),
        "wiAfter".lower(),
        "lastgenerationtype",
        "bias",
    }
)

# 酒馆内置带参数宏（支持 :: 或 : 语法，小写匹配）
_KNOWN_PARAM_MACROS: frozenset[str] = frozenset(
    {
        "getvar",
        "setvar",
        "addvar",
        "incvar",
        "decvar",
        "getglobalvar",
        "setglobalvar",
        "addglobalvar",
        "incglobalvar",
        "decglobalvar",
        "var",
        "globalvar",
        "random",
        "pick",
        "roll",
        "reverse",
        "timediff",
        "datetimeformat",
        "outlet",
        "comment",
        "trim",
        "banned",
        "newline",
        "time_utc",
        "isotime",
        "isodate",
        "weekday",
        "getwi",
        "setmessagevar",
        "getmessagevar",
    }
)

_VAR_MACROS_REQUIRE_NAME: frozenset[str] = frozenset(
    {
        "getvar",
        "setvar",
        "addvar",
        "incvar",
        "decvar",
        "getglobalvar",
        "setglobalvar",
        "addglobalvar",
        "incglobalvar",
        "decglobalvar",
    }
)

_MVU_TRIGGER_RE = re.compile(
    r"stat_data\.|variables_update_rules\s*:|getMessageVar\s*\(|setMessageVar\s*\(|"
    r"_\.(?:get|set)\s*\(\s*['\"`]stat_data|\"op\"\s*:\s*\"(?:replace|delta|insert|remove|add|move)\"",
    re.IGNORECASE,
)

_RULE_CODE_PREFIX_RE = re.compile(r"^\s*\[?[A-Z]{2,}(?:-[A-Z0-9]+)+\]?\s*[:：\-—]?\s*")
_TIME_UTC_RE = re.compile(r"^time_utc\s*[+-]\s*\d+(?:\.\d+)?$", re.IGNORECASE)
_VALID_MACRO_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


def _clean_display_text(text: str) -> str:
    """移除意外夹带的英文规则码前缀，保持面向玩家的通俗中文表达。"""
    cleaned = str(text or "").strip()
    cleaned = _RULE_CODE_PREFIX_RE.sub("", cleaned).strip()
    return cleaned


def _entry_title(entry: Mapping[str, Any], uid: int | None) -> str:
    raw = str(entry.get("comment") or entry.get("name") or "").strip()
    cleaned = strip_ws_prefix(raw) or raw
    return cleaned or (f"条目 #{uid}" if uid is not None else "未命名条目")


def estimate_entry_tokens(content: str) -> int:
    """估算单条条目实际注入上下文的 Token 数（自动剥离零输出的 EJS 注释块）。"""
    text = str(content or "")
    if not text.strip():
        return 0
    stripped = _EJS_COMMENT_RE.sub("", text)
    # 纯空控制占位 `<%_ { _%><%_ } _%>` 实际输出为 0 字符
    if re.fullmatch(r"(?:\s|<%_?\s*[{}]\s*_?%>)*", stripped):
        return 0
    return count_tokens(stripped)


def _mask_ejs_blocks(text: str) -> str:
    """保留换行与长度，用空格遮蔽 EJS 块以免 JS 花括号被误判为酒馆宏。"""
    def _repl(match: re.Match[str]) -> str:
        return re.sub(r"[^\r\n]", " ", match.group(0))

    return _EJS_BLOCK_RE.sub(_repl, text)


def _line_of_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, max(0, offset)) + 1


def _check_tavern_macros(content: str, *, uid: int | None, title: str) -> list[dict[str, Any]]:
    """对非 EJS 正文区域执行 100% 确定性的酒馆宏 {{...}} 语法校验。"""
    masked = _mask_ejs_blocks(content)
    items: list[dict[str, Any]] = []
    locate_key = f"entry:{uid}" if uid is not None else "overview:entries"

    i = 0
    n = len(masked)
    open_stack: list[int] = []
    seen_messages: set[tuple[str, str]] = set()

    def _push(level: str, item_title: str, detail: str) -> None:
        sig = (item_title, detail)
        if sig in seen_messages:
            return
        seen_messages.add(sig)
        items.append(
            {
                "level": level,
                "category": "macro",
                "title": item_title,
                "detail": detail,
                "uid": uid,
                "entryTitle": title,
                "locateKey": locate_key,
            }
        )

    while i < n:
        if masked[i : i + 2] == "{{":
            open_stack.append(i)
            i += 2
            continue
        if masked[i : i + 2] == "}}":
            if not open_stack:
                line_no = _line_of_offset(masked, i)
                _push(
                    "error",
                    "存在多余的酒馆宏闭合符号",
                    f"条目「{title}」第 {line_no} 行出现孤立的 `}}}}`，前面没有对应的 `{{{{`。",
                )
                i += 2
                continue
            start = open_stack.pop()
            # 仅对最外层闭合的完整宏做语法核查（嵌套宏在内层弹出时也已验证配对）
            inner = masked[start + 2 : i]
            line_no = _line_of_offset(masked, start)
            _validate_single_macro(inner, line_no=line_no, title=title, push=_push)
            i += 2
            continue
        i += 1

    for unclosed_pos in open_stack:
        line_no = _line_of_offset(masked, unclosed_pos)
        snippet = masked[unclosed_pos : unclosed_pos + 36].replace("\n", " ").strip()
        _push(
            "error",
            "酒馆宏括号未闭合",
            f"条目「{title}」第 {line_no} 行的 `{snippet}` 缺少配对的闭合符号 `}}}}`。",
        )

    return items


def _validate_single_macro(inner: str, *, line_no: int, title: str, push) -> None:
    stripped = inner.strip()
    if not stripped:
        push(
            "error",
            "存在空白酒馆宏",
            f"条目「{title}」第 {line_no} 行包含空宏 `{{{{}}}}`，请补充合法宏名或删除。",
        )
        return

    # 注释宏 {{// ...}} 允许任意正文与换行
    if stripped.startswith("//"):
        return

    # 带 :: 分隔的参数宏（如 {{setvar::名称::值}}、{{random::甲::乙}}）
    if "::" in stripped:
        parts = stripped.split("::")
        head = parts[0].strip()
        head_low = head.lower()
        if not head or "\n" in head or not _VALID_MACRO_IDENT_RE.fullmatch(head):
            push(
                "error",
                "酒馆宏语法有误",
                f"条目「{title}」第 {line_no} 行的宏头「{head[:24]}」格式非法。",
            )
            return
        if head_low in _VAR_MACROS_REQUIRE_NAME:
            var_name = parts[1].strip() if len(parts) >= 2 else ""
            if not var_name:
                push(
                    "error",
                    "酒馆变量宏缺少变量名",
                    f"条目「{title}」第 {line_no} 行的 `{{{{{head}::...}}}}` 未填写变量名。",
                )
                return
            if head_low in {"setvar", "addvar", "setglobalvar", "addglobalvar"} and len(parts) < 3:
                push(
                    "warning",
                    "酒馆变量宏参数不完整",
                    f"条目「{title}」第 {line_no} 行的 `{{{{{head}::{var_name}}}}}` 缺少赋值内容（应为 `::变量名::值`）。",
                )
                return
        elif head_low not in _KNOWN_PARAM_MACROS and head_low not in _KNOWN_SIMPLE_MACROS:
            push(
                "warning",
                "无法识别的酒馆宏名",
                f"条目「{title}」第 {line_no} 行使用了非常规宏名「{head}」，请确认酒馆或扩展插件支持该宏。",
            )
        return

    # 带单冒号的参数宏（如 {{roll:1d20}}、{{comment:说明}}、{{random:a,b}}）
    if ":" in stripped:
        head, rest = stripped.split(":", 1)
        head_clean = head.strip()
        head_low = head_clean.lower()
        if not head_clean or "\n" in head_clean or not _VALID_MACRO_IDENT_RE.fullmatch(head_clean):
            push(
                "error",
                "酒馆宏语法有误",
                f"条目「{title}」第 {line_no} 行的宏头「{head_clean[:24]}」格式非法。",
            )
            return
        if head_low in _VAR_MACROS_REQUIRE_NAME and not rest.strip():
            push(
                "error",
                "酒馆变量宏缺少变量名",
                f"条目「{title}」第 {line_no} 行的 `{{{{{head_clean}:}}}}` 未填写变量名。",
            )
            return
        if head_low not in _KNOWN_PARAM_MACROS and head_low not in _KNOWN_SIMPLE_MACROS:
            push(
                "warning",
                "无法识别的酒馆宏名",
                f"条目「{title}」第 {line_no} 行使用了非常规宏名「{head_clean}」，请确认拼写是否正确。",
            )
        return

    # 空格参数写法（如 {{roll 1d20}}、{{getvar foo}}、{{time_UTC+8}}）
    if _TIME_UTC_RE.fullmatch(stripped):
        return
    if "\n" in stripped:
        push(
            "error",
            "酒馆宏内含异常换行",
            f"条目「{title}」第 {line_no} 行的宏「{stripped.splitlines()[0][:24]}…」跨越了多行，疑似漏写闭合符号 `}}}}`。",
        )
        return

    tokens = stripped.split(None, 1)
    head = tokens[0]
    head_low = head.lower()
    if len(tokens) == 2:
        if not _VALID_MACRO_IDENT_RE.fullmatch(head):
            push(
                "error",
                "酒馆宏语法有误",
                f"条目「{title}」第 {line_no} 行的宏「{stripped[:32]}」语法无效。",
            )
            return
        if head_low not in _KNOWN_PARAM_MACROS:
            push(
                "warning",
                "无法识别的酒馆宏名",
                f"条目「{title}」第 {line_no} 行的宏「{head}」不在常见酒馆宏列表中，请确认拼写。",
            )
        return

    if not _VALID_MACRO_IDENT_RE.fullmatch(head):
        push(
            "error",
            "酒馆宏语法有误",
            f"条目「{title}」第 {line_no} 行的 `{{{{{head[:28]}}}}}` 包含非法字符。",
        )
        return
    if head_low not in _KNOWN_SIMPLE_MACROS and head_low not in _KNOWN_PARAM_MACROS:
        push(
            "warning",
            "无法识别的酒馆宏名",
            f"条目「{title}」第 {line_no} 行的 `{{{{{head}}}}}` 不在常见酒馆宏列表中，请确认拼写。",
        )


def _book_label(role: str, source_paths: Mapping[str, Any] | None = None) -> str:
    raw_role = str(role or "").strip()
    if raw_role.startswith("bound_worldbook:"):
        stem = re.sub(r"#\d+$", "", raw_role.split(":", 1)[1].strip())
        return f"挂载世界书（{stem}）" if stem else "挂载世界书"
    base = _BOOK_ROLE_LABELS.get(raw_role) or (raw_role or "参考世界书")
    if source_paths:
        raw = source_paths.get(raw_role)
        if isinstance(raw, (str, Path)):
            stem = Path(raw).stem
            if stem and stem not in base:
                return f"{base}（{stem}）"
        elif raw_role == "bound_worldbook" and isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
            path_items = [Path(p) for p in raw if isinstance(p, (str, Path))]
            if len(path_items) == 1 and path_items[0].stem and path_items[0].stem not in base:
                return f"{base}（{path_items[0].stem}）"
    return base


def _extract_bound_worldbooks(source_paths: Mapping[str, Any] | None) -> list[Any]:
    """从 source_paths 提取全部独立挂载世界书（兼容 bound_worldbook / bound_worldbooks 单值或列表）。"""
    if not source_paths:
        return []
    excluded: set[Path] = set()
    for base_role in ("official_worldbook", "candlc_framework", "primary_dlc"):
        raw = source_paths.get(base_role)
        if isinstance(raw, (str, Path)):
            try:
                excluded.add(Path(raw).resolve())
            except OSError:
                excluded.add(Path(raw))

    seen_paths: set[Path] = set()
    collected: list[Any] = []
    for key in ("bound_worldbook", "bound_worldbooks"):
        raw = source_paths.get(key)
        if raw is None:
            continue
        if isinstance(raw, (str, Path, Mapping)):
            items = [raw]
        elif isinstance(raw, Sequence):
            items = list(raw)
        else:
            continue
        for item in items:
            if item is None:
                continue
            if isinstance(item, (str, Path)):
                p = Path(item)
                try:
                    resolved = p.resolve()
                except OSError:
                    resolved = p
                if resolved in excluded or resolved in seen_paths:
                    continue
                seen_paths.add(resolved)
                collected.append(p)
            else:
                collected.append(item)
    return collected


def _collect_bound_mvu_prefixes(bound_sources: Sequence[Any]) -> list[str]:
    """提取独立挂载世界书中声明的合法 MVU 扩展命名空间，避免跨书引用被误报。"""
    if not bound_sources:
        return []
    books, _ = _resolve_reference_books(
        official_worldbook=[],
        candlc_framework=[],
        primary_dlc=[],
        bound_worldbook=list(bound_sources),
    )
    prefixes: list[str] = []
    seen: set[str] = set()
    for entries in books.values():
        for pref in _collect_pack_mvu_prefixes(entries):
            if pref and pref not in seen:
                seen.add(pref)
                prefixes.append(pref)
    return prefixes


def _enrich_verifications_with_bound_books(
    verifications: list[dict[str, Any]],
    *,
    bound_sources: Sequence[Any] | None,
    expansion_name: str,
) -> list[dict[str, Any]]:
    """当上游 scan_expansion_conflicts 尚未透传 bound_worldbook 时，补扫全部挂载世界书的指令目标。"""
    books, _ = _resolve_reference_books(
        official_worldbook=[],
        candlc_framework=[],
        primary_dlc=[],
        bound_worldbook=list(bound_sources) if bound_sources is not None else None,
    )
    bound_only = {k: v for k, v in books.items() if k == "bound_worldbook" or k.startswith("bound_worldbook:")}
    if not any(bound_only.values()):
        return verifications
    index = _build_reference_index(bound_only, self_expansion_name=expansion_name)
    enriched: list[dict[str, Any]] = []
    for raw_ver in verifications:
        ver = dict(raw_ver)
        target = str(ver.get("target") or "")
        kind = str(ver.get("directive_kind") or "")
        if kind in {"replace", "disable", "require"} and target and ver.get("status") != "resolved_internal":
            hits, match_mode = _match_directive_target(target, index)
            if hits:
                existing_matches = list(ver.get("matched_entries") or [])
                seen = {(str(m.get("source_book") or ""), str(m.get("uid"))) for m in existing_matches}
                for h in hits:
                    sig = (str(h["source_book"]), str(h["uid"]))
                    if sig in seen:
                        continue
                    seen.add(sig)
                    existing_matches.append(
                        {
                            "source_book": h["source_book"],
                            "uid": h["uid"],
                            "comment": h["comment"],
                            "currently_disabled": h["disable"],
                        }
                    )
                ver["matched_entries"] = existing_matches
                ver["match_count"] = len(existing_matches)
                if ver.get("status") in {"unresolved", "suspected_typo", "missing_dependency", "external_or_uninstalled"}:
                    ver["status"] = "resolved"
                    ver["severity"] = "info"
                    ver["match_mode"] = match_mode
                    ver["suggestions"] = []
        enriched.append(ver)
    return enriched


def _collect_pack_mvu_prefixes(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """收集扩展包内部自声明的合法 MVU 事件命名空间，避免包内跨条引用被误报。"""
    prefixes: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        content = str(entry.get("content") or "")
        comment = str(entry.get("comment") or "")
        parsed = parse_expansion_directives(comment)
        if not (parsed["is_mvu_update"] or "variables_update_rules:" in content or "变量更新规则补充" in content):
            continue
        _, declared, _ = _extract_extension_namespaces_from_rule_entry(content, comment, "扩展包内条目")
        for pref in declared:
            if pref and pref not in seen:
                seen.add(pref)
                prefixes.append(pref)
    return prefixes


def run_expansion_preflight(
    entries: Sequence[Mapping[str, Any]],
    *,
    expansion_name: str = "",
    source_paths: Mapping[str, Any] | None = None,
    constant_token_budget: int = DEFAULT_CONSTANT_TOKEN_BUDGET,
) -> dict[str, Any]:
    """对扩展包执行 100% 确定性排雷并返回结构化 `healthSummary`。"""
    entry_list = [dict(row) for row in entries if isinstance(row, Mapping)]
    items: list[dict[str, Any]] = []
    entry_tokens: dict[str, int] = {}
    override_targets_by_uid: dict[str, list[dict[str, Any]]] = defaultdict(list)

    # 预先收集包内条目元数据与 Token 统计
    uid_counts: dict[int, int] = defaultdict(int)
    enabled_title_map: dict[str, list[tuple[int | None, str]]] = defaultdict(list)
    enabled_uid_to_title: dict[int, str] = {}
    constant_rows: list[tuple[int | None, str, int]] = []
    constant_entry_count = 0
    keyword_entry_count = 0
    disabled_entry_count = 0
    parsed_directives_by_index: list[dict[str, Any]] = []

    for idx, entry in enumerate(entry_list):
        uid = _validate_uid(entry.get("uid"))
        title = _entry_title(entry, uid)
        content = str(entry.get("content") or "")
        disabled = is_entry_disabled(entry)
        constant = bool(entry.get("constant"))
        parsed = parse_expansion_directives(str(entry.get("comment") or entry.get("name") or ""))
        parsed_directives_by_index.append(parsed)

        tokens = estimate_entry_tokens(content)
        uid_key = str(uid) if uid is not None else str(idx)
        entry_tokens[uid_key] = tokens

        if uid is not None:
            uid_counts[uid] += 1
        if disabled:
            disabled_entry_count += 1
        else:
            if uid is not None:
                enabled_uid_to_title[uid] = title
            if title:
                enabled_title_map[title].append((uid, title))
            if constant:
                constant_entry_count += 1
                constant_rows.append((uid, title, tokens))
            else:
                keyword_entry_count += 1

    # ------------------------------------------------------------------
    # ① EJS 零执行静态语法校验（node_helper/parse_ejs.mjs）
    # ------------------------------------------------------------------
    ejs_report = verify_expansion_entries_ejs(entry_list)
    results_by_uid = ejs_report.get("results_by_uid") or {}
    for err in ejs_report.get("errors") or []:
        uid = _validate_uid(err.get("uid"))
        title = strip_ws_prefix(str(err.get("comment") or "")) or (f"条目 #{uid}" if uid is not None else "未命名条目")
        items.append(
            {
                "level": "error",
                "category": "ejs",
                "title": "EJS 脚本语法有误",
                "detail": f"条目「{title}」静态语法检查未通过：{_clean_display_text(str(err.get('detail') or '脚本存在语法错误'))}",
                "uid": uid,
                "entryTitle": title,
                "locateKey": f"entry:{uid}" if uid is not None else "overview:entries",
            }
        )
    for warn in ejs_report.get("warnings") or []:
        uid = _validate_uid(warn.get("uid"))
        title = strip_ws_prefix(str(warn.get("comment") or "")) or (f"条目 #{uid}" if uid is not None else "未命名条目")
        kind = str(warn.get("kind") or "")
        warn_title = (
            "EJS 块内混入酒馆宏符号"
            if kind == "macro_hazard"
            else "JSON Patch 操作符不合规范"
            if kind == "invalid_json_patch_op"
            else "EJS 静态安全提醒"
        )
        items.append(
            {
                "level": "warning",
                "category": "ejs",
                "title": warn_title,
                "detail": f"条目「{title}」：{_clean_display_text(str(warn.get('detail') or '请核对脚本写法'))}",
                "uid": uid,
                "entryTitle": title,
                "locateKey": f"entry:{uid}" if uid is not None else "overview:entries",
            }
        )

    # ------------------------------------------------------------------
    # ② 酒馆宏语法校验 + ③ uid=7 MVU 路径校验 + ⑤ 绿灯条目空触发词
    # ------------------------------------------------------------------
    bound_sources = _extract_bound_worldbooks(source_paths)
    pack_mvu_prefixes = list(
        dict.fromkeys([*_collect_pack_mvu_prefixes(entry_list), *_collect_bound_mvu_prefixes(bound_sources)])
    )
    wb_path = source_paths.get("official_worldbook") if source_paths else None
    candlc_path = source_paths.get("candlc_framework") if source_paths else None
    dlc_path = source_paths.get("primary_dlc") if source_paths else None

    for idx, entry in enumerate(entry_list):
        uid = _validate_uid(entry.get("uid"))
        title = _entry_title(entry, uid)
        content = str(entry.get("content") or "")
        disabled = is_entry_disabled(entry)
        constant = bool(entry.get("constant"))
        vectorized = bool(entry.get("vectorized"))
        parsed = parsed_directives_by_index[idx]
        locate_key = f"entry:{uid}" if uid is not None else "overview:entries"

        # ② 酒馆宏确定性语法校验
        if "{{" in content or "}}" in content:
            items.extend(_check_tavern_macros(content, uid=uid, title=title))

        # ③ uid=7 MVU 路径确定性校验（仅对包含 MVU 读写特征的条目触发，复用已解析 EJS AST）
        if parsed["is_mvu_update"] or _MVU_TRIGGER_RE.search(content):
            mvu_res = audit_mvu_paths(
                content,
                extra_allowed_prefixes=pack_mvu_prefixes,
                worldbook_path=wb_path,
                candlc_path=candlc_path,
                dlc_path=dlc_path,
                comment=str(entry.get("comment") or ""),
                parsed_ejs=results_by_uid.get(uid) if uid is not None else None,
            )
            for finding in mvu_res.get("findings") or []:
                sev = "error" if finding.get("severity") == "error" else "warning"
                f_title = _clean_display_text(str(finding.get("title") or "变量路径核对提醒"))
                reason = _clean_display_text(str(finding.get("reason") or ""))
                hint = _clean_display_text(str(finding.get("hint") or ""))
                detail = f"条目「{title}」：{reason}" if reason else f"条目「{title}」存在变量路径问题。"
                if hint:
                    detail = f"{detail} {hint}"
                items.append(
                    {
                        "level": sev,
                        "category": "mvu",
                        "title": f_title,
                        "detail": detail,
                        "uid": uid,
                        "entryTitle": title,
                        "locateKey": locate_key,
                    }
                )

        # ⑤ 绿灯（非 constant 且启用）条目空触发词
        if not disabled and not constant and not vectorized and not parsed["is_enable_replace"]:
            raw_keys = entry.get("key")
            if not isinstance(raw_keys, list) or not raw_keys:
                raw_keys = entry.get("keys")
            clean_keys = [str(k).strip() for k in raw_keys if isinstance(k, str) and str(k).strip()] if isinstance(raw_keys, list) else []
            if not clean_keys:
                items.append(
                    {
                        "level": "warning",
                        "category": "trigger",
                        "title": "关键词条目缺少触发词",
                        "detail": f"条目「{title}」为已启用的关键词触发（绿灯）条目，但尚未填写主触发词，对局中无法被触发。请补充主触发词，或改为常驻（蓝灯）。",
                        "uid": uid,
                        "entryTitle": title,
                        "locateKey": locate_key,
                    }
                )

    # ------------------------------------------------------------------
    # ④ 覆写目标 [!old][>target][<dep] 缺失与包内确定性自冲突
    # ------------------------------------------------------------------
    # 4a. 包内重复 UID
    for dup_uid, cnt in sorted(uid_counts.items()):
        if cnt > 1:
            items.append(
                {
                    "level": "error",
                    "category": "override",
                    "title": "包内存在重复条目编号",
                    "detail": f"编号 {dup_uid} 在包内出现了 {cnt} 次，导出到酒馆时后者会覆盖前者。",
                    "uid": dup_uid,
                    "entryTitle": enabled_uid_to_title.get(dup_uid, f"条目 #{dup_uid}"),
                    "locateKey": f"entry:{dup_uid}",
                }
            )

    # 4b. 包内同名已启用条目自冲突
    for dup_title, rows in enabled_title_map.items():
        if len(rows) > 1:
            first_uid = rows[0][0]
            items.append(
                {
                    "level": "warning",
                    "category": "override",
                    "title": "包内存在同名启用条目",
                    "detail": f"包内有 {len(rows)} 条已启用条目同名「{dup_title}」，请确认是否为误复制或互斥变体。",
                    "uid": first_uid,
                    "entryTitle": dup_title,
                    "locateKey": f"entry:{first_uid}" if first_uid is not None else "overview:entries",
                }
            )

    # 4c. 包内覆写/禁用指令自相矛盾（同目标既 [!X] 又 [>X]、自禁用本包、多条重复覆写同目标）
    pack_disable_decl: dict[str, list[tuple[int | None, str]]] = defaultdict(list)
    pack_replace_decl: dict[str, list[tuple[int | None, str]]] = defaultdict(list)
    self_names = {
        strip_ws_prefix(expansion_name).strip()
        for _ in (0,)
        if expansion_name and strip_ws_prefix(expansion_name).strip()
    }
    for idx, entry in enumerate(entry_list):
        if is_entry_disabled(entry):
            continue
        uid = _validate_uid(entry.get("uid"))
        title = _entry_title(entry, uid)
        parsed = parsed_directives_by_index[idx]
        if parsed["expansion_name"]:
            self_names.add(parsed["expansion_name"].strip())
        if parsed["clean_tail_title"] and not parsed["is_enable_replace"]:
            self_names.add(parsed["clean_tail_title"].strip())
        for t in parsed["disable_targets"]:
            pack_disable_decl[t].append((uid, title))
        for t in parsed["replace_targets"]:
            pack_replace_decl[t].append((uid, title))

    for target in sorted(set(pack_disable_decl) & set(pack_replace_decl)):
        first_uid, first_title = pack_replace_decl[target][0]
        items.append(
            {
                "level": "error",
                "category": "override",
                "title": "覆写与禁用指令自相矛盾",
                "detail": f"扩展包同时对「{target}」声明了禁用（[!{target}]）与替换挂接（[>{target}]），请保留其中一种指令。",
                "uid": first_uid,
                "entryTitle": first_title,
                "locateKey": f"entry:{first_uid}" if first_uid is not None else "overview:entries",
            }
        )

    for target, decls in pack_disable_decl.items():
        if target in self_names:
            first_uid, first_title = decls[0]
            items.append(
                {
                    "level": "error",
                    "category": "override",
                    "title": "禁用指令指向本扩展包自身",
                    "detail": f"条目「{first_title}」声明的 `[!{target}]` 指向了本扩展包自身或其包内条目，可能导致自我禁用。",
                    "uid": first_uid,
                    "entryTitle": first_title,
                    "locateKey": f"entry:{first_uid}" if first_uid is not None else "overview:entries",
                }
            )

    for target, decls in pack_replace_decl.items():
        distinct_uids = list(dict.fromkeys(u for u, _ in decls))
        if len(distinct_uids) > 1:
            first_uid, first_title = decls[0]
            names_preview = "、".join(f"「{t}」" for _, t in decls[:3])
            items.append(
                {
                    "level": "warning",
                    "category": "override",
                    "title": "包内多条条目重复覆写同一目标",
                    "detail": f"{names_preview}均声明覆写 `[>{target}]`，请确认避免在包内互相覆盖。",
                    "uid": first_uid,
                    "entryTitle": first_title,
                    "locateKey": f"entry:{first_uid}" if first_uid is not None else "overview:entries",
                }
            )

    # 4d. 外部参考书覆写目标核验（仅使用确定性指令核验 verifications，绝不使用模糊关键词碰撞）
    has_any_directive = any(
        parsed["has_directives"] for parsed in parsed_directives_by_index
    )
    if has_any_directive and entry_list:
        scanner_params = inspect.signature(scan_expansion_conflicts).parameters
        supports_bound_arg = "bound_worldbook" in scanner_params
        sources: dict[str, Any] = (
            {
                "official_worldbook": source_paths.get("official_worldbook") or [],
                "candlc_framework": source_paths.get("candlc_framework") or [],
                "primary_dlc": source_paths.get("primary_dlc") or [],
                **({"bound_worldbook": bound_sources} if supports_bound_arg else {}),
            }
            if source_paths is not None
            else {}
        )
        scan = scan_expansion_conflicts(
            {"expansion_name": expansion_name, "entries": entry_list},
            **sources,
            run_ejs_check=False,
            scan_disabled=False,
        )
        verifications = list((scan.get("directives") or {}).get("verifications") or [])
        if not supports_bound_arg and (bound_sources or source_paths is None):
            verifications = _enrich_verifications_with_bound_books(
                verifications,
                bound_sources=bound_sources if source_paths is not None else None,
                expansion_name=expansion_name,
            )
        for ver in verifications:
            decl_uid = _validate_uid(ver.get("declared_in_uid"))
            decl_title = strip_ws_prefix(str(ver.get("declared_in_comment") or "")) or (
                f"条目 #{decl_uid}" if decl_uid is not None else "未命名条目"
            )
            kind = str(ver.get("directive_kind") or "")
            target = str(ver.get("target") or "")
            syntax = str(ver.get("syntax") or "")
            status = str(ver.get("status") or "")
            matched_rows = []
            for m in ver.get("matched_entries") or []:
                book_role = str(m.get("source_book") or "")
                matched_rows.append(
                    {
                        "uid": m.get("uid"),
                        "targetTitle": strip_ws_prefix(str(m.get("comment") or "")) or str(m.get("comment") or ""),
                        "sourceBook": book_role,
                        "sourceBookLabel": _book_label(book_role, source_paths),
                        "currentlyDisabled": bool(m.get("currently_disabled")),
                    }
                )
            if decl_uid is not None:
                override_targets_by_uid[str(decl_uid)].append(
                    {
                        "kind": kind,
                        "syntax": syntax,
                        "target": target,
                        "status": status,
                        "matches": matched_rows,
                    }
                )

            if status in {"unresolved", "suspected_typo", "missing_dependency"}:
                suggestions = ver.get("suggestions") or []
                sugg_text = ""
                if suggestions:
                    top = suggestions[0]
                    top_name = str(top.get("target_name") or "").strip()
                    top_books = [
                        _book_label(str(b), source_paths)
                        for b in (top.get("source_books") or [])
                        if b
                    ]
                    book_hint = f"（来源：{' / '.join(dict.fromkeys(top_books))}）" if top_books else ""
                    if top_name:
                        sugg_text = f" 最相近的现有条目是「{top_name}」{book_hint}。"

                if kind == "replace":
                    issue_title = f"替换目标「{target}」未找到对应条目"
                    issue_detail = (
                        f"条目「{decl_title}」声明的 `{syntax}` 在当前已连接的官方世界书与现装 DLC 中未找到匹配条目。{sugg_text}"
                    )
                elif kind == "disable":
                    issue_title = f"禁用目标「{target}」疑似拼写有误"
                    issue_detail = (
                        f"条目「{decl_title}」声明的 `{syntax}` 未精确命中现有条目。{sugg_text}"
                    )
                else:
                    issue_title = f"前置依赖「{target}」未找到"
                    issue_detail = (
                        f"条目「{decl_title}」声明的前置依赖 `{syntax}` 在本包与当前已连接世界书中均未找到。{sugg_text}"
                    )
                items.append(
                    {
                        "level": "warning",
                        "category": "override",
                        "title": issue_title,
                        "detail": issue_detail.strip(),
                        "uid": decl_uid,
                        "entryTitle": decl_title,
                        "locateKey": f"entry:{decl_uid}" if decl_uid is not None else "overview:entries",
                    }
                )

    # ------------------------------------------------------------------
    # ⑥ 蓝灯常驻总 Token 预算超标提醒
    # ------------------------------------------------------------------
    budget = int(constant_token_budget) if constant_token_budget and constant_token_budget > 0 else DEFAULT_CONSTANT_TOKEN_BUDGET
    total_constant_tokens = sum(tok for _, _, tok in constant_rows)
    if total_constant_tokens > budget:
        top_consumers = sorted(constant_rows, key=lambda row: row[2], reverse=True)[:3]
        top_desc = "、".join(f"「{t}」（约 {tok} Token）" for _, t, tok in top_consumers if tok > 0)
        detail = (
            f"当前已启用的常驻（蓝灯）条目共 {constant_entry_count} 条，估算总计约 {total_constant_tokens} Token，"
            f"超出建议预算上限 {budget} Token。"
        )
        if top_desc:
            detail += f" 占用最高：{top_desc}。建议将非全局必需条目改为关键词触发（绿灯）。"
        items.append(
            {
                "level": "warning",
                "category": "token_budget",
                "title": f"常驻条目总 Token 超出建议预算（约 {total_constant_tokens} / {budget}）",
                "detail": detail,
                "uid": None,
                "entryTitle": "",
                "locateKey": "overview:budget",
            }
        )

    # 排序：error 优先，其次 warning
    level_rank = {"error": 0, "warning": 1}
    items.sort(key=lambda row: (level_rank.get(row["level"], 9), row["uid"] is None, row["uid"] or 0, row["category"]))

    error_count = sum(1 for row in items if row["level"] == "error")
    warning_count = sum(1 for row in items if row["level"] == "warning")

    return {
        "errorCount": error_count,
        "warningCount": warning_count,
        "totalCount": error_count + warning_count,
        "totalConstantTokens": total_constant_tokens,
        "constantTokenBudget": budget,
        "constantEntryCount": constant_entry_count,
        "keywordEntryCount": keyword_entry_count,
        "disabledEntryCount": disabled_entry_count,
        "entryTokens": entry_tokens,
        "overrideTargetsByUid": dict(override_targets_by_uid),
        "items": items,
    }
