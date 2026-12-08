"""以实际聊天文字和酒馆触发结果核对编年条目。"""

from src.simulation.lorebook_simulator import simulate


def validate_probes(cases):
    if not isinstance(cases, list):
        raise ValueError("请把探针写成一组测试用例。")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or any(not isinstance(case.get(k), str) or not case[k].strip()
                                             for k in ("id", "label", "dialogue")):
            raise ValueError("每条探针需要编号、名称与测试对话。")
        if case["id"] in seen:
            raise ValueError("探针编号不能重复。")
        seen.add(case["id"])
        if not isinstance(case.get("note", ""), str):
            raise ValueError("探针说明须为文字。")
        for key in ("expect_hit", "expect_avoid"):
            values = case.get(key, [])
            if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
                raise ValueError("探针期望项须填写编年条目编号列表。")
        if set(case.get("expect_hit", [])) & set(case.get("expect_avoid", [])):
            raise ValueError("同一探针不可同时期待命中并避开同一条目。")
    return cases


def _defaults(project, entries):
    cases = []
    places = {asset.get("name") for gen in project.get("generations", []) for asset in gen.get("assets_snapshot", [])
              if isinstance(asset, dict) and any(word in str(asset.get("type") or asset.get("类型") or "")
                                                  for word in ("领地", "城镇", "城邦"))}
    candidates = [e for e in entries if e.get("enabled", True) and not e.get("constant") and e.get("key")]
    candidates.sort(key=lambda e: not (e["layer"] == "L2_region_faction" and
                                       (e["title"] in places or places.intersection(e["key"]))))
    if candidates:
        e = candidates[0]
        key = e["key"][0]
        words = [key]
        if e.get("selective") and e.get("keysecondary"):
            words.append(e["keysecondary"][0])
        cases.append(dict(id="keyword", label="条目关键词", dialogue=" · ".join(words),
                          note="直接测试本条配置的触发词。", expect_hit=[e["entry_id"]]))
        if len(words) > 1:
            cases.append(dict(id="primary", label="仅用主词", dialogue=key, note="检查缺少次词时是否误触。",
                              expect_avoid=[e["entry_id"]]))
    else:
        anchor = next(e for e in entries if e["layer"] == "L1_era_anchor")
        expected = "expect_hit" if anchor.get("enabled", True) and anchor.get("constant", True) else "expect_avoid"
        cases.append(dict(id="anchor", label="时代总纲", dialogue="核对开局时间。", **{expected: [anchor["entry_id"]]}))
    cases.append(dict(id="neutral", label="无关日常对话", dialogue="请把窗户关上。",
                      note="检查这句日常对话是否带出关键词条。", expect_avoid=[e["entry_id"] for e in candidates]))
    return cases


def run_probes(project, rows, entries, dialogue):
    if dialogue is not None and dialogue != "":
        if isinstance(dialogue, str):
            messages = [{"text": dialogue}]
        elif isinstance(dialogue, list) and all(isinstance(v, dict) and isinstance(v.get("text", v.get("content")), str) for v in dialogue):
            messages = [dict(v, text=v.get("text", v.get("content"))) for v in dialogue]
        else:
            raise ValueError("测试对话须为一句话或带 text 的对话列表。")
        choices = [({"id": "custom", "label": "自定义对话", "dialogue": "\n".join(m["text"] for m in messages)}, messages)]
        source = "custom"
    else:
        cases = validate_probes(project.get("probe_cases", []))
        source = "agent" if cases else "default"
        choices = [(c, [{"text": c["dialogue"]}]) for c in cases or _defaults(project, entries)]
    known = {row["id"] for row in rows}
    results = []
    for case, messages in choices:
        sim = simulate(rows, messages)
        hits = {row["id"] for row in sim["activated"]}
        checks = []
        for expected in ("hit", "avoid"):
            for eid in case.get("expect_" + expected, []):
                hit = eid in hits
                checks.append(dict(entry_id=eid, expected=expected, hit=hit, known=eid in known,
                                   passed=eid in known and hit == (expected == "hit")))
        results.append({**case, **sim, "source": source, "checks": checks,
                        "passed": all(c["passed"] for c in checks) if checks else None})
    return results
