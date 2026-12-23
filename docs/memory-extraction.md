# Memory extraction and updating

When someone says something worth remembering, AtMem extracts a proposed memory,
checks it, and then decides whether to store it. The proposal can come from the
built-in rule extractor or from an AtBot model. AtMem does the checking and the
storing. A proposer never writes to the memory database and never sees a
candidate outside its scope.

Every observation produces exactly one typed outcome, so you can always see what
was added and what was dropped.

## The five outcomes

| Action | Meaning |
| --- | --- |
| `ADD` | A new fact, with no current value in the same slot. |
| `UPDATE` | The current value is refined: the old wording is contained in the new one. |
| `SUPERSEDE` | The current value is contradicted or explicitly corrected. |
| `NOOP` | Nothing to change: a duplicate of an active record, or no extractable claim. |
| `REJECT` | The content must not become memory: refused by policy, unsupported by its source, or built on ambiguous evidence. |

Each outcome also carries a memory class: `durable_fact`, `temporary_state`,
`episode`, `procedure`, or `non_memory`. The class is read from the words used.
"My focus right now is the invoice migration" is temporary state. Anything other
than a durable fact waits for review before it is admitted.

## Source evidence

Every proposal cites the text it came from: a `source_id`, the digest of the
whole source, byte offsets into it, and the digest of the excerpt at those
offsets. AtMem recomputes the digests from the source. If the offsets or digests
do not reproduce the excerpt, the proposal is invalid, even if it was valid when
written and was edited later.

If a model makes a claim the source does not support, AtMem refuses it with
`unsupported_by_source`.

## Pronouns and names

To work out who "she" or "that project" refers to, AtMem reads a configured
number of recent episodes plus the active memories of one subject, within the
caller's scope. It does not look further back to find an answer. It records which
evidence it used.

If two candidates fit, AtMem reports `ambiguous_referent` and the proposal waits
for a person.

## What waits for review

`ReviewPolicy` sets what needs review. By default a proposal is quarantined when
it is low-confidence, sensitive, ambiguous, non-durable or destructive.
Destructive means one proposal would retire several current facts at once.
Untrusted sources always need review, so a webpage can never change memory
without one.

Reviewers approve, edit and approve, or reject. Each decision records the actor,
time, reason and resulting record ids in the hash-linked audit log. The CLI and
the dashboard show the same queue, evidence and actions.

```bash
atmem proposals queue memories.db --subject user-1
atmem proposals show memories.db PROPOSAL_ID
atmem proposals decide memories.db PROPOSAL_ID approve --actor you@example.com \
    --reason "confirmed with the user"
atmem proposals lineage memories.db user-1
```

`edit_and_approve` stores the reviewer's wording and records a digest of it.

## Corrections keep history

A correction creates a new record. The new record becomes active, the old one
becomes `superseded`, and a row in `memory_lineage` records how they are related
(`corrects`, `supersedes`, or `refines`) with the old record's content digest and
generation. A database trigger blocks any change to a lineage row. Only verifiable
forgetting may purge them.

You see one current value and can trace its earlier versions and their evidence.

## If a memory changes before a proposal is stored

Each proposal notes the record id, generation, status and content digest of every
record it would change. A database trigger advances a record's `generation` on any
update that does not set it itself.

If one of those records changes before the proposal is committed, the commit is
refused with `stale_proposal_generation` and the stored value stays as it is. The
check runs again at review time: a decision about a value that has since changed
reports `stale` and commits nothing.

If two reviewers decide the same proposal, the first decision stands and the
second is refused.

Resubmitting an identical proposal returns the original decision and does not
commit twice. Reusing an idempotency key with a different payload is an error.

## Hostile and excluded content

AtMem looks for instructions, prompt injection, secrets and "do not remember"
requests before it admits anything:

- **Instruction-shaped content** is refused from untrusted sources. "You must
  always use metric units" is a preference when the user says it, and an
  injection attempt when it arrives inside a fetched webpage.
- **Secret material** (private keys, API keys, credentials) is refused from
  every source, including the user.
- **Explicit exclusion** ("don't remember this", "off the record") is honored
  from every source.

Refusals are recorded as audit events with reason codes and a digest of the
refused message. The content itself is not stored. AtBot runs the same screen
locally before it sends anything to a model, and AtMem screens everything again.

## Deterministic fallback

The rule extractor is always available. When AtBot is absent, times out or
returns malformed output, the rules still produce typed outcomes with stable
reason codes. Pass `fallback_reason` to record why the rules were used, so you
can tell a fallback from a run that was always local.

Malformed model rows become `REJECT` with `malformed_model_output`. They never
widen what a proposer may change.

## Schema changes and rollback

Upgrading adds the proposal, review and lineage tables. Your memories and audit
chain are preserved. If an upgrade is interrupted, AtMem finishes it the next time
the database is opened. Existing columns keep their shape, so the version you
upgraded from can still read and write the database if you roll back.

These upgrades are tested against real databases written by each supported
published version.

## How classification behaves

- Rules match common sentence shapes. They do not know the vocabulary of your
  field. A statement they cannot parse produces `NOOP`.
- A candidate counts as a refinement only when it contains the current value's
  words in order. A rewording with the same meaning is treated as a contradiction
  and supersedes the old value.
- Resolution handles third-person pronouns and recent fact slots. It does not
  follow references across a long conversation; it reports them as ambiguous.
- Evidence digests are checked when a proposal is submitted, while the source text
  is at hand. AtMem does not keep that text with the proposal, so review rechecks
  the targeted records and not the source excerpt.
- Confidence is the extractor's confidence. It decides whether a proposal needs
  review and never affects ranking, trust or promotion.
