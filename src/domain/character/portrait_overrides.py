"""角色自定义立绘覆写层（支持图床外链与本机上传，全程不改写酒馆原件）。"""

from __future__ import annotations

import ipaddress
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from src.core.portrait_cache import (
    _HOST,
    _LOCAL_SUFFIXES,
    LocalCustomPortrait,
    _custom_image_type,
    _portrait_url,
    _public_ip,
    portrait_key,
)
from src.core.safety import assert_writable_path, filesystem_path, resolve_local_path, sha256_bytes, sha256_text
from src.domain.dossier.dossier_store import _atomic_write, _dossier_write_lock

MAX_CUSTOM_PORTRAIT_BYTES = 8 * 1024 * 1024
_MAX_TARGET_LEN = 300
_MAX_URL_LEN = 2048
_MAX_TITLE_LEN = 80
_CONTROL_OR_UNSAFE = re.compile(r"[\x00-\x1f\x7f]")
_URL_FORBIDDEN_CHARS = re.compile(r"[\s\\\x00-\x1f\x7f]")
_SAFE_STORED_FILE = re.compile(r"^[a-f0-9]{64}\.(?:png|jpg|webp|gif)$")
_MIME_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def overrides_index_path(dossiers_dir: Path) -> Path:
    return dossiers_dir.parent / "portrait_overrides.json"


def custom_portraits_dir(dossiers_dir: Path) -> Path:
    return dossiers_dir.parent / "cache" / "custom_portraits"


def validate_target(target: object) -> str:
    if not isinstance(target, str):
        raise ValueError("请指定要设置立绘的角色标识。")
    cleaned = target.strip()
    if not cleaned or len(cleaned) > _MAX_TARGET_LEN:
        raise ValueError("角色立绘标识须为 1 至 300 个字符。")
    if _CONTROL_OR_UNSAFE.search(cleaned) or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValueError("角色立绘标识包含不允许的字符。")
    return cleaned


def _clean_title(title: object) -> str:
    if title is None:
        return ""
    if not isinstance(title, str):
        raise ValueError("立绘名称须为纯文本。")
    cleaned = re.sub(r"[\x00-\x1f\x7f<>]", "", title).strip()
    if len(cleaned) > _MAX_TITLE_LEN:
        cleaned = cleaned[:_MAX_TITLE_LEN].rstrip()
    return cleaned


def validate_external_url(url: object) -> tuple[str, str]:
    """校验公网 http:// 或 https:// 图床外链，返回 (url, 64位十六进制key)。"""
    if not isinstance(url, str):
        raise ValueError("请填写有效的图床图片链接（http:// 或 https://）。")
    cleaned = url.strip()
    if not cleaned or len(cleaned) > _MAX_URL_LEN or _URL_FORBIDDEN_CHARS.search(cleaned):
        raise ValueError("图床外链格式无效，请检查链接中是否包含空格或控制字符。")
    try:
        parsed = urlsplit(cleaned)
    except ValueError as exc:
        raise ValueError("图床外链无法解析，请检查链接格式。") from exc
    if parsed.scheme not in ("http", "https"):
        raise ValueError("图床外链仅支持 http:// 或 https:// 协议。")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("图床外链须为不含账号密码的公开图片地址。")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("图床外链端口格式无效。") from exc
    if parsed.scheme == "https" and port not in (None, 443):
        raise ValueError("HTTPS 图床外链不支持非常规端口。")
    if parsed.scheme == "http" and port not in (None, 80):
        raise ValueError("HTTP 图床外链不支持非常规端口。")

    host = parsed.hostname.rstrip(".").lower()
    if not host or host == "localhost" or host.endswith(_LOCAL_SUFFIXES):
        raise ValueError("图床外链不能指向本机或内网地址。")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not _HOST.fullmatch(host):
            raise ValueError("图床外链须使用合法的公网域名。")
    else:
        if not _public_ip(host):
            raise ValueError("图床外链不能指向本机、回环或私有网段 IP。")

    if parsed.scheme == "https":
        key = portrait_key(cleaned)
        if not key:
            raise ValueError("该图床外链未通过安全校验。")
        return cleaned, key
    return cleaned, sha256_text(cleaned)


def detect_image_format(raw_bytes: bytes) -> tuple[str, str]:
    """按文件头魔数严格校验上传图片，返回 (mime, canonical_ext)。"""
    if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
        raise ValueError("上传的图片内容不能为空。")
    data = bytes(raw_bytes)
    if len(data) > MAX_CUSTOM_PORTRAIT_BYTES:
        raise ValueError("图片大小超过 8 MB 上限，请压缩后再上传。")
    mime = _custom_image_type(data)
    if not mime or mime not in _MIME_TO_EXT:
        raise ValueError("仅支持 PNG、JPEG、WebP 或 GIF 格式的真实图片文件。")
    return mime, _MIME_TO_EXT[mime]


def _read_store(dossiers_dir: Path) -> dict[str, Any]:
    path = overrides_index_path(dossiers_dir)
    try:
        raw = filesystem_path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"targets": {}}
    try:
        data = json.loads(raw)
    except ValueError:
        return {"targets": {}}
    if not isinstance(data, dict) or not isinstance(data.get("targets"), dict):
        return {"targets": {}}
    return data


def _write_store(dossiers_dir: Path, data: dict[str, Any]) -> Path:
    path = assert_writable_path(overrides_index_path(dossiers_dir))
    payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _atomic_write(path, payload)
    return path


def _local_file_exists(dossiers_dir: Path, filename: object) -> bool:
    if not isinstance(filename, str) or not _SAFE_STORED_FILE.fullmatch(filename):
        return False
    base = resolve_local_path(custom_portraits_dir(dossiers_dir))
    candidate = resolve_local_path(base / filename)
    return candidate.parent == base and filesystem_path(candidate).is_file()


def _format_target(dossiers_dir: Path, target: str, record: dict[str, Any] | None) -> dict[str, Any]:
    raw_items = record.get("items") if isinstance(record, dict) and isinstance(record.get("items"), list) else []
    public_items: list[dict[str, Any]] = []
    index_map: dict[int, int] = {}
    for orig_idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if kind not in ("url", "local"):
            continue
        pkey = str(item.get("portraitKey") or "").strip()
        if not re.fullmatch(r"[a-f0-9]{64}", pkey):
            continue
        if kind == "local":
            if not _local_file_exists(dossiers_dir, item.get("file")):
                continue
            url_val = None
        else:
            url_val = item.get("url")
            if not isinstance(url_val, str) or not url_val.startswith(("http://", "https://")):
                continue
        entry = {
            "id": str(item.get("id") or f"po_{orig_idx}"),
            "kind": kind,
            "url": url_val,
            "key": pkey,
            "portraitKey": pkey,
            "title": str(item.get("title") or ""),
            "createdAt": str(item.get("createdAt") or ""),
        }
        index_map[orig_idx] = len(public_items)
        public_items.append(entry)

    raw_active = record.get("activeIndex") if isinstance(record, dict) else 0
    if not isinstance(raw_active, int) or isinstance(raw_active, bool):
        raw_active = 0
    if not public_items:
        active_index = 0
        active_item = None
    else:
        active_index = index_map.get(raw_active, 0)
        if not (0 <= active_index < len(public_items)):
            active_index = 0
        active_item = dict(public_items[active_index])

    external_urls = [it["url"] for it in public_items if it["kind"] == "url" and it.get("url")]
    return {
        "target": target,
        "hasOverride": bool(public_items),
        "activeIndex": active_index,
        "items": public_items,
        "active": active_item,
        "hasExternalUrl": bool(external_urls),
        "externalUrls": external_urls,
        "hasLocalOnly": bool(public_items) and not external_urls,
    }


def _cleanup_orphan_files(dossiers_dir: Path, store: dict[str, Any], candidates: set[str]) -> None:
    if not candidates:
        return
    referenced: set[str] = set()
    for rec in (store.get("targets") or {}).values():
        if not isinstance(rec, dict):
            continue
        for item in rec.get("items") or []:
            if isinstance(item, dict) and item.get("kind") == "local" and isinstance(item.get("file"), str):
                referenced.add(item["file"])
    orphan = candidates - referenced
    if not orphan:
        return
    base = resolve_local_path(custom_portraits_dir(dossiers_dir))
    for filename in orphan:
        if not _SAFE_STORED_FILE.fullmatch(filename):
            continue
        try:
            target = assert_writable_path(base / filename)
            if target.parent == base:
                filesystem_path(target).unlink(missing_ok=True)
        except (OSError, ValueError, RuntimeError):
            continue


def get_target_override(dossiers_dir: Path, target: str) -> dict[str, Any]:
    clean_target = validate_target(target)
    store = _read_store(dossiers_dir)
    record = (store.get("targets") or {}).get(clean_target)
    return _format_target(dossiers_dir, clean_target, record)


def all_overrides(dossiers_dir: Path) -> dict[str, dict[str, Any]]:
    store = _read_store(dossiers_dir)
    result: dict[str, dict[str, Any]] = {}
    for target, record in (store.get("targets") or {}).items():
        if not isinstance(target, str) or not target.strip():
            continue
        formatted = _format_target(dossiers_dir, target, record)
        if formatted["hasOverride"]:
            result[target] = formatted
    return result


def all_external_urls(dossiers_dir: Path) -> list[str]:
    seen: list[str] = []
    seen_set: set[str] = set()
    store = _read_store(dossiers_dir)
    for record in (store.get("targets") or {}).values():
        if not isinstance(record, dict):
            continue
        for item in record.get("items") or []:
            if not isinstance(item, dict) or item.get("kind") != "url":
                continue
            url = item.get("url")
            if isinstance(url, str) and url not in seen_set and _portrait_url(url) is not None:
                seen_set.add(url)
                seen.append(url)
    return seen


def custom_local_portraits(dossiers_dir: Path) -> list[LocalCustomPortrait]:
    store = _read_store(dossiers_dir)
    base = resolve_local_path(custom_portraits_dir(dossiers_dir))
    found: dict[str, LocalCustomPortrait] = {}
    for record in (store.get("targets") or {}).values():
        if not isinstance(record, dict):
            continue
        for item in record.get("items") or []:
            if not isinstance(item, dict) or item.get("kind") != "local":
                continue
            filename = item.get("file")
            pkey = item.get("portraitKey")
            if not isinstance(filename, str) or not _SAFE_STORED_FILE.fullmatch(filename):
                continue
            if not isinstance(pkey, str) or not re.fullmatch(r"[a-f0-9]{64}", pkey):
                continue
            expected_key = sha256_text(f"custom-portrait:{filename}")
            if pkey != expected_key or pkey in found:
                continue
            candidate = resolve_local_path(base / filename)
            if candidate.parent == base and filesystem_path(candidate).is_file():
                found[pkey] = LocalCustomPortrait(root=base, path=candidate, key=pkey)
    return list(found.values())


def add_url(
    dossiers_dir: Path,
    target: str,
    url: str,
    title: str = "",
    set_cover: bool = True,
) -> dict[str, Any]:
    clean_target = validate_target(target)
    clean_url, pkey = validate_external_url(url)
    clean_title = _clean_title(title)
    if type(set_cover) is not bool:
        set_cover = bool(set_cover)

    index_path = assert_writable_path(overrides_index_path(dossiers_dir))
    with _dossier_write_lock(index_path.parent):
        store = _read_store(dossiers_dir)
        targets = store.setdefault("targets", {})
        rec = targets.get(clean_target)
        if not isinstance(rec, dict) or not isinstance(rec.get("items"), list):
            rec = {"activeIndex": 0, "items": []}
            targets[clean_target] = rec
        items: list[dict[str, Any]] = rec["items"]
        existing_idx = next(
            (i for i, it in enumerate(items) if isinstance(it, dict) and it.get("kind") == "url" and it.get("url") == clean_url),
            None,
        )
        if existing_idx is not None:
            if clean_title:
                items[existing_idx]["title"] = clean_title
            chosen_idx = existing_idx
        else:
            items.append(
                {
                    "id": f"po_{uuid4().hex[:8]}",
                    "kind": "url",
                    "url": clean_url,
                    "file": None,
                    "mime": None,
                    "portraitKey": pkey,
                    "title": clean_title,
                    "createdAt": _now_iso(),
                }
            )
            chosen_idx = len(items) - 1
        if set_cover or len(items) == 1:
            rec["activeIndex"] = chosen_idx
        _write_store(dossiers_dir, store)
        return _format_target(dossiers_dir, clean_target, rec)


def upload_local(
    dossiers_dir: Path,
    target: str,
    raw_bytes: bytes,
    filename: str = "",
    title: str = "",
    set_cover: bool = True,
) -> dict[str, Any]:
    clean_target = validate_target(target)
    mime, ext = detect_image_format(raw_bytes)
    data = bytes(raw_bytes)
    clean_title = _clean_title(title)
    if not clean_title and isinstance(filename, str) and filename.strip():
        stem = Path(filename.replace("\\", "/").split("/")[-1]).stem
        clean_title = _clean_title(stem)[:40]
    if type(set_cover) is not bool:
        set_cover = bool(set_cover)

    saved_filename = f"{sha256_bytes(data)}{ext}"
    pkey = sha256_text(f"custom-portrait:{saved_filename}")
    base_dir = assert_writable_path(custom_portraits_dir(dossiers_dir))
    dest = assert_writable_path(base_dir / saved_filename)
    if dest.parent != base_dir:
        raise ValueError("立绘存储路径无效。")

    index_path = assert_writable_path(overrides_index_path(dossiers_dir))
    with _dossier_write_lock(index_path.parent):
        fs_dest = filesystem_path(dest)
        if not fs_dest.is_file() or fs_dest.read_bytes() != data:
            _atomic_write(dest, data)
        store = _read_store(dossiers_dir)
        targets = store.setdefault("targets", {})
        rec = targets.get(clean_target)
        if not isinstance(rec, dict) or not isinstance(rec.get("items"), list):
            rec = {"activeIndex": 0, "items": []}
            targets[clean_target] = rec
        items: list[dict[str, Any]] = rec["items"]
        existing_idx = next(
            (i for i, it in enumerate(items) if isinstance(it, dict) and it.get("kind") == "local" and it.get("portraitKey") == pkey),
            None,
        )
        if existing_idx is not None:
            if clean_title:
                items[existing_idx]["title"] = clean_title
            chosen_idx = existing_idx
        else:
            items.append(
                {
                    "id": f"po_{uuid4().hex[:8]}",
                    "kind": "local",
                    "url": None,
                    "file": saved_filename,
                    "mime": mime,
                    "portraitKey": pkey,
                    "title": clean_title,
                    "createdAt": _now_iso(),
                }
            )
            chosen_idx = len(items) - 1
        if set_cover or len(items) == 1:
            rec["activeIndex"] = chosen_idx
        _write_store(dossiers_dir, store)
        return _format_target(dossiers_dir, clean_target, rec)


def set_cover(
    dossiers_dir: Path,
    target: str,
    item_id: str | None = None,
    active_index: int | None = None,
) -> dict[str, Any]:
    clean_target = validate_target(target)
    index_path = assert_writable_path(overrides_index_path(dossiers_dir))
    with _dossier_write_lock(index_path.parent):
        store = _read_store(dossiers_dir)
        rec = (store.get("targets") or {}).get(clean_target)
        if not isinstance(rec, dict) or not rec.get("items"):
            raise FileNotFoundError("该角色尚未设置自定义立绘。")
        items = rec["items"]
        chosen = None
        if item_id is not None and str(item_id).strip():
            needle = str(item_id).strip()
            chosen = next((i for i, it in enumerate(items) if isinstance(it, dict) and it.get("id") == needle), None)
            if chosen is None:
                raise FileNotFoundError("未找到指定的自定义立绘。")
        elif active_index is not None:
            if type(active_index) is not int or not (0 <= active_index < len(items)):
                raise ValueError("立绘封面索引超出范围。")
            chosen = active_index
        else:
            raise ValueError("请指定要设为封面的立绘项。")
        rec["activeIndex"] = chosen
        _write_store(dossiers_dir, store)
        return _format_target(dossiers_dir, clean_target, rec)


def remove_item(dossiers_dir: Path, target: str, item_id: str) -> dict[str, Any]:
    clean_target = validate_target(target)
    needle = str(item_id or "").strip()
    if not needle:
        raise ValueError("请指定要删除的立绘项。")
    index_path = assert_writable_path(overrides_index_path(dossiers_dir))
    with _dossier_write_lock(index_path.parent):
        store = _read_store(dossiers_dir)
        targets = store.setdefault("targets", {})
        rec = targets.get(clean_target)
        if not isinstance(rec, dict) or not rec.get("items"):
            raise FileNotFoundError("该角色尚未设置自定义立绘。")
        items = rec["items"]
        idx = next((i for i, it in enumerate(items) if isinstance(it, dict) and it.get("id") == needle), None)
        if idx is None:
            raise FileNotFoundError("未找到指定的自定义立绘。")
        removed = items.pop(idx)
        removed_files = {removed["file"]} if removed.get("kind") == "local" and isinstance(removed.get("file"), str) else set()
        if not items:
            targets.pop(clean_target, None)
            rec = None
        else:
            active = rec.get("activeIndex", 0)
            if not isinstance(active, int) or isinstance(active, bool):
                active = 0
            if idx < active:
                active -= 1
            rec["activeIndex"] = max(0, min(active, len(items) - 1))
        _write_store(dossiers_dir, store)
        _cleanup_orphan_files(dossiers_dir, store, removed_files)
        return _format_target(dossiers_dir, clean_target, rec)


def reset_target(dossiers_dir: Path, target: str) -> dict[str, Any]:
    clean_target = validate_target(target)
    index_path = assert_writable_path(overrides_index_path(dossiers_dir))
    with _dossier_write_lock(index_path.parent):
        store = _read_store(dossiers_dir)
        targets = store.setdefault("targets", {})
        old = targets.pop(clean_target, None)
        removed_files: set[str] = set()
        if isinstance(old, dict):
            for item in old.get("items") or []:
                if isinstance(item, dict) and item.get("kind") == "local" and isinstance(item.get("file"), str):
                    removed_files.add(item["file"])
        if old is not None:
            _write_store(dossiers_dir, store)
            _cleanup_orphan_files(dossiers_dir, store, removed_files)
        return _format_target(dossiers_dir, clean_target, None)
