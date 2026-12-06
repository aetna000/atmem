"""Argument parsing for receipt inspection, isolated from the crypto implementation."""

import argparse
import re
import time
from pathlib import Path


def since(text):
    match = re.fullmatch(r"(\d+)([mhd])", text)
    if not match:
        raise argparse.ArgumentTypeError("choose an interval such as 30m, 2h or 7d")
    return max(
        0, int(time.time() * 1000) - int(match[1]) * {"m": 60000, "h": 3600000, "d": 86400000}[match[2]]
    )


def add_commands(subparsers, default_db):
    def options(parser, *, nested=False):
        parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS if nested else False)
        parser.add_argument("--db", default=argparse.SUPPRESS if nested else default_db)
        parser.add_argument("--subject", default=argparse.SUPPRESS if nested else "default")

    receipts = subparsers.add_parser("receipts", help="Inspect signed memory receipts")
    options(receipts)
    actions = receipts.add_subparsers(dest="operation")
    for name in ("status", "on", "off", "timeline", "show", "export", "verify", "sync", "key"):
        cmd = actions.add_parser(name)
        options(cmd, nested=True)
        if name in {"export", "timeline"}:
            cmd.add_argument("--since", type=since, default="24h" if name == "export" else 0)
        if name == "timeline":
            cmd.add_argument("--agent")
        if name == "show":
            cmd.add_argument("id")
        if name == "export":
            cmd.add_argument("-o", "--output", required=True, type=Path)
        if name == "verify":
            cmd.add_argument("bundle", type=Path)
            cmd.add_argument(
                "--witness-public-key", help="Independently trusted AtMem witness public key (hex)"
            )
            cmd.add_argument("--public-key", help="Independently trusted gateway public key (hex)")
        if name == "key":
            keys = cmd.add_subparsers(dest="key_action", required=True)
            for action in ("export", "import"):
                key = keys.add_parser(action)
                options(key, nested=True)
                key.add_argument("file", nargs="?", type=Path)
                if action == "export":
                    key.add_argument("-o", "--output", type=Path)
