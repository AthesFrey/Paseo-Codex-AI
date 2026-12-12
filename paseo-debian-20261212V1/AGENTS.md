# Paseo Debian V1 工具包约定

## 发布和状态

- 当前发布目录为 `paseo-debian-20261212V1`，内部包标识为 `paseo-debian`。
- `.install-complete` 写入 `state_format=1`。组件版本只用于诊断，不用于安装前后版本相等比较。
- 安装器和更新器从官方当前稳定来源解析版本；`VALIDATION.md` 只记录实际查询和验证结果。
- V1 是全新安装代际；不迁移 V12 或更早配置。旧主机使用 `install.sh --force` 重建托管配置并重新配对。

## 部署行为

- 支持 Debian 12/13、amd64/x86_64 和 arm64/aarch64。
- 保留 GitHub curl 安装入口、`--force` 全量覆盖安装、`00` 至 `03` 多步骤部署、更新事务回滚和卸载入口。
- `99-uninstall.sh` 支持本地和 stdin 管道执行，并在卸载前确认服务停止。
- 仅清理本工具管理的 Codex/Claude 命令链接和安装目录；保留项目、worktrees、非托管工具、缓存、paseo 用户和其他 systemd drop-in。
- Paseo 使用原生 systemd；不安装 Docker、不访问 Docker socket。
- Paseo 自定义 Provider 配置使用当前 `agents.providers` 格式。API keys 位于 `/srv/paseo/.paseo/config.json`，文件为 `paseo:paseo`、`0600`；不得打印 key 或将其写入服务日志、shell profile、临时参数或测试产物。
- Relay 检查器从 `/srv/paseo/runtime` 加载已安装依赖。

## 版本和验收

- 更新流程不比较 Codex、Claude Code、Paseo、Node.js、npm 或 uv 与状态文件中的版本值。
- 只校验受支持的平台、必要路径和权限、命令可执行性、CLI 必需能力、当前配置解析和服务 health。Claude Code 执行 MCP 会话时最低要求 2.1.326。
- 只在隔离目录和命令 stub 中测试部署脚本；不得直接操作开发机真实 `/srv/paseo`、`/etc`、`/var` 或 systemd。
- 按改动风险运行 shell/Python/JSON/TOML/JavaScript 检查、当前官方 Paseo 配置解析和 ZIP 内容/权限校验。
- `VALIDATION.md` 只记录实际执行的检查；明确注明未做真实 VPS API 请求或 Relay 配对。
- 发布 ZIP 必须从包含本次内容的干净 Git commit 构建。构建前确认 `git status --porcelain` 为空，使用 `git archive` 导出，并构建两次比较 SHA-256。
- 检查 ZIP 单一顶层目录、文件清单、Unix 权限位、完整性，并记录提交 SHA、ZIP SHA-256 和构建工具版本。
- 遇到无效 `.git` 占位目录时不执行 `git init`，改用有效仓库克隆作为构建源。不推送、不打 tag。
