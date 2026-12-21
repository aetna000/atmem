"""An unreadable AtMem Home gives a plain message, never an import-time traceback."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="POSIX permission bits (root reads everything)")
def test_unreadable_home_does_not_crash_the_cli(tmp_path):
    home = tmp_path / "home"
    (home / "memory").mkdir(parents=True)
    home.chmod(0)
    try:
        env = {**os.environ, "ATMEM_HOME": str(home), "HOME": str(tmp_path)}
        env.pop("ATMEM_DB", None)
        shown = subprocess.run([sys.executable, "-m", "atmem", "--help"], capture_output=True, text=True,
                               env=env, cwd=tmp_path, timeout=120)
        assert shown.returncode == 0 and "usage: atmem" in shown.stdout, shown.stderr
        failed = subprocess.run([sys.executable, "-m", "atmem", "history", "enable", "claude"], capture_output=True,
                                text=True, env=env, cwd=tmp_path, timeout=120)
        assert failed.returncode != 0
        assert "Traceback" not in failed.stderr and "permission denied" in failed.stderr.lower()
    finally:
        home.chmod(0o700)
