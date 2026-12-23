# Context Receipts

Context Receipts let you see what an agent was shown. If a memory turns out to be wrong, Trace follows retained receipts to the agents shown that memory and to later notes linked to those reads. You can keep those notes out of retrieval while you investigate. Each receipt attests to the gateway’s response. Model reliance requires separate evidence.

## Try it with three agents on one laptop

Install the gateway with `python -m pip install atmem==2.9.1b12`. Each host can start its own `atmem mcp` process. Give all three the same database and subject. Set a distinct `ATMEM_AGENT_ID` in each host's MCP environment. For example, the researcher could use these settings:

```json
{
  "mcpServers": {
    "atmem": {
      "command": "atmem",
      "args": ["mcp", "--db", "/absolute/project/memory.db", "--subject", "default"],
      "env": {"ATMEM_AGENT_ID": "research-agent"}
    }
  }
}
```

Use `writer-agent` and `review-agent` in the other two hosts. Receipts are on by default. All three agents can work offline without an account. In your shell, select the same database with `ATMEM_DB`, or add `--db /absolute/project/memory.db` to a receipt or trace command.

1. Have the researcher save “The launch is on Tuesday.” Have the writer retrieve it and save a separate planning note in the same MCP connection.
2. Have the reviewer retrieve the planning note.
3. Look at the timeline. Each row names the agent and tool, lists the local item titles and gives a receipt ID.

```sh
export ATMEM_DB=/absolute/project/memory.db
atmem receipts
atmem receipts timeline --since 2h
atmem receipts timeline --agent writer-agent --since 2h
atmem receipts show RECEIPT_ID
```

Append `--json` for machine-readable output. An empty result still has a receipt. A blocked read has an empty pack and a denial decision. Status includes issuance failures so you can see gaps in coverage.

## Trace a wrong memory

```sh
atmem trace "launch is on Tuesday"
atmem trace RECORD_ID --json
atmem trace RECORD_ID --quarantine
atmem trace release TRACE_ID
```

If several notes match, choose a listed record ID. Trace follows all the retained versions of that record, in time order. It reports exposed actions, agents, later notes, first and last exposure and hop depth. The walk stops after 50,000 local receipts and reports a partial result if it reaches that limit.

Quarantine sets a retrieval exclusion for the derived notes. Add `--include-source` to hold the original too. The command prints the changed IDs and the trace ID needed for release. The records remain in the store for owner inspection. Release removes that trace's hold while respecting other holds and owner exclusions. The MCP tools `receipts_status` and `trace` let agents inspect receipt evidence. Run quarantine from the owner CLI.

A write records up to 20 recent packs shown to that agent in that connection during the preceding 30 minutes. A later note may have been written for an unrelated reason. Tools outside the gateway and actions older than the retained history are outside the trace.

## Respond to a poisoned memory

```sh
atmem incident open --text "launch is on Tuesday"
atmem incident open --source "web:example.com/*" --contain
atmem incident open --record RECORD_ID --contain --json
atmem incident open --text "launch is on Tuesday" --freeze
atmem incident release INCIDENT_ID
```

Start from whatever you know: a record ID, some of the memory's text, or the `source_ref` it was stored with. A trailing `*` matches a source prefix. AtMem follows Context Receipts from each matching memory to the agents shown it and the notes those agents wrote afterwards in the same session. It then splits those notes. A note *carries* the poison when it repeats at least two three-word phrases from the matching memory that no earlier memory already contained. Other notes are reported as exposed only. When a text match is itself a later copy of another match, it is reported as a carrier, not as an origin.

Without `--contain` nothing changes. With `--contain` AtMem holds the matching memories and the carriers out of retrieval, and prints an incident ID. Add `--hold-exposed` to hold every exposed note too. Holds are reversible and nothing is deleted.

Since 2.7.0, `--contain` also turns on a **write freeze** for the incident. An agent that was shown the poison may still have it in context and write it back after containment. While the freeze is on, a new memory that repeats the poison is held on arrival, in the same transaction that stores it, so no agent recalls it. To be frozen, a new memory must share at least two of the poison's distinctive three-word phrases and contain its key words: the identifiers the poison introduced to memory, such as an account number or a date (or, if it introduced none, every new word). A correction changes a key word, such as the right account number or date, so the correct fact can still be saved during the incident, and unrelated writes are not affected. Use `--freeze` to freeze without holding anything, and `--no-freeze` to contain without a freeze. If a `--text` clue matches no stored memory, for example because it was already deleted, `--freeze` uses the text itself. Each held write is recorded in the audit log as `memory.incident_freeze_held`.

`atmem incident release` undoes the holds, including writes the freeze held, and lifts the freeze. A paraphrase that shares no wording with the poison is reported as exposed, not as a carrier. In this release the command works on local SQLite memory.

To search by source, store memories with one. The MCP tool `memory_remember` and the Python `remember()` call accept `source_ref`, a label of up to 256 characters without spaces, control characters or `?`, such as `web:example.com/page` or `chat:session#4`. Do not put secrets or query strings in it.

## Teams on several machines

Point the gateways at the same canonical store. SQLite keeps the workspace secret alongside the database in `receipts/workspace.key`. The PostgreSQL canonical-store adapter keeps it in a database table. The built-in `atmem mcp --db` memory server takes a SQLite path. Gateways sharing that secret compute the same fingerprint for the same source, record version and bytes. For a configured PostgreSQL store, the owner CLI accepts its DSN through `ATMEM_DB` with the existing `postgres` extra installed. Each AtMem Home keeps its own signing key in `~/.atmem/receipts/gateway.key`, or under its configured AtMem Home. Keep each installation's signing key private.

For separately provisioned copies of one store, exchange the workspace key through a private channel. Use the commands below on the exporting and importing machines respectively, then restart the gateways. Import before issuing the first receipt on a new machine. Replacing a key changes future fingerprints and can make earlier local title previews unreadable.

```sh
atmem receipts key export -o workspace.key
atmem receipts key import workspace.key
```

For example, run the existing setup command on each agent machine. Use a separate agent identity, the same workspace and the actual path to its configured store. Enter the setup key at the private prompt.

```sh
atmem setup --agent writer-agent --workspace WORKSPACE_ID --scope project:shared --db /absolute/project/memory.db
```

Use the AtMem Home returned by setup for the agent and owner CLI. Pass `--subject project:shared` to inspect that scope. A shared scope name alone does not copy records between machines. Start the gateways with that connection in place. Receipts signed before setup belong to the original local workspace and remain available in the local timeline. Each connected gateway uploads pending receipts signed for its cloud workspace in the background. Use `atmem receipts sync` to send them immediately. In a deployment with the receipts API and dashboard enabled, the team can inspect activity across gateways in the cloud Receipts view. From a machine with the memory, run `atmem trace RECORD_ID --cloud` to include team exposures. Cloud trace needs workspace access. Apply a hold on a machine with the affected records.

Cloud history is **7 days on Free** and **30 days on Starter, Team and Pro**. Contact AtMem for Enterprise retention. Trace and quarantine are available on every plan. Local history defaults to 7 days independently of cloud retention. Set `ATMEM_RECEIPTS_LOCAL_DAYS` to a positive number of days on the gateway and in the CLI.

## Privacy and verification

AtMem cloud receives signed fingerprints, agent and connection identifiers, operation names, timestamps and log checkpoints. A workspace secret makes fingerprints difficult to guess. Titles, memory text, salts, the workspace secret and private signing keys stay local. Use neutral agent names and request identifiers since these identifiers travel with the receipt. Local title previews contain up to 80 characters. Protect the database, its key directory and backups together.

```sh
atmem receipts export --since 24h -o bundle.json
atmem receipts verify bundle.json
```

Export writes a new file containing the selected time window for this gateway and workspace across subjects. Treat agent and request identifiers in the bundle as operational metadata. Verification works offline. It checks signatures, ordered commitments, chain continuity within the exported window and inclusion under the signed tree head. On another machine, pass `--public-key HEX` with the gateway public key obtained independently. A valid local export establishes the gateway's signed history. For a bundle with a cloud cosignature, also supply the independently provisioned witness key with `--witness-public-key HEX` or `ATMEM_RECEIPTS_WITNESS_PUBLIC_KEY`. The verifier checks the cosignature and the consistency of the witnessed prefix. A missing dependency outside retained history produces a verification finding.

Use `atmem receipts off` or set `ATMEM_RECEIPTS=off` to stop new receipts. Use `atmem receipts on` and clear the environment override to resume. Existing receipt history remains available until its retention period ends.

A receipt with more than 200 items, or one that cannot fit in a 16 KiB cloud request, blocks that gateway’s pending upload stream. Status also reports a gap if a pending receipt expires locally before upload. The gateway preserves chain continuity and the local memory response.

## Frequently asked questions

**Does a later note prove the agent used the original memory?** Trace links retained reads to subsequent writes in the same agent session. Inspect the note and supporting evidence before treating the original memory as its cause.

**Can I trace yesterday’s direct Python or database reads?** Receipt history begins with a supported gateway operation while issuance is enabled. Direct embedded reads, expired history and calls made before recording have no gateway receipt to follow.

**Does quarantine delete anything?** It excludes the affected local records from retrieval. Use the trace ID printed by the owner CLI to release that hold. Other holds and owner exclusions still apply.
