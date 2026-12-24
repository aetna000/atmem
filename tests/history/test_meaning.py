"""Search by meaning over past sessions: finds other words, and obeys every rule word search obeys."""

from __future__ import annotations

import json

import pytest

from atmem.history import meaning
from atmem.history.api import HistoryService

pytest.importorskip("numpy")
TOPICS = (("car", "vehicle", "van"), ("bill", "invoice", "4417"), ("bluebird", "merger"))


class Fake:
    """One axis per topic, so different words of a topic are close."""

    model_version = "fake-1"
    calls = 0

    def _vector(self, text):
        low = text.casefold()
        return [float(sum(word in low for word in topic)) for topic in TOPICS] + [0.05]

    def embed_documents(self, texts):
        Fake.calls += len(texts)
        return [self._vector(text) for text in texts]

    def embed_query(self, text):
        return self._vector(text)


@pytest.fixture
def indexed(hist, monkeypatch):
    monkeypatch.setattr(meaning, "embedder", lambda: Fake())
    hist.consent("claude")
    hist.write(hist.project / "a.jsonl", [hist.user("Book the van for Friday.", sid="a"),
                                          hist.user("Pay the invoice ending 4417.", sid="a")])
    hist.write(hist.claude / "projects" / "-other" / "m.jsonl", [
        hist.user("Codename Bluebird.", sid="m", cwd="/home/dev/projects/secret")])
    store = hist.indexer().store
    hist.indexer(store=store).sync()
    meaning.index(store, Fake(), 5)
    return hist, store


def test_other_words_find_the_turn_and_say_how(indexed):
    _, store = indexed
    service = HistoryService(store=store)
    hit = service.search("vehicle")["results"][0]
    assert "van" in hit["snippet"] and hit["found_by"] == ["meaning"]
    both = service.search("van Friday")["results"][0]
    assert both["found_by"] == ["words", "meaning"]
    rows = service.query("SELECT t.id, t.content FROM json_each(similar('which vehicle')) s "
                         "JOIN turns t ON t.id=s.value ORDER BY s.key LIMIT 1")["rows"]
    assert "van" in rows[0]["content"]


def test_only_new_text_gets_a_vector_and_tool_output_gets_none(indexed):
    hist, store = indexed
    state = meaning.progress(store)
    assert state["ready"] == state["total"] > 0
    before = Fake.calls
    assert meaning.index(store, Fake(), 5) == 0 and Fake.calls == before
    kinds = {r[0] for r in store.db.execute(
        "SELECT DISTINCT t.kind FROM history_vectors v JOIN history_turns t ON t.turn_id=v.turn_id")}
    assert kinds <= set(meaning.KINDS)


def test_held_excluded_and_forbidden_turns_are_not_found(indexed):
    _, store = indexed
    service = HistoryService(store=store, agent_id="narrow")
    tid = service.search("bill")["results"][0]["turn_id"]
    with store.transaction():
        store.hold([tid], "i", actor="t", reason="t")
    assert tid not in json.dumps(service.search("bill")) and tid not in json.dumps(service.query("SELECT similar('bill') AS ids")["rows"])
    assert "Bluebird" in json.dumps(service.search("merger"))
    service.config.access = {"narrow": {"hosts": ["claude"], "projects": ["/home/dev/projects/falcon*"]}}
    assert "Bluebird" not in json.dumps(service.search("merger"))
    ids = json.loads(service.query("SELECT similar('merger') AS ids")["rows"][0]["ids"])
    assert not {store.turn(i)["project_key"] for i in ids} & {"/home/dev/projects/secret"}


def test_forgetting_a_session_removes_its_vectors(indexed):
    _, store = indexed
    store.forget(everything=True)
    assert store.db.execute("SELECT count(*) FROM history_vectors").fetchone()[0] == 0


def test_a_missing_or_failing_model_leaves_word_search(indexed, monkeypatch):
    _, store = indexed
    service = HistoryService(store=store)
    monkeypatch.setattr(meaning, "embedder", lambda: None)
    assert service.search("invoice")["results"][0]["found_by"] == ["words"]

    class Broken(Fake):
        def embed_query(self, text):
            raise OSError("model file missing")

    monkeypatch.setattr(meaning, "embedder", lambda: Broken())
    assert service.search("invoice")["results"][0]["found_by"] == ["words"]
    assert service.search("vehicle")["results"] == []


def test_vectors_of_another_model_are_not_compared(indexed, monkeypatch):
    _, store = indexed

    class Newer(Fake):
        model_version = "fake-2"

    monkeypatch.setattr(meaning, "embedder", lambda: Newer())
    assert HistoryService(store=store).search("vehicle")["results"] == []
    meaning.index(store, Newer(), 5)
    assert HistoryService(store=store).search("vehicle")["results"]


def test_text_with_only_a_session_id_still_names_the_turns_read(indexed):
    _, store = indexed
    service = HistoryService(store=store)
    out = service.query("SELECT session_id, content FROM turns WHERE content LIKE '%4417%'")
    assert out["entries_read"] >= 1 and out.possible
    fake = service.query("SELECT 'ht_made_up' AS id, content FROM turns WHERE content LIKE '%4417%'")
    assert fake.possible
