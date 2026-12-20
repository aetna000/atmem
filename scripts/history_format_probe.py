"""Print the record structure of local agent session files, never their content.

Usage: python scripts/history_format_probe.py [claude|codex|copilot|vscode|antigravity] [--root PATH]

Only record types, key names, content block types and their counts are
printed, so the output is safe to share when a host changes its file format.
No text, path, id, timestamp or value from the files is shown (the antigravity probe
also prints its fixed upper-case enum fields, ``source`` and ``status``, and the
upper-case wrapper tag names such as ``USER_REQUEST``).
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys


def _blocks(content: object) -> list[str]:
    if isinstance(content, str):
        return ["<str>"]
    if isinstance(content, list):
        return [str(b.get("type")) if isinstance(b, dict) else type(b).__name__ for b in content]
    return [type(content).__name__]


def probe_claude(root: Path) -> dict[str, Counter]:
    counts: dict[str, Counter] = {"files": Counter(), "types": Counter(), "keys": Counter(),
                                  "message_keys": Counter(), "blocks": Counter(), "bad_lines": Counter()}
    for path in root.glob("*/**/*.jsonl"):
        counts["files"]["subagent" if "subagents" in path.parts else "session"] += 1
        with path.open("rb") as stream:
            for raw in stream:
                try:
                    row = json.loads(raw)
                except ValueError:
                    counts["bad_lines"]["unparsed"] += 1
                    continue
                if not isinstance(row, dict):
                    counts["bad_lines"]["not_object"] += 1
                    continue
                kind = str(row.get("type"))
                sub = row.get("subtype")
                label = kind + (f"/{sub}" if isinstance(sub, str) else "")
                counts["types"][label] += 1
                for key in row:
                    counts["keys"][f"{kind}.{key}"] += 1
                message = row.get("message")
                if isinstance(message, dict):
                    for key in message:
                        counts["message_keys"][f"{kind}.message.{key}"] += 1
                    role = message.get("role")
                    for block in _blocks(message.get("content")):
                        counts["blocks"][f"{kind}/{role}:{block}"] += 1
    return counts


def probe_codex(root: Path) -> dict[str, Counter]:
    counts: dict[str, Counter] = {"files": Counter(), "types": Counter(), "keys": Counter(),
                                  "payload_keys": Counter(), "blocks": Counter(), "bad_lines": Counter()}
    for base in (root / "sessions", root / "archived_sessions"):
        for path in base.rglob("*.jsonl"):
            counts["files"][base.name] += 1
            with path.open("rb") as stream:
                for raw in stream:
                    try:
                        row = json.loads(raw)
                    except ValueError:
                        counts["bad_lines"]["unparsed"] += 1
                        continue
                    if not isinstance(row, dict):
                        counts["bad_lines"]["not_object"] += 1
                        continue
                    kind = str(row.get("type"))
                    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
                    label = kind + "/" + str(payload.get("type")) if payload.get("type") else kind
                    if payload.get("role"):
                        label += ":" + str(payload["role"])
                    counts["types"][label] += 1
                    for key in row:
                        counts["keys"][f"{kind}.{key}"] += 1
                    for key in payload:
                        counts["payload_keys"][f"{label}.{key}"] += 1
                    if "content" in payload:
                        for block in _blocks(payload.get("content")):
                            counts["blocks"][f"{label}:{block}"] += 1
    return counts


_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _shape(value: object) -> str:
    """The JSON type of a value, never the value itself."""
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if value is None:
        return "null"
    return type(value).__name__


def probe_copilot(root: Path) -> dict[str, Counter]:
    """GitHub Copilot CLI: ``<root>/session-state/<session>/events.jsonl``."""
    counts: dict[str, Counter] = {"files": Counter(), "types": Counter(), "keys": Counter(),
                                  "data_keys": Counter(), "nested_keys": Counter(), "bad_lines": Counter()}
    base = root / "session-state"
    for session in sorted(base.iterdir()) if base.is_dir() else []:
        if not session.is_dir():
            continue
        for entry in session.iterdir():
            name = _UUID_RE.sub("<id>", entry.name)
            name = re.sub(r"\d+", "<n>", name)  # process ids in lock names
            counts["files"][name + ("/" if entry.is_dir() else "")] += 1
        path = session / "events.jsonl"
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            for raw in stream:
                try:
                    row = json.loads(raw)
                except ValueError:
                    counts["bad_lines"]["unparsed"] += 1
                    continue
                if not isinstance(row, dict):
                    counts["bad_lines"]["not_object"] += 1
                    continue
                kind = str(row.get("type"))
                counts["types"][kind] += 1
                for key, value in row.items():
                    counts["keys"][f"{kind}.{key}:{_shape(value)}"] += 1
                data = row.get("data") if isinstance(row.get("data"), dict) else {}
                for key, value in data.items():
                    counts["data_keys"][f"{kind}.{key}:{_shape(value)}"] += 1
                    if isinstance(value, dict):
                        for inner, item in value.items():
                            inner = _UUID_RE.sub("<id>", inner)  # some maps are keyed by session id
                            counts["nested_keys"][f"{kind}.{key}.{inner}:{_shape(item)}"] += 1
                    elif isinstance(value, list):
                        for item in value[:50]:
                            label = item.get("type") if isinstance(item, dict) else None
                            counts["nested_keys"][f"{kind}.{key}[]:{label or _shape(item)}"] += 1
    return counts


def probe_vscode(root: Path) -> dict[str, Counter]:
    """VS Code Copilot Chat: ``<User>/workspaceStorage/*/chatSessions/*.json[l]`` and empty-window chats."""
    counts: dict[str, Counter] = {"files": Counter(), "lines": Counter(), "session_keys": Counter(),
                                  "request_keys": Counter(), "parts": Counter(), "workspace": Counter(),
                                  "bad_lines": Counter()}

    def path_shape(keys: object) -> str:
        if not isinstance(keys, list):
            return _shape(keys)
        return "/".join(k if isinstance(k, str) else "#" for k in keys)

    def session(data: dict, form: str) -> None:
        for key, value in data.items():
            counts["session_keys"][f"{form}.{key}:{_shape(value)}"] += 1
        for request in data.get("requests") or []:
            if not isinstance(request, dict):
                continue
            for key, value in request.items():
                counts["request_keys"][f"{form}.{key}:{_shape(value)}"] += 1
            for part in request.get("response") or []:
                if isinstance(part, dict):
                    counts["parts"][f"{form}.{part.get('kind', '<markdown>')}"] += 1

    def replay(path: Path) -> dict | None:
        state = None
        with path.open("rb") as stream:
            for raw in stream:
                try:
                    row = json.loads(raw)
                except ValueError:
                    counts["bad_lines"]["unparsed"] += 1
                    continue
                if not isinstance(row, dict):
                    counts["bad_lines"]["not_object"] += 1
                    continue
                kind = row.get("kind")
                label = f"kind{kind}" + (" i" if "i" in row else "")
                counts["lines"][f"{label} {path_shape(row.get('k', []))}:{_shape(row.get('v'))}"] += 1
                try:
                    if kind == 0:
                        state = row["v"]
                        continue
                    keys = row["k"]
                    parent = state
                    for key in keys[:-1]:
                        parent = parent[key]
                    if kind == 1:
                        parent[keys[-1]] = row.get("v")
                    elif kind == 2:
                        target = parent[keys[-1]]
                        if isinstance(row.get("i"), int):
                            del target[row["i"]:]
                        target.extend(row.get("v") or [])
                    elif kind == 3:
                        parent.pop(keys[-1])
                except (KeyError, IndexError, TypeError, AttributeError):
                    counts["bad_lines"]["bad_path"] += 1
        return state if isinstance(state, dict) else None

    folders = [(d / "chatSessions", d / "workspace.json") for d in sorted((root / "workspaceStorage").glob("*"))]
    folders.append((root / "globalStorage" / "emptyWindowChatSessions", None))
    for sessions, workspace in folders:
        if not sessions.is_dir():
            continue
        if workspace is not None:
            try:
                info = json.loads(workspace.read_bytes())
                for key, value in info.items():
                    scheme = value.split(":", 1)[0] if isinstance(value, str) else _shape(value)
                    counts["workspace"][f"{key}:{scheme}"] += 1
            except (OSError, ValueError, AttributeError):
                counts["workspace"]["<missing>"] += 1
        for path in sorted(sessions.iterdir()):
            form = path.suffix.lstrip(".") or "<none>"
            counts["files"][f"{sessions.name}/*.{form}"] += 1
            if form == "jsonl":
                data = replay(path)
            elif form == "json":
                try:
                    data = json.loads(path.read_bytes())
                except ValueError:
                    counts["bad_lines"]["unparsed"] += 1
                    continue
            else:
                continue
            if isinstance(data, dict):
                session(data, form)
    return counts


_ENUM_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,40}$")
_TAG_RE = re.compile(r"</?([A-Z][A-Z0-9_]{2,40})>")


def probe_antigravity(root: Path) -> dict[str, Counter]:
    """Google Antigravity: ``<root>/{antigravity-cli,antigravity,antigravity-ide}/brain/<id>/.system_generated``."""
    import sqlite3

    counts: dict[str, Counter] = {"files": Counter(), "types": Counter(), "keys": Counter(), "enums": Counter(),
                                  "tool_calls": Counter(), "tags": Counter(), "metadata": Counter(),
                                  "bad_lines": Counter()}

    def name_shape(name: str) -> str:
        return re.sub(r"\d+", "<n>", _UUID_RE.sub("<id>", name))

    for product in ("antigravity-cli", "antigravity", "antigravity-ide"):
        base = root / product
        brain = base / "brain"
        for conversation in sorted(brain.iterdir()) if brain.is_dir() else []:
            generated = conversation / ".system_generated"
            if not generated.is_dir():
                counts["files"][f"{product}/<no .system_generated>"] += 1
                continue
            for directory, _, files in os.walk(generated):
                relative = Path(directory).relative_to(generated).as_posix()
                if relative.startswith("logs/chunks") or relative.startswith("logs/media") or \
                        relative.startswith("steps/"):
                    relative = "/".join(relative.split("/")[:2])
                for name in files:
                    counts["files"][f"{product}/{name_shape(relative)}/{name_shape(name)}"] += 1
            for name in ("transcript_full.jsonl", "transcript.jsonl"):
                path = generated / "logs" / name
                if not path.is_file():
                    continue
                with path.open("rb") as stream:
                    for raw in stream:
                        try:
                            row = json.loads(raw)
                        except ValueError:
                            counts["bad_lines"]["unparsed"] += 1
                            continue
                        if not isinstance(row, dict):
                            counts["bad_lines"]["not_object"] += 1
                            continue
                        kind = str(row.get("type"))
                        counts["types"][f"{name}:{kind}"] += 1
                        for key, value in row.items():
                            counts["keys"][f"{kind}.{key}:{_shape(value)}"] += 1
                            if key in ("source", "status") and isinstance(value, str) and _ENUM_RE.match(value):
                                counts["enums"][f"{kind}.{key}={value}"] += 1
                        for call in row.get("tool_calls") or []:
                            if isinstance(call, dict):
                                args = call.get("args")
                                arg_keys = ",".join(sorted(args)) if isinstance(args, dict) else _shape(args)
                                counts["tool_calls"][f"keys={','.join(sorted(call))} args={arg_keys}"] += 1
                        content = row.get("content")
                        if isinstance(content, str):
                            for tag in set(_TAG_RE.findall(content)):
                                counts["tags"][f"{kind}:{tag}"] += 1
            for path in (generated / "subagents").glob("*.json") if (generated / "subagents").is_dir() else []:
                try:
                    data = json.loads(path.read_bytes())
                except ValueError:
                    counts["bad_lines"]["subagent_unparsed"] += 1
                    continue
                for key, value in data.items() if isinstance(data, dict) else []:
                    counts["metadata"][f"{product}/subagents.{key}:{_shape(value)}"] += 1
        meta = base / "cache" / "conversation_metadata.json"
        if meta.is_file():
            try:
                conversations = json.loads(meta.read_bytes()).get("conversations") or {}
            except (ValueError, AttributeError):
                conversations = {}
                counts["bad_lines"]["metadata_unparsed"] += 1
            for value in conversations.values() if isinstance(conversations, dict) else []:
                for key, item in value.items() if isinstance(value, dict) else []:
                    counts["metadata"][f"{product}/conversation_metadata.{key}:{_shape(item)}"] += 1
                summary = value.get("summary") if isinstance(value, dict) else None
                for key, item in summary.items() if isinstance(summary, dict) else []:
                    counts["metadata"][f"{product}/conversation_metadata.summary.{key}:{_shape(item)}"] += 1
        history = base / "history.jsonl"
        if history.is_file():
            with history.open("rb") as stream:
                for raw in stream:
                    try:
                        row = json.loads(raw)
                    except ValueError:
                        counts["bad_lines"]["history_unparsed"] += 1
                        continue
                    for key, value in row.items() if isinstance(row, dict) else []:
                        counts["metadata"][f"{product}/history.{key}:{_shape(value)}"] += 1
        database = base / "conversation_summaries.db"
        if database.is_file():
            try:
                db = sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.5)
                try:
                    columns = [row[1] for row in db.execute("PRAGMA table_info(conversation_summaries)")]
                    rows = db.execute("SELECT COUNT(*) FROM conversation_summaries").fetchone()[0]
                finally:
                    db.close()
                counts["metadata"][f"{product}/conversation_summaries.rows"] += rows
                for column in columns:
                    counts["metadata"][f"{product}/conversation_summaries.{column}"] += 1
            except sqlite3.Error:
                counts["bad_lines"]["summaries_unreadable"] += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=("claude", "codex", "copilot", "vscode", "antigravity"))
    parser.add_argument("--root", help="Override the host directory")
    args = parser.parse_args(argv)
    home = Path.home()
    if args.host == "claude":
        root = Path(args.root or os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
        counts = probe_claude(root / "projects" if (root / "projects").is_dir() else root)
    elif args.host == "codex":
        root = Path(args.root or os.environ.get("CODEX_HOME") or home / ".codex")
        counts = probe_codex(root)
    elif args.host == "antigravity":
        base = Path(os.environ.get("GEMINI_CLI_HOME") or home)
        counts = probe_antigravity(Path(args.root) if args.root else base / ".gemini")
    elif args.host == "vscode":
        if args.root:
            root = Path(args.root)
        elif sys.platform.startswith("win"):
            root = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "Code" / "User"
        elif sys.platform == "darwin":
            root = home / "Library" / "Application Support" / "Code" / "User"
        else:
            root = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "Code" / "User"
        counts = probe_vscode(root)
    else:
        root = Path(args.root or os.environ.get("COPILOT_HOME") or home / ".copilot")
        counts = probe_copilot(root)
    for section, counter in counts.items():
        print(f"[{section}]")
        for name, count in sorted(counter.items()):
            print(f"  {count:8d}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
