"""``atmem show ID``: the memory behind an Activity row, and which agents had it."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
import sqlite3

from atmem.home.layout import resolve_home


def main_home(home: Path | None = None) -> Path:
    base = home or resolve_home()
    # An agent's own home sits inside the main one: <home>/agents/<workspace>/agent-…
    return base.parent.parent.parent if base.parent.parent.name == "agents" else base


def databases(home: Path | None = None) -> list[Path]:
    """Every local memory file: one per atmem.ai workspace, then the personal one."""
    base = main_home(home)
    found = [*sorted((base / "memory").glob("*/memories.db")), base / "memory" / "memories.db", base / "memories.db"]
    return [path for path in found if path.is_file()]


def memory_files() -> list[Path]:
    """The memory files a command with no database given is about: ``ATMEM_DB``, or every one on this computer."""
    from atmem.memory import default_database_path

    return [default_database_path()] if os.environ.get("ATMEM_DB") else databases() or [default_database_path()]


def agent_homes(home: Path | None = None) -> list[Path]:
    """The own AtMem Home of every agent set up from atmem.ai."""
    return sorted(path for path in (main_home(home) / "agents").glob("*/agent-*") if path.is_dir())


def locate(record: str | None = None, *, incident: str | None = None, db: str | None = None) -> tuple[str, str] | None:
    """The memory file and scope that hold a record, or an incident's holds. None when neither is here.

    Looks in every memory file on this computer, or only in ``db``. A file that could not be opened is reported
    when nothing was found, so a busy file is never mistaken for a memory that does not exist.
    """
    from atmem.memory import Memory

    queries = ([("SELECT subject_id FROM records WHERE id=?", record)] if record else
               [("SELECT subject FROM receipt_trace_holds WHERE trace=?", incident),
                ("SELECT subject FROM incident_freezes WHERE incident=?", incident)])
    unread: list[str] = []
    for path in [Path(db)] if db else databases():
        if not path.is_file():
            continue
        try:
            memory = Memory(str(path), auto_vectors=False)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
            unread.append(f"{path}: {error}")
            continue
        try:
            for sql, value in queries:
                try:
                    row = memory.store._conn.execute(sql, (value,)).fetchone()
                except sqlite3.OperationalError:  # That table is created by the first incident.
                    continue
                if row is not None:
                    return str(path), row[0]
        finally:
            memory.close()
    if unread:
        raise RuntimeError("not found, but these memory files could not be opened: " + "; ".join(unread))
    return None


def _clock(value) -> str:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000).strftime("%d %b %Y %H:%M")
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone().strftime("%d %b %Y %H:%M")
    except ValueError:
        return str(value)


def _agent(value: str) -> str:
    return str(value or "unknown").removeprefix("agent:")


def _people(journal, subject: str, record: str) -> list[dict]:
    """Who saved and who received this record, oldest first, from local receipts."""
    rows = journal.db.execute(
        """SELECT DISTINCT r.id,r.t,r.agent,r.op,r.signed FROM items i JOIN receipts r ON r.subject=i.subject
           LEFT JOIN exposures e ON e.receipt=r.id AND e.commitment=i.commitment
           WHERE i.subject=? AND i.record=? AND (e.commitment IS NOT NULL OR r.op='write') ORDER BY r.t""",
        (subject, record)).fetchall()
    import json

    commits = {row[0] for row in journal.db.execute(
        "SELECT commitment FROM items WHERE subject=? AND record=?", (subject, record))}
    events = []
    for row in rows:
        receipt = json.loads(row["signed"])["receipt"]
        if row["op"] == "write" and receipt.get("written_commit") not in commits:
            continue
        events.append({"at": row["t"], "agent": _agent(row["agent"]), "action": "saved" if row["op"] == "write" else "received",
                       "tool": receipt.get("tool")})
    return events


def find(record: str, *, database: str | None = None) -> dict:
    """Look one record up in every local memory file. Raises LookupError when it is not here."""
    from atmem.memory import Memory
    from atmem.receipts.journal import Journal

    if not record.startswith("rec_"):
        from atmem.history.api import HistoryService

        service = HistoryService()
        try:
            return {"kind": "chat", "id": record, **service.read(record, before=0, after=0, full=True)}
        except (ValueError, KeyError) as error:
            raise LookupError(str(error)) from None
        finally:
            service.close()
    paths = [Path(database).expanduser()] if database else databases()
    unreadable = []
    for path in paths:
        try:
            memory = Memory(str(path), auto_vectors=False)
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
            unreadable.append(f"{path}: {error}")
            continue
        try:
            row = memory.store._conn.execute("SELECT subject_id FROM records WHERE id=?", (record,)).fetchone()
            if row is None:
                continue
            subject = row[0]
            value = memory.store.get_record(subject, record)
            journal = Journal(str(path))
            try:
                events = _people(journal, subject, record)
            finally:
                journal.db.close()
            blocked = memory.store._conn.execute(
                "SELECT 1 FROM retrieval_exclusions WHERE subject_id=? AND record_id=?", (subject, record)).fetchone() is not None
            workspace = path.parent.name if len(path.parent.name) == 32 else None
            return {"kind": "memory", "id": record, "text": value.get("content"), "status": value.get("status"), "blocked": blocked,
                    "saved_at": value.get("created_at"), "scope": subject, "workspace_id": workspace,
                    "database": str(path), "events": events}
        finally:
            memory.close()
    raise LookupError("not on this computer" + ("; could not open " + "; ".join(unreadable) if unreadable else ""))


def render(value: dict) -> str:
    if value["kind"] == "chat":
        turns = value.get("turns") or []
        return "\n".join(["Past chat " + value["id"], *(f"  {turn.get('ts', '')}  {turn.get('role') or turn.get('kind', '')}: {turn.get('content', '')}" for turn in turns)])
    text = value["text"] or "(the text was deleted)"
    lines = [f"Memory {value['id']}", "", f"  {text}", "",
             f"  Status:     {'blocked: agents no longer get it' if value['blocked'] else 'in use' if value['status'] == 'active' else value['status']}",
             f"  Saved:      {_clock(value['saved_at'])}"]
    if value["workspace_id"]:
        lines.append(f"  Workspace:  {value['workspace_id']}")
    lines += ["", "Who had it"]
    if value["events"]:
        lines += [f"  {_clock(event['at'])}  {event['agent']:<16} {'saved it' if event['action'] == 'saved' else 'received it (' + str(event['tool']) + ')'}"
                  for event in value["events"]]
        lines.append("  Received means the agent was given the memory, not that it used it in an answer.")
    else:
        lines.append("  No record of this on this computer.")
    if value["text"]:
        lines += ["", "If this memory is wrong or malicious"]
        if not value["blocked"]:
            lines += [f"  See how far it spread:  atmem incident open --record {value['id']}",
                      f"  Block it everywhere:    atmem incident open --record {value['id']} --contain"]
            lines.append(f"  Correct it:             atmem edit {value['id']} \"the right text\"")
        lines.append(f"  Forget it for good:     atmem forget {value['id']}")
    return "\n".join(lines)


def run(args) -> int:
    import json
    import sys

    try:
        value = find(args.record, database=args.db)
    except LookupError as error:
        print(f"{args.record} is {error}. Run this on the computer that holds the memory: where the agent saved it, or where atmem serve runs." if str(error).startswith("not on")
              else f"{args.record}: {error}", file=sys.stderr)
        return 1
    print(json.dumps(value, indent=2, ensure_ascii=False, default=str) if args.json else render(value))
    return 0
