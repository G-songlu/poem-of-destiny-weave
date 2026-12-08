"""依照 MVU 路径树检查字段、操作、取值和只读限制。"""

from __future__ import annotations

from typing import Any

from .guardrail_sources import _best_candidate, _make_finding
from .mvu_schema import (
    _OFFICIAL_JSONPATCH_OPS,
    _ROOT_ALIASES,
    _SEGMENT_ALIASES,
    _looks_like_event_core_typo,
)


def _correct_remaining_segments(
    node: dict[str, Any],
    remaining: list[str],
    prefix_segs: list[str],
    parent_alias_scope: str,
) -> list[str]:
    """沿着权威 Schema 树对剩余多级路径做贪心拼写纠偏（如 `法力.上限.基础` -> `法力值.上限._基础`）。"""
    out = list(prefix_segs)
    cur = node
    scope = parent_alias_scope
    for seg in remaining:
        if cur.get("kind") != "object":
            out.append(seg)
            continue
        fields = cur.get("fields") or {}
        if seg in fields:
            out.append(seg)
            cur = fields[seg]
            scope = seg
            continue
        if cur.get("wildcard") is not None and not fields:
            out.append(seg)
            cur = cur["wildcard"]
            scope = f"{scope}.*"
            continue
        cand, _ = _best_candidate(seg, fields.keys(), _SEGMENT_ALIASES.get(scope))
        if cand is not None and cand in fields:
            out.append(cand)
            cur = fields[cand]
            scope = cand
        else:
            out.append(seg)
            break
    return out


def _validate_single_path(
    segs: list[str],
    canonical: str,
    mvu_baseline: dict[str, Any],
    *,
    self_declared_event_keys: set[str],
    is_write_op: bool,
) -> dict[str, Any]:
    """沿 MVU 路径树验证单条路径，返回结构化判定与拼写纠偏建议。"""
    schema = mvu_baseline["schema"]
    ext_prefixes: list[str] = mvu_baseline["extension_prefixes"]
    ext_schemas: dict[str, dict[str, Any]] = mvu_baseline["extension_schemas"]

    if not segs:
        return {"valid": True, "namespace_kind": "official_core", "node": schema, "issue": None, "suggestion": None}

    root = segs[0]

    # 0. 检查用户显式允许的自定义扩展前缀（如 extra_allowed_prefixes 含 世界.月历 等）
    matched_ext = None
    for pref in ext_prefixes:
        if canonical == pref or canonical.startswith(pref + "."):
            if matched_ext is None or len(pref) > len(matched_ext):
                matched_ext = pref

    # 1. 根键不在官方 7 大根键中
    if root not in schema["fields"]:
        if matched_ext is not None:
            return {"valid": True, "namespace_kind": "known_extension", "node": None, "issue": None, "suggestion": None}
        # 计算根键拼写纠偏建议
        cand, _ = _best_candidate(root, schema["fields"].keys(), _ROOT_ALIASES)
        suggestion: str | None = None
        if cand:
            if "." in cand:
                # 别名映射到多级路径，如 好感度 -> 关系列表.<角色名>.好感度
                if root == "好感度" and len(segs) >= 2:
                    suggestion = f"关系列表.{segs[1]}.好感度"
                elif len(segs) >= 2:
                    suggestion = f"{cand}.{'.'.join(segs[1:])}"
                else:
                    suggestion = cand
            else:
                # 根键纠正后再尝试纠正后续层级
                root_node = schema["fields"].get(cand)
                if root_node and len(segs) > 1:
                    corrected = _correct_remaining_segments(root_node, segs[1:], [cand], cand)
                    suggestion = ".".join(corrected)
                else:
                    suggestion = cand
        return {
            "valid": False,
            "namespace_kind": "unknown",
            "node": None,
            "issue": "unknown_root",
            "severity": "error",
            "bad_segment": root,
            "suggestion": suggestion,
            "source_ref": mvu_baseline["source"],
        }

    # 2. 沿官方树逐段向下校验
    cur_node = schema["fields"][root]
    parent_scope = root
    traversed = [root]

    for idx in range(1, len(segs)):
        seg = segs[idx]

        # 数组末尾 `-` 或数字下标（仅对 list_str 节点合法）
        if cur_node.get("kind") == "scalar":
            if cur_node.get("type") == "list_str" and (seg == "-" or seg.isdigit() or seg == "<dynamic>"):
                traversed.append(seg)
                continue
            # 对标量节点继续向下钻取是不合法路径
            return {
                "valid": False,
                "namespace_kind": "unknown",
                "node": cur_node,
                "issue": "typo_path",
                "severity": "error",
                "bad_segment": seg,
                "suggestion": ".".join(traversed),
                "source_ref": cur_node.get("source_ref", mvu_baseline["source"]),
            }

        fields = cur_node.get("fields") or {}
        wildcard = cur_node.get("wildcard")

        # 精确命中官方固定子键
        if seg in fields:
            traversed.append(seg)
            cur_node = fields[seg]
            parent_scope = seg
            continue

        # 动态变量段（如 `stat_data.关系列表[key][field]` 中的 `<dynamic>`）：无法静态判定具体字段名，按合法动态路径放行
        if seg in ("<dynamic>", "<EJS_DYNAMIC>"):
            return {
                "valid": True,
                "namespace_kind": "official_core",
                "node": None,
                "issue": None,
                "suggestion": None,
            }

        # 特殊节点：`事件.*` 下的扩展命名空间 vs 拼写错误
        if cur_node.get("allow_event_namespace") and idx == 1:
            typo_core = _looks_like_event_core_typo(seg)
            if typo_core is not None:
                tail = [s for s in segs[idx + 1:] if s != "-"]
                fixed = ".".join([*traversed, typo_core, *tail])
                return {
                    "valid": False,
                    "namespace_kind": "unknown",
                    "node": None,
                    "issue": "typo_path",
                    "severity": "error",
                    "bad_segment": seg,
                    "suggestion": fixed,
                    "source_ref": "官方世界书#uid=7",
                }
            # 命中已知扩展命名空间（如 事件.冒险者扩展 / 事件.月历 / 事件.黑翼的远征 等）
            ns_key = f"事件.{seg}"
            if matched_ext is not None or ns_key in ext_prefixes:
                # 若该扩展由 [mvu_update] 解析出显式已知子键集合，顺便检查子键拼写纠偏
                ext_meta = ext_schemas.get(ns_key)
                if ext_meta and ext_meta.get("fields") and idx + 1 < len(segs):
                    child_seg = segs[idx + 1]
                    known_level1 = {
                        fp.split(".")[2] for fp in ext_meta["fields"] if len(fp.split(".")) >= 3
                    }
                    if known_level1 and child_seg != "<dynamic>" and child_seg not in known_level1:
                        cand, dist = _best_candidate(child_seg, known_level1)
                        if cand is not None and dist <= 2:
                            fixed = ".".join([*traversed, seg, cand, *segs[idx + 2:]])
                            return {
                                "valid": False,
                                "namespace_kind": "known_extension",
                                "node": None,
                                "issue": "typo_path",
                                "severity": "warning",
                                "bad_segment": child_seg,
                                "suggestion": fixed,
                                "source_ref": ext_meta["source"],
                            }
                return {
                    "valid": True,
                    "namespace_kind": "known_extension",
                    "node": None,
                    "issue": None,
                    "suggestion": None,
                }
            # 当前条目内部声明的独立事件命名空间：事件.<事件名>.<字段>（二级嵌套且未撞核心键）
            if len(segs) >= 3 or seg in self_declared_event_keys:
                return {
                    "valid": True,
                    "namespace_kind": "event_scoped_custom",
                    "node": None,
                    "issue": None,
                    "suggestion": None,
                }
            # 单层未知键（如 `事件.未知标志` 既不是核心键也不在扩展命名空间）
            return {
                "valid": False,
                "namespace_kind": "unknown",
                "node": None,
                "issue": "typo_path",
                "severity": "warning",
                "bad_segment": seg,
                "suggestion": f"事件.<事件名>.{seg}",
                "source_ref": "官方世界书#uid=7",
            }

        # 检查是否命中扩展前缀（如 extra_allowed_prefixes 中的 世界.月历.*）
        cur_dot = ".".join([*traversed, seg])
        if any(cur_dot == pref or cur_dot.startswith(pref + ".") for pref in ext_prefixes):
            return {"valid": True, "namespace_kind": "known_extension", "node": None, "issue": None, "suggestion": None}

        # 通配字典节点（如 关系列表.<角色名> / 背包.<物品名> / 任务列表.<任务名> / 效果.<效果名>）
        if wildcard is not None:
            traversed.append(seg)
            cur_node = wildcard
            parent_scope = f"{parent_scope}.*"
            continue

        # 固定对象节点下找不到该子键 → 拼写纠偏
        alias_map = _SEGMENT_ALIASES.get(parent_scope) or _SEGMENT_ALIASES.get(traversed[-1])
        cand, dist = _best_candidate(seg, fields.keys(), alias_map)
        suggestion = None
        if cand is not None and cand in fields:
            corrected = _correct_remaining_segments(fields[cand], segs[idx + 1:], [*traversed, cand], cand)
            suggestion = ".".join(corrected)
        # 明确拼写错误或别名误写报 error；无近似候选的非标准附加自定义子键（如 /关系列表/魔勒/关系）在非只读场景下报 warning
        sev = "error" if (suggestion is not None or parent_scope in ("主角", "世界", "上限", "属性", "新闻", "登神长阶")) else "warning"
        return {
            "valid": False,
            "namespace_kind": "unknown",
            "node": None,
            "issue": "typo_path",
            "severity": sev,
            "bad_segment": seg,
            "suggestion": suggestion,
            "source_ref": cur_node.get("source_ref", mvu_baseline["source"]),
        }

    return {
        "valid": True,
        "namespace_kind": "official_core",
        "node": cur_node,
        "issue": None,
        "suggestion": None,
    }


def _check_value_constraints(
    ref: dict[str, Any],
    segs: list[str],
    canonical: str,
    node: dict[str, Any] | None,
    findings: list[dict[str, Any]],
) -> None:
    """检查 MVU-RANGE-OR-TYPE：字面值类型/范围、法则源质 ༺...༻ 命名、非法 add/null。"""
    op = str(ref.get("op") or "")
    line_no = ref.get("line")
    evidence = str(ref.get("evidence") or "")

    # 1. 官方 JSON Patch 操作符检查（uid=6: 仅 replace/delta/insert/remove/move，不支持 add）
    if ref.get("source") == "json_patch" and ":" not in op and op not in _OFFICIAL_JSONPATCH_OPS:
        findings.append(
            _make_finding(
                "MVU-RANGE-OR-TYPE",
                "warning",
                "mvu_path",
                f"JSON Patch 使用了非官方操作符 `{op}`",
                f"路径 `{canonical}` 使用了 `\"op\": \"{op}\"`，但官方 MVU 协议（uid=6）仅支持 `replace / delta / insert / remove / move`。",
                "新增对象键或数组元素请统一改用 `\"op\": \"insert\"`，避免部分酒馆版本或变量引擎无法识别 `add`。",
                evidence=evidence,
                line=line_no,
                source_ref="官方世界书#uid=6",
                suggestion="insert" if op == "add" else None,
                path=canonical,
            )
        )

    if not ref.get("has_value") or ref.get("value_dynamic"):
        return

    val = ref.get("value")

    # 2. 官方明令禁止写 null（uid=6: You MUST NOT use null）
    if val is None and op in ("replace", "insert", "add", "write"):
        findings.append(
            _make_finding(
                "MVU-RANGE-OR-TYPE",
                "warning",
                "mvu_path",
                f"向 `{canonical}` 写入了 `null` 空值",
                f"官方 MVU 规范（uid=6）明确要求空状态必须赋具体空值（如 `\"\"` / `0` / `[]` / `{{}}`），严禁写入 `null`。",
                "请将 `null` 替换为对应类型的具体空值。",
                evidence=evidence,
                line=line_no,
                source_ref="官方世界书#uid=6",
                path=canonical,
            )
        )
        return

    # 3. 法则源质命名规范（uid=7 / uid=63 / canDLC uid=562969）
    # 3a. 写入 背包.<物品名> 时检查法则源质是否带 ༺...༻
    if len(segs) == 3 and segs[1] == "背包" and segs[0] in ("主角", "关系列表"):
        pass
    backpack_idx = segs.index("背包") if "背包" in segs else -1
    if backpack_idx >= 0 and len(segs) == backpack_idx + 2:
        item_name = segs[backpack_idx + 1]
        is_essence_by_name = "源质" in item_name and "法则" in item_name or item_name.endswith("源质")
        is_essence_by_val = isinstance(val, dict) and (
            "法则源质" in (val.get("标签") if isinstance(val.get("标签"), list) else [])
            or (isinstance(val.get("效果"), dict) and "法则方向" in val.get("效果", {}))
        )
        if (is_essence_by_name or is_essence_by_val) and not (item_name.startswith("༺") and item_name.endswith("༻")):
            findings.append(
                _make_finding(
                    "MVU-RANGE-OR-TYPE",
                    "warning",
                    "mvu_path",
                    f"法则源质物品「{item_name}」缺少官方符号 `༺...༻`",
                    f"路径 `{canonical}` 写入法则源质物品，但名称未使用 `༺名称༻` 格式。",
                    f"依据 官方世界书#uid=7 与 canDLC#uid=562969：法则源质必须命名为 `༺{item_name}༻`，标签只写 `[\"法则源质\"]`。",
                    evidence=evidence,
                    line=line_no,
                    source_ref="官方世界书#uid=7 / canDLC#uid=562969",
                    suggestion=f"༺{item_name}༻",
                    path=canonical,
                )
            )
    # 3b. 反向：登神长阶 要素/权能/法则/神位 不得使用 ༺...༻
    if "登神长阶" in segs:
        asc_idx = segs.index("登神长阶")
        if asc_idx + 2 < len(segs) and segs[asc_idx + 1] in ("要素", "权能", "法则"):
            power_name = segs[asc_idx + 2]
            if "༺" in power_name or "༻" in power_name:
                clean_name = power_name.replace("༺", "").replace("༻", "")
                findings.append(
                    _make_finding(
                        "MVU-RANGE-OR-TYPE",
                        "warning",
                        "mvu_path",
                        f"登神能力「{power_name}」误用了法则源质专用符号 `༺...༻`",
                        f"路径 `{canonical}` 将 `༺...༻` 用在了{segs[asc_idx + 1]}名称上。",
                        f"依据 canDLC#uid=562969：`༺名称༻` 只用于背包中的法则源质物品，{segs[asc_idx + 1]}应使用普通名称「{clean_name}」。",
                        evidence=evidence,
                        line=line_no,
                        source_ref="canDLC#uid=562969",
                        suggestion=clean_name,
                        path=canonical,
                    )
                )

    # 3c. 插入完整对象到 背包/任务列表/装备/技能 时，附带检查对象内嵌键是否合规（如任务列表多出「品质/委托」）
    if isinstance(val, dict) and node is not None and node.get("kind") == "object":
        allowed_fields = node.get("fields") or {}
        if allowed_fields and node.get("wildcard") is None:
            for sub_k, sub_v in val.items():
                if sub_k not in allowed_fields:
                    cand, _ = _best_candidate(sub_k, allowed_fields.keys(), _SEGMENT_ALIASES.get(f"{segs[-2]}.*" if len(segs) >= 2 else ""))
                    hint = f"你可能想写的是：`{cand}`。" if cand else f"官方 `{segs[-2] if len(segs) >= 2 else canonical}` 标准字段为：{', '.join(allowed_fields.keys())}。"
                    findings.append(
                        _make_finding(
                            "MVU-TYPO-PATH",
                            "warning",
                            "mvu_path",
                            f"对象 `{canonical}` 包含非标准子键 `{sub_k}`",
                            f"向 `{canonical}` 写入的对象中含未定义字段 `{sub_k}`。",
                            hint,
                            evidence=evidence,
                            line=line_no,
                            source_ref=node.get("source_ref", "官方世界书#uid=7"),
                            suggestion=f"{canonical}.{cand}" if cand else None,
                            path=f"{canonical}.{sub_k}",
                        )
                    )
                elif isinstance(sub_v, (int, float, bool, str)):
                    sub_node = allowed_fields[sub_k]
                    _check_scalar_value(
                        sub_node,
                        sub_v,
                        op="replace",
                        canonical=f"{canonical}.{sub_k}",
                        line_no=line_no,
                        evidence=evidence,
                        findings=findings,
                    )

    if node is None or node.get("kind") != "scalar":
        return

    _check_scalar_value(
        node,
        val,
        op=op,
        canonical=canonical,
        line_no=line_no,
        evidence=evidence,
        findings=findings,
    )


def _check_scalar_value(
    node: dict[str, Any],
    val: Any,
    *,
    op: str,
    canonical: str,
    line_no: int | None,
    evidence: str,
    findings: list[dict[str, Any]],
) -> None:
    expected_type = node.get("type")
    src = node.get("source_ref", "官方世界书#uid=7")

    # list_str 的 insert 向 `/-` 插入的是单个元素 str，而非数组
    if expected_type == "list_str":
        if op == "replace" and not isinstance(val, list):
            findings.append(
                _make_finding(
                    "MVU-RANGE-OR-TYPE",
                    "warning",
                    "mvu_path",
                    f"`{canonical}` 期望字符串数组，但写入了 {type(val).__name__}",
                    f"路径 `{canonical}` 为字符串列表类型，却以 `replace` 写入了 `{val!r}`。",
                    "整表替换请传入字符串数组（`string[]`），追加单个元素请使用 `insert` 到 `/.../-`。",
                    evidence=evidence,
                    line=line_no,
                    source_ref=src,
                    path=canonical,
                )
            )
        return

    if expected_type == "bool":
        if not isinstance(val, bool):
            findings.append(
                _make_finding(
                    "MVU-RANGE-OR-TYPE",
                    "warning",
                    "mvu_path",
                    f"布尔字段 `{canonical}` 写入了非布尔值 `{val!r}`",
                    f"依据 {src}，`{canonical}` 类型应为 boolean（`true` / `false`），而非 `{type(val).__name__}`。",
                    "请将字面值改为不带引号的 JSON 布尔值 `true` 或 `false`。",
                    evidence=evidence,
                    line=line_no,
                    source_ref=src,
                    path=canonical,
                )
            )
        return

    if expected_type in ("int", "number"):
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            findings.append(
                _make_finding(
                    "MVU-RANGE-OR-TYPE",
                    "warning",
                    "mvu_path",
                    f"数值字段 `{canonical}` 写入了非数字值 `{val!r}`",
                    f"依据 {src}，`{canonical}` 应为{'整数' if expected_type == 'int' else '数字'}，当前写入为 `{val!r}`。",
                    "请去掉多余引号并填写合法数值。",
                    evidence=evidence,
                    line=line_no,
                    source_ref=src,
                    path=canonical,
                )
            )
            return
        if expected_type == "int" and isinstance(val, float) and not val.is_integer():
            findings.append(
                _make_finding(
                    "MVU-RANGE-OR-TYPE",
                    "warning",
                    "mvu_path",
                    f"整数字段 `{canonical}` 写入了小数 `{val}`",
                    f"依据 {src}，`{canonical}` 须为整数（例如金钱须四舍五入取整，等级/数量须为整数）。",
                    "请将数值四舍五入为整数。",
                    evidence=evidence,
                    line=line_no,
                    source_ref=src,
                    path=canonical,
                )
            )
            return
        if op != "delta":
            if node.get("non_negative") and val < 0:
                findings.append(
                    _make_finding(
                        "MVU-RANGE-OR-TYPE",
                        "warning",
                        "mvu_path",
                        f"非负字段 `{canonical}` 写入了负数 `{val}`",
                        f"依据 {src}，`{canonical}` 不可为负数。",
                        "请确保该字段不小于 0。",
                        evidence=evidence,
                        line=line_no,
                        source_ref=src,
                        path=canonical,
                    )
                )
            min_v, max_v = node.get("min"), node.get("max")
            if (min_v is not None and val < min_v) or (max_v is not None and val > max_v):
                findings.append(
                    _make_finding(
                        "MVU-RANGE-OR-TYPE",
                        "warning",
                        "mvu_path",
                        f"字段 `{canonical}` 的值 `{val}` 超出官方范围 `{min_v}~{max_v}`",
                        f"依据 {src}，`{canonical}` 合法区间为 `{min_v}~{max_v}`，当前写入值为 `{val}`。",
                        f"请将数值收敛至 `{min_v}~{max_v}` 区间内。",
                        evidence=evidence,
                        line=line_no,
                        source_ref=src,
                        path=canonical,
                    )
                )
        else:
            # delta 操作：对好感度等上下限字段，若单次 delta 绝对值超过全量程（如 >100 或 <-100）同样越界
            min_v, max_v = node.get("min"), node.get("max")
            if min_v is not None and max_v is not None and (val < min_v or val > max_v):
                findings.append(
                    _make_finding(
                        "MVU-RANGE-OR-TYPE",
                        "warning",
                        "mvu_path",
                        f"字段 `{canonical}` 单次 delta `{val}` 超出全量程 `{min_v}~{max_v}`",
                        f"依据 {src}，`{canonical}` 全量程为 `{min_v}~{max_v}`，单次 delta `{val}` 明显越界。",
                        f"请核对增量幅度（常规好感度变化区间为 -5~5，重大事件亦应控制在合理区间）。",
                        evidence=evidence,
                        line=line_no,
                        source_ref=src,
                        path=canonical,
                    )
                )
        return

    if expected_type == "str":
        if not isinstance(val, str):
            findings.append(
                _make_finding(
                    "MVU-RANGE-OR-TYPE",
                    "warning",
                    "mvu_path",
                    f"文本字段 `{canonical}` 写入了非字符串值 `{val!r}`",
                    f"依据 {src}，`{canonical}` 类型应为字符串。",
                    "请改为字符串字面量。",
                    evidence=evidence,
                    line=line_no,
                    source_ref=src,
                    path=canonical,
                )
            )
            return
        enum_vals = node.get("enum")
        if enum_vals and val not in enum_vals:
            findings.append(
                _make_finding(
                    "MVU-RANGE-OR-TYPE",
                    "warning",
                    "mvu_path",
                    f"枚举字段 `{canonical}` 的值「{val}」不在允许列表内",
                    f"依据 {src}，`{canonical}` 仅允许取值：{' / '.join(enum_vals)}。",
                    f"请改为允许枚举值之一：{' / '.join(enum_vals)}。",
                    evidence=evidence,
                    line=line_no,
                    source_ref=src,
                    path=canonical,
                )
            )
