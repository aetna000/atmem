"""``atmem gateway setup``: connect one source to one agent by answering questions."""
from __future__ import annotations

from getpass import getpass
import json
from pathlib import Path
import re
import sys

from atmem.gateway.connectors import check
from atmem.gateway.registry import SourceRegistry, identifier
from atmem.installs import module_arguments
from atmem.show import agent_homes, main_home

KINDS = {"sqlite": "SQLite database file", "postgres": "PostgreSQL database", "http": "Web API that answers AtMem's requests",
         "mem0": "Mem0 cloud (app.mem0.ai)", "mem0-local": "Mem0 on this computer or your own server", "supermemory": "Supermemory"}


def _address(value: str) -> str:
    """The address as people type it: localhost and a missing http:// both mean this computer."""
    value = value.strip().rstrip("/")
    if re.match(r"(localhost|127\.0\.0\.1)(:|/|$)", value):
        value = "http://" + value
    return re.sub(r"^(https?://)localhost(?=[:/]|$)", r"\g<1>127.0.0.1", value)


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
    config: dict = {"connector": "mem0" if kind == "mem0-local" else kind, "namespace": args.namespace or args.source}
    secret, notes = None, []
    if kind == "sqlite":
        config["database"] = str(Path(args.database or _ask("Path of the database file", "--database")).expanduser().absolute())
    elif args.secret_stdin:
        secret = sys.stdin.readline(4097).strip()
    elif kind == "postgres":
        secret = _ask("Database address, like postgresql://user:password@host:5432/database (hidden as you type)", "--secret-stdin", private=True)
    elif kind not in {"http", "mem0-local"}:
        secret = _ask(f"{KINDS[kind]} API key (hidden as you type)", "--secret-stdin", private=True)
    if kind in {"http", "mem0-local"}:
        config["endpoint"] = _address(args.url or _ask("Address of the web API" if kind == "http" else
                                                       "Address of your Mem0 server, like http://localhost:8888", "--url"))
        if secret is None and sys.stdin.isatty():
            secret = getpass("Its API key, or Enter for none (hidden as you type): ").strip() or None
    if kind in {"mem0", "mem0-local", "supermemory"} and not args.namespace:
        config["namespace"] = _ask("User ID in Mem0" if kind != "supermemory" else "Container tag in Supermemory", "--namespace")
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


def _check(folder: Path, workspace: str, config: dict, secret: str | None) -> bool:
    """Use the new connection once, before anything is saved, so a wrong key or address shows up now."""
    from atmem.gateway.connectors import validate_connection
    from atmem.local_api import write_private

    validate_connection(config)
    if "tables" in config:
        return True  # opening it to list the tables was the check
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    trial = folder / f".{workspace}-check-key.json"
    try:
        if secret:
            write_private(trial, json.dumps({"api_key": secret}).encode())
        return check({**config, **({"credential_file": str(trial)} if secret else {})})
    finally:
        trial.unlink(missing_ok=True)


def _saved_connection(registry, settings: Path, source: str, args) -> dict | None:
    """This source as another agent on this computer already uses it, unless the command describes it anew."""
    if not settings.exists() or args.secret_stdin or any((args.url, args.database, args.tables, args.namespace)):
        return None
    config = registry.load()["sources"].get(source)
    if config and args.type:
        kind = "mem0-local" if config["connector"] == "mem0" and "endpoint" in config else config["connector"]
        return config if kind == args.type else None
    return config


def _as_agent(endpoint: str | None, settings: Path, credential: Path, source: str) -> bool:
    """One real request with the agent's own key, through the same route the agent will use. atmem.ai shows it in Activity."""
    from atmem.gateway.http import LocalGatewayClient, RemoteGatewayClient

    client = RemoteGatewayClient(endpoint, credential) if endpoint else LocalGatewayClient(settings, credential)
    try:
        client.query(source, "read", "What do you know?")
    except PermissionError:
        return False  # The owner lets this agent save here, not read.
    except RuntimeError as error:
        raise ValueError(f"a test request as the agent failed: {error}") from None
    return True


def setup(args) -> dict:
    from atmem.governance.host_files import folder_entries, host_kind, host_targets, places_of, remembered_host, user_targets
    from atmem.governance.setup import _publish_all, _publish_inside, _verify_mcp
    from atmem.local_api import write_private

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
        registry = SourceRegistry(settings)
        saved = None if args.reconnect else _saved_connection(registry, settings, source, args)
        config, secret, held_back = (saved, None, []) if saved else _connection(args)
        found = check(saved) if saved and "tables" not in saved else True if saved else _check(folder, workspace, config, secret)
        result["reused"] = bool(saved)
        if not settings.exists():
            registry.create(workspace)
        if secret:
            key_file = folder / f"{workspace}-{source.replace(':', '_')}-key.json"
            write_private(key_file, json.dumps({"api_key": secret}).encode())
            config["credential_file"] = str(key_file)
        if not saved:
            draft = folder / ".connection.json"
            try:
                write_private(draft, json.dumps(config).encode())
                registry.put(source, draft)
            finally:
                draft.unlink(missing_ok=True)
        reach = ["--config", str(settings)]
        result.update(connected_to="Mem0 at " + config["endpoint"] if config["connector"] == "mem0" and "endpoint" in config else KINDS[config["connector"]],
                      found=found, namespace=config["namespace"], tables=list(config.get("tables", {})), held_back=held_back,
                      settings=str(settings))
    if args.server:
        return {**result, "server": True}
    host = remembered_host(home, args.agent)
    targets = host_targets(host, args.host_config, None) or user_targets(host_kind(host))
    entry = {"command": sys.executable, "args": module_arguments("atmem.cli", "gateway", "mcp", *reach, "--credential-file", str(credential)),
             "env": {"ATMEM_HOME": str(home)}}
    _verify_mcp(entry, "context_sources")
    result["checked"] = _as_agent(args.endpoint, settings, credential, source)
    if not targets:
        return {**result, "agent": args.agent, "agent_settings": None, "add_by_hand": {"atmem-context": entry}, "gateway": args.endpoint or "this computer"}
    locks, written = main_home() / "locks" / "mcp-configuration", []
    # The source belongs to a workspace, so it goes where this agent uses that workspace: its folders, or every project.
    for place in places_of(main_home(), host, home) if args.host_config is None else [None]:
        entries = folder_entries(host, place, args.host_config, {"atmem-context": entry})
        published = _publish_all(host_targets(host, args.host_config, place) or targets, entries, locks, label=None, add=False)
        _publish_inside(published, host, place, args.host_config, next(iter(entries.values())), locks, "atmem-context")
        written.append(published["path"])
    return {**result, "agent": args.agent, "agent_settings": written[0], "gateway": args.endpoint or "this computer"}


def summary(result: dict) -> str:
    lines = []
    if result.get("connected_to"):
        lines += [f"{result['source']} is connected: {result['connected_to']}."]
        if result.get("reused"):
            lines += ["  This computer already had this connection, so it was used again. To enter it anew, add --reconnect."]
        if not result.get("found", True):
            lines += [f"  It answered, but a first look found nothing for {result['namespace']}. That is normal if it is new. If you expected memories, "
                      "check that ID and run this command again."]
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
    tested = ["  Tested: a request as " + result["agent"] + " went through. It is in Activity on atmem.ai."] if result.get("checked") else []
    if by_hand := result.get("add_by_hand"):
        from atmem.governance.setup import by_hand_lines

        return "\n".join([*lines, f"{result['agent']} may use {result['source']}.", *tested, "  " + where, "",
                          *by_hand_lines(by_hand, "It cannot use this source until you do."), "",
                          f"Then restart {result['agent']} and ask it something from {result['source']}."])
    return "\n".join([*lines, f"{result['agent']} can now use {result['source']}.", *tested, "  " + where,
                      "  Agent settings: " + result["agent_settings"], "", f"Restart {result['agent']}, then ask it something from {result['source']}."])
