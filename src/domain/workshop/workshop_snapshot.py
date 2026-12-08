"""保存创作台实际见过的完整酒馆合集，供原件被替换后独立恢复。"""

import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from src.core.safety import assert_writable_path, filesystem_path, resolve_local_path, sha256_bytes


def original_archive(source: Path, destination: Path, name: str) -> Path:
    if not re.fullmatch(re.escape(source.stem) + r"-[0-9a-f]{64}\.zip", name):
        raise FileNotFoundError("找不到这份合集备份。")
    path = destination / name
    if path != resolve_local_path(path) or not filesystem_path(path).is_file():
        raise FileNotFoundError("找不到这份合集备份。")
    return path


def original_entries(source: Path, destination: Path, name: str) -> dict:
    path = original_archive(source, destination, name)
    try:
        with ZipFile(filesystem_path(path)) as bundle:
            raw = bundle.read(source.name)
    except (KeyError, BadZipFile) as exc:
        raise ValueError("这份合集备份无法读取。请重新检查工坊更新。") from exc
    if name != f"{source.stem}-{sha256_bytes(raw)}.zip":
        raise ValueError("备份内容发生变化。请重新检查工坊更新。")
    return json.loads(raw)["entries"]


def preserve_installed_book(source: Path, destination: Path) -> Path:
    raw = filesystem_path(source).read_bytes()
    value = json.loads(raw)
    entries = value.get("entries") if isinstance(value, dict) else None
    if not isinstance(entries, dict) or not entries or any(
        not isinstance(entry, dict) or str(entry.get("uid")) != uid for uid, entry in entries.items()
    ):
        raise ValueError("酒馆合集尚未写完整，未建立此版本的恢复副本。")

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
