#!/usr/bin/env python3
"""Create the systemd-only daemon password EnvironmentFile securely."""
from __future__ import annotations

import os
import pwd
import secrets
import stat
import sys
import tempfile
from pathlib import Path


def write_password_file(destination: Path, uid: int, gid: int) -> None:
    destination = Path(destination)
    parent = destination.parent
    if parent.is_symlink() or not parent.is_dir():
        raise ValueError("daemon password directory must be a real directory")
    if os.path.lexists(destination) and destination.is_symlink():
        raise ValueError("daemon password path must not be a symbolic link")

    descriptor, temporary_name = tempfile.mkstemp(prefix=".daemon-password.", dir=parent)
    temporary = Path(temporary_name)
    try:
        password = secrets.token_hex(32)
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as stream:
            os.fchown(stream.fileno(), uid, gid)
            os.fchmod(stream.fileno(), 0o600)
            stream.write(f"PASEO_PASSWORD={password}\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
        directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    info = destination.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (uid, gid, 0o600):
        raise OSError("daemon password file ownership or mode verification failed")


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: daemon-password.py PATH", file=sys.stderr)
        return 64
    try:
        account = pwd.getpwnam("paseo")
        write_password_file(Path(sys.argv[1]), account.pw_uid, account.pw_gid)
    except (OSError, ValueError, KeyError) as error:
        print(f"daemon password file creation failed ({type(error).__name__})", file=sys.stderr)
        return 1
    print("daemon password 已安全生成并写入受保护文件，未显示内容。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
