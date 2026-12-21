"""Read-only adapter for GitHub Copilot Chat in VS Code.

VS Code keeps one folder of per-workspace data and one of global data under
its user directory (VS Code Insiders uses ``Code - Insiders`` instead of
``Code``)::

    macOS    ~/Library/Application Support/Code/User
    Linux    $XDG_CONFIG_HOME (or ~/.config)/Code/User
    Windows  %APPDATA%\\Code\\User

Chat sessions live at::

    <user>/workspaceStorage/<hash>/chatSessions/<sessionId>.json[l]
    <user>/workspaceStorage/<hash>/workspace.json            ({"folder": <uri>} or {"workspace": <uri>})
    <user>/globalStorage/emptyWindowChatSessions/<sessionId>.json[l]   (no folder open)

Two file forms exist:

* ``<id>.json`` (older): one JSON object rewritten whole on each change:
  ``{version, sessionId, creationDate (ms), customTitle?, requests: [...]}``.
* ``<id>.jsonl`` (newer): a mutation log replayed from the start. Each line is
  ``{"kind": 0, "v": <whole session>}`` (the first line, a snapshot),
  ``{"kind": 1, "k": [path...], "v": value}`` (set the value at a path),
  ``{"kind": 2, "k": [path...], "v": [items], "i"?: n}`` (append items to the
  array at a path, first cutting it to length ``n`` when ``i`` is given) or
  ``{"kind": 3, "k": [path...]}`` (delete the value at a path). Paths mix
  keys and array indexes, e.g. ``["requests", 4, "response"]``.

Each request is ``{requestId, responseId, timestamp (ms), message: {text,
parts}, response: [parts], ...}``. Response parts without ``kind`` (or with
``kind: "markdownContent"``) are the answer's markdown, ``inlineReference``
parts are file or symbol links inside it, ``toolInvocationSerialized`` parts
are tool calls (with terminal commands and output in ``toolSpecificData`` and
other tool input/output in ``resultDetails``). Thinking, progress, edits and
UI parts are skipped; part kinds not listed here are counted in
``state["unknown_types"]``.

Both forms are read whole and ``parse`` returns offset 0. Turns are keyed by
request id, response id and tool call id, and ``state`` remembers each key's
seq and a content hash, so re-reading a file returns only what changed, with
the same seq and native id so the indexer upserts it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Iterator
from urllib.parse import unquote, urlsplit

from atmem.history.adapters.base import SessionInfo, Turn
from atmem.history.adapters._local import compact_json, count_unknown, fs_path, iso_utc, short_hash
from atmem.home.layout import user_home

HOST = "vscode"
PRODUCT_DIRS = ("Code", "Code - Insiders")
WORKSPACE_DIR = "workspaceStorage"
SESSIONS_DIR = "chatSessions"
EMPTY_WINDOW_DIR = ("globalStorage", "emptyWindowChatSessions")
WORKSPACE_FILE = "workspace.json"
TOOL_ARGS_LIMIT = 2000

# Response part kinds that hold the answer's markdown.
_MARKDOWN_KINDS = {None, "markdownContent", "markdownVuln"}
_TOOL_KINDS = {"toolInvocationSerialized", "toolInvocation"}
# Response part kinds with no searchable text of their own (thinking, progress,
# edits already described by their tool call, UI widgets).
_SKIPPED_KINDS = {
    "thinking",
    "prepareToolInvocation",
    "progressMessage",
    "progressTask",
    "progressTaskSerialized",
    "warning",
    "confirmation",
    "elicitation",
    "elicitationSerialized",
    "questionCarousel",
    "mcpServersStarting",
    "undoStop",
    "codeblockUri",
    "textEditGroup",
    "notebookEditGroup",
    "multiDiffData",
    "command",
    "autoModeResolution",
    "codeCitation",
    "reference",
    "treeData",
    "extensions",
    "pullRequest",
}
_DRIVE_PATH = re.compile(r"^/[A-Za-z]:")


def _platform() -> str:
    return sys.platform


class VSCodeAdapter:
    """Copilot Chat sessions in VS Code (and VS Code Insiders), read-only."""

    host = HOST

    def __init__(self, roots: list[Path] | None = None) -> None:
        self._roots = [Path(root) for root in roots] if roots is not None else None

    # -- discovery -----------------------------------------------------
    def roots(self) -> list[Path]:
        """VS Code ``User`` directories, stable first."""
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
        return [base / product / "User" for product in PRODUCT_DIRS]

    def discover(self) -> Iterator[Path]:
        for root in self.roots():
            for workspace in _subdirs(root / WORKSPACE_DIR):
                yield from _session_files(workspace / SESSIONS_DIR)
            yield from _session_files(root.joinpath(*EMPTY_WINDOW_DIR))

    # -- parsing -------------------------------------------------------
    def parse(self, path: Path, start_offset: int, state: dict) -> tuple[list[SessionInfo], list[Turn], int]:
        path = Path(path)
        state.setdefault("unknown_types", {})
        parser = _Parser(path, state)
        if path.suffix == ".jsonl":
            session = parser.replay()
        else:
            session = parser.load_whole()
        if isinstance(session, dict):
            parser.session(session)
        return parser.finish(), parser.turns(), 0


def _entries(directory: Path) -> list[tuple[Path, bool]]:
    try:
        with os.scandir(fs_path(directory)) as it:
            found = []
            for entry in it:
                try:
                    is_dir = entry.is_dir()
                except OSError:
                    continue
                found.append((directory / entry.name, is_dir))
    except OSError:
        return []
    return sorted(found, key=lambda item: item[0].name)


def _subdirs(directory: Path) -> list[Path]:
    return [entry for entry, is_dir in _entries(directory) if is_dir]


def _session_files(directory: Path) -> Iterator[Path]:
    entries = [entry for entry, is_dir in _entries(directory) if not is_dir]
    names = {entry.name for entry in entries}
    for entry in entries:
        if entry.suffix == ".jsonl":
            yield entry
        elif entry.suffix == ".json" and entry.name + "l" not in names:
            # A session moved to the newer log keeps no second copy here.
            yield entry


def _read(path: Path) -> bytes | None:
    try:
        with open(fs_path(path), "rb") as handle:
            return handle.read()
    except OSError:
        return None


class _Parser:
    def __init__(self, path: Path, state: dict) -> None:
        self.path = path
        self.state = state
        self.seq: dict = state.setdefault("seq", {})
        self.hashes: dict = state.setdefault("h", {})
        self.pending: dict[str, dict] = {}
        self.info: dict[str, Any] = {}
        self.size = 0
        # Where each request was added: (offset, length) of its line.
        self.request_src: list[tuple[int, int]] = []

    # -- input ---------------------------------------------------------
    def load_whole(self) -> Any:
        raw = _read(self.path)
        if raw is None:
            return None
        self.size = len(raw)
        try:
            record = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            self.state["bad_lines"] = int(self.state.get("bad_lines", 0)) + 1
            return None
        if not isinstance(record, dict) or not isinstance(record.get("requests"), list):
            count_unknown(self.state, "json:" + (type(record).__name__ if not isinstance(record, dict) else "no-requests"))
            return None
        self.request_src = [(0, self.size)] * len(record["requests"])
        return record

    def replay(self) -> Any:
        raw = _read(self.path)
        if raw is None:
            return None
        end = raw.rfind(b"\n")
        data = raw[: end + 1] if end >= 0 else b""
        tail = raw[end + 1:] if end >= 0 else raw
        self.size = len(data)
        session: Any = None
        position = 0
        lines = data.split(b"\n")[:-1]
        if tail.strip():
            lines.append(tail)  # a last line without newline counts only if it is whole JSON
        for index, raw_line in enumerate(lines):
            line_len = len(raw_line) + 1
            offset = position
            position += line_len
            text = raw_line.rstrip(b"\r").decode("utf-8", "replace").strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except ValueError:
                if index == len(lines) - 1 and raw_line is tail:
                    continue  # still being written
                self.state["bad_lines"] = int(self.state.get("bad_lines", 0)) + 1
                continue
            session = self._apply(session, record, offset, line_len)
        return session

    def _apply(self, session: Any, record: Any, offset: int, length: int) -> Any:
        if not isinstance(record, dict):
            count_unknown(self.state, "line:" + type(record).__name__)
            return session
        kind = record.get("kind")
        if kind == 0:
            value = record.get("v")
            if isinstance(value, dict):
                requests = value.get("requests")
                self.request_src = [(offset, length)] * (len(requests) if isinstance(requests, list) else 0)
                return value
            count_unknown(self.state, "line:kind0-not-object")
            return session
        if kind not in (1, 2, 3):
            count_unknown(self.state, f"line:kind{kind}")
            return session
        keys = record.get("k")
        if not isinstance(session, dict) or not isinstance(keys, list) or not keys:
            count_unknown(self.state, "line:bad-path")
            return session
        try:
            parent = session
            for key in keys[:-1]:
                parent = parent[key]
            last = keys[-1]
            if kind == 1:
                parent[last] = record.get("v")
                if keys == ["requests"] and isinstance(record.get("v"), list):
                    self.request_src = [(offset, length)] * len(record["v"])
            elif kind == 2:
                target = parent[last]
                items = record.get("v")
                if not isinstance(target, list) or not isinstance(items, list):
                    raise TypeError("push to a non-list")
                cut = record.get("i")
                if isinstance(cut, int) and not isinstance(cut, bool):
                    del target[cut:]
                    if keys == ["requests"]:
                        del self.request_src[cut:]
                target.extend(items)
                if keys == ["requests"]:
                    self.request_src.extend([(offset, length)] * len(items))
            else:
                if isinstance(parent, list):
                    parent.pop(last)
                else:
                    parent.pop(last, None)
                if len(keys) == 2 and keys[0] == "requests" and isinstance(last, int) and last < len(self.request_src):
                    self.request_src.pop(last)
        except (KeyError, IndexError, TypeError):
            count_unknown(self.state, "line:bad-path")
        return session

    # -- records -------------------------------------------------------
    def session(self, session: dict) -> None:
        sid = session.get("sessionId")
        self.info["id"] = sid if isinstance(sid, str) and sid else self.path.stem
        title = session.get("customTitle")
        self.info["title"] = title.strip() if isinstance(title, str) and title.strip() else None
        self.info["started_at"] = iso_utc(session.get("creationDate"))
        for index, request in enumerate(session.get("requests") or []):
            src = self.request_src[index] if index < len(self.request_src) else (0, self.size)
            if isinstance(request, dict):
                self._request(request, index, src)
            else:
                count_unknown(self.state, "request:" + type(request).__name__)

    def _request(self, request: dict, index: int, src: tuple[int, int]) -> None:
        rid = request.get("requestId") if isinstance(request.get("requestId"), str) else f"request-{index}"
        resp_id = request.get("responseId") if isinstance(request.get("responseId"), str) else f"{rid}:response"
        ts = iso_utc(request.get("timestamp"))
        answer_ts = iso_utc(request.get("responseTimestamp")) or ts
        prompt = _message_text(request.get("message"))
        if prompt.strip():
            self._add(f"req:{rid}", ts, "user", "prompt", prompt, None, src)
        response = request.get("response")
        if response is None:
            response = []
        if not isinstance(response, list):
            count_unknown(self.state, "response:" + type(response).__name__)
            response = []
        answer: list[str] = []
        for number, part in enumerate(response):
            if not isinstance(part, dict):
                count_unknown(self.state, "part:" + type(part).__name__)
                continue
            kind = part.get("kind")
            if kind in _MARKDOWN_KINDS:
                text = _markdown(part)
                if text is None:
                    count_unknown(self.state, "part:" + str(kind))
                else:
                    answer.append(text)
            elif kind == "inlineReference":
                answer.append(_inline_reference(part))
            elif kind in _TOOL_KINDS:
                self._tool(part, f"{resp_id}:{number}", answer_ts, src)
            elif kind not in _SKIPPED_KINDS:
                count_unknown(self.state, "part:" + str(kind)[:60])
        text = "".join(answer)
        if text.strip():
            self._add(f"resp:{resp_id}", answer_ts, "assistant", "answer", text, None, src)

    def _tool(self, part: dict, fallback_id: str, ts: str | None, src: tuple[int, int]) -> None:
        call_id = part.get("toolCallId") if isinstance(part.get("toolCallId"), str) else fallback_id
        name = part.get("toolId") if isinstance(part.get("toolId"), str) else None
        data = part.get("toolSpecificData") if isinstance(part.get("toolSpecificData"), dict) else {}
        details = part.get("resultDetails")
        detail = ""
        result = ""
        if data.get("kind") == "terminal":
            command = data.get("commandLine")
            if isinstance(command, dict):
                command = command.get("toolEdited") or command.get("original") or command.get("forDisplay")
            detail = command if isinstance(command, str) else ""
            output = data.get("terminalCommandOutput")
            if isinstance(output, dict) and isinstance(output.get("text"), str):
                result = output["text"]
                state = data.get("terminalCommandState")
                code = state.get("exitCode") if isinstance(state, dict) else None
                if isinstance(code, int) and code != 0 and result:
                    result = f"[exit {code}] {result}"
        elif data.get("kind") == "input" and data.get("rawInput") is not None:
            detail = compact_json(data["rawInput"], TOOL_ARGS_LIMIT)
        if not detail and isinstance(details, dict) and isinstance(details.get("input"), str):
            detail = details["input"]
        if not detail:
            detail = _markdown_text(part.get("pastTenseMessage")) or _markdown_text(part.get("invocationMessage"))
        if isinstance(details, dict) and not result:
            texts = []
            for item in details.get("output") or []:
                if isinstance(item, dict) and isinstance(item.get("value"), str) and item.get("isText", True):
                    texts.append(item["value"])
            result = "\n".join(texts)
            if result and details.get("isError"):
                result = "[error] " + result
        label = name or "tool"
        if len(detail) > TOOL_ARGS_LIMIT:
            detail = detail[:TOOL_ARGS_LIMIT] + "…"
        self._add(f"tool:{call_id}", ts, "assistant", "tool_call", f"{label} {detail}".strip(), name, src)
        if result.strip():
            self._add(f"result:{call_id}", ts, "tool", "tool_result", result, name, src)

    def _add(self, native_id: str, ts: str | None, role: str, kind: str, content: str,
             tool_name: str | None, src: tuple[int, int]) -> None:
        # Seq is fixed when a key is first seen; the last copy of it wins.
        if native_id not in self.seq:
            self.seq[native_id] = int(self.state.get("next_seq", 0))
            self.state["next_seq"] = self.seq[native_id] + 1
        self.pending[native_id] = {"ts": ts, "role": role, "kind": kind, "content": content,
                                   "tool_name": tool_name, "src_offset": src[0], "src_len": src[1]}

    # -- output --------------------------------------------------------
    def _native_session(self) -> str:
        return self.info.get("id") or self.path.stem

    def finish(self) -> list[SessionInfo]:
        if "id" not in self.info or (not self.pending and not self.hashes):
            return []  # nothing readable yet, or a chat that was opened but never used
        info = SessionInfo(
            host=HOST,
            native_session=self._native_session(),
            title=self.info.get("title"),
            cwd=_workspace_folder(self.path),
            git_branch=None,
            started_at=self.info.get("started_at"),
        )
        signature = short_hash(info.native_session, info.title, info.cwd, info.started_at)
        if signature == self.state.get("session_sig"):
            return []
        self.state["session_sig"] = signature
        return [info]

    def turns(self) -> list[Turn]:
        native_session = self._native_session()
        out: list[Turn] = []
        for native_id, fields in self.pending.items():
            digest = short_hash(fields["kind"], fields["tool_name"], fields["content"], fields["ts"])
            if self.hashes.get(native_id) == digest:
                continue
            self.hashes[native_id] = digest
            out.append(Turn(host=HOST, native_session=native_session, seq=self.seq[native_id], native_id=native_id,
                            ts=fields["ts"], role=fields["role"], kind=fields["kind"], content=fields["content"],
                            tool_name=fields["tool_name"], src_offset=fields["src_offset"],
                            src_len=fields["src_len"]))
        out.sort(key=lambda turn: turn.seq)
        return out


def _message_text(message: Any) -> str:
    if isinstance(message, str):
        return message
    if not isinstance(message, dict):
        return ""
    if isinstance(message.get("text"), str):
        return message["text"]
    parts = message.get("parts")
    if isinstance(parts, list):
        return "".join(p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str))
    return ""


def _markdown(part: dict) -> str | None:
    """The markdown of an answer part, or None when the part has none."""
    if isinstance(part.get("value"), str):
        return part["value"]
    content = part.get("content")
    if isinstance(content, dict) and isinstance(content.get("value"), str):
        return content["value"]
    if isinstance(content, str):
        return content
    return None


def _markdown_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get("value"), str):
        return value["value"]
    return ""


def _inline_reference(part: dict) -> str:
    if isinstance(part.get("name"), str) and part["name"]:
        return f"`{part['name']}`"
    ref = part.get("inlineReference")
    if isinstance(ref, dict):
        if isinstance(ref.get("name"), str) and ref["name"]:  # a symbol
            return f"`{ref['name']}`"
        uri = ref.get("uri") if isinstance(ref.get("uri"), dict) else ref  # a location or a URI
        path = uri.get("fsPath") or uri.get("path")
        if isinstance(path, str) and path:
            return f"`{path.replace(chr(92), '/').rstrip('/').rsplit('/', 1)[-1]}`"
    return ""


def _workspace_folder(session_path: Path) -> str | None:
    """The folder (or workspace file's folder) a ``workspaceStorage`` hash stands for."""
    sessions = session_path.parent
    if sessions.name != SESSIONS_DIR:
        return None
    raw = _read(sessions.parent / WORKSPACE_FILE)
    if raw is None:
        return None
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("folder"), str):
        return uri_to_path(data["folder"])
    if isinstance(data.get("workspace"), str):
        path = uri_to_path(data["workspace"])
        if path:
            cut = max(path.rfind("/"), path.rfind("\\"))
            return path[:cut] if cut > 0 else path
    return None


def uri_to_path(uri: str) -> str | None:
    """A VS Code folder URI as a path: local paths for ``file:``, the remote path otherwise."""
    try:
        parts = urlsplit(uri)
    except ValueError:
        return None
    path = unquote(parts.path or "")
    if not path:
        return None
    if parts.scheme == "file":
        if parts.netloc and parts.netloc != "localhost":
            return "\\\\" + parts.netloc + path.replace("/", "\\")  # UNC share
        if _DRIVE_PATH.match(path):
            return path[1].upper() + path[2:].replace("/", "\\")
    return path
