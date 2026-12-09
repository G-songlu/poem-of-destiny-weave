"""Character lineage, immutable fork origins, and paired build boards."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import difflib
from functools import cache
import json
import math
import re
from urllib.parse import urlencode

from src.protocol.combat_guardrail import (
    _ATTR_ALIASES,
    _PANEL_ATTRS,
    _PANEL_RESOURCES,
    _merge_panel,
    _panel_data,
    _panel_level,
    _panel_text,
    _panel_tier,
    _summary,
    check_board,
    role_tier,
)
from src.protocol.dossier_guardrail import GUARDRAIL_FIELDS, _combat_fields, check_dossier_revision
from src.domain.asset_index import iter_dossiers
from src.domain.character.portrait_overrides import all_overrides as all_portrait_overrides
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock, dossier_version_labels, draft_dossier, load_dossier, save_dossier
from src.domain.dossier.dossier_workflow import _catalog_kind, exact_text
from src.domain.knowledge_base import _TITLE_NOTE, _normalized_character_name, worldbook_entry
from src.core.safety import assert_writable_path, filesystem_path, sha256_text
from src.domain.studio_showcase import build_page, build_revision_page, presentation_data, read_page, showcase_sheets


_FILE_REF_RE = re.compile(r"^([a-z_]+):file:[^:]+:(uid:(?:0|[1-9][0-9]*))$")
_EDIT_VERSION_RE = re.compile(r"^[vV](\d+)\.(\d+)$")
_REVISION_LABEL_RE = re.compile(r"^修订\s*#?\s*(\d+)$")
_JSON_VERSION_RE = re.compile(r"""["']version["']\s*:\s*["']\s*[vV]?(\d+\.\d+(?:\.\d+){0,2})\s*["']""")
_EXPLICIT_VERSION_RE = re.compile(r"(?:当前)?版本(?:号)?\s*[:：]\s*[vV]?(\d+\.\d+(?:\.\d+){0,2})")
_INLINE_RELEASE_VERSION_RE = re.compile(r"(?<![A-Za-z0-9_./])[vV](\d+\.\d+(?:\.\d+){0,2})(?![A-Za-z0-9_.])")
_EJS_COMMENT_RE = re.compile(r"<%#[\s\S]*?%>")


def _normalize_release_version(raw: str | None) -> str | None:
    """将提取到的原始版本号（如 '4.7.0' / 'v4.7'）规范化为 'V4.7' / 'V4.7.1'。"""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().lstrip("vV")
    if not re.fullmatch(r"\d+\.\d+(?:\.\d+){0,2}", cleaned):
        return None
    parts = [int(seg) for seg in cleaned.split(".")]
    while len(parts) > 2 and parts[-1] == 0:
        parts.pop()
    return "V" + ".".join(str(seg) for seg in parts)


def _extract_source_release_version(content: str | None, title: str = "") -> str | None:
    """从酒馆原件内容/标题中只读提取自带发布版本号（忽略 EJS 构建器与 schema_version）。"""
    text = str(content or "")
    # 1. 最优先：profile.metadata.version / JSON "version": "4.7.0"
    if text:
        if m := _JSON_VERSION_RE.search(text):
            if ver := _normalize_release_version(m.group(1)):
                return ver
    # 2. 次优先：标题自带 V4.7 / v4.7.0
    if isinstance(title, str) and title.strip():
        if m := _INLINE_RELEASE_VERSION_RE.search(title):
            if ver := _normalize_release_version(m.group(1)):
                return ver
    if not text:
        return None
    stripped = _EJS_COMMENT_RE.sub("\n", text)
    # 3. 正文显式“版本: V4.7”声明
    if m := _EXPLICIT_VERSION_RE.search(stripped):
        if ver := _normalize_release_version(m.group(1)):
            return ver
    # 4. 正文稳定版本标注（例如【离析】V4.7 / V4.7待校准），跳过旧版迁移提示中的旧版本串
    found: list[tuple[tuple[int, ...], str]] = []
    for m in _INLINE_RELEASE_VERSION_RE.finditer(stripped):
        if ver := _normalize_release_version(m.group(1)):
            ver_tuple = tuple(int(p) for p in ver[1:].split("."))
            found.append((ver_tuple, ver))
    if found:
        # 角色原件内若同时提及旧版迁移（如 V4.3 -> V4.7），原件自身版本为最高版本
        found.sort(key=lambda item: item[0], reverse=True)
        return found[0][1]
    return None


def _revision_number_from_label(raw_label: object, fallback_index: int = 1) -> int:
    text = str(raw_label or "").strip()
    if m := _REVISION_LABEL_RE.fullmatch(text):
        return max(1, int(m.group(1)))
    if m := _EDIT_VERSION_RE.fullmatch(text):
        return max(1, int(m.group(2)) + 1)
    return max(1, int(fallback_index or 1))


def _format_revision_label(raw_label: object, fallback_index: int = 1) -> str:
    return f"修订 #{_revision_number_from_label(raw_label, fallback_index)}"


def _local_node_sort_key(node: dict) -> tuple[int, int]:
    rev_num = node.get("revisionNumber")
    if isinstance(rev_num, int) and rev_num >= 1:
        return (1, rev_num)
    text = str(node.get("label") or "").strip()
    if m := _REVISION_LABEL_RE.fullmatch(text):
        return (1, int(m.group(1)))
    if m := _EDIT_VERSION_RE.fullmatch(text):
        return (int(m.group(1)), int(m.group(2)) + 1)
    return (0, 0)


def _node_display_title(node: dict) -> str:
    parts: list[str] = []
    name = str(node.get("name") or "").strip()
    branch_name = str(node.get("branchName") or "").strip()
    label = str(node.get("label") or "").strip()
    if name:
        parts.append(name)
    if branch_name and not (label and label.startswith(branch_name)):
        parts.append(branch_name)
    if label:
        parts.append(label)
    return " · ".join(dict.fromkeys(parts))


def _canonical_source_ref(ref: str) -> str:
    """将非 bound_worldbook 的 :file:<name>:uid:<uid> 归一到 role:uid:<uid>，仅用于内部谱系比对。"""
    if not isinstance(ref, str):
        return ""
    cleaned = ref.strip()
    if not cleaned:
        return ""
    match = _FILE_REF_RE.fullmatch(cleaned)
    if match and match[1] != "bound_worldbook":
        return f"{match[1]}:{match[2]}"
    return cleaned


def _ref_variants(ref: str | None) -> list[str]:
    if not isinstance(ref, str):
        return []
    cleaned = ref.strip()
    if not cleaned:
        return []
    canon = _canonical_source_ref(cleaned)
    return [cleaned, canon] if canon and canon != cleaned else [cleaned]


def build_source_lineage_origin(
    source_ref: str,
    *,
    name: str,
    content: str,
    content_sha256: str,
    label: str = "酒馆原件",
) -> tuple[dict, dict]:
    """构建从酒馆原件建档时的 lineage_origin 与冻结原版 lineage_anchors 映射项。

    返回 ``(lineage_origin, lineage_anchor_entry)``，调用方可直接赋值：
    ``dossier["lineage_origin"] = origin`` 与
    ``dossier.setdefault("lineage_anchors", {}).update(anchor_entry)``。
    """
    from src.core.scanner import extract_life_tier_and_race

    ref = str(source_ref or "").strip()
    if not ref:
        raise ValueError("source_ref 不能为空。")
    clean_name = str(name or "").strip() or "酒馆原件"
    text = content if isinstance(content, str) else str(content or "")
    digest = str(content_sha256 or "").strip() or sha256_text(text)
    clean_label = str(label or "").strip() or "酒馆原件"
    now_iso = datetime.now(timezone.utc).isoformat()
    anchor_id = f"tavern-version:{digest}:{ref}" if digest else f"tavern:{ref}"
    ext_tier = extract_life_tier_and_race(text)[0] if text else None
    source_version = _extract_source_release_version(text, clean_name)
    display_label = (
        f"{clean_label} · {source_version}"
        if source_version and source_version not in clean_label
        else clean_label
    )

    lineage_origin = {
        "source_kind": "tavern",
        "source_ref": ref,
        "source_branch_id": None,
        "source_version_id": digest or None,
        "source_node_id": anchor_id,
        "source_name": clean_name,
        "source_label": display_label,
        "source_release_version": source_version,
        "content_sha256": digest,
        "forked_at": now_iso,
    }
    anchor_node = {
        "id": anchor_id,
        "kind": "tavern",
        "dossierId": None,
        "sourceRef": ref,
        "branchId": None,
        "versionId": digest or None,
        "name": clean_name,
        "branchName": clean_label,
        "label": display_label,
        "versionLabel": display_label,
        "sourceVersion": source_version,
        "current": False,
        "archived": False,
        "lifeTier": ext_tier,
        "review": None,
        "grade": None,
        "contentSHA256": digest,
        "createdAt": now_iso,
    }
    anchor_direction = {
        "formal_markdown": text,
        "worldbook_body_literal": "<%" in text,
        "structured_draft": {},
        "contentSHA256": digest,
        "name": clean_name,
        "label": clean_label,
    }
    lineage_anchor_entry = {
        anchor_id: {
            "node": anchor_node,
            "direction": anchor_direction,
        }
    }
    return lineage_origin, lineage_anchor_entry


def _local_id(did, branch, version):
    return f"dossier:{did}:{branch}:{version}"


def _grade(compliance):
    counts = (compliance or {}).get("counts") or {}
    return next((level for level in ("red", "yellow", "green") if counts.get(level)), None)


def _life_tier(version, baseline):
    if tier := role_tier(version):
        return tier
    content, draft = _combat_fields(version)
    if tier := role_tier({"formal_markdown": content}):
        return tier
    panel = _merge_panel(_panel_text(content), _panel_data(draft))
    level = _panel_level(panel)
    return _panel_tier(level, baseline()) if level is not None else None


def _active_version_id(direction: dict) -> str | None:
    versions = direction.get("versions") or []
    if not versions:
        return None
    active_vid = direction.get("active_version_id")
    if active_vid and any(v.get("version_id") == active_vid for v in versions if isinstance(v, dict)):
        return str(active_vid)
    return versions[-1].get("version_id")


def _local_node(dossier, direction, branch, version, label, baseline, *, index: int = 1):
    did, vid = dossier["dossier_id"], version["version_id"]
    grade = _grade(version.get("compliance"))
    rev_num = _revision_number_from_label(label, index)
    display_label = f"修订 #{rev_num}"
    branch_name = direction.get("branch_name") or "主线"
    active_vid = _active_version_id(direction)
    parent_vid = version.get("parent_version_id") or (direction.get("version_parents") or {}).get(vid)
    node = {
        "id": _local_id(did, branch, vid), "kind": "dossier", "dossierId": did,
        "branchId": branch, "versionId": vid, "name": dossier["name"], "sourceRef": None,
        "branchName": branch_name, "label": display_label, "versionLabel": display_label,
        "revisionNumber": rev_num,
        "current": vid == active_vid,
        "archived": bool(direction.get("archived") or direction.get("status") == "archived"),
        "lifeTier": _life_tier(version, baseline), "review": grade, "grade": grade,
        "createdAt": version.get("created_at") or None,
        "reason": version.get("reason") or "",
    }
    if parent_vid:
        node["parentVersionId"] = str(parent_vid)
    if version.get("preflight") is not None:
        node["preflight"] = version["preflight"]
    return node


def _tavern_node(character, *, content: str | None = None, title: str = ""):
    ref = character["sourceRef"]
    source_version = character.get("sourceVersion")
    if not source_version and content is not None:
        source_version = _extract_source_release_version(content, title or str(character.get("name") or ""))
    label = f"酒馆现装 · {source_version}" if source_version else "酒馆现装"
    return {
        "id": "tavern:" + ref,
        "kind": "tavern",
        "dossierId": None,
        "sourceRef": ref,
        "branchId": None,
        "versionId": None,
        "name": character["name"],
        "branchName": "酒馆现装",
        "label": label,
        "versionLabel": label,
        "sourceVersion": source_version or None,
        "current": True,
        "archived": False,
        "lifeTier": character.get("lifeTier"),
        "review": None,
        "grade": None,
    }


def _reference(ref):
    identity = ref.get("id") if isinstance(ref, dict) else ref
    if isinstance(identity, str) and re.fullmatch(r"(?:build:[a-f0-9]{64}:\d{1,3}|milestone:[a-f0-9]{64})", identity):
        return {"snapshot": identity}
    if isinstance(ref, dict):
        if ref.get("sourceRef") or ref.get("dossierId"):
            for field in ("sourceRef", "dossierId", "branchId", "versionId"):
                value = ref.get(field)
                if value is not None and (not isinstance(value, str) or not value or len(value) > 512):
                    raise ValueError("请选择有效的角色与版本。")
            return ref
        ref = ref.get("id")
    if isinstance(ref, str):
        if ref.startswith("tavern:"):
            return {"sourceRef": ref.removeprefix("tavern:")}
        if ref.startswith("tavern-version:"):
            _, digest, source = ref.split(":", 2)
            return {"sourceRef": source, "versionId": digest}
        if len(ref) <= 512 and re.fullmatch(r"[a-z_]+(?::file:[^:]+)?:uid:(?:0|[1-9][0-9]*)", ref):
            return {"sourceRef": ref}
        parts = ref.split(":")
        if parts[0] == "dossier":
            if len(parts) == 4:
                return {"dossierId": parts[1], "branchId": parts[2],
                        "versionId": None if parts[3] in {"", "latest"} else parts[3]}
            if len(parts) == 3:
                return {"dossierId": parts[1], "branchId": parts[2]}
            if len(parts) == 2 and parts[1]:
                return {"dossierId": parts[1], "branchId": "main"}
    raise ValueError("请选择谱系上的角色版本。")


def _directions(dossier):
    return {"main": dossier, **(dossier.get("branches") or {})}


def _origin_id(origin):
    if origin.get("source_node_id"):
        return origin["source_node_id"]
    if origin.get("source_kind") == "tavern":
        digest = origin.get("source_version_id")
        return f"tavern-version:{digest}:{origin['source_ref']}" if digest else "tavern:" + origin["source_ref"]
    return _local_id(origin["source_dossier_id"], origin["source_branch_id"], origin["source_version_id"])


def _snapshot_board(service, node, direction):
    content, draft = _combat_fields(direction)
    return build_revision_page(node["name"], node["label"], content, service.dossiers.protocol_baseline(),
                               dossier=direction, draft=draft)


def _frozen(service, identity, *, source_ref: str | None = None, version_id: str | None = None):
    canon_source = _canonical_source_ref(source_ref or "") if source_ref else ""
    fallback_match = None
    for item in iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir):
        anchors = item.get("lineage_anchors") or {}
        frozen = anchors.get(identity)
        if frozen:
            return _frozen_node(frozen["node"]), frozen["direction"]
        if canon_source:
            for entry in anchors.values():
                if not isinstance(entry, dict):
                    continue
                node = entry.get("node") or {}
                if _canonical_source_ref(node.get("sourceRef") or "") != canon_source:
                    continue
                if version_id and node.get("versionId") == version_id:
                    return _frozen_node(node), entry["direction"]
                if not version_id and fallback_match is None:
                    fallback_match = (_frozen_node(node), entry["direction"])
    if fallback_match is not None:
        return fallback_match
    raise FileNotFoundError("找不到这个历史版本。")


def _frozen_node(node):
    if node.get("kind") == "tavern":
        raw_label = str(node.get("label") or "").strip()
        source_version = node.get("sourceVersion")
        if not raw_label or raw_label == "酒馆现装":
            label = f"派生时的酒馆原件 · {source_version}" if source_version else "派生时的酒馆原件"
        elif raw_label.startswith("酒馆现装 · "):
            suffix = raw_label.removeprefix("酒馆现装 · ").strip()
            label = f"派生时的酒馆原件 · {suffix}" if suffix else "派生时的酒馆原件"
        else:
            label = raw_label
        raw_branch = node.get("branchName")
        branch_name = "酒馆原件" if (not raw_branch or raw_branch == "酒馆现装") else raw_branch
        return {**node, "current": False, "label": label, "versionLabel": label, "branchName": branch_name}
    if node.get("kind") == "dossier":
        rev_num = _revision_number_from_label(node.get("label"), node.get("revisionNumber") or 1)
        display_label = f"修订 #{rev_num}"
        return {
            **node,
            "current": False,
            "label": display_label,
            "versionLabel": display_label,
            "revisionNumber": rev_num,
        }
    return {**node, "current": False}


def _source_entry(service, source):
    paths = ({"primary_dlc": service.source_dlc_path}
             if service.source_dlc_path and isinstance(source, str) and source.startswith("primary_dlc:uid:")
             else None)
    return worldbook_entry(source, source_paths=paths)


def _source_content(service, source):
    _, _, _, entry = _source_entry(service, source)
    return entry.get("content") or ""


def _fallback_tavern_character(service, source: str) -> tuple[dict, str] | None:
    from src.core.scanner import extract_life_tier_and_race
    from src.domain.character.character_panel import character_name_from_title
    from src.core.safety import entry_name

    try:
        role, _, _, entry = _source_entry(service, source)
    except (FileNotFoundError, ValueError, OSError):
        return None
    if role == "candlc_framework":
        return None
    content = str(entry.get("content") or "")
    title = str(entry.get("comment") or entry.get("name") or "")
    name = character_name_from_title(title, role) or entry_name(title) or title or source
    name = _TITLE_NOTE.sub("", name).strip() or name
    tier = extract_life_tier_and_race(content)[0] if content else None
    return {"sourceRef": source, "name": name, "lifeTier": tier}, content


def _source_exceptions(service, ref: str) -> list[dict]:
    if not ref or not hasattr(service, "source_project_state"):
        return []
    try:
        state = service.source_project_state(ref)
    except Exception:
        return []
    records = state.get("accepted_exceptions") if isinstance(state, dict) else None
    return list(records) if isinstance(records, list) else []


def _installed_node(service, ref):
    source, requested = ref["sourceRef"], ref.get("versionId")
    canon = _canonical_source_ref(source)
    rows = service.tavern_characters(include_build=False)["characters"]
    character = next((row for row in rows if row["sourceRef"] == source), None)
    if character is None and canon:
        character = next((row for row in rows if _canonical_source_ref(row["sourceRef"]) == canon), None)
    if character:
        matched_ref = character["sourceRef"]
        try:
            content = _source_content(service, source)
        except (FileNotFoundError, ValueError, OSError):
            content = _source_content(service, matched_ref)
        digest = sha256_text(content)
        if not requested or requested == digest:
            node = _tavern_node(character, content=content)
            node.update(id=f"tavern-version:{digest}:{matched_ref}", versionId=digest)
            exceptions = _source_exceptions(service, matched_ref) or _source_exceptions(service, source)
            direction = {"formal_markdown": content, "worldbook_body_literal": True, "structured_draft": {}}
            if exceptions:
                direction["accepted_exceptions"] = exceptions
            return node, direction
    else:
        for cand in _ref_variants(source):
            fallback = _fallback_tavern_character(service, cand)
            if fallback is None:
                continue
            character, content = fallback
            digest = sha256_text(content)
            if not requested or requested == digest:
                node = _tavern_node(character, content=content)
                node.update(id=f"tavern-version:{digest}:{cand}", versionId=digest)
                exceptions = _source_exceptions(service, cand) or _source_exceptions(service, source)
                direction = {"formal_markdown": content, "worldbook_body_literal": "<%" in content, "structured_draft": {}}
                if exceptions:
                    direction["accepted_exceptions"] = exceptions
                return node, direction
    if requested:
        return _frozen(service, f"tavern-version:{requested}:{source}", source_ref=source, version_id=requested)
    try:
        return _frozen(service, f"tavern:{source}", source_ref=source)
    except FileNotFoundError:
        pass
    raise FileNotFoundError("找不到这个酒馆现装角色。")


def resolve_node(service, ref):
    """Resolve a node against its recorded version, disregarding client-supplied display data."""
    ref = _reference(ref)
    if "snapshot" in ref:
        return _resolve_snapshot(service, ref["snapshot"])
    if ref.get("sourceRef"):
        if ref.get("dossierId"):
            raise ValueError("请选择一个来源。")
        node, direction = _installed_node(service, ref)
    else:
        did = ref["dossierId"]
        branch = ref.get("branchId") or "main"
        vid = ref.get("versionId")
        try:
            dossier, direction = service.dossiers.load_direction({"dossierId": did, "branchId": branch})
            versions = direction.get("versions") or []
            if not versions:
                raise FileNotFoundError("这个方向尚无可选版本。")
            vid = vid or _active_version_id(direction) or versions[-1]["version_id"]
            snapshot = service.dossiers.version(did, vid, branch)
            node = _local_node(dossier, direction, branch, snapshot, snapshot["edit_version"], service.dossiers.protocol_baseline)
            direction = snapshot
        except FileNotFoundError:
            if not vid:
                raise
            identity = _local_id(did, branch, vid)
            node, direction = _frozen(service, identity)
    board = _snapshot_board(service, node, direction)
    plan = next(iter(board["value"]["plans"]), {})
    grade = _grade(board.get("compliance"))
    node.update(lifeTier=board["value"].get("lifeTier") or node.get("lifeTier"), grade=grade, review=grade)
    return {"node": node, "direction": direction, "board": board, "plan": plan}


def _milestone_path(service):
    return assert_writable_path(service.dossiers.dossiers_dir.parent / "lineage_milestones.json")


def _milestones(service):
    try:
        records = json.loads(filesystem_path(_milestone_path(service)).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(records, list) or not all(isinstance(row, dict) and row.get("id") for row in records):
        raise ValueError("里程碑记录无法读取，请检查备份。")
    return records


def _snapshot_node(identity, owner, plan, board, label, summary):
    kind = identity.split(":", 1)[0]
    badge = "历史里程碑" if kind == "milestone" else "构筑演进"
    return {"id": identity, "kind": kind, "badge": badge, "name": owner["name"],
            "dossierId": owner.get("dossierId"), "sourceRef": owner.get("sourceRef"),
            "branchId": None, "versionId": identity, "branchName": badge, "label": label,
            "summary": summary, "current": False, "archived": False, "grade": None, "review": None,
            "lifeTier": role_tier(plan) or role_tier(board) or owner.get("lifeTier")}


def _snapshot_entries(service, originals):
    """Resolve explicit references first. A name alone can only identify a unique character."""
    by_ref, by_canon_ref, by_dossier, by_name = {}, {}, {}, {}
    available = {node["id"] for node in originals}
    for node in originals:
        if node["kind"] not in ("dossier", "tavern"):
            continue
        key = node.get("dossierId") or node["sourceRef"]
        bucket = by_dossier if node.get("dossierId") else by_ref
        if key not in bucket or (node["current"] and node["branchId"] in (None, "main")):
            bucket[key] = node
        if node["kind"] == "tavern" and node.get("sourceRef"):
            canon = _canonical_source_ref(node["sourceRef"])
            if canon and (canon not in by_canon_ref or node.get("current")):
                by_canon_ref[canon] = node
        by_name.setdefault(node["name"], set()).add(key)

    def owner(meta):
        source, did, name = (meta.get(k) for k in ("sourceRef", "dossierId", "characterName"))
        if isinstance(source, str) and source.startswith("dossier:"):
            did = source.split(":")[1]
        match = by_dossier.get(did) if isinstance(did, str) else None
        if match is None and isinstance(source, str):
            match = by_ref.get(source) or by_canon_ref.get(_canonical_source_ref(source))
        if match is None and isinstance(name, str) and len(by_name.get(name, ())) == 1:
            key = next(iter(by_name[name]))
            match = by_dossier.get(key) or by_ref[key]
        if match is not None:
            return match
        if isinstance(name, str) and name.strip():
            return {"name": name, "sourceRef": source, "dossierId": did,
                    "ownerId": did or ("tavern:" + _canonical_source_ref(source) if source else "character:" + name)}
        return None

    for _, sheet, page in reversed(list(showcase_sheets(service.showcase_cache, "build"))):
        board = page.get("value") or {}
        is_cocreate = board.get("coCreate") is True
        previous = {}
        for index, plan in enumerate(board.get("plans") or []):
            if not isinstance(plan, dict):
                continue
            character = owner({**page, **board, **plan})
            if not character:
                continue
            ident = f"build:{sheet}:{index}"
            summary = plan.get("purpose") or plan.get("summary") or plan.get("description") or ""
            node = _snapshot_node(ident, character, plan, board, plan["name"], summary)
            node.update(reviewNotes=plan.get("reviewNotes") or [], evolutionSummary=board.get("evolutionSummary") or [])
            family = _owner(character)
            parent = character.get("id") if is_cocreate else (previous.get(family) or character.get("id"))
            yield node, family, parent
            available.add(ident)
            if not is_cocreate:
                previous[family] = ident
    prior = {}
    for record in _milestones(service):
        character = owner(record)
        if character:
            ident = record["id"]
            node = _snapshot_node(ident, character, record["buildSnapshot"], {}, record["title"], record["summary"])
            family = _owner(character)
            parent = record.get("parentId")
            yield node, family, parent if parent in available else prior.get(family) or character.get("id")
            available.add(ident)
            prior[family] = ident


def _owner(node):
    if node.get("ownerId"):
        return node["ownerId"]
    if node.get("dossierId"):
        return node["dossierId"]
    return "tavern:" + _canonical_source_ref(node.get("sourceRef") or "")


def _condensed_plan_key(key, plans, index):
    # Match the identity used by the build board when the same sheet contains several plans.
    if index == 0 and not (key.startswith("dossier:") and len(plans) > 1):
        return key
    plan = plans[index]
    token = plan.get("versionId") or plan.get("id") or plan.get("name")
    scope = {"plan": token} if token else {}
    if any(i != index and other.get("name") == plan.get("name") for i, other in enumerate(plans)):
        scope["index"] = index
    return key + "#" + urlencode(scope) if scope else key


def _resolve_snapshot(service, ident):
    node = next((n for n in lineage_tree(service)["nodes"] if n["id"] == ident), None)
    if not node:
        raise FileNotFoundError("找不到这份构筑快照。")
    target = None
    if node["kind"] == "build":
        _, sheet, index = ident.split(":")
        board = read_page("build", sheet, service.showcase_cache, baseline_loader=service.dossiers.protocol_baseline)["value"]
        target = _condensed_plan_key(board.get("sourceRef") or "sheet:" + sheet, board["plans"], int(index))
        plan = deepcopy(board["plans"][int(index)])
        board = {**board, "plans": [plan]}
    else:
        row = next((row for row in _milestones(service) if row["id"] == ident), None)
        if row is None:
            raise FileNotFoundError("找不到这份里程碑。")
        plan = deepcopy(row["buildSnapshot"])
        board = {"plans": [plan], "lifeTier": node["lifeTier"]}
    review = check_board(board, service.dossiers.protocol_baseline())
    node.update(review=_grade(review), grade=_grade(review))
    return {"node": node, "plan": plan, "condensedTargetKey": target, "board": build_page(node["name"], board, review),
            "direction": {"formal_markdown": node["summary"], "structured_draft": {**plan, "lifeTier": node["lifeTier"]}}}


def register_milestone(service, body):
    title = exact_text(body.get("title"), "里程碑名称", 160).strip()
    summary = exact_text(body.get("summary"), "剧情摘要", 12000).strip()
    selected = None
    if body.get("node"):
        selected = resolve_node(service, body["node"])
    elif body.get("dossierId") or body.get("sourceRef"):
        selected = resolve_node(service, {key: body[key] for key in ("dossierId", "sourceRef") if body.get(key)})
    owner = selected["node"] if selected else {}
    name = owner.get("name") or exact_text(body.get("characterName"), "角色名", 160).strip()
    plan = body.get("buildSnapshot", selected["plan"] if selected else None)
    if not isinstance(plan, dict):
        raise ValueError("请提供这次里程碑的构筑快照。")
    plan = {**plan, "name": plan.get("name") or title}
    if owner.get("lifeTier"):
        plan.setdefault("lifeTier", owner["lifeTier"])
    if body.get("buildSnapshot") is not None or not selected or selected["plan"]:
        presentation_data({"buildBoard": {"plans": [plan]}})
    row = {"characterName": name, "sourceRef": owner.get("sourceRef"), "dossierId": owner.get("dossierId"),
           "title": title, "summary": summary, "buildSnapshot": plan, "parentId": owner.get("id")}
    ident = "milestone:" + sha256_text(json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False))
    path = _milestone_path(service)
    with _dossier_write_lock(path.parent):
        rows = _milestones(service)
        if not any(old["id"] == ident for old in rows):
            rows.append({**row, "id": ident, "createdAt": datetime.now(timezone.utc).isoformat()})
            _atomic_write(path, json.dumps(rows, ensure_ascii=False, indent=2).encode("utf-8"))
    return {"node": _snapshot_node(ident, {**owner, "name": name}, plan, {}, title, summary)}


def _branch_parent(direction, parent, branch, did, *, directions=None):
    dir_versions = direction.get("versions") or []
    if not dir_versions:
        return None
    explicit_parent_vid = (
        direction.get("parent_version_id")
        or direction.get("base_version_id")
        or (dir_versions[0].get("parent_version_id") if isinstance(dir_versions[0], dict) else None)
    )
    if explicit_parent_vid:
        search_items = directions.items() if isinstance(directions, dict) else ((branch, parent),)
        for b_id, b_dir in search_items:
            if not isinstance(b_dir, dict):
                continue
            if any(
                isinstance(v, dict) and v.get("version_id") == explicit_parent_vid
                for v in (b_dir.get("versions") or [])
            ):
                return _local_id(did, b_id, explicit_parent_vid)
    # Older branches record their creation timestamp and parent direction, but no parent version ID.
    versions = (parent or {}).get("versions") or []
    labels = dossier_version_labels(direction)
    if not labels or labels[0] != "v1.0":
        return None
    when = dir_versions[0].get("created_at") if isinstance(dir_versions[0], dict) else None
    eligible = [v for v in versions if when and v.get("created_at") and v["created_at"] <= when]
    if not eligible:
        return None
    return _local_id(did, branch, eligible[-1]["version_id"])


def _flag_true(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes"}


def _origin_owner_key(origin: dict | None) -> str | None:
    if not isinstance(origin, dict):
        return None
    if did := origin.get("source_dossier_id"):
        return str(did)
    if ref := origin.get("source_ref"):
        canon = _canonical_source_ref(str(ref))
        return ("tavern:" + canon) if canon else None
    return None


def _binding_source_ref(direction: dict | None) -> str:
    if not isinstance(direction, dict):
        return ""
    binding = direction.get("tavern_binding")
    if not isinstance(binding, dict):
        return ""
    raw = binding.get("ref") or binding.get("sourceRef")
    return raw.strip() if isinstance(raw, str) else ""


def _dossier_external_refs(dossier: dict) -> tuple[str, list[tuple[str, str]], list[str]]:
    """返回 (origin_source_ref, [(branch_id, binding_ref), ...], anchor_source_refs)。"""
    origin_ref = ""
    origin = dossier.get("lineage_origin")
    if isinstance(origin, dict) and isinstance(origin.get("source_ref"), str) and origin["source_ref"].strip():
        origin_ref = origin["source_ref"].strip()
    elif isinstance(dossier.get("origin_source_ref"), str) and dossier["origin_source_ref"].strip():
        origin_ref = dossier["origin_source_ref"].strip()

    bindings: list[tuple[str, str]] = []
    for branch_id, direction in _directions(dossier).items():
        if not isinstance(direction, dict):
            continue
        bref = _binding_source_ref(direction)
        if bref:
            bindings.append((branch_id, bref))
        elif branch_id != "main" and isinstance(direction.get("origin_source_ref"), str) and direction["origin_source_ref"].strip():
            bindings.append((branch_id, direction["origin_source_ref"].strip()))

    anchor_refs: list[str] = []
    for entry in (dossier.get("lineage_anchors") or {}).values():
        if isinstance(entry, dict):
            node = entry.get("node") or {}
            if isinstance(node.get("sourceRef"), str) and node["sourceRef"].strip():
                anchor_refs.append(node["sourceRef"].strip())
    return origin_ref, bindings, anchor_refs


def _link_owner(adj: dict[str, set[str]], left: str, right: str) -> None:
    if not left or not right or left == right:
        return
    adj.setdefault(left, set()).add(right)
    adj.setdefault(right, set()).add(left)


def lineage_tree(service, first=None):
    params = first if isinstance(first, dict) else {}
    target_dossier = str(params.get("dossierId") or "").strip()
    target_ref = str(params.get("sourceRef") or "").strip()
    family_only = _flag_true(params.get("familyOnly"))
    scoped = bool(target_dossier or target_ref) or family_only

    nodes, edges, anchors = {}, [], {}
    baseline = cache(service.dossiers.protocol_baseline)
    all_dossiers = list(iter_dossiers(dossiers_dir=service.dossiers.dossiers_dir))
    tavern_rows = list(service.tavern_characters(include_build=not scoped)["characters"])
    seen_tavern_canons = {_canonical_source_ref(str(row.get("sourceRef") or "")) for row in tavern_rows}

    if target_ref:
        canon_target = _canonical_source_ref(target_ref)
        if canon_target and canon_target not in seen_tavern_canons:
            for cand in _ref_variants(target_ref):
                fb = _fallback_tavern_character(service, cand)
                if fb is not None:
                    tavern_rows.append(fb[0])
                    seen_tavern_canons.add(canon_target)
                    break

    # 若本地新建角色已导出装入酒馆/临时世界书（尚未带工坊签名，未出现在 tavern_characters），按规范角色名补齐到演化树候选池
    dossier_norm_names = {
        _normalized_character_name(_TITLE_NOTE.sub("", str(d.get("name") or "")).strip())
        for d in all_dossiers
    } - {""}
    if dossier_norm_names:
        try:
            from src.domain.knowledge_base import SOURCE_LABELS, _indexed_character_book
            _, books = service.character_books()
            for role, path, use_file in books:
                for rec in _indexed_character_book(role, path):
                    if rec.get("disabled"):
                        continue
                    rec_name = str(rec.get("name") or "").strip()
                    norm_rec = _normalized_character_name(_TITLE_NOTE.sub("", rec_name).strip())
                    if norm_rec not in dossier_norm_names:
                        continue
                    uid = rec.get("uid")
                    ref = f"{role}:file:{path.name}:uid:{uid}" if use_file else f"{role}:uid:{uid}"
                    canon = _canonical_source_ref(ref)
                    if canon and canon not in seen_tavern_canons:
                        tavern_rows.append({
                            "sourceRef": ref,
                            "name": rec_name,
                            "lifeTier": rec.get("lifeTier"),
                            "sourceLabel": SOURCE_LABELS.get(role, role),
                        })
                        seen_tavern_canons.add(canon)
        except Exception:
            pass

    # 建立唯一规范角色名兜底关联（本地新建草稿 → 导出安装成酒馆现装，尚无显式 tavern_binding 时也能挂在同一家族树）
    tavern_by_norm_name: dict[str, list[dict]] = {}
    for character in tavern_rows:
        norm = _normalized_character_name(_TITLE_NOTE.sub("", str(character.get("name") or "")).strip())
        if norm:
            tavern_by_norm_name.setdefault(norm, []).append(character)
    unbound_dossiers_by_norm_name: dict[str, list[dict]] = {}
    dossier_refs_map: dict[str, tuple[str, list[tuple[str, str]], list[str]]] = {}
    for dossier in all_dossiers:
        did = dossier["dossier_id"]
        origin_ref, bindings, anchor_refs = _dossier_external_refs(dossier)
        dossier_refs_map[did] = (origin_ref, bindings, anchor_refs)
        has_explicit_link = bool(
            origin_ref
            or bindings
            or anchor_refs
            or _origin_owner_key(dossier.get("lineage_origin"))
        )
        if not has_explicit_link:
            norm = _normalized_character_name(_TITLE_NOTE.sub("", str(dossier.get("name") or "")).strip())
            if norm:
                unbound_dossiers_by_norm_name.setdefault(norm, []).append(dossier)

    promoted_bindings: dict[str, str] = {}
    for norm, matched_dossiers in unbound_dossiers_by_norm_name.items():
        matched_tavern = tavern_by_norm_name.get(norm) or []
        if len(matched_dossiers) == 1 and len(matched_tavern) == 1:
            promoted_bindings[matched_dossiers[0]["dossier_id"]] = matched_tavern[0]["sourceRef"]

    selected_dossiers = all_dossiers
    family_canon_refs: set[str] = set()
    family_owners: set[str] = set()
    if scoped:
        adj: dict[str, set[str]] = {}
        for dossier in all_dossiers:
            did = dossier["dossier_id"]
            adj.setdefault(did, set())
            if parent_owner := _origin_owner_key(dossier.get("lineage_origin")):
                _link_owner(adj, did, parent_owner)
            origin_ref, bindings, anchor_refs = dossier_refs_map[did]
            for raw_ref in (origin_ref, *(ref for _, ref in bindings), *anchor_refs, promoted_bindings.get(did) or ""):
                canon = _canonical_source_ref(raw_ref)
                if canon:
                    _link_owner(adj, did, "tavern:" + canon)
            for anchor in (dossier.get("lineage_anchors") or {}).values():
                if isinstance(anchor, dict):
                    anode = anchor.get("node") or {}
                    if adid := anode.get("dossierId"):
                        _link_owner(adj, did, str(adid))

        seeds = []
        if target_dossier:
            seeds.append(target_dossier)
        if target_ref:
            canon_target = _canonical_source_ref(target_ref)
            if canon_target:
                seeds.append("tavern:" + canon_target)
                family_canon_refs.add(canon_target)
        stack = list(seeds)
        while stack:
            cur = stack.pop()
            if cur in family_owners:
                continue
            family_owners.add(cur)
            if cur.startswith("tavern:"):
                family_canon_refs.add(cur.removeprefix("tavern:"))
            for nxt in adj.get(cur, ()):
                if nxt not in family_owners:
                    stack.append(nxt)
        selected_dossiers = [d for d in all_dossiers if d["dossier_id"] in family_owners]

    pending_origin_edges: list[tuple[str, str, str | None]] = []
    pending_branch_origin_edges: list[tuple[str, str, str | None, str | None]] = []
    pending_installed_edges: list[tuple[str, str, str, bool]] = []
    empty_main_refs: list[str] = []
    for dossier in selected_dossiers:
        did = dossier["dossier_id"]
        directions = _directions(dossier)
        dossier_anchors = {
            key: val["node"]
            for key, val in (dossier.get("lineage_anchors") or {}).items()
            if isinstance(val, dict) and isinstance(val.get("node"), dict)
        }
        anchors.update(dossier_anchors)
        if scoped:
            for anchor_node in dossier_anchors.values():
                if canon := _canonical_source_ref(anchor_node.get("sourceRef") or ""):
                    family_canon_refs.add(canon)
                    family_owners.add("tavern:" + canon)

        main_first_id = None
        main_last_id = None
        branch_endpoints: dict[str, tuple[str, str]] = {}
        for branch, direction in directions.items():
            versions = direction.get("versions") or []
            if not versions:
                continue
            for idx, (version, label) in enumerate(zip(versions, dossier_version_labels(direction)), 1):
                node = _local_node(dossier, direction, branch, version, label, baseline, index=idx)
                nodes[node["id"]] = node
            first_id = _local_id(did, branch, versions[0]["version_id"])
            active_vid = _active_version_id(direction) or versions[-1]["version_id"]
            last_id = _local_id(did, branch, active_vid)
            branch_endpoints[branch] = (first_id, last_id)
            if branch == "main":
                main_first_id, main_last_id = first_id, last_id
                if origin := dossier.get("lineage_origin"):
                    fork_id = dossier.get("lineage_first_id") or first_id
                    pending_origin_edges.append((_origin_id(origin), fork_id, origin.get("source_ref")))
                elif isinstance(dossier.get("origin_source_ref"), str) and dossier["origin_source_ref"].strip():
                    orig_ref = dossier["origin_source_ref"].strip()
                    pending_origin_edges.append(("tavern:" + orig_ref, first_id, orig_ref))
            else:
                branch_pvid = str(
                    direction.get("parent_version_id")
                    or direction.get("base_version_id")
                    or (versions[0].get("parent_version_id") if isinstance(versions[0], dict) else "")
                    or ""
                ).strip()
                if branch_pvid in {"__origin__", "origin", "root"}:
                    origin_meta = dossier.get("lineage_origin") if isinstance(dossier.get("lineage_origin"), dict) else None
                    raw_from = None
                    raw_ref = None
                    if origin_meta:
                        raw_from = _origin_id(origin_meta)
                        raw_ref = origin_meta.get("source_ref")
                    elif isinstance(dossier.get("origin_source_ref"), str) and dossier["origin_source_ref"].strip():
                        raw_ref = dossier["origin_source_ref"].strip()
                        raw_from = "tavern:" + raw_ref
                    elif bref := (_binding_source_ref(dossier) or _binding_source_ref(direction)):
                        raw_ref = bref
                        raw_from = "tavern:" + bref
                    elif dossier_anchors:
                        raw_from = next(iter(dossier_anchors))
                        raw_ref = dossier_anchors[raw_from].get("sourceRef")
                    if raw_from:
                        pending_branch_origin_edges.append((
                            raw_from,
                            first_id,
                            raw_ref,
                            str(direction.get("branch_name") or branch),
                        ))
                else:
                    parent = direction.get("parent_branch_id") or "main"
                    ancestor = _branch_parent(direction, directions.get(parent) or {}, parent, did, directions=directions)
                    if ancestor:
                        branch_edge = {"from": ancestor, "to": first_id, "kind": "branch"}
                        if direction.get("branch_name"):
                            branch_edge["branchName"] = direction["branch_name"]
                        edges.append(branch_edge)

        # 处理 tavern_binding 与唯一名转正的现装节点连接
        has_explicit_origin = bool(dossier.get("lineage_origin") or dossier.get("origin_source_ref"))
        origin_ref_ext, bindings, _ = dossier_refs_map[did]
        if not main_first_id:
            if origin_ref_ext:
                empty_main_refs.append(origin_ref_ext)
            for _, bref in bindings:
                if bref:
                    empty_main_refs.append(bref)
        first_reason = str(((dossier.get("versions") or [{}])[0]).get("reason") or "")
        looks_opened_from_tavern = (
            not has_explicit_origin
            and bool(bindings)
            and any(token in first_reason for token in ("酒馆", "现装", "原件", "开启修订"))
        )
        seen_bind_canons: set[str] = set()
        for branch_id, bref in bindings:
            canon = _canonical_source_ref(bref)
            if not canon or canon in seen_bind_canons:
                continue
            seen_bind_canons.add(canon)
            b_first, b_last = branch_endpoints.get(branch_id) or (main_first_id, main_last_id)
            if b_first and b_last:
                pending_installed_edges.append((b_first, b_last, bref, looks_opened_from_tavern))
        if (prom_ref := promoted_bindings.get(did)) and main_first_id and main_last_id:
            canon = _canonical_source_ref(prom_ref)
            if canon and canon not in seen_bind_canons:
                pending_installed_edges.append((main_first_id, main_last_id, prom_ref, False))

    # 收集锚点按归一化 ref 的映射，防止长短 :file: 产生双胞胎现装节点
    anchors_by_canon: dict[str, list[tuple[str, dict]]] = {}
    for identity, anode in anchors.items():
        if canon := _canonical_source_ref(anode.get("sourceRef") or ""):
            anchors_by_canon.setdefault(canon, []).append((identity, anode))

    current_tavern_by_canon: dict[str, str] = {}
    any_tavern_by_canon: dict[str, str] = {}
    if not scoped or family_canon_refs:
        for character in tavern_rows:
            source = character["sourceRef"]
            canon = _canonical_source_ref(source)
            if scoped and canon not in family_canon_refs:
                continue
            try:
                source_text = _source_content(service, source)
            except (FileNotFoundError, ValueError, OSError):
                source_text = ""
            node = _tavern_node(character, content=source_text)
            matched_anchors = anchors_by_canon.get(canon) or []
            if matched_anchors:
                digest = sha256_text(source_text) if source_text else ""
                exact_anchor = next(
                    ((aid, anode) for aid, anode in matched_anchors if digest and anode.get("versionId") == digest),
                    None,
                )
                if exact_anchor is not None:
                    aid, anode = exact_anchor
                    node.update(
                        id=aid,
                        sourceRef=anode.get("sourceRef") or source,
                        versionId=digest,
                        current=True,
                    )
                    if node.get("lifeTier") is None and anode.get("lifeTier") is not None:
                        node["lifeTier"] = anode.get("lifeTier")
                elif digest:
                    node.update(id=f"tavern-version:{digest}:{source}", versionId=digest)
            if node.get("lifeTier") is None and source_text:
                try:
                    from src.core.scanner import extract_life_tier_and_race
                    inferred_tier = extract_life_tier_and_race(source_text)[0]
                    if inferred_tier is not None:
                        node["lifeTier"] = inferred_tier
                except (FileNotFoundError, ValueError, OSError):
                    pass
            nodes[node["id"]] = node
            current_tavern_by_canon[canon] = node["id"]
            any_tavern_by_canon.setdefault(canon, node["id"])

    for identity, anode in anchors.items():
        if scoped:
            canon_ref = _canonical_source_ref(anode.get("sourceRef") or "")
            anchor_owner = anode.get("dossierId") or ("tavern:" + canon_ref if canon_ref else "")
            if anchor_owner and anchor_owner not in family_owners:
                continue
        nodes.setdefault(identity, _frozen_node(anode))
        if canon_ref := _canonical_source_ref(anode.get("sourceRef") or ""):
            any_tavern_by_canon.setdefault(canon_ref, identity)

    # 若显式绑定的本地隔离世界书条目未被 tavern_characters 列出（例如无工坊签名的导出条目），回退只读 worldbook_entry 补建现装节点
    fallback_refs: list[str] = []
    if target_ref:
        fallback_refs.append(target_ref)
    fallback_refs.extend(empty_main_refs)
    for _, _, raw_ref in pending_origin_edges:
        if raw_ref:
            fallback_refs.append(raw_ref)
    for _, _, raw_ref, _ in pending_branch_origin_edges:
        if raw_ref:
            fallback_refs.append(raw_ref)
    for _, _, bref, _ in pending_installed_edges:
        if bref:
            fallback_refs.append(bref)
    for raw_ref in fallback_refs:
        canon = _canonical_source_ref(raw_ref)
        if not canon or canon in current_tavern_by_canon:
            continue
        fallback = None
        matched_ref = raw_ref
        for cand in _ref_variants(raw_ref):
            fallback = _fallback_tavern_character(service, cand)
            if fallback is not None:
                matched_ref = cand
                break
        if fallback is None:
            continue
        character, content = fallback
        digest = sha256_text(content)
        matched_anchors = anchors_by_canon.get(canon) or []
        node = _tavern_node(character, content=content)
        if matched_anchors:
            exact_anchor = next(
                ((aid, anode) for aid, anode in matched_anchors if digest and anode.get("versionId") == digest),
                None,
            )
            if exact_anchor is not None:
                aid, anode = exact_anchor
                node.update(id=aid, sourceRef=anode.get("sourceRef") or matched_ref, versionId=digest, current=True)
            elif digest:
                node.update(id=f"tavern-version:{digest}:{matched_ref}", versionId=digest)
        nodes[node["id"]] = node
        current_tavern_by_canon[canon] = node["id"]
        any_tavern_by_canon.setdefault(canon, node["id"])

    # 解析并挂载 fork / installed 边，确保长短 :file: 都能精确命中 nodes 中的实际节点 ID
    def _resolve_tavern_endpoint(raw_id: str, raw_source_ref: str | None = None) -> str:
        if raw_id in nodes:
            return raw_id
        ref_hint = raw_source_ref
        if not ref_hint and raw_id.startswith("tavern:"):
            ref_hint = raw_id.removeprefix("tavern:")
        elif not ref_hint and raw_id.startswith("tavern-version:"):
            parts = raw_id.split(":", 2)
            if len(parts) == 3:
                ref_hint = parts[2]
        if ref_hint:
            canon = _canonical_source_ref(ref_hint)
            if raw_id.startswith("tavern-version:"):
                digest = raw_id.split(":", 2)[1]
                for nid, n in nodes.items():
                    if n["kind"] == "tavern" and _canonical_source_ref(n.get("sourceRef") or "") == canon and n.get("versionId") == digest:
                        return nid
            if canon in any_tavern_by_canon:
                return any_tavern_by_canon[canon]
            if canon in current_tavern_by_canon:
                return current_tavern_by_canon[canon]
        return raw_id

    fork_roots_for_target: dict[str, set[str]] = {}
    for raw_from, to_id, raw_ref in pending_origin_edges:
        resolved_from = _resolve_tavern_endpoint(raw_from, raw_ref)
        edges.append({"from": resolved_from, "to": to_id, "kind": "fork"})
        fork_roots_for_target.setdefault(to_id, set()).add(resolved_from)

    for raw_from, to_id, raw_ref, bname in pending_branch_origin_edges:
        resolved_from = _resolve_tavern_endpoint(raw_from, raw_ref)
        branch_edge = {"from": resolved_from, "to": to_id, "kind": "branch"}
        if bname:
            branch_edge["branchName"] = bname
        edges.append(branch_edge)

    for first_id, last_id, bref, open_from_tavern in pending_installed_edges:
        canon = _canonical_source_ref(bref)
        installed_id = current_tavern_by_canon.get(canon) or any_tavern_by_canon.get(canon)
        if not installed_id or installed_id not in nodes:
            continue
        if installed_id in fork_roots_for_target.get(first_id, ()):
            continue
        if open_from_tavern:
            edges.append({"from": installed_id, "to": first_id, "kind": "fork"})
            fork_roots_for_target.setdefault(first_id, set()).add(installed_id)
        else:
            edges.append({"from": last_id, "to": installed_id, "kind": "installed"})

    tracks = {}
    for node in nodes.values():
        if node["kind"] == "dossier":
            tracks.setdefault((node["dossierId"], node["branchId"]), []).append(node)
    for track in tracks.values():
        # Revision numbers survive the store's rolling history window and frozen fork anchors.
        track.sort(key=_local_node_sort_key)
        by_vid = {n["versionId"]: n for n in track if n.get("versionId")}
        for idx, curr in enumerate(track):
            pvid = curr.get("parentVersionId")
            if pvid in {"__origin__", "origin", "root"}:
                continue
            if pvid and pvid in by_vid and pvid != curr.get("versionId"):
                edges.append({"from": by_vid[pvid]["id"], "to": curr["id"], "kind": "version"})
            elif idx > 0:
                edges.append({"from": track[idx - 1]["id"], "to": curr["id"], "kind": "version"})

    # Families use dossier identity so pruned historical anchors stay in the same family.
    for node, owner_id, parent_id in _snapshot_entries(service, list(nodes.values())):
        if scoped and owner_id not in family_owners:
            continue
        node["ownerId"] = owner_id
        nodes[node["id"]] = node
        if parent_id and parent_id != node["id"]:
            edges.append({"from": parent_id, "to": node["id"], "kind": node["kind"]})

    # 过滤无效边并去重
    valid_edges = []
    seen_edge_keys: set[tuple[str, str, str]] = set()
    for edge in edges:
        if edge["from"] not in nodes or edge["to"] not in nodes:
            continue
        ekey = (edge["from"], edge["to"], edge["kind"])
        if ekey in seen_edge_keys:
            continue
        seen_edge_keys.add(ekey)
        valid_edges.append(edge)
    edges = valid_edges

    parents = {}
    for edge in edges:
        if edge["kind"] in ("fork", "installed"):
            child_owner = _owner(nodes[edge["to"]])
            parent_owner = _owner(nodes[edge["from"]])
            if child_owner != parent_owner and child_owner not in parents:
                parents[child_owner] = parent_owner
    families = {}
    for node in nodes.values():
        family = _owner(node)
        seen = set()
        while family in parents and family not in seen:
            seen.add(family)
            family = parents[family]
        node["familyId"] = family
        if family == _owner(node):
            families.setdefault(family, {"id": family, "name": node["name"]})
    # 确保若存在环状归并或无根节点归属，仍能产出家族项
    for node in nodes.values():
        fid = node["familyId"]
        if fid not in families:
            families[fid] = {"id": fid, "name": node["name"]}
    result = {"nodes": list(nodes.values()), "edges": edges, "families": list(families.values())}
    if scoped:
        has_fork = any(edge["kind"] == "fork" for edge in edges)
        has_installed = any(edge["kind"] == "installed" for edge in edges)
        has_branch = any(edge["kind"] == "branch" for edge in edges) or len(
            {(n.get("dossierId"), n.get("branchId")) for n in nodes.values() if n["kind"] == "dossier"}
        ) > 1
        result["hasFamily"] = bool(has_fork or has_installed or has_branch)
    return result


def fork_character(service, body):
    name = exact_text(body.get("name"), "新角色名", 160).strip()
    note = body.get("note", "")
    if not isinstance(note, str) or len(note) > 2000:
        raise ValueError("派生说明请写在 2000 字以内。")
    resolved = resolve_node(service, body.get("source") or body.get("node"))
    node, direction = resolved["node"], resolved["direction"]
    if name == node["name"]:
        raise ValueError("请为独立角色起一个新名字。")
    origin = {"source_kind": node["kind"], "source_branch_id": node["branchId"],
              "source_version_id": node["versionId"], "source_name": node["name"],
              "source_label": node["label"], "forked_at": datetime.now(timezone.utc).isoformat()}
    if node["kind"] in ("build", "milestone"):
        origin["source_node_id"] = node["id"]
    origin["source_dossier_id" if node["dossierId"] else "source_ref"] = node["dossierId"] or node["sourceRef"]
    dossier = draft_dossier(name, tagline=note.strip())
    fields = ("formal_markdown", "structured_draft", "combat_enabled",
              "worldbook_body_literal", *GUARDRAIL_FIELDS)
    for key in fields:
        if key in direction:
            dossier[key] = deepcopy(direction[key])
    if node["kind"] in ("tavern", "build", "milestone"):
        dossier["combat_enabled"] = bool(resolved["plan"])
    draft = dossier["structured_draft"]
    if "name" in draft:
        draft["name"] = name
    profile = draft.get("viewerProfile")
    if isinstance(profile, dict) and "characterName" in profile:
        profile["characterName"] = name
    first = dossier["versions"][0]
    first.update({key: deepcopy(dossier[key]) for key in fields if key in dossier},
                 reason=note.strip() or f"源自{node['name']} · {node['label']}")
    review = check_dossier_revision(dossier, service.dossiers.protocol_baseline)
    if review is not None:
        first["compliance"] = review
    child = _local_node(dossier, dossier, "main", first, "修订 #1", service.dossiers.protocol_baseline, index=1)
    anchors = {child["id"]: {"node": child, "direction": deepcopy(first)}}
    anchors[node["id"]] = {"node": node, "direction": {key: deepcopy(direction[key]) for key in fields
                                                       if key in direction}}
    dossier.update(lineage_origin=origin, lineage_first_id=child["id"], lineage_anchors=anchors)
    save_dossier(dossier, dossiers_dir=service.dossiers.dossiers_dir, new=True, combat_prechecked=True)
    return {"dossierId": dossier["dossier_id"], "node": child, "lineage_origin": origin}


_MIRROR_TAG_ORDER = ("伤害", "控制", "防护", "增益", "减益", "治疗", "功能", "持续", "连击/多段", "召唤")
_MIRROR_ATTR_KEYS = ("力量", "敏捷", "体质", "智力", "精神")
_MIRROR_RES_KEYS = ("HP", "MP", "SP")
_TAG_MATCHERS = (
    ("伤害", ("伤害",)),
    ("控制", ("控制", "强控", "弱控")),
    ("防护", ("防护", "护盾", "格挡", "防御")),
    ("增益", ("增益",)),
    ("减益", ("减益",)),
    ("治疗", ("治疗", "疗愈", "回复", "恢复")),
    ("功能", ("功能",)),
    ("持续", ("持续", "周期", "灼烧", "流血", "中毒")),
    ("连击/多段", ("连击/多段", "连击", "多段")),
    ("召唤", ("召唤",)),
)
_FALLBACK_TAG_PATTERNS = (
    ("伤害", re.compile(r"伤害|威力")),
    ("控制", re.compile(r"控制|禁止|眩晕|禁锢|沉默|击退|定身|拉拽")),
    ("防护", re.compile(r"护盾|减伤|格挡|防护|屏障")),
    ("治疗", re.compile(r"治疗|疗愈|恢复[^。；]{0,10}HP", re.I)),
    ("召唤", re.compile(r"召唤")),
    ("持续", re.compile(r"每回合[^。；]{0,14}(?:受到|恢复|触发)|持续\s*\d+\s*回合")),
    ("连击/多段", re.compile(r"连击|多段|连续攻击|连续射出")),
    ("增益", re.compile(r"增益|提升|提高")),
    ("减益", re.compile(r"减益|易伤|削弱|降低")),
)


def _clean_metric_number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return int(value) if value.is_integer() else round(value, 2)
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text):
            num = float(text)
            return int(num) if num.is_integer() else round(num, 2)
    return None


def _extract_mirror_attributes(plan: dict) -> tuple[dict, bool]:
    raw = plan.get("attributes")
    if not isinstance(raw, dict):
        raw = {}
    attrs = {}
    for short, full in _PANEL_ATTRS.items():
        alias = _ATTR_ALIASES[short]
        val = None
        for key in (full, short, alias):
            if key in raw and raw[key] is not None:
                val = _clean_metric_number(raw[key])
                if val is not None:
                    break
        attrs[full] = val
    return attrs, any(v is not None for v in attrs.values())


def _extract_resource_scalar(raw):
    direct = _clean_metric_number(raw)
    if direct is not None:
        return direct
    if isinstance(raw, dict):
        for key in ("max", "total", "base", "current"):
            if (val := _clean_metric_number(raw.get(key))) is not None:
                return val
        limit = raw.get("上限")
        if isinstance(limit, dict):
            base = _clean_metric_number(limit.get("_基础", limit.get("base")))
            extra = _clean_metric_number(limit.get("额外", limit.get("extra"))) or 0
            if base is not None:
                return base + extra
        elif (val := _clean_metric_number(limit)) is not None:
            return val
    if isinstance(raw, str):
        match = re.fullmatch(r"(?:\d+(?:\.\d+)?\s*/\s*)?(\d+(?:\.\d+)?)", raw.strip())
        if match:
            return _clean_metric_number(match[1])
    return None


def _extract_mirror_resources(plan: dict) -> tuple[dict, bool]:
    raw = plan.get("resources")
    if not isinstance(raw, dict):
        raw = {}
    resources = {}
    for key, cn_label in _PANEL_RESOURCES.items():
        val = _extract_resource_scalar(raw.get(key))
        if val is None:
            val = _extract_resource_scalar(raw.get(cn_label))
        resources[key] = val
    return resources, any(v is not None for v in resources.values())


def _card_effect_text(card: dict) -> str:
    parts: list[str] = []
    if isinstance(card.get("description"), str) and card["description"].strip():
        parts.append(card["description"])
    eff = card.get("effects")
    if isinstance(eff, list):
        for row in eff:
            if isinstance(row, dict):
                parts.append(f"{row.get('name') or ''} {row.get('text') or ''}")
            elif isinstance(row, str):
                parts.append(row)
    elif isinstance(eff, dict):
        for k, v in eff.items():
            parts.append(f"{k} {v}")
    return " ".join(parts)


def _skill_filter_tags(card: dict) -> list[str]:
    raw_tags = card.get("tags") or card.get("tagsList") or []
    if isinstance(raw_tags, str):
        tags = [tok.strip() for tok in re.split(r"[,，、\n]+", raw_tags) if tok.strip()]
    elif isinstance(raw_tags, list):
        tags = [str(tok).strip() for tok in raw_tags if isinstance(tok, str) and tok.strip()]
    else:
        tags = []
    for extra_key in ("function", "核心功能"):
        extra = card.get(extra_key)
        if isinstance(extra, str) and extra.strip():
            tags.append(extra.strip())
        elif isinstance(extra, list):
            tags.extend(str(tok).strip() for tok in extra if isinstance(tok, str) and tok.strip())

    found: set[str] = set()
    for tag in tags:
        for canonical, keywords in _TAG_MATCHERS:
            if any(kw in tag for kw in keywords):
                found.add(canonical)
    text = _card_effect_text(card)
    if _clean_metric_number(card.get("power")) is not None and "伤害" in text:
        found.add("伤害")
    if not found and text:
        for canonical, pattern in _FALLBACK_TAG_PATTERNS:
            if pattern.search(text):
                found.add(canonical)
    return [tag for tag in _MIRROR_TAG_ORDER if tag in found]


def _is_passive_skill(card: dict) -> bool:
    ctype = str(card.get("type") or "").strip()
    if "被动" in ctype and "主动" not in ctype:
        return True
    if "主动" in ctype:
        return False
    tags = card.get("tags") or card.get("tagsList") or []
    if isinstance(tags, list) and any(isinstance(t, str) and "被动" in t for t in tags):
        cost = str(card.get("costText") or card.get("cost") or "").strip()
        if not cost or cost in {"无", "无消耗", "被动"}:
            return True
    return False


def _mirror_ascensions(plan: dict) -> list[dict]:
    items = plan.get("ascensions")
    if isinstance(items, list) and items:
        return [deepcopy(card) for card in items if isinstance(card, dict)]
    collected: list[dict] = []
    for field, default_kind in (
        ("elements", "要素"),
        ("powers", "权能"),
        ("laws", "法则"),
        ("domains", "神国"),
        ("divinities", "神位"),
    ):
        raw = plan.get(field)
        if isinstance(raw, list):
            for row in raw:
                if isinstance(row, dict):
                    collected.append({"kind": default_kind, **deepcopy(row)})
    return collected


def _build_mirror_side(
    service,
    selection: dict,
    *,
    board_index: int,
    compliance_cards: list[dict],
    portraits_ctx: dict,
) -> dict:
    from src.core.scanner import extract_life_tier_and_race
    from src.domain.character.character_panel import _authored_objects, _authored_traits
    from src.domain.entry_reader import reading_view

    node = selection["node"]
    plan = selection.get("plan") or {}
    direction = selection.get("direction") or {}
    content = direction.get("formal_markdown") if isinstance(direction.get("formal_markdown"), str) else ""
    draft = direction.get("structured_draft") if isinstance(direction.get("structured_draft"), dict) else {}

    tavern_map: dict[str, dict] = portraits_ctx["tavern"]
    overrides: dict[str, dict] = portraits_ctx["overrides"]

    source_ref = node.get("sourceRef")
    dossier_id = node.get("dossierId")
    branch_id = node.get("branchId")
    kind = node.get("kind") or "tavern"
    name = node.get("name") or ""
    display_name = _TITLE_NOTE.sub("", name).strip() or name

    bound_refs: list[str] = []
    for raw_ref in (
        source_ref,
        (direction.get("tavern_binding") or {}).get("ref"),
        direction.get("origin_source_ref"),
    ):
        if isinstance(raw_ref, str) and raw_ref.strip() and raw_ref.strip() not in bound_refs:
            bound_refs.append(raw_ref.strip())
    if not bound_refs and dossier_id:
        try:
            full_dossier = load_dossier(dossier_id, dossiers_dir=service.dossiers.dossiers_dir)
            for raw_ref in ((full_dossier.get("tavern_binding") or {}).get("ref"), full_dossier.get("origin_source_ref")):
                if isinstance(raw_ref, str) and raw_ref.strip() and raw_ref.strip() not in bound_refs:
                    bound_refs.append(raw_ref.strip())
        except (FileNotFoundError, ValueError, OSError):
            pass
    expanded_refs: list[str] = []
    for r in bound_refs:
        if r not in expanded_refs:
            expanded_refs.append(r)
        if m := re.fullmatch(r"([a-z_]+):file:[^:]+:(uid:(?:0|[1-9][0-9]*))", r):
            canon = f"{m[1]}:{m[2]}"
            if canon not in expanded_refs:
                expanded_refs.append(canon)

    tavern_row = next((tavern_map[r] for r in expanded_refs if r in tavern_map), {})
    portrait_url = None
    portrait_key = None
    if dossier_id and (own_ov := overrides.get(f"dossier:{dossier_id}")) and own_ov.get("active"):
        portrait_url = own_ov["active"].get("url")
        portrait_key = own_ov["active"].get("portraitKey")
    elif (src_ov := next((overrides[r] for r in expanded_refs if r in overrides and overrides[r].get("active")), None)):
        portrait_url = src_ov["active"].get("url")
        portrait_key = src_ov["active"].get("portraitKey")
    elif tavern_row and (tavern_row.get("portraitUrl") or tavern_row.get("portraitKey")):
        portrait_url = tavern_row.get("portraitUrl")
        portrait_key = tavern_row.get("portraitKey")

    ext_tier, ext_level, _, _, ext_race = extract_life_tier_and_race(content) if content else (None, None, None, None, None)
    profile_obj = _authored_objects(content)[0] if "<%" in content else {}
    traits = {}
    if content:
        try:
            reading = reading_view(display_name or name, content)
            traits, _ = _authored_traits(reading["sections"], display_name or name)
        except Exception:
            traits = {}

    level = (
        _clean_metric_number(plan.get("level"))
        or _panel_level(_panel_text(content))
        or _clean_metric_number(traits.get("等级"))
        or ext_level
    )
    if level is None and tavern_row.get("panelLevel") is not None:
        level = _clean_metric_number(tavern_row.get("panelLevel"))

    profile_meta = profile_obj.get("metadata") if isinstance(profile_obj.get("metadata"), dict) else {}
    draft_vp = draft.get("viewerProfile") if isinstance(draft.get("viewerProfile"), dict) else {}
    draft_meta = draft_vp.get("metadata") if isinstance(draft_vp.get("metadata"), dict) else {}
    race = (
        (draft.get("race") if isinstance(draft.get("race"), str) and draft["race"].strip() else None)
        or (draft_meta.get("race") if isinstance(draft_meta.get("race"), str) and draft_meta["race"].strip() else None)
        or (profile_meta.get("race") if isinstance(profile_meta.get("race"), str) and profile_meta["race"].strip() else None)
        or (traits.get("种族") if isinstance(traits.get("种族"), str) and traits["种族"].strip() else None)
        or (ext_race if isinstance(ext_race, str) and ext_race.strip() else None)
    )
    role = (
        (traits.get("身份") if isinstance(traits.get("身份"), str) and traits["身份"].strip() else None)
        or (traits.get("职业") if isinstance(traits.get("职业"), str) and traits["职业"].strip() else None)
        or (traits.get("称号") if isinstance(traits.get("称号"), str) and traits["称号"].strip() else None)
    )
    if not role and isinstance(plan.get("battleStyle"), str) and plan["battleStyle"].strip():
        first_clause = re.split(r"[。！？\n]", plan["battleStyle"].strip(), maxsplit=1)[0].strip()
        role = first_clause[:48] if first_clause else None

    if kind == "tavern":
        source_label = tavern_row.get("sourceLabel") or "酒馆现装"
        status_label = node.get("label") or ("酒馆现装" if node.get("current", True) else "酒馆原件")
    elif kind == "dossier":
        branch_name = node.get("branchName") or "主线"
        source_label = "本地编辑稿" if branch_name == "主线" else f"本地编辑稿 · {branch_name}"
        status_label = f"编辑中 · {node.get('label') or '修订 #1'}"
    else:
        source_label = node.get("badge") or node.get("branchName") or "构筑快照"
        status_label = node.get("label") or source_label

    if dossier_id:
        detail_query = {"dossier": dossier_id}
        if branch_id and branch_id != "main":
            detail_query["branch"] = branch_id
        detail_href = "/?" + urlencode(detail_query)
    elif source_ref:
        detail_href = "/?" + urlencode({"sourceRef": source_ref, "panelFrom": "entry"})
    else:
        detail_href = None

    identity = {
        "name": name,
        "displayName": display_name,
        "kind": kind,
        "sourceRef": source_ref,
        "dossierId": dossier_id,
        "branchId": branch_id,
        "sourceLabel": source_label,
        "statusLabel": status_label,
        "lifeTier": node.get("lifeTier") or ext_tier,
        "level": level,
        "race": race,
        "role": role,
        "portraitUrl": portrait_url,
        "portraitKey": portrait_key,
        "detailHref": detail_href,
    }

    attributes, has_static_attributes = _extract_mirror_attributes(plan)
    resources, has_static_resources = _extract_mirror_resources(plan)

    side_cards = [card for card in compliance_cards if card.get("planIndex") == board_index]
    green = sum(1 for card in side_cards if (card.get("compliance") or {}).get("level") == "green")
    yellow = sum(1 for card in side_cards if (card.get("compliance") or {}).get("level") == "yellow")
    red = sum(1 for card in side_cards if (card.get("compliance") or {}).get("level") == "red")
    exempted = sum(
        1 for card in side_cards
        if (card.get("compliance") or {}).get("level") == "exempted"
        or (card.get("compliance") or {}).get("exception") is True
        or any(
            isinstance(f, dict) and (f.get("exception") or f.get("level") == "exempted")
            for f in ((card.get("compliance") or {}).get("findings") or [])
        )
    )
    compliance = {
        "green": green,
        "yellow": yellow,
        "red": red,
        "exempted": exempted,
        "total": green + yellow + red + exempted,
        "level": "red" if red else ("yellow" if yellow else ("exempted" if exempted and not green else "green")),
    }

    active_skills: list[dict] = []
    passive_skills: list[dict] = []
    tag_counts = {tag: 0 for tag in _MIRROR_TAG_ORDER}
    for raw_skill in plan.get("skills") or []:
        if not isinstance(raw_skill, dict):
            continue
        ftags = _skill_filter_tags(raw_skill)
        for tag in ftags:
            tag_counts[tag] += 1
        enriched = {**deepcopy(raw_skill), "filterTags": ftags}
        if _is_passive_skill(enriched):
            passive_skills.append(enriched)
        else:
            active_skills.append(enriched)
    available_tags = [tag for tag in _MIRROR_TAG_ORDER if tag_counts[tag] > 0]

    raw_equips = plan.get("equipment") if isinstance(plan.get("equipment"), list) else (
        plan.get("equipments") if isinstance(plan.get("equipments"), list) else []
    )
    equipments = [deepcopy(card) for card in raw_equips if isinstance(card, dict)]
    items = [deepcopy(card) for card in (plan.get("items") or []) if isinstance(card, dict)]
    assets = [deepcopy(card) for card in (plan.get("assets") or []) if isinstance(card, dict)]
    ascensions = _mirror_ascensions(plan)
    raw_statuses = plan.get("statuses") if isinstance(plan.get("statuses"), list) else []
    statuses: list[dict] = []
    for raw_status in raw_statuses:
        if isinstance(raw_status, dict) and str(raw_status.get("name") or "").strip():
            statuses.append(deepcopy(raw_status))
        elif isinstance(raw_status, str) and raw_status.strip():
            statuses.append({"name": raw_status.strip()})
    battle_style = plan.get("battleStyle").strip() if isinstance(plan.get("battleStyle"), str) and plan["battleStyle"].strip() else ""

    return {
        "node": node,
        "condensedTargetKey": selection.get("condensedTargetKey"),
        "identity": identity,
        "attributes": attributes,
        "hasStaticAttributes": has_static_attributes,
        "resources": resources,
        "hasStaticResources": has_static_resources,
        "compliance": compliance,
        "activeSkills": active_skills,
        "passiveSkills": passive_skills,
        "tagCounts": tag_counts,
        "availableTags": available_tags,
        "equipments": equipments,
        "items": items,
        "assets": assets,
        "ascensions": ascensions,
        "statuses": statuses,
        "battleStyle": battle_style,
    }


def _comparison_source(service, reference):
    from src.domain.character.character_panel import has_build_abilities

    selection = resolve_node(service, reference)
    node = selection["node"]
    if not node.get("current"):
        return selection
    if node["kind"] == "tavern":
        ref = node["sourceRef"]
        target = ref
        if not has_build_abilities(selection["board"]["value"]):
            try:
                page = service.showcase({"view": "build", "sourceRef": ref})
                if page.get("sourceLabel") and page["value"].get("plans"):
                    selection.update(board=page, plan=page["value"]["plans"][0])
                    target = ref + "#save=current"
            except (FileNotFoundError, ValueError):
                pass
    else:
        did, branch = node["dossierId"], node["branchId"]
        try:
            page = service.showcase({"view": "build", "dossierId": did, "branchId": branch})
            plans = page["value"].get("plans") or []
            if not plans:
                return selection
            index = next((i for i, plan in enumerate(plans) if "exceptionEditable" in plan), 0)
            target = _condensed_plan_key(f"dossier:{did}:{branch}", plans, index)
        except (FileNotFoundError, ValueError):
            return selection
    selection["condensedTargetKey"] = target
    return selection


def compare_nodes(service, body):
    left, right = (_comparison_source(service, body.get(side)) for side in ("left", "right"))
    plans, cards, exceptions = [], [], []
    for index, selection in enumerate((left, right)):
        node, board = selection["node"], selection["board"]
        title = _node_display_title(node)
        plans.append({**selection["plan"], "name": title, "lifeTier": node["lifeTier"]})
        review = board["compliance"]
        cards.extend({**card, "plan": title, "planIndex": index} for card in review["cards"])
        exceptions.extend({**row, "plan": title, "planIndex": index} for row in review["accepted_exceptions"]
                          if row["rule_id"] == "CORE-COVER")
    baseline = service.dossiers.protocol_baseline()
    summary = _summary(cards, baseline, {})
    summary["accepted_exceptions"].extend(exceptions)
    title = f"{left['node']['name']} 与 {right['node']['name']}"
    board = build_page(title, {"title": title, "lifeTier": left["node"]["lifeTier"], "plans": plans},
                       {**summary, "cards": cards})
    portraits_ctx = {
        "tavern": {row["sourceRef"]: row for row in service.tavern_characters(include_build=False)["characters"]},
        "overrides": all_portrait_overrides(service.dossiers.dossiers_dir),
    }
    mirror = {
        "tagOrder": list(_MIRROR_TAG_ORDER),
        "left": _build_mirror_side(service, left, board_index=0, compliance_cards=cards, portraits_ctx=portraits_ctx),
        "right": _build_mirror_side(service, right, board_index=1, compliance_cards=cards, portraits_ctx=portraits_ctx),
    }
    return {"left": left["node"], "right": right["node"], "board": board, "mirror": mirror}


_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_BRACKET_SECTION_RE = re.compile(r"^【([^】]{1,40})】\s*(.*)$")
_YAML_TOP_KEY_RE = re.compile(r"^([A-Za-z0-9_\u3400-\u9fff·（）()\-]{1,28})\s*[:：]\s*(.*)$")
_WRAPPER_TAG_RE = re.compile(r"^\s*</?(?:char_info|character|character_info|worldbook|lore)>\s*$", re.I)
_BASIC_SCALAR_KEYS = frozenset({
    "姓名", "名称", "生命层级", "等级", "种族", "身份", "职业", "称号",
    "年龄", "性别", "阵营", "势力", "所属势力", "所在地", "外貌简介",
})
_BLOCK_SECTION_KEYS = frozenset({
    "基本信息", "基础信息", "性格", "性格特征", "人物性格", "五维性格模型",
    "喜爱", "喜好与厌恶", "外貌特质", "外貌", "外貌描写", "外观形象", "衣物装饰", "着装",
    "背景故事", "人物背景", "生平传记", "关键经历", "人物关系", "角色关系", "人际关系",
    "语言风格", "对话示例", "目标动机", "亲密与关系态度", "力量与日常生活",
    "战斗风格", "战斗能力", "属性", "资源", "技能", "主动技能", "被动技能",
    "装备", "持有", "道具", "资产", "状态", "登神长阶", "要素", "权能", "法则", "神位", "神国",
})


def _dedupe_sections(raw_sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    counts: dict[str, int] = {}
    out: list[tuple[str, str]] = []
    for heading, body in raw_sections:
        clean_heading = (heading or "正文").strip() or "正文"
        clean_body = body.strip("\r\n")
        if not clean_body and clean_heading == "正文":
            continue
        counts[clean_heading] = counts.get(clean_heading, 0) + 1
        final_heading = clean_heading if counts[clean_heading] == 1 else f"{clean_heading} ({counts[clean_heading]})"
        out.append((final_heading, clean_body))
    return out


def _split_evolution_sections(name: str, text: str) -> list[tuple[str, str]]:
    """将角色正文拆分为命名章节列表，兼容 Markdown、UID=42 <char_info>/YAML 与 EJS 模板。"""
    if not isinstance(text, str) or not text.strip():
        return []
    if "<%" in text:
        from src.domain.entry_reader import readable_preview_markdown, reading_view, strip_ejs_for_preview

        try:
            view = reading_view(name or "角色", text)
            extracted: list[tuple[str, str]] = []
            for sec in view.get("sections") or []:
                heading = strip_ejs_for_preview(str(sec.get("heading") or "")).strip() or "基本信息"
                body = strip_ejs_for_preview(str(sec.get("text") or "")).strip("\r\n")
                if body or heading:
                    extracted.append((heading, body))
            deduped = _dedupe_sections(extracted)
            if deduped:
                return deduped
        except Exception:
            pass
        cleaned = readable_preview_markdown(name or "角色", text).strip("\r\n")
        if not cleaned:
            return []
        if "<%" not in cleaned and "%>" not in cleaned:
            parsed_sections = _split_evolution_sections(name, cleaned)
            if parsed_sections:
                return parsed_sections
        fallback_clean = strip_ejs_for_preview(cleaned).strip("\r\n")
        return [("设定正文", fallback_clean)] if fallback_clean else []

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    sections: list[tuple[str, str]] = []
    cur_heading: str | None = None
    cur_lines: list[str] = []

    def flush():
        nonlocal cur_heading, cur_lines
        if cur_heading is None and not any(line.strip() for line in cur_lines):
            cur_lines = []
            return
        body = "\n".join(cur_lines).strip("\r\n")
        if cur_heading is not None or body:
            sections.append((cur_heading or "基本信息", body))
        cur_heading = None
        cur_lines = []

    def next_nonempty_indented(idx: int) -> bool:
        for j in range(idx + 1, len(lines)):
            nxt = lines[j]
            if not nxt.strip() or _WRAPPER_TAG_RE.fullmatch(nxt):
                continue
            return bool(nxt[:1] in {" ", "\t"} or nxt.lstrip().startswith(("- ", "* ")))
        return False

    for idx, line in enumerate(lines):
        if _WRAPPER_TAG_RE.fullmatch(line):
            continue
        stripped = line.strip()
        if md := _MD_HEADING_RE.fullmatch(stripped):
            flush()
            cur_heading = md[2].strip()
            continue
        if br := _BRACKET_SECTION_RE.fullmatch(stripped):
            flush()
            cur_heading = br[1].strip()
            if br[2].strip():
                cur_lines.append(br[2].strip())
            continue
        if not line.startswith((" ", "\t", "-", "*", ">")) and (ym := _YAML_TOP_KEY_RE.fullmatch(line)):
            key, val = ym[1].strip(), ym[2].strip()
            indented_below = next_nonempty_indented(idx)
            if key in _BASIC_SCALAR_KEYS and val and not indented_below:
                if cur_heading not in (None, "基本信息"):
                    flush()
                cur_heading = "基本信息"
                cur_lines.append(line.rstrip())
                continue
            if key in _BLOCK_SECTION_KEYS or not val or indented_below:
                flush()
                cur_heading = key
                if val:
                    cur_lines.append(val)
                continue
        cur_lines.append(line.rstrip())
    flush()
    return _dedupe_sections(sections)


def _line_hunks(left_text: str, right_text: str) -> list[dict]:
    left_lines = left_text.splitlines() if left_text else []
    right_lines = right_text.splitlines() if right_text else []
    hunks: list[dict] = []
    matcher = difflib.SequenceMatcher(None, left_lines, right_lines)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            if i1 < i2:
                hunks.append({"type": "equal", "lines": left_lines[i1:i2]})
        elif tag == "delete":
            if i1 < i2:
                hunks.append({"type": "delete", "lines": left_lines[i1:i2]})
        elif tag == "insert":
            if j1 < j2:
                hunks.append({"type": "insert", "lines": right_lines[j1:j2]})
        elif tag == "replace":
            if i1 < i2:
                hunks.append({"type": "delete", "lines": left_lines[i1:i2]})
            if j1 < j2:
                hunks.append({"type": "insert", "lines": right_lines[j1:j2]})
    return hunks


def _compute_text_diff(left_name: str, left_raw: str, right_name: str, right_raw: str) -> tuple[list[dict], dict]:
    left_secs = _split_evolution_sections(left_name, left_raw)
    right_secs = _split_evolution_sections(right_name, right_raw)
    left_map = dict(left_secs)
    right_map = dict(right_secs)
    left_order = [h for h, _ in left_secs]
    right_order = [h for h, _ in right_secs]

    ordered_headings: list[str] = []
    seen: set[str] = set()

    def push(heading: str) -> None:
        if heading not in seen:
            seen.add(heading)
            ordered_headings.append(heading)

    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, left_order, right_order).get_opcodes():
        if tag == "equal":
            for h in left_order[i1:i2]:
                push(h)
        else:
            for h in left_order[i1:i2]:
                push(h)
            for h in right_order[j1:j2]:
                push(h)

    rows: list[dict] = []
    counts = {"added": 0, "removed": 0, "changed": 0, "unchanged": 0}
    for heading in ordered_headings:
        in_left = heading in left_map
        in_right = heading in right_map
        l_text = left_map.get(heading, "")
        r_text = right_map.get(heading, "")
        if in_right and not in_left:
            status = "added"
            hunks = [{"type": "insert", "lines": r_text.splitlines()}] if r_text else []
        elif in_left and not in_right:
            status = "removed"
            hunks = [{"type": "delete", "lines": l_text.splitlines()}] if l_text else []
        elif l_text == r_text:
            status = "unchanged"
            hunks = [{"type": "equal", "lines": l_text.splitlines()}] if l_text else []
        else:
            status = "changed"
            hunks = _line_hunks(l_text, r_text)
        counts[status] += 1
        rows.append({
            "heading": heading,
            "status": status,
            "hunks": hunks,
            "leftText": l_text,
            "rightText": r_text,
        })

    # 若 EJS 模板或内嵌配置有改动，但阅读版正文全部未变，补充源码差异章确保改动可见
    if (
        counts["added"] == 0
        and counts["removed"] == 0
        and counts["changed"] == 0
        and left_raw.strip() != right_raw.strip()
    ):
        l_norm = left_raw.replace("\r\n", "\n").strip("\r\n")
        r_norm = right_raw.replace("\r\n", "\n").strip("\r\n")
        rows.append({
            "heading": "模板与内嵌配置（源码差异）",
            "status": "changed",
            "hunks": _line_hunks(l_norm, r_norm),
            "leftText": l_norm,
            "rightText": r_norm,
        })
        counts["changed"] += 1

    summary = {**counts, "total": len(rows)}
    return rows, summary


def _plan_has_build(plan: dict | None) -> bool:
    if not isinstance(plan, dict) or not plan:
        return False
    for key in ("skills", "equipment", "items", "assets", "ascensions", "laws", "statuses"):
        if plan.get(key):
            return True
    attrs, has_attrs = _extract_mirror_attributes(plan)
    resources, has_res = _extract_mirror_resources(plan)
    return bool(has_attrs or has_res or (isinstance(plan.get("battleStyle"), str) and plan["battleStyle"].strip()))


def _evolution_node_meta(selection: dict) -> dict:
    node = selection["node"]
    direction = selection.get("direction") or {}
    kind = node.get("kind") or "tavern"
    if kind == "tavern":
        source_label = "酒馆现装" if node.get("current") else (node.get("branchName") or "酒馆原件")
    elif kind == "dossier":
        branch_name = node.get("branchName") or "主线"
        source_label = "本地编辑稿" if branch_name == "主线" else f"本地编辑稿 · {branch_name}"
    else:
        source_label = node.get("badge") or node.get("branchName") or "构筑快照"
    title = _node_display_title(node)
    created_at = node.get("createdAt") or direction.get("created_at") or None
    reason = node.get("reason") or direction.get("reason") or ""
    return {
        **node,
        "title": title,
        "sourceLabel": source_label,
        "createdAt": created_at,
        "reason": reason,
    }


def _structured_build_diff(left_plan: dict, right_plan: dict, raw_diff: dict) -> dict:
    left_attrs, _ = _extract_mirror_attributes(left_plan)
    right_attrs, _ = _extract_mirror_attributes(right_plan)
    attr_rows = []
    for key in _MIRROR_ATTR_KEYS:
        lv, rv = left_attrs.get(key), right_attrs.get(key)
        if lv is None and rv is None:
            continue
        delta = round(rv - lv, 4) if (lv is not None and rv is not None) else None
        if isinstance(delta, float) and delta.is_integer():
            delta = int(delta)
        attr_rows.append({"name": key, "before": lv, "after": rv, "delta": delta, "changed": lv != rv})

    left_res, _ = _extract_mirror_resources(left_plan)
    right_res, _ = _extract_mirror_resources(right_plan)
    res_rows = []
    for key in _MIRROR_RES_KEYS:
        lv, rv = left_res.get(key), right_res.get(key)
        if lv is None and rv is None:
            continue
        delta = round(rv - lv, 4) if (lv is not None and rv is not None) else None
        if isinstance(delta, float) and delta.is_integer():
            delta = int(delta)
        res_rows.append({"name": key, "before": lv, "after": rv, "delta": delta, "changed": lv != rv})

    def _bucket(section_names: set[str]) -> dict:
        bucket = {"added": [], "removed": [], "changed": []}
        for row in raw_diff.get("rows") or []:
            if row.get("section") in section_names and row.get("status") in bucket:
                bucket[row["status"]].append({
                    "name": row["name"],
                    "section": row["section"],
                    "changes": row.get("changes") or [],
                    "old": row.get("old"),
                    "new": row.get("new"),
                })
        return bucket

    return {
        **raw_diff,
        "attributes": attr_rows,
        "resources": res_rows,
        "skills": _bucket({"active", "passive"}),
        "equipment": _bucket({"equipment"}),
        "ascensions": _bucket({"ascension"}),
    }


def compare_evolution_nodes(service, body: dict) -> dict:
    """就地对比同一角色演化树上的任意两个节点：输出章节红绿 textDiff 与 2 方案同角构筑 buildDiff。"""
    if not isinstance(body, dict):
        raise ValueError("请提供有效的演化对比参数。")
    left_ref = body.get("leftNodeId") if body.get("leftNodeId") is not None else body.get("left")
    right_ref = body.get("rightNodeId") if body.get("rightNodeId") is not None else body.get("right")
    if not left_ref or not right_ref:
        raise ValueError("请选择要对比的两个版本节点（leftNodeId 与 rightNodeId）。")

    left_sel = _comparison_source(service, left_ref)
    right_sel = _comparison_source(service, right_ref)
    left_meta = _evolution_node_meta(left_sel)
    right_meta = _evolution_node_meta(right_sel)

    left_raw = (left_sel.get("direction") or {}).get("formal_markdown")
    right_raw = (right_sel.get("direction") or {}).get("formal_markdown")
    left_text = left_raw if isinstance(left_raw, str) else ""
    right_text = right_raw if isinstance(right_raw, str) else ""
    text_diff, text_summary = _compute_text_diff(
        left_meta.get("name") or "", left_text,
        right_meta.get("name") or "", right_text,
    )

    left_plan = left_sel.get("plan") or {}
    right_plan = right_sel.get("plan") or {}
    has_build = _plan_has_build(left_plan) or _plan_has_build(right_plan)
    if has_build:
        plans, cards, exceptions = [], [], []
        for index, (selection, meta) in enumerate(((left_sel, left_meta), (right_sel, right_meta))):
            plan_title = meta["title"] or f"版本 {index + 1}"
            plans.append({**(selection.get("plan") or {}), "name": plan_title, "lifeTier": meta.get("lifeTier")})
            review = (selection.get("board") or {}).get("compliance") or {}
            cards.extend({**card, "plan": plan_title, "planIndex": index} for card in review.get("cards") or [])
            exceptions.extend(
                {**row, "plan": plan_title, "planIndex": index}
                for row in review.get("accepted_exceptions") or []
                if row.get("rule_id") == "CORE-COVER"
            )
        baseline = service.dossiers.protocol_baseline()
        comp_summary = _summary(cards, baseline, {})
        comp_summary["accepted_exceptions"].extend(exceptions)
        board_title = f"{left_meta['title']} → {right_meta['title']}"
        life_tier = right_meta.get("lifeTier") or left_meta.get("lifeTier")
        page = build_page(
            board_title,
            {"title": board_title, "lifeTier": life_tier, "plans": plans},
            {**comp_summary, "cards": cards},
        )
        enriched_diff = _structured_build_diff(plans[0], plans[1], page.get("diff") or {})
        build_diff_payload = {
            "hasBuild": True,
            "board": page["value"],
            "compliance": page["compliance"],
            "diff": enriched_diff,
            "diffs": page.get("diffs") or [],
        }
    else:
        build_diff_payload = {
            "hasBuild": False,
            "board": None,
            "compliance": None,
            "diff": None,
            "diffs": [],
        }

    return {
        "dossierId": body.get("dossierId") or right_meta.get("dossierId") or left_meta.get("dossierId"),
        "left": left_meta,
        "right": right_meta,
        "textDiff": text_diff,
        "textDiffSummary": text_summary,
        "summary": text_summary,
        "buildDiff": build_diff_payload,
    }
