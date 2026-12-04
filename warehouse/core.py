"""Strict synthetic batch loading and fixed analytical SQL over a star schema."""

from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_ROWS = 10_000
MAX_RECORD_BYTES = 4096
MAX_DB_ROWS = 100_000
FORMAT = "project100-warehouse"
VERSION = 1
CONFIG = {
    "threads": "2",
    "memory_limit": "256MB",
    "enable_external_access": "false",
    "autoinstall_known_extensions": "false",
    "autoload_known_extensions": "false",
}
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
SCHEMA = """
CREATE TABLE metadata (singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    format VARCHAR NOT NULL, version INTEGER NOT NULL);
CREATE TABLE dim_product (product_id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL,
    category VARCHAR NOT NULL);
CREATE TABLE dim_segment (segment_id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL);
CREATE TABLE dim_date (date_key INTEGER PRIMARY KEY, day DATE UNIQUE NOT NULL,
    year_number INTEGER NOT NULL, month_number INTEGER NOT NULL);
CREATE TABLE fact_order_line (line_id VARCHAR PRIMARY KEY, order_id VARCHAR NOT NULL,
    product_id VARCHAR NOT NULL REFERENCES dim_product(product_id),
    segment_id VARCHAR NOT NULL REFERENCES dim_segment(segment_id),
    date_key INTEGER NOT NULL REFERENCES dim_date(date_key),
    quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 10000),
    unit_cents BIGINT NOT NULL CHECK(unit_cents BETWEEN 0 AND 100000000),
    total_cents BIGINT NOT NULL CHECK(total_cents=quantity*unit_cents));
CREATE TABLE batches (batch_id VARCHAR PRIMARY KEY, input_sha256 VARCHAR NOT NULL,
    loaded_at TIMESTAMPTZ NOT NULL, inserted_lines INTEGER NOT NULL);
"""
TABLES = {
    "products": "dim_product",
    "segments": "dim_segment",
    "dates": "dim_date",
    "order_lines": "fact_order_line",
    "batches": "batches",
}
JOINS = """FROM fact_order_line f JOIN dim_date d USING(date_key)
    JOIN dim_product p USING(product_id) JOIN dim_segment s USING(segment_id)
    WHERE (?::INTEGER IS NULL OR d.year_number=?)"""
METRICS = "count(*) AS line_count, sum(f.quantity) AS units, sum(f.total_cents) AS revenue_cents"
QUERIES = {
    "monthly": f"SELECT d.year_number AS year,d.month_number AS month,{METRICS} {JOINS} "
    "GROUP BY d.year_number,d.month_number ORDER BY year,month",
    "products": f"SELECT p.product_id,p.name,{METRICS} {JOINS} "
    "GROUP BY p.product_id,p.name ORDER BY p.product_id",
    "categories": f"SELECT p.category,{METRICS} {JOINS} GROUP BY p.category ORDER BY p.category",
    "segments": f"SELECT s.segment_id,s.name,{METRICS} {JOINS} "
    "GROUP BY s.segment_id,s.name ORDER BY s.segment_id",
    "top": f"SELECT p.product_id,p.name,{METRICS},"
    "row_number() OVER (ORDER BY sum(f.total_cents) DESC,p.product_id) AS rank "
    f"{JOINS} GROUP BY p.product_id,p.name ORDER BY rank LIMIT ?",
}


class WarehouseError(ValueError):
    """Controlled schema, ownership, reference, conflict or database failure."""


def _path(value: str | Path) -> Path:
    p = Path(os.path.abspath(value))
    if p != p.resolve() or p.is_symlink():
        raise WarehouseError("symbolic-link paths are not permitted")
    return p


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise WarehouseError("duplicate JSON object key")
        result[key] = value
    return result


def _constant(value):
    raise WarehouseError("nonfinite JSON token")


def _identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise WarehouseError("invalid stable identifier")
    return value


def _text(value, maximum=100):
    if not isinstance(value, str) or not 1 <= len(value) <= maximum or not value.strip():
        raise WarehouseError("invalid text field")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise WarehouseError("control character in text field")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise WarehouseError("invalid Unicode text") from exc
    return value


def _records(rows, fields, normalize, key):
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise WarehouseError("bounded array required")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != fields:
            raise WarehouseError("record schema mismatch")
        try:
            if len(json.dumps(row, ensure_ascii=False).encode("utf-8")) > MAX_RECORD_BYTES:
                raise WarehouseError("record byte limit exceeded")
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise WarehouseError("invalid or oversized record") from exc
        value = normalize(row)
        identifier = value[key]
        if identifier in result and result[identifier] != value:
            raise WarehouseError("conflicting duplicate identifier")
        result[identifier] = value
    return [result[k] for k in sorted(result)]


def _product(row):
    category = " ".join(_text(row["category"], 128).lower().split())
    if not re.fullmatch(r"[a-z0-9][a-z0-9 &-]{0,63}", category):
        raise WarehouseError("invalid category")
    return {
        "product_id": _identifier(row["product_id"]),
        "name": _text(row["name"]),
        "category": category,
    }


def _segment(row):
    return {"segment_id": _identifier(row["segment_id"]), "name": _text(row["name"])}


def _line(row):
    day = row["order_date"]
    if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise WarehouseError("invalid UTC calendar date")
    try:
        parsed = date.fromisoformat(day)
    except ValueError as exc:
        raise WarehouseError("invalid UTC calendar date") from exc
    quantity = row["quantity"]
    cents = row["unit_cents"]
    if type(quantity) is not int or not 1 <= quantity <= 10000:
        raise WarehouseError("invalid integer quantity")
    if type(cents) is not int or not 0 <= cents <= 100000000:
        raise WarehouseError("invalid integer cents")
    return {
        "line_id": _identifier(row["line_id"]),
        "order_id": _identifier(row["order_id"]),
        "product_id": _identifier(row["product_id"]),
        "segment_id": _identifier(row["segment_id"]),
        "date_key": parsed.year * 10000 + parsed.month * 100 + parsed.day,
        "quantity": quantity,
        "unit_cents": cents,
        "total_cents": quantity * cents,
    }


def _batch(path: str | Path) -> dict:
    p = _path(path)
    try:
        if not p.is_file() or p.stat().st_size > MAX_FILE_BYTES:
            raise WarehouseError("batch must be a bounded regular file")
        with p.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise WarehouseError("batch byte limit exceeded")
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=_object, parse_constant=_constant)
    except (OSError, ValueError, RecursionError, UnicodeError) as exc:
        raise WarehouseError("invalid batch file syntax or bounds") from exc
    if not isinstance(raw, dict) or set(raw) != {
        "version",
        "batch_id",
        "products",
        "segments",
        "order_lines",
    }:
        raise WarehouseError("batch root schema mismatch")
    if type(raw["version"]) is not int or raw["version"] != VERSION:
        raise WarehouseError("unsupported batch version")
    batch_id = _identifier(raw["batch_id"])
    products = _records(raw["products"], {"product_id", "name", "category"}, _product, "product_id")
    segments = _records(raw["segments"], {"segment_id", "name"}, _segment, "segment_id")
    lines = _records(
        raw["order_lines"],
        {"line_id", "order_id", "product_id", "segment_id", "order_date", "quantity", "unit_cents"},
        _line,
        "line_id",
    )
    product_ids = {p["product_id"] for p in products}
    segment_ids = {s["segment_id"] for s in segments}
    dates = {}
    for line in lines:
        if line["product_id"] not in product_ids or line["segment_id"] not in segment_ids:
            raise WarehouseError("unresolved input dimension reference")
        key = line["date_key"]
        year, remainder = divmod(key, 10000)
        month, day = divmod(remainder, 100)
        dates[key] = {
            "date_key": key,
            "day": date(year, month, day),
            "year_number": year,
            "month_number": month,
        }
    return {
        "batch_id": batch_id,
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "products": products,
        "segments": segments,
        "dates": [dates[k] for k in sorted(dates)],
        "order_lines": lines,
    }


def initialize(database: str | Path) -> dict:
    """Build a private sibling database and publish exclusively without overwriting."""
    p = _path(database)
    if p.exists():
        raise WarehouseError("initialization requires a new database path")
    try:
        with TemporaryDirectory(prefix=".warehouse-init-", dir=p.parent) as directory:
            stage = Path(directory) / "warehouse.duckdb"
            with duckdb.connect(str(stage), config=CONFIG) as connection:
                connection.execute(SCHEMA)
                connection.execute("INSERT INTO metadata VALUES (1,?,?)", [FORMAT, VERSION])
                connection.execute("CHECKPOINT")
            os.link(stage, p)
    except (OSError, duckdb.Error) as exc:
        raise WarehouseError("exclusive database initialization failed") from exc
    return {"format": FORMAT, "version": VERSION}


def _owned(connection):
    row = connection.execute("SELECT singleton,format,version FROM metadata").fetchall()
    if row != [(1, FORMAT, VERSION)]:
        raise WarehouseError("unowned or unsupported warehouse")
    tables = {
        r[0]
        for r in connection.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='main'"
        ).fetchall()
    }
    if tables != {"metadata", *TABLES.values()}:
        raise WarehouseError("unexpected warehouse tables")


@contextmanager
def _connection(database, writable=False):
    p = _path(database)
    if not p.is_file():
        raise WarehouseError("warehouse must be explicitly initialized")
    connection = None
    try:
        connection = duckdb.connect(str(p), read_only=True, config=CONFIG)
        _owned(connection)
        if writable:
            connection.close()
            connection = duckdb.connect(str(p), config=CONFIG)
            _owned(connection)
        yield connection
    except duckdb.Error as exc:
        raise WarehouseError("warehouse access or SQL operation failed") from exc
    finally:
        if connection is not None:
            connection.close()


def load_batch(database, input_path, fail_after=None):
    db, source = _path(database), _path(input_path)
    if db == source or (db.exists() and source.exists() and os.path.samefile(db, source)):
        raise WarehouseError("database cannot alias input")
    if fail_after is not None and (type(fail_after) is not int or fail_after < 0):
        raise WarehouseError("fail_after requires a nonnegative integer")
    batch = _batch(input_path)
    result = {
        "batch_id": batch["batch_id"],
        "replayed": False,
        "inserted_products": 0,
        "inserted_segments": 0,
        "inserted_dates": 0,
        "inserted_lines": 0,
    }
    with _connection(database, writable=True) as connection:
        connection.execute("BEGIN TRANSACTION")
        try:
            existing = connection.execute(
                "SELECT input_sha256 FROM batches WHERE batch_id=?", [batch["batch_id"]]
            ).fetchone()
            if existing:
                if existing[0] != batch["input_sha256"]:
                    raise WarehouseError("batch identifier fingerprint conflict")
                result["replayed"] = True
                connection.execute("COMMIT")
                return result
            if fail_after == 0:
                raise WarehouseError("injected failure before inserts")
            inserts = 0
            for name, key, counter in (
                ("products", "product_id", "inserted_products"),
                ("segments", "segment_id", "inserted_segments"),
                ("dates", "date_key", "inserted_dates"),
                ("order_lines", "line_id", "inserted_lines"),
            ):
                table = TABLES[name]
                count = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for row in batch[name]:
                    columns = list(row)
                    previous = connection.execute(
                        f"SELECT {','.join(columns)} FROM {table} WHERE {key}=?", [row[key]]
                    ).fetchone()
                    if previous:
                        if previous != tuple(row.values()):
                            raise WarehouseError("persisted identifier conflict")
                        continue
                    if count + result[counter] >= MAX_DB_ROWS:
                        raise WarehouseError("warehouse table row limit exceeded")
                    connection.execute(
                        f"INSERT INTO {table} ({','.join(columns)}) "
                        f"VALUES ({','.join('?' for _ in columns)})",
                        list(row.values()),
                    )
                    result[counter] += 1
                    inserts += 1
                    if fail_after is not None and inserts >= fail_after:
                        raise WarehouseError("injected failure after insert")
            if connection.execute("SELECT count(*) FROM batches").fetchone()[0] >= MAX_DB_ROWS:
                raise WarehouseError("batch metadata limit exceeded")
            connection.execute(
                "INSERT INTO batches VALUES (?,?,?,?)",
                [
                    batch["batch_id"],
                    batch["input_sha256"],
                    datetime.now(UTC),
                    result["inserted_lines"],
                ],
            )
            connection.execute("COMMIT")
            return result
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def status(database):
    with _connection(database) as connection:
        return {
            name: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for name, table in TABLES.items()
        }


def report(database, kind, year=None, limit=5):
    if not isinstance(kind, str) or kind not in QUERIES:
        raise WarehouseError("unknown predefined report")
    if year is not None and (type(year) is not int or not 1 <= year <= 9999):
        raise WarehouseError("year must be an integer from 1 through 9999")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise WarehouseError("limit must be an integer from 1 through 100")
    with _connection(database) as connection:
        return _query(connection, kind, year, limit)


def _query(connection, kind, year=None, limit=5):
    parameters = [year, year] + ([limit] if kind == "top" else [])
    query = connection.execute(QUERIES[kind], parameters)
    columns = [item[0] for item in query.description]
    return [dict(zip(columns, row, strict=True)) for row in query.fetchall()]


def reconcile(database):
    with _connection(database) as connection:
        connection.execute("BEGIN TRANSACTION")
        count, total = connection.execute(
            "SELECT count(*),coalesce(sum(total_cents),0) FROM fact_order_line"
        ).fetchone()
        orphans = connection.execute("""SELECT count(*) FROM fact_order_line f
            LEFT JOIN dim_product p USING(product_id) LEFT JOIN dim_segment s USING(segment_id)
            LEFT JOIN dim_date d USING(date_key)
            WHERE p.product_id IS NULL OR s.segment_id IS NULL OR d.date_key IS NULL""").fetchone()[
            0
        ]
        incorrect = connection.execute(
            "SELECT count(*) FROM fact_order_line WHERE total_cents<>quantity*unit_cents"
        ).fetchone()[0]
        result = {
            "fact_lines": count,
            "fact_revenue_cents": total,
            "orphan_lines": orphans,
            "incorrect_totals": incorrect,
        }
        for kind, key in (
            ("monthly", "monthly_revenue_cents"),
            ("products", "product_revenue_cents"),
            ("categories", "category_revenue_cents"),
            ("segments", "segment_revenue_cents"),
        ):
            result[key] = sum(row["revenue_cents"] for row in _query(connection, kind))
        result["ok"] = (
            not orphans
            and not incorrect
            and all(
                value == total for key, value in result.items() if key.endswith("revenue_cents")
            )
        )
        connection.execute("COMMIT")
        return result


def explain(database):
    with _connection(database) as connection:
        return "\n".join(
            row[1]
            for row in connection.execute("EXPLAIN " + QUERIES["monthly"], [None, None]).fetchall()
        )
