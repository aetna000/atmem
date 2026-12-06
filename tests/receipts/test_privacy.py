import secrets

from atmem.receipts.blocks import block
from atmem.receipts.encoding import jcs, sha
from atmem.receipts.packs import policy_hash
from atmem.receipts.witness import Witness


def test_no_content_or_salts_in_witness_input_or_retained_state(case, keys):
    bundle, trust = case
    witness = Witness("w1", keys[1], "g1", trust["gateway_public"])
    wire = []
    for head in bundle["heads"]:
        incoming = {k: head[k] for k in ("sth", "sig")}
        assert set(incoming["sth"]) == {"size", "root", "t", "gateway_key_id"}
        proof = [bytes.fromhex(h) for h in head["consistency"]]
        expected = head["witnesses"][0]
        assert witness.cosign(incoming, proof, expected["t_witness"]) == expected
        wire.extend([incoming, head["consistency"], expected])
    assert witness.history == tuple(
        (h["sth"]["size"], bytes.fromhex(h["sth"]["root"])) for h in bundle["heads"]
    )
    visible = jcs(wire)
    for row in bundle["records"]:
        for b in row["pack"]["blocks"]:
            for secret in (
                b["content"].encode(),
                bytes.fromhex(b["content"]),
                b["salt"].encode(),
                jcs(b["meta"]),
            ):
                assert secret not in visible
    assert b"policy_hash" not in visible and b"agent_id" not in visible


def test_workspace_separation_and_stability(case):
    key1, key2 = secrets.token_bytes(32), secrets.token_bytes(32)
    meta = case[0]["records"][0]["pack"]["blocks"][0]["meta"]
    content = b"yes"
    first = block(key1, meta, content)
    assert first == block(key1, meta, content)
    assert first["commit"] != block(key2, meta, content)["commit"]
    assert first["salt"] != block(key2, meta, content)["salt"]
    assert first["commit"] != block(key1, meta | {"version": 2}, content)["commit"]
    assert policy_hash(key1, {}) != policy_hash(key2, {})


def test_dictionary_with_known_candidates_without_workspace_secret(case):
    meta = case[0]["records"][0]["pack"]["blocks"][0]["meta"]
    candidates = [b"allow", b"deny", b"pending"]
    key = secrets.token_bytes(32)
    target = block(key, meta, candidates[1])["commit"]
    # Give the observer even the target block commitment and exact metadata.
    guessed = {block(bytes(32), meta, c)["commit"] for c in candidates}
    guessed.update(sha(c).hex() for c in candidates)
    assert target not in guessed
    assert [c for c in candidates if block(key, meta, c)["commit"] == target] == [b"deny"]
