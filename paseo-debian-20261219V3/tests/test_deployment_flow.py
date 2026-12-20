#!/usr/bin/env python3
"""Check V3 entrypoint order, configuration paths and managed-resource boundaries."""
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
        self.assertIn("paseo-debian-20261219V3", script)

    def test_updater_requires_v3_layout_and_allows_component_version_drift(self) -> None:
        script = (KIT / "98-update.sh").read_text(encoding="utf-8")
        self.assertIn("STATE_FORMAT='2'", script)
        self.assertIn('[[ "$(state_value state_format)" == "$STATE_FORMAT" ]]', script)
        self.assertIn('readonly PACKAGE_RELEASE=\'paseo-debian-20261219V3\'', script)
        self.assertIn('"$PASSWORD_FILE"', script)
        self.assertIn("verify_protected_files || rollback_status=1", script)
        self.assertIn("validate_paseo_package_versions", script)
        self.assertIn('readonly PACKAGE_VERSION=\'3.0.0\'', script)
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

    def test_force_install_rejects_symlinked_managed_path_ancestors(self) -> None:
        installer = (KIT / "01-install.sh").read_text(encoding="utf-8")
        guard = installer.index("managed_path_ancestors[@]")
        destructive = installer.index('rm -rf -- "$PASEO_ROOT"')
        self.assertLess(guard, destructive)
        ancestor_block = installer[installer.index("managed_path_ancestors=("):guard]
        for path in (
            "/srv/paseo", "/srv/paseo/tools", "/srv/paseo/.local/share",
            "/srv/paseo/cache/tmp", "/srv/proj", "/etc/systemd/system",
        ):
            self.assertIn(path, ancestor_block)

    def test_all_shell_files_are_executable_for_zip_installs(self) -> None:
        shell_files = list(KIT.glob("*.sh")) + list((KIT / "lib").glob("*.sh"))
        self.assertTrue(shell_files)
        for path in shell_files:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o755, path)

    def test_systemd_starts_native_cli_with_runtime_environment(self) -> None:
        unit = (KIT / "templates/paseo.service").read_text(encoding="utf-8")
        runtime = (KIT / "templates/runtime.env").read_text(encoding="utf-8")
        common = (KIT / "lib/common.sh").read_text(encoding="utf-8")
        self.assertIn("User=paseo", unit)
        self.assertIn("Group=paseo", unit)
        self.assertIn("WorkingDirectory=/srv/proj", unit)
        self.assertIn(
            "ExecStart=/srv/paseo/runtime/node/bin/node /srv/paseo/runtime/apps/node_modules/@getpaseo/cli/bin/paseo daemon run --home /srv/paseo/.paseo",
            unit,
        )
        self.assertEqual(unit.count("EnvironmentFile="), 2)
        self.assertIn("EnvironmentFile=/etc/paseo/runtime.env", unit)
        self.assertIn("EnvironmentFile=/srv/paseo/.paseo/daemon-password.env", unit)
        self.assertIn("XDG_RUNTIME_DIR=/srv/paseo/cache/runtime", runtime)
        self.assertIn("PASEO_CACHE_DIRS=(tmp runtime", common)
        config = (KIT / "templates/paseo-config.json").read_text(encoding="utf-8")
        self.assertIn('"requireProtectedSecurity": true', config)
        self.assertNotIn('"password"', config)
        self.assertNotIn("docker", unit.lower())
        self.assertNotIn("/srv/paseo/.profile", unit)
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

    def test_configure_uses_env_managed_password_without_cli_password_command(self) -> None:
        configure = (KIT / "02-configure.sh").read_text(encoding="utf-8")
        self.assertIn('daemon-password.py', configure)
        self.assertNotIn('daemon set-password', configure)
        self.assertNotIn('PASEO_PASSWORD=', configure)
        helper = (KIT / "lib/daemon-password.py").read_text(encoding="utf-8")
        self.assertIn('secrets.token_hex(32)', helper)
        self.assertIn('os.fchmod(stream.fileno(), 0o600)', helper)

    def test_claude_installers_use_latest_without_historical_version_floor(self) -> None:
        installer = (KIT / "01-install.sh").read_text(encoding="utf-8")
        updater = (KIT / "98-update.sh").read_text(encoding="utf-8")
        checker = (KIT / "lib/local-check.py").read_text(encoding="utf-8")
        self.assertIn('"$install_tmp/claude-install.sh" latest', installer)
        self.assertIn('"$claude_installer" latest', updater)
        for text in (installer, updater, checker):
            self.assertNotIn("2.1.326", text)
            self.assertNotIn("check_claude_floor", text)

    def test_fresh_workspace_is_created_by_installer_for_the_service_user(self) -> None:
        bootstrap = (KIT / "install.sh").read_text(encoding="utf-8")
        installer = (KIT / "01-install.sh").read_text(encoding="utf-8")
        self.assertNotIn("install -d -o root -g root -m 0755 /srv/proj", bootstrap)
        self.assertIn("install -d -o paseo -g paseo -m 0700 /srv/proj", installer)
        self.assertIn("runuser -u paseo -- /usr/bin/test -w /srv/proj", installer)

    def test_codex_version_must_be_verified_and_daemon_password_filtered(self) -> None:
        for name in ("01-install.sh", "98-update.sh"):
            source = (KIT / name).read_text()
            self.assertNotIn("codex_version=unknown", source)
            self.assertIn("*'codex-cli'*", source)
        self.assertIn('PASEO_PASSWORD = "exclude"', (KIT / "templates/codex-config.toml").read_text())

    def test_installer_never_writes_or_removes_shell_profiles(self) -> None:
        for name in ("01-install.sh", "02-configure.sh", "98-update.sh", "99-uninstall.sh", "templates/paseo.service"):
            text = (KIT / name).read_text(encoding="utf-8")
            self.assertNotIn("/srv/paseo/.profile", text)

    def test_runtime_check_uses_current_owner_ipc_and_rejects_old_credentials(self) -> None:
        checker = (KIT / "lib/relay-check.mjs").read_text(encoding="utf-8")
        self.assertIn("@getpaseo/client/node", checker)
        self.assertIn("getDaemonPairingOffer", checker)
        self.assertIn("minimumSecurityMode !== 'protected'", checker)
        self.assertNotIn("e2ee: {", checker)
        self.assertIn("passwordManagedByEnv", checker)
        for removed in ("readLocalCredentialForTarget", "legacyLocalCredential", "local-credential"):
            self.assertNotIn(removed, checker)


if __name__ == "__main__":
    unittest.main()
