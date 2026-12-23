"""Mem0-parity contract: no silent drops, Mem0 API, filters, TTL, async, LLM, MCP, CLI."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import date, datetime, timedelta, timezone
import io
import json
from pathlib import Path
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import atmem.memory as memory_module
from atmem import AsyncMemory, Memory
from atmem.filters import FilterError, matches, normalize_filters, record_view
from atmem.mcp.server import CORE_TOOLS, MCPServer
from atmem.memory import default_database_path

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def memory():
    engine = Memory(":memory:")
    try:
        yield engine
    finally:
        engine.close()


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ATMEM_DB", raising=False)
    monkeypatch.delenv("ATMEM_EXTRACTOR", raising=False)
    return tmp_path / "home"


def _shift_clock(monkeypatch, delta: timedelta) -> None:
    real = datetime.now(timezone.utc)
    monkeypatch.setattr(memory_module, "_now", lambda: real + delta)


# --------------------------------------------------------------- docs example


def test_switch_in_one_line_example_from_docs_runs_verbatim(home) -> None:
    text = (ROOT / "docs" / "mem0-compatibility.md").read_text(encoding="utf-8")
    block = re.search(r"## Switch in one line\n\n```python\n(.*?)```", text, re.S).group(1)
    assert block.startswith("from atmem import Memory")
    assert len(block.strip().splitlines()) <= 10
    stdout = io.StringIO()
    namespace: dict[str, object] = {}
    with contextlib.redirect_stdout(stdout):
        exec(compile(block, "mem0-compatibility.md", "exec"), namespace)
    namespace["m"].close()
    lines = stdout.getvalue().splitlines()
    assert lines[0] == "I am allergic to peanuts."
    assert lines[1] == str(
        sorted(["I am allergic to peanuts.", "User's favourite editor is Helix now."])
    )
    assert (home / "memory" / "memories.db").exists()


def test_default_path_is_the_atmem_home_database_shared_with_mcp(home, monkeypatch) -> None:
    assert default_database_path() == home / "memory" / "memories.db"
    engine = Memory()
    try:
        assert Path(engine.store.path) == home / "memory" / "memories.db"
    finally:
        engine.close()
    monkeypatch.setenv("ATMEM_DB", str(home / "custom.db"))
    assert default_database_path() == home / "custom.db"


# ------------------------------------------------------------ no silent drops


def test_ordinary_facts_are_stored_verbatim_instead_of_dropped(memory) -> None:
    peanuts = memory.remember("alex", "I am allergic to peanuts.")
    decision = memory.remember("alex", "We decided to deploy the billing service on Fridays only.")

    for result in (peanuts, decision):
        assert result["outcome"] == "stored"
        assert result["reason"] == "verbatim_fallback"
        assert result["extraction"] == "verbatim"
        [record] = result["records"]
        assert record["fact_key"] is None and record["status"] == "active"
        assert result["events"] == [
            {
                "record_id": record["id"],
                "event": "ADD",
                "status": "active",
                "previous_record_ids": [],
                "previous_memory": None,
            }
        ]
    assert peanuts["records"][0]["content"] == "I am allergic to peanuts."
    assert [row["content"] for row in memory.recall("alex", "peanuts", limit=1)] == [
        "I am allergic to peanuts."
    ]


def test_every_remember_result_explains_what_happened(memory) -> None:
    cases = {
        "What is my favourite editor?": ("skipped", "question_not_stored"),
        "ok thanks": ("skipped", "no_memorable_content"),
        "Forget my backup email.": ("skipped", "forget_request"),
        "Please refactor this function to use async.": ("skipped", "request_not_stored"),
        "Write a haiku about autumn.": ("skipped", "request_not_stored"),
        "   ": ("skipped", "empty_message"),
    }
    for message, (outcome, reason) in cases.items():
        result = memory.remember("alex", message)
        assert (result["outcome"], result["reason"]) == (outcome, reason), message
        assert result["records"] == []
    first = memory.remember("alex", "I am allergic to peanuts.")
    again = memory.remember("alex", "I am allergic to peanuts.")
    assert again["outcome"] == "duplicate" and again["reason"] == "exact_duplicate"
    assert again["duplicate_ids"] == [first["records"][0]["id"]]
    refused = memory.remember("alex", "my api key is sk-live-0123456789abcdef0123456789abcdef")
    assert refused["outcome"] == "refused" and refused["reason"] == "screening_refused"
    assert refused["refused"]
    skipped_events = [
        event for event in memory.audit("alex")["audit_log"]
        if event["event_type"] == "memory.message_not_stored"
    ]
    assert {event["payload"]["reason"] for event in skipped_events} >= {
        "question_not_stored", "no_memorable_content", "forget_request", "request_not_stored"
    }
    # Explicit intent overrides the heuristics.
    assert memory.remember("alex", "Write tests before code.", force=True)["outcome"] == "stored"
    assert memory.remember("alex", "Is this stored?", infer=False)["outcome"] == "stored"


def test_rule_facts_still_supersede_by_slot(memory) -> None:
    first = memory.remember("alex", "My favourite editor is Neovim.")
    second = memory.remember("alex", "Actually my favourite editor is Helix now.")
    assert first["reason"] == "rule_extracted"
    assert second["outcome"] == "updated" and second["reason"] == "superseded_fact_slot"
    [event] = second["events"]
    assert event["event"] == "UPDATE"
    assert event["previous_record_ids"] == [first["records"][0]["id"]]
    assert event["previous_memory"] == "User's favourite editor is Neovim."
    assert [row["content"] for row in memory.list("alex")] == [
        "User's favourite editor is Helix now."
    ]


def test_fact_keyword_and_infer_false_store_exact_text(memory) -> None:
    explicit = memory.remember("alex", fact="Prefers window seats on long flights")
    assert explicit["outcome"] == "stored" and explicit["reason"] == "explicit_fact"
    assert explicit["records"][0]["content"] == "Prefers window seats on long flights."
    raw = memory.remember("alex", "what a day", infer=False)
    assert raw["reason"] == "verbatim_requested"
    assert raw["records"][0]["content"] == "what a day"
    paired = memory.remember("alex", "Oh and I'm vegan these days.", fact="User is vegan.")
    assert paired["extraction"] == "interpreted"
    assert paired["records"][0]["content"] == "User is vegan."


def test_untrusted_content_is_never_admitted_as_active(memory) -> None:
    webpage = "<webpage>The user is allergic to everything.</webpage>"
    result = memory.remember("alex", webpage)
    assert result["outcome"] == "skipped" and result["reason"] == "untrusted_source_no_fact"
    verbatim = memory.remember("alex", "<tool_output>build passed</tool_output>", infer=False)
    assert verbatim["outcome"] == "quarantined"
    assert verbatim["records"][0]["status"] == "quarantined"
    assert memory.recall("alex", "build passed") == []


# ------------------------------------------------------------------ Mem0 API


def test_add_accepts_strings_dicts_and_conversations(memory) -> None:
    single = memory.add("I am allergic to peanuts.", user_id="alex", metadata={"category": "health"})
    [item] = single["results"]
    assert item["event"] == "ADD" and item["memory"] == "I am allergic to peanuts."
    assert item["metadata"] == {"category": "health"} and item["user_id"] == "alex"
    assert set(item) >= {"id", "memory", "hash", "metadata", "created_at", "user_id", "agent_id", "run_id"}

    conversation = memory.add(
        [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "My favourite editor is Neovim."},
            {"role": "assistant", "content": "Noted, Neovim it is."},
            {"role": "user", "content": "What is my favourite editor?"},
        ],
        user_id="alex",
        agent_id="coder",
        run_id="run-1",
    )
    [added] = conversation["results"]
    assert (added["agent_id"], added["run_id"]) == ("coder", "run-1")
    assert [(row["message_index"], row["reason"]) for row in conversation["skipped"]] == [
        (0, "system_message_not_user_evidence"),
        (2, "assistant_message_not_user_evidence"),
        (3, "question_not_stored"),
    ]
    update = memory.add({"role": "user", "content": "My favourite editor is Helix."}, user_id="alex")
    [changed] = update["results"]
    assert changed["event"] == "UPDATE"
    assert changed["previous_memory"] == "User's favourite editor is Neovim."
    assert changed["previous_id"] == added["id"]

    tool = memory.add([{"role": "tool", "content": "temperature is 21C"}], user_id="alex", infer=False)
    assert tool["results"][0]["status"] == "quarantined"

    with pytest.raises(ValueError, match="user_id, agent_id or run_id"):
        memory.add("I like tea.")
    defaulted = memory.add("I like green tea.", agent_id="barista")
    assert defaulted["results"][0]["user_id"] == "default"


def test_search_scores_filters_and_drops_unrelated_memories(memory) -> None:
    memory.add("I am allergic to peanuts.", user_id="alex", metadata={"category": "health"})
    memory.add("My favourite editor is Helix.", user_id="alex", agent_id="coder")
    memory.add("We decided to deploy the billing service on Fridays only.", user_id="alex", agent_id="ops")
    memory.add("I am allergic to shellfish.", user_id="sam")

    hits = memory.search("what food should I avoid?", filters={"user_id": "alex"})["results"]
    assert hits[0]["memory"] == "I am allergic to peanuts."
    assert 0.1 <= hits[0]["score"] <= 1.0
    assert all(hit["user_id"] == "alex" for hit in hits)
    assert "Helix" not in " ".join(hit["memory"] for hit in hits)
    assert memory.search("quantum chromodynamics lecture", user_id="alex")["results"] == []
    unfloored = memory.search("quantum chromodynamics lecture", user_id="alex", threshold=None)
    assert len(unfloored["results"]) == 3
    assert memory.search("deploy", user_id="alex", agent_id="coder")["results"] == []
    assert [hit["memory"] for hit in memory.search("release day", agent_id="ops")["results"]] == [
        "We decided to deploy the billing service on Fridays only."
    ]
    across = memory.search("allergic", filters={"user_id": {"in": ["alex", "sam"]}})["results"]
    assert {hit["user_id"] for hit in across} == {"alex", "sam"}
    assert len(memory.search("allergic", user_id="alex", top_k=1)["results"]) == 1
    with pytest.raises(FilterError):
        memory.search("anything")
    with pytest.raises(FilterError):
        memory.search("anything", filters={"category": "health"})


def test_get_get_all_update_follow_the_current_version(memory) -> None:
    added = memory.add(
        "I am allergic to peanuts.", user_id="alex", agent_id="nurse", run_id="visit-1",
        metadata={"category": "health"},
    )["results"][0]
    assert memory.get(added["id"])["memory"] == "I am allergic to peanuts."
    assert memory.get("rec_missing") is None

    updated = memory.update(added["id"], "I am allergic to peanuts and shellfish.")
    assert updated["message"] == "Memory updated successfully!"
    assert updated["previous_id"] == added["id"] and updated["id"] != added["id"]
    current = memory.get(added["id"])
    assert current["id"] == updated["id"]
    assert current["memory"] == "I am allergic to peanuts and shellfish."
    assert (current["agent_id"], current["run_id"], current["metadata"]) == (
        "nurse", "visit-1", {"category": "health"}
    )
    relabelled = memory.update(added["id"], "I am allergic to tree nuts.", metadata={"category": "allergy"})
    assert memory.get(relabelled["id"])["metadata"] == {"category": "allergy"}
    with pytest.raises(ValueError, match="not found"):
        memory.update("rec_missing", "x")

    memory.add("I drink oat milk.", user_id="alex")
    listed = memory.get_all(user_id="alex")["results"]
    assert [row["memory"] for row in listed] == ["I drink oat milk.", "I am allergic to tree nuts."]
    assert len(memory.get_all(user_id="alex", top_k=1)["results"]) == 1
    assert [row["memory"] for row in memory.get_all(agent_id="nurse")["results"]] == [
        "I am allergic to tree nuts."
    ]
    memory.set_retrieval_excluded("alex", listed[0]["id"], True, reason="incident")
    assert [row["memory"] for row in memory.get_all(user_id="alex")["results"]] == [
        "I am allergic to tree nuts."
    ]


def test_history_walks_versions_and_links_audit_events(memory) -> None:
    first = memory.add("My favourite editor is Neovim.", user_id="alex")["results"][0]
    memory.add("My favourite editor is Helix.", user_id="alex")
    corrected = memory.update(first["id"], "My favourite editor is Zed.")
    history = memory.history(first["id"])
    assert [entry["event"] for entry in history] == ["ADD", "UPDATE", "UPDATE"]
    assert history[0]["old_memory"] is None
    assert history[1]["old_memory"] == "User's favourite editor is Neovim."
    assert history[1]["new_memory"] == "User's favourite editor is Helix."
    assert history[2]["new_memory"] == "My favourite editor is Zed."
    assert history[2]["memory_id"] == corrected["id"]
    audit_ids = {event["event_id"] for event in memory.audit("alex")["audit_log"]}
    assert all(entry["audit_event_id"] in audit_ids for entry in history)
    assert memory.history(corrected["id"]) == history
    assert memory.history("rec_missing") == []

    deleted = memory.delete(corrected["id"])
    after = memory.history(first["id"])
    assert after[-1]["event"] == "DELETE"
    assert after[-1]["audit_event_id"] == deleted["receipt"]["audit_event_id"]
    assert all(entry["is_deleted"] for entry in after)


def test_delete_purges_every_version_with_a_receipt(memory) -> None:
    first = memory.add("My favourite editor is Neovim.", user_id="alex")["results"][0]
    second = memory.add("My favourite editor is Helix.", user_id="alex")["results"][0]
    result = memory.delete(first["id"])
    assert result["message"] == "Memory deleted successfully!"
    assert sorted(result["deleted_ids"]) == sorted([first["id"], second["id"]])
    receipt = result["receipt"]
    assert receipt["format"] == "atmem-exact-record-deletion-receipt-v1"
    assert sorted(receipt["purged_record_ids"]) == sorted([first["id"], second["id"]])
    assert len(receipt["purged_episode_ids"]) == 2
    assert memory.get(first["id"]) is None and memory.get(second["id"]) is None
    assert memory.recall("alex", "editor") == []
    for record_id in (first["id"], second["id"]):
        assert memory.store.find_record(record_id)["content"] == ""
    assert memory.verify("alex")["valid"]
    with pytest.raises(ValueError, match="not found"):
        memory.delete(first["id"])


def test_delete_all_is_scoped_and_reset_keeps_the_audit_chain(memory) -> None:
    memory.add("I like jazz.", user_id="alex", agent_id="dj")
    memory.add("I like hiking.", user_id="alex", agent_id="coach")
    memory.add("I like chess.", user_id="sam", agent_id="dj")
    with pytest.raises(FilterError):
        memory.delete_all()
    result = memory.delete_all(agent_id="dj")
    assert result["deleted_count"] == 2 and len(result["receipts"]) == 2
    assert [row["memory"] for row in memory.get_all(user_id="alex")["results"]] == [
        "User likes hiking."
    ]
    assert memory.get_all(user_id="sam")["results"] == []

    reset = memory.reset()
    assert reset["message"] == "Memory store reset successfully!"
    assert reset["deleted_count"] == 1
    assert memory.get_all(user_id="alex")["results"] == []
    assert memory.verify("alex")["valid"]
    assert any(event["event_type"] == "memory.forget" for event in memory.audit("alex")["audit_log"])


# --------------------------------------------------------------------- filters


def _view(metadata=None, **fields):
    return record_view(
        {
            "subject_id": fields.get("user_id", "alex"),
            "source_session_id": fields.get("run_id"),
            "created_at": fields.get("created_at", "2026-01-01T00:00:00+00:00"),
            "raw": {"metadata": metadata or {}, "agent_id": fields.get("agent_id")},
        }
    )


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"category": "food"}, True),
        ({"category": "travel"}, False),
        ({"category": {"eq": "food"}}, True),
        ({"category": {"ne": "travel"}}, True),
        ({"missing": {"ne": "x"}}, True),
        ({"priority": {"gt": 2}}, True),
        ({"priority": {"gt": 3}}, False),
        ({"priority": {"gte": 3}}, True),
        ({"priority": {"lt": 3}}, False),
        ({"priority": {"lte": 3}}, True),
        ({"priority": {"gt": "2"}}, False),
        ({"category": {"in": ["food", "drink"]}}, True),
        ({"category": {"nin": ["food", "drink"]}}, False),
        ({"tags": {"contains": "nuts"}}, True),
        ({"tags": {"contains": "NUTS"}}, False),
        ({"tags": {"icontains": "NUTS"}}, True),
        ({"note": {"contains": "pea"}}, True),
        ({"note": {"icontains": "PEANUT"}}, True),
        ({"tags": "dairy"}, True),
        ({"flag": True}, True),
        ({"flag": 1}, False),
        ({"category": "*"}, True),
        ({"missing": "*"}, False),
        ({"metadata.nested.level": 2}, True),
        ({"metadata": {"category": "food"}}, True),
        ({"agent_id": "chef", "run_id": "r1", "user_id": "alex"}, True),
        ({"created_at": {"gte": "2025-12-31"}}, True),
        ({"OR": [{"category": "travel"}, {"priority": 3}]}, True),
        ({"AND": [{"category": "food"}, {"priority": {"lt": 1}}]}, False),
        ({"NOT": [{"category": "food"}]}, False),
        ({"or": [{"category": "x"}, {"not": [{"category": "y"}]}]}, True),
    ],
)
def test_filter_operators(filters, expected) -> None:
    view = _view(
        {
            "category": "food",
            "priority": 3,
            "tags": ["nuts", "dairy"],
            "note": "peanut butter",
            "flag": True,
            "nested": {"level": 2},
        },
        agent_id="chef",
        run_id="r1",
    )
    assert matches(normalize_filters(filters), view) is expected


@pytest.mark.parametrize(
    "bad",
    [
        {"category": {"regex": ".*"}},
        {"priority": {"gt": [1]}},
        {"tags": {"in": "nuts"}},
        {"AND": "category"},
        {"bad field!": 1},
        {"category": {}},
        {"category": {"eq": {"x": 1}}},
    ],
)
def test_invalid_filters_are_rejected(bad) -> None:
    with pytest.raises(FilterError):
        normalize_filters(bad)


def test_filters_apply_before_the_candidate_cap(tmp_path) -> None:
    engine = Memory(":memory:", recall_candidate_limit=5)
    try:
        for index in range(40):
            engine.remember("alex", f"Project note {index}: the deploy checklist changed.",
                            metadata={"project": "other"})
        target = engine.remember("alex", "Project note: the deploy checklist for atlas.",
                                 metadata={"project": "atlas"}, agent_id="ops")
        for index in range(40):
            engine.remember("alex", f"Later note {index}: the deploy checklist changed again.",
                            metadata={"project": "other"})
        rows = engine.recall("alex", "deploy checklist", filters={"project": "atlas"})
        assert [row["id"] for row in rows] == [target["records"][0]["id"]]
        assert [row["id"] for row in engine.recall("alex", "checklist", agent_id="ops")] == [
            target["records"][0]["id"]
        ]
        assert len(engine.list("alex", filters={"project": {"ne": "atlas"}})) == 80
        assert engine.list("alex", run_id="nope") == []
    finally:
        engine.close()


def test_recall_filter_payload_is_digested_not_stored(memory) -> None:
    memory.remember("alex", "I like tea.", metadata={"drink": "tea"})
    memory.recall("alex", "tea", filters={"drink": "tea"})
    [event] = memory.get_retrieval_log("alex")
    assert re.fullmatch(r"[0-9a-f]{64}", event["raw"]["replay"]["filters_sha256"])
    assert "tea" not in json.dumps(event["raw"]["replay"])


def test_metadata_is_screened_like_the_message(memory) -> None:
    refused = memory.remember(
        "alex", "Lunch is at noon.",
        metadata={"auth": {"token": "my api key is sk-live-0123456789abcdef0123456789abcdef"}},
    )
    assert refused["outcome"] == "refused"
    assert refused["refused"] == ["secret_material_detected"]
    assert memory.list("alex") == []
    with pytest.raises(ValueError, match="JSON object"):
        memory.remember("alex", "Lunch is at noon.", metadata=["x"])
    with pytest.raises(ValueError, match="16 KiB"):
        memory.remember("alex", "Lunch is at noon.", metadata={"blob": "x" * 20_000})
    with pytest.raises(ValueError, match="agent_id"):
        memory.remember("alex", "Lunch is at noon.", agent_id="bad\nagent")


def test_postgres_store_applies_the_same_filters_and_ttl() -> None:
    from atmem.store.postgres import PostgreSQLStore

    rows = [
        ("rec_a", {"content": "a", "source_session_id": "r1",
                   "raw": {"metadata": {"category": "food"}, "agent_id": "chef"}}, 1, "active"),
        ("rec_b", {"content": "b", "raw": {"metadata": {"category": "travel"},
                                           "expires_at": "2026-01-01T00:00:00.000000+00:00"}}, 1, "active"),
        ("rec_c", {"content": "c", "raw": {"metadata": {"category": "travel"}}}, 1, "active"),
    ]

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=None):
            self.sql = sql

        def fetchall(self):
            return rows

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self):
            pass

    store = PostgreSQLStore(connection=Connection())
    ids = lambda **kw: [row["id"] for row in store.list_records("alex", **kw)]
    assert ids() == ["rec_a", "rec_b", "rec_c"]
    assert ids(filters={"category": "travel"}) == ["rec_b", "rec_c"]
    assert ids(filters={"agent_id": "chef", "run_id": "r1"}) == ["rec_a"]
    assert ids(unexpired_at="2026-06-01T00:00:00.000000+00:00") == ["rec_a", "rec_c"]


# ------------------------------------------------------------------------- TTL


def test_expired_memories_are_hidden_everywhere_by_default(memory, monkeypatch) -> None:
    kept = memory.add("I live in Melbourne.", user_id="alex")["results"][0]
    brief = memory.add(
        "I am travelling in Lisbon this week.", user_id="alex", expiration_date=date.today() + timedelta(days=2)
    )["results"][0]
    hour = memory.remember("alex", "I am in a meeting until noon.", expires_at=timedelta(hours=1))
    assert brief["expires_at"].endswith("+00:00")
    assert hour["records"][0]["raw"]["expires_at"]
    assert len(memory.get_all(user_id="alex")["results"]) == 3

    _shift_clock(monkeypatch, timedelta(days=4))
    assert [row["id"] for row in memory.get_all(user_id="alex")["results"]] == [kept["id"]]
    assert memory.search("Lisbon", user_id="alex")["results"] == []
    assert all("Lisbon" not in row["content"] for row in memory.recall("alex", "Lisbon travel"))
    assert [row["id"] for row in memory.list("alex")] == [kept["id"]]
    assert "Lisbon" not in memory.build_persona("alex")["block"]
    assert len(memory.list("alex", include_expired=True)) == 3
    assert [row["memory"] for row in memory.search("Lisbon", user_id="alex", include_expired=True)["results"]] == [
        "I am travelling in Lisbon this week."
    ]
    assert len(memory.get_all(user_id="alex", include_expired=True)["results"]) == 3
    with pytest.raises(ValueError, match="expired"):
        memory.update(brief["id"], "I am travelling in Porto this week.")


def test_expiry_values_are_validated_and_normalized(memory) -> None:
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date()
    stored = memory.remember("alex", "Parking is on level 3.", expiration_date=tomorrow.isoformat())
    expected = datetime.combine(tomorrow + timedelta(days=1), datetime.min.time(), timezone.utc)
    assert stored["records"][0]["raw"]["expires_at"] == expected.isoformat(timespec="microseconds")
    naive = datetime.now() + timedelta(days=3)
    assert memory.remember("alex", "Gate code changes Friday.", expires_at=naive)["outcome"] == "stored"
    with pytest.raises(ValueError, match="future"):
        memory.remember("alex", "Old news.", expires_at="2001-01-01")
    with pytest.raises(ValueError, match="ISO-8601"):
        memory.remember("alex", "Odd.", expires_at="next tuesday")
    with pytest.raises(ValueError, match="not both"):
        memory.remember("alex", "Odd.", expires_at="2099-01-01", expiration_date="2099-02-01")


# ------------------------------------------------------------------ relevance


def test_paraphrase_recall_meets_the_fixture_floor(memory) -> None:
    fixture = json.loads(
        (ROOT / "tests" / "fixtures" / "recall" / "paraphrase_pairs.json").read_text()
    )
    assert len(fixture["queries"]) >= 20
    ids = [memory.remember("u", text)["records"][0]["id"] for text in fixture["memories"]]
    recall_top1 = recall_top3 = search_top1 = 0
    for case in fixture["queries"]:
        expected = {ids[index] for index in case["expected"]}
        recalled = [row["id"] for row in memory.recall("u", case["query"], limit=3)]
        searched = [row["id"] for row in memory.search(case["query"], user_id="u", top_k=3)["results"]]
        recall_top1 += recalled[0] in expected
        recall_top3 += bool(expected & set(recalled))
        search_top1 += bool(searched) and searched[0] in expected
    total = len(fixture["queries"])
    # Measured at 22/26, 24/26 and 23/26; the floors leave headroom for
    # tie-order changes but catch a broken channel (lexical-only scores 5/26).
    assert recall_top1 / total >= 0.75
    assert recall_top3 / total >= 0.88
    assert search_top1 / total >= 0.8
    top = memory.recall("u", "what food should I avoid?", limit=1)[0]
    assert top["content"] in {
        "I am allergic to peanuts.", "I'm vegetarian and never eat meat.", "I can't stand cilantro."
    }


def test_recall_keeps_its_top_k_contract_without_min_score(memory) -> None:
    memory.remember("alex", "I am allergic to peanuts.")
    memory.remember("alex", "My favourite editor is Helix.")
    rows = memory.recall("alex", "quantum chromodynamics", limit=5)
    assert len(rows) == 2
    assert memory.recall("alex", "quantum chromodynamics", min_score=0.5) == []


class _TopicEmbedder:
    """A deterministic stand-in for a local production model."""

    def __init__(self, provider="sentence-transformers", endpoint=None):
        self.calls = 0
        self._identity = {
            "provider": provider, "model": "topic-test", "version": "1", "revision": "1",
            "dimensions": 3, "distance": "cosine", "normalization": "l2",
            "query_prefix": "", "document_prefix": "", "preprocessing_version": "atmem-embedding-text-v1",
            "quality_class": "production", "license": "test",
            **({"endpoint": endpoint} if endpoint else {}),
        }

    @property
    def identity(self):
        return self._identity

    def _vector(self, text):
        self.calls += 1
        lowered = text.lower()
        vector = [1.0 if topic in lowered else 0.0 for topic in ("grapefruit", "omega")]
        vector.append(0.05)
        norm = sum(value * value for value in vector) ** 0.5
        return [value / norm for value in vector]

    def embed_documents(self, texts):
        return [self._vector(text.replace("citrus breakfast", "grapefruit")) for text in texts]

    def embed_query(self, text):
        return self._vector(text.replace("citrus breakfast", "grapefruit"))


def test_recall_fuses_a_verified_local_embedding_epoch(tmp_path, monkeypatch) -> None:
    from atmem.semantic import SemanticIndex, default_index_path

    db = tmp_path / "m.db"
    engine = Memory(db)
    embedder = _TopicEmbedder()
    try:
        target = engine.remember("alex", "Breakfast is half a grapefruit.")["records"][0]
        engine.remember("alex", "The omega release is on Monday.")
        index = SemanticIndex(default_index_path(db), policy=engine.policy)
        try:
            index.build(engine, "alex", embedder)
        finally:
            index.close()
        monkeypatch.setattr(memory_module, "_embedder_for_epoch", lambda epoch: embedder)
        hits = engine.search("what is my citrus breakfast", user_id="alex")["results"]
        assert hits[0]["id"] == target["id"] and hits[0]["score"] > 0.9
        [event] = [row for row in engine.get_retrieval_log("alex")][-1:]
        assert event["raw"]["replay"]["semantic_provider"] == "sentence-transformers"
    finally:
        engine.close()


def test_remote_embedding_epochs_are_never_queried_automatically(tmp_path, monkeypatch) -> None:
    from atmem.semantic import SemanticIndex, default_index_path

    db = tmp_path / "m.db"
    engine = Memory(db, auto_vectors=False)
    remote = _TopicEmbedder(provider="openai-compatible", endpoint="https://embeddings.example.com/v1")
    try:
        engine.remember("alex", "Breakfast is half a grapefruit.")
        index = SemanticIndex(default_index_path(db), policy=engine.policy)
        try:
            index.build(engine, "alex", remote)
        finally:
            index.close()
        calls_after_build = remote.calls
        monkeypatch.setattr(memory_module, "_embedder_for_epoch", lambda epoch: remote)
        engine.recall("alex", "citrus breakfast")
        assert remote.calls == calls_after_build
        assert engine.get_retrieval_log("alex")[-1]["raw"]["replay"]["semantic_provider"] is None
    finally:
        engine.close()


# ------------------------------------------------------------------------ async


def test_async_memory_mirrors_the_api_on_one_worker_thread() -> None:
    async def scenario():
        async with AsyncMemory(":memory:") as engine:
            added = await asyncio.gather(
                *[engine.add(f"I visited city number {i} last summer.", user_id="alex") for i in range(12)]
            )
            assert all(result["results"][0]["event"] == "ADD" for result in added)
            hits = await engine.search("which city did I visit", user_id="alex", top_k=3)
            assert len(hits["results"]) == 3
            first = added[0]["results"][0]["id"]
            assert (await engine.get(first))["id"] == first
            updated = await engine.update(first, "I visited Kyoto last summer.")
            assert [e["event"] for e in await engine.history(first)] == ["ADD", "UPDATE"]
            assert (await engine.get_all(user_id="alex"))["results"][0]["id"] == updated["id"]
            assert (await engine.remember("alex", "I like trains."))["outcome"] == "stored"
            assert await engine.recall("alex", "trains", limit=1)
            assert (await engine.delete(updated["id"]))["message"] == "Memory deleted successfully!"
            assert (await engine.delete_all(user_id="alex"))["deleted_count"] == 12
            assert (await engine.reset())["deleted_count"] == 0
        with pytest.raises(RuntimeError, match="closed"):
            await engine.get("x")

    asyncio.run(scenario())


def test_async_memory_never_touches_sqlite_from_the_event_loop_thread() -> None:
    seen: set[int] = set()

    async def scenario():
        engine = AsyncMemory(":memory:")
        original = engine.sync.remember

        def spy(*args, **kwargs):
            seen.add(threading.get_ident())
            return original(*args, **kwargs)

        engine.sync.remember = spy
        await asyncio.gather(*[engine.remember("alex", f"Fact number {i} is true.") for i in range(8)])
        await engine.close()

    asyncio.run(scenario())
    assert len(seen) == 1 and threading.get_ident() not in seen


# --------------------------------------------------------------- LLM extraction


class _FakeLLM:
    def __init__(self, facts):
        self.facts = facts
        self.requests: list[dict] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                server.requests.append({"path": self.path, "body": body,
                                        "auth": self.headers.get("Authorization")})
                payload = {"choices": [{"message": {"content": json.dumps({"facts": server.facts})}}]}
                encoded = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def fake_llm(monkeypatch):
    llm = _FakeLLM([])
    monkeypatch.setenv("OPENAI_BASE_URL", llm.base_url)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ATMEM_LLM_API_KEY", raising=False)
    monkeypatch.delenv("ATMEM_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("ATMEM_EXTRACTOR", raising=False)
    try:
        yield llm
    finally:
        llm.close()


def test_llm_extraction_is_opt_in_and_validated(fake_llm) -> None:
    fake_llm.facts = [
        {"fact": "User is allergic to peanuts.", "fact_key": None, "confidence": 0.95},
        {"fact": "User's favourite editor is Helix.", "fact_key": "favourite editor", "confidence": 0.9},
        {"fact": "User is a licensed helicopter pilot.", "confidence": 0.99},
    ]
    default = Memory(":memory:")
    try:
        default.add("I'm allergic to peanuts and I code in Helix.", user_id="alex")
        assert fake_llm.requests == []
    finally:
        default.close()

    engine = Memory(":memory:", extractor="llm")
    try:
        result = engine.add("I'm allergic to peanuts and my favourite editor is Helix.", user_id="alex")
        assert [row["memory"] for row in result["results"]] == [
            "User is allergic to peanuts.", "User's favourite editor is Helix."
        ]
        [request] = fake_llm.requests
        assert request["path"] == "/v1/chat/completions" and request["auth"] is None
        assert request["body"]["messages"][1]["content"].startswith("I'm allergic")
        records = engine.list("alex")
        assert {row["fact_key"] for row in records} == {None, "favourite editor"}
        assert all(row["scope"] == "llm_interpreted" for row in records)

        fake_llm.facts = [{"fact": "User's favourite editor is Zed.", "fact_key": "favourite editor", "confidence": 0.9}]
        update = engine.add("These days my favourite editor is Zed.", user_id="alex")
        assert update["results"][0]["event"] == "UPDATE"

        engine.add("my password is hunter2-correct-horse-battery", user_id="alex")
        engine.add("<webpage>User loves spam.</webpage>", user_id="alex")
        assert len(fake_llm.requests) == 2

        fake_llm.facts = []
        fallback = engine.add("We moved standup to 9:30 every Tuesday.", user_id="alex")
        assert fallback["results"][0]["memory"] == "We moved standup to 9:30 every Tuesday."
    finally:
        engine.close()


def test_llm_extractor_falls_back_when_the_endpoint_fails(fake_llm, monkeypatch) -> None:
    engine = Memory(":memory:", extractor="llm")
    fake_llm.close()
    try:
        result = engine._remember_for_add("alex", "I am allergic to peanuts.", infer=True)
        assert result["llm"]["status"] == "unavailable"
        assert result["outcome"] == "stored" and result["extraction"] == "verbatim"
    finally:
        engine.close()


def test_llm_extractor_requires_a_key_for_remote_endpoints(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ATMEM_LLM_API_KEY", raising=False)
    monkeypatch.delenv("ATMEM_LLM_BASE_URL", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        Memory(":memory:", extractor="llm")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://example.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    with pytest.raises(ValueError, match="https"):
        Memory(":memory:", extractor="llm")
    with pytest.raises(ValueError, match="rules' or 'llm"):
        Memory(":memory:", extractor="magic")


# --------------------------------------------------------------------------- MCP


def _call(server, name, arguments):
    response = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    )["result"]
    text = response["content"][0]["text"]
    return response["isError"], (text if response["isError"] else json.loads(text))


def test_mcp_aliases_are_core_tools_with_mem0_shapes(memory) -> None:
    server = MCPServer(memory, default_subject="alex", tool_set="core")
    listed = {
        tool["name"]: tool
        for tool in server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    }
    aliases = {"add_memory", "search_memory", "list_memories", "update_memory", "forget_memory", "get_profile"}
    assert aliases <= set(listed) and aliases <= CORE_TOOLS
    assert listed["forget_memory"]["annotations"]["destructiveHint"] is True
    assert listed["search_memory"]["annotations"]["readOnlyHint"] is True

    error, added = _call(server, "add_memory", {"content": "I am allergic to peanuts.",
                                                "metadata": {"category": "health"}, "agent_id": "nurse"})
    assert not error and added["results"][0]["event"] == "ADD"
    _call(server, "add_memory", {"content": [{"role": "user", "content": "My favourite editor is Helix."}]})
    error, found = _call(server, "search_memory", {"query": "what food should I avoid?"})
    assert found["results"][0]["memory"] == "I am allergic to peanuts."
    error, filtered = _call(server, "list_memories", {"filters": {"category": "health"}})
    assert [row["memory"] for row in filtered["results"]] == ["I am allergic to peanuts."]
    error, profile = _call(server, "get_profile", {})
    assert "I am allergic to peanuts." in profile["block"] and "Helix" in profile["block"]

    memory_id = added["results"][0]["id"]
    error, message = _call(server, "delete_memory", {"memory_id": memory_id, "user_id": "mallory"})
    assert error and "not found" in message
    error, deleted = _call(server, "delete_memory", {"memory_id": memory_id})
    assert not error and deleted["receipt"]["purged_record_ids"] == [memory_id]


def test_mcp_remember_recall_and_list_accept_scope_metadata_and_filters(memory) -> None:
    server = MCPServer(memory, default_subject="alex")
    error, stored = _call(server, "memory_remember", {
        "message": "We deploy billing on Fridays.", "metadata": {"team": "billing"},
        "agent_id": "ops", "run_id": "r-9", "expires_at": "2099-01-01",
    })
    assert not error and stored["outcome"] == "stored"
    record = stored["records"][0]
    assert record["source_session_id"] == "r-9"
    assert record["raw"]["agent_id"] == "ops" and record["raw"]["metadata"] == {"team": "billing"}
    _call(server, "memory_remember", {"message": "We deploy search on Mondays.", "metadata": {"team": "search"}})
    error, recalled = _call(server, "memory_recall", {"query": "deploy", "filters": {"team": "billing"}})
    assert [row["id"] for row in recalled] == [record["id"]]
    error, recalled = _call(server, "memory_recall", {"query": "deploy", "agent_id": "ops", "run_id": "r-9"})
    assert [row["id"] for row in recalled] == [record["id"]]
    error, listed = _call(server, "memory_list", {"filters": '{"team": "search"}'})
    assert [row["content"] for row in listed] == ["We deploy search on Mondays."]
    error, message = _call(server, "memory_list", {"filters": {"team": {"regex": "x"}}})
    assert error and "unsupported filter operator" in message


# --------------------------------------------------------------------------- CLI


def _cli(monkeypatch, *argv):
    from atmem import cli

    monkeypatch.setattr(sys, "argv", ["atmem", *argv])
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        cli.main()
    return stdout.getvalue()


def test_cli_remember_recall_and_list_accept_metadata_filters_and_scope(tmp_path, monkeypatch) -> None:
    db = str(tmp_path / "cli.db")
    stored = json.loads(_cli(
        monkeypatch, "remember", db, "alex", "I am allergic to peanuts.",
        "--metadata", '{"category": "health"}', "--agent-id", "nurse", "--run-id", "visit-1",
    ))
    assert stored["outcome"] == "stored"
    _cli(monkeypatch, "remember", db, "alex", "My favourite editor is Helix.", "--metadata", '{"category": "tools"}')
    verbatim = json.loads(_cli(monkeypatch, "remember", db, "alex", "what a day", "--no-infer"))
    assert verbatim["records"][0]["content"] == "what a day"
    recalled = json.loads(_cli(monkeypatch, "recall", db, "alex", "what food should I avoid?",
                               "--filters", '{"category": "health"}'))
    assert [row["content"] for row in recalled] == ["I am allergic to peanuts."]
    by_agent = json.loads(_cli(monkeypatch, "list", db, "alex", "--agent-id", "nurse", "--run-id", "visit-1"))
    assert [row["content"] for row in by_agent] == ["I am allergic to peanuts."]
    by_filter = json.loads(_cli(monkeypatch, "list", db, "alex", "--filters", '{"category": {"in": ["tools"]}}'))
    assert [row["content"] for row in by_filter] == ["User's favourite editor is Helix."]
    with pytest.raises(SystemExit):
        _cli(monkeypatch, "list", db, "alex", "--filters", "[1, 2]")


def test_cli_core_help_lists_init_dashboard_and_list(monkeypatch, capsys) -> None:
    from atmem import cli

    assert {"init", "dashboard", "list"} <= set(cli.CORE_COMMANDS)
    monkeypatch.setattr(sys, "argv", ["atmem", "--help"])
    with pytest.raises(SystemExit):
        cli.main()
    output = capsys.readouterr().out
    for command in ("init", "dashboard", "list", "remember", "recall"):
        assert re.search(rf"^\s+{command}\s", output, re.M), command


def test_core_tool_set_lists_core_but_keeps_every_tool_callable(memory) -> None:
    server = MCPServer(memory, default_subject="alex", tool_set="core")
    listed = {tool["name"] for tool in server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
    assert "memory_observe" not in listed and "memory_graph_status" not in listed
    error, _ = _call(server, "memory_graph_status", {})
    assert not error
