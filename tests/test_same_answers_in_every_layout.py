"""Every owner command must see memory set up from atmem.ai exactly as it sees personal memory.

atmem.ai setup keeps one memory file per workspace and one AtMem Home per agent. A command that only looks at
the personal file reports "nothing here" about memory that exists, so each one is run against both layouts.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

WORKSPACE = "a" * 32
ROOT = Path(__file__).resolve().parents[1]


class Machine:
    def __init__(self, base: Path, layout: str) -> None:
        self.home = base / ".atmem"
        self.env = {**os.environ, "HOME": str(base), "USERPROFILE": str(base), "ATMEM_HOME": str(self.home),
                    "ATMEM_EMBEDDER": "hashing", "PYTHONPATH": str(ROOT)}
        for name in ("ATMEM_DB", "ATMEM_DB_KEY", "ATMEM_RECEIPTS", "ATMEM_AGENT_ID", "ATMEM_MODEL_DIR"):
            self.env.pop(name, None)
        own = layout == "atmem.ai"
        self.db = self.home / "memory" / (WORKSPACE if own else "") / "memories.db"
        self.agents = {name: self.home / "agents" / WORKSPACE / f"agent-{letter * 24}" if own else self.home
                       for name, letter in (("claude-code", "b"), ("codex", "c"))}
        for path in (self.db.parent, *self.agents.values()):
            path.mkdir(parents=True, exist_ok=True)
        saved = self.tool("claude-code", "add_memory", content="The invoice account is 999888777")
        self.record = saved["results"][0]["id"]
        assert self.tool("codex", "search_memory", query="invoice account")["results"]

    def run(self, *command: str, home: Path | None = None, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "atmem.cli", *command], input=stdin, text=True, timeout=120,
                              capture_output=True, env={**self.env, "ATMEM_HOME": str(home or self.home)})

    def tool(self, agent: str, name: str, **arguments) -> dict:
        calls = [("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": agent, "version": "1"}}),
                 ("tools/call", {"name": name, "arguments": arguments})]
        lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n"
                        for i, (method, params) in enumerate(calls))
        done = self.run("mcp", "--db", str(self.db), "--subject", "project:shared", home=self.agents[agent], stdin=lines)
        return json.loads(json.loads(done.stdout.splitlines()[-1])["result"]["content"][0]["text"])

    def json(self, *command: str) -> dict:
        done = self.run(*command, "--json")
        assert done.stdout, done.stderr
        return json.loads(done.stdout)


@pytest.fixture(scope="module", params=["personal", "atmem.ai"])
def machine(request, tmp_path_factory):
    return Machine(tmp_path_factory.mktemp("layout"), request.param)


def test_trace_by_id_and_by_words(machine):
    for query in ((machine.record,), ("invoice", "account")):
        found = machine.json("trace", *query)
        assert found["record"] == machine.record
        assert [agent["agentId"] for agent in found["agents"]] == ["agent:codex"] or \
            [agent["agentId"] for agent in found["agents"]] == ["codex"]


def test_receipts_status_timeline_and_show(machine):
    status = machine.json("receipts", "status")
    assert status["receipts_today"] >= 2 and status["agents_seen_today"] == 2 and status["last_tree_head"]["size"] > 0
    rows = machine.json("receipts", "timeline")["timeline"]
    assert {row["receipt"]["tool"] for row in rows} == {"add_memory", "search_memory"}
    assert all(row["verified"] for row in rows)
    assert machine.json("receipts", "show", rows[0]["id"])["id"] == rows[0]["id"]


def test_receipts_off_stops_the_agents_too(machine):
    before = machine.json("receipts", "status")["receipts_today"]
    try:
        assert machine.json("receipts", "off")["enabled"] is False
        machine.tool("codex", "search_memory", query="invoice account")
        now = machine.json("receipts", "status")
        assert now["receipts_today"] == before and now["enabled"] is False
    finally:
        assert machine.json("receipts", "on")["enabled"] is True
    machine.tool("codex", "search_memory", query="invoice account")
    assert machine.json("receipts", "status")["receipts_today"] > before


def test_export_never_claims_an_empty_success(machine, tmp_path):
    out = tmp_path / "bundle.json"
    done = machine.run("receipts", "export", "-o", str(out))
    if done.returncode:  # Signed by the agents' own keys: the message names the command that works.
        home = re.search(r"atmem --home (\S+) receipts export", done.stdout)[1]
        out.unlink(missing_ok=True)
        done = machine.run("--home", home, "receipts", "export", "--db", str(machine.db), "-o", str(out))
    assert done.returncode == 0 and json.loads(out.read_text())["records"]


def test_show_incident_export_discover_and_status(machine):
    assert "invoice account" in machine.run("show", machine.record).stdout
    assert "Reached 1 agent" in machine.run("incident", "open", "--record", machine.record).stdout
    assert [row["id"] for row in json.loads(machine.run("export").stdout)["memories"]] == [machine.record]
    found = machine.json("discover", "--usage", "--health")
    assert found["atmem"]["memory_count"] == 1 and found["health"]["atmem"]["active"] == 1
    assert found["usage"]["receipts"]["available"] and found["usage"]["recalls"]["recalls"] >= 1
    status = machine.json("status")["encryption"]
    assert status["exists"] and status["encrypted_files"] == status["memory_files"] == 1
    assert machine.run("household", "status").stdout.count(str(machine.db.parent)) == 1


def test_asking_never_creates_an_empty_memory_file(machine):
    machine.run("trace", "nothing like this")
    assert sorted((machine.home / "memory").rglob("memories.db")) == [machine.db]


def test_agents_share_one_search_model(tmp_path, monkeypatch):
    from atmem.semantic.builtin import ONNX_FILE, model_directory

    home = tmp_path / ".atmem"
    agent = home / "agents" / WORKSPACE / ("agent-" + "b" * 24)
    agent.mkdir(parents=True)
    monkeypatch.delenv("ATMEM_MODEL_DIR", raising=False)
    monkeypatch.setenv("ATMEM_HOME", str(agent))
    shared = model_directory()
    assert shared.is_relative_to(home / "models")
    own = agent / shared.relative_to(home)
    (own / ONNX_FILE.local_name).parent.mkdir(parents=True)
    (own / ONNX_FILE.local_name).touch()
    assert model_directory() == own  # already fetched before models were shared
    (shared / ONNX_FILE.local_name).parent.mkdir(parents=True)
    (shared / ONNX_FILE.local_name).touch()
    assert model_directory() == shared
