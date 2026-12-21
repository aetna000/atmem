"""Where each agent keeps its settings, instructions, memory and sessions.

Paths follow the same conventions as ``atmem history connect`` (which writes
these files) and the session-history adapters (which read the sessions), with
the platform and environment passed in so tests can check Windows, macOS and
Linux spellings on any machine. Labels never contain discovered names: the home
folder is ``~``, an environment root is ``$NAME`` and projects are numbered.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath


@dataclass(frozen=True)
class Config:
    path: Path
    label: str
    kind: str                 # json | jsonc | toml | yaml
    servers: tuple[str, ...]  # key path to the server map
    scope: str = "user"       # user | project
    project: str | None = None


@dataclass(frozen=True)
class Files:
    """One file, or every file matching ``pattern`` under a folder (``depth`` levels)."""
    path: Path
    label: str
    pattern: str | None = None
    depth: int = 1
    scope: str = "user"


@dataclass
class Agent:
    key: str
    name: str
    markers: list[Path] = field(default_factory=list)
    binaries: tuple[str, ...] = ()
    configs: list[Config] = field(default_factory=list)
    instructions: list[Files] = field(default_factory=list)
    memory: list[Files] = field(default_factory=list)
    sessions: list[Files] = field(default_factory=list)  # only for agents without a history adapter
    history_host: str | None = None
    runs_commands: bool = True


def _root(env: dict[str, str], name: str, default: Path, label: str, *, windows: bool) -> tuple[Path, str]:
    value = env.get(name)
    if value:
        # Judge the path by the target platform's rules, not the host's
        # ("/cfg" is absolute on Linux even when this code runs on Windows).
        path = PureWindowsPath(value) if windows else PurePosixPath(value)
        if path.is_absolute():
            return Path(value).expanduser() if not windows else Path(value), f"${name}"
    return default, label


def app_root(home: Path, platform: str, env: dict[str, str]) -> tuple[Path, str]:
    """The per-user application data folder for Electron apps (VS Code, Cursor)."""
    if platform == "win32":
        return _root(env, "APPDATA", home / "AppData" / "Roaming", "~/AppData/Roaming", windows=True)
    if platform == "darwin":
        return home / "Library" / "Application Support", "~/Library/Application Support"
    return _root(env, "XDG_CONFIG_HOME", home / ".config", "~/.config", windows=False)


def agents(home: Path, platform: str, env: dict[str, str], projects: list[Path]) -> list[Agent]:
    win = platform == "win32"
    app, app_label = app_root(home, platform, env)

    def env_dir(name: str, folder: str) -> tuple[Path, str]:
        return _root(env, name, home / folder, "~/" + folder, windows=win)

    claude, claude_label = env_dir("CLAUDE_CONFIG_DIR", ".claude")
    codex, codex_label = env_dir("CODEX_HOME", ".codex")
    gemini_base, gemini_base_label = _root(env, "GEMINI_CLI_HOME", home, "~", windows=win)
    gemini, gemini_label = gemini_base / ".gemini", gemini_base_label + "/.gemini"
    copilot, copilot_label = env_dir("COPILOT_HOME", ".copilot")
    openclaw, openclaw_label = env_dir("OPENCLAW_STATE_DIR", ".openclaw")
    hermes, hermes_label = env_dir("HERMES_HOME", ".hermes")
    code_user, code_label = app / "Code" / "User", app_label + "/Code/User"
    claude_json = (claude / ".claude.json", claude_label + "/.claude.json") if env.get("CLAUDE_CONFIG_DIR") \
        else (home / ".claude.json", "~/.claude.json")

    result = [
        Agent("claude", "Claude Code", [claude], ("claude",), history_host="claude",
              configs=[Config(claude_json[0], claude_json[1], "json", ("mcpServers",))],
              instructions=[Files(claude / "CLAUDE.md", claude_label + "/CLAUDE.md"),
                            Files(claude / "rules", claude_label + "/rules", "*.md", 2)],
              memory=[Files(claude / "projects", claude_label + "/projects/*/memory", "*/memory/*.md", 3)]),
        Agent("codex", "Codex", [codex], ("codex",), history_host="codex",
              configs=[Config(codex / "config.toml", codex_label + "/config.toml", "toml", ("mcp_servers",))],
              instructions=[Files(codex / "AGENTS.md", codex_label + "/AGENTS.md"),
                            Files(codex / "AGENTS.override.md", codex_label + "/AGENTS.override.md")],
              memory=[Files(codex / "memories", codex_label + "/memories", "*", 3),
                      Files(codex, codex_label + "/memories_*.sqlite", "memories_*.sqlite", 1)]),
        Agent("gemini", "Gemini CLI", [gemini], ("gemini",), history_host="gemini",
              configs=[Config(gemini / "settings.json", gemini_label + "/settings.json", "jsonc", ("mcpServers",))],
              instructions=[Files(gemini / "GEMINI.md", gemini_label + "/GEMINI.md")],
              memory=[Files(gemini / "GEMINI.md", gemini_label + "/GEMINI.md (save_memory)")]),
        Agent("antigravity", "Antigravity", [gemini / "antigravity", gemini / "antigravity-cli"], ("agy", "antigravity"),
              history_host="antigravity",
              configs=[Config(gemini / "config" / "mcp_config.json", gemini_label + "/config/mcp_config.json", "jsonc",
                              ("mcpServers",)),
                       Config(gemini / "antigravity" / "mcp_config.json", gemini_label + "/antigravity/mcp_config.json",
                              "jsonc", ("mcpServers",))],
              instructions=[Files(gemini / "config" / "rules", gemini_label + "/config/rules", "*.md", 1),
                            Files(gemini / "GEMINI.md", gemini_label + "/GEMINI.md")],
              memory=[Files(gemini / "antigravity" / "knowledge", gemini_label + "/antigravity/knowledge", "*", 3)]),
        Agent("copilot", "GitHub Copilot CLI", [copilot], ("copilot",), history_host="copilot",
              configs=[Config(copilot / "mcp-config.json", copilot_label + "/mcp-config.json", "json", ("mcpServers",))],
              instructions=[Files(copilot / "copilot-instructions.md", copilot_label + "/copilot-instructions.md")]),
        Agent("vscode", "VS Code Copilot Chat", [code_user], ("code", "code-insiders"), history_host="vscode",
              configs=[Config(code_user / "mcp.json", code_label + "/mcp.json", "jsonc", ("servers",))],
              instructions=[Files(code_user / "prompts", code_label + "/prompts", "*.instructions.md", 1)]),
        Agent("cursor", "Cursor", [home / ".cursor", app / "Cursor"], ("cursor", "cursor-agent"), history_host="cursor",
              configs=[Config(home / ".cursor" / "mcp.json", "~/.cursor/mcp.json", "json", ("mcpServers",))],
              instructions=[Files(home / ".cursor" / "rules", "~/.cursor/rules", "*", 1)]),
        Agent("openclaw", "OpenClaw", [openclaw], ("openclaw",),
              configs=[Config(openclaw / "openclaw.json", openclaw_label + "/openclaw.json", "jsonc", ("mcp", "servers")),
                       Config(openclaw / "openclaw.json", openclaw_label + "/openclaw.json", "jsonc", ("mcpServers",))],
              instructions=[Files(openclaw / "workspace" / name, f"{openclaw_label}/workspace/{name}")
                            for name in ("AGENTS.md", "SOUL.md", "USER.md", "IDENTITY.md")],
              memory=[Files(openclaw / "workspace" / "MEMORY.md", openclaw_label + "/workspace/MEMORY.md"),
                      Files(openclaw / "workspace" / "memory", openclaw_label + "/workspace/memory", "*.md", 2),
                      Files(openclaw / "memory", openclaw_label + "/memory", "*.sqlite", 1)],
              sessions=[Files(openclaw / "agents", openclaw_label + "/agents/*/sessions", "*/sessions/*.jsonl", 3)]),
        Agent("hermes", "Hermes", [hermes], ("hermes",),
              configs=[Config(hermes / "config.yaml", hermes_label + "/config.yaml", "yaml", ("mcp_servers",))],
              instructions=[Files(hermes / "SOUL.md", hermes_label + "/SOUL.md")],
              memory=[Files(hermes / "memories", hermes_label + "/memories", "*.md", 1)],
              sessions=[Files(hermes / "sessions", hermes_label + "/sessions", "*", 2)]),
    ]
    by_key = {agent.key: agent for agent in result}
    for agent in result:  # VS Code keeps each named profile beside the default user profile
        if agent.key == "vscode":
            agent.configs.append(Config(code_user / "profiles", code_label + "/profiles/*/mcp.json", "jsonc",
                                        ("servers",), "profile"))
    for number, root in enumerate(projects, 1):
        label = f"project {number}"

        def cfg(key: str, rel: str, kind: str, servers: tuple[str, ...]) -> None:
            by_key[key].configs.append(Config(root / rel, f"{label}/{rel}", kind, servers, "project", label))

        def ins(key: str, rel: str, pattern: str | None = None, depth: int = 1) -> None:
            by_key[key].instructions.append(Files(root / rel, f"{label}/{rel}", pattern, depth, "project"))

        cfg("claude", ".mcp.json", "json", ("mcpServers",))
        cfg("codex", ".codex/config.toml", "toml", ("mcp_servers",))
        cfg("gemini", ".gemini/settings.json", "jsonc", ("mcpServers",))
        cfg("vscode", ".vscode/mcp.json", "jsonc", ("servers",))
        cfg("cursor", ".cursor/mcp.json", "json", ("mcpServers",))
        cfg("copilot", ".github/mcp.json", "json", ("mcpServers",))
        for rel in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md"):
            ins("claude", rel)
        ins("claude", ".claude/rules", "*.md", 2)
        for key in ("codex", "copilot", "cursor", "hermes"):
            ins(key, "AGENTS.md")
        ins("gemini", "GEMINI.md")
        ins("antigravity", "GEMINI.md")
        ins("antigravity", ".agent/rules", "*.md", 1)
        ins("antigravity", ".agents/rules", "*.md", 1)
        for key in ("copilot", "vscode"):
            ins(key, ".github/copilot-instructions.md")
            ins(key, ".github/instructions", "*.instructions.md", 1)
        ins("cursor", ".cursor/rules", "*", 2)
        ins("cursor", ".cursorrules")
        ins("hermes", ".hermes.md")
    return result


# Local stores that do not belong to one agent, relative to the home folder.
def store_candidates(home: Path, platform: str, env: dict[str, str]) -> list[tuple[str, Path, str]]:
    from .catalogue import PROVIDERS

    found = []
    for provider in PROVIDERS:
        for rel in provider.get("stores", ()):
            found.append((provider["name"], home / rel, "~/" + rel))
    data = Path(env["XDG_DATA_HOME"]) if env.get("XDG_DATA_HOME") and platform.startswith("linux") \
        else home / ".local" / "share"
    for name, rel in (("basic-memory", "basic-memory"), ("MCP memory server", "mcp-memory")):
        found.append((name, data / rel, "~/.local/share/" + rel))
    if env.get("MEM0_DIR"):
        found.append(("Mem0", Path(env["MEM0_DIR"]), "$MEM0_DIR"))
    return found
