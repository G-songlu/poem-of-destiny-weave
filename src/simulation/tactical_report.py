"""Run and reopen chat battle comparisons using the same engine as the tactics page."""

from copy import deepcopy
from pathlib import Path

from src.simulation.battle_report import _count, _items, _object
from src.simulation.battle_simulation import RESOURCE_METRICS, report_metric
from src.domain.dossier.dossier_workflow import exact_text, view_url
from src.core.safety import sha256_bytes
from src.domain.studio_showcase import read_page, recent_report_sheets


TACTICS_ACTIONS = ("tactics_actors", "tactics_actor", "simulate", "rerun", "tactics_reports", "tactics_trace")
_RERUN_MEMBER = {"id", "sourceRef", "source_ref", "dossierId", "dossier_id", "branchId", "branch_id",
                 "form", "versionId", "position", "x", "y", "facing", "ambush"}
_RERUN_FIELDS = {"title", "games", "seed", "strategies", "question", "metric", "mechanism", "adjudications", "coordMode", "terrain"}
_EXPECTED_ACTOR_FORMATS = (
    "可用字段与格式：顶层 dossierId（可配 branchId）或 sourceRef，或在 data 中传 sourceRef："
    "dossier:<dossierId>:main（也可直接传裸 dos_xxx）、或世界书引用（如 primary_dlc:uid:<n> / official_worldbook:uid:<n>）。"
    "可先调用 action=\"tactics_actors\" 列出全部可演练角色。"
)


def _normalize_tactics_ref(raw_ref: object, *, branch_id: str = "main") -> str:
    if not isinstance(raw_ref, str):
        return ""
    text = raw_ref.strip()
    if not text:
        return ""
    branch = str(branch_id or "main").strip() or "main"
    if text.startswith("tavern:"):
        text = text[len("tavern:"):].strip()
    if text.startswith("dos_"):
        return f"dossier:{text}:{branch}"
    if text.startswith("dossier:"):
        parts = text.split(":")
        if len(parts) == 2 and parts[1].strip():
            return f"dossier:{parts[1].strip()}:{branch}"
        return text
    return text


def _extract_top_fallback_ref(args: dict, data: dict) -> str:
    branch = str(data.get("branchId") or data.get("branch_id") or args.get("branchId") or "main").strip() or "main"
    for candidate in (args.get("sourceRef"), args.get("dossierId")):
        if isinstance(candidate, str) and candidate.strip():
            return _normalize_tactics_ref(candidate, branch_id=branch)
    return ""


def _normalize_member_ref(member: dict, *, fallback_ref: str = "", default_branch: str = "main") -> dict:
    out = dict(member)
    branch = str(out.pop("branchId", None) or out.pop("branch_id", None) or default_branch or "main").strip() or "main"
    raw = (
        out.get("sourceRef")
        if out.get("sourceRef") is not None
        else (
            out.pop("source_ref", None)
            or out.pop("dossierId", None)
            or out.pop("dossier_id", None)
            or fallback_ref
        )
    )
    out.pop("source_ref", None)
    out.pop("dossierId", None)
    out.pop("dossier_id", None)
    if isinstance(raw, str) and raw.strip():
        out["sourceRef"] = _normalize_tactics_ref(raw, branch_id=branch)
    return out


def _diagnose_missing_tactics_actor(service, ref: str) -> str:
    from src.core.scanner import extract_life_tier_and_race
    from src.domain.character.character_panel import _authored_objects
    from src.domain.dossier.dossier_workflow import _catalog_kind
    from src.protocol.combat_guardrail import _panel_level, _panel_text, role_tier
    from src.protocol.dossier_guardrail import _combat_fields

    if ref.startswith("dossier:"):
        parts = ref.split(":", 2)
        did = parts[1] if len(parts) >= 2 else ""
        branch = parts[2] if len(parts) >= 3 and parts[2] else "main"
        try:
            dossier, direction = service.dossiers.load_direction({"dossierId": did, "branchId": branch})
        except FileNotFoundError:
            return f"未找到具备战斗数据的角色：本地角色档案「{did}」（分支 {branch}）不存在。{_EXPECTED_ACTOR_FORMATS}"
        name = str(dossier.get("name") or did)
        if _catalog_kind(direction) != "character":
            return f"未找到具备战斗数据的角色：档案「{name}」（{ref}）是事件档案而非角色档案。{_EXPECTED_ACTOR_FORMATS}"
        content, draft = _combat_fields(direction)
        panel = _panel_text(content)
        authored_profile, authored_skills, _ = (
            _authored_objects(content) if isinstance(content, str) and "<%" in content else ({}, {}, {})
        )
        has_ejs_combat = bool(
            authored_skills
            or (isinstance(authored_profile, dict) and (authored_profile.get("attributes") or authored_profile.get("resources")))
        )
        tactics_tier = getattr(service, "_tactics_tier", None)
        tier = (
            role_tier(draft)
            or role_tier(direction)
            or (tactics_tier(panel.get("lifeTier"), _panel_level(panel)) if callable(tactics_tier) else None)
            or (
                tactics_tier(authored_profile.get("lifeTier"), authored_profile.get("level"))
                if callable(tactics_tier) and isinstance(authored_profile, dict)
                else None
            )
            or (extract_life_tier_and_race(content)[0] if has_ejs_combat and isinstance(content, str) else None)
        )
        has_combat_build = bool(
            any(panel.get("attributes", {}).values())
            or any(panel.get("resources", {}).values())
            or has_ejs_combat
            or any(key in draft for key in ("attributes", "属性", "skills", "技能", "resources", "资源"))
        )
        missing_parts: list[str] = []
        if not tier:
            missing_parts.append("缺少生命层级（lifeTier / 等级）")
        if not has_combat_build:
            missing_parts.append("缺少技能、五维属性或资源面板等战斗构筑")
        detail = "，且".join(missing_parts) if missing_parts else "未能提取到有效战斗面板"
        return f"未找到具备战斗数据的角色：本地档案「{name}」（{ref}）{detail}。{_EXPECTED_ACTOR_FORMATS}"

    if ":uid:" in ref:
        from src.domain.knowledge_base import worldbook_entry

        source_paths = (
            {"primary_dlc": service.source_dlc_path}
            if getattr(service, "source_dlc_path", None) and ref.startswith("primary_dlc:uid:")
            else None
        )
        try:
            _, _, _, entry = worldbook_entry(ref, source_paths=source_paths)
        except (FileNotFoundError, ValueError, OSError):
            return f"未找到具备战斗数据的角色：找不到世界书来源条目「{ref}」。{_EXPECTED_ACTOR_FORMATS}"
        content = str(entry.get("content") or "")
        title = str(entry.get("comment") or entry.get("name") or ref).strip()
        panel = _panel_text(content)
        tier = extract_life_tier_and_race(content)[0] or role_tier({"formal_markdown": content})
        has_combat = bool(
            any(panel.get("attributes", {}).values())
            or any(panel.get("resources", {}).values())
            or "技能" in content
        )
        missing_parts = []
        if not tier:
            missing_parts.append("缺少生命层级（lifeTier / 等级）")
        if not has_combat:
            missing_parts.append("缺少技能或五维/资源战斗面板")
        detail = "，且".join(missing_parts) if missing_parts else "未识别为可演练角色条目"
        return f"未找到具备战斗数据的角色：来源条目「{title}」（{ref}）{detail}。{_EXPECTED_ACTOR_FORMATS}"

    return f"未找到具备战斗数据的角色：无法识别或未找到来源「{ref}」。{_EXPECTED_ACTOR_FORMATS}"


def protocol_stamp(baseline):
    sources = {}
    for role in ("official_worldbook", "candlc_framework"):
        item = (baseline.get("source_files") or {}).get(role)
        if item:
            sources[role] = {"file": Path(item["path"]).name, "sha256": item["sha256"]}
    active = baseline.get("active_protocol") or {}
    internal_ver = str(baseline.get("protocol_internal_version") or active.get("internal_version") or "").strip()
    display_ver = str(baseline.get("protocol_display_version") or active.get("protocol_display_version") or "").strip()
    coord_mode = "2d" if (baseline.get("coord_mode") or active.get("coord_mode")) == "2d" else "1d"
    display_name = str(active.get("display_name") or ("官方战斗协议" if active.get("mode") == "official" else "更复杂与全面的战斗协议"))
    return {
        "engine": internal_ver or display_ver or "official",
        "displayName": display_name,
        "displayVersion": display_ver,
        "internalVersion": internal_ver,
        "coordMode": coord_mode,
        "has2dSwitch": bool(baseline.get("has_2d_switch", active.get("has_2d_switch", False))),
        "entryUids": dict(baseline.get("protocol_entry_uids") or active.get("protocol_entry_uids") or {}),
        "engineSHA256": sha256_bytes(Path(__file__).with_name("gambit_engine.py").read_bytes()),
        "sourceVersion": baseline.get("protocol_version"),
        "sources": sources,
    }


def _description(data, fallback=""):
    value = data.get("question")
    if value is None or (isinstance(value, str) and not value.strip()):
        return fallback
    return exact_text(value, "本次比较的问题", 1200)


def _mechanism(data, simulation):
    item = _object(data.get("mechanism"), "机制检查")
    label = exact_text(item.get("label"), "机制名称", 100)
    tracked = []
    for kind, name in (("active", "已执行技能"), ("status", "获得状态")):
        if kind == item.get("kind"):
            tracked.append((kind, name, exact_text(item.get("name") or label, "可追踪的精确名称", 100)))
    if not tracked:
        return {"label": label, "status": "not_modeled", "detail": "引擎未提供这个机制的程序化判定；本报告无法证明触发顺序。"}
    kind, name, token = tracked[0]
    matches = []
    if kind == "active":
        prefix = f"技能: [{token}]"
    else:
        prefix = f"获得 [{token}]"
    for case in simulation["representatives"]:
        for turn in case["rounds"]:
            line = next((line for line in turn["actionInfo"].splitlines() if prefix in line), None)
            if line:
                matches.append({"caseId": case["id"], "round": turn["number"], "line": line})
                break
    if simulation.get("mechanismCounts"):
        counts = simulation["mechanismCounts"]
        if any(v > 0 for v in counts.values()):
            return {"label": label, "status": "triggered", "counts": counts, "evidence": matches,
                    "detail": f"{name}记录的是实际触发次数。只有代表战局可以逐回合回读。"}
        return {"label": label, "status": "not_triggered", "counts": counts, "evidence": [],
                "detail": f"已检查可追踪的{name}事件，本批记录中没有触发。"}
    return {"label": label, "status": "not_modeled", "evidence": matches,
            "detail": "未确认该名称对应可结算的机制。代表战局如有同名记录，也只证明该条日志出现。"}


def report_description(data, simulation, baseline, *, previous=None, differences=None):
    metric = report_metric(data)
    adjudications = [exact_text(line, "临时裁定", 1200)
                     for line in _items(data.get("adjudications", []), "临时裁定", 0, 8)]
    coord_mode = simulation.get("coordMode") or data.get("coordMode") or baseline.get("coord_mode") or "1d"
    result = {"question": _description(data, ""), "metric": metric, "coordMode": coord_mode,
              "protocol": protocol_stamp(baseline), "adjudications": adjudications,
              "teams": deepcopy(data["teams"]), "strategies": deepcopy(data["strategies"])}
    if previous:
        result.update(previousReportKey=previous, differences=differences)
    if metric == "mechanism":
        result["mechanism"] = _mechanism(data, simulation)
    return result


def _build_rerun(service, key, data):
    old = read_page("report", key, service.showcase_cache)["value"]
    base = old.get("replayRecipe")
    if not isinstance(base, dict):
        raise ValueError("旧战报缺少原始阵容或战术表。可以回看记录，重新推演须明确提供来源和配置。")
    recipe = deepcopy(base)
    changes = _object(data.get("changes", {}), "再跑条件")
    if changes.keys() - _RERUN_FIELDS or data.keys() - {"changes", "replacements"}:
        raise ValueError("请只提交明确要求改动的条件和参战版本。")
    reasons = [{"field": name, "before": base.get(name), "after": value} for name, value in changes.items()
               if base.get(name) != value]
    recipe.update(changes)
    replacements = {}
    for member in _items(data.get("replacements", []), "本次替换的参战者", 0, 8):
        change = _object(member, "替换项")
        identity = exact_text(change.get("id"), "要替换的参战者", 80)
        if identity in replacements or change.keys() - _RERUN_MEMBER or len(change) == 1:
            raise ValueError("每个参战者只填一次替换，至少明确变更一项。")
        replacements[identity] = _normalize_member_ref(change)
    old_facts = {row["id"]: row.get("provenance", {}) for row in old["simulation"]["participants"]}
    remaining = set(replacements)
    for party in recipe["teams"].values():
        for member in party:
            identity = member["id"]
            if identity in replacements:
                remaining.remove(identity)
                change = replacements[identity]
                before = {k: v for k, v in member.items() if k != "id"}
                if "sourceRef" in change:
                    member.pop("versionId", None)
                elif "versionId" not in change and (version := old_facts.get(identity, {}).get("versionId")):
                    member["versionId"] = version
                member.update(change)
                after = {k: v for k, v in member.items() if k != "id"}
                if before != after:
                    reasons.append({"field": identity, "before": before, "after": after})
            elif version := old_facts.get(identity, {}).get("versionId"):
                member["versionId"] = version
    if remaining:
        raise ValueError("要替换的 ID 不在原战报阵容里。")
    return recipe, old, replacements, reasons


def _tool_summary(service, key, report):
    simulation = report["simulation"]
    fact = report.get("comparison", {})
    participants = simulation["participants"]
    names = {row["id"]: row["name"] for row in participants}
    focus = simulation.get("focusId")
    tracking_resources = fact.get("metric") in RESOURCE_METRICS
    cases = []
    for case in simulation["representatives"]:
        result = {k: case[k] for k in ("id", "title", "strategyId", "seed", "outcome")}
        first_round = 1
        if tracking_resources:
            turns = [{"round": turn["number"], **action} for turn in case["rounds"]
                     for action in turn.get("mpActions", []) if action["actorId"] == focus]
            result.update(initialMP=case["initial"]["states"].get(focus, {}).get("MP"),
                          finalMP=case["rounds"][-1]["states"].get(focus, {}).get("MP"),
                          mpActions=turns[:8], additionalMPActions=max(0, len(turns) - 8))
            if turns:
                first_round = turns[0]["round"]
        result["viewURL"] = view_url(port=service.port, view="report", sheet=key, case=case["id"], round=first_round)
        cases.append(result)
    from src.simulation.battle_skill_glossary import battle_glossary_receipt

    glossary_meta = battle_glossary_receipt(service, report, freeze=False)
    url = view_url(port=service.port, view="report", sheet=key)
    return {"title": report["title"], "reportKey": key, "viewURL": url,
            "markdownLink": f"[查看这份演练战报]({url})", "comparison": fact, "focus": names.get(focus),
            "seedRange": simulation["seedRange"], "pairedRolls": simulation["pairedRolls"],
            "roundLimit": simulation.get("roundLimit"), "assumptions": simulation["assumptions"],
            "participants": participants, "sides": simulation.get("strategySides"),
            "strategies": simulation["strategies"], "cases": cases,
            "combatantSkillNames": glossary_meta["combatantSkillNames"],
            "unmatchedSkillMentions": glossary_meta["unmatchedSkillMentions"]}


def handle_tactics(service, args):
    action = args["action"]
    data = _object(args.get("data", {}), "演练选项")
    key = args.get("reportId")
    if action == "tactics_actors":
        result = service.tactics_actors()
        raw_query = args.get("query") if args.get("query") is not None else data.get("query")
        raw_limit = args.get("limit") if args.get("limit") is not None else data.get("limit")
        actors = list(result.get("actors") or [])
        total_available = len(actors)
        filtered = False
        if raw_query is not None and (not isinstance(raw_query, str) or raw_query.strip()):
            terms = exact_text(raw_query, "角色名或来源关键词", 120).strip().casefold()
            actors = [
                item for item in actors
                if any(
                    isinstance(item.get(field), str) and terms in item[field].casefold()
                    for field in ("name", "id", "sourceRef", "savedSourceRef")
                )
            ]
            filtered = True
        total_matched = len(actors)
        if raw_limit is not None:
            lim = _count(raw_limit, "返回条数上限 limit", 1, 500)
            actors = actors[:lim]
            filtered = True
        result["actors"] = actors
        if filtered:
            result["total"] = total_matched
            result["totalAvailable"] = total_available
        return result
    if action == "tactics_actor":
        branch = str(data.get("branchId") or data.get("branch_id") or args.get("branchId") or "main").strip() or "main"
        raw_ref = (
            data.get("sourceRef")
            or data.get("source_ref")
            or data.get("actor")
            or data.get("dossierId")
            or data.get("dossier_id")
            or args.get("sourceRef")
            or args.get("dossierId")
        )
        if not isinstance(raw_ref, str) or not raw_ref.strip():
            raise ValueError(f"缺少角色来源参数。{_EXPECTED_ACTOR_FORMATS}")
        ref = _normalize_tactics_ref(exact_text(raw_ref, "角色来源", 400), branch_id=branch)
        try:
            return service.tactics_actor(ref, data.get("form"), data.get("versionId") or data.get("version_id"))
        except FileNotFoundError as exc:
            raise FileNotFoundError(_diagnose_missing_tactics_actor(service, ref)) from exc
    if action == "tactics_reports":
        return {"reports": recent_report_sheets(service.showcase_cache, service.port, 8)}
    if action == "tactics_trace":
        key = exact_text(key, "战报编号", 64)
        report = read_page("report", key, service.showcase_cache)["value"]
        if "simulation" not in report:
            raise ValueError("此记录不是批量推演。请沿用旧战报的 read，或从 md_open_page 打开。")
        if not data.get("caseId"):
            return _tool_summary(service, key, report)
        case = next((item for item in report["simulation"]["representatives"] if item["id"] == data["caseId"]), None)
        if case is None:
            raise FileNotFoundError("这份报告没有该代表战局。")
        raw_round = data.get("round") if data.get("round") is not None else args.get("round", 1)
        number = _count(raw_round, "回放回合", 1, len(case["rounds"]))
        before = case["initial"] if number == 1 else case["rounds"][number - 2]
        return {"reportKey": key, "caseId": case["id"], "seed": case["seed"],
                "before": {"states": before["states"], "positions": before.get("positions", [])},
                "round": case["rounds"][number - 1], "mechanism": (report.get("comparison") or {}).get("mechanism"),
                "viewURL": view_url(port=service.port, view="report", sheet=key, case=case["id"], round=number)}

    old = None
    replacements = {}
    differences = []
    if action == "rerun":
        key = exact_text(key, "上一份战报编号", 64)
        recipe, old, replacements, differences = _build_rerun(service, key, data)
    else:
        if data.keys() - _RERUN_FIELDS - {"teams", "focusId"}:
            raise ValueError("请只提供演练的阵容、条件和策略。")
        recipe = deepcopy(data)
        top_ref = _extract_top_fallback_ref(args, data)
        top_branch = str(args.get("branchId") or "main").strip() or "main"
        teams = recipe.get("teams")
        if not isinstance(teams, dict) or not teams:
            raise ValueError(
                '请填写双方阵容 data.teams（期望格式：{"ally": [{"sourceRef": "dossier:<dossierId>:main"}], '
                '"enemy": [{"sourceRef": "primary_dlc:uid:<n>"}]}；也支持顶层 dossierId / sourceRef，'
                '或先调用 action="tactics_actors" 查看可用角色）。'
            )
        if isinstance(teams, dict):
            for side_name, members in teams.items():
                if not isinstance(members, list):
                    continue
                normalized_members = []
                for idx, member in enumerate(members):
                    if isinstance(member, dict):
                        fb = top_ref if (side_name == "ally" and idx == 0 and len(members) == 1) else ""
                        normalized_members.append(_normalize_member_ref(member, fallback_ref=fb, default_branch=top_branch))
                    else:
                        normalized_members.append(member)
                teams[side_name] = normalized_members
    try:
        result = service.tactics_simulate({"saveToCabinet": True, **recipe}, prior_report=old,
                                          replaced={identity for identity, member in replacements.items()
                                                    if member.keys() & {"sourceRef", "versionId"}},
                                          previous_key=key if old else None, differences=differences,
                                          retain_recipe=True)
    except FileNotFoundError as exc:
        if "没有找到具备战斗数据的角色" in str(exc) and isinstance(recipe.get("teams"), dict):
            available = set(service._tactics_sources(include_saved=True).keys()) if hasattr(service, "_tactics_sources") else set()
            for members in recipe["teams"].values():
                if not isinstance(members, list):
                    continue
                for member in members:
                    if not isinstance(member, dict) or member.get("versionId"):
                        continue
                    mref = str(member.get("sourceRef") or "").strip()
                    if mref and mref not in available:
                        raise FileNotFoundError(_diagnose_missing_tactics_actor(service, mref)) from exc
        raise
    return _tool_summary(service, result["reportKey"], result["report"])


def open_tactics_report(service, args):
    key = args["reportKey"]
    page = read_page("report", key, service.showcase_cache)
    data = page["value"]
    case_id, number = args.get("caseId"), args.get("round")
    if case_id or number is not None:
        case = next((row for row in data.get("simulation", {}).get("representatives", []) if row["id"] == case_id), None)
        if case is None:
            raise ValueError("请选择这份战报中的一个代表战局。")
        if number is not None:
            _count(number, "回放回合", 1, len(case["rounds"]))
    url = view_url(port=service.port, view="report", sheet=key, case=case_id, round=number)
    label = "查看演练战报" if "simulation" in data else "查看战报"
    return service.enrich_battle_page({**page, "viewURL": url, "linkLabel": label,
                                         "markdownLink": f"[{label}]({url})", "body": page["title"],
                                         "replaySelection": {"caseId": case_id, "round": number}})
