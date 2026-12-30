# 单会话只读核对

用 [audit.py](../scripts/audit.py) 比较同一 Codex thread ID 在各层记录的路径。每次检查一条会话。从技能根目录运行，需要 Python 3.11+ 标准库和本地 POSIX 路径。

## 准备快照

1. 在实际客户端的配置目录核对 `threads.rollout_path`、文件名和 JSONL 首行 `session_meta` 的 ID。将已确认的原始 UUID 赋给 `THREAD_ID`。按原始拼写设置旧、新绝对路径 `OLD`、`NEW`，保留软链接路径。脚本不访问项目目录，实体身份另行核实。
2. 使用私有目录中的静止副本，所有文件参数用绝对路径。SQLite 通过一致性备份 API 导出独立快照并验证可读性。在线主库单文件副本可能丢失 WAL 中的提交，脚本无法检测这种缺失。
3. 脚本以只读 immutable 模式打开数据库。遇到数据库软链接、多重硬链接、非空或符号链接形式的 WAL 和回滚日志时，重新导出快照，保留原日志。只传已确认的层，其余标为未验证。

## 独立使用 Codex

最少只需 JSONL 副本。可追加 `--state "$STATE_DB"` 核对 `threads.cwd` 和归档状态，追加 `--config "$CONFIG_TOML"` 列出两条路径的显式信任设置。信任结果仅供对照，不推导有效权限。

```sh
python3 scripts/audit.py --old "$OLD" --new "$NEW" --thread "$THREAD_ID" \
  --rollout "$ROLLOUT"
```

若 `codex_index` 为 `new` 而 `rollout` 为 `old`，分别核对默认历史、跨目录历史、实际运行根和后续线程设置。按 ID 打开后仍可能只在旧目录列表中出现。脚本仅读 JSONL 首行，内容、偏移和父子引用另行验证。

## 额外检查 Orca

先核对本机表结构和活动配置档。每个变量指向已确认的 ID 或快照，按需省略不可用的参数组。

```sh
python3 scripts/audit.py --old "$OLD" --new "$NEW" --thread "$THREAD_ID" \
  --rollout "$ROLLOUT" --state "$STATE_DB" --config "$CONFIG_TOML" \
  --repo "$REPO_ID" --chat "$ORCA_SESSION_ID" \
  --profile "$PROFILE_DB" --domain "$AGENT_DB" --search "$SEARCH_DB"
```

| 参数 | 核对内容 |
| --- | --- |
| `--profile` 和 `--repo` | `profile-state.db` 的 `profile_state_documents` 中，核对 `repos` 和 `projectHostSetups` 的 SHA-256、项目路径及可用的 Git 根。 |
| `--domain`、`--repo` 和 `--chat` | `agent-session-domain.db` 中用 `agent_session_records.adopted_native_id` 匹配 Codex thread ID。按同一 Orca session ID 对照 `location.workspaceId` 和 `journal_chat_state.workspace_id`，两者都应为本机 `repoId::新绝对路径`。 |
| `--search` | `session-search.sqlite` 的 `sessions` 中核对 `cwd`、`cwd_key` 和索引消息数。平台路径规范化差异需人工复核。 |

## 判读结果

- 退出码 **0** 表示已检查的路径符合预期。`journal_workspace: table_absent` 表示该版本缺少日志表，此项未验证。运行时和内容仍需在原客户端验收。
- 退出码 **1** 时逐项复核 `review`。迁移前出现旧路径属预期。若原会话本身是分支或已归档，按原始记录判断。`chat_workspace` 与 `journal_workspace` 不一致时，报告冲突并保留两份记录。
- 退出码 **2** 表示身份、快照或格式无法确认。先核对输入和版本，停止依赖该结果的写入。
