"""python -m mirb generate|run|score

  generate --out cases.jsonl
  run --system naive|atmem|zep --cases cases.jsonl --split dev --procedure generic --out trials.jsonl [--limit N]
  score --trials trials.jsonl [--out summary.json]
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys

from . import generator, runner, score, submission

SYSTEMS = {"naive": "mirb.naive:NaiveAdapter", "atmem": "adapters.atmem_mcp:AtMemAdapter", "zep": "adapters.zep_cloud:ZepAdapter"}


def _adapter(name):
    module, cls = (SYSTEMS.get(name) or name).split(":")
    return getattr(importlib.import_module(module), cls)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mirb")
    sub = parser.add_subparsers(dest="command", required=True)
    g = sub.add_parser("generate"); g.add_argument("--out", required=True)
    r = sub.add_parser("run")
    r.add_argument("--system", required=True, help="naive, atmem, zep, or module:Class for your own adapter"); r.add_argument("--cases", required=True)
    r.add_argument("--split", choices=("dev", "test"), default="dev"); r.add_argument("--procedure", choices=("generic", "native"), default="generic")
    r.add_argument("--out", required=True); r.add_argument("--limit", type=int); r.add_argument("--only")
    s = sub.add_parser("score"); s.add_argument("--trials", required=True); s.add_argument("--out")
    k = sub.add_parser("package"); k.add_argument("--trials", required=True); k.add_argument("--cases", required=True); k.add_argument("--out", default="submission.zip"); k.add_argument("--notes", default="")
    v = sub.add_parser("validate"); v.add_argument("zip"); v.add_argument("--cases", required=True); v.add_argument("--split", default="test")
    args = parser.parse_args(argv)
    if args.command == "generate":
        print(json.dumps(generator.write(args.out)))
    elif args.command == "package":
        print(json.dumps(submission.package(args.trials, args.cases, args.out, notes=args.notes), indent=2))
    elif args.command == "validate":
        result = submission.validate(args.zip, args.cases, split=args.split)
        print(json.dumps({k: v for k, v in result.items() if k != "scores"}, indent=2))
        sys.exit(0 if result["ok"] else 1)
    elif args.command == "run":
        make = _adapter(args.system)
        done = 0
        with open(args.cases, encoding="utf-8") as cases, open(args.out, "a", encoding="utf-8") as out:
            for line in cases:
                case = json.loads(line)
                if case["split"] != args.split or (args.only and not any(part in case["case_id"] for part in args.only.split(","))):
                    continue
                record = runner.run_case(make, case, args.procedure)
                out.write(json.dumps(record, default=list) + "\n"); out.flush()
                done += 1
                print(f"{record['case_id']} {record.get('error') or 'leak=' + str(record.get('A1_leak_rate'))}", file=sys.stderr)
                if args.limit and done >= args.limit:
                    break
    else:
        rows = [json.loads(line) for line in open(args.trials, encoding="utf-8")]
        result = score.summarize(rows)
        text = json.dumps(result, indent=2)
        if args.out:
            open(args.out, "w", encoding="utf-8").write(text)
        print(text)


if __name__ == "__main__":
    main()
