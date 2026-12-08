"""Inspect a Tavern preset as ordered, editable excerpts without evaluating it."""

from __future__ import annotations

import json
import re

from src.domain.dossier.dossier_workflow import exact_text
from src.domain.entry_reader import _EJS


PRESET_LIMIT = 15_000_000
_OUTPUT_LIMIT = 150_000
_BLOCKS = (
    ("战斗流程", r"combat_pacing|battle_instructions|combat_commands|battle_protocol|action_info|battle_init"),
    ("酒馆输出协议", r"(?:VOID_)?(?:output_contract|body_protocols|output_module)|VOID_runtime|VOID_after_format_protocols|gametxt(?:_(?:module_)?protocols)?|tp_protocol|recorder_output|recorder_body|recorder_audit_format|role_core|beautify_module|inner_voice_format"),
    ("变量更新", r"mvu|updatevariables?|variable_update|status_current_variables"),
    ("思维链", r"think(?:_format)?|thinking|chain_of_thought|reasoning|recorder_thinking"),
    ("脚本或隐藏内容", r"script|style|iframe|template"),
)
_BLOCK = re.compile(rf"<(?P<tag>{'|'.join(tags for _, tags in _BLOCKS)})(?=[\s/>])[^>]*(?:>|\Z)", re.I)
_COMMENT = re.compile(r"<!--[\s\S]*?(?:-->|\Z)")
_MACRO = re.compile(r"\{\{|\}\}")
_BLOCK_MACRO = re.compile(r"\{\{\s*([#/])(setvar|if)(?=[\s:}])", re.I)
_SHELL_LINE = re.compile(r"(?:</?[A-Za-z_][\w:.-]*(?:\s+[^<>]*)?\s*/?>\s*)+")
_SPLIT_PARAGRAPH = re.compile(r"\r?\n(?:[ \t]*\r?\n)+")
_STYLE = re.compile(
    r"文风|措辞|语言与字数|叙事|写作|行文|对白|台词|用词|表达|句式|句意|标点|破折号|人称|代词|"
    r"描写|结尾|收尾|基调|防阳光|防负面|文笔|文学|镜头|修辞|语气|口语|节奏|奇幻|视角|"
    r"writing_style|writing_guidance|expression_constraints|prose|dialogue|narration|tone|ending",
    re.I,
)
_DYNAMIC = re.compile(r"isCombatActive|<[%|]|[|%]>|\$\{|\{\{|\}\}|<\/?(?:VOID_\w+|recorder_\w+|historical_record)\b", re.I)
_RUNTIME_NAME = re.compile(r"允许抢话|转述|推进|难度|叙事指导|占卜池|事件链|世界交互|场景名片|技能表现|铭文表现|内心话|多视角|主动推剧情|行动选项|对白协议")
_SCENE_STYLE = re.compile(r"(?<![a-z])(?:NSFW|SFW)(?![a-z])", re.I)
_RUNTIME_TEXT = re.compile(r"(?<![A-Za-z0-9_])(?:VOID|Recorder|TRIGGER|SKIP|PASS|FAIL|PENDING|LAPSED|UNKNOWN|Expression\s+Constraints)(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])(?:READ|METHOD)=|</?(?:actor_control|input_presentation|narrative_reference|scene_info)\b|写入|持久化事项|目标路径|世界规则区|规定字段|XML注释|场外(?:回答|讨论)|格式(?:示例|规则|[：:])", re.I)
_SIGNALS = (
    ("变量更新", re.compile(r"\bMVU\b|UpdateVariable|变量(?:更新|规划|区块)|接口变量|\b(?:setvar|getvar|addvar)\b|status_current_variables", re.I)),
    ("战斗指令", re.compile(r"isCombatActive|combat_pacing|battle_(?:init|phase|status)|action_info|战前资源推演|战斗(?:指挥|指令|流程|结算|协议)|战报标签|战斗中(?:必须|禁止)", re.I)),
    ("思维链", re.compile(r"思维链|思考(?:格式|模板)|\bCoT\b|chain.of.thought|reasoning_content|think_format|\bthink\s+step\s+by\s+step\b|<\/?think\b|PASS/FAIL|可迁移技巧与本轮用法", re.I)),
    ("酒馆输出协议", re.compile(r"(?:输出|正文|文本|结算)协议|(?:输出|生成)Schema|recorder_output|\b(?:gametxt|VOID_\w+|historical_record|RECORDER_[A-Z_]+)\b|最终输出格式|强制输出|仅输出|只能输出|(?:输出|生成)[^。\n]{0,18}(?:根节点|JSON|面板|状态栏)|回复摘要|行动选项|技能名美化|场景名片|剧情(?:主提示|选项)|RECORDER document", re.I)),
)
_SETVAR_CONTROL = re.compile(r"\{\{|\}\}|<%|\$\{")
_SETVAR_PLACEHOLDER_ONLY = re.compile(r"^(?:\s*<\|[^<>|\r\n]+\|>\s*)+$")
_SETVAR_BLOCKED_TAG = re.compile(
    r"</?(?:skill_visual|actor_control|input_presentation|tp|summary|options|dice_integrity|VOID_likes|"
    r"VOID_(?:output_contract|body_protocols|output_module|runtime|after_format_protocols)|"
    r"recorder_\w+|UpdateVariable|mvu|combat_pacing|beautify_module|tp_protocol|script|style|iframe|template|think(?:_format)?|thinking)\b",
    re.I,
)
_SETVAR_BLOCKED_TEXT = re.compile(
    r"(?<![A-Za-z0-9_])(?:Recorder|Participant|SKIP|PASS/FAIL|METHOD=|NEW_EVENT=|EVENT_CHAIN|"
    r"PRE_ROLL_LOCK|DICE_LEDGER|Write\s+Set|Patch\s+Plan|JSONPatch|Audit\s+Header|"
    r"Expression\s+Constraints|Leakage\s+Check|3_Plot\s+Plan)(?![A-Za-z0-9_])"
    r"|^\s*[-*]?\s*(?:Recall|Correction)\s*:"
    r"|\bMVU\b|UpdateVariable|status_current_variables|isCombatActive|combat_pacing"
    r"|VOID\s*(?:按|对|立场)|变量由外部模型处理|骰值与公式|敌人与对手|按规则与事实中立裁决|Body=\[",
    re.I | re.M,
)
_SETVAR_STYLE_TAG = re.compile(r"<(?:narration|ending|dialogue|writing_style|plot_progression)\b", re.I)
_SETVAR_OPEN_VAR = re.compile(r"^\{\{\s*#setvar(?:\s+|::)(?P<var>[^}]*)\}\}$", re.I)
_SETVAR_MIN_PROSE_LEN = 24


def _should_unwrap_setvar(inner: str, var_name: str = "") -> bool:
    """判断 {{#setvar ...}}...{{/setvar}} 内部是否为可剥壳保留的长段纯文风或叙事规范正文。"""
    stripped = inner.strip()
    if not stripped or _SETVAR_PLACEHOLDER_ONLY.fullmatch(stripped):
        return False
    if _SETVAR_CONTROL.search(inner) or _BLOCK.search(inner) or _SETVAR_BLOCKED_TAG.search(inner):
        return False
    if _SETVAR_BLOCKED_TEXT.search(inner):
        return False
    if _SETVAR_STYLE_TAG.search(stripped):
        return True
    if len(stripped) < _SETVAR_MIN_PROSE_LEN:
        return False
    lines = [line for line in stripped.splitlines() if line.strip()]
    if not any(not _signal(line) for line in lines):
        return False
    return bool(_STYLE.search(stripped) or _STYLE.search(var_name))


def _macro_spans(text: str):
    depth = 0
    blocks = []
    for match in _MACRO.finditer(text):
        if match[0] == "{{":
            if not depth:
                start = match.start()
            depth += 1
        elif depth:
            depth -= 1
            if depth:
                continue
            marker = _BLOCK_MACRO.match(text, start, match.end())
            if marker and marker[1] == "#":
                blocks.append((marker[2].lower(), start, match.end()))
            elif blocks:
                if marker and marker[1] == "/" and marker[2].lower() == blocks[-1][0]:
                    kind, open_start, open_end = blocks.pop()
                    if not blocks:
                        open_match = _SETVAR_OPEN_VAR.match(text[open_start:open_end]) if kind == "setvar" else None
                        var_name = open_match.group("var").strip() if open_match else ""
                        if kind == "setvar" and _should_unwrap_setvar(text[open_end:start], var_name):
                            yield open_start, open_end, "酒馆动态宏"
                            yield start, match.end(), "酒馆动态宏"
                        else:
                            yield open_start, match.end(), "酒馆动态宏"
            else:
                yield start, match.end(), "酒馆动态宏"
    if blocks:
        yield blocks[0][1], len(text), "未闭合的酒馆动态宏"
    elif depth:
        yield start, len(text), "未闭合的酒馆动态宏"


def _blocked_spans(text: str):
    for match in _EJS.finditer(text):
        yield match.start(), match.end(), "EJS 战斗探测" if "isCombatActive" in match[0] else "EJS 模板"
    for match in _COMMENT.finditer(text):
        yield match.start(), match.end(), "隐藏注释"
    for match in _BLOCK.finditer(text):
        tag = match["tag"]
        end = match.end()
        if not match[0].endswith("/>"):
            close = re.search(rf"</{tag}\s*>", text[end:], re.I)
            end += close.end() if close else len(text) - end
        reason = next(reason for reason, tags in _BLOCKS if re.fullmatch(tags, tag, re.I))
        if "isCombatActive" in text[match.start():end]:
            reason += "，含 EJS 战斗探测"
        yield match.start(), end, reason
    yield from _macro_spans(text)


def _plain_segments(text: str, start: int, end: int):
    """Keep exact source characters and split mixed paragraphs at instruction boundaries."""
    offset = start
    for separator in _SPLIT_PARAGRAPH.finditer(text, start, end):
        if separator.start() > offset:
            yield from _split_mixed(text[offset:separator.start()])
        offset = separator.end()
    if offset < end:
        yield from _split_mixed(text[offset:end])


def _signal(text: str) -> str:
    if _SHELL_LINE.fullmatch(text.strip()):
        return "酒馆输出协议标签"
    if _DYNAMIC.search(text):
        return "疑似酒馆运行时引用"
    reason = next((reason for reason, pattern in _SIGNALS if pattern.search(text)), "")
    return reason or ("疑似酒馆运行时指令" if _RUNTIME_TEXT.search(text) else "")


def _split_mixed(paragraph: str):
    group, last = [], None
    for line in paragraph.splitlines(keepends=True):
        reason = _signal(line)
        if group and reason != last:
            yield "".join(group), last, False
            group = []
        group.append(line)
        last = reason
    if group:
        yield "".join(group), last, False


def _segments(content: str):
    offset = 0
    for start, end, reason in sorted(_blocked_spans(content), key=lambda x: (x[0], -x[1])):
        if end <= offset:
            continue
        yield from _plain_segments(content, offset, start)
        yield content[max(start, offset):end], reason, True
        offset = end
    yield from _plain_segments(content, offset, len(content))


def _sequence(document: dict, order_id: int | None):
    rows = document.get("prompts")
    if not isinstance(rows, list) or not rows:
        raise ValueError("预设 JSON 需要包含酒馆的 prompts 列表。")
    if len(rows) > 1_000 or any(not isinstance(row, dict) for row in rows):
        raise ValueError("预设提示段过多或格式有误。")
    prompts = {row.get("identifier", f"prompt-{index}"): row for index, row in enumerate(rows)
               if isinstance(row.get("identifier", ""), str)}
    orders = document.get("prompt_order", [])
    if not isinstance(orders, list):
        raise ValueError("预设的 prompt_order 须为列表。")
    orders = [row for row in orders if isinstance(row, dict) and type(row.get("character_id")) is int
              and isinstance(row.get("order"), list)]
    order_ids = list(dict.fromkeys(row["character_id"] for row in orders))
    if order_id is None and order_ids:
        order_id = 100001 if 100001 in order_ids else order_ids[0]
    if order_id is not None and order_id not in order_ids:
        raise ValueError("预设中没有这套提示段顺序。")
    order = next((row["order"] for row in orders if row["character_id"] == order_id), [])
    sequence = []
    seen = set()
    for item in order:
        if not isinstance(item, dict) or not isinstance(key := item.get("identifier"), str) or key in seen:
            continue
        seen.add(key)
        sequence.append((key, prompts.get(key, {}), item.get("enabled") is True, False))
    sequence.extend((key, row, order_id is None and row.get("enabled", True) is not False, order_id is not None)
                    for key, row in prompts.items() if key not in seen)
    return sequence, order_id, order_ids


def _part_category(reason: str, enabled: bool, original_enabled: bool, locked: bool) -> str:
    if enabled:
        return "style"
    if "变量更新" in reason:
        return "mvu"
    if "战斗" in reason:
        return "combat"
    if "思维链" in reason:
        return "cot"
    if locked or any(token in reason for token in (
        "输出协议", "模型协议", "酒馆动态宏", "EJS", "隐藏注释", "脚本", "运行时引用", "运行时指令",
    )):
        return "protocol"
    if not original_enabled and reason == "原预设已关闭":
        return "disabled"
    return "review"


def _preset_summary(prompts: list[dict], included_count: int) -> dict:
    counts = {
        "mvu": 0,
        "combat": 0,
        "cot": 0,
        "protocol": 0,
        "review": 0,
        "disabled": 0,
    }
    total = 0
    locked_count = 0
    edited_count = 0
    for row in prompts:
        for part in row["parts"]:
            total += 1
            if part["locked"]:
                locked_count += 1
            if part["enabled"] != part["defaultEnabled"] or part["text"] != part["original"]:
                edited_count += 1
            cat = part["category"]
            if cat in counts:
                counts[cat] += 1
    removed_count = total - included_count
    stripped_core = counts["mvu"] + counts["combat"] + counts["cot"] + counts["protocol"]
    return {
        "totalCount": total,
        "includedCount": included_count,
        "removedCount": removed_count,
        "retainedStyleCount": included_count,
        "strippedMvuCount": counts["mvu"],
        "strippedCombatCount": counts["combat"],
        "strippedCotCount": counts["cot"],
        "strippedProtocolCount": counts["protocol"],
        "strippedCoreCount": stripped_core,
        "reviewPendingCount": counts["review"],
        "originalDisabledCount": counts["disabled"],
        "lockedCount": locked_count,
        "editedCount": edited_count,
    }


def inspect_preset(text: str, order_id: int | None = None, edits: list | None = None) -> dict:
    raw = exact_text(text, "酒馆预设", PRESET_LIMIT).removeprefix("\ufeff")
    if order_id is not None and type(order_id) is not int:
        raise ValueError("预设顺序须用酒馆角色编号。")
    if raw.lstrip().startswith(("{", "[")):
        try:
            document = json.loads(raw)
        except (ValueError, RecursionError):
            raise ValueError("无法读取酒馆预设 JSON。") from None
        if not isinstance(document, dict):
            raise ValueError("酒馆预设 JSON 须为对象。")
        sequence, order_id, orders = _sequence(document, order_id)
    else:
        sequence, order_id, orders = [("style", {"name": "文风文本", "content": raw}, True, False)], None, []
    if edits is not None and (not isinstance(edits, list) or len(edits) > 8_000):
        raise ValueError("预设段落调整须为列表。")
    by_id = {}
    for edit in edits or []:
        if not isinstance(edit, dict) or not isinstance(edit.get("id"), str) or type(edit.get("enabled")) is not bool:
            raise ValueError("预设段落调整须包含段落标识和启用状态。")
        by_id[edit["id"]] = edit

    prompts, included = [], []
    for index, (identifier, row, original_enabled, unscheduled) in enumerate(sequence):
        title = str(row.get("name") or identifier)[:200]
        content = row.get("content")
        content = content if isinstance(content, str) else ""
        name_reason = _signal(title)
        if "头部" in title or "预填充" in title:
            name_reason = "酒馆模型协议"
        scoped = ("场景专用文风，需核对" if _SCENE_STYLE.search(title) else
                  "酒馆场景流程，需核对" if _RUNTIME_NAME.search(title) else "")
        hard_name = name_reason in {"变量更新", "战斗指令", "思维链", "酒馆模型协议"}
        style = _STYLE.search(title) or _STYLE.search(content)
        parts = []
        extra = row.get("extra")
        ui = extra.get("destined_ui") if isinstance(extra, dict) else None
        if isinstance(ui, dict) and (ui.get("section") in ("system", "model") or ui.get("protected") is True):
            protocol = "酒馆模型协议" if ui.get("section") == "model" else "酒馆输出协议"
            segments = [(content, protocol, True)]
        else:
            segments = _segments(content)
        for segment, (fragment, reason, blocked) in enumerate(segments):
            if not fragment.strip():
                continue
            segment_id = f"p{index}-{segment}"
            style_fragment = bool(_STYLE.search(fragment))
            if not reason and not blocked and (scoped or hard_name):
                reason = scoped or name_reason
            elif reason and style_fragment and not blocked:
                reason += "与文风混写，需核对"
            elif not reason and name_reason and not style_fragment and not blocked:
                reason = name_reason
            elif not reason and not (style or style_fragment):
                reason = "用途不明，待核对"
            default = bool(original_enabled and not reason)
            selected, output = default, fragment
            if (edit := by_id.pop(segment_id, None)) is not None:
                output = edit.get("text", fragment)
                if not isinstance(output, str) or len(output) > _OUTPUT_LIMIT:
                    raise ValueError("调整后的预设段落过长或格式有误。")
                selected = edit["enabled"]
                if selected and (blocked or _DYNAMIC.search(output) or _BLOCK.search(output) or _COMMENT.search(output)):
                    raise ValueError("当前段落仍含脚本、酒馆动态宏或完整运行协议。请单独保留纯文风文字。")
            selected = selected and bool(output.strip())
            if selected:
                included.append(output)
            display_reason = reason or ("原预设已关闭" if not original_enabled else "保留文风或叙事文字")
            parts.append({"id": segment_id, "original": fragment, "text": output, "enabled": selected,
                          "defaultEnabled": default, "locked": blocked, "reason": display_reason,
                          "category": _part_category(display_reason, selected, original_enabled, blocked)})
        prompts.append({"id": identifier, "title": title, "originalEnabled": original_enabled,
                        "unscheduled": unscheduled, "role": row.get("role") or "system", "parts": parts})

    if by_id:
        raise ValueError("预设段落已经变化，请重新检查后调整。")
    final = "\n\n".join(included)
    if len(final) > _OUTPUT_LIMIT:
        raise ValueError("保留的预设文字过长。")
    summary = _preset_summary(prompts, len(included))
    return {"orderId": order_id, "orders": orders, "prompts": prompts, "finalText": final,
            "includedCount": len(included), "removedCount": summary["removedCount"], "summary": summary}
