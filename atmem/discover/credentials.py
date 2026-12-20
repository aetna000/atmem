"""Compare literal credentials without retaining a value or exporting a fingerprint.

Ported from ``atmem scan``. Values are only compared with each other through
an HMAC under a key that lives in memory for one run.
"""
from __future__ import annotations

import base64
import hmac
import os
import re
from typing import Any, Iterator
from urllib.parse import parse_qsl, unquote, urlsplit

SECRET_NAME = re.compile(r"(?:^|[_-])(?:api[_-]?key|key|token|password|secret|authorization|auth)$", re.I)

# Env reference spellings each agent documents for its MCP settings.
_REFERENCE = {
    "claude": r"\$\{([A-Za-z_]\w*)\}",
    "cursor": r"\$\{env:([A-Za-z_]\w*)\}",
    "vscode": r"\$\{env:([A-Za-z_]\w*)\}",
    "gemini": r"\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)",
    "antigravity": r"\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)",
    "copilot": r"\$\{([A-Za-z_]\w*)\}",
    "hermes": r"\$\{([A-Za-z_]\w*)\}",
    "openclaw": r"\$\{([A-Za-z_]\w*)\}",
}


def mapping(obj: Any) -> dict[str, Any]:
    return obj if isinstance(obj, dict) else {}


def strings(obj: Any) -> list[str]:
    return obj if isinstance(obj, list) and all(isinstance(x, str) for x in obj) else []


def literal(value: Any, agent: str, env: dict[str, str]) -> str | None:
    """Resolve only a whole documented environment reference; never evaluate text."""
    if not isinstance(value, str):
        return None
    pattern = _REFERENCE.get(agent)
    match = re.fullmatch(pattern, value) if pattern else None
    if match:
        return env.get(match[match.lastindex])
    return value


def authorization_value(value: Any, agent: str, env: dict[str, str]) -> str | None:
    value = literal(value, agent, env)
    if not isinstance(value, str) or len(value) > 8192:
        return None
    match = re.fullmatch(r"([A-Za-z][A-Za-z0-9.+_-]*)[ \t]+(\S+)", value.strip())
    if not match:
        return value
    scheme, payload = match.groups()
    payload = literal(payload, agent, env)
    if scheme.lower() != "basic" or payload is None:
        return payload
    try:
        decoded = base64.b64decode(payload, validate=True)
        _, separator, password = decoded.partition(b":")
        return password.decode("utf-8") if separator else None
    except ValueError:
        return None


def credential_values(entry: dict[str, Any], agent: str, env: dict[str, str]) -> Iterator[str | None]:
    for name, value in mapping(entry.get("env")).items():
        if SECRET_NAME.search(name):
            yield literal(value, agent, env)
    header_field = "http_headers" if agent == "codex" else "headers"
    for name, value in mapping(entry.get(header_field)).items():
        if SECRET_NAME.search(name) and isinstance(value, str):
            yield authorization_value(value, agent, env)
    if agent == "codex":
        names = [entry.get("bearer_token_env_var")]
        for header, variable in mapping(entry.get("env_http_headers")).items():
            if SECRET_NAME.search(header) and isinstance(variable, str):
                yield authorization_value(env.get(variable), agent, env)
        names.extend(key for key in strings(entry.get("env_vars")) if SECRET_NAME.search(key))
        for name in names:
            if isinstance(name, str):
                yield env.get(name)
        yield mapping(entry.get("oauth")).get("client_secret")
    for field in ("url", "httpUrl", "serverUrl"):
        value = entry.get(field)
        if isinstance(value, str):
            try:
                url = urlsplit(value)
                if url.password:
                    yield unquote(url.password)
                for key, item in parse_qsl(url.query, max_num_fields=128):
                    if SECRET_NAME.search(key):
                        yield authorization_value(item, agent, env)
            except ValueError:
                continue
    args = strings(entry.get("args"))
    for i, arg in enumerate(args):
        key, separator, value = arg.partition("=")
        if not separator:
            value = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("-") else ""
        if key in ("--header", "-H"):
            header, colon, payload = value.partition(":")
            if colon and SECRET_NAME.search(header.strip()):
                yield authorization_value(payload.strip(), agent, env)
        elif key.startswith("--") and SECRET_NAME.search(key):
            yield authorization_value(value, agent, env)


def usable(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip() or len(value) > 8192:
        return False
    return "$" not in value and not value.startswith(("%", "<", "{{"))


def has_credential(entry: dict[str, Any], agent: str, env: dict[str, str]) -> bool:
    """A key is configured: a literal value, or a reference the environment fills."""
    try:
        if any(usable(v) for v in credential_values(entry, agent, env)):
            return True
    except ValueError:
        return False
    names = [*mapping(entry.get("env")), *mapping(entry.get("headers")), *mapping(entry.get("http_headers"))]
    return any(SECRET_NAME.search(name) for name in names) or bool(entry.get("bearer_token_env_var"))


class SharedKeys:
    def __init__(self) -> None:
        self.key = os.urandom(32)
        self.uses: dict[bytes, list[int]] = {}

    def compare(self, connection_id: int, entry: dict[str, Any], agent: str, env: dict[str, str]) -> None:
        digests = set()
        try:
            values = list(credential_values(entry, agent, env))
        except ValueError:
            return
        for value in values:
            if usable(value):
                digests.add(hmac.digest(self.key, value.encode("utf-8"), "sha256"))
        for digest in digests:
            self.uses.setdefault(digest, []).append(connection_id)

    def groups(self) -> list[list[int]]:
        return sorted(group for group in self.uses.values() if len(group) > 1)
