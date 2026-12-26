"""``atmem history``: set up, search and manage session history."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from .adapters import CONNECTABLE, DISPLAY_NAMES, KNOWN_HOSTS
from .brief import FORMATS
from .adapters.base import KINDS


def add_commands(subparsers: Any, default_db: str) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(
        "history", help="Search your past agent sessions (Claude Code, Codex, Gemini, Antigravity, Copilot, Cursor); set up, exclude and forget",
        description="Session history: AtMem reads your agent session files read-only, keeps a searchable index on "
                    "this machine and lets your agents search it through MCP.")
    commands = parser.add_subparsers(dest="history_command", required=True)

    def common(command: argparse.ArgumentParser, *, json_flag: bool = True) -> argparse.ArgumentParser:
        # Resolved when the command runs (ATMEM_DB or AtMem Home), not when the parser is built.
        command.add_argument("--db", default=None, help="Memory database used for receipts and facts")
        if json_flag:
            command.add_argument("--json", action="store_true")
        return command

    common(commands.add_parser("status", help="What is indexed, per host"))
    enable = common(commands.add_parser("enable", help="Say yes to indexing a host's sessions (read-only)"))
    enable.add_argument("hosts", nargs="+", choices=KNOWN_HOSTS)
    disable = common(commands.add_parser("disable", help="Stop indexing a host (use forget to remove its index)"))
    disable.add_argument("hosts", nargs="+", choices=KNOWN_HOSTS)

    sync = common(commands.add_parser("sync", help="Index new session turns now (one pass)"))
    sync.add_argument("--host", choices=KNOWN_HOSTS)
    sync.add_argument("--full", action="store_true", help="Read every session file again from the start")
    sync.add_argument("--budget", type=float, default=None, help="Stop after this many seconds")
    sync.add_argument("--meaning", action="store_true",
                      help="Also finish search by meaning for every turn now (atmem mcp does this in the background)")

    search = common(commands.add_parser("search", help="Search past sessions"))
    search.add_argument("query", nargs="+")
    search.add_argument("--host")
    search.add_argument("--project")
    search.add_argument("--kind", choices=sorted(KINDS))
    search.add_argument("--since", help="7d, 12h, 30m or an ISO date")
    search.add_argument("--file", help="Only turns that mention this file path")
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--doing", help="Also show the user's standing rules for this kind of action, e.g. 'write a summary'")

    read = common(commands.add_parser("read", help="Read a turn and the turns around it"))
    read.add_argument("ref")
    read.add_argument("--before", type=int, default=2)
    read.add_argument("--after", type=int, default=5)
    read.add_argument("--full", action="store_true")

    sessions = common(commands.add_parser("sessions", help="List recent sessions"))
    sessions.add_argument("--host")
    sessions.add_argument("--project")
    sessions.add_argument("--since")
    sessions.add_argument("--limit", type=int, default=20)

    query = common(commands.add_parser(
        "query", help="Run your own read-only SQL over sessions and memories, for scripts and agents",
        description="Run one SELECT over the tables turns, sessions and memories. With no query it prints the "
                    "tables, examples and your saved searches. Entries held by an incident are never returned."))
    query.add_argument("sql", nargs="?", help="One SELECT statement, or - to read it from standard input")
    query.add_argument("--param", action="append", default=[], metavar="NAME=VALUE", help="A value for :NAME (repeatable)")
    query.add_argument("--jsonl", action="store_true", help="One JSON object per row, for scripts")
    query.add_argument("--limit", type=int, default=1000, help="Rows to return (default 1000)")
    query.add_argument("--timeout", type=float, default=120.0, metavar="SECONDS")
    query.add_argument("--subject", help="Memory scope for the memories table")
    query.add_argument("--save-as", metavar="NAME", help="Keep this query under a name")
    query.add_argument("--description", default="", help="What the saved search is for")
    query.add_argument("--saved", metavar="NAME", help="Run a saved search")
    query.add_argument("--remove", metavar="NAME", help="Remove a saved search")

    brief = common(commands.add_parser("brief", help="Recent sessions in this project, for a session-start hook"),
                   json_flag=False)
    brief.add_argument("--host", choices=KNOWN_HOSTS)
    brief.add_argument("--format", choices=FORMATS, default="text")
    brief.add_argument("--sync", type=float, default=0.0, metavar="SECONDS",
                       help="Index new turns first, for at most this many seconds")
    brief.add_argument("--cwd", help="Project directory (default: from the hook input or the current directory)")

    exclude = common(commands.add_parser("exclude", help="Leave projects, sessions or paths out of the index"))
    exclude.add_argument("action", choices=("add", "list", "remove"))
    target = exclude.add_mutually_exclusive_group()
    target.add_argument("--project", help="Project directory or glob")
    target.add_argument("--session", help="Session id (host:id or id)")
    target.add_argument("--path", help="Session file path or glob")

    workspace = common(commands.add_parser("workspace", help="Choose which projects' past chats a workspace's agents may search"))
    workspace.add_argument("action", choices=("add", "list", "remove"))
    workspace.add_argument("name", nargs="?", help="Workspace name or id")
    workspace.add_argument("--project", action="append", default=[], help="Project directory (repeat for more)")
    workspace.add_argument("--all-projects", action="store_true", help="Every project on this computer")

    forget = common(commands.add_parser("forget", help="Remove index rows (your session files are not touched)"))
    which = forget.add_mutually_exclusive_group(required=True)
    which.add_argument("--host", choices=KNOWN_HOSTS + ("api",))
    which.add_argument("--session")
    which.add_argument("--all", action="store_true")

    connect = common(commands.add_parser("connect", help="Let an agent (Claude Code, Codex, Gemini CLI, Antigravity, Copilot, VS Code, Cursor) search this history"))
    connect.add_argument("host", choices=CONNECTABLE)
    mode = connect.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Make the change (default: preview only)")
    mode.add_argument("--restore", action="store_true", help="Undo a previous --apply")

    hold = common(commands.add_parser("hold", help="Hold a turn out of every agent's search"))
    hold.add_argument("ref")
    hold.add_argument("--reason", default="held by the owner")
    release = common(commands.add_parser("release", help="Release a held turn (by ref) or every turn an incident holds"))
    release.add_argument("target")
    return parser


def _memory(args: argparse.Namespace) -> Any:
    from atmem.memory import Memory

    from atmem.memory import default_database_path

    return Memory(args.db or str(default_database_path()), auto_vectors=False)


def _service(args: argparse.Namespace, memory: Any) -> Any:
    from atmem.receipts.gateway import Recorder

    from .api import HistoryService

    recorder = Recorder()
    recorder.agent = os.environ.get("ATMEM_AGENT_ID") or "cli"
    return HistoryService(memory=memory, recorder=recorder)


def _print(args: argparse.Namespace, value: Any, text: str) -> None:
    if getattr(args, "json", False):
        print(json.dumps(value, indent=2, ensure_ascii=False, default=str))
    else:
        print(text)


def run(args: argparse.Namespace) -> int:
    command = args.history_command
    try:
        if command in {"status", "enable", "disable", "exclude", "workspace"}:
            return _settings(args)
        if command == "connect":
            return _connect(args)
        if command == "sync":
            return _sync(args)
        if command == "brief":
            return _brief(args)
        return _query(args)
    except PermissionError as error:
        if getattr(error, "errno", None):  # the OS refused a file, not an access rule
            from atmem.cli import _permission_hint

            print(_permission_hint(error), file=sys.stderr)
            return 1
        print(f"Not allowed: {error}", file=sys.stderr)
        return 2
    except (LookupError, ValueError, OSError, RuntimeError) as error:
        print(f"atmem history {command}: {error}", file=sys.stderr)
        return 1


def _settings(args: argparse.Namespace) -> int:
    from .config import HistoryConfig
    from .store import HistoryStore

    config = HistoryConfig.load()
    command = args.history_command
    if command in {"enable", "disable"}:
        for host in args.hosts:
            config.set_consent(host, command == "enable")
        config.save()
        verb = "on" if command == "enable" else "off"
        _print(args, {"hosts": args.hosts, "enabled": command == "enable"},
               f"Session history {verb} for {', '.join(DISPLAY_NAMES.get(h, h) for h in args.hosts)}."
               + (" Run `atmem history sync` to index now, or let `atmem mcp` do it in the background."
                  if command == "enable" else " Existing index rows stay until `atmem history forget`."))
        return 0
    if command == "workspace":
        return _workspace(args, config)
    if command == "exclude":
        lists = {"project": config.exclude_projects, "session": config.exclude_sessions, "path": config.exclude_paths}
        if args.action == "list":
            _print(args, lists, "\n".join(f"{kind}: {value}" for kind, values in lists.items() for value in values)
                   or "Nothing excluded.")
            return 0
        kind = "project" if args.project else "session" if args.session else "path" if args.path else None
        if kind is None:
            raise ValueError("give --project, --session or --path")
        value = getattr(args, kind)
        if kind in {"project", "path"}:
            value = os.path.expanduser(value)
            if kind == "project" and os.path.isdir(value):
                from .store import project_key

                value = project_key(os.path.abspath(value)) or value
        target = lists[kind]
        if args.action == "add" and value not in target:
            target.append(value)
        elif args.action == "remove" and value in target:
            target.remove(value)
        config.save()
        _print(args, lists, f"{'Excluded' if args.action == 'add' else 'No longer excluded'}: {kind} {value}"
               + ". The index catches up on the next sync.")
        return 0
    store = HistoryStore.open_default()
    try:
        status = store.status()
    finally:
        store.close()
    status["consent"] = {host: config.hosts.get(host, {}) for host in config.hosts}
    lines = []
    for host in sorted(set(status["hosts"]) | set(config.hosts)):
        info = status["hosts"].get(host, {})
        state = "on" if config.consented(host) else "off" if config.decided(host) else "not set up"
        lines.append(f"{DISPLAY_NAMES.get(host, host):12} {state:10} {info.get('sessions', 0)} sessions, "
                     f"{info.get('turns', 0)} turns, last {info.get('last_turn') or '-'}")
    ready = status["meaning"]
    lines.append(f"Search by meaning: {ready['ready']:,} of {ready['total']:,} prompts, answers and summaries ready.")
    lines.append(f"Held turns: {status['held_turns']}. Facts linked to turns: {status['linked_facts']}.")
    if status["unknown_record_types"]:
        lines.append("Record types this version does not read: "
                     + ", ".join(f"{k} ({v})" for k, v in sorted(status["unknown_record_types"].items())))
    lines.append(f"Index: {status['path']}")
    _print(args, status, "\n".join(lines) if config.hosts else
           "Session history is not set up. Run `atmem init` or `atmem history enable <host>` (claude, codex, gemini, antigravity, copilot, vscode, cursor).")
    return 0


def _connect(args: argparse.Namespace) -> int:
    from . import connect

    def shown(item: dict) -> str:
        return item["path"] + (f" (linked from {item['linked_from']})" if item.get("linked_from") else "")

    if args.restore:
        report = connect.restore(args.host)
        text = "\n".join(f"{'Restored' if f['restored'] else 'Unchanged:'} {f.get('path', f['file'])} ({f.get('method', f.get('reason'))})"
                         for f in report["files"])
        if report.get("mcp"):
            text += f"\nClaude Code MCP server: {report['mcp']['status']}"
        _print(args, report, text)
        return 0
    if not args.apply:
        report = connect.preview(args.host)
        lines = [f"Preview for {DISPLAY_NAMES[args.host]} (nothing changed):"]
        lines += [f"  {shown(f)}: {'will change' if f['changes'] else 'already set up'}" for f in report["files"]]
        if report.get("mcp"):
            lines.append(f"  MCP server: {report['mcp']['command']}")
        lines.append(f"Run `atmem history connect {args.host} --apply` to make the change; --restore undoes it.")
        _print(args, report, "\n".join(lines))
        return 0
    report = connect.apply(args.host)
    lines = [f"{DISPLAY_NAMES[args.host]} connected to session history."]
    lines += [f"  {shown(f)}: {'updated' if f['changed'] else 'already set up'}" for f in report["files"]]
    if report.get("mcp"):
        mcp = report["mcp"]
        lines.append(f"  MCP server: {mcp['status']}" + (f" ({mcp.get('reason')})" if mcp.get("reason") else ""))
        if mcp.get("manual"):
            lines.append(f"  Add it yourself with: {mcp['manual']}")
    lines.append(f"Undo with: atmem history connect {args.host} --restore")
    _print(args, report, "\n".join(lines))
    return 0


def _sync(args: argparse.Namespace) -> int:
    from .config import HistoryConfig
    from .indexer import Indexer
    from .store import HistoryStore

    config = HistoryConfig.load()
    store = HistoryStore.open_default()
    if not config.consented_hosts() and not (args.meaning and store.has_app_sessions()):
        store.close()
        print("Session history is not switched on. Run `atmem init` or `atmem history enable <host>` first.", file=sys.stderr)
        return 2
    memory_box: list[Any] = []

    def open_memory() -> Any:
        memory_box.append(_memory(args))
        return memory_box[-1]

    try:
        report = Indexer(store, config, memory_factory=open_memory).sync(
            hosts=[args.host] if args.host else None, full=args.full, budget_seconds=args.budget)
        if args.meaning:
            _finish_meaning(store, args.budget)
    finally:
        for memory in memory_box:
            memory.close()
        store.close()
    if report.get("skipped"):
        _print(args, report, f"Skipped: {report['reason']}.")
        return 0
    lines = []
    for host, info in report["hosts"].items():
        if "error" in info and "files" not in info:
            lines.append(f"{DISPLAY_NAMES.get(host, host)}: {info['error']}")
            continue
        lines.append(f"{DISPLAY_NAMES.get(host, host)}: {info['files']} files, {info['changed']} changed, "
                     f"{info['turns']} turns indexed, {info['facts']} facts, {info['held_on_arrival']} held on arrival"
                     + (f", {info['removed']} removed" if info.get("removed") else ""))
    if not report.get("complete", True):
        lines.append("Stopped at the time budget; the next pass continues where this one stopped.")
    _print(args, report, "\n".join(lines) or "Nothing to index.")
    return 0


def _finish_meaning(store: Any, budget: float | None) -> None:
    import time

    from . import meaning

    model = meaning.embedder(store)
    if model is None:
        print("Search by meaning needs the local model: run `atmem semantic download`.", file=sys.stderr)
        return
    until = time.monotonic() + budget if budget is not None else None
    while until is None or time.monotonic() < until:
        added = meaning.index(store, model, 15.0)
        state = meaning.progress(store)
        print(f"Search by meaning: {state['ready']:,} of {state['total']:,} turns ready", file=sys.stderr)
        if not added:
            break


def _workspace(args: argparse.Namespace, config: Any) -> int:
    from atmem.local_connect import workspaces
    from atmem.show import agent_homes

    from .store import project_key

    names = {home.parent.name: home.parent.name for home in agent_homes()}
    names.update(workspaces())
    if args.action == "list":
        rows = [{"workspace": key, "name": names.get(key, key), "projects": rule["projects"]}
                for key, rule in config.workspaces.items()]
        _print(args, {"workspaces": rows}, "\n".join(
            f"{row['name']}: {', '.join(row['projects']) or 'no projects'}" for row in rows)
            or "No workspace may search past chats yet. Add one: atmem history workspace add NAME --project DIR")
        return 0
    wanted = (args.name or "").strip().casefold()
    found = [key for key, name in names.items() if wanted and wanted in {key.casefold(), name.casefold()}]
    if len(found) != 1:
        raise ValueError(f"give one workspace: {', '.join(sorted(names.values())) or 'none is set up here yet; run atmem setup first'}")
    folders = [os.path.abspath(os.path.expanduser(value)) for value in args.project]
    if args.action == "add":
        if not folders and not args.all_projects:
            raise ValueError("give at least one --project, or --all-projects")
        missing = [folder for folder in folders if not os.path.isdir(folder)]
        if missing:
            raise ValueError(f"not a folder: {missing[0]}")
    chosen = config.workspaces.setdefault(found[0], {"projects": []})["projects"]
    patterns = [(project_key(folder) or folder).replace("[", "[[]") for folder in folders]
    for pattern in patterns + (["*"] if args.all_projects else []):
        if args.action == "add" and pattern not in chosen:
            chosen.append(pattern)
        elif args.action == "remove" and pattern in chosen:
            chosen.remove(pattern)
    if args.action == "remove" and (not patterns and not args.all_projects or not chosen):
        del config.workspaces[found[0]]
        chosen = []
    config.save()
    _print(args, {"workspace": found[0], "projects": chosen},
           f"Agents in {names[found[0]]} may search past chats from: {', '.join(chosen) or 'no project'}")
    return 0


def _brief(args: argparse.Namespace) -> int:
    from . import brief
    from .config import HistoryConfig

    payload = brief.hook_input(sys.stdin) if args.format != "text" else {}
    config = HistoryConfig.load()
    host = args.host
    if not config.consented_hosts() or (host and not config.consented(host)):
        return 0
    if args.sync and args.sync > 0:
        from .indexer import Indexer
        from .store import HistoryStore

        store = HistoryStore.open_default()
        try:
            Indexer(store, config).sync(hosts=[host] if host else None, budget_seconds=args.sync)
        except (OSError, ValueError, RuntimeError):
            pass
        finally:
            store.close()
    memory = _memory(args)
    service = _service(args, memory)
    try:
        workspaces = payload.get("workspacePaths")
        cwd = args.cwd or payload.get("cwd") or (workspaces[0] if isinstance(workspaces, list) and workspaces else None)
        # Claude Code, Gemini and Copilot send session_id; Antigravity sends conversationId.
        session_id = payload.get("session_id") or payload.get("conversationId") or payload.get("sessionId")
        text = brief.compose(service, host=host, cwd=cwd or os.getcwd(), session_id=session_id,
                             source=payload.get("source"))
    finally:
        service.recorder.finish()
        service.close()
        memory.close()
    out = brief.render(text, args.format)
    if out:
        print(out)
    return 0


def _own_query(args: argparse.Namespace, service: Any) -> None:
    from . import query

    if args.remove:
        removed = query.remove(service.store, service.agent_id or "local", args.remove)
        _print(args, {"removed": removed}, f"Removed {args.remove}." if removed else f"No saved search named {args.remove}.")
        return
    params = {}
    for item in args.param:
        name, equals, value = item.partition("=")
        if not equals:
            raise ValueError("--param must look like NAME=VALUE")
        params[name] = value
    sql = sys.stdin.read() if args.sql == "-" else args.sql
    result = service.query(sql, params or None, saved=args.saved, save_as=args.save_as, description=args.description,
                           limit=args.limit, seconds=args.timeout, subject=args.subject)
    if sql is None and args.saved is None:
        lines = [f"{name}({columns})" for name, columns in result["tables"].items()]
        lines += ["", result["search"], "", "Examples:", *(f"  {example}" for example in result["examples"])]
        if result["saved"]:
            lines += ["", "Saved searches:", *(f"  {s['name']}  {s['description']}" for s in result["saved"])]
        _print(args, result, "\n".join(lines))
    elif args.jsonl:
        for row in result["rows"]:
            print(json.dumps(row, ensure_ascii=False))
    else:
        lines = ["\t".join(result["columns"])]
        lines += ["\t".join("" if v is None else " ".join(str(v).split()) for v in row.values()) for row in result["rows"]]
        _print(args, result, "\n".join(lines))
    if result.get("truncated"):
        print(f"Only the first {len(result['rows'])} rows are shown; raise --limit for more.", file=sys.stderr)


def _query(args: argparse.Namespace) -> int:
    command = args.history_command
    if command == "forget":
        from .store import HistoryStore

        store = HistoryStore.open_default()
        try:
            result = store.forget(host=args.host, session=args.session, everything=args.all)
        finally:
            store.close()
        _print(args, result, f"Removed {result['sessions']} sessions and {result['turns']} turns from the index. "
               "Your session files were not touched.")
        return 0
    memory = _memory(args)
    service = _service(args, memory)
    try:
        if command == "search":
            result = service.search(" ".join(args.query), host=args.host, project=args.project, kind=args.kind,
                                    since=args.since, file=args.file, limit=args.limit, doing=args.doing)
            lines = [f"Rule  {(rule['ts'] or '')[:10]}  {rule['text']}" for rule in result.get("standing_rules", ())]
            for hit in result["results"]:
                lines.append(f"{hit['ref']}  {hit['kind']}  {(hit['ts'] or '')[:16]}  {hit['project'] or ''}")
                lines.append(f"    {hit['snippet']}")
            _print(args, result, "\n".join(lines) or "No matching turns.")
        elif command == "read":
            result = service.read(args.ref, before=args.before, after=args.after, full=args.full)
            session = result["session"]
            lines = [f"{session['host']} session {session['session']}  {session.get('title') or ''}  "
                     f"{session.get('project') or ''}"]
            for turn in result["turns"]:
                marker = ">" if turn["target"] else " "
                label = turn["kind"] + (f" {turn['tool_name']}" if turn["tool_name"] else "")
                text = "[held by an incident]" if turn["held"] else turn["text"]
                lines.append(f"{marker} {turn['ref']}  {label}  {(turn['ts'] or '')[:19]}\n    "
                             + text.replace("\n", "\n    "))
            _print(args, result, "\n".join(lines))
        elif command == "sessions":
            result = service.sessions(host=args.host, project=args.project, since=args.since, limit=args.limit)
            lines = [f"{s['ref']}  {(s['ended_at'] or s['started_at'] or '')[:16]}  {s['turns']:5d} turns  "
                     f"{s['title'] or ''}  {s['project'] or ''}" for s in result["sessions"]]
            _print(args, result, "\n".join(lines) or "No sessions indexed yet.")
        elif command == "query":
            _own_query(args, service)
        elif command == "hold":
            import uuid

            target = service.store.resolve_ref(args.ref)
            incident = "hold_" + uuid.uuid4().hex[:12]
            with service.store.transaction():
                service.store.hold([target["turn_id"]], incident, actor="owner", reason=args.reason)
            result = {"turn_id": target["turn_id"], "incident": incident}
            _print(args, result, f"Held {args.ref} out of every agent's search. Undo with: "
                                 f"atmem history release {incident}")
        elif command == "release":
            store = service.store
            with store.transaction():
                if args.target.startswith("ht_") or args.target.count(":") >= 2:
                    target = store.resolve_ref(args.target)
                    released = store.db.execute("DELETE FROM history_holds WHERE turn_id=?",
                                                (target["turn_id"],)).rowcount
                else:
                    released = len(store.release(args.target))
            result = {"released": released}
            _print(args, result, f"Released {released} hold(s).")
        else:  # pragma: no cover - argparse restricts commands
            raise ValueError(command)
    finally:
        service.recorder.finish()
        service.close()
        memory.close()
    return 0
