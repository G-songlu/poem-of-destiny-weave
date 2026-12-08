"""首页只读轻量聚合与精选立绘展示池（零写入，全容错兼容纯官书最小安装）。"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlencode

from src.domain.dossier.dossier_store import load_dossier

SHOWCASE_LIMIT = 7

_TIER_LABELS = {
    1: "第一层级",
    2: "第二层级",
    3: "第三层级",
    4: "第四层级",
    5: "第五层级",
    6: "第六层级",
    7: "第七层级",
}


def _clamp_tier(raw: Any) -> int | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int) and 1 <= raw <= 7:
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        num = int(raw.strip())
        if 1 <= num <= 7:
            return num
    return None


def _format_rev(raw_ver: str | int | None, version_count: int = 0) -> tuple[int, str]:
    text = str(raw_ver or "").strip()
    m_minor = re.match(r"^v\d+\.(\d+)$", text, re.I)
    if m_minor:
        n = int(m_minor.group(1)) + 1
        return n, f"修订 #{n}"
    m_major = re.match(r"^v(\d+)$", text, re.I)
    if m_major:
        n = max(1, int(m_major.group(1)))
        return n, f"修订 #{n}"
    n = max(1, int(version_count or 1))
    return n, f"修订 #{n}"


def _norm_key(name: str) -> str:
    return re.sub(r"\s+", "", str(name or "").strip()).lower()


def _resolve_card_url(portrait_key: str, portrait_url: str) -> str:
    key = str(portrait_key or "").strip()
    if key:
        return f"/api/studio/portrait?key={key}&variant=card"
    return str(portrait_url or "").strip()


def _build_dossier_card(
    service: Any,
    row: dict[str, Any],
    *,
    is_featured: bool = False,
) -> dict[str, Any]:
    did = str(row.get("dossier_id") or "").strip()
    full = None
    try:
        full = load_dossier(did, dossiers_dir=service.dossiers.dossiers_dir) if did else None
    except Exception:
        full = None

    tier_num = _clamp_tier(row.get("lifeTier"))
    if tier_num is None and isinstance(full, dict):
        tier_num = _clamp_tier((full.get("structured_draft") or {}).get("lifeTier") or full.get("lifeTier"))

    versions = (full.get("versions") or []) if isinstance(full, dict) else []
    tavern_status = row.get("tavernStatus") if isinstance(row.get("tavernStatus"), dict) else {}
    rev_num, rev_label = _format_rev(tavern_status.get("version"), len(versions))

    summary = ""
    if isinstance(full, dict):
        lcs = full.get("last_change_summary") or full.get("lastChangeSummary")
        if isinstance(lcs, dict) and lcs.get("summary"):
            summary = str(lcs["summary"]).strip()
        elif versions:
            summary = str(versions[-1].get("reason") or "").strip()
    if not summary:
        summary = str(row.get("summary") or "正在打磨中的角色档案").strip()

    pkey = str(row.get("portraitKey") or "").strip()
    purl = str(row.get("portraitUrl") or "").strip()
    card_url = _resolve_card_url(pkey, purl)
    src_ref = str(tavern_status.get("sourceRef") or "").strip()
    branch_id = str(row.get("branchId") or "main").strip() or "main"

    return {
        "kind": "dossier",
        "id": did,
        "sourceRef": src_ref,
        "branchId": branch_id,
        "name": str(row.get("name") or "未命名角色").strip(),
        "tier": tier_num,
        "tierLabel": _TIER_LABELS.get(tier_num, "") if tier_num else "",
        "revision": rev_num,
        "revisionLabel": rev_label,
        "badge": f"编辑中 · {rev_label}",
        "subtitle": "本地修订中" if src_ref else "本地原创草稿",
        "summary": summary[:72],
        "portraitKey": pkey,
        "portraitUrl": purl or card_url,
        "cardUrl": card_url,
        "openUrl": f"/?dossier={did}" if did else "/?view=characters",
        "isFeatured": is_featured,
    }


_CN_TIER_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}
_TIER_TEXT_RE = re.compile(r"生命层级[^0-9一二三四五六七\n]{0,8}第?([1-7一二三四五六七])")


def _extract_tier_from_source(service: Any, source_ref: str) -> int | None:
    ref = str(source_ref or "").strip()
    if not ref:
        return None
    try:
        from src.domain.knowledge_base import worldbook_entry

        paths = {"primary_dlc": service.source_dlc_path} if getattr(service, "source_dlc_path", None) and ref.startswith("primary_dlc:uid:") else None
        _, _, _, entry = worldbook_entry(ref, paths)
        content = str((entry or {}).get("content") or "")
        match = _TIER_TEXT_RE.search(content[:4000])
        if not match:
            return None
        token = match.group(1)
        return int(token) if token.isdigit() else _CN_TIER_MAP.get(token)
    except Exception:
        return None


def _build_tavern_card(row: dict[str, Any], *, is_featured: bool = False) -> dict[str, Any]:
    tier_num = _clamp_tier(row.get("lifeTier"))
    ref = str(row.get("sourceRef") or "").strip()
    pkey = str(row.get("portraitKey") or "").strip()
    purl = str(row.get("portraitUrl") or "").strip()
    card_url = _resolve_card_url(pkey, purl)
    is_orig = row.get("ownership") == "original"
    return {
        "kind": "tavern",
        "id": ref or str(row.get("name") or ""),
        "sourceRef": ref,
        "branchId": "main",
        "name": str(row.get("name") or "角色档案").strip(),
        "tier": tier_num,
        "tierLabel": _TIER_LABELS.get(tier_num, "") if tier_num else "",
        "revision": 0,
        "revisionLabel": "酒馆现装",
        "badge": "原创" if is_orig else "酒馆现装",
        "subtitle": str(row.get("sourceLabel") or ("原创角色" if is_orig else "酒馆现装角色")).strip(),
        "summary": str(row.get("summary") or "点击展开查看完整人设、关系与构筑").strip()[:72],
        "portraitKey": pkey,
        "portraitUrl": purl or card_url,
        "cardUrl": card_url,
        "openUrl": "/?" + urlencode({"sourceRef": ref, "panelFrom": "entry"}) if ref else "/?view=characters",
        "isFeatured": is_featured,
    }


def _build_protagonist_card(row: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    pid = str(row.get("protagonistId") or row.get("id") or "").strip()
    name = str(row.get("name") or row.get("title") or "").strip()
    if not pid or not name:
        return None
    portrait = row.get("portrait") if isinstance(row.get("portrait"), dict) else {}
    pkey = str(row.get("portraitKey") or portrait.get("portraitKey") or "").strip()
    purl = str(row.get("portraitUrl") or portrait.get("url") or portrait.get("previewUrl") or "").strip()
    card_url = _resolve_card_url(pkey, purl)
    tier_num = _clamp_tier(row.get("lifeTier") or (row.get("panel") or {}).get("lifeTier"))
    rev = int(row.get("revision") or 1)
    rev_label = f"修订 #{max(1, rev)}"
    return {
        "kind": "protagonist",
        "id": pid,
        "sourceRef": "",
        "branchId": "main",
        "name": name,
        "tier": tier_num,
        "tierLabel": _TIER_LABELS.get(tier_num, "") if tier_num else "",
        "revision": max(1, rev),
        "revisionLabel": rev_label,
        "badge": "主控",
        "subtitle": str(row.get("tagline") or "主控档案").strip(),
        "summary": str(row.get("summary") or "点击展开主控人物设定与构筑").strip()[:72],
        "portraitKey": pkey,
        "portraitUrl": purl or card_url,
        "cardUrl": card_url,
        "openUrl": "/?" + urlencode({"view": "protagonist", "protagonist": pid}),
        "isFeatured": False,
    }


def _select_showcase_cards(
    service: Any,
    featured: dict[str, Any] | None,
    char_drafts: list[dict[str, Any]],
    installed_chars: list[dict[str, Any]],
    protagonists: list[dict[str, Any]],
    limit: int = SHOWCASE_LIMIT,
) -> list[dict[str, Any]]:
    """精选 5–7 张真实立绘卡：优先当前案头修订稿，再补充其余真实有立绘的角色与主控。"""
    cards: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_refs: set[str] = set()
    seen_names: set[str] = set()

    def _can_add(card: dict[str, Any]) -> bool:
        cid = str(card.get("id") or "").strip()
        ref = str(card.get("sourceRef") or "").strip()
        nkey = _norm_key(str(card.get("name") or ""))
        if cid and cid in seen_ids:
            return False
        if ref and ref in seen_refs:
            return False
        if nkey and nkey in seen_names:
            return False
        return bool(card.get("name"))

    def _push(card: dict[str, Any]) -> bool:
        if len(cards) >= limit or not _can_add(card):
            return False
        cards.append(card)
        cid = str(card.get("id") or "").strip()
        ref = str(card.get("sourceRef") or "").strip()
        nkey = _norm_key(str(card.get("name") or ""))
        if cid:
            seen_ids.add(cid)
        if ref:
            seen_refs.add(ref)
        if nkey:
            seen_names.add(nkey)
        return True

    # 1. 首张锁定为案头主角（若存在）
    if featured:
        _push({**featured, "isFeatured": True})

    # 2. 收集其余候选：优先有真实立绘的草稿 > 有真实立绘的现装原创 > 有真实立绘的现装高阶角色 > 有立绘主控 > 无立绘补位
    draft_cards = [
        _build_dossier_card(service, row, is_featured=False)
        for row in char_drafts[1 if (featured and featured.get("kind") == "dossier") else 0 :]
        if isinstance(row, dict)
    ]

    def _installed_rank(row: dict[str, Any]) -> tuple[int, int, int, str]:
        has_pic = 1 if (row.get("portraitKey") or row.get("portraitUrl")) else 0
        is_orig = 1 if row.get("ownership") == "original" else 0
        tier = _clamp_tier(row.get("lifeTier")) or 0
        return (has_pic, is_orig, tier, str(row.get("name") or ""))

    ranked_installed = sorted(
        [row for row in installed_chars if isinstance(row, dict)],
        key=_installed_rank,
        reverse=True,
    )
    tavern_cards = [_build_tavern_card(row, is_featured=False) for row in ranked_installed]
    pro_cards = [
        card
        for row in protagonists
        if (card := _build_protagonist_card(row)) is not None
    ]

    # 先填充所有带真实立绘的卡（按草稿 → 现装 → 主控优先级）
    for pool in (draft_cards, tavern_cards, pro_cards):
        for card in pool:
            if len(cards) >= limit:
                break
            if card.get("cardUrl") or card.get("portraitUrl"):
                _push(card)

    # 若带立绘卡不足 5 张，再用其余无立绘真实卡补齐至最多 5 张（前端会优雅回退对应层级昼夜藏书票）
    target_fallback = min(limit, 5)
    if len(cards) < target_fallback:
        for pool in (draft_cards, tavern_cards, pro_cards):
            for card in pool:
                if len(cards) >= target_fallback:
                    break
                _push(card)

    # 仅为最终选出的至多 7 张现装卡按需补齐真实生命层级（轻量只读，全容错）
    for card in cards:
        if card.get("kind") == "tavern" and card.get("tier") is None and card.get("sourceRef"):
            tier_num = _extract_tier_from_source(service, card["sourceRef"])
            if tier_num is not None:
                card["tier"] = tier_num
                card["tierLabel"] = _TIER_LABELS.get(tier_num, "")

    return cards


def _parse_timestamp(value: Any) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value or "").strip()
    if not text:
        return 0.0
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def _iso_from_mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
    except OSError:
        return ""


def _resolve_latest_draft(
    service: Any,
    char_drafts: list[dict[str, Any]],
    event_drafts: list[dict[str, Any]],
    protagonist_rows: list[dict[str, Any]],
    exp_files: list[Path],
) -> dict[str, Any] | None:
    """跨角色 / 主控 / 事件 / 扩展四类本地编辑草稿，按最近修改时间挑出最新 1 份。"""
    candidates: list[tuple[float, dict[str, Any]]] = []

    def _add_dossier_rows(rows: list[dict[str, Any]], *, kind: str, kind_label: str) -> None:
        for row in rows:
            if not isinstance(row, dict):
                continue
            did = str(row.get("dossier_id") or "").strip()
            name = str(row.get("name") or "").strip()
            if not did or not name:
                continue
            updated = str(row.get("updated_at") or row.get("updatedAt") or "").strip()
            tavern_status = row.get("tavernStatus") if isinstance(row.get("tavernStatus"), dict) else {}
            raw_ver = tavern_status.get("version") or row.get("version")
            ver_count = int(row.get("versionCount") or 0)
            if not updated or (not raw_ver and not ver_count):
                try:
                    full = load_dossier(did, dossiers_dir=service.dossiers.dossiers_dir)
                except Exception:
                    full = None
                if isinstance(full, dict):
                    updated = updated or str(full.get("updated_at") or full.get("created_at") or "").strip()
                    ver_count = ver_count or len(full.get("versions") or [])
            _, rev_label = _format_rev(raw_ver, ver_count)
            candidates.append((
                _parse_timestamp(updated),
                {
                    "kind": kind,
                    "kindLabel": kind_label,
                    "id": did,
                    "name": name,
                    "revisionLabel": rev_label,
                    "openUrl": f"/?view=events&dossier={did}" if kind == "event" else f"/?dossier={did}",
                    "updatedAt": updated,
                },
            ))

    _add_dossier_rows(char_drafts, kind="character", kind_label="角色")
    _add_dossier_rows(event_drafts, kind="event", kind_label="事件")

    for row in protagonist_rows:
        if not isinstance(row, dict):
            continue
        pid = str(row.get("protagonistId") or row.get("protagonist_id") or row.get("id") or "").strip()
        name = str(row.get("name") or row.get("title") or "").strip()
        if not pid or not name:
            continue
        updated = str(row.get("updatedAt") or row.get("updated_at") or row.get("createdAt") or row.get("created_at") or "").strip()
        rev = max(1, int(row.get("revision") or 1))
        candidates.append((
            _parse_timestamp(updated),
            {
                "kind": "protagonist",
                "kindLabel": "主控",
                "id": pid,
                "name": name,
                "revisionLabel": f"修订 #{rev}",
                "openUrl": "/?" + urlencode({"view": "protagonist", "protagonist": pid}),
                "updatedAt": updated,
            },
        ))

    for path in exp_files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(payload, dict):
            continue
        draft_id = str(payload.get("draft_id") or payload.get("id") or path.stem).strip()
        name = str(payload.get("title") or payload.get("name") or draft_id).strip()
        if not draft_id or not name:
            continue
        updated = str(payload.get("updated_at") or payload.get("updatedAt") or "").strip() or _iso_from_mtime(path)
        active_rev = payload.get("active_revision") or payload.get("revision") or len(payload.get("versions") or []) or 1
        try:
            rev_num = max(1, int(active_rev))
        except (TypeError, ValueError):
            rev_num = 1
        candidates.append((
            _parse_timestamp(updated),
            {
                "kind": "expansion",
                "kindLabel": "扩展",
                "id": draft_id,
                "name": name,
                "revisionLabel": f"修订 #{rev_num}",
                "openUrl": "/?" + urlencode({"view": "expansions", "draft": draft_id}),
                "updatedAt": updated,
            },
        ))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def build_home_overview(service: Any) -> dict[str, Any]:
    """构建 GET /api/studio/home 只读响应（向下兼容 featured / counts / activeWorldline / activeSave）。"""
    from src.domain.asset_index import expansion_files
    from src.domain.character.character_panel import list_worldlines
    from src.domain.event.event_showcase import event_catalog
    from src.domain.expansion.installed_catalog import list_installed_expansions
    from src.domain.protagonist.store import list_protagonists

    # 1. 活跃世界线（只读）
    active_worldline = {"title": "纯官书基线", "saveId": "", "era": "", "hasSave": False}
    save_count = 0
    try:
        wl = list_worldlines(service)
        lines = [item for item in (wl.get("worldlines") or []) if isinstance(item, dict)]
        saves = [item for item in lines if (item.get("saveId") or item.get("id")) not in ("", None, "__entry_only__")]
        save_count = len(saves)
        if saves:
            chosen = next(
                (s for s in saves if (s.get("saveId") or s.get("id")) == wl.get("defaultSaveId")),
                saves[0],
            )
            active_worldline = {
                "title": str(chosen.get("label") or chosen.get("title") or "当前酒馆存档").strip(),
                "saveId": str(chosen.get("saveId") or chosen.get("id") or ""),
                "era": str(chosen.get("era") or chosen.get("updatedAt") or ""),
                "hasSave": True,
            }
    except Exception:
        pass

    # 2. 角色草稿 & 酒馆现装角色（只读）
    char_drafts: list[dict[str, Any]] = []
    event_drafts: list[dict[str, Any]] = []
    try:
        all_dossiers = service.dossier_catalog("").get("dossiers") or []
        for row in all_dossiers:
            if row.get("kind") == "event":
                event_drafts.append(row)
            else:
                char_drafts.append(row)
    except Exception:
        all_dossiers = []

    installed_chars: list[dict[str, Any]] = []
    try:
        installed_chars = service.tavern_characters(include_build=False).get("characters") or []
    except Exception:
        installed_chars = []

    protagonist_rows: list[dict[str, Any]] = []
    try:
        protagonist_rows = list_protagonists(service.protagonists_dir) or []
    except Exception:
        protagonist_rows = []
    pro_draft_count = len(protagonist_rows)

    # 3. 案头主角（1 卷：优先最近更新的本地编辑中角色，其次精选酒馆现装原创角色，均无则为 None）
    featured: dict[str, Any] | None = None
    if char_drafts:
        featured = _build_dossier_card(service, char_drafts[0], is_featured=True)
    elif installed_chars:
        def _pick_rank(row: dict[str, Any]) -> tuple[int, int, int]:
            has_pic = 1 if (row.get("portraitKey") or row.get("portraitUrl")) else 0
            is_orig = 1 if row.get("ownership") == "original" else 0
            has_tier = 1 if _clamp_tier(row.get("lifeTier")) is not None else 0
            return (is_orig, has_pic, has_tier)

        top = max(installed_chars, key=_pick_rank)
        featured = _build_tavern_card(top, is_featured=True)

    # 4. 精选立绘池（5–7 张，兼容夜间 3D 星盘黄道环与日间棉纸折扇展卷）
    showcase_cards = _select_showcase_cards(
        service,
        featured,
        char_drafts,
        installed_chars,
        protagonist_rows,
        limit=SHOWCASE_LIMIT,
    )

    # 5. 四阁 + 创作准则极简计数（全部容错，永不拖慢首页）
    installed_event_count = 0
    try:
        ev_cat = event_catalog(service.dossiers.dossiers_dir, port=service.port, source_dlc=service.source_dlc_path)
        all_ev = ev_cat.get("events") or ev_cat.get("installed") or []
        installed_event_count = sum(1 for row in all_ev if isinstance(row, dict) and row.get("kind") != "dossier")
    except Exception:
        installed_event_count = 0

    exp_files: list[Path] = []
    try:
        exp_folder = service.dossiers.dossiers_dir.parent.resolve() / "expansions"
        exp_files = list(expansion_files(exp_folder))
    except Exception:
        exp_files = []
    exp_draft_count = len(exp_files)

    latest_draft = _resolve_latest_draft(
        service,
        char_drafts,
        event_drafts,
        protagonist_rows,
        exp_files,
    )

    exp_installed_count = 0
    try:
        exp_res = list_installed_expansions(service=service, include_official_embedded=True)
        exp_installed_count = len(exp_res.get("packs") or [])
    except Exception:
        exp_installed_count = 0

    pref_rules_count = 0
    pref_motifs_count = 0
    try:
        from src.domain.memory_library import read_preference_pool

        data_root = service.dossiers.dossiers_dir.parent
        pool_enabled, pool_rows = read_preference_pool(data_root / "wo30_preferences.json")
        active_pool_rows = [row for row in pool_rows if row.get("enabled", True)] if pool_enabled else []
        active_pool_ids = {row["id"] for row in active_pool_rows}

        pref_state = service.preferences.read()
        constitution_rows = (
            [row for row in (pref_state.get("constitution") or []) if isinstance(row, dict) and row.get("enabled", True)]
            if pref_state.get("constitution_enabled", True) is not False
            else []
        )
        custom = pref_state.get("global_custom") or {}
        custom_rows = (
            [
                row for row in (custom.get("rules") or [])
                if isinstance(row, dict) and row.get("enabled", True) and row.get("id") not in active_pool_ids
            ]
            if custom.get("enabled", True)
            else []
        )
        pref_rules_count = len(constitution_rows) + len(custom_rows) + len(active_pool_rows)
    except Exception:
        pref_rules_count = 0

    try:
        motifs_path = service.dossiers.dossiers_dir.parent / "wo36_motifs.json"
        if motifs_path.is_file():
            motifs_data = json.loads(motifs_path.read_text(encoding="utf-8"))
            if isinstance(motifs_data, dict) and isinstance(motifs_data.get("motifs"), list):
                pref_motifs_count = len(motifs_data["motifs"])
    except Exception:
        pref_motifs_count = 0

    source_status = {"configured": True, "detectedRoot": None, "guidance": ""}
    try:
        from src.core.safety import CONFIG_PATH

        if service.source_dlc_path is None and not CONFIG_PATH.is_file():
            detected_root = None
            guidance = "尚未接入本机酒馆，当前以空源模式启动；请运行 py -3 -X utf8 -m tools.tavern_setup 完成酒馆连接。"
            try:
                from tools.tavern_setup import detect_data_roots

                roots = detect_data_roots()
                if len(roots) == 1:
                    detected_root = str(roots[0])
                    guidance = f"已自动探测到酒馆目录：{detected_root}（尚未建立酒馆来源配置）。"
            except Exception:
                pass
            source_status = {"configured": False, "detectedRoot": detected_root, "guidance": guidance}
    except Exception:
        pass

    return {
        "activeWorldline": active_worldline,
        "activeSave": active_worldline,
        "sourceStatus": source_status,
        "featured": featured,
        "latestDraft": latest_draft,
        "showcaseCards": showcase_cards,
        "counts": {
            "characters": {
                "drafts": len(char_drafts),
                "installed": len(installed_chars),
                "total": len(char_drafts) + len(installed_chars),
            },
            "protagonists": {
                "drafts": pro_draft_count,
                "saves": save_count,
                "total": pro_draft_count + save_count,
            },
            "events": {
                "drafts": len(event_drafts),
                "installed": installed_event_count,
                "total": len(event_drafts) + installed_event_count,
            },
            "expansions": {
                "drafts": exp_draft_count,
                "installed": exp_installed_count,
                "total": exp_draft_count + exp_installed_count,
            },
            "preferences": {
                "rules": pref_rules_count,
                "motifs": pref_motifs_count,
            },
        },
    }
