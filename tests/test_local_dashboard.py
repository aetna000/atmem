"""Connecting without an account, the owner's limits on each agent, and the local dashboard."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name in ("ATMEM_DB", "ATMEM_DB_KEY", "ATMEM_RECEIPTS", "ATMEM_AGENT_ID", "CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / ".atmem"))
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    (tmp_path / ".claude.json").write_text('{"mcpServers": {"other": {"command": "x"}}, "keep": 1}')
    (tmp_path / ".codex").mkdir()
    return tmp_path


def call(entry: dict, tool: str, **arguments):
    lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}) + "\n" for i, (m, p) in enumerate((
        ("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "host", "version": "1"}}),
        ("tools/call", {"name": tool, "arguments": arguments}))))
    done = subprocess.run([entry["command"], *entry["args"]], input=lines, capture_output=True, text=True, timeout=120,
                          env={**os.environ, **entry["env"]})
    result = json.loads(done.stdout.splitlines()[-1])["result"]
    assert len(result["content"]) == 1, result["content"]  # No advice to reconnect to atmem.ai.
    text = result["content"][0]["text"]
    return text if result["isError"] else json.loads(text)


def entries(home: Path) -> tuple[dict, dict]:
    from atmem.governance.host_files import _loads

    return (json.loads((home / ".claude.json").read_text())["mcpServers"]["atmem"],
            _loads((home / ".codex" / "config.toml").read_text())["mcp_servers"]["atmem"])


@pytest.fixture
def connected(home):
    from atmem.local_connect import connect

    for agent in ("claude", "codex"):
        assert connect(agent=agent)["encryption"]["encrypted"]
    return home, *entries(home)


class Browser:
    def __init__(self, server):
        self.port, self.token = server.server_port, server.token

    def __call__(self, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        connection.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None,
                           {"X-AtMem-Token": self.token, **headers})
        reply = connection.getresponse()
        data = reply.read()
        connection.close()
        return reply.status, json.loads(data) if reply.headers["Content-Type"].startswith("application/json") else data


@pytest.fixture
def browser(connected):
    from atmem.local_dashboard import LocalDashboard

    server = LocalDashboard(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Browser(server)
    server.shutdown()
    server.server_close()


def test_two_agents_share_memory_without_an_account(connected):
    home, claude, codex = connected
    assert json.loads((home / ".claude.json").read_text())["mcpServers"]["other"] == {"command": "x"}
    assert not list((home / ".atmem").rglob("connection.json"))
    call(claude, "add_memory", content="My favourite colour is blue")
    assert "blue" in call(codex, "search_memory", query="favourite colour")["results"][0]["memory"]


def test_a_named_workspace_is_separate(connected):
    from atmem.local_connect import connect

    home, claude, _ = connected
    call(claude, "add_memory", content="My favourite colour is blue")
    connect(agent="codex", workspace="Client work")
    assert call(entries(home)[1], "search_memory", query="favourite colour")["results"] == []


def test_the_owner_limits_an_agent(connected, browser):
    _, claude, codex = connected
    saved = call(claude, "add_memory", content="My favourite colour is blue")["results"][0]["id"]
    key = next(a["key"] for a in browser("/api/local/overview")[1]["agents"] if a["name"] == "codex")
    assert browser("/api/local/action", {"action": "access", "agent": key, "access": "read"})[0] == 200
    assert call(codex, "search_memory", query="favourite colour")["results"]
    for tool, arguments in (("add_memory", {"content": "My cat is called Tom"}), ("forget_memory", {"memory_id": saved})):
        assert "read memory, not change it" in call(codex, tool, **arguments)
    browser("/api/local/action", {"action": "access", "agent": key, "access": "off"})
    assert "turned this agent's memory off" in call(codex, "search_memory", query="favourite colour")
    assert call(claude, "search_memory", query="favourite colour")["results"]  # Others are not affected.
    from atmem.local_connect import _access_path
    from atmem.show import agent_homes

    path = next(_access_path(home) for home in agent_homes() if _access_path(home).exists())
    path.write_text("damaged")
    assert "turned this agent's memory off" in call(codex, "search_memory", query="favourite colour")
    assert browser("/api/local/action", {"action": "access", "agent": "../../x", "access": "full"})[0] == 400


def test_activity_correct_block_and_forget(connected, browser):
    _, claude, codex = connected
    first = call(claude, "add_memory", content="The invoice account is 999888777")["results"][0]["id"]
    call(codex, "search_memory", query="invoice account")
    seen = browser("/api/local/overview")[1]
    assert [(a["agent"], a["did"]) for a in seen["activity"]] == [("codex", "searched"), ("claude", "saved")]
    assert seen["memories"][0]["memory"].startswith("The invoice account is 999888777")
    fixed = browser("/api/local/action", {"action": "correct", "record": first, "text": "The invoice account is 111222333"})[1]["id"]
    assert "111222333" in call(codex, "search_memory", query="invoice account")["results"][0]["memory"]
    assert browser("/api/local/action", {"action": "block", "record": fixed})[0] == 200
    assert call(codex, "search_memory", query="invoice account")["results"] == []
    assert browser("/api/local/memory?id=" + fixed)[1]["blocked"] is True
    assert browser("/api/local/action", {"action": "unblock", "record": fixed})[0] == 200
    assert call(codex, "search_memory", query="invoice account")["results"]
    assert browser("/api/local/action", {"action": "forget", "record": fixed})[0] == 200
    after = browser("/api/local/overview")[1]
    assert after["memories"] == []
    # The receipts keep that it happened, not what it said: neither version's text is left anywhere.
    assert after["activity"] and not any(word in json.dumps(after) for word in ("999888777", "111222333"))


def test_only_the_owner_on_this_computer_gets_in(browser):
    assert b"Your agents" in browser("/")[1]
    for headers in ({"X-AtMem-Token": "wrong"}, {"X-AtMem-Token": ""}):
        assert browser("/api/local/overview", **headers)[0] == 401
    assert browser("/api/local/overview", Host="evil.example")[0] == 403
    assert browser("/api/local/action", {"action": "connect", "agent": "claude"}, Origin="https://evil.example")[0] == 403
    assert browser("/api/local/action", {"action": "connect", "agent": "/etc/passwd"})[0] == 400


def test_setup_local_command(home):
    done = subprocess.run([sys.executable, "-m", "atmem.cli", "setup", "--local", "--agent", "claude"], capture_output=True,
                          text=True, timeout=120, env=dict(os.environ))
    assert done.returncode == 0, done.stderr
    assert "without an account" in done.stdout and "atmem dashboard" in done.stdout and "~/.atmem" not in done.stderr


@pytest.mark.parametrize("way", ["agent", "command"])
def test_forgetting_erases_the_text_from_receipts(connected, way):
    from atmem.local_dashboard import overview

    _, claude, _ = connected
    saved = call(claude, "add_memory", content="The invoice account is 999888777")["results"][0]["id"]
    assert "999888777" in json.dumps(overview())
    if way == "agent":
        call(claude, "forget_memory", memory_id=saved)
    else:
        assert subprocess.run([sys.executable, "-m", "atmem.cli", "forget", saved], timeout=120).returncode == 0
    assert "999888777" not in json.dumps(overview())


def test_the_map_shows_who_saved_and_received_each_memory(connected, browser):
    pytest.importorskip("cryptography")

    _, claude, codex = connected
    first = call(claude, "add_memory", content="The payments API retries failed charges 3 times")["results"][0]["id"]
    other = call(claude, "add_memory", content="The payments API retries failed refunds 3 times")["results"][0]["id"]
    gone = call(claude, "add_memory", content="My locker number is 4417")["results"][0]["id"]
    call(codex, "search_memory", query="payments API retries")
    second = call(codex, "update_memory", memory_id=first, content="The payments API retries failed charges 5 times")["results"][0]["id"]
    assert browser("/api/local/action", {"action": "block", "record": other})[0] == 200
    assert browser("/api/local/action", {"action": "forget", "record": gone})[0] == 200
    status, drawn = browser("/api/local/map")
    assert status == 200 and not drawn["problems"] and drawn["hidden"] == 0
    assert {node["id"]: node["state"] for node in drawn["nodes"]} == {first: "earlier", second: "current", other: "blocked"}
    links = {(link["from"], link["to"], link["kind"]) for link in drawn["links"]}
    assert {("claude", first, "saved"), ("codex", first, "received"), ("codex", second, "saved"),
            (first, second, "corrected")} <= links
    assert not any(gone in link for link in links) and "4417" not in json.dumps(drawn)
    assert (first, second, "alike") not in links and (second, first, "alike") not in links


def test_the_map_needs_the_link_and_works_when_empty(browser):
    assert browser("/api/local/map", **{"X-AtMem-Token": "wrong"})[0] == 401
    assert browser("/api/local/map")[1] == {"nodes": [], "links": [], "hidden": 0, "problems": []}


def test_the_map_links_only_close_memories_and_says_what_it_leaves_out(tmp_path, monkeypatch):
    import atmem.memory_map as memory_map
    from atmem.local_api import LocalMemories
    from atmem.memory import Memory
    from atmem.semantic import HashingEmbedder, SemanticIndex, default_index_path

    path = tmp_path / "memories.db"
    memory = Memory(str(path), auto_vectors=False)
    for text in ("The nightly backup runs at two", "The nightly backup runs at three", "Lisbon is sunny"):
        memory.add(text, user_id="default")
    index = SemanticIndex(default_index_path(str(path)), policy=memory.policy)
    index.build(memory, "default", HashingEmbedder())
    index.close()
    memory.close()
    with LocalMemories(auto_vectors=False) as local:
        drawn = memory_map._one(local, path)
        text = {node["id"]: node["text"] for node in drawn["nodes"]}
        assert [{text[link["from"]][:18], text[link["to"]][:18]} for link in drawn["links"]] == [{"The nightly backup"}]
        monkeypatch.setattr(memory_map, "NEWEST", 2)
        assert memory_map._one(local, path)["hidden"] == 1
