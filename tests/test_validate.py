from collections.abc import Callable
from datetime import date
from typing import Literal, NamedTuple

import pytest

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
    Having,
    MetricFilter,
    MetricRef,
    Minus,
    MovingAverage,
    Op,
    OrderScope,
    Per,
    PeriodUnit,
    RunningTotal,
    SegmentFilter,
    Subtrahend,
    TimeRangeFilter,
    ValueAggregate,
)
from text_to_sql.ontology import load_ontology
from text_to_sql.validate import (
    ir_calc_problems,
    ir_order_problems,
    ir_params_problems,
    ir_per_problems,
    ir_value_problems,
)
from text_to_sql.values import Grain, Params

ONTOLOGY = load_ontology()

START: date = ONTOLOGY.reference_dates["analysis_start_date"]["value"]
END: date = ONTOLOGY.reference_dates["observation_end_date"]["value"]
MAX_DAYS = (END - START).days
MIN_DAYS: int = ONTOLOGY.parameters["days"]["min"]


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
    metric = MetricRef(id="product_amount", calc=[RunningTotal(type="running_total", along=along)])
    problems = list(ir_calc_problems(IR(metrics=[metric], dimensions=[case.dimension]), ONTOLOGY))
    if case.accepted:
        assert problems == []
    else:
        assert len(problems) == 1, problems
        assert along in problems[0] and "누적" in problems[0] and "shown" not in problems[0]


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
          Each(id="purchase_date", grain=Grain.DAY, stat="avg")),
    Shown("하루 중앙값", "product_amount", [], "product_amount",
          Each(id="purchase_date", grain=Grain.DAY, stat="median")),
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


def status_in_result(orders: OrderScope, status: DimensionFilter) -> IR:
    return IR(metrics=[MetricRef(id="customer_count", orders=orders, filters=[status])])


def status_in_ir(orders: OrderScope, status: DimensionFilter) -> IR:
    return IR(metrics=[MetricRef(id="customer_count", orders=orders)], filters=[status])


def status_in_minus(orders: OrderScope, status: DimensionFilter) -> IR:
    calc = Minus(type="minus", metric="customer_count", orders=orders, filters=[status])
    return IR(metrics=[MetricRef(id="order_count", orders="all", calc=[calc])])


def status_around_having(orders: OrderScope, status: DimensionFilter) -> IR:
    condition = Having(metric="customer_count", orders=orders, op=Op.GT, value=0)
    return IR(metrics=[ALL_ORDERS], dimensions=[BY_STATE], filters=[status], having=[condition])


def status_in_metric_filter(orders: OrderScope, status: DimensionFilter) -> IR:
    condition = MetricFilter(
        kind="metric", metric="order_count", orders=orders, per="seller", op=Op.GTE, value=1, filters=[status],
    )
    return IR(metrics=[MetricRef(id="customer_count")], filters=[condition])


def status_in_entity_dimension(orders: OrderScope, status: DimensionFilter) -> IR:
    dimension = EntityDimension(metric="order_count", orders=orders, per="seller", filters=[status], name="group")
    return IR(metrics=[MetricRef(id="customer_count")], dimensions=[dimension])


@pytest.mark.parametrize("build", [
    status_in_result, status_in_ir, status_in_minus, status_around_having, status_in_metric_filter,
    status_in_entity_dimension,
])
def test_other_status_filter_needs_all_orders_in_every_place(
    build: Callable[[OrderScope, DimensionFilter], IR]
) -> None:
    problems = list(ir_order_problems(build("delivered", CANCELED), ONTOLOGY))
    assert len(problems) == 1, problems
    assert list(ir_order_problems(build("all", CANCELED), ONTOLOGY)) == []
    assert list(ir_order_problems(build("delivered", DELIVERED), ONTOLOGY)) == []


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
    problems = list(ir_value_problems(average(case.per, case.of), ONTOLOGY))
    if case.rejected is None:
        assert problems == []
    else:
        assert len(problems) == 1, problems
        assert case.rejected in problems[0]


@pytest.mark.parametrize("of", [RECENCY, FIRST_TO_LAST_PURCHASE], ids=["수치", "두 시점"])
def test_customer_values_do_not_release_delivered(of: DimensionRef) -> None:
    problems = list(ir_order_problems(average("customer", of, "all"), ONTOLOGY))
    assert len(problems) == 1, problems
    assert list(ir_order_problems(average("customer", of), ONTOLOGY)) == []


@pytest.mark.parametrize("per", ["order", "order_item", "payment", "review"])
@pytest.mark.parametrize("of", [SCORE, APPROVAL_TO_CARRIER], ids=["수치", "두 시점"])
def test_order_values_release_delivered(of: DimensionRef, per: str) -> None:
    assert list(ir_order_problems(average(per, of, "all"), ONTOLOGY)) == []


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
