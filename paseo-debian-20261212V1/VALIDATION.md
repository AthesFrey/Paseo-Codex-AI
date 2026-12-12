# V1 验证记录

核验日期：2026-12-12。组件版本均由官方当前 stable/latest 来源解析；版本快照不作为更新阻断条件。

## 官方当前版本快照

- Node.js 最新 LTS：`26.15.0`，Node.js 官方 `index.json`；归档 SHA-256 与官方 `SHASUMS256.txt` 匹配。归档自带 npm `11.21.3`。
- npm registry latest：`12.2.3`。
- Paseo CLI npm latest：`0.21.1`，其 manifest 要求 Node.js `>=22.16.0`。
- OpenAI Codex 官方 standalone 安装器 latest：`0.177.3`。
- Anthropic Claude Code 官方 latest：`2.1.346`。
- Astral 官方安装器 uv：`0.13.15`。

## 已执行检查

- `bash -n` 检查所有 V1 shell 脚本；Python AST、JSON、TOML 模板检查；Relay JavaScript `node --check`。
- `tests/test_deployment_flow.py` 6 项通过，覆盖多步骤顺序、`--force` 传递、状态格式门槛、组件版本漂移不阻断更新、更新回滚边界和卸载边界。
- `tests/test_installer_bootstrap.py` 1 项通过：在隔离目录用命令 stub 跑本地安装入口两次，覆盖普通安装、`--force` 转发、多脚本顺序和工具包保存。
- `tests/test_provider_config.py` 7 项通过：URL 规范化、模型列表、API key 不进入输出、权限检查、当前 Provider 配置和失败输入；使用 Paseo `0.21.1` CLI 执行 `daemon config get agents.providers`，验证自定义 Codex/Claude Provider 被当前 CLI 读取并对 key 脱敏。
- `tests/test_claude_path_links.py` 通过；Relay 诊断测试 3 项通过。
- 当前官方 Codex `0.177.3` CLI 通过 `--strict-config --help` 与 `app-server --help`；Codex TOML 环境过滤配置解析通过。
- 在 `/srv/paseo/cache/paseo_install/20261212V1/` 隔离目录实际运行 OpenAI、Anthropic 和 Astral 官方安装器：Codex `0.177.3`、Claude Code `2.1.346`、uv `0.13.15` 均成功执行；Node.js `26.15.0` 归档解压后，其自带 npm `11.21.3` 可运行最新版 Paseo `0.21.1`，且 V1 生成配置能被其读取。
- 当前 Paseo `daemon set-password` 在隔离 HOME 和 PTY 中成功写入密码哈希；测试密码未写入配置明文或输出。
- 脚本、模板和源文件未包含 Docker 命令或依赖。

## 未执行检查

- `systemd-analyze verify` 在此受限容器无法建立工作目录（报告只读文件系统）；systemd unit 的执行路径、用户、环境文件和 sandbox 字段已静态检查。未操作宿主真实 systemd。
- 未在真实 Debian VPS 启动服务、访问真实模型 API 或完成 Relay E2EE 配对；未声称这些流程通过。
- 当前工作区仅有空 `.git` 占位目录。改动将提交到从官方仓库取得且 V12 文件与基线 ZIP 逐文件匹配的有效克隆；提交 SHA 和 ZIP 校验值由构建完成后附记。
