"""Where each agent keeps its MCP servers, and how setup adds AtMem to them.

By default one agent uses one workspace everywhere on the computer. ``--project``
limits a workspace to one folder (the agent's own per-project settings win over
its global ones), and ``--add-workspace`` keeps the workspaces it already has.
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re

_LINKED_HOME = re.compile(r"[/\\]agents[/\\]([a-f0-9]{32})[/\\]agent-[a-f0-9]{24}[/\\]?$")


def linked_workspace(home: str | None) -> str | None:
    """The workspace ID when an AtMem home was created by ``atmem setup``."""
    match = _LINKED_HOME.search(str(home or ""))
    return match.group(1) if match else None


def project_folder(project: str) -> Path:
    folder = Path(project).expanduser().resolve()
    if not folder.is_dir():
        raise ValueError("--project must be an existing folder")
    # A Git repository is one project, whichever of its folders setup runs in.
    folder = next((parent for parent in (folder, *folder.parents) if (parent / ".git").exists()), folder)
    return folder


def host_target(agent: str, host_config: str | None, project: str | None) -> tuple[Path | None, tuple[str, ...]]:
    """The settings file to change, and where in it the MCP servers live."""
    lowered = agent.lower()
    kind = next((name for name in ("claude", "codex", "cursor") if name in lowered), None)
    explicit = Path(host_config).expanduser().absolute() if host_config else None
    if project is None:
        if explicit is None and kind == "codex":
            explicit = Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser().absolute() / "config.toml"
        return explicit, ("mcpServers",)
    folder = project_folder(project)
    if kind == "claude":
        # Claude Code's own private per-project settings: nothing is added to the repository.
        if explicit is None:
            custom = os.environ.get("CLAUDE_CONFIG_DIR")
            explicit = (Path(custom).expanduser() if custom else Path("~").expanduser()).absolute() / ".claude.json"
        return explicit, ("projects", folder.as_posix(), "mcpServers")
    if explicit is not None:
        return explicit, ("mcpServers",)
    if kind == "codex":
        return folder / ".codex" / "config.toml", ("mcpServers",)
    if kind == "cursor":
        return folder / ".cursor" / "mcp.json", ("mcpServers",)
    raise ValueError("--project works with Claude Code, Codex and Cursor; for another agent add --host-config")


def _is_ours(entry, expected) -> bool:
    """An entry an earlier ``atmem setup`` wrote for the same kind of server."""
    if not isinstance(entry, dict) or not isinstance(entry.get("args"), list) or not isinstance(entry.get("env"), dict):
        return False
    wanted = 3 if expected["args"][2:3] == ["mcp"] else 4
    return entry["args"][:wanted] == expected["args"][:wanted] and linked_workspace(entry["env"].get("ATMEM_HOME")) is not None


def merge_servers(servers: dict, entries: dict, *, label: str | None, add: bool, fallback) -> tuple[list[str], list[str]]:
    """Add ``entries`` to ``servers``. Returns their names and the workspaces they replaced."""
    names, replaced = [], []
    slug = re.sub(r"[^a-z0-9]+", "-", (label or "").lower()).strip("-")[:32]
    for name, value in entries.items():
        home = (value.get("env") or {}).get("ATMEM_HOME")
        workspace = linked_workspace(home)
        ours = [key for key, entry in servers.items() if workspace and _is_ours(entry, value)]
        same = [key for key in ours if linked_workspace(servers[key]["env"]["ATMEM_HOME"]) == workspace]
        if same:
            selected = same[0]
        elif ours and not add:
            selected = name if name in ours else ours[0]
        elif ours and slug and name + "-" + slug not in servers:
            selected = name + "-" + slug
        else:
            selected = fallback(name, value)
        if ours and not add:
            for key in ours:
                old = linked_workspace(servers[key]["env"]["ATMEM_HOME"])
                if old != workspace and old not in replaced:
                    replaced.append(old)
                if key != selected:
                    del servers[key]
        servers[selected] = value
        names.append(selected)
    return names, replaced


# ------------------------------------------------------------------ Codex TOML

def _loads(text: str) -> dict:
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10
        try:
            import tomli as tomllib
        except ModuleNotFoundError:
            raise ValueError("Codex setup needs Python 3.11 or newer") from None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"Codex config.toml is not valid TOML; nothing was changed: {error}") from None


def _markers(name: str) -> tuple[str, str]:
    return f"# >>> atmem setup: {name}", f"# <<< atmem setup: {name}"


def merge_toml(original: bytes | None, entries: dict, *, label: str | None, add: bool) -> tuple[bytes, list[str], list[str]]:
    """Add MCP servers to Codex's config.toml, leaving every other line as it was."""
    text = (original or b"").decode("utf-8")
    servers = _loads(text).get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("Codex config.toml must keep mcp_servers as a table")
    before = json.loads(json.dumps(servers, default=str))

    def fallback(name, value):
        if name not in servers or servers[name] == value:
            return name
        return name + "-" + sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:8]

    names, replaced = merge_servers(servers, entries, label=label, add=add, fallback=fallback)
    for name in [*before, *names]:
        if name in servers and before.get(name) == servers[name]:
            continue
        start, end = _markers(name)
        text, removed = re.subn(r"\n?" + re.escape(start) + r"\n.*?" + re.escape(end) + r"\n?", "\n", text, flags=re.S)
        if name in before and not removed:
            raise ValueError(f"Codex already has an MCP server named {name} that setup did not add; rename or remove it first")
        if name not in servers:
            continue
        value, quote = servers[name], lambda item: json.dumps(item, ensure_ascii=False)
        block = [start, f"[mcp_servers.{quote(name)}]", f"command = {quote(value['command'])}",
                 "args = [" + ", ".join(quote(arg) for arg in value["args"]) + "]",
                 "env = { " + ", ".join(f"{quote(key)} = {quote(item)}" for key, item in value["env"].items()) + " }", end]
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + "\n".join(block) + "\n"
    if _loads(text).get("mcp_servers", {}) != servers:
        raise ValueError("Codex config.toml could not be updated safely; nothing was changed")
    return text.encode(), names, replaced
