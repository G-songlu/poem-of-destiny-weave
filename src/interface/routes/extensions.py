"""Resolve semantic feature URLs and their historical HTTP aliases."""

_BASE = "/api/studio/"
# Each implementation also remains callable using its original Python handler contract.
_ROUTES = {
    "workshop": ("workshop_routes", "wo27"),
    "lineage": ("lineage_routes", "lineage"),
    "remote-memory": ("remote_memory_routes", "wo30"),
    "condensed": ("condensed_routes", "wo33/condensed"),
    "lorebook-sim": ("lorebook_sim_routes", "wo34"),
    "consistency": ("consistency_routes", "wo35"),
    "benchmark": ("benchmark_routes", "benchmark"),
    "era-legacy": ("era_legacy_routes", "era-legacy"),
}
_LEGACY = {old.split("/")[0]: module for module, old in _ROUTES.values()}


def extension_route(path: str) -> tuple[str, str] | None:
    """Return the route module and the exact request path it accepts."""
    if not path.startswith(_BASE):
        return None
    group, slash, action = path[len(_BASE):].partition("/")
    if not slash:
        return None
    if group in _ROUTES:
        module, old = _ROUTES[group]
        if group == "consistency" and action == "scan":
            action = "consistency/scan"
        return module, f"{_BASE}{old}/{action}"
    if group in _LEGACY:
        return _LEGACY[group], path
    return None
