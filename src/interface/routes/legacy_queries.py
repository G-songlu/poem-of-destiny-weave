"""Read-only projections and shareable patch bundles for the original auditor API."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.core.db import get_connection
from src.domain.dossier.dossier_store import DOSSIERS_DIR
from src.domain.workshop.patches import _load_raw_entry_snapshot, list_patches
from src.interface.reporter import BENCHMARK_UIDS, CLASS_LABELS, PILOT_EXTRA_UIDS, PILOT_PROJECT_IDS, STEP_LABELS
from src.protocol.dossier_guardrail import load_protocol_baseline
from src.core.safety import is_protected_oc
from src.domain.save_advisor import SAVE_REPORT_PATH, inspect_live_save

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..http_server import AppContext


ARNA_PID = "585ced49-ddcb-4358-bd50-c64085be8021"
DRAGON_PID = "4685ca9b-4968-443f-9cad-38d838cf429f"


def _load_live_save_cached(db_path: Path) -> dict[str, Any]:
    if SAVE_REPORT_PATH.exists():
        try:
            return json.loads(SAVE_REPORT_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        return inspect_live_save(db_path=db_path)
    except Exception as exc:
        return {"error": str(exc), "matched_dlc_characters": [], "matched_dlc_events": []}


def _build_overview(ctx: AppContext) -> dict[str, Any]:
    conn = get_connection(ctx.db_path)
    try:
        projects = [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY entry_count DESC")]
        entries_cnt = conn.execute("SELECT COUNT(*) c FROM entries").fetchone()["c"]
        abilities_cnt = conn.execute("SELECT COUNT(*) c FROM abilities").fetchone()["c"]
        events_cnt = conn.execute("SELECT COUNT(*) c FROM event_hooks").fetchone()["c"]
        sev_rows = conn.execute("SELECT severity, COUNT(*) c FROM findings GROUP BY severity").fetchall()
        proj_sev_rows = conn.execute("SELECT project_id, severity, COUNT(*) c FROM findings GROUP BY project_id, severity").fetchall()
        collisions = [
            dict(r)
            for r in conn.execute(
                "SELECT uid, comment, character_name, cw_entry_key, provenance_status FROM entries WHERE provenance_status = 'orphan_cloned_workshop_meta'"
            )
        ]
    finally:
        conn.close()

    sev_counts = {r["severity"]: r["c"] for r in sev_rows}
    p_sev_map: dict[str, dict[str, int]] = defaultdict(lambda: {"P0": 0, "P1": 0, "P2": 0, "P3": 0})
    for r in proj_sev_rows:
        p_sev_map[r["project_id"]][r["severity"]] = r["c"]
    for p in projects:
        p["counts"] = p_sev_map[p["project_id"]]
    baseline = load_protocol_baseline(ctx.dossiers_dir, DOSSIERS_DIR)
    live_save = _load_live_save_cached(ctx.db_path)
    patches = list_patches(ctx.patches_dir)
    patch_counts = defaultdict(int)
    for p in patches:
        patch_counts[p.get("status", "draft")] += 1

    return {
        "protocol_version": baseline.get("protocol_version", "unknown"),
        "readonly_guard": "已开启：酒馆原文件绝对只读，任何更改只写本地补丁与独立兼容包",
        "counts": {
            "entries": entries_cnt,
            "abilities": abilities_cnt,
            "events": events_cnt,
            "projects": len(projects),
            "severity": {
                "P0": sev_counts.get("P0", 0),
                "P1": sev_counts.get("P1", 0),
                "P2": sev_counts.get("P2", 0),
                "P3": sev_counts.get("P3", 0),
            },
            "patches": dict(patch_counts),
        },
        "projects": projects,
        "benchmark_uids": BENCHMARK_UIDS,
        "collisions_isolated": collisions,
        "live_save": live_save,
    }


def _build_entries(ctx: AppContext, filt: str, query: str, project_id: str = "") -> list[dict[str, Any]]:
    live_save = _load_live_save_cached(ctx.db_path)
    saved_uids = {int(c["uid"]) for c in live_save.get("matched_dlc_characters", [])}
    saved_ev_uids = {int(e["uid"]) for e in live_save.get("matched_dlc_events", [])}

    conn = get_connection(ctx.db_path)
    try:
        projects = {r["project_id"]: r["display_name"] for r in conn.execute("SELECT project_id, display_name FROM projects")}
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT uid, comment, disable, entry_type, character_name, project_id, provenance_status, has_json_patch, life_tier, life_level, lore_max_tier, has_seal_bg FROM entries ORDER BY uid"
            )
        ]
        ab_counts = {r["uid"]: r["c"] for r in conn.execute("SELECT uid, COUNT(*) c FROM abilities GROUP BY uid")}
        f_rows = conn.execute("SELECT uid, severity, COUNT(*) c FROM findings GROUP BY uid, severity").fetchall()
    finally:
        conn.close()

    sev_map: dict[int, dict[str, int]] = defaultdict(lambda: {"P0": 0, "P1": 0, "P2": 0, "P3": 0})
    for r in f_rows:
        sev_map[int(r["uid"])][r["severity"]] = r["c"]

    q = query.strip().lower()
    out: list[dict[str, Any]] = []
    bench_order = {u: idx for idx, u in enumerate(BENCHMARK_UIDS)}

    for r in rows:
        uid = int(r["uid"])
        pid = r["project_id"]
        if project_id:
            if pid != project_id:
                continue
        else:
            if filt == "benchmark" and uid not in bench_order:
                continue
            if filt == "arna" and pid != ARNA_PID:
                continue
            if filt == "dragon" and pid != DRAGON_PID:
                continue
            if filt == "local" and not str(pid).startswith("LOCAL_"):
                continue
            if filt == "events" and r["entry_type"] != "事件" and not r["has_json_patch"]:
                continue
            if filt == "pilot" and pid not in PILOT_PROJECT_IDS and uid not in PILOT_EXTRA_UIDS:
                continue

        pname = projects.get(pid, pid)
        if q:
            hay = f"{uid} {r['character_name'] or ''} {r['comment']} {pname}".lower()
            if q not in hay:
                continue

        locked, lock_reason = is_protected_oc(r)
        out.append(
            {
                "uid": uid,
                "character_name": r["character_name"],
                "comment": r["comment"],
                "disable": bool(r["disable"]),
                "entry_type": r["entry_type"],
                "project_id": pid,
                "project_name": pname,
                "provenance_status": r["provenance_status"],
                "is_protected_oc": locked,
                "protected_reason": lock_reason,
                "life_tier": r["life_tier"],
                "life_level": r["life_level"],
                "lore_max_tier": r["lore_max_tier"],
                "has_seal_bg": bool(r["has_seal_bg"]),
                "in_live_save": uid in saved_uids or uid in saved_ev_uids,
                "ability_count": ab_counts.get(uid, 0),
                "counts": sev_map[uid],
                "_sort_bench": bench_order.get(uid, 9999),
            }
        )

    if filt == "benchmark":
        out.sort(key=lambda x: x["_sort_bench"])
    else:
        out.sort(key=lambda x: (0 if x["uid"] in bench_order else 1, x["_sort_bench"], -(x["counts"]["P0"] * 10 + x["counts"]["P2"] * 5 + x["counts"]["P1"]), x["uid"]))

    for item in out:
        item.pop("_sort_bench", None)
    return out


def _build_entry_detail(ctx: AppContext, uid: int) -> dict[str, Any] | None:
    conn = get_connection(ctx.db_path)
    try:
        e = conn.execute("SELECT * FROM entries WHERE uid = ?", (uid,)).fetchone()
        if not e:
            return None
        entry = dict(e)
        proj = conn.execute("SELECT display_name, version FROM projects WHERE project_id = ?", (entry["project_id"],)).fetchone()
        abs_raw = [dict(r) for r in conn.execute("SELECT * FROM abilities WHERE uid = ? ORDER BY obj_kind, ability_name", (uid,))]
        findings = [dict(r) for r in conn.execute("SELECT * FROM findings WHERE uid = ? ORDER BY priority_step, severity", (uid,))]
        ev = conn.execute("SELECT * FROM event_hooks WHERE uid = ?", (uid,)).fetchone()
    finally:
        conn.close()

    live_save = _load_live_save_cached(ctx.db_path)
    saved_char = next((c for c in live_save.get("matched_dlc_characters", []) if int(c["uid"]) == uid), None)
    saved_ev = next((x for x in live_save.get("matched_dlc_events", []) if int(x["uid"]) == uid), None)

    abilities = []
    for a in abs_raw:
        fspans = json.loads(a["field_spans_json"] or "{}")
        eff_spans = fspans.get("效果_subspans") or {}
        effects = json.loads(a["effects_json"] or "{}")
        patchable_fields: list[str] = []
        for ek in effects.keys():
            sp = eff_spans.get(ek) if a["obj_kind"] in ("skillObj", "gearObj") else fspans.get(ek)
            if isinstance(sp, dict) and sp.get("node_type") in ("Literal", "TemplateLiteral"):
                field_key = f"效果.{ek}" if a["obj_kind"] in ("skillObj", "gearObj") and "效果_subspans" in fspans else ek
                patchable_fields.append(field_key)
        if isinstance(fspans.get("描述"), dict) and fspans["描述"].get("node_type") in ("Literal", "TemplateLiteral"):
            patchable_fields.append("描述")

        abilities.append(
            {
                "ability_id": a["ability_id"],
                "obj_kind": a["obj_kind"],
                "power_subtype": a["power_subtype"],
                "ability_name": a["ability_name"],
                "quality": a["quality"],
                "action_type": a["action_type"],
                "cost_text": a["cost_text"],
                "tags": json.loads(a["tags_json"] or "[]"),
                "effects": effects,
                "description": a["description"],
                "patchable_fields": patchable_fields,
                "uses_效果_prefix": "效果_subspans" in fspans,
            }
        )

    all_patches = [p for p in list_patches(ctx.patches_dir) if int(p["target"]["source_uid"]) == uid]
    raw_content = entry.pop("raw_content", "")
    locked, lock_reason = is_protected_oc(entry)
    raw_snap = _load_raw_entry_snapshot(uid) or {}
    rec = json.loads(entry.get("recursion_json") or "{}")
    keys_list = json.loads(entry.get("keys_json") or "[]")
    raw_meta = {
        "comment": raw_snap.get("comment", entry["comment"]),
        "key": raw_snap.get("key", keys_list),
        "keysecondary": raw_snap.get("keysecondary", []),
        "disable": bool(raw_snap.get("disable", entry["disable"])),
        "constant": bool(raw_snap.get("constant", entry["constant"])),
        "order": raw_snap.get("order", entry.get("order_num")),
        "position": raw_snap.get("position", entry.get("position")),
        "depth": raw_snap.get("depth"),
        "excludeRecursion": bool(raw_snap.get("excludeRecursion", rec.get("excludeRecursion", False))),
        "preventRecursion": bool(raw_snap.get("preventRecursion", rec.get("preventRecursion", False))),
        "delayUntilRecursion": bool(raw_snap.get("delayUntilRecursion", rec.get("delayUntilRecursion", False))),
    }

    return {
        "entry": {
            **entry,
            "disable": bool(entry["disable"]),
            "constant": bool(entry["constant"]),
            "has_seal_bg": bool(entry["has_seal_bg"]),
            "is_protected_oc": locked,
            "protected_reason": lock_reason,
            "keys": keys_list,
            "recursion": rec,
            "raw_content": raw_content,
            "raw_meta": raw_meta,
            "macro_hazards": json.loads(entry.get("macro_hazards_json") or "[]"),
            "init_risks": json.loads(entry.get("init_risks_json") or "[]"),
            "event_blocks": json.loads(entry.get("event_blocks_json") or "[]"),
            "project_name": proj["display_name"] if proj else entry["project_id"],
            "project_version": proj["version"] if proj else "-",
            "in_live_save": bool(saved_char or saved_ev),
            "live_save_detail": saved_char or saved_ev,
        },
        "abilities": abilities,
        "findings": findings,
        "class_labels": CLASS_LABELS,
        "step_labels": STEP_LABELS,
        "event_hook": (
            {
                "event_name": ev["event_name"],
                "patches": json.loads(ev["patches_json"] or "[]"),
                "risk_flags": json.loads(ev["risk_flags_json"] or "[]"),
            }
            if ev
            else None
        ),
        "patches": all_patches,
    }


def _export_shareable_patches(ctx: AppContext) -> dict[str, Any]:
    approved = list_patches(ctx.patches_dir, status="approved")
    baseline = load_protocol_baseline(ctx.dossiers_dir, DOSSIERS_DIR)
    share_items = []
    for p in approved:
        op = p.get("operation") or {}
        mode = op.get("mode", "ast_string_literal_replace")
        op_out: dict[str, Any] = {
            "mode": mode,
            "revised_text": op.get("revised_text", ""),
        }
        for opt_k in (
            "expected_span_sha256",
            "expected_entry_sha256",
            "span_start",
            "span_end",
            "val_start",
            "val_end",
            "changes",
            "meta_updates",
            "entry_payload",
            "revised_content",
        ):
            if opt_k in op:
                op_out[opt_k] = op[opt_k]
        share_items.append(
            {
                "patch_id": p["patch_id"],
                "schema_version": p.get("schema_version", "1.0"),
                "target": p["target"],
                "operation": op_out,
                "audit_meta": {
                    "severity": p["audit_meta"].get("severity"),
                    "rule_ids": p["audit_meta"].get("rule_ids", []),
                    "rationale": p["audit_meta"].get("rationale"),
                    "minimal_change_note": p["audit_meta"].get("minimal_change_note"),
                },
            }
        )
    return {
        "format": "mingding-shareable-compat-patch-bundle-v1",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "protocol_baseline": baseline.get("protocol_version", "unknown"),
        "note": "纯补丁数据包：不含原作者立绘、剧情、对话与完整世界书内容，需搭配原作者正版 DLC 使用。",
        "patch_count": len(share_items),
        "patches": share_items,
    }
