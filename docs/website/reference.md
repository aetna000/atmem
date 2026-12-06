# Reference

## Interfaces
- [CLI operations](cli.md)
- [Python memory](python.md)
- [MCP profiles and tools](mcp.md)
- [HTTP API and clients](../http-api.md)
- [OpenAPI contract](../contracts/atmem-api-v1.openapi.yaml)

## Memory and context
- [Extraction and updating](../memory-extraction.md)
- [Retrieval quality](../retrieval-quality.md)
- [Semantic search](../semantic-search.md)
- [Entity relationship graph](../entity-relationship-memory.md)
- [Governed task state](../governed-task-state.md)
- [Delegated request authentication](../contracts/delegated-request-auth-v1.md)
- [Multimodal observations](../multimodal-observations.md)

## Operations and evidence
- [Context Receipts and Trace](context-receipts.md) and [frequently asked questions](context-receipts.md#frequently-asked-questions)
- [Evidence, accounts and roles](evidence.md)
- [Agent Black Box](../agent-blackbox.md)
- [Dashboard workflow](dashboard.md)
- [Portable storage and recovery](../data-storage-and-backup.md)
- [Production service profile](../production-service.md)
- [Benchmark interpretation](../benchmarks.md)

Scope filters and lifecycle checks remain authority boundaries, whatever retrieval
strategy or intelligence provider is selected.

## Measured memory adaptation (experimental opt-in)

`atmem-memory-study --help` describes the standalone experimental runner.
The [SDK and study guide](../measured-memory-adaptation.md) document scope,
independent grading, fixed policies/memory and encrypted result inspection.
There is no automatic host integration or production qualification receipt.
