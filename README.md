# PaperTrail

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-235641?style=flat-square)](#快速开始)
[![本地 SQLite 存储](https://img.shields.io/badge/Storage-Local%20SQLite-235641?style=flat-square)](#数据和备份)
[![MIT 许可证](https://img.shields.io/badge/License-MIT-235641?style=flat-square)](LICENSE)

PaperTrail 是为 Agent 协作设计的本地文献库。它把论文、阅读笔记、来源会话和研究课题连在一起，让一次讨论留下可以回查的证据，也让下一次讨论接着已有判断往下走。

![DPR 阅读笔记中的论文原表、署名和来源会话入口](docs/images/papers.webp)

文中的截图均取自仓库附带的[演示数据](demo/README.md)。

## 快速开始

- **[先看演示](https://inkem.github.io/PaperTrail/)**。在浏览器中直接查看阅读笔记、来源会话、课题、报告和归档 PDF。要试改内容，可[在本机运行演示库](#先体验演示库)。
- **[让 Agent 安装](#自动获取源码并部署)**。把提示词交给能操作本机终端的 Agent，由它下载、安装并启动网页。
- **手动安装**。先[获取源码](#获取源码)，再按系统选择 [Linux](#linux-手动安装) 或 [Windows PowerShell](docs/usage.md#windows-原生安装)。

本地运行需要 Python 3.11 或更高版本。

### 获取源码

在准备存放项目的目录运行以下命令。已有源码时，直接进入包含 `install.py` 的仓库根目录。

```sh
git clone https://github.com/INKEM/PaperTrail.git
cd PaperTrail
```

### Linux 手动安装

在仓库根目录安装并启动网页。

```bash
/usr/bin/python3 -B install.py
~/.local/bin/papertrail web
```

保持终端开启，在浏览器打开终端打印的地址，默认是 [127.0.0.1:8765](http://127.0.0.1:8765/)。要运行其他命令可另开终端，停止网页服务按 `Ctrl+C`。若端口已被占用，启动时可用 `--port` 指定其他端口。

安装器会显示 CLI、数据库和 Skill 的实际路径。本文使用 `papertrail` 作为命令名。若 `~/.local/bin` 尚未加入 `PATH`，请使用安装器打印的 CLI 路径。

### 自动记录的接入方式

- **Codex（主要维护，默认接入）**。Linux 和 Windows 的安装器会为 Codex 注册本地 MCP、安装 PaperTrail Skill 并写入触发指引。使用 Codex 自动记录前，请先安装并登录 Codex。

  安装完成后，在其他项目或普通本地目录新开 Codex 会话，也能自动记录。切换工作区后，记录仍写入本地 MCP 配置中 `--database` 指定的文献库。

- **dsh Web（Linux 可选）**。先初始化 dsh Web profile，并为系统 Python 安装 PyYAML。然后在仓库根目录运行 `/usr/bin/python3 -B install.py --dsh`，启动或重启 dsh Web，再新开会话。

其他宿主仅保留实测记录，适配暂缓。[宿主支持表](docs/harnesses.md#当前状态)

### 验证第一次阅读

1. 在已接入的 Agent 里新开会话，提供一个 DOI、arXiv 编号或 PDF，并请它阅读一个具体问题。本地 PDF 导入需要 Poppler 的 `pdfinfo`。
2. 打开网页的「文献」，搜索论文标题或编号。进入「会话」查看讨论历程，进入「笔记」按方法、结论、局限和启发回看来源。
3. 下次继续讨论同一篇论文时，请 Agent 先回查 PaperTrail 的记录。

切换到要检查的文献库，在「设置 → 本地存储与接入」查看对应宿主。「MCP 已连通」表示宿主已调用过该库的工具。「自动记录已验证」表示 Skill 已在真实会话中触发写入并保留原生会话 ID。

想先用命令行验证读写，可以跟着示例[写入第一条笔记并查回](docs/usage.md#检索和手动写入)。接入 Agent 后若看不到新记录，可用 `papertrail doctor` [检查本机接入](docs/usage.md#检查本机接入)。

Codex 首次自动写入时可能请求工具批准。需要在非交互会话中记录时，可预授权 PaperTrail 的记录与摘要工具。[Codex 工具权限](docs/usage.md#codex-工具权限)

## 用 Agent 一键安装与初始化

### 自动获取源码并部署

把下面这段完整粘贴给能操作本机终端的 Agent，即可从 [PaperTrail 的 GitHub 仓库](https://github.com/INKEM/PaperTrail) 下载并安装。

```text
请在这台机器上安装并运行 PaperTrail。使用 git clone https://github.com/INKEM/PaperTrail.git 将仓库克隆到用户目录下的新目录，然后进入克隆目录继续安装。请自行获取源码并完成部署，无需我手动下载或解压。

确认 Python 至少为 3.11。按 README 和 docs/usage.md 选择系统对应的安装命令。Linux 使用 /usr/bin/python3 -B install.py，Windows 使用 PowerShell 和 py -3 -X utf8 -B .\install.py。仅在 Linux 且我明确需要、同机已有 dsh Web 配置时加 --dsh。保留现有的库和其他 MCP 配置。使用安装器打印的 CLI 路径运行 settings 验证库与配置。

使用同一个 CLI 的 web 子命令启动只监听本机的网页。如果已有同一 PaperTrail 服务就核对并复用；端口被其他服务占用时改用空闲端口。若 Linux 有可用的 systemd 用户服务，配置并验证用户级自启动；否则在当前环境启动并说明退出会话后是否会停止。检查网页响应和 MCP 工具能否发现，最后告诉我网页地址、实际数据库路径、服务运行方式，以及是否要新开会话才能看到工具。
```

### 从指定会话初始化文献库

<details>
<summary>展开旧会话导入提示词</summary>

填好目标库和会话范围再粘贴。可使用会话 ID、已导出的文件，或一个可核对的时间区间加项目目录。

```text
请用我指定的旧会话初始化 PaperTrail。
目标文献库：[库名或绝对数据库路径]
会话范围：[会话 ID、导出的文件，或带时区的日期范围与项目目录]

先核对连接的库、当前记录偏好和可读取的会话范围。只读取我指定的会话。按 PaperTrail Skill 提取实际提及或讨论过的论文、具体阅读发现、明确的课题关联，以及确有比较证据的共享综述。已有 DOI、arXiv 编号或本库条目时先检索复用。记录保留原平台、会话 ID、已知轮次、原始日期和出处。只在有明确证据时记录结论、已读完状态和课题归属。

把符合条件的内容写入目标库。每条观察使用由来源会话和轮次或观察位置组成的稳定 event_key，重跑时复用原键。目标库或来源平台与当前 MCP 不同时，用指向该库和原平台的连接，或对 CLI 明确指定数据库和平台。已有笔记和用户修订要保留，只在能核对完整上下文时更新既有会话概括。将可核实的讨论时间传入 occurred_at，优先使用带时区的时间戳。只有日期时使用 YYYY-MM-DD，按本库报告时区归期。来源时间未知时省略该字段。

完成后回读样例并汇报新增、复用、跳过的数量，以及无法读取的来源。需要的数据不在授权范围内或无法访问时，列出缺口，我可以再指定会话或提供导出。
```

</details>

## 先体验演示库

先[获取源码](#获取源码)，再用 Python 3.11 或更高版本从仓库根目录启动演示库。演示直接使用仓库中的代码和数据，可跳过 `install.py` 和 Agent 登录。

```bash
python3 -B papertrail/cli.py --database demo/library.sqlite3 web --port 8768
```

在 Windows PowerShell 中运行以下命令。

```powershell
py -3 -X utf8 -B .\papertrail\cli.py --database .\demo\library.sqlite3 web --port 8768
```

保持终端开启，在浏览器打开终端打印的[演示库地址](http://127.0.0.1:8768/)，或直接查看下面的示例。浏览完按 `Ctrl+C` 停止服务。

| 示例 | 启动本地服务后可打开的入口 |
| --- | --- |
| HotpotQA 支持句与回答预测 | [本地 PDF 第 7 页](http://127.0.0.1:8768/files/4ac04d526dfdf4a2549e4a7fcebe0c55a8ff0071b61ea53615e49c3a778f907c.pdf#page=7) · [图 3 笔记](http://127.0.0.1:8768/?tab=papers&id=4&view=notes&note=18) |
| DPR 检索结果对比 | [本地 PDF 第 5 页](http://127.0.0.1:8768/files/2abfc7991519be2b8ce30215905516fdb593218b7bf59e50ece0d8a088a7c4d5.pdf#page=5) · [表 2 笔记](http://127.0.0.1:8768/?tab=papers&id=2&view=notes&note=19) · [检索基线综述](http://127.0.0.1:8768/?tab=papers&id=2&view=notes&card=1) |
| 日志与报告 | [PDF 归档清单](http://127.0.0.1:8768/?tab=journal&view=total&metric=pdfs#report-list) · [2026 年 12 月 7 日所在周的周报](http://127.0.0.1:8768/?tab=journal&view=week&date=2026-12-07) |

想试改内容时，可一起复制数据库和相邻的 `library.sqlite3.files` 目录，再从副本启动。

## 从哪里看

| 入口 | 用来做什么 |
| --- | --- |
| 文献 | 查作者摘要、原文和归档 PDF，查看阅读状态、会话、分类笔记、共享综述和关联课题 |
| 课题 | 围绕子问题整理证据，从课题地图打开原笔记和判断变化 |
| 日志 | 查最近操作、按周期回顾阅读和产出，在总览的事务清单中查看和处理事项 |
| 设置 | 管理外观、Agent 自动记录、报告偏好和文献库，在「关于」查看维护者与版权 |

文献检索也覆盖作者摘要和中文译文。点击网页结果中的摘要片段可跳到对应语言。笔记、文献和综述支持自定义标签及网页修订，笔记和综述可引用本库图片。

周报、月报和年报显示本期新增和关闭事项，总览显示当前处理状态。Agent 可根据统计和现有正文辅助撰写报告。报告的 Markdown 排版使用 `markdown-it-py`，在 Debian 或 Ubuntu 上可安装 `python3-markdown-it`。

![HotpotQA 文献详情中的本地 PDF 入口、论文摘要与关联记录](docs/images/local-pdf.webp)

## 数据和备份

- Linux 默认数据库为 `~/.local/share/papertrail/library.sqlite3`，原有探针数据库会沿用原路径。Windows 默认数据库为 `%LOCALAPPDATA%\PaperTrail\library.sqlite3`。安装器会打印实际路径。
- 在「设置 → 本地存储与接入」选择「备份文献库（含 PDF）」，可一次下载数据库与归档 PDF。将 ZIP 解压到新目录即可打开恢复的库。也可单独导出 SQLite 快照，插图保存在数据库内。[备份与恢复步骤](docs/usage.md#备份和恢复一个库)
- 网页顶栏可在已登记的库之间切换。在「设置 → 文献库」可修改库名和记录偏好，也可移除或恢复库。Agent 仍读写其 MCP 连接指向的库。

## 贡献与版权

欢迎反馈阅读记录、检索、来源跳转和报告中的实际问题。请附上复现步骤和预期行为。提交补丁前可按 [贡献指南](CONTRIBUTING.md) 在独立测试库验证。

维护者是一杯为品。[GitHub](https://github.com/INKEM) · [邮箱](mailto:inkemspace@foxmail.com) · [博客](https://www.inkem.space/)

© 2026 一杯为品。项目代码和文档采用 [MIT 许可证](LICENSE)。头像和第三方组件的授权见 [版权与许可声明](NOTICE.md)。
