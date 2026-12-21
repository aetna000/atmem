"""Release gate: recall must never fall below the locked baseline.

This exists because 2.8.0 shipped a Mem0-compatible search() that lost 6.7
points of recall@5 and nobody measured it. On 2.8.0 this test fails:
search r_any@5 0.792 < 0.875 and mrr@10 0.740 < 0.839.

Lexical mode runs in every test run (about 40 s). Semantic mode runs whenever
``ATMEM_QUALITY_SEMANTIC`` is set (release runs on every machine set it) and
fails, rather than skips, if no learned embedding model was actually used.
"""

from __future__ import annotations

import json
import os

import pytest

from tests.quality import recall_gate


def _baseline(mode: str) -> dict:
    data = json.loads(recall_gate.BASELINE.read_text())
    if mode not in data:
        pytest.fail(f"no locked {mode} baseline in {recall_gate.BASELINE.name}")
    return data[mode]


def test_lexical_recall_holds_the_baseline(tmp_path):
    measured = recall_gate.evaluate("lexical", work=tmp_path)
    assert measured["questions"] == 24
    problems = recall_gate.regressions(measured, _baseline("lexical"))
    assert not problems, "recall regressed: " + "; ".join(problems) + f"\nmeasured: {measured}"


@pytest.mark.skipif(not os.environ.get("ATMEM_QUALITY_SEMANTIC"),
                    reason="semantic gate: set ATMEM_QUALITY_SEMANTIC (release runs always do)")
def test_semantic_recall_holds_the_baseline(tmp_path):
    measured = recall_gate.evaluate("semantic", work=tmp_path)
    used = measured["embedding"]
    assert used and all(recall_gate.learned(provider) for provider in used), (
        f"semantic gate ran without a learned embedding model: {used}")
    problems = recall_gate.regressions(measured, _baseline("semantic"))
    assert not problems, "semantic recall regressed: " + "; ".join(problems) + f"\nmeasured: {measured}"


def test_semantic_beats_lexical_on_the_gate_set():
    """Learned embeddings must add recall; if they stop helping, ranking has regressed."""
    data = json.loads(recall_gate.BASELINE.read_text())
    if "semantic" not in data:
        pytest.fail("no locked semantic baseline")
    for api in recall_gate.APIS:
        assert data["semantic"][api]["mrr@10"] > data["lexical"][api]["mrr@10"], api


def test_search_and_recall_stay_fast(tmp_path):
    """2.8.0 took ~650 ms per search on this store; 2.9 takes ~20 ms. Limits are generous for slow machines."""
    measured = recall_gate.latency(work=tmp_path)
    problems = recall_gate.slow(measured)
    assert not problems, "search got slow: " + "; ".join(problems) + f"\nmeasured: {measured}"
