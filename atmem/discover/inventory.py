"""Level 1: which agents are here, what memory each has, and where it is stored."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
from typing import Any

from . import walk
from .catalogue import BUILTIN_PLUGIN, BY_NAME, KEY_VARIABLES, NATIVE_MEMORY, PLUGIN_PROVIDERS
from .classify import classify
from .credentials import SharedKeys, has_credential, mapping
from .files import Reader, Skipped
from .formats import parse
from .locations import Agent, Config, agents as agent_specs, store_candidates
from .public_names import HIDDEN, PublicNames

LIMITS = (
    "Cloud agents, other computers and memories kept inside a provider's own service are not visible here.",
    "Settings cannot show what a key allows or whether a connection works.",
    "MCP servers added by Claude Code plugins, and Cursor's and VS Code's own memories, are not read.",
)


def _session_stats(host: str) -> dict[str, Any] | None:
    from atmem.history.adapters import load_adapter

    adapter = load_adapter(host)
    if adapter is None:
        return None
    stats = walk.empty()
    try:
        for path in adapter.discover():
            try:
                info = os.stat(path)
            except OSError:
                continue
            walk.add(stats, info.st_size, info.st_mtime)
            if stats["files"] >= 200_000:
                stats["truncated"] = True
                break
    except OSError:
        pass
    return walk.finish(stats)


def _binary(names: tuple[str, ...], env: dict[str, str]) -> bool:
    search = env.get("PATH")
    if not search:
        return False
    return any(shutil.which(name, path=search) for name in names)


def _dig(doc: Any, keys: tuple[str, ...]) -> Any:
    for key in keys:
        doc = mapping(doc).get(key)
    return doc


class Inventory:
    def __init__(self, home: Path, platform: str, env: dict[str, str], projects: list[Path]) -> None:
        self.home, self.platform, self.env = home, platform, env
        self.projects = list(dict.fromkeys(Path(os.path.abspath(p)) for p in projects))[:8]
        self.reader = Reader(home, env)
        self.names = PublicNames()
        self.keys = SharedKeys()
        self.connections: list[dict[str, Any]] = []
        self.skipped: list[dict[str, str]] = []
        self.docs: dict[Path, Any] = {}
        self.raw_names: dict[int, str] = {}  # for matching tool calls; never reported

    # ------------------------------------------------------------ helpers
    def issue(self, label: str, reason: str) -> None:
        problem = {"file": label, "reason": reason}
        if problem not in self.skipped:
            self.skipped.append(problem)

    def load(self, config: Config) -> Any:
        if config.path in self.docs:
            return self.docs[config.path]
        doc = None
        try:
            text = self.reader.read(config.path)
            doc = parse(config.kind, text) if text.strip() else {}
            self.names.inspect(doc, "", self.env)
        except FileNotFoundError:
            doc = None
        except Skipped as error:
            self.issue(config.label, str(error))
        except (OSError, ValueError):
            self.issue(config.label, "could not read")
        self.docs[config.path] = doc
        return doc

    def claude_plugin_servers(self, spec: Agent, claude: Path) -> bool:
        """MCP servers added by enabled Claude Code plugins (``enabledPlugins`` in settings.json).

        A plugin declares servers in ``.mcp.json`` or in ``.claude-plugin/plugin.json``
        (``mcpServers``) inside its folder under ``plugins/marketplaces`` or
        ``plugins/cache``. Read-only; at most 64 plugins, folder depth 4.
        """
        settings = self.load(Config(claude / "settings.json", "Claude Code settings.json", "json", ()))
        enabled = [name for name, on in mapping(mapping(settings).get("enabledPlugins")).items() if on is True][:64]
        if not enabled:
            return False
        roots = [claude / "plugins" / "marketplaces", claude / "plugins" / "cache"]
        found = False
        for plugin in enabled:
            name, _, market = str(plugin).partition("@")
            for folder in self._plugin_folders(roots, market, name):
                label = f"Claude Code plugin {name}"
                for path, servers in ((folder / ".mcp.json", ("mcpServers",)),
                                      (folder / ".claude-plugin" / "plugin.json", ("mcpServers",))):
                    doc = self.load(Config(path, label, "json", servers))
                    if doc is None:
                        continue
                    found = True
                    block = _dig(doc, servers)
                    if block is None and path.name == ".mcp.json" and isinstance(doc, dict):
                        block = doc  # a bare server map
                    if isinstance(block, dict):
                        self.add_servers(spec, Config(path, label, "json", servers), block, "plugin", None)
                break  # the first matching folder is the installed plugin
        return found

    @staticmethod
    def _plugin_folders(roots: list[Path], market: str, name: str) -> list[Path]:
        hits: list[Path] = []
        for root in roots:
            base = root / market if market else root
            stack = [(base, 0)]
            while stack and len(hits) < 4:
                folder, depth = stack.pop()
                try:
                    entries = list(os.scandir(folder))
                except OSError:
                    continue
                named = folder.name == name or folder.parent.name == name  # cache/<market>/<plugin>/<version>/
                if named and any(e.name in {".mcp.json", ".claude-plugin"} for e in entries):
                    hits.append(folder)
                    continue
                if depth < 4:
                    stack.extend((Path(e.path), depth + 1) for e in entries[:512]
                                 if e.is_dir(follow_symlinks=False) and not e.name.startswith(".git"))
        return hits

    def add_servers(self, agent: Agent, config: Config, servers: Any, scope: str, project: str | None) -> None:
        if servers is None:
            return
        if not isinstance(servers, dict) or len(servers) > 256:
            self.issue(config.label, "server list not understood")
            return
        for ordinal, (name, entry) in enumerate(servers.items(), 1):
            if not isinstance(entry, dict) or len(self.connections) >= 1024:
                continue
            index = len(self.connections) + 1
            try:
                row = classify(str(name), entry, agent.key, self.env)
            except (ValueError, TypeError, OverflowError):
                self.issue(config.label, "server entry not understood")
                continue
            self.keys.compare(index, entry, agent.key, self.env)
            self.raw_names[index] = str(name)
            row.update(id=index, agent=agent.key, name=str(name), scope=scope, project=project,
                       file=config.label, entry=ordinal, label="configured",
                       has_key=has_credential(entry, agent.key, self.env))
            self.connections.append(row)

    # ------------------------------------------------------------- agents
    def agent(self, spec: Agent) -> dict[str, Any] | None:
        folder = any(os.path.isdir(m) for m in spec.markers)
        binary = _binary(spec.binaries, self.env)
        sessions = _session_stats(spec.history_host) if spec.history_host else \
            walk.merge([walk.files(f.path, f.pattern, f.depth) for f in spec.sessions])
        configs_found = False
        start = len(self.connections)
        plugins: list[dict[str, Any]] = []
        for config in spec.configs:
            if config.scope == "profile":
                try:
                    profiles = sorted(p for p in os.listdir(config.path) if os.path.isdir(config.path / p))[:32]
                except OSError:
                    profiles = []
                for number, profile in enumerate(profiles, 1):
                    child = Config(config.path / profile / "mcp.json",
                                   config.label.replace("*", f"profile {number}"), config.kind, config.servers, "profile")
                    doc = self.load(child)
                    if doc is not None:
                        configs_found = True
                        self.add_servers(spec, child, _dig(doc, child.servers), "profile", None)
                continue
            doc = self.load(config)
            if doc is None:
                continue
            configs_found = True
            self.add_servers(spec, config, _dig(doc, config.servers), config.scope, config.project)
            if spec.key == "claude" and config.scope == "user":
                for number, (_, settings) in enumerate(sorted(mapping(doc.get("projects")).items()), 1):
                    self.add_servers(spec, config, mapping(settings).get("mcpServers"), "local",
                                     f"Claude project {number}")
            if spec.key == "openclaw" and config.servers == ("mcp", "servers"):
                slot = _dig(doc, ("plugins", "slots", "memory"))
                if isinstance(slot, str):
                    plugins.append(self.plugin(spec, slot, config.label))
            if spec.key == "hermes":
                provider = _dig(doc, ("memory", "provider"))
                if isinstance(provider, str):
                    plugins.append(self.plugin(spec, provider, config.label))
        if spec.key == "claude" and spec.markers:
            configs_found = self.claude_plugin_servers(spec, spec.markers[0]) or configs_found
        own = self.connections[start:]
        instructions = []
        for item in spec.instructions:
            stats = walk.files(item.path, item.pattern, item.depth)
            if stats["files"]:
                instructions.append({"where": item.label, "scope": item.scope, "label": "observed", **stats})
        memory = []
        for item in spec.memory:
            stats = walk.files(item.path, item.pattern, item.depth)
            if stats["files"]:
                memory.append({"kind": NATIVE_MEMORY.get(spec.key, "memory files"), "where": item.label,
                               "label": "observed", **stats})
        has_sessions = bool(sessions and sessions["files"])
        if not (folder or binary or configs_found or has_sessions or instructions):
            return None
        evidence = "observed" if (has_sessions or memory) else "configured" if (configs_found or folder) else "unknown"
        return {"key": spec.key, "name": spec.name, "label": evidence,
                "installed": {"folder": folder, "program_on_path": binary},
                "sessions": {**(sessions or walk.finish(walk.empty())),
                             "label": "unknown" if sessions is None else "observed"},
                "instructions": instructions, "native_memory": memory, "plugins": [p for p in plugins if p],
                "connections": [c["id"] for c in own], "history_host": spec.history_host,
                "runs_commands": spec.runs_commands}

    def plugin(self, spec: Agent, value: str, label: str) -> dict[str, Any]:
        key = value.strip().lower()
        if key in BUILTIN_PLUGIN:
            return {"provider": NATIVE_MEMORY.get(spec.key, "built-in memory"), "kind": "memory", "builtin": True,
                    "file": label, "label": "configured", "location": "local"}
        name = PLUGIN_PROVIDERS.get(key)
        provider = BY_NAME.get(name or "")
        shown = name or self.names.show(value)
        location = "local" if name in (None, "AtMem", "LanceDB") else "unknown"
        return {"provider": shown, "kind": provider["kind"] if provider else "memory", "builtin": False,
                "file": label, "label": "configured", "location": location}

    # ------------------------------------------------------------- stores
    def stores(self) -> list[dict[str, Any]]:
        rows = []
        seen: set[str] = set()
        for name, path, label in store_candidates(self.home, self.platform, self.env):
            key = os.path.normcase(os.path.abspath(path))
            if key in seen or not os.path.isdir(path):
                continue
            seen.add(key)
            stats = walk.files(path, "*", 4)
            rows.append({"provider": name, "where": label, "kind": BY_NAME.get(name, {}).get("kind", "memory"),
                         "location": "local", "label": "observed", **stats})
        return rows

    # -------------------------------------------------------------- run
    def run(self) -> dict[str, Any]:
        specs = agent_specs(self.home, self.platform, self.env, self.projects)
        found = [row for row in (self.agent(spec) for spec in specs) if row]
        stores = self.stores()
        groups = self.keys.groups()
        by_id = {c["id"]: c for c in self.connections}
        for group in groups:
            for index in group:
                peers = sorted({by_id[i]["agent"] for i in group if i != index})
                by_id[index]["shared_key_with"] = peers
        for row in self.connections:
            row["name"] = self.names.show(row["name"])
            if row["host"]:
                row["host"] = self.names.show(row["host"])
            if row["program"]:
                row["program"] = self.names.show(row["program"])
            row.setdefault("shared_key_with", [])
        stores_seen: dict[str, str] = {}
        for row in self.connections:  # configured AtMem store paths become numbered labels
            raw = row.pop("store_key", None)
            if raw is None:
                row["store"] = None
                continue
            if raw == "default":
                row["store"] = "default AtMem store"
                continue
            stores_seen.setdefault(raw, f"AtMem store {len(stores_seen) + 2}")
            row["store"] = stores_seen[raw]
        folders = {f"project {i}": f"project {i} ({self.names.show(p.name)})" for i, p in enumerate(self.projects, 1)}
        key_names = sorted(name for name in KEY_VARIABLES if self.env.get(name))
        return {
            "agents": found, "connections": self.connections, "shared_key_groups": groups, "stores": stores,
            "projects": [folders[f"project {i}"] for i in range(1, len(self.projects) + 1)],
            "environment_keys": [{"variable": name, "provider": KEY_VARIABLES[name], "label": "configured"}
                                 for name in key_names],
            "skipped": self.skipped, "limitations": list(LIMITS), "files_read": len(self.reader.read_paths),
            "read_paths": list(self.reader.read_paths),
            "names_hidden": any(c["name"] == HIDDEN for c in self.connections),
        }


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
