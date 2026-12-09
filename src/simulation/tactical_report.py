"""Run and reopen chat battle comparisons using the same engine as the tactics page."""

from copy import deepcopy
from pathlib import Path

from src.simulation.battle_report import _count, _items, _object
from src.simulation.battle_simulation import RESOURCE_METRICS, report_metric
from src.domain.dossier.dossier_workflow import exact_text, view_url
from src.core.safety import sha256_bytes
from src.domain.studio_showcase import read_page, recent_report_sheets


TACTICS_ACTIONS = ("tactics_actors", "tactics_actor", "simulate", "rerun", "tactics_reports", "tactics_trace")
_RERUN_MEMBER = {"id", "sourceRef", "form", "versionId", "position", "x", "y", "facing", "ambush"}
_RERUN_FIELDS = {"title", "games", "seed", "strategies", "question", "metric", "mechanism", "adjudications", "coordMode", "terrain"}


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
        replacements[identity] = change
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
        if query := data.get("query"):
            terms = exact_text(query, "角色名", 120).casefold()
            result["actors"] = [item for item in result["actors"] if terms in item["name"].casefold()]
        return result
    if action == "tactics_actor":
        return service.tactics_actor(exact_text(data.get("sourceRef"), "角色来源", 400), data.get("form"), data.get("versionId"))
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
    result = service.tactics_simulate({"saveToCabinet": True, **recipe}, prior_report=old,
                                      replaced={identity for identity, member in replacements.items()
                                                if member.keys() & {"sourceRef", "versionId"}},
                                      previous_key=key if old else None, differences=differences,
                                      retain_recipe=True)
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
