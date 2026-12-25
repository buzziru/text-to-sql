import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Never

import duckdb
import pytest

from text_to_sql import build as build_module
from text_to_sql.build import build
from text_to_sql.config import DB_PATH, SQL_DIR

SAMPLE = """
CREATE SCHEMA bronze;
CREATE TEMP TABLE places AS
    SELECT geolocation_state AS state, geolocation_zip_code_prefix AS zip, geolocation_city AS city
    FROM source.bronze.geolocation
    UNION SELECT customer_state, customer_zip_code_prefix, customer_city FROM source.bronze.customers
    UNION SELECT seller_state, seller_zip_code_prefix, seller_city FROM source.bronze.sellers;
CREATE TEMP TABLE corrected AS
    SELECT p.* FROM places p SEMI JOIN source.silver.city_corrections c
        ON p.state = c.state AND p.zip = c.zip_code_prefix
        AND source.silver.normalize_city(p.city) = c.original_city
    UNION
    SELECT DISTINCT ON (p.state, p.city) p.* FROM places p SEMI JOIN source.silver.city_corrections c
        ON p.state = c.state AND source.silver.normalize_city(p.city) = c.canonical_city
    ORDER BY ALL;
CREATE TABLE bronze.customers AS
    FROM source.bronze.customers c SEMI JOIN corrected p ON c.customer_state = p.state
        AND c.customer_zip_code_prefix = p.zip AND c.customer_city = p.city
    UNION ALL BY NAME
    (FROM source.bronze.customers c ANTI JOIN corrected p ON c.customer_state = p.state
        AND c.customer_zip_code_prefix = p.zip AND c.customer_city = p.city
    ORDER BY customer_id LIMIT 500);
CREATE TABLE bronze.orders AS FROM source.bronze.orders SEMI JOIN bronze.customers USING (customer_id);
CREATE TABLE bronze.order_items AS FROM source.bronze.order_items SEMI JOIN bronze.orders USING (order_id);
CREATE TABLE bronze.order_payments AS FROM source.bronze.order_payments SEMI JOIN bronze.orders USING (order_id);
CREATE TABLE bronze.order_reviews AS FROM source.bronze.order_reviews SEMI JOIN bronze.orders USING (order_id);
CREATE TABLE bronze.sellers AS FROM source.bronze.sellers;
CREATE TABLE bronze.products AS
    FROM source.bronze.products SEMI JOIN bronze.order_items USING (product_id)
    UNION
    (SELECT DISTINCT ON (product_category_name) * FROM source.bronze.products ORDER BY product_id);
CREATE TABLE bronze.product_category_name_translation AS FROM source.bronze.product_category_name_translation;
CREATE TABLE bronze.geolocation AS
    FROM source.bronze.geolocation g SEMI JOIN corrected p ON g.geolocation_state = p.state
        AND g.geolocation_zip_code_prefix = p.zip AND g.geolocation_city = p.city
"""


@pytest.fixture(scope="session")
def sample_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("sample") / "sample.duckdb"
    with duckdb.connect(path) as connection:
        connection.execute(f"ATTACH '{DB_PATH}' AS source (READ_ONLY)")
        connection.execute(SAMPLE)
    return path


@contextmanager
def bronze_from(path: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect() as connection:
        connection.execute(f"ATTACH '{path}' AS source (READ_ONLY)")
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
def con(sample_path: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    with bronze_from(sample_path) as connection:
        yield connection


@pytest.fixture
def sql_dir(tmp_path: Path) -> Path:
    return shutil.copytree(SQL_DIR, tmp_path / "sql", ignore=shutil.ignore_patterns("CLAUDE.md"))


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


def contents(con: duckdb.DuckDBPyConnection, table: str) -> list[tuple[Any, ...]]:
    return con.execute(f"SELECT COUNT(*), SUM(HASH(t)::HUGEINT) FROM {table} t").fetchall()


def test_contents_ignore_order_and_see_values_and_repeats(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE TABLE silver.a AS FROM (VALUES (1, 'x'), (2, NULL)) t(n, s)")
    for rows, same in [
        ("(2, NULL), (1, 'x')", True),
        ("(1, 'x'), (2, 'y')", False),
        ("(1, 'x'), (2, NULL), (2, NULL)", False),
    ]:
        con.execute(f"CREATE OR REPLACE TABLE silver.b AS FROM (VALUES {rows}) t(n, s)")
        assert (contents(con, "silver.a") == contents(con, "silver.b")) is same


def test_sample_passes_every_check(con: duckdb.DuckDBPyConnection) -> None:
    build(con)


def test_database_matches_sql() -> None:
    with bronze_from(DB_PATH) as con:
        build(con)
        built = describe(con, "memory")
        assert built
        assert built <= describe(con, "source"), "build를 다시 실행해야 한다"
        for table in sorted({row[0] for row in built}):
            assert contents(con, table) == contents(con, f"source.{table}"), f"{table}: build를 다시 실행해야 한다"


def first(column: str, table: str) -> str:
    return f"IF({column} = (SELECT MIN({column}) FROM bronze.{table}), 'missing', {column}) AS {column}"


VIOLATIONS = [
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
        "order_approved_at AS",
        "order_approved_at - INTERVAL 1 YEAR AS",
        "purchase_after_approval",
    ),
    (
        "02_order_items.sql",
        "shipping_limit_date AS",
        "shipping_limit_date - INTERVAL 5 YEAR AS",
        "purchase_after_shipping_limit",
    ),
    (
        "04_order_reviews.sql",
        "review_answer_timestamp AS",
        "review_answer_timestamp - INTERVAL 5 YEAR AS",
        "review_answered_before_creation",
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


def test_order_without_customer_record_fails(con: duckdb.DuckDBPyConnection, sql_dir: Path) -> None:
    replace(
        sql_dir / "silver" / "09_customers.sql",
        "FROM bronze.customers c",
        "FROM (FROM bronze.customers WHERE customer_id <> (SELECT MIN(customer_id) FROM bronze.orders)) c",
    )
    with pytest.raises(duckdb.ConstraintException, match="dim_customers.customer_unique_id"):
        build(con, sql_dir)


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
    replace(sql_dir / "gold" / "02_fact_orders.sql", "silver.orders", "silver.missing")
    with pytest.raises(duckdb.CatalogException) as error:
        build(con, sql_dir)
    assert "02_fact_orders.sql" in error.value.__notes__[0]
    assert con.execute("FROM silver.orders").fetchall() == [(1,)]
