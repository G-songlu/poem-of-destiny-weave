"""本机创作台的 MCP 标准输入输出入口，不依赖网页或远端模型。"""

from __future__ import annotations

import argparse
from difflib import get_close_matches
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .domain_tools import (DOMAIN_TOOLS, PAGE_FIELDS, SUMMARY_ACTIONS, field_aliases, mcp_receipt,
                           normalize_args, normalize_domain_args, summarize, tool_fields)
from .web_assets import PROTAGONIST_SCRIPTS

from src.domain.workshop.compiler import DIST_DIR
from src.core.db import DEFAULT_DB_PATH
from src.domain.dossier.dossier_lookup import DEFAULT_LIMIT, MAX_CLUE_LENGTH, MAX_CLUES, MAX_LIMIT
from src.domain.dossier.dossier_store import DOSSIERS_DIR, DossierConflict
from src.domain.knowledge_base import SOURCE_LABELS
from src.domain.workshop.patches import PATCHES_DIR
from src.domain.character.rehearsal import REHEARSAL_SCHEMA
from src.interface.studio_service import StudioService
from src.simulation.tactical_report import TACTICS_ACTIONS

_SUPPORTED_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
_MAX_FRAME = 12 * 1024 * 1024
_LEGACY_PAGE_URIS = ("ui://mingding-dlc-studio/page.html", "ui://mingding-dlc-studio/page-v2.html",
                     "ui://mingding-dlc-studio/page-v3.html", "ui://mingding-dlc-studio/page-v4.html",
                     "ui://mingding-dlc-studio/page-v5.html", "ui://mingding-dlc-studio/page-v6.html",
                     "ui://mingding-dlc-studio/page-v7.html", "ui://mingding-dlc-studio/page-v8.html",
                     "ui://mingding-dlc-studio/page-v9.html", "ui://mingding-dlc-studio/page-v10.html",
                     "ui://mingding-dlc-studio/page-v11.html", "ui://mingding-dlc-studio/page-v12.html",
                     "ui://mingding-dlc-studio/page-v13.html", "ui://mingding-dlc-studio/page-v14.html",
                     "ui://mingding-dlc-studio/page-v15.html", "ui://mingding-dlc-studio/page-v16.html",
                     "ui://mingding-dlc-studio/page-v17.html", "ui://mingding-dlc-studio/page-v18.html",
                     "ui://mingding-dlc-studio/page-v19.html", "ui://mingding-dlc-studio/page-v20.html")
_PAGE = {"uri": "ui://mingding-dlc-studio/page-v21.html", "name": "命定织谱",
         "mimeType": "text/html;profile=mcp-app"}
_START_PROMPT = {"name": "mingding", "title": "命定织谱",
                 "description": "开始构思，或从普通聊天接着上次的稿写。",
                 "arguments": [{"name": "request", "description": "你想做什么？可只写记得的片段。", "required": False}]}


def _string(description: str = "", *choices: str) -> dict:
    schema: dict = {"type": "string"}
    if description:
        schema["description"] = description
    if choices:
        schema["enum"] = list(choices)
    return schema


_STR = {"type": "string"}
_INT = {"type": "integer"}
_BOOL = {"type": "boolean"}
_OBJ = {"type": "object"}
_NULL = {"type": "null"}
_CONTEXT = {"dossierId": _STR, "branchId": _STR}
_REVISION = {"expectedRevision": _INT, "operationId": _STR}
_STAGE = {"stage": _string("", "free", "appearance", "voices", "formal_entry", "combat")}
_QUOTE = {"userQuote": _STR}
_UID = {"uid": _INT}
_PUBLIC_KNOWLEDGE_SOURCES = tuple(key for key in SOURCE_LABELS if key != "haewood_db")


_FIELD_HELP = {
    "fromSourceRef": "现装源ID",
    "operationId": "幂等ID",
    "templateSpec": "模板声明",
    "structuredDraft": "构筑草稿", "eventGraph": "事件图",
    "worldbookFields": "元字段",
    "merge": "增量合并", "entryHashes": "逐条哈希",
    "targetKey": "构筑ID",
    "packId": "现装ID", "saveRef": "楼层", "swipe": "刷卡号",
    "origin_statement": "出处",
}


def _tool(name: str, description: str, fields: dict, *required: str) -> dict:
    fields = {key: {**spec, **({"description": _FIELD_HELP[key]} if key in _FIELD_HELP and not spec.get("description") else {})}
              for key, spec in fields.items()}
    schema = {"type": "object", "properties": fields, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return {"name": name, "description": description, "inputSchema": schema}


_DETAIL = {"detail": _string("summary/full", "summary", "full")}
_PASSTHROUGH_DETAIL_TOOLS = frozenset({"md_dossier_context", "md_dossier_list", "md_battle_report"})
_NESTED_NULL_WHITELIST = frozenset({
    "badge", "budget",
    # SillyTavern worldbook standard nullable entry fields
    "scanDepth", "sticky", "cooldown", "delay",
    "caseSensitive", "matchWholeWords", "useGroupScoring",
})


def _strip_optional_nulls(
    value,
    *,
    is_root: bool = False,
    tool_name: str = "",
    required_fields: set[str] | frozenset[str] = frozenset(),
    prop_fields: dict | None = None,
):
    """递归剥离嵌套可选 None，白名单保留 badge / budget 与顶层必填字段。"""
    if isinstance(value, dict):
        cleaned: dict = {}
        for k, v in value.items():
            if v is None:
                if is_root:
                    if (
                        (prop_fields is None or k in prop_fields)
                        and k not in required_fields
                        and not (tool_name == "md_lorebook_sim" and k == "budget")
                    ):
                        continue
                elif k not in _NESTED_NULL_WHITELIST:
                    continue
            cleaned[k] = _strip_optional_nulls(v, is_root=False)
        return cleaned
    if isinstance(value, list):
        return [_strip_optional_nulls(item, is_root=False) for item in value]
    return value


def _trunc_str(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value if len(value) <= limit else value[:limit] + "…"


def _slim_open_page_structured(result: dict, args: dict) -> dict:
    """瘦身超大导航页（saveId / protagonistId / reportKey）的 structuredContent，保留 MCP App 渲染所需字段。"""
    if not isinstance(result, dict):
        return result
    kind = result.get("kind")
    if kind == "protagonist":
        slim = {
            k: result[k]
            for k in ("kind", "saveId", "protagonistId", "tab", "title", "linkLabel", "viewURL", "markdownLink")
            if k in result
        }
        if "body" in result:
            slim["body"] = _trunc_str(result.get("body"), 1800)
        pr = result.get("portraitResolved")
        if isinstance(pr, dict):
            slim_pr = {k: pr[k] for k in ("cardUrl", "url") if pr.get(k)}
            if slim_pr:
                slim["portraitResolved"] = slim_pr
        if isinstance(result.get("tavernSave"), dict):
            save = result["tavernSave"]
            slim_save: dict = {}
            for k in (
                "save_id", "name", "life_tier", "level", "race", "current_location",
                "start_location", "world_time", "chat_file", "identity", "destiny_points",
                "opening_title", "relations_count", "portrait_preview_url", "viewURL",
            ):
                if k in save:
                    slim_save[k] = save[k]
            for k, lim in (("appearance", 300), ("reputation", 300), ("opening_context", 240),
                           ("opening_greeting", 240), ("important_dates", 300)):
                if isinstance(save.get(k), str) and save[k]:
                    slim_save[k] = _trunc_str(save[k], lim)
            for list_key in ("identities", "professions"):
                rows = save.get(list_key)
                if isinstance(rows, list):
                    slim_save[list_key] = [
                        (r if isinstance(r, str) else r.get("name", ""))
                        for r in rows[:12]
                        if (isinstance(r, str) and r) or (isinstance(r, dict) and r.get("name"))
                    ]
            res = save.get("resources")
            if isinstance(res, dict):
                slim_save["resources"] = {rk: res[rk] for rk in ("hp", "mp", "sp") if rk in res}
            if isinstance(save.get("attributes"), dict):
                slim_save["attributes"] = save["attributes"]
            counts = dict(save.get("summary_counts") or {}) if isinstance(save.get("summary_counts"), dict) else {}
            for ck in ("skills", "equipment", "backpack", "assets"):
                if ck not in counts and isinstance(save.get(ck), list):
                    counts[ck] = len(save[ck])
            if counts:
                slim_save["summary_counts"] = counts
            if isinstance(save.get("legacy_snapshots"), list):
                slim_save["legacy_snapshots"] = [{"title": x.get("title", "")} for x in save["legacy_snapshots"][:8] if isinstance(x, dict)]
            spr = save.get("portraitResolved")
            if isinstance(spr, dict) and spr.get("cardUrl"):
                slim_save["portraitResolved"] = {"cardUrl": spr["cardUrl"]}
            slim["tavernSave"] = slim_save
            board = result.get("board")
            if isinstance(board, dict) and isinstance(board.get("plans"), list) and board["plans"]:
                first_plan = board["plans"][0]
                if isinstance(first_plan, dict) and isinstance(first_plan.get("attributes"), dict):
                    slim["board"] = {"plans": [{"attributes": first_plan["attributes"]}]}
        if isinstance(result.get("protagonist"), dict):
            pro = result["protagonist"]
            persona = pro.get("persona") if isinstance(pro.get("persona"), dict) else {}
            opening = pro.get("opening") if isinstance(pro.get("opening"), dict) else {}
            cs = pro.get("custom_start") if isinstance(pro.get("custom_start"), dict) else {}
            slim_pro = {
                k: pro[k]
                for k in ("protagonist_id", "name", "epithet", "status", "revision", "life_tier", "level", "portrait_preview_url")
                if k in pro
            }
            slim_pro["persona"] = {
                **({k: persona[k] for k in ("race",) if persona.get(k)}),
                **({"personality_core": _trunc_str(persona["personality_core"], 300)} if persona.get("personality_core") else {}),
                **({"speech_style": _trunc_str(persona["speech_style"], 240)} if persona.get("speech_style") else {}),
                **({"continue_anchors": [
                    (a if isinstance(a, str) else a.get("text", ""))[:120]
                    for a in (persona.get("continue_anchors") or [])[:3]
                ]} if persona.get("continue_anchors") else {}),
            }
            slim_pro["opening"] = {
                **{k: opening[k] for k in ("origin_mode", "base_official_name") if opening.get(k)},
                **({"greeting_text": _trunc_str(opening["greeting_text"], 240)} if opening.get("greeting_text") else {}),
                "arc_beats": [{"title": b.get("title", "")} for b in (opening.get("arc_beats") or [])[:20] if isinstance(b, dict)],
            }
            slim_pro["custom_start"] = {
                **{k: cs[k] for k in ("race", "level", "start_location") if cs.get(k) is not None},
                "partners": [{"name": x.get("name", "")} for x in (cs.get("partners") or [])[:20] if isinstance(x, dict)],
                "skills": [{} for _ in (cs.get("skills") or [])],
                "equipments": [{} for _ in (cs.get("equipments") or [])],
                "ascensions": [{} for _ in (cs.get("ascensions") or [])],
            }
            slim_pro["causal_web"] = [
                {"visibility": c.get("visibility")} for c in (pro.get("causal_web") or []) if isinstance(c, dict)
            ]
            slim_pro["rumor_pool"] = [
                {"title": _trunc_str(r.get("title", ""), 60), "state": r.get("state")}
                for r in (pro.get("rumor_pool") or [])[:20] if isinstance(r, dict)
            ]
            slim_pro["decision_ledger"] = [
                {"topic": _trunc_str(d.get("topic", ""), 60), "status": d.get("status")}
                for d in (pro.get("decision_ledger") or [])[:20] if isinstance(d, dict)
            ]
            slim_pro["save_bindings"] = [{} for _ in (pro.get("save_bindings") or [])]
            slim_pro["build_plans"] = [{} for _ in (pro.get("build_plans") or [])]
            slim_pro["legacy_snapshots"] = [{} for _ in (pro.get("legacy_snapshots") or [])]
            slim["protagonist"] = slim_pro
        audit = result.get("audit")
        if isinstance(audit, dict):
            slim["audit"] = {k: audit[k] for k in ("summary", "counts", "level") if k in audit}
        return slim

    if kind == "report":
        raw_size = len(json.dumps(result, ensure_ascii=False))
        if raw_size <= 18_000 and not args.get("reportKey") and not args.get("reportId"):
            return result
        slim = {
            k: result[k]
            for k in ("kind", "title", "linkLabel", "viewURL", "markdownLink", "badge",
                      "replaySelection", "compliance", "portraits")
            if k in result
        }
        if "body" in result:
            slim["body"] = _trunc_str(result.get("body"), 1800)
        val = result.get("value")
        if isinstance(val, dict):
            slim_val = {
                k: val[k]
                for k in ("title", "summary", "protocol", "protocolLabel", "actors", "participants",
                          "fighters", "metrics", "comparisons", "verdict", "subtitle", "createdAt")
                if k in val
            }
            if isinstance(val.get("rounds"), list):
                sel_round = args.get("round")
                if sel_round is not None:
                    slim_val["rounds"] = [r for r in val["rounds"] if isinstance(r, dict) and r.get("number") == sel_round][:1]
                else:
                    slim_val["roundCount"] = len(val["rounds"])
                    slim_val["rounds"] = val["rounds"][:2]
            sim = val.get("simulation")
            if isinstance(sim, dict):
                slim_sim = {k: v for k, v in sim.items() if k != "representatives"}
                reps = sim.get("representatives")
                if isinstance(reps, list):
                    case_id = args.get("caseId")
                    chosen = [r for r in reps if isinstance(r, dict) and r.get("id") == case_id] if case_id else reps[:1]
                    slim_reps = []
                    for rep in chosen[:1]:
                        rounds = rep.get("rounds") if isinstance(rep.get("rounds"), list) else []
                        sel_round = args.get("round")
                        kept_rounds = (
                            [r for r in rounds if isinstance(r, dict) and r.get("number") == sel_round][:1]
                            if sel_round is not None else rounds[:1]
                        )
                        slim_reps.append({
                            **{rk: rep[rk] for rk in ("id", "label", "winner", "roundsCount", "summary") if rk in rep},
                            "roundCount": len(rounds),
                            "rounds": kept_rounds,
                        })
                    slim_sim["representativeCount"] = len(reps)
                    slim_sim["representatives"] = slim_reps
                slim_val["simulation"] = slim_sim
            slim["value"] = slim_val
        slim["truncated"] = True
        return slim

    return result


TOOLS = [
    {**_tool("md_open_page", "右栏展示档案、构筑、战报、主控、试戏或分区入口。",
             {**_CONTEXT, **PAGE_FIELDS, "sourceRef": _STR, "left": _STR, "right": _STR, "refId": _STR,
              "versionId": _STR, "reportId": _STR,
              "stage": _string("", "free", "appearance", "voices", "formal_entry", "combat", "profile", "skills", "biography"),
              "buildBoard": {"type": "object", "description": "构筑展板:{title,plans:[{name,fromRef,skills,ascensions,equipment}]}"},
              "actionInfo": _STR, "reportKey": _STR, "caseId": _STR, "round": _INT,
              "rehearsal": _OBJ, "protagonistId": _STR,
              "protagonistTab": _string(
                  "主控页签",
                  "persona", "combat", "opening", "growth", "build", "causal", "rumors",
              ),
              "battleReport": {"type": "object", "description": "战报对象"}}),
     "_meta": {"ui": {"resourceUri": _PAGE["uri"]},
               "com.google.antigravity/ui": {"entrypoints": [{"type": "aux_pane", "title": _PAGE["name"]}]}}},
    _tool("md_search_history", "检索历史设计讨论与酒馆剧情，可按时间截面筛选。", {
        "query": _STR, "sources": {"type": "array", "items": _string("", "tavern_discussion", "tavern_story", "oc_design")},
        "asOf": _STR, "sourceId": _STR, "limit": _INT,
    }, "query"),
    _tool("md_inspect_history", "按历史检索 refId 逐段查看发言原文。", {
        "refId": _STR, "asOf": _STR, "offset": _INT,
    }, "refId"),
    _tool("md_search_knowledge", "检索世界书与原创角色目录。", {
        "query": _STR, "limit": _INT, "mode": _string("", "search", "authored_characters"),
        "author": _STR, "sources": {"type": "array", "items": _string("", *_PUBLIC_KNOWLEDGE_SOURCES)}, **_CONTEXT, **_STAGE,
    }),
    _tool("md_inspect_entry", "按 refId/UID 逐段查看原件。", {
        "refId": _STR, "offset": _INT, "limit": _INT, **_UID, **_CONTEXT, **_STAGE,
    }),
    _tool("md_stage_rules", "读取协议、阶段规则与偏好护栏卡。", {**_CONTEXT, **_STAGE}),
    _tool("md_preferences", "维护单一偏好池、准则、豁免(source_exception)与防撞车。", {
        "action": _string(
            "upsert_inbox/source_exception/oc_compare",
            "view", "save_rule", "save_override", "source_exception",
            "list_inbox", "set_inbox_enabled", "upsert_inbox", "delete_inbox", "promote_inbox",
            "oc_library", "oc_compare", "upsert_motif", "delete_motif", "tag_character_motifs",
        ),
        "dossierId": _STR, "sourceRef": _STR, "ruleId": _STR, "concept": _STR, "race": _STR,
        "exceptionAction": _string("", "add", "remove", "accept"),
        "scope": _STR, "topic": _STR, "saveId": _STR,
        "lifeTier": {"anyOf": [_INT, _STR]},
        "keywords": {"anyOf": [_STR, {"type": "array", "items": _STR}]},
        "motifId": _STR, "name": _STR, "description": _STR, "characterRef": _STR,
        "motifs": {"type": "array", "items": _STR}, "mode": _string("", "replace", "add"),
        "preferenceId": _STR, "expectedRevision": _STR, "title": _STR, "content": _STR,
        "enabled": _BOOL, "reason": _STR, "confirmed": _BOOL, "userQuote": _STR,
    }),
    _tool("md_battle_report", "战报对比记录、参战面板查询与纯随机掷骰(roll_dice)。", {
        **_CONTEXT, **_REVISION, **_QUOTE, **_DETAIL,
        "action": _string("", "prepare", "compare", "preview", "save", "list", "read", *TACTICS_ACTIONS),
        "reportId": _STR, "round": _INT, "sourceRef": _STR, "query": _STR, "limit": _INT, "data": _OBJ,
    }, "action"),
    _tool("md_reading_arrangement", "整理本机来源阅读版章节与注释。", {
        "action": _string("", "status", "prepare", "apply", "reset"),
        "refId": _STR, "contentSHA256": _STR,
        "sections": {"type": "array", "items": _OBJ}, "annotations": {"type": "array", "items": _OBJ},
    }, "action", "refId"),
    _tool("md_condensed_arrangement", "整理构筑逐条精简摘要（增量合并）。", {
        "action": _string("", "status", "apply", "reset"),
        "targetKey": _STR, "contentHash": _STR, "contentSHA256": _STR, "title": _STR,
        "entries": _OBJ, "entryHashes": _OBJ, "merge": _BOOL,
        "arrangementRevision": _STR, "sourceRevision": _STR,
    }, "action", "targetKey"),
    _tool("md_rehearsal", "试戏房：查上下文、代演回填与采纳语料。", REHEARSAL_SCHEMA, "action"),
    _tool("md_dossier_list", "只读检索角色档案、酒馆角色、事件与关系网。", {
        "action": _string("", "list", "tavern_characters", "events", "character_relations"),
        **_CONTEXT, **_DETAIL, "refId": _STR, "protagonistId": _STR, "protagonistSave": _STR, "versionId": _STR,
        "saveId": _STR, "saveRef": _STR, "swipe": {"anyOf": [_INT, _STR]},
        "query": {**_STR, "maxLength": MAX_CLUE_LENGTH},
        "clues": {"type": "array", "items": {**_STR, "maxLength": MAX_CLUE_LENGTH}, "maxItems": MAX_CLUES},
        "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT},
    }),
    _tool("md_dossier_open", "读取或新建档案（修订现装传 fromSourceRef）。", {
        **_CONTEXT, **_REVISION,
        "name": {"anyOf": [_STR, _NULL]}, "tagline": {"anyOf": [_STR, _NULL]},
        "kind": _string("", "character", "event"),
        "action": _string("", "open_from_source", "delete_dossier", "bind_source"),
        "fromSourceRef": {"anyOf": [_STR, _NULL]}, "sourceRef": {"anyOf": [_STR, _NULL]},
        "confirmed": {"anyOf": [_BOOL, _NULL]}, "forceNew": {"anyOf": [_BOOL, _NULL]},
        "content": {"anyOf": [_STR, _NULL]}, "manuscript": {"anyOf": [_STR, _NULL]},
        "structuredDraft": {"anyOf": [_OBJ, _NULL]}, "eventGraph": {"anyOf": [_OBJ, _NULL]},
        "edits": {"anyOf": [{"type": "array", "items": _OBJ}, _NULL]},
        "templateSpec": {"anyOf": [_OBJ, _NULL]}, "combatEnabled": {"anyOf": [_BOOL, _NULL]},
        "lifeTier": {"anyOf": [_INT, _STR, _NULL]}, "worldbookFields": {"anyOf": [_OBJ, _NULL]},
    }),
    _tool("md_dossier_context", "读取档案全文、模板完整度、排雷、来源与版本。", {
        **_CONTEXT, **_DETAIL, "compareInstalled": _BOOL, "versionId": _STR,
    }, "dossierId"),
    _tool("md_dossier_record", "记录修订、构筑、模板、改名、豁免、分叉与回滚。", {
        **_CONTEXT, **_REVISION, **_STAGE, **_QUOTE,
        "action": _string("", "revise", "archive", "combat", "guardrails", "collection", "fork", "rollback", "rename", "template", "delete_dossier", "bind_source"),
        "data": {
            "type": "object",
            "description": "revise={content|edits,userQuote,dryRun,amend,parentVersionId,branchLabel};combat/guardrails/fork/rollback/rename/template",
        },
        "dryRun": _BOOL,
        "amend": _BOOL,
        "parentVersionId": _STR,
        "branchLabel": _STR,
        "branchName": _STR,
        "confirmed": {"anyOf": [_BOOL, _NULL]}, "sourceRef": _STR,
    }, "dossierId", "expectedRevision", "action"),
    _tool("md_ejs_draft", "检查/生成角色事件脚本或局部补丁。", {
        **_CONTEXT, **_UID, **_QUOTE, "action": _string("", "lint", "character", "event", "preview_span", "save_span"),
        "draft": _OBJ, "content": _STR, "start": _INT, "end": _INT,
        "expectedEntrySHA256": _STR, "expectedSpanSHA256": _STR, "replacement": _STR, "replacementSHA256": _STR,
    }, "action"),
    _tool("md_event_graph", "提取、读取或预览事件拓扑图与静态体检。", {
        **_CONTEXT, **_UID, "sourceRef": _STR, "action": _string("", "extract", "read", "draft"), "draft": _OBJ,
    }, "action"),
    _tool("md_audit_and_export", "导出整条/合集/独立 OC 或审阅兼容补丁。", {
        **_CONTEXT, **_QUOTE,
        "format": _string("", "whole_entry", "collection", "md", "txt", "ejs", "json", "patch", "patches", "approve_patch", "compat", "independent_oc"),
        "refId": _STR, "entrySHA256": _STR,
        "expectedRevision": _INT, "patchId": _STR, "contentSHA256": _STR,
    }),
    _tool("md_protagonist", "管理主控、存档、开局模组、伙伴、风闻决策、成长与导出。", {
        "action": _string(
            "", "list", "open", "create", "update", "delete", "rollback", "delete_version", "version_snapshot",
            "tavern_saves", "open_tavern_save", "adopt_tavern_save",
            "official_openings", "import_partner", "remove_partner",
            "save_to_opening_archive", "list_opening_archive", "get_opening_archive", "apply_opening_archive", "delete_opening_archive",
            "spawn_event_dossier", "set_portrait", "export",
            "rumor_set_state", "rumor_upsert", "rumor_delete", "decision_upsert", "decision_delete",
            "discussion_preview", "discussion_import",
            "save_bind", "save_sync", "growth_view", "plan_save", "plan_delete",
            "legacy_preview", "legacy_derive",
        ),
        "protagonistId": _STR, "saveId": _STR, "expectedRevision": _INT, "operationId": _STR, "reason": _STR,
        "data": {
            "type": "object",
            "description": "create/update/plan_save/rumor/decision/version_snapshot",
        },
        "versionId": _STR, "sourceRef": _STR, "openingRelation": _STR,
        "visibility": _string("", "public", "discerning", "hidden"), "isContract": _BOOL,
        "affinity": _INT, "cost": _INT, "partnerName": _STR, "title": _STR, "category": _STR,
        "tags": {"type": "array", "items": _STR}, "anonymizeUser": _BOOL, "notes": _STR, "openingId": _STR,
        "format": _string("", "preset", "worldbook", "persona", "active_save_worldbook", "active_save_pack"),
        "planId": _STR, "rumor": _OBJ, "rumorId": _STR,
        "state": _string("风闻状态", "idea", "rumor", "ready", "active", "done"),
        "decision": _OBJ, "decisionId": _STR,
        "rowIds": {"type": "array", "items": _STR}, "kind": _string("", "legend", "servant"),
        "name": _STR, "soulTier": {"type": "integer", "enum": [4, 5, 6]}, "historicalDeeds": _STR,
        "support": _string("", "all", "supported", "bare_hook"), "query": _STR,
        "mode": _string("", "tavern_persona", "custom", "none"), "activeIndex": _INT,
        "amend": _BOOL,
        "filename": _STR, "imageBase64": _STR,
    }, "action"),
    _tool("md_lorebook_sim", "仿真世界书触发、递归、Token预算与诊断。", {
        "action": _string("", "sources", "sample-chat", "simulate", "diagnose"),
        "sourceIds": {"type": "array", "items": _STR}, "saveId": _STR, "depth": _INT,
        "messages": {"type": "array", "items": _OBJ}, "scanDepth": _INT, "recursionDepth": _INT,
        "budget": {"anyOf": [_INT, _NULL]}, "ejsConstantMode": _string("", "static_estimate", "raw", "exclude_budget"),
        "seed": _INT, "sampleContext": _OBJ, "runId": _STR, "entryId": _STR,
        "customBooks": {"type": "array", "items": _OBJ},
    }, "action"),
    _tool("md_consistency_playtest", "事件试跑、条件核查、一致性巡检与扩展矩阵。", {
        "action": _string("", "playtest/catalog", "playtest/analyze", "playtest/step",
                          "consistency/scan", "consistency/original", "expansion/matrix", "expansion/mvu-design"),
        "ref": _STR, "scope": _string("巡检范围", "editable", "all"),
        "chainId": _STR, "graph": _OBJ, "mountId": _STR, "overrides": _OBJ,
        "history": {"type": "array", "items": _STR}, "command": _string("", "advance", "back", "reset"),
        "branchId": _STR, "sourceId": _STR, "namespace": _STR, "fields": {"type": "array", "items": _OBJ},
    }, "action"),
]
TOOLS.extend(_tool(name, description, tool_fields(name), "action") for name, (description, _) in DOMAIN_TOOLS.items())
for _definition in TOOLS:
    if _definition["name"] in SUMMARY_ACTIONS:
        _definition["inputSchema"]["properties"]["detail"] = _string("summary/full", "summary", "full")
_SCHEMAS = {item["name"]: item["inputSchema"] for item in TOOLS}


_ALIASES = {name: field_aliases(schema["properties"]) for name, schema in _SCHEMAS.items()}


# Clients can validate locally before calling tools/call. Advertise both spellings,
# keeping required pairs visible to clients. The server validates the canonical schema.
for _definition in TOOLS:
    _name = _definition["name"]
    _canonical = _SCHEMAS[_name]
    _fields = _canonical["properties"]
    _aliases = _ALIASES[_name]
    _public = {**_canonical, "properties": {**_fields, **{
        alias: {k: v for k, v in _fields[key].items() if k != "description"} for alias, key in _aliases.items()}}}
    if _canonical.get("required"):
        _public["required"] = [key for key in _canonical["required"] if key not in _aliases.values()]
        if not _public["required"]:
            del _public["required"]
        for key in _canonical["required"]:
            spellings = [key] + [alias for alias, canonical in _aliases.items() if canonical == key]
            if len(spellings) > 1:
                _public.setdefault("allOf", []).append({"anyOf": [{"required": [field]} for field in spellings]})
    _definition["inputSchema"] = _public


_TYPE_NAMES = {
    bool: "boolean",
    int: "integer",
    float: "number",
    str: "string",
    dict: "object",
    list: "array",
    type(None): "null",
}


def _type_label(value) -> str:
    return _TYPE_NAMES.get(type(value), type(value).__name__)


def _schema_accepts_boolean(schema: dict) -> bool:
    if schema.get("type") == "boolean":
        return True
    return any(_schema_accepts_boolean(opt) for opt in schema.get("anyOf", ()) if isinstance(opt, dict))


def _coerce_schema_booleans(value, schema: dict):
    """在校验前将 Schema 声明为 boolean 的字符串 'true'/'false' 自动转为 bool。"""
    if not isinstance(schema, dict):
        return value
    if isinstance(value, str) and _schema_accepts_boolean(schema):
        low = value.strip().lower()
        if low == "true":
            return True
        if low == "false":
            return False
    if isinstance(value, dict) and "properties" in schema:
        props = schema["properties"]
        out = {}
        for k, v in value.items():
            sub_schema = props.get(k)
            out[k] = _coerce_schema_booleans(v, sub_schema) if isinstance(sub_schema, dict) else v
        return out
    if isinstance(value, list) and "items" in schema and isinstance(schema["items"], dict):
        item_schema = schema["items"]
        return [_coerce_schema_booleans(item, item_schema) for item in value]
    return value


def _describe_anyof_types(options: list[dict]) -> str:
    labels: list[str] = []
    for opt in options:
        if not isinstance(opt, dict):
            continue
        t = opt.get("type")
        if isinstance(t, str) and t not in labels:
            labels.append(t)
    return " / ".join(labels) if labels else "指定格式"


def _validate(value, schema: dict, name: str, *, tool_name: str = "") -> None:
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            try:
                _validate(value, option, name, tool_name=tool_name)
                return
            except ValueError:
                continue
        allowed_desc = _describe_anyof_types(schema["anyOf"])
        raise ValueError(f"参数 {name} 应为 {allowed_desc}，当前收到 {_type_label(value)}。")
    typ = schema["type"]
    if typ == "null":
        if value is not None:
            raise ValueError(f"参数 {name} 应为 null，当前收到 {_type_label(value)}。")
        return
    expected = {"integer": int, "string": str, "object": dict, "array": list, "boolean": bool}[typ]
    if type(value) is not expected:
        extra = "（true/false）" if typ == "boolean" else ""
        raise ValueError(f"参数 {name} 应为 {typ}{extra}，当前收到 {_type_label(value)}。")
    if "enum" in schema and value not in schema["enum"]:
        if name == "action" and (
            (tool_name == "md_battle_report" and value in {"simulate", "rerun"})
            or (tool_name == "md_tier_benchmark" and value == "run")
        ):
            raise ValueError(
                f"参数 {name}={value} 已下线（残缺正则自动对战已停用）："
                "请改用「助手通读全部中文设定 100% 满机制酒馆推演（精确骰点调 md_battle_report(action=\"roll_dice\")）"
                "或工作区零依赖标准库 Python 脚本 + md_open_page(battleReport=...)」。"
                f" 当前可选值为 {'、'.join(map(str, schema['enum']))}。"
            )
        raise ValueError(f"参数 {name} 的选项不正确，可选值为 {'、'.join(map(str, schema['enum']))}。")
    if typ == "integer" and not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        raise ValueError(f"参数 {name} 超出范围。")
    if typ == "array":
        for item in value:
            _validate(item, schema["items"], name, tool_name=tool_name)
    if typ == "object" and "properties" in schema:
        fields = schema["properties"]
        for key, item in value.items():
            if key not in fields:
                closest = get_close_matches(key, fields, n=1, cutoff=0.6)
                hint = f"是否想填 {closest[0]}？" if closest else ""
                raise ValueError(f"未识别参数 {key}。{hint}")
            _validate(item, fields[key], key, tool_name=tool_name)
        if missing := set(schema.get("required") or ()) - value.keys():
            raise ValueError(f"缺少参数 {'、'.join(sorted(missing))}。")


class MCPConnection:
    def __init__(self, service: StudioService):
        self.service = service
        self.initialized = False
        self.negotiated = False

    def dispatch(self, message) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return _error(None, -32600, "Invalid Request")
        method = message["method"]
        if "id" not in message:
            if method == "notifications/initialized" and self.negotiated:
                self.initialized = True
            return None
        mid = message["id"]
        if type(mid) not in (str, int):
            return _error(None, -32600, "Invalid request ID")
        params = message.get("params", {})
        if not isinstance(params, dict):
            return _error(mid, -32602, "Invalid Params")
        if method == "initialize":
            requested = params.get("protocolVersion")
            if not isinstance(requested, str) or self.negotiated:
                return _error(mid, -32602, "Invalid Initialize Params")
            self.negotiated = True
            result = {"protocolVersion": requested if requested in _SUPPORTED_PROTOCOLS else "2025-11-25",
                      "capabilities": {"tools": {"listChanged": False}, "resources": {}, "prompts": {}},
                      "serverInfo": {"name": "mingding-dlc-studio", "version": "0.9.0"}}
        elif method == "ping":
            result = {}
        elif not self.initialized:
            return _error(mid, -32002, "Server has not been initialized")
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "prompts/list":
            result = {"prompts": [_START_PROMPT]}
        elif method == "prompts/get":
            args = params.get("arguments", {})
            if (params.get("name") != _START_PROMPT["name"] or not isinstance(args, dict)
                    or set(args) - {"request"} or not isinstance(args.get("request", ""), str)):
                return _error(mid, -32602, "无法读取这条命定织谱指令。")
            task = args.get("request", "")
            intro = "用命定织谱（mingding-dlc-studio）在当前聊天接续创作。"
            text = (intro + "若我在找旧稿，请用 md_dossier_list 按我记得的线索查找。\n\n" + task
                    if task.strip() else intro + "先问我想从哪里接着写。")
            result = {"messages": [{"role": "user", "content": {"type": "text", "text": text}}]}
        elif method == "resources/list":
            result = {"resources": [_PAGE]}
        elif method == "resources/templates/list":
            result = {"resourceTemplates": []}
        elif method == "resources/read":
            if params.get("uri") not in (_PAGE["uri"], *_LEGACY_PAGE_URIS):
                return _error(mid, -32002, "未找到此页面资源。")
            try:
                html = _page_html()
            except OSError:
                return _error(mid, -32603, "命定织谱页面资源缺失。")
            domains = [f"http://127.0.0.1:{self.service.port}"]
            try:
                # The primary image always uses the studio. The host also needs the
                # origins of indexed images for the browser's one-shot fallback.
                gallery = self.service.installed_gallery_urls()
                pictures = [*self.service.installed_portraits().values(), *(url for urls in gallery.values() for url in urls)]
                domains.extend(sorted({"https://" + urlsplit(url).netloc for url in pictures}))
            except (OSError, ValueError):
                pass  # A host can still display the local page before sources are configured.
            result = {"contents": [{"uri": params["uri"], "mimeType": _PAGE["mimeType"], "text": html,
                                    "_meta": {"ui": {"csp": {"resourceDomains": domains}}}}]}
        elif method == "tools/call":
            result = self._call(params)
        else:
            return _error(mid, -32601, "Method Not Found")
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def _call(self, params: dict) -> dict:
        try:
            name = params.get("name")
            if not isinstance(name, str) or name not in _SCHEMAS:
                raise ValueError("未识别的工具。")
            args = params.get("arguments", {})
            if isinstance(args, dict):
                if name in DOMAIN_TOOLS:
                    args = normalize_domain_args(name, args)
                args = normalize_args(args, _ALIASES[name])
                if name == "md_search_knowledge" and isinstance(args.get("sources"), list):
                    args["sources"] = [
                        "database_worldbook" if item == "haewood_db" else item
                        for item in args["sources"]
                    ]
                schema = _SCHEMAS[name]
                required_fields = set(schema.get("required") or ())
                prop_fields = schema.get("properties") or {}
                args = _strip_optional_nulls(
                    args,
                    is_root=True,
                    tool_name=name,
                    required_fields=required_fields,
                    prop_fields=prop_fields,
                )
                args = _coerce_schema_booleans(args, schema)
            _validate(args, _SCHEMAS[name], "arguments", tool_name=name)
            if name in _PASSTHROUGH_DETAIL_TOOLS:
                detail = args.get("detail", "summary")
                args["detail"] = detail
            else:
                detail = args.pop("detail", "summary")
            is_dry_run = (
                name == "md_dossier_record"
                and args["action"] == "revise"
                and bool(
                    args.get("dryRun")
                    or (isinstance(args.get("data"), dict) and args["data"].get("dryRun"))
                )
            )
            if name == "md_dossier_record" and args["action"] not in {"delete_dossier", "bind_source"}:
                required_record_keys = ("data",) if is_dry_run else ("operationId", "data")
                for key in required_record_keys:
                    if key not in args:
                        raise ValueError(f"缺少参数 {key}。")
            if name == "md_battle_report":
                from src.simulation.battle_report import handle_battle_report

                if args["action"] in TACTICS_ACTIONS:
                    from src.simulation.tactical_report import handle_tactics

                    result = handle_tactics(self.service, args)
                else:
                    result = handle_battle_report(self.service, args)
            else:
                result = self.service.call(name, args)
            result = mcp_receipt(self.service, name, args, result)
            if detail == "summary" and args.get("action") in SUMMARY_ACTIONS.get(name, ()):
                return _bounded_summary(summarize(name, args, result))
        except DossierConflict as exc:
            return _tool_result({"error": str(exc), "kind": "conflict"}, is_error=True)
        except KeyError as exc:
            missing_key = exc.args[0] if exc.args else "未知字段"
            tool_name = params.get("name") if isinstance(params.get("name"), str) else ""
            raw_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            action_name = raw_args.get("action") if isinstance(raw_args.get("action"), str) else ""
            schema = _SCHEMAS.get(tool_name) or {}
            props = schema.get("properties") or {}
            action_choices = (props.get("action") or {}).get("enum") or []
            act_hint = f"(action={action_name})" if action_name else ""
            hints: list[str] = [f"请补齐必填字段「{missing_key}」（注意核对顶层参数或 data 内层字段说明）后重试"]
            if action_choices:
                sample_actions = "、".join(action_choices[:8])
                suffix = f" 等 {len(action_choices)} 项" if len(action_choices) > 8 else ""
                hints.append(f"该工具合法 action 包括：{sample_actions}{suffix}")
            error_payload: dict = {
                "error": f"缺少当前操作所需的字段 {missing_key}（调用：{tool_name or '未知工具'}{act_hint}）。" + "；".join(hints) + "。",
                "missingField": str(missing_key),
            }
            if tool_name:
                error_payload["tool"] = tool_name
            if action_name:
                error_payload["action"] = action_name
            if action_choices:
                error_payload["validActions"] = list(action_choices)
            return _tool_result(error_payload, is_error=True)
        except (ValueError, OSError, RuntimeError) as exc:
            return _tool_result({"error": str(exc)}, is_error=True)
        except Exception as exc:
            print(f"MCP tool failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return _tool_result({"error": "本地工具遇到异常，请查看本地日志。"}, is_error=True)
        if name == "md_open_page":
            slim_page = _slim_open_page_structured(result, args)
            blocks = [{"type": "text", "text": slim_page["markdownLink"]},
                      {"type": "text", "text": slim_page["title"] + "\n" + str(slim_page.get("body") or "")[:1800]}]
            if "compliance" in slim_page:
                blocks.append({"type": "text", "text": json.dumps({"compliance": slim_page["compliance"]}, ensure_ascii=False)})
            return {"isError": False, "content": blocks, "structuredContent": slim_page}
        if name == "md_dossier_record" and "compliance" in result:
            return {**_tool_result(result), "structuredContent": result}
        return _tool_result(result)


_SUMMARY_LIMIT = 14_000  # Leave room for the surrounding JSON-RPC envelope.


def _limit_values(value, items, chars):
    if isinstance(value, list):
        return [_limit_values(row, items, chars) for row in value[:items]]
    if isinstance(value, dict):
        return {key: _limit_values(item, items, chars) for key, item in list(value.items())[:items]}
    if isinstance(value, str) and len(value) > chars:
        return value[:chars] + "…"
    return value


def _bounded_summary(summary):
    summary = {"detailHint": "需要完整数据时传 detail=full。", **summary}
    packet = _tool_result(summary)
    if len(json.dumps(packet)) <= _SUMMARY_LIMIT:
        return packet
    # Measure the actual MCP envelope, including the escaped text block and Unicode.
    # Keep a count for every top-level collection so truncation is visible.
    counts = {key: len(rows) for key, rows in summary.items() if isinstance(rows, list)}
    for items, chars in ((64, 600), (32, 300), (16, 160), (8, 100), (4, 64)):
        limited = {key: _limit_values(value, items, chars) for key, value in summary.items()
                   if key not in {"viewURL", "pageHint"}}
        limited.update({key: summary[key] for key in ("viewURL", "pageHint") if key in summary})
        packet = _tool_result({**limited, "truncated": True, "countsBeforeTruncation": counts})
        if len(json.dumps(packet)) <= _SUMMARY_LIMIT:
            return packet
    return _tool_result({"truncated": True, "countsBeforeTruncation": counts, "detailHint": summary["detailHint"]})


def _page_html() -> str:
    web = Path(__file__).resolve().parents[2] / "web"
    html = (web / "mcp-app/page.html").read_text(encoding="utf-8")
    for marker, filename in (
        ("<!--MCP_APP_SDK-->", "mcp-app/sdk.js"),
        ("<!--STUDIO_ASTROLABE_SVG-->", "assets/astrolabe-arcs.svg"),
        ("<!--STUDIO_APPEARANCE-->", "appearance.js"),
        ("/*STUDIO_THEME_CSS*/", "destiny-theme.css"),
        ("<!--STUDIO_CONTROLS-->", "studio-controls.js"),
        ("/*STUDIO_CONTROLS_CSS*/", "studio-controls.css"),
        ("<!--STUDIO_BUILD-->", "build-board.js"),
        ("<!--STUDIO_BATTLE-->", "battle-view.js"),
        ("/*STUDIO_BUILD_CSS*/", "build-board.css"),
        ("/*STUDIO_BATTLE_CSS*/", "battle-view.css"),
        ("<!--STUDIO_SOURCE_MARKDOWN-->", "vendor/marked.umd.js"),
        ("<!--STUDIO_SOURCE_READER-->", "source-reader.js"),
        ("/*STUDIO_SOURCE_READER_CSS*/", "source-reader.css"),
        ("/*STUDIO_PROTAGONIST_CSS*/", "protagonist.css"),
    ):
        html = html.replace(marker, (web / filename).read_text(encoding="utf-8"))
    # Classic scripts run in the same order in the sandboxed MCP App and in the browser.
    return html.replace("<!--STUDIO_PROTAGONIST-->", "\n".join((web / name).read_text(encoding="utf-8") for name in PROTAGONIST_SCRIPTS))


def _tool_result(value: dict, *, is_error: bool = False) -> dict:
    blocks = [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]
    if not is_error and value.get("viewURL"):
        blocks.append({"type": "text", "text": f"[在命定织谱查看]({value['viewURL']})"})
    return {"isError": is_error, "content": blocks}


def _error(id_value, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_value, "error": {"code": code, "message": message}}


def main() -> None:
    parser = argparse.ArgumentParser(description="启动命定织谱本机 MCP 工具")
    parser.add_argument("--port", type=int, default=18473)
    parser.add_argument("--dossiers-dir", type=Path, default=DOSSIERS_DIR)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--patches-dir", type=Path, default=PATCHES_DIR)
    parser.add_argument("--dist-dir", type=Path, default=DIST_DIR)
    args = parser.parse_args()
    connection = MCPConnection(StudioService(**vars(args)))
    source, target = sys.stdin.buffer, sys.stdout.buffer
    while raw := source.readline(_MAX_FRAME + 1):
        if len(raw) > _MAX_FRAME:
            reply = _error(None, -32600, "Request exceeds size limit")
        else:
            try:
                message = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                reply = _error(None, -32700, "Parse Error")
            else:
                reply = connection.dispatch(message)
        if reply is not None:
            target.write(json.dumps(reply, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            target.flush()
        if len(raw) > _MAX_FRAME:
            break


if __name__ == "__main__":
    main()
