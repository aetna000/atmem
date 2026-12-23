# Investigate in the dashboard

## Start with the question
| View | What it answers |
| --- | --- |
| Sessions | What did this conversation or run do? |
| Memory | What is retained and eligible for retrieval? |
| Decisions | Why was context selected or withheld? |
| Audit | Which operations and governance changes were recorded? |
| Settings | How is capture, access and integration configured? |

## Go from summary to evidence
Open a session, inspect its request and response, then the context disposition and
individual tool events. An Investigator can inspect retained text and play captured
media; a Viewer sees metadata/hashes only. Export requires Evidence Collector or
Administrator access.

## Interpret gaps
The run shows separately when memory was prepared and when the agent received it. An image
is missing when the agent's program did not pass it on, or recording was off at the time.
A green integrity check means that the stored record was not changed.

For recorded gateway responses, inspect Context Receipts with the owner CLI. The governance workspace Receipts view shows uploaded activity when the service is enabled. [Context Receipts and Trace](context-receipts.md)

## If the page or run looks stale
Check the installed AtMem and bridge versions, restart long-running clients after
upgrading and send one new message. Older runs keep what was recorded then.
