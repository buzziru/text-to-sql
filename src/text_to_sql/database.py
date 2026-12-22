from pathlib import Path
from typing import Any, Literal, overload

import duckdb
import pandas as pd

from text_to_sql.config import DB_PATH


def conn_db(db_path: str | Path = DB_PATH, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(db_path), read_only=read_only)


def execute(con: duckdb.DuckDBPyConnection, sql: str) -> duckdb.DuckDBPyConnection:
    return con.execute(sql)


@overload
def query(
    con: duckdb.DuckDBPyConnection, sql: str, fetch_method: Literal["fetchdf"] = "fetchdf"
) -> pd.DataFrame: ...
@overload
def query(con: duckdb.DuckDBPyConnection, sql: str, fetch_method: Literal["fetchall"]) -> list[tuple[Any, ...]]: ...
@overload
def query(con: duckdb.DuckDBPyConnection, sql: str, fetch_method: Literal["fetchone"]) -> tuple[Any, ...] | None: ...
@overload
def query(con: duckdb.DuckDBPyConnection, sql: str, fetch_method: Literal["fetchnumpy"]) -> dict[str, Any]: ...
def query(con: duckdb.DuckDBPyConnection, sql: str, fetch_method: str = "fetchdf") -> object:
    result = con.execute(sql)

    fetch_methods = {
        "fetchdf": result.fetchdf,
        "fetchall": result.fetchall,
        "fetchone": result.fetchone,
        "fetchnumpy": result.fetchnumpy,
    }

    if fetch_method not in fetch_methods:
        raise ValueError(f"Unsupported fetch method: {fetch_method}")

    return fetch_methods[fetch_method]()


def enable_sql(con: duckdb.DuckDBPyConnection) -> None:
    from IPython import get_ipython

    shell = get_ipython()

    def sql(line: str, cell: str) -> pd.DataFrame | None:
        df = con.execute(cell).fetchdf()
        if not line.strip():
            return df
        shell.user_ns[line.strip()] = df
    
    shell.register_magic_function(sql, "cell")