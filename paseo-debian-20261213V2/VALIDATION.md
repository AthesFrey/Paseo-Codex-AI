# V2 验证记录

核验日期：2026-12-13。

## 已执行检查

- `bash -n` 检查工具包内全部 9 个 shell 脚本。
- Python AST、JSON、TOML 解析通过：8 个 Python 文件、2 个 JSON 文件和 1 个 TOML 文件。
- `node --check` 检查所有 `.mjs` 文件；Relay 诊断测试 3 项通过。
- Python unittest 共 15 项通过，覆盖配置路径回归、安装入口、更新回滚边界、Provider 配置、密钥权限和当前 Codex/Paseo CLI 配置解析；`tests/test_claude_path_links.py` 通过。
- 在 `bash -u` 下 source `lib/common.sh` 并读取 `PASEO_HOME`，得到 `/srv/paseo/.paseo`；配置脚本的目标路径检查通过。
- 构建器在 dirty worktree 下拒绝构建。干净 commit 的双重构建和 ZIP 校验由仓库根目录 `build-release.py` 执行；源码 commit、ZIP SHA-256 和工具版本记录在 ZIP 旁的 `.build-info.json` 中。

## 未执行检查

- 未在真实 Debian VPS 安装或启动服务；未访问真实模型 API、Relay 或执行配对。
- 未操作开发机真实 `/srv/paseo`、`/etc` 或 systemd。
