# Agent Black Box

AtMem Agent Black Box records a tamper-evident timeline of each agent run, called
a flight. The events come from lifecycle hooks in a runtime adapter. OpenClaw
installs those hooks automatically; custom runtimes send the same events through
`atmem control mcp`.

It answers one question:

> What did the host observe the agent and its tools doing during this run?

## Exact evidence and the compatible projection

Once recording is configured, full encrypted capture is the default. Each flight
has two parts:

- **Exact evidence** in an encrypted vault. For OpenClaw this holds the available
  prompts, context, model exchanges, tool arguments and results, and original
  media, in order. The Pydantic AI, LangGraph and callback adapters send digests
  and metadata, so their flights do not hold the exact text or media.
- **A timeline** of digests and metadata, described in the table below. It keeps
  the format that existing tools read.

Investigators can view and play retained evidence inside AtMem. Evidence
Collectors and Administrators can also export plaintext. Viewers see only
metadata and hashes.

You can change what is captured. With Data off, AtMem keeps encrypted metadata and
marks new runs as not reconstructable. With Recorder off, it captures no new
evidence. See [roles and settings](website/evidence.md).

Depending on which hooks the runtime sends, the timeline can contain:

| Event | Retained evidence |
| --- | --- |
| `turn.input` | prompt digest, character count, image/tool counts |
| `model.input` | prompt/system/history digests, provider/model, counts |
| `context.disposition` | injected/empty/withheld/failed/not-applicable disposition, exact placement-envelope digest, candidate IDs and receipt correlation |
| `tool.requested` | tool name/kind, parameter digest and parameter-key names |
| `tool.completed` | result digest, outcome, error category and duration |
| `model.output` | assistant-visible-text digest, model-output-bundle digest, provider/model, size and token usage |
| `turn.ended` | message-bundle digest, success/cancel state and reason |

The timeline does not store raw prompts, responses, tool parameters or tool
results. With full capture on, the exact values the adapter supplies are stored
only in the encrypted vault. The timeline is appended to the control evidence
store and protected by a hash chain for each migration and evidence kind.

Digests are fingerprints, not encryption or anonymization. Someone who can guess a low-entropy value can hash that guess and compare it, and metadata such as model and tool names remains visible. Treat the local evidence database and exported reports as sensitive operational records.

## Inspect and export

```bash
atmem blackbox status
atmem blackbox runs --limit 20
atmem blackbox show RUN_ID
atmem blackbox verify RUN_ID
atmem verify-run RUN_ID
atmem blackbox export RUN_ID --format json --output flight.json
atmem blackbox export RUN_ID --format text --output flight.txt
```

The loopback dashboard starts with three operator checks: whether flights
finished, whether tools and outcomes worked, and whether context/model evidence
is correct. It shows plain-language attention points and recommended next
actions first; healthy flights and the complete evidence timeline remain
available in the collapsed investigation view.

When recent OpenClaw flights came from an older bridge, the dashboard offers
**Upgrade bridge & run test** if your AtMem version pins a newer one. It installs that exact npm version, restarts and
health-checks OpenClaw, runs one fixed no-tools model turn, and opens the new
flight. It requires typing the host name and warns that the self-test may incur
a small model charge.

## What a verified flight means

A complete flight covers integrity, lifecycle, context, model, tools, and response
binding:

- the retained Black Box hash chain verifies;
- the run has `turn.input` and terminal `turn.ended` events;
- one context disposition records what memory reached the model, or why none did;
- both model input and output were observed and the assistant-visible response digest is bound;
- every observed, correlated `tool.requested` event has a corresponding `tool.completed` event;
- there are no orphan, uncorrelated, or conflicting duplicate tool events.

OpenClaw normally observes `turn.input` at `before_model_resolve`. Execution paths
that omit that hook, such as `claude-cli`, use `before_prompt_build` instead. If
both hooks fire, the bridge records the authenticated input only once.

Failed and cancelled turns have their own lifecycle verdicts. Tool errors remain
visible and produce a separate verdict. Missing hook events produce
`incomplete_evidence`; AtMem does not infer success from the assistant's words.

## What it does not mean

A verified flight records what the host observed. A completed email tool hook, for
example, shows that the tool returned; to confirm delivery, check the mail system.
AtMem does not check whether statements in the assistant's response are true.

When an independent system confirms a result, attach its `outcome_id` to the flight.
