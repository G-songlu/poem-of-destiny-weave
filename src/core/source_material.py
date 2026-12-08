"""Capture an exact worldbook entry as an independent dossier material."""

from __future__ import annotations

import re
from sys import maxsize

from src.domain.dossier.dossier_store import DossierConflict
from src.domain.knowledge_base import SOURCE_LABELS, inspect_local_reference
from src.core.safety import sha256_text


def capture_worldbook_material(ref_id: str, content_hash: str, *, combat_active: bool) -> dict:
    if not isinstance(ref_id, str):
        raise ValueError("请带上世界书条目的来源标识 sourceRef。")
    scope, anchor, uid = ref_id.rpartition(":uid:")
    role = scope.partition(":")[0]
    if (not anchor or not re.fullmatch(r"[a-zA-Z0-9_-]+", uid)
            or role not in SOURCE_LABELS or role == "primary_chat"):
        raise ValueError("请使用世界书条目的来源标识。")
    if role == "candlc_framework" and not combat_active:
        raise ValueError("先在当前方向开启战斗能力建档，并选择战斗阶段，再收录 canDLC 条目。")
    if not isinstance(content_hash, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", content_hash):
        raise ValueError("请带上查看条目时返回的整条原文 contentSHA256。")

    # Use the same source resolution as the reader, with its page window open to the whole entry.
    original = inspect_local_reference(ref_id, limit=maxsize)
    content = original["content"]
    checksum = sha256_text(content)
    if original["ref_id"] != ref_id or original["nextOffset"] is not None or original["contentSHA256"] != checksum:
        raise RuntimeError("未能读到完整的来源原文。")
    if checksum != content_hash.lower():
        raise DossierConflict("来源条目已经变化。请重新查看原文，再选择要收录的版本。")

    material = {
        "kind": "text", "title": original["title"],
        "source_type": "official_worldbook" if role == "official_worldbook" else "dlc_existing",
        "ref_id": original["ref_id"], "source_role": role, "source_uid": uid,
        "source_label": original["source_label"], "source_file": original["source_file"],
        "content": content, "content_sha256": checksum,
    }
    if provenance := original.get("provenance_status"):
        material["provenance_status"] = provenance
    for key in ("author", "authorEvidence", "profileAuthor"):
        if key in original:
            material[key] = original[key]
    return material
