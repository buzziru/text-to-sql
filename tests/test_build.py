import shutil

import duckdb
import pytest

from text_to_sql import build as build_module
from text_to_sql.build import build
from text_to_sql.config import DB_PATH, SQL_DIR


@pytest.fixture
def con():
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
def sql_dir(tmp_path):
    return shutil.copytree(SQL_DIR, tmp_path / "sql")


def replace(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def describe(con, database):
    rows = con.execute(
        "SELECT schema_name || '.' || table_name, column_index, column_name, data_type"
        " FROM duckdb_columns()"
        " WHERE database_name = ? AND schema_name IN ('silver', 'gold')",
        [database],
    ).fetchall()
    return set(rows)


def test_database_matches_sql(con):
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
        ).fetchone()[0]
        assert differences == 0, f"{table}: build를 다시 실행해야 한다"


@pytest.mark.parametrize(
    ("file", "old", "new", "check"),
    [
        (
            "09_customers.sql",
            "ALTER TABLE silver.customers ADD PRIMARY KEY (customer_id);",
            "",
            "primary_key",
        ),
        (
            "08_city_corrections.sql",
            "'sao paulo'",
            "'são paulo'",
            "unapplied_city_correction",
        ),
        (
            "01_orders.sql",
            "FROM bronze.orders",
            "FROM bronze.orders"
            " WHERE order_id <> (SELECT MIN(order_id) FROM bronze.order_items)",
            "foreign_key",
        ),
        ("02_order_items.sql", "CAST(price", "CAST(-price", "negative_amount"),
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
    ],
)
def test_failed_check_rolls_back(con, sql_dir, file, old, new, check):
    con.execute("CREATE TABLE silver.orders AS SELECT 1 AS previous")
    replace(sql_dir / "silver" / file, old, new)
    with pytest.raises(ValueError, match=check):
        build(con, sql_dir)
    assert con.execute("FROM silver.orders").fetchall() == [(1,)]


def test_duplicate_city_correction_fails(con, sql_dir):
    path = sql_dir / "silver" / "08_city_corrections.sql"
    replace(path, "'19870', 'florinia'", "'07097', 'adamantina'")
    with pytest.raises(duckdb.ConstraintException):
        build(con, sql_dir)


def test_interrupt_rolls_back(con, monkeypatch):
    def interrupt(con, path):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(build_module, "run_file", interrupt)
        with pytest.raises(KeyboardInterrupt):
            build(con)
    con.begin()


def test_sql_error_names_file_and_rolls_back(con, sql_dir):
    con.execute("CREATE TABLE silver.orders AS SELECT 1 AS previous")
    replace(sql_dir / "gold" / "01_fact_orders.sql", "silver.orders", "silver.missing")
    with pytest.raises(duckdb.CatalogException) as error:
        build(con, sql_dir)
    assert "01_fact_orders.sql" in error.value.__notes__[0]
    assert con.execute("FROM silver.orders").fetchall() == [(1,)]
