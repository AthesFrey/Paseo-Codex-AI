# V3 验证记录

核验日期为 2026-12-19。隔离验证使用官方 Node.js LTS `26.15.1`、npm registry latest `12.2.3`、Paseo CLI `0.22.0`，以及官方安装器安装的 Codex `0.179.0`、Claude Code `2.1.353` 和 uv `0.14.0`。这些版本记录的是本次检查所用版本，安装脚本每次部署仍会解析各官方来源当时提供的 latest/LTS。

## 已执行检查

- `bash -n` 检查全部 shell 入口与共享 shell 文件。
- Python AST 编译、JSON 解析、TOML 解析和 `node --check` 检查全部相应源码与模板。
- Python unittest 36 项全部通过，其中包含当前 CLI 配置解析、daemon password 安全、隔离更新回滚、并发更新文件保护、卸载保护边界和发布构建器拒绝 dirty source 的检查。额外运行 Claude 命令链接脚本测试，返回成功。
- Node.js 测试 5 项全部通过。集成测试实际启动 Paseo `0.22.0` 隔离 daemon 和本地 TLS 桥，再执行工具包内的 `relay-check.mjs`，验证 owner IPC、pairing offer、环境变量管理密码和 protected TLS/E2EE 状态 RPC。正确密码成功，错误密码被拒绝，握手头、URL 和输出不泄露密码。
- 使用官方 SHA-256 清单校验并解压 Node.js `26.15.1`，安装 npm `12.2.3`，实际执行当前 npm 的 `install-scripts ls` 和临时允许构建流程。esbuild、msgpackr-extract、node-pty 安装完成，附加 transform、pack/unpack 与真实 PTY 启动 smoke test 全部通过。
- 当前 CLI 版本和全部安装到依赖树内的 `@getpaseo/*` 包均报告 `0.22.0`。隔离安装中 Codex CLI 报告 `0.179.0`，Claude Code 报告 `2.1.353`。
- 静态检查确认 Relay 通过官方 `@getpaseo/client/node`、`createHostClient`、daemon owner IPC 和 pairing offer 建立 protected E2EE 连接，未保留已删除的 local credential API 或迁移分支。
- 检查配置不保存 `daemon.auth.password`，systemd 使用独立的 `daemon-password.env` 和 `runtime.env`，service 用户为 `paseo:paseo`，工作目录、回环监听、缓存目录、路径及包版本校验符合 V3 布局。
- 隔离卸载测试验证 dry-run、成功卸载、停止服务失败和托管父目录符号链接场景。用户项目、worktrees、cache、非托管工具、部署源和 systemd drop-in 均得到保留。
- 发布构建器测试验证 commit 来源归档、文件权限、CRC、来源内容、确定性重复构建、密码文件拒绝和 dirty source 拒绝。
- 官方仓库基线为 `4b37a47373016973cb659a86c8d427087f4353fc`，其中 V2 目录与用户提供的 ZIP 逐文件一致。本版源码新增为独立 V3 目录，保留已有版本。正式 ZIP 的完整发布 commit 和 SHA-256 由构建器写入 `BUILD-INFO.json`、校验文件和独立构建记录。

## 未执行检查

- 未在真实 Debian VPS 执行完整全新安装、`--force` 覆盖安装或在线更新回滚。
- 未在本机启动真实 systemd 托管服务；已运行只读 `systemd-analyze verify templates/paseo.service`，返回成功。部署/更新脚本自身在 VPS 也会运行该检查。
- 未连接公开 Relay、完成真实客户端配对或发送模型 API 请求。SDK 集成测试在本地随机端口 TLS 桥上运行，没有公网 Relay 或模型请求。
- Codex 隔离安装器在 TMPDIR 内提示无法创建 PATH helper alias，已安装 CLI 本身可执行并通过测试。生产安装使用 `/srv/paseo/.codex`，不使用该临时目录布局。
- `shellcheck` 在验证环境中未安装，未执行该工具检查。
