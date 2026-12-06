"""Offline proof of a contiguous local gateway window, anchored to a trusted public key."""

from __future__ import annotations

import json

from .encoding import ZERO, sha, uint, unhex
from .journal import JournalTree
from .log import check_head
from .merkle import Tree, verify_consistency, verify_inclusion
from .packs import pack_id
from .receipts import authentic, entry, previous, sign, validate
from .shim import WIRE_ERRORS, Kind
from .verify import Report


def export_window(journal, since):
    with journal.transaction():
        head = journal.checkpoint(force=True)
    with journal.transaction(write=False):
        size = head["sth"]["size"]
        tree = JournalTree(journal.db, journal.stream, size)
        records = []
        for row in journal.db.execute(
            "SELECT signed,leaves,seq FROM receipts WHERE stream=? AND t>=? AND seq<=? ORDER BY seq",
            (journal.stream, since, size),
        ):
            records.append(
                {
                    **json.loads(row["signed"]),
                    "leaves": json.loads(row["leaves"]),
                    "path": [p.hex() for p in tree.inclusion(row["seq"] - 1)],
                }
            )
        # A selected write can name a pack served just before --since.
        # Include the signed read and its inclusion path once per dependency.
        seen = set()
        dependencies = []
        for envelope in records:
            r = envelope["receipt"]
            session = (r["agent_id"], r["session_id"])
            if r["op"] == "read":
                seen.add((*session, r["pack_id"]))
            for digest in r.get("derived_from", []):
                ref = (*session, digest)
                if ref in seen:
                    continue
                row = journal.db.execute(
                    """SELECT seq,signed FROM receipts WHERE stream=? AND
                    agent=? AND session=? AND pack=? AND op='read' AND seq<? ORDER BY seq DESC LIMIT 1""",
                    (journal.stream, *ref, r["seq"]),
                ).fetchone()
                if row:
                    dependencies.append(
                        {
                            **json.loads(row["signed"]),
                            "path": [p.hex() for p in tree.inclusion(row["seq"] - 1)],
                        }
                    )
                    seen.add(ref)
        witness = None
        witnessed = journal.db.execute(
            """SELECT head,size,witness FROM heads WHERE stream=? AND
                witness IS NOT NULL AND size<=? ORDER BY size DESC LIMIT 1""",
            (journal.stream, size),
        ).fetchone()
        if witnessed:
            witness = {
                "head": json.loads(witnessed["head"]),
                "cosignature": json.loads(witnessed["witness"]),
                "consistency": [p.hex() for p in tree.consistency(witnessed["size"])],
            }
        start = records[0]["receipt"]["seq"] if records else size + 1
        window = {
            "workspace": journal.workspace,
            "head": head["sth"],
            "first": start,
            "since": since,
            "witnessed": bool(witness),
        }
        return {
            "format": "atmem-receipts-window-v1",
            "publicKey": journal.public,
            "head": head,
            "window": window,
            "windowSig": sign(journal.key, "window", window),
            "records": records,
            "dependencies": dependencies,
            "witness": witness,
        }


def verify_window(bundle, public, witness_public=None):
    report = Report()
    try:
        if bundle["format"] != "atmem-receipts-window-v1" or public != bundle["publicKey"]:
            raise ValueError("unexpected bundle format or gateway key")
        key_id = sha(unhex(public, 32)).hex()[:16]
        size, root = check_head(bundle["head"], key_id, public)
        window = bundle["window"]
        if window["head"] != bundle["head"]["sth"] or not authentic(
            public, "window", window, bundle["windowSig"]
        ):
            raise ValueError("invalid signed export window")
        first = uint(window["first"])
        records = bundle["records"]
        if not 1 <= first <= size + 1 or len(records) != size - first + 1:
            report.add(Kind.GAP, "records", "incomplete export window")
        prev, stamp = ZERO.hex() if first == 1 else None, uint(window["since"])
        served = set()
        for prior in bundle["dependencies"]:
            r = prior["receipt"]
            validate(r)
            if (
                r["op"] != "read"
                or r["seq"] >= first
                or r["workspace"] != window["workspace"]
                or r["gateway_key_id"] != key_id
                or not authentic(public, "receipt", r, prior["sig"])
                or not verify_inclusion(
                    entry(prior), r["seq"] - 1, size, root, [unhex(p, 32) for p in prior["path"]]
                )
            ):
                report.add(Kind.LINEAGE_UNSERVED, "dependencies", "invalid preceding read")
            else:
                served.add((r["agent_id"], r["session_id"], r["pack_id"]))
        if window["witnessed"] or bundle.get("witness") is not None:
            try:
                witness = bundle["witness"]
                old_size, old_root = check_head(witness["head"], key_id, public)
                cosig = witness["cosignature"]
                sth = witness["head"]["sth"]
                if (
                    not witness_public
                    or uint(cosig["t_witness"]) < sth["t"]
                    or not authentic(
                        witness_public,
                        "witness",
                        {"sth": sth, "t_witness": cosig["t_witness"]},
                        cosig["sig"],
                    )
                ):
                    raise ValueError(
                        "independently trusted witness public key and valid signature required"
                    )
                if not verify_consistency(
                    old_size, size, old_root, root, [unhex(p, 32) for p in witness["consistency"]]
                ):
                    report.add(Kind.FORK, "witness", "inconsistent with witnessed prefix")
            except WIRE_ERRORS as error:
                report.add(Kind.INVALID_WITNESS, "witness", str(error))
        for seq, signed in enumerate(records, first):
            r = signed["receipt"]
            where = f"seq {seq}"
            validate(r)
            if (
                not r.get("tool")
                or r["workspace"] != window["workspace"]
                or r["gateway_key_id"] != key_id
                or not authentic(public, "receipt", r, signed["sig"])
            ):
                report.add(Kind.TAMPERED_RECEIPT, where, "invalid receipt signature or identity")
            if r["seq"] != seq:
                report.add(Kind.GAP, where, "non-contiguous sequence")
            if prev is not None and r["prev"] != prev:
                report.add(Kind.CHAIN_BREAK, where, "previous digest mismatch")
            if not stamp <= r["t_gateway"] <= window["head"]["t"]:
                report.add(Kind.BACKDATED, where, "timestamp outside window")
            leaves = [unhex(c, 32) for c in signed["leaves"]]
            if (
                pack_id(Tree(leaves).root(), r["policy_hash"], r["parent_pack_id"], len(leaves))
                != r["pack_id"]
                or r["op"] != "read"
                and leaves
            ):
                report.add(Kind.PACK_MISMATCH, where, "ordered commitments differ")
            if not verify_inclusion(
                entry(signed), seq - 1, size, root, [unhex(p, 32) for p in signed["path"]]
            ):
                report.add(Kind.NOT_INCLUDED, where, "invalid inclusion proof")
            if r["op"] == "read":
                served.add((r["agent_id"], r["session_id"], r["pack_id"]))
            if any((r["agent_id"], r["session_id"], p) not in served for p in r.get("derived_from", [])):
                report.add(Kind.LINEAGE_UNSERVED, where, "unobserved session pack")
            prev, stamp = previous(signed), r["t_gateway"]
    except WIRE_ERRORS as error:
        report.add(Kind.INVALID_BUNDLE, "bundle", str(error))
    return report


def verified(row):
    try:
        signed = json.loads(row["signed"])
        r = signed["receipt"]
        validate(r)
        if (r["seq"], r["t_gateway"], r["agent_id"], r["session_id"], r["op"], r["pack_id"]) != (
            row["seq"],
            row["t"],
            row["agent"],
            row["session"],
            row["op"],
            row["pack"],
        ):
            return False
        if (
            r["gateway_key_id"] != sha(unhex(row["public"], 32)).hex()[:16]
            or row["stream"] != r["workspace"] + "/" + r["gateway_key_id"]
        ):
            return False
        leaves = [unhex(c, 32) for c in json.loads(row["leaves"])]
        return (
            entry(signed).hex() == row["id"]
            and authentic(row["public"], "receipt", r, signed["sig"])
            and pack_id(Tree(leaves).root(), r["policy_hash"], r["parent_pack_id"], len(leaves))
            == r["pack_id"]
        )
    except WIRE_ERRORS:
        return False
