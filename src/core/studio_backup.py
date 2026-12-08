"""备份创作台工作数据及可选程序，并在独立目录校验恢复。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from collections.abc import Collection
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory, TemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from src.core.db import backup_database
from src.core.safety import PROJECT_ROOT, assert_writable_path, filesystem_path, get_database_worldbook_path, get_source_paths, load_config, resolve_local_path

MANIFEST = "backup-manifest.json"
RESTORED_LAUNCHER = "打开恢复副本.bat"
SOURCE_ROLES = (
    "official_worldbook", "candlc_framework", "primary_dlc", "char_archive_book",
    "database_worldbook", "summary_worldbook", "primary_chat",
)
_CONFIG = (PurePosixPath("config") / "sources.toml").as_posix()
_DATABASES = ("data/index.sqlite", "data/history_archive/catalog.sqlite")
_WORK_FILES = (
    _CONFIG,
    _DATABASES[0],
    "data/reports/three_way_merge_report.json",
    "data/studio_preferences.json",
    "data/wo30_preferences.json",
    "data/wo36_motifs.json",
    "data/inspiration_drawer.json",
    "data/lineage_milestones.json",
    "data/report_block_library.json",
    "data/lan_remote_config.json",
)
_WORK_DIRS = (
    "data/dossiers",
    "data/patches",
    "data/snapshots",
    "data/history_archive",
    "dist",
    "data/protagonists",
    "data/expansions",
    "data/opening-archive",
    "data/era-legacy",
    "data/rehearsal",
    "data/submission_drafts",
    "data/reading-arrangements",
    "data/condensed-arrangements",
    "data/benchmark",
)
_PROGRAM_FILES = ("LICENSE", "README.md", "start_ui.bat", "启动命定织谱（无黑框）.vbs", "一键创建桌面快捷方式.bat",
                  "integrations/dsh/install.py", "integrations/dsh/dsh_profile.py", "integrations/dsh/README.md",
                  "integrations/dsh/attach_sidebar.py", "integrations/dsh/sidebar/package.json", "integrations/dsh/sidebar/index.js",
                  "integrations/dsh/sidebar/client.js", "integrations/dsh/sidebar/cordis.patch.yml",
                  "integrations/dsh/sidebar/README.md")
_PROGRAM_DIRS = ("src", "web", "node_helper", "tools", "skills")
_PROGRAM_REQUIRED = {"start_ui.bat", "src/__init__.py", "src/domain/dossier/dossier_store.py", "src/launcher.py",
                     "src/core/studio_runtime.py", "src/interface/http_server.py", "web/studio.html",
                     "node_helper/parse_ejs.mjs"}
_PROGRAM_REQUIRED_LEGACY_ALIASES = {
    "src/domain/dossier/dossier_store.py": "src/dossier_store.py",
    "src/core/studio_runtime.py": "src/studio_runtime.py",
    "src/interface/http_server.py": "src/web_server.py",
}
_PROGRAM_PREFIX = "program/"
_WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{group}{number}" for group in ("COM", "LPT") for number in "123456789¹²³"
}


class BackupChanged(RuntimeError):
    """读取副本期间有其他保存，需重新取得稳定状态。"""


def _stamp(path: Path) -> tuple | None:
    try:
        info = filesystem_path(path).stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"需要普通文件：{path}")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _is_transient(relative: PurePosixPath) -> bool:
    return (
        relative.name.startswith(".write-lock.sqlite3")
        or relative.name.endswith((".tmp", ".sqlite-wal", ".sqlite-shm", ".sqlite-journal"))
        or (relative.parts[:3] == ("data", "snapshots", "workshop-updates")
            and len(relative.parts) > 3 and relative.parts[3].startswith(("compare-", "package-")))
    )


def _work_directory(relative: str) -> bool:
    return any(relative == folder or relative.startswith(folder + "/") for folder in _WORK_DIRS)


def _safe_member_name(relative: str) -> bool:
    path = PurePosixPath(relative)
    return (
        path.as_posix() == relative and not path.is_absolute() and bool(path.parts)
        and all(not part.endswith((".", " ")) and part.split(".", 1)[0].rstrip().upper() not in _WINDOWS_DEVICES
                for part in path.parts)
        and not any(char in '<>:"\\|?*' or ord(char) < 32 for char in relative)
    )


def _valid_member(relative: str) -> bool:
    return (
        _safe_member_name(relative) and not _is_transient(PurePosixPath(relative))
        and (relative in _WORK_FILES or (relative not in _WORK_DIRS and _work_directory(relative)))
    )


def _program_transient(path: PurePosixPath, *, legacy=False) -> bool:
    return _is_transient(path) or path.suffix == ".pyc" or "__pycache__" in path.parts or ("node_modules" in path.parts and not legacy)


def _valid_program_member(relative: str, *, legacy=False) -> bool:
    path = PurePosixPath(relative)
    return (_safe_member_name(relative) and not _program_transient(path, legacy=legacy)
            and (relative in _PROGRAM_FILES or relative == "启动创作台（无黑框）.vbs" or (len(path.parts) > 1 and path.parts[0] in _PROGRAM_DIRS)))


def _inventory(workspace: Path, *, program: bool = False) -> dict[str, tuple]:
    files = {}
    transient = _program_transient if program else _is_transient
    valid_member = _valid_program_member if program else _valid_member

    def visit(path: Path) -> None:
        relative = path.relative_to(workspace).as_posix()
        if transient(PurePosixPath(relative)):
            return
        source = filesystem_path(path)
        if source.is_symlink() or resolve_local_path(path) != path:
            raise ValueError(f"无法备份指向其他位置的工作文件：{path}")
        if source.is_dir():
            for entry in source.iterdir():
                visit(path / entry.name)
        elif (stamp := _stamp(path)) is not None:
            if not valid_member(relative):
                raise ValueError(f"工作文件名无法写入备份：{relative}")
            files[relative] = stamp

    top_level = (*_PROGRAM_FILES, *_PROGRAM_DIRS) if program else (*_WORK_FILES, *_WORK_DIRS)
    for name in top_level:
        visit(workspace / name)
    if program:
        _check_program_files(files)
    return files


def _check_program_files(files: Collection[str]) -> None:
    present = set(files)
    missing_items = [
        req for req in sorted(_PROGRAM_REQUIRED)
        if req not in present and _PROGRAM_REQUIRED_LEGACY_ALIASES.get(req) not in present
    ]
    if missing_items:
        missing = "、".join(missing_items)
        raise ValueError(f"程序包缺少启动所需文件：{missing}")


def _sources(workspace: Path) -> dict[str, Path]:
    paths = get_source_paths(load_config(workspace / _CONFIG))
    if database_book := get_database_worldbook_path(paths):
        paths["database_worldbook"] = database_book
    return {role: paths[role] for role in SOURCE_ROLES if role in paths}


def _fingerprints(sources: dict[str, Path], stamps: dict[str, tuple | None]) -> dict:
    result = {}
    for role in SOURCE_ROLES:
        path, stamp = sources.get(role), stamps.get(role)
        if stamp is None:
            result[role] = {"status": "unavailable", "path": str(path) if path else None}
            continue
        with filesystem_path(path).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        result[role] = {"status": "recorded", "path": str(path), "size": stamp[2], "sha256": digest}
    return result


def _transfer(source, output=None) -> dict:
    digest = hashlib.sha256()
    size = 0
    while block := source.read(1024 * 1024):
        size += len(block)
        digest.update(block)
        if output is not None:
            output.write(block)
    return {"size": size, "sha256": digest.hexdigest()}


def _new_output(path: Path, workspace: Path) -> Path:
    path = assert_writable_path(path)
    for root in {PROJECT_ROOT, workspace}:
        if path.is_relative_to(root):
            relative = path.relative_to(root).as_posix()
            if (relative in (*_WORK_FILES, *_PROGRAM_FILES) or _work_directory(relative)
                    or relative.split("/", 1)[0] in _PROGRAM_DIRS):
                raise ValueError("请在现有工作目录之外选择备份或恢复的位置。")
    if filesystem_path(path).exists():
        raise FileExistsError(f"位置已存在，请选用新名称：{path}")
    filesystem_path(path.parent).mkdir(parents=True, exist_ok=True)
    return path


def create_backup(output: Path, *, workspace: Path = PROJECT_ROOT, with_program: bool = False) -> dict:
    """保存一个已核对的工作区副本。检测到同时写入时保留现有状态并请调用方重试。"""
    workspace = resolve_local_path(workspace)
    if workspace != PROJECT_ROOT:
        assert_writable_path(workspace)
    output = _new_output(output, workspace)
    files = _inventory(workspace)
    program = _inventory(workspace, program=True) if with_program else {}
    sources = _sources(workspace)
    source_stamps = {role: _stamp(path) for role, path in sources.items()}
    manifest = {"version": 2 if with_program else 1, "created_at": datetime.now(timezone.utc).isoformat(), "files": {}}
    if with_program:
        manifest["program"] = {}
    with TemporaryDirectory(dir=filesystem_path(output.parent), prefix=".backup-writing-") as scratch:
        scratch = assert_writable_path(Path(scratch))
        packed = filesystem_path(scratch / "backup.zip")
        with ExitStack() as stack:
            databases = {}
            for name in _DATABASES:
                if name in files:
                    uri = (workspace / name).as_uri() + "?mode=ro"
                    conn = stack.enter_context(closing(sqlite3.connect(uri, uri=True, timeout=8)))
                    databases[name] = (conn, conn.execute("PRAGMA data_version").fetchone()[0])

            manifest["sources"] = _fingerprints(sources, source_stamps)
            with packed.open("wb") as output_stream:
                with ZipFile(output_stream, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
                    for name in sorted(files):
                        path = workspace / name
                        if name in databases:
                            path = scratch / Path(name).name
                            backup_database(databases[name][0], path)
                        with filesystem_path(path).open("rb") as source, archive.open(name, "w", force_zip64=True) as target:
                            manifest["files"][name] = _transfer(source, target)
                    for name in sorted(program):
                        with filesystem_path(workspace / name).open("rb") as source, archive.open(_PROGRAM_PREFIX + name, "w", force_zip64=True) as target:
                            manifest["program"][name] = _transfer(source, target)
                    archive.writestr(MANIFEST, _manifest_json(manifest))
                output_stream.flush()
                os.fsync(output_stream.fileno())

            current_sources = {role: _stamp(path) for role, path in sources.items()}
            if (_inventory(workspace) != files or current_sources != source_stamps
                    or (with_program and _inventory(workspace, program=True) != program)
                    or any(conn.execute("PRAGMA data_version").fetchone()[0] != version
                           for conn, version in databases.values())):
                raise BackupChanged("备份期间有文件更新。等当前保存结束后，再创建一份备份。")

        verify_backup(packed)
        # 同卷原子发布；即使两个进程用了同一文件名也不覆盖已有副本。
        if os.name == "nt":
            packed.rename(filesystem_path(output))
        else:
            os.link(packed, output)
    return manifest


def _manifest_json(manifest: dict) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)


def _read_manifest(archive: ZipFile) -> dict:
    names = [item.filename for item in archive.infolist()]
    if MANIFEST not in names or len(names) != len({name.casefold() for name in names}):
        raise ValueError("备份清单缺失，或备份包含重名文件。")
    if any(item.is_dir() or stat.S_ISLNK(item.external_attr >> 16) for item in archive.infolist()):
        raise ValueError("备份中含有链接或额外目录记录。")
    manifest = json.loads(archive.read(MANIFEST))
    if (not isinstance(manifest, dict) or type(manifest.get("version")) is not int or manifest["version"] not in (1, 2)
            or not isinstance(manifest.get("files"), dict) or not isinstance(manifest.get("sources"), dict)
            or set(manifest["sources"]) not in (set(SOURCE_ROLES), set(SOURCE_ROLES) - {"database_worldbook"} | {"haewood_db"})):
        raise ValueError("无法识别这份命定织谱备份。")
    expected = {MANIFEST, *manifest["files"]}
    if manifest["version"] == 2:
        program = manifest.get("program")
        if not isinstance(program, dict) or any(not _valid_program_member(name, legacy=True) for name in program):
            raise ValueError("备份中含有不属于命定织谱程序的路径。")
        _check_program_files(program)
        expected.update(_PROGRAM_PREFIX + name for name in program)
    if set(names) != expected or _CONFIG not in manifest["files"]:
        raise ValueError("备份内容与清单不符。")
    if any(not _valid_member(name) for name in manifest["files"]):
        raise ValueError("备份中含有不属于命定织谱工作资料的路径。")
    return manifest


def _write_member(destination: Path, name: str, source) -> dict:
    path = filesystem_path(assert_writable_path(destination / name))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as target:
        actual = _transfer(source, target)
        target.flush()
        os.fsync(target.fileno())
    return actual


def _read_files(archive: ZipFile, files: dict, destination: Path | None = None, *, prefix: str = "") -> None:
    for name, expected in sorted(files.items()):
        with archive.open(prefix + name) as source:
            if destination is None:
                actual = _transfer(source)
            else:
                actual = _write_member(destination, name, source)
        if actual != expected:
            raise ValueError(f"文件指纹与备份清单不符：{name}")


def verify_backup(backup: Path) -> dict:
    with ZipFile(filesystem_path(backup)) as archive:
        manifest = _read_manifest(archive)
        _read_files(archive, manifest["files"])
        if manifest["version"] == 2:
            _read_files(archive, manifest["program"], prefix=_PROGRAM_PREFIX)
    return manifest


def _copy_current_program(destination: Path) -> None:
    files = _inventory(PROJECT_ROOT, program=True)
    for name in sorted(files):
        with filesystem_path(PROJECT_ROOT / name).open("rb") as source:
            _write_member(destination, name, source)
    if _inventory(PROJECT_ROOT, program=True) != files:
        raise BackupChanged("恢复期间当前程序有更新，请重新恢复到新目录。")


def _copy_release_program(archive_path: Path, sha256: str, destination: Path) -> None:
    with (
        filesystem_path(archive_path).open("rb") as source,
        TemporaryFile(dir=filesystem_path(destination.parent)) as snapshot,
    ):
        if _transfer(source, snapshot)["sha256"] != sha256.lower():
            raise ValueError("旧程序包的 SHA-256 与提供的指纹不符。")
        snapshot.seek(0)
        with ZipFile(snapshot) as archive:
            members = [item for item in archive.infolist() if not item.is_dir()]
            names = [item.filename for item in members]
            if len(names) != len({name.casefold() for name in names}) or any(
                    not _safe_member_name(item.filename) or stat.S_ISLNK(item.external_attr >> 16) for item in members):
                raise ValueError("旧程序包中含有重名文件、链接或无效路径。")
            program_files = [name for name in names if _valid_program_member(name, legacy=True)]
            _check_program_files(program_files)
            for name in sorted(program_files):
                with archive.open(name) as source:
                    _write_member(destination, name, source)


def _rebind_legacy_images(staging: Path, destination: Path, files: dict) -> dict:
    legacy_path = filesystem_path(staging / "src" / "dossier_store.py")
    canonical_path = filesystem_path(staging / "src/domain/dossier/dossier_store.py")
    if legacy_path.is_file():
        program = legacy_path.read_bytes()
        if b"src.domain.dossier" in program and canonical_path.is_file():
            program = canonical_path.read_bytes()
    elif canonical_path.is_file():
        program = canonical_path.read_bytes()
    else:
        program = b""
    if b"def _relocate_image_paths(" in program:
        return {}
    rebound = {}
    for name in files:
        source = PurePosixPath(name)
        if source.parent != PurePosixPath("data/dossiers") or source.suffix != ".json":
            continue
        path = filesystem_path(staging / name)
        try:
            dossier = json.loads(path.read_bytes())
        except (UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(dossier, dict) or dossier.get("dossier_id") != source.stem:
            continue
        image_root = source.parent / "assets" / source.stem
        changed = 0
        # 仅对历史旧备份中可能遗留的 raw_materials 图片路径做只读安全兼容，无该字段时静默跳过。
        branches = dossier.get("branches")
        directions = (dossier, *branches.values()) if isinstance(branches, dict) else (dossier,)
        for direction in directions:
            if not isinstance(direction, dict):
                continue
            materials = direction.get("raw_materials")
            if not isinstance(materials, list) or not materials:
                continue
            for material in materials:
                if not isinstance(material, dict):
                    continue
                original = material.get("image_path")
                if material.get("kind") != "image" or not isinstance(original, str) or not original.strip():
                    continue
                try:
                    original_path = PurePosixPath(original.replace("\\", "/"))
                    relative = (image_root / original_path.name).as_posix()
                    if original_path.parts[-3:-1] != ("assets", source.stem) or relative not in files:
                        continue
                    material["image_path"] = str(assert_writable_path(destination / relative))
                    changed += 1
                except (ValueError, TypeError, OSError):
                    continue
        if changed:
            content = json.dumps(dossier, ensure_ascii=False, indent=2).encode("utf-8")
            path.write_bytes(content)
            rebound[name] = {"images": changed, "source_sha256": files[name]["sha256"],
                             "restored_sha256": hashlib.sha256(content).hexdigest()}
    return rebound


def restore_backup(
    backup: Path, destination: Path, *, use_current_program: bool = False,
    program_archive: Path | None = None, program_sha256: str | None = None,
) -> dict:
    """验证该备份并组装可独立启动的副本。原工作区和已有恢复目录不覆盖。"""
    if program_archive is not None:
        if use_current_program or not program_sha256 or not re.fullmatch(r"[0-9a-fA-F]{64}", program_sha256):
            raise ValueError("选择旧程序包时请提供它记录好的 SHA-256。")
    elif program_sha256 is not None:
        raise ValueError("请同时提供对应的旧程序包。")
    destination = _new_output(destination, PROJECT_ROOT)
    with TemporaryDirectory(dir=filesystem_path(destination.parent), prefix=".restore-writing-") as scratch:
        scratch = assert_writable_path(Path(scratch))
        staging = scratch / "studio"
        on_disk = filesystem_path(staging)
        on_disk.mkdir()
        with ZipFile(filesystem_path(backup)) as archive:
            manifest = _read_manifest(archive)
            _read_files(archive, manifest["files"], staging)
            bundled_program = manifest["version"] == 2 and not use_current_program and program_archive is None
            if manifest["version"] == 2:
                _read_files(archive, manifest["program"], staging if bundled_program else None, prefix=_PROGRAM_PREFIX)
        if program_archive is not None:
            _copy_release_program(program_archive, program_sha256, staging)
        elif not bundled_program:
            _copy_current_program(staging)
        rebound = _rebind_legacy_images(staging, destination, manifest["files"])
        if rebound:
            (on_disk / "restore-receipt.json").write_text(_manifest_json({"rebound_dossier_images": rebound}), encoding="utf-8")
        (on_disk / RESTORED_LAUNCHER).write_bytes(b'@echo off\r\ncall "%~dp0start_ui.bat" %* --port 0\r\n')
        (on_disk / MANIFEST).write_text(_manifest_json(manifest), encoding="utf-8")
        target = filesystem_path(destination)
        if target.exists():
            raise FileExistsError(f"位置已存在，请选用新名称：{destination}")
        on_disk.rename(target)
    return manifest
