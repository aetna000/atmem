# Semantic search

AtMem keeps canonical memory in SQLite and semantic vectors in a disposable
sidecar. Semantic search is on by default: the base installation includes a
built-in local embedder, nomic-embed-text v1.5 run through ONNX Runtime on
this computer. Vectors never authorize, admit, promote, or change a memory.

## The default embedder

`atmem init` downloads the model (the full-precision ONNX export, about
523 MiB) once into
`<AtMem Home>/models/nomic-embed-text-v1.5/<revision>/` (`atmem semantic
download` does the same on its own). The files come from one pinned Hugging
Face revision and each is checked against a SHA-256 recorded in AtMem; a file
is moved into place only after its checksum matches, and an interrupted
download resumes. Vectors are 768-dimensional, mean-pooled and L2-normalised,
with the model's `search_query: ` / `search_document: ` prefixes and inputs
capped at 2048 tokens. These vectors match Ollama's `nomic-embed-text`
(cosine 1.000). The smaller int8 export was not chosen: its vectors differ
(cosine 0.955), it ranked worse on a SciFact subset (nDCG@10 0.828 against
0.842), and its output changes with batch composition.

When nothing is configured, AtMem picks the embedder in this order:

1. an explicit choice: `ATMEM_EMBEDDER=onnx|ollama|hashing`, or a model
   activated for the subject with `atmem semantic setup --provider ...`;
2. a local Ollama that already has `nomic-embed-text` (reused, never pulled);
3. the built-in model;
4. deterministic hashing vectors, only when no learned model can be obtained
   (for example offline before the first download). `atmem status` then says
   semantic search is off and names the fix, `atmem semantic download`.

Every vector epoch is bound to the exact model digest (for the built-in model,
the SHA-256 of its ONNX file). A different model, or a newer pinned model in
a later AtMem release, is a different epoch: memories are re-embedded, never
mixed. A query is refused against an epoch whose model digest it does not
match, and recall then falls back to keyword and paraphrase matching.

New memories are embedded automatically. Memories in a subject that only has
the older automatic hashing vectors are re-embedded automatically when the
subject has at most 500 of them; larger stores are embedded by `atmem init`
or `atmem semantic setup` (no path or subject needed: it embeds every
subject in the AtMem Home database). This keeps every ordinary call fast: a
recall never waits for a download or for a large re-embedding, and refreshes
the index first only when a handful of new memories are waiting. Python code
that calls `Memory()` before the model was downloaded keeps working with
keyword matching and fetches the model in a background process
(`ATMEM_MODEL_DOWNLOAD=0` turns that off). Diagnostic hash similarity never
authorizes injection on its own; a hashing epoch an operator chose explicitly
is never replaced.

## Guided local setup

The dashboard exposes the same flow under **Settings → Embedding model**.
Choose a hardware-compatible catalog model and confirm once. AtMem installs the
local model when needed, builds a staged vector epoch, verifies canonical
coverage and model identity, and activates it only after verification passes.
Changing models never changes canonical memory.

Run the guided command (the built-in model is the first recommendation;
install `atmem[semantic]` for sentence-transformers alternatives):

```bash
atmem semantic setup memories.db --subject user-1
```

AtMem detects memory, architecture, and any observed accelerator, shows
compatible checked-in catalog choices with approximate download sizes and
resource notes, and allows a manual `--provider` and `--model` selection. The
catalog covers the built-in `onnx` model, the `ollama` runtime — which needs a
running service — and `sentence-transformers`.

Accelerator detection uses only platform and `PATH` evidence, so it reports
`metal`, `cuda`, `rocm`, or `none` without importing an optional runtime. On a
platform where physical memory cannot be measured, memory is reported as
unknown rather than zero and every recommendation is marked
`memory_unverified` — an unmeasurable machine gets a marked list instead of
an empty one that would read as "no model fits this hardware".

AtMem will not let `sentence-transformers` download a selected model unless the
operator confirms interactively or supplies `--allow-download`. Requests to an
Ollama endpoint or a remote OpenAI-compatible endpoint require the separate
`--allow-egress` confirmation. Approval is recorded by provider, model, and a
secret-free configuration digest; API-key values are never recorded.

Setup reports the operator decisions it actually consumed in `decisions`, with
`decision_count` derived from that list rather than declared as a constant.

For automation, make every decision explicit:

```bash
atmem semantic setup memories.db --subject user-1 \
  --provider sentence-transformers \
  --model BAAI/bge-small-en-v1.5 \
  --allow-download --json
```

Setup builds a staged epoch, verifies its manifest and canonical coverage, and
runs a paraphrase smoke test. A manual representative paraphrase can be supplied
with `--smoke-query`. Refusing a download or egress leaves lexical/fact-key
retrieval plus deterministic diagnostic hashing available and reports
`cancelled`; it does not silently install or contact anything.

## Health and recovery

The CLI and dashboard use the same health contract:

```bash
atmem semantic status memories.db --subject user-1
atmem semantic status memories.db --subject user-1 --json
atmem semantic verify memories.db --subject user-1
atmem semantic rebuild memories.db --subject user-1
```

Health is one of:

- `healthy`: model identity, dimensions, source digest, and coverage verify.
- `weak`: deterministic diagnostic hashing is active; use a catalog model for
  production semantic recall. Hashing never authorizes injection on its own.
- `missing`: no active epoch exists.
- `legacy`: the active epoch lacks enough identity or manifest evidence.
- `stale`: canonical content, lifecycle, generation, coverage, or the household
  policy the vectors were derived under changed.
- `incompatible`: model identity or dimensions do not match.
- `rebuilding`: an inactive checkpointed epoch is incomplete or resuming.

Each epoch records a digest of the household policy identity it was built
under. Only non-secret identifiers — encryption state, backend, and key id —
are hashed; key material never reaches the digest, the epoch, or any health
report. When the current policy no longer matches, health reports `stale` with
reason `policy_changed` and the derived vectors are marked for rebuild. Epochs
created before the digest existed record nothing and are left alone rather than
being reported as aged.

The dashboard’s Index health card shows the same provider, model, dimensions,
epoch, source digest, record count, reasons, and state-valid next actions.
Unsafe or incomplete epochs are never used as authority.

Rebuilds write batches into an inactive epoch and checkpoint each committed
batch. Retrying with the same model identity and unchanged canonical generation
resumes without embedding completed records again. Before activation, AtMem
locks canonical writes, rechecks generation, deletion, scope, content digests,
dimensions, and complete coverage, then switches the active epoch atomically.
An interruption, provider timeout, dimension change, or disk error leaves the
previous valid epoch active. If canonical memory changed, rerun `semantic
rebuild`; the stale partial epoch is retired when its replacement starts.

## Recall and search

`Memory.recall` and the Mem0-compatible `Memory.search` use a subject's
active production epoch automatically: cosine similarity nominates
candidates and is fused into the text score. Only local models qualify —
the built-in ONNX model, `sentence-transformers`, or an
Ollama/OpenAI-compatible endpoint on loopback. The diagnostic hashing
epoch is skipped, and an epoch bound to a remote endpoint is never queried
automatically. Without a model, recall still scores paraphrases with a
dependency-free concept lexicon; see
[Mem0 compatibility](mem0-compatibility.md#relevance).

## Safe fallback

- `atmem search --mode semantic|hybrid` verifies the selected epoch before
  nomination and reloads every result from canonical memory.
- Deletion purges registered vector sidecars; policy or lifecycle drift makes
  health stale until repaired.
- Missing, stale, legacy, incompatible, or partial production epochs are
  withheld. Use lexical/fact-key search, or rebuild. Hashing remains local and
  deterministic for diagnostics but neither provides model-quality paraphrase
  understanding nor independently establishes answer support.
- Model availability, download time, tokenizer behavior, numerical output, and
  retrieval quality are third-party/runtime concerns. Approximate catalog sizes
  are planning guidance, not download guarantees.
- An empty authority store cannot build or smoke-test an epoch. Add an eligible
  canonical memory first.
- Semantic similarity is a nomination signal, not proof that a memory is true
  or relevant. Scope, lifecycle, exclusion, sensitivity, generation, and budget
  policy are still enforced before context construction.

The legacy `atmem index build|status|verify` commands remain available for
compatibility. New operator workflows should prefer `atmem semantic` because it
adds health vocabulary, consent, resumable rebuilding, and human guidance.

## Controlled usability protocol

Use a clean supported Python environment and a fake or pre-provisioned local
embedding provider so download duration is excluded:

1. Give the participant only `atmem semantic --help` and a database containing
   one eligible memory.
2. Ask them to choose a local recommendation, approve any required download,
   and complete setup.
3. Ask them to identify the active provider/model, epoch, record coverage, and
   source digest using either CLI or dashboard.
4. Ask them to run a representative paraphrase and verify the expected record.
5. Interrupt one rebuild, then ask them to diagnose and resume it.
6. Record elapsed time excluding downloads, decision count, smoke-test result,
   and whether undocumented assistance was required.

Verify provider health and run the paraphrase example after setup. Record
initialization time separately from any model download.
