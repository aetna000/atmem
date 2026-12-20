"""Check candidate labels only after collecting credential evidence from every settings file.

Ported from ``atmem scan``: a server name, hostname or folder name is shown
only if it cannot be (part of) a credential seen anywhere in this run.
"""
import re
from urllib.parse import parse_qsl, unquote, urlsplit

from .credentials import SECRET_NAME, credential_values

HIDDEN = "name hidden"
ALLOWED = re.compile(r"[a-zA-Z0-9 ._@/-]{1,64}")
PREFIX = re.compile(r"sk-|gh[pousr]_|github_pat_|xox|AKIA|ASIA|m0-|sm_|atm_|glpat-|npm_|AIza|"
                    r"eyJ[A-Za-z0-9_-]|hf_|gsk_|pypi-|sb_secret_|ya29\.|rk_(?:live|test)_|sk_(?:live|test)_", re.I)
PREFIXED_TOKEN = re.compile(f"(?:{PREFIX.pattern})[A-Za-z0-9._-]+", re.I)
RUN = re.compile(r"[A-Za-z0-9]{16,}")
REFERENCE = re.compile(r"(?:Bearer )?(?:\$[A-Za-z_]\w*|\$\{(?:env:)?[A-Za-z_]\w*\}|%[A-Za-z_]\w*%)", re.I)


# Accept common inline argument forms, e.g. "--header", "Authorization: Bearer ...",
# or an assignment passed to a credential helper. These are never executed.
INLINE = re.compile(r"^\s*(?:(?:--header[= ]|-H)\s*)?(?:[A-Za-z0-9_-]{0,128}(?:token|password|secret|api[_-]?key)|authorization)"
                    r"\s*[:=]\s*(?:(?:bearer|basic)\s+)?(.+)$", re.I)


def mixed(run):
    return not run.isalpha() and not run.isdigit()


class PublicNames:
    def __init__(self):
        self.values = set()
        self.fragments = set()
        self.characters = 0
        self.full = False
        self.cache = {}

    def protect(self, value):
        if self.full or not isinstance(value, str) or len(value) < 6:
            return
        value = value.lower()
        if value in self.values:
            return
        self.characters += len(value)
        if self.characters > 256 * 1024 or len(self.values) >= 4096:
            self.full = True  # Withhold all candidate labels if comparison storage fills up.
            return
        self.values.add(value)
        self.fragments.update(value[i:i+8] for i in range(len(value) - 7))

    def tokens(self, text):
        for token in PREFIXED_TOKEN.findall(text):
            self.protect(token)
        for token in RUN.findall(text):
            if mixed(token):
                self.protect(token)

    def malformed(self, text, kind):
        if kind == "dotenv":
            text = re.sub(r"(?m)^[ \t]*(?:export[ \t]+)?[A-Za-z_][A-Za-z_0-9]*[ \t]*=", "", text)
        self.protect(text)

    def inspect(self, doc, agent, env):
        """Include credential fields even in entries the scanner cannot classify."""
        pending = [doc]
        while pending and not self.full:
            obj = pending.pop()
            if isinstance(obj, dict):
                if any(k in obj for k in ("url", "httpUrl", "serverUrl", "args", "env", "headers", "http_headers",
                                          "bearer_token_env_var", "env_vars", "env_http_headers")):
                    try:
                        for value in credential_values(obj, agent, env):
                            self.protect(value)
                    except (ValueError, TypeError):
                        pass  # Malformed URLs are protected separately below.
                for key, value in obj.items():
                    self.tokens(key)
                    if SECRET_NAME.search(key) or re.search(r"(?:key|token|secret|password|authorization)$", key, re.I):
                        if isinstance(value, str) and not REFERENCE.fullmatch(value):
                            self.protect(value)
                    if key in ("env", "headers", "http_headers") and isinstance(value, dict):
                        for v in value.values():
                            if isinstance(v, str) and not REFERENCE.fullmatch(v):
                                self.protect(v)
                                if v.lower().startswith(("bearer ", "basic ")):
                                    self.protect(v.split(" ", 1)[1])
                    pending.append(value)
            elif isinstance(obj, list):
                pending.extend(obj)
            elif isinstance(obj, str):
                inline = INLINE.search(obj)
                if inline:
                    self.protect(inline[1].strip())
                self.tokens(obj)
                if "://" in obj:
                    try:
                        url = urlsplit(obj)
                        self.protect(unquote(url.username or ""))
                        self.protect(unquote(url.password or ""))
                        for _, value in parse_qsl(url.query, max_num_fields=128):
                            self.protect(value)
                    except ValueError:
                        self.protect(obj)

    def show(self, name):
        if self.full or not ALLOWED.fullmatch(name) or not name.strip() or PREFIX.search(name):
            return HIDDEN
        if any(mixed(token) for token in RUN.findall(name)):
            return HIDDEN
        if name not in self.cache:
            lower = name.lower()
            blocked = (any(lower[i:i+8] in self.fragments for i in range(len(lower) - 7))
                       or any(lower in value or value in lower for value in self.values))
            self.cache[name] = HIDDEN if blocked else name
        return self.cache[name]
