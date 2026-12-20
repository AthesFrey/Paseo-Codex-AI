"""Exercise release-builder validation with an in-memory archive and mocked Git."""
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

KIT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_builder", KIT / "scripts/build-release.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class ReleaseBuilderTests(unittest.TestCase):
    def build_fixture(self, temporary, *, dirty=False, extra=None):
        repo = Path(temporary)
        release = repo / builder.RELEASE
        release.mkdir(exist_ok=True)
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as tar:
            files = {"install.sh": (b"#!/bin/bash\n", 0o755), "README.md": (b"fixture\n", 0o644)}
            files.update(extra or {})
            for name, (data, mode) in files.items():
                item = tarfile.TarInfo(builder.RELEASE + "/" + name)
                item.mode, item.size = mode, len(data)
                tar.addfile(item, io.BytesIO(data))
        def git(*args, cwd=None):
            if args == ("rev-parse", "--show-toplevel"):
                return str(repo).encode()
            if args[0] == "status":
                return b" M fixture" if dirty else b""
            if args == ("rev-parse", "HEAD"):
                return b"f" * 40  # Explicit mock value, never used by a real release.
            if args[0] == "remote":
                return b"https://github.com/AthesFrey/Paseo-Codex-AI.git"
            if args[0] == "show":
                return b"1700000000"
            if args[:4] == ("-c", "tar.umask=0022", "archive", "--format=tar"):
                self.assertEqual(cwd, repo, "Archive paths must be evaluated from the repository root")
                return archive.getvalue()
            raise AssertionError(args)
        with patch.object(builder, "ROOT", release), patch.object(builder, "git", side_effect=git), redirect_stdout(io.StringIO()):
            builder.main()
        return repo / "dist" / (builder.RELEASE + ".zip")

    def test_repeatable_bytes_modes_contents_and_provenance(self):
        with tempfile.TemporaryDirectory(prefix="paseo-release-test-") as temporary:
            package = self.build_fixture(temporary)
            first = package.read_bytes()
            self.build_fixture(temporary)
            self.assertEqual(first, package.read_bytes())
            with zipfile.ZipFile(package) as archive:
                self.assertIsNone(archive.testzip())
                install = archive.getinfo(builder.RELEASE + "/install.sh")
                self.assertEqual((install.external_attr >> 16) & 0o777, 0o755)
                provenance = json.loads(archive.read(builder.RELEASE + "/BUILD-INFO.json"))
                self.assertEqual(provenance["source_commit"], "f" * 40)
            self.assertEqual(package.with_suffix(".zip.sha256").read_text().split()[0], hashlib.sha256(first).hexdigest())

    def test_dirty_source_is_rejected_without_output(self):
        with tempfile.TemporaryDirectory(prefix="paseo-release-dirty-") as temporary:
            with self.assertRaisesRegex(SystemExit, "clean committed"):
                self.build_fixture(temporary, dirty=True)
            self.assertFalse((Path(temporary) / "dist").exists())

    def test_secret_file_bad_mode_and_reserved_provenance_are_rejected(self):
        for extra in (
            {"daemon-password.env": (b"private fixture", 0o644)},
            {"bad.sh": (b"fixture", 0o644)},
            {"BUILD-INFO.json": (b"{}", 0o644)},
        ):
            with self.subTest(extra=list(extra)), tempfile.TemporaryDirectory(prefix="paseo-release-reject-") as temporary:
                with self.assertRaises(SystemExit):
                    self.build_fixture(temporary, extra=extra)
                self.assertFalse((Path(temporary) / "dist").exists())
