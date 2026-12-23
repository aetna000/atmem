import pytest

from atmem import Memory


@pytest.mark.parametrize("before, after", [
    ("The user's favorite color is blue.", "User's favorite color is green."),
    ("my fav colour is blue", "The user's favorite color is green."),
    ("The user's favourite colour is blue.", "my favorite color is green now"),
    ("Favorite color is blue", "Favorite color: green"),
    ("Favorite color is blue.", "The user’s favourite colour is green."),
])
def test_a_changed_preference_replaces_the_old_one_however_the_agent_words_it(tmp_path, before, after):
    memory = Memory(str(tmp_path / "m.db"))
    memory.add(before, user_id="u")
    memory.add("Sarah's favorite color is pink", user_id="u")
    memory.add("my favorite food is ramen", user_id="u")
    memory.add(after, user_id="u")
    texts = " ".join(row["memory"] for row in memory.get_all(user_id="u")["results"])
    memory.close()
    assert "green" in texts and "blue" not in texts and "pink" in texts and "ramen" in texts


def test_a_corrected_memory_is_found_as_well_as_the_first_one(tmp_path):
    memory = Memory(str(tmp_path / "m.db"))
    for text, new in (("The user loves the colour blue", "The user loves the colour green"), ("Works on the blue team", "Works on the green team")):
        found = lambda: memory.search("which color does the user love, which team", user_id=text, threshold=0)["results"][0]
        first = memory.add(text, user_id=text, infer=False)["results"][0]["id"]
        before = found()["score"]
        memory.update(first, new)
        assert "green" in found()["memory"] and found()["score"] >= before
    memory.close()
