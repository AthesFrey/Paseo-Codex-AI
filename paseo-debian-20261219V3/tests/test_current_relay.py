#!/usr/bin/env python3
"""Verify the V3 Relay authentication contract and password-file safety."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import stat
import tempfile
import unittest

KIT = Path(__file__).resolve().parents[1]
PASSWORD_HELPER = KIT / "lib/daemon-password.py"
RELAY_CHECK = (KIT / "lib/relay-check.mjs").read_text(encoding="utf-8")

spec = importlib.util.spec_from_file_location("daemon_password", PASSWORD_HELPER)
assert spec and spec.loader
password_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(password_module)


class CurrentRelayTests(unittest.TestCase):
    def test_relay_checker_uses_current_official_owner_and_e2ee_apis(self) -> None:
        for required in (
            "@getpaseo/client/node",
            "createHostClient",
            "ownerEndpoint",
            "getDaemonStatus",
            "getDaemonPairingOffer",
            "parseConnectionOfferFromUrl",
            "serializeRelayConnectionUri",
            "minimumSecurityMode !== 'protected'",
            "parseHostTarget",
            "relayProtectedSecurity",
            "passwordManagedByEnv",
        ):
            with self.subTest(required=required):
                self.assertIn(required, RELAY_CHECK)
        for removed in (
            "readLocalCredentialForTarget",
            "legacyLocalCredential",
            "localCredential",
            "local-credential",
        ):
            with self.subTest(removed=removed):
                self.assertNotIn(removed, RELAY_CHECK)
        self.assertNotIn("daemon.auth.password", RELAY_CHECK)

    def test_password_file_is_random_private_and_never_printed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="paseo-password-") as temporary:
            path = Path(temporary) / "daemon-password.env"
            password_module.write_password_file(path, os.getuid(), os.getgid())
            info = path.stat()
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual((info.st_uid, info.st_gid), (os.getuid(), os.getgid()))
            lines = path.read_text(encoding="ascii").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertRegex(lines[0], r"^PASEO_PASSWORD=[0-9a-f]{64}$")
            self.assertNotIn(lines[0].split("=", 1)[1], RELAY_CHECK)

    def test_password_file_refuses_symlink_target(self) -> None:
        with tempfile.TemporaryDirectory(prefix="paseo-password-link-") as temporary:
            directory = Path(temporary)
            target = directory / "target"
            target.write_text("untouched", encoding="utf-8")
            link = directory / "daemon-password.env"
            link.symlink_to(target)
            with self.assertRaises(ValueError):
                password_module.write_password_file(link, os.getuid(), os.getgid())
            self.assertEqual(target.read_text(encoding="utf-8"), "untouched")


if __name__ == "__main__":
    unittest.main()
