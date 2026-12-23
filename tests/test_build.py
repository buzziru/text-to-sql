import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Never

import duckdb
import pytest

from text_to_sql import build as build_module
from text_to_sql.build import build
from text_to_sql.config import DB_PATH, SQL_DIR


@pytest.fixture
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect() as connection:
        connection.execute(f"ATTACH '{DB_PATH}' AS source (READ_ONLY)")
        connection.execute(
            "CREATE SCHEMA bronze; CREATE SCHEMA silver; CREATE SCHEMA gold"
        )
        tables = connection.execute(
            "SELECT table_name FROM duckdb_tables()"
            " WHERE database_name = 'source' AND schema_name = 'bronze'"
        ).fetchall()
        for (table,) in tables:
            connection.execute(
                f"CREATE VIEW bronze.{table} AS FROM source.bronze.{table}"
            )
        yield connection


@pytest.fixture
def sql_dir(tmp_path: Path) -> Path:
    return shutil.copytree(SQL_DIR, tmp_path / "sql")


def replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def describe(con: duckdb.DuckDBPyConnection, database: str) -> set[tuple[Any, ...]]:
    rows = con.execute(
        "SELECT schema_name || '.' || table_name, column_index, column_name, data_type"
        " FROM duckdb_columns()"
        " WHERE database_name = ? AND schema_name IN ('silver', 'gold')",
        [database],
    ).fetchall()
    return set(rows)


def test_database_matches_sql(con: duckdb.DuckDBPyConnection) -> None:
    build(con)
    con = con.cursor()
    built = describe(con, "memory")
    assert built
    assert built <= describe(con, "source"), "build를 다시 실행해야 한다"
    for table in sorted({row[0] for row in built}):
        differences = con.execute(
            f"SELECT COUNT(*) FROM ("
            f"(FROM {table} EXCEPT ALL FROM source.{table}) UNION ALL"
            f" (FROM source.{table} EXCEPT ALL FROM {table}))"
        ).fetchall()[0][0]
        assert differences == 0, f"{table}: build를 다시 실행해야 한다"


def first(column: str, table: str) -> str:
    return f"IF({column} = (SELECT MIN({column}) FROM bronze.{table}), 'missing', {column}) AS {column}"


VIOLATIONS = [
    (
        "09_customers.sql",
        "FROM bronze.customers c",
        "FROM (FROM bronze.customers"
        " WHERE customer_id <> (SELECT MIN(customer_id) FROM bronze.orders"
        " WHERE order_status <> 'delivered')) c",
        "foreign_key",
    ),
    ("02_order_items.sql", "    order_id,", f"    {first('order_id', 'order_items')},", "foreign_key"),
    ("02_order_items.sql", "    product_id,", f"    {first('product_id', 'order_items')},", "foreign_key"),
    ("02_order_items.sql", "    seller_id,", f"    {first('seller_id', 'order_items')},", "foreign_key"),
    ("03_order_payments.sql", "    order_id,", f"    {first('order_id', 'order_payments')},", "foreign_key"),
    ("04_order_reviews.sql", "    order_id,", f"    {first('order_id', 'order_reviews')},", "foreign_key"),
    ("02_order_items.sql", "CAST(price", "CAST(-price", "negative_amount"),
    ("02_order_items.sql", "CAST(freight_value", "CAST(-freight_value", "negative_amount"),
    ("03_order_payments.sql", "CAST(payment_value", "CAST(-payment_value", "negative_amount"),
    (
        "09_customers.sql",
        "ALTER TABLE silver.customers ADD PRIMARY KEY (customer_id);",
        "",
        "primary_key",
    ),
    (
        "06_city_corrections.sql",
        "'07097', 'adamantina'",
        "'07097', 'são paulo'",
        "unapplied_city_correction",
    ),
    ("08_sellers.sql", "cr.validation_status = 'verified'", "FALSE", "city_name_spacing"),
    ("09_customers.sql", "cr.validation_status = 'verified'", "FALSE", "city_name_spacing"),
    ("10_geolocation.sql", "cr.validation_status = 'verified'", "FALSE", "city_name_spacing"),
    (
        "07_category_translation.sql",
        "'portateis_cozinha_e_preparadores_de_alimentos'",
        "'portateis_cozinha'",
        "missing_category_translation",
    ),
    (
        "07_category_translation.sql",
        "'portateis_cozinha_e_preparadores_de_alimentos'",
        "'perfumaria'",
        "duplicate_category_translation",
    ),
    (
        "01_orders.sql",
        "SELECT *",
        "SELECT * REPLACE ("
        "order_approved_at - INTERVAL 1 YEAR AS order_approved_at)",
        "purchase_after_approval",
    ),
]


def test_every_check_has_a_violation() -> None:
    assert {check for *_, check in VIOLATIONS} == {p.stem for p in (SQL_DIR / "checks").glob("*.sql")}


@pytest.mark.parametrize(("file", "old", "new", "check"), VIOLATIONS)
def test_failed_check_rolls_back(
    con: duckdb.DuckDBPyConnection, sql_dir: Path, file: str, old: str, new: str, check: str
) -> None:
    con.execute("CREATE TABLE silver.orders AS SELECT 1 AS previous")
    replace(sql_dir / "silver" / file, old, new)
    with pytest.raises(ValueError, match=check):
        build(con, sql_dir)
    assert con.execute("FROM silver.orders").fetchall() == [(1,)]


@pytest.mark.parametrize("table", ["silver.customers", "silver.sellers"])
def test_location_missing_for_customer_or_seller_fails(
    con: duckdb.DuckDBPyConnection, sql_dir: Path, table: str
) -> None:
    replace(sql_dir / "gold" / "01_dim_locations.sql", f"FROM {table}", f"FROM {table} WHERE FALSE")
    with pytest.raises(ValueError, match="foreign_key"):
        build(con, sql_dir)


@pytest.mark.parametrize(("raw", "expected"), [
    ("São Paulo", "sao paulo"),
    ("santa barbara d'oeste", "santa barbara doeste"),
    ("santa barbara d´oeste", "santa barbara doeste"),
    ("santa barbara d`oeste", "santa barbara doeste"),
    ("mogi-mirim", "mogi mirim"),
    (" sao  paulo - sp ", "sao paulo sp"),
])
def test_city_names_are_normalized(con: duckdb.DuckDBPyConnection, raw: str, expected: str) -> None:
    con.execute((SQL_DIR / "silver" / "00_normalize_city.sql").read_text(encoding="utf-8"))
    assert con.execute("SELECT silver.normalize_city(?)", [raw]).fetchall() == [(expected,)]


def test_duplicate_city_correction_fails(con: duckdb.DuckDBPyConnection, sql_dir: Path) -> None:
    path = sql_dir / "silver" / "06_city_corrections.sql"
    replace(path, "'19870', 'florinia'", "'07097', 'adamantina'")
    with pytest.raises(duckdb.ConstraintException):
        build(con, sql_dir)


def test_interrupt_rolls_back(con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(con: duckdb.DuckDBPyConnection, path: Path) -> Never:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(build_module, "run_file", interrupt)
        with pytest.raises(KeyboardInterrupt):
            build(con)
    con.begin()


def test_sql_error_names_file_and_rolls_back(con: duckdb.DuckDBPyConnection, sql_dir: Path) -> None:
    con.execute("CREATE TABLE silver.orders AS SELECT 1 AS previous")
    replace(sql_dir / "gold" / "03_fact_orders.sql", "silver.orders", "silver.missing")
    with pytest.raises(duckdb.CatalogException) as error:
        build(con, sql_dir)
    assert "03_fact_orders.sql" in error.value.__notes__[0]
    assert con.execute("FROM silver.orders").fetchall() == [(1,)]
