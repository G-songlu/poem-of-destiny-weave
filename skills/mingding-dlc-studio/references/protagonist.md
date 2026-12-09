# `<user>` 主控档案全流程（热强化、新开局、同行伙伴与成长闭环）

本分册用于：构思或迭代 `<user>` 主控人设、优化正在玩的酒馆存档主角、接管存档主控、魔改官方开局、导入同行伙伴、维护风闻/决策/成长规划及功成归档。全部操作走 **`md_protagonist`** MCP，在自由聊天中自然共创并自动静默递增版本，**严禁要求玩家去网页填大表**。

## 一、列表、建档、酒馆存档接管与演化指针回滚

- **浏览与发现（默认摘要、按需展开）**：`md_protagonist(action="list")` 查看本地主控档案及自动只读发现的本机酒馆存档主控；用 `tavern_saves` / `open_tavern_save(saveId)` 查看存档主角真实面板、开场白、装备与技能。`open`、`open_tavern_save`、`growth_view`、`tavern_saves` 与 `official_openings` 默认返回紧凑摘要（避免单次塞入数百 KB），确需查看未截断全文时按需传 `detail="full"`。
- **按需取全量**。`list` 只用于挑选档案。读具体人设、装备和技能时用 `open(protagonistId)`（或加 `detail="full"`），无存档也可直接起草主控和开局。
- **接着现玩存档修订**。优化或整理已有主角，先用 `tavern_saves` 定位玩家指的那份存档，再用 `adopt_tavern_save(saveId)` 将现玩酒馆存档主角另存为本地可编辑主控档案（**绝不写入酒馆原档**）。
- **日常读写、局部 `edits` 替换、版本快照与指针回滚**：全新主控才用 `create`。已接管的主控用 `open` / `update` / `delete` 维护 `data: {persona, opening, custom_start, causal_web, ...}`（`update` 对对象做深合并，传 `data: {persona: {continue_anchors: [string], forbidden_ooc: [string]}}` 不会覆盖 `persona` 其余字段；修改长文段如 `opening.greeting_text`、`persona.background` 等优先在对应字段传 `{edits: [{oldText, newText, replaceAll?}]}` 或局部补丁，避免整段重吐）；写操作默认返回精简确认回执（不含整份档案冗余回吐），写入务必携带 `expectedRevision` 与稳定 `operationId`。立绘用 `set_portrait(mode="tavern_persona"|"custom"|"none", ...)`。
  - **版本快照只读查看**：查任意历史版本的完整只读人设、构筑与开场白快照调用 `version_snapshot`（传 `protagonistId, versionId`），网页版本历史弹窗点击历史版本同样直接只读展示；
  - **生效指针回滚**：`rollback(protagonistId, versionId, expectedRevision, operationId)` 直接切换当前生效版本指针 `active_version_id` 至目标版，**不凭空生成假新版本号**，原后续版本枝梢完整保留随时可切回；从非末梢旧版继续 `update` 时自动以该版为父节点形成分叉；
  - **清理废版**：确认删除无用历史版本用 `delete_version(protagonistId, versionId, expectedRevision, operationId)`。
- **单项目准则豁免与主控偏好注入**。创作准则、个人偏好池与主控 `pro_xxx` 单项目豁免已自动注入 `md_protagonist` 全动作上下文。玩家要为当前主控豁免某条写作准则时，调用 `md_preferences(action="save_override", dossierId=pro_xxx, ruleId, reason, confirmed=true, userQuote)`（撤销豁免传 `reason=""`），再用 `md_stage_rules(dossierId=pro_xxx)` 确认本项目生效的准则。网页入口在编辑中主控详页顶部。

## 二、核心分流：「优化正在玩的存档（热强化）」vs「开启新存档」

动笔与导出前务必先明确玩家是要**接着当前存档玩**还是**准备开新档**：

1. **优化正在玩的存档（不重开档 · 热挂载）**：
   - 先用 `tavern_saves` 核对目标存档，以 `adopt_tavern_save(saveId)` 接管并续用其本地主控档案；
   - 优先导出 **`md_protagonist(action="export", protagonistId, format="active_save_worldbook", saveId?)`**（当前局热挂载专属世界书；多存档主控可传 `saveId` 精确定向）或 **`format="active_save_pack"`**（热强化汇总包：含热世界书预览、带言行习惯与防 OOC 的最新 `User Persona` 纯文本及两步挂载指引，多档同样支持 `saveId`）；
   - 告知玩家两步生效方式：① 将最新 `User Persona` 粘贴到当前酒馆人设框；② 将导出的热世界书挂载到当前聊天，下一楼即生效，无需重开存档。
2. **开启全新存档（从零开局）**：
   - 使用 `format="preset"`（官方 `.preset.json`）、`format="worldbook"`（新开局完整专属世界书）与 `format="persona"`（精简人设）。

## 三、人设边界、言行习惯与防 OOC

- **输入权限红线（官方世界书《世界规则》的虚海规则，`uid=60`）**：明确 `persona.continue_anchors` 仅用于玩家只发「继续」或简短指令时的风格补全，**绝不越权改写玩家明确声明的意图、台词与抉择**；严守纯正西幻语境，避免古风/仙侠词。
- **采集顺序**：**以玩家描述的理想主角为主**，先问清「继续」时主角怎么说话行事、有哪些绝对底线（防 OOC）；再按需翻聊天存档补充实例与校准措辞；将两组约定逐条写入 `persona.continue_anchors` 与 `persona.forbidden_ooc` 数组。

## 四、官方 70 开局图鉴与通用开局模组档案馆

- **查阅官方开局**：`md_protagonist(action="official_openings", support="all"|"supported"|"bare_hook", query?, category?)` 离线查阅官方自定义开局 v1.2.2 全量 70 条开局，清楚区分「有本机事件链支撑」与「裸钩子 · 缺后续」。
- **魔改与主线骨架**：可基于任意官方开局魔改或完全原创，配套 2～4 阶段带 `exit_ramp`（自由退路）的 `arc_beats` 前中期主线骨架（每节含 `stage`、`title`、`goal`、`hooks`、`exit_ramp`）。
- **独立新建或更新通用模组（标准键名）**。调用 `save_to_opening_archive`（省略 `protagonistId`），在 `data` 中使用以下标准键名：`title`、`category`、`description`、`greeting_text`、`companion_hooks`、`arc_beats`、`recommended_location`、`recommended_identity`、`recommended_race`、`tags`、`notes`、`origin_mode`（`original` / `official_based` / `archive_based`，基于官方开局改写须填 `official_based`）、`base_official_name`。续编先用 `get_opening_archive(openingId)` 读单条，再以原 `openingId` 局部保存。交付回执直达「主控档案 → 开局模组档案馆」。
- **归档复用与派生事件**：成熟开局用 `save_to_opening_archive(protagonistId, title, category?, tags?, anonymizeUser=true, notes?)` 收入通用开局档案馆（默认匿名化主角名为 `<user>`，换新主角直接套用）；跨主控复用用 `list_opening_archive` → `apply_opening_archive(protagonistId, openingId)`（同步套用 `companion_hooks`）；删除自建开局模组用 `delete_opening_archive(openingId)`（绝不触碰官方 70 开局）；需扩成正式事件链时用 `spawn_event_dossier` 一键派生标准事件草稿至 **`事件档案`**。

## 五、同行伙伴导入与来路因果（`canDLC uid=26 心之壁`）

- **一键导入同行角色**：`md_protagonist(action="import_partner", protagonistId, sourceRef, openingRelation, visibility, isContract?, affinity?, cost?)` 静态解析本机世界书角色或自建 OC 为官方 `custom_start.partners`（严禁执行第三方 EJS），如实回报 `missing_fields` 并补全原世界书触发词；移除用 `remove_partner(protagonistId, partnerName)`。
- **织补 `causal_web` 与三档可见度**：为稀有及以上装备、高阶金手指资产（如 `荒废神国`）、技能、登神或同行伙伴补齐来路因果、代价限制与 NPC 反应锚点，严格对齐 `canDLC uid=26 心之壁` 划定：
  - `public`（公开可见）
  - `discerning`（识货可辨）
  - `hidden`（隐秘不露 · 心之壁）
- **不对 `<user>` 强套 NPC 越界项**：不对主控强扣 NPC 年龄、层级极值或 `CORE-COVER` 越界项。

## 六、慢燃风闻（5 态）、决策台账（6 态）、局内成长与英灵归档

- **5 态慢燃风闻池**：玩家口述的潜藏伏笔与长期暗线用 `rumor_upsert` / `rumor_delete` 维护（`rumor_upsert` 扁平更新已有项时支持顶层传 `rumorId` 防误建重项）。全部 5 态为：`idea`（构思中）/ `rumor`（风闻潜伏）/ `ready`（待触发）/ `active`（进行中）/ `done`（已落幕）。只改状态时调用 `md_protagonist(action="rumor_set_state", protagonistId, rumorId, expectedRevision, operationId, data={rumor_id, state})`（`rumorId` 与 `state` 亦支持顶层或 `data` 传入，保存后同步刷新导出预览）。带有事件图的风闻可联动 `md_consistency_playtest` 干跑检查。
- **6 态决策台账（无数据库也能同步）**：直接调用 `md_search_history` → `md_inspect_history` 核对聊天存档原文，提炼已拍板决策写入 `decision_upsert`（扁平更新已有项时支持顶层传 `decisionId`）；全部 6 态为：`pending`（待定）/ `confirmed`（已拍板）/ `implemented`（已实现）/ `discarded`（已废弃）/ `superseded`（已替换）/ `archived`（已归档）；删除用 `decision_delete`。若玩家另导出了讨论记录表，也可用 `discussion_preview` / `discussion_import`（自动支持 `chats/` 跨同级版本目录存档）。
- **局内多档成长与规划**：用 `save_bind` / `save_sync` / `growth_view` 同步局内成长面板与构筑对比；用 `plan_save(protagonistId, expectedRevision, operationId, saveId?, planId?, data={title, plan: {...}})` 新增或原地更新下一阶段成长规划（`saveId` 指定所基于的绑定存档，`data.plan` 放构筑增量字段并自动过协议预检；更新旧规划必传 `planId`），删稿用 `plan_delete(protagonistId, planId, expectedRevision, operationId, saveId?)`。
- **功成归档与英灵化（官方 `uid=124`）**：用 `legacy_preview(protagonistId, kind="legend"|"servant", soulTier?, name?, title?, historicalDeeds?, saveId?)` / `legacy_derive(...)` 整理传奇伟业、宝具原型与名号（支持透传所选 `saveId`）。对齐官方 `uid=124`：英灵头衔采用**开放式传说名号或生平伟业称号**，本体第四层级起步、最高第六层级，从者的真名解放与宝具按各自条件核对；5→4 阶降阶或剥离英灵接入后世编年时自动软化登神计数提醒（不再误判红灯阻断）。
- **功成归档后接力下一代**。用 `md_era_legacy(action="catalog")` 选择这份主控或存档，按[后世编年流程](events-and-expansions.md)起草下一代（同时合读挂载及 `charLore.extraBooks`/配置兜底的多源数据库与完整存档快照）；网页位于 **`主控档案 → 后世编年`** 第 3 子签。

## 七、右栏展示与指路

新建或更新后调用 `md_open_page` 指向目标主控（本地主控传 `protagonistId` + `protagonistTab`，酒馆只读存档主控传 `saveId`）。`protagonistTab` 规范 4 枚举为 **`persona` / `combat` / `opening` / `growth`**（兼容旧值 `build` / `causal` / `rumors`），分别对应主控宽小窗规范 4 签：**`人物设定` / `战斗构筑` / `开场白与因果` / `成长与归档`**。回复里用一句话指明 **`主控档案`**（`我的主控档案 / 开局模组档案馆 / 后世编年`）及对应页签即可。

聊天保存成功后，打开的主控网页会自动同步。玩家正在填写未保存内容时，网页保留输入并提示选择何时载入。
