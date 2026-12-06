"""Offline verification of one complete workspace log, in append order."""

from bisect import bisect_left
from dataclasses import asdict, dataclass, field

from .encoding import ZERO, uint, unhex
from .log import check_head
from .merkle import EMPTY, verify_consistency
from .receipts import previous
from .shim import (
    WIRE_ERRORS,
    Kind,
    Rejected,
    check_pack,
    check_receipt,
    cosignature_times,
    included,
)


@dataclass
class Finding:
    kind: Kind
    location: str
    detail: str
    evidence: dict = field(default_factory=dict)


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)

    @property
    def valid(self):
        return all(f.kind == Kind.ERASED for f in self.findings)

    def as_dict(self):
        return {"valid": self.valid, "findings": [asdict(f) for f in self.findings]}

    def add(self, kind, location, detail, **evidence):
        self.findings.append(Finding(kind, location, detail, evidence))


def _signed_head(head):
    return {"sth": head["sth"], "sig": head["sig"], "witnesses": head.get("witnesses", [])}


def _heads(heads, trust, report, now):
    """Check gateway observations even if a witness refused to cosign a fork."""
    anchors = {}
    by_size: dict[int, dict] = {}
    last = None
    for i, head in enumerate(heads):
        where = f"heads[{i}]"
        try:
            size, root = check_head(head, trust["gateway_key_id"], trust["gateway_public"])
        except WIRE_ERRORS as exc:
            report.add(Kind.INVALID_HEAD, where, str(exc))
            continue
        try:
            times = cosignature_times(head, trust)
            if not times or now is not None and max(times) > now:
                raise ValueError("expected a witnessed head as of audit time")
        except WIRE_ERRORS as exc:
            report.add(Kind.INVALID_WITNESS, where, str(exc))
            times = []
        conflict = by_size.get(size)
        if conflict is not None and conflict["sth"]["root"] != root.hex():
            report.add(
                Kind.FORK,
                where,
                "conflicting signed roots at equal size",
                heads=[_signed_head(conflict), _signed_head(head)],
            )
        by_size.setdefault(size, head)
        if last is not None and head["sth"]["t"] < last["sth"]["t"]:
            report.add(Kind.BACKDATED, where, "gateway head time decreased")
        old, old_root = (
            (0, EMPTY) if last is None else (last["sth"]["size"], unhex(last["sth"]["root"], 32))
        )
        if size < old:
            report.add(
                Kind.ROLLBACK,
                where,
                "smaller head following witnessed head",
                heads=[_signed_head(last), _signed_head(head)],
            )
        else:
            proof = head.get("consistency")
            try:
                consistent = isinstance(proof, list) and verify_consistency(
                    old, size, old_root, root, [unhex(h, 32) for h in proof]
                )
            except WIRE_ERRORS:
                consistent = False
            if not consistent and not (conflict and conflict["sth"]["root"] != root.hex()):
                report.add(
                    Kind.FORK,
                    where,
                    "invalid or missing consistency path",
                    heads=[_signed_head(h) for h in (last, head) if h is not None],
                    consistency=proof,
                )
        if times:
            anchors[i] = head
            last = head

    return anchors


class _Checkpoints:
    """Find timing bounds by leaf position without scanning every head per receipt."""

    def __init__(self, anchors):
        self.anchors = anchors
        ordered = sorted(anchors.values(), key=lambda h: h["sth"]["size"])
        self.sizes = [h["sth"]["size"] for h in ordered]
        self.prefix_latest = [None]
        for head in ordered:
            latest = self.prefix_latest[-1]
            if latest is None or head["sth"]["t"] >= latest["sth"]["t"]:
                latest = head
            self.prefix_latest.append(latest)
        self.earliest_observation = [None] * (len(ordered) + 1)
        earliest = None
        for i in reversed(range(len(ordered))):
            observed = min(w["t_witness"] for w in ordered[i]["witnesses"])
            earliest = observed if earliest is None else min(earliest, observed)
            self.earliest_observation[i] = earliest

    def bounds(self, seq):
        i = bisect_left(self.sizes, seq)
        return self.prefix_latest[i], self.earliest_observation[i]


def _inclusion(record, receipt, checkpoints, report, where, mmd, now):
    signed = record["signed"]
    deadline = receipt["t_gateway"] + mmd
    shorter, observed = checkpoints.bounds(receipt["seq"])
    # seq fixes the entry's position even if a later head eventually includes it.
    late_head = shorter if shorter and shorter["sth"]["t"] > deadline else None
    if late_head is not None:
        report.add(
            Kind.NOT_INCLUDED,
            where,
            "receipt absent from post-deadline prefix",
            signed=signed,
            head=_signed_head(late_head),
        )
    inclusion = record.get("inclusion")
    try:
        if inclusion is not None:
            head = checkpoints.anchors[uint(inclusion["head"])]
            if included(signed, head, inclusion["path"]):
                if head["sth"]["t"] < receipt["t_gateway"]:
                    report.add(Kind.BACKDATED, where, "including head predates receipt")
                if observed > deadline and late_head is None:
                    report.add(
                        Kind.NOT_INCLUDED,
                        where,
                        "timely inclusion is unproven",
                        signed=signed,
                        head=_signed_head(head),
                    )
                return
    except WIRE_ERRORS:
        pass
    if late_head is None:
        checkpoint = checkpoints.prefix_latest[-1]
        overdue = now is not None and now >= deadline
        if checkpoint is not None and checkpoint["sth"]["t"] >= deadline:
            overdue = True
        evidence = {"signed": signed}
        if checkpoint is not None:
            evidence["head"] = _signed_head(checkpoint)
        report.add(
            Kind.NOT_INCLUDED,
            where,
            "missing or invalid inclusion proof" + (" at merge deadline" if overdue else ""),
            **evidence,
        )


def _verify(bundle, trust, report, now, mmd):
    if now is not None:
        uint(now)
    uint(mmd)
    if bundle["public_keys"] != {"gateway": trust["gateway_public"], "witnesses": trust["witnesses"]}:
        report.add(Kind.INVALID_BUNDLE, "public_keys", "bundle keys differ from trusted keys")
    records, heads = bundle["records"], bundle["heads"]
    if not isinstance(records, list) or not isinstance(heads, list) or not heads:
        raise ValueError("expected record list and at least one head")
    anchors = _heads(heads, trust, report, now)
    checkpoints = _Checkpoints(anchors)
    if any(h["sth"]["size"] > len(records) for h in anchors.values()):
        report.add(Kind.GAP, "records", "witnessed prefix has missing receipts")
    prev, last_time = ZERO.hex(), 0
    served: set[tuple[str, str]] = set()
    sessions: dict[tuple[str, str], str] = {}
    for i, record in enumerate(records):
        where = f"records[{i}]"
        try:
            signed = record["signed"]
            receipt = check_receipt(signed, trust)
        except Rejected as exc:
            report.add(exc.kind, where, str(exc))
            continue
        if receipt["seq"] != i + 1:
            report.add(Kind.GAP, where, "non-contiguous sequence")
        if receipt["prev"] != prev:
            report.add(Kind.CHAIN_BREAK, where, "previous signed receipt digest mismatch")
        if receipt["t_gateway"] < last_time:
            report.add(Kind.BACKDATED, where, "receipt time decreased")
        prev, last_time = previous(signed), receipt["t_gateway"]
        _inclusion(record, receipt, checkpoints, report, where, mmd, now)
        pack = record["pack"]
        try:
            check_pack(pack, receipt, False)
        except Rejected as exc:
            report.add(exc.kind, where, str(exc))
            continue
        for j, item in enumerate(pack["blocks"]):
            if item.get("erased"):
                report.add(Kind.ERASED, f"{where}.pack.blocks[{j}]", item["commit"])
        agent = receipt["agent_id"]
        session = agent, receipt["session_id"]
        parent = receipt["parent_pack_id"]
        if parent is not None and sessions.get(session) != parent:
            report.add(Kind.INVALID_PARENT, where, "delta parent is not previous session pack")
        if any((agent, source) not in served for source in receipt.get("derived_from", [])):
            report.add(Kind.LINEAGE_UNSERVED, where, "claimed pack not previously served to agent")
        if receipt["op"] == "read" and receipt["decision"] == "allow":
            served.add((agent, pack["pack_id"]))
        sessions[session] = pack["pack_id"]


def verify(bundle, trust, *, now=None, mmd=60):
    """Trust is supplied by the caller independently of the untrusted bundle."""
    report = Report()
    try:
        _verify(bundle, trust, report, now, mmd)
    except WIRE_ERRORS as exc:
        report.add(Kind.INVALID_BUNDLE, "bundle", str(exc))
    return report
