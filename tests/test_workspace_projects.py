"""One agent, one workspace by default; projects and several workspaces on request."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from atmem import Memory
from atmem.governance.host_files import _loads, host_target
from atmem.governance.setup import _publish_config
from atmem.mcp import MCPServer
from atmem.show import find, render

W1, W2 = "1" * 32, "2" * 32


def entries(workspace, agent="c"):
    home = f"/h/.atmem/agents/{workspace}/agent-{agent * 24}"
    return {"atmem": {"command": "py", "args": ["-m", "atmem.cli", "mcp", "--db", workspace], "env": {"ATMEM_HOME": home}},
            "atmem-admin": {"command": "py", "args": ["-m", "atmem.cli", "workspace", "mcp", "--credential-file", "k"], "env": {"ATMEM_HOME": home}}}


def read(path, container=("mcpServers",)):
    if path.suffix == ".toml":
        return _loads(path.read_text())["mcp_servers"]
    value = json.loads(path.read_text())
    for key in container:
        value = value[key]
    return value


@pytest.mark.parametrize("name", ["claude.json", "config.toml"])
def test_a_second_workspace_replaces_the_first_unless_added(tmp_path: Path, name):
    target = tmp_path / name
    original = '# mine\nmodel = "x"\n[mcp_servers.other]\ncommand = "keep"\n' if name.endswith("toml") else '{"mcpServers":{"other":{"command":"keep"}}}'
    target.write_text(original)
    publish = lambda ws, **kw: _publish_config(target, entries(ws), tmp_path / "locks", label=kw.pop("label", None), **kw)
    publish(W1)
    second = publish(W2)
    assert second["replaced_workspaces"] == [W1] and second["server_names"] == ["atmem", "atmem-admin"]
    servers = read(target)
    assert set(servers) == {"other", "atmem", "atmem-admin"} and W2 in servers["atmem"]["env"]["ATMEM_HOME"]
    added = publish(W1, add=True, label="Client Work")
    assert added["server_names"] == ["atmem-client-work", "atmem-admin-client-work"] and added["replaced_workspaces"] == []
    assert len(read(target)) == 5 and read(target)["other"] == {"command": "keep"}
    assert publish(W1, add=True, label="Client Work")["changed"] is False
    if name.endswith("toml"):
        assert target.read_text().startswith('# mine\nmodel = "x"\n')


def test_projects_share_or_separate_workspaces(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False); monkeypatch.delenv("CODEX_HOME", raising=False)
    for project in ("a/src", "b", "c"):
        (tmp_path / project).mkdir(parents=True)
    (tmp_path / "a" / ".git").mkdir()
    for project, workspace in (("a/src", W1), ("b", W1), ("c", W2)):
        target, container = host_target("claude", None, str(tmp_path / project))
        _publish_config(target, entries(workspace), tmp_path / "locks", container=container)
    projects = json.loads((tmp_path / ".claude.json").read_text())["projects"]
    used = {Path(folder).name: value["mcpServers"]["atmem"]["args"][-1] for folder, value in projects.items()}
    assert used == {"a": W1, "b": W1, "c": W2}
    assert host_target("codex", None, None)[0] == tmp_path / ".codex" / "config.toml"
    assert host_target("codex", None, str(tmp_path / "a" / "src"))[0] == (tmp_path / "a").resolve() / ".codex" / "config.toml"
    with pytest.raises(ValueError, match="--host-config"):
        host_target("other", None, str(tmp_path))


def test_codex_server_added_by_hand_is_never_overwritten(tmp_path: Path):
    target = tmp_path / "config.toml"
    target.write_text('[mcp_servers.atmem]\ncommand = "mine"\n')
    result = _publish_config(target, entries(W1), tmp_path / "locks")
    assert result["server_names"][0].startswith("atmem-") and read(target)["atmem"] == {"command": "mine"}


def call(server, name, **arguments):
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})["result"]


def test_a_lost_link_is_reported_once_and_memory_still_works(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "agents" / W1 / ("agent-" + "c" * 24)))
    server = MCPServer(Memory(":memory:"), default_subject="project:shared")
    start = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]
    assert "link to atmem.ai is missing" in start["instructions"]
    first, second = call(server, "add_memory", content="Blue is my favourite colour"), call(server, "search_memory", query="colour")
    assert not first["isError"] and "Connect an agent" in first["content"][1]["text"]
    assert not second["isError"] and len(second["content"]) == 1


def test_local_only_use_is_not_nagged(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    server = MCPServer(Memory(":memory:"), default_subject="me")
    assert server.link_problem() is None and len(call(server, "add_memory", content="Tea is best")["content"]) == 1


def test_show_finds_the_memory_and_every_agent_that_had_it(tmp_path: Path, monkeypatch):
    path = tmp_path / "memory" / W1 / "memories.db"
    path.parent.mkdir(parents=True)

    def agent(name, tool, **arguments):
        monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "agents" / W1 / ("agent-" + name[0] * 24)))
        monkeypatch.setenv("ATMEM_AGENT_ID", name)
        memory = Memory(str(path))
        try:
            return json.loads(call(MCPServer(memory, default_subject="project:shared"), tool, **arguments)["content"][0]["text"])
        finally:
            memory.close()

    record = agent("claude", "add_memory", content="Blue is my favourite colour")["results"][0]["id"]
    agent("codex", "search_memory", query="favourite colour")
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    value = find(record)
    assert "favourite colour" in value["text"] and value["workspace_id"] == W1
    assert [event["action"] for event in value["events"]] == ["saved", "received"]
    assert len({event["agent"] for event in value["events"]}) == 2
    assert "Who had it" in render(value)
    with pytest.raises(LookupError):
        find("rec_missing")


def test_reports_retry_after_an_outage_but_never_jam(tmp_path: Path):
    from atmem.governance.heartbeat import Heartbeat

    class Failure(Exception):
        status = 503

    class Client:
        def request(self, path, *, method, body):
            if Failure.status:
                raise Failure()

    beat = Heartbeat(tmp_path / "k", loader=lambda path: (Client(), {"workspaceId": W1}))
    beat.tool_used("delete_memory", {"deleted_ids": ["rec_1"]})
    assert beat.beat() is False and beat.outbox.waiting() and not beat.rejected
    Failure.status = 401
    assert beat.beat() is False and beat.outbox.waiting() and beat.rejected
    Failure.status = 400
    assert beat.beat() is False and not beat.outbox.waiting()
    Failure.status = None
    assert beat.beat() is True and not beat.rejected


def test_actions_are_reported_even_when_the_agent_closes_at_once(tmp_path: Path):
    """The owner's empty Activity: the agent closed before the report went out."""
    from atmem.governance.heartbeat import Heartbeat

    sent = []

    class Client:
        def request(self, path, *, method, body):
            sent.extend(body.get("events", []))

    loader = lambda path: (Client(), {"workspaceId": W1})
    quick = Heartbeat(tmp_path / "k", loader=loader).start()
    quick.tool_used("add_memory", {"results": [{"id": "rec_1", "memory": "blue"}]})
    quick.stop()
    assert [event["records"] for event in sent] == [["rec_1"]]
    killed = Heartbeat(tmp_path / "k", loader=loader)
    killed.tool_used("search_memory", {"results": [{"id": "rec_1", "memory": "blue"}]})
    assert "blue" not in "".join(path.read_text() for path in killed.outbox.folder.iterdir())
    restarted = Heartbeat(tmp_path / "k", loader=loader)
    assert restarted.beat() and [event["action"] for event in sent] == ["saved", "searched"]
    assert restarted.beat() and len(sent) == 2 and list(restarted.outbox.folder.iterdir()) == []


def test_a_bad_memory_is_blocked_and_restored_from_its_id_alone(tmp_path: Path):
    import os
    import subprocess
    import sys

    base = tmp_path / ".atmem"
    path = base / "memory" / W1 / "memories.db"
    path.parent.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if k not in {"ATMEM_DB"}} | {"ATMEM_HOME": str(base), "ATMEM_EMBEDDER": "hashing"}
    memory = Memory(str(path))
    record = json.loads(call(MCPServer(memory, default_subject="project:shared"), "add_memory",
                             content="The invoice payment account is 99887766")["content"][0]["text"])["results"][0]["id"]

    def found():
        fresh = Memory(str(path))
        try:
            return [row["id"] for row in fresh.search("invoice account", user_id="project:shared")["results"]]
        finally:
            fresh.close()

    memory.close()
    run = lambda *args: subprocess.run([sys.executable, "-m", "atmem.cli", *args], env=env, capture_output=True, text=True, timeout=60)
    assert found() == [record]
    blocked = run("incident", "open", "--record", record, "--contain", "--json")
    assert blocked.returncode == 0, blocked.stderr
    assert found() == [] and "blocked" in run("show", record).stdout
    released = run("incident", "release", json.loads(blocked.stdout)["containment"]["trace_id"])
    assert released.returncode == 0 and "Released 1" in released.stdout and found() == [record]
