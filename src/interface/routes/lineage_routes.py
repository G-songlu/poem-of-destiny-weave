"""Studio's lineage routes and isolated inspiration drawer."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic, sleep, time
from uuid import uuid4

from src.domain.character.build_fields import ASCENSION_GROUPS, GROUP_KEYS, clean_text, named_rows
from src.protocol.auditor import COST_NUM_RE, POWER_TAG_RE
from src.protocol.combat_guardrail import _number, check_revision
from src.protocol.dossier_guardrail import _combat_fields, check_dossier_revision
from src.protocol.narrative_guardrail import load_life_tier_scale_baseline
from src.protocol.rules_baseline import DEFAULT_TIER_QUALITIES, QUALITY_ORDER
from src.domain.dossier.dossier_store import DossierConflict, dossier_edit_version, draft_dossier, load_dossier, save_dossier, update_dossier_settings
from src.domain.dossier.dossier_worldbook import current_entry
from src.core.safety import ProtectedEntryLockedError, assert_writable_path, filesystem_path, is_protected_oc

_PREFIX = "/api/studio/lineage/"
_CARD_FIELDS = ("skills", "equipment", "ascensions")
_KINDS = {"skill": "skills", "equipment": "equipment", **dict.fromkeys(ASCENSION_GROUPS, "ascensions")}
_PERSONA_KINDS = frozenset({"quote", "trait", "story", "relation", "concept", "rejected"})
_BUCKETS = frozenset({"combat", "persona"})
_ASCENSION_LABELS = {"element": "要素", "power": "权能", "law": "法则", "divinity": "神位", "domain": "神国"}
_ASCENSION_DEFAULT_TIERS = {"element": 4, "power": 5, "law": 6, "divinity": 7, "domain": 7}
_RESCALE_RULE_IDS = frozenset({
    "A-TIER-QUALITY-CAP",
    "A-02-SKILL-POWER",
    "A-SKILL-POWER-FORMAT",
    "A-02-SKILL-COST",
    "A-03-AFFIX-CAP",
    "A-GEAR-STAT-RANGE",
    "A-HOLDING-TIER",
    "A-HOLDING-QUALITY",
    "A-DISTANCE-QUALITY-CAP",
    "A-DISTANCE-LAYER",
    "A-MOVE-CAP",
})
_SOURCE_ONLY_FIELDS = frozenset("""
    compliance compliancesummary review reviewlevel reviewgrade findings redcards activeprotocol powerintags
    exception exceptions exceptionreason acceptedexception acceptedexceptions designanchors userquote sourcequote
    dossierid branchid versionid operationid operations revision expectedrevision confirmedbyuser
    sourceref contentsha256 viewurl tavernbinding lineageorigin protected sourceprotected allowprotectedoc
    cansave saveblockedreason permission permissions authorization auth ownerid
    承载依据 附加依据 越阶说明 已确认例外 核心设计锚点 合规审阅
""".split())
_UNSAFE_OBJECT_KEYS = {"__proto__", "constructor", "prototype"}
_PREVIEW_KEY = secrets.token_bytes(32)
_PREVIEW_SECONDS = 600
_LEVELS = {"green": 0, "yellow": 1, "red": 2}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"请选择有效的{label}。")
    return value


def _drawer_path(service):
    return assert_writable_path(service.dossiers.dossiers_dir.parent / "inspiration_drawer.json")


def _infer_bucket(item):
    bucket = item.get("bucket")
    if bucket in _BUCKETS:
        return bucket
    return "combat" if item.get("kind") in _KINDS else "persona"


def _infer_format_state(item):
    if _infer_bucket(item) == "combat":
        card = item.get("card")
        return "formalized" if isinstance(card, dict) and bool(card) else "memo"
    return "memo"


def _normalize_drawer_item(item):
    normalized = dict(item)
    normalized["bucket"] = _infer_bucket(normalized)
    normalized["formatState"] = _infer_format_state(normalized)
    return normalized


def _derive_title(content: str) -> str:
    stripped = content.strip()
    first_line = next((line.strip() for line in stripped.splitlines() if line.strip()), "")
    return first_line[:36] + ("…" if len(first_line) > 36 else "")


def _validate_source_tier(raw_tier):
    if raw_tier is None or raw_tier == "":
        return None
    if type(raw_tier) is not int or not 1 <= raw_tier <= 7:
        raise ValueError("来源生命层级须为 1 至 7 的整数。")
    return raw_tier


def _read_items(path):
    try:
        raw = json.loads(filesystem_path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if (not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("items"), list)
            or any(not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in raw["items"])):
        raise ValueError("灵感抽屉文件格式有误，请先恢复有效的备份。")
    return [_normalize_drawer_item(item) for item in raw["items"]]


def _replace_with_retry(temporary: Path, target: Path) -> None:
    deadline = monotonic() + 0.5
    while True:
        try:
            os.replace(filesystem_path(temporary), filesystem_path(target))
            return
        except OSError as exc:
            if (not isinstance(exc, PermissionError) and getattr(exc, "winerror", None) not in {5, 32, 33}) or monotonic() >= deadline:
                raise
            sleep(0.02)


def _write_items(path, items):
    temporary = None
    try:
        parent = filesystem_path(path.parent)
        parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=parent, suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write((json.dumps({"version": 1, "items": items}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


_DRAWER_LOCK = Lock()


@contextmanager
def _drawer_change(service):
    path = _drawer_path(service)
    lock = filesystem_path(assert_writable_path(path.with_suffix(".lock.sqlite3")))
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _DRAWER_LOCK, closing(sqlite3.connect(lock, timeout=20)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        items = _read_items(path)
        yield items
        _write_items(path, items)


def _item(items, item_id):
    if not isinstance(item_id, str) or not re.fullmatch(r"insp_[a-f0-9]{32}", item_id):
        raise ValueError("请选择要操作的一条灵感。")
    for item in items:
        if item["id"] == item_id:
            return item
    raise FileNotFoundError("找不到这条灵感，可能已从抽屉移除。")


def _metadata(body, item=None):
    previous = item or {}
    raw_tags = body["tags"] if "tags" in body and body["tags"] is not None else previous.get("tags", [])
    if isinstance(raw_tags, str):
        tags = [part.strip() for part in re.split(r"[、，,]", raw_tags) if part.strip()]
    else:
        tags = raw_tags
    note = body["note"] if "note" in body and body["note"] is not None else previous.get("note", "")
    if (not isinstance(tags, list) or len(tags) > 12 or any(
            not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 30 or len(tag.splitlines()) != 1
            for tag in tags)):
        raise ValueError("标签最多 12 个，每个限 30 字并写在同一行。")
    if not isinstance(note, str) or len(note.strip()) > 240 or len(note.strip().splitlines()) > 1:
        raise ValueError("灵感备注请写成不超过 240 字的一句话。")
    return {"tags": list(dict.fromkeys(tag.strip() for tag in tags)), "note": note.strip()}


def _cards(plan):
    for field in _CARD_FIELDS:
        for row in plan.get(field) or ():
            if not isinstance(row, dict):
                continue
            kind = {"skills": "skill", "equipment": "equipment"}.get(field, row.get("kind"))
            if kind in _KINDS and (name := clean_text(row.get("name"))):
                yield {"kind": kind, "name": name, "card": row}


def _is_source_only(key):
    return key in _UNSAFE_OBJECT_KEYS or re.sub(r"[\s_-]+", "", key).casefold() in _SOURCE_ONLY_FIELDS


def _copy_card_data(value):
    if isinstance(value, dict):
        return {key: _copy_card_data(item) for key, item in value.items() if not _is_source_only(key)}
    if isinstance(value, list):
        return [_copy_card_data(item) for item in value]
    return value


def _fragment_card(kind, card):
    # A build card may carry creator-authored conditions outside the canonical fields.
    # Carry those as JSON data and recompute review and permission for the destination.
    result = _copy_card_data(card)
    result["name"] = clean_text(card["name"])
    if not result.get("description") and (description := clean_text(card.get("desc"))):
        result["description"] = description
    if kind != "equipment" and not result.get("costText") and (cost := clean_text(card.get("cost") or card.get("consume"))):
        result["costText"] = cost
    result["kind"] = kind
    # The shared ascension parser also exposes some authored fields as named effects.
    # Remove source-only rows in that view along with the original fields.
    for key in ("effects", "effectsList", "效果"):
        if isinstance(result.get(key), list):
            result[key] = [effect for effect in result[key] if not isinstance(effect, dict) or not any(
                _is_source_only(part) for part in clean_text(effect.get("name") or effect.get("key")).split(" · "))]
    return result


def _authored_rows(draft, kind):
    if kind in GROUP_KEYS:
        for source in (draft, draft.get("持有") or draft.get("holdings")):
            if isinstance(source, dict):
                for key in GROUP_KEYS[kind]:
                    if rows := named_rows(source.get(key)):
                        return rows
        return []
    aliases = {kind, *ASCENSION_GROUPS[kind]}
    return [row for row in named_rows(draft.get("ascensions"))
            if clean_text(row.get("kind")) in aliases or clean_text(row.get("type")) in aliases]


def _retain_authored_effects(card, authored):
    raw = authored.get("effects")
    normalized = card.get("effects")
    if isinstance(raw, list) and isinstance(normalized, list):
        details = {clean_text(row.get("name") or row.get("key")) or str(index): row
                   for index, row in enumerate(raw) if isinstance(row, dict)}
        return {**card, "effects": [{**details.get(effect["name"], {}), **effect} for effect in normalized]}
    if isinstance(raw, dict) and "效果" not in card and any(isinstance(value, (dict, list)) for value in raw.values()):
        return {**card, "效果": raw}
    return card


def _source_cards(service, ref, *, retain_authored_effects=False):
    from src.domain.character.lineage_engine import resolve_node

    if not isinstance(ref, (dict, str)):
        raise ValueError("请选择要收入灵感的来源版本。")
    resolved = resolve_node(service, ref)
    node, plan = resolved["node"], resolved["plan"]
    source = {key: node.get(key) for key in ("id", "kind", "name", "lifeTier", "label", "dossierId", "branchId",
                                             "versionId", "sourceRef")
              if node.get(key) is not None}
    items = list(_cards(plan or {}))
    if retain_authored_effects:
        draft = resolved["direction"].get("structured_draft") or {}
        authored_rows = {kind: {clean_text(row.get("name") or row.get("名称")): row
                                for row in _authored_rows(draft, kind)}
                         for kind in {item["kind"] for item in items}}
        for item in items:
            authored = authored_rows[item["kind"]].get(item["name"], {})
            item["card"] = _retain_authored_effects(item["card"], authored)
    return {"source": source, "items": items}


def _norm_dedup_text(value) -> str:
    return re.sub(r"\s+", " ", clean_text(value)).casefold()


def _same_combat_card(existing: dict, candidate: dict) -> bool:
    if _infer_bucket(existing) != "combat" or _infer_bucket(candidate) != "combat":
        return False
    ex_kind = _norm_dedup_text(existing.get("kind"))
    cand_kind = _norm_dedup_text(candidate.get("kind"))
    ex_name = _norm_dedup_text(existing.get("name"))
    cand_name = _norm_dedup_text(candidate.get("name"))
    if not ex_kind or not ex_name or ex_kind != cand_kind or ex_name != cand_name:
        return False
    ex_src = existing.get("source") if isinstance(existing.get("source"), dict) else {}
    cand_src = candidate.get("source") if isinstance(candidate.get("source"), dict) else {}
    ex_ref = _norm_dedup_text(ex_src.get("sourceRef"))
    cand_ref = _norm_dedup_text(cand_src.get("sourceRef"))
    ex_did = _norm_dedup_text(ex_src.get("dossierId"))
    cand_did = _norm_dedup_text(cand_src.get("dossierId"))
    if ex_ref or cand_ref or ex_did or cand_did:
        if ex_ref and cand_ref:
            return ex_ref == cand_ref
        if ex_did and cand_did:
            return ex_did == cand_did
        return False
    return _norm_dedup_text(ex_src.get("name")) == _norm_dedup_text(cand_src.get("name"))


def _drawer_add_free(service, body):
    raw_bucket = body.get("bucket")
    raw_card = body.get("card")
    raw_kind = clean_text(body.get("kind"))
    has_card = isinstance(raw_card, dict) and bool(raw_card)
    if raw_card is not None and not isinstance(raw_card, dict):
        raise ValueError("构筑卡片（card）须为对象格式。")

    if raw_bucket is not None:
        if raw_bucket not in _BUCKETS:
            raise ValueError("灵感分区须为 combat（战斗机制灵感）或 persona（人设与设定片段）。")
        bucket = raw_bucket
    elif has_card:
        bucket = "combat"
    elif raw_kind in _KINDS:
        bucket = "combat"
    else:
        bucket = "persona"

    source_tier = _validate_source_tier(body.get("sourceTier"))

    source_name = clean_text(body.get("sourceName")) or ("自由构思" if bucket == "combat" else "聊天脑暴")
    if len(source_name) > 160:
        raise ValueError("来源名称请写在 160 字以内。")
    source_label = clean_text(body.get("sourceLabel")) or "自由收录"
    if len(source_label) > 80:
        raise ValueError("来源标注请写在 80 字以内。")
    source = {"kind": "free", "name": source_name, "label": source_label}
    if source_tier is not None:
        source["lifeTier"] = source_tier
    if did := clean_text(body.get("dossierId")):
        source["dossierId"] = did
    if ref := clean_text(body.get("sourceRef")):
        source["sourceRef"] = ref

    now = _now()
    if bucket == "persona":
        kind = raw_kind or "concept"
        if kind not in _PERSONA_KINDS:
            raise ValueError("人设与设定片段类型须为 quote / trait / story / relation / concept / rejected。")
        content = body.get("content")
        if not isinstance(content, str) or not content.strip() or len(content.strip()) > 4000:
            raise ValueError("请填写 1 至 4000 字的灵感正文。")
        name = clean_text(body.get("name") or body.get("title")) or _derive_title(content)
        if len(name) > 160:
            raise ValueError("灵感标题请写在 160 字以内。")
        item = _normalize_drawer_item({
            "id": f"insp_{uuid4().hex}",
            "bucket": "persona",
            "kind": kind,
            "name": name,
            "content": content.strip(),
            "card": {},
            "source": source,
            **_metadata(body),
            "createdAt": now,
            "updatedAt": now,
        })
    else:
        kind = raw_kind or "skill"
        if kind not in _KINDS:
            raise ValueError("战斗机制灵感类型须为 skill / equipment / element / power / law / divinity / domain。")
        if has_card:
            name = clean_text(body.get("name") or body.get("title") or raw_card.get("name") or raw_card.get("名称"))
            if not name or len(name) > 160:
                raise ValueError("请填写 1 至 160 字的战斗机制名称。")
            clean_card = _fragment_card(kind, {**raw_card, "name": name})
            extra_content = body.get("content")
            content_field = {}
            if extra_content is not None:
                if not isinstance(extra_content, str) or len(extra_content.strip()) > 4000:
                    raise ValueError("灵感正文请控制在 4000 字以内。")
                if extra_content.strip():
                    content_field["content"] = extra_content.strip()
            item = _normalize_drawer_item({
                "id": f"insp_{uuid4().hex}",
                "bucket": "combat",
                "kind": kind,
                "name": name,
                **content_field,
                "card": clean_card,
                "source": source,
                **_metadata(body),
                "createdAt": now,
                "updatedAt": now,
            })
        else:
            content = body.get("content")
            if not isinstance(content, str) or not content.strip() or len(content.strip()) > 4000:
                raise ValueError("请填写 1 至 4000 字的灵感正文，或提供正式构筑卡片。")
            name = clean_text(body.get("name") or body.get("title")) or _derive_title(content)
            if len(name) > 160:
                raise ValueError("灵感标题请写在 160 字以内。")
            item = _normalize_drawer_item({
                "id": f"insp_{uuid4().hex}",
                "bucket": "combat",
                "kind": kind,
                "name": name,
                "content": content.strip(),
                "card": {},
                "source": source,
                **_metadata(body),
                "createdAt": now,
                "updatedAt": now,
            })
    deduplicated = False
    with _drawer_change(service) as items:
        existing = next((row for row in items if _same_combat_card(row, item)), None) if bucket == "combat" else None
        if existing is not None:
            item = existing
            deduplicated = True
        else:
            items.insert(0, item)
        snapshot = list(items)
    return {"item": item, "items": snapshot, "deduplicated": deduplicated}


def _drawer_add(service, body):
    if body.get("node") is None or body.get("node") == "":
        return _drawer_add_free(service, body)
    source_cards = _source_cards(service, body.get("node"), retain_authored_effects=True)
    selected = next((row for row in source_cards["items"]
                     if row["kind"] == body.get("kind") and row["name"] == body.get("name")), None)
    if selected is None:
        raise FileNotFoundError("在所选版本里找不到这一项战斗能力。")
    now = _now()
    item = _normalize_drawer_item({
        "id": f"insp_{uuid4().hex}",
        "bucket": "combat",
        "kind": selected["kind"],
        "name": selected["name"],
        "card": _fragment_card(selected["kind"], selected["card"]),
        "source": source_cards["source"],
        **_metadata(body),
        "createdAt": now,
        "updatedAt": now,
    })
    deduplicated = False
    with _drawer_change(service) as items:
        existing = next((row for row in items if _same_combat_card(row, item)), None)
        if existing is not None:
            item = existing
            deduplicated = True
        else:
            items.insert(0, item)
        snapshot = list(items)
    return {"item": item, "items": snapshot, "deduplicated": deduplicated}


def _drawer_to_dossier(service, body):
    """将单条灵感（战斗机制卡或人设片段）一键创建为新的本地角色档。"""
    body = _object(body, "转建角色档参数")
    item = _item(_read_items(_drawer_path(service)), body.get("itemId"))
    bucket = _infer_bucket(item)

    raw_life_tier = body.get("lifeTier")
    raw_target_tier = body.get("targetTier")
    parsed_life = _validate_source_tier(raw_life_tier)
    parsed_target = _validate_source_tier(raw_target_tier)
    if parsed_life is not None and parsed_target is not None and parsed_life != parsed_target:
        raise ValueError("lifeTier 与 targetTier 不一致，请只填写一个目标生命层级。")
    explicit_tier = parsed_target if parsed_target is not None else parsed_life

    raw_name = body.get("name")
    if raw_name is not None and str(raw_name).strip():
        char_name = clean_text(str(raw_name))
        if not char_name or len(char_name) > 160 or len(char_name.splitlines()) != 1:
            raise ValueError("角色名请写成 1 至 160 字的单行名称。")
    else:
        base_title = clean_text(item.get("name"))
        if bucket == "combat":
            char_name = f"{base_title} · 构思草稿" if base_title else "未命名角色草稿"
        else:
            char_name = f"{base_title} · 角色草稿" if base_title else "未命名角色草稿"
        char_name = char_name[:160]

    note_text = clean_text(item.get("note"))
    if bucket == "combat":
        kind = item.get("kind") if item.get("kind") in _KINDS else "skill"
        group = _KINDS[kind]
        source_tier = _validate_source_tier((item.get("source") or {}).get("lifeTier"))
        default_tier = _ASCENSION_DEFAULT_TIERS.get(kind, 3)
        tier = explicit_tier if explicit_tier is not None else (source_tier if source_tier is not None else default_tier)

        rescaled = False
        rescale_guide = None
        raw_card = item.get("card")
        if isinstance(raw_card, dict) and raw_card:
            card = _fragment_card(kind, raw_card)
            if body.get("adjustments"):
                _adjust_borrowed_card(kind, card, body.get("adjustments"))
                rescaled = True
            elif explicit_tier is not None and kind in {"skill", "equipment"}:
                baseline = service.dossiers.protocol_baseline()
                preview_compliance = {"level": "green", "findings": []}
                guide = _build_rescale_guide(item, card, kind, {"lifeTier": tier}, preview_compliance, baseline)
                rescale_guide = guide
                auto_edits = {}
                if guide.get("qualityOverCap") and guide.get("targetQualityCap") in QUALITY_ORDER:
                    auto_edits["quality"] = guide["targetQualityCap"]
                power_cmp = guide.get("powerComparison") or {}
                if power_cmp.get("overCap") and power_cmp.get("targetCapMax") is not None:
                    auto_edits["power"] = power_cmp["targetCapMax"]
                cost_cmp = guide.get("costComparison") or {}
                if kind == "skill" and cost_cmp.get("suggestedCost"):
                    auto_edits["costText"] = cost_cmp["suggestedCost"]
                if auto_edits:
                    _adjust_borrowed_card(kind, card, auto_edits)
                    rescaled = True
        else:
            fallback_type = (
                "主动" if kind == "skill"
                else ("武器" if kind == "equipment" else _ASCENSION_LABELS.get(kind, kind))
            )
            card = {
                "name": clean_text(item.get("name")) or "未命名能力",
                "kind": kind,
                "type": fallback_type,
                "description": clean_text(item.get("content")) or clean_text(item.get("name")),
            }

        structured_draft = {"lifeTier": tier, group: [card]}
        tagline = note_text[:120] if note_text else f"以「{item['name']}」起手的第 {tier} 阶角色构思"
        dossier = draft_dossier(char_name, tagline=tagline, standalone_generic=True, combat_enabled=True)
        dossier["formal_markdown"] = ""
        dossier["structured_draft"] = structured_draft
        dossier["lifeTier"] = tier

        first = dossier["versions"][0]
        first["formal_markdown"] = ""
        first["structured_draft"] = deepcopy(structured_draft)
        first["combat_enabled"] = True
        first["lifeTier"] = tier
        reason = f"从灵感抽屉「{item['name']}」一键建档（第 {tier} 阶 · 先战斗机制起手）"
        if rescaled:
            reason += "，已按目标层级折算参数"
        first["reason"] = reason
        review = check_dossier_revision(dossier, service.dossiers.protocol_baseline)
        if review is not None:
            first["compliance"] = review
        save_dossier(dossier, dossiers_dir=service.dossiers.dossiers_dir, new=True, combat_prechecked=True)

        did = dossier["dossier_id"]
        url = f"/?dossier={did}&tab=combat"
        payload = {
            "dossierId": did,
            "name": dossier["name"],
            "kind": "character",
            "bucket": "combat",
            "lifeTier": tier,
            "targetTab": "combat",
            "url": url,
            "viewURL": f"http://127.0.0.1:{service.port}{url}",
            "itemId": item["id"],
            "rescaled": rescaled,
        }
        if rescale_guide is not None:
            payload["rescaleGuide"] = rescale_guide
        return payload

    content = clean_text(item.get("content")) or clean_text(item.get("name"))
    tagline = note_text[:120] if note_text else f"源自灵感抽屉人设片段「{item['name']}」"
    dossier = draft_dossier(char_name, tagline=tagline, standalone_generic=True, combat_enabled=False)
    dossier["formal_markdown"] = content
    if explicit_tier is not None:
        dossier["lifeTier"] = explicit_tier

    first = dossier["versions"][0]
    first["formal_markdown"] = content
    first["combat_enabled"] = False
    if explicit_tier is not None:
        first["lifeTier"] = explicit_tier
    first["reason"] = f"从灵感抽屉人设片段「{item['name']}」一键建档"
    save_dossier(dossier, dossiers_dir=service.dossiers.dossiers_dir, new=True, combat_prechecked=True)

    did = dossier["dossier_id"]
    url = f"/?dossier={did}"
    return {
        "dossierId": did,
        "name": dossier["name"],
        "kind": "character",
        "bucket": "persona",
        "lifeTier": explicit_tier,
        "targetTab": "persona",
        "url": url,
        "viewURL": f"http://127.0.0.1:{service.port}{url}",
        "itemId": item["id"],
    }


def _drawer_update(service, body):
    with _drawer_change(service) as items:
        item = _item(items, body.get("itemId"))
        idx = items.index(item)
        updated = dict(item)
        current_bucket = _infer_bucket(updated)
        current_state = _infer_format_state(updated)

        raw_card = body.get("card")
        if "card" in body and raw_card is not None and not isinstance(raw_card, dict):
            raise ValueError("构筑卡片（card）须为对象格式。")
        has_new_card = isinstance(raw_card, dict) and bool(raw_card)

        target_bucket = current_bucket
        if "bucket" in body and body["bucket"] is not None:
            if body["bucket"] not in _BUCKETS:
                raise ValueError("灵感分区须为 combat（战斗机制灵感）或 persona（人设与设定片段）。")
            if body["bucket"] == "persona" and (current_state == "formalized" or has_new_card):
                raise ValueError("已按协议规格化的战斗构筑卡包含结构化面板，不支持直接转为纯人设片段；如需保留文字构思请另记一条人设灵感。")
            target_bucket = body["bucket"]
        elif has_new_card and current_bucket != "combat":
            target_bucket = "combat"

        valid_kinds = _KINDS if target_bucket == "combat" else _PERSONA_KINDS
        raw_kind = clean_text(body.get("kind")) if "kind" in body and body.get("kind") is not None else ""
        if raw_kind:
            if raw_kind not in valid_kinds:
                if target_bucket == "combat":
                    raise ValueError("战斗机制灵感类型须为 skill / equipment / element / power / law / divinity / domain。")
                raise ValueError("人设与设定片段类型须为 quote / trait / story / relation / concept / rejected。")
            target_kind = raw_kind
        else:
            existing_kind = updated.get("kind")
            if existing_kind in valid_kinds:
                target_kind = existing_kind
            else:
                target_kind = "skill" if target_bucket == "combat" else "concept"

        will_be_formalized = target_bucket == "combat" and (has_new_card or current_state == "formalized")

        if "content" in body and body["content"] is not None:
            raw_content = body["content"]
            if not isinstance(raw_content, str):
                raise ValueError("请填写 1 至 4000 字的灵感正文。")
            trimmed_content = raw_content.strip()
            if len(trimmed_content) > 4000:
                raise ValueError("灵感正文请控制在 4000 字以内。")
            if not will_be_formalized and not trimmed_content:
                raise ValueError("便笺正文不能为空，请填写 1 至 4000 字。")
            if trimmed_content:
                updated["content"] = trimmed_content
            else:
                updated.pop("content", None)
        elif target_bucket == "persona" and not clean_text(updated.get("content")):
            raise ValueError("人设与设定片段需要填写 1 至 4000 字的正文。")

        has_explicit_name = ("name" in body and body["name"] is not None) or ("title" in body and body["title"] is not None)
        explicit_name = clean_text(body["name"] if "name" in body and body["name"] is not None else body.get("title")) if has_explicit_name else ""
        card_embedded_name = clean_text(raw_card.get("name") or raw_card.get("名称")) if has_new_card else ""
        if has_explicit_name:
            if explicit_name:
                target_name = explicit_name
            elif clean_text(updated.get("content")):
                target_name = _derive_title(updated["content"])
            elif card_embedded_name:
                target_name = card_embedded_name
            else:
                raise ValueError("请填写 1 至 160 字的灵感标题。")
        else:
            if has_new_card and card_embedded_name:
                target_name = card_embedded_name
            else:
                target_name = clean_text(updated.get("name")) or (
                    _derive_title(updated["content"]) if clean_text(updated.get("content")) else ""
                )
        if not target_name or len(target_name) > 160:
            raise ValueError("灵感标题请写在 1 至 160 字以内。")

        if has_new_card:
            updated["card"] = _fragment_card(target_kind, {**raw_card, "name": target_name})
        elif current_state == "formalized" and isinstance(updated.get("card"), dict) and updated["card"]:
            card_copy = dict(updated["card"])
            if has_explicit_name:
                card_copy["name"] = target_name
            card_copy["kind"] = target_kind
            updated["card"] = card_copy
        elif target_bucket == "persona" or not isinstance(updated.get("card"), dict):
            updated["card"] = {}

        if "sourceName" in body or "sourceTier" in body:
            source = dict(updated.get("source") or {"kind": "free", "name": "自由收录", "label": "自由收录"})
            if "sourceName" in body and body["sourceName"] is not None:
                sname = clean_text(body["sourceName"])
                if len(sname) > 160:
                    raise ValueError("来源名称请写在 160 字以内。")
                source["name"] = sname or ("自由构思" if target_bucket == "combat" else "聊天脑暴")
            if "sourceTier" in body:
                tier_val = _validate_source_tier(body["sourceTier"])
                if tier_val is None:
                    source.pop("lifeTier", None)
                else:
                    source["lifeTier"] = tier_val
            updated["source"] = source

        updated.update(
            bucket=target_bucket,
            kind=target_kind,
            name=target_name,
            **_metadata(body, updated),
            updatedAt=_now(),
        )
        normalized = _normalize_drawer_item(updated)
        items[idx] = normalized
    return {"item": normalized}


def _drawer_delete(service, body):
    item_id = body.get("itemId") or body.get("id")
    with _drawer_change(service) as items:
        item = _item(items, item_id)
        items.remove(item)
    return {"itemId": item["id"], "id": item["id"], "deleted": True}


def _target(service, body):
    from src.domain.character.lineage_engine import resolve_node

    if "target" in body:
        ref = _object(body["target"], "目标角色")
        if "targetTier" in body:
            raise ValueError("请选择目标角色或仅按层级预演。")
        if set(ref) == {"sourceRef"}:
            resolved = resolve_node(service, ref)
            node, plan = resolved["node"], resolved["plan"]
            if not plan or node.get("lifeTier") not in range(1, 8):
                raise ValueError("现装条目缺少可识别的生命层级或构筑。")
            return {"sourceRef": node["sourceRef"], "versionId": node["versionId"], "name": node["name"],
                    "lifeTier": node["lifeTier"], "canSave": False}, plan, None
        if not isinstance(ref.get("dossierId"), str) or set(ref) - {"dossierId", "branchId"}:
            raise ValueError("请选择本地角色当前草稿作为借用目标。")
        dossier = load_dossier(ref["dossierId"], dossiers_dir=service.dossiers.dossiers_dir)
        node_ref = {"dossierId": ref["dossierId"], "branchId": ref.get("branchId", "main")}
        resolved = resolve_node(service, node_ref)
        node = resolved["node"]
        tier = node.get("lifeTier")
        if type(tier) is not int or not 1 <= tier <= 7:
            raise ValueError("目标角色还缺少第 1 至第 7 层级的有效生命层级。")
        target = {**node_ref, "name": node["name"], "lifeTier": tier, "canSave": False}
        return target, resolved["plan"] or {}, dossier
    tier = body.get("targetTier")
    if type(tier) is not int or not 1 <= tier <= 7:
        raise ValueError("请选择第 1 至第 7 生命层级。")
    return {"lifeTier": tier, "canSave": False}, {}, None


def _draft_to_save(service, target, dossier, group, card, existing):
    if dossier is None:
        return None, "按层级预演可生成片段。选定本地角色后才可存入草稿。"
    if target["branchId"] != "main":
        return None, "这条支线可生成借用片段，供继续编辑。"
    if dossier.get("worldbook_body_literal") or "<%" in (dossier.get("formal_markdown") or ""):
        return None, "这个角色的完整酒馆条目需一起修订，可先生成片段。"
    if existing is not None:
        return None, "目标角色已有同名条目，可生成片段再决定如何融合。"
    draft = dossier.get("structured_draft")
    if not isinstance(draft, dict) or not draft or dossier.get("event_graph"):
        return None, "这份档案没有可直接追加的角色构筑，可生成片段。"
    rows = draft.get(group, [])
    has_canonical_list = isinstance(draft.get(group), list)
    alternate = {
        "skills": tuple(k for k in GROUP_KEYS["skill"] if k != "skills"),
        "equipment": tuple(k for k in GROUP_KEYS["equipment"] if k not in {"equipment", "gears"})
        if has_canonical_list else (*tuple(k for k in GROUP_KEYS["equipment"] if k != "equipment"), "gears"),
        "ascensions": () if has_canonical_list else (
            "登神长阶", "ascension", "stairName", "powerName", "lawName", "throneName", "domainName",
            *(key for keys in ASCENSION_GROUPS.values() for key in keys),
        ),
    }[group]
    if not isinstance(rows, list) or any(draft.get(key) for key in (*alternate, "持有", "holdings")):
        return None, "这份构筑以另一种格式记录，可生成片段继续编辑。"
    updated = {**draft, group: [*rows, deepcopy(card)]}
    if group == "equipment" and isinstance(draft.get("gears"), list):
        updated["gears"] = [*draft["gears"], deepcopy(card)]
    return updated, ""


def _tier_display_info(tier: int | None, baseline: dict, scale_baseline: dict) -> dict:
    if type(tier) is not int or not 1 <= tier <= 7:
        return {"tier": None, "label": "层级未记载", "levelRange": "", "rangeScale": "", "benchmark": ""}
    info = (scale_baseline.get("tiers") or {}).get(tier) or {}
    raw_name = str(info.get("name") or "")
    suffix = raw_name.split("_", 1)[1] if "_" in raw_name else raw_name
    label = f"第 {tier} 阶 · {suffix}" if suffix else f"第 {tier} 阶"
    levels = (baseline.get("tier_levels") or {}).get(str(tier)) or info.get("level_range")
    level_range = f"Lv.{levels[0]}" if isinstance(levels, list) and len(levels) == 2 and levels[0] == levels[1] else (
        f"Lv.{levels[0]}-{levels[1]}" if isinstance(levels, list) and len(levels) == 2 else ""
    )
    return {
        "tier": tier,
        "label": label,
        "levelRange": level_range,
        "rangeScale": str(info.get("range_scale") or ""),
        "benchmark": str(info.get("benchmark") or ""),
    }


def _extract_card_power(kind: str, card: dict) -> float | None:
    if kind == "skill":
        if (val := _number(card.get("power"))) is not None:
            return val
        for tag in card.get("tags") or ():
            if isinstance(tag, str) and (match := POWER_TAG_RE.search(tag)):
                return float(match.group(1))
        return None
    if kind == "equipment":
        nums = [v for k in ("attack", "defense", "攻击", "防御") if (v := _number(card.get(k))) is not None]
        if nums:
            return max(nums)
        for tag in card.get("tags") or ():
            if isinstance(tag, str) and (m := re.search(r"(?:攻击|防御)\s*[:：]\s*(\d+(?:\.\d+)?)", tag)):
                nums.append(float(m.group(1)))
        return max(nums) if nums else None
    return None


def _build_rescale_guide(item: dict, card: dict, kind: str, target: dict, compliance: dict, baseline: dict) -> dict:
    scale_baseline = load_life_tier_scale_baseline()
    target_tier = target["lifeTier"]
    source_tier = (item.get("source") or {}).get("lifeTier")
    if type(source_tier) is not int or not 1 <= source_tier <= 7:
        source_tier = None

    src_info = _tier_display_info(source_tier, baseline, scale_baseline)
    tgt_info = _tier_display_info(target_tier, baseline, scale_baseline)

    tier_qualities = baseline.get("tier_qualities") or DEFAULT_TIER_QUALITIES
    target_quality_cap = tier_qualities.get(str(target_tier)) or DEFAULT_TIER_QUALITIES.get(str(target_tier), "普通")
    raw_quality = clean_text(card.get("quality"))
    source_quality = raw_quality if raw_quality in QUALITY_ORDER else (raw_quality or None)
    quality_over_cap = bool(
        source_quality in QUALITY_ORDER
        and target_quality_cap in QUALITY_ORDER
        and QUALITY_ORDER.index(source_quality) > QUALITY_ORDER.index(target_quality_cap)
    )

    q_caps = (baseline.get("quality_limits") or {}).get(target_quality_cap) or {}
    source_power = _extract_card_power(kind, card)
    cap_span = q_caps.get("skill_power") if kind == "skill" else (q_caps.get("gear_stat") if kind == "equipment" else None)
    target_cap_range = [cap_span[0], cap_span[1]] if isinstance(cap_span, (list, tuple)) and len(cap_span) == 2 else None
    target_cap_max = target_cap_range[1] if target_cap_range else None
    power_over_cap = bool(source_power is not None and target_cap_max is not None and source_power > target_cap_max)
    if target_cap_range:
        metric_name = "装备攻防" if kind == "equipment" else "技能威力"
        if power_over_cap:
            power_note = (f"原{metric_name} {source_power:g} 超出目标常规品质（{target_quality_cap}）上限 "
                          f"{target_cap_range[0]:g}–{target_cap_range[1]:g}。")
        elif source_power is not None:
            power_note = (f"原{metric_name} {source_power:g} 位于目标常规品质（{target_quality_cap}）区间 "
                          f"{target_cap_range[0]:g}–{target_cap_range[1]:g} 内。")
        else:
            power_note = f"目标常规品质（{target_quality_cap}）{metric_name}区间为 {target_cap_range[0]:g}–{target_cap_range[1]:g}。"
    else:
        power_note = "登神能力不走常规技能威力表，须按官方登神长阶与层级门控核对。"
    power_comparison = {
        "sourcePower": source_power,
        "targetCapRange": target_cap_range,
        "targetCapMax": target_cap_max,
        "overCap": power_over_cap,
        "note": power_note,
    }

    source_cost = clean_text(card.get("costText") or card.get("cost"))
    if kind == "skill":
        cost_span = q_caps.get("skill_cost")
        target_cost_ref = (
            f"目标常规品质（{target_quality_cap}）MP/SP 参考消耗 {cost_span[0]:g}–{cost_span[1]:g}"
            if isinstance(cost_span, (list, tuple)) and len(cost_span) == 2
            else f"按目标品质（{target_quality_cap}）技能消耗表核对"
        )
    elif kind in ASCENSION_GROUPS:
        cn_kind = _ASCENSION_LABELS[kind]
        asc_cost = ((baseline.get("ascension_tiers") or {}).get(cn_kind) or {}).get("cost") or ""
        target_cost_ref = f"官方登神长阶（{cn_kind}）参考消耗：{asc_cost}" if asc_cost else f"按官方《登神长阶》核对{cn_kind}代价"
    else:
        target_cost_ref = "装备通常为常驻被动，若含主动效果按对应品质消耗核对"
    cost_comparison = {"sourceCost": source_cost, "targetReference": target_cost_ref}

    if kind == "skill" and isinstance(cost_span, (list, tuple)) and len(cost_span) == 2:
        costs = [m for m in COST_NUM_RE.finditer(source_cost) if (m[2] or m[3]).upper() in {"MP", "SP"}]
        # A single stated resource has an unambiguous target. Mixed costs keep their authored split for manual review.
        if len(costs) == 1:
            entry = costs[0]
            start, end = entry.span(1 if entry[1] else 4)
            raw = float(source_cost[start:end])
            suggested = min(max(raw, cost_span[0]), cost_span[1])
            if suggested != raw:
                cost_comparison["suggestedCost"] = source_cost[:start] + f"{suggested:g}" + source_cost[end:]

    ascension_gate = None
    if kind in ASCENSION_GROUPS:
        cn_kind = _ASCENSION_LABELS[kind]
        asc_meta = (baseline.get("ascension_tiers") or {}).get(cn_kind) or {}
        req_tier = int(asc_meta.get("min_tier") or _ASCENSION_DEFAULT_TIERS[kind])
        req_level = int(asc_meta.get("min_level") or (req_tier - 1) * 4 + 1)
        allowed = target_tier >= req_tier
        ascension_gate = {
            "kind": cn_kind,
            "requiredTier": req_tier,
            "requiredLevel": req_level,
            "allowed": allowed,
            "hint": (f"{cn_kind}需至少第 {req_tier} 阶（Lv.{req_level}+）方可承载；"
                     "官方规则：4 阶用要素，5 阶用权能，6 阶用法则，7 阶可凝聚神位/神国。"),
        }

    red_findings = [row for row in (compliance.get("findings") or ()) if row.get("level") == "red"]
    hard_red_findings = [row for row in red_findings if row.get("rule_id") not in _RESCALE_RULE_IDS]
    if ascension_gate is not None and not ascension_gate["allowed"]:
        status = "blocked"
    elif hard_red_findings:
        status = "blocked"
    elif quality_over_cap or power_over_cap or red_findings:
        status = "needs_rescale"
    else:
        status = "compatible"

    target_desc = f"目标角色「{target['name']}」（{tgt_info['label']} {tgt_info['levelRange']}）".strip() if target.get("name") else f"目标层级「{tgt_info['label']} {tgt_info['levelRange']}」".strip()
    issues_parts = []
    if quality_over_cap:
        issues_parts.append(f"品质需由「{source_quality}」调整至目标上限「{target_quality_cap}」")
    if power_over_cap and target_cap_range:
        issues_parts.append(f"威力/数值需由 {source_power:g} 折算至 {target_cap_range[0]:g}–{target_cap_range[1]:g}")
    if ascension_gate is not None and not ascension_gate["allowed"]:
        issues_parts.append(f"当前{ascension_gate['kind']}受官方登神门控限制（{ascension_gate['hint']}），需改写为普通技能/装备机制或提升角色层级")
    for rf in hard_red_findings[:2]:
        issues_parts.append(rf["reason"])
    if not issues_parts and source_tier is not None and source_tier != target_tier:
        direction_word = "降阶" if source_tier > target_tier else "升阶"
        issues_parts.append(f"按 {tgt_info['label']}（范围尺度：{tgt_info['rangeScale'] or '见 uid=62'}）做{direction_word}风味与数值微调")

    param_bits = []
    if source_quality:
        param_bits.append(f"品质：{source_quality}")
    if source_power is not None:
        param_bits.append(f"威力/数值：{source_power:g}")
    if source_cost:
        param_bits.append(f"消耗：{source_cost}")
    origin_desc = f"源自「{(item.get('source') or {}).get('name') or '灵感抽屉'}」（{src_info['label']}）"
    action_goal = "保魂降阶改编" if (source_tier or 0) > target_tier or quality_over_cap or power_over_cap else (
        "保魂升阶改编" if source_tier is not None and source_tier < target_tier else "保魂同阶改编"
    )
    active_protocol = baseline.get("active_protocol") or {}
    is_official_only = (
        active_protocol.get("mode") == "official"
        or (not (baseline.get("sources") or {}).get("candlc_path") and not active_protocol.get("candlc"))
    )
    protocol_name = str(
        active_protocol.get("display_name")
        or ("官方战斗协议" if is_official_only else "扩展战斗协议")
    ).strip()
    protocol_clause = (
        f"官方世界书 uid=42/49/50/62（{protocol_name}）"
        if is_official_only
        else f"官方世界书 uid=42/62 与当前生效的「{protocol_name}」"
    )
    delegation_prompt = (
        f"请帮我将灵感抽屉里的「{item['name']}」（{origin_desc}"
        + (f"，原参数：{' / '.join(param_bits)}" if param_bits else "")
        + f"）按{protocol_clause}，为{target_desc}做一次「{action_goal}」："
        + ("；".join(issues_parts) + "；" if issues_parts else "")
        + f"{target_cost_ref}。"
        + "请保留原卡核心战术构思与辨识度，产出符合目标层级的完整技能/机制草稿。"
    )

    return {
        "sourceTier": source_tier,
        "sourceTierLabel": src_info["label"],
        "targetTier": target_tier,
        "targetTierLabel": tgt_info["label"],
        "targetLevelRange": tgt_info["levelRange"],
        "targetRangeScale": tgt_info["rangeScale"],
        "sourceQuality": source_quality,
        "targetQualityCap": target_quality_cap,
        "qualityOverCap": quality_over_cap,
        "powerComparison": power_comparison,
        "costComparison": cost_comparison,
        "ascensionGate": ascension_gate,
        "status": status,
        "delegationPrompt": delegation_prompt,
        "scaleSource": scale_baseline.get("source") or "uid=62",
        "protocolName": protocol_name,
    }


def _adjust_borrowed_card(kind, card, edits):
    """Apply edits to the copied card, including authored numeric tags used by the auditor."""
    if not edits:
        return
    edits = _object(edits, "折算微调")
    if edits.keys() - {"power", "quality", "costText"} or kind not in {"skill", "equipment"}:
        raise ValueError("仅可微调普通技能或装备的品质与数值。")
    if "quality" in edits:
        if not isinstance(edits["quality"], str) or edits["quality"] not in QUALITY_ORDER:
            raise ValueError("请选择官方品质。")
        card["quality"] = edits["quality"]
    if "costText" in edits:
        cost = edits["costText"]
        if kind != "skill" or not isinstance(cost, str) or not 1 <= len(cost.strip()) <= 300:
            raise ValueError("请输入技能的消耗说明（最多 300 字）。")
        card["costText"] = cost.strip()
        for alias in ("cost", "consume"):
            if isinstance(card.get(alias), str):
                card[alias] = card["costText"]
    if "power" not in edits:
        return
    value = _number(edits["power"])
    if value is None or not 0 <= value <= 1_000_000:
        raise ValueError("请输入有效的非负折算数值。")
    if kind == "skill":
        card["power"] = value
        pattern = POWER_TAG_RE
        def adjusted_tag(match):
            return match[0][:match.start(1) - match.start()] + f"{value:g}"
    else:
        pattern = re.compile(r"(?:攻击|防御)\s*[:：]\s*(\d+(?:\.\d+)?)")
        existing_nums = [
            old for key in ("attack", "defense", "攻击", "防御")
            if (old := _number(card.get(key))) is not None
        ]
        if isinstance(card.get("tags"), list):
            for tag in card["tags"]:
                if isinstance(tag, str):
                    existing_nums.extend(float(m[1]) for m in pattern.finditer(tag))
        max_old = max(existing_nums) if existing_nums else 0.0

        def _scale_gear_stat(old: float) -> int | float:
            if max_old <= 0 or old == max_old:
                scaled = value
            else:
                scaled = round(old * value / max_old, 2)
            return int(scaled) if float(scaled).is_integer() else scaled

        for key in ("attack", "defense", "攻击", "防御"):
            if (old := _number(card.get(key))) is not None:
                card[key] = _scale_gear_stat(old)

        def adjusted_tag(match):
            new = _scale_gear_stat(float(match[1]))
            return match[0][:match.start(1) - match.start()] + f"{new:g}"
    if isinstance(card.get("tags"), list):
        card["tags"] = [pattern.sub(adjusted_tag, tag) if isinstance(tag, str) else tag for tag in card["tags"]]


def _borrow_state(service, body):
    item = _item(_read_items(_drawer_path(service)), body.get("itemId"))
    if _infer_bucket(item) != "combat" or item.get("kind") not in _KINDS:
        raise ValueError("人设与设定片段无需战斗跨阶折算，可直接查阅或复制到聊天参考。")
    if _infer_format_state(item) != "formalized" or not isinstance(item.get("card"), dict) or not item["card"]:
        raise ValueError("这条灵感目前还是随手便笺，请先点「复制委托 · 让助手按现行协议细化」整理为正式构筑卡，再进行跨阶折算。")
    target, plan, dossier = _target(service, body)
    tier = target["lifeTier"]
    kind, name = item["kind"], item["name"]
    card = _fragment_card(kind, item["card"])
    _adjust_borrowed_card(kind, card, body.get("adjustments"))
    group = _KINDS[kind]
    baseline = service.dossiers.protocol_baseline()
    draft = {"lifeTier": tier, **{key: deepcopy(plan[key]) for key in (*_CARD_FIELDS, "level") if key in plan}}
    existing = next((row["card"] for row in _cards(draft) if row["kind"] == kind and row["name"] == name), None)
    after = {**draft, group: [*draft.get(group, ()), deepcopy(card)]}
    if existing is not None:
        after[group] = [entry for entry in after[group][:-1]
                        if clean_text(entry.get("name")) != name or
                        (group == "ascensions" and entry.get("kind") != kind)] + [after[group][-1]]
    fragment = {group: [deepcopy(card)]}
    candidate, blocked = _draft_to_save(service, target, dossier, group, card, existing)
    if target.get("sourceRef") and existing is None:
        candidate = {**deepcopy(plan), **after}
        blocked = ""
    if dossier is None or candidate is None:
        before_review = check_revision("", baseline, structured_draft=draft)["cards"]
        after_review = check_revision("", baseline, structured_draft=after)["cards"]
    else:
        content, stored = _combat_fields(dossier)
        before_review = check_revision(content, baseline, structured_draft={**stored, "lifeTier": tier})["cards"]
        after_review = check_revision(content, baseline, structured_draft={**candidate, "lifeTier": tier})["cards"]
    old_findings = {(row["kind"], row["name"]): row["findings"] for row in before_review}
    findings = []
    for row in after_review:
        key = (row["kind"], row["name"])
        for finding in row["findings"]:
            if (key == (kind, name) or finding not in old_findings.get(key, ())) and finding not in findings:
                findings.append(finding)
    if existing is not None:
        findings.append({"rule_id": "BORROW-NAME", "level": "yellow", "reason": f"目标草稿已有同名「{name}」。",
                         "hint": "对照现有条目后决定改名或融合，再把片段加入角色。"})
    protocol = baseline.get("active_protocol") or {}
    verified = protocol.get("status") == "current" and (baseline.get("character_generation") or {}).get("status") == "active"
    if not verified and not any(row["rule_id"] == "PROTOCOL-SOURCE-UNVERIFIED" for row in findings):
        findings.append({"rule_id": "BORROW-PROTOCOL", "level": "yellow", "reason": "当前生效战斗协议无法完整核对。",
                         "hint": "恢复协议来源后，以目标层级重新预演。"})
    findings = [{**row, "hint": row["hint"].replace("accepted_exceptions", "「已确认例外」")} for row in findings]
    findings.sort(key=lambda row: _LEVELS[row["level"]], reverse=True)
    compliance = {"level": findings[0]["level"] if findings else "green", "findings": findings}
    if candidate is not None:
        if not verified:
            blocked = "当前生效战斗协议无法完整核对，可先生成片段。"
        elif compliance["level"] == "red":
            blocked = "存在红灯，调整借用内容后再存入草稿。"
        else:
            target["canSave"] = True
    if blocked:
        target["saveBlockedReason"] = blocked
    diff = {"before": _fragment_card(kind, existing) if existing else None,
            "after": {**card, "compliance": compliance}}
    rescale_guide = _build_rescale_guide(item, card, kind, target, compliance, baseline)
    result = {"item": item, "target": target, "compliance": compliance, "diff": diff, "fragment": fragment,
              "activeProtocol": protocol, "rescaleGuide": rescale_guide}
    identity = {"result": result, "drawer": str(_drawer_path(service)), "revision": dossier["revision"] if dossier else None}
    digest = hashlib.sha256(_json(identity).encode("utf-8")).hexdigest()
    return result, digest, candidate, dossier


def _signature(payload):
    return hmac.new(_PREVIEW_KEY, payload.encode("ascii"), hashlib.sha256).hexdigest()


def _borrow_preview(service, body):
    result, digest, _, _ = _borrow_state(service, body)
    payload = f"{int(time()) + _PREVIEW_SECONDS}.{digest}"
    return {**result, "previewToken": f"{payload}.{_signature(payload)}"}


def _borrow_confirm(service, body):
    token = body.get("previewToken")
    if not isinstance(token, str) or not re.fullmatch(r"[0-9]{1,18}\.[a-f0-9]{64}\.[a-f0-9]{64}", token):
        raise DossierConflict("请先按目标角色或层级查看借用预演。")
    expires, reviewed_digest, sign = token.split(".")
    if int(expires) <= time() or not hmac.compare_digest(sign, _signature(f"{expires}.{reviewed_digest}")):
        raise DossierConflict("这份预演已失效，请重新查看借用预演。")
    result, digest, candidate, dossier = _borrow_state(service, body)
    if not hmac.compare_digest(reviewed_digest, digest):
        raise DossierConflict("灵感、目标草稿或战斗协议已更新，请重新查看借用预演。")
    target, item = result["target"], result["item"]
    mode = body.get("mode", "save" if target["canSave"] else "fragment")
    if mode == "fragment":
        return {**result, "confirmed": True, "mode": mode}
    if mode != "save":
        raise ValueError("请选择存入草稿或生成借用片段。")
    if not target["canSave"]:
        reason = target["saveBlockedReason"]
        if "受保护" in reason:
            raise ProtectedEntryLockedError(reason)
        raise ValueError(reason)
    if target.get("sourceRef"):
        from src.domain.knowledge_base import worldbook_entry

        # The reviewed token identifies one independent draft, including across retries.
        did = "dos_" + hashlib.sha256(token.encode("ascii")).hexdigest()[:24]
        saved = draft_dossier(target["name"] + " · 派生稿", dossier_id=did, combat_enabled=True)
        saved["structured_draft"] = candidate
        saved["origin_source_ref"] = target["sourceRef"]
        source_markdown = ""
        entry_keys: list[str] = []
        secondary_keys: list[str] = []
        binding_meta: dict | None = None
        try:
            paths = ({"primary_dlc": service.source_dlc_path}
                     if getattr(service, "source_dlc_path", None) and target["sourceRef"].startswith("primary_dlc:uid:")
                     else None)
            role_name, book_path, resolved_uid, raw_entry = worldbook_entry(target["sourceRef"], source_paths=paths)
            source_markdown = str(raw_entry.get("content") or "")
            raw_keys = raw_entry.get("key")
            if isinstance(raw_keys, list):
                entry_keys = [str(k).strip() for k in raw_keys if isinstance(k, str) and k.strip()]
            raw_sec = raw_entry.get("keysecondary")
            if isinstance(raw_sec, list):
                secondary_keys = [str(k).strip() for k in raw_sec if isinstance(k, str) and k.strip()]
            binding_meta = {
                "ref": target["sourceRef"],
                "source_role": role_name,
                "file": Path(book_path).name,
                "uid": resolved_uid,
                "comment": str(raw_entry.get("comment") or target["name"]).strip(),
            }
        except (FileNotFoundError, ValueError, OSError):
            source_markdown = ""
        if source_markdown:
            saved["formal_markdown"] = source_markdown
            saved["worldbook_body_literal"] = "<%" in source_markdown
        if entry_keys:
            saved["entry_keys"] = list(entry_keys)
            saved["keywords"] = list(entry_keys)
        if secondary_keys:
            saved["secondary_keys"] = list(secondary_keys)
        if binding_meta:
            saved["tavern_binding"] = binding_meta
        saved["lineage_origin"] = {"source_kind": "tavern", "source_ref": target["sourceRef"],
                                   "source_version_id": target["versionId"], "source_name": target["name"],
                                   "source_label": "酒馆现装构筑", "forked_at": datetime.now(timezone.utc).isoformat()}
        first_ver_update = {
            "structured_draft": deepcopy(candidate),
            "reason": f"从现装构筑派生，借用「{item['name']}」",
        }
        if source_markdown:
            first_ver_update["formal_markdown"] = source_markdown
        if entry_keys:
            first_ver_update["entry_keys"] = list(entry_keys)
        saved["versions"][0].update(first_ver_update)
        try:
            save_dossier(saved, dossiers_dir=service.dossiers.dossiers_dir, new=True)
        except DossierConflict:
            saved = load_dossier(did, dossiers_dir=service.dossiers.dossiers_dir)
        branch = "main"
    else:
        saved = update_dossier_settings(target["dossierId"], structured_draft=candidate,
                                        reason=f"借用灵感「{item['name']}」", expected_revision=dossier["revision"],
                                        dossiers_dir=service.dossiers.dossiers_dir)
        branch = target["branchId"]
    return {**result, "confirmed": True, "mode": mode,
            "saved": {"dossierId": saved["dossier_id"], "branchId": branch,
                      "versionId": saved["versions"][-1]["version_id"], "version": dossier_edit_version(saved),
                      "revision": saved["revision"]}}


_GET_ACTIONS = {"drawer": "drawer_list", "tree": "tree"}
_POST_ACTIONS = {"milestone": "milestone", "fork": "fork", "compare": "compare",
                 "evolution-compare": "evolution_compare",
                 "drawer/add": "drawer_add", "drawer/update": "drawer_update", "drawer/delete": "drawer_delete",
                 "drawer/to-dossier": "drawer_to_dossier",
                 "borrow/preview": "borrow_preview", "borrow/confirm": "borrow_confirm"}


def lineage_action(service, body):
    from src.domain.character import lineage_engine

    action = body["action"]
    if action == "drawer_list":
        return {"items": _read_items(_drawer_path(service))}
    if action == "tree":
        return lineage_engine.lineage_tree(service, body)
    handlers = {"milestone": lineage_engine.register_milestone, "fork": lineage_engine.fork_character,
                "compare": lineage_engine.compare_nodes,
                "evolution_compare": lineage_engine.compare_evolution_nodes,
                "drawer_add": _drawer_add, "drawer_update": _drawer_update,
                "drawer_delete": _drawer_delete, "drawer_to_dossier": _drawer_to_dossier,
                "borrow_preview": _borrow_preview, "borrow_confirm": _borrow_confirm}
    if action in handlers:
        return handlers[action](service, body)
    raise FileNotFoundError("未找到这项演化谱系功能。")


def _dispatch(service, path, args, actions):
    action = actions.get(path.removeprefix(_PREFIX))
    if not path.startswith(_PREFIX) or action is None:
        raise FileNotFoundError("未找到这项演化谱系功能。")
    return lineage_action(service, {**_object(args, "操作内容"), "action": action})


def handle_get(service, path, first, qs):
    return _dispatch(service, path, first, _GET_ACTIONS)


def handle_post(service, path, body):
    if path == _PREFIX + "cards":
        return _source_cards(service, _object(body, "操作内容").get("node"))
    return _dispatch(service, path, body, _POST_ACTIONS)
