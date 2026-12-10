# Agent harness 接入审查

[返回 README](../README.md)

## 当前状态

| 接入方式 | 仓库已有实现 |
| --- | --- |
| Codex | Linux 和 Windows 安装器登记用户级本地 stdio MCP、安装 PaperTrail Skill 并写入触发指引。以 `CODEX_THREAD_ID` 归档同一会话的观察。 |
| dsh Web | Linux 上使用 `install.py --dsh` 接入现有 Web profile，注册同一个 MCP server，使用 `DSH_SESSION_ID`。安装选项需要 PyYAML。 |
| Claude Code | 可走通用接入流程并使用 `claude-code` 标识。配置写入和服务协议可分别验证，真实会话中的自动触发仍待验证。 |
| 其他支持本地 stdio MCP 的 harness | 在自己的配置里启动共享服务并传入稳定的 `--platform` 标识，成功调用工具后自动登记。可执行本地命令的宿主也可以通过 CLI 手动读写指定库。 |

MCP 可以贯通检索和写入。自动记录还需要共享 Skill 的触发入口和可追溯的会话标识。历史初始化是另一条路径，由用户选定会话后，使用 harness 的合法读取能力或用户提供的导出。

在 [README 的通用接入提示词](../README.md#让当前-agent-宿主自行接入) 中指定现有库后，由目标宿主注册服务并按自己的机制加载 Skill。宿主标识由 1 至 64 个小写英文字母、数字和中间的连字符组成。使用已有的 `codex`、`dsh` 或 `claude-code` 会延续原有会话的来源标识。

「设置 → 本地存储与接入」按当前文献库显示最近一次成功调用 MCP 工具的时间。首次成功保存带 `automatic: true` 的观察后，显示「自动记录已验证」。这个标记来自执行 Skill 的 Agent，只用于有原生会话 ID 的当前讨论自动记录。检测到配置、手动调用工具、导入旧记录和库里已有来源都不能替代这次验证。

## 实现建议

1. **先接 Claude Code。** 复用现有 stdio server 和 `claude-code` 平台标识。通过其 MCP 注册入口接入，再加一段指向 PaperTrail Skill 的指引。需要自动传入会话标识时，优先从钩子拿到 `session_id` 和 `cwd`。先跑通一条真实的记录、回读和幂等重试链路。[Claude Code MCP](https://code.claude.com/docs/en/mcp) · [钩子输入](https://code.claude.com/docs/en/hooks#common-input-fields)
2. **再接 OpenCode。** 先用通用提示词接通本地 MCP 和 Skill，再验证从该 harness 获取稳定会话标识的方式。插件适合后续做上下文注入。[OpenCode MCP](https://opencode.ai/docs/mcp-servers) · [Skills](https://opencode.ai/docs/skills/) · [插件](https://opencode.ai/docs/plugins/)
3. **随后接 Gemini CLI。** 复用同一 server。首版用本地 stdio 配置和 Skill，自动接入成熟后可考虑扩展包。钩子已有会话标识，可用作记录来源。[Gemini CLI MCP](https://geminicli.com/docs/tools/mcp-server/) · [钩子参考](https://geminicli.com/docs/hooks/reference/) · [扩展结构](https://geminicli.com/docs/extensions/writing-extensions/)

`papertrail/server.py`、CLI 和 SQLite 共用。宿主接入主要处理配置位置、指引注册和当前会话上下文。以原平台、会话 ID 和稳定观察键保持来源和重试语义。

验收至少包含安装前后不覆盖其他工具配置、只从授权范围获取会话、写入指定库、跨会话命中既有 DOI 或 arXiv 条目，以及重复执行保有同一条观察。历史导入可以在独立工作中增加原始时间和批次字段，先用用户选择的导出文件验证，再逐个接入宿主的会话读取接口。
