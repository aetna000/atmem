"""Codex rollout files: ``~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl``.

Archived sessions (``~/.codex/archived_sessions``) are read too. A session
that moves from one to the other keeps its turn ids. Files are read, never
written.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
from typing import Any, Iterator

from ._jsonl import block_text, count_unknown, iso, iter_records, next_seq, read_lines, short_json, walk_files
from .base import SessionInfo, Turn

SKIPPED = frozenset({
    "event_msg", "token_count", "token_usage_record", "world_state", "turn_context",
    "inter_agent_communication_metadata",
})
SKIPPED_ITEMS = frozenset({
    "reasoning", "additional_tools", "configuration_update", "web_search_call",
    "local_shell_call_output", "image_generation_call",
})
# Text Codex itself injects as a user message.
CONTEXT_PREFIXES = (
    "<environment_context", "<codex_internal_context", "<image", "</image", "<user_instructions",
    "# AGENTS.md", "<realtime_delegation", "<send_user_message", "<turn_aborted", "<user_shell_command",
    "<permissions", "<subagent", "<INSTRUCTIONS>",
)
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_TEXT_TYPES = ("text", "input_text", "output_text")


def _home() -> Path:
    from atmem.home.layout import user_home

    return user_home()


class CodexAdapter:
    host = "codex"

    def __init__(self, root: str | Path | None = None) -> None:
        self._root = Path(root) if root is not None else None

    def _base(self) -> Path:
        if self._root is not None:
            return self._root
        configured = os.environ.get("CODEX_HOME")
        return Path(configured).expanduser() if configured else _home() / ".codex"

    def roots(self) -> list[Path]:
        base = self._base()
        return [base / "sessions", base / "archived_sessions"]

    def discover(self) -> Iterator[Path]:
        for root in self.roots():
            yield from walk_files(root, lambda parts: parts[-1].startswith("rollout-") and parts[-1].endswith(".jsonl"), 6)

    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]:
        lines, offset = read_lines(path, start_offset)
        if not state.get("session"):
            match = _UUID.search(Path(path).stem)
            state["session"] = match.group(0).lower() if match else Path(path).stem
        sessions: list[SessionInfo] = []
        turns: list[Turn] = []
        calls: dict[str, str] = state.setdefault("calls", {})

        def add(row: dict[str, Any], at: int, size: int, role: str, kind: str, text: str,
                tool: str | None = None) -> None:
            if not text or not text.strip():
                return
            payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
            native = payload.get("id") if isinstance(payload.get("id"), str) else None
            if native is None and isinstance(row.get("ordinal"), int):
                native = f"ord{row['ordinal']}"
            session = state["session"]
            turns.append(Turn(self.host, session, next_seq(state, session), native, iso(row.get("timestamp")),
                              role, kind, text, tool, at, size))

        for at, size, row in iter_records(lines, state):
            kind = row.get("type")
            payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
            if kind == "session_meta":
                if isinstance(payload.get("id"), str) and payload["id"]:
                    state["session"] = payload["id"]
                git = payload.get("git") if isinstance(payload.get("git"), dict) else {}
                parent = payload.get("forked_from_id") or payload.get("parent_thread_id")
                sessions.append(SessionInfo(
                    self.host, state["session"], None,
                    payload.get("cwd") if isinstance(payload.get("cwd"), str) else None,
                    git.get("branch") if isinstance(git.get("branch"), str) else None,
                    iso(payload.get("timestamp") or row.get("timestamp")),
                    parent if isinstance(parent, str) and parent else None))
                state["announced"] = True
                continue
            if kind in SKIPPED:
                continue
            if kind == "compacted":
                add(row, at, size, "system", "compaction", str(payload.get("message") or "Conversation compacted"))
                continue
            if kind == "realtime_item":
                if payload.get("type") == "transcript_segment" and payload.get("role") in {"user", "assistant"}:
                    role = payload["role"]
                    add(row, at, size, role, "prompt" if role == "user" else "answer", str(payload.get("text") or ""))
                continue
            if kind != "response_item":
                count_unknown(state, str(kind))
                continue
            item = payload.get("type")
            if item == "message":
                role = payload.get("role")
                text = block_text(payload.get("content"), types=_TEXT_TYPES)
                if role == "user":
                    context = text.lstrip().startswith(CONTEXT_PREFIXES)
                    add(row, at, size, "user", "context" if context else "prompt", text)
                elif role == "assistant":
                    add(row, at, size, "assistant", "answer", text)
                elif role not in {"developer", "system"}:
                    count_unknown(state, f"message:{role}")
            elif item in {"function_call", "custom_tool_call", "local_shell_call", "tool_search_call"}:
                name = str(payload.get("name") or item)
                if isinstance(payload.get("call_id"), str):
                    calls[payload["call_id"]] = name
                    if len(calls) > 4000:
                        for stale in list(calls)[:2000]:
                            del calls[stale]
                arguments = payload.get("arguments", payload.get("input", payload.get("action")))
                add(row, at, size, "assistant", "tool_call", f"{name} {short_json(arguments)}", name)
            elif isinstance(item, str) and item.endswith("_output"):
                output = payload.get("output")
                if isinstance(output, dict):
                    output = output.get("content", output.get("output", output))
                text = output if isinstance(output, str) else block_text(output, types=_TEXT_TYPES) or short_json(output)
                add(row, at, size, "tool", "tool_result", text or "(no output)", calls.get(str(payload.get("call_id"))))
            elif item == "agent_message":
                add(row, at, size, "assistant", "context", block_text(payload.get("content"), types=_TEXT_TYPES))
            elif item in SKIPPED_ITEMS:
                continue
            else:
                count_unknown(state, f"response_item/{item}")
        if not state.get("announced") and (turns or start_offset == 0):
            state["announced"] = True
            sessions.append(SessionInfo(self.host, state["session"], None, None, None, None))
        return sessions, turns, offset
