"""Stable reads and bounded, process-local caches for the asset inventory."""

import json
import os
import stat
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from threading import RLock

from src.core.safety import filesystem_path


_lock = RLock()


def unlinked_stat(path: Path):
    try:
        info = filesystem_path(path).lstat()
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    return info


def unlinked_directory(path: Path) -> bool:
    for part in (*reversed(path.parents), path):
        info = unlinked_stat(part)
        if info is None or not stat.S_ISDIR(info.st_mode):
            return False
    return True


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def file_info(path: Path):
    info = unlinked_stat(path) if unlinked_directory(path.parent) else None
    return info if info is not None and stat.S_ISREG(info.st_mode) else None


def _stable_bytes(path, signature):
    with filesystem_path(path).open("rb") as stream:
        info = file_info(path)
        if info is None or _stamp(info) != signature or _stamp(os.fstat(stream.fileno())) != signature:
            raise OSError(f"来源文件已变化：{path}")
        raw = stream.read()
        after = file_info(path)
        if (len(raw) != info.st_size or after is None or _stamp(after) != signature
                or _stamp(os.fstat(stream.fileno())) != signature):
            raise OSError(f"来源文件已变化：{path}")
    return raw


def _signature(path):
    info = file_info(path)
    if info is None:
        raise FileNotFoundError(f"找不到可安全读取的普通文件：{path}")
    return _stamp(info)


@lru_cache(maxsize=96)
def _cached_json(path, signature, encoding):
    raw = _stable_bytes(path, signature)
    return json.loads(raw.decode(encoding) if encoding else raw)


def read_json(path: Path, *, encoding=None):
    """Return a private copy, so callers may normalize or edit nested fields."""
    path = Path(path).absolute()
    with _lock:
        value = _cached_json(path, _signature(path), encoding)
    return deepcopy(value)


def read_bytes(path: Path) -> bytes:
    """Always reread content when the caller must authenticate its exact bytes."""
    path = Path(path).absolute()
    return _stable_bytes(path, _signature(path))


@lru_cache(maxsize=128)
def _names(directory: Path, signature):
    names = tuple(path.name for path in filesystem_path(directory).iterdir())
    after = unlinked_stat(directory) if unlinked_directory(directory) else None
    if after is None or _stamp(after) != signature:
        raise OSError(f"来源目录已变化：{directory}")
    return names


def directory_members(directory: Path) -> tuple[Path, ...]:
    """Cache names only. A caller must validate a candidate before opening it."""
    directory = Path(directory).absolute()
    if not unlinked_directory(directory):
        return ()
    info = unlinked_stat(directory)
    if info is None:
        return ()
    try:
        with _lock:
            names = _names(directory, _stamp(info))
    except OSError:
        return ()
    return tuple(directory / name for name in names)


def regular_files(directory: Path, pattern: str) -> tuple[Path, ...]:
    """Check file type even when the directory listing comes from cache."""
    files = []
    for path in directory_members(directory):
        if path.match(pattern):
            item = unlinked_stat(path)
            if item is not None and stat.S_ISREG(item.st_mode):
                files.append(path)
    return tuple(sorted(files))
