"""``history.json`` in AtMem Home: which hosts may be indexed, what to leave out, who may search.

Nothing is indexed for a host until the user has said yes to it (``atmem init``
or ``atmem history enable``); the time of that answer is stored with it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from fnmatch import fnmatch
import json
import os
from pathlib import Path
import tempfile
import atmem.private_paths as _private_paths
from typing import Any

FORMAT = "atmem-history-config-v1"
PRIVATE_MARKER = "<!-- atmem:private -->"
BRIEF_TAG = "atmem-history-brief"


def home_root(home: str | Path | None = None) -> Path:
    from atmem.home.layout import resolve_home

    return resolve_home(home)


def history_dir(home: str | Path | None = None) -> Path:
    return home_root(home) / "history"


def config_path(home: str | Path | None = None) -> Path:
    return home_root(home) / "history.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class HistoryConfig:
    path: Path
    hosts: dict[str, dict[str, Any]] = field(default_factory=dict)
    exclude_projects: list[str] = field(default_factory=list)
    exclude_sessions: list[str] = field(default_factory=list)
    exclude_paths: list[str] = field(default_factory=list)
    index_context: bool = False
    access: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    subject: str = "default"
    extract_facts: bool = True

    # ------------------------------------------------------------ persistence
    @classmethod
    def load(cls, home: str | Path | None = None) -> "HistoryConfig":
        path = config_path(home)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls(path)
        except PermissionError:
            raise  # the CLI explains file ownership and how to fix it
        except (OSError, ValueError) as error:
            raise ValueError(f"history settings could not be read: {path}: {error}") from error
        if not isinstance(raw, dict):
            raise ValueError(f"history settings must be a JSON object: {path}")
        hosts = raw.get("hosts") if isinstance(raw.get("hosts"), dict) else {}
        access = raw.get("access") if isinstance(raw.get("access"), dict) else {}
        return cls(
            path,
            {str(k): dict(v) for k, v in hosts.items() if isinstance(v, dict)},
            [str(v) for v in raw.get("exclude_projects") or []],
            [str(v) for v in raw.get("exclude_sessions") or []],
            [str(v) for v in raw.get("exclude_paths") or []],
            bool(raw.get("index_context", False)),
            {str(agent): {"hosts": [str(h) for h in (rule or {}).get("hosts") or []],
                          "projects": [str(p) for p in (rule or {}).get("projects") or []]}
             for agent, rule in access.items() if isinstance(rule, dict)},
            str(raw.get("subject") or "default"),
            bool(raw.get("extract_facts", True)),
        )

    def document(self) -> dict[str, Any]:
        return {"format": FORMAT, "hosts": self.hosts, "exclude_projects": self.exclude_projects,
                "exclude_sessions": self.exclude_sessions, "exclude_paths": self.exclude_paths,
                "index_context": self.index_context, "access": self.access, "subject": self.subject,
                "extract_facts": self.extract_facts}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        data = (json.dumps(self.document(), indent=2, sort_keys=True) + "\n").encode()
        descriptor, temporary = _private_paths.mkstemp(prefix=".history-", dir=self.path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name != "nt":
                os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    # ---------------------------------------------------------------- consent
    def consented(self, host: str) -> bool:
        entry = self.hosts.get(host) or {}
        return bool(entry.get("enabled")) and bool(entry.get("consented_at"))

    def consented_hosts(self) -> list[str]:
        return [host for host in self.hosts if self.consented(host)]

    def decided(self, host: str) -> bool:
        return host in self.hosts and "enabled" in self.hosts[host]

    def set_consent(self, host: str, enabled: bool) -> None:
        entry = self.hosts.setdefault(host, {})
        entry["enabled"] = bool(enabled)
        entry["decided_at"] = _now()
        if enabled:
            entry["consented_at"] = entry.get("consented_at") or _now()
        else:
            entry.pop("consented_at", None)

    # -------------------------------------------------------------- exclusion
    def project_excluded(self, project: str | None) -> bool:
        return bool(project) and any(fnmatch(project, pattern) for pattern in self.exclude_projects)

    def session_excluded(self, host: str, native: str) -> bool:
        return any(value in {native, f"{host}:{native}"} or fnmatch(native, value) for value in self.exclude_sessions)

    def path_excluded(self, path: Path | str) -> bool:
        text = os.path.normcase(os.fspath(path))
        for raw in self.exclude_paths:
            pattern = os.path.normcase(os.path.expanduser(raw))
            if fnmatch(text, pattern) or (pattern.endswith("*") and text.startswith(pattern.rstrip("*"))):
                return True
        return False

    # ------------------------------------------------------------------ access
    def allowed(self, agent_id: str | None, hosts: list[str]) -> tuple[list[str], list[str] | None]:
        """Hosts and projects (None = all) an agent may search under the local access map.

        Agents not named in the map see every consented host: on one machine the
        same OS user owns all of them.
        """
        rule = self.access.get(agent_id or "") if agent_id else None
        if rule is None:
            rule = self.access.get("*")
        if rule is None:
            return list(hosts), None
        permitted = set(rule.get("hosts") or [])
        selected = [host for host in hosts if "*" in permitted or host in permitted]
        projects = rule.get("projects") or []
        return selected, (None if not projects or "*" in projects else list(projects))
