"""Installed workshop updates, archive versions and exports."""

from __future__ import annotations

import json
from http import HTTPStatus

from src.domain.workshop.workshop_snapshot import original_archive, original_entries
from src.domain.character.oc_export import download_name, export_oc, oc_artifact
from src.domain.knowledge_base import full_entry_hash
from src.core.safety import entry_name, filesystem_path, sha256_bytes


class WorkshopUpdateRoutes:
    def _workshop_update_get(self, path, qs):
        if path == "/api/workshop-update/shared-clean":
            self._check_studio_origin()
            result = self.ctx.workshop.shared_clean((qs.get("project") or [""])[0], (qs.get("key") or [""])[0], (qs.get("uid") or [None])[0])
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/workshop-update/independent-oc":
            self._check_studio_origin()
            version = (qs.get("version") or [""])[0]
            target = oc_artifact(self._studio().dist_dir, version)
            raw = filesystem_path(target).read_bytes()
            if sha256_bytes(raw) != version:
                raise ValueError("这份导出文件已变化，请重新生成。")
            entry = next(iter(json.loads(raw)["entries"].values()))
            self._send_data(raw, "application/json", download_name=download_name(entry))
            return
        if path in {"/api/workshop-update/original", "/api/workshop-update/originals", "/api/workshop-update/oc-entries"}:
            self._check_studio_origin()
            workshop = self.ctx.workshop
            directory = workshop.root / "originals"
            if path.endswith("/originals"):
                editions = []
                for file in filesystem_path(directory).glob("*.zip"):
                    try:
                        archive = original_archive(workshop.live, directory, file.name)
                    except FileNotFoundError:
                        continue
                    editions.append({"name": archive.name, "savedAt": file.stat().st_mtime})
                self._send_json(HTTPStatus.OK, sorted(editions, key=lambda row: row["savedAt"], reverse=True),
                                {"Cache-Control": "no-store"})
                return
            name = (qs.get("name") or [""])[0]
            if path.endswith("/oc-entries"):
                rows = original_entries(workshop.live, directory, name)
                self._send_json(HTTPStatus.OK, [{"uid": uid, "title": entry_name(str(entry.get("comment") or "")) or f"条目 {uid}"} for uid, entry in rows.items()],
                                {"Cache-Control": "no-store"})
            else:
                self._send_file(original_archive(workshop.live, directory, name), "application/zip", download=True)
            return
        if path in {"/api/workshop-update", "/api/workshop-update/download", "/api/workshop-update/entry"}:
            self._check_studio_origin()
            source = (qs.get("source") or ["workshop"])[0]
            if path.endswith("/download"):
                review = (qs.get("review") or [""])[0]
                self._send_file(self.ctx.workshop.download(source, review), "application/json", download=True)
            elif path.endswith("/entry"):
                review = (qs.get("review") or [""])[0]
                index = int((qs.get("index") or ["-1"])[0])
                self._send_json(HTTPStatus.OK, self.ctx.workshop.entry_comparison(source, review, index), {"Cache-Control": "no-store"})
            else:
                self._send_json(HTTPStatus.OK, self.ctx.workshop.read(source), {"Cache-Control": "no-store"})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知路径: {path}"})

    def _workshop_update_post(self, path):
        if path == "/api/workshop-update/independent-oc":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            workshop = self.ctx.workshop
            rows = original_entries(workshop.live, workshop.root / "originals", body.get("name") or "")
            entry = rows.get(str(body.get("uid")))
            if not entry:
                raise FileNotFoundError("这份备份里没有所选条目。")
            receipt = export_oc(entry, full_entry_hash(entry), dist=self._studio().dist_dir, port=self.server.server_port)
            self._send_json(HTTPStatus.OK, receipt)
            return
        if path in {"/api/workshop-update/check", "/api/workshop-update/choose", "/api/workshop-update/generate",
                    "/api/workshop-update/toggle-patch"}:
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            workshop = self.ctx.workshop
            if path.endswith("/check"):
                result = workshop.check(body.get("book"), replace_installed=body.get("replaceInstalled", False))
            elif path.endswith("/choose"):
                if "localUid" in body:
                    result = workshop.choose_local(body["source"], body["review"], body["localUid"], body["resolution"])
                else:
                    result = workshop.choose(body["source"], body["review"], body["patch"], body["resolution"], body.get("text"))
            elif path.endswith("/toggle-patch"):
                result = workshop.toggle_patch(body["source"], body["review"], body["patch"], body["enabled"])
            else:
                result = workshop.generate(body["source"], body["review"])
            self._send_json(HTTPStatus.OK, result)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})
