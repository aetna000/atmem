"""Run with .venv/bin/python scripts/generate_vectors.py after pip install -e ."""

import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from atmem.receipts.demo import demo
from atmem.receipts.encoding import jcs
from atmem.receipts.receipts import entry, previous


def vectors():
    secret, gateway_seed, witness_seed = [bytes(range(n, n + 32)) for n in (0, 32, 64)]
    bundle, trust = demo(
        secret,
        Ed25519PrivateKey.from_private_bytes(gateway_seed),
        Ed25519PrivateKey.from_private_bytes(witness_seed),
    )
    signed = bundle["records"][0]["signed"]
    return {
        "description": "Public synthetic test keys; never use in a deployment.",
        "workspace_secret": secret.hex(),
        "gateway_seed": gateway_seed.hex(),
        "witness_seed": witness_seed.hex(),
        "policy_snapshot": {"grant": ["synthetic-read"]},
        "receipt_1_jcs_utf8": jcs(signed["receipt"]).hex(),
        "receipt_1_entry": entry(signed).hex(),
        "receipt_1_chain_digest": previous(signed),
        "trust": trust,
        "bundle": bundle,
    }


if __name__ == "__main__":
    path = Path(__file__).with_name("test-vectors.json")
    path.write_text(json.dumps(vectors(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
