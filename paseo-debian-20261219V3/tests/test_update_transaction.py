#!/usr/bin/env python3
"""Exercise the updater's protected-file snapshot in an isolated directory."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1]
UPDATER = (KIT / "98-update.sh").read_text()

class UpdateTransactionTests(unittest.TestCase):
    def test_preflight_failure_does_not_remove_another_updates_state_file(self):
        match = re.search(r"^on_exit\(\) \{\n.*?^\}", UPDATER, re.M | re.S)
        self.assertIsNotNone(match)
        import shlex
        with tempfile.TemporaryDirectory(prefix="paseo-update-preflight-") as temporary:
            state = Path(temporary) / "install-complete"
            pending = state.with_suffix(".update")
            pending.write_text("another update")
            script = "set -Eeuo pipefail\n" + match.group(0) + "\n"
            script += "transaction_started=no\nupdate_succeeded=no\npreserve_stage=no\nstage=''\nowns_update_lock=no\n"
            script += "INSTALL_STATE=" + shlex.quote(str(state)) + "\ntrap on_exit EXIT\nexit 1\n"
            result = subprocess.run(["bash", "-c", script], text=True, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(pending.read_text(), "another update")

    def test_password_content_mode_and_symlink_are_protected(self):
        match = re.search(r"^snapshot_protected_files\(\) \{\n.*?^\}", UPDATER, re.M | re.S)
        verify = re.search(r"^verify_protected_files\(\) \{\n.*?^\}", UPDATER, re.M | re.S)
        self.assertIsNotNone(match)
        self.assertIsNotNone(verify)
        with tempfile.TemporaryDirectory(prefix="paseo-transaction-", dir=os.environ.get("TMPDIR")) as temporary:
            root = Path(temporary)
            home = root / "home"
            home.mkdir()
            password = home / "daemon-password.env"
            password.write_text("PASEO_PASSWORD=private-fixture\n")
            password.chmod(0o600)
            script = "\n".join([
                "set -Eeuo pipefail",
                match.group(0),
                verify.group(0),
                'install() { mkdir -p "$protected_snapshot_dir"; chmod 0700 "$protected_snapshot_dir"; }',
                "PASSWORD_FILE=" + str(password),
                "protected_files=(\"$PASSWORD_FILE\")",
                "protected_snapshot_dir=" + str(root / "snapshot"),
                "protected_metadata_snapshot=" + str(root / "metadata"),
                "snapshot_protected_files",
                "verify_protected_files",
                "chmod 0644 \"$PASSWORD_FILE\"",
                "if verify_protected_files; then exit 20; fi",
                "chmod 0600 \"$PASSWORD_FILE\"",
                "printf changed > \"$PASSWORD_FILE\"",
                "if verify_protected_files; then exit 21; fi",
                "cp \"$protected_snapshot_dir/1\" \"$PASSWORD_FILE\"",
                "verify_protected_files",
                "mv \"$PASSWORD_FILE\" \"$PASSWORD_FILE.saved\"",
                "ln -s \"$PASSWORD_FILE.saved\" \"$PASSWORD_FILE\"",
                "if verify_protected_files; then exit 22; fi",
            ])
            result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("private-fixture", result.stdout + result.stderr)

    def test_rollback_restores_runtime_and_preserves_password(self):
        for required in (
            'restore_item "$NODE_ROOT" "$backup/node"',
            'restore_item "$APPS_ROOT/node_modules" "$backup/apps-node_modules"',
            'restore_codex_state',
            'restore_claude_state',
            'verify_protected_files',
        ):
            self.assertIn(required, UPDATER)
        protected = UPDATER.split("protected_files=(", 1)[1].split(")", 1)[0]
        self.assertIn('"$PASSWORD_FILE"', protected)
        self.assertIn('cmp -s -- "$protected_snapshot_dir/$snapshot" "$path"', UPDATER)
        self.assertIn("%u:%g:%a", UPDATER)


    def test_isolated_rollback_restores_replaced_runtime(self):
        functions = []
        for name in ("restore_item", "rollback"):
            match = re.search(r"^" + name + r"\(\) \{\n.*?^\}", UPDATER, re.M | re.S)
            self.assertIsNotNone(match)
            functions.append(match.group(0))
        for active in ("yes", "no"):
            with self.subTest(active=active), tempfile.TemporaryDirectory(prefix="paseo-rollback-", dir=os.environ.get("TMPDIR")) as temporary:
                root = Path(temporary)
                body = "\n".join(functions) + r'''
install() { shift 4; /usr/bin/install "$@"; }
systemctl() {
  case "$1" in
    stop) current_active=no ;;
    start) current_active=yes ;;
    is-active) [[ "$current_active" == yes ]] ;;
  esac
}
restore_codex_state() { codex_restored=yes; }
restore_claude_state() { claude_restored=yes; }
verify_protected_files() { cmp -s "$root/password" "$root/password.before"; }
root=ROOT_PLACEHOLDER
backup="$root/backup"
NODE_ROOT="$root/node"
APPS_ROOT="$root/apps"
UV_ROOT="$root/uv"
INSTALL_STATE="$root/install-complete"
service_was_active=ACTIVE_PLACEHOLDER
current_active=yes
transaction_started=yes
mkdir -p "$backup/node" "$backup/apps-node_modules" "$NODE_ROOT" "$APPS_ROOT/node_modules" "$UV_ROOT"
printf new > "$NODE_ROOT/version"
printf new > "$APPS_ROOT/node_modules/version"
printf old > "$backup/node/version"
printf old > "$backup/apps-node_modules/version"
for item in apps-package.json apps-package-lock.json uv uvx install-complete; do
  printf old > "$backup/$item"
done
printf protected > "$root/password"
cp "$root/password" "$root/password.before"
rollback
[[ "$transaction_started" == no ]]
[[ "$current_active" == "$service_was_active" ]]
[[ "$codex_restored" == yes && "$claude_restored" == yes ]]
[[ "$(cat "$NODE_ROOT/version")" == old && "$(cat "$APPS_ROOT/node_modules/version")" == old ]]
[[ "$(cat "$APPS_ROOT/package.json")" == old && "$(cat "$APPS_ROOT/package-lock.json")" == old ]]
[[ "$(cat "$UV_ROOT/uv")" == old && "$(cat "$UV_ROOT/uvx")" == old && "$(cat "$INSTALL_STATE")" == old ]]
verify_protected_files
'''
                import shlex
                body = "set -Eeuo pipefail\n" + body.replace("ROOT_PLACEHOLDER", shlex.quote(str(root))).replace("ACTIVE_PLACEHOLDER", active)
                result = subprocess.run(["bash", "-c", body], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)

if __name__ == "__main__":
    unittest.main()
