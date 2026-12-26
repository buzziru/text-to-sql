from typing import Any, NamedTuple

import pytest

from text_to_sql.confirm import points_to_confirm
from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology
from text_to_sql.response import Answer

ONTOLOGY = load_ontology()
YEAR = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
TOP = {"metric": "product_amount", "per": "seller", "top_percent": 10, "name": "top"}
REPEAT = {"kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 2}
STATE = [{"id": "customer_state"}]
CUSTOMERS = [{"id": "customer_count"}]
PER_SELLER = {"id": "order_count", "name": "ratio", "calc": [{"type": "divide", "metric": "seller_count"}]}


class Asked(NamedTuple):
    ir: dict[str, Any]
    points: int


SHARE = {"id": "customer_count", "name": "share", "calc": [{"type": "share"}]}

CASES = {
    "바깥 기간이 걸리지 않는 상위 비율": Asked(
        {"metrics": [{"id": "product_amount"}], "dimensions": [TOP], "filters": [YEAR]}, 1),
    "바깥 기간이 걸리지 않는 개체 조건": Asked({"metrics": CUSTOMERS, "filters": [YEAR, REPEAT]}, 1),
    "지표에 건 기간": Asked({"metrics": [{"id": "customer_count", "filters": [YEAR, REPEAT]}]}, 1),
    "기간을 적음": Asked({"metrics": CUSTOMERS, "filters": [YEAR, {**REPEAT, "filters": [YEAR]}]}, 0),
    "전체 기간이라고 적음": Asked({"metrics": CUSTOMERS, "filters": [YEAR, {**REPEAT, "filters": []}]}, 0),
    "바깥에 기간이 없음": Asked({"metrics": CUSTOMERS, "filters": [REPEAT]}, 0),
    "판매자 수를 고객의 주로 나눔": Asked({"metrics": [{"id": "seller_count"}], "dimensions": STATE}, 1),
    "분모의 판매자 수를 고객의 주로 나눔": Asked({"metrics": [PER_SELLER], "dimensions": STATE}, 1),
    "판매자의 주로 나눔": Asked(
        {"metrics": [{"id": "seller_count", "split_by": {"customer_state": "seller_state"}}], "dimensions": STATE}, 0),
    "고객의 주가 맞다고 적음": Asked({"metrics": [{"id": "seller_count", "split_by": {}}], "dimensions": STATE}, 0),
    "분자만 나누지 않은 비율": Asked(
        {"metrics": [*CUSTOMERS, {**PER_SELLER, "split_by": {"product_category": None}}],
         "dimensions": [{"id": "product_category"}]}, 1),
    "분모만 나누지 않은 비율": Asked(
        {"metrics": [{**PER_SELLER, "calc": [{**PER_SELLER["calc"][0], "split_by": {"product_category": None}}]}],
         "dimensions": [{"id": "product_category"}]}, 0),
    "이름으로 적은 분모의 판매자 수를 고객의 주로 나눔": Asked(
        {"metrics": [{"id": "order_count", "calc": [{"type": "divide", "metric": "sellers"}]},
                     {"id": "seller_count", "name": "sellers", "hidden": True}],
         "dimensions": STATE}, 1),
    "비중만 있고 값이 없음": Asked({"metrics": [SHARE], "dimensions": STATE}, 1),
    "비중 옆에 값이 있음": Asked({"metrics": [SHARE, *CUSTOMERS], "dimensions": STATE}, 0),
    "비중 옆의 값을 숨김": Asked(
        {"metrics": [SHARE, {"id": "customer_count", "hidden": True}], "dimensions": STATE,
         "order_by": [{"by": "customer_count"}]}, 1),
    "고객 수를 고객의 주로 나눔": Asked({"metrics": CUSTOMERS, "dimensions": STATE}, 0),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_choices_left_out_are_found(case: Asked) -> None:
    answer = Answer(kind="answer", ir=IR.model_validate(case.ir))
    assert len(points_to_confirm(answer, ONTOLOGY)) == case.points
