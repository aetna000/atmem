"""The local dashboard: what atmem.ai shows about your agents, plus the memory text, which never leaves here.

``atmem dashboard`` serves it on loopback. It covers every memory file on this computer: personal memory and one
per atmem.ai workspace. The console (``atmem init``) serves the same page at ``/agents`` behind its own sign-in.
"""
from __future__ import annotations

from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Any
from urllib.parse import parse_qs, urlsplit

from atmem.local_api import LocalMemories, NotFound, workspace_of
from atmem.show import agent_homes, databases, locate

ACTIVITY = 300
MAX_BODY = 262_144
DID = {"add_memory": "saved", "memory_remember": "saved", "update_memory": "corrected", "forget_memory": "forgot",
       "delete_memory": "forgot", "memory_forget": "forgot", "list_memories": "listed", "memory_list": "listed",
       "get_profile": "read the profile", "memory_get_record": "opened"}
FONTS = ("dm-sans-latin-wght-normal.woff2", "manrope-latin-wght-normal.woff2")


def page() -> bytes:
    return files("atmem.control").joinpath("assets/local.html").read_bytes()


def font(name: str) -> bytes:
    return files("atmem.control").joinpath("assets/fonts/" + name).read_bytes()


def _activity(path: Path) -> list[dict]:
    from atmem.receipts.journal import Journal
    from atmem.receipts.queries import timeline

    journal = Journal(str(path))
    try:
        rows = []
        for (subject,) in journal.db.execute("SELECT DISTINCT subject FROM receipts").fetchall():
            for row in timeline(journal, subject, limit=ACTIVITY):
                receipt = row["receipt"]
                refused = receipt["op"] == "deny"
                rows.append({"id": row["id"], "at": receipt["t_gateway"], "agent": receipt["agent_id"].removeprefix("agent:"),
                             "did": "was refused" if refused else DID.get(receipt["tool"], "searched" if receipt["op"] == "read" else "changed"),
                             "tool": receipt["tool"], "workspace": workspace_of(path), "verified": row["verified"],
                             "records": [{"id": item["record"], "title": item["title"]} for item in row["items"]]})
        return rows
    finally:
        journal.db.close()


def _elsewhere() -> list[dict]:
    """Agents here whose memory is on another computer (``atmem join``)."""
    found = []
    for home in agent_homes():
        try:
            link = json.loads((home / "config" / "network.json").read_text(encoding="utf-8"))
            found.append({"name": str(link["name"]), "address": str(link["address"])})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def overview() -> dict[str, Any]:
    from atmem.receipts.journal import switched_off

    workspaces, memories, activity, problems = [], [], [], []
    connected = {home.parent.name for home in agent_homes() if (home / "config/governance/connection.json").is_file()}
    with LocalMemories(auto_vectors=False) as local:
        for path in databases():
            name = workspace_of(path)
            try:
                rows = local.rows(path)
                activity += _activity(path)
            except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
                problems.append(f"{path}: {error}")
                continue
            memories += rows
            workspaces.append({"id": name, "memories": len(rows), "atmem_ai": name in connected})
    from atmem.local_connect import agents, installed, workspaces as named
    from atmem.network import Agents, network_folder

    names = named()
    for row in workspaces:
        row["name"] = names.get(row["id"])
    remote = [{"name": name, "joined": entry["joined"]} for name, entry in sorted(Agents(network_folder()).read().items())
              if entry.get("key")]
    activity.sort(key=lambda row: -row["at"])
    memories.sort(key=lambda row: str(row["created_at"]), reverse=True)
    return {"workspaces": workspaces, "memories": memories, "activity": activity[:ACTIVITY], "problems": problems,
            "elsewhere": _elsewhere(), "agents": agents(), "installed": installed(), "network": remote, "recording": not switched_off(),
            "days": int(os.getenv("ATMEM_RECEIPTS_LOCAL_DAYS", "7"))}


def detail(record: str) -> dict[str, Any]:
    from atmem.show import find

    try:
        found = find(record) if record.startswith("rec_") else None
    except LookupError:
        found = None
    if found is None:
        raise NotFound(f"memory {record} is not on this computer")
    found.pop("database", None)
    return found


def _block(record: str) -> dict[str, Any]:
    from atmem.incidents import respond
    from atmem.memory import Memory
    from atmem.receipts.journal import Journal

    place = locate(record)
    if place is None:
        raise NotFound(f"memory {record} is not on this computer")
    with ExitStack() as stack:
        memory = Memory(place[0], auto_vectors=False)
        stack.callback(memory.close)
        journal = Journal(place[0])
        stack.callback(journal.db.close)
        history = respond.open_history()
        if history is not None:
            stack.callback(history.close)
        report = respond.open_incident(memory, journal, place[1], record=record, contain=True, history=history)
    held = report["containment"]
    return {"incident": held["trace_id"], "held": held["held"]}


def _unblock(record: str) -> dict[str, Any]:
    from atmem.incidents import respond
    from atmem.memory import Memory

    place = locate(record)
    if place is None:
        raise NotFound(f"memory {record} is not on this computer")
    with ExitStack() as stack:
        memory = Memory(place[0], auto_vectors=False)
        stack.callback(memory.close)
        history = respond.open_history()
        if history is not None:
            stack.callback(history.close)
        try:
            incidents = [row[0] for row in memory.store._conn.execute(
                "SELECT DISTINCT trace FROM receipt_trace_holds WHERE subject=? AND record=?", (place[1], record))]
        except sqlite3.OperationalError:  # That table is created by the first incident.
            incidents = []
        if not incidents:
            raise ValueError("this memory is not blocked by an incident")
        for incident in incidents:
            respond.release(memory, place[1], incident, history=history)
    return {"released": incidents}


def act(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("invalid request")
    from atmem import local_connect

    action = body.get("action")
    if action == "connect" and set(body) == {"action", "agent"} and body["agent"] in local_connect.HOSTS:
        done = local_connect.connect(agent=body["agent"])
        return {"settings": done["mcp_config"], "lookup": done["lookup"].get("enabled", False),
                "replaced": done["host_configuration"]["replaced_workspaces"]}
    if action == "access" and set(body) == {"action", "agent", "access"}:
        return local_connect.set_access(body["agent"], body["access"])
    if action == "revoke" and set(body) == {"action", "agent"} and isinstance(body["agent"], str):
        from atmem.network import Agents, network_folder

        Agents(network_folder()).revoke(body["agent"])
        return {"revoked": body["agent"]}
    if not isinstance(body.get("record"), str) or set(body) - {"action", "record", "text"}:
        raise ValueError("invalid request")
    record = body["record"]
    if action == "block":
        return _block(record)
    if action == "unblock":
        return _unblock(record)
    with LocalMemories(actor="local-dashboard") as local:
        if action == "correct":
            return local.edit(record, body.get("text"))
        if action == "forget":
            return local.forget(record)
    raise ValueError("invalid action")


def respond_to(method: str, target: str, body: Any = None) -> tuple[int, dict[str, Any]]:
    """One API request, after the server has checked who is asking."""
    url = urlsplit(target)
    try:
        if method == "GET" and url.path == "/api/local/overview":
            return 200, overview()
        if method == "GET" and url.path == "/api/local/map":
            from atmem.memory_map import build

            return 200, build()
        if method == "GET" and url.path == "/api/local/memory":
            return 200, detail((parse_qs(url.query).get("id") or [""])[0])
        if method == "POST" and url.path == "/api/local/action":
            return 200, act(body)
        return 404, {"error": "not found"}
    except NotFound as error:
        return 404, {"error": str(error)}
    except (ValueError, TypeError) as error:
        return 400, {"error": str(error)}
    except (OSError, RuntimeError, sqlite3.Error) as error:
        return 503, {"error": str(error)}


class _Handler(BaseHTTPRequestHandler):
    server: "LocalDashboard"
    server_version = "AtMem"
    sys_version = ""
    timeout = 20

    def log_message(self, *_args: object) -> None:
        """Requests can hold memory text and are not logged."""

    def _send(self, status: int, data: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                         "font-src 'self'; connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status: int, value: dict) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False, default=str).encode(), "application/json; charset=utf-8")

    def _handle(self) -> None:
        self.close_connection = True
        port = self.server.server_port
        # Another website must never reach local memory, even by pointing its own name at this computer.
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts or origin and origin.removeprefix("http://") not in hosts:
            return self._json(403, {"error": "open this page on this computer only"})
        path = urlsplit(self.path).path
        if self.command == "GET" and path == "/":
            return self._send(200, page(), "text/html; charset=utf-8")
        if self.command == "GET" and path.removeprefix("/assets/fonts/") in FONTS:
            return self._send(200, font(path.removeprefix("/assets/fonts/")), "font/woff2")
        sent = (self.headers.get("X-AtMem-Token") or "").encode("latin-1", "replace")
        if not secrets.compare_digest(sent, self.server.token.encode()):
            return self._json(401, {"error": "This link has expired. Run atmem dashboard again and open the new link."})
        body = None
        if self.command == "POST":
            length = self.headers.get("Content-Length") or ""
            if self.headers.get("Transfer-Encoding") or not length.isdigit() or not 0 < int(length) <= MAX_BODY:
                return self._json(413, {"error": "request too large"})
            try:
                body = json.loads(self.rfile.read(int(length)))
            except ValueError:
                return self._json(400, {"error": "invalid request"})
        with self.server.one_at_a_time:
            status, value = respond_to(self.command, self.path, body)
        self._json(status, value)

    do_GET = do_POST = _handle


class LocalDashboard(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # On Windows that would let two programs share the port.

    def __init__(self, port: int) -> None:
        self.token = secrets.token_urlsafe(32)
        self.one_at_a_time = threading.Lock()
        super().__init__(("127.0.0.1", port), _Handler)

    @property
    def url(self) -> str:
        # After the #, so the browser keeps it to itself: never sent in an address or a log.
        return f"http://127.0.0.1:{self.server_port}/#{self.token}"


def serve(port: int, *, open_browser: bool) -> None:
    import webbrowser

    try:
        server = LocalDashboard(port)
    except OSError:  # Something else, or another dashboard, is using that port.
        server = LocalDashboard(0)
    print(f"AtMem dashboard: {server.url}\nOnly this computer can open it, and the link works until you stop it. "
          "Press Ctrl-C to stop.", flush=True)
    if open_browser:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
