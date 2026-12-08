"""《命定之诗》扩展 DLC 冲突扫描、多条目骨架与 `[!旧条目][>挂接目标]启用替换` 独立编译内核。

严格遵守项目红线：
1. 本机酒馆原件（官方世界书、`canDLC`、现装 `DLC`）及第三方扩展参考书全程严格只读，绝不修改或覆盖默认 `canDLC` 校验规则；
2. 第三方 EJS 严禁执行（禁止 eval / new Function / ejs.render），所有脚本一律经 `src.scanner.invoke_node_ejs_parser`（`node_helper/parse_ejs.mjs`）静态解析校验；
3. 任何磁盘写出均强制经过 `src.safety.assert_writable_path` 物理写护栏校验。
"""

from src.core.module_compat import bind_legacy_module as _bind
from . import (
    worldbook_entries as _worldbook_entries,
    directives as _directives,
    templates as _templates,
    reference_books as _reference_books,
    conflict_rules as _conflict_rules,
    conflict_scanner as _conflict_scanner,
    packager as _packager,
)

__all__ = [
    "CANDLC_CORE_PROTOCOLS",
    "CANDLC_WARNING_SUFFIX",
    "EXPANSION_TYPES",
    "EXPANSION_TEMPLATES",
    "ExpansionCompileError",
    "OFFICIAL_MVU_ROOT_KEYS",
    "SCHEMA_VERSION",
    "apply_recommended_directives",
    "build_enable_replace_comment",
    "compile_expansion_worldbook",
    "generate_enable_replace_entry",
    "parse_expansion_directives",
    "scaffold_expansion_tree",
    "scan_expansion_conflicts",
    "verify_expansion_entries_ejs",
]

_bind(
    __name__,
    _worldbook_entries,
    _directives,
    _templates,
    _reference_books,
    _conflict_rules,
    _conflict_scanner,
    _packager,
    exports=__all__,
)
