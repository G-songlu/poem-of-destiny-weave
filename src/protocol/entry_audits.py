"""官方 uid=62 生命层级叙事标尺 & uid=7 MVU 变量路径静态校验内核（WO-25B）。

核心能力：
1. 模块 A（audit_narrative_scale）：动态只读加载官方世界书 uid=62 / uid=61 基线（带离线兜底），
   校验飞行门槛、虚海存活、短生种岁月积累/寿元标尺、战力与社会位格锚定、西幻用词边界，
   严格豁免 <user>、长生种、天然具翼种族与东方设定。
2. 模块 B（audit_mvu_paths）：动态只读加载官方 uid=7 / uid=5 / uid=6 / uid=540 路径树，
   并自动提取本机 canDLC 与 现装 DLC 的 [mvu_update] / 事件扩展命名空间白名单；
   复用 src.scanner.invoke_node_ejs_parser 零执行静态提取 EJS、JSON Patch、_.get/_.set 与文本写入指令，
   精准诊断只读字段改写、非法根键/拼写错误（含编辑距离纠偏建议）、值类型/范围越界及事件初始化/删信号禁区。
3. 模块 C（audit_entry_narrative_and_mvu）：一键统一聚合入口，返回与 combat_guardrail 同构的审查摘要。

安全铁律：
- 对酒馆原件全程只读，严禁写入真实 data/ 目录或酒馆目录；
- 严禁执行任何第三方 EJS / JavaScript 脚本。
"""

from src.core.module_compat import bind_legacy_module as _bind
from . import (
    guardrail_sources as _guardrail_sources,
    narrative_guardrail as _narrative_guardrail,
    mvu_schema as _mvu_schema,
    mvu_references as _mvu_references,
    mvu_constraints as _mvu_constraints,
    mvu_guardrail as _mvu_guardrail,
    entry_guardrail as _entry_guardrail,
)

_bind(
    __name__,
    _guardrail_sources,
    _narrative_guardrail,
    _mvu_schema,
    _mvu_references,
    _mvu_constraints,
    _mvu_guardrail,
    _entry_guardrail,
)
