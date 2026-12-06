"""Receipt schema, Ed25519 envelopes and the workspace receipt chain."""

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .encoding import ZERO, jcs, sha, tag, uint, unhex

FIELDS = {
    "v",
    "workspace",
    "gateway_key_id",
    "agent_id",
    "session_id",
    "request_id",
    "op",
    "decision",
    "pack_id",
    "parent_pack_id",
    "policy_hash",
    "t_gateway",
    "seq",
    "prev",
}


def sign(key, domain, body):
    return key.sign(tag(domain) + jcs(body)).hex()


def authentic(public_hex, domain, body, signature):
    key = Ed25519PublicKey.from_public_bytes(unhex(public_hex, 32))
    try:
        key.verify(unhex(signature, 64), tag(domain) + jcs(body))
    except InvalidSignature:
        return False
    return True


def validate(receipt):
    write = receipt["op"] == "write"
    fields = FIELDS
    if "tool" in receipt:  # AtMem extension. Original v1 vectors omit it.
        if not isinstance(receipt["tool"], str) or not receipt["tool"]:
            raise ValueError("invalid tool")
        fields = fields | {"tool"}
    if receipt.keys() != (fields | {"written_commit", "derived_from"} if write else fields):
        raise ValueError("invalid receipt fields")
    if uint(receipt["v"]) != 1 or uint(receipt["seq"]) == 0:
        raise ValueError("invalid version or sequence")
    uint(receipt["t_gateway"])
    for field in ("workspace", "gateway_key_id", "agent_id", "session_id", "request_id"):
        if not isinstance(receipt[field], str) or not receipt[field]:
            raise ValueError(f"invalid {field}")
    if receipt["op"] not in ("read", "deny", "write") or receipt["decision"] not in ("allow", "deny"):
        raise ValueError("invalid operation or decision")
    if (
        receipt["op"] == "deny"
        and receipt["decision"] != "deny"
        or write
        and receipt["decision"] != "allow"
    ):
        raise ValueError("incompatible operation and decision")
    for field in ("pack_id", "policy_hash", "prev"):
        unhex(receipt[field], 32)
    if receipt["parent_pack_id"] is not None:
        unhex(receipt["parent_pack_id"], 32)
    if write:
        unhex(receipt["written_commit"], 32)
        if not isinstance(receipt["derived_from"], list):
            raise ValueError("invalid lineage list")
        for source in receipt["derived_from"]:
            unhex(source, 32)


def entry(signed):
    return sha(tag("entry") + jcs(signed["receipt"]) + unhex(signed["sig"], 64))


def previous(signed):
    return sha(tag("chain") + jcs({"receipt": signed["receipt"], "sig": signed["sig"]})).hex()


class ReceiptChain:
    """Single-writer chain for one workspace and one gateway log."""

    def __init__(self, workspace, gateway_key_id, key):
        self.workspace = workspace
        self.key_id = gateway_key_id
        self.key = key
        self.seq = 0
        self.prev = ZERO.hex()
        self.last_time = 0

    def issue(
        self,
        pack,
        *,
        agent_id,
        session_id,
        request_id,
        t_gateway,
        op="read",
        decision="allow",
        written_commit=None,
        derived_from=None,
        tool=None,
    ):
        if uint(t_gateway) < self.last_time:
            raise ValueError("receipt time decreased")
        if decision == "deny" and pack["blocks"]:
            raise ValueError("denial disclosed blocks")
        receipt = {
            "v": 1,
            "workspace": self.workspace,
            "gateway_key_id": self.key_id,
            "agent_id": agent_id,
            "session_id": session_id,
            "request_id": request_id,
            "op": op,
            "decision": decision,
            "t_gateway": t_gateway,
            "seq": self.seq + 1,
            "prev": self.prev,
        }
        for field in ("pack_id", "parent_pack_id", "policy_hash"):
            receipt[field] = pack[field]
        if tool is not None:
            receipt["tool"] = tool
        if written_commit is not None:
            receipt["written_commit"] = written_commit
        if derived_from is not None:
            receipt["derived_from"] = list(derived_from)
        validate(receipt)
        signed = {"receipt": receipt, "sig": sign(self.key, "receipt", receipt)}
        self.prev = previous(signed)
        self.seq += 1
        self.last_time = t_gateway
        return signed
