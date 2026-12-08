"""Installed workshop updates, archive versions and exports."""

from __future__ import annotations

import json
from http import HTTPStatus

from src.domain.workshop.workshop_snapshot import original_archive, original_entries
from src.domain.character.oc_export import download_name, export_oc, oc_artifact
from src.domain.knowledge_base import full_entry_hash
from src.core.safety import entry_name, filesystem_path, sha256_bytes


class WorkshopUpdateRoutes:
    def _dual_track_workshop(self):
        workshop = getattr(self.ctx, "_workshop", None)
        if workshop is not None:
            if getattr(workshop, "dossiers_dir", None) is None and getattr(self.ctx, "dossiers_dir", None) is not None:
                workshop.dossiers_dir = self.ctx.dossiers_dir
            return workshop
        return self._studio().workshop_updates_instance()

    def _workshop_update_get(self, path, qs):
        if path == "/api/workshop-update/overview":
            self._check_studio_origin()
            book_key = (qs.get("bookKey") or [None])[0] or None
            result = self._dual_track_workshop().check_all(book_key=book_key)
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/workshop-update/books":
            self._check_studio_origin()
            result = {"books": self._dual_track_workshop().list_books()}
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/workshop-update/book-entries":
            self._check_studio_origin()
            book_key = (qs.get("bookKey") or [""])[0].strip()
            if not book_key:
                raise ValueError("请指定要查看的世界书 bookKey。")
            entries = self._dual_track_workshop().list_book_entries(book_key)
            self._send_json(HTTPStatus.OK, {"bookKey": book_key, "entries": entries}, {"Cache-Control": "no-store"})
            return
        if path == "/api/workshop-update/mod-diff":
            self._check_studio_origin()
            book_key = (qs.get("bookKey") or [None])[0] or None
            item_id = (qs.get("id") or [None])[0] or None
            result = self._dual_track_workshop().diff_modifications(book_key=book_key, item_id=item_id)
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/workshop-update/overlay-download":
            self._check_studio_origin()
            artifact_id = (qs.get("id") or [""])[0].strip()
            target = self._dual_track_workshop().overlay_artifact(artifact_id)
            self._send_data(
                filesystem_path(target).read_bytes(),
                "application/json",
                download_name="我的第三方魔改覆写包.json",
            )
            return
        if path == "/api/workshop-update/compat-download":
            self._check_studio_origin()
            artifact_id = (qs.get("id") or [""])[0].strip()
            target = self._dual_track_workshop().compat_artifact(artifact_id)
            download_filename = (qs.get("filename") or [target.name])[0].strip() or target.name
            self._send_data(
                filesystem_path(target).read_bytes(),
                "application/json",
                download_name=download_filename,
            )
            return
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
            book_key = (qs.get("bookKey") or [None])[0] or None
            workshop = self._dual_track_workshop() if book_key else self.ctx.workshop
            directory = workshop._book_originals_dir(book_key) if book_key else (workshop.root / "originals")
            live_source = workshop._monitored_books().get(book_key, {}).get("path") if book_key else workshop.live
            if path.endswith("/originals"):
                editions = []
                if filesystem_path(directory).is_dir():
                    for file in filesystem_path(directory).glob("*.zip"):
                        try:
                            archive = original_archive(live_source, directory, file.name)
                        except FileNotFoundError:
                            continue
                        editions.append({"name": archive.name, "savedAt": file.stat().st_mtime})
                self._send_json(HTTPStatus.OK, sorted(editions, key=lambda row: row["savedAt"], reverse=True),
                                {"Cache-Control": "no-store"})
                return
            name = (qs.get("name") or [""])[0]
            if path.endswith("/oc-entries"):
                rows = original_entries(live_source, directory, name)
                self._send_json(HTTPStatus.OK, [{"uid": uid, "title": entry_name(str(entry.get("comment") or "")) or f"条目 {uid}"} for uid, entry in rows.items()],
                                {"Cache-Control": "no-store"})
            else:
                self._send_file(original_archive(live_source, directory, name), "application/zip", download=True)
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
        if path == "/api/workshop-update/check-all":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            book_key = body.get("bookKey") or body.get("book_key") or None
            result = self._dual_track_workshop().check_all(book_key=book_key)
            self._send_json(HTTPStatus.OK, result)
            return
        if path == "/api/workshop-update/resolve-dossier":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            result = self._dual_track_workshop().resolve_dossier_update(
                str(body.get("dossierId") or body.get("dossier_id") or ""),
                str(body.get("branchId") or body.get("branch_id") or "main"),
                str(body.get("resolution") or ""),
                text=body.get("text"),
                book_key=body.get("bookKey") or body.get("book_key") or None,
            )
            self._send_json(HTTPStatus.OK, result)
            return
        if path == "/api/workshop-update/export-overlay":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            result = self._dual_track_workshop().export_overlay_a(
                book_key=body.get("bookKey") or body.get("book_key") or None,
                dossier_ids=body.get("dossierIds") if "dossierIds" in body else body.get("dossier_ids"),
                patch_ids=body.get("patchIds") if "patchIds" in body else body.get("patch_ids"),
            )
            self._send_json(HTTPStatus.OK, result)
            return
        if path == "/api/workshop-update/export-compat":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            result = self._dual_track_workshop().export_compat_b(
                book_key=body.get("bookKey") or body.get("book_key") or None,
                source=str(body.get("source") or "workshop"),
                review=body.get("review"),
            )
            self._send_json(HTTPStatus.OK, result)
            return
        if path == "/api/workshop-update/adopt-manual":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            book_key = str(body.get("bookKey") or body.get("book_key") or "").strip()
            uid = body.get("uid")
            if not book_key or uid is None or str(uid).strip() == "":
                raise ValueError("收编旧酒馆手改条目需要指定 bookKey 与 uid。")
            old_book = body.get("oldOriginalBook") or body.get("old_original_book")
            result = self._dual_track_workshop().adopt_manual_edit(
                book_key,
                uid,
                old_original_book=old_book if isinstance(old_book, dict) else None,
                name=body.get("name"),
            )
            self._send_json(HTTPStatus.OK, result)
            return
        if path == "/api/workshop-update/independent-oc":
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            book_key = body.get("bookKey") or body.get("book_key") or None
            workshop = self._dual_track_workshop() if book_key else self.ctx.workshop
            directory = workshop._book_originals_dir(book_key) if book_key else (workshop.root / "originals")
            live_source = workshop._monitored_books().get(book_key, {}).get("path") if book_key else workshop.live
            rows = original_entries(live_source, directory, body.get("name") or "")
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
