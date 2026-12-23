"""Level 2: observed use of memory, from AtMem receipts and agents' own session files.

Only counts, dates, agent names and tool names leave this module. Memory text,
prompts, tool arguments and results are never kept.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from . import sqlite_ro
from .atmem_home import paths as atmem_paths, receipts_db
from .catalogue import BY_NAME, PROVIDERS
from .public_names import ALLOWED

DIRECT_BYTES = 1024 * 1024 * 1024  # stop reading session files after 1 GiB in one run
DIRECT_SECONDS = 180
AGENT_WORDS = (("antigravity", "antigravity"), ("claude", "claude"), ("codex", "codex"), ("gemini", "gemini"),
               ("copilot-cli", "copilot"), ("github copilot cli", "copilot"), ("visual studio code", "vscode"),
               ("vscode", "vscode"), ("copilot", "vscode"), ("cursor", "cursor"), ("openclaw", "openclaw"),
               ("hermes", "hermes"))


def agent_key(reported: str | None) -> str | None:
    text = (reported or "").lower()
    return next((key for word, key in AGENT_WORDS if word in text), None)


def _safe(name: str | None) -> str:
    if not name:
        return "unknown"
    return name if ALLOWED.fullmatch(name) and len(name) <= 64 else "tool"


def _iso_ms(value: int | None) -> str | None:
    if not value:
        return None
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# ------------------------------------------------------------------ receipts
def receipts(env: dict[str, str], days: int, active_ids: set[str] | None) -> dict[str, Any]:
    p = atmem_paths(env)
    path = receipts_db(p["db"])
    retention = int(env.get("ATMEM_RECEIPTS_LOCAL_DAYS") or 7) if str(env.get("ATMEM_RECEIPTS_LOCAL_DAYS") or "7").isdigit() else 7
    out: dict[str, Any] = {"available": False, "label": "unknown", "window_days": min(days, retention),
                           "retention_days": retention, "agents": [], "records_read": 0, "records_shared": 0,
                           "written_then_read_by_another_agent": 0, "most_read": [], "never_read": None,
                           "receipts": 0, "verified": 0, "checked": 0}
    if not path.exists():
        return out
    cutoff = int((time.time() - days * 86400) * 1000)
    connection = sqlite_ro.connect(path)
    try:
        names = sqlite_ro.tables(connection)
        if "receipts" not in names:
            return out
        out["available"] = True
        per_agent: dict[str, dict[str, Any]] = {}
        for agent, op, count, last in connection.execute(
                "SELECT agent, op, COUNT(*), MAX(t) FROM receipts WHERE t>=? GROUP BY agent, op", (cutoff,)):
            row = per_agent.setdefault(agent or "unknown", {"reads": 0, "writes": 0, "other": 0, "last": 0})
            row["reads" if op == "read" else "writes" if op == "write" else "other"] += count
            row["last"] = max(row["last"], last or 0)
            out["receipts"] += count
        readers: dict[str, set[str]] = {}
        reads: dict[str, int] = {}
        if {"exposures", "items"} <= names:
            for agent, record, count in connection.execute(
                    """SELECT r.agent, i.record, COUNT(*) FROM exposures e JOIN receipts r ON r.id=e.receipt
                       JOIN items i ON i.commitment=e.commitment AND i.subject=r.subject
                       WHERE r.t>=? AND r.op='read' GROUP BY r.agent, i.record""", (cutoff,)):
                readers.setdefault(record, set()).add(agent or "unknown")
                reads[record] = reads.get(record, 0) + count
            writers: dict[str, set[str]] = {}
            for agent, signed in connection.execute(
                    "SELECT agent, signed FROM receipts WHERE t>=? AND op='write' LIMIT 20000", (cutoff,)):
                try:
                    commit = json.loads(signed)["receipt"].get("written_commit")
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if not commit:
                    continue
                item = connection.execute("SELECT record FROM items WHERE commitment=?", (commit,)).fetchone()
                if item:
                    writers.setdefault(item[0], set()).add(agent or "unknown")
            out["written_then_read_by_another_agent"] = sum(
                1 for record, by in writers.items() if readers.get(record, set()) - by)
        out["records_read"] = len(reads)
        out["records_shared"] = sum(1 for agents in readers.values() if len(agents) > 1)
        out["most_read"] = [{"record": record, "reads": count, "agents": len(readers[record])}
                            for record, count in sorted(reads.items(), key=lambda kv: (-kv[1], kv[0]))[:5]]
        if active_ids is not None:
            out["never_read"] = len(active_ids - set(reads))
        if "gateways" in names:
            rows = connection.execute("""SELECT r.*, g.public FROM receipts r JOIN gateways g ON g.stream=r.stream
                                         WHERE r.t>=? ORDER BY r.t DESC LIMIT 2000""", (cutoff,)).fetchall()
            if rows:
                from atmem.receipts.bundle import verified

                out["checked"] = len(rows)
                out["verified"] = sum(1 for row in rows if _verified(verified, row))
        for agent, row in sorted(per_agent.items()):
            shown = agent if ALLOWED.fullmatch(agent) else "agent"
            out["agents"].append({"agent": shown, "agent_key": agent_key(agent), "reads": row["reads"],
                                  "writes": row["writes"], "last_access": _iso_ms(row["last"]),
                                  "records_read": sum(1 for who in readers.values() if agent in who)})
        out["label"] = "verified" if out["checked"] and out["verified"] == out["checked"] else "observed"
    finally:
        connection.close()
    return out


def all_receipts(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """The receipts of every memory file together. Record IDs are unique across files."""
    found = [part for part in parts if part["available"]]
    if len(found) < 2:
        return (found or parts)[0]
    out = dict(found[0])
    for key in ("receipts", "verified", "checked", "records_read", "records_shared",
                "written_then_read_by_another_agent"):
        out[key] = sum(part[key] for part in found)
    never = [part["never_read"] for part in found]
    out["never_read"] = None if None in never else sum(never)
    out["most_read"] = sorted((row for part in found for row in part["most_read"]),
                              key=lambda row: (-row["reads"], row["record"]))[:5]
    agents: dict[str, dict[str, Any]] = {}
    for row in (row for part in found for row in part["agents"]):
        seen = agents.get(row["agent"])
        if seen is None:
            agents[row["agent"]] = dict(row)
            continue
        for key in ("reads", "writes", "records_read"):
            seen[key] += row[key]
        seen["last_access"] = max(filter(None, (seen["last_access"], row["last_access"])), default=None)
    out["agents"] = [agents[name] for name in sorted(agents)]
    out["label"] = "verified" if out["checked"] and out["verified"] == out["checked"] else "observed"
    return out


def _verified(check: Any, row: Any) -> bool:
    try:
        return bool(check(row))
    except Exception:  # noqa: BLE001 - an unreadable receipt is simply not verified
        return False


def recall_events(env: dict[str, str], days: int) -> dict[str, Any] | None:
    """Recalls AtMem's memory files recorded (count only; queries are never read)."""
    from .atmem_home import stores

    parts = [part for part in (_recall_events(each, days) for each in stores(env)) if part]
    if not parts:
        return None
    return {"recalls": sum(part["recalls"] for part in parts),
            "returned_nothing": sum(part["returned_nothing"] for part in parts),
            "last": max((part["last"] for part in parts if part["last"]), default=None), "label": "observed"}


def _recall_events(env: dict[str, str], days: int) -> dict[str, Any] | None:
    p = atmem_paths(env)
    if not p["db"].is_file():
        return None
    from .atmem_home import connect, locked

    if locked(p["db"], env):
        return None
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    connection = connect(p["db"], env)
    try:
        if "retrieval_events" not in sqlite_ro.tables(connection):
            return None
        total, empty, last = connection.execute(
            """SELECT COUNT(*), SUM(CASE WHEN returned_ids IN ('[]', '') THEN 1 ELSE 0 END), MAX(created_at)
               FROM retrieval_events WHERE created_at>=?""", (cutoff,)).fetchone()
        return {"recalls": total or 0, "returned_nothing": empty or 0, "last": last, "label": "observed"}
    finally:
        connection.close()


# ---------------------------------------------------------------- tool calls
def _variants(name: str) -> set[str]:
    low = name.lower()
    return {low, low.replace("-", "_"), low.replace("_", "-"), re.sub(r"[^a-z0-9]+", "_", low)}


def matcher(connections: list[dict[str, Any]], raw_names: dict[int, str]):
    """Map a host's tool name to (provider, bare tool), using that agent's configured servers."""
    by_agent: dict[str, list[tuple[set[str], str]]] = {}
    providers: dict[str, set[str]] = {}
    for row in connections:
        if not row.get("provider"):
            continue
        by_agent.setdefault(row["agent"], []).append((_variants(raw_names.get(row["id"], row["name"])), row["provider"]))
        providers.setdefault(row["agent"], set()).add(row["provider"])

    def match(agent: str, tool: str | None) -> tuple[str, str] | None:
        if not tool:
            return None
        low = tool.lower()
        for names, provider in by_agent.get(agent, ()):
            for name in names:
                for prefix in (f"mcp__{name}__", f"mcp__plugin_{name}_", f"{name}__", f"mcp_{name}_", f"{name}.",
                               f"{name}/", f"{name}:"):
                    if low.startswith(prefix) and len(low) > len(prefix):
                        return provider, tool[len(prefix):]
        for provider in providers.get(agent, ()):
            if tool in BY_NAME.get(provider, {}).get("tools", ()):
                return provider, tool
        return None

    return match


def _record(counts: dict, agent: str, provider: str, tool: str, ts: str | None, source: str) -> None:
    key = (agent, provider, _safe(tool))
    row = counts.setdefault(key, {"calls": 0, "last_used": None, "source": source})
    row["calls"] += 1
    if ts and (row["last_used"] is None or ts > row["last_used"]):
        row["last_used"] = ts[:19] + "Z" if len(ts) >= 19 and not ts.endswith("Z") else ts


def tool_calls(agents: list[dict[str, Any]], connections: list[dict[str, Any]], raw_names: dict[int, str],
               env: dict[str, str], days: int, enabled_hosts: list[str], encrypted_store: bool) -> dict[str, Any]:
    match = matcher(connections, raw_names)
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=days)
    cutoff = cutoff_dt.isoformat().replace("+00:00", "Z")
    counts: dict[tuple[str, str, str], dict[str, Any]] = {}
    sources: dict[str, str] = {}
    hosts = {a["history_host"]: a["key"] for a in agents if a.get("history_host")}
    indexed: set[str] = set()
    history = atmem_paths(env)["history"]
    from .atmem_home import connect, locked

    if enabled_hosts and history.exists() and not (encrypted_store and locked(atmem_paths(env)["db"], env)):
        try:
            connection = connect(history, env)
            try:
                for host, tool, ts in connection.execute(
                        """SELECT s.host, t.tool_name, t.ts FROM history_turns t
                           JOIN history_sessions s ON s.session_pk=t.session_pk
                           WHERE t.kind='tool_call' AND t.tool_name IS NOT NULL AND t.ts>=?""", (cutoff,)):
                    agent = hosts.get(host)
                    hit = match(agent, tool) if agent else None
                    if hit:
                        _record(counts, agent, hit[0], hit[1], ts, "history index")
                indexed = {h for h in enabled_hosts if h in hosts}
                for host in indexed:
                    sources[hosts[host]] = "history index"
            finally:
                connection.close()
        except Exception:  # noqa: BLE001 - fall back to reading the session files
            indexed = set()
    budget = {"bytes": DIRECT_BYTES, "deadline": time.monotonic() + DIRECT_SECONDS, "partial": False}
    cutoff_epoch = cutoff_dt.timestamp()
    from atmem.history.adapters import load_adapter

    for host, agent in hosts.items():
        if host in indexed:
            continue
        if not any(c["agent"] == agent and c.get("provider") for c in connections):
            sources[agent] = "no memory server configured"
            continue
        adapter = load_adapter(host)
        if adapter is None:
            continue
        sources[agent] = "session files"
        try:
            paths = list(adapter.discover())
        except OSError:
            continue
        for path in paths:
            try:
                info = os.stat(path)
            except OSError:
                continue
            if info.st_mtime < cutoff_epoch:
                continue
            if budget["bytes"] - info.st_size < 0 or time.monotonic() > budget["deadline"]:
                budget["partial"] = True
                break
            budget["bytes"] -= info.st_size
            for tool, ts in _calls(adapter, Path(path), info.st_size):
                if ts and ts < cutoff:
                    continue
                hit = match(agent, tool)
                if hit:
                    _record(counts, agent, hit[0], hit[1], ts, "session files")
    for agent in {a["key"] for a in agents} - set(sources):
        sources[agent] = "no session reader"
    rows = [{"agent": agent, "provider": provider, "tool": tool, **value, "label": "observed"}
            for (agent, provider, tool), value in sorted(counts.items())]
    return {"days": days, "calls": rows, "sources": sources, "partial": budget["partial"]}


def _calls(adapter: Any, path: Path, size: int):
    state: dict[str, Any] = {}
    offset = 0
    for _ in range(4096):
        try:
            _, turns, new = adapter.parse(path, offset, state)
        except Exception:  # noqa: BLE001 - an unreadable session is skipped
            return
        for turn in turns:
            if turn.kind == "tool_call" and turn.tool_name:
                yield turn.tool_name, turn.ts
        if not new or new <= offset or new >= size:
            return
        offset = new


def known_tools() -> set[str]:
    return {tool for provider in PROVIDERS for tool in provider.get("tools", ())}
