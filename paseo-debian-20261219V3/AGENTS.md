# Paseo Debian 工具包约定

## 发布和状态

- 当前发布目录为 `paseo-debian-20261219V3`，内部包标识为 `paseo-debian`。
- V3 安装状态使用 `state_format=2`。更新器只接受 V3 布局。V2 安装须通过 `install.sh --force` 全新部署。
- 安装与更新从官方稳定来源解析 Node.js LTS、npm latest、Paseo CLI、Codex standalone、Claude Code 和 uv。
- 安装和更新都要确认 `@getpaseo/cli`、`client`、`protocol`、`server` 与 `relay` 的版本一致。
- `VALIDATION.md` 只记录实际运行过的检查和结果。

## 部署行为

- 支持 Debian 12（bookworm）和 Debian 13（trixie），架构为 amd64 与 arm64。
- 保留 GitHub curl 安装入口、`--force` 覆盖安装、`00` 至 `03` 多步骤流程、更新事务回滚和卸载入口。
- `--force` 重建工具管理的运行时、Paseo 配置、daemon password、配对身份和托管的 Codex/Claude 安装。保留 `/srv/proj`、worktrees、缓存、paseo 用户、非托管工具与部署包源目录。
- Paseo 以原生 systemd 服务运行，使用 `paseo:paseo` 账户，只监听 `127.0.0.1:6767`。不安装 Docker，不访问 Docker socket。
- `/srv/paseo/runtime`、`/etc/paseo` 和 `/etc/systemd/system/paseo.service` 由安装工具管理。
- daemon password 只保存在 `/srv/paseo/.paseo/daemon-password.env`，属主为 `paseo:paseo`，权限为 `0600`。systemd 通过独立 `EnvironmentFile` 提供 `PASEO_PASSWORD`。
- `config.json` 不得保存 daemon password。密码不得出现在 shell profile、命令参数、日志、普通配置或测试产物中。
- Relay 必须使用 TLS 和 protected E2EE。健康检查通过官方 `@getpaseo/client/node`、当前 `paseo.pid` 的 owner IPC、daemon pairing offer 与 password authentication 完成。
- Codex 和 Claude API key 按当前 Paseo Provider 格式保存在 `/srv/paseo/.paseo/config.json`，文件权限为 `0600`。不得打印 key。

## 验收和保护

- 检查 systemd 用户、环境文件、运行目录、缓存路径、文件属主和权限、CLI 可执行性、本机 health、Relay 身份和 protected E2EE。
- 不做 V2 credential 读取、配置迁移、兼容分支或历史布局识别。
- 仅在 `/srv/paseo/cache` 下的隔离目录和命令 stub 中测试部署脚本。不得在开发机直接操作真实 `/srv/paseo`、`/etc`、`/var`、systemd 或 Docker。
- `VALIDATION.md` 需注明未执行的真实 Debian VPS、Relay 配对和模型请求。
- 发布 ZIP 必须从包含发布内容的干净 commit 构建，经 `git archive` 导出并通过双重构建 SHA-256 校验。不得从 dirty worktree 或来源不明的目录发布。
