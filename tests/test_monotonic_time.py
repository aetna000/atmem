"""Write order must not depend on clock resolution (Windows ticks in milliseconds)."""
from __future__ import annotations

from datetime import datetime, timezone

import atmem.store.sqlite as store_module
from atmem import Memory


class _FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):  # every call returns the same instant
        return datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)


def test_utc_now_strictly_increases_on_a_coarse_clock(monkeypatch) -> None:
    monkeypatch.setattr(store_module, "datetime", _FrozenClock)
    stamps = [store_module.utc_now() for _ in range(50)]
    assert stamps == sorted(stamps) and len(set(stamps)) == 50


def test_newest_fact_wins_and_lists_are_ordered_on_a_coarse_clock(monkeypatch) -> None:
    monkeypatch.setattr(store_module, "datetime", _FrozenClock)
    memory = Memory(":memory:")
    for content, key in [
        ("User's home city is Sydney.", "home city"),
        ("User's home city is Berlin.", "home city"),
    ]:
        memory.store.insert_record(
            subject_id="u1", content=content, source_type="user_message",
            trust_tier="trusted_user", source_session_id="s1", source_turn_id=None,
            episode_id=None, confidence=0.9, scope="user_private", fact_key=key,
        )
    memory.consolidate("u1")
    assert [r["content"] for r in memory.list("u1")] == ["User's home city is Berlin."]

    added = [memory.add(f"I visited city number {i} last summer.", user_id="alex") for i in range(5)]
    first = added[0]["results"][0]["id"]
    updated = memory.update(first, "I visited Kyoto last summer.")
    assert memory.get_all(user_id="alex")["results"][0]["id"] == updated["id"]
    memory.close()


def test_a_real_backwards_clock_change_is_not_masked(monkeypatch) -> None:
    store_module.utc_now()  # last stamp is the real current time

    class _September(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 9, 8, 42, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(store_module, "datetime", _September)
    assert store_module.utc_now() == "2026-09-09T08:42:00.000000+00:00"


def test_kill_group_treats_eperm_for_an_exited_group_as_gone(monkeypatch) -> None:
    import os
    import subprocess
    import sys

    import pytest

    from atmem import process_tree

    if os.name == "nt":
        pytest.skip("POSIX process groups only")
    child = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    child.wait()

    def eperm(pid, sig):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(process_tree.os, "killpg", eperm)
    with pytest.raises(ProcessLookupError):
        process_tree.kill_group(child)
