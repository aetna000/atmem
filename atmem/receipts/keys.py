"""Atomic publication of workspace secrets and per-install signing keys."""

import os
import secrets
import tempfile
import atmem.private_paths as _private_paths
from pathlib import Path

from atmem.private_paths import private_path, protect_private_path


def key_file(path: Path, value: bytes | None = None, *, replace=False) -> bytes:
    if value is not None and len(value) != 32:
        raise ValueError("a receipt key must be exactly 32 bytes")
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("receipt keys cannot use symlinks")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if replace or not path.exists():
        fd, temp = _private_paths.mkstemp(dir=path.parent, prefix=".key-")
        try:
            with os.fdopen(fd, "wb") as out:
                protect_private_path(Path(temp))
                out.write(value if value is not None else secrets.token_bytes(32))
                out.flush()
                os.fsync(out.fileno())
            if replace:
                os.replace(temp, path)
            else:
                try:
                    os.link(temp, path)
                except FileExistsError:
                    if value is not None:
                        raise
        finally:
            Path(temp).unlink(missing_ok=True)
    elif value is not None:
        raise FileExistsError(path)
    if not private_path(path):
        raise ValueError("receipt key permissions must be owner-only")
    data = path.read_bytes()
    if len(data) != 32:
        raise ValueError("invalid receipt key length")
    return data
