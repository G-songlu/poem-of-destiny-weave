"""Private, opt-in companion listener for viewing the loopback studio on a phone."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import hmac
import html
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time
from collections import deque
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from src.domain.dossier.dossier_store import _atomic_write
from src.interface.routes.extensions import extension_route

def _gf_product(left, right):
    """Multiply polynomial coefficients in the QR field GF(256)."""
    result = 0
    while right:
        if right & 1:
            result ^= left
        right >>= 1
        left <<= 1
        if left & 256:
            left ^= 0x11D
    return result


def qr_svg(url: str) -> str:
    """Version 3-L, byte mode, one RS block, fixed mask 0, four-module margin."""
    raw = url.encode("ascii")
    if len(raw) > 53:
        raise ValueError("配对地址过长。")
    bits = "0100" + format(len(raw), "08b") + "".join(format(b, "08b") for b in raw) + "0000"
    bits += "0" * (-len(bits) % 8)
    words = bytearray(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
    while len(words) < 55:
        words.extend((0xEC, 0x11))
    del words[55:]
    generator = [1]
    root = 1
    for _ in range(15):
        expanded = [0] * (len(generator) + 1)
        for i, coefficient in enumerate(generator):
            expanded[i] ^= coefficient
            expanded[i + 1] ^= _gf_product(coefficient, root)
        generator = expanded
        root = _gf_product(root, 2)
    remainder = [0] * 15
    for word in words:
        factor = word ^ remainder[0]
        remainder = remainder[1:] + [0]
        for i, coefficient in enumerate(generator[1:]):
            remainder[i] ^= _gf_product(coefficient, factor)
    payload = "".join(format(b, "08b") for b in (*words, *remainder)) + "0000000"
    size = 29
    grid = [[None] * size for _ in range(size)]
    for i in range(size):
        grid[i][6] = grid[6][i] = i % 2 == 0
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4), (22, 22)):
        alignment = cx == cy == 22
        radius = 2 if alignment else 4
        for y in range(max(0, cy - radius), min(size, cy + radius + 1)):
            for x in range(max(0, cx - radius), min(size, cx + radius + 1)):
                distance = max(abs(x - cx), abs(y - cy))
                grid[y][x] = distance != 1 if alignment else distance not in (2, 4)
    # The 15 format bits for error correction L and mask 000 after BCH and XOR.
    fmt = 0x77C4
    first = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)]
    first += [(14 - i, 8) for i in range(9, 15)]
    second = [(size - 1 - i, 8) for i in range(8)] + [(8, size - 15 + i) for i in range(8, 15)]
    for positions in (first, second):
        for i, (x, y) in enumerate(positions):
            grid[y][x] = bool(fmt & (1 << i))
    grid[size - 8][8] = True
    index, right, upward = 0, size - 1, True
    while right >= 1:
        if right == 6:
            right -= 1
        for row in range(size):
            y = size - 1 - row if upward else row
            for x in (right, right - 1):
                if grid[y][x] is None:
                    grid[y][x] = (payload[index] == "1") ^ ((x + y) % 2 == 0)
                    index += 1
        upward = not upward
        right -= 2
    path = "".join(f"M{x+4} {y+4}h1v1h-1z" for y, row in enumerate(grid)
                   for x, dark in enumerate(row) if dark)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 37 37" width="296" height="296" '
            'shape-rendering="crispEdges" role="img" aria-label="手机配对二维码">'
            f'<rect width="37" height="37" fill="#fff"/><path d="{path}" fill="#10203a"/></svg>')


_PRIVATE = tuple(ipaddress.ip_network(prefix) for prefix in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def _private(address):
    try:
        ip = ipaddress.IPv4Address(address)
        return any(ip in network for network in _PRIVATE)
    except ValueError:
        return False


_IF_TYPE_LOOPBACK = 24
_IF_TYPE_PROP_VIRTUAL = 53
_IF_TYPE_TUNNEL = 131
_IF_OPER_STATUS_UP = 1
_DAD_STATE_INVALID = 0
_DAD_STATE_DUPLICATE = 2
_GAA_FLAGS = 0x0002 | 0x0004 | 0x0008  # SKIP_ANYCAST | SKIP_MULTICAST | SKIP_DNS_SERVER
_ERROR_SUCCESS = 0
_ERROR_BUFFER_OVERFLOW = 111
_ERROR_NO_DATA = 232

_HOTSPOT_NAME_MARKERS = ("local area connection*", "本地连接*")
_HOTSPOT_DESC_MARKERS = ("wi-fi direct", "hosted network")
_VIRTUAL_CONTAINER_MARKERS = (
    "vethernet",
    "wsl",
    "hyper-v",
    "docker",
    "vmware",
    "virtualbox",
    "vbox",
    "parallels",
    "km-test",
    "tap-windows",
    "wintun",
    "wireguard",
    "tailscale",
    "zerotier",
    "clash",
    "mihomo",
    "sing-box",
)


def _is_hotspot_adapter(name: str, desc: str) -> bool:
    name_l = (name or "").lower()
    desc_l = (desc or "").lower()
    return (
        any(marker in name_l for marker in _HOTSPOT_NAME_MARKERS)
        or any(marker in desc_l for marker in _HOTSPOT_DESC_MARKERS)
    )


def _is_virtual_container_adapter(name: str, desc: str, if_type: int) -> bool:
    if _is_hotspot_adapter(name, desc):
        return False
    if if_type in (_IF_TYPE_PROP_VIRTUAL, _IF_TYPE_TUNNEL):
        return True
    combined = f"{name or ''} {desc or ''}".lower()
    return any(marker in combined for marker in _VIRTUAL_CONTAINER_MARKERS)


def _subnet_rank(ip: str) -> int:
    if ip.startswith("192.168."):
        return 0
    if ip.startswith("10."):
        return 1
    return 2


def _rank_lan_candidates(entries, preferred: str = "") -> list[str]:
    """过滤并按局域网连接优先级排序候选 IPv4 地址（不误杀移动热点）。"""
    best: dict[str, tuple[int, int, int, str]] = {}
    for entry in entries:
        if isinstance(entry, str):
            ip, name, desc, if_type, oper_status, dad_state = entry, "", "", 0, _IF_OPER_STATUS_UP, 4
        else:
            ip = entry.get("ip", "")
            name = entry.get("name", "")
            desc = entry.get("description", "")
            if_type = int(entry.get("if_type", 0) or 0)
            oper_status = int(entry.get("oper_status", _IF_OPER_STATUS_UP) or 0)
            dad_state = int(entry.get("dad_state", 4) if entry.get("dad_state") is not None else 4)
        if oper_status != _IF_OPER_STATUS_UP or if_type == _IF_TYPE_LOOPBACK:
            continue
        if dad_state in (_DAD_STATE_INVALID, _DAD_STATE_DUPLICATE):
            continue
        if not _private(ip):
            continue
        is_virtual = 1 if _is_virtual_container_adapter(name, desc, if_type) else 0
        rank = (is_virtual, 0 if ip == preferred else 1, _subnet_rank(ip), ip)
        if ip not in best or rank < best[ip]:
            best[ip] = rank
    return [ip for ip, _ in sorted(best.items(), key=lambda pair: pair[1])]


def _windows_lan_adapters() -> list[dict]:
    """通过 Windows 原生 iphlpapi.GetAdaptersAddresses 枚举本机活动 IPv4 网卡（无子进程）。"""
    from ctypes import wintypes

    class _SockAddrIn(ctypes.Structure):
        _fields_ = [
            ("sin_family", ctypes.c_ushort),
            ("sin_port", ctypes.c_ushort),
            ("sin_addr", ctypes.c_ubyte * 4),
            ("sin_zero", ctypes.c_char * 8),
        ]

    class _SocketAddress(ctypes.Structure):
        _fields_ = [
            ("lpSockaddr", ctypes.c_void_p),
            ("iSockaddrLength", ctypes.c_int),
        ]

    class _UnicastAlign(ctypes.Structure):
        _fields_ = [("Length", wintypes.ULONG), ("Flags", wintypes.DWORD)]

    class _UnicastHead(ctypes.Union):
        _anonymous_ = ("_s",)
        _fields_ = [("Alignment", ctypes.c_uint64), ("_s", _UnicastAlign)]

    class _IpAdapterUnicastAddress(ctypes.Structure):
        pass

    _IpAdapterUnicastAddress._fields_ = [
        ("Head", _UnicastHead),
        ("Next", ctypes.POINTER(_IpAdapterUnicastAddress)),
        ("Address", _SocketAddress),
        ("PrefixOrigin", ctypes.c_int),
        ("SuffixOrigin", ctypes.c_int),
        ("DadState", ctypes.c_int),
        ("ValidLifetime", wintypes.ULONG),
        ("PreferredLifetime", wintypes.ULONG),
        ("LeaseLifetime", wintypes.ULONG),
        ("OnLinkPrefixLength", ctypes.c_ubyte),
    ]

    class _AdapterAlign(ctypes.Structure):
        _fields_ = [("Length", wintypes.ULONG), ("IfIndex", wintypes.DWORD)]

    class _AdapterHead(ctypes.Union):
        _anonymous_ = ("_s",)
        _fields_ = [("Alignment", ctypes.c_uint64), ("_s", _AdapterAlign)]

    class _IpAdapterAddresses(ctypes.Structure):
        pass

    _IpAdapterAddresses._fields_ = [
        ("Head", _AdapterHead),
        ("Next", ctypes.POINTER(_IpAdapterAddresses)),
        ("AdapterName", ctypes.c_char_p),
        ("FirstUnicastAddress", ctypes.POINTER(_IpAdapterUnicastAddress)),
        ("FirstAnycastAddress", ctypes.c_void_p),
        ("FirstMulticastAddress", ctypes.c_void_p),
        ("FirstDnsServerAddress", ctypes.c_void_p),
        ("DnsSuffix", ctypes.c_wchar_p),
        ("Description", ctypes.c_wchar_p),
        ("FriendlyName", ctypes.c_wchar_p),
        ("PhysicalAddress", ctypes.c_ubyte * 8),
        ("PhysicalAddressLength", wintypes.DWORD),
        ("Flags", wintypes.DWORD),
        ("Mtu", wintypes.DWORD),
        ("IfType", wintypes.DWORD),
        ("OperStatus", ctypes.c_int),
    ]

    iphlpapi = ctypes.WinDLL("iphlpapi")
    get_adapters = iphlpapi.GetAdaptersAddresses
    get_adapters.argtypes = [
        wintypes.ULONG,
        wintypes.ULONG,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.ULONG),
    ]
    get_adapters.restype = wintypes.ULONG

    buf_size = wintypes.ULONG(16384)
    buf = None
    ret = _ERROR_BUFFER_OVERFLOW
    for _ in range(4):
        buf = ctypes.create_string_buffer(buf_size.value)
        ret = get_adapters(socket.AF_INET, _GAA_FLAGS, None, buf, ctypes.byref(buf_size))
        if ret == _ERROR_BUFFER_OVERFLOW:
            continue
        break
    if ret == _ERROR_NO_DATA:
        return []
    if ret != _ERROR_SUCCESS:
        raise OSError(f"GetAdaptersAddresses failed with error {ret}")

    results: list[dict] = []
    min_sockaddr_len = ctypes.sizeof(_SockAddrIn)
    node_ptr = ctypes.cast(buf, ctypes.POINTER(_IpAdapterAddresses))
    while node_ptr:
        adapter = node_ptr.contents
        name = adapter.FriendlyName or ""
        desc = adapter.Description or ""
        if_type = int(adapter.IfType)
        oper_status = int(adapter.OperStatus)
        unicast_ptr = adapter.FirstUnicastAddress
        while unicast_ptr:
            unicast = unicast_ptr.contents
            sock_ptr = unicast.Address.lpSockaddr
            if sock_ptr and unicast.Address.iSockaddrLength >= min_sockaddr_len:
                sock_in = ctypes.cast(sock_ptr, ctypes.POINTER(_SockAddrIn)).contents
                if sock_in.sin_family == socket.AF_INET:
                    ip = socket.inet_ntoa(bytes(sock_in.sin_addr))
                    results.append({
                        "ip": ip,
                        "name": name,
                        "description": desc,
                        "if_type": if_type,
                        "oper_status": oper_status,
                        "dad_state": int(unicast.DadState),
                    })
            unicast_ptr = unicast.Next
        node_ptr = adapter.Next
    return results


def _fallback_lan_ips(preferred: str) -> list[str]:
    candidates = []
    try:
        candidates = [item[4][0] for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    if preferred:
        candidates.insert(0, preferred)
    return _rank_lan_candidates(candidates, preferred=preferred)


def lan_interfaces():
    """枚举本机可用的私有局域网 IPv4 地址；Windows 优先走原生 iphlpapi，无子进程开销。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            # UDP connect resolves a local route without sending a packet.
            sock.connect(("192.0.2.1", 9))
            preferred = sock.getsockname()[0]
    except OSError:
        preferred = ""
    if os.name == "nt":
        try:
            ranked = _rank_lan_candidates(_windows_lan_adapters(), preferred=preferred)
            if ranked:
                return ranked
        except (OSError, AttributeError, ValueError):
            pass
    return _fallback_lan_ips(preferred)


_PAIR_PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<title>命定织谱 · 手机随身阅读</title>
<style>
:root{
  --pair-bg:#090d1b;
  --pair-sky:
    radial-gradient(ellipse 78% 54% at 82% -12%,rgba(44,52,98,.78) 0%,rgba(30,36,72,.34) 38%,transparent 68%),
    radial-gradient(ellipse 58% 44% at 12% 76%,rgba(84,58,128,.22) 0%,transparent 64%),
    radial-gradient(ellipse 52% 34% at 68% 106%,rgba(164,128,72,.14) 0%,transparent 60%);
  --pair-card:linear-gradient(160deg,rgba(16,22,44,.88),rgba(10,15,31,.94));
  --pair-border:rgba(217,181,110,.42);
  --pair-inner-ring:rgba(250,227,168,.18);
  --pair-top-rule:linear-gradient(90deg,transparent,rgba(250,227,168,.78) 50%,transparent);
  --pair-shadow:0 28px 72px rgba(2,4,14,.74),inset 0 1px 0 rgba(250,227,168,.22);
  --pair-text:#f1ead9;
  --pair-heading:#fbf4e4;
  --pair-muted:#b7bcd3;
  --pair-gold:#d9b56e;
  --pair-bright:#fae3a8;
  --pair-sep:#d9b56e;
  --pair-sigil-hole:#0d1327;
  --pair-sigil-glow:drop-shadow(0 0 14px rgba(217,181,110,.30));
  --pair-sigil-ring-bg:radial-gradient(circle,rgba(217,181,110,.16) 0%,rgba(217,181,110,.03) 56%,transparent 72%);
  --pair-input-bg:rgba(9,13,27,.82);
  --pair-input-border:rgba(217,181,110,.36);
  --pair-input-text:#fbf4e4;
  --pair-input-placeholder:rgba(183,188,211,.36);
  --pair-focus-border:#fae3a8;
  --pair-focus-ring:rgba(217,181,110,.32);
  --pair-btn-bg:linear-gradient(145deg,#eed69f 0%,#d7b168 58%,#c69c52 100%);
  --pair-btn-hover:linear-gradient(145deg,#f7e3b6 0%,#e2be76 58%,#d1a85c 100%);
  --pair-btn-border:rgba(250,227,168,.72);
  --pair-btn-ink:#11172a;
  --pair-btn-shadow:0 10px 24px -10px rgba(217,181,110,.55),inset 0 1px 0 rgba(255,250,235,.55);
  --pair-foot-border:rgba(217,181,110,.18);
  --pair-radius:8px;
  --pair-ctrl-radius:6px;
}
@media (prefers-color-scheme: light){
  :root{
    --pair-bg:#f6efe2;
    --pair-sky:
      radial-gradient(ellipse 76% 48% at 84% -8%,rgba(222,190,136,.34) 0%,transparent 64%),
      radial-gradient(ellipse 62% 46% at 12% 92%,rgba(166,84,68,.11) 0%,transparent 64%),
      linear-gradient(180deg,#f6efe2 0%,#efe5d4 100%);
    --pair-card:linear-gradient(180deg,rgba(253,250,244,.96),rgba(246,239,226,.95));
    --pair-border:rgba(140,96,42,.44);
    --pair-inner-ring:rgba(154,54,62,.16);
    --pair-top-rule:linear-gradient(90deg,transparent,rgba(154,54,62,.58) 28%,rgba(140,96,42,.72) 50%,rgba(154,54,62,.58) 72%,transparent);
    --pair-shadow:0 20px 52px rgba(68,48,28,.16),inset 0 1px 0 rgba(255,254,250,.92),inset 0 0 0 5px transparent,inset 0 0 0 6px rgba(154,54,62,.14);
    --pair-text:#34251c;
    --pair-heading:#22160f;
    --pair-muted:#685344;
    --pair-gold:#8c602a;
    --pair-bright:#684014;
    --pair-sep:#9e3530;
    --pair-sigil-hole:#faf6ee;
    --pair-sigil-glow:none;
    --pair-sigil-ring-bg:radial-gradient(circle,rgba(168,122,56,.14) 0%,rgba(154,54,62,.05) 54%,transparent 72%);
    --pair-input-bg:#fcf9f2;
    --pair-input-border:rgba(140,96,42,.42);
    --pair-input-text:#22160f;
    --pair-input-placeholder:rgba(104,83,68,.38);
    --pair-focus-border:#9e3530;
    --pair-focus-ring:rgba(158,53,48,.20);
    --pair-btn-bg:radial-gradient(ellipse 90% 80% at 30% 25%,rgba(154,54,62,.96),rgba(114,34,41,.99));
    --pair-btn-hover:radial-gradient(ellipse 90% 80% at 30% 25%,rgba(172,62,70,.98),rgba(128,38,46,.99));
    --pair-btn-border:rgba(140,96,42,.52);
    --pair-btn-ink:#f7ecdc;
    --pair-btn-shadow:0 10px 22px -10px rgba(114,34,41,.46),inset 0 1px 0 rgba(255,236,216,.24);
    --pair-foot-border:rgba(140,96,42,.20);
    --pair-radius:4px;
    --pair-ctrl-radius:3px;
  }
}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{
  min-height:100svh;
  display:grid;
  place-items:center;
  padding:24px 16px;
  background-color:var(--pair-bg);
  background-image:var(--pair-sky);
  color:var(--pair-text);
  font:16px/1.65 "PingFang SC","Microsoft YaHei UI","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif;
  -webkit-font-smoothing:antialiased;
}
main{
  width:min(100%,410px);
  padding:32px 26px 26px;
  background:var(--pair-card);
  border:1px solid var(--pair-border);
  border-radius:var(--pair-radius);
  box-shadow:var(--pair-shadow);
  -webkit-backdrop-filter:blur(18px) saturate(1.12);
  backdrop-filter:blur(18px) saturate(1.12);
  position:relative;
  overflow:hidden;
}
main::before{
  content:"";
  position:absolute;
  inset:0 0 auto 0;
  height:2px;
  background:var(--pair-top-rule);
  pointer-events:none;
}
.eyebrow{
  margin:0;
  text-align:center;
  font-size:12px;
  font-weight:600;
  letter-spacing:.22em;
  color:var(--pair-gold);
}
.seal-wrap{
  width:92px;
  height:92px;
  margin:14px auto 12px;
  display:grid;
  place-items:center;
  border-radius:50%;
  background:var(--pair-sigil-ring-bg);
}
.codex-brand-sigil{
  display:block;
  width:74px;
  height:74px;
  color:var(--pair-bright);
  filter:var(--pair-sigil-glow);
}
.codex-brand-sigil .sigil-hole{fill:var(--pair-sigil-hole)}
h1{
  margin:0 0 10px;
  text-align:center;
  color:var(--pair-heading);
  font-family:"Noto Serif SC","Source Han Serif SC","Songti SC",STSong,Georgia,serif;
  font-size:clamp(22px,5.6vw,26px);
  font-weight:700;
  line-height:1.35;
  letter-spacing:.05em;
}
.brand-sep{color:var(--pair-sep);font-weight:600}
.lead{
  margin:0 0 22px;
  text-align:center;
  color:var(--pair-muted);
  font-size:14px;
  line-height:1.65;
}
form{display:grid;gap:10px}
label{
  display:block;
  font-size:13.5px;
  font-weight:600;
  color:var(--pair-bright);
  letter-spacing:.04em;
}
input,button{
  width:100%;
  border-radius:var(--pair-ctrl-radius);
  font:inherit;
}
input{
  display:block;
  min-height:54px;
  padding:10px 14px;
  margin:2px 0 6px;
  background:var(--pair-input-bg);
  border:1px solid var(--pair-input-border);
  color:var(--pair-input-text);
  font-family:"JetBrains Mono","Cascadia Mono",Consolas,ui-monospace,monospace;
  font-size:28px;
  font-weight:600;
  font-variant-numeric:tabular-nums;
  letter-spacing:.42em;
  text-indent:.42em;
  text-align:center;
  transition:border-color 180ms ease,box-shadow 180ms ease;
}
input::placeholder{color:var(--pair-input-placeholder)}
input:focus-visible{
  outline:none;
  border-color:var(--pair-focus-border);
  box-shadow:0 0 0 3px var(--pair-focus-ring);
}
button{
  min-height:48px;
  padding:12px 18px;
  background:var(--pair-btn-bg);
  color:var(--pair-btn-ink);
  border:1px solid var(--pair-btn-border);
  box-shadow:var(--pair-btn-shadow);
  font-family:"Noto Serif SC","Source Han Serif SC","Songti SC",STSong,serif;
  font-size:16px;
  font-weight:700;
  letter-spacing:.08em;
  cursor:pointer;
  transition:background 180ms ease,transform 140ms ease,box-shadow 180ms ease;
}
button:hover{background:var(--pair-btn-hover);transform:translateY(-1px)}
button:active{transform:translateY(0)}
button:focus-visible{outline:2px solid var(--pair-focus-border);outline-offset:3px}
.footnote{
  margin:20px 0 0;
  padding-top:14px;
  border-top:1px solid var(--pair-foot-border);
  text-align:center;
  color:var(--pair-muted);
  font-size:12.5px;
  line-height:1.6;
}
@media (prefers-reduced-motion: reduce){
  input,button{transition:none}
  button:hover,button:active{transform:none}
}
</style></head><body><main>
<p class="eyebrow">本地局域网随身伴侣</p>
<div class="seal-wrap" aria-hidden="true">
<svg class="codex-brand-sigil" viewBox="0 0 48 48" fill="none" stroke="currentColor" focusable="false">
  <g opacity=".68">
    <circle cx="24" cy="24" r="21" stroke-width=".75" stroke-dasharray="3 4"/>
    <path d="M24 1v4M24 43v4M1 24h4M43 24h4" stroke-width=".9"/>
  </g>
  <g opacity=".82">
    <circle cx="24" cy="24" r="15.5" stroke-width=".8"/>
    <path d="M13 13a15.5 15.5 0 0 1 22 0" stroke-width="1.35" stroke-linecap="round"/>
    <circle cx="35" cy="13" r="1.6" fill="currentColor" stroke="none"/>
  </g>
  <g>
    <path d="M24 9 L26.2 21.8 L39 24 L26.2 26.2 L24 39 L21.8 26.2 L9 24 L21.8 21.8 Z" fill="currentColor" stroke="none"/>
    <circle class="sigil-hole" cx="24" cy="24" r="2.2" stroke="none"/>
  </g>
</svg>
</div>
<h1><span class="brand-main">命定织谱</span><span class="brand-sep" aria-hidden="true"> · </span><span class="brand-sub">手机随身阅读</span></h1>
<p class="lead">__MESSAGE__</p>
<form action="/pair" method="post">
  <label for="code">电脑上显示的六位配对码</label>
  <input id="code" name="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" autocomplete="one-time-code" placeholder="000000" value="__CODE__" required>
  <button type="submit">配对并进入命定织谱</button>
</form>
<p class="footnote">仅限同一局域网直连 · 默认只读阅览，可在电脑端随时切换轻操作或断开连接</p>
</main></body></html>"""


def _pair_page(code="", message="打开电脑上的「手机随身阅读」，输入六位配对码即可随身翻阅档案。"):
    safe_code = code if re.fullmatch(r"[0-9]{6}", code) else ""
    safe_message = html.escape(str(message or ""))
    return _PAIR_PAGE.replace("__CODE__", safe_code).replace("__MESSAGE__", safe_message).encode("utf-8")


_REMOTE_SESSION_PATHS = frozenset({
    "/api/studio/remote-session",
    "/api/studio/wo30/remote/session",
    "/api/studio/remote-memory/remote/session",
})

_READ_PATHS = {"/", "/index.html", "/api/workshop-update", "/api/workshop-update/entry"}
_READ_PATHS.update("/api/studio/" + endpoint for endpoint in (
    # 核心档案、主控、首页、面板与立绘只读
    "home", "sync-stamp", "dossiers", "preferences", "protagonists", "protagonist", "protagonist/official-catalog",
    "protagonist/opening-archive", "protagonist/partner-candidates", "protagonist/asset",
    "reading-arrangement", "portrait", "portrait-override", "events", "event-graph", "tavern-characters", "tactics/actors", "tactics/actor",
    "dossier", "diff", "showcase", "report-blocks", "cabinet", "proposal", "battles", "source",
    "character-panel", "character-relations", "character-relations/focus", "worldlines", "version", "material",
    # 1) 创作档案 / 构筑 / 灵感抽屉 / 精简阅览只读
    "lineage/drawer", "lineage/tree", "lineage/rejected-pool", "wo33/condensed/status", "condensed/status",
    # 2) 战力试金石只读
    "benchmark/roster", "benchmark/reports",
    # 3) 工坊中心只读（含 WO-58 投稿分类规范与草稿箱只读查询，严禁放行写/导出/封面抓图接口）
    "wo27/catalog", "wo27/entry", "wo27/guardrail/baseline", "wo27/guardrail/audit",
    "wo27/expansion/installed", "wo27/expansion/installed/detail",
    "wo27/expansion/drafts", "wo27/expansion/draft",
    "wo27/expansion/draft/versions", "wo27/expansion/draft/version", "wo27/expansion/draft/diff",
    "wo27/submission/race-overview", "wo27/submission/tag-spec",
    "wo27/submission/drafts", "wo27/submission/draft",
    # 4) 触发与 Token 透视只读
    "wo34/sources", "wo34/sample-chat",
    # 5) 一致性巡检与事件干跑只读
    "wo35/playtest/catalog", "wo35/consistency/scan", "wo35/consistency/original",
    # 6) 后世编年只读
    "era-legacy/catalog", "era-legacy/get",
    # 7) OC 灵感库与偏好素材只读
    "wo30/memory/library", "wo30/memory/summary", "wo30/memory/preference",
))

# 无落盘、无磁盘副作用的纯内存查询 POST（手机只读锁开启时同样放行）
_READ_ONLY_POST_PATHS = frozenset("/api/studio/" + endpoint for endpoint in (
    "wo30/memory/compare",
    "wo34/simulate", "wo34/diagnose",
    "wo35/playtest/analyze", "wo35/playtest/step", "wo35/expansion/matrix", "wo35/expansion/mvu-design",
    "lineage/compare", "lineage/evolution-compare", "lineage/cards", "lineage/borrow/preview",
    "wo27/guardrail/audit", "wo27/guardrail/batch",
    "wo27/expansion/scan", "wo27/expansion/verify",
    "wo27/submission/race-overview", "wo27/submission/preflight",
    "era-legacy/audit-sim",
))

# The paired phone can make these edits after the desktop unlocks writing.
_PHONE_WRITE_FIELDS = {
    "/api/studio/lineage/drawer/add": {"bucket", "kind", "name", "title", "content", "sourceName", "sourceTier", "tags", "note"},
    "/api/studio/protagonist/action": {"action", "protagonist_id", "rumor_id", "state", "expectedRevision", "operationId"},
    "/api/studio/wo30/memory/preference": {"id", "title", "content", "enabled"},
    "/api/studio/wo30/memory/preference/delete": {"id"},
    "/api/studio/wo30/memory/preference/toggle": {"poolEnabled"},
}

def _phone_write_allowed(path: str, body: dict) -> bool:
    fields = _PHONE_WRITE_FIELDS.get(path)
    if fields is None or body.keys() - fields:
        return False
    if path == "/api/studio/protagonist/action":
        return body.get("action") == "rumor_set_state"
    if path == "/api/studio/lineage/drawer/add":
        return isinstance(body.get("content"), str) and bool(body["content"].strip())
    return True


class _Listener(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(15)
        return connection, address


class LanRemote:
    def __init__(self, studio_port, data_root):
        self.studio_port = int(studio_port)
        self._config = Path(data_root) / "lan_remote_config.json"
        try:
            saved = json.loads(self._config.read_text(encoding="utf-8"))
            self._preferred_ip = saved.get("ip", "") if isinstance(saved, dict) else ""
        except (OSError, ValueError):
            self._preferred_ip = ""
        self._lifecycle = threading.RLock()
        self._lock = threading.RLock()
        self._server = None
        self._interfaces = []
        self._detected = float("-inf")
        self._devices = {}
        self._attempts = deque()
        self._secret = secrets.token_bytes(32)
        self._code = self._svg = ""
        self._previous_code = None
        self._expires = 0
        self._read_only = True

    def _addresses(self):
        with self._lifecycle:
            if time.monotonic() - self._detected > 5:
                self._interfaces = lan_interfaces()
                self._detected = time.monotonic()
            return self._interfaces.copy()

    def _base(self):
        ip, port = self._server.server_address
        return f"http://{ip}:{port}"

    def _issue_code(self):
        # Sample uniformly from every code except the preceding one.
        number = secrets.randbelow(1000000 if self._previous_code is None else 999999)
        if self._previous_code is not None and number >= self._previous_code:
            number += 1
        self._previous_code = number
        self._code = f"{number:06d}"
        self._expires = int(time.time()) + 600
        self._svg = qr_svg(self._base() + "/pair?code=" + self._code)
        self._attempts.clear()

    def _prune(self):
        now = time.time()
        self._devices = {key: row for key, row in self._devices.items() if now - row["loginAt"] < 86400}
        if self._expires <= now:
            self._code = self._svg = ""
            self._expires = 0

    def status(self):
        interfaces = self._addresses()
        with self._lock:
            self._prune()
            base = self._base() if self._server else ""
            preferred = self._preferred_ip if self._preferred_ip in interfaces else next(iter(interfaces), "")
            ip, port = self._server.server_address if self._server else (preferred, None)
            return {"enabled": bool(self._server), "readOnly": self._read_only, "interfaces": interfaces,
                    "ip": ip, "port": port, "url": base, "pairUrl": base + "/pair?code=" + self._code if self._code else "",
                    "code": self._code, "expiresAt": self._expires, "qrSvg": self._svg,
                    "devices": [dict(row) for row in self._devices.values()]}

    def start(self, ip=None):
        with self._lifecycle:
            if self._server:
                return self.status()
            addresses = self._addresses()
            selected = ip
            ip = ip or (self._preferred_ip if self._preferred_ip in addresses else next(iter(addresses), None))
            if ip != "127.0.0.1" and (not ip or ip not in addresses):
                raise ValueError("未找到可用的局域网地址，请连接 Wi-Fi 或有线网络后再开启。")
            if self.studio_port >= 65535:
                raise ValueError("主服务端口之后没有可用端口。")
            for port in range(self.studio_port + 1, min(self.studio_port + 101, 65536)):
                try:
                    server = _Listener((ip, port), _Handler)
                    break
                except OSError as error:
                    if error.errno not in {errno.EADDRINUSE, errno.EACCES, 10048, 10013}:
                        raise ValueError("无法监听所选网卡，请重新选择局域网地址。") from error
            else:
                raise ValueError("附近端口均不可用，请稍后重试。")
            server.gateway = self
            if selected in addresses:
                try:
                    _atomic_write(self._config, json.dumps({"ip": selected}).encode("utf-8"))
                except OSError as error:
                    server.server_close()
                    raise ValueError("无法保存所选的局域网地址，请检查命定织谱的数据目录。") from error
                self._preferred_ip = selected
            with self._lock:
                self._server = server
                self._read_only = True
                self._issue_code()
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .1}, daemon=True).start()
            return self.status()

    def stop(self):
        with self._lifecycle:
            with self._lock:
                server, self._server = self._server, None
                self._devices.clear()
                self._expires = 0
                self._read_only = True
                self._code = self._svg = ""
            if server:
                server.shutdown()
                server.server_close()
            return self.status()

    def rotate_code(self):
        with self._lock:
            if not self._server:
                raise ValueError("请先开启手机随身阅读。")
            self._issue_code()
        return self.status()

    def kick_all(self):
        with self._lock:
            self._devices.clear()
        return self.status()

    def set_read_only(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("请选择只读或轻操作。")
        with self._lock:
            if not self._server:
                raise ValueError("请先开启手机随身阅读。")
            self._read_only = enabled
        return self.status()

    def _pair(self, server, code, ip, ua):
        with self._lock:
            self._prune()
            now = time.monotonic()
            while self._attempts and self._attempts[0] <= now - 60:
                self._attempts.popleft()
            if len(self._attempts) >= 12:
                return 429, ""
            if (self._server is not server or not self._code or not re.fullmatch("[0-9]{6}", code)
                    or not secrets.compare_digest(code, self._code)):
                self._attempts.append(now)
                return 401, ""
            self._code = self._svg = ""
            self._expires = 0
            nonce = secrets.token_urlsafe(32)
            signature = hmac.new(self._secret, nonce.encode(), hashlib.sha256).hexdigest()
            self._devices[nonce] = {"ip": ip, "ua": ua[:250], "loginAt": int(time.time())}
            return 303, nonce + "." + signature

    def _authenticated(self, server, value):
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}\.[0-9a-f]{64}", value):
            return False
        nonce, signature = value.split(".")
        with self._lock:
            self._prune()
            expected = hmac.new(self._secret, nonce.encode(), hashlib.sha256).hexdigest()
            return self._server is server and nonce in self._devices and secrets.compare_digest(signature, expected)

def _local_links(value, base):
    """Rewrite navigation fields only. Manuscripts and quoted source text are verbatim."""
    if isinstance(value, dict):
        for key, item in value.items():
            if (key.lower().endswith(("url", "href")) and isinstance(item, str)
                    and item.startswith(base + "/") and not item.startswith(base + "//")):
                value[key] = item[len(base):]
            elif isinstance(item, (dict, list)):
                _local_links(item, base)
    elif isinstance(value, list):
        for item in value:
            _local_links(item, base)
    return value


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # In particular, do not log URL query strings containing a pairing code.
        pass

    def _send(self, status, body, mime="text/html; charset=utf-8", headers=()):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        # Suppress cross-origin referrers while preserving Origin on same-origin
        # form submissions from Chromium on plain HTTP private addresses.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob: https:; font-src 'self' data:; connect-src 'self'; "
                         "object-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        for key, val in headers:
            self.send_header(key, val)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status, message):
        self._send(status, json.dumps({"error": message}, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _body(self, limit):
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
            raise ValueError
        size = int(lengths[0])
        if size > limit:
            raise ValueError
        result = self.rfile.read(size)
        if len(result) != size:
            raise ValueError
        return result

    def _token(self):
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        key = f"md_phone_{self.server.server_port}"
        return jar[key].value if key in jar else ""

    def _handle(self):
        gateway = self.server.gateway
        host = f"{self.server.server_address[0]}:{self.server.server_port}"
        if self.headers.get_all("Host", []) != [host]:
            return self._send(403, _pair_page(message="请使用电脑上显示的配对地址。"))
        if not (_private(self.client_address[0]) or self.client_address[0] == "127.0.0.1"):
            return self._send(403, _pair_page(message="请连接电脑所在的局域网。"))
        origins = self.headers.get_all("Origin", [])
        if (origins and origins != ["http://" + host]) or self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            return self._send(403, _pair_page(message="请直接打开电脑上显示的配对地址。"))
        try:
            target = urlsplit(self.path)
            query = parse_qs(target.query, keep_blank_values=True, max_num_fields=100)
        except ValueError:
            return self._send(400, _pair_page())
        if target.scheme or target.netloc or target.fragment or not self.path.startswith("/"):
            return self._send(403, _pair_page())
        if target.path == "/pair" and self.command == "POST":
            return self._pair()
        token = self._token()
        if not gateway._authenticated(self.server, token):
            return self._send(401, _pair_page((query.get("code") or [""])[0] if target.path == "/pair" else ""))
        if self.command == "GET" and target.path == "/pair":
            return self._send(303, b"", headers=(("Location", "/"),))
        if "artifact" in query:
            return self._error(403, "此操作仅限电脑端。")
        if self.command == "GET" and target.path in _REMOTE_SESSION_PATHS:
            with gateway._lock:
                if not gateway._authenticated(self.server, token):
                    return self._send(401, _pair_page())
                read_only = bool(gateway._read_only)
            body = json.dumps({"isRemote": True, "readOnly": read_only}, ensure_ascii=False).encode("utf-8")
            return self._send(200, body, "application/json; charset=utf-8")
        resolved = extension_route(target.path)
        permission_path = resolved[1] if resolved else target.path
        if self.command == "GET":
            from src.interface.http_server import STUDIO_STATIC
            allowed = (target.path in _READ_PATHS or permission_path in _READ_PATHS or target.path in STUDIO_STATIC)
            if not allowed:
                return self._error(403, "此操作仅限电脑端。")
            return self._proxy(token)
        if self.command != "POST":
            return self._error(403, "此操作仅限电脑端。")
        if self.headers.get_content_type() != "application/json":
            return self._error(403, "请从命定织谱页面操作。")
        try:
            raw = self._body(512 * 1024)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except (UnicodeError, ValueError, RecursionError):
            return self._error(400, "请求内容无效或过长。")
        action = data.get("action")
        rehearsal = target.path == "/api/studio/rehearsal"
        protagonist_read = (
            target.path == "/api/studio/protagonist/action"
            and action == "growth_view"
        )
        if (permission_path in _READ_ONLY_POST_PATHS
                or protagonist_read
                or (rehearsal and action in ("context", "session_get", "actor_reference", "scenes_list", "preset_selection"))):
            return self._proxy(token, raw)
        if not _phone_write_allowed(permission_path, data):
            return self._error(403, "此操作仅限电脑端。")
        return self._proxy(token, raw, writing=True)

    def _pair(self):
        try:
            if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                raise ValueError
            fields = parse_qs(self._body(128).decode("ascii"), max_num_fields=1, strict_parsing=True)
            code = (fields.get("code") or [""])[0]
        except (ValueError, UnicodeError):
            code = ""
        status, token = self.server.gateway._pair(self.server, code, self.client_address[0],
                                                  self.headers.get("User-Agent", ""))
        if not token:
            message = "尝试次数过多，请稍后再试。" if status == 429 else "配对码无效或已过期，请查看电脑上的新配对码。"
            return self._send(status, _pair_page(message=message))
        cookie = f"md_phone_{self.server.server_port}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=86400"
        return self._send(303, b"", headers=(("Location", "/"), ("Set-Cookie", cookie)))

    def _proxy(self, token, raw=None, *, writing=False):
        gateway = self.server.gateway
        upstream_origin = f"http://127.0.0.1:{gateway.studio_port}"
        headers = {"Host": f"127.0.0.1:{gateway.studio_port}", "Origin": upstream_origin}
        if raw is not None:
            headers["Content-Type"] = "application/json"
        connection = http.client.HTTPConnection("127.0.0.1", gateway.studio_port, timeout=60)
        try:
            # Revocation and the write lock take effect on every dispatch. Keep slow
            # upstream reads outside this lock so the desktop can always kick a device.
            with gateway._lock:
                if not gateway._authenticated(self.server, token):
                    return self._send(401, _pair_page())
                if writing and gateway._read_only:
                    return self._error(403, "当前为只读阅览，请在电脑端开启轻操作。")
                connection.request(self.command, self.path, body=raw, headers=headers)
            response = connection.getresponse()
            mime = response.getheader("Content-Type", "application/octet-stream")
            payload = response.read()
            if mime.partition(";")[0].lower() == "application/json" and 200 <= response.status < 300:
                data = _local_links(json.loads(payload), upstream_origin)
                payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self._send(response.status, payload, mime)
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            self._error(502, "暂时无法连接电脑上的命定织谱。")
        finally:
            connection.close()

    do_GET = do_POST = do_HEAD = do_DELETE = do_PUT = do_PATCH = do_OPTIONS = _handle
