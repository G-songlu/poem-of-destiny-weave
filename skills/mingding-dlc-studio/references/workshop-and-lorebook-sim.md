# 世界书触发仿真、全库一致性巡检、阅读版与工坊工具

本分册用于：酒馆世界书触发链路与 Token 预算离线仿真、全库实体双向引用与设定一致性巡检、任意世界书条目阅读版与事件脉络整理、顶栏右上角 **`工坊工具`** 收纳的幕后排雷与低频维护工具，以及手机随身阅读。

## 一、世界书触发与 Token 预算仿真（`md_lorebook_sim`）

当玩家问“我最新几楼对话触发了哪些世界书、花了多少 Token？”、“为什么我写的某条世界书不触发？”、“哪些蓝灯常驻太耗预算把关键条目挤掉了？”时，调用 **`md_lorebook_sim`**（酒馆原件全程只读）：

1. **查可选书目与酒馆存档**：
   - `md_lorebook_sim(action="sources")`：返回全部可选世界书来源（现装、自动发现、编辑中档案 `dossiers`、主控热世界书 `protagonist:...`、扩展草案 `expansion:...`，扩展草案自动解引用最新定稿，附条目数、常驻蓝灯数与总 Token 估算；单本无关书含重复 `uid` 时单书容错跳过不拖崩列表）及酒馆存档列表 `saves`（含 `id` 与是否主存档）。
2. **抽样存档最新对话**：
   - `md_lorebook_sim(action="sample-chat", saveId=存档id, depth=6)`：抽取该存档最新 N 楼真实对话（自动过滤隐藏 swipe 与变量快照），返回 `messages` 与 `sampleContext`（含 `chatLength`、`timedWorldInfo`、`chatWorld`）。
3. **运行触发与预算仿真**：
   - `md_lorebook_sim(action="simulate", sourceIds?=[...], messages=[{floor?, name?, text, isUser?}], scanDepth?, recursionDepth?, budget?, seed?, sampleContext?, customBooks?)`（支持传 `ejsConstantMode` 调整 EJS 门控常驻条目的仿真策略；传 `budget: null` 可覆盖默认预算上限）；
   - 默认回执给 `runId`、命中摘要、Token 分布和截断清单。离线还原酒馆关键词扫描深度、多轮递归扩散、Prompt 注入顺序与常驻蓝灯开销（`[!旧条]` 仅停用其他来源书同名旧条，绝不误停用同包新替换条）。需要完整注入结果时按需传 `detail="full"`。
4. **反查单条未触发原因**：
   - `md_lorebook_sim(action="diagnose", runId=本轮runId, entryId=目标条目id)`；
   - 精准定位未命中根因（未命中主词、次词逻辑不满足、超出扫描楼数、禁止递归、被其他书 `[!旧条]` 停用、或预算不足被挤出；`runId` 过期时可结合当轮仿真参数自动重建诊断），结合原主/次词与扫描深度给出最小改动建议及一句验证用对话。
- 完成后指路右栏右上角 **`工坊工具 → 触发与 Token 透视`** 核对 Token 账单与注入顺序（可与 `扩展工坊` 草案联动仿真）。

## 二、全库实体双向引用与设定一致性巡检（`md_consistency_playtest`）

- 玩家要求做全库设定体检、查人物/地点/事件之间有没有断链、改名残留或悬空信号时，调用 **`md_consistency_playtest(action="consistency/scan", scope?)`**。
- 默认 `scope="editable"` 聚焦用户可改目标（本地编辑中档案、扩展草案与自建 DLC），官方只读世界书仅作引用基线不再刷屏（仍纳入全部独立扩展世界书参与跨书扫描）；确需连同只读原件一并全扫时传 `scope="all"`。从 `findings` 和 `entitySummary` 查断链（`[!旧条]/[>挂接]/[<依赖]`）、曾用名残留、未闭合事件信号，以及**真「别名/主触发词撞车」**（不同独立角色/实体共用同一主触发词或简称导致酒馆同时拉出两人）。
- **读回巡检原文硬约束**：`md_consistency_playtest(action="consistency/original", ref)` 的 `ref` **仅限巡检返回的 `book:<文件名>:uid:<uid>` 格式**（核对一般世界书条目原文请用 `md_inspect_entry`）。需要追完整实体引用图时再取 `detail="full"`。

## 三、整理任意世界书条目阅读版与事件脉络（`md_reading_arrangement`）

- **适用范围硬约束**：`md_reading_arrangement` **仅限本机酒馆来源中的有效世界书 `refId`**（如 `official_worldbook:uid:42`、`primary_dlc:uid:2`、`bound_worldbook:file:<文件名>:uid:<uid>`，不支持本地编辑草稿 `dos_*`）。在此范围内支持全类型世界书原件条目（角色、事件、扩展、规则、势力、地点、组织等）。
- **准备与读齐原文**：按 `refId` 调用 `md_reading_arrangement(action="prepare", refId)` 获取原段清单 `fragments` 与当前 `contentSHA256`（`prepare` 可省略 `contentSHA256`），并配合 `md_inspect_entry` 续读至 `truncated: false` 拼齐全文。
- **保存排版（`parts` 合段/分段 与 `annotations`）**：调用 `md_reading_arrangement(action="apply", refId, contentSHA256, sections=[{heading, depth, parts}], annotations?)` 按内容自然组织章节、目录深浅（`depth` 从 `0` 逐层递进至多 `4`）与段落：
  - `parts` 每项支持三种写法：① 单个静态片段 ID 字符串；② 多个片段 ID 数组（**合段**，仅适用于相邻、同类型且条件一致的非标题原段）；③ `{fragmentId, paragraphBreaks: [字符下标,...]}`（**片段内分段**，从 `0` 起按递增整数 Unicode 字符位置切段）；
  - `annotations` 用于给 `runtime` / `damaged` / `source` 原段加可读说明 `{fragmentId, text, kind?}`；若含事件逻辑可标 `kind: "trigger"|"branch"|"signal"`，标注了 `kind` 的原段可排入章节 `parts`；
  - **守住只读底线**：每个静态原段必须忠实出现且仅出现一次，不漏段不凭空捏造，绝不改写酒馆原件。
- **查态与恢复默认**：查态用 `status`；恢复默认调用 `md_reading_arrangement(action="reset", refId, contentSHA256)`——**`reset` 与 `apply` 一样必须携带当前 `contentSHA256`** 以校验原件未变。完成后交付直达链接。

## 四、工坊工具的七项入口（右上角浮层直达）

顶栏右上角 **`工坊工具 ▾`** 提供 7 项工具。「助手幕后排雷」收纳触发与 Token 透视、全库一致性巡检、事件条件核查与分支试跑、覆写冲突与变量核查。后两项的调用方法见[事件与扩展](events-and-expansions.md)。「低频手动维护」收纳工坊更新对比、全库合规体检与工坊投稿打包。

1. **`工坊更新对比`（第三方 DLC 自改、多书工坊更新与 A/B 双轨交付）**：
   - 修改他人第三方 DLC 条目**不可靠多挂全局书硬盖**，支持 **A / B 双轨交付**长期并存、自由切换：
     - **方式 A（独立去标覆盖包 `.json` + 原书停用清单）**：自动剥离工坊标记编成独立覆盖包，并附原书需停用旧条清单（书名 + 条目名 + UID），不干扰原作者单独更新；
     - **方式 B（整本兼容版 DLC `compat.json`）**：将修订档案与补丁编译进作者新版整本替换开启，免去在原书逐条停用。
   - **助手自动判断推荐 A / B 规则**：
     - 改动跨 `>= 2` 本独立第三方世界书，或单本第三方书仅改 `<= 8` 条 → 优先推荐 **方式 A（独立去标覆盖包 + 原书停用清单）**；
     - 针对同一本大型第三方合集一次性批量深改 `> 8` 条 → 推荐 **方式 B（整本兼容版 DLC）**；
     - 两种方式长期并存，玩家可按个人习惯随时自由切换。
   - **`md_workshop_pack` 工坊更新 6 项动作**（返回的 `viewURL` 统一指向 `/?view=workshop&tab=updates`，也可调 `md_open_page(pageView="workshop", tab="updates")` 直达）：
     1. `update_check`：检查全部已挂载第三方世界书（或指定 `bookKey`）的更新状态，同步执行「更新后原条停用复燃巡检（`disableAudit`）」并返回系统 A/B 交付方式推荐（`recommendation`）；
     2. `update_diff`：拉取绑定第三方世界书的本地修订档案与补丁的三方差异（原件底本 × 我的改动 × 作者新版）；
     3. `update_resolve`：提交档案或补丁的三方裁决（`take_theirs` 用作者新版 / `keep_mine` 保留我的 / `manual` 手动合成写回新修订）；
     4. `update_export_overlay`：导出 **方式 A · 独立去标覆盖包（`.json`）+ 原书停用清单**；
     5. `update_export_compat`：导出 **方式 B · 整本兼容版 DLC（`compat.json`）**；
     6. `update_adopt_manual`：将用户此前在酒馆直接手改过的第三方条目**收编融入**本地档案管理（支持附带旧作者原版做基线对齐）。
   - **更新后原条停用复燃巡检提醒**：调用 `update_check` 后若返回 `disableAudit.relapsed` 非空，必须主动逐条列出被工坊更新重新启用的旧条（书名 + 条目名 + UID），提醒玩家回酒馆原书关闭防双触发。
   - **旧酒馆手改「收编融入」对话流程**：当玩家说「我以前直接在酒馆手改了某个第三方角色，想纳入命定织谱防更新冲掉」时，先调 `update_check` 定位目标第三方书与条目，再用 `update_adopt_manual` 收编入档（若玩家手里保留了旧版作者原件可一并附带对齐基线；若没有则直接收编并引导导出方式 A 独立去标覆盖包保护），**绝不改动底层工坊身份识别**。
   - 局部替换用 `md_ejs_draft(action="preview_span" → "save_span", uid, start, end, expectedEntrySHA256, expectedSpanSHA256, replacement, replacementSHA256)`；旧补丁审阅与整本编译兼容走 `md_audit_and_export(format="patches" → "approve_patch" → "compat", userQuote=玩家原话)`；留意复制第三方条目导致本地 OC 残留旧工坊 ID 的风险，酒馆原件全程只读。
2. **`全库合规体检`**：
   - 对照官方世界书 `uid=62/42`（叙事与生命层级口径）、`uid=7`（MVU 变量架构）与《更复杂与全面的战斗协议》做全库扫描，定位越界、提醒与跨条目一致性问题（可配合 `consistency/scan`）。
3. **`触发与 Token 透视`**用于仿真关键词触发、注入顺序与预算，详见本分册第一节。
4. **`全库一致性巡检`**用于查断链、重名与悬空信号，详见本分册第二节。
5. **`工坊投稿打包`**
   - 玩家日常自用默认推荐导出独立附加世界书 `.json` 或 `whole_entry` 整条替换；
   - 仅当玩家要向社区创意工坊投稿时，在右上角 **`工坊工具 → 工坊投稿打包`** 准备新「命定创意工坊」的基本资料和可直接上传的世界书 `.json`。种族作品可另附官方世界书《种族概览》（`uid=89`）对应的一行。

## 五、用 `md_workshop_pack` 做体检与投稿准备

- **浏览条目与体检正式条目或草案（打通现装与分支豁免）**。可先用 `md_workshop_pack(action="catalog")` 查本地/现装条目目录（含 `[种族]`、`[扩展]` 及非 `main` 分支，扩展路径核查已纳入全部独立世界书；默认返紧凑摘要，需完整列表传 `detail="full"`），用 `md_workshop_pack(action="entry", sourceRef 或 dossierId)` 查单条（亦支持传扩展草稿 `id` + `uid` 精准查草稿单条）；用 `md_workshop_pack(action="guardrail_baseline")` 取当前规则基线。调用 `guardrail_audit` 时三选一：`sourceRef` 指向原件（自动读取现装单项豁免），`dossierId, branchId?` 指向本地档案当前方向（准确读取该分支豁免），或 `content, meta?` 审阅正在写的正文；**`includeCombat` 默认 `true`（同步运行战斗协议体检），仅做纯叙事与 MVU 体检时传 `includeCombat=false`**。批量用 `guardrail_batch(scope="dossiers"|"installed")`（自动接入战斗协议校验、覆盖全部非 `main` 分支与独立扩展书，并将「豁免」灯号与中文规则标题同步透出）。用 `md_open_page(pageView="workshop", tab="guardrail")` 指到右上角 **工坊工具 → 全库合规体检**（页面筛选与灯号统一为 `全部 / 越界 / 提醒 / 豁免`）。
- **生成或验《种族概览》单行**。`submission_race_overview` 省略参数（或 `race_overview_spec`）可读官方 `uid=89` 格式规范。提供 `race_name` 与实际查证或已定的 `lifespan`、`classification`、`traits`、`habitat`、`society`、`weakness`、`positioning`、`habit`、`examples` 等字段可生成单行；已有概览时传 `race_name, raw_line` 校验原行缩进与间距。交付 `line`、`format_valid` 及可用的 `setvar_snippet`。
- **助手备稿 → 玩家一键搬运台（`01 基本资料 + 02 分类与标签 + 03 上传内容与体检`）**：
  1. 先用 `md_workshop_pack(action="submission_tag_spec")` 获取真实命定创意工坊的 3 分类（仅 `扩展 / 角色 / 事件`，不做「系统核心」）、7 组官方预设标签白名单（`扩展方向 / 种族 / 身份 / 个性 / 外貌特征 / 组织 / 势力`）与封面标签上限（最多 5 个）；已有存稿用 `submission_draft_list` / `submission_draft_get` 接续。
  2. 读目标作品并备齐 `01 基本资料`（严格对应工坊官网 5 字段：`title` 必填，及 `summary` / `install_notes` / `discord_url` / `version`；`author` / `origin_type` / `origin_source` / **`origin_statement`** 仅作可选署名或模板留档，落盘与复制自动剥离 `[WS]` 前缀）、`02 分类与标签`（`category`、`preset_tags` 按 7 组白名单归组、`custom_tags`、`cover_tags` 最多 5 个）、`entries` 或单条 `payload.entry`（网页搬运台兼容读取单条 `payload.entry`，多源带入自动去重分配唯一 `uid`，并支持 `?draft=<扩展草案id>` 直达解引用载入）与关联立绘封面（`cover_portrait_url` / `cover_portrait_key` / `cover_source_ref` / `cover_dossier_id`），调 `md_workshop_pack(action="submission_draft_save", kind, payload, title?, category?, preset_tags?, custom_tags?, cover_tags?, cover_portrait_url?)` 保存草稿（改已有草稿传 `id` 与 `expectedRevision`；删稿用 `submission_draft_delete(id, expectedRevision)`）。
  3. 调 `submission_preflight(kind="character"|"race"|"event"|"expansion", payload, sourceRef? 或 dossierId?, branchId?)` 核对 `ready` 与 `blockers`，并把 `submission_draft_save` 返回的 `viewURL`（直达 `工坊工具 → 工坊投稿打包` 搬运台）交给玩家逐项一键复制和下载；需要直接打包时调 `submission_export(format="worldbook_json"|"bundle"|"txt"|"cover", ...)` 或 `submission_cover` 导出角色立绘封面图（`format="bundle"` 会自动将可用立绘封面打入 `.zip`）。直达页面也可用 `md_open_page(pageView="workshop", tab="submission")`。

## 六、手机随身阅读

- **`手机随身阅读`** 在命定织谱顶栏，配对后可随身阅读。电脑端解锁轻写后，手机还可记便笺、切换风闻状态和管理偏好池。个人长期偏好使用全池总开关，写入和调整走同一个偏好池。
