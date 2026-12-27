"""Scoped governance client; all model and memory processing stays local."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import atmem.private_paths as _private_paths
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from atmem.home.layout import compatible_home_path
from atmem.private_paths import private_path, protect_private_path


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def connection_path() -> Path:
    return compatible_home_path("config/governance/connection.json", "governance/connection.json")


def endpoint(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("governance endpoint must be HTTPS without credentials, query or fragment")
    return value.rstrip("/")


KEY_ENDED = ("atmem.ai no longer accepts this agent's key: it was revoked, or it expired because it was not used. "
             "Its memories are still on this computer, but this agent cannot use them until it has a new key. "
             "To fix it: open https://atmem.ai/account/#agents, choose Replace key next to this agent, run the commands it "
             "shows on this computer, then restart this agent.")



def ended_keys() -> list[str]:
    """The agents on this computer whose key atmem.ai no longer accepts. Silent about any it cannot reach."""
    from concurrent.futures import ThreadPoolExecutor
    from atmem.show import agent_homes, main_home

    def ended(home: Path) -> str | None:
        try:
            client, binding = load_connection(home / "config" / "governance" / "connection.json")
            client.request("/v1/identity", timeout=4)
        except Exception as error:
            return str(binding.get("agentId")) if getattr(error, "status", None) == 401 else None
        return None

    homes = [home for home in [main_home(), *agent_homes()] if (home / "config" / "governance" / "connection.json").is_file()]
    if not homes:
        return []
    with ThreadPoolExecutor(8) as pool:
        return sorted({name for name in pool.map(ended, homes) if name})


class GovernanceClient:
    def __init__(self, api_base: str, token: str):
        self.api_base = endpoint(api_base)
        if not token.startswith("atm_") or len(token) > 256 or any(c.isspace() for c in token):
            raise ValueError("enter a scoped AtMem API key")
        self.token = token

    def request(self, path: str, *, method: str = "GET", body: dict | None = None, timeout: float = 15, headers: dict | None = None):
        request = Request(self.api_base + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": "Bearer " + self.token, "Accept": "application/json", "Content-Type": "application/json", **(headers or {})})
        try:
            with build_opener(NoRedirect).open(request, timeout=timeout) as response:
                raw = response.read(262145)
        except HTTPError as error:
            from re import fullmatch
            code='governance_request_failed'
            try:
                details=json.loads(error.read(4097));candidate=details.get('error','')
                if isinstance(candidate,str) and fullmatch(r'[a-z][a-z0-9_]{0,95}',candidate):code=candidate
            except (ValueError,OSError,AttributeError):pass
            if error.code==401:
                failure=PermissionError("atmem.ai does not accept this key: it was revoked, it expired, or it was not copied in full. To get a new one, choose Replace key next to this agent at https://atmem.ai/account/#agents and run the commands it shows. Your memories are kept")
            elif error.code==403:
                failure=PermissionError("governance access denied; verify key expiry, scopes and delegated permissions")
            elif error.code==409:
                failure=RuntimeError("governance configuration conflict; inspect current policy or key and retry")
            elif error.code==402:
                failure=PermissionError("a subscription decision requires the account owner")
            elif error.code==429:
                failure=RuntimeError("governance allowance reached; wait for reset or ask the owner to change the subscription")
            else:
                failure=RuntimeError("governance service could not complete the request")
            if code=='workspace_limit' and path=='/v1/workspaces' and method=='POST':
                try:
                    import re
                    rows=self.request('/v1/workspaces')
                    available=[]
                    for row in rows[:50] if isinstance(rows,list) else []:
                        if not isinstance(row,dict) or not re.fullmatch(r'[a-f0-9]{32}',str(row.get('id',''))):continue
                        name=re.sub(r'atm_[a-f0-9]{32}\.[A-Za-z0-9_-]{43}','[redacted]',str(row.get('name','Project')).replace(self.token,'[redacted]'))[:100]
                        available.append({'id':row['id'],'name':name})
                    failure.available_workspaces=available
                    if available:
                        labels='; '.join(json.dumps(row['name'])+' (--workspace '+row['id']+')' for row in available[:10])
                        failure=RuntimeError('Workspace limit reached. Reuse an existing project: '+labels)
                        failure.available_workspaces=available
                except (OSError,ValueError,RuntimeError,TypeError):pass
            failure.code=code
            failure.status=error.code
            raise failure from None
        if len(raw) > 262144:
            raise ValueError("governance response exceeds 256 KiB")
        value = json.loads(raw)
        if value.get("format") != "atmem-governance-v1" or not isinstance(value.get("result"), (dict,list)):
            raise ValueError("unsupported governance response")
        return value["result"]

    def identity(self) -> dict:
        value = self.request("/v1/identity")
        if not isinstance(value,dict) or value.get("kind") != "agent" or not value.get("agentId") or not value.get("workspaceId"):
            raise ValueError("a scoped agent API key is required")
        # Never use a server-supplied identifier as an arbitrary path component.
        from re import fullmatch
        if not fullmatch(r"[a-f0-9]{32}", value["workspaceId"]):
            raise ValueError("invalid workspace binding")
        return value

    def policy(self, identity: dict) -> dict:
        # Says this version stops saves by an agent that may only read. Without it atmem.ai refuses such an agent.
        return self.request("/v1/workspaces/" + identity["workspaceId"] + "/policy", headers={"X-AtMem-Supports": "read-only"})


def save_connection(client: GovernanceClient, identity: dict, path: Path | None = None, *, enforce: bool = False, registration: dict | None = None) -> dict:
    target = path or connection_path()
    if target.is_symlink():
        raise ValueError("governance connection cannot be a symlink")
    if target.parent.is_symlink():
        raise ValueError("governance credential directory cannot be a symlink")
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    protect_private_path(target.parent)
    value = {"format": "atmem-governance-connection-v1", "api_base": client.api_base,
             "api_key": client.token, "enforce": enforce, "agent_id": identity["agentId"], "workspace_id": identity["workspaceId"], "expires_at": identity.get("expiresAt")}
    if registration is not None:
        value["registration"] = registration
    fd, name = _private_paths.mkstemp(prefix=".connection-", dir=target.parent)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        protect_private_path(Path(name))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
    return {key: value[key] for key in ("format", "api_base", "agent_id", "workspace_id")}


def load_connection(path: Path | None = None) -> tuple[GovernanceClient, dict]:
    target = path or connection_path()
    if target.is_symlink() or not target.is_file():
        raise ValueError("no governance login; run atmem login")
    if not private_path(target):
        raise ValueError("governance credential permissions must be owner-only")
    if hasattr(os, "getuid") and target.stat().st_uid != os.getuid():
        raise ValueError("governance credential must belong to the current OS user")
    value = json.loads(target.read_text())
    if value.get("format") != "atmem-governance-connection-v1":
        raise ValueError("unsupported governance connection")
    client = GovernanceClient(value["api_base"], value["api_key"])
    return client, {"agentId": value["agent_id"], "workspaceId": value["workspace_id"], "enforce": value.get("enforce", False), "expiresAt": value.get("expires_at")}
