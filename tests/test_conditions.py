from typing import Any, NamedTuple

import pytest

from text_to_sql.conditions import conditions_of
from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology
from text_to_sql.values import Scalar

ONTOLOGY = load_ontology()

type Item = dict[str, Any]

ORDERS: Item = {"id": "order_count"}
SELLER: Item = {"id": "seller"}
MONTH: Item = {"id": "purchase_date", "grain": "month"}
IN_2017: Item = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
SHOWN_2017 = "구매 시점: 2017-01-01부터 2017-12-31까지"


def where(dimension: Item, op: str, value: Scalar | list[Scalar] | None = None) -> Item:
    return {"kind": "dimension", "dimension": dimension, "op": op, "value": value}


def shown(raw: Item) -> list[str]:
    return conditions_of(IR.model_validate({"metrics": [ORDERS], **raw}), ONTOLOGY)


class Shown(NamedTuple):
    condition: Item
    text: str


@pytest.mark.parametrize("case", [
    Shown(IN_2017, SHOWN_2017),
    Shown(
        {"kind": "time_range", "dimension": "purchase_date", "last": {"n": 6, "unit": "month"}},
        "구매 시점: 2018-03-01부터 2018-08-31까지 (최근 6개월)",
    ),
    Shown(where({"id": "customer_state"}, "in", ["SP", "RJ"]), "고객 주(State): SP, RJ"),
    Shown(where({"id": "customer_state"}, "!=", "SP"), "고객 주(State): SP 제외"),
    Shown(where({"id": "payment_installments"}, ">=", 6), "할부 횟수: 6 이상"),
    Shown(where({"id": "payment_installments"}, "between", [2, 6]), "할부 횟수: 2부터 6까지"),
    Shown(where({"id": "delivered_date"}, "is_null"), "수령 시점: 값 없음"),
    Shown(where({"id": "purchase_date", "grain": "day_of_week"}, "=", 1), "주문 요일: 월요일"),
    Shown(
        where({"elapsed": {"start": "seller_first_sale_date", "end": "purchase_date", "unit": "full_month"}}, "<", 6),
        "첫 판매 시점부터 구매 시점까지의 달 수(꽉 찬 달로 셈): 6 미만",
    ),
    Shown(
        {"kind": "metric", "per": "customer", "metric": "order_count", "op": ">=", "value": 2, "filters": [IN_2017]},
        f"고객마다 주문 수: 2 이상 ({SHOWN_2017})",
    ),
    Shown(
        {"kind": "metric", "per": ["order_customer", "product"], "metric": "order_item_count", "op": ">=", "value": 2},
        "주문 고객 레코드·상품마다 판매 수량: 2 이상",
    ),
], ids=lambda case: case.text)
def test_filter_is_put_into_words(case: Shown) -> None:
    assert shown({"filters": [case.condition]}) == [case.text]


def test_negated_rule_says_so() -> None:
    [text] = shown({"filters": [{"kind": "segment", "rule": "late_delivery", "negate": True}]})
    assert text == "다음이 아닌 것: 고객이 배송 예정일보다 늦은 날짜에 받은 주문"


def test_condition_on_one_column_names_the_column() -> None:
    canceled = where({"id": "order_status"}, "=", "canceled")
    rate = {**ORDERS, "name": "cancel_rate", "orders": "all", "filters": [canceled], "calc": [
        {"type": "divide", "metric": "order_count", "orders": "all"},
    ]}
    assert shown({
        "metrics": [rate, ORDERS], "dimensions": [{"id": "customer_state"}], "filters": [IN_2017],
        "order_by": [{"by": "cancel_rate", "direction": "desc"}], "limit": {"n": 5},
    }) == [SHOWN_2017, "cancel_rate에만: 주문 상태: canceled", "결과 행: cancel_rate 내림차순 5개"]


def test_condition_on_the_divisor_is_told_apart() -> None:
    def orders_from(state: str) -> list[Item]:
        return [where({"id": "customer_state"}, "=", state)]

    divisor = {"type": "divide", "metric": "order_count", "filters": orders_from("RJ")}
    ratio = {**ORDERS, "name": "ratio", "filters": orders_from("SP"), "calc": [divisor]}
    assert shown({"metrics": [ratio]}) == [
        "ratio에만: 고객 주(State): SP", "ratio 계산에 쓴 주문 수에만: 고객 주(State): RJ",
    ]


def test_group_of_entities_is_explained() -> None:
    top = {"per": "seller", "metric": "product_amount", "top_percent": 10, "name": "top_seller", "filters": [IN_2017]}
    assert shown({
        "dimensions": [top], "having": [{"dimension": "top_seller", "op": "=", "value": True}],
    }) == [f"top_seller: 판매자 중 상품 매출 상위 10% ({SHOWN_2017})", "결과 행: top_seller 해당"]


def test_rows_chosen_from_the_result_are_shown() -> None:
    assert shown({
        "dimensions": [MONTH, SELLER], "having": [{"metric": "order_count", "op": ">=", "value": 1000}],
        "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 3, "per": ["purchase_date"]},
    }) == ["결과 행: 주문 수 1,000 이상", "결과 행: 구매 월마다 주문 수 내림차순 3개"]


def test_no_condition_shows_nothing() -> None:
    assert shown({"dimensions": [MONTH]}) == []
