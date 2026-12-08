"""Project and freeze battle participants' recorded skill cards for reading."""

import json
import re
from collections import defaultdict
from functools import cache

from src.domain.character.build_fields import _effect_data, authored_build_fields, build_group, clean_text, skill_control
from src.domain.character.character_panel import _save_snapshot, _skills, _stat_snapshot, draft_skills
from src.protocol.combat_guardrail import POWER_TAG_RE
from src.protocol.dossier_guardrail import _combat_fields
from src.domain.dossier.dossier_store import iter_dossiers
from src.domain.dossier.dossier_workflow import _catalog_kind
from src.domain.knowledge_base import _normalized_character_name, worldbook_entry
from src.core.safety import resolve_active_chat, get_source_paths
from src.domain.studio_showcase import _raw_battle_participants

_QUOTED_MENTION_RE = re.compile(r"[「『]([^「」『』\r\n]{2,24})[」』]")
_SNAPSHOT_TEXT_LIMITS = {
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


def _actors(report, value):
    if simulation := report.get("simulation"):
        return simulation["participants"]
    setup = report.get("setup")
    if isinstance(setup, dict) and isinstance(actors := setup.get("actors"), list) and actors:
        sources = report.get("sources")
        by_uid = {}
        if isinstance(sources, dict):
            for item in sources.get("characters") or ():
                if isinstance(item, dict) and type(item.get("uid")) is int:
                    by_uid[item["uid"]] = item
        enriched = []
        for actor in actors:
            if not isinstance(actor, dict):
                continue
            src = by_uid.get(actor.get("uid")) if type(actor.get("uid")) is int else None
            if src:
                merged = dict(actor)
                for key in ("source", "sourceRef", "file"):
                    if key not in merged and src.get(key) is not None:
                        merged[key] = src[key]
                enriched.append(merged)
            else:
                enriched.append(actor)
        return enriched
    action = value if isinstance(value, str) else report.get("action_info")
    names, _ = _raw_battle_participants(action) if isinstance(action, str) else ([], None)
    return [{"name": name} for name in names]


def _normalize_card_effects(raw) -> list[dict]:
    if isinstance(raw, str):
        text = clean_text(raw)
        return [{"name": "效果", "text": text}] if text else []
    if isinstance(raw, dict):
        out = []
        for name, value in raw.items():
            title = clean_text(str(name)) or "效果"
            if isinstance(value, str):
                text = clean_text(value)
                if text:
                    out.append({"name": title, "text": text})
            elif isinstance(value, dict):
                flattened = _effect_data(value)
                if isinstance(flattened, dict) and flattened:
                    for child, text in flattened.items():
                        ctext = clean_text(str(text))
                        if ctext:
                            out.append({"name": f"{title} · {child}", "text": ctext})
                elif value:
                    out.append({"name": title, "text": json.dumps(value, ensure_ascii=False)})
            elif value is not None:
                text = clean_text(str(value))
                if text:
                    out.append({"name": title, "text": text})
        return out
    if isinstance(raw, list):
        out = []
        for item in raw:
            if isinstance(item, dict):
                name = clean_text(item.get("name")) or clean_text(item.get("key")) or clean_text(item.get("名称"))
                raw_text = item.get("text")
                if raw_text is None or (isinstance(raw_text, str) and not clean_text(raw_text)):
                    raw_text = item.get("val")
                if raw_text is None or (isinstance(raw_text, str) and not clean_text(raw_text)):
                    raw_text = item.get("value")
                if raw_text is None or (isinstance(raw_text, str) and not clean_text(raw_text)):
                    raw_text = item.get("描述")
                if isinstance(raw_text, str) and clean_text(raw_text):
                    out.append({"name": name or "效果", "text": clean_text(raw_text)})
                elif isinstance(raw_text, dict):
                    out.extend(_normalize_card_effects({name or "效果": raw_text}))
                elif raw_text is not None and clean_text(str(raw_text)):
                    out.append({"name": name or "效果", "text": clean_text(str(raw_text))})
                elif not name and not any(k in item for k in ("text", "val", "value", "描述")):
                    out.extend(_normalize_card_effects(item))
            elif isinstance(item, str) and clean_text(item):
                out.append({"name": "效果", "text": clean_text(item)})
        return out
    return []


def _card(row, character, source):
    tags = row.get("tags") or []
    raw_effects = row.get("effectsList")
    if not raw_effects:
        raw_effects = row.get("effects")
    if not raw_effects:
        raw_effects = row.get("效果")
    effects = _normalize_card_effects(raw_effects)
    card = {**{key: row[key] for key in ("name", "quality", "type", "costText", "costs", "description", "power",
                                         "powerQuality", "control", "actionType", "target", "targetType", "damageType", "range", "form")
               if row.get(key) is not None},
            "characterName": character, "source": source,
            "tags": [tag for tag in tags if clean_text(tag)] if isinstance(tags, list) else [],
            "effects": effects}
    cost_text = row.get("costText") or row.get("cost")
    if cost_text:
        card["costText"] = cost_text
    description = row.get("description") or row.get("desc")
    if description:
        card["description"] = description
    if "control" not in card and (control := skill_control(card["effects"])):
        card["control"] = control
    if "power" not in card:
        for tag in card["tags"]:
            if match := POWER_TAG_RE.search(tag):
                card["power"] = match[1]
                card["powerInTags"] = True
                break
    return card


def _entry_skills(content):
    if not isinstance(content, str):
        return []
    return [*draft_skills(content), *build_group(authored_build_fields(content), "skill")]


def skill_glossary(service, value):
    report = value.get("report", value) if isinstance(value, dict) else {}
    actors = _actors(report, value)
    history = report.get("skillGlossary") if isinstance(report, dict) else None
    archived = {(_normalized_character_name(row["characterName"]), row["name"]): row
                for row in (history if isinstance(history, list) else ())
                if isinstance(row, dict) and all(clean_text(row.get(field)) for field in ("characterName", "name", "source"))}
    if not actors and not archived:
        return []
    if service is None:
        return [_card(row, clean_text(row["characterName"]), clean_text(row["source"])) for row in archived.values()]
    paths = get_source_paths() if service.source_dlc_path is None else {"primary_dlc": service.source_dlc_path}

    @cache
    def installed():
        names = defaultdict(list)
        try:
            rows = service.tavern_characters(include_build=False)["characters"]
        except (OSError, ValueError, KeyError):
            return names
        for row in rows:
            names[_normalized_character_name(row["name"])].append(row["sourceRef"])
        return names

    @cache
    def saved():
        names = defaultdict(list)
        try:
            chat = resolve_active_chat(paths)
            latest = _save_snapshot(chat, None, None) if chat else None
        except (OSError, ValueError, KeyError):
            latest = None
        if latest:
            for name, actor in latest[0].items():
                if isinstance(actor, dict):
                    names[_normalized_character_name(name)].append(actor)
            state = _stat_snapshot(json.loads(latest[3]), latest[2])
            player = state[0].get("主角") if state else None
            if isinstance(player, dict):
                aliases = {_normalized_character_name(name)} if (name := clean_text(player.get("姓名"))) else set(service.player_portraits())
                for identity in aliases | {"玩家主角"}:
                    names[identity].append(player)
        return names

    @cache
    def local():
        by_ref, by_name = {}, defaultdict(list)
        try:
            dossiers = iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir)
        except (OSError, ValueError, AttributeError):
            return by_ref, by_name
        for dossier in dossiers:
            for branch, direction in [("main", dossier), *(dossier.get("branches") or {}).items()]:
                if _catalog_kind(direction) != "character":
                    continue
                ref = f"dossier:{dossier['dossier_id']}:{branch}"
                by_ref[ref] = direction
                if branch == "main":
                    by_name[_normalized_character_name(dossier["name"])].append(ref)
        return by_ref, by_name

    cards = {}
    for actor in actors:
        if not isinstance(actor, dict) or not (character := clean_text(actor.get("name"))):
            continue
        name = _normalized_character_name(character)

        def add(rows, source):
            for row in rows:
                if token := clean_text(row.get("name")):
                    key = (name, token)
                    if key not in cards:
                        cards[key] = _card(row, character, source)

        for (owner, _), row in archived.items():
            if owner == name:
                add([row], row["source"])
        ref = actor.get("sourceRef")
        if not ref and actor.get("source") == "installed" and type(actor.get("uid")) is int:
            ref = f"primary_dlc:uid:{actor['uid']}"
        ref = ref if isinstance(ref, str) else ""
        if ref.startswith("primary_chat:actor:"):
            save_ref = ref.split(":", 2)[-1]
            matching = saved().get(_normalized_character_name(save_ref), [])
            if len(matching) == 1:
                add(_skills(matching[0].get("技能")), "最新主存档")
        elif ":uid:" in ref:
            try:
                _, filename, _, entry = worldbook_entry(ref, source_paths=paths)
            except (OSError, ValueError):
                pass
            else:
                add(_entry_skills(entry.get("content")), f"{filename} · UID {entry['uid']}")

        directions, local_names = local()
        local_refs = [ref] if ref in directions else local_names.get(name, [])
        if len(local_refs) == 1:
            direction = directions[local_refs[0]]
            provenance = actor.get("provenance")
            version_id = actor.get("versionId") or (provenance.get("versionId") if isinstance(provenance, dict) else None)
            if ref in directions and version_id:
                _, did, branch = ref.split(":", 2)
                try:
                    direction = service.dossiers.version(did, version_id, branch)
                except (OSError, ValueError):
                    direction = {}
            content, draft = _combat_fields(direction)
            add([*build_group(draft, "skill"), *_entry_skills(content)], "本地编辑稿 · " + local_refs[0])

        matching = saved().get(name, [])
        if len(matching) == 1:
            add(_skills(matching[0].get("技能")), "最新主存档")
        book_refs = installed().get(name, [])
        if len(book_refs) == 1 and book_refs[0] != ref:
            try:
                _, filename, _, entry = worldbook_entry(book_refs[0], source_paths=paths)
            except (OSError, ValueError):
                pass
            else:
                add(_entry_skills(entry.get("content")), f"{filename} · UID {entry['uid']}")

    for key, row in archived.items():
        if key not in cards:
            cards[key] = _card(row, clean_text(row["characterName"]), clean_text(row["source"]))
    return list(cards.values())


def _clip_text(value, limit: int) -> str:
    text = clean_text(value)
    if not text:
        return ""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _snapshot_card(card: dict) -> dict | None:
    if not isinstance(card, dict):
        return None
    owner = _clip_text(card.get("characterName"), _SNAPSHOT_TEXT_LIMITS["characterName"])
    name = _clip_text(card.get("name"), _SNAPSHOT_TEXT_LIMITS["name"])
    source = _clip_text(card.get("source"), _SNAPSHOT_TEXT_LIMITS["source"])
    if not (owner and name and source):
        return None
    out = {"characterName": owner, "name": name, "source": source}
    for field, limit in _SNAPSHOT_TEXT_LIMITS.items():
        if field in out:
            continue
        if text := _clip_text(card.get(field), limit):
            out[field] = text
    power = card.get("power")
    if isinstance(power, (int, float)) and not isinstance(power, bool):
        out["power"] = power
    elif power_text := _clip_text(power, 120):
        out["power"] = power_text
    if isinstance(card.get("powerInTags"), bool):
        out["powerInTags"] = card["powerInTags"]
    tags = []
    for raw_tag in card.get("tags") or ():
        if tag := _clip_text(raw_tag, 160):
            tags.append(tag)
        if len(tags) >= 24:
            break
    if tags:
        out["tags"] = tags
    effects = []
    for raw_effect in _normalize_card_effects(card.get("effects") or card.get("effectsList")):
        ename = _clip_text(raw_effect.get("name"), 120) or "效果"
        etext = _clip_text(raw_effect.get("text"), 6000)
        if etext:
            effects.append({"name": ename, "text": etext})
        if len(effects) >= 24:
            break
    if effects:
        out["effects"] = effects
    return out


def freeze_skill_glossary(service, value, *, limit: int = 160) -> list[dict]:
    """Build and freeze a self-contained skillGlossary snapshot for persistence."""
    cards = skill_glossary(service, value)
    frozen = []
    seen = set()
    for card in cards:
        snap = _snapshot_card(card)
        if not snap:
            continue
        key = (_normalized_character_name(snap["characterName"]), snap["name"])
        if key in seen:
            continue
        seen.add(key)
        frozen.append(snap)
        if len(frozen) >= limit:
            break
    return frozen


def extract_combatant_skill_names(glossary) -> dict[str, list[str]]:
    """Return {characterName: [canonicalSkillName, ...]} from a skillGlossary list."""
    grouped: dict[str, list[str]] = {}
    seen: dict[str, set[str]] = defaultdict(set)
    for card in glossary or ():
        if not isinstance(card, dict):
            continue
        owner = clean_text(card.get("characterName"))
        name = clean_text(card.get("name"))
        if not (owner and name):
            continue
        if name not in seen[owner]:
            seen[owner].add(name)
            grouped.setdefault(owner, []).append(name)
    return grouped


def _iter_report_texts(report) -> list[str]:
    if isinstance(report, str):
        return [report]
    if not isinstance(report, dict):
        return []
    inner = report.get("report", report) if isinstance(report.get("report"), dict) else report
    texts: list[str] = []

    def push(val):
        if isinstance(val, str) and val.strip():
            texts.append(val)

    for key in ("title", "outcome", "requestQuote", "action_info"):
        push(inner.get(key))
    if isinstance(comp := inner.get("comparison"), dict):
        push(comp.get("question"))
        for line in comp.get("adjudications") or ():
            push(line)
    if isinstance(setup := inner.get("setup"), dict):
        push(setup.get("notes"))
    for turn in inner.get("rounds") or ():
        if not isinstance(turn, dict):
            continue
        for act in turn.get("actions") or ():
            if isinstance(act, dict):
                for key in ("action", "result", "ruling"):
                    push(act.get(key))
    for variant in inner.get("variants") or ():
        if not isinstance(variant, dict):
            continue
        for key in ("title", "change", "outcome"):
            push(variant.get(key))
        for turn in variant.get("rounds") or ():
            if isinstance(turn, dict):
                for act in turn.get("actions") or ():
                    if isinstance(act, dict):
                        for key in ("action", "result", "ruling"):
                            push(act.get(key))
    if isinstance(sim := inner.get("simulation"), dict):
        for note in sim.get("customNotes") or ():
            if isinstance(note, str):
                push(note)
            elif isinstance(note, dict):
                push(note.get("topic"))
                push(note.get("summary"))
                for item in note.get("highlights") or ():
                    push(item)
        for line in sim.get("assumptions") or ():
            push(line)
        for case in sim.get("representatives") or ():
            if not isinstance(case, dict):
                continue
            push(case.get("outcome"))
            for turn in case.get("rounds") or ():
                if isinstance(turn, dict):
                    push(turn.get("actionInfo"))
    return texts


def _ignored_report_tokens(report) -> set[str]:
    if not isinstance(report, dict):
        return set()
    inner = report.get("report", report) if isinstance(report.get("report"), dict) else report
    ignored: set[str] = set()
    for actor in _actors(inner, report):
        if isinstance(actor, dict) and (name := clean_text(actor.get("name"))):
            ignored.add(name)
            ignored.add(name.split("·", 1)[0].strip())
    if isinstance(sim := inner.get("simulation"), dict):
        for strategy in sim.get("strategies") or ():
            if isinstance(strategy, dict) and (sname := clean_text(strategy.get("name"))):
                ignored.add(sname)
        for case in sim.get("representatives") or ():
            if isinstance(case, dict) and (ctitle := clean_text(case.get("title"))):
                ignored.add(ctitle)
    return {token for token in ignored if token}


def detect_unmatched_skill_mentions(report, glossary, *, limit: int = 32) -> list[dict]:
    """Detect quoted 「...」/『...』 mentions in report text that miss the skillGlossary."""
    skill_names: list[str] = []
    seen_skills: set[str] = set()
    for card in glossary or ():
        if isinstance(card, dict) and (name := clean_text(card.get("name"))):
            if name not in seen_skills:
                seen_skills.add(name)
                skill_names.append(name)
    ignored = _ignored_report_tokens(report)
    unmatched: list[dict] = []
    seen_mentions: set[str] = set()
    for text in _iter_report_texts(report):
        for match in _QUOTED_MENTION_RE.finditer(text):
            token = clean_text(match.group(1))
            if not token or token in seen_skills or token in ignored or token in seen_mentions:
                continue
            if re.fullmatch(r"[\d\s.%+\-/:：·,，、]+", token):
                continue
            seen_mentions.add(token)
            suggestions = [
                full for full in skill_names
                if token in full or (len(full) >= 2 and full in token)
            ][:4]
            unmatched.append({"mention": token, "suggestions": suggestions})
            if len(unmatched) >= limit:
                return unmatched
    return unmatched


def battle_glossary_receipt(service, report, *, freeze: bool = False) -> dict:
    """Build glossary snapshot + canonical skill names + unmatched mention hints."""
    frozen = freeze_skill_glossary(service, report)
    if freeze and isinstance(report, dict):
        inner = report.get("report", report) if isinstance(report.get("report"), dict) else report
        if not inner.get("skillGlossary"):
            inner["skillGlossary"] = frozen
    return {
        "skillGlossary": frozen,
        "combatantSkillNames": extract_combatant_skill_names(frozen),
        "unmatchedSkillMentions": detect_unmatched_skill_mentions(report, frozen),
    }
