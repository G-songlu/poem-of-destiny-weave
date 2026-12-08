"""路径安全护栏、配置加载与哈希工具。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from pathlib import Path
from typing import Any


def filesystem_path(path: Path) -> Path:
    """文件操作使用 Windows 扩展路径。展示地址和路径比较仍用普通路径。"""
    if os.name != "nt":
        return path
    absolute = Path(os.path.abspath(path))
    value = str(absolute)
    if value.startswith("\\\\?\\"):
        return absolute
    if value.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + value[2:])
    return Path("\\\\?\\" + value)


def resolve_local_path(path: str | Path) -> Path:
    resolved = filesystem_path(Path(path)).resolve()
    if os.name == "nt":
        value = str(resolved)
        if value.upper().startswith("\\\\?\\UNC\\"):
            return Path("\\\\" + value[8:])
        if value.startswith("\\\\?\\"):
            return Path(value[4:])
    return resolved


PROJECT_ROOT = resolve_local_path(__file__).parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "sources.toml"
SOURCE_ROLES = (
    "official_worldbook", "candlc_framework", "primary_dlc", "char_archive_book",
    "chats_dir", "primary_chat", "settings_file", "database_worldbook", "haewood_db", "summary_worldbook",
)
ALLOWED_WRITE_ROOTS = (
    resolve_local_path(PROJECT_ROOT / "data"),
    resolve_local_path(PROJECT_ROOT / "dist"),
    resolve_local_path(PROJECT_ROOT / "tests"),
)


class SecurityViolationError(RuntimeError):
    """当尝试向受保护的酒馆原始目录（SillyTavern / TauriTavern）或项目工作区外写入时抛出。"""


class ProtectedEntryLockedError(PermissionError):
    """当尝试未经用户显式解锁而修改受保护的本地 OC 时抛出。"""


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """只读加载 sources.toml 配置。"""
    p = resolve_local_path(config_path or CONFIG_PATH)
    try:
        with filesystem_path(p).open("rb") as f:
            config = tomllib.load(f)
            if "tavern" in config:
                config.setdefault("tauritavern", config["tavern"])
            return config
    except FileNotFoundError as exc:
        if config_path is not None:
            raise
        raise ValueError("尚未接入本机酒馆。请在命定织谱目录运行 py -3 -X utf8 -m tools.tavern_setup --help。") from exc


def get_source_paths(cfg: dict[str, Any] | None = None) -> dict[str, Path]:
    """解析全部只读数据源的绝对路径；仅填 live_data_root 时自动发现官方卡/世界书与对应聊天目录。"""
    c = cfg or load_config()
    root = resolve_local_path((c.get("tauritavern") or c["tavern"])["live_data_root"])
    sources = c.get("sources") or {}
    paths: dict[str, Path] = {
        "live_data_root": root,
        **{role: resolve_local_path(root / sources[role]) for role in SOURCE_ROLES if sources.get(role)},
    }
    if "official_worldbook" not in paths or "chats_dir" not in paths:
        from src.core.worldbook_discovery import discover_chats_dir, discover_official_worldbook_path

        if "official_worldbook" not in paths:
            discovered_official = discover_official_worldbook_path(c)
            if discovered_official is not None:
                paths["official_worldbook"] = resolve_local_path(discovered_official)
        if "chats_dir" not in paths:
            discovered_chats = discover_chats_dir(c)
            if discovered_chats is not None:
                paths["chats_dir"] = resolve_local_path(discovered_chats)
    return paths


def resolve_active_chat(paths: dict[str, Path]) -> Path | None:
    from src.core.readonly_assets import file_info, regular_files
    from src.core.worldbook_discovery import chat_directories

    explicit = paths.get("primary_chat")
    if explicit and file_info(explicit):
        return explicit
    choices = []
    for directory in chat_directories(paths.get("chats_dir")):
        for path in regular_files(directory, "*.jsonl"):
            info = file_info(path)
            if info and info.st_size:
                choices.append((info.st_mtime_ns, path.name, path))
    return max(choices)[2] if choices else None


def source_role(role: str, paths: dict[str, Path]) -> str:
    """两个数据库配置名称共用同一来源，优先使用现行名称。"""
    if role in ("database_worldbook", "haewood_db"):
        return "database_worldbook" if "database_worldbook" in paths else "haewood_db"
    return role


def get_database_worldbook_path(paths: dict[str, Path]) -> Path | None:
    return paths.get("database_worldbook") or paths.get("haewood_db")


def require_source(paths: dict[str, Path], role: str, label: str) -> Path:
    """需要具体来源的入口提示玩家补齐本机配置。"""
    if (path := paths.get(role)) is None:
        raise FileNotFoundError(f"本机来源中缺少{label}。请在 config 目录中的 sources.toml 填写 {role}。")
    return path


def entry_name(title: str) -> str:
    return re.sub(r"^(?:\s*\[[^\]\n］]{1,60}[\]］])+\s*", "", title).strip()


def character_author(source: str, uid, title: str, config: dict) -> str | None:
    """Player-confirmed authorship must match the book family, entry ID and character name."""
    name = entry_name(title)
    for record in config.get("character_authorship", []):
        if record.get("source") == source and str(record.get("uid")) == str(uid) and record.get("name") == name:
            return record.get("author")
    return None


def is_protected_oc(entry_row: dict[str, Any], cfg: dict[str, Any] | None = None) -> tuple[bool, str]:
    """判断条目是否属于受默认只读保护锁守护的本地自建 OC。"""
    c = cfg or load_config()
    oc_cfg = c.get("protected_oc") or {}
    lock_local = bool(oc_cfg.get("lock_local_native", True))
    protected_names = [str(n) for n in (oc_cfg.get("protected_names") or []) if n]

    pid = str(entry_row.get("project_id") or "")
    cname = str(entry_row.get("character_name") or "")
    comment = str(entry_row.get("comment") or "")

    for pname in protected_names:
        if pname in cname or pname in comment:
            return True, f"命中受保护本地角色名录 ({pname})"
    if lock_local and pid == "LOCAL_NATIVE":
        return True, "属于本地自建角色 (LOCAL_NATIVE)"
    return False, ""


def assert_writable_path(target: str | Path) -> Path:
    """物理护栏：仅允许向项目内部的 data/、dist/、tests/ 目录写入，并严禁触碰酒馆原件目录。"""
    resolved = resolve_local_path(target)
    if filesystem_path(CONFIG_PATH).is_file():
        config = load_config()
        live_root = resolve_local_path((config.get("tauritavern") or config["tavern"])["live_data_root"])
        tests_root = resolve_local_path(PROJECT_ROOT / "tests")
        if not live_root.is_relative_to(tests_root):
            if resolved.is_relative_to(live_root):
                raise SecurityViolationError(f"禁止写入酒馆原件目录：{resolved}")
        elif resolved.is_relative_to(live_root):
            # 单元测试临时沙箱把伪造酒馆与 dossiers/dist 共置于同一临时目录时，精确保护酒馆子目录与原件路径
            protected_targets = [
                resolve_local_path(live_root / sub)
                for sub in ("worlds", "chats", "characters", "settings.json", "OpenAI Settings", "User Avatars")
            ]
            for raw_rel in (config.get("sources") or {}).values():
                if isinstance(raw_rel, str) and raw_rel.strip():
                    protected_targets.append(resolve_local_path(live_root / raw_rel.strip()))
            for pt in protected_targets:
                if resolved == pt or resolved.is_relative_to(pt):
                    raise SecurityViolationError(f"禁止写入酒馆原件目录：{resolved}")
    for allowed_root in ALLOWED_WRITE_ROOTS:
        if resolved == allowed_root or allowed_root in resolved.parents:
            return resolved
    raise SecurityViolationError(f"写入路径不在允许的项目目录 (data/dist/tests) 内: {resolved}")


def safe_write_text(target: str | Path, content: str) -> Path:
    """经过写保护校验的 UTF-8 写入函数。"""
    p = assert_writable_path(target)
    target = filesystem_path(p)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return p


def safe_write_json(target: str | Path, data: Any, indent: int = 2) -> Path:
    """经过写保护校验的 UTF-8 JSON 写入函数。"""
    text = json.dumps(data, ensure_ascii=False, indent=indent)
    return safe_write_text(target, text)


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(filesystem_path(path).read_bytes())
