# Paseo Debian 工具包

发布标识：`paseo-debian-20261212V1`。适用于 Debian 12（bookworm）和 Debian 13（trixie），支持 amd64/x86_64 与 arm64/aarch64。安装器运行时从 Node.js、npm registry、Paseo npm、OpenAI Codex、Anthropic Claude Code 和 Astral 官方来源解析当前稳定版。当前核验结果见[验证记录](VALIDATION.md)。

V1 是全新部署包，不迁移 V12 或其他旧运行时配置。V12 主机使用 `--force` 全量重装，然后重新输入 API 地址、API key、模型列表和 Paseo 密码，并重新配对。

## 安装

将 ZIP 上传到 VPS 并解压后，运行：

```bash
unzip paseo-debian-20261212V1.zip
sudo bash paseo-debian-20261212V1/install.sh
```

全量覆盖已托管的 Paseo 安装：

```bash
sudo bash paseo-debian-20261212V1/install.sh --force
```

也可以将 `paseo-debian-20261212V1/` 上传到 `AthesFrey/Paseo-Codex-AI` 仓库 `main` 分支根目录后，通过 GitHub curl 启动：

```bash
curl -fsSL https://raw.githubusercontent.com/AthesFrey/Paseo-Codex-AI/main/paseo-debian-20261212V1/install.sh | sudo bash
curl -fsSL https://raw.githubusercontent.com/AthesFrey/Paseo-Codex-AI/main/paseo-debian-20261212V1/install.sh | sudo bash -s -- --force
```

安装步骤按顺序执行：

```text
00-firewall-relay-check.sh -> 01-install.sh -> 02-configure.sh -> 03-pair.sh
```

`--force` 会先停止 Paseo，再重建本工具管理的运行时、systemd unit、配置、API keys 和配对身份；保留 `/srv/proj`、worktrees、缓存、paseo 用户、非托管工具和部署包源目录。更新器和卸载器均只操作工具管理的资源。

## 配置和运行

配置阶段为 Codex 和 Claude 分别输入 HTTPS API 地址、API key 和模型 ID。模型不会通过 `/models` 自动发现；第一个模型 ID 设为默认。API key 按 Paseo 当前自定义 Provider 格式保存在 `/srv/paseo/.paseo/config.json`，文件属主为 `paseo:paseo`、权限为 `0600`。API key 不会写入命令行参数、服务日志或 shell profile。

Paseo 使用原生 systemd，以 `paseo:paseo` 运行，在 `/srv/proj` 工作，仅监听 `127.0.0.1:6767`。Relay 使用 TLS/E2EE；本工具包不安装或依赖 Docker。Claude Code 由 Anthropic 官方安装器维护，并保留其原生更新功能。

```bash
systemctl --no-pager --full status paseo
journalctl -u paseo.service -n 80 --no-pager
ss -lntp 'sport = :6767'
curl --noproxy '*' -fsS http://127.0.0.1:6767/api/health
sudo bash /srv/paseo/deploy-kit/paseo-debian-20261212V1/03-pair.sh
```

配对链接相当于访问凭据，仅在自己的 Paseo 客户端中使用。

## 更新

```bash
sudo bash /srv/paseo/deploy-kit/paseo-debian-20261212V1/98-update.sh
```

更新器从官方稳定渠道准备 Node.js、npm、Paseo CLI、Codex、Claude Code 和 uv，再停服切换运行时并验收配置、服务 health 和 Relay。已安装版本与状态文件中的版本号不同不会阻止更新。失败时恢复更新前的运行时、Codex/Claude 安装目录和服务状态。更新器仅接受 V1 状态格式；V12 使用 `install.sh --force` 全量重装。

## 卸载

卸载支持本地文件或 GitHub curl 管道执行：

```bash
curl -fsSL https://raw.githubusercontent.com/AthesFrey/Paseo-Codex-AI/main/paseo-debian-20261212V1/99-uninstall.sh | sudo bash -s -- --dry-run
curl -fsSL https://raw.githubusercontent.com/AthesFrey/Paseo-Codex-AI/main/paseo-debian-20261212V1/99-uninstall.sh | sudo bash -s -- --yes
```

卸载会先确认服务已停止，再移除 Paseo 服务、运行时、配置和本工具管理的 Codex/Claude Code 状态；保留项目、worktrees、非托管工具、缓存、paseo 用户、其他 systemd drop-in 和工具包源目录。

## 文件

- `install.sh`：GitHub curl 启动器，下载当前仓库归档并运行安装流程。
- `00-firewall-relay-check.sh`：只读检查 DNS 和 Relay 出站 HTTPS。
- `01-install.sh`：安装官方当前运行时组件和 Paseo CLI 完整依赖。
- `02-configure.sh`：生成 Paseo 当前 Provider 配置和 systemd 服务配置。
- `03-pair.sh`：配对前后检查本机服务及 Relay TLS/E2EE。
- `98-update.sh`：更新运行时并在失败时回滚。
- `99-uninstall.sh`：支持本地或 curl 管道运行的卸载入口。
- `lib/`、`templates/`：共享检查、配置工具和服务模板。
- `VALIDATION.md`：本版实际执行的检查记录。
