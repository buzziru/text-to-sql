from collections.abc import Callable
from datetime import date
from typing import NamedTuple

import pytest

from text_to_sql.ir import IR, DimensionRef, Having, MetricFilter, MetricRef, Op, Params, SegmentFilter
from text_to_sql.ontology import load_ontology
from text_to_sql.validate import ir_params_problems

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
]


@pytest.mark.parametrize("case", PLACES, ids=lambda case: case.build.__name__)
def test_params_are_checked_in_every_place(case: Place) -> None:
    assert list(ir_params_problems(case.build(case.with_days, {"days": MIN_DAYS}), ONTOLOGY)) == []
    assert list(ir_params_problems(case.build(case.without_params, {}), ONTOLOGY)) == []

    missing = list(ir_params_problems(case.build(case.with_days, {}), ONTOLOGY))
    assert len(missing) == 1, missing
    unexpected = list(ir_params_problems(case.build(case.without_params, {"days": MIN_DAYS}), ONTOLOGY))
    assert len(unexpected) == 1, unexpected
