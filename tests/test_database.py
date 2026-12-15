import duckdb
import pytest
from IPython.core.interactiveshell import InteractiveShell

from text_to_sql.database import enable_sql


@pytest.fixture
def shell():
    instance = InteractiveShell.instance()
    with duckdb.connect() as con:
        enable_sql(con)
        yield instance
    InteractiveShell.clear_instance()


def test_sql_magic_returns_dataframe_without_name(shell):
    df = shell.run_cell_magic("sql", "", "SELECT 1 AS a")

    assert df["a"].tolist() == [1]


def test_sql_magic_stores_dataframe_under_given_name(shell):
    result = shell.run_cell_magic("sql", " df_x ", "SELECT 2 AS a")

    assert result is None
    assert shell.user_ns["df_x"]["a"].tolist() == [2]
