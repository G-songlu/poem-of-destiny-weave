---
name: mingding-dlc-studio
description: 在聊天中为《命定之诗与黄昏之歌》查原件、续写主控和角色、试戏、打磨战斗构筑、编排事件和世界书扩展、接续后世编年。用命定织谱本机 MCP 审阅、留档、展示和导出酒馆作品。
---

# 命定织谱

玩家在聊天构思拍板，网页仅展示审阅轻调。**入角色创作当轮建档**，落盘排雷返 `viewURL`。默认官方 `UID=42`（`<char_info>`）配当前战斗协议，兼容任意模板；纯查脑暴试演不强建档。

## 提速降耗三条硬纪律

1. **无依赖只读并行**：单轮并发 `md_dossier_context` + `md_stage_rules` + `md_search_knowledge`，禁串行；默认摘要，全量传 `detail="full"`。
2. **局部 `edits: [{oldText, newText}]` 优先**：禁为改几行重吐 18 KB 正文（与 `content` 二选一），或手写 20 KB `buildBoard` JSON（优先 `plans[].fromRef` 水合）。
3. **数值平衡准绳**：以 `md_stage_rules(stage="combat")` 7 张硬数表 + `preflight` 为准，禁分页通读 75 KB《战斗协议》（冷门才 `md_inspect_entry(refId, offset?, limit?)` 精查）。

## 先定位、再读原件与安全红线

- 查协议用 `md_stage_rules`（`free / appearance / voices / formal_entry / combat`）；续稿先 `md_dossier_list` 再 `md_dossier_context`。
- **8 类 `[命定织谱·...]` 锚点（角色/条目/事件/战报/构筑/主控/扩展/编年）或本机 URL 直接定位续改**：
  - `dossier`(+`branch`)→`md_dossier_context`；`sourceRef`→`md_inspect_entry`/`md_dossier_list`；`event`→`md_dossier_context`/`md_inspect_entry`；`sheet`→`md_battle_report(action="tactics_trace")` 或 `read`；
  - `protagonist`→`md_protagonist(action="open")`；`save`→`md_protagonist(action="open_tavern_save")`；`draft`→`md_workshop_pack(action="draft_get")`；`packId`→`md_workshop_pack(action="installed_get")`；`view=era-legacy`(+`id`)→`md_era_legacy(action="get")` 或 `catalog`。
- 原件用 `md_search_knowledge` → `md_inspect_entry(refId, limit?)`；历史用 `md_search_history` → `md_inspect_history`；涉文风/试戏才查相关角色与预设。
- **原版 SillyTavern 一等公民（兼顾 TauriTavern）**：`config` 目录 `sources.toml` 填 `live_data_root` 自动发现官卡、世界书、`settings.json`、预设、`chats` 与头像（`py -3 -X utf8 -m tools.tavern_setup --help`），兼容单书合装，绝不假定某书必存在。战斗以官书为底，《更复杂与全面的战斗协议》接管同名段，解绑回官书；按标题/正文定位，UID 核验。
- **五条安全红线**：① 酒馆原件全程只读（官书/扩展书/DLC/角色卡/存档/预设严禁写入）；② 受保护 OC 保留工坊防误删与打补丁确认保护（不拦本地草稿绑定、删废稿、豁免与灵感）；③ **严禁修改命定织谱源码**、来源配置与 `SKILL.md` / `references/*.md`；④ 第三方 EJS 严禁执行，一律静态解析；⑤ 严禁索要明文 API Key。
- 西幻语汇，扩展聚焦纯世界书与协议。**实战推演双真路与禁静默绕路**：① 常规酒馆推演由助手通读双方全部中文设定做 100% 满机制主持（精确骰点调 `md_battle_report(action="roll_dice")`）；② 百局统计/试金石对照在当前沙箱工作区写零依赖标准库 Python 脚本完整实现（禁找本机目录），均以 `md_open_page(battleReport=...)` 落盘展板。遇沙箱拒访、工具受阻或设定不足须如实报告，**禁静默绕路**或残缺凑合。

## 八类口语怎么接

| 玩家常说 | 第一步 | 建不建档 |
|---|---|---|
| 「这个设定哪来的」「以前在哪提过」 | 设定 `md_search_knowledge`，旧决定 `md_search_history` | 查证直答 |
| 「新建角色」「加一段」「拿官书的她改」 | 先 `md_dossier_list`；新角当轮 `md_dossier_open`；现装角 `md_inspect_entry` | 改现装角用 `open_from_source(fromSourceRef)` 继承并冻结原版为根节点 |
| 「演一下」「用这版试试」 | `md_rehearsal(action="agent_context")` 读角色、场景与文风 | 回填试戏记录，采用再写角色语料 |
| 「这招合规吗」「两套构筑摆一起」 | `md_stage_rules(stage="combat")`，再审阅/`md_lineage(action="compare")`/满机制战报 | 即查即答，定稿记版 |
| 「整理当前主控」「起个开局」 | `md_protagonist(action="list")` / `tavern_saves`，`list_opening_archive` | 现玩主角先 `adopt_tavern_save(saveId)`；模组可直存 |
| 「做成事件」「这里卡在哪」 | `md_dossier_list(action="events")` 或 `md_consistency_playtest(action="playtest/catalog")` | 核查只读；改现装事件用 `open_from_source(fromSourceRef)` |
| 「装进酒馆」「整理投稿」「改第三方 DLC / 接更新」 | `md_workshop_pack(action="draft_list")` / `installed_list` / `submission_draft_list`（投稿先 `submission_tag_spec`）；更新走 `update_check / update_diff / update_resolve / update_export_overlay / update_export_compat / update_adopt_manual`（`/?view=workshop&tab=updates`） | 扩展续稿；投稿 `01 基本资料 + 02 分类与标签`（封面≤5）；第三方推 A/B 双轨，旧手改先收编 |
| 「几个时代以后」「接上代故事」 | `md_era_legacy(action="catalog")` 找来源，`extract` 预览 | 预览零落盘，立项再 `save` |

名录/事件/关系网走 `md_dossier_list(action="tavern_characters"|"events"|"character_relations")`。沿用返回 ID、校验值、修订号与稳定 `operationId`，冲突先重读。

- **角色档案**（`人物设定/战斗构筑/原始条目/版本与演化`）：`md_dossier_record` 修订（优先 `data.edits`）、构筑、改名、模板、`fork` 与 `rollback`（切指针不生假版）；**版本树铁律**：一轮一版，`dryRun: true` 预检、`amend: true` 同轮覆盖、否决重来或平行多案传 `parentVersionId` 开兄弟分支、`guardrails` 原地零增版。回执含 `preflight`/`completeness`/`syncReminders`（`formal_markdown` 与 `structured_draft` 过期须同轮刷新）。演化/双角/灵感 `md_lineage`；精简 `md_condensed_arrangement`；试金石 `md_tier_benchmark`；战报掷骰 `md_battle_report`。
- **事件档案、扩展工坊与工坊工具**：`md_event_graph` 拓扑，`md_ejs_draft` 体检/补丁；`md_lorebook_sim` 仿真、`md_reading_arrangement` 阅读版、`md_audit_and_export` 导出及 `md_workshop_pack` A/B 双轨更新收编。顶栏配对手机随身阅读。

## 个人长期偏好、创作准则与避雷池

- 跨作品口味/大定稿低频归纳：`md_preferences(action="list_inbox")` 查重，`upsert_inbox`/`delete_inbox` 维护，`set_inbox_enabled` 控开关（偏好准则全 MCP 注入）。
- 优先级：**单项目豁免 > 个人长期偏好池 > 内置准则**（`ruleId` 取自 `md_stage_rules`/`md_preferences(action="view")`/回执）：
  - 准则放宽：`md_preferences(action="save_override", dossierId, ruleId, reason, confirmed=true, userQuote)`（现装传 `sourceRef`/`src_*`，撤销 `reason=""`）；
  - 现装豁免：`md_preferences(action="source_exception", sourceRef, ruleId, exceptionAction="add"|"remove", scope?, topic?, saveId?, reason?, confirmed=true, userQuote)`。

## 交付前四步尾检

1. **对稿**：核对对象、方向、版本与校验值。
2. **核销**：核对越界/提醒/豁免/只读结论、回执与导出。
3. **指路（右栏切焦）**：返 `viewURL` 或调 `md_open_page` 直达。**25 工具仅 `md_open_page` 会触发右栏切焦——每轮落盘只调用 1 次指向最终目标**。
   - 16 项 `pageView`：`characters / build / build_compare / report / events / protagonist / benchmark / era_legacy / expansions / lineage / preferences / workshop / lorebook_sim / playtest / consistency / expansion_matrix`；
   - 深链：角色 `dossierId`+`tab`/`sourceRef`；扩展 `expansions`+`draftId`/`packId`/`uid`/`tab`；主控 `protagonistId`+`protagonistTab`/`saveId`；事件 `events`+`dossierId`/`sourceRef`；双角 `left`/`right`；战报 `reportKey`+`caseId`/`round`；试金石 `tier`；编年 `chronicleId`；原文 `refId`；试戏 `rehearsal`；展板 `buildBoard`/`battleReport`。
4. **报结果**：一句话交代改动与直达入口。

## 按任务读对应分册

- [角色与谱系](references/characters-and-lineage.md) 角色、五维动机性格码、语料、修订、试戏、双角对比、母题与灵感抽屉。
- [战斗与战报](references/combat-and-reports.md) v1.3.50（1D/2D）护栏、硬数表、精简速览、实战双真路与掷骰、1–6 阶试金石图鉴。
- [主控档案](references/protagonist.md) 在玩存档热强化、新开局、通用模组、同行伙伴、风闻决策与成长。
- [事件与扩展](references/events-and-expansions.md) 事件链、干跑、扩展增量编辑、覆写与 MVU、编年。
- [工坊与仿真](references/workshop-and-lorebook-sim.md) Token 仿真、巡检、阅读版、体检、A/B 更新收编、投稿与手机阅览。
