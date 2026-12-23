---
name: who-saw-what
description: Show the AtMem Context Receipts timeline of which agent was shown or wrote which memory, and when. Use when the user asks what memory an agent or session used, what Claude remembered, or wants an audit of memory reads and writes.
---

# Who saw what

1. Check receipts are on: `uvx --from atmem==2.9.1b11 atmem receipts status`
2. Show the timeline: `uvx --from atmem==2.9.1b11 atmem receipts timeline`
   Use `--json` before the subcommand to parse it, and `--db <path>` for a
   non-default database.
3. Summarise for the user by agent: what each one read and wrote, and when.
   Point out any memory that many agents were shown, since a mistake there
   spreads furthest.
4. To hand the record to someone else, export it and let them check it offline:
   `atmem receipts export -o receipts.json`, then they run
   `atmem receipts verify receipts.json`.

Receipts hold salted fingerprints, not memory text, and record what the gateway
showed an agent, not what the agent did with it.
