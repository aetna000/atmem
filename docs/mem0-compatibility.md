# Mem0 compatibility

`atmem.Memory` implements the Mem0 OSS memory API (`add`, `search`, `get`,
`get_all`, `update`, `delete`, `delete_all`, `history`, `reset`) with the same
return shapes, and `atmem.AsyncMemory` mirrors Mem0's `AsyncMemory`. Code
written for `from mem0 import Memory` runs after changing the import. It needs
no API key, no vector database and no service. The default install includes
encrypted storage and a local model for search by meaning.

## Switch in one line

```python
from atmem import Memory  # was: from mem0 import Memory

m = Memory()  # local SQLite in AtMem Home, shared with `atmem mcp` and the dashboard
m.add("I am allergic to peanuts.", user_id="alex", metadata={"category": "health"})
m.add([{"role": "user", "content": "My favourite editor is Neovim."}], user_id="alex", agent_id="coder")
m.add("Actually my favourite editor is Helix now.", user_id="alex")

hits = m.search("what food should I avoid?", filters={"user_id": "alex"})
print(hits["results"][0]["memory"])  # I am allergic to peanuts.
print(sorted(r["memory"] for r in m.get_all(user_id="alex")["results"]))
```

The AtMem test suite runs this exact block.

## API

| Method | Returns | Notes |
| --- | --- | --- |
| `add(messages, *, user_id, agent_id, run_id, metadata, infer=True, expiration_date)` | `{"results": [{"id", "memory", "event", ...}], "skipped": [...]}` | `messages` is a string, a `{role, content}` dict or a list. `event` is `ADD` or `UPDATE` (with `previous_memory`). |
| `search(query, *, user_id, agent_id, run_id, filters, top_k=20, threshold=0.1)` | `{"results": [{"id", "memory", "score", "metadata", ...}]}` | `score` is relevance in `[0, 1]`; `threshold=None` disables the floor. |
| `get(memory_id)` | memory dict or `None` | Any version's id returns the current version. |
| `get_all(*, user_id, agent_id, run_id, filters, top_k=100)` | `{"results": [...]}` | Active, unexpired memories, newest first. |
| `update(memory_id, data, *, metadata=None)` | `{"message", "id", "previous_id", "memory"}` | Supersedes; `id` is the new version. |
| `delete(memory_id)` | `{"message", "deleted_ids", "receipt"}` | Forgets every version. |
| `delete_all(*, user_id, agent_id, run_id, filters)` | `{"message", "deleted_count", "deleted_ids", "receipts"}` | |
| `history(memory_id)` | `[{"memory_id", "old_memory", "new_memory", "event", "audit_event_id", ...}]` | `ADD`, `UPDATE`, `DELETE` entries, each linked to its audit event. |
| `reset()` | `{"message", "deleted_count", "receipts"}` | Forgets all memories; the audit chain is kept. |

`search`, `get_all` and `delete_all` require at least one of `user_id`,
`agent_id` or `run_id`, either as an argument or in `filters`, so a call
cannot touch every user by accident. A call naming only `agent_id` or `run_id`
spans all users, as in Mem0.

## Scoping and stored fields

- `user_id` is the AtMem subject. `add` without `user_id` stores under the
  subject `default`, which is also `atmem mcp`'s default subject.
- `agent_id` is stored on every record the call creates.
- `run_id` is AtMem's `session_id`: the record's source session. The two names
  are interchangeable in `remember`, `recall`, `list` and filters.
- `metadata` is a JSON object (up to 16 KiB). Like the message itself, it is
  screened for secrets and "don't remember this" signals before anything is
  stored.
- `expiration_date` / `expires_at` accept a date (`"2027-01-31"`, valid through
  that UTC day), an ISO-8601 time, a `datetime` or a `timedelta`. Expired
  memories are hidden from `search`, `recall`, `get_all`, `list` and profiles;
  pass `include_expired=True` to see them.

The same keywords work on the native API:

```python
m.remember("alex", "Ship billing on Fridays.", agent_id="ops", run_id="r-17",
           metadata={"team": "billing"}, expires_at="2027-06-30")
m.recall("alex", "when do we release billing?", filters={"team": "billing"})
m.list("alex", agent_id="ops")
```

## Filters

Filters use Mem0's grammar and are evaluated before ranking, so a narrow
filter never loses matches to unrelated memories.

```python
{"user_id": "alex"}                                   # equality
{"category": "health", "agent_id": "coder"}           # implicit AND
{"priority": {"gte": 2}}                              # eq ne gt gte lt lte
{"tags": {"in": ["billing", "ops"]}}                  # in nin
{"topic": {"icontains": "deploy"}}                    # contains icontains
{"OR": [{"category": "food"}, {"category": "health"}]}
{"NOT": [{"agent_id": "scratch"}]}
{"category": "*"}                                     # field present
```

`user_id`, `agent_id`, `run_id` (or `session_id`), `created_at`,
`updated_at`, `expires_at`, `fact_key`, `kind` and `source_type` address
record fields; `metadata.<key>` or any other key addresses caller metadata.
`contains` on a list field tests membership. The PostgreSQL store evaluates
the same matcher, so both backends return the same rows.

## Relevance

`search` scores each memory by absolute text relevance and drops results
below `threshold` (default `0.1`, the same default as Mem0):

1. Cosine similarity from a learned local embedding model. By default this
   is the built-in nomic-embed-text v1.5 (ONNX Runtime, on this computer), or
   a local Ollama that already has `nomic-embed-text`; `atmem semantic setup`
   can choose another local model. Memories added in the same process are
   searchable by meaning at once. Remote embedding endpoints are never called
   automatically.
2. Every install also scores paraphrase coverage without any model: light
   stemming, long-prefix morphology and a small general-purpose concept
   lexicon, so "what food should I avoid?" finds "I am allergic to peanuts."
3. Lexical full-text matches keep their score.

`recall` combines the same text score with trust and recency, and returns the top
results. It applies no minimum score unless you pass `min_score`.

## What `add` stores

- A statement the deterministic rules recognise becomes a keyed fact and
  supersedes the previous value of the same slot ("favourite editor").
- Any other user statement is stored word for word as a note.
- Questions, tasks for the assistant ("Write a haiku"), forget requests and
  bare acknowledgements ("ok thanks") are not stored; they appear in
  `skipped` with a reason such as `question_not_stored` or
  `request_not_stored`. `infer=False` (or `remember(..., force=True)`)
  stores them anyway.
- An exact duplicate of an active memory is reported as `exact_duplicate`.
- Secret-bearing or instruction-shaped content is refused
  (`screening_refused`) before anything is written.
- `tool` messages and embedded web or tool content are untrusted: facts are
  quarantined until promoted. `assistant` and `system` messages are reported
  in `skipped`.
- `infer=False` stores each user message verbatim, as in Mem0.

`remember()` returns the same information as `outcome` (`stored`, `updated`,
`quarantined`, `duplicate`, `skipped`, `refused`), `reason`, `extraction`
(`rules`, `verbatim`, `interpreted`, `llm`) and per-record `events`.

## Optional LLM extraction

By default AtMem extracts facts with rules and calls no model. To let a model propose
facts, turn it on and configure an OpenAI-compatible endpoint:

```bash
export ATMEM_EXTRACTOR=llm          # or Memory(extractor="llm")
export OPENAI_API_KEY=...           # not needed for a loopback endpoint
export OPENAI_BASE_URL=http://127.0.0.1:11434/v1   # optional; default api.openai.com
export ATMEM_LLM_MODEL=gpt-4o-mini  # optional
```

`add(..., infer=True)` then sends each trusted user message to that endpoint. With the
default endpoint, api.openai.com, those messages leave your computer. Every proposed fact passes the same
validation as AtBot output (screening, grounding in the message, review
routing for sensitive claims) and is admitted through `remember`, so
deduplication, slot supersession, quarantine and audit still apply. Messages
that fail screening or come from untrusted sources are never sent. If the
endpoint fails, `add` falls back to the rules and reports
`llm.status = "unavailable"`. `remember()` itself never calls a model.

## Async

```python
from atmem import AsyncMemory

async with AsyncMemory() as m:
    await m.add("I am allergic to peanuts.", user_id="alex")
    hits = await m.search("what food should I avoid?", user_id="alex")
```

Each `AsyncMemory` owns one worker thread that creates and uses its
`Memory`, because a SQLite connection must stay on the thread that opened it.
Calls on one instance run in order without blocking the event loop.

## MCP

`atmem mcp` exposes `add_memory`, `search_memory`, `list_memories`,
`update_memory`, `forget_memory` and `get_profile` alongside the `memory_*` tools. See the
[integration guide](integration-guide.md#mcp).

## Differences from Mem0

- Updates never overwrite: a new version supersedes the old one, and
  `history` shows both. Old ids keep working.
- Forgetting a memory erases its content, source episode, graph rows and vector rows,
  and returns a receipt linked to the audit chain.
- There is no graph-store or reranker configuration; `rerank` is accepted and
  ignored because ranking already fuses every available signal.
- `memory_type="procedural_memory"` and custom extraction prompts are not
  supported.
