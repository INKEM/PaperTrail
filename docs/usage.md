# 命令行与接入指南

[返回 README](../README.md)

## Windows 原生安装

在 Windows PowerShell 中进入项目目录。安装 [Python 3.11 或更高版本](https://docs.python.org/3/using/windows.html)，确认 `py -3 --version` 可用。计划使用自动记录时，先安装并登录 Windows 上的 Codex。

```powershell
py -3 -X utf8 -m pip install tzdata markdown-it-py
py -3 -X utf8 -B .\install.py
$papertrail = "$env:USERPROFILE\.local\bin\papertrail.cmd"
& $papertrail settings
& $papertrail web
```

`tzdata` 提供报告使用的 IANA 时区，`markdown-it-py` 用于 Markdown 排版。安装完成后，浏览器打开 [PaperTrail](http://127.0.0.1:8765/)。运行网页的终端需要保持开启，可用 `Ctrl+C` 停止。把 `%USERPROFILE%\.local\bin` 加到用户的 `PATH` 后，可在新终端直接用 `papertrail`。安装器会打印实际路径。

**PDF 归档。** 将 Windows 版 Poppler 的 `pdfinfo.exe` 和 `pdftotext.exe` 加到用户的 `PATH`。已使用 Scoop 的用户可以运行 `scoop install poppler`。用 `where.exe pdfinfo` 和 `where.exe pdftotext` 确认新终端能找到程序。如果 Codex 已在运行，重启应用使它继承新的 `PATH`。[Scoop 的 Poppler 软件包](https://github.com/ScoopInstaller/Main/blob/master/bucket/poppler.json)

```powershell
& $papertrail record "C:\文献资料\示例 论文.pdf" --note "已收到 PDF，准备阅读。"
& $papertrail search "示例"
```

用 `record` 返回的 `pt:ID` 运行 `papertrail show pt:ID`，或在网页文献详情打开本地 PDF。默认数据、库目录和共享设置保存在 `%LOCALAPPDATA%\PaperTrail`，归档文件位于数据库旁的 `library.sqlite3.files`。

**Codex 自动记录。** 安装器会在用户级 Codex 配置中注册 MCP 和记录指引。新开一个 Codex 会话，提供 DOI、arXiv 编号或本地 PDF，提出一个具体阅读问题。网页中打开对应笔记，确认能返回来源会话，再去「设置 → 本地存储与接入」核对「MCP 已连通」和「自动记录已验证」。首次使用时按提示批准写入。Codex 自动接入使用本页的 Windows 命令，dsh Web 安装选项适用于 Linux。[Codex 工具权限](#codex-工具权限)

## 检索和手动写入

```bash
papertrail search "注意力"
papertrail show pt:1
papertrail record arXiv:1706.03762 --stage reading --kind reading_note \
  --origin paper --locator '§3.2.2' --category method \
  --note-title '注意力头的投影' --note '记录本轮核对到的做法和适用条件。' \
  --session-id reading-01 --event-key observation-01
papertrail record ./paper.pdf --note '已收到 PDF，准备阅读。'
```

`show` 接受 DOI、arXiv 编号和本地 `pt:ID`。用 `--database /绝对路径/library.sqlite3` 指向独立库，参数放在子命令前。重试同一条观察时复用 `--event-key`。阅读进度为 `undiscussed`、`reading`、`finished`，最后一种用于读者确认已读完。

按需用 `fill-titles`、`fill-bibliography` 和 `fill-abstracts` 补齐已入库文献的元数据。用 `papertrail --help` 查看可用命令，或在子命令后加 `--help` 查看参数。

## Codex 工具权限

首次调用时，可在 Codex 的批准提示中确认 PaperTrail 写入。需要在非交互会话中自动记录时，可为本机 PaperTrail 单独预授权以下两个工具。在 Codex 用户配置中合并这些设置，再新开会话。配置默认为 Linux 的 `~/.codex/config.toml` 或 Windows 的 `%USERPROFILE%\.codex\config.toml`。设置 `CODEX_HOME` 时使用该目录下的 `config.toml`。

```toml
[mcp_servers.papertrail.tools.record]
approval_mode = "approve"

[mcp_servers.papertrail.tools.summarize_session]
approval_mode = "approve"
```

## 文献库与 Agent

```bash
papertrail register-library work 工作库 /绝对路径/library.sqlite3
papertrail settings
```

已登记的库各自保存笔记、报告正文和记录偏好。外观、Agent 权限和报告选项在已登记库之间共享。网页切换库后，Agent 继续使用 MCP 启动参数 `--database` 指向的库。升级后重新连接 MCP，或新开 Codex 会话，即可加载更新后的工具。

若同机已配置 dsh Web profile，可先为系统 Python 安装 PyYAML，再运行 `/usr/bin/python3 -B install.py --dsh`。接入使用 dsh 自己的账户和模型设置。Agent 的记录规则和工具调用入口见 [PaperTrail Skill](../papertrail/SKILL.md)。

## 课题和证据

在开发或阅读会话中指出论文对哪个课题有具体用途，Agent 可以带着关联理由记录。归属不明确的关联可以在「文献 → 关联课题」或「日志 → 总览 → 事务清单」中处理。编辑笔记时会保留来源，课题子问题还可以查看历次判断变化。

```bash
papertrail correct-link 6 --topic '长文档重排' --relation compare --reason '比较两种打分在长文档上的排序差异'
papertrail list-branches '长文档重排' --cwd /项目目录
papertrail show-branch 1
```

`correct-link` 的编号是 `show` 结果里的 `links[].note_id`。课题关系值为 `reference`、`adopt`、`compare` 和 `reject`。已经确认是同一篇文献的两个条目，可用 `papertrail merge pt:来源ID pt:保留ID` 合并。

Agent 用 `show` 回读共享对比与综述，用 `list_branches`、`show_branch` 和 `save_branch` 更新既有子问题。命令行可分别用 `save-comparison FILE --platform codex` 和 `save-branch FILE --platform codex` 写入结构化记录。结构字段和重试规则以对应 MCP 工具的输入说明为准。
