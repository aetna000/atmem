# Python memory API

Use AtMem directly in your Python program. It needs no hosted model. Run the
[first example](getting-started.md) first. Coming from Mem0? See [Mem0 compatibility](../mem0-compatibility.md).

## Main operations
| Call | Purpose |
| --- | --- |
| `Memory(path)` | Open a memory database and its search index |
| `remember(subject_id, message, session_id=...)` | Save a memory, with where it came from |
| `recall(subject_id, query, limit=...)` | Find matching memories |
| `history.search(query)` | Find turns in past sessions, by words and meaning |
| `history.query(sql, params)` | Run your own read-only SQL over past sessions and memories |
| `history.append(session_id, events)` | Add your app's own conversation |
| `verify(subject_id)` | Check that the stored memory was not changed |
| `close()` | Save and close |

## Who may approve procedures

If your program approves procedures, name the people who may do so when you open
`Memory`. The `actor` text is only written to the audit log:

```python
from atmem import Memory
from atmem.extract import ReviewService

memory = Memory(
    "memories.db",
    review_authorities=(
        {
            "principal_id": "owner:alice",
            "subject_id": "alice",
            "agent_id": "assistant",
            "workspace_id": "personal",
            "scopes": ("procedure",),
            "assurance": "host_authenticated",
        },
    ),
)
authorization = memory.issue_review_authorization(
    "owner:alice", scopes=("procedure",)
)
ReviewService(memory).decide(
    proposal_id,
    "approve",
    actor="display-only",
    authorization=authorization,
)
```

The issued value is bound to that `Memory` instance, configured principal,
permission, subject, agent, and workspace. AtMem refuses a value that was made up, changed
or used with another instance. In the local dashboard, an Administrator can approve directly.

`Memory.submit_proposal` refuses text that contains secrets or that you excluded.

Your program opens the database itself, so it must check who the user is. Never accept a
subject ID from a user without checking it.

## Retrieval versus injection
Direct calls to `Memory.recall` return records to your application. Context Receipts are issued at supported gateway boundaries. [Context Receipts and Trace](context-receipts.md)
To give memory to a model and record what it received, use an [adapter](integrations.md).
[Retrieval quality](../retrieval-quality.md) explains how results are chosen.

## HTTP client
`atmem.client.AtMemClient` accepts an endpoint and local credential. It is a
different interface from the embedded `Memory` class.
See the [HTTP API](../http-api.md) before you open a service to other computers.
