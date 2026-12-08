"""Condensed reading arrangement endpoints for the local studio (v2 per-entry hashes)."""

import json

from src.domain.condensed_arrangement import condensed_arrangement_action


_PREFIXES = ("/api/studio/wo33/condensed/", "/api/studio/condensed/")


def _normalize_payload(payload: dict) -> dict:
    result = dict(payload or {})
    if isinstance(result.get("entryHashes"), str):
        raw = result["entryHashes"].strip()
        if not raw:
            result.pop("entryHashes", None)
        else:
            try:
                result["entryHashes"] = json.loads(raw)
            except ValueError as exc:
                raise ValueError("entryHashes 参数不是有效的 JSON 对象。") from exc
    if isinstance(result.get("merge"), str):
        lowered = result["merge"].strip().lower()
        if lowered in {"1", "true", "yes"}:
            result["merge"] = True
        elif lowered in {"0", "false", "no"}:
            result["merge"] = False
    return result


def handle_request(handler, service, method, path, payload, qs):
    route = None
    for prefix in _PREFIXES:
        if path.startswith(prefix):
            route = path.removeprefix(prefix)
            break
    if route is not None and (method, route) in {
        ("GET", "status"), ("POST", "apply"), ("POST", "reset"),
    }:
        return condensed_arrangement_action(service, {**_normalize_payload(payload), "action": route})
    raise FileNotFoundError("没有这个精简阅览操作。")


def handle_get(service, path, first, qs):
    return handle_request(None, service, "GET", path, first, qs)


def handle_post(service, path, body):
    return handle_request(None, service, "POST", path, body, None)
