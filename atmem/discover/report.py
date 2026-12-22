"""Put the levels together: per-agent rows, governance findings and the attention list."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .inventory import Inventory, now_iso

SCHEMA = "atmem-discover-v1"
LABELS = {
    "configured": "set in an agent's settings; this alone does not prove the agent uses it",
    "observed": "seen on this computer: files, sessions, tool calls or records",
    "verified": "backed by a signed AtMem receipt that checked out",
    "unknown": "could not be told from this computer",
}
FOOTER = ("configured = in settings, not proof of use · observed = seen on disk or in session files · "
          "verified = signed AtMem receipt checked · unknown = could not tell")


def _plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else many or word + 's'}"


def _names(items: list[str]) -> str:
    items = list(dict.fromkeys(items))
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def build(*, home: Path, platform: str, env: dict[str, str], projects: list[Path], usage_days: int | None,
          health: bool) -> dict[str, Any]:
    from . import atmem_home

    inventory = Inventory(home, platform, env, projects)
    found = inventory.run()
    atmem = atmem_home.summary(home, env)
    names = {a["key"]: a["name"] for a in found["agents"]}
    by_id = {c["id"]: c for c in found["connections"]}
    report: dict[str, Any] = {
        "schema": SCHEMA, "generated_at": now_iso(), "read_only": True,
        "levels": ["discovery", "governance"] + (["usage"] if usage_days else []) + (["health"] if health else []),
        "labels": LABELS, "agents": [], "connections": found["connections"], "providers": [],
        "stores": found["stores"], "atmem": _public_atmem(atmem, home), "environment_keys": found["environment_keys"],
        "projects": found["projects"], "governance": [], "attention": [], "usage": None, "health": None,
        "skipped": found["skipped"], "limitations": found["limitations"], "files_read": found["files_read"],
    }
    if atmem["present"] and atmem.get("store"):
        report["stores"].insert(0, {"provider": "AtMem", "where": atmem["home"], "kind": "memory", "location": "local",
                                    "label": atmem["store"]["label"], "files": atmem["store"].get("files", int(atmem["store"]["exists"])),
                                    "bytes": atmem["store"]["bytes"], "sqlite": atmem["store"].get("files", int(atmem["store"]["exists"])),
                                    "records": sum(atmem["store"]["records"].values()) if atmem["store"]["records"]
                                    else None})
    # ---------------------------------------------------------- providers
    providers: dict[str, dict[str, Any]] = {}
    for row in found["connections"]:
        if not row["provider"]:
            continue
        entry = providers.setdefault(row["provider"], {"name": row["provider"], "kind": row["kind"], "agents": [],
                                                       "locations": [], "hosts": [], "label": "configured",
                                                       "remote_agents": []})
        entry["agents"].append(names.get(row["agent"], row["agent"]))
        if row["location"] == "leaves this machine" and row["status"] == "on":
            entry["remote_agents"].append(names.get(row["agent"], row["agent"]))
        entry["locations"].append(row["location"])
        if row["host"]:
            entry["hosts"].append(row["host"])
    for agent in found["agents"]:
        for plugin in agent["plugins"]:
            if plugin["builtin"]:
                continue
            entry = providers.setdefault(plugin["provider"], {"name": plugin["provider"], "kind": plugin["kind"],
                                                              "agents": [], "locations": [], "hosts": [],
                                                              "label": "configured", "remote_agents": []})
            entry["agents"].append(agent["name"])
            entry["locations"].append(plugin["location"])
    for entry in providers.values():
        entry["agents"] = sorted(set(entry["agents"]))
        entry["hosts"] = sorted(set(entry["hosts"]))
        entry["remote_agents"] = sorted(set(entry["remote_agents"]))
        locations = set(entry.pop("locations"))
        entry["location"] = ("leaves this machine" if locations == {"leaves this machine"} else
                             "local" if locations == {"local"} else
                             "mixed" if "leaves this machine" in locations else "unknown")
    for store in report["stores"]:
        providers.setdefault(store["provider"], {"name": store["provider"], "kind": store["kind"], "agents": [],
                                                 "hosts": [], "location": "local", "label": "observed",
                                                 "remote_agents": []})
    report["providers"] = sorted(providers.values(), key=lambda p: (p["name"] != "AtMem", p["name"].lower()))
    # ------------------------------------------------------------- usage
    if usage_days:
        from . import usage

        report["usage"] = {
            "days": usage_days,
            "receipts": _drop(usage.all_receipts([usage.receipts(each, usage_days, _active_ids(each))
                                                   for each in atmem_home.stores(env)])) if atmem["present"] else None,
            "recalls": usage.recall_events(env, usage_days) if atmem["present"] else None,
            "tool_calls": usage.tool_calls(found["agents"], found["connections"], inventory.raw_names, env, usage_days,
                                           (atmem.get("history") or {}).get("enabled_hosts", []),
                                           bool((atmem.get("store") or {}).get("encrypted"))),
        }
        for row in report["usage"]["tool_calls"]["calls"]:
            row["agent"] = names.get(row["agent"], row["agent"])
    if health:
        from . import quality

        report["health"] = {"atmem": quality.atmem(env, usage_days or 30) if atmem["present"] else None,
                            "mem0": quality.mem0(home, env),
                            "receipt_failures_bytes": quality.receipts_failures(env) if atmem["present"] else 0}
    governance(report, found, atmem, names, by_id)
    report["agents"] = [_agent_row(a, found, atmem, names, by_id, report) for a in found["agents"]]
    attention(report, found, atmem, names)
    report["summary"] = {
        "agents": len(report["agents"]),
        "memory_providers": sum(1 for p in report["providers"] if p["kind"] != "context"),
        "remote_providers": sum(1 for p in report["providers"] if p["remote_agents"] and p["kind"] != "context"),
        "stores": len(report["stores"]),
        "sessions": sum(a["sessions"]["files"] for a in report["agents"]),
        "session_bytes": sum(a["sessions"]["bytes"] for a in report["agents"]),
        "instruction_files": sum(i["files"] for a in report["agents"] for i in a["instructions"]),
        "native_memory_files": sum(m["files"] for a in report["agents"] for m in a["native_memory"]),
        "attention": len(report["attention"]),
    }
    report["_read_paths"] = found["read_paths"]  # for the read-only check; removed before output
    return report


def _drop(value: dict[str, Any]) -> dict[str, Any]:
    value.pop("path", None)
    return value


def _active_ids(env: dict[str, str]) -> set[str] | None:
    from . import sqlite_ro
    from .atmem_home import connect, locked, paths

    p = paths(env)
    if not p["db"].is_file() or locked(p["db"], env):
        return None
    try:
        connection = connect(p["db"], env)
        try:
            return {row[0] for row in connection.execute("SELECT id FROM records WHERE status='active'")}
        finally:
            connection.close()
    except Exception:  # noqa: BLE001
        return None


def _public_atmem(atmem: dict[str, Any], home: Path) -> dict[str, Any]:
    from .atmem_home import home_label

    out = {key: value for key, value in atmem.items() if key not in ("store", "receipts", "history")}
    if atmem.get("store"):
        store = dict(atmem["store"])
        store["path"] = home_label(store["path"], home)
        store.pop("active_by_subject", None)
        out["store"] = store
        out["memory_count"] = (store["records"] or {}).get("active")
    if atmem.get("receipts"):
        out["receipts"] = {k: v for k, v in atmem["receipts"].items() if k != "path"}
    if atmem.get("history"):
        out["history"] = {k: v for k, v in atmem["history"].items() if k != "path"}
    if atmem.get("semantic"):
        semantic = dict(atmem["semantic"])
        semantic["subjects"] = len(semantic.get("subjects") or {})
        statuses = sorted({v["status"] for v in (atmem["semantic"].get("subjects") or {}).values()})
        semantic["status"] = statuses[0] if len(statuses) == 1 else ", ".join(statuses) or "not set up"
        semantic["models"] = semantic.pop("configured_models", [])
        out["semantic"] = semantic
    return out


# ------------------------------------------------------------------ governance
def governance(report: dict[str, Any], found: dict[str, Any], atmem: dict[str, Any], names: dict[str, str],
               by_id: dict[int, dict[str, Any]]) -> None:
    items = report["governance"]
    live = [c for c in found["connections"] if c["provider"] and c["status"] == "on"]
    stores: dict[str, list[dict[str, Any]]] = {}
    for row in live:
        if row["provider"] == "AtMem" and row["store"]:
            stores.setdefault(row["store"], []).append(row)
    for store, rows in stores.items():
        agents = sorted({names.get(r["agent"], r["agent"]) for r in rows})
        weak = sorted({names.get(r["agent"], r["agent"]) for r in rows if r["identity"] != "own identity"})
        if len(agents) > 1 and weak:
            items.append({"kind": "shared_store_without_identity", "label": "configured", "agents": weak,
                          "text": f"{_names(agents)} share the {store}. {_names(weak)} "
                                  f"{'is' if len(weak) == 1 else 'are'} told apart only by the name the agent reports."})
    for group in found["shared_key_groups"]:
        rows = [by_id[i] for i in group]
        agents = sorted({names.get(r["agent"], r["agent"]) for r in rows})
        target = _names(sorted({r["provider"] or r["name"] for r in rows}))
        items.append({"kind": "shared_key", "label": "configured", "agents": agents, "provider": target,
                      "text": (f"{_names(agents)} use the same key for {target}, so the provider cannot tell them apart."
                               if len(agents) > 1 else f"{agents[0]} uses one key for several connections to {target}.")})
    unrestricted: dict[str, list[str]] = {}
    for row in live:
        if row["has_key"] and not row["tools_limited"] and row["provider"] != "AtMem":
            unrestricted.setdefault(row["provider"], []).append(names.get(row["agent"], row["agent"]))
    for provider, agents in sorted(unrestricted.items()):
        agents = sorted(set(agents))
        items.append({"kind": "unrestricted_key", "label": "configured", "agents": agents, "provider": provider,
                      "text": f"{_names(agents)} {'has a' if len(agents) == 1 else 'have'} {provider} "
                              f"key{'' if len(agents) == 1 else 's'} with every tool allowed."})
    for provider in report["providers"]:
        if provider["remote_agents"] and provider["kind"] != "context":
            where = f" ({', '.join(provider['hosts'])})" if provider["hosts"] else ""
            what = "vectors" if provider["kind"] == "vector store" else "memory"
            items.append({"kind": "remote_provider", "label": "configured", "agents": provider["remote_agents"],
                          "provider": provider["name"],
                          "text": f"{provider['name']}{where} keeps {what} off this computer for "
                                  f"{_names(provider['remote_agents'])}."})
    receipts = (atmem.get("receipts") or {})
    atmem_agents = sorted({names.get(r["agent"], r["agent"]) for r in live if r["provider"] == "AtMem"})
    if atmem_agents:
        on = bool(receipts.get("enabled"))
        items.append({"kind": "audit_trail", "label": "observed" if atmem["present"] else "unknown",
                      "agents": atmem_agents, "provider": "AtMem", "enabled": on,
                      "text": f"AtMem receipts are {'on' if on else 'off'}: reads and writes by {_names(atmem_agents)} "
                              f"{'are' if on else 'are not'} recorded and signed."})
    others = sorted({r["provider"] for r in live if r["provider"] and r["provider"] != "AtMem" and r["kind"] == "memory"})
    if others:
        items.append({"kind": "audit_trail", "label": "unknown", "agents": [], "provider": _names(others),
                      "enabled": None, "text": f"No local record of reads and writes exists for {_names(others)}; "
                                               "the provider may keep its own."})
    gateway = [r for r in live if r["gateway"]]
    if gateway:
        direct = sorted({names.get(r["agent"], r["agent"]) for r in live
                         if r["provider"] != "AtMem" and r["kind"] in ("memory", "vector store")})
        if direct:
            items.append({"kind": "outside_gateway", "label": "configured", "agents": direct,
                          "text": f"{_names(direct)} also connect to memory directly, not through the AtMem gateway."})
    local = [s["where"] for s in report["stores"]]
    runners = sorted(a["name"] for a in found["agents"] if a["runs_commands"])
    if local and runners:
        items.append({"kind": "local_files_reachable", "label": "unknown", "agents": runners,
                      "text": f"Agents that run commands ({_plural(len(runners), 'agent')}) can read local memory folders "
                              f"directly ({', '.join(local[:4])}{' …' if len(local) > 4 else ''}); "
                              "whether they do is not recorded."})
    if found["environment_keys"]:
        variables = [k["variable"] for k in found["environment_keys"]]
        items.append({"kind": "environment_keys", "label": "configured", "agents": runners,
                      "text": f"This terminal has {', '.join(variables)} set, so an agent started here could reach "
                              f"{_names(sorted({k['provider'] for k in found['environment_keys']}))} without any MCP settings."})
    shared: dict[str, list[str]] = {}
    for agent in found["agents"]:
        for item in agent["instructions"]:
            shared.setdefault(item["where"], []).append(agent["name"])
    for where, agents in sorted(shared.items()):
        if len(agents) > 1:
            items.append({"kind": "shared_instructions", "label": "observed", "agents": agents,
                          "text": f"{where} is read by {_names(agents)}."})


# ------------------------------------------------------------------ table rows
def _agent_row(agent: dict[str, Any], found: dict[str, Any], atmem: dict[str, Any], names: dict[str, str],
               by_id: dict[int, dict[str, Any]], report: dict[str, Any]) -> dict[str, Any]:
    own = [by_id[i] for i in agent["connections"]]
    memory_servers = [c for c in own if c["provider"]]
    plugins = [p for p in agent["plugins"] if not p["builtin"]]
    providers = list(dict.fromkeys([c["provider"] + ("" if c["status"] == "on" else " (off)") for c in memory_servers]
                                   + [p["provider"] for p in plugins]))
    live = {c["provider"] for c in memory_servers if c["status"] == "on"} | {p["provider"] for p in plugins}
    memory = []
    if providers:
        memory.append(", ".join(providers))
    native: dict[str, int] = {}
    for item in agent["native_memory"]:
        native[item["kind"]] = native.get(item["kind"], 0) + item["files"]
    memory += [f"{kind}: {_plural(n, 'file')}" for kind, n in native.items()]
    if agent["instructions"]:
        memory.append("instructions: " + _plural(sum(i["files"] for i in agent["instructions"]), "file"))
    retrieval = []
    if "AtMem" in live:
        retrieval.append(f"AtMem {atmem.get('retrieval') or 'unknown'}" if atmem["present"] else "AtMem (no store found)")
    others = sorted(live - {"AtMem"})
    if others:
        retrieval.append(f"by {others[0]}" if len(others) == 1 else f"by {len(others)} providers")
    if native or agent["instructions"]:
        retrieval.append("files loaded at start")
    gov = []
    if "AtMem" in live:
        gov.append("receipts " + ("on" if (atmem.get("receipts") or {}).get("enabled") else "off"))
        identities = {c["identity"] for c in memory_servers if c["provider"] == "AtMem"}
        if identities:
            gov.append("own identity" if identities == {"own identity"} else "reported name only")
    remote = [c for c in memory_servers if c["location"] == "leaves this machine" and c["status"] == "on"
              and c["kind"] != "context"]
    if remote:
        gov.append("remote: " + ", ".join(dict.fromkeys(c["provider"] for c in remote)))
    peers = sorted({names.get(p, p) for c in own for p in c.get("shared_key_with", []) if p != agent["key"]})
    if peers:
        gov.append("shared key with " + _names(peers))
    elif any(c.get("shared_key_with") for c in own):
        gov.append("one key, several connections")
    if any(c["has_key"] and not c["tools_limited"] and c["provider"] not in (None, "AtMem") for c in memory_servers):
        gov.append("full-access key")
    if live - {"AtMem"} and "AtMem" not in live:
        gov.append("no local audit trail")
    elif not live and (native or agent["instructions"]):
        gov.append("files only, no audit trail")
    return {**agent, "memory": memory or ["none found"], "providers": providers,
            "retrieval": retrieval or ["none"], "governance": gov or ["nothing to report"],
            "other_tools": sum(1 for c in own if not c["provider"])}


# ------------------------------------------------------------------ attention
def attention(report: dict[str, Any], found: dict[str, Any], atmem: dict[str, Any], names: dict[str, str]) -> None:
    items = report["attention"]

    def add(kind: str, text: str, command: str | None = None, label: str = "observed") -> None:
        items.append({"kind": kind, "text": text, "command": command, "label": label})

    history = atmem.get("history") or {}
    enabled = set(history.get("enabled_hosts") or [])
    from atmem.history.adapters import CONNECTABLE

    unindexed = []
    for agent in report["agents"]:
        host = agent.get("history_host")
        count = agent["sessions"]["files"]
        if not host or not count or host not in CONNECTABLE:
            continue
        connected = "AtMem" in [p.replace(" (off)", "") for p in agent["providers"]]
        if host not in enabled:
            unindexed.append((agent["name"], host, count))
        elif not connected:
            add("history_not_connected", f"{agent['name']}'s sessions are indexed, but {agent['name']} is not "
                                         "connected to search them.", f"atmem history connect {host} --apply")
    if len(unindexed) == 1:
        name, host, count = unindexed[0]
        add("history_not_indexed", f"{name} has {_plural(count, 'past session')} that no agent can search.",
            f"atmem history enable {host}")
    elif unindexed:
        total = sum(count for *_, count in unindexed)
        add("history_not_indexed", f"{_names([n for n, *_ in unindexed])} have {total:,} past sessions "
                                   "that no agent can search.",
            "atmem history enable " + " ".join(host for _, host, _ in unindexed))
    if atmem["present"]:
        semantic = atmem.get("semantic") or {}
        if semantic.get("configured_but_inactive"):
            add("semantic_inactive", "AtMem has an embedding model configured, but recall is not using it.",
                "atmem semantic status")
        elif (atmem.get("retrieval") or "lexical").startswith("lexical") and (atmem.get("store") or {}).get("exists"):
            add("semantic_not_set_up", "AtMem recall matches words only; meaning-based search is not set up.",
                "atmem semantic setup")
        if not (atmem.get("receipts") or {}).get("enabled"):
            add("receipts_off", "AtMem receipts are off, so nobody can check which agent saw which memory.",
                "atmem receipts on")
    for item in report["governance"]:
        kind = item["kind"]
        if kind == "shared_store_without_identity":
            add(kind, item["text"], "set ATMEM_AGENT_ID in each agent's AtMem server settings", item["label"])
        elif kind == "shared_key":
            add(kind, item["text"], f"give each agent its own {item['provider']} key", item["label"])
        elif kind == "unrestricted_key":
            add(kind, item["text"], f"allow only the {item['provider']} tools each agent needs", item["label"])
        elif kind == "outside_gateway":
            add(kind, item["text"], "route these connections through atmem gateway", item["label"])
    health = (report.get("health") or {}).get("atmem") or {}
    if health.get("available"):
        if health.get("exact_duplicates") or health.get("near_duplicates"):
            add("duplicates", f"AtMem holds {_plural(health['exact_duplicates'] + health['near_duplicates'], 'duplicate memory', 'duplicate memories')}.",
                "atmem list")
        if health.get("conflicting_facts"):
            add("conflicts", f"{_plural(health['conflicting_facts'], 'fact')} in AtMem "
                             f"{'has' if health['conflicting_facts'] == 1 else 'have'} more than one active value.",
                "atmem list")
        if health.get("expired_but_active"):
            n = health["expired_but_active"]
            add("expired", f"{_plural(n, 'memory', 'memories')} {'has' if n == 1 else 'have'} passed "
                           f"{'its' if n == 1 else 'their'} expiry date and {'is' if n == 1 else 'are'} still active.",
                "atmem forget RECORD_ID")
        held = (health.get("quarantined") or 0) + (health.get("held_from_retrieval") or 0)
        if held:
            add("held", f"{_plural(held, 'memory', 'memories')} {'is' if held == 1 else 'are'} held after an incident.",
                "atmem incident release INCIDENT_ID")
        coverage = health.get("embedding_coverage") or {}
        if coverage.get("model_vectors") and coverage.get("share", 1) < 0.95:
            add("coverage", f"Only {round(coverage['share'] * 100)}% of active memories have an embedding.",
                "atmem semantic rebuild")
    if found["skipped"]:
        add("unreadable_settings", f"{_plural(len(found['skipped']), 'settings file')} could not be read "
                                   "(see the details with --json).", None, "unknown")
    items.sort(key=lambda item: PRIORITY.index(item["kind"]) if item["kind"] in PRIORITY else len(PRIORITY))


PRIORITY = ("shared_key", "unrestricted_key", "shared_store_without_identity", "outside_gateway", "receipts_off",
            "held", "conflicts", "semantic_inactive", "semantic_not_set_up", "history_not_connected",
            "history_not_indexed", "duplicates", "expired", "coverage", "unreadable_settings")


def public(report: dict[str, Any]) -> dict[str, Any]:
    """The report as printed or saved: no paths used only for the self-check."""
    return {key: value for key, value in report.items() if not key.startswith("_")}


def default_projects() -> list[Path]:
    return [Path(os.getcwd())]
