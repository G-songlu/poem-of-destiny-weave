"""Store assistant summaries for a specific build source using per-entry content hashes."""

from __future__ import annotations

import json
import re
from threading import Lock
from urllib.parse import parse_qsl

from src.domain.dossier.dossier_store import DossierConflict, _atomic_write
from src.domain.knowledge_base import worldbook_entry
from src.core.safety import assert_writable_path, filesystem_path, sha256_bytes, sha256_text


_WORLD_BOOK = re.compile(r"[a-z_]+(?::file:[^:]+)?:uid:(?:0|[1-9][0-9]*)")
_HASH = re.compile(r"[0-9a-f]{64}", re.IGNORECASE)
_VERSION = 2
_WRITE_LOCK = Lock()
_CARD_FIELDS = ("skills", "equipment", "items", "assets", "laws", "ascensions", "ascension")
_NOISE_CARD_KEYS = frozenset({
    "compliance", "exceptionEditable", "filterTags", "sourceRef", "origin",
    "planIndex", "plan", "condensed", "viewURL",
})


def _line(value, limit, label):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(ord(char) < 32 for char in value) or len(value.splitlines()) != 1):
        raise ValueError(f"请填写有效的{label}。")
    return value.strip()


def _read_original(service, target):
    override = service.source_dlc_path
    paths = {"primary_dlc": override} if override and target.startswith("primary_dlc:uid:") else None
    _, filename, _, entry = worldbook_entry(target, paths)
    title = str(entry.get("comment") or entry.get("name") or filename)
    return sha256_text(str(entry.get("content") or "")), title


def _load_record(path):
    try:
        raw = filesystem_path(path).read_bytes()
    except FileNotFoundError:
        return None, None
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        record = {}
    return (record if isinstance(record, dict) else {}), sha256_bytes(raw)


def _is_unambiguous_installed_file_ref(service, ref_id: str) -> bool:
    if not isinstance(ref_id, str) or ":file:" not in ref_id:
        return False
    try:
        from src.domain.knowledge_base import _normalized_character_name

        characters = (service.tavern_characters(include_build=False) or {}).get("characters") or []
    except Exception:
        return False
    matched = next((row for row in characters if isinstance(row, dict) and row.get("sourceRef") == ref_id), None)
    if matched is None:
        return False
    norm_name = _normalized_character_name(str(matched.get("name") or ""))
    if not norm_name:
        return False
    same_name_refs = {
        row.get("sourceRef")
        for row in characters
        if isinstance(row, dict) and _normalized_character_name(str(row.get("name") or "")) == norm_name
    }
    return len(same_name_refs) == 1


def _load_target_plans(service, target) -> list[dict] | None:
    """读取目标构筑对应的 plans 切片；若目标不可解析或不存在则返回 None。"""
    key, _, scope = target.partition("#")
    selection = dict(parse_qsl(scope))
    try:
        if _WORLD_BOOK.fullmatch(key) and "save" in selection:
            from src.domain.character.character_panel import read_character_panel

            arguments = {"refId": key, "saveRef": selection["save"]}
            if selection.get("swipe", "").isdigit():
                arguments["swipe"] = selection["swipe"]
            override = service.source_dlc_path
            paths = {"primary_dlc": override} if override and key.startswith("primary_dlc:uid:") else None
            installed_build = _is_unambiguous_installed_file_ref(service, key)
            panel = read_character_panel(arguments, source_paths=paths, baseline_loader=service.dossiers.protocol_baseline,
                                         installed_build=installed_build)
            board = (panel.get("saved") or {}).get("build") or {}
        elif _WORLD_BOOK.fullmatch(key):
            board = service.showcase({"view": "build", "sourceRef": key})["value"]
        elif match := re.fullmatch(r"dossier:([a-zA-Z0-9_-]+):([a-zA-Z0-9_-]+)", key):
            dossier, branch = match.groups()
            board = service.showcase({"view": "build", "dossierId": dossier, "branchId": branch})["value"]
        elif key.startswith("sheet:"):
            sheet = key.removeprefix("sheet:")
            board = service.showcase({"view": "build", **({"sheet": sheet} if sheet != "sample" else {})})["value"]
        elif key.startswith("tavern-save-"):
            board = service.protagonist_tavern_save_detail(key)["board"]
        elif key.startswith("protagonist:"):
            from src.domain.protagonist.growth_legacy import _growth_saves, _growth_view
            from src.domain.protagonist.store import load_protagonist

            record = load_protagonist(key.removeprefix("protagonist:"), protagonists_dir=service.protagonists_dir)
            board = _growth_view(service, record, _growth_saves(service), selection.get("binding", ""))["board"]
        else:
            return None
    except (FileNotFoundError, ValueError):
        return None

    plans = board.get("plans") or []
    if selection.get("index", "").isdigit():
        index = int(selection["index"])
        plans = plans[index:index + 1]
    elif "plan" in selection:
        plans = [plan for plan in plans if selection["plan"] in (plan.get("versionId"), plan.get("id"), plan.get("name"))]
    else:
        plans = plans[:1]
    return [plan for plan in plans if isinstance(plan, dict)]


def _canonical_card_value(value):
    if isinstance(value, dict):
        cleaned = {}
        for k, item in value.items():
            if k in _NOISE_CARD_KEYS or item is None:
                continue
            cleaned[k] = _canonical_card_value(item)
        return cleaned
    if isinstance(value, list):
        return [_canonical_card_value(item) for item in value]
    if isinstance(value, str):
        return value.strip()
    return value


def _source_entries(service, target) -> dict[str, str] | None:
    """提取当前构筑每张卡片的规范化结算快照，返回逐条内容哈希表 {cardName: sha256}。"""
    plans = _load_target_plans(service, target)
    if plans is None:
        return None
    grouped: dict[str, list[dict]] = {}
    for plan in plans:
        for field in _CARD_FIELDS:
            raw = plan.get(field)
            if isinstance(raw, dict):
                cards = [raw]
            elif isinstance(raw, list):
                cards = [item for item in raw if isinstance(item, dict)]
            else:
                continue
            for card in cards:
                raw_name = card.get("name") or card.get("名称")
                if not isinstance(raw_name, str) or not raw_name.strip():
                    continue
                name = raw_name.strip()
                normalized = _canonical_card_value(card)
                grouped.setdefault(name, []).append(normalized)
    entry_hashes: dict[str, str] = {}
    for name, cards in grouped.items():
        payload = cards[0] if len(cards) == 1 else cards
        serial = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        entry_hashes[name] = sha256_text(serial)
    return entry_hashes


def _source_revision(service, target):
    """Independently check the backing projection for saved and archived builds."""
    plans = _load_target_plans(service, target)
    if not plans:
        return None

    def snapshot(value):
        if isinstance(value, dict):
            return {key: snapshot(item) for key, item in value.items() if key != "compliance"}
        if isinstance(value, list):
            return [snapshot(item) for item in value]
        return value

    projection = [{key: snapshot(plan[key]) for key in _CARD_FIELDS if key in plan} for plan in plans]
    serial = json.dumps(projection, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text(serial)


def _read_route(target: str) -> str:
    """生成纯 MCP 工具读取指引（严禁出现任何本地 HTTP/18473 URL）。"""
    key, _, scope = target.partition("#")
    selection = dict(parse_qsl(scope))
    if _WORLD_BOOK.fullmatch(key):
        original = (
            f"先调用 md_inspect_entry(refId={json.dumps(key, ensure_ascii=False)}, offset=0) "
            "读取角色完整原文（若 truncated 为 true，按 nextOffset 逐段续读至为空）。"
        )
        if "save" in selection:
            return (
                original
                + f"本次目标包含存档构筑（save={selection['save']}），请一并核对对应存档中的技能、装备与登神长阶完整结算。"
            )
        if "plan" in selection:
            return original + f"核对目标版本（{selection['plan']}）中的全部技能、被动、装备与登神长阶。"
        return original
    if key.startswith("dossier:"):
        parts = key.split(":")
        if len(parts) >= 3:
            dossier, branch = parts[1:3]
            return (
                f"先调用 md_dossier_context(dossierId={json.dumps(dossier, ensure_ascii=False)}, "
                f"branchId={json.dumps(branch, ensure_ascii=False)}) 读取角色档案全文与当前构筑（技能、被动、装备、道具与登神长阶）。"
            )
    if key.startswith("protagonist:"):
        pid = key.removeprefix("protagonist:")
        if selection.get("binding", "").startswith("tavern-save-"):
            binding = selection["binding"]
            return (
                f"先调用 md_protagonist(action=\"open\", protagonistId={json.dumps(pid, ensure_ascii=False)}) 读取主控设定，"
                f"再调用 md_protagonist(action=\"growth_view\", protagonistId={json.dumps(pid, ensure_ascii=False)}, "
                f"saveId={json.dumps(binding, ensure_ascii=False)}) 核对所选关联存档的完整构筑结算。"
            )
        return (
            f"先调用 md_protagonist(action=\"open\", protagonistId={json.dumps(pid, ensure_ascii=False)}) "
            "读取所选主控的完整构筑与原始设定。"
        )
    if key.startswith("tavern-save-"):
        return (
            f"先调用 md_protagonist(action=\"open_tavern_save\", saveId={json.dumps(key, ensure_ascii=False)}) "
            "读取所选酒馆存档的完整构筑与原始结算。"
        )
    if key.startswith(("pro_", "pc_")):
        return (
            f"先调用 md_protagonist(action=\"open\", protagonistId={json.dumps(key, ensure_ascii=False)}) "
            "读取所选主控的完整构筑与原始设定。"
        )
    if key.startswith("sheet:"):
        return "先在当前会话上下文核对所选构筑快照中的全部技能、被动、装备与登神长阶完整结算。"
    return "先通过对应 MCP 工具读取这份构筑的完整原文，并逐项核对技能、被动、装备和登神长阶的全部结算细节。"


def _instruction(target, title, revision, stale_entries: list[str], status: str):
    status_args = {"action": "status", "targetKey": target, "title": title}
    sample_key = stale_entries[0] if stale_entries else "复杂长卡原名"
    apply_args = {
        "action": "apply",
        "targetKey": target,
        "title": title,
        "merge": True,
        "entries": {
            sample_key: "**触发时机 / 消耗** → 核心效果与数值峰值\n- 限制、反制与例外（冷却 / 驱散门槛 / 暂时失效）"
        },
    }
    if revision is not None:
        apply_args["arrangementRevision"] = revision

    stale_notice = ""
    if stale_entries:
        stale_notice = (
            f"【增量更新范围】以下条目原文已变更，仅需重新提炼并提交这些条目"
            f"（其余未改动条目仍保持生效，merge=true 时会自动保留）：{'、'.join(stale_entries)}\n\n"
        )
    elif status == "stale":
        stale_notice = "【需要重整】当前缓存来自旧版或已过期，请按最新原文重新提炼复杂长卡。\n\n"

    return (
        "请为这份构筑整理本机精简阅览版（逐条哈希增量模式，绝不改动原件）。\n"
        f"目标：{json.dumps(title, ensure_ascii=False)}\n"
        f"目标标识：{target}\n\n"
        f"{stale_notice}"
        f"{_read_route(target)}\n"
        "对照官方世界书与本机已装 canDLC 的当前有效条目，遵循以下精简原则：\n"
        "去修辞、留全量结算骨架、结构化重排（触发时机/消耗 → 核心效果与数值峰值 → 限制、反制与例外如冷却/驱散门槛/暂时失效）；"
        "严禁删减任何数值、峰值、条件或例外；本身已简短清晰的条目跳过保持原文。\n"
        "用原卡中的精确名称作为 entries 键。\n"
        f"提交前可调用 md_condensed_arrangement({json.dumps(status_args, ensure_ascii=False)}) 核对 entryHashes 与 staleEntries。\n"
        f"调用 md_condensed_arrangement 保存（默认 merge=true 增量合并，仅提交新增或变动条目；需全量覆盖时传 merge=false），参数示例：\n"
        f"{json.dumps(apply_args, ensure_ascii=False)}\n"
        "每项可直接填 Markdown 字符串，也可填含 markdown 字段的对象。\n"
        "确认工具返回 status 为 active 后交付构筑直达链接。"
    )


def _validate_entries(entries):
    if not isinstance(entries, dict) or not entries:
        raise ValueError("请提交至少一项以原卡名称索引的精简内容。")
    validated = {}
    for name, item in entries.items():
        name = _line(name, 300, "原卡名称")
        if name in validated:
            raise ValueError("每个原卡名称只可填写一次。")
        if isinstance(item, str):
            item = {"markdown": item}
        if isinstance(item, dict) and item.keys() == {"markdown"}:
            markdown = item["markdown"]
            if not isinstance(markdown, str) or not markdown.strip():
                raise ValueError(f"请填写「{name}」的 Markdown 短笔记。")
            validated[name] = {"markdown": markdown.strip()}
            continue
        if not isinstance(item, dict) or item.keys() - {"summary", "highlights", "note"}:
            raise ValueError(f"请为「{name}」填写 Markdown 短笔记或旧版摘要。")
        summary = item.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            raise ValueError(f"请填写「{name}」的精简摘要。")
        result = {"summary": summary.strip()}
        if "highlights" in item:
            highlights = item["highlights"]
            if not isinstance(highlights, list) or any(not isinstance(text, str) or not text.strip() for text in highlights):
                raise ValueError(f"请逐条填写「{name}」的要点。")
            result["highlights"] = [text.strip() for text in highlights]
        if "note" in item:
            note = item["note"]
            if not isinstance(note, str) or not note.strip():
                raise ValueError(f"请填写「{name}」的文字提醒。")
            result["note"] = note.strip()
        validated[name] = result
    return validated


def _validate_entry_hashes(raw) -> dict[str, str] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("entryHashes 须为原卡名称到 SHA-256 哈希值的映射对象。")
    validated: dict[str, str] = {}
    for name, digest in raw.items():
        clean_name = _line(name, 300, "原卡名称")
        if not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise ValueError(f"「{clean_name}」的内容哈希须为 64 位 SHA-256。")
        validated[clean_name] = digest.lower()
    return validated


def _extract_saved_entry_names(record: dict) -> list[str]:
    raw_entries = record.get("entries")
    if not isinstance(raw_entries, dict):
        return []
    names: list[str] = []
    for k in raw_entries:
        if isinstance(k, str) and k.strip():
            names.append(k.strip())
    return names


def _evaluate_record(target, digest, record, effective_hashes: dict[str, str]):
    """按 v2 逐条内容哈希核算条目状态；旧版 v1 或损坏记录平滑降级为 stale。"""
    if record is None:
        return "none", {}, {}, {}, []

    saved_hashes_raw = record.get("entryHashes")
    saved_hashes = (
        {str(k).strip(): str(v).lower() for k, v in saved_hashes_raw.items()
         if isinstance(k, str) and k.strip() and isinstance(v, str)}
        if isinstance(saved_hashes_raw, dict) else {}
    )

    if record.get("targetKey") != target or record.get("version") != _VERSION:
        old_names = _extract_saved_entry_names(record)
        statuses = {name: "stale" for name in old_names}
        return "stale", {}, statuses, saved_hashes, old_names

    try:
        saved_entries = _validate_entries(record.get("entries"))
    except ValueError:
        old_names = _extract_saved_entry_names(record)
        statuses = {name: "stale" for name in old_names}
        return "stale", {}, statuses, saved_hashes, old_names

    active_entries: dict[str, dict] = {}
    entry_statuses: dict[str, str] = {}
    stale_entries: list[str] = []

    if effective_hashes:
        for name, item in saved_entries.items():
            if name in effective_hashes and saved_hashes.get(name) == effective_hashes[name]:
                entry_statuses[name] = "active"
                active_entries[name] = item
            else:
                entry_statuses[name] = "stale"
                stale_entries.append(name)
    else:
        # 兜底：无结构化卡片可提取（如纯文本测试条目或未传 entryHashes 的离线目标），按整体 contentSHA256 核对
        whole_match = bool(digest and record.get("contentSHA256") == digest)
        for name, item in saved_entries.items():
            if whole_match:
                entry_statuses[name] = "active"
                active_entries[name] = item
            else:
                entry_statuses[name] = "stale"
                stale_entries.append(name)

    active_count = len(active_entries)
    stale_count = len(stale_entries)
    if active_count > 0 and stale_count == 0:
        status = "active"
    elif active_count > 0 and stale_count > 0:
        status = "partial"
    elif stale_count > 0:
        status = "stale"
    else:
        status = "none"
    return status, active_entries, entry_statuses, saved_hashes, stale_entries


def _result(target, digest, title, record, revision, source_revision, effective_hashes: dict[str, str]):
    status, active_entries, entry_statuses, saved_hashes, stale_entries = _evaluate_record(
        target, digest, record, effective_hashes
    )
    active_count = len(active_entries)
    stale_count = len(stale_entries)
    stale_hint = (
        f" 其中以下条目原文已变动，仅需增量更新：{'、'.join(stale_entries)}。"
        if stale_entries else ""
    )
    return {
        "version": _VERSION,
        "status": status,
        "targetKey": target,
        "title": title,
        "contentSHA256": digest,
        "sourceRevision": source_revision,
        "arrangementRevision": revision,
        "entryHashes": effective_hashes,
        "savedEntryHashes": saved_hashes,
        "entryStatuses": entry_statuses,
        "entries": active_entries,
        "staleEntries": stale_entries,
        "activeCount": active_count,
        "staleCount": stale_count,
        "playerInstruction": (
            f"请为《{title}》整理本机精简版（构筑标识：{target}）。{stale_hint}"
            "请通过 MCP 工具读取目标完整原文与构筑，按「去修辞、留全量结算骨架、结构化重排」原则提炼复杂长卡，"
            "严禁删减任何数值、峰值、条件、冷却、驱散门槛或例外；本身简短清晰的条目保持原文跳过。"
            "完成后使用 md_condensed_arrangement 增量保存，并给我可切换精简与原文的直达链接。"
        ),
        "instruction": _instruction(target, title, revision, stale_entries, status),
    }


def _current_identity(service, target):
    if _WORLD_BOOK.fullmatch(target):
        return _read_original(service, target)
    return _source_revision(service, target), target


def _effective_hashes(current_hashes: dict[str, str] | None, client_hashes: dict[str, str] | None) -> dict[str, str]:
    if current_hashes:
        return dict(current_hashes)
    if client_hashes:
        return dict(client_hashes)
    return {}


def _hashes_digest(entry_hashes: dict[str, str]) -> str | None:
    if not entry_hashes:
        return None
    return sha256_text(json.dumps(entry_hashes, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def condensed_arrangement_action(service, args):
    """Get, apply (incremental merge by default), or reset an arrangement using per-entry hashes."""
    target = _line(args.get("targetKey"), 400, "构筑标识")
    action = args.get("action", "status")
    if action not in ("status", "apply", "reset"):
        raise ValueError("请选择查看、保存或恢复默认精简。")
    supplied = args.get("contentHash", args.get("contentSHA256"))
    if supplied is not None and (not isinstance(supplied, str) or not _HASH.fullmatch(supplied)):
        raise ValueError("请使用当前构筑的 SHA-256 校验值。")
    supplied = supplied.lower() if supplied is not None else None
    client_hashes = _validate_entry_hashes(args.get("entryHashes"))
    merge = args.get("merge", True)
    if not isinstance(merge, bool):
        raise ValueError("merge 参数须为布尔值。")

    path = assert_writable_path(service.dossiers.dossiers_dir.parent / "condensed-arrangements" /
                                f"{sha256_text(target)}.json")
    title = _line(args["title"], 300, "构筑名称") if "title" in args and args["title"] is not None else None

    if action == "status":
        source_revision, original_title = _current_identity(service, target)
        current_hashes = _source_entries(service, target)
        effective_hashes = _effective_hashes(current_hashes, client_hashes)
        digest = source_revision or supplied or _hashes_digest(effective_hashes)
        if not digest and not effective_hashes:
            raise ValueError("请提供当前构筑的 SHA-256 校验值或 entryHashes。")
        record, revision = _load_record(path)
        return _result(
            target,
            digest,
            title or (record or {}).get("title") or original_title,
            record,
            revision,
            source_revision,
            effective_hashes,
        )

    entries = _validate_entries(args.get("entries")) if action == "apply" else {}
    with _WRITE_LOCK:
        record, revision = _load_record(path)
        if "arrangementRevision" in args and args["arrangementRevision"] != revision:
            raise DossierConflict("精简版已更新，请查看最新整理版后再操作。")
        source_revision, original_title = _current_identity(service, target)
        current_hashes = _source_entries(service, target)
        effective_hashes = _effective_hashes(current_hashes, client_hashes)
        digest = source_revision or supplied or _hashes_digest(effective_hashes)
        if action == "apply" and not digest and not effective_hashes:
            raise ValueError("请提供当前构筑的 SHA-256 校验值或 entryHashes。")
        if supplied and digest and supplied != digest:
            raise DossierConflict("设定已更新，请重新打开当前构筑后再整理精简版。")
        if action == "apply" and "sourceRevision" in args and args["sourceRevision"] != source_revision:
            raise DossierConflict("设定已更新，请重新打开当前构筑后再整理精简版。")
        if action == "apply" and current_hashes and client_hashes:
            for name in entries:
                if name in current_hashes and name in client_hashes and client_hashes[name] != current_hashes[name]:
                    raise DossierConflict(f"条目「{name}」设定已更新，请重新核对最新原文后再保存。")

        title = title or (record or {}).get("title") or original_title
        if action == "apply":
            merged_entries: dict[str, dict] = {}
            merged_hashes: dict[str, str] = {}
            if (
                merge
                and record is not None
                and record.get("version") == _VERSION
                and record.get("targetKey") == target
            ):
                try:
                    prev_entries = _validate_entries(record.get("entries"))
                except ValueError:
                    prev_entries = {}
                prev_hashes_raw = record.get("entryHashes")
                prev_hashes = (
                    {str(k).strip(): str(v).lower() for k, v in prev_hashes_raw.items()
                     if isinstance(k, str) and k.strip() and isinstance(v, str)}
                    if isinstance(prev_hashes_raw, dict) else {}
                )
                for prev_name, prev_item in prev_entries.items():
                    if effective_hashes and prev_name not in effective_hashes and prev_name not in entries:
                        continue
                    merged_entries[prev_name] = prev_item
                    if prev_name in prev_hashes:
                        merged_hashes[prev_name] = prev_hashes[prev_name]

            for name, item in entries.items():
                merged_entries[name] = item
                if name in effective_hashes:
                    merged_hashes[name] = effective_hashes[name]

            record = {
                "version": _VERSION,
                "targetKey": target,
                "title": title,
                "contentSHA256": digest,
                "sourceRevision": source_revision,
                "entryHashes": merged_hashes,
                "entries": merged_entries,
            }
            raw = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8")
            _atomic_write(path, raw)
            revision = sha256_bytes(raw)
        else:
            filesystem_path(path).unlink(missing_ok=True)
            digest = digest or (record or {}).get("contentSHA256")
            record, revision = None, None
    return _result(target, digest, title, record, revision, source_revision, effective_hashes)
