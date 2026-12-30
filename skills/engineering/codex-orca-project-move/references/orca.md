# Orca 会话与工作区

## 确认映射

1. 确认 Orca 主机、账号和活动配置档。在「智能体会话历史」切到「全部」，用标题或有辨识度的非敏感原话查找。已关闭的聊天可能只出现在历史里。
2. 对照详情，记录项目 ID、工作树、工作区 ID、原生 session ID 和 Codex thread ID。同名时查 `forked_from_id`、`history_base`、消息数和最后一次有效回复。若目标本身是分支，保留该分支 ID 和父记录。
3. 有 Orca CLI 时按本机指南和帮助确认命令。用项目 ID 对照 `repo show`、`project setups`、`worktree list`，再用 `agent show` 和会话历史核实关联。多个候选无法区分时，列出差异，等待身份确认。

## 恢复原生聊天

优先「跳转到原始窗格」或「在工作树中恢复」。某些版本的「在新终端中恢复」会派生副本。若仅旧路径命中、出现不同 ID 或切回聊天只剩空输入框，保留原件、副本及占用记录，先查下面的检索范围与归属。

分别核对「智能体会话历史」与原生 `/resume` 的主机、工作区和智能体筛选。原生选择器可能沿用当前筛选，终端选择器的结果单独记录。

## 检索范围与归属

- 有 CLI 时先查 `search --index-status`。未启用索引时沿用现有界面或只读记录。已启用时用同一非敏感关键词比较全局、旧路径、新路径。先排除索引构建中、结果截断和主机差异。
- 用本机确认的 CLI 路径设置 `ORCA_CLI_COMMAND`，用检索词设置 `QUERY`。下例查询新路径。将 `--path "$NEW"` 改为 `--path "$OLD"` 查旧路径，省略路径参数查全局。按 Codex thread ID 筛选结果，再把 `structuredSession.sessionId` 和 `workspaceId` 与先前记录的原生会话和工作区对照。

```sh
"$ORCA_CLI_COMMAND" search "$QUERY" --agent codex --path "$NEW" --fresh --json |
  jq --arg id "$THREAD_ID" '.result.hits[] | select(.sessionId == $id) | {sessionId,cwd,messageCount,structuredSession}'
```

- 注册、原生关联和检索结果不一致时，按[只读核对](audit.md#额外检查-orca)定位差异。仓库绑定的注册可能不接受 `project setup-update --path`。获准修复时优先使用保留原标识的入口，重导入前先验证原项目、工作树和聊天都能保留。保留现有项目，由应用从正确的源记录刷新解析缓存和全文索引。
- 重开后对照客户端返回值与磁盘记录，复查项目注册、主机配置、原生聊天关联和两种原生历史入口。分别与各自备份核对 Orca 消息和 Codex 轮次，避免跨产品比较计数。
