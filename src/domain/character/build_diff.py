"""Compare two normalized game builds by section and named entry."""

import re
from collections import Counter


LABELS = {"power": "威力", "costText": "消耗", "costs": "消耗", "text": "效果", "effects": "效果",
          "tags": "标签", "quality": "品质", "type": "类型", "kind": "类别", "description": "描述",
          "quantity": "数量", "slot": "部位", "attack": "攻击", "defense": "防御", "current": "当前", "max": "上限"}
NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?|(?<=[\u3400-\u9fff])[-+]?\d+(?:\.\d+)?")


def _flatten(value, prefix=""):
    if isinstance(value, dict):
        for key, item in value.items():
            if key not in {"compliance", "name", "sourceRef"}:
                label = LABELS.get(key, key)
                yield from _flatten(item, f"{prefix} · {label}" if prefix else label)
    elif isinstance(value, list):
        if prefix == "标签" and all(isinstance(item, str) for item in value):
            other = []
            for item in value:
                match = re.fullmatch(r"\[?\s*(威力|攻击|防御|消耗)\s*[:：]\s*([+-]?\d+(?:\.\d+)?)(?:\s*(SP|HP|MP|%))?\s*\]?", item, re.I)
                if match:
                    number = float(match[2])
                    yield match[1], f"{match[2]} {match[3]}" if match[3] else int(number) if number.is_integer() else number
                else:
                    other.append(item)
            if other:
                yield prefix, "、".join(sorted(other))
        elif all(isinstance(item, str) for item in value):
            yield prefix, "、".join(value)
        else:
            for index, item in enumerate(value):
                label = item.get("name") if isinstance(item, dict) else None
                yield from _flatten(item, f"{prefix} · {label or index + 1}")
    elif value is not None:
        yield prefix, value


def _numeric_change(before, after):
    if type(before) in (int, float) and type(after) in (int, float):
        return {"delta": round(after - before, 8)}
    if not isinstance(before, str) or not isinstance(after, str):
        return {}
    old, new = list(NUMBER.finditer(before)), list(NUMBER.finditer(after))
    if len(old) != 1 or len(new) != 1 or NUMBER.sub("#", before) != NUMBER.sub("#", after):
        return {}
    diff = round(float(new[0][0]) - float(old[0][0]), 8)
    unit = re.match(r"\s*(HP|MP|SP|%|格|回合|层|点)", after[new[0].end():], re.I)
    return {"delta": int(diff) if diff.is_integer() else diff, **({"unit": unit[1]} if unit else {})}


def _records(plan):
    for field in ("attributes", "resources"):
        values = plan.get(field)
        if not isinstance(values, dict):
            continue
        for name, value in values.items():
            yield "panel", name, value
    for skill in plan.get("skills") or ():
        tags = skill.get("tags")
        descriptors = [skill.get("type"), skill.get("kind"), *(tags if isinstance(tags, list) else [tags])]
        passive = any(re.match(r"^(被[动動]|passive\b)", str(label), re.I) for label in descriptors)
        yield "passive" if passive else "active", skill["name"], skill
    modern = {(card.get("kind"), card["name"]) for card in plan.get("ascensions") or []}
    for field, section in (("equipment", "equipment"), ("items", "items"), ("assets", "assets"),
                           ("ascensions", "ascension"), ("laws", "ascension"), ("statuses", "statuses")):
        for item in plan.get(field) or ():
            name = item.get("name") if isinstance(item, dict) else item
            if not isinstance(name, str):
                continue
            if field == "laws" and any((kind, name) in modern for kind in ("法则", "law")):
                continue
            yield section, name, item
    if plan.get("battleStyle"):
        yield "style", "战斗风格", plan["battleStyle"]


def _index(plan):
    indexed, seen = {}, Counter()
    for section, name, item in _records(plan):
        key = (section, name)
        indexed[(*key, seen[key])] = item
        seen[key] += 1
    return indexed


def _review_level(value):
    return (value.get("compliance") or {}).get("level") if isinstance(value, dict) else None


def _review(index):
    return dict(Counter(level for value in index.values() if (level := _review_level(value))))


def build_diff(old_plan, new_plan, *, before_review=None, after_review=None):
    old, new = _index(old_plan), _index(new_plan)
    rows = []
    counts = dict.fromkeys(("added", "removed", "changed", "unchanged"), 0)
    for key in dict.fromkeys((*old, *new)):
        section, name, _ = key
        first, second = old.get(key), new.get(key)
        changes = []
        if key in old and key in new:
            left, right = (dict(_flatten(value)) for value in (first, second))
            for field in dict.fromkeys((*left, *right)):
                if left.get(field) != right.get(field):
                    a, b = left.get(field), right.get(field)
                    changes.append({"field": field or name, "before": a, "after": b, **_numeric_change(a, b)})
            status = "changed" if changes else "unchanged"
        else:
            status = "added" if key in new else "removed"
        counts[status] += 1
        old_level, new_level = _review_level(first), _review_level(second)
        rows.append({"section": section, "name": name, "status": status, "old": first, "new": second, "changes": changes,
                     "reviewChanged": bool(old_level and new_level and old_level != new_level)})
    review = {"before": _review(old) if before_review is None else before_review,
              "after": _review(new) if after_review is None else after_review}
    return {"oldName": old_plan["name"], "newName": new_plan["name"], "summary": {**counts, "review": review}, "rows": rows}


def plan_review(page, index):
    plan = page["value"]["plans"][index]
    cards = (page.get("compliance") or {}).get("cards")
    if cards is None:
        return _review(_index(plan))
    return dict(Counter(card["compliance"]["level"] for card in cards
                        if (card.get("planIndex") == index if "planIndex" in card else card.get("plan") == plan["name"])))


def with_comparisons(page):
    plans = page["value"].get("plans") or []
    if len(plans) > 1:
        reviews = [plan_review(page, index) for index in range(len(plans))]
        # Keep the base-to-branch comparisons at their existing indexes.
        pairs = [(0, index) for index in range(1, len(plans))]
        pairs.extend((index - 1, index) for index in range(2, len(plans)))
        existing = set(pairs)
        pairs.extend((left, right) for left in range(len(plans)) for right in range(len(plans))
                     if left != right and (left, right) not in existing)
        diffs = [{
            **build_diff(plans[left], plans[right], before_review=reviews[left], after_review=reviews[right]),
            "oldIndex": left, "newIndex": right,
            "comparison": "baseline" if left == 0 else "adjacent" if right == left + 1 else "pair",
        } for left, right in pairs]
        return {**page, "diff": diffs[0], "diffs": diffs}
    return page
