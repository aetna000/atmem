"""``atmem discover``: what your AI agents remember, where, who shares it and how often it is used."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys

DESCRIPTION = ("Do you know what your AI agents remember, where they store it, who they share it with, and how often "
               "they use it? Free, local and read-only by default.")


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        self.exit(2, f"atmem discover: {message}. See atmem discover --help.\n")


def parser(prog: str = "atmem discover") -> argparse.ArgumentParser:
    p = Parser(prog=prog, description=DESCRIPTION, allow_abbrev=False)
    p.add_argument("--memory", action="store_true", help="Show every memory location per agent (sizes and dates)")
    p.add_argument("--usage", action="store_true", help="Count observed reads, writes and memory tool calls")
    p.add_argument("--days", type=int, default=30, metavar="N", help="Days of usage to count (default 30)")
    p.add_argument("--health", action="store_true",
                   help="Check duplicates, conflicts, held and outdated records (reads AtMem memory text, prints counts)")
    p.add_argument("--privacy", action="store_true", help="Show every governance finding")
    p.add_argument("--project", action="append", default=None, metavar="DIR",
                   help="Also check this project folder (default: the current folder)")
    out = p.add_mutually_exclusive_group()
    out.add_argument("--json", action="store_true", help="Print the full report as JSON (atmem-discover-v1)")
    out.add_argument("--html", type=Path, metavar="PATH", help="Write a self-contained HTML report to a new file")
    return p


def main(argv: list[str] | None = None, prog: str = "atmem discover") -> int:
    args = parser(prog).parse_args(argv)
    if args.days < 1 or args.days > 3650:
        print("atmem discover: --days must be between 1 and 3650.", file=sys.stderr)
        return 2
    from atmem.home.layout import user_home

    from . import render
    from .report import build

    env = dict(os.environ)
    try:
        report = build(home=user_home(), platform=sys.platform, env=env,
                       projects=[Path(p) for p in (args.project or [os.getcwd()])],
                       usage_days=args.days if args.usage else None, health=args.health)
    except (OSError, ValueError) as error:
        print(f"atmem discover could not finish: {type(error).__name__}.", file=sys.stderr)
        return 2
    if args.html:
        from .render_html import write_html

        try:
            write_html(args.html, report)
        except FileExistsError:
            print("atmem discover: that file already exists. Choose a new file name.", file=sys.stderr)
            return 2
        except OSError:
            print("atmem discover: the HTML report could not be written there.", file=sys.stderr)
            return 2
        print(f"Report saved to {args.html} (only you can read it).")
        return 0
    if args.json:
        print(render.as_json(report))
        return 0
    print(render.text(report, shutil.get_terminal_size((100, 24)).columns, memory=args.memory,
                      privacy=args.privacy), end="")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
