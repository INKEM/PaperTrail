# PaperTrail

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-235641?style=flat-square)](#快速开始)
[![本地 SQLite 存储](https://img.shields.io/badge/Storage-Local%20SQLite-235641?style=flat-square)](#数据和备份)
[![MIT 许可证](https://img.shields.io/badge/License-MIT-235641?style=flat-square)](LICENSE)

PaperTrail 是为 Agent 协作设计的本地文献库。它把论文、阅读笔记、来源会话和研究课题连在一起，让一次讨论留下可以回查的证据，也让下一次讨论接着已有判断往下走。

![DPR 阅读笔记中的论文原表、署名和来源会话入口](docs/images/papers.webp)

文中的截图均取自仓库附带的[公开演示库](demo/README.md)。

## 先体验演示库

**[先看演示](https://inkem.github.io/PaperTrail/)**。在浏览器中直接查看阅读笔记、来源会话、课题、报告和归档 PDF。

在项目目录直接运行下列命令，即可浏览公开论文、虚构课题与模拟日志。演示库可以离线打开，不依赖 Agent 登录。

```bash
python3 -B papertrail/cli.py --database demo/library.sqlite3 web --port 8768
```

在 Windows PowerShell 中运行以下命令。

```powershell
py -3 -X utf8 -B .\papertrail\cli.py --database .\demo\library.sqlite3 web --port 8768
```

启动后，打开[演示库首页](http://127.0.0.1:8768/)或直接查看下面的示例。

| 示例 | 可直接打开的入口 |
| --- | --- |
| HotpotQA 支持句与回答预测 | [本地 PDF 第 7 页](http://127.0.0.1:8768/files/4ac04d526dfdf4a2549e4a7fcebe0c55a8ff0071b61ea53615e49c3a778f907c.pdf#page=7) · [图 3 笔记](http://127.0.0.1:8768/?tab=papers&id=4&view=notes&note=18) |
| DPR 检索结果对比 | [本地 PDF 第 5 页](http://127.0.0.1:8768/files/2abfc7991519be2b8ce30215905516fdb593218b7bf59e50ece0d8a088a7c4d5.pdf#page=5) · [表 2 笔记](http://127.0.0.1:8768/?tab=papers&id=2&view=notes&note=19) · [检索基线综述](http://127.0.0.1:8768/?tab=papers&id=2&view=notes&card=1) |
| 日志与报告 | [PDF 归档清单](http://127.0.0.1:8768/?tab=journal&view=total&metric=pdfs#report-list) · [2026 年 12 月 7 日所在周的周报](http://127.0.0.1:8768/?tab=journal&view=week&date=2026-12-07) |

想试改内容时，可一起复制数据库和相邻的 `library.sqlite3.files` 目录，再从副本启动。

## 快速开始

PaperTrail 需要 Python 3.11 或更高版本。Windows 可原生使用网页、CLI 和 PDF 归档，安装步骤见 [Windows 原生安装](docs/usage.md#windows-原生安装)。

已有可操作本机终端的 Agent 时，可直接用下面的[一键安装提示词](#用-agent-一键安装与初始化)让它完成获取源码、安装和启动。

在 Linux 的项目目录运行以下命令。

```bash
/usr/bin/python3 -B install.py
~/.local/bin/papertrail web
```

安装器会显示 CLI、数据和 Skill 的实际路径。若 `~/.local/bin` 已加入 `PATH`，也可以直接运行 `papertrail web`。网页默认在 [127.0.0.1:8765](http://127.0.0.1:8765/) 打开，其他端口可用 `--port` 指定。

### 自动记录的接入方式

- **Codex（默认接入）**。Linux 和 Windows 的安装器会为 Codex 注册本地 MCP、安装 PaperTrail Skill 并写入触发指引。使用 Codex 自动记录前，请先安装并登录 Codex。
- **dsh Web（Linux 可选）**。先初始化 dsh Web profile，并为系统 Python 安装 PyYAML。然后在仓库根目录运行 `/usr/bin/python3 -B install.py --dsh`，启动或重启 dsh Web，再新开会话。
- **Claude Code 和其他宿主**。支持本地 stdio MCP 的宿主可按[通用接入提示词](#让当前-agent-宿主自行接入)配置。Claude Code 的配置和 MCP 连通性可以分别检查，真实会话中的自动触发仍待验证。OpenCode、Gemini CLI 等也需要逐个验证能否触发 PaperTrail Skill，并使用宿主的原生会话 ID 自动写入。[各宿主接入状态](docs/harnesses.md#当前状态)

### 验证第一次阅读

1. 在已接入的 Agent 里新开会话，提供一个 DOI、arXiv 编号或 PDF，并请它阅读一个具体问题。
2. 打开网页的「文献」，搜索论文标题或编号。进入「会话」查看讨论历程，进入「笔记」按方法、结论、局限和启发回看来源。
3. 下次继续讨论同一篇论文时，请 Agent 先回查 PaperTrail 的记录。也可用下面两条命令直接查询。

```bash
papertrail search "关键词"
papertrail show arXiv:1706.03762
```

切换到要检查的文献库，在「设置 → 本地存储与接入」查看对应宿主。「MCP 已连通」表示宿主已调用过该库的工具。「自动记录已验证」表示 Skill 已在真实会话中触发写入并保留原生会话 ID。

**可选组件。** 本地 PDF 导入需要 Poppler 的 `pdfinfo`。报告的 Markdown 排版使用 `markdown-it-py`，在 Debian 或 Ubuntu 上可安装 `python3-markdown-it`。手动写入和维护命令见 [命令行与接入指南](docs/usage.md)。

Codex 首次自动写入时可能请求工具批准。需要在非交互会话中记录时，可预授权 PaperTrail 的记录与摘要工具。[Codex 工具权限](docs/usage.md#codex-工具权限)

## 用 Agent 一键安装与初始化

### 自动获取源码并部署

从仓库页面分享时，把仓库链接一并交给 Agent。已经在 PaperTrail 工作区中时，可以直接粘贴下面这段。

```text
请在这台机器上安装并运行 PaperTrail。已有 PaperTrail 工作区就使用当前源码；否则从我一起提供的 PaperTrail 仓库链接自动克隆到用户目录，无需我手动下载或解压。若两种来源都无法确认，告诉我缺少哪个地址。

确认 Python 至少为 3.11。按 README 和 docs/usage.md 选择系统对应的安装命令。Linux 使用 /usr/bin/python3 -B install.py，Windows 使用 PowerShell 和 py -3 -X utf8 -B .\install.py。仅在 Linux 且我明确需要、同机已有 dsh Web 配置时加 --dsh。保留现有的库和其他 MCP 配置。使用安装器打印的 CLI 路径运行 settings 验证库与配置。

使用同一个 CLI 的 web 子命令启动只监听本机的网页。如果已有同一 PaperTrail 服务就核对并复用；端口被其他服务占用时改用空闲端口。若 Linux 有可用的 systemd 用户服务，配置并验证用户级自启动；否则在当前环境启动并说明退出会话后是否会停止。检查网页响应和 MCP 工具能否发现，最后告诉我网页地址、实际数据库路径、服务运行方式，以及是否要新开会话才能看到工具。
```

### 让当前 Agent 宿主自行接入

在要接入的 Agent 里粘贴下面这段。它需要能配置本机的 stdio MCP，并能访问 PaperTrail 源码和目标库。首次接通后，可在「设置 → 本地存储与接入」查看状态。

```text
请把当前 Agent 宿主接入 PaperTrail。
PaperTrail 源码目录或仓库链接：[路径或链接]
目标文献库：[库名或绝对数据库路径]

复用现有源码，或从指定仓库自动获取。核对目标库的绝对路径和当前宿主的官方接入方式。给宿主使用一个稳定的标识，例如 opencode，只用小写英文字母、数字和中间的连字符，最多 64 个字符。

用当前宿主支持的方式登记本地 stdio MCP，服务名为 papertrail。启动命令使用 Python 3.11+，参数顺序为 -B /绝对路径/papertrail/server.py --database /绝对路径/library.sqlite3 --platform 宿主标识。保留其他工具配置，复用已有的同名连接前先核对它指向哪个库。

按宿主支持的方式安装 papertrail/SKILL.md，并在宿主的指引文件里声明文献发现、阅读和回查时应启用它。确认宿主如何提供原生会话 ID 和工作目录。配置生效后调用 get_settings 核对目标库，再用 search 验证检索。已成功调用的宿主会在该库显示「MCP 已连通」。

另开一个正常会话，讨论一篇我提供的论文。让 Skill 自行触发记录，再回读笔记和来源会话并核对「自动记录已验证」。只在 Skill 主动记录当前讨论且使用原生会话 ID 时传入 automatic=true。直接测试工具、手动代写和历史导入都省略该字段。若宿主无法提供原生 ID 或自动启用 Skill，汇报已验证的能力和仍需完成的步骤。
```

### 从指定会话初始化文献库

填好目标库和会话范围再粘贴。可使用会话 ID、已导出的文件，或一个可核对的时间区间加项目目录。

```text
请用我指定的旧会话初始化 PaperTrail。
目标文献库：[库名或绝对数据库路径]
会话范围：[会话 ID、导出的文件，或带时区的日期范围与项目目录]

先核对连接的库、当前记录偏好和可读取的会话范围。只读取我指定的会话。按 PaperTrail Skill 提取实际提及或讨论过的论文、具体阅读发现、明确的课题关联，以及确有比较证据的共享综述。已有 DOI、arXiv 编号或本库条目时先检索复用。记录保留原平台、会话 ID、已知轮次、原始日期和出处。只在有明确证据时记录结论、已读完状态和课题归属。

把符合条件的内容写入目标库。每条观察使用由来源会话和轮次或观察位置组成的稳定 event_key，重跑时复用原键。目标库或来源平台与当前 MCP 不同时，用指向该库和原平台的连接，或对 CLI 明确指定数据库和平台。已有笔记和用户修订要保留，只在能核对完整上下文时更新既有会话概括。工具以补录时间入账，原始日期请同时写入记录正文供回查。

完成后回读样例并汇报新增、复用、跳过的数量，以及无法读取的来源。需要的数据不在授权范围内或无法访问时，列出缺口，我可以再指定会话或提供导出。
```

当前接入范围和扩展次序见 [Agent harness 接入方案](docs/harnesses.md)。

## 从哪里看

| 入口 | 用来做什么 |
| --- | --- |
| 文献 | 查作者摘要、原文和归档 PDF，查看阅读状态、会话、分类笔记、共享综述和关联课题 |
| 课题 | 围绕子问题整理证据，从课题地图打开原笔记和判断变化 |
| 日志 | 查最近操作、按周期回顾阅读和产出，在总览的事务清单中查看和处理事项 |
| 设置 | 管理外观、Agent 自动记录、报告偏好和文献库，在「关于」查看维护者与版权 |

笔记、文献和综述支持自定义标签及网页修订。笔记和综述可引用本库图片。报告正文支持 Markdown，也可由 Agent 根据统计和现有正文辅助撰写。周报、月报和年报显示本期新增和关闭事项，总览显示当前处理状态。

![HotpotQA 文献详情中的本地 PDF 入口、论文摘要与关联记录](docs/images/local-pdf.webp)

## 数据和备份

- Linux 默认数据库为 `~/.local/share/papertrail/library.sqlite3`，原有探针数据库会沿用原路径。Windows 默认数据库为 `%LOCALAPPDATA%\PaperTrail\library.sqlite3`。安装器会打印实际路径。
- 通过「设置 → 本地存储与接入」下载 SQLite 快照。搬迁或完整备份时，同时保留数据库旁的同名 `.files` 目录，其中存放归档 PDF。插图保存在数据库内。
- 网页顶栏可在已登记的库之间切换。在「设置 → 文献库」可修改库名和记录偏好，也可移除或恢复库。Agent 仍读写其 MCP 连接指向的库。

## 贡献与版权

欢迎反馈阅读记录、检索、来源跳转和报告中的实际问题。请附上复现步骤和预期行为。提交补丁前可按 [贡献指南](CONTRIBUTING.md) 在独立测试库验证。

维护者是一杯为品。[GitHub](https://github.com/INKEM) · [邮箱](mailto:inkemspace@foxmail.com) · [博客](https://www.inkem.space/)

© 2026 一杯为品。项目代码和文档采用 [MIT 许可证](LICENSE)。头像和第三方组件的授权见 [版权与许可声明](NOTICE.md)。
