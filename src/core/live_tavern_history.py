"""Read the directly configured Tavern chat directory without modifying it."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from src.core.safety import filesystem_path, load_config, resolve_local_path


LIVE_SOURCE_ID = re.compile(r"live-[0-9a-f]{24}")
_NAME_PARTS = re.compile(r"[\s._~()（）\[\]【】\-–—]+")
_NON_CHATS = {"bak", "backup", "backups", "tmp", "temp", "temporary", "staging", "备份", "临时"}
_NUMBERED_COPY = re.compile(r"(?:bak|backup|tmp|temp)\d+")
_ROW_FIELDS = ("mes", "is_user", "is_system", "send_date", "gen_finished", "edited_at")


@dataclass(frozen=True)
class LiveChat:
    id: str
    path: Path
    sha256: str
    identity: str
    rows: tuple[tuple[int, dict], ...]
    incomplete_tail: bool


def _validated_subpath(root: Path, relative: Path) -> Path | None:
    if relative.anchor or not relative.parts or ".." in relative.parts:
        return None
    directory = root
    for part in relative.parts:
        directory /= part
        info = filesystem_path(directory).lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return None
    return directory if resolve_local_path(directory) == directory else None


def configured_chat_dir() -> Path | None:
    try:
        config = load_config()
        tavern_cfg = config.get("tauritavern") or config.get("tavern") or {}
        root_value = tavern_cfg.get("live_data_root")
        if not root_value:
            return None
        root = resolve_local_path(root_value)
        sources = config.get("sources") or {}
        raw_chats_dir = sources.get("chats_dir")
        if raw_chats_dir:
            return _validated_subpath(root, Path(raw_chats_dir))
        from src.core.worldbook_discovery import discover_chats_dir

        discovered = discover_chats_dir(config)
        if discovered is None:
            return None
        try:
            relative = discovered.relative_to(Path(root_value).absolute())
        except ValueError:
            try:
                relative = resolve_local_path(discovered).relative_to(root)
            except ValueError:
                return None
        return _validated_subpath(root, relative)
    except (OSError, RuntimeError, KeyError, TypeError, ValueError):
        pass
    return None


def _chat_name(name: str) -> bool:
    value = name.casefold()
    if value.startswith((".", "~")) or not value.endswith(".jsonl"):
        return False
    stem = value.removesuffix(".jsonl")
    if stem.startswith(("备份", "临时文件")) or stem.endswith(("~", "备份", "临时")):
        return False
    return not any(part in _NON_CHATS or _NUMBERED_COPY.fullmatch(part) for part in _NAME_PARTS.split(stem))


def _signature(info: os.stat_result) -> tuple[int, int, int, int, int] | None:
    denied = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_TEMPORARY
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & denied:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _message_fields(row: dict) -> dict:
    message = {key: row[key] for key in _ROW_FIELDS if key in row}
    swipes, index = row.get("swipe_info"), row.get("swipe_id")
    if isinstance(swipes, list) and type(index) is int and 0 <= index < len(swipes):
        if isinstance(swipe := swipes[index], dict):
            message["swipe_id"] = 0
            message["swipe_info"] = [{key: swipe[key] for key in ("send_date", "gen_finished") if key in swipe}]
    return message


@lru_cache(maxsize=10)
def _read_chat(source_id: str, path: Path, expected: tuple[int, int, int, int, int]) -> LiveChat:
    rows, identity, incomplete = [], "", False
    checksum = hashlib.sha256()
    local = filesystem_path(path)
    if _signature(local.lstat()) != expected or resolve_local_path(path).parent != path.parent:
        raise OSError("Chat path changed before reading")
    # Where available, open without following links as well as checking the file identity.
    fd = os.open(local, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as stream:
        actual = _signature(os.fstat(stream.fileno()))
        # Windows can report different creation/change times for the path and the open handle.
        if actual is None or actual[:4] != expected[:4]:
            raise OSError("Chat file changed before reading")
        remaining = expected[2]
        number = 0
        while remaining > 0 and (line := stream.readline(remaining)):
            number += 1
            remaining -= len(line)
            checksum.update(line)
            if not line.strip():
                continue
            try:
                row = json.loads(line.decode("utf-8-sig" if number == 1 else "utf-8"))
            except (UnicodeError, ValueError, RecursionError):
                if remaining == 0:
                    incomplete = True
                continue
            if not isinstance(row, dict):
                continue
            if number == 1 and isinstance(row.get("chat_metadata"), dict):
                metadata = row["chat_metadata"]
                identity = json.dumps([metadata.get("integrity"), row.get("create_date")], ensure_ascii=True)
            if isinstance(row.get("mes"), str) and type(row.get("is_user")) is bool:
                rows.append((number, _message_fields(row)))
        if remaining or _signature(os.fstat(stream.fileno())) != actual or _signature(local.lstat()) != expected:
            raise OSError("Chat file changed while reading")
    return LiveChat(source_id, path, checksum.hexdigest(), identity, tuple(rows), incomplete)


def read_live_chats(directory: Path, source_id: str | None = None) -> list[LiveChat]:
    """Return stable reads of regular, direct JSONL files in this directory."""
    try:
        names = sorted(os.listdir(filesystem_path(directory)))
    except OSError:
        return []
    chats = []
    for name in names:
        if not _chat_name(name):
            continue
        path = directory / name
        identifier = "live-" + hashlib.sha256(os.fsencode(os.path.normcase(path))).hexdigest()[:24]
        if source_id is not None and identifier != source_id:
            continue
        for _ in range(2):
            try:
                signature = _signature(filesystem_path(path).lstat())
                if signature is not None:
                    chats.append(_read_chat(identifier, path, signature))
                break
            except OSError:
                continue
    return chats
