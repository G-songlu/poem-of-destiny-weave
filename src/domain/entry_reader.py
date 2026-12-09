"""Static reading view for worldbook entries. The original remains the authority."""

from __future__ import annotations

import ast
import json
import re
from bisect import bisect_right
from html.parser import HTMLParser


_ROUTING = re.compile(r"^(?:\s*\[(?:WS|DLC|角色|事件|扩展)[\]］])+", re.I)
_EJS = re.compile(
    r"<%(?!%)(?:(?P<ejs_comment>#)|(?P<ejs_kind>[_=-]?))"
    # A closing delimiter in a quoted literal is part of that literal, including in JSON stories.
    r"(?P<ejs_code>(?(ejs_comment)[\s\S]*?|(?:"
    r""""(?:\\[\s\S]|[^"\\\r\n])*"|'(?:\\[\s\S]|[^'\\\r\n])*'|`(?:\\[\s\S]|[^`\\])*`"""
    r"|[\s\S])*?))(?:[-_]?%>|\Z)")
_HTML_BLOCK = re.compile(r"<(?:p|div|article|section|h[1-6]|ul|ol|li|br|table)(?:\s|/?>)", re.I)
_NON_READING = re.compile(
    r"<!--(?:[\s\S]*?-->|[\s\S]*\Z)|"
    r"<(?P<hidden_tag>script|style|template|svg|iframe)\b[^>]*(?:>[\s\S]*?(?:</(?P=hidden_tag)\s*>|\Z)|\Z)", re.I)
_FENCE = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})(?P<fence_format>[^\r\n]*)\r?\n"
                    r"(?P<fence_text>[\s\S]*?)(?:^ {0,3}(?P=fence)[ \t]*\r?$|\Z)", re.M)
# Match the outer construct first. Markup inside a JSON string or a hidden example is never tokenized separately.
_MARKUP = re.compile("|".join(f"(?:{pattern.pattern})" for pattern in (_FENCE, _NON_READING, _EJS)), re.I | re.M)
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_VOICE = re.compile(r"^(?:(?:角色)?语料(?:[一二三四五六七八九十\d]+)?|声部[一二三四五六七八九十\d]+)(?:[·・：:、\s].{1,42})?$")
_BRACKET_HEADING = re.compile(r"^(【[^【】]+】)(?:[：:]\s*(.*))?$")
_UNDERLINE = re.compile(r"^(?:={3,}|-{3,})$")
_RULE_HEADING = re.compile(r"^(={3,}|-{3,})\s+(.+?)\s+\1$")
_SHORT_HEADING = re.compile(r"[\w·与及、]+")
_BOLD_HEADING = re.compile(r"^(?:[-*+]\s+)?\*\*([^*\r\n。！？?!，,；;：:]{1,30}?)\*\*[：:]?$")
_PROFILE_HEADING = re.compile(
    r"(?:基本信息|基础信息|履历|背景故事|人物背景|故事背景|生平传记|外貌描写|外貌特质|外观形象|"
    r"身体数据|人物性格|性格特征|性格特点|性格|语言风格|五维性格模型|性相关|目标动机|战斗能力|战斗风格|"
    r"喜好与厌恶|与[^。！？：:]{1,35}的关系|力量与日常生活|亲密与关系态度|当前战斗参数|首次生成约束|好感度与关系演绎说明|世界观与文风锚定|能力属性|装备|登神长阶)(?:[（(][^）)]+[）)])?")
_TRAIT_CHAPTER = re.compile(
    r"(?:背景故事|人物背景|故事背景|生平传记|外貌描写|外貌特质|外观形象|"
    r"人物性格|性格特征|性格特点|性格|喜好与厌恶|目标动机|亲密与关系态度|与[^。！？：:]{1,35}的关系)(?:[（(][^）)]+[）)])?")
_PROFILE_SUBHEADING = re.compile(
    r"出身|关键经历|当前状态|整体印象|面部特征|发色与瞳色|衣着装饰|显著特征|特殊体征|"
    r"性态度|人形|龙形|厌恶|补充|短期目标|长期目标|长期倾向|核心驱动|好感\s+.+")
_VOICE_SCENE = re.compile(r"(?:面对|对|被|独处|听说|思考|公开|私下).{0,36}")
_MACHINE = re.compile(
    r"^\s*(?:(?:const|var|let)\s+[\w$]+\s*=|(?:async\s+)?function\s*\*?\s*(?:[\w$]+\s*)?\(|"
    r"class\s+[\w$]+\s*(?:\{|extends\s+)|export\s+(?:default\b|const\b|let\b|var\b|function\b|class\b|[\{*])|"
    r"import(?:\s+.+\s+from\s+|\s*[\x22'(])|(?:module\.exports|exports\.[\w$]+)\s*=|"
    r"(?:getvar|setvar|getLocalVar|setLocalVar|getGlobalVar|setGlobalVar|require)\s*\(|"
    r"(?:if|for|while|switch|catch)\s*\(|(?:else|try|finally)\s*\{|"
    r"(?:return|throw)\b\s*(?=[({\[\x22'\x60;]|[\w$.]+\s*[;(])|"
    r"(?:console|document|window|globalThis)\s*(?:\[\s*[\x22']|\.\s*[\w$]+\s*(?:[.(=;\[]|\Z))|"
    r"[\x22'][^\x22']+[\x22']\s*:\s*[{\[]|/\*|//|(?i:javascript):\s*(?=\S))")
_DATA_START = re.compile(r"""
    \s*(?:
        \{\s*(?:["']|[\w$]+\s*:|\Z)
        | \[\s*(?:[\[{"']|(?:-?\d+(?:\.\d+)?|true|false|null)\s*(?=,|\Z)|\Z)
    )
""", re.VERBOSE)
_DIRECTIVE = re.compile(r"\s*@@[\w-]+(?:\s.*)?")
_WRAPPER = re.compile(r"^\s*</?(?:char_info|character|character_info|worldbook|lore)>\s*$", re.I)
_TEXT_KEY = re.compile(r"^(?:name|title|description|bio|background|personality|appearance|"
                       r"dialogue|dialog|quote|text|content|story|lore|voice|examples?)$", re.I)
_JS_TOKEN = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|"(?:\\[\s\S]|[^"\\])*"|"""
    r"""'(?:\\[\s\S]|[^'\\])*'|`(?:\\[\s\S]|[^`\\])*`|"""
    r"(?P<literal>\b(?:const|let|var)\s+[\w$]+\s*=\s*)(?=[{\[])")
_TITLE_KEYS = ("title", "heading", "标题", "篇名", "章节名")
_BODY_KEYS = ("content", "text", "body", "正文", "内容")
_DECODER = json.JSONDecoder()


class _HTMLText(HTMLParser):
    """Read literal text and structural breaks only. Never instantiate source HTML."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if re.fullmatch(r"h[1-6]", tag):
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag in {"p", "div", "li", "br", "section", "article", "tr"}:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append(" ")
        elif tag in {"user", "char"}:
            self.parts.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "li", "section", "article", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def _natural_prefix(text: str) -> tuple[str, bool]:
    lines = []
    offset, partial = 0, False
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if _MACHINE.match(body) or (body.lstrip().startswith(("{", "[")) and _DATA_START.match(text, offset)):
            if lines and lines[-1].rstrip().endswith((":", "：")):
                lines.pop()
            return "".join(lines), True
        offset += len(line)
        if _DIRECTIVE.fullmatch(body):
            partial = True
        else:
            lines.append(line)
    return "".join(lines), partial


def is_display_text(value: str) -> bool:
    """Whether a field can be displayed as human text without trimming recognizable source."""
    return bool(value.strip()) and not _MARKUP.search(value) and not _natural_prefix(value)[1]


def _inline_output(match: re.Match) -> bool:
    if match["ejs_kind"] not in ("=", "-"):
        return False
    text = match.string
    start = text.rfind("\n", 0, match.start()) + 1
    end = text.find("\n", match.end())
    return bool(text[start:match.start()].strip() or text[match.end():None if end < 0 else end].strip())


def _fenced_prose(match: re.Match) -> str:
    body = match["fence_text"]
    if match["fence_format"].strip().lower() in {"text", "plaintext", "markdown", "md", "yaml", "yml", ""} and is_display_text(body):
        return body
    return ""


def _json_prose(text: str) -> str:
    def replace(match):
        if match["fence"]:
            return _fenced_prose(match)
        return "〔酒馆动态值〕" if _inline_output(match) else ""

    # Preserve the decoded field's exact line endings and literal backslashes outside removed source spans.
    return _natural_prefix(_MARKUP.sub(replace, text))[0]


def _section_heading(line, before, after, character):
    label = line.strip()
    if not label:
        return None
    if mark := _HEADING.fullmatch(label):
        return mark[2], len(mark[1]), "", False
    if mark := _RULE_HEADING.fullmatch(label):
        return mark[2], 1, "", False
    if mark := _BRACKET_HEADING.fullmatch(label):
        return mark[1], None, mark[2] or "", False
    if character and after.strip() and (mark := _BOLD_HEADING.fullmatch(label)):
        return mark[1].strip(), None, "", False
    # Setext-style headings require a title-like line; a rule after a paragraph is only a separator.
    if (not before.strip() and _UNDERLINE.fullmatch(after.strip()) and len(label) <= 50
            and not re.search(r'[。！？?!：:，,；;]|^[-*>“"]', label)):
        return label, 1 if after.lstrip().startswith("=") else 2, "", True
    if len(label) > 70 or label.startswith(("-", "*", ">", '"', "“", "'")):
        return None
    if label.endswith((":", "：")) and label[:-1].rstrip():
        return label[:-1].rstrip(), None, "", False
    if _VOICE.fullmatch(label) or (character and (_PROFILE_HEADING.fullmatch(label) or _PROFILE_SUBHEADING.fullmatch(label))):
        return label, None, "", False
    before_clean = before.strip()
    if (after.strip() and len(label) <= 18 and _SHORT_HEADING.fullmatch(label)
            and (not before_clean
                 or character and _is_profile_chapter(before_clean.rstrip(":："))
                 or character and _VOICE_SCENE.fullmatch(label) and after.lstrip().startswith(("“", '"', "-")))):
        return label, None, "", False
    return None


def _is_profile_chapter(label):
    name = label.removeprefix("【").removesuffix("】")
    return bool(_PROFILE_HEADING.fullmatch(name) or _VOICE.fullmatch(name))


def _sections(text, conditional=False, *, character="", levels=None):
    if _HTML_BLOCK.search(text):
        parser = _HTMLText()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    heading, lines, depth = "", [], 0
    result = []

    def flush():
        first = next((index for index, line in enumerate(lines) if line.strip()), len(lines))
        last = len(lines) - next((index for index, line in enumerate(reversed(lines)) if line.strip()), 0)
        if first < last or heading:
            result.append({"heading": heading, "text": "\n".join(lines[first:last]),
                           **({"depth": depth} if depth else {}), **({"conditional": True} if conditional else {})})

    source_lines = text.splitlines()
    headings = {}
    for index, line in enumerate(source_lines):
        parsed = _section_heading(line, source_lines[index - 1] if index else "",
                                  source_lines[index + 1] if index + 1 < len(source_lines) else "", character)
        if parsed:
            indent = len(line.expandtabs(4)) - len(line.lstrip().expandtabs(4))
            headings[index] = (*parsed, indent)
    primary_indent = min((indent for label, level, _, _, indent in headings.values()
                          if level is None and not label.startswith("【") and _is_profile_chapter(label)),
                         default=None) if character else None

    def next_content_indent(start_index: int) -> int | None:
        for cursor in range(start_index + 1, len(source_lines)):
            raw = source_lines[cursor]
            stripped_line = raw.strip()
            if not stripped_line or _WRAPPER.fullmatch(raw) or _UNDERLINE.fullmatch(stripped_line) or stripped_line == "***":
                continue
            return len(raw.expandtabs(4)) - len(raw.lstrip().expandtabs(4))
        return None

    if levels is None:
        levels = []
    chapter_rank = levels[0] if levels else None
    chapter_indent = None
    chapter_level = None
    chapter_indented = False
    chapter_is_trait = False
    voice_indent = None
    skip_next = False
    for index, line in enumerate(source_lines):
        stripped = line.strip()
        if skip_next or _WRAPPER.fullmatch(line) or _UNDERLINE.fullmatch(stripped) or stripped == "***":
            skip_next = False
            continue
        if index in headings:
            flush()
            heading, level, remainder, skip_next, indent = headings[index]
            is_bold = bool(_BOLD_HEADING.fullmatch(stripped))
            has_colon = stripped.endswith((":", "："))
            next_indent = next_content_indent(index)
            chapter = _is_profile_chapter(heading)
            indented_block = next_indent is not None and next_indent > indent
            if character and chapter:
                rank = 0
                chapter_rank = rank
                chapter_indent = indent
                chapter_level = level
                chapter_indented = indented_block
                chapter_is_trait = bool(_TRAIT_CHAPTER.fullmatch(heading.strip("【】")))
            elif chapter_rank is not None and _PROFILE_SUBHEADING.fullmatch(heading.strip("【】")):
                rank = chapter_rank + 1
            elif level is not None:
                if character and chapter_level is not None and chapter_rank is not None:
                    if level > chapter_level:
                        rank = chapter_rank + (level - chapter_level)
                    else:
                        rank = 0
                        chapter_rank = None
                        chapter_indent = None
                        chapter_level = None
                        chapter_indented = False
                        chapter_is_trait = False
                else:
                    rank = (level - 1) * 2
                    if rank == 0:
                        chapter_rank = None
                        chapter_indent = None
                        chapter_level = None
                        chapter_indented = False
                        chapter_is_trait = False
            elif chapter_rank is not None and voice_indent == indent and not indented_block:
                rank = chapter_rank + 1
            elif primary_indent is not None and heading == character:
                rank = max(indent, primary_indent) * 2
            elif (character and chapter_rank is not None and chapter_is_trait and level is None
                  and not heading.startswith("【")
                  and (
                      chapter_level is not None
                      or is_bold
                      or (chapter_indent is not None and indent == chapter_indent
                          and not chapter_indented
                          and not indented_block
                          and (has_colon or _SHORT_HEADING.fullmatch(heading)))
                  )):
                rank = chapter_rank + 1
            elif (character and primary_indent is not None and level is None
                  and not heading.startswith("【") and not is_bold
                  and indent == primary_indent and indented_block
                  and chapter_level is None
                  and not (chapter_rank is not None and chapter_is_trait
                           and chapter_indent == indent and not chapter_indented)):
                rank = 0
                is_trait = bool(_TRAIT_CHAPTER.match(heading.strip("【】")))
                chapter_rank = rank if is_trait else None
                chapter_indent = indent if is_trait else None
                chapter_level = None
                chapter_indented = is_trait
                chapter_is_trait = is_trait
                voice_indent = None
            else:
                rank = indent * 2
                if rank == 0:
                    chapter_rank = None
                    chapter_indent = None
                    chapter_level = None
                    chapter_indented = False
                    chapter_is_trait = False
            while levels and levels[-1] >= rank:
                levels.pop()
            depth = len(levels)
            levels.append(rank)
            if chapter:
                voice_indent = indent if _VOICE.fullmatch(heading) else None
            lines = [remainder] if remainder else []
        else:
            lines.append(line)
    flush()
    return result


def _json_sections(node, path=(), *, paired_only=False, extra_keys=()):
    """Only display named text values. Other fields remain available in the original."""
    if isinstance(node, dict):
        title_key = next((k for k in _TITLE_KEYS if isinstance(node.get(k), str) and node[k].strip()), None)
        body_key = next((k for k in _BODY_KEYS if isinstance(node.get(k), str) and node[k].strip()), None)
        consumed = set()
        if title_key and body_key:
            body = _json_prose(node[body_key])
            if body.strip():
                yield {"heading": _json_prose(node[title_key]).strip(), "text": body}
            consumed.update((title_key, body_key))
        for key, value in node.items():
            if key not in consumed:
                yield from _json_sections(value, (*path, key), paired_only=paired_only, extra_keys=extra_keys)
    elif isinstance(node, list):
        for value in node:
            yield from _json_sections(value, path, paired_only=paired_only, extra_keys=extra_keys)
    elif not paired_only and isinstance(node, str) and path and node.strip():
        key = path[-1]
        if not (_TEXT_KEY.fullmatch(key) or key.lower().replace("-", "_") in extra_keys
                or re.fullmatch(r"[\u3400-\u9fff·、（）]{1,32}", key)):
            return
        if node.lstrip().startswith(("http://", "https://", "data:")):
            return
        body = _json_prose(node)
        if body.strip() and not body.lstrip().startswith("<"):
            yield {"heading": " · ".join(part for part in path if is_display_text(part)), "text": body}


def _literal_assignments(code):
    # Accept a complete JSON literal assignment only. Expressions, functions, comments and
    # runtime mutations are not evaluated, even when they mention recognisable field names.
    end = 0
    for match in _JS_TOKEN.finditer(code):
        if not match.lastgroup or match.end() <= end:
            continue
        try:
            node, end = _DECODER.raw_decode(code, match.end())
            rest = code[end:]
            if not rest.strip() or rest.lstrip(" \t").startswith((";", "\r", "\n")):
                yield node
        except (ValueError, RecursionError):
            continue


def signed_profile_author(content: str, name: str) -> str | None:
    if '"author"' not in content:
        return None
    source = _NON_READING.sub("", _FENCE.sub("", content))
    signed = set()
    for block in _EJS.finditer(source):
        if block["ejs_kind"] not in ("", "_"):
            continue
        for node in _literal_assignments(block["ejs_code"]):
            if not isinstance(node, dict) or node.get("characterName") != name:
                continue
            metadata = node.get("metadata")
            author = metadata.get("author") if isinstance(metadata, dict) else None
            if isinstance(author, str) and 0 < len(author.strip()) <= 120 and len(author.splitlines()) == 1:
                signed.add(author.strip())
    return signed.pop() if len(signed) == 1 else None


def reading_view(title: str, source: str) -> dict:
    view = {"title": _ROUTING.sub("", title).strip() or title, "sections": [], "partial": False}
    character = ""
    if re.search(r"[\[【]角色(?:档案)?[\]】］]", title):
        character = re.sub(r"^(?:[\[【][^\]】］]+[\]】］])+", "", view["title"]).split("（", 1)[0].split("(", 1)[0].strip()
    stripped = source.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            value, end = _DECODER.raw_decode(stripped)
        except (ValueError, RecursionError):
            if _DATA_START.match(stripped):
                return {**view, "partial": True}
        else:
            # A bracketed label can be followed by ordinary text. Only use completed JSON on
            # its own, before a new paragraph, or when the opening is recognizably structured.
            tail = stripped[end:]
            separated = re.match(r"[ \t]*\r?\n", tail)
            if not tail.strip() or separated or _DATA_START.match(stripped):
                try:
                    view["sections"] = list(_json_sections(value))
                except RecursionError:
                    view["sections"] = []
                view["partial"] = True
                if not (separated and tail.strip()):
                    return view
                source = tail

    # Literal fenced examples and code-only elements belong in the original, including any EJS they mention.
    def replace_markup(match):
        if match["fence"]:
            return "\n" + _fenced_prose(match) + "\n"
        if match["ejs_code"] is not None:
            return "〔酒馆动态值〕" if _inline_output(match) else match[0]
        return "\n"

    text, markup = _MARKUP.subn(replace_markup, source)
    view["partial"] |= bool(markup)
    # The newline on each side of a stand-alone template separates independent fragments.
    # Inline computed or conditional lines cannot be attributed as a verbatim sentence.
    offset, conditional_depth = 0, 0
    levels = []

    def add(fragment):
        if not fragment.strip():
            return
        prose, partial = _natural_prefix(fragment)
        view["partial"] |= partial
        view["sections"].extend(_sections(prose, conditional_depth > 0, character=character, levels=levels))

    for token in _EJS.finditer(text):
        if token.start() < offset:
            continue
        start_line = text.rfind("\n", offset, token.start()) + 1
        end_line = text.find("\n", token.end())
        end_line = len(text) if end_line == -1 else end_line
        before = text[max(start_line, offset):token.start()]
        after = text[token.end():end_line]
        inline = bool(before.strip() or after.strip())
        add(text[offset:max(start_line, offset)] if inline else text[offset:token.start()])
        offset = end_line if inline else token.end()
        view["partial"] = True
        code = token["ejs_code"].strip().strip("_").strip()
        if token["ejs_comment"] is None and token[0].endswith("%>"):
            for node in _literal_assignments(code):
                for section in _json_sections(node, paired_only=True):
                    if conditional_depth:
                        section["conditional"] = True
                    view["sections"].append(section)
            leading = re.match(r"^(?:}\s*;?\s*)+", code)
            if leading:
                conditional_depth = max(0, conditional_depth - leading[0].count("}"))
            if re.search(r"(?:\b(?:if|for|while)\s*\([^;\n]*\)|\belse)\s*\{\s*$", code):
                conditional_depth += 1
    add(text[offset:])
    return view


_EVENT_FIELD_LABELS = {
    "trigger": "触发条件", "conditions": "触发条件", "trigger_conditions": "触发条件", "trigger_condition": "触发条件",
    "stage": "阶段", "phase": "阶段", "branch": "剧情分支", "branches": "剧情分支",
    "objective": "阶段目标", "description": "事件叙述", "scene": "场景", "title": "名称",
    "requirements": "要求", "outcome": "结果", "result": "结果", "next_stage": "下一阶段",
}
_EVENT_CONTROL_KEYS = {"updatevariable", "variables", "patch", "operation", "op", "path", "value", "后处理"}
_EVENT_VALUE = "\ue001"
_JS_STRING = r"""(?:"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*')"""
_JS_SCOPES = re.compile(rf"/\*[\s\S]*?\*/|//[^\n]*|{_JS_STRING}|`(?:\\.|[^`\\])*`|(?P<brace>[{{}}])")
_EVENT_IDENTIFIER = r"[^\W\d]\w*"
_EVENT_CONST = re.compile(rf"^[ \t]*(?:{{[ \t]*)?const\s+({_EVENT_IDENTIFIER}|\[[\w\s,]+\])\s*=\s*", re.M)
_EVENT_STRING_MAP = re.compile(
    rf"(?P<array>\[(?:\s*(?:{_JS_STRING}|,))*\s*\])"
    rf"\.map\(\s*(?P<arg>{_EVENT_IDENTIFIER})\s*=>\s*`\$\{{(?P<prefix>{_EVENT_IDENTIFIER})\}}"
    rf"(?P<separator>[-_· ])\$\{{(?P=arg)\}}`\s*\)\s*;")
_EVENT_ARRAY = re.compile(rf"(\[(?:\s*(?:{_JS_STRING}|[\[\],]))*\s*\])\s*;")
_EVENT_STRING = re.compile(rf"({_JS_STRING})\s*;")
_EVENT_TERNARY = re.compile(rf"(?:(?:{_EVENT_IDENTIFIER})\s*===\s*{_JS_STRING}\s*\?\s*"
                            rf"(?P<option>{_JS_STRING})\s*:\s*)")
_EVENT_PATCH = re.compile(r'\{\s*"op"\s*:\s*"(?:add|insert|remove|replace|move|copy|test)"')


def _event_literals(source: str):
    values, names_helpers, ambiguous = {}, set(), set()

    def record(key, value):
        if key in values and values[key] != value:
            ambiguous.add(key)
        else:
            values[key] = value

    for block in _EJS.finditer(source):
        if block["ejs_comment"] or block["ejs_kind"] not in ("", "_"):
            continue
        code = block["ejs_code"].strip()
        # Some authors wrap their declarations in one private block inside EJS.
        depth = -int(code.startswith("{"))
        tokens = iter(_JS_SCOPES.finditer(code))
        token = next(tokens, None)
        for match in _EVENT_CONST.finditer(code):
            # Offset of 'const', not the start of a potential outer brace.
            start = code.index("const", match.start(), match.end())
            while token and token.end() <= start:
                if token["brace"]:
                    depth += 1 if token["brace"] == "{" else -1
                token = next(tokens, None)
            if depth or token and token.start() <= start < token.end():
                continue
            key, right = match[1], match.end()
            try:
                if key.startswith("[") and (mapped := _EVENT_STRING_MAP.match(code, right)):
                    prefix = values.get(mapped["prefix"])
                    columns = [word.strip() for word in key[1:-1].split(",")]
                    items = ast.literal_eval(mapped["array"])
                    if isinstance(prefix, str) and len(items) == len(columns) and all(columns):
                        for name, item in zip(columns, items):
                            record(name, prefix + mapped["separator"] + item)
                elif not key.startswith("["):
                    literal = _EVENT_ARRAY.match(code, right) or _EVENT_STRING.match(code, right)
                    if literal:
                        record(key, ast.literal_eval(literal[1]))
                    elif re.match(rf"({_EVENT_IDENTIFIER})\s*=>\s*\1\.length\s*\?\s*\1"
                                  r"\.map\(\(\[,\s*(\w+)\]\)\s*=>\s*\2\)\.join\(['\"]、['\"]\)"
                                  r"\s*:\s*['\"]无['\"]\s*;", code[right:]):
                        names_helpers.add(key)
            except (SyntaxError, ValueError, TypeError, RecursionError):
                continue
    return {key: value for key, value in values.items() if key not in ambiguous}, names_helpers


def _event_expression(expression: str, values: dict, names_helpers: set):
    if isinstance(value := values.get(expression), str):
        return value
    if (match := re.fullmatch(rf"({_EVENT_IDENTIFIER})\.length", expression)) and isinstance(values.get(match[1]), list):
        return str(len(values[match[1]]))
    if (match := re.fullmatch(rf"({_EVENT_IDENTIFIER})\(({_EVENT_IDENTIFIER})\)", expression)) and match[1] in names_helpers:
        rows = values.get(match[2])
        if isinstance(rows, list) and all(isinstance(row, list) and len(row) == 2 and isinstance(row[1], str) for row in rows):
            return "、".join(row[1] for row in rows)
    options = []
    while (alternative := _EVENT_TERNARY.match(expression)):
        options.append(ast.literal_eval(alternative["option"]))
        expression = expression[alternative.end():]
    if options and re.fullmatch(_JS_STRING, expression):
        return "／".join(dict.fromkeys([*options, ast.literal_eval(expression)]))
    return None


def _event_prose(line):
    if _EVENT_VALUE not in line:
        return line
    # Drop the incomplete clause as a unit. Remaining clauses still read in source order.
    # A field whose entire value is runtime data belongs only in the original entry.
    if re.match(r"^(?:[-*]\s*)?[^：:，。]{1,26}[：:]\s*" + _EVENT_VALUE, line):
        return ""
    return "".join(clause for clause in re.findall(r"[^，。；！？]+[，。；！？]?", line)
                   if _EVENT_VALUE not in clause).strip(" ，；")


def event_reading_sections(content: str) -> list[dict]:
    """Recover authored prose and literal documentary examples without running EJS."""
    values, names_helpers = _event_literals(content)
    unknown = []

    def keep_literal(match):
        if match["fence"]:
            return _fenced_prose(match)
        if not _inline_output(match):
            return ""
        expression = match["ejs_code"].strip().rstrip(";").strip()
        start_of_line = content.rfind("\n", 0, match.start()) + 1
        in_patch = _EVENT_PATCH.search(content, start_of_line, match.start())
        try:
            value = None if in_patch and _EVENT_TERNARY.match(expression) else _event_expression(expression, values, names_helpers)
        except (SyntaxError, ValueError):
            value = None
        if value is not None:
            return value
        unknown.append(match[0])
        return f"{_EVENT_VALUE}{len(unknown) - 1}{_EVENT_VALUE}"

    text = _MARKUP.sub(keep_literal, content)
    text = re.sub(r"^[ \t]*</?UpdateVariable\b[^>\n]*>[ \t]*$", "", text, flags=re.I | re.M)
    blocks = re.findall(r"<event\b[^>]*>([\s\S]*?)</event\s*>", text, re.I)
    explicit = len(blocks) > 1
    sections = []
    for index, block in enumerate(blocks or [text], 1):
        heading = f"阶段 {index}" if explicit else "事件叙述"
        fields, signal_patches, label, buffer = [], [], "", []
        skip = False

        def flush():
            prose = "\n".join(buffer).strip()
            if prose:
                fields.append({"label": label, "text": prose})
            buffer.clear()

        for raw in block.splitlines():
            line = raw.strip()
            if patch := _EVENT_PATCH.search(line):
                example = re.sub(f"{_EVENT_VALUE}(\\d+){_EVENT_VALUE}", lambda m: unknown[int(m[1])], line[patch.start():])
                condition = line[:patch.start()].strip(" -：:")
                condition = re.sub(r"<user>|\{\{\s*user\s*}}", "玩家", condition, flags=re.I)
                signal_patches.append({"condition": _event_prose(condition), "code": example.rstrip(",")})
                continue
            if _EVENT_VALUE in line:
                line = _event_prose(re.sub(f"{_EVENT_VALUE}\\d+{_EVENT_VALUE}", _EVENT_VALUE, line))
                if not line:
                    continue
            if not line:
                if buffer and buffer[-1]:
                    buffer.append("")
                continue
            if line.startswith(("{", "}", "[{", "]", "/*", "//", "(IMPORTANT:")):
                continue
            line = re.sub(r"<user>|\{\{\s*user\s*}}", "玩家", line, flags=re.I)
            line = re.sub(r"<短键>", "简称", line)
            if "<UpdateVariable" in line or re.match(r"^[- ]*(?:JSON Patch|\`{3})", line, re.I):
                before = re.split(r"(?:必须)?[在于]\s*<UpdateVariable", line)[0]
                line = before.strip(" -：:，。")
                if not line or "操作" in line:
                    continue
            tag = re.match(r"^<([\w-]{1,28})>(.*)$", line)
            marker = re.match(r"^[【\[]([^】\]]{1,40})[】\]](.*)$", line)
            pair = re.match(r"^(?:[-*]\s*)?([^：:<>，。！？]{1,26})[：:]\s*(.*)$", line)
            if tag or marker or pair:
                name, value = (tag or marker or pair).groups()
                if tag and ("</" + name + ">") in value:
                    value = value.split("</" + name + ">", 1)[0]
                key = name.strip().lower().replace("-", "_")
                flush()
                skip = key in _EVENT_CONTROL_KEYS
                label = _EVENT_FIELD_LABELS.get(key, "说明" if key.isascii() else name)
                if not skip and (label == "阶段" or label.startswith("阶段") and marker) and label != "阶段目标":
                    heading = value or label
                    label = ""
                    value = ""
                if value and not skip:
                    buffer.append(value)
                continue
            if not skip and not line.startswith("</") and not _MACHINE.match(line):
                buffer.append(line)
        flush()
        if fields or signal_patches:
            sections.append({"title": heading, "fields": fields, "signalPatches": signal_patches})
    return sections


_COMMAND_MARKER = re.compile(r"<!--\s*SYSTEM_COMMAND_(START|END)\s*-->", re.I)
_CHECKPOINT_COMMENT = re.compile(r"<!--\s*checkPoint\s*:\s*(.*?)\s*-->", re.I | re.S)
_LAYOUT_TAG = re.compile(r"</?(?:p|div|article|section|h[1-6]|ul|ol|li|br|table|tr|td|th|a|span|strong|em|img|"
                         r"event|char_info|character|character_info|worldbook|lore)\b[^>]*>", re.I)
_CONTROL_WRAPPER = re.compile(r"\s*</?UpdateVariable\b[^>]*>\s*", re.I)
_LAYOUT_ATTR = re.compile(r"^\s*(?:[-*]\s*)?([^：:<>，。！？]{1,26})[：:]\s*(.*)$")
_TRIGGER_FIELDS = {"触发", "触发条件", "启动条件", "开启条件", "前置", "前置条件", "条件", "要求", "限制", "生效条件"}
_BRANCH_FIELDS = {"阶段", "当前阶段", "分支", "剧情分支", "分支条件", "下一阶段", "当前进度", "结果"}


def arrangement_fragments(title: str, source: str, *, event: bool) -> list[dict]:
    """Project static text into anchored, non-executable pieces for a reading arrangement."""
    source_lines = source.split("\n")
    offsets = [0]
    for line in source_lines:
        offsets.append(offsets[-1] + len(line) + 1)
    fragments = []

    def add(kind, start, end, text="", label="", conditional=False):
        item = {"kind": kind, "lineStart": start + 1, "lineEnd": end + 1,
                "start": offsets[start], "end": min(offsets[end + 1], len(source)), "text": text}
        if label:
            item["label"] = label
        if conditional:
            item["conditional"] = True
        fragments.append(item)

    raw = source.lstrip()
    if raw.startswith(("{", "[")) and _DATA_START.match(raw):
        try:
            value, end = _DECODER.raw_decode(raw)
            if not raw[end:].strip():
                for item in _json_sections(value, extra_keys=_EVENT_FIELD_LABELS if event else ()):
                    kind = "paragraph"
                    if event:
                        key = item["heading"].split(" · ")[-1].lower().replace("-", "_")
                        normalized = _EVENT_FIELD_LABELS.get(key, key)
                        kind = ("signal" if key in _EVENT_CONTROL_KEYS else "trigger" if normalized in _TRIGGER_FIELDS
                                else "branch" if normalized in _BRANCH_FIELDS else "story")
                    add(kind, 0, len(source_lines) - 1, item["text"], item["heading"])
                if fragments:
                    return _numbered_fragments(fragments)
                add("source", 0, len(source_lines) - 1, label="结构化原文无可辨认的独立正文")
                return _numbered_fragments(fragments)
        except (ValueError, RecursionError):
            add("damaged", 0, len(source_lines) - 1, label="开头的结构化原文无法完整解析")
            return _numbered_fragments(fragments)

    # Keep line numbers even when a removed token spans several lines.
    masks = list(source)
    inserts, commands, checkpoints, switches = {}, {}, {}, {}
    values, helpers = _event_literals(source) if event else ({}, set())
    for token in _MARKUP.finditer(source):
        first = bisect_right(offsets, token.start()) - 1
        last = bisect_right(offsets, token.end() - 1) - 1
        for index in range(token.start(), token.end()):
            if masks[index] not in "\r\n":
                masks[index] = "\x00"
        if token["fence"]:
            if prose := _fenced_prose(token):
                first_body = bisect_right(offsets, token.start("fence_text")) - 1
                last_body = bisect_right(offsets, token.end("fence_text") - 1) - 1
                if prose.strip():
                    add("story" if event else "paragraph", first_body, last_body, prose.rstrip("\r\n"))
            elif not token[0].splitlines()[-1].strip().startswith(token["fence"][0] * 3) or last == first:
                add("damaged", first, last, label="围栏原文在此结束前未闭合")
            else:
                add("source", first, last, label="原文示例或代码围栏")
        elif token["ejs_code"] is None:
            if command := _COMMAND_MARKER.fullmatch(token[0]):
                commands[first] = command[1].upper() == "START"
            elif event and (point := _CHECKPOINT_COMMENT.fullmatch(token[0])) and is_display_text(point[1]):
                checkpoints[first] = (last, point[1])
            elif token[0].startswith("<!--") and not token[0].endswith("-->"):
                add("damaged", first, last, label="原文注释未闭合")
            elif token["hidden_tag"]:
                add("source", first, last, label="嵌入式原文源码")
        elif not token[0].endswith("%>"):
            add("damaged", first, last, label="原文模板未闭合")
        elif _inline_output(token):
            expression = token["ejs_code"].strip().rstrip(";").strip()
            try:
                static = _event_expression(expression, values, helpers) if event else None
                if static is not None and not is_display_text(static):
                    static = None
            except (SyntaxError, ValueError):
                static = None
            inserts[token.start()] = static if static is not None else "〔酒馆动态值〕"
            if static is None:
                add("runtime", first, last, label="酒馆运行时生成此处的值")
        elif not token["ejs_comment"]:
            code = token["ejs_code"].strip()
            if code and code.strip("{}; \r\n\t"):
                branch = re.match(r"^(?:}\s*;?\s*)*(?:if\b|else\b)", code)
                add("runtime", first, last, label="酒馆分支条件" if branch and event else "酒馆控制段")
            if closing := re.match(r"^(?:}\s*;?\s*)+", code):
                switches[last] = switches.get(last, 0) - closing[0].count("}")
            if re.search(r"(?:\b(?:if|for|while)\s*\([^;\n]*\)|\belse)\s*\{\s*$", code):
                switches[last] = switches.get(last, 0) + 1
            if not event:
                for node in _literal_assignments(code):
                    for item in _json_sections(node, paired_only=True):
                        add("paragraph", first, last, item["text"], item["heading"], conditional=True)

    for offset, literal in inserts.items():
        masks[offset] = literal
    lines = "".join(masks).replace("\x00", "").split("\n")
    name = _ROUTING.sub("", title).strip() or title
    buffer = []
    inherited = "story" if event else "paragraph"
    group_start, group_kind, group_conditional = 0, inherited, False
    conditional_depth = 0
    command = False
    voice_chapter = False
    machine_start = None

    def flush():
        if buffer:
            add(group_kind, group_start, group_start + len(buffer) - 1, "\n".join(buffer), conditional=group_conditional)
            buffer.clear()

    def flush_machine(end):
        nonlocal machine_start
        if machine_start is not None:
            add("source", machine_start, end, label="原文代码或酒馆指令")
            machine_start = None

    for index, line in enumerate(lines):
        line = _LAYOUT_TAG.sub("", line.rstrip("\r"))
        if _CONTROL_WRAPPER.fullmatch(line):
            line = ""
        stripped = line.strip()
        conditional_depth = max(0, conditional_depth + switches.get(index, 0))
        if index in commands:
            flush()
            command = commands[index]
        if index in checkpoints:
            flush()
            last, point = checkpoints[index]
            add("branch", index, last, point, "检查点", bool(conditional_depth))
        if not stripped or _UNDERLINE.fullmatch(stripped) or stripped == "***":
            flush()
            if not source_lines[index].strip():
                flush_machine(index - 1)
            continue
        if _DIRECTIVE.fullmatch(line):
            flush()
            add("source", index, index, label="酒馆条目指令")
            continue
        if not event and (_MACHINE.match(line) or _DATA_START.match(line)) and machine_start is None:
            flush()
            machine_start = index
        if machine_start is not None:
            continue
        kind, label = inherited, ""
        if event:
            field = _LAYOUT_ATTR.match(line)
            key = field[1].lower().strip() if field else ""
            normalized = _EVENT_FIELD_LABELS.get(key, key)
            if command or _EVENT_PATCH.search(line) or key in _EVENT_CONTROL_KEYS:
                kind = "signal"
            elif normalized in _TRIGGER_FIELDS:
                inherited = kind = "trigger"
            elif normalized in _BRANCH_FIELDS:
                inherited = kind = "branch"
                if normalized in {"阶段", "当前阶段"} and field[2].strip():
                    label = field[2].strip()
            elif field and not line.startswith((" ", "\t")):
                inherited = kind = "story"
            if _MACHINE.match(line) or (_DATA_START.match(line) and not _EVENT_PATCH.search(line)) or re.fullmatch(r"[{}\[\],;]+", stripped):
                flush()
                add("source", index, index, label="事件控制原文")
                continue
        else:
            next_line = lines[index + 1] if index + 1 < len(lines) else ""
            heading = _section_heading(line, lines[index - 1] if index else "",
                                       next_line, name)
            if heading:
                label = heading[0]
                if _is_profile_chapter(label):
                    voice_chapter = bool(_VOICE.fullmatch(label.strip("【】")))
            elif voice_chapter and len(stripped) <= 18 and _SHORT_HEADING.fullmatch(stripped) and next_line.lstrip().startswith(("“", '"', "「", "『", "-")):
                label = stripped
        if label:
            flush()
            add("heading", index, index, line.strip(), label, bool(conditional_depth))
            continue
        if buffer and (group_kind != kind or group_conditional != bool(conditional_depth)):
            flush()
        if not buffer:
            group_start, group_kind, group_conditional = index, kind, bool(conditional_depth)
        buffer.append(line)
    flush()
    flush_machine(len(lines) - 1)
    return _numbered_fragments(fragments)


def _numbered_fragments(fragments: list[dict]) -> list[dict]:
    fragments.sort(key=lambda item: item["lineStart"])
    return [{"id": f"p{index}", **item} for index, item in enumerate(fragments, 1)]


_PREVIEW_EJS = re.compile(
    r"<%(?!%)(?:(?P<ejs_comment>#)|(?P<ejs_kind>[_=-]?))"
    r"(?P<ejs_code>(?(ejs_comment)[\s\S]*?|(?:"
    r"//[^\r\n]*?(?=[-_]?%>|\r|\n|\Z)|/\*[\s\S]*?(?:\*/|(?=[-_]?%>)|\Z)|"
    r""""(?:\\[\s\S]|[^"\\\r\n])*"|'(?:\\[\s\S]|[^'\\\r\n])*'|`(?:\\[\s\S]|[^`\\])*`"""
    r"|[\s\S])*?))(?:[-_]?%>|\Z)"
)
_PREVIEW_PROFILE_KEYS = frozenset({
    "charactername", "name", "title", "entrancequote", "登场台词", "race", "种族",
    "identity", "身份", "career", "profession", "职业", "personality", "性格",
    "appearance", "外貌", "外貌特质", "cloth", "clothing", "衣物装饰",
    "background", "backgroundinfo", "背景故事", "maincontent", "foldedcontent",
    "description", "bio", "story", "lore", "likes", "dislikes", "author",
    "生命层级", "等级", "年龄", "性别", "称号", "阵营", "势力",
})
_PREVIEW_PROFILE_LABELS = {
    "charactername": "角色名",
    "entrancequote": "登场台词",
    "race": "种族",
    "identity": "身份",
    "career": "职业",
    "profession": "职业",
    "personality": "性格",
    "appearance": "外貌特质",
    "cloth": "衣物装饰",
    "clothing": "衣物装饰",
    "background": "背景故事",
    "backgroundinfo": "背景故事",
    "maincontent": "主设定正文",
    "foldedcontent": "补充设定",
    "description": "简介",
    "bio": "简介",
    "story": "背景故事",
    "lore": "设定",
    "likes": "喜爱",
    "dislikes": "厌恶",
    "author": "作者",
}


def strip_ejs_for_preview(text: str) -> str:
    """彻底剥离所有 EJS 标签（含注释内单引号、孤立闭括号碎片与尾部未闭合片段），仅保留可读正文。"""
    if not isinstance(text, str) or not text:
        return ""

    def _replace_ejs(match: re.Match) -> str:
        if match["ejs_comment"] is None and match["ejs_kind"] in ("=", "-"):
            if _inline_output(match):
                return "〔酒馆动态值〕"
        return ""

    cleaned = _PREVIEW_EJS.sub(_replace_ejs, text)
    if "<%" in cleaned or "%>" in cleaned:
        cleaned = re.sub(r"<%[\s\S]*?(?:%>|\Z)", "", cleaned)
        cleaned = cleaned.replace("<%", "").replace("%>", "")
    lines = [line.rstrip() if line.strip() else "" for line in cleaned.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    collapsed = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return collapsed.strip()


def _extract_preview_kv_lines(node: object, prefix: tuple[str, ...] = ()) -> list[str]:
    lines: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            clean_key = str(key or "").strip()
            low_key = clean_key.lower().replace("-", "").replace("_", "")
            if low_key in {"avatarurl", "coverurl", "racecolor", "tiercolor", "gallerypackurl", "gallery", "sources", "url"}:
                continue
            if isinstance(value, str) and value.strip():
                if value.lstrip().startswith(("http://", "https://", "data:")):
                    continue
                if low_key in _PREVIEW_PROFILE_KEYS or re.search(r"[\u4e00-\u9fff]", clean_key):
                    label = _PREVIEW_PROFILE_LABELS.get(low_key, clean_key)
                    val_clean = strip_ejs_for_preview(value).strip()
                    if val_clean:
                        lines.append(f"- **{label}**：{val_clean}")
            elif isinstance(value, (dict, list)):
                lines.extend(_extract_preview_kv_lines(value, (*prefix, clean_key)))
    elif isinstance(node, list):
        for item in node:
            lines.extend(_extract_preview_kv_lines(item, prefix))
    return lines


def readable_preview_markdown(name: str, raw_text: str) -> str:
    """将含或不含 EJS 模板的条目正文转为零 EJS 残留的干净可读 Markdown。"""
    source = raw_text if isinstance(raw_text, str) else str(raw_text or "")
    if not source.strip():
        return ""
    try:
        view = reading_view(name or "角色", source)
        sections = view.get("sections") or []
    except Exception:
        sections = []

    if sections:
        parts: list[str] = []
        for sec in sections:
            if not isinstance(sec, dict):
                continue
            heading = strip_ejs_for_preview(str(sec.get("heading") or "")).strip()
            body = strip_ejs_for_preview(str(sec.get("text") or "")).strip()
            if heading and body:
                parts.append(f"## {heading}\n{body}")
            elif heading:
                parts.append(f"## {heading}")
            elif body:
                parts.append(body)
        joined = strip_ejs_for_preview("\n\n".join(parts))
        if joined:
            return joined

    extracted_parts: list[str] = []
    if "<%" in source:
        kv_lines: list[str] = []
        for block in _PREVIEW_EJS.finditer(source):
            if block["ejs_comment"] is not None or block["ejs_kind"] not in ("", "_"):
                continue
            code = block["ejs_code"]
            for node in _literal_assignments(code):
                kv_lines.extend(_extract_preview_kv_lines(node))
        if kv_lines:
            deduped_kv = list(dict.fromkeys(kv_lines))
            extracted_parts.append("## 角色档案摘要\n" + "\n".join(deduped_kv))

    stripped_prose = strip_ejs_for_preview(source)
    if stripped_prose:
        # 若残留未包裹在 EJS 标签内的纯 JS 声明片段，过滤掉机器代码前缀
        prose_clean, _ = _natural_prefix(stripped_prose)
        prose_clean = strip_ejs_for_preview(prose_clean)
        if prose_clean:
            extracted_parts.append(prose_clean)

    return strip_ejs_for_preview("\n\n".join(extracted_parts))
