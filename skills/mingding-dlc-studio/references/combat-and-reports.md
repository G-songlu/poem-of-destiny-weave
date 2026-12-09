# 战斗构筑、精简阅览整理与 v1.3.50 战报推演

本分册用于：角色战斗构筑共创、协议合规与保魂改法、构筑「精简阅览」整理、《更复杂与全面的战斗协议》v1.3.50（内置 1.8.0，1D/2D 双模）同骰运推演与战报回放、1–6 阶试金石对标与专属机制 Hook。

> **节级目录与行号速查**（按需局部读册）：一、护栏卡、硬数表、v1.3.50 新规与 `buildBoard`（`L7-L32`）｜二、构筑「精简速览」增量整理（`L33-L44`）｜三、v1.3.50 同骰运推演与战报（`L45-L82`）｜四、1–6 阶试金石与 Python Hook（`L83-L157`）。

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

## 三、v1.3.50（1D / 2D）批量同骰运推演与标准战报（`md_battle_report` + `md_open_page`）

- **定位角色、形态与战术条件表（支持多书现装与本地编辑档）**：先用 `md_battle_report(action="tactics_actors", query?, limit?)` 筛选参战角色 `actors`（已同时涵盖任意多书现装 `sourceRef` 如 `bound_worldbook:file:...` / `official_worldbook` / `char_archive_book` / `primary_dlc`，以及含 EJS `skillObj` 与多形态的本地编辑档 `dossier:<dossierId>:<branchId>`），并同步获取引擎支持的全部战术条件表 `conditions`（`[{id, label}]`，常用如 `always`、`self_hp_lt_50`、`self_hp_lt_30`、`self_mp_ge_50`、`self_sp_ge_50`、`self_has_debuff`、`target_in_range`、`target_melee`、`target_near_mid`、`target_far`、`target_lowest_hp`、`target_highest_hp`、`target_nearest`、`target_farthest`、`target_uncontrolled`、`target_controlled`、`enemies_clustered`、`ally_hp_lt_50`、`round_1`）。查单角形态与真实技能用 `md_battle_report(action="tactics_actor", sourceRef?, dossierId?, branchId?, data={sourceRef?, form?, versionId?})`——**支持直接传顶层 `dossierId` / `sourceRef`，且 `simulate` / `tactics_actor` 均会自动把裸 `dos_xxx` 归一化为 `dossier:dos_xxx:main`**。纯官方安装推演遵循官方 `uid=45` 口径，不强套扩展战斗协议距离/射程命中修正。
- **跑同骰运对比（最小 `teams / strategies[].gambits` 骨架）**：调用 `md_battle_report(action="simulate", data={teams, strategies, games?, seed?, title?, question?, focusId?, metric?, mechanism?, adjudications?})`：
  ```json
  {
    "teams": {
      "ally": [{"id": "a1", "sourceRef": "primary_dlc:uid:1001", "position": 0, "facing": 1}],
      "enemy": [{"id": "e1", "sourceRef": "primary_dlc:uid:1002", "position": 3, "facing": -1}]
    },
    "strategies": [
      {
        "name": "爆发先手",
        "gambits": {
          "a1": [
            {"id": "g1", "enabled": true, "priority": 1, "slot": "攻击", "skillName": "斩裂", "condition1": "target_in_range", "condition2": "target_lowest_hp"},
            {"id": "g2", "enabled": true, "priority": 9, "slot": "攻击", "skillName": "普攻", "condition1": "always", "condition2": ""}
          ]
        }
      },
      {"name": "稳健拉扯", "gambits": {}}
    ],
    "games": 100,
    "seed": 20261203
  }
  ```
  - 阵容每方 1～4 人，字段 `id`、`sourceRef`、`position`（整数 `-100..100`）必填，`form`、`versionId`、`facing`（`1` / `-1`）选填；
  - `gambits` 键为参战者 `id`（省略某参战者时自动沿用推荐默认战术表）；每条战术指令需 `id`、`priority`（`0..1000`）、`slot`（`免费 / 动作 / 攻击 / 反应`）、`skillName`、`condition1` / `condition2`（须取自 `tactics_actors` 返回的 `conditions` ID 或 `""`）；
  - `metric` 默认 `overall`（胜负与节奏），追机制用 `mechanism`（配 `mechanism:{label, kind:'active'|'status', name?}`），查实扣 MP 用 `resource`（兼容 `mp`）配 `focusId`，追拖轮数看 `roundLimitBattles` 与分母；可用 `games: 1` 固定单组骰运或 `50/100/200/400/800` 批跑。
- **复跑改版与追踪日志**：玩家说「用刚改的版本再跑」时，先用 `tactics_reports` 查原战报编号，再调 `rerun(reportId, data:{replacements:[{id, sourceRef?, versionId?, form?, position?, facing?}], changes:{...}})` 仅替换点名版本或条件，交代复用骰运与差异。查代表局与回合细节用 `tactics_trace(reportId, data:{caseId, round})`，再调 `md_open_page(reportKey, caseId?, round?)` 打开同一战报（常规打开省略 `caseId` 与 `round`）。
- **自定义批量战报与扩展积木（`md_open_page(battleReport=...)`）**：
  - **战报短命名规范（建议 ≤ 20 字，重点前置不截断）**：统一采用 `<核心对象> vs <对手> · <演练主题>` 或 `<角色与版本> · <改动主题>`（如 `绯刃骑士 V1.2→V1.3 · 破甲连击对照`、`守夜小队 vs 霜冠古龙 · 龙形 MC=7 博弈`）；参战全员已在左栏展示，场次、对标定位与用途统一放 `badge:{label, icon}`，严禁把长括号全员名单或场次说明塞进主标题导致窄屏截断；
  - `simulation.blocks` 默认 `summary_compare`、`mechanism_kpis`、`round_replay`、`methodology`；`kpis` 选 2～6 项（版本对比填 `before/after/delta`）；补充观察加 `custom_notes` 与 `customNotes`（最多 8 条，`{topic, summary, highlights?}`）；
  - 额外图表放 `simulation.customBlocks`（最多 6 块）：通用柱图优先 `bar_compare` 动态 `binding`（`strategy_avg_rounds`、`strategy_win_rate`、`strategy_ko_rate`、`strategy_unresolved_rate`、`participant_max_hp`/`mp`/`sp`），特殊口径提交静态 `bar_compare`、`metric_grid` 或 `callout_note` 纯文本声明式数据；
  - 指定 `strategySides:{protagonist:[...], opponent:[...]}` 与 `pairedRolls: true`；代表局 `initial` 可附 `precombatInfo`（原生 `<action_info>` `{战前资源推演}`）；参战者尽量带 `sourceRef` 以便右栏弹技能卡。
- **回复口径与手动战报（支持本地编辑档 `dossierId` 与多书 `sourceRef`）**：聊天先答结论再给代表战局与决定性回合，报清角色/版本/开局/实扣数值与每案场次分母；主动区分条目原文、程序实算与待酒馆 LLM 验证部分，单独核对自体中心、距离与范围费，无真日志不写触发。手动战报路径 `md_battle_report(action="prepare"|"compare"|"preview"|"save"|"list"|"read", ...)` 与 `md_open_page(actionInfo=...)` 中，`data.sources.characters` 既支持本地编辑档 `{dossierId, branchId?}`，也支持任意多书现装 `sourceRef`（`bound_worldbook:file:...`、`official_worldbook`、`char_archive_book`、`primary_dlc`）或旧 `{uid, source}`；纯官方安装下自动放宽无 `cw_project_version` 的协议版本校验。`preview` / `compare` / `read` 默认返回紧凑摘要，确需完整逐回合细节时传 `detail="full"` 或指定 `round`。
- **推送后指路**：一句话指出 **`角色档案 → 战报展板`** 的「对照总览」「逐回合回放」或「演练口径与来源」。

## 四、1–6 阶战力试金石对标与专属机制 Hook 工作流

### 调用 `md_tier_benchmark` 跑标准对标

- 先调 `md_tier_benchmark(action="roster", tier=实际阶位)`。从回执的内置靶、本机候选和钉选组取真实 `sourceRef`。指定阶位可用 `md_open_page(pageView="benchmark", tier=实际阶位)` 打开图鉴。跨阶对撞用 `tier` 选靶阶，并报告受测角色的实际阶位。
- 钉选本机参照用 `md_tier_benchmark(action="pin", sourceRef, tier=参照实际阶位, label?, summary="经查证的核心机制摘要")`，取消用 `action="unpin", sourceRef`。摘要可用 `mechanismNote` 提交。内置标准靶已在图鉴中。
- 运行示例 `md_tier_benchmark(action="run", sourceRef, tier=实际靶阶, archetype="auto", samples=100, seed=20261203, title?, form?, opponents?)`（默认返回精简摘要与单份核心 `modelingAudit`，需完整全量建模明细传 `detail="full"`）。定位枚举和考法见下文。默认用内置靶，指定对手时传图鉴的 `sourceRef` 数组。标准调用默认关闭高阶登神对撞。真实角色的五、六阶专属结算走下文 Python Hook，不把回调代码交给 MCP 或网页。
- 用 `md_tier_benchmark(action="reports", tier?)` 看对标历史。跑测后交付回执的战报直达链接，说明实算范围和关键结果，再指出 **角色档案 → 战报展板 → 强度对标**。

### 试金石考法与专属机制 Python Hook

对标由聊天里的助手跑。玩家可在「战报展板」浏览强度体检与逐回合回放，在「试金石图鉴」查看完整面板、钉选体系参照与补充核心机制摘要。

1. **先选尺子与角色原件。** 用稳定的 `sourceRef` 取受测角色，核对版本、实际五维、层级和形态。一至六阶各有三把同阶尺子。均势物理骑士用近战检验物理攻防与常规循环。高压范围元素法师用智力施放远距离能量伤害，检验前三回合抗压和巨兽承受范围伤害的代价。重防控场守卫靠重甲、控制、回复与护盾检验破防、解控和 25 回合续航。要比较护盾减伤、叠层反击与控场联动等体系差异，从「我的体系参照」选择实际钉选的角色，核实机制摘要与原卡。含协议越界项的钉选可用于高压参照，报告需注明来源与选用原因。
2. **按定位分卷。** 默认自动分流，单卷与原设定用途不符时，用 `archetype` 指定正确定位。默认每组 100 局，可用 `samples` 选 50、100 或 200 局。要切换对手时，把图鉴原始 `sourceRef` 填入 `opponents`，跨阶对撞同时报明两边实际层级。

   | 定位 | 跑法 | 优先看 |
   | --- | --- | --- |
   | `striker` 输出 / 战士 / 法师 | 同阶三靶 1v1 | 10 回合内终结率、平均回合、胜率与空蓝空体场次 |
   | `tank` 坦克 / 前排 | 均势、高压与重防 1v1 | 存活回合、前五回合存活率、有效承伤与 25 回合未决比例 |
   | `support` 辅助 / 治疗 / 护盾 / 控场 | 同骰运 2v2，更换轻量搭档为受测角色，固定其余阵容 | 团队胜率与搭档存活率的增量，实际控制及治疗覆盖 |
   | `beast` 巨兽 / 双形态 | 同阶 1v1，纯单体与含 AoE 爆发两面镜。双形态默认各测一遍 | 暴击及强/超暴击受击比例、AoE 额外承伤占比。按《核心数值表》核对目标体型修正与范围覆盖系数 |
   | `summon` 召唤师 | 按《角色辅助指导》核对召唤物五维总和与单项上限，按《战前资源推演》核对初始召唤总数 `N_s` 的资源折算 | 可确认的预算、仍缺的召唤单位条件和本体抗压。综合胜率留空 |

   已拿到完整召唤面板时，可把同一次施放各组的 `name`、`count`、`tier`、`attributes` 和 `resources` 放进 `summons`，以 `skill` 指明原卡名。五维用全称，资源用 `HP`、`MP`、`SP`。同次施放各组共同使用初始总数 `N_s`，原卡有明确规格时可补 `explicitRule` 供人工核对。

3. **按形态查看哪些卡参与了结算。** `modelingAudit` 将主动、被动、装备和登神逐卡分为完整、部分和整卡跳过。例如，武器攻击已经生效，但命中后才叠加的印记尚未实现，这把武器计为「部分」。先报「完整＋部分」的参与张数，再报 `fullRatio`（完整张数占比），并点出漏算的机制。`effectiveRatio` 将每张部分卡按半张计，只表示建模程度。遇到核心权能、法则或召唤缺席，应把胜率限定在本次实际参与的效果上。
4. **需要时写临时专属补丁。** 先拆出原件的触发、消耗、上限与时序，逐条对照引擎已覆盖的部分，只补缺失结算。常规与补丁版本保持同一受测形态、对手、场次与起始骰运。仅在确认一张卡所需的机制已补齐并有实测证据后，才在 `custom_hooks["agentCustomModeled"]` 填其原卡名。局内变量放在每局新建的 `ctx["memory"]`，用 `sourceRef` 或参战者 ID 限定归属。`on_battle_start`、`on_round_start` 和 `on_after_action` 可按实际时序更新局内状态，`modify_attack` 可替换该段基础伤害，`modify_damage_taken` 可替换该段扣盾前伤害，两者返回 `None` 时沿用该段原值。指定 `custom_hooks["form"]` 可把同一角色的补丁限定在对应形态。
5. **写回标准战报。** 常规对标一律直接通过纯 MCP `md_tier_benchmark(action="run", ...)` 自动执行并落盘（无需手拼任何本地 HTTP 请求）。需要挂载专属 Python `custom_hooks` 时，才在本机创作台目录调用下方 Python 公开接口并落盘。最后一句指路 **`角色档案 → 战报展板`**，筛选「强度对标」，或从「试金石图鉴」查看参照。

**五、六阶登神对撞。** 默认 `enableBenchmarkAscension=False`，双方比较常规技能、装备和四阶常驻要素。五阶主动权能、六阶法则的主动段和被动段均退出这场底盘比较。要让真实角色与标杆同时使用高阶登神，先按相应形态实现并实测受测角色的专属回调，在 `custom_hooks["agentCustomModeled"]` 列出已完整实现的登神卡名，再调用 `run_tier_benchmark(service, {**args, "enableBenchmarkAscension": True}, custom_hooks=hooks)`。需要直接发布时可调用 `tier_benchmark_action(service, {**args, "action": "run", "enableBenchmarkAscension": True}, custom_hooks=hooks)`。以战报内的 `benchmark.ascensionNotice` 说明此次采用的口径。下方开局护盾实验只改变护盾减伤，沿用默认底盘。

以下本机 Python 示例可在创作台目录执行，将常规结果和一次专项实验并列落盘。示例为虚构角色实作开局护盾与直接受击耗层，其余高阶专属机制依然保留在审计清单中。调试阶段可先省去两次保存。

```python
from src.interface.studio_service import StudioService
from src.simulation.tier_benchmark import (
    load_benchmark_roster,
    run_tier_benchmark,
    save_benchmark_report,
)

service = StudioService()
ref = "primary_dlc:uid:1001"  # 替换为目标角色的真实 sourceRef
roster = load_benchmark_roster(service, tier=5)
opponent = next(row for row in roster["builtins"] if row["id"] == "T5-baseline")
args = {"sourceRef": ref, "opponents": [opponent["sourceRef"]],
        "samples": 50, "seed": 471, "archetype": "striker"}


def start_battle(ctx):
    ctx["memory"]["initial_wards"] = {
        state.unit.identity: state.unit.profile.tier
        for state in ctx["states"]
        if state.unit.profile.source_ref == ref and state.unit.team == 0
    }


def spend_ward(ctx):
    target = ctx["states"][ctx["target"]].unit.identity
    wards = ctx["memory"]["initial_wards"]
    if wards.get(target, 0) > 0 and ctx["amount"] > 0:
        wards[target] -= 1
        return ctx["amount"] * 0.5


base = run_tier_benchmark(service, {**args, "title": "绯刃骑士 · 通用底盘"})
patched = run_tier_benchmark(
    service, {**args, "title": "绯刃骑士 · 开局护盾实验"},
    custom_hooks={"sourceRef": ref, "on_battle_start": start_battle,
                  "modify_damage_taken": spend_ward},
)
for report in (base, patched):
    print(save_benchmark_report(service, report)["viewURL"])
```
