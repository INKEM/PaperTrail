# 命令行与接入指南

[返回 README](../README.md)

## Windows 原生安装

在 Windows PowerShell 中[获取源码](../README.md#获取源码)，进入包含 `install.py` 的仓库根目录。安装 [Python 3.11 或更高版本](https://docs.python.org/3/using/windows.html)，确认 `py -3 --version` 可用。计划使用 Codex 自动记录时，先安装并登录 Windows 上的 Codex。

```powershell
py -3 -X utf8 -m pip install tzdata markdown-it-py
py -3 -X utf8 -B .\install.py
$papertrail = "$env:USERPROFILE\.local\bin\papertrail.cmd"
& $papertrail settings
& $papertrail web
```

保持终端开启，在浏览器打开终端打印的地址，默认是 [127.0.0.1:8765](http://127.0.0.1:8765/)。按 `Ctrl+C` 可停止网页服务。另开 PowerShell 窗口运行后续示例时，先重新执行上面的 `$papertrail` 赋值。把 `%USERPROFILE%\.local\bin` 加到用户的 `PATH` 后，可在新终端直接用 `papertrail`。安装器会打印实际路径。

`tzdata` 提供报告使用的 IANA 时区，`markdown-it-py` 用于报告的 Markdown 排版。

**PDF 归档。** 将 Windows 版 Poppler 的 `pdfinfo.exe` 和 `pdftotext.exe` 加到用户的 `PATH`。已使用 Scoop 的用户可以运行 `scoop install poppler`。用 `where.exe pdfinfo` 和 `where.exe pdftotext` 确认新终端能找到程序。如果 Codex 已在运行，重启应用使它继承新的 `PATH`。[Scoop 的 Poppler 软件包](https://github.com/ScoopInstaller/Main/blob/master/bucket/poppler.json)

```powershell
& $papertrail record "C:\文献资料\示例 论文.pdf" --note "已收到 PDF，准备阅读。"
& $papertrail search "示例"
```

用 `record` 返回的 `pt:ID` 运行 `papertrail show pt:ID`，或在网页文献详情打开本地 PDF。默认数据、库目录和共享设置保存在 `%LOCALAPPDATA%\PaperTrail`，归档文件位于数据库旁的 `library.sqlite3.files`。

**Codex 自动记录。** 安装器会在用户级 Codex 配置中注册 MCP 和记录指引。新开一个 Codex 会话，提供 DOI、arXiv 编号或本地 PDF，提出一个具体阅读问题。网页中打开对应笔记，确认能返回来源会话，再去「设置 → 本地存储与接入」核对「MCP 已连通」和「自动记录已验证」。首次使用时按提示批准写入。Codex 自动接入使用本页的 Windows 命令，dsh Web 安装选项适用于 Linux。[Codex 工具权限](#codex-工具权限)

## 检索和手动写入

先写入一条示例笔记。下列多行命令使用 Bash 语法。

```bash
papertrail record arXiv:1706.03762 --stage reading --kind reading_note \
  --origin paper --locator '§3.2.2' --category method \
  --note-title '注意力头的投影' --note '记录本轮核对到的做法和适用条件。' \
  --session-id reading-01 --event-key observation-01
```

记下输出中 `paper` 的值。用笔记标题搜索，结果中应能找到同一编号。

```bash
papertrail search "注意力头的投影"
```

如果返回的编号是 `pt:1`，用下面的命令打开详情。已有数据的库请换成实际编号。在 `entries` 中能看到刚写入的笔记标题和正文。

```bash
papertrail show pt:1
```

要归档本地 PDF，请把下面的 `./paper.pdf` 换成已有 PDF 的路径。

```bash
papertrail record ./paper.pdf --note '已收到 PDF，准备阅读。'
```

`show` 接受 DOI、arXiv 编号和本地 `pt:ID`。用 `--database /绝对路径/library.sqlite3` 指向独立库，参数放在子命令前。重试同一条观察时复用 `--event-key`。阅读进度为 `undiscussed`、`reading`、`finished`，最后一种用于读者确认已读完。

按需用 `fill-titles`、`fill-bibliography` 和 `fill-abstracts` 补齐已入库文献的元数据。用 `papertrail --help` 查看可用命令，或在子命令后加 `--help` 查看参数。

文献的网页、CLI 和 MCP 检索都能按原文摘要和译文中的词查找。CLI 和 MCP 在命中的文献上返回 `abstract_matches`，其中包含语言和片段。网页可以从片段打开对应语言的摘要。

### 补录旧会话

用 `--occurred-at` 指定有来源的原讨论时间。例如，下面的命令为上面的示例文献补录一次历史阅读。

```bash
papertrail record arXiv:1706.03762 --stage reading --category method --note "核对了方法部分的参数选择。" --platform codex --session-id archived-01 --event-key turn-3-method --occurred-at 2026-05-04T09:30:00+08:00
```

只有原始日期时可以传 `2026-05-04`，系统按报告时区的当日零点归期。带时分的值须包含时区。用 `show` 查看观察的 `occurred_at` 和 `ingested_at`。周期报告和来源会话按讨论时间回顾，「日志 → 最近操作」按实际入库时间排序。旧库已有记录沿用原存时间。

MCP 的 `record`、`summarize_session`、`describe_topic`、`save_comparison` 和 `save_branch` 接受 `occurred_at`。CLI 的会话概括和课题简述使用 `--occurred-at`，综述和子问题在输入 JSON 中填写 `occurred_at`。

### 检查本机接入

```bash
papertrail doctor
papertrail --database "/资料库/library.sqlite3" doctor
```

第一条检查主库。检查其他库时，把第二条中的路径换成该库的实际路径。先看输出首行的「目标文献库」，再看自己使用的宿主。

| 看到的结果 | 下一步 |
| --- | --- |
| MCP 配置显示「配置指向其他库」 | 对照输出中的两个路径。安装器配置的连接跟随主库，手动配置的连接使用 `--database` 指定的库。可用目标库的路径重新运行 `doctor`。更改 MCP 启动参数后需重新连接 Agent。 |
| 「最近 MCP 调用」有时间，「最近自动写入」显示「本库暂无自动写入记录」 | 宿主已调用过本库工具。新开一个普通会话，提供一篇论文并提出具体阅读问题，再运行 `doctor` 核对写入时间。若仍为空，检查宿主是否已加载 PaperTrail Skill 并允许写入。[各宿主接入说明](harnesses.md#当前状态) |

`doctor` 还会显示数据库权限、Skill 路径以及 `pdfinfo` 和 `pdftotext` 的位置。目标库缺失或无法读取时，命令返回非零退出码。旧版库可能只显示首次自动验证时间，下一次自动写入后会显示最近时间。

## Codex 工具权限

首次调用时，可在 Codex 的批准提示中确认 PaperTrail 写入。需要在非交互会话中自动记录时，可为本机 PaperTrail 单独预授权以下两个工具。在 Codex 用户配置中合并这些设置，再新开会话。配置默认为 Linux 的 `~/.codex/config.toml` 或 Windows 的 `%USERPROFILE%\.codex\config.toml`。设置 `CODEX_HOME` 时使用该目录下的 `config.toml`。

```toml
[mcp_servers.papertrail.tools.record]
approval_mode = "approve"

[mcp_servers.papertrail.tools.summarize_session]
approval_mode = "approve"
```

## 文献库与 Agent

### 管理文献库

主库适合长期积累日常阅读，用课题和标签把相关方向放在一起。领域差异明显，或需要按研究阶段单独回顾、备份资料时，可以新建文献库。

- **新建文献库**。打开「设置 → 文献库」，输入库名并选择「新建文献库」。PaperTrail 会创建一个空库，并打开它的设置。之后可在网页顶栏切换。
- **设置主库**。在同一页选择文献库并保存。默认网页入口、未指定 `--database` 的 CLI，以及安装器配置的 MCP 连接都使用主库。已打开的库页面仍显示原库。Agent 在每轮文献讨论开始时通过 `get_settings` 获取当前主库并在后续请求中带上库标识。若本轮中途切换了主库，PaperTrail 会拒绝使用旧库标识的请求，Agent 需先重新读取设置和相关记录。
- **重置文献库**。切到目标库，选择「重置文献库」并输入库名。重置会清空文献、笔记、会话、课题、日志、报告、插图和归档 PDF，保留库名、路径和记录偏好。需要保留内容时先下载备份。若只想把非主库收起，可选择「删除文献库」，之后可恢复到列表。

已有安装升级时需要重新运行安装器，并重启网页和 Agent 一次。此后改设主库即可直接生效。平时浏览其他库时可用顶栏切换。手动设置 `--database` 的连接继续读写指定库。

### 备份和恢复一个库

在网页切到目标库，打开「设置 → 本地存储与接入」，选择「备份文献库（含 PDF）」。ZIP 中的 `library.sqlite3` 保存笔记、来源、课题、报告、插图和本库记录偏好。归档 PDF 在相邻的 `library.sqlite3.files` 目录中。下载前会核对每个 PDF 的内容。若提示某个文件缺失或内容有变，按提示到本库 PDF 目录核对对应文件。

恢复时，将 ZIP 完整解压到一个新目录。用安装器打印的 CLI 运行以下命令，打开一条笔记、它的来源和本地 PDF 即可核对恢复结果。

```bash
papertrail --database "/恢复目录/library.sqlite3" web --port 8768
```

要在现有网页中切换到恢复的库，可用下方的 `register-library` 命令登记解压后的数据库。库列表、主库选择和跨库共享的外观、Agent 与报告设置保存在独立的 `catalogue.sqlite3` 中，迁移这些设置时需另行保留目录数据库，并核对其中登记的路径。

### 登记与接入

登记已有文献库时，把下面两处路径换成同一个数据库文件的绝对路径。

```bash
papertrail register-library work 工作库 "/绝对路径/library.sqlite3"
papertrail --database "/绝对路径/library.sqlite3" settings
```

在第二条命令输出的 `library` 中确认 `key` 为 `work`、`name` 为「工作库」。单独运行 `papertrail settings` 会查看主库。

已登记的库各自保存笔记、报告正文和记录偏好。外观、Agent 权限和报告选项在已登记库之间共享。Agent 可用 `get_settings` 确认当前连接的库名和记录偏好。

### dsh Web 接入

若 Linux 上已配置 dsh Web profile，先为系统 Python 安装 PyYAML，再在仓库根目录运行 `/usr/bin/python3 -B install.py --dsh`。接入使用 dsh 自己的账户和模型设置。Agent 的记录规则和工具调用入口见 [PaperTrail Skill](../papertrail/SKILL.md)。

## 课题和证据

在开发或阅读会话中指出论文对哪个课题有具体用途，Agent 可以带着关联理由记录。归属不明确的关联可以在「文献 → 关联课题」或「日志 → 总览 → 事务清单」中处理。编辑笔记时会保留来源，课题子问题还可以查看历次判断变化。

```bash
papertrail correct-link 6 --topic '长文档重排' --relation compare --reason '比较两种打分在长文档上的排序差异'
papertrail list-branches '长文档重排' --cwd /项目目录
papertrail show-branch 1
```

`correct-link` 的编号是 `show` 结果里的 `links[].note_id`。课题关系值为 `reference`、`adopt`、`compare` 和 `reject`。已经确认是同一篇文献的两个条目，可用 `papertrail merge pt:来源ID pt:保留ID` 合并。

Agent 用 `show` 回读共享对比与综述，用 `list_branches`、`show_branch` 和 `save_branch` 更新既有子问题。命令行可分别用 `save-comparison FILE --platform codex` 和 `save-branch FILE --platform codex` 写入结构化记录。结构字段和重试规则以对应 MCP 工具的输入说明为准。
