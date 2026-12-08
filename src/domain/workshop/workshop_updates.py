"""基于本机已安装工坊内容的更新检查和兼容包生成。酒馆与原补丁只读取。"""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import RLock
from time import monotonic, sleep
from typing import Any
from zipfile import BadZipFile, ZipFile

if os.name == "nt":
    import msvcrt
else:
    import fcntl

from src.domain.asset_index import iter_dossiers
from src.domain.dossier.dossier_store import _record_version, draft_dossier, load_dossier, save_dossier
from src.domain.dossier.dossier_worldbook import build_entry as build_dossier_entry
from src.domain.workshop.compiler import compile_compatible_dlc
from src.domain.character.independent_oc import build_independent_worldbook
from src.domain.knowledge_base import pinyin_initial
from src.domain.workshop.merger import (
    ALLOWED_RESOLUTIONS,
    _build_verified_map,
    compare_dossier_three_way,
    entry_changes,
    prepare_merge_patch,
    rebase_merge_patch,
    three_way_compare,
)
from src.domain.workshop.patches import ALLOWED_META_FIELDS, list_patches
from src.core.safety import (
    assert_writable_path,
    character_author,
    entry_name,
    filesystem_path,
    get_source_paths,
    is_protected_oc,
    load_config,
    safe_write_json,
    safe_write_text,
    sha256_text,
)
from src.core.scanner import extract_character_name, invoke_node_ejs_parser
from src.protocol.workshop_identity import DERIVED, NATIVE, VERIFIED, book_identities, shared_workshop_keys
from src.domain.workshop.workshop_snapshot import original_entries, preserve_installed_book

NEEDS_CHOICE = {"CONFLICT_PAUSE", "BLOCK_COLLISION", "RETIRE_DELETED"}
EXCLUDED = {"take_theirs", "defer", "absorbed", "withdrawn"}
LOCAL_CHOICES = {
    "local_revision": {"use_current", "keep_previous"},
    "unverified_missing": {"keep_previous", "archive_only"},
}
OVERLAY_THRESHOLD = 8
_SAFE_BOOK_KEY_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_SAFE_ARTIFACT_ID_RE = re.compile(r"^[0-9a-f]{16,64}$")
_WS_PREFIX_RE = re.compile(r"^(?:\[WS\])+", re.I)


def book_key_for_path(path: Path) -> str:
    return f"book_{sha256_text(path.name.lower())[:12]}"


def recommend_delivery_mode(modifications: list[dict[str, Any]]) -> dict[str, Any]:
    """根据涉及的第三方书本数与魔改条目数给出方式 A / 方式 B 交付建议。"""
    items = [m for m in (modifications or []) if isinstance(m, dict)]
    modified_count = len(items)
    books = {str(m.get("bookKey") or m.get("book_key") or "primary_dlc") for m in items}
    book_count = len(books)
    if book_count == 1 and modified_count > OVERLAY_THRESHOLD:
        return {
            "recommended": "compat_b",
            "modeLabel": "方式 B · 整本兼容版 DLC",
            "reason": (
                f"当前全部 {modified_count} 项魔改都集中在同一本第三方世界书内（超过 {OVERLAY_THRESHOLD} 条），"
                "推荐使用方式 B 生成整本兼容版 DLC 替换导入，无需在酒馆里逐条停用旧条目。"
            ),
            "modifiedCount": modified_count,
            "bookCount": book_count,
            "threshold": OVERLAY_THRESHOLD,
        }
    if book_count >= 2:
        reason = (
            f"当前魔改横跨 {book_count} 本独立第三方世界书（共 {modified_count} 条），"
            "推荐使用方式 A 生成独立去标覆盖包，一次挂在各本原书之上，不受各书各自升级影响。"
        )
    elif modified_count == 0:
        reason = "当前暂无需要打包的第三方魔改条目；少量改动时默认推荐使用方式 A（独立去标覆盖包）。"
    else:
        reason = (
            f"当前共有 {modified_count} 条第三方魔改（不超过 {OVERLAY_THRESHOLD} 条），"
            "推荐使用方式 A 生成独立去标覆盖包；作者更新原书时零冲突，只需保持原书对应旧条停用即可。"
        )
    return {
        "recommended": "overlay_a",
        "modeLabel": "方式 A · 独立去标覆盖包",
        "reason": reason,
        "modifiedCount": modified_count,
        "bookCount": book_count,
        "threshold": OVERLAY_THRESHOLD,
    }


class UpdateChanged(ValueError):
    """检查使用的文件或本地改动已发生变化。"""


def _digest(value) -> str:
    return sha256_text(json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True))


def _patch_origin(patch: dict) -> str:
    return _digest([patch["target"], patch["operation"]])


def _book(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("这份文件读不成完整的 DLC 世界书。确认工坊更新已完成，或重新选择完整文件。")
    entries = value.get("entries")
    if isinstance(entries, list):
        if not entries:
            raise ValueError("这份文件读不成完整的 DLC 世界书。确认工坊更新已完成，或重新选择完整文件。")
        normalized: dict[str, dict] = {}
        for item in entries:
            if not isinstance(item, dict) or item.get("uid") is None or isinstance(item.get("uid"), bool):
                raise ValueError("这份文件读不成完整的 DLC 世界书。确认工坊更新已完成，或重新选择完整文件。")
            uid_str = str(item["uid"])
            if uid_str in normalized:
                raise ValueError("这份文件读不成完整的 DLC 世界书。确认工坊更新已完成，或重新选择完整文件。")
            normalized[uid_str] = item
        return {**value, "entries": normalized}
    if not isinstance(entries, dict) or not entries or any(
        not isinstance(entry, dict) or str(entry.get("uid")) != key
        for key, entry in entries.items()
    ):
        raise ValueError("这份文件读不成完整的 DLC 世界书。确认工坊更新已完成，或重新选择完整文件。")
    return value


def _norm_entry_title(entry: dict) -> str:
    return entry_name(str(entry.get("comment") or entry.get("name") or "")).strip().casefold()


def _entry_ws_key(entry: dict) -> str | None:
    extra = entry.get("extra")
    if isinstance(extra, dict):
        key = extra.get("cw_entry_key")
        if isinstance(key, str) and key.strip():
            return key.strip()
    return None


def _standalone_file_changes(before_entries: dict, after_entries: dict) -> list[dict[str, Any]]:
    """手动上传单作者包（replace_installed=False）精准匹配：优先 cw_entry_key，其次规范化标题，绝不把未包含条目误报删除。"""
    before_by_key: dict[str, list[dict]] = {}
    before_by_title: dict[str, list[dict]] = {}
    for entry in before_entries.values():
        if not isinstance(entry, dict):
            continue
        if ws_key := _entry_ws_key(entry):
            before_by_key.setdefault(ws_key, []).append(entry)
        if title := _norm_entry_title(entry):
            before_by_title.setdefault(title, []).append(entry)

    changes: list[dict[str, Any]] = []
    for new in after_entries.values():
        if not isinstance(new, dict):
            continue
        old = None
        ws_key = _entry_ws_key(new)
        if ws_key and len(before_by_key.get(ws_key, [])) == 1:
            old = before_by_key[ws_key][0]
        else:
            title_norm = _norm_entry_title(new)
            if title_norm and len(before_by_title.get(title_norm, [])) == 1:
                old = before_by_title[title_norm][0]

        extra = new.get("extra") if isinstance(new.get("extra"), dict) else {}
        project = extra.get("cw_project_name_display") or "工坊条目"
        title = new.get("comment") or "未命名条目"
        if old is None:
            changes.append({
                "title": title,
                "project": project,
                "change": "added",
                "before_uid": None,
                "after_uid": new.get("uid"),
            })
        else:
            old_cmp = {k: v for k, v in old.items() if k != "uid"}
            new_cmp = {k: v for k, v in new.items() if k != "uid"}
            if old_cmp != new_cmp:
                changes.append({
                    "title": title,
                    "project": project,
                    "change": "updated",
                    "before_uid": old.get("uid"),
                    "after_uid": new.get("uid"),
                })
    return sorted(changes, key=lambda item: (item["project"], item["title"], item["change"]))


def _clean_entry_for_overlay(raw_entry: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """净室剥离工坊标记与 [WS] 前缀，用于方式 A 独立覆盖包。"""
    warnings: list[str] = []
    try:
        res = build_independent_worldbook(raw_entry, all_workshop_fields=True, allow_title_mention=True)
        cleaned = deepcopy(next(iter(res["entries"].values())))
        warnings.extend(res.get("warnings") or [])
    except ValueError as exc:
        cleaned = deepcopy(raw_entry)
        content = str(cleaned.get("content") or "")
        cleaned["content"] = re.sub(
            r"<%#\s*poem-workshop-meta:v1-start[\s\S]*?poem-workshop-meta:v1-end\s*%>(?:\r?\n){0,2}",
            "",
            content,
        )
        warnings.append(f"条目「{raw_entry.get('comment') or raw_entry.get('uid')}」采用宽松去标模式：{exc}")

    for container in (cleaned, cleaned.get("extra"), cleaned.get("extensions")):
        if isinstance(container, dict):
            for key in tuple(container):
                if key.startswith("cw_") or key == "fate_project_name":
                    del container[key]
    for field in ("comment", "name"):
        if isinstance(cleaned.get(field), str):
            val = cleaned[field]
            val = _WS_PREFIX_RE.sub("", val).strip()
            if val.startswith("[DLC]["):
                val = val[len("[DLC]") :]
            cleaned[field] = val
    return cleaned, warnings


def _entry_provenance(entries: dict) -> tuple[dict, dict]:
    parsed = invoke_node_ejs_parser(list(entries.values()))
    return parsed, book_identities(entries.values(), parsed)


def _entry_name(entry: dict, parsed: dict) -> str:
    comment, content = str(entry.get("comment") or ""), str(entry.get("content") or "")
    return extract_character_name(comment, parsed, content) or entry_name(comment)


def _confirmed_oc(entry: dict, config: dict) -> bool:
    return bool(character_author("primary_dlc", entry["uid"], str(entry.get("comment") or ""), config))


def _protected_local_entries(book: dict, config: dict) -> dict:
    entries = book["entries"]
    parsed, identities = _entry_provenance(entries)
    protected = {}
    for uid, entry in entries.items():
        identity = identities[entry["uid"]]
        confirmed = _confirmed_oc(entry, config)
        if identity == VERIFIED and not confirmed:
            continue
        name = _entry_name(entry, parsed[int(uid)])
        row = {"project_id": "LOCAL_NATIVE" if identity == NATIVE else "LOCAL_ORPHAN",
               "comment": entry.get("comment"), "character_name": name}
        locked = is_protected_oc(row, config)[0]
        if confirmed or locked or identity == DERIVED:
            protected[uid] = {"entry": entry, "name": name,
                              "basis": "confirmed" if confirmed else "protected" if locked else "unverified"}
    return protected


def _collection_id(book: dict, checkpoint: dict) -> str:
    return _digest([book, checkpoint.get("retained_local")])


def _protection_id(config: dict) -> str:
    return _digest([config.get("protected_oc"), config.get("character_authorship")])


def _carried_local(state: dict) -> dict:
    choices = state.get("local_choices", {})
    return {uid: item["before"] for uid, item in state.get("local_retention", {}).items()
            if item["status"] == "missing" or choices.get(uid) == "keep_previous"}


def _replace_local(pending: Path, target: Path) -> None:
    deadline = monotonic() + 0.5
    while True:
        try:
            os.replace(filesystem_path(pending), filesystem_path(target))
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 33} or monotonic() >= deadline:
                raise
            sleep(0.02)


@contextmanager
def _cross_process_lock(lock_path: Path, timeout: float = 10.0):
    """跨进程排他文件锁（Windows msvcrt.locking / POSIX fcntl.flock），防止 HTTP 与 MCP 并发写冲突。"""
    resolved = filesystem_path(assert_writable_path(lock_path))
    resolved.parent.mkdir(parents=True, exist_ok=True)
    handle = resolved.open("a+b")
    locked = False
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        deadline = monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if monotonic() >= deadline:
                    raise TimeoutError("另一个命定织谱窗口正在写入工坊检查数据，请稍后重试。")
                sleep(0.02)
        yield
    finally:
        if locked:
            try:
                handle.seek(0)
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def _write_local(path: Path, content: dict) -> None:
    path = assert_writable_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as stream:
        pending = Path(stream.name)
        try:
            json.dump(content, stream, ensure_ascii=False)
            stream.close()
            _replace_local(pending, path)
        finally:
            stream.close()
            pending.unlink(missing_ok=True)


class WorkshopUpdates:
    def __init__(
        self,
        live: Path | None,
        patches: Path | None = None,
        root: Path | None = None,
        output: Path | None = None,
        *,
        patches_dir: Path | None = None,
        dist: Path | None = None,
        initial_snapshot: Path | None = None,
        dossiers_dir: Path | None = None,
        extra_books: dict[str, Path] | None = None,
        discover_books: bool = False,
    ) -> None:
        resolved_patches = patches if patches is not None else patches_dir
        resolved_output = output if output is not None else dist
        if resolved_patches is None or root is None or resolved_output is None:
            raise TypeError("WorkshopUpdates requires patches/patches_dir, root, and output/dist paths.")
        self.live = Path(live) if live is not None else None
        self.patches = resolved_patches
        self.root = assert_writable_path(root)
        self.output = assert_writable_path(resolved_output)
        self.dist = self.output
        self.initial_snapshot = initial_snapshot
        self.dossiers_dir = Path(dossiers_dir) if dossiers_dir is not None else None
        self.extra_books: dict[str, Path] = {k: Path(v) for k, v in (extra_books or {}).items()}
        self.discover_books = bool(discover_books)
        self.lock = RLock()
        self._process_lock_depth = 0

    @staticmethod
    def recommend_delivery_mode(modifications: list[dict[str, Any]]) -> dict[str, Any]:
        return recommend_delivery_mode(modifications)

    def _monitored_books(self) -> dict[str, dict[str, Any]]:
        books: dict[str, dict[str, Any]] = {}
        seen_paths: set[str] = set()

        def _norm_p(p: Path) -> str:
            try:
                return os.path.normcase(str(filesystem_path(p).resolve()))
            except OSError:
                return os.path.normcase(str(p))

        def _register(key: str, path: Path, role: str, *, is_primary: bool = False) -> None:
            norm = _norm_p(path)
            if norm in seen_paths:
                return
            safe_key = key if _SAFE_BOOK_KEY_RE.fullmatch(key) else book_key_for_path(path)
            if safe_key in books:
                return
            seen_paths.add(norm)
            books[safe_key] = {
                "bookKey": safe_key,
                "role": role,
                "path": path,
                "bookName": path.stem,
                "filename": path.name,
                "isPrimary": is_primary or safe_key == "primary_dlc",
            }

        if self.live is not None:
            _register("primary_dlc", self.live, "primary_dlc", is_primary=True)

        if self.discover_books:
            try:
                from src.core.worldbook_discovery import (
                    _attached_role,
                    _bound_paths,
                    attached_content_paths,
                    discover_official_worldbook_path,
                    discover_worldbooks,
                    worldbook_folder,
                )

                config = load_config()
                sources = get_source_paths(config)
                excluded_norms: set[str] = set()
                for ex_role in ("official_worldbook", "char_archive_book", "database_worldbook", "haewood_db", "summary_worldbook"):
                    ex_path = sources.get(ex_role)
                    if ex_path is not None:
                        excluded_norms.add(_norm_p(Path(ex_path)))
                disc_official = discover_official_worldbook_path(config)
                if disc_official is not None:
                    excluded_norms.add(_norm_p(disc_official))

                if "primary_dlc" not in books and sources.get("primary_dlc") is not None:
                    p_primary = Path(sources["primary_dlc"])
                    if _norm_p(p_primary) not in excluded_norms:
                        _register("primary_dlc", p_primary, "primary_dlc", is_primary=True)

                candlc_path = sources.get("candlc_framework")
                if candlc_path is not None:
                    p_candlc = Path(candlc_path)
                    if _norm_p(p_candlc) not in excluded_norms and filesystem_path(p_candlc).is_file():
                        _register(book_key_for_path(p_candlc), p_candlc, "candlc_framework")

                for p_bound in _bound_paths(config):
                    if _norm_p(p_bound) in excluded_norms:
                        continue
                    role = _attached_role(p_bound, config)
                    if role == "official_worldbook":
                        continue
                    if role == "primary_dlc" and "primary_dlc" not in books:
                        _register("primary_dlc", p_bound, "primary_dlc", is_primary=True)
                    elif filesystem_path(p_bound).is_file():
                        _register(book_key_for_path(p_bound), p_bound, role)

                for p_content in attached_content_paths(config):
                    if _norm_p(p_content) in excluded_norms:
                        continue
                    role = _attached_role(p_content, config)
                    if role != "official_worldbook" and filesystem_path(p_content).is_file():
                        _register(book_key_for_path(p_content), p_content, role)

                for discovered in discover_worldbooks(config, roles=("bound_worldbook", "candlc_framework")):
                    folder = worldbook_folder(config, discovered.role)
                    cand = folder / discovered.filename
                    if _norm_p(cand) in excluded_norms:
                        continue
                    if filesystem_path(cand).is_file():
                        _register(book_key_for_path(cand), cand, discovered.role)
            except (OSError, ValueError, KeyError):
                pass

        for raw_key, raw_path in self.extra_books.items():
            role = "primary_dlc" if raw_key == "primary_dlc" else "bound_worldbook"
            _register(str(raw_key), Path(raw_path), role, is_primary=(raw_key == "primary_dlc"))

        return books

    def _book_dir(self, book_key: str) -> Path:
        if book_key == "primary_dlc":
            return self.root
        if not _SAFE_BOOK_KEY_RE.fullmatch(book_key):
            raise ValueError(f"无效的世界书标识: {book_key}")
        return assert_writable_path(self.root / "books" / book_key)

    def _book_baseline_path(self, book_key: str) -> Path:
        return self._book_dir(book_key) / "baseline.json"

    def _book_originals_dir(self, book_key: str) -> Path:
        return self._book_dir(book_key) / "originals"

    @staticmethod
    def _read_book_file(path: Path) -> dict:
        try:
            return _book(json.loads(filesystem_path(path).read_bytes()))
        except FileNotFoundError as exc:
            raise ValueError("暂时找不到酒馆里安装的 DLC。确认工坊已安装好，再检查一次。") from exc
        except (json.JSONDecodeError, UnicodeError) as exc:
            raise ValueError("酒馆的 DLC 文件暂时读不完整。等工坊更新完成后再检查。") from exc

    def _read_live(self) -> dict:
        if self.live is None:
            raise ValueError("暂时找不到酒馆里安装的 DLC。确认工坊已安装好，再检查一次。")
        return self._read_book_file(self.live)

    def _preserve_live(self) -> tuple[dict, str]:
        if self.live is None:
            raise ValueError("暂时找不到酒馆里安装的 DLC。确认工坊已安装好，再检查一次。")
        try:
            archive = preserve_installed_book(self.live, self.root / "originals")
            with ZipFile(filesystem_path(archive)) as snapshot:
                return _book(json.loads(snapshot.read(self.live.name))), archive.name
        except FileNotFoundError as exc:
            raise ValueError("暂时找不到酒馆的 DLC 或恢复副本。请确认现装文件并重新检查。") from exc
        except (json.JSONDecodeError, UnicodeError) as exc:
            raise ValueError("酒馆的 DLC 文件暂时读不完整。等工坊更新完成后再检查。") from exc
        except (OSError, BadZipFile, KeyError) as exc:
            raise ValueError("现装合集的恢复副本保存失败。请重新检查。") from exc

    def _preserve_book(self, book_key: str, path: Path) -> tuple[dict, str | None]:
        originals_dir = self._book_originals_dir(book_key)
        archive = preserve_installed_book(path, originals_dir)
        with ZipFile(filesystem_path(archive)) as snapshot:
            return _book(json.loads(snapshot.read(path.name))), archive.name

    def _book_baseline(self, book_key: str, path: Path | None, current: dict | None = None) -> tuple[dict | None, bool]:
        bpath = self._book_baseline_path(book_key)
        if bpath.exists():
            return _book(json.loads(bpath.read_text(encoding="utf-8"))), False
        if book_key == "primary_dlc" and self.initial_snapshot and self.initial_snapshot.is_file():
            snapshot = _book(json.loads(self.initial_snapshot.read_text(encoding="utf-8-sig")))
            _write_local(bpath, snapshot)
            return snapshot, False
        if current is not None:
            _write_local(bpath, current)
            return current, True
        if path is not None and filesystem_path(path).is_file():
            book = self._read_book_file(path)
            _write_local(bpath, book)
            return book, True
        return None, False

    def _baseline(self, current: dict | None = None) -> tuple[dict, bool]:
        path = self.root / "baseline.json"
        if path.exists():
            return _book(json.loads(path.read_text(encoding="utf-8"))), False
        if self.initial_snapshot and self.initial_snapshot.is_file():
            snapshot = _book(json.loads(self.initial_snapshot.read_text(encoding="utf-8-sig")))
            _write_local(path, snapshot)
            return snapshot, False
        book = current if current is not None else self._read_live()
        _write_local(path, book)
        return book, True

    def remember_baseline(self) -> None:
        """在已有扫描快照被覆盖前，独立保留所有受监控世界书的检查底本与恢复副本。"""
        with self._exclusive():
            if self.live is not None and not (self.root / "baseline.json").exists():
                self._baseline()
            for book_key, info in self._monitored_books().items():
                path = info["path"]
                if not filesystem_path(path).is_file():
                    continue
                try:
                    current, _ = self._preserve_book(book_key, path)
                    if not self._book_baseline_path(book_key).exists():
                        self._book_baseline(book_key, path, current)
                except (OSError, ValueError, BadZipFile):
                    continue

    @contextmanager
    def _exclusive(self):
        """线程可重入锁 + 跨进程文件锁组合临界区。"""
        with self.lock:
            if self._process_lock_depth > 0:
                self._process_lock_depth += 1
                try:
                    yield
                finally:
                    self._process_lock_depth -= 1
                return
            with _cross_process_lock(self.root / ".workshop.lock"):
                self._process_lock_depth = 1
                try:
                    yield
                finally:
                    self._process_lock_depth = 0

    def _review_path(self, source: str) -> Path:
        if source not in {"workshop", "file"}:
            raise ValueError("请选择工坊或手动文件。")
        return self.root / f"{source}.json"

    def _loaded(self, source: str) -> dict | None:
        path = self._review_path(source)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def _approved(self) -> list[dict]:
        return list_patches(self.patches, status="approved")

    def _public(self, state: dict) -> dict:
        out = {key: state[key] for key in (
            "id", "source", "status", "checks", "changes", "choices", "file_ready", "original_backup", "shared_workshop_keys",
        ) if key in state}
        if "shared_workshop_keys" in out:
            out["shared_workshop_keys"] = [
                {**group, "entries": [{**row, "initial": pinyin_initial(row["title"])} for row in group["entries"]]}
                for group in out["shared_workshop_keys"]
            ]
        out["replace_installed"] = state.get("replace_installed", False)
        entries = state.get("candidate", {}).get("entries", {})
        choices = state.get("local_choices", {})
        out["protected_local"] = [
            {"uid": uid, "title": item["before"]["entry"].get("comment") or "未命名条目", "status": item["status"],
             "basis": item["before"]["basis"], "resolution": choices.get(uid), "new_origin": item.get("new_origin"),
             "new_title": (entries.get(uid) or {}).get("comment"), "comparison_index": index}
            for index, (uid, item) in enumerate(state.get("local_retention", {}).items(), start=len(state["changes"]))
        ]
        out["choices"] = {key: choice["resolution"] for key, choice in state.get("choices", {}).items()}
        out["custom_texts"] = {key: choice.get("custom_text") for key, choice in state.get("choices", {}).items()
                               if choice["resolution"] == "custom_merge"}
        withdrawn = state.get("withdrawn", {})
        out["withdrawn"] = [patch_id for patch_id, item in state.get("inputs", {}).items()
                            if withdrawn.get(patch_id) == item["origin"]]
        if out.get("file_ready"):
            out["file_ready"] = self._bundle(state["source"], state.get("bundle_key", state["id"])).is_file()
        return out

    def read(self, source: str = "workshop") -> dict:
        with self.lock:
            state = self._loaded(source)
            if not state or (source == "workshop" and "shared_workshop_keys" not in state):
                return {"source": source, "status": "unchecked"}
            return self._public(state)

    def shared_clean(self, project: str, key: str, uid: str | None = None) -> dict:
        """Export new entries from the checked recovery snapshot without modifying the collection."""
        with self.lock:
            state = self._loaded("workshop") or {}
            backup = state.get("original_backup")
            group = next((group for group in state.get("shared_workshop_keys", [])
                          if (group["project"], group["key"]) == (project, key)), None)
            if not backup or group is None:
                raise FileNotFoundError("上次检查未找到这组共用工坊标记。请重新检查现装合集。")
            selected = [str(entry["uid"]) for entry in group["entries"] if uid is None or str(entry["uid"]) == str(uid)]
            if not selected:
                raise FileNotFoundError("这条记录不属于所选的共用标记组。")
            source = original_entries(self.live, self.root / "originals", backup)
            clean = {}
            warnings: list[str] = []
            for identity in selected:
                entry = source.get(identity)
                if entry is None:
                    raise ValueError("备份缺少所选条目。请重新检查工坊更新。")
                try:
                    res = build_independent_worldbook(entry, all_workshop_fields=True, allow_title_mention=True)
                    clean.update(res["entries"])
                    warnings.extend(res.get("warnings") or [])
                except ValueError as exc:
                    raise ValueError(f"条目 {identity} 无法去标。{exc}") from exc
            payload: dict[str, Any] = {"entries": clean}
            if warnings:
                payload["warnings"] = warnings
            return payload

    @staticmethod
    def _resolution(state: dict, item: dict) -> str | None:
        patch_id = item["patch_id"]
        if state["withdrawn"].get(patch_id) == state["inputs"][patch_id]["origin"]:
            return "withdrawn"
        if patch_id in state["choices"]:
            return state["choices"][patch_id]["resolution"]
        if item["action"] in NEEDS_CHOICE:
            return None
        return {"CARRY_FORWARD": "keep_ours", "SUPERSEDED_BY_AUTHOR": "absorbed"}.get(item["action"], "take_theirs")

    def _save_review(self, state: dict, applied: dict | None = None) -> None:
        if state["source"] == "workshop" and state["status"] == "checked":
            resolutions = {item["patch_id"]: self._resolution(state, item) for item in state["checks"]}
            local_retention = state["local_retention"]
            if applied is not None or (not local_retention and all(r in EXCLUDED for r in resolutions.values())):
                ledger = dict(state.get("checkpoint", {}).get("patches", {}))
                for patch_id, resolution in resolutions.items():
                    if resolution == "withdrawn":
                        continue
                    item = state["inputs"][patch_id]
                    effective = (applied or {}).get(patch_id, item["patch"])
                    ledger[patch_id] = {"origin": item["origin"], "patch": effective, "resolution": resolution}
                state["checkpoint"] = {"book": state["candidate"], "patches": ledger,
                                       "retained_local": _carried_local(state)}
        _write_local(self._review_path(state["source"]), state)

    def _local_retention(self, base: dict, candidate: dict, checkpoint: dict, config: dict) -> dict:
        protected = {}
        if "book" in checkpoint and "retained_local" not in checkpoint and (self.root / "baseline.json").is_file():
            # Reviews from older versions could advance past missing local entries.
            established, _ = self._baseline()
            if established != base:
                protected.update(_protected_local_entries(established, config))
        protected.update(_protected_local_entries(base, config))
        protected.update(checkpoint.get("retained_local", {}))
        entries = candidate["entries"]
        retention = {}
        changed = {}
        for uid, old in protected.items():
            if uid not in entries:
                status = "unverified_missing" if old["basis"] == "unverified" else "missing"
                retention[uid] = {"before": old, "status": status}
            elif _digest(entries[uid]) != _digest(old["entry"]):
                changed[uid] = old
        if changed:
            parsed, identities = _entry_provenance(entries)
            for uid, old in changed.items():
                new = entries[uid]
                origin = identities[new["uid"]]
                same_confirmed_marker = (old["basis"] == "confirmed" and _confirmed_oc(new, config)
                    and self._workshop_marker(old["entry"]) == self._workshop_marker(new))
                local_revision = ((origin != VERIFIED or same_confirmed_marker) and old["name"]
                                  and old["name"] == _entry_name(new, parsed[int(uid)]))
                retention[uid] = {"before": old, "status": "local_revision" if local_revision else "collision",
                                  "new_origin": origin, "new_fingerprint": _digest(new)}
        return retention

    @staticmethod
    def _workshop_marker(entry: dict) -> tuple:
        extra = entry.get("extra") if isinstance(entry.get("extra"), dict) else {}
        return extra.get("cw_project_id"), extra.get("cw_entry_key")

    def check(self, uploaded: dict | None = None, *, replace_installed: bool = False) -> dict:
        with self._exclusive():
            if not isinstance(replace_installed, bool):
                raise ValueError("请选择这份文件的更新范围。")
            source = "workshop" if uploaded is None else "file"
            replace_installed = source == "workshop" or replace_installed
            current, original_backup = self._preserve_live() if source == "workshop" else (_book(uploaded), None)
            previous = self._loaded(source) or {}
            previous_workshop = previous if source == "workshop" else self._loaded("workshop") or {}
            checkpoint = previous_workshop.get("checkpoint", {})
            if "book" in checkpoint:
                baseline, first_time = checkpoint["book"], False
            else:
                baseline, first_time = self._baseline(current if source == "workshop" else None)
            patches = self._approved()
            current_id, patch_id = _digest(current), _digest(patches)
            same_edition = previous.get("current_id") == current_id
            same_scope = previous.get("replace_installed", source == "workshop") == replace_installed
            collection_id = _collection_id(baseline, checkpoint) if source == "file" and replace_installed else None
            same_collection = previous.get("collection_id") == collection_id
            config = load_config() if replace_installed else {}
            protection_id = _protection_id(config)
            if (same_edition and same_scope and same_collection and previous.get("protection_id") == protection_id
                    and previous["patch_id"] == patch_id and "inputs" in previous
                    and (source != "workshop" or "shared_workshop_keys" in previous)
                    and (previous["status"] != "recorded" or not patches)):
                if original_backup and previous.get("original_backup") != original_backup:
                    previous["original_backup"] = original_backup
                    _write_local(self._review_path(source), previous)
                return self._public(previous)
            recheck = same_edition and same_scope and same_collection and previous["status"] == "checked"
            compare_from = previous.get("comparison_base") if recheck else None
            if compare_from is None:
                compare_from = baseline
            local_retention = (self._local_retention(compare_from, current, checkpoint, config)
                               if replace_installed and (current != compare_from or checkpoint) else {})
            state = {
                "id": _digest([source, current_id, patch_id, _digest(compare_from), replace_installed, collection_id, local_retention]),
                "source": source, "current_id": current_id, "patch_id": patch_id,
                "choices": {}, "changes": [], "checks": [], "file_ready": False,
                "inputs": {}, "withdrawn": previous.get("withdrawn", {}),
                "replace_installed": replace_installed, "protection_id": protection_id,
                "collection_id": collection_id, "local_retention": local_retention, "local_choices": {},
            }
            if original_backup:
                state["original_backup"] = original_backup
                state["shared_workshop_keys"] = shared_workshop_keys(current["entries"].values())
            if same_scope and same_collection:
                earlier_retention = previous.get("local_retention", {})
                state["local_choices"] = {uid: choice for uid, choice in previous.get("local_choices", {}).items()
                                          if uid in local_retention and local_retention[uid] == earlier_retention.get(uid)}
            if source == "workshop" and checkpoint:
                state["checkpoint"] = checkpoint
            if source == "workshop" and current == baseline and not local_retention and not recheck and (first_time or not patches):
                state["status"] = "recorded" if first_time else "unchanged"
            else:
                state.update(candidate=current, comparison_base=compare_from)
                ledger = checkpoint.get("patches", {})
                earlier = previous.get("inputs", {}) if recheck else {}
                for raw in patches:
                    key, origin = raw["patch_id"], _patch_origin(raw)
                    item = earlier.get(key, {})
                    if item.get("origin") != origin:
                        item = ledger.get(key, {})
                    if item.get("origin") != origin:
                        item = {"origin": origin, "patch": prepare_merge_patch(raw, compare_from)}
                    state["inputs"][key] = item
                with TemporaryDirectory(dir=self.root, prefix="compare-") as scratch:
                    scratch = Path(scratch)
                    old = safe_write_json(scratch / "old.json", compare_from)
                    new = safe_write_json(scratch / "new.json", current)
                    report = three_way_compare(base_dlc_path=old, theirs_dlc_path=new,
                        selected_patches=[item["patch"] for item in state["inputs"].values()], report_out=scratch / "report.json")
                if source == "workshop" and not report["verified_workshop_entries"]:
                    state["status"] = "unrecognized"
                else:
                    if source == "workshop":
                        changes = report["workshop_changes"]
                    elif replace_installed:
                        changes = entry_changes(compare_from["entries"], current["entries"])
                    else:
                        changes = _standalone_file_changes(compare_from["entries"], current["entries"])
                    old_checks = {item["patch_id"]: item for item in previous["checks"]} if recheck else {}
                    for item in report["patch_decisions"]:
                        key = item["patch_id"]
                        prior = state["inputs"][key].get("resolution")
                        if prior in {"take_theirs", "absorbed"}:
                            item.update(action="USE_AUTHOR" if prior == "take_theirs" else "SUPERSEDED_BY_AUTHOR",
                                        reason="已选择使用作者版。" if prior == "take_theirs" else "此前作者版已吸收这项改动。")
                        elif prior == "defer" and item["action"] == "CARRY_FORWARD":
                            item.update(action="CONFLICT_PAUSE", reason="已找到此前暂存改法在新版中的位置。")
                        if key in previous.get("choices", {}) and old_checks.get(key) == item:
                            state["choices"][key] = previous["choices"][key]
                    state.update(status="checked", changes=changes, checks=report["patch_decisions"])
            self._save_review(state)
            return self._public(state)

    def entry_comparison(self, source: str, review_id: str, index: int) -> dict:
        with self.lock:
            state = self._loaded(source)
            if not state or state["id"] != review_id or index < 0:
                raise FileNotFoundError("这次检查的条目已更新，请重新打开检查结果。")
            changes = state["changes"]
            if index < len(changes):
                before_book = state.get("comparison_base")
                if before_book is None:
                    raise ValueError("这份早期检查没有留下更新前的完整快照。")
                change = changes[index]
                before = before_book["entries"].get(str(change["before_uid"]))
                after = state["candidate"]["entries"].get(str(change["after_uid"]))
            else:
                local = list(state.get("local_retention", {}).items())
                if index - len(changes) >= len(local):
                    raise FileNotFoundError("这次检查的条目已更新，请重新打开检查结果。")
                uid, item = local[index - len(changes)]
                before, after = item["before"]["entry"], state["candidate"]["entries"].get(uid)
                change = {"title": before.get("comment") or "未命名条目",
                          "change": "removed" if after is None else "updated"}
            before_fields, after_fields = before or {}, after or {}
            first = (*ALLOWED_META_FIELDS, "content")
            rest = sorted((before_fields.keys() | after_fields.keys()) - set(first))
            fields = [
                {"key": key, "before": before_fields.get(key), "after": after_fields.get(key)}
                for key in (*first, *rest)
                if _digest(before_fields.get(key)) != _digest(after_fields.get(key))
            ]
            result = {"title": change["title"], "change": change["change"], "fields": fields}
            if index >= len(changes):
                result.update(before_entry=before, after_entry=after)
            return result

    def _confirmed_input(self, source: str, review_id: str) -> tuple[dict, list[dict]]:
        state = self._loaded(source)
        if not state or state["id"] != review_id or state["status"] != "checked":
            raise UpdateChanged("这次检查已过期，请重新检查更新。")
        patches = self._approved()
        if _digest(patches) != state["patch_id"]:
            raise UpdateChanged("你的本地改动有变化。请重新检查，再选这次的处理方式。")
        if source == "workshop" and "replace_installed" not in state:
            raise UpdateChanged("请重新检查，核对整本更新中要保留的本地条目。")
        if source == "workshop" and _digest(self._read_live()) != state["current_id"]:
            raise UpdateChanged("酒馆又收到了更新。请重新检查，核对新一版的内容。")
        if state.get("replace_installed"):
            if state["protection_id"] != _protection_id(load_config()):
                raise UpdateChanged("本地条目的保护规则有变化。请重新检查。")
            if source == "file":
                checkpoint = (self._loaded("workshop") or {}).get("checkpoint", {})
                baseline = checkpoint.get("book") or self._baseline()[0]
                if state["collection_id"] != _collection_id(baseline, checkpoint):
                    raise UpdateChanged("当前合集的确认版本有变化。请重新检查这份整本文件。")
        return state, patches

    def choose(self, source: str, review_id: str, patch_id: str, resolution: str, custom_text: str | None) -> dict:
        with self._exclusive():
            state, _ = self._confirmed_input(source, review_id)
            if "inputs" not in state:
                raise UpdateChanged("请重新检查这份更新，再保存选择。")
            item = next((item for item in state["checks"] if item["patch_id"] == patch_id), None)
            if not item or item["action"] not in NEEDS_CHOICE:
                raise ValueError("这项改动暂无需要选择的冲突。")
            if resolution not in (*ALLOWED_RESOLUTIONS, "defer"):
                raise ValueError("请选择一个已有的合并方式。")
            review_input = state["inputs"][patch_id]
            effective = review_input["patch"]
            if resolution not in EXCLUDED:
                if item["action"] != "CONFLICT_PAUSE" or item.get("can_keep") is False:
                    raise ValueError("新版对应位置尚未确认，可以先把本地改法暂存待处理。")
                effective = rebase_merge_patch(effective, resolution, _build_verified_map(state["candidate"]), custom_text=custom_text)
            choice = {"resolution": resolution, "custom_text": custom_text if resolution == "custom_merge" else None}
            if state["choices"].get(patch_id) == choice:
                return self._public(state)
            state["choices"][patch_id] = choice
            if source == "workshop":
                ledger = state.setdefault("checkpoint", {}).setdefault("patches", {})
                ledger[patch_id] = {"origin": review_input["origin"], "patch": effective, "resolution": resolution}
            state["file_ready"] = False
            self._save_review(state)
            return self._public(state)

    def choose_local(self, source: str, review_id: str, uid: str, resolution: str) -> dict:
        with self._exclusive():
            state, _ = self._confirmed_input(source, review_id)
            uid = str(uid)
            item = state.get("local_retention", {}).get(uid, {})
            available = LOCAL_CHOICES.get(item.get("status"), ())
            if not isinstance(resolution, str) or resolution not in available:
                raise ValueError("请按此条目显示的方式核对和保留原稿。")
            choices = state["local_choices"]
            if choices.get(uid) != resolution:
                choices[uid] = resolution
                state["file_ready"] = False
                self._save_review(state)
            return self._public(state)

    def toggle_patch(self, source: str, review_id: str, patch_id: str, enabled: bool) -> dict:
        with self._exclusive():
            state, _ = self._confirmed_input(source, review_id)
            if not isinstance(enabled, bool):
                raise ValueError("请选择撤回或恢复这项改法。")
            item = next((item for item in state["checks"] if item["patch_id"] == patch_id), None)
            if not item or "inputs" not in state:
                raise UpdateChanged("这项本地改动已变化，请重新检查。")
            current = self._resolution(state, item)
            if enabled == (current != "withdrawn"):
                return self._public(state)
            if enabled:
                state["withdrawn"].pop(patch_id, None)
            else:
                if current is None or current in EXCLUDED:
                    raise ValueError("这项改法当前未合入兼容包。")
                state["withdrawn"][patch_id] = state["inputs"][patch_id]["origin"]
            state["id"] = _digest([state["id"], patch_id, enabled])
            state["file_ready"] = False
            self._save_review(state)
            return self._public(state)

    def _bundle(self, source: str, review_id: str) -> Path:
        self._review_path(source)
        if len(review_id) != 64 or any(c not in "0123456789abcdef" for c in review_id):
            raise ValueError("找不到这次生成的文件。")
        return assert_writable_path(self.output / review_id / "mingding-workshop-compat.json")

    def generate(self, source: str, review_id: str) -> dict:
        with self._exclusive():
            state, _ = self._confirmed_input(source, review_id)
            if "inputs" not in state:
                raise UpdateChanged("请重新检查这份更新，再生成兼容包。")
            if self._public(state)["file_ready"]:
                return self._public(state)
            local_retention = state.get("local_retention", {})
            if any(item["status"] == "collision" for item in local_retention.values()):
                raise ValueError("有受保护的本地条目与新版使用同一编号。请核对两份原文，再使用编号无冲突的版本检查。")
            local_choices = state.get("local_choices", {})
            if any(item["status"] in LOCAL_CHOICES and uid not in local_choices for uid, item in local_retention.items()):
                raise ValueError("请先核对并选择如何保留待处理的本地条目。")
            resolutions = {item["patch_id"]: self._resolution(state, item) for item in state["checks"]}
            if None in resolutions.values():
                raise ValueError("先选好需要处理的改动，再生成兼容包。")
            if not local_retention and all(resolution in EXCLUDED for resolution in resolutions.values()):
                raise ValueError("这次没有本地改动需要打包，可以直接使用新版。")

            indexed = _build_verified_map(state["candidate"])
            retained = {uid: item["entry"] for uid, item in _carried_local(state).items()}
            compatible = {**state["candidate"], "entries": {**state["candidate"]["entries"], **retained}}
            occupied = {int(uid) for uid in retained}
            applied = {}
            bundle_key = _digest([review_id, state["choices"], local_choices])
            out = self._bundle(source, bundle_key)
            out.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=self.root, prefix="package-") as scratch:
                scratch = Path(scratch)
                book = safe_write_json(scratch / "new.json", compatible)
                patch_dir = scratch / "patches"
                for i, (patch_id, resolution) in enumerate(resolutions.items()):
                    if resolution in EXCLUDED:
                        continue
                    pick = state["choices"].get(patch_id, {})
                    updated = rebase_merge_patch(state["inputs"][patch_id]["patch"], resolution,
                        indexed, custom_text=pick.get("custom_text"), reserved_uids=occupied)
                    target_uid = int(updated["target"]["source_uid"])
                    if updated["operation"].get("mode") == "entry_create":
                        occupied.add(target_uid)
                    elif str(target_uid) in retained:
                        raise ValueError(f"本地条目 UID {target_uid} 选了旧稿，但有补丁以新版为底。请撤回该补丁或沿用新版。")
                    applied[patch_id] = updated
                    safe_write_json(patch_dir / f"{i:04d}.json", updated)
                staged = scratch / out.name
                manifest = compile_compatible_dlc(source_dlc_path=book, patches_dir=patch_dir, output_path=staged, require_all_patches=True)
                self._confirmed_input(source, review_id)
                manifest.update(source_dlc=source, source_fingerprint=state["current_id"], output_dlc=str(out))
                if local_retention:
                    evidence = out.with_suffix(".local-entries.json")
                    _write_local(evidence, {"entries": [{"uid": uid, "basis": item["before"]["basis"],
                        "decision": local_choices.get(uid, "keep_previous"), "before": item["before"]["entry"],
                        "candidate": state["candidate"]["entries"].get(uid)} for uid, item in local_retention.items()]})
                    manifest["local_entry_review"] = evidence.name
                if retained:
                    manifest["retained_local_entries"] = [{"uid": uid, "title": entry.get("comment"), "sha256": _digest(entry)}
                                                          for uid, entry in retained.items()]
                    diff = staged.with_suffix(".diff.txt")
                    restores = "".join(f"保留受保护的本地条目 UID {uid}（{entry.get('comment') or '未命名条目'}）\n"
                                       for uid, entry in retained.items())
                    safe_write_text(diff, restores + (diff.read_text(encoding="utf-8") if applied else ""))
                _write_local(out.with_suffix(".manifest.json"), manifest)
                os.replace(staged.with_suffix(".diff.txt"), out.with_suffix(".diff.txt"))
                os.replace(staged, out)
            state["bundle_key"] = bundle_key
            state["file_ready"] = True
            self._save_review(state, applied)
            return self._public(state)

    def download(self, source: str, review_id: str) -> Path:
        with self.lock:
            state = self._loaded(source)
            if not state or state["id"] != review_id or not state["file_ready"]:
                raise FileNotFoundError("这次检查还没有生成可下载的兼容包。")
            self._confirmed_input(source, review_id)
            out = self._bundle(source, state.get("bundle_key", review_id))
            if not out.is_file():
                raise FileNotFoundError("兼容包文件已移走，请重新生成。")
            return out

    # ==================== WO-70: 多书监控 · 档案三方合并 · A/B 双轨交付 · 旧手改收编 ====================

    @staticmethod
    def _find_entry_in_book(
        book: dict | None,
        *,
        cw_entry_key: str | None = None,
        uid: int | str | None = None,
        title: str | None = None,
    ) -> dict[str, Any] | None:
        if not isinstance(book, dict):
            return None
        entries = book.get("entries")
        if not isinstance(entries, dict):
            return None
        if cw_entry_key:
            key_matches = [e for e in entries.values() if isinstance(e, dict) and _entry_ws_key(e) == cw_entry_key]
            if len(key_matches) == 1:
                return key_matches[0]
        if uid is not None and str(uid) in entries:
            cand = entries[str(uid)]
            if isinstance(cand, dict):
                return cand
        if title:
            norm = entry_name(str(title)).strip().casefold()
            if norm:
                title_matches = [e for e in entries.values() if isinstance(e, dict) and _norm_entry_title(e) == norm]
                if len(title_matches) == 1:
                    return title_matches[0]
        return None

    def _resolve_binding_book_key(self, binding: dict[str, Any], books: dict[str, dict[str, Any]]) -> str | None:
        role = str(binding.get("role") or "").strip()
        if role == "official_worldbook":
            return None
        explicit = str(binding.get("book_key") or "").strip()
        if explicit and explicit in books:
            return explicit
        filename = str(binding.get("filename") or "").strip()
        if filename:
            for bk, info in books.items():
                if info["filename"].casefold() == filename.casefold():
                    return bk
        if role == "primary_dlc" and "primary_dlc" in books:
            return "primary_dlc"
        if binding.get("workshop") and "primary_dlc" in books:
            return "primary_dlc"
        if role in {"primary_dlc", "bound_worldbook", "candlc_framework"} or binding.get("workshop"):
            if explicit and _SAFE_BOOK_KEY_RE.fullmatch(explicit):
                return explicit
            if role == "primary_dlc":
                return "primary_dlc"
            if filename:
                return book_key_for_path(Path(filename))
        return None

    def _load_book_pair(self, book_key: str, info: dict[str, Any] | None, *, preserve: bool = False) -> tuple[dict | None, dict | None]:
        path = info["path"] if info else None
        current = None
        if path is not None and filesystem_path(path).is_file():
            try:
                if preserve:
                    current, _ = self._preserve_book(book_key, path)
                else:
                    current = self._read_book_file(path)
            except (OSError, ValueError, BadZipFile):
                current = None
        baseline = None
        bpath = self._book_baseline_path(book_key)
        if bpath.is_file():
            try:
                baseline = _book(json.loads(bpath.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                baseline = None
        elif preserve and current is not None:
            baseline, _ = self._book_baseline(book_key, path, current)
        return current, baseline

    def _dossier_local_entry_and_content(self, dossier: dict[str, Any], direction: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        try:
            entry = build_dossier_entry(dossier, direction, None, dossiers_dir=self.dossiers_dir)
        except Exception:
            entry = None
        if isinstance(entry, dict) and isinstance(entry.get("content"), str):
            return entry, entry["content"]
        formal = str(direction.get("formal_markdown") or "")
        return entry, formal

    def _evaluate_all_modifications(
        self,
        books: dict[str, dict[str, Any]],
        book_cache: dict[str, tuple[dict | None, dict | None]],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []

        # 1. 扫描 dossiers_dir 下全部归属第三方世界书的档案方向（main + branches）
        if self.dossiers_dir is not None and filesystem_path(self.dossiers_dir).exists():
            for dossier in iter_dossiers(dossiers_dir=self.dossiers_dir):
                did = str(dossier.get("dossier_id") or "")
                if not did:
                    continue
                directions: list[tuple[str, dict[str, Any]]] = [("main", dossier)]
                branches = dossier.get("branches")
                if isinstance(branches, dict):
                    for bid, bdir in branches.items():
                        if isinstance(bdir, dict):
                            directions.append((str(bid), bdir))

                for branch_id, direction in directions:
                    binding = direction.get("tavern_binding")
                    if not isinstance(binding, dict):
                        continue
                    bk = self._resolve_binding_book_key(binding, books)
                    if bk is None:
                        continue
                    info = books.get(bk)
                    book_name = info["bookName"] if info else (Path(str(binding.get("filename") or bk)).stem)
                    current_book, baseline_book = book_cache.get(bk, (None, None))

                    base_binding_entry = binding.get("base_entry") if isinstance(binding.get("base_entry"), dict) else None
                    fields_meta = binding.get("fields") if isinstance(binding.get("fields"), dict) else {}
                    cw_key = _entry_ws_key(base_binding_entry or {}) or _entry_ws_key(fields_meta)
                    bound_uid = binding.get("uid")
                    bound_title = str(binding.get("title") or fields_meta.get("comment") or dossier.get("name") or "")

                    remote_entry = self._find_entry_in_book(current_book, cw_entry_key=cw_key, uid=bound_uid, title=bound_title)
                    remote_content = str(remote_entry.get("content") or "") if isinstance(remote_entry, dict) else None

                    # 底本优先级：tavern_binding.base_entry -> 对应书基线快照 -> 回退当前绑定条目
                    has_base_snapshot = False
                    base_entry: dict[str, Any] | None = None
                    if base_binding_entry is not None and isinstance(base_binding_entry.get("content"), str):
                        base_entry = base_binding_entry
                        has_base_snapshot = True
                    else:
                        snap_entry = self._find_entry_in_book(baseline_book, cw_entry_key=cw_key, uid=bound_uid, title=bound_title)
                        if snap_entry is not None and isinstance(snap_entry.get("content"), str):
                            base_entry = snap_entry
                            has_base_snapshot = True
                        elif remote_entry is not None:
                            base_entry = remote_entry
                            has_base_snapshot = False

                    base_content = str(base_entry.get("content") or "") if isinstance(base_entry, dict) else None
                    local_entry, local_content = self._dossier_local_entry_and_content(dossier, direction)
                    effective_uid = (remote_entry or base_entry or {}).get("uid", bound_uid)
                    uid_int = int(effective_uid) if str(effective_uid).isdigit() else 0

                    cmp = compare_dossier_three_way(
                        base_content=base_content,
                        local_content=local_content,
                        remote_content=remote_content,
                        uid=uid_int,
                        has_base_snapshot=has_base_snapshot,
                    )
                    status = cmp["status"]
                    merged_content = cmp["mergedContent"]
                    reason = cmp["reason"]
                    # 若为刚收编的旧手改条目且底本与本地版确有差异，在作者尚未更新前标记为 CLEAN（可直接导出覆写包）
                    if (
                        status == "UNCHANGED"
                        and binding.get("adopted_manual_edit")
                        and has_base_snapshot
                        and base_content is not None
                        and base_content != local_content
                    ):
                        status = "CLEAN"
                        merged_content = local_content
                        reason = "已收编的旧手改条目与旧原版存在差异，可直接导出独立覆写包或等待作者更新后三方合并。"

                    remote_disabled = bool(remote_entry.get("disable")) if isinstance(remote_entry, dict) else None
                    is_active_mod = status != "UNCHANGED" or bool(binding.get("adopted_manual_edit"))
                    disable_relapsed = bool(is_active_mod and remote_entry is not None and not remote_disabled)
                    title = (
                        entry_name(str((remote_entry or {}).get("comment") or bound_title or dossier.get("name") or ""))
                        or f"条目 {effective_uid}"
                    )
                    items.append({
                        "id": f"dossier:{did}:{branch_id}",
                        "sourceType": "dossier",
                        "dossierId": did,
                        "branchId": branch_id,
                        "patchId": None,
                        "bookKey": bk,
                        "bookName": book_name,
                        "uid": effective_uid,
                        "title": title,
                        "status": status,
                        "reason": reason,
                        "hasBaseSnapshot": cmp["hasBaseSnapshot"],
                        "baseContent": cmp["baseContent"],
                        "localContent": cmp["localContent"],
                        "remoteContent": cmp["remoteContent"],
                        "mergedContent": merged_content,
                        "disabled": remote_disabled,
                        "disableRelapsed": disable_relapsed,
                        "resolution": binding.get("workshop_resolution"),
                        "sourceRef": binding.get("ref") or f"{binding.get('role') or 'primary_dlc'}:uid:{effective_uid}",
                        "adoptedManualEdit": bool(binding.get("adopted_manual_edit")),
                        "_localEntry": local_entry,
                        "_remoteEntry": remote_entry,
                    })

        # 2. 扫描已批准补丁
        for pat in self._approved():
            pid = str(pat.get("patch_id") or "")
            tgt = pat.get("target") or {}
            op = pat.get("operation") or {}
            mode = str(op.get("mode") or "ast_string_literal_replace")
            uid = tgt.get("source_uid")
            cw_key = tgt.get("source_cw_entry_key")
            pat_bk = str(tgt.get("book_key") or "").strip()
            if pat_bk and pat_bk in books:
                bk = pat_bk
            elif "primary_dlc" in books:
                bk = "primary_dlc"
            else:
                bk = next(iter(books), "primary_dlc")
            info = books.get(bk)
            book_name = info["bookName"] if info else bk
            current_book, baseline_book = book_cache.get(bk, (None, None))
            remote_entry = None if mode == "entry_create" else self._find_entry_in_book(
                current_book, cw_entry_key=cw_key, uid=uid, title=tgt.get("source_entry_comment"),
            )
            base_entry = None if mode == "entry_create" else self._find_entry_in_book(
                baseline_book, cw_entry_key=cw_key, uid=uid, title=tgt.get("source_entry_comment"),
            )
            base_text = str(op.get("expected_original_text") or (base_entry or {}).get("content") or "")
            local_text = str(op.get("revised_content", op.get("revised_text", "")))
            remote_text = str(remote_entry.get("content") or "") if isinstance(remote_entry, dict) else None
            merged_text: str | None = None
            status = "CLEAN"
            reason = "已批准补丁可安全应用。"

            if mode == "entry_create":
                collided = isinstance(current_book, dict) and str(uid) in (current_book.get("entries") or {})
                status = "CONFLICT_PAUSE" if collided else "CLEAN"
                reason = "新建条目的 UID 已被作者新版占用。" if collided else "本地新建条目可直接顺延叠加。"
                merged_text = str((op.get("entry_payload") or {}).get("content") or local_text)
            elif remote_entry is None:
                status = "RETIRE_DELETED"
                reason = "作者新版已移除该条目。"
            elif mode == "entry_content_replace":
                cmp = compare_dossier_three_way(
                    base_content=base_text,
                    local_content=local_text,
                    remote_content=remote_text,
                    uid=int(uid) if str(uid).isdigit() else 0,
                    has_base_snapshot=bool(base_text),
                )
                status = cmp["status"]
                merged_text = cmp["mergedContent"]
                reason = cmp["reason"]
            elif mode == "entry_meta_patch":
                changes = op.get("changes") or {}
                expected_meta = {k: ch.get("expected_original") for k, ch in changes.items()}
                updates = {k: ch.get("revised") for k, ch in changes.items()}
                theirs_meta = {k: remote_entry.get(k) for k in updates}
                if theirs_meta == updates:
                    status = "UNCHANGED"
                    reason = "作者新版条目设置已与补丁一致。"
                elif all(theirs_meta[k] in (expected_meta.get(k), updates[k]) for k in updates):
                    status = "CLEAN"
                else:
                    status = "CONFLICT_PAUSE"
                    reason = "作者修改了同一批元数据设置。"
            else:
                expected_sha = op.get("expected_span_sha256")
                if mode == "ast_string_literal_replace":
                    s, e = int(op.get("val_start") or 0), int(op.get("val_end") or 0)
                    if remote_text is not None and 0 <= s < e <= len(remote_text) and sha256_text(remote_text[s:e]) == expected_sha:
                        status = "CLEAN"
                    elif remote_text is not None and local_text and local_text in remote_text:
                        status = "UNCHANGED"
                    else:
                        status = "CONFLICT_PAUSE"
                        reason = "作者新版调整了目标能力字段。"
                elif mode == "source_span_replace":
                    s, e = int(op.get("span_start") or 0), int(op.get("span_end") or 0)
                    if remote_text is not None and (
                        (0 <= s < e <= len(remote_text) and sha256_text(remote_text[s:e]) == expected_sha)
                        or (base_text and remote_text.count(base_text) == 1)
                    ):
                        status = "CLEAN"
                    else:
                        status = "CONFLICT_PAUSE"
                        reason = "作者新版调整了目标片段。"

            remote_disabled = bool(remote_entry.get("disable")) if isinstance(remote_entry, dict) else None
            disable_relapsed = bool(status != "UNCHANGED" and mode != "entry_create" and remote_entry is not None and not remote_disabled)
            title = entry_name(str((remote_entry or {}).get("comment") or tgt.get("source_entry_comment") or tgt.get("character_name") or "")) or f"条目 {uid}"
            items.append({
                "id": f"patch:{pid}",
                "sourceType": "patch",
                "dossierId": None,
                "branchId": None,
                "patchId": pid,
                "bookKey": bk,
                "bookName": book_name,
                "uid": uid,
                "title": title,
                "status": status,
                "reason": reason,
                "hasBaseSnapshot": bool(base_entry is not None or base_text),
                "baseContent": base_text,
                "localContent": local_text,
                "remoteContent": remote_text,
                "mergedContent": merged_text,
                "disabled": remote_disabled,
                "disableRelapsed": disable_relapsed,
                "resolution": (pat.get("audit_meta") or {}).get("merge_resolution"),
                "sourceRef": f"{info['role'] if info else 'primary_dlc'}:uid:{uid}",
                "_patch": pat,
                "_remoteEntry": remote_entry,
            })

        return items

    @staticmethod
    def _public_mod_item(item: dict[str, Any], *, include_bodies: bool = False) -> dict[str, Any]:
        base = {
            "id": item["id"],
            "sourceType": item["sourceType"],
            "dossierId": item["dossierId"],
            "branchId": item["branchId"],
            "patchId": item["patchId"],
            "bookKey": item["bookKey"],
            "bookName": item["bookName"],
            "uid": item["uid"],
            "title": item["title"],
            "status": item["status"],
            "reason": item.get("reason", ""),
            "hasBaseSnapshot": item["hasBaseSnapshot"],
            "disableRelapsed": item["disableRelapsed"],
            "disabled": item.get("disabled"),
            "resolution": item["resolution"],
            "sourceRef": item.get("sourceRef"),
        }
        if include_bodies:
            base.update({
                "baseContent": item["baseContent"],
                "localContent": item["localContent"],
                "remoteContent": item["remoteContent"],
                "mergedContent": item["mergedContent"],
            })
        return base

    def _build_books_summary(
        self,
        books: dict[str, dict[str, Any]],
        book_cache: dict[str, tuple[dict | None, dict | None]],
        all_mods: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for bk, info in books.items():
            current_book, baseline_book = book_cache.get(bk, (None, None))
            exists = current_book is not None
            entry_count = len((current_book or {}).get("entries") or {})
            has_baseline = baseline_book is not None
            changed_count = 0
            updated = False
            if current_book is not None and baseline_book is not None and current_book != baseline_book:
                updated = True
                changed_count = len(entry_changes(baseline_book["entries"], current_book["entries"]))
            bk_mods = [m for m in all_mods if m["bookKey"] == bk]
            active_mods = [m for m in bk_mods if m["status"] != "UNCHANGED" or m.get("adoptedManualEdit")]
            conflict_count = sum(1 for m in bk_mods if m["status"] in {"CONFLICT_PAUSE", "BLOCK_COLLISION", "RETIRE_DELETED", "NO_BASELINE"})
            relapse_count = sum(1 for m in bk_mods if m["disableRelapsed"])
            status_str = (
                "missing" if not exists
                else "updated" if updated
                else "new" if not has_baseline
                else "unchanged"
            )
            out.append({
                "bookKey": bk,
                "name": info["bookName"],
                "bookName": info["bookName"],
                "filename": info["filename"],
                "role": info["role"],
                "isPrimary": info["isPrimary"],
                "exists": exists,
                "status": status_str,
                "entryCount": entry_count,
                "hasBaseline": has_baseline,
                "updated": updated,
                "changedCount": changed_count,
                "modifiedCount": len(active_mods),
                "conflictCount": conflict_count,
                "relapseCount": relapse_count,
                "disableRelapseCount": relapse_count,
            })
        return out

    def list_books(self) -> list[dict[str, Any]]:
        with self.lock:
            books = self._monitored_books()
            book_cache = {bk: self._load_book_pair(bk, info, preserve=False) for bk, info in books.items()}
            all_mods = self._evaluate_all_modifications(books, book_cache)
            return self._build_books_summary(books, book_cache, all_mods)

    def list_book_entries(self, book_key: str) -> list[dict[str, Any]]:
        with self.lock:
            books = self._monitored_books()
            info = books.get(book_key)
            if info is None:
                raise FileNotFoundError(f"未找到受监控的世界书：{book_key}")
            book = self._read_book_file(info["path"])
            entries_list = list(book["entries"].values())
            identities = book_identities(entries_list)
            rows = []
            for entry in entries_list:
                extra = entry.get("extra") if isinstance(entry.get("extra"), dict) else {}
                uid = entry["uid"]
                rows.append({
                    "uid": uid,
                    "title": entry_name(str(entry.get("comment") or "")) or f"条目 {uid}",
                    "disabled": bool(entry.get("disable")),
                    "identity": identities.get(uid, NATIVE),
                    "cwEntryKey": extra.get("cw_entry_key"),
                    "cwProjectId": extra.get("cw_project_id"),
                })
            return sorted(rows, key=lambda r: (int(r["uid"]) if str(r["uid"]).isdigit() else 10**18, r["title"]))

    def check_all(self, *, book_key: str | None = None) -> dict[str, Any]:
        with self._exclusive():
            books = self._monitored_books()
            if book_key is not None and book_key not in books:
                raise FileNotFoundError(f"未找到受监控的世界书：{book_key}")
            book_cache = {bk: self._load_book_pair(bk, info, preserve=True) for bk, info in books.items()}
            all_mods = self._evaluate_all_modifications(books, book_cache)
            books_summary = self._build_books_summary(books, book_cache, all_mods)

            scoped_mods = [m for m in all_mods if book_key is None or m["bookKey"] == book_key]
            active_mods = [m for m in scoped_mods if m["status"] != "UNCHANGED" or m.get("adoptedManualEdit")]

            relapsed: list[dict[str, Any]] = []
            checked_count = 0
            for m in active_mods:
                if m.get("_remoteEntry") is not None:
                    checked_count += 1
                    if m["disableRelapsed"]:
                        relapsed.append({
                            "bookKey": m["bookKey"],
                            "bookName": m["bookName"],
                            "uid": m["uid"],
                            "title": m["title"],
                            "dossierId": m["dossierId"],
                            "branchId": m["branchId"],
                            "patchId": m["patchId"],
                            "sourceRef": m["sourceRef"],
                            "disabled": False,
                            "reason": "工坊更新可能已把原条重新启用，请回酒馆原书关闭该旧条以防双触发。",
                        })

            disable_audit = {
                "relapsed": relapsed,
                "checkedCount": checked_count,
                "ok": len(relapsed) == 0,
            }
            recommendation = recommend_delivery_mode(active_mods)
            active_book_key = book_key or ("primary_dlc" if "primary_dlc" in books else next(iter(books), None))
            summary = {
                "bookCount": len(books_summary),
                "updatedBookCount": sum(1 for b in books_summary if b["updated"]),
                "modifiedCount": len(active_mods),
                "conflictCount": sum(1 for m in scoped_mods if m["status"] in {"CONFLICT_PAUSE", "BLOCK_COLLISION", "RETIRE_DELETED", "NO_BASELINE"}),
                "relapseCount": len(relapsed),
            }
            return {
                "books": books_summary,
                "activeBookKey": active_book_key,
                "disableAudit": disable_audit,
                "modifications": [self._public_mod_item(m, include_bodies=False) for m in scoped_mods],
                "recommendation": recommendation,
                "summary": summary,
            }

    def diff_modifications(self, *, book_key: str | None = None, item_id: str | None = None) -> dict[str, Any]:
        with self.lock:
            books = self._monitored_books()
            book_cache = {bk: self._load_book_pair(bk, info, preserve=False) for bk, info in books.items()}
            all_mods = self._evaluate_all_modifications(books, book_cache)
            filtered = [
                self._public_mod_item(m, include_bodies=True)
                for m in all_mods
                if (book_key is None or m["bookKey"] == book_key)
                and (item_id is None or m["id"] == item_id)
            ]
            return {"items": filtered, "count": len(filtered)}

    def resolve_dossier_update(
        self,
        dossier_id: str,
        branch_id: str,
        resolution: str,
        *,
        text: str | None = None,
        book_key: str | None = None,
    ) -> dict[str, Any]:
        with self._exclusive():
            if self.dossiers_dir is None:
                raise ValueError("未配置档案目录，无法写入档案裁决。")
            if resolution not in {"take_theirs", "keep_mine", "manual"}:
                raise ValueError("请选择有效的裁决方式：take_theirs、keep_mine 或 manual。")
            if resolution == "manual":
                if not isinstance(text, str):
                    raise ValueError("选择手工合并时必须提供最终正文内容。")
                if "<%" in text:
                    chk = invoke_node_ejs_parser([{"uid": 0, "content": text}]).get(0, {})
                    if not chk.get("syntax_ok", True):
                        raise ValueError(f"手工合并后的正文 EJS 语法校验未通过：{chk.get('syntax_error')}")

            dossier = load_dossier(dossier_id, dossiers_dir=self.dossiers_dir)
            clean_branch = str(branch_id or "main").strip() or "main"
            if clean_branch == "main":
                direction = dossier
            else:
                branches = dossier.get("branches") or {}
                if clean_branch not in branches or not isinstance(branches[clean_branch], dict):
                    raise FileNotFoundError(f"找不到档案分支：{clean_branch}")
                direction = branches[clean_branch]

            binding = direction.get("tavern_binding")
            if not isinstance(binding, dict):
                raise ValueError("该档案方向尚未绑定酒馆第三方条目。")

            books = self._monitored_books()
            resolved_bk = book_key or self._resolve_binding_book_key(binding, books)
            info = books.get(resolved_bk) if resolved_bk else None
            current_book, _ = self._load_book_pair(resolved_bk, info, preserve=False) if resolved_bk else (None, None)

            base_binding_entry = binding.get("base_entry") if isinstance(binding.get("base_entry"), dict) else None
            fields_meta = binding.get("fields") if isinstance(binding.get("fields"), dict) else {}
            cw_key = _entry_ws_key(base_binding_entry or {}) or _entry_ws_key(fields_meta)
            remote_entry = self._find_entry_in_book(
                current_book,
                cw_entry_key=cw_key,
                uid=binding.get("uid"),
                title=binding.get("title") or fields_meta.get("comment") or dossier.get("name"),
            )
            remote_content = str(remote_entry.get("content") or "") if isinstance(remote_entry, dict) else None

            if resolution == "take_theirs":
                if remote_entry is None or remote_content is None:
                    raise ValueError("作者新版中已找不到对应条目，无法采用作者新版。")
                final_content = remote_content
                direction["formal_markdown"] = final_content
                direction["worldbook_body_literal"] = True
                binding["adopted_manual_edit"] = False
                reason = "工坊更新三方裁决：采用作者新版"
            elif resolution == "keep_mine":
                _, local_content = self._dossier_local_entry_and_content(dossier, direction)
                if not str(direction.get("formal_markdown") or "").strip() and local_content:
                    direction["formal_markdown"] = local_content
                final_content = str(direction.get("formal_markdown") or "")
                reason = "工坊更新三方裁决：保留我的本地版并对齐作者新版底本"
            else:
                final_content = str(text)
                direction["formal_markdown"] = final_content
                direction["worldbook_body_literal"] = True
                reason = "工坊更新三方裁决：手工合并并对齐作者新版底本"

            if remote_entry is not None and remote_content is not None:
                remote_sha = sha256_text(remote_content)
                binding["base_entry"] = deepcopy(remote_entry)
                binding["base_sha256"] = remote_sha
                binding["content_sha256"] = remote_sha
                binding["fields"] = {k: deepcopy(v) for k, v in remote_entry.items() if k != "content"}
                binding["uid"] = remote_entry.get("uid", binding.get("uid"))
                binding["baseline_aligned"] = True
            if resolved_bk:
                binding["book_key"] = resolved_bk
            binding["workshop_resolution"] = resolution

            _record_version(direction, reason, confirmed_by_user=True)
            save_dossier(dossier, dossiers_dir=self.dossiers_dir)

            return {
                "dossierId": dossier_id,
                "branchId": clean_branch,
                "bookKey": resolved_bk,
                "resolution": resolution,
                "activeVersionId": direction.get("active_version_id"),
                "revision": dossier.get("revision"),
                "status": "UNCHANGED" if (remote_content is not None and final_content == remote_content) else "CLEAN",
                "baseSha256": binding.get("base_sha256"),
                "contentSha256": binding.get("content_sha256"),
            }

    def overlay_artifact(self, artifact_id: str) -> Path:
        if not isinstance(artifact_id, str) or not _SAFE_ARTIFACT_ID_RE.fullmatch(artifact_id):
            raise FileNotFoundError("找不到这份独立覆盖包。")
        path = assert_writable_path(self.dist / "overlays" / f"overlay-{artifact_id}.json")
        if not filesystem_path(path).is_file():
            raise FileNotFoundError("找不到这份独立覆盖包。")
        return path

    def compat_artifact(self, artifact_id: str) -> Path:
        if not isinstance(artifact_id, str) or not _SAFE_ARTIFACT_ID_RE.fullmatch(artifact_id):
            raise FileNotFoundError("找不到这份整本兼容版文件。")
        path = assert_writable_path(self.dist / "compat" / f"compat-{artifact_id}.json")
        if not filesystem_path(path).is_file():
            raise FileNotFoundError("找不到这份整本兼容版文件。")
        return path

    def export_overlay_a(
        self,
        *,
        book_key: str | None = None,
        dossier_ids: list[str] | None = None,
        patch_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._exclusive():
            books = self._monitored_books()
            book_cache = {bk: self._load_book_pair(bk, info, preserve=False) for bk, info in books.items()}
            all_mods = self._evaluate_all_modifications(books, book_cache)

            dossier_filter = set(dossier_ids) if dossier_ids is not None else None
            patch_filter = set(patch_ids) if patch_ids is not None else None

            used_source_uids: set[int] = set()
            for current_book, _ in book_cache.values():
                if isinstance(current_book, dict):
                    for k in (current_book.get("entries") or {}):
                        if str(k).isdigit():
                            used_source_uids.add(int(k))

            selected_dossiers: list[dict[str, Any]] = []
            selected_patches: list[dict[str, Any]] = []
            for m in all_mods:
                if book_key is not None and m["bookKey"] != book_key:
                    continue
                if m["sourceType"] == "dossier":
                    if dossier_filter is not None:
                        if m["dossierId"] not in dossier_filter:
                            continue
                    elif patch_filter is not None and dossier_ids is None:
                        continue
                    elif m["status"] == "UNCHANGED" and not m.get("adoptedManualEdit"):
                        continue
                    selected_dossiers.append(m)
                elif m["sourceType"] == "patch":
                    if patch_filter is not None:
                        if m["patchId"] not in patch_filter:
                            continue
                    elif dossier_filter is not None and patch_ids is None:
                        continue
                    elif m["status"] == "UNCHANGED":
                        continue
                    selected_patches.append(m)

            if not selected_dossiers and not selected_patches:
                raise ValueError("当前没有可导出的第三方魔改条目。")

            overlay_entries: dict[str, dict[str, Any]] = {}
            summary_entries: list[dict[str, Any]] = []
            disable_checklist: list[dict[str, Any]] = []
            warnings: list[str] = []
            used_overlay_uids: set[int] = set(used_source_uids)

            def _alloc_uid(seed: str) -> int:
                candidate = 800000 + (int(sha256_text(seed)[:10], 16) % 1_000_000)
                while candidate in used_overlay_uids:
                    candidate += 1
                used_overlay_uids.add(candidate)
                return candidate

            def _append_checklist(m: dict[str, Any], orig_uid: Any, orig_title: str) -> None:
                remote = m.get("_remoteEntry")
                if remote is None:
                    return
                disabled = bool(remote.get("disable"))
                disable_checklist.append({
                    "bookKey": m["bookKey"],
                    "bookName": m["bookName"],
                    "uid": orig_uid,
                    "title": orig_title,
                    "disabled": disabled,
                    "relapsed": not disabled,
                    "sourceRef": m.get("sourceRef"),
                })

            # 1. 导出魔改档案
            for m in selected_dossiers:
                raw_entry = deepcopy(m.get("_localEntry")) if isinstance(m.get("_localEntry"), dict) else None
                if raw_entry is None:
                    remote = m.get("_remoteEntry")
                    raw_entry = deepcopy(remote) if isinstance(remote, dict) else {"uid": int(m["uid"] or 0), "comment": m["title"], "key": [m["title"]]}
                body = m["mergedContent"] if (m["status"] == "AUTO_MERGED" and isinstance(m.get("mergedContent"), str)) else (m["localContent"] or "")
                raw_entry["content"] = body
                if m["status"] == "CONFLICT_PAUSE":
                    warnings.append(f"档案「{m['title']}」仍存在未裁决冲突，当前覆盖包已按你的本地版本导出。")
                cleaned, item_warnings = _clean_entry_for_overlay(raw_entry)
                warnings.extend(item_warnings)
                new_uid = _alloc_uid(f"overlay:{m['id']}:{m['bookKey']}:{m['uid']}")
                cleaned["uid"] = new_uid
                cleaned["displayIndex"] = len(overlay_entries)
                cleaned["disable"] = False
                overlay_entries[str(new_uid)] = cleaned
                summary_entries.append({
                    "uid": new_uid,
                    "sourceUid": m["uid"],
                    "title": entry_name(str(cleaned.get("comment") or "")) or m["title"],
                    "bookKey": m["bookKey"],
                    "bookName": m["bookName"],
                    "sourceType": "dossier",
                    "dossierId": m["dossierId"],
                    "branchId": m["branchId"],
                    "patchId": None,
                })
                _append_checklist(m, m["uid"], m["title"])

            # 2. 导出已批准补丁（按 bookKey + target_uid 合并应用到原条副本后再净室剥离）
            grouped_patches: dict[tuple[str, str], list[dict[str, Any]]] = {}
            for m in selected_patches:
                grouped_patches.setdefault((m["bookKey"], str(m["uid"])), []).append(m)

            for (bk, uid_str), group in grouped_patches.items():
                first_m = group[0]
                pats = [m["_patch"] for m in group]
                create_pats = [p for p in pats if (p.get("operation") or {}).get("mode") == "entry_create"]
                if create_pats:
                    for cp in create_pats:
                        payload = deepcopy(cp["operation"]["entry_payload"])
                        cleaned, item_warnings = _clean_entry_for_overlay(payload)
                        warnings.extend(item_warnings)
                        new_uid = _alloc_uid(f"overlay:patch:{cp['patch_id']}")
                        cleaned["uid"] = new_uid
                        cleaned["displayIndex"] = len(overlay_entries)
                        cleaned["disable"] = False
                        overlay_entries[str(new_uid)] = cleaned
                        summary_entries.append({
                            "uid": new_uid,
                            "sourceUid": cp["target"]["source_uid"],
                            "title": entry_name(str(cleaned.get("comment") or "")) or first_m["title"],
                            "bookKey": bk,
                            "bookName": first_m["bookName"],
                            "sourceType": "patch",
                            "dossierId": None,
                            "branchId": None,
                            "patchId": cp["patch_id"],
                        })
                    continue

                remote = first_m.get("_remoteEntry")
                if not isinstance(remote, dict):
                    warnings.append(f"补丁「{first_m['title']}」对应的原条目已被移除，已跳过。")
                    continue
                with TemporaryDirectory(dir=self.root, prefix="overlay-pat-") as scratch:
                    scratch_dir = Path(scratch)
                    mini_book = safe_write_json(scratch_dir / "mini.json", {"entries": {str(remote["uid"]): deepcopy(remote)}})
                    staged_out = scratch_dir / "out.json"
                    compile_compatible_dlc(
                        source_dlc_path=mini_book,
                        output_path=staged_out,
                        selected_patches=pats,
                    )
                    compiled_entry = json.loads(staged_out.read_text(encoding="utf-8"))["entries"][str(remote["uid"])]
                cleaned, item_warnings = _clean_entry_for_overlay(compiled_entry)
                warnings.extend(item_warnings)
                new_uid = _alloc_uid(f"overlay:patch:{bk}:{uid_str}")
                cleaned["uid"] = new_uid
                cleaned["displayIndex"] = len(overlay_entries)
                cleaned["disable"] = False
                overlay_entries[str(new_uid)] = cleaned
                summary_entries.append({
                    "uid": new_uid,
                    "sourceUid": remote["uid"],
                    "title": entry_name(str(cleaned.get("comment") or "")) or first_m["title"],
                    "bookKey": bk,
                    "bookName": first_m["bookName"],
                    "sourceType": "patch",
                    "dossierId": None,
                    "branchId": None,
                    "patchId": first_m["patchId"],
                })
                _append_checklist(first_m, remote["uid"], first_m["title"])

            if not overlay_entries:
                raise ValueError("当前没有可导出的第三方魔改条目。")

            serialized = json.dumps({"entries": overlay_entries}, ensure_ascii=False, indent=2) + "\n"
            artifact_id = sha256_text(serialized)[:16]
            out_path = assert_writable_path(self.dist / "overlays" / f"overlay-{artifact_id}.json")
            safe_write_text(out_path, serialized)
            recommendation = recommend_delivery_mode(selected_dossiers + selected_patches)

            return {
                "mode": "overlay_a",
                "artifactId": artifact_id,
                "filename": "我的第三方魔改覆写包.json",
                "path": str(out_path),
                "downloadURL": f"/api/workshop-update/overlay-download?id={artifact_id}",
                "entryCount": len(overlay_entries),
                "entries": summary_entries,
                "disableChecklist": disable_checklist,
                "warnings": warnings,
                "recommendation": recommendation,
            }

    def export_compat_b(
        self,
        *,
        book_key: str | None = None,
        source: str = "workshop",
        review: str | None = None,
    ) -> dict[str, Any]:
        with self._exclusive():
            books = self._monitored_books()
            target_bk = book_key or ("primary_dlc" if "primary_dlc" in books else next(iter(books), None))
            if not target_bk or target_bk not in books:
                raise FileNotFoundError("找不到要生成整本兼容版的目标第三方世界书。")
            info = books[target_bk]
            target_path = info["path"]
            if not filesystem_path(target_path).is_file():
                raise FileNotFoundError(f"找不到目标世界书文件：{info['filename']}")

            book_cache = {bk: self._load_book_pair(bk, binfo, preserve=False) for bk, binfo in books.items()}
            all_mods = self._evaluate_all_modifications(books, book_cache)
            bk_mods = [m for m in all_mods if m["bookKey"] == target_bk]

            conflicts = [m for m in bk_mods if m["sourceType"] == "dossier" and m["status"] == "CONFLICT_PAUSE"]
            if conflicts:
                titles = "、".join(m["title"] for m in conflicts[:4])
                raise ValueError(f"目标书还有未裁决的冲突档案（{titles}），请先完成三方裁决后再生成整本兼容版。")

            dossier_overrides: list[dict[str, Any]] = []
            for m in bk_mods:
                if m["sourceType"] != "dossier":
                    continue
                if m["status"] in {"UNCHANGED", "RETIRE_DELETED"}:
                    continue
                remote = m.get("_remoteEntry")
                if not isinstance(remote, dict):
                    continue
                final_body = (
                    m["mergedContent"]
                    if (m["status"] == "AUTO_MERGED" and isinstance(m.get("mergedContent"), str))
                    else m["localContent"]
                )
                meta_updates: dict[str, Any] = {}
                local_entry = m.get("_localEntry")
                if isinstance(local_entry, dict):
                    for fld in ALLOWED_META_FIELDS:
                        if fld in local_entry and local_entry[fld] != remote.get(fld):
                            meta_updates[fld] = local_entry[fld]
                dossier_overrides.append({
                    "uid": int(remote["uid"]),
                    "content": final_body,
                    "meta_updates": meta_updates,
                    "dossier_id": m["dossierId"],
                    "branch_id": m["branchId"],
                    "title": m["title"],
                })

            book_patches = [
                m["_patch"]
                for m in bk_mods
                if m["sourceType"] == "patch" and m["status"] not in {"UNCHANGED", "RETIRE_DELETED", "CONFLICT_PAUSE"}
            ]
            if not dossier_overrides and not book_patches:
                raise ValueError("当前目标书没有需要合入的本地改动，可直接使用作者新版。")

            with TemporaryDirectory(dir=self.root, prefix="compat-b-") as scratch:
                scratch_dir = Path(scratch)
                staged = scratch_dir / "compat.json"
                manifest = compile_compatible_dlc(
                    source_dlc_path=target_path,
                    output_path=staged,
                    selected_patches=book_patches,
                    dossier_overrides=dossier_overrides,
                )
                content_text = staged.read_text(encoding="utf-8")
                artifact_id = sha256_text(content_text)[:16]
                final_path = assert_writable_path(self.dist / "compat" / f"compat-{artifact_id}.json")
                final_path.parent.mkdir(parents=True, exist_ok=True)
                safe_write_text(final_path, content_text)
                if staged.with_suffix(".diff.txt").is_file():
                    safe_write_text(final_path.with_suffix(".diff.txt"), staged.with_suffix(".diff.txt").read_text(encoding="utf-8"))
                manifest.update(book_key=target_bk, book_name=info["bookName"], source=source, review=review, output_dlc=str(final_path))
                _write_local(final_path.with_suffix(".manifest.json"), manifest)

            applied_count = len(manifest.get("applied_patches") or []) + len(manifest.get("applied_dossiers") or [])
            active_mods = [m for m in all_mods if m["status"] != "UNCHANGED" or m.get("adoptedManualEdit")]
            return {
                "mode": "compat_b",
                "artifactId": artifact_id,
                "bookKey": target_bk,
                "bookName": info["bookName"],
                "filename": f"{info['bookName']}-兼容版.json",
                "path": str(final_path),
                "downloadURL": f"/api/workshop-update/compat-download?id={artifact_id}",
                "appliedCount": applied_count,
                "recommendation": recommend_delivery_mode(active_mods),
            }

    def adopt_manual_edit(
        self,
        book_key: str,
        uid: str | int,
        *,
        old_original_book: dict[str, Any] | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """将玩家此前在酒馆中直接手改的第三方条目收编为命定织谱本地档案（绝不篡改底层工坊身份识别）。"""
        with self._exclusive():
            if self.dossiers_dir is None:
                raise ValueError("未配置档案目录，无法收编旧手改条目。")
            books = self._monitored_books()
            info = books.get(book_key)
            if info is None:
                raise FileNotFoundError(f"未找到受监控的世界书：{book_key}")
            current_book = self._read_book_file(info["path"])
            entry = current_book["entries"].get(str(uid))
            if not isinstance(entry, dict):
                raise FileNotFoundError(f"在「{info['bookName']}」中找不到条目 UID {uid}。")

            identities = book_identities(list(current_book["entries"].values()))
            identity = identities.get(entry["uid"], NATIVE)
            role = info["role"]
            filename = info["filename"]
            source_ref = (
                f"{role}:uid:{entry['uid']}"
                if role == "primary_dlc"
                else f"{role}:file:{filename}:uid:{entry['uid']}"
            )

            base_entry: dict[str, Any] | None = None
            base_sha: str | None = None
            baseline_aligned = False
            has_diff_from_original = False
            if old_original_book is not None:
                old_book = _book(old_original_book)
                old_entries = list(old_book["entries"].values())
                cw_key = _entry_ws_key(entry)
                matched_old = None
                if cw_key:
                    key_hits = [e for e in old_entries if _entry_ws_key(e) == cw_key]
                    if len(key_hits) == 1:
                        matched_old = key_hits[0]
                if matched_old is None:
                    norm_title = _norm_entry_title(entry)
                    if norm_title:
                        title_hits = [e for e in old_entries if _norm_entry_title(e) == norm_title]
                        if len(title_hits) == 1:
                            matched_old = title_hits[0]
                if matched_old is not None:
                    base_entry = deepcopy(matched_old)
                    base_sha = sha256_text(str(base_entry.get("content") or ""))
                    baseline_aligned = True
                    has_diff_from_original = str(base_entry.get("content") or "") != str(entry.get("content") or "")

            raw_comment = str(entry.get("comment") or "")
            clean_title = str(name or "").strip() or entry_name(raw_comment) or f"条目 {entry['uid']}"
            content = str(entry.get("content") or "")
            binding: dict[str, Any] = {
                "ref": source_ref,
                "role": role,
                "filename": filename,
                "book_key": book_key,
                "uid": entry["uid"],
                "title": entry_name(raw_comment) or clean_title,
                "fields": {k: deepcopy(v) for k, v in entry.items() if k != "content"},
                "protected": False,
                "workshop": identity == VERIFIED,
                "content_sha256": sha256_text(content),
                "baseline_aligned": baseline_aligned,
                "adopted_manual_edit": True,
            }
            if base_entry is not None and base_sha is not None:
                binding["base_entry"] = base_entry
                binding["base_sha256"] = base_sha

            # 查找是否已有绑定同一 sourceRef 或同书同 UID 的档案
            existing_id: str | None = None
            if filesystem_path(self.dossiers_dir).exists():
                for existing in iter_dossiers(dossiers_dir=self.dossiers_dir):
                    ex_binding = existing.get("tavern_binding")
                    if not isinstance(ex_binding, dict):
                        continue
                    same_ref = ex_binding.get("ref") == source_ref
                    same_book_uid = (
                        (ex_binding.get("book_key") == book_key or ex_binding.get("filename") == filename)
                        and str(ex_binding.get("uid")) == str(entry["uid"])
                    )
                    if same_ref or same_book_uid:
                        existing_id = str(existing["dossier_id"])
                        break

            if existing_id is not None:
                dossier = load_dossier(existing_id, dossiers_dir=self.dossiers_dir)
                old_binding = dossier.get("tavern_binding") if isinstance(dossier.get("tavern_binding"), dict) else {}
                merged_binding = {**old_binding, **binding}
                if base_entry is None and isinstance(old_binding.get("base_entry"), dict):
                    merged_binding["base_entry"] = old_binding["base_entry"]
                    merged_binding["base_sha256"] = old_binding.get("base_sha256")
                    merged_binding["baseline_aligned"] = bool(old_binding.get("baseline_aligned", True))
                    baseline_aligned = merged_binding["baseline_aligned"]
                    has_diff_from_original = str(old_binding["base_entry"].get("content") or "") != content
                dossier["tavern_binding"] = merged_binding
                if not str(dossier.get("formal_markdown") or "").strip():
                    dossier["formal_markdown"] = content
                    dossier["worldbook_body_literal"] = True
                _record_version(dossier, "更新收编条目与原件底本对齐信息", confirmed_by_user=True)
                save_dossier(dossier, dossiers_dir=self.dossiers_dir)
                did = dossier["dossier_id"]
                created = False
            else:
                kind = "event" if ("[事件]" in raw_comment or "[事件链]" in raw_comment) else "character"
                dossier = draft_dossier(
                    clean_title,
                    kind=kind,
                    formal_markdown=content,
                    standalone_generic=False,
                    record_initial_version=False,
                )
                dossier["tavern_binding"] = binding
                dossier["worldbook_body_literal"] = True
                dossier["origin_source_ref"] = source_ref
                _record_version(dossier, "收编酒馆旧手改条目", confirmed_by_user=True)
                save_dossier(dossier, dossiers_dir=self.dossiers_dir, new=True)
                did = dossier["dossier_id"]
                created = True

            return {
                "dossierId": did,
                "created": created,
                "name": dossier["name"],
                "bookKey": book_key,
                "bookName": info["bookName"],
                "uid": entry["uid"],
                "sourceRef": source_ref,
                "baselineAligned": baseline_aligned,
                "hasDiffFromOriginal": has_diff_from_original,
                "overlayReady": True,
                "url": f"/?dossier={did}",
            }
