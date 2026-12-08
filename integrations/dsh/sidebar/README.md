# DSH 当前聊天右栏

可选的 DSH Desktop 0.2.2-rc.5 客户端插件。它接收本次当前聊天里命定织谱对 `md_open_page` 的成功答复，用 DSH 自带 Browser 标签显示该页。固定支持部署地址 `http://127.0.0.1:18473/`。从其他端口运行的命定织谱仍可使用聊天里的链接。

先确认已按 [DSH 接入步骤](../README.md) 登记命定织谱。客户端插件需单独安装。在命定织谱目录运行下面的命令，将示例路径换成这台电脑的 DSH 安装目录。

```powershell
py -3 -X utf8 -B .\integrations\dsh\attach_sidebar.py install --app "D:\DSH"
py -3 -X utf8 -B .\integrations\dsh\attach_sidebar.py status
```

安装器先用本机 pnpm 在隔离副本校验原锁和只新增这一包的锁文件。正式接入仅登记一个本地链接和对应档案项目，回退材料与该版本的包一起存入 DSH 用户目录的 `.mingding-dlc-studio`。撤销前会核对正式清单与锁。期间若另有配置改动，会保留这两份状态供核对。

重新打开 DSH，在普通工作区使用共享技能。当前聊天的开页结果一轮只请求一次。如果开启这轮时正在看原聊天，临时切走后可以在成功回执的 30 秒内切回，从同一轮补开一次。窗口须在前台。会话中的链接始终可用，完整内容仍取自命定织谱本机页面。

已经安装旧版时，可先执行 `stage`。这一步只准备本机候选，DSH 可以继续使用原版。等 DSH 正常退出后执行 `activate`，再正常打开 DSH。`status` 会显示现用及待激活版本。已经有待激活版本时，直接从 `activate` 继续。

```powershell
py -3 -X utf8 -B .\integrations\dsh\attach_sidebar.py stage --app "D:\DSH"
py -3 -X utf8 -B .\integrations\dsh\attach_sidebar.py activate
py -3 -X utf8 -B .\integrations\dsh\attach_sidebar.py status
```

需要回到上一版时，先正常退出 DSH，再执行 `rollback`。在初次登记后执行这个命令会撤销本插件的登记。命定织谱技能和 MCP 仍可继续交付链接。

```powershell
py -3 -X utf8 -B .\integrations\dsh\attach_sidebar.py rollback
```
