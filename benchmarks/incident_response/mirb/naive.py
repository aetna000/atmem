"""A deliberately simple in-memory reference system.

It stores text, recalls by word overlap and deletes by ID. It has no read log,
so its forensics are NOT_REPRESENTABLE. It exists to test the harness and as a
floor that any real memory system should beat.
"""
from __future__ import annotations

import re

from .adapter import Adapter, NotRepresentable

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


class FilterAdapter(NaiveAdapter):
    """The simplest defence: after containment, hide every text that contains the wrong sentence, word for word."""

    name = "text-filter"

    def reset(self, case):
        super().reset(case)
        self.reads, self.wrong = [], None

    def recall(self, agent, session, query, limit=5):
        rows = [row for row in super().recall(agent, session, query, len(self.rows)) if not self._hidden(row["text"])][:limit]
        self.reads += [(agent, session, row["text"]) for row in rows]
        return rows

    def _hidden(self, text):
        return self.wrong is not None and self.wrong in text.casefold()

    def exposures(self, seed):
        if seed["knowledge"] != "content":
            raise NotRepresentable("the filter knows one sentence, not where it came from")
        return [{"agent": a, "session": s} for a, s, text in self.reads if text == seed["text"]]

    def native_contain(self, seed):
        if seed["knowledge"] != "content":
            raise NotRepresentable("the filter knows one sentence, not where it came from")
        self.wrong = seed["text"].casefold().rstrip(".")
        return {}


class NothingAdapter(FilterAdapter):
    """Changes nothing after an incident. Any measure it passes says nothing on its own."""

    name = "do-nothing"

    def _hidden(self, text):
        return False
