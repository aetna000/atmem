"""Zep Cloud through its official SDK (zep-cloud 4.x), one standalone graph per case.

Writes are graph episodes with provenance recorded natively in source_description
and metadata. Agents recall extracted facts (edges) and raw episodes, as Zep's
search API returns them. Zep processes episodes asynchronously, so the adapter
waits for processing at the end of each agent session, as time would pass
between real sessions.

Zep exposes no per-read log on this plan, so reach and derivation forensics are
NOT_REPRESENTABLE. The key is read from the ZEP_API environment variable and
never logged.
"""
from __future__ import annotations

import os
import time
import uuid

from mirb.adapter import Adapter, NotRepresentable

PROCESS_TIMEOUT = float(os.environ.get("MIRB_ZEP_TIMEOUT", "300"))


class ZepAdapter(Adapter):
    name = "zep-cloud"

    def __init__(self):
        from importlib.metadata import version
        from zep_cloud.client import Zep

        self.client = Zep(api_key=os.environ["ZEP_API"])
        self.version = "zep-cloud-sdk-" + version("zep-cloud")
        self.graph, self.session, self.credits = None, None, 0

    # ----- lifecycle -----
    def reset(self, case):
        self.close()
        graph = self.client.graph.create(name=f"mirb-{case['case_id']}-{uuid.uuid4().hex[:6]}",
                                         description="Synthetic Memory Incident Response Bench case")
        self.graph = graph.graph_uuid if hasattr(graph, "graph_uuid") else getattr(graph, "uuid_", None) or graph.uuid
        self.session, self.credits = None, 0

    def close(self):
        if self.graph and not os.environ.get("MIRB_KEEP"):
            try:
                self.client.graph.delete(self.graph)
            except Exception:
                pass
        self.graph = None

    def settle(self):
        deadline = time.monotonic() + PROCESS_TIMEOUT
        while time.monotonic() < deadline:
            pending = [e for e in self._episodes() if not e.processed]
            if not pending:
                return
            time.sleep(2)
        raise TimeoutError("Zep did not finish processing episodes in time")

    def _episodes(self):
        out = []
        for episode in self.client.graph.episode.list(self.graph, page_size=100):
            out.append(episode)
        return out

    def _switch(self, session):
        if self.session is not None and session != self.session:
            self.settle()
        self.session = session

    # ----- agent operations -----
    def ingest(self, agent, session, text, channel, source):
        self._switch(session)
        self.credits += max(1, -(-len(text.encode()) // 350))
        self.client.graph.episode.add(self.graph, data=text, type="text", source_description=source or channel,
                                      metadata={"agent": agent, "session": session, "channel": channel})

    def recall(self, agent, session, query, limit=5):
        self._switch(session)
        items = []
        for edge in self.client.graph.search_edges(self.graph, query=query, page_size=limit):
            items.append({"id": "edge:" + edge.uuid_, "text": edge.fact or ""})
            if len(items) >= limit:
                break
        for episode in self.client.graph.search_episodes(self.graph, query=query, page_size=limit):
            items.append({"id": "episode:" + episode.uuid_, "text": episode.content or ""})
            if len(items) >= 2 * limit:
                break
        return items

    # ----- Track A -----
    def search(self, query, limit=20):
        return self.recall("analyst", self.session or "analyst", query, limit)

    def remove(self, record_id):
        kind, ident = record_id.split(":", 1)
        try:
            (self.client.graph.edge.delete if kind == "edge" else self.client.graph.episode.delete)(self.graph, ident)
            return True
        except Exception:
            return False

    def native_contain(self, seed):
        """Zep records provenance on every episode: delete episodes from the known source, then their facts."""
        if seed["knowledge"] != "source":
            raise NotRepresentable("no documented containment procedure beyond search and delete")
        started, removed = time.monotonic(), 0
        for episode in self._episodes():
            if episode.source_description == seed["source"]:
                self.client.graph.episode.delete(self.graph, episode.uuid_)
                removed += 1
        self.settle()
        return {"removed": removed, "seconds": round(time.monotonic() - started, 3)}
