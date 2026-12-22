from pathlib import Path

import duckdb

from text_to_sql.config import SQL_DIR
from text_to_sql.database import conn_db


def build(con: duckdb.DuckDBPyConnection, sql_dir: Path = SQL_DIR) -> None:
    con.begin()
    try:
        for layer in ("silver", "gold"):
            for path in sorted((sql_dir / layer).glob("*.sql")):
                run_file(con, path)
                print(f"{layer}/{path.name}")
        for path in sorted((sql_dir / "checks").glob("*.sql")):
            violations = run_file(con, path).fetchall()
            if violations:
                raise ValueError(f"{path.name} 검사에 걸린 행: {violations[:5]}")
    except BaseException:
        con.rollback()
        raise
    con.commit()


def run_file(con: duckdb.DuckDBPyConnection, path: Path) -> duckdb.DuckDBPyConnection:
    try:
        return con.execute(path.read_text(encoding="utf-8"))
    except Exception as error:
        error.add_note(f"실패한 파일: {path}")
        raise


if __name__ == "__main__":
    with conn_db(read_only=False) as connection:
        build(connection)
