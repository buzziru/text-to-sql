from collections.abc import Iterator
from functools import cache
from typing import Any, NamedTuple

import duckdb
import pytest
from eval_set import EVAL
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.baseline import SqlAnswer, run_select, sql_check, table_definitions
from text_to_sql.catalog import schema_prompt, sql_prompt
from text_to_sql.config import DB_PATH
from text_to_sql.evaluate import Grade, Question, confidence, grade, load_questions
from text_to_sql.ir import IR
from text_to_sql.response import Answer, Clarification, Rejection

QUESTIONS = [question for path in sorted(EVAL.glob("*.jsonl")) for question in load_questions(path)]
BY_ID = {question.id: question for question in QUESTIONS}


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": "false"}) as opened:
        yield opened


def graded(question: Question, response: object, con: duckdb.DuckDBPyConnection) -> Grade:
    assert response is None or isinstance(response, (Answer, SqlAnswer, Clarification, Rejection))
    return grade(question, response, lambda sql: rows_of(con, sql), ONTOLOGY)


@cache
def rows_of(con: duckdb.DuckDBPyConnection, sql: str) -> list[tuple[object, ...]]:
    return run_select(con, sql)


@pytest.mark.parametrize(
    "question", [q for q in QUESTIONS if q.kind == "normal" and q.ir], ids=lambda question: question.id
)
def test_gold_answers_are_right(question: Question, con: duckdb.DuckDBPyConnection) -> None:
    for ir, sql in zip(question.ir, question.sql, strict=True):
        assert graded(question, Answer(kind="answer", ir=ir), con) == Grade(True, True)
        assert graded(question, SqlAnswer(kind="answer", sql=sql), con) == Grade(True)


@pytest.mark.parametrize(
    "question", [q for q in QUESTIONS if q.kind == "normal" and not q.ir], ids=lambda question: question.id
)
def test_answers_are_graded_without_gold_ir(question: Question, con: duckdb.DuckDBPyConnection) -> None:
    sql = question.sql[0]
    assert graded(question, SqlAnswer(kind="answer", sql=sql), con) == Grade(True)
    assert graded(question, SqlAnswer(kind="answer", sql=f"SELECT * FROM ({sql}) LIMIT 0"), con) == Grade(False)


YEAR = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
ORDERS = """FROM gold.fact_orders WHERE order_status = 'delivered'
    AND purchased_at >= '2017-01-01' AND purchased_at < '2018-01-01'"""
BY_STATE = f"SELECT customer_state, COUNT(*) AS n {ORDERS} GROUP BY 1"
FIVE_STATES = f"SELECT * FROM ({BY_STATE} ORDER BY n DESC LIMIT 5)"
STATES: dict[str, Any] = {
    "metrics": [{"id": "order_count"}], "dimensions": [{"id": "customer_state"}], "filters": [YEAR],
}
LARGEST_FIRST: dict[str, Any] = {**STATES, "order_by": [{"by": "order_count", "direction": "desc"}]}
CROSS: dict[str, Any] = {
    **STATES, "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "customer_state"}],
    "spread": {"dimension": "customer_state", "n": 2},
}
SELLERS = """WITH s AS (
    SELECT seller_id, SUM(price) AS p FROM gold.fact_order_items WHERE order_status = 'delivered' GROUP BY 1
), r AS (SELECT p, ROW_NUMBER() OVER (ORDER BY p DESC, seller_id) <= CEIL(COUNT(*) OVER () * 0.05) AS top FROM s)
"""
TOP_SELLERS: dict[str, Any] = {
    "metrics": [{"id": "product_amount"}],
    "dimensions": [{"metric": "product_amount", "per": "seller", "top_percent": [5], "name": "group"}],
}
CATEGORIES = f"""SELECT product_category, COUNT(*) FROM (
    SELECT p.product_category_name_english AS product_category, i.*
    FROM gold.fact_order_items i LEFT JOIN gold.dim_products p USING (product_id)
) {ORDERS.removeprefix("FROM gold.fact_orders")} GROUP BY 1"""


def cross(first: str, second: str) -> str:
    counts = ", ".join(f"COUNT(*) FILTER (customer_state = '{state}')" for state in (first, second))
    return f"SELECT DATE_TRUNC('month', purchased_at)::DATE, {counts} {ORDERS} GROUP BY 1"


class Answered(NamedTuple):
    ir: dict[str, Any]
    gold: str
    answer: str
    is_right: bool


ANSWERED = {
    "순서를 물었는데 뒤집음": Answered(
        LARGEST_FIRST, f"{BY_STATE} ORDER BY n DESC", f"{BY_STATE} ORDER BY n", False),
    "몇 개만 고른 답의 순서": Answered(
        {**LARGEST_FIRST, "limit": {"n": 5}}, FIVE_STATES, f"{FIVE_STATES} ORDER BY n", True),
    "값 하나가 다름": Answered(
        STATES, BY_STATE, BY_STATE.replace("COUNT(*)", "COUNT(*) + (customer_state = 'SP')::INT"), False),
    "행 하나가 빠짐": Answered(STATES, BY_STATE, f"SELECT * FROM ({BY_STATE}) WHERE customer_state <> 'RR'", False),
    "열로 놓은 값의 순서": Answered(CROSS, cross("SP", "RJ"), cross("RJ", "SP"), True),
    "열로 놓은 값이 다름": Answered(CROSS, cross("SP", "RJ"), cross("SP", "MG"), False),
    "구간의 이름이 다름": Answered(
        TOP_SELLERS, SELLERS + "SELECT IF(top, '상위 5%', '나머지'), SUM(p) FROM r GROUP BY 1",
        SELLERS + "SELECT top, SUM(p) FROM r GROUP BY 1", True),
    "질문이 정한 구간의 이름이 다름": Answered(
        {**TOP_SELLERS, "dimensions": [{**TOP_SELLERS["dimensions"][0], "labels": ["우수", "일반"]}]},
        SELLERS + "SELECT IF(top, '우수', '일반'), SUM(p) FROM r GROUP BY 1",
        SELLERS + "SELECT IF(top, '상위 5%', '나머지'), SUM(p) FROM r GROUP BY 1", False),
    "구간의 값이 다름": Answered(
        TOP_SELLERS, SELLERS + "SELECT IF(top, '상위 5%', '나머지'), SUM(p) FROM r GROUP BY 1",
        SELLERS + "SELECT top, SUM(p) + 1 FROM r GROUP BY 1", False),
    "빈 값을 이름 없이 냄": Answered(
        {**STATES, "metrics": [{"id": "order_item_count"}], "dimensions": [{"id": "product_category"}]},
        CATEGORIES.replace("SELECT product_category", "SELECT COALESCE(product_category, '카테고리 없음')", 1),
        CATEGORIES, True),
    "이름이 같은 도시를 가르는 주가 빠짐": Answered(
        {**STATES, "dimensions": [{"id": "customer_city"}]},
        f"SELECT customer_city, customer_state, COUNT(*) {ORDERS} GROUP BY 1, 2",
        f"SELECT customer_city, COUNT(*) {ORDERS} GROUP BY customer_city, customer_state", False),
}


def asked(ir: dict[str, Any], sql: str) -> Question:
    return BY_ID["D01"].model_copy(update={"kind": "normal", "ir": [IR.model_validate(ir)], "sql": [sql]})


@pytest.mark.parametrize("case", ANSWERED.values(), ids=ANSWERED.keys())
def test_answers_are_graded_by_the_comparison_rules(case: Answered, con: duckdb.DuckDBPyConnection) -> None:
    question = asked(case.ir, case.gold)
    assert graded(question, Answer(kind="answer", ir=question.ir[0]), con) == Grade(True, True)
    assert graded(question, SqlAnswer(kind="answer", sql=case.answer), con) == Grade(case.is_right)


def test_right_answer_from_another_ir_is_told_apart(con: duckdb.DuckDBPyConnection) -> None:
    other = IR.model_validate({**STATES, "metrics": [{"id": "order_count", "filters": [YEAR]}], "filters": []})
    assert graded(asked(STATES, BY_STATE), Answer(kind="answer", ir=other), con) == Grade(True, False)


def clarification(*terms: str) -> Clarification:
    options = ["가", "나"]
    return Clarification.model_validate(
        {
            "kind": "clarify",
            "terms": [{"source": "new", "term": term, "question": "?", "options": options} for term in terms],
        }
    )


def test_answering_an_unclear_question_is_wrong(con: duckdb.DuckDBPyConnection) -> None:
    question = BY_ID["D24"]
    assert graded(question, Answer(kind="answer", ir=question.ir[0]), con) == Grade(False)
    assert graded(BY_ID["D01"], clarification("판매자 수"), con) == Grade(False)
    assert graded(BY_ID["D01"], None, con) == Grade(False)


def test_question_back_points_at_every_unclear_term_and_nothing_else(con: duckdb.DuckDBPyConnection) -> None:
    question = BY_ID["D24"].model_copy(update={"terms": [["단골"], ["많이 사는"]]})
    assert graded(question, clarification("단골 고객", "많이사는"), con).result
    assert not graded(question, clarification("단골"), con).result
    assert not graded(question, clarification("단골", "많이 사는", "카테고리"), con).result


def test_rejection_is_right_only_when_it_is_the_answer(con: duckdb.DuckDBPyConnection) -> None:
    rejection = Rejection(kind="reject", missing=["환불"], reason="환불 기록이 없다")
    assert graded(BY_ID["D20"], rejection, con).result
    assert not graded(BY_ID["D01"], rejection, con).result


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; SELECT 2",
        "COPY (SELECT 1) TO '/tmp/x.csv'",
        "SET threads = 1",
        "SELECT * FROM read_text('/etc/hostname')",
        "SELECT * FROM 없는_테이블",
    ],
)
def test_unsafe_or_broken_sql_is_reported(sql: str, con: duckdb.DuckDBPyConnection) -> None:
    [problem] = sql_check(con, ONTOLOGY)(SqlAnswer(kind="answer", sql=sql))
    assert "실행하지 못했다" in problem


def test_defined_sql_sees_tables_and_the_same_definitions(con: duckdb.DuckDBPyConnection) -> None:
    prompt = sql_prompt(ONTOLOGY, {}, table_definitions(con))
    assert "CREATE TABLE gold.fact_orders" in prompt
    ids = (*ONTOLOGY.metrics, *ONTOLOGY.dimensions, *ONTOLOGY.rules)
    assert [id_ for id_ in ids if f"id: {id_}\n" not in prompt] == []


def test_schema_baseline_gets_nothing_from_the_ontology(con: duckdb.DuckDBPyConnection) -> None:
    prompt = schema_prompt(table_definitions(con))
    assert "CREATE TABLE gold.fact_orders" in prompt
    fields = ["null_labels", "group_with", "default_filters", "delivered'"]
    terms = [*ONTOLOGY.ambiguous_terms, *ONTOLOGY.defined_terms, *fields]
    assert [term for term in terms if term in prompt] == []
    assert sql_check(con)(clarification("없는 말")) == []


def test_confidence_interval() -> None:
    low, high = confidence(32, 40)
    assert (round(low, 3), round(high, 3)) == (0.652, 0.895)
