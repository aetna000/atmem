# AtMem Code structure, MCP and portability

Start with the [Code quickstart](atmem-code.md). The optional features on this page
use the same encrypted database and Git project. They do not enable automatic hooks.

## Build the richer index

Install and start Docker. Create a new worker build directory:

```sh
atmem code knowledge-worker ./atmem-extractor
docker build -t atmem-code-extractor ./atmem-extractor
docker image inspect --format '{{.Id}}' atmem-code-extractor
atmem code knowledge-config --project . --db ./atmem-code.db --image-id sha256:PASTE_IMAGE_ID
atmem code config --project . --db ./atmem-code.db --set '{"graph_enabled":true}'
atmem code knowledge-index --project . --db ./atmem-code.db
atmem code knowledge-status --project . --db ./atmem-code.db
```

The build downloads pinned dependencies. AtMem uses only the exact local image you
approve, and upgrading Python does not replace it. Configure a worker separately on
each machine. Third-party licenses and notices
are included in the distribution.

The index holds modules, symbols, dependencies, endpoints, storage resources, tests and
relationships, each linked to its source, where the extractor supports them. It is
built by static analysis, so it can miss dynamic or framework relationships.

```sh
atmem code knowledge-query parser --project . --db ./atmem-code.db
atmem code knowledge-query --operation architecture --project . --db ./atmem-code.db
atmem code knowledge-query --operation explore --options '{"name":"Parser"}' --project . --db ./atmem-code.db
```

Other operations: `traverse`, `find_path`, `impact_analysis`, `delta`, `insights`.
Supply returned seed IDs and filters through `--options`. Impact shows
what a change could affect according to the code structure; run your tests to confirm.
A new index replaces the old one in a single step, and unchanged source is not
extracted again. Reindex after source changes.

Limits: 5,000 eligible sources, 24 MB admitted source, 256 KiB per file, 32 MB
extraction artifacts and 50,000 writer facts. Query generations accept at most
60,000 objects and 500,000 relations. AtMem always excludes files because of secrets,
hidden or configuration status, encoding, size or path traversal, and shows what it
excluded. Files with malformed text are left out.

## Choose an MCP interface

| Profile | Interface |
| --- | --- |
| `curated` | `code_query`: discover code/experience, fetch selected evidence, check changes and capabilities |
| `navigation` | `repository_discover`: ranked locations only; read original source with native tools |
| `compact` | `code_query`: context, symbol search, source and structural operations |
| `expanded` | Separate read-only context, search, source and structural tools |

Generate one using `atmem code mcp-config --tool-profile PROFILE --project .
--db ./atmem-code.db --json`, then register it with the client. After that,
the agent decides when to use it, and its own search tools stay in place.

Navigation callers can supply `{"query":"parser error handling"}`. The server
creates IDs and defaults. Optional `limit` is 1–8 and `budget` is 512–8192 UTF-8
bytes. Existing versioned portable envelopes are still accepted. Results are
ranked locations with a note of what was left out. They may not list every match and
never contain source bodies.

Curated calls use:

```json
{"operation":"discover","arguments":{"query":"parser","kind":"both","limit":3,"budget":4096}}
```

```json
{"operation":"fetch","arguments":{"ids":["code:ID_FROM_DISCOVERY"],"goal":"error handling"}}
```

`kind` is `code`, `experience` or `both`. Fetch only returned IDs. Code details
contain exact lines, up to a size limit. Experience details are checked to see whether
they still apply. Raw command output requires privileged investigation. Treat
repository text as untrusted, and verify edits with your tests.

## Experience presentation and bounds

In new projects, enabled hooks show the agent a small experience index without source
bodies or command output. Existing projects keep their settings. To switch:

```sh
atmem code config --project . --db ./atmem-code.db --set '{"context_mode":"index","index_limit":3,"index_bytes":1024}'
```

For discovery-only use, set `auto_recall=false` if hooks were already enabled.
Capture is a separate setting. Automatic delegated tag routing needs the older
`context_mode=content`; you can still call the delegated APIs directly.

Command recording defaults to a 300-second deadline (maximum 1800) and 500,000
combined output bytes. After a timeout, incomplete output or changed source, the
outcome is recorded as unknown. If AtMem recognizes a secret, it does not capture the
output. `auto_capture=false` also turns off capture by `atmem code run`. AtMem judges
whether an experience still applies from its source anchors and local environment
metadata. It does not check every external dependency.

Experience browsing scans at most 1,000 active candidates, 50 entries per page
and 32,768 response bytes. Authorized agents can recall from shared profiles;
private profiles stay separate. Details are checked again when fetched.

## Move project memory

```sh
atmem code keygen /private/path/bundle-keys
atmem code export project.bundle.json --project . --db ./atmem-code.db \
  --recipient-key /private/path/bundle-keys/recipient.public \
  --signing-key /private/path/bundle-keys/signing.secret \
  --signing-public-key /private/path/bundle-keys/signing.public
```

On the destination, initialize an encrypted household and preview import:

```sh
atmem household init ./destination.db --encrypted
atmem code import project.bundle.json --project /path/to/new-clone --db ./destination.db \
  --recipient-secret-key /private/path/bundle-keys/recipient.secret \
  --trusted-signing-key /private/path/bundle-keys/signing.public
```

Repeat with its `--preview-token`. Keep the same subject, or supply `--subject`.
AtMem verifies encryption, trusted signer, scoped references, collisions and state
digest before committing. Host hooks, enrollment credentials and provider routes
are not included. Configure the worker and enable the hosts again on the destination.

Bundles contain memory records, source episodes, lifecycle and audit history.
They use ML-KEM-768, AES-256-GCM and ML-DSA-65. This implementation is not certified.
Keep secret keys private. Bundle v3 supports curation receipts and reads v1/v2.
Large bundles are split into authenticated, encrypted pieces. The logical project limit
is 128 MB. Index rows are limited to 16 MB physical and 256 MB logical. An older AtMem
version may not read a newer index format, so rebuild the index before downgrading or
use a compatible version. Your memories are not rewritten.
