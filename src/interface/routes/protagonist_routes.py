"""Player character pages, actions and downloadable artifacts."""

from __future__ import annotations

import mimetypes
from http import HTTPStatus

from src.core.safety import SecurityViolationError


class ProtagonistRoutes:
    def _protagonist_get(self, path, first, service):
        if path == "/api/studio/protagonists":
            result = service.protagonists_overview()
        elif path == "/api/studio/protagonist":
            if first.get("save"):
                result = service.protagonist_tavern_save_detail(first.get("save", ""))
            else:
                result = service.protagonist_detail(first.get("id", ""))
        elif path == "/api/studio/protagonist/official-catalog":
            result = service.protagonist_official_catalog(
                category=first.get("category", ""),
                support=first.get("support", ""),
                query=first.get("q", ""),
            )
        elif path == "/api/studio/protagonist/opening-archive":
            result = service.protagonist_opening_archive()
        elif path == "/api/studio/protagonist/partner-candidates":
            result = service.protagonist_partner_candidates(first.get("q", ""))
        elif path == "/api/studio/protagonist/export":
            exported = service.protagonist_export(first.get("id", ""), first.get("format", "preset"))
            if first.get("download") in {"1", "true", "yes"}:
                mime = "text/plain; charset=utf-8" if exported["format"] == "persona" else "application/json; charset=utf-8"
                self._send_data(exported["content"].encode("utf-8"), mime, download_name=exported["filename"])
                return
            result = exported
        elif path == "/api/studio/protagonist/asset":
            target = service.protagonist_asset_path(first.get("id", ""), first.get("file", ""))
            mime = mimetypes.guess_type(target.name)[0]
            if mime not in {"image/png", "image/jpeg", "image/gif", "image/webp"}:
                raise SecurityViolationError("主控立绘文件格式不受支持。")
            self._send_file(target, mime)
            return
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "未找到命定织谱页面。"})
            return
        self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})

    def _protagonist_post(self, path):
        if path in {"/api/studio/protagonist/action", "/api/studio/protagonist"}:
            self._check_studio_origin(write=True)
            result = self._studio().protagonist_action(self._read_json_body(), origin="web")
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})
