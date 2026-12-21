from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest


_CWD_KEY = pytest.StashKey[str]()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    import os

    item.stash[_CWD_KEY] = os.getcwd()


@pytest.hookimpl(hookwrapper=True, trylast=True)
def pytest_runtest_teardown(item, nextitem):
    """A test that changes the process working directory breaks every later
    test that opens a relative path (seen on WSL as dozens of "No such file:
    pyproject.toml" failures). Checked after every fixture, monkeypatch's undo
    included, is torn down: put it back and fail the test that moved it."""
    import os

    yield
    before = item.stash.get(_CWD_KEY, None)
    if before is None:
        return
    try:
        after = os.getcwd()
    except FileNotFoundError:  # the directory it moved into was deleted
        after = None
    if after != before:
        os.chdir(before)
        raise AssertionError(f"{item.nodeid} changed the working directory to {after!r} and did not "
                             "restore it (use monkeypatch.chdir)")


@pytest.fixture(autouse=True)
def _deterministic_default_embedder(monkeypatch, request):
    """Tests keep the deterministic hashing default unless they opt in.

    Without this, the default embedder would reuse a developer's local Ollama
    or the built-in model in AtMem Home, and could start a model download.
    A shared model folder (``ATMEM_MODEL_DIR``, set by release runs for the
    semantic recall gate) is visible only to tests/quality; every other test
    uses its own AtMem Home and fake model files.
    """
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    monkeypatch.setenv("ATMEM_MODEL_DOWNLOAD", "0")
    if "quality" not in Path(str(request.node.fspath)).parts:
        monkeypatch.delenv("ATMEM_MODEL_DIR", raising=False)


@pytest.fixture
def code_env(tmp_path):
    from atmem.code.application import CodeApplication
    from atmem.code.contracts import CodeObservation, CodeScope
    from atmem.code.formation import CodeFormation
    from atmem.code.identity import CodeIdentity
    from atmem.memory import Memory

    memory = Memory(":memory:", auto_vectors=False)
    scope = CodeIdentity(memory.store).resolve(tmp_path, subject_id="local", profile_id="shared", agent_id="codex")
    app = CodeApplication(memory, subject_id="local")

    def seed(text="Remember that my preferred formatter is Ruff.", *, profile="shared", agent="codex"):
        lane = CodeScope("local", scope.project_id, profile, agent)
        event = CodeObservation("event-" + uuid4().hex, "session-1", "turn-" + uuid4().hex,
                                agent if agent in {"codex", "claude", "muse", "grok", "copilot"} else "test",
                                "user_turn", text, "2026-10-14T10:00:00+00:00", "conversation:turn", None, lane)
        result = CodeFormation(memory).form(event)
        assert result["formed"], result
        return result["record_ids"][0]

    yield SimpleNamespace(memory=memory, app=app, scope=scope, project=scope.project_id, root=tmp_path, seed=seed)
    memory.close()
