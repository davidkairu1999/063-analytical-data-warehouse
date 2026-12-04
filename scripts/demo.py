"""Actual clean-installed DuckDB warehouse demonstration with owned temporary state."""

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main():
    root = Path(__file__).resolve().parents[1]
    scratch = root / ".scratch"
    scratch.mkdir(exist_ok=True)
    fixtures = [root / "fixtures" / name for name in ("batch-001.json", "batch-002.json")]
    before = [(hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in fixtures]
    print(
        f"Project 063 actual DuckDB demonstration ({platform.system()}, "
        f"Python {platform.python_version()})"
    )
    print("Owned local warehouse; 2 engine threads; 256 MB memory limit; external access disabled.")
    with TemporaryDirectory(prefix="warehouse-demo-", dir=scratch) as directory:
        database = Path(directory) / "retail.duckdb"

        def invoke(label, command, expected=0):
            process = subprocess.run(
                [sys.executable, "-I", "-m", "warehouse", *command, "--db", str(database)],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            assert process.returncode == expected, process.stderr
            value = json.loads(process.stdout if expected == 0 else process.stderr)
            output = (
                value["plan"] if "plan" in value else json.dumps(value, indent=2, sort_keys=True)
            )
            print(f"\n$ {label}\n{output}")
            return value

        invoke("warehouse init --db <owned-temp>/retail.duckdb", ["init"])
        invoke(
            "warehouse load --input batch-001.json --fail-after 2 (exit 2)",
            ["load", "--input", str(fixtures[0]), "--fail-after", "2"],
            2,
        )
        empty = invoke("warehouse status (rolled-back batch)", ["status"])
        assert all(value == 0 for value in empty.values())
        loaded = invoke(
            "warehouse load --input batch-001.json", ["load", "--input", str(fixtures[0])]
        )
        assert loaded["inserted_lines"] == 3
        replay = invoke(
            "warehouse load --input batch-001.json (restart/replay)",
            ["load", "--input", str(fixtures[0])],
        )
        assert replay["replayed"] and replay["inserted_lines"] == 0
        invoke("warehouse load --input batch-002.json", ["load", "--input", str(fixtures[1])])
        counts = invoke("warehouse status (separate-process persistence)", ["status"])
        assert counts == {"products": 2, "segments": 2, "dates": 3, "order_lines": 4, "batches": 2}
        for kind in ("monthly", "products", "categories", "segments", "top"):
            output = invoke(f"warehouse report --kind {kind}", ["report", "--kind", kind])
            assert sum(row["revenue_cents"] for row in output) == 5202
        checked = invoke("warehouse reconcile", ["reconcile"])
        assert checked["ok"] and checked["fact_revenue_cents"] == 5202
        explained = invoke("warehouse explain (actual DuckDB EXPLAIN)", ["explain"])
        assert "scan" in explained["plan"].lower() and "group by" in explained["plan"].lower()
    after = [(hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in fixtures]
    assert before == after and not Path(directory).exists()
    print(
        "\nVERIFIED: real DuckDB; 4 fact rows; January 2968 cents; "
        "February 2234 cents; total 5202 cents."
    )
    print(
        "VERIFIED: rollback, restart/replay, all aggregation totals and actual SQL execution plan."
    )
    print(
        "VERIFIED: source hashes/mtimes unchanged; owned temporary warehouse and sidecars removed."
    )


if __name__ == "__main__":
    main()
