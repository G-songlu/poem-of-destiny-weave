"""基于本机已安装工坊内容的更新检查和兼容包生成。酒馆与原补丁只读取。"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import RLock
from time import monotonic, sleep
from zipfile import BadZipFile, ZipFile

if os.name == "nt":
    import msvcrt
else:
    import fcntl

from src.domain.workshop.compiler import compile_compatible_dlc
from src.domain.character.independent_oc import build_independent_worldbook
from src.domain.knowledge_base import pinyin_initial
from src.domain.workshop.merger import ALLOWED_RESOLUTIONS, _build_verified_map, entry_changes, prepare_merge_patch, rebase_merge_patch, three_way_compare
from src.domain.workshop.patches import ALLOWED_META_FIELDS, list_patches
from src.core.safety import (
    assert_writable_path, character_author, entry_name, filesystem_path, is_protected_oc, load_config,
    safe_write_json, safe_write_text, sha256_text,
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


class UpdateChanged(ValueError):
    """检查使用的文件或本地改动已发生变化。"""


def _digest(value) -> str:
    return sha256_text(json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True))


def _patch_origin(patch: dict) -> str:
    return _digest([patch["target"], patch["operation"]])


def _book(value) -> dict:
    entries = value.get("entries") if isinstance(value, dict) else None
    if not isinstance(entries, dict) or not entries or any(
        not isinstance(entry, dict) or str(entry.get("uid")) != key
        for key, entry in entries.items()
    ):
        raise ValueError("这份文件读不成完整的 DLC 世界书。确认工坊更新已完成，或重新选择完整文件。")
    return value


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
    def __init__(self, live: Path, patches: Path, root: Path, output: Path, initial_snapshot: Path | None = None):
        self.live = live
        self.patches = patches
        self.root = assert_writable_path(root)
        self.output = assert_writable_path(output)
        self.initial_snapshot = initial_snapshot
        self.lock = RLock()
        self._process_lock_depth = 0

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

    def _read_live(self) -> dict:
        try:
            return _book(json.loads(filesystem_path(self.live).read_bytes()))
        except FileNotFoundError as exc:
            raise ValueError("暂时找不到酒馆里安装的 DLC。确认工坊已安装好，再检查一次。") from exc
        except (json.JSONDecodeError, UnicodeError) as exc:
            raise ValueError("酒馆的 DLC 文件暂时读不完整。等工坊更新完成后再检查。") from exc

    def _preserve_live(self) -> tuple[dict, str]:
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
        """在已有扫描快照被覆盖前，独立保留工坊检查用的底本。"""
        with self._exclusive():
            if not (self.root / "baseline.json").exists():
                self._baseline()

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
            for identity in selected:
                entry = source.get(identity)
                if entry is None:
                    raise ValueError("备份缺少所选条目。请重新检查工坊更新。")
                try:
                    clean.update(build_independent_worldbook(entry, all_workshop_fields=True)["entries"])
                except ValueError as exc:
                    raise ValueError(f"条目 {identity} 无法去标。{exc}") from exc
            return {"entries": clean}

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
                    changes = report["workshop_changes"] if source == "workshop" else entry_changes(compare_from["entries"], current["entries"])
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
