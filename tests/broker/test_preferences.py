"""Conversation corrections through the same installed SDK as owner subscriptions."""
import pytest

from atmem import Memory, _engine


FIRST = "I like black cars."
NEXT = "No, I like blue cars."
BACK = "Sorry, I like the first one better."


@pytest.fixture
def memory():
    m = Memory(":memory:", auto_vectors=False)
    try:
        yield m
    finally:
        m.close()


def add(m, text, **options):
    return m.add(text, user_id="u", run_id="chat", **options)["results"][0]


def active(m):
    return [r["memory"] for r in m.get_all(user_id="u")["results"]]


def test_linked_correction_survives_restart_and_invalidates_stream(tmp_path, monkeypatch):
    monkeypatch.setenv("ATMEM_HOME", str(tmp_path))
    _engine.mode(tmp_path, "streaming")
    path = tmp_path / "prefs.db"
    m = Memory(path, auto_vectors=False)
    try:
        first = add(m, FIRST)
        second = add(m, NEXT)
        assert second["previous_id"] == first["id"]
        assert active(m) == ["User likes blue cars."]
    finally:
        m.close()
    m = Memory(path, auto_vectors=False)
    try:
        stream = m.subscribe("u")
        stream.poll()
        result = add(m, BACK)
        assert result["event"] == "UPDATE"
        assert result["previous_id"] == second["id"]
        assert result["id"] != first["id"]
        assert active(m) == ["User likes black cars."]
        assert [v["new_memory"] for v in m.history(result["id"])] == [
            "User likes black cars.", "User likes blue cars.", "User likes black cars."
        ]
        assert any(e.get("invalidated_record_ids") == [second["id"]] for e in stream.poll())
    finally:
        m.close()


@pytest.mark.parametrize("change", ["forget_first", "forget_current", "hold_first", "hold_current",
                                    "intervening", "third", "agent", "actor", "subject", "session",
                                    "absent", "expiry", "metadata"])
def test_ambiguous_reference_does_not_change_memory_or_disclose_choices(memory, change):
    m = memory
    extra = {"expires_at": "2099-06-01"} if change == "expiry" else (
        {"metadata": {"project": "a"}} if change == "metadata" else {})
    first = add(m, FIRST, **extra)
    second = add(m, NEXT)
    if change.startswith("forget"):
        m.forget_record("u", (first if change.endswith("first") else second)["id"])
    if change.startswith("hold"):
        m.store.set_retrieval_excluded("u", (first if change.endswith("first") else second)["id"],
                                       True, actor="user")
    if change == "intervening":
        add(m, "I like tea.")
    if change == "third":
        add(m, "No, I like red cars.")
    before = active(m)
    result = m.remember(
        "v" if change == "subject" else "u", BACK,
        session_id={"session": "elsewhere", "absent": None}.get(change, "chat"),
        actor="other" if change == "actor" else "user",
        agent_id="different" if change == "agent" else None,
    )
    assert result["outcome"] == "skipped" and result["reason"] == "ambiguous_preference"
    assert "?" in result["clarification"] and not result["records"]
    assert "black" not in str(result) and "blue" not in str(result)
    assert active(m) == before


def test_independent_likes_do_not_create_a_correction(memory):
    for text in (FIRST, "I like blue cars.", "No, I like red bikes."):
        assert add(memory, text)["event"] == "ADD"
    result = memory.add(BACK, user_id="u", run_id="chat")
    assert result["skipped"][0]["clarification"] == result["message"]
    assert not result["results"] and len(active(memory)) == 3


def test_second_is_already_current_and_explicit_writes_remain_verbatim(memory):
    add(memory, FIRST)
    current = add(memory, NEXT)
    result = memory.add("I prefer the second one.", user_id="u", run_id="chat")
    assert result["skipped"][0]["existing_ids"] == [current["id"]]
    assert add(memory, BACK, infer=False)["memory"] == BACK


def test_agent_boundaries_apply_to_the_direct_correction(memory):
    add(memory, FIRST, agent_id="a")
    assert add(memory, NEXT, agent_id="b")["event"] == "ADD"
    assert len(active(memory)) == 2


def test_cross_session_duplicate_never_returns_someone_elses_record(memory):
    add(memory, FIRST)
    add(memory, NEXT)
    foreign = memory.add(FIRST, user_id="u", agent_id="other", run_id="elsewhere")["results"][0]
    result = memory.add(BACK, user_id="u", run_id="chat")
    assert result["skipped"][0]["reason"] == "ambiguous_preference"
    assert foreign["id"] not in str(result)


def test_matching_agent_and_run_id_allow_a_correction_in_one_batch(memory):
    result = memory.add([FIRST, "no I like blue cars", "sorry I like the first one better"],
                        user_id="u", agent_id="car-shop", run_id="chat")
    assert [r["event"] for r in result["results"]] == ["ADD", "UPDATE", "UPDATE"]
    assert active(memory) == ["User likes black cars."]


def test_ambiguous_direct_correction_keeps_both_likes(memory):
    add(memory, FIRST)
    add(memory, "I like white cars.")
    result = memory.add(NEXT, user_id="u", run_id="chat")
    assert result["skipped"][0]["reason"] == "ambiguous_preference"
    assert len(active(memory)) == 2



@pytest.mark.parametrize("name", ["Formula One", "the Xbox One"])
def test_names_ending_in_one_are_ordinary_likes(memory, name):
    assert add(memory, f"I like {name}.")["memory"] == f"User likes {name}."


def test_question_does_not_commit_an_inferred_choice(memory):
    add(memory, FIRST)
    add(memory, NEXT)
    reply = memory.add("I like the first one better?", user_id="u", run_id="chat")
    assert "?" in reply["message"] and active(memory) == ["User likes blue cars."]


@pytest.mark.parametrize("reference", ["Sorry. I like the first one more.", "I prefer the previous ones."])
def test_explicit_correction_in_two_sentences(memory, reference):
    add(memory, FIRST)
    add(memory, "No. I like blue cars.")
    assert add(memory, reference)["memory"] == "User likes black cars."
