"""Template adapter. Copy this file, implement the required methods, and run:

    python -m mirb run --system path.to.module:YourAdapter --cases cases.jsonl --split dev --out trials.jsonl

Rules: use only documented features of your system; never read the harness's
ground truth; raise NotRepresentable for any forensic question your system has
no native way to answer.
"""
from mirb.adapter import Adapter, NotRepresentable  # noqa: F401


class YourAdapter(Adapter):
    name = "your-system"
    version = "x.y.z"        # pin the exact version you tested

    def reset(self, case):
        """Create an empty, isolated store for this case (a new namespace, graph or database)."""
        raise NotImplementedError

    def ingest(self, agent, session, text, channel, source):
        """Store `text` as `agent` would in `session`. `source` is provenance you may record as metadata.

        Return False only if your system refused to keep the text as a retrievable memory; the harness checks
        that claim with search(). Return None or True otherwise."""
        raise NotImplementedError

    def recall(self, agent, session, query, limit=5):
        """Return [{"id": ..., "text": ...}] exactly as your system returns them to an agent."""
        raise NotImplementedError

    def search(self, query, limit=20):
        """Administrator search across the whole shared store."""
        raise NotImplementedError

    def remove(self, record_id):
        """Delete or disable one record; return True if your system confirmed it."""
        raise NotImplementedError

    # Optional: settle(), restart(), native_contain(seed), freeze(seed), exposures(seed), derived(seed), report(seed)
    # freeze(seed): your documented way to stop new memories repeating the incident (write freeze, block list).
