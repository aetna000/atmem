# Context Receipts validation

Tests run on macOS with Python 3.12. From the repository root, the package, MCP transports, stores, CLI and public guides can be checked with the commands below. The optional database test requires a disposable PostgreSQL DSN. The host-specific logs use the scratch directory supplied for this task.

```sh
p=/Volumes/MEM0/atmem-acceptance/2026-12-06/receipts/pkg
. "$p/env.sh"
python -m pytest -q tests/receipts tests/gateway tests/governance tests/storage tests/test_storage_packaging.py tests/test_memory.py tests/test_mcp.py tests/test_mcp_strict_proxy.py tests/test_governed_mcp.py tests/test_guarded_mcp.py tests/test_guarded_mcp_clients.py tests/test_feedback_cli_mcp.py tests/test_context_engine_discovery.py tests/test_cli.py tests/test_cli_guidance.py --tb=short --basetemp "$p/tmp/qa-focused"
python -m pytest -q tests/gateway/test_sources.py tests/receipts/test_gateway.py --tb=short --basetemp "$p/tmp/final-gateway"
python -m pytest -q tests/receipts --tb=short --basetemp "$p/tmp/closing-receipts"
python -m pytest -q -s tests/receipts/test_gateway.py::test_ten_item_read_overhead --basetemp "$p/tmp/final-latency"
python -m pytest -q tests/receipts/test_gateway.py::test_cli_real_commands_json_and_ambiguity tests/test_documentation.py tests/test_spec_task_inventory.py --tb=short --basetemp "$p/tmp/corrected"
python tools/check_spec_tasks.py
ATMEM_CODE_SKIP_HOST_PROBES=1 python -m pytest -q --tb=short --basetemp "$p/tmp/regression"
python tools/check_invariants.py --report "$p/invariants.json"
python -m pytest -q tests/test_documentation.py --tb=short --basetemp "$p/tmp/final-docs"
python scripts/check_website_docs.py
python scripts/check_feedback_docs.py
"$p/qa/bin/ruff" check --no-cache atmem/receipts tests/receipts
"$p/qa/bin/ruff" format --check --no-cache --line-length 108 atmem/receipts tests/receipts
PYTHONPATH="$p/qa:$PYTHONPATH" python -m mypy --cache-dir "$p/cache/mypy" --follow-imports=silent --ignore-missing-imports --check-untyped-defs atmem/receipts
git diff --check
cmp tests/receipts/test-vectors.json /Volumes/MEM0/git/atmem_ai.ai/ctxproof/docs/test-vectors.json
```

For the PostgreSQL integration test, the host sandbox refused native `initdb`'s shared-memory allocation. This substitute exercises the actual psycopg wire driver and PostgreSQL engine compiled to WebAssembly. It verifies two independent signing keys, one store key, identical commitments and overlapping retrieval holds across two client connections.

```sh
PYTHONPATH="$p/qa:$PYTHONPATH" \
ATMEM_TEST_POSTGRES_DSN='postgresql://postgres@127.0.0.1:25685/postgres?sslmode=disable' \
"$p/pg-check/node_modules/.bin/pglite-server" -p 25685 -h 127.0.0.1 -m 4 \
  --run "python -m pytest -q tests/receipts/test_gateway.py -k postgres_shared_key"
```

## Results

| Gate | Result |
| --- | --- |
| Relevant test suites | 265 passed, 1 skipped in 381.93 s. The skipped optional PostgreSQL test passed separately. |
| Final receipt suite | 118 passed, 1 optional PostgreSQL skip in 20.65 s. |
| Source routing and product regressions | 34 passed, 1 optional PostgreSQL skip in 22.83 s. The native source alias and the memory gateway produced the same commitment for the same record. |
| Ten-item MCP read | 101 timed calls per mode after warm-up. Final median 0.806 ms disabled and 4.920 ms enabled, an increase of **4.114 ms**. A second measurement during concurrent testing gave 0.884 ms disabled and 5.225 ms enabled, an increase of 4.341 ms. Product target 5 ms, automated CI limit 25 ms. |
| Repository-wide pytest | 4,550 passed, 204 skipped, 13 failed in 3,116.88 s. The run overlapped implementation and its three feature-related failures passed in the final targeted rerun. See the breakdown below. |
| Corrected verifier, tool catalog and task inventory | 24 passed in 8.14 s. The inventory parser accepted all eight new task IDs. |
| Store integration | 1 passed, 17 deselected against PGlite. |
| Independent cloud fixture | The package verified the receipt signature, pack, preceding digest and signed tree head of the shared cloud acceptance fixture `cloud/signed-batch.json`. |
| Package wheel | Built the existing 2.4.0 wheel in scratch, installed it to an isolated target and ran `python -m atmem.cli receipts --json` from outside the checkout. It returned enabled with zero issuance failures. Reproduce with `bash "$p/wheel-smoke.sh"`. |
| Lint and types | Ruff checks passed, 31 files formatted. Mypy passed on 22 modules. All 31 new Python files parsed with Python 3.10 grammar. A separate undefined-name scan of integration modules found the existing `TaskStateError` issue in the task CLI. The same scan on HEAD reproduces it. |
| Invariants | 13 passed. |
| Public docs | 15 repository documentation tests passed. Inventory valid, 85 pages at the existing package version 2.4.0. The governed tool inventory and documentation check also passed. |
| Protocol vectors | Byte-identical to the reference. SHA-256 `360f648434b595f72bdeb4701be741e65c41aad06a23725d4fe29aff03a3dac9`. |

The cloud upload test intercepts the governance client's serialized HTTP request, verifies the field sets, signatures, ordered commitments and byte limit, and checks for the absence of memory text, local titles, salts and workspace secrets. Team trace and witness responses use local fixtures. Production cloud publication and live witness validation are outside this package check.

The additional integration-module undefined-name scan and its comparison with the base revision used:

```sh
"$p/qa/bin/ruff" check --no-cache --select E9,F63,F7,F82 atmem/cli.py atmem/context_engine/discovery_mcp.py atmem/gateway/{http,mcp,service}.py atmem/mcp/{governed,server,strict_proxy}.py atmem/memory.py atmem/store/{postgres,sqlite}.py
git show HEAD:atmem/cli.py | "$p/qa/bin/ruff" check --no-cache --select E9,F63,F7,F82 --stdin-filename atmem/cli.py -
```

## Repository-wide failure breakdown

- The receipt CLI verifier invocation, public MCP catalog and Spec Kit task ID format were corrected. The targeted rerun above includes all three original failures.
- Seven host-isolation or process-lifecycle tests failed. The environment refused nested macOS sandbox profiles or process inspection with `ps`. These cover two DolphinBench sandbox tests, one descendant-stop test, three code replay isolation tests and one managed provider stop test.
- The two benchmark archive tests require an internal key directory. The requested scratch location is under `/Volumes`, which their guards reject.
- One optional Cognee differential found the expected directory but Git reported it was not a repository, so it could not load the pinned upstream source.

Raw results are in the requested scratch directory in `regression.log`, `corrected.log`, `qa-focused.log`, `closing-receipts.log`, `pg-final.log` and `final-benchmark.log`. The full tree was not rerun after the three fixes.

The large disposable test databases and wheel-build trees were removed. A managed provider fixture and an earlier PGlite helper remained bound to loopback at the end of the run. The sandbox denied termination signals. They were last identified as the fixture Python process at PID 61098 (port 55756) and the fixture Node process at PID 35266 (port 25433). The provider test metadata is retained under `tmp/regression/test_managed_service_health_si0`. Recheck ownership before stopping either process from the host.
