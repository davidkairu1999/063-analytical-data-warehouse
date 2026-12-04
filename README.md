# 063 — Analytical Data Warehouse

A real DuckDB 2.0.1 warehouse for bounded synthetic retail batches. The star schema has date, product and customer-segment dimensions plus order-line facts. Transactional ingestion, immutable identifiers, exact integer cents and predefined analytical SQL make loading and reporting reproducible.

## Install and run

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements-dev.txt
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
mkdir -p .scratch
.venv/bin/warehouse init --db .scratch/retail.duckdb
.venv/bin/warehouse load --db .scratch/retail.duckdb --input fixtures/batch-001.json
.venv/bin/warehouse load --db .scratch/retail.duckdb --input fixtures/batch-002.json
.venv/bin/warehouse status --db .scratch/retail.duckdb
.venv/bin/warehouse report --db .scratch/retail.duckdb --kind monthly
.venv/bin/warehouse report --db .scratch/retail.duckdb --kind top --year 2026 --limit 5
.venv/bin/warehouse reconcile --db .scratch/retail.duckdb
.venv/bin/warehouse explain --db .scratch/retail.duckdb
.venv/bin/python scripts/demo.py
```

Initialization refuses existing files, including empty ones. Choose a new database path rather than replacing another file. Commands emit JSON. Success exits 0, failed reconciliation exits 1, and validation/ownership/SQL errors exit 2. `explain` wraps the actual DuckDB physical execution plan in a JSON `plan` string. No arbitrary SQL interface is provided.

## Input contract

Each UTF-8 JSON batch has exactly `version: 1`, a stable `batch_id`, `products`, `segments` and `order_lines`. Product records contain `product_id`, `name`, `category`; segment records contain `segment_id`, `name`. Line records contain `line_id`, `order_id`, `product_id`, `segment_id`, `order_date`, `quantity` and `unit_cents`. See `fixtures/` for deterministic examples.

IDs match `[A-Za-z0-9_-]{1,64}`. Names contain 1–100 Unicode characters with no control characters. Categories normalize to lowercase collapsed spaces and must become 1–64 ASCII letters/digits/spaces/`&`/`-`, starting alphanumeric. `order_date` is an explicit **UTC calendar date**, `YYYY-MM-DD`; timestamps and implicit local-time conversion are outside this input contract. Quantity is a native JSON integer 1–10,000; unit price is native integer cents 0–100,000,000. Booleans, decimal numbers, numeric strings, nulls and missing fields are invalid. Every line must reference product and segment records present in its selected batch.

The entire batch fails on malformed syntax, duplicate JSON keys, unknown/missing schema fields, invalid values, bad dates, missing references or conflicting IDs. Identical normalized duplicates collapse to one entity; a reused stable line/product/segment ID with changed content fails. Product/segment dimensions are immutable. Dates derive from validated fact dates using integer `YYYYMMDD` keys. No source files are rewritten.

A batch is at most 4 MiB, each array at most 10,000 records, and each normalized JSON record at most 4,096 bytes. Each stored dimension/fact/batch table is capped at 100,000 rows. The engine uses two threads and a 256 MB DuckDB memory limit; this is not a whole-process memory guarantee. External file/network access and automatic extension installation/loading are disabled.

## Replay, reports and reconciliation

A successfully loaded batch stores its ID and exact input SHA-256. Repeating that ID with identical bytes is a no-op replay; changed bytes under the same ID fail, including whitespace-only edits. A new batch ID may contain existing identical entities without new business effects. Accepted new entities and batch metadata commit together; any conflict or synthetic `--fail-after N` exception rolls back all inserts. `N=0` fails before insertion, positive N after that many new dimension/fact inserts.

Fixed reports are `monthly`, `products`, `categories`, `segments` and `top`; all accept an optional validated `--year`. Top ranking uses descending revenue then product ID as a deterministic tie-breaker; `--limit` is 1–100. Reports include line count, units and revenue cents. A line count is **not** a distinct order count. Product/category/segment reports include only entities with facts. Reconciliation compares fact totals with every complete aggregation, checks missing dimension joins and incorrect line totals, and uses one read transaction for a consistent snapshot. Top-N is deliberately excluded from full-total reconciliation.

The two supplied batches produce four facts, January revenue 2968 cents, February revenue 2234 cents and total revenue **5202 cents**. Product totals are book 3702 and pen 1500 cents. This small, hand-checkable dataset is not a performance benchmark.

## Verify and learn

```sh
mkdir -p .scratch evidence
.venv/bin/ruff check warehouse tests scripts
.venv/bin/ruff format --check warehouse tests scripts
.venv/bin/pytest --cov=warehouse --cov-branch --cov-report=term-missing --cov-report=json:evidence/coverage.json
.venv/bin/python -m pip check
.venv/bin/python -m pip_audit -r requirements-dev.txt --require-hashes --disable-pip
.venv/bin/python -m build --no-isolation
.venv/bin/python scripts/verify_wheel.py
```

Read [architecture](docs/architecture.md), [verification](docs/verification.md), [actual demonstration](docs/demo.txt), [learning guide](docs/learning-guide.md), and [report](docs/project-report.md). Personal learning remains pending; the Type 2 slowly changing product dimension is reserved and unimplemented.
