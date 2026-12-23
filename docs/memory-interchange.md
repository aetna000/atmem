# Neutral memory interchange and Mem0 migration

AtMem exports memories to a line-delimited JSON archive. The file starts with an `atmem-memory-archive-v1` manifest,
followed by one record per line, each with its own digest. Every record carries its tenant, subject, workspace and
agent scope, its lifecycle state, source metadata, evidence and any supported history.

## Import

Importing from Mem0 keeps source IDs, content, metadata and source timestamps. Fields AtMem does not recognize are
counted in `unsupported_fields` and are not imported. That includes vectors, graphs and credentials. You must give a
complete scope. If any part is missing, the import stops with an error.

Start with `dry_run()` to see what an import would do. The same input gives the same plan. Conflicts and sensitive
records need your approval before you can commit. Records are committed in atomic batches with saved checkpoints. If
an import is interrupted, run it again and it continues after the last completed batch. Importing the same archive
again returns the receipt from the first run.

Rollback forgets only the records that the run created. It does not restore fields listed as unsupported in the
mapping report, so back up your memory before a large migration.

## Export

An export reads your memories as they are when it runs, and includes only active ones unless you ask for inactive
ones too. Its receipt contains digests of the archive file and of the set of records.
