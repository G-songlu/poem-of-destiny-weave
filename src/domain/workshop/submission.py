"""按需「创意工坊投稿导出器」独立内核（WO-25D）。

服务「自用独立附加世界书 JSON（默认主路径）」之外的「创意工坊社区投稿（按需副路径）」，
覆盖四类规范投稿：
1. 角色投稿（character）：干净 `.txt` 本体 + 规范投稿贴模板 + 战斗协议自检摘要；
2. 种族投稿（race）：干净 `.txt` 本体 + 自动对齐官方 `uid=89`《种族概览》的单行概览文本与 `setvar` 注入片段；
3. 事件投稿（event）：入口/本体/关联角色多条目 `.txt` 集 + 变量协议（`事件.信号`/`事件.已完成事件`）与防冲突说明；
4. 扩展投稿（expansion）：多条目 `.txt` + 干净 `.json` 交付包 + 自动解析 `[!旧条目][>挂接目标]启用替换` 冲突替换清单。

安全铁律：
- 严禁执行第三方 EJS，所有静态解析均复用 `src.scanner.invoke_node_ejs_parser`（Node Acorn 零执行 AST）；
- 官方世界书、`canDLC` 与酒馆现装 DLC 全程严格只读，且基线加载不向 `data/` 写入快照；
- 所有落盘路径均经 `src.safety.assert_writable_path` 物理护栏校验，绝不越界写入。
"""

from src.core.module_compat import bind_legacy_module as _bind
from . import (
    submission_entries as _submission_entries,
    race_overview as _race_overview,
    submission_context as _submission_context,
    submission_preflight as _submission_preflight,
    submission_bundle as _submission_bundle,
)
from .submission_entries import (
    COVER_TAGS_LIMIT,
    PRESET_TAG_GROUPS,
    SUBMISSION_CATEGORIES,
    normalize_submission_taxonomy,
    submission_tag_spec,
)
from src.core.scanner import extract_life_tier_and_race

_bind(
    __name__,
    _submission_entries,
    _race_overview,
    _submission_context,
    _submission_preflight,
    _submission_bundle,
)
