# 角色写作、试戏房、防撞车与谱系资产

本分册用于：原创角色与角色语料写作、单薄 NPC 扩写、角色试戏与助手代演、旧 OC 防撞车、演化派生与指针回滚、双角对比、灵感抽屉跨阶折算及交付导出。

> **节级目录与行号速查**（按需局部读册）：一、建档、默认模板与版本迭代（`L7-L23`）｜二、角色试戏房与助手代演（`L24-L37`）｜三、防撞车、准则豁免与灵感抽屉（`L38-L47`）｜三·附、`md_lineage` 演化与折算（`L48-L62`）｜四、角色交付导出（`L63-L70`）。

## 一、当轮即建档、官方默认模板与静默版本迭代

- **当轮立刻建档（`md_dossier_open` 4 种模式）**：默认一角一会话。先用 `md_dossier_list(query, clues?, limit?)` 按人物名或原句片段定位旧稿；多份相似候选请玩家选。**只要进入角色创作（原创或改编、已起名或暂未起名、人设起手 / 战斗机制起手 / 人设战斗同步起手），当轮立刻建档**：
  1. **新建或打开本地档**：`md_dossier_open(name?, kind="character"|"event", tagline?, content?, structuredDraft?, eventGraph?, templateSpec?, combatEnabled?, lifeTier?, worldbookFields?, expectedRevision=0, operationId)`（未起名自动暂定名，随时 `rename`；仅先写战斗构筑时自动生成可读条目骨架；已有本地档传 `dossierId`）。**重名提醒**：新建时若与酒馆现装角色或事件同名，回执会自动带重名提醒，请先与玩家确认是全新原创还是应改用 `open_from_source`；
  2. **从酒馆原件派生修订**：`md_dossier_open(action="open_from_source", fromSourceRef, forceNew?)`，整卡继承正文、立绘与构筑并将库中原版冻结为演化树根节点（`origin`），**不会新建空壳「修订 #1」**（仅当首次真正提交改动时才长出第一个修订节点）；同源本地档已存在时默认直接复用，仅在玩家明确要求另开独立副本时传 `forceNew=true`；
  3. **绑定或解绑来源**：`md_dossier_open(action="bind_source", dossierId, sourceRef, expectedRevision)`（须传当前 `expectedRevision`；解绑传 `sourceRef=""` 并同步清理源回退引用；亦可经 `md_dossier_record` 调用）；
  4. **删除本地草稿**：按玩家明确确认调 `md_dossier_open(action="delete_dossier", dossierId, expectedRevision, confirmed=true)`（须传当前 `expectedRevision`；亦可经 `md_dossier_record` 调用）。
- **默认模板与完全自由**：默认采用官方世界书 `UID=42`（`<char_info>` 完整人设与战斗字段）加酒馆当前生效战斗协议（自动随挂载在官方协议与《更复杂与全面的战斗协议》间切换），绝不把特定社区作者模板硬设成默认。若玩家要求学习他家作者模板或自拟全新模板，在建档或修订时传 `templateSpec: {id, label, sections: [...]}`（或 `md_dossier_record(action="template", ...)`），父级完整度条会动态按该模板核算缺项。
- **名录与关系网（`character_relations` 4 入口）**：用 `md_dossier_list(action="tavern_characters")` 找名录，官书、DLC、全局书、角色附加书和角色档案里的已有角色都先核对原文。本地新建角色导出装回酒馆后，现装角色页同样显示「版本与演化」并与编辑页共享同一棵演化树，来回迭代不断链。核对关系网调用 `md_dossier_list(action="character_relations", ...)`，四选一传定位入口（每次只传其一，已自动纳入本地编辑中角色并去重）：`refId`（现装条目）、`dossierId`（本地档案，可配 `branchId` / `versionId`）、`protagonistId`（本地主控）或 `protagonistSave`（酒馆存档主控）。
- **我的 OC 归属与受保护锁**：玩家问「我的 OC」时，用 `md_search_knowledge(mode="authored_characters", author?)` 按署名清点；保护锁与工坊 ID 均不能证明作者。受保护 OC 保留工坊整本更新防误删保护及对其原件打补丁前的显式确认保护，不再硬拦仅动本地草稿/配置的正常操作（绑定对照、删本地废稿、构筑单项豁免、灵感借用写入草稿）。
- **把人写活、五维动机性格码与角色语料**：先读目标角色已有面板、关系、实际经历与文风参考。涉及《更复杂与全面的战斗协议》`v1.3.50` 性格设定时，按《角色辅助指导》五维动机模型记录 `[关系-情绪-行动-冲突-意义]-[稳定性]` 性格码（如 `RcEuApCpPf-Sk`，无自我意识存在不取码）。写角色语料从游玩中常遇情境下笔（如熟人求助、被打断、当众受夸），动作、措辞和停顿服务于酒馆模型直接扮演；完整世界书条目中角色语料、背景与关系彼此呼应。引用人物原文用 `md_open_page(refId, stage="profile"|"skills"|"voices"|"biography")`。
- **直写版本链、局部 `edits` 替换与一轮一版铁律**：玩家委托写稿或在聊天拍板后，调用 `md_dossier_record(action="revise", dossierId, branchId?, expectedRevision, operationId, userQuote?, data={userQuote?, content|entry|edits, reason, structuredDraft?, eventGraph?, templateSpec?, sourceRef?, contentSHA256?, dryRun?, amend?, parentVersionId?, branchLabel?})` 落盘（仅改构筑用 `action="combat"`；改名用 `action="rename"`；`userQuote` 兼收顶层与 `data.userQuote`；写回执已瘦身为精简红黄灯，需完整上下文按需调 `md_dossier_context(dossierId, detail="full")`，默认摘要即去重省 Token）：
  - **一轮一版与版本树调用规则（避免假版本号与链条混乱）**：
    - `dryRun: true`：仅执行语法、完整度与协议预检，**不落盘、不新增版本节点**；
    - `amend: true`：同一轮纠偏或补充修正时原地覆写当前最新版本节点，**一轮只留一版**，避免刷出一串零碎版本号；
    - **开平行兄弟分支（`parentVersionId` + `branchLabel`）**：玩家否决当前方向要从原点或旧版本重来、或同一轮并行探索多套方案时，显式传入 `parentVersionId`（填 `"origin"` 从原版根节点重起，或填历史节点 `versionId`）并可配简洁 `branchLabel`，直接长出平行兄弟分支，原探索枝梢完整保留；
    - **`guardrails` 原地零增版**：调用 `md_dossier_record(action="guardrails", ...)` 更新玩法锚点与破例豁免属于原地元信息修订，**零增版**（不新建版本节点）。
  - **局部 `edits` 优先 & 完整酒馆条目 / EJS 规则**：已有正文的局部数值或段落修改**优先传 `data.edits: [{oldText, newText, replaceAll?}]`**（与 `content`/`entry` 二选一，可附 `expected_sha256` 校验），自动保留原 EJS 骨架与 `worldbook_body_literal`，**不再强制重吐整篇 18 KB 正文与 `structuredDraft`**；仅当整篇重写且当前正文为完整酒馆条目或含 EJS（`<%`）时，才须在 `data.content`（或 `data.entry`）同传完整新版正文；常规写操作必带玩家原话 `data.userQuote`；
  - 始终携带本方向 `expectedRevision` 与稳定 `operationId`（重试沿用同 ID，冲突先重读）；跨宿主接力先核对最新小版本；
  - **每次落盘自动触发后台轻量增量排雷与同步提醒**：回执附带 `preflight`、`completeness` 与 `syncReminders`；**改稿必须同步更新原始条目（`formal_markdown`）与结构化构筑（`structured_draft`），若回执 `syncReminders` 提示 `formal_markdown` 未同步或关联 `reading_arrangement` 已过期须同轮刷新，确保阅读版、构筑面板与原始条目 100% 一致**，交付前主动向玩家解读越界与提醒项；
  - **演化分支、指针回滚与只读快照预览**：多路线备选一律走同档演化分支（`md_dossier_record(action="fork", dossierId, branchId?, expectedRevision, operationId, data={name, versionId?, userQuote})`——传可选 `versionId` 可直接从指定历史节点分叉）；回滚调用 `md_dossier_record(action="rollback", dossierId, branchId?, expectedRevision, operationId, data={versionId, userQuote})`，**直接切换当前生效版本指针（`active_version_id`）并返回目标版本节点，不凭空生成假新版本号也不覆盖后续版本预检**，原后续历史枝梢完整保留随时可切回；改版摘要、同步提醒与试戏采纳锚点均基于当前生效指针计算，从非末梢历史节点继续 `revise` 时自动以该历史节点为父节点长出新演进分叉。只读查阅任意历史节点完整正文与面板调用 `md_dossier_context(dossierId, branchId?, versionId=目标versionId)`；对比任意两历史节点或分支用 `md_lineage(action="evolution_compare", leftNodeId, rightNodeId, dossierId?)`，网页在角色页「版本与演化」支持点击节点原地只读预览与章节/构筑红绿差异对照。

## 二、角色试戏房与「聊天助手代演」（`md_rehearsal`）

- **打开试戏房**：玩家说「用这版试一下」时，先锁定当前档案方向与具体版本（或现装原件 `sourceRef` 及可选 `contentSHA256`），调用 `md_open_page(rehearsal={dossierId, branchId?, versionId?, sourceRef?, contentSHA256?, scene?})` 或 `md_rehearsal(action="context", ...)` 取链接。
- **常用辅助动作**：`md_rehearsal(action="preset")` 查阅酒馆预设的洗净文风（省略内联 `presetText` 时直接读取当前酒馆激活预设并洗净，自动剔除系统变量指令仅保留纯文风引导；也可传 `presetText` 检验自定义预设）；`scenes_list` 查内置与自定义情境；`actor_reference` 查角色设定与原文；`preview` 看本场拼装输入；`session_get / session_save / session_clear` 管试演会话记录。换稿重演自动复用同一场景与玩家来话。
- **密钥红线**：外部模型连接与导入预设均在本机试戏页设置，密钥留在本地表单，**严禁在聊天向玩家索取明文 API 密钥**。
- **无外部 API 时的聊天助手代演闭环**：
  1. 玩家未配置外部 API 或发起「聊天助手代演」委托时，先调用 `md_rehearsal(action="agent_context", dossierId/sourceRef, branchId?, versionId?, scene?, pendingUserMessage?)`，读取当前试戏房的角色设定、洗净后的酒馆文风、场景与来人台词；
  2. 严格按角色设定与当前场景入戏回复；
  3. **立即调用 `md_rehearsal(action="record_turn", dossierId/sourceRef, branchId?, versionId?, scene?, user=来人台词, reply=本轮入戏回复, by="agent")`**（保持与 `agent_context` 相同的角色定位字段），把本轮对话自动回填进试戏房，让玩家可照常划选台词并预演落点。
- **采纳到「角色语料」（含 `voiceId="create-new"`）**：统一以「角色语料」命名新章节（解析正则持续向后兼容老原件中的 `声部一…` 历史标题）。仅在玩家明确要求采用某段试戏台词后，先调用 `md_rehearsal(action="preview_adoption", dossierId, branchId?, baseVersionId, expectedRevision, selection, voiceId, newVoiceLabel?)` 预演落点，再调 `md_rehearsal(action="adopt", ...)`（带 `confirmed=true`、逐字 `userQuote`、`previewSHA256`、`operationId`）：
  - 落入已有语料章时传 `context` 返回的对应 `voiceId`；
  - 新建语料章时传魔法值 **`voiceId="create-new"`**，并可配简洁纯文本 `newVoiceLabel`（如 `"角色语料一 · 试戏台词"`，省略时自动按序编号）；
  - 只取所选台词或动作写入正稿，试演过程本身绝不入正稿。

## 三、旧 OC 防撞车、局部谱系归位与双分区灵感抽屉

- **新写角色前防撞车**。OC 灵感库与防撞车**仅纳入酒馆现装里的原创角色**（本地编辑草稿不混入名录、图表、防撞车与母题管理）。用 `md_preferences(action="oc_library")` 读原创角色摘要、生命层级、机制标签及已有母题。看 `motifFreshness` 的未归类与正文有变角色，过期时先核对那几份新稿再按需更新标签。用 `md_preferences(action="oc_compare", concept, race?, lifeTier?, keywords?)` 找相近角色，结合重合维度与角色原文讲清相似点和差异方向。网页在 **创作准则 → OC 灵感库与防撞车**。
- **按玩家的作品归纳母题**。新库没有预设母题。用 `md_preferences(action="upsert_motif", name, description?, motifId?)` 新建或用返回的 `motifId` 更新分类。用 `action="tag_character_motifs"` 配 `characterRef`（现装角色 `sourceRef`）、`motifs`（已有母题名称数组）与 `mode="add"|"replace"` 管理角色标签。`"add"` 追加，`"replace"` 替换，空列表配 `"replace"` 清空该角色标签。删除分类用 `action="delete_motif", motifId`，同时清理角色身上的对应标签。用 `oc_library` 读回归类结果。
- **针对单个角色放宽准则与构筑单项豁免**（创作准则与偏好池现已全 MCP 注入）。写作准则单项目放宽：编辑中角色用 `dos_*` 档案 ID 调 `md_preferences(action="save_override", dossierId, ruleId, reason, confirmed=true, userQuote)`（撤销时向同一 `ruleId` 传 `reason=""`），再用 `md_dossier_context(dossierId)` 确认生效；酒馆现装卡用同一动作传 `sourceRef` 或 `src_*`。构筑体检单项豁免：本地编辑稿经 `md_dossier_record(action="guardrails", ...)` 写入；**酒馆现装角色**按玩家明确确认原话调 `md_preferences(action="source_exception", sourceRef, ruleId, exceptionAction="add"|"remove", scope, topic?, saveId?, reason?, expectedRevision?, confirmed=true, userQuote)`（记录豁免 `exceptionAction="add"` 时须传 `sourceRef`、`ruleId`、`scope`、`topic`、`confirmed=true` 与 `userQuote`，撤销传 `exceptionAction="remove"`；亦可传 `src_*` 为 `dossierId`，存档视图下豁免请附 `saveId`）。两类记录均可在「创作准则 → 单项目豁免」撤销，酒馆原件始终保持只读。
- **演化归位原处与双向互通**：
  - **角色页统一 4 签**：`人物设定`（完整名片 + 正文 + 关系图）、`战斗构筑`（双栏构筑详卡）、`原始条目`（完整 EJS/YAML 源码或构筑骨架）、`版本与演化`（演化树 + 点击节点只读预览 + 就地任意两节点章节/构筑差异；现装角色若存在关联本地演化档同样亮出此签）；
  - **异质双角横向对照**归位 **`角色档案 → 双角对比`**（不混入聊天临时构筑快照）。
- **无归属灵感抽屉（`角色档案 → 灵感抽屉`）**：聚焦无归属素材簿，分为 **战斗机制灵感（`bucket="combat"`）** 与 **人设与设定片段（`bucket="persona"`）** 两区，支持构筑卡收藏、自由便笺、跨阶折算以及一键转建角色档（跨作品避雷统一归入「创作准则 → 个人长期偏好与避雷池」）。

### 用 `md_lineage` 操作演化树、就地对比、双角对比与灵感抽屉

- **演化树、就地两节点对比与双角对比**。用 `md_lineage(action="tree", dossierId, familyOnly=true)` 或 `md_lineage(action="tree", sourceRef, familyOnly=true)` 查同一棵完整演化树（默认摘要，需全量传 `detail="full"`）；同角跨版本/跨分支就地比对用 `md_lineage(action="evolution_compare", leftNodeId, rightNodeId, dossierId?)`；异质双角横向对读用 `md_lineage(action="compare", left, right)`，酒馆角色可直接传裸 `sourceRef`。另立独立新角色用 `md_lineage(action="fork", source, name, note?)`（`source` 可传节点 ID 或 `{dossierId, branchId?, versionId?}`，亦可直接传顶层 `dossierId`、`branchId`、`versionId` 从指定历史节点派生），显式留存带剧情摘要的快照用 `milestone(node, title, summary, buildSnapshot?)`。
- **双态自由便笺、收藏与一键转建角色档**。`md_lineage(action="drawer_list")` 返回全部收藏（含 `bucket` 与 `formatState`: `"memo"` 随手便笺 / `"formalized"` 已按协议规格化）。
  - `kind` 完整枚举：战斗区（`bucket="combat"`）支持 `"skill"` / `"equipment"` / `"element"` / `"power"` / `"law"` / `"divinity"` / `"domain"`；人设区（`bucket="persona"`）支持 `"quote"` / `"trait"` / `"story"` / `"relation"` / `"concept"` / `"rejected"`；
  - 从已有版本采战斗卡：`md_lineage(action="drawer_add", node, kind="skill", name, tags?, note?)`（装备传 `"equipment"`，登神按对应英文类别）；
  - **聊天自由录入（无需先建节点）**：存人设/台词灵感传 `md_lineage(action="drawer_add", bucket="persona", kind="concept", name?, content, sourceName?, tags?, note?)`；存战斗随手灵感可直接只传自由文本 `md_lineage(action="drawer_add", bucket="combat", kind="skill", name?, content, sourceName?, sourceTier?, tags?, note?)`；已有完整结构化构筑卡时直接传 `card` 存为正式卡；
  - **一键以此素材新建角色档**：调用 `md_lineage(action="drawer_to_dossier", itemId, name?, lifeTier?)`，战斗灵感带入新角色档「战斗构筑」，人设片段落入「人物设定」；
  - **编辑便笺与原地按协议规格化**：常规修改用 `md_lineage(action="drawer_update", itemId, name?, content?, bucket?, kind?, sourceName?, sourceTier?, tags?, note?)`。把战斗「随手便笺」升级为正式构筑卡时，先只读查阅官方世界书（`uid=42/62`）与《更复杂与全面的战斗协议》`v1.3.50`（《核心数值表》《品质效果限定》《技能装备道具生成规则》），商定目标生命层级与定位后，调 `md_lineage(action="drawer_update", itemId, card, sourceTier?, name?, tags?, note?)` 原地规格化。移出用 `md_lineage(action="drawer_delete", itemId)`。
- **跨阶折算工作台（`borrow_preview / borrow_confirm`）**：仅支持对已按协议规格化（带 `card`）的战斗卡折算（`随手便笺` 须先原地规格化）：
  - **目标定位互斥**：传 `target`（本地角色草稿 `{dossierId, branchId?}` 或现装对照 `{sourceRef}`）**或**仅按层级预演传 `targetTier`（1–7 整数），两者不可同传；
  - **折算微调 `adjustments`**：对 `skill` / `equipment` 可传 `adjustments: {power?, quality?, costText?}`（`quality` 须为官方品质名，`costText` 仅限技能，限 300 字）重算协议审阅，回执返回 `rescaleGuide`（源/目标层级标尺、品质与威力上限对比、登神门控与改编指引）；
  - **`save` vs `fragment` 边界**：`md_lineage(action="borrow_confirm", itemId, target, previewToken, mode="save"|"fragment")` 中，`mode="save"` 仅在同阶合规且 `target.canSave` 为真（本地 `main` 支线且目标可写；本地草稿不再受保护锁误拦）时直接写入目标草稿；按层级预演（`targetTier`）、非 `main` 分支或现装只读对照时统一用 `mode="fragment"` 生成借用片段供聊天保魂改编，绝不强行落盘。
- **给网页指路**。灵感抽屉直达用 `md_open_page(pageView="lineage", tab="drawer")`（**角色档案 → 灵感抽屉**）。

## 四、角色交付导出（`md_audit_and_export`）

- **整条导出（含第三方世界书绑定角色方式 A 直出）**。用 `md_audit_and_export(format="whole_entry", dossierId, branchId?, expectedRevision)` 取得 JSON 下载链接：
  - 绑定的酒馆自建条目按原条替换，官方基线修订稿以独立条目装入酒馆；
  - **绑定第三方世界书条目的本地角色档案已解除导出死胡同**：`md_audit_and_export(format="whole_entry")` 与网页导出弹窗现已直接支持导出 **方式 A（独立去标覆盖包）**，自动剥离工坊标记并返回 **原书停用清单**（标明需去酒馆哪本书关闭哪一条以防双触发）；
  - 如需合打多条第三方改动覆盖包、三方合并或切换 **方式 B（整本兼容版 DLC）**，引导前往 `/?view=workshop&tab=updates` 或调用 `md_workshop_pack(action="update_export_overlay")` / `md_workshop_pack(action="update_export_compat")`。
- **玩家自建合集**：先用 `md_dossier_record(action="collection", dossierId, branchId?, expectedRevision, operationId, data={enabled: true, userQuote})` 勾选纳入，再用 `md_audit_and_export(format="collection")` 打包全部已勾选原创条目。
- **完整 TXT / 独立 OC 世界书**：玩家明确要完整 TXT 时先合入修订保留其余设定、资产与美化，再导 `format="txt"`；从现装书提取单条独立世界书用 `format="independent_oc"`（传 `refId, entrySHA256, userQuote`）。
