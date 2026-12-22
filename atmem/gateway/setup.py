"""``atmem gateway setup``: connect one source to one agent by answering questions."""
from __future__ import annotations

from getpass import getpass
import json
from pathlib import Path
import re
import sys

from atmem.gateway.registry import SourceRegistry, identifier
from atmem.show import agent_homes, main_home

KINDS = {"sqlite": "SQLite database file", "postgres": "PostgreSQL database", "http": "Web API that answers AtMem's requests",
         "mem0": "Mem0", "supermemory": "Supermemory"}


def _ask(question: str, option: str, *, private: bool = False) -> str:
    if not sys.stdin.isatty():
        raise ValueError(f"add {option}, or run this command in a terminal to be asked")
    answer = (getpass if private else input)(question + ": ").strip()
    if not answer:
        raise ValueError("nothing was entered, so nothing was changed")
    return answer


def _choose(question: str, options: list[str], option: str) -> list[int]:
    print(question, file=sys.stderr)
    for number, name in enumerate(options, 1):
        print(f"  {number}. {name}", file=sys.stderr)
    answer = _ask("Type a number, or several separated by commas", option)
    picked = [int(part) for part in re.split(r"[,\s]+", answer) if part.isdigit()]
    if not picked or any(not 1 <= number <= len(options) for number in picked):
        raise ValueError("choose numbers from the list")
    return [number - 1 for number in picked]


def _agent(name: str, source: str, workspace: str | None):
    """This agent's own key, in the workspace where atmem.ai lets it use the source."""
    from atmem.governance.client import load_connection

    connected = []
    for home in agent_homes():
        path = home / "config" / "governance" / "connection.json"
        try:
            client, binding = load_connection(path)
        except (OSError, ValueError, KeyError):
            continue
        if binding["agentId"] == name and workspace in (None, binding["workspaceId"]):
            connected.append((path, client, binding["workspaceId"], home))
    if not connected:
        raise ValueError(f"{name} is not connected to atmem.ai on this computer. On https://atmem.ai/account/ choose Connect an agent, "
                         "run the command it shows, then run this one again")
    for found in connected:
        for item in found[1].request("/v1/workspaces/" + found[2] + "/sources"):
            if item["id"] == source:
                return found
    raise ValueError(f"{name} may not use a source called {source}. On https://atmem.ai/account/ check the source's ID under Sources, "
                     f"then in the access table on Home set {name} to Can read, save, and run this command again")


def _connection(args) -> tuple[dict, str | None, list[str]]:
    kind = args.type
    if kind is None:
        kind = list(KINDS)[_choose("What is this source?", list(KINDS.values()), "--type")[0]]
    if kind not in KINDS:
        raise ValueError("choose one of: " + ", ".join(KINDS))
    config: dict = {"connector": kind, "namespace": args.namespace or args.source}
    secret, notes = None, []
    if kind == "sqlite":
        config["database"] = str(Path(args.database or _ask("Path of the database file", "--database")).expanduser().absolute())
    elif args.secret_stdin:
        secret = sys.stdin.readline(4097).strip()
    elif kind == "postgres":
        secret = _ask("Database address, like postgresql://user:password@host:5432/database (hidden as you type)", "--secret-stdin", private=True)
    elif kind != "http":
        secret = _ask(f"{KINDS[kind]} API key (hidden as you type)", "--secret-stdin", private=True)
    if kind == "http":
        config["endpoint"] = args.url or _ask("Address of the web API", "--url")
        if secret is None and sys.stdin.isatty():
            secret = getpass("Its API key, or Enter for none (hidden as you type): ").strip() or None
    if kind in {"mem0", "supermemory"} and not args.namespace:
        config["namespace"] = _ask("User ID in Mem0" if kind == "mem0" else "Container tag in Supermemory", "--namespace")
    if kind in {"sqlite", "postgres"}:
        from atmem.gateway.tables import inspect

        found = {name: table for name, table in inspect(config, secret).items() if table["columns"]}
        if not found:
            raise ValueError("the database opened, but has no tables this user can read")
        print(f"Connected. {len(found)} table{'s' if len(found) != 1 else ''} found.", file=sys.stderr)
        if args.tables:
            wanted = list(found) if args.tables == "all" else [name.strip() for name in args.tables.split(",")]
            wanted = ["public." + name if name not in found and "public." + name in found else name for name in wanted]
            if missing := [name for name in wanted if name not in found]:
                raise ValueError("no such table: " + ", ".join(missing) + ". Tables: " + ", ".join(found))
        else:
            wanted = [list(found)[i] for i in _choose("Which tables may the agent read?", list(found), "--tables")]
        config["tables"] = {name: found[name]["columns"] for name in wanted}
        notes = [f"{name}.{column}" for name in wanted for column in found[name]["held_back"]]
    return config, secret, notes


def setup(args) -> dict:
    from atmem.governance.host_files import host_target
    from atmem.governance.setup import _publish_config, _verify_mcp
    from atmem.local_api import write_private
    from atmem.local_connect import settings_file

    source = identifier(args.source)
    config, secret, held_back = {}, None, []
    result: dict = {"source": source}
    if not args.server:
        credential, client, workspace, home = _agent(args.agent, source, args.workspace)
    elif not args.workspace:
        raise ValueError("--server needs --workspace: the workspace ID shown in Settings on atmem.ai")
    else:
        workspace = args.workspace
    folder = main_home() / "gateway"
    settings = folder / (workspace + ".json")
    if args.endpoint:
        reach = ["--endpoint", args.endpoint]
    else:
        config, secret, held_back = _connection(args)
        registry = SourceRegistry(settings)
        if not settings.exists():
            registry.create(workspace)
        if secret:
            key_file = folder / f"{workspace}-{source.replace(':', '_')}-key.json"
            write_private(key_file, json.dumps({"api_key": secret}).encode())
            config["credential_file"] = str(key_file)
        draft = folder / ".connection.json"
        try:
            write_private(draft, json.dumps(config).encode())
            registry.put(source, draft)
        finally:
            draft.unlink(missing_ok=True)
        reach = ["--config", str(settings)]
        result.update(connected_to=KINDS[config["connector"]], tables=list(config.get("tables", {})), held_back=held_back,
                      settings=str(settings))
    if args.server:
        return {**result, "server": True}
    known = settings_file(args.agent)
    target, container = host_target(args.agent, args.host_config or (str(known) if known else None), None)
    if target is None:
        raise ValueError(f"AtMem does not know where {args.agent} keeps its settings; add --host-config PATH")
    entry = {"command": sys.executable, "args": ["-m", "atmem.cli", "gateway", "mcp", *reach, "--credential-file", str(credential)],
             "env": {"ATMEM_HOME": str(home)}}
    _verify_mcp(entry, "context_sources")
    published = _publish_config(target, {"atmem-context": entry}, main_home() / "locks" / "mcp-configuration", container=container)
    return {**result, "agent": args.agent, "agent_settings": published["path"], "gateway": args.endpoint or "this computer"}


def summary(result: dict) -> str:
    lines = []
    if result.get("connected_to"):
        lines += [f"{result['source']} is connected: {result['connected_to']}."]
        if result["tables"]:
            lines += ["  Tables the agent can read: " + ", ".join(result["tables"])]
        if result["held_back"]:
            lines += ["  Kept from the agent, because they look like secrets: " + ", ".join(result["held_back"])]
        lines += ["  Gateway settings: " + result["settings"]]
    if result.get("server"):
        return "\n".join([*lines, "", "Next, on this server:", f"  atmem gateway serve --config \"{result['settings']}\"",
                          "It listens on this computer only. Put an HTTPS proxy in front of it, or add --host 0.0.0.0 --tls-cert FILE --tls-key FILE.",
                          "", "Then, on each computer with an agent:",
                          f"  atmem gateway setup --source {result['source']} --agent claude --endpoint https://YOUR-SERVER"])
    where = "The gateway runs on this computer, inside the agent. There is no server to start." if result["gateway"] == "this computer" \
        else "It uses the gateway at " + result["gateway"] + "."
    return "\n".join([*lines, f"{result['agent']} can now use {result['source']}.", "  " + where,
                      "  Agent settings: " + result["agent_settings"], "", f"Restart {result['agent']}, then ask it something from {result['source']}."])
