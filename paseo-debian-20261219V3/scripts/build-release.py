#!/usr/bin/env python3
"""Build and verify a reproducible ZIP from a clean committed package."""
from __future__ import annotations
import hashlib
import io
import json
import stat
import subprocess
import tarfile
import time
import zipfile
from pathlib import Path, PurePosixPath

RELEASE = "paseo-debian-20261219V3"
ROOT = Path(__file__).resolve().parents[1]

def git(*args, cwd=None):
    return subprocess.check_output(["git", "-C", str(cwd or ROOT), *args])

def main():
    repo = Path(git("rev-parse", "--show-toplevel").decode().strip())
    relative = ROOT.relative_to(repo).as_posix()
    if relative != RELEASE:
        raise SystemExit("Build from the committed release directory " + RELEASE)
    if git("status", "--porcelain", "--untracked-files=all").strip():
        raise SystemExit("Release requires a clean committed source tree")
    commit = git("rev-parse", "HEAD").decode().strip()
    origin = git("remote", "get-url", "origin").decode().strip()
    if origin != "https://github.com/AthesFrey/Paseo-Codex-AI.git":
        raise SystemExit("Unexpected source repository")
    epoch = int(git("show", "-s", "--format=%ct", commit).decode())
    timestamp = time.gmtime(epoch)[:6]
    if timestamp[0] < 1980 or timestamp[0] > 2107:
        raise SystemExit("Commit timestamp is outside the ZIP timestamp range")
    archive = git("-c", "tar.umask=0022", "archive", "--format=tar", commit, relative, cwd=repo)
    entries = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        for member in source:
            name = member.name.rstrip("/")
            parts = PurePosixPath(name).parts
            if not parts or parts[0] != RELEASE or ".." in parts:
                raise SystemExit("Archive path is outside the release directory")
            if any(part in {".git", "node_modules", "__pycache__", ".aws", ".codex", ".agents"} for part in parts):
                raise SystemExit("Unexpected private or generated directory in release")
            if member.isdir():
                entries[name + "/"] = (b"", 0o755, True)
            elif member.isfile():
                if name.endswith((".pyc", ".tgz", ".zip", ".key")) or parts[-1] in {"daemon-password.env", "daemon-keypair.json", "auth.json"}:
                    raise SystemExit("Unexpected generated or secret file in release")
                mode = member.mode & 0o777
                expected = 0o755 if name.endswith(".sh") else 0o644
                if mode != expected:
                    raise SystemExit("Incorrect committed file mode for " + name)
                entries[name] = (source.extractfile(member).read(), mode, False)
            else:
                raise SystemExit("Release contains a symbolic link or special file")
    if not entries or RELEASE + "/install.sh" not in entries:
        raise SystemExit("Release entry point is missing")
    info = {
        "release": RELEASE, "source_commit": commit, "source_repository": origin,
        "source_directory": relative, "source_epoch": epoch,
        "archive_method": "git archive from clean HEAD",
    }
    if RELEASE + "/BUILD-INFO.json" in entries:
        raise SystemExit("BUILD-INFO.json is reserved for generated commit provenance")
    entries[RELEASE + "/BUILD-INFO.json"] = (
        (json.dumps(info, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(), 0o644, False,
    )
    def make_zip():
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as dest:
            for name, (body, mode, directory) in sorted(entries.items()):
                item = zipfile.ZipInfo(name, timestamp)
                item.create_system = 3
                item.external_attr = ((stat.S_IFDIR if directory else stat.S_IFREG) | mode) << 16
                if directory:
                    item.external_attr |= 0x10
                item.compress_type = zipfile.ZIP_DEFLATED
                dest.writestr(item, body, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        return output.getvalue()
    first, second = make_zip(), make_zip()
    if first != second:
        raise SystemExit("Repeated builds are not identical")
    with zipfile.ZipFile(io.BytesIO(first)) as check:
        if check.testzip() is not None or set(check.namelist()) != set(entries):
            raise SystemExit("ZIP integrity or manifest verification failed")
        for item in check.infolist():
            expected_body, mode, directory = entries[item.filename]
            if check.read(item) != expected_body or (item.external_attr >> 16) & 0o777 != mode or item.is_dir() != directory:
                raise SystemExit("ZIP source or permissions verification failed")
    if git("status", "--porcelain", "--untracked-files=all").strip() or git("rev-parse", "HEAD").decode().strip() != commit:
        raise SystemExit("Source changed during build")
    dist = repo / "dist"
    if dist.is_symlink():
        raise SystemExit("Output directory must not be a symbolic link")
    dist.mkdir(exist_ok=True)
    digest = hashlib.sha256(first).hexdigest()
    package = dist / (RELEASE + ".zip")
    checksums = dist / (RELEASE + ".zip.sha256")
    provenance = dist / (RELEASE + ".build.json")
    for target in (package, checksums, provenance):
        if target.is_symlink():
            raise SystemExit("Output file must not be a symbolic link")
    package.write_bytes(first)
    checksums.write_text(digest + "  " + package.name + "\n")
    info.update({"sha256": digest, "zip_bytes": len(first), "entry_count": len(entries), "repeated_build_equal": True, "zip_verified_against_commit": True})
    provenance.write_text(json.dumps(info, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    print(package)

if __name__ == "__main__":
    main()
