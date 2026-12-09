"""扩展工程的可选模板与多条目骨架。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from .directives import generate_enable_replace_entry
from .worldbook_entries import (
    ExpansionCompileError,
    SCHEMA_VERSION,
    _build_worldbook_entry,
    _clean_tag_token,
    _dedupe_clean_list,
    _deterministic_uid,
    _sanitize_namespace_key,
    _strip_macro_delimiters,
    verify_expansion_entries_ejs,
)


EXPANSION_TYPES = ("region_worldview", "gameplay_system", "era_legacy")
EXPANSION_TEMPLATES = (*EXPANSION_TYPES, "combat", "faction", "wonder", "race_pack", "blank")


# ============================================================================
# 二、多条目扩展结构树骨架生成器 (`scaffold_expansion_tree`)
# ============================================================================


def _build_mvu_update_entry_content(expansion_name: str, ns_key: str) -> str:
    """生成严格隔离命名空间（`stat_data.事件.<ns_key>`）的延迟门控 `[mvu_update]` 安全 EJS（含当前变量展示块，解开 uid=9 隐身）。"""
    safe_title = _strip_macro_delimiters(expansion_name)
    safe_ns = _sanitize_namespace_key(ns_key, fallback_seed=expansion_name)
    ns_json = json.dumps(safe_ns, ensure_ascii=False)
    path_json = json.dumps(f"stat_data.事件.{safe_ns}", ensure_ascii=False)
    return (
        "<%_ {\n"
        f"  const _extNs = {ns_json};\n"
        f"  const _extState = getMessageVar({path_json}, {{ defaults: null, noCache: true }});\n"
        "  const _extActive = Boolean(_extState && typeof _extState === 'object' && _extState.已开启 === true);\n"
        "  if (_extActive) {\n"
        "_%> \n"
        f"<当前{safe_title}变量>\n"
        "事件:\n"
        f"  {safe_ns}:\n"
        "    已开启: <%- Boolean(_extState.已开启) %>\n"
        "    当前阶段: <%- _extState.当前阶段 || '初入' %>\n"
        "    进度值: <%- Number(_extState.进度值 || 0) %>\n"
        "    设施等级: <%- JSON.stringify(_extState.设施等级 || {}) %>\n"
        f"</当前{safe_title}变量>\n\n"
        f"<{safe_title}·扩展变量写入协议>\n"
        f"- 命名空间隔离铁律：仅允许读写 `事件.{safe_ns}` 下的叶子字段，严禁覆写官方顶层核心根键（`事件`/`世界`/`任务列表`/`主角`/`命运点数`/`关系列表`/`新闻`）的父对象。\n"
        "- JSON Patch 操作符仅允许使用官方白名单 `replace` / `delta` / `insert` / `remove`，严禁使用 `add`。\n"
        f"</{safe_title}·扩展变量写入协议>\n\n"
        "variables_update_rules:\n"
        "  事件:\n"
        f"    {safe_ns}:\n"
        "      已开启:\n"
        "        type: boolean\n"
        "        check:\n"
        "          - 仅在首次准入或正式退出本子系统时切换布尔值\n"
        "      当前阶段:\n"
        "        type: string\n"
        "        check:\n"
        "          - 按核心规则与结算流程推进，不得无剧情依据跳阶\n"
        "      进度值:\n"
        "        type: number\n"
        "        check:\n"
        "          - 数值增减优先使用 delta，并在同一份 JSON Patch 内原子提交\n"
        "      设施等级:\n"
        "        type: Record<string, number>\n"
        "        check:\n"
        "          - 仅记录本扩展专属设施与解锁进度，不与官方主角资产混算\n"
        "<%_ } } _%>"
    )


def _build_entry_trigger_content(expansion_name: str, ns_key: str) -> str:
    safe_title = _strip_macro_delimiters(expansion_name)
    safe_ns = _sanitize_namespace_key(ns_key, fallback_seed=expansion_name)
    path_json = json.dumps(f"stat_data.事件.{safe_ns}.已开启", ensure_ascii=False)
    init_patch = json.dumps(
        {
            "op": "insert",
            "path": f"/事件/{safe_ns}",
            "value": {"已开启": True, "当前阶段": "初入", "进度值": 0, "设施等级": {}},
        },
        ensure_ascii=False,
    )
    return (
        "<%_ {\n"
        f"  const _extOpened = getMessageVar({path_json}, {{ defaults: false }}) === true;\n"
        "  if (!_extOpened) {\n"
        "_%> \n"
        f"<{safe_title}·入口触发器>\n"
        f"触发条件：当主角满足《{safe_title}·系统总览与准入条件》并主动选择开启本玩法时激活。\n"
        f"首次开启时，在 `<UpdateVariable>` 中执行以下单条合法 JSON Patch 初始化独立命名空间（不触碰官方核心根键）：\n"
        f"  {init_patch}\n"
        f"</{safe_title}·入口触发器>\n"
        "<%_ } } _%>"
    )


def scaffold_expansion_tree(
    expansion_name: str,
    expansion_type: str = "region_worldview",
    *,
    region_name: str | None = None,
    disable_targets: Sequence[str] = (),
    replace_targets: Sequence[str] = (),
    include_enable_replace: bool = True,
    include_race: bool = False,
    include_mvu: bool = True,
    include_companion_hooks: bool = True,
    base_order: int | None = None,
    era_name: str | None = None,
    namespace: str | None = None,
    summary: str = "",
) -> dict[str, Any]:
    """按扩展类型一键生成对齐官方世界书 `order` 区段习惯的多条目扩展骨架。

    支持三类扩展：
    - `region_worldview`：地域/国度/世界观扩展（对标《精灵王国 3》）
    - `gameplay_system`：玩法/子系统扩展（对标《冒险者扩展》《学院扩展》《暗黑地牢道途》）
    - `era_legacy`：后世时代编年扩展（为路线图第 14 项预留，默认挂接 `[>势力概览]`）
    """
    clean_name = _clean_tag_token(expansion_name)
    if not clean_name:
        raise ValueError("扩展名称不能为空。")
    if expansion_type not in EXPANSION_TEMPLATES:
        raise ValueError(f"不支持的起步模板 {expansion_type!r}，可选值：{', '.join(EXPANSION_TEMPLATES)}")

    disables = _dedupe_clean_list(disable_targets, strip_prefixes="!！")
    replaces = _dedupe_clean_list(replace_targets, strip_prefixes=">＞")
    if expansion_type == "era_legacy" and not replaces:
        replaces = ["势力概览"]

    used_uids: set[int] = set()
    entries: list[dict[str, Any]] = []
    order_plan: list[dict[str, Any]] = []

    def _add(role_key: str, entry: dict[str, Any]) -> None:
        uid = int(entry["uid"])
        if uid in used_uids:
            uid = _deterministic_uid(f"{clean_name}:{role_key}:{entry['comment']}", used_uids)
            entry["uid"] = uid
        else:
            used_uids.add(uid)
        entries.append(entry)
        order_plan.append(
            {
                "role": role_key,
                "uid": uid,
                "comment": entry["comment"],
                "order": entry["order"],
                "position": entry["position"],
                "depth": entry["depth"],
                "constant": entry["constant"],
            }
        )

    subject = _clean_tag_token(region_name or clean_name)
    ns_key = _sanitize_namespace_key(namespace or clean_name, fallback_seed=clean_name)
    summary_text = str(summary or "").strip() or f"{clean_name} 的独立扩展设定骨架，按需补充具体世界观或玩法正文。"

    if expansion_type == "region_worldview":
        anchor = 316 if base_order is None else int(base_order)
        if include_enable_replace:
            ctrl = generate_enable_replace_entry(
                clean_name,
                disable_targets=disables,
                replace_targets=replaces,
                order=1,
                position=0,
                depth=4,
                content_notes=f"地域/世界观扩展《{clean_name}》控制开关（对标《精灵王国3》结构）。",
            )
            _add("enable_replace", ctrl)

        if include_race:
            race_title = f"[DLC][扩展][{clean_name}][种族][智慧生物]{subject}原住民"
            _add(
                "race",
                _build_worldbook_entry(
                    uid=_deterministic_uid(f"{clean_name}:race:{subject}", used_uids),
                    comment=race_title,
                    content=(
                        f"---\n{subject}原住民:\n"
                        f"  概述: 隶属于{subject}地域生态的特色智慧种族草案。\n"
                        "  种族特质:\n"
                        "    感知: 待补充感官与环境适应特点\n"
                        "    体魄: 待补充体态、寿命与生活习性\n"
                        "  社会与分布: 主要聚居于核心地块与主城周边，遵循官方生命层级标尺（uid=62）。\n"
                    ),
                    order=14,
                    position=0,
                    depth=4,
                    constant=False,
                    selective=True,
                    key=[f"{subject}原住民", f"{subject}族"],
                    keysecondary=[],
                ),
            )

        region_specs = [
            (
                "overview",
                anchor,
                f"[DLC][扩展][{clean_name}]{subject}-总览",
                [subject, f"{subject}疆域", f"{subject}首府"],
                [],
                (
                    f"---\n势力-{subject}:\n"
                    "  概览:\n"
                    f"    定位: {summary_text}\n"
                    "    疆域: 待补充核心疆域、海陆边界与邻邦关系\n"
                    "    首都: 待补充主城名与所在核心地块\n"
                    "    统治体制: 待补充最高权力机构与地方治理方式\n"
                    "    主要威胁与张力: 待补充内外矛盾、商路争端或生态危机\n"
                ),
            ),
            (
                "politics",
                anchor + 1,
                f"[DLC][扩展][{clean_name}]{subject}-政治与社会",
                [f"{subject}政体", f"{subject}政治", f"{subject}派系"],
                [subject, clean_name],
                (
                    "---\n政治与社会:\n"
                    "  权力结构:\n"
                    "    核心政体: 待补充君主/议会/联盟分工\n"
                    "    地方治理: 待补充行省、领主或自治城邦规则\n"
                    "  主要派系:\n"
                    "    派系甲: 待补充保守或传统阵营诉求\n"
                    "    派系乙: 待补充务实或革新阵营诉求\n"
                    "  社会阶层与法度: 待补充公民权、兵役与对外交涉礼法\n"
                ),
            ),
            (
                "geography",
                anchor + 2,
                f"[DLC][扩展][{clean_name}]{subject}-地理概览",
                [f"{subject}地理", f"{subject}疆域", f"{subject}地貌"],
                [subject, clean_name],
                (
                    "---\n地理概览:\n"
                    "  区位与邻邦: 待补充在阿斯塔利亚大陆的相对方位与接壤势力\n"
                    "  气候与生态: 待补充四季气候、魔力脉络与自然屏障\n"
                    "  主要地块划分: 待列出 3~6 个核心地块及交通门户\n"
                ),
            ),
            (
                "territory_block",
                anchor + 3,
                f"[DLC][扩展][{clean_name}]{subject}-地块-核心腹地",
                [f"{subject}核心腹地", f"{subject}腹地"],
                [subject, clean_name],
                (
                    f"---\n地块-{subject}核心腹地:\n"
                    "  地貌特征: 待补充地形、水系与标志性自然奇观\n"
                    "  经济与物产: 待补充特产材料、商贸通道与手工业\n"
                    "  主要据点与风险: 待补充关隘、驿站与野外生态隐患\n"
                ),
            ),
            (
                "city_settlement",
                anchor + 4,
                f"[DLC][扩展][{clean_name}]{subject}-主城与聚落",
                [f"{subject}主城", f"{subject}首府"],
                [subject, clean_name],
                (
                    f"---\n城市-{subject}主城:\n"
                    "  城市定位: 待补充政治、贸易或学术核心职能\n"
                    "  分区结构:\n"
                    "    内环/核心区: 待补充官署、圣殿或标志性地标\n"
                    "    外环/市井区: 待补充商街、旅店、工坊与港口\n"
                    "  周边聚落: 待补充卫星镇、关隘或特色村落\n"
                ),
            ),
            (
                "organization",
                anchor + 5,
                f"[DLC][扩展][{clean_name}]组织-{subject}特色组织",
                [f"{subject}特色组织", f"{subject}行会"],
                [subject, clean_name],
                (
                    f"---\n组织-{subject}特色组织:\n"
                    "  概览:\n"
                    "    定位: 待补充执法、商贸、学术或隐秘结社定位\n"
                    "    宗旨与行事风格: 待补充对外态度与利益边界\n"
                    "  核心职能: 待补充可承接委托、服务或情报合作\n"
                ),
            ),
            (
                "festivals",
                anchor + 6,
                f"[DLC][扩展][{clean_name}]{subject}-节日与习俗",
                [f"{subject}节日", f"{subject}习俗", f"{subject}庆典"],
                [subject, clean_name],
                (
                    f"---\n{subject}节日与习俗:\n"
                    "  特色庆典:\n"
                    "    传统大祭: 待补充时令月份、仪式意涵与民俗活动\n"
                    "    商旅节会: 待补充市集、演艺或竞技风俗\n"
                    "  日常礼俗与禁忌: 待补充待客之道、饮食与称谓习惯\n"
                ),
            ),
        ]

        for role_key, ord_val, cmt, keys, sec_keys, body in region_specs:
            _add(
                role_key,
                _build_worldbook_entry(
                    uid=_deterministic_uid(f"{clean_name}:{role_key}:{cmt}", used_uids),
                    comment=cmt,
                    content=body,
                    order=ord_val,
                    position=0,
                    depth=4,
                    constant=False,
                    selective=True,
                    key=keys,
                    keysecondary=sec_keys,
                ),
            )

        if include_companion_hooks:
            _add(
                "companion_character_hook",
                _build_worldbook_entry(
                    uid=_deterministic_uid(f"{clean_name}:char_hook:{subject}", used_uids),
                    comment=f"[DLC][角色][{subject}向导][<{clean_name}]{subject}向导-配套角色挂点",
                    content=(
                        f"---\n角色挂点-{subject}向导:\n"
                        f"  依赖扩展: {clean_name}\n"
                        "  生命层级: 第一层级/普通（Lv.3，具体面板请遵循官方 uid=42 角色生成与 canDLC 品质限定）\n"
                        "  出场地点: 待填写主城酒馆、商港或边境驿站\n"
                        "  人物钩子: 待补充身份、短期动机与可触发的地域引导\n"
                    ),
                    order=601,
                    position=1,
                    depth=4,
                    constant=False,
                    selective=True,
                    key=[f"{subject}向导"],
                    keysecondary=[subject],
                ),
            )
            _add(
                "companion_event_hook",
                _build_worldbook_entry(
                    uid=_deterministic_uid(f"{clean_name}:event_hook:{subject}", used_uids),
                    comment=f"[DLC][事件][{subject}见闻][<{clean_name}]{subject}见闻-配套事件入口",
                    content=(
                        f"---\n事件入口-{subject}见闻:\n"
                        f"  依赖扩展: {clean_name}\n"
                        "  触发条件: 当主角首次抵达本扩展核心聚落或在当地打听近期局势时可自然切入。\n"
                        "  开放演化边界: 遵循自由事件原则，保留玩家拒绝、旁观或改道介入的全部空间。\n"
                    ),
                    order=114514,
                    position=4,
                    depth=1,
                    constant=False,
                    selective=True,
                    key=[f"{subject}见闻", f"{subject}异动"],
                    keysecondary=[subject],
                ),
            )

    elif expansion_type == "gameplay_system":
        anchor = 1020 if base_order is None else int(base_order)
        if include_enable_replace:
            ctrl = generate_enable_replace_entry(
                clean_name,
                disable_targets=disables,
                replace_targets=replaces,
                order=10,
                position=0,
                depth=4,
                content_notes=f"玩法子系统扩展《{clean_name}》控制开关（默认兼容官方世界书与 canDLC 战斗协议）。",
            )
            _add("enable_replace", ctrl)

        system_specs = [
            (
                "system_overview",
                anchor,
                f"[DLC][扩展][{clean_name}]系统总览与准入条件",
                [clean_name, f"{clean_name}系统", f"{clean_name}准入"],
                [],
                (
                    f"<{clean_name}·系统总览与准入条件>\n"
                    f"1. 系统定位：{summary_text}\n"
                    "2. 协议兼容边界：本玩法作为独立外挂子系统运行，默认遵循官方世界书与 `canDLC` 现行战斗/品质/数值协议，不擅自覆写常规战斗计算与面板规则。\n"
                    "3. 准入条件与退出机制：待补充触发地点、身份前提、资源门槛以及休沐/主线期间的静默规则。\n"
                    f"</{clean_name}·系统总览与准入条件>\n"
                ),
            ),
            (
                "core_rules",
                anchor + 1,
                f"[DLC][扩展][{clean_name}]核心规则与结算流程",
                [f"{clean_name}规则", f"{clean_name}结算"],
                [clean_name],
                (
                    f"<{clean_name}·核心规则与结算流程>\n"
                    "1. 核心循环：接取/准备 -> 行动推进 -> 周期/节点结算。\n"
                    "2. 检定与收益边界：所有检定、金钱与奖励品质均按官方生命层级与 `canDLC` 品质上限（普通~神话）锚定，禁止突破品质红线。\n"
                    "3. 结算节奏：仅在玩家主动触发或跨越约定周期时执行一次轻量结算，避免高频刷屏。\n"
                    f"</{clean_name}·核心规则与结算流程>\n"
                ),
            ),
            (
                "facilities_progression",
                anchor + 2,
                f"[DLC][扩展][{clean_name}]专属设施与进度体系",
                [f"{clean_name}设施", f"{clean_name}进度", f"{clean_name}晋升"],
                [clean_name],
                (
                    f"<{clean_name}·专属设施与进度体系>\n"
                    "1. 阶梯与称号：待定义 3~5 档成长阶梯、晋升考核与配套权限。\n"
                    "2. 专属设施与服务：待列出设施名称、升级耗时、维护边界与可兑换服务。\n"
                    f"3. 账目隔离：本系统专属积分/设施等级独立记于 `stat_data.事件.{ns_key}`，不与主角现金或装备槽位混淆。\n"
                    f"</{clean_name}·专属设施与进度体系>\n"
                ),
            ),
        ]

        for role_key, ord_val, cmt, keys, sec_keys, body in system_specs:
            _add(
                role_key,
                _build_worldbook_entry(
                    uid=_deterministic_uid(f"{clean_name}:{role_key}:{cmt}", used_uids),
                    comment=cmt,
                    content=body,
                    order=ord_val,
                    position=4,
                    depth=3,
                    constant=False,
                    selective=True,
                    key=keys,
                    keysecondary=sec_keys,
                ),
            )

        if include_mvu:
            _add(
                "mvu_update",
                _build_worldbook_entry(
                    uid=_deterministic_uid(f"{clean_name}:mvu_update:{ns_key}", used_uids),
                    comment=f"[DLC][扩展][{clean_name}][mvu_update]变量更新规则",
                    content=_build_mvu_update_entry_content(clean_name, ns_key),
                    order=99998,
                    position=4,
                    depth=1,
                    constant=True,
                    selective=False,
                    key=[],
                    keysecondary=[],
                ),
            )

        _add(
            "entry_trigger",
            _build_worldbook_entry(
                uid=_deterministic_uid(f"{clean_name}:entry_trigger", used_uids),
                comment=f"[DLC][扩展][{clean_name}]入口触发器",
                content=_build_entry_trigger_content(clean_name, ns_key),
                order=114514,
                position=4,
                depth=1,
                constant=False,
                selective=True,
                key=[clean_name, f"开启{clean_name}"],
                keysecondary=[],
            ),
        )

    elif expansion_type in ("combat", "faction", "wonder", "race_pack", "blank"):
        # 这些模板只提供目录，正文留给作者。分组不会写入酒馆的互斥触发组。
        outlines = {
            "combat": [("system_overview", "战斗概览"), ("core_rules", "行动与站位"),
                       ("core_rules", "效果与状态"), ("entry_trigger", "遭遇触发条件")],
            "faction": [("overview", "势力概览"), ("politics", "政治与社会"), ("organization", "组织与成员")],
            "wonder": [("overview", "奇观概览"), ("geography", "位置与地貌"), ("entry_trigger", "探索事件")],
            "race_pack": [("overview", "种族概览"), ("race", "寿命与特质"), ("geography", "聚居地")],
            "blank": [],
        }
        if expansion_type != "blank" and include_enable_replace:
            _add("enable_replace", generate_enable_replace_entry(
                clean_name, disable_targets=disables, replace_targets=replaces,
            ))
        for index, (role, title) in enumerate(outlines[expansion_type]):
            _add(role, _build_worldbook_entry(
                uid=_deterministic_uid(f"{clean_name}:{role}"),
                comment=f"[DLC][扩展][{clean_name}]{subject}·{title}",
                content=str(summary or "") if role == "overview" else "",
                order=(base_order if base_order is not None else 316) + index,
                key=[subject],
            ))
    else:  # era_legacy
        era_label = _clean_tag_token(era_name or clean_name)
        anchor = 320 if base_order is None else int(base_order)
        if include_enable_replace:
            ctrl = generate_enable_replace_entry(
                clean_name,
                disable_targets=disables,
                replace_targets=replaces,
                order=1,
                position=0,
                depth=4,
                content_notes=f"后世时代编年扩展《{clean_name}》控制开关（覆盖原版势力概览以承接多世代世界线变迁）。",
            )
            _add("enable_replace", ctrl)

        era_specs = [
            (
                "era_chronicle",
                2,
                0,
                4,
                True,
                False,
                f"[DLC][扩展][{clean_name}]新纪元年号与历史总纲",
                [],
                [],
                (
                    f"---\n新纪元总纲-{era_label}:\n"
                    f"  纪元年号: {era_label}元年（承接前代存档终局后的阿斯塔利亚时间线）\n"
                    f"  时代基调: {summary_text}\n"
                    "  重大转折事件: 待梳理前代主控行动引发的格局巨变、制度革新与未竟余波\n"
                    "  世界规则延续: 仍遵循官方世界书生命层级标尺与现行 `canDLC` 战斗协议\n"
                ),
            ),
            (
                "faction_override",
                32,
                0,
                4,
                True,
                False,
                f"[DLC][扩展][{clean_name}][>势力概览]势力变迁概览",
                [],
                [],
                (
                    f"---\n# {era_label}·阿斯塔利亚势力变迁概览（覆盖官方 uid=137 势力概览）\n"
                    "超级霸权与新兴政体:\n"
                    "  - 待填写原有大国兴衰、合并、分裂或新秩序同盟\n"
                    "区域强权与独立邦国:\n"
                    "  - 待填写各区域政权更迭、外交阵营与商路变动\n"
                    "隐世势力与暗流:\n"
                    "  - 待填写旧时代遗患、教派变迁与新世代矛盾\n"
                ),
            ),
            (
                "affected_regions",
                anchor,
                0,
                4,
                False,
                True,
                f"[DLC][扩展][{clean_name}]受影响地域现状",
                [era_label, f"{era_label}现状", "后世变迁"],
                [],
                (
                    f"---\n{era_label}·受影响地域现状:\n"
                    "  核心变动地区:\n"
                    "    地区一: 待填写领地归属、人口繁盛度、新建奇观或战后重建现状\n"
                    "    地区二: 待填写前代重大战役遗迹、边界变迁与新生态\n"
                ),
            ),
            (
                "legacy_heroes_rumors",
                602,
                1,
                4,
                False,
                True,
                f"[DLC][扩展][{clean_name}]前代英雄与后世风闻",
                ["前代英雄", "在世传奇", "后世风闻", era_label],
                [],
                (
                    f"---\n{era_label}·前代英雄与后世风闻:\n"
                    "  在世传奇与旧友去向:\n"
                    "    - 待填写前代主控与同行者在后世的公开传闻、隐居去向或留存组织\n"
                    "  英灵与传说投影挂点:\n"
                    "    - 对接官方种族条目 `uid=124`（英灵），预留前代伟业在后世化为历史传说的引用接口\n"
                    "  民间歌谣与误读: 待记录随时间推移而走样的趣闻与两面评价\n"
                ),
            ),
        ]

        for role_key, ord_val, pos_val, dep_val, is_const, is_sel, cmt, keys, sec_keys, body in era_specs:
            _add(
                role_key,
                _build_worldbook_entry(
                    uid=_deterministic_uid(f"{clean_name}:{role_key}:{cmt}", used_uids),
                    comment=cmt,
                    content=body,
                    order=ord_val,
                    position=pos_val,
                    depth=dep_val,
                    constant=is_const,
                    selective=is_sel,
                    key=keys,
                    keysecondary=sec_keys,
                ),
            )

    entries.sort(key=lambda item: (int(item.get("order", 0)), int(item.get("uid", 0))))
    for idx, entry in enumerate(entries):
        entry["displayIndex"] = idx
    order_plan.sort(key=lambda item: (int(item["order"]), int(item["uid"])))

    ejs_validation = verify_expansion_entries_ejs(entries)
    if not ejs_validation["ok"]:
        raise ExpansionCompileError(
            "扩展骨架生成触发静态 EJS 语法错误：" + "; ".join(e["detail"] for e in ejs_validation["errors"])
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "expansion_name": clean_name,
        "expansion_type": expansion_type,
        "region_name": subject if expansion_type == "region_worldview" else None,
        "era_name": _clean_tag_token(era_name or clean_name) if expansion_type == "era_legacy" else None,
        "namespace": f"事件.{ns_key}" if expansion_type == "gameplay_system" else None,
        "directives": {
            "disable_targets": disables,
            "replace_targets": replaces,
        },
        "order_plan": order_plan,
        "entries": entries,
        "ejs_validation": ejs_validation,
    }
