"""Hand-calculated analytics and genuine DuckDB persistence/failure contracts."""

import copy
import hashlib
import json

import duckdb
import pytest

from warehouse.core import (
    WarehouseError,
    explain,
    initialize,
    load_batch,
    reconcile,
    report,
    status,
)


def batch():
    return {
        "version": 1,
        "batch_id": "batch-001",
        "products": [
            {"product_id": "pA", "name": "Alpha", "category": " Books "},
            {"product_id": "pB", "name": "Beta", "category": "books"},
            {"product_id": "pC", "name": "Gamma", "category": "Tools"},
        ],
        "segments": [
            {"segment_id": "retail", "name": "Retail"},
            {"segment_id": "business", "name": "Business"},
        ],
        "order_lines": [
            line("L1", "pA", "retail", "2026-01-01", 2, 125),
            line("L2", "pB", "business", "2026-01-31", 3, 200),
            line("L3", "pA", "retail", "2026-02-01", 1, 125),
            line("L4", "pC", "business", "2026-02-05", 1, 300),
            line("L5", "pA", "retail", "2027-01-01", 1, 125),
        ],
    }


def line(identifier, product, segment, day, quantity, cents):
    return {
        "line_id": identifier,
        "order_id": "order-" + identifier,
        "product_id": product,
        "segment_id": segment,
        "order_date": day,
        "quantity": quantity,
        "unit_cents": cents,
    }


def source(tmp_path, data=None, name="batch.json"):
    path = tmp_path / name
    path.write_text(json.dumps(batch() if data is None else data), encoding="utf-8")
    return path


def owned(tmp_path):
    database = tmp_path / "warehouse.duckdb"
    initialize(database)
    return database


def loaded(tmp_path):
    database = owned(tmp_path)
    load_batch(database, source(tmp_path))
    return database


def empty_counts():
    return {"products": 0, "segments": 0, "dates": 0, "order_lines": 0, "batches": 0}


def test_actual_duckdb_load_reopen_and_counts(tmp_path):
    database = owned(tmp_path)
    result = load_batch(database, source(tmp_path))
    assert result == {
        "batch_id": "batch-001",
        "replayed": False,
        "inserted_products": 3,
        "inserted_segments": 2,
        "inserted_dates": 5,
        "inserted_lines": 5,
    }
    assert status(database) == {
        "products": 3,
        "segments": 2,
        "dates": 5,
        "order_lines": 5,
        "batches": 1,
    }
    with duckdb.connect(str(database), read_only=True) as connection:
        assert connection.execute("SELECT version()").fetchone()[0].startswith("v2.")
        assert connection.execute("SHOW TABLES").fetchall()
    assert status(database)["order_lines"] == 5


def test_hand_calculated_monthly_revenue_and_year_filter(tmp_path):
    database = loaded(tmp_path)
    expected = [
        {"year": 2026, "month": 1, "line_count": 2, "units": 5, "revenue_cents": 850},
        {"year": 2026, "month": 2, "line_count": 2, "units": 2, "revenue_cents": 425},
        {"year": 2027, "month": 1, "line_count": 1, "units": 1, "revenue_cents": 125},
    ]
    assert report(database, "monthly") == expected
    assert report(database, "monthly", year=2026) == expected[:2]
    assert report(database, "monthly", year=2025) == []


def test_hand_calculated_products_categories_and_segments(tmp_path):
    database = loaded(tmp_path)
    assert report(database, "products") == [
        {"product_id": "pA", "name": "Alpha", "line_count": 3, "units": 4, "revenue_cents": 500},
        {"product_id": "pB", "name": "Beta", "line_count": 1, "units": 3, "revenue_cents": 600},
        {"product_id": "pC", "name": "Gamma", "line_count": 1, "units": 1, "revenue_cents": 300},
    ]
    assert report(database, "categories") == [
        {"category": "books", "line_count": 4, "units": 7, "revenue_cents": 1100},
        {"category": "tools", "line_count": 1, "units": 1, "revenue_cents": 300},
    ]
    assert report(database, "segments") == [
        {
            "segment_id": "business",
            "name": "Business",
            "line_count": 2,
            "units": 4,
            "revenue_cents": 900,
        },
        {
            "segment_id": "retail",
            "name": "Retail",
            "line_count": 3,
            "units": 4,
            "revenue_cents": 500,
        },
    ]


def test_top_ranking_and_limits_use_exact_revenue(tmp_path):
    database = loaded(tmp_path)
    top = report(database, "top", limit=2)
    assert [(r["rank"], r["product_id"], r["revenue_cents"]) for r in top] == [
        (1, "pB", 600),
        (2, "pA", 500),
    ]
    assert len(report(database, "top", limit=100)) == 3
    assert report(database, "top", year=2027)[0]["product_id"] == "pA"


def test_equal_revenue_has_stable_product_id_tiebreak(tmp_path):
    data = batch()
    data["order_lines"] = [
        line("b", "pB", "retail", "2026-01-01", 1, 10),
        line("a", "pA", "retail", "2026-01-01", 1, 10),
    ]
    database = owned(tmp_path)
    load_batch(database, source(tmp_path, data))
    assert [r["product_id"] for r in report(database, "top")] == ["pA", "pB"]


def test_reconciliation_matches_all_aggregation_paths(tmp_path):
    database = loaded(tmp_path)
    assert reconcile(database) == {
        "ok": True,
        "fact_lines": 5,
        "fact_revenue_cents": 1400,
        "monthly_revenue_cents": 1400,
        "product_revenue_cents": 1400,
        "category_revenue_cents": 1400,
        "segment_revenue_cents": 1400,
        "orphan_lines": 0,
        "incorrect_totals": 0,
    }


def test_actual_explain_contains_physical_plan_and_scans(tmp_path):
    plan = explain(loaded(tmp_path))
    assert isinstance(plan, str) and len(plan) > 100
    assert "SCAN" in plan.upper()
    assert "GROUP" in plan.upper() or "AGGREGATE" in plan.upper()


def test_empty_initialized_database_reports_and_reconciles(tmp_path):
    database = owned(tmp_path)
    assert status(database) == empty_counts()
    for kind in ("monthly", "products", "categories", "segments", "top"):
        assert report(database, kind) == []
    result = reconcile(database)
    assert result["ok"] is True and result["fact_revenue_cents"] == 0


def test_same_batch_replay_preserves_data_and_sources(tmp_path):
    database = owned(tmp_path)
    path = source(tmp_path)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    first = load_batch(database, path)
    snapshot = report(database, "products")
    second = load_batch(database, path)
    assert first["replayed"] is False and second["replayed"] is True
    assert all(second[k] == 0 for k in second if k.startswith("inserted_"))
    assert status(database)["batches"] == 1 and report(database, "products") == snapshot
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_same_batch_id_different_source_bytes_is_conflict(tmp_path):
    database = owned(tmp_path)
    path = source(tmp_path)
    load_batch(database, path)
    before = status(database)
    path.write_text(json.dumps(batch(), indent=2))
    with pytest.raises(WarehouseError):
        load_batch(database, path)
    assert status(database) == before


def test_new_batch_identical_entities_do_not_duplicate_effects(tmp_path):
    database = loaded(tmp_path)
    data = batch()
    data["batch_id"] = "batch-002"
    result = load_batch(database, source(tmp_path, data, "second.json"))
    assert result["replayed"] is False
    assert all(result[k] == 0 for k in result if k.startswith("inserted_"))
    assert status(database)["batches"] == 2
    assert reconcile(database)["fact_revenue_cents"] == 1400


@pytest.mark.parametrize(
    "entity,field,value",
    [
        ("products", "name", "Changed"),
        ("segments", "name", "Changed"),
        ("order_lines", "quantity", 9),
    ],
)
def test_persisted_id_conflict_rolls_back_new_batch(tmp_path, entity, field, value):
    database = loaded(tmp_path)
    data = batch()
    data["batch_id"] = "second"
    data[entity][0][field] = value
    before = status(database)
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path, data, "second.json"))
    assert status(database) == before
    assert reconcile(database)["fact_revenue_cents"] == 1400


@pytest.mark.parametrize("entity", ["products", "segments", "order_lines"])
def test_identical_duplicate_rows_collapse(tmp_path, entity):
    data = batch()
    data[entity].append(copy.deepcopy(data[entity][0]))
    database = owned(tmp_path)
    load_batch(database, source(tmp_path, data))
    assert status(database) == {
        "products": 3,
        "segments": 2,
        "dates": 5,
        "order_lines": 5,
        "batches": 1,
    }


@pytest.mark.parametrize(
    "entity,field,value",
    [
        ("products", "category", "other"),
        ("segments", "name", "Other"),
        ("order_lines", "unit_cents", 7),
    ],
)
def test_conflicting_duplicate_rows_fail_without_effects(tmp_path, entity, field, value):
    data = batch()
    duplicate = {**data[entity][0], field: value}
    data[entity].append(duplicate)
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path, data))
    assert status(database) == empty_counts()


@pytest.mark.parametrize("field", ["product_id", "segment_id"])
def test_missing_dimension_relationship_is_fatal(tmp_path, field):
    data = batch()
    data["order_lines"][0][field] = "absent"
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path, data))
    assert status(database) == empty_counts()


def test_dimensions_required_in_selected_batch_even_when_stored(tmp_path):
    database = loaded(tmp_path)
    data = batch()
    data["batch_id"] = "new-batch"
    data["products"] = []
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path, data, "new.json"))
    assert status(database)["batches"] == 1


@pytest.mark.parametrize("fail_after", [0, 1, 3, 8, 12])
def test_injected_failure_rolls_back_whole_batch_and_retry_succeeds(tmp_path, fail_after):
    database = owned(tmp_path)
    path = source(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, path, fail_after=fail_after)
    assert status(database) == empty_counts()
    load_batch(database, path)
    assert reconcile(database)["fact_revenue_cents"] == 1400


@pytest.mark.parametrize("fail_after", [-1, True, 1.2])
def test_invalid_failure_injection_option(tmp_path, fail_after):
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path), fail_after=fail_after)
    assert status(database) == empty_counts()


@pytest.mark.parametrize(
    "field,value",
    [
        ("quantity", 0),
        ("quantity", -1),
        ("quantity", 10001),
        ("quantity", True),
        ("quantity", "2"),
        ("unit_cents", -1),
        ("unit_cents", 100000001),
        ("unit_cents", 1.5),
        ("unit_cents", False),
        ("order_date", "2026-02-30"),
        ("order_date", "2026-1-01"),
        ("order_date", "2026-01-01T00:00:00Z"),
        ("line_id", ""),
        ("order_id", "bad id"),
        ("line_id", "../escape"),
    ],
)
def test_invalid_fact_contract_is_fatal(tmp_path, field, value):
    data = batch()
    data["order_lines"][0][field] = value
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path, data))
    assert status(database) == empty_counts()


def test_zero_cents_and_leap_day_are_valid(tmp_path):
    data = batch()
    data["order_lines"] = [line("free", "pA", "retail", "2024-02-29", 1, 0)]
    database = owned(tmp_path)
    load_batch(database, source(tmp_path, data))
    assert report(database, "monthly") == [
        {"year": 2024, "month": 2, "line_count": 1, "units": 1, "revenue_cents": 0},
    ]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data.update(version=2),
        lambda data: data.update(version=True),
        lambda data: data.update(extra="no"),
        lambda data: data.pop("segments"),
        lambda data: data.update(products={}),
        lambda data: data["products"][0].update(extra="no"),
        lambda data: data["order_lines"][0].pop("quantity"),
        lambda data: data["products"][0].update(name=""),
        lambda data: data["products"][0].update(name="bad\nname"),
        lambda data: data["products"][0].update(category="@invalid"),
    ],
)
def test_malformed_batch_schema_or_dimension_fails(tmp_path, mutation):
    data = batch()
    mutation(data)
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path, data))
    assert status(database) == empty_counts()


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[]",
        b'{"version":1,"version":1}',
        b"\xff",
        b'{"amount":NaN}',
        b'{"amount":Infinity}',
        ('{"amount":' + "9" * 5000 + "}").encode(),
    ],
)
def test_invalid_json_is_controlled_and_source_preserved(tmp_path, raw):
    path = tmp_path / "bad.json"
    path.write_bytes(raw)
    before = (hashlib.sha256(raw).hexdigest(), path.stat().st_mtime_ns)
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, path)
    assert (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) == before
    assert status(database) == empty_counts()


def test_unpaired_surrogate_has_controlled_error(tmp_path):
    data = batch()
    data["products"][0]["name"] = "\ud800"
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path, data))


def test_unknown_and_existing_database_files_unchanged(tmp_path):
    for name, raw in [("empty.db", b""), ("unknown.db", b"not a warehouse")]:
        path = tmp_path / name
        path.write_bytes(raw)
        with pytest.raises(WarehouseError):
            initialize(path)
        with pytest.raises(WarehouseError):
            status(path)
        assert path.read_bytes() == raw
    unrelated = tmp_path / "unrelated.duckdb"
    with duckdb.connect(str(unrelated)) as connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
        connection.execute("INSERT INTO unrelated VALUES (42)")
    before = unrelated.read_bytes()
    with pytest.raises(WarehouseError):
        load_batch(unrelated, source(tmp_path))
    assert unrelated.read_bytes() == before


def test_symlink_paths_and_missing_database_are_rejected(tmp_path):
    database = owned(tmp_path)
    link = tmp_path / "link.duckdb"
    link.symlink_to(database)
    with pytest.raises(WarehouseError):
        status(link)
    with pytest.raises(WarehouseError):
        initialize(link)
    missing = tmp_path / "missing.duckdb"
    with pytest.raises(WarehouseError):
        status(missing)
    assert not missing.exists()


@pytest.mark.parametrize("year", [0, 10000, True, "2026", 2026.5])
def test_report_year_is_strictly_validated(tmp_path, year):
    with pytest.raises(WarehouseError):
        report(owned(tmp_path), "monthly", year=year)


@pytest.mark.parametrize("limit", [0, 101, True, "5", 1.2])
def test_top_limit_is_strictly_validated(tmp_path, limit):
    with pytest.raises(WarehouseError):
        report(owned(tmp_path), "top", limit=limit)


def test_public_reports_do_not_accept_arbitrary_sql(tmp_path):
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        report(database, "SELECT * FROM read_csv('/private/file')")
    assert status(database) == empty_counts()


@pytest.mark.parametrize(
    "constant,value",
    [("MAX_FILE_BYTES", 10), ("MAX_ROWS", 1), ("MAX_RECORD_BYTES", 10), ("MAX_DB_ROWS", 1)],
)
def test_resource_caps_fail_without_partial_data(tmp_path, monkeypatch, constant, value):
    import warehouse.core as core

    database = owned(tmp_path)
    path = source(tmp_path)
    monkeypatch.setattr(core, constant, value)
    with pytest.raises(WarehouseError):
        load_batch(database, path)
    assert status(database) == empty_counts()


def test_unsupported_owned_version_is_rejected_without_mutation(tmp_path):
    database = owned(tmp_path)
    with duckdb.connect(str(database)) as connection:
        connection.execute("UPDATE metadata SET version=99")
    before = database.read_bytes()
    with pytest.raises(WarehouseError):
        status(database)
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path))
    assert database.read_bytes() == before


def test_unexpected_extra_tables_are_rejected(tmp_path):
    database = owned(tmp_path)
    with duckdb.connect(str(database)) as connection:
        connection.execute("CREATE TABLE unknown (id INTEGER)")
    before = database.read_bytes()
    with pytest.raises(WarehouseError):
        report(database, "monthly")
    assert database.read_bytes() == before


def test_warehouse_connection_has_real_resource_and_external_access_limits(tmp_path):
    from warehouse.core import _connection

    database = owned(tmp_path)
    with _connection(database) as connection:
        settings = connection.execute(
            "SELECT current_setting('threads'), current_setting('enable_external_access'), "
            "current_setting('autoinstall_known_extensions'), "
            "current_setting('autoload_known_extensions')"
        ).fetchone()
        assert settings == (2, False, False, False)
        with pytest.raises(duckdb.Error):
            connection.execute("SELECT * FROM read_csv(?)", [str(source(tmp_path))])


def test_batch_metadata_limit_is_transactional(tmp_path, monkeypatch):
    import warehouse.core as core

    database = owned(tmp_path)
    empty = {"version": 1, "batch_id": "first", "products": [], "segments": [], "order_lines": []}
    load_batch(database, source(tmp_path, empty))
    monkeypatch.setattr(core, "MAX_DB_ROWS", 1)
    empty["batch_id"] = "second"
    with pytest.raises(WarehouseError):
        load_batch(database, source(tmp_path, empty, "second.json"))
    assert status(database) == {**empty_counts(), "batches": 1}


def test_database_input_alias_and_missing_source_are_controlled(tmp_path):
    database = owned(tmp_path)
    with pytest.raises(WarehouseError):
        load_batch(database, database)
    hardlink = tmp_path / "same-file.json"
    hardlink.hardlink_to(database)
    with pytest.raises(WarehouseError):
        load_batch(database, hardlink)
    with pytest.raises(WarehouseError):
        load_batch(database, tmp_path / "missing.json")
    assert status(database) == empty_counts()


def test_failed_initialization_cleans_owned_staging_directory(tmp_path):
    missing_parent = tmp_path / "absent" / "warehouse.duckdb"
    before = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(WarehouseError):
        initialize(missing_parent)
    assert sorted(p.name for p in tmp_path.iterdir()) == before
