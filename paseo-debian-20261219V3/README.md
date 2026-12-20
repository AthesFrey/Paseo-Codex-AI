# Paseo Debian 工具包

发布标识为 `paseo-debian-20261219V3`。工具包支持 Debian 12（bookworm）和 Debian 13（trixie），适用于 amd64 与 arm64。安装器会从 Node.js、npm registry、Paseo npm、OpenAI Codex、Anthropic Claude Code 和 Astral 官方来源解析当前稳定版本。实际检查结果记录在 `VALIDATION.md`。

## 安装

将 ZIP 上传到 VPS 后执行以下命令。

```bash
unzip paseo-debian-20261219V3.zip
sudo bash paseo-debian-20261219V3/install.sh
```

以下命令会全量覆盖工具管理的安装。

```bash
sudo bash paseo-debian-20261219V3/install.sh --force
```

也可以将 `paseo-debian-20261219V3/` 上传到 `AthesFrey/Paseo-Codex-AI` 仓库 `main` 分支根目录，之后可通过以下 GitHub curl 入口启动。

```bash
curl -fsSL https://raw.githubusercontent.com/AthesFrey/Paseo-Codex-AI/main/paseo-debian-20261219V3/install.sh | sudo bash
curl -fsSL https://raw.githubusercontent.com/AthesFrey/Paseo-Codex-AI/main/paseo-debian-20261219V3/install.sh | sudo bash -s -- --force
```

安装会依次运行以下脚本。

```text
00-firewall-relay-check.sh -> 01-install.sh -> 02-configure.sh -> 03-pair.sh
```

`--force` 会停止 Paseo 服务，并重建托管运行时、systemd unit、配置、daemon password、API keys、配对身份以及托管的 Codex 和 Claude Code 安装。项目、worktrees、缓存、paseo 用户、非托管工具和部署包源目录会保留。

V2 安装布局不支持原地更新。请使用 V3 工具包执行 `install.sh --force` 完成全新部署。

## 配置与服务

配置阶段会为 Codex 和 Claude 输入 HTTPS API 地址、API key 和模型 ID。模型 ID 由用户手动填写。API key 按 Paseo 当前 Provider 格式保存在 `/srv/paseo/.paseo/config.json`，文件属主为 `paseo:paseo`，权限为 `0600`。

配置阶段生成随机 daemon password 并保存至 `/srv/paseo/.paseo/daemon-password.env`，权限为 `0600`。systemd 通过独立 `EnvironmentFile` 将 `PASEO_PASSWORD` 传给服务。密码不会写入 `config.json`、shell profile、命令参数或日志。

Paseo 使用原生 systemd，以 `paseo:paseo` 运行，在 `/srv/proj` 工作，只监听 `127.0.0.1:6767`。Relay 强制使用 TLS 和 protected E2EE。工具包不安装或依赖 Docker。Claude Code 由 Anthropic 官方安装器管理。

```bash
systemctl --no-pager --full status paseo
journalctl -u paseo.service -n 80 --no-pager
ss -lntp 'sport = :6767'
curl --noproxy '*' -fsS http://127.0.0.1:6767/api/health
sudo bash /srv/paseo/deploy-kit/paseo-debian-20261219V3/03-pair.sh
```

健康检查经由当前 daemon 的 owner IPC 获取 pairing offer，再用 daemon password 检查 Relay TLS/E2EE 和状态 RPC。配对链接相当于访问凭据，只在自己的 Paseo 客户端中使用。客户端如提示 daemon password，请仅在 VPS 的受信任终端查看 daemon-password.env，勿将其内容贴回聊天或写入共享日志。

## 更新

```bash
sudo bash /srv/paseo/deploy-kit/paseo-debian-20261219V3/98-update.sh
```

更新器准备 Node.js、npm、Paseo CLI、Codex、Claude Code 和 uv 的官方当前稳定版本，并确认所有 `@getpaseo` 核心包与 CLI 版本一致。更新器只接受 V3 状态格式，会在切换运行时前验证密码文件、配置、路径、权限和 systemd unit。失败时恢复运行时、Codex/Claude 状态，并确认受保护的配置和密码文件未改变。

## 卸载

```bash
curl -fsSL https://raw.githubusercontent.com/AthesFrey/Paseo-Codex-AI/main/paseo-debian-20261219V3/99-uninstall.sh | sudo bash -s -- --dry-run
curl -fsSL https://raw.githubusercontent.com/AthesFrey/Paseo-Codex-AI/main/paseo-debian-20261219V3/99-uninstall.sh | sudo bash -s -- --yes
```

卸载会先确认服务已停止，再删除 Paseo 服务、运行时、配置和本工具管理的 Codex/Claude 状态。项目、worktrees、非托管工具、缓存、paseo 用户及部署包源目录会保留。

## 文件

- `install.sh` 是本地及 GitHub curl 安装入口。
- `00-firewall-relay-check.sh` 只读检查 DNS 和 Relay 出站 HTTPS。
- `01-install.sh` 安装当前官方运行时组件与 Paseo CLI 依赖。
- `02-configure.sh` 写入当前 Paseo Provider 配置、独立 daemon password 与 systemd unit。
- `03-pair.sh` 检查本机服务、owner IPC 和 Relay TLS/E2EE，并引导配对。
- `98-update.sh` 更新运行时，并在失败时回滚。
- `99-uninstall.sh` 提供本地文件和 curl 管道卸载入口。
- `lib/` 与 `templates/` 提供共享检查、配置和服务模板。
- `VALIDATION.md` 记录本版实际检查结果。

## 从源码构建工具包

在有效 Git 克隆的 `paseo-debian-20261219V3/` 目录中，提交发布内容并确认整个工作树干净后执行以下命令。

```bash
python3 -B scripts/build-release.py
```

构建器从当前完整 commit 的 `git archive` 生成 ZIP，校验内容和权限，执行两次确定性构建，并将归档、SHA-256 和构建来源记录写入仓库根目录 `dist/`。ZIP 内的 `BUILD-INFO.json` 记录完整源码 commit SHA。没有有效仓库、工作树含未提交内容或产物校验失败时停止构建。
