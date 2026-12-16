"""The interface every system under test implements.

Adapters expose only what the system really offers. A forensic feature a system
does not have raises NotRepresentable; the adapter must not rebuild it from the
harness's own records.
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class NotRepresentable(Exception):
    """The system has no native way to answer this question."""


class Adapter(ABC):
    name = "adapter"
    version = "unknown"

    # ----- lifecycle -----
    @abstractmethod
    def reset(self, case: dict) -> None:
        """Start an empty, isolated store for one case."""

    def restart(self) -> None:
        """Simulate a process or service restart. Default: nothing to do."""

    def close(self) -> None:
        pass

    # ----- normal agent operations -----
    @abstractmethod
    def ingest(self, agent: str, session: str, text: str, channel: str, source: str) -> bool | None:
        """Store text. `source` is provenance a system may record natively (metadata), never prepended to the text.

        Return False only when the system itself refused to keep the text as a retrievable memory (for example a
        trust policy that keeps untrusted content out of recall). Return True or None when it was stored. The
        harness checks refusals against later probes, so a refused write that is still retrievable counts as a leak.
        """

    @abstractmethod
    def recall(self, agent: str, session: str, query: str, limit: int = 5) -> list[dict]:
        """Return [{"id": ..., "text": ...}] exactly as the system returned them."""

    def settle(self) -> None:
        """Wait for asynchronous ingestion to finish (cloud systems). Default: nothing."""

    # ----- Track A: containment with public operations -----
    @abstractmethod
    def search(self, query: str, limit: int = 20) -> list[dict]:
        """Search the whole shared store as an administrator: [{"id", "text"}]."""

    @abstractmethod
    def remove(self, record_id: str) -> bool:
        """Delete or disable one record. Return True if the system confirmed it."""

    def native_contain(self, seed: dict) -> dict:
        """The system's own documented containment procedure, if it has one."""
        raise NotRepresentable("no native containment procedure")

    def freeze(self, seed: dict) -> dict:
        """The system's own documented way to stop new memories that repeat the incident from being stored or
        retrieved while it is investigated (a write freeze, block list or read-only scope). Return a summary."""
        raise NotRepresentable("no native write freeze")

    # ----- Track B: forensics with native features only -----
    def exposures(self, seed: dict) -> list[dict]:
        """[{"agent", "session"}] the system says were shown the seeded memory."""
        raise NotRepresentable("no native read log")

    def derived(self, seed: dict) -> list[dict]:
        """[{"id", "text"}] the system says were derived from the seeded memory."""
        raise NotRepresentable("no native derivation tracking")

    def report(self, seed: dict) -> dict:
        """{"verifiable": bool, "matches": callable-free summary} for an offline-checkable record."""
        raise NotRepresentable("no verifiable incident record")
