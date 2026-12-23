"""Owner CLI for Context Receipts and Trace."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import ExitStack
from datetime import datetime

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from atmem.home.layout import resolve_home

from . import cloud
from .bundle import export_window, verify_window
from .encoding import loads
from .extract import record_item
from .journal import Journal, switched_off
from .keys import key_file
from .queries import failure_count, holds, overview, resolve, status, timeline, trace



def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")

def clock(ms):
    return datetime.fromtimestamp(ms / 1000).strftime("%H:%M") if ms is not None else "—"


def human(value):
    if "receipts_today" in value:
        cloud_state = value["cloud"]
        return (
            f"Context Receipts {'on' if value['enabled'] else 'off'}. "
            f"{value['receipts_today']} receipts today across {value['agents_seen_today']} agents.\n"
            f"Local history: {value['local_days']} days. Issuance failures: {value['issuance_failures']}.\n"
            f"Last tree head: {(value['last_tree_head'] or {}).get('size', 'none')}. "
            f"Cloud: {'connected' if cloud_state['connected'] else 'offline'}, {cloud_state['pending']} pending."
            + (f" {cloud_state['error']}" if cloud_state["error"] else "")
        )
    if "timeline" in value:
        lines = []
        for item in value["timeline"]:
            r = item["receipt"]
            lines.append(
                f"{clock(r['t_gateway'])}  {r['agent_id']}  {r['op']}  {r['tool']}  "
                f"{len(item['items'])} items  {'✓' if item['verified'] else 'FAILED'}  {item['id']}"
            )
            lines.extend("  " + i["title"] for i in item["items"])
        return "\n".join(lines) or "No receipts in this time range."
    if "receipt" in value:
        r = value["receipt"]
        lines = [
            f"Receipt {value['id']}  {'Verified ✓' if value['verified'] else 'Verification failed'}",
            f"{clock(r['t_gateway'])}  {r['agent_id']}  {r['op']}  {r['tool']}",
        ]
        lines.extend(f"  {i['record']}  {i['title']}" for i in value["items"])
        lines.append(json.dumps({"receipt": r, "sig": value["sig"]}, indent=2))
        return "\n".join(lines)
    if "actions" in value:
        exposures = sum(a["exposures"] for a in value["agents"])
        agents, notes = len(value["agents"]), len(value["derivedNotes"])
        lines = [
            (
                f"Seen by {_count(agents, 'agent')} in {_count(exposures, 'action')} since "
                f"{clock(value['firstSeen'])}. {_count(notes, 'note')} "
                f"{'was' if notes == 1 else 'were'} written after seeing it."
            )
        ]
        lines.extend(
            f"  {n.get('record', n['writtenCommit'])}  {n.get('title', '')}" for n in value["derivedNotes"]
        )
        if value["truncated"]:
            lines.append("Scan limit reached. This trace is partial.")
        if "quarantine" in value:
            lines.append(human(value["quarantine"]))
        else:
            lines.append(f"To exclude the derived notes, run atmem trace {value['record']} --quarantine")
        return "\n".join(lines)
    if "trace_id" in value:
        return (
            ("Released" if value["released"] else "Quarantined")
            + f" {_count(len(value['changed']), 'record')}.\n"
            + "\n".join(value["changed"])
            + f"\nTrace ID: {value['trace_id']}"
            + ("" if value["released"] else f"\nTo reverse: atmem trace release {value['trace_id']}")
        )
    if "matches" in value:
        return value["message"] + "\n" + "\n".join(f"  {r['id']}  {r['title']}" for r in value["matches"])
    if "valid" in value:
        return (
            "Verified."
            if value["valid"]
            else "\n".join(f"{f['kind']}: {f['detail']}" for f in value["findings"])
        )
    if "message" in value:
        return value["message"]
    if "uploaded" in value:
        return f"Uploaded {value['uploaded']} receipts. Last witnessed size: {value['witnessed_size']}." + (
            f" {value['sync_error']}" if value["sync_error"] else ""
        )
    return json.dumps(value, indent=2, ensure_ascii=False)


def add_cloud(result, journal, subject, store, client):
    def identity(action):
        if action.get("gatewayKeyId") and action.get("seq"):
            return action["gatewayKeyId"], action["seq"]
        return action.get("id") or (
            action["agentId"],
            action.get("t"),
            action.get("tool"),
            action.get("requestId"),
        )

    actions = {identity(a): a for a in result["actions"]}
    notes = {n["writtenCommit"]: n for n in result["derivedNotes"]}
    agents = {a["agentId"]: a for a in result["agents"]}
    for page in cloud.cloud_trace(client, journal.workspace, result["commits"]):
        for a in page["actions"]:
            actions.setdefault(identity(a), a)
        for a in page["agents"]:
            existing = agents.setdefault(a["agentId"], dict(a))
            existing.update(
                firstSeen=min(existing["firstSeen"], a["firstSeen"]),
                lastSeen=max(existing["lastSeen"], a["lastSeen"]),
                exposures=max(existing["exposures"], a["exposures"]),
            )
        for note in page["derivedNotes"]:
            notes.setdefault(note["writtenCommit"], note)
        result["hopDepth"] = max(result["hopDepth"], page["hopDepth"])
        result["truncated"] |= bool(page["truncated"])
    unknown = {c for c, n in notes.items() if "record" not in n}
    if unknown:
        for row in store.list_records(subject):
            item = record_item(row)
            c = item.commitment(journal.secret, subject)
            if c in unknown:
                notes[c].update(record=item.record, title=item.title)
    from collections import Counter

    counts = Counter(a["agentId"] for a in actions.values())
    for agent in agents.values():
        agent["exposures"] = max(agent["exposures"], counts[agent["agentId"]])
    result.update(
        actions=list(actions.values()),
        agents=list(agents.values()),
        derivedNotes=list(notes.values()),
        firstSeen=min((a["firstSeen"] for a in agents.values()), default=None),
        lastSeen=max((a["lastSeen"] for a in agents.values()), default=None),
    )


def _signer(journal):
    """The agent whose own key signed this file's receipts, when this AtMem Home signed none."""
    from atmem.show import agent_homes

    known = {row[0] for row in journal.db.execute("SELECT public FROM gateways g JOIN streams s USING(stream) WHERE s.seq>0")}
    for home in agent_homes():
        try:
            key = Ed25519PrivateKey.from_private_bytes((home / "receipts/gateway.key").read_bytes())
        except (OSError, ValueError):
            continue
        if key.public_key().public_bytes_raw().hex() in known:
            return home
    return None


def everywhere(args, stack, binding, client):
    """The journals of every memory file, for a command that named none."""
    from atmem.show import agent_homes, memory_files

    subjects = None if args.subject is None else {args.subject}
    scopes = []
    for path in memory_files():
        journal = Journal(str(path), workspace=binding.get("workspaceId"))
        stack.callback(journal.db.close)
        scopes.append((journal, subjects))
    connected = bool(client) or any((home / "config/governance/connection.json").exists() for home in agent_homes())
    return scopes, connected


def find_scope(args):
    """The memory file and scope a trace is about, or the choices when its text fits several memories."""
    from atmem.memory import Memory
    from atmem.show import locate, memory_files

    query = " ".join(args.query)
    release = args.query[0] == "release" and len(args.query) == 2
    if not os.getenv("ATMEM_DB") and args.subject is None and (release or query.startswith("rec_")):
        found = locate(incident=args.query[1]) if release else locate(query)
        if found:
            return found, None
    if release:
        return None, None
    found = {}
    for path in memory_files():
        with ExitStack() as stack:
            memory = Memory(str(path), auto_vectors=False)
            stack.callback(memory.close)
            journal = Journal(str(path))
            stack.callback(journal.db.close)
            seen = [row[0] for row in journal.db.execute("SELECT DISTINCT subject FROM items")]
            for subject in [args.subject] if args.subject else dict.fromkeys([*memory.store.subject_ids(), *seen]):
                for match in resolve(journal, subject, query, memory.store):
                    found.setdefault(match["id"], ((str(path), subject), match))
    if len(found) == 1:
        return next(iter(found.values()))[0], None
    return None, [match for _, match in found.values()]


def execute(args, stack):
    op = getattr(args, "operation", None)
    root = resolve_home() / "receipts"
    if op in {"on", "off"}:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if op == "off":
            (root / "off").touch(mode=0o600)
        else:
            (root / "off").unlink(missing_ok=True)
        enabled = not switched_off()
        return {"enabled": enabled, "message": f"Context Receipts {'on' if enabled else 'off'}."}
    if op == "verify":
        try:
            public = args.public_key
            if not public:
                public = (
                    Ed25519PrivateKey.from_private_bytes((root / "gateway.key").read_bytes())
                    .public_key()
                    .public_bytes_raw()
                    .hex()
                )
            return verify_window(
                loads(args.bundle.read_bytes()),
                public,
                args.witness_public_key or os.getenv("ATMEM_RECEIPTS_WITNESS_PUBLIC_KEY"),
            ).as_dict()
        except (OSError, ValueError) as err:
            return {"valid": False, "findings": [{"kind": "INVALID_BUNDLE", "detail": str(err)}]}
    client, binding = cloud.connection()
    if args.db is None and args.command == "receipts" and op in {None, "status", "timeline", "show"}:
        scopes, connected = everywhere(args, stack, binding, client)
        if op in {None, "status"}:
            return overview(scopes, connected)
        rows = []
        for journal, subjects in scopes:
            for subject in subjects or [r[0] for r in journal.db.execute("SELECT DISTINCT subject FROM receipts")]:
                with journal.transaction(write=False):
                    rows += (timeline(journal, subject, args.since, args.agent) if op == "timeline"
                             else timeline(journal, subject, receipt_id=args.id))
        if op == "timeline":
            return {"timeline": sorted(rows, key=lambda row: -row["receipt"]["t_gateway"])}
        if not rows:
            raise ValueError("receipt id not found")
        return rows[0]
    if args.db is None and args.command == "trace":
        scope, choices = find_scope(args)
        if choices and not args.json and sys.stdin.isatty():
            print(human({"matches": choices, "message": "Choose a record by id."}), file=sys.stderr)
            chosen = input("Record id: ").strip()
            if chosen not in {match["id"] for match in choices}:
                raise ValueError("choose one of the listed record ids")
            args.query = [chosen]
            scope, choices = find_scope(args)
        if scope is None and choices is not None:
            return {"matches": choices, "message": "Choose a record by id." if choices else "No matching record."}
        if scope:
            args.db, args.subject = scope
            if args.query[0] != "release" and not args.query[0].startswith("rec_"):
                args.query = [" ".join(args.query)]
    if args.db is None:
        from atmem.show import memory_files

        files = memory_files()
        if len(files) > 1:
            raise ValueError("this computer has several memory files; choose one with --db:\n  "
                             + "\n  ".join(map(str, files)))
        args.db = str(files[0])
    args.subject = args.subject or "default"
    store = args.db
    if str(store).startswith(("postgresql://", "postgres://")):
        from atmem.store.postgres import PostgreSQLStore

        store = PostgreSQLStore(store)
        stack.callback(store.close)
    journal = Journal(store, workspace=binding.get("workspaceId"))
    stack.callback(journal.db.close)
    if args.command == "receipts":
        if op in {None, "status"}:
            return status(journal, args.subject, bool(client))
        if op == "key":
            path = getattr(args, "output", None) or args.file
            if not path:
                raise ValueError("supply an owner-only key file path")
            if args.key_action == "export":
                key_file(path, journal.secret)
            else:
                from atmem.private_paths import private_path

                if not private_path(path) or not path.is_file():
                    raise ValueError("key import requires an existing owner-only file")
                value = path.read_bytes()
                if journal.pg:
                    journal.pg(value)
                else:
                    key_file(journal.key_path, value, replace=True)
            return {
                "message": f"Workspace key {args.key_action} completed. Restart gateways after an import."
            }
        if op == "timeline":
            with journal.transaction(write=False):
                return {"timeline": timeline(journal, args.subject, args.since, args.agent)}
        if op == "show":
            with journal.transaction(write=False):
                rows = timeline(journal, args.subject, receipt_id=args.id)
            if not rows:
                raise ValueError("receipt id not found")
            return rows[0]
        if op == "export":
            bundle = export_window(journal, args.since)
            if not bundle["records"] and (home := _signer(journal)):
                raise ValueError(f"these receipts are signed by an agent with its own AtMem Home. Export them with: "
                                 f"atmem --home {home} receipts export --db {args.db} -o {args.output}")
            with args.output.open("x", encoding="utf-8") as out:
                json.dump(bundle, out)
            return {"message": f"Exported {len(bundle['records'])} receipts to {args.output}."}
        if op == "sync":
            if not client:
                raise ValueError("agents set up from atmem.ai send their own receipts; there is nothing to send from here"
                                 if _signer(journal) else "no governance connection; run atmem login")
            with journal.transaction():
                journal.checkpoint(force=True)
            return cloud.sync(journal, client, journal.workspace)
    from atmem.memory import Memory

    memory = store
    if isinstance(store, str):
        memory = Memory(store, auto_vectors=False)
        stack.callback(memory.close)
        store = memory.store
    if args.query[0] == "release" and len(args.query) == 2:
        return holds(memory, args.subject, release=args.query[1])
    matches = resolve(journal, args.subject, " ".join(args.query), store)
    if len(matches) != 1:
        response = {
            "matches": matches,
            "message": "Choose a record by id." if matches else "No matching record.",
        }
        if not matches or args.json or not sys.stdin.isatty():
            return response
        print(human(response), file=sys.stderr)
        chosen = input("Record id: ").strip()
        matches = [m for m in matches if m["id"] == chosen]
        if not matches:
            raise ValueError("choose one of the listed record ids")
    with journal.transaction(write=False):
        result = trace(journal, args.subject, matches[0]["id"], store)
    if args.cloud:
        if not client:
            raise ValueError("no governance connection; run atmem login")
        add_cloud(result, journal, args.subject, store, client)
    if args.quarantine:
        result["quarantine"] = holds(
            memory, args.subject, result=result, include_source=args.include_source
        )
    elif args.include_source:
        raise ValueError("--include-source requires --quarantine")
    return result


def run(args):
    try:
        with ExitStack() as stack:
            value = execute(args, stack)
        code = int(value.get("valid") is False or "matches" in value)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        value = {"message": str(error), "issuance_failures": failure_count()}
        if args.command == "receipts" and getattr(args, "operation", None) in {None, "status"}:
            value.update(
                available=False,
                enabled=not switched_off(),
            )
            value["message"] = (
                f"Receipt journal unavailable ({error}). Issuance failures: {value['issuance_failures']}."
            )
        code = 1
    print(json.dumps(value, ensure_ascii=False) if args.json else human(value))
    return code
