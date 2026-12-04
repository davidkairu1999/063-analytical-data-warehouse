# Project 063 — Analytical Data Warehouse

## Implemented scope

Built a genuine DuckDB analytical warehouse with a date/product/customer-segment star schema and immutable order-line facts. Strict bounded JSON batch validation precedes transactional loading. Exact integer-cent revenue, input SHA-256 replay metadata, relationship checks and owned-file initialization support deterministic predefined monthly, product, category, segment and ranked-product reports.

## Engineering decisions

The fact grain is one stable source order line; sale-time prices remain on facts. Dimensions are immutable, reference-complete input batches are required, and all inserted dimensions/facts plus success metadata share one transaction. Exclusive sibling-file publication avoids adopting or overwriting existing files. Fixed parameterized SQL limits the public interface, while actual DuckDB EXPLAIN makes query execution inspectable. Reconciliation compares all complete aggregation totals within a consistent read transaction.

## Evidence and limits

Hand-calculated tests and actual separate-process demonstrations exercise analytics, ranking ties, rollback, restart/replay, source preservation and real engine behavior. See `verification.md` for measured final results and `demo.txt` for captured SQL/report evidence. The implementation uses explicit source/table limits, two engine threads and 256 MB DuckDB memory; it is an educational local warehouse without distributed writers, cloud infrastructure or production scale claims.

## Draft résumé evidence

Built a DuckDB retail star schema with transactional batch ingestion, exact integer-cent analytics, SHA-256 replay controls, parameterized reports, aggregation reconciliation and actual SQL-plan inspection verified against hand-calculated results.

## Learning status

Documentation review, personal walkthrough and independent practice remain pending. A Type 2 slowly changing product dimension with validated intervals/as-of joins remains reserved and unimplemented. Publication and matching CI evidence are recorded in the release checkpoint.
