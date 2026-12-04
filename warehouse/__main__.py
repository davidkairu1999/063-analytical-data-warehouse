"""Fixed command interface to the owned DuckDB analytical warehouse."""

import argparse
import json
import sys

from .core import WarehouseError, explain, initialize, load_batch, reconcile, report, status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "load", "status", "report", "reconcile", "explain"):
        command = commands.add_parser(name)
        command.add_argument("--db", required=True)
        if name == "load":
            command.add_argument("--input", required=True)
            command.add_argument("--fail-after", type=int)
        if name == "report":
            command.add_argument(
                "--kind",
                required=True,
                choices=("monthly", "products", "categories", "segments", "top"),
            )
            command.add_argument("--year", type=int)
            command.add_argument("--limit", type=int, default=5)
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            result = initialize(args.db)
        elif args.command == "load":
            result = load_batch(args.db, args.input, args.fail_after)
        elif args.command == "status":
            result = status(args.db)
        elif args.command == "report":
            result = report(args.db, args.kind, args.year, args.limit)
        elif args.command == "reconcile":
            result = reconcile(args.db)
        else:
            result = {"plan": explain(args.db)}
    except WarehouseError as exc:
        print(json.dumps({"error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if args.command != "reconcile" or result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
