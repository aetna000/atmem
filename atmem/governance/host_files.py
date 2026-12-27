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

from atmem.installs import without_flags

_LINKED_HOME = re.compile(r"[/\\]agents[/\\]([a-f0-9]{32})[/\\]agent-[a-f0-9]{24}[/\\]?$")


def linked_workspace(home: str | None) -> str | None:
    """The workspace ID when an AtMem home was created by ``atmem setup``."""
    match = _LINKED_HOME.search(str(home or ""))
    return match.group(1) if match else None


class Folder(str):
    """``--folder``: that folder itself, even when it is part of a Git repository."""


def project_folder(project: str) -> Path:
    folder = Path(project).expanduser().resolve()
    if not folder.is_dir():
        raise ValueError("--project and --folder need an existing folder")
    if isinstance(project, Folder):
        return folder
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
    if explicit is None and kind in _FOLDER_ONLY and part_of_repository(folder):
        # These agents read settings at the top of a repository only, so this folder's entry is in the user's own.
        return [user_targets(kind)[0], *([(folder / ".vscode/mcp.json", VSCODE)] if kind == "copilot" else [])]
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


def remember_host(home: Path, agent: str) -> None:
    """Keep which app an agent runs in. Its name on atmem.ai may be anything: ``--agent claude --name work-laptop``."""
    from atmem.local_api import write_private

    write_private(home / "config" / "host.json", json.dumps({"format": "atmem-agent-host-v1", "host": agent}).encode())


def remembered_host(home: Path | None, name: str) -> str:
    """The app the agent called ``name`` runs in, or the name itself when setup did not record one."""
    try:
        host = json.loads((Path(home) / "config" / "host.json").read_text(encoding="utf-8"))["host"] if home else name
    except (OSError, ValueError, KeyError, TypeError):
        return name
    return host if isinstance(host, str) else name


def host_target(agent: str, host_config: str | None, project: str | None) -> tuple[Path | None, tuple[str, ...]]:
    """The first settings file, or nothing when AtMem does not know this agent."""
    return (host_targets(agent, host_config, project) or [(None, SERVERS)])[0]


# Outside a Git repository these agents read a folder's settings only when they are opened in exactly that
# folder. A second entry in the user's own settings covers the folders inside it and is empty anywhere else.
ONLY_INSIDE = "ATMEM_ONLY_INSIDE"
_FOLDER_ONLY = {"claude", "codex", "copilot", "grok"}


def part_of_repository(folder: Path) -> bool:
    return not (folder / ".git").exists() and any((parent / ".git").exists() for parent in folder.parents)


# A folder, a project or every project: the closest one answers. Entries for a folder name it.
FOLDER = "ATMEM_FOLDER"


def _app_of(home: Path) -> str | None:
    """The app of the agent whose AtMem Home this is."""
    try:
        return host_kind(json.loads((home / "config" / "host.json").read_text(encoding="utf-8"))["host"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # Set up before AtMem recorded it: the Home is named after the agent.
        return next((kind for name, kind in _ALIASES.items() if home.name == "agent-" + sha256(name.encode()).hexdigest()[:24]), None)


def _folders_file(base: Path) -> Path:
    return base / "config" / "folders.json"


def _folders(base: Path) -> list[dict]:
    try:
        rows = json.loads(_folders_file(base).read_text(encoding="utf-8"))["folders"]
        return [row for row in rows if all(isinstance(row.get(name), str) for name in ("app", "folder", "home", "settings"))]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def remember_folder(base: Path, agent: str, project: str, home: Path, settings: str, *, alone: bool) -> None:
    """Note that this folder has its own workspace. Not ``alone``: the owner keeps the wider ones there too."""
    from atmem.local_api import write_private
    from atmem.locking import ProcessFileLock

    app, folder = host_kind(agent), str(project_folder(project))
    if app is None:
        return
    (base / "locks").mkdir(parents=True, exist_ok=True)
    with ProcessFileLock(base / "locks" / "folders.lock"):
        rows = [row for row in _folders(base) if (row["app"], row["folder"]) != (app, folder)]
        if alone:
            rows.append({"app": app, "folder": folder, "home": str(home), "settings": settings})
        write_private(_folders_file(base), (json.dumps({"format": "atmem-folders-v1", "folders": rows}, indent=2) + "\n").encode())


def _still_there(row: dict) -> bool:
    """Whether the agent's settings still hold that folder's entry; the owner may have removed it."""
    path = Path(row["settings"])

    def holds(value) -> bool:
        if isinstance(value, dict):
            env = value.get("env")
            if isinstance(env, dict) and env.get(FOLDER) == row["folder"] and env.get("ATMEM_HOME") == row["home"]:
                return True
            return any(holds(item) for item in value.values())
        return False

    try:
        text = path.read_text(encoding="utf-8")
        return holds(_loads(text) if path.suffix == ".toml" else json.loads(text))
    except (OSError, ValueError):
        return False


def _closer_folder(env, here: Path) -> bool:
    """True when a folder closer to ``here`` has its own workspace for the same app."""
    if linked_workspace(env.get("ATMEM_HOME")) is None:
        return False
    home = Path(env["ATMEM_HOME"])
    rows = _folders(home.parents[2])
    if not rows or (app := _app_of(home)) is None:
        return False
    around = (here, *here.parents) if app in _FOLDER_ONLY else (here,)
    for folder in around:
        if env.get(FOLDER) == str(folder):
            return False
        if any(row["app"] == app and row["folder"] == str(folder) and _still_there(row) for row in rows):
            return True
    return False


def out_of_reach(env, cwd: str) -> bool:
    """True where this entry must stay silent: another one, closer to the folder the agent is in, answers there."""
    here = Path(cwd).resolve()
    if _closer_folder(env, here):
        return True
    limit = env.get(ONLY_INSIDE)
    if not limit:
        return False
    folder = Path(limit).resolve()
    if part_of_repository(folder):
        return folder not in (here, *here.parents)
    # In the folder itself, and anywhere in a repository, the folder's own settings already apply.
    return folder not in here.parents or (folder / ".git").exists()


def inside_target(agent: str, folder: Path, server: str = "atmem") -> tuple[str, Path, tuple[str, ...]] | None:
    """The name and settings file of that second entry, or None when the agent does not need one."""
    kind = host_kind(agent)
    if kind not in _FOLDER_ONLY or (folder / ".git").exists() or part_of_repository(folder):
        return None
    return (inside_name(folder, server), *user_targets(kind)[0])


def inside_name(folder: Path, server: str = "atmem") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-")[:24] or "folder"
    return f"{server}-{slug}-{sha256(str(folder).encode()).hexdigest()[:6]}"


def folder_entries(agent: str, project: str | None, host_config: str | None, entries: dict) -> dict:
    """The entries as this folder's settings need them. Without a folder they stay as they are."""
    if project is None:
        return entries
    folder = project_folder(project)
    marked = {name: {**entry, "env": {**entry["env"], FOLDER: str(folder)}} for name, entry in entries.items()}
    if host_config is None and host_kind(agent) in _FOLDER_ONLY and part_of_repository(folder):
        return {inside_name(folder, name): {**entry, "env": {**entry["env"], ONLY_INSIDE: str(folder)}} for name, entry in marked.items()}
    return marked


def places_of(base: Path, agent: str, home: Path) -> list[Folder | None]:
    """Where this agent uses this workspace on this computer: its folders, and None for every project."""
    folders = [Folder(row["folder"]) for row in _folders(base) if row["home"] == str(home) and _still_there(row)]

    def everywhere(path: Path, container: tuple[str, ...]) -> bool:
        try:
            text = path.read_text(encoding="utf-8")
            document = _loads(text).get("mcp_servers") if path.suffix == ".toml" else json.loads(text).get(container[0])
            return any((entry.get("env") or {}).get("ATMEM_HOME") == str(home) and FOLDER not in entry["env"]
                       for name, entry in document.items() if name.startswith("atmem") and isinstance(entry, dict))
        except (OSError, ValueError, AttributeError):
            return False

    return folders + ([None] if not folders or any(everywhere(*target) for target in user_targets(host_kind(agent))) else [])


def reaches_inside(agent: str, folder: Path) -> bool:
    """Whether the folder's own settings already apply in the folders inside it."""
    return ((folder / ".git").exists() or part_of_repository(folder)) and host_kind(agent) in _FOLDER_ONLY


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
    # Versions before 2.9.4 wrote the same command without the flag in front.
    saved, wanted = without_flags(entry["args"]), without_flags(expected["args"])
    length = 3 if wanted[2:3] == ["mcp"] else 4
    return saved[:length] == wanted[:length] and linked_workspace(entry["env"].get("ATMEM_HOME")) is not None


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
