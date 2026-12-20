#!/usr/bin/env python3
"""Verify the Paseo runtime, custom providers, service and health endpoint."""
from __future__ import annotations

import json
import os
import pwd
import re
import stat
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

PACKAGE_ID = "paseo-debian"
STATE_FORMAT = "2"
RUNTIME = Path("/srv/paseo/runtime")
PASEO_HOME = Path("/srv/paseo/.paseo")
PASSWORD_FILE = PASEO_HOME / "daemon-password.env"
PASEO_RUNTIME_DIR = Path("/srv/paseo/cache/runtime")
CODEX_HOME = Path("/srv/paseo/.codex")
CODEX_BIN = Path("/srv/paseo/tools/bin/codex")
CLAUDE_HOME = Path("/srv/paseo/.local/share/claude")
CLAUDE_LOCAL_BIN = Path("/srv/paseo/.local/bin/claude")
CLAUDE_BIN = Path("/srv/paseo/tools/bin/claude")
RUNTIME_PATH = (
    f"{RUNTIME}/apps/node_modules/.bin:{RUNTIME}/node/bin:{RUNTIME}/uv/bin:"
    "/srv/paseo/tools/bin:/srv/paseo/tools/cargo/bin:/srv/paseo/tools/go/bin:"
    "/usr/local/bin:/usr/bin:/bin"
)
CACHE_DIRS = (
    "/srv/paseo/cache",
    "/srv/paseo/cache/tmp",
    "/srv/paseo/cache/runtime",
    "/srv/paseo/cache/npm-paseo",
    "/srv/paseo/cache/pip",
    "/srv/paseo/cache/uv",
    "/srv/paseo/cache/gomod",
    "/srv/paseo/cache/go-build",
    "/srv/paseo/cache/ms-playwright",
)


def run(*args: str) -> str:
    return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=30).strip()


def run_as_paseo(*args: str) -> str:
    return subprocess.check_output(
        (
            "runuser", "-u", "paseo", "--", "env", "-i",
            "HOME=/srv/paseo", "USER=paseo", "LOGNAME=paseo", "SHELL=/bin/bash",
            "CODEX_HOME=/srv/paseo/.codex", "PASEO_HOME=/srv/paseo/.paseo",
            "TMPDIR=/srv/paseo/cache/tmp", "XDG_CACHE_HOME=/srv/paseo/cache",
            "XDG_RUNTIME_DIR=/srv/paseo/cache/runtime",
            "npm_config_cache=/srv/paseo/cache/npm-paseo",
            "npm_config_prefix=/srv/paseo/tools", "npm_config_userconfig=/dev/null",
            "npm_config_registry=https://registry.npmjs.org/", f"PATH={RUNTIME_PATH}",
            *args,
        ),
        text=True,
        stderr=subprocess.DEVNULL,
        cwd="/srv/proj",
        timeout=30,
    ).strip()


def assert_owner_mode(path: Path | str, owner: int | str, group: int | str, mode: int) -> None:
    path = Path(path)
    assert not path.is_symlink(), f"不允许使用符号链接：{path}"
    info = path.stat()
    expected_uid = pwd.getpwnam(owner).pw_uid if isinstance(owner, str) else owner
    expected_gid = pwd.getpwnam(group).pw_gid if isinstance(group, str) else group
    assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (
        expected_uid, expected_gid, mode,
    ), f"权限或属主异常：{path}"


def read_state() -> dict[str, str]:
    path = RUNTIME / ".install-complete"
    assert_owner_mode(path, 0, 0, 0o644)
    state: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        assert separator and key and "\n" not in value and "\r" not in value
        state[key] = value
    assert state.get("package") == PACKAGE_ID, "安装记录工具包身份错误"
    assert state.get("state_format") == STATE_FORMAT, "安装状态格式不受支持"
    assert state.get("password_file") == str(PASSWORD_FILE), "安装记录 daemon password 路径错误"
    return state


def parse_environment(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        assert separator and key and "API_KEY" not in key and "PASSWORD" not in key
        result[key] = value
    return result


def assert_model_catalog(provider: dict, label: str, *, codex: bool) -> str:
    models = provider.get("models")
    assert isinstance(models, list) and models, f"{label} 模型列表为空"
    ids = [model.get("id") for model in models]
    assert all(isinstance(model_id, str) and model_id for model_id in ids), f"{label} 模型 ID 无效"
    assert len(ids) == len(set(ids)), f"{label} 模型 ID 重复"
    defaults = [model for model in models if model.get("isDefault") is True]
    assert len(defaults) == 1, f"{label} 必须恰好有一个默认模型"
    for model in models:
        assert isinstance(model.get("label"), str) and model["label"], f"{label} 模型标签缺失"
        if codex:
            options = model.get("thinkingOptions")
            assert isinstance(options, list) and options, f"{label} thinking options 缺失"
            assert sum(option.get("isDefault") is True for option in options) == 1
        else:
            assert "thinkingOptions" not in model, f"{label} 不应包含 Codex thinking options"
    return defaults[0]["id"]


def read_claude_version(output: str) -> str:
    version = re.search(r"(?<![\d.])([0-9]+\.[0-9]+\.[0-9]+)(?![\d.])", output)
    assert "Claude Code" in output and version, "无法读取 Claude Code 版本"
    return version.group(1)


def check_once() -> None:
    assert os.geteuid() == 0, "本地验收必须由 root 执行"
    state = read_state()

    props = dict(
        line.split("=", 1)
        for line in run(
            "systemctl", "--no-pager", "show", "paseo.service",
            "-p", "ActiveState", "-p", "User", "-p", "Group",
            "-p", "WorkingDirectory", "-p", "FragmentPath",
        ).splitlines()
    )
    assert props.get("ActiveState") == "active", "Paseo service is not active"
    assert props.get("User") == "paseo" and props.get("Group") == "paseo", "Service user/group mismatch"
    assert props.get("WorkingDirectory") == "/srv/proj", "Service working directory mismatch"
    assert props.get("FragmentPath") == "/etc/systemd/system/paseo.service", "Unexpected systemd unit path"

    unit_path = Path("/etc/systemd/system/paseo.service")
    unit = unit_path.read_text(encoding="utf-8")
    assert_owner_mode(unit_path, 0, 0, 0o644)
    run("systemd-analyze", "verify", str(unit_path))
    for required in (
        "Description=Paseo Relay daemon", "User=paseo", "Group=paseo",
        "WorkingDirectory=/srv/proj", "EnvironmentFile=/etc/paseo/runtime.env",
        "EnvironmentFile=/srv/paseo/.paseo/daemon-password.env",
        "/srv/paseo/runtime/node/bin/node /srv/paseo/runtime/apps/node_modules/@getpaseo/cli/bin/paseo daemon run --home /srv/paseo/.paseo",
        "NoNewPrivileges=true", "ProtectSystem=strict", "ProtectHome=true", "PrivateTmp=true",
    ):
        assert required in unit, f"systemd unit 缺少当前部署项：{required}"
    assert "docker run" not in unit.lower() and "docker exec" not in unit.lower()

    runtime_env_path = Path("/etc/paseo/runtime.env")
    assert_owner_mode(runtime_env_path, 0, 0, 0o644)
    service_env = parse_environment(runtime_env_path)
    expected_env = {
        "HOME": "/srv/paseo", "CODEX_HOME": str(CODEX_HOME),
        "PASEO_HOME": str(PASEO_HOME), "TMPDIR": "/srv/paseo/cache/tmp",
        "XDG_CACHE_HOME": "/srv/paseo/cache", "npm_config_cache": "/srv/paseo/cache/npm-paseo",
        "XDG_RUNTIME_DIR": str(PASEO_RUNTIME_DIR),
        "npm_config_prefix": "/srv/paseo/tools", "UV_CACHE_DIR": "/srv/paseo/cache/uv",
        "UV_PYTHON_INSTALL_DIR": "/srv/paseo/tools/python", "UV_TOOL_DIR": "/srv/paseo/tools/uv",
        "UV_TOOL_BIN_DIR": "/srv/paseo/tools/bin", "PIP_CACHE_DIR": "/srv/paseo/cache/pip",
        "CARGO_HOME": "/srv/paseo/tools/cargo", "RUSTUP_HOME": "/srv/paseo/tools/rustup",
        "GOPATH": "/srv/paseo/tools/go", "GOMODCACHE": "/srv/paseo/cache/gomod",
        "GOCACHE": "/srv/paseo/cache/go-build", "PLAYWRIGHT_BROWSERS_PATH": "/srv/paseo/cache/ms-playwright",
    }
    for key, value in expected_env.items():
        assert service_env.get(key) == value, f"runtime.env 缺少或错误：{key}"
    for path in (f"{RUNTIME}/apps/node_modules/.bin", f"{RUNTIME}/node/bin", f"{RUNTIME}/uv/bin", "/srv/paseo/tools/bin"):
        assert path in service_env.get("PATH", ""), f"PATH 缺少运行时目录：{path}"
    assert not any("API_KEY" in name or "PASSWORD" in name for name in service_env)
    assert "PASEO_PASSWORD" not in runtime_env_path.read_text(encoding="utf-8")

    assert_owner_mode("/etc/paseo", 0, 0, 0o700)
    assert_owner_mode(RUNTIME, 0, 0, 0o755)
    assert_owner_mode(PASEO_HOME, "paseo", "paseo", 0o700)
    assert_owner_mode(PASSWORD_FILE, "paseo", "paseo", 0o600)
    password_lines = PASSWORD_FILE.read_text(encoding="utf-8").splitlines()
    assert len(password_lines) == 1 and password_lines[0].startswith("PASEO_PASSWORD=")
    assert password_lines[0].split("=", 1)[1] and not any(
        char.isspace() for char in password_lines[0].split("=", 1)[1]
    )
    assert_owner_mode(CODEX_HOME, "paseo", "paseo", 0o700)
    assert not CLAUDE_HOME.is_symlink(), f"Claude Code 路径不允许是符号链接：{CLAUDE_HOME}"
    claude_home_stat = CLAUDE_HOME.stat()
    paseo_uid = pwd.getpwnam("paseo").pw_uid
    paseo_gid = pwd.getpwnam("paseo").pw_gid
    assert (claude_home_stat.st_uid, claude_home_stat.st_gid) == (paseo_uid, paseo_gid)
    assert not (stat.S_IMODE(claude_home_stat.st_mode) & 0o022), "Claude Code 目录不能由 group/other 写入"
    assert_owner_mode("/srv/paseo/worktrees", "paseo", "paseo", 0o700)
    assert_owner_mode("/srv/paseo/tools", "paseo", "paseo", 0o700)
    assert_owner_mode("/srv/paseo/tools/bin", "paseo", "paseo", 0o700)
    for path in CACHE_DIRS:
        assert_owner_mode(path, "paseo", "paseo", 0o700)
    run_as_paseo("/usr/bin/test", "-x", "/srv/proj")
    run_as_paseo("/usr/bin/test", "-w", "/srv/proj")
    assert_owner_mode(CODEX_HOME / "config.toml", "paseo", "paseo", 0o600)
    codex_config_text = (CODEX_HOME / "config.toml").read_text(encoding="utf-8")
    codex_config = tomllib.loads(codex_config_text)
    filters = codex_config["shell_environment_policy"]["filters"]
    assert filters.get("OPENAI_API_KEY") == "exclude"
    assert filters.get("ANTHROPIC_API_KEY") == "exclude"
    assert filters.get("PASEO_PASSWORD") == "exclude"
    assert_owner_mode(PASEO_HOME / "config.json", "paseo", "paseo", 0o600)

    package = json.loads((RUNTIME / "apps/package.json").read_text(encoding="utf-8"))
    lock = json.loads((RUNTIME / "apps/package-lock.json").read_text(encoding="utf-8"))
    assert package.get("dependencies", {}).get("@getpaseo/cli") == "latest"
    assert lock["packages"][""]["dependencies"].get("@getpaseo/cli") == "latest"
    assert not (RUNTIME / "apps/.npmrc").exists()
    paseo_package = json.loads((RUNTIME / "apps/node_modules/@getpaseo/cli/package.json").read_text(encoding="utf-8"))
    assert paseo_package["version"]
    assert state.get("paseo")
    expected_paseo_version = paseo_package["version"]
    required_paseo_packages = {"cli", "client", "protocol", "server", "relay"}
    found_paseo_packages = set()
    for package_path in (RUNTIME / "apps/node_modules").rglob("package.json"):
        if package_path.parent.parent.name != "@getpaseo":
            continue
        package_data = json.loads(package_path.read_text(encoding="utf-8"))
        package_name = package_data.get("name", "")
        if package_name.startswith("@getpaseo/"):
            found_paseo_packages.add(package_name.split("/", 1)[1])
            assert package_data.get("version") == expected_paseo_version, (
                f"@getpaseo 核心包版本不一致：{package_name}"
            )
    assert required_paseo_packages <= found_paseo_packages

    versions = {
        "node": run_as_paseo(f"{RUNTIME}/node/bin/node", "--version"),
        "npm": run_as_paseo(f"{RUNTIME}/node/bin/npm", "--version"),
        "paseo": run_as_paseo(f"{RUNTIME}/apps/node_modules/.bin/paseo", "--version"),
        "codex": run_as_paseo(str(CODEX_BIN), "--version"),
        "claude": run_as_paseo(str(CLAUDE_BIN), "--version"),
        "uv": run_as_paseo(f"{RUNTIME}/uv/bin/uv", "--version"),
    }
    read_claude_version(versions["claude"])
    assert re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", versions["node"]), "Node.js 版本无效"
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", versions["npm"]), "npm 版本无效"
    assert versions["paseo"] == expected_paseo_version, "Paseo CLI 与实际包版本不一致"
    assert re.fullmatch(r"codex-cli [0-9]+\.[0-9]+\.[0-9]+", versions["codex"]), "Codex 版本无效"
    assert re.match(r"uv [0-9]+\.[0-9]+\.[0-9]+(?:\s|$)", versions["uv"]), "uv 版本无效"
    for key, value in versions.items():
        assert value, f"{key} CLI 未报告版本信息"

    assert CODEX_BIN.is_symlink()
    assert CODEX_BIN.lstat().st_uid == paseo_uid
    codex_target = CODEX_BIN.resolve()
    assert str(codex_target).startswith(f"{CODEX_HOME}/") and codex_target.is_file()
    assert os.access(codex_target, os.X_OK)
    run_as_paseo(str(CODEX_BIN), "--strict-config", "--help")
    run_as_paseo(str(CODEX_BIN), "app-server", "--help")
    assert CLAUDE_BIN.is_symlink() and os.readlink(CLAUDE_BIN) == str(CLAUDE_LOCAL_BIN)
    assert CLAUDE_BIN.lstat().st_uid == paseo_uid
    assert CLAUDE_LOCAL_BIN.is_symlink() and CLAUDE_LOCAL_BIN.lstat().st_uid == paseo_uid
    assert str(CLAUDE_LOCAL_BIN.resolve()).startswith(f"{CLAUDE_HOME}/")
    assert os.access(CLAUDE_LOCAL_BIN, os.X_OK)

    config_path = PASEO_HOME / "config.json"
    run_as_paseo(f"{RUNTIME}/apps/node_modules/.bin/paseo", "daemon", "config", "get", "--home", str(PASEO_HOME))
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config.get("$schema") == "https://paseo.sh/schemas/paseo.config.v1.json"
    assert config.get("version") == 1
    daemon = config["daemon"]
    assert daemon["listen"] == "127.0.0.1:6767"
    assert not daemon.get("auth", {}).get("password"), "config.json 不得保存 daemon password"
    assert daemon["relay"]["enabled"] and daemon["relay"]["useTls"] and daemon["relay"]["publicUseTls"]
    assert daemon["relay"].get("requireProtectedSecurity") is True
    assert config["worktrees"]["root"] == "/srv/paseo/worktrees"
    assert config["features"]["webUi"]["enabled"] is False
    assert config["features"]["dictation"]["enabled"] is True
    assert config["features"]["voiceMode"]["enabled"] is False

    providers = config["agents"]["providers"]
    assert providers["codex"]["enabled"] is False and providers["claude"]["enabled"] is False
    codex_provider = providers["hahaapi-codex"]
    claude_provider = providers["hahaapi-claude"]
    assert codex_provider["extends"] == "codex" and codex_provider["enabled"] is True
    assert claude_provider["extends"] == "claude" and claude_provider["enabled"] is True
    primary_default = assert_model_catalog(codex_provider, "主 API", codex=True)
    assert_model_catalog(claude_provider, "Claude", codex=False)
    codex_env = codex_provider["env"]
    claude_env = claude_provider["env"]
    assert codex_env["OPENAI_BASE_URL"].startswith("https://") and codex_env["OPENAI_BASE_URL"].endswith("/v1")
    assert len(codex_env["OPENAI_API_KEY"]) > 2
    assert claude_env["ANTHROPIC_BASE_URL"].startswith("https://")
    assert not claude_env["ANTHROPIC_BASE_URL"].endswith("/v1")
    assert len(claude_env["ANTHROPIC_API_KEY"]) > 2
    assert config["agents"]["metadataGeneration"]["providers"] == [
        {"provider": "hahaapi-codex", "model": primary_default, "thinkingOptionId": "high"}
    ]

    listeners = run("ss", "-H", "-lnt", "sport = :6767").splitlines()
    assert listeners and all(line.split()[3] == "127.0.0.1:6767" for line in listeners), "6767 must only listen on 127.0.0.1"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open("http://127.0.0.1:6767/api/health", timeout=3) as response:
        assert response.status == 200
        json.loads(response.read())

    kit_root = Path(__file__).resolve().parents[1]
    for path in list(kit_root.glob("*.sh")) + list((kit_root / "templates").glob("*.service")):
        text = path.read_text(encoding="utf-8").lower()
        assert "docker exec" not in text and "docker run" not in text


seconds = 60 if "--wait" in sys.argv else 0
deadline = time.monotonic() + seconds
while True:
    try:
        check_once()
        print("LOCAL_OK：安装状态、运行时命令、当前 Provider 配置、权限、systemd、回环监听与 health 检查通过。")
        break
    except Exception:
        if time.monotonic() >= deadline:
            print("LOCAL_CHECK_FAILED：本机部署验收未通过；检查 systemctl status 与 journalctl，勿输出密钥。", file=sys.stderr)
            sys.exit(1)
        time.sleep(2)
