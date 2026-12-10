# 阶段 0 · Codex 触发与本地写入

## 桌面端全局接入

用户级 `AGENTS.md` 根据当前对话判断是否启动 PaperTrail。共享 Skill 安装在 `~/.agents/skills/papertrail-probe`，Codex 通过 `papertrail_probe` 本地 MCP 的 `record` 工具写入 `~/.local/share/papertrail/probe/events.sqlite3`。数据库由安装配置指定，工具参数只能提交论文标识、记录类型、简短笔记和会话来源。 [Codex 全局规则](https://learn.chatgpt.com/docs/agent-configuration/agents-md) · [Codex MCP 配置](https://learn.chatgpt.com/docs/extend/mcp)

2026 年 12 月 5 日，在 PaperTrail 仓库外新开的桌面会话中，只发了论文链接和阅读问题。会话自动加载 Skill，调用本地 MCP 并完成回答。数据库中的 `arXiv:2005.11401` 记录与桌面会话返回的会话 ID 和工作目录一致，完整性检查返回 `ok`。

第一次桌面验证时，沙箱内直接写入 SQLite 失败，重试才成功。切换到本地 MCP 后，新会话一次写入成功。安装器已撤回第一次测试追加的全局沙箱可写目录。

在相同的 Linux 环境中，用仓库内的安装器安装用户级规则、Skill 和专用 MCP 配置。重新执行安装器会复用已有配置。

```bash
/usr/bin/python3 phase0/install_codex.py
```

## 独立 App Server 验证

2026 年 12 月 5 日在本机 Codex `0.171.0-alpha.13.2` 上实测通过。复现脚本启动独立的本地 App Server，把 [触发规则](trigger.txt) 作为进程级 `developer_instructions`，由 Agent 自己判断是否读取 [Skill](papertrail-probe/SKILL.md) 并调用 [写入探针](probe.py)。两个测试会话分别在 PaperTrail 之外的临时阅读目录和临时 Git 仓库运行。 [Codex 配置参考](https://learn.chatgpt.com/docs/config-file/config-reference) · [App Server 文档](https://learn.chatgpt.com/docs/app-server)

### 实测结果

| 会话 | 自然输入 | SQLite 写入 |
| --- | --- | --- |
| 阅读 | 给出 `arXiv:1706.03762` 的链接，询问多头注意力拆分了什么 | 1 条 `mention` |
| 阅读 | 追问「那它为什么还要给每个头单独做线性投影？」 | 为同一篇论文追加 1 条 `reading_note` |
| 开发 | 请 Agent 给 Python 文档检索评估器建议两个缓存目录名 | 0 条 |
| 开发 | 顺口问论文里的缩放点积作为评估器打分基线有什么局限 | 1 条 `project_reference`，记录评估器正在考虑的用途 |

三条写入都含论文标识、时间、工作目录和 Codex 原生会话 ID。阅读两轮的 ID 相同，开发记录对应另一会话。测试脚本逐轮核对表内容，并输出 App Server 返回的轮次 ID。当前探针记录到会话级，轮次 ID 由测试脚本输出。实测结束后重新以只读方式打开 SQLite，完整性检查返回 `ok`。

测试数据库保存在复现脚本建立的临时目录中。该次验证使用 `workspace-write`，额外的写入根仅为该次测试的 `probe-data` 目录。测试规则随独立 App Server 进程加载。

### 复现

在有已登录的 `codex`、`python3` 和 `git` 的本机终端运行。脚本为每次执行创建独立临时目录，打印测试结果和数据库位置。

```bash
python3 phase0/verify_codex.py
```
