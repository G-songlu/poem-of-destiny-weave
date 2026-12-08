"""Fingerprint committed studio records across HTTP and MCP processes using file metadata."""

import hashlib
import os
import re
import stat


def _metadata(path):
    try:
        info = os.stat(path, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISREG(info.st_mode):
        yield path.name, info.st_mtime_ns, info.st_size


def _directory(path):
    # Only committed JSON records count; SQLite locks and transient atomic writes do not.
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                if not entry.name.endswith(".json"):
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    yield entry.name, info.st_mtime_ns, info.st_size
    except FileNotFoundError:
        return


def _fingerprint(sources):
    digest = hashlib.blake2s(digest_size=12)
    count = newest = size = 0
    for index, source in enumerate(sources):
        for name, modified, length in sorted(source):
            count += 1
            newest = max(newest, modified)
            size += length
            # A same-size edit to an older file can leave all three aggregates unchanged.
            digest.update(f"{index}/{name}\0{modified}/{length}\n".encode("utf-8"))
    digest.update(f"{count}/{newest}/{size}".encode("ascii"))
    return digest.hexdigest()


def _tavern_protocol_metadata(service):
    from src.core.safety import get_source_paths, load_config
    from src.core.worldbook_discovery import _bound_paths

    try:
        cfg = getattr(service.dossiers, "protocol_config", None) or load_config()
        paths = get_source_paths(cfg)
        files = {p for role in ("settings_file", "official_worldbook", "primary_dlc", "candlc_framework")
                 if (p := paths.get(role))}
        files.update(_bound_paths(cfg))
        for path in sorted(files):
            yield from _metadata(path)
    except (ValueError, KeyError, OSError):
        return


def sync_stamp(service, scopes=None, record_id=None):
    if record_id is not None and not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", record_id):
        raise ValueError("档案编号无效。")
    dossiers = service.dossiers.dossiers_dir
    root = dossiers.parent
    protagonists = service.protagonists_dir
    rehearsal = root / "rehearsal"
    # The paths match the stores' actual write destinations, including isolated installations.
    sources = {
        "dossiers": [_metadata(dossiers / f"{record_id}.json") if record_id else _directory(dossiers)],
        "protagonists": [
            _metadata(protagonists / f"{record_id}.json") if record_id else _directory(protagonists),
            _directory(service.opening_archive_dir),
        ],
        "preferences": [_metadata(service.preferences.path),
                        _metadata(root / "wo30_preferences.json"), _metadata(root / "wo36_motifs.json")],
        "condensed": [_directory(root / "condensed-arrangements")],
        "reading": [_directory(root / "reading-arrangements")],
        "expansions": [_directory(root / "expansions")],
        "submission_drafts": [_directory(root / "submission_drafts")],
        "era_legacy": [_directory(root / "era-legacy")],
        "lineage": [_metadata(root / "lineage_milestones.json"), _metadata(root / "inspiration_drawer.json")],
        "showcase": [_directory(service.showcase_cache), _metadata(root / "benchmark" / "pins.json"),
                     _metadata(service.report_blocks_path)],
        "rehearsal": [_directory(rehearsal), _directory(rehearsal / "sessions")],
    }
    names = sorted(sources if scopes is None else {name.strip() for name in scopes.split(",")})
    if any(name not in sources for name in names):
        raise ValueError("未知的命定织谱同步分区。")
    if {"preferences", "showcase"}.intersection(names):
        protocol = tuple(_tavern_protocol_metadata(service))
        for scope in ("preferences", "showcase"):
            sources[scope].append(protocol)
    stamps = {name: _fingerprint(sources[name]) for name in names}
    combined = "|".join(f"{name}={stamp}" for name, stamp in stamps.items())
    return {"scopes": stamps, "combined": hashlib.blake2s(combined.encode("ascii"), digest_size=12).hexdigest()}
