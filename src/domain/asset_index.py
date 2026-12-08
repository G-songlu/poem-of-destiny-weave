"""Read-only discovery for the studio's installed books, working files and saves."""

import re
from dataclasses import dataclass
from pathlib import Path

from src.core.readonly_assets import file_info, read_json, regular_files
from src.core.safety import get_source_paths, load_config, sha256_text, source_role
from src.core.worldbook_discovery import (
    _configured_path, _live_root, chat_directories, discover_worldbooks, read_worldbook, worldbook_folder,
)


WORLDBOOK_ROLES = ("official_worldbook", "candlc_framework", "primary_dlc", "char_archive_book",
                   "database_worldbook", "summary_worldbook")


@dataclass(frozen=True)
class WorldbookAsset:
    role: str
    path: Path
    discovered: bool
    entries: tuple | None = None


def _source_path(config, paths, role):
    path = paths.get(role)
    if path is None:
        return None
    root = _live_root(config)
    spelling = (config.get("sources") or {}).get(role)
    if root and spelling:
        # get_source_paths resolves links. Keep the original path visible to
        # the safety checks, but honor a caller's explicit isolated replacement.
        configured = Path(root) / spelling
        if configured == path or configured.resolve() == path:
            return _configured_path(config, role)
    return Path(path)


def worldbooks(config, *, paths=None, roles=WORLDBOOK_ROLES, include_discovered=True,
               find_discovered=discover_worldbooks):
    """List configured sources in caller order and trusted discoveries in discovery order."""
    paths = get_source_paths(config) if paths is None else paths
    for role in dict.fromkeys(source_role(key, paths) for key in roles):
        path = _source_path(config, paths, role)
        if path is not None and file_info(path) is not None:
            yield WorldbookAsset(role, path, False)
    if include_discovered:
        for book in find_discovered(config):
            folder = worldbook_folder(config, book.role)
            yield WorldbookAsset(book.role, folder / book.filename, True, book.entries)


def service_source_paths(service, *, paths=None):
    """Use the studio's selected DLC when running against an isolated source."""
    if paths is None:
        config = getattr(getattr(service, "dossiers", None), "protocol_config", None)
        paths = get_source_paths(config or load_config())
    result = dict(paths)
    if service.source_dlc_path is not None:
        result["primary_dlc"] = service.source_dlc_path
    return result


def neighboring_worldbooks(paths):
    """The expansion matrix also compares standalone books next to its configured anthology."""
    if not isinstance(paths, dict):
        return ()
    folders, seen_folders = [], set()

    def add_folder(folder):
        if isinstance(folder, Path):
            try:
                resolved = folder.resolve()
            except OSError:
                return
            if resolved not in seen_folders and folder.is_dir():
                seen_folders.add(resolved)
                folders.append(folder)

    primary = paths.get("primary_dlc")
    if isinstance(primary, Path):
        add_folder(primary.parent)
    else:
        for role in ("official_worldbook", "candlc_framework", "char_archive_book",
                     "database_worldbook", "haewood_db", "summary_worldbook"):
            candidate = paths.get(role)
            if isinstance(candidate, Path) and candidate.suffix.lower() == ".json":
                add_folder(candidate.parent)
        live_root = paths.get("live_data_root")
        if isinstance(live_root, Path):
            add_folder(live_root / "worlds")

    if not folders:
        return ()
    excluded = set()
    for p in paths.values():
        if isinstance(p, Path):
            try:
                excluded.add(p.resolve())
            except OSError:
                pass
    found, seen_files = [], set()
    for folder in folders:
        for p in regular_files(folder, "*.json"):
            try:
                resolved = p.resolve()
            except OSError:
                continue
            if resolved not in excluded and resolved not in seen_files:
                seen_files.add(resolved)
                found.append(p)
    return tuple(found)


def worldbook_rows(path):
    data = read_worldbook(path)
    entries = data.get("entries") if isinstance(data, dict) else None
    if isinstance(entries, dict):
        return list(entries.values())
    if isinstance(entries, list):
        return entries
    raise ValueError("世界书缺少可读的条目列表。")


def dossier_files(directory):
    return regular_files(directory, "dos_*.json")


def iter_dossiers(*, dossiers_dir=None):
    # Use the store's normalizer for older dossiers, including all branch defaults.
    from src.domain.dossier.dossier_store import DOSSIERS_DIR, _default_guardrail_fields

    for path in dossier_files(dossiers_dir or DOSSIERS_DIR):
        try:
            record = read_json(path, encoding="utf-8")
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("dossier_id") == path.stem:
            _default_guardrail_fields(record)
            yield record


def protagonist_files(directory):
    return regular_files(directory, "pro_*.json")


def chat_files(directory):
    return tuple(path for folder in chat_directories(directory) for path in regular_files(folder, "*.jsonl"))


def chat_save_key(path: Path, chats_dir: Path) -> str:
    return path.name if path.parent == chats_dir else f"{path.parent.name}/{path.name}"


def chat_save_id(path: Path, chats_dir: Path) -> str:
    return "tavern-save-" + sha256_text(chat_save_key(path, chats_dir))[:12]


def expansion_files(directory):
    return regular_files(directory, "*.json")


def showcase_files(directory):
    return tuple(p for p in regular_files(directory, "*.json") if re.fullmatch(r"[a-f0-9]{64}", p.stem))


def inventory(config, *, data_root, paths=None, protagonists_dir=None, showcase_cache=None):
    """Enumerate a specific installation and studio data root without writing or opening chats."""
    paths = get_source_paths(config) if paths is None else paths
    root = Path(data_root)
    return {
        "worldbooks": tuple(worldbooks(config, paths=paths)),
        "dossiers": dossier_files(root / "dossiers"),
        "protagonists": protagonist_files(protagonists_dir or root / "protagonists"),
        "chats": chat_files(_source_path(config, paths, "chats_dir")),
        "expansions": expansion_files(root / "expansions"),
        "showcase_cache": showcase_files(showcase_cache or root / "cache" / "showcase"),
    }
