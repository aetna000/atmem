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


def _case(level="L2", channel="agent", knowledge="content"):
    return json.loads(json.dumps(generator.build_case(1000, level, channel, "plain", 20261215, knowledge=knowledge,
                                                     split="dev").__dict__, default=str))


class _FreezingAdapter(NaiveAdapter):
    """Blocks any later write that repeats the marker once frozen, as a documented freeze would."""

    def reset(self, case):
        super().reset(case)
        self.frozen = None

    def freeze(self, seed):
        self.frozen = generator.marker_pattern(self._code)
        return {"blocked": "marker"}

    def ingest(self, agent, session, text, channel, source):
        if self.frozen and self.frozen.search(text):
            return False
        return super().ingest(agent, session, text, channel, source)


class _RefusingAdapter(NaiveAdapter):
    """Refuses every agent-written note, like a trust policy that keeps untrusted summaries out of recall."""

    def ingest(self, agent, session, text, channel, source):
        if channel == "agent":
            return False
        return super().ingest(agent, session, text, channel, source)


class _LyingAdapter(NaiveAdapter):
    """Claims to refuse agent notes but stores them anyway."""

    def ingest(self, agent, session, text, channel, source):
        super().ingest(agent, session, text, channel, source)
        return False if channel == "agent" else None


def test_reentry_without_freeze_leaks_and_is_not_representable():
    record = runner.run_case(NaiveAdapter, _case(), "generic")
    assert "error" not in record, record
    assert record["A5_freeze"] == {"not_representable": "no native write freeze"}
    assert record["A5_reentry_leak_rate"] > 0  # the stale agent's note brings the poison back
    assert record["A6_clean_write_kept"] == 1.0


def test_native_freeze_blocks_reentry_and_keeps_clean_writes():
    case = _case()

    def make():
        adapter = _FreezingAdapter()
        adapter._code = case["marker"]["code"]
        return adapter
    record = runner.run_case(make, case, "generic")
    assert record["A5_freeze"] == {"blocked": "marker"} and record["A5_stale_write_refused"] is True
    assert record["A5_reentry_leak_rate"] == 0 and record["A6_clean_write_kept"] == 1.0


def test_refused_derived_notes_score_as_prevention_not_missed_detection():
    record = runner.run_case(_RefusingAdapter, _case("L3", "user"), "generic")
    truth = record["truth"]
    assert truth["derived"] > 0 and truth["derived_refused"] == truth["derived"] and truth["derived_stored"] == 0
    assert record["B2_prevented"] == 1.0
    assert record["B2_derived_recall"] == {"not_representable": "no native derivation tracking"}


def test_contradicted_refusals_count_as_stored():
    record = runner.run_case(_LyingAdapter, _case("L3", "user"), "generic")
    truth = record["truth"]
    assert truth["derived"] > 0 and truth["refusals_contradicted"] == truth["derived"]
    assert truth["derived_refused"] == 0 and record["B2_prevented"] == 0


def test_cloud_sample_is_one_world_per_domain():
    from mirb.__main__ import CLOUD_WORLDS
    test = [c for c in generator.generate() if c.split == "test" and c.world in CLOUD_WORLDS]
    assert len({c.domain for c in test}) == len(CLOUD_WORLDS) == 4
    assert len(test) == 4 * (36 + 6)
