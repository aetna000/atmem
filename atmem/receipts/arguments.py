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
        parser.add_argument(
            "--json", action="store_true", help="Print JSON",
            default=argparse.SUPPRESS if nested else False,
        )
        parser.add_argument(
            "--db", help="Memory database (default: ATMEM_DB, or every memory file on this computer)",
            default=argparse.SUPPRESS if nested else None,
        )
        parser.add_argument(
            "--subject", help="Scope for status, timeline and show (default: every scope, or default with --db)",
            default=argparse.SUPPRESS if nested else None,
        )

    receipts = subparsers.add_parser(
        "receipts", help="Inspect signed Context Receipts",
        description="Show Context Receipt status by default. Use timeline to find a receipt ID.",
    )
    options(receipts)
    actions = receipts.add_subparsers(dest="operation")
    for name, description in (
        ("status", "Show issuance, retention, failures and cloud sync status"),
        ("on", "Enable new receipts for this AtMem Home and its agents unless ATMEM_RECEIPTS=off"),
        ("off", "Stop issuing new receipts for this AtMem Home and its agents"),
        ("timeline", "List retained receipts, newest first"),
        ("show", "Inspect one receipt by its timeline ID"),
        ("export", "Export a signed window for this gateway across subjects to a new file"),
        ("verify", "Verify an exported bundle offline with trusted public keys"),
        ("sync", "Upload pending signed receipts to the connected governance workspace"),
        ("key", "Transfer the store's private workspace fingerprint key"),
    ):
        cmd = actions.add_parser(name, help=description, description=description)
        options(cmd, nested=True)
        if name in {"export", "timeline"}:
            cmd.add_argument(
                "--since", type=since,
                help="Look back by minutes, hours or days (e.g. 2h). Export defaults to 24h and timeline to all retained history.",
                default="24h" if name == "export" else 0,
            )
        if name == "timeline":
            cmd.add_argument("--agent", help="Show only this agent ID")
        if name == "show":
            cmd.add_argument("id", help="Receipt ID from the timeline")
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
            for action, detail in (
                ("export", "Write the workspace key to a new owner-only file"),
                ("import", "Replace the workspace key from an owner-only file, then restart gateways"),
            ):
                key = keys.add_parser(action, help=detail, description=detail)
                options(key, nested=True)
                key.add_argument("file", nargs="?", type=Path)
                if action == "export":
                    key.add_argument("-o", "--output", type=Path)
