"""本地服务版本与启动器专用的有序重启协议。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from src.core.safety import PROJECT_ROOT, assert_writable_path, filesystem_path

SERVICE_NAME = "mingding-dlc-studio"
PROJECT_ID = hashlib.sha256(os.path.normcase(str(PROJECT_ROOT.resolve())).encode("utf-8")).hexdigest()


def build_fingerprint() -> str:
    root = filesystem_path(PROJECT_ROOT)
    files = list((root / "src").rglob("*.py"))
    files.extend(path for path in (root / "web").rglob("*") if path.is_file())
    files.append(root / "node_helper" / "parse_ejs.mjs")
    files.append(root / "node_helper" / "vendor" / "acorn.mjs")
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_LOOPBACK = build_opener(ProxyHandler({}), _NoRedirect())


def _request(url: str, path: str, *, token: str | None = None) -> dict:
    request = Request(url + path)
    if token is not None:
        request = Request(url + path, data=b"", headers={"X-Studio-Shutdown": token})
    with _LOOPBACK.open(request, timeout=1.5) as response:
        return json.loads(response.read(4096))


def studio_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/"


def port_is_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream:
        stream.settimeout(0.3)
        return stream.connect_ex(("127.0.0.1", port)) == 0


def probe(port: int) -> dict | None:
    try:
        report = _request(studio_url(port), "api/studio/status")
    except (URLError, OSError, ValueError):
        return None
    if (
        isinstance(report, dict)
        and report.get("service") == SERVICE_NAME
        and report.get("project") == PROJECT_ID
        and report.get("port") == port
        and re.fullmatch(r"[0-9a-f]{32}", str(report.get("instance")))
    ):
        return report
    return None


def _state_path(instance: str) -> Path:
    return filesystem_path(assert_writable_path(PROJECT_ROOT / "data" / "runtime" / f"studio-{instance}.json"))


@dataclass(frozen=True)
class StudioRuntime:
    port: int
    build: str
    instance: str = field(default_factory=lambda: secrets.token_hex(16))
    token: str = field(default_factory=lambda: secrets.token_hex(32), repr=False)

    def status(self) -> dict:
        return {
            "service": SERVICE_NAME,
            "project": PROJECT_ID,
            "port": self.port,
            "build": self.build,
            "pid": os.getpid(),
            "instance": self.instance,
        }

    def publish(self) -> None:
        path = _state_path(self.instance)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            json.dump({**self.status(), "token": self.token}, handle)

    def remove(self) -> None:
        _state_path(self.instance).unlink(missing_ok=True)

    def authorized(self, token: str) -> bool:
        return token.isascii() and secrets.compare_digest(token, self.token)


def request_restart(port: int, status: dict) -> None:
    path = _state_path(status["instance"])
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        token = state.pop("token")
        if state != status or not re.fullmatch(r"[0-9a-f]{64}", token):
            raise ValueError("本地服务的身份在检查期间发生了变化")
        response = _request(studio_url(port), "api/studio/shutdown", token=token)
        if response != {"stopping": True}:
            raise ValueError("本地服务没有接受停机请求")
    except (URLError, OSError, ValueError, TypeError, KeyError) as exc:
        raise RuntimeError("无法确认本地服务已接受有序停机，未启动第二个实例。") from exc

    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not path.exists():
            return
        time.sleep(0.1)
    raise RuntimeError("本地服务仍在完成当前操作。请稍后再启动，避免同时写入项目数据。")
