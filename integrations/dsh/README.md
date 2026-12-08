# 在普通工作区使用命定织谱

Windows 上从已安装命定织谱目录运行。DSH 桌面档案需要已初始化。先在 DSH 空闲并退出时接入，完成后重新打开 DSH。

```powershell
py -3 -X utf8 -B .\integrations\dsh\install.py status
py -3 -X utf8 -B .\integrations\dsh\install.py install
```

网页用自定义端口时给 `install` 带 `--port`，例如 `--port 18480`。安装器登记本机 Python 和命定织谱的绝对路径，在 DSH 用户技能目录安装全部 6 份技能说明（主入口与 5 份专题分册）及助手配置，使聊天可调用全部 25 个 MCP 工具，并在现有桌面档案注册这一个标准输入输出连接。不需要切换 DSH 权限或预设。`DSH_HOME` 已自定义的机器会沿用该用户目录。

在与命定织谱无关的工作区开新聊天，从输入框的 `/` 菜单选 `mingding-dlc-studio`，或直接输入下列一句。

```text
/mingding-dlc-studio 帮我找上次留着等有人进门才写的那条。
```

日常只需记得人物、原句片段或延期条件。发现多条相似记录时按候选节选选一条。创建、改写、采用和导出沿用命定织谱的共同技能与确认方式。

DSH 返回作品链接后可以点开。[安装可选右栏插件](sidebar/README.md)后，聊天里打开档案、战报或工坊分区时，网页可自动在旁边显示。页面连不上先运行命定织谱自带的 `start_ui.bat`，再打开同一地址。导出回执给出实际生成文件的完整路径和本机下载链接，可从任一入口交付。

技能或工具没有出现时，可在当前聊天的 `/` 菜单查看技能，在 DSH 侧栏的「插件」页核对桌面档案配置，再运行上面的 `status`。查询对象不存在时换一段实际线索或请用户选候选。

## 更新技能说明

从新版命定织谱部署目录运行。

```powershell
py -3 -X utf8 -B .\integrations\dsh\install.py update-skill
```

此命令同步新版 `SKILL.md`、`references/*.md` 中的专题分册和 `agents/openai.yaml`，并更新回退记录。遇到本地手改时会保留修改并指出文件。运行 `status` 时，完整安装显示 `skillFileCount` 为 7、`referencesPresent` 为 true。更新中断后，用同一版技能说明重试即可，也可以执行下面的回退命令。

## 撤销接入

```powershell
py -3 -X utf8 -B .\integrations\dsh\install.py rollback
```

撤销会精确移除本次登记的连接和技能。DSH 用户目录下的 `.mingding-dlc-studio` 留存本机回退材料。安装后自行修改过登记的连接或技能时，工具会指出冲突并保留用户版本。迁移到另一台电脑时，在目标电脑的实际部署目录运行安装器。
