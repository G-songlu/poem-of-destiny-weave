"""解析与生成扩展条目的方括号指令。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from .worldbook_entries import (
    _build_worldbook_entry,
    _clean_tag_token,
    _dedupe_clean_list,
    _deterministic_uid,
    _strip_macro_delimiters,
    _validate_uid,
    verify_expansion_entries_ejs,
)


# 官方世界书与社区常用方括号前缀/分类/修饰标签
_SCOPE_TAGS: frozenset[str] = frozenset({"WS", "DLC", "本体", "工坊记录"})
_CATEGORY_TAGS: frozenset[str] = frozenset(
    {
        "扩展",
        "角色",
        "事件",
        "世界设定",
        "种族",
        "势力",
        "组织",
        "冒险区域",
        "产业",
        "怪物生态",
        "额外设定",
        "变量",
        "控制",
        "命定系统",
        "快捷功能",
    }
)
_MODIFIER_TAGS: frozenset[str] = frozenset(
    {
        "mvu_update",
        "InitVar",
        "可选",
        "print_F",
        "智慧生物",
        "地块",
        "城镇",
        "城市",
        "大型城市",
        "派系",
        "节庆",
        "分割线",
        "非专用预设需开启的条目",
    }
)

# 通用章节标题（在不同势力下大量重复，不可单凭标题相同误判冲突）
_GENERIC_SUBCHAPTER_TITLES: frozenset[str] = frozenset(
    {
        "总览",
        "概览",
        "政治与社会",
        "地理",
        "地理概览",
        "地理与文化",
        "地理与治理",
        "文化",
        "节日与习俗",
        "节庆总览",
        "贵族",
        "贵族家族",
        "派阀",
        "活动",
        "外城区",
        "内城区",
        "中城区",
        "上城区",
        "下城区",
        "港湾区",
        "商业区",
        "居民区",
        "工业区",
        "变量更新规则",
        "变量初始化",
        "入口引导",
        "作用",
        "岛",
        "雨",
    }
)

# 过于泛化的常见关键词，不计入专有关键词碰撞
_GENERIC_KEYWORDS: frozenset[str] = frozenset(
    {
        "政治",
        "权力",
        "权力结构",
        "结构",
        "统治",
        "政体",
        "制度",
        "地理",
        "环境",
        "气候",
        "地形",
        "文化",
        "庆典",
        "节日",
        "节庆",
        "习俗",
        "仪式",
        "传统",
        "建筑",
        "设施",
        "经济",
        "产业",
        "商业",
        "贸易",
        "港口",
        "城邦",
        "城镇",
        "城市",
        "聚落",
        "部落",
        "酒馆",
        "旅馆",
        "旅店",
        "集市",
        "商业街",
        "商店",
        "工坊",
        "学院",
        "学园",
        "学校",
        "教堂",
        "神殿",
        "教会",
        "战斗",
        "攻击",
        "防御",
        "技能",
        "装备",
        "道具",
        "任务",
        "委托",
        "冒险",
        "讨伐",
        "快速",
        "解决",
        "计算",
        "结算",
        "跳过",
        "招募",
        "邀请",
        "外城区",
        "内城区",
        "中城区",
        "上城区",
        "下城区",
        "总览",
        "概览",
        "简介",
        "活动",
        "人类",
        "人",
        "王国",
        "帝国",
        "联盟",
        "联邦",
        "领地",
        "势力",
        "组织",
        "角色",
        "事件",
        "地下",
        "地下城",
        "迷宫",
        "废墟",
        "深海",
        "草原",
        "森林",
        "山谷",
        "平原",
        "海峡",
        "群岛",
        "边境",
        "贵族",
        "平民",
        "奴隶",
        "黑市",
        "商会",
        "公会",
        "魔物",
        "魔兽",
        "怪物",
        "本体",
        "神明",
        "信仰",
        "魔法",
        "炼金",
        "锻造",
        "历史",
        "故事",
        "规则",
    }
)


_HEAD_BRACKET_RE = re.compile(r"\s*[\[［]([^\]］\r\n]+)[\]］]")
_TRAILING_NOTE_RE = re.compile(r"\s*[（(][^()（）]{1,160}[)）]\s*$")


def _strip_author_note(title: str) -> str:
    cleaned = str(title or "").strip()
    while True:
        updated = _TRAILING_NOTE_RE.sub("", cleaned).strip()
        if updated == cleaned or not updated:
            break
        cleaned = updated
    return cleaned


def _norm_compare_key(text: str) -> str:
    return re.sub(r"[\s·•・\-_—–：:()（）\[\]【】《》<>]+", "", str(text or "")).casefold()


# ============================================================================
# 一、原生 `[!旧条目][>挂接目标]启用替换` 语法解析与生成器
# ============================================================================


def parse_expansion_directives(comment: str) -> dict[str, Any]:
    """精确解析扩展条目标题中的扩展名、`[!禁用旧条]`、`[>挂接/替换目标]`、`[<前置依赖]` 与 `启用替换` 控制标志。"""
    raw = str(comment or "").strip()
    brackets: list[str] = []
    pos = 0
    while True:
        match = _HEAD_BRACKET_RE.match(raw, pos)
        if not match:
            break
        brackets.append(match.group(1).strip())
        pos = match.end()
    tail_title = raw[pos:].strip()

    has_ws_prefix = False
    has_dlc_prefix = False
    has_official_prefix = False
    category = ""
    expansion_name = ""
    sub_tags: list[str] = []
    disable_targets: list[str] = []
    replace_targets: list[str] = []
    require_targets: list[str] = []

    seen_disable: set[str] = set()
    seen_replace: set[str] = set()
    seen_require: set[str] = set()

    for token in brackets:
        if not token:
            continue
        if token == "WS":
            has_ws_prefix = True
            continue
        if token == "DLC":
            has_dlc_prefix = True
            continue
        if token == "本体":
            has_official_prefix = True
            continue
        if token in _SCOPE_TAGS:
            sub_tags.append(token)
            continue

        lead = token[0]
        if lead in ("!", "！"):
            target = token[1:].strip()
            if target and target not in seen_disable:
                seen_disable.add(target)
                disable_targets.append(target)
            continue
        if lead in (">", "＞"):
            target = token[1:].strip()
            if target and target not in seen_replace:
                seen_replace.add(target)
                replace_targets.append(target)
            continue
        if lead in ("<", "＜"):
            target = token[1:].strip()
            if target and target not in seen_require:
                seen_require.add(target)
                require_targets.append(target)
            continue

        if not category and token in _CATEGORY_TAGS:
            category = token
            continue

        if not expansion_name and category and token not in _MODIFIER_TAGS and token not in _CATEGORY_TAGS:
            expansion_name = token
            continue

        sub_tags.append(token)

    clean_tail = _strip_author_note(tail_title)
    is_enable_replace = clean_tail == "启用替换" or (
        clean_tail.startswith("启用替换") and bool(disable_targets or replace_targets or category == "扩展")
    )
    has_directives = bool(disable_targets or replace_targets or require_targets)
    if is_enable_replace:
        directive_mode = "control_entry"
    elif disable_targets or replace_targets:
        directive_mode = "inline_replace"
    elif require_targets:
        directive_mode = "dependency_only"
    else:
        directive_mode = "none"

    return {
        "raw_comment": raw,
        "has_ws_prefix": has_ws_prefix,
        "has_dlc_prefix": has_dlc_prefix,
        "has_official_prefix": has_official_prefix,
        "category": category,
        "expansion_name": expansion_name,
        "sub_tags": sub_tags,
        "disable_targets": disable_targets,
        "replace_targets": replace_targets,
        "require_targets": require_targets,
        "is_enable_replace": is_enable_replace,
        "has_directives": has_directives,
        "directive_mode": directive_mode,
        "tail_title": tail_title,
        "clean_tail_title": clean_tail,
        "all_brackets": brackets,
        "is_mvu_update": "mvu_update" in sub_tags or "mvu_update" in brackets,
    }


def build_enable_replace_comment(
    expansion_name: str,
    *,
    disable_targets: Sequence[str] = (),
    replace_targets: Sequence[str] = (),
) -> str:
    """拼装规范的 `[DLC][扩展][<扩展名>][!<旧条>][><挂接目标>]启用替换` 标题。"""
    clean_name = _clean_tag_token(expansion_name)
    if not clean_name:
        raise ValueError("扩展名称不能为空。")
    disables = _dedupe_clean_list(disable_targets, strip_prefixes="!！")
    replaces = _dedupe_clean_list(replace_targets, strip_prefixes=">＞")
    parts = ["[DLC]", "[扩展]", f"[{clean_name}]"]
    parts.extend(f"[!{t}]" for t in disables)
    parts.extend(f"[>{t}]" for t in replaces)
    return "".join(parts) + "启用替换"


def generate_enable_replace_entry(
    expansion_name: str,
    *,
    disable_targets: Sequence[str] = (),
    replace_targets: Sequence[str] = (),
    order: int = 10,
    content_notes: str = "",
    position: int = 0,
    depth: int = 4,
    uid: int | None = None,
    validate_ejs: bool = True,
) -> dict[str, Any]:
    """生成对齐本机 `现装 DLC` 真实范本的 `启用替换` 控制条目，并经 `parse_ejs.mjs` 静态预检。

    正文采用零上下文占用的静态 EJS 占位块（对标 `现装 DLC` `uid=214653` 冒险者扩展控制条）；
    若有 `content_notes` 则安全封装进 `<%# ... %>` 注释块，确保发往模型的 token 占用为 0 且 100% 通过静态 AST 校验。
    """
    clean_name = _clean_tag_token(expansion_name)
    if not clean_name:
        raise ValueError("扩展名称不能为空。")
    disables = _dedupe_clean_list(disable_targets, strip_prefixes="!！")
    replaces = _dedupe_clean_list(replace_targets, strip_prefixes=">＞")
    comment = build_enable_replace_comment(
        clean_name,
        disable_targets=disables,
        replace_targets=replaces,
    )

    note_lines: list[str] = []
    if content_notes and str(content_notes).strip():
        safe_notes = _strip_macro_delimiters(str(content_notes).strip())
        note_lines.append(f"扩展控制说明（{clean_name}）：")
        if disables:
            note_lines.append("互斥/禁用旧条：" + "、".join(f"[!{t}]" for t in disables))
        if replaces:
            note_lines.append("挂接/替换目标：" + "、".join(f"[>{t}]" for t in replaces))
        note_lines.append(safe_notes)

    if note_lines:
        body = "<%#\n" + "\n".join(note_lines) + "\n%>\n<%_ { _%><%_ } _%>"
    else:
        body = "<%_ { _%><%_ } _%>"

    entry_uid = _validate_uid(uid) if uid is not None else _deterministic_uid(f"enable_replace:{comment}")
    if entry_uid is None:
        raise ValueError(f"非法的条目 UID: {uid!r}")

    entry = _build_worldbook_entry(
        uid=entry_uid,
        comment=comment,
        content=body,
        order=int(order),
        position=int(position),
        depth=int(depth),
        constant=True,
        disable=False,
        selective=False,
        selective_logic=0,
        key=[],
        keysecondary=[],
        role=0,
        display_index=0,
        exclude_recursion=True,
        prevent_recursion=True,
    )

    if validate_ejs:
        check = verify_expansion_entries_ejs([entry])
        if not check["ok"]:
            detail = "; ".join(err["detail"] for err in check["errors"])
            raise ValueError(f"启用替换控制条目静态 EJS 校验未通过：{detail}")
        if check["warnings"]:
            detail = "; ".join(w["detail"] for w in check["warnings"])
            raise ValueError(f"启用替换控制条目存在静态安全告警：{detail}")

    return entry
