"""编年前后世的原书核对、协议审阅与酒馆触发账单。"""
import re

from src.domain.expansion.conflict_scanner import scan_expansion_conflicts
from src.domain.expansion.directives import parse_expansion_directives
from src.protocol.entry_guardrail import audit_entries_batch
from src.protocol.guardrail_sources import guardrail_source_paths
from src.simulation.lorebook_simulator import count_tokens

from .probes import run_probes
from .targets import check_targets, official_catalog, reference_data


_PANEL = re.compile(r"<char_info\s*>(.*?)</char_info\s*>", re.I | re.S)
_FATE_LAYERS = {
    "posthumous": {"L3_protagonist_posthumous"},
    "legend": {"L3_protagonist_legend"},
    "servant": {"L3_servant_hook", "L3_servant_panel"},
}


def _has_panel(body):
    blocks = _PANEL.findall(body)
    if len(blocks) != 1 or len(re.findall(r"</?char_info\b", body, re.I)) != 2:
        return False
    return all(re.search(r"^[ \t]*" + label + r"[ \t]*[：:][ \t]*\S+", blocks[0], re.M)
               for label in ("姓名", "生命层级", "等级"))


def _check_fates(project, entries, report):
    from .fusion import current_generations

    hooks = [e for e in entries if e["layer"] == "L3_servant_hook" and e.get("enabled", True)]
    panels = [e for e in entries if e["layer"] == "L3_servant_panel" and e.get("enabled", True)]
    for gen in current_generations(project):
        fate = gen.get("fate_mode")
        parts = [e for e in entries if e.get("generation_index") == gen["gen_index"] and e["layer"].startswith("L3_")]
        if not parts:
            continue
        layers = {e["layer"] for e in parts}
        if layers != _FATE_LAYERS.get(fate) or len(parts) != len(layers):
            report("servant" if fate == "servant" else "fate", "red", "归宿与登场条目不符",
                   f"请核对第 {gen['gen_index']} 代的归宿与对应的登场条目。")
            continue
        for part in parts:
            body = part.get("content", "")
            if part["layer"] in ("L3_protagonist_posthumous", "L3_servant_hook"):
                if re.search(r"</?char_info\b", body, re.I):
                    report("fate", "red", "史传或传说引子夹带面板", "完整战斗面板不能进入史传或英灵引子。", part["entry_id"])
            elif not _has_panel(body):
                report("fate", "red", "缺少完整角色面板", "请在一对 <char_info> 标签中提供姓名、等级与生命层级。", part["entry_id"])
        if fate != "servant":
            continue
        panel = next(e for e in parts if e["layer"] == "L3_servant_panel")
        hook = next(e for e in parts if e["layer"] == "L3_servant_hook")
        _check_servant(gen, hook, panel, hooks, panels, report)


def _check_servant(gen, hook, panel, hooks, panels, report):
    eid, body = panel["entry_id"], panel.get("content", "")
    tiers = re.findall(r"英灵本体[^\n。]{0,45}?(?:为|是|达|：|:)\s*第?([一二三四五六七八九十0-9]+)(?:阶|层)", body)
    if (str(panel.get("soul_tier", gen.get("soul_tier", ""))) not in ("4", "5", "6")
            or any(v not in {"四", "五", "六", "4", "5", "6"} for v in tiers)):
        report("servant", "red", "英灵本体层级越界", "uid=124 要求本体在第四至第六层级。", eid)
    if hook.get("constant") or panel.get("constant"):
        report("servant", "red", "英灵不能常驻", "传说引子与灵基面板须分别由关键词触发。", eid)
    if not panel.get("key") or not hook.get("key"):
        report("servant", "red", "英灵缺少触发词", "引子与完整面板各需独立的触发词。", eid)
    names = {gen.get("protagonist_name"), gen.get("true_name"), panel.get("true_name")}
    for key in panel.get("key", []):
        key = key.strip()
        if key.startswith("/") or not (key in names or any(k in key for k in ("真名", "召唤仪轨", "召唤仪式"))):
            report("servant", "red", "完整面板的触发范围过宽", f"「{key}」未限定真名、召唤仪轨或真名解放。", eid)
        other_keys = (k for other in panels if other is not panel for k in other.get("key", []))
        if any(key in k for h in hooks for k in h.get("key", [])) or any(key == k for k in other_keys):
            report("servant", "red", "同一片语会带出完整面板", f"「{key}」同时命中某代传说引子或另一位从者，请改为专属召唤词。", eid)
        if not panel.get("exclude_recursion", True) and any(
                not h.get("prevent_recursion", True) and key in h.get("content", "") for h in hooks):
            report("servant", "red", "引子会递归带出面板", "传闻正文含有面板触发词，请关闭该链路。", eid)
    for hint in ("真名解放", "宝具", "传说", "弱点"):
        if hint not in body:
            report("servant", "red", "灵基面板缺少核心约束", f"请补明 uid=124 所述的「{hint}」。", eid)


def project_overview(service, project):
    return _audit(service, project, None, deep=False)


def audit_project(service, project, dialogue=None):
    return _audit(service, project, dialogue, deep=True)


def _body_tokens(text):
    return count_tokens(text + "\n") if text else 0


def _audit(service, project, dialogue, *, deep):
    from .compiler import build_worldbook, fused_entries
    from .fusion import directive_targets

    ref = reference_data(service)
    paths, books = ref[:2]
    entries = fused_entries(project)
    findings = []

    def report(code, level, title, message, entry_id=None):
        row = dict(code=code, level=level, title=title, message=message)
        if entry_id:
            row["entry_id"] = entry_id
        if row not in findings:
            findings.append(row)

    affected, pending = check_targets(project, entries, ref, report)
    declared_targets = directive_targets(project, entries)
    if project.get("include_control_entry", True) is False and any(declared_targets.values()):
        omitted_replace = list(declared_targets["replace_targets"])
        omitted_disable = list(declared_targets["disable_targets"])
        omitted_tags = [f"[>{t}]" for t in omitted_replace] + [f"[!{t}]" for t in omitted_disable]
        omitted_directives = {
            "replace_targets": omitted_replace,
            "disable_targets": omitted_disable,
            "tags": omitted_tags,
        }
        report(
            "control_entry_disabled",
            "yellow",
            "已关闭自动控制条，旧条指令未写入世界书",
            f"已声明 {len(omitted_tags)} 项原条停用/替换指令（{'、'.join(omitted_tags)}），但当前关闭了自动控制条，导出世界书不会附带启用替换条；请开启控制条，或严格按挂载核对单在酒馆手动关闭旧条。",
        )
    else:
        omitted_directives = {"replace_targets": [], "disable_targets": [], "tags": []}
    from .store import parse_opening_time
    try:
        parse_opening_time(project.get("opening_time_text", ""))
    except ValueError:
        report("opening_time", "red", "开局时间格式有误", "请按 uid=8 填写有效日期，例如复兴纪元538年-5月-8日-星期一-09:00。")
    _check_fates(project, entries, report)

    entry_ids = {}
    book = build_worldbook(project, entry_ids=entry_ids)
    rows = list(book["entries"].values())
    scan = {}
    if deep:
        scan = scan_expansion_conflicts(book, **books, run_ejs_check=False, scan_disabled=False)
        for f in scan["findings"]:
            if f["severity"] in ("critical", "warning"):
                report("conflict_scan", "red" if f["severity"] == "critical" else "yellow",
                       f["title"], str(f["detail"]))
    # Inspect emitted directives as well as the draft. Any implicit second directive
    # in a title must resolve to exactly the same audited source identity.
    approved = {(r["directive_tag"], r["mode"]) for r in affected if r["mode"] != "coexist"}
    for row in rows:
        if row.get("disable"):
            continue
        parsed = parse_expansion_directives(row["comment"])
        for field, mode in (("replace_targets", "surgical_replace"), ("disable_targets", "disable_event")):
            for tag in parsed[field]:
                if (tag, mode) not in approved:
                    report("protected_target", "red", "发现未经核对的原条指令", f"导出标题中的「{tag}」未对应已核对的 {mode} 目标。")

    reports = []
    if deep:
        with guardrail_source_paths(paths):
            reports = audit_entries_batch([r for r in rows if not r.get("disable")], worldbook_path=paths["official_worldbook"],
                                         dlc_path=paths.get("primary_dlc"), candlc_path=paths.get("candlc_framework"))
    for item in reports:
        for f in item["findings"]:
            if f["severity"] in ("error", "warning"):
                report("entry_protocol", "red" if f["severity"] == "error" else "yellow",
                       f["title"], f"{item['comment']} · {f['reason']}")

    control = next((r for r in rows if parse_expansion_directives(r["comment"])["is_enable_replace"]), None)
    active = [dict(r, id=entry_ids[r["uid"]]) for r in rows if r["uid"] in entry_ids]
    bills = {r["id"]: _body_tokens(r["content"]) for r in active}
    billed = []
    for entry in project.get("entries", []):
        tokens = bills.get(entry["entry_id"])
        billed.append(dict(entry, tokens=_body_tokens(entry.get("content")) if tokens is None else tokens))
    l1_tokens = sum(bills[e["entry_id"]] for e in entries if
                    e["layer"] == "L1_era_anchor" and e.get("enabled", True) and e.get("constant", True))
    constant_tokens = sum(bills[r["id"]] for r in active if r.get("constant") and not r.get("disable"))
    level = "red" if l1_tokens > 900 else "yellow" if l1_tokens > 600 else "green"
    if level != "green":
        report("token_budget", level, "精简时代总纲", f"常驻总纲占 {l1_tokens} Token，建议压到 600 以内。")
    token_summary = dict(l1_tokens=l1_tokens, constant_tokens=constant_tokens, level=level, l0_tokens=0)
    checks = []
    for code, title, codes in [
        ("core", "官方核心保护", ("protected_target", "ambiguous_target", "synthetic_target", "wrong_target", "target_strategy")),
        ("opening_time", "开局历法 · uid=8", ("opening_time",)),
        ("servant", "主角归宿与英灵 · uid=124", ("servant", "fate")),
        ("protocol", "生命层级与变量 · uid=62 / 7", ("entry_protocol",)),
        ("event", "地名与事件原条", ("place_anchor", "event_not_disabled", "control_entry_disabled")),
        ("matrix", "本机世界书冲突", ("conflict_scan",)),
    ]:
        if not deep and code in ("protocol", "matrix"):
            continue
        hits = sorted((f for f in findings if f["code"] in codes), key=lambda f: f["level"] != "red")
        checks.append(dict(code=code, title=title, level=hits[0]["level"] if hits else "green",
                           message=hits[0]["message"] if hits else "已核对"))
    blocked = any(f["level"] == "red" and f["code"] != "token_budget" for f in findings)
    return dict(full_audit=deep, ok=not blocked, blocked=blocked, findings=findings, checks=checks, token_summary=token_summary,
                entries=billed, scenarios=run_probes(project, active, entries, dialogue) if deep else [], affected_targets=affected, pending_event_disables=pending, conflict_scan=scan,
                entry_audits=reports, control_preview=control["comment"] if control else "", omitted_directives=omitted_directives)
