---
name: trace-memory
description: Trace a wrong or suspect AtMem memory to every agent and session that was shown it and every note written afterwards, then optionally quarantine those notes. Use when the user says a memory, note or fact is wrong, stale or poisoned, or asks which agents or sessions saw or used it.
---

# Trace a wrong memory

AtMem signs a Context Receipt for every memory read and write. A trace follows
those receipts from one record to the agents that were shown it and the notes
they wrote afterwards.

1. Investigate. Use words from the wrong memory, its record ID, or the source
   it came from:
   `uvx --from atmem==2.9.1b11 atmem incident open --text "<words from the memory>"`
   (or `--record <record_id>`, or `--source "<source_ref>"`; a trailing `*`
   matches a prefix). Add `--json` when you need to parse the result. If AtMem
   runs from a non-default database, pass `--db <path>`.
2. Report the blast radius to the user: the agents and requests that were shown
   it, the later notes that carry its wording, and the notes written after
   exposure that do not.
3. Ask before changing anything. If the user agrees, hold the poisoned memory
   and its carriers out of retrieval:
   `uvx --from atmem==2.9.1b11 atmem incident open --record <record_id> --contain`
   Add `--hold-exposed` to hold every exposed note too. Nothing is deleted.
   `--contain` also freezes the incident: until it is released, a new memory
   that repeats the poison is held on arrival, while corrections that change
   the wrong value are saved normally.
4. Give the user the incident ID and the undo command, which also lifts the
   write freeze:
   `uvx --from atmem==2.9.1b11 atmem incident release <incident_id>`
5. Suggest fixing the source memory, re-briefing only the affected sessions,
   and then releasing the hold. For the full receipt walk, use
   `uvx --from atmem==2.9.1b11 atmem trace <record_id>`.

Be precise about what a receipt proves: the agent was **shown** the memory. A
note written later in the same session may have another cause. Reads made
outside the AtMem gateway and receipts past retention (7 days locally by
default) leave gaps.
