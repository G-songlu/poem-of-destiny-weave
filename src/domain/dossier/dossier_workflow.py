"""聊天与网页共用的档案操作、可重复交回的回执、独立创作方向与自动增量排雷。"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from functools import partial
from pathlib import Path
from urllib.parse import urlencode

from src.protocol.dossier_guardrail import (
    GUARDRAIL_FIELDS,
    check_dossier_revision,
    compact_compliance_receipt,
    compute_dossier_completeness,
    dossier_guardrail_card,
    load_protocol_baseline,
    normalize_template_spec,
    sanitize_finding_title,
    update_confirmed_guardrails,
)
from src.domain.dossier.dossier_lookup import DEFAULT_LIMIT, catalog_match, lookup_dossiers
from src.domain.dossier.dossier_store import (
    DEFAULT_CHARACTER_DRAFT_NAME,
    DEFAULT_EVENT_DRAFT_NAME,
    DOSSIERS_DIR,
    DossierConflict,
    _VERSIONED_WORLDBOOK_FIELDS,
    _new_id,
    _now_iso,
    _record_version,
    active_dossier_version_id,
    attach_version_preflight,
    dossier_edit_version,
    dossier_summary,
    dossier_version_labels,
    draft_dossier,
    iter_dossiers,
    load_dossier,
    restore_version,
    save_dossier,
)
from src.domain.entry_reader import readable_preview_markdown
from src.domain.dossier.dossier_worldbook import (
    build_entry,
    capture_binding,
    collection_eligible,
    compare_entry,
    current_entry,
    synthesize_entry_skeleton,
    validate_entry_fields,
)
from src.core.safety import sha256_text
from src.core.scanner import parse_life_tier
from src.core.studio_runtime import studio_url
from src.core.text_edits import apply_text_edits, ensure_exclusive_content_edits

_DIRECTION_FIELDS = (
    "formal_markdown", "structured_draft", "event_graph", "combat_enabled",
    "template_spec", "life_tier", "manuscript_needs_review",
    "tavern_binding", "worldbook_fields", "worldbook_body_literal", *GUARDRAIL_FIELDS,
)
_LEGACY_HIDDEN_KEYS = frozenset({
    "pending_proposals", "confirmed_facts", "raw_materials",
    "rejected_items", "linked_refs", "proposal_decisions", "reconsidered_items",
})
_LEGACY_DROPPED_ACTIONS = frozenset({
    "proposal", "accept", "reject_proposal", "defer", "batch_review",
    "fact", "material", "reject", "reconsider", "evidence", "image",
})
_GUARDRAIL_CHAT_ACTIONS = {"guardrails", "revise", "archive", "combat"}


def view_url(dossier_id: str | None = None, *, port: int = 18473, **route) -> str:
    if dossier_id:
        route = {"dossier": dossier_id, **route}
    query = urlencode({key: value for key, value in route.items() if value is not None})
    return studio_url(port) + (f"?{query}" if query else "")


def exact_text(value, label: str, limit: int = 250_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label}须为非空文本，最多 {limit} 字符。")
    return value


def _operation_fields(args: dict) -> tuple[int, str, str]:
    revision, operation_id = args.get("expectedRevision"), args.get("operationId")
    if type(revision) is not int or revision < 0:
        raise ValueError("请带上档案的 expectedRevision。")
    if not isinstance(operation_id, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,140}", operation_id):
        raise ValueError("请提供稳定的 operationId，重试沿用原标识。")
    digest = sha256_text(json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False))
    return revision, operation_id, digest


def _replay(dossier: dict, operation_id: str, digest: str) -> dict | None:
    record = (dossier.get("_operations") or {}).get(operation_id)
    if record is None:
        return None
    if record["digest"] != digest:
        raise DossierConflict("这个 operationId 已用于另一项操作。")
    return {**record["receipt"], "revision": dossier["revision"], "replayed": True}


def _direction(dossier: dict, branch_id: str) -> dict:
    if not branch_id or branch_id == "main":
        return dossier
    try:
        return dossier["branches"][branch_id]
    except KeyError as exc:
        raise FileNotFoundError(f"找不到这个创作方向。{branch_id}") from exc


def _catalog_kind(direction: dict) -> str:
    fields = (direction.get("tavern_binding") or {}).get("fields") or {}
    title = (direction.get("worldbook_fields") or {}).get("comment") or fields.get("comment") or ""
    event_tag = re.match(r"^(?:\[[^\]\n］]+[\]］])*\[事件[\]］]", title)
    return "event" if direction.get("event_graph") or event_tag else "character"


def _sanitize_preflight_payload(preflight: dict | None) -> dict | None:
    """清洗持久化或实时 preflight 中的 findings 标题，确保无英文 rule_id 透出。"""
    if not isinstance(preflight, dict):
        return None
    raw_findings = preflight.get("findings")
    if not isinstance(raw_findings, list):
        return preflight
    cleaned_findings = []
    changed = False
    for item in raw_findings:
        if not isinstance(item, dict):
            continue
        code = str(item.get("ruleId") or item.get("rule_id") or item.get("code") or "").strip()
        cname = str(item.get("cardName") or "").strip()
        clean_title = sanitize_finding_title(item.get("title"), rule_id=code, card_name=cname)
        if clean_title != item.get("title"):
            changed = True
            cleaned_findings.append({**item, "title": clean_title})
        else:
            cleaned_findings.append(item)
    return {**preflight, "findings": cleaned_findings} if changed else preflight


def _brief_preflight(preflight: dict | None) -> dict | None:
    if not isinstance(preflight, dict):
        return None
    brief = {
        "status": str(preflight.get("status") or "ok"),
        "protocolRed": int(preflight.get("protocolRed") or 0),
        "protocolYellow": int(preflight.get("protocolYellow") or 0),
        "consistencyCount": int(preflight.get("consistencyCount") or 0),
        "conflictCount": int(preflight.get("conflictCount") or 0),
    }
    if "redCount" in preflight:
        brief["redCount"] = int(preflight.get("redCount") or 0)
    if "yellowCount" in preflight:
        brief["yellowCount"] = int(preflight.get("yellowCount") or 0)
    return brief


def _compact_preflight_receipt(preflight: dict | None, *, max_findings: int = 8) -> dict | None:
    """瘦身写回执中的 preflight：保留状态/耗时/计数与最多 8 条精简提醒。"""
    if not isinstance(preflight, dict):
        return None
    sanitized = _sanitize_preflight_payload(preflight) or preflight
    out: dict = {
        "status": str(sanitized.get("status") or "ok"),
        "checkedAt": str(sanitized.get("checkedAt") or ""),
        "redCount": int(sanitized.get("redCount") or 0),
        "yellowCount": int(sanitized.get("yellowCount") or 0),
        "protocolRed": int(sanitized.get("protocolRed") or 0),
        "protocolYellow": int(sanitized.get("protocolYellow") or 0),
        "consistencyCount": int(sanitized.get("consistencyCount") or 0),
        "conflictCount": int(sanitized.get("conflictCount") or 0),
    }
    if "elapsedMs" in sanitized:
        out["elapsedMs"] = sanitized["elapsedMs"]
    raw_findings = [item for item in (sanitized.get("findings") or []) if isinstance(item, dict)]
    compact_items: list[dict] = []
    for item in raw_findings[:max_findings]:
        row: dict = {
            "level": str(item.get("level") or "yellow"),
            "category": str(item.get("category") or "protocol"),
            "title": str(item.get("title") or ""),
        }
        rule_id = str(item.get("rule_id") or item.get("ruleId") or "").strip()
        if rule_id:
            row["rule_id"] = rule_id
            row["ruleId"] = rule_id
        if item.get("line") is not None:
            row["line"] = item["line"]
        card_name = str(item.get("cardName") or "").strip()
        if card_name:
            row["cardName"] = card_name
        detail = str(item.get("detail") or item.get("reason") or item.get("message") or "").strip()
        if detail:
            row["detail"] = detail if len(detail) <= 180 else detail[:179] + "…"
        compact_items.append(row)
    out["findings"] = compact_items
    if len(raw_findings) > max_findings:
        out["findingsTotal"] = len(raw_findings)
    return out


def _normalize_guardrail_aliases(data: dict) -> None:
    """将驼峰护栏字段归一化为规范蛇形字段（冲突时报错）。"""
    for camel, snake, label in (
        ("designAnchors", "design_anchors", "核心设计锚点"),
        ("acceptedExceptions", "accepted_exceptions", "已确认例外"),
    ):
        if camel in data:
            if snake in data and data[snake] != data[camel]:
                raise ValueError(f"{label}的 {camel} 与 {snake} 取值不一致。")
            data[snake] = data.pop(camel)


def _extract_exception_quotes(data: dict) -> str:
    raw = data.get("accepted_exceptions")
    if not isinstance(raw, list):
        return ""
    quotes: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        q = item.get("user_quote") if item.get("user_quote") is not None else item.get("userQuote")
        if isinstance(q, str) and q.strip():
            cleaned = q.strip()
            if cleaned not in quotes:
                quotes.append(cleaned)
    return "\n".join(quotes)


def _resolve_change_quote(args: dict, data: dict, action: str | None, origin: str) -> str:
    if origin == "web":
        return "网页选择"

    data_camel = data.get("userQuote")
    data_snake = data.get("user_quote")
    if isinstance(data_camel, str) and data_camel.strip() and isinstance(data_snake, str) and data_snake.strip() and data_camel != data_snake:
        raise ValueError("data.userQuote 与 data.user_quote 取值不一致。")
    explicit_data_quote = data_camel if (isinstance(data_camel, str) and data_camel.strip()) else (
        data_snake if (isinstance(data_snake, str) and data_snake.strip()) else None
    )

    top_camel = args.get("userQuote")
    top_snake = args.get("user_quote")
    if isinstance(top_camel, str) and top_camel.strip() and isinstance(top_snake, str) and top_snake.strip() and top_camel != top_snake:
        raise ValueError("顶层 userQuote 与 user_quote 取值不一致。")
    explicit_top_quote = top_camel if (isinstance(top_camel, str) and top_camel.strip()) else (
        top_snake if (isinstance(top_snake, str) and top_snake.strip()) else None
    )

    if explicit_data_quote is not None:
        quote = exact_text(explicit_data_quote, "用户原话", 80_000)
        data["userQuote"] = quote
        return quote
    if explicit_top_quote is not None:
        quote = exact_text(explicit_top_quote, "用户原话", 80_000)
        data["userQuote"] = quote
        return quote

    if action in {"rename", "template"}:
        return str(data.get("reason") or ("聊天更名" if action == "rename" else "聊天更新模板")).strip()

    fallback_quote = _extract_exception_quotes(data)
    if fallback_quote:
        quote = exact_text(fallback_quote, "用户原话", 80_000)
        data["userQuote"] = quote
        return quote

    expected_by_action = {
        "guardrails": ["userQuote", "data.userQuote", "data.design_anchors", "data.accepted_exceptions"],
        "revise": ["userQuote", "data.userQuote", "data.content", "data.edits"],
        "combat": ["userQuote", "data.userQuote", "data.enabled", "data.structuredDraft"],
    }
    expected_keys = expected_by_action.get(str(action or ""), ["userQuote", "data.userQuote"])
    raise ValueError(
        "缺少用户原话：请在 data.userQuote 或顶层 userQuote 提供玩家确认原话"
        "（记录例外时也可在 accepted_exceptions[*].user_quote 中填写）。"
        f"expectedKeys: {', '.join(expected_keys)}。"
    )


_SECTION_HEADING_RE = re.compile(r"^\s*(?:#{1,6}\s+(.+?)\s*#*|【([^】]{1,40})】)\s*$")
_LEADING_UPDATE_PREFIX_RE = re.compile(r"^(?:本轮更新|本次更新)\s*[:：]?\s*")
_REVISION_LABEL_RE = re.compile(r"^修订\s*#\s*(\d+)$")
_EDIT_VERSION_RE = re.compile(r"^[vV](\d+)\.(\d+)$")
_PERSONA_DRAFT_FIELD_LABELS = {
    "name": "姓名",
    "characterName": "姓名",
    "race": "种族",
    "identity": "身份",
    "career": "职业",
    "profession": "职业",
    "personality": "性格",
    "like": "喜爱",
    "likes": "喜爱",
    "app": "外貌特质",
    "appearance": "外貌特质",
    "cloth": "衣物装饰",
    "clothing": "衣物装饰",
    "backgroundInfo": "背景故事",
    "background": "背景故事",
    "mainContent": "主设定正文",
    "foldedContent": "补充设定",
}
_COMBAT_PANEL_KEYS = ("attributes", "resources", "lifeTier", "level", "battleStyle", "属性", "资源", "生命层级", "等级")
_RARITY_ALIAS_MAP = {
    "common": "普通",
    "uncommon": "罕见",
    "rare": "稀有",
    "epic": "史诗",
    "legendary": "传说",
    "mythic": "神话",
    "only": "唯一",
    "unique": "唯一",
}


def _strip_update_prefix(text: object) -> str:
    cleaned = str(text or "").strip()
    while cleaned:
        stripped = _LEADING_UPDATE_PREFIX_RE.sub("", cleaned, count=1).strip()
        if stripped == cleaned:
            break
        cleaned = stripped
    return cleaned


def _format_revision_label(raw_label: object, fallback_index: int = 1) -> str:
    text = str(raw_label or "").strip()
    if m := _REVISION_LABEL_RE.fullmatch(text):
        return f"修订 #{max(1, int(m.group(1)))}"
    if m := _EDIT_VERSION_RE.fullmatch(text):
        return f"修订 #{max(1, int(m.group(2)) + 1)}"
    return f"修订 #{max(1, int(fallback_index or 1))}"


def _direction_display_version(direction: dict) -> str:
    versions = direction.get("versions") or []
    if not versions:
        return str(direction.get("edit_version") or "").strip() or "基线"
    return _format_revision_label(dossier_edit_version(direction), max(1, len(versions)))


def _format_tavern_status(status: dict, direction: dict) -> dict:
    if not isinstance(status, dict):
        return status
    versions = direction.get("versions") or []
    raw_ver = str(status.get("version") or "").strip()
    if not versions:
        display_ver = _direction_display_version(direction)
    else:
        fallback_idx = max(1, len(versions))
        display_ver = _format_revision_label(raw_ver, fallback_idx)
    out = {**status, "version": display_ver}
    label = str(out.get("label") or "")
    if raw_ver and raw_ver != display_ver and raw_ver in label:
        out["label"] = label.replace(raw_ver, display_ver)
    if isinstance(out.get("unifiedDiff"), str) and raw_ver and raw_ver != display_ver:
        out["unifiedDiff"] = out["unifiedDiff"].replace(f"+++ 编辑中 {raw_ver}", f"+++ 编辑中 {display_ver}")
    return out


def _normalize_change_summary(summary: dict | None) -> dict | None:
    if not isinstance(summary, dict):
        return None
    raw_text = str(summary.get("summary") or "")
    cleaned = _strip_update_prefix(raw_text)
    if cleaned != raw_text:
        return {**summary, "summary": cleaned}
    return summary


def _canon_num(val: object) -> object:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if val.is_integer() else round(val, 4)
    if isinstance(val, str):
        text = val.strip()
        if not text:
            return None
        try:
            num = float(text)
            return int(num) if num.is_integer() else round(num, 4)
        except ValueError:
            return re.sub(r"\s+", " ", text)
    return val


def _canon_effects(raw: object) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            key = str(k or "").strip()
            val = re.sub(r"\s+", " ", str(v or "").strip())
            if key and val:
                out[key] = val
    elif isinstance(raw, list):
        for idx, item in enumerate(raw):
            if isinstance(item, dict):
                key = str(item.get("name") or item.get("title") or f"效果{idx + 1}").strip()
                val = re.sub(r"\s+", " ", str(item.get("text") or item.get("value") or item.get("desc") or "").strip())
                if key and val:
                    out[key] = val
            elif isinstance(item, str) and item.strip():
                out[f"效果{idx + 1}"] = re.sub(r"\s+", " ", item.strip())
    elif isinstance(raw, str) and raw.strip():
        out["效果"] = re.sub(r"\s+", " ", raw.strip())
    return out


def _canonical_card_signature(card: dict, kind: str) -> str:
    quality_raw = str(card.get("quality") or card.get("rarity") or card.get("品质") or "").strip()
    quality = _RARITY_ALIAS_MAP.get(quality_raw.casefold(), quality_raw)
    tags_raw = card.get("tags") or card.get("tag") or card.get("标签") or []
    tags = [re.sub(r"\s+", " ", str(t).strip()) for t in tags_raw if str(t).strip()] if isinstance(tags_raw, list) else []
    payload: dict[str, object] = {
        "kind": kind,
        "name": str(card.get("name") or card.get("名称") or "").strip(),
    }
    if quality:
        payload["quality"] = quality
    type_str = re.sub(r"\s+", " ", str(card.get("type") or card.get("类型") or "").strip())
    if type_str:
        payload["type"] = type_str
    if tags:
        payload["tags"] = tags
    cost_text = re.sub(r"\s+", " ", str(card.get("costText") or card.get("consume") or card.get("消耗") or "").strip())
    if cost_text:
        payload["costText"] = cost_text
    for num_key in ("power", "attack", "defense", "quantity"):
        num_val = _canon_num(card.get(num_key))
        if num_val is not None:
            payload[num_key] = num_val
    for text_key in (
        "slot", "description", "activeName", "activeVal", "passiveName", "passiveVal",
        "duration", "location", "settlement", "totalSpace",
    ):
        text_val = re.sub(r"\s+", " ", str(card.get(text_key) or "").strip())
        if text_val:
            payload[text_key] = text_val
    effects = _canon_effects(card.get("effects") or card.get("effect") or card.get("效果"))
    if effects:
        payload["effects"] = effects
    internal_assets = card.get("internalAssets") or card.get("内部资产")
    if isinstance(internal_assets, dict) and internal_assets:
        payload["internalAssets"] = internal_assets
    return _canon_json(payload)


def _canonical_panel_signature(panel: dict, draft: dict, content: str) -> str:
    attrs: dict[str, object] = {}
    for k, v in (panel.get("attributes") or {}).items():
        if isinstance(v, dict):
            num = _canon_num(v.get("total") if v.get("total") is not None else v.get("value", v.get("base")))
        else:
            num = _canon_num(v)
        if num is not None:
            attrs[str(k)] = num
    resources: dict[str, object] = {}
    for k, v in (panel.get("resources") or {}).items():
        if isinstance(v, dict):
            cleaned_bar = {
                bk: _canon_num(v.get(bk))
                for bk in ("max", "base", "extra", "current")
                if _canon_num(v.get(bk)) is not None
            }
            if cleaned_bar:
                resources[str(k).upper()] = cleaned_bar
        else:
            num = _canon_num(v)
            if num is not None:
                resources[str(k).upper()] = num
    out: dict[str, object] = {}
    if attrs:
        out["attributes"] = attrs
    if resources:
        out["resources"] = resources
    level = _canon_num(panel.get("level") if panel.get("level") is not None else draft.get("level", draft.get("等级")))
    if level is not None:
        out["level"] = level
    tier = _canon_num(panel.get("lifeTier") if panel.get("lifeTier") is not None else draft.get("lifeTier", draft.get("生命层级")))
    if tier is not None:
        out["lifeTier"] = tier
    style = re.sub(r"\s+", " ", str(draft.get("battleStyle") or "").strip())
    if style:
        out["battleStyle"] = style
    return _canon_json(out)


def _extract_unified_combat_state(ver: dict) -> tuple[dict[str, str], dict[str, str], dict[str, str], str]:
    """统一合并 structured_draft 与 formal_markdown 中的战斗构筑并规范化，避免纯正文修订误报构筑变动。"""
    content = str(ver.get("formal_markdown") or "")
    draft = ver.get("structured_draft") if isinstance(ver.get("structured_draft"), dict) else {}
    tier = ver.get("life_tier") if isinstance(ver.get("life_tier"), int) else None
    try:
        from src.protocol.combat_guardrail import (
            _ASCENSION_TYPES,
            _EJS_TAG_RE,
            _draft_cards,
            _merge_panel,
            _panel_data,
            _panel_text,
            _structured_cards,
            authored_build_fields,
        )

        panel = _merge_panel(_panel_text(content), _panel_data(draft))
        prose = _EJS_TAG_RE.sub(lambda match: "\n" * match[0].count("\n"), content)
        authored = authored_build_fields(prose)
        draft_rows, _ = _draft_cards(content, tier, authored)
        merged: dict[tuple[str, str], tuple[str, dict]] = {}
        scoped_rows = [row for row in draft_rows if row[2]]
        for kind, card, _ in (scoped_rows or draft_rows):
            name = str(card.get("name") or "").strip()
            if name:
                merged[(kind, name)] = (kind, card)
        if draft:
            for kind, card in _structured_cards(draft):
                name = str(card.get("name") or "").strip()
                if name:
                    merged[(kind, name)] = (kind, card)

        skills: dict[str, str] = {}
        equipment: dict[str, str] = {}
        ascensions: dict[str, str] = {}
        for (_, name), (kind, card) in merged.items():
            sig = _canonical_card_signature(card, kind)
            if kind == "skill":
                skills[name] = sig
            elif kind in _ASCENSION_TYPES:
                ascensions[name] = sig
            else:
                equipment[name] = sig
        panel_sig = _canonical_panel_signature(panel, draft, content)
        return skills, equipment, ascensions, panel_sig
    except Exception:
        skills, equipment, ascensions = _extract_draft_combat_buckets(draft)
        panel_sig = _canon_json({k: draft.get(k) for k in _COMBAT_PANEL_KEYS if k in draft})
        return skills, equipment, ascensions, panel_sig


def _split_markdown_sections(markdown: str) -> dict[str, str]:
    text = str(markdown or "")
    if not text.strip():
        return {}
    sections: dict[str, list[str]] = {}
    current = "正文设定"
    for line in text.splitlines():
        if m := _SECTION_HEADING_RE.match(line):
            heading = (m.group(1) or m.group(2) or "").strip()
            if heading:
                current = heading
                sections.setdefault(current, [])
                continue
        sections.setdefault(current, []).append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items() if "\n".join(v).strip() or k != "正文设定"}


def _canon_json(val: object) -> str:
    return json.dumps(val, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _named_bucket_map(raw: object) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                name = str(item.get("name") or item.get("名称") or "").strip()
                if name:
                    out[name] = _canon_json(item)
    elif isinstance(raw, dict):
        for k, v in raw.items():
            name = str(k or "").strip()
            if name and not name.startswith(("$", "_")):
                out[name] = _canon_json(v)
    return out


def _extract_draft_combat_buckets(draft: dict | None) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    if not isinstance(draft, dict):
        return {}, {}, {}
    skills = {**_named_bucket_map(draft.get("skills")), **_named_bucket_map(draft.get("技能"))}
    equipment = {
        **_named_bucket_map(draft.get("equipment")),
        **_named_bucket_map(draft.get("装备")),
        **_named_bucket_map(draft.get("items")),
        **_named_bucket_map(draft.get("道具")),
        **_named_bucket_map(draft.get("assets")),
        **_named_bucket_map(draft.get("资产")),
    }
    ascensions: dict[str, str] = {}
    ascensions.update(_named_bucket_map(draft.get("ascensions")))
    stair = draft.get("登神长阶") or draft.get("ascension")
    if isinstance(stair, dict):
        for sub_key in ("要素", "权能", "法则", "elements", "powers", "laws"):
            ascensions.update(_named_bucket_map(stair.get(sub_key)))
        for single_key in ("神位", "神国", "divinity", "domain"):
            val = stair.get(single_key)
            if isinstance(val, dict) and str(val.get("名称") or val.get("name") or "").strip():
                ascensions[str(val.get("名称") or val.get("name")).strip()] = _canon_json(val)
            elif isinstance(val, str) and val.strip():
                ascensions[val.strip()] = _canon_json(val)
    for name_key, body_keys in (
        ("powerName", ("powerActive", "powerDesc")),
        ("lawName", ("lawActive", "lawPassive", "lawDesc")),
        ("throneName", ("throneDesc",)),
        ("domainName", ("domainDesc",)),
    ):
        nm = str(draft.get(name_key) or "").strip()
        if nm and nm not in ascensions:
            ascensions[nm] = _canon_json({k: draft.get(k) for k in (name_key, *body_keys)})
    return skills, equipment, ascensions


def _diff_named_maps(prev_map: dict[str, str], curr_map: dict[str, str]) -> list[str]:
    changed: list[str] = []
    for key in dict.fromkeys((*curr_map.keys(), *prev_map.keys())):
        if prev_map.get(key) != curr_map.get(key):
            changed.append(key)
    return changed


def _compute_last_change_summary(
    prev_version: dict | None,
    curr_version: dict,
    *,
    action: str = "",
) -> dict:
    """对比相邻小版本快照，生成极轻量的右栏聚焦改动摘要。"""
    prev = prev_version if isinstance(prev_version, dict) else {}
    curr = curr_version if isinstance(curr_version, dict) else {}

    areas: list[str] = []
    changed_sections: list[str] = []
    changed_skills: list[str] = []
    changed_equipment: list[str] = []
    changed_ascensions: list[str] = []
    changed_nodes: list[str] = []

    def _add_area(name: str) -> None:
        if name not in areas:
            areas.append(name)

    def _add_unique(bucket: list[str], items: list[str]) -> None:
        for item in items:
            if item and item not in bucket:
                bucket.append(item)

    # 1. 正文与人设章节比对
    prev_md = str(prev.get("formal_markdown") or "")
    curr_md = str(curr.get("formal_markdown") or "")
    if prev_md != curr_md:
        prev_secs = _split_markdown_sections(prev_md)
        curr_secs = _split_markdown_sections(curr_md)
        sec_diff = _diff_named_maps(prev_secs, curr_secs)
        _add_unique(changed_sections, sec_diff or (["正文设定"] if curr_md.strip() or prev_md.strip() else []))
        _add_area("persona")
        if any(re.search(r"战斗|技能|装备|登神|法则|权能|要素|面板", s) for s in sec_diff):
            _add_area("combat")

    prev_draft = prev.get("structured_draft") if isinstance(prev.get("structured_draft"), dict) else {}
    curr_draft = curr.get("structured_draft") if isinstance(curr.get("structured_draft"), dict) else {}

    for field_key, label in _PERSONA_DRAFT_FIELD_LABELS.items():
        if prev_draft.get(field_key) != curr_draft.get(field_key):
            _add_unique(changed_sections, [label])
            _add_area("persona")

    if prev.get("template_spec") != curr.get("template_spec"):
        _add_unique(changed_sections, ["角色模板"])
        _add_area("persona")
    if prev.get("worldbook_fields") != curr.get("worldbook_fields"):
        _add_unique(changed_sections, ["世界书字段"])
        _add_area("persona")
    if action in ("rename", "template", "archive"):
        _add_area("persona")

    # 2. 战斗构筑比对（统一合并 formal_markdown 战斗块与 structured_draft 规范化后再做 diff）
    prev_sk, prev_eq, prev_asc, prev_panel = _extract_unified_combat_state(prev)
    curr_sk, curr_eq, curr_asc, curr_panel = _extract_unified_combat_state(curr)
    changed_skills = _diff_named_maps(prev_sk, curr_sk)
    changed_equipment = _diff_named_maps(prev_eq, curr_eq)
    changed_ascensions = _diff_named_maps(prev_asc, curr_asc)

    panel_changed = (prev_panel != curr_panel) or (
        bool(prev.get("combat_enabled")) != bool(curr.get("combat_enabled"))
    )
    guardrail_changed = any((prev.get(k) or []) != (curr.get(k) or []) for k in GUARDRAIL_FIELDS)
    if changed_skills or changed_equipment or changed_ascensions or panel_changed or guardrail_changed or action in ("combat", "guardrails"):
        _add_area("combat")
        if panel_changed and not (changed_skills or changed_equipment or changed_ascensions):
            _add_unique(changed_sections, ["基础面板"])

    # 3. 事件图节点与连线比对
    prev_eg = prev.get("event_graph") if isinstance(prev.get("event_graph"), dict) else {}
    curr_eg = curr.get("event_graph") if isinstance(curr.get("event_graph"), dict) else {}
    if _canon_json(prev_eg) != _canon_json(curr_eg):
        prev_nodes_by_id = {
            str(n.get("id")): n
            for n in (prev_eg.get("nodes") or ())
            if isinstance(n, dict) and n.get("id")
        }
        curr_nodes_by_id = {
            str(n.get("id")): n
            for n in (curr_eg.get("nodes") or ())
            if isinstance(n, dict) and n.get("id")
        }
        for nid in dict.fromkeys((*curr_nodes_by_id.keys(), *prev_nodes_by_id.keys())):
            pn, cn = prev_nodes_by_id.get(nid), curr_nodes_by_id.get(nid)
            if _canon_json(pn) != _canon_json(cn):
                label = str((cn or pn or {}).get("title") or nid).strip()
                if label and label not in changed_nodes:
                    changed_nodes.append(label)
        _add_area("graph")

    # 4. 拼接可读一句话摘要（不带「本轮更新」前缀，避免前端重复拼接）
    parts: list[str] = []
    if changed_skills:
        parts.append(f"技能：{'、'.join(changed_skills[:4])}" + (" 等" if len(changed_skills) > 4 else ""))
    if changed_equipment:
        parts.append(f"持有：{'、'.join(changed_equipment[:4])}" + (" 等" if len(changed_equipment) > 4 else ""))
    if changed_ascensions:
        parts.append(f"登神：{'、'.join(changed_ascensions[:3])}" + (" 等" if len(changed_ascensions) > 3 else ""))
    if changed_nodes:
        parts.append(f"事件节点：{'、'.join(changed_nodes[:4])}" + (" 等" if len(changed_nodes) > 4 else ""))
    if changed_sections:
        parts.append(f"章节：{'、'.join(changed_sections[:4])}" + (" 等" if len(changed_sections) > 4 else ""))

    reason = _strip_update_prefix(curr.get("reason"))
    if not prev_version:
        summary_text = f"{reason}（{'；'.join(parts)}）" if parts and reason else (reason or ("；".join(parts) if parts else "初始化档案"))
    elif parts:
        summary_text = "；".join(parts)
    else:
        summary_text = reason or "已更新档案版本"

    return {
        "versionId": str(curr.get("version_id") or ""),
        "updatedAt": str(curr.get("created_at") or ""),
        "areas": areas,
        "changedSections": changed_sections[:12],
        "changedSkills": changed_skills[:12],
        "changedEquipment": changed_equipment[:12],
        "changedAscensions": changed_ascensions[:8],
        "changedNodes": changed_nodes[:12],
        "summary": _strip_update_prefix(summary_text),
    }


def _active_and_parent_versions(direction: dict) -> tuple[dict | None, dict | None]:
    """按 active_version_id 与其 parent_version_id 定位当前生效版本与父版本（兼容旧线性记录）。"""
    versions = [v for v in (direction.get("versions") or []) if isinstance(v, dict)]
    if not versions:
        return None, None
    by_id = {str(v.get("version_id") or ""): v for v in versions if v.get("version_id")}
    active_vid = active_dossier_version_id(direction)
    curr_idx = next((idx for idx, v in enumerate(versions) if v.get("version_id") == active_vid), len(versions) - 1)
    curr = versions[curr_idx]
    if "parent_version_id" in curr:
        parent_vid = curr.get("parent_version_id")
        prev = by_id.get(str(parent_vid)) if isinstance(parent_vid, str) and parent_vid else None
    else:
        prev = versions[curr_idx - 1] if curr_idx > 0 else None
    return curr, prev


def _ensure_last_change_summary(direction: dict, *, action: str = "", force: bool = False) -> dict | None:
    curr, prev = _active_and_parent_versions(direction)
    if curr is None:
        return _normalize_change_summary(direction.get("last_change_summary"))
    if not force and isinstance(curr.get("change_summary"), dict):
        summary = _normalize_change_summary(curr["change_summary"])
        if summary is not None:
            curr["change_summary"] = summary
    else:
        summary = _compute_last_change_summary(prev, curr, action=action)
        curr["change_summary"] = summary
    direction["last_change_summary"] = summary
    return summary


def _build_sync_reminders(
    dossier: dict,
    direction: dict,
    *,
    action: str,
    version_advanced: bool,
    new: bool,
    dossiers_dir: Path,
    source_dlc: Path | None,
) -> list[dict]:
    """检测本轮落盘后的「原始条目 / 阅读版 / 构筑」同步缺口，返回清晰提醒列表。"""
    reminders: list[dict] = []
    curr_v, prev_v = _active_and_parent_versions(direction)
    if curr_v is None:
        curr_v = {}

    curr_md = str(direction.get("formal_markdown") or "")
    prev_md = str(prev_v.get("formal_markdown") or "") if prev_v is not None else ""
    curr_draft = direction.get("structured_draft") if isinstance(direction.get("structured_draft"), dict) else {}
    prev_draft = prev_v.get("structured_draft") if (prev_v is not None and isinstance(prev_v.get("structured_draft"), dict)) else {}

    # 1. 检测 structured_draft 变动但 formal_markdown 未同步更新
    if version_advanced or new:
        draft_changed = bool(curr_draft) and (
            (prev_v is None and not curr_md.strip())
            or (prev_v is not None and _canon_json(prev_draft) != _canon_json(curr_draft) and prev_md == curr_md)
        )
        if draft_changed:
            reminders.append({
                "code": "SYNC-FORMAL-MARKDOWN",
                "level": "yellow",
                "target": "formal_markdown",
                "title": "构筑已更新，原始条目正文尚未同步",
                "message": (
                    "本轮更新了结构化战斗构筑（structured_draft），但原始条目正文（formal_markdown）未同步变动。"
                    "请同轮同步更新 formal_markdown，确保原始条目、阅读版与构筑面板三者一致。"
                    if curr_md.strip()
                    else "本轮已写入结构化战斗构筑（structured_draft），但原始条目正文（formal_markdown）尚未填写。"
                    "建议同轮补全 formal_markdown，确保原始条目、阅读版与构筑面板三者一致。"
                ),
            })

    # 2. 借助 reading_arrangement 检测关联已保存阅读版是否因正文变动变为 stale
    try:
        from src.domain.reading_arrangement import check_reading_arrangement_staleness

        bound_ref = str((direction.get("tavern_binding") or {}).get("ref") or "").strip()
        stale_items = check_reading_arrangement_staleness(
            dossiers_dir,
            dossier_id=str(dossier.get("dossier_id") or ""),
            source_ref=bound_ref,
            current_content=curr_md,
            source_dlc=source_dlc,
        )
        for item in stale_items:
            reminders.append({
                "code": "SYNC-READING-ARRANGEMENT",
                "level": "yellow",
                "target": "reading_arrangement",
                "refId": item["refId"],
                "savedSHA256": item["savedSHA256"],
                "currentSHA256": item["currentSHA256"],
                "title": "关联已保存阅读版已过期，建议同轮刷新",
                "message": (
                    f"关联条目（{item['refId']}）的已保存阅读版因正文变动已失效（SHA-256 不一致），"
                    "请同轮调用 md_reading_arrangement 重新整理并刷新阅读版。"
                ),
            })
    except Exception:
        pass

    return reminders


def _parse_optional_tier(value) -> int | None:
    if value is None or value == "":
        return None
    if type(value) is int and 1 <= value <= 7:
        return value
    parsed = parse_life_tier(value)
    if parsed is None:
        raise ValueError("生命层级须为第 1 至第 7 层级。")
    return parsed


def _raw_entry_preview(dossier: dict, direction: dict) -> str:
    formal = str(direction.get("formal_markdown") or "")
    if formal.strip():
        return formal
    if direction.get("structured_draft"):
        return synthesize_entry_skeleton(dossier, direction)
    if direction.get("event_graph"):
        entry = build_entry(dossier, direction, None)
        if isinstance(entry, dict) and entry.get("content"):
            return str(entry["content"])
    return ""


def _pick_alias(mapping: dict, *keys: str) -> tuple[bool, object]:
    for key in keys:
        if key in mapping:
            return True, mapping[key]
    return False, None


class DossierWorkflow:
    def __init__(self, dossiers_dir: Path = DOSSIERS_DIR, port: int = 18473, source_dlc: Path | None = None, *,
                 protocol_config: dict | None = None, baseline_path: Path | None = None):
        self.dossiers_dir = dossiers_dir
        self.port = port
        self.source_dlc = source_dlc
        self.protocol_config = protocol_config
        self.baseline_path = baseline_path

    def protocol_baseline(self) -> dict:
        return load_protocol_baseline(self.dossiers_dir, DOSSIERS_DIR,
                                      config=self.protocol_config, path=self.baseline_path)

    def list(self, query: str = "", *, lookup: bool = False, clues: list[str] | None = None,
             status: str | None = None, limit: int = DEFAULT_LIMIT) -> dict:
        needle = query.casefold().strip()
        url = partial(view_url, port=self.port)
        if lookup and (needle or clues or status is not None):
            return lookup_dossiers(iter_dossiers(dossiers_dir=self.dossiers_dir), query=query, clues=clues or [],
                                   status=status, limit=limit, url=url)
        entries = []
        for dossier in iter_dossiers(dossiers_dir=self.dossiers_dir):
            summary = dossier_summary(dossier)
            if catalog_match(summary, needle):
                entries.append({**summary, "tavernStatus": _format_tavern_status(compare_entry(dossier, dossier, self.source_dlc), dossier),
                                "kind": _catalog_kind(dossier),
                                "includeInCollection": any(d.get("include_in_collection") for d in
                                                           (dossier, *(dossier.get("branches") or {}).values())),
                                "viewURL": url(dossier["dossier_id"])})
        return {"dossiers": sorted(entries, key=lambda item: str(item.get("updated_at") or ""), reverse=True)}

    def open(self, args: dict) -> dict:
        if not isinstance(args, dict):
            raise ValueError("请提供档案打开或新建参数。")
        if args.get("dossierId"):
            return self.context(args["dossierId"], args.get("branchId") or "main")
        revision, operation_id, digest = _operation_fields(args)
        if revision != 0:
            raise DossierConflict("新档案从修订号 0 开始。")
        dossier_id = "dos_" + sha256_text(operation_id)[:20]
        try:
            dossier = load_dossier(dossier_id, dossiers_dir=self.dossiers_dir)
        except FileNotFoundError:
            has_ev, raw_event_graph = _pick_alias(args, "eventGraph", "event_graph")
            is_event = args.get("kind") == "event" or (has_ev and isinstance(raw_event_graph, dict) and bool(raw_event_graph))
            kind = "event" if is_event else "character"

            raw_name = args.get("name")
            if raw_name is None or (isinstance(raw_name, str) and not raw_name.strip()):
                name = DEFAULT_EVENT_DRAFT_NAME if is_event else DEFAULT_CHARACTER_DRAFT_NAME
            else:
                name = exact_text(raw_name, "档案名", 160).strip()

            raw_tagline = args.get("tagline")
            tagline = str(raw_tagline).strip() if isinstance(raw_tagline, str) else ""

            has_content, raw_content = _pick_alias(args, "content", "manuscript", "formal_markdown")
            initial_markdown = ""
            if has_content and raw_content not in (None, ""):
                initial_markdown = exact_text(raw_content, "初始正文")

            has_tier, raw_tier = _pick_alias(args, "lifeTier", "life_tier")
            life_tier = _parse_optional_tier(raw_tier) if has_tier else None

            has_tpl, raw_tpl = _pick_alias(args, "templateSpec", "template_spec")
            template_spec = normalize_template_spec(raw_tpl) if has_tpl and raw_tpl is not None else None

            has_combat_flag, raw_combat = _pick_alias(args, "combatEnabled", "combat_enabled")
            if has_combat_flag and raw_combat is not None and type(raw_combat) is not bool:
                raise ValueError("combatEnabled 须为布尔值。")
            combat_flag: bool | None = raw_combat if has_combat_flag and raw_combat is not None else None

            has_draft, raw_draft = _pick_alias(args, "structuredDraft", "structured_draft")
            initial_draft: dict = {}
            if has_draft and raw_draft is not None:
                if not isinstance(raw_draft, dict):
                    raise ValueError("structuredDraft 须为完整方案对象。")
                if raw_draft:
                    if combat_flag is None:
                        combat_flag = True
                    from src.domain.studio_scripts import review_script_proposal
                    seed_draft = dict(raw_draft)
                    if life_tier is not None and "lifeTier" not in seed_draft:
                        seed_draft["lifeTier"] = life_tier
                    _, initial_draft = review_script_proposal(
                        {"name": name, "combat_enabled": True},
                        "character_script",
                        json.dumps(seed_draft, ensure_ascii=False),
                    )

            initial_event_graph = None
            if has_ev and raw_event_graph is not None:
                if not isinstance(raw_event_graph, dict):
                    raise ValueError("eventGraph 须为完整事件图对象。")
                if raw_event_graph:
                    from src.domain.studio_scripts import review_script_proposal
                    _, initial_event_graph = review_script_proposal(
                        {"name": name, "combat_enabled": bool(combat_flag)},
                        "event_graph",
                        json.dumps(raw_event_graph, ensure_ascii=False),
                    )

            wb_fields: dict = {}
            has_wb, raw_wb = _pick_alias(args, "worldbookFields", "worldbook_fields", "entry")
            if has_wb and isinstance(raw_wb, dict) and raw_wb:
                wb_fields = validate_entry_fields(raw_wb)
            if is_event and "comment" not in wb_fields:
                wb_fields["comment"] = f"[DLC][事件]{name}"

            dossier = draft_dossier(
                name,
                dossier_id=dossier_id,
                tagline=tagline,
                combat_enabled=combat_flag,
                kind=kind,
                formal_markdown=initial_markdown,
                structured_draft=initial_draft,
                event_graph=initial_event_graph,
                template_spec=template_spec,
                life_tier=life_tier,
                worldbook_fields=wb_fields or None,
            )
        else:
            replay = _replay(dossier, operation_id, digest)
            if replay:
                return replay
            raise DossierConflict("已有同一标识的档案。")
        return self._commit(
            dossier,
            operation_id,
            digest,
            "main",
            {"action": "open", "versionId": _last_version(dossier), "version": _direction_display_version(dossier)},
            new=True,
            run_preflight=True,
            version_advanced=True,
        )

    def context(self, dossier_id: str, branch_id: str = "main", *, baseline: dict | None = None) -> dict:
        branch_id = branch_id or "main"
        dossier = load_dossier(dossier_id, dossiers_dir=self.dossiers_dir)
        direction = _direction(dossier, branch_id)
        # 只发干净的公开字段，静默过滤内部状态与历史旧提案/零散字段。
        hidden = {"_operations", "_battle_reports", "branches", "versions", *_LEGACY_HIDDEN_KEYS}
        public = {key: value for key, value in direction.items() if key not in hidden}
        version_pairs = list(enumerate(zip(direction.get("versions") or [], dossier_version_labels(direction)), start=1))
        public["versions"] = [
            {
                **{k: item.get(k) for k in ("version_id", "created_at", "reason", "confirmed_by_user")},
                "edit_version": _format_revision_label(label, idx),
                **({"preflight": brief} if (brief := _brief_preflight(item.get("preflight"))) is not None else {}),
                **({"changeSummary": norm_cs} if (norm_cs := _normalize_change_summary(item.get("change_summary"))) is not None else {}),
            }
            for idx, (item, label) in reversed(version_pairs)
        ]
        last_change = _normalize_change_summary(direction.get("last_change_summary"))
        active_ver, parent_ver = _active_and_parent_versions(direction)
        if not isinstance(last_change, dict) or (
            active_ver is not None and last_change.get("versionId") and last_change.get("versionId") != active_ver.get("version_id")
        ):
            if active_ver is not None:
                if isinstance(active_ver.get("change_summary"), dict):
                    last_change = _normalize_change_summary(active_ver["change_summary"])
                else:
                    last_change = _compute_last_change_summary(parent_ver, active_ver)
        resolved_baseline = baseline if baseline is not None else self.protocol_baseline()
        card = dossier_guardrail_card({**direction, "name": dossier["name"]}, lambda: resolved_baseline)
        if card is not None:
            public["combat_guardrail_card"] = card

        kind = _catalog_kind(direction)
        template_spec = normalize_template_spec(direction.get("template_spec") or dossier.get("template_spec"))
        raw_preview = _raw_entry_preview(dossier, direction)

        extra_fields: dict = {
            "templateSpec": template_spec,
            "rawEntryPreview": raw_preview,
        }
        if isinstance(last_change, dict):
            extra_fields["lastChangeSummary"] = last_change
        if kind == "character":
            completeness = compute_dossier_completeness(
                dossier, direction, resolved_baseline
            )
            extra_fields["completeness"] = completeness
            if isinstance(direction.get("latest_preflight"), dict):
                extra_fields["preflight"] = _sanitize_preflight_payload(direction["latest_preflight"])
            elif isinstance(completeness.get("preflight"), dict):
                extra_fields["preflight"] = completeness["preflight"]
        elif isinstance(direction.get("latest_preflight"), dict):
            extra_fields["preflight"] = _sanitize_preflight_payload(direction["latest_preflight"])

        return {
            **public,
            **extra_fields,
            "kind": kind,
            "dossier_id": dossier["dossier_id"],
            "name": dossier["name"],
            "tagline": dossier.get("tagline", ""),
            "standalone_generic": dossier.get("standalone_generic", True),
            "reference_entry_uid": dossier.get("reference_entry_uid"),
            "revision": dossier["revision"],
            "branchId": branch_id,
            "tavernStatus": _format_tavern_status(compare_entry(dossier, direction, self.source_dlc), direction),
            "includeInCollection": bool(direction.get("include_in_collection")),
            "battleReportCount": len(direction.get("_battle_reports") or {}),
            "directions": [{"id": "main", "name": "主线"}, *[
                {"id": key, "name": branch["branch_name"], "parent": branch["parent_branch_id"]}
                for key, branch in (dossier.get("branches") or {}).items()
            ]],
            "viewURL": view_url(dossier["dossier_id"], port=self.port, branch=branch_id),
        }

    def proposal(self, dossier_id: str, proposal_id: str, branch_id: str = "main") -> dict:
        raise FileNotFoundError("提案池已下线，请直接查看档案版本链。")

    def version(self, dossier_id: str, version_id: str, branch_id: str = "main") -> dict:
        branch_id = branch_id or "main"
        dossier = load_dossier(dossier_id, dossiers_dir=self.dossiers_dir)
        direction = _direction(dossier, branch_id)
        for idx, (version, label) in enumerate(zip(direction.get("versions") or [], dossier_version_labels(direction)), start=1):
            if version["version_id"] == version_id:
                public = {
                    **{k: v for k, v in version.items() if k not in _LEGACY_HIDDEN_KEYS},
                    **{field: version.get(field) or [] for field in GUARDRAIL_FIELDS},
                    "edit_version": _format_revision_label(label, idx),
                    "branchId": branch_id,
                    "history": True,
                    "reading_markdown": readable_preview_markdown(
                        dossier.get("name") or "",
                        version.get("formal_markdown") or "",
                    ),
                }
                card = dossier_guardrail_card({**version, "name": dossier["name"]}, self.protocol_baseline)
                if card is not None:
                    public["combat_guardrail_card"] = card
                return public
        raise FileNotFoundError("找不到这个历史版本。")

    def load_direction(self, args: dict) -> tuple[dict, dict]:
        dossier = load_dossier(args["dossierId"], dossiers_dir=self.dossiers_dir)
        return dossier, _direction(dossier, args.get("branchId") or "main")

    def compare(self, args: dict) -> dict:
        dossier, direction = self.load_direction(args)
        comparison = _format_tavern_status(compare_entry(dossier, direction, self.source_dlc, full=True), direction)
        card = dossier_guardrail_card({**direction, "name": dossier["name"]}, self.protocol_baseline)
        if card:
            comparison["combat_guardrail_card"] = card
        return comparison

    @staticmethod
    def _sync_guardrails_to_active_version(direction: dict) -> None:
        versions = direction.get("versions") or []
        if not versions:
            return
        active_vid = active_dossier_version_id(direction)
        target_ver = next(
            (v for v in versions if isinstance(v, dict) and v.get("version_id") == active_vid),
            versions[-1] if isinstance(versions[-1], dict) else None,
        )
        if target_ver is not None:
            for field in GUARDRAIL_FIELDS:
                target_ver[field] = deepcopy(direction.get(field) or [])

    @staticmethod
    def _create_parallel_branch(
        dossier: dict,
        current: dict,
        revision: int,
        parent_version_id: str,
        branch_label: str | None,
    ) -> tuple[dict, str, str]:
        target = str(parent_version_id).strip()
        if target in {"origin", "root", "__origin__"}:
            canonical_parent_vid = "__origin__"
            parent_branch = "main"
            base_entry = (dossier.get("tavern_binding") or {}).get("base_entry")
            origin_meta = dossier.get("lineage_origin") if isinstance(dossier.get("lineage_origin"), dict) else None
            anchors = dossier.get("lineage_anchors") if isinstance(dossier.get("lineage_anchors"), dict) else {}
            anchor_dir = None
            if origin_meta and origin_meta.get("source_node_id"):
                anchor_rec = anchors.get(origin_meta["source_node_id"])
                if isinstance(anchor_rec, dict) and isinstance(anchor_rec.get("direction"), dict):
                    anchor_dir = anchor_rec["direction"]

            if isinstance(base_entry, dict) and isinstance(base_entry.get("content"), str):
                origin_md = base_entry["content"]
                main_versions = dossier.get("versions") or []
                ev_src = dossier.get("event_graph") if not main_versions else main_versions[0].get("event_graph")
                direction: dict = {
                    "formal_markdown": origin_md,
                    "manuscript_needs_review": False,
                    "structured_draft": {},
                    "event_graph": deepcopy(ev_src),
                    "combat_enabled": bool(dossier.get("combat_enabled")),
                    "tavern_binding": deepcopy(dossier["tavern_binding"]),
                    "worldbook_body_literal": "<%" in origin_md,
                    **{key: deepcopy(dossier.get(key) or []) for key in GUARDRAIL_FIELDS},
                }
                for key in ("life_tier", "worldbook_fields", "template_spec"):
                    if key in dossier:
                        direction[key] = deepcopy(dossier[key])
            elif isinstance(anchor_dir, dict):
                origin_md = str(anchor_dir.get("formal_markdown") or "")
                direction = {
                    "formal_markdown": origin_md,
                    "manuscript_needs_review": False,
                    "structured_draft": deepcopy(anchor_dir.get("structured_draft") or {}),
                    "event_graph": deepcopy(anchor_dir.get("event_graph")),
                    "combat_enabled": bool(anchor_dir.get("combat_enabled", dossier.get("combat_enabled"))),
                    **{key: deepcopy(anchor_dir.get(key) or dossier.get(key) or []) for key in GUARDRAIL_FIELDS},
                }
                for key in ("life_tier", *_VERSIONED_WORLDBOOK_FIELDS):
                    if key in anchor_dir:
                        direction[key] = deepcopy(anchor_dir[key])
                    elif key in dossier:
                        direction[key] = deepcopy(dossier[key])
            elif not (dossier.get("versions") or []):
                direction = {k: deepcopy(dossier.get(k)) for k in _DIRECTION_FIELDS if k in dossier}
                direction.setdefault("formal_markdown", "")
                direction.setdefault("structured_draft", {})
                direction["manuscript_needs_review"] = False
                for key in GUARDRAIL_FIELDS:
                    direction.setdefault(key, [])
            elif dossier.get("tavern_binding") or dossier.get("origin_source_ref"):
                base_ver = dossier["versions"][0]
                direction = {
                    "formal_markdown": str(base_ver.get("formal_markdown") or ""),
                    "manuscript_needs_review": False,
                    "structured_draft": deepcopy(base_ver.get("structured_draft") or {}),
                    "event_graph": deepcopy(base_ver.get("event_graph")),
                    "combat_enabled": bool(base_ver.get("combat_enabled", dossier.get("combat_enabled"))),
                    **{key: deepcopy(base_ver.get(key) or []) for key in GUARDRAIL_FIELDS},
                }
                for key in ("life_tier", *_VERSIONED_WORLDBOOK_FIELDS):
                    if key in base_ver:
                        direction[key] = deepcopy(base_ver[key])
                    elif key in dossier:
                        direction[key] = deepcopy(dossier[key])
            else:
                direction = {
                    "formal_markdown": "",
                    "manuscript_needs_review": False,
                    "structured_draft": {},
                    "event_graph": None,
                    "combat_enabled": bool(dossier.get("combat_enabled")),
                    **{key: deepcopy(dossier.get(key) or []) for key in GUARDRAIL_FIELDS},
                }
                for key in ("life_tier", "template_spec"):
                    if key in dossier:
                        direction[key] = deepcopy(dossier[key])
        else:
            canonical_parent_vid = target
            found_snapshot = None
            parent_branch = "main"
            for b_id, b_dir in [("main", dossier), *((dossier.get("branches") or {}).items())]:
                if not isinstance(b_dir, dict):
                    continue
                for ver in (b_dir.get("versions") or []):
                    if isinstance(ver, dict) and ver.get("version_id") == target:
                        found_snapshot = ver
                        parent_branch = b_id
                        break
                if found_snapshot is not None:
                    break
            if found_snapshot is None:
                raise FileNotFoundError(f"找不到父版本：{target}")
            direction = {
                "formal_markdown": str(found_snapshot.get("formal_markdown") or ""),
                "manuscript_needs_review": False,
                "structured_draft": deepcopy(found_snapshot.get("structured_draft") or {}),
                "event_graph": deepcopy(found_snapshot.get("event_graph")),
                "combat_enabled": bool(found_snapshot.get("combat_enabled", current.get("combat_enabled"))),
                **{key: deepcopy(found_snapshot.get(key) or []) for key in GUARDRAIL_FIELDS},
            }
            if "life_tier" in found_snapshot:
                direction["life_tier"] = found_snapshot["life_tier"]
            elif "life_tier" in current:
                direction["life_tier"] = deepcopy(current["life_tier"])
            for key in _VERSIONED_WORLDBOOK_FIELDS:
                if key in found_snapshot:
                    direction[key] = deepcopy(found_snapshot[key])

        new_branch = _new_id("dir")
        existing_branches = dossier.get("branches") or {}
        resolved_name = (
            branch_label.strip()
            if isinstance(branch_label, str) and branch_label.strip()
            else f"平行方案 {len(existing_branches) + 1}"
        )
        direction.update(
            branch_name=resolved_name,
            parent_branch_id=parent_branch,
            parent_version_id=canonical_parent_vid,
            base_version_id=canonical_parent_vid,
            base_revision=revision,
            versions=[],
        )
        dossier.setdefault("branches", {})[new_branch] = direction
        return direction, new_branch, canonical_parent_vid

    def change(self, args: dict, *, origin: str = "chat") -> dict:
        action = args.get("action")
        raw_data = args.get("data") if isinstance(args.get("data"), dict) else {}
        data = dict(raw_data)
        dry_run = bool(args.get("dryRun") or data.get("dryRun"))
        amend = bool(args.get("amend") or data.get("amend"))
        raw_parent_vid = (
            args.get("parentVersionId")
            or data.get("parentVersionId")
            or data.get("parent_version_id")
            or args.get("parent_version_id")
        )
        parent_version_id = str(raw_parent_vid).strip() if isinstance(raw_parent_vid, str) and raw_parent_vid.strip() else None
        raw_branch_label = (
            args.get("branchLabel")
            or data.get("branchLabel")
            or args.get("branchName")
            or data.get("branchName")
            or data.get("branch_name")
        )
        branch_label = str(raw_branch_label).strip() if isinstance(raw_branch_label, str) and raw_branch_label.strip() else None

        if action == "revise" and dry_run:
            revision = args.get("expectedRevision")
            if type(revision) is not int or revision < 0:
                raise ValueError("请带上档案的 expectedRevision。")
            dossier = load_dossier(args["dossierId"], dossiers_dir=self.dossiers_dir)
            if dossier["revision"] != revision:
                raise DossierConflict(f"档案当前是修订号 {dossier['revision']}，请读回变更再操作。")
            sim_dossier = deepcopy(dossier)
            branch_id = args.get("branchId") or "main"
            sim_current = _direction(sim_dossier, branch_id)
            _normalize_guardrail_aliases(data)
            try:
                quote = _resolve_change_quote(args, data, action, origin)
            except ValueError:
                quote = "仅内存预检"

            canonical_parent_vid = None
            if parent_version_id:
                sim_current, branch_id, canonical_parent_vid = self._create_parallel_branch(
                    sim_dossier, sim_current, revision, parent_version_id, branch_label,
                )
            has_guardrail_update = any(field in data for field in GUARDRAIL_FIELDS)
            if has_guardrail_update:
                update_confirmed_guardrails(sim_current, data, quote)
            revise_res = self._revise(
                sim_dossier,
                sim_current,
                data,
                quote,
                amend=(amend and not parent_version_id),
                parent_version_id=canonical_parent_vid,
            )
            raw_submitted = data.get("structuredDraft") if "structuredDraft" in data else data.get("structured_draft")
            submitted_draft = raw_submitted if isinstance(raw_submitted, dict) else None
            compliance = check_dossier_revision(
                {**sim_current, "name": sim_dossier["name"]},
                self.protocol_baseline,
                force=bool(sim_current.get("combat_enabled") or sim_current.get("structured_draft")),
                submitted_draft=submitted_draft,
            )
            from src.simulation.consistency_playtest import preflight_single_entry

            baseline = self.protocol_baseline()
            preflight = preflight_single_entry(
                self.dossiers_dir,
                sim_dossier,
                sim_current,
                baseline,
                source_dlc_path=self.source_dlc,
            )
            return {
                "ok": True,
                "dryRun": True,
                "action": "revise",
                "dossierId": sim_dossier["dossier_id"],
                "branchId": branch_id,
                "revision": dossier["revision"],
                "changed": bool(revise_res.get("changed")),
                "compliance": compact_compliance_receipt(compliance) if compliance is not None else None,
                "preflight": _compact_preflight_receipt(preflight),
                "entrySHA256": sha256_text(str(sim_current.get("formal_markdown") or "")),
                "note": "仅内存预检，未落盘未增版。",
                **({"parentVersionId": canonical_parent_vid, "parallelBranch": True} if canonical_parent_vid else {}),
            }

        revision, operation_id, digest = _operation_fields({**args, "origin": origin})
        dossier = load_dossier(args["dossierId"], dossiers_dir=self.dossiers_dir)
        replay = _replay(dossier, operation_id, digest)
        if replay:
            return replay
        if dossier["revision"] != revision:
            raise DossierConflict(f"档案当前是修订号 {dossier['revision']}，请读回变更再操作。")
        branch_id = args.get("branchId") or "main"
        current = _direction(dossier, branch_id)
        if action in _LEGACY_DROPPED_ACTIONS:
            raise ValueError("旧提案与零散资料操作已下线，请改用 revise / combat / fork / rollback / rename / template 直写版本链。")
        _normalize_guardrail_aliases(data)
        quote = _resolve_change_quote(args, data, action, origin)

        has_guardrail_update = any(field in data for field in GUARDRAIL_FIELDS)
        human_exception = (origin == "human" and action == "guardrails" and "accepted_exceptions" in data
                           and data.keys() <= {"accepted_exceptions", "reason", "userQuote", "user_quote"})
        if has_guardrail_update and not human_exception and (origin != "chat" or action not in _GUARDRAIL_CHAT_ACTIONS):
            raise ValueError("请用已明确拍板的聊天操作记录核心设计锚点或已确认例外。")
        if action == "guardrails" and not has_guardrail_update:
            raise ValueError(
                "请提交本次拍板后的核心设计锚点或已确认例外列表。"
                "expectedKeys: userQuote, data.userQuote, data.design_anchors (或 designAnchors), "
                "data.accepted_exceptions (或 acceptedExceptions)。"
            )

        parallel_meta: dict = {}
        if action == "revise" and parent_version_id:
            current, branch_id, canonical_parent_vid = self._create_parallel_branch(
                dossier, current, revision, parent_version_id, branch_label,
            )
            parallel_meta = {
                "branchId": branch_id,
                "branchName": current["branch_name"],
                "parentVersionId": canonical_parent_vid,
                "parallelBranch": True,
            }

        previous_version = _active_version(current)
        previous_tail = _tail_version(current)
        guardrails_changed = update_confirmed_guardrails(current, data, quote) if has_guardrail_update else False

        if action == "fork":
            raw_ver_id = data.get("versionId") or data.get("version_id") or args.get("versionId")
            source_version_id: str | None = None
            source_snapshot: dict | None = None
            if raw_ver_id is not None and str(raw_ver_id).strip():
                source_version_id = str(raw_ver_id).strip()
                source_snapshot = next(
                    (
                        v for v in (current.get("versions") or [])
                        if isinstance(v, dict) and v.get("version_id") == source_version_id
                    ),
                    None,
                )
                if source_snapshot is None:
                    raise FileNotFoundError(f"找不到要分叉的历史版本：{source_version_id}")
            else:
                source_version_id = _active_version(current)

            new_branch = _new_id("dir")
            if source_snapshot is not None:
                direction = {
                    "formal_markdown": str(source_snapshot.get("formal_markdown") or ""),
                    "manuscript_needs_review": False,
                    "structured_draft": deepcopy(source_snapshot.get("structured_draft") or {}),
                    "event_graph": deepcopy(source_snapshot.get("event_graph")),
                    "combat_enabled": bool(source_snapshot.get("combat_enabled", current.get("combat_enabled"))),
                    **{key: deepcopy(source_snapshot.get(key) or []) for key in GUARDRAIL_FIELDS},
                }
                if "life_tier" in source_snapshot:
                    direction["life_tier"] = source_snapshot["life_tier"]
                elif "life_tier" in current:
                    direction["life_tier"] = deepcopy(current["life_tier"])
                for key in ("tavern_binding", "worldbook_fields", "worldbook_body_literal", "template_spec"):
                    if key in source_snapshot:
                        direction[key] = deepcopy(source_snapshot[key])
            else:
                direction = {k: deepcopy(current.get(k)) for k in _DIRECTION_FIELDS if k in current}

            direction.update(
                branch_name=exact_text(data.get("name"), "方向名", 160),
                parent_branch_id=branch_id,
                parent_version_id=source_version_id,
                base_version_id=source_version_id,
                base_revision=revision,
                versions=[],
            )
            fork_reason = (
                exact_text(data["reason"], "修订说明", 2000)
                if isinstance(data.get("reason"), str) and data["reason"].strip()
                else (
                    f"从历史版本 {source_snapshot.get('edit_version') or source_version_id} 分出方向"
                    if source_snapshot is not None
                    else "从当前设定分出方向"
                )
            )
            _record_version(direction, fork_reason)
            direction["versions"][-1]["source_quote"] = quote
            dossier.setdefault("branches", {})[new_branch] = direction
            current = direction
            branch_id = new_branch
            result = {
                "versionId": _active_version(current),
                "version": _direction_display_version(current),
                **({"parentVersionId": source_version_id} if source_version_id else {}),
            }
        elif action == "guardrails":
            result = {"changed": guardrails_changed, "versionId": previous_version, "version": _direction_display_version(current)}
        elif action == "revise":
            result = self._revise(
                dossier,
                current,
                data,
                quote,
                amend=(amend and not parent_version_id),
                parent_version_id=parallel_meta.get("parentVersionId"),
            )
            if parallel_meta:
                result.update(parallel_meta)
        elif action == "archive":
            result = self._archive(dossier, current, data, quote)
        elif action == "combat":
            result = self._combat(dossier, current, data, quote)
        elif action == "rename":
            result = self._rename(dossier, current, data, quote)
        elif action == "template":
            result = self._set_template(dossier, current, data, quote)
        elif action == "collection":
            self._set_collection(dossier, current, data.get("enabled"))
            result = {"includeInCollection": current["include_in_collection"]}
        elif action == "rollback":
            target_vid = data["versionId"]
            restore_version(current, target_vid)
            active_vid = _active_version(current) or target_vid
            result = {"versionId": active_vid, "version": _direction_display_version(current)}
        else:
            raise ValueError("未识别的档案操作。")

        version_advanced = (action != "guardrails") and (_tail_version(current) != previous_tail or action == "fork")
        if guardrails_changed:
            if action != "guardrails" and version_advanced and current.get("versions"):
                current["versions"][-1]["source_quote"] = quote
            else:
                self._sync_guardrails_to_active_version(current)
            result.update(changed=True, versionId=_active_version(current), version=_direction_display_version(current))
        if has_guardrail_update:
            result.update({field: current[field] for field in GUARDRAIL_FIELDS})

        if action in {"revise", "combat"} or version_advanced:
            raw_submitted = data.get("structuredDraft") if "structuredDraft" in data else data.get("structured_draft")
            submitted_draft = raw_submitted if isinstance(raw_submitted, dict) else None
            compliance = check_dossier_revision(
                {**current, "name": dossier["name"]},
                self.protocol_baseline,
                force=action in {"revise", "combat"} and bool(current.get("combat_enabled") or current.get("structured_draft")),
                submitted_draft=submitted_draft,
            )
            if result.get("amended") and current.get("versions"):
                active_vid = _active_version(current)
                amended_ver = next(
                    (v for v in current["versions"] if isinstance(v, dict) and v.get("version_id") == active_vid),
                    current["versions"][-1] if isinstance(current["versions"][-1], dict) else None,
                )
                if amended_ver is not None:
                    if compliance is not None:
                        amended_ver["compliance"] = compliance
                    else:
                        amended_ver.pop("compliance", None)
            if compliance is not None:
                result["compliance"] = compact_compliance_receipt(compliance)

        return self._commit(
            dossier,
            operation_id,
            digest,
            branch_id,
            {"action": action, **result},
            run_preflight=version_advanced or (action == "guardrails" and guardrails_changed) or action in {"revise", "archive", "combat", "rename", "template", "rollback", "fork"},
            version_advanced=version_advanced,
        )

    def _run_unlocked_preflight(
        self,
        dossier: dict,
        branch_id: str,
        version_id: str | None,
        *,
        include_completeness: bool = True,
    ) -> tuple[dict, dict | None]:
        """在写锁释放后执行单条轻量增量排雷，并无递增 revision 地轻量写回版本摘要。"""
        from src.simulation.consistency_playtest import preflight_single_entry

        direction = _direction(dossier, branch_id)
        baseline = self.protocol_baseline()
        preflight = preflight_single_entry(
            self.dossiers_dir,
            dossier,
            direction,
            baseline,
            source_dlc_path=self.source_dlc,
        )
        # 同步内存对象并轻量回写磁盘，不递增 revision
        versions = direction.get("versions") or []
        if version_id and versions:
            for ver in versions:
                if isinstance(ver, dict) and ver.get("version_id") == version_id:
                    ver["preflight"] = deepcopy(preflight)
                    break
        direction["latest_preflight"] = deepcopy(preflight)
        try:
            attach_version_preflight(
                dossier["dossier_id"],
                branch_id,
                version_id,
                preflight,
                dossiers_dir=self.dossiers_dir,
            )
        except OSError:
            pass
        completeness = None
        if include_completeness and _catalog_kind(direction) == "character":
            completeness = compute_dossier_completeness(dossier, direction, baseline, preflight=preflight)
        return preflight, completeness

    def _commit(
        self,
        dossier: dict,
        operation_id: str,
        digest: str,
        branch_id: str,
        result: dict,
        *,
        new: bool = False,
        run_preflight: bool = False,
        version_advanced: bool = False,
    ) -> dict:
        did = dossier["dossier_id"]
        direction_for_summary = _direction(dossier, branch_id)
        action_name = str(result.get("action") or "")
        last_change = _ensure_last_change_summary(
            direction_for_summary,
            action=action_name,
        )
        sync_reminders = _build_sync_reminders(
            dossier,
            direction_for_summary,
            action=action_name,
            version_advanced=version_advanced,
            new=new,
            dossiers_dir=self.dossiers_dir,
            source_dlc=self.source_dlc,
        )
        receipt = {
            **result,
            **({"lastChangeSummary": last_change} if isinstance(last_change, dict) else {}),
            "syncReminders": sync_reminders,
            "dossierId": did,
            "branchId": branch_id,
            "operationId": operation_id,
            "savedRevision": dossier["revision"] + 1,
            "viewURL": view_url(did, port=self.port, branch=branch_id),
        }
        dossier.setdefault("_operations", {})[operation_id] = {"digest": digest, "receipt": receipt}
        try:
            save_dossier(dossier, dossiers_dir=self.dossiers_dir, new=new, combat_prechecked=True)
        except DossierConflict as conflict:
            try:
                newest = load_dossier(did, dossiers_dir=self.dossiers_dir)
            except FileNotFoundError:
                raise conflict from None
            replayed = _replay(newest, operation_id, digest)
            if replayed:
                return replayed
            raise

        response = {**receipt, "revision": dossier["revision"], "replayed": False}
        if run_preflight:
            direction = _direction(dossier, branch_id)
            vid = result.get("versionId") or _active_version(direction)
            preflight, completeness = self._run_unlocked_preflight(
                dossier, branch_id, vid, include_completeness=bool(new)
            )
            response["preflight"] = _compact_preflight_receipt(preflight)
            if new and isinstance(completeness, dict):
                response["completeness"] = {
                    k: v for k, v in completeness.items() if k not in {"preflight", "highlights"}
                }
        return response

    def _set_collection(self, dossier: dict, current: dict, enabled: object) -> None:
        if type(enabled) is not bool:
            raise ValueError("请明确是否把这条纳入自建合集。")
        if enabled:
            installed, _ = current_entry(dossier, current, self.source_dlc)
            if not collection_eligible(current, installed):
                raise ValueError("这个来源走工坊兼容维护或只读引用路径，无法加入自建合集。")
            if current.get("manuscript_needs_review"):
                raise ValueError("请先采用已更新设定的完整稿，再纳入自建合集。")
            if build_entry(dossier, current, installed) is None:
                raise ValueError("请先记入将纳入自建合集的完整条目正文。")
        current["include_in_collection"] = enabled

    def _archive(self, dossier: dict, current: dict, data: dict, quote: str) -> dict:
        """保留正文定稿别名（兼容既有调用），直接走正文修订并落版本链。"""
        raw_manuscript = data.get("manuscript") if data.get("manuscript") is not None else data.get("content")
        setting = data.get("setting")
        if raw_manuscript in (None, "") and isinstance(setting, str) and setting.strip():
            manuscript = exact_text(setting, "已交付原稿")
        else:
            manuscript = exact_text(raw_manuscript, "已交付原稿")
        current["formal_markdown"] = manuscript
        current.pop("worldbook_body_literal", None)
        current["manuscript_needs_review"] = False
        reason = str(data.get("reason") or "原样收录聊天原稿").strip()
        _record_version(current, reason)
        current["versions"][-1]["source_quote"] = quote
        return {"versionId": _last_version(current), "version": _direction_display_version(current), "changed": True}

    def _combat(self, dossier: dict, current: dict, data: dict, quote: str) -> dict:
        """直接开关战斗建档或更新战斗构筑并落版本链。"""
        has_enabled = "enabled" in data and data["enabled"] is not None
        has_draft, raw_draft = _pick_alias(data, "structuredDraft", "structured_draft")
        has_tier, raw_tier = _pick_alias(data, "lifeTier", "life_tier")

        if not has_enabled and not has_draft and not has_tier:
            raise ValueError("请提供战斗建档开关 enabled 或结构化构筑 structuredDraft。")
        if has_enabled and type(data["enabled"]) is not bool:
            raise ValueError("请明确是否进入战斗能力与技术建档。")

        changed = False
        if has_enabled:
            if bool(current.get("combat_enabled")) != data["enabled"]:
                changed = True
            current["combat_enabled"] = data["enabled"]
            current["combat_source_quote"] = quote

        if has_tier:
            tier = _parse_optional_tier(raw_tier)
            if current.get("life_tier") != tier:
                current["life_tier"] = tier
                if current is dossier:
                    dossier["life_tier"] = tier
                changed = True

        if has_draft:
            if raw_draft is None:
                if current.get("structured_draft"):
                    current["structured_draft"] = {}
                    changed = True
            else:
                if not isinstance(raw_draft, dict):
                    raise ValueError("structuredDraft 须为完整方案对象。")
                if current.get("worldbook_body_literal") or "<%" in (current.get("formal_markdown") or ""):
                    raise ValueError(
                        "当前正文是完整酒馆条目（含原始条目或 EJS 脚本）。不能仅通过 combat 修改 structuredDraft，"
                        "否则导出时会丢失本次构筑改动；请改用 revise 同时交回更新后的完整正文与 structuredDraft。"
                    )
                if not current.get("combat_enabled") and not (has_enabled and data["enabled"] is False):
                    current["combat_enabled"] = True
                    current["combat_source_quote"] = quote
                from src.domain.studio_scripts import review_script_proposal
                seed = dict(raw_draft)
                if current.get("life_tier") is not None and "lifeTier" not in seed:
                    seed["lifeTier"] = current["life_tier"]
                key, payload = review_script_proposal(
                    {**current, "name": dossier["name"], "combat_enabled": True},
                    "character_script",
                    json.dumps(seed, ensure_ascii=False),
                )
                if current.get(key) != payload:
                    current[key] = payload
                    changed = True

        if changed:
            reason = exact_text(data.get("reason", "更新战斗构筑"), "修订说明", 2000)
            _record_version(current, reason)
            current["versions"][-1]["source_quote"] = quote

        return {
            "combatEnabled": bool(current.get("combat_enabled")),
            "changed": changed,
            "versionId": _last_version(current),
            "version": _direction_display_version(current),
        }

    def _rename(self, dossier: dict, current: dict, data: dict, quote: str) -> dict:
        new_name = exact_text(data.get("name"), "档案名", 160).strip()
        old_name = dossier.get("name") or ""
        changed = new_name != old_name
        dossier["name"] = new_name
        if "tagline" in data and data["tagline"] is not None:
            new_tagline = str(data["tagline"]).strip()
            if new_tagline != dossier.get("tagline", ""):
                dossier["tagline"] = new_tagline
                changed = True
        # 事件档若使用默认自动标题，改名时同步刷新
        if _catalog_kind(current) == "event":
            wb = current.get("worldbook_fields")
            if isinstance(wb, dict) and wb.get("comment") == f"[DLC][事件]{old_name}":
                wb["comment"] = f"[DLC][事件]{new_name}"
                changed = True
        if changed:
            reason = str(data.get("reason") or f"档案更名为「{new_name}」").strip()
            _record_version(current, reason)
            current["versions"][-1]["source_quote"] = quote
        return {
            "name": dossier["name"],
            "tagline": dossier.get("tagline", ""),
            "changed": changed,
            "versionId": _last_version(current),
            "version": _direction_display_version(current),
        }

    def _set_template(self, dossier: dict, current: dict, data: dict, quote: str) -> dict:
        has_tpl, raw_tpl = _pick_alias(data, "templateSpec", "template_spec")
        if not has_tpl:
            raise ValueError("请提供模板声明 templateSpec（传 null 恢复默认官方 UID=42 模板）。")
        normalized = normalize_template_spec(raw_tpl)
        previous = normalize_template_spec(current.get("template_spec") or dossier.get("template_spec"))
        changed = normalized != previous
        if normalized["isCustom"]:
            current["template_spec"] = normalized
            if current is dossier:
                dossier["template_spec"] = normalized
        else:
            current.pop("template_spec", None)
            if current is dossier:
                dossier.pop("template_spec", None)
        if changed:
            reason = str(data.get("reason") or f"切换角色模板：{normalized['label']}").strip()
            _record_version(current, reason)
            current["versions"][-1]["source_quote"] = quote
        return {
            "templateSpec": normalized,
            "changed": changed,
            "versionId": _last_version(current),
            "version": _direction_display_version(current),
        }

    def _revise(
        self,
        dossier: dict,
        current: dict,
        data: dict,
        quote: str,
        *,
        amend: bool = False,
        parent_version_id: str | None = None,
    ) -> dict:
        version_fields = (
            "formal_markdown", "worldbook_fields", "worldbook_body_literal", "tavern_binding",
            "structured_draft", "event_graph", "combat_enabled", "template_spec", "life_tier",
            "manuscript_needs_review",
        )
        accepted_fields = {
            "content", "manuscript", "entry", "edits", "sourceRef",
            "structuredDraft", "structured_draft",
            "eventGraph", "event_graph",
            "templateSpec", "template_spec",
            "combatEnabled", "combat_enabled",
            "lifeTier", "life_tier",
            "worldbookFields", "worldbook_fields",
            "name", "tagline", "includeInCollection",
        }
        if not accepted_fields.intersection(data) and not any(field in data for field in GUARDRAIL_FIELDS):
            raise ValueError("请提供本轮确定的完整修订或条目来源。")

        def content_state():
            normalized = {key: deepcopy(current.get(key)) for key in version_fields}
            normalized["_name"] = dossier.get("name")
            normalized["_tagline"] = dossier.get("tagline", "")
            for key in ("worldbook_body_literal", "combat_enabled", "manuscript_needs_review"):
                normalized[key] = bool(normalized[key])
            return normalized

        previous = content_state()
        entry = data.get("entry") if isinstance(data.get("entry"), dict) else {}
        fields: dict = {}
        if "entry" in data and data["entry"] is not None:
            fields.update(validate_entry_fields(data["entry"]))
        has_wb, raw_wb = _pick_alias(data, "worldbookFields", "worldbook_fields")
        if has_wb and raw_wb is not None:
            fields.update(validate_entry_fields(raw_wb))

        if "contentSHA256" in data and data["contentSHA256"] is not None and "sourceRef" not in data:
            raise ValueError("来源校验值须与 sourceRef 一起提交。")
        if "sourceRef" in data and data["sourceRef"] is not None:
            binding, original = capture_binding(data["sourceRef"], data.get("contentSHA256"), self.source_dlc)
            current["tavern_binding"] = binding
            if (not any(current.get(key) for key in ("formal_markdown", "structured_draft", "event_graph"))
                    and "content" not in data and "manuscript" not in data and "content" not in entry):
                current.update(formal_markdown=original, worldbook_body_literal=True)

        if "name" in data and data["name"] not in (None, ""):
            dossier["name"] = exact_text(data["name"], "档案名", 160).strip()
        if "tagline" in data and data["tagline"] is not None:
            dossier["tagline"] = str(data["tagline"]).strip()

        if fields:
            binding = current.get("tavern_binding")
            if binding and "uid" in fields and fields["uid"] != binding["uid"]:
                raise ValueError("完整替换须保留所绑定条目的 UID。")
            current["worldbook_fields"] = {**(current.get("worldbook_fields") or {}), **fields}

        has_text_content = (
            ("content" in data and data["content"] is not None)
            or ("manuscript" in data and data["manuscript"] is not None)
            or ("content" in entry and entry["content"] is not None)
        )
        has_edits = "edits" in data and data["edits"] is not None
        ensure_exclusive_content_edits(
            has_text_content,
            has_edits,
            content_field="content/manuscript/entry.content",
            edits_field="edits",
        )
        edit_receipts: list[dict] | None = None
        if has_text_content:
            direct_content = data.get("content") if data.get("content") is not None else data.get("manuscript")
            if direct_content is not None and "content" in entry and entry["content"] is not None and direct_content != entry["content"]:
                raise ValueError("content 与条目中的完整正文不同，请保留一份。")
            content = exact_text(entry.get("content") if entry.get("content") is not None else direct_content, "完整条目正文")
            current.update(formal_markdown=content, manuscript_needs_review=False)
            if "content" in entry and entry["content"] is not None:
                current["worldbook_body_literal"] = True
            else:
                current.pop("worldbook_body_literal", None)
        elif has_edits:
            has_expected_sha, raw_expected_sha = _pick_alias(data, "expectedEntrySHA256", "expected_sha256")
            expected_sha = str(raw_expected_sha).strip() if has_expected_sha and raw_expected_sha is not None else None
            base_text = str(current.get("formal_markdown") or "")
            if not base_text and current.get("tavern_binding"):
                installed, _ = current_entry(dossier, current, self.source_dlc)
                if installed and isinstance(installed.entry.get("content"), str):
                    base_text = installed.entry["content"]
            patched, edit_receipts = apply_text_edits(
                base_text,
                data["edits"],
                expected_sha256=expected_sha or None,
            )
            current["formal_markdown"] = patched
            current["manuscript_needs_review"] = False

        has_tier, raw_tier = _pick_alias(data, "lifeTier", "life_tier")
        if has_tier:
            tier = _parse_optional_tier(raw_tier)
            current["life_tier"] = tier
            if current is dossier:
                dossier["life_tier"] = tier

        has_tpl, raw_tpl = _pick_alias(data, "templateSpec", "template_spec")
        if has_tpl:
            normalized_tpl = normalize_template_spec(raw_tpl)
            if normalized_tpl["isCustom"]:
                current["template_spec"] = normalized_tpl
            else:
                current.pop("template_spec", None)

        has_combat_flag, raw_combat = _pick_alias(data, "combatEnabled", "combat_enabled")
        if has_combat_flag and raw_combat is not None:
            if type(raw_combat) is not bool:
                raise ValueError("请明确是否启用战斗能力建档。")
            current.update(combat_enabled=raw_combat, combat_source_quote=quote)

        for aliases, target, stored in (
            (("structuredDraft", "structured_draft"), "character_script", "structured_draft"),
            (("eventGraph", "event_graph"), "event_graph", "event_graph"),
        ):
            present, value = _pick_alias(data, *aliases)
            if not present:
                continue
            if value is None:
                current[stored] = None if target == "event_graph" else {}
                continue
            if not isinstance(value, dict):
                raise ValueError(f"{aliases[0]} 须为完整方案对象。")
            if ((current.get("worldbook_body_literal") or "<%" in (current.get("formal_markdown") or ""))
                    and not (has_text_content or has_edits)):
                raise ValueError("当前正文是完整酒馆条目。修改机制时请同时交回整条新版正文或使用 edits 局部替换。")
            if target == "character_script" and not current.get("combat_enabled") and not (has_combat_flag and raw_combat is False):
                current.update(combat_enabled=True, combat_source_quote=quote)
            from src.domain.studio_scripts import review_script_proposal
            payload_in = dict(value)
            if target == "character_script" and current.get("life_tier") is not None and "lifeTier" not in payload_in:
                payload_in["lifeTier"] = current["life_tier"]
            key, payload = review_script_proposal(
                {**current, "name": dossier["name"]},
                target,
                json.dumps(payload_in, ensure_ascii=False),
            )
            current[key] = payload

        if "includeInCollection" in data and data["includeInCollection"] is not None:
            self._set_collection(dossier, current, data["includeInCollection"])

        changed = content_state() != previous
        amended = False
        if changed:
            if amend and current.get("versions"):
                active_vid = active_dossier_version_id(current)
                target_ver = next(
                    (v for v in current["versions"] if isinstance(v, dict) and v.get("version_id") == active_vid),
                    current["versions"][-1] if isinstance(current["versions"][-1], dict) else None,
                )
                if target_ver is not None:
                    target_ver["formal_markdown"] = str(current.get("formal_markdown") or "")
                    target_ver["structured_draft"] = json.loads(json.dumps(current.get("structured_draft") or {}, ensure_ascii=False))
                    target_ver["event_graph"] = json.loads(json.dumps(current.get("event_graph"), ensure_ascii=False))
                    target_ver["combat_enabled"] = bool(current.get("combat_enabled"))
                    for field in GUARDRAIL_FIELDS:
                        target_ver[field] = deepcopy(current.get(field) or [])
                    if "life_tier" in current:
                        target_ver["life_tier"] = current["life_tier"]
                    else:
                        target_ver.pop("life_tier", None)
                    for field in _VERSIONED_WORLDBOOK_FIELDS:
                        if field in current:
                            target_ver[field] = deepcopy(current[field])
                        else:
                            target_ver.pop(field, None)
                    target_ver["created_at"] = _now_iso()
                    target_ver["source_quote"] = quote
                    if isinstance(data.get("reason"), str) and data["reason"].strip():
                        target_ver["reason"] = exact_text(data["reason"], "修订说明", 2000)
                    target_ver.pop("change_summary", None)
                    amended = True
                else:
                    reason = exact_text(data.get("reason", "聊天确认修订"), "修订说明", 2000)
                    _record_version(current, reason, parent_version_id=parent_version_id)
                    current["versions"][-1]["source_quote"] = quote
            else:
                reason = exact_text(data.get("reason", "聊天确认修订"), "修订说明", 2000)
                _record_version(current, reason, parent_version_id=parent_version_id)
                new_ver = current["versions"][-1]
                new_ver["source_quote"] = quote
                if parent_version_id is not None:
                    new_ver["parent_version_id"] = parent_version_id
                    current.setdefault("version_parents", {})[new_ver["version_id"]] = parent_version_id
        return {
            "versionId": _last_version(current),
            "version": _direction_display_version(current),
            "changed": changed,
            **({"amended": True} if amended else {}),
            "includeInCollection": bool(current.get("include_in_collection")),
            **({"editReceipts": edit_receipts} if edit_receipts is not None else {}),
        }


def _tail_version(current: dict) -> str | None:
    return current["versions"][-1]["version_id"] if current.get("versions") else None


def _active_version(current: dict) -> str | None:
    return active_dossier_version_id(current)


def _last_version(current: dict) -> str | None:
    return _active_version(current)
