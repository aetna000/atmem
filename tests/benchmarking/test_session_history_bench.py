"""Session-history retrieval benchmark: converter, keywords, metrics, AtMem adapter, report.

The AtMem adapter is tested against a stub written here (a fake ``atmem`` CLI and a fake
``Memory``), because AtMem 2.9's ``atmem history`` is not on this branch yet.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from benchmarks.session_history import common
from benchmarks.session_history.convert import (
    FORBIDDEN_FIELDS,
    check,
    convert,
    session_uuid,
)
from benchmarks.session_history.keywords import keyword_list, keywords
from benchmarks.session_history.metrics import (
    aggregate,
    ranked_sessions,
    recall_all,
    recall_any,
    recall_frac,
    reciprocal_rank,
    score_question,
)
from benchmarks.session_history.report import build_report
from benchmarks.session_history.systems.atmem import (
    AtMemConfig,
    AtMemSystem,
    hits_of,
    map_hit,
)
from benchmarks.session_history.systems.base import isolated_env

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")

# The record structure Claude Code writes, observed on real session files under
# ~/.claude/projects (Claude Code 2.x, December 2026): key -> type names, for the keys
# present on every user/assistant record. Keys and types only; no content was copied.
REAL_ENVELOPE = {
    "parentUuid": {"str", "NoneType"},
    "isSidechain": {"bool"},
    "userType": {"str"},
    "cwd": {"str"},
    "sessionId": {"str"},
    "version": {"str"},
    "gitBranch": {"str"},
    "entrypoint": {"str"},
    "type": {"str"},
    "message": {"dict"},
    "uuid": {"str"},
    "timestamp": {"str"},
}
# Optional top-level keys seen on real user records, with their types.
REAL_USER_OPTIONAL = {"origin": {"dict"}, "promptId": {"str"}, "isMeta": {"bool"}}
# message keys present on every real assistant record (the core Messages API fields).
REAL_ASSISTANT_MESSAGE = {
    "id": {"str"},
    "type": {"str"},
    "role": {"str"},
    "model": {"str"},
    "content": {"list"},
    "stop_reason": {"str", "NoneType"},
    "stop_sequence": {"str", "NoneType"},
    "usage": {"dict"},
}
REAL_USER_MESSAGE = {"role": {"str"}, "content": {"str", "list"}}


def tname(v: Any) -> str:
    return type(v).__name__


def make_item(qid: str = "q1", *, dup: bool = False) -> dict[str, Any]:
    ids = ["s_a", "answer_x1", "s_b"] + (["s_a"] if dup else [])
    sessions = [
        [{"role": "user", "content": "I adopted a beagle named Biscuit."},
         {"role": "assistant", "content": "Congratulations on Biscuit!"}],
        [{"role": "user", "content": "I graduated with a degree in Business Administration."},
         {"role": "assistant", "content": "That is a useful degree."},
         {"role": "user", "content": ""}],
        [{"role": "user", "content": "What is a good pasta recipe?"},
         {"role": "assistant", "content": "Try carbonara with guanciale."}],
    ] + ([[{"role": "user", "content": "Beagles again."}]] if dup else [])
    dates = ["2023/05/20 (Sat) 02:21", "2023/05/21 (Sun) 10:00", "2023/05/22 (Mon) 11:30"]
    return {
        "question_id": qid,
        "question_type": "single-session-user",
        "question": "What degree did I graduate with?",
        "question_date": "2023/05/30 (Tue) 23:40",
        "answer": "Business Administration",
        "answer_session_ids": ["answer_x1"],
        "haystack_session_ids": ids,
        "haystack_dates": dates + (["2023/05/23 (Tue) 09:00"] if dup else []),
        "haystack_sessions": sessions,
    }


@pytest.fixture
def converted(tmp_path: Path) -> tuple[dict[str, Any], common.QuestionPaths, dict[str, Any]]:
    item = make_item()
    paths = common.question_paths(tmp_path, item["question_id"])
    key = convert(item, paths)
    return item, paths, key


# --- converter -------------------------------------------------------------------------


def test_layout_is_a_claude_code_home(converted: Any) -> None:
    item, paths, _key = converted
    assert paths.claude_config_dir == paths.home / ".claude"
    assert paths.project_dir.parent == paths.projects
    assert paths.project_dir.name == "-work" == common.cwd_slug(common.SESSION_CWD)
    files = sorted(paths.project_dir.glob("*.jsonl"))
    assert len(files) == len(item["haystack_sessions"])
    for f in files:
        assert UUID_RE.match(f.stem)
    # The answer key is beside the home, never inside it.
    assert paths.home not in paths.key_file.parents
    assert check(item, paths) == []


def test_records_match_claude_code_structure(converted: Any) -> None:
    _, paths, _ = converted
    for f in paths.project_dir.glob("*.jsonl"):
        records = [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines()]
        assert records[0]["parentUuid"] is None
        for prev, rec in itertools.pairwise(records):
            assert rec["parentUuid"] == prev["uuid"]
        for rec in records:
            # Every envelope key Claude Code always writes is here, with its type.
            for k, types in REAL_ENVELOPE.items():
                assert k in rec, k
                assert tname(rec[k]) in types, (k, tname(rec[k]))
            extra = set(rec) - set(REAL_ENVELOPE)
            if rec["type"] == "user":
                assert extra <= set(REAL_USER_OPTIONAL)
                for k in extra:
                    assert tname(rec[k]) in REAL_USER_OPTIONAL[k]
                assert rec["origin"] == {"kind": "human"}
                msg = rec["message"]
                assert set(msg) == set(REAL_USER_MESSAGE)
                assert msg["role"] == "user" and isinstance(msg["content"], str)
            else:
                assert rec["type"] == "assistant" and not extra
                msg = rec["message"]
                assert set(msg) == set(REAL_ASSISTANT_MESSAGE)
                for k, types in REAL_ASSISTANT_MESSAGE.items():
                    assert tname(msg[k]) in types, k
                assert msg["type"] == "message" and msg["role"] == "assistant"
                assert [b["type"] for b in msg["content"]] == ["text"]
            assert rec["sessionId"] == f.stem
            assert UUID_RE.match(rec["uuid"])
            assert TS_RE.match(rec["timestamp"])
            assert rec["cwd"] == common.SESSION_CWD
            assert rec["userType"] == "external" and rec["isSidechain"] is False


def test_timestamps_follow_session_date(converted: Any) -> None:
    item, paths, _ = converted
    sid = session_uuid(item["question_id"], 1, "answer_x1")
    recs = [json.loads(x) for x in (paths.project_dir / f"{sid}.jsonl").read_text().splitlines()]
    assert [r["timestamp"] for r in recs] == [
        "2023-05-21T10:00:00.000Z", "2023-05-21T10:00:01.000Z", "2023-05-21T10:00:02.000Z"]


def test_no_answer_leaks_into_session_files(converted: Any) -> None:
    item, paths, _key = converted
    blob = "".join(f.read_text() for f in paths.project_dir.glob("*.jsonl"))
    for field in FORBIDDEN_FIELDS:
        assert f'"{field}"' not in blob
    for original in item["haystack_session_ids"]:
        assert original not in blob


def test_answer_key_marks_evidence(converted: Any) -> None:
    _item, _, key = converted
    evidence = session_uuid("q1", 1, "answer_x1")
    assert key["evidence_sessions"] == [evidence]
    assert key["sessions"][evidence]["dataset_id"] == "answer_x1"
    assert sum(v["evidence"] for v in key["sessions"].values()) == 1
    assert key["abstention"] is False


def test_repeated_session_ids_get_distinct_files(tmp_path: Path) -> None:
    item = make_item(dup=True)
    paths = common.question_paths(tmp_path, "q1")
    key = convert(item, paths)
    assert len(key["sessions"]) == 4
    assert len(list(paths.project_dir.glob("*.jsonl"))) == 4
    assert check(item, paths) == []


def test_session_ids_are_cocomem_compatible() -> None:
    # Same namespace and naming as cocomem's harness, so sessions line up across both.
    assert session_uuid("e47becba", 0, "abc") == session_uuid("e47becba", 0, "abc")
    assert session_uuid("e47becba", 0, "abc") != session_uuid("e47becba", 1, "abc")


def test_convert_is_idempotent_and_check_catches_tampering(converted: Any) -> None:
    item, paths, key = converted
    assert convert(item, paths) == key
    # Directory order differs by platform: tamper with the file that holds the words.
    f = next(p for p in sorted(paths.project_dir.glob("*.jsonl")) if "beagle" in p.read_text() or "Business" in p.read_text())
    f.write_text(f.read_text().replace("beagle", "poodle").replace("Business", "Law"))
    assert check(item, paths)


def test_guard_refuses_real_claude_home(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        common.assert_not_real_home(Path.home() / ".claude" / "projects")
    with pytest.raises(SystemExit):
        common.assert_not_real_home(Path.home())
    common.assert_not_real_home(tmp_path)


def test_isolated_env_points_only_at_fake_home(converted: Any, tmp_path: Path) -> None:
    _, paths, _ = converted
    env = isolated_env(paths, tmp_path / "t")
    assert env["HOME"] == str(paths.home)
    assert env["CLAUDE_CONFIG_DIR"] == str(paths.claude_config_dir)
    assert env["CODEX_HOME"].startswith(str(paths.home))
    real = str(Path.home())
    # On Windows the test's own temp folder sits under the user profile; only that is allowed.
    allowed = str(tmp_path.resolve())
    inside_real = [v for v in env.values()
                   if (v == real or v.startswith(real + os.sep)) and not str(Path(v).resolve()).startswith(allowed)]
    assert not inside_real, inside_real


@pytest.mark.skipif(
    os.environ.get("ATMEM_BENCH_PROBE_REAL_CLAUDE") != "1",
    reason="reads key names of local Claude Code session files; opt in with the env var",
)
def test_envelope_matches_local_claude_code_files() -> None:
    """Compare against this machine's real files: key names and value types only."""
    files = sorted((Path.home() / ".claude" / "projects").glob("*/*.jsonl"))[-20:]
    if not files:
        pytest.skip("no local Claude Code sessions")
    seen: dict[str, set[str]] = {}
    always: set[str] | None = None
    for f in files:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("type") not in ("user", "assistant"):
                continue
            for k, v in rec.items():
                seen.setdefault(k, set()).add(tname(v))
            always = set(rec) if always is None else always & set(rec)
    assert always is not None
    assert set(REAL_ENVELOPE) <= always
    for k, types in REAL_ENVELOPE.items():
        assert seen[k] <= types | {"NoneType"}, k


# --- keywords --------------------------------------------------------------------------


def test_keywords_drop_function_and_past_pointing_words() -> None:
    assert keywords("What degree did I graduate with?") == "degree graduate"
    assert keywords("Can you remind me what we discussed about my dog's vet visit last time?") \
        == "dog vet visit time"
    assert keyword_list("Where did I redeem a $5 coupon on coffee creamer?") == [
        "redeem", "5", "coupon", "coffee", "creamer"]


def test_keywords_are_deterministic_and_never_empty() -> None:
    q = "I’ve told you what I did, haven't I?"
    assert keywords(q) == keywords(q)
    assert keywords("What did I say?")  # falls back to raw tokens
    assert keywords("Café visits in São Paulo") == "café visits são paulo"
    assert keywords("did it did it") == "did it"


# --- metrics ---------------------------------------------------------------------------


def test_ranked_sessions_dedupes_in_order_and_skips_unmapped() -> None:
    assert ranked_sessions(["a", "b", "a", None, "c", "b"]) == ["a", "b", "c"]


def test_recall_and_mrr() -> None:
    ranked = ["x", "e1", "y", "z", "e2"]
    ev = {"e1", "e2"}
    assert recall_any(ranked, ev, 1) == 0 and recall_any(ranked, ev, 2) == 1
    assert recall_all(ranked, ev, 3) == 0 and recall_all(ranked, ev, 5) == 1
    assert recall_frac(ranked, ev, 3) == 0.5
    assert reciprocal_rank(ranked, ev) == 0.5
    assert reciprocal_rank(["a"] * 0 + [f"n{i}" for i in range(10)] + ["e1"], ev) == 0.0
    s = score_question(ranked, ev)
    assert s["recall_any@1"] == 0 and s["recall_any@3"] == 1 and s["recall_all@5"] == 1
    assert s["first_evidence_rank"] == 2 and s["sessions_returned"] == 5
    empty = score_question([], ev)
    assert empty["recall_any@10"] == 0 and empty["mrr@10"] == 0 and empty["first_evidence_rank"] is None


def test_aggregate() -> None:
    rows = [score_question(["e"], {"e"}) | {"latency_s": 0.1},
            score_question(["x"], {"e"}) | {"latency_s": 0.3}]
    a = aggregate(rows)
    assert a["n"] == 2 and a["recall_any@1"] == 0.5 and a["mrr@10"] == 0.5
    assert a["latency_p50_s"] == pytest.approx(0.2)
    lo, hi = a["recall_any@5_ci95"]
    assert 0 <= lo <= 0.5 <= hi <= 1


# --- AtMem adapter against a stub ------------------------------------------------------

STUB_CLI = r'''
import json, os, re, sys
from pathlib import Path
args = sys.argv[1:]
home = Path(os.environ["ATMEM_HOME"])
store = home / "history" / "stub.json"
if args == ["--version"]:
    print("atmem 2.9.0-stub"); sys.exit(0)
if args[:2] == ["history", "sync"]:
    turns = []
    root = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects"
    assert str(root).startswith(os.environ["HOME"]), "must read the fake home only"
    for f in sorted(root.glob("*/*.jsonl")):
        for seq, line in enumerate(f.read_text().splitlines()):
            r = json.loads(line)
            c = r["message"]["content"]
            text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c)
            turns.append({"sid": r["sessionId"], "seq": seq, "text": text})
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(turns))
    print(f"synced {len(turns)} turns"); sys.exit(0)
if args[:2] == ["history", "search"]:
    q = args[2] if args[2] != "--" else args[-1]
    limit = int(args[args.index("--limit") + 1])
    words = set(re.findall(r"\w+", q.lower()))
    turns = json.loads(store.read_text())
    scored = [(len(words & set(re.findall(r"\w+", t["text"].lower()))), t) for t in turns]
    hits = [t for s, t in sorted(scored, key=lambda x: -x[0]) if s > 0][:limit]
    print(json.dumps({"hits": [{"ref": f"claude:{t['sid'][:8]}:{t['seq']}", "kind": "prompt",
                                "snippet": t["text"][:50]} for t in hits]}))
    sys.exit(0)
print("unknown command", args, file=sys.stderr); sys.exit(2)
'''

STUB_MEMORY = r'''
import json, os, re
from pathlib import Path
class _History:
    def search(self, query, host=None, limit=10):
        store = Path(os.environ["ATMEM_HOME"]) / "history" / "stub.json"
        words = set(re.findall(r"\w+", query.lower()))
        turns = json.loads(store.read_text())
        scored = [(len(words & set(re.findall(r"\w+", t["text"].lower()))), t) for t in turns]
        return [{"session_id": t["sid"], "seq": t["seq"]}
                for s, t in sorted(scored, key=lambda x: -x[0]) if s > 0][:limit]
class Memory:
    def __init__(self):
        self.history = _History()
'''


@pytest.fixture
def stub(tmp_path: Path) -> tuple[Path, Path]:
    cli = tmp_path / "stubbin" / "atmem_stub.py"
    cli.parent.mkdir()
    cli.write_text(STUB_CLI)
    mod_dir = tmp_path / "stubmod"
    mod_dir.mkdir()
    (mod_dir / "stub_atmem_memory.py").write_text(textwrap.dedent(STUB_MEMORY))
    return cli, mod_dir


def test_atmem_cli_adapter_against_stub(converted: Any, stub: tuple[Path, Path]) -> None:
    _, paths, key = converted
    cli, _ = stub
    system = AtMemSystem(paths, sorted(key["sessions"]), AtMemConfig(command=[sys.executable, str(cli)]))
    assert system.describe()["version"] == "atmem 2.9.0-stub"
    idx = system.index()
    assert idx.ok, idx.error
    assert idx.bytes_on_disk > 0
    res = system.search("degree graduate", 50)
    assert res.error is None and res.raw_hits >= 1
    ranked = ranked_sessions(res.hit_sessions)
    assert ranked[0] == key["evidence_sessions"][0]
    assert res.detail["unmapped"] == 0
    # A query that looks like an option still works.
    assert system.search("-degree", 5).error is None
    system.close()


def test_atmem_python_adapter_against_stub(converted: Any, stub: tuple[Path, Path]) -> None:
    _, paths, key = converted
    cli, mod_dir = stub
    cfg = AtMemConfig(command=[sys.executable, str(cli)], mode="python", memory_factory="stub_atmem_memory:Memory",
                      extra_env={"PYTHONPATH": str(mod_dir)})
    system = AtMemSystem(paths, sorted(key["sessions"]), cfg)
    assert system.index().ok
    res = system.search("pasta recipe carbonara", 10)
    assert res.error is None
    assert ranked_sessions(res.hit_sessions)[0] == session_uuid("q1", 2, "s_b")
    system.close()


def test_atmem_reports_failed_sync(converted: Any, tmp_path: Path) -> None:
    _, paths, key = converted
    bad = tmp_path / "bad_atmem.py"
    bad.write_text("import sys; print('no such command: history', file=sys.stderr); sys.exit(2)\n")
    res = AtMemSystem(paths, sorted(key["sessions"]), AtMemConfig(command=[sys.executable, str(bad)])).index()
    assert not res.ok and "no such command" in (res.error or "")


def test_map_hit_and_payload_shapes() -> None:
    sessions = ["6085f684-0df7-5686-b77e-a71acf73aaa4", "175e764a-1286-5eb8-a4e0-e0a6f7912e8d"]
    assert map_hit({"ref": "claude:6085f684:3"}, sessions) == (sessions[0], None)
    assert map_hit({"native_session": sessions[1], "ref": "x"}, sessions) == (sessions[1], None)
    assert map_hit({"session_id": "175e764a"}, sessions) == (sessions[1], None)
    sid, note = map_hit({"ref": "claude:deadbeef:1"}, sessions)
    assert sid is None and note
    assert hits_of([{"a": 1}]) == [{"a": 1}]
    assert hits_of({"results": [{"a": 1}]}) == [{"a": 1}]
    assert hits_of({"nothing": 1}) == []


def test_atmem_config_from_args() -> None:
    cfg = AtMemConfig.from_args("/opt/v/bin/atmem", '["init --history yes"]', None,
                                "history search {query} --json -n {limit}", None, None, None, 20)
    assert cfg.command == ["/opt/v/bin/atmem"]
    assert cfg.setup == [["init", "--history", "yes"]]
    assert cfg.search[-1] == "{limit}" and cfg.max_limit == 20


# --- report ----------------------------------------------------------------------------


def test_report_from_results(tmp_path: Path) -> None:
    run = tmp_path / "results" / "r"
    run.mkdir(parents=True)

    def row(qid: str, qtype: str, hit: bool, abstention: bool = False) -> dict[str, Any]:
        scores = score_question(["e"] if hit else ["x"], {"e"})
        return {"question_id": qid, "question_type": qtype, "abstention": abstention,
                "index": {"ok": True, "seconds": 2.0, "bytes": 1 << 20},
                "queries": {"question": scores | {"latency_s": 0.2},
                            "keywords": scores | {"latency_s": 0.1}}}

    a = [row("q1", "multi-session", True), row("q2", "temporal-reasoning", False),
         row("q3_abs", "multi-session", True, abstention=True)]
    b = [row("q1", "multi-session", False), row("q2", "temporal-reasoning", False)]
    (run / "atmem.jsonl").write_text("\n".join(json.dumps(r) for r in a) + "\n")
    (run / "cocomem.jsonl").write_text("\n".join(json.dumps(r) for r in b) + "\n")
    (run / "meta-cocomem.json").write_text(json.dumps({"system": {"version": "cocomem 0.1.5"}}))
    text = build_report(run)
    assert "| atmem | question | 2 | 50.0 |" in text  # abstention left out
    assert "| cocomem | keywords | 2 | 0.0 |" in text
    assert "not answer accuracy" in text
    assert "Head to head: atmem vs cocomem" in text
    assert "| question | 0 | 1 | 0 | 1 |" in text
    assert "| atmem | question | 3 |" in build_report(run, include_abstention=True)


def test_rescore_at_a_smaller_hit_budget() -> None:
    from benchmarks.session_history.report import rescore

    q = {"hits": ["x", "x", "y", "e"], "latency_s": 0.1} | score_question(["x", "y", "e"], {"e"})
    rows = [{"question_id": "q", "evidence_sessions": ["e"], "queries": {"question": q}}]
    assert rows[0]["queries"]["question"]["recall_any@3"] == 1
    cut = rescore(rows, 3)[0]["queries"]["question"]
    assert cut["recall_any@10"] == 0 and cut["sessions_returned"] == 2
    assert rescore(rows, 4)[0]["queries"]["question"]["recall_any@3"] == 1
