"""Past chats per workspace: one index on the computer, each workspace sees only the projects it was given."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from atmem.history.api import HistoryService
from atmem.history.config import HistoryConfig
from atmem.history.indexer import Indexer
from atmem.history.store import HistoryStore

A, B, C = "a" * 32, "b" * 32, "c" * 32


@pytest.fixture
def two(hist, tmp_path):
    main = HistoryConfig.load().path.parent
    folders = {}
    for name, secret in (("alpha", "Heron"), ("beta", "Osprey"), ("alpha-old", "Falcon")):
        folder = tmp_path / "code" / name
        folder.mkdir(parents=True)
        folders[name] = str(folder)
        hist.write(hist.claude / "projects" / name / f"{name}.jsonl", [hist.user(f"The codename is {secret}.", sid=name, cwd=str(folder))])
    homes = {}
    for key in (A, B, C):
        homes[key] = main / "agents" / key / ("agent-" + "0" * 24)
        homes[key].mkdir(parents=True)
    (main / "config").mkdir(exist_ok=True)
    (main / "config" / "local-workspaces.json").write_text(json.dumps({"workspaces": {A: "Client A", B: "Client B", C: "Client C"}}))
    hist.consent("claude")
    hist.indexer().sync()
    return main, homes, folders


def cli(*args):
    return subprocess.run([sys.executable, "-m", "atmem", "history", "workspace", *args], capture_output=True, text=True, encoding="utf-8")


def seen(home):
    service = HistoryService(home=home)
    try:
        return json.dumps([service.search("codename", limit=20), service.query("SELECT id, content, project FROM turns", limit=5000),
                           service.query("SELECT * FROM sessions", limit=5000), service.sessions(limit=50)])
    finally:
        service.close()


def test_each_workspace_sees_its_own_projects_in_any_combination(two):
    _, homes, folders = two
    assert not {"Heron", "Osprey", "Falcon"} & {w for w in ("Heron", "Osprey", "Falcon") if w in seen(homes[A])}
    done = cli("add", "Client A", "--project", folders["alpha"])
    assert done.returncode == 0, done.stderr
    # Several projects in one workspace, and one project in several workspaces.
    assert cli("add", "client b", "--project", folders["alpha"], "--project", folders["beta"]).returncode == 0
    a, b, c = (seen(homes[key]) for key in (A, B, C))
    assert "Heron" in a and "Osprey" not in a and "Falcon" not in a
    assert "Heron" in b and "Osprey" in b and "Falcon" not in b
    assert not any(word in c for word in ("Heron", "Osprey", "Falcon"))
    assert "Client B" in cli("list").stdout
    assert cli("remove", "Client B", "--project", folders["beta"]).returncode == 0
    assert "Osprey" not in seen(homes[B]) and "Heron" in seen(homes[B])
    assert cli("remove", "Client B").returncode == 0
    assert "Heron" not in seen(homes[B])


def test_reading_by_reference_is_refused_outside_the_workspace(two):
    main, homes, folders = two
    assert cli("add", "Client A", "--project", folders["alpha"]).returncode == 0
    everyone, agent = HistoryService(home=main), HistoryService(home=homes[A])
    refs = {hit["snippet"]: hit["ref"] for hit in everyone.search("codename", limit=20)["results"]}
    hit_ids = {hit["snippet"]: hit["turn_id"] for hit in everyone.search("codename", limit=20)["results"]}
    for text, ref in refs.items():
        if "Heron" in text:
            assert agent.read(ref)["turns"]
        elif "Osprey" in text or "Falcon" in text:
            with pytest.raises(PermissionError):
                agent.read(hit_ids[text])
    everyone.close()
    agent.close()


def test_agent_rules_and_workspace_limits_both_hold(two):
    _, homes, folders = two
    assert cli("add", "Client B", "--project", folders["alpha"], "--project", folders["beta"]).returncode == 0
    service = HistoryService(home=homes[B], agent_id="narrow")
    service.config.access = {"narrow": {"hosts": ["*"], "projects": [folders["beta"], folders["alpha-old"]]}}
    text = json.dumps(service.query("SELECT id, content FROM turns", limit=5000))
    assert "Osprey" in text and "Heron" not in text and "Falcon" not in text
    with pytest.raises(PermissionError):
        service.config.save()
    service.close()


def test_an_app_in_a_workspace_reads_its_own_conversations_only(two):
    main, homes, _ = two
    a, b = HistoryService(home=homes[A]), HistoryService(home=homes[B])
    a.append("chat-1", [{"content": "Ticket Kestrel is open."}], host="helpdesk")
    assert a.search("Kestrel")["results"] and not b.search("Kestrel")["results"]
    with pytest.raises(PermissionError):
        b.append("chat-1", [{"content": "me too"}], host="helpdesk")
    a.close()
    b.close()


def test_a_workspace_agent_indexes_without_taking_facts(two, hist):
    from atmem.history.indexer import start_background

    main, homes, folders = two
    hist.write(hist.claude / "projects" / "alpha" / "new.jsonl", [hist.user("Remember that I prefer pnpm.", sid="new", cwd=folders["alpha"])])
    worker = start_background(home=homes[A], db_path=homes[A] / "m.db")
    for _ in range(200):
        if worker.passes:
            break
        worker.stop_event.wait(0.05)
    worker.stop()
    store = HistoryStore.open_default(main)
    assert store.db.execute("SELECT count(*) FROM history_turns WHERE content LIKE '%pnpm%'").fetchone()[0]
    assert not store.db.execute("SELECT count(*) FROM history_facts f JOIN history_turns t ON t.turn_id=f.turn_id "
                                "WHERE t.content LIKE '%I prefer pnpm.%' AND t.session_pk IN (SELECT session_pk FROM history_sessions WHERE native_id='new')").fetchone()[0]
    # The personal memory still gets it on its next pass.
    from atmem import Memory

    memory = Memory(hist.root / "personal.db", auto_vectors=False)
    assert Indexer(store, HistoryConfig.load(main), memory=memory).catch_up_facts() >= 1
    assert "pnpm" in json.dumps(memory.list("default"))
    memory.close()
    store.close()


def test_a_workspace_can_be_given_every_project(two):
    _, homes, folders = two
    assert cli("add", "Client C", "--all-projects").returncode == 0
    assert all(word in seen(homes[C]) for word in ("Heron", "Osprey", "Falcon"))
    assert cli("remove", "Client C", "--all-projects").returncode == 0
    assert not any(word in seen(homes[C]) for word in ("Heron", "Osprey", "Falcon"))
    assert cli("add", "Client C").returncode != 0


def test_an_agent_without_projects_is_told_what_the_user_can_do(two, monkeypatch):
    from atmem.history.api import HistoryService

    _, homes, _ = two
    monkeypatch.setenv("ATMEM_HOME", str(homes[C]))
    monkeypatch.setenv("ATMEM_WORKSPACE_NAME", "Client C")
    service = HistoryService()
    try:
        for outcome in (service.search("Falcon"), service.sessions()):
            assert 'atmem history workspace add "Client C" --project DIR' in outcome["hint"]
    finally:
        service.close()


@pytest.mark.parametrize("agent_encrypted", [False, True])
def test_an_agent_reads_the_index_that_the_main_home_encrypted(two, monkeypatch, agent_encrypted):
    """`atmem history enable` encrypts the shared index with the main home's key. An agent set up from
    atmem.ai runs in a home of its own, and has to open that index all the same."""
    pytest.importorskip("sqlcipher3")
    from atmem.core.storage import HouseholdPolicy

    main, homes, folders = two
    database = main / "memory" / "memories.db"
    database.parent.mkdir(parents=True, exist_ok=True)
    HouseholdPolicy(str(database), database.parent / "memories.db.encryption.json", None, "encrypted", "file",
                    "key-1", "salt-1").write()
    key = main / "identity" / "keys" / "db.key"
    key.parent.mkdir(parents=True)
    key.write_text("cd" * 32)
    key.chmod(0o600)
    assert cli("add", "Client A", "--project", folders["alpha"]).returncode == 0
    HistoryStore.open_default().close()
    index = main / "history" / "history.db"
    assert not index.read_bytes().startswith(b"SQLite format 3")
    if agent_encrypted:
        local = homes[A] / "memory" / "memories.db"
        local.parent.mkdir(parents=True, exist_ok=True)
        HouseholdPolicy(str(local), local.parent / "memories.db.encryption.json", None, "encrypted", "file",
                        "key-2", "salt-2").write()
        local_key = homes[A] / "identity" / "keys" / "db.key"
        local_key.parent.mkdir(parents=True, exist_ok=True)
        local_key.write_text("ef" * 32)
        local_key.chmod(0o600)
    monkeypatch.setenv("ATMEM_HOME", str(homes[A]))
    monkeypatch.delenv("ATMEM_DB", raising=False)
    found = seen(homes[A])
    assert "Heron" in found and "Osprey" not in found
