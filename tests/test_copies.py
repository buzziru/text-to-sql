from typing import NamedTuple

import pytest

from text_to_sql.copies import Copies, copies_in


class Definition(NamedTuple):
    name: str
    query: str
    copies: Copies


@pytest.mark.parametrize("case", [
    Definition("이름을 바꿔 옮긴 컬럼과 계산한 컬럼",
               "SELECT a.x, a.y AS z, a.x + 1 AS w, MAX(a.v) AS v FROM silver.a a GROUP BY ALL",
               {("gold.t", ("silver.a", "x")): "x", ("gold.t", ("silver.a", "y")): "z"}),
    Definition("조인한 두 테이블",
               "SELECT a.x, b.y FROM silver.a a LEFT JOIN silver.b b ON a.x = b.x",
               {("gold.t", ("silver.a", "x")): "x", ("gold.t", ("silver.b", "y")): "y"}),
    Definition("테이블을 적지 않은 컬럼은 테이블이 하나일 때만",
               "WITH one AS (SELECT x FROM silver.a) SELECT x, y FROM one JOIN silver.b ON x = y",
               {}),
    Definition("WITH를 거쳐 별표로 옮긴 컬럼",
               "WITH c AS (SELECT x, AVG(y) AS y FROM silver.a GROUP BY x), d AS (SELECT x AS k, y FROM c)"
               " SELECT d.* FROM d",
               {("gold.t", ("silver.a", "x")): "k"}),
], ids=lambda case: case.name)
def test_only_columns_moved_as_they_are_are_copies(case: Definition) -> None:
    assert copies_in(f"CREATE OR REPLACE TABLE gold.t AS {case.query}; ALTER TABLE gold.t ADD PRIMARY KEY (x)") == (
        case.copies
    )
