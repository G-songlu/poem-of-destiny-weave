"""生成各类投稿贴、附件及导出清单。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.core.safety import assert_writable_path, resolve_local_path, safe_write_text, sha256_bytes, sha256_text

from .submission_context import _prepare_context
from .submission_entries import (
    COVER_TAGS_LIMIT,
    KIND_LABELS,
    SCHEMA_VERSION,
    SUBMISSION_KINDS,
    _normalize_str_list,
    _public_entry,
    _safe_filename,
    _utc_now,
    submission_tag_spec,
)
from .submission_preflight import preflight_workshop_submission


def _format_keys_text(keys: list[str], empty_label: str = "（无）") -> str:
    return "、".join(f"`{k}`" for k in keys) if keys else empty_label


def _format_origin_line(origin: dict[str, Any]) -> str:
    stmt = str(origin.get("origin_statement") or "").strip()
    label = str(origin.get("origin_label") or "").strip()
    if not stmt:
        return f"{label}（可选填出处）" if label else "（选填）"
    if label and stmt.startswith(label.split("（", 1)[0]):
        return stmt
    return f"{label} — {stmt}" if label else stmt


def _render_taxonomy_lines(taxonomy: dict[str, Any]) -> list[str]:
    cat = taxonomy.get("category") or "（待选择）"
    by_group = taxonomy.get("preset_tags_by_group") or []
    custom_tags = taxonomy.get("custom_tags") or []
    cover_tags = taxonomy.get("cover_tags") or []
    limit = int(taxonomy.get("cover_tags_limit") or COVER_TAGS_LIMIT)

    lines = [
        f"- **作品分类**：`{cat}`（创意工坊单选：扩展 / 角色 / 事件）",
    ]
    if by_group:
        lines.append("- **官方预设标签（按工坊 7 组直接点选）**：")
        for row in by_group:
            tags_txt = "、".join(f"`{t}`" for t in row["tags"])
            lines.append(f"  - **{row['group']}**：{tags_txt}")
    else:
        lines.append("- **官方预设标签**：（暂未点选）")
    lines.append(
        "- **自定义补充标签**："
        + ("、".join(f"`{t}`" for t in custom_tags) if custom_tags else "（无）")
    )
    lines.append(
        f"- **封面展示标签（{len(cover_tags)}/{limit}）**："
        + ("、".join(f"`{t}`" for t in cover_tags) if cover_tags else "（无）")
    )
    return lines


def _render_character_post(ctx: dict[str, Any], files: list[dict[str, Any]], preflight: dict[str, Any]) -> str:
    item = ctx["entries"][0]
    pl = item["placement"]
    origin = ctx["origin"]
    deps = ctx["character_deps"]
    audit = ctx["combat_audit"] or {}
    tier_label = f"第{audit['life_tier']}层级" if audit.get("life_tier") else "未显式标注"

    lines = [
        f"# 【角色投稿】{ctx['title'] or '未命名角色'}",
        "",
        "## 一、基础信息",
        f"- **角色名称**：{ctx['title'] or '（待补充）'}",
        f"- **作者署名**：{ctx['author'] or '（选填）'}",
        f"- **人物简介**：{ctx['summary'] or '（选填）'}",
        f"- **出处或原创声明**：{_format_origin_line(origin)}",
        f"- **生命层级**：{tier_label}",
        "",
        "## 02 分类与标签",
        *_render_taxonomy_lines(ctx["taxonomy"]),
        "",
        "## 二、世界书触发与挂载配置",
        f"- **主要关键词（`key`）**：{_format_keys_text(item['key'], '（必填，待补充）')}",
        f"- **次要关键词（`keysecondary`，可选）**：{_format_keys_text(item['keysecondary'])}",
        f"- **触发策略**：{pl['strategy_lamp']} — {pl['strategy_note']}",
        f"- **次要词逻辑**：{pl['selective_logic_label']}" if item["keysecondary"] else "- **次要词逻辑**：未启用次要词过滤",
        f"- **推荐插入位置**：{pl['position_label']}",
        f"- **推荐深度 / 顺序**：深度 `{pl['depth']}` / 顺序 `{pl['order']}`",
        f"- **防递归建议**：排除递归 `{pl['exclude_recursion']}` / 防止进一步递归 `{pl['prevent_recursion']}`",
        "",
        "## 三、依赖与战斗协议自检摘要",
        f"- **扩展与协议依赖**：{deps['summary']}",
        f"- **战斗协议自检摘要**：{audit.get('summary_text') or '未执行'}",
    ]
    if audit.get("red_findings"):
        lines.append("- **待校准战斗红灯项**：")
        for rf in audit["red_findings"][:5]:
            lines.append(f"  - `{rf['card']}` [{rf['rule_id']}]：{rf['reason']}")
    lines.extend([
        "",
        "## 四、交付文件与防坑提示",
        *[f"- `{f['filename']}`（{f['description']}，{len(f['content'])} 字符）" for f in files],
        "- **部署防坑提醒**：请勿在开局填数据阶段部署或启用含初始化脚本的条目；导出的 `.txt` 已剥离工坊私有元数据头。",
        f"- **前置体检结论**：`{preflight['status']}`（阻断 {preflight['summary']['blocker_count']} / 预警 {preflight['summary']['warning_count']}）",
        "",
    ])
    return "\n".join(lines)


def _render_race_post(ctx: dict[str, Any], files: list[dict[str, Any]], preflight: dict[str, Any]) -> str:
    item = ctx["entries"][0]
    pl = item["placement"]
    origin = ctx["origin"]
    ro = ctx["race_overview"] or {}
    overview_line = ro.get("line") or "（缺少概览文本，请补齐寿命、特质与居所/社会字段）"
    setvar_snippet = ro.get("setvar_snippet") or ""

    lines = [
        f"# 【种族投稿】{ctx['title'] or '未命名种族'}",
        "",
        "## 一、基础信息",
        f"- **种族名称**：{ctx['title'] or '（待补充）'}",
        f"- **作者署名**：{ctx['author'] or '（选填）'}",
        f"- **种族简介**：{ctx['summary'] or '（选填）'}",
        f"- **出处或原创声明**：{_format_origin_line(origin)}",
        "",
        "## 02 分类与标签",
        *_render_taxonomy_lines(ctx["taxonomy"]),
        "",
        "## 二、对齐官方《种族概览》（`uid=89`）的概览文本",
        "> 以下单行文本已按官方世界书 `uid=89`（`[本体][种族]种族概览`）实测排版生成，编者可直接粘贴合入：",
        "```yaml",
        overview_line,
        "```",
    ]
    if setvar_snippet:
        lines.extend([
            "",
            "若采用官方 DLC 同款 `destinyWiVar` 动态挂载（对照 `uid=95` 诗灵 / `uid=124` 英灵 / `uid=126` 边境精灵）：",
            "```text",
            setvar_snippet,
            "```",
            f"- 对应 `uid=89` 挂接槽位：`{ro.get('destiny_var_placeholder', '')}`",
        ])
    lines.extend([
        "",
        "## 三、世界书触发与挂载配置",
        f"- **主要关键词（`key`）**：{_format_keys_text(item['key'], '（必填，待补充）')}",
        f"- **次要关键词（`keysecondary`，可选）**：{_format_keys_text(item['keysecondary'])}",
        f"- **触发策略**：{pl['strategy_lamp']} — {pl['strategy_note']}",
        f"- **推荐插入位置 / 深度 / 顺序**：{pl['position_label']} / 深度 `{pl['depth']}` / 顺序 `{pl['order']}`",
        "",
        "## 四、交付文件与防坑提示",
        *[f"- `{f['filename']}`（{f['description']}，{len(f['content'])} 字符）" for f in files],
        "- **部署防坑提醒**：请勿在开局填数据阶段部署额外脚本；导出的 `.txt` 已剥离工坊私有元数据头。",
        f"- **前置体检结论**：`{preflight['status']}`（阻断 {preflight['summary']['blocker_count']} / 预警 {preflight['summary']['warning_count']}）",
        "",
    ])
    return "\n".join(lines)


def _render_event_post(ctx: dict[str, Any], files: list[dict[str, Any]], preflight: dict[str, Any]) -> str:
    origin = ctx["origin"]
    ev = ctx["event_info"]
    entries = ctx["entries"]
    all_keys = _normalize_str_list([k for item in entries for k in item["key"]])
    role_cn = {
        "entry": "入口",
        "body": "本体",
        "character": "关联角色",
        "supplement": "配套条目",
    }

    proto_flags = []
    if ev["uses_event_signal"]:
        proto_flags.append("使用 `stat_data.事件.信号`（对齐官方 `uid=540`）")
    if ev["uses_completed_events"]:
        proto_flags.append("使用 `stat_data.事件.已完成事件` 去重标记")
    if ev["uses_event_active_lock"]:
        proto_flags.append("使用 `stat_data.事件.开启` 并发事件互斥锁")
    if ev["uses_stage_machine"]:
        proto_flags.append("使用阶段状态机（`事件.阶段` / `_PHASE_SEQ`）")
    if not proto_flags:
        proto_flags.append("未检测到显式 `事件.信号` / `事件.已完成事件` 变量读写（纯文本/手动推进事件）")

    lines = [
        f"# 【事件投稿】{ctx['title'] or '未命名事件'}",
        "",
        "## 一、基础信息",
        f"- **事件标题**：{ctx['title'] or '（待补充）'}",
        f"- **作者署名**：{ctx['author'] or '（选填）'}",
        f"- **事件简介**：{ctx['summary'] or '（选填）'}",
        f"- **出处或原创声明**：{_format_origin_line(origin)}",
        "",
        "## 02 分类与标签",
        *_render_taxonomy_lines(ctx["taxonomy"]),
        "",
        "## 二、触发条件与前置约束",
        f"- **触发地域**：{'、'.join(ev['regions']) if ev['regions'] else '无特定地域限制（或请在投稿贴写明）'}",
        f"- **层级/等级门槛**：{ev['tier_requirement'] or '无硬性等级/层级门槛'}",
        f"- **触发条件说明**：{'；'.join(ev['trigger_conditions']) if ev['trigger_conditions'] else '（待补充）'}",
        f"- **汇总主要关键词**：{_format_keys_text(all_keys)}",
        f"- **前置事件/依赖**：{'、'.join(ev['prerequisite_events']) if ev['prerequisite_events'] else '无'}",
        f"- **互斥事件/冲突项**：{'、'.join(ev['mutually_exclusive_events']) if ev['mutually_exclusive_events'] else '无'}",
        "",
        "## 三、变量协议与兼容性说明",
        f"- **事件变量协议**：{'；'.join(proto_flags)}",
        f"- **涉及信号/完成标记**：{_format_keys_text(ev['signal_names'] + ev['completed_markers'], '（无显式信号常量）')}",
        f"- **延迟门控（未触发 0 占用）**：{'已检测到 EJS 条件门控' if ev['has_lazy_gate'] else '未检测到 EJS 延迟门控，请核对是否使用绿灯关键词触发'}",
        "- **兼容性与防冲突提醒**：勿在开局填数据时部署；若与其他大事件共存，请确保检查 `stat_data.事件.开启` 互斥锁或使用独立的 `事件.信号` 前缀。",
        "",
        "## 四、事件条目集清单（入口 / 本体 / 关联角色）",
        "| 序号 | 交付文件 | 角色定位 | 灯号策略 | 插入位置 / 深度 / 顺序 | 主要关键词 |",
        "|---|---|---|---|---|---|",
    ]
    for item, frow in zip(entries, files):
        pl = item["placement"]
        rl = role_cn.get(item["role"], item["role"] or "配套条目")
        lamp = "蓝灯常驻" if pl["constant"] else "绿灯触发"
        pos_txt = f"pos={pl['position']} / D={pl['depth']} / order={pl['order']}"
        k_txt = "、".join(item["key"][:5]) if item["key"] else "（无）"
        lines.append(f"| {item['index'] + 1} | `{frow['filename']}` | {rl} | {lamp} | {pos_txt} | {k_txt} |")

    lines.extend([
        "",
        f"- **前置体检结论**：`{preflight['status']}`（阻断 {preflight['summary']['blocker_count']} / 预警 {preflight['summary']['warning_count']}）",
        "",
    ])
    return "\n".join(lines)


def _render_expansion_post(ctx: dict[str, Any], files: list[dict[str, Any]], preflight: dict[str, Any]) -> str:
    origin = ctx["origin"]
    exp = ctx["expansion_info"]
    entries = ctx["entries"]

    lines = [
        f"# 【扩展投稿】{ctx['title'] or '未命名扩展'}" + (f" v{exp['version']}" if exp["version"] else ""),
        "",
        "## 一、基础信息",
        f"- **扩展名称**：{ctx['title'] or '（待补充）'}",
        f"- **版本号**：{exp['version'] or '（建议补充，例如 1.0.0）'}",
        f"- **作者署名**：{ctx['author'] or '（选填）'}",
        f"- **扩展简介**：{ctx['summary'] or '（选填）'}",
        f"- **出处或原创声明**：{_format_origin_line(origin)}",
        "",
        "## 02 分类与标签",
        *_render_taxonomy_lines(ctx["taxonomy"]),
        "",
        "## 二、覆盖 / 替换与依赖清单",
        f"- **禁用/互斥旧条目（`[!目标]`）**：{_format_keys_text(exp['disabled_targets'])}",
        f"- **挂接/替换目标（`[>目标]`）**：{_format_keys_text(exp['replaced_targets'])}",
        f"- **前置依赖（`[<目标]` / 扩展依赖）**：{_format_keys_text(exp['required_dependencies'])}",
    ]
    if exp["override_switch_entries"]:
        lines.append("- **识别到的替换控制条目（`启用替换`）**：")
        for sw in exp["override_switch_entries"]:
            lines.append(f"  - `{sw['comment']}`（UID={sw['uid']}）")
    if exp["official_replaced_matches"] or exp["official_disabled_matches"]:
        lines.append("- **本机官方世界书命中对照**：")
        for group_label, rows in (("替换目标", exp["official_replaced_matches"]), ("禁用目标", exp["official_disabled_matches"])):
            for mrow in rows:
                if mrow["official_matches"]:
                    hit_str = "；".join(f"uid={h['uid']} {h['comment']}" for h in mrow["official_matches"][:3])
                    lines.append(f"  - {group_label} `{mrow['target']}` → 命中 {mrow['matched_count']} 条（{hit_str}）")
                else:
                    lines.append(f"  - {group_label} `{mrow['target']}` → 官方世界书未命中（可能指向旧版第三方扩展）")

    lines.extend([
        "",
        "## 三、自定义正则、前端界面与挂载顺序",
        f"- **自定义正则**：{'含自定义正则' if exp['has_custom_regex'] else '无'} — {exp['regex_notes']}",
        f"- **前端界面 / 脚本**：{'含前端界面/脚本' if exp['has_frontend_ui'] else '无'} — {exp['ui_notes']}",
        f"- **推荐挂载顺序与兼容性**：{exp['mount_order']}",
        "- **部署防坑提醒**：请勿在开局填数据阶段挂载或切换替换条目；扩展内所有条目均已剥离工坊私有元数据头。",
        "",
        "## 四、多条目清单与 `.txt` / `.json` 交付说明",
        "- 本投稿包同时提供逐条干净 `.txt` 原文（供工坊逐条审阅或单条粘贴）以及整包去污染的独立世界书 `.json`（供一键导入测试）。",
        "",
        "| 序号 | 交付文件 | 条目标题 | 灯号 | 插入位置 / 深度 / 顺序 | 主要关键词摘要 |",
        "|---|---|---|---|---|---|",
    ])
    txt_files = [f for f in files if f["format"] == "txt"]
    for item, frow in zip(entries, txt_files):
        pl = item["placement"]
        lamp = "蓝灯常驻" if pl["constant"] else "绿灯触发"
        pos_txt = f"pos={pl['position']} / D={pl['depth']} / order={pl['order']}"
        k_txt = "、".join(item["key"][:5]) if item["key"] else ("（替换控制条）" if item["brackets"]["is_override_switch"] else "（无）")
        lines.append(f"| {item['index'] + 1} | `{frow['filename']}` | `{item['clean_comment'] or item['display_name']}` | {lamp} | {pos_txt} | {k_txt} |")

    json_files = [f for f in files if f["format"] == "json"]
    if json_files:
        lines.append("")
        for jf in json_files:
            lines.append(f"- **整包 JSON 附件**：`{jf['filename']}`（{jf['description']}）")

    lines.extend([
        "",
        f"- **前置体检结论**：`{preflight['status']}`（阻断 {preflight['summary']['blocker_count']} / 预警 {preflight['summary']['warning_count']}）",
        "",
    ])
    return "\n".join(lines)


def _build_submission_files(ctx: dict[str, Any], *, publication: bool = False) -> list[dict[str, Any]]:
    kind = ctx["kind"]
    title_safe = _safe_filename(ctx["title"], fallback=KIND_LABELS[kind])
    entries = ctx["entries"]
    files: list[dict[str, Any]] = []

    if kind == "character":
        item = entries[0]
        files.append({
            "filename": f"角色-{title_safe}.txt",
            "format": "txt",
            "role": "character_body",
            "description": "剥离工坊头后的干净角色正文",
            "uid": item["uid"],
            "content": item["clean_content"],
            "sha256": sha256_text(item["clean_content"]),
        })
    elif kind == "race":
        item = entries[0]
        files.append({
            "filename": f"种族-{title_safe}.txt",
            "format": "txt",
            "role": "race_body",
            "description": "剥离工坊头后的干净种族设定正文",
            "uid": item["uid"],
            "content": item["clean_content"],
            "sha256": sha256_text(item["clean_content"]),
        })
    elif kind == "event":
        role_cn = {"entry": "入口", "body": "本体", "character": "关联角色", "supplement": "配套"}
        for idx, item in enumerate(entries, start=1):
            if len(entries) == 1:
                fname = f"事件-{title_safe}.txt"
            else:
                rlabel = role_cn.get(item["role"], "条目")
                sub_raw = re.split(r"[（(]", item["display_name"], maxsplit=1)[0].strip()
                if ctx["title"]:
                    sub_raw = re.sub(rf"^(?:【{re.escape(ctx['title'])}】|{re.escape(ctx['title'])})[\s\-—·:：]*", "", sub_raw)
                    sub_raw = re.sub(rf"^(?:{re.escape(ctx['title'])})[\s\-—·:：]*", "", sub_raw).strip()
                sub_safe = _safe_filename(sub_raw, fallback="")
                if not sub_safe or sub_safe == rlabel:
                    fname = f"事件-{title_safe}-{idx:02d}-{rlabel}.txt"
                else:
                    fname = f"事件-{title_safe}-{idx:02d}-{rlabel}-{sub_safe}.txt"
            files.append({
                "filename": fname,
                "format": "txt",
                "role": item["role"] or "event_entry",
                "description": f"事件子条目（{role_cn.get(item['role'], '条目')}：{item['display_name']}）",
                "uid": item["uid"],
                "content": item["clean_content"],
                "sha256": sha256_text(item["clean_content"]),
            })
    elif kind == "expansion":
        for idx, item in enumerate(entries, start=1):
            sub_safe = _safe_filename(item["display_name"], fallback=f"条目{idx}")
            fname = f"entries/{idx:02d}-{sub_safe}.txt"
            files.append({
                "filename": fname,
                "format": "txt",
                "role": "override_switch" if item["brackets"]["is_override_switch"] else "expansion_entry",
                "description": f"扩展子条目：{item['clean_comment'] or item['display_name']}",
                "uid": item["uid"],
                "content": item["clean_content"],
                "sha256": sha256_text(item["clean_content"]),
            })
    return files


def _submission_worldbook(entries):
    result = {}
    reserved_uids = set()
    for item in entries:
        try:
            uid_val = int(item.get("uid"))
        except (TypeError, ValueError):
            continue
        if uid_val >= 0:
            reserved_uids.add(uid_val)
    next_uid = max(reserved_uids, default=-1) + 1
    for item in entries:
        row = _public_entry(item["clean_entry"])
        place = item["placement"]
        try:
            uid_num = int(item.get("uid"))
        except (TypeError, ValueError):
            uid_num = next_uid
            next_uid += 1
        if uid_num < 0 or str(uid_num) in result:
            while str(next_uid) in result or next_uid in reserved_uids:
                next_uid += 1
            uid_num = next_uid
            reserved_uids.add(uid_num)
            next_uid += 1
        row.update(uid=uid_num, content=item["clean_content"], comment=item["clean_comment"] or item["display_name"],
                   key=item["key"], keysecondary=item["keysecondary"], constant=place["constant"],
                   position=place["position"], depth=place["depth"], order=place["order"], selective=place["selective"],
                   selectiveLogic=place["selective_logic"])
        result[str(uid_num)] = row
    return {"entries": result}


def build_workshop_submission(
    kind: str,
    payload: dict[str, Any],
    *,
    official_worldbook_path: str | Path | None = None,
    baseline: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    publication: bool = False,
) -> dict[str, Any]:
    """统一入口：构建四类规范创意工坊投稿包（角色 / 种族 / 事件 / 扩展）。

    参数：
        kind: `"character" | "race" | "event" | "expansion"`
        payload: 投稿数据字典（支持传入酒馆原始 `entry` / `entries` 或手工结构化字段）
        official_worldbook_path: 可选，指定官方世界书路径用于只读核对 `uid=89` 与替换目标
        baseline: 可选，显式传入已加载的战斗协议基线（纯内存，不写磁盘）
        config: 可选，覆盖 `config 目录中的 sources.toml` 读取
    """
    ctx = _prepare_context(
        kind,
        payload,
        official_worldbook_path=official_worldbook_path,
        baseline=baseline,
        config=config,
    )
    preflight = preflight_workshop_submission(
        kind,
        payload,
        official_worldbook_path=official_worldbook_path,
        baseline=baseline,
        config=config,
        publication=publication,
        _prepared=ctx,
    )
    files = _build_submission_files(ctx, publication=publication)
    worldbook = _submission_worldbook(ctx["entries"])
    worldbook_text = json.dumps(worldbook, ensure_ascii=False, indent=2) + "\n"
    filename = _safe_filename(ctx["title"], fallback=KIND_LABELS[kind]) + ".json"
    if kind == "expansion":
        filename = "扩展-" + filename
    elif re.fullmatch(r"(?:manifest|CON|AUX|PRN|NUL|COM[1-9]|LPT[1-9])\.json", filename, re.I):
        filename = "世界书-" + filename
    files.append({"filename": filename, "format": "json", "role": "expansion_worldbook" if kind == "expansion" else "worldbook",
                  "description": "工坊世界书", "uid": None, "content": worldbook_text, "sha256": sha256_text(worldbook_text)})
    basic = {"title": ctx["title"], "summary": ctx["summary"],
             **{key: str(payload.get(key) or "").strip() for key in ("install_notes", "discord_url", "version")}}
    taxonomy = ctx["taxonomy"]

    if kind == "character":
        post_md = _render_character_post(ctx, files, preflight)
    elif kind == "race":
        post_md = _render_race_post(ctx, files, preflight)
    elif kind == "event":
        post_md = _render_event_post(ctx, files, preflight)
    else:
        post_md = _render_expansion_post(ctx, files, preflight)

    primary_keys = _normalize_str_list([k for item in ctx["entries"] for k in item["key"]])
    secondary_keys = _normalize_str_list([k for item in ctx["entries"] for k in item["keysecondary"]])

    metadata: dict[str, Any] = {
        "kind": kind,
        "kind_label": KIND_LABELS[kind],
        "category": taxonomy["category"],
        "name": ctx["title"],
        **basic,
        "author": ctx["author"],
        "summary": ctx["summary"],
        "origin": ctx["origin"],
        "preset_tags": taxonomy["preset_tags"],
        "custom_tags": taxonomy["custom_tags"],
        "cover_tags": taxonomy["cover_tags"],
        "cover_portrait_url": taxonomy["cover_portrait_url"] or taxonomy.get("detected_portrait_url", ""),
        "primary_keys": primary_keys,
        "secondary_keys": secondary_keys,
        "entry_count": len(ctx["entries"]),
        "placement": ctx["entries"][0]["placement"],
        "stripped_workshop_meta": any(item["strip_info"]["had_workshop_meta"] for item in ctx["entries"]),
    }

    if kind == "character":
        metadata["dependencies"] = ctx["character_deps"]
        metadata["combat_audit"] = ctx["combat_audit"]
    elif kind == "race":
        metadata["race_overview"] = ctx["race_overview"]
    elif kind == "event":
        metadata["event"] = ctx["event_info"]
    elif kind == "expansion":
        metadata["expansion"] = ctx["expansion_info"]

    return {
        "schema_version": SCHEMA_VERSION,
        "kind": kind,
        "kind_label": KIND_LABELS[kind],
        "category": taxonomy["category"],
        "title": ctx["title"],
        "generated_at": _utc_now(),
        "metadata": metadata,
        "basic_info": basic,
        "taxonomy": {
            "category": taxonomy["category"],
            "preset_tags": taxonomy["preset_tags"],
            "preset_tags_by_group": taxonomy["preset_tags_by_group"],
            "custom_tags": taxonomy["custom_tags"],
            "cover_tags": taxonomy["cover_tags"],
            "cover_tags_limit": taxonomy["cover_tags_limit"],
            "cover_portrait_url": taxonomy["cover_portrait_url"],
            "detected_portrait_url": taxonomy.get("detected_portrait_url", ""),
        },
        "tag_spec": submission_tag_spec(),
        "worldbook_json": worldbook,
        "worldbook_filename": filename,
        "files": files,
        "post_markdown": post_md,
        "preflight": preflight,
        # 便捷顶层字段，方便调用方或前端直接读取
        "primary_txt_filename": next((f["filename"] for f in files if f["format"] == "txt"), None),
        "primary_txt_content": next((f["content"] for f in files if f["format"] == "txt"), ""),
        "race_overview": ctx["race_overview"],
        "combat_audit": ctx["combat_audit"],
        "event_protocol": ctx["event_info"],
        "expansion_manifest": ctx["expansion_info"],
    }


def _safe_relative_bundle_name(rel_name: str) -> str:
    raw = str(rel_name or "").replace("\\", "/").strip("/")
    parts = [part for part in raw.split("/") if part]
    if not parts or any(part in {".", ".."} for part in parts):
        raise ValueError(f"非法的导出子文件路径: {rel_name!r}")
    safe_parts = [_safe_filename(part, fallback="file") if idx == len(parts) - 1 else _safe_filename(part, fallback="dir")
                  for idx, part in enumerate(parts)]
    # 保留最后一段的合法扩展名（_safe_filename 不移除点，但避免隐藏前导点）
    last = parts[-1]
    if "." in last:
        stem, ext = last.rsplit(".", 1)
        safe_ext = re.sub(r"[^A-Za-z0-9]", "", ext)[:12]
        safe_parts[-1] = f"{_safe_filename(stem, fallback='file')}.{safe_ext}" if safe_ext else _safe_filename(stem, fallback="file")
    return "/".join(safe_parts)


def _safe_relative_bundle_path(base_dir: Path, rel_name: str) -> Path:
    candidate = resolve_local_path(base_dir / rel_name)
    if candidate != base_dir and base_dir not in candidate.parents:
        raise ValueError(f"导出子文件路径越界: {rel_name!r}")
    return assert_writable_path(candidate)


def export_submission_bundle(
    result: dict[str, Any],
    output_dir: str | Path | None,
    *,
    require_ready: bool = False,
    cover_image: tuple[bytes, str, str] | None = None,
) -> dict[str, Any]:
    """构造完整投稿包。指定目录时安全落盘，传入 None 时返回文件正文供浏览器下载。

    产出文件：
    - 干净 `.txt` 本体与工坊世界书 `.json`
    - `发布资料.md`（含 01 基本资料 + 02 分类与标签 + 03 上传内容）
    - `投稿贴模板.md`
    - `防坑自查清单.md`
    - 可选：`cover.<ext>`（角色立绘封面图）
    - `manifest.json`
    """
    if not isinstance(result, dict) or result.get("kind") not in SUBMISSION_KINDS:
        raise ValueError("请传入由 `build_workshop_submission` 生成的有效投稿包对象。")

    preflight = result.get("preflight") or {}
    ready = bool(preflight.get("ready", False))
    if require_ready and not ready:
        blockers = preflight.get("blockers") or []
        summary = "；".join(f"[{b['code']}] {b['title']}" for b in blockers[:3])
        raise ValueError(f"投稿包存在阻断项，未通过体检：{summary}")

    safe_dir = assert_writable_path(output_dir) if output_dir is not None else None
    written_files: list[dict[str, Any]] = []
    content_by_name: dict[str, str | bytes] = {}
    binary_mimes: dict[str, str] = {}

    def _write_one(rel_name: str, content: str, role: str, fmt: str) -> None:
        name = _safe_relative_bundle_name(rel_name)
        record = {
            "relative_path": name,
            "role": role,
            "format": fmt,
            "bytes": len(content.encode("utf-8")),
            "sha256": sha256_text(content),
        }
        if safe_dir is None:
            content_by_name[name] = content
        else:
            target = _safe_relative_bundle_path(safe_dir, name)
            safe_write_text(target, content)
            record["relative_path"] = target.relative_to(safe_dir).as_posix()
            record["path"] = str(target)
        written_files.append(record)

    def _write_binary(rel_name: str, raw: bytes, role: str, mime: str) -> str:
        name = _safe_relative_bundle_name(rel_name)
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else "bin"
        record = {
            "relative_path": name,
            "role": role,
            "format": ext,
            "mime": mime,
            "binary": True,
            "bytes": len(raw),
            "sha256": sha256_bytes(raw),
        }
        if safe_dir is None:
            content_by_name[name] = raw
            binary_mimes[name] = mime
        else:
            target = _safe_relative_bundle_path(safe_dir, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            record["relative_path"] = target.relative_to(safe_dir).as_posix()
            record["path"] = str(target)
        written_files.append(record)
        return record["relative_path"]

    for item in result.get("files") or []:
        _write_one(
            str(item["filename"]),
            str(item.get("content") or ""),
            str(item.get("role") or "body"),
            str(item.get("format") or "txt"),
        )

    cover_rel_path: str | None = None
    if cover_image is not None:
        raw_cover, cover_mime, cover_name = cover_image
        if raw_cover:
            cover_rel_path = _write_binary(cover_name or "cover.png", bytes(raw_cover), "cover_image", cover_mime or "image/png")

    basic = result.get("basic_info") or {}
    taxonomy = result.get("taxonomy") or {}
    labels = {"title": "标题", "summary": "简介", "install_notes": "安装注意事项", "discord_url": "Discord 讨论帖", "version": "版本号"}
    details_sections = [
        "# 01 基本资料",
        *[f"## {label}\n\n{basic.get(key) or ''}" for key, label in labels.items()],
        "# 02 分类与标签",
        "\n".join(_render_taxonomy_lines(taxonomy)),
        "# 03 上传内容",
        "\n".join([
            f"- **工坊世界书**：`{result.get('worldbook_filename') or ''}`",
            f"- **封面图**：`{cover_rel_path}`" if cover_rel_path else "- **封面图**：（未附带本地封面图，可在创意工坊自行上传）",
            "- **正则文件**：可选（如无前端美化正则可留空）",
        ]),
    ]
    _write_one("发布资料.md", "\n\n".join(details_sections) + "\n", "publication_details", "md")
    post_md = str(result.get("post_markdown") or "")
    _write_one("投稿贴模板.md", post_md, "post_template", "md")

    checklist_md = str(preflight.get("markdown") or "")
    _write_one("防坑自查清单.md", checklist_md, "preflight_checklist", "md")

    race_source = (result.get("race_overview") or {}).get("spec_source")
    if safe_dir is None and race_source:
        race_source = {key: value for key, value in race_source.items() if key != "source_path"}
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "kind": result["kind"],
        "kind_label": result.get("kind_label", KIND_LABELS[result["kind"]]),
        "category": taxonomy.get("category") or result.get("category", ""),
        "title": result.get("title", ""),
        "author": (result.get("metadata") or {}).get("author", ""),
        "preset_tags": taxonomy.get("preset_tags") or {},
        "custom_tags": taxonomy.get("custom_tags") or [],
        "cover_tags": taxonomy.get("cover_tags") or [],
        "cover_image": cover_rel_path,
        "generated_at": result.get("generated_at") or _utc_now(),
        "exported_at": _utc_now(),
        "preflight_status": preflight.get("status", "unknown"),
        "ready": ready,
        "preflight_summary": preflight.get("summary", {}),
        "race_overview_source": race_source,
        "files": written_files.copy(),
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    _write_one("manifest.json", manifest_text, "manifest", "json")

    def _memory_row(item: dict[str, Any]) -> dict[str, Any]:
        payload_data = content_by_name[item["relative_path"]]
        if isinstance(payload_data, bytes):
            return {**item, "content_bytes": payload_data, "mime": binary_mimes.get(item["relative_path"], item.get("mime", "application/octet-stream"))}
        return {**item, "content": payload_data}

    return {
        "output_dir": str(safe_dir) if safe_dir is not None else None,
        "manifest_path": written_files[-1].get("path"),
        "preflight_status": manifest["preflight_status"],
        "ready": ready,
        "cover_image": cover_rel_path,
        "files": ([_memory_row(item) for item in written_files]
                  if safe_dir is None else written_files),
    }
