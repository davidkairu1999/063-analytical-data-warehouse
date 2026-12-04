# Verification

The suite uses genuine DuckDB 2.0.1 files and SQL execution. Hand-calculated fixtures verify monthly/product/category/segment totals and top-product ties. Tests cover malformed batches, invalid references, immutable-ID conflicts, duplicate-batch replay, changed-byte conflicts, rollback, source preservation, reopening, ownership/version checks, engine settings, blocked external file scanning, bounds and actual CLI subprocesses.

The final release process records measured tests, statement/branch coverage, locked dependency audit, source/wheel builds and clean installed-wheel execution here and in `docs/quality.json`. `scripts/demo.py` exercises actual installed-package processes against a uniquely named temporary warehouse and captures actual EXPLAIN output. It checks four facts, January 2968 cents, February 2234 cents, 5202 total cents, every aggregation, rollback, replay, source hashes/mtimes and cleanup.

DuckDB is a pinned native engine, not a mock. A clean Python vulnerability audit means no known findings in the audited distribution inventory; it is not proof that all native engine code is defect-free. No container image is used, so image scanning is not applicable. Workload size is intentionally small; no performance/scaling advantage or production durability is asserted.

Follow README commands to reproduce. The authoring runtime and Linux CI evidence are recorded separately by publication. Personal learning and the Type 2 product-dimension challenge remain pending.

## Recorded authoring verification — 2026-12-03 (America/New_York)

The full quality runner passed: Ruff lint and format, pytest, dependency consistency, hash-locked dependency audit, source/wheel builds, and a clean installed-wheel demonstration.

- Tests: 92 collected, 0 failures, 0 errors, 0 skipped.
- Statements: 275/279 (98.57%).
- Branches: 102/104 (98.08%).
- Combined coverage: 98.43%.
- Dependency audit: 40 distributions, 0 known findings at audit time.
- Installed wheel: verified package import from isolated environment; real synthetic demo passed; temporary wheel environment removed.

Machine-readable measurements: [quality.json](quality.json). Actual captured demonstration: [demo.txt](demo.txt). This authoring evidence is distinct from Linux GitHub Actions; the batch release checkpoint records the matching published SHA and successful CI run. Dependency audit coverage does not constitute a complete native-library or container image security assessment. Personal documentation review, code walkthrough and independent practice remain pending.
