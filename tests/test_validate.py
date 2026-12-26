from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any, Literal, NamedTuple

import pytest
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.ir import (
    IR,
    Calc,
    Change,
    Dimension,
    DimensionFilter,
    DimensionRef,
    Divide,
    Each,
    Elapsed,
    EntityDimension,
    Filter,
    Having,
    MetricFilter,
    MetricRef,
    Minus,
    MovingAverage,
    OrderScope,
    Per,
    PeriodUnit,
    RunningTotal,
    SegmentFilter,
    Step,
    Subtrahend,
    TimeRangeFilter,
    ValueAggregate,
    ValueDivisor,
)
from text_to_sql.validate import (
    Problems,
    ir_calc_problems,
    ir_order_problems,
    ir_params_problems,
    ir_per_problems,
    ir_value_problems,
    validate,
)
from text_to_sql.values import Grain, Op, Params, Scalar

START: date = ONTOLOGY.reference_dates["analysis_start_date"].value
END: date = ONTOLOGY.reference_dates["observation_end_date"].value
MAX_DAYS = (END - START).days
MIN_DAYS: int = ONTOLOGY.parameters["days"].min


def result_metric(metric: str, params: Params) -> IR:
    return IR(metrics=[MetricRef(id=metric, params=params)])


def having(metric: str, params: Params) -> IR:
    return IR(
        metrics=[MetricRef(id="order_count")],
        dimensions=[DimensionRef(id="customer_state")],
        having=[Having(metric=metric, params=params, op=Op.GT, value=0)],
    )


def segment_filter(rule: str, params: Params) -> IR:
    condition = SegmentFilter(kind="segment", rule=rule, params=params)
    return IR(metrics=[MetricRef(id="order_count")], filters=[condition])


def metric_filter(metric: str, params: Params) -> IR:
    condition = MetricFilter(kind="metric", metric=metric, params=params, per="customer", op=Op.GTE, value=1)
    return IR(metrics=[MetricRef(id="order_count")], filters=[condition])


def nested_segment_filter(rule: str, params: Params) -> IR:
    inner = SegmentFilter(kind="segment", rule=rule, params=params)
    outer = MetricFilter(kind="metric", metric="order_count", per="customer", op=Op.GTE, value=1, filters=[inner])
    return IR(metrics=[MetricRef(id="order_count")], filters=[outer])


def calc_minus(metric: str, params: Params) -> IR:
    minus = Minus(type="minus", metric=metric, params=params)
    return IR(metrics=[MetricRef(id="customer_count", calc=[minus])])


def metric_filter_minus(metric: str, params: Params) -> IR:
    condition = MetricFilter(
        kind="metric", metric="order_item_count", minus=Subtrahend(metric=metric, params=params),
        per="customer", op=Op.GTE, value=1,
    )
    return IR(metrics=[MetricRef(id="order_count")], filters=[condition])


def measure_filter(rule: str, params: Params) -> IR:
    condition = SegmentFilter(kind="segment", rule=rule, params=params)
    return IR(metrics=[MetricRef(id="order_count", filters=[condition]), MetricRef(id="customer_count")])


def calc_minus_filter(rule: str, params: Params) -> IR:
    condition = SegmentFilter(kind="segment", rule=rule, params=params)
    minus = Minus(type="minus", metric="order_count", filters=[condition])
    return IR(metrics=[MetricRef(id="customer_count", calc=[minus])])


def calc_divide(metric: str, params: Params) -> IR:
    divide = Divide(type="divide", metric=metric, params=params)
    return IR(metrics=[MetricRef(id="customer_count", calc=[divide])])


def calc_divide_filter(rule: str, params: Params) -> IR:
    condition = SegmentFilter(kind="segment", rule=rule, params=params)
    divide = Divide(type="divide", metric="order_count", filters=[condition])
    return IR(metrics=[MetricRef(id="customer_count", calc=[divide])])


def entity_dimension(metric: str, params: Params) -> IR:
    dimension = EntityDimension(metric=metric, params=params, per="customer", name="group")
    return IR(metrics=[MetricRef(id="order_count")], dimensions=[dimension])


def entity_dimension_filter(rule: str, params: Params) -> IR:
    condition = SegmentFilter(kind="segment", rule=rule, params=params)
    dimension = EntityDimension(metric="order_count", per="customer", filters=[condition], name="group")
    return IR(metrics=[MetricRef(id="order_count")], dimensions=[dimension])


class Boundary(NamedTuple):
    days: int
    accepted: bool


@pytest.mark.parametrize("case", [
    Boundary(MIN_DAYS - 1, False),
    Boundary(MIN_DAYS, True),
    Boundary(MAX_DAYS, True),
    Boundary(MAX_DAYS + 1, False),
])
def test_days_must_be_within_observation_period(case: Boundary) -> None:
    problems = list(ir_params_problems(result_metric("repeat_rate_within", {"days": case.days}), ONTOLOGY))
    assert len(problems) == (0 if case.accepted else 1), problems


class Place(NamedTuple):
    build: Callable[[str, Params], IR]
    with_days: str
    without_params: str


PLACES = [
    Place(result_metric, "repeat_rate_within", "order_count"),
    Place(having, "repeat_rate_within", "order_count"),
    Place(segment_filter, "repeat_within", "repeat_customer"),
    Place(nested_segment_filter, "repeat_within", "repeat_customer"),
    Place(metric_filter, "repeat_customer_count_within", "order_count"),
    Place(calc_minus, "repeat_customer_count_within", "order_count"),
    Place(metric_filter_minus, "repeat_customer_count_within", "order_count"),
    Place(measure_filter, "repeat_within", "repeat_customer"),
    Place(calc_minus_filter, "repeat_within", "repeat_customer"),
    Place(calc_divide, "repeat_customer_count_within", "order_count"),
    Place(calc_divide_filter, "repeat_within", "repeat_customer"),
    Place(entity_dimension, "repeat_customer_count_within", "order_count"),
    Place(entity_dimension_filter, "repeat_within", "repeat_customer"),
]


@pytest.mark.parametrize("case", PLACES, ids=lambda case: case.build.__name__)
def test_params_are_checked_in_every_place(case: Place) -> None:
    assert list(ir_params_problems(case.build(case.with_days, {"days": MIN_DAYS}), ONTOLOGY)) == []
    assert list(ir_params_problems(case.build(case.without_params, {}), ONTOLOGY)) == []

    missing = list(ir_params_problems(case.build(case.with_days, {}), ONTOLOGY))
    assert len(missing) == 1, missing
    unexpected = list(ir_params_problems(case.build(case.without_params, {"days": MIN_DAYS}), ONTOLOGY))
    assert len(unexpected) == 1, unexpected


class Along(NamedTuple):
    label: str
    dimension: Dimension
    accepted: bool


MONTHS_SINCE_FIRST = Elapsed(start="first_purchase_date", end="purchase_date", unit=PeriodUnit.MONTH)

ALONG = [
    Along("시간 차원, grain 있음", DimensionRef(id="purchase_date", grain=Grain.MONTH), True),
    Along("시간 차원, grain 없음", DimensionRef(id="purchase_date"), True),
    Along("수치 차원", DimensionRef(id="seller_longest_streak"), True),
    Along("구간으로 묶은 수치 차원", DimensionRef(id="recency_days", bins=[100, 500]), True),
    Along("elapsed", DimensionRef(elapsed=MONTHS_SINCE_FIRST, name="months"), True),
    Along("개체의 등급", EntityDimension(metric="order_count", per="customer", ntile=4, name="grade"), True),
    Along("문자열 차원", DimensionRef(id="product_category"), False),
    Along("bins를 붙인 문자열 차원", DimensionRef(id="product_category", bins=[3]), False),
]


@pytest.mark.parametrize("case", ALONG, ids=lambda case: case.label)
def test_running_total_needs_ordered_dimension(case: Along) -> None:
    along = case.dimension.ref
    calcs: list[Calc] = [RunningTotal(type="running_total", along=along), Step(type="step", along=along, to="next")]
    for calc in calcs:
        metric = MetricRef(id="product_amount", calc=[calc])
        problems = list(ir_calc_problems(IR(metrics=[metric], dimensions=[case.dimension]), ONTOLOGY))
        if case.accepted:
            assert problems == []
        else:
            assert len(problems) == 1, problems
            assert along in problems[0] and calc.type in problems[0] and "shown" not in problems[0]


class Whole(NamedTuple):
    ir: dict[str, Any]
    rejected: str | None


GRADE = {"metric": "product_amount", "per": "product", "cumulative_share": [80, 95], "name": "grade"}
SOLD = [{"id": "sold_product_count"}]


def graded(op: str, value: Scalar) -> dict[str, Any]:
    return {"metrics": SOLD, "dimensions": [GRADE], "having": [{"dimension": "grade", "op": op, "value": value}]}


def per_order(outer: str, inner: str) -> dict[str, Any]:
    of = {"metric": "product_amount", "orders": inner}
    return {"metrics": [{"aggregate": "avg", "per": "order", "name": "x", "orders": outer, "of": of}]}


def chosen_status(orders: str) -> dict[str, Any]:
    chosen = {"kind": "metric", "metric": "order_count", "orders": orders, "per": "order_status", "op": ">", "value": 9}
    return {"metrics": [{"id": "order_count", "orders": "all"}], "filters": [chosen]}


WHOLES = {
    "합에 top": Whole({"metrics": [{"id": "product_amount", "top": {"per": "seller", "n": 3}}]}, None),
    "겹쳐 세는 개수에 top": Whole({"metrics": [{"id": "customer_count", "top": {"per": "seller", "n": 3}}]}, "top"),
    "나눈 값의 누적 비중": Whole(
        {"metrics": SOLD, "dimensions": [{**GRADE, "divide": {"metric": "order_item_count"}}]}, "cumulative_share"),
    "평균의 누적 비중": Whole(
        {"metrics": SOLD, "dimensions": [{**GRADE, "metric": "average_review_score"}]}, "cumulative_share"),
    "등급으로 고름": Whole(graded("=", "A"), None),
    "없는 등급": Whole(graded("=", "D"), "있는 값"),
    "등급을 숫자로 적음": Whole(graded("=", 1), "있는 값"),
    "등급의 크기를 견줌": Whole(graded(">=", "B"), "순서가 없는"),
    "나눈 값에서 비율 지표를 뺌": Whole({"metrics": [{"id": "late_order_count", "name": "gap", "calc": [
        {"type": "divide", "metric": "order_count"}, {"type": "minus", "metric": "late_delivery_rate"}]}]},
        "이미 비율"),
    "비율 지표끼리 뺌": Whole({"metrics": [{"id": "late_delivery_rate", "name": "gap", "calc": [
        {"type": "minus", "metric": "late_delivery_rate", "split_by": {"customer_state": None}}]}],
        "dimensions": [{"id": "customer_state"}]}, None),
    "주문 상태마다 배송 완료 주문만 셈": Whole(chosen_status("delivered"), "orders를 all로"),
    "주문 상태마다 모든 주문을 셈": Whole(chosen_status("all"), None),
    "안팎의 주문 상태가 같음": Whole(per_order("all", "all"), None),
    "안쪽만 배송 완료": Whole(per_order("all", "delivered"), "orders"),
    "안쪽만 모든 상태": Whole(per_order("delivered", "all"), "orders"),
}


@pytest.mark.parametrize("case", WHOLES.values(), ids=WHOLES.keys())
def test_values_of_entities_must_be_addable_and_comparable(case: Whole) -> None:
    problems = validate(IR.model_validate(case.ir), ONTOLOGY).rejected
    if case.rejected is None:
        assert problems == []
    else:
        assert len(problems) == 1, problems
        assert case.rejected in problems[0]


class Shown(NamedTuple):
    label: str
    metric: str
    calc: list[Calc]
    rejected: str | None
    each: Each | None = None


def minus(metric: str) -> list[Calc]:
    return [Minus(type="minus", metric=metric)]


SHOWN = [
    Shown("SUM", "product_amount", [], None),
    Shown("COUNT", "order_item_count", [], None),
    Shown("COUNT_DISTINCT", "customer_count", [], None),
    Shown("AVG", "average_review_score", [], "average_review_score"),
    Shown("RATIO", "average_order_value", [], "average_order_value"),
    Shown("MEDIAN", "median_days_to_second_purchase", [], "median_days_to_second_purchase"),
    Shown("SUM에서 SUM을 뺌", "product_amount", minus("freight_amount"), None),
    Shown("SUM에서 AVG를 뺌", "product_amount", minus("average_review_score"), "average_review_score"),
    Shown("SUM에서 RATIO를 뺌", "product_amount", minus("average_order_value"), "average_order_value"),
    Shown("running_total", "product_amount", [RunningTotal(type="running_total", along="purchase_date")], None),
    Shown("비우는 AVG", "average_review_score", [
        RunningTotal(type="running_total", along="purchase_date"),
    ], None),
    Shown("moving_average", "product_amount", [
        MovingAverage(type="moving_average", along="purchase_date", n=3),
    ], None),
    Shown("change", "product_amount", [
        Change(type="change", time_dimension="purchase_date", shift=1, unit=PeriodUnit.MONTH, output="pct_change"),
    ], None),
    Shown("행마다 되풀이되는 값을 뺌", "product_amount", [
        Minus(type="minus", metric="freight_amount", split_by={"purchase_date": None}),
    ], "product_amount"),
    Shown("COUNT를 나눔", "order_item_count", [Divide(type="divide", metric="customer_count")], "order_item_count"),
    Shown("하루 평균", "product_amount", [], "product_amount",
          Each(dimension="purchase_date", grain=Grain.DAY, stat="avg")),
    Shown("하루 중앙값", "product_amount", [], "product_amount",
          Each(dimension="purchase_date", grain=Grain.DAY, stat="median")),
    Shown("비우는 running_total에서 AVG를 뺌", "product_amount", [
        RunningTotal(type="running_total", along="purchase_date"), *minus("average_review_score"),
    ], None),
]


@pytest.mark.parametrize("case", SHOWN, ids=lambda case: case.label)
def test_shown_totals_need_addable_metrics(case: Shown) -> None:
    ir = IR(
        metrics=[MetricRef(id=case.metric, calc=case.calc, each=case.each)],
        dimensions=[DimensionRef(id="purchase_date", grain=Grain.MONTH)],
        filters=[TimeRangeFilter(kind="time_range", dimension="purchase_date", start=START, end=END)],
        totals="shown",
    )
    problems = list(ir_calc_problems(ir, ONTOLOGY))
    if case.rejected is None:
        assert problems == []
    else:
        assert len(problems) == 1, problems
        assert case.rejected in problems[0] and "shown" in problems[0] and "누적" not in problems[0]


ORDER_STATUS = DimensionRef(id="order_status")
CANCELED = DimensionFilter(kind="dimension", dimension=ORDER_STATUS, op=Op.EQ, value="canceled")
DELIVERED = DimensionFilter(kind="dimension", dimension=ORDER_STATUS, op=Op.EQ, value="delivered")
NOT_CANCELED = DimensionFilter(kind="dimension", dimension=ORDER_STATUS, op=Op.NE, value="canceled")
NOT_DELIVERED = DimensionFilter(kind="dimension", dimension=ORDER_STATUS, op=Op.NE, value="delivered")
NEITHER_CANCELED_NOR_SHIPPED = DimensionFilter(
    kind="dimension", dimension=ORDER_STATUS, op=Op.NOT_IN, value=["canceled", "shipped"],
)
NEITHER_DELIVERED_NOR_CANCELED = DimensionFilter(
    kind="dimension", dimension=ORDER_STATUS, op=Op.NOT_IN, value=["delivered", "canceled"],
)
IN_TRANSIT = SegmentFilter(kind="segment", rule="in_transit")
NOT_IN_PROGRESS = SegmentFilter(kind="segment", rule="in_progress", negate=True)
VALID = SegmentFilter(kind="segment", rule="valid_order")
NOT_VALID = SegmentFilter(kind="segment", rule="valid_order", negate=True)
LATE = SegmentFilter(kind="segment", rule="late_delivery")
ALL_ORDERS = MetricRef(id="order_count", orders="all")
ORDER_SCOPES: tuple[OrderScope, ...] = ("delivered", "all")
BY_STATE = DimensionRef(id="customer_state")


def released_result(metric: str, orders: OrderScope) -> IR:
    return IR(metrics=[MetricRef(id=metric, orders=orders)])


def released_minus(metric: str, orders: OrderScope) -> IR:
    calc = Minus(type="minus", metric=metric, orders=orders)
    return IR(metrics=[MetricRef(id="order_count", orders="all", calc=[calc])])


def released_divide(metric: str, orders: OrderScope) -> IR:
    calc = Divide(type="divide", metric=metric, orders=orders)
    return IR(metrics=[MetricRef(id="order_count", orders=orders, calc=[calc])])


def released_having(metric: str, orders: OrderScope) -> IR:
    condition = Having(metric=metric, orders=orders, op=Op.GT, value=0)
    return IR(metrics=[ALL_ORDERS], dimensions=[BY_STATE], having=[condition])


def released_metric_filter(metric: str, orders: OrderScope) -> IR:
    condition = MetricFilter(kind="metric", metric=metric, orders=orders, per="seller", op=Op.GTE, value=1)
    return IR(metrics=[ALL_ORDERS], filters=[condition])


def released_metric_filter_minus(metric: str, orders: OrderScope) -> IR:
    condition = MetricFilter(
        kind="metric", metric="order_item_count", orders=orders, minus=Subtrahend(metric=metric),
        per="seller", op=Op.GTE, value=1,
    )
    return IR(metrics=[ALL_ORDERS], filters=[condition])


def released_entity_dimension(metric: str, orders: OrderScope) -> IR:
    dimension = EntityDimension(metric=metric, orders=orders, per="seller", name="group")
    return IR(metrics=[ALL_ORDERS], dimensions=[dimension])


@pytest.mark.parametrize("metric", [
    "repeat_customer_count", "late_order_count", "median_days_to_second_purchase", "repeat_customer_rate",
])
@pytest.mark.parametrize("build", [
    released_result, released_minus, released_divide, released_having, released_metric_filter,
    released_metric_filter_minus, released_entity_dimension,
])
def test_only_metrics_within_one_order_release_delivered_in_every_place(
    build: Callable[[str, OrderScope], IR], metric: str
) -> None:
    problems = list(ir_order_problems(build(metric, "all"), ONTOLOGY))
    assert len(problems) == 1, problems
    assert list(ir_order_problems(build(metric, "delivered"), ONTOLOGY)) == []
    for releasable in ("customer_count", "average_order_value", "payment_amount", "payment_count", "review_count"):
        assert list(ir_order_problems(build(releasable, "all"), ONTOLOGY)) == []


def status_in_result(orders: OrderScope, status: Filter) -> IR:
    return IR(metrics=[MetricRef(id="customer_count", orders=orders, filters=[status])])


def status_in_ir(orders: OrderScope, status: Filter) -> IR:
    return IR(metrics=[MetricRef(id="customer_count", orders=orders)], filters=[status])


def status_in_minus(orders: OrderScope, status: Filter) -> IR:
    calc = Minus(type="minus", metric="customer_count", orders=orders, filters=[status])
    return IR(metrics=[MetricRef(id="order_count", orders="all", calc=[calc])])


def status_around_having(orders: OrderScope, status: Filter) -> IR:
    condition = Having(metric="customer_count", orders=orders, op=Op.GT, value=0)
    return IR(metrics=[ALL_ORDERS], dimensions=[BY_STATE], filters=[status], having=[condition])


def status_in_metric_filter(orders: OrderScope, status: Filter) -> IR:
    condition = MetricFilter(
        kind="metric", metric="order_count", orders=orders, per="seller", op=Op.GTE, value=1, filters=[status],
    )
    return IR(metrics=[MetricRef(id="customer_count")], filters=[condition])


def status_in_entity_dimension(orders: OrderScope, status: Filter) -> IR:
    dimension = EntityDimension(metric="order_count", orders=orders, per="seller", filters=[status], name="group")
    return IR(metrics=[MetricRef(id="customer_count")], dimensions=[dimension])


@pytest.mark.parametrize("build", [
    status_in_result, status_in_ir, status_in_minus, status_around_having, status_in_metric_filter,
    status_in_entity_dimension,
])
def test_only_picking_another_status_needs_all_orders_in_every_place(
    build: Callable[[OrderScope, Filter], IR]
) -> None:
    for beyond in (CANCELED, IN_TRANSIT, NOT_DELIVERED, NOT_VALID, NEITHER_DELIVERED_NOR_CANCELED):
        problems = list(ir_order_problems(build("delivered", beyond), ONTOLOGY))
        assert len(problems) == 1, problems
        assert list(ir_order_problems(build("all", beyond), ONTOLOGY)) == []
    for within in (DELIVERED, VALID, LATE, NOT_CANCELED, NEITHER_CANCELED_NOR_SHIPPED, NOT_IN_PROGRESS):
        assert list(ir_order_problems(build("delivered", within), ONTOLOGY)) == []


def split_result(orders: OrderScope) -> IR:
    return IR(metrics=[MetricRef(id="order_count", orders=orders)], dimensions=[ORDER_STATUS])


def split_by_result(orders: OrderScope) -> IR:
    moved = MetricRef(id="order_count", name="moved", orders=orders, split_by={"customer_state": "order_status"})
    return IR(metrics=[ALL_ORDERS, moved], dimensions=[BY_STATE])


def split_minus(orders: OrderScope) -> IR:
    calc = Minus(type="minus", metric="customer_count", orders=orders)
    return IR(metrics=[MetricRef(id="order_count", orders="all", calc=[calc])], dimensions=[ORDER_STATUS])


def split_by_divide(orders: OrderScope) -> IR:
    calc = Divide(type="divide", metric="customer_count", orders=orders, split_by={"customer_state": "order_status"})
    return IR(metrics=[MetricRef(id="order_count", orders=orders, calc=[calc])], dimensions=[BY_STATE])


def split_having(orders: OrderScope) -> IR:
    condition = Having(metric="customer_count", orders=orders, op=Op.GT, value=0)
    return IR(metrics=[ALL_ORDERS], dimensions=[ORDER_STATUS], having=[condition])


@pytest.mark.parametrize("build", [split_result, split_by_result, split_minus, split_by_divide, split_having])
def test_splitting_by_status_needs_all_orders_in_every_place(build: Callable[[OrderScope], IR]) -> None:
    problems = list(ir_order_problems(build("delivered"), ONTOLOGY))
    assert len(problems) == 1, problems
    assert list(ir_order_problems(build("all"), ONTOLOGY)) == []


def test_status_outside_entity_aggregates_does_not_reach_them() -> None:
    condition = MetricFilter(kind="metric", metric="order_count", per="customer", op=Op.GTE, value=1)
    dimension = EntityDimension(metric="order_count", per="customer", name="group")
    by_status = IR(metrics=[ALL_ORDERS], dimensions=[ORDER_STATUS, dimension], filters=[condition])
    canceled = IR(metrics=[ALL_ORDERS], dimensions=[dimension], filters=[condition, CANCELED])
    for ir in (by_status, canceled):
        assert list(ir_order_problems(ir, ONTOLOGY)) == []


def days_between(start: str, end: str) -> DimensionRef:
    return DimensionRef(elapsed=Elapsed(start=start, end=end, unit=PeriodUnit.DAY))


def average(per: str, of: DimensionRef, orders: OrderScope = "delivered") -> IR:
    value = ValueAggregate(aggregate="avg", per=per, of=of, name="value", orders=orders)
    return IR(metrics=[value])


class Value(NamedTuple):
    label: str
    per: str
    of: DimensionRef
    rejected: str | None


SCORE = DimensionRef(id="review_score")
RECENCY = DimensionRef(id="recency_days")
STREAK = DimensionRef(id="seller_longest_streak")
APPROVAL_TO_CARRIER = days_between("approved_date", "carrier_date")
FIRST_TO_EACH_PURCHASE = days_between("first_purchase_date", "purchase_date")
FIRST_TO_LAST_PURCHASE = days_between("first_purchase_date", "last_purchase_date")
SEVERAL_PER_CUSTOMER = "customer 하나에 값이 여럿"

VALUES = [
    Value("주문의 수치", "order", SCORE, None),
    Value("고객의 수치", "customer", RECENCY, None),
    Value("주문마다 그 고객의 수치", "order", RECENCY, None),
    Value("상품 항목마다 그 판매자의 수치", "order_item", STREAK, None),
    Value("주문의 두 시점", "order", APPROVAL_TO_CARRIER, None),
    Value("고객의 두 시점", "customer", FIRST_TO_LAST_PURCHASE, None),
    Value("주문마다 고객의 시점부터 주문의 시점까지", "order", FIRST_TO_EACH_PURCHASE, None),
    Value("문자열 차원", "order", DimensionRef(id="customer_state"), "customer_state"),
    Value("규칙으로 정한 문자열 차원", "order", DimensionRef(id="late_delivery_status"), "late_delivery_status"),
    Value("시간 차원", "order", DimensionRef(id="purchase_date"), "purchase_date"),
    Value("R 점수", "customer", DimensionRef(id="r_score"), "r_score"),
    Value("F 점수", "customer", DimensionRef(id="f_score"), "f_score"),
    Value("M 점수", "customer", DimensionRef(id="m_score"), "m_score"),
    Value("고객마다 주문의 수치", "customer", SCORE, SEVERAL_PER_CUSTOMER),
    Value("고객마다 주문의 기간", "customer", APPROVAL_TO_CARRIER, SEVERAL_PER_CUSTOMER),
    Value("고객마다 첫 구매부터 구매까지", "customer", FIRST_TO_EACH_PURCHASE, SEVERAL_PER_CUSTOMER),
    Value("주문마다 판매자의 수치", "order", STREAK, "order 하나에 값이 여럿"),
]


@pytest.mark.parametrize("case", VALUES, ids=lambda case: case.label)
def test_aggregated_value_is_a_number_and_single_per_entity(case: Value) -> None:
    divide = Divide(type="divide", metric=ValueDivisor(aggregate="avg", per=case.per, of=case.of))
    divided = IR(metrics=[MetricRef(id="order_count", name="value", calc=[divide])])
    for ir in (average(case.per, case.of), divided):
        problems = list(ir_value_problems(ir, ONTOLOGY))
        assert len(problems) == (case.rejected is not None), problems
        assert all(case.rejected in problem for problem in problems if case.rejected)


COUNTED = [
    Value("주문의 범주", "order", DimensionRef(id="customer_city"), None),
    Value("상품 항목마다 그 상품의 범주", "order_item", DimensionRef(id="product_category"), None),
    Value("개체를 가리키는 차원", "order", DimensionRef(id="customer"), "개체라"),
    Value("수치 차원", "order", SCORE, "범주 차원이 아니라"),
    Value("시간 차원", "order", DimensionRef(id="purchase_date"), "범주 차원이 아니라"),
    Value("두 시점", "order", APPROVAL_TO_CARRIER, "범주 차원이 아니라"),
    Value("고객마다 여러 도시", "customer", DimensionRef(id="customer_city"), "값이 여럿이라"),
]


@pytest.mark.parametrize("case", COUNTED, ids=lambda case: case.label)
def test_counted_value_is_a_category_and_single_per_entity(case: Value) -> None:
    count = ValueDivisor(aggregate="count_distinct", per=case.per, of=case.of)
    divide = Divide(type="divide", metric=count)
    column = ValueAggregate(aggregate="count_distinct", per=case.per, of=case.of, name="value")
    for ir in (IR(metrics=[column]), IR(metrics=[MetricRef(id="order_count", name="value", calc=[divide])])):
        problems = list(ir_value_problems(ir, ONTOLOGY))
        assert len(problems) == (case.rejected is not None), problems
        assert all(case.rejected in problem for problem in problems if case.rejected)


@pytest.mark.parametrize("of", [RECENCY, FIRST_TO_LAST_PURCHASE], ids=["수치", "두 시점"])
def test_customer_values_do_not_release_delivered(of: DimensionRef) -> None:
    problems = list(ir_order_problems(average("customer", of, "all"), ONTOLOGY))
    assert len(problems) == 1, problems
    assert list(ir_order_problems(average("customer", of), ONTOLOGY)) == []


@pytest.mark.parametrize("per", ["order", "order_item", "payment", "review"])
@pytest.mark.parametrize("of", [SCORE, APPROVAL_TO_CARRIER], ids=["수치", "두 시점"])
def test_order_values_release_delivered(of: DimensionRef, per: str) -> None:
    assert list(ir_order_problems(average(per, of, "all"), ONTOLOGY)) == []


@pytest.mark.parametrize("orders", ["delivered", "all"])
def test_counted_order_status_needs_all_orders(orders: OrderScope) -> None:
    status = DimensionRef(id="order_status")
    value = ValueAggregate(aggregate="count_distinct", per="order", of=status, name="value", orders=orders)
    assert bool(list(ir_order_problems(IR(metrics=[value]), ONTOLOGY))) == (orders == "delivered")


def entity_metric_filter(per: str, orders: OrderScope) -> IR:
    condition = MetricFilter(kind="metric", metric="order_item_count", orders=orders, per=per, op=Op.GTE, value=1)
    return IR(metrics=[MetricRef(id="order_count")], filters=[condition])


def entity_metric_filter_minus(per: str, orders: OrderScope) -> IR:
    condition = MetricFilter(
        kind="metric", metric="order_item_count", orders=orders, minus=Subtrahend(metric="order_count"),
        per=per, op=Op.GTE, value=1,
    )
    return IR(metrics=[MetricRef(id="order_count")], filters=[condition])


def entity_dimension_per(per: str, orders: OrderScope) -> IR:
    dimension = EntityDimension(metric="order_item_count", orders=orders, per=per, name="group")
    return IR(metrics=[MetricRef(id="order_count")], dimensions=[dimension])


@pytest.mark.parametrize("build", [entity_metric_filter, entity_metric_filter_minus, entity_dimension_per])
def test_every_entity_releases_delivered(build: Callable[[str, OrderScope], IR]) -> None:
    for per in ("customer", "seller", "order"):
        for orders in ORDER_SCOPES:
            assert list(ir_order_problems(build(per, orders), ONTOLOGY)) == []


@pytest.mark.parametrize("metric", ["late_order_count", "repeat_customer_count"])
def test_customer_entities_keep_delivered_only_metrics(metric: str) -> None:
    def problems(orders: OrderScope) -> list[list[str]]:
        condition = MetricFilter(kind="metric", metric=metric, orders=orders, per="customer", op=Op.GTE, value=1)
        subtracted = MetricFilter(
            kind="metric", metric="order_count", orders=orders, minus=Subtrahend(metric=metric),
            per="customer", op=Op.GTE, value=1,
        )
        dimension = EntityDimension(metric=metric, orders=orders, per="customer", name="group")
        irs = [
            IR(metrics=[ALL_ORDERS], filters=[condition]),
            IR(metrics=[ALL_ORDERS], filters=[subtracted]),
            IR(metrics=[ALL_ORDERS], dimensions=[dimension]),
        ]
        return [list(ir_order_problems(ir, ONTOLOGY)) for ir in irs]

    assert [len(found) for found in problems("all")] == [1, 1, 1]
    assert problems("delivered") == [[], [], []]


class ShownValue(NamedTuple):
    label: str
    totals: Literal["all", "shown"]
    calc: list[Calc]
    accepted: bool


SHOWN_VALUES = [
    ShownValue("보이는 행을 더한다", "shown", [], False),
    ShownValue("전체로 다시 집계한다", "all", [], True),
    ShownValue("비우는 change", "shown", [
        Change(type="change", time_dimension="purchase_date", shift=1, unit=PeriodUnit.MONTH, output="previous"),
    ], True),
]


@pytest.mark.parametrize("case", SHOWN_VALUES, ids=lambda case: case.label)
def test_shown_totals_reject_aggregated_values(case: ShownValue) -> None:
    value = ValueAggregate(aggregate="avg", per="order", of=SCORE, name="value", calc=case.calc)
    by_month = DimensionRef(id="purchase_date", grain=Grain.MONTH)
    problems = list(ir_calc_problems(IR(metrics=[value], dimensions=[by_month], totals=case.totals), ONTOLOGY))
    if case.accepted:
        assert problems == []
    else:
        assert len(problems) == 1, problems
        assert "value" in problems[0] and "shown" in problems[0]


def filtered_per(per: Per) -> IR:
    condition = MetricFilter(kind="metric", metric="order_count", per=per, op=Op.GTE, value=2)
    return IR(metrics=[MetricRef(id="order_count")], filters=[condition])


def grouped_per(per: Per) -> IR:
    dimension = EntityDimension(metric="order_count", per=per, name="group")
    return IR(metrics=[MetricRef(id="order_count")], dimensions=[dimension])


class PerEntities(NamedTuple):
    per: Per
    rejected: bool


@pytest.mark.parametrize("build", [filtered_per, grouped_per], ids=["조건", "차원"])
@pytest.mark.parametrize(
    "case",
    [
        PerEntities("seller", False),
        PerEntities(["order", "product"], False),
        PerEntities(["customer", "seller"], False),
        PerEntities(["product", "payment"], True),
        PerEntities(["product", "seller", "review"], True),
    ],
    ids=lambda case: str(case.per),
)
def test_entities_of_per_meet_in_one_row(case: PerEntities, build: Callable[[Per], IR]) -> None:
    problems = list(ir_per_problems(build(case.per), ONTOLOGY))
    assert len(problems) == int(case.rejected), problems


class Unfit(NamedTuple):
    label: str
    ir: dict[str, Any]
    reason: str


ORDERS = [{"id": "order_count"}]
PAYMENTS = [{"id": "payment_amount"}]
SELLER_STATES = [{"id": "seller_state"}]
SHIPPING_YEAR = {"kind": "time_range", "dimension": "shipping_limit_date", "start": "2018-01-01", "end": "2019-01-01"}
REVIEW_TO_SHIPPING = {"elapsed": {"start": "review_created_date", "end": "shipping_limit_date", "unit": "day"}}


def matching(dimension: str | dict[str, Any], op: str, value: Scalar | list[Scalar]) -> dict[str, Any]:
    ref = {"id": dimension} if isinstance(dimension, str) else dimension
    return {"metrics": ORDERS, "filters": [{"kind": "dimension", "dimension": ref, "op": op, "value": value}]}


PURCHASE_MONTH = {"id": "purchase_date", "grain": "month"}
TOP_BUYERS = {"metric": "order_count", "per": "customer", "top_percent": 10, "name": "top"}

NO_ITEMS = str(ONTOLOGY.relationships["order_contains_order_item"].null_label)

YEAR_CHANGE = {"id": "order_count", "calc": [{
    "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year", "output": "difference"}]}
DIVIDE_BY_DELIVERED = {
    "type": "divide", "metric": "order_count", "split_by": {"purchase_date": "delivered_date"}}
FIRST_HALF = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"}
PAIR = {"pair": "product_category", "name": "category"}

def by_city(split_by: dict[str, str | None], state: str = "customer_state") -> dict[str, Any]:
    return {
        "metrics": [*ORDERS, {"id": "order_count", "name": "other", "split_by": split_by}],
        "dimensions": [{"id": "customer_city"}, {"id": "customer_state", "name": state}],
    }


UNFIT = [
    *(
        Unfit(f"짝으로 나눈 {metric}", {"metrics": [{"id": metric}], "dimensions": [PAIR]}, reason)
        for metric, reason in [
            ("product_amount", "product_amount: 행을"), ("order_total_amount", "order_total_amount: 행을"),
            ("seller_count", "seller_count: 행을"), ("average_order_value", "product_amount: 행을"),
        ]
    ),
    Unfit("짝과 상품 항목의 차원", {"metrics": ORDERS, "dimensions": [PAIR, {"id": "seller_state"}]},
          "seller_state: 상품 항목의 값이라"),
    Unfit("한 값만 고른 짝", {"metrics": ORDERS, "dimensions": [PAIR], "filters": [
        {"kind": "dimension", "dimension": {"id": PAIR["pair"]}, "op": "=", "value": "toys"}]}, "짝이 없다"),
    Unfit("짝의 양쪽이 같은 주문의 값", {"metrics": ORDERS, "dimensions": [{**PAIR, "same": ["customer_state"]}]},
          "same에 쓰지 못한다"),
    Unfit("함께 나누는 차원이 있는 열", {
        "metrics": ORDERS, "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "customer_city"}],
        "spread": {"dimension": "customer_city"}}, "열로 놓지 못한다"),
    Unfit("범주 차원의 구간", {"metrics": ORDERS, "dimensions": [{"id": "customer_state", "bins": [1, 2]}]}, "bins"),
    Unfit("시간 차원의 구간", {"metrics": ORDERS, "dimensions": [{"id": "purchase_date", "bins": [1, 2]}]}, "bins"),
    Unfit("범주 차원의 날짜 범위", {"metrics": ORDERS, "filters": [
        {"kind": "time_range", "dimension": "customer_state", "start": "2018-01-01"}]}, "시간 차원이 아니라"),
    Unfit("범주 차원부터의 기간", {"metrics": ORDERS, "dimensions": [
        {"elapsed": {"start": "customer_state", "end": "purchase_date", "unit": "day"}, "name": "e"}]},
        "시간 차원이 아니라"),
    Unfit("집계할 값이 범주 차원부터의 기간", {"metrics": [{"aggregate": "avg", "per": "order", "name": "v", "of": {
        "elapsed": {"start": "customer_state", "end": "purchase_date", "unit": "day"}}}]}, "시간 차원이 아니라"),
    Unfit("범주 차원에 수", matching("customer_state", "=", 1), "값의 꼴: 문자열"),
    Unfit("범주 차원의 크기 비교", matching("customer_state", ">", "SP"), "순서가 없는 값"),
    Unfit("수치 차원에 문자열", matching("payment_installments", "=", "3"), "값의 꼴: 수"),
    Unfit("수치 차원에 참·거짓", matching("payment_installments", "=", True), "값의 꼴: 수"),
    Unfit("빈 값 이름의 크기 비교", matching("review_score", ">", "리뷰 없음"), "값의 꼴: 수"),
    Unfit("참·거짓 차원에 라벨", matching("late_delivery_status", "=", "지연"), "값의 꼴: true나 false"),
    Unfit("시간 차원에 달 이름", matching(PURCHASE_MONTH, "=", "5월"), "값의 꼴: month의 시작일"),
    Unfit("달의 시작일이 아닌 날짜", matching(PURCHASE_MONTH, "=", "2018-05-15"), "값의 꼴: month의 시작일"),
    Unfit("시간 차원에 수", matching("purchase_date", "=", 20180101), "값의 꼴: 시각"),
    Unfit("시각 차원이 날짜와 같음", matching("purchase_date", "=", "2018-05-01"), "grain을 day로"),
    Unfit("시각 차원이 날짜까지", matching("purchase_date", "<=", "2018-05-01"), "grain을 day로"),
    Unfit("시각 차원이 날짜 뒤", matching("purchase_date", ">", "2018-05-01"), "grain을 day로"),
    Unfit("시각 차원이 날짜 사이", matching("purchase_date", "between", ["2018-05-01", "2018-05-31"]), "grain을 day로"),
    Unfit("날짜 차원을 시각과 견줌", matching("estimated_date", "<", "2018-05-01 09:00"), "값의 꼴: 날짜(YYYY-MM-DD)"),
    Unfit("날짜 차원이 시각과 같음", matching("estimated_date", "=", "2018-05-01 09:00"), "값의 꼴: 날짜(YYYY-MM-DD)"),
    Unfit("경과 기간에 문자열", matching(REVIEW_TO_SHIPPING, "=", "3"), "값의 꼴: 수"),
    Unfit("없는 결제 수단", matching("payment_type", "in", ["credit_card", "pix"]), "없는 값이다: ['pix']"),
    Unfit("수치 차원에 다른 관계의 빈 값 이름", matching("payment_installments", "=", "리뷰 없음"), "값의 꼴: 수"),
    Unfit("범주 차원에 다른 관계의 빈 값 이름", matching("payment_type", "=", NO_ITEMS), "없는 값이다"),
    Unfit("결과 행의 차원 조건", {"metrics": ORDERS, "dimensions": [{"id": "customer_state"}], "having": [
        {"dimension": "customer_state", "op": "=", "value": 1}]}, "값의 꼴: 문자열"),
    Unfit("상위 비율에 수", {"metrics": ORDERS, "dimensions": [TOP_BUYERS], "having": [
        {"dimension": "top", "op": "=", "value": 1}]}, "값의 꼴: true나 false"),
    Unfit("지표를 fan-out 차원으로 나눔", {"metrics": PAYMENTS, "dimensions": SELLER_STATES},
          "seller_state 기준으로 나누면"),
    Unfit("뺄 지표를 나눔", {"metrics": [
        {"id": "product_amount", "calc": [{"type": "minus", "metric": "payment_amount"}]}],
        "dimensions": SELLER_STATES}, "payment_amount: seller_state"),
    Unfit("나눈 뒤 뺄 지표가 바꿔 나눈 차원을 나눌 지표도 따름", {"metrics": [{"id": "product_amount", "calc": [
        {"type": "divide", "metric": "payment_amount"},
        {"type": "minus", "metric": "freight_amount", "split_by": {"customer_state": "seller_state"}}]}],
        "dimensions": [{"id": "customer_state"}]}, "payment_amount: customer_state"),
    Unfit("결과에 없는 지표를 나눔", {"metrics": ORDERS, "dimensions": SELLER_STATES, "having": [
        {"metric": "payment_amount", "op": ">", "value": 1}]}, "payment_amount: seller_state"),
    Unfit("바꿔 나눈 차원", {"metrics": [*PAYMENTS, {"id": "payment_amount", "name": "b", "split_by": {
        "customer_state": "seller_state"}}], "dimensions": [{"id": "customer_state"}]},
        "payment_amount: customer_state"),
    Unfit("기간마다 다시 집계", {"metrics": [{"id": "payment_amount", "each": {
        "dimension": "shipping_limit_date", "grain": "month", "stat": "avg"}}], "filters": [SHIPPING_YEAR]},
        "payment_amount: shipping_limit_date"),
    Unfit("개체별 지표 조건", {"metrics": ORDERS, "filters": [
        {"kind": "metric", "metric": "payment_amount", "per": "seller", "op": ">", "value": 1}]},
        "payment_amount: seller"),
    Unfit("개체별 지표 조건에서 뺄 지표", {"metrics": ORDERS, "filters": [
        {"kind": "metric", "metric": "product_amount", "minus": {"metric": "payment_amount"}, "per": "seller",
         "op": ">", "value": 1}]}, "payment_amount: seller"),
    Unfit("개체별 집계 차원", {"metrics": ORDERS, "dimensions": [
        {"metric": "payment_amount", "per": "seller", "name": "paid"}]}, "payment_amount: seller"),
    Unfit("비율의 분자", {"metrics": [{"id": "average_order_value"}], "dimensions": [{"id": "review_record_score"}]},
          "product_amount: review_record_score"),
    Unfit("구매 기간을 비교하면서 배송 월로 나눔", {"metrics": [YEAR_CHANGE],
        "filters": [FIRST_HALF], "dimensions": [{"id": "delivered_date", "grain": "month"}]},
        "purchase_date의 기간을 비교하면서 같은 주문의 delivered_date로"),
    Unfit("배송 월로 비교하면서 구매 기간을 걺", {"metrics": [{"id": "order_count", "calc": [{
        "type": "change", "time_dimension": "delivered_date", "shift": 1, "unit": "year", "output": "previous"}]}],
        "filters": [FIRST_HALF], "dimensions": [{"id": "delivered_date", "grain": "month"}]},
        "delivered_date의 기간을 비교하면서 같은 주문의 purchase_date로"),
    Unfit("나눌 지표만 배송 월에 놓고 구매 기간을 걺", {
        "metrics": [{"id": "order_count", "calc": [DIVIDE_BY_DELIVERED, *YEAR_CHANGE["calc"]]}],
        "filters": [FIRST_HALF], "dimensions": [{"id": "purchase_date", "grain": "month"}]},
        "delivered_date의 기간을 비교하면서 같은 주문의 purchase_date로"),
    Unfit("구매 월로 비교하면서 배송 월로도 나눔", {"metrics": [YEAR_CHANGE], "dimensions": [
        {"id": "purchase_date", "grain": "month"}, {"id": "delivered_date", "grain": "month"}]},
        "purchase_date의 기간을 비교하면서 같은 주문의 delivered_date로"),
    Unfit("조건 하나가 fan-out 관계 둘에 걸림", matching(REVIEW_TO_SHIPPING, ">", 3), "판정할 행이 정해지지 않는다"),
    Unfit("조건 한쪽의 fan-out을 지표가 이미 지남", {
        **matching(REVIEW_TO_SHIPPING, ">", 3), "metrics": [{"id": "product_amount"}]}, "판정할 행이 정해지지 않는다"),
    Unfit("조건 한쪽의 fan-out을 결과 차원이 이미 지남", {
        **matching(REVIEW_TO_SHIPPING, ">", 3), "dimensions": SELLER_STATES}, "판정할 행이 정해지지 않는다"),
    Unfit("조건 양쪽의 fan-out을 결과 차원이 모두 지남", {
        **matching(REVIEW_TO_SHIPPING, ">", 3), "dimensions": [{"id": "review_record_score"}, *SELLER_STATES]},
        "판정할 행이 정해지지 않는다"),
    Unfit("도시만 바꿈", by_city({"customer_city": "seller_city"}), "'customer_state'를 seller_state로"),
    Unfit("주만 바꿈", by_city({"customer_state": "seller_state"}), "'customer_state'를 customer_state로"),
    Unfit("주만 뺌", by_city({"customer_state": None}), "'customer_state'를 customer_state로"),
    Unfit("도시를 바꾸고 주를 뺌", by_city({"customer_city": "seller_city", "customer_state": None}),
          "'customer_state'를 seller_state로"),
    Unfit("이름을 붙인 주를 두고 도시만 바꿈", by_city({"customer_city": "seller_city"}, "st"),
          "'st'를 seller_state로"),
    Unfit("뺄 지표를 나눌 지표에서 주만 뺌", {
        "dimensions": [{"id": "customer_city", "name": "city"}, {"id": "customer_state", "name": "st"}],
        "metrics": [{"id": "order_count", "calc": [
            {"type": "divide", "metric": "order_count", "split_by": {"city": None, "st": None}},
            {"type": "minus", "metric": "order_count", "split_by": {"city": "customer_city"}},
        ]}]}, "'st'를 customer_state로"),
    Unfit("바꾼 도시에 붙는 주가 이미 있음", {
        "metrics": [*ORDERS, {"id": "order_count", "name": "other", "split_by": {"customer_city": "seller_city"}}],
        "dimensions": [{"id": "customer_city"}, {"id": "seller_state"}]}, "내용이 같은 차원이 두 번 생긴다"),
    Unfit("수치 차원을 범주 차원으로 바꿈", {
        "metrics": [*ORDERS, {"id": "order_count", "name": "other", "split_by": {"review_score": "customer_state"}}],
        "dimensions": [{"id": "review_score"}]}, "review_score'와 customer_state은 값의 종류가 달라"),
    Unfit("붙일 주와 이름이 같은 다른 차원", {"metrics": ORDERS, "dimensions": [
        {"id": "customer_city"}, {"id": "seller_state", "name": "customer_state"}]}, "이름이 겹친다"),
    Unfit("붙일 주와 이름이 같은 지표", {
        "metrics": [{"id": "order_count", "name": "customer_state"}], "dimensions": [{"id": "customer_city"}]},
        "이름이 겹친다"),
]


@pytest.mark.parametrize("case", UNFIT, ids=lambda case: case.label)
def test_ir_that_does_not_fit_ontology_is_rejected(case: Unfit) -> None:
    problems = validate(IR.model_validate(case.ir), ONTOLOGY)
    assert problems.missing == []
    assert len(problems.rejected) == 1, problems.rejected
    assert case.reason in problems.rejected[0]


class Fit(NamedTuple):
    label: str
    ir: dict[str, Any]


FIT = [
    Fit("구매 기간을 비교하면서 지역으로 나누고 첫 구매 기간을 걺", {"metrics": [YEAR_CHANGE], "filters": [
        FIRST_HALF, {**FIRST_HALF, "dimension": "first_purchase_date"}], "dimensions": [{"id": "customer_state"}]}),
    Fit("나눌 지표만 배송 월에 놓음", {
        "metrics": [{"id": "order_count", "calc": [DIVIDE_BY_DELIVERED, *YEAR_CHANGE["calc"]]}],
        "dimensions": [{"id": "purchase_date", "grain": "month"}]}),
    Fit("고정한 기준을 배송 기간으로 정함", {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "divide", "metric": "order_count", "split_by": {"purchase_date": None},
            "filters": [{**FIRST_HALF, "dimension": "delivered_date"}]}, *YEAR_CHANGE["calc"]],
            "filters": [{"kind": "dimension", "dimension": {"id": "delivered_date"}, "op": "is_not_null"}]}],
        "dimensions": [{"id": "purchase_date", "grain": "month"}]}),
    Fit("구매 기간을 비교하면서 첫 구매월로 나눔", {"metrics": [YEAR_CHANGE],
        "filters": [FIRST_HALF], "dimensions": [{"id": "first_purchase_date", "grain": "month"}]}),
    Fit("빈 값 이름과 같은 수치 차원", matching("review_score", "=", "리뷰 없음")),
    Fit("이어진 행이 없을 때의 이름", matching("seller_state", "!=", NO_ITEMS)),
    Fit("참·거짓 차원", matching("late_delivery_status", "in", [True, False])),
    Fit("자른 시점", matching(PURCHASE_MONTH, ">=", "2018-05-01")),
    Fit("날짜 차원이 날짜와 같음", matching("estimated_date", "=", "2018-05-01")),
    Fit("날짜 차원이 날짜까지", matching("estimated_date", "<=", "2018-05-01")),
    Fit("시각 차원이 날짜부터", matching("purchase_date", ">=", "2018-05-01")),
    Fit("시각 차원이 날짜 앞", matching("purchase_date", "<", "2018-05-01")),
    Fit("시각 차원이 시각까지", matching("purchase_date", "<=", "2018-05-01 09:00")),
    Fit("하루로 묶은 시각 차원이 날짜까지", matching({"id": "purchase_date", "grain": "day"}, "<=", "2018-05-01")),
    Fit("하루로 묶은 시각 차원이 날짜와 같음", matching({"id": "purchase_date", "grain": "day"}, "=", "2018-05-01")),
    Fit("달 중간 날짜와 크기 비교", matching(PURCHASE_MONTH, ">=", "2018-05-15")),
    Fit("있는 결제 수단", matching("payment_type", "!=", "boleto")),
    Fit("수치 차원의 구간", {"metrics": PAYMENTS, "dimensions": [{"id": "payment_installments", "bins": [2, 6]}]}),
    Fit("도시와 주를 함께 바꿈", by_city({"customer_city": "seller_city", "customer_state": "seller_state"})),
    Fit("도시와 주를 함께 뺌", by_city({"customer_city": None, "customer_state": None})),
    Fit("도시만 뺌", by_city({"customer_city": None})),
    Fit("중복 없이 세는 지표는 fan-out 차원으로도 나눔", {"metrics": ORDERS, "dimensions": SELLER_STATES}),
]


@pytest.mark.parametrize("case", FIT, ids=lambda case: case.label)
def test_ir_that_fits_ontology_passes(case: Fit) -> None:
    assert validate(IR.model_validate(case.ir), ONTOLOGY) == Problems([], [])


class OtherTime(NamedTuple):
    grain: Grain
    fixes_the_period: bool


@pytest.mark.parametrize("case", [
    OtherTime(Grain.DAY_OF_WEEK, False), OtherTime(Grain.HOUR, False), OtherTime(Grain.MONTH_OF_YEAR, True),
], ids=lambda case: case.grain.value)
def test_other_time_of_the_order_is_rejected_when_it_fixes_the_period(case: OtherTime) -> None:
    delivered = ONTOLOGY.dimensions["delivered_date"].model_copy(update={"time_grains": [case.grain]})
    ontology = replace(ONTOLOGY, dimensions={**ONTOLOGY.dimensions, "delivered_date": delivered})
    ir = IR.model_validate({"metrics": [{"id": "order_count", **YEAR_CHANGE}], "dimensions": [
        {"id": "purchase_date", "grain": "month"}, {"id": "delivered_date", "grain": case.grain.value},
    ]})
    assert bool(validate(ir, ontology).rejected) == case.fixes_the_period


def test_missing_ids_stop_other_checks() -> None:
    ir = IR.model_validate(matching("no_such_dimension", ">", "x"))
    assert validate(ir, ONTOLOGY) == Problems([("dimension", "no_such_dimension")], [])


def test_parameter_problems_stop_join_check() -> None:
    problems = validate(result_metric("repeat_rate_within", {}), ONTOLOGY)
    assert problems == Problems([], ["repeat_rate_within: 파라미터 days의 값이 없다"])
