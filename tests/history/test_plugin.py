"""The Claude Code plugin ships the session-start hooks and the search-history skill, on one pinned version."""

from __future__ import annotations

import json
from pathlib import Path
import re

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "claude-code"


def pins(text: str) -> set[str]:
    return set(re.findall(r"atmem==([0-9]+[.][0-9]+[.][0-9]+(?:(?:a|b|rc)[0-9]+)?)", text))


def test_hooks_brief_on_start_and_point_after_compaction():
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"]
    by_matcher = {group["matcher"]: group["hooks"][0] for group in hooks}
    assert set(by_matcher) == {"startup|resume", "compact"}
    assert "history brief --host claude --format claude-hook --sync 2" in by_matcher["startup|resume"]["command"]
    assert by_matcher["compact"]["command"].endswith("history brief --host claude --format claude-hook")
    assert all(hook["type"] == "command" and hook["timeout"] >= 10 for hook in by_matcher.values())


def test_plugin_files_share_one_pin():
    texts = [(PLUGIN / ".mcp.json").read_text(), (PLUGIN / "hooks" / "hooks.json").read_text()]
    texts += [path.read_text() for path in (PLUGIN / "skills").glob("*/SKILL.md")]
    found = set().union(*(pins(text) for text in texts))
    assert len(found) == 1, found


def test_search_history_skill():
    text = (PLUGIN / "skills" / "search-history" / "SKILL.md").read_text()
    assert text.startswith("---\nname: search-history\ndescription: ")
    for tool in ("search_history", "read_history", "history_sessions"):
        assert tool in text
