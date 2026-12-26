from typing import Any, NamedTuple

import pytest
from pydantic import TypeAdapter, ValidationError
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.response import Response, response_problems, validate_response

RESPONSE: TypeAdapter[Response] = TypeAdapter(Response)

type Item = dict[str, Any]


def new(term: str, *options: str) -> Item:
    return {"source": "new", "term": term, "question": "어느 뜻인가요?", "options": list(options)}


def clarify(*terms: Item) -> Item:
    return {"kind": "clarify", "terms": list(terms)}


REVENUE: Item = {"source": "glossary", "term": "매출"}
MANY: Item = new("많이 사는", "매출", "상품 수")


@pytest.mark.parametrize("response", [
    {"kind": "answer", "ir": {"metrics": [{"id": "product_amount"}]}},
    clarify(REVENUE, MANY),
    clarify(new("N일 내 재구매율", "30일", "90일")),
    {"kind": "reject", "missing": ["환불 기록"], "reason": "환불 건수를 셀 수 없다"},
], ids=["answer", "clarify", "clarify_a_value", "reject"])
def test_each_kind_is_accepted(response: Item) -> None:
    problems = validate_response(RESPONSE.validate_python(response), ONTOLOGY)
    assert (problems.missing, problems.rejected) == ([], [])


class Mismatch(NamedTuple):
    response: Item
    message: str


@pytest.mark.parametrize("case", [
    Mismatch(clarify(), "at least 1 item"),
    Mismatch(clarify(REVENUE, REVENUE), "같은 말을 두 번"),
    Mismatch(clarify(new("많이 사는", "매출")), "at least 2 items"),
    Mismatch(clarify(new("많이 사는", "매출", "매출")), "같은 선택지"),
    Mismatch(clarify({**REVENUE, "question": "어느 뜻인가요?"}), "Extra inputs"),
    Mismatch({"kind": "reject", "missing": [], "reason": "없다"}, "at least 1 item"),
    Mismatch({"kind": "answer", "ir": {"metrics": [{"id": "product_amount"}]}, "terms": [REVENUE]}, "Extra inputs"),
], ids=["no_term", "same_term", "one_option", "same_option", "rewritten_question", "nothing_missing", "two_kinds"])
def test_malformed_response_is_rejected(case: Mismatch) -> None:
    with pytest.raises(ValidationError, match=case.message):
        RESPONSE.validate_python(case.response)


@pytest.mark.parametrize("case", [
    Mismatch(clarify({"source": "glossary", "term": "많이 사는"}), "목록에 많이 사는이 없다"),
    Mismatch(clarify(new("매출", "상품 매출", "주문 금액")), "목록의 질문을 쓴다"),
    Mismatch(clarify(new("배송비 부담", "합계", "상품당 평균")), "되묻지 않는다"),
    Mismatch(clarify(new("상품 매출", "배송비 제외", "배송비 포함")), "되묻지 않는다"),
    Mismatch(clarify(new("상품 폭", "가로", "세로")), "되묻지 않는다"),
    Mismatch(clarify(new("벤더", "판매자", "배송업체")), "되묻지 않는다"),
], ids=["not_listed", "listed", "defined", "metric_alias", "attribute_alias", "concept_alias"])
def test_clarification_must_match_the_glossary(case: Mismatch) -> None:
    [problem] = validate_response(RESPONSE.validate_python(case.response), ONTOLOGY).rejected
    assert case.message in problem


def test_answer_reports_the_problems_of_its_ir() -> None:
    response = RESPONSE.validate_python({"kind": "answer", "ir": {"metrics": [{"id": "없는_지표"}]}})
    assert validate_response(response, ONTOLOGY).missing


PER_DIMENSION = {
    "시간 차원마다 고름": {"metrics": [{"id": "order_count"}], "filters": [
        {"kind": "metric", "metric": "order_count", "per": "purchase_date", "op": ">=", "value": 20}]},
    "상위 개체 자리의 차원": {"metrics": [{"id": "order_count", "top": {"per": "customer_state", "n": 3}}]},
}


@pytest.mark.parametrize("ir", PER_DIMENSION.values(), ids=PER_DIMENSION.keys())
def test_dimension_that_per_cannot_take_is_explained(ir: dict[str, Any]) -> None:
    problems = response_problems(RESPONSE.validate_python({"kind": "answer", "ir": ir}), ONTOLOGY)
    assert len(problems) == 1
    assert "이 per에는 적지 못하는 차원" in problems[0] and "having에 적는다" in problems[0]
