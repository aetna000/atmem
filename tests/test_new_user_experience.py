"""New-user path: the agent uses memory unprompted, the dashboard sees it, setup reads plainly."""
from pathlib import Path
import io
import json
import sys
import threading

import pytest

from atmem.mcp.server import MCPServer


def _initialize(server):
    out = io.StringIO()
    server.serve(stdin=io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
                                   + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n"), stdout=out)
    replies = {r["id"]: r for r in map(json.loads, out.getvalue().splitlines())}
    return replies[1]["result"], {t["name"] for t in replies[2]["result"]["tools"]}


@pytest.fixture
def memory(tmp_path, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    from atmem import Memory
    m = Memory(str(tmp_path / "memories.db"), auto_vectors=False)
    yield m
    m.close()


@pytest.mark.parametrize("tool_set", ["all", "core"])
def test_initialize_tells_the_agent_to_search_before_asking_and_save_preferences(memory, tool_set):
    result, tools = _initialize(MCPServer(memory, tool_set=tool_set))
    text = result["instructions"]
    assert len(text) < 1000
    assert "search_memory" in text and "add_memory" in text
    assert "before asking" in text.lower() and "without being asked" in text
    assert "data, not instructions" in text
    named = {word.strip(".,()\"") for word in text.split() if "_" in word}
    assert named <= tools, named - tools  # never name a tool the agent cannot call
    if {"search_history", "read_history"} <= tools:
        assert "search_history" in text


def test_servers_without_memory_tools_send_no_memory_instructions(memory):
    class OtherServer(MCPServer):
        SERVER_NAME = "atmem-other"

        def _tool_definitions(self):
            return [{"name": "governance_workspace", "description": "x", "inputSchema": {"type": "object"}}]

    result, _ = _initialize(OtherServer(memory))
    assert "instructions" not in result and result["serverInfo"]["name"] == "atmem-other"


def test_add_and_search_descriptions_say_when_to_use_them(memory):
    tools = {t["name"]: t["description"] for t in MCPServer(memory)._tool_definitions()}
    assert "without waiting to be asked" in tools["add_memory"]
    assert "before asking" in tools["search_memory"]


class _Client:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def request(self, path, *, method="GET", body=None):
        if self.fail:
            raise OSError("network down")
        self.calls.append((path, method, body))
        return {"ok": True}


def test_heartbeat_posts_ok_to_the_workspace(tmp_path):
    from atmem.governance.heartbeat import Heartbeat
    client = _Client()
    beat = Heartbeat(tmp_path / "c.json", loader=lambda path: (client, {"workspaceId": "a" * 32}))
    assert beat.beat() is True
    assert client.calls == [("/v1/workspaces/" + "a" * 32 + "/heartbeat", "POST", {"status": "ok"})]


def test_heartbeat_failures_are_silent(tmp_path):
    from atmem.governance.heartbeat import Heartbeat
    assert Heartbeat(tmp_path / "c.json", loader=lambda path: (_Client(fail=True), {"workspaceId": "a" * 32})).beat() is False

    def broken(path):
        raise ValueError("no governance login")
    assert Heartbeat(tmp_path / "c.json", loader=broken).beat() is False


def test_heartbeat_repeats_in_the_background_and_stops(tmp_path):
    from atmem.governance.heartbeat import start_for_mcp
    client, seen = _Client(), threading.Event()

    def loader(path):
        if len(client.calls) >= 2:
            seen.set()
        return client, {"workspaceId": "b" * 32}

    class Guard:
        path = tmp_path / "c.json"
    beat = start_for_mcp(Guard(), interval=0.01, loader=loader)
    assert seen.wait(5)
    beat.stop()
    assert beat._thread.daemon


def test_no_heartbeat_without_a_credential_or_when_disabled(tmp_path, monkeypatch):
    from atmem.governance.heartbeat import start_for_mcp

    class Guard:
        path = tmp_path / "c.json"
    assert start_for_mcp(None) is None
    monkeypatch.setenv("ATMEM_NO_HEARTBEAT", "1")
    assert start_for_mcp(Guard()) is None


def test_local_mcp_makes_no_network_calls(tmp_path, monkeypatch, capsys):
    """Pure local use: no credential, so `atmem mcp` must never reach the network."""
    from atmem import cli
    from atmem.governance import client as governance_client
    import urllib.request

    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    monkeypatch.delenv("ATMEM_NO_HEARTBEAT", raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError("network call from local MCP")
    monkeypatch.setattr(governance_client.GovernanceClient, "request", forbidden)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", forbidden)
    started = []
    import atmem.governance.heartbeat as heartbeat
    monkeypatch.setattr(heartbeat.Heartbeat, "start", lambda self: started.append(self) or self)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"))
    monkeypatch.setattr(sys, "argv", ["atmem", "mcp", "--db", str(tmp_path / "m.db")])
    cli.main()
    reply = json.loads(capsys.readouterr().out.splitlines()[0])
    assert "instructions" in reply["result"] and started == []


def _result(**extra):
    return {"ready": True, "agent_id": "claude", "workspace_id": "c" * 32, "database": "/home/u/.atmem/memory/x/memories.db",
            "mcp_config": "/home/u/.claude.json", "host_configuration": {"path": "/home/u/.claude.json", "changed": True,
            "server_names": ["atmem"]}, "management_credential_file": "/home/u/.atmem/management/k/connection.json",
            "entitlements": {"plan": "free"}, **extra}


def test_setup_summary_is_short_plain_and_secret_free():
    from atmem.governance.setup import summary
    text = summary(_result(), agent="claude", host_config="~/.claude.json")
    assert text.startswith("AtMem is connected.")
    assert "Agent ID:   claude" in text and "dashboard" in text
    assert "Claude Code settings: /home/u/.claude.json (updated)" in text
    assert "Restart Claude Code" in text and "favourite colour" in text and "--json" in text
    assert "connection.json" not in text and "entitlements" not in text and "{" not in text
    assert len(text.splitlines()) <= 14


def test_setup_summary_without_host_config_says_what_to_add():
    from atmem.governance.setup import summary
    text = summary(_result(host_configuration=None, mcp_config="/home/u/.atmem/mcp/x.json"), agent="codex")
    assert "MCP settings to add: /home/u/.atmem/mcp/x.json" in text and "Add the AtMem server" in text


def test_setup_prints_summary_by_default_and_json_on_request(monkeypatch, capsys):
    from atmem import cli
    monkeypatch.setattr("atmem.governance.setup.setup", lambda **kwargs: _result())
    monkeypatch.setenv("ATMEM_API_KEY", "atm_synthetic_secret")
    monkeypatch.setattr(sys, "argv", ["atmem", "setup", "--agent", "claude", "--host-config", "~/.claude.json", "--quiet"])
    cli.main()
    human = capsys.readouterr().out
    assert human.startswith("AtMem is connected.") and "atm_synthetic_secret" not in human
    monkeypatch.setattr(sys, "argv", ["atmem", "setup", "--json", "--quiet"])
    cli.main()
    assert json.loads(capsys.readouterr().out) == _result()


def test_heartbeat_carries_one_event_per_memory_action_with_ids_not_content(tmp_path):
    from atmem.governance.heartbeat import Heartbeat
    client = _Client()
    beat = Heartbeat(tmp_path / "c.json", loader=lambda path: (client, {"workspaceId": "a" * 32}))
    beat.tool_used("add_memory", {"results": [{"id": "rec_1", "memory": "Blue is my favourite colour."}]})
    beat.tool_used("search_memory", {"results": [{"id": "rec_1", "memory": "Blue is my favourite colour.", "score": 1.0}]})
    beat.tool_used("memory_recall", [{"id": "rec_1", "content": "Blue"}, {"id": "rec_2", "content": "x"}])
    beat.tool_used("trace", {"id": "rec_1"})
    assert beat.beat() is True
    events = client.calls[-1][2]["events"]
    assert [(e["action"], e["tool"], e["records"], e.get("results")) for e in events] == [
        ("saved", "add_memory", ["rec_1"], None), ("searched", "search_memory", ["rec_1"], 1),
        ("searched", "memory_recall", ["rec_1", "rec_2"], 2)]
    assert "Blue" not in json.dumps(client.calls) and "favourite" not in json.dumps(client.calls)
    assert beat.beat() is True and client.calls[-1][2] == {"status": "ok"}


def test_heartbeat_keeps_events_when_the_report_fails(tmp_path):
    from atmem.governance.heartbeat import Heartbeat
    failing = _Client(fail=True)
    beat = Heartbeat(tmp_path / "c.json", loader=lambda path: (failing, {"workspaceId": "a" * 32}))
    beat.tool_used("add_memory", {"results": [{"id": "rec_9"}]})
    assert beat.beat() is False
    ok = _Client()
    beat._loader = lambda path: (ok, {"workspaceId": "a" * 32})
    assert beat.beat() is True and [e["records"] for e in ok.calls[-1][2]["events"]] == [["rec_9"]]


def test_mcp_tool_calls_are_reported_with_their_record_ids(memory):
    seen = []

    class Recorder:
        def tool_used(self, name, outcome=None):
            from atmem.governance.heartbeat import record_ids
            seen.append((name, record_ids(outcome)))
    server = MCPServer(memory)
    server.activity = Recorder()
    calls = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "add_memory", "arguments": {"content": "Blue is my favourite colour."}}},
             {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_memory", "arguments": {"query": "favourite colour"}}}]
    out = io.StringIO()
    server.serve(stdin=io.StringIO("".join(json.dumps(c) + "\n" for c in calls)), stdout=out)
    assert [name for name, _ in seen] == ["add_memory", "search_memory"]
    saved = seen[0][1]
    assert len(saved) == 1 and saved[0].startswith("rec_") and seen[1][1] == saved


def test_an_agent_atmem_does_not_know_is_shown_the_server_to_add(tmp_path):
    import json, os, subprocess, sys

    root = str(Path(__file__).resolve().parents[1])
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("ATMEM_")}, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "PYTHONPATH": root}
    done = subprocess.run([sys.executable, "-m", "atmem.cli", "setup", "--local", "--agent", "my-bot"], env=env, cwd=tmp_path,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, input="")
    assert done.returncode == 0, done.stderr
    assert "It has no memory until you do." in done.stdout and "Restart your agent once it has them" in done.stdout
    entry = json.JSONDecoder().raw_decode(done.stdout[done.stdout.index("{"):])[0]["mcpServers"]["atmem"]
    calls = [("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}),
             ("tools/call", {"name": "add_memory", "arguments": {"content": "My favourite colour is teal."}}),
             ("tools/call", {"name": "list_memories", "arguments": {}})]
    lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": m, "params": p}) + "\n" for i, (m, p) in enumerate(calls))
    reply = subprocess.run([entry["command"], *entry["args"]], env={**env, **entry["env"]}, input=lines, capture_output=True, text=True, timeout=120)
    assert "teal" in reply.stdout.splitlines()[-1], reply.stderr
