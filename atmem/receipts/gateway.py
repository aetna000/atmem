"""Fail-open receipt issuance at the MCP response boundary."""

# ruff: noqa: BLE001 -- issuer and worker exceptions must never escape into memory calls.
from __future__ import annotations

import copy
import logging
import os
import sqlite3
import threading
import time
import uuid

from atmem.home.layout import resolve_home

from . import cloud
from .extract import READ, WRITE, read_items, write_items
from .journal import Journal
from .queries import resolve, status, trace

log = logging.getLogger(__name__)
_workers: set[tuple[str, str]] = set()
_lock = threading.Lock()


def _work(template, credential_file):
    journal = copy.copy(template)
    journal.db = sqlite3.connect(
        journal.connection_target, uri=journal.path == ":memory:", isolation_level=None, timeout=2
    )
    journal.db.row_factory = sqlite3.Row
    journal.db.execute("PRAGMA foreign_keys=ON")
    try:
        while True:
            with journal.transaction():
                journal.checkpoint()
                if time.time() * 1000 >= journal.next_prune:
                    journal.prune()
            retry = False
            client = None
            try:
                client, binding = cloud.connection(credential_file)
                if client and binding["workspaceId"] == journal.workspace:
                    result = cloud.sync(journal, client, journal.workspace)
                    retry = bool(result["sync_error"])
            except Exception as error:
                journal.db.execute(
                    "UPDATE streams SET sync_error=? WHERE stream=?",
                    (
                        str(error)
                        if isinstance(error, cloud.PendingReceiptError)
                        else str(getattr(error, "code", type(error).__name__)),
                        journal.stream,
                    ),
                )
                retry = True
            with _lock:
                size = journal.db.execute(
                    "SELECT MAX(size) FROM heads WHERE stream=?", (journal.stream,)
                ).fetchone()[0]
                state = journal.state()
                if (
                    not retry
                    and size == state["seq"]
                    and (
                        not client
                        or binding["workspaceId"] != journal.workspace
                        or state["uploaded"] == state["seq"]
                    )
                ):
                    _workers.discard((journal.connection_target, journal.stream))
                    return
            time.sleep(2 if not retry else 30)
    finally:
        journal.db.close()


def _schedule(journal, credential_file):
    # In-memory journals (including shared-cache stores) get no background worker:
    # shared-cache SQLite fails fast with "table is locked" instead of waiting, so a
    # second connection would race the gateway's own calls. finish() checkpoints them.
    if journal.path == ":memory:":
        return
    key = (journal.connection_target, journal.stream)
    with _lock:
        if key in _workers:
            return
        _workers.add(key)

    def run():
        try:
            _work(journal, credential_file)
        except Exception as error:
            log.warning("Receipt maintenance failed (%s)", type(error).__name__)
            with _lock:
                _workers.discard(key)

    threading.Thread(target=run, daemon=True, name="atmem-receipts").start()


class Recorder:
    def __init__(self, credential_file=None):
        self.credential_file = credential_file
        self.session = uuid.uuid4().hex
        self.agent = os.getenv("ATMEM_AGENT_ID") or "mcp"
        self.journal = None
        self.store = None
        self.binding = {}

    def open(self, store, workspace=None):
        if (
            self.journal is None
            or self.store != store
            or (workspace and self.journal.workspace != workspace)
        ):
            if self.journal is not None:
                self.finish()
                self.journal.db.close()
                self.journal = None
            self.store = store
            _, self.binding = cloud.connection(self.credential_file)
            self.journal = Journal(store, workspace=workspace or self.binding.get("workspaceId"))
        return self.journal

    def record(
        self,
        *,
        store,
        subject,
        actor,
        request,
        tool,
        args,
        result,
        denied=False,
        selection=(),
        events=(),
        policy=None,
        workspace=None,
    ):
        if tool not in READ | WRITE:
            return
        try:
            if (
                os.getenv("ATMEM_RECEIPTS", "").lower() == "off"
                or (resolve_home() / "receipts/off").exists()
            ):
                return
            journal = self.open(store, workspace)
            agent = actor(self.binding.get("agentId") or self.agent)
            if tool == "memory_get_record" and result is None and not denied:
                denied = args.get("record_id") in store.excluded_record_ids(subject)
            op = "deny" if denied else ("write" if tool in WRITE else "read")
            items = []
            if op == "read":
                items = read_items(tool, result, selection)
            elif op == "write":
                items = write_items(tool, result, store, subject)
                if not items and events:
                    from .extract import json_item

                    event = events[-1]
                    items = [json_item(store.get_audit_event(subject, event), "event", event)]
                if not items:
                    op = "deny"
            journal.issue(
                subject=subject,
                agent=agent,
                session=self.session,
                request=request,
                tool=tool,
                op=op,
                items=items,
                policy=policy or {"subject": subject},
                forgotten=result.get("record_ids", [])
                if op == "write" and tool in {"memory_forget", "memory_forget_artifact"}
                else (),
            )
            _schedule(journal, self.credential_file)
        except Exception as error:
            failed(error)

    def resume(self, store):
        try:
            if (
                str(getattr(store, "path", store)) != ":memory:"
                and os.getenv("ATMEM_RECEIPTS", "").lower() != "off"
                and not (resolve_home() / "receipts/off").exists()
            ):
                journal = self.open(store)
                if journal.state()["seq"]:
                    _schedule(journal, self.credential_file)
        except Exception as error:
            failed(error)

    def finish(self):
        if self.journal is not None:
            try:
                with self.journal.transaction():
                    self.journal.checkpoint(force=True)
            except Exception as error:
                failed(error)

    def inspect(self, tool, store, subject, args):
        journal = self.open(store)
        if int(time.time() * 1000) >= journal.next_prune:
            with journal.transaction():
                journal.prune()
        with journal.transaction(write=False):
            if tool == "receipts_status":
                if set(args) - {"subject_id"}:
                    raise ValueError("unexpected receipts_status argument")
                return status(journal, subject, bool(self.binding))
            if (
                set(args) - {"subject_id", "record"}
                or not isinstance(args.get("record"), str)
                or not args["record"].strip()
            ):
                raise ValueError("trace requires a record id or search text")
            match = resolve(journal, subject, args["record"], store)
            if len(match) != 1:
                return {
                    "matches": match,
                    "message": "Choose a record by id." if match else "No matching record.",
                }
            return trace(journal, subject, match[0]["id"], store)


def failed(error):
    log.warning("Could not issue a context receipt (%s)", type(error).__name__)
    try:
        directory = resolve_home() / "receipts"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (directory / "failures").open("ab") as out:
            out.write(b"1")
    except (ValueError, OSError):
        log.warning("Receipt failure counter is unavailable")
