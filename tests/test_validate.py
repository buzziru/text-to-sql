from collections.abc import Callable
from datetime import date
from typing import NamedTuple

import pytest

from text_to_sql.ir import (
    IR,
    Calc,
    Change,
    Dimension,
    DimensionRef,
    Divide,
    Each,
    Elapsed,
    EntityDimension,
    Grain,
    Having,
    MetricFilter,
    MetricRef,
    Minus,
    MovingAverage,
    Op,
    Params,
    PeriodUnit,
    RunningTotal,
    SegmentFilter,
    Subtrahend,
    TimeRangeFilter,
)
from text_to_sql.ontology import load_ontology
from text_to_sql.validate import ir_calc_problems, ir_params_problems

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
    Along("수치 차원", DimensionRef(id="seller_revenue_decile"), True),
    Along("구간으로 묶은 수치 차원", DimensionRef(id="recency_days", bins=[100, 500]), True),
    Along("elapsed", DimensionRef(elapsed=MONTHS_SINCE_FIRST, name="months"), True),
    Along("개체의 등급", EntityDimension(metric="order_count", per="customer", ntile=4, name="grade"), True),
    Along("문자열 차원", DimensionRef(id="product_category"), False),
    Along("bins를 붙인 문자열 차원", DimensionRef(id="product_category", bins=[3]), False),
]


@pytest.mark.parametrize("case", ALONG, ids=lambda case: case.label)
def test_running_total_needs_ordered_dimension(case: Along) -> None:
    along = case.dimension.ref
    metric = MetricRef(id="product_revenue", calc=[RunningTotal(type="running_total", along=along)])
    problems = list(ir_calc_problems(IR(metrics=[metric], dimensions=[case.dimension]), ONTOLOGY))
    if case.accepted:
        assert problems == []
    else:
        assert len(problems) == 1, problems
        assert along in problems[0] and "누적" in problems[0] and "shown" not in problems[0]


class Quotient(NamedTuple):
    numerator: str
    denominator: str
    ratio: str | None


RATIOS = [
    Quotient(item["numerator"], item["denominator"], id_)
    for id_, item in ONTOLOGY.metrics.items() if item["aggregation"] == "RATIO"
]


@pytest.mark.parametrize("case", [
    *RATIOS,
    Quotient("product_revenue", "freight_amount", None),
    Quotient("order_item_count", "customer_count", None),
], ids=lambda case: f"{case.numerator}/{case.denominator}")
def test_divide_does_not_rewrite_a_ratio_metric(case: Quotient) -> None:
    metric = MetricRef(id=case.numerator, calc=[Divide(type="divide", metric=case.denominator)])
    problems = list(ir_calc_problems(IR(metrics=[metric]), ONTOLOGY))
    if case.ratio is None:
        assert problems == []
    else:
        assert len(problems) == 1, problems
        assert case.ratio in problems[0]


class Shown(NamedTuple):
    label: str
    metric: str
    calc: list[Calc]
    rejected: str | None
    each: Each | None = None


def minus(metric: str) -> list[Calc]:
    return [Minus(type="minus", metric=metric)]


SHOWN = [
    Shown("SUM", "product_revenue", [], None),
    Shown("COUNT", "order_item_count", [], None),
    Shown("COUNT_DISTINCT", "customer_count", [], None),
    Shown("AVG", "average_review_score", [], "average_review_score"),
    Shown("RATIO", "average_order_value", [], "average_order_value"),
    Shown("MEDIAN", "median_days_to_second_purchase", [], "median_days_to_second_purchase"),
    Shown("SUM에서 SUM을 뺌", "product_revenue", minus("freight_amount"), None),
    Shown("SUM에서 AVG를 뺌", "product_revenue", minus("average_review_score"), "average_review_score"),
    Shown("SUM에서 RATIO를 뺌", "product_revenue", minus("average_order_value"), "average_order_value"),
    Shown("running_total", "product_revenue", [RunningTotal(type="running_total", along="purchase_date")], None),
    Shown("비우는 AVG", "average_review_score", [
        RunningTotal(type="running_total", along="purchase_date"),
    ], None),
    Shown("moving_average", "product_revenue", [
        MovingAverage(type="moving_average", along="purchase_date", n=3),
    ], None),
    Shown("change", "product_revenue", [
        Change(type="change", time_dimension="purchase_date", shift=1, unit=PeriodUnit.MONTH, output="pct_change"),
    ], None),
    Shown("행마다 되풀이되는 값을 뺌", "product_revenue", [
        Minus(type="minus", metric="freight_amount", split_by={"purchase_date": None}),
    ], "product_revenue"),
    Shown("COUNT를 나눔", "order_item_count", [Divide(type="divide", metric="customer_count")], "order_item_count"),
    Shown("하루 평균", "product_revenue", [], "product_revenue",
          Each(id="purchase_date", grain=Grain.DAY, stat="avg")),
    Shown("하루 중앙값", "product_revenue", [], "product_revenue",
          Each(id="purchase_date", grain=Grain.DAY, stat="median")),
    Shown("비우는 running_total에서 AVG를 뺌", "product_revenue", [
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
