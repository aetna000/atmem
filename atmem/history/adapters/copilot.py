"""GitHub Copilot CLI session files: ``~/.copilot/session-state/<session>/events.jsonl``.

``$COPILOT_HOME`` moves the whole ``~/.copilot`` folder. Each line is one
event ``{"type", "id", "parentId", "timestamp", "data"}``. The session title
Copilot generates lives next to it in ``workspace.yaml`` (``name:``). Files
are read, never written.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterator

from ._jsonl import count_unknown, iso, iter_records, next_seq, os_path, read_lines, short_json, walk_files
from .base import SessionInfo, Turn

# Events that carry no conversation text worth keeping: hooks, injected
# instructions and the system prompt, permission prompts, model/usage
# bookkeeping and turn markers.
SKIPPED = frozenset({
    "assistant.turn_start", "assistant.turn_end", "hook.start", "hook.end", "instruction.update",
    "system.message", "permission.requested", "permission.completed", "session.info", "session.error",
    "session.model_change", "session.mode_changed", "session.mode_notice_delivered", "session.usage_record",
    "session.usage_checkpoint", "session.tool_baseline", "session.auto_mode_resolved", "session.shutdown",
    "session.compaction_start",
})
_TITLE_FILE = "workspace.yaml"
_TITLE_MAX_BYTES = 64 * 1024


def _home() -> Path:
    from atmem.home.layout import user_home

    return user_home()


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _yaml_scalar(lines: list[str], index: int, raw: str) -> str:
    """The value of a one-level ``key: value`` line, including ``|``/``>`` block scalars."""
    value = raw.strip()
    if value[:1] in {"|", ">"} and len(value) <= 3:
        block: list[str] = []
        for line in lines[index + 1:]:
            if line.strip() and not line[:1].isspace():
                break
            block.append(line.strip())
        joiner = "\n" if value[0] == "|" else " "
        return joiner.join(part for part in block if part)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        inner = value[1:-1]
        return inner.replace("''", "'") if value[0] == "'" else inner.replace('\\"', '"').replace("\\\\", "\\")
    return value


def read_title(folder: Path) -> str | None:
    """Copilot's session name from ``workspace.yaml``, or None (read-only, best effort)."""
    try:
        with open(os_path(folder / _TITLE_FILE), "rb") as stream:
            data = stream.read(_TITLE_MAX_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None
    lines = data.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("name:"):
            title = " ".join(_yaml_scalar(lines, index, line[5:]).split())
            return title[:200] or None
    return None


class CopilotAdapter:
    host = "copilot"

    def __init__(self, root: str | Path | None = None) -> None:
        self._root = Path(root) if root is not None else None

    def _base(self) -> Path:
        if self._root is not None:
            return self._root
        configured = os.environ.get("COPILOT_HOME")
        return Path(configured).expanduser() if configured else _home() / ".copilot"

    def roots(self) -> list[Path]:
        return [self._base() / "session-state"]

    def discover(self) -> Iterator[Path]:
        for root in self.roots():
            yield from walk_files(root, lambda parts: len(parts) == 2 and parts[1] == "events.jsonl", 1)

    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]:
        path = Path(path)
        lines, offset = read_lines(path, start_offset)
        if not state.get("session"):
            state["session"] = path.parent.name
        sessions: list[SessionInfo] = []
        turns: list[Turn] = []
        calls: dict[str, str] = state.setdefault("calls", {})

        def emit_session() -> None:
            state["announced"] = True
            sessions.append(SessionInfo(self.host, state["session"], state.get("title"), state.get("cwd"),
                                        state.get("git_branch"), state.get("started_at")))

        def add(row: dict[str, Any], at: int, size: int, role: str, kind: str, text: str,
                tool: str | None = None) -> None:
            if not text or not text.strip():
                return
            native = row.get("id") if isinstance(row.get("id"), str) and row["id"] else None
            session = state["session"]
            turns.append(Turn(self.host, session, next_seq(state, session), native, iso(row.get("timestamp")),
                              role, kind, text, tool, at, size))

        for at, size, row in iter_records(lines, state):
            kind = row.get("type")
            data = row.get("data") if isinstance(row.get("data"), dict) else {}
            if kind == "session.start":
                if _text(data.get("sessionId")):
                    state["session"] = data["sessionId"]
                context = data.get("context") if isinstance(data.get("context"), dict) else {}
                state["cwd"] = _text(context.get("cwd")) or state.get("cwd")
                state["git_branch"] = _text(context.get("branch")) or state.get("git_branch")
                state["started_at"] = iso(data.get("startTime") or row.get("timestamp")) or state.get("started_at")
                state["title"] = read_title(path.parent) or state.get("title")
                emit_session()
                continue
            if kind == "session.context_changed":
                # The session keeps the folder it started in; this only fills a gap.
                if not state.get("cwd") and _text(data.get("cwd")):
                    state["cwd"] = data["cwd"]
                    emit_session()
                continue
            if kind in SKIPPED:
                continue
            if kind == "user.message":
                # ``content`` is what the person typed; ``transformedContent`` adds injected context.
                add(row, at, size, "user", "prompt", _text(data.get("content")))
            elif kind == "assistant.message":
                # Only the visible answer; reasoning fields are never kept.
                add(row, at, size, "assistant", "answer", _text(data.get("content")))
            elif kind == "tool.execution_start":
                name = _text(data.get("mcpToolName")) or _text(data.get("toolName")) or "tool"
                if _text(data.get("toolCallId")):
                    calls[data["toolCallId"]] = name
                    if len(calls) > 4000:
                        for stale in list(calls)[:2000]:
                            del calls[stale]
                add(row, at, size, "assistant", "tool_call", f"{name} {short_json(data.get('arguments'))}", name)
            elif kind == "tool.execution_complete":
                result = data.get("result")
                if isinstance(result, dict):
                    text = _text(result.get("content")) or _text(result.get("detailedContent"))
                else:
                    text = _text(result) or (short_json(result) if result is not None else "")
                error = data.get("error") if isinstance(data.get("error"), dict) else None
                if not text and error:
                    text = f"error: {_text(error.get('message')) or _text(error.get('code')) or 'tool failed'}"
                add(row, at, size, "tool", "tool_result", text or "(no output)", calls.get(str(data.get("toolCallId"))))
            elif kind == "session.compaction_complete":
                summary = _text(data.get("summaryContent")) or _text(data.get("summary"))
                add(row, at, size, "system", "compaction", summary or "Conversation compacted")
            else:
                count_unknown(state, str(kind))
        if not state.get("announced") and (turns or start_offset == 0):
            state["title"] = state.get("title") or read_title(path.parent)
            emit_session()
        elif state.get("announced") and turns:
            title = read_title(path.parent)
            if title and title != state.get("title"):
                state["title"] = title
                emit_session()
        return sessions, turns, offset
