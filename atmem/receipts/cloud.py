"""Governance wire contract. The outbox is the contiguous signed journal."""

from __future__ import annotations

import json
import os
import re
from contextlib import nullcontext
from pathlib import Path

from atmem.governance.client import connection_path, load_connection
from atmem.locking import ProcessFileLock

from .encoding import unhex
from .journal import JournalTree
from .log import check_head
from .merkle import Tree
from .packs import pack_id
from .receipts import authentic, validate


class PendingReceiptError(ValueError):
    """A local outbox condition whose message is safe for the status display."""


def envelope(row, journal):
    signed = json.loads(row["signed"])
    receipt = signed["receipt"]
    validate(receipt)
    leaves = json.loads(row["leaves"])
    if (
        not isinstance(leaves, list)
        or not receipt.get("tool")
        or (
            receipt["workspace"] != journal.workspace
            or receipt["gateway_key_id"] != journal.key_id
            or receipt["seq"] != row["seq"]
            or not authentic(journal.public, "receipt", receipt, signed["sig"])
        )
    ):
        raise PendingReceiptError("invalid local receipt")
    root = Tree(unhex(digest, 32) for digest in leaves).root()
    if (
        pack_id(root, receipt["policy_hash"], receipt["parent_pack_id"], len(leaves)) != receipt["pack_id"]
        or receipt["op"] != "read"
        and leaves
    ):
        raise PendingReceiptError("invalid local pack")
    return {"receipt": receipt, "sig": signed["sig"], "leaves": leaves}


def connection(path=None):
    selected = path or connection_path()
    return load_connection(selected) if selected.exists() else (None, {})


def route(workspace, operation):
    if not re.fullmatch(r"[a-f0-9]{32}", workspace):
        raise ValueError("invalid governance workspace")
    return f"/v1/workspaces/{workspace}/{operation}"


def sync(journal, client, workspace):
    lock = (
        ProcessFileLock(Path(journal.path).with_suffix(".sync.lock"), blocking=True)
        if journal.path != ":memory:"
        else nullcontext()
    )
    with lock:
        return _sync(journal, client, workspace)


def _sync(journal, client, workspace):
    if workspace != journal.workspace:
        raise ValueError("receipt workspace differs from governance binding")
    path = route(workspace, "receipts")
    uploaded = 0
    # Local cursors advance only after acknowledged delivery. Replays are safe.
    while True:
        state = journal.state()
        cursor = state["uploaded"]
        rows = journal.db.execute(
            "SELECT seq,signed,leaves FROM receipts WHERE stream=? AND seq>? AND seq<=? ORDER BY seq LIMIT 20",
            (journal.stream, cursor, state["seq"]),
        ).fetchall()
        body = {"gatewayKeyId": journal.key_id, "receipts": []}
        if not cursor:
            body["publicKey"] = journal.public
        for row in rows:
            if row["seq"] != cursor + len(body["receipts"]) + 1:
                raise PendingReceiptError("pending receipts expired before upload")
            upload = envelope(row, journal)
            if len(upload["leaves"]) > 200:
                if body["receipts"]:
                    break
                raise PendingReceiptError("signed pack exceeds cloud limit of 200 items")
            body["receipts"].append(upload)
            if len(json.dumps(body).encode()) > 16_384:
                body["receipts"].pop()
                if not body["receipts"]:
                    raise PendingReceiptError("single signed receipt exceeds cloud request size")
                break
        count = len(body["receipts"])
        head_row = journal.db.execute(
            "SELECT size,head FROM heads WHERE stream=? AND size>? AND size<=? ORDER BY size LIMIT 1",
            (journal.stream, state["witnessed"], cursor + count),
        ).fetchone()
        if head_row:
            tree = JournalTree(journal.db, journal.stream, state["seq"])
            stored_head = json.loads(head_row["head"])
            check_head(stored_head, journal.key_id, journal.public)
            head = {"sth": stored_head["sth"], "sig": stored_head["sig"]}
            head["consistency"] = [h.hex() for h in tree.consistency(state["witnessed"], head_row["size"])]
            body["head"] = head
            if len(json.dumps(body).encode()) > 16_384:
                del body["head"]
        if not count and "head" not in body:
            if cursor < state["seq"]:
                raise PendingReceiptError("pending receipts expired before upload")
            break
        result = client.request(path, method="POST", body=body)
        with journal.transaction():
            journal.db.execute(
                "UPDATE streams SET uploaded=MAX(uploaded,?), sync_error=NULL WHERE stream=?",
                (cursor + count, journal.stream),
            )
            if "head" in body and result.get("witness") == "cosigned":
                witness = result["cosignature"]
                unhex(witness["sig"], 64)
                if not isinstance(witness["witness_id"], str) or witness["t_witness"] < head["sth"]["t"]:
                    raise ValueError("invalid cloud witness statement")
                if trusted := os.getenv("ATMEM_RECEIPTS_WITNESS_PUBLIC_KEY"):
                    statement = {"sth": head["sth"], "t_witness": witness["t_witness"]}
                    if not authentic(trusted, "witness", statement, witness["sig"]):
                        raise ValueError("cloud witness signature failed verification")
                journal.db.execute(
                    "UPDATE heads SET witness=? WHERE stream=? AND size=?",
                    (json.dumps(witness), journal.stream, head_row["size"]),
                )
                journal.db.execute(
                    "UPDATE streams SET witnessed=MAX(witnessed,?) WHERE stream=?",
                    (head_row["size"], journal.stream),
                )
            elif "head" in body and not count:
                journal.db.execute(
                    "UPDATE streams SET sync_error='witness pending' WHERE stream=?", (journal.stream,)
                )
                break
        uploaded += count
    return {
        "uploaded": uploaded,
        "witnessed_size": journal.state()["witnessed"],
        "sync_error": journal.state()["sync_error"],
    }


def cloud_trace(client, workspace, commits):
    for digest in commits:
        unhex(digest, 32)
    if not commits:
        return []
    return [
        client.request(route(workspace, "trace"), method="POST", body={"commits": commits[i : i + 20]})
        for i in range(0, len(commits), 20)
    ]
