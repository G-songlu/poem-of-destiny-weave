"""Loopback HTTP server, request lifecycle, cached static assets and local access checks."""

from __future__ import annotations

import json
import os
import re
import sys
import webbrowser
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from src.core.studio_runtime import StudioRuntime, build_fingerprint, studio_url
from src.interface.studio_service import StudioService
from src.domain.workshop.workshop_snapshot import preserve_installed_book
from src.core.portrait_cache import PortraitCache, local_persona_portrait, named_persona_portrait
from src.domain.knowledge_base import installed_character_gallery_urls, installed_character_portraits
from src.domain.workshop.compiler import DIST_DIR
from src.core.db import DEFAULT_DB_PATH
from src.domain.dossier.dossier_store import DOSSIERS_DIR, DossierConflict
from src.domain.workshop.patches import PATCHES_DIR
from src.core.safety import (
    CONFIG_PATH,
    PROJECT_ROOT,
    ProtectedEntryLockedError,
    SecurityViolationError,
    filesystem_path,
    get_source_paths,
)
from src.core.scanner import DLC_RAW_SNAPSHOT_PATH
from src.domain.workshop.workshop_updates import UpdateChanged, WorkshopUpdates

from .routes.bookmarks import modern_bookmark
from .routes.legacy_api_routes import LegacyApiRoutes
from .routes.self_update_routes import SelfUpdateRoutes
from .routes.studio_routes import StudioRoutes
from .routes.workshop_update_routes import WorkshopUpdateRoutes
from .web_assets import PROTAGONIST_SCRIPTS


WEB_DIR = PROJECT_ROOT / "web"
STUDIO_STATIC = {
    "/destiny-theme.css": "text/css; charset=utf-8",
    "/appearance.js": "text/javascript; charset=utf-8",
    "/studio.css": "text/css; charset=utf-8",
    "/studio.js": "text/javascript; charset=utf-8",
    "/preferences.css": "text/css; charset=utf-8",
    "/preferences.js": "text/javascript; charset=utf-8",
    "/protagonist.css": "text/css; charset=utf-8",
    "/workshop-events.css": "text/css; charset=utf-8",
    "/event-showcase.js": "text/javascript; charset=utf-8",
    "/character-directory.js": "text/javascript; charset=utf-8",
    "/event-topology.js": "text/javascript; charset=utf-8",
    "/source-reader.css": "text/css; charset=utf-8",
    "/vendor/marked.umd.js": "text/javascript; charset=utf-8",
    "/source-reader.js": "text/javascript; charset=utf-8",
    "/dossier-edition.js": "text/javascript; charset=utf-8",
    "/dossier-edition.css": "text/css; charset=utf-8",
    "/studio-controls.js": "text/javascript; charset=utf-8",
    "/studio-sync.js": "text/javascript; charset=utf-8",
    "/studio-controls.css": "text/css; charset=utf-8",
    "/codex-shell.js": "text/javascript; charset=utf-8",
    "/codex-shell.css": "text/css; charset=utf-8",
    "/build-board.js": "text/javascript; charset=utf-8",
    "/build-board.css": "text/css; charset=utf-8",
    "/build-compare.css": "text/css; charset=utf-8",
    "/build-compare.js": "text/javascript; charset=utf-8",
    "/battle-view.js": "text/javascript; charset=utf-8",
    "/battle-view.css": "text/css; charset=utf-8",
    "/tactics-lab.js": "text/javascript; charset=utf-8",
    "/tactics-lab.css": "text/css; charset=utf-8",
    "/reading-arrangement.js": "text/javascript; charset=utf-8",
    "/reading-arrangement.css": "text/css; charset=utf-8",
    "/rehearsal.js": "text/javascript; charset=utf-8",
    "/rehearsal.css": "text/css; charset=utf-8",
    "/character-relations.js": "text/javascript; charset=utf-8",
    "/character-relations.css": "text/css; charset=utf-8",
    "/updates.js": "text/javascript; charset=utf-8",
    "/workshop-suite.css": "text/css; charset=utf-8",
    "/workshop-suite.js": "text/javascript; charset=utf-8",
    "/expansion-sheet.css": "text/css; charset=utf-8",
    "/expansion-sheet.js": "text/javascript; charset=utf-8",
    "/codex-home.css": "text/css; charset=utf-8",
    "/codex-home.js": "text/javascript; charset=utf-8",
    "/lineage-drawer.css": "text/css; charset=utf-8",
    "/lineage-drawer.js": "text/javascript; charset=utf-8",
    "/remote-memory.css": "text/css; charset=utf-8",
    "/remote-memory.js": "text/javascript; charset=utf-8",
    "/lorebook-sim.css": "text/css; charset=utf-8",
    "/lorebook-sim.js": "text/javascript; charset=utf-8",
    "/consistency-lab.css": "text/css; charset=utf-8",
    "/consistency-lab.js": "text/javascript; charset=utf-8",
    "/benchmark-lab.css": "text/css; charset=utf-8",
    "/benchmark-lab.js": "text/javascript; charset=utf-8",
    "/era-legacy.css": "text/css; charset=utf-8",
    "/era-legacy.js": "text/javascript; charset=utf-8",
    "/assets/astrolabe-arcs.svg": "image/svg+xml",
    "/codex-worlds.css": "text/css; charset=utf-8",
    "/codex-motion.js": "text/javascript; charset=utf-8",
    "/assets/paper-cotton-day.webp": "image/webp",
    "/assets/card-back-night.webp": "image/webp",
    "/assets/card-back-day.webp": "image/webp",
    "/assets/card-back-tier1-night.webp": "image/webp",
    "/assets/card-back-tier1-day.webp": "image/webp",
    "/assets/card-back-tier2-night.webp": "image/webp",
    "/assets/card-back-tier2-day.webp": "image/webp",
    "/assets/card-back-tier3-night.webp": "image/webp",
    "/assets/card-back-tier3-day.webp": "image/webp",
    "/assets/card-back-tier4-night.webp": "image/webp",
    "/assets/card-back-tier4-day.webp": "image/webp",
    "/assets/card-back-tier5-night.webp": "image/webp",
    "/assets/card-back-tier5-day.webp": "image/webp",
    "/assets/card-back-tier6-night.webp": "image/webp",
    "/assets/card-back-tier6-day.webp": "image/webp",
    "/assets/card-back-tier7-night.webp": "image/webp",
    "/assets/card-back-tier7-day.webp": "image/webp",
    "/assets/banner-characters-night.webp": "image/webp",
    "/assets/banner-characters-day.webp": "image/webp",
    "/assets/banner-protagonist-night.webp": "image/webp",
    "/assets/banner-protagonist-day.webp": "image/webp",
    "/assets/banner-events-night.webp": "image/webp",
    "/assets/banner-events-day.webp": "image/webp",
    "/assets/banner-expansions-night.webp": "image/webp",
    "/assets/banner-expansions-day.webp": "image/webp",
    "/assets/banner-preferences-night.webp": "image/webp",
    "/assets/banner-preferences-day.webp": "image/webp",
    "/assets/night-star-rails.svg": "image/svg+xml",
    "/assets/day-watercolor-wash.svg": "image/svg+xml",
    "/assets/day-cotton-grain.svg": "image/svg+xml",
    "/assets/studio.ico": "image/x-icon",
}
STUDIO_STATIC.update({
    "/" + script: "text/javascript; charset=utf-8" for script in PROTAGONIST_SCRIPTS
})


class AppContext:
    def __init__(
        self,
        *,
        db_path: Path | None = None,
        patches_dir: Path | None = None,
        source_dlc_path: Path | None = None,
        dist_output_path: Path | None = None,
        dossiers_dir: Path | None = None,
        workshop_root: Path | None = None,
        report_blocks_path: Path | None = None,
        protagonists_dir: Path | None = None,
        opening_archive_dir: Path | None = None,
        enable_legacy_api: bool = False,
    ) -> None:
        self.db_path = db_path or DEFAULT_DB_PATH
        self.patches_dir = patches_dir or PATCHES_DIR
        self.source_dlc_path = source_dlc_path
        self.dist_output_path = dist_output_path
        self.dossiers_dir = DOSSIERS_DIR if dossiers_dir is None else dossiers_dir
        self.data_dir = self.dossiers_dir.parent
        self.report_blocks_path = report_blocks_path
        self.protagonists_dir = protagonists_dir
        self.opening_archive_dir = opening_archive_dir
        self.enable_legacy_api = bool(enable_legacy_api)
        self._portrait_lock = Lock()
        self._portrait_files = ()
        self._portrait_stamp = None
        self.portrait_cache = PortraitCache(self.dossiers_dir.parent / "cache" / "portraits")
        self._portrait_prewarm_stop = Event()
        self._portrait_prewarm = None
        self.source_configured = bool(source_dlc_path)
        self.detected_data_root: Path | None = None
        self.detected_source_paths: dict[str, Path] = {}
        self.source_guidance = ""
        live_dlc = source_dlc_path
        if live_dlc is None:
            try:
                paths = get_source_paths()
                live_dlc = paths.get("primary_dlc")
                self.source_configured = True
            except (ValueError, FileNotFoundError, OSError, KeyError):
                self.source_configured = False
                live_dlc = self._probe_unconfigured_sources()
        self._workshop = WorkshopUpdates(
            live_dlc, self.patches_dir,
            workshop_root or PROJECT_ROOT / "data" / "snapshots" / "workshop-updates",
            (dist_output_path.parent if dist_output_path else DIST_DIR) / "workshop-updates",
            initial_snapshot=DLC_RAW_SNAPSHOT_PATH if source_dlc_path is None else None,
            dossiers_dir=self.dossiers_dir,
            discover_books=(source_dlc_path is None),
        )
        self.web_assets = {
            path.relative_to(WEB_DIR).as_posix(): path.read_bytes()
            for path in (WEB_DIR / "studio.html", *(WEB_DIR / name.lstrip("/") for name in STUDIO_STATIC))
            if path.is_file()
        }

    def _probe_unconfigured_sources(self) -> Path | None:
        try:
            from tools.tavern_setup import detect_data_roots

            roots = detect_data_roots()
        except Exception:
            roots = []
        if len(roots) == 1:
            root = roots[0]
            self.detected_data_root = root
            try:
                self.detected_source_paths = get_source_paths({"tauritavern": {"live_data_root": str(root)}, "sources": {}})
            except (ValueError, FileNotFoundError, OSError, KeyError):
                self.detected_source_paths = {"live_data_root": root}
            self.source_guidance = (
                f"已自动探测到酒馆目录：{root}（尚未建立酒馆来源配置，当前以零配置探测模式启动；"
                "如需完整连接，请运行 py -3 -X utf8 -m tools.tavern_setup）。"
            )
            return self.detected_source_paths.get("primary_dlc")
        if len(roots) > 1:
            self.source_guidance = (
                f"检测到 {len(roots)} 个酒馆目录，当前以空源模式启动；"
                "请运行 py -3 -X utf8 -m tools.tavern_setup 指定目标酒馆目录。"
            )
            return None
        self.source_guidance = (
            "尚未接入本机酒馆，当前以空源模式启动；"
            "请运行 py -3 -X utf8 -m tools.tavern_setup 完成酒馆连接。"
        )
        return None

    @staticmethod
    def _file_stamps(paths):
        stamps = []
        for path in paths:
            try:
                info = path.stat()
                stamps.append((info.st_ino, info.st_size, info.st_mtime_ns))
            except OSError:
                stamps.append(None)
        return tuple(stamps)

    def indexed_portrait_cache(self, service):
        # A page of thumbnails shares one index. File replacements and changed book bindings invalidate it.
        with self._portrait_lock:
            if self._portrait_stamp != self._file_stamps(self._portrait_files):
                try:
                    config, books = service.character_books()
                except (OSError, ValueError):
                    config, books = {}, []
                sources = get_source_paths(config) if config else {}
                watch = {CONFIG_PATH, *(p for _, p, _ in books), *(p.parent for _, p, _ in books)}
                persona = None
                chat_personas = []
                if not service.source_dlc_path and sources.get("live_data_root"):
                    live_root = sources["live_data_root"]
                    settings = sources.get("settings_file")
                    watch.update({live_root / "settings", live_root / "settings" / "persona-state.json",
                                  live_root / "settings.json", live_root / "User Avatars"})
                    if settings is not None:
                        watch.add(settings)
                    persona = local_persona_portrait(live_root, settings)
                    if persona:
                        watch.add(persona.path)
                    from src.domain.protagonist.tavern_saves import chat_player_avatar
                    from src.core.worldbook_discovery import chat_directories
                    chats_dir = sources.get("chats_dir")
                    chats = set()
                    if chats_dir:
                        watch.add(chats_dir.parent)
                    for directory in chat_directories(chats_dir):
                        watch.add(directory)
                        chats.update(directory.glob("*.jsonl"))
                    if sources.get("primary_chat"):
                        chats.add(sources["primary_chat"])
                    watch.update(chats)
                    for filename in {chat_player_avatar(chat) for chat in chats} - {None}:
                        saved = named_persona_portrait(live_root, filename)
                        if saved is not None:
                            chat_personas.append(saved)
                            watch.add(saved.path)
                from src.domain.character.portrait_overrides import (
                    all_external_urls,
                    custom_local_portraits,
                    custom_portraits_dir,
                    overrides_index_path,
                )
                overrides_file = overrides_index_path(self.dossiers_dir)
                custom_dir = custom_portraits_dir(self.dossiers_dir)
                custom_locals = custom_local_portraits(self.dossiers_dir)
                watch.update({overrides_file, custom_dir, *(item.path for item in custom_locals)})
                self._portrait_files = tuple(sorted(watch))
                stamp = self._file_stamps(self._portrait_files)
                gallery = installed_character_gallery_urls(config, books)
                self.portrait_cache.replace_registered(
                    [
                        *installed_character_portraits(config, books).values(),
                        *(url for urls in gallery.values() for url in urls),
                        *all_external_urls(self.dossiers_dir),
                    ],
                    persona=persona,
                    chat_personas=chat_personas,
                    custom_portraits=custom_locals,
                )
                self._portrait_stamp = stamp
            return self.portrait_cache

    def studio(self, port: int) -> StudioService:
        return StudioService(dossiers_dir=self.dossiers_dir, db_path=self.db_path,
                             patches_dir=self.patches_dir, source_dlc_path=self.source_dlc_path,
                             dist_dir=self.dist_output_path.parent if self.dist_output_path else DIST_DIR, port=port,
                             report_blocks_path=self.report_blocks_path,
                             protagonists_dir=self.protagonists_dir,
                             opening_archive_dir=self.opening_archive_dir,
                             workshop_updates=self._workshop)

    def start_portrait_prewarm(self, port: int) -> None:
        self._portrait_prewarm = Thread(target=self._prewarm_portraits, args=(port,), name="portrait-prewarm", daemon=True)
        self._portrait_prewarm.start()

    def _prewarm_portraits(self, port: int) -> None:
        if self._portrait_prewarm_stop.is_set():
            return
        if os.name == "nt":
            from ctypes import WinDLL, wintypes

            kernel = WinDLL("kernel32", use_last_error=True)
            kernel.GetCurrentThread.restype = wintypes.HANDLE
            kernel.SetThreadPriority.argtypes = (wintypes.HANDLE, wintypes.INT)
            kernel.SetThreadPriority(kernel.GetCurrentThread(), -1)  # THREAD_PRIORITY_BELOW_NORMAL
        try:
            cache = self.indexed_portrait_cache(self.studio(port))
            cache.prewarm(self._portrait_prewarm_stop)
        except (OSError, ValueError):
            # Optional work. On demand, an updated source index can still be built by a request.
            return

    def stop_portrait_prewarm(self) -> None:
        self._portrait_prewarm_stop.set()

    def close_portraits(self) -> None:
        if self._portrait_prewarm is not None:
            self._portrait_prewarm.join()
        self.portrait_cache.close()

    @property
    def workshop(self):
        if self._workshop is None:
            raise FileNotFoundError("尚未接入 DLC 合集。安装合集后即可检查工坊更新。")
        return self._workshop

    def preserve_installed_sources(self) -> None:
        if self._workshop is None:
            return
        if self.workshop.live is not None:
            preserve_installed_book(self.workshop.live, self.workshop.root / "originals")
        self.workshop.remember_baseline()


class AuditorRequestHandler(StudioRoutes, SelfUpdateRoutes, WorkshopUpdateRoutes, LegacyApiRoutes, BaseHTTPRequestHandler):
    timeout = 30

    def __init__(self, *args: Any, ctx: AppContext, **kwargs: Any) -> None:
        self.ctx = ctx
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, path: Path) -> None:
        self._send_data(self.ctx.web_assets[path.name], "text/html; charset=utf-8")

    def _send_file(self, path: Path, content_type: str, *, download: bool = False) -> None:
        self._send_data(filesystem_path(path).read_bytes(), content_type, download_name=path.name if download else None)

    def _send_data(self, raw: bytes, content_type: str, *, download_name: str | None = None,
                   cache_control: str = "no-store") -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if download_name:
            fallback = re.sub(r"[^a-zA-Z0-9._ -]", "_", download_name)
            encoded = quote(download_name, safe="")
            self.send_header("Content-Disposition", f"""attachment; filename="{fallback}"; filename*=UTF-8''{encoded}""")
        else:
            self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(raw)

    def _studio(self) -> StudioService:
        return self.ctx.studio(self.server.server_port)

    def _check_studio_origin(self, *, write: bool = False, same_origin: bool = False) -> None:
        hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        host = self.headers.get("Host")
        if host not in hosts:
            raise SecurityViolationError("此接口只接受本机命定织谱地址。")
        if write or same_origin:
            origin = self.headers.get("Origin")
            allowed = {f"http://{host}"} if same_origin else {f"http://{address}" for address in hosts}
            if origin and origin not in allowed:
                raise SecurityViolationError("请在命定织谱完成该操作。")
        if write and self.headers.get_content_type() != "application/json":
            raise SecurityViolationError("请在命定织谱完成该操作。")

    def _read_json_body(self, max_bytes: int = 12 * 1024 * 1024) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= max_bytes:
            raise ValueError("提交内容太大。")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        body = json.loads(raw.decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("提交内容格式不正确。")
        return body

    def _studio_page(self, path, query, qs):
        if path != "/workshop" and "artifact" in qs:
            self._studio_download(qs["artifact"][0])
            return
        location = modern_bookmark(path, query)
        if location is None:
            self._send_html(WEB_DIR / "studio.html")
            return
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        try:
            if path == "/api/studio/status" and self.server.runtime is not None:
                self._send_json(HTTPStatus.OK, self.server.runtime.status(), {"Cache-Control": "no-store"})
                return
            if path in ("/", "/index.html", "/workshop"):
                self._studio_page(path, parsed.query, qs)
                return
            if path in STUDIO_STATIC:
                rel = path.lstrip("/")
                data = self.ctx.web_assets.get(rel)
                if data is None:
                    asset = WEB_DIR / rel
                    if not asset.is_file():
                        raise FileNotFoundError("未找到静态资源。")
                    data = asset.read_bytes()
                    self.ctx.web_assets[rel] = data
                self._send_data(data, STUDIO_STATIC[path])
                return
            if path.startswith("/api/studio/self-update/"):
                self._self_update_get(path, qs)
                return
            if path.startswith("/api/studio/"):
                self._studio_get(path, qs)
                return
            if path == "/api/workshop-update" or path.startswith("/api/workshop-update/"):
                return self._workshop_update_get(path, qs)
            if not self.ctx.enable_legacy_api:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "旧版接口已下线，请使用命定织谱接口。"})
                return
            self._check_studio_origin(write=False)
            self._legacy_get(path, qs)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # The page can cancel a read when the selected catalog item changes.
            return
        except UpdateChanged as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except FileNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except SecurityViolationError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/studio/shutdown":
                runtime = self.server.runtime
                token = self.headers.get("X-Studio-Shutdown", "")
                if runtime is None or self.headers.get("Origin") is not None or not runtime.authorized(token):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "此操作仅供本地启动器使用"})
                    return
                try:
                    self._send_json(HTTPStatus.ACCEPTED, {"stopping": True})
                finally:
                    self.server.shutdown()
                return
            if path.startswith("/api/studio/self-update/"):
                return self._self_update_post(path)
            if path.startswith("/api/studio/"):
                return self._studio_post(path)
            if path.startswith("/api/workshop-update/"):
                return self._workshop_update_post(path)
            if not self.ctx.enable_legacy_api:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "旧版接口已下线，请使用命定织谱接口。"})
                return
            content_length = int(self.headers.get("Content-Length") or 0)
            has_body = content_length > 0 or bool(self.headers.get("Transfer-Encoding"))
            if has_body or self.headers.get("Content-Type"):
                self._check_studio_origin(write=True)
            else:
                self._check_studio_origin(write=False, same_origin=True)
            self._legacy_post(path)
        except (DossierConflict, UpdateChanged) as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except ProtectedEntryLockedError as exc:
            self._send_json(HTTPStatus.LOCKED, {"error": str(exc)})
        except SecurityViolationError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except FileNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/studio/report-blocks":
                self._check_studio_origin(write=True, same_origin=True)
                result = self._studio().delete_report_block(self._read_json_body())
                self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
                return
            if not self.ctx.enable_legacy_api:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "旧版接口已下线，请使用命定织谱接口。"})
                return
            self._check_studio_origin(write=False, same_origin=True)
            self._legacy_delete(path, parsed)
        except DossierConflict as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except FileNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except SecurityViolationError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})


class StudioHTTPServer(ThreadingHTTPServer):
    # 页面切换时浏览器会并发请求脚本、样式和头像。
    request_queue_size = 64
    # 等待正在处理的归档和导出完成，再让启动器继续。
    daemon_threads = False
    runtime: StudioRuntime | None = None
    context: AppContext | None = None

    def server_close(self) -> None:
        if self.context is not None:
            self.context.stop_portrait_prewarm()
        super().server_close()
        if self.context is not None:
            self.context.close_portraits()


def create_server(
    host: str = "127.0.0.1",
    port: int = 18473,
    *,
    db_path: Path | None = None,
    patches_dir: Path | None = None,
    source_dlc_path: Path | None = None,
    dist_output_path: Path | None = None,
    dossiers_dir: Path | None = None,
    workshop_root: Path | None = None,
    report_blocks_path: Path | None = None,
    protagonists_dir: Path | None = None,
    opening_archive_dir: Path | None = None,
    preserve_on_start: bool = False,
    prewarm_portraits: bool = False,
    enable_legacy_api: bool = False,
) -> StudioHTTPServer:
    if host not in ("127.0.0.1", "localhost"):
        raise SecurityViolationError("Web UI 仅允许绑定本地回环地址 127.0.0.1")
    ctx = AppContext(
        db_path=db_path,
        patches_dir=patches_dir,
        source_dlc_path=source_dlc_path,
        dist_output_path=dist_output_path,
        dossiers_dir=dossiers_dir,
        workshop_root=workshop_root,
        report_blocks_path=report_blocks_path,
        protagonists_dir=protagonists_dir,
        opening_archive_dir=opening_archive_dir,
        enable_legacy_api=enable_legacy_api,
    )
    handler = partial(AuditorRequestHandler, ctx=ctx)
    server = StudioHTTPServer((host, port), handler)
    server.context = ctx
    if preserve_on_start:
        try:
            ctx.preserve_installed_sources()
        except (OSError, ValueError) as exc:
            # Allow opening existing dossiers when the configured Tavern is offline.
            print(f"本次启动未能建立酒馆合集恢复副本：{exc}", file=sys.stderr, flush=True)
    if prewarm_portraits:
        ctx.start_portrait_prewarm(server.server_port)
    return server


def serve_ui(
    port: int = 18473, open_browser: bool = True, *, exact_port: bool = False, build: str | None = None,
) -> None:
    build = build if build is not None else build_fingerprint()
    server: StudioHTTPServer | None = None
    ports = range(port, port + (1 if exact_port else 18))
    prewarm = os.environ.get("MINGDING_PORTRAIT_PREWARM") != "0"
    for candidate in ports:
        try:
            server = create_server("127.0.0.1", candidate, preserve_on_start=True, prewarm_portraits=prewarm)
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError(f"无法绑定本地端口 {port}，请核对端口占用。")

    runtime = StudioRuntime(port=server.server_port, build=build)
    server.runtime = runtime
    published = False
    try:
        runtime.publish()
        published = True
        url = studio_url(runtime.port)
        print(f"命定织谱已启动: {url}", flush=True)
        if server.context is not None and server.context.source_guidance:
            print(server.context.source_guidance, flush=True)
        print("原文件全程只读；按 Ctrl+C 可关闭服务。", flush=True)
        if open_browser:
            webbrowser.open(url)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭本地服务...", flush=True)
    finally:
        server.server_close()
        if published:
            runtime.remove()
