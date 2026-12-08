"""Connect the three read-only workbenches to the studio extension router."""

from src.simulation.consistency_playtest import consistency_playtest_action


_PREFIX = "/api/studio/wo35/"
_GET = {"playtest/catalog", "consistency/scan", "consistency/original"}
_POST = {"playtest/analyze", "playtest/step", "expansion/matrix", "expansion/mvu-design"}


def _request(service, path, args, allowed):
    route = path.removeprefix(_PREFIX)
    if not path.startswith(_PREFIX) or route not in allowed:
        raise FileNotFoundError("未找到这项核查操作。")
    return consistency_playtest_action(service, {**args, "action": route})


def handle_get(service, path, first, qs):
    return _request(service, path, first, _GET)


def handle_post(service, path, body):
    return _request(service, path, body, _POST)
