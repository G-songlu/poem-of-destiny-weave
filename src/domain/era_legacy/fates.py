"""把前代主角分别编成史传、在世传奇或两段式英灵条目。"""

from src.core.safety import load_config
from src.domain.dossier.dossier_store import load_dossier
from src.domain.protagonist.legacy_archive import _build_legacy_preview, _legacy_options, _plain_legacy_text
from src.protocol.combat_guardrail import check_revision
from src.protocol.rules_baseline import _build_baseline, _file_stamp, _read_source, _source_paths


def _require_compliance(review):
    red = review.get("red_cards") or []
    if red:
        reasons = dict.fromkeys(f["reason"] for card in red for f in card["findings"] if f.get("reason"))
        raise ValueError("前代角色的战斗面板须先核对：" + "；".join(reasons))


def _read_baseline(service):
    # The ordinary workflow refreshes a JSON snapshot on disk. Extraction is a
    # read-only operation, so use its same source selector and parser in memory.
    config = service.dossiers.protocol_config or load_config()
    paths, _, configured = _source_paths(config, {})
    books, checked = {}, {}
    for role in ("official_worldbook", "candlc_framework"):
        if role not in paths:
            if role == "candlc_framework":
                continue
            raise ValueError("缺少官方世界书，无法核对前代面板。")
        books[role], checked[role] = _read_source(paths[role], _file_stamp(paths[role]))
    baseline = _build_baseline(books, checked, configured)
    if not baseline.get("quality_table_complete"):
        raise ValueError("当前战斗协议缺少完整的技能品质与消耗表。")
    return baseline


def _panel(service, record, gen):
    mode, sid = gen["fate_mode"], gen["source_save_id"]
    baseline = _read_baseline(service)
    archives = [row for row in record.get("legacy_snapshots", [])
                if row.get("kind") == mode and row.get("dossier_id")
                and (not sid or (row.get("source") or {}).get("save_id") in ("", None, sid))]
    for archive in reversed(archives):
        try:
            dossier = load_dossier(archive["dossier_id"], dossiers_dir=service.dossiers.dossiers_dir)
        except FileNotFoundError:
            continue
        content = dossier.get("formal_markdown") or ""
        if "<char_info>" not in content or "</char_info>" not in content:
            continue
        review = check_revision(content, baseline, {"name": dossier.get("name"), "combat_enabled": True},
                                structured_draft=dossier.get("structured_draft"))
        _require_compliance(review)
        gen["legacy_dossier_id"] = archive["dossier_id"]
        return content, archive.get("soul_tier"), archive.get("name") or record["name"]
    options = _legacy_options({"kind": mode, "historical_deeds": gen["deeds_summary"]})
    preview, _, _ = _build_legacy_preview(record, options, baseline)
    _require_compliance(preview["compliance"])
    return preview["markdown"], preview["soul_tier"], preview["name"]


def fate_entries(service, record, gen, entry):
    name, mode = gen["protagonist_name"], gen.get("fate_mode", "discuss")
    if mode == "discuss":
        return []
    actor = gen["source_protagonist_id"] or gen["source_save_id"]
    # One slot for the latest appearance of this individual, plus a servant-only hook.
    identity = f"person:{actor}"
    site = next((a["name"] for a in gen["assets_snapshot"] if a.get("name")), "")
    if mode == "posthumous":
        trace = f"旧档记有「{site}」，其后归属待考。" if site else "故居所在与遗物去向仍待考证。"
        content = f"{name}的名字已入前代史册。{_plain_legacy_text(gen['deeds_summary'])}\n{trace}"
        return [entry("L3_protagonist_posthumous", identity, f"{name} · 前代史传与遗泽",
                      content, [name, f"{name}的旧址"], [], 86)]
    content, tier, card_name = _panel(service, record, gen)
    if mode == "legend":
        return [entry("L3_protagonist_legend", identity, f"{card_name} · 在世传奇", content,
                      [card_name], [], 86)]
    # Keep the hook free of a numerical panel and forbid recursion into the full card.
    clue = f"前代留下的「{site}」是追寻往事的一处线索。" if site else "记载前代事迹的史传，是追寻往事的一条线索。"
    hook = (f"后世的人在酒馆传唱{name}的往事。{clue}即使人们说起同一桩事，各地传闻也未必给英雄同一个称号。"
            "若有人寻找与这段生平有缘的圣遗物，可以先从地方旧闻追索它的来历。"
            "圣遗物仅能帮助呼唤，英灵是否回应，仍取决于彼此的相性、召唤者的渴望与英灵自己的认可。")
    hook_keys = [f"{name}的传说", "圣遗物", "酒馆传说"]
    if site:
        hook_keys.append(site)
    light = entry("L3_servant_hook", identity + ":hook", f"{name} · 英灵传说与圣遗物", hook, hook_keys, [], 85)
    panel = entry("L3_servant_panel", identity, f"{card_name} · 英灵从者灵基",
                  f"{content}\n后世传说可改变称号与外显性格，概念弱点须能追溯至生平。",
                  [f"真名·{card_name}", f"{card_name}的召唤仪轨", f"{card_name}的真名解放"], [], 86)
    panel["soul_tier"] = tier
    return [light, panel]
