# Context Receipts

Context Receipts let you see what an agent was shown. If a memory turns out to be wrong, Trace follows the receipts to the agents that were shown it and to the notes they wrote afterwards. You can hold those notes out of retrieval while you investigate. A receipt records what the gateway returned. It does not record whether the model used it.

## Try it with three agents on one laptop

Install the gateway with `python -m pip install atmem==2.9.5`. Each host can start its own `atmem mcp` process. Give all three the same database and subject. Set a distinct `ATMEM_AGENT_ID` in each host's MCP environment. For example, the researcher could use these settings:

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

Add `--json` for output that scripts can read. A read that finds nothing still gets a receipt. The receipt for a blocked read lists no items and shows that access was denied. `atmem receipts status` also counts receipts that could not be written, so you can see any gaps.

## Trace a wrong memory

```sh
atmem trace "launch is on Tuesday"
atmem trace RECORD_ID --json
atmem trace RECORD_ID --quarantine
atmem trace release TRACE_ID
```

If several notes match, choose a listed record ID. Trace follows every version of that record still in the receipt history, in time order. It reports which agents were shown the memory and in which actions, the first and last time, the notes written later, and how many steps each is from the original. Trace reads up to 50,000 local receipts. If it reaches that limit, it says the result is partial.

`--quarantine` holds the later notes out of retrieval. Add `--include-source` to hold the original too. The command prints the changed IDs and the trace ID you need to release them. The records stay in the store, and you can still inspect them. `atmem trace release` undoes that trace's hold. Other holds and your own exclusions stay in place. Agents can read receipts with the MCP tools `receipts_status` and `trace`. Only the owner can quarantine, from the CLI.

Each write is linked to up to 20 recent results shown to that agent in the same connection during the previous 30 minutes. A linked note may have been written for an unrelated reason, so read it before you act. Trace does not cover tools outside the gateway or actions older than your receipt history.

## Respond to a poisoned memory

```sh
atmem incident open --text "launch is on Tuesday"
atmem incident open --source "web:example.com/*" --contain
atmem incident open --record RECORD_ID --contain --json
atmem incident open --text "launch is on Tuesday" --freeze
atmem incident release INCIDENT_ID
```

Start from whatever you know: a record ID, some of the memory's text, or the `source_ref` it was stored with. A trailing `*` matches a source prefix. AtMem follows Context Receipts from each matching memory to the agents shown it and the notes those agents wrote afterwards in the same session. It then splits those notes. A note *carries* the poison when it repeats at least two three-word phrases from the matching memory that no earlier memory already contained. Other notes are reported as exposed only. When a text match is itself a later copy of another match, it is reported as a carrier, not as an origin.

Without `--contain` nothing changes. With `--contain` AtMem holds the matching memories and the carriers out of retrieval, and prints an incident ID. Add `--hold-exposed` to hold every exposed note too. You can undo every hold, and nothing is forgotten.

`--contain` also turns on a **write freeze** for the incident. An agent that was shown the poison may still have it in context and write it back after containment. While the freeze is on, a new memory that repeats the poison is held on arrival, in the same transaction that stores it, so no agent recalls it. To be frozen, a new memory must share at least two of the poison's distinctive three-word phrases and contain its key words: the identifiers the poison introduced to memory, such as an account number or a date (or, if it introduced none, every new word). A correction changes a key word, such as the right account number or date, so the correct fact can still be saved during the incident, and unrelated writes are not affected. A shortened repeat is held as well: if it leaves out a name such as "Pump X2" but keeps the wrong value in the same wording, it is frozen, unless it names something else, such as "Pump X3". A long number that the poison introduced, such as a bank account, a phone number or an IBAN, is enough by itself: a new memory with that number is held whatever the sentence around it says, also when its digits are grouped with spaces or dashes. Dates and amounts of money do not count as such numbers. A memory that only rejects the number and gives another one ("The account is 11223344, not 99887766") is saved. A warning about the number is held too; show it with `atmem incident allow RECORD_ID`. Use `--freeze` to freeze without holding anything, and `--no-freeze` to contain without a freeze. If a `--text` clue matches no stored memory, for example because you already forgot it, `--freeze` uses the text itself. Each held write is recorded in the audit log as `memory.incident_freeze_held`.

**A correction gets through.** If the poison says "XPlace custody is Custodial", then "XPlace custody is Self-custodial" and "XPlace custody is not Custodial" are saved and found as usual. If a memory states several things and it is not clear which one is wrong, a new version of it is held. Name the wrong part in the clue to avoid that: `--text "Custody: Custodial"`.

**A held save says so.** The agent gets the outcome `held`, the incident ID and the command that shows the memory again: `atmem incident allow RECORD_ID`. The incident stays open and holds everything else. A held save never replaces the memory your agents see now.

**Hold one fact, not its whole source.** `--text` or `--record` holds one wrong fact and leaves the rest of that source available. `--source` holds everything that came from it.

`atmem incident release` undoes the holds, including writes the freeze held, and lifts the freeze. A paraphrase that shares no wording with the poison is reported as exposed, not as a carrier. `atmem incident` works on local SQLite memory.

To search by source, store memories with one. The MCP tool `memory_remember` and the Python `remember()` call accept `source_ref`, a label of up to 256 characters without spaces, control characters or `?`, such as `web:example.com/page` or `chat:session#4`. Do not put secrets or query strings in it.

## Teams on several machines

Point the gateways at the same store. With SQLite, the workspace secret is kept next to the database in `receipts/workspace.key`. With PostgreSQL, it is kept in a database table. The built-in `atmem mcp --db` memory server takes a SQLite path. Gateways sharing that secret compute the same fingerprint for the same source, record version and bytes. To use the owner CLI with a PostgreSQL store, install the `postgres` extra and put the store's DSN in `ATMEM_DB`. Each AtMem Home keeps its own signing key in `~/.atmem/receipts/gateway.key`, or under its configured AtMem Home. Keep each installation's signing key private.

If the machines have separate copies of one store, exchange the workspace key through a private channel. Run the first command below on the machine that has the key and the second on the other machine, then restart the gateways. Import before issuing the first receipt on a new machine. Replacing a key changes future fingerprints and can make earlier local title previews unreadable.

```sh
atmem receipts key export -o workspace.key
atmem receipts key import workspace.key
```

Then run the setup command on each agent machine. Use a separate agent identity, the same workspace and the actual path to its configured store. Enter the setup key at the private prompt.

```sh
atmem setup --agent writer-agent --workspace WORKSPACE_ID --scope project:shared --db /absolute/project/memory.db
```

Use the AtMem Home returned by setup for the agent and owner CLI. Pass `--subject project:shared` to inspect that scope. A shared scope name alone does not copy records between machines. Start the gateways with that connection in place. Receipts signed before setup belong to the original local workspace and remain available in the local timeline. Each connected gateway uploads pending receipts signed for its cloud workspace in the background. Use `atmem receipts sync` to send them immediately. Where the receipts API and dashboard are enabled, the team can see activity across gateways in the cloud Receipts view. On a machine that has the memory, run `atmem trace RECORD_ID --cloud` to include agents on other machines. Cloud trace needs workspace access. Place a hold on a machine that has the affected records.

Cloud history is **7 days on Free** and **30 days on Starter, Team and Pro**. Contact AtMem for Enterprise retention. Trace and quarantine are available on every plan. Local history defaults to 7 days independently of cloud retention. Set `ATMEM_RECEIPTS_LOCAL_DAYS` to a positive number of days on the gateway and in the CLI.

## Privacy and verification

AtMem cloud receives signed fingerprints, agent and connection identifiers, operation names, timestamps and log checkpoints. A workspace secret makes fingerprints difficult to guess. Titles, memory text, salts, the workspace secret and private signing keys stay local. Use neutral agent names and request identifiers since these identifiers travel with the receipt. Local title previews contain up to 80 characters. Protect the database, its key directory and backups together.

```sh
atmem receipts export --since 24h -o bundle.json
atmem receipts verify bundle.json
```

Export writes a new file with this gateway's receipts for the workspace in the time window you choose, across all subjects. The file includes agent and request identifiers, so share it with care. Verification works offline. It checks the signatures, the order of the items, that no receipt is missing from the chain within the window, and that each receipt is included under the signed tree head. On another machine, pass `--public-key HEX` with the gateway's public key, and get that key separately from the bundle. A valid local export shows the history this gateway signed. If the bundle also has a cloud cosignature, supply the witness key, obtained separately, with `--witness-public-key HEX` or `ATMEM_RECEIPTS_WITNESS_PUBLIC_KEY`. The verifier then checks the cosignature and that the history matches what the witness signed. If a receipt depends on one that is no longer kept, verification reports it.

Use `atmem receipts off` or set `ATMEM_RECEIPTS=off` to stop new receipts. Use `atmem receipts on` and clear the environment override to resume. Existing receipt history remains available until its retention period ends.

A receipt with more than 200 items, or one too large for a 16 KiB cloud request, stops that gateway’s uploads. Status also reports a gap if a receipt expires locally before it is uploaded. In both cases the local receipt chain stays complete and your agents still get their memory results.

## Frequently asked questions

**Does a later note prove the agent used the original memory?** No. Trace shows that the agent was shown the memory before it wrote the note in the same session. Read the note before you decide that the memory caused it.

**Can I trace yesterday’s direct Python or database reads?** No. Receipts cover reads and writes that go through the gateway while receipts are on. Direct Python or database reads, expired history and calls made before receipts were turned on have no receipt.

**Does quarantine delete anything?** No. It holds the affected local records out of retrieval. Use the trace ID printed by the CLI to release them. Other holds and your own exclusions still apply.
