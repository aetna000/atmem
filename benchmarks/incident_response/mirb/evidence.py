"""Evidence for reproduction: every adapter call, its inputs, what the system returned, and timings.

The recorder wraps any adapter without changing its behaviour. Each case gets
one gzipped JSONL trace; each run gets a manifest with versions and SHA-256
hashes of the case file and of every harness and adapter source file, so a
published result can be traced to the exact code and inputs that produced it.
Credentials never pass through adapter arguments, so they never reach a trace.
"""
from __future__ import annotations

import gzip
import hashlib
import inspect
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

from .adapter import Adapter, NotRepresentable  # noqa: F401 (Adapter used in type hints)

_CALLS = ("reset", "restart", "settle", "ingest", "recall", "search", "remove",
          "native_contain", "freeze", "exposures", "derived", "report")
_ENV = ("MIRB_ATMEM_MODE", "MIRB_ZEP_TIMEOUT")


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class RecordingAdapter:
    """A transparent proxy: same interface as the wrapped adapter, every call logged."""

    def __init__(self, inner: Adapter, directory: Path, procedure: str):
        self.inner, self.directory, self.procedure = inner, Path(directory), procedure
        self.name, self.version = inner.name, inner.version
        self.out, self.seq = None, 0
        for call in _CALLS:
            setattr(self, call, self._wrap(call))

    def _wrap(self, call):
        method = getattr(self.inner, call)

        def recorded(*args, **kwargs):
            if call == "reset":
                self._open(args[0])
            started = time.time()
            entry = {"seq": self.seq, "t": round(started, 3), "call": call,
                     "args": [a for a in args if call != "reset"], "kwargs": kwargs}
            self.seq += 1
            try:
                result = method(*args, **kwargs)
                entry["result"] = result
                return result
            except NotRepresentable as reason:
                entry["not_representable"] = str(reason)
                raise
            except Exception as error:
                entry["error"] = f"{type(error).__name__}: {error}"
                raise
            finally:
                entry["ms"] = round((time.time() - started) * 1000, 1)
                if self.out:
                    self.out.write(json.dumps(entry, default=str, ensure_ascii=False) + "\n")
        return recorded

    def _open(self, case):
        self._close_trace()
        folder = self.directory / "traces" / f"{self.inner.name}-{self.procedure}"
        folder.mkdir(parents=True, exist_ok=True)
        self.out = gzip.open(folder / f"{case['case_id']}.jsonl.gz", "wt", encoding="utf-8")
        self.seq = 0
        self.out.write(json.dumps({"case_id": case["case_id"], "system": self.inner.name, "version": self.inner.version,
                                   "procedure": self.procedure}) + "\n")

    def _close_trace(self):
        if self.out:
            self.out.close()
            self.out = None

    def close(self):
        try:
            self.inner.close()
        finally:
            self._close_trace()


def manifest(directory, *, cases: str, adapter: Adapter, procedure: str, split: str, argv: list[str], sample: str = "full") -> dict:
    root = Path(__file__).resolve().parent.parent
    sources = sorted(p for p in root.rglob("*.py") if "tests" not in p.parts and "__pycache__" not in p.parts)
    try:
        commit = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", "."], capture_output=True, text=True).stdout.strip())
    except OSError:
        commit, dirty = "unknown", True
    adapter_file = inspect.getsourcefile(type(adapter))
    data = {
        "format": "atmem-bench-incident-run-v1",
        "system": adapter.name, "version": adapter.version, "procedure": procedure, "split": split, "sample": sample,
        "cases_sha256": sha256(cases),
        "harness_commit": commit, "harness_dirty": dirty,
        "adapter_file": os.path.relpath(adapter_file, root) if adapter_file else None,
        "source_sha256": {str(p.relative_to(root)): sha256(p) for p in sources},
        "settings": {k: os.environ[k] for k in _ENV if k in os.environ},
        "python": sys.version.split()[0], "platform": platform.platform(),
        "command": " ".join(argv), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    Path(directory).mkdir(parents=True, exist_ok=True)
    (Path(directory) / f"manifest-{adapter.name}-{procedure}.json").write_text(json.dumps(data, indent=2))
    return data
