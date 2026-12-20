"""Write each LongMemEval question's history as Claude Code session files in a fake home.

    python -I -m benchmarks.session_history.convert --bench-dir DIR [--sample N] [--ids a,b]

For each question:

    <bench>/w/<question_id>/home/.claude/projects/-work/<session uuid>.jsonl   (the history)
    <bench>/w/<question_id>/key.json                                          (answer key)

``home`` is the HOME and ``home/.claude`` the CLAUDE_CONFIG_DIR that every system under
test gets for that question, so a system sees one question's history and nothing else.
The answer key (which session uuids hold the evidence) sits next to ``home``, never in
it, and no dataset session id, ``has_answer`` flag or ``answer_session_ids`` value is
written into a session file.

The conversion follows cocomem's LongMemEval harness (bench/longmemeval/convert.py and
common.py in github.com/cocoindex-io/cocomem, Apache-2.0, Copyright 2026 CocoIndex Inc):
one file per haystack session named by a uuid5 of "<question_id>/<index>/<session id>",
one ``user`` or ``assistant`` record per turn, timestamps at the session's date plus one
second per turn, cwd ``/work``. This version is a re-implementation, not a copy; it adds
the envelope fields current Claude Code writes on every message record (``version``,
``gitBranch``, ``entrypoint``) and the assistant ``message`` fields (``id``, ``type``,
``stop_reason``, ``usage``), checked against real session files by key and type only.
"""

from __future__ import annotations

import argparse
import json
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from benchmarks.session_history.common import (
    SESSION_CWD,
    QuestionPaths,
    bench_dir,
    load_dataset,
    question_paths,
    read_json,
    select_questions,
    write_json,
)

UTC = timezone.utc  # datetime.UTC needs Python 3.11; AtMem supports 3.10

CONVERTER_VERSION = 1
# A fixed namespace (cocomem's), so a question always gets the same session ids in both
# harnesses and results can be compared session by session.
SESSION_NAMESPACE = uuid.UUID("6f1d3c52-0b0e-4c55-9a43-7f3f6f0f5a11")
# What the fake records say wrote them. Not a real Claude Code version on purpose.
SYNTHETIC_VERSION = "0.0.0-longmemeval"
FORBIDDEN_FIELDS = ("has_answer", "answer_session_ids", "haystack_session_ids", "question_id")


def session_uuid(question_id: str, index: int, haystack_session_id: str) -> str:
    # The index is part of the name: 13 V1-S questions repeat a haystack session id.
    return str(uuid.uuid5(SESSION_NAMESPACE, f"{question_id}/{index}/{haystack_session_id}"))


def parse_lme_date(text: str) -> datetime:
    """``2023/05/20 (Sat) 02:21`` as UTC. The dataset gives no zone."""
    return datetime.strptime(text, "%Y/%m/%d (%a) %H:%M").replace(tzinfo=UTC)


def iso(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def session_records(item: dict[str, Any], index: int) -> tuple[str, list[dict[str, Any]]]:
    """One haystack session as Claude Code JSONL records."""
    sid = session_uuid(item["question_id"], index, item["haystack_session_ids"][index])
    start = parse_lme_date(item["haystack_dates"][index])
    records: list[dict[str, Any]] = []
    parent: str | None = None
    for t, turn in enumerate(item["haystack_sessions"][index]):
        rid = str(uuid.uuid5(uuid.UUID(sid), str(t)))
        envelope: dict[str, Any] = {
            "parentUuid": parent,
            "isSidechain": False,
            "userType": "external",
            "cwd": SESSION_CWD,
            "sessionId": sid,
            "version": SYNTHETIC_VERSION,
            "gitBranch": "",
            "entrypoint": "cli",
        }
        stamp = iso(start + timedelta(seconds=t))
        if turn["role"] == "user":
            record = {
                **envelope,
                "type": "user",
                "message": {"role": "user", "content": turn["content"]},
                "origin": {"kind": "human"},
                "uuid": rid,
                "timestamp": stamp,
            }
        elif turn["role"] == "assistant":
            record = {
                **envelope,
                "type": "assistant",
                "message": {
                    "id": "msg_" + uuid.uuid5(uuid.UUID(sid), f"m{t}").hex[:24],
                    "type": "message",
                    "role": "assistant",
                    "model": "<synthetic>",
                    "content": [{"type": "text", "text": turn["content"]}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0},
                },
                "uuid": rid,
                "timestamp": stamp,
            }
        else:
            raise ValueError(f"{item['question_id']}: unknown role {turn['role']!r}")
        records.append(record)
        parent = rid
    return sid, records


def answer_key(item: dict[str, Any]) -> dict[str, Any]:
    evidence_ids = set(item["answer_session_ids"])
    sessions = {}
    for index, original in enumerate(item["haystack_session_ids"]):
        sid = session_uuid(item["question_id"], index, original)
        sessions[sid] = {"index": index, "dataset_id": original, "evidence": original in evidence_ids}
    return {
        "converter_version": CONVERTER_VERSION,
        "question_id": item["question_id"],
        "question_type": item["question_type"],
        "question": item["question"],
        "question_date": item["question_date"],
        "abstention": item["question_id"].endswith("_abs"),
        "evidence_sessions": sorted(s for s, v in sessions.items() if v["evidence"]),
        "sessions": sessions,
    }


def convert(item: dict[str, Any], paths: QuestionPaths, *, force: bool = False) -> dict[str, Any]:
    """Write one question's fake home and answer key. Skips work already done."""
    if not force and paths.key_file.is_file():
        key: dict[str, Any] = read_json(paths.key_file)
        if key.get("converter_version") == CONVERTER_VERSION and paths.project_dir.is_dir():
            return key
    if paths.home.exists():
        shutil.rmtree(paths.home)
    paths.project_dir.mkdir(parents=True)
    for index in range(len(item["haystack_sessions"])):
        sid, records = session_records(item, index)
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        (paths.project_dir / f"{sid}.jsonl").write_text(text, encoding="utf-8")
    key = answer_key(item)
    write_json(paths.key_file, key)
    return key


def check(item: dict[str, Any], paths: QuestionPaths) -> list[str]:
    """Problems with a written fake home; empty when it is right."""
    problems: list[str] = []
    files = sorted(paths.project_dir.glob("*.jsonl"))
    if len(files) != len(item["haystack_sessions"]):
        problems.append(f"{len(files)} files for {len(item['haystack_sessions'])} sessions")
    for index, turns in enumerate(item["haystack_sessions"]):
        original = item["haystack_session_ids"][index]
        sid = session_uuid(item["question_id"], index, original)
        path = paths.project_dir / f"{sid}.jsonl"
        text = path.read_text(encoding="utf-8")
        for field in FORBIDDEN_FIELDS:
            if f'"{field}"' in text:
                problems.append(f"{path.name}: dataset field {field} in the file")
        if original in text and original not in "".join(t["content"] for t in turns):
            problems.append(f"{path.name}: the dataset's session id is in the file")
        lines = [json.loads(line) for line in text.splitlines()]
        if len(lines) != len(turns):
            problems.append(f"{path.name}: {len(lines)} records for {len(turns)} turns")
            continue
        for t, (record, turn) in enumerate(zip(lines, turns, strict=True)):
            message = record["message"]
            got = message["content"] if isinstance(message["content"], str) else (
                message["content"][0]["text"]
            )
            if record["type"] != turn["role"] or got != turn["content"]:
                problems.append(f"{path.name}:{t}: text or role differs from the dataset")
            if record["sessionId"] != sid:
                problems.append(f"{path.name}:{t}: sessionId {record['sessionId']}")
    return problems


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bench-dir")
    parser.add_argument("--sample", type=int, help="A fixed random sample of this many questions.")
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--ids", help="Question ids, comma-separated.")
    parser.add_argument("--force", action="store_true", help="Rewrite homes that exist.")
    args = parser.parse_args(argv)
    bench = bench_dir(args.bench_dir)
    items = load_dataset(bench)
    if args.ids:
        wanted = set(args.ids.split(","))
        items = [i for i in items if i["question_id"] in wanted]
    else:
        items = select_questions(items, sample=args.sample, seed=args.seed)
    failed = 0
    for item in items:
        paths = question_paths(bench, item["question_id"])
        convert(item, paths, force=args.force)
        problems = check(item, paths)
        if problems:
            failed += 1
            print(f"{item['question_id']}: FAILED")
            for p in problems[:5]:
                print(f"    {p}")
    print(f"{len(items) - failed} of {len(items)} questions converted and checked")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
