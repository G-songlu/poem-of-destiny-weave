# 命定织谱 · Poem of Destiny: Weave

**命定织谱**是面向《命定之诗与黄昏之歌》创作者与玩家的本地可视化典籍档案柜与 AI 协作套件。它将酒馆中的角色、主控存档、事件链、扩展世界书与战斗构筑整理为可翻阅、可核验的昼夜双世界典籍界面，并配套 **25 个本机 MCP 工具**与完整多宿主助手技能，方便你在聊天中查原件、做体检、试戏收角色语料、左聊右看实时改稿并导出为标准世界书。

- **原版 SillyTavern 一等公民支持（同时兼容 TauriTavern）**：只需填写 1 行 `live_data_root`，即可自动发现官方角色卡与内嵌世界书、`settings.json`、`OpenAI Settings` 预设、`chats` 存档与 `User Avatars` 人设头像。
- **核心能力一览**：
  - **昼夜双世界典籍美学与三态空间**：夜间《虚幻星穹仪》黄道星环 × 日间《博物水彩典籍》300g 冷压棉纸与水彩晕染；采用「逛馆目录架 · 居中典籍宽小窗 · 右栏编辑聚焦镜」三态交互，改稿后在聚焦镜直接查看本轮原位修订笔迹。
  - **角色档案、战斗构筑体检与多跳关系网**：按酒馆当前挂载自动切换官方基础协议或《更复杂与全面的战斗协议》，标注越界/提醒并支持单条一键豁免；内置五维雷达、4 组折叠技能筛选、双角横向对比、战报走势展板与同阶试金石；全静态解析 EJS（绝不执行第三方脚本）。
  - **主控档案、开局模组与后世编年**：流式只读扫描酒馆 `.jsonl` 存档与数据库，支持热强化与官方 `.preset.json` 开局预设导出、慢燃风闻池、决策台账，以及将前代主控事迹续写入「后世编年」。
  - **事件档案、扩展工坊与世界书仿真**：可视化 SVG 事件分支脉络与干跑试跑；独立世界书扩展工坊支持左树右览分组维护、引用/拷贝双模式、触发与 Token 透视及工坊投稿打包。
  - **第三方 DLC 自改与工坊更新 A/B 双轨**：支持多本独立第三方世界书按书监控、本地修订档案与补丁三方对照，并提供 **方式 A（独立去标覆盖包 + 原书停用清单）** 与 **方式 B（整本兼容版 DLC）** 双轨交付及更新后原条停用复燃巡检；以往直接在酒馆手改过的第三方条目也可一键「收编融入」本地档案防更新冲掉。
  - **四品类统一演化树与无损切回**：角色、主控、事件、扩展均支持多版留档、点击任意历史节点原地只读预览旧版内容、无损切换当前生效指针（不生假版本号）与任选两版红绿对比。
  - **角色试戏房与手机随身阅读**：自动洗掉酒馆预设（如 `Prime-2.4`）中的系统指令、保留纯文风对戏，划选满意台词一键收进角色语料；局域网手机扫码即可随身阅读与轻写。

---

## 界面预览（纯净官方双件环境实拍）

| 夜间星穹首页 | 日间水彩棉纸首页 |
| :---: | :---: |
| ![夜间星穹首页](assets/showcase/01-home-night.jpg) | ![日间水彩棉纸首页](assets/showcase/02-home-day.jpg) |

| 角色档案与战斗构筑体检 | 人物关系星轨与版本演化树 |
| :---: | :---: |
| ![角色档案与战斗构筑体检](assets/showcase/03-character-build.jpg) | ![人物关系星轨与版本演化树](assets/showcase/04-relations-evolution.jpg) |

| 扩展工坊左树右览与幕后体检 | 右栏聚焦镜与原位修订笔迹 |
| :---: | :---: |
| ![扩展工坊左树右览与幕后体检](assets/showcase/05-expansion-workshop.jpg) | ![右栏聚焦镜与原位修订笔迹](assets/showcase/06-focus-redline.jpg) |

---

## 上游归属、只读边界与开源协议

- **致谢上游**：衷心感谢《命定之诗与黄昏之歌》官方角色卡作者团队及社区创作者生态，以及 SillyTavern / TauriTavern 开源社区。本项目为独立配套工具，适配官方 **v4.3.4** 系列协议与世界书结构。
- **0% 打包上游原件**：本公开仓库**不包含**任何官方角色卡、官方世界书、第三方 DLC、社区预设或个人聊天存档。运行前需指向你自己本机酒馆中已合法获取并导入的原件。
- **全程只读与署名零篡改**：命定织谱对酒馆用户目录全程严格只读，绝不写入、覆盖或修改任何酒馆原件，也绝不抹除或篡改任何原作者署名；所有编辑草稿落在独立本地 `data/` 目录，导出世界书由你审阅后自行决定是否装回酒馆。
- **开源协议**：本项目基于 **GNU Affero General Public License v3.0（AGPL-3.0）** 发布，完整条款见根目录 [LICENSE](LICENSE)。内置静态解析器 `acorn.mjs` 的许可证见 [ACORN-LICENSE.txt](node_helper/vendor/ACORN-LICENSE.txt)。

---

## 给 AI 助手的一句话安装指令

如果你正在使用 **Codex**、**Claude Code**、**Antigravity（AGY）** 或 **DeepSeek Harness（DSH）**，直接复制下面这段话发给你的 AI 助手，即可由它自动完成克隆、对接本机酒馆、安装技能与自检启动：

```text
请帮我安装并启动「命定织谱」：
1. 将仓库 https://github.com/G-songlu/poem-of-destiny-weave.git 克隆到我本机酒馆目录之外的独立文件夹，不要放在酒馆目录里；
2. 检查本机 Python 3.11+ 和 Node.js LTS 是否可用（项目已内置解析器，无需 npm install）；
3. 自动探测我本机的原版 SillyTavern（例如 SillyTavern/data/default-user）或 TauriTavern 用户数据目录，参考 config/sources.example.toml 在 config 目录下生成 sources.toml（只需填写 live_data_root 一行，严禁修改酒馆目录里的任何原件）；
4. 为我当前使用的助手安装命定织谱的 MCP 服务与 skills/mingding-dlc-studio 技能（Codex / AGY / Claude Code 可运行 py -3 -X utf8 -m tools.chat_integration generate ".\聊天接入" 生成接入配置并合并安装；DSH 可运行 py -3 -X utf8 -B integrations/dsh/install.py install）；
5. 运行 py -3 -X utf8 -m src.launcher --check --no-dialog 做启动自检，启动本地服务（默认 http://127.0.0.1:18473/），最后向我汇报已自动发现的酒馆来源与访问地址。
```

---

## 自身检查更新与一键原地安全升级

### 网页内一键无损升级（推荐）

打开命定织谱网页右上角 **`? 使用指南`**，即可查看当前版本、低频自动检查 GitHub Releases 最新版（仅在发现新版时于按钮右上角亮一枚轻提示点，断网静默不打扰），点击「**立即更新并重启**」即可完成原地无损升级：

- **升级前自动留快照**：触发升级前自动备份当前工作区快照，异常可安全回滚；
- **物理隔离你的数据与配置**：严格按程序白名单替换文件，**绝不触碰 `data/` 目录、`dist/` 目录及 `config` 目录中的 `sources.toml`**；
- **Git 脏工作区安全拦截**：若通过 Git 克隆且本地存在未提交改动，会自动安全拦截防误盖开发代码；
- **自动同步已装助手技能且绝不强杀宿主**：升级后自动扫描并同步已安装过的 **Codex / AGY / DSH** 技能（及已装 DSH 侧栏），全程**绝不强杀宿主进程**，升级完成后按需重开宿主即可生效。

### 给 AI 助手的一句话无损同步更新指令（备选）

如果你更习惯在聊天窗口里由 AI 助手代劳同步更新，仍可直接复制下面这段话发给你的助手，**绝不动你的本机配置与个人草稿作品**：

```text
请帮我无损同步更新本机的「命定织谱」：
1. 进入我本机的命定织谱目录并检查状态，严格保护 config 目录中的 sources.toml 和整个 data 目录（绝对不要覆盖、重置或删除我的来源配置、草稿作品、索引与备份）；
2. 如果命定织谱本地服务正在运行，先安全停止旧进程，再执行 git pull --ff-only 拉取最新代码；
3. 将更新后的 skills/mingding-dlc-studio 全部技能文件同步覆盖到我当前使用的助手技能目录（如 .codex/skills、.gemini/config/skills、.dsh/skills 等，如已接入 DSH 则按需同步）；
4. 运行 py -3 -X utf8 -m src.launcher --check --no-dialog 完成基础自检并重新启动本地服务（默认 http://127.0.0.1:18473/），最后简要汇报本次更新摘要与服务状态。
```

---

## 手动快速上手

### 1. 环境准备

- **Python 3.11 或更新版本**（Windows 安装时请勾选 `Add Python to PATH`）
- **Node.js LTS**（用于本地静态解析 EJS 模板；依赖已随仓库内置于 `node_helper/vendor`，无需运行 `npm install`）

### 2. 配置 1 行酒馆路径（原版 SillyTavern / TauriTavern）

将 `config/sources.example.toml` 复制为同目录下的 `sources.toml`，只需将 `live_data_root` 改为你的酒馆用户数据目录：

```toml
[tavern]
# 原版 SillyTavern 示例：
live_data_root = 'D:\SillyTavern\data\default-user'
# TauriTavern 示例：
# live_data_root = 'C:\Users\<你的用户名>\AppData\Roaming\com.tauritavern.client\data\default-user'
mode = "readonly"
```

仅填这一行，命定织谱即会自动探测：
- `characters/` 中已导入的官方角色卡（如 `v4.3.4.png`、`命定之诗与黄昏之歌v4.3.4.png`）及其内嵌或关联世界书；
- `settings.json` 中的全局挂载与角色附加世界书（兼容按文件名 `card.stem` 与按角色名 `card_name` 匹配 `charLore`）；
- `OpenAI Settings/` 中的酒馆预设与当前激活预设（如 `Prime-2.4.json`）；
- `chats/` 中对应官方角色卡的聊天存档目录；
- `settings.json` / `settings/persona-state.json` 与 `User Avatars/` 中的当前人设与头像。

如需在命令行以交互向导生成配置，也可运行：

```powershell
py -3 -X utf8 -m tools.tavern_setup --help
```

### 3. 启动命定织谱

- Windows 可直接双击 **`启动命定织谱（无黑框）.vbs`** 或 **`start_ui.bat`**（可用 **`一键创建桌面快捷方式.bat`** 创建桌面入口）；
- 或在终端运行：

```powershell
py -3 -X utf8 -m src.launcher --check --no-dialog
py -3 -X utf8 -m src.launcher
```

启动后访问 [http://127.0.0.1:18473/](http://127.0.0.1:18473/)。如需换端口，可附加 `--port 18480`。

### 4. 手动接入聊天助手（MCP + Skill）

```powershell
# 生成 Codex / Antigravity 等宿主可用的 MCP 配置与技能包
py -3 -X utf8 -m tools.chat_integration generate ".\聊天接入"

# 如使用 DeepSeek Harness（DSH），先退出 DSH 后执行：
py -3 -X utf8 -B .\integrations\dsh\install.py install
```

DSH 侧栏与卸载详情参见 [integrations/dsh/README.md](integrations/dsh/README.md)。

---

## 常见问题（FAQ）

- **我只装了纯净官方卡 `v4.3.4.png` 和 `Prime-2.4.json`（0 DLC、0 数据库、0 存档），能用吗？**
  可以。命定织谱会自动切入官方基础协议，正常识别官方原卡内嵌世界书与自带角色，试戏房自动保留 `Prime-2.4` 纯文风模块；日后挂载扩展协议（如《更复杂与全面的战斗协议》）后自动解锁细分技能威力与装备区间体检。
- **不接 AI 助手，只当本地网页档案柜用可以吗？**
  完全可以。双击启动即可浏览全部角色、主控、事件、扩展、关系网、构筑体检、战报与版本演化；接入 AI 助手后可进一步解锁聊天查原件、左聊右看改稿与自动起草。
- **会不会修改我的酒馆角色卡、世界书或聊天存档？**
  绝不会。命定织谱对酒馆目录全程只读，一切本地草稿、索引与偏好都独立保存在本程序 `data/` 目录下。

---

## 备份、迁移与排错

- **工作区备份与恢复**（备份压缩包包含你的私人配置与草稿，请妥善保管，切勿上传公开仓库）：

```powershell
py -3 -X utf8 -m tools.studio_backup create --with-program --output ".\data\backups\我的备份.zip"
py -3 -X utf8 -m tools.studio_backup inspect ".\data\backups\我的备份.zip"
py -3 -X utf8 -m tools.studio_backup restore ".\data\backups\我的备份.zip" --destination ".\data\backups\恢复副本"
```

- **端口占用**：确认是否已有命定织谱实例在运行；需要双开时附加 `--port 18480`。
- **卸载清理**：个人作品与索引位于 `data` 目录，来源配置位于 `config` 目录中的 `sources.toml`，默认导出位于 `dist` 目录；先保留需要带走的导出与备份，停止服务后直接删除程序文件夹即可。
