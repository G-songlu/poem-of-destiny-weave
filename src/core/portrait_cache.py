"""Serve raster portraits from the current worldbooks and selected Tavern persona."""

from __future__ import annotations

import hashlib
import http.client
import io
import ipaddress
import json
import os
import re
import socket
import ssl
import stat
import subprocess
from base64 import b64encode
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from queue import SimpleQueue
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore, Event, Lock, Thread, Timer
from time import monotonic
from urllib.parse import SplitResult, parse_qs, quote, unquote, unquote_to_bytes, urljoin, urlsplit
from urllib.request import getproxies, proxy_bypass
from weakref import WeakValueDictionary

from src.core.safety import assert_writable_path, filesystem_path, resolve_local_path

_KEY = re.compile(r"[0-9a-f]{64}")
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", re.I | re.ASCII)
_LOCAL_SUFFIXES = (".local", ".localhost", ".internal", ".home.arpa")
_TRANSITION_NETWORKS = tuple(ipaddress.ip_network(prefix) for prefix in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16"))
_MAX_IMAGE_BYTES = 12 * 1024 * 1024
_MAX_CUSTOM_IMAGE_BYTES = 8 * 1024 * 1024
_CUSTOM_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
_DOWNLOAD_TIMEOUT = 9.0
_CONNECT_TIMEOUT = 2.5
_READ_IDLE_TIMEOUT = 2.5
_QUEUE_TIMEOUT = 2.0
_RETRY_DELAY = 8.0
_THUMBNAIL_TIMEOUT = 4.0
_WARM_INTERVAL = 0.12
_DNS_WORKERS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="portrait-dns")
_DNS_SLOTS = BoundedSemaphore(8)
_REDIRECTS = {301, 302, 303, 307, 308}
_IMAGE_ACCEPT = "image/jpeg,image/png,image/webp,image/gif,image/avif"
_SYSTEM_DRAWING_MIMES = frozenset({"image/jpeg", "image/png", "image/gif"})
_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36"
_FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")
_PROXY_DNS_HOSTS = frozenset({"files.catbox.moe", "img.mijiha.com", "i.ibb.co", "pic1.imgdb.cn", "img.remit.ee"})


class PortraitUnavailable(RuntimeError):
    """A registered portrait cannot currently be returned."""


def _public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.scope_id or any(ip in network for network in _TRANSITION_NETWORKS) or ip.is_site_local:
            return False
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved)


def _portrait_url(value: object) -> SplitResult | None:
    if not isinstance(value, str) or not value or len(value) > 2048 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return None
    try:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None or url.password is not None:
            return None
        default_port = 443 if url.scheme == "https" else 80
        if url.port not in (None, default_port):
            return None
        host = url.hostname.rstrip(".")
        lower_host = host.lower()
        if not lower_host or lower_host == "localhost" or lower_host.endswith(_LOCAL_SUFFIXES):
            return None
        try:
            public = _public_ip(host)
        except ValueError:
            public = bool(_HOST.fullmatch(host)) and not lower_host.endswith(_LOCAL_SUFFIXES)
        return url if public else None
    except ValueError:
        return None


def portrait_key(url: str | None) -> str:
    """Create a stable identifier for a usable source URL. This does not register it."""
    if url is None or _portrait_url(url) is None:
        return ""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


_UNSAFE_AVATAR_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]|[ .]$')
_RESERVED_AVATAR_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]) *(?:\.|$)", re.I)


def _local_file(root: Path, path: Path) -> tuple[Path, tuple[int, ...]]:
    resolved = resolve_local_path(path)
    if not resolved.is_relative_to(root):
        raise ValueError("酒馆人设文件超出配置目录。")
    info = filesystem_path(resolved).stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("酒馆人设文件不可读取。")
    return resolved, (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)


@dataclass(frozen=True)
class LocalPersonaPortrait:
    root: Path
    path: Path
    stamp: tuple[int, ...]
    username: str | None
    description: str | None = None

    @property
    def key(self) -> str:
        return hashlib.sha256(repr(("tavern-persona", str(self.path), self.stamp)).encode("utf-8")).hexdigest()

    def read(self) -> tuple[bytes, str]:
        try:
            resolved, stamp = _local_file(self.root, self.path)
            if resolved.parent != self.root or stamp != self.stamp or stamp[-1] > _MAX_IMAGE_BYTES:
                raise ValueError("酒馆人设立绘已更换或不可读取。")
            with filesystem_path(resolved).open("rb") as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or stamp != (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size):
                    raise ValueError("酒馆人设立绘已更换或不可读取。")
                raw = source.read(_MAX_IMAGE_BYTES + 1)
            if len(raw) <= _MAX_IMAGE_BYTES and (mime := _image_type(raw)):
                return raw, mime
        except (OSError, ValueError, RuntimeError):
            pass
        raise PortraitUnavailable("酒馆人设立绘暂不可读取。")


@dataclass(frozen=True)
class LocalCustomPortrait:
    root: Path
    path: Path
    key: str

    def read(self) -> tuple[bytes, str]:
        try:
            resolved_root = resolve_local_path(self.root)
            resolved, stamp = _local_file(resolved_root, self.path)
            if resolved.parent != resolved_root or not (0 < stamp[-1] <= _MAX_CUSTOM_IMAGE_BYTES):
                raise ValueError("自定义立绘文件不可读取。")
            with filesystem_path(resolved).open("rb") as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or stamp != (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size):
                    raise ValueError("自定义立绘文件已变化或不可读取。")
                raw = source.read(_MAX_CUSTOM_IMAGE_BYTES + 1)
            if 0 < len(raw) <= _MAX_CUSTOM_IMAGE_BYTES and (mime := _custom_image_type(raw)):
                return raw, mime
        except (OSError, ValueError, RuntimeError):
            pass
        raise PortraitUnavailable("自定义立绘暂不可读取。")


def persona_avatar_filename(reference: object) -> str | None:
    """Accept local Tavern avatar references only; never resolve a URL from a player turn."""
    if not isinstance(reference, str) or not reference or any(ord(char) < 32 for char in reference):
        return None
    try:
        url = urlsplit(reference)
    except ValueError:
        return None
    if url.scheme or url.netloc or url.fragment:
        return None
    if url.path == "/thumbnail":
        params = parse_qs(url.query, keep_blank_values=True)
        if params.get("type") != ["persona"] or len(params.get("file", [])) != 1:
            return None
        filename = params["file"][0]
    elif not url.query:
        filename = unquote(url.path)
        if filename.startswith("/User Avatars/"):
            filename = filename[len("/User Avatars/"):]
    else:
        return None
    if (not filename or _UNSAFE_AVATAR_NAME.search(filename) or _RESERVED_AVATAR_NAME.match(filename)
            or Path(filename).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}):
        return None
    return filename


def named_persona_portrait(
    root: Path,
    filename: str,
    username: str | None = None,
    *,
    description: str | None = None,
) -> LocalPersonaPortrait | None:
    if not isinstance(filename, str) or not filename or _UNSAFE_AVATAR_NAME.search(filename) or _RESERVED_AVATAR_NAME.match(filename):
        return None
    directory = root / "User Avatars"
    path = directory / filename
    try:
        if resolve_local_path(directory) != directory:
            return None
        resolved, stamp = _local_file(directory, path)
        if resolved.parent == directory and 0 < stamp[-1] <= _MAX_IMAGE_BYTES:
            return LocalPersonaPortrait(directory, path, stamp, username, description)
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _clean_persona_name(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[^\r\n<>]{1,120}", value.strip()):
        return value.strip()
    return None


def _normalize_avatar_candidate(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if cleaned.startswith(("/User Avatars/", "/thumbnail")):
        return persona_avatar_filename(cleaned)
    return cleaned


def _extract_persona_description(value: dict, filename: str | None) -> str | None:
    power_user = value.get("power_user") if isinstance(value.get("power_user"), dict) else {}
    descriptions = power_user.get("persona_descriptions") if isinstance(power_user.get("persona_descriptions"), dict) else {}
    if filename and filename in descriptions:
        entry = descriptions[filename]
        if isinstance(entry, dict):
            raw = entry.get("description")
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
        elif isinstance(entry, str) and entry.strip():
            return entry.strip()
    for key in ("persona_description", "description"):
        raw = value.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _persona_candidates_from_settings(value: dict) -> tuple[list[tuple[str, str | None, str | None]], str | None, str | None]:
    """解析 TauriTavern persona-state.json 或原版 SillyTavern settings.json 中的人设头像、名称与简介。"""
    power_user = value.get("power_user") if isinstance(value.get("power_user"), dict) else {}
    personas = power_user.get("personas") if isinstance(power_user.get("personas"), dict) else {}
    top_username = _clean_persona_name(value.get("username")) or _clean_persona_name(value.get("name1"))

    raw_avatars: list[str] = []
    for raw in (value.get("user_avatar"), power_user.get("default_persona")):
        normalized = _normalize_avatar_candidate(raw)
        if normalized and normalized not in raw_avatars:
            raw_avatars.append(normalized)
    if top_username and personas:
        for avatar_key, persona_name in personas.items():
            if _clean_persona_name(persona_name) == top_username:
                normalized = _normalize_avatar_candidate(avatar_key)
                if normalized and normalized not in raw_avatars:
                    raw_avatars.append(normalized)

    candidates: list[tuple[str, str | None, str | None]] = []
    for filename in raw_avatars:
        mapped_name = _clean_persona_name(personas.get(filename)) if filename in personas else None
        resolved_name = mapped_name or top_username
        desc = _extract_persona_description(value, filename)
        candidates.append((filename, resolved_name, desc))

    fallback_desc = _extract_persona_description(value, raw_avatars[0] if raw_avatars else None)
    return candidates, top_username, fallback_desc


def local_persona_metadata(root: Path, settings_file: Path | None = None) -> dict | None:
    """读取当前酒馆人设元数据（同时兼容 TauriTavern persona-state.json 与原版 SillyTavern settings.json）。"""
    fallback_username: str | None = None
    fallback_avatar: str | None = None
    fallback_description: str | None = None
    for candidate in dict.fromkeys((root / "settings" / "persona-state.json", settings_file, root / "settings.json")):
        if candidate is None:
            continue
        try:
            settings, _ = _local_file(root, candidate)
            value = json.loads(filesystem_path(settings).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, RuntimeError):
            continue
        if not isinstance(value, dict):
            continue
        avatars, top_name, top_desc = _persona_candidates_from_settings(value)
        if fallback_username is None and top_name:
            fallback_username = top_name
        if fallback_description is None and top_desc:
            fallback_description = top_desc
        for filename, resolved_name, desc in avatars:
            effective_name = resolved_name or fallback_username
            effective_desc = desc or fallback_description
            if fallback_avatar is None:
                fallback_avatar = filename
            if effective_name and fallback_username is None:
                fallback_username = effective_name
            if effective_desc and fallback_description is None:
                fallback_description = effective_desc
            portrait = named_persona_portrait(root, filename, effective_name, description=effective_desc)
            if portrait is not None:
                return {
                    "username": portrait.username,
                    "avatar": filename,
                    "description": portrait.description,
                    "portrait": portrait,
                }
    if fallback_username or fallback_avatar or fallback_description:
        return {
            "username": fallback_username,
            "avatar": fallback_avatar,
            "description": fallback_description,
            "portrait": None,
        }
    return None


def local_persona_portrait(root: Path, settings_file: Path | None = None) -> LocalPersonaPortrait | None:
    """Find the configured avatar beneath the current Tavern account directory."""
    meta = local_persona_metadata(root, settings_file)
    return meta["portrait"] if meta else None


def _remaining(deadline: float) -> float:
    left = deadline - monotonic()
    if left <= 0:
        raise TimeoutError("立绘请求已超时。")
    return left


def _resolve_addresses(host: str, port: int, deadline: float) -> list[tuple]:
    dns_deadline = min(deadline, monotonic() + 1.5)
    if not _DNS_SLOTS.acquire(timeout=_remaining(dns_deadline)):
        raise TimeoutError("立绘域名解析已超时。")
    try:
        pending = _DNS_WORKERS.submit(socket.getaddrinfo, host, port, socket.AF_UNSPEC, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    except Exception:
        _DNS_SLOTS.release()
        raise
    pending.add_done_callback(lambda _: _DNS_SLOTS.release())
    try:
        result = pending.result(timeout=_remaining(dns_deadline))
    except TimeoutError:
        pending.cancel()
        raise
    return list(dict.fromkeys((family, kind, protocol, address) for family, kind, protocol, _, address in result))


def _public_address(entry: tuple, *, port: int = 443) -> bool:
    family, _, _, address = entry
    return address[1] == port and (
        family == socket.AF_INET or (family == socket.AF_INET6 and address[3] == 0)
    ) and _public_ip(address[0])


def _fake_address(entry: tuple, *, port: int = 443) -> bool:
    family, _, _, address = entry
    return family == socket.AF_INET and address[1] == port and ipaddress.ip_address(address[0]) in _FAKE_IP_NETWORK


def _resolve_public_addresses(host: str, deadline: float, *, port: int = 443) -> list[tuple]:
    addresses = _resolve_addresses(host, port, deadline)
    if not addresses or not all(_public_address(entry, port=port) for entry in addresses):
        raise PortraitUnavailable("立绘域名未解析到可访问的公网地址。")
    return addresses


def _open_transport(address: tuple, deadline: float) -> socket.socket:
    family, kind, protocol, target = address
    transport = socket.socket(family, kind, protocol)
    try:
        transport.settimeout(min(2.0, _remaining(deadline)))
        transport.connect(target)
    except BaseException:
        transport.close()
        raise
    return transport


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, address: tuple, deadline: float):
        super().__init__(host, port=80, timeout=_remaining(deadline))
        self.address = address
        self.deadline = deadline

    def connect(self):
        transport = _open_transport(self.address, self.deadline)
        transport.settimeout(min(_CONNECT_TIMEOUT, _remaining(self.deadline)))
        self.sock = transport


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, address: tuple, deadline: float):
        super().__init__(host, port=443, timeout=_remaining(deadline))
        self.address = address
        self.deadline = deadline

    def connect(self):
        transport = _open_transport(self.address, self.deadline)
        try:
            # Keep the original hostname for certificate checks and SNI. Only the validated address is dialed.
            transport.settimeout(min(_CONNECT_TIMEOUT, _remaining(self.deadline)))
            self.sock = self._context.wrap_socket(transport, server_hostname=self.host)
        except BaseException:
            transport.close()
            raise


@dataclass(frozen=True)
class _Proxy:
    host: str
    port: int
    secure: bool
    authorization: str | None = field(repr=False)

    @property
    def loopback(self) -> bool:
        try:
            return ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            return self.host == "localhost"


def _system_proxy(host: str) -> _Proxy | None:
    proxies = getproxies()
    value = proxies.get("https") or proxies.get("http") or proxies.get("all")
    if not value or proxy_bypass(host):
        return None
    try:
        url = urlsplit(value if "://" in value else "http://" + value)
        if url.scheme not in ("http", "https") or not url.hostname:
            return None
        port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
        authorization = None
        if url.username is not None:
            credentials = unquote_to_bytes(url.username) + b":" + unquote_to_bytes(url.password or "")
            authorization = "Basic " + b64encode(credentials).decode("ascii")
        return _Proxy(url.hostname.rstrip("."), port, url.scheme == "https", authorization)
    except (ValueError, UnicodeError):
        return None


class _TLSOverTLS:
    """The origin TLS session inside the verified TLS stream to an HTTPS proxy."""

    def __init__(self, transport: ssl.SSLSocket, context: ssl.SSLContext, host: str):
        self._transport = transport
        self._incoming = ssl.MemoryBIO()
        self._outgoing = ssl.MemoryBIO()
        self._tls = context.wrap_bio(self._incoming, self._outgoing, server_hostname=host)
        self._readers = 0
        self._closed = False
        self._exchange(self._tls.do_handshake)

    def _exchange(self, operation, *args):
        while True:
            try:
                result = operation(*args)
            except ssl.SSLWantReadError:
                expecting_input = True
            except ssl.SSLWantWriteError:
                expecting_input = False
            else:
                self._flush()
                return result
            self._flush()
            if expecting_input:
                incoming = self._transport.recv(16 * 1024)
                if incoming:
                    self._incoming.write(incoming)
                elif self._incoming.eof:
                    raise ssl.SSLEOFError("HTTPS proxy closed the TLS tunnel.")
                else:
                    self._incoming.write_eof()

    def _flush(self):
        if pending := self._outgoing.read():
            self._transport.sendall(pending)

    def recv_into(self, buffer):
        try:
            return self._exchange(self._tls.read, len(buffer), buffer)
        except (ssl.SSLZeroReturnError, ssl.SSLEOFError):
            return 0

    def sendall(self, data):
        pending = memoryview(data)
        while pending:
            pending = pending[self._exchange(self._tls.write, pending):]

    def makefile(self, mode):
        # HTTPConnection may close its socket before HTTPResponse finishes reading.
        self._readers += 1
        return io.BufferedReader(socket.SocketIO(self, mode))

    def _decref_socketios(self):
        self._readers -= 1
        if self._closed and not self._readers:
            self._transport.close()

    def shutdown(self, how):
        self._transport.shutdown(how)

    def settimeout(self, timeout):
        self._transport.settimeout(timeout)

    def close(self):
        self._closed = True
        if not self._readers:
            self._transport.close()


class _ProxyHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, proxy: _Proxy, target: str, deadline: float):
        super().__init__(host, port=443, timeout=_remaining(deadline))
        self.proxy = proxy
        self.target = target
        self.deadline = deadline

    def connect(self):
        for entry in _resolve_addresses(self.proxy.host, self.proxy.port, self.deadline):
            if self.proxy.loopback and not ipaddress.ip_address(entry[3][0]).is_loopback:
                continue
            try:
                self._connect_to_proxy(entry)
                return
            except (OSError, http.client.HTTPException):
                continue
        raise OSError("系统代理无法连接立绘图床。")

    def _connect_to_proxy(self, address: tuple):
        transport = _open_transport(address, self.deadline)
        timer = None
        try:
            transport.settimeout(_remaining(self.deadline))
            if self.proxy.secure:
                transport = self._context.wrap_socket(transport, server_hostname=self.proxy.host)
            authority = f"[{self.target}]:443" if ":" in self.target else f"{self.target}:443"
            headers = {"Host": authority}
            if self.proxy.authorization:
                headers["Proxy-Authorization"] = self.proxy.authorization
            self.set_tunnel(self.target, port=443, headers=headers)
            self.sock = transport
            timer = Timer(_remaining(self.deadline), _abort, (transport,))
            timer.daemon = True
            timer.start()
            self._tunnel()
            self._tunnel_host = None  # The subsequent GET Host header uses the origin, not the pinned IP.
            if self.proxy.secure:
                self.sock = _TLSOverTLS(transport, self._context, self.host)
            else:
                transport.settimeout(_remaining(self.deadline))
                self.sock = self._context.wrap_socket(transport, server_hostname=self.host)
        except BaseException:
            self.sock = None
            transport.close()
            raise
        finally:
            if timer is not None:
                timer.cancel()


class _ProxyHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, proxy: _Proxy, target: str, deadline: float):
        super().__init__(host, port=80, timeout=_remaining(deadline))
        self.proxy = proxy
        self.target = target
        self.deadline = deadline

    def connect(self):
        for entry in _resolve_addresses(self.proxy.host, self.proxy.port, self.deadline):
            if self.proxy.loopback and not ipaddress.ip_address(entry[3][0]).is_loopback:
                continue
            try:
                self._connect_to_proxy(entry)
                return
            except (OSError, http.client.HTTPException):
                continue
        raise OSError("系统代理无法连接立绘图床。")

    def _connect_to_proxy(self, address: tuple):
        transport = _open_transport(address, self.deadline)
        timer = None
        try:
            transport.settimeout(_remaining(self.deadline))
            if self.proxy.secure:
                context = ssl.create_default_context()
                transport = context.wrap_socket(transport, server_hostname=self.proxy.host)
            authority = f"[{self.target}]:80" if ":" in self.target else f"{self.target}:80"
            headers = {"Host": authority}
            if self.proxy.authorization:
                headers["Proxy-Authorization"] = self.proxy.authorization
            self.set_tunnel(self.target, port=80, headers=headers)
            self.sock = transport
            timer = Timer(_remaining(self.deadline), _abort, (transport,))
            timer.daemon = True
            timer.start()
            self._tunnel()
            self._tunnel_host = None
            transport.settimeout(_remaining(self.deadline))
            self.sock = transport
        except BaseException:
            self.sock = None
            transport.close()
            raise
        finally:
            if timer is not None:
                timer.cancel()


def _connect(host: str, deadline: float, *, scheme: str = "https") -> http.client.HTTPConnection:
    is_http = scheme == "http"
    port = 80 if is_http else 443
    proxy_conn_cls = _ProxyHTTPConnection if is_http else _ProxyHTTPSConnection
    direct_conn_cls = _PinnedHTTPConnection if is_http else _PinnedHTTPSConnection
    proxy = _system_proxy(host)
    if proxy is None:
        addresses = _resolve_public_addresses(host, deadline, port=port) if is_http else _resolve_public_addresses(host, deadline)
    else:
        trusted_proxy_dns = proxy.loopback and host in _PROXY_DNS_HOSTS
        try:
            resolved = _resolve_addresses(host, port, deadline)
        except (socket.gaierror, TimeoutError):
            if not trusted_proxy_dns:
                raise
            resolved = []
        addresses = [entry for entry in resolved if _public_address(entry, port=port)]
        # Only the local proxy may resolve a known image host with Fake-IP answers.
        # All other origins (including redirects) must CONNECT to a validated numeric address.
        requires_proxy_dns = not resolved or len(addresses) < len(resolved)
        proxy_resolves = trusted_proxy_dns and requires_proxy_dns and all(
            _public_address(entry, port=port) or _fake_address(entry, port=port) for entry in resolved
        )
        if requires_proxy_dns and not proxy_resolves:
            raise PortraitUnavailable("立绘域名未解析到可访问的公网地址。")
        proxy_deadline = min(deadline, monotonic() + _CONNECT_TIMEOUT)
        targets = [host] if proxy_resolves else [entry[3][0] for entry in addresses]
        for target in targets:
            try:
                connection = proxy_conn_cls(host, proxy, target, proxy_deadline)
                connection.connect()
                return connection
            except (OSError, http.client.HTTPException):
                if monotonic() >= proxy_deadline:
                    break

    last_error = None
    for address in addresses:
        connection = direct_conn_cls(host, address, deadline)
        try:
            connection.connect()
        except OSError as exc:
            last_error = exc
        else:
            return connection
    raise OSError("立绘图床连接失败。") from last_error


def _abort(transport: socket.socket) -> None:
    try:
        transport.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _custom_image_type(data: bytes) -> str | None:
    """严格按文件头魔数识别允许上传的本地立绘格式（PNG/JPEG/WebP/GIF）。"""
    if len(data) < 12:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 16:
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 14:
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _image_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")) and data.endswith(b";") and len(data) > 14:
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP" and int.from_bytes(data[4:8], "little") + 8 == len(data):
        return "image/webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis") and len(data) > 24:
        return "image/avif"
    return None


_GIF_FALLBACK_MAX_BYTES = min(_MAX_IMAGE_BYTES, 4 * 1024 * 1024)

_SAFE_DECLARED_IMAGE_TYPES = frozenset({
    "image/jpeg", "image/jpg", "image/png", "image/gif", "image/webp", "image/avif",
    "", "application/octet-stream", "binary/octet-stream",
})


def _extract_first_gif_frame(data: bytes) -> bytes | None:
    """Extract the first complete frame from a GIF stream prefix as a standalone single-frame GIF."""
    if len(data) < 14 or not data.startswith((b"GIF87a", b"GIF89a")):
        return None
    packed = data[10]
    pos = 13 + (3 * (1 << ((packed & 0x07) + 1)) if packed & 0x80 else 0)
    if pos > len(data):
        return None
    while pos < len(data):
        block = data[pos]
        if block == 0x21:
            if pos + 2 >= len(data):
                return None
            pos += 2
            while True:
                if pos >= len(data):
                    return None
                sub_len = data[pos]
                pos += 1
                if sub_len == 0:
                    break
                pos += sub_len
                if pos > len(data):
                    return None
        elif block == 0x2C:
            if pos + 10 > len(data):
                return None
            img_packed = data[pos + 9]
            pos += 10 + (3 * (1 << ((img_packed & 0x07) + 1)) if img_packed & 0x80 else 0)
            if pos >= len(data):
                return None
            pos += 1  # LZW minimum code size
            while True:
                if pos >= len(data):
                    return None
                sub_len = data[pos]
                pos += 1
                if sub_len == 0:
                    break
                pos += sub_len
                if pos > len(data):
                    return None
            return data[:pos] + b";"
        else:
            return None
    return None


def _try_oversized_gif_first_frame(prefix: bytes) -> tuple[bytes, str] | None:
    frame = _extract_first_gif_frame(prefix[:_GIF_FALLBACK_MAX_BYTES])
    if frame is not None and _image_type(frame) == "image/gif":
        return frame, "image/gif"
    return None


def _response_image(response: http.client.HTTPResponse) -> tuple[bytes, str]:
    if response.getheader("Content-Encoding", "identity").strip().lower() != "identity":
        raise PortraitUnavailable("图床返回了无法识别的立绘编码。")
    declared_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
    if declared_type not in _SAFE_DECLARED_IMAGE_TYPES:
        raise PortraitUnavailable("图床返回的内容不是可用的立绘图片。")
    declared = response.length
    if declared is not None and declared > _MAX_IMAGE_BYTES:
        if declared_type == "image/gif":
            prefix = response.read(_GIF_FALLBACK_MAX_BYTES)
        else:
            head = response.read(6)
            if not head.startswith((b"GIF87a", b"GIF89a")):
                raise PortraitUnavailable("立绘文件超过缓存大小上限。")
            prefix = head + response.read(_GIF_FALLBACK_MAX_BYTES - len(head))
        if extracted := _try_oversized_gif_first_frame(prefix):
            return extracted
        raise PortraitUnavailable("立绘文件超过缓存大小上限。")
    data = response.read(_MAX_IMAGE_BYTES + 1)
    if declared is not None and len(data) < declared:
        raise OSError("图床传输中断。")
    if len(data) > _MAX_IMAGE_BYTES:
        if data.startswith((b"GIF87a", b"GIF89a")) or declared_type == "image/gif":
            if extracted := _try_oversized_gif_first_frame(data):
                return extracted
        raise PortraitUnavailable("立绘文件超过缓存大小上限。")
    mime = _image_type(data)
    if not mime:
        raise PortraitUnavailable("图床返回的内容不是可用的立绘图片。")
    return data, mime


def _download_once(original: str, deadline: float) -> tuple[bytes, str]:
    location = original
    prev_scheme: str | None = None
    for _ in range(4):
        url = _portrait_url(location)
        if url is None or (prev_scheme == "https" and url.scheme == "http"):
            raise PortraitUnavailable("立绘图床重定向到了不允许的地址。")
        prev_scheme = url.scheme
        path = quote(url.path or "/", safe="/%:@!$&'()*+,;=")
        if url.query:
            path += "?" + quote(url.query, safe="/%?:@!$&'()*+,;=")
        connect_kwargs = {"scheme": url.scheme} if url.scheme != "https" else {}
        with closing(_connect(url.hostname.rstrip("."), deadline, **connect_kwargs)) as connection:
            connection.sock.settimeout(min(_READ_IDLE_TIMEOUT, _remaining(deadline)))
            timer = Timer(_remaining(deadline), _abort, (connection.sock,))
            timer.daemon = True
            timer.start()
            try:
                connection.request("GET", path, headers={"Accept": _IMAGE_ACCEPT, "Accept-Encoding": "identity",
                                                          "User-Agent": _USER_AGENT, "Connection": "close"})
                with connection.getresponse() as response:
                    if response.status == 200:
                        return _response_image(response)
                    redirect = response.getheader("Location") if response.status in _REDIRECTS else None
                    if redirect:
                        try:
                            location = urljoin(location, redirect)
                        except ValueError as exc:
                            raise PortraitUnavailable("立绘图床返回了无效重定向。") from exc
                        continue
                    if response.status in (408, 429) or 500 <= response.status < 600:
                        raise OSError("立绘图床暂时无法服务。")
                    raise PortraitUnavailable("该立绘暂时无法从图床读取。")
            finally:
                timer.cancel()
    raise PortraitUnavailable("立绘图床重定向次数过多。")


def _download_image(url: str) -> tuple[bytes, str]:
    deadline = monotonic() + _DOWNLOAD_TIMEOUT
    for attempt in range(2):
        try:
            return _download_once(url, deadline)
        except (OSError, http.client.HTTPException) as exc:
            if attempt or monotonic() >= deadline:
                raise PortraitUnavailable("立绘图床响应超时或连接失败，请重试。") from exc


_DRAW_THUMBNAIL = r"""
# MingdingPortraitWorker
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
function Write-Thumbnail($source, $target, $variant) {
    $image = [System.Drawing.Image]::FromFile($source)
    try {
        if ([long]$image.Width * $image.Height -gt 32000000) { throw 'Image exceeds the pixel limit.' }
        $left = 0
        if ($variant -eq 'card') {
            $sourceWidth = $image.Width
            $sourceHeight = $image.Height
            $scale = [Math]::Min(1.0, [Math]::Min(420.0 / $sourceWidth, 640.0 / $sourceHeight))
            $width = [int][Math]::Max(1, [Math]::Round($sourceWidth * $scale))
            $height = [int][Math]::Max(1, [Math]::Round($sourceHeight * $scale))
        } else {
            $width = $height = 128
            $sourceWidth = $sourceHeight = [Math]::Min($image.Width, $image.Height)
            $left = [int][Math]::Floor(($image.Width - $sourceWidth) / 2)
        }
        $thumbnail = New-Object System.Drawing.Bitmap $width, $height
        try {
            $canvas = [System.Drawing.Graphics]::FromImage($thumbnail)
            try {
                $canvas.Clear([System.Drawing.Color]::White)
                $canvas.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                $destination = New-Object System.Drawing.Rectangle 0, 0, $width, $height
                $canvas.DrawImage($image, $destination, $left, 0, $sourceWidth, $sourceHeight, [System.Drawing.GraphicsUnit]::Pixel)
            } finally { $canvas.Dispose() }
            if ($variant -eq 'card') {
                $codec = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object MimeType -eq 'image/jpeg'
                $encoded = New-Object System.IO.MemoryStream
                try {
                    foreach ($quality in [long[]](88, 76, 66)) {
                        $encoded.SetLength(0)
                        $options = New-Object System.Drawing.Imaging.EncoderParameters 1
                        try {
                            $options.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality), $quality
                            $thumbnail.Save($encoded, $codec, $options)
                        } finally { $options.Dispose() }
                        if ($encoded.Length -le 45KB) { break }
                    }
                    [System.IO.File]::WriteAllBytes($target, $encoded.ToArray())
                } finally { $encoded.Dispose() }
            } else {
                $thumbnail.Save($target, [System.Drawing.Imaging.ImageFormat]::Jpeg)
            }
        } finally { $thumbnail.Dispose() }
    } finally { $image.Dispose() }
}
while ($null -ne ($line = [Console]::ReadLine())) {
    try {
        $source, $target, $variant = $line.Split('|') | ForEach-Object {
            [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($_))
        }
        Write-Thumbnail $source $target $variant
        [Console]::WriteLine('ok')
    } catch {
        [Console]::WriteLine('image')
    }
}
"""


class _ThumbnailWorker:
    """One sequential drawing process, owned by one cache and reused between requests."""

    def __init__(self):
        powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        self.process = subprocess.Popen([str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _DRAW_THUMBNAIL],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        creationflags=subprocess.CREATE_NO_WINDOW, bufsize=0)
        self.jobs = SimpleQueue()
        self.reader = Thread(target=self._exchange, name="portrait-drawing-io", daemon=True)
        self.reader.start()

    def _exchange(self):
        with self.process.stdin as send, self.process.stdout as receive:
            while (job := self.jobs.get()) is not None:
                payload, response = job
                try:
                    send.write(payload)
                    send.flush()
                    status = receive.readline().strip()
                    if status not in {b"ok", b"image"}:
                        raise OSError("缩略图工作进程未响应。")
                except OSError as exc:
                    response.set_exception(exc)
                    break
                response.set_result(status)

    def draw(self, source: Path, target: Path, variant: str) -> bool:
        if self.process.poll() is not None:
            raise OSError("缩略图工作进程已退出。")
        payload = b"|".join(b64encode(str(value).encode("utf-8")) for value in (source, target, variant))
        response = Future()
        self.jobs.put((payload + b"\n", response))
        return response.result(timeout=_THUMBNAIL_TIMEOUT) == b"ok"

    def close(self, *, abort: bool = False):
        self.jobs.put(None)
        if not abort:
            try:
                self.process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                abort = True
        if abort:
            self.process.kill()
            self.process.wait()
        self.reader.join()


@dataclass
class _Portrait:
    url: str
    host_workers: BoundedSemaphore | None
    local: LocalPersonaPortrait | LocalCustomPortrait | None = None
    lock: Lock = field(default_factory=Lock)
    failed_derivatives: set[str] = field(default_factory=set)
    retry_after: float = 0.0


class PortraitCache:
    def __init__(self, cache_dir: Path):
        self.cache_dir = cache_dir
        self._registry: dict[str, _Portrait] = {}
        self._registry_lock = Lock()
        self._workers = BoundedSemaphore(10)
        self._host_workers: WeakValueDictionary[str, BoundedSemaphore] = WeakValueDictionary()
        self._thumbnail_workers = BoundedSemaphore(3)
        self._thumbnail_pool_lock = Lock()
        self._thumbnail_pool: list[_ThumbnailWorker] = []
        self._foreground_lock = Lock()
        self._foreground = 0
        self._closed = False

    def close(self) -> None:
        with self._thumbnail_pool_lock:
            self._closed = True
            while self._thumbnail_pool:
                self._thumbnail_pool.pop().close()

    def prewarm(self, stop: Event) -> None:
        """Give active requests first access to the shared download and drawing slots."""
        with self._registry_lock:
            keys = list(self._registry)
        for key in keys:
            while not stop.wait(_WARM_INTERVAL):
                with self._foreground_lock:
                    if not self._foreground:
                        break
            if stop.is_set():
                return
            try:
                self._get(key, "thumb", stop=stop)
            except (KeyError, PortraitUnavailable):
                continue

    def _new_portrait(self, url: str) -> _Portrait:
        host = urlsplit(url).hostname.rstrip(".")
        if (workers := self._host_workers.get(host)) is None:
            self._host_workers[host] = workers = BoundedSemaphore(4)
        return _Portrait(url, workers)

    def register(self, url: str) -> str:
        """Accept a URL from the trusted index, never from an HTTP request."""
        key = portrait_key(url)
        if key:
            with self._registry_lock:
                if key not in self._registry:
                    self._registry[key] = self._new_portrait(url)
        return key

    def replace_registered(self, urls: Iterable[str], *, persona: LocalPersonaPortrait | None = None,
                           chat_personas: Iterable[LocalPersonaPortrait] = (),
                           custom_portraits: Iterable[LocalCustomPortrait] = ()) -> None:
        """Refresh the allowlist from current worldbooks, local personas, and custom portraits."""
        allowed = {key: url for url in urls if (key := portrait_key(url))}
        with self._registry_lock:
            updated = {key: self._registry.get(key) or self._new_portrait(url) for key, url in allowed.items()}
            for item in (*chat_personas, *custom_portraits, persona):
                if item is not None:
                    updated[item.key] = self._registry.get(item.key) or _Portrait("", None, local=item)
            self._registry = updated

    def get(self, key: str, variant: str) -> tuple[bytes, str]:
        return self._get(key, variant)

    def _get(self, key: str, variant: str, *, stop: Event | None = None) -> tuple[bytes, str]:
        if variant not in ("thumb", "card", "full"):
            raise ValueError("请选择 thumb、card 或 full 立绘尺寸。")
        with self._registry_lock:
            portrait = self._registry.get(key) if isinstance(key, str) and _KEY.fullmatch(key) else None
        if portrait is None:
            raise KeyError(key)
        try:
            directory = assert_writable_path(self.cache_dir)
            full, target = directory / (key + ".full"), directory / (key + "." + variant)
            if cached := self._read(target):
                return cached
            foreground = stop is None
            if foreground:
                with self._foreground_lock:
                    self._foreground += 1
            try:
                if not portrait.lock.acquire(timeout=(_QUEUE_TIMEOUT + _DOWNLOAD_TIMEOUT) if foreground else 0):
                    raise PortraitUnavailable("立绘缓存正在生成，请重试。")
                try:
                    return self._fill(portrait, variant, full, target, stop=stop)
                finally:
                    portrait.lock.release()
            finally:
                if foreground:
                    with self._foreground_lock:
                        self._foreground -= 1
        except OSError as exc:
            raise PortraitUnavailable("暂时无法读写本机立绘缓存。") from exc

    @staticmethod
    def _read(path: Path) -> tuple[bytes, str] | None:
        try:
            with path.open("rb") as source:
                data = source.read(_MAX_IMAGE_BYTES + 1)
        except FileNotFoundError:
            return None
        if len(data) <= _MAX_IMAGE_BYTES and (mime := _image_type(data)):
            return data, mime
        return None

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        temp_path = None
        try:
            with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as target:
                temp_path = Path(target.name)
                target.write(data)
            temp_path.replace(path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def _thumbnail(self, source: Path, target: Path, variant: str) -> bool:
        if os.name != "nt":
            return False
        try:
            with self._thumbnail_pool_lock:
                if self._closed:
                    raise PortraitUnavailable("立绘服务已关闭。")
                while self._thumbnail_pool:
                    worker = self._thumbnail_pool.pop()
                    if worker.process.poll() is None:
                        break
                    worker.close()
                else:
                    worker = _ThumbnailWorker()
        except OSError as exc:
            raise PortraitUnavailable("缩略图工作进程暂时无法启动，请重试。") from exc
        try:
            rendered = worker.draw(source, target, variant)
        except OSError as exc:
            worker.close(abort=True)
            raise PortraitUnavailable("缩略图工作进程暂时不可用，请重试。") from exc
        with self._thumbnail_pool_lock:
            if self._closed or worker.process.poll() is not None:
                worker.close()
            else:
                self._thumbnail_pool.append(worker)
        return rendered

    def _make_thumbnail(self, full: Path, target_path: Path) -> tuple[bytes, str] | None:
        with NamedTemporaryFile(dir=full.parent, suffix=".jpg", delete=False) as target:
            temp_path = Path(target.name)
        try:
            variant = target_path.suffix[1:]
            result = self._read(temp_path) if self._thumbnail(full, temp_path, variant) else None
            if result and result[1] == "image/jpeg":
                temp_path.replace(target_path)
                return result
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            temp_path.unlink(missing_ok=True)
        return None

    def _fetch(self, portrait: _Portrait, *, background: bool) -> tuple[bytes, str]:
        if portrait.local:
            return portrait.local.read()
        if monotonic() < portrait.retry_after:
            raise PortraitUnavailable("立绘图床刚刚加载失败，请稍后重试。")
        timeout = 0 if background else _QUEUE_TIMEOUT
        deadline = monotonic() + timeout
        if not portrait.host_workers.acquire(timeout=timeout):
            raise PortraitUnavailable("该图床有较多立绘正在加载，请重试。")
        try:
            if not self._workers.acquire(timeout=max(0, deadline - monotonic())):
                raise PortraitUnavailable("当前有较多立绘正在加载，请重试。")
            try:
                original = _download_image(portrait.url)
            except PortraitUnavailable:
                portrait.retry_after = monotonic() + _RETRY_DELAY
                raise
            finally:
                self._workers.release()
        finally:
            portrait.host_workers.release()
        portrait.retry_after = 0.0
        return original

    def _fill(self, portrait: _Portrait, variant: str, full: Path, target: Path,
              *, stop: Event | None) -> tuple[bytes, str]:
        if cached := self._read(target):
            return cached
        original = self._read(full) if variant != "full" else None
        if original is None:
            if stop is not None and stop.is_set():
                raise PortraitUnavailable("立绘预热已停止。")
            original = self._fetch(portrait, background=stop is not None)
            full.parent.mkdir(parents=True, exist_ok=True)
            self._write(full, original[0])
            portrait.failed_derivatives.clear()
        # Serve browser-native formats as-is, including on the first disk-cache hit.
        if original[1] not in _SYSTEM_DRAWING_MIMES or variant == "full" or variant in portrait.failed_derivatives:
            return original
        if stop is None or not stop.is_set():
            if not self._thumbnail_workers.acquire(timeout=_THUMBNAIL_TIMEOUT if stop is None else 0):
                if variant == "card":
                    return original
                raise PortraitUnavailable("立绘缩略图正在排队生成，请重试。")
            try:
                if thumbnail := self._make_thumbnail(full, target):
                    return thumbnail
                portrait.failed_derivatives.add(variant)
            except (OSError, PortraitUnavailable):
                if variant != "card":
                    raise
            finally:
                self._thumbnail_workers.release()
        return original
