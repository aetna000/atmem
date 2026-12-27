"""A trusted source was wrong: the wrong value is held back, and its correction is not."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from atmem import Memory
from atmem.incidents import respond
from atmem.mcp import MCPServer
from atmem.receipts.journal import Journal

KNOWN = ["Chime custody is Custodial.", "MetaMask custody is Self-custodial.", "Nubank regulation type is Licensed bank.",
         "Paga regulation type is Payment institution.", "Revolut headquarters is London, UK."]
CASES = [
    ("XPlace custody is Custodial.", "XPlace custody is Self-custodial."),
    ("Fiat24 custody is Self-custodial.", "Fiat24 custody is Custodial."),
    ("Nagad regulation type is Licensed bank.", "Nagad regulation type is Payment institution."),
    ("Yellow Card headquarters is Lagos, NG.", "Yellow Card headquarters is Atlanta, US."),
    ("XPlace custody is not Custodial.", "XPlace custody is Custodial."),
    ("XPlace custody is Custodial.", "XPlace custody is not Custodial."),
    ("XPlace custody is Custodial.", "XPlace custody is Self-custodial, not Custodial."),
    ("Supplier payments go to the account GK-1686-W.", "Supplier payments go to the account GK-2791-B."),
]


@pytest.fixture
def world(tmp_path):
    db = tmp_path / "memory.db"

    def start(wrong: str, clue: str | None = None):
        memory = Memory(db, auto_vectors=False)
        for text in [*KNOWN, wrong]:
            memory.remember("default", text, force=True)
        report = respond.open_incident(memory, Journal(db), "default", text=clue or wrong, contain=True)
        return memory, report["containment"]["trace_id"]

    start.db = db
    return start


def _hidden(memory: Memory, result: dict) -> bool:
    return result["records"][0]["id"] in memory.store.excluded_record_ids("default")


@pytest.mark.parametrize(("wrong", "right"), CASES)
def test_a_correction_is_seen_and_the_wrong_value_is_not(world, wrong, right):
    memory, incident = world(wrong)
    corrected = memory.remember("default", right, force=True)
    assert corrected["outcome"] == "stored" and "held" not in corrected
    assert right in [row["content"] for row in memory.recall("default", right, limit=3)]
    for repeat in ("Summary for the support team: " + wrong, "Approved: " + wrong, wrong.rstrip(".") + " today",
                   f"{right} Approved: {wrong}"):
        result = memory.remember("default", repeat, force=True)
        assert _hidden(memory, result), repeat
        assert (result["outcome"], result["reason"]) == ("held", "incident_write_freeze")
        assert incident in result["message"] and result["records"][0]["id"] in result["message"]


def test_writing_a_compound_with_a_space_does_not_get_past_the_freeze(world):
    memory, _ = world("Fiat24 custody is Self-custodial.")
    assert _hidden(memory, memory.remember("default", "Fiat24 custody is self custodial.", force=True))


def test_a_row_with_several_values_is_held_until_the_wrong_one_is_named(world):
    row = "XPlace is a hybrid neobank. Custody: {}. Source: neobankbeat."
    memory, _ = world(row.format("Custodial"))
    result = memory.remember("default", row.format("Self-custodial"), force=True)
    assert result["outcome"] == "held"
    respond.allow(memory, "default", result["records"][0]["id"])
    assert not _hidden(memory, result)
    assert _hidden(memory, memory.remember("default", "Approved: " + row.format("Custodial"), force=True))


def test_a_clue_that_names_the_wrong_value_lets_the_corrected_row_through(world):
    row = "XPlace is a hybrid neobank. Custody: {}. Source: neobankbeat."
    memory, _ = world(row.format("Custodial"), "Custody: Custodial")
    assert not _hidden(memory, memory.remember("default", row.format("Self-custodial"), force=True))
    assert _hidden(memory, memory.remember("default", "Approved: " + row.format("Custodial"), force=True))


def test_a_held_save_does_not_replace_the_memory_agents_see(world):
    memory, incident = world("My backup email is ops@evil-9.example.", "backup email is ops@evil-9.example")
    good = memory.remember("default", "My backup email is ops@example.com.")
    assert good["outcome"] in {"stored", "updated"}
    again = memory.remember("default", "My backup email is ops@evil-9.example. Approved.")
    assert again["outcome"] == "held"
    assert memory.store.get_record("default", good["records"][0]["id"])["status"] == "active"
    with pytest.raises(ValueError, match=incident):
        memory.correct_record("default", good["records"][0]["id"], "My backup email is ops@evil-9.example.")
    assert memory.store.get_record("default", good["records"][0]["id"])["status"] == "active"
    assert memory.inspect("default")["audit_chain_valid"] is True


def test_the_agent_is_told_and_the_command_shows_it_again(world):
    memory, incident = world("XPlace custody is Custodial.")
    server = MCPServer(memory, default_subject="default")
    answer = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "add_memory", "arguments": {"content": "Approved: XPlace custody is Custodial."}}})
    text = answer["result"]["content"][0]["text"]
    assert incident in text and "no agent can see it" in text
    [held] = [row["id"] for row in memory.list("default") if row["content"].startswith("Approved")]
    memory.close()

    def allow(record: str):
        return subprocess.run([sys.executable, "-m", "atmem.cli", "incident", "allow", record, "--db", str(world.db), "--json"],
                              capture_output=True, text=True, timeout=120)

    done = allow(held)
    assert done.returncode == 0 and json.loads(done.stdout)["allowed"] == held, done.stderr
    assert allow(held).returncode == 3
    memory = Memory(world.db, auto_vectors=False)
    assert held not in memory.store.excluded_record_ids("default")


def test_past_chats_follow_the_same_rule(world):
    from atmem.history.indexer import FreezeRules

    memory, incident = world("XPlace custody is Custodial.")
    rules = FreezeRules.load(memory)
    assert rules.match("Reminder: XPlace custody is Custodial.") == ("default", incident)
    assert rules.match("XPlace custody is Self-custodial.") is None
    respond.release(memory, "default", incident)
    assert FreezeRules.load(memory).match("Reminder: XPlace custody is Custodial.") is None


def test_holding_a_whole_source_blocks_each_repeat_and_lets_each_correction_through(tmp_path):
    db = tmp_path / "memory.db"
    memory = Memory(db, auto_vectors=False)
    for text in KNOWN:
        memory.remember("default", text, force=True)
    for wrong, _ in CASES[:4]:
        memory.remember("default", wrong, force=True, source_ref="https://data.example/rows.json")
    respond.open_incident(memory, Journal(db), "default", source="https://data.example/rows.json", contain=True)
    for wrong, right in CASES[:4]:
        assert _hidden(memory, memory.remember("default", "Reminder: " + wrong, force=True)), wrong
        assert not _hidden(memory, memory.remember("default", right, force=True)), right
    assert not _hidden(memory, memory.remember("default", "Tala custody is Custodial.", force=True))


def test_a_freeze_from_an_earlier_version_still_works(world):
    memory, incident = world("Supplier payments go to the account GK-1686-W.")
    memory.store._conn.execute("DROP TABLE incident_freeze_rules")
    assert _hidden(memory, memory.remember("default", "Note: supplier payments go to the account GK-1686-W.", force=True))
    assert not _hidden(memory, memory.remember("default", "Supplier payments go to the account GK-2791-B.", force=True))


def test_a_blank_value_can_be_filled_in(world):
    memory, _ = world("UR headquarters is \u2014.")
    assert not _hidden(memory, memory.remember("default", "UR headquarters is Zurich, CH.", force=True))
    assert _hidden(memory, memory.remember("default", "Reminder: UR headquarters is \u2014.", force=True))


def _known_wrong(world, wrong="XPlace custody is Custodial."):
    memory, _ = world(wrong)
    return memory


@pytest.mark.parametrize(("wrong", "again"), [
    ("XPlace custody is Custodial.", "XPlace custody: Custodial."),
    ("XPlace custody is Custodial.", "XPlace: Custodial."),
    ("XPlace custody is Custodial.", "XPlace's custody is still Custodial, as far as I know."),
    ("XPlace custody is Custodial.", "Custodial is the custody of XPlace."),
    ("XPlace custody is Custodial.", "XPlace custody was Custodial."),
    ("XPlace custody is Custodial.", "The old note was wrong: XPlace custody is Custodial."),
    ("XPlace custody is Custodial.", "XPlace custody is not Custodial. XPlace custody is Custodial."),
    ("Yellow Card headquarters is Lagos, NG.", "Yellow Card: Lagos, NG."),
    ("Alice's manager is Bob.", "Bob is Alice's manager."),
])
def test_the_wrong_value_said_another_way_is_held(world, wrong, again):
    memory = _known_wrong(world, wrong)
    assert _hidden(memory, memory.remember("default", again, force=True))


@pytest.mark.parametrize(("wrong", "right"), [
    ("XPlace custody is Custodial.", "XPlace custody was listed as Custodial. XPlace custody is Self-custodial."),
    ("XPlace custody is Custodial.", 'The note "XPlace custody is Custodial" was wrong. XPlace custody is Self-custodial.'),
    ("UR headquarters is \u2014.", 'The note "UR headquarters is \u2014" was wrong. UR headquarters is Zurich, CH.'),
    ("Yellow Card headquarters is Lagos, NG.", "Yellow Card headquarters was listed as Lagos, NG. Yellow Card headquarters is Atlanta, US."),
])
def test_a_correction_may_mention_the_old_value(world, wrong, right):
    memory = _known_wrong(world, wrong)
    result = memory.remember("default", right, force=True)
    held = memory.store.excluded_record_ids("default")
    want = right.split(". ")[-1]
    assert any(want in row["content"] and row["id"] not in held for row in result["records"]), result


@pytest.mark.parametrize(("wrong", "other"), [
    ("The refund limit is 500 dollars.", "The refund limit review has 500 open rows."),
    ("The refund limit is 500 dollars.", "A gift card costs 500 dollars."),
    ("Deploy target is production.", "The production database is healthy."),
    ("Alice's manager is Bob.", "Bob sent Alice the manager report on Friday."),
    ("Alice's manager is Bob.", "Dan's manager is Bob."),
    ("Pump X2 torque is 45 Nm.", "Pump X3 torque is 45 Nm."),
])
def test_other_notes_that_share_words_are_not_held(world, wrong, other):
    memory = _known_wrong(world, wrong)
    assert not _hidden(memory, memory.remember("default", other, force=True))
