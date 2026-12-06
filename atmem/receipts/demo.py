"""A synthetic two-agent workspace, also used to generate interoperability vectors."""

import secrets

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .blocks import block
from .log import Log
from .packs import pack, policy_hash
from .receipts import ReceiptChain
from .witness import Witness


def demo(secret=None, gateway=None, witness_key=None):
    secret = secrets.token_bytes(32) if secret is None else secret
    gateway = gateway or Ed25519PrivateKey.generate()
    witness_key = witness_key or Ed25519PrivateKey.generate()
    public = gateway.public_key().public_bytes_raw().hex()
    trust = {
        "workspace": "synthetic",
        "gateway_key_id": "g1",
        "gateway_public": public,
        "witnesses": {"w1": witness_key.public_key().public_bytes_raw().hex()},
    }
    log = Log("g1", gateway)
    chain = ReceiptChain("synthetic", "g1", gateway)
    witness = Witness("w1", witness_key, "g1", public)
    snapshot = {"grant": ["synthetic-read"]}
    policy = policy_hash(secret, snapshot)

    def item(n):
        meta = {"source_id": "source", "item_id": str(n), "version": 1, "media_type": "text/plain"}
        return block(secret, meta, f"synthetic value {n}".encode())

    first, second, output, last = [item(i) for i in range(4)]
    initial = pack([first, second], policy)
    delta = pack([second, first], policy, initial["pack_id"])
    shared = pack([output], policy)
    empty = pack([], policy)
    records: list[dict] = []
    heads: list[dict] = []

    def issue(packed, agent, **kwargs):
        n = len(records) + 1
        signed = chain.issue(
            packed, agent_id=agent, session_id="s1", request_id=f"q{n}", t_gateway=1000 + n, **kwargs
        )
        log.append(signed)
        records.append({"signed": signed, "pack": packed})

    def checkpoint():
        old = heads[-1]["sth"]["size"] if heads else 0
        size = len(log.tree)
        head = log.head(1000 + size)
        proof = log.tree.consistency(old)
        head["witnesses"] = [witness.cosign(head, proof, head["sth"]["t"])]
        head["consistency"] = [h.hex() for h in proof]
        for i in range(old, size):
            records[i]["inclusion"] = {"head": len(heads), "path": [h.hex() for h in log.tree.inclusion(i)]}
        heads.append(head)

    issue(initial, "a1")
    checkpoint()
    issue(delta, "a1")
    issue(empty, "a1", op="write", written_commit=output["commit"], derived_from=[delta["pack_id"]])
    checkpoint()
    issue(shared, "a2")
    issue(empty, "a2", op="write", written_commit=last["commit"], derived_from=[shared["pack_id"]])
    issue(empty, "a2", op="deny", decision="deny")
    checkpoint()
    bundle = {
        "public_keys": {"gateway": public, "witnesses": trust["witnesses"].copy()},
        "records": records,
        "heads": heads,
    }
    return bundle, trust
