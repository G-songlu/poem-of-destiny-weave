"""Translate bookmarks from the retired auditor page to the current studio."""

import re
from urllib.parse import parse_qsl, urlencode


def modern_bookmark(path: str, query: str) -> str | None:
    """Return a local redirect, retaining unrelated keys, repeated values and blanks."""
    pairs = parse_qsl(query, keep_blank_values=True)
    first = dict(reversed(pairs))
    view = first.get("view")
    replacements = {}
    if path != "/workshop" and first.get("dossier"):
        # A dossier's graph is still an active detail tab in the modern reader.
        return None
    if view == "audit":
        replacements = {"view": "workshop-suite", "tab": "guardrail"}
    elif view in {"event", "graph"}:
        replacements = {"view": "events"}
        uid = first.get("uid", "")
        if re.fullmatch(r"[0-9]+", uid) and "sourceRef" not in first:
            replacements["sourceRef"] = f"primary_dlc:uid:{uid.lstrip('0') or '0'}"
    elif view == "legacy-dossier":
        replacements = {"view": None}
    elif view == "patches" or (path == "/workshop" and view in {None, "", "merge"}):
        replacements = {"view": "workshop"}
    elif path != "/workshop":
        return None
    target = [(key, value) for key, value in replacements.items() if value is not None]
    target.extend((key, value) for key, value in pairs if key not in replacements)
    return "/?" + urlencode(target) if target else "/"
