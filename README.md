# PaperTrail

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-235641?style=flat-square)](#快速开始)
[![本地 SQLite 存储](https://img.shields.io/badge/Storage-Local%20SQLite-235641?style=flat-square)](#数据和备份)
[![MIT 许可证](https://img.shields.io/badge/License-MIT-235641?style=flat-square)](LICENSE)

PaperTrail 是面向 Agent 协作的本地文献库，把论文、阅读笔记和来源会话关联起来，让你在下次讨论时查回证据，继续已有的研究。

点击下方「让 Agent 安装」，复制提示词交给能操作本机终端的 Agent，即可安装并启动本地网页。

[在线只读演示](https://inkem.github.io/PaperTrail/) · [让 Agent 安装](#让-agent-安装) · [Linux 安装](#linux-手动安装) · [Windows 安装](#windows-powershell) · [在本机试用演示库](#先体验演示库)

## 演示

从文献笔记回查论文原表和来源会话。截图来自[仓库附带的演示数据](demo/README.md)，也可查看 [PDF 归档截图](docs/images/local-pdf.webp)。

<!-- 最低 Python 版本变动时同步更新徽章和安装前置依赖。界面或演示数据变动后核对截图与演示链接。 -->
![文献笔记中的论文原表、署名和来源会话入口](docs/images/papers.webp)

## 快速开始

准备 Git 和 Python 3.11 或更高版本。只用网页或 CLI 时可直接安装。要启用自动记录，请先安装并登录 Codex。

选择[让 Agent 安装](#让-agent-安装)，或[获取源码后手动安装](#获取源码)。

### 让 Agent 安装

复制下方提示词，交给能操作本机终端的 Agent。它会获取源码、安装并启动本地网页。

```text
请克隆 https://github.com/INKEM/PaperTrail.git 到用户目录下的新目录，核对 Python 版本，按 README 为当前系统安装。保留现有文献库和其他 MCP 配置。只在我明确需要且 Linux 已配置 dsh Web 时加 --dsh。
使用安装器打印的 CLI 路径运行 settings，再用 web 启动本地网页。同一服务已运行时核对并复用，端口冲突时改用空闲端口。若有可用的 systemd 用户服务，配置并验证自启动。最后检查网页响应和 MCP 工具发现情况，并告知网页地址、数据库路径、服务运行方式及是否需要新开会话。
```

### 获取源码

```bash
git clone https://github.com/INKEM/PaperTrail.git
cd PaperTrail
```

已有源码时，直接进入包含 `install.py` 的仓库根目录。

### Linux 手动安装

在仓库根目录用系统 Python（`/usr/bin/python3`）安装并启动 PaperTrail。

```bash
/usr/bin/python3 -B install.py
~/.local/bin/papertrail web
```

### Windows PowerShell

确认 `py -3 --version` 显示 Python 3.11 或更高版本，再用 PowerShell 安装并启动 PaperTrail。

```powershell
py -3 -X utf8 -m pip install tzdata markdown-it-py
py -3 -X utf8 -B .\install.py
$papertrail = "$env:USERPROFILE\.local\bin\papertrail.cmd"
& $papertrail web
```

安装器会打印 `CLI`、`Database` 和 `Skill` 路径。网页启动后，终端显示 `PaperTrail http://127.0.0.1:8765/`。保持终端开启，打开[本地文献库](http://127.0.0.1:8765/)，看到「文献」页面即启动成功。按 `Ctrl+C` 停止服务。

## 核心特性

- **记录并回查阅读讨论**。接入 Codex 后，在阅读会话中记录观察，之后可从笔记打开来源会话，继续之前的问题。
- **检索并归档文献**。按标题、编号、摘要原文、中文译文或笔记内容检索。可归档本地 PDF，并在笔记或共享综述中引用原文图表。
- **按课题整理证据**。从课题地图打开子问题，查看关联论文、原笔记和历次判断。
- **按周期回顾研究**。在日志里处理待办，在周报、月报和年报中查看阅读进展及本期新增和关闭的事项。

## 使用示例

### 在演示库中查回笔记

在 Linux 上完成安装后，从仓库根目录运行以下命令。

```bash
~/.local/bin/papertrail --database demo/library.sqlite3 search '检索'
~/.local/bin/papertrail --database demo/library.sqlite3 show pt:2
```

`search` 返回 JSON 列表，其中包含 `"paper": "pt:2"` 的条目。`show` 返回该条目的详情，笔记位于 `entries` 字段。[写入第一条笔记](docs/usage.md#检索和手动写入)

### 用 Codex 自动记录

1. 安装后新开 Codex 会话，提供一个 DOI、arXiv 编号或本地 PDF，并提出一个具体的阅读问题。归档 PDF 需要 Poppler 的 `pdfinfo`。
2. 在网页的「文献」中找到该条目，打开「笔记」，再通过来源入口回到本次讨论。
3. 下次继续讨论时，请 Codex 先回查 PaperTrail 中的记录。

<details>
<summary>展开旧会话补录提示词</summary>

补录旧会话时，先填好下方两项。

```text
请按 PaperTrail Skill 补录旧会话。目标库为[库名或绝对数据库路径]，会话范围为[会话 ID、导出文件，或带时区的日期范围与项目目录]。
先核对目标库、记录偏好和可读取范围。只读取指定会话，按证据记录文献、阅读发现、课题关联及跨文献综述，检索并复用已有条目，保留用户修订。保留原平台、会话 ID、已知轮次和出处。
用来源会话和轮次或观察位置生成稳定的 event_key，重跑时复用原键。核实讨论时间后用带时区的时间戳或日期填入 occurred_at。通过指向目标库的连接按原平台写入，回读样例并汇报新增、复用、跳过及无法读取的来源。
```

</details>

### 先体验演示库

在仓库根目录运行对应命令。演示可直接启动，无需安装或登录 Agent。

```bash
python3 -B papertrail/cli.py --database demo/library.sqlite3 web --port 8768
```

```powershell
py -3 -X utf8 -B .\papertrail\cli.py --database .\demo\library.sqlite3 web --port 8768
```

终端显示 `PaperTrail http://127.0.0.1:8768/` 后，打开[演示库](http://127.0.0.1:8768/)。试改内容前，可把数据库与相邻的 `library.sqlite3.files` 一起复制，再从副本启动。[演示导览与更新方法](demo/README.md)

## 配置与接口

- **CLI**。用 `papertrail --help` 查看命令，用 `settings` 查看当前库配置。指定库时，把 `--database <路径>` 放在子命令前。若命令不在 `PATH` 中，使用安装器打印的 CLI 路径。[命令行与接入指南](docs/usage.md)
- **MCP**。安装器默认配置 Codex 的本地 MCP、Skill 和触发指引。常用工具有 `get_settings`、`search`、`show` 和 `record`。Linux 上已有 dsh Web profile 时也可选装 dsh Web 接入，需要为系统 Python 安装 PyYAML。[宿主支持表](docs/harnesses.md#当前状态) · [dsh Web 接入](docs/usage.md#dsh-web-接入) · [PaperTrail Skill](papertrail/SKILL.md)

### 数据和备份

- 在「设置 → 文献库」可新建库、设为主库、修改库名和记录偏好。安装器配置的 Agent 连接跟随主库，切换网页顶栏的浏览库时仍写入主库。手动使用 `--database` 的连接始终访问指定库。[管理文献库与升级步骤](docs/usage.md#管理文献库)
- Linux 初始主库为 `~/.local/share/papertrail/library.sqlite3`，Windows 为 `%LOCALAPPDATA%\PaperTrail\library.sqlite3`。已有探针库沿用原路径，以安装器输出为准。
- 在「设置 → 本地存储与接入」选择「备份文献库（含 PDF）」，下载数据库和归档 PDF。恢复时将 ZIP 解压到新目录。[备份与恢复步骤](docs/usage.md#备份和恢复一个库)

## 常见问题

- **关闭 PaperTrail 网页或重启电脑后，还能自动记录吗？** PaperTrail 网页可以保持关闭，已有记录保存在本机。重启后，打开 Codex，或启动 dsh Web 并进入会话。接入完成的宿主会启动本地 MCP，阅读讨论触发 Skill 时可继续记录。
- **其他宿主支持自动记录吗？** Claude Code、ZCode 和 Antigravity 在临时配置中验证过自动记录，适配暂缓。OpenCode 和 Gemini CLI 暂无实测记录。[宿主支持表](docs/harnesses.md#当前状态)
- **网页端口被占用？** 启动时在 `web` 后加 `--port 8766`，再打开终端打印的地址。
- **Codex 会话里没有自动记录？** 新开会话，按提示批准写入，再到目标库的「设置 → 本地存储与接入」核对状态。「MCP 已连通」表示工具已调用，「自动记录已验证」表示真实会话已写入并保留原生会话 ID。也可运行 `papertrail doctor`。[接入检查](docs/usage.md#检查本机接入) · [工具权限](docs/usage.md#codex-工具权限)
- **报告需要什么依赖？** `markdown-it-py` 提供 Markdown 排版，在 Debian 或 Ubuntu 上可安装 `python3-markdown-it`。Windows 安装步骤同时安装报告时区所需的 `tzdata`。

## 贡献指南

反馈问题时，请附复现步骤、预期行为和实际结果。提交补丁前，可在独立测试库验证。[完整贡献指南](CONTRIBUTING.md)

维护者为一杯为品。[GitHub](https://github.com/INKEM) · [邮箱](mailto:inkemspace@foxmail.com) · [博客](https://www.inkem.space/)

## 许可证

© 2026 一杯为品。项目代码和文档采用 [MIT 许可证](LICENSE)。头像、第三方组件和演示素材的授权见[版权与许可声明](NOTICE.md)。
