"""可回放的新战斗推演。只核验所写的账目和引文，裁定由发起推演的人提供。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path

from src.simulation.battle_saved_actor import saved_battle_actor
from src.domain.dossier.dossier_store import DossierConflict, _new_id, _now_iso, load_dossier
from src.domain.dossier.dossier_workflow import _direction, _operation_fields, _replay, exact_text, view_url
from src.core.safety import PROJECT_ROOT, filesystem_path, get_source_paths, sha256_bytes, sha256_text
from src.core.worldbook_discovery import decode_worldbook, _normalized_entries
from src.core.scanner import extract_character_name

_AUTHOR_BASE = PROJECT_ROOT / "data" / "snapshots" / "workshop-updates" / "baseline.json"
_RESOURCES = {"HP", "MP", "SP"}
_ATTRIBUTES = {"力量", "敏捷", "体质", "智力", "精神"}


def _object(value, label: str) -> dict:
    if type(value) is not dict:
        raise ValueError(f"请填写{label}。")
    return value


def _items(value, label: str, minimum: int, maximum: int) -> list:
    if type(value) is not list or not minimum <= len(value) <= maximum:
        raise ValueError(f"{label}的数量须在 {minimum} 到 {maximum} 项之间。")
    return value


def _count(value, label: str, minimum: int = 0, maximum: int = 1_000_000_000) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label}须为 {minimum} 到 {maximum} 之间的整数。")
    return value


def _number_map(value, label: str) -> dict:
    mapping = _object(value, label)
    if len(mapping) > 24:
        raise ValueError(f"{label}最多记录 24 项。")
    return {exact_text(key, label + "名称", 32): _count(number, key) for key, number in mapping.items()}


_GLOSSARY_TEXT_FIELDS = {
    "characterName": 160,
    "name": 160,
    "source": 160,
    "quality": 160,
    "type": 160,
    "description": 3000,
    "costText": 160,
    "powerQuality": 160,
    "control": 160,
    "actionType": 160,
    "target": 160,
    "targetType": 160,
    "damageType": 160,
    "range": 160,
    "form": 160,
}
_GLOSSARY_ALLOWED_KEYS = frozenset({*_GLOSSARY_TEXT_FIELDS, "power", "powerInTags", "tags", "effects"})


def _validate_skill_glossary(items) -> list[dict]:
    validated = []
    for input_card in _items(items, "历史技能原件", 0, 160):
        card = _object(input_card, "历史技能原件")
        if card.keys() - _GLOSSARY_ALLOWED_KEYS:
            raise ValueError("历史技能原件包含未知字段。")
        for field, limit in _GLOSSARY_TEXT_FIELDS.items():
            if field in card or field in {"characterName", "name", "source"}:
                exact_text(card.get(field), "历史技能原件字段", limit)
        if "power" in card and (isinstance(card["power"], bool) or type(card["power"]) not in (int, float)):
            exact_text(card["power"], "技能威力", 120)
        if "powerInTags" in card and type(card["powerInTags"]) is not bool:
            raise ValueError("历史技能原件字段 powerInTags 须为布尔值。")
        for tag in _items(card.get("tags", []), "技能标签", 0, 24):
            exact_text(tag, "技能标签", 160)
        for effect in _items(card.get("effects", []), "技能效果", 0, 24):
            if _object(effect, "技能效果").keys() != {"name", "text"}:
                raise ValueError("历史技能效果需要名称与正文。")
            exact_text(effect["name"], "技能效果名称", 120)
            exact_text(effect["text"], "技能效果正文", 6000)
        validated.append(deepcopy(card))
    return validated


def validate_presentation_report(value) -> dict:
    outer = _object(value, "战报对象")
    report = _object(outer.get("report", outer), "战报对象")
    _validate_skill_glossary(report.get("skillGlossary", []))
    if "simulation" in report:
        from src.simulation.battle_simulation import validate_simulation

        validate_simulation(report["simulation"])
    elif isinstance(report.get("action_info"), str) and re.search(
        r"<action_info>.+?</action_info>", report["action_info"], re.S | re.I
    ):
        pass
    else:
        groups = report.get("variants", [report])
        if not isinstance(groups, list) or not groups or not all(
            isinstance(group, dict) and isinstance(group.get("rounds"), list) and group["rounds"]
            for group in groups
        ):
            raise ValueError("战报缺少回合记录。")
    return report


def _book(path: Path) -> tuple[str, dict]:
    raw = filesystem_path(path).read_bytes()
    entries = {str(entry["uid"]): entry for entry in _normalized_entries(decode_worldbook(raw))}
    return sha256_bytes(raw), entries


def _entry(book: dict, uid: int, path: Path) -> tuple[dict, str]:
    entry = book.get(str(uid))
    if not isinstance(entry, dict) or entry.get("uid") != uid or not isinstance(entry.get("content"), str):
        raise FileNotFoundError(f"{path.name} 没有条目 UID {uid} 的完整正文。")
    return entry, entry["content"]


def _entry_info(entry: dict, content: str) -> dict:
    return {"uid": entry["uid"], "title": str(entry.get("comment") or "").strip(),
            "version": str((entry.get("extra") or {}).get("cw_project_version") or ""),
            "contentSHA256": sha256_text(content), "enabled": not bool(entry.get("disable"))}


def _selected_sources(service, selection: dict) -> tuple[dict, dict]:
    selection = _object(selection, "双方条目和协议版本的选择")
    cfg = getattr(getattr(service, "dossiers", None), "protocol_config", None)
    paths = get_source_paths(cfg) if cfg else get_source_paths()
    actor_paths = {"installed": service.source_dlc_path or paths.get("primary_dlc") or paths.get("official_worldbook"), "author_base": _AUTHOR_BASE}
    read_books = {}
    texts = {}
    actors = []
    for raw in _items(selection.get("characters"), "参与者条目", 2, 8):
        actor = _object(raw, "参战角色来源")
        uid = _count(actor.get("uid"), "角色 UID")
        source = actor.get("source", "installed")
        if ("character", uid) in texts:
            raise ValueError(f"角色 UID {uid} 重复。")
        if source == "save":
            info, text = saved_battle_actor(actor, uid)
        else:
            if not isinstance(source, str) or source not in actor_paths:
                raise ValueError("请选择现装版 installed、作者底本 author_base 或指定存档 save。")
            if "saveRef" in actor or "swipe" in actor or "refId" in actor:
                raise ValueError("要用本局成长面板，请选 save 并指定角色条目和存档行。")
            path = actor_paths[source]
            if path is None:
                raise ValueError("尚未配置所选角色的来源。")
            if source not in read_books:
                read_books[source] = _book(path)
            file_hash, book = read_books[source]
            entry, text = _entry(book, uid, path)
            info = _entry_info(entry, text)
            info.update(name=extract_character_name(info["title"], {}, text) or info["title"] or str(uid),
                        source=source, file=path.name, fileSHA256=file_hash)
        if "version" in actor and actor["version"] != info["version"]:
            raise DossierConflict(f"角色 UID {uid} 当前选定的是版本 {info['version'] or '无标注'}。")
        texts["character", uid] = text
        actors.append(info)

    protocol = _object(selection.get("protocol"), "明确选用的协议")
    requested = exact_text(protocol.get("version"), "协议版本", 50)
    if "live_data_root" not in paths:
        official = not paths.get("candlc_framework")
        selected_path = paths.get("official_worldbook" if official else "candlc_framework")
    else:
        baseline = service.dossiers.protocol_baseline()
        sources = baseline.get("sources") or {}
        official = not sources.get("candlc_path")
        selected_path = sources.get("official_worldbook_path" if official else "candlc_path")
    if not selected_path:
        raise ValueError("未能读取当前生效战斗协议，请核对酒馆挂载的世界书。")
    protocol_path = Path(selected_path)
    file_hash, book = _book(protocol_path)
    rules = []
    for raw_uid in _items(protocol.get("uids"), "协议条目", 1, 12):
        uid = _count(raw_uid, "协议 UID")
        if ("protocol", uid) in texts:
            raise ValueError(f"协议 UID {uid} 重复。")
        entry, text = _entry(book, uid, protocol_path)
        info = _entry_info(entry, text)
        if not info["enabled"]:
            raise DossierConflict(f"协议条目 UID {uid} 已在酒馆停用，请重新核对。")
        if not info["version"]:
            info["version"] = protocol_path.stem
        if info["version"] != requested:
            raise DossierConflict(f"协议 UID {uid} 当前版本为 {info['version'] or '无标注'}，请重新核对。")
        rules.append(info)
        texts["protocol", uid] = text
    return {"characters": actors, "protocol": {"file": protocol_path.name, "version": requested,
              "fileSHA256": file_hash, "entries": rules}}, texts


def _basis(value, texts: dict) -> list[dict]:
    evidence = []
    for raw in _items(value, "引用依据", 0, 12):
        item = _object(raw, "引用来源")
        source = item.get("source")
        if source not in ("character", "protocol"):
            raise ValueError("依据来源须为角色条目或本场所选协议条目。")
        uid = _count(item.get("uid"), "依据 UID")
        quote = exact_text(item.get("quote"), "源文件逐字引文", 3200)
        if quote not in texts.get((source, uid), ""):
            raise DossierConflict(f"引文在本场固定的 {source} UID {uid} 中找不到，请重新核对原文。")
        evidence.append({"source": source, "uid": uid, "quote": quote})
    return evidence


def _setup(value, sources: dict, texts: dict) -> dict:
    setup = _object(value, "推演开场面板")
    chosen = {item["uid"]: item for item in sources["characters"]}
    actors = {}
    for raw in _items(setup.get("actors"), "开场角色面板", len(chosen), len(chosen)):
        actor = _object(raw, "参战角色面板")
        uid = _count(actor.get("uid"), "面板 UID")
        if uid not in chosen or uid in actors:
            raise ValueError(f"面板 UID {uid} 与已选参战条目不一致或重复。")
        attributes = _number_map(actor.get("attributes"), "五维")
        initial = _number_map(actor.get("resources"), "开场资源")
        limits = _number_map(actor.get("maxResources"), "资源上限")
        resets = _number_map(actor.get("roundResources"), "每回合恢复的行动资源")
        if (attributes.keys() != _ATTRIBUTES or not _RESOURCES <= initial.keys() or not _RESOURCES <= limits.keys()
                or not limits.keys() <= initial.keys() or initial.keys() & resets.keys()):
            raise ValueError("面板须包含五维、HP/MP/SP 初值及上限。每回合恢复的行动资源单列。")
        if any(initial[key] > maximum for key, maximum in limits.items()):
            raise ValueError(f"角色 UID {uid} 的开场资源超过所写上限。")
        origin = actor.get("origin")
        if origin not in ("source", "assumption"):
            raise ValueError("面板须标注直接来源 source 或这场假设 assumption。")
        basis = _basis(actor.get("basis", []), texts)
        if origin == "source" and chosen[uid]["source"] == "save":
            saved = chosen[uid]
            if (attributes != saved["attributes"] or
                    any(initial[key] != saved["resources"].get(key) or
                        limits[key] != saved["maxResources"].get(key) for key in _RESOURCES)):
                raise ValueError("开场五维、当前 HP/MP/SP 和上限须与选定存档相同。另设开局时请标明本场假设。")
        elif origin == "source":
            panel_text = "\n".join(item["quote"] for item in basis if item["source"] == "character" and item["uid"] == uid)
            values = {**attributes, **{key: limits[key] for key in _RESOURCES}}
            if any(initial[key] != limits[key] for key in _RESOURCES) or any(
                not re.search(rf'(?<!\w)["\']?{re.escape(key)}["\']?\s*[:：]\s*{number}(?![\d.])', panel_text)
                for key, number in values.items()
            ):
                raise ValueError("直接来源面板须逐项对应角色原文的五维和开场 HP/MP/SP。补齐或换算的数值请选择 assumption 并说明。")
        actors[uid] = {"uid": uid, "name": chosen[uid]["name"], "origin": origin,
                       "notes": exact_text(actor.get("notes"), "面板来源或所补假设", 1600),
                       "attributes": attributes, "resources": initial, "maxResources": limits,
                       "roundResources": resets, "basis": basis}

    dice = []
    for raw in _items(setup.get("dice"), "预先确定的骰序", 0, 400):
        die = _object(raw, "骰值")
        sides = _count(die.get("sides"), "骰子面数", 2, 1000)
        dice.append({"sides": sides, "value": _count(die.get("value"), "骰点", 1, sides)})
    return {"actors": list(actors.values()), "distance": _count(setup.get("distance"), "开场距离", 0, 10000),
            "notes": exact_text(setup.get("notes"), "布置、场地和结束条件", 2400), "dice": dice,
            "diceOrigin": exact_text(setup.get("diceOrigin"), "骰序来源说明", 1200),
            "diceBasis": _basis(setup.get("diceBasis", []), texts)}


def _apply_delta(state: dict, limits: dict, uid: int, resource: str, delta: int) -> dict:
    pool = state.get(str(uid), {})
    if resource not in pool:
        raise ValueError(f"UID {uid} 的开场面板没有资源 {resource}。")
    before = pool[resource]
    after = before + delta
    cap = limits[uid].get(resource)
    if after < 0 or (cap is not None and after > cap):
        raise ValueError(f"UID {uid} 的 {resource} 从 {before} 变化 {delta:+d} 后超出本场资源范围。")
    pool[resource] = after
    return {"uid": uid, "resource": resource, "before": before, "delta": delta, "after": after}


def _ledger(rounds, setup: dict, texts: dict) -> list[dict]:
    states = {str(actor["uid"]): {**actor["resources"], **actor["roundResources"]} for actor in setup["actors"]}
    limits = {actor["uid"]: dict(actor["maxResources"]) for actor in setup["actors"]}
    dice, next_die = setup["dice"], 0
    distance = setup["distance"]
    result = []
    for number, raw_round in enumerate(_items(rounds, "回合", 1, 60), 1):
        turn = _object(raw_round, "回合内容")
        if _count(turn.get("number"), "回合号", 1, 60) != number:
            raise ValueError("回合须从第 1 回合连续保存。")
        for actor in setup["actors"]:
            states[str(actor["uid"])].update(actor["roundResources"])
        before, distance_before = deepcopy(states), distance
        actions = []
        for raw_action in _items(turn.get("actions"), "每回合行动", 1, 24):
            action = _object(raw_action, "回合行动")
            uid = _count(action.get("actorUid"), "行动者 UID")
            if str(uid) not in states:
                raise ValueError(f"UID {uid} 不在本场参战面板中。")
            action_note = exact_text(action.get("action"), "行动说明", 160)
            result_note = exact_text(action.get("result"), "行动结果", 1200)
            ruling = exact_text(action.get("ruling"), "本场裁定和理由", 2400)
            basis = _basis(action.get("basis", []), texts)
            costs = [_apply_delta(states, limits, uid, resource, -cost)
                     for resource, cost in _number_map(action.get("spend", {}), "实际消耗").items()]
            rolls = []
            for raw_roll in _items(action.get("rolls", []), "该行动按序取用的骰子", 0, 16):
                roll = _object(raw_roll, "取骰用途")
                sides = _count(roll.get("sides"), "所需骰子面数", 2, 1000)
                reason = exact_text(roll.get("reason"), "取骰用途", 160)
                if next_die >= len(dice) or dice[next_die]["sides"] != sides:
                    raise ValueError(f"第 {number} 回合的第 {next_die + 1} 枚骰与预设骰序不符。")
                rolls.append({"index": next_die + 1, **dice[next_die], "reason": reason})
                next_die += 1
            effects = []
            for raw_effect in _items(action.get("effects", []), "行动造成的资源变化", 0, 24):
                effect = _object(raw_effect, "资源变化")
                effects.append(_apply_delta(states, limits, _count(effect.get("uid"), "效果对象 UID"),
                    exact_text(effect.get("resource"), "结算资源名称", 32),
                    _count(effect.get("delta"), "资源变化", -1_000_000_000)))
            prior_distance = distance
            if "distanceAfter" in action:
                distance = _count(action["distanceAfter"], "行动后距离", 0, 10000)
            actions.append({"actorUid": uid, "action": action_note, "result": result_note, "ruling": ruling,
                "distanceBefore": prior_distance, "distanceAfter": distance, "costs": costs, "effects": effects,
                "rolls": rolls, "basis": basis})
        result.append({"number": number, "before": before, "after": deepcopy(states), "distanceBefore": distance_before,
                       "distanceAfter": distance, "actions": actions})
    return result


def _report(data: dict, sources: dict, texts: dict) -> dict:
    setup = _setup(data.get("setup"), sources, texts)
    rounds = _ledger(data.get("rounds"), setup, texts)
    return {"kind": "simulation", "title": exact_text(data.get("title"), "战报标题", 160),
            "requestQuote": exact_text(data.get("requestQuote"), "本轮发起推演的原话", 5000),
            "sources": sources, "setup": setup, "rounds": rounds, "roundCount": len(rounds),
            "outcome": exact_text(data.get("outcome"), "当前结论或中止条件", 1600)}


def _comparison(data: dict, sources: dict, texts: dict) -> dict:
    setup = _setup(data.get("setup"), sources, texts)
    variants = []
    for number, raw in enumerate(_items(data.get("variants"), "对照方案", 2, 2), 1):
        try:
            variant = _object(raw, "对照方案")
            if variant.keys() - {"title", "change", "rounds", "outcome"}:
                raise ValueError("方案只填写标题、变动、逐回合推演和结论。开局、来源和骰序由两案共用。")
            title = exact_text(variant.get("title"), "方案标题", 160)
            change = exact_text(variant.get("change"), "方案沿用或试改的规则", 2400)
            outcome = exact_text(variant.get("outcome"), "当前结论或中止条件", 1600)
            rounds = _ledger(variant.get("rounds"), setup, texts)
        except (DossierConflict, ValueError) as exc:
            raise type(exc)(f"方案 {number}：{exc}") from exc

        spend = {str(actor["uid"]): {} for actor in setup["actors"]}
        dice_used = 0
        for turn in rounds:
            for action in turn["actions"]:
                dice_used += len(action["rolls"])
                for cost in action["costs"]:
                    resources = spend[str(cost["uid"])]
                    resource = cost["resource"]
                    resources[resource] = resources.get(resource, 0) - cost["delta"]
        last_round = rounds[-1]
        variants.append({"title": title, "change": change, "outcome": outcome,
                         "rounds": rounds, "roundCount": len(rounds), "spend": spend,
                         "balances": last_round["after"], "distanceAfter": last_round["distanceAfter"],
                         "diceUsed": dice_used})
    return {"kind": "comparison", "sources": sources, "setup": setup, "variants": variants,
            "validation": "按两案所填的裁定核对开局、骰序、原文引文和账目。"}


def _summary(report: dict) -> dict:
    return {key: report[key] for key in ("reportId", "title", "kind", "createdAt", "roundCount", "outcome", "viewURL")}


def handle_battle_report(service, args: dict) -> dict:
    action = args["action"]
    did, branch = args.get("dossierId"), args.get("branchId", "main")
    if did is None and (action not in {"prepare", "compare"} or "branchId" in args):
        raise ValueError("缺少参数 dossierId。")
    dossier = load_dossier(did, dossiers_dir=service.dossiers.dossiers_dir) if did is not None else None
    direction = _direction(dossier, branch) if dossier is not None else None
    context = {"dossierId": did, "branchId": branch, "revision": dossier["revision"]} if dossier is not None else {}
    reports = (direction or {}).get("_battle_reports") or {}
    if action == "list":
        return {**context, "reports": [_summary(item) for item in reversed(list(reports.values()))]}
    if action == "read":
        from src.simulation.battle_skill_glossary import freeze_skill_glossary

        report = reports.get(args.get("reportId"))
        if report is None:
            raise FileNotFoundError("本方向没有这份战报。")
        report = dict(report)
        if not report.get("skillGlossary"):
            report["skillGlossary"] = freeze_skill_glossary(service, report)
        number = args.get("round")
        if number is not None:
            _count(number, "要回看的回合", 1, report["roundCount"])
            report = {**report, "rounds": [report["rounds"][number - 1]],
                      "viewURL": view_url(did, port=service.port, branch=branch, battle=report["reportId"], round=number)}
        return {**context, "displayedRound": number, "report": report}

    if action not in {"prepare", "preview", "compare", "save"}:
        raise ValueError("请选择准备、预演、对照、保存、列出或回看。")
    data = _object(args.get("data"), "本轮推演材料")
    if action == "save":
        expected, operation_id, digest = _operation_fields({"tool": "md_battle_report", **args})
        replay = _replay(dossier, operation_id, digest)
        if replay:
            return replay
        if dossier["revision"] != expected:
            raise DossierConflict(f"档案当前是修订号 {dossier['revision']}，请读回变更再保存推演。")
    if direction is not None and not direction.get("combat_enabled"):
        raise ValueError("请为当前方向启用战斗建档，再选战报操作。")
    sources, texts = _selected_sources(service, data.get("selection"))
    source_hash = sha256_text(json.dumps(sources, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    if action == "prepare":
        from src.simulation.battle_skill_glossary import extract_combatant_skill_names, freeze_skill_glossary

        probe = {
            "sources": sources,
            "setup": {"actors": [{"uid": item["uid"], "name": item["name"]} for item in sources["characters"]]},
        }
        prepared = {**context, "kind": "simulation", "sources": sources, "sourceSHA256": source_hash,
                    "combatantSkillNames": extract_combatant_skill_names(freeze_skill_glossary(service, probe))}
        if data.get("includeSourceText") is True:
            prepared["sourceDocuments"] = [{"source": key[0], "uid": key[1], "text": text[:24_000],
                                             "truncated": len(text) > 24_000} for key, text in texts.items()]
        return prepared
    if data.get("sourceSHA256") != source_hash:
        raise DossierConflict("开场选中的角色条目或协议已有变化。请重新核对所选版本。")
    if action == "compare":
        return {**context, "sourceSHA256": source_hash, "saved": False, **_comparison(data, sources, texts)}
    from src.simulation.battle_skill_glossary import battle_glossary_receipt

    report = _report(data, sources, texts)
    if "skillGlossary" in data and data.get("skillGlossary") is not None:
        explicit_glossary = _validate_skill_glossary(data.get("skillGlossary"))
        if explicit_glossary:
            report["skillGlossary"] = explicit_glossary
    glossary_meta = battle_glossary_receipt(service, report, freeze=True)
    report["skillGlossary"] = glossary_meta["skillGlossary"]
    if action == "preview":
        return {**context, "sourceSHA256": source_hash, "report": report, "saved": False,
                "combatantSkillNames": glossary_meta["combatantSkillNames"],
                "unmatchedSkillMentions": glossary_meta["unmatchedSkillMentions"]}
    report_id = _new_id("bat")
    report.update(reportId=report_id, createdAt=_now_iso(),
                  recordQuote=exact_text(args.get("userQuote"), "用户要求保存战报的原话", 5000),
                  viewURL=view_url(did, port=service.port, branch=branch, battle=report_id))
    direction.setdefault("_battle_reports", {})[report_id] = report
    receipt = {"action": "battle_save", **_summary(report), "requestQuote": report["requestQuote"],
               "recordQuote": report["recordQuote"], "sources": sources,
               "assumptions": [{"uid": actor["uid"], "notes": actor["notes"]}
                               for actor in report["setup"]["actors"] if actor["origin"] == "assumption"],
               "combatantSkillNames": glossary_meta["combatantSkillNames"],
               "unmatchedSkillMentions": glossary_meta["unmatchedSkillMentions"]}
    return service.dossiers._commit(dossier, operation_id, digest, branch, receipt)
