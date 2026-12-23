# Data storage and backup

## Context Receipt history

For a consistent backup, stop writers and include:

- the memory store;
- its receipt journal and workspace fingerprint key;
- the signing key in each participating AtMem Home.

A SQLite database outside Home can have a `receipts.db` and a `receipts/` directory beside it. Copy the whole store directory, including separate journals for sibling databases. PostgreSQL keeps the fingerprint key in the memory database and the journal in Home. A receipt export is for offline verification. To restore operational history you also need the store and private keys. [Receipt storage and keys](website/context-receipts.md#teams-on-several-machines)

## Portable Home

AtMem keeps its data in `ATMEM_HOME`, or `~/.atmem` if that is not set. The Home
contains `config/`, `identity/`, `memory/`, `evidence/`, `artifacts/`,
`migrations/`, and the disposable `runtime/` and `indexes/` directories.
Retained original media is kept in the encrypted evidence and artifact vault. A
host path only records where it came from.

```bash
atmem home status
atmem home verify
atmem restore /path/to/copied-atmem-home
```

Stop all writers before copying a Home. Copy the complete Home, including its
identity and protected key material. One SQLite file is not enough. On the target
computer, sign in with an Administrator account from the copy. Restore opens the
copy with a disposable runtime binding and does not migrate or overwrite your
original Home.

For older layouts, migrate to a copy and verify it before you commit:

```bash
atmem home migrate --home ~/.atmem /path/to/new-portable-home
atmem home verify --home /path/to/new-portable-home
atmem home migrate --home ~/.atmem /path/to/new-portable-home --commit
atmem home adopt --home /path/to/new-portable-home
```

Migration keeps the source. Adoption rotates sessions and changes settings tied to
the machine. It does not change historical evidence bytes. Backups still contain
data you later remove from the live store, so manage their retention separately. If
you lose the keys, the encrypted content cannot be recovered.

## Legacy standalone database layouts

Older installations and standalone databases you select yourself may use:

```text
~/.atmem/memories.db
~/.atmem/memories.db.vectors.db
~/.atmem/control-plane.json
~/.atmem/migrations/<migration-id>/
```

Each persistent memory database also has a local vector file at
`<memory-db>.vectors.db`. The dashboard storage view shows its exact path, and
`atmem index status <memory-db>` reports its active and retired epochs. AtMem can
rebuild this file from the memory database. You can restore a backup without it;
recall may then use keyword and graph search until the vectors are rebuilt.

The migration directory contains the isolated OpenClaw mirror, source snapshots, restore material and control evidence. Dashboard service metadata is separate from memory, so removing the dashboard daemon does not remove memory.

Before copying a SQLite database, stop active writers or use SQLite's online
backup mechanism. Copy the database together with `-wal` and `-shm` only when
following SQLite's documented procedure. Including the vector file saves a
rebuild, but it does not show that the memory backup is complete. After
restoration, run:

```bash
atmem verify /path/to/memories.db --incremental
atmem control status
```

Protect backups as personal data. Forgetting a memory in the live database does not erase it from separate backups. You are responsible for backup retention and expiry.
