#!/usr/bin/env python3
"""Exercise the installed AtMem wheel outside the source checkout."""

from __future__ import annotations

import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import sysconfig
import tempfile


EXPECTED_ATMEM_VERSION = "2.9.6b2"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, check=True, capture_output=True, text=True)


def json_run(*args: str) -> object:
    return json.loads(run(*args).stdout)


def main() -> None:
    distribution = importlib.metadata.distribution("atmem")
    assert distribution.version == EXPECTED_ATMEM_VERSION
    scripts = {
        entry.name: entry.value
        for entry in distribution.entry_points
        if entry.group == "console_scripts"
    }
    assert scripts == {"atmem": "atmem.cli:main", "atmem-memory-study": "atmem.benchmark.memory_adaptation:main"}, scripts
    script_dir = Path(sysconfig.get_path("scripts"))
    suffix = ".exe" if os.name == "nt" else ""
    study_executable = script_dir / f"atmem-memory-study{suffix}"
    assert "explicit" in run(str(study_executable), "--help").stdout.lower() or "pilot" in run(str(study_executable), "--help").stdout.lower()

    executable = script_dir / f"atmem{suffix}"
    assert executable.is_file()
    assert EXPECTED_ATMEM_VERSION in run(str(executable), "--version").stdout

    with tempfile.TemporaryDirectory(prefix="atmem-wheel-smoke-") as temp:
        database = Path(temp) / "memory.db"
        json_run(
            str(executable), "remember", str(database), "release-smoke",
            "My preferred editor is Vim.", "--session", "wheel-test",
        )
        recalled = json_run(
            str(executable), "recall", str(database), "release-smoke",
            "preferred editor",
        )
        assert isinstance(recalled, list) and "Vim" in recalled[0]["content"]
        for text in ("I like black cars.", "No, I like blue cars.", "Sorry, I like the first one better."):
            revision = json_run(str(executable), "remember", str(database), "release-smoke",
                                text, "--session", "wheel-test")
        assert revision["outcome"] == "updated" and revision["records"][0]["content"] == "User likes black cars."
        ambiguous = json_run(str(executable), "remember", str(database), "release-smoke",
                             "I prefer the first one.", "--session", "other")
        assert ambiguous["reason"] == "ambiguous_preference" and ambiguous["clarification"]
        verification = json_run(str(executable), "verify", str(database), "--incremental")
        assert verification["valid"] is True

    print("installed wheel smoke test passed")


if __name__ == "__main__":
    main()
