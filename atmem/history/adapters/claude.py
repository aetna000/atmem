"""Claude Code session files: ``~/.claude/projects/<project>/<session>.jsonl``.

Subagent transcripts (``<project>/<session>/subagents/agent-<id>.jsonl``) are
child sessions of the session that started them. Files are read, never written.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterator

from ._jsonl import block_text, count_unknown, iso, iter_records, next_seq, read_lines, short_json, walk_files
from .base import SessionInfo, Turn

# Record types that carry no conversation text worth keeping.
SKIPPED = frozenset({
    "attachment", "api-request", "api-request-blob", "api-request-shape",
    "file-history-snapshot", "file-history-delta", "queue-operation", "mode",
    "permission-mode", "pr-link", "session-owner", "atis-latch", "last-prompt",
    "tools-used", "cost-state", "frame-link", "artifact-autoreact-ledger",
    "artifact-comment-monitor", "progress", "custom-title", "tag",
})
SKIPPED_SYSTEM = frozenset({"informational", "local_command", "stop_hook_summary", "turn_duration", "api_error"})
# Text Claude Code itself injects into the user channel.
CONTEXT_PREFIXES = (
    "<command-name", "<command-message", "<command-args", "<local-command-caveat",
    "<local-command-stdout", "<local-command-stderr", "<task-notification", "<system-reminder",
    "<user-prompt-submit-hook", "Caveat: The messages below were generated",
)


def _home() -> Path:
    from atmem.home.layout import user_home

    return user_home()


class ClaudeAdapter:
    host = "claude"

    def __init__(self, root: str | Path | None = None) -> None:
        self._root = Path(root) if root is not None else None

    def roots(self) -> list[Path]:
        if self._root is not None:
            return [self._root]
        configured = os.environ.get("CLAUDE_CONFIG_DIR")
        base = Path(configured).expanduser() if configured else _home() / ".claude"
        return [base / "projects"]

    def discover(self) -> Iterator[Path]:
        def accept(parts: tuple[str, ...]) -> bool:
            if len(parts) == 2:
                return parts[1].endswith(".jsonl")
            return (len(parts) == 4 and parts[2] == "subagents" and parts[3].startswith("agent-")
                    and parts[3].endswith(".jsonl"))

        for root in self.roots():
            yield from walk_files(root, accept, 3)

    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]:
        lines, offset = read_lines(path, start_offset)
        path = Path(path)
        child = path.parent.name == "subagents"
        if child:
            session = path.stem.removeprefix("agent-")
            parent = path.parent.parent.name
        else:
            session, parent = path.stem, None
        sessions: list[SessionInfo] = []
        turns: list[Turn] = []
        tools: dict[str, str] = state.setdefault("tools", {})

        def emit_session(title: str | None = None) -> None:
            sessions.append(SessionInfo(self.host, session, title or state.get("title"), state.get("cwd"),
                                        state.get("git_branch"), state.get("started_at"), parent))

        def add(row: dict[str, Any], at: int, size: int, role: str, kind: str, text: str,
                tool: str | None = None, part: int | str | None = None) -> None:
            if not text or not text.strip():
                return
            native = row.get("uuid")
            if isinstance(native, str) and part is not None:
                native = f"{native}#{part}"
            turns.append(Turn(self.host, session, next_seq(state, session), native if isinstance(native, str) else None,
                              iso(row.get("timestamp")), role, kind, text, tool, at, size))

        for at, size, row in iter_records(lines, state):
            kind = row.get("type")
            if not state.get("started_at") and row.get("timestamp"):
                state["started_at"] = iso(row.get("timestamp"))
            if not state.get("cwd") and isinstance(row.get("cwd"), str):
                state["cwd"] = row["cwd"]
                if isinstance(row.get("gitBranch"), str) and row["gitBranch"]:
                    state["git_branch"] = row["gitBranch"]
                state["announced"] = True
                emit_session()
            elif not state.get("announced") and state.get("started_at"):
                state["announced"] = True
                emit_session()
            if kind == "ai-title" or (kind == "summary" and isinstance(row.get("summary"), str)):
                title = row.get("aiTitle") if kind == "ai-title" else row.get("summary")
                if isinstance(title, str) and title.strip():
                    state["title"] = title.strip()[:200]
                    emit_session(state["title"])
                continue
            if kind in SKIPPED:
                continue
            message = row.get("message") if isinstance(row.get("message"), dict) else {}
            if kind == "user":
                content = message.get("content")
                if row.get("isCompactSummary"):
                    add(row, at, size, "user", "summary", block_text(content))
                    continue
                if isinstance(content, str):
                    meta = row.get("isMeta") or content.lstrip().startswith(CONTEXT_PREFIXES)
                    add(row, at, size, "user", "context" if meta else "prompt", content)
                    continue
                if not isinstance(content, list):
                    count_unknown(state, "user:<no-content>")
                    continue
                texts: list[str] = []
                for index, block in enumerate(content):
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "tool_result":
                        name = tools.get(str(block.get("tool_use_id")))
                        add(row, at, size, "tool", "tool_result", block_text(block.get("content")) or "(no output)",
                            name, index)
                    elif block.get("type") in {"text", "image"}:
                        texts.append(block_text([block]))
                    else:
                        count_unknown(state, f"user:{block.get('type')}")
                text = "\n".join(t for t in texts if t)
                if text:
                    meta = row.get("isMeta") or text.lstrip().startswith(CONTEXT_PREFIXES)
                    mixed = any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
                    add(row, at, size, "user", "context" if meta else "prompt", text, None,
                        "text" if mixed else None)
                continue
            if kind == "assistant":
                content = message.get("content")
                if isinstance(content, str):
                    add(row, at, size, "assistant", "answer", content)
                    continue
                if not isinstance(content, list):
                    continue
                for index, block in enumerate(content):
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "text":
                        add(row, at, size, "assistant", "answer", str(block.get("text") or ""), None, index)
                    elif btype in {"tool_use", "server_tool_use"}:
                        name = str(block.get("name") or "tool")
                        if isinstance(block.get("id"), str):
                            tools[block["id"]] = name
                            if len(tools) > 4000:
                                for stale in list(tools)[:2000]:
                                    del tools[stale]
                        add(row, at, size, "assistant", "tool_call", f"{name} {short_json(block.get('input'))}",
                            name, index)
                    elif btype in {"thinking", "redacted_thinking"}:
                        continue
                    else:
                        count_unknown(state, f"assistant:{btype}")
                continue
            if kind == "system":
                sub = row.get("subtype")
                if sub == "compact_boundary":
                    add(row, at, size, "system", "compaction", str(row.get("content") or "Conversation compacted"))
                elif sub == "away_summary":
                    add(row, at, size, "system", "summary", str(row.get("content") or ""))
                elif sub not in SKIPPED_SYSTEM:
                    count_unknown(state, f"system/{sub}")
                continue
            count_unknown(state, str(kind))
        if not state.get("announced") and (turns or start_offset == 0):
            state["announced"] = True
            emit_session()
        return sessions, turns, offset
