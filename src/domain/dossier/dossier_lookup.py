"""只读定位当前档案与演化方向，按关联原文返回少量候选。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import chain

from src.domain.dossier.dossier_store import dossier_summary

# 保留常量名供锁外 mcp_server.py 清理前兼容导入；搜索路径已完全迁移到版本链正文与构筑。
PROPOSAL_STATUSES = ("pending", "deferred", "accepted", "rejected")
DEFAULT_LIMIT = 8
MAX_LIMIT = 20
MAX_CLUES = 6
MAX_CLUE_LENGTH = 160
_EXCERPT_LENGTH = 160
_NAMES = {"档案 ID", "档名", "方向 ID", "方向名"}


@dataclass(frozen=True)
class _Field:
    label: str
    text: str
    view: str | None = None


def _fields(record, *labels, view=None):
    for key, label in labels:
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            yield _Field(label, value, view)


def _flatten_strings(value, *, limit: int = 8000) -> str:
    parts: list[str] = []
    total = 0

    def walk(node):
        nonlocal total
        if total >= limit or node is None:
            return
        if isinstance(node, str):
            text = node.strip()
            if text:
                parts.append(text)
                total += len(text) + 1
        elif isinstance(node, dict):
            for k, v in node.items():
                if k in {"coverUrl", "avatarUrl", "portrait", "portrait_url", "id", "version_id"}:
                    continue
                walk(v)
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item)

    walk(value)
    return "\n".join(parts)[:limit]


def _direction_fields(direction):
    yield from _fields(direction, ("formal_markdown", "当前成稿"))
    draft = direction.get("structured_draft")
    if isinstance(draft, dict) and draft:
        draft_text = _flatten_strings(draft)
        if draft_text:
            yield _Field("战斗构筑", draft_text, "combat")
    graph = direction.get("event_graph")
    if isinstance(graph, dict) and graph:
        graph_text = _flatten_strings(graph)
        if graph_text:
            yield _Field("事件结构", graph_text, "graph")
    for record in reversed(direction.get("versions") or []):
        if not isinstance(record, dict):
            continue
        yield from _fields(record, ("reason", "版本说明"), ("source_quote", "留稿用户原话"), view="versions")
    for record in reversed(direction.get("messages") or []):
        if isinstance(record, dict) and record.get("role") == "user":
            yield from _fields(record, ("content", "档案聊天用户原话"))


def _patterns(query: str, clues: list[str]) -> list[re.Pattern[str]]:
    if len(clues) > MAX_CLUES:
        raise ValueError(f"最多提供 {MAX_CLUES} 条附加线索。")
    patterns = {}
    for clue in (query, *clues):
        if len(clue) > MAX_CLUE_LENGTH:
            raise ValueError(f"每条线索最多 {MAX_CLUE_LENGTH} 字。")
        words = clue.split()
        if not words:
            continue
        key = " ".join(words).casefold()
        if key not in patterns:
            patterns[key] = re.compile(r"\s+".join(map(re.escape, words)), re.IGNORECASE)
    return list(patterns.values())


def _hits(fields, patterns):
    hits = {}
    for index, pattern in enumerate(patterns):
        for field in fields:
            found = pattern.search(field.text)
            if found:
                hits[index] = (field, *found.span())
                break
    return hits


def _excerpts(hits, fallback, count):
    excerpts = []
    seen = set()
    for field, start, end in chain(hits.values(), ((field, 0, 0) for field in fallback)):
        if field.label in _NAMES:
            continue
        padding = max(0, (_EXCERPT_LENGTH - (end - start)) // 2)
        start = max(0, min(start - padding, len(field.text) - _EXCERPT_LENGTH))
        fragment = field.text[start:start + _EXCERPT_LENGTH]
        if fragment not in seen:
            excerpts.append({"source": field.label, "text": fragment})
            seen.add(fragment)
        if len(excerpts) == count:
            break
    return excerpts


def _exact(fields, patterns, labels):
    return any(field.label in labels and pattern.fullmatch(field.text) for field in fields for pattern in patterns)


def catalog_match(entry: dict, needle: str) -> bool:
    return not needle or needle in f"{entry['name']} {entry['tagline']} {entry['dossier_id']}".casefold()


def _direction_matches(dossier, summary, branch_id, direction, patterns, url):
    dossier_id = summary["dossier_id"]
    branch_name = "主线" if branch_id == "main" else direction.get("branch_name") or branch_id
    identity = list(_fields(summary, ("dossier_id", "档案 ID"), ("name", "档名"), ("tagline", "档案简介")))
    branch = [_Field("方向 ID", branch_id), _Field("方向名", branch_name)]
    identity_hits = _hits(identity, patterns)
    branch_hits = _hits(branch, patterns)
    texts = list(_direction_fields(direction))
    context_hits = identity_hits | branch_hits | _hits(texts, patterns)
    key = {"dossierId": dossier_id, "dossierName": summary["name"], "branchId": branch_id, "branchName": branch_name}
    count = min(3, max(2, len(patterns)))
    updated = str(dossier.get("updated_at") or "")
    if len(context_hits) == len(patterns) and (
        branch_id == "main" or branch_hits or len(identity_hits) != len(patterns)
    ):
        rank = (_exact(identity + branch, patterns, {"档案 ID", "方向 ID"}),
                _exact(identity + branch, patterns, {"档名", "方向名"}), 0)
        view = next((field.view for field, _, _ in context_hits.values() if field.view), None)
        yield rank, updated, {**key, "kind": "direction", "viewURL": url(dossier_id, branch=branch_id, view=view),
                              "excerpts": _excerpts(context_hits, [*identity, *texts[:1]], count)}


def lookup_dossiers(dossiers, *, query: str, clues: list[str], status: str | None, limit: int, url) -> dict:
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"候选数须在 1 到 {MAX_LIMIT} 之间。")
    if status is not None and status not in PROPOSAL_STATUSES:
        raise ValueError("不支持的筛选状态。")
    patterns = _patterns(query, clues)
    needle = query.casefold().strip()
    catalog = []
    hits = []
    # 旧提案池已下线，若旧客户端传了提案状态筛选则优雅返回空命中而非崩溃。
    if status is not None:
        return {"dossiers": [], "matches": [], "matchCount": 0, "truncated": False}
    for dossier in dossiers:
        summary = dossier_summary(dossier)
        previous_count = len(hits)
        if patterns:
            directions = {"main": dossier, **(dossier.get("branches") or {})}
            for branch_id, direction in directions.items():
                hits.extend(_direction_matches(dossier, summary, branch_id, direction, patterns, url))
        if (not clues and catalog_match(summary, needle)) or len(hits) > previous_count:
            catalog.append({**summary, "viewURL": url(summary["dossier_id"])})

    catalog.sort(key=lambda entry: str(entry.get("updated_at") or ""), reverse=True)
    hits.sort(key=lambda hit: (hit[0], hit[1]), reverse=True)
    return {"dossiers": catalog[:limit], "matches": [item for _, _, item in hits[:limit]],
            "matchCount": len(hits), "truncated": len(hits) > limit}
