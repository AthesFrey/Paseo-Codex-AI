"""Run a path-redirected uninstall copy against isolated files and service stubs."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1]


class UninstallExecutionTests(unittest.TestCase):
    def run_scenario(self, mode, *, stop_fails=False, ancestor_link=False):
        with tempfile.TemporaryDirectory(prefix="paseo-uninstall-", dir=os.environ.get("TMPDIR")) as temporary:
            root = Path(temporary)
            home = root / "srv/paseo"
            etc = root / "etc"
            projects = root / "srv/proj"
            paths = {
                "runtime": home / "runtime/version",
                "paseo_config": home / ".paseo/config.json",
                "codex": home / ".codex/packages/standalone/current/bin/codex",
                "claude": home / ".local/share/claude/versions/current",
                "system_config": etc / "paseo/runtime.env",
                "unit": etc / "systemd/system/paseo.service",
            }
            preserved = [
                projects / "project/file", home / "worktrees/project/file",
                home / "cache/file", home / "tools/bin/custom-tool", home / ".profile",
                home / "deploy-kit/source", etc / "systemd/system/paseo.service.d/custom.conf",
            ]
            for path in [*paths.values(), *preserved]:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture\n")
            codex_link = home / "tools/bin/codex"
            codex_link.symlink_to(paths["codex"])
            claude_local = home / ".local/bin/claude"
            claude_local.parent.mkdir(parents=True)
            claude_local.symlink_to(paths["claude"])
            (home / "tools/bin/claude").symlink_to(claude_local)
            if ancestor_link:
                (home / "tools").rename(home / "external-tools")
                (home / "tools").symlink_to(home / "external-tools", target_is_directory=True)
            stub = root / "bin"
            stub.mkdir()
            state = root / "service-state"
            state.write_text("active")
            (stub / "systemctl").write_text(
                '#!/bin/bash\ncase "$1" in\n'
                'is-active) [[ "$(cat "$TEST_SERVICE_STATE")" == active ]] ;;\n'
                'stop) [[ "$TEST_STOP_FAILS" == no ]] || exit 1; printf stopped > "$TEST_SERVICE_STATE" ;;\n'
                '*) exit 0 ;;\nesac\n'
            )
            (stub / "systemctl").chmod(0o755)
            source = (KIT / "99-uninstall.sh").read_text()
            source = source.replace("/srv/", str(root / "srv") + "/").replace("/etc/", str(etc) + "/")
            source = source.replace("in /srv ", "in " + str(root / "srv") + " ")
            source = source.replace("  /etc ", "  " + str(etc) + " ")
            source = source.replace("[[ $EUID == 0 ]]", "[[ 1 == 1 ]]")
            script = root / "uninstall.sh"
            script.write_text(source)
            env = dict(os.environ, PATH=str(stub) + os.pathsep + os.environ["PATH"],
                       TEST_SERVICE_STATE=str(state), TEST_STOP_FAILS="yes" if stop_fails else "no")
            result = subprocess.run(["bash", str(script), mode], env=env, text=True, capture_output=True)
            blocked = stop_fails or ancestor_link
            self.assertEqual(result.returncode, 1 if blocked else 0, result.stderr)
            deleted = mode == "--yes" and not blocked
            for path in paths.values():
                self.assertEqual(path.exists(), not deleted, path)
            for path in preserved:
                self.assertEqual(path.read_text(), "fixture\n", path)
            self.assertEqual(state.read_text(), "stopped" if deleted else "active")
            self.assertEqual(os.path.lexists(codex_link), not deleted)

    def test_dry_run_preserves_files_and_service(self):
        self.run_scenario("--dry-run")

    def test_uninstall_preserves_projects_cache_tools_and_dropins(self):
        self.run_scenario("--yes")

    def test_failed_service_stop_preserves_managed_files(self):
        self.run_scenario("--yes", stop_fails=True)

    def test_symlinked_ancestor_stops_before_deletion(self):
        self.run_scenario("--yes", ancestor_link=True)
