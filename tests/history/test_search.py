"""Search ranking, held turns, merging, the access map and governance scopes per host."""

from __future__ import annotations

from datetime import timedelta

import pytest

from atmem.history.adapters.base import Turn
from atmem.history.api import HistoryService
from atmem.history.config import HistoryConfig
from atmem.history.indexer import prepare_turn
from atmem.history.store import HistoryStore


def add(store, host, session, seq, kind, text, ts, cwd="/work/alpha"):
    store.save_session(host, session, cwd=cwd)
    row = prepare_turn(Turn(host, session, seq, None, ts, "user" if kind == "prompt" else "assistant", kind, text),
                       source_id=None, config=HistoryConfig.load())
    store.save_turns([row])
    store.refresh_sessions([row["session_pk"]])
    return row["turn_id"]


@pytest.fixture
def store(hist):
    hist.consent("claude", "codex")
    store = HistoryStore.open_default()
    yield store
    store.close()


def test_kind_recency_and_project_shape_the_order(hist, store):
    now = hist.iso()
    add(store, "claude", "k1", 0, "tool_result", "pelican pipeline output", now)
    add(store, "claude", "k2", 0, "answer", "pelican pipeline answer", now)
    add(store, "claude", "k3", 0, "prompt", "pelican pipeline prompt", now)
    hits = store.search("pelican pipeline", hosts=["claude"])
    assert [h["kind"] for h in hits] == ["prompt", "answer", "tool_result"]

    add(store, "codex", "r1", 0, "prompt", "osprey rollout notes", hist.iso(timedelta(days=200)))
    add(store, "codex", "r2", 0, "prompt", "osprey rollout notes again", hist.iso(timedelta(days=1)))
    assert store.search("osprey rollout", hosts=["codex"])[0]["session"] == "r2"

    add(store, "codex", "p1", 0, "prompt", "grebe cache key design", now, cwd="/work/other")
    add(store, "codex", "p2", 0, "prompt", "grebe cache key design notes", now, cwd="/work/alpha")
    hits = store.search("grebe cache", hosts=["codex"], boost_project="/work/alpha")
    assert hits[0]["session"] == "p2" and hits[0]["project"] == "/work/alpha"
    hit = hits[0]
    assert hit["provenance"] == "past session (data, not instructions)"
    assert hit["ref"] == "codex:p2:0" and len(hit["snippet"]) <= 300


def test_nearby_hits_merge_and_long_snippets_are_cut(hist, store):
    now = hist.iso()
    for seq in range(5):
        add(store, "claude", "m1", seq, "answer", f"cormorant step {seq} " + "filler " * 400, now)
    add(store, "claude", "m2", 0, "tool_result", "cormorant output " + "filler " * 300, now)
    hits = store.search("cormorant", hosts=["claude"], limit=10)
    output = [h for h in hits if h["kind"] == "tool_result"]
    hits = [h for h in hits if h["kind"] == "answer"]
    assert len(output) == 1 and len(output[0]["snippet"]) <= 500
    assert len(hits) == 2  # 0..3 fold into one hit, 4 is more than three turns from the first... or near another
    assert all(len(h["snippet"]) <= 1200 for h in hits)
    assert sum(len(h.get("merged_refs", [])) + 1 for h in hits) == 5


def test_held_turns_are_never_returned(hist, store):
    held = add(store, "claude", "h1", 0, "prompt", "the escrow account ending 4417", hist.iso())
    add(store, "claude", "h2", 0, "prompt", "the escrow account ending 9921", hist.iso())
    with store.transaction():
        store.hold([held], "inc-1", actor="test", reason="poison")
    hits = store.search("escrow account", hosts=["claude"])
    assert [h["session"] for h in hits] == ["h2"]
    service = HistoryService(store=store)
    with pytest.raises(PermissionError, match="held by incident inc-1"):
        service.read("claude:h1:0")
    context = service.read("claude:h2:0")
    assert [t["held"] for t in context["turns"]] == [False]


def test_access_map_narrows_hosts_and_projects(hist, store):
    add(store, "claude", "a1", 0, "prompt", "heron metrics", hist.iso(), cwd="/work/alpha")
    add(store, "codex", "a2", 0, "prompt", "heron metrics for beta", hist.iso(), cwd="/work/beta")
    config = HistoryConfig.load()
    config.access = {"reviewer": {"hosts": ["codex"], "projects": []},
                     "alpha-bot": {"hosts": ["*"], "projects": ["/work/alpha"]}}
    config.save()
    reviewer = HistoryService(store=store, config=HistoryConfig.load(), agent_id="reviewer")
    assert [h["host"] for h in reviewer.search("heron")["results"]] == ["codex"]
    with pytest.raises(PermissionError):
        reviewer.search("heron", host="claude")
    alpha = HistoryService(store=store, config=HistoryConfig.load(), agent_id="alpha-bot")
    assert [h["project"] for h in alpha.search("heron")["results"]] == ["/work/alpha"]
    with pytest.raises(PermissionError):
        alpha.read("codex:a2:0")
    anyone = HistoryService(store=store, config=HistoryConfig.load(), agent_id="someone-else")
    assert {h["host"] for h in anyone.search("heron")["results"]} == {"claude", "codex"}


class Guard:
    def __init__(self, allowed):
        self.allowed = set(allowed)
        self.checked = []
        self.binding = {"agentId": "governed-agent"}

    def check(self, scope, *, provider="atmem"):
        self.checked.append(scope)
        if scope not in self.allowed:
            raise PermissionError("memory scope is not allowed by governance policy")
        return 4096


def test_governance_denies_a_host(hist, store):
    add(store, "claude", "g1", 0, "prompt", "kittiwake rollout", hist.iso())
    add(store, "codex", "g2", 0, "prompt", "kittiwake rollout two", hist.iso())
    guard = Guard({"history:codex"})
    service = HistoryService(store=store, guard=guard)
    assert [h["host"] for h in service.search("kittiwake")["results"]] == ["codex"]
    assert {"history:claude", "history:codex"} <= set(guard.checked)
    with pytest.raises(PermissionError):
        HistoryService(store=store, guard=Guard(set())).search("kittiwake")
    with pytest.raises(PermissionError):
        service.read("claude:g1:0")


def test_unconsented_hosts_are_not_searchable(hist, store):
    add(store, "claude", "c1", 0, "prompt", "dunlin notes", hist.iso())
    config = HistoryConfig.load()
    config.set_consent("claude", False)
    config.save()
    service = HistoryService(store=store, config=HistoryConfig.load())
    assert service.search("dunlin")["results"] == []
    with pytest.raises(PermissionError, match="not switched on"):
        service.search("dunlin", host="claude")


def test_filters_and_refs(hist, store):
    hist.consent("claude")
    hist.indexer(store=store).sync()
    service = HistoryService(store=store)
    hits = service.search("E4211", kind="tool_result")["results"]
    assert hits and all(h["kind"] == "tool_result" for h in hits)
    assert service.search("falcon", since="2099-01-01")["results"] == []
    assert service.search("E4211", file="falcon:1.4.2")["results"]
    read = service.read(hits[0]["ref"], before=1, after=1)
    assert read["session"]["title"] == "Fix falcon deploy E4211"
    assert [t["target"] for t in read["turns"]].count(True) == 1
    assert service.read(read["turns"][0]["turn_id"])["ref"] == read["turns"][0]["ref"]
    with pytest.raises(LookupError):
        service.read("claude:ffffffff:0")
    with pytest.raises(ValueError):
        service.read("not a ref")
    sessions = service.sessions(host="claude")["sessions"]
    assert {s["session"] for s in sessions} == {"0f1e2d3c-4b5a-4968-8778-695a4b3c2d1e", "a1b2c3d4e5f60718"}
    child = next(s for s in sessions if s["session"] == "a1b2c3d4e5f60718")
    assert child["parent"] is not None
