import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

from atmem import Memory
from atmem.mcp.server import MCPServer

WS = "b" * 32
SCOPE = "project:shared"


@pytest.fixture
def base(tmp_path, monkeypatch):
    home = tmp_path / ".atmem"
    monkeypatch.setenv("ATMEM_HOME", str(home))
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    monkeypatch.delenv("ATMEM_DB", raising=False)
    monkeypatch.delenv("ATMEM_DB_KEY", raising=False)
    (home / "memory" / WS).mkdir(parents=True)
    return home


def store(base: Path) -> str:
    return str(base / "memory" / WS / "memories.db")


def agent(base: Path, name: str, code: str) -> str:
    env = os.environ | {"ATMEM_HOME": str(base / "agents" / WS / f"agent-{name}"), "DB": store(base)}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_agents_with_separate_homes_share_one_encrypted_file(base):
    agent(base, "claude", "import os;from atmem import Memory;m=Memory(os.environ['DB']);"
          "m.add('My favourite colour is zebrablue',user_id='project:shared');m.close()")
    out = agent(base, "codex", "import os;from atmem import Memory;m=Memory(os.environ['DB']);"
                "print(m.search('favourite colour',user_id='project:shared')['results'][0]['memory']);m.close()")
    assert "zebrablue" in out
    readable = [p for p in base.rglob("*") if p.is_file() and b"zebrablue" in p.read_bytes()]
    assert readable == [] and not Path(store(base)).read_bytes().startswith(b"SQLite format 3")
    assert [p.relative_to(base).as_posix() for p in base.rglob("db.key")] == ["identity/keys/db.key"]


def test_past_chats_of_a_website_agent_are_encrypted(base):
    Memory(store(base)).close()
    agent(base, "claude", "from atmem.history.store import HistoryStore;HistoryStore.open_default().close()")
    index = base / "agents" / WS / "agent-claude" / "history" / "history.db"
    assert index.stat().st_size and not index.read_bytes().startswith(b"SQLite format 3")


def test_setup_encrypts_an_older_readable_file_and_says_when_it_cannot(base):
    from atmem.governance.setup import _encrypt

    old = Memory(store(base), encrypted=False)
    old.add("My favourite colour is zebrablue", user_id=SCOPE)
    refused = _encrypt(store(base))
    assert refused["encrypted"] is False and "Close every agent" in refused["reason"]
    old.close()
    assert _encrypt(store(base))["encrypted"] is True and _encrypt(store(base))["encrypted"] is True
    assert b"zebrablue" not in Path(store(base)).read_bytes()
    memory = Memory(store(base))
    assert "zebrablue" in memory.search("favourite colour", user_id=SCOPE)["results"][0]["memory"]
    memory.close()


def test_agents_can_edit_but_not_revive_a_blocked_memory(base):
    memory = Memory(store(base))
    server = MCPServer(memory, default_subject=SCOPE, tool_set="core")
    first = memory.add("My favourite colour is blue", user_id=SCOPE)["results"][0]["id"]
    def call(**arguments):
        return server._call_tool(1, "update_memory", arguments)["result"]

    changed = json.loads(call(memory_id=first, content="My favourite colour is green")["content"][0]["text"])["results"][0]
    assert changed["previous_id"] == first and changed["id"] != first
    found = [row["memory"] for row in memory.search("favourite colour", user_id=SCOPE)["results"]]
    assert any("green" in text for text in found) and not any("blue" in text for text in found)
    assert call(memory_id=changed["id"], content="x y z", subject_id="someone-else")["isError"] is True
    memory.set_retrieval_excluded(SCOPE, changed["id"], True, reason="test")
    assert call(memory_id=changed["id"], content="My favourite colour is red")["isError"] is True
    memory.set_retrieval_excluded(SCOPE, changed["id"], False, reason="test")
    server._call_tool(1, "forget_memory", {"memory_id": changed["id"]})
    assert memory.search("favourite colour", user_id=SCOPE)["results"] == []
    memory.close()


def test_edit_forget_and_export_commands_need_only_an_id(base):
    memory = Memory(store(base))
    record = memory.add("My favourite colour is blue", user_id=SCOPE)["results"][0]["id"]
    memory.close()
    run = lambda *args: subprocess.run([sys.executable, "-m", "atmem.cli", *args], capture_output=True, text=True, timeout=60)
    edited = run("edit", record, "My favourite colour is green", "--json")
    assert edited.returncode == 0, edited.stderr
    current = json.loads(edited.stdout)["id"]
    assert "green" in run("show", current).stdout and "green" in run("export").stdout
    gone = run("forget", current)
    assert gone.returncode == 0 and gone.stdout.startswith("Forgot"), gone.stderr
    assert json.loads(run("export").stdout)["memories"] == [] and run("forget", current).returncode == 1
    assert run("forget", store(base)).returncode == 2


def test_local_api_edits_deletes_and_exports_for_this_computer_only(base):
    from atmem.local_api import LocalAPI

    Memory(store(base)).close()
    ready, box = threading.Event(), {}

    def serve():
        box["api"] = LocalAPI(0)
        ready.set()
        box["api"].serve_forever()
        box["api"].server_close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    assert ready.wait(20)
    api = box["api"]

    def ask(method, path, body=None, **headers):
        headers = {"Authorization": "Bearer " + api.token, **headers}
        request = urllib.request.Request(f"http://127.0.0.1:{api.server_port}{path}", method=method, headers=headers,
                                         data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=20) as reply:
                return reply.status, json.load(reply)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    try:
        assert ask("GET", "/v1/export", Authorization="Bearer wrong")[0] == 401
        assert ask("GET", "/v1/export", Origin="https://evil.example")[0] == 403
        assert ask("GET", "/v1/export", Host="evil.example")[0] == 403
        status, added = ask("POST", "/v1/memories", {"content": "My favourite colour is blue"})
        assert status == 200, added
        record = added["results"][0]["id"]
        status, edited = ask("PATCH", f"/v1/memories/{record}", {"content": "My favourite colour is green"})
        assert status == 200, edited
        assert "green" in ask("GET", f"/v1/memories/{edited['id']}")[1]["memory"]
        assert len(ask("GET", "/v1/memories?query=favourite%20colour")[1]["results"]) == 1
        assert [row["id"] for row in ask("GET", "/v1/export")[1]["memories"]] == [edited["id"]]
        assert ask("POST", f"/v1/memories/{edited['id']}/forget")[1]["forgotten_ids"]
        assert ask("GET", f"/v1/memories/{edited['id']}")[0] == 404
        assert ask("GET", "/v1/export")[1]["memories"] == []
        if os.name != "nt":
            assert (base / "config" / "local-api.token").stat().st_mode & 0o077 == 0
    finally:
        api.shutdown()
        thread.join(10)
