"""让网页与聊天助手使用相同的编年操作入口。"""

from src.domain.era_legacy.actions import era_legacy_action


_PREFIX = "/api/studio/era-legacy/"


def _dispatch(service, path, args, allowed):
    action = path.removeprefix(_PREFIX)
    if not path.startswith(_PREFIX) or action not in allowed:
        raise FileNotFoundError("未找到这项后世编年操作。")
    return era_legacy_action(service, {**args, "action": action})


def handle_get(service, path, first, qs):
    return _dispatch(service, path, first, {"catalog", "get"})


def handle_post(service, path, body):
    if path == _PREFIX + "preview":
        return era_legacy_action(service, {**body, "action": "extract", "persist": False})
    return _dispatch(service, path, body, {"extract", "save", "delete", "audit-sim", "compile"})
