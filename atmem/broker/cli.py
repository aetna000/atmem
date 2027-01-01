"""Owner commands and agent-bound calls for an explicit broker store."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import sys


# Only this list is reachable from an agent. Owner operations stay on the CLI.
OPERATIONS = {
    "share": ("Share an exact JSON record with agents or a group.", ["body"], ["agents", "group", "below", "request_id"]),
    "events": ("Read the next page of permitted shared events from a sequence cursor.", [], ["after", "query", "threshold"]),
    "pull": ("Lease the oldest pending record. Confirm it after handling.", [], []),
    "confirm": ("Acknowledge a delivered receipt.", ["receipt"], []),
    "open": ("Open a readable receipt.", ["receipt"], []),
    "search": ("Find readable records containing all words.", ["words"], ["limit"]),
    "status": ("Show delivery status for a record you sent.", ["receipt"], []),
    "withdraw": ("Withdraw a record you sent.", ["receipt"], []),
    "pass_on": ("Share a permitted record with another agent.", ["receipt", "agent"], []),
    "join": ("Assign an agent to a group.", ["agent", "group"], []),
    "leave": ("Remove an agent from its group.", ["agent"], []),
    "block": ("Block an agent from a group.", ["agent", "group"], []),
    "unblock": ("Remove a group block.", ["agent", "group"], []),
    "failures": ("List failed deliveries.", [], []),
    "recover": ("Return a failed delivery to the inbox.", ["receipt", "agent"], []),
}


def invoke(session, name, args):
    if name not in OPERATIONS or not isinstance(args, dict):
        raise ValueError("unknown broker operation or invalid arguments")
    _, required, optional = OPERATIONS[name]
    if not set(required) <= args.keys() <= set(required + optional):
        raise ValueError("missing or unexpected arguments")
    for field, value in args.items():
        expected = {"below": (bool,), "limit": (int,), "after": (int,), "threshold": (int, float), "agents": (list,)}.get(field, (str,))
        if field != "body" and type(value) not in expected:
            raise ValueError(f"invalid {field}")
        if field == "agents" and not all(isinstance(item, str) for item in value):
            raise ValueError("expected agent names")
    return json.dumps(getattr(session, name)(**args), default=asdict, ensure_ascii=False)


def register(commands):
    parser = commands.add_parser("broker", help="Manage shared records, agent inboxes and receipts")
    store = parser.add_mutually_exclusive_group()
    store.add_argument("--db", type=Path, help="Dedicated unencrypted SQLite broker file")
    store.add_argument("--postgres", action="store_true", help="Use ATMEM_BROKER_DSN")
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("prepare", help="Upgrade the existing broker for streaming during a rolling deployment")
    subs.add_parser("create").add_argument("workspace")
    for action in ("enrol", "revoke"):
        sub = subs.add_parser(action)
        sub.add_argument("workspace")
        sub.add_argument("agent")
        if action == "enrol":
            sub.add_argument("--group")
            sub.add_argument("--rights", nargs="+", choices=["read", "write", "share", "admin"], required=True)
            sub.add_argument("--key-file", type=Path, required=True)
    watch = subs.add_parser("watch", help="Stream authorized shared-record receipts as JSON lines")
    watch.add_argument("--key-file", type=Path, required=True)
    watch.add_argument("--after", type=int, default=0, help="Resume after this workspace sequence number")
    watch.add_argument("--query", help="Filter with the installed offline semantic model")
    watch.add_argument("--threshold", type=float, default=0.6)
    watch.add_argument("--once", action="store_true", help="Replay available records and exit")
    sync = subs.add_parser("sync", help="Send broker metadata to the connected AtMem.ai dashboard")
    sync.add_argument("workspace")
    sync.add_argument("--credential-file", type=Path, required=True)
    sync.add_argument("--allow-changes", action="store_true", help="Apply pending workspace owner decisions")
    bind = subs.add_parser("bind", help="Bind a joined network identity to its matching broker key")
    bind.add_argument("workspace")
    bind.add_argument("agent")
    bind.add_argument("--key-file", type=Path, required=True)
    for action in ("call", "mcp"):
        sub = subs.add_parser(action)
        sub.add_argument("--key-file", type=Path, required=True)
        if action == "call":
            sub.add_argument("operation", choices=sorted(OPERATIONS))
            sub.add_argument("--stdin", action="store_true", help="Read JSON arguments from standard input")


def open_broker(path, postgres, action):
    from contextlib import closing
    from atmem import _engine
    from atmem.discover import sqlite_ro
    from . import Broker, PostgresBroker

    selected = _engine.broker_route(path, postgres, action)
    if selected is None:
        dsn = os.environ.get("ATMEM_BROKER_DSN")
        if not dsn:
            raise ValueError("set ATMEM_BROKER_DSN")
        return PostgresBroker(dsn, initialize=action == "create")
    path = Path(selected)
    if not path.exists():
        if action != "create":
            raise ValueError("create the broker store first")
        path.touch(mode=0o600, exist_ok=False)
    elif action != "create" or path.stat().st_size:
        with closing(sqlite_ro.connect(path)) as probe:
            if not {"broker_workspaces", "broker_agents", "broker_records"} <= sqlite_ro.tables(probe):
                raise ValueError("expected an existing AtMem broker database")
    return Broker(path, read_only=action == "watch")


def run(args):
    from atmem import _engine
    broker = open_broker(args.db, args.postgres, args.action)
    try:
        if args.action == "prepare":
            return
        if args.action == "create":
            broker.create_workspace(args.workspace)
        elif args.action == "enrol":
            fd = os.open(args.key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "w") as out:
                    key = broker.enrol(args.workspace, args.agent, group=args.group, rights=args.rights)
                    out.write(key + "\n")
            except BaseException:
                args.key_file.unlink(missing_ok=True)
                raise
        elif args.action == "sync":
            from atmem.governance.client import load_connection
            from .management import sync
            client, identity = load_connection(args.credential_file)
            print(json.dumps(sync(broker, args.workspace, client, identity["workspaceId"],
                                  allow_changes=args.allow_changes)))
        elif args.action == "bind":
            from atmem.network import Agents, network_folder
            from atmem.local_api import write_private
            digest = Agents(network_folder()).read().get(args.agent, {}).get("key")
            if not digest:
                raise ValueError("join the network agent first")
            key = args.key_file.read_text().strip()
            broker.session(key, expected_identity=(args.workspace, args.agent))
            folder = network_folder() / "broker" / digest
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            write_private(folder / args.workspace, key.encode())
        elif args.action == "revoke":
            broker.revoke(args.workspace, args.agent)
        else:
            session = broker.session(args.key_file.read_text().strip())
            if args.action == "watch":
                stream = _engine.Subscription(session, args.after, args.query, args.threshold)
                _engine.watch(stream, args.once)
            elif args.action == "mcp":
                from .mcp import BrokerMCP
                BrokerMCP(session).serve()
            else:
                print(invoke(session, args.operation, json.load(sys.stdin) if args.stdin else {}))
    finally:
        broker.close()
