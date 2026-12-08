"""《命定织谱》自身检查更新、自动检查开关与一键安全升级路由。"""

from __future__ import annotations

import os
from http import HTTPStatus
from pathlib import Path

from src.core.safety import PROJECT_ROOT
from src.core.self_update import (
    apply_update,
    check_for_updates,
    detect_installed_hosts,
    get_update_status,
    save_update_settings,
)


class SelfUpdateRoutes:
    def _self_update_roots(self) -> tuple[Path, Path, Path]:
        project_root = getattr(self.ctx, "project_root", None) or PROJECT_ROOT
        data_dir = getattr(self.ctx, "data_dir", None) or self.ctx.dossiers_dir.parent
        home_dir = getattr(self.ctx, "home_dir", None) or Path.home()
        return Path(project_root), Path(data_dir), Path(home_dir)

    def _self_update_get(self, path: str, qs: dict) -> None:
        if path == "/api/studio/self-update/status":
            self._check_studio_origin()
            project_root, data_dir, home_dir = self._self_update_roots()
            result = get_update_status(
                project_root=project_root,
                data_dir=data_dir,
                home_dir=home_dir,
            )
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知自更新路径: {path}"})

    def _self_update_post(self, path: str) -> None:
        if path == "/api/studio/self-update/check":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            project_root, data_dir, home_dir = self._self_update_roots()
            result = check_for_updates(
                force=bool(body.get("force", True)),
                project_root=project_root,
                data_dir=data_dir,
            )
            result["detectedHosts"] = detect_installed_hosts(home_dir)
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return

        if path == "/api/studio/self-update/settings":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            _, data_dir, _ = self._self_update_roots()
            saved = save_update_settings(
                {"autoCheckEnabled": bool(body.get("autoCheckEnabled", True))},
                data_dir=data_dir,
            )
            self._send_json(HTTPStatus.OK, {"ok": True, **saved}, {"Cache-Control": "no-store"})
            return

        if path == "/api/studio/self-update/apply":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            project_root, data_dir, home_dir = self._self_update_roots()
            result = apply_update(
                confirmed=bool(body.get("confirmed")),
                port=self.server.server_port,
                server_pid=os.getpid(),
                project_root=project_root,
                data_dir=data_dir,
                home_dir=home_dir,
                dry_run=bool(body.get("dryRun", False)),
            )
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知自更新接口: {path}"})
