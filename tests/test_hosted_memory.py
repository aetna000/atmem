"""Memory kept on atmem.ai: two computers, one workspace. The stand-in server follows firebase/functions/src/hosted-memory.mjs."""
import json
import sqlite3
import time

import pytest

from atmem import hosted
from atmem.mcp.server import MCPServer
from atmem.memory import Memory

S, WS = hosted.SCOPE, "a" * 32
TEAL = "User's favourite colour is teal."


class Site:
    """atmem.ai's side: an ordered list of changes."""

    def __init__(self, limit=500):
        self.on, self.epoch, self.seq, self.rows, self.limit, self.down, self.calls = True, "e1", 0, {}, limit, False, []

    def request(self, path, *, method="GET", body=None, timeout=15):
        self.calls.append((method, path))
        if self.down:
            raise OSError("no network")
        assert path.startswith(f"/v1/workspaces/{WS}/memories")
        if not self.on:
            if method == "GET":
                return {"enabled": False}
            raise RuntimeError("off")
        if method == "GET":
            query = dict(part.split("=") for part in path.split("?")[1].split("&"))
            after = int(query["after"]) if query["epoch"] == self.epoch else 0
            rows = sorted((r for r in self.rows.values() if r["seq"] > after), key=lambda r: r["seq"])[:3]
            last = rows[-1]["seq"] if rows else self.seq
            return json.loads(json.dumps({"enabled": True, "epoch": self.epoch, "seq": self.seq, "records": rows, "next": last, "more": last < self.seq}))
        assert body["epoch"] == self.epoch and len(json.dumps(body)) < 200_000
        results = {}
        for record in body.get("forget", []):
            self._set(record, state="forgotten")
            results[record] = "forgotten"
        for item in json.loads(json.dumps(body.get("put", []))):
            row = self.rows.get(item["id"])
            if row and row["state"] != "active":
                results[item["id"]] = row["state"]
                continue
            old = []
            for record in item["replaces"]:
                while record and record not in old and record != item["id"]:
                    old.append(record)
                    record = (self.rows.get(record) or {}).get("replacedBy")
            states = {o: (self.rows.get(o) or {}).get("state") for o in old}
            if not row and "forgotten" in states.values():
                self._set(item["id"], state="forgotten")
                results[item["id"]] = "forgotten"
                continue
            live = [o for o in old if states[o] == "active"]
            if not row and not live and self.used() + 1 > self.limit:
                results[item["id"]] = "limit"
                continue
            named = [*(row or {}).get("replaces", []), *old, *(r for o in old for r in (self.rows.get(o) or {}).get("replaces", []))]
            self._set(item["id"], state="active", memory=item["memory"], blocked=item["blocked"], replaces=list(dict.fromkeys(named)))
            for record in live:
                self._set(record, state="replaced", replacedBy=item["id"])
            results[item["id"]] = "stored"
        return {"results": results, "seq": self.seq, "used": self.used(), "limit": self.limit}

    def _set(self, record, **value):
        self.seq += 1
        self.rows[record] = {"id": record, "seq": self.seq, **value}

    def used(self):
        return sum(r["state"] == "active" for r in self.rows.values())

    def texts(self):
        return sorted(r["memory"]["text"] for r in self.rows.values() if r["state"] == "active")


class Computer:
    def __init__(self, folder, site):
        folder.mkdir()
        self.memory = Memory(str(folder / "memories.db"), auto_vectors=False)
        self.link = hosted.Hosted(self.memory, site, WS)

    def add(self, text, **more):
        return self.memory.add(text, user_id=S, **more)["results"][0]["id"]

    def sync(self):
        return self.link.sync()

    def texts(self):
        return sorted(row["content"] for row in self.memory.list(S))


@pytest.fixture
def pair(tmp_path):
    site = Site()
    one, two = Computer(tmp_path / "one", site), Computer(tmp_path / "two", site)
    yield site, one, two
    one.memory.close()
    two.memory.close()


def level(*computers):
    for _ in range(3):
        for computer in computers:
            computer.sync()


def test_a_save_correction_block_and_forget_reach_the_other_computer(pair):
    site, one, two = pair
    record = one.add("My favourite colour is teal", metadata={"team": "design"}, agent_id="claude")
    for number in range(8):
        one.add(f"Fact number {number} is about topic {number}", infer=False)
    level(one, two)
    assert two.texts() == one.texts() == site.texts() and len(two.texts()) == 9
    copy = two.memory.store.get_record(S, record)
    original = one.memory.store.get_record(S, record)
    assert {k: copy[k] for k in ("created_at", "fact_key", "trust_tier", "source_type", "raw")} == \
        {k: original[k] for k in ("created_at", "fact_key", "trust_tier", "source_type", "raw")}
    assert two.memory.search("favourite colour", user_id=S)["results"][0]["id"] == record
    changed = two.memory.update(record, "My favourite colour is amber")["id"]
    level(two, one)
    assert any("amber" in text for text in one.texts()) and TEAL not in one.texts()
    one.memory.set_retrieval_excluded(S, changed, True, reason="wrong")
    level(one, two)
    assert changed in two.memory.store.excluded_record_ids(S)
    two.memory.set_retrieval_excluded(S, changed, False)
    level(two, one)
    assert changed not in one.memory.store.excluded_record_ids(S)
    one.memory.delete(changed)
    level(one, two)
    assert not any("favourite" in text for text in two.texts() + site.texts())
    assert two.memory.store.get_record(S, record)["content"] in (None, "")
    assert one.memory.verify(S)["valid"] and two.memory.verify(S)["valid"]
    calls = len(site.calls)
    assert one.sync()["sent"] == two.sync()["sent"] == 0 and len(site.calls) == calls + 2


def test_changes_made_apart_end_the_same_everywhere(pair):
    site, one, two = pair
    record = one.add("My favourite colour is teal")
    level(one, two)
    one.memory.update(record, "My favourite colour is amber")
    time.sleep(0.002)
    two.memory.update(record, "My favourite colour is green")
    one.add("The office is in Perth", infer=False)
    two.add("The office is in Perth", infer=False)
    one.add("My name is Alice")
    time.sleep(0.002)
    two.add("My name is Alicia")
    level(one, two)
    assert one.texts() == two.texts() == site.texts()
    assert sum("colour" in text for text in one.texts()) == 1 and one.texts().count("The office is in Perth") == 1
    assert sum("name" in text.lower() for text in one.texts()) == 1 and any("Alicia" in text for text in one.texts())


def test_a_correction_holds_when_the_computers_clocks_disagree(pair):
    site, one, two = pair
    record = one.add("My favourite colour is teal")
    level(one, two)
    for number, colour in enumerate(("amber", "green")):  # Corrected twice where the clock is a year behind.
        memory = {**site.rows[record]["memory"], "text": f"User's favourite colour is {colour}.", "created_at": f"2025-01-0{number + 1}T00:00:00.000Z"}
        site.request(f"/v1/workspaces/{WS}/memories", method="POST", body={"epoch": site.epoch, "put": [
            {"id": f"rec_site{number}", "memory": memory, "replaces": [record], "blocked": False}]})
        record = f"rec_site{number}"
    level(one, two)
    assert one.texts() == two.texts() == site.texts() == ["User's favourite colour is green."]
    two.memory.delete(record)
    level(two, one)
    assert one.texts() == two.texts() == site.texts() == []


def test_forgetting_wins_over_a_change_made_elsewhere(pair):
    site, one, two = pair
    record = one.add("My favourite colour is teal")
    level(one, two)
    one.memory.delete(record)
    two.memory.update(record, "My favourite colour is amber")
    level(one, two)
    assert one.texts() == two.texts() == site.texts() == []


def test_the_plan_limit_keeps_new_memories_here_and_says_so(pair):
    site, one, two = pair
    site.limit = 2
    ids = [one.add(f"Fact number {n} is about topic {n}", infer=False) for n in range(4)]
    report = one.sync()
    assert (report["sent"], report["only_here"], report["limit"]) == (2, 2, 2) and "limit of 2 memories" in one.link.problem
    assert len(one.texts()) == 4
    one.memory.delete(ids[0])
    one.memory.store._conn.execute("UPDATE hosted_memory_records SET tried = 0")
    assert one.sync()["only_here"] == 1 and len(site.texts()) == 2


def test_no_network_never_stops_memory_and_everything_is_sent_later(pair):
    site, one, two = pair
    one.sync()
    site.down = True
    one.add("My favourite colour is teal")
    one.link.after_change()
    calls = len(site.calls)
    one.link.before_search()
    assert len(site.calls) == calls and one.texts() == [TEAL]
    site.down, one.link._wait_until = False, 0
    one.link.before_search()
    level(two)
    assert two.texts() == [TEAL]


def test_turning_it_off_keeps_memory_here_and_on_again_shares_it(pair):
    site, one, two = pair
    gone = one.add("Forget me later please, this is old", infer=False)
    one.add("My favourite colour is teal")
    level(one, two)
    assert hosted.is_hosted(one.memory)
    site.on = False
    assert one.sync()["enabled"] is False and not hosted.is_hosted(one.memory) and len(one.texts()) == 2
    one.memory.delete(gone)
    site.on, site.epoch, site.seq, site.rows = True, "e2", 0, {}
    level(two, one, two)
    assert one.texts() == two.texts() == site.texts() == [TEAL]


def test_an_agent_uses_it_only_when_the_owner_turned_it_on(pair, monkeypatch, tmp_path):
    site, one, two = pair

    class Guard:
        path, policy, binding = tmp_path / "connection.json", {}, {"agentId": "claude"}

        def check(self, scope, **_):
            return 65536

    monkeypatch.setattr(hosted.Hosted, "open", classmethod(lambda cls, memory, path: cls(memory, site, WS)))
    server = MCPServer(one.memory, default_subject=S, tool_set="core")
    server._link_reported = True

    def call(name, **arguments):
        return server._call_tool(1, name, arguments)["result"]["content"]

    server.governance_guard = Guard()
    call("add_memory", content="My favourite colour is teal")
    assert site.calls == [] and "atmem.ai account" not in server._instructions()
    with pytest.raises(sqlite3.OperationalError):
        one.memory.store._conn.execute("SELECT 1 FROM hosted_memory")
    Guard.policy = {"hostedMemory": True}
    call("search_memory", query="favourite colour")
    assert site.texts() == [TEAL] and "atmem.ai account" in server._instructions()
    level(two)
    two.memory.update(two.memory.list(S)[0]["id"], "My favourite colour is amber")
    level(two)
    server._hosted_link.db.execute("UPDATE hosted_memory SET checked = 0")
    assert "amber" in call("search_memory", query="favourite colour")[0]["text"]
    site.limit = 1
    reply = call("add_memory", content="The office is in Perth")
    assert "limit of 1 memories" in reply[-1]["text"] and len(call("add_memory", content="The dog is called Rex")) == 1


def test_forgetting_works_while_another_memory_waits_to_be_indexed(tmp_path):
    """A memory that just arrived from another computer is not in the search index yet."""
    from atmem.semantic import HashingEmbedder, SemanticIndex, default_index_path

    memory = Memory(tmp_path / "memories.db")
    try:
        fields = {"subject_id": S, "source_type": "user_message", "trust_tier": "trusted_user", "source_session_id": None, "source_turn_id": None,
                  "episode_id": None, "confidence": None, "scope": "user_note"}
        old = memory.store.insert_record(content="The office alarm code changes every March", **fields)
        index = SemanticIndex(default_index_path(memory.store.path), policy=memory.policy)
        index.build(memory, S, HashingEmbedder(dimensions=64))
        index.close()
        memory.store.insert_record(content="The team lunch is on Thursdays", record_id="rec_waiting", **fields)
        receipt = memory.forget_records(S, [old])["receipt"]
        assert receipt["semantic_index_cleanup"]["verified_absent"]
        assert [r["id"] for r in memory.store.list_records(S, statuses=("active",))] == ["rec_waiting"]
    finally:
        memory.close()
