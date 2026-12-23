# Retrieval quality and semantic profiles

AtMem first finds memories that may be relevant, then decides whether they may go
into a prompt. The result, `atmem-retrieval-decision-v1`, classifies the original
query as `direct_support`, `background_context`, or `no_useful_memory`. By
default only direct support is injected. Dashboard queries, control-plane turns,
OpenClaw, Pydantic AI, LangGraph and the MCP `memory_recall_decision` tool all use
this decision.

## Signals and explanations

Each candidate shows how much lexical, typo-tolerant, semantic and prior signals
contributed to its score, with the version of each. Trust, recency, graph,
fact-key and AtBot sources are versioned too. Priors can reorder relevant
candidates but cannot make an irrelevant one relevant. Query expansion only helps
find candidates; support is judged against the original query. Explanations contain
record identifiers, scores, versions and reason codes. They never contain hidden
record content.

Similarity from hashing vectors is reported but cannot make a record eligible for
a prompt. When the semantic model is not healthy, keyword and fact-key retrieval
continues and AtMem withholds memory more readily.

## Activate a production semantic profile

The built-in local model is active by default. To use another one, check
recommendations and health first:

```console
atmem semantic status MEMORY_DB --subject SUBJECT --json
atmem semantic setup MEMORY_DB --subject SUBJECT --json
```

For a local Sentence Transformers model, approve the download and pin the
revision:

```console
atmem semantic setup MEMORY_DB --subject SUBJECT \
  --provider sentence-transformers --model BAAI/bge-small-en-v1.5 \
  --model-version EXACT_HUGGINGFACE_REVISION --allow-download --json
```

For Ollama, AtMem looks up and records the installed model's SHA-256 digest:

```console
atmem semantic setup MEMORY_DB --subject SUBJECT \
  --provider ollama --model nomic-embed-text --allow-download --json
```

The embedding identity records the provider, model revision or digest, dimensions,
cosine distance, L2 normalization, query and document prefixes, preprocessing,
quality class, license metadata, policy digest and epoch. If any change makes the
vectors incompatible, AtMem does not query the old epoch. Rebuild and verify it.

## Verification and rollback

Run the held-out retrieval gate and your host tests before activation. The gate
has separate calibration data and at least 20 answerable paraphrases plus 20
unrelated queries. It requires MRR@5 and no-answer accuracy of 1.0. Also test with
queries from your own field, because retrieval quality depends on the model you
choose and on your data.

To roll back, stop using the profile and rebuild another verified epoch. Your
memories are not migrated or rewritten. If an embedder, AtBot or a reranker fails,
AtMem scores locally against the query and may withhold memory. It never makes
more records eligible.

The `memory_recall` MCP tool is an older diagnostic search. Do not use its results
to decide what goes into a prompt; call `memory_recall_decision`. Optional Mem0
comparisons use the pinned manifest in `atmem/benchmark/data/mem0-oss-v1.json` and
must report the actual result.
