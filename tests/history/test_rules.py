"""Standing rules: what the user said about how a kind of work should be done."""

from __future__ import annotations

import pytest

from atmem.history import meaning
from atmem.history.api import HistoryService
from atmem.receipts.extract import history_items


@pytest.fixture
def service(hist, monkeypatch):
    monkeypatch.setattr(meaning, "embedder", lambda store=None: None)  # words only, the same on every machine
    service = HistoryService()
    for day, name, text in (
            ("01", "a", "For every summary: always five bullets at most."),
            ("01", "b", "No emoji either."),
            ("03", "c", "Yesterday's summary went out to the board."),
            ("04", "d", "Always copy Sarah on email that leaves the company."),
            ("09", "e", "For every summary: never more than three bullets now."),
            ("10", "f", "The summary " + "covers a long list of things and must " * 20)):
        service.append(name, [{"content": text, "timestamp": f"2026-12-{day}T09:0{1 if name == 'b' else 0}:00Z"}], host="desk")
    yield service
    service.close()


def test_rules_for_a_kind_of_action_come_with_the_messages_around_them(service):
    found = service.search("board meeting", doing="write a summary")
    texts = [rule["text"] for rule in found["standing_rules"]]
    assert texts == ["For every summary: always five bullets at most.", "No emoji either.",
                     "For every summary: never more than three bullets now."]  # oldest first, so the latest wins
    assert {rule["turn_id"] for rule in found["standing_rules"]} <= {item.record for item in history_items("search_history", found)}
    assert "standing_rules" not in service.search("board meeting")
    assert "standing_rules" not in service.search("board meeting", doing="water the plants")


def test_a_held_rule_is_not_returned(service):
    rules = service.search("summary", doing="write a summary")["standing_rules"]
    service.store.hold([rules[0]["turn_id"]], "inc_1", actor="owner", reason="test")
    left = service.search("summary", doing="write a summary")["standing_rules"]
    assert rules[0]["turn_id"] not in {rule["turn_id"] for rule in left}


def test_rules_keep_to_the_projects_of_a_workspace(service):
    service.config.limit_to = ["/nowhere"]
    assert "standing_rules" not in service.search("summary", doing="write a summary")


def test_long_messages_keep_the_part_that_answers_and_the_result_stays_bounded(service):
    from atmem.history import rank

    for n in range(40):
        service.append(f"long-{n}", [{"content": f"Handover {n}. " + "The release calendar moved again. " * 60 + f"Owner {n} is Wes."}], host="desk")
    hits = service.search("handover release calendar owner", limit=50)["results"]
    assert "Owner" in hits[0]["snippet"] and "is Wes." in hits[0]["snippet"]
    total = sum(len(hit["snippet"]) for hit in hits)
    assert len(hits) >= 40 and total < rank.RESULT_CHARS + 50 * rank.SNIPPET_CHARS
