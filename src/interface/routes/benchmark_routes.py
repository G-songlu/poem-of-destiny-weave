"""Offline benchmark actions shared by the chat client and the studio's HTTP reader."""

from datetime import datetime, timezone

from src.domain.dossier.dossier_workflow import view_url
from src.domain.studio_showcase import showcase_sheets
from src.simulation.tier_benchmark import (
    pin_reference, roster_payload, unpin_reference,
)


_PREFIX = "/api/studio/benchmark/"
_GET = {"roster", "reports"}
_POST = {"pin", "unpin", "run"}


def _tier(value):
    if value is None:
        return None
    if type(value) not in (str, int) or str(value) not in {"1", "2", "3", "4", "5", "6"}:
        raise ValueError("请选择第一至第六阶。")
    return int(value)


def _reports(service, tier):
    items = []
    for stamp, key, page in showcase_sheets(service.showcase_cache, "report"):
        value = page.get("value")
        report = value.get("report", value) if isinstance(value, dict) else {}
        benchmark = report.get("benchmark")
        if not isinstance(benchmark, dict) or (tier is not None and benchmark.get("tier") != tier):
            continue
        items.append({
            "reportKey": key, "title": page["title"], "tier": benchmark.get("tier"),
            "archetype": benchmark.get("archetype"),
            "createdAt": report.get("createdAt") or datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
            "badge": report.get("badge"), "viewURL": view_url(port=service.port, view="report", sheet=key),
        })
        if len(items) >= 24:
            break
    return {"items": items}


def tier_benchmark_action(service, args, *, custom_hooks=None):
    """Run and publish from chat. Only in-process callers can supply Python hooks."""
    action = args.get("action")
    if action == "roster":
        return roster_payload(service, _tier(args.get("tier")))
    if action == "reports":
        return _reports(service, _tier(args.get("tier")))
    if action == "pin":
        return pin_reference(service, args)
    if action == "unpin":
        return unpin_reference(service, args)
    if action == "run":
        raise ValueError(
            "残缺正则自动对标（benchmark run）已停用：试金石图鉴现保留 1–6 阶只读面板参照与钉选库。"
            "请改用助手通读双方全部设定进行的 100% 满机制酒馆推演"
            '（需要精确骰点调用 md_battle_report(action="roll_dice")），'
            "或在助手当前工作区编写零依赖标准库 Python 脚本完整实现机制，"
            "再通过 md_open_page(battleReport=...) 展示战报。"
        )
    raise FileNotFoundError("未找到这项对标操作。")


def _handle(service, path, args, allowed):
    action = path.removeprefix(_PREFIX)
    if not path.startswith(_PREFIX) or action not in allowed:
        raise FileNotFoundError("未找到这项对标操作。")
    return tier_benchmark_action(service, {**args, "action": action})


def handle_get(service, path, first, qs):
    return _handle(service, path, first, _GET)


def handle_post(service, path, body):
    return _handle(service, path, body, _POST)
