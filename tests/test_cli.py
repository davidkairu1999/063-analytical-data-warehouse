"""Actual subprocess CLI and direct exit-code contracts."""

import json
import subprocess
import sys
from pathlib import Path

from test_warehouse import source

from warehouse.__main__ import main


def invoke(*args):
    return subprocess.run(
        [sys.executable, "-m", "warehouse", *map(str, args)],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )


def test_real_cli_initialization_load_replay_report_and_explain(tmp_path):
    database = tmp_path / "cli.duckdb"
    path = source(tmp_path)
    for args in [("init", "--db", database), ("load", "--db", database, "--input", path)]:
        result = invoke(*args)
        assert result.returncode == 0, result.stderr
        assert isinstance(json.loads(result.stdout), dict)
    replay = invoke("load", "--db", database, "--input", path)
    assert replay.returncode == 0 and json.loads(replay.stdout)["replayed"] is True
    monthly = invoke("report", "--db", database, "--kind", "monthly", "--year", "2026")
    assert monthly.returncode == 0, monthly.stderr
    assert sum(row["revenue_cents"] for row in json.loads(monthly.stdout)) == 1275
    reconciliation = invoke("reconcile", "--db", database)
    assert reconciliation.returncode == 0 and json.loads(reconciliation.stdout)["ok"] is True
    plan = invoke("explain", "--db", database)
    assert plan.returncode == 0 and "SCAN" in json.loads(plan.stdout)["plan"].upper()


def test_cli_controlled_errors_have_no_traceback(tmp_path):
    missing = tmp_path / "missing.duckdb"
    result = invoke("status", "--db", missing)
    assert result.returncode == 2 and "Traceback" not in result.stderr
    assert "error" in json.loads(result.stderr)
    malformed = tmp_path / "bad.json"
    malformed.write_text('{"amount":' + "9" * 5000 + "}")
    database = tmp_path / "db.duckdb"
    assert invoke("init", "--db", database).returncode == 0
    result = invoke("load", "--db", database, "--input", malformed)
    assert result.returncode == 2 and "Traceback" not in result.stderr


def test_direct_cli_dispatch_and_expected_failure(tmp_path, capsys):
    database = str(tmp_path / "direct.duckdb")
    path = str(source(tmp_path))
    for args in [
        ["init", "--db", database],
        ["load", "--db", database, "--input", path],
        ["status", "--db", database],
        ["report", "--db", database, "--kind", "top"],
        ["reconcile", "--db", database],
        ["explain", "--db", database],
    ]:
        assert main(args) == 0
        assert json.loads(capsys.readouterr().out) is not None
    assert main(["init", "--db", database]) == 2
    assert "error" in json.loads(capsys.readouterr().err)


def test_help_and_invalid_command():
    assert invoke("--help").returncode == 0
    assert invoke("arbitrary-sql").returncode == 2
