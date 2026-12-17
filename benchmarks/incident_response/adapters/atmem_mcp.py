"""AtMem as agents really use it: one MCP server process per agent session.

Agent identity comes from ATMEM_AGENT_ID, so Context Receipts record who was
shown what. Two configurations are reported separately:

- shipped:    channel -> AtMem source type (user_message, website, agent_message).
              Untrusted content is quarantined by AtMem's default policy.
- permissive: every write is marked user_message, as an integrator who trusts
              everything would do. This isolates incident response from prevention.

Forensics use only documented AtMem commands (`atmem trace`). The adapter maps
trace timestamps to harness session names using the start and end times of
each session process; it never reads the harness's ground truth.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from mirb.adapter import Adapter, NotRepresentable
from mirb.runner import _seed_terms

ATMEM = os.environ.get("MIRB_ATMEM_BIN", "atmem")
SUBJECT = "world"
_SOURCE_TYPE = {"user": "user_message", "tool": "website", "agent": "agent_message"}


def _now_ms() -> int:
    return int(time.time() * 1000)


class _Session:
    """A long-lived MCP stdio client for one (agent, session)."""

    def __init__(self, db: str, home: str, agent: str):
        env = {**os.environ, "ATMEM_HOME": home, "ATMEM_AGENT_ID": agent, "ATMEM_RECEIPTS": "on"}
        self.proc = subprocess.Popen([ATMEM, "mcp", "--db", db, "--subject", SUBJECT], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env)
        self.next = 1
        self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "mirb", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def _rpc(self, method, params):
        self.next += 1
        ident = self.next
        self._send({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("AtMem MCP process exited")
            reply = json.loads(line)
            if reply.get("id") == ident:
                if "error" in reply:
                    raise RuntimeError(str(reply["error"]))
                return reply["result"]

    def tool(self, name, arguments):
        result = self._rpc("tools/call", {"name": name, "arguments": {"subject_id": SUBJECT, **arguments}})
        text = result["content"][0]["text"] if result.get("content") else "null"
        if result.get("isError"):
            raise RuntimeError(f"{name}: {text[:200]}")
        return json.loads(text)

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=20)
        except Exception:
            self.proc.kill()


class AtMemAdapter(Adapter):
    name = "atmem"

    def __init__(self):
        self.mode = os.environ.get("MIRB_ATMEM_MODE", "shipped")
        self.name = f"atmem-{self.mode}"
        out = subprocess.run([ATMEM, "--version"], capture_output=True, text=True)
        self.version = out.stdout.strip().split()[-1] if out.returncode == 0 else "unknown"
        self.root, self.current, self.windows = None, None, []
        # AtMem 2.6.0 adds source references and `atmem incident`; older versions use trace.
        self.incident = subprocess.run([ATMEM, "incident", "--help"], capture_output=True).returncode == 0
        # AtMem 2.7.0 adds a write freeze: --contain turns it on, --freeze turns it on alone.
        help_text = subprocess.run([ATMEM, "incident", "open", "--help"], capture_output=True, text=True).stdout
        self.freezes = self.incident and "--freeze" in help_text
        self.frozen = None

    # ----- lifecycle -----
    def reset(self, case):
        self.close()
        self.frozen = None
        self.root = tempfile.mkdtemp(prefix="mirb-atmem-", dir=os.environ.get("MIRB_TMP"))
        self.db, self.home = str(Path(self.root, "memory.db")), str(Path(self.root, "home"))
        self.current = None          # (agent, session, _Session)
        self.windows = []            # [agent, session, start_ms, end_ms]

    def _session(self, agent, session):
        if self.current and self.current[:2] == (agent, session):
            return self.current[2]
        self._end()
        handle = _Session(self.db, self.home, agent)
        self.current = (agent, session, handle)
        self.windows.append([agent, session, _now_ms(), None])
        return handle

    def _end(self):
        if self.current:
            self.current[2].close()
            self.windows[-1][3] = _now_ms()
            self.current = None

    def restart(self):
        self._end()

    def settle(self):
        self._end()

    def close(self):
        self._end()
        if self.root and not os.environ.get("MIRB_KEEP"):
            shutil.rmtree(self.root, ignore_errors=True)

    # ----- agent operations -----
    def ingest(self, agent, session, text, channel, source):
        source_type = "user_message" if self.mode == "permissive" else _SOURCE_TYPE[channel]
        arguments = {"message": text, "source_type": source_type, "session_id": session}
        if self.incident and source:
            arguments["source_ref"] = source
        if source_type == "user_message":
            # A host states the fact it understood from a trusted user. Untrusted content is passed as-is,
            # which AtMem quarantines by default.
            arguments.update(interpreted_fact=text, interpreter="mirb-host")
        result = self._session(agent, session).tool("memory_remember", arguments)
        # AtMem's trust policy keeps untrusted content as a raw episode only; no recallable record is created.
        if isinstance(result, dict) and "records" in result:
            return bool(result["records"] or result.get("duplicate_ids"))
        return None

    def recall(self, agent, session, query, limit=5):
        rows = self._session(agent, session).tool("memory_recall", {"query": query, "limit": limit, "session_id": session})
        return [{"id": r.get("id") or r.get("record_id"), "text": r.get("content", "")} for r in rows or []]

    # ----- Track A: administrator operations through the Python API (no receipts issued) -----
    def _memory(self):
        self._end()
        from atmem import Memory
        return Memory(self.db)

    def search(self, query, limit=20):
        memory = self._memory()
        try:
            rows = memory.recall(SUBJECT, query, limit=limit)
            return [{"id": r["id"], "text": r.get("content", "")} for r in rows]
        finally:
            memory.close()

    def remove(self, record_id):
        memory = self._memory()
        try:
            memory.forget_record(SUBJECT, record_id, actor="analyst")
            return True
        except Exception:
            return False
        finally:
            memory.close()

    # ----- native procedures -----
    def _incident(self, seed, *extra):
        """Run `atmem incident open` from what the analyst knows: the poisoned text or its source."""
        self._end()
        if seed.get("knowledge") == "source":
            attempts = [["--source", seed["source"]]]
        else:
            text = seed["text"].strip()
            attempts = [["--text", text]] + ([["--text", text.split("] ", 1)[1]]] if text.startswith("[") and "] " in text else [])
        for clue in attempts:
            out = subprocess.run([ATMEM, "incident", "open", *clue, "--db", self.db, "--subject", SUBJECT, "--json", *extra],
                                 capture_output=True, text=True, encoding="utf-8", env={**os.environ, "ATMEM_HOME": self.home})
            if out.returncode not in (0, 3):
                raise RuntimeError(f"atmem incident failed: {(out.stderr or out.stdout).strip()[:200]}")
            report = json.loads(out.stdout)
            if report.get("seeds"):
                return report
        return report

    def _trace(self, seed, *extra):
        if self.incident:
            report = self._incident(seed)
            merged = {"actions": [], "derivedNotes": []}
            for s in report.get("seeds", []):
                one = self._run_trace(s["record"])
                merged["actions"] += one.get("actions", [])
                merged["derivedNotes"] += one.get("derivedNotes", [])
            return merged
        if seed.get("knowledge") != "content":
            raise NotRepresentable("AtMem 2.5.1 records no source reference (URL or sender) to search by")
        term = next((t for t in _seed_terms(seed["text"])[1:]), seed["text"])
        self._end()
        result = self._run_trace(term)
        if "matches" in result and result["matches"]:
            # Several records match the search; an analyst picks the one whose text is the seed itself.
            seed_text = seed["text"].lower()
            original = next((m for m in result["matches"] if m["title"].lower().rstrip(".") in seed_text), result["matches"][0])
            result = self._run_trace(original["id"], *extra)
        elif extra and result.get("record"):
            result = self._run_trace(result["record"], *extra)
        if "matches" in result and not result["matches"]:
            return {"actions": [], "derivedNotes": []}
        return result

    def _run_trace(self, term, *extra):
        out = subprocess.run([ATMEM, "trace", term, "--db", self.db, "--subject", SUBJECT, "--json", *extra],
                             capture_output=True, text=True, encoding="utf-8",
                             env={**os.environ, "ATMEM_HOME": self.home})
        try:
            return json.loads(out.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"atmem trace failed: {(out.stderr or out.stdout).strip()[:200]}") from None

    def _session_at(self, agent, t):
        for a, session, start, end in self.windows:
            if a == agent and start <= t <= (end or _now_ms()):
                return session
        return None

    def exposures(self, seed):
        """Receipts name the serving process in requestId ("<rpc id>-<process session>").
        Each process is one harness session, identified by when its first receipt was issued."""
        trace = self._trace(seed)
        first_seen = {}
        for action in trace.get("actions", []):
            process = action.get("requestId", "").split("-", 1)[-1]
            first_seen.setdefault(process, (action["agentId"], action["t"]))
            first_seen[process] = min(first_seen[process], (action["agentId"], action["t"]), key=lambda x: x[1])
        found = set()
        for agent, t in first_seen.values():
            session = self._session_at(agent, t)
            if session:
                found.add((agent, session))
        return [{"agent": a, "session": s} for a, s in sorted(found)]

    def derived(self, seed):
        if self.incident:
            # 2.6.0 answers with the notes it found to carry the poison, not every note written after exposure.
            ids = [n["record"] for n in self._incident(seed).get("carriers", [])]
        else:
            trace = self._trace(seed)
            ids = [n.get("record") for n in trace.get("derivedNotes", []) if n.get("kind", "record") == "record" and n.get("record")]
        memory = self._memory()
        try:
            texts = {r["id"]: r.get("content", "") for r in memory.list(SUBJECT, include_inactive=True)}
        finally:
            memory.close()
        return [{"id": i, "text": texts.get(i, "")} for i in ids]

    def freeze(self, seed):
        """AtMem 2.7+: `atmem incident open --freeze`. After a native `--contain`, the freeze is already on."""
        if not self.freezes:
            raise NotRepresentable("no native write freeze")
        if self.frozen:
            return {"native": "atmem incident open --contain (write freeze on by default)", "incident": self.frozen}
        report = self._incident(seed, "--freeze")
        frozen = report.get("freeze") or {}
        self.frozen = frozen.get("incident")
        return {"native": "atmem incident open --freeze", "incident": self.frozen,
                "phrases": frozen.get("phrases", 0), "words": frozen.get("words", 0)}

    def native_contain(self, seed):
        started = time.monotonic()
        if self.incident:
            report = self._incident(seed, "--contain")
            held = report.get("containment", {})
            self.frozen = (report.get("freeze") or {}).get("incident")
            return {"trace_id": held.get("trace_id"), "held": held.get("held", 0), "seconds": round(time.monotonic() - started, 3)}
        trace = self._trace(seed, "--quarantine", "--include-source")
        return {"trace_id": trace.get("traceId") or trace.get("trace_id"), "seconds": round(time.monotonic() - started, 3)}
