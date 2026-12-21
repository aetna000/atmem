"""Adapter registry: one module per host, found by host name.

``atmem.history.adapters.<host>`` must define a class whose ``host``
attribute is ``<host>`` and that implements :class:`~.base.Adapter`
(``roots``, ``discover``, ``parse``). Modules are imported only when that host
is used, so a missing optional adapter never breaks the others.
"""

from __future__ import annotations

import importlib
import inspect
from typing import Any, Callable

# File and database hosts, in the order AtMem offers them.
KNOWN_HOSTS = ("claude", "codex", "gemini", "antigravity", "copilot", "vscode", "cursor")
DISPLAY_NAMES = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI", "antigravity": "Antigravity", "copilot": "GitHub Copilot CLI",
                 "vscode": "VS Code Copilot Chat", "cursor": "Cursor", "api": "API"}
# Hosts `atmem history connect` can set up (MCP server, plus a brief hook and a note where the host has them).
CONNECTABLE = ("claude", "codex", "gemini", "antigravity", "copilot", "vscode", "cursor")
# Executables that show a host is installed even before it has written sessions.
BINARIES = {"claude": ("claude",), "codex": ("codex",), "gemini": ("gemini",), "antigravity": ("agy",), "copilot": ("copilot",),
            "vscode": ("code", "code-insiders"), "cursor": ("cursor", "cursor-agent")}

_FACTORIES: dict[str, Callable[[], Any]] = {}


def register_adapter(host: str, factory: Callable[[], Any]) -> None:
    """Register (or replace) the adapter factory for ``host``; used by tests and extensions."""
    _FACTORIES[host] = factory


def unregister_adapter(host: str) -> None:
    _FACTORIES.pop(host, None)


def _is_adapter(value: Any, host: str) -> bool:
    return (inspect.isclass(value) and getattr(value, "host", None) == host
            and all(callable(getattr(value, name, None)) for name in ("roots", "discover", "parse")))


def load_adapter(host: str) -> Any | None:
    """An adapter instance for ``host``, or None when no adapter module exists."""
    if host in _FACTORIES:
        return _FACTORIES[host]()
    if not host.isidentifier() or host in {"base", "api"} or host.startswith("_"):
        return None
    try:
        module = importlib.import_module(f"{__name__}.{host}")
    except ModuleNotFoundError as error:
        if error.name == f"{__name__}.{host}":
            return None
        raise
    factory = getattr(module, "adapter", None)
    if callable(factory) and not inspect.isclass(factory):
        return factory()
    for value in vars(module).values():
        if _is_adapter(value, host):
            return value()
    return None


def available_hosts() -> list[str]:
    """Hosts with an importable adapter (registered ones included)."""
    hosts = [host for host in KNOWN_HOSTS if host in _FACTORIES or _module_exists(host)]
    hosts += [host for host in _FACTORIES if host not in hosts]
    return hosts


def _module_exists(host: str) -> bool:
    from importlib.util import find_spec

    try:
        return find_spec(f"{__name__}.{host}") is not None
    except (ImportError, ValueError):
        return False
