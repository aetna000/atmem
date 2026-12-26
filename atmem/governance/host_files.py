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
import sys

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


# Agents whose settings AtMem can write, by the names people use for --agent.
_ALIASES = {"claude": "claude", "claude-code": "claude", "codex": "codex", "cursor": "cursor",
            "cowork": "cowork", "claude-cowork": "cowork", "claude-desktop": "cowork",
            "copilot": "copilot", "github-copilot": "copilot", "vscode": "copilot",
            "antigravity": "antigravity", "agy": "antigravity", "grok": "grok", "grok-build": "grok"}
HOSTS = {"claude": "Claude Code", "cowork": "Claude Cowork", "codex": "Codex", "copilot": "GitHub Copilot",
         "cursor": "Cursor", "antigravity": "Antigravity", "grok": "Grok"}
SERVERS, VSCODE = ("mcpServers",), ("servers",)


def host_kind(agent: str, *, exact: bool = False) -> str | None:
    """The app an agent name stands for. Without ``exact``, names such as ``codex-work`` count too."""
    lowered = agent.lower()
    if lowered in _ALIASES or exact:
        return _ALIASES.get(lowered)
    return next((_ALIASES[name] for name in ("cowork", "claude-desktop", "claude", "codex", "cursor", "copilot",
                                             "antigravity", "grok") if name in lowered), None)


def _app_data() -> Path:
    from atmem.discover.locations import app_root

    return app_root(Path.home(), sys.platform, dict(os.environ))[0]


def _claude_desktop() -> Path:
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or "~/AppData/Local").expanduser()
        # Newer builds of Claude moved their data here; the older folder stays behind and is no longer read.
        for moved in sorted((local / "Claude-Data").glob("claude_*")):
            if moved.is_dir():
                return moved
        # The Windows Store build before that kept its own private copy of the application data folder.
        for package in sorted((local / "Packages").glob("Claude_*")):
            return package / "LocalCache" / "Roaming" / "Claude"
    return _app_data() / "Claude"


def user_targets(kind: str | None) -> list[tuple[Path, tuple[str, ...]]]:
    """An app's own MCP settings for this user. Copilot has two: its CLI and agent, and VS Code."""
    def folder(variable: str, default: str) -> Path:
        return Path(os.environ.get(variable) or default).expanduser().absolute()

    if kind == "claude":
        return [(folder("CLAUDE_CONFIG_DIR", "~") / ".claude.json", SERVERS)]
    if kind == "codex":
        return [(folder("CODEX_HOME", "~/.codex") / "config.toml", SERVERS)]
    if kind == "cursor":
        return [(Path("~/.cursor/mcp.json").expanduser().absolute(), SERVERS)]
    if kind == "cowork":
        return [(_claude_desktop() / "claude_desktop_config.json", SERVERS)]
    if kind == "antigravity":
        return [(folder("GEMINI_CLI_HOME", "~") / ".gemini" / "config" / "mcp_config.json", SERVERS)]
    if kind == "grok":
        return [(folder("GROK_HOME", "~/.grok") / "config.toml", SERVERS)]
    if kind == "copilot":
        editor = _app_data() / "Code" / "User"
        return [(folder("COPILOT_HOME", "~/.copilot") / "mcp-config.json", SERVERS),
                *([(editor / "mcp.json", VSCODE)] if editor.is_dir() else [])]
    return []


def host_targets(agent: str, host_config: str | None, project: str | None) -> list[tuple[Path, tuple[str, ...]]]:
    """The settings files to change, and where in each the MCP servers live. Empty: the user adds them by hand."""
    kind = host_kind(agent)
    explicit = Path(host_config).expanduser().absolute() if host_config else None
    named = VSCODE if explicit is not None and explicit.name == "mcp.json" and explicit.parent.name in {"User", ".vscode"} else SERVERS
    if project is None:
        if explicit is not None:
            return [(explicit, named)]
        return user_targets("codex" if kind == "codex" else host_kind(agent, exact=True))
    folder = project_folder(project)
    if kind == "claude":
        # Claude Code's own private per-project settings: nothing is added to the repository.
        return [(explicit or user_targets("claude")[0][0], ("projects", folder.as_posix(), "mcpServers"))]
    if explicit is not None:
        return [(explicit, named)]
    files = {"codex": [(".codex/config.toml", SERVERS)], "cursor": [(".cursor/mcp.json", SERVERS)],
             "copilot": [(".github/mcp.json", SERVERS), (".vscode/mcp.json", VSCODE)],
             "antigravity": [(".agents/mcp_config.json", SERVERS)], "grok": [(".grok/config.toml", SERVERS)]}.get(kind or "")
    if not files:
        raise ValueError("--project works with Claude Code, Codex, Cursor, GitHub Copilot, Antigravity and Grok; for another agent add --host-config")
    return [(folder / name, container) for name, container in files]


def host_target(agent: str, host_config: str | None, project: str | None) -> tuple[Path | None, tuple[str, ...]]:
    """The first settings file, or nothing when AtMem does not know this agent."""
    return (host_targets(agent, host_config, project) or [(None, SERVERS)])[0]


# Outside a Git repository these agents read a folder's settings only when they are opened in exactly that
# folder. A second entry in the user's own settings covers the folders inside it and is empty anywhere else.
ONLY_INSIDE = "ATMEM_ONLY_INSIDE"
_FOLDER_ONLY = {"claude", "codex", "copilot", "grok"}


def out_of_reach(env, cwd: str) -> bool:
    """True for that second entry, except in the folders inside its folder."""
    limit = env.get(ONLY_INSIDE)
    if not limit:
        return False
    folder, here = Path(limit).resolve(), Path(cwd).resolve()
    # In the folder itself, and anywhere in a repository, the folder's own settings already apply.
    return folder not in here.parents or (folder / ".git").exists()


def inside_target(agent: str, folder: Path) -> tuple[str, Path, tuple[str, ...]] | None:
    """The name and settings file of that second entry, or None when the agent does not need one."""
    kind = host_kind(agent)
    if kind not in _FOLDER_ONLY or (folder / ".git").exists():
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-")[:24] or "folder"
    return (f"atmem-{slug}-{sha256(str(folder).encode()).hexdigest()[:6]}", *user_targets(kind)[0])


def reaches_inside(agent: str, folder: Path) -> bool:
    """Whether the folder's own settings already apply in the folders inside it."""
    return (folder / ".git").exists() and host_kind(agent) in _FOLDER_ONLY


def host_entry(entry: dict, target: Path, container: tuple[str, ...]) -> dict:
    """The same server in the form this app reads."""
    if container == VSCODE:
        return {"type": "stdio", **entry}
    if target.name == "mcp-config.json" or target.parent.name == ".github":
        # Copilot otherwise hides tools behind a tool search, and its agent never thinks of memory.
        return {"type": "local", **entry, "tools": ["*"], "deferTools": "never"}
    return entry


def _is_ours(entry, expected) -> bool:
    """An entry an earlier ``atmem setup`` wrote for the same kind of server."""
    if not isinstance(entry, dict) or not isinstance(entry.get("args"), list) or not isinstance(entry.get("env"), dict):
        return False
    if ONLY_INSIDE in entry["env"]:
        return False
    wanted = 3 if expected["args"][2:3] == ["mcp"] else 4
    return entry["args"][:wanted] == expected["args"][:wanted] and linked_workspace(entry["env"].get("ATMEM_HOME")) is not None


def merge_servers(servers: dict, entries: dict, *, label: str | None, add: bool, fallback) -> tuple[list[str], list[str]]:
    """Add ``entries`` to ``servers``. Returns their names and the workspaces they replaced."""
    names, replaced = [], []
    slug = re.sub(r"[^a-z0-9]+", "-", (label or "").lower()).strip("-")[:32]
    for name, value in entries.items():
        if ONLY_INSIDE in (value.get("env") or {}):
            servers[name] = value
            names.append(name)
            continue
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
            raise ValueError("This agent's settings need Python 3.11 or newer") from None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"config.toml is not valid TOML; nothing was changed: {error}") from None


def _markers(name: str) -> tuple[str, str]:
    return f"# >>> atmem setup: {name}", f"# <<< atmem setup: {name}"


def merge_toml(original: bytes | None, entries: dict, *, label: str | None, add: bool) -> tuple[bytes, list[str], list[str]]:
    """Add MCP servers to Codex's config.toml, leaving every other line as it was."""
    text = (original or b"").decode("utf-8")
    servers = _loads(text).get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("config.toml must keep mcp_servers as a table")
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
            raise ValueError(f"This agent already has an MCP server named {name} that setup did not add; rename or remove it first")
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
