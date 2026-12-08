"""加载官方 MVU 变量树，收集已声明的扩展命名空间。"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .guardrail_sources import (
    _CACHE_MISSING,
    _MVU_CACHE,
    _cache_get,
    _cache_set,
    _file_cache_key,
    _levenshtein,
    _mask_ejs_preserve_lines,
    _read_book_entries,
    _resolve_default_source_paths,
)


# ---------------------------------------------------------------------------
# 官方 MVU 权威路径树（对齐 官方世界书 uid=7 + uid=5 + uid=6 + uid=540）
# 节点格式：
#   {"kind": "object", "fields": {...}, "wildcard": <node>|None, "allow_custom_namespace": bool}
#   {"kind": "scalar", "type": "str"|"int"|"number"|"bool"|"list_str", ...}
# ---------------------------------------------------------------------------
def _scalar(
    vtype: str,
    *,
    readonly: bool = False,
    script_managed: bool = False,
    one_way_true: bool = False,
    min_val: float | None = None,
    max_val: float | None = None,
    enum: tuple[str, ...] | None = None,
    non_negative: bool = False,
    source_ref: str = "官方世界书#uid=7",
) -> dict[str, Any]:
    return {
        "kind": "scalar",
        "type": vtype,
        "readonly": readonly,
        "script_managed": script_managed,
        "one_way_true": one_way_true,
        "min": min_val,
        "max": max_val,
        "enum": enum,
        "non_negative": non_negative,
        "source_ref": source_ref,
    }


def _obj(
    fields: dict[str, Any] | None = None,
    *,
    wildcard: dict[str, Any] | None = None,
    readonly: bool = False,
    allow_event_namespace: bool = False,
    source_ref: str = "官方世界书#uid=7",
) -> dict[str, Any]:
    return {
        "kind": "object",
        "fields": dict(fields or {}),
        "wildcard": wildcard,
        "readonly": readonly,
        "allow_event_namespace": allow_event_namespace,
        "source_ref": source_ref,
    }


def _build_resource_schema() -> dict[str, Any]:
    return _obj(
        {
            "当前": _scalar("number"),
            "上限": _obj(
                {
                    "_基础": _scalar("number", readonly=True, source_ref="官方世界书#uid=7"),
                    "额外": _scalar("number"),
                }
            ),
        }
    )


def _build_character_common_fields(*, is_protagonist: bool) -> dict[str, Any]:
    attr_fields = {k: _scalar("int", min_val=0, max_val=20) for k in ("力量", "敏捷", "体质", "智力", "精神")}
    effect_map = _obj(wildcard=_scalar("str"))
    internal_asset = _obj(
        {
            "品质": _scalar("str"),
            "类型": _scalar("str"),  # 领地扩展兵种条目合法使用
            "标签": _scalar("list_str"),
            "数量": _scalar("int", non_negative=True),
            "效果": effect_map,
            "描述": _scalar("str"),
            "总占用空间": _scalar("str"),
        }
    )
    fields: dict[str, Any] = {
        "种族": _scalar("str"),
        "身份": _scalar("list_str"),
        "职业": _scalar("list_str"),
        "生命层级": _scalar(
            "str",
            script_managed=is_protagonist,
            source_ref="官方世界书#uid=60" if is_protagonist else "官方世界书#uid=7",
        ),
        "等级": _scalar(
            "int",
            min_val=1,
            max_val=25,
            script_managed=is_protagonist,
            source_ref="官方世界书#uid=60" if is_protagonist else "官方世界书#uid=7",
        ),
        "属性": _obj(attr_fields),
        "生命值": _build_resource_schema(),
        "法力值": _build_resource_schema(),
        "体力值": _build_resource_schema(),
        "状态效果": _obj(
            wildcard=_obj(
                {
                    "类型": _scalar("str", enum=("增益", "减益", "特殊")),
                    "效果": _scalar("str"),
                    "层数": _scalar("int", non_negative=True),
                    "剩余时间": _scalar("str"),
                    "来源": _scalar("str"),
                }
            )
        ),
        "背包": _obj(
            wildcard=_obj(
                {
                    "品质": _scalar("str"),
                    "类型": _scalar("str"),
                    "数量": _scalar("int", non_negative=True),
                    "标签": _scalar("list_str"),
                    "效果": effect_map,
                    "描述": _scalar("str"),
                }
            )
        ),
        "装备": _obj(
            wildcard=_obj(
                {
                    "品质": _scalar("str"),
                    "类型": _scalar("str"),
                    "标签": _scalar("list_str"),
                    "效果": effect_map,
                    "描述": _scalar("str"),
                    "位置": _scalar("str"),
                }
            )
        ),
        "技能": _obj(
            wildcard=_obj(
                {
                    "品质": _scalar("str"),
                    "类型": _scalar("str"),
                    "消耗": _scalar("str"),
                    "标签": _scalar("list_str"),
                    "效果": effect_map,
                    "描述": _scalar("str"),
                }
            )
        ),
        "资产": _obj(
            wildcard=_obj(
                {
                    "品质": _scalar("str"),
                    "类型": _scalar("str"),
                    "标签": _scalar("list_str"),
                    "总空间": _scalar("str"),
                    "结算": _scalar("str"),
                    "描述": _scalar("str"),
                    "位置": _scalar("str"),
                    "内部资产": _obj(wildcard=internal_asset),
                }
            )
        ),
        "登神长阶": _obj(
            {
                "是否开启": _scalar("bool", one_way_true=True, source_ref="官方世界书#uid=7"),
                "要素": _obj(wildcard=_obj(wildcard=_scalar("str"))),
                "权能": _obj(wildcard=_obj(wildcard=_scalar("str"))),
                "法则": _obj(wildcard=_obj(wildcard=_scalar("str"))),
                "神位": _scalar("str"),
                "神国": _obj({"名称": _scalar("str"), "描述": _scalar("str")}),
            }
        ),
    }
    if is_protagonist:
        fields.update(
            {
                "累计经验值": _scalar("number", non_negative=True),
                "升级所需经验": _scalar("number", non_negative=True, script_managed=True, source_ref="官方世界书#uid=60"),
                "属性点": _scalar("int", non_negative=True),
                "金钱": _scalar("int"),
            }
        )
    else:
        fields.update(
            {
                "在场": _scalar("bool"),
                "性格": _scalar("str"),
                "喜爱": _scalar("str"),
                "外貌": _scalar("str"),
                "着装": _scalar("str"),
                "命定契约": _scalar("bool", one_way_true=True, source_ref="官方世界书#uid=7"),
                "好感度": _scalar("number", min_val=-100, max_val=100),
                "心里话": _scalar("str"),
                "背景故事": _scalar("str"),
            }
        )
    return fields


def build_official_mvu_schema() -> dict[str, Any]:
    """构造完整的官方 MVU 根路径树（对齐 uid=7 / uid=5 / uid=540）。"""
    return _obj(
        {
            "世界": _obj({"时间": _scalar("str"), "地点": _scalar("str")}),
            "任务列表": _obj(
                wildcard=_obj(
                    {
                        "状态": _scalar("str"),
                        "关注度": _scalar("str", enum=("高", "中", "低")),
                        "进展": _scalar("str"),
                        "详情": _scalar("str"),
                        "目标": _scalar("str"),
                        "奖励": _scalar("str"),
                    }
                )
            ),
            "主角": _obj(_build_character_common_fields(is_protagonist=True)),
            "命运点数": _scalar("number", non_negative=True),
            "关系列表": _obj(wildcard=_obj(_build_character_common_fields(is_protagonist=False))),
            "新闻": _obj(
                {
                    "阿斯塔利亚快讯": _obj(
                        {k: _scalar("str") for k in ("势力要闻", "尊位行迹", "军事行动", "经济动脉", "灾害预警")}
                    ),
                    "酒馆留言板": _obj(
                        {k: _scalar("str") for k in ("高额悬赏", "冒险发现", "怪物异动", "通缉要犯", "宝物传闻")}
                    ),
                    "午后茶会": _obj(
                        {k: _scalar("str") for k in ("社交逸闻", "千里远望", "命运涟漪", "邂逅预兆")}
                    ),
                }
            ),
            "事件": _obj(
                {
                    "开启": _scalar("bool"),
                    "结束": _scalar("bool"),
                    "标题": _scalar("str"),
                    "阶段": _scalar("str"),
                    "已完成事件": _scalar("list_str"),
                    "信号": _scalar("list_str", source_ref="官方世界书#uid=540"),
                },
                allow_event_namespace=True,
            ),
        }
    )


# 常见错误写法 -> 权威路径/子键纠偏别名表（辅助 Levenshtein 给出高精度人类可读建议）
_ROOT_ALIASES: dict[str, str] = {
    "玩家": "主角",
    "主人公": "主角",
    "主控": "主角",
    "角色": "关系列表",
    "人物": "关系列表",
    "角色列表": "关系列表",
    "人物列表": "关系列表",
    "NPC": "关系列表",
    "同伴": "关系列表",
    "好感度": "关系列表.<角色名>.好感度",
    "任务": "任务列表",
    "命运点": "命运点数",
    "FP": "命运点数",
    "时间": "世界.时间",
    "地点": "世界.地点",
    "背包": "主角.背包",
    "装备": "主角.装备",
    "技能": "主角.技能",
    "资产": "主角.资产",
    "属性": "主角.属性",
    "血量": "主角.生命值",
    "生命": "主角.生命值",
    "法力": "主角.法力值",
    "蓝量": "主角.法力值",
    "体力": "主角.体力值",
    "金钱": "主角.金钱",
}

_SEGMENT_ALIASES: dict[str, dict[str, str]] = {
    "主角": {
        "血量": "生命值",
        "生命": "生命值",
        "HP": "生命值",
        "法力": "法力值",
        "蓝量": "法力值",
        "魔力": "法力值",
        "魔力值": "法力值",
        "MP": "法力值",
        "体力": "体力值",
        "精力": "体力值",
        "SP": "体力值",
        "经验": "累计经验值",
        "经验值": "累计经验值",
        "金币": "金钱",
        "货币": "金钱",
        "资金": "金钱",
        "层级": "生命层级",
        "五维": "属性",
        "五维属性": "属性",
        "状态": "状态效果",
        "道具": "背包",
        "物品": "背包",
        "登神": "登神长阶",
        "称号": "身份",
    },
    "关系列表.*": {
        "血量": "生命值",
        "生命": "生命值",
        "HP": "生命值",
        "法力": "法力值",
        "蓝量": "法力值",
        "魔力": "法力值",
        "MP": "法力值",
        "体力": "体力值",
        "SP": "体力值",
        "好感": "好感度",
        "契约": "命定契约",
        "衣着": "着装",
        "服装": "着装",
        "外貌特质": "外貌",
        "背景": "背景故事",
        "状态": "状态效果",
        "道具": "背包",
        "层级": "生命层级",
        "五维": "属性",
        "登神": "登神长阶",
    },
    "上限": {
        "基础": "_基础",
        "基础上限": "_基础",
        "额外上限": "额外",
        "加成": "额外",
    },
    "事件": {
        "完成事件": "已完成事件",
        "已完成": "已完成事件",
        "完成列表": "已完成事件",
        "已完结事件": "已完成事件",
        "事件开启": "开启",
        "开关": "开启",
        "事件结束": "结束",
        "事件标题": "标题",
        "名称": "标题",
        "事件阶段": "阶段",
        "事件信号": "信号",
        "信号列表": "信号",
    },
    "世界": {
        "日期": "时间",
        "当前时间": "时间",
        "位置": "地点",
        "坐标": "地点",
        "当前地点": "地点",
    },
    "任务列表.*": {
        "描述": "详情",
        "委托": "详情",
        "内容": "详情",
        "优先级": "关注度",
        "进度": "进展",
    },
}

_EVENT_CORE_KEYS = frozenset({"开启", "结束", "标题", "阶段", "已完成事件", "信号"})
_OFFICIAL_JSONPATCH_OPS = frozenset({"replace", "delta", "insert", "remove", "move"})


# ---------------------------------------------------------------------------
# 模块 B：官方 uid=7 MVU 变量路径静态校验器
# ---------------------------------------------------------------------------
def _unescape_json_pointer(seg: str) -> str:
    return seg.replace("~1", "/").replace("~0", "~")


def _split_mvu_path(raw_path: str) -> tuple[list[str], str, bool]:
    """将点分路径或 JSON Pointer 标准化为 (segments, canonical_dot_path, has_dynamic)。"""
    s = raw_path.strip()
    if not s:
        return [], "", False

    # 1. 先处理 JS 字符串拼接与模板字符串（必须在剥外层引号前完成！）
    has_dynamic = False
    if "+" in s and ("'" in s or '"' in s):
        has_dynamic = True
        parts_js = [p.strip() for p in s.split("+")]
        rebuilt: list[str] = []
        for p in parts_js:
            if len(p) >= 2 and p[0] == p[-1] and p[0] in ("'", '"', "`"):
                rebuilt.append(p[1:-1])
            elif p:
                rebuilt.append("<dynamic>")
        s = "".join(rebuilt)
    else:
        s = s.strip("\"'`")

    if "${" in s:
        has_dynamic = True
        s = re.sub(r"\$\{[^}]+\}", "<dynamic>", s)
    if "<EJS_DYNAMIC>" in s:
        has_dynamic = True

    # 2. JSON Pointer 模式
    if s.startswith("/"):
        raw_segs = [_unescape_json_pointer(p) for p in s.lstrip("/").split("/") if p != ""]
        if raw_segs and raw_segs[0] == "stat_data":
            raw_segs = raw_segs[1:]
        return raw_segs, ".".join(raw_segs), has_dynamic

    # 3. 点分 / 方括号索引模式，如 `stat_data.关系列表["角色名"].技能` 或 `stat_data.关系列表[<dynamic>].<dynamic>`
    s = re.sub(r"^stat_data\.?", "", s)
    if not s:
        return [], "", has_dynamic

    def _bracket_repl(m: re.Match[str]) -> str:
        inner = m.group(1).strip()
        if len(inner) >= 2 and inner[0] == inner[-1] and inner[0] in ("'", '"'):
            return "." + inner[1:-1]
        return ".<dynamic>"

    if "[" in s:
        if re.search(r"\[[^\]]*\]", s):
            if not re.search(r"\[['\"][^'\"]+['\"]\]", s):
                has_dynamic = True
        s = re.sub(r"\[([^\]]+)\]", _bracket_repl, s)

    segs = [seg.strip() for seg in s.split(".") if seg.strip()]
    return segs, ".".join(segs), has_dynamic


def _normalize_path_str(raw_path: str) -> str:
    _, canon, _ = _split_mvu_path(raw_path)
    return canon


# ---------------------------------------------------------------------------
# 基线动态解析：uid=7 MVU 变量树 + canDLC / 现装 DLC 扩展命名空间提取
# ---------------------------------------------------------------------------
_YAML_RULE_LINE_RE = re.compile(r"^([ \t]*)([^:\r\n#]+?)\s*:\s*(.*)$")
_PATH_DECL_RE = re.compile(r"路径为\s*[`'「“\"]([^`'」”\"\r\n]+)[`'」”\"]")
_EVENT_VAR_PATH_RE = re.compile(
    r"['\"`]stat_data\.事件\.([A-Za-z0-9_\u4e00-\u9fff]+)(?:\.([A-Za-z0-9_\u4e00-\u9fff]+))?['\"`]"
)
_EVENT_PTR_PATH_RE = re.compile(
    r"['\"`]/事件/([A-Za-z0-9_\u4e00-\u9fff]+)(?:/([A-Za-z0-9_\u4e00-\u9fff]+))?['\"`]"
)


def _extract_extension_namespaces_from_rule_entry(
    content: str,
    comment: str,
    source_label: str,
) -> tuple[dict[str, dict[str, Any]], set[str], set[str]]:
    """从 [mvu_update] / 变量更新规则补充 条目静态解析扩展命名空间、已知子键及只读子路径。"""
    ext_schemas: dict[str, dict[str, Any]] = {}
    ext_prefixes: set[str] = set()
    ext_readonly: set[str] = set()

    prose = _mask_ejs_preserve_lines(content)
    # 1. 识别「路径为`事件.XXX`」型单命名空间规则（如 边陲之国 uid=482: 路径为`事件.莉莉`）
    decl_prefixes = [m.group(1).strip() for m in _PATH_DECL_RE.finditer(prose)]
    for pref in decl_prefixes:
        clean = pref.removeprefix("stat_data.").strip(".")
        if clean and clean != "事件.信号":
            ext_prefixes.add(clean)
            ext_schemas.setdefault(clean, {"fields": set(), "source": source_label})

    # 2. 解析缩进式 `variables_update_rules:` 或 `变量更新规则补充:` 块
    lines = prose.splitlines()
    in_rules_block = False
    base_indent = 0
    stack: list[tuple[int, str]] = []
    meta_keys = {"type", "check", "note", "format", "range", "transitions", "五维", "资源值"}

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.match(r"^(?:variables_update_rules|变量更新规则补充|.*变量更新规则[（(][^）)]*[）)])\s*[:：]\s*$", stripped):
            in_rules_block = True
            base_indent = len(line) - len(line.lstrip())
            stack = []
            # 若标题自带「路径为`事件.莉莉`」，将其作为根前缀压栈
            dm = _PATH_DECL_RE.search(stripped)
            if dm:
                root_pref = dm.group(1).strip().removeprefix("stat_data.").strip(".")
                if root_pref:
                    stack = [(base_indent, root_pref)]
            continue
        if not in_rules_block:
            continue
        if stripped.startswith("<") or stripped.startswith("---"):
            in_rules_block = False
            stack = []
            continue
        indent = len(line) - len(line.lstrip())
        if indent <= base_indent and not stripped.startswith("-"):
            in_rules_block = False
            stack = []
            continue
        if stripped.startswith("-"):
            # 识别规则中的只读/禁止改动声明，例如「禁止改动事件.月历.手记」
            for rm in re.finditer(r"(?:禁止改动|不可改动|只读)\s*[`'「“\"]?((?:事件|世界|主角)\.[A-Za-z0-9_\u4e00-\u9fff.]+)", stripped):
                ext_readonly.add(rm.group(1).rstrip("。，；;"))
            continue
        m = _YAML_RULE_LINE_RE.match(line)
        if not m:
            continue
        key = m.group(2).strip().strip("\"'")
        val = m.group(3).strip()
        if key in meta_keys or key.startswith("<") or " " in key:
            # 若 type 行是 inline 对象类型，例如 type: "{ 总计: number; 可用: number }"，提取其一级子键
            if key == "type" and "{" in val and "}" in val and stack:
                parent_path = ".".join(p for _, p in stack)
                sub_keys = re.findall(r"([A-Za-z0-9_\u4e00-\u9fff]+)\??\s*:", val)
                if parent_path.startswith("事件.") and len(parent_path.split(".")) >= 2:
                    ns = ".".join(parent_path.split(".")[:2])
                    ext_prefixes.add(ns)
                    ext_schemas.setdefault(ns, {"fields": set(), "source": source_label})
                    for sk in sub_keys:
                        if sk not in ("k", "k2"):
                            ext_schemas[ns]["fields"].add(f"{parent_path}.{sk}")
            continue

        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        full_path = ".".join(p for _, p in stack)
        parts = [seg for seg in full_path.split(".") if seg]
        if len(parts) >= 2 and parts[0] == "事件" and parts[1] not in _EVENT_CORE_KEYS:
            ns = f"事件.{parts[1]}"
            ext_prefixes.add(ns)
            ext_schemas.setdefault(ns, {"fields": set(), "source": source_label})
            if len(parts) >= 3:
                ext_schemas[ns]["fields"].add(".".join(parts))
        elif len(parts) >= 2 and parts[0] == "世界" and parts[1] not in ("时间", "地点"):
            ns = f"世界.{parts[1]}"
            ext_prefixes.add(ns)
            ext_schemas.setdefault(ns, {"fields": set(), "source": source_label})
            if len(parts) >= 3:
                ext_schemas[ns]["fields"].add(".".join(parts))

    # 3. 规则说明里的 `禁止改动事件.月历.手记` 等额外检查（兼容不在 yaml 块内的条目）
    for rm in re.finditer(r"(?:禁止改动|严禁改动|不可改动)\s*[`'「“\"]?((?:事件|世界|主角)\.[A-Za-z0-9_\u4e00-\u9fff.]+)", prose):
        ext_readonly.add(rm.group(1).rstrip("。，；;"))

    return ext_schemas, ext_prefixes, ext_readonly


def _looks_like_event_core_typo(seg: str) -> str | None:
    """判断事件子键是否疑似官方核心键（开启/结束/标题/阶段/已完成事件/信号）的拼写错误。"""
    if seg in _EVENT_CORE_KEYS:
        return None
    if seg in _SEGMENT_ALIASES["事件"]:
        return _SEGMENT_ALIASES["事件"][seg]
    # 明确的多字事件复合子键（如「阶段起始日」「冒险者扩展」「黑翼的远征」）不是核心键拼写错误
    if len(seg) >= 5 and seg not in ("已完成事件", "事件已完成", "完成事件列表"):
        return None
    for core in _EVENT_CORE_KEYS:
        dist = _levenshtein(seg, core)
        if len(core) >= 4 and dist <= 1:
            return core
        if len(core) == 2 and len(seg) == 2 and dist == 1:
            # 仅针对高度近似的两字错字，避免把正常两字名（如「莉莉」「密室」「月历」「进度」）误判为核心键拼写错误
            if any(ch in core for ch in seg) and seg not in ("进度", "月历", "莉莉", "密室"):
                return core
    return None


def load_mvu_schema_baseline(
    *,
    worldbook_path: str | Path | None = None,
    candlc_path: str | Path | None = None,
    dlc_path: str | Path | None = None,
    extra_allowed_prefixes: Iterable[str] | None = None,
) -> dict[str, Any]:
    """只读从官方世界书 uid=7、canDLC 与 现装 DLC 加载 MVU 权威路径树与已知扩展命名空间。"""
    defaults = _resolve_default_source_paths()
    wb_p = Path(worldbook_path) if worldbook_path is not None else defaults.get("official_worldbook")
    can_p = Path(candlc_path) if candlc_path is not None else defaults.get("candlc_framework")
    dlc_p = Path(dlc_path) if dlc_path is not None else defaults.get("primary_dlc")

    cache_parts: list[tuple[str, int, int]] = []
    for p in (wb_p, can_p, dlc_p):
        ck = _file_cache_key(p) if p is not None else None
        if ck is not None:
            cache_parts.append(ck)
    cache_key = tuple(cache_parts)

    cached = _cache_get(_MVU_CACHE, cache_key) if cache_key else _CACHE_MISSING
    if cached is not _CACHE_MISSING:
        base = cached
    else:
        schema = build_official_mvu_schema()
        ext_prefixes: set[str] = set()
        ext_schemas: dict[str, dict[str, Any]] = {}
        ext_readonly: set[str] = set()
        schema_source = "fallback:uid=7"

        # 1. 验证官方世界书 uid=7 & 提取世界书内置扩展（如 边陲之国 uid=482、冰之歌 uid=553、神选者 uid=550）
        wb_entries = _read_book_entries(wb_p)
        if wb_entries and wb_p is not None:
            e7 = next(
                (e for e in wb_entries if str(e.get("uid")) == "7" or "[mvu_update]变量更新规则" in str(e.get("comment", ""))),
                None,
            )
            if e7 is not None:
                schema_source = f"{wb_p.name}#uid={e7.get('uid', 7)}"
                # 动态检查 uid=7 中声明的顶层根键，若未来官方新增根键则兼容保留
                c7 = _mask_ejs_preserve_lines(str(e7.get("content", "")))
                for m_root in re.finditer(r"^  ([^\s:#<][^:\r\n]*?)\s*:\s*$", c7, re.M):
                    rk = m_root.group(1).strip().strip("\"'")
                    if rk and rk not in schema["fields"] and not rk.startswith("$"):
                        schema["fields"][rk] = _obj(wildcard=_scalar("str"), source_ref=schema_source)

        # 2. 扫描三本世界书的 [mvu_update] 规则与已声明的 `事件.<命名空间>` 扩展路径
        for role_label, book_path, elist in (
            ("official_worldbook", wb_p, wb_entries),
            ("candlc", can_p, _read_book_entries(can_p)),
            ("primary_dlc", dlc_p, _read_book_entries(dlc_p)),
        ):
            if not elist or book_path is None:
                continue
            for entry in elist:
                uid = entry.get("uid")
                cmt = str(entry.get("comment", ""))
                ct = str(entry.get("content", ""))
                if not ct:
                    continue
                is_mvu_rule = (
                    "mvu_update" in cmt.lower()
                    or "变量更新规则" in cmt
                    or "变量更新规则补充" in ct
                    or ("variables_update_rules:" in ct and str(uid) != "7")
                )
                src_tag = f"{book_path.name}#uid={uid}"
                if is_mvu_rule and str(uid) != "7":
                    sub_schemas, sub_prefixes, sub_ro = _extract_extension_namespaces_from_rule_entry(ct, cmt, src_tag)
                    ext_prefixes.update(sub_prefixes)
                    ext_readonly.update(sub_ro)
                    for k, v in sub_schemas.items():
                        existing = ext_schemas.setdefault(k, {"fields": set(), "source": v["source"]})
                        existing["fields"].update(v["fields"])

                # 对所有已安装的非禁用条目，静态提取其中合法使用的 `事件.<扩展名>` 子空间（过滤拼写近似核心键的条目）
                if not entry.get("disable", False):
                    for pat in (_EVENT_VAR_PATH_RE, _EVENT_PTR_PATH_RE):
                        for em in pat.finditer(ct):
                            sub_ns = em.group(1)
                            sub_child = em.group(2)
                            if sub_ns in _EVENT_CORE_KEYS or _looks_like_event_core_typo(sub_ns):
                                continue
                            # 仅当是嵌套命名空间（事件.<名>.<字段>）或已安装的扩展/事件键时收录为已知扩展前缀
                            if sub_child or any(tag in cmt for tag in ("[扩展]", "[事件]", "[命定系统]", "[角色]")):
                                ns_key = f"事件.{sub_ns}"
                                ext_prefixes.add(ns_key)
                                ext_schemas.setdefault(ns_key, {"fields": set(), "source": src_tag})

        # 离线兜底内置常见官方生态扩展（当未连接本机酒馆目录时，也不误报常见扩展）
        if not cache_key:
            for fallback_ext in ("事件.月历", "事件.冒险者扩展", "事件.狩猎行会", "事件.莉莉"):
                ext_prefixes.add(fallback_ext)
            ext_readonly.add("事件.月历.手记")

        base = {
            "schema": schema,
            "source": schema_source,
            "extension_prefixes": sorted(ext_prefixes),
            "extension_schemas": {
                k: {"fields": sorted(v["fields"]), "source": v["source"]}
                for k, v in ext_schemas.items()
            },
            "extension_readonly": sorted(ext_readonly),
        }
        if cache_key:
            _cache_set(_MVU_CACHE, cache_key, base)

    # 合并调用方临时指定的 extra_allowed_prefixes（不污染缓存）
    if not extra_allowed_prefixes:
        return base

    merged_prefixes = set(base["extension_prefixes"])
    for raw_pref in extra_allowed_prefixes:
        norm = _normalize_path_str(str(raw_pref))
        if norm:
            merged_prefixes.add(norm)
    return {
        **base,
        "extension_prefixes": sorted(merged_prefixes),
    }
