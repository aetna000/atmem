from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import fakehome  # noqa: E402

KEEP = ("TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "PYTHONPATH", "VIRTUAL_ENV", "PYTEST_CURRENT_TEST")


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("discover")
    home = root / "home"
    saved = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", "ATMEM_HOME")}
    os.environ.update(HOME=str(home), USERPROFILE=str(home), ATMEM_HOME=str(home / ".atmem"))
    try:
        project = fakehome.build(home)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return home, project


def _isolate(monkeypatch, home: Path, project: Path) -> None:
    for key in tuple(os.environ):
        if key not in KEEP:
            monkeypatch.delenv(key)
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(home))
    monkeypatch.setenv("ATMEM_HOME", str(home / ".atmem"))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.chdir(project)


@pytest.fixture
def machine(built, monkeypatch):
    """The shared fake home, unchanged by any test (discover is read-only)."""
    home, project = built
    _isolate(monkeypatch, home, project)
    return home, project


@pytest.fixture
def copy_machine(built, tmp_path, monkeypatch):
    """A private copy a test may change before running discover."""
    home, project = built
    target = tmp_path / "home"
    shutil.copytree(home, target, symlinks=True)
    moved = target / project.relative_to(home)
    _isolate(monkeypatch, target, moved)
    return target, moved


@pytest.fixture
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("discover attempted network access or started a process")

    for module, names in ((socket, ("socket", "create_connection", "getaddrinfo", "gethostbyname")),
                          (subprocess, ("Popen",)),
                          (os, ("system", "fork", "forkpty", "posix_spawn", "posix_spawnp", "spawnv", "startfile"))):
        for name in names:
            if hasattr(module, name):
                monkeypatch.setattr(module, name, forbidden)


@pytest.fixture
def run(capsys):
    from atmem.discover.cli import main

    def invoke(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv))
        out = capsys.readouterr()
        return code, out.out, out.err

    return invoke


@pytest.fixture
def report(machine, run, offline):
    code, out, _ = run("--json", "--usage", "--health")
    assert code == 0
    return json.loads(out)
