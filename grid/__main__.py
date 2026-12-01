"""CLI entry points for the single frozen replay release."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .evaluate import evaluate
from .fixture import FEEDERS, generate
from .replay import connect, replay
from .report import report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("generate","regenerate the pinned input and two evaluation files"),
                            ("replay","process or resume the arrival stream"),
                            ("score","recompute JSON metrics from the completed database"),
                            ("report","write a standalone HTML operator report")):
        p = commands.add_parser(name, help=help_text)
        p.add_argument("--feeder", choices=FEEDERS, default="F19")
        p.add_argument("--fixture", type=Path, default=Path("run/fixture"))
        if name != "generate":
            p.add_argument("--db", type=Path, default=Path("run/replay.sqlite"))
        if name == "report":
            p.add_argument("--out", type=Path, default=Path("run/report.html"))
    args = parser.parse_args()
    try:
        if args.command == "generate":
            generate(args.fixture, args.feeder)
            print(f"Verified fixture: {args.fixture.resolve()}")
        elif args.command == "replay":
            args.db.parent.mkdir(parents=True, exist_ok=True)
            with closing(connect(args.db)) as db:
                replay(db, args.fixture, feeder=args.feeder)
                state = db.execute("SELECT cursor FROM progress").fetchone()
            print(f"Replay complete: {state['cursor']} receipts in {args.db.resolve()}")
        else:
            with closing(connect(args.db, readonly=True)) as db:
                summary, data = evaluate(db, args.fixture, args.feeder)
            if args.command == "score":
                print(json.dumps(summary, indent=2, sort_keys=True, allow_nan=False))
            else:
                if args.out.suffix.lower() != ".html" or args.out.resolve() == args.db.resolve():
                    raise ValueError("choose a separate .html report path")
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_bytes(report(summary, data, args.feeder).encode("utf-8"))
                print(f"Report: {args.out.resolve()}")
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"grid: {exc}\n")


if __name__ == "__main__":
    main()
