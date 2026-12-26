from typing import Any, NamedTuple

import pytest
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.conditions import conditions_of
from text_to_sql.ir import IR, PeriodUnit
from text_to_sql.values import Scalar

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
    Shown(where({"id": "purchase_date", "grain": "quarter"}, "=", "2018-01-01"), "구매 시점(분기): 2018-01-01"),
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
    Shown(
        {
            "kind": "metric", "per": "order", "metric": "order_total_amount", "op": ">", "value": 0.01,
            "minus": {"metric": "payment_amount", "absolute": True},
        },
        "주문마다 절댓값(주문 금액 - 결제 금액): 0.01 초과",
    ),
], ids=lambda case: case.text)
def test_filter_is_put_into_words(case: Shown) -> None:
    assert shown({"filters": [case.condition]}) == [case.text]


@pytest.mark.parametrize("unit", PeriodUnit)
def test_recent_period_of_every_unit_is_shown(unit: PeriodUnit) -> None:
    names = {"day": "일", "week": "주", "month": "개월", "quarter": "분기", "year": "년"}
    recent = {"kind": "time_range", "dimension": "purchase_date", "last": {"n": 2, "unit": unit}}
    [text] = shown({"filters": [recent]})
    assert text.endswith(f"2018-08-31까지 (최근 2{names[unit]})")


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
        "ratio에만: 고객 주(State): SP", "ratio 계산에서 나눈 주문 수에만: 고객 주(State): RJ",
    ]


def test_subtracted_and_divided_metrics_are_told_apart() -> None:
    def orders_from(state: str) -> list[Item]:
        return [where({"id": "customer_state"}, "=", state)]

    gap = {**ORDERS, "name": "gap", "filters": orders_from("SP"), "calc": [
        {"type": "divide", "metric": "order_count", "filters": orders_from("RJ")},
        {"type": "minus", "metric": "order_count", "filters": orders_from("MG")},
    ]}
    assert shown({"metrics": [gap]}) == [
        "gap에만: 고객 주(State): SP",
        "gap 계산에서 나눈 주문 수에만: 고객 주(State): RJ",
        "gap 계산에서 뺀 주문 수에만: 고객 주(State): MG",
    ]


def test_narrowed_column_is_not_called_by_its_metric() -> None:
    narrowed = {**ORDERS, "filters": [where({"id": "customer_state"}, "=", "SP")]}
    texts = shown({
        "metrics": [narrowed], "dimensions": [MONTH],
        "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 3},
    })
    assert texts[-1] == "결과 행: order_count 내림차순 3개"


def test_equal_groups_are_not_read_as_one_grade() -> None:
    grade = {"per": "customer", "metric": "product_amount", "ntile": 10, "name": "grade"}
    assert shown({"dimensions": [grade]}) == ["grade: 고객별 상품 매출에 따라 나눈 1~10등급(1등급이 가장 큼)"]


def test_group_of_entities_is_explained() -> None:
    top = {"per": "seller", "metric": "product_amount", "top_percent": 10, "name": "top_seller", "filters": [IN_2017]}
    assert shown({
        "dimensions": [top], "having": [{"dimension": "top_seller", "op": "=", "value": True}],
    }) == [f"top_seller: 판매자 중 상품 매출 상위 10% ({SHOWN_2017})", "결과 행: top_seller 해당"]


def test_tiers_of_entities_are_explained() -> None:
    tiers = {"per": "seller", "metric": "product_amount", "top_percent": [5, 20], "name": "tier"}
    assert shown({"dimensions": [tiers]}) == ["tier: 상품 매출 내림차순으로 판매자 수의 상위 5%, 20%에서 나눈 구간"]


def test_named_groups_tell_which_side_each_name_is() -> None:
    grade = {"per": "seller", "metric": "product_amount", "ntile": 2, "smallest_first": True, "name": "grade",
             "labels": ["신규", "우수"]}
    sizes = {"per": "order", "metric": "order_item_count", "bins": [2], "name": "size", "labels": ["단품", "묶음"]}
    days = {"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "day"}, "bins": [7], "name": "days",
            "labels": ["빠름", "느림"]}
    assert shown({"dimensions": [grade, sizes, days]}) == [
        "grade: 판매자별 상품 매출에 따라 나눈 1~2등급(1등급이 가장 작음), 이름은 작은 쪽부터 신규, 우수",
        "size: 주문별 판매 수량, 이름은 작은 쪽부터 단품, 묶음(경계 2)",
        "days: 구매 시점부터 수령 시점까지의 일수의 구간, 이름은 작은 쪽부터 빠름, 느림(경계 7)",
    ]


def test_condition_on_both_sides_of_a_pair_is_told() -> None:
    pair = {"pair": "product", "same": ["seller"], "name": "sold"}
    assert shown({"dimensions": [pair], "filters": [IN_2017, where({"id": "seller_state"}, "=", "SP")]}) == [
        SHOWN_2017, "짝의 양쪽 모두 판매자 주(State): SP", "짝의 양쪽이 같은 것: 판매자",
    ]


def test_values_put_in_columns_are_told() -> None:
    texts = shown({"dimensions": [MONTH, SELLER], "spread": {"dimension": "seller", "n": 5}})
    assert texts == ["결과 열: 판매자 가운데 전체 값이 큰 5개"]


def test_rows_chosen_from_the_result_are_shown() -> None:
    assert shown({
        "dimensions": [MONTH, SELLER], "having": [{"metric": "order_count", "op": ">=", "value": 1000}],
        "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 3, "per": ["purchase_date"]},
    }) == ["결과 행: 주문 수 1,000 이상", "결과 행: 구매 월마다 주문 수 내림차순 3개"]


def test_no_condition_shows_nothing() -> None:
    assert shown({"dimensions": [MONTH]}) == []


def test_value_of_each_entity_is_explained() -> None:
    first, second = ({"kind": "dimension", "dimension": "purchase_number", "op": "=", "value": n} for n in (1, 2))
    assert shown({"metrics": [{"aggregate": "percentile", "at": 25, "per": "customer", "name": "v", "of": {
        "metric": "product_amount", "filters": [second], "minus": {"metric": "product_amount", "filters": [first]}}}],
    }) == ["v: 고객마다 구한 상품 매출 - 상품 매출의 하위 25% 위치의 값 "
           "(구매 차수: 2, 뺀 값에만 구매 차수: 1, 집계할 행이 없으면 뺌)"]
