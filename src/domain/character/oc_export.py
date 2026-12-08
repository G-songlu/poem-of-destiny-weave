"""从玩家选定的完整条目交付可独立导入的世界书。"""

import json
import re
from pathlib import Path
from urllib.parse import urlencode

from src.domain.dossier.dossier_store import DossierConflict, _atomic_write
from src.domain.knowledge_base import full_entry_hash
from src.core.safety import assert_writable_path, entry_name, filesystem_path, sha256_bytes
from src.core.studio_runtime import studio_url


def oc_artifact(dist: Path, digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise FileNotFoundError("找不到这份独立世界书。")
    expected = dist / "independent-oc" / digest / "worldbook.json"
    path = assert_writable_path(expected)
    if path != expected:
        raise ValueError("请从命定织谱的导出目录下载。")
    return path


def download_name(entry: dict) -> str:
    title = entry_name(str(entry.get("comment") or "")) or f"条目 {entry['uid']}"
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title)[:65].rstrip(". ")
    return f"独立角色-{title}.json"


def export_oc(entry: dict, expected_hash: str, *, dist: Path, port: int) -> dict:
    from src.domain.character.independent_oc import build_independent_worldbook
    if not expected_hash or full_entry_hash(entry) != expected_hash:
        raise DossierConflict("所选条目的正文或工坊信息已变化，请重新核对后导出。")
    built = build_independent_worldbook(entry, all_workshop_fields=True, allow_title_mention=True)
    book = {"entries": built["entries"]}
    warnings = list(built.get("warnings") or [])
    raw = (json.dumps(book, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    digest = sha256_bytes(raw)
    path = oc_artifact(dist, digest)
    file = filesystem_path(path)
    if not file.is_file() or file.read_bytes() != raw:
        _atomic_write(path, raw)
    receipt = {
        "format": "independent_oc", "filename": download_name(entry), "uid": entry["uid"],
        "path": str(path), "sha256": digest, "sourceEntrySHA256": expected_hash,
        "downloadURL": studio_url(port) + "api/workshop-update/independent-oc?" + urlencode({"version": digest}),
    }
    if warnings:
        receipt["warnings"] = warnings
    return receipt
