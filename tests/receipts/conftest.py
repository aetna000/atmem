import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from atmem.receipts.encoding import ZERO
from atmem.receipts.log import Log
from atmem.receipts.receipts import previous, sign
from atmem.receipts.witness import Witness

VECTOR_PATH = Path(__file__).with_name("test-vectors.json")


@pytest.fixture
def vectors():
    return json.loads(VECTOR_PATH.read_text())


@pytest.fixture
def case(vectors):
    return vectors["bundle"], vectors["trust"]


@pytest.fixture
def keys(vectors):
    return tuple(
        Ed25519PrivateKey.from_private_bytes(bytes.fromhex(vectors[name]))
        for name in ("gateway_seed", "witness_seed")
    )


def seal(bundle, trust, keys, *, preserve_prev=False, log_count=None, head_time=1010):
    """Re-sign a synthetic history so semantic tests survive all signature checks."""
    gateway, witness_key = keys
    log = Log("g1", gateway)
    records = bundle["records"]
    size = len(records) if log_count is None else log_count
    prev = ZERO.hex()
    for i, record in enumerate(records):
        signed = record["signed"]
        if not preserve_prev:
            signed["receipt"]["prev"] = prev
        signed["sig"] = sign(gateway, "receipt", signed["receipt"])
        prev = previous(signed)
        record.pop("inclusion", None)
        if i < size:
            log.append(signed)
    head = log.head(head_time)
    witness = Witness("w1", witness_key, "g1", trust["gateway_public"])
    head.update(consistency=[], witnesses=[witness.cosign(head, [], head_time)])
    bundle["heads"] = [head]
    for i in range(size):
        records[i]["inclusion"] = {"head": 0, "path": [h.hex() for h in log.tree.inclusion(i)]}
    return head
