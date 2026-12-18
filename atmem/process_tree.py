"""Portable ownership of one child process and all of its descendants.

POSIX uses a new session (``start_new_session``) and signals the process group.
Windows has no process groups that cover grandchildren, so the child is
created suspended, placed in a private Job Object before it can run any code,
then resumed; terminating the job reaches every descendant even after the
direct child has exited. Callers keep the existing contract: spawn, then
``kill_group`` exactly once the owned work must stop.
"""

from __future__ import annotations

import os
import signal
import subprocess
from typing import Any
import weakref

_CREATE_SUSPENDED = 0x00000004
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9


def _kernel():
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.SetInformationJobObject.restype = wintypes.BOOL
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    return ctypes, wintypes, kernel


def _windows_job(process: subprocess.Popen) -> int:
    ctypes, wintypes, kernel = _kernel()

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                              ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())
        handle = int(process._handle)  # type: ignore[attr-defined]
        if not kernel.AssignProcessToJobObject(job, handle):
            raise ctypes.WinError(ctypes.get_last_error())
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
        ntdll.NtResumeProcess.restype = ctypes.c_long
        if ntdll.NtResumeProcess(handle) < 0:
            raise OSError("could not resume the owned child process")
    except BaseException:
        kernel.TerminateJobObject(job, 1)
        kernel.CloseHandle(job)
        raise
    return job


def spawn(argv: Any, **kwargs: Any) -> subprocess.Popen:
    """Start ``argv`` so that :func:`kill_group` reaches all its descendants."""

    if os.name != "nt":
        kwargs["start_new_session"] = True
        return subprocess.Popen(argv, **kwargs)
    kwargs.pop("start_new_session", None)
    kwargs["creationflags"] = (kwargs.get("creationflags", 0) | _CREATE_SUSPENDED
                               | _CREATE_NEW_PROCESS_GROUP)
    process = subprocess.Popen(argv, **kwargs)
    try:
        job = _windows_job(process)
        process._atmem_job = job  # type: ignore[attr-defined]
        # Closing the last job handle kills whatever is still inside it, so an
        # abandoned Popen never leaves an unowned tree behind.
        process._atmem_job_finalizer = weakref.finalize(process, _close_job, job)  # type: ignore[attr-defined]
    except BaseException:
        process.kill()
        process.wait()
        raise
    return process


def _close_job(job: int) -> None:
    _ctypes, _wintypes, kernel = _kernel()
    kernel.CloseHandle(job)


def kill_group(process: subprocess.Popen, sig: int | None = None) -> None:
    """Stop the owned tree; a vanished POSIX group raises ProcessLookupError."""

    if os.name != "nt":
        try:
            os.killpg(process.pid, signal.SIGKILL if sig is None else sig)
        except PermissionError:
            # macOS reports EPERM, not ESRCH, for a group whose members have
            # all exited but not been reaped. Treat that as already gone.
            if process.poll() is not None:
                raise ProcessLookupError(process.pid) from None
            raise
        return
    job = getattr(process, "_atmem_job", None)
    if job is None:
        if process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           capture_output=True, timeout=30, check=False)
        return
    _ctypes, _wintypes, kernel = _kernel()
    kernel.TerminateJobObject(job, 1)


def release(process: subprocess.Popen) -> None:
    """Close the Windows job handle (terminating anything still inside it)."""

    finalizer = getattr(process, "_atmem_job_finalizer", None)
    if finalizer is not None:
        finalizer()
        process._atmem_job = None  # type: ignore[attr-defined]


class PipeSelector:
    """``selectors``-style readiness for child pipes on every platform.

    ``select`` on Windows only accepts sockets, so each registered pipe gets a
    reader thread that buffers chunks. Callers must read through
    :meth:`read` (not ``os.read``) so both implementations stay equivalent:
    ``b""`` means end of stream.
    """

    class Key:
        __slots__ = ("fileobj", "data")

        def __init__(self, fileobj: Any, data: Any) -> None:
            self.fileobj = fileobj
            self.data = data

    def __init__(self) -> None:
        import threading

        self._keys: dict[Any, PipeSelector.Key] = {}
        self._threaded = os.name == "nt"
        self._changed = threading.Condition()
        self._buffers: dict[Any, bytearray] = {}
        self._eof: set[Any] = set()
        self._posix = None
        if not self._threaded:
            import selectors

            self._posix = selectors.DefaultSelector()

    def register(self, fileobj: Any, _events: int = 1, data: Any = None) -> "PipeSelector.Key":
        key = self.Key(fileobj, data)
        self._keys[fileobj] = key
        if self._posix is not None:
            import selectors

            self._posix.register(fileobj, selectors.EVENT_READ, key)
            return key
        import threading

        self._buffers[fileobj] = bytearray()
        descriptor = fileobj if isinstance(fileobj, int) else fileobj.fileno()

        def pump() -> None:
            while True:
                try:
                    chunk = os.read(descriptor, 65536)
                except OSError:
                    chunk = b""
                with self._changed:
                    if chunk:
                        self._buffers[fileobj].extend(chunk)
                    else:
                        self._eof.add(fileobj)
                    self._changed.notify_all()
                if not chunk:
                    return

        threading.Thread(target=pump, daemon=True).start()
        return key

    def unregister(self, fileobj: Any) -> None:
        self._keys.pop(fileobj, None)
        if self._posix is not None:
            self._posix.unregister(fileobj)

    def get_map(self) -> dict:
        return dict(self._keys)

    def _ready(self) -> list:
        return [(key, 1) for fileobj, key in self._keys.items()
                if self._buffers.get(fileobj) or fileobj in self._eof]

    def select(self, timeout: float | None = None) -> list:
        if self._posix is not None:
            return [(key.data, events) for key, events in self._posix.select(timeout)]
        with self._changed:
            ready = self._ready()
            if not ready:
                self._changed.wait(timeout)
                ready = self._ready()
            return ready

    def read(self, key: "PipeSelector.Key", size: int = 65536) -> bytes:
        if self._posix is not None:
            descriptor = key.fileobj if isinstance(key.fileobj, int) else key.fileobj.fileno()
            return os.read(descriptor, size)
        with self._changed:
            buffer = self._buffers[key.fileobj]
            chunk = bytes(buffer[:size])
            del buffer[:size]
            return chunk

    def close(self) -> None:
        self._keys.clear()
        if self._posix is not None:
            self._posix.close()

    def __enter__(self) -> "PipeSelector":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def peak_rss_bytes() -> int:
    """Peak resident memory of this process in bytes on macOS, Linux and Windows."""

    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        kernel.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(counters.PeakWorkingSetSize)
    import resource
    import sys

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak if sys.platform == "darwin" else peak * 1024)  # Linux reports KiB
