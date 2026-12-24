"""check_draft: what a draft leaves out of the entries it relies on, and what they do not support."""

from __future__ import annotations

import pytest

from atmem import Memory
from atmem.history import meaning
from atmem.history.api import HistoryService
from atmem.history.check import left_out, unsupported
from atmem.history.mcp import for_agent
from atmem.receipts.extract import history_items


@pytest.fixture
def service(hist, monkeypatch):
    monkeypatch.setattr(meaning, "embedder", lambda store=None: None)
    service = HistoryService()
    for day, name, text in (
            ("01", "a", "Nadia closed the audit on November 28. All 1,240 invoices matched, and the tool is `ledger-check`."),
            ("02", "b", "Always copy Sarah on email that leaves the company."),
            ("03", "c", "The garden fence needs paint.")):
        service.append(name, [{"content": text, "timestamp": f"2026-12-{day}T09:00:00Z"}], host="desk")
    yield service
    service.close()


def test_names_numbers_and_terms_are_compared_in_any_form():
    source = "Owen closed it. Three cases, 3,240 checks and a 10% release. It is called “Quiet Start”."
    missing, sentences = left_out("The interval had 3240 checks.", source)
    assert missing == ["Owen", "Three", "10%", "Quiet Start"] or set(missing) >= {"Owen", "10%", "Quiet Start"}
    assert "Owen closed it." in sentences
    assert left_out("Owen’s 3 cases: 3240 checks, 10%, Quiet Start.", source)[0] == []
    assert unsupported("Please thank Mira for the 12 cases that Owen closed.", [source]) == ["12", "Mira"]


def test_a_check_names_what_is_missing_what_is_unsupported_and_the_rules(service):
    found = service.check("The audit closed on November 27 and all 1240 invoices matched.", refs=["desk:a:0"],
                          doing="send an email outside the company")
    assert found["checked"] == ["desk:a:0"]
    assert {"Nadia", "28", "ledger-check"} <= set(found["left_out"][0]["left_out"])
    assert "27" in found["not_in_sources"] and "1240" not in found["not_in_sources"]
    assert [rule["text"] for rule in found["standing_rules"]] == ["Always copy Sarah on email that leaves the company."]
    shown = for_agent("check_draft", found)
    assert "Nadia" in shown["left_out"][0]["missing"] and shown["standing_rules"][0]["who"] == "user"
    assert {item.record for item in history_items("check_draft", found)} == {
        found["left_out"][0]["turn_id"], found["standing_rules"][0]["turn_id"]}


def test_without_refs_the_closest_entries_are_used(service):
    assert "desk:a:0" in service.check("The audit matched all invoices.")["checked"]
    with pytest.raises(ValueError):
        service.check(" ")


def test_a_check_keeps_to_the_workspace_and_to_held_entries(service):
    turn = service.store.resolve_ref("desk:a:0")["turn_id"]
    service.store.hold([turn], "inc_1", actor="owner", reason="test")
    with pytest.raises(PermissionError, match="held by incident"):
        service.check("The audit closed.", refs=["desk:a:0"])
    assert "desk:a:0" not in service.check("The audit matched all invoices.")["checked"]
    service.config.limit_to = ["/nowhere"]
    with pytest.raises(PermissionError):
        service.check("The fence needs paint.", refs=["desk:c:0"])


def test_one_check_leaves_one_receipt_without_the_draft(hist, service):
    calls = []

    class Recorder:
        def record(self, **values):
            calls.append(values)

    memory = Memory(hist.root / "r.db", auto_vectors=False)
    service.memory, service.recorder = memory, Recorder()
    service.check("The secret plan: the audit closed.", refs=["desk:a:0"])
    service.recorder = None
    memory.close()
    assert [call["tool"] for call in calls] == ["check_draft"]
    assert "secret plan" not in str(calls[0]["args"])
