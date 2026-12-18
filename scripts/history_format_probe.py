"""Print the record structure of local agent session files, never their content.

Usage: python scripts/history_format_probe.py [claude|codex] [--root PATH]

Only record types, key names, content block types and their counts are
printed, so the output is safe to share when a host changes its file format.
No text, path, id, timestamp or value from the files is shown.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=("claude", "codex"))
    parser.add_argument("--root", help="Override the host directory")
    args = parser.parse_args(argv)
    home = Path.home()
    if args.host == "claude":
        root = Path(args.root or os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
        counts = probe_claude(root / "projects" if (root / "projects").is_dir() else root)
    else:
        root = Path(args.root or os.environ.get("CODEX_HOME") or home / ".codex")
        counts = probe_codex(root)
    for section, counter in counts.items():
        print(f"[{section}]")
        for name, count in sorted(counter.items()):
            print(f"  {count:8d}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
