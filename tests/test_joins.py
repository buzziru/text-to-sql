from dataclasses import replace

import pytest

from text_to_sql.ir import DimensionFilter, DimensionRef, Elapsed, MetricFilter, SegmentFilter, TimeRangeFilter
from text_to_sql.joins import VALID_ORDER, JoinPlan, Rejection, base_metrics, plan_joins
from text_to_sql.ontology import load_ontology

ONTOLOGY = load_ontology()
ITEM = "order_contains_order_item"


def dims(*ids):
    return [DimensionRef(id=i) for i in ids]


def equals(dimension, value="x"):
    return DimensionFilter(kind="dimension", dimension=DimensionRef(id=dimension), op="=", value=value)


def category(op, value):
    return DimensionFilter(kind="dimension", dimension=DimensionRef(id="product_category"), op=op, value=value)


def plan(metric, dimensions=(), filters=(), per=None):
    return plan_joins(metric, dims(*dimensions), filters, ONTOLOGY, per)


def relationships(joins):
    return [join.relationship for join in joins if join.relationship]


@pytest.mark.parametrize("metric, dimension, fan_outs", [
    ("payment_amount", "product_category", (ITEM,)),
    ("payment_amount", "seller_revenue_decile", (ITEM,)),
])
def test_additive_metric_is_rejected_on_fan_out(metric, dimension, fan_outs):
    assert plan(metric, [dimension]) == Rejection(metric, {dimension: fan_outs})


def test_count_is_rejected_like_sum():
    metrics = {"payment_count": ONTOLOGY.metrics["payment_amount"] | {"aggregation": "COUNT"}}
    ontology = type(ONTOLOGY)(**vars(ONTOLOGY) | {"metrics": metrics})
    assert isinstance(plan_joins("payment_count", dims("product_category"), [], ontology), Rejection)


@pytest.mark.parametrize("metric, dimension, key", [
    ("product_revenue", "product_category", None),
    ("payment_amount", "customer_state", None),
    ("customer_count", "rfm_segment", None),
    ("order_count", "product_category", ("order_id",)),
    ("average_review_score", "product_category", ("order_id",)),
    ("median_days_to_second_purchase", "purchase_date", ("customer_unique_id",)),
])
def test_distinct_key_only_on_fan_out(metric, dimension, key):
    assert plan(metric, [dimension]).distinct_key == key


def test_fan_out_filter_uses_exists():
    condition = equals("product_category")
    result = plan("payment_amount", filters=[condition])
    (group,) = result.exists_filters
    assert group.filters == [condition]
    assert group.joins[0].relationship == ITEM
    assert group.joins[0].left in {result.base, *(join.right for join in result.joins)}
    assert condition not in result.row_filters
    assert ITEM not in relationships(result.joins)


def test_filter_without_fan_out_applies_to_joined_row():
    condition = equals("customer_state")
    result = plan("payment_amount", filters=[condition])
    assert condition in result.row_filters
    assert not result.exists_filters


@pytest.mark.parametrize("dimension", ["product_category", "seller_revenue_decile"])
def test_filter_shares_row_with_dimension_on_same_fan_out(dimension):
    condition = equals("product_category")
    result = plan("order_count", [dimension], [condition])
    assert condition in result.row_filters
    assert not result.exists_filters
    assert relationships(result.joins).count(ITEM) == 1


def test_filters_on_same_fan_out_share_one_exists():
    conditions = [equals("product_category"), equals("seller_revenue_decile", 1)]
    (group,) = plan("order_count", filters=conditions).exists_filters
    assert group.filters == conditions
    assert relationships(group.joins).count(ITEM) == 1


@pytest.mark.parametrize("metric, negative, positive", [
    ("order_count", category("!=", "x"), category("=", "x")),
    ("order_count", category("not_in", ["x", "y"]), category("in", ["x", "y"])),
    (
        "median_days_to_second_purchase",
        SegmentFilter(kind="segment", rule="late_delivery", negate=True),
        SegmentFilter(kind="segment", rule="late_delivery"),
    ),
])
def test_lone_negative_filter_on_fan_out_means_no_matching_row(metric, negative, positive):
    (group,) = plan(metric, filters=[negative]).exists_filters
    assert group.negated
    assert group.filters[0] == positive
    (group,) = plan(metric, filters=[positive]).exists_filters
    assert not group.negated


def test_negative_filter_applies_to_the_row_shared_with_another_filter():
    conditions = [category("!=", "x"), equals("seller_revenue_decile", 1)]
    (group,) = plan("order_count", filters=conditions).exists_filters
    assert not group.negated
    assert group.filters == conditions


def test_negative_filters_on_same_fan_out_each_exclude_every_row():
    first, second = plan("order_count", filters=[category("!=", "x"), category("!=", "y")]).exists_filters
    assert first.negated and second.negated
    assert first.filters == [category("=", "x")]
    assert second.filters == [category("=", "y")]


def test_negative_filters_beside_a_positive_filter_share_its_row():
    conditions = [category("!=", "x"), category("!=", "y"), equals("seller_revenue_decile", 1)]
    (group,) = plan("order_count", filters=conditions).exists_filters
    assert not group.negated
    assert group.filters == conditions


def test_negative_filter_applies_to_the_row_shared_with_a_dimension():
    condition = category("!=", "x")
    result = plan("order_count", ["product_category"], [condition])
    assert condition in result.row_filters
    assert not result.exists_filters


@pytest.mark.parametrize("dimension", ["purchase_date", "customer_state", "product_category"])
def test_customer_metric_uses_rows_of_valid_orders_only(dimension):
    result = plan("observable_customer_count_30d", [dimension])
    assert result.row_filters.count(VALID_ORDER) == 1
    assert "silver.orders" in {join.right.table for join in result.joins}
    (group,) = plan("observable_customer_count_30d", filters=[equals(dimension)]).exists_filters
    assert VALID_ORDER in group.filters
    assert "silver.orders" in {join.right.table for join in group.joins}


def test_negative_filter_is_placed_on_the_same_row_level_as_filter_or_dimension():
    state, no_x = equals("customer_state", "SP"), category("!=", "x")
    metric = "observable_customer_count_30d"
    (orders,) = plan(metric, filters=[state, no_x]).exists_filters
    assert not orders.negated
    assert orders.filters == [state, VALID_ORDER]
    from_filter = orders.exists_filters
    from_dimension = plan(metric, ["customer_state"], [no_x]).exists_filters
    for (items,) in (from_filter, from_dimension):
        assert items.negated
        assert items.joins[0].relationship == ITEM
        assert items.filters == [category("=", "x")]


def test_lone_negative_filter_covers_every_order_of_the_customer():
    (orders,) = plan("observable_customer_count_30d", filters=[category("!=", "x")]).exists_filters
    assert orders.negated
    assert orders.filters == [VALID_ORDER]
    (items,) = orders.exists_filters
    assert not items.negated
    assert items.filters == [category("=", "x")]


def test_lone_negative_filter_on_customer_metric_looks_at_valid_orders():
    late = SegmentFilter(kind="segment", rule="late_delivery")
    negative = late.model_copy(update={"negate": True})
    (group,) = plan("observable_customer_count_30d", filters=[negative]).exists_filters
    assert group.negated
    assert group.filters == [late, VALID_ORDER]


@pytest.mark.parametrize("metric, dimension", [
    ("observable_customer_count_30d", "rfm_segment"),
    ("customer_count", "customer_state"),
    ("customer_count", "product_category"),
])
def test_valid_order_is_not_added_without_fan_out_to_orders(metric, dimension):
    assert VALID_ORDER not in plan(metric, [dimension]).row_filters


def test_filter_beyond_shared_fan_out_uses_exists_from_joined_row():
    result = plan("median_days_to_second_purchase", ["purchase_date"], [equals("product_category")])
    (group,) = result.exists_filters
    assert "customer_has_order_customer" in relationships(result.joins)
    assert group.joins[0].relationship == ITEM
    assert group.joins[0].left.concept == "order"


def test_elapsed_filter_joins_customer_outside_and_order_inside_exists():
    elapsed = DimensionRef(elapsed=Elapsed(start="first_purchase_date", end="purchase_date", unit="day"))
    condition = DimensionFilter(kind="dimension", dimension=elapsed, op=">=", value=30)
    result = plan("median_days_to_second_purchase", filters=[condition])
    (group,) = result.exists_filters
    assert group.filters == [condition, VALID_ORDER]
    assert group.joins[-1].right.concept == "order"
    assert plan("order_count", filters=[condition]).exists_filters == []


def test_default_filters_and_prerequisite_rules_are_joined():
    late = SegmentFilter(kind="segment", rule="late_delivery")
    result = plan("product_revenue", filters=[late])
    assert [condition.rule for condition in result.row_filters] == ["valid_order", "late_delivery"]
    assert {join.right.table for join in result.joins} == {"silver.orders", "gold.fact_orders"}


def test_per_concept_is_treated_as_a_grouping():
    condition = MetricFilter(kind="metric", metric="order_count", per="seller", op=">=", value=2)
    assert plan("order_count", per="seller").distinct_key == ("order_id",)
    assert plan("payment_amount", per="seller") == Rejection("payment_amount", {"seller": (ITEM,)})
    assert len(plan("order_count", filters=[condition]).exists_filters) == 1


def test_time_range_filter_reaches_dimension_source():
    condition = TimeRangeFilter(kind="time_range", dimension="first_purchase_date", start="2018-01-01")
    result = plan("product_revenue", filters=[condition])
    assert condition in result.row_filters
    assert "gold.dim_customers" in {join.right.table for join in result.joins}


def test_base_metrics_splits_ratio():
    assert base_metrics("freight_per_order", ONTOLOGY) == ["freight_amount", "order_count"]
    assert base_metrics("order_count", ONTOLOGY) == ["order_count"]


@pytest.mark.parametrize("metric", [m for m, item in ONTOLOGY.metrics.items() if item["aggregation"] != "RATIO"])
def test_every_join_starts_from_a_joined_table(metric):
    for dimension in ONTOLOGY.dimensions:
        result = plan(metric, [dimension])
        if isinstance(result, JoinPlan):
            joined = [result.base]
            for join in result.joins:
                assert join.left in joined
                assert join.right not in joined
                joined.append(join.right)


def test_via_relationships_do_not_change_any_plan():
    direct = {k: r for k, r in ONTOLOGY.relationships.items() if "via" not in r["mapping"]}
    assert direct.keys() < ONTOLOGY.relationships.keys()
    ontology = replace(ONTOLOGY, relationships=direct)
    for metric, item in ONTOLOGY.metrics.items():
        if item["aggregation"] == "RATIO":
            continue
        for dimension in ONTOLOGY.dimensions:
            assert plan_joins(metric, dims(dimension), [], ontology) == plan(metric, [dimension])
