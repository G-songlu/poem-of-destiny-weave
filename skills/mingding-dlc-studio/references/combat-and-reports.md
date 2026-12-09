# 战斗构筑、精简阅览整理与 v1.3.50 实战推演

本分册用于：角色战斗构筑共创、协议合规与保魂改法、构筑「精简阅览」整理、《更复杂与全面的战斗协议》v1.3.50（内置 1.8.0，1D/2D 双模）满机制实战推演与战报回放、纯算术精确掷骰及 1–6 阶试金石只读图鉴对照。

> **节级目录与行号速查**（按需局部读册）：一、护栏卡、硬数表、v1.3.50 新规与 `buildBoard`（`L7-L32`）｜二、构筑「精简速览」增量整理（`L33-L44`）｜三、实战推演双真路、禁静默绕路与 `md_battle_report`（`L45-L72`）｜四、1–6 阶试金石只读图鉴与考法（`L73-L102`）。

## 一、先读护栏卡、v1.3.50 新规与实体面板先行

- **查基线、7 张核心硬数表与护栏卡（含纯官方安装兼容）。** 用 `md_stage_rules(stage="combat", dossierId?)` 一次读取当前规则与 7 张核心硬数表（`tier_qualities / tier_levels / distance_layers / character_generation / resource_multipliers / hard_caps / ascension_tiers`），常规强度校核直接以硬数表 + `preflight` 为准，**严禁分页通读 75 KB《战斗协议》原文**（仅遇冷门机制再按需 `md_inspect_entry(refId, limit?)` 精查）；有本地档可同轮并行调 `md_dossier_context(dossierId)` 核对 `combat_guardrail_card` 与项目例外。纯官方安装（未挂载扩展战斗协议）自动按官书《角色生成》《战斗协议》《核心数值表》（`uid=42/45/49/50`）法则消耗/DC/标签与 `uid=45` 命中口径执行预检、样板与推演，不强套扩展战斗协议距离/射程修正；已挂载《更复杂与全面的战斗协议》时按条目标题动态核对实际启用的扩展细则与覆盖条；兼容单书合装。玩家与 NPC 权能各按对应协议核对。
- **《更复杂与全面的战斗协议（多行动版）》v1.3.50 / 1.8.0 关键细则**：
  - **1D / 2D 双模切换与三层判定**：由开关条目 `[开关][二维战场坐标]` 与变量共同决定，优先级依次为：① 局部/全局变量 `战斗坐标维度`（或 `localStorage` 偏好）显式指定 → ② 世界书 `[开关][二维战场坐标]` 启用状态 → ③ 默认 1D 一维轴。
  - **二维战场几何与节奏**：坐标 `位置(X, Y)`、战场边界 `坐标范围: [X1~X2, Y1~Y2]`、四主向 `面向东(+X)/西(-X)/南(-Y)/北(+Y)`；站位距离采用欧氏上取整 `ceil(sqrt(ΔX²+ΔY²))`（使 `(D-1)² < S ≤ D²`，`S = ΔX²+ΔY²`）；`移动` 仅正交 1 格（`S ≤ 1`），`疾跑` 放宽至 `S ≤ 4`（含斜向 1 格与正交 2 格）；2D 范围形状（圆 `D≤R` / 环 `1≤D≤R` / 扇 / 锥 / 线）按前向投影与侧向偏移判定；支持 1–2 处二维局部地形区 `[X1~X2, Y1~Y2]` 与持续区域 `覆盖区域(中心(Xc, Yc), R=[R], [形状/朝向])`；取消旧版第三阶段预声明 `{范围参考}`。
  - **`[奇袭]`、失能与处决**：持有 `[奇袭]` 获得先手 `+16`、首攻命中独立 `+10`，首攻后暴露（未暴露前敌方不锁定面向）；失能目标保底勉强命中（倍率 `0.8`），处决保底平暴击（倍率 `1.3`）。
  - **`[铭文规则]`**：仅限传说 / 神话 / 唯一品质装备，位于装备标签末尾 `[铭文: 拉丁短句]`，4–12 词纯古典拉丁碑铭体（禁附译文/注释或现代英语，严禁照抄示例）。
  - **`[战阵]`、多目标斜杠、先手修正与无消耗子效果**：`[战阵]` 集群技能须标明 `战阵需求`（最低人数 普12 / 优10 / 稀8 / 史7 / 传6 / 神3）与 `每人额外威力`（不可与主体威力混算）；多独立目标按首次出现顺序以斜杠列项 `[单体/范围: ...]` 与 `[有效距离: 层次A(X)/层次B(Y)]`；不占主体行动槽的独立无消耗效果须在效果内标注 `[消耗: 无]`；微弱要素及以上强度词条可带 `本技能先手+X` 先手修正。
  - **五维动机性格码**：按《角色辅助指导》采用 `[关系-情绪-行动-冲突-意义]-[稳定性]`（如 `RcEuApCpPf-Sk`：关系 `Rc/Rr/Rh/Rf`、情绪 `Eu/Ed/Et/Ep`、行动 `Ap/Ac/Ai/Aw`、冲突 `Cp/Cr/Ct/Cm`、意义 `Pf/Pw/Pv/Ps`、稳定性 `Sk/Sm/Sf`；无自我意识存在不取码）。
- **记录玩法锚点与破例豁免**：把玩家拍板要保留的核心玩法用 3～5 句写入 `design_anchors`。玩家明确准许破例时，本地草稿通过 `md_dossier_record(action="guardrails", dossierId, expectedRevision, operationId, userQuote?, data={design_anchors?, accepted_exceptions: [{rule_id, topic, reason, user_quote, scope}]})`（或随 `revise` / `combat`）提交——兼容顶层 `userQuote`、驼峰/蛇形键并可自动复用已有 `accepted_exceptions[].user_quote`，只提交需改动的那份清单；酒馆现装角色单项豁免/撤销调 `md_preferences(action="source_exception", sourceRef, ruleId, exceptionAction="add"|"remove", scope, topic?, saveId?, reason?, confirmed=true, userQuote)`。
- **实体面板先行（`md_open_page(buildBoard=...)`，优先 `fromRef` 水合免手写 20 KB JSON）**：
  - 已有档案务必附 `dossierId` 与 `branchId`，以启用档案内的锚点与例外；归属明确时填 `characterName` 或 `sourceRef`；
  - **`plans[].fromRef` 水合（强烈推荐）**：基于已有本地档案或现装角色微调/对比方案时，严禁手写整套 20 KB 技能与面板 JSON！在方案内填 `fromRef: {dossierId, branchId?, versionId?}` 或 `fromRef: {sourceRef}`（也支持简写字符串 `"dossier:dos_xxx:main"` / `"primary_dlc:uid:1001"`），引擎自动加载基准完整构筑，只需叠加本次有改动的少量字段（如 `name`、`purpose`、`benefit`、`tradeoff`、`reviewNotes` 或变更的 `attributes`/`skills`）；
  - 标题只留作品或版本名，用途放在 `badge: {label, icon}`（`label` 1～20 字；`icon` 枚举：`history`、`skill`、`compare`、`panel`、`battle`、`book`、`branch`、`spark`）；
  - 核心结构：`{title, badge?, characterName?, sourceRef?, lifeTier?, strictCover?, evolutionSummary?, plans:[{name, fromRef?, purpose, reviewNotes?, attributes?, resources?, statuses?, equipment?, items?, assets?, battleStyle?, skills:[{name, replaces?, quality, type, power, costText, tags:[文字], effects:[{name, text}], purpose}], ascensions:[{name, kind:'要素'|'权能'|'法则'|'神位'|'神国', type?, description, costText}], diagram?}]}`（兼容 `laws`）；
  - **开放共创**：传 `coCreate: true` 与 2～6 案，每案用 `purpose`（及可选 `benefit` / `tradeoff` / `reviewNotes`）写清用途、收益与代价（兼容旧 `choice: true` 三案带 `benefit` / `tradeoff`）；
  - **多版演进与结构化高亮**：推送多版演进时主动提炼顶层 `evolutionSummary` 及每版 `reviewNotes`（文字或 `{topic, summary, highlights?}` 列表），把关键数值增减、胜率/回合变化与短结论提炼进 `highlights`（0～6 条，每条 1～48 字纯文本），正文 `summary` 专注自然叙述；
  - **改名配对**：同一技能跨版本改名时，在新版技能卡填 `replaces: "旧技能原名"`，右栏可同行对照前后两版；
  - **范围图**：有明确位置与目标时附 `diagram: {kind:'range', interval:[起点,终点], origin:{position, label}, targets, label?, domain?}`（坐标均为整数）。
- **`uid=42` 八项覆盖与保魂改法**：
  - 完整角色的 `uid=42` 八项覆盖默认仅作高阶 NPC 防偏科参考；仅当明确要求严格通用 NPC 校验时设 `strictCover: true`；特化角色的已核准例外记为 `CORE-COVER`；
  - 越界项在当轮修且保住原玩法（如直扣五维改为经对抗检定触发的易伤，绝对免疫改为同阶对抗占优、高阶可破），再推修正版读回 `compliance` 核对；
  - 玩家在聊天里自由混搭取用（如“第一案触发配第三案位移、重拟技能名”）时，直接组合实体卡重推核对 `compliance`，确认后用 `md_dossier_record(action="revise")` 入档并用 `md_dossier_context` 复核版本。
- **推送后指路**：一句话指出 **`角色档案 → 对应角色的「战斗构筑」页签`**（跨角对照则指 **`角色档案 → 双角对比`**）及具体变动面板或技能分区。

## 二、构筑「精简速览」逐条增量整理（`md_condensed_arrangement`）

收到「让助手整理精简版」或更新过期条目的委托时，全程走纯 MCP 工具流使用 `md_condensed_arrangement`（严禁拼本地 HTTP `GET` 地址）：

1. **先读完整原文并核对协议**。通过 `md_inspect_entry(refId)`（续读至 `truncated: false`）、`md_dossier_context(dossierId, branchId?)` 或 `md_protagonist(action="open", protagonistId)` 读齐目标构筑的全部技能、被动、持有与登神原文，对照当前生效战斗协议核对。
2. **查逐条状态与过期清单**：调用 `md_condensed_arrangement(action="status", targetKey=目标标识)`——世界书条目复用 `refId`（如 `primary_dlc:uid:2`），本地档案用 `dossier:dos_xxx:main`，主控用 `protagonist:pro_xxx`——取得逐条哈希表 `entryHashes`、逐条状态 `entryStatuses`（`"active"` / `"stale"`）及需更新条目清单 `staleEntries`。改 1 条只失效那 1 条，未改条目继续保持有效。
3. **精简铁律（去修辞、留全量结算骨架、结构化重排）**：
   - 用原卡名称作为 `entries` 的键，值填写非空 Markdown 字符串或 `{markdown: "..."}`；
   - 按 **触发时机/消耗 → 核心效果与数值峰值 → 限制、反制与例外（如冷却、驱散门槛、暂时失效）** 重排复杂长卡；
   - **严禁删减任何数值、峰值、条件、档位或例外**；本身已简短清晰的条目直接跳过保持原文。
4. **增量保存与核对**：调用 `md_condensed_arrangement(action="apply", targetKey, title?, entries, merge=true, arrangementRevision?)`（`merge=true` 为默认增量合并，只需提交新增或 `staleEntries` 中改动过的条目即可局部刷新并保留其余未改条目；全量覆盖时传 `merge=false`）。确认 `status: "active"` 后交付直达「战斗构筑」页签的链接；网页端支持顶部整页切换及每条右上角「看原文 / 看精简」原地切换。仅当玩家明确要清空精简整理时使用 `reset`。

## 三、v1.3.50（1D / 2D）实战推演双真路、禁静默绕路与标准战报（`md_battle_report` + `md_open_page`）

旧版残缺正则自动对战与自动对标已全面下线。所有实战推演与强度对照统一走以下**两条真路**，严守「**禁静默绕路**」硬纪律：

### 实战推演双真路与「禁静默绕路」硬纪律

1. **真路一 · 常规酒馆实战推演（助手 100% 满机制主持 + 精确掷骰）**：
   - 先用 `md_battle_report(action="tactics_actors", query?, limit?)` 筛选可演练角色（涵盖多书现装 `sourceRef` 如 `bound_worldbook:file:...` / `official_worldbook` / `char_archive_book` / `primary_dlc`，以及本地编辑档 `dossier:<dossierId>:<branchId>`）；用 `md_battle_report(action="tactics_actor", sourceRef?, dossierId?, branchId?, data={sourceRef?, form?, versionId?})` 核对单角形态与真实面板；并按需用 `md_inspect_entry` / `md_dossier_context` 通读双方全部中文设定、被动、装备、登神要素/权能/法则与当前生效战斗协议（纯官方安装遵循官书 `uid=45` 口径，已挂载扩展战斗协议则严格核对 1D/2D 与新规细则）。
   - 由助手在聊天内按 **100% 满机制**逐回合主持结算；需要精确随机骰点或可复现同骰运对照时，调用纯算术掷骰 `md_battle_report(action="roll_dice", data=...)`（**零正则解析**）：
     - **单组掷骰**：`data={count?, sides?, modifier?, seed?, label?}`（`count` 默认 `1`、范围 `1..200`；`sides` 默认 `20`、范围 `2..1000`；`modifier` 默认 `0`、范围 `-100000..100000`；传入整数 `seed` 使用可复现 `Random(seed)`，省略使用系统真随机）；
     - **批量掷骰**：`data={rolls: [{label?, count?, sides?, modifier?}], seed?}`（`rolls` 为 1～50 组非空列表，返回逐组明细 `notation / rolls / subtotal / total / min / max` 与 `grandTotal`）。
   - 推演完成后，将完整战报与逐回合记录通过 `md_open_page(battleReport=...)`（或手动战报路径 `md_battle_report(action="prepare"|"compare"|"preview"|"save"|"list"|"read", ...)` 与 `md_open_page(actionInfo=...)`）落盘并打开战报展板。
2. **真路二 · 百局统计与试金石对比（沙箱零依赖标准库 Python）**：
   - 需要 50/100/200 局胜率统计、机制触发率或与 1–6 阶试金石对手批量对撞时，助手**在自己当前沙箱工作区**编写**零外部依赖的标准库 Python 脚本**（仅用 `random`、`math`、`json`、`statistics` 等标准库；**严禁寻找本机创作台安装目录或导入创作台内部源码**），把参战双方的核心机制、触发条件、资源实扣与试金石面板完整手写进脚本运行统计；
   - 将脚本产出的汇总 KPI、胜率与代表战局按标准 `battleReport` 结构通过 `md_open_page(battleReport=...)` 推送至战报展板。
3. **「禁静默绕路」硬纪律**：遇到沙箱拒绝访问、工作区不可写、工具受阻或角色设定/协议信息不足时，**必须当场停下并如实向玩家报告具体阻塞点**，**严禁**私自静默改用残缺规则、删减核心机制或凭印象臆断数值凑合交付。

### 回看战报、标准积木与手动战报路径

- **回看与复核既有战报**：列出近期战报用 `md_battle_report(action="tactics_reports")`，查阅批量战报或代表局逐回合详情用 `md_battle_report(action="tactics_trace", reportId, round?, data={caseId?, round?})`（支持在顶层或 `data` 传 `round`），再调 `md_open_page(reportKey, caseId?, round?)` 打开同一战报（常规打开省略 `caseId` 与 `round`）。
- **自定义批量战报与扩展积木（`md_open_page(battleReport=...)`）**：
  - **战报短命名规范（建议 ≤ 20 字，重点前置不截断）**：统一采用 `<核心对象> vs <对手> · <演练主题>` 或 `<角色与版本> · <改动主题>`（如 `绯刃骑士 V1.2→V1.3 · 破甲连击对照`、`守夜小队 vs 霜冠古龙 · 龙形 MC=7 博弈`）；参战全员已在左栏展示，场次、对标定位与用途统一放 `badge:{label, icon}`，严禁把长括号全员名单或场次说明塞进主标题导致窄屏截断；
  - `simulation.blocks` 默认 `summary_compare`、`mechanism_kpis`、`round_replay`、`methodology`；`kpis` 选 2～6 项（版本对比填 `before/after/delta`）；补充观察加 `custom_notes` 与 `customNotes`（最多 8 条，`{topic, summary, highlights?}`）；
  - 额外图表放 `simulation.customBlocks`（最多 6 块）：通用柱图优先 `bar_compare` 动态 `binding`（`strategy_avg_rounds`、`strategy_win_rate`、`strategy_ko_rate`、`strategy_unresolved_rate`、`participant_max_hp`/`mp`/`sp`），特殊口径提交静态 `bar_compare`、`metric_grid` 或 `callout_note` 纯文本声明式数据；
  - 指定 `strategySides:{protagonist:[...], opponent:[...]}` 与 `pairedRolls: true`；代表局 `initial` 可附 `precombatInfo`（原生 `<action_info>` `{战前资源推演}`）；参战者尽量带 `sourceRef` 以便右栏弹技能卡。
- **回复口径与手动战报（支持本地编辑档 `dossierId` 与多书 `sourceRef`）**：聊天先答结论再给代表战局与决定性回合，报清角色/版本/开局/实扣数值与每案场次分母；主动区分条目原文、实算统计与待酒馆验证部分，单独核对自体中心、距离与范围费，无真日志不写触发。手动战报路径 `md_battle_report(action="prepare"|"compare"|"preview"|"save"|"list"|"read", ...)` 与 `md_open_page(actionInfo=...)` 中，`data.sources.characters` 既支持本地编辑档 `{dossierId, branchId?}`，也支持任意多书现装 `sourceRef`（`bound_worldbook:file:...`、`official_worldbook`、`char_archive_book`、`primary_dlc`）或旧 `{uid, source}`；纯官方安装下自动放宽无 `cw_project_version` 的协议版本校验。`preview` / `compare` / `read` 默认返回紧凑摘要，确需完整逐回合细节时传 `detail="full"` 或指定 `round`。
- **推送后指路**：一句话指出 **`角色档案 → 战报展板`** 的「对照总览」「逐回合回放」或「演练口径与来源」。

## 四、1–6 阶试金石只读图鉴（`md_tier_benchmark`）

### 查标尺与钉选体系参照

- **查 1–6 阶标准对手与本机参照**：先调 `md_tier_benchmark(action="roster", tier=实际阶位)` 获取同阶内置三把标准尺子、本机候选角色与已钉选体系参照的完整面板与 `sourceRef`；打开网页图鉴用 `md_open_page(pageView="benchmark", tier=实际阶位)`。
- **钉选 / 取消钉选体系参照**：钉选本机参照用 `md_tier_benchmark(action="pin", sourceRef, tier=参照实际阶位, label?, mechanismNote="经查证的核心机制摘要")`（摘要亦兼容传 `summary`），取消用 `md_tier_benchmark(action="unpin", sourceRef)`。
- **查阅历史对标战报**：用 `md_tier_benchmark(action="reports", tier?)` 看该阶已收录的对标战报；实际跑测与写回战报展板统一走第三节「实战推演双真路」+ `md_open_page(battleReport=...)`。

### 试金石考法参照（供双真路对照）

玩家可在「试金石图鉴」浏览 1–6 阶完整面板、钉选体系参照与维护核心机制摘要，在「战报展板」查阅推演报告与逐回合回放。

1. **先选尺子与角色原件。** 用稳定的 `sourceRef` 取受测角色，核对版本、实际五维、层级和形态。一至六阶各有三把同阶尺子：均势物理骑士检验物理攻防与常规循环；高压范围元素法师用智力施放远距离能量伤害，检验前三回合抗压与巨兽承受范围伤害代价；重防控场守卫靠重甲、控制、回复与护盾检验破防、解控与 25 回合续航。要比较护盾减伤、叠层反击与控场联动等体系差异，从「本机体系参照库」选择已钉选角色并核实原文。含协议越界项的钉选仅作高压参照，报告须注明来源与选用原因；跨阶对撞需同时报明两边实际层级。
2. **按定位分卷对照。** 视角色原设定选择对应考法；统计对抗时建议按同骰运/同种子安排 50、100 或 200 局对照：

   | 定位 | 跑法 | 优先看 |
   | --- | --- | --- |
   | `striker` 输出 / 战士 / 法师 | 同阶三靶 1v1 | 10 回合内终结率、平均回合、胜率与空蓝空体场次 |
   | `tank` 坦克 / 前排 | 均势、高压与重防 1v1 | 存活回合、前五回合存活率、有效承伤与 25 回合未决比例 |
   | `support` 辅助 / 治疗 / 护盾 / 控场 | 同骰运 2v2，更换轻量搭档为受测角色，固定其余阵容 | 团队胜率与搭档存活率的增量，实际控制及治疗覆盖 |
   | `beast` 巨兽 / 双形态 | 同阶 1v1，纯单体与含 AoE 爆发两面镜。双形态默认各测一遍 | 暴击及强/超暴击受击比例、AoE 额外承伤占比。按《核心数值表》核对目标体型修正与范围覆盖系数 |
   | `summon` 召唤师 | 按《角色辅助指导》核对召唤物五维总和与单项上限，按《战前资源推演》核对初始召唤总数 `N_s` 的资源折算 | 可确认的预算、仍缺的召唤单位条件和本体抗压。综合胜率留空 |

   已拿到完整召唤面板时，应核对同一次施放各组的名称、数量、层级、五维（全称）与资源（`HP / MP / SP`），同次施放共用初始总数 `N_s` 并对照原卡 `explicitRule` 核验。
3. **满机制覆盖与五、六阶登神对照。** 无论走真路一（聊天满机制主持 + `roll_dice`）还是真路二（沙箱标准库 Python 脚本），均须明确列明本次实际纳入结算的主动、被动、装备与登神条目（四阶常驻要素 vs 五阶权能与六阶法则）。若做常规底盘与高阶登神对照，应分别出具底盘组与全开组结论并写进战报说明，再指出 **`角色档案 → 战报展板`**。
