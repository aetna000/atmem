"""Connect agents without an account: ``atmem setup --local`` and the local dashboard.

It makes the same layout as a workspace from atmem.ai (one encrypted memory file per workspace, one AtMem Home
per agent), so every command and the dashboard work the same way. Nothing is sent to atmem.ai.
The owner can set each agent to full, read or off; the agent's AtMem server checks that on every call.
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import uuid
from typing import Any

from atmem.governance.host_files import HOSTS
from atmem.installs import module_arguments
from atmem.show import agent_homes, main_home

LEVELS = ("full", "read", "off")
SCOPE = "project:shared"


# ------------------------------------------------------------------------------------------- what an agent may do

def _access_path(home: Path) -> Path:
    return home / "config" / "access.json"


def access(home: Path) -> str:
    """This agent's level. A damaged file means off: a limit the owner set must not vanish by accident."""
    try:
        value = json.loads(_access_path(home).read_text(encoding="utf-8"))["access"]
    except FileNotFoundError:
        return "full"
    except (OSError, ValueError, KeyError, TypeError):
        return "off"
    return value if value in LEVELS else "off"


def changes_memory(tool: str) -> bool:
    """Anything not known to only read counts as a change, so a new tool is refused until it is listed."""
    from atmem.receipts.extract import READ

    return tool not in READ and tool not in {"memory_capabilities", "search_history", "read_history", "check_draft", "history_sessions",
                                             "query_history", "receipts_status", "trace", "memory_verify"}


def refusal(tool: str) -> str | None:
    """Why the owner's setting stops this call, for the agent whose AtMem Home this is."""
    from atmem.governance.host_files import linked_workspace
    from atmem.home.layout import resolve_home

    home = resolve_home()
    if linked_workspace(str(home)) is None or tool == "memory_capabilities":
        return None
    level = access(home)
    if level == "off":
        return "the owner turned this agent's memory off in the AtMem dashboard"
    if level == "read" and changes_memory(tool):
        return "the owner lets this agent read memory, not change it"
    return None


def set_access(agent_home: str, level: str) -> dict[str, Any]:
    from atmem.local_api import write_private

    if level not in LEVELS:
        raise ValueError("choose full, read or off")
    home = next((home for home in agent_homes() if _key(home) == agent_home), None)
    if home is None:
        raise ValueError("that agent is not set up on this computer")
    write_private(_access_path(home), json.dumps({"access": level}).encode())
    return {"access": level}


def _key(home: Path) -> str:
    return home.parent.name + "/" + home.name


def agents() -> list[dict[str, Any]]:
    from atmem.governance.client import load_connection

    found = []
    for home in agent_homes():
        name, online, remote = None, False, None
        try:
            name = json.loads((home / "config" / "local.json").read_text(encoding="utf-8"))["agent"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            name, online = load_connection(home / "config" / "governance" / "connection.json")[1]["agentId"], True
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            link = json.loads((home / "config" / "network.json").read_text(encoding="utf-8"))
            name, remote = name or link["name"], link["address"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if name:
            found.append({"key": _key(home), "name": name, "workspace": home.parent.name, "access": access(home),
                          "atmem_ai": online, "memory_on": remote})
    return found


# --------------------------------------------------------------------------------------------- local workspaces

def _workspaces_path() -> Path:
    return main_home() / "config" / "local-workspaces.json"


def workspaces() -> dict[str, str]:
    """Local workspaces by ID, with the names their owner gave them."""
    try:
        value = json.loads(_workspaces_path().read_text(encoding="utf-8"))["workspaces"]
        return {key: str(name) for key, name in value.items() if re.fullmatch(r"[a-f0-9]{32}", key)}
    except FileNotFoundError:
        return {}


def _workspace(name: str | None) -> tuple[str, str]:
    """The named local workspace, made when new. Without a name: the first one, which agents share."""
    from atmem.local_api import write_private
    from atmem.locking import ProcessFileLock

    path = _workspaces_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with ProcessFileLock(path.with_suffix(".lock"), blocking=True):
        known = workspaces()
        if name is None and known:
            return next(iter(known.items()))
        name = " ".join((name or "Shared memory").split())[:60]
        if not name or not name.isprintable():
            raise ValueError("choose a readable workspace name")
        for key, value in known.items():
            if value.casefold() == name.casefold():
                return key, value
        key = uuid.uuid4().hex
        write_private(path, json.dumps({"workspaces": {**known, key: name}}, indent=2).encode())
        return key, name


# ------------------------------------------------------------------------------------------------------- connect

def settings_file(agent: str) -> Path | None:
    """Where a known agent keeps its MCP servers."""
    from atmem.governance.host_files import host_kind, user_targets

    targets = user_targets(host_kind(agent))
    return targets[0][0] if targets else None


def installed() -> list[dict[str, str]]:
    """Agents that look installed here, for the dashboard's Connect buttons."""
    from atmem.governance.host_files import user_targets

    found = []
    for agent, name in HOSTS.items():
        for path, _ in user_targets(agent):
            folder = path.parent.parent if agent == "antigravity" else path.parent
            if path.exists() or (agent != "claude" and folder.is_dir()):
                found.append({"agent": agent, "name": name})
                break
    return found


def connect(*, agent: str, host_config: str | None = None, project: str | None = None, workspace: str | None = None,
            add_workspace: bool = False, lookup: bool = True, name: str | None = None) -> dict[str, Any]:
    from atmem.governance.host_files import folder_entries, host_kind, host_targets, project_folder, remember_folder, remember_host, user_targets
    from atmem.governance.setup import _encrypt, _publish_all, _publish_inside, _verify_mcp
    from atmem.local_api import write_private
    from atmem.private_paths import protect_private_path
    from atmem.prompt_hook import install

    called = name or agent
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", one) for one in (agent, called)):
        raise ValueError("choose a valid agent name, such as claude")
    targets = user_targets(host_kind(agent)) if host_config is None and project is None else host_targets(agent, host_config, project)
    base = main_home()
    base.mkdir(parents=True, exist_ok=True)
    protect_private_path(base)
    selected, name = _workspace(workspace)
    home = base / "agents" / selected / ("agent-" + sha256(called.encode()).hexdigest()[:24])
    database = base / "memory" / selected / "memories.db"
    for folder in (home, database.parent):
        folder.mkdir(parents=True, exist_ok=True)
        protect_private_path(folder)
    encryption = _encrypt(str(database))
    write_private(home / "config" / "local.json", json.dumps({"format": "atmem-local-agent-v1", "agent": called}).encode())
    entry = {"command": sys.executable, "args": module_arguments("atmem.cli", "mcp", "--db", str(database), "--subject", SCOPE),
             "env": {"ATMEM_HOME": str(home), "ATMEM_AGENT_ID": called, "ATMEM_WORKSPACE_NAME": name}}
    _verify_mcp(entry, "memory_capabilities")
    remember_host(home, agent)
    known = bool(targets)
    targets = targets or [(base / "mcp" / selected / (home.name + ".json"), ("mcpServers",))]
    target = targets[0][0]
    entries = folder_entries(agent, project, host_config, {"atmem": entry})
    entry = next(iter(entries.values()))
    published = _publish_all(targets, entries, base / "locks" / "mcp-configuration", label=name, add=add_workspace)
    if project:
        remember_folder(base, agent, project, home, published["path"], alone=not add_workspace)
    published = _publish_inside(published, agent, project, host_config, entry, base / "locks" / "mcp-configuration")
    return {"ready": True, "local": True, "agent_id": called, "workspace_id": selected, "workspace_name": name,
            "project": str(project_folder(project)) if project else None, "database": str(database),
            "encryption": encryption, "lookup": install(target, base, enabled=lookup), "agent_home": str(home),
            "mcp_config": str(target), "host_configuration": published, "add_by_hand": None if known else {"atmem": entry}}
