# Learning guide — pending personal study

Documentation review, personal code walkthrough and independently implemented change remain **pending**.

Read `fixtures/`, then the star schema and fixed SQL in `warehouse/core.py`. Trace `_batch` validation, `initialize`, ownership checks, `load_batch`, analytical queries and `reconcile`. Read the CLI and hand-calculated tests last. Compare `docs/demo.txt` with arithmetic performed independently.

## Prediction and debugging exercises

1. Compute January, February, product and segment totals manually. Explain why line count differs from order count when two lines share an order ID.
2. Predict which rows and metadata remain after `--fail-after 2`, then verify rollback in a newly selected owned database.
3. Repeat a byte-identical batch, change only formatting under the same batch ID, then choose a new ID with identical entities. Explain the three outcomes.
4. Remove a referenced segment from a batch even though the database already contains it. Explain the selected-input reference contract.
5. Inspect the actual EXPLAIN plan. Locate scans, joins and aggregation; explain what the plan reveals and what it cannot establish about production scalability.
6. Create equal-revenue products and predict deterministic ranking ties.

## Interview questions

- What is fact-table grain, and why does it determine valid aggregations?
- How do dimension primary keys prevent analytical join fanout?
- Why store sale-time unit cents in a fact rather than read a current product price?
- Why must batch metadata and fact inserts share a transaction?
- Why does reconciliation need a consistent read snapshot?
- What differs between exact-byte batch replay and entity-level idempotency?
- What would Type 2 dimensions change about keys and as-of joins?

## Reserved independent learner challenge

**Unimplemented:** Implement a Type 2 slowly changing product dimension with nonoverlapping validity intervals and as-of fact joins. Preserve earlier facts, avoid join duplication, validate interval boundaries and reconcile results. Personal learning completion requires actual review, walkthrough and an independently implemented change.
