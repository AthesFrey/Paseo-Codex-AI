#!/usr/bin/env python3
"""Check current Paseo custom-provider config without live API calls."""
from __future__ import annotations

import importlib.util
import json
import os
import pty
import select
import signal
import stat
import time
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
GENERATOR = KIT / "lib/apply-model-config.py"
SELECTOR = KIT / "lib/model-selector.py"
TEMPLATES = KIT / "templates"
CLAUDE_URL = "https://claude.example.test"
MAIN_URL = "https://codex.example.test/v1"
CODEX_KEY = "local-codex-test-key-never-log"
CLAUDE_KEY = "local-claude-test-key-never-log"

spec = importlib.util.spec_from_file_location("model_selector", SELECTOR)
assert spec and spec.loader
model_selector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model_selector)


class ProviderConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(
            prefix="paseo-provider-test-", dir=os.environ.get("TMPDIR")
        )
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paseo_home = self.root / "paseo-home"
        self.paseo_home.mkdir()
        self.paseo_config = self.paseo_home / "config.json"
        shutil.copyfile(TEMPLATES / "paseo-config.json", self.paseo_config)
        self.paseo_config.chmod(0o600)
        self.main_selection = self.root / "main-selection.json"
        self.claude_selection = self.root / "claude-selection.json"
        self.main_selection.write_text(
            json.dumps({"models": [{"id": "codex-main"}], "default": "codex-main"}),
            encoding="utf-8",
        )
        self.claude_selection.write_text(
            json.dumps(
                {"models": [{"id": "claude-opus"}, {"id": "claude-sonnet"}], "default": "claude-opus"}
            ),
            encoding="utf-8",
        )
        self.codex_key = self.root / "codex.key"
        self.claude_key = self.root / "claude.key"
        self.codex_key.write_text(CODEX_KEY, encoding="utf-8")
        self.claude_key.write_text(CLAUDE_KEY, encoding="utf-8")
        self.codex_key.chmod(0o600)
        self.claude_key.chmod(0o600)

    def run_generator(self, base_url: str = MAIN_URL) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable, str(GENERATOR),
                "--paseo-config", str(self.paseo_config),
                "--main-selection", str(self.main_selection),
                "--base-url", base_url,
                "--codex-api-key-file", str(self.codex_key),
                "--claude-selection", str(self.claude_selection),
                "--claude-base-url", CLAUDE_URL,
                "--claude-api-key-file", str(self.claude_key),
            ],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_model_ids_are_ordered_unique_and_required(self) -> None:
        self.assertEqual(model_selector.parse_model_ids("claude-opus, claude-sonnet"), ["claude-opus", "claude-sonnet"])
        with self.assertRaises(model_selector.ModelSelectionError):
            model_selector.parse_model_ids("duplicate,duplicate")
        with self.assertRaises(model_selector.ModelSelectionError):
            model_selector.parse_model_ids("   ")

    def test_provider_urls_use_current_base_url_shapes(self) -> None:
        script = KIT / "02-configure.sh"
        function = subprocess.check_output(
            ["sed", "-n", "/^normalize_https_url()/,/^}/p", str(script)], text=True
        )
        command = ["bash", "-c", function + '\nnormalize_https_url "$1" "$2"', "normalize-url"]
        cases = [
            ("https://codex.example.test", "append-v1", "https://codex.example.test/v1"),
            ("https://codex.example.test/v1/", "append-v1", "https://codex.example.test/v1"),
            ("https://claude.example.test/v1/", "strip-v1", "https://claude.example.test"),
        ]
        for value, mode, expected in cases:
            result = subprocess.run([*command, value, mode], text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), expected)
        invalid = subprocess.run(
            [*command, "https://codex.example.test/v1/models", "append-v1"],
            text=True, capture_output=True, check=False,
        )
        self.assertNotEqual(invalid.returncode, 0)

    def test_secret_prompt_does_not_echo_and_keeps_file_private(self) -> None:
        configure = KIT / "02-configure.sh"
        extracted = subprocess.check_output(
            ["sed", "-n", "/^write_secret_prompt()/,/^}/p", str(configure)],
            text=True,
        )
        self.assertTrue(extracted)
        path = self.root / "prompt-key"
        path.touch(mode=0o600)
        script = extracted + '\nwrite_secret_prompt "$1" OPENAI_API_KEY\n'
        pid, terminal = pty.fork()
        if pid == 0:
            os.execve(
                "/bin/bash",
                ["bash", "-c", script, "secret-prompt-test", str(path)],
                {
                    "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                    "HOME": str(self.root),
                    "TMPDIR": str(self.root),
                },
            )
        output = bytearray()
        sent = False
        status = None
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            ready, _, _ = select.select([terminal], [], [], 0.1)
            if ready:
                try:
                    output.extend(os.read(terminal, 4096))
                except OSError:
                    break
                if not sent and b"OPENAI_API_KEY" in output:
                    os.write(terminal, CODEX_KEY.encode("ascii") + b"\n")
                    sent = True
            child, child_status = os.waitpid(pid, os.WNOHANG)
            if child:
                status = child_status
                break
        if status is None:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            _, status = os.waitpid(pid, 0)
        os.close(terminal)
        self.assertTrue(sent, output.decode(errors="replace"))
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, output.decode(errors="replace"))
        self.assertEqual(path.read_text(encoding="utf-8"), CODEX_KEY)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn(CODEX_KEY, output.decode(errors="replace"))

    def test_generator_writes_current_custom_provider_schema_and_keeps_keys_private(self) -> None:
        result = self.run_generator()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout + result.stderr
        self.assertNotIn(CODEX_KEY, output)
        self.assertNotIn(CLAUDE_KEY, output)

        config_text = self.paseo_config.read_text(encoding="utf-8")
        config = json.loads(config_text)
        self.assertEqual(self.paseo_config.stat().st_mode & 0o777, 0o600)
        providers = config["agents"]["providers"]
        self.assertFalse(providers["codex"]["enabled"])
        self.assertFalse(providers["claude"]["enabled"])
        codex = providers["hahaapi-codex"]
        claude = providers["hahaapi-claude"]
        self.assertEqual(codex["extends"], "codex")
        self.assertEqual(codex["env"]["OPENAI_BASE_URL"], MAIN_URL)
        self.assertEqual(codex["env"]["OPENAI_API_KEY"], CODEX_KEY)
        self.assertEqual([item["id"] for item in codex["models"]], ["codex-main"])
        self.assertEqual(codex["models"][0]["thinkingOptions"][-1]["id"], "max")
        self.assertEqual(claude["extends"], "claude")
        self.assertEqual(claude["env"], {"ANTHROPIC_BASE_URL": CLAUDE_URL, "ANTHROPIC_API_KEY": CLAUDE_KEY})
        self.assertEqual([item["id"] for item in claude["models"]], ["claude-opus", "claude-sonnet"])
        self.assertTrue(claude["models"][0]["isDefault"])
        self.assertFalse(claude["models"][1]["isDefault"])
        self.assertNotIn("thinkingOptions", claude["models"][0])
        self.assertEqual(
            config["agents"]["metadataGeneration"]["providers"],
            [{"provider": "hahaapi-codex", "model": "codex-main", "thinkingOptionId": "high"}],
        )

    def test_generator_rejects_invalid_path_or_insecure_secret_file(self) -> None:
        invalid_url = self.run_generator("https://codex.example.test/v1/models")
        self.assertNotEqual(invalid_url.returncode, 0)
        self.assertNotIn(CODEX_KEY, invalid_url.stdout + invalid_url.stderr)

        self.codex_key.chmod(0o644)
        insecure_secret = self.run_generator()
        self.assertNotEqual(insecure_secret.returncode, 0)
        self.assertNotIn(CODEX_KEY, insecure_secret.stdout + insecure_secret.stderr)

    def test_current_codex_cli_parses_environment_filter_config_when_available(self) -> None:
        cli = os.environ.get("PASEO_CODEX_CLI")
        if not cli:
            self.skipTest("Set PASEO_CODEX_CLI to the current official Codex CLI")
        codex_home = self.root / "codex-home"
        codex_home.mkdir()
        shutil.copyfile(TEMPLATES / "codex-config.toml", codex_home / "config.toml")
        (codex_home / "config.toml").chmod(0o600)
        checked = subprocess.run(
            [cli, "--strict-config", "--help"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            env={
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": str(self.root),
                "CODEX_HOME": str(codex_home),
            },
            check=False,
        )
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_current_paseo_cli_parses_generated_provider_configuration_when_available(self) -> None:
        cli = os.environ.get("PASEO_CLI_BIN")
        if not cli:
            self.skipTest("Set PASEO_CLI_BIN to the current official Paseo CLI")
        result = self.run_generator()
        self.assertEqual(result.returncode, 0, result.stderr)
        checked = subprocess.run(
            [cli, "daemon", "config", "get", "agents.providers", "--home", str(self.paseo_home)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.root)},
            check=False,
        )
        self.assertEqual(checked.returncode, 0, checked.stderr)
        parsed = json.loads(checked.stdout)
        providers = parsed["value"]
        self.assertEqual(providers["hahaapi-codex"]["extends"], "codex")
        self.assertEqual(providers["hahaapi-claude"]["extends"], "claude")
        self.assertEqual(providers["hahaapi-codex"]["env"]["OPENAI_API_KEY"], "[redacted]")
        self.assertEqual(providers["hahaapi-claude"]["env"]["ANTHROPIC_API_KEY"], "[redacted]")
        self.assertNotIn(CODEX_KEY, checked.stdout)
        self.assertNotIn(CLAUDE_KEY, checked.stdout)


if __name__ == "__main__":
    unittest.main()
