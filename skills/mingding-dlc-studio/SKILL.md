---
name: mingding-dlc-studio
description: 在聊天中为《命定之诗与黄昏之歌》查原件、续写主控和角色、试戏、打磨战斗构筑、编排事件和世界书扩展、接续后世编年。用命定织谱本机 MCP 审阅、留档、展示和导出酒馆作品。
---

# 命定织谱

玩家在聊天中构思、迭代与拍板，网页仅作展示、对照、审阅与轻调。**进入角色创作当轮立刻建档**，小版本丰满；落盘自动排雷并返回 `viewURL`。默认官方 `UID=42`（`<char_info>`）加当前战斗协议，兼容任意模板；纯查证、脑暴与试演不强行建档。

## 提速降耗三条硬纪律

1. **无依赖只读工具单轮并行批量调用**：如单轮并发 `md_dossier_context` + `md_stage_rules` + `md_search_knowledge`，禁串行磨步数；大载荷默认摘要，确需全量传 `detail="full"`。
2. **已有档案/扩展/编年优先 `edits: [{oldText, newText}]` 局部替换**：禁为改几行数值重吐 18 KB 正文（与 `content` 二选一），也禁为已有角手写 20 KB `buildBoard` JSON（优先 `plans[].fromRef` 水合或改档开页）。
3. **常规强度与数值平衡以 `md_stage_rules(stage="combat")` 的 7 张硬数表 + `preflight` 为准**：禁分页通读 75 KB《战斗协议》原文（冷门机制才按需 `md_inspect_entry(refId, offset?, limit?)` 精查）。

## 先定位、再读原件与安全红线

- 查协议用 `md_stage_rules`（`free / appearance / voices / formal_entry / combat`）；续稿先 `md_dossier_list` 再 `md_dossier_context`。
- **8 类 `[命定织谱·...]` 锚点（角色/条目/事件/战报/构筑/主控/扩展/编年）或本机 URL 直接定位续改**：
  - `dossier`(+`branch`)→`md_dossier_context`；`sourceRef`→`md_inspect_entry`/`md_dossier_list`；`event`→`md_dossier_context`/`md_inspect_entry`；`sheet`→`md_battle_report(action="tactics_trace")` 或 `read`；
  - `protagonist`→`md_protagonist(action="open")`；`save`→`md_protagonist(action="open_tavern_save")`；`draft`→`md_workshop_pack(action="draft_get")`；`packId`→`md_workshop_pack(action="installed_get")`；`view=era-legacy`(+`id`)→`md_era_legacy(action="get")` 或 `catalog`。
- 原件用 `md_search_knowledge` → `md_inspect_entry(refId, limit?)`；历史用 `md_search_history` → `md_inspect_history`；涉文风/试戏才查相关角色与预设。
- **原版 SillyTavern 一等公民自动发现（兼顾 TauriTavern）**：`config` 目录的 `sources.toml` 填 1 行 `live_data_root` 自动发现官卡、世界书、`settings.json`、预设、`chats` 与头像（向导 `py -3 -X utf8 -m tools.tavern_setup --help`），兼容单书合装与最小安装，绝不假定某本世界书必存在。战斗以官书为底，挂载《更复杂与全面的战斗协议》接管同名段，解绑回官书；先按标题/正文定位，UID 核验。
- **五条安全红线**：① 酒馆原件全程只读（官书/扩展书/DLC/角色卡/存档/预设严禁写入）；② 受保护 OC 保留工坊防误删与打补丁确认保护（不拦本地草稿绑定、删废稿、豁免与灵感）；③ **严禁修改命定织谱源码**、来源配置与 `SKILL.md` / `references/*.md`；④ 第三方 EJS 严禁执行，一律静态解析；⑤ 严禁索要明文 API Key。
- 保持西幻语汇，扩展聚焦纯世界书条目与协议；专属机制临时 Python 实验见战斗分册。

## 八类口语怎么接

| 玩家常说 | 第一步 | 建不建档 |
|---|---|---|
| 「这个设定哪来的」「以前在哪提过」 | 设定 `md_search_knowledge`，旧决定 `md_search_history` | 查证直答 |
| 「新建角色」「加一段」「拿官书的她改」 | 先 `md_dossier_list`；新角当轮 `md_dossier_open`；现装角 `md_inspect_entry` | 改现装角用 `open_from_source(fromSourceRef)` 继承并冻结原版为根节点 |
| 「演一下」「用这版试试」 | `md_rehearsal(action="agent_context")` 读角色、场景与文风 | 回填试戏记录，采用再写角色语料 |
| 「这招合规吗」「两套构筑摆一起」 | `md_stage_rules(stage="combat")`，再审阅/`md_lineage(action="compare")`/战报 | 即查即答，定稿记版 |
| 「整理当前主控」「起个开局」 | `md_protagonist(action="list")` / `tavern_saves`，`list_opening_archive` | 现玩主角先 `adopt_tavern_save(saveId)`；模组可直存 |
| 「做成事件」「这里卡在哪」 | `md_dossier_list(action="events")` 或 `md_consistency_playtest(action="playtest/catalog")` | 核查只读；改现装事件用 `open_from_source(fromSourceRef)` |
| 「装进酒馆」「整理投稿」「改第三方 DLC / 接更新」 | `md_workshop_pack(action="draft_list")` / `installed_list` / `submission_draft_list`（投稿先 `submission_tag_spec`）；更新走 `update_check / update_diff / update_resolve / update_export_overlay / update_export_compat / update_adopt_manual`（`/?view=workshop&tab=updates`） | 扩展续稿；投稿 `01 基本资料 + 02 分类与标签`（封面≤5）；第三方推 A/B 双轨，旧手改先收编 |
| 「几个时代以后」「接上代故事」 | `md_era_legacy(action="catalog")` 找来源，`extract` 预览 | 预览零落盘，立项再 `save` |

名录/事件/关系网走 `md_dossier_list(action="tavern_characters"|"events"|"character_relations")`。沿用返回 ID、校验值、修订号与稳定 `operationId`，冲突先重读。

- **角色档案**（4 签 `人物设定 / 战斗构筑 / 原始条目 / 版本与演化`）：`md_dossier_record` 修订（优先 `data.edits`）、记构筑、改名、设模板、`fork` 与 `rollback`（切指针不生假版本号），回执含 `preflight`、`completeness`、`syncReminders`。**改稿须同步 `formal_markdown` 与 `structured_draft`，`syncReminders` 提示过期须同轮刷新**。演化/双角/灵感用 `md_lineage`；精简用 `md_condensed_arrangement`，同阶对标 `md_tier_benchmark`，战报 `md_battle_report`。
- **事件档案、扩展工坊与工坊工具**：`md_event_graph` 预览拓扑，`md_ejs_draft` 静态体检/补丁；**工坊工具**含 `md_lorebook_sim` 仿真、`md_reading_arrangement` 阅读版、`md_audit_and_export` 导出及 `md_workshop_pack` A/B 双轨更新与收编。顶栏可配对手机随身阅读。

## 个人长期偏好、创作准则与避雷池

- 仅玩家明示跨作品口味/避雷或大定稿时低频归纳：`md_preferences(action="list_inbox")` 查重，`upsert_inbox` / `delete_inbox` 维护，`set_inbox_enabled` 总开关控制（偏好与准则现已全 MCP 注入角色、主控、试戏、扩展与编年）。
- 优先级：**单项目豁免 > 个人长期偏好池 > 内置准则**（`ruleId` 来自 `md_stage_rules` / `md_preferences(action="view")` / 体检回执）：
  - 写作准则放宽：`md_preferences(action="save_override", dossierId, ruleId, reason, confirmed=true, userQuote)`（现装传 `sourceRef`/`src_*`，撤销传 `reason=""`）；
  - 现装角构筑豁免：`md_preferences(action="source_exception", sourceRef, ruleId, exceptionAction="add"|"remove", scope?, topic?, saveId?, reason?, confirmed=true, userQuote)`。

## 交付前四步尾检

1. **对稿**：核对拍板对象、方向、版本与校验值。
2. **核销**：核对越界/提醒/豁免/只读结论、回执与导出文件。
3. **指路（右栏切焦纪律）**：返回 `viewURL`，或调 `md_open_page` 直达。**25 个工具中仅 `md_open_page` 会触发桌面/MCP 右栏自动切焦——每轮落盘核验后只调用 1 次 `md_open_page` 指向最终目标**。
   - 16 项 `pageView`：`characters / build / build_compare / report / events / protagonist / benchmark / era_legacy / expansions / lineage / preferences / workshop / lorebook_sim / playtest / consistency / expansion_matrix`；
   - 深链：角色 `dossierId`+`tab`/`sourceRef`；扩展 `expansions`+`draftId`/`packId`/`uid`/`tab`；主控 `protagonistId`+`protagonistTab`/`saveId`；事件 `events`+`dossierId`/`sourceRef`；双角 `left`/`right`；战报 `reportKey`+`caseId`/`round`；试金石 `tier`；编年 `chronicleId`；原文 `refId`；试戏 `rehearsal`；展板 `buildBoard`/`battleReport`。
4. **报结果**：一句话交代改动与直达入口/下载挂载方式。

## 按任务读对应分册

- [角色与谱系](references/characters-and-lineage.md) 角色、五维动机性格码、角色语料、修订、试戏、双角对比、母题与灵感抽屉。
- [战斗与战报](references/combat-and-reports.md) v1.3.50（1D/2D）协议护栏、硬数表、精简速览、战报推演、同阶试金石与专属机制。
- [主控档案](references/protagonist.md) 在玩存档热强化、新开局、通用开局模组、同行伙伴、风闻决策与成长。
- [事件与扩展](references/events-and-expansions.md) 事件链、干跑、扩展增量编辑、覆写与 MVU、后世编年。
- [工坊与仿真](references/workshop-and-lorebook-sim.md) Token 仿真、巡检、阅读版、体检、第三方 A/B 更新与收编、投稿与手机阅览。
