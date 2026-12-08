"""工坊来源按整本书核验。文件名、外层键和署名分别记证。"""

import json
import re
from collections import Counter

from src.core.safety import entry_name


NATIVE = "local_native"
DERIVED = "orphan_cloned_workshop_meta"
VERIFIED = "verified_workshop"
LABELS = {NATIVE: "无工坊标记的条目", DERIVED: "工坊标记待核", VERIFIED: "工坊条目"}
_MARKER = re.compile(r"<%#\s*poem-workshop-meta:v1-start\s*(\{[\s\S]*?\})\s*poem-workshop-meta:v1-end\s*%>")


def source_identity(label, provenance, confirmed_author, signature):
    label = LABELS.get(provenance, label)
    if confirmed_author and provenance == NATIVE:
        label = "本地自建条目"
    if confirmed_author and provenance == DERIVED:
        label = "本地派生条目"
    # A renamed copy may still carry its template author's signature.
    attributed = confirmed_author or (signature if provenance != DERIVED else None)
    info = {"source_label": label}
    if provenance:
        info["provenance_status"] = provenance
    if signature:
        info["profileAuthor"] = signature
    if attributed:
        info.update(author=attributed, authorEvidence="user_confirmed" if confirmed_author else "signed_profile")
    return info


def _markers(content):
    # Same delimited JSON comments consumed by the EJS indexer. No template evaluation.
    for match in _MARKER.finditer(content):
        try:
            item = json.loads(match[1])
        except (ValueError, RecursionError):
            item = {}
        yield item if isinstance(item, dict) else {}


def shared_workshop_keys(entries):
    """列出同一本书里共用外层项目和条目键的对象，供玩家在酒馆操作前辨认。"""
    groups = {}
    for row in entries:
        extra = row.get("extra")
        if not isinstance(extra, dict):
            continue
        project, key = extra.get("cw_project_id"), extra.get("cw_entry_key")
        if not all(isinstance(value, str) and value.strip() for value in (project, key)):
            continue
        identity = (project.strip(), key.strip())
        title = entry_name(str(row.get("comment") or "")) or "未命名条目"
        groups.setdefault(identity, []).append({"uid": row["uid"], "title": title})
    return [{"project": project, "key": key, "entries": rows}
            for (project, key), rows in groups.items() if len(rows) > 1]


def book_identities(entries, parsed=None):
    """Return status per entry UID, counting inner keys across this edition only."""
    claims = {}
    counts = Counter()
    for row in entries:
        uid = row["uid"]
        blocks = (parsed[int(uid)].get("workshop_metas", []) if parsed is not None
                  else list(_markers(str(row.get("content") or ""))))
        claims[uid] = blocks
        for block in blocks:
            key = block.get("cw_entry_key")
            if isinstance(key, str) and key:
                counts[key] += 1

    result = {}
    for row in entries:
        uid = row["uid"]
        extra = row.get("extra") if isinstance(row.get("extra"), dict) else {}
        blocks = claims[uid]
        project, key = extra.get("cw_project_id"), extra.get("cw_entry_key")
        if not (project or key or blocks):
            result[uid] = NATIVE
        elif (isinstance(project, str) and project and isinstance(key, str) and key and len(blocks) == 1
              and blocks[0].get("cw_entry_key") == key and blocks[0].get("cw_project_id", project) == project
              and counts[key] == 1):
            result[uid] = VERIFIED
        else:
            result[uid] = DERIVED
    return result
