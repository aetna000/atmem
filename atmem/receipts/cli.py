import argparse
import json
from pathlib import Path

from .demo import demo
from .encoding import loads
from .shim import WIRE_ERRORS, Kind
from .verify import Report, verify


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ctxproof")
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("verify", help="verify a workspace bundle offline")
    audit.add_argument("bundle", type=Path)
    audit.add_argument(
        "--trust",
        type=Path,
        default=Path("ctxproof-trust.json"),
        help="independently provisioned trust file (default: ./ctxproof-trust.json)",
    )
    audit.add_argument("--now", type=int, help="audit time in Unix seconds")
    audit.add_argument("--mmd", type=int, default=60)
    commands.add_parser("demo", help="generate and verify a synthetic workspace")
    args = parser.parse_args(argv)
    if args.command == "demo":
        bundle, trust = demo()
        report = verify(bundle, trust)
        output = {"receipts": len(bundle["records"]), "heads": len(bundle["heads"]), **report.as_dict()}
    else:
        try:
            trust = loads(args.trust.read_text(encoding="utf-8"))
            bundle = loads(args.bundle.read_text(encoding="utf-8"))
            report = verify(bundle, trust, now=args.now, mmd=args.mmd)
        except (OSError,) + WIRE_ERRORS as exc:
            report = Report()
            report.add(Kind.INVALID_BUNDLE, "input", str(exc))
        output = report.as_dict()
    print(json.dumps(output, ensure_ascii=True))
    return int(not report.valid)
