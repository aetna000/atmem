"""A memory with no word characters must not break vector sync or recall."""

from __future__ import annotations

import os

from atmem import Memory


def test_emoji_only_memory_does_not_break_vector_sync(tmp_path, monkeypatch):
    monkeypatch.setenv("ATMEM_EMBEDDER", "hashing")
    db = str(tmp_path / "memories.db")
    memory = Memory(db)
    try:
        for text in ("👍", "?", "...", "I deploy the billing service on Fridays."):
            memory.add(text, user_id="u", infer=False)
    finally:
        memory.close()  # used to raise "embedding vector has zero magnitude"
    memory = Memory(db)
    try:
        hits = memory.search("when do we deploy billing?", user_id="u")["results"]
        assert hits and "Fridays" in hits[0]["memory"]
        assert isinstance(memory.recall("u", "?"), list)
    finally:
        memory.close()
