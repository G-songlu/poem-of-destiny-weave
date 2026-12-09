# 通用事件链、状态机干跑与纯世界书扩展工坊

本分册用于：通用事件链设计与静态体检、事件链与主控慢燃风闻状态机干跑推演、一级「扩展工坊」纯世界书扩展共创、官方 `[!旧条][>挂接]` 覆写冲突矩阵审查、`uid=7` MVU 命名空间防撞车校验及后世编年接力。

## 一、通用事件链起草与静态体检（`md_event_graph` + `md_ejs_draft`）

- **一事件一会话，优先通用**：优先写成可跨存档通用的事件链，也兼容先贴合玩家当前存档起草、随后再抽离通用条件；节点设计务必考虑其他存档也可能遇到的情境，并为长线阶段保留 `exit_ramp` 自由退路。
- **静态读取与体检**：
  - `md_event_graph(action="extract", uid)`：按 UID 提取现装事件结构（多本世界书存在相同 `uid` 时，附带 `sourceRef` 精准消歧）；
  - `md_event_graph(action="read", dossierId, branchId?)`：查看本档案方向已采用的事件图；
  - `md_event_graph(action="draft", draft={title, lazy_gate, nodes, edges...}, dossierId?)`：预览事件拓扑与触发条件、分支、退出体检（支持 `not` 复合嵌套门控，常规事件亦允许使用 `stat_expr` 属性门槛）。
- **官方事件变量与信号写作红线（核对官书 `uid=6 / 7 / 481 / 540`）**：
  - **`stat_data.事件.*` 落位与可见性铁律**：事件状态统一写入 `stat_data.事件.*`（非事件本体不得越界覆写官书 `uid=7` 保留字段）。**关键前提：AI 默认看不到 `stat_data.事件.*` 下的任何变量**（包括信号数组与自定义对象），必须显式向 AI 注入当前值与更新规则条目才能让 AI 读写。
  - **信号事件六块积木与只增不删红线（`uid=540`）**：标准信号事件由① 入口空数组安全初始化（`setMessageVar('stat_data.事件.信号', [])`）② 触发/条件门控 ③ 剧情正文 ④ 给 AI 的具体写入指令 ⑤ 信号变量展示与规则（官方 `uid=540` 已在 `depth=1, order=99997` 适配）⑥ `<JSONPatch>` 落盘组成；追加信号一律用 `{"op": "insert", "path": "/事件/信号/-", "value": "信号名"}`（**只增不删，严禁对 `/事件` 或 `/事件/信号` 使用 `replace / remove / move`**）。
  - **自定义对象型变量规范（参考官方《莉莉》`uid=481`）**：若事件维护独立对象 `stat_data.事件.<事件名>`，EJS 须走**三层 `noCache: true` 初始化**——先查本层 `getMessageVar('stat_data.事件.<名>', { scope: 'message', index: message_id, noCache: true })` → 缺省则继承上一层（`index: message_id - 1, noCache: true, clone: true`）→ 仍无则用初始对象并写回本层（`noCache: true`）；凡需 AI 感知/更新该对象，必须配套 **`depth=1, order > 99996`** 的展示与更新规则条目（只用官方 `getMessageVar / setMessageVar`，严禁编造不存在的自定义写变量函数）。
  - **官方 `uid=6` JSON Patch 禁用 `"op": "add"`**：`<JSONPatch>` 仅允许 `replace / delta / insert / remove / move` 五种操作，新建键或数组追加一律使用 `insert`。
  - **角色 EJS 注入避坑与导出位次**：角色首次注入技能/装备/背包须优先用 `getMessageVar / setMessageVar`（附 `scope: 'message', index: message_id, noCache: true`，兼容旧宿主回退 `getvar/setvar`），幂等标记写入 `stat_data.事件._角色初始化.<roleVar>` + `mergeMissing` 仅补缺不覆盖，禁止写顶层未知根键或用 `skillCount === 0` / 空 `{}` 覆写；独立导出角色世界书默认 `position=1, depth=4, order=601, role=0`，事件默认 `position=4, depth=1, order=114514, role=0`（纯 EJS 延迟门控且无关键词时自动蓝灯常驻）。
- **EJS 安全、独立导出与留档**：需要生成或检查事件脚本时调用 `md_ejs_draft(action="event"|"lint", ...)`，**只做静态解析与检查，严禁执行第三方 EJS**。实质修订用 `md_dossier_record(action="revise", data={eventGraph, content, userQuote})` 直接落版本链并自动触发后台轻量排雷（回执附 `preflight`），多分支备选用 `fork`，回滚用 `rollback`（切换当前生效指针不生假版本号）。独立导出事件世界书 JSON（`md_audit_and_export(format="json", ...)`）按 `str(uid)` 作为 `entries` 键索引并保留 `worldbook_fields`（`comment/order/position/constant/key`），确保导入酒馆后不隐身。指路右栏 **`事件档案`**（详卡互斥页签为 `flow` 分支演出 / `story` 故事与人物卡 / `raw` 原始条目 / 自建附 `evolution` 版本与演化）。
- **目录与详卡**。修订酒馆已有事件先用 `md_dossier_list(action="events", query?, limit?)` 按目录快速定位（默认剥离长正文省 Token，按需传 `detail="full"` 取全文），再以原条目的引用调用 `md_dossier_open(action="open_from_source", fromSourceRef)` 继承完整原文及可静态提取的事件图，在原结构上增改分支。全新事件才从空档起草。可从目录查看，或用 `md_open_page(pageView="events")` 打开事件档案（单事件可带 `dossierId` 或 `sourceRef` 直达）。现装事件与本地事件都可在弹窗原地切换「事件脉络 / 原始条目」。
- **单项目准则豁免**。编辑中事件传 `dos_*`，已保存的扩展草案传 `exp_*`，通过 `md_preferences(action="save_override", dossierId, ruleId, reason, confirmed=true, userQuote)` 保存（撤销传 `reason=""`）。用相同 ID 从 `md_dossier_context` 或 `md_stage_rules` 复核。

## 二、事件链诚实双轨干跑与只读条件核查（`md_consistency_playtest`）

当玩家问“这条事件链现在卡在哪个条件？”、“自建事件链有没有死分支或悬空信号？”、“挂载当前存档看这条现装事件哪些分幕满足条件？”时，调用 **`md_consistency_playtest`**（酒馆原件全程只读）：

1. **查目录与可挂载存档**：
   - 调用 `md_consistency_playtest(action="playtest/catalog")`，获取全部可核查/试跑目标 `chains`（结构化事件档案 `event:...`、主控派生事件、主线骨架 `arc:...`、挂有结构化图的风闻，以及现装手写 EJS 事件与跨条目链）和可挂载状态 `mounts`（酒馆存档与本地主控）。普通纯文本慢燃风闻在「主控档案」原生拨杆管理，不伪装成 5 态事件干跑。
2. **诚实双轨评估（`playtest/analyze`）**：
   - 调用 `md_consistency_playtest(action="playtest/analyze", chainId=目标chainId, mountId?=存档或主控mountId, overrides?={路径:值}, graph?=临时事件图)`：
   - **`overrides` 快捷别名**：支持 6 个简写键 `level`（`stat_data.主角.等级`）、`lifeTier`（`stat_data.主角.生命层级`）、`location`（`stat_data.世界.地点`）、`time`（`stat_data.世界.时间`）、`signals`（`stat_data.事件.信号`）、`relations`（`stat_data.关系列表`），亦支持直接传 `主角.xxx`、JSON Pointer 风格 `/事件/信号` 或 `keywords: []`（测试未命中关键词）；
   - **轨 1 · 交互式状态机干跑（`mode="interactive"`，结构化 `event_graph` 本地事件与主控主线骨架）**：
     - 解读 `entryReady`、`entryMissing`、`branches`（各分支 `available` 与 `missing`）与图论体检 `findings`（`dead_loop` / 不可达节点 / `missing_exit` 缺退路 / `dangling_signal` 悬空信号）；
     - 世界书外层触发关键词（`kind="keyword"`）在干跑中默认视为玩家已对话触发入场；若需测试未命中场景，在 `overrides` 显式传 `keywords: []`；
     - 可调用 `md_consistency_playtest(action="playtest/step", chainId, mountId?, overrides?, history=[已走分支id...], command="advance"|"back"|"reset", branchId=目标分支id)` 逐步推进、回退或重置。
   - **轨 2 · 只读存档条件核查（`mode="inspector"`，`documentary=true`，酒馆现装第三方手写 EJS 事件）**：
     - 已支持多本独立第三方世界书（`bound_worldbook:file:...`）事件条目，静态解析 `const`/`let`/`var` 局部变量、常量展开与 `getvar` / `getVar` / `readVar` / `getMessageVar` 取值，逐幕输出 `sections` 核对结论（`matched` 当前存档已满足 / `unmatched` 缺失具体条件 / `dynamic` 含动态手写脚本需对照原文）与 `inspectorSummary`；不假装执行任意手写脚本步进。
- 回答时直接报出卡点变量、当前值与达成条件，并指路右栏 **`事件档案`** 单事件详卡直达入口（或右上角 **`工坊工具 → 事件条件核查与分支试跑`**）查看。

## 三、一级「扩展工坊」：纯世界书扩展红线与共创

- **聚焦纯世界书扩展（核心防蔓延红线）**：
  - **`扩展工坊`** 承载地域、势力、种族、奇观、道途与时代编年的**纯世界书扩展包**。空态可从零新增第一条扩展条目，也可按需选「参考骨架（仅预建分组与空白槽位，不限制内容）」起步；有条目后可在「管理条目」增补、排序或批量调整条目，在「管理分组」自建或调整分组，删组后的条目回到「未分组」。配套正则或脚本可按需留作附件。
  - **边界**。社区「核心」、战棋画布、交互地图等重前端项目及独立战斗系统重构，属于扩展工坊之外的项目。共创聚焦世界书条目与现行协议。
- **官方覆写冲突矩阵（`expansion/matrix`）**：
  - 调用 `md_consistency_playtest(action="expansion/matrix", sourceId?)`（省略 `sourceId` 时默认审查首个扩展来源并同时返回全量 `sources` 清单供指定复查；需先有扩展草案或现装扩展书，草案会自动解引用汇总最新定稿），静态检查扩展包内所有 `[!旧条]`（停用）、`[>挂接]`（挂接替换）指令：
    - 未安装的同系列旧版停用声明为正常，普通可替换旧条标常规提示，找不到挂接替换目标或 `[!target]` 擅自停用官方核心规则条目（如 `uid=7/42/45/60/62`）为越界；
    - 与其它已装扩展指向同一原条为越界（「多个扩展同时指向此条」）；
    - 擅自停用或接管核心规则为越界（扩展参考书绝不可擅自覆盖《更复杂与全面的战斗协议》默认战斗规则）。
- **自定义 `uid=7` MVU 变量命名空间校验（`expansion/mvu-design`）**：
  - 写扩展需要新增 MVU 状态变量时，先调 `md_consistency_playtest(action="expansion/mvu-design", namespace="扩展.你的扩展名", fields=[{path:"子路径", type:"number"|"string"|"boolean"}])`；
  - 工具会自动对照官方世界书 `uid=7` 及全部现装书已占用前缀，拦截官方保留字段、跨命名空间越界写入与现装扩展变量撞车，并输出规范的 MVU 更新规则模板；
  - 完成后指路右栏 **`扩展工坊`**（草案「本机冲突扫描」底部直达，或右上角 **`工坊工具 → 覆写冲突与变量核查`**）核对矩阵与变量模板。

## 四、与玩家在聊天中编排本地扩展草案（`md_workshop_pack`）

1. **查现装扩展并按需衍生（`installed_list → installed_get → draft_fork_installed` 闭环）**：
   - 先用 `md_workshop_pack(action="installed_list", includeOfficialEmbedded?)` 浏览本机现装扩展包，拿回 `packId`；
   - 再用 `md_workshop_pack(action="installed_get", packId)` 查阅条目目录、Token 与健康体检（默认返回紧凑摘要，需全量正文再传 `detail="full"`）；
   - 需要以酒馆现装扩展为底新建兼容本地草稿时，调用 `md_workshop_pack(action="draft_fork_installed", packId, name?)`（自动剥离 `[WS]` 标记保护原包，不改酒馆原件）。
2. **选稿或按 8 种模板起草**：
   - 用 `md_workshop_pack(action="draft_list")` 找现有草案，按 `id` 调 `md_workshop_pack(action="draft_get", id)` 读取条目、分组和修订号。
   - 新包可用 `md_workshop_pack(action="draft_scaffold", name, type, region_name?, summary?, disable_targets?, replace_targets?)` 起步，`type` 支持全部 **8 种模板**：`region_worldview`（地域世界观）、`gameplay_system`（玩法子系统）、`era_legacy`（后世编年）、`combat`（战斗扩展）、`faction`（势力扩展）、`wonder`（奇观秘境）、`race_pack`（种族扩展包）、`blank`（空白骨架）。地域模板自动为政治/地理/节日主词加地域主体前缀；`disable_targets` / `replace_targets` 均兼容数组或分隔字符串。删除草案调 `md_workshop_pack(action="draft_delete", id, expectedRevision?)`。
3. **查原条与脚本**：
   - 用 `md_workshop_pack(action="draft_scan", name, entries)`（传 `id` 也可自动读盘并解引用最新定稿）核对官方书、扩展战斗协议与全部独立挂载扩展书，评估 `[!旧条][>挂接]` 建议与提醒后，调 `md_workshop_pack(action="draft_apply", name, entries, disable_targets?, replace_targets?)` 写入推荐控制条。
   - 用 `md_workshop_pack(action="draft_verify_ejs", name, entries)` 静态核对每条 EJS。变量设计沿用第三节的 MVU 校验。
4. **保存分组、单条维护、引用双模式与演化指针回滚**：
   - 整包保存用 `md_workshop_pack(action="draft_save", name, entries, groups, entryGroups, id?, expectedRevision?)`：`groups` 为分组名称数组，`entryGroups` 为 `{ "<uid字符串>": "<分组名>" }` 映射（未归组条目省略对应键；删组后条目回到「未分组」）。续写旧稿传原 `id` 与刚读取的 `expectedRevision`。调整顺序时系统自动保护「启用替换」置顶、`[mvu_update]` 固定 `order=99998`（`depth=1, > 99996`，含当前变量展示块解开 `uid=9` 隐身）与入口触发器固定 `order=114514`。所有写操作自动执行确定性排雷（EJS 语法、酒馆宏、`uid=7` MVU 路径、覆写目标缺失/自冲突、空触发词、常驻总 Token 预算），回执透出 `healthSummary`、`lastChangeSummary` 与直达 `viewURL`。
   - **单条维护与局部 `edits` 替换**：只补/改一条用 `md_workshop_pack(action="draft_entry_upsert", id, uid?, entry={uid, ...}, expectedRevision, group?)`（`entry.uid` 须为非负整数，亦兼容顶层传 `uid` 防误建重复条；改旧条沿用原整数 `uid`，新增按序号顺延或省略 `uid` 由系统自动分配）。仅改旧条正文中的若干行时，优先传 `entry={uid, edits: [{oldText, newText, replaceAll?}]}` 局部替换（与全量 `entry.content` 二选一，免重吐整条正文）；删一条用 `draft_entry_delete(id, uid, expectedRevision)`。`draft_get` 及写操作默认返回索引与变更摘要（需完整正文传 `detail="full"`）。
   - **收编本地角色/事件双模式**：用 `draft_link_dossier(id, dossierId, branchId?, mode="reference"|"copy", group?, expectedRevision)`。`reference`（引用挂载）追踪源档案修订号与哈希，源稿更新时调 `draft_sync_linked(id, uids?, expectedRevision)` 同步最新定稿，扫查与编译导出时也会实时解引用汇总；在网页端对引用条目原地微调保存会自动提示并转为 `copy`（独立拷贝）以免被源稿覆盖。
   - **包级演化树、只读快照与指针回滚**：`draft_versions(id)` 查包级演化历史，`draft_diff(id, fromRevision, toRevision)` 做任意两版红绿对比，`draft_rollback(id, targetRevision, expectedRevision)` **直接切换 `active_revision` 当前生效指针并同步工作副本（不生假修订号）**，原后续修订保留在演化枝梢随时可切回；从非末梢修订续改保存自动以该修订为父节点形成分叉。在网页扩展详卡「版本与演化」点击任意修订节点即可右侧只读预览该版完整分组与条目原文。
5. **编译交付（含指令与覆写开关）**：核对后用 `md_workshop_pack(action="draft_compile", id?, name?, entries?, disable_targets?, replace_targets?, preserve_directory?, allow_candlc_override?)`（传 `id` 时自动实时汇总最新引用挂载定稿；只要存在非空 `disable_targets` / `replace_targets` 指令，即使传 `preserve_directory=true` 也会生成合规零 Token `[!旧条][>挂接]启用替换` 控制条防止指令丢失；`allow_candlc_override=true` 仅在玩家明确确认时放行覆写扩展战斗协议核心规则的条目），按回执的 `filename` 和 `worldbook` 交付独立 JSON。若需工坊上传文件与发布资料，另走[工坊分册](workshop-and-lorebook-sim.md)的投稿流程。

## 五、后世编年包与多世代接力（`md_era_legacy`）

1. **定前代来源和时间**。用 `md_era_legacy(action="catalog")` 取已有编年、可接力主控/存档和原书常驻事件。提取器同时解析存档的 `已完成事件`、`任务列表` 与 `stat_data.事件.信号` 识别已完结事件。调用 `md_era_legacy(action="extract", protagonist_id?, save_id?, years_elapsed, fate_mode?, enabled_sources?, imported_files?, chronicle_id?, era_name?, title?)` 取得初稿（传已有 `chronicle_id` 才是接续下一代；默认只在内存起草，原存档全程只读）。
   - 自由叙事可在 `enabled_sources` 勾选 `summary_worldbook`（总结世界书）与 `database_worldbook`（数据库世界书）。总结优先取本局绑定的世界书，数据库合读匹配的世界书与聊天 `.jsonl` 内嵌记录中的纪要、伏笔和约定；也可在预览时导入本地总结世界书、数据库世界书或聊天存档。主角归宿选填，只有玩家选定具体归宿时才写入委托与编年。`stat_data` 用于核验任务、资产、已完结事件和信号，提取出的未决线索写入 `open_threads`。纯官方存档可单独使用总结世界书。提取默认返回摘要；需要编辑整份初稿再保存时传 `detail="full"`，编辑返回的 `project` 后调用 `save`；已定稿并希望直接保存时传 `persist=true`。
2. **按三种归宿组织前代**。`posthumous` 写已故后日谈，留下史传、旧址与遗泽。`legend` 写在世传奇 NPC，面板需符合当前协议，寿元参考官方 `uid=62` 和种族原件。`servant` 分开英灵传说轻引子与完整灵基，按官方 `uid=124` 检查第四至第六层级本体、宝具、真名解放及与生平相连的概念弱点。普通酒馆传说或圣遗物词只带出轻引子，专属真名或召唤仪轨才带出灵基。
3. **按四层蓝绿灯排版**。

   | 层 | 写入与触发 |
   |---|---|
   | L0 控制 | 按已核实的原件真实标签生成「启用替换」指令条，零正文 Token；关闭自动控制条且存在选中停用/替换目标时，`audit-sim` 会给出 `control_entry_disabled` 提醒，`compile` 返回 `omitted_directives` 并在核对单顶部醒目警示。 |
   | L1 时代总纲 | 默认唯一常驻蓝灯，记录当代世界时间与必要变迁。建议控制在 600 Token 以内。 |
   | L2 地域与风闻 | 地域/势力变迁、遗物风闻、旧部归并，默认用绿灯和精确关键词。 |
   | L3 前代主角 | 三种归宿分别入条，默认关键词触发。英灵轻引子和灵基各用独立词，检查双向防递归。 |

4. **选三档原条处置与真实标签硬规**。默认为 `coexist`（增量共存）。需承接同一原条时用 `surgical_replace`（局部替换），以 `[>挂接]` 指向原件唯一真实标签并绑定承接的 L2 条目；已落幕的常驻事件才选 `disable_event`（停用旧条）。**严禁凭空合成假 `[!...]` / `[>...]` 标签**：候选目录仅取原书真实存在的唯一标签，无唯一真实标签时 `directive_tag` 为空，须按挂载核对单在酒馆手动停用；校验遇到合成假标签会直接判越界阻断。工具会保护变量初始化、`uid=7/8`、事件信号适配、核心设定与扩展战斗协议。
5. **保存、局部补丁与删条**。新工程用 `md_era_legacy(action="save", project, expected_revision=0)`；续改先 `md_era_legacy(action="get", chronicle_id)`（`get` / `save` / `audit-sim` / `compile` 默认返回去重摘要，确需全量原始字段传 `detail="full"`）。整稿更新传 `chronicle_id, project, expected_revision`；局部更新传 `chronicle_id, expected_revision` 配 `patch_entry` / `patch_meta` / `patch_target` / `patch_event_disable` / `patch_probes` / `delete_entry_id`（移除单条非时代总纲条目，`L1_era_anchor` 不可删；局部补丁与整稿 `project` 必须分开提交）。改单条正文若干段落时，优先用 `md_era_legacy(action="save", chronicle_id, expected_revision, patch_entry={id: 条目id, edits: [{oldText, newText, replaceAll?}]})` 做局部替换（与全量 `content` 二选一）。
6. **体检与编译**。用 `md_era_legacy(action="audit-sim", chronicle_id, dialogue?)` 核对冲突、真实标签保护、常驻 Token 与仿真命中（也可用 `project` 审查未落盘初稿）。通过后用 `md_era_legacy(action="compile", chronicle_id)` 交付 `filename`、`worldbook`、`mount_checklist_markdown` 与 `omitted_directives`。移除工程用 `md_era_legacy(action="delete", chronicle_id, expected_revision)`。给玩家的网页路径是 **主控档案 → 后世编年**（`md_open_page(pageView="era_legacy", chronicleId)`，兼容 `/?view=era-legacy` 深链自动落焦）。
