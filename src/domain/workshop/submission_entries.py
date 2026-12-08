"""整理投稿条目、脱去工坊标记并识别标题和来源。"""

from __future__ import annotations

import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from src.core.safety import entry_name
from src.core.scanner import extract_character_name
from src.domain.character.independent_oc import (
    _BODY_FRAGMENT,
    _EXTRA_FIELDS,
    _independent_title,
    _without_body_metadata,
)
from src.protocol.workshop_identity import (
    _MARKER as WORKSHOP_META_RE,
    _markers as extract_workshop_markers,
)


SUBMISSION_KINDS = ("character", "race", "event", "expansion")
SCHEMA_VERSION = "1.0"

SUBMISSION_CATEGORIES = ("扩展", "角色", "事件")
FORBIDDEN_CATEGORIES = frozenset({"系统核心"})
COVER_TAGS_LIMIT = 5

KIND_TO_CATEGORY = {
    "character": "角色",
    "event": "事件",
    "expansion": "扩展",
    "race": "扩展",
}

CATEGORY_TO_DEFAULT_KIND = {
    "角色": "character",
    "事件": "event",
    "扩展": "expansion",
}

PRESET_TAG_GROUPS: tuple[dict[str, Any], ...] = (
    {"group": "扩展方向", "tags": ("规则", "内容")},
    {
        "group": "种族",
        "tags": (
            "人类", "精灵/半精灵", "兽族", "翼民", "龙裔/龙姬", "人鱼", "血族", "妖精",
            "人造人/人偶", "构装体", "不死生物", "魔物", "异域生物", "神明", "英灵/诗灵",
        ),
    },
    {
        "group": "身份",
        "tags": (
            "冒险者", "战士", "骑士", "法师", "牧师/神官", "圣女", "修女", "炼金术士",
            "猎魔人", "佣兵", "猎人/游侠", "刺客/杀手", "盗贼", "商人", "工匠",
            "学者/研究员", "学生/学徒", "教师", "女仆", "贵族", "王族", "领主", "勇者",
            "旅行者", "侦探", "吟游诗人", "人妻", "老板娘",
        ),
    },
    {
        "group": "个性",
        "tags": (
            "大姐姐", "妈妈系", "妹妹系", "大小姐", "傲娇", "三无", "病娇", "腹黑",
            "天然呆", "元气", "温柔", "冷淡", "毒舌", "雌小鬼", "疯批", "笨蛋", "成熟",
            "cbz", "hnh",
        ),
    },
    {
        "group": "外貌特征",
        "tags": (
            "1011", "少女", "熟女", "巨乳", "贫乳", "肌肉", "男娘", "TS/性转", "白发红瞳",
        ),
    },
    {
        "group": "组织",
        "tags": (
            "冒险者公会", "魔法协会", "炼金公会", "锻造协会", "金狮商会", "苍棘之塔",
            "阴影势力", "雾晶学院", "凛冬学院", "教会/神殿",
        ),
    },
    {
        "group": "势力",
        "tags": (
            "帝国", "兽盟", "翼民圣国", "精灵王庭", "王国", "诺斯加德", "法环", "萨赫拉", "瓦伦蒂亚",
        ),
    },
)

_PRESET_GROUP_ORDER = tuple(row["group"] for row in PRESET_TAG_GROUPS)
_PRESET_GROUP_TAGS: dict[str, tuple[str, ...]] = {row["group"]: tuple(row["tags"]) for row in PRESET_TAG_GROUPS}
_PRESET_GROUP_TAG_SET: dict[str, frozenset[str]] = {g: frozenset(tags) for g, tags in _PRESET_GROUP_TAGS.items()}
_PRESET_TAG_TO_GROUP: dict[str, str] = {
    tag: row["group"]
    for row in PRESET_TAG_GROUPS
    for tag in row["tags"]
}

KIND_LABELS = {
    "character": "角色投稿",
    "race": "种族投稿",
    "event": "事件投稿",
    "expansion": "扩展投稿",
}

POSITION_LABELS = {
    0: "角色定义前 (Before Char, position=0)",
    1: "角色定义后 (After Char, position=1)",
    2: "作者注释前 (Before AN, position=2)",
    3: "作者注释后 (After AN, position=3)",
    4: "按深度插入 (@D, position=4)",
}

SELECTIVE_LOGIC_LABELS = {
    0: "AND ANY（含任意次要关键词即触发）",
    1: "NOT ALL（不含全部次要关键词时触发）",
    2: "NOT ANY（不含任意次要关键词时触发）",
    3: "AND ALL（含全部次要关键词时触发）",
}


_LOCAL_ENTRY_FIELDS = {
    "sourceRef", "sourceFile", "sourcePath", "source_path", "source_file",
    "dossierId", "dossier_id", "branchId", "branch_id", "fate_project_name",
}


# 扩展/条目方括号协议标记（依据官方世界书 与 现装 DLC / 精灵王国3 实证）
_BRACKET_DISABLE_RE = re.compile(r"\[!([^\]\r\n]+)\]")
_BRACKET_REPLACE_RE = re.compile(r"\[>([^\]\r\n]+)\]")
_BRACKET_REQUIRE_RE = re.compile(r"\[<([^\]\r\n]+)\]")
_EJS_BLOCK_RE = re.compile(r"<%[\s\S]*?%>")


_FILENAME_FORBIDDEN_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_filename(name: str, fallback: str = "未命名") -> str:
    cleaned = _FILENAME_FORBIDDEN_RE.sub("_", str(name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._ ")
    return (cleaned or fallback)[:64]


def _normalize_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw_items = re.split(r"[,，、;；\r\n]+", value)
    elif isinstance(value, (list, tuple, set)):
        raw_items = [str(item) for item in value if item is not None]
    else:
        raw_items = [str(value)]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        text = str(item).strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _string_values(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _string_values(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _string_values(item)


def _public_entry(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _public_entry(item) for key, item in value.items()
                if key not in _LOCAL_ENTRY_FIELDS and not key.startswith("cw_")}
    if isinstance(value, list):
        return [_public_entry(item) for item in value]
    return value


def strip_workshop_metadata(
    content: str,
    *,
    entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """安全剥离工坊元数据头（`poem-workshop-meta`）与外层 `cw_*` 字段，确保投稿正文纯净。"""
    raw = str(content or "")
    markers = list(extract_workshop_markers(raw))
    has_fragment_before = bool(_BODY_FRAGMENT.search(raw))
    has_extra_cw = False
    cleaned_entry: dict[str, Any] | None = None

    malformed = False
    malformed_reason = ""
    cleaned_body = raw

    if markers or has_fragment_before:
        try:
            cleaned_body = _without_body_metadata(raw, all_workshop_fields=True)
        except ValueError as exc:
            malformed = True
            malformed_reason = str(exc)
            # 兜底移除规范闭合块，保留残损检测痕迹以便体检层准确阻断
            cleaned_body = WORKSHOP_META_RE.sub("", raw).lstrip("\r\n")

    residual_after = bool(_BODY_FRAGMENT.search(cleaned_body))

    if isinstance(entry, dict):
        cleaned_entry = deepcopy(entry)
        cleaned_entry["content"] = cleaned_body
        from src.domain.expansion.installed_catalog import strip_ws_prefix

        for field in ("comment", "name"):
            val = cleaned_entry.get(field)
            if isinstance(val, str) and val.strip():
                try:
                    cleaned_entry[field] = strip_ws_prefix(_independent_title(val, cleaned_body))
                except ValueError:
                    # 若正文引用了旧标题名或特殊格式，至少彻底剥除全部 [WS] 前缀
                    cleaned_entry[field] = strip_ws_prefix(val)
        for field, owned in (("extra", _EXTRA_FIELDS), ("extensions", {"cw_entry_id"})):
            box = cleaned_entry.get(field)
            if isinstance(box, dict):
                for key in tuple(box):
                    if key in owned or key.startswith("cw_") or key == "fate_project_name":
                        has_extra_cw = True
                        del box[key]
        for key in tuple(cleaned_entry):
            if key.startswith("cw_") or key == "fate_project_name":
                has_extra_cw = True
                del cleaned_entry[key]

    return {
        "clean_content": cleaned_body,
        "clean_entry": cleaned_entry,
        "stripped_markers": markers,
        "had_workshop_meta": bool(markers or has_fragment_before or has_extra_cw),
        "had_extra_cw": has_extra_cw,
        "malformed": malformed,
        "malformed_reason": malformed_reason,
        "residual_after_strip": residual_after,
    }


def _describe_placement(
    *,
    position: Any,
    depth: Any,
    order: Any,
    constant: Any,
    selective: Any,
    selective_logic: Any,
    exclude_recursion: Any,
    prevent_recursion: Any,
    kind: str,
) -> dict[str, Any]:
    defaults = {
        "character": {"position": 1, "depth": 4, "order": 601, "constant": False, "selective": True, "selectiveLogic": 0},
        "race": {"position": 0, "depth": 4, "order": 14, "constant": False, "selective": True, "selectiveLogic": 0},
        "event": {"position": 4, "depth": 1, "order": 114514, "constant": False, "selective": True, "selectiveLogic": 0},
        "expansion": {"position": 0, "depth": 4, "order": 200, "constant": False, "selective": True, "selectiveLogic": 0},
    }[kind]

    pos_val = defaults["position"] if position is None else int(position)
    depth_val = defaults["depth"] if depth is None else int(depth)
    order_val = defaults["order"] if order is None else int(order)
    const_val = defaults["constant"] if constant is None else bool(constant)
    sel_val = defaults["selective"] if selective is None else bool(selective)
    sel_logic_val = defaults["selectiveLogic"] if selective_logic is None else int(selective_logic)
    excl_rec = True if exclude_recursion is None else bool(exclude_recursion)
    prev_rec = True if prevent_recursion is None else bool(prevent_recursion)

    strategy_lamp = "蓝灯（常驻生效）" if const_val else "绿灯（关键词触发）"
    if const_val:
        strategy_note = "常驻注入（蓝灯），请确保正文简短或已内置 EJS 延迟门控，避免无关回合白占上下文。"
    else:
        strategy_note = "按关键词按需激活（绿灯），仅在上下文命中主/次关键词时注入，推荐用于常规角色、种族与入口条目。"

    return {
        "position": pos_val,
        "position_label": POSITION_LABELS.get(pos_val, f"自定义位置 (position={pos_val})"),
        "depth": depth_val,
        "order": order_val,
        "constant": const_val,
        "strategy_lamp": strategy_lamp,
        "strategy_note": strategy_note,
        "selective": sel_val,
        "selective_logic": sel_logic_val,
        "selective_logic_label": SELECTIVE_LOGIC_LABELS.get(sel_logic_val, f"逻辑码 {sel_logic_val}"),
        "exclude_recursion": excl_rec,
        "prevent_recursion": prev_rec,
    }


def _parse_origin_declaration(payload: dict[str, Any]) -> dict[str, Any]:
    raw_type = str(payload.get("origin_type") or payload.get("originType") or "").strip()
    raw_source = str(payload.get("origin_source") or payload.get("originSource") or payload.get("source") or "").strip()
    raw_stmt = str(payload.get("origin_statement") or payload.get("originStatement") or payload.get("origin") or "").strip()

    lowered = raw_type.lower()
    if lowered in {"original", "完全原创", "原创"}:
        kind = "original"
        label = "完全原创"
    elif lowered in {"derivative", "二创", "改编", "二创/改编", "同人"}:
        kind = "derivative"
        label = "二创/改编（须注明出处）"
    elif raw_stmt:
        if any(tok in raw_stmt for tok in ("二创", "改编", "同人", "出自", "原作", "衍生")):
            kind = "derivative"
            label = "二创/改编（须注明出处）"
        elif any(tok in raw_stmt for tok in ("完全原创", "本人原创", "原创")):
            kind = "original"
            label = "完全原创"
        else:
            kind = "declared"
            label = "已声明来源"
    else:
        kind = "missing"
        label = "未填写（必填）"

    if raw_stmt:
        statement = raw_stmt
    elif kind == "original":
        statement = "完全原创（未借用他人角色、世界观或第三方未授权设定）。"
    elif kind == "derivative" and raw_source:
        statement = f"二创/改编，原作与出处：{raw_source}。"
    elif kind == "derivative":
        statement = ""
    else:
        statement = ""

    complete = (
        (kind == "original" and bool(statement))
        or (kind == "derivative" and bool(raw_source or (statement and any(k in statement for k in ("出处", "原作", "出自", "《")))))
        or (kind == "declared" and bool(statement))
    )
    return {
        "origin_type": kind,
        "origin_label": label,
        "origin_source": raw_source,
        "origin_statement": statement,
        "complete": complete,
    }


def _extract_bracket_relations(comment: str) -> dict[str, Any]:
    text = str(comment or "")
    disabled = _normalize_str_list(_BRACKET_DISABLE_RE.findall(text))
    replaced = _normalize_str_list(_BRACKET_REPLACE_RE.findall(text))
    required = _normalize_str_list(_BRACKET_REQUIRE_RE.findall(text))
    is_override_switch = ("启用替换" in text) or bool(disabled or replaced)
    return {
        "disabled_targets": disabled,
        "replaced_targets": replaced,
        "required_dependencies": required,
        "is_override_switch": is_override_switch,
    }


def _clean_entry_display_name(comment: str, fallback: str) -> str:
    """从世界书条目标题提取干净展示名（兼容全括号改版标题）。"""
    tail = entry_name(comment)
    if tail:
        return tail
    # 如 `[DLC][扩展][异界信徒-改版][>异界信徒]` 全由括号构成时，取首个语义标签
    brackets = re.findall(r"\[([^\]\r\n]+)\]", str(comment or ""))
    for token in brackets:
        t = token.strip()
        if not t or t in {"WS", "DLC", "本体", "角色", "种族", "事件", "事件链", "扩展", "智慧生物"}:
            continue
        if t.startswith(("!", ">", "<")):
            continue
        return t
    return fallback


def _infer_submission_title(
    kind: str,
    entries: list[dict[str, Any]],
    parsed_map: dict[int, dict[str, Any]],
) -> str:
    first = entries[0]
    first_parsed = parsed_map.get(first["index"], {})
    if kind == "character":
        char_name = extract_character_name(first["clean_comment"], first_parsed, first["clean_content"]) or ""
        if char_name:
            return re.split(r"[（(]", char_name, maxsplit=1)[0].strip() or char_name.strip()

    if kind == "expansion":
        for item in entries:
            brackets = re.findall(r"\[([^\]\r\n]+)\]", item["raw_comment"])
            for tok in brackets:
                t = tok.strip()
                if not t or t in {"WS", "DLC", "本体", "扩展", "角色", "种族", "事件", "智慧生物"} or t.startswith(("!", ">", "<")):
                    continue
                return t

    if kind == "event":
        for item in entries:
            m_cn = re.search(r"【([^】\r\n]+)】", item["raw_comment"])
            if m_cn:
                return m_cn.group(1).strip()
            brackets = re.findall(r"\[([^\]\r\n]+)\]", item["raw_comment"])
            for tok in brackets:
                t = tok.strip()
                if not t or t in {"WS", "DLC", "本体", "事件", "事件链", "扩展"} or t.startswith(("!", ">", "<")):
                    continue
                return t

    raw_name = entry_name(first["clean_comment"])
    if raw_name:
        cleaned = re.split(r"[（(]", raw_name, maxsplit=1)[0].strip()
        if kind == "race":
            cleaned = re.sub(r"^种族[-—·:]\s*", "", cleaned).strip()
        elif kind == "event":
            cleaned = re.sub(r"[-—·](?:入口|本体|阶段\d+)$", "", cleaned).strip()
        if cleaned:
            return cleaned

    if kind == "race":
        m_race_head = re.search(r"^\s*([^\r\n:：#\-]{1,24})\s*[:：]\s*$", first["clean_content"], re.M)
        if m_race_head:
            return m_race_head.group(1).strip()

    fallback = first["display_name"]
    return "" if re.fullmatch(r"条目_\d+", fallback) else fallback


def _extract_payload_keys(payload: dict[str, Any], names: tuple[str, ...]) -> tuple[bool, list[str]]:
    for key_name in names:
        if key_name in payload:
            return True, _normalize_str_list(payload.get(key_name))
    return False, []


def _normalize_entries_from_payload(kind: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """把单条目、条目列表或纯文本草稿统一规范为内部条目列表。"""
    primary_key_names = ("primary_keys", "keys", "key", "primaryKeys")
    secondary_key_names = ("secondary_keys", "keysecondary", "secondaryKeys")
    has_primary_keys, explicit_primary_keys = _extract_payload_keys(payload, primary_key_names)
    has_secondary_keys, explicit_secondary_keys = _extract_payload_keys(payload, secondary_key_names)

    raw_entries: list[dict[str, Any]] = []
    if isinstance(payload.get("entries"), list) and payload["entries"]:
        for idx, item in enumerate(payload["entries"]):
            if isinstance(item, dict):
                raw_entries.append(deepcopy(item))
            elif isinstance(item, str):
                raw_entries.append({"uid": idx, "comment": f"条目-{idx + 1}", "content": item})
    elif isinstance(payload.get("entry"), dict):
        raw_entries.append(deepcopy(payload["entry"]))
    else:
        title = str(payload.get("name") or payload.get("title") or "").strip()
        comment = str(payload.get("comment") or "").strip() or (
            f"[DLC][{ {'character': '角色', 'race': '种族', 'event': '事件', 'expansion': '扩展'}[kind] }]{title}"
            if title else ""
        )
        raw_entries.append({
            "uid": payload.get("uid", 0),
            "comment": comment,
            "content": str(payload.get("content") or payload.get("body") or ""),
            "key": explicit_primary_keys,
            "keysecondary": explicit_secondary_keys,
            "constant": payload.get("constant"),
            "position": payload.get("position"),
            "depth": payload.get("depth"),
            "order": payload.get("order"),
            "selective": payload.get("selective"),
            "selectiveLogic": payload.get("selectiveLogic"),
            "excludeRecursion": payload.get("excludeRecursion"),
            "preventRecursion": payload.get("preventRecursion"),
        })

    # 若顶层显式传入 primary_keys / keys / secondary_keys 且只有单条目，以显式值为准覆盖
    if len(raw_entries) == 1:
        if has_primary_keys:
            raw_entries[0]["key"] = explicit_primary_keys
        if has_secondary_keys:
            raw_entries[0]["keysecondary"] = explicit_secondary_keys
        for field in ("constant", "position", "depth", "order", "selective", "selectiveLogic", "excludeRecursion", "preventRecursion"):
            if field in payload and payload[field] is not None:
                raw_entries[0][field] = payload[field]

    normalized: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_entries):
        uid = row.get("uid")
        try:
            uid_int = int(uid) if uid is not None else idx
        except (TypeError, ValueError):
            uid_int = idx
        raw_content = str(row.get("content") or "")
        strip_res = strip_workshop_metadata(raw_content, entry=row)
        clean_entry = strip_res["clean_entry"] or {}
        raw_comment = str(row.get("comment") or row.get("name") or "")
        clean_comment = str(clean_entry.get("comment") or clean_entry.get("name") or raw_comment)
        brackets = _extract_bracket_relations(raw_comment)
        _, keys = _extract_payload_keys(row, ("key", "primary_keys", "keys", "primaryKeys"))
        _, secondary_keys = _extract_payload_keys(row, ("keysecondary", "secondary_keys", "secondaryKeys"))
        placement = _describe_placement(
            position=row.get("position"),
            depth=row.get("depth"),
            order=row.get("order"),
            constant=row.get("constant"),
            selective=row.get("selective"),
            selective_logic=row.get("selectiveLogic"),
            exclude_recursion=row.get("excludeRecursion"),
            prevent_recursion=row.get("preventRecursion"),
            kind=kind,
        )
        normalized.append({
            "index": idx,
            "uid": uid_int,
            "raw_comment": raw_comment,
            "clean_comment": clean_comment,
            "display_name": _clean_entry_display_name(clean_comment, f"条目_{idx + 1}"),
            "raw_content": raw_content,
            "clean_content": strip_res["clean_content"],
            "clean_entry": clean_entry,
            "strip_info": strip_res,
            "key": keys,
            "keysecondary": secondary_keys,
            "placement": placement,
            "brackets": brackets,
            "role": str(row.get("submission_role") or ""),
        })
    return normalized


def submission_tag_spec() -> dict[str, Any]:
    """返回命定创意工坊真实的 02 分类与 7 组官方预设标签词表。"""
    return {
        "categories": list(SUBMISSION_CATEGORIES),
        "forbidden_categories": sorted(FORBIDDEN_CATEGORIES),
        "kind_to_category": dict(KIND_TO_CATEGORY),
        "cover_tags_limit": COVER_TAGS_LIMIT,
        "preset_tag_groups": [
            {"group": row["group"], "tags": list(row["tags"])}
            for row in PRESET_TAG_GROUPS
        ],
    }


def _extract_raw_taxonomy_value(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return None


def normalize_submission_taxonomy(
    kind: str | None,
    payload: dict[str, Any] | None,
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """规范化并校验 02 分类与标签（3 分类 + 7 组官方预设标签 + 自定义标签 + 封面展示标签 <= 5）。"""
    data = payload if isinstance(payload, dict) else {}
    raw_cat_val = _extract_raw_taxonomy_value(data, "category")
    raw_category = str(raw_cat_val).strip() if raw_cat_val is not None else ""
    category_explicit = bool(raw_category)
    category_forbidden = False
    category_error = ""

    if not raw_category:
        category = KIND_TO_CATEGORY.get(str(kind or ""), "")
        category_valid = category in SUBMISSION_CATEGORIES
        if not category_valid:
            category_error = "请从「扩展 / 角色 / 事件」中选择作品分类。"
    elif raw_category in SUBMISSION_CATEGORIES:
        category = raw_category
        category_valid = True
    elif raw_category in KIND_TO_CATEGORY:
        category = KIND_TO_CATEGORY[raw_category]
        category_valid = True
    elif raw_category in FORBIDDEN_CATEGORIES:
        category = raw_category
        category_valid = False
        category_forbidden = True
        category_error = "命定织谱不支持「系统核心」分类投稿，请在「扩展 / 角色 / 事件」中选择。"
    else:
        category = raw_category
        category_valid = False
        category_error = f"不支持的作品分类「{raw_category}」，仅支持：{' / '.join(SUBMISSION_CATEGORIES)}。"

    if strict and not category_valid:
        raise ValueError(category_error)

    # 解析 7 组官方预设标签
    raw_preset = _extract_raw_taxonomy_value(data, "preset_tags", "presetTags")
    grouped: dict[str, list[str]] = {g: [] for g in _PRESET_GROUP_ORDER}
    invalid_preset_tags: list[dict[str, str]] = []
    invalid_preset_groups: list[str] = []

    def _add_tag(group_name: str, tag: str) -> None:
        if tag not in grouped[group_name]:
            grouped[group_name].append(tag)

    if raw_preset is None or raw_preset == "" or raw_preset == [] or raw_preset == {}:
        pass
    elif isinstance(raw_preset, dict):
        for raw_group, raw_vals in raw_preset.items():
            gname = str(raw_group or "").strip()
            tags = _normalize_str_list(raw_vals)
            if gname not in _PRESET_GROUP_TAG_SET:
                if gname:
                    invalid_preset_groups.append(gname)
                for tag in tags:
                    actual_group = _PRESET_TAG_TO_GROUP.get(tag)
                    if actual_group:
                        invalid_preset_tags.append({
                            "group": gname,
                            "tag": tag,
                            "reason": f"分组「{gname}」不是官方预设标签组（标签「{tag}」属于「{actual_group}」组）。",
                        })
                    else:
                        invalid_preset_tags.append({
                            "group": gname,
                            "tag": tag,
                            "reason": f"「{tag}」不在官方 7 组预设标签中，请移入自定义补充标签。",
                        })
                continue
            allowed_in_group = _PRESET_GROUP_TAG_SET[gname]
            for tag in tags:
                if tag in allowed_in_group:
                    _add_tag(gname, tag)
                else:
                    actual_group = _PRESET_TAG_TO_GROUP.get(tag)
                    if actual_group:
                        invalid_preset_tags.append({
                            "group": gname,
                            "tag": tag,
                            "reason": f"「{tag}」不属于「{gname}」组，应在「{actual_group}」组中点选。",
                        })
                    else:
                        invalid_preset_tags.append({
                            "group": gname,
                            "tag": tag,
                            "reason": f"「{tag}」不在官方 7 组预设标签中，请改填到自定义补充标签。",
                        })
    elif isinstance(raw_preset, (list, tuple, set, str)):
        for tag in _normalize_str_list(raw_preset):
            actual_group = _PRESET_TAG_TO_GROUP.get(tag)
            if actual_group:
                _add_tag(actual_group, tag)
            else:
                invalid_preset_tags.append({
                    "group": "",
                    "tag": tag,
                    "reason": f"「{tag}」不在官方 7 组预设标签中，请改填到自定义补充标签。",
                })
    else:
        invalid_preset_tags.append({
            "group": "",
            "tag": str(raw_preset),
            "reason": "预设标签格式无效，请传入按官方 7 组分组的对象或标签列表。",
        })

    if strict and (invalid_preset_tags or invalid_preset_groups):
        sample = "；".join(item["reason"] for item in invalid_preset_tags[:3])
        if not sample and invalid_preset_groups:
            sample = f"无效的预设标签分组：{'、'.join(invalid_preset_groups[:3])}。"
        raise ValueError(sample)

    # 按官方词表顺序整理每组内的标签顺序，并只保留非空分组作为存储对象
    preset_tags_clean: dict[str, list[str]] = {}
    preset_tags_by_group: list[dict[str, Any]] = []
    preset_tags_flat: list[str] = []
    for gname in _PRESET_GROUP_ORDER:
        chosen = grouped[gname]
        if chosen:
            order_index = {tag: idx for idx, tag in enumerate(_PRESET_GROUP_TAGS[gname])}
            chosen_sorted = sorted(chosen, key=lambda t: order_index.get(t, 999))
            preset_tags_clean[gname] = chosen_sorted
            preset_tags_by_group.append({"group": gname, "tags": chosen_sorted})
            preset_tags_flat.extend(chosen_sorted)

    # 自定义补充标签
    raw_custom = _extract_raw_taxonomy_value(data, "custom_tags", "customTags")
    custom_tags = _normalize_str_list(raw_custom)

    # 封面展示标签（上限 5 个）
    raw_cover = _extract_raw_taxonomy_value(data, "cover_tags", "coverTags")
    cover_tags = _normalize_str_list(raw_cover)
    cover_tags_over_limit = len(cover_tags) > COVER_TAGS_LIMIT
    if strict and cover_tags_over_limit:
        raise ValueError(f"封面展示标签最多只能选 {COVER_TAGS_LIMIT} 个（当前填了 {len(cover_tags)} 个）。")

    # 关联角色立绘封面信息
    cover_portrait_url = str(_extract_raw_taxonomy_value(data, "cover_portrait_url", "coverPortraitUrl") or "").strip()
    cover_portrait_key = str(_extract_raw_taxonomy_value(data, "cover_portrait_key", "coverPortraitKey") or "").strip()
    cover_source_ref = str(_extract_raw_taxonomy_value(data, "cover_source_ref", "coverSourceRef") or "").strip()
    cover_dossier_id = str(_extract_raw_taxonomy_value(data, "cover_dossier_id", "coverDossierId") or "").strip()

    return {
        "category": category,
        "category_explicit": category_explicit,
        "category_valid": category_valid,
        "category_forbidden": category_forbidden,
        "category_error": category_error,
        "preset_tags": preset_tags_clean,
        "preset_tags_by_group": preset_tags_by_group,
        "preset_tags_flat": preset_tags_flat,
        "invalid_preset_tags": invalid_preset_tags,
        "invalid_preset_groups": invalid_preset_groups,
        "custom_tags": custom_tags,
        "cover_tags": cover_tags,
        "cover_tags_limit": COVER_TAGS_LIMIT,
        "cover_tags_over_limit": cover_tags_over_limit,
        "cover_portrait_url": cover_portrait_url,
        "cover_portrait_key": cover_portrait_key,
        "cover_source_ref": cover_source_ref,
        "cover_dossier_id": cover_dossier_id,
    }
