"""Product entry points, protocol compatibility and bounded cost."""

import json
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from atmem import Memory
from atmem.mcp.server import MCPServer
from atmem.receipts import cloud
from atmem.receipts.bundle import export_window, verify_window
from atmem.receipts.encoding import sha
from atmem.receipts.extract import NEITHER, READ, WRITE
from atmem.receipts.journal import Item, Journal
from atmem.receipts.merkle import verify_consistency
from atmem.receipts.queries import holds, timeline, trace
from atmem.receipts.receipts import authentic


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "install"))
    monkeypatch.delenv("ATMEM_RECEIPTS", raising=False)
    return tmp_path / "shared" / "memory.db"


def call(server, tool, **args):
    response = server.handle(
        {"jsonrpc": "2.0", "method": "tools/call", "id": 12, "params": {"name": tool, "arguments": args}}
    )
    result = response["result"]
    assert not result["isError"], result
    return json.loads(result["content"][0]["text"])


def issue(journal, tool="memory_list", agent="a", session="s", op="read", items=None):
    journal.issue(
        subject="default",
        agent=agent,
        session=session,
        request=12,
        tool=tool,
        op=op,
        policy={"grant": "ok"},
        items=[Item("id", b"private title", "secret title")] if items is None else items,
    )


def test_classification_covers_tools(db):
    from atmem.gateway.mcp import tools
    from atmem.mcp.governed import GUARDED_TOOLS, PROPOSAL_TOOLS, TOOLS

    server = MCPServer(Memory(db))
    names = {
        t["name"] for t in [*server._tool_definitions(), *TOOLS, *GUARDED_TOOLS, *PROPOSAL_TOOLS, *tools()]
    }
    from pathlib import Path

    from atmem.context_engine.discovery_mcp import EvidenceDiscoveryMCP
    from atmem.governance.admin_mcp import AdministrationMCPServer

    names.update(t["name"] for t in EvidenceDiscoveryMCP(None)._tool_definitions())
    names.update(t["name"] for t in AdministrationMCPServer("unused")._tool_definitions())
    # Agents see forget_memory; its earlier name still works for those that call it.
    names.add("delete_memory")
    # The OpenClaw staging verbs are callable private host handoffs.
    names.update({"memory_stage_user_message", "memory_clear_user_message"})
    assert names == READ | WRITE | NEITHER
    table = (Path(__file__).resolve().parents[2] / "specs/076-context-receipts/tools.md").read_text(encoding="utf-8")
    from atmem.agent_team.client import tool_functions
    from atmem.control.server import _tools as control_tools

    independent = {t["name"] for t in control_tools(operator=True, host="openclaw")}
    independent.update(fn.__name__ for fn in tool_functions(None))
    assert all(f"`{name}`" in table for name in names | independent)
    assert not (READ & WRITE or READ & NEITHER or WRITE & NEITHER)


def test_multihop_sessions_quarantine_and_release(db):
    memory = Memory(db, auto_vectors=False)
    a, b, c = [MCPServer(memory) for _ in range(3)]
    a.recorder.agent, b.recorder.agent, c.recorder.agent = "research", "writer", "review"

    def note(agent, text):
        return call(agent, "memory_remember", message="Remember that " + text)["records"][0]["id"]

    source = note(a, "the project uses a blue boat.")
    call(a, "memory_get_record", record_id=source)
    other = note(b, "the secondary boat is green.")
    derived = note(a, "the launch will use a blue boat.")
    call(b, "memory_get_record", record_id=derived)
    last = note(b, "the booking should be blue.")
    call(c, "memory_get_record", record_id=last)
    q = call(a, "trace", record=source)
    assert {r["agentId"] for r in q["agents"]} == {"research", "writer", "review"}
    assert {r["record"] for r in q["derivedNotes"]} == {derived, last}
    assert q["hopDepth"] == 2
    assert other not in [r["record"] for r in q["derivedNotes"]]
    memory.set_retrieval_excluded("default", last, True, reason="owner")
    hold = holds(memory, "default", result=q, include_source=True)
    assert set(hold["changed"]) == {source, derived}
    assert memory.store.excluded_record_ids("default") == {source, derived, last}
    assert not set(call(a, "memory_persona")["record_ids"]) & {source, derived, last}
    second = holds(memory, "default", result=q)
    holds(memory, "default", release=hold["trace_id"])
    assert memory.store.excluded_record_ids("default") == {derived, last}
    holds(memory, "default", release=second["trace_id"])
    assert memory.store.excluded_record_ids("default") == {last}


def test_denied_empty_off_failure_and_rendered_bytes(db, monkeypatch):
    memory = Memory(db, auto_vectors=False)
    server = MCPServer(memory)
    assert call(server, "memory_list") == []
    assert call(server, "trace", record="no such note") == {"matches": [], "message": "No matching record."}
    rid = call(server, "memory_remember", message="Remember that the cat wears a bell.")["records"][0]["id"]
    for name in ("memory_recall_block", "memory_persona", "memory_context_pack"):
        call(server, name, query="cat bell")
    journal = server.recorder.journal
    rows = timeline(journal, "default")
    expected = rows[-2]["receipt"]["written_commit"]
    assert all(r["verified"] and r["items"][0]["commitment"] == expected for r in rows[:3])
    server.handle(
        {
            "id": 13,
            "method": "tools/call",
            "params": {"name": "memory_get_source", "arguments": {"path": "../private"}},
        }
    )
    assert timeline(journal, "default")[0]["receipt"]["op"] == "deny"
    monkeypatch.setenv("ATMEM_RECEIPTS", "off")
    before = journal.state()["seq"]
    normal = call(server, "memory_get_record", record_id=rid)
    assert journal.state()["seq"] == before
    monkeypatch.delenv("ATMEM_RECEIPTS")

    def fail(*args, **kwargs):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(journal, "issue", fail)
    assert call(server, "memory_get_record", record_id=rid) == normal
    assert call(server, "receipts_status")["issuance_failures"] == 1


def test_shared_store_keys_chain_and_offline_window(db):
    def worker(i):
        journal = Journal(db)
        issue(journal, session=str(i))
        journal.db.close()

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(worker, range(24)))
    journal = Journal(db)
    assert len(timeline(journal, "default")) == 24
    assert journal.db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1
    if os.name != "nt":
        assert journal.key_path.stat().st_mode & 0o777 == 0o600
    else:
        from atmem.private_paths import private_path
        assert private_path(journal.key_path)  # owner-only protected DACL
    assert journal.key_id == sha(bytes.fromhex(journal.public)).hex()[:16]
    bundle = export_window(journal, 0)
    assert verify_window(bundle, journal.public).valid
    bundle["records"][0]["leaves"].clear()
    assert not verify_window(bundle, journal.public).valid
    bundle["records"].pop()
    assert not verify_window(bundle, journal.public).valid


def test_exact_cloud_wire_size_and_retry(db, monkeypatch):
    import copy

    ws = "c" * 32
    j = Journal(db, workspace=ws)
    for i in range(103):
        issue(j, items=[Item(str(n), b"private source content", "sensitive title") for n in range(10)])
    requests = []

    class Cloud:
        previous = None

        def request(self, path, *, method, body):
            assert path == "/v1/workspaces/" + ws + "/receipts" and method == "POST"
            requests.append(copy.deepcopy(body))
            assert len(body["receipts"]) <= 20 and len(json.dumps(body).encode()) <= 16384
            assert set(body) == {"gatewayKeyId", "receipts"} | (
                {"publicKey"} if len(requests) == 1 else set()
            ) | ({"head"} if "head" in body else set())
            for obj in body["receipts"]:
                assert set(obj) == {"receipt", "leaves", "sig"}
                assert set(obj["receipt"]) == {
                    "v",
                    "workspace",
                    "gateway_key_id",
                    "agent_id",
                    "session_id",
                    "request_id",
                    "tool",
                    "op",
                    "decision",
                    "pack_id",
                    "parent_pack_id",
                    "policy_hash",
                    "t_gateway",
                    "seq",
                    "prev",
                }
                assert len(obj["leaves"]) == 10
                assert authentic(j.public, "receipt", obj["receipt"], obj["sig"])
            raw = json.dumps(body)
            for forbidden in (
                "private source content",
                "sensitive title",
                j.secret.hex(),
                '"salt"',
                '"content"',
                '"title"',
                '"meta"',
            ):
                assert forbidden not in raw
            if "head" in body:
                h = body["head"]
                assert set(h) == {"sth", "sig", "consistency"}
                assert authentic(j.public, "sth", h["sth"], h["sig"])
                prev = self.previous
                assert verify_consistency(
                    prev["size"] if prev else 0,
                    h["sth"]["size"],
                    bytes.fromhex(prev["root"]) if prev else sha(b""),
                    bytes.fromhex(h["sth"]["root"]),
                    [bytes.fromhex(v) for v in h["consistency"]],
                )
                self.previous = h["sth"]
                return {
                    "witness": "cosigned",
                    "cosignature": {"sig": "ab" * 64, "witness_id": "w", "t_witness": h["sth"]["t"]},
                }
            return {"witness": "pending"}

    with j.transaction():
        j.checkpoint(force=True)
    # Inspect the actual bytes produced by the governance HTTP client.
    import io

    from atmem.governance.client import GovernanceClient

    remote = Cloud()

    class Opener:
        def open(self, request, timeout):
            body = json.loads(request.data)
            assert len(request.data) <= 16384
            path = request.full_url.removeprefix("https://unit.invalid/api/governance")
            answer = remote.request(path, method=request.method, body=body)
            return io.BytesIO(json.dumps({"format": "atmem-governance-v1", "result": answer}).encode())

    monkeypatch.setattr("atmem.governance.client.build_opener", lambda *_: Opener())
    client = GovernanceClient("https://unit.invalid/api/governance", "atm_test")
    assert cloud.sync(j, client, ws)["uploaded"] == 103
    assert cloud.sync(j, client, ws)["uploaded"] == 0
    assert j.state()["witnessed"] == 103
    assert j.db.execute("SELECT witness FROM heads WHERE size=103").fetchone()[0]


def test_ten_item_read_overhead(db, monkeypatch):
    s = MCPServer(Memory(db, auto_vectors=False))
    for i in range(10):
        s.memory.remember("default", f"Remember that telescope station {i} has badge {i}.")
    costs = {}
    for mode in ("off", "on"):
        monkeypatch.setenv("ATMEM_RECEIPTS", mode)
        assert len(call(s, "memory_list")) == 10
        samples = []
        for i in range(101):
            start = time.perf_counter_ns()
            call(s, "memory_list")
            samples.append((time.perf_counter_ns() - start) / 1e6)
        costs[mode] = statistics.median(samples)
    overhead = costs["on"] - costs["off"]
    print(
        f"10-item MCP list p50: off={costs['off']:.3f} ms on={costs['on']:.3f} ms overhead={overhead:.3f} ms"
    )
    assert overhead < 25  # CI scheduling margin. Laptop acceptance target is 5 ms.


def test_lineage_window_limit_retention_and_timer(db, monkeypatch):
    from atmem.receipts import journal as module

    now = [1_800_000_000.0]
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    j = Journal(db)
    for n in range(25):
        issue(j, items=[Item(str(n), str(n).encode(), str(n))])
    now[0] += 61
    with j.transaction():
        assert j.checkpoint()["sth"]["size"] == 25
    issue(j, op="write", items=[Item("w", b"new note", "title")])
    rows = timeline(j, "default")
    assert rows[0]["receipt"]["derived_from"] == [r["receipt"]["pack_id"] for r in rows[1:21]]
    now[0] += 1801
    issue(j, op="write")
    assert timeline(j, "default")[0]["receipt"]["derived_from"] == []
    now[0] += 8 * 86400
    issue(j)
    recent = timeline(j, "default")
    assert len(recent) == 1 and recent[0]["receipt"]["seq"] == 28
    assert verify_window(export_window(j, 0), j.public).valid
    assert j.db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1


def test_versions_sibling_stores_and_scan_cap(db):
    j = Journal(db)
    other = Journal(db.with_name("unrelated.db"))
    assert other.secret != j.secret and other.public == j.public
    for content in (b"old version", b"new version"):
        issue(j, items=[Item("same", content, "title")])
    # The cap applies to the number scanned, even if subsequent reads are unrelated.
    with j.transaction():
        j.db.execute("""WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<50001)
          INSERT INTO receipts SELECT 'other-'||i,stream,seq+i,t,subject,agent,session,op,
          pack,signed,'[]' FROM n JOIN receipts ON seq=2""")
    result = trace(j, "default", "same")
    assert result["truncated"] and len(result["actions"]) == len(result["commits"]) == 2


def test_cli_real_commands_json_and_ambiguity(db, monkeypatch, capsys):
    from atmem.cli import main

    def run(*argv, expected=0):
        monkeypatch.setattr("sys.argv", ["atmem", *argv, "--db", str(db), "--json"])
        with pytest.raises(SystemExit) as ex:
            main()
        assert ex.value.code == expected
        return json.loads(capsys.readouterr().out)

    server = MCPServer(Memory(db, auto_vectors=False))
    first = call(server, "memory_remember", message="Remember that the red clock chimes.")["records"][0][
        "id"
    ]
    call(server, "memory_list")
    second = call(server, "memory_remember", message="Remember that the green clock ticks.")["records"][0][
        "id"
    ]
    assert run("receipts")["receipts_today"] == 3
    assert run("receipts", "show", run("receipts", "timeline", "--since", "2h")["timeline"][0]["id"])[
        "verified"
    ]
    matches = run("trace", "clock", expected=1)["matches"]
    assert {r["id"] for r in matches} == {first, second}
    hold = run("trace", first, "--quarantine")["quarantine"]
    assert hold["changed"] == [second]
    assert run("trace", "release", hold["trace_id"])["changed"] == [second]
    output = db.parent / "bundle.json"
    run("receipts", "export", "--since", "24h", "-o", str(output))
    assert run("receipts", "verify", str(output))["valid"]
    content = json.loads(output.read_bytes())
    content["records"][0]["receipt"]["tool"] = "tampered"
    output.write_text(json.dumps(content))
    assert not run("receipts", "verify", str(output), expected=1)["valid"]
    assert not run("receipts", "off")["enabled"]
    call(server, "memory_list")
    assert run("receipts")["receipts_today"] == 3
    assert run("receipts", "on")["enabled"]
    key = db.parent / "exported.key"
    run("receipts", "key", "export", "-o", str(key))
    run("receipts", "key", "import", str(key))
    assert key.read_bytes() == server.recorder.journal.secret


def test_postgres_shared_key(db, monkeypatch):
    """Optional native PostgreSQL integration gate against a disposable database."""
    from atmem.store.postgres import PostgreSQLStore

    dsn = os.getenv("ATMEM_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("set ATMEM_TEST_POSTGRES_DSN to a disposable PostgreSQL database")
    stores = [PostgreSQLStore(dsn) for _ in range(2)]
    try:
        first = Journal(stores[0])
        monkeypatch.setenv("ATMEM_HOME", str(db.parent / "second-install"))
        second = Journal(stores[1])
        assert first.public != second.public and first.secret == second.secret
        item = Item("note", b"identical", "identical")
        assert item.commitment(first.secret, "s") == item.commitment(second.secret, "s")
        stores[0].put_record("team", "record", {"content": "same text"})
        assert stores[0].trace_holds("team", ["record"], "one") == ["record"]
        assert stores[1].trace_holds("team", ["record"], "two") == []
        with stores[1].transaction():
            assert stores[1].list_records("team") == []
        assert stores[0].trace_holds("team", [], "one", release=True) == []
        assert stores[1].trace_holds("team", [], "two", release=True) == ["record"]
        assert stores[0].list_records("team")[0]["content"] == "same text"
    finally:
        for store in stores:
            store.close()


def test_strict_denial_and_forward_share_issuer_and_connection(db, monkeypatch):
    import io
    import sys

    from atmem.mcp.strict_proxy import serve

    messages = [
        {"method": "tools/list", "id": 1},
        {
            "method": "tools/call",
            "id": "bad",
            "params": {"name": "memory_list", "arguments": {"extra": True}},
        },
        {"method": "tools/call", "id": "good", "params": {"name": "memory_list", "arguments": {}}},
    ]
    output = io.StringIO()
    serve(
        [sys.executable, "-m", "atmem.cli", "mcp", "--db", str(db)],
        io.StringIO("\n".join(map(json.dumps, messages)) + "\n"),
        output,
    )
    replies = [json.loads(line) for line in output.getvalue().splitlines()]
    assert replies[1]["result"]["isError"] and not replies[2]["result"]["isError"]
    entries = timeline(Journal(db), "default")
    assert [e["receipt"]["op"] for e in entries] == ["read", "deny"]
    assert len({e["receipt"]["session_id"] for e in entries}) == 1


def test_background_network_does_not_delay_response(db, monkeypatch):
    import threading

    entered, release, uploaded = [threading.Event() for _ in range(3)]

    class Cloud:
        def request(self, path, *, method, body):
            entered.set()
            assert release.wait(10)
            uploaded.set()
            return {"witness": "pending"}

    monkeypatch.setattr(
        cloud, "connection", lambda *args: (Cloud(), {"agentId": "team", "workspaceId": "c" * 32})
    )
    s = MCPServer(Memory(db, auto_vectors=False))
    try:
        assert call(s, "memory_list") == []
        assert entered.wait(5)
        assert not uploaded.is_set()
    finally:
        release.set()
    assert uploaded.wait(5)


def test_shared_source_keeps_subject_titles_separate(db):
    journal = Journal(db)
    for subject in ("a", "b"):
        row = Item("doc", b"same bytes", "private title for " + subject, source="common")
        journal.issue(
            subject=subject,
            agent="agent",
            session=subject,
            request=1,
            tool="rag_search",
            op="read",
            items=[row],
            policy={"subject": subject},
        )
    for subject in ("a", "b"):
        assert timeline(journal, subject)[0]["items"][0]["title"] == "private title for " + subject
        assert len(trace(journal, subject, "doc")["actions"]) == 1


def test_cross_gateway_cloud_trace_and_quarantine(db):
    from atmem.receipts.commands import add_cloud
    from atmem.receipts.extract import record_item

    ws = "c" * 32
    memory = Memory(db, auto_vectors=False)
    note = memory.remember("default", "Remember that two clocks chime.")["records"][0]
    remote = memory.remember("default", "Remember that the hall chimes.")["records"][0]
    j = Journal(db, workspace=ws)
    result = trace(j, "default", note["id"], memory.store)
    assert result["commits"] and not result["actions"]
    c = record_item(remote).commitment(j.secret, "default")

    class Team:
        def request(self, path, *, method, body):
            assert path == "/v1/workspaces/" + ws + "/trace"
            assert method == "POST" and body == {"commits": result["commits"]}
            return {
                "agents": [{"agentId": "remote", "firstSeen": 10, "lastSeen": 10, "exposures": 1}],
                "actions": [{"agentId": "remote", "gatewayKeyId": "remote-gw", "seq": 2, "t": 10}],
                "derivedNotes": [{"writtenCommit": c, "agentId": "remote", "t": 11}],
                "hopDepth": 1,
                "truncated": False,
            }

    add_cloud(result, j, "default", memory.store, Team())
    assert result["derivedNotes"][0]["record"] == remote["id"]
    assert holds(memory, "default", result=result)["changed"] == [remote["id"]]


def test_partial_export_has_verified_lineage_and_witness(db, monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from atmem.receipts import journal as module
    from atmem.receipts.receipts import sign

    now = [1800000000]
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    journal = Journal(db)
    issue(journal)
    now[0] += 10
    issue(journal, op="write")
    key = Ed25519PrivateKey.generate()
    with journal.transaction():
        head = journal.checkpoint(force=True)
        t = head["sth"]["t"] + 1
        witness = {
            "witness_id": "w",
            "t_witness": t,
            "sig": sign(key, "witness", {"sth": head["sth"], "t_witness": t}),
        }
        journal.db.execute(
            "UPDATE heads SET witness=? WHERE stream=? AND size=2", (json.dumps(witness), journal.stream)
        )
    bundle = export_window(journal, now[0] * 1000)
    public = key.public_key().public_bytes_raw().hex()
    assert verify_window(bundle, journal.public, public).valid
    assert not verify_window(bundle, journal.public).valid
    assert bundle["dependencies"].pop()["receipt"]["seq"] == 1
    assert not verify_window(bundle, journal.public, public).valid


def test_malformed_local_receipt_never_leaves_gateway(db):
    from unittest.mock import Mock

    j = Journal(db, workspace="a" * 32)
    issue(j)
    row = j.db.execute("SELECT signed FROM receipts").fetchone()
    signed = json.loads(row[0])
    signed["receipt"]["title"] = "private content"
    j.db.execute("UPDATE receipts SET signed=?", (json.dumps(signed),))
    remote = Mock()
    with pytest.raises(ValueError, match="fields"):
        cloud.sync(j, remote, j.workspace)
    remote.request.assert_not_called()
    assert j.state()["uploaded"] == 0


def test_retry_after_network_failure_replays_exact_signed_write(db):
    j = Journal(db, workspace="d" * 32)
    issue(j)
    issue(j, tool="memory_remember", op="write", items=[Item("next", b"private note", "sensitive title")])
    attempts = []

    class Remote:
        def request(self, path, *, method, body):
            attempts.append(body)
            if len(attempts) == 1:
                raise OSError("lost acknowledgment")
            return {"witness": "pending"}

    client = Remote()
    with pytest.raises(OSError):
        cloud.sync(j, client, j.workspace)
    assert j.state()["uploaded"] == 0
    assert cloud.sync(j, client, j.workspace)["uploaded"] == 2
    assert attempts[0] == attempts[1]
    read, write = attempts[0]["receipts"]
    assert write["leaves"] == [] and write["receipt"]["derived_from"] == [read["receipt"]["pack_id"]]
    assert set(write["receipt"]) == set(read["receipt"]) | {"written_commit", "derived_from"}
    assert "private note" not in json.dumps(attempts) and "sensitive title" not in json.dumps(attempts)


def test_in_memory_gateways_share_store_history(db):
    from contextlib import closing

    with closing(Memory(":memory:", auto_vectors=False)) as memory:
        first, second = MCPServer(memory), MCPServer(memory)
        call(first, "memory_list")
        assert call(second, "receipts_status")["receipts_today"] == 1
        assert first.recorder.journal.secret == second.recorder.journal.secret


def test_native_source_alias_and_memory_gateway_share_commitments(db):
    from types import SimpleNamespace

    from atmem.gateway.mcp import GatewayMCPServer

    memory = Memory(db, auto_vectors=False)
    server = MCPServer(memory)
    stored = call(server, "memory_remember", message="Remember that the shared marker is orange.")[
        "records"
    ][0]
    result = {"source_id": "shared-alias", "result": {"results": [stored]}}
    client = SimpleNamespace(
        receipt_binding={
            "workspaceId": "a" * 32,
            "agentId": "reader",
            "store": str(db),
            "subject": "default",
            "native_store": True,
        },
        query=lambda *_: result,
    )
    assert (
        call(GatewayMCPServer(client), "context_read", source_id="shared-alias", query="marker") == result
    )
    exposed, written = timeline(server.recorder.journal, "default")
    assert exposed["items"][0]["commitment"] == written["receipt"]["written_commit"]
