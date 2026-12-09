"""Read the fixed build fields shared by authored sheets and save snapshots."""

import re

from src.core.scanner import _parse_yaml_tag_list


GROUP_KEYS = {
    "skill": ("skills", "技能"), "equipment": ("equipment", "gears", "装备"),
    "item": ("items", "道具", "背包"), "asset": ("assets", "资产", "商业与领地资产"),
    "status": ("statuses", "状态效果", "状态"),
}
PROSE_FIELDS = {key for keys in GROUP_KEYS.values() for key in keys if not key.isascii()} | {
    "登神长阶", "持有", "战斗风格", "战斗风格与战术",
}
_FIELD = re.compile(r"""^([ \t]*)(-\s+)?['"]?([^:：\n<>]{1,80}?)['"]?\s*[:：]\s*(.*)$""")
_STYLE_HEADING = re.compile(r"^\s*(?:(#{1,6})\s+(战斗风格(?:与战术)?)\s*#*|【(战斗风格(?:与战术)?)】)\s*$")
_SECTION_HEADING = re.compile(r"^\s*(?:(#{1,6})\s+\S|【[^】]+】\s*$)")
_EMPTY = {"", "无", "暂无", "[]", "{}", "—", "NONE"}
_INSCRIPTION_TAG_RE = re.compile(r"^\[?\s*铭文\s*[:：]\s*(.+?)\s*\]?$")
_INITIATIVE_BONUS_RE = re.compile(r"本技能先手(?:修正)?\s*[+＋]\s*(\d+)")
_FREE_SUB_EFFECT_RE = re.compile(r"\[?\s*消耗\s*[:：]\s*无\s*\]?")
_FORMATION_NEED_RE = re.compile(r"战阵需求\s*[:：]?")


def _find_matching_bracket(text: str, start: int) -> int:
    depth = 0
    quote = ""
    for idx in range(start, len(text)):
        ch = text[idx]
        if quote:
            if ch == quote and (idx == 0 or text[idx - 1] != "\\"):
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _split_top_level_delims(text: str, delims: str = ",，;；") -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote = ""
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if quote:
            buf.append(ch)
            if ch == quote and (i == 0 or text[i - 1] != "\\"):
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "[":
            depth += 1
            buf.append(ch)
        elif ch == "]":
            depth = max(0, depth - 1)
            buf.append(ch)
            if depth == 0:
                # 处理紧连的 `[A][B]`
                j = i + 1
                while j < n and text[j].isspace():
                    j += 1
                if j < n and text[j] == "[":
                    token = "".join(buf).strip()
                    if token:
                        parts.append(token)
                    buf = []
                    i = j
                    continue
        elif depth == 0 and ch in delims:
            token = "".join(buf).strip()
            if token:
                parts.append(token)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def split_bracket_tags(raw: str) -> list[str]:
    """切分标签字符串并完整保护 `[...]` 方括号内部的逗号与分号（如拉丁文铭文）。"""
    text = raw.strip()
    if not text:
        return []

    def _clean_item(item: str) -> str:
        s = item.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
            s = s[1:-1].strip()
        if s.startswith("[") and _find_matching_bracket(s, 0) == len(s) - 1:
            s = s[1:-1].strip()
        return s

    # 单个外层 `[...]`：区分单条铭文/键值标签 vs YAML 数组
    if text.startswith("[") and _find_matching_bracket(text, 0) == len(text) - 1:
        inner = text[1:-1].strip()
        if not inner:
            return []
        if re.match(r"^铭文\s*[:：]", inner):
            return [inner]
        # 若内部包含引号元素或嵌套方括号，按顶层逗号切分（保留内部方括号/引号中的逗号分号）
        if any(ch in inner for ch in ('"', "'", "[")):
            return [tok for tok in (_clean_item(p) for p in _split_top_level_delims(inner, ",，")) if tok]
        # 常规单层 `[物理, 单体, 战技]`（但单个 `[攻击: 800]` 不含逗号则原样返回）
        if any(sep in inner for sep in (",", "，")):
            return [tok for tok in (_clean_item(p) for p in _split_top_level_delims(inner, ",，")) if tok]
        return [inner]

    # 多段方括号块 `[A][B]`、`[A], [B]`、`[A]; [B]` 或混合文本
    parts = _split_top_level_delims(text, ",，;；、")
    return [tok for tok in (_clean_item(p) for p in parts) if tok]


def extract_inscription(card: dict) -> str:
    """从装备卡的铭文字段或 `[铭文: ...]` 标签中提取纯铭文文本（不含外层标签前缀）。"""
    explicit = clean_text(card.get("inscription") or card.get("铭文"))
    if explicit:
        m = _INSCRIPTION_TAG_RE.match(explicit)
        return m.group(1).strip() if m else explicit
    raw_tags = card.get("tagsList") or card.get("tags") or card.get("标签")
    tag_items: list[str] = []
    if isinstance(raw_tags, list):
        tag_items = [str(t).strip() for t in raw_tags if isinstance(t, str) and t.strip()]
    elif isinstance(raw_tags, str) and raw_tags.strip():
        tag_items = split_bracket_tags(raw_tags)
    for tag in tag_items:
        m = _INSCRIPTION_TAG_RE.match(tag)
        if m:
            return m.group(1).strip()
    return ""


def clean_text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def named_rows(value) -> list[dict]:
    if isinstance(value, dict):
        return [{"name": name, **(row if isinstance(row, dict) else {"效果": row})}
                for name, row in value.items()
                if isinstance(name, str) and name and name.strip().lstrip("_$") == name and row not in (None, "")]
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict) and (clean_text(row.get("name")) or clean_text(row.get("名称")))]
    return []


def _effect_data(value):
    if isinstance(value, dict):
        effects = {}
        for key, item in value.items():
            if isinstance(item, str):
                effects[key] = item
            elif isinstance(item, dict):
                for child, text in _effect_data(item).items():
                    effects[f"{key} · {child}"] = text
        return effects
    if isinstance(value, str) and "\n" in value:
        lines = [line.split(":", 1) if ":" in line else line.split("：", 1) for line in value.splitlines() if line.strip()]
        if all(len(line) == 2 for line in lines):
            return {name.strip(): text.strip() for name, text in lines if name.strip() and text.strip()}
    return value


_FULL_CONTROL = re.compile(
    r"(?:完全|整[个轮]|本回合|在[^，。；]{0,14}回合内)?(?:无法|不能|不可|不得|禁止|失去)(?:进行)?(?:任何|所有|一切|自主)?行动(?!点|资源|顺序)"
    r"|(?:完全失能|无法做出任何行动)")
_PARTIAL_CONTROL = re.compile(
    r"(?:禁止|不能|无法|不可|不得|限制|禁用)(?:主动|自主|普通|使用|进行|发动|所有|整类)?"
    r"(?:\[?(?:攻击|动作)\]?|移动|位移|疾跑|逃跑|施法|普攻|道具|施展技能)")
_RETAINS_ACTION = re.compile(r"(?:仍|依然|但(?:是)?)可(?:以)?(?:正常)?(?:行动|攻击|施法|进行其他动作)|不(?:禁|限制)(?:攻击|行动)")
_CONTROL_CONTEXT = re.compile(r"(?:免疫|抵抗|解除|驱散|防止|避免)(?:[「『【\[]?)(?:眩晕|冻结|禁锢|沉默|完全失能|强控|弱控)")


def skill_control(effects) -> list[str]:
    """Recognize action restrictions from resolved effect prose, per extended combat protocol quality limits."""
    if isinstance(effects, dict):
        texts = list(effects.values())
    elif isinstance(effects, list):
        texts = [item.get("text") for item in effects if isinstance(item, dict)]
    else:
        texts = [effects]
    grades = set()
    for effect in texts:
        if not isinstance(effect, str):
            continue
        for sentence in re.split(r"[。！？\n]", effect):
            wording = _CONTROL_CONTEXT.sub("", sentence)
            partial = _PARTIAL_CONTROL.search(wording)
            total = _FULL_CONTROL.search(wording)
            # A limitation on one action class leaves the other classes available.
            all_actions = re.search(
                r"(?:禁止|无法|不能|不得)[^，。；]{0,40}\[?攻击\]?[^。；]{0,20}\[?动作\]?[^。；]{0,20}无消耗主动行动", wording)
            if (total or all_actions) and not _RETAINS_ACTION.search(wording):
                grades.add("strong")
            elif partial:
                grades.add("weak")
    return [grade for grade in ("weak", "strong") if grade in grades]


ASCENSION_GROUPS = {
    "element": ("要素", "elements", "elementsList"), "power": ("权能", "powers"),
    "law": ("法则", "laws", "lawsList"), "divinity": ("神位", "godly_rank", "godlyRank"),
    "domain": ("神国", "god_kingdom", "godKingdom"),
}
_ASCENSION_META = set(("name 名称 kind type 类型 rarity quality 品质 tags tag 标签 consume costText 消耗 cost "
                       "description desc 描述 hidden _隐藏 compliance nestedEffects exceptionReason").split())


def _effect_leaves(value, path=()):
    if isinstance(value, list):
        for item in value:
            yield from _effect_leaves(item, path)
    elif isinstance(value, dict):
        title = clean_text(value.get("name") or value.get("名称") or value.get("key"))
        parent = path + (title,) if title else path
        for key, item in value.items():
            if title and key in ("name", "名称", "key"):
                continue
            is_wrapper = key in ("effects", "effect", "effectsList", "效果") or (title and key in ("text", "val"))
            yield from _effect_leaves(item, parent if is_wrapper else parent + (str(key),))
    elif value is not None and str(value).strip():
        yield " · ".join(path) or "效果", str(value).strip()


def _ascension_card(row, kind):
    effects = {}
    pairs = []
    consumed = set()
    for prefix, label in (("active", "主动"), ("passive", "被动")):
        title = clean_text(row.get(prefix + "Name"))
        for key in (prefix + "Val", prefix):
            if row.get(key):
                pairs.extend(_effect_leaves(row[key], (title or label,)))
                consumed.update((key, prefix + "Name"))
    # Read canonical effects last so that repeated normalization preserves multi-paragraph leaves.
    items = sorted(row.items(), key=lambda pair: pair[0] in ("effects", "effectsList"))
    for key, item in items:
        if key in _ASCENSION_META or key in consumed or key.startswith(("_", "$")):
            continue
        wrapper = key in ("effects", "effectsList", "effect", "效果")
        pairs.extend(_effect_leaves(item, () if wrapper else (key,)))
    for name, body in pairs:
        paragraphs = effects.setdefault(name, [])
        if body not in paragraphs and body != "\n".join(paragraphs):
            paragraphs.append(body)
    raw_kind = clean_text(row.get("kind"))
    preserved_kind = raw_kind if raw_kind in (kind, *ASCENSION_GROUPS.get(kind, ())) else kind
    card = {**row, "name": clean_text(row.get("name") or row.get("名称")), "kind": preserved_kind,
            "effects": [{"name": name, "text": "\n".join(parts)} for name, parts in effects.items()]}
    for source, dest in (("描述", "description"), ("desc", "description"), ("消耗", "costText"), ("consume", "costText")):
        if source in row:
            card.setdefault(dest, row[source])
    if kind == "power" and any(key not in _ASCENSION_META | consumed and not key.startswith(("_", "$"))
                               and key not in ("effect", "效果", "effects", "effectsList") for key in row):
        card["nestedEffects"] = True
    return card


def normalize_ascension_entries(raw, *, in_place=False):
    """Read named MVU buckets and existing build cards through the same effect normalizer."""
    if isinstance(raw, list):
        aliases = {key: kind for kind, keys in ASCENSION_GROUPS.items() for key in (kind, *keys)}
        return [_ascension_card(row, kind) for row in raw if isinstance(row, dict)
                and (kind := aliases.get(row.get("kind")) or aliases.get(row.get("type")))
                and clean_text(row.get("name") or row.get("名称"))]
    result = []
    for kind, keys in ASCENSION_GROUPS.items():
        group = next((raw[key] for key in keys if isinstance(raw, dict) and raw.get(key)), None)
        if isinstance(group, str):
            rows = [{"name": group}] if group.strip() not in _EMPTY else []
        elif isinstance(group, dict) and ("名称" in group or "name" in group):
            rows = [group] if clean_text(group.get("名称") or group.get("name")) else []
        else:
            rows = named_rows(group)
        for row in rows:
            normalized = _ascension_card(row, kind)
            if in_place and isinstance(group, list):
                row.update(normalized)
                normalized = row
            result.append(normalized)
    return result


def normalize_named(row: dict, kind: str) -> dict:
    """Keep authored metadata, adding only the shared view fields."""
    result = row if clean_text(row.get("name")) else {**row, "name": clean_text(row.get("名称"))}
    aliases = {
        "品质": "quality", "类型": "type", "描述": "description", "消耗": "costText", "威力": "power",
        "伤害类型": "damageType", "标签": "tags", "数量": "quantity", "位置": "slot" if kind == "equipment" else "location",
        "部位": "slot", "穿戴部位": "slot", "攻击": "attack", "防御": "defense", "层数": "stacks",
        "剩余时间": "duration", "来源": "source", "内部资产": "children", "总空间": "space", "结算": "settlement",
        "承载依据": "exceptionReason", "附加依据": "exceptionReason", "越阶说明": "exceptionReason",
        "铭文": "inscription",
        "cost": "costText", "desc": "description", "count": "quantity", "totalSpace": "space", "subAssets": "children",
    }
    for source, dest in aliases.items():
        if source in result and (dest not in result or result.get(dest) in (None, "")):
            value = result[source]
            if value not in (None, "") or dest not in result:
                result[dest] = value
    if kind not in {"equipment", "item", "asset", "status"} and "kind" not in result:
        if kind != "skill":
            result["kind"] = kind
    if isinstance(result.get("tags"), str):
        result["tags"] = split_bracket_tags(result["tags"])
    if kind == "equipment":
        for tag in result.get("tags") or ():
            if isinstance(tag, str) and (match := re.fullmatch(r"\[?(攻击|防御)\s*[:：]\s*([+-]?\d+(?:\.\d+)?)\]?", tag.strip())):
                result.setdefault("attack" if match[1] == "攻击" else "defense", float(match[2]))
        if insc := extract_inscription(result):
            result["inscription"] = insc
    if isinstance(result.get("children"), (dict, list)):
        result["children"] = [normalize_named(dict(child), "asset") for child in named_rows(result["children"])]
    effects = result.get("effectsList") or result.get("effects") or result.get("效果")
    if kind in ASCENSION_GROUPS:
        result.update(_ascension_card(result, kind))
        return result
    if effects is not None and "effectsList" not in result:
        result["effects"] = _effect_data(effects)
    if kind == "skill":
        eff_src = result.get("effectsList") or result.get("effects")
        if control := skill_control(eff_src):
            result["control"] = control
        else:
            result.pop("control", None)
        eff_texts: list[str] = []
        if isinstance(eff_src, dict):
            eff_texts = [str(v) for v in eff_src.values() if isinstance(v, str)]
        elif isinstance(eff_src, list):
            eff_texts = [str(item.get("text") or item.get("val") or "") for item in eff_src if isinstance(item, dict)]
        elif isinstance(eff_src, str):
            eff_texts = [eff_src]
        tag_items = [str(t).strip() for t in (result.get("tags") or ()) if isinstance(t, str)]
        combined_skill_text = "\n".join(filter(None, [*tag_items, *eff_texts, clean_text(result.get("description"))]))
        if any(t.strip("[] ") == "战阵" for t in tag_items) or _FORMATION_NEED_RE.search(combined_skill_text):
            result["isFormation"] = True
        if init_m := _INITIATIVE_BONUS_RE.search(combined_skill_text):
            result["initiativeBonus"] = int(init_m.group(1))
        sub_effect_text = "\n".join(filter(None, [*eff_texts, clean_text(result.get("description"))]))
        if _FREE_SUB_EFFECT_RE.search(sub_effect_text):
            result["hasFreeSubEffect"] = True
    return result


def build_group(data: dict, kind: str, *, in_place: bool = False) -> list[dict]:
    held = data.get("持有") or data.get("holdings")
    for source in (data, held):
        if isinstance(source, dict):
            for key in GROUP_KEYS[kind]:
                if key in source and (rows := named_rows(source[key])):
                    return [normalize_named(row if in_place else dict(row), kind) for row in rows]
    return []


def battle_style(data: dict) -> str:
    value = data.get("battleStyle") or data.get("战斗风格") or data.get("战斗风格与战术")
    if isinstance(value, dict):
        return "\n".join(f"{key}：{text}" for key, text in _effect_data(value).items() if clean_text(text))
    return clean_text(value)


def _value(text: str):
    text = text.strip()
    if text in _EMPTY:
        return {}
    if text.startswith("[") and text.endswith("]"):
        return split_bracket_tags(text)
    return text.strip("\"'")


def _mapping(rows: list[tuple[int, bool, str, str]], lines: list[str], start: int, stop: int):
    """Build only the indented branches of known authored fields."""
    current_level = rows[start][0]
    mapping = {}
    items = []
    for index in range(start, stop):
        line, listed, key, value = rows[index]
        if line != current_level or not key:
            continue
        after = index + 1
        while after < stop and rows[after][0] > line:
            after += 1
        if listed and key == "名称":
            item = _mapping(rows, lines, index + 1, after) if after > index + 1 else {}
            if isinstance(item, dict):
                items.append({**item, "名称": value})
        elif value not in {"", "|", ">", "|-", ">-"}:
            mapping[key] = _value(value)
        elif after > index + 1:
            if value in {"|", ">", "|-", ">-"}:
                mapping[key] = "\n".join(raw.strip() for raw in lines[index + 1:after] if raw.strip())
            else:
                mapping[key] = _mapping(rows, lines, index + 1, after)
        else:
            mapping[key] = {}
    return items or mapping


def authored_build_fields(prose: str) -> dict:
    recognized = {}
    rows, lines = [], []
    for line in prose.splitlines():
        stripped = line.strip()
        if stripped.startswith("<%") and stripped.endswith("%>") and not stripped.startswith(("<%=", "<%-")):
            continue
        if match := _FIELD.fullmatch(line):
            indent, listed, name, value = match.groups()
            rows.append((len(indent.expandtabs(4)), bool(listed), name.strip("*_ "), value))
            lines.append(line)
        elif stripped:
            rows.append((len(line) - len(line.lstrip()), False, "", ""))
            lines.append(line)
    scopes = []
    for index, (indent, _, key, value) in enumerate(rows):
        while scopes and scopes[-1][0] >= indent:
            scopes.pop()
        if not key:
            continue
        if key in PROSE_FIELDS and not any(parent in PROSE_FIELDS - {"持有"} or parent == "内部资产" for _, parent in scopes):
            if value not in {"", "|", ">", "|-", ">-"}:
                found = _value(value)
            else:
                stop = index + 1
                while stop < len(rows) and (rows[stop][0] > indent or rows[stop][0] == indent and rows[stop][1]):
                    if key.startswith("战斗风格") and rows[stop][2] in PROSE_FIELDS:
                        break
                    stop += 1
                if stop == index + 1:
                    found = {}
                elif value or key.startswith("战斗风格"):
                    found = "\n".join(raw.strip() for raw in lines[index + 1:stop] if raw.strip())
                else:
                    found = _mapping(rows, lines, index + 1, stop)
            if found:
                recognized.setdefault(key, found)
        if not value:
            scopes.append((indent, key))
    if not battle_style(recognized):
        prose_lines = prose.splitlines()
        for index, line in enumerate(prose_lines):
            if heading := _STYLE_HEADING.fullmatch(line):
                title, body = heading[2] or heading[3], []
                for candidate in prose_lines[index + 1:]:
                    if boundary := _SECTION_HEADING.match(candidate):
                        if not heading[1] or not boundary[1] or len(boundary[1]) <= len(heading[1]):
                            break
                    body.append(candidate)
                if text := "\n".join(body).strip():
                    recognized[title] = text
                    break
    return recognized
