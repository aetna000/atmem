"""Temporary stand-in for ``atmem.history.adapters.base``.

The real module is written on the core history branch. Until it lands, this
shim defines ``Turn``/``SessionInfo``/``Adapter`` exactly as the 2.9 plan
specifies and registers them under the real module name. It does nothing when
the real module imports, so the tests keep working after the merge.
"""

from __future__ import annotations

import importlib
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Protocol

MODULE = "atmem.history.adapters.base"


@dataclass(frozen=True)
class Turn:
    host: str
    native_session: str
    seq: int
    native_id: str | None
    ts: str | None
    role: str
    kind: str
    content: str
    tool_name: str | None = None
    src_offset: int | None = None
    src_len: int | None = None


@dataclass(frozen=True)
class SessionInfo:
    host: str
    native_session: str
    title: str | None
    cwd: str | None
    git_branch: str | None
    started_at: str | None
    parent_native_session: str | None = None


class Adapter(Protocol):
    host: str

    def roots(self) -> list[Path]: ...

    def discover(self) -> Iterator[Path]: ...

    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]: ...


def install() -> bool:
    """Register the shim if the real base module is missing. True if installed."""

    try:
        importlib.import_module(MODULE)
        return False
    except ImportError:
        pass
    module = types.ModuleType(MODULE)
    module.Turn = Turn
    module.SessionInfo = SessionInfo
    module.Adapter = Adapter
    module.__shim__ = True
    Turn.__module__ = SessionInfo.__module__ = Adapter.__module__ = MODULE
    sys.modules[MODULE] = module
    return True
