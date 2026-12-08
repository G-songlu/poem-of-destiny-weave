"""Chat descriptions and adapters for the studio's shared domain actions."""

from collections import Counter
import base64
import json
import re
from urllib.parse import parse_qsl

from src.domain.dossier.dossier_workflow import view_url
from src.domain.era_legacy.actions import era_legacy_action
from src.domain.expansion.templates import EXPANSION_TEMPLATES
from src.interface.routes.benchmark_routes import tier_benchmark_action
from src.interface.routes.lineage_routes import lineage_action
from src.interface.routes.workshop_routes import workshop_pack_action


def _text(description="", *choices):
    field = {"type": "string"}
    if description:
        field["description"] = description
    if choices:
        field["enum"] = list(choices)
    return field


def _strings(names):
    return {key: {"type": "string"} for key in names.split()}


def _array(items):
    return {"type": "array", "items": items}


_OBJ = {"type": "object"}
_STRING = {"type": "string"}
_INT = {"type": "integer"}
_BOOL = {"type": "boolean"}
_ROWS = _array(_OBJ)
_WORDS = _array(_STRING)
_NODE = {"anyOf": [_STRING, _OBJ]}
_TIER = {"type": "integer"}
_REV = {"type": "integer"}

_PAGES = {
    "characters": ("characters", None, "角色档案"),
    "build": ("build", None, "双角对比"),
    "build_compare": ("build", None, "双角对比"),
    "report": ("report", None, "战报展板"),
    "events": ("events", None, "事件档案"),
    "protagonist": ("protagonist", None, "主控档案"),
    "benchmark": ("benchmark-lab", None, "角色档案 → 战报展板 → 试金石图鉴"),
    "era_legacy": ("era-legacy", None, "主控档案 → 后世编年"),
    "expansions": ("expansions", None, "扩展工坊 → 扩展包编排"),
    "lineage": ("lineage", "drawer", "角色档案 → 灵感抽屉"),
    "preferences": ("preferences", None, "创作准则"),
    "workshop": ("workshop", None, "工坊工具"),
    "lorebook_sim": ("lorebook-sim", None, "工坊工具 → 触发与 Token 透视"),
    "playtest": ("consistency-lab", "playtest", "工坊工具 → 事件条件核查与分支试跑"),
    "consistency": ("consistency-lab", "consistency", "工坊工具 → 全库一致性巡检"),
    "expansion_matrix": ("consistency-lab", "expansion-matrix", "工坊工具 → 覆写冲突与变量核查"),
}
PAGE_FIELDS = {
    "pageView": _text("要打开的网页分区", *_PAGES),
    "tier": _TIER,
    "chronicleId": _STRING,
    "tab": _STRING,
    "draftId": _STRING,
    "draft": _STRING,
    "packId": _STRING,
    "uid": _INT,
    "saveId": _STRING,
}


def _compare_ref(node):
    if isinstance(node, dict):
        if node.get("sourceRef"):
            return "tavern:" + node["sourceRef"]
        if node.get("dossierId"):
            return "dossier:" + node["dossierId"] + ":" + (node.get("branchId") or "main")
    if isinstance(node, str) and ":uid:" in node and not node.startswith("tavern:"):
        return "tavern:" + node
    return node if isinstance(node, str) else None


def navigation(service, args):
    page = args["pageView"]
    view, default_tab, title = _PAGES[page]
    tabs = {
        "lineage": {"drawer": "灵感抽屉", "tree": "灵感抽屉"},
        "workshop": {"updates": "工坊更新对比", "guardrail": "全库合规体检", "submission": "工坊投稿打包",
                     "lorebook": "触发与 Token 透视", "consistency": "全库一致性巡检"},
        "preferences": {"rules": "写作与审阅准则", "memory": "OC 灵感库与防撞车"},
        "expansions": {"entries": "包内条目", "overview": "包概览与关联", "versions": "版本与演化"},
        "characters": {"persona": "人物设定", "combat": "战斗构筑", "raw": "原始条目", "evolution": "版本与演化"},
        "events": {"overview": "事件详情", "flow": "分支演出", "story": "故事与人物卡", "graph": "分支演出", "raw": "原始条目", "evolution": "版本与演化"},
        "protagonist": {
            "persona": "人物设定", "combat": "战斗构筑", "opening": "开场白与因果", "growth": "成长与归档",
            "build": "战斗构筑", "causal": "开场白与因果", "rumors": "成长与归档",
        },
    }
    allowed = {
        "characters": {"dossierId", "branchId", "sourceRef"},
        "build": {"dossierId", "branchId", "sourceRef"},
        "build_compare": {"left", "right"},
        "events": {"dossierId", "branchId", "sourceRef"},
        "protagonist": {"protagonistId", "saveId", "protagonistTab"},
        "expansions": {"draftId", "draft", "packId", "uid"},
        "benchmark": {"tier"},
        "era_legacy": {"chronicleId"},
    }
    if set(args) - allowed.get(page, set()) - {"pageView", "tab"}:
        raise ValueError("请只传所选分区的定位参数。")
    if page == "protagonist":
        if args.get("protagonistId") and args.get("saveId"):
            raise ValueError("请勿同时指定主控 protagonistId 与酒馆存档 saveId。")
        if args.get("tab") and args.get("protagonistTab") and args["tab"] != args["protagonistTab"]:
            raise ValueError("protagonistTab 与 tab 取值不一致。")
        tab = args.get("tab") if "tab" in args else args.get("protagonistTab", default_tab)
    else:
        tab = args.get("tab", default_tab)
    if page in {"characters", "events", "build"} and args.get("branchId") and not args.get("dossierId"):
        raise ValueError("指定 branchId 时请同时提供 dossierId。")
    draft_id = None
    pack_id = None
    if page == "expansions":
        if args.get("draftId") and args.get("draft") and args["draftId"] != args["draft"]:
            raise ValueError("draftId 与 draft 取值不一致。")
        draft_id = args.get("draftId") or args.get("draft")
        pack_id = args.get("packId")
        if draft_id and pack_id:
            raise ValueError("请勿同时指定草稿 draftId 与现装扩展 packId。")
        if "uid" in args and not (draft_id or pack_id):
            raise ValueError("定位扩展单条目 uid 时请指定 draftId 或 packId。")
    if tab and tab != default_tab and tab not in tabs.get(page, {}):
        raise ValueError("这个分区没有所选页签。")
    if tab in tabs.get(page, {}):
        base = "角色档案" if page == "lineage" else title
        title = base + " → " + tabs[page][tab]
    if page == "workshop" and tab == "lorebook":
        view, tab = "lorebook-sim", None
    elif page == "workshop" and tab == "consistency":
        view = "consistency-lab"
    tier = args.get("tier") if page == "benchmark" else None
    cid = args.get("chronicleId") if page == "era_legacy" else None
    url = view_url(
        port=service.port,
        view=view,
        tab=tab,
        tier=tier,
        id=cid,
        dossier=args.get("dossierId"),
        branch=args.get("branchId") if args.get("dossierId") else None,
        sourceRef=args.get("sourceRef"),
        protagonist=args.get("protagonistId"),
        save=args.get("saveId") if page == "protagonist" else None,
        draft=draft_id if page == "expansions" else None,
        packId=pack_id if page == "expansions" else None,
        uid=args.get("uid") if page == "expansions" else None,
        compare=1 if page == "build_compare" else None,
        left=_compare_ref(args.get("left")),
        right=_compare_ref(args.get("right")),
    )
    return {"kind": "catalog", "pageView": page, "title": title.split(" → ")[-1], "body": "在命定织谱打开「" + title + "」。",
            "linkLabel": title, "markdownLink": f"[{title}]({url})", "viewURL": url}


_BENCHMARK = {
    "action": _text("", "roster", "reports", "pin", "unpin", "run"),
    "tier": _TIER, "archetype": _text("", "auto", "striker", "tank", "support", "beast", "summon"),
    **_strings("sourceRef dossierId branchId form label title mechanismNote summary"),
    "enableBenchmarkAscension": _BOOL, "samples": _INT, "seed": _INT,
    "opponents": _WORDS, "summons": _ROWS,
}
_ERA = {
    "action": _text("", "catalog", "get", "extract", "save", "delete", "audit-sim", "compile"),
    **_strings("chronicle_id protagonist_id save_id title era_name delete_entry_id"),
    "fate_mode": _text("", "discuss", "posthumous", "legend", "servant"),
    "enabled_sources": _array(_text("叙事来源", "summary_worldbook", "database_worldbook", "acu_db")),
    "imported_files": _array({"type": "object", "properties": _strings("filename content"),
                              "required": ["filename", "content"], "additionalProperties": False}),
    "years_elapsed": _INT, "persist": _BOOL, "expected_revision": _REV,
    "project": _OBJ, "draft": _OBJ, "patch_entry": _OBJ, "patch_meta": _OBJ, "patch_event_disable": _OBJ,
    "patch_target": _OBJ, "patch_probes": _ROWS, "dialogue": {"anyOf": [_STRING, _ROWS]},
}
_WORKSHOP = {
    "action": _text(
        "", "catalog", "entry", "draft_list", "draft_get", "draft_save", "draft_delete", "draft_scaffold",
        "draft_scan", "draft_apply", "draft_verify_ejs", "draft_compile", "guardrail_baseline", "guardrail_audit",
        "guardrail_batch", "race_overview_spec", "submission_race_overview", "submission_tag_spec",
        "submission_cover", "submission_preflight", "submission_build", "submission_export",
        "draft_entry_upsert", "draft_entry_delete", "draft_link_dossier", "draft_sync_linked",
        "draft_versions", "draft_version", "draft_diff", "draft_rollback", "draft_fork_installed",
        "submission_draft_list", "submission_draft_get", "submission_draft_save",
        "submission_draft_delete", "installed_list", "installed_get",
        "update_check", "update_diff", "update_resolve", "update_export_overlay",
        "update_export_compat", "update_adopt_manual",
    ),
    **_strings("id name expansion_name summary region_name era_name sourceRef dossierId branchId content race_name raw_line "
               "lifespan traits habitat society weakness positioning habit examples classification overview_line "
               "install_notes discord_url version author origin_type origin_source origin_statement "
               "cover_portrait_url cover_portrait_key cover_source_ref cover_dossier_id packId bookKey patchId"),
    "resolution": _text("", "take_theirs", "keep_mine", "manual"),
    "dossierIds": _WORDS, "patchIds": _WORDS,
    "type": _text("模板类型", *EXPANSION_TEMPLATES),
    "kind": _text("", "character", "race", "event", "expansion"),
    "category": _text("工坊分类", "扩展", "角色", "事件"),
    "preset_tags": {"anyOf": [_OBJ, _WORDS]},
    "custom_tags": {"anyOf": [_STRING, _WORDS]},
    "cover_tags": {"anyOf": [_STRING, _WORDS]},
    "scope": _text("", "dossiers", "installed"),
    "format": _text("", "txt", "bundle", "worldbook_json", "cover"),
    "mode": _text("收编模式", "reference", "copy"),
    "uid": _INT, "uids": _array(_INT), "fromRevision": _INT, "toRevision": _INT, "targetRevision": _INT,
    "entry": _OBJ, "group": _STRING, "title": _STRING, "entries": _ROWS, "groups": _WORDS, "entryGroups": _OBJ, "expectedRevision": _REV,
    "disable_targets": {"anyOf": [_STRING, _WORDS]}, "replace_targets": {"anyOf": [_STRING, _WORDS]},
    "meta": _OBJ, "payload": _OBJ, "preserve_directory": _BOOL, "allow_candlc_override": _BOOL,
    "includeOfficialEmbedded": _BOOL, "includeCombat": _BOOL,
}
_LINEAGE = {
    "action": _text("", "tree", "milestone", "fork", "compare", "evolution_compare",
                    "drawer_list", "drawer_add", "drawer_update", "drawer_delete", "drawer_to_dossier",
                    "borrow_preview", "borrow_confirm"),
    **_strings("dossierId branchId versionId sourceRef characterName title summary name note itemId previewToken kind content sourceName sourceLabel leftNodeId rightNodeId"),
    "bucket": _text("", "combat", "persona"),
    "card": _OBJ, "adjustments": _OBJ, "sourceTier": _INT, "lifeTier": _INT, "familyOnly": _BOOL,
    "node": _NODE, "source": _NODE, "left": _NODE, "right": _NODE, "buildSnapshot": _OBJ, "tags": _WORDS,
    "targetTier": _INT, "target": _OBJ, "mode": _text("", "save", "fragment"),
}
DOMAIN_TOOLS = {
    "md_tier_benchmark": ("1–6阶战力试金石：查参照、钉选或对标。", _BENCHMARK),
    "md_era_legacy": ("后世编年：提取、修订、仿真与编译。", _ERA),
    "md_workshop_pack": ("扩展工坊、全库体检、工坊更新、种族概览与投稿。", _WORKSHOP),
    "md_lineage": ("演化树对比、双角对比与灵感抽屉。", _LINEAGE),
}


def field_aliases(fields):
    aliases = {}
    for key in fields:
        alternate = (re.sub(r"_([a-z])", lambda m: m[1].upper(), key) if "_" in key
                     else re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", key).lower())
        if alternate != key and alternate not in fields:
            aliases[alternate] = key
    return aliases


_ALIASES = {name: field_aliases(fields) for name, (_, fields) in DOMAIN_TOOLS.items()}
_ALIASES["md_tier_benchmark"].update(summary="mechanismNote", rounds="samples", games="samples")
_ALIASES["md_era_legacy"]["id"] = "chronicle_id"
_ALIASES["md_workshop_pack"].update(
    revision="expectedRevision",
    draft_id="id",
    draftId="id",
    **{"from": "fromRevision", "to": "toRevision"},
)


def tool_fields(name):
    return DOMAIN_TOOLS[name][1]


def normalize_args(args, aliases):
    result = {}
    for key, value in args.items():
        key = aliases.get(key, key)
        if key in result and result[key] != value:
            raise ValueError(f"{key} 的两种写法取值不一致。")
        result[key] = value
    return result


def normalize_domain_args(name, args):
    return normalize_args(args, _ALIASES[name])


SUMMARY_ACTIONS = {
    "md_lorebook_sim": {"simulate", "sample-chat"},
    "md_consistency_playtest": {"consistency/scan"},
    "md_workshop_pack": {"guardrail_batch"},
    "md_lineage": {"compare"},
    "md_tier_benchmark": {"roster"},
    "md_era_legacy": {"extract", "catalog"},
    "md_protagonist": {"list", "rumor_upsert", "decision_upsert"},
}


def _pick(row, fields):
    return {key: row[key] for key in fields.split() if key in row}


def _cards(rows, fields):
    return [_pick(row, fields) for row in rows if isinstance(row, dict)]


def summarize(name, args, result):
    """Chat projections only. Full domain objects remain available to the web and detail=full."""
    action = args["action"]
    summary = _pick(result, "viewURL pageHint")
    if action == "simulate":
        summary.update(_pick(result, "runId summary budget bloatWarnings"))
        for key in ("activated", "droppedByBudget", "inactiveSample"):
            summary[key] = _cards(result[key], "id title sourceName tokens kind reasonCode")
    elif action == "sample-chat":
        summary.update(_pick(result, "saveId messages sampleContext"))
    elif action == "consistency/scan":
        entities = result["entities"]
        summary.update(counts=result["counts"], findings=result["findings"],
                       entitySummary=dict(Counter(row["kind"] for row in entities)),
                       entities=_cards(entities[:8], "id name kind"))
    elif action == "guardrail_batch":
        summary.update(_pick(result, "scope summary"))
        summary["results"] = [{**_pick(row, "title sourceRef dossierId branchId"), "summary": row["summary"]}
                              for row in result["results"] if row["summary"]["level"] != "green"]
    elif action == "compare":
        for side in ("left", "right"):
            mirror = result["mirror"][side]
            summary[side] = {**result[side], **_pick(mirror, "attributes resources"),
                             "counts": {key: len(mirror.get(key) or ()) for key in
                                        ("activeSkills", "passiveSkills", "equipments", "ascensions")}}
    elif action == "roster":
        for key, value in result.items():
            summary[key] = (_cards(value, "id sourceRef name tier lifeTier archetype label form")
                            if isinstance(value, list) and all(isinstance(row, dict) for row in value) else value)
    elif action == "extract":
        project = result["project"]
        summary["project"] = {**_pick(project, "chronicle_id title revision summary era_name current_year"),
                              "summaryOnly": True,
                              "generations": _cards(project["generations"], "gen_index protagonist_name headline deeds_summary source_save_id source_time"),
                              "counts": {key: len(project.get(key) or ()) for key in ("generations", "entries", "event_disables")}}
        summary.update(_pick(result, "token_summary"))
    elif action == "catalog":
        for key in ("chronicles", "saves", "protagonists", "events"):
            summary[key] = _cards(result.get(key, []), "id uid name title chronicle_id save_id protagonist_id revision chat_file is_primary world_time")
        summary["factionCount"] = len(result.get("factions", []))
    elif action == "list":
        summary["stats"] = result["stats"]
        fields = "name protagonist_id save_id chat_file level life_tier status revision updated_at viewURL"
        for key in ("protagonists", "tavernSaves"):
            summary[key] = _cards(result[key], fields)
    else:
        key = "rumor_pool" if action == "rumor_upsert" else "decision_ledger"
        summary.update(_pick(result, "protagonistId revision rumorId decisionId"))
        summary.update(action=action, count=len(result["record"].get(key, [])),
                       detailHint="用 md_protagonist 的 open 读取更新后的主控。")
    return summary


def mcp_receipt(service, name, args, result):
    """Use the domain's destination where provided and fill in the remaining chat write receipts."""
    if name == "md_open_page":
        return result
    action = args.get("action", "")
    did = result.get("dossierId") or args.get("dossierId")
    route = {"dossier": did, "branch": args.get("branchId")} if did else {}
    title = "角色档案"
    if name == "md_protagonist":
        pid = result.get("protagonistId") or args.get("protagonistId")
        route = {"view": "protagonist", "protagonist": pid if action != "delete" else None}
        title = "主控档案"
        if "opening_archive" in action:
            route = {"view": "protagonist", "section": "archive"}
            title = "通用开局模组"
        elif action.startswith(("rumor_", "decision_", "discussion_")):
            route["tab"] = "rumors"
            title = "风闻与决策"
        elif action.startswith("plan_"):
            route["tab"] = "build"
        elif action in {"import_partner", "remove_partner"}:
            route["tab"] = "opening"
    elif name == "md_preferences":
        if action == "source_exception":
            ref = args.get("sourceRef") or ((result.get("board") or {}).get("sourceRef") if isinstance(result, dict) else None)
            if ref:
                route, title = {"sourceRef": ref, "tab": "combat"}, "战斗构筑"
            else:
                route, title = {"view": "preferences", "tab": "rules"}, "创作准则"
        else:
            route, title = {"view": "preferences", "tab": "memory" if action in
                            {"oc_library", "oc_compare", "upsert_motif", "delete_motif", "tag_character_motifs"} else "rules"}, "创作准则"
    elif name == "md_lineage":
        title = (
            "双角对比" if action == "compare"
            else "版本与演化" if action == "evolution_compare"
            else "角色档案" if action in {"fork", "drawer_to_dossier"} or result.get("saved")
            else "角色谱系与灵感抽屉"
        )
    elif name == "md_era_legacy":
        title = "后世编年"
    elif name == "md_workshop_pack":
        title = (
            "工坊更新对比" if action.startswith("update_")
            else "扩展工坊" if action.startswith(("draft_", "installed_"))
            else "工坊工具"
        )
    elif name == "md_tier_benchmark":
        title = "试金石图鉴"
    elif name == "md_battle_report":
        route, title = {"view": "report", "sheet": result.get("reportKey")}, "战报展板"
    elif name == "md_reading_arrangement":
        route = {"sourceRef": args.get("refId")}
        title = "来源阅读版"
    elif name == "md_condensed_arrangement":
        target, _, suffix = args.get("targetKey", "").partition("#")
        scope = dict(parse_qsl(suffix))
        title = "战斗构筑"
        if target.startswith("dossier:") and target.count(":") == 2:
            _, dossier, branch = target.split(":", 2)
            route = {"dossier": dossier, "branch": branch, "tab": "combat"}
        elif target.startswith("sheet:"):
            sheet = target.removeprefix("sheet:")
            route = {"view": "build", **({"sample": 1} if sheet == "sample" else {"sheet": sheet})}
        elif target.startswith("protagonist:"):
            route = {"view": "protagonist", "protagonist": target.removeprefix("protagonist:"),
                     "tab": "build", "binding": scope.get("binding")}
        elif target.startswith("tavern-save-"):
            route = {"view": "protagonist", "save": target, "tab": "build"}
        else:
            route = {"sourceRef": target, "tab": "combat", "saveRef": scope.get("save"), "swipe": scope.get("swipe")}
    elif name == "md_rehearsal":
        from src.domain.character.rehearsal import _rehearsal_view_url
        title = "角色试戏房"
        if action in {"session_save", "session_clear"} and result.get("actor") and not result.get("viewURL"):
            result = {**result, "viewURL": _rehearsal_view_url(service, result["actor"])}
        route = {"view": "rehearsal"}
    elif name == "md_dossier_record" or name == "md_dossier_open":
        if action == "delete_dossier":
            route = {"view": "characters"}
    elif name in {"md_ejs_draft", "md_audit_and_export"}:
        route = route or {"view": "workshop"}
        title = "角色档案" if did else "工坊工具"
    elif name == "md_lorebook_sim":
        route = {"view": "lorebook-sim"}
        title = "触发与 Token 透视"
    elif name == "md_consistency_playtest":
        if action.startswith("playtest/"):
            route = {"view": "consistency-lab", "tab": "playtest", **({"ref": args["ref"]} if args.get("ref") else {})}
            title = "事件条件核查与分支试跑"
        elif action.startswith("expansion/"):
            route = {"view": "consistency-lab", "tab": "expansion-matrix"}
            title = "覆写冲突与变量核查"
        else:
            route = {"view": "consistency-lab", "tab": "consistency"}
            title = "全库一致性巡检"
    elif name not in {"md_event_graph"}:
        return result
    destination = result.get("viewURL") or view_url(port=service.port, **route)
    if name == "md_protagonist":
        if action == "spawn_event_dossier":
            destination, title = result["eventViewURL"], "事件档案"
        elif action == "legacy_derive":
            destination, title = result["dossier"]["url"], "角色档案"
        elif action in {"import_partner", "remove_partner"} or action.startswith("plan_"):
            destination = view_url(port=service.port, **route)
    elif name == "md_battle_report" and result.get("reportId") and did:
        destination = view_url(did, port=service.port, branch=args.get("branchId"), battle=result["reportId"])
    return {**result, "viewURL": destination,
            "pageHint": result.get("pageHint") or title}


def call_domain(service, name, args):
    args = normalize_domain_args(name, args)
    action = args["action"]
    if name == "md_tier_benchmark":
        if "branchId" in args and "dossierId" not in args:
            raise ValueError("请选择创作方向所属的角色档案。")
        if did := args.get("dossierId"):
            ref = "dossier:" + did + ":" + args.get("branchId", "main")
            if args.get("sourceRef", ref) != ref:
                raise ValueError("档案与所填角色来源不一致。")
            args["sourceRef"] = ref
        result = tier_benchmark_action(service, args)
        location = {"view": "benchmark-lab", "tier": args.get("tier", (result.get("pin") or {}).get("tier"))}
    elif name == "md_era_legacy":
        result = era_legacy_action(service, args)
        cid = args.get("chronicle_id")
        if action in {"save", "get"} or action == "extract" and args.get("persist"):
            cid = result["project"]["chronicle_id"]
        location = {"view": "era-legacy", "id": None if action == "delete" else cid}
    elif name == "md_workshop_pack":
        result = workshop_pack_action(service, args)
        if action == "draft_compile":
            file = result["_download"]
            result = {"worldbook": json.loads(file["bytes"]), "filename": file["filename"]}
        elif action in {"submission_export", "submission_cover"}:
            file = result["_download"]
            raw = file["bytes"]
            if action == "submission_export" and args.get("format") == "worldbook_json":
                result = {"filename": file["filename"], "mime": file["mime"], "worldbook_json": json.loads(raw)}
            elif str(file.get("mime", "")).startswith("text/"):
                result = {"filename": file["filename"], "mime": file["mime"], "content": raw.decode("utf-8")}
            else:
                result = {"filename": file["filename"], "mime": file["mime"], "size": len(raw),
                          "contentBase64": base64.b64encode(raw).decode("ascii")}
        if action.startswith("draft_"):
            if action in {"draft_list", "draft_delete"}:
                location = {"view": "expansions"}
            else:
                draft_id = (
                    (result.get("id") or result.get("draftId") or (result.get("draft") or {}).get("id"))
                    if isinstance(result, dict) else None
                ) or args.get("id")
                location = {"view": "expansions", **({"draft": draft_id} if draft_id else {})}
        elif action == "installed_get":
            pack_id = (result.get("packId") if isinstance(result, dict) else None) or args.get("packId") or args.get("id")
            location = {"view": "expansions", **({"packId": pack_id} if pack_id else {})}
        elif action == "installed_list":
            location = {"view": "expansions"}
        elif action.startswith("update_"):
            location = {"view": "workshop", "tab": "updates"}
        elif action.startswith("guardrail_"):
            location = {"view": "workshop", "tab": "guardrail"}
        elif action in {"catalog", "entry"}:
            location = {"view": "workshop"}
        elif action in {"submission_draft_save", "submission_draft_get"} and isinstance(result, dict) and result.get("id"):
            location = {"view": "workshop", "tab": "submission", "draft": result["id"]}
        else:
            location = {"view": "workshop", "tab": "submission"}
    else:
        if action == "fork":
            if "source" not in args and "node" not in args and (args.get("dossierId") or args.get("sourceRef")):
                args = {
                    **args,
                    "source": {k: args[k] for k in ("dossierId", "branchId", "versionId", "sourceRef") if args.get(k)},
                }
            elif args.get("versionId") or args.get("branchId"):
                target_key = "source" if isinstance(args.get("source"), dict) else (
                    "node" if isinstance(args.get("node"), dict) else None
                )
                if target_key:
                    merged = dict(args[target_key])
                    for k in ("branchId", "versionId"):
                        if args.get(k) and k not in merged:
                            merged[k] = args[k]
                    args = {**args, target_key: merged}
        elif action == "milestone" and "node" not in args and args.get("dossierId") and (args.get("branchId") or args.get("versionId")):
            args = {
                **args,
                "node": {k: args[k] for k in ("dossierId", "branchId", "versionId") if args.get(k)},
            }
        result = lineage_action(service, args)
        if action == "compare":
            location = {"view": "build", "compare": 1,
                        "left": _compare_ref(result["left"]), "right": _compare_ref(result["right"])}
        elif action == "evolution_compare":
            did = args.get("dossierId") or (result.get("right") or {}).get("dossierId") or (result.get("left") or {}).get("dossierId")
            location = {"dossier": did, "tab": "evolution"} if did else {"view": "lineage", "tab": "drawer"}
        elif action == "drawer_to_dossier":
            location = {"dossier": result["dossierId"], **({"tab": "combat"} if result.get("targetTab") == "combat" else {})}
        elif action == "fork":
            location = {"dossier": result["dossierId"]}
        elif action == "borrow_confirm" and result.get("saved"):
            location = {"dossier": result["saved"]["dossierId"], "branch": result["saved"]["branchId"]}
        elif action in {"tree", "milestone"}:
            did = (
                args.get("dossierId")
                or (result.get("dossierId") if isinstance(result, dict) else None)
                or ((result.get("node") or {}).get("dossierId") if isinstance(result, dict) else None)
            )
            if did:
                location = {"dossier": did, "tab": "evolution"}
            else:
                location = {"view": "lineage", "tab": "tree", "node": (result.get("node") or {}).get("id")}
        else:
            location = {"view": "lineage", "tab": "drawer"}
    return {"viewURL": view_url(port=service.port, **location), **result}
