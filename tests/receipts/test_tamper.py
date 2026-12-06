from copy import deepcopy

import pytest

from atmem.receipts.receipts import authentic, sign
from atmem.receipts.shim import Kind
from atmem.receipts.verify import verify

from .conftest import seal


def detect(case, kind):
    report = verify(*case)
    assert not report.valid
    return next(f for f in report.findings if f.kind == kind)


def test_modified_content(case):
    case[0]["records"][0]["pack"]["blocks"][0]["content"] += "00"
    detect(case, Kind.TAMPERED_BLOCK)


def test_swapped_order(case):
    case[0]["records"][0]["pack"]["blocks"].reverse()
    detect(case, Kind.PACK_MISMATCH)


def test_dropped_block(case):
    case[0]["records"][0]["pack"]["blocks"].pop()
    detect(case, Kind.PACK_MISMATCH)


def test_modified_receipt_field(case):
    case[0]["records"][0]["signed"]["receipt"]["request_id"] = "other"
    detect(case, Kind.TAMPERED_RECEIPT)


def test_forged_receipt_signature(case, keys):
    signed = case[0]["records"][0]["signed"]
    signed["sig"] = sign(keys[1], "receipt", signed["receipt"])
    detect(case, Kind.TAMPERED_RECEIPT)


def test_sequence_gap(case, keys):
    case[0]["records"][-1]["signed"]["receipt"]["seq"] += 1
    seal(*case, keys)
    detect(case, Kind.GAP)


def test_broken_chain(case, keys):
    case[0]["records"][2]["signed"]["receipt"]["prev"] = "ff" * 32
    seal(*case, keys, preserve_prev=True)
    detect(case, Kind.CHAIN_BREAK)


def test_rollback_after_longer_cosigned_head(case, keys):
    bundle, trust = case
    head = deepcopy(bundle["heads"][0])
    head["sth"]["t"] += 20
    head["sig"] = sign(keys[0], "sth", head["sth"])
    head["witnesses"] = []  # Honest witness refused this new, smaller signed head.
    bundle["heads"].append(head)
    evidence = detect(case, Kind.ROLLBACK).evidence["heads"]
    assert [h["sth"]["size"] for h in evidence] == [6, 1]
    assert all(authentic(trust["gateway_public"], "sth", h["sth"], h["sig"]) for h in evidence)


def test_split_view(case, keys):
    bundle, trust = case
    head = deepcopy(bundle["heads"][-1])
    head["sth"]["root"] = "34" * 32
    head["sig"] = sign(keys[0], "sth", head["sth"])
    head["witnesses"] = []
    bundle["heads"].append(head)
    pair = detect(case, Kind.FORK).evidence["heads"]
    assert pair[0]["sth"]["root"] != pair[1]["sth"]["root"]
    assert pair[0]["sth"]["size"] == pair[1]["sth"]["size"]
    assert all(authentic(trust["gateway_public"], "sth", h["sth"], h["sig"]) for h in pair)


def test_receipt_never_included_after_mmd(case, keys):
    head = seal(*case, keys, log_count=5, head_time=1067)
    finding = next(
        f for f in verify(*case).findings if f.kind == Kind.NOT_INCLUDED and f.location == "records[5]"
    )
    assert finding.evidence["head"]["sth"] == head["sth"]
    assert finding.evidence["head"]["witnesses"] == head["witnesses"]
    assert finding.evidence["signed"] == case[0]["records"][-1]["signed"]
    assert "post-deadline" in finding.detail


def test_backdated_receipt(case, keys):
    case[0]["records"][3]["signed"]["receipt"]["t_gateway"] = 999
    seal(*case, keys)
    detect(case, Kind.BACKDATED)


@pytest.mark.parametrize("agent,source_index", [("a1", 3), ("a2", 1)])
def test_lineage_unserved_or_other_agent(case, keys, agent, source_index):
    records = case[0]["records"]
    claim = records[2]["signed"]["receipt"]
    claim.update(agent_id=agent, derived_from=[records[source_index]["pack"]["pack_id"]])
    seal(*case, keys)
    detect(case, Kind.LINEAGE_UNSERVED)


def test_replayed_from_other_workspace(case, keys):
    case[0]["records"][0]["signed"]["receipt"]["workspace"] = "other-workspace"
    seal(*case, keys)
    detect(case, Kind.WORKSPACE_MISMATCH)


def test_policy_hash_mismatch(case, keys):
    case[0]["records"][0]["signed"]["receipt"]["policy_hash"] = "ab" * 32
    seal(*case, keys)
    detect(case, Kind.POLICY_MISMATCH)
