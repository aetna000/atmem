"""Replace secrets with ``[redacted:<kind>]`` before a turn is stored.

The families follow AtMem's admission screen (``extract/validation.py``) and
add the shapes that show up in coding sessions: JWTs, Slack and Stripe tokens,
``.env`` style ``KEY=value`` lines and whole PEM blocks. Only the secret value
is replaced, so the surrounding words stay searchable.
"""

from __future__ import annotations

import re

_SECRET_NAME = r"[A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|CREDENTIALS?|AUTH|DSN|PRIVATE)[A-Z0-9_]*"

# (kind, pattern, group to replace or 0 for the whole match)
_RULES: tuple[tuple[str, re.Pattern[str], int], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.S), 0),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), 0),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), 0),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"), 0),
    ("api_key", re.compile(r"\bsk-(?:[A-Za-z0-9_]+-)*[A-Za-z0-9_]{16,}\b"), 0),
    ("github_token", re.compile(r"\b(?:(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{22,})\b"), 0),
    ("google_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), 0),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b"), 0),
    ("url_password", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:([^@\s/]+)@", re.I), 1),
    ("env_secret", re.compile(r"^[ \t]*(?:export[ \t]+)?" + _SECRET_NAME + r"[ \t]*=[ \t]*(['\"]?)([^\s'\"]+)\1[ \t]*$", re.M), 2),
    ("password", re.compile(r"\b(?:password|passphrase|api[ _-]?key|secret|access token|bearer token)\b\s*(?:is|=|:)\s*(?!\[redacted:)(\S+)", re.I), 1),
    ("token", re.compile(r"\b(?:authorization|auth|credential|token)\b\s*(?:is|=|:)\s*(?:Bearer\s+)?(?!\[redacted:)([A-Za-z0-9_./+=-]{16,})", re.I), 1),
    ("bearer_token", re.compile(r"\bBearer\s+(?!\[redacted:)([A-Za-z0-9._~+/-]{20,}=*)"), 1),
)


def redact(text: str) -> tuple[str, dict[str, int]]:
    """The text with secrets replaced, and how many of each kind were replaced."""
    counts: dict[str, int] = {}
    if not text:
        return text, counts
    for kind, pattern, group in _RULES:
        def replace(match: re.Match[str], kind: str = kind, group: int = group) -> str:
            value = match.group(group)
            if not value or value.startswith("[redacted:"):
                return match.group(0)
            counts[kind] = counts.get(kind, 0) + 1
            if group == 0:
                return f"[redacted:{kind}]"
            start, end = match.span(group)
            whole = match.group(0)
            offset = match.start(0)
            return whole[: start - offset] + f"[redacted:{kind}]" + whole[end - offset:]

        text = pattern.sub(replace, text)
    return text, counts
