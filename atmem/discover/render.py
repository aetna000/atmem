"""Terminal and JSON output. Both use the same finished report."""
from __future__ import annotations

import json
from pathlib import Path
import textwrap
from typing import Any, Iterator

from .report import FOOTER, public

COLUMNS = ("Agent", "Memory", "Retrieval", "Governance")


def size(value: int | None) -> str:
    number = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if number < 1024 or unit == "TB":
            return f"{number:.0f} {unit}" if unit == "B" else f"{number:.1f} {unit}"
        number /= 1024
    return f"{value} B"


def day(value: str | None) -> str:
    return value[:10] if value else "never"


def summary_line(report: dict[str, Any]) -> str:
    s = report["summary"]
    remote = f" ({s['remote_providers']} remote)" if s["remote_providers"] else ""
    return (f"Agents {s['agents']} · memory providers {s['memory_providers']}{remote} · stores {s['stores']} · "
            f"sessions {s['sessions']:,} ({size(s['session_bytes'])}) · attention {s['attention']}")


def atmem_line(report: dict[str, Any]) -> str | None:
    a = report["atmem"]
    if not a.get("present"):
        return "AtMem: no AtMem Home on this computer."
    store = a.get("store") or {}
    count = a.get("memory_count")
    semantic = a.get("semantic") or {}
    models = ", ".join(semantic.get("models") or []) or "none"
    files = store.get("files", 1)
    where = f" in {files} memory files" if files > 1 else ""
    parts = [f"AtMem: {a['home']}", f"{count if count is not None else 'unknown'} memories{where}" if store.get("exists")
             else "no memory store yet", f"retrieval {a.get('retrieval') or 'unknown'}", f"embedding model {models}"]
    if semantic.get("configured_but_inactive"):
        parts.append("configured but inactive")
    if store.get("exists"):
        parts.append("encryption " + ("on" if store.get("encrypted") else f"on for {store['encrypted_files']} of {files}"
                                       if store.get("encrypted_files") else "off"))
    receipts = a.get("receipts") or {}
    parts.append("receipts " + ("on" if receipts.get("enabled") else "off"))
    return " · ".join(parts)


def rows(report: dict[str, Any]) -> Iterator[tuple[str, list[str], list[str], list[str]]]:
    for agent in report["agents"]:
        yield agent["name"], agent["memory"], agent["retrieval"], agent["governance"]


def table(report: dict[str, Any], width: int) -> str:
    data = list(rows(report))
    if not data:
        return "No AI agents were found on this computer."
    if width < 90:
        return "\n".join(f"{name}\n  Memory: {'; '.join(m)}\n  Retrieval: {'; '.join(r)}\n  Governance: {'; '.join(g)}"
                         for name, m, r, g in data)
    first = max(len(COLUMNS[0]), *(len(name) for name, *_ in data))
    rest = width - first - 6
    widths = [first, rest * 45 // 100, rest * 25 // 100, rest - rest * 45 // 100 - rest * 25 // 100]
    lines = ["  ".join(f"{col:<{w}}" for col, w in zip(COLUMNS, widths)).rstrip()]
    for name, *cells in data:
        wrapped = [[line for item in cell for line in textwrap.wrap(item, w) or [""]]
                   for cell, w in zip(cells, widths[1:])]
        for i in range(max(len(c) for c in wrapped)):
            values = [name if i == 0 else ""] + [c[i] if i < len(c) else "" for c in wrapped]
            lines.append("  ".join(f"{v:<{w}}" for v, w in zip(values, widths)).rstrip())
    return "\n".join(lines)


def memory_section(report: dict[str, Any]) -> list[str]:
    lines = ["Memory in detail"]
    for agent in report["agents"]:
        lines.append(f"  {agent['name']} [{agent['label']}]")
        s = agent["sessions"]
        if s["files"]:
            lines.append(f"    sessions: {s['files']:,} ({size(s['bytes'])}), {day(s['oldest'])} to {day(s['newest'])}"
                         f" [{s['label']}]")
        for item in agent["native_memory"]:
            lines.append(f"    {item['kind']}: {item['where']}, {item['files']} files, {size(item['bytes'])}, "
                         f"last changed {day(item['newest'])} [{item['label']}]")
        for item in agent["instructions"]:
            lines.append(f"    instructions: {item['where']} ({item['files']} file{'s' if item['files'] != 1 else ''}, "
                         f"{size(item['bytes'])}) [{item['label']}]")
        for cid in agent["connections"]:
            c = next(x for x in report["connections"] if x["id"] == cid)
            if c["provider"]:
                where = c["host"] or c["location"]
                lines.append(f"    MCP {c['name']}: {c['provider']} ({c['kind']}), {c['transport']}, {where}, "
                             f"{c['status']}, {c['file']} [{c['label']}]")
        if agent["other_tools"]:
            lines.append(f"    other MCP tools: {agent['other_tools']} [configured]")
        for plugin in agent["plugins"]:
            lines.append(f"    memory plugin: {plugin['provider']} ({plugin['file']}) [{plugin['label']}]")
    if report["stores"]:
        lines.append("  Local stores")
        for store in report["stores"]:
            extra = f", {store['records']:,} records" if store.get("records") is not None else ""
            lines.append(f"    {store['provider']}: {store['where']}, {store['files']} files, {size(store['bytes'])}"
                         f"{extra} [{store['label']}]")
    return lines


def usage_section(report: dict[str, Any]) -> list[str]:
    usage = report["usage"]
    lines = [f"Usage in the last {usage['days']} days"]
    receipts = usage.get("receipts")
    if receipts and receipts["available"]:
        window = receipts["window_days"]
        lines.append(f"  AtMem receipts ({window} days kept here, {receipts['verified']}/{receipts['checked']} "
                     f"checked signatures valid) [{receipts['label']}]")
        for row in receipts["agents"]:
            lines.append(f"    {row['agent']}: {row['reads']} reads, {row['writes']} writes, "
                         f"{row['records_read']} memories read, last {day(row['last_access'])}")
        lines.append(f"    memories read: {receipts['records_read']}, by more than one agent: {receipts['records_shared']}, "
                     f"written by one agent and read by another: {receipts['written_then_read_by_another_agent']}")
        if receipts["never_read"] is not None:
            lines.append(f"    active memories never read in this window: {receipts['never_read']}")
        for top in receipts["most_read"][:3]:
            lines.append(f"    most read: {top['record']} ({top['reads']} reads, {top['agents']} agents)")
    elif receipts is not None:
        lines.append("  AtMem receipts: none recorded [unknown]")
    recalls = usage.get("recalls")
    if recalls:
        lines.append(f"  AtMem recalls recorded: {recalls['recalls']}, returned nothing: {recalls['returned_nothing']}"
                     f" [observed]")
    calls = usage["tool_calls"]
    if calls["calls"]:
        lines.append("  Memory tool calls in sessions [observed]")
        for row in calls["calls"]:
            lines.append(f"    {row['agent']} → {row['provider']} {row['tool']}: {row['calls']} "
                         f"(last {day(row['last_used'])}, from {row['source']})")
    else:
        lines.append("  Memory tool calls in sessions: none found")
    if calls.get("partial"):
        lines.append("  Session reading stopped at its size or time limit; counts are a lower bound.")
    return lines


def health_section(report: dict[str, Any]) -> list[str]:
    health = report["health"]
    lines = ["Memory health (read memory text, counts only)"]
    a = health.get("atmem")
    if a and a.get("available"):
        lines.append(f"  AtMem: {a['active']} active of {a['records']} [observed]")
        if a.get("files_not_checked"):
            lines.append(f"    memory files not checked: {a['files_not_checked']} (encrypted, key not readable here) [unknown]")
        lines.append(f"    duplicates: {a['exact_duplicates']} exact, {a['near_duplicates']} near")
        lines.append(f"    facts with more than one active value: {a['conflicting_facts']}")
        lines.append(f"    superseded: {a['superseded']}, expired but active: {a['expired_but_active']}")
        lines.append(f"    without a source session or turn: {a['missing_provenance']}")
        lines.append(f"    held: {a['quarantined']} quarantined, {a['held_from_retrieval']} held from recall, "
                     f"{a['trace_holds']} trace holds, {a['history_holds'] or 0} history turns")
        cov = a.get("embedding_coverage")
        if cov:
            kind = "model" if cov["model_vectors"] else "hashing"
            lines.append(f"    embedding coverage: {cov['with_vector']}/{cov['active']} ({kind} vectors)")
        if "recalls" in a:
            lines.append(f"    recalls that returned nothing: {a['recalls_returned_nothing']} of {a['recalls']}")
    elif a:
        lines.append(f"  AtMem: not checked ({a.get('reason') or 'unknown'}) [unknown]")
    m = health.get("mem0")
    if m and m.get("available"):
        events = ", ".join(f"{k.lower()} {v}" for k, v in sorted(m["events"].items())) or "none"
        lines.append(f"  Mem0 local history ({m['where']}): {m['memories']} memories, events: {events} [observed]")
    return lines


def privacy_section(report: dict[str, Any]) -> list[str]:
    lines = ["Governance"]
    for item in report["governance"]:
        lines.append(f"  {item['text']} [{item['label']}]")
    if len(lines) == 1:
        lines.append("  Nothing to report.")
    return lines


def text(report: dict[str, Any], width: int = 100, *, memory: bool = False, privacy: bool = False) -> str:
    width = max(40, min(width, 160))
    blocks = ["AtMem discover: what your AI agents remember", summary_line(report)]
    line = atmem_line(report)
    if line:
        blocks[-1] += "\n" + line
    blocks.append(table(report, width))
    if memory:
        blocks.append("\n".join(memory_section(report)))
    if report.get("usage"):
        blocks.append("\n".join(usage_section(report)))
    if report.get("health"):
        blocks.append("\n".join(health_section(report)))
    if privacy:
        blocks.append("\n".join(privacy_section(report)))
    attention = ["Attention"]
    for number, item in enumerate(report["attention"], 1):
        lead = f"  {number}. "
        attention.extend(textwrap.wrap(item["text"], width, initial_indent=lead,
                                       subsequent_indent=" " * len(lead)) or [lead])
        if item["command"]:
            attention.append(" " * len(lead) + f"Next: {item['command']}")
    if len(attention) == 1:
        attention.append("  Nothing needs attention.")
    blocks.append("\n".join(attention))
    blocks.append("Labels: " + FOOTER)

    def wrap(text_line: str) -> str:
        if len(text_line) <= width:
            return text_line
        indent = " " * (len(text_line) - len(text_line.lstrip()))
        return textwrap.fill(text_line, width=width, subsequent_indent=indent + "  ")

    return "\n\n".join("\n".join(wrap(l) for l in block.splitlines()) for block in blocks) + "\n"


def as_json(report: dict[str, Any]) -> str:
    def default(value: Any) -> Any:
        if isinstance(value, Path):
            return str(value)
        if isinstance(value, set):
            return sorted(value)
        raise TypeError(type(value).__name__)

    return json.dumps(public(report), ensure_ascii=True, indent=2, default=default)
