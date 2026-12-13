#!/usr/bin/env bash
# Configure the current Paseo custom providers and daemon.
set -Eeuo pipefail

source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/lib/common.sh"
require_install
umask 022

normalize_https_url() {
  local value="$1" version_mode="${2:-append-v1}"
  if ! python3 - "$value" "$version_mode" <<'PY'
import sys
from urllib.parse import urlsplit

value, version_mode = sys.argv[1:]
try:
    parsed = urlsplit(value)
    valid = (
        parsed.scheme == "https"
        and bool(parsed.netloc)
        and bool(parsed.hostname)
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and not any(char.isspace() for char in value)
        and not any(char in value for char in "\\\"'")
        and parsed.path.rstrip("/") in (("", "/v1") if version_mode in ("append-v1", "strip-v1") else ())
    )
    parsed.port
except ValueError:
    valid = False
if not valid:
    raise SystemExit(1)
PY
  then
    return 1
  fi
  while [[ "$value" == */ ]]; do value="${value%/}"; done
  case "$version_mode" in
    append-v1)
      [[ "$value" == */v1 ]] || value="$value/v1"
      ;;
    strip-v1)
      [[ "$value" == */v1 ]] && value="${value%/v1}"
      ;;
    *)
      echo 'URL 规范化模式无效。' >&2
      return 64
      ;;
  esac
  printf '%s\n' "$value"
}

write_secret_prompt() {
  local path="$1" name="$2"
  SECRET_PATH="$path" SECRET_NAME="$name" python3 - <<'PY'
import getpass
import os
import warnings
from pathlib import Path

warnings.simplefilter("error", getpass.GetPassWarning)
value = getpass.getpass(f"输入 {os.environ['SECRET_NAME']}（不回显）：")
if not value.strip() or any(char in value for char in "\r\n\x00"):
    raise SystemExit("API key 不能为空且不能包含换行/NUL；未写入。")
path = Path(os.environ["SECRET_PATH"])
path.write_text(value, encoding="utf-8")
os.chmod(path, 0o600)
print("API key 已安全读取，未显示内容。")
PY
}

[[ ! -e "$PASEO_ETC/.configured" ]] || {
  echo '此安装已完成；如需全新覆盖，请重新执行 install.sh --force。' >&2
  exit 1
}

install -d -o root -g root -m 0700 "$PASEO_ETC"
install -o root -g root -m 0644 "$PASEO_KIT/templates/runtime.env" "$PASEO_ETC/runtime.env"
install -o paseo -g paseo -m 0644 "$PASEO_KIT/templates/AGENTS.md" "$PASEO_CODEX_HOME/AGENTS.md"
install -o paseo -g paseo -m 0600 "$PASEO_KIT/templates/codex-config.toml" "$PASEO_CODEX_HOME/config.toml"
install -o paseo -g paseo -m 0600 "$PASEO_KIT/templates/paseo-config.json" "$PASEO_HOME/config.json"

if ! IFS= read -r -p '输入 Codex 主 API 地址（HTTPS，可省略末尾 /v1）： ' base_url </dev/tty; then
  echo '无法从当前终端读取主 API 地址；未启动服务。' >&2
  exit 1
fi
if ! base_url="$(normalize_https_url "$base_url" append-v1)"; then
  echo 'Codex 主 API 地址必须是 HTTPS URL，路径只能为空或 /v1。' >&2
  exit 1
fi

echo '不会自动查询主 API 模型列表；请手动输入要导入的模型名称。'
main_selection="$(python3 "$PASEO_KIT/lib/model-selector.py" --label '主 API')"

if ! IFS= read -r -p '输入 Claude 中转 API 根地址（HTTPS，可带末尾 /v1）： ' claude_base_url </dev/tty; then
  echo '无法从当前终端读取 Claude 中转地址；未启动服务。' >&2
  exit 1
fi
if ! claude_base_url="$(normalize_https_url "$claude_base_url" strip-v1)"; then
  echo 'Claude 中转地址必须是 HTTPS URL，路径只能为空或 /v1。' >&2
  exit 1
fi
echo '不会自动查询 Claude 中转的模型列表；请手动输入要导入的模型名称。'
claude_selection="$(python3 "$PASEO_KIT/lib/model-selector.py" --label 'Claude')"

selection_dir="$PASEO_CACHE_ROOT/tmp"
install -d -o paseo -g paseo -m 0700 "$selection_dir"
main_selection_file="$(mktemp "$selection_dir/paseo-main-models.XXXXXX")"
claude_selection_file="$(mktemp "$selection_dir/paseo-claude-models.XXXXXX")"
codex_key_file="$(mktemp "$selection_dir/paseo-codex-key.XXXXXX")"
claude_key_file="$(mktemp "$selection_dir/paseo-claude-key.XXXXXX")"
selection_files=("$main_selection_file" "$claude_selection_file" "$codex_key_file" "$claude_key_file")
cleanup_selection_files() {
  rm -f -- "${selection_files[@]}"
}
trap cleanup_selection_files EXIT
printf '%s\n' "$main_selection" >"$main_selection_file"
printf '%s\n' "$claude_selection" >"$claude_selection_file"
chmod 0600 "${selection_files[@]}"
write_secret_prompt "$codex_key_file" OPENAI_API_KEY
write_secret_prompt "$claude_key_file" ANTHROPIC_API_KEY

python3 "$PASEO_KIT/lib/apply-model-config.py" \
  --paseo-config "$PASEO_HOME/config.json" \
  --main-selection "$main_selection_file" \
  --base-url "$base_url" \
  --codex-api-key-file "$codex_key_file" \
  --claude-selection "$claude_selection_file" \
  --claude-base-url "$claude_base_url" \
  --claude-api-key-file "$claude_key_file"

python3 - <<'PY'
import shlex
from pathlib import Path

lines = Path('/etc/paseo/runtime.env').read_text(encoding='utf-8').splitlines()
profile = ['# Paseo service environment; credentials are stored in provider settings.']
for line in lines:
    if not line or line.startswith('#'):
        continue
    key, value = line.split('=', 1)
    profile.append(f'export {key}={shlex.quote(value)}')
Path('/srv/paseo/.profile').write_text('\n'.join(profile) + '\n', encoding='utf-8')
PY
chown paseo:paseo /srv/paseo/.profile
chmod 0600 /srv/paseo/.profile

python3 - <<'PY'
import json
from pathlib import Path

config = json.loads(Path('/srv/paseo/.paseo/config.json').read_text(encoding='utf-8'))
assert config['daemon']['listen'] == '127.0.0.1:6767'
assert config['daemon']['relay']['enabled'] is True
assert config['daemon']['relay']['useTls'] is True
assert config['daemon']['relay']['publicUseTls'] is True
codex = config['agents']['providers']['hahaapi-codex']
claude = config['agents']['providers']['hahaapi-claude']
assert codex['extends'] == 'codex' and codex['env']['OPENAI_API_KEY']
assert codex['env']['OPENAI_BASE_URL'].startswith('https://')
assert len(codex['models']) and sum(item.get('isDefault', False) for item in codex['models']) == 1
assert claude['extends'] == 'claude' and claude['env']['ANTHROPIC_API_KEY']
assert claude['env']['ANTHROPIC_BASE_URL'].startswith('https://')
assert not claude['env']['ANTHROPIC_BASE_URL'].endswith('/v1')
assert len(claude['models']) and sum(item.get('isDefault', False) for item in claude['models']) == 1
assert config['agents']['metadataGeneration']['providers'][0]['provider'] == 'hahaapi-codex'
PY

paseo_bin="$PASEO_ROOT/apps/node_modules/.bin/paseo"
if ! run_as_paseo "$paseo_bin" daemon set-password --home "$PASEO_HOME" </dev/tty; then
  echo 'Paseo 本机管理密码设置失败；未启动服务。' >&2
  exit 1
fi

echo '使用当前 Paseo CLI 重新解析 v1 配置。'
run_as_paseo "$paseo_bin" daemon config get --home "$PASEO_HOME" >/dev/null
run_as_paseo "$PASEO_CODEX_BIN" --strict-config --help >/dev/null
run_as_paseo "$PASEO_CODEX_BIN" app-server --help >/dev/null

install -o root -g root -m 0644 "$PASEO_KIT/templates/paseo.service" /etc/systemd/system/paseo.service
systemd-analyze verify /etc/systemd/system/paseo.service
systemctl daemon-reload
systemctl enable paseo.service
systemctl restart paseo.service

if python3 "$PASEO_KIT/lib/local-check.py" --wait; then
  install -o root -g root -m 0644 /dev/null "$PASEO_ETC/.configured"
  echo 'STEP2_OK：Paseo daemon、当前 Provider 配置和本机 health 检查通过。'
else
  systemctl --no-pager --full status paseo.service || true
  journalctl -u paseo.service -n 40 --no-pager
  exit 1
fi
