"""Agent-side acceptance checks shared with offline verification."""

from enum import Enum

from .blocks import check_block
from .encoding import uint, unhex
from .log import check_head
from .merkle import Tree, verify_inclusion
from .packs import pack_id
from .receipts import authentic, entry, validate
from .witness import statement


class Kind(str, Enum):
    def __str__(self):
        return self.value

    TAMPERED_RECEIPT = "TAMPERED_RECEIPT"
    TAMPERED_BLOCK = "TAMPERED_BLOCK"
    PACK_MISMATCH = "PACK_MISMATCH"
    POLICY_MISMATCH = "POLICY_MISMATCH"
    WORKSPACE_MISMATCH = "WORKSPACE_MISMATCH"
    REQUEST_MISMATCH = "REQUEST_MISMATCH"
    GAP = "GAP"
    CHAIN_BREAK = "CHAIN_BREAK"
    BACKDATED = "BACKDATED"
    ROLLBACK = "ROLLBACK"
    FORK = "FORK"
    INVALID_HEAD = "INVALID_HEAD"
    INVALID_WITNESS = "INVALID_WITNESS"
    NOT_INCLUDED = "NOT_INCLUDED"
    LINEAGE_UNSERVED = "LINEAGE_UNSERVED"
    INVALID_PARENT = "INVALID_PARENT"
    ERASED = "ERASED"
    INVALID_BUNDLE = "INVALID_BUNDLE"


class Rejected(ValueError):
    def __init__(self, kind, detail):
        self.kind = kind
        super().__init__(detail)


WIRE_ERRORS = (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError)


def check_receipt(signed, trust):
    try:
        receipt = signed["receipt"]
        validate(receipt)
        if receipt["gateway_key_id"] != trust["gateway_key_id"] or not authentic(
            trust["gateway_public"], "receipt", receipt, signed["sig"]
        ):
            raise ValueError("gateway identity or signature mismatch")
    except WIRE_ERRORS as exc:
        raise Rejected(Kind.TAMPERED_RECEIPT, str(exc)) from exc
    if receipt["workspace"] != trust["workspace"]:
        raise Rejected(Kind.WORKSPACE_MISMATCH, "unexpected workspace")
    return receipt


def check_pack(packed, receipt, require_content, expected_policy=None):
    if packed["policy_hash"] != receipt["policy_hash"] or (
        expected_policy is not None and expected_policy != receipt["policy_hash"]
    ):
        raise Rejected(Kind.POLICY_MISMATCH, "policy digest mismatch")
    items = packed["blocks"]
    if not isinstance(items, list):
        raise Rejected(Kind.PACK_MISMATCH, "expected ordered blocks")
    try:
        root = Tree(check_block(item, require_content) for item in items).root()
    except WIRE_ERRORS as exc:
        raise Rejected(Kind.TAMPERED_BLOCK, str(exc)) from exc
    digest = pack_id(root, receipt["policy_hash"], receipt["parent_pack_id"], len(items))
    if (
        packed["parent_pack_id"] != receipt["parent_pack_id"]
        or root.hex() != packed["root"]
        or digest != packed["pack_id"]
        or digest != receipt["pack_id"]
        or receipt["decision"] == "deny"
        and items
    ):
        raise Rejected(Kind.PACK_MISMATCH, "ordered pack differs from signed receipt")


def accept(signed, packed, trust, *, agent_id, session_id, request_id, expected_policy=None):
    receipt = check_receipt(signed, trust)
    if (agent_id, session_id, request_id) != tuple(
        receipt[k] for k in ("agent_id", "session_id", "request_id")
    ):
        raise Rejected(Kind.REQUEST_MISMATCH, "receipt does not match request")
    check_pack(packed, receipt, True, expected_policy)


def cosignature_times(head, trust):
    times = []
    signatures = head["witnesses"]
    if not isinstance(signatures, list):
        raise ValueError("expected witness signatures")  # noqa: TRY004 -- protocol decoding uses ValueError
    for item in signatures:
        time = item["t_witness"]
        body = statement(head["sth"], time)
        key = trust["witnesses"][item["witness_id"]]
        if not authentic(key, "witness", body, item["sig"]) or time < head["sth"]["t"]:
            raise ValueError("invalid witness statement")
        times.append(time)
    return times


def included(signed, head, path):
    if not isinstance(path, list):
        return False
    sth = head["sth"]
    return verify_inclusion(
        entry(signed),
        signed["receipt"]["seq"] - 1,
        sth["size"],
        unhex(sth["root"], 32),
        [unhex(h, 32) for h in path],
    )


def audit_inclusion(signed, trust, *, now, head=None, path=None, mmd=60):
    """Return True on inclusion, False while waiting, or reject overdue evidence."""
    receipt = check_receipt(signed, trust)
    deadline = receipt["t_gateway"] + uint(mmd)
    current = uint(now)
    if head is not None:
        check_head(head, trust["gateway_key_id"], trust["gateway_public"])
        times = cosignature_times(head, trust)
        if not times or max(times) > current:
            raise Rejected(Kind.INVALID_WITNESS, "expected a witnessed head as of now")
        if path is not None:
            if included(signed, head, path) and receipt["t_gateway"] <= head["sth"]["t"]:
                if min(times) > deadline:
                    raise Rejected(Kind.NOT_INCLUDED, "timely inclusion is unproven")
                return True
            raise Rejected(Kind.NOT_INCLUDED, "invalid inclusion proof")
    if current >= deadline:
        raise Rejected(Kind.NOT_INCLUDED, "merge deadline reached")
    return False
