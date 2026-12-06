"""Verified exposure and forward write-lineage queries on a bundle snapshot."""

from collections import defaultdict
from copy import deepcopy

from .encoding import uint, unhex
from .verify import verify


class ExposureIndex:
    def __init__(self, bundle, trust):
        snapshot = deepcopy(bundle)
        report = verify(snapshot, trust)
        if not report.valid:
            raise ValueError(report.as_dict())
        self._records = snapshot["records"]
        self._by_commit = defaultdict(list)
        for i, record in enumerate(self._records):
            for digest in {b["commit"] for b in record["pack"]["blocks"]}:
                self._by_commit[digest].append(i)

    def exposure(self, commit, since=0, *, until=None):
        """Return verified receipt records in the inclusive incident window."""
        unhex(commit, 32)
        uint(since)
        if until is not None:
            uint(until)
        matches = []
        for i in self._by_commit.get(commit, ()):
            record = self._records[i]
            timestamp = record["signed"]["receipt"]["t_gateway"]
            if timestamp >= since and (until is None or timestamp <= until):
                matches.append(deepcopy(record))
        return matches

    def lineage(self, commit, since=0, *, until=None):
        """Follow claimed dependencies from exposure at or after the incident time."""
        unhex(commit, 32)
        uint(since)
        if until is not None:
            uint(until)
        exposed = set(self._by_commit.get(commit, ()))
        claimed_packs = set()
        writes = []
        for i, record in enumerate(self._records):
            receipt = record["signed"]["receipt"]
            if receipt["t_gateway"] < since:
                continue
            if until is not None and receipt["t_gateway"] > until:
                break
            agent = receipt["agent_id"]
            if receipt["op"] == "read" and receipt["decision"] == "allow" and i in exposed:
                claimed_packs.add((agent, receipt["pack_id"]))
            if receipt["op"] == "write" and any(
                (agent, source) in claimed_packs for source in receipt["derived_from"]
            ):
                writes.append(deepcopy(record))
                exposed.update(self._by_commit.get(receipt["written_commit"], ()))
        return writes
