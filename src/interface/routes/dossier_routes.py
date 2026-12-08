"""HTTP operations on dossiers, their materials, dialogue and revisions."""

from __future__ import annotations

import re
from http import HTTPStatus
from urllib.parse import parse_qs

from src.core.ai_gateway import chat_with_dossier, import_external_dialogue_reply
from src.domain.dossier.dossier_store import (
    DossierConflict,
    create_dossier,
    delete_dossier,
    export_dossier_output,
    rollback_dossier_version,
    update_dossier_settings,
)


def _reviewed_revision(body: dict) -> int:
    revision = body.get("expectedRevision")
    if type(revision) is not int or revision < 0:
        raise DossierConflict("请重新打开当前档案，核对版本后再提交。")
    return revision



class LegacyDossierRoutes:
    def _dossier_post(self, path):
        if path == "/api/dossiers":
            body = self._read_json_body()
            created = create_dossier(
                name=str(body.get("name") or "未命名新角色"),
                tagline=str(body.get("tagline") or ""),
                standalone_generic=bool(body.get("standalone_generic", True)),
                combat_enabled=bool(body.get("combat_enabled", False)),
                reference_entry_uid=int(body["reference_entry_uid"]) if body.get("reference_entry_uid") not in (None, "") else None,
                dossiers_dir=self.ctx.dossiers_dir,
            )
            self._send_json(HTTPStatus.CREATED, created)
            return
        m_dos_sub = re.fullmatch(r"/api/dossiers/([a-zA-Z0-9_-]+)/([a-z-]+)", path)
        if m_dos_sub:
            did, action = m_dos_sub.group(1), m_dos_sub.group(2)
            body = self._read_json_body()
            if action == "settings":
                d = update_dossier_settings(
                    did,
                    name=body.get("name"),
                    tagline=body.get("tagline"),
                    standalone_generic=body.get("standalone_generic") if "standalone_generic" in body else None,
                    combat_enabled=body.get("combat_enabled") if "combat_enabled" in body else None,
                    reference_entry_uid=int(body["reference_entry_uid"]) if body.get("reference_entry_uid") not in (None, "") else None,
                    clear_reference_uid=bool(body.get("clear_reference_uid", False)),
                    formal_markdown=body.get("formal_markdown") if "formal_markdown" in body else None,
                    structured_draft=body.get("structured_draft") if "structured_draft" in body else None,
                    expected_revision=_reviewed_revision(body),
                    reason=str(body.get("reason") or "更新档案配置与文稿"),
                    dossiers_dir=self.ctx.dossiers_dir,
                )
                self._send_json(HTTPStatus.OK, d)
                return
            if action == "rollback":
                d = rollback_dossier_version(did, str(body["version_id"]), expected_revision=_reviewed_revision(body), dossiers_dir=self.ctx.dossiers_dir)
                self._send_json(HTTPStatus.OK, d)
                return
            if action == "chat":
                res = chat_with_dossier(
                    did,
                    str(body.get("message") or ""),
                    focus_stage=str(body.get("focus_stage") or "free"),
                    auto_retrieve=bool(body.get("auto_retrieve", True)),
                    dossiers_dir=self.ctx.dossiers_dir,
                    db_path=self.ctx.db_path,
                    expected_revision=body.get("expectedRevision"),
                    operation_id=body.get("operationId"),
                )
                self._send_json(HTTPStatus.OK, res)
                return
            if action == "import-reply":
                res = import_external_dialogue_reply(
                    did,
                    str(body.get("reply_text") or ""),
                    dossiers_dir=self.ctx.dossiers_dir,
                    expected_revision=body.get("expectedRevision"),
                    operation_id=body.get("operationId"),
                    reply_to_operation_id=body.get("replyToOperationId"),
                )
                self._send_json(HTTPStatus.OK, res)
                return
            if action == "export":
                res = export_dossier_output(
                    did,
                    fmt=str(body.get("format") or "markdown"),
                    dossiers_dir=self.ctx.dossiers_dir,
                    db_path=self.ctx.db_path,
                    patches_dir=self.ctx.patches_dir,
                )
                self._send_json(HTTPStatus.OK, res)
                return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})

    def _dossier_delete(self, path, parsed):
        values = parse_qs(parsed.query).get("expectedRevision", [])
        version = int(values[0]) if len(values) == 1 and values[0].isascii() and values[0].isdecimal() else None
        reviewed_revision = _reviewed_revision({"expectedRevision": version})
        m_dos_del = re.fullmatch(r"/api/dossiers/([a-zA-Z0-9_-]+)", path)
        if m_dos_del:
            removed = delete_dossier(m_dos_del.group(1), expected_revision=reviewed_revision, dossiers_dir=self.ctx.dossiers_dir)
            self._send_json(HTTPStatus.OK, {"deleted": m_dos_del.group(1), "file": str(removed)})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})
