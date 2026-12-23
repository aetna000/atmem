# Measured memory adaptation (opt-in add-on)

AtMem includes a study runner and an owner-only SDK that measure how a change to
memory use affects an agent's results. You start each study yourself. AtMem records
the real task outcomes and scores them with a grader that your application owns.

A study does not train model weights or change a running agent. It never activates
instructions or approves them for production. Your existing memory, feedback,
capture and host settings stay as they are.

## Install and inspect without spending

Use Python 3.10 to 3.15 in a separate environment:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install 'atmem[code]==2.9.1'
python -m pip check
atmem-memory-study --help
```

On Python 3.15, install `atmem==2.9.1` without the `code` extra. The extra pins an
SQLCipher version that has no Python 3.15 build, and the default install already
includes encryption.

`--help`, `report` and `inspect` never call a model. The release source also has a
[contract example](../examples/memory_adaptation_contract.py) that runs without a
model and uses the real encrypted store.

## What the runner compares

Every task starts with a fresh model context, the same model and settings, the same
read-only SQLite tools and a limit of 15 queries. The study reports four conditions:

- No memory: the agent gets no information from earlier tasks.
- Bounded transcript: an equal sample of the original training observations.
- Generic notes: one short summary written under fixed general instructions.
- Revised notes: a summary of the same training evidence, written after one revision
  of the LOAD/OFFLOAD instructions based on that evidence.

The revised condition changes the instructions and the notes together, so the study
measures their combined effect. All four conditions run separately from AtMem's
normal recall API. The generic notes are a baseline for the study and do not
represent AtMem recall.

Before the first model call, the study fixes the data hashes, the list of cases, the
grader and code versions, the runtime settings and the spending limits:

- Training questions 1–10 produce the observations.
- Validation questions 11–15 choose between the generic notes and one revision. The
  revision must earn a higher reward without losing accuracy. A tie keeps the generic
  notes.
- Final questions 16–30 and changed-data questions 101–105 are used only for scoring.
  They cannot change the notes, the instructions or the choice.

Both sets of instructions and notes are frozen before the final questions run. The
revision's result is reported even when it is rejected. The runner does not retry,
tune or replace questions after seeing final results.

The benchmark's correct answers and SQL are never shown to the model or to the note
writers. The grader checks the agent's actual output against separately verified SQL.
It records where it disagrees with the original benchmark's parser, which accepts the
first number it finds. A failed task earns zero reward. A correct answer earns
`1 - exploratory_queries/15`. A model saying it succeeded, or having been shown a
note or passage, does not count as success.

## Prepare the public benchmark on a separate data volume

The adapted CL-Bench study needs about 830 MB for its two SQLite files. Keep them
out of your normal AtMem Home. Choose your own external directory:

```sh
mkdir -p /path/to/external/clbench-db
cd /path/to/external/clbench-db
curl --fail --location --output products.db https://huggingface.co/datasets/continual-learning-bench/database-exploration/resolve/a0cc57eeb9a54f01c0490a1b46cb705b4e05aa19/products.db
curl --fail --location --output products_drifted.db https://huggingface.co/datasets/continual-learning-bench/database-exploration/resolve/a0cc57eeb9a54f01c0490a1b46cb705b4e05aa19/products_drifted.db
curl --fail --location --output questions.json https://raw.githubusercontent.com/pgasawa/continual-learning-bench/5f8c50eb1e84b2eda2ef4faff757dfc812a0ea26/data/database_exploration/questions.json
curl --fail --location --output questions_post_drift.json https://raw.githubusercontent.com/pgasawa/continual-learning-bench/5f8c50eb1e84b2eda2ef4faff757dfc812a0ea26/data/database_exploration/questions_post_drift.json
```

The runner checks every SHA256 and the correct SQL before it calls a model. The
benchmark code is Apache-2.0. The Hugging Face dataset has no license card of its own
and derives from Amazon Reviews 2023, so do not redistribute the downloaded files.
See [research/provenance](../specs/052-measured-memory-adaptation/research.md).

## Explicit paid execution

Set `OPENROUTER_API_KEY` in the process environment, or supply a private env file
with that variable (`OPEN_ROUTER` also works). Never paste credentials into the
manifest or commit them. The runner reads only the selected provider credential. It
does not source or execute the env file.

```sh
atmem-memory-study run \
  --data /path/to/external/clbench-db \
  --home /path/to/external/fresh-study-home \
  --allow-paid-public-benchmark
```

This command sends excerpts of the public benchmark's questions, schema and query
results to OpenRouter/OpenAI, using the pinned `openai/gpt-6-luna` route. Do not use it
to send private customer data. If that endpoint becomes unavailable, the runner does
not switch to another model or provider. You cannot change the instructions or
settings during a study.

A study stops at 800 calls, 2 million tokens, USD 3, 90 minutes or 32 MiB of reserved
evidence, whichever comes first. If the outcome of a call is unknown, its worst-case
token and cost charge still counts. The evidence limit does not include encryption,
history or filesystem overhead, which is measured separately. HTTP timeouts use the
time remaining, and a late response cannot earn a grade. The runner never retries or
resumes a paid call automatically.

The first study made 497 calls across all phases and cost USD 0.07761425. Setup costs
were separate and are listed in the evidence linked under
[Recorded outcome](#recorded-outcome).

A malformed or cut-off model response counts as a failed task. If a provider result is
uncertain, storage is corrupt or locked, or a limit is reached, the study stops with
an incomplete summary. Keep a failed study. Do not rerun the final cases until you get
the result you want.

## Retention, inspection and cleanup

Each study needs its own new Home. The runner does not touch your regular Home,
existing memory, accounts or running agents. It stores exact requests, responses, tool
calls, results, notes and grades in AtMem's encrypted feedback ledger. The new vault
uses feedback format 4. AtMem versions without support for that format refuse to open
it, and you cannot downgrade it in place.

The file `.study-access.json` holds the study credential and is readable only by its
owner. Keep the Home, its identity and key directories and this credential together
and private. Anyone who has all the keys and credentials can read the study. The
credential file is for local use and is not a sign-in system for remote users.

```sh
atmem-memory-study report --home /path/to/external/fresh-study-home
atmem-memory-study inspect --home /path/to/external/fresh-study-home
```

`report` prints metrics without content. `inspect` prints the full trial and model
evidence, which may include public dataset content, so protect any file you redirect
it to. Each inspection adds an audit entry. An incomplete study shows its phase, its
attempts and the resources charged. The encrypted Home and keys keep the exact
exchanges even if the original agent logs are gone.

Keep the content-free preregistration and summary, plus any evidence you need for
review. When you finish, remove only the study Home, the downloaded database files and
the environment you created. The runner starts no service or container. Removing the
Home does not erase copies kept by the model provider.

## Trusted SDK boundary

`atmem.feedback.adaptation.AdaptationService` attaches to `FeedbackService`. Only an
owner with a fixed `FeedbackScope` can register, run, inspect or close a study. Your
application registers the verifier code and pins its version. The SDK pins and audits
these callbacks, and your application is responsible for their correctness. An agent
cannot supply verifier results or activate a policy. Models only propose text of
limited length. Study administration is not available through MCP.

## Recorded outcome

In the first study, the revised notes did not score higher than the generic notes, so
the generic notes were kept, and the agent without memory answered the most final
questions correctly. That study covered one group of related databases, 20 final
questions and one seed; see the
[complete evidence](../specs/052-measured-memory-adaptation/implementation-evidence.md)
for the scores. In a [separate check](../specs/053-matched-atmem-comparison/evidence.md)
on six database questions, runs with and without AtMem memory scored the same, and the
memory runs used more tokens and API spend.
