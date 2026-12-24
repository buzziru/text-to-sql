"""gold 테이블이 다른 테이블에서 계산하지 않고 그대로 옮긴 컬럼을 `sql/gold/`의 정의에서 찾는다."""

from collections.abc import Iterator
from functools import cache

import sqlglot
from sqlglot import exp

from text_to_sql.config import SQL_DIR

type SourceColumn = tuple[str, str]
type Copies = dict[tuple[str, SourceColumn], str]


def copies_in(sql: str) -> Copies:
    """(만든 테이블, (원래 테이블, 원래 컬럼))마다 만든 테이블에서의 컬럼 이름. `WITH`로 거쳐 온 컬럼도 찾는다."""
    copies: Copies = {}
    for statement in sqlglot.parse(sql, dialect="duckdb"):
        if isinstance(statement, exp.Create) and isinstance(statement.expression, exp.Select):
            made = _table_name(statement.find(exp.Table))
            named: dict[str, dict[str, SourceColumn]] = {}
            for cte in statement.expression.ctes:
                named[cte.alias] = dict(_copied(cte.this, named))
            copies |= {(made, origin): name for name, origin in _copied(statement.expression, named)}
    return copies


def _copied(query: exp.Expr, named: dict[str, dict[str, SourceColumn]]) -> Iterator[tuple[str, SourceColumn]]:
    if not isinstance(query, exp.Select):
        return
    clauses = [query.args.get("from_"), *query.args.get("joins", [])]
    tables = {clause.this.alias_or_name: clause.this for clause in clauses if clause is not None}
    for item in query.selects:
        column = item.unalias()
        if not isinstance(column, exp.Column):
            continue
        table = tables.get(column.table) if column.table or len(tables) != 1 else next(iter(tables.values()))
        if not isinstance(table, exp.Table):
            continue
        if not table.db:
            origins = named.get(table.name, {})
            if column.is_star:
                yield from origins.items()
            elif column.name in origins:
                yield item.alias_or_name, origins[column.name]
        elif not column.is_star:
            yield item.alias_or_name, (_table_name(table), column.name)


def _table_name(table: exp.Table | None) -> str:
    assert table is not None
    return f"{table.db}.{table.name}"


@cache
def gold_copies() -> Copies:
    copies: Copies = {}
    for path in sorted((SQL_DIR / "gold").glob("*.sql")):
        copies |= copies_in(path.read_text(encoding="utf-8"))
    return copies
