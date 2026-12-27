"""One-time setup codes: connect an agent without anyone copying a key.

atmem.ai shows a command with a code that works once, for an hour. This computer makes its own key and
sends it with the code; atmem.ai then lists that key as the owner's. The key is never shown or typed.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
import secrets

from .client import GovernanceClient

_CODE = re.compile(r"[a-z2-7]{26}")
_PROBLEMS = {
    "setup_code_invalid": "this code has expired, or it was not copied in full",
    "setup_code_used": "this code was already used on another computer",
    "account_not_registered": "the account this code belongs to is closed",
    "key_limit": "this workspace has as many keys as it can hold. Revoke one you no longer use under Agents and keys",
}


def _saved(code: str, base: Path) -> Path:
    return base / "config" / "setup-codes" / (sha256(code.encode()).hexdigest()[:32] + ".json")


def redeem(code: str, *, api_base: str, base: Path) -> str:
    """This computer's own setup key for ``code``. Running the same command again after a problem uses the same key."""
    from atmem.local_api import write_private

    code = code.strip().lower()
    if not _CODE.fullmatch(code):
        raise ValueError("that is not a complete setup code. Copy the whole command from https://atmem.ai/account/ again")
    path = _saved(code, base)
    try:
        token = json.loads(path.read_text(encoding="utf-8"))["api_key"]
    except (OSError, ValueError, KeyError, TypeError):
        token = f"atm_{secrets.token_hex(16)}.{secrets.token_urlsafe(32)}"
        # Before the request, so that an answer lost on the way does not lose the key with it.
        write_private(path, json.dumps({"format": "atmem-setup-code-v1", "api_key": token}).encode())
    try:
        GovernanceClient(api_base, token).request("/v1/setup-codes/claim", method="POST", body={"code": code})
    except (OSError, RuntimeError, ValueError) as error:
        problem = _PROBLEMS.get(getattr(error, "code", ""))
        if problem is None:
            raise
        path.unlink(missing_ok=True)
        failure = PermissionError(f"{problem}. For a new command choose Connect an agent on https://atmem.ai/account/")
        failure.code = error.code
        raise failure from None
    return token


def finish(code: str, base: Path) -> None:
    """The agent is connected: the key now lives with the connection, so drop this copy."""
    _saved(code.strip().lower(), base).unlink(missing_ok=True)
