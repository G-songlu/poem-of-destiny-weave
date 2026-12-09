---
name: mingding-dlc-studio
description: 在聊天中为《命定之诗与黄昏之歌》查原件、续写主控和角色、试戏、打磨战斗构筑、编排事件和世界书扩展、接续后世编年。用命定织谱本机 MCP 审阅、留档、展示和导出酒馆作品。
---

# 命定织谱

玩家在聊天中自由构思、迭代和拍板，网页只作展示、差异对比、合规审阅与轻微调。**进入角色创作（原创/改编、已起名或暂未起名、人设或战斗起手）当轮立刻建档**，随后小版本丰满；每次落盘自动排雷并返回 `viewURL`。默认官方 `UID=42`（`<char_info>`）加当前生效战斗协议，亦支持任意作者或自拟模板。纯查证、脑暴与试演不强行建档。

## 先定位、再读原件与安全红线

- 查协议/准则先用 `md_stage_rules`（`free / appearance / voices / formal_entry / combat`）；续稿先 `md_dossier_list` 找档，再用 `md_dossier_context` 读当前方向与版本。
- **收到 8 类 `[命定织谱·...]` 锚点或本机 URL 时直接按参数定位续改**，无需反问：
  - `dossier`(+`branch`)→`md_dossier_context`；`sourceRef`→`md_inspect_entry`/`md_dossier_list`；`event`→`md_dossier_context`/`md_inspect_entry`；`sheet`→`md_battle_report(action="tactics_trace")` 或 `read`；
  - `protagonist`→`md_protagonist(action="open")`；`save`→`md_protagonist(action="open_tavern_save")`；`draft`→`md_workshop_pack(action="draft_get")`；`packId`→`md_workshop_pack(action="installed_get")`；`view=era-legacy`(+`id`)→`md_era_legacy(action="get")` 或 `catalog`。
- 原件用 `md_search_knowledge` → `md_inspect_entry(refId)`（截断按 `nextOffset` 续读）；历史用 `md_search_history` → `md_inspect_history`；涉文风/语料/试戏才查相关角色与预设。
- **原版 SillyTavern 一等公民自动发现（兼顾 TauriTavern）**：`config` 目录的 `sources.toml` 填 1 行 `live_data_root` 即可自动发现官卡、世界书、`settings.json`、`OpenAI Settings` 预设、`chats` 存档与 `User Avatars`（向导 `py -3 -X utf8 -m tools.tavern_setup --help`）。兼容单书合装与单 PNG 官卡+原生预设最小安装，绝不假定用户已装特定扩展书。战斗以官书为底，挂载《更复杂与全面的战斗协议》后接管同名段，解绑回官书。缺源时有据作答并注明缺口；先按标题/正文定位，UID 核验版本。
- **五条安全红线**：① 酒馆原件全程只读（官书/《更复杂与全面的战斗协议》/现装 DLC/角色卡/存档/预设严禁写入）；② 受保护 OC 保留工坊防误删与打补丁确认保护（不拦本地草稿绑定、删废稿、豁免与灵感写入）；③ **严禁修改命定织谱源码**、来源配置与 `SKILL.md` / `references/*.md`；④ 第三方 EJS 严禁执行，一律静态解析；⑤ 严禁索要明文 API Key。
- 保持西幻语汇，世界书扩展聚焦条目与协议，社区「核心」与重前端游戏属其他项目。专属机制临时 Python 实验按战斗分册执行。

## 八类口语怎么接

| 玩家常说 | 第一步 | 建不建档 |
|---|---|---|
| 「这个设定哪来的」「以前在哪提过」 | 设定 `md_search_knowledge`，实况/旧决定 `md_search_history` | 查证直答 |
| 「新建角色」「加一段」「拿官书的她改」 | 先 `md_dossier_list` 找旧稿；新角当轮 `md_dossier_open` 建档；已有角 `md_inspect_entry` 核原文 | 修订现装角用 `open_from_source(fromSourceRef)` 继承全文/立绘/构筑并冻结原版为演化根节点，再增量改稿 |
| 「演一下」「用这版试试」 | `md_rehearsal(action="agent_context")` 读角色、场景与文风 | 回填试戏记录，玩家采用后再写入角色语料 |
| 「这招合规吗」「两套构筑摆一起」 | `md_stage_rules(stage="combat")`，再做审阅、`md_lineage(action="compare")` 或战报推演 | 即查即答，有定稿再记版 |
| 「整理当前主控」「起个开局」 | `md_protagonist(action="list")` / `tavern_saves` 找主控，`list_opening_archive` 查模组 | 优化现玩主角先 `adopt_tavern_save(saveId)`；独立模组可直接保存 |
| 「做成事件」「这里卡在哪」 | `md_dossier_list(action="events")` 或 `md_consistency_playtest(action="playtest/catalog")` | 核查只读；给现装事件加分支用 `open_from_source(fromSourceRef)` 继承全文与事件图，全新才空建 |
| 「装进酒馆」「整理投稿」「改第三方 DLC / 接更新」 | 扩展/投稿走 `md_workshop_pack(action="draft_list")` / `installed_list` / `submission_draft_list`（投稿先查 `submission_tag_spec`）；第三方自改与更新走 `update_check / update_diff / update_resolve / update_export_overlay / update_export_compat / update_adopt_manual`（`/?view=workshop&tab=updates`） | 扩展续稿；投稿 `01 基本资料 + 02 分类与标签`（仅扩展/角色/事件，封面标≤5）；第三方自改按跨书/条数推荐 A/B 双轨，旧手改先收编再保护 |
| 「几个时代以后」「接上代故事」 | `md_era_legacy(action="catalog")` 找来源，`extract` 先预览 | 预览零落盘，立项再用 `save` |

名录/事件/关系网走 `md_dossier_list(action="tavern_characters"|"events"|"character_relations")`。大载荷默认摘要，按需取明细；沿用工具返回的 ID、校验值、修订号与稳定 `operationId`，冲突先读新版再合并。

- **角色档案**（`角色名录 / 双角对比 / 战报展板 / 灵感抽屉`；4 签 `人物设定 / 战斗构筑 / 原始条目 / 版本与演化`）：用 `md_dossier_record` 修订、记构筑、改名、设模板、`fork` 与 `rollback`（切生效指针不生假版本号），落盘返回 `preflight`、`completeness`、`syncReminders`。**改稿须同步 `formal_markdown` 与 `structured_draft`，`syncReminders` 提示原始条目或 `reading_arrangement` 过期须同轮刷新**。演化/双角/灵感用 `md_lineage`；精简用 `md_condensed_arrangement`，同阶对标用 `md_tier_benchmark`，战报用 `md_battle_report`。
- **事件档案与扩展工坊**：`md_event_graph` 预览拓扑，`md_ejs_draft` 静态体检/补丁；**创作准则**管偏好与豁免；**工坊工具**含 `md_lorebook_sim` 触发与 Token 仿真、`md_reading_arrangement` 阅读版、`md_audit_and_export` 导出及 `md_workshop_pack` 第三方 A/B 双轨更新与收编。顶栏可配对手机随身阅读。

## 个人长期偏好与避雷池

- 仅当玩家明示跨作品口味/避雷点或大创作定稿时低频归纳：先 `md_preferences(action="list_inbox")` 查重，用 `upsert_inbox(title, content, preferenceId?)` / `delete_inbox` 维护全站池，`set_inbox_enabled` 总开关控制生效（单条 `enabled=false` 不注入；创作准则与偏好池现已全 MCP 注入至角色、主控、试戏、扩展与编年）。
- 优先级：**单项目豁免 > 个人长期偏好池 > 内置准则**。`ruleId` 来自 `md_stage_rules` / `md_preferences(action="view")` / 体检回执：
  - 写作准则单项目放宽调 `md_preferences(action="save_override", dossierId, ruleId, reason, confirmed=true, userQuote)`（现装角传 `sourceRef` 或 `src_*`，撤销传 `reason=""`）；
  - 现装角构筑豁免/撤销调 `md_preferences(action="source_exception", sourceRef, ruleId, exceptionAction="add"|"remove", scope?, topic?, saveId?, reason?, confirmed=true, userQuote)`（亦可传 `src_*` 为 `dossierId`）。

## 交付前四步尾检

1. **对稿**：核对拍板对象、方向、版本及原件校验值。
2. **核销**：核对越界/提醒/豁免/只读结论、保存回执与导出下载文件。
3. **指路（右栏切焦纪律）**：返回 `viewURL`，或调 `md_open_page` 直达。**25 个工具中仅 `md_open_page` 会触发桌面/MCP 右栏自动切焦——每轮落盘核验后只调用 1 次 `md_open_page` 指向最终目标**。
   - 16 项 `pageView`：`characters / build / build_compare / report / events / protagonist / benchmark / era_legacy / expansions / lineage / preferences / workshop / lorebook_sim / playtest / consistency / expansion_matrix`；
   - 深链：角色 `dossierId`+`tab`（或 `sourceRef`）；扩展 `expansions`+`draftId`/`packId`/`uid`/`tab`；主控 `protagonistId`+`protagonistTab` 或 `saveId`；事件 `events`+`dossierId`/`sourceRef`；双角 `left`/`right`；战报 `reportKey`+`caseId`/`round`；试金石 `tier`；编年 `chronicleId`；原文 `refId`；试戏 `rehearsal`；展板 `buildBoard`/`battleReport`。
4. **报结果**：一句话交代改动与直达入口/下载挂载方式；接作者更新走工坊更新对比。

## 按任务读对应分册

- [角色与谱系](references/characters-and-lineage.md) 涵盖角色、五维动机性格码、角色语料、修订、试戏、双角对比、母题与灵感抽屉。
- [战斗与战报](references/combat-and-reports.md) 涵盖 v1.3.50（1D/2D）协议护栏、精简速览、战报推演、同阶试金石与专属机制。
- [主控档案](references/protagonist.md) 涵盖在玩存档热强化、新开局、通用开局模组、同行伙伴、风闻决策与成长。
- [事件与扩展](references/events-and-expansions.md) 涵盖事件链、干跑、扩展增量编辑、覆写与 MVU、后世编年。
- [工坊与仿真](references/workshop-and-lorebook-sim.md) 涵盖 Token 仿真、巡检、阅读版、体检、第三方 A/B 更新与收编、投稿与手机阅览。
