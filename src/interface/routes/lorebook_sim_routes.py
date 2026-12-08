"""HTTP actions and short-lived result handles for the lorebook simulator."""

from __future__ import annotations

import secrets
from collections import OrderedDict
from pathlib import Path
from threading import Lock

from src.core.module_compat import bind_legacy_module as _bind_legacy
from src.core.safety import get_source_paths, load_config
from src.simulation import lorebook_sources as _sources
from src.simulation.lorebook_simulator import count_tokens
from src.simulation.lorebook_sources import _books, _diagnoses, _public_defaults, _run, _sample, _saves, _source_catalog


_PREFIX = "/api/studio/wo34/"
_RUNS = OrderedDict()
_RUNS_LOCK = Lock()


def lorebook_sim_action(service, args):
    action = args.get("action", "sources")
    config = load_config()
    paths = get_source_paths(config)
    if service.source_dlc_path is not None:
        paths["primary_dlc"] = service.source_dlc_path
    if action == "sources":
        warnings = []
        sources, default_selected_ids = _source_catalog(service, config, paths, warnings=warnings)
        return {
            "sources": sources,
            "defaultSelectedIds": default_selected_ids,
            "saves": _saves(service, paths),
            "defaults": _public_defaults(paths),
            "warnings": warnings,
        }
    if action == "sample-chat":
        return _sample(paths, args)
    if action not in ("simulate", "diagnose"):
        raise ValueError("没有这个世界书透视操作。")
    scope = str(service.dossiers.dossiers_dir.resolve())
    if action == "simulate":
        result = _run(service, config, paths, args)
        result["runId"] = secrets.token_urlsafe(18)
        rows = _diagnoses(result)
        with _RUNS_LOCK:
            _RUNS[(scope, result["runId"])] = rows
            while len(_RUNS) > 6:
                _RUNS.popitem(last=False)
        return result
    rebuilt_run_id = None
    if run_id := args.get("runId"):
        with _RUNS_LOCK:
            rows = _RUNS.get((scope, run_id))
        if rows is None:
            fallback_args = args.get("lastBody") if isinstance(args.get("lastBody"), dict) else None
            if fallback_args is None and any(k in args for k in ("messages", "sourceIds", "customBooks")):
                fallback_args = args
            if fallback_args is None:
                raise ValueError("这次透视结果已过期，请重新仿真。")
            rebuilt = _run(service, config, paths, fallback_args)
            rebuilt_run_id = secrets.token_urlsafe(18)
            rows = _diagnoses(rebuilt)
            with _RUNS_LOCK:
                _RUNS[(scope, rebuilt_run_id)] = rows
                while len(_RUNS) > 6:
                    _RUNS.popitem(last=False)
    else:
        rows = _diagnoses(_run(service, config, paths, args))
    row = rows.get(args.get("entryId"))
    if row is None:
        raise FileNotFoundError("本次仿真没有这条条目。")
    reason = row["reason"]
    task = (f"请按酒馆世界书规则复核《{row['sourceName']}》中的「{row['title']}」。"
            f"本次透视结果为「{reason}」。请结合原有主词、次词和扫描楼数，建议最小改动及一句验证用对话。")
    payload = {"entry": row, "reason": reason, "instruction": task}
    if rebuilt_run_id is not None:
        payload["runId"] = rebuilt_run_id
        payload["rebuilt"] = True
    return payload


def handle_get(service, path, first, qs):
    route = path.removeprefix(_PREFIX)
    if route not in ("sources", "sample-chat"):
        raise FileNotFoundError("没有这个世界书透视页面。")
    return lorebook_sim_action(service, {**first, "action": route})


def handle_post(service, path, body):
    route = path.removeprefix(_PREFIX)
    if route not in ("simulate", "diagnose"):
        raise FileNotFoundError("没有这个世界书透视操作。")
    return lorebook_sim_action(service, {**body, "action": route})


_bind_legacy(__name__, _sources)
