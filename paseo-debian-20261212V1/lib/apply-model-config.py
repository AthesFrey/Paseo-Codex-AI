#!/usr/bin/env python3
"""Write the current Paseo custom-provider configuration without logging secrets."""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


THINKING_OPTIONS = [
    {"id": "low", "label": "Low"},
    {"id": "medium", "label": "Medium"},
    {"id": "high", "label": "High", "isDefault": True},
    {"id": "xhigh", "label": "Extra High"},
    {"id": "max", "label": "Max"},
]


def load_selection(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    models = data.get("models")
    default = data.get("default")
    if not isinstance(models, list) or not models or not isinstance(default, str):
        raise ValueError("模型选择文件无效。")
    ids: list[str] = []
    for item in models:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            raise ValueError("模型选择文件包含无效 ID。")
        if item["id"] in ids:
            raise ValueError(f"模型选择文件包含重复 ID：{item['id']}")
        ids.append(item["id"])
    if default not in ids:
        raise ValueError("默认模型不在选择列表中。")
    return {"models": models, "default": default}


def read_secret(path: Path) -> str:
    if path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise ValueError("临时 API key 文件必须是权限 0600 的普通文件。")
    value = path.read_text(encoding="utf-8")
    if not value or not value.strip() or any(char in value for char in "\r\n\x00"):
        raise ValueError("API key 不能为空且不能包含换行/NUL。")
    return value


def validate_base_url(value: str, *, allow_v1: bool) -> None:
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
    )
    try:
        parsed.port
    except ValueError:
        valid = False
    if allow_v1:
        valid = valid and parsed.path.rstrip("/") == "/v1"
    else:
        valid = valid and parsed.path.rstrip("/") == ""
    if not valid:
        raise ValueError("API 地址格式无效。")


def model_entries(selection: dict, provider_label: str, *, codex: bool) -> list[dict]:
    entries = []
    for item in selection["models"]:
        model_id = item["id"]
        entry = {
            "id": model_id,
            "label": f"{model_id} ({provider_label})",
            "isDefault": model_id == selection["default"],
        }
        if codex:
            entry["thinkingOptions"] = [dict(option) for option in THINKING_OPTIONS]
        entries.append(entry)
    if sum(bool(item["isDefault"]) for item in entries) != 1:
        raise ValueError(f"{provider_label} 必须恰好有一个默认模型。")
    return entries


def atomic_write(path: Path, content: str) -> None:
    original = path.stat()
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent), text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.chown(temporary, original.st_uid, original.st_gid)
        os.chmod(temporary, stat.S_IMODE(original.st_mode))
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def apply(args: argparse.Namespace) -> None:
    validate_base_url(args.base_url, allow_v1=True)
    validate_base_url(args.claude_base_url, allow_v1=False)
    main_selection = load_selection(args.main_selection)
    claude_selection = load_selection(args.claude_selection)
    codex_key = read_secret(args.codex_api_key_file)
    claude_key = read_secret(args.claude_api_key_file)

    config_path = args.paseo_config
    config = json.loads(config_path.read_text(encoding="utf-8"))
    providers = config.setdefault("agents", {}).setdefault("providers", {})
    providers["codex"] = {"enabled": False}
    providers["claude"] = {"enabled": False}
    providers["hahaapi-codex"] = {
        "extends": "codex",
        "label": "HahaAPI Codex",
        "enabled": True,
        "env": {
            "OPENAI_BASE_URL": args.base_url,
            "OPENAI_API_KEY": codex_key,
        },
        "models": model_entries(main_selection, "HahaAPI", codex=True),
    }
    providers["hahaapi-claude"] = {
        "extends": "claude",
        "label": "HahaAPI Claude",
        "enabled": True,
        "env": {
            "ANTHROPIC_BASE_URL": args.claude_base_url,
            "ANTHROPIC_API_KEY": claude_key,
        },
        "models": model_entries(claude_selection, "Claude", codex=False),
    }
    config["agents"]["metadataGeneration"]["providers"] = [
        {
            "provider": "hahaapi-codex",
            "model": main_selection["default"],
            "thinkingOptionId": "high",
        }
    ]

    updated_json = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
    json.loads(updated_json)
    atomic_write(config_path, updated_json)

    print(
        f"MODEL_CONFIG_OK：主 API {len(main_selection['models'])} 个模型"
        f"（默认 {main_selection['default']}）。"
    )
    print(
        f"CLAUDE_CONFIG_OK：Claude {len(claude_selection['models'])} 个模型"
        f"（默认 {claude_selection['default']}）。"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paseo-config", required=True, type=Path)
    parser.add_argument("--main-selection", required=True, type=Path)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--codex-api-key-file", required=True, type=Path)
    parser.add_argument("--claude-selection", required=True, type=Path)
    parser.add_argument("--claude-base-url", required=True)
    parser.add_argument("--claude-api-key-file", required=True, type=Path)
    args = parser.parse_args()
    try:
        apply(args)
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"模型配置写入失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
