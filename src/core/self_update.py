"""《命定织谱》自身版本检查（GitHub Releases）、一键原地安全升级与三宿主技能同步。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import ProxyHandler, Request, build_opener
from zipfile import ZIP_DEFLATED, ZipFile

from src.core.safety import PROJECT_ROOT, filesystem_path, resolve_local_path

GITHUB_REPO = "G-songlu/poem-of-destiny-weave"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
CACHE_TTL_SECONDS = 24 * 3600

UPDATE_WHITELIST_FILES: frozenset[str] = frozenset({
    "VERSION",
    "README.md",
    "LICENSE",
    "start_ui.bat",
    "启动命定织谱（无黑框）.vbs",
    "一键创建桌面快捷方式.bat",
    "config/sources.example.toml",
})
UPDATE_WHITELIST_DIRS: tuple[str, ...] = (
    "src",
    "web",
    "skills",
    "node_helper",
    "tools",
    "integrations",
    "assets/showcase",
)
UPDATE_WHITELIST_PATHS: tuple[str, ...] = (
    "VERSION",
    "README.md",
    "LICENSE",
    "start_ui.bat",
    "启动命定织谱（无黑框）.vbs",
    "一键创建桌面快捷方式.bat",
    "config/sources.example.toml",
    "src/",
    "web/",
    "skills/",
    "node_helper/",
    "tools/",
    "integrations/",
    "assets/showcase/",
)
PROTECTED_BLACKLIST_DIRS: frozenset[str] = frozenset({
    "data",
    "config",
    "dist",
    ".git",
    "references",
    "docs",
})
ALLOWED_DOWNLOAD_HOSTS: frozenset[str] = frozenset({
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "codeload.github.com",
})

_SETTINGS_FILENAME = "self_update_settings.json"
_CACHE_FILENAME = "self_update_cache.json"
_STATUS_FILENAME = "self_update_status.json"
_JOB_FILENAME = "self_update_job.json"
_SKILL_NAME = "mingding-dlc-studio"
_MAX_RELEASE_NOTES_CHARS = 2400
_SHA256_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
_NO_WINDOW_KWARGS: dict[str, Any] = (
    {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    if os.name == "nt"
    else {}
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_root(project_root: Path | None) -> Path:
    return resolve_local_path(project_root or PROJECT_ROOT)


def _resolve_data_dir(project_root: Path | None, data_dir: Path | None) -> Path:
    if data_dir is not None:
        return resolve_local_path(data_dir)
    return _resolve_root(project_root) / "data"


def _resolve_home_dir(home_dir: Path | None) -> Path:
    return resolve_local_path(home_dir or Path.home())


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    target = filesystem_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False) as handle:
        temp = Path(handle.name)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _atomic_write_bytes(path, raw)


def _read_json_file(path: Path) -> dict[str, Any] | None:
    target = filesystem_path(path)
    if not target.is_file():
        return None
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else None
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None


def is_allowed_update_path(rel_posix: str) -> bool:
    """双重白名单 + 黑名单校验：仅允许安全程序路径，物理拒绝 data/config/dist/.git/docs/references/tests。"""
    if not isinstance(rel_posix, str) or not rel_posix or "\\" in rel_posix:
        return False
    path = PurePosixPath(rel_posix)
    if path.is_absolute() or not path.parts or path.as_posix() != rel_posix:
        return False
    if any(part in ("", ".", "..", "__pycache__") for part in path.parts):
        return False
    if path.suffix == ".pyc" or path.name == ".DS_Store":
        return False
    # 唯一允许从 config/ 更新的示例模板；其余 config/* 本地私有配置全部硬拒绝。
    if rel_posix == "config/sources.example.toml":
        return True
    if path.parts[0] in PROTECTED_BLACKLIST_DIRS or path.parts[0] == "tests":
        return False
    if rel_posix in UPDATE_WHITELIST_FILES:
        return True
    return any(rel_posix.startswith(folder + "/") for folder in UPDATE_WHITELIST_DIRS)


def is_allowed_download_url(url: str) -> bool:
    """仅允许官方 GitHub HTTPS 下载域名。"""
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() != "https":
        return False
    host = (parsed.hostname or "").lower()
    return host in ALLOWED_DOWNLOAD_HOSTS


def read_current_version(project_root: Path | None = None) -> str:
    """读取根目录 VERSION 文件；异常时回退 1.0.0。"""
    version_file = filesystem_path(_resolve_root(project_root) / "VERSION")
    try:
        text = version_file.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return "1.0.0"
    cleaned = text.lstrip("vV").strip()
    if not cleaned or not re.match(r"^\d+(?:\.\d+)*", cleaned):
        return "1.0.0"
    return cleaned


def parse_semver(v: str) -> tuple[int, ...]:
    """解析语义化版本号，安全去掉前缀 v/V，返回至少三段整数元组。"""
    raw = str(v or "").strip().lstrip("vV").strip()
    if not raw:
        return (0, 0, 0)
    core = re.split(r"[-+\s]", raw, maxsplit=1)[0]
    parts = [segment for segment in core.split(".") if segment != ""]
    numbers: list[int] = []
    for part in parts:
        match = re.match(r"^(\d+)", part)
        if not match:
            break
        numbers.append(int(match.group(1)))
    if not numbers:
        return (0, 0, 0)
    while len(numbers) < 3:
        numbers.append(0)
    return tuple(numbers)


def is_newer_version(remote: str, local: str) -> bool:
    """判断远程版本是否严格高于本地版本。"""
    remote_parts = parse_semver(remote)
    local_parts = parse_semver(local)
    max_len = max(len(remote_parts), len(local_parts))
    padded_remote = remote_parts + (0,) * (max_len - len(remote_parts))
    padded_local = local_parts + (0,) * (max_len - len(local_parts))
    return padded_remote > padded_local


def detect_install_mode(project_root: Path | None = None) -> dict[str, Any]:
    """检测当前目录安装形态：zip_release / git_clean / git_dirty。"""
    root = _resolve_root(project_root)
    git_marker = filesystem_path(root / ".git")
    if not git_marker.exists():
        return {
            "mode": "zip_release",
            "canAutoApply": True,
            "reason": "独立压缩包安装模式，支持一键安全替换升级。",
        }
    try:
        completed = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=3,
            encoding="utf-8",
            errors="replace",
            **_NO_WINDOW_KWARGS,
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return {
            "mode": "zip_release",
            "canAutoApply": True,
            "reason": "独立压缩包安装模式，支持一键安全替换升级。",
        }
    if completed.returncode != 0:
        return {
            "mode": "zip_release",
            "canAutoApply": True,
            "reason": "独立压缩包安装模式，支持一键安全替换升级。",
        }
    if not (completed.stdout or "").strip():
        return {
            "mode": "git_clean",
            "canAutoApply": True,
            "reason": "Git 洁净仓库模式，支持一键快进拉取更新。",
        }
    return {
        "mode": "git_dirty",
        "canAutoApply": False,
        "reason": "检测到本地有未提交的代码修改，为防止覆盖您的改动已自动锁定一键升级；您仍可查看新版日志或手动同步。",
    }


def load_update_settings(data_dir: Path | None = None) -> dict[str, Any]:
    """读取自动更新开关配置，默认每日自动检查开启。"""
    base = _resolve_data_dir(None, data_dir)
    loaded = _read_json_file(base / _SETTINGS_FILENAME) or {}
    return {"autoCheckEnabled": bool(loaded.get("autoCheckEnabled", True))}


def save_update_settings(settings: dict[str, Any], data_dir: Path | None = None) -> dict[str, Any]:
    """持久化自动更新开关配置。"""
    base = _resolve_data_dir(None, data_dir)
    normalized = {"autoCheckEnabled": bool((settings or {}).get("autoCheckEnabled", True))}
    _atomic_write_json(base / _SETTINGS_FILENAME, normalized)
    return normalized


def _extract_release_assets(payload: dict[str, Any]) -> tuple[str, str]:
    assets = payload.get("assets")
    zip_url = ""
    sha256_url = ""
    if isinstance(assets, list):
        zip_name = ""
        for item in assets:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            url = str(item.get("browser_download_url") or "").strip()
            if not url:
                continue
            lower = name.lower()
            if lower.endswith(".zip") and not zip_url:
                zip_url = url
                zip_name = lower
            elif (lower.endswith(".sha256") or lower.endswith(".sha256.txt") or "sha256" in lower) and not sha256_url:
                sha256_url = url
        # 优先匹配与所选 ZIP 同前缀的 .sha256 文件。
        if zip_name:
            for item in assets:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip().lower()
                url = str(item.get("browser_download_url") or "").strip()
                if url and name in {f"{zip_name}.sha256", f"{zip_name}.sha256.txt"}:
                    sha256_url = url
                    break
    if not zip_url:
        zip_url = str(payload.get("zipball_url") or "").strip()
    return zip_url, sha256_url


def _format_release_notes(body: Any) -> str:
    text = str(body or "").strip()
    if len(text) <= _MAX_RELEASE_NOTES_CHARS:
        return text
    return text[:_MAX_RELEASE_NOTES_CHARS].rstrip() + "\n……"


def _build_status_payload(
    *,
    current_version: str,
    install_info: dict[str, Any],
    settings: dict[str, Any],
    cache: dict[str, Any] | None,
    offline: bool = False,
    from_cache: bool = False,
    checked_network: bool = False,
    message: str = "",
) -> dict[str, Any]:
    cache = cache or {}
    latest_version = str(cache.get("latestVersion") or "").strip().lstrip("vV")
    has_update = bool(latest_version and is_newer_version(latest_version, current_version))
    checked_epoch = cache.get("checkedAtEpoch")
    cache_stale = (
        not isinstance(checked_epoch, (int, float))
        or (time.time() - float(checked_epoch)) >= CACHE_TTL_SECONDS
    )
    return {
        "currentVersion": current_version,
        "latestVersion": latest_version,
        "releaseName": str(cache.get("releaseName") or ""),
        "releaseNotes": str(cache.get("releaseNotes") or ""),
        "releaseUrl": str(cache.get("releaseUrl") or ""),
        "publishedAt": str(cache.get("publishedAt") or ""),
        "downloadUrl": str(cache.get("downloadUrl") or ""),
        "sha256Url": str(cache.get("sha256Url") or ""),
        "expectedSha256": str(cache.get("expectedSha256") or ""),
        "checkedAt": str(cache.get("checkedAt") or ""),
        "hasUpdate": has_update,
        "installMode": install_info["mode"],
        "canAutoApply": bool(install_info["canAutoApply"]),
        "installModeReason": install_info["reason"],
        "autoCheckEnabled": bool(settings["autoCheckEnabled"]),
        "offline": offline,
        "fromCache": from_cache,
        "checkedNetwork": checked_network,
        "cacheStale": cache_stale,
        "message": message,
    }


def check_for_updates(
    *,
    force: bool = False,
    project_root: Path | None = None,
    data_dir: Path | None = None,
    timeout: float = 5.0,
    opener: Any = None,
) -> dict[str, Any]:
    """查询 GitHub Releases 最新版本；支持 24h 缓存、代理自动遵循与断网静默降级。"""
    root = _resolve_root(project_root)
    base_data = _resolve_data_dir(root, data_dir)
    current_version = read_current_version(root)
    install_info = detect_install_mode(root)
    settings = load_update_settings(base_data)
    cache_path = base_data / _CACHE_FILENAME
    cache = _read_json_file(cache_path)

    if not force and not settings["autoCheckEnabled"]:
        return _build_status_payload(
            current_version=current_version,
            install_info=install_info,
            settings=settings,
            cache=cache,
            offline=False,
            from_cache=True,
            checked_network=False,
            message="已关闭每日自动检查，可随时手动点击检查更新。",
        )

    now = time.time()
    if not force and isinstance(cache, dict):
        checked_epoch = cache.get("checkedAtEpoch")
        if isinstance(checked_epoch, (int, float)) and (now - float(checked_epoch)) < CACHE_TTL_SECONDS:
            return _build_status_payload(
                current_version=current_version,
                install_info=install_info,
                settings=settings,
                cache=cache,
                offline=False,
                from_cache=True,
                checked_network=False,
                message="",
            )

    effective_timeout = max(0.5, min(float(timeout), 5.0))
    http_opener = opener if opener is not None else build_opener(ProxyHandler())
    request = Request(
        LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"PoemOfDestinyWeave/{current_version}",
        },
    )
    try:
        with http_opener.open(request, timeout=effective_timeout) as response:
            raw = response.read(512 * 1024)
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("GitHub 发布信息格式异常")
    except HTTPError as exc:
        code = exc.code
        exc.close()
        if code == 404:
            note = "尚未检测到公开发布的新版本，当前版本已是最新。"
        elif code in (403, 429):
            note = "版本查询过于频繁，请稍后再试。"
        else:
            note = f"暂时无法连接到版本发布页（状态 {code}），已保留本地记录。"
        return _build_status_payload(
            current_version=current_version,
            install_info=install_info,
            settings=settings,
            cache=cache,
            offline=True,
            from_cache=bool(cache),
            checked_network=True,
            message=note,
        )
    except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return _build_status_payload(
            current_version=current_version,
            install_info=install_info,
            settings=settings,
            cache=cache,
            offline=True,
            from_cache=bool(cache),
            checked_network=True,
            message="当前无法连接到网络，已保留本地记录，不影响离线使用。",
        )

    tag_name = str(payload.get("tag_name") or "").strip()
    latest_version = tag_name.lstrip("vV").strip()
    download_url, sha256_url = _extract_release_assets(payload)
    new_cache = {
        "latestVersion": latest_version,
        "tagName": tag_name,
        "releaseName": str(payload.get("name") or tag_name or ""),
        "releaseNotes": _format_release_notes(payload.get("body")),
        "releaseUrl": str(payload.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases"),
        "publishedAt": str(payload.get("published_at") or ""),
        "downloadUrl": download_url,
        "sha256Url": sha256_url,
        "expectedSha256": "",
        "checkedAt": _utc_now_iso(),
        "checkedAtEpoch": now,
    }
    try:
        _atomic_write_json(cache_path, new_cache)
    except OSError:
        pass

    result = _build_status_payload(
        current_version=current_version,
        install_info=install_info,
        settings=settings,
        cache=new_cache,
        offline=False,
        from_cache=False,
        checked_network=True,
        message="",
    )
    if result["hasUpdate"]:
        result["message"] = f"发现新版本 v{latest_version}。"
    else:
        result["message"] = "当前已是最新版本。"
    return result


def _host_definitions(home: Path) -> tuple[dict[str, Any], ...]:
    return (
        {
            "id": "agy",
            "label": "AGY",
            "skillDir": home / ".gemini" / "config" / "skills" / _SKILL_NAME,
            "displayPath": f"~/.gemini/config/skills/{_SKILL_NAME}",
        },
        {
            "id": "codex",
            "label": "Codex",
            "skillDir": home / ".codex" / "skills" / _SKILL_NAME,
            "displayPath": f"~/.codex/skills/{_SKILL_NAME}",
        },
        {
            "id": "dsh",
            "label": "DSH",
            "skillDir": home / ".dsh" / "skills" / _SKILL_NAME,
            "dshHome": home / ".dsh",
            "displayPath": f"~/.dsh/skills/{_SKILL_NAME}",
        },
    )


def detect_installed_hosts(home_dir: Path | None = None) -> list[dict[str, Any]]:
    """探测本机已安装《命定织谱》技能的三大宿主（AGY / Codex / DSH）。"""
    home = _resolve_home_dir(home_dir)
    results: list[dict[str, Any]] = []
    for item in _host_definitions(home):
        skill_dir: Path = item["skillDir"]
        installed = filesystem_path(skill_dir).is_dir()
        entry: dict[str, Any] = {
            "id": item["id"],
            "label": item["label"],
            "installed": installed,
            "displayPath": item["displayPath"],
        }
        if item["id"] == "dsh":
            dsh_home: Path = item["dshHome"]
            entry["hostRootPresent"] = filesystem_path(dsh_home).is_dir()
        results.append(entry)
    return results


def _collect_source_skill_files(project_root: Path) -> dict[str, bytes]:
    source_root = filesystem_path(project_root / "skills" / _SKILL_NAME)
    if not source_root.is_dir():
        return {}
    collected: dict[str, bytes] = {}
    for entry in sorted(source_root.rglob("*")):
        if not entry.is_file():
            continue
        rel = entry.relative_to(source_root).as_posix()
        if rel == "SKILL.md" or rel == "agents/openai.yaml" or (rel.startswith("references/") and rel.endswith(".md")):
            collected[rel] = entry.read_bytes()
    return collected


def _sync_skill_files_to_dir(target_dir: Path, files: dict[str, bytes]) -> int:
    written = 0
    for rel, content in sorted(files.items()):
        dest = target_dir / Path(rel)
        existing = filesystem_path(dest)
        if existing.is_file():
            try:
                if existing.read_bytes() == content:
                    continue
            except OSError:
                pass
        _atomic_write_bytes(dest, content)
        written += 1
    return written


def sync_installed_host_skills(
    project_root: Path | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """仅对已存在的 AGY / Codex / DSH 技能目录原子同步全部技能文件，绝不新建未装宿主目录，绝不强杀宿主。"""
    root = _resolve_root(project_root)
    home = _resolve_home_dir(home_dir)
    files = _collect_source_skill_files(root)
    synced_hosts: list[str] = []
    skipped_hosts: list[str] = []
    dsh_sidebar_refreshed = False

    for item in _host_definitions(home):
        host_id = item["id"]
        skill_dir: Path = item["skillDir"]
        if host_id == "dsh":
            dsh_home: Path = item["dshHome"]
            receipt = filesystem_path(dsh_home / f".{_SKILL_NAME}" / "active.json")
            install_script = filesystem_path(root / "integrations" / "dsh" / "install.py")
            if receipt.is_file() and install_script.is_file():
                try:
                    completed = subprocess.run(
                        [
                            sys.executable,
                            "-X",
                            "utf8",
                            str(install_script),
                            "update-skill",
                            "--dsh-home",
                            str(dsh_home),
                            "--deployment",
                            str(root),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        encoding="utf-8",
                        errors="replace",
                        **_NO_WINDOW_KWARGS,
                    )
                    if completed.returncode == 0:
                        dsh_sidebar_refreshed = True
                        if filesystem_path(skill_dir).is_dir():
                            synced_hosts.append(host_id)
                            continue
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if filesystem_path(skill_dir).is_dir():
                if files:
                    _sync_skill_files_to_dir(skill_dir, files)
                synced_hosts.append(host_id)
            else:
                skipped_hosts.append(host_id)
            continue

        if filesystem_path(skill_dir).is_dir():
            if files:
                _sync_skill_files_to_dir(skill_dir, files)
            synced_hosts.append(host_id)
        else:
            skipped_hosts.append(host_id)

    return {
        "syncedHosts": synced_hosts,
        "skippedHosts": skipped_hosts,
        "dshSidebarRefreshed": dsh_sidebar_refreshed,
        "fileCount": len(files),
        "restartHint": "若正在使用 DSH / Codex，重开一次即可加载新版侧栏与新 MCP 工具。",
    }


def _create_fallback_data_snapshot(backup_path: Path, data_dir: Path) -> None:
    target = filesystem_path(backup_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data_root = filesystem_path(data_dir)
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        if data_root.is_dir():
            for item in sorted(data_root.rglob("*")):
                if not item.is_file():
                    continue
                rel = item.relative_to(data_root).as_posix()
                if rel.startswith("update-backups/") or item.suffix in {".tmp", ".sqlite-wal", ".sqlite-shm"}:
                    continue
                archive.write(item, arcname=f"data/{rel}")


def _create_pre_update_backup(project_root: Path, data_dir: Path, current_version: str) -> Path:
    from src.core import studio_backup

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    safe_ver = re.sub(r"[^0-9A-Za-z._-]", "_", current_version)
    backup_dir = data_dir / "update-backups"
    filesystem_path(backup_dir).mkdir(parents=True, exist_ok=True)
    candidate = backup_dir / f"pre-update-v{safe_ver}-{stamp}.zip"
    counter = 1
    while filesystem_path(candidate).exists():
        candidate = backup_dir / f"pre-update-v{safe_ver}-{stamp}-{counter}.zip"
        counter += 1
    try:
        studio_backup.create_backup(candidate, workspace=project_root, with_program=False)
    except FileNotFoundError:
        # 尚未配置本地来源配置文件的纯净工作区，降级为纯数据目录快照。
        _create_fallback_data_snapshot(candidate, data_dir)
    return candidate


def _fetch_expected_sha256(sha256_url: str, *, current_version: str, opener: Any = None) -> str:
    if not sha256_url or not is_allowed_download_url(sha256_url):
        return ""
    http_opener = opener if opener is not None else build_opener(ProxyHandler())
    request = Request(sha256_url, headers={"User-Agent": f"PoemOfDestinyWeave/{current_version}"})
    try:
        with http_opener.open(request, timeout=5.0) as response:
            text = response.read(4096).decode("utf-8", errors="replace")
    except (URLError, TimeoutError, OSError):
        return ""
    match = _SHA256_RE.search(text)
    return match.group(1).lower() if match else ""


def _spawn_detached_worker(worker_script: Path, job_file: Path, cwd: Path) -> None:
    cmd = [sys.executable, "-X", "utf8", str(worker_script), "--job", str(job_file)]
    kwargs: dict[str, Any] = {
        "cwd": str(cwd),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, **kwargs)


def apply_update(
    *,
    confirmed: bool = False,
    port: int = 18473,
    server_pid: int | None = None,
    project_root: Path | None = None,
    data_dir: Path | None = None,
    home_dir: Path | None = None,
    dry_run: bool = False,
    opener: Any = None,
) -> dict[str, Any]:
    """执行一键原地安全升级：需显式 confirmed=True，git_dirty 自动拦停，升级前强制备份。"""
    if confirmed is not True:
        raise ValueError("升级前需要您显式确认（confirmed=True）。")

    root = _resolve_root(project_root)
    base_data = _resolve_data_dir(root, data_dir)
    home = _resolve_home_dir(home_dir)
    install_info = detect_install_mode(root)

    if install_info["mode"] == "git_dirty":
        return {
            "ok": False,
            "blocked": True,
            "blockedReason": "git_dirty",
            "installMode": "git_dirty",
            "message": install_info["reason"],
        }

    status = _build_status_payload(
        current_version=read_current_version(root),
        install_info=install_info,
        settings=load_update_settings(base_data),
        cache=_read_json_file(base_data / _CACHE_FILENAME),
    )
    if not status["latestVersion"] or not status["hasUpdate"]:
        status = check_for_updates(force=True, project_root=root, data_dir=base_data, opener=opener)

    if status.get("offline") and not status.get("hasUpdate"):
        return {
            "ok": False,
            "offline": True,
            "currentVersion": status["currentVersion"],
            "latestVersion": status["latestVersion"],
            "message": status.get("message") or "当前无法连接网络获取新版，已取消升级。",
        }
    if not status.get("hasUpdate"):
        return {
            "ok": False,
            "upToDate": True,
            "currentVersion": status["currentVersion"],
            "latestVersion": status["latestVersion"],
            "message": "当前已是最新版本，无需升级。",
        }

    current_version = status["currentVersion"]
    target_version = status["latestVersion"]
    backup_path = _create_pre_update_backup(root, base_data, current_version)
    status_file = base_data / _STATUS_FILENAME

    if install_info["mode"] == "git_clean":
        if dry_run:
            return {
                "ok": True,
                "mode": "git_clean",
                "started": True,
                "dryRun": True,
                "backupPath": str(backup_path),
                "targetVersion": target_version,
                "statusFile": str(status_file),
                "message": f"已完成 Git 洁净仓库升级预检，目标版本 v{target_version}。",
            }
        try:
            completed = subprocess.run(
                ["git", "pull", "--ff-only"],
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=30,
                encoding="utf-8",
                errors="replace",
                **_NO_WINDOW_KWARGS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            _atomic_write_json(status_file, {
                "phase": "failed",
                "mode": "git_clean",
                "targetVersion": target_version,
                "backupPath": str(backup_path),
                "message": f"拉取新版本超时或失败：{exc}",
                "updatedAt": _utc_now_iso(),
            })
            return {
                "ok": False,
                "mode": "git_clean",
                "backupPath": str(backup_path),
                "message": "拉取新版本超时或失败，原有文件未受影响，请稍后重试。",
            }
        if completed.returncode != 0:
            _atomic_write_json(status_file, {
                "phase": "failed",
                "mode": "git_clean",
                "targetVersion": target_version,
                "backupPath": str(backup_path),
                "message": "Git 无法自动快进更新，已保持现有版本。",
                "updatedAt": _utc_now_iso(),
            })
            return {
                "ok": False,
                "mode": "git_clean",
                "backupPath": str(backup_path),
                "message": "无法自动快进拉取新版本，已保留现有文件，请检查分支状态后手动同步。",
            }
        host_sync = sync_installed_host_skills(project_root=root, home_dir=home)
        new_version = read_current_version(root)
        _atomic_write_json(status_file, {
            "phase": "completed",
            "mode": "git_clean",
            "currentVersion": new_version,
            "targetVersion": target_version,
            "backupPath": str(backup_path),
            "hostSync": host_sync,
            "needsRestart": True,
            "message": f"已更新至 v{new_version}，重新启动服务即可生效。",
            "updatedAt": _utc_now_iso(),
        })
        return {
            "ok": True,
            "mode": "git_clean",
            "started": True,
            "completed": True,
            "backupPath": str(backup_path),
            "targetVersion": target_version,
            "currentVersion": new_version,
            "statusFile": str(status_file),
            "hostSync": host_sync,
            "needsRestart": True,
            "message": f"已拉取新版本并同步已装宿主技能，重新启动服务后生效。",
        }

    # zip_release 模式：校验下载域名白名单，写出任务单并脱离进程启动 update_worker.py。
    download_url = str(status.get("downloadUrl") or "").strip()
    if not is_allowed_download_url(download_url):
        raise ValueError("安装包下载地址不在官方 GitHub 白名单域名内，已拒绝下载。")

    expected_sha256 = str(status.get("expectedSha256") or "").strip().lower()
    if not expected_sha256 and status.get("sha256Url"):
        expected_sha256 = _fetch_expected_sha256(
            str(status["sha256Url"]),
            current_version=current_version,
            opener=opener,
        )

    job_file = base_data / _JOB_FILENAME
    job_payload: dict[str, Any] = {
        "projectRoot": str(root),
        "dataDir": str(base_data),
        "homeDir": str(home),
        "currentVersion": current_version,
        "targetVersion": target_version,
        "downloadUrl": download_url,
        "expectedSha256": expected_sha256,
        "backupPath": str(backup_path),
        "statusFile": str(status_file),
        "serverPid": server_pid,
        "port": int(port),
        "restartCommand": [sys.executable, "-X", "utf8", "-m", "src.launcher", "--port", str(int(port)), "--no-open", "--no-dialog"],
        "createdAt": _utc_now_iso(),
    }
    _atomic_write_json(status_file, {
        "phase": "queued",
        "mode": "zip_release",
        "currentVersion": current_version,
        "targetVersion": target_version,
        "backupPath": str(backup_path),
        "message": f"已创建升级备份，准备下载 v{target_version} 安装包……",
        "updatedAt": _utc_now_iso(),
    })
    _atomic_write_json(job_file, job_payload)

    worker_script = root / "tools" / "update_worker.py"
    if not dry_run:
        if not filesystem_path(worker_script).is_file():
            raise FileNotFoundError("缺少后台更新程序 tools/update_worker.py。")
        _spawn_detached_worker(worker_script, job_file, root)

    return {
        "ok": True,
        "mode": "zip_release",
        "started": True,
        "dryRun": dry_run,
        "backupPath": str(backup_path),
        "targetVersion": target_version,
        "statusFile": str(status_file),
        "jobFile": str(job_file),
        "message": f"正在后台升级到 v{target_version}，完成后将自动重启服务。",
    }


def get_update_status(
    project_root: Path | None = None,
    data_dir: Path | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """汇总给使用指南弹窗展示的完整只读状态。"""
    root = _resolve_root(project_root)
    base_data = _resolve_data_dir(root, data_dir)
    current_version = read_current_version(root)
    install_info = detect_install_mode(root)
    settings = load_update_settings(base_data)
    cache = _read_json_file(base_data / _CACHE_FILENAME)
    last_job = _read_json_file(base_data / _STATUS_FILENAME)

    payload = _build_status_payload(
        current_version=current_version,
        install_info=install_info,
        settings=settings,
        cache=cache,
        offline=False,
        from_cache=bool(cache),
        checked_network=False,
        message="",
    )
    payload["detectedHosts"] = detect_installed_hosts(home_dir)
    payload["lastJobStatus"] = last_job
    return payload
