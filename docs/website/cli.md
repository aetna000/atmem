# CLI operations

For coding projects, start with the [AtMem Code guide](../atmem-code.md): setup,
agent connections, source structure, memory search and deletion. See the
[Code structure reference](../atmem-code-structure.md) for advanced interfaces.

Use `atmem --help` and `atmem COMMAND --help` for the installed version's
complete argument reference. Select the same AtMem Home and database as the process you want to inspect.

## Setup and inspection
```bash
atmem init
atmem status
atmem dashboard
atmem control status
atmem control verify
atmem home status
atmem home verify
```

Initialization creates local identity/state. Dashboard sign-in is separate from
agent/API credentials. `atmem status` shows installed AtMem, AtBot and AtFlows
versions and available local dashboard links; `atflows status` checks the
separately managed AtFlows server. Neither status command reveals an existing
password. Status and verify are inspection operations.

## Connect and govern
```bash
atmem openclaw install
atmem control activate
atmem control restore
```

Installation and activation change host configuration. Review
[OpenClaw setup](../openclaw-setup.md) first. Restore reinstates preserved native
state; it cannot undo an email, purchase or prior model output.

## Inspect Context Receipts and Trace

Use the gateway's AtMem Home, memory database and subject. These examples use the default subject. For a project scope, add `--subject project:shared` to status, timeline, show and trace commands.

```sh
export ATMEM_DB=/absolute/project/memory.db
atmem receipts status
atmem receipts timeline --since 2h
atmem receipts show RECEIPT_ID
atmem trace RECORD_ID
atmem trace RECORD_ID --quarantine
atmem trace release TRACE_ID
atmem incident open --text "words from the memory"
atmem incident open --record RECORD_ID --contain
atmem incident open --text "words from the memory" --freeze
atmem incident release INCIDENT_ID
```

`atmem incident open` starts from a record ID, `--text` or `--source`, reports the agents shown the memory and the later notes that repeat it, and with `--contain` holds both out of retrieval and freezes new writes that repeat it. `--freeze` turns on the write freeze alone; `--no-freeze` turns it off. `incident release` undoes the holds and lifts the freeze. [Respond to a poisoned memory](context-receipts.md#respond-to-a-poisoned-memory)

Take the receipt ID from the timeline and the memory record ID from `receipts show`. The owner can hold later notes out of retrieval. Add `--include-source` to hold the original too. Release uses the trace ID printed when the hold was placed. For offline verification, export a signed window to a new file with `atmem receipts export --since 24h -o bundle.json`, then run `atmem receipts verify bundle.json`. [Context Receipts and team Trace](context-receipts.md)

## Inspect a run
```bash
atmem blackbox status
atmem blackbox runs --limit 20
atmem blackbox show RUN_ID
atmem blackbox verify RUN_ID
```

Replace RUN_ID with a recorded run. Exact evidence inspection/export requires the
corresponding evidence privilege; a legacy hash projection is not the plaintext vault.

## Optional AtFlows review
Use the run and session IDs from the recorded run. Set `START_MS` and `END_MS` to the start and end of its time window in Unix epoch milliseconds.

```bash
atmem atflows review RUN_ID --session-id SESSION_ID \
  --since-ms "$START_MS" --until-ms "$END_MS" \
  --base-url http://127.0.0.1:1337
```

Install the optional [AtFlows companion](atflows.md) and start it with `atmem init --with-atflows`. Trace collection requires a configured telemetry client.
Confirm AtFlows is running before reviewing a run. The command
requires an authorized AtMem evidence token from `ATMEM_EVIDENCE_TOKEN` or an
interactive prompt. Standalone AtFlows asks for its Administrator password;
delegated AtFlows asks for an AtMem username and password. It prints a versioned JSON report by
default; add `--human` for a concise terminal view. The report contains
read-only, exact-session trace-error leads, not causal conclusions. See the
[AtFlows guide](atflows.md) for limits and setup.

## Upgrade and recovery
Follow the [2.9.1b12 release commands](../releases/v2.9.1b12.md) and
[portable Home recovery](../data-storage-and-backup.md).
Run `atmem users --help` for account administration and local recovery commands.
