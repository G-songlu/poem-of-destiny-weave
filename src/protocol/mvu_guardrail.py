"""汇总条目的 MVU 路径诊断与事件变量约束。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .guardrail_sources import (
    _EJS_BLOCK_RE,
    _make_finding,
    _mask_ejs_preserve_lines,
    _offset_to_line,
)
from .mvu_constraints import _check_value_constraints, _validate_single_path
from .mvu_references import _extract_mvu_references
from .mvu_schema import (
    _EVENT_CORE_KEYS,
    _extract_extension_namespaces_from_rule_entry,
    _looks_like_event_core_typo,
    _split_mvu_path,
    load_mvu_schema_baseline,
)


# 事件禁区正则（严格区分正面禁令提醒 vs 违规要求）
_PROSE_REINIT_EVENT_RE = re.compile(
    r"(?:重新初始化|重置|清空并重建|覆盖初始化)[^。；;\n]{0,16}(?:`?事件`?(?:根节点|对象|全部变量|变量|节点)|/事件\b|stat_data\.事件\b)"
    r"|(?:`?事件`?(?:根节点|对象|全部变量|节点)|/事件\b|stat_data\.事件\b)[^。；;\n]{0,16}(?:重新初始化|重置为空|全量覆盖)"
)
_PROSE_REINIT_NEGATION_RE = re.compile(
    r"不允许|禁止|严禁|不得|不要|不可|切勿|无需|绝不|切忌|已(?:完成)?初始化"
)
_PROSE_DELETE_SIGNAL_RE = re.compile(
    r"(?:删除|移除|清空|清除)[^。；;\n]{0,16}(?:`?事件\.信号`?|/事件/信号|信号数组(?:中)?的?元素)"
    r"|(?:`?事件\.信号`?|/事件/信号)[^。；;\n]{0,16}(?:删除|移除|清空|清除)"
)
_EJS_SIGNAL_MUTATE_DELETE_RE = re.compile(
    r"(?:stat_data\.事件\.信号['\"`]\s*\)[\s\S]{0,60}?\.(?:splice|pop|shift)\s*\()"
    r"|(?:set(?:Message)?Var\s*\(\s*['\"`]stat_data\.事件\.信号['\"`]\s*,\s*\[\s*\])"
)
_SAFE_SIGNAL_ARRAY_GUARD_RE = re.compile(r"!\s*Array\.isArray\s*\(")


def audit_mvu_paths(
    content: str,
    *,
    extra_allowed_prefixes: Iterable[str] | None = None,
    worldbook_path: str | Path | None = None,
    candlc_path: str | Path | None = None,
    dlc_path: str | Path | None = None,
    comment: str = "",
    parsed_ejs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """模块 B：静态校验条目正文与 EJS 中的 MVU 变量路径、只读边界、值范围与事件禁区。"""
    text = str(content or "")
    mvu_baseline = load_mvu_schema_baseline(
        worldbook_path=worldbook_path,
        candlc_path=candlc_path,
        dlc_path=dlc_path,
        extra_allowed_prefixes=extra_allowed_prefixes,
    )
    refs, _ = _extract_mvu_references(text, parsed_ejs=parsed_ejs)

    # 收集当前条目内通过 EJS 显式初始化或在 variables_update_rules 中自声明的 `事件.<键>`
    self_declared_event_keys: set[str] = set()
    for r in refs:
        if r["source"] in ("ejs:setMessageVar", "ejs:setvar"):
            segs_tmp, _, _ = _split_mvu_path(r["raw_path"])
            if len(segs_tmp) >= 2 and segs_tmp[0] == "事件" and segs_tmp[1] not in _EVENT_CORE_KEYS:
                if _looks_like_event_core_typo(segs_tmp[1]) is None:
                    self_declared_event_keys.add(segs_tmp[1])
    if (
        "variables_update_rules:" in text
        or "变量更新规则补充" in text
        or "mvu_update" in comment.lower()
        or "路径为" in text
    ):
        _, declared_prefixes, _ = _extract_extension_namespaces_from_rule_entry(text, comment, "当前条目")
        for pref in declared_prefixes:
            segs_tmp, _, _ = _split_mvu_path(pref)
            if len(segs_tmp) >= 2 and segs_tmp[0] == "事件" and segs_tmp[1] not in _EVENT_CORE_KEYS:
                if _looks_like_event_core_typo(segs_tmp[1]) is None:
                    self_declared_event_keys.add(segs_tmp[1])

    findings: list[dict[str, Any]] = []
    checked_paths: list[dict[str, Any]] = []
    seen_findings: set[tuple[str, int | None, str]] = set()
    ext_readonly_set = set(mvu_baseline.get("extension_readonly", []))

    def add_finding(item: dict[str, Any]) -> None:
        key = (item["rule_id"], item.get("line"), item.get("path") or item["evidence"][:40])
        if key not in seen_findings:
            seen_findings.add(key)
            findings.append(item)

    for ref in refs:
        segs, canonical, has_dyn = _split_mvu_path(ref["raw_path"])
        if not segs:
            continue
        op = str(ref.get("op") or "")
        is_write = op in ("replace", "delta", "insert", "remove", "move", "add", "write")
        line_no = ref.get("line")
        evidence = str(ref.get("evidence") or "")

        res = _validate_single_path(
            segs,
            canonical,
            mvu_baseline,
            self_declared_event_keys=self_declared_event_keys,
            is_write_op=is_write,
        )
        node = res.get("node")

        checked_paths.append(
            {
                "source": ref["source"],
                "op": op,
                "raw_path": ref["raw_path"],
                "normalized_path": canonical,
                "namespace_kind": res["namespace_kind"],
                "valid": bool(res["valid"]),
                "line": line_no,
            }
        )

        # 规则 1：MVU-UNKNOWN-ROOT / MVU-TYPO-PATH
        if not res["valid"]:
            issue = res["issue"]
            sugg = res.get("suggestion")
            sugg_hint = f"你可能想写的是：`{sugg}`。" if sugg else "请对照官方世界书#uid=7 核对变量路径层级与拼写。"
            if issue == "unknown_root":
                add_finding(
                    _make_finding(
                        "MVU-UNKNOWN-ROOT",
                        "error",
                        "mvu_path",
                        f"未知 MVU 根路径 `{segs[0]}`（路径 `{canonical}`）",
                        f"根键 `{segs[0]}` 不在官方 MVU 根路径表（世界/任务列表/主角/命运点数/关系列表/新闻/事件）及已装扩展白名单中。",
                        sugg_hint,
                        evidence=evidence,
                        line=line_no,
                        source_ref=res.get("source_ref", mvu_baseline["source"]),
                        suggestion=sugg,
                        path=canonical,
                    )
                )
            else:
                sev = res.get("severity", "error")
                add_finding(
                    _make_finding(
                        "MVU-TYPO-PATH",
                        sev,
                        "mvu_path",
                        f"MVU 路径字段 `{res.get('bad_segment', segs[-1])}` 未定义（`{canonical}`）",
                        f"路径 `{canonical}` 中的字段 `{res.get('bad_segment', segs[-1])}` 不符合官方结构定义。",
                        sugg_hint,
                        evidence=evidence,
                        line=line_no,
                        source_ref=res.get("source_ref", mvu_baseline["source"]),
                        suggestion=sugg,
                        path=canonical,
                    )
                )
            # 路径本身出错时，如仍有明显只读违例（如 `法力.上限.基础`）也已在建议里体现；跳过值校验
            continue

        # 规则 2：MVU-READONLY-MUTATION（仅检查写操作！）
        if is_write:
            # 2a. 任何以 `_` 开头的字段（特别是 `上限._基础`）
            ro_seg = next((s for s in segs if s.startswith("_")), None)
            if ro_seg is not None or (node and node.get("readonly")) or any(
                canonical == ro or canonical.startswith(ro + ".") for ro in ext_readonly_set
            ):
                add_finding(
                    _make_finding(
                        "MVU-READONLY-MUTATION",
                        "error",
                        "mvu_path",
                        f"试图修改只读 MVU 字段 `{canonical}`",
                        f"通过 `{op}` 操作试图改写只读字段 `{canonical}`（`uid=6` 规定 `_` 开头字段为只读，`uid=7` 明确 `上限._基础` 为只读）。",
                        "临时或装备/状态带来的上限增益应写入同级 `上限.额外`；禁止直接覆写只读字段。",
                        evidence=evidence,
                        line=line_no,
                        source_ref="官方世界书#uid=7 / uid=6",
                        suggestion=canonical.replace("._基础", ".额外") if "._基础" in canonical else None,
                        path=canonical,
                    )
                )
            # 2b. 脚本托管字段（主角.生命层级 / 主角.等级 / 主角.升级所需经验）
            elif node and node.get("script_managed"):
                add_finding(
                    _make_finding(
                        "MVU-READONLY-MUTATION",
                        "error",
                        "mvu_path",
                        f"试图直接硬写脚本托管字段 `{canonical}`",
                        f"通过 `{op}` 操作直接改写 `{canonical}`。依据 `<虚海规则>`（uid=60），"
                        "<user> 的等级提升、层级晋升与升级所需经验由外部脚本全权接管，禁止模型或事件 Patch 直接硬写。",
                        "若需推进主角成长，应按规则发放 `主角.累计经验值` 或通过登神长阶流程交由脚本自动结算。",
                        evidence=evidence,
                        line=line_no,
                        source_ref="官方世界书#uid=60",
                        path=canonical,
                    )
                )
            # 2c. 单向布尔字段不可从 true 改回 false（命定契约 / 登神长阶.是否开启）
            elif node and node.get("one_way_true") and ref.get("has_value") and not ref.get("value_dynamic") and ref.get("value") is False:
                add_finding(
                    _make_finding(
                        "MVU-READONLY-MUTATION",
                        "error",
                        "mvu_path",
                        f"试图将不可逆布尔字段 `{canonical}` 改回 `false`",
                        f"依据 官方世界书#uid=7，`{segs[-1]}` 变为 `true` 后不可再次更改，禁止将其重置为 `false`。",
                        "请移除将该字段写回 `false` 的指令，保持单向锁定语义。",
                        evidence=evidence,
                        line=line_no,
                        source_ref="官方世界书#uid=7",
                        path=canonical,
                    )
                )

        # 规则 3：MVU-EVENT-INIT-RISK（通过 Patch / EJS 覆写 `事件` 根节点或删除 `事件.信号`）
        if is_write and canonical == "事件":
            add_finding(
                _make_finding(
                    "MVU-EVENT-INIT-RISK",
                    "warning",
                    "mvu_path",
                    "试图整体覆写或重置 `事件` 根节点",
                    f"通过 `{op}` 直接操作 `/事件` 根节点，会覆盖或清空已有事件状态、已完成事件记录及其他 DLC 的私有事件空间。",
                    "依据 官方世界书#uid=554/540：事件节点已完成初始化，请仅更新具体叶子路径（如 `/事件/开启`、`/事件/<事件名>/<字段>`）。",
                    evidence=evidence,
                    line=line_no,
                    source_ref="官方世界书#uid=554 / uid=540",
                    path=canonical,
                )
            )
        if is_write and (canonical == "事件.信号" or canonical.startswith("事件.信号.")):
            if op == "remove":
                add_finding(
                    _make_finding(
                        "MVU-EVENT-INIT-RISK",
                        "warning",
                        "mvu_path",
                        f"违规删除 `事件.信号` 数组元素（`{canonical}`）",
                        f"使用 `{op}` 试图删除 `{canonical}`，违背官方事件信号追加只读约束。",
                        "依据 官方世界书#uid=540：`事件.信号` 只允许使用 `insert` 追加到 `/事件/信号/-`，严禁删除已有信号。",
                        evidence=evidence,
                        line=line_no,
                        source_ref="官方世界书#uid=540",
                        path=canonical,
                    )
                )
            elif op in ("replace", "write") and ref.get("has_value") and not ref.get("value_dynamic") and ref.get("value") == []:
                # 豁免 EJS 中安全的首次兜底：`if (!Array.isArray(getMessageVar('stat_data.事件.信号'))) setMessageVar('stat_data.事件.信号', [])`
                line_text = text.splitlines()[line_no - 1] if line_no and 1 <= line_no <= len(text.splitlines()) else ""
                prev_line = text.splitlines()[line_no - 2] if line_no and line_no >= 2 else ""
                if not (_SAFE_SIGNAL_ARRAY_GUARD_RE.search(line_text) or _SAFE_SIGNAL_ARRAY_GUARD_RE.search(prev_line)):
                    add_finding(
                        _make_finding(
                            "MVU-EVENT-INIT-RISK",
                            "warning",
                            "mvu_path",
                            "试图将 `事件.信号` 清空为空数组 `[]`",
                            "直接覆写 `事件.信号` 为 `[]` 会抹除所有历史事件信号记录。",
                            "依据 官方世界书#uid=540：仅可在非数组时安全初始化，日常严禁清空或删除 `事件.信号`。",
                            evidence=evidence,
                            line=line_no,
                            source_ref="官方世界书#uid=540",
                            path=canonical,
                        )
                    )

        # 规则 4：MVU-RANGE-OR-TYPE（仅检查写操作与字面值）
        if is_write:
            _check_value_constraints(ref, segs, canonical, node, findings_bucket := [])
            for f in findings_bucket:
                add_finding(f)

    # 补充扫描正文与 EJS 中的事件禁区文本指令（`MVU-EVENT-INIT-RISK`）
    prose = _mask_ejs_preserve_lines(text)
    for idx, line in enumerate(prose.splitlines(), 1):
        if not line.strip():
            continue
        if m_reinit := _PROSE_REINIT_EVENT_RE.search(line):
            ctx = line[max(0, m_reinit.start() - 24):min(len(line), m_reinit.end() + 24)]
            if not _PROSE_REINIT_NEGATION_RE.search(ctx):
                add_finding(
                    _make_finding(
                        "MVU-EVENT-INIT-RISK",
                        "warning",
                        "mvu_path",
                        "事件正文包含要求重新初始化 `事件` 节点的指令",
                        f"第 {idx} 行疑似要求重新初始化/重置 `事件` 根节点：「{m_reinit.group(0)}」。",
                        "依据 官方世界书#uid=554：`事件` 下属变量已完成初始化，即便不可见也不允许重新初始化。",
                        evidence=ctx,
                        line=idx,
                        source_ref="官方世界书#uid=554",
                        path="事件",
                    )
                )
        if m_delsig := _PROSE_DELETE_SIGNAL_RE.search(line):
            ctx = line[max(0, m_delsig.start() - 24):min(len(line), m_delsig.end() + 24)]
            if not _PROSE_REINIT_NEGATION_RE.search(ctx):
                add_finding(
                    _make_finding(
                        "MVU-EVENT-INIT-RISK",
                        "warning",
                        "mvu_path",
                        "事件正文包含要求删除 `事件.信号` 元素的指令",
                        f"第 {idx} 行疑似要求删除或清空 `事件.信号`：「{m_delsig.group(0)}」。",
                        "依据 官方世界书#uid=540：`事件.信号` 仅允许在 `<event>` 明确要求时追加，严禁删除。",
                        evidence=ctx,
                        line=idx,
                        source_ref="官方世界书#uid=540",
                        path="事件.信号",
                    )
                )

    # 检查 EJS 中直接对 `事件.信号` 做 splice/pop/shift
    for blk in _EJS_BLOCK_RE.finditer(text):
        btext = blk.group(0)
        for sm in _EJS_SIGNAL_MUTATE_DELETE_RE.finditer(btext):
            abs_pos = blk.start() + sm.start()
            line_no = _offset_to_line(text, abs_pos)
            # 跳过安全兜底 `if (!Array.isArray(...))`
            around = text[max(0, abs_pos - 90):min(len(text), abs_pos + 100)]
            if "[]" in sm.group(0) and _SAFE_SIGNAL_ARRAY_GUARD_RE.search(around):
                continue
            add_finding(
                _make_finding(
                    "MVU-EVENT-INIT-RISK",
                    "warning",
                    "mvu_path",
                    "EJS 脚本中存在删除或无条件清空 `事件.信号` 的操作",
                    "检测到脚本对 `stat_data.事件.信号` 执行了删除元素或无保护清空操作。",
                    "依据 官方世界书#uid=540：`事件.信号` 只允许追加写入，不得删除或覆盖清空。",
                    evidence=sm.group(0)[:180].replace("\n", " "),
                    line=line_no,
                    source_ref="官方世界书#uid=540",
                    path="事件.信号",
                )
            )

    return {
        "mvu_paths_checked": checked_paths,
        "findings": findings,
        "source": mvu_baseline["source"],
        "extension_namespaces": mvu_baseline["extension_prefixes"],
    }
