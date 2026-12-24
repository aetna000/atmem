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
    workspaces: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    limit_to: list[str] | None = None  # the projects of the workspace this agent belongs to; never saved
    workspace_project: str | None = None  # where conversations added by this workspace's agents are filed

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
            {str(key): {"projects": [str(p) for p in (rule or {}).get("projects") or []]}
             for key, rule in (raw.get("workspaces") if isinstance(raw.get("workspaces"), dict) else {}).items()
             if isinstance(rule, dict)},
        )

    @classmethod
    def for_agent(cls, home: str | Path | None = None) -> "HistoryConfig":
        """Settings for the agent of this AtMem Home.

        An agent set up in a workspace shares the computer's one history index, and sees only the
        projects its workspace was given. A workspace that was given none sees no past chats.
        """
        from atmem.governance.host_files import linked_workspace
        from atmem.show import main_home

        own = home_root(home)
        workspace = linked_workspace(str(own))
        if workspace is None or config_path(own).exists():
            return cls.load(own)
        config = cls.load(main_home(own))
        config.workspace_project = f"/atmem-workspace/{workspace}"
        given = (config.workspaces.get(workspace) or {}).get("projects") or []
        config.limit_to = [config.workspace_project, *(pattern for path in given for pattern in (path, path + "/*"))]
        config.extract_facts = False  # past chats of other projects never become memories of this workspace
        return config

    def document(self) -> dict[str, Any]:
        return {"format": FORMAT, "hosts": self.hosts, "exclude_projects": self.exclude_projects,
                "exclude_sessions": self.exclude_sessions, "exclude_paths": self.exclude_paths,
                "index_context": self.index_context, "access": self.access, "subject": self.subject,
                "extract_facts": self.extract_facts, "workspaces": self.workspaces}

    def save(self) -> None:
        if self.limit_to is not None:
            raise PermissionError("session history is set up for the whole computer, not from inside one workspace")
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
            return list(hosts), self.limit_to
        permitted = set(rule.get("hosts") or [])
        selected = [host for host in hosts if "*" in permitted or host in permitted]
        projects = rule.get("projects") or []
        chosen = None if not projects or "*" in projects else list(projects)
        if self.limit_to is None or chosen is None:
            return selected, self.limit_to if chosen is None else chosen
        # Both limits hold: keep the narrower of two patterns, and nothing where they do not meet.
        return selected, sorted({a if fnmatch(a, b) else b for a in chosen for b in self.limit_to
                                 if fnmatch(a, b) or fnmatch(b, a)})
