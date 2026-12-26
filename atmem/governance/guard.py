"""Explicitly activated remote policy checks for a locally running MCP host."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .client import connection_path, load_connection


READ_ONLY = "the owner lets this agent read memory, not change it"


class GovernanceGuard:
    def __init__(self, path: Path, *, ttl_seconds: float = 300):
        self.path = path
        self.ttl = ttl_seconds
        self.expires = 0.0
        self.fetched = 0  # wall clock, ms
        self.policy: dict[str, Any] = {}
        self.binding: dict[str, Any] = {}

    @classmethod
    def configured(cls):
        path = connection_path()
        if not path.exists():
            return None
        _, binding = load_connection(path)
        return cls(path) if binding.get("enforce") else None

    def check(self, scope: str, *, provider: str = "atmem", tool: str | None = None) -> int:
        """The byte budget for this call, or why it is refused. `tool` is the memory tool being called."""
        # A key renews on atmem.ai while it is used, so the end date saved at sign-in may be out of date.
        # Once that date has passed, only an answer fetched after it counts.
        end = self.binding.get("expiresAt")
        if time.monotonic() >= self.expires or (type(end) is int and self.fetched < end <= int(time.time() * 1000)):
            client, binding = load_connection(self.path)
            if not binding.get("enforce"):
                raise PermissionError("governance activation changed; restart the MCP server")
            policy = client.policy(binding)
            for key in ("allowedAgentIds", "sharedScopes", "blockedScopes", "providerKinds"):
                if not isinstance(policy.get(key), list) or any(not isinstance(value, str) for value in policy[key]):
                    raise ValueError("invalid governance policy")
            read_only = policy.get("readOnlyAgentIds", [])
            if not isinstance(read_only, list) or any(not isinstance(value, str) for value in read_only):
                raise ValueError("invalid governance policy")
            budget = policy.get("maxContextBytes")
            if type(budget) is not int or not 256 <= budget <= 65536:
                raise ValueError("invalid governance context budget")
            self.binding, self.policy = binding, policy
            self.expires = time.monotonic() + self.ttl
            self.fetched = int(time.time() * 1000)
        if self.binding["agentId"] not in self.policy["allowedAgentIds"]:
            raise PermissionError("agent is not allowed by governance policy")
        if scope in self.policy["blockedScopes"] or scope not in self.policy["sharedScopes"]:
            raise PermissionError("memory scope is not allowed by governance policy")
        if provider not in self.policy["providerKinds"]:
            raise PermissionError("provider is not allowed by governance policy")
        if tool is not None and self.binding["agentId"] in self.policy.get("readOnlyAgentIds", []):
            from atmem.local_connect import changes_memory

            if changes_memory(tool):
                raise PermissionError(READ_ONLY)
        return self.policy["maxContextBytes"]
