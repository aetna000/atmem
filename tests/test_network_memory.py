import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from atmem import Memory
from atmem import network

WS = "c" * 32
SCOPE = "project:shared"


@pytest.fixture
def host(tmp_path, monkeypatch):
    """The memory computer. ``host.other`` is a second AtMem Home standing in for another computer."""
    home = tmp_path / "host" / ".atmem"
    (home / "memory" / WS).mkdir(parents=True)
    monkeypatch.setenv("ATMEM_HOME", str(home))
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    monkeypatch.setenv("ATMEM_NO_HEARTBEAT", "1")
    for name in ("ATMEM_DB", "ATMEM_DB_KEY"):
        monkeypatch.delenv(name, raising=False)
    path = home / "memory" / WS / "memories.db"
    Memory(str(path)).close()
    server = network.NetworkServer(path, WS, host="127.0.0.1", port=0).open()
    server.other, server.db = tmp_path / "laptop", path
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def laptop(host, *args, stdin=""):
    env = os.environ | {"ATMEM_HOME": str(host.other / ".atmem")}
    return subprocess.run([sys.executable, "-m", "atmem.cli", *args], env=env, input=stdin, capture_output=True, text=True, timeout=60)


def join(host, name, settings):
    code = network.invite_code(name, address="127.0.0.1", port=host.server_port)
    return code, laptop(host, "join", code, "--agent", name, "--host-config", str(settings))


def talk(entry, *calls):
    messages = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "codex-mcp-client", "version": "1"}}}, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}]
    messages += [{"jsonrpc": "2.0", "id": 2 + i, "method": "tools/call", "params": {"name": n, "arguments": a}} for i, (n, a) in enumerate(calls)]
    done = subprocess.run([entry["command"], *entry["args"]], env=os.environ | entry["env"], capture_output=True, text=True, timeout=90,
                          input="\n".join(json.dumps(m) for m in messages) + "\n")
    assert done.returncode == 0, done.stderr
    return [json.loads(line)["result"] for line in done.stdout.splitlines()]


def test_two_agents_on_another_computer_share_the_memory_of_this_one(host):
    host.other.mkdir()
    entries = {}
    for name in ("claude-laptop", "codex-laptop"):
        settings = host.other / f"{name}.json"
        code, joined = join(host, name, settings)
        assert joined.returncode == 0, joined.stderr
        entries[name] = json.loads(settings.read_text())["mcpServers"]["atmem"]
        assert laptop(host, "join", code, "--agent", name, "--host-config", str(settings)).returncode == 1  # works once
    first = talk(entries["claude-laptop"], ("add_memory", {"content": "My favourite colour is zebrablue", "user_id": "someone-else"}))
    assert "search_memory" in first[0]["instructions"]
    listed = {tool["name"] for tool in first[1]["tools"]}
    assert "add_memory" in listed and not listed & {"search_history", "governance_workspace", "trace", "memory_verify"}
    record = json.loads(first[2]["content"][0]["text"])["results"][0]["id"]
    second = talk(entries["codex-laptop"], ("search_memory", {"query": "favourite colour"}), ("search_history", {"query": "x"}))
    assert "zebrablue" in second[2]["content"][0]["text"] and second[3]["isError"] is True
    # The text is on the memory computer only, encrypted, and it knows which agent had it.
    assert [p for p in host.other.rglob("*") if p.is_file() and b"zebrablue" in p.read_bytes()] == []
    assert b"zebrablue" not in host.db.read_bytes()
    from atmem.show import find

    shown = find(record)
    assert "zebrablue" in json.dumps(shown) and {"claude-laptop", "codex-laptop"} <= {event["agent"] for event in shown["events"]}
    host.agents.revoke("codex-laptop")
    refused = talk(entries["codex-laptop"], ("search_memory", {"query": "favourite colour"}))[2]
    assert refused["isError"] is True and "revoked" in refused["content"][0]["text"]


def test_an_agent_only_talks_to_the_computer_it_joined(host):
    sent = []
    host.call = lambda *args: sent.append(args)
    link = {"address": "127.0.0.1", "port": host.server_port, "fingerprint": "0" * 64}
    with pytest.raises(PermissionError, match="not the one"):
        network.request(link, "/v1/call", "atn_" + "x" * 40, {"name": "list_memories", "arguments": {}})
    link["fingerprint"] = host.fingerprint
    with pytest.raises(PermissionError):
        network.request(link, "/v1/call", "atn_" + "x" * 40, {"name": "list_memories", "arguments": {}})
    assert sent == []
    with pytest.raises(network.Unreachable, match="atmem serve"):
        network.request(link | {"port": 1}, "/v1/call", "atn_" + "x" * 40, {})


def test_invites_expire_and_keys_are_kept_only_as_hashes(host, monkeypatch):
    code = host.agents.invite("claude")
    monkeypatch.setattr(network.time, "time", lambda: 9e9)
    assert host.agents.accept(code) is None
    monkeypatch.undo()
    name, key = host.agents.accept(host.agents.invite("claude"))
    assert name == "claude" and host.agents.name_of(key) == "claude" and key not in host.agents.path.read_text()
    with pytest.raises(ValueError, match="already joined"):
        host.agents.invite("claude")
    if os.name != "nt":
        assert host.agents.path.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("address,allowed", [("192.168.1.4", True), ("10.0.0.9", True), ("100.101.2.3", True), ("fe80::1%en0", True),
                                             ("::ffff:192.168.1.4", True), ("8.8.8.8", False), ("2001:4860:4860::8888", False)])
def test_only_private_networks_may_connect(address, allowed):
    assert network._local_peer(address) is allowed


def test_broker_network_binding_is_per_join_and_revocable(host, tmp_path):
    from atmem.broker import Broker
    from atmem.broker.cli import run
    from argparse import Namespace

    path = tmp_path / "shared.db"
    b = Broker(path)
    b.create_workspace("lab")
    key = b.enrol("lab", "reader", rights=["read"])
    agent_key = tmp_path / "reader.key"
    agent_key.write_text(key)
    author = b.session(b.enrol("lab", "writer"))
    receipt = author.share("only for reader", agents=["reader"])
    host.enable_broker(path, "lab")
    link = {"address": "127.0.0.1", "port": host.server_port, "fingerprint": host.fingerprint}
    def connect():
        invite = host.agents.invite("reader")
        joined = network.request(link, "/v1/join", invite, {})
        assert joined["broker"]
        return network.RemoteMCPServer({**link, **joined})
    def call(remote, **kwargs):
        return remote._call_tool(1, "broker_open", {"receipt": receipt, **kwargs})["result"]
    remote = connect()
    assert "broker_pull" in {t["name"] for t in remote.handle({"method": "tools/list", "id": 1})["result"]["tools"]}
    assert call(remote)["isError"]
    run(Namespace(postgres=False, db=path, workspace="lab", agent="reader", action="bind", key_file=agent_key))
    assert json.loads(call(remote)["content"][0]["text"])["body"] == "only for reader"
    assert call(remote, agent="writer")["isError"]
    host.agents.revoke("reader")
    assert call(remote)["isError"]
    assert call(connect())["isError"]
    b.close()


def test_network_revoke_during_broker_event_scoring(host, tmp_path, monkeypatch):
    from argparse import Namespace
    from atmem import _engine
    from atmem.broker import Broker
    from atmem.broker.cli import run
    _engine.mode(Path(os.environ["ATMEM_HOME"]), "streaming")
    path = tmp_path / "shared.db"
    broker = Broker(path)
    try:
        broker.create_workspace("lab")
        key = tmp_path / "reader.key"
        key.write_text(broker.enrol("lab", "reader"))
        writer = broker.session(broker.enrol("lab", "writer"))
        receipt = writer.share("private", agents=["reader"])
        host.enable_broker(path, "lab")
        link = {"address": "127.0.0.1", "port": host.server_port, "fingerprint": host.fingerprint}
        joined = network.request(link, "/v1/join", host.agents.invite("reader"), {})
        run(Namespace(db=path, postgres=False, action="bind", workspace="lab", agent="reader", key_file=key))
        class Model:
            def embed_query(self, text):
                return [1.]
            def embed_documents(self, texts):
                host.agents.revoke("reader")
                return [[1.]]
        monkeypatch.setattr("atmem.semantic.builtin.OnnxEmbedder", Model)
        result = network.request(link, "/v1/call", joined["key"], {"name": "broker_events", "arguments": {"query": "topic"}})
        assert result["isError"] and receipt not in str(result) and "similarity" not in str(result)
    finally:
        broker.close()


def test_network_search_revoked_before_delivery(host, monkeypatch):
    link = {"address": "127.0.0.1", "port": host.server_port, "fingerprint": host.fingerprint}
    joined = network.request(link, "/v1/join", host.agents.invite("reader"), {})

    def call(name, **arguments):
        return network.request(link, "/v1/call", joined["key"], {"name": name, "arguments": arguments})

    call("add_memory", content="My favourite colour is zebrablue.")
    assert "zebrablue" in str(call("search_memory", query="favourite colour"))
    original = Memory.search

    def revoke_after_search(memory, *args, **kwargs):
        result = original(memory, *args, **kwargs)
        host.agents.revoke("reader")
        return result

    monkeypatch.setattr(Memory, "search", revoke_after_search)
    reply = call("search_memory", query="favourite colour")
    assert host.agents.name_of(joined["key"]) is None
    assert reply["isError"] and "revoked" in str(reply) and "zebrablue" not in str(reply)
