"""保存创作台实际见过的完整酒馆合集，供原件被替换后独立恢复。"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from src.core.safety import assert_writable_path, filesystem_path, resolve_local_path, sha256_bytes


_ARCHIVE_NAME_RE = re.compile(r"^(.+)-([0-9a-f]{64})\.zip$")


def _parse_archive_name(name: str) -> tuple[str, str]:
    if not isinstance(name, str) or not name or Path(name).name != name or "/" in name or "\\" in name:
        raise FileNotFoundError("找不到这份合集备份。")
    match = _ARCHIVE_NAME_RE.fullmatch(name)
    if not match:
        raise FileNotFoundError("找不到这份合集备份。")
    stem, digest = match.group(1), match.group(2)
    if not stem.strip() or stem in {".", ".."} or any(ch in stem for ch in ':/\\<>"|?*\x00'):
        raise FileNotFoundError("找不到这份合集备份。")
    return stem, digest


def _normalize_entries_map(raw_entries: object) -> dict:
    if isinstance(raw_entries, dict):
        if not raw_entries or any(
            not isinstance(entry, dict) or str(entry.get("uid")) != uid for uid, entry in raw_entries.items()
        ):
            raise ValueError("酒馆合集尚未写完整，未建立此版本的恢复副本。")
        return raw_entries
    if isinstance(raw_entries, list) and raw_entries:
        normalized: dict = {}
        for item in raw_entries:
            if not isinstance(item, dict) or item.get("uid") is None or isinstance(item.get("uid"), bool):
                raise ValueError("酒馆合集尚未写完整，未建立此版本的恢复副本。")
            key = str(item["uid"])
            if key in normalized:
                raise ValueError("酒馆合集尚未写完整，未建立此版本的恢复副本。")
            normalized[key] = item
        return normalized
    raise ValueError("酒馆合集尚未写完整，未建立此版本的恢复副本。")


def original_archive(source: Path | None, destination: Path, name: str) -> Path:
    _parse_archive_name(name)
    path = destination / name
    if path != resolve_local_path(path) or not filesystem_path(path).is_file():
        raise FileNotFoundError("找不到这份合集备份。")
    return path


def original_entries(source: Path | None, destination: Path, name: str) -> dict:
    stem, expected_sha = _parse_archive_name(name)
    path = original_archive(source, destination, name)
    try:
        with ZipFile(filesystem_path(path)) as bundle:
            members = bundle.namelist()
            member = None
            preferred = [f"{stem}.json"]
            if source is not None and source.name not in preferred:
                preferred.append(source.name)
            for candidate in preferred:
                if candidate in members:
                    member = candidate
                    break
            if member is None:
                json_members = [m for m in members if m.lower().endswith(".json") and "/" not in m and "\\" not in m]
                if len(json_members) == 1:
                    member = json_members[0]
            if member is None:
                raise KeyError("missing json member")
            raw = bundle.read(member)
    except (KeyError, BadZipFile) as exc:
        raise ValueError("这份合集备份无法读取。请重新检查工坊更新。") from exc
    if sha256_bytes(raw) != expected_sha:
        raise ValueError("备份内容发生变化。请重新检查工坊更新。")
    parsed = json.loads(raw)
    return _normalize_entries_map(parsed.get("entries") if isinstance(parsed, dict) else None)


def preserve_installed_book(source: Path, destination: Path) -> Path:
    raw = filesystem_path(source).read_bytes()
    value = json.loads(raw)
    _normalize_entries_map(value.get("entries") if isinstance(value, dict) else None)

    archive = assert_writable_path(destination / f"{source.stem}-{sha256_bytes(raw)}.zip")
    archive_file = filesystem_path(archive)
    archive_file.parent.mkdir(parents=True, exist_ok=True)
    if archive_file.exists():
        try:
            with ZipFile(archive_file) as previous:
                if previous.read(source.name) == raw:
                    return archive
        except (BadZipFile, KeyError):
            pass
    with NamedTemporaryFile(dir=archive_file.parent, suffix=".tmp", delete=False) as temporary:
        pending = Path(temporary.name)
    try:
        with ZipFile(pending, "w", compression=ZIP_DEFLATED) as bundle:
            bundle.writestr(source.name, raw)
        with ZipFile(pending) as check:
            if check.read(source.name) != raw:
                raise OSError("合集恢复副本逐字核对失败。")
        os.replace(pending, archive_file)
    finally:
        pending.unlink(missing_ok=True)
    return archive
