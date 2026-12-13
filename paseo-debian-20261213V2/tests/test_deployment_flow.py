#!/usr/bin/env python3
"""Check V2 entrypoint order, configuration paths and managed-resource boundaries."""
from pathlib import Path
import re
import stat
import subprocess
import unittest


KIT = Path(__file__).resolve().parents[1]


class DeploymentFlowTests(unittest.TestCase):
    def test_installer_preserves_multistep_order_and_force_argument(self) -> None:
        script = (KIT / "install.sh").read_text(encoding="utf-8")
        steps = [
            'bash "$package_source/00-firewall-relay-check.sh"',
            'bash "$package_source/01-install.sh" "${install_args[@]}"',
            'bash "$KIT_TARGET/02-configure.sh"',
            'bash "$KIT_TARGET/03-pair.sh"',
        ]
        positions = [script.index(step) for step in steps]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('[[ "$force" == true ]] && install_args+=(--force)', script)
        self.assertIn("paseo-debian-20261213V2", script)

    def test_updater_uses_state_format_and_allows_component_version_drift(self) -> None:
        script = (KIT / "98-update.sh").read_text(encoding="utf-8")
        self.assertIn("STATE_FORMAT='1'", script)
        self.assertIn('[[ "$(state_value state_format)" == "$STATE_FORMAT" ]]', script)
        for component in ("node", "npm", "paseo", "codex", "claude", "uv"):
            self.assertIsNone(re.search(rf"state_value\s+{component}\b", script))
        self.assertIsNone(re.search(r"state_value\s+release\b", script))
        self.assertIn('CODEX_RELEASE=latest', script)
        self.assertIn('"$claude_installer" latest', script)
        self.assertIn('restore_codex_state || rollback_status=1', script)
        self.assertIn('restore_claude_state || rollback_status=1', script)
        stop = script.index('systemctl stop paseo.service', script.index('transaction_started=yes') - 300)
        codex_install = script.index('/bin/sh "$codex_installer"', stop)
        claude_install = script.index('"$claude_installer" latest', codex_install)
        runtime_switch = script.index('mv -- "$NODE_ROOT" "$backup/node"', claude_install)
        relay_check = script.index('"$PASEO_KIT/lib/relay-check.mjs"', runtime_switch)
        self.assertLess(stop, codex_install)
        self.assertLess(codex_install, claude_install)
        self.assertLess(claude_install, runtime_switch)
        self.assertLess(runtime_switch, relay_check)

    def test_paseo_home_is_defined_under_nounset(self) -> None:
        common = KIT / "lib/common.sh"
        result = subprocess.run(
            [
                "bash", "-u", "-c",
                'source "$1"; printf \'%s/config.json\\n\' "$PASEO_HOME"',
                "test", str(common),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "/srv/paseo/.paseo/config.json\n")
        self.assertIn('PASEO_HOME="$PASEO_HOME"', common.read_text(encoding="utf-8"))
        configure = (KIT / "02-configure.sh").read_text(encoding="utf-8")
        self.assertIn('"$PASEO_HOME/config.json"', configure)

    def test_unsupported_state_format_requires_full_reinstall(self) -> None:
        updater = (KIT / "98-update.sh").read_text(encoding="utf-8")
        installer = (KIT / "install.sh").read_text(encoding="utf-8")
        self.assertIn("state_format=$PASEO_STATE_FORMAT", (KIT / "01-install.sh").read_text(encoding="utf-8"))
        self.assertIn("--force", (KIT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("状态格式不受支持", updater)
        self.assertIn('install_args+=(--force)', installer)

    def test_all_shell_files_are_executable_for_zip_installs(self) -> None:
        shell_files = list(KIT.rglob("*.sh"))
        self.assertTrue(shell_files)
        for path in shell_files:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o755, path)

    def test_systemd_starts_native_cli_with_runtime_environment(self) -> None:
        unit = (KIT / "templates/paseo.service").read_text(encoding="utf-8")
        runtime = (KIT / "templates/runtime.env").read_text(encoding="utf-8")
        self.assertIn("User=paseo", unit)
        self.assertIn("Group=paseo", unit)
        self.assertIn("WorkingDirectory=/srv/proj", unit)
        self.assertIn(
            "ExecStart=/srv/paseo/runtime/node/bin/node /srv/paseo/runtime/apps/node_modules/@getpaseo/cli/bin/paseo daemon run --home /srv/paseo/.paseo",
            unit,
        )
        self.assertEqual(unit.count("EnvironmentFile="), 1)
        self.assertIn("EnvironmentFile=/etc/paseo/runtime.env", unit)
        self.assertNotIn("docker", unit.lower())
        self.assertNotIn("API_KEY", runtime)
        for required_path in (
            "/srv/paseo/runtime/apps/node_modules/.bin",
            "/srv/paseo/runtime/node/bin",
            "/srv/paseo/tools/bin",
            "/usr/bin",
        ):
            self.assertIn(required_path, runtime)

    def test_uninstall_dry_run_precedes_service_stop_and_deletion(self) -> None:
        script = (KIT / "99-uninstall.sh").read_text(encoding="utf-8")
        dry_run = script.index('if [[ "$mode" == dry-run ]]')
        stop = script.index('if systemctl is-active --quiet paseo.service')
        deletion = script.index('rm -rf -- /etc/paseo /srv/paseo/runtime')
        self.assertLess(dry_run, stop)
        self.assertLess(stop, deletion)


if __name__ == "__main__":
    unittest.main()
