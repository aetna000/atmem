# Semantic search

AtMem finds memories by meaning as well as by keyword. This works by default:
the install includes a local embedding model, nomic-embed-text v1.5, which runs
on your computer through ONNX Runtime. You need no API key.

ONNX Runtime has no Python 3.15 build yet. On 3.15, AtMem uses Ollama's
`nomic-embed-text` if you have it, and keyword matching otherwise. Python 3.10
to 3.14 get the built-in model.

Your memories stay in the canonical store, the SQLite memory database. The
vectors live in a separate file that can be rebuilt from it at any time. Vectors
help find a memory. They never approve or change one.

## The default embedder

`atmem init` downloads the model (the full-precision ONNX export, about
523 MiB) once into
`<AtMem Home>/models/nomic-embed-text-v1.5/<revision>/`. `atmem semantic
download` does the same on its own. The files come from one pinned Hugging
Face revision, and each is checked against a SHA-256 recorded in AtMem. A file
is moved into place only after its checksum matches. An interrupted download
resumes.

Vectors are 768-dimensional, mean-pooled and L2-normalised, with the model's
`search_query: ` / `search_document: ` prefixes and inputs capped at 2048
tokens. They match Ollama's `nomic-embed-text` (cosine 1.000). AtMem uses the
full-precision model because the smaller int8 export gives different vectors
(cosine 0.955), ranked worse on a SciFact subset (nDCG@10 0.828 against 0.842),
and changes its output with batch composition.

When nothing is configured, AtMem picks the embedder in this order:

1. your own choice: `ATMEM_EMBEDDER=onnx|ollama|hashing`, or a model
   activated for the subject with `atmem semantic setup --provider ...`;
2. a local Ollama that already has `nomic-embed-text` (reused, never pulled);
3. the built-in model;
4. hashing vectors, only when no learned model can be obtained (for example
   offline before the first download). `atmem status` then says semantic search
   is off and names the fix, `atmem semantic download`.

Each set of vectors, called an epoch, is tied to the exact model digest (for the
built-in model, the SHA-256 of its ONNX file). If the model changes, or a later
AtMem release pins a newer one, memories are embedded again into a new epoch.
Vectors from different models are never mixed. If a query's model does not match
the epoch, AtMem does not search it and recall uses keyword and paraphrase
matching.

New memories are embedded automatically. If a subject has only the older
automatic hashing vectors, its memories are re-embedded automatically when there
are at most 500 of them. Larger stores are embedded by `atmem init` or `atmem
semantic setup`. Run without a path or subject, setup embeds every subject in
the AtMem Home database.

Recall never waits for a download or a large re-embedding. It refreshes the index
first only when a handful of new memories are waiting. Python code that calls
`Memory()` before the model was downloaded uses keyword matching and fetches the
model in a background process (`ATMEM_MODEL_DOWNLOAD=0` turns that off).

A match on hashing vectors alone never puts a memory into a prompt. If you chose
hashing yourself, AtMem does not replace it.

## Guided local setup

To use another model, open **Settings → Embedding model** in the dashboard,
choose one that suits your hardware and confirm once. AtMem installs the local
model if needed, builds the new vectors, checks that they cover every memory and
match the model, and only then starts using them. Changing models never changes
your memories.

The same flow on the command line (the built-in model is the first
recommendation; install `atmem[semantic]` for sentence-transformers
alternatives):

```bash
atmem semantic setup memories.db --subject user-1
```

AtMem detects your memory, architecture and accelerator, then shows compatible
models with approximate download sizes and resource notes. You can also choose
with `--provider` and `--model`. The catalog covers the built-in `onnx` model,
`ollama`, which needs a running service, and `sentence-transformers`.

Accelerator detection looks only at the platform and `PATH`, and reports
`metal`, `cuda`, `rocm`, or `none`. If physical memory cannot be measured, it is
reported as unknown, and every recommendation is still listed but marked
`memory_unverified`.

`sentence-transformers` downloads a model only after you confirm or pass
`--allow-download`. Sending requests to an Ollama endpoint or a remote
OpenAI-compatible endpoint needs a separate `--allow-egress` confirmation.
AtMem records the approval by provider, model and a digest of the configuration
without secrets. API key values are never recorded.

Setup lists the decisions you made in `decisions` and their number in
`decision_count`.

For automation, pass every decision on the command line:

```bash
atmem semantic setup memories.db --subject user-1 \
  --provider sentence-transformers \
  --model BAAI/bge-small-en-v1.5 \
  --allow-download --json
```

Setup finishes with a paraphrase smoke test. Supply your own paraphrase with
`--smoke-query`. If you refuse a download or egress, setup reports `cancelled`
and installs and contacts nothing. Keyword and fact-key search and hashing
vectors remain available.

Setup needs at least one eligible memory to build and test the vectors, so add
one first if the store is empty.

## Health and recovery

The CLI and dashboard report the same health states:

```bash
atmem semantic status memories.db --subject user-1
atmem semantic status memories.db --subject user-1 --json
atmem semantic verify memories.db --subject user-1
atmem semantic rebuild memories.db --subject user-1
```

Health is one of:

- `healthy`: model identity, dimensions, source digest and coverage all check out.
- `weak`: hashing vectors are active. Choose a catalog model for search by
  meaning.
- `missing`: no active epoch exists.
- `legacy`: the active epoch does not record enough about its model or contents
  to be checked.
- `stale`: memory content, lifecycle, generation, coverage or the household
  policy changed after the vectors were built.
- `incompatible`: model identity or dimensions do not match.
- `rebuilding`: a new epoch is incomplete or resuming.

Each epoch records a digest of the household policy it was built under. The
digest covers only the encryption state, backend and key id. Key material never
reaches the digest, the epoch or a health report. When the policy changes, health
reports `stale` with reason `policy_changed` and the vectors are marked for
rebuild. Epochs from before this digest existed are left alone and are not
reported as stale for that reason.

The dashboard's Index health card shows the provider, model, dimensions, epoch,
source digest, record count, reasons and available next actions.

A rebuild writes to a new, inactive epoch and saves its progress after each
batch. If you retry with the same model and unchanged memories, it resumes where
it stopped. Before switching, AtMem locks memory writes and rechecks generation,
forgotten records, scope, content digests, dimensions and complete coverage. The
switch then happens in one step. After an interruption, provider timeout,
dimension change or disk error, the previous valid epoch stays active. If your
memories changed during the rebuild, run `semantic rebuild` again; the partial
epoch is retired when its replacement starts.

## Recall and search

`Memory.recall` and the Mem0-compatible `Memory.search` use a subject's active
model vectors automatically. Cosine similarity suggests candidates and is
combined with the text score. Only local models are used this way: the built-in
ONNX model, `sentence-transformers`, or an Ollama/OpenAI-compatible endpoint on
loopback. Hashing vectors are skipped, and a remote endpoint is never queried
automatically. Without a model, recall still scores paraphrases with a built-in
concept lexicon; see [Mem0 compatibility](mem0-compatibility.md#relevance).

## Safe fallback

- `atmem search --mode semantic|hybrid` checks the selected epoch first and
  reloads every result from the memory database.
- Forgetting a memory purges its vectors from registered vector files. A policy
  or lifecycle change makes health stale until you repair it.
- Missing, stale, legacy, incompatible or partial epochs are not used. Use
  keyword or fact-key search, or rebuild.
- Download sizes in the catalog are approximate. Download time and retrieval
  quality depend on the model you choose.
- A similar memory can still be wrong or irrelevant. Scope, lifecycle, exclusion,
  sensitivity, generation and budget rules are applied before anything reaches a
  prompt.

The older `atmem index build|status|verify` commands still work. Prefer `atmem
semantic`, which adds health states, consent prompts and resumable rebuilding.
