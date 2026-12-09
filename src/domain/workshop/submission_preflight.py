"""检查投稿内容、隐私路径、触发条件与协议风险。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from src.core.scanner import EVENT_RISK_PATTERNS

from .race_overview import validate_race_overview_line
from .submission_context import _collect_private_names, _prepare_context
from .submission_entries import (
    KIND_LABELS,
    _EJS_BLOCK_RE,
    _normalize_str_list,
    _public_entry,
    _string_values,
)


# 社区投稿防坑：绝对会造成全盘误触的极宽泛词/单字/虚词
_ULTRA_BROAD_KEYWORDS = frozenset({
    "的", "了", "是", "在", "有", "和", "与", "或", "不", "一", "人", "我", "你", "他", "她", "它",
    "这", "那", "说", "道", "上", "下", "中", "大", "小", "来", "去", "到", "就", "都", "也", "很",
    "the", "and", "for", "with", "that", "this", "from", "you", "she", "his", "her", "a", "an", "in", "on",
})

# 容易误触的泛化通用词（预警级别，提醒搭配限定词或改用更精准触发词）
_GENERIC_BROAD_KEYWORDS = frozenset({
    "魔法", "世界", "战斗", "故事", "大陆", "人类", "怪物", "冒险", "任务", "酒馆",
    "武器", "装备", "技能", "角色", "伙伴", "敌人", "国家", "城市", "村庄", "森林",
    "帝国", "王国", "公会", "学院", "神明", "女神", "贵族", "骑士", "法师", "战士",
    "少女", "少年", "女孩", "男孩", "女人", "男人", "孩子", "老人", "声音", "眼神",
})

# 《命定创作宪法》第 5 条：纯正西幻魔法语境反古风/仙侠词汇检测表
_NON_WESTERN_FANTASY_TERMS = (
    # 古风称谓与礼仪用语
    "在下", "失礼了", "令妹", "令兄", "令尊", "令堂", "本座", "老夫", "贫道", "贫僧",
    "道友", "师尊", "师兄", "师姐", "师弟", "师妹", "师父", "掌门", "宗主", "长老阁",
    "奴家", "妾身", "小女子", "小生", "足下", "阁下请留步", "承让", "得罪了", "抱拳", "拱手",
    # 仙侠/修真/武侠体系词汇
    "剑意", "刀意", "枪意", "真气", "灵气", "灵力", "金丹", "元婴", "筑基", "炼气期",
    "渡劫", "化神", "合体期", "大乘期", "飞升", "修仙", "修真", "仙尊", "仙界", "宗门",
    "内力", "内功", "心法", "功法", "丹田", "经脉", "心魔劫", "天劫", "雷劫", "灵根",
    "法宝", "本命飞剑", "御剑飞行", "储物戒", "乾坤袋", "道心", "道果", "因果业力",
)
_NON_WESTERN_RE = re.compile("|".join(re.escape(term) for term in _NON_WESTERN_FANTASY_TERMS))

# 本机路径与私有环境泄露检测
_LOCAL_PATH_PATTERNS = (
    re.compile(r"(?<![a-zA-Z0-9_])[A-Za-z]:\\(?:Users|Windows|Program Files|AppData|Desktop|Documents)[^\s\"'<>]*", re.I),
    re.compile(r"file:///[^\s\"'<>]+", re.I),
    re.compile(r"com\.tauritavern\.client", re.I),
    re.compile(r"(?:/Users/|/home/)[^\s\"'<>]+"),
    re.compile(r"https?://(?:127\.0\.0\.1|localhost)(?::\d+)?[^\s\"'<>]*", re.I),
)
_PUBLICATION_LOCAL_PATH_PATTERNS = (*_LOCAL_PATH_PATTERNS,
    re.compile(r"(?<![a-zA-Z0-9_/])[A-Za-z]:[\\/][^\s\"'<>]+"),
    re.compile(r"\\\\[^\s\"'<>\\]+\\[^\s\"'<>]+"),
)


# 失效/占位图床链接检测
_BROKEN_IMAGE_PATTERNS = (
    ("示例占位 URL", re.compile(r"https?://(?:www\.)?(?:example\.com|example\.org|placeholder\.com|via\.placeholder\.com|your[-_]?image[^\s\"']*)", re.I)),
    ("未填写图片占位词", re.compile(r"(?:avatarUrl|coverUrl|url|src)\s*[:：=]\s*['\"]?\s*(?:TODO|TBD|待补充|待填|图床链接|图片链接|https?://待|xxx+)\b", re.I)),
    ("临时 Blob 地址", re.compile(r"\bblob:https?://[^\s\"'<>]+", re.I)),
    ("易过期 Discord 附件链接", re.compile(r"https?://cdn\.discordapp\.com/attachments/[^\s\"'<>]+", re.I)),
    ("内嵌超长 Base64 图片", re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]{200,}")),
)

# 危险的开局强推/无保护开局楼层判定模式
_STARTUP_FLOOR_RE = re.compile(
    r"(?:getLastMessageId\s*\(\s*\)|lastMessageId|messageId|\bi\b)\s*(?:<=?\s*[0-3]|===\s*0|==\s*0)"
)
_STARTUP_DATA_FILL_RE = re.compile(r"开局填数据|初始建档|初始化世界前")
_PROTAGONIST_OVERWRITE_PATHS = (
    "stat_data.主角",
    "stat_data.关系列表",
    "stat_data.世界",
    "stat_data.事件",
)


_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)


def _make_issue(
    code: str,
    category: str,
    title: str,
    detail: str,
    *,
    entry: str = "",
    suggestion: str = "",
) -> dict[str, str]:
    return {
        "code": code,
        "category": category,
        "title": title,
        "detail": detail,
        "entry": entry,
        "suggestion": suggestion,
    }


def _render_preflight_markdown(preflight: dict[str, Any], kind: str, title: str) -> str:
    status_label = {
        "pass": "通过（可直接投稿）",
        "warning": "存在预警项（建议核实后再投稿）",
        "blocked": "已阻断（请先修复红线项）",
    }.get(preflight["status"], preflight["status"])

    lines = [
        f"# 创意工坊投稿防坑自查清单 — {KIND_LABELS.get(kind, kind)}：{title or '未命名'}",
        "",
        f"- **体检结论**：{status_label}",
        (
            f"- **统计**：阻断项 `{preflight['summary']['blocker_count']}` / "
            f"预警项 `{preflight['summary']['warning_count']}` / "
            f"提示项 `{preflight['summary']['tip_count']}`"
        ),
        "",
    ]

    for heading, key in (
        ("## 一、必须修复的阻断项（Blockers）", "blockers"),
        ("## 二、建议核实的预警项（Warnings）", "warnings"),
        ("## 三、社区投稿防坑提示（Tips）", "tips"),
    ):
        lines.append(heading)
        items = preflight.get(key) or []
        if not items:
            lines.append("- 无")
        else:
            for item in items:
                loc = f"（条目：`{item['entry']}`）" if item.get("entry") else ""
                lines.append(f"- **[{item['code']}] {item['title']}**{loc}")
                lines.append(f"  - 说明：{item['detail']}")
                if item.get("suggestion"):
                    lines.append(f"  - 建议：{item['suggestion']}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def preflight_workshop_submission(
    kind: str,
    payload: dict[str, Any],
    *,
    official_worldbook_path: str | Path | None = None,
    baseline: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    publication: bool = False,
    _prepared: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """执行投稿防坑前置体检，产出 `blockers` / `warnings` / `tips` 与自查清单 Markdown。"""
    ctx = _prepared or _prepare_context(
        kind,
        payload,
        official_worldbook_path=official_worldbook_path,
        baseline=baseline,
        config=config,
    )
    entries = ctx["entries"]
    parsed_map = ctx["parsed_map"]
    title = ctx["title"]
    origin = ctx["origin"]
    taxonomy = ctx["taxonomy"]

    blockers: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    tips: list[dict[str, str]] = []

    # 社区常驻防坑铁律 #1：勿在开局填数据时部署
    tips.append(_make_issue(
        "SUB-TIP-NO-STARTUP-DEPLOY",
        "startup_pollution",
        "社区铁律：勿在开局填数据时部署",
        "请勿在酒馆「开局填数据 / 初始建档」阶段启用或测试带初始化脚本、事件入口或扩展替换的投稿条目；应待开局初始化完成后再勾选挂载。",
        suggestion="在投稿贴的兼容性说明中显式提醒订阅玩家避开开局填数据阶段。",
    ))

    # 1. 元数据完整度检查（防坑 #3）
    if not title:
        blockers.append(_make_issue(
            "SUB-META-NAME-MISSING",
            "metadata_and_tone",
            "缺少投稿名称/标题",
            "未能从参数或条目注释中识别有效的投稿名称。",
            suggestion="请填写 `name` 或 `title` 字段。",
        ))
    if not origin["complete"] and origin["origin_type"] == "derivative":
        warnings.append(_make_issue("SUB-META-ORIGIN-MISSING", "metadata_and_tone", "可补充改编出处",
                                    "已标注为改编作品，可在简介中补充原作名称或来源。"))
    if not publication and not ctx["author"]:
        warnings.append(_make_issue(
            "SUB-META-AUTHOR-MISSING",
            "metadata_and_tone",
            "未填写作者署名",
            "投稿贴缺少作者署名，不便社区归属与后续更新维护。",
            suggestion="请补充 `author` 字段（或在角色 `profile.metadata.author` 中标注）。",
        ))
    if not publication and not ctx["summary"]:
        warnings.append(_make_issue(
            "SUB-META-SUMMARY-MISSING",
            "metadata_and_tone",
            "缺少投稿简介",
            f"未提供{KIND_LABELS[kind]}的简要介绍，读者与编者难以快速判断是否启用。",
            suggestion="建议用 1–3 句话写清定位、亮点与活跃地域。",
        ))
    if kind == "expansion" and not ctx["expansion_info"]["version"]:
        warnings.append(_make_issue(
            "SUB-META-VERSION-MISSING",
            "metadata_and_tone",
            "扩展投稿未标注版本号",
            "大型或改版扩展缺少版本号，后续迭代更新难以区分新旧版本。",
            suggestion="建议补充 `version`（例如 `1.0.0`）。",
        ))
    if publication:
        from urllib.parse import urlsplit
        url = str(payload.get("discord_url") or "").strip()
        if url:
            try:
                parts = urlsplit(url)
                valid = parts.scheme in {"https", "http"} and bool(parts.hostname) and not any(c.isspace() for c in url)
            except ValueError:
                valid = False
            if not valid:
                warnings.append(_make_issue("SUB-DISCORD-URL", "metadata_and_tone", "讨论帖链接格式有误",
                                            "请填写以 https:// 或 http:// 开头的完整讨论帖地址，也可留空。"))
        description = {key: value for key, value in payload.items() if key not in ("entry", "entries", "content", "body")}
        if any(pat.search(text) for text in _string_values(description) for pat in _PUBLICATION_LOCAL_PATH_PATTERNS):
            blockers.append(_make_issue(
                "SUB-LEAK-LOCAL-DESCRIPTION", "workshop_and_leakage",
                "投稿说明包含本机路径或本地地址", "读者无法使用本机文件路径或本地地址。",
                suggestion="请从投稿说明中移除本机路径或改用可公开访问的地址。",
            ))

    # 1.5 02 分类与标签检查（3 分类禁「系统核心」+ 7 组官方预设白名单 + 封面标签上限 5 个）
    if not taxonomy["category_valid"]:
        blockers.append(_make_issue(
            "SUB-CAT-INVALID",
            "taxonomy",
            "作品分类不在允许范围内",
            taxonomy["category_error"] or "请在「扩展 / 角色 / 事件」中选择分类。",
            suggestion="命定织谱仅支持「扩展 / 角色 / 事件」三类投稿（不提供「系统核心」）。",
        ))
    if taxonomy["invalid_preset_tags"] or taxonomy["invalid_preset_groups"]:
        bad_reasons = [row["reason"] for row in taxonomy["invalid_preset_tags"][:4]]
        if not bad_reasons and taxonomy["invalid_preset_groups"]:
            bad_reasons = [f"不存在的标签组：{'、'.join(taxonomy['invalid_preset_groups'][:4])}"]
        blockers.append(_make_issue(
            "SUB-TAG-PRESET-INVALID",
            "taxonomy",
            "预设标签包含不在官方 7 组词表中的词条",
            "；".join(bad_reasons),
            suggestion="请只点选官方 7 组预设标签，其余补充词移到「自定义补充标签」。",
        ))
    if taxonomy["cover_tags_over_limit"]:
        blockers.append(_make_issue(
            "SUB-COVER-TAGS-LIMIT",
            "taxonomy",
            f"封面展示标签超过 {taxonomy['cover_tags_limit']} 个上限",
            f"当前填写了 {len(taxonomy['cover_tags'])} 个封面标签（{'、'.join(taxonomy['cover_tags'][:7])}），创意工坊最多仅支持 {taxonomy['cover_tags_limit']} 个。",
            suggestion=f"请精简到不超过 {taxonomy['cover_tags_limit']} 个最具代表性的封面展示标签。",
        ))
    if publication and not taxonomy["preset_tags_flat"] and not taxonomy["custom_tags"]:
        warnings.append(_make_issue(
            "SUB-TAG-EMPTY",
            "taxonomy",
            "尚未选择 02 分类与标签",
            "目前未勾选官方 7 组预设标签，也未填写自定义补充标签，投稿到创意工坊后不利于玩家按标签筛选。",
            suggestion="建议让助手或在「02 分类与标签」中按 7 组勾选标签，并挑选最多 5 个封面展示标签。",
        ))

    # 2. 种族投稿专项检查（对齐 uid=89）
    if kind == "race":
        ro = ctx["race_overview"]
        if publication and ("overview_line" in payload or "overviewLine" in payload):
            supplied_line = payload.get("overview_line", payload.get("overviewLine"))
            valid, issues = validate_race_overview_line(supplied_line, ctx["race_spec"], preserve_spacing=True)
            ro.update(format_valid=valid, format_issues=issues)
            if valid:
                ro.update(line=supplied_line, setvar_snippet=f"{{{{setvar::{ro['race_name']}::\n{supplied_line}}}}}")
        if not ro or not ro["format_valid"]:
            reasons = "；".join((ro or {}).get("format_issues") or ["缺少概览文本"])
            blockers.append(_make_issue(
                "SUB-RACE-OVERVIEW-MISSING",
                "metadata_and_tone",
                "缺少或未对齐《种族概览》(uid=89) 的概览文本",
                reasons,
                suggestion="请提供 `lifespan` + `traits` + `habitat/society/weakness`，或提供符合 `  - 种族名: 寿命... | 特质: ... | 居所: ...` 格式的 `overview_line`。",
            ))
        existing_races = set((ctx["race_spec"] or {}).get("existing_races") or [])
        if title and title in existing_races and not payload.get("override_existing_race"):
            warnings.append(_make_issue(
                "SUB-RACE-DUPLICATE",
                "metadata_and_tone",
                f"种族名「{title}」已存在于官方《种族概览》(uid=89)",
                "官方世界书已有同名种族。若本投稿意在重制/扩写，请改走扩展替换流程或在投稿贴说明差异。",
                suggestion="避免与官方同名种族冲突，或明确标注为亚种/变体/改版替换。",
            ))

    # 3. 逐条目深度静态扫描（防坑 #1 / #2 / #3）
    private_names = _collect_private_names(title, entries, payload, config=ctx["config"])
    startup_risks_found: list[dict[str, Any]] = []
    leakage_found: list[dict[str, Any]] = []
    non_western_hits: list[dict[str, Any]] = []
    ejs_summary: list[dict[str, Any]] = []

    for item in entries:
        ename = item["display_name"]
        raw_content = item["raw_content"]
        clean_content = item["clean_content"]
        strip_info = item["strip_info"]
        parsed = parsed_map.get(item["index"], {})
        is_override_switch = item["brackets"]["is_override_switch"]
        is_constant = item["placement"]["constant"]

        # 3.1 工坊元数据残留与剥离提示（防坑 #2）
        if strip_info["residual_after_strip"] or strip_info["malformed"]:
            detail = strip_info["malformed_reason"] or "检测到未闭合或损坏的 `poem-workshop-meta` 片段，自动剥离后仍有残留。"
            blockers.append(_make_issue(
                "SUB-WS-META-RESIDUAL",
                "workshop_and_leakage",
                "正文存在残损的工坊元数据头",
                detail,
                entry=ename,
                suggestion="请核对原件并彻底删除 `poem-workshop-meta:v1-start ... v1-end` 注释块。",
            ))
            leakage_found.append({"entry": ename, "kind": "workshop_meta_residual"})
        elif strip_info["had_workshop_meta"]:
            proj_names = [] if publication else _normalize_str_list([
                m.get("cw_project_name_display") or m.get("cw_project_id")
                for m in strip_info["stripped_markers"]
            ])
            proj_desc = f"（来源项目：{'、'.join(proj_names)}）" if proj_names else ""
            detail = ("原稿带有工坊项目标记，打包时会清除这些标记。"
                      if publication else f"检测到原稿带有 `poem-workshop-meta` 或 `cw_*` 外层标识{proj_desc}。导出 `.txt` 本体已自动剥离干净；若手工复制原件请务必同步清理。")
            warnings.append(_make_issue(
                "SUB-WS-META-STRIPPED",
                "workshop_and_leakage",
                "原始稿件含私有工坊元数据头（导出包已自动剥离）",
                detail,
                entry=ename,
                suggestion="直接使用本工具导出的干净 `.txt` / `.json` 文件投稿，切勿上传含私有工坊 ID 的原稿。",
            ))
            leakage_found.append({"entry": ename, "kind": "workshop_meta_stripped", "projects": proj_names})

        # 3.2 正文非空校验
        if not clean_content.strip():
            blockers.append(_make_issue(
                "SUB-BODY-EMPTY",
                "metadata_and_tone",
                "条目正文为空",
                "剥离工坊元数据后条目没有任何有效内容。",
                entry=ename,
                suggestion="请补充完整条目正文后再导出投稿。",
            ))

        # 3.3 EJS 静态语法、宏危险、旧档覆写与开局污染检测（防坑 #1）
        ejs_summary.append({
            "entry": ename,
            "has_ejs": bool(parsed.get("has_ejs")),
            "syntax_ok": bool(parsed.get("syntax_ok", True)),
            "syntax_error": parsed.get("syntax_error"),
            "macro_hazards": len(parsed.get("macro_hazards") or []),
            "init_risks": len(parsed.get("init_risks") or []),
        })

        if not parsed.get("syntax_ok", True):
            blockers.append(_make_issue(
                "SUB-EJS-SYNTAX",
                "startup_pollution",
                "EJS 脚本语法错误",
                f"Node Acorn 静态解析失败：{parsed.get('syntax_error')}",
                entry=ename,
                suggestion="修复模板定界符或 JS 语法错误后再投稿（切勿直接发布无法解析的脚本）。",
            ))

        for hz in parsed.get("macro_hazards") or []:
            blockers.append(_make_issue(
                "SUB-EJS-MACRO",
                "startup_pollution",
                f"EJS 脚本块内检测到裸酒馆宏 `{hz.get('token', '')}`",
                str(hz.get("reason") or "脚本块内包含裸酒馆宏会在 EJS 执行前破坏语法。"),
                entry=ename,
                suggestion="脚本内改用字符串拼接（如 `'{' + '{'`）或移到 `<% ... %>` 之外的纯文本区。",
            ))

        for risk in parsed.get("init_risks") or []:
            rkind = risk.get("kind")
            code = "SUB-INIT-SKILLCOUNT" if rkind == "skillcount_overwrite" else "SUB-INIT-EMPTY-BAG"
            blockers.append(_make_issue(
                code,
                "startup_pollution",
                "检测到破坏旧档的整包覆写初始化逻辑",
                str(risk.get("reason") or "存在不安全的旧档覆写逻辑。"),
                entry=ename,
                suggestion="改用 `stat_data.事件._角色初始化.<key>` 幂等标记配合 `setMessageVar(..., { scope: 'message', index: message_id, noCache: true })` 与 `mergeMissing` 仅补缺不覆盖，绝不写空对象 `{}` 覆写背包。",
            ))
            startup_risks_found.append({"entry": ename, "kind": rkind, "paths": risk.get("paths")})

        # 检测强制 setvar / setMessageVar 覆盖主角核心变量或整棵系统状态树
        has_idempotent_guard = bool(
            re.search(
                r"mergeMissing|_角色初始化|系统初始化记录|alreadyInitialized|initKey|initToken|首次校准|Object\.assign\s*\(\s*\{\}",
                clean_content,
            )
        )
        unsafe_rel_overwrites: list[str] = []
        for call in parsed.get("var_calls") or []:
            if call.get("fn") not in {"setvar", "setMessageVar"}:
                continue
            path_expr = str(call.get("path_expr") or "").strip()
            if not path_expr:
                continue
            normalized_path = path_expr.strip("`'\"")
            if (
                "stat_data.主角" in normalized_path
                or normalized_path in _PROTAGONIST_OVERWRITE_PATHS
            ):
                blockers.append(_make_issue(
                    "SUB-INIT-OVERWRITE-PROTAGONIST",
                    "startup_pollution",
                    f"检测到 `{call.get('fn')}` 直接覆写核心系统变量 `{normalized_path}`",
                    "投稿条目强制覆盖主角核心面板或全局状态树，在开局填数据或中途挂载时会直接破坏玩家存档。",
                    entry=ename,
                    suggestion="禁止投稿条目覆写 `stat_data.主角` 或整棵全局状态；如需事件状态请写入 `stat_data.事件.信号` 或条目专属幂等命名空间。",
                ))
                startup_risks_found.append({"entry": ename, "kind": "protagonist_setvar_overwrite", "path": normalized_path})
            elif (
                not has_idempotent_guard
                and not (parsed.get("init_risks") or [])
                and any(seg in normalized_path for seg in (".技能", ".装备", ".背包", ".资产"))
            ):
                unsafe_rel_overwrites.append(normalized_path)
        if unsafe_rel_overwrites:
            warnings.append(_make_issue(
                "SUB-INIT-UNSAFE-OVERWRITE",
                "startup_pollution",
                "检测到缺少幂等合并保护的 `setvar` 整块写入",
                f"直接向 `{', '.join(unsafe_rel_overwrites[:4])}` 写入且未检测到 `mergeMissing` / `_角色初始化` 幂等保护，反复触发或中途更新可能覆盖已有成长数据。",
                entry=ename,
                suggestion="改用 `stat_data.事件._角色初始化.<key>` 一次性标记配合 `setMessageVar(..., { scope: 'message', index: message_id, noCache: true })` 与 `mergeMissing` 仅补缺不覆盖。",
            ))
            startup_risks_found.append({"entry": ename, "kind": "unguarded_setvar_overwrite", "paths": unsafe_rel_overwrites[:4]})

        # 检测非法 JSON Patch op: "add"
        for jp in parsed.get("json_patches") or []:
            if jp.get("invalid_official_op"):
                blockers.append(_make_issue(
                    "SUB-PATCH-INVALID-ADD",
                    "startup_pollution",
                    "JSON Patch 使用了官方不支持的 `op: \"add\"`",
                    f"路径 `{jp.get('path', '')}` 使用了 `add`，官方世界书 `uid=6` 仅支持 `replace / delta / insert / remove / move`。",
                    entry=ename,
                    suggestion="追加数组或新增键一律改为 `\"op\": \"insert\"`。",
                ))

        # 检测开局楼层强推 / 未门控大事件 / 强推铁路化指令
        if _STARTUP_FLOOR_RE.search(clean_content) or _STARTUP_DATA_FILL_RE.search(clean_content):
            warnings.append(_make_issue(
                "SUB-INIT-UNSAFE-STARTUP",
                "startup_pollution",
                "检测到开局早期楼层触发/初始化语句（警惕开局填数据污染）",
                "条目的触发逻辑包含低楼层放行（如 `getLastMessageId() < 3`）或开局初始化相关判断，在开局填数据阶段部署极易误触或写脏变量。",
                entry=ename,
                suggestion="社区铁律：勿在开局填数据时部署；建议移除无条件低楼层强推或增加 `stat_data.世界.地点` / 显式开关门控。",
            ))
            startup_risks_found.append({"entry": ename, "kind": "early_floor_trigger"})

        if kind == "event" and is_constant and not parsed.get("has_ejs") and len(clean_content) > 800:
            warnings.append(_make_issue(
                "SUB-INIT-UNGATED-EVENT",
                "startup_pollution",
                "常驻蓝灯大事件缺少 EJS 延迟门控",
                f"该事件条目为蓝灯常驻且正文达 {len(clean_content)} 字符，但未包含 EJS 条件门控，会在每一回合（含开局阶段）强制注入上下文。",
                entry=ename,
                suggestion="改为绿灯关键词触发，或包裹 `if (gateReady && !isEventDone)` 延迟门控实现未触发时 0 上下文占用。",
            ))
            startup_risks_found.append({"entry": ename, "kind": "ungated_constant_event"})

        if kind in {"event", "expansion"}:
            hit_risks = [flag for flag, pat in EVENT_RISK_PATTERNS.items() if pat.search(clean_content)]
            if hit_risks:
                warnings.append(_make_issue(
                    "SUB-EVENT-RAILROAD",
                    "startup_pollution",
                    "事件文本包含强制胜负或不可干预的铁路化指令",
                    f"命中风险标签：{', '.join(hit_risks)}，可能破坏玩家自由度或与战斗协议冲突。",
                    entry=ename,
                    suggestion="改写为留有玩家应对与分支出口的叙事指令，避免强制必胜/必败/不可逆即死。",
                ))

        # 3.4 本机路径、失效图床与跨档私名残留检测（防坑 #2）
        local_texts = [clean_content]
        if publication:
            local_texts.extend((item["clean_comment"], *item["key"], *item["keysecondary"]))
            local_texts.extend(_string_values(_public_entry(item["clean_entry"])))
        for pat in (_PUBLICATION_LOCAL_PATH_PATTERNS if publication else _LOCAL_PATH_PATTERNS):
            hit = next((match for text in local_texts if (match := pat.search(text))), None)
            if hit:
                blockers.append(_make_issue(
                    "SUB-LEAK-LOCAL-PATH",
                    "workshop_and_leakage",
                    "正文包含硬编码本机路径或本地地址",
                    f"检测到本地路径片段：`{hit.group(0)[:80]}`，其他玩家导入后将完全失效并泄露本机信息。",
                    entry=ename,
                    suggestion="移除本地磁盘路径或 localhost 链接，静态图片请上传至公开稳定图床。",
                ))
                leakage_found.append({"entry": ename, "kind": "local_path", "snippet": hit.group(0)[:80]})
                break

        for img_label, img_pat in _BROKEN_IMAGE_PATTERNS:
            hit = img_pat.search(clean_content)
            if hit:
                warnings.append(_make_issue(
                    "SUB-LEAK-BROKEN-IMAGE",
                    "workshop_and_leakage",
                    f"检测到疑似失效/占位图床链接（{img_label}）",
                    f"命中片段：`{hit.group(0)[:80]}`，投稿后可能导致立绘裂图或体积膨胀。",
                    entry=ename,
                    suggestion="替换为稳定公开图床直链，或移除未填写的图片占位字段。",
                ))
                leakage_found.append({"entry": ename, "kind": "broken_image", "label": img_label})
                break

        if private_names:
            prose_for_leak = _URL_RE.sub("", clean_content)
            leaked_hits = [pname for pname in private_names if pname in prose_for_leak]
            if leaked_hits:
                warnings.append(_make_issue(
                    "SUB-LEAK-PRIVATE-NAME",
                    "workshop_and_leakage",
                    "正文中检测到疑似个人存档私名/受保护本地 OC 名",
                    f"发现未脱敏名称：{'、'.join(leaked_hits[:6])}。若该角色并非公开联动对象，跨档投稿会导致其他玩家世界观割裂。",
                    entry=ename,
                    suggestion="将个人存档主角名替换为 `{{user}}`，或脱敏为通用角色/身份称呼。",
                ))
                leakage_found.append({"entry": ename, "kind": "private_name", "names": leaked_hits[:6]})

        # 3.5 关键词完整度与过宽泛拦截（防坑 #3）
        primary_keys = item["key"]
        secondary_keys = item["keysecondary"]
        if not primary_keys:
            if not is_constant and not is_override_switch:
                blockers.append(_make_issue(
                    "SUB-KEY-EMPTY",
                    "metadata_and_tone",
                    "绿灯条目缺少主要关键词（key）",
                    "该条目为关键词触发模式，但主要关键词为空，导入酒馆后将永远无法被触发。",
                    entry=ename,
                    suggestion="至少填写 1–3 个精准的主要关键词（例如角色全名/简称、种族专有名或事件核心词）。",
                ))
        else:
            too_broad: list[str] = []
            generic_hits: list[str] = []
            for kw in primary_keys:
                kw_norm = kw.strip().lower()
                if len(kw_norm) <= 1 or kw_norm in _ULTRA_BROAD_KEYWORDS:
                    too_broad.append(kw)
                elif kw in _GENERIC_BROAD_KEYWORDS:
                    generic_hits.append(kw)
            if too_broad:
                blockers.append(_make_issue(
                    "SUB-KEY-TOO-BROAD",
                    "metadata_and_tone",
                    "主要关键词过于宽泛（含单字或高频虚词）",
                    f"检测到极易全盘误触的关键词：{'、'.join(too_broad)}。单字/高频虚词会导致条目在无关对话中持续注入、严重浪费上下文。",
                    entry=ename,
                    suggestion="删除单字与虚词，改用 2 字以上的专有称呼、称号或复合关键词。",
                ))
            if generic_hits and not secondary_keys:
                warnings.append(_make_issue(
                    "SUB-KEY-GENERIC",
                    "metadata_and_tone",
                    "主要关键词包含较泛化的通用词且未配次要关键词",
                    f"发现通用词：{'、'.join(generic_hits[:6])}。单独作为主关键词容易在日常剧情里高频误触。",
                    entry=ename,
                    suggestion="搭配 `keysecondary`（次要关键词，如所属城邦/地域名）启用 AND ANY 联检，或替换为更具体的专有名词。",
                ))

        # 3.6 西幻语境检测（《命定创作宪法》第 5 条）
        prose_only = _URL_RE.sub("", _EJS_BLOCK_RE.sub("\n", clean_content))
        tone_hits = list(dict.fromkeys(_NON_WESTERN_RE.findall(prose_only)))
        if tone_hits:
            warnings.append(_make_issue(
                "SUB-TONE-NON-WESTERN",
                "metadata_and_tone",
                "检测到疑似古风/仙侠词汇（注意西幻语境一致性）",
                f"命中词汇：{'、'.join(tone_hits[:10])}。《命定之诗》主底色为西方奇幻，古风/修真措辞易产生文风穿帮。",
                entry=ename,
                suggestion="如非明确标注的东方异域设定，请替换为直给的西幻魔法/贵族/骑士语境表达。",
            ))
            non_western_hits.append({"entry": ename, "terms": tone_hits[:10]})

    # 4. 角色战斗协议自检汇总
    combat_audit = ctx["combat_audit"]
    if combat_audit and combat_audit.get("checked") and combat_audit["counts"].get("red", 0) > 0:
        sample_reds = "；".join(
            f"{row['card']}[{row['rule_id']}]: {row['reason']}"
            for row in combat_audit["red_findings"][:3]
        )
        warnings.append(_make_issue(
            "SUB-COMBAT-RED",
            "combat_audit",
            f"角色战斗协议自检发现 {combat_audit['counts']['red']} 项红灯",
            sample_reds,
            entry=entries[0]["display_name"],
            suggestion="投稿前请对照官方世界书 uid=42 与 canDLC 协议校准面板、品质上限、距离或对抗豁免。",
        ))

    if blockers:
        status = "blocked"
    elif warnings:
        status = "warning"
    else:
        status = "pass"

    preflight = {
        "ready": len(blockers) == 0,
        "status": status,
        "summary": {
            "blocker_count": len(blockers),
            "warning_count": len(warnings),
            "tip_count": len(tips),
        },
        "blockers": blockers,
        "warnings": warnings,
        "tips": tips,
        "checks": {
            "startup_pollution": {
                "passed": not any(b["category"] == "startup_pollution" for b in blockers),
                "risks": startup_risks_found,
            },
            "workshop_and_leakage": {
                "passed": not any(b["category"] == "workshop_and_leakage" for b in blockers),
                "findings": leakage_found,
            },
            "metadata_and_tone": {
                "passed": not any(b["category"] == "metadata_and_tone" for b in blockers),
                "origin_complete": origin["complete"],
                "non_western_hits": non_western_hits,
            },
            "taxonomy": {
                "passed": not any(b["category"] == "taxonomy" for b in blockers),
                "category": taxonomy["category"],
                "category_valid": taxonomy["category_valid"],
                "preset_tag_count": len(taxonomy["preset_tags_flat"]),
                "custom_tag_count": len(taxonomy["custom_tags"]),
                "cover_tag_count": len(taxonomy["cover_tags"]),
                "cover_tags_limit": taxonomy["cover_tags_limit"],
                "has_tags": bool(taxonomy["preset_tags_flat"] or taxonomy["custom_tags"]),
                "invalid_preset_tags": taxonomy["invalid_preset_tags"],
            },
            "ejs_static_scan": {
                "entries": ejs_summary,
                "all_syntax_ok": all(row["syntax_ok"] for row in ejs_summary),
            },
            "combat_audit": combat_audit,
        },
    }
    preflight["markdown"] = _render_preflight_markdown(preflight, kind, title)
    return preflight
