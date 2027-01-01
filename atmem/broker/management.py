"""Opt-in workspace management. Never select record bodies or key digests for upload."""

import hashlib
import json
import re
import uuid

from .core import GROUP, RIGHTS, Refused


def _agents(b, space):
    rows = b._all("SELECT name,member_of,can_read,can_write,can_share,can_admin FROM broker_agents "
                  "WHERE workspace=? AND key_sha256 IS NOT NULL ORDER BY name LIMIT 101", space)
    blocks = b._all("SELECT agent,target FROM broker_blocks WHERE workspace=? ORDER BY target", space)
    if len(rows) > 100 or len(blocks) > 500:
        raise ValueError("dashboard supports up to 100 active agents and 500 blocks")
    return [{"name": r["name"], "group": r["member_of"], "rights": sorted(k for k in RIGHTS if r["can_" + k]),
             "blocks": [t["target"] for t in blocks if t["agent"] == r["name"]]} for r in rows]


def _snapshot(b, space):
    agents = _agents(b, space)
    version = hashlib.sha256(json.dumps(agents, sort_keys=True).encode()).hexdigest()
    rows = b._all("SELECT d.receipt,d.agent,d.attempts,d.confirmed,d.last_at FROM broker_deliveries d "
                  "JOIN broker_records r ON r.receipt=d.receipt WHERE r.workspace=? AND r.body IS NOT NULL "
                  "ORDER BY d.last_at DESC LIMIT 101", space)
    late = b._clock() - b.retry_after
    deliveries = [{"receipt": r["receipt"], "agent": r["agent"], "attempts": r["attempts"],
                   "state": "acknowledged" if r["confirmed"] else
                   "failed" if r["attempts"] >= b.tries and r["last_at"] <= late else "delivered"}
                  for r in rows[:100]]
    from .postgres import PostgresBroker
    pg = isinstance(b, PostgresBroker)
    replicas = b._one("SELECT count(*) AS n FROM pg_stat_replication WHERE sync_state IN ('sync','quorum') "
                      "AND state='streaming'")["n"] if pg else None
    return {"agents": agents, "version": version, "deliveries": deliveries, "more": len(rows) > 100,
            "backend": "postgres" if pg else "sqlite", "replicas": replicas}


def _apply(b, space, command, current):
    if command["version"] != current["version"]:
        return "stale"
    agent = command["agent"]
    old = next((a for a in current["agents"] if a["name"] == agent), None)
    if not old:
        return "stale"
    if command["action"] == "recover":
        receipt = command["receipt"]
        if not any(r["receipt"] == receipt and r["agent"] == agent and r["state"] == "failed"
                   for r in current["deliveries"]):
            return "stale"
        from .core import MAY_READ
        if not b._one(f"SELECT 1 FROM broker_records r JOIN broker_agents a ON a.workspace=r.workspace "
                      f"WHERE r.workspace=? AND r.receipt=? AND a.name=? AND ({MAY_READ})", space, receipt, agent):
            return "refused"
        b._db.execute("DELETE FROM broker_deliveries WHERE receipt=? AND agent=?", (receipt, agent))
    elif command["action"] == "update":
        group, rights, blocks = command["group"], command["rights"], command["blocks"]
        if (group is not None and not GROUP.fullmatch(group)) or not isinstance(rights, list) or set(rights) - RIGHTS:
            raise ValueError("invalid broker rights or group")
        if not isinstance(blocks, list) or len(set(blocks)) != len(blocks) or any(not GROUP.fullmatch(g) for g in blocks):
            raise ValueError("invalid blocks")
        if sum(len(a["blocks"]) for a in current["agents"] if a != old) + len(blocks) > 500:
            return "refused"
        if group != old["group"]:
            b._db.execute("UPDATE broker_agents SET member_of=?,member_since=? WHERE workspace=? AND name=?",
                          (group, b._last_seq(space), space, agent))
        b._db.execute("UPDATE broker_agents SET can_read=?,can_write=?,can_share=?,can_admin=? "
                      "WHERE workspace=? AND name=?",
                      (*(int(k in rights) for k in ("read", "write", "share", "admin")), space, agent))
        b._db.executemany("DELETE FROM broker_blocks WHERE workspace=? AND agent=? AND target=?",
                          [(space, agent, g) for g in set(old["blocks"]) - set(blocks)])
        b._db.executemany("INSERT INTO broker_blocks VALUES (?,?,?)", [(space, agent, g) for g in set(blocks) - set(old["blocks"])])
    else:
        return "refused"
    return "applied"


def sync(b, space, client, workspace_id, *, allow_changes=False):
    if not re.fullmatch("[a-f0-9]{32}", workspace_id):
        raise ValueError("a connected AtMem.ai workspace is required")
    url = f"/v1/workspaces/{workspace_id}/broker"
    with b._change():
        b._last_seq(space)
        b._db.execute("CREATE TABLE IF NOT EXISTS broker_links (workspace TEXT PRIMARY KEY, remote TEXT NOT NULL, "
                      "instance TEXT UNIQUE NOT NULL, last_id TEXT, result TEXT)")
        b._db.execute("INSERT INTO broker_links VALUES (?,?,?,NULL,NULL) ON CONFLICT DO NOTHING",
                      (space, workspace_id, uuid.uuid4().hex))
        link = b._one("SELECT * FROM broker_links WHERE workspace=?", space)
        if link["remote"] != workspace_id:
            raise Refused("broker is linked to a different workspace")
        state = _snapshot(b, space)
    def report(snapshot, last, result):
        payload = dict(snapshot=snapshot, instance=link["instance"], lastId=last, result=result,
                       managed=allow_changes)
        if len(json.dumps(payload).encode()) > 180000:
            raise ValueError("broker metadata exceeds dashboard limit")
        return client.request(url, method="POST", body=payload)
    command = report(state, link["last_id"], link["result"]).get("pending")
    if not command or not allow_changes:
        return {"agents": len(state["agents"]), "pending": bool(command)}
    with b._change():
        latest = b._one("SELECT last_id FROM broker_links WHERE workspace=?", space)
        if latest["last_id"] != link["last_id"] or command["id"] == latest["last_id"]:
            return {"pending": True}
        result = _apply(b, space, command, _snapshot(b, space))
        b._db.execute("UPDATE broker_links SET last_id=?,result=? WHERE workspace=?", (command["id"], result, space))
        state = _snapshot(b, space)
    report(state, command["id"], result)
    return {"agents": len(state["agents"]), "result": result}
