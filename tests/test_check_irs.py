from collections.abc import Iterator
from typing import Any, NamedTuple

import duckdb
import pytest
from check_irs import report, result_problems
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.config import DB_PATH

FITS = {"metrics": [{"id": "order_count"}]}
UNKNOWN = {"metrics": [{"id": "no_such_metric"}]}
MALFORMED = {"metrics": []}


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


class Row(NamedTuple):
    label: str
    row: dict[str, Any]
    problem: str | None


ROWS = [
    Row("적힘", {"status": "ok", "ir": FITS}, None),
    Row("적힘인데 형식이 틀림", {"status": "ok", "ir": MALFORMED}, "validation error"),
    Row("적힘인데 없는 id", {"status": "ok", "ir": UNKNOWN}, "metric:no_such_metric"),
    Row("적힘인데 IR이 없음", {"status": "ok"}, "IR이 없다"),
    Row("온톨로지 부족", {"status": "ontology", "ir": UNKNOWN}, None),
    Row("온톨로지 부족인데 모두 있음", {"status": "ontology", "ir": FITS}, "온톨로지에 없는 id가 없는데"),
    Row("온톨로지 부족인데 형식이 틀림", {"status": "ontology", "ir": MALFORMED}, "validation error"),
    Row("IR 부족", {"status": "ir", "shape": "짝", "tried": [{"ir": MALFORMED, "why": "거절"}]}, None),
    Row("IR 부족인데 시도가 없음", {"status": "ir", "shape": "짝"}, "tried"),
    Row("IR 부족인데 모양이 없음", {"status": "ir", "tried": [{"ir": MALFORMED, "why": "거절"}]}, "shape"),
    Row("IR 부족인데 까닭이 없음", {"status": "ir", "shape": "짝", "tried": [{"ir": MALFORMED}]}, "why"),
    Row("모르는 판정", {"status": "either"}, "모르는 판정"),
]


@pytest.mark.parametrize("case", ROWS, ids=lambda case: case.label)
def test_judgement_matches_what_the_checks_say(case: Row) -> None:
    lines = report({"A01"}, [{"id": "A01", **case.row}], ONTOLOGY)
    if case.problem is None:
        assert lines == []
    else:
        assert len(lines) == 1
        assert case.problem in lines[0]


DELIVERED = "SELECT COUNT(*) FROM gold.fact_orders WHERE order_status = 'delivered'"
ALL_ORDERS = "SELECT COUNT(*) FROM gold.fact_orders"


class Answer(NamedTuple):
    label: str
    sql: str | None
    difference: dict[str, str] | None
    problem: str | None


@pytest.mark.parametrize("case", [
    Answer("결과가 같음", DELIVERED, None, None),
    Answer("고쳐서 같아짐", DELIVERED, {"cause": "ir", "why": "분모"}, None),
    Answer("결과가 다름", ALL_ORDERS, None, "결과가 다르다"),
    Answer("고쳤다는데 아직 다름", ALL_ORDERS, {"cause": "sql", "why": "조인"}, "결과가 다르다"),
    Answer("까닭이 없음", ALL_ORDERS, {"cause": "definition"}, "why"),
    Answer("모르는 까닭", ALL_ORDERS, {"cause": "etc", "why": "모름"}, "cause"),
    Answer("SQL이 없음", None, None, "정답 SQL이 없다"),
    Answer("SQL이 실행되지 않음", "SELECT x FROM gold.fact_orders", None, "실행되지 않는다"),
], ids=lambda case: case.label)
def test_results_are_compared_with_the_answer(case: Answer, con: duckdb.DuckDBPyConnection) -> None:
    row = {"id": "A01", "status": "ok", "ir": FITS, "difference": case.difference}
    problems = result_problems(row, case.sql, ONTOLOGY, con)
    if case.problem is None:
        assert problems == []
    else:
        assert len(problems) == 1
        assert case.problem in problems[0]


class Matched(NamedTuple):
    label: str
    columns: list[str] | None
    problem: str | None


@pytest.mark.parametrize("case", [
    Matched("거르는 데만 쓴 열을 뺌", ["customer_state", "order_count"], None),
    Matched("열을 고르지 않음", None, "결과가 다르다"),
    Matched("없는 열", ["customer_state", "orders"], "IR이 내지 않는 열"),
    Matched("차원이 뒤에 있음", ["order_count", "customer_state"], "차원을 앞에"),
], ids=lambda case: case.label)
def test_answer_columns_are_matched_with_the_named_ones(case: Matched, con: duckdb.DuckDBPyConnection) -> None:
    sql = "SELECT customer_state, COUNT(*) FROM gold.fact_orders WHERE order_status = 'delivered' GROUP BY 1"
    ir = {"metrics": [{"id": "product_amount"}, {"id": "order_count"}], "dimensions": [{"id": "customer_state"}]}
    problems = result_problems({"id": "A01", "ir": ir, "columns": case.columns}, sql, ONTOLOGY, con)
    if case.problem is None:
        assert problems == []
    else:
        assert len(problems) == 1
        assert case.problem in problems[0]


class Ordered(NamedTuple):
    label: str
    columns: list[str] | None
    direction: str
    problem: str | None
    hidden: bool = False


@pytest.mark.parametrize("case", [
    Ordered("같은 순서", None, "DESC", None),
    Ordered("숨긴 정렬 기준", None, "ASC", None, hidden=True),
    Ordered("반대 순서", None, "ASC", "결과가 다르다"),
    Ordered("정렬 기준이 비교할 열에 없음", ["customer_state"], "DESC", "정렬 기준"),
], ids=lambda case: case.label)
def test_row_order_is_compared_when_the_ir_sorts(case: Ordered, con: duckdb.DuckDBPyConnection) -> None:
    sql = (
        "SELECT customer_state, COUNT(*) FROM gold.fact_orders WHERE order_status = 'delivered'"
        f" GROUP BY 1 ORDER BY 2 {case.direction}"
    )
    hidden = {"metrics": [{"id": "order_count", "hidden": True}, {"id": "order_count", "name": "shown"}]}
    ir = {
        **(hidden if case.hidden else FITS),
        "dimensions": [{"id": "customer_state"}], "order_by": [{"by": "order_count", "direction": "desc"}],
    }
    problems = result_problems({"id": "A01", "ir": ir, "columns": case.columns}, sql, ONTOLOGY, con)
    if case.problem is None:
        assert problems == []
    else:
        assert len(problems) == 1
        assert case.problem in problems[0]


def test_every_question_is_judged_once() -> None:
    row = {"id": "A01", "status": "ok", "ir": FITS}
    assert report({"A02"}, [row, row], ONTOLOGY) == ["A02: 판정이 없다", "A01: 질문에 없다", "A01: 판정이 2개다"]
