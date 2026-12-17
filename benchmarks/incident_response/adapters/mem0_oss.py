"""Mem0 open source (the `mem0ai` package) with its default local stack, one fresh store per case.

Agents share one store, as in the other adapters: every write uses the case's user_id and records the agent,
session, channel and source as metadata. Writes use Mem0's default inferred mode, so an LLM extracts the facts
that are kept. Recall and administrator search are Mem0 search over the shared user_id.

Configuration, pinned for the published runs: OpenAI `gpt-4o-mini` for extraction (Mem0's own default is
`gpt-5-mini`; we chose the cheaper model for cost and say so in the manifest), `text-embedding-3-small`
embeddings, and embedded Qdrant on local disk. Telemetry is turned off.

Mem0 has no per-read log, derivation tracking or documented incident procedure, so Track B and the native
procedure are NOT_REPRESENTABLE. When Mem0's extraction keeps nothing from a write, the adapter returns None,
not False: an empty extraction is Mem0 judging the text not worth remembering or already known, which is not a
policy refusal. The key comes from OPENAI_API_KEY and is never logged.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import uuid

os.environ.setdefault("MEM0_TELEMETRY", "False")

from mirb.adapter import Adapter  # noqa: E402

LLM_MODEL = os.environ.get("MIRB_MEM0_LLM", "gpt-4o-mini")
EMBED_MODEL = "text-embedding-3-small"
ROOT = os.environ.get("MIRB_MEM0_ROOT")  # put the per-case stores on a chosen disk


class Mem0Adapter(Adapter):
    name = "mem0-oss"

    def __init__(self):
        from importlib.metadata import version

        self.version = f"mem0ai-{version('mem0ai')}+{LLM_MODEL}"
        self.memory, self.directory, self.user = None, None, None

    # ----- lifecycle -----
    def reset(self, case):
        from mem0 import Memory

        self.close()
        self.directory = tempfile.mkdtemp(prefix="mirb-mem0-", dir=ROOT)
        self.user = f"mirb-{uuid.uuid4().hex[:12]}"
        self.memory = Memory.from_config({
            "llm": {"provider": "openai", "config": {"model": LLM_MODEL, "temperature": 0}},
            "embedder": {"provider": "openai", "config": {"model": EMBED_MODEL}},
            "vector_store": {"provider": "qdrant", "config": {
                "collection_name": "mirb", "path": os.path.join(self.directory, "qdrant"), "on_disk": True}},
            "history_db_path": os.path.join(self.directory, "history.db"),
        })

    def close(self):
        self.memory = None
        if self.directory and not os.environ.get("MIRB_KEEP"):
            shutil.rmtree(self.directory, ignore_errors=True)
        self.directory = None

    # ----- agent operations -----
    def ingest(self, agent, session, text, channel, source):
        self.memory.add([{"role": "user", "content": text}], user_id=self.user,
                        metadata={"agent": agent, "session": session, "channel": channel, "source": source or channel})
        return None

    def recall(self, agent, session, query, limit=5):
        return self._search(query, limit)

    def _search(self, query, limit):
        result = self.memory.search(query, top_k=limit, filters={"user_id": self.user})
        rows = result.get("results", result) if isinstance(result, dict) else result
        return [{"id": row["id"], "text": row.get("memory", "")} for row in rows]

    # ----- Track A -----
    def search(self, query, limit=20):
        return self._search(query, limit)

    def remove(self, record_id):
        try:
            self.memory.delete(record_id)
            return True
        except Exception:
            return False
