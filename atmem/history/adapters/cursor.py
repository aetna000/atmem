"""Read-only adapter for Cursor chat (Composer / Agent) history.

Cursor keeps every chat in one SQLite file per OS user::

    macOS    ~/Library/Application Support/Cursor/User/globalStorage/state.vscdb
    Linux    $XDG_CONFIG_HOME (or ~/.config)/Cursor/User/globalStorage/state.vscdb
    Windows  %APPDATA%\\Cursor\\User\\globalStorage\\state.vscdb

Table ``cursorDiskKV(key TEXT, value BLOB)`` holds JSON values:

* ``composerData:<composerId>``: one conversation. ``name`` (title),
  ``createdAt``/``lastUpdatedAt`` (epoch ms), ``status``,
  ``subComposerIds`` and ``latestConversationSummary.summary.summary``.
  Newer files (``_v`` 3 and up) list the turns in order in
  ``fullConversationHeadersOnly: [{bubbleId, type, serverBubbleId?}]``; older
  ones (no ``_v``) carry the whole bubbles inline in ``conversation``. The value
  can be NULL.
* ``bubbleId:<composerId>:<bubbleId>``: one message. ``type`` 1 is the user,
  2 the assistant. ``text`` is plain text (``richText`` is the editor's JSON);
  ``toolFormerData {name, rawArgs|params, result|error, status, toolCallId}``
  marks a tool call and its result; ``thinking`` is skipped.

The database is opened with ``mode=ro`` only. When Cursor is writing, the read
is retried briefly and then skipped for this pass (counted in
``state["locked_skips"]``). ``parse`` always returns offset 0: change tracking
lives in ``state`` (a hash of each composer's value, and per turn its seq and a
content hash), so unchanged conversations cost one hash and repeated passes
return no duplicates.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any, Iterator

from atmem.history.adapters.base import SessionInfo, Turn
from atmem.history.adapters._local import compact_json, count_unknown, iso_utc, short_hash
from atmem.home.layout import user_home

HOST = "cursor"
DB_NAME = "state.vscdb"
TOOL_ARGS_LIMIT = 2000
_COMPOSER_PREFIX = "composerData:"
_LIVE_STATUSES = {"generating", "streaming", "running"}
# toolFormerData.status values meaning the call has not finished yet.
_LIVE_TOOL_STATUSES = {"loading", "running", "pending"}


def _platform() -> str:
    return sys.platform


class CursorAdapter:
    """Cursor's global chat database, read-only."""

    host = HOST

    def __init__(
        self,
        roots: list[Path] | None = None,
        *,
        retries: int = 3,
        retry_delay: float = 0.15,
        busy_timeout: float = 0.25,
    ) -> None:
        self._roots = [Path(root) for root in roots] if roots is not None else None
        self.retries = retries
        self.retry_delay = retry_delay
        self.busy_timeout = busy_timeout

    # -- discovery -----------------------------------------------------
    def roots(self) -> list[Path]:
        if self._roots is not None:
            return list(self._roots)
        platform = _platform()
        if platform.startswith("win"):
            appdata = os.environ.get("APPDATA")
            base = Path(appdata) if appdata else user_home() / "AppData" / "Roaming"
        elif platform == "darwin":
            base = user_home() / "Library" / "Application Support"
        else:
            xdg = os.environ.get("XDG_CONFIG_HOME")
            base = Path(xdg) if xdg else user_home() / ".config"
        return [base / "Cursor" / "User" / "globalStorage"]

    def discover(self) -> Iterator[Path]:
        for root in self.roots():
            candidate = root / DB_NAME
            try:
                if candidate.is_file():
                    yield candidate
            except OSError:
                continue

    # -- parsing -------------------------------------------------------
    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]:
        state.setdefault("unknown_types", {})
        snapshot = None
        for attempt in range(self.retries + 1):
            try:
                snapshot = self._read(Path(path), state)
                break
            except sqlite3.OperationalError as exc:
                message = str(exc).lower()
                if ("locked" in message or "busy" in message) and attempt < self.retries:
                    time.sleep(self.retry_delay * (attempt + 1))
                    continue
                if "locked" in message or "busy" in message:
                    state["locked_skips"] = int(state.get("locked_skips", 0)) + 1
                else:
                    state["read_errors"] = int(state.get("read_errors", 0)) + 1
                return [], [], 0
            except sqlite3.DatabaseError:
                state["read_errors"] = int(state.get("read_errors", 0)) + 1
                return [], [], 0
        if snapshot is None:
            return [], [], 0
        return (*_Builder(state).build(snapshot), 0)

    def _connect(self, path: Path) -> sqlite3.Connection:
        uri = path.absolute().as_uri() + "?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=self.busy_timeout, check_same_thread=False)

    def _read(self, path: Path, state: dict) -> dict:
        """Everything this pass needs, read before any state is changed."""

        known: dict = state.get("composers", {})
        connection = self._connect(path)
        try:
            connection.execute("PRAGMA query_only = ON")
            composers: dict[str, Any] = {}
            for key, value in connection.execute(
                "SELECT key, value FROM cursorDiskKV WHERE key >= ? AND key < ?",
                (_COMPOSER_PREFIX, _COMPOSER_PREFIX[:-1] + ";"),
            ):
                composer_id = key[len(_COMPOSER_PREFIX):]
                signature = _value_hash(value)
                if known.get(composer_id, {}).get("sig") == signature and signature is not None:
                    continue
                composers[composer_id] = (signature, value)
            bubbles: dict[str, dict[str, Any]] = {}
            for composer_id in composers:
                low = f"bubbleId:{composer_id}:"
                rows = connection.execute(
                    "SELECT key, value FROM cursorDiskKV WHERE key >= ? AND key < ?",
                    (low, low[:-1] + ";"),
                ).fetchall()
                bubbles[composer_id] = {key[len(low):]: value for key, value in rows}
        finally:
            connection.close()
        return {"composers": composers, "bubbles": bubbles}


def _value_hash(value: Any) -> str | None:
    if value is None:
        return None
    raw = value if isinstance(value, bytes) else str(value).encode("utf-8", "replace")
    return hashlib.sha256(raw).hexdigest()[:20]


def _loads(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return json.loads(value)


class _Builder:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.known: dict = state.setdefault("composers", {})
        self.parents: dict = state.setdefault("parents", {})
        self.live: set[str] = set()

    def build(self, snapshot: dict) -> tuple[list[SessionInfo], list[Turn]]:
        parsed: dict[str, dict] = {}
        for composer_id, (signature, value) in snapshot["composers"].items():
            if value is None:
                continue
            try:
                data = _loads(value)
            except ValueError:
                count_unknown(self.state, "composerData:nonjson")
                continue
            if not isinstance(data, dict):
                count_unknown(self.state, "composerData:" + type(data).__name__)
                continue
            parsed[composer_id] = data
            for child in data.get("subComposerIds") or []:
                if isinstance(child, str) and child:
                    self.parents[child] = composer_id
            parent = data.get("parentComposerId")
            if isinstance(parent, str) and parent:
                self.parents[composer_id] = parent
        sessions: list[SessionInfo] = []
        turns: list[Turn] = []
        for composer_id, data in parsed.items():
            signature = snapshot["composers"][composer_id][0]
            info, new_turns = self._composer(composer_id, data, snapshot["bubbles"].get(composer_id, {}))
            entry = self.known.setdefault(composer_id, {})
            live = (
                data.get("status") in _LIVE_STATUSES
                or bool(data.get("generatingBubbleIds"))
                or composer_id in self.live
            )
            # A conversation still being written is read again next pass.
            entry["sig"] = None if live else signature
            sig = short_hash(info.title, info.cwd, info.started_at, info.parent_native_session)
            if entry.get("info") != sig:
                sessions.append(info)
                entry["info"] = sig
            turns.extend(new_turns)
        return sessions, turns

    def _composer(self, composer_id: str, data: dict, bubble_rows: dict[str, Any]) -> tuple[SessionInfo, list[Turn]]:
        entry = self.known.setdefault(composer_id, {})
        tracked: dict = entry.setdefault("t", {})  # native id -> [seq, content hash]
        pending: list[tuple[str, dict]] = []
        cwd: str | None = None

        ordered: list[dict] = []
        headers = data.get("fullConversationHeadersOnly")
        if isinstance(headers, list):
            for header in headers:
                if not isinstance(header, dict) or not isinstance(header.get("bubbleId"), str):
                    count_unknown(self.state, "header:" + type(header).__name__)
                    continue
                raw = bubble_rows.get(header["bubbleId"])
                if raw is None:
                    self.state["missing_bubbles"] = int(self.state.get("missing_bubbles", 0)) + 1
                    continue
                try:
                    bubble = _loads(raw)
                except ValueError:
                    count_unknown(self.state, "bubble:nonjson")
                    continue
                if isinstance(bubble, dict):
                    bubble.setdefault("bubbleId", header["bubbleId"])
                    ordered.append(bubble)
                else:
                    count_unknown(self.state, "bubble:" + type(bubble).__name__)
        elif isinstance(data.get("conversation"), list):
            ordered = [b for b in data["conversation"] if isinstance(b, dict) and isinstance(b.get("bubbleId"), str)]

        for bubble in ordered:
            if cwd is None and isinstance(bubble.get("lastTerminalCwd"), str) and bubble["lastTerminalCwd"]:
                cwd = bubble["lastTerminalCwd"]
            pending.extend(self._bubble(bubble))
            tool = bubble.get("toolFormerData")
            if isinstance(tool, dict) and tool.get("status") in _LIVE_TOOL_STATUSES:
                self.live.add(composer_id)

        summary = data.get("latestConversationSummary")
        if isinstance(summary, dict):
            inner = summary.get("summary")
            text = inner.get("summary") if isinstance(inner, dict) else inner
            if isinstance(text, str) and text.strip():
                anchor = summary.get("lastBubbleId") or "latest"
                pending.append(
                    (f"summary:{anchor}", {"ts": None, "role": "system", "kind": "summary", "content": text, "tool_name": None})
                )

        info = SessionInfo(
            host=HOST,
            native_session=composer_id,
            title=data.get("name") if isinstance(data.get("name"), str) and data.get("name") else None,
            cwd=cwd,
            git_branch=None,
            started_at=iso_utc(data.get("createdAt")),
            parent_native_session=self.parents.get(composer_id),
        )

        out: list[Turn] = []
        next_seq = int(entry.get("next", 0))
        for native_id, fields in pending:
            digest = short_hash(fields["kind"], fields["tool_name"], fields["content"])[:10]
            slot = tracked.get(native_id)
            if slot is None:
                slot = [next_seq, None]
                next_seq += 1
                tracked[native_id] = slot
            if slot[1] == digest:
                continue
            slot[1] = digest
            out.append(
                Turn(
                    host=HOST,
                    native_session=composer_id,
                    seq=slot[0],
                    native_id=native_id,
                    ts=fields["ts"],
                    role=fields["role"],
                    kind=fields["kind"],
                    content=fields["content"],
                    tool_name=fields["tool_name"],
                )
            )
        entry["next"] = next_seq
        return info, out

    def _bubble(self, bubble: dict) -> list[tuple[str, dict]]:
        bubble_id = bubble["bubbleId"]
        btype = bubble.get("type")
        ts = iso_utc(bubble.get("createdAt"))
        timing = bubble.get("timingInfo")
        if ts is None and isinstance(timing, dict):
            ts = iso_utc(timing.get("clientStartTime"))
        text = bubble.get("text") if isinstance(bubble.get("text"), str) else ""
        if not text.strip() and isinstance(bubble.get("richText"), str):
            text = _rich_text(bubble["richText"])
        out: list[tuple[str, dict]] = []
        if btype == 1:
            if text.strip():
                out.append((bubble_id, {"ts": ts, "role": "user", "kind": "prompt", "content": text, "tool_name": None}))
        elif btype == 2:
            if text.strip():
                out.append((bubble_id, {"ts": ts, "role": "assistant", "kind": "answer", "content": text, "tool_name": None}))
        else:
            count_unknown(self.state, f"bubble:type={btype}")
            return out
        tool = bubble.get("toolFormerData")
        if isinstance(tool, dict) and (tool.get("name") or tool.get("toolCallId")):
            name = tool.get("name") if isinstance(tool.get("name"), str) and tool.get("name") else f"tool:{tool.get('tool')}"
            args = tool.get("rawArgs") if tool.get("rawArgs") not in (None, "") else tool.get("params")
            call = name if args in (None, "", {}) else f"{name} {_json_text(args, TOOL_ARGS_LIMIT)}"
            out.append((f"{bubble_id}:call", {"ts": ts, "role": "assistant", "kind": "tool_call", "content": call, "tool_name": name}))
            result = ""
            if tool.get("result") not in (None, ""):
                result = _json_text(tool["result"])
            elif tool.get("error") not in (None, ""):
                result = "error: " + _json_text(tool["error"])
            status = tool.get("status")
            if result and isinstance(status, str) and status not in ("completed", "success"):
                result = f"[{status}] {result}"
            if result:
                out.append((f"{bubble_id}:result", {"ts": ts, "role": "tool", "kind": "tool_result", "content": result, "tool_name": name}))
        return out


def _json_text(value: Any, limit: int | None = None) -> str:
    """Tool args/results are JSON strings in Cursor; keep them compact."""

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return value if limit is None or len(value) <= limit else value[:limit] + "…"
    return compact_json(value, limit)


def _rich_text(raw: str) -> str:
    """Plain text out of Cursor's editor JSON (Lexical): text nodes, one line per block."""

    try:
        tree = json.loads(raw)
    except ValueError:
        return ""
    lines: list[str] = []

    def walk(node: Any, sink: list[str]) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("text"), str):
                sink.append(node["text"])
            children = node.get("children")
            if isinstance(children, list):
                if node.get("type") in ("paragraph", "heading", "quote", "listitem", "code"):
                    block: list[str] = []
                    for child in children:
                        walk(child, block)
                    lines.append("".join(block))
                else:
                    for child in children:
                        walk(child, sink)
        elif isinstance(node, list):
            for child in node:
                walk(child, sink)

    rest: list[str] = []
    walk(tree.get("root", tree) if isinstance(tree, dict) else tree, rest)
    if rest:
        lines.append("".join(rest))
    return "\n".join(line for line in lines if line is not None).strip()
