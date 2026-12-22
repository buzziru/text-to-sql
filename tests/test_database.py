from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest
from IPython.core.interactiveshell import InteractiveShell

from text_to_sql.database import conn_db, enable_sql


@pytest.fixture
def shell() -> Iterator[InteractiveShell]:
    instance = InteractiveShell.instance()
    with duckdb.connect() as con:
        enable_sql(con)
        yield instance
    InteractiveShell.clear_instance()


def test_sql_magic_returns_dataframe_without_name(shell: InteractiveShell) -> None:
    df = shell.run_cell_magic("sql", "", "SELECT 1 AS a")

    assert df is not None
    assert df["a"].tolist() == [1]


def test_sql_magic_stores_dataframe_under_given_name(shell: InteractiveShell) -> None:
    result = shell.run_cell_magic("sql", " df_x ", "SELECT 2 AS a")

    assert result is None
    assert shell.user_ns["df_x"]["a"].tolist() == [2]


def test_conn_db_opens_read_only_by_default(tmp_path: Path) -> None:
    path = tmp_path / "test.duckdb"
    duckdb.connect(str(path)).close()

    with conn_db(path) as con:
        con.execute("CREATE TEMP VIEW v AS SELECT 1 AS a")
        with pytest.raises(duckdb.InvalidInputException):
            con.execute("CREATE TABLE t AS SELECT 1 AS a")

    with conn_db(path, read_only=False) as con:
        con.execute("CREATE TABLE t AS SELECT 1 AS a")
