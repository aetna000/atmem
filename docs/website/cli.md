# CLI operations

For coding projects, start with the [AtMem Code guide](../atmem-code.md): setup,
agent connections, source structure, memory search and deletion. See the
[Code structure reference](../atmem-code-structure.md) for advanced interfaces.

Use `atmem --help` and `atmem COMMAND --help` for the installed version's
full list of options. Use the same AtMem Home and database as the agent you want to inspect.

## Connect a coding agent
```bash
atmem setup --local --agent claude    # no account
atmem setup --agent codex             # with an atmem.ai account
atmem setup --agent claude --name claude-2 --folder .   # a second one, for this folder
atmem show rec_ID
atmem edit rec_ID "new text"
atmem forget rec_ID
```

Other agent names: `copilot`, `cowork` and `agy`. `--name` tells several of the same kind apart. `--project .` and
`--folder .` use a workspace in one project or folder only. **Connect an agent** at [atmem.ai](https://atmem.ai/account/)
shows the whole command.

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

`atmem init` creates your memory and your local sign-in. The dashboard sign-in is separate from
agent and API keys. `atmem status` shows installed AtMem, AtBot and AtFlows
versions and available local dashboard links; `atflows status` checks the
AtFlows server. Status and verify change nothing and never show a password.

## Connect OpenClaw
```bash
atmem openclaw install
atmem control activate
atmem control restore
```

Installation and activation change host configuration. Review
[OpenClaw setup](../openclaw-setup.md) first. Restore reinstates preserved native
settings and memory. Emails, purchases and earlier answers stay as they were.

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
atmem incident allow RECORD_ID
atmem incident release INCIDENT_ID
```

`atmem incident open` starts from a record ID, `--text` or `--source`, looks in every memory file on this computer (or only the one given with `--db`), reports the agents shown the memory and the later notes that repeat it, and with `--contain` holds both out of retrieval and freezes new writes that repeat it. `--freeze` turns on the write freeze alone; `--no-freeze` turns it off. `incident allow` shows one held memory again and keeps the incident open. `incident release` undoes the holds and lifts the freeze. [Respond to a poisoned memory](context-receipts.md#respond-to-a-poisoned-memory)

Take the receipt ID from the timeline and the memory record ID from `receipts show`. The owner can hold later notes out of retrieval. Add `--include-source` to hold the original too. Release uses the trace ID printed when the hold was placed. For offline verification, export a signed window to a new file with `atmem receipts export --since 24h -o bundle.json`, then run `atmem receipts verify bundle.json`. [Context Receipts and team Trace](context-receipts.md)

## Search past sessions

```sh
atmem history enable claude codex
atmem history sync --meaning
atmem history search "E4211 deploy"
atmem history query "SELECT date(ts) AS day, count(*) FROM turns GROUP BY day" --jsonl
atmem history workspace add "Client A" --project ~/work/client-a
atmem history status
```

`query` runs read-only SQL. `workspace add` chooses which projects the agents of a workspace may search. See [session history](../session-history.md).

## Inspect a run
```bash
atmem blackbox status
atmem blackbox runs --limit 20
atmem blackbox show RUN_ID
atmem blackbox verify RUN_ID
```

Replace RUN_ID with a recorded run. To read or export the full text you need the matching
[evidence role](evidence.md).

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
default; add `--human` to read it in the terminal. The report lists the errors AtFlows recorded in
that session. See the [AtFlows guide](atflows.md) for setup.

## Optional beta subscriptions

With [2.9.6b2](../releases/v2.9.6b2.md) installed, run `atmem mode streaming` and then `atmem watch --subject alice` to follow local changes for that subject. A shared PostgreSQL broker supports `atmem mode distributed`. Run `atmem mode classic` to turn subscriptions off.

## Upgrade and recovery
Follow the [2.9.5 release commands](../releases/v2.9.5.md) and
[portable Home recovery](../data-storage-and-backup.md).
Run `atmem users --help` for account administration and local recovery commands.
