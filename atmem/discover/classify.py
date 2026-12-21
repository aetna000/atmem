"""Identify which provider an MCP server entry is, and where its data goes.

Only the settings are used. Nothing is started or contacted.
"""
from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

from .catalogue import PROVIDERS
from .credentials import mapping, strings

LAUNCHERS = {"npx", "uvx", "bunx", "pnpx", "pipx", "uv", "pnpm", "yarn", "docker", "podman", "deno"}
SKIP_WORDS = {"run", "dlx", "exec", "tool", "x", "--from"}
LOOPBACK = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal"}
TOOL_FIELDS = {"codex": ("enabled_tools", "disabled_tools"), "gemini": ("includeTools", "excludeTools"),
               "antigravity": ("includeTools", "excludeTools"), "copilot": ("tools", None)}


def _base(command: str) -> str:
    name = re.split(r"[/\\]", command)[-1].lower()
    for suffix in (".exe", ".cmd", ".bat", ".ps1"):
        name = name.removesuffix(suffix)
    return name


def _strip_version(package: str) -> str:
    if package.startswith("@"):
        scope, _, rest = package[1:].partition("/")
        return "@" + scope + "/" + rest.split("@", 1)[0] if rest else package
    package = package.split("@", 1)[0]
    package = re.split(r"==|>=|<=|~=|\[", package, maxsplit=1)[0]
    if "/" in package and ":" in package.rsplit("/", 1)[-1]:  # docker image:tag
        package = package.rsplit(":", 1)[0]
    elif ":" in package and "/" not in package:
        package = package.split(":", 1)[0]
    return package.lower()


def _operands(args: list[str]) -> list[str]:
    out, skip_next = [], False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg in ("--from", "--with", "-p", "--package", "-e", "--env", "-v", "--volume", "--name", "--python"):
            skip_next = True
            continue
        if arg.startswith("-") or arg.lower() in SKIP_WORDS:
            continue
        out.append(arg)
    return out


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() in LOOPBACK or host.lower().endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _is_lan(host: str | None) -> bool:
    try:
        return bool(host) and ipaddress.ip_address(host).is_private
    except ValueError:
        return bool(host) and host.lower().endswith((".local", ".lan", ".internal", ".home.arpa"))


def _url_host(value: Any) -> tuple[str | None, str | None]:
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        return None, None
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https", "ws", "wss") or not parsed.hostname:
            return None, None
        return parsed.scheme, parsed.hostname.lower()
    except ValueError:
        return None, None


def _host_matches(host: str, suffixes: tuple[str, ...]) -> bool:
    return any(host == s or host.endswith("." + s) for s in suffixes)


def match_provider(name: str, *, package: str | None, executable: str | None, module: str | None,
                   host: str | None) -> tuple[dict | None, str | None]:
    """The catalogue entry and the evidence used, strongest first."""
    for provider in PROVIDERS:
        if package and package in provider.get("packages", ()):
            return provider, "package"
        if executable and executable in provider.get("executables", ()):
            return provider, "program"
        if module and module in provider.get("modules", ()):
            return provider, "python module"
        if host and _host_matches(host, provider.get("hosts", ())):
            return provider, "host"
    words = " ".join(filter(None, (name.lower(), package or "", module or "", host or "")))
    for provider in PROVIDERS:
        if any(hint in words for hint in provider.get("hints", ())):
            return provider, "name"
    return None, None


def classify(name: str, entry: dict[str, Any], agent: str, env: dict[str, str]) -> dict[str, Any]:
    command = entry.get("command")
    args = strings(entry.get("args"))
    if isinstance(command, list) and command and all(isinstance(x, str) for x in command):
        command, args = command[0], [*command[1:], *args]
    url = next((entry.get(k) for k in ("url", "httpUrl", "serverUrl", "endpoint") if isinstance(entry.get(k), str)), None)
    executable = package = module = host = None
    transport, location = "unknown", "unknown"
    scheme = None
    if url and not command:
        scheme, host = _url_host(url)
        transport = ("local service" if _is_loopback(host) else "local network" if _is_lan(host)
                     else "remote" if host else "unknown")
    elif isinstance(command, str) and command:
        transport = "local command"
        executable = _base(command)
        operands = _operands(args)
        if executable in LAUNCHERS:
            package = _strip_version(operands[0]) if operands else None
            if executable in ("uv",) and operands[:1] == ["tool"]:
                package = _strip_version(operands[1]) if len(operands) > 1 else None
        elif re.fullmatch(r"python[\d.]*|py", executable):
            if "-m" in args and args.index("-m") + 1 < len(args):
                module = args[args.index("-m") + 1].lower()
        for arg in args:  # mcp-remote, mcp-proxy and supergateway bridge to a URL
            arg_scheme, arg_host = _url_host(arg)
            if arg_host:
                scheme, host = arg_scheme, arg_host
                if not _is_loopback(arg_host):
                    transport = "local network" if _is_lan(arg_host) else "remote (through a local bridge)"
                break
    provider, evidence = match_provider(name, package=package, executable=executable, module=module, host=host)
    env_names = set(mapping(entry.get("env")))
    if transport.startswith("remote") or transport == "local network":
        location = "leaves this machine"
    elif transport == "local command":
        cloud = set(provider.get("cloud_env", ())) if provider else set()
        hosted_only = bool(provider and provider.get("hosts") and not provider.get("stores")
                           and provider["name"] != "AtMem" and provider["kind"] != "vector store")
        location = "leaves this machine" if (cloud & env_names or hosted_only) else "local"
    elif transport == "local service":
        location = "local"
    gateway = bool(provider and provider["name"] == "AtMem" and "gateway" in args)
    disabled = entry.get("disabled") is True or entry.get("enabled") is False
    include_field, exclude_field = TOOL_FIELDS.get(agent, (None, None))
    allow = strings(entry.get(include_field)) if include_field else []
    limited = bool(allow) and allow != ["*"]
    if agent == "copilot" and allow == ["*"]:
        limited = False
    if provider and provider["name"] == "AtMem" and ("--tool-set" in args or "--tools" in args):
        limited = True
    identity = None
    if provider and provider["name"] == "AtMem":
        identity = "own identity" if ("ATMEM_AGENT_ID" in env_names or "--agent" in args or "--agent-id" in args) \
            else "reported name only"
    store = None
    if provider and provider["name"] == "AtMem":
        values = mapping(entry.get("env"))
        for flag in ("--db", "--home", "--path"):
            if flag in args and args.index(flag) + 1 < len(args):
                store = f"{flag}:{args[args.index(flag) + 1]}"
        for key in ("ATMEM_DB", "ATMEM_HOME"):
            if isinstance(values.get(key), str) and store is None:
                store = f"{key}:{values[key]}"
        store = store or "default"
    return {
        "provider": provider["name"] if provider else None,
        "kind": provider["kind"] if provider else "other",
        "evidence": evidence,
        "transport": transport,
        "location": location,
        "host": host if location == "leaves this machine" else None,
        "program": package or module or executable,
        "status": "off" if disabled else "on",
        "tools_limited": limited,
        "gateway": gateway,
        "identity": identity,
        "store_key": store,
    }
