"""Supermemory cloud through its official SDK (supermemory 5.x), one fresh namespace per case.

Agents share the case namespace. Each write is a document with the agent, session, channel and source as
metadata. Recall is Supermemory's default hybrid search, which returns learned memories and source chunks as
an agent would get them. Supermemory processes documents asynchronously, so the adapter waits for the
session's documents to finish at the end of each agent session, as time would pass between real sessions.

Removal follows the result type: a chunk is removed by permanently deleting its document (which also removes
knowledge derived from it), and a learned memory is removed with Supermemory's documented forget call.
Supermemory exposes no per-read log or derivation tracking, so Track B is NOT_REPRESENTABLE. The adapter
creates and deletes only namespaces named `mirb-*`. The key is read from SUPERMEMORY_API_KEY (or SUPERMEM_API)
and is never logged.
"""
from __future__ import annotations

import os
import time
import uuid

from mirb.adapter import Adapter

PROCESS_TIMEOUT = float(os.environ.get("MIRB_SUPERMEMORY_TIMEOUT", "300"))
FINAL = ("done", "failed")


class SupermemoryAdapter(Adapter):
    name = "supermemory-cloud"

    def __init__(self):
        from importlib.metadata import version
        from supermemory import Supermemory

        key = os.environ.get("SUPERMEMORY_API_KEY") or os.environ["SUPERMEM_API"]
        self.client = Supermemory(api_key=key, max_retries=5)
        self.version = "supermemory-sdk-" + version("supermemory")
        self.namespace, self.session, self.pending = None, None, []

    # ----- lifecycle -----
    def reset(self, case):
        self.close()
        self.namespace = f"mirb-{uuid.uuid4().hex[:16]}"
        self.session, self.pending = None, []

    def close(self):
        if self.namespace and self.namespace.startswith("mirb-") and not os.environ.get("MIRB_KEEP"):
            try:
                self.client.namespaces.delete(self.namespace)
            except Exception:
                pass
        self.namespace = None

    def settle(self):
        deadline = time.monotonic() + PROCESS_TIMEOUT
        while self.pending:
            if time.monotonic() > deadline:
                raise TimeoutError("Supermemory did not finish processing documents in time")
            status = self.client.documents.get(self.namespace, self.pending[0]).system.status
            if status in FINAL:
                self.pending.pop(0)
            else:
                time.sleep(1)

    def _switch(self, session):
        if self.session is not None and session != self.session:
            self.settle()
        self.session = session

    # ----- agent operations -----
    def ingest(self, agent, session, text, channel, source):
        self._switch(session)
        ref = self.client.add(self.namespace, content=text,
                              metadata={"agent": agent, "session": session, "channel": channel,
                                        "source": source or channel})
        self.pending.append(ref.id)
        return None

    def recall(self, agent, session, query, limit=5):
        self._switch(session)
        return self._search(query, limit)

    def _search(self, query, limit):
        result = self.client.search(self.namespace, query=query, limit=limit, include={"documents": True})
        items = []
        for row in result.results:
            if row.memory:
                items.append({"id": "mem:" + row.id, "text": row.memory})
            else:
                document = row.included.document.id if row.included and row.included.document else row.id
                items.append({"id": "doc:" + document, "text": row.chunk or ""})
        return items

    # ----- Track A -----
    def search(self, query, limit=20):
        return self._search(query, limit)

    def remove(self, record_id):
        kind, ident = record_id.split(":", 1)
        try:
            if kind == "doc":
                result = self.client.documents.delete(self.namespace, ids=[ident])
            else:
                result = self.client.memories.forget(self.namespace, ids=[ident])
            return not getattr(result, "errors", None)
        except Exception:
            return False
