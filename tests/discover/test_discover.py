"""``atmem discover`` against a made-up home with every agent and provider kind."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import sys

import pytest

import fakehome

ALL_AGENTS = {"claude", "codex", "gemini", "antigravity", "copilot", "vscode", "cursor", "openclaw", "hermes"}
LABELS = {"configured", "observed", "verified", "unknown"}


def _labels(value, found=None):
    found = set() if found is None else found
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "label" and isinstance(item, str):
                found.add(item)
            else:
                _labels(item, found)
    elif isinstance(value, list):
        for item in value:
            _labels(item, found)
    return found


# ------------------------------------------------------------------ discovery
def test_finds_every_agent_and_its_memory(report):
    agents = {a["key"]: a for a in report["agents"]}
    assert set(agents) == ALL_AGENTS
    assert agents["claude"]["native_memory"][0]["files"] == 2
    assert agents["claude"]["native_memory"][0]["groups"] == 1  # one project with auto memory
    assert agents["codex"]["native_memory"][0]["files"] == 1
    assert agents["antigravity"]["native_memory"][0]["kind"] == "Antigravity knowledge items"
    assert sum(m["files"] for m in agents["openclaw"]["native_memory"]) == 2
    assert agents["hermes"]["native_memory"][0]["files"] == 1
    assert agents["claude"]["sessions"]["files"] == 1 and agents["claude"]["sessions"]["label"] == "observed"
    assert agents["codex"]["sessions"]["oldest"] and agents["codex"]["sessions"]["newest"]
    instructions = {i["where"] for a in report["agents"] for i in a["instructions"]}
    assert {"~/.claude/CLAUDE.md", "~/.codex/AGENTS.md", "~/.gemini/GEMINI.md", "~/.copilot/copilot-instructions.md",
            "project 1/AGENTS.md", "project 1/CLAUDE.md", "project 1/.cursor/rules"} <= instructions


def test_classifies_memory_providers_and_where_data_goes(report):
    rows = {(c["agent"], c["provider"]): c for c in report["connections"] if c["provider"]}
    expected = {"AtMem", "Mem0", "MCP memory server", "Qdrant", "Zep", "Supermemory", "Letta", "basic-memory", "Chroma",
                "Cognee", "Hindsight", "Redis Agent Memory", "Graphiti", "cocomem", "Byterover", "Context7", "OpenMemory"}
    assert expected <= {p for _, p in rows}
    assert rows[("claude", "Mem0")]["location"] == "leaves this machine"
    assert rows[("claude", "Mem0")]["host"] == "mcp.mem0.ai"
    assert rows[("codex", "Mem0")]["location"] == "leaves this machine"  # local command with a cloud key
    assert rows[("cursor", "Hindsight")]["transport"] == "remote (through a local bridge)"
    assert rows[("cursor", "Graphiti")]["location"] == "local"
    assert rows[("vscode", "basic-memory")]["location"] == "local"
    assert rows[("cursor", "AtMem")]["gateway"] is True
    assert rows[("claude", "MCP memory server")]["scope"] == "local"
    assert rows[("claude", "Qdrant")]["scope"] == "project"
    assert rows[("codex", "AtMem")]["identity"] == "own identity"
    assert rows[("claude", "AtMem")]["identity"] == "reported name only"
    kinds = {p["name"]: p["kind"] for p in report["providers"]}
    assert kinds["Chroma"] == "vector store" and kinds["Context7"] == "context" and kinds["Mem0"] == "memory"
    assert {"AtMem", "Mem0", "Chroma", "LanceDB", "basic-memory"} <= {s["provider"] for s in report["stores"]}
    plugins = {(a["key"], p["provider"]) for a in report["agents"] for p in a["plugins"]}
    assert ("openclaw", "AtMem") in plugins and ("hermes", "Mem0") in plugins
    other = next(a for a in report["agents"] if a["key"] == "cursor")["other_tools"]
    assert other == 1  # the unknown "notes" server is counted, not named as memory


def test_atmem_status_and_retrieval_mode(report):
    atmem = report["atmem"]
    assert atmem["present"] and atmem["home"] == "~/.atmem"
    assert atmem["memory_count"] == 6
    assert atmem["retrieval"] == "hybrid"
    assert atmem["semantic"]["models"] == ["bge-small-en"]
    assert atmem["receipts"]["enabled"] is True
    assert atmem["history"]["enabled_hosts"] == ["claude"]


def test_every_finding_is_labelled(report):
    assert _labels(report) <= LABELS
    assert all(c["label"] == "configured" for c in report["connections"])
    assert report["usage"]["receipts"]["label"] == "verified"
    assert all(item["label"] in LABELS for item in report["governance"] + report["attention"])
    assert set(report["labels"]) == LABELS


# ---------------------------------------------------------------------- usage
def test_usage_counts_observed_calls_and_receipts(report):
    usage = report["usage"]
    calls = {(c["agent"], c["provider"], c["tool"]): c for c in usage["tool_calls"]["calls"]}
    assert calls[("Claude Code", "AtMem", "memory_recall")]["source"] == "history index"
    assert calls[("Claude Code", "Mem0", "search_memories")]["calls"] == 1
    assert calls[("Codex", "AtMem", "memory_recall")]["source"] == "session files"
    assert ("Codex", "Mem0", "search_memories") in calls
    assert not any(c["tool"] == "Bash" for c in usage["tool_calls"]["calls"])
    receipts = usage["receipts"]
    agents = {a["agent"]: a for a in receipts["agents"]}
    assert agents["claude-code"]["reads"] == 3 and agents["codex"]["writes"] == 1
    assert agents["claude-code"]["agent_key"] == "claude"
    assert receipts["records_shared"] == 1
    assert receipts["written_then_read_by_another_agent"] == 1
    assert receipts["never_read"] == 3
    assert receipts["verified"] == receipts["checked"] == 5


# --------------------------------------------------------------------- health
def test_health_counts(report):
    health = report["health"]["atmem"]
    assert health["exact_duplicates"] == 1 and health["near_duplicates"] == 1
    assert health["conflicting_facts"] == 1
    assert health["expired_but_active"] == 1
    assert health["missing_provenance"] == 1
    assert health["quarantined"] == 1
    assert health["embedding_coverage"]["with_vector"] == 4 and health["embedding_coverage"]["active"] == 6
    mem0 = report["health"]["mem0"]
    assert mem0["memories"] == 3 and mem0["events"] == {"ADD": 3, "UPDATE": 2}
    kinds = {a["kind"] for a in report["attention"]}
    assert {"duplicates", "conflicts", "expired", "held", "coverage"} <= kinds


def test_health_needs_the_flag(machine, run, offline):
    code, out, _ = run("--json")
    data = json.loads(out)
    assert code == 0 and data["health"] is None and data["usage"] is None
    assert data["levels"] == ["discovery", "governance"]


# ----------------------------------------------------------------- governance
def test_governance_findings(report):
    kinds = {}
    for item in report["governance"]:
        kinds.setdefault(item["kind"], []).append(item)
    shared = kinds["shared_key"][0]
    assert set(shared["agents"]) == {"Claude Code", "Codex"} and shared["provider"] == "Mem0"
    assert {"Claude Code", "Cursor"} <= set(kinds["shared_store_without_identity"][0]["agents"])
    assert "Codex" not in kinds["shared_store_without_identity"][0]["agents"]
    assert any(i["provider"] == "Letta" for i in kinds["unrestricted_key"])
    remote = {i["provider"] for i in kinds["remote_provider"]}
    assert {"Mem0", "Zep", "Supermemory", "Hindsight", "Letta"} <= remote and "Context7" not in remote
    assert any(i["enabled"] for i in kinds["audit_trail"] if i["provider"] == "AtMem")
    assert "outside_gateway" in kinds and "local_files_reachable" in kinds
    assert any("GEMINI.md" in i["text"] for i in kinds["shared_instructions"])
    first = report["attention"][0]
    assert first["kind"] == "shared_key"
    commands = {a["command"] for a in report["attention"] if a["command"]}
    assert "atmem history enable codex copilot" in commands


def test_history_connect_suggestion(copy_machine, run, offline):
    home, _ = copy_machine
    config = home / ".atmem" / "history.json"
    data = json.loads(config.read_text())
    data["hosts"]["copilot"] = {"enabled": True, "consented_at": "2026-12-01T00:00:00Z"}
    config.write_text(json.dumps(data))
    _, out, _ = run("--json")
    commands = {a["command"] for a in json.loads(out)["attention"]}
    assert "atmem history connect copilot --apply" in commands


def test_semantic_configured_but_inactive(copy_machine, run, offline):
    home, _ = copy_machine
    db = home / ".atmem" / "memory" / "memories.db.vectors.db"
    fakehome.vectors(db, [], active=("hashing-diagnostic", "256"), retired=("sentence-transformers", "bge-small-en"))
    _, out, _ = run("--json")
    data = json.loads(out)
    assert data["atmem"]["retrieval"] == "lexical"
    assert data["atmem"]["semantic"]["configured_but_inactive"] is True
    assert "semantic_inactive" in {a["kind"] for a in data["attention"]}
    _, text, _ = run()
    assert "configured but inactive" in " ".join(text.split())


def test_semantic_not_set_up_and_receipts_off(copy_machine, run, offline):
    home, _ = copy_machine
    (home / ".atmem" / "memory" / "memories.db.vectors.db").unlink()
    (home / ".atmem" / "receipts").mkdir(exist_ok=True)
    (home / ".atmem" / "receipts" / "off").write_text("")
    _, out, _ = run("--json")
    data = json.loads(out)
    commands = {a["kind"]: a["command"] for a in data["attention"]}
    assert data["atmem"]["retrieval"] == "lexical"
    assert commands["semantic_not_set_up"] == "atmem semantic setup"
    assert commands["receipts_off"] == "atmem receipts on"


# ------------------------------------------------------------ safety promises
def test_read_only_guarantee(machine, run, offline, tmp_path):
    home, _ = machine
    before = fakehome.snapshot(home)
    for argv in ((), ("--memory", "--privacy"), ("--json", "--usage", "--days", "30", "--health"),
                 ("--html", str(tmp_path / "report.html"), "--usage", "--health")):
        code, _, _ = run(*argv)
        assert code == 0
    assert fakehome.snapshot(home) == before


def test_databases_are_opened_read_only(machine, run, offline, monkeypatch):
    real = sqlite3.connect
    seen = []

    def guarded(target, *args, **kwargs):
        text = str(target)
        seen.append(text)
        assert text == ":memory:" or ("mode=ro" in text and kwargs.get("uri")), text
        return real(target, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", guarded)
    assert run("--json", "--usage", "--health")[0] == 0
    assert any("memories.db" in s for s in seen) and any("receipts.db" in s for s in seen)


def test_no_secret_path_or_memory_text_in_any_output(machine, run, offline, tmp_path):
    home, _ = machine
    page = tmp_path / "r.html"
    outputs = [run("--json", "--usage", "--health")[1], run("--memory", "--privacy", "--usage", "--health")[1]]
    assert run("--html", str(page), "--usage", "--health")[0] == 0
    outputs.append(page.read_text(encoding="utf-8"))
    for text in outputs:
        for forbidden in (fakehome.SECRET, fakehome.LETTA_SECRET, "private prompt text", "private query",
                          "private memory", "private mem0 text", "prefers pnpm", "private knowledge", str(home)):
            assert forbidden not in text, forbidden


def test_credential_files_are_never_read(machine):
    from atmem.discover.report import build

    home, project = machine
    report = build(home=home, platform=sys.platform, env=dict(os.environ), projects=[project], usage_days=None,
                   health=False)
    read = {Path(p).name for p in report["_read_paths"]}
    assert ".env" not in read and "auth.json" not in read and "config.json" not in read
    assert "_read_paths" not in json.loads(__import__("atmem.discover.render", fromlist=["x"]).as_json(report))


# --------------------------------------------------------------- output forms
def test_json_schema(report):
    assert report["schema"] == "atmem-discover-v1" and report["read_only"] is True
    for key, kind in (("agents", list), ("connections", list), ("providers", list), ("stores", list),
                      ("governance", list), ("attention", list), ("summary", dict), ("atmem", dict), ("labels", dict),
                      ("skipped", list), ("limitations", list)):
        assert isinstance(report[key], kind), key
    for agent in report["agents"]:
        assert {"key", "name", "label", "sessions", "instructions", "native_memory", "memory", "retrieval",
                "governance"} <= set(agent)
    for row in report["connections"]:
        assert {"id", "agent", "name", "provider", "kind", "transport", "location", "status", "label", "file"} <= set(row)
        assert "store_key" not in row
    for item in report["attention"]:
        assert {"kind", "text", "command", "label"} <= set(item)
    summary = report["summary"]
    assert summary["agents"] == 9 and summary["attention"] == len(report["attention"])
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", report["generated_at"])


def test_terminal_report(machine, run, offline):
    code, out, _ = run()
    assert code == 0
    assert out.startswith("AtMem discover: what your AI agents remember")
    assert "Agent" in out and "Retrieval" in out and "Governance" in out
    assert "Attention" in out and "Next: atmem history enable codex copilot" in out
    assert out.rstrip().endswith("unknown = could not tell")
    for word in ("experimental", "might", "perhaps", "possibly", "may be"):
        assert word not in out.casefold()


def test_html_is_self_contained_and_private(machine, run, offline, tmp_path):
    page = tmp_path / "report.html"
    assert run("--html", str(page))[0] == 0
    text = page.read_text(encoding="utf-8")
    assert "<script" not in text and "http://" not in text and "https://" not in text
    assert "Content-Security-Policy" in text and "default-src 'none'" in text
    assert not re.search(r"""(src|href)\s*=""", text)
    if os.name != "nt":
        assert page.stat().st_mode & 0o777 == 0o600
    code, _, err = run("--html", str(page))
    assert code == 2 and "already exists" in err


def test_empty_home(tmp_path, monkeypatch, run, offline):
    home = tmp_path / "empty"
    home.mkdir()
    for key in tuple(os.environ):
        if key not in ("TMPDIR", "TEMP", "TMP", "SYSTEMROOT"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(home)
    code, out, _ = run()
    assert code == 0 and "No AI agents were found" in out and "no AtMem Home" in out
    assert not (home / ".atmem").exists()


def test_empty_settings_file_is_not_an_error(copy_machine, run, offline):
    home, _ = copy_machine
    (home / ".gemini" / "config" / "mcp_config.json").write_text("")
    data = json.loads(run("--json")[1])
    assert not data["skipped"]
    assert "antigravity" in {a["key"] for a in data["agents"]}


def test_bad_days(run, machine):
    assert run("--usage", "--days", "0")[0] == 2


# ----------------------------------------------------------- cross-platform
def test_windows_and_linux_locations():
    from atmem.discover.locations import agents

    home = Path("C:/Users/dev") if os.name == "nt" else Path("/home/dev")
    env = {"APPDATA": r"C:\Users\dev\AppData\Roaming"}
    win = {a.key: a for a in agents(home, "win32", env, [])}
    vscode = win["vscode"].configs[0]
    assert vscode.label == "$APPDATA/Code/User/mcp.json"
    assert vscode.path.parts[-3:] == ("Code", "User", "mcp.json")
    assert win["claude"].configs[0].label == "~/.claude.json"
    default = {a.key: a for a in agents(home, "win32", {}, [])}
    assert default["vscode"].configs[0].label == "~/AppData/Roaming/Code/User/mcp.json"
    linux = {a.key: a for a in agents(home, "linux", {"XDG_CONFIG_HOME": "/cfg", "CODEX_HOME": "/codex"}, [])}
    assert linux["vscode"].configs[0].label == "$XDG_CONFIG_HOME/Code/User/mcp.json"
    assert linux["codex"].configs[0].label == "$CODEX_HOME/config.toml"
    mac = {a.key: a for a in agents(home, "darwin", {}, [])}
    assert mac["vscode"].configs[0].label == "~/Library/Application Support/Code/User/mcp.json"


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
def test_fake_home_on_each_platform_layout(machine, platform, offline):
    from atmem.discover.report import build

    home, project = machine
    report = build(home=home, platform=platform, env={"HOME": str(home), "ATMEM_HOME": str(home / ".atmem")},
                   projects=[project], usage_days=None, health=False)
    vscode = next(a for a in report["agents"] if a["key"] == "vscode")
    assert any(report["connections"][i - 1]["provider"] == "basic-memory" for i in vscode["connections"])


# ------------------------------------------------------------------ parsing
def test_classify_launchers_and_bridges():
    from atmem.discover.classify import classify

    def kind(entry, agent="claude", name="x"):
        return classify(name, entry, agent, {})

    assert kind({"command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory@1.2.0"]})["provider"] == "MCP memory server"
    assert kind({"command": "docker", "args": ["run", "-i", "--rm", "mcp/memory"]})["provider"] == "MCP memory server"
    assert kind({"command": "uvx", "args": ["--from", "git+x", "basic-memory", "mcp"]})["provider"] == "basic-memory"
    assert kind({"command": "C:\\Python\\python.exe", "args": ["-m", "atmem", "gateway", "mcp"]})["gateway"] is True
    bridged = kind({"command": "npx", "args": ["mcp-remote", "https://mcp.supermemory.ai/sse"]})
    assert bridged["provider"] == "Supermemory" and bridged["location"] == "leaves this machine"
    assert kind({"url": "http://127.0.0.1:8765/mcp"}, name="openmemory")["location"] == "local"
    lan = kind({"url": "http://192.168.1.5:8765/mcp"}, name="openmemory")
    assert lan["transport"] == "local network" and lan["location"] == "leaves this machine"
    assert kind({"command": "node", "args": ["x.js"]})["provider"] is None
    assert kind({"command": "npx", "args": ["-y", "x"], "disabled": True}, name="mem0")["status"] == "off"
    assert kind({"command": "x", "enabled_tools": ["search"]}, agent="codex", name="mem0")["tools_limited"] is True


def test_yaml_subset():
    from atmem.discover.formats import yaml_subset

    doc = yaml_subset("memory:\n  provider: 'mem0'  \n  # comment\nmcp_servers:\n  a:\n    command: npx\n"
                      "    args:\n      - -y\n  b:\n    url: http://localhost:1/mcp # note\nflag: true\n")
    assert doc["memory"]["provider"] == "mem0"
    assert doc["mcp_servers"]["a"]["command"] == "npx"
    assert doc["mcp_servers"]["b"]["url"] == "http://localhost:1/mcp"
    assert doc["flag"] is True


def test_secret_shaped_server_names_are_hidden(tmp_path, monkeypatch, run, offline):
    home = tmp_path / "h"
    (home / ".cursor").mkdir(parents=True)
    secret = "sk-proj-abcdefABCDEF1234567890"
    (home / ".cursor" / "mcp.json").write_text(json.dumps({"mcpServers": {
        secret: {"command": "npx", "args": ["mem0-mcp"]},
        "mem0": {"url": "https://mcp.mem0.ai/mcp", "headers": {"Authorization": f"Bearer {secret}"}}}}))
    for key in tuple(os.environ):
        if key not in ("TMPDIR", "TEMP", "TMP", "SYSTEMROOT"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(home)
    _, out, _ = run("--json", "--memory")
    assert secret not in out and "name hidden" in out


def test_cli_registers_discover_and_scan_alias(machine, monkeypatch, capsys, offline):
    from atmem import cli

    assert "discover" in cli.CORE_COMMANDS
    for name in ("discover", "scan"):
        monkeypatch.setattr(sys, "argv", ["atmem", name, "--json"])
        with pytest.raises(SystemExit) as stop:
            cli.main()
        assert stop.value.code == 0
        assert json.loads(capsys.readouterr().out)["schema"] == "atmem-discover-v1"
    monkeypatch.setattr(sys, "argv", ["atmem", "--help"])
    with pytest.raises(SystemExit):
        cli.main()
    help_text = capsys.readouterr().out
    assert re.search(r"^\s+discover\s", help_text, re.M)
    assert not re.search(r"^\s+scan\s", help_text, re.M)


def test_import_atmem_does_not_load_discover():
    import subprocess as sp

    probe = "import atmem, sys; print(any(m.startswith('atmem.discover') for m in sys.modules))"
    result = sp.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "False"



def test_claude_plugin_mcp_servers_are_found(tmp_path, monkeypatch, run, offline):
    import json as _json

    home = tmp_path / "home"
    claude = home / ".claude"
    plugin = claude / "plugins" / "marketplaces" / "atmem-market" / "plugins" / "atmem"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".mcp.json").write_text(_json.dumps({"mcpServers": {"atmem": {"command": "atmem", "args": ["mcp"]}}}))
    (plugin / ".claude-plugin" / "plugin.json").write_text(_json.dumps({"name": "atmem"}))
    other = claude / "plugins" / "cache" / "m2" / "supermemory" / "1.0.0"
    (other / ".claude-plugin").mkdir(parents=True)
    (other / ".mcp.json").write_text(_json.dumps({"supermemory": {"url": "https://mcp.supermemory.ai/mcp"}}))
    (claude / "settings.json").write_text(_json.dumps({"enabledPlugins": {
        "atmem@atmem-market": True, "supermemory@m2": True, "disabled@m2": False}}))
    for key in ("CLAUDE_CONFIG_DIR", "ATMEM_HOME", "XDG_CONFIG_HOME", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.delenv(key, raising=False)
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(home))
    code, out, _ = run("--json")
    assert code == 0
    rows = [c for c in _json.loads(out)["connections"] if c["agent"] == "claude"]
    by_provider = {c["provider"]: c for c in rows if c.get("provider")}
    assert by_provider["AtMem"]["file"] == "Claude Code plugin atmem"
    assert by_provider["AtMem"]["location"] == "local"
    assert by_provider["Supermemory"]["location"] == "leaves this machine"


def test_atmem_ai_workspace_memory_is_found(tmp_path, monkeypatch, run, offline):
    """atmem.ai setup keeps each workspace in its own encrypted file; none may be reported as missing."""
    from atmem import Memory

    home = tmp_path / "home"
    root = home / ".atmem"
    for name, value in (("HOME", home), ("USERPROFILE", home), ("ATMEM_HOME", root)):
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv("ATMEM_DB", raising=False)
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    monkeypatch.chdir(tmp_path)

    def save(path, *texts):
        path.parent.mkdir(parents=True, exist_ok=True)
        memory = Memory(str(path), encrypted=True)
        for text in texts:
            memory.add(text, user_id="project:shared")
        memory.close()

    save(root / "memory" / ("a" * 32) / "memories.db", "My favourite colour is blue", "My dog is called Rex")
    code, out, _ = run("--json", "--health", "--usage")
    one = json.loads(out)
    assert code == 0 and one["atmem"]["memory_count"] == 2 and one["atmem"]["store"]["encrypted"]
    assert one["health"]["atmem"]["active"] == 2 and not one["atmem"]["problems"]

    save(root / "memory" / ("b" * 32) / "memories.db", "My favourite colour is blue")
    save(root / "memory" / "memories.db", "My cat is called Tom")
    code, out, _ = run("--json", "--health", "--usage")
    all_of_them = json.loads(out)
    assert all_of_them["atmem"]["memory_count"] == 4 and all_of_them["atmem"]["store"]["files"] == 3
    assert all_of_them["health"]["atmem"]["active"] == 4
    assert all_of_them["health"]["atmem"]["exact_duplicates"] == 0  # separate workspaces are not duplicates
    assert "4 memories in 3 memory files" in run()[1]

    # From inside one agent's own home the same memory is found.
    monkeypatch.setenv("ATMEM_HOME", str(root / "agents" / ("a" * 32) / ("agent-" + "c" * 24)))
    assert json.loads(run("--json")[1])["atmem"]["memory_count"] == 4
