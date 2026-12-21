"""Bounded, read-only file access. Never format filesystem or parser exceptions.

Ported from ``atmem scan``: settings files are read through :class:`Reader`,
which follows links only to regular local files, keeps AtMem Home out of the
settings pass (AtMem's own stores are read separately, read-only), never reads
credential files and bounds the bytes read per file and per run.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat

# Files that hold logins. Their presence may be reported; their contents never.
CREDENTIAL_FILES = (
    ".aws/credentials", ".npmrc", ".netrc", ".git-credentials", ".pgpass", ".my.cnf",
    ".docker/config.json", ".kube/config", ".config/gh/hosts.yml",
    ".config/gcloud/application_default_credentials.json",
    ".codex/auth.json", ".gemini/oauth_creds.json", ".hermes/auth.json", ".hermes/.env",
)

PER_FILE = 4 * 1024 * 1024
PER_RUN = 32 * 1024 * 1024


class Skipped(ValueError):
    """A fixed public reason, safe for every report."""


def stat_or_none(path: Path) -> os.stat_result | None:
    try:
        return os.stat(path)
    except (OSError, ValueError):
        return None


class Reader:
    def __init__(self, home: Path, env: dict[str, str], *, private: tuple[Path, ...] = ()) -> None:
        roots = [home / ".atmem", *private]
        setting = env.get("ATMEM_HOME")
        if setting:
            if setting == "~":
                roots.append(home)
            elif setting.startswith(("~/", "~\\")):
                roots.append(home / setting[2:])
            else:
                roots.append(Path(setting))
        self.private = [Path(os.path.abspath(p)) for p in roots]
        self.presence_only = {Path(os.path.abspath(home / rel)) for rel in CREDENTIAL_FILES}
        self.remaining = PER_RUN
        self.read_paths: list[Path] = []

    @staticmethod
    def link_target(path: Path) -> Path:
        """Windows returns extended-length targets. Keep UNC and device targets marked as remote."""
        target = str(path.readlink())
        if os.name == "nt" and target.startswith("\\\\?\\") and target[5:7] == ":\\":
            target = target[4:]
        return Path(target)

    @staticmethod
    def remote(path: Path) -> bool:
        return str(path).startswith(("//", "\\\\"))

    def guard(self, path: Path) -> None:
        if self.remote(path) or any(_inside(path, root) for root in self.private):
            raise Skipped("outside discover scope")

    def local(self, path: Path) -> Path:
        """Check link destinations before opening them, including parent links."""
        path = Path(os.path.abspath(path))
        for _ in range(32):
            self.guard(path)
            for ancestor in (*reversed(path.parents), path):
                info = ancestor.lstat()
                if stat.S_ISLNK(info.st_mode):
                    target = self.link_target(ancestor)
                    path = Path(os.path.abspath(ancestor.parent / target / path.relative_to(ancestor)))
                    break
                if getattr(info, "st_file_attributes", 0) & 0x400 and ancestor == path:
                    raise Skipped("unsupported filesystem link")
            else:
                return path
        raise Skipped("too many filesystem links")

    def read(self, path: Path) -> str:
        try:
            resolved = self.local(path)
        except FileNotFoundError:
            if path.is_symlink():
                raise Skipped("broken settings link") from None
            raise
        if resolved in self.presence_only or Path(os.path.abspath(path)) in self.presence_only:
            raise Skipped("credential file contents excluded")
        info = resolved.stat()
        if not stat.S_ISREG(info.st_mode):
            raise Skipped("not a regular file")
        limit = min(self.remaining, PER_FILE)
        if info.st_size > limit:
            raise Skipped("size limit reached")
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(resolved, flags)
        with os.fdopen(fd, "rb") as stream:
            current = os.fstat(fd)
            if not stat.S_ISREG(current.st_mode) or not os.path.samestat(current, info):
                raise Skipped("file changed during discover")
            data = stream.read(limit + 1)
        self.remaining -= len(data)
        if len(data) > limit:
            raise Skipped("size limit reached")
        self.read_paths.append(resolved)
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Skipped("not UTF-8 text") from None


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
