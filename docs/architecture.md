# Architecture and data model

```mermaid
erDiagram
    DIM_DATE ||--o{ FACT_ORDER_LINE : date_key
    DIM_PRODUCT ||--o{ FACT_ORDER_LINE : product_id
    DIM_SEGMENT ||--o{ FACT_ORDER_LINE : segment_id
    DIM_DATE {
        int date_key PK
        date day
        int year_number
        int month_number
    }
    DIM_PRODUCT {
        string product_id PK
        string name
        string category
    }
    DIM_SEGMENT {
        string segment_id PK
        string name
    }
    FACT_ORDER_LINE {
        string line_id PK
        string order_id
        int quantity
        bigint unit_cents
        bigint total_cents
    }
```

The fact-table grain is **one source order line**, identified by stable `line_id`. An order can have multiple lines, so line counts must not be presented as order counts. Date, product and segment joins are many-to-one with enforced primary/foreign keys. Unit price lives on the fact as an immutable sale-time value; product dimensions do not carry a mutable current price. Revenue is quantity × integer unit cents. Revenue and units are additive over dates/products/segments; unit prices are not additive. Aggregations join each dimension exactly once, preventing join fanout.

`warehouse/core.py` parses a bounded byte snapshot and validates every row/reference before writing. All schema names and report queries are fixed code. SQL values, years, limits and entity IDs use parameters. `warehouse/__main__.py` exposes only fixed commands. Source SHA-256 is calculated from the exact parsed bytes; successful batch metadata includes that fingerprint and a UTC load time. Load time is deliberately nondeterministic while the analytical output is deterministic.

## Ownership and transactions

Initialization creates a private sibling staging directory, builds and checkpoints a genuine DuckDB file, closes the engine, then publishes the file with an exclusive hard link. Existing destinations are never replaced. The staging directory is removed on normal success/failure. Metadata contains a single format/version row, and expected main-schema tables are checked. Existing files are inspected through a read-only connection before a write connection opens. Unrelated SQLite/text/DuckDB files are refused.

The loader begins a transaction only after input validation. New products, segments, dates, facts and successful batch metadata commit together. Conflicting dimensions/lines, row limits or injected failures trigger rollback. Same-ID/same-byte batch replay inserts nothing. Identical existing entities under a new batch ID are accepted with zero effects. A new batch may not mutate existing dimension semantics. Reopening a closed file preserves data and replay metadata.

Reconciliation uses one read transaction for fact totals, relationship/arithmetic checks and complete monthly/product/category/segment totals. The public reports use fixed parameterized SQL and stable ordering; top rank uses revenue descending and product ID ascending. EXPLAIN runs the actual fixed monthly aggregation and exposes its physical plan.

## Resource and operational scope

Connections use two threads, 256 MB engine memory, disabled external access and disabled automatic extension installation/loading. Input and database row limits keep the educational workload small and integer totals below signed 64-bit range. Python parsing/output memory is separately bounded by source/table caps; DuckDB's memory setting is not a whole-process cap.

This is local single-process/cooperating usage on a supported filesystem. DuckDB supplies its own file locking/transactions; the project does not implement distributed writers, a server or concurrent multi-process write coordination. Hostile same-user path replacement, tampered metadata masquerading as ownership, power-loss certification and network filesystem semantics are outside the tested scope. Sources remain unchanged, and the demo removes only its own temporary warehouse and sidecars.
