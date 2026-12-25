"""LLM이 SQL을 직접 쓰는 기준선. IR 방식과 점수를 견주는 데만 쓴다."""

import threading
from collections.abc import Callable
from typing import Annotated, Literal

import duckdb
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from text_to_sql.compare import Row
from text_to_sql.ontology import Ontology, Text
from text_to_sql.response import Clarification, Rejection, response_problems

_SECONDS = 30


class SqlAnswer(BaseModel):
    """질문에 답하는 SQL."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["answer"]
    sql: Text


type SqlResponse = Annotated[SqlAnswer | Clarification | Rejection, Field(discriminator="kind")]

SQL_RESPONSE: TypeAdapter[SqlResponse] = TypeAdapter(SqlResponse)


def table_definitions(con: duckdb.DuckDBPyConnection) -> list[str]:
    """gold 테이블의 `CREATE TABLE` 문."""
    rows = con.execute("SELECT sql FROM duckdb_tables() WHERE schema_name = 'gold' ORDER BY table_name").fetchall()
    return [sql for (sql,) in rows]


def sql_check(con: duckdb.DuckDBPyConnection, ontology: Ontology | None = None) -> Callable[[SqlResponse], list[str]]:
    """SQL은 한 번 실행해 본다. `ontology`를 주면 되묻기도 검증한다. 검증 오류는 온톨로지의 내용을 알려 준다."""

    def check(response: SqlResponse) -> list[str]:
        if not isinstance(response, SqlAnswer):
            return response_problems(response, ontology) if ontology else []
        try:
            run_select(con, response.sql)
        except (duckdb.Error, ValueError) as error:
            return [f"SQL을 실행하지 못했다: {error}"]
        return []

    return check


def run_select(con: duckdb.DuckDBPyConnection, sql: str) -> list[Row]:
    """LLM이 쓴 SQL을 실행한다. `SELECT` 문 하나가 아니면 `ValueError`를, 오래 걸리면 `duckdb.Error`를 낸다.

    `con`은 읽기 전용이고 `enable_external_access`를 끈 연결이어야 한다. `SELECT`도 파일과 네트워크를 읽을 수 있다.
    """
    statements = con.extract_statements(sql)
    if [statement.type for statement in statements] != [duckdb.StatementType.SELECT]:
        raise ValueError("SELECT 문 하나만 쓴다")
    timer = threading.Timer(_SECONDS, con.interrupt)
    timer.start()
    try:
        return con.execute(statements[0]).fetchall()
    finally:
        timer.cancel()
