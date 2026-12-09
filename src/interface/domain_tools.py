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
    extra_fields = sorted(set(args) - allowed.get(page, set()) - {"pageView", "tab"})
    if extra_fields:
        allowed_list = sorted(allowed.get(page, set()) | {"pageView", "tab"})
        raise ValueError(
            f"分区 pageView={page} 不支持参数：{', '.join(extra_fields)}；"
            f"该分区仅允许参数：{'、'.join(allowed_list)}。"
        )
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
    "action": _text("", "roster", "reports", "pin", "unpin"),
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
    "entry": _OBJ, "edits": _ROWS, "group": _STRING, "title": _STRING, "entries": _ROWS, "groups": _WORDS, "entryGroups": _OBJ, "expectedRevision": _REV,
    "disable_targets": {"anyOf": [_STRING, _WORDS]}, "replace_targets": {"anyOf": [_STRING, _WORDS]},
    "meta": _OBJ, "payload": _OBJ, "preserve_directory": _BOOL, "allow_candlc_override": _BOOL, "amend": _BOOL,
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
    "md_tier_benchmark": ("1–6阶战力试金石：查只读面板参照、历史对标战报与钉选参照。", _BENCHMARK),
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
    "md_consistency_playtest": {"consistency/scan", "expansion/matrix", "playtest/analyze"},
    "md_workshop_pack": {
        "guardrail_batch",
        "installed_list", "catalog", "installed_get",
        "draft_get", "draft_save", "draft_entry_upsert", "draft_entry_delete", "draft_rollback",
    },
    "md_lineage": {"compare", "tree"},
    "md_tier_benchmark": {"roster"},
    "md_era_legacy": {"extract", "catalog", "get", "save", "audit-sim", "compile"},
    "md_protagonist": {
        # Read actions
        "list", "open_tavern_save", "open", "growth_view", "tavern_saves", "official_openings",
        # Write / snapshot actions
        "create", "update", "delete", "rollback", "delete_version", "version_snapshot",
        "adopt_tavern_save", "import_partner", "remove_partner",
        "save_to_opening_archive", "apply_opening_archive", "delete_opening_archive",
        "spawn_event_dossier", "set_portrait",
        "rumor_set_state", "rumor_upsert", "rumor_delete",
        "decision_upsert", "decision_delete",
        "discussion_import", "save_bind", "save_sync", "plan_save", "plan_delete",
        "legacy_derive",
    },
}


def _pick(row, fields):
    return {key: row[key] for key in fields.split() if key in row} if isinstance(row, dict) else {}


def _cards(rows, fields):
    return [_pick(row, fields) for row in (rows or ()) if isinstance(row, dict)]


def _trunc(value, limit):
    if not isinstance(value, str):
        return ""
    return value if len(value) <= limit else value[:limit] + "…"


def _item_names(rows, limit=30):
    names = []
    for row in (rows or ()):
        if isinstance(row, str) and row.strip():
            names.append(row.strip())
        elif isinstance(row, dict):
            label = str(row.get("name") or row.get("title") or "").strip()
            if label:
                quality = str(row.get("quality") or "").strip()
                names.append(f"{label}({quality})" if quality else label)
        if len(names) >= limit:
            break
    return names


def _compact_health(health):
    if not isinstance(health, dict):
        return {}
    out = _pick(
        health,
        "level status ok blocked errors warnings exempted red yellow green info infos "
        "errorCount warningCount totalCount redCount yellowCount total totalTokens entryCount counts",
    )
    raw_summary = health.get("summary")
    if isinstance(raw_summary, dict):
        out["summary"] = _pick(raw_summary, "level status errors warnings exempted infos red yellow green total")
    findings = health.get("findings")
    if isinstance(findings, list):
        non_green = [
            f for f in findings
            if isinstance(f, dict) and str(f.get("level") or f.get("severity") or "").lower() not in {"green", "info", "ok"}
        ]
        out["findingCount"] = len(findings)
        if non_green:
            out["findings"] = [
                {
                    **_pick(f, "rule_id code level severity category title"),
                    **({"reason": _trunc(f.get("reason") or f.get("message") or "", 120)}
                       if (f.get("reason") or f.get("message")) else {}),
                }
                for f in non_green[:10]
            ]
    return out


def _compact_compliance(compliance):
    if not isinstance(compliance, dict):
        return {}
    out = _pick(compliance, "level status counts summary")
    cards = compliance.get("cards")
    if isinstance(cards, list):
        out["cardCount"] = len(cards)
        issues = []
        for card in cards:
            if not isinstance(card, dict):
                continue
            card_name = str(card.get("name") or card.get("kind") or "")
            for finding in (card.get("findings") or ()):
                if not isinstance(finding, dict):
                    continue
                lvl = str(finding.get("level") or "").lower()
                if lvl in {"red", "yellow", "exempted"}:
                    issues.append({
                        "card": card_name,
                        **_pick(finding, "rule_id level"),
                        "reason": _trunc(str(finding.get("reason") or ""), 100),
                    })
                    if len(issues) >= 12:
                        break
            if len(issues) >= 12:
                break
        if issues:
            out["issues"] = issues
    return out


def _compact_modeling_audit(audit, *, include_items=False):
    if not isinstance(audit, dict):
        return {}
    out = _pick(
        audit,
        "total full partial unmodeled activeTotal activeFull activePartial activeUnmodeled "
        "effectiveRatio lowCoverage coverageNotice ascensionFull ascensionSkipped "
        "agentCustomModeled hookActive",
    )
    if include_items:
        unmodeled = audit.get("unmodeledItems")
        if isinstance(unmodeled, list) and unmodeled:
            out["unmodeledItems"] = [
                (
                    {**_pick(row, "name kind"), "reason": _trunc(str(row.get("reason") or ""), 80)}
                    if isinstance(row, dict) else str(row)
                )
                for row in unmodeled[:10]
            ]
    return out


def _workshop_entry_index(row, *, include_keys=True, entry_groups=None):
    if not isinstance(row, dict):
        return {}
    uid = row.get("uid")
    content = row.get("content")
    item = {
        "uid": uid,
        "comment": str(row.get("comment") or row.get("title") or row.get("name") or ""),
        "enabled": not bool(row.get("disable")),
        "constant": bool(row.get("constant")),
        "length": len(content) if isinstance(content, str) else int(row.get("contentLength") or 0),
    }
    if "estimatedTokens" in row:
        item["tokens"] = row["estimatedTokens"]
    elif "tokens" in row:
        item["tokens"] = row["tokens"]
    if include_keys:
        keys = row.get("keys") if "keys" in row else row.get("key")
        if isinstance(keys, list):
            item["keys"] = keys[:12]
        sec = row.get("keysecondary")
        if isinstance(sec, list) and sec:
            item["keysecondary"] = sec[:8]
    else:
        keys = row.get("keys") if "keys" in row else row.get("key")
        if isinstance(keys, list):
            item["keysCount"] = len(keys)
    for k in ("order", "category", "linkMode", "linkedDossierId"):
        if row.get(k) not in (None, ""):
            item[k] = row[k]
    if isinstance(entry_groups, dict) and uid is not None and str(uid) in entry_groups:
        item["group"] = entry_groups[str(uid)]
    return item


def _summarize_protagonist(action, args, result, summary):
    if action == "list":
        summary["stats"] = result.get("stats")
        fields = "name protagonist_id save_id chat_file level life_tier status revision updated_at viewURL"
        for key in ("protagonists", "tavernSaves"):
            summary[key] = _cards(result.get(key), fields)
        return summary

    if action == "tavern_saves":
        raw_saves = [row for row in (result.get("tavernSaves") or []) if isinstance(row, dict)]
        query = str(args.get("query") or "").strip().casefold()
        if query:
            filtered = [
                row for row in raw_saves
                if query in " ".join(
                    str(row.get(k) or "") for k in ("name", "save_id", "chat_file", "current_location", "identity", "race")
                ).casefold()
            ]
        else:
            filtered = raw_saves
        summary["totalCount"] = len(raw_saves)
        if query:
            summary["query"] = args.get("query")
            summary["matchedCount"] = len(filtered)
        summary["tavernSaves"] = _cards(
            filtered,
            "save_id name chat_file level life_tier race current_location world_time destiny_points updated_at viewURL",
        )
        persona = result.get("tavernPersona")
        if isinstance(persona, dict):
            summary["tavernPersona"] = {
                **_pick(persona, "name source"),
                **({"descriptionPreview": _trunc(persona.get("description") or "", 140)}
                   if persona.get("description") else {}),
            }
        return summary

    if action == "official_openings":
        rows = [row for row in (result.get("backgrounds") or []) if isinstance(row, dict)]
        summary["total"] = result.get("total", len(rows))
        summary["filteredCount"] = len(rows)
        if isinstance(result.get("categories"), list):
            summary["categories"] = result["categories"]
        cards = []
        for row in rows[:20]:
            card = {k: row[k] for k in ("name", "category", "requiredRace", "requiredLocation") if row.get(k)}
            if isinstance(row.get("eventSupport"), dict) and row["eventSupport"].get("status"):
                card["eventSupport"] = row["eventSupport"]["status"]
            if row.get("description"):
                card["descriptionPreview"] = _trunc(row["description"], 45)
            cards.append(card)
        summary["backgrounds"] = cards
        return summary

    if action == "open_tavern_save":
        save = result.get("tavernSave") if isinstance(result.get("tavernSave"), dict) else {}
        slim_save = _pick(
            save,
            "save_id name race life_tier level life_tier_label identity current_location "
            "start_location world_time chat_file destiny_points opening_title relations_count updated_at viewURL",
        )
        for field, lim in (
            ("appearance", 220),
            ("reputation", 180),
            ("opening_context", 180),
            ("opening_greeting", 180),
            ("important_dates", 160),
        ):
            if isinstance(save.get(field), str) and save[field].strip():
                slim_save[field] = _trunc(save[field].strip(), lim)
        for list_key in ("identities", "professions"):
            if isinstance(save.get(list_key), list):
                slim_save[list_key] = _item_names(save[list_key], limit=12)
        if isinstance(save.get("attributes"), dict):
            slim_save["attributes"] = save["attributes"]
        if isinstance(save.get("resources"), dict):
            slim_save["resources"] = {
                rk: save["resources"][rk] for rk in ("hp", "mp", "sp") if rk in save["resources"]
            }
        counts = dict(save.get("summary_counts") or {}) if isinstance(save.get("summary_counts"), dict) else {}
        for ck in ("skills", "equipment", "backpack", "assets"):
            if ck not in counts and isinstance(save.get(ck), list):
                counts[ck] = len(save[ck])
        if isinstance(save.get("relations_preview"), list):
            counts.setdefault("relations", len(save["relations_preview"]))
        slim_save["counts"] = counts
        if isinstance(save.get("skills"), list):
            slim_save["skillNames"] = _item_names(save["skills"], limit=30)
        if isinstance(save.get("equipment"), list):
            slim_save["equipmentNames"] = _item_names(save["equipment"], limit=20)
        if isinstance(save.get("assets"), list):
            slim_save["assetNames"] = _item_names(save["assets"], limit=15)
        if isinstance(save.get("backpack"), list):
            slim_save["backpackNames"] = _item_names(save["backpack"], limit=15)
        if isinstance(save.get("relations_preview"), list):
            slim_save["relationsPreview"] = _cards(save["relations_preview"][:15], "name relation affinity status")
        summary["tavernSave"] = slim_save
        if result.get("linkedProtagonistId"):
            summary["linkedProtagonistId"] = result["linkedProtagonistId"]
        if isinstance(result.get("healthSummary"), dict):
            summary["healthSummary"] = _compact_health(result["healthSummary"])
        if isinstance(result.get("compliance"), dict):
            summary["complianceSummary"] = _compact_compliance(result["compliance"])
        return summary

    if action == "open":
        pro = result.get("protagonist") if isinstance(result.get("protagonist"), dict) else {}
        persona = pro.get("persona") if isinstance(pro.get("persona"), dict) else {}
        opening = pro.get("opening") if isinstance(pro.get("opening"), dict) else {}
        cs = pro.get("custom_start") if isinstance(pro.get("custom_start"), dict) else {}
        slim_pro = _pick(pro, "protagonist_id name epithet status revision life_tier version_label updated_at")
        slim_pro["level"] = cs.get("level")
        slim_pro["persona"] = {
            **_pick(persona, "gender age race visible_identities hidden_identities careers"),
            **({"appearance": _trunc(persona.get("appearance") or "", 180)} if persona.get("appearance") else {}),
            **({"personality_core": _trunc(persona.get("personality_core") or "", 260)} if persona.get("personality_core") else {}),
            **({"speech_style": _trunc(persona.get("speech_style") or "", 180)} if persona.get("speech_style") else {}),
            **({"combat_temperament": _trunc(persona.get("combat_temperament") or "", 140)} if persona.get("combat_temperament") else {}),
            "continueAnchors": [
                _trunc(a if isinstance(a, str) else str(a.get("text") or ""), 80)
                for a in (persona.get("continue_anchors") or [])[:5]
                if isinstance(a, (str, dict))
            ],
            "forbiddenOocCount": len(persona.get("forbidden_ooc") or []),
        }
        slim_pro["opening"] = {
            **_pick(opening, "title origin_mode base_official_name base_archive_id linked_event_dossier_id archived_opening_id"),
            "greetingLength": len(opening.get("greeting_text") or ""),
            **({"greetingPreview": _trunc(opening.get("greeting_text") or "", 260)} if opening.get("greeting_text") else {}),
            **({"companionHooksPreview": _trunc(opening.get("companion_hooks") or "", 160)} if opening.get("companion_hooks") else {}),
            "arcBeats": _cards((opening.get("arc_beats") or [])[:12], "id stage title"),
        }
        slim_pro["customStart"] = {
            **_pick(cs, "start_location level talent_level attribute_source attributes base_points attribute_points reincarnation_points destiny_points money"),
            "counts": {
                k: len(cs.get(k) or [])
                for k in ("skills", "equipments", "items", "assets", "ascensions", "partners")
            },
            "partners": _cards((cs.get("partners") or [])[:16], "name relation visibility is_contract"),
            "skillNames": _item_names(cs.get("skills"), limit=24),
            "equipmentNames": _item_names(cs.get("equipments"), limit=16),
            "ascensionNames": _item_names(cs.get("ascensions"), limit=12),
            "assetNames": _item_names(cs.get("assets"), limit=12),
        }
        rumors = pro.get("rumor_pool") or []
        decisions = pro.get("decision_ledger") or []
        bindings = pro.get("save_bindings") or []
        plans = pro.get("build_plans") or []
        slim_pro["counts"] = {
            "causalWeb": len(pro.get("causal_web") or []),
            "rumors": len(rumors),
            "decisions": len(decisions),
            "saveBindings": len(bindings),
            "buildPlans": len(plans),
            "versions": len(pro.get("versions") or []),
        }
        if rumors:
            slim_pro["rumors"] = _cards(rumors[:12], "id title state visibility")
        if decisions:
            slim_pro["decisions"] = _cards(decisions[:12], "id topic status")
        if bindings:
            slim_pro["saveBindings"] = _cards(bindings[:8], "save_id name level life_tier world_time")
        if plans:
            slim_pro["buildPlans"] = _cards(plans[:8], "id title save_id")
        summary["protagonist"] = slim_pro
        if isinstance(result.get("linkedEvent"), dict):
            summary["linkedEvent"] = result["linkedEvent"]
        if isinstance(result.get("relations_preview"), list):
            summary["relationsCount"] = len(result["relations_preview"])
            summary["relationsPreview"] = _cards(result["relations_preview"][:12], "name relation affinity status")
        health = result.get("healthSummary") or result.get("audit")
        if isinstance(health, dict):
            summary["auditSummary"] = _compact_health(health)
        return summary

    if action == "growth_view":
        growth = result.get("growth") if isinstance(result.get("growth"), dict) else result
        summary.update(_pick(result, "protagonistId revision"))
        summary["current_save_id"] = growth.get("current_save_id", "")
        summary["bindings"] = _cards(
            growth.get("bindings"),
            "save_id name level life_tier world_time current_location snapshot_count available",
        )
        summary["availableSavesCount"] = len(growth.get("available_saves") or [])
        summary["plans"] = _cards(growth.get("plans"), "id title save_id")
        board = growth.get("board") if isinstance(growth.get("board"), dict) else {}
        summary["boardPlans"] = [
            {
                **_pick(plan, "name level lifeTier attributes resources"),
                "counts": {
                    k: len(plan.get(k) or [])
                    for k in ("skills", "equipment", "ascensions")
                },
            }
            for plan in (board.get("plans") or [])[:8]
            if isinstance(plan, dict)
        ]
        if isinstance(growth.get("current_counts"), dict):
            summary["current_counts"] = growth["current_counts"]
        if isinstance(growth.get("compliance"), dict):
            summary["complianceSummary"] = _compact_compliance(growth["compliance"])
        diffs = growth.get("diffs") if isinstance(growth.get("diffs"), list) else []
        summary["diffsCount"] = len(diffs)
        return summary

    # Write & snapshot actions: lightweight <= 2 KB confirmation receipt
    record = (
        result.get("protagonist") if isinstance(result.get("protagonist"), dict)
        else result.get("record") if isinstance(result.get("record"), dict)
        else {}
    )
    pid = result.get("protagonistId") or record.get("protagonist_id") or args.get("protagonistId")
    rev = result.get("revision") if result.get("revision") is not None else record.get("revision")
    summary["action"] = action
    if pid:
        summary["protagonistId"] = pid
    if rev is not None:
        summary["revision"] = rev
    if record.get("name"):
        summary["name"] = record["name"]
    if isinstance(result.get("editReceipts"), list) and result["editReceipts"]:
        summary["editReceipts"] = result["editReceipts"]

    health = result.get("healthSummary") or result.get("audit")
    if isinstance(health, dict):
        hc = _compact_health(health)
        if hc:
            summary["healthCounts"] = {k: hc[k] for k in ("level", "status", "errors", "warnings", "counts", "findingCount") if k in hc}

    if action == "version_snapshot":
        snap = result.get("snapshot") if isinstance(result.get("snapshot"), dict) else {}
        summary.update(_pick(result, "versionId version_id version_label created_at reason"))
        if snap:
            cs = snap.get("custom_start") if isinstance(snap.get("custom_start"), dict) else {}
            op = snap.get("opening") if isinstance(snap.get("opening"), dict) else {}
            summary["snapshotSummary"] = {
                **_pick(snap, "name epithet status life_tier revision"),
                "level": cs.get("level"),
                "greetingLength": len(op.get("greeting_text") or ""),
                "counts": {k: len(cs.get(k) or []) for k in ("skills", "equipments", "partners", "ascensions")},
            }
        return summary

    if action == "delete":
        summary.update(_pick(result, "deleted file"))
        return summary

    if action in {"rollback", "delete_version"}:
        if args.get("versionId"):
            summary["versionId"] = args["versionId"]
        if isinstance(record.get("versions"), list):
            summary["versionCount"] = len(record["versions"])
        return summary

    if action == "adopt_tavern_save":
        summary.update(_pick(result, "adoptedFromSaveId"))
        return summary

    if action == "import_partner":
        partner = result.get("importedPartner")
        if isinstance(partner, dict):
            summary["importedPartner"] = _pick(partner, "name relation visibility is_contract source_ref")
        summary["partnerCount"] = len(((record.get("custom_start") or {}).get("partners") or []))
        return summary

    if action == "remove_partner":
        summary.update(_pick(result, "removedPartner"))
        summary["partnerCount"] = len(((record.get("custom_start") or {}).get("partners") or []))
        return summary

    if action == "save_to_opening_archive":
        opening = result.get("opening") if isinstance(result.get("opening"), dict) else {}
        if opening.get("opening_id"):
            summary["openingId"] = opening["opening_id"]
            summary["opening"] = _pick(opening, "opening_id title category origin_mode anonymized")
        summary["archiveCount"] = len(result.get("items") or [])
        return summary

    if action == "apply_opening_archive":
        applied = result.get("appliedOpening") if isinstance(result.get("appliedOpening"), dict) else {}
        if applied.get("opening_id"):
            summary["openingId"] = applied["opening_id"]
            summary["appliedTitle"] = applied.get("title") or ""
        return summary

    if action == "delete_opening_archive":
        summary.update(_pick(result, "deleted"))
        summary["archiveCount"] = len(result.get("items") or [])
        return summary

    if action == "spawn_event_dossier":
        summary.update(_pick(result, "eventDossierId eventViewURL dossierId"))
        if not summary.get("eventDossierId") and isinstance(result.get("dossier"), dict):
            summary["eventDossierId"] = result["dossier"].get("dossier_id")
        return summary

    if action == "set_portrait":
        asset = result.get("asset")
        if isinstance(asset, dict):
            summary["asset"] = _pick(asset, "filename title url")
        portrait = record.get("portrait") if isinstance(record.get("portrait"), dict) else {}
        if portrait.get("mode"):
            summary["portraitMode"] = portrait["mode"]
        return summary

    if action in {"rumor_set_state", "rumor_upsert", "rumor_delete"}:
        args_data = args.get("data") if isinstance(args.get("data"), dict) else {}
        rumor_id = (
            result.get("rumorId")
            or args.get("rumorId")
            or args_data.get("rumorId")
            or args_data.get("rumor_id")
        )
        if rumor_id:
            summary["rumorId"] = rumor_id
        state_val = result.get("state") or args.get("state") or args_data.get("state")
        if action == "rumor_set_state" and state_val:
            summary["state"] = state_val
        summary["count"] = len(record.get("rumor_pool") or [])
        summary["detailHint"] = "用 md_protagonist 的 open 读取更新后的主控。"
        return summary

    if action in {"decision_upsert", "decision_delete"}:
        decision_id = result.get("decisionId") or args.get("decisionId")
        if decision_id:
            summary["decisionId"] = decision_id
        summary["count"] = len(record.get("decision_ledger") or [])
        summary["detailHint"] = "用 md_protagonist 的 open 读取更新后的主控。"
        return summary

    if action == "discussion_import":
        summary.update(_pick(result, "imported importedCount importedIds skippedCount"))
        summary["decisionCount"] = len(record.get("decision_ledger") or [])
        summary["rumorCount"] = len(record.get("rumor_pool") or [])
        return summary

    if action in {"save_bind", "save_sync"}:
        growth = result.get("growth") if isinstance(result.get("growth"), dict) else {}
        if args.get("saveId"):
            summary["saveId"] = args["saveId"]
        if growth.get("current_save_id"):
            summary["currentSaveId"] = growth["current_save_id"]
        summary["bindingCount"] = len(record.get("save_bindings") or [])
        return summary

    if action in {"plan_save", "plan_delete"}:
        plans = record.get("build_plans") or []
        plan_id = args.get("planId") or (plans[-1].get("id") if action == "plan_save" and plans and isinstance(plans[-1], dict) else None)
        if plan_id:
            summary["planId"] = plan_id
        if args.get("title"):
            summary["title"] = args["title"]
        summary["planCount"] = len(plans)
        return summary

    if action == "legacy_derive":
        dossier = result.get("dossier") if isinstance(result.get("dossier"), dict) else {}
        if dossier:
            summary["dossier"] = _pick(dossier, "dossier_id name url")
            if dossier.get("dossier_id"):
                summary["dossierId"] = dossier["dossier_id"]
        summary.update(_pick(result, "kind snapshotId"))
        summary["snapshotCount"] = len(record.get("legacy_snapshots") or [])
        return summary

    # create / update
    if record:
        summary.update(_pick(record, "status life_tier version_label"))
        cs = record.get("custom_start") if isinstance(record.get("custom_start"), dict) else {}
        if cs.get("level") is not None:
            summary["level"] = cs["level"]
    return summary


def _summarize_workshop(action, args, result, summary):
    if action == "guardrail_batch":
        summary.update(_pick(result, "scope summary"))
        summary["results"] = [
            {**_pick(row, "title sourceRef dossierId branchId"), "summary": row["summary"]}
            for row in (result.get("results") or [])
            if isinstance(row, dict) and (row.get("summary") or {}).get("level") != "green"
        ]
        return summary

    if action == "installed_list":
        summary.update(_pick(result, "includeOfficialEmbedded summary"))
        packs = [p for p in (result.get("packs") or []) if isinstance(p, dict)]
        summary["totalPacks"] = len(packs)
        summary["packs"] = [
            {
                **_pick(p, "packId title originKind entryCount enabledCount disabledCount"),
                **({"isMicro": True} if p.get("isMicro") else {}),
            }
            for p in packs[:40]
        ]
        scanned = result.get("scannedBooks")
        if isinstance(scanned, list):
            summary["scannedBookCount"] = len(scanned)
        return summary

    if action == "catalog":
        installed = [row for row in (result.get("installed") or []) if isinstance(row, dict)]
        dossiers = [row for row in (result.get("dossiers") or []) if isinstance(row, dict)]
        summary["counts"] = {"installed": len(installed), "dossiers": len(dossiers)}
        summary["installed"] = _cards(installed[:36], "sourceRef title kind")
        summary["dossiers"] = _cards(dossiers[:36], "dossierId branchId title kind branchName")
        return summary

    if action == "installed_get":
        summary.update(_pick(
            result,
            "packId title originKind originLabel groupType books bookRoles entryCount "
            "enabledCount disabledCount isMicro microCategory relatedCharacterCount relatedEventCount",
        ))
        entries = result.get("entries") or []
        summary["entries"] = [_workshop_entry_index(row, include_keys=True) for row in entries if isinstance(row, dict)]
        if isinstance(result.get("healthSummary"), dict):
            summary["healthSummary"] = _compact_health(result["healthSummary"])
        for rel_key in ("relatedCharacters", "relatedEvents"):
            if isinstance(result.get(rel_key), list):
                summary[rel_key] = _cards(result[rel_key][:16], "name title sourceRef dossierId kind")
        return summary

    if action == "draft_get":
        summary.update(_pick(
            result,
            "id name type summary region_name era_name revision activeRevision latestRevision "
            "groups disable_targets replace_targets updated_at",
        ))
        entries = result.get("entries") or []
        entry_groups = result.get("entryGroups") if isinstance(result.get("entryGroups"), dict) else {}
        summary["entryCount"] = len(entries)
        summary["entries"] = [
            _workshop_entry_index(row, include_keys=True, entry_groups=entry_groups)
            for row in entries if isinstance(row, dict)
        ]
        if isinstance(result.get("healthSummary"), dict):
            summary["healthSummary"] = _compact_health(result["healthSummary"])
        linked = result.get("linkedStatus")
        if isinstance(linked, dict):
            summary["linkedStatus"] = _pick(linked, "total linkedCount staleCount syncedCount staleUids")
        history = result.get("history")
        if isinstance(history, list):
            summary["historyCount"] = len(history)
            summary["history"] = _cards(history[:6], "revision summary changeSummary created_at updated_at")
        return summary

    # draft_save / draft_entry_upsert / draft_entry_delete / draft_rollback
    summary["action"] = action
    summary.update(_pick(result, "id name revision activeRevision latestRevision changedUid editReceipts lastChangeSummary rolledBackFrom rolledBackTo"))
    if action == "draft_entry_delete" and args.get("uid") is not None:
        summary["deletedUid"] = args["uid"]
    if action == "draft_rollback" and args.get("targetRevision") is not None:
        summary["targetRevision"] = args["targetRevision"]
    history = result.get("history")
    if isinstance(history, list) and history and isinstance(history[0], dict):
        change = history[0].get("summary") or history[0].get("changeSummary")
        if change:
            summary["changeSummary"] = change
    if isinstance(result.get("healthSummary"), dict):
        hc = _compact_health(result["healthSummary"])
        if hc:
            summary["healthSummary"] = hc
            summary["healthCounts"] = {k: hc[k] for k in ("level", "status", "errors", "warnings", "totalTokens", "findingCount") if k in hc}
    entries = result.get("entries") or []
    entry_groups = result.get("entryGroups") if isinstance(result.get("entryGroups"), dict) else {}
    summary["entryCount"] = len(entries)
    summary["entries"] = [
        _workshop_entry_index(row, include_keys=False, entry_groups=entry_groups)
        for row in entries if isinstance(row, dict)
    ]
    return summary


def _summarize_era_legacy(action, args, result, summary):
    if action == "catalog":
        for key in ("chronicles", "saves", "protagonists", "events"):
            summary[key] = _cards(
                result.get(key, []),
                "id uid name title chronicle_id save_id protagonist_id revision chat_file is_primary world_time",
            )
        summary["factionCount"] = len(result.get("factions", []))
        return summary

    if action == "extract":
        project = result["project"]
        summary["project"] = {
            **_pick(project, "chronicle_id title revision summary era_name current_year"),
            "summaryOnly": True,
            "generations": _cards(project.get("generations"), "gen_index protagonist_name headline deeds_summary source_save_id source_time"),
            "counts": {key: len(project.get(key) or ()) for key in ("generations", "entries", "event_disables")},
        }
        summary.update(_pick(result, "token_summary"))
        return summary

    if action == "get":
        project = result.get("project") if isinstance(result.get("project"), dict) else {}
        audit = result.get("audit") if isinstance(result.get("audit"), dict) else {}
        entries = project.get("entries") or audit.get("entries") or []
        summary["project"] = {
            **_pick(project, "chronicle_id title revision era_name current_year opening_time_text include_control_entry summary updated_at"),
            "summaryOnly": True,
            "counts": {
                key: len(project.get(key) or ())
                for key in ("generations", "entries", "event_disables", "tracked_targets")
            },
        }
        summary["generations"] = [
            {
                **_pick(g, "gen_index protagonist_name fate_mode headline source_save_id source_time"),
                **({"deeds_summary": _trunc(g.get("deeds_summary") or "", 140)} if g.get("deeds_summary") else {}),
            }
            for g in (project.get("generations") or []) if isinstance(g, dict)
        ]
        summary["entries"] = [
            {
                **_pick(e, "entry_id title layer generation_index enabled constant selective override_mode tokens"),
                "keys": (e.get("key") or [])[:10] if isinstance(e.get("key"), list) else [],
                "contentLength": len(e.get("content") or "") if isinstance(e.get("content"), str) else 0,
                **({"contentPreview": _trunc(e.get("content") or "", 140)} if isinstance(e.get("content"), str) and e["content"] else {}),
            }
            for e in entries if isinstance(e, dict)
        ]
        disables = project.get("event_disables") or []
        if disables:
            summary["eventDisables"] = _cards(disables[:24], "source_book uid comment enabled override_mode entry_id")
        summary.update(_pick(result, "token_summary"))
        if audit:
            findings = audit.get("findings") or []
            summary["auditSummary"] = {
                **_pick(audit, "full_audit ok blocked checks control_preview omitted_directives"),
                "findingCount": len(findings),
                "findings": _cards(findings[:16], "code level title message entry_id"),
                "pendingEventDisablesCount": len(audit.get("pending_event_disables") or []),
            }
        return summary

    if action == "save":
        project = result.get("project") if isinstance(result.get("project"), dict) else {}
        audit = result.get("audit") if isinstance(result.get("audit"), dict) else {}
        entries = project.get("entries") or []
        summary.update(_pick(project, "chronicle_id title revision"))
        summary["counts"] = {key: len(project.get(key) or ()) for key in ("generations", "entries", "event_disables")}
        summary.update(_pick(result, "token_summary editReceipts"))
        if audit:
            findings = audit.get("findings") or []
            summary["auditSummary"] = {
                **_pick(audit, "ok blocked"),
                "findingCount": len(findings),
                "redCount": sum(1 for f in findings if isinstance(f, dict) and f.get("level") == "red"),
                "yellowCount": sum(1 for f in findings if isinstance(f, dict) and f.get("level") == "yellow"),
            }
        patch_entry = args.get("patch_entry")
        if isinstance(patch_entry, dict) and patch_entry.get("entry_id"):
            eid = patch_entry["entry_id"]
            matched = next((e for e in entries if isinstance(e, dict) and e.get("entry_id") == eid), None)
            if matched:
                summary["changedEntry"] = {
                    **_pick(matched, "entry_id title layer enabled tokens"),
                    "contentLength": len(matched.get("content") or "") if isinstance(matched.get("content"), str) else 0,
                }
        if args.get("delete_entry_id"):
            summary["deletedEntryId"] = args["delete_entry_id"]
        return summary

    if action == "audit-sim":
        summary.update(_pick(result, "full_audit ok blocked token_summary checks control_preview omitted_directives"))
        findings = result.get("findings") or []
        summary["findingCount"] = len(findings)
        summary["findings"] = _cards(findings[:24], "code level title message entry_id")
        summary["entries"] = [
            {
                **_pick(e, "entry_id title layer enabled constant tokens"),
                "contentLength": len(e.get("content") or "") if isinstance(e.get("content"), str) else 0,
            }
            for e in (result.get("entries") or []) if isinstance(e, dict)
        ]
        scenarios = result.get("scenarios") or []
        if scenarios:
            summary["scenarios"] = [
                {
                    **_pick(s, "id title name source passed ok matched"),
                    "triggeredCount": len(s.get("triggered") or s.get("activated") or []),
                }
                for s in scenarios[:16] if isinstance(s, dict)
            ]
        summary["affectedTargetsCount"] = len(result.get("affected_targets") or [])
        summary["pendingEventDisablesCount"] = len(result.get("pending_event_disables") or [])
        return summary

    # compile
    summary.update(_pick(result, "ok filename token_summary omitted_directives ejs_validation"))
    wb_entries = ((result.get("worldbook") or {}).get("entries") or {})
    wb_rows = list(wb_entries.values()) if isinstance(wb_entries, dict) else (wb_entries if isinstance(wb_entries, list) else [])
    summary["worldbookSummary"] = {
        "entryCount": len(wb_rows),
        "entries": [
            {
                **_pick(e, "uid comment disable constant"),
                "keysCount": len(e.get("key") or []) if isinstance(e.get("key"), list) else 0,
                "contentLength": len(e.get("content") or "") if isinstance(e.get("content"), str) else 0,
            }
            for e in wb_rows if isinstance(e, dict)
        ],
    }
    audit = result.get("audit") if isinstance(result.get("audit"), dict) else {}
    if audit:
        findings = audit.get("findings") or []
        summary["auditSummary"] = {
            **_pick(audit, "ok blocked checks"),
            "findingCount": len(findings),
        }
    if isinstance(result.get("mount_checklist_markdown"), str):
        summary["mountChecklistPreview"] = _trunc(result["mount_checklist_markdown"], 700)
    return summary


def summarize(name, args, result):
    """Chat projections only. Full domain objects remain available to the web and detail=full."""
    action = args["action"]
    summary = _pick(result, "viewURL pageHint")

    if name == "md_protagonist":
        return _summarize_protagonist(action, args, result, summary)

    if name == "md_workshop_pack":
        return _summarize_workshop(action, args, result, summary)

    if name == "md_era_legacy":
        return _summarize_era_legacy(action, args, result, summary)

    if name == "md_lorebook_sim":
        if action == "simulate":
            summary.update(_pick(result, "runId summary budget bloatWarnings"))
            for key in ("activated", "droppedByBudget", "inactiveSample"):
                summary[key] = _cards(result[key], "id title sourceName tokens kind reasonCode")
        elif action == "sample-chat":
            summary.update(_pick(result, "saveId messages sampleContext"))
        return summary

    if name == "md_consistency_playtest":
        if action == "consistency/scan":
            entities = result["entities"]
            summary.update(
                counts=result["counts"],
                findings=result["findings"],
                entitySummary=dict(Counter(row["kind"] for row in entities)),
                entities=_cards(entities[:8], "id name kind"),
            )
        elif action == "expansion/matrix":
            summary.update(_pick(result, "hasDrafts recommendedSourceId summary"))
            source = result.get("source")
            if isinstance(source, dict):
                summary["source"] = _pick(source, "id name kind entryCount")
            sources = result.get("sources") or []
            summary["sourceCount"] = len(sources)
            summary["sources"] = _cards(sources[:20], "id name kind entryCount")
            rows = [r for r in (result.get("rows") or []) if isinstance(r, dict)]
            summary["totalRows"] = len(rows)
            non_green = [r for r in rows if r.get("level") != "green"]
            picked = non_green[:24] if non_green else rows[:12]
            summary["rows"] = [
                {
                    **_pick(r, "uid title kind target directive level status"),
                    **({"matches": _cards((r.get("matches") or [])[:4], "book uid title")} if r.get("matches") else {}),
                    **({"conflicts": _cards((r.get("conflicts") or [])[:4], "book uid title reason")} if r.get("conflicts") else {}),
                }
                for r in picked
            ]
        elif action == "playtest/analyze":
            summary.update(_pick(result, "title mode modeLabel eventStructure documentary entryReady entryMissing current history"))
            if isinstance(result.get("branches"), list):
                summary["branches"] = _cards(result["branches"][:20], "id target title available unknown missing")
            if isinstance(result.get("sections"), list) and result["sections"]:
                summary["sectionCount"] = len(result["sections"])
                summary["sections"] = [
                    {
                        **_pick(s, "id title status matched unmatched"),
                        **({"summary": _trunc(str(s.get("summary") or ""), 120)} if s.get("summary") else {}),
                    }
                    for s in result["sections"][:16] if isinstance(s, dict)
                ]
            if isinstance(result.get("sectionSummary"), dict):
                summary["sectionSummary"] = result["sectionSummary"]
            if isinstance(result.get("findings"), list):
                summary["findings"] = _cards(result["findings"][:20], "code level title detail nodeId")
            if isinstance(result.get("notes"), list) and result["notes"]:
                summary["notes"] = [str(n)[:120] for n in result["notes"][:8]]
            if isinstance(result.get("trail"), list):
                summary["trail"] = _cards(result["trail"][:12], "id title")
            if isinstance(result.get("state"), dict):
                summary["state"] = result["state"]
        return summary

    if name == "md_lineage":
        if action == "compare":
            for side in ("left", "right"):
                mirror = result["mirror"][side]
                summary[side] = {
                    **result[side],
                    **_pick(mirror, "attributes resources"),
                    "counts": {key: len(mirror.get(key) or ()) for key in
                               ("activeSkills", "passiveSkills", "equipments", "ascensions")},
                }
        elif action == "tree":
            nodes = [n for n in (result.get("nodes") or []) if isinstance(n, dict)]
            # Always keep local dossiers & milestones ahead of tavern originals so bounded truncation never drops them.
            nodes.sort(key=lambda n: (0 if not str(n.get("id") or "").startswith("tavern:") else 1))
            edges = [e for e in (result.get("edges") or []) if isinstance(e, dict)]
            families = [f for f in (result.get("families") or []) if isinstance(f, dict)]
            summary["counts"] = {"nodes": len(nodes), "edges": len(edges), "families": len(families)}
            if "hasFamily" in result:
                summary["hasFamily"] = result["hasFamily"]
            summary["nodes"] = _cards(
                nodes,
                "id kind name dossierId branchId versionId sourceRef label lifeTier familyId current archived revisionNumber sourceVersion",
            )
            summary["edges"] = _cards(edges, "from to kind")
            summary["families"] = _cards(families, "id name")
        return summary

    if name == "md_tier_benchmark":
        if action == "roster":
            for key, value in result.items():
                summary[key] = (
                    _cards(value, "id sourceRef name tier lifeTier archetype label form")
                    if isinstance(value, list) and all(isinstance(row, dict) for row in value) else value
                )
        elif action == "run":
            summary.update(_pick(result, "reportKey"))
            bench = result.get("benchmark") if isinstance(result.get("benchmark"), dict) else {}
            compact_bench = _pick(
                bench,
                "subject tier archetype archetypeLabel samples seed forms "
                "enableBenchmarkAscension rulerLabel",
            )
            if isinstance(bench.get("alerts"), list) and bench["alerts"]:
                compact_bench["alerts"] = bench["alerts"][:6]
            if isinstance(bench.get("summonBudget"), dict):
                compact_bench["summonBudget"] = bench["summonBudget"]
            # Single deduplicated modelingAudit; omit single-form formAudits duplicate.
            if isinstance(bench.get("modelingAudit"), dict):
                compact_bench["modelingAudit"] = _compact_modeling_audit(bench["modelingAudit"], include_items=True)
            form_audits = [row for row in (bench.get("formAudits") or []) if isinstance(row, dict)]
            if len(form_audits) > 1:
                compact_bench["formAudits"] = [
                    {
                        **_pick(row, "form name"),
                        **(_pick(row.get("modelingAudit") or {}, "effectiveRatio lowCoverage full partial unmodeled")),
                    }
                    for row in form_audits
                ]
            if isinstance(bench.get("opponentAudits"), list):
                compact_bench["opponentAudits"] = [
                    {
                        **_pick(row, "sourceRef name tier"),
                        **(_pick(row.get("modelingAudit") or {}, "effectiveRatio lowCoverage unmodeled")),
                    }
                    for row in bench["opponentAudits"] if isinstance(row, dict)
                ]
            if isinstance(bench.get("results"), list):
                core_metrics = (
                    "winRate", "tenRoundRate", "averageRounds", "surviveFiveRate",
                    "averageDamageTaken", "earlyEmptyMpRate", "strongCriticalRate",
                    "aoeExtraDamageShare", "winRateLift", "partnerSurvivalLift",
                )
                compact_results = []
                for row in bench["results"]:
                    if not isinstance(row, dict):
                        continue
                    raw_m = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
                    slim_m = {
                        mk: (round(raw_m[mk], 4) if isinstance(raw_m[mk], float) else raw_m[mk])
                        for mk in core_metrics
                        if mk in raw_m and raw_m[mk] is not None
                    }
                    item = _pick(row, "form opponentId opponentName group")
                    if row.get("mc") not in (None, 1):
                        item["mc"] = row["mc"]
                    if row.get("mirror") is not None:
                        item["mirror"] = row["mirror"]
                    item["metrics"] = slim_m
                    compact_results.append(item)
                compact_bench["results"] = compact_results
            summary["benchmark"] = compact_bench
        return summary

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
