"""No-follow, directory-relative file access on POSIX and native Windows.

POSIX uses real ``dir_fd`` descriptors opened with ``O_DIRECTORY|O_NOFOLLOW``.
Windows has no ``openat``; instead every directory "descriptor" is a CRT
descriptor over a handle opened with ``FILE_FLAG_OPEN_REPARSE_POINT`` and
without ``FILE_SHARE_DELETE``. While it is held, NTFS refuses to rename or
delete that directory or any ancestor, so the remembered absolute path keeps
naming exactly the verified directory. Reparse points (symlinks, junctions)
are refused wherever POSIX would refuse a symlink. Callers keep their existing
identity checks before and after every read.
"""
from __future__ import annotations

import errno
import os
import stat

WINDOWS = os.name == "nt"
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
CLOEXEC = getattr(os, "O_CLOEXEC", 0)
NONBLOCK = getattr(os, "O_NONBLOCK", 0)
BINARY = getattr(os, "O_BINARY", 0)
_REPARSE = 0x400
_PATHS: dict[int, str] = {}


def identity(value):
    """Stable file identity; Windows directory handles report a different ctime."""
    fields = (value.st_dev, value.st_ino, value.st_mode, value.st_nlink, value.st_size, value.st_mtime_ns)
    return fields if WINDOWS else fields + (value.st_ctime_ns,)


def executable_matches(st_mode, git_mode):
    """Compare the Git executable bit; NTFS has no POSIX execute permission to compare."""
    return WINDOWS or bool(st_mode & 0o111) == (git_mode == "100755")


def _child(name, dir_fd):
    if dir_fd is None:
        return os.path.abspath(os.fspath(name))
    name = os.fsdecode(name)
    if not name or name in {".", ".."} or "/" in name or "\\" in name or ":" in name:
        raise ValueError("single directory entry name required")
    return os.path.join(_PATHS[dir_fd], name)


def _reparse(value):
    return bool(getattr(value, "st_file_attributes", 0) & _REPARSE)


def _windows_handle(path, *, directory, write=False):
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    access = 0x80000000 | (0x40000000 if write else 0)  # GENERIC_READ (| GENERIC_WRITE)
    flags = 0x00200000 | (0x02000000 if directory else 0)  # OPEN_REPARSE_POINT (| BACKUP_SEMANTICS)
    handle = kernel.CreateFileW(path, access, 0x1 | 0x2, None, 3, flags, None)  # share read|write, OPEN_EXISTING
    if handle in (None, ctypes.c_void_p(-1).value):
        error = ctypes.get_last_error()
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path) if error in {2, 3} \
            else ctypes.WinError(error)
    descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | BINARY)
    try:
        value = os.fstat(descriptor)
        if _reparse(value):
            raise OSError(errno.ELOOP, "reparse point refused", path)
        if directory != stat.S_ISDIR(value.st_mode):
            raise NotADirectoryError(errno.ENOTDIR, "directory required", path) if directory else \
                IsADirectoryError(errno.EISDIR, "file required", path)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def open_dir(name, dir_fd=None):
    """Open a directory without following a final symlink/reparse point."""
    if not WINDOWS:
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW | CLOEXEC, dir_fd=dir_fd)
    path = _child(name, dir_fd)
    descriptor = _windows_handle(path, directory=True)
    _PATHS[descriptor] = path
    return descriptor


def dup(descriptor):
    duplicate = os.dup(descriptor)
    if descriptor in _PATHS:
        _PATHS[duplicate] = _PATHS[descriptor]
    return duplicate


def close(descriptor):
    _PATHS.pop(descriptor, None)
    os.close(descriptor)


def lstat(name, dir_fd):
    if not WINDOWS:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    return os.lstat(_child(name, dir_fd))


def is_link(value):
    """A symlink, or on Windows any reparse point (junctions included)."""
    return stat.S_ISLNK(value.st_mode) or _reparse(value)


def readlink(name, dir_fd):
    if not WINDOWS:
        return os.readlink(os.fsencode(name), dir_fd=dir_fd)
    return os.readlink(os.fsencode(_child(name, dir_fd)))


def open_read(name, dir_fd):
    """Open an existing regular file for reading without following links."""
    if not WINDOWS:
        return os.open(name, os.O_RDONLY | NOFOLLOW | CLOEXEC | NONBLOCK, dir_fd=dir_fd)
    return _windows_handle(_child(name, dir_fd), directory=False)


def create_exclusive(name, mode, dir_fd):
    """Create a new file; an existing entry (including a link) is refused."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW | CLOEXEC | BINARY
    if not WINDOWS:
        return os.open(name, flags, mode, dir_fd=dir_fd)
    return os.open(_child(name, dir_fd), flags, mode)


def mkdir(name, mode, dir_fd):
    if not WINDOWS:
        return os.mkdir(name, mode, dir_fd=dir_fd)
    return os.mkdir(_child(name, dir_fd), mode)


def symlink(target, name, dir_fd):
    if not WINDOWS:
        return os.symlink(target, name, dir_fd=dir_fd)
    return os.symlink(target, _child(name, dir_fd))


def listdir(descriptor):
    return os.listdir(_PATHS[descriptor] if WINDOWS else descriptor)


def lstat_path(path):
    return os.stat(path, follow_symlinks=False)
