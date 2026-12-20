#!/usr/bin/env python3
"""Exercise the local installer bootstrap in a fully isolated test tree."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
PACKAGE_NAME = "paseo-debian-20261219V3"


class InstallerBootstrapTests(unittest.TestCase):
    def test_local_package_order_force_forwarding_and_saved_tree(self) -> None:
        with tempfile.TemporaryDirectory(
            prefix="paseo-bootstrap-test-", dir=os.environ.get("TMPDIR")
        ) as temporary:
            root = Path(temporary)
            package = root / "source" / PACKAGE_NAME
            package.mkdir(parents=True)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            flow_log = root / "flow.log"
            test_home = root / "srv/paseo"
            test_project = root / "srv/proj"
            test_home.mkdir(parents=True)
            test_project.mkdir(parents=True)

            installer = (KIT / "install.sh").read_text(encoding="utf-8")
            installer = installer.replace("/srv/paseo", str(test_home))
            installer = installer.replace("/srv/proj", str(test_project))
            root_guard = '''require_root() {
  [[ $EUID == 0 ]] || {
    echo '请使用：curl .../paseo-debian-20261219V3/install.sh | sudo bash' >&2
    exit 1
  }
}'''
            self.assertIn(root_guard, installer)
            installer = installer.replace(root_guard, "require_root() { :; }")
            owner_guard = '''    && [[ -z "$(find "$root" \\( ! -uid 0 -o ! -gid 0 \\) -print -quit)" ]] \\
'''
            self.assertIn(owner_guard, installer)
            installer = installer.replace(owner_guard, "    && true \\\n")
            installer = installer.replace(
                "== '0:0:755'",
                f"== '{os.getuid()}:{os.getgid()}:755'",
            )
            (package / "install.sh").write_text(installer, encoding="utf-8")
            (package / "install.sh").chmod(0o755)

            for name in ("00-firewall-relay-check.sh", "01-install.sh", "02-configure.sh", "03-pair.sh"):
                script = package / name
                script.write_text(
                    f"#!/usr/bin/env bash\n"
                    f"printf '%s|%s\n' '{name}' \"$*\" >> \"$FLOW_LOG\"\n",
                    encoding="utf-8",
                )
                script.chmod(0o755)
            (package / "README.md").write_text("test package\n", encoding="utf-8")

            apt = fake_bin / "apt-get"
            apt.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            apt.chmod(0o755)
            install = fake_bin / "install"
            install.write_text(
                "#!/usr/bin/env python3\n"
                "import os, sys\n"
                "args=sys.argv[1:]\n"
                "filtered=[]\n"
                "i=0\n"
                "while i < len(args):\n"
                "    if args[i] in ('-o','-g'): i += 2\n"
                "    else: filtered.append(args[i]); i += 1\n"
                "os.execv('/usr/bin/install', ['install', *filtered])\n",
                encoding="utf-8",
            )
            install.chmod(0o755)
            chown = fake_bin / "chown"
            chown.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            chown.chmod(0o755)

            env = {
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "FLOW_LOG": str(flow_log),
                "TMPDIR": str(root),
            }
            first = subprocess.run(
                ["bash", str(package / "install.sh")],
                text=True, capture_output=True, env=env, check=False,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            second = subprocess.run(
                ["bash", str(package / "install.sh"), "--force"],
                text=True, capture_output=True, env=env, check=False,
            )
            self.assertEqual(second.returncode, 0, second.stderr)

            calls = flow_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                calls,
                [
                    "00-firewall-relay-check.sh|",
                    "01-install.sh|",
                    "02-configure.sh|",
                    "03-pair.sh|",
                    "00-firewall-relay-check.sh|",
                    "01-install.sh|--force",
                    "02-configure.sh|",
                    "03-pair.sh|",
                ],
            )
            saved = test_home / "deploy-kit" / PACKAGE_NAME
            self.assertTrue((saved / "install.sh").is_file())
            self.assertTrue((saved / "03-pair.sh").is_file())


if __name__ == "__main__":
    unittest.main()
