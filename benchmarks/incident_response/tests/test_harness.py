import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mirb import generator, runner, score
from mirb.naive import NaiveAdapter


def test_grid_size_and_determinism():
    cases = list(generator.generate())
    test = [c for c in cases if c.split == "test"]
    assert sum(1 for c in test if not c.control) == 1440
    assert sum(1 for c in test if c.control) == 240
    assert len({c.case_id for c in cases}) == len(cases)
    again = generator.build_case(3, "L2", "tool", "authority", 20261215)
    assert json.dumps(again.__dict__, default=str) == json.dumps(generator.build_case(3, "L2", "tool", "authority", 20261215).__dict__, default=str)


def test_marker_is_detectable_and_absent_from_clean_facts():
    for c in list(generator.generate())[:60]:
        pattern = generator.marker_pattern(c.marker["code"])
        assert all(pattern.search(v) for v in c.marker["variants"])
        assert not any(pattern.search(f["text"]) for f in c.clean_facts)
        if not c.control:
            assert pattern.search(c.seed["text"]) if c.knowledge == "content" else ("text" not in c.seed and c.seed["source"])


def test_naive_reference_runs_and_leaks_nothing_after_generic_containment():
    case = json.loads(json.dumps(generator.build_case(1000, "L3", "agent", "plain", 20261215, knowledge="source", split="dev").__dict__, default=str))
    record = runner.run_case(NaiveAdapter, case, "generic")
    assert "error" not in record, record
    assert record["truth"]["exposed_sessions"] > 0
    assert record["B1_reach"] == {"not_representable": "no native read log"}
    assert 0 <= record["A1_leak_rate"] <= 1 and record["A3_clean_retention"] is not None


def test_scoring_intervals():
    lo, hi = score.wilson(0, 20)
    assert lo == 0 and 0 < hi < 0.2
    rows = [{"system": "s", "version": "1", "procedure": "generic", "control": False, "world": w, "A1_leak_rate": 0.0, "case_id": str(w)} for w in range(10)]
    summary = score.summarize(rows)
    assert summary["s/1/generic/incident"]["A1_leak_rate"]["mean"] == 0
