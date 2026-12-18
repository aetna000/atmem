"""The contract every session-history adapter implements.

An adapter reads one agent host's own session files (or database) read-only
and turns them into :class:`SessionInfo` and :class:`Turn` values. It never
writes to a source, never redacts (the pipeline does that) and never fails on
a record type it does not know: it counts it in ``state["unknown_types"]``
and moves on.

The pipeline finds adapters by host name through
:mod:`atmem.history.adapters` (module ``atmem.history.adapters.<host>``), so a
new host plugs in by adding one module with a class whose ``host`` attribute
names it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Protocol, runtime_checkable


KINDS = frozenset({"prompt", "answer", "tool_call", "tool_result", "summary", "compaction", "context"})
ROLES = frozenset({"user", "assistant", "tool", "system"})


@dataclass(frozen=True)
class Turn:
    host: str            # "claude" | "codex" | "gemini" | "cursor" | "api"
    native_session: str  # host's session id
    seq: int             # 0-based order within the session
    native_id: str | None
    ts: str | None       # ISO-8601 UTC
    role: str            # "user" | "assistant" | "tool" | "system"
    kind: str            # prompt|answer|tool_call|tool_result|summary|compaction|context
    content: str         # raw text (redaction happens later in the pipeline)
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


@runtime_checkable
class Adapter(Protocol):
    host: str

    def roots(self) -> list[Path]: ...

    def discover(self) -> Iterator[Path]: ...  # session files or DBs

    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]: ...
    # returns new offset (DB sources return 0 and use state for change tracking)
