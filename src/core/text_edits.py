"""全站四方向共用的精确局部文本替换协议。"""

from __future__ import annotations

from difflib import get_close_matches

from src.core.safety import sha256_text


def ensure_exclusive_content_edits(
    has_content: bool,
    has_edits: bool,
    *,
    content_field: str = "content",
    edits_field: str = "edits",
) -> None:
    """禁止同时传入全量正文与局部 edits，要求二选一。"""
    if has_content and has_edits:
        raise ValueError(
            f"{content_field} 与 {edits_field} 不能同时传入，请二选一："
            f"全量覆写传 {content_field}，局部替换仅传 {edits_field}。"
        )


def _similar_lines_preview(text: str, old_text: str, *, limit: int = 3) -> str:
    """在 0 命中时定位最接近的候选行，辅助调用方核对原文。"""
    needle = next((line.strip() for line in old_text.splitlines() if line.strip()), old_text.strip())
    if not needle:
        return ""
    numbered: list[tuple[int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if stripped:
            numbered.append((lineno, stripped))
    if not numbered:
        return ""

    # 优先使用 difflib 相似度，再辅以片段子串匹配
    corpus = [line for _, line in numbered]
    matched_lines: list[tuple[int, str]] = []
    seen: set[int] = set()
    for candidate in get_close_matches(needle, corpus, n=limit, cutoff=0.45):
        for lineno, line in numbered:
            if line == candidate and lineno not in seen:
                seen.add(lineno)
                matched_lines.append((lineno, line))
                break
    if len(matched_lines) < limit:
        token = needle[: min(12, len(needle))].casefold()
        for lineno, line in numbered:
            if lineno not in seen and token and token in line.casefold():
                seen.add(lineno)
                matched_lines.append((lineno, line))
                if len(matched_lines) >= limit:
                    break
    if not matched_lines:
        return ""
    previews = " | ".join(
        f"L{lineno}: {line[:80]}{'…' if len(line) > 80 else ''}"
        for lineno, line in matched_lines[:limit]
    )
    return f"最接近的现有行：{previews}。"


def _extract_field(item: dict, camel: str, snake: str, *, index: int):
    has_camel = camel in item and item[camel] is not None
    has_snake = snake in item and item[snake] is not None
    if has_camel and has_snake and item[camel] != item[snake]:
        raise ValueError(f"第 {index + 1} 项局部替换的 {camel} 与 {snake} 取值不一致。")
    if has_camel:
        return True, item[camel]
    if has_snake:
        return True, item[snake]
    return False, None


def apply_text_edits(
    text: str,
    edits: list[dict],
    *,
    expected_sha256: str | None = None,
) -> tuple[str, list[dict]]:
    """按顺序应用精确子串替换，支持 {oldText, newText, replaceAll?}（兼收 old_text/new_text/replace_all）。"""
    if not isinstance(text, str):
        raise ValueError("待编辑正文必须为字符串。")
    if expected_sha256 is not None and str(expected_sha256).strip():
        expected = str(expected_sha256).strip().lower()
        actual = sha256_text(text).lower()
        if actual != expected:
            raise ValueError(
                f"正文 SHA-256 校验冲突（期望 {expected[:12]}…，当前 {actual[:12]}…），"
                "请先读取最新正文后再应用局部替换。"
            )
    if not isinstance(edits, list) or not edits:
        raise ValueError("edits 必须为非空列表，每项需包含 oldText 与 newText。")

    current = text
    receipts: list[dict] = []
    for index, item in enumerate(edits):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index + 1} 项局部替换必须为对象（含 oldText / newText）。")
        has_old, old_text = _extract_field(item, "oldText", "old_text", index=index)
        has_new, new_text = _extract_field(item, "newText", "new_text", index=index)
        has_all, replace_all = _extract_field(item, "replaceAll", "replace_all", index=index)

        if not has_old or not isinstance(old_text, str) or not old_text:
            raise ValueError(f"第 {index + 1} 项局部替换缺少非空字符串 oldText。")
        if not has_new or not isinstance(new_text, str):
            raise ValueError(f"第 {index + 1} 项局部替换缺少字符串 newText（删除请传空字符串 \"\"）。")
        if has_all and not isinstance(replace_all, bool):
            raise ValueError(f"第 {index + 1} 项局部替换的 replaceAll 必须为布尔值。")
        replace_all_flag = bool(replace_all) if has_all else False

        count = current.count(old_text)
        if count == 0:
            preview = _similar_lines_preview(current, old_text)
            raise ValueError(
                f"第 {index + 1} 项局部替换未命中目标文本（oldText 未出现在当前正文中）。{preview}"
            )
        if count > 1 and not replace_all_flag:
            hit_lines: list[int] = []
            pos = 0
            while True:
                found = current.find(old_text, pos)
                if found == -1:
                    break
                hit_lines.append(current.count("\n", 0, found) + 1)
                pos = found + max(1, len(old_text))
            lines_desc = ", ".join(f"L{n}" for n in hit_lines[:12])
            if len(hit_lines) > 12:
                lines_desc += f" 等共 {len(hit_lines)} 处"
            raise ValueError(
                f"第 {index + 1} 项局部替换命中了 {count} 处（行号：{lines_desc}），"
                "请补充前后上下文使匹配唯一，或显式设置 replaceAll=true。"
            )

        if replace_all_flag:
            current = current.replace(old_text, new_text)
            replaced = count
        else:
            current = current.replace(old_text, new_text, 1)
            replaced = 1

        receipts.append({
            "index": index,
            "replacements": replaced,
            "deltaChars": (len(new_text) - len(old_text)) * replaced,
        })

    return current, receipts
