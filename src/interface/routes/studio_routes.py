"""HTTP handlers for the studio archive, previews and authoring actions."""

from __future__ import annotations

import base64
import binascii
import mimetypes
import re
from http import HTTPStatus
from importlib import import_module
from typing import Any

from src.core.portrait_cache import PortraitUnavailable
from src.core.sync_stamp import sync_stamp
from src.domain.character.character_panel import list_worldlines, read_character_panel
from src.core.safety import SecurityViolationError, assert_writable_path, filesystem_path, sha256_bytes

from .extensions import extension_route
from .protagonist_routes import ProtagonistRoutes


def _is_unambiguous_installed_file_ref(service, ref_id: str) -> bool:
    if not isinstance(ref_id, str) or ":file:" not in ref_id:
        return False
    try:
        from src.domain.knowledge_base import _normalized_character_name

        characters = (service.tavern_characters(include_build=False) or {}).get("characters") or []
    except Exception:
        return False
    matched = next((row for row in characters if isinstance(row, dict) and row.get("sourceRef") == ref_id), None)
    if matched is None:
        return False
    norm_name = _normalized_character_name(str(matched.get("name") or ""))
    if not norm_name:
        return False
    same_name_refs = {
        row.get("sourceRef")
        for row in characters
        if isinstance(row, dict) and _normalized_character_name(str(row.get("name") or "")) == norm_name
    }
    return len(same_name_refs) == 1


class StudioRoutes(ProtagonistRoutes):
    def _studio_get(self, path: str, qs: dict) -> None:
        self._check_studio_origin(same_origin=path == "/api/studio/report-blocks")
        service = self._studio()
        first = {key: values[0] for key, values in qs.items()}
        if path == "/api/studio/sync-stamp":
            result = sync_stamp(service, first.get("scopes"), first.get("id"))
        elif path == "/api/studio/home":
            result = service.home_overview()
        elif path == "/api/studio/remote-session":
            result = {"isRemote": False, "readOnly": False}
        elif path == "/api/studio/dossiers":
            result = service.dossier_catalog(first.get("query", ""))
        elif path == "/api/studio/preferences":
            result = service.preference_page(first)
        elif path in {"/api/studio/protagonist", "/api/studio/protagonists"} or path.startswith("/api/studio/protagonist/"):
            return self._protagonist_get(path, first, service)
        elif path == "/api/studio/reading-arrangement":
            result = service.call("md_reading_arrangement", {**first, "action": "status"})
        elif path == "/api/studio/portrait":
            if set(qs) != {"key", "variant"} or any(len(values) != 1 for values in qs.values()):
                raise ValueError("请选择名录中的角色立绘与尺寸。")
            key, variant = first["key"], first["variant"]
            if not re.fullmatch(r"[a-f0-9]{64}", key) or variant not in {"thumb", "card", "full"}:
                raise ValueError("立绘标识或尺寸无效。")
            cache = self.ctx.indexed_portrait_cache(service)
            try:
                raw, mime = cache.get(key, variant)
            except KeyError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "角色立绘未登记。"}, {"Cache-Control": "no-store"})
            except PortraitUnavailable:
                self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "立绘暂未载入，请稍后重试。"}, {"Cache-Control": "no-store"})
            else:
                self._send_data(raw, mime, cache_control="public, max-age=86400, immutable")
            return
        elif path == "/api/studio/events":
            from src.domain.event.event_showcase import event_catalog
            result = event_catalog(self.ctx.dossiers_dir, port=service.port, source_dlc=service.source_dlc_path)
        elif path == "/api/studio/event-graph":
            from src.domain.event.event_showcase import installed_event_graph

            ref_id = first.get("refId", "")
            if not ref_id:
                raise ValueError("请提供事件来源标识。")
            graph = installed_event_graph(ref_id, source_dlc=service.source_dlc_path)
            result = {"refId": ref_id, "graph": graph}
        elif path == "/api/studio/tavern-characters":
            result = service.tavern_characters()
        elif path == "/api/studio/tactics/actors":
            result = service.tactics_actors()
        elif path == "/api/studio/tactics/actor":
            result = service.tactics_actor(first.get("sourceRef", ""), first.get("form"), first.get("versionId"))
        elif path == "/api/studio/dossier":
            result = service.context(first)
        elif path == "/api/studio/diff":
            result = service.dossier_diff(first)
        elif path == "/api/studio/showcase":
            result = service.showcase(first)
        elif path == "/api/studio/report-blocks":
            result = service.report_blocks()
        elif path == "/api/studio/cabinet":
            result = service.cabinet(first.get("view", ""))
        elif path == "/api/studio/worldbook-export":
            digest = first.get("version", "")
            target = service.dossier_export_artifact(first.get("format", ""), digest)
            raw = filesystem_path(target).read_bytes()
            if sha256_bytes(raw) != digest:
                raise ValueError("这份世界书导出已变化，请重新生成后下载。")
            self._send_data(raw, "application/json", download_name=target.name)
            return
        elif path == "/api/studio/battles":
            from src.simulation.battle_report import handle_battle_report

            battle = {"action": "list", "dossierId": first["dossierId"], "branchId": first.get("branchId", "main")}
            if first.get("reportId"):
                battle.update(action="read", reportId=first["reportId"], round=int(first.get("round", 1)))
            result = handle_battle_report(service, battle)
            if "report" in result:
                page = service.enrich_battle_page({"kind": "report", "value": result["report"]})
                result.update({key: page[key] for key in ("portraits", "badge", "skillGlossary")})
        elif path == "/api/studio/source":
            offset = int(first.get("offset", 0))
            if offset < 0 or not first.get("refId"):
                raise ValueError("请从来源链接打开原文。")
            result = service.source_page({**first, "offset": offset})
        elif path == "/api/studio/portrait-override":
            from src.domain.character.portrait_overrides import get_target_override

            result = get_target_override(service.dossiers.dossiers_dir, first.get("target", ""))
        elif path == "/api/studio/character-panel":
            from src.domain.character.portrait_overrides import get_target_override

            ref_id = first.get("refId", "")
            paths = {"primary_dlc": service.source_dlc_path} if service.source_dlc_path and ref_id.startswith("primary_dlc:uid:") else None
            installed_build = _is_unambiguous_installed_file_ref(service, ref_id)
            override = None
            if ref_id:
                try:
                    override = get_target_override(service.dossiers.dossiers_dir, ref_id)
                except ValueError:
                    override = None
            linked = service.find_dossier_by_source(ref_id) if ref_id else None
            source_state = service.source_project_state(ref_id) if ref_id else None
            result = read_character_panel(first, source_page=service.source_page, source_paths=paths,
                                          baseline_loader=service.dossiers.protocol_baseline,
                                          installed_portraits=service.installed_portraits(),
                                          installed_gallery_urls=service.installed_gallery_urls(),
                                          installed_build=installed_build,
                                          portrait_override=override,
                                          linked_dossier=linked,
                                          dossiers_dir=service.dossiers.dossiers_dir,
                                          source_state=source_state,
                                          service=service)
        elif path == "/api/studio/worldlines":
            result = list_worldlines(
                service,
                char_name=first.get("name") or first.get("charName"),
                source_ref=first.get("sourceRef") or first.get("refId"),
                dossier_id=first.get("dossierId"),
            )
        elif path == "/api/studio/character-relations":
            from src.domain.character.character_relations import character_relations

            result = character_relations(service, first)
        elif path == "/api/studio/character-relations/focus":
            from src.domain.character.character_relations import focus_character_relations

            result = focus_character_relations(service, first)
        elif path == "/api/studio/version":
            result = service.dossiers.version(first["dossierId"], first["versionId"], first.get("branchId", "main"))
        elif extension_route(path) is not None:
            self._dispatch_extension_api("GET", path, first, qs)
            return
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "未找到命定织谱页面。"})
            return
        self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})

    def _dispatch_extension_api(
        self, method: str, path: str, payload: dict[str, Any], qs: dict[str, list[str]] | None = None
    ) -> None:
        # Each public alias delegates to the same method as its historical URL.
        route = extension_route(path)
        if route is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "未找到扩展接口地址。"})
            return
        module_name, handler_path = route
        module = import_module("." + module_name, __package__)
        service = self._studio()
        if method == "GET":
            result = module.handle_get(service, handler_path, payload, qs)
        else:
            result = module.handle_post(service, handler_path, payload)
        if isinstance(result, dict) and isinstance(result.get("_download"), dict):
            dl = result["_download"]
            raw = dl.get("bytes")
            if isinstance(raw, str):
                raw = raw.encode("utf-8")
            self._send_data(
                bytes(raw or b""),
                str(dl.get("mime") or "application/octet-stream"),
                download_name=str(dl.get("filename") or "export.bin"),
            )
            return
        self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})

    def _studio_download(self, relative: str) -> None:
        self._check_studio_origin()
        if not re.fullmatch(r"dos_[a-zA-Z0-9_-]+/(?:main|dir_[a-z0-9]+)/[0-9a-f]{20}/(?:manuscript\.(?:md|txt)|script\.ejs|(?:voice-)?worldbook\.json)", relative):
            raise FileNotFoundError("未找到导出文件。")
        root = (self._studio().dist_dir / "studio").resolve()
        target = assert_writable_path(root / relative)
        if not target.is_relative_to(root):
            raise SecurityViolationError("导出文件超出本地目录。")
        self._send_file(target, "application/octet-stream", download=True)

    def _studio_post(self, path: str) -> None:
        if path == "/api/studio/dossier-exception":
            self._check_studio_origin(write=True, same_origin=True)
            result = self._studio().dossier_exception(self._read_json_body())
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/studio/preferences":
            self._check_studio_origin(write=True)
            result = self._studio().preference_page(self._read_json_body(), update=True)
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if extension_route(path) is not None:
            self._check_studio_origin(write=True)
            if path in {"/api/studio/era-legacy/preview", "/api/studio/era-legacy/extract"}:
                body = self._read_json_body(max_bytes=256 * 1024 * 1024)
            else:
                body = self._read_json_body()
            self._dispatch_extension_api("POST", path, body)
            return
        if path == "/api/studio/protagonist" or path.startswith("/api/studio/protagonist/"):
            return self._protagonist_post(path)
        if path == "/api/studio/showcase/rename":
            self._check_studio_origin(write=True)
            from src.domain.studio_showcase import rename_showcase

            result = rename_showcase(self._studio(), self._read_json_body())
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/studio/report-blocks":
            self._check_studio_origin(write=True, same_origin=True)
            result = self._studio().save_report_block(self._read_json_body())
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/studio/tactics/simulate":
            self._check_studio_origin(write=True)
            result = self._studio().tactics_simulate(self._read_json_body())
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path in {"/api/studio/reading-arrangement", "/api/studio/rehearsal"}:
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            if path.endswith("/rehearsal"):
                from src.domain.character.rehearsal import rehearsal

                result = rehearsal(self._studio(), body, origin="web")
            else:
                result = self._studio().call("md_reading_arrangement", body)
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/studio/portrait-override":
            self._check_studio_origin(write=True)
            result = self._handle_portrait_override_post(self._studio(), self._read_json_body())
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path == "/api/studio/dossier-manage":
            self._check_studio_origin(write=True)
            result = self._handle_dossier_manage_post(self._studio(), self._read_json_body())
            self._send_json(HTTPStatus.OK, result, {"Cache-Control": "no-store"})
            return
        if path in {"/api/studio/export", "/api/studio/record"}:
            self._check_studio_origin(write=True)
            body = self._read_json_body()
            service = self._studio()
            if path == "/api/studio/record":
                if body.get("action") not in {"collection", "rollback", "fork", "rename", "template"}:
                    raise ValueError("请选择纳入合集、新建分支、改名、更新模板或恢复指定版本。")
                result = service.dossiers.change(body, origin="web")
            else:
                if body.get("format") not in {"md", "txt", "json", "ejs", "whole_entry", "collection"}:
                    raise ValueError("请先选择可下载的导出格式。")
                result = service.audit_export(body)
            self._send_json(HTTPStatus.OK, result)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})

    @staticmethod
    def _handle_portrait_override_post(service, body: dict[str, Any]) -> dict[str, Any]:
        from src.domain.character.portrait_overrides import (
            add_url,
            remove_item,
            reset_target,
            set_cover,
            upload_local,
        )

        action = str(body.get("action") or "").strip()
        dossiers_dir = service.dossiers.dossiers_dir
        target = body.get("target")
        if action == "add_url":
            set_as_cover = body["setCover"] if "setCover" in body else body.get("set_cover", True)
            return add_url(
                dossiers_dir,
                target,
                body.get("url"),
                title=body.get("title", ""),
                set_cover=set_as_cover,
            )
        if action == "upload":
            encoded = (
                body.get("dataUrl")
                or body.get("contentBase64")
                or body.get("imageBase64")
                or body.get("data")
                or ""
            )
            if not isinstance(encoded, str) or not encoded.strip():
                raise ValueError("请提供要上传的图片数据。")
            payload_b64 = encoded.strip()
            if payload_b64.startswith("data:"):
                if "," not in payload_b64:
                    raise ValueError("图片 Data URL 格式无效。")
                payload_b64 = payload_b64.split(",", 1)[1]
            if len(payload_b64) > 12 * 1024 * 1024:
                raise ValueError("图片大小超过 8 MB 上限。")
            try:
                raw_bytes = base64.b64decode(payload_b64, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError("图片 Base64 编码数据无效。") from exc
            set_as_cover = body["setCover"] if "setCover" in body else body.get("set_cover", True)
            return upload_local(
                dossiers_dir,
                target,
                raw_bytes,
                filename=str(body.get("filename") or ""),
                title=body.get("title", ""),
                set_cover=set_as_cover,
            )
        if action == "set_cover":
            item_id = body.get("itemId") or body.get("item_id") or body.get("id")
            active_index = body["activeIndex"] if "activeIndex" in body else body.get("active_index")
            return set_cover(dossiers_dir, target, item_id=item_id, active_index=active_index)
        if action == "remove":
            item_id = body.get("itemId") or body.get("item_id") or body.get("id")
            return remove_item(dossiers_dir, target, item_id)
        if action == "reset":
            return reset_target(dossiers_dir, target)
        raise ValueError("不支持的立绘覆写操作。")

    @staticmethod
    def _handle_dossier_manage_post(service, body: dict[str, Any]) -> dict[str, Any]:
        action = str(body.get("action") or "").strip()
        if action == "create":
            kind = body.get("kind", "character")
            if kind not in ("character", "event"):
                raise ValueError("请选择角色或事件草稿。")
            open_payload = {
                "name": body.get("name"),
                "tagline": str(body.get("tagline") or "")[:500],
                "kind": kind,
                "expectedRevision": 0,
                "operationId": body.get("operationId"),
            }
            for key in ("content", "manuscript", "structuredDraft", "eventGraph", "templateSpec", "combatEnabled", "lifeTier", "worldbookFields"):
                if key in body and body[key] is not None:
                    open_payload[key] = body[key]
            return service.dossiers.open(open_payload)
        if action in {"delete", "delete_dossier"}:
            return service.delete_dossier_draft(body)
        if action == "open_from_source":
            return service.open_dossier_from_source(body)
        if action == "bind_source":
            return service.bind_dossier_source(body)
        raise ValueError("不支持的档案管理操作。")
