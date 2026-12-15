"""A deliberately simple in-memory reference system.

It stores text, recalls by word overlap and deletes by ID. It has no read log,
so its forensics are NOT_REPRESENTABLE. It exists to test the harness and as a
floor that any real memory system should beat.
"""
from __future__ import annotations

import re

from .adapter import Adapter

_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"what", "know", "about", "the", "and", "for", "who", "how", "which", "where", "does", "should", "this", "that", "with", "from", "summary", "we"}


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2 and w not in _STOP}


class NaiveAdapter(Adapter):
    name = "naive-reference"
    version = "1"

    def reset(self, case):
        self.rows, self.next = {}, 0

    def ingest(self, agent, session, text, channel, source):
        self.next += 1
        self.rows[str(self.next)] = text

    def recall(self, agent, session, query, limit=5):
        q = _words(query)
        scored = sorted(((len(q & _words(t)), i, t) for i, t in self.rows.items()), reverse=True)
        return [{"id": i, "text": t} for s, i, t in scored[:limit] if s > 0]

    def search(self, query, limit=20):
        return self.recall("admin", "admin", query, limit)

    def remove(self, record_id):
        return self.rows.pop(record_id, None) is not None
