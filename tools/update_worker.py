"""《命定织谱》独立脱离进程更新器。

仅依赖 Python 标准库与内置白名单/黑名单常量，避免升级过程中锁定或受替换中的项目模块影响。
严格执行：域名白名单 -> SHA-256 校验 -> 优雅等待旧服务退出 -> 事务备份与白名单替换 -> 失败自动回滚 -> 宿主技能同步 -> 重启服务。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any, Callable
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile

ALLOWED_DOWNLOAD_HOSTS: frozenset[str] = frozenset({
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "codeload.github.com",
    "release-assets.githubusercontent.com",
})
ALLOWED_INITIAL_HOSTS: frozenset[str] = frozenset({
    "github.com",
    "api.github.com",
    "objects.githubusercontent.com",
    "codeload.github.com",
})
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
PROTECTED_BLACKLIST_DIRS: frozenset[str] = frozenset({
    "data",
    "config",
    "dist",
    ".git",
    "references",
    "docs",
    "tests",
})
_SKILL_NAME = "mingding-dlc-studio"
_NO_WINDOW_KWARGS: dict[str, Any] = (
    {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    if os.name == "nt"
    else {}
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fs_path(path: Path) -> Path:
    if os.name != "nt":
        return path
    absolute = Path(os.path.abspath(path))
    value = str(absolute)
    if value.startswith("\\\\?\\"):
        return absolute
    if value.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + value[2:])
    return Path("\\\\?\\" + value)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    target = _fs_path(path)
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


def _write_status(status_file: Path | None, payload: dict[str, Any]) -> None:
    if status_file is None:
        return
    enriched = {**payload, "updatedAt": _utc_now_iso()}
    try:
        raw = (json.dumps(enriched, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        _atomic_write_bytes(status_file, raw)
    except OSError:
        return


def is_allowed_update_path(rel_posix: str) -> bool:
    """双重白名单 + 物理黑名单校验。"""
    if not isinstance(rel_posix, str) or not rel_posix or "\\" in rel_posix:
        return False
    path = PurePosixPath(rel_posix)
    if path.is_absolute() or not path.parts or path.as_posix() != rel_posix:
        return False
    if any(part in ("", ".", "..", "__pycache__") for part in path.parts):
        return False
    if path.suffix == ".pyc" or path.name == ".DS_Store":
        return False
    if rel_posix == "config/sources.example.toml":
        return True
    if path.parts[0] in PROTECTED_BLACKLIST_DIRS:
        return False
    if rel_posix in UPDATE_WHITELIST_FILES:
        return True
    return any(rel_posix.startswith(folder + "/") for folder in UPDATE_WHITELIST_DIRS)


def _is_allowed_url(url: str, hosts: frozenset[str]) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme.lower() == "https" and (parsed.hostname or "").lower() in hosts


class _SafeGitHubRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_allowed_url(newurl, ALLOWED_DOWNLOAD_HOSTS):
            raise ValueError("升级包跳转到了非官方允许域名，已安全中止。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download_archive(url: str, destination: Path, *, opener: Any = None, user_agent: str = "PoemOfDestinyWeave/Updater") -> str:
    if not _is_allowed_url(url, ALLOWED_INITIAL_HOSTS):
        raise ValueError("升级包下载地址不在官方 GitHub 白名单域名内，已拒绝下载。")
    http_opener = opener if opener is not None else build_opener(ProxyHandler(), _SafeGitHubRedirectHandler())
    request = Request(url, headers={"User-Agent": user_agent})
    digest = hashlib.sha256()
    with http_opener.open(request, timeout=30.0) as response, _fs_path(destination).open("wb") as out:
        while chunk := response.read(256 * 1024):
            digest.update(chunk)
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
    return digest.hexdigest()


def _extract_safe_zip(archive_path: Path, extract_dir: Path) -> Path:
    with ZipFile(_fs_path(archive_path), "r") as archive:
        members = archive.infolist()
        if not members:
            raise ValueError("升级压缩包为空。")
        for info in members:
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("升级压缩包包含不安全的符号链接。")
            raw_name = info.filename.replace("\\", "/")
            if info.is_dir():
                continue
            posix = PurePosixPath(raw_name)
            if posix.is_absolute() or any(part in ("..", "") for part in posix.parts):
                raise ValueError(f"升级压缩包包含非法路径：{raw_name}")
            target = extract_dir.joinpath(*posix.parts)
            target_fs = _fs_path(target)
            target_fs.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info, "r") as src, target_fs.open("wb") as dst:
                while chunk := src.read(256 * 1024):
                    dst.write(chunk)

    entries = [item for item in _fs_path(extract_dir).iterdir() if item.name != "__MACOSX"]
    if len(entries) == 1 and entries[0].is_dir():
        candidate = entries[0]
        if (candidate / "VERSION").is_file() or (candidate / "src").is_dir():
            return candidate
    return _fs_path(extract_dir)


def _collect_whitelisted_package_files(package_root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    root_fs = _fs_path(package_root)
    for item in sorted(root_fs.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(root_fs).as_posix()
        if is_allowed_update_path(rel):
            files[rel] = item
    return files


def _port_listening(port: int) -> bool:
    if not port or port <= 0:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream:
        stream.settimeout(0.25)
        return stream.connect_ex(("127.0.0.1", port)) == 0


def _request_graceful_server_shutdown(data_dir: Path, port: int, server_pid: int | None, *, sleep_fn: Callable[[float], None] = time.sleep) -> None:
    if not server_pid or server_pid == os.getpid():
        return
    runtime_dir = _fs_path(data_dir / "runtime")
    token: str | None = None
    if runtime_dir.is_dir():
        for state_file in runtime_dir.glob("studio-*.json"):
            try:
                info = json.loads(state_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if isinstance(info, dict) and info.get("pid") == server_pid and info.get("port") == port:
                candidate = info.get("token")
                if isinstance(candidate, str) and candidate:
                    token = candidate
                    break
    if token and port > 0:
        loopback = build_opener(ProxyHandler({}))
        req = Request(f"http://127.0.0.1:{port}/api/studio/shutdown", data=b"", headers={"X-Studio-Shutdown": token})
        try:
            with loopback.open(req, timeout=1.5):
                pass
        except (URLError, OSError):
            pass

    deadline = time.monotonic() + 5.0
    while port > 0 and _port_listening(port) and time.monotonic() < deadline:
        sleep_fn(0.2)


def _sync_hosts_standalone(project_root: Path, home_dir: Path | None) -> dict[str, Any]:
    """升级完成后同步三大已装宿主技能目录；绝不新建未装宿主目录，绝不强杀任何宿主进程。"""
    home = home_dir if home_dir is not None else Path.home()
    source_root = _fs_path(project_root / "skills" / _SKILL_NAME)
    files: dict[str, bytes] = {}
    if source_root.is_dir():
        for entry in sorted(source_root.rglob("*")):
            if not entry.is_file():
                continue
            rel = entry.relative_to(source_root).as_posix()
            if rel == "SKILL.md" or rel == "agents/openai.yaml" or (rel.startswith("references/") and rel.endswith(".md")):
                files[rel] = entry.read_bytes()

    hosts = (
        ("agy", home / ".gemini" / "config" / "skills" / _SKILL_NAME),
        ("codex", home / ".codex" / "skills" / _SKILL_NAME),
        ("dsh", home / ".dsh" / "skills" / _SKILL_NAME),
    )
    synced: list[str] = []
    skipped: list[str] = []
    dsh_refreshed = False

    for host_id, skill_dir in hosts:
        if host_id == "dsh":
            dsh_home = home / ".dsh"
            receipt = _fs_path(dsh_home / f".{_SKILL_NAME}" / "active.json")
            install_py = _fs_path(project_root / "integrations" / "dsh" / "install.py")
            if receipt.is_file() and install_py.is_file():
                try:
                    completed = subprocess.run(
                        [sys.executable, "-X", "utf8", str(install_py), "update-skill", "--dsh-home", str(dsh_home), "--deployment", str(project_root)],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        encoding="utf-8",
                        errors="replace",
                        **_NO_WINDOW_KWARGS,
                    )
                    if completed.returncode == 0:
                        dsh_refreshed = True
                        if _fs_path(skill_dir).is_dir():
                            synced.append(host_id)
                            continue
                except (OSError, subprocess.TimeoutExpired):
                    pass

        if _fs_path(skill_dir).is_dir():
            for rel, content in sorted(files.items()):
                dest = skill_dir / Path(rel)
                existing = _fs_path(dest)
                if existing.is_file():
                    try:
                        if existing.read_bytes() == content:
                            continue
                    except OSError:
                        pass
                _atomic_write_bytes(dest, content)
            synced.append(host_id)
        else:
            skipped.append(host_id)

    return {
        "syncedHosts": synced,
        "skippedHosts": skipped,
        "dshSidebarRefreshed": dsh_refreshed,
        "fileCount": len(files),
        "restartHint": "若正在使用 DSH / Codex，重开一次即可加载新版侧栏与新 MCP 工具。",
    }


def _spawn_restart(restart_command: list[str], cwd: Path) -> bool:
    if not restart_command:
        return False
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
    try:
        subprocess.Popen(restart_command, **kwargs)
        return True
    except OSError:
        return False


def _rollback_changes(
    project_root: Path,
    rollback_dir: Path,
    replaced_rels: list[str],
    added_rels: list[str],
) -> None:
    for rel in reversed(added_rels):
        target = _fs_path(project_root / Path(rel))
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
    for rel in reversed(replaced_rels):
        saved = _fs_path(rollback_dir / Path(rel))
        dest = project_root / Path(rel)
        if saved.is_file():
            try:
                _atomic_write_bytes(dest, saved.read_bytes())
            except OSError:
                pass


def run_update_job(
    job: dict[str, Any],
    *,
    opener: Any = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    write_file_fn: Callable[[Path, bytes], None] | None = None,
) -> dict[str, Any]:
    """执行单个 ZIP 原地升级任务；支持单测注入 opener 与 write_file_fn 校验 SHA-256 与事务回滚。"""
    project_root = Path(job["projectRoot"]).resolve()
    data_dir = Path(job.get("dataDir") or (project_root / "data")).resolve()
    home_dir = Path(job["homeDir"]).resolve() if job.get("homeDir") else Path.home()
    status_file = Path(job["statusFile"]).resolve() if job.get("statusFile") else (data_dir / "self_update_status.json")
    target_version = str(job.get("targetVersion") or "").strip()
    download_url = str(job.get("downloadUrl") or "").strip()
    expected_sha256 = str(job.get("expectedSha256") or "").strip().lower()
    backup_path = str(job.get("backupPath") or "")
    port = int(job.get("port") or 0)
    server_pid = job.get("serverPid")
    restart_command = job.get("restartCommand")
    skip_restart = bool(job.get("skipRestart", False))

    writer = write_file_fn if write_file_fn is not None else _atomic_write_bytes

    _write_status(status_file, {
        "phase": "downloading",
        "mode": "zip_release",
        "targetVersion": target_version,
        "backupPath": backup_path,
        "message": f"正在下载 v{target_version or '新版'} 安装包……",
    })

    scratch_parent = _fs_path(data_dir)
    scratch_parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(dir=scratch_parent, prefix=".self-update-work-") as scratch_str:
        scratch = Path(scratch_str)
        archive_path = scratch / "release.zip"
        try:
            actual_sha256 = _download_archive(download_url, archive_path, opener=opener)
        except Exception as exc:
            msg = f"下载升级包失败：{exc}"
            _write_status(status_file, {
                "phase": "failed",
                "mode": "zip_release",
                "targetVersion": target_version,
                "backupPath": backup_path,
                "error": "download_failed",
                "message": msg,
            })
            return {"ok": False, "error": "download_failed", "message": msg}

        if expected_sha256 and actual_sha256.lower() != expected_sha256:
            msg = "升级包校验指纹（SHA-256）不匹配，已安全中止升级，现有文件未受影响。"
            _write_status(status_file, {
                "phase": "failed",
                "mode": "zip_release",
                "targetVersion": target_version,
                "backupPath": backup_path,
                "error": "sha256_mismatch",
                "actualSha256": actual_sha256,
                "expectedSha256": expected_sha256,
                "message": msg,
            })
            return {
                "ok": False,
                "error": "sha256_mismatch",
                "actualSha256": actual_sha256,
                "expectedSha256": expected_sha256,
                "message": msg,
            }

        _write_status(status_file, {
            "phase": "extracting",
            "mode": "zip_release",
            "targetVersion": target_version,
            "backupPath": backup_path,
            "message": "校验通过，正在校验并解包程序文件……",
        })

        extract_dir = scratch / "extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)
        try:
            package_root = _extract_safe_zip(archive_path, extract_dir)
            incoming_files = _collect_whitelisted_package_files(package_root)
        except (BadZipFile, OSError, ValueError) as exc:
            msg = f"解压或校验升级包失败：{exc}"
            _write_status(status_file, {
                "phase": "failed",
                "mode": "zip_release",
                "targetVersion": target_version,
                "backupPath": backup_path,
                "error": "extract_failed",
                "message": msg,
            })
            return {"ok": False, "error": "extract_failed", "message": msg}

        if not incoming_files or ("VERSION" not in incoming_files and not any(rel.startswith("src/") for rel in incoming_files)):
            msg = "升级包中缺少有效的程序文件，已中止替换。"
            _write_status(status_file, {
                "phase": "failed",
                "mode": "zip_release",
                "targetVersion": target_version,
                "backupPath": backup_path,
                "error": "invalid_package",
                "message": msg,
            })
            return {"ok": False, "error": "invalid_package", "message": msg}

        _write_status(status_file, {
            "phase": "replacing",
            "mode": "zip_release",
            "targetVersion": target_version,
            "backupPath": backup_path,
            "message": "正在安全替换程序文件（您的档案、配置与导出保持原样）……",
        })

        _request_graceful_server_shutdown(data_dir, port, server_pid, sleep_fn=sleep_fn)

        rollback_dir = scratch / "rollback"
        rollback_dir.mkdir(parents=True, exist_ok=True)
        replaced_rels: list[str] = []
        added_rels: list[str] = []

        try:
            for rel, src_path in sorted(incoming_files.items()):
                if not is_allowed_update_path(rel):
                    continue
                dest_path = project_root / Path(rel)
                dest_fs = _fs_path(dest_path)
                if dest_fs.is_file():
                    saved_path = rollback_dir / Path(rel)
                    _atomic_write_bytes(saved_path, dest_fs.read_bytes())
                    replaced_rels.append(rel)
                else:
                    added_rels.append(rel)
                writer(dest_path, _fs_path(src_path).read_bytes())
        except Exception as exc:
            _rollback_changes(project_root, rollback_dir, replaced_rels, added_rels)
            msg = f"替换程序文件时出错，已自动回滚还原到升级前状态：{exc}"
            _write_status(status_file, {
                "phase": "failed",
                "mode": "zip_release",
                "targetVersion": target_version,
                "backupPath": backup_path,
                "rolledBack": True,
                "error": "replace_failed",
                "message": msg,
            })
            return {"ok": False, "rolledBack": True, "error": "replace_failed", "message": msg}

    host_sync = _sync_hosts_standalone(project_root, home_dir)
    restarted = False
    if not skip_restart and isinstance(restart_command, list) and restart_command:
        restarted = _spawn_restart([str(part) for part in restart_command], project_root)

    version_file = _fs_path(project_root / "VERSION")
    new_version = version_file.read_text(encoding="utf-8").strip().lstrip("vV") if version_file.is_file() else target_version
    result = {
        "ok": True,
        "phase": "completed",
        "mode": "zip_release",
        "currentVersion": new_version,
        "targetVersion": target_version or new_version,
        "replacedCount": len(replaced_rels),
        "addedCount": len(added_rels),
        "backupPath": backup_path,
        "hostSync": host_sync,
        "restarted": restarted,
        "message": f"已完成升级至 v{new_version}，您的所有档案与配置均已完好保留。",
    }
    _write_status(status_file, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="《命定织谱》独立安全更新器")
    parser.add_argument("--job", type=Path, required=True, help="更新任务 JSON 文件路径")
    args = parser.parse_args()
    job_path = _fs_path(args.job)
    if not job_path.is_file():
        print("找不到更新任务文件。", file=sys.stderr)
        return 1
    job = json.loads(job_path.read_text(encoding="utf-8"))
    result = run_update_job(job)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
