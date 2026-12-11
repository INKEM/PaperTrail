# 宿主支持表

[返回 README](../README.md)

## 当前状态

Codex 是主要维护对象，日常回归覆盖安装、自动记录、跨会话查回和来源定位。dsh Web 保留 Linux 可选接入。其他宿主的结果对应下面记录的测试环境，适配暂缓。

| 宿主 | 维护范围 | 安装器 | MCP 读写 | 自动记录 |
| --- | --- | --- | --- | --- |
| Codex | 主要维护 | Linux 和 Windows 默认接入，注册本地 MCP 并安装 Skill 与触发指引 | 已在本机 Codex 会话验证写入与跨会话查回 | 已验证自然讨论触发，来源使用 `CODEX_THREAD_ID`。[阶段验收](../ROADMAP.md#阶段-1--做出单平台阅读闭环) |
| dsh Web | 保留可选接入 | Linux 上运行 `install.py --dsh`，需要已有 Web profile 和 PyYAML | 已验证复用库内文献并追加笔记 | 已验证自然讨论触发，来源使用 `DSH_SESSION_ID`。[本机验证](../ROADMAP.md#阶段-2-本机验证记录) |
| Claude Code | 实测记录 | 无专用安装入口 | 已验证 Claude Code 2.1.337 搭配 DeepSeek 时可检索与写入 | 已验证阅读问题触发，写入自动记录标记和原生会话 ID |
| ZCode | 实测记录 | 无专用安装入口 | 已验证 ZCode CLI 0.17.1 搭配 DeepSeek 时可读取设置、检索与写入 | 补充测试项目指引后，已验证写入自动记录标记和原生会话 ID |
| Antigravity | 实测记录 | 无专用安装入口 | 已验证桌面端可读取设置、检索、写入笔记和保存会话摘要 | 已验证阅读问题触发，写入自动记录标记和原生会话 ID |
| OpenCode | 未实测 | 无专用安装入口 | 未实测 | 未实测 |
| Gemini CLI | 未实测 | 无专用安装入口 | 未实测 | 未实测 |

自动记录需要宿主在正常讨论中触发 PaperTrail Skill，并把原生会话 ID 随记录写入目标库。补录旧会话时，按用户选定的范围读取宿主会话或用户提供的导出文件。

「设置 → 本地存储与接入」按当前文献库显示最近一次成功调用 MCP 工具的时间。首次成功保存带 `automatic: true` 的观察后，显示「自动记录已验证」。这个标记来自执行 Skill 的 Agent，只用于有原生会话 ID 的当前讨论自动记录。检测到配置、手动调用工具、导入旧记录和库里已有来源都不能替代这次验证。

### Claude Code、ZCode 与 Antigravity 临时库验证

2026 年 12 月 11 日在 Linux 上复测。三个宿主各用一个临时库，阅读材料是虚构的检索实验。

- **Claude Code 2.1.337** 使用 DeepSeek Flash。项目级 `SessionStart` 钩子把 Claude Code 提供的会话 ID 和工作目录传给 Agent。只提出阅读问题即可触发 Skill，MCP 写入包含 `automatic: true`，库中来源 ID 与 Claude Code 返回的会话 ID 一致。在 Chrome 中从笔记打开同一来源会话的原始记录，再返回原笔记。[Claude Code SessionStart](https://code.claude.com/docs/en/hooks#sessionstart)
- **ZCode 0.17.1** 使用 DeepSeek Flash。信任工作区的测试 MCP 后，CLI 能发现工具并在阅读会话中主动写入。首轮写入保留了 ZCode 返回的原生会话 ID，但缺少 `automatic: true`。在项目指引中明确何时使用该标记后，新会话随阅读问题触发写入，标记和原生会话 ID 均通过核对。Chrome 中也验证了从笔记跳到原始记录再返回。[ZCode 工作区 MCP 信任](https://zcode.z.ai/en/docs/mcp-services#workspace-mcp-servers-must-be-trusted-first)
- **Antigravity 桌面端** 通过临时注册的用户级 stdio MCP 访问测试库。项目级 `SessionStart` 钩子将宿主提供的 `conversationId` 传给 Agent。自然阅读问题触发了 Skill，MCP 自动写入三条笔记并保存会话摘要。三条记录的会话 ID 均与桌面端提供的 ID 一致。在 Chrome 中验证了从笔记打开对应的会话原始记录，再返回该笔记。验证后已移除临时用户级 MCP 配置。[Antigravity 桌面 MCP](https://antigravity.google/docs/mcp/#antigravity-app) · [SessionStart](https://antigravity.google/docs/hooks/#sessionstart)
