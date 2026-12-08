"""命定织谱的手机随身阅读与 OC 灵感库入口。"""

from threading import Lock

from src.interface.lan_remote import LanRemote
from src.domain.memory_library import (OC_ACTIONS, MemoryLibrary, delete_preference_inbox, list_preference_inbox,
                             promote_preference_to_rule, set_preference_pool_enabled, upsert_preference_inbox)


_PREFIX = "/api/studio/wo30/"
_gateways = {}
_gateways_lock = Lock()


def _gateway(service):
    # 主服务为每个请求新建 StudioService，手机会话属于同一监听端口和数据目录。
    root = service.dossiers.dossiers_dir.parent.resolve()
    key = (root, service.port)
    with _gateways_lock:
        if key not in _gateways:
            _gateways[key] = LanRemote(service.port, root)
        return _gateways[key]


def handle_get(service, path, first, qs):
    if path == "/api/studio/remote-session":
        return {"isRemote": False, "readOnly": False}
    route = path.removeprefix(_PREFIX)
    if route == "remote/session":
        return {"isRemote": False, "readOnly": False}
    if route == "remote/status":
        return _gateway(service).status()
    library = MemoryLibrary(service)
    if route == "memory/library":
        return {**library.matrix(), "preferences": library.preferences()["preferences"]}
    if route == "memory/preference":
        return list_preference_inbox(service)
    if route == "memory/summary":
        return {"summary": library.context_summary()}
    raise FileNotFoundError("找不到手机随身阅读或灵感库页面。")


def handle_post(service, path, body):
    route = path.removeprefix(_PREFIX)
    if route.startswith("remote/"):
        gateway = _gateway(service)
        if route == "remote/start":
            return gateway.start(body.get("ip") or None)
        if route == "remote/stop":
            return gateway.stop()
        if route == "remote/refresh":
            return gateway.rotate_code()
        if route == "remote/kick":
            return gateway.kick_all()
        if route == "remote/lock":
            if type(body.get("read_only")) is not bool:
                raise ValueError("请选择是否开启只读阅览。")
            return gateway.set_read_only(body["read_only"])
    library = MemoryLibrary(service)
    action = route.removeprefix("memory/")
    if route.startswith("memory/") and action in OC_ACTIONS:
        return library.dispatch(action, body, created_by="player")
    if route == "memory/compare":
        return library.compare(body)
    if route == "memory/preference":
        return upsert_preference_inbox(service, body)
    if route == "memory/preference/delete":
        return delete_preference_inbox(service, body.get("id"))
    if route == "memory/preference/toggle":
        return set_preference_pool_enabled(service, body.get("poolEnabled"))
    if route == "memory/preference/promote":
        return promote_preference_to_rule(service, body.get("id"), body.get("expectedRevision"))
    raise FileNotFoundError("手机随身阅读或灵感库不支持此操作。")
