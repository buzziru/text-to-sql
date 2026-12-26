from collections.abc import Iterator

import duckdb
import pytest
from eval_set import EVAL
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.baseline import SqlAnswer, run_select, sql_check, table_definitions
from text_to_sql.catalog import schema_prompt, sql_prompt
from text_to_sql.config import DB_PATH
from text_to_sql.evaluate import Grade, Question, confidence, grade, load_questions
from text_to_sql.response import Answer, Clarification, Rejection

QUESTIONS = [question for name in ("dev", "test") for question in load_questions(EVAL / f"{name}.jsonl")]
BY_ID = {question.id: question for question in QUESTIONS}


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": "false"}) as opened:
        yield opened


def graded(question: Question, response: object, con: duckdb.DuckDBPyConnection) -> Grade:
    assert response is None or isinstance(response, (Answer, SqlAnswer, Clarification, Rejection))
    return grade(question, response, lambda sql: run_select(con, sql), ONTOLOGY)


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
