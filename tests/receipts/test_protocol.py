import json
import runpy
from copy import deepcopy
from pathlib import Path

import pytest

from atmem.receipts.blocks import block, erase
from atmem.receipts.cli import main
from atmem.receipts.encoding import unhex
from atmem.receipts.index import ExposureIndex
from atmem.receipts.merkle import EMPTY
from atmem.receipts.packs import pack
from atmem.receipts.receipts import ReceiptChain, sign
from atmem.receipts.shim import Kind, Rejected, accept, audit_inclusion
from atmem.receipts.verify import verify
from atmem.receipts.witness import Witness

from .conftest import VECTOR_PATH, seal


def kinds(bundle, trust, **kwargs):
    return {f.kind for f in verify(bundle, trust, **kwargs).findings}


def test_vector_regeneration_and_full_verification(vectors, case):
    script = VECTOR_PATH.with_name("generate_vectors.py")
    fresh = runpy.run_path(str(script))["vectors"]()
    assert json.dumps(fresh, indent=2, sort_keys=True) + "\n" == VECTOR_PATH.read_text()
    report = verify(*case)
    assert report.as_dict() == {"valid": True, "findings": []}


def test_erasure_and_undisclosed_openings(case):
    record = case[0]["records"][0]
    item = record["pack"]["blocks"][0]
    digest = item["commit"]
    erase(item)
    assert item == {"commit": digest, "erased": True}
    report = verify(*case)
    assert report.valid and [f.kind for f in report.findings] == [Kind.ERASED]
    del item["erased"]
    assert verify(*case).as_dict() == {"valid": True, "findings": []}
    item["content"] = "00"
    assert Kind.TAMPERED_BLOCK in kinds(*case)


def test_shim_checks_context_and_rejects_erasure(case):
    bundle, trust = case
    record = bundle["records"][0]
    packed, signed = record["pack"], record["signed"]
    ctx = {"agent_id": "a1", "session_id": "s1", "request_id": "q1"}
    accept(signed, packed, trust, **ctx, expected_policy=packed["policy_hash"])
    for field in ctx:
        with pytest.raises(Rejected) as err:
            accept(signed, packed, trust, **(ctx | {field: "other"}))
        assert err.value.kind == Kind.REQUEST_MISMATCH
    with pytest.raises(Rejected) as err:
        accept(signed, packed, trust, **ctx, expected_policy="ab" * 32)
    assert err.value.kind == Kind.POLICY_MISMATCH
    packed["blocks"].reverse()
    with pytest.raises(Rejected) as err:
        accept(signed, packed, trust, **ctx)
    assert err.value.kind == Kind.PACK_MISMATCH
    erase(packed["blocks"][0])
    with pytest.raises(Rejected) as err:
        accept(signed, packed, trust, **ctx)
    assert err.value.kind == Kind.TAMPERED_BLOCK
    signed["sig"] = "00" * 64
    with pytest.raises(Rejected) as err:
        accept(signed, packed, trust, **ctx)
    assert err.value.kind == Kind.TAMPERED_RECEIPT


def test_shim_merge_deadline(case):
    bundle, trust = case
    record, head = bundle["records"][0], bundle["heads"][0]
    signed = record["signed"]
    assert audit_inclusion(signed, trust, now=1001, head=head, path=[])
    assert not audit_inclusion(signed, trust, now=1060)
    with pytest.raises(Rejected, match="deadline"):
        audit_inclusion(signed, trust, now=1061)
    with pytest.raises(Rejected, match="deadline"):
        audit_inclusion(signed, trust, now=1002, mmd=1, head=head)
    with pytest.raises(Rejected, match="invalid inclusion"):
        audit_inclusion(signed, trust, now=1002, head=head, path=["00" * 32])
    with pytest.raises(Rejected, match="witnessed head"):
        audit_inclusion(signed, trust, now=1000, head=head, path=[])


def test_delta_denial_and_parent_scope(case, keys):
    records = case[0]["records"]
    delta = records[1]
    assert delta["pack"]["parent_pack_id"] == records[0]["pack"]["pack_id"]
    delta["signed"]["receipt"]["session_id"] = "another-session"
    records[-1]["signed"]["receipt"]["op"] = "read"
    seal(*case, keys)
    assert kinds(*case) == {Kind.INVALID_PARENT}
    delta["signed"]["receipt"]["session_id"] = "s1"
    records[0]["signed"]["receipt"]["decision"] = "deny"
    seal(*case, keys)
    assert Kind.PACK_MISMATCH in kinds(*case)


def test_issuer_failure_does_not_advance_chain(case, keys):
    chain = ReceiptChain("synthetic", "g1", keys[0])
    packed = case[0]["records"][0]["pack"]
    args = {"agent_id": "a", "session_id": "s", "request_id": "q", "t_gateway": 1}
    for invalid in [
        {"op": "write"},
        {"decision": "deny"},
        {"op": "wrong"},
        {"op": "deny"},
        {"written_commit": "ff" * 32},
    ]:
        with pytest.raises(ValueError):
            chain.issue(packed, **args, **invalid)
    assert chain.issue(packed, **args)["receipt"]["seq"] == 1
    with pytest.raises(ValueError, match="decreased"):
        chain.issue(packed, **(args | {"t_gateway": 0}))
    assert chain.seq == 1


def test_witness_consistency_and_atomic_rejection(case, keys):
    bundle, trust = case
    first, second = bundle["heads"][:2]
    witness = Witness("w1", keys[1], "g1", trust["gateway_public"])
    witness.cosign(first, [], 1001)
    with pytest.raises(ValueError, match="FORK"):
        witness.cosign(second, [bytes(32)], 1003)
    assert len(witness.history) == 1
    proof = [unhex(h) for h in second["consistency"]]
    witness.cosign(second, proof, 1003)
    witness.cosign(second, [], 1004)
    with pytest.raises(ValueError, match="ROLLBACK"):
        witness.cosign(first, [], 1005)
    with pytest.raises(ValueError, match="after witness"):
        witness.cosign(second, [], 1)
    fork = deepcopy(second)
    fork["sth"]["root"] = "cc" * 32
    fork["sig"] = sign(keys[0], "sth", fork["sth"])
    with pytest.raises(ValueError, match="FORK"):
        witness.cosign(fork, [], 1005)
    assert len(witness.history) == 3


def test_multiple_witnesses_and_key_substitution(case, keys):
    bundle, trust = case
    witness = Witness("w2", keys[0], "g1", trust["gateway_public"])
    trust["witnesses"]["w2"] = trust["gateway_public"]
    bundle["public_keys"]["witnesses"].update(trust["witnesses"])
    for head in bundle["heads"]:
        proof = [unhex(h) for h in head["consistency"]]
        head["witnesses"].append(witness.cosign(head, proof, head["sth"]["t"]))
    assert verify(*case).valid
    bundle["heads"][0]["witnesses"][1]["sig"] = "00" * 64
    assert Kind.INVALID_WITNESS in kinds(*case)
    bundle["public_keys"]["gateway"] = trust["witnesses"]["w1"]
    assert Kind.INVALID_BUNDLE in kinds(*case)


def test_empty_witnessed_log_and_empty_pack(case, keys):
    bundle, _trust = case
    bundle["records"] = []
    head = seal(*case, keys)
    assert head["sth"]["root"] == EMPTY.hex()
    assert pack([], "00" * 32)["root"] == EMPTY.hex()
    assert verify(*case).valid
    head["sth"]["root"] = "aa" * 32
    assert Kind.INVALID_HEAD in kinds(*case)


@pytest.mark.parametrize(
    "corruption,kind",
    [
        ("gateway signature", Kind.INVALID_HEAD),
        ("witness time", Kind.INVALID_WITNESS),
        ("witness key", Kind.INVALID_WITNESS),
        ("consistency", Kind.FORK),
        ("malformed consistency", Kind.FORK),
        ("inclusion", Kind.NOT_INCLUDED),
        ("wrong head", Kind.NOT_INCLUDED),
        ("remove suffix", Kind.GAP),
        ("remove heads", Kind.INVALID_BUNDLE),
        ("invalid time", Kind.INVALID_BUNDLE),
    ],
)
def test_bundle_evidence_rejected(case, corruption, kind):
    bundle, trust = case
    head = bundle["heads"][1]
    if corruption == "gateway signature":
        head["sig"] = "11" * 64
    elif corruption == "witness time":
        head["witnesses"][0]["t_witness"] += 1
    elif corruption == "witness key":
        head["witnesses"][0]["witness_id"] = "unknown"
    elif corruption == "consistency":
        head["consistency"].pop()
    elif corruption == "malformed consistency":
        head["consistency"][0] = "na"
    elif corruption == "inclusion":
        bundle["records"][1]["inclusion"]["path"] = None
    elif corruption == "wrong head":
        bundle["records"][1]["inclusion"]["head"] = True
    elif corruption == "remove suffix":
        bundle["records"].pop()
    elif corruption == "remove heads":
        bundle["heads"].clear()
    else:
        assert kind in kinds(*case, mmd=-1)
        return
    assert kind in kinds(bundle, trust)


def test_exposure_and_cross_agent_temporal_lineage(case):
    bundle, trust = case
    records = bundle["records"]
    target = records[0]["pack"]["blocks"][0]["commit"]
    index = ExposureIndex(bundle, trust)
    assert index.exposure(target, until=1000) == []
    assert index.exposure(target, until=1001) == records[:1]
    assert index.exposure(target, until=1010) == records[:2]
    assert index.exposure(target, 1002) == records[1:2]
    assert index.lineage(target, 1003) == []
    assert index.lineage(target, until=1003) == [records[2]]
    assert index.lineage(target, until=1010) == [records[2], records[4]]
    assert index.lineage("00" * 32, 1010) == []
    result = index.exposure(target, until=1001)
    result[0]["signed"].clear()
    records[0]["inclusion"]["head"] = 2
    assert index.exposure(target, until=1001)[0]["signed"]
    with pytest.raises(ValueError):
        ExposureIndex(bundle, trust)


def test_cli(case, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["demo"]) == 0
    assert json.loads(capsys.readouterr().out)["valid"]
    Path("bundle.json").write_text(json.dumps(case[0]))
    assert main(["verify", "bundle.json"]) == 1
    assert not json.loads(capsys.readouterr().out)["valid"]
    Path("ctxproof-trust.json").write_text(json.dumps(case[1]))
    assert main(["verify", "bundle.json", "--now", "1100"]) == 0
    assert json.loads(capsys.readouterr().out) == {"valid": True, "findings": []}
    Path("bundle.json").write_text('{"records":[],"records":[]}')
    assert main(["verify", "bundle.json"]) == 1
    assert "duplicate" in json.loads(capsys.readouterr().out)["findings"][0]["detail"]


def test_invalid_metadata_and_key():
    with pytest.raises(ValueError, match="metadata"):
        block(bytes(32), {}, b"x")
    with pytest.raises(ValueError, match="secret"):
        block(b"", {"source_id": "s", "item_id": "1", "media_type": "text", "version": 1}, b"x")


def test_erasure_of_every_retained_opening(case):
    bundle, trust = case
    for record in bundle["records"]:
        for item in record["pack"]["blocks"]:
            erase(item)
            assert set(item) == {"commit", "erased"}
    report = verify(bundle, trust)
    assert report.valid and {f.kind for f in report.findings} == {Kind.ERASED}
    assert len(report.findings) == 5


def test_late_witness_cannot_establish_timely_inclusion(case, keys):
    bundle, trust = case
    head = seal(*case, keys, head_time=1066)
    record = bundle["records"][0]
    with pytest.raises(Rejected, match="timely inclusion is unproven"):
        audit_inclusion(record["signed"], trust, now=1066, head=head, path=record["inclusion"]["path"])
    assert kinds(*case) == {Kind.NOT_INCLUDED}
    assert verify(*case, mmd=70).valid
    assert Kind.INVALID_WITNESS in kinds(*case, now=1065)


def test_later_inclusion_path_with_timely_consistent_prefix(case, keys):
    bundle, trust = case
    timely = deepcopy(bundle["heads"])
    late = seal(*case, keys, head_time=1100)
    bundle["heads"] = timely + [late]
    for record in bundle["records"]:
        record["inclusion"]["head"] = 3
    assert verify(bundle, trust).valid


def test_deadline_boundary_and_missing_path_evidence(case, keys):
    bundle, trust = case
    head = seal(*case, keys, head_time=1061)
    record = bundle["records"][0]
    assert audit_inclusion(record["signed"], trust, now=1061, head=head, path=record["inclusion"]["path"])
    del record["inclusion"]
    report = verify(bundle, trust, now=1061)
    assert [f.kind for f in report.findings] == [Kind.NOT_INCLUDED]
    assert "deadline" in report.findings[0].detail
    assert report.findings[0].evidence["head"]["sth"] == head["sth"]


def test_including_head_predating_receipt(case, keys):
    seal(*case, keys, head_time=1005)
    assert kinds(*case) == {Kind.BACKDATED}


def test_bad_sth_identity(case):
    bundle, trust = case
    bundle["heads"][0]["sth"]["gateway_key_id"] = "other"
    assert Kind.INVALID_HEAD in kinds(bundle, trust)


@pytest.mark.parametrize(
    "field,value", [("v", 2), ("seq", 0), ("request_id", ""), ("derived_from", "ab" * 32)]
)
def test_reject_even_signed_invalid_receipt(case, keys, field, value):
    case[0]["records"][2]["signed"]["receipt"][field] = value
    seal(*case, keys)
    assert Kind.TAMPERED_RECEIPT in kinds(*case)


def test_malformed_witness_list_and_block_list(case):
    bundle, trust = case
    bundle["heads"][0]["witnesses"] = {}
    bundle["records"][0]["pack"]["blocks"] = {}
    assert {Kind.INVALID_WITNESS, Kind.PACK_MISMATCH} <= kinds(bundle, trust)


def test_backdated_gateway_head(case, keys):
    head = case[0]["heads"][1]
    head["sth"]["t"] = 1000
    head["sig"] = sign(keys[0], "sth", head["sth"])
    witness = head["witnesses"][0]
    witness["sig"] = sign(keys[1], "witness", {"sth": head["sth"], "t_witness": witness["t_witness"]})
    findings = verify(*case).findings
    assert any(f.kind == Kind.BACKDATED and f.location == "heads[1]" for f in findings)


def test_exposure_deduplicates_repeated_leaves(case, keys):
    bundle, trust = case
    record = bundle["records"][0]
    item = record["pack"]["blocks"][0]
    duplicate = pack([item, item], record["pack"]["policy_hash"])
    record["pack"] = duplicate
    record["signed"]["receipt"]["pack_id"] = duplicate["pack_id"]
    bundle["records"] = [record]
    seal(bundle, trust, keys)
    assert ExposureIndex(bundle, trust).exposure(item["commit"]) == [record]


def test_delta_after_denied_pack(case, keys):
    bundle, trust = case
    denied = bundle["records"][-1]
    after = bundle["records"][0]
    after["pack"] = pack(after["pack"]["blocks"], after["pack"]["policy_hash"], denied["pack"]["pack_id"])
    after["signed"]["receipt"].update(
        agent_id="a2",
        seq=2,
        t_gateway=1007,
        parent_pack_id=denied["pack"]["pack_id"],
        pack_id=after["pack"]["pack_id"],
    )
    denied["signed"]["receipt"]["seq"] = 1
    bundle["records"] = [denied, after]
    seal(bundle, trust, keys)
    assert verify(*case).valid
