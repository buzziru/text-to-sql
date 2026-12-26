from collections.abc import Iterable
from dataclasses import replace
from datetime import date
from typing import NamedTuple

import pytest
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.ir import (
    DimensionFilter,
    DimensionRef,
    Elapsed,
    EntityDimension,
    Filter,
    MetricFilter,
    Per,
    PeriodUnit,
    Scalar,
    SegmentFilter,
    TimeRangeFilter,
)
from text_to_sql.joins import VALID_ORDER, Join, JoinPlan, Rejection, SplitCondition, plan_joins
from text_to_sql.ontology import BaseMetric, DirectMapping
from text_to_sql.values import Aggregation, Op, Params

ITEM = "order_contains_order_item"


PARAMS = {"days": 90}


def dims(*ids: str) -> list[DimensionRef]:
    return [DimensionRef(id=i) for i in ids]


def equals(dimension: str, value: Scalar = "x") -> DimensionFilter:
    return DimensionFilter(kind="dimension", dimension=DimensionRef(id=dimension), op=Op.EQ, value=value)


def category(op: Op, value: Scalar | list[Scalar]) -> DimensionFilter:
    return DimensionFilter(kind="dimension", dimension=DimensionRef(id="product_category"), op=op, value=value)


def plan(
    metric: str, dimensions: Iterable[str] = (), filters: Iterable[Filter] = (), per: Per | None = None
) -> JoinPlan:
    result = plan_joins(metric, dims(*dimensions), filters, ONTOLOGY, per, PARAMS)
    assert isinstance(result, JoinPlan)
    return result


def relationships(joins: list[Join]) -> list[str]:
    return [join.relationship for join in joins if join.relationship]


class FanOut(NamedTuple):
    metric: str
    dimension: str
    fan_outs: tuple[str, ...]


@pytest.mark.parametrize("case", [
    FanOut("payment_amount", "product_category", (ITEM,)),
    FanOut("payment_amount", "seller_longest_streak", (ITEM,)),
])
def test_additive_metric_is_rejected_on_fan_out(case: FanOut) -> None:
    expected = Rejection(case.metric, {case.dimension: case.fan_outs})
    assert plan_joins(case.metric, dims(case.dimension), [], ONTOLOGY) == expected


def test_count_is_rejected_like_sum() -> None:
    counted = ONTOLOGY.metrics["payment_amount"].model_copy(update={"aggregation": Aggregation.COUNT})
    ontology = replace(ONTOLOGY, metrics={"payment_count": counted})
    assert isinstance(plan_joins("payment_count", dims("product_category"), [], ontology), Rejection)


class DistinctKey(NamedTuple):
    metric: str
    dimension: str
    key: tuple[str, ...] | None


@pytest.mark.parametrize("case", [
    DistinctKey("product_amount", "product_category", None),
    DistinctKey("payment_amount", "customer_state", None),
    DistinctKey("customer_count", "rfm_segment", None),
    DistinctKey("order_count", "product_category", ("order_id",)),
    DistinctKey("average_review_score", "product_category", ("order_id",)),
    DistinctKey("median_days_to_second_purchase", "purchase_date", ("customer_unique_id",)),
])
def test_distinct_key_only_on_fan_out(case: DistinctKey) -> None:
    assert plan(case.metric, [case.dimension]).distinct_key == case.key


def test_fan_out_filter_uses_exists() -> None:
    condition = equals("product_category")
    result = plan("payment_amount", filters=[condition])
    (group,) = result.exists_filters
    assert group.filters == [condition]
    assert group.joins[0].relationship == ITEM
    assert group.joins[0].left in {result.base, *(join.right for join in result.joins)}
    assert condition not in result.row_filters
    assert ITEM not in relationships(result.joins)


def test_filter_without_fan_out_applies_to_joined_row() -> None:
    condition = equals("customer_state")
    result = plan("payment_amount", filters=[condition])
    assert condition in result.row_filters
    assert not result.exists_filters


@pytest.mark.parametrize("dimension", ["product_category", "seller_longest_streak"])
def test_filter_shares_row_with_dimension_on_same_fan_out(dimension: str) -> None:
    condition = equals("product_category")
    result = plan("order_count", [dimension], [condition])
    assert condition in result.row_filters
    assert not result.exists_filters
    assert relationships(result.joins).count(ITEM) == 1


def test_filters_on_same_fan_out_share_one_exists() -> None:
    conditions = [equals("product_category"), equals("seller_longest_streak", 1)]
    (group,) = plan("order_count", filters=conditions).exists_filters
    assert group.filters == conditions
    assert relationships(group.joins).count(ITEM) == 1


class NegativeFilter(NamedTuple):
    metric: str
    negative: Filter
    positive: Filter


@pytest.mark.parametrize("case", [
    NegativeFilter("order_count", category(Op.NE, "x"), category(Op.EQ, "x")),
    NegativeFilter("order_count", category(Op.NOT_IN, ["x", "y"]), category(Op.IN, ["x", "y"])),
    NegativeFilter(
        "median_days_to_second_purchase",
        SegmentFilter(kind="segment", rule="late_delivery", negate=True),
        SegmentFilter(kind="segment", rule="late_delivery"),
    ),
])
def test_lone_negative_filter_on_fan_out_means_no_matching_row(case: NegativeFilter) -> None:
    (group,) = plan(case.metric, filters=[case.negative]).exists_filters
    assert group.negated
    assert group.filters[0] == case.positive
    (group,) = plan(case.metric, filters=[case.positive]).exists_filters
    assert not group.negated


def test_negative_filter_applies_to_the_row_shared_with_another_filter() -> None:
    conditions = [category(Op.NE, "x"), equals("seller_longest_streak", 1)]
    (group,) = plan("order_count", filters=conditions).exists_filters
    assert not group.negated
    assert group.filters == conditions


def test_negative_filters_on_same_fan_out_each_exclude_every_row() -> None:
    first, second = plan("order_count", filters=[category(Op.NE, "x"), category(Op.NE, "y")]).exists_filters
    assert first.negated and second.negated
    assert first.filters == [category(Op.EQ, "x")]
    assert second.filters == [category(Op.EQ, "y")]


def test_negative_filters_beside_a_positive_filter_share_its_row() -> None:
    conditions = [category(Op.NE, "x"), category(Op.NE, "y"), equals("seller_longest_streak", 1)]
    (group,) = plan("order_count", filters=conditions).exists_filters
    assert not group.negated
    assert group.filters == conditions


def test_negative_filter_applies_to_the_row_shared_with_a_dimension() -> None:
    condition = category(Op.NE, "x")
    result = plan("order_count", ["product_category"], [condition])
    assert condition in result.row_filters
    assert not result.exists_filters


@pytest.mark.parametrize("dimension", ["purchase_date", "customer_state", "product_category"])
def test_customer_metric_uses_rows_of_valid_orders_only(dimension: str) -> None:
    result = plan("observable_customer_count", [dimension])
    assert result.row_filters.count(VALID_ORDER) == 1
    assert "order" in {join.right.concept for join in result.joins}
    (group,) = plan("observable_customer_count", filters=[equals(dimension)]).exists_filters
    assert VALID_ORDER in group.filters
    assert "order" in {join.right.concept for join in group.joins}


def test_negative_filter_is_placed_on_the_same_row_level_as_filter_or_dimension() -> None:
    state, no_x = equals("customer_state", "SP"), category(Op.NE, "x")
    metric = "observable_customer_count"
    (orders,) = plan(metric, filters=[state, no_x]).exists_filters
    assert not orders.negated
    assert orders.filters == [state, VALID_ORDER]
    from_filter = orders.exists_filters
    from_dimension = plan(metric, ["customer_state"], [no_x]).exists_filters
    for (items,) in (from_filter, from_dimension):
        assert items.negated
        assert items.joins[0].relationship == ITEM
        assert items.filters == [category(Op.EQ, "x")]


def test_lone_negative_filter_covers_every_order_of_the_customer() -> None:
    (orders,) = plan("observable_customer_count", filters=[category(Op.NE, "x")]).exists_filters
    assert orders.negated
    assert orders.filters == [VALID_ORDER]
    (items,) = orders.exists_filters
    assert not items.negated
    assert items.filters == [category(Op.EQ, "x")]


def test_lone_negative_filter_on_customer_metric_looks_at_valid_orders() -> None:
    late = SegmentFilter(kind="segment", rule="late_delivery")
    negative = late.model_copy(update={"negate": True})
    (group,) = plan("observable_customer_count", filters=[negative]).exists_filters
    assert group.negated
    assert group.filters == [late, VALID_ORDER]


def test_valid_order_is_not_added_without_fan_out_to_orders() -> None:
    assert VALID_ORDER not in plan("observable_customer_count", ["rfm_segment"]).row_filters


@pytest.mark.parametrize("dimension", ["customer_state", "product_category"])
def test_default_valid_order_is_applied_once(dimension: str) -> None:
    assert plan("customer_count", [dimension]).row_filters.count(VALID_ORDER) == 1


def test_filter_beyond_shared_fan_out_uses_exists_from_joined_row() -> None:
    result = plan("median_days_to_second_purchase", ["purchase_date"], [equals("product_category")])
    (group,) = result.exists_filters
    assert "customer_has_order_customer" in relationships(result.joins)
    assert group.joins[0].relationship == ITEM
    assert group.joins[0].left.concept == "order"


def test_elapsed_filter_joins_customer_outside_and_order_inside_exists() -> None:
    elapsed = DimensionRef(elapsed=Elapsed(start="first_purchase_date", end="purchase_date", unit=PeriodUnit.DAY))
    condition = DimensionFilter(kind="dimension", dimension=elapsed, op=Op.GTE, value=30)
    result = plan("median_days_to_second_purchase", filters=[condition])
    (group,) = result.exists_filters
    assert group.filters == [condition, VALID_ORDER]
    assert group.joins[-1].right.concept == "order"
    assert plan("order_count", filters=[condition]).exists_filters == []


class DefaultRules(NamedTuple):
    metric: str
    expected: dict[str, Params]


@pytest.mark.parametrize("case", [
    DefaultRules("repeat_customer_count_within", {"observable": {"days": 45}, "repeat_within": {"days": 45}}),
    DefaultRules("payment_amount", {"valid_order": {}}),
])
def test_params_reach_only_default_rules_that_take_them(case: DefaultRules) -> None:
    result = plan_joins(case.metric, [], [], ONTOLOGY, params={"days": 45})
    assert isinstance(result, JoinPlan)
    assert {f.rule: f.params for f in result.row_filters if isinstance(f, SegmentFilter)} == case.expected


def test_default_filters_and_prerequisite_rules_are_joined() -> None:
    late = SegmentFilter(kind="segment", rule="late_delivery")
    result = plan("payment_amount", filters=[late])
    assert result.row_filters == [VALID_ORDER, late]
    assert [join.right.table for join in result.joins] == ["gold.fact_orders"]


def test_repeat_within_judges_only_observable_customers() -> None:
    assert [item.id for item in ONTOLOGY.rule_chain("repeat_within")] == ["repeat_within", "observable"]


def test_per_concept_is_treated_as_a_grouping() -> None:
    condition = MetricFilter(kind="metric", metric="order_count", per="seller", op=Op.GTE, value=2)
    assert plan("order_count", per="seller").distinct_key == ("order_id",)
    assert plan_joins("payment_amount", [], [], ONTOLOGY, "seller") == Rejection("payment_amount", {"seller": (ITEM,)})
    assert len(plan("order_count", filters=[condition]).exists_filters) == 1

    assert plan("order_count", per=["customer", "seller"]).distinct_key == ("order_id",)
    assert plan("order_item_count", per=["order", "product"]).distinct_key is None
    only_product_fans_out = plan_joins("payment_amount", [], [], ONTOLOGY, ["order", "product"])
    assert only_product_fans_out == Rejection("payment_amount", {"product": (ITEM,)})
    both_fan_out = plan_joins("payment_amount", [], [], ONTOLOGY, ["product", "seller"])
    assert both_fan_out == Rejection("payment_amount", {"product": (ITEM,), "seller": (ITEM,)})

    by_order = EntityDimension(metric="seller_count", per="order", name="group")
    by_seller = EntityDimension(metric="order_count", per="seller", name="group")
    payment_by_order = plan_joins("payment_amount", [by_order], [], ONTOLOGY)
    assert isinstance(payment_by_order, JoinPlan)
    assert payment_by_order.distinct_key is None
    assert plan_joins("payment_amount", [by_seller], [], ONTOLOGY) == Rejection("payment_amount", {"group": (ITEM,)})
    orders_by_seller = plan_joins("order_count", [by_seller], [], ONTOLOGY)
    assert isinstance(orders_by_seller, JoinPlan)
    assert orders_by_seller.distinct_key == ("order_id",)

    by_customer_and_seller = EntityDimension(metric="order_count", per=["customer", "seller"], name="group")
    orders_by_pair = plan_joins("order_count", [by_customer_and_seller], [], ONTOLOGY)
    assert isinstance(orders_by_pair, JoinPlan)
    assert orders_by_pair.distinct_key == ("order_id",)
    payment_by_pair = plan_joins("payment_amount", [by_customer_and_seller], [], ONTOLOGY)
    assert payment_by_pair == Rejection("payment_amount", {"group": (ITEM,)})


def test_time_range_filter_reaches_dimension_source() -> None:
    condition = TimeRangeFilter(kind="time_range", dimension="first_purchase_date", start=date(2018, 1, 1))
    result = plan("product_amount", filters=[condition])
    assert condition in result.row_filters
    assert "gold.dim_customers" in {join.right.table for join in result.joins}


class TwoFanOuts(NamedTuple):
    metric: str
    dimensions: list[str]


@pytest.mark.parametrize("case", [
    TwoFanOuts("order_count", []),
    TwoFanOuts("order_count", ["shipping_limit_date"]),
    TwoFanOuts("order_count", ["review_record_score"]),
    TwoFanOuts("order_count", ["review_record_score", "shipping_limit_date"]),
    TwoFanOuts("observable_customer_count", []),
    TwoFanOuts("product_amount", []),
])
def test_condition_across_two_fan_outs_is_rejected(case: TwoFanOuts) -> None:
    review_to_shipping = Elapsed(start="review_created_date", end="shipping_limit_date", unit=PeriodUnit.DAY)
    condition = DimensionFilter(
        kind="dimension", dimension=DimensionRef(elapsed=review_to_shipping), op=Op.GT, value=3
    )
    result = plan_joins(case.metric, dims(*case.dimensions), [condition], ONTOLOGY, params=PARAMS)
    assert result == SplitCondition(case.metric, condition, (ITEM, "order_has_reviews"))


class SameName(NamedTuple):
    per: str
    copied: str


@pytest.mark.parametrize("case", [SameName("product", "customer_state"), SameName("order", "product_category")])
def test_dimension_named_like_per_concept_does_not_hide_fan_out(case: SameName) -> None:
    same_name = ONTOLOGY.dimensions[case.copied].model_copy(update={"id": case.per})
    ontology = replace(ONTOLOGY, dimensions={**ONTOLOGY.dimensions, case.per: same_name})
    assert isinstance(plan_joins("payment_amount", dims(case.per), [], ontology, case.per), Rejection)


def test_base_metrics_splits_ratio() -> None:
    assert [m.id for m in ONTOLOGY.base_metrics("average_order_value")] == ["product_amount", "order_count"]
    assert [m.id for m in ONTOLOGY.base_metrics("order_count")] == ["order_count"]


@pytest.mark.parametrize("metric", [m for m, item in ONTOLOGY.metrics.items() if isinstance(item, BaseMetric)])
def test_every_join_starts_from_a_joined_table(metric: str) -> None:
    for dimension in ONTOLOGY.dimensions:
        result = plan_joins(metric, dims(dimension), [], ONTOLOGY, params=PARAMS)
        if isinstance(result, JoinPlan):
            joined = [result.base]
            for join in result.joins:
                assert join.left in joined
                assert join.right not in joined
                joined.append(join.right)


def test_via_relationships_do_not_change_any_plan() -> None:
    direct = {k: r for k, r in ONTOLOGY.relationships.items() if isinstance(r.mapping, DirectMapping)}
    assert direct.keys() < ONTOLOGY.relationships.keys()
    ontology = replace(ONTOLOGY, relationships=direct)
    for metric, item in ONTOLOGY.metrics.items():
        if not isinstance(item, BaseMetric):
            continue
        for dimension in ONTOLOGY.dimensions:
            refs = dims(dimension)
            expected = plan_joins(metric, refs, [], ONTOLOGY, params=PARAMS)
            assert plan_joins(metric, refs, [], ontology, params=PARAMS) == expected
