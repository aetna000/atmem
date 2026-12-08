---
name: trace-memory
description: Trace a wrong or suspect AtMem memory to every agent and session that was shown it and every note written afterwards, then optionally quarantine those notes. Use when the user says a memory, note or fact is wrong, stale or poisoned, or asks which agents or sessions saw or used it.
---

# Trace a wrong memory

AtMem signs a Context Receipt for every memory read and write. A trace follows
those receipts from one record to the agents that were shown it and the notes
they wrote afterwards.

1. Find the record. Use words from the wrong memory or its record ID:
   `uvx --from atmem==2.5.1 atmem trace "<words from the memory>"`
   Add `--json` when you need to parse the result. If AtMem runs from a
   non-default database, pass `--db <path>`.
2. Report the blast radius to the user: how many agents and actions saw it, and
   each derived note with its record ID.
3. Ask before changing anything. If the user agrees, hold the derived notes out
   of retrieval:
   `uvx --from atmem==2.5.1 atmem trace <record_id> --quarantine`
   Add `--include-source` to hold the original record too. Nothing is deleted.
4. Give the user the trace ID and the undo command:
   `uvx --from atmem==2.5.1 atmem trace release <trace_id>`
5. Suggest fixing the source memory, re-briefing only the traced sessions, and
   then releasing the hold.

Be precise about what a receipt proves: the agent was **shown** the memory. A
note written later in the same session may have another cause. Reads made
outside the AtMem gateway and receipts past retention (7 days locally by
default) leave gaps.
