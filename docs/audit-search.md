# Audit search and investigation

You can start an investigation without a memory ID.

```bash
atmem search memories.db "preferred airport" --subject user-1
atmem trace memories.db "preferred airport" --subject user-1
atmem trace memories.db --record rec_123 --subject user-1
```

These `atmem trace DATABASE` commands inspect the audit trail in an existing database. To follow signed Context Receipts instead, use `atmem trace RECORD_ID --db memories.db --subject user-1`. [Context Receipts and Trace](website/context-receipts.md)

Search covers saved memories, media observations, source episodes, retrievals and audit events. Filters include status, session, event type, actor and time range. Semantic or hybrid mode can also find paraphrases when a verified semantic index is available.

```bash
atmem search memories.db "travel preference" --subject user-1 \
  --mode hybrid --since 2026-08-01 --format json --output investigation.json
```

The dashboard adds compound filters, histogram, pivots, cursor pagination, saved local views and JSON, NDJSON, CSV or text export. Click a record to see its chain:

```text
source → interpretation → admission → recall → context injection → response
```

A step appears only when there is evidence for it. Older imports may say `not recorded`.

Investigator access logging is optional. `--access-actor` records the name the caller supplies and does not authenticate it. Authenticate the investigator before you pass it.
