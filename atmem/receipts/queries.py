"""Subject-scoped timeline, B2 reachability, and owner-only retrieval holds."""

import json
import uuid

from .bundle import verified


def describe(journal, row):
    return {**dict(row), "title": journal.title(row)}


def timeline(journal, subject, since=0, agent=None, receipt_id=None, limit=None):
    sql = """SELECT r.*,g.public FROM receipts r JOIN gateways g ON g.stream=r.stream
             WHERE subject=? AND t>=?"""
    params = [subject, since]
    if agent:
        sql += " AND agent=?"
        params.append(agent)
    if receipt_id:
        sql += " AND id=?"
        params.append(receipt_id)
    sql += " ORDER BY t DESC,r.rowid DESC"
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    results = []
    for row in journal.db.execute(sql, params):
        signed = json.loads(row["signed"])
        commits = json.loads(row["leaves"])
        if row["op"] == "write":
            commits.append(signed["receipt"]["written_commit"])
        results.append(
            {
                "id": row["id"],
                **signed,
                "verified": verified(row),
                "items": [
                    describe(
                        journal,
                        journal.db.execute(
                            "SELECT record,title,commitment,kind FROM items WHERE subject=? AND commitment=?",
                            (subject, c),
                        ).fetchone(),
                    )
                    for c in commits
                ],
            }
        )
    return results


def failure_count():
    from atmem.home.layout import resolve_home

    from atmem.show import agent_homes, main_home

    home = resolve_home()
    homes = [home, *(agent_homes(home) if main_home(home) == home else [])]
    paths = [root / "receipts/failures" for root in homes]
    return sum(path.stat().st_size for path in paths if path.exists())


def overview(scopes, connected):
    """One status for several memory files: ``scopes`` pairs each journal with its subjects (None: all)."""
    from datetime import datetime

    midnight = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    count, agents, heads, pending, witnessed, errors = 0, set(), [], 0, 0, []
    for journal, subjects in scopes:
        for subject, agent in journal.db.execute("SELECT subject,agent FROM receipts WHERE t>=?", (midnight,)):
            if subjects is None or subject in subjects:
                count += 1
                agents.add(agent)
        heads += [json.loads(row[0])["sth"] for row in journal.db.execute(
            "SELECT head FROM heads h WHERE size>0 AND size=(SELECT MAX(size) FROM heads WHERE stream=h.stream)")]
        for state in journal.db.execute("SELECT * FROM streams"):
            pending += state["seq"] - state["uploaded"]
            witnessed = max(witnessed, state["witnessed"] or 0)
            errors += [state["sync_error"]] if state["sync_error"] else []
    return {
        "enabled": all(journal.enabled() for journal, _ in scopes),
        "receipts_today": count,
        "agents_seen_today": len(agents),
        "last_tree_head": max(heads, key=lambda head: head["t"], default=None),
        "issuance_failures": failure_count(),
        "cloud": {"connected": connected, "pending": pending if connected else 0,
                  "last_witnessed_size": witnessed, "error": errors[0] if errors else None},
        "local_days": scopes[0][0].days,
        "memory_files": len(scopes),
    }


def status(journal, subject, connected):
    from datetime import datetime

    midnight = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    count, agents = journal.db.execute(
        "SELECT COUNT(*),COUNT(DISTINCT agent) FROM receipts WHERE subject=? AND t>=?", (subject, midnight)
    ).fetchone()
    head = journal.db.execute(
        "SELECT head FROM heads WHERE stream=? ORDER BY size DESC LIMIT 1", (journal.stream,)
    ).fetchone()
    state = journal.state()
    return {
        "enabled": journal.enabled(),
        "receipts_today": count,
        "agents_seen_today": agents,
        "last_tree_head": json.loads(head[0])["sth"] if head else None,
        "issuance_failures": failure_count(),
        "cloud": {
            "connected": connected,
            "pending": state["seq"] - state["uploaded"] if connected else 0,
            "last_witnessed_size": state["witnessed"],
            "error": state["sync_error"],
        },
        "local_days": journal.days,
    }


def _history_turn(turn_id):
    """A session-history turn by its ht_ id, or None when there is no index or no such turn."""
    try:
        from atmem.incidents.respond import open_history

        history = open_history()
        if history is None:
            return None
        try:
            turn = history.turn(turn_id)
            if turn is not None:
                turn["ref"] = history.ref_for(turn["host"], turn["native_id"], turn["seq"])
                turn["facts"] = [f["record_id"] for f in history.facts_for([turn_id])]
            return turn
        finally:
            history.close()
    except Exception:  # noqa: BLE001 - a trace never fails because the history index is unavailable
        return None


def resolve(journal, subject, query, store=None):
    if not query.strip():
        return []
    if query.startswith("ht_"):
        # A past-session turn: receipts name it by its turn id.
        row = journal.db.execute(
            "SELECT * FROM items WHERE subject=? AND record=? LIMIT 1", (subject, query)
        ).fetchone()
        if row:
            return [{"id": query, "title": journal.title(row)}]
        turn = _history_turn(query)
        return [{"id": query, "title": turn["content"][:80]}] if turn else []
    if store is not None:
        exact = store.get_record(subject, query)
        if exact:
            return [{"id": query, "title": exact["content"][:80]}]
    exact = journal.db.execute(
        "SELECT * FROM items WHERE subject=? AND record=? LIMIT 1", (subject, query)
    ).fetchone()
    if exact:
        return [{"id": query, "title": journal.title(exact)}]
    rows = journal.db.execute(
        "SELECT record,title,commitment FROM items WHERE subject=? ORDER BY rowid DESC", (subject,)
    )
    names: dict[str, str] = {}
    for row in rows:
        names.setdefault(row["record"], journal.title(row))
    if store is not None:
        for row in store.list_records(subject):
            names[row["id"]] = row["content"]
    if query in names:
        return [{"id": query, "title": names[query][:80]}]
    return [
        {"id": rid, "title": title[:80]}
        for rid, title in names.items()
        if query.casefold() in title.casefold()
    ]


def trace(journal, subject, record, store=None):
    db = journal.db
    commits = [
        r[0]
        for r in db.execute("SELECT commitment FROM items WHERE subject=? AND record=?", (subject, record))
    ]
    if store is not None:
        row = store.get_record(subject, record)
        if row and isinstance(row.get("content"), str):
            from .extract import record_item

            current = record_item(row).commitment(journal.secret, subject)
            if current not in commits:
                commits.append(current)
    depths = dict.fromkeys(commits, 0)
    exposed: dict[tuple[str, ...], int] = {}
    agents: dict[str, dict] = {}
    actions: list[dict] = []
    notes: dict[str, dict] = {}
    first = db.execute(
        """SELECT r.t,r.rowid FROM items i JOIN exposures e USING(commitment)
        JOIN receipts r ON r.id=e.receipt WHERE i.subject=? AND i.record=? AND r.subject=i.subject AND r.op='read'
        ORDER BY r.t,r.rowid LIMIT 1""",
        (subject, record),
    ).fetchone()
    rows = (
        db.execute(
            "SELECT r.*,g.public FROM receipts r JOIN gateways g USING(stream) WHERE subject=? AND (t,r.rowid)>=(?,?) ORDER BY t,r.rowid LIMIT 50001",
            (subject, first[0], first[1]),
        )
        if first
        else ()
    )
    truncated = False
    for index, row in enumerate(rows):
        if index == 50000:
            truncated = True
            break
        r = json.loads(row["signed"])["receipt"]
        scope = (r["workspace"], row["agent"], row["session"])
        if row["op"] == "read":
            matched = [depths[c] for c in json.loads(row["leaves"]) if c in depths]
            if not matched:
                continue
            if not verified(row):
                raise ValueError("invalid receipt encountered during trace")
            exposed[scope + (row["pack"],)] = min(matched)
            actions.append(
                {
                    "id": row["id"],
                    "gatewayKeyId": r["gateway_key_id"],
                    "seq": r["seq"],
                    "requestId": r["request_id"],
                    "agentId": row["agent"],
                    "t": row["t"],
                    "tool": r["tool"],
                }
            )
            agent = agents.setdefault(
                row["agent"], {"agentId": row["agent"], "exposures": 0, "firstSeen": row["t"]}
            )
            agent.update(exposures=agent["exposures"] + 1, lastSeen=row["t"])
        elif row["op"] == "write":
            parents = [exposed[scope + (p,)] for p in r["derived_from"] if scope + (p,) in exposed]
            if parents:
                if not verified(row):
                    raise ValueError("invalid receipt encountered during trace")
                c = r["written_commit"]
                depth = min(parents) + 1
                depths[c] = min(depths.get(c, depth), depth)
                item = db.execute(
                    "SELECT record,title,kind,commitment FROM items WHERE subject=? AND commitment=?",
                    (subject, c),
                ).fetchone()
                if item["kind"] == "record":
                    notes.setdefault(
                        c,
                        {
                            **describe(journal, item),
                            "writtenCommit": c,
                            "agentId": row["agent"],
                            "t": row["t"],
                            "depth": depth,
                        },
                    )
    extra = {}
    if record.startswith("ht_"):
        turn = _history_turn(record)
        if turn is not None:
            extra["historyTurn"] = {"ref": turn["ref"], "host": turn["host"], "kind": turn["kind"],
                                    "ts": turn["ts"], "facts": turn["facts"]}
    return {
        **extra,
        "record": record,
        "commits": commits,
        "agents": list(agents.values()),
        "actions": actions,
        "derivedNotes": list(notes.values()),
        "firstSeen": actions[0]["t"] if actions else None,
        "lastSeen": actions[-1]["t"] if actions else None,
        "hopDepth": max(depths.values(), default=0),
        "truncated": truncated,
    }


def holds(memory, subject, *, result=None, include_source=False, release=None, trace=None):
    """Keep overlapping trace holds and external exclusions independent."""
    from atmem.store.postgres import PostgreSQLStore

    tid = release or trace or uuid.uuid4().hex
    ids = (
        []
        if release
        else list(
            dict.fromkeys(
                [
                    n["record"]
                    for n in result["derivedNotes"]
                    if n.get("record") and n["record"] != result["record"]
                ]
                + ([result["record"]] if include_source else [])
            )
        )
    )
    if isinstance(memory, PostgreSQLStore):
        changed = memory.trace_holds(subject, ids, tid, release=bool(release))
        return {"trace_id": tid, "changed": changed, "released": bool(release)}
    store = memory.store
    changed = []
    with store.transaction(immediate=True):
        db = store._conn
        db.execute("""CREATE TABLE IF NOT EXISTS receipt_trace_holds(subject TEXT, record TEXT, trace TEXT,
                   PRIMARY KEY(subject,record,trace))""")
        if release:
            ids = [
                r[0]
                for r in db.execute(
                    "SELECT record FROM receipt_trace_holds WHERE subject=? AND trace=?", (subject, tid)
                )
            ]
        for rid in ids:
            record = store.get_record(subject, rid)
            existing = db.execute(
                "SELECT reason FROM retrieval_exclusions WHERE subject_id=? AND record_id=?", (subject, rid)
            ).fetchone()
            if release:
                db.execute(
                    "DELETE FROM receipt_trace_holds WHERE subject=? AND record=? AND trace=?",
                    (subject, rid, tid),
                )
            if not record or record["status"] != "active":
                continue
            if release:
                if existing and existing[0] == "trace:" + tid:
                    other = db.execute(
                        "SELECT trace FROM receipt_trace_holds WHERE subject=? AND record=? LIMIT 1",
                        (subject, rid),
                    ).fetchone()
                    memory.set_retrieval_excluded(
                        subject, rid, bool(other), reason="trace:" + (other[0] if other else tid)
                    )
                    if not other:
                        changed.append(rid)
            else:
                db.execute("INSERT OR IGNORE INTO receipt_trace_holds VALUES(?,?,?)", (subject, rid, tid))
                if not existing:
                    memory.set_retrieval_excluded(subject, rid, True, reason="trace:" + tid)
                    changed.append(rid)
    return {"trace_id": tid, "changed": changed, "released": bool(release)}
