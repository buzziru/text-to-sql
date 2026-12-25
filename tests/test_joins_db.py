from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from functools import cache
from itertools import chain
from typing import NamedTuple

import duckdb
import pytest
from rule_sql import LOADED as ONTOLOGY
from rule_sql import REFERENCE_DATES, SAMPLE_PARAMS, resolve

from text_to_sql.config import DB_PATH
from text_to_sql.copies import Copies, gold_copies
from text_to_sql.ir import (
    DimensionFilter,
    DimensionRef,
    Elapsed,
    Filter,
    MetricFilter,
    OrderScope,
    Per,
    PeriodUnit,
    Scalar,
    SegmentFilter,
    ValueAggregate,
    per_concepts,
)
from text_to_sql.joins import (
    VALID_ORDER,
    ExistsFilter,
    Join,
    JoinPlan,
    Node,
    Rejection,
    nearest_column,
    plan_joins,
    releases_orders,
)
from text_to_sql.ontology import AttributeRef, BaseMetric, DirectMapping, Ontology, RatioMetric, RuleRef
from text_to_sql.values import Op

type RowCount = Callable[[str], int]
type Route = tuple[Node, tuple[Join, ...]]



@pytest.fixture(scope="module")
def row_count() -> Iterator[RowCount]:
    cache: dict[str, int] = {}
    with duckdb.connect(str(DB_PATH), read_only=True) as con:

        def count(from_clause: str) -> int:
            if from_clause not in cache:
                cache[from_clause] = con.execute(f"SELECT count(*) FROM {from_clause}").fetchall()[0][0]
            return cache[from_clause]

        yield count


def results[Result: (JoinPlan, Rejection)](
    ontology: Ontology, kind: type[Result], orders: OrderScope = "delivered", only: str | None = None
) -> Iterator[tuple[str, str, Result]]:
    """`only`가 있으면 그 지표의 계획만 낸다."""
    for metric_id, metric in ontology.metrics.items():
        if only not in (None, metric_id):
            continue
        if isinstance(metric, RatioMetric) or (orders == "all" and not releases_orders(metric_id, ontology)):
            continue
        for dimension in ontology.dimensions:
            ref = DimensionRef(id=dimension)
            result = plan_joins(metric_id, [ref], [], ontology, params=SAMPLE_PARAMS, orders=orders)
            if isinstance(result, kind):
                yield metric_id, dimension, result


def aliased_from(plan: JoinPlan) -> tuple[str, dict[Node, str]]:
    aliases = {plan.base: "t0"}
    clause = f"{plan.base.table} t0"
    for join in plan.joins:
        left = aliases[join.left]
        right = aliases[join.right] = f"t{len(aliases)}"
        on = " AND ".join(
            f"{left}.{a} = {right}.{b}" for a, b in zip(join.left_columns, join.right_columns, strict=True)
        )
        clause += f" LEFT JOIN {join.right.table} {right} ON {on}"
    return clause, aliases


def from_clause(plan: JoinPlan) -> str:
    return aliased_from(plan)[0]


def fan_out_mismatches(ontology: Ontology, row_count: RowCount) -> dict[tuple[str, str], set[str | None]]:
    mismatches = {}
    for metric, dimension, plan in results(ontology, JoinPlan):
        before = row_count(f"{plan.base.table} t0")
        after = row_count(from_clause(plan))
        matches = after == before if plan.distinct_key is None else after > before
        if not matches:
            mismatches[metric, dimension] = {join.relationship for join in plan.joins}
    return mismatches


def test_fan_out_judgment_matches_row_counts(row_count: RowCount) -> None:
    assert fan_out_mismatches(ONTOLOGY, row_count) == {}


def test_rejected_relationships_multiply_rows(row_count: RowCount) -> None:
    rejected = {
        relationship
        for _, _, rejection in results(ONTOLOGY, Rejection)
        for relationships in rejection.fan_outs.values()
        for relationship in relationships
    }
    assert rejected
    for relationship in sorted(rejected):
        item = ONTOLOGY.relationships[relationship]
        assert isinstance(item.mapping, DirectMapping)
        source, target = item.mapping.source, item.mapping.target
        one, many = {"one_to_many": (source, target), "many_to_one": (target, source)}[item.type]
        joined = f"{one.table} o LEFT JOIN {many.table} m ON o.{one.column} = m.{many.column}"
        assert row_count(joined) > row_count(one.table), relationship


def test_fan_out_check_finds_wrong_relationship_type(row_count: RowCount) -> None:
    relationship = "order_contains_order_item"
    wrong = ONTOLOGY.relationships[relationship].model_copy(update={"type": "one_to_one"})
    ontology = replace(ONTOLOGY, relationships={**ONTOLOGY.relationships, relationship: wrong})
    mismatches = fan_out_mismatches(ontology, row_count)
    assert any(relationship in used for used in mismatches.values())


def every_plan() -> Iterator[JoinPlan]:
    """지표와 차원값의 집계를 차원 하나로 나눈 계획 모두."""
    for _, _, plan in chain(results(ONTOLOGY, JoinPlan), results(ONTOLOGY, JoinPlan, "all")):
        yield plan
    for of in ONTOLOGY.dimensions:
        per = ONTOLOGY.dimension_concept(of)
        value = ValueAggregate(aggregate="max", of=DimensionRef(id=of), per=per, name="value")
        for dimension in ONTOLOGY.dimensions:
            plan = plan_joins(value, [DimensionRef(id=dimension)], [], ONTOLOGY)
            if isinstance(plan, JoinPlan):
                yield plan


def joins_to(node: Node, plan: JoinPlan) -> tuple[Join, ...]:
    found: list[Join] = []
    while node != plan.base:
        found.append(next(join for join in plan.joins if join.right == node))
        node = found[-1].left
    return tuple(reversed(found))


@cache
def every_route() -> set[Route]:
    return {(plan.base, joins_to(join.right, plan)) for plan in every_plan() for join in plan.joins}


def differing_columns(copies: Copies, routes: set[Route]) -> set[tuple[str, str, str]]:
    """조인해서 읽은 값과 `nearest_column`이 고른 컬럼의 값이 다른 행이 있는 (바탕 테이블, 조인한 테이블, 컬럼)."""
    different = set()
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        for base, joins in routes:
            clause, aliases = aliased_from(JoinPlan(base, list(joins), [], [], None))
            node = joins[-1].right
            columns = [row[0] for row in con.execute(f"DESCRIBE {node.table}").fetchall()]
            nearest = {column: nearest_column(node, column, list(joins), copies) for column in columns}
            moved = {column: found for column, found in nearest.items() if found[0] != node}
            if not moved:
                continue
            counts = con.execute("SELECT " + ", ".join(
                f"count(*) FILTER (WHERE {aliases[node]}.{column} IS DISTINCT FROM {aliases[at]}.{name})"
                for column, (at, name) in moved.items()
            ) + f" FROM {clause}").fetchall()[0]
            different |= {(base.table, node.table, column) for column, n in zip(moved, counts, strict=True) if n}
    return different


def test_columns_read_without_joining_have_the_joined_value() -> None:
    assert differing_columns(gold_copies(), every_route()) == set()


def test_wrong_copy_is_found() -> None:
    wrong = {("gold.fact_order_items", ("gold.fact_orders", "customer_city")): "customer_state"}
    from_items = {(base, joins) for base, joins in every_route() if base.table == "gold.fact_order_items"}
    assert ("gold.fact_order_items", "gold.fact_orders", "customer_city") in differing_columns(
        gold_copies() | wrong, from_items
    )


def absence_mismatches(ontology: Ontology, row_count: RowCount) -> set[str]:
    """`null_label`이 있는지와, 이어진 행이 없는 행이 DB에 있는지가 어긋나는 직접 관계."""
    mismatches = set()
    for id_, item in ontology.relationships.items():
        if isinstance(item.mapping, DirectMapping):
            source, target = item.mapping.source, item.mapping.target
            alone = f"{source.table} s ANTI JOIN {target.table} t ON s.{source.column} = t.{target.column}"
            if (row_count(alone) > 0) != (item.null_label is not None):
                mismatches.add(id_)
    return mismatches


def test_relationship_null_label_matches_missing_rows(row_count: RowCount) -> None:
    assert absence_mismatches(ONTOLOGY, row_count) == set()


class WrongLabel(NamedTuple):
    relationship: str
    null_label: str | None


@pytest.mark.parametrize("case", [
    WrongLabel("order_has_payments", None),
    WrongLabel("order_item_sold_by_seller", "판매자 없음"),
])
def test_null_label_mismatch_is_found(row_count: RowCount, case: WrongLabel) -> None:
    wrong = ONTOLOGY.relationships[case.relationship].model_copy(update={"null_label": case.null_label})
    ontology = replace(ONTOLOGY, relationships={**ONTOLOGY.relationships, case.relationship: wrong})
    assert absence_mismatches(ontology, row_count) == {case.relationship}


def value_source(dimension: str, ontology: Ontology) -> tuple[Node, str | None]:
    source = ontology.dimensions[dimension].source
    if isinstance(source, RuleRef):
        scope = ontology.rules[source.rule].scope
        return Node(scope.concept, scope.table), None
    column = ontology.concepts[source.concept].attribute(source.attribute).source
    return Node(source.concept, column.table), column.column


def null_value_probe(dimension: str, plan: JoinPlan, ontology: Ontology) -> str:
    clause, aliases = aliased_from(plan)
    node, column = value_source(dimension, ontology)
    value = f"{aliases[node]}.{column}"
    source = ontology.dimensions[dimension].source
    if isinstance(source, RuleRef):
        (key,) = ontology.concepts[node.concept].identity_columns
        condition = ontology.rules[source.rule].condition
        verdicts = f"(SELECT {key}, ({condition}) AS verdict FROM {node.table})"
        clause += f" LEFT JOIN {verdicts} r ON r.{key} = {aliases[node]}.{key}"
        value = "r.verdict"
    where = f"{value} IS NULL"
    for join in plan.joins:
        if join.relationship and ontology.relationships[join.relationship].null_label is not None:
            where += f" AND {aliases[join.right]}.{join.right_columns[0]} IS NOT NULL"
    if VALID_ORDER in plan.row_filters:
        where += f" AND {condition_sql(VALID_ORDER, aliases, ontology)}"
    return f"(SELECT 1 FROM {clause} WHERE {where} LIMIT 1)"


def unlabeled_null_dimensions(ontology: Ontology, row_count: RowCount, only: str | None = None) -> dict[str, str]:
    first_metric_with_null = {}
    plans = chain(results(ontology, JoinPlan, only=only), results(ontology, JoinPlan, "all", only))
    for metric, dimension, plan in plans:
        if dimension not in first_metric_with_null and row_count(null_value_probe(dimension, plan, ontology)):
            first_metric_with_null[dimension] = metric
    assert first_metric_with_null
    return {d: m for d, m in first_metric_with_null.items() if ontology.dimensions[d].null_label is None}


def test_dimensions_with_null_values_have_null_label(row_count: RowCount) -> None:
    assert unlabeled_null_dimensions(ONTOLOGY, row_count) == {}


@pytest.mark.parametrize("dimension", ["product_category", "late_delivery_status"])
def test_null_label_check_finds_missing_label(row_count: RowCount, dimension: str) -> None:
    unlabeled = ONTOLOGY.dimensions[dimension].model_copy(update={"null_label": None})
    ontology = replace(ONTOLOGY, dimensions={**ONTOLOGY.dimensions, dimension: unlabeled})
    assert unlabeled_null_dimensions(ontology, row_count).keys() == {dimension}


def test_null_label_check_finds_missing_relationship_label(row_count: RowCount) -> None:
    relationship = "order_contains_order_item"
    unlabeled = ONTOLOGY.relationships[relationship].model_copy(update={"null_label": None})
    ontology = replace(ONTOLOGY, relationships={**ONTOLOGY.relationships, relationship: unlabeled})
    beyond_items = {"order_item", "product", "seller"}
    assert unlabeled_null_dimensions(ontology, row_count, only="order_count").keys() == {
        id_ for id_, item in ONTOLOGY.dimensions.items()
        if isinstance(item.source, AttributeRef) and item.source.concept in beyond_items and item.null_label is None
    }


def literal(value: Scalar) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def entity_keys(per: Per, aliases: dict[Node, str], ontology: Ontology) -> str:
    """`per`의 개체마다 식별자 컬럼을 가장 안쪽에서 조인한 테이블의 것으로 적는다."""
    inner_first = list(reversed(aliases.items()))
    return ", ".join(
        f"{next(alias for node, alias in inner_first if node.concept == concept)}.{column}"
        for concept in per_concepts(per)
        for column in ontology.concepts[concept].identity_columns
    )


def matching_entities(item: MetricFilter, ontology: Ontology) -> str:
    """개수 지표를 `per`의 개체나 조합마다 세어 조건을 만족하는 식별자를 고른다."""
    plan = plan_joins(item.metric, [], item.filters, ontology, item.per)
    assert isinstance(plan, JoinPlan)
    clause, aliases = aliased_from(plan)
    conditions = [condition_sql(inner, aliases, ontology) for inner in plan.row_filters]
    conditions += [exists_sql(exists, aliases, ontology) for exists in plan.exists_filters]
    metric = ontology.metrics[item.metric]
    assert isinstance(metric, BaseMetric)
    counted = ", ".join(f"t0.{column}" for column in metric.grain.attribute)
    keys = entity_keys(item.per, aliases, ontology)
    return (
        f"SELECT {keys} FROM {clause} WHERE {' AND '.join(['TRUE', *conditions])} "
        f"GROUP BY {keys} HAVING COUNT(DISTINCT ({counted})) {item.op} {item.value}"
    )


def condition_sql(item: Filter, aliases: dict[Node, str], ontology: Ontology) -> str:
    if isinstance(item, MetricFilter):
        return f"(({entity_keys(item.per, aliases, ontology)}) IN ({matching_entities(item, ontology)}))"
    if isinstance(item, SegmentFilter):
        assert not item.negate
        rule = ontology.rules[item.rule]
        concept, table = rule.scope.concept, rule.scope.table
        (key,) = ontology.concepts[concept].identity_columns
        alias = aliases[Node(concept, table)]
        return f"(SELECT ({resolve(rule.condition, item.params)}) FROM {table} r WHERE r.{key} = {alias}.{key})"
    assert isinstance(item, DimensionFilter)
    assert item.op in (Op.EQ, Op.IN)
    assert item.dimension.id is not None
    node, column = value_source(item.dimension.id, ontology)
    assert column is not None
    value = f"{aliases[node]}.{column}"
    label = ontology.dimensions[item.dimension.id].null_label
    if label is not None:
        value = f"COALESCE({value}, {literal(label)})"
    assert item.value is not None
    values = item.value if isinstance(item.value, list) else [item.value]
    return f"({value} IN ({', '.join(literal(v) for v in values)}))"


def exists_sql(
    exists: ExistsFilter, outer: dict[Node, str], ontology: Ontology, depth: int = 1, null_matches: bool = False
) -> str:
    null_matches = null_matches or exists.negated
    aliases = dict(outer)
    clause, conditions = "", []
    for number, join in enumerate(exists.joins):
        left = aliases[join.left]
        right = aliases[join.right] = f"{'e' * depth}{number}"
        on = [f"{left}.{a} = {right}.{b}" for a, b in zip(join.left_columns, join.right_columns, strict=True)]
        if number == 0:
            clause = f"{join.right.table} {right}"
            conditions += on
        else:
            clause += f" LEFT JOIN {join.right.table} {right} ON {' AND '.join(on)}"
    verdicts = [condition_sql(item, aliases, ontology) for item in exists.filters]
    verdicts += [exists_sql(inner, aliases, ontology, depth + 1, null_matches) for inner in exists.exists_filters]
    conditions += [f"({verdict}) IS NOT FALSE" for verdict in verdicts] if null_matches else verdicts
    keyword = "NOT EXISTS" if exists.negated else "EXISTS"
    return f"{keyword} (SELECT 1 FROM {clause} WHERE {' AND '.join(conditions)})"


def planned_keys(metric: str, filters: Iterable[Filter], key: str, orders: OrderScope = "delivered") -> str:
    plan = plan_joins(metric, [], filters, ONTOLOGY, params=SAMPLE_PARAMS, orders=orders)
    assert isinstance(plan, JoinPlan)
    assert orders == "all" or plan.exists_filters
    clause, aliases = aliased_from(plan)
    conditions = [condition_sql(item, aliases, ONTOLOGY) for item in plan.row_filters]
    conditions += [exists_sql(exists, aliases, ONTOLOGY) for exists in plan.exists_filters]
    return f"SELECT DISTINCT t0.{key} FROM {clause} WHERE {' AND '.join(['TRUE', *conditions])}"


def planned_orders(*filters: Filter) -> str:
    return planned_keys("order_count", filters, "order_id")


def planned_customers(*filters: Filter) -> str:
    return planned_keys("observable_customer_count", filters, "customer_unique_id")


def where(dimension: str, op: Op, value: Scalar | list[Scalar]) -> DimensionFilter:
    return DimensionFilter(kind="dimension", dimension=DimensionRef(id=dimension), op=op, value=value)


def assert_same_rows(row_count: RowCount, actual: str, expected: str) -> None:
    missing = row_count(f"(({expected}) EXCEPT ({actual}))")
    extra = row_count(f"(({actual}) EXCEPT ({expected}))")
    assert (missing, extra) == (0, 0)


DELIVERED_ORDERS = "SELECT order_id FROM silver.orders WHERE order_status = 'delivered'"
CATEGORIZED_ITEMS = (
    "SELECT i.order_id, c.product_category_name_english AS category FROM silver.order_items i"
    " LEFT JOIN silver.products p USING (product_id)"
    " LEFT JOIN silver.product_category_name_translation_all c USING (product_category_name)"
)
OBSERVABLE_CUSTOMER_ORDERS = (
    "SELECT c.customer_unique_id, c.customer_state, o.* FROM silver.orders o"
    " JOIN silver.customers c USING (customer_id) WHERE o.order_status = 'delivered'"
    " QUALIFY CAST(MIN(o.purchased_at) OVER (PARTITION BY c.customer_unique_id) AS DATE)"
    f" BETWEEN DATE '{REFERENCE_DATES['analysis_start_date']}'"
    f" AND DATE '{REFERENCE_DATES['observation_end_date']}' - {SAMPLE_PARAMS['days']}"
)


def orders_with_item(condition: str) -> str:
    return f"SELECT order_id FROM ({CATEGORIZED_ITEMS}) WHERE {condition}"


def test_category_filter_and_its_negation_split_all_orders(row_count: RowCount) -> None:
    matches, differs = (where("product_category", op, "office_furniture") for op in (Op.EQ, Op.NE))
    for item in (matches, differs):
        plan = plan_joins("order_count", [], [item], ONTOLOGY)
        assert isinstance(plan, JoinPlan)
        assert plan.row_filters == [VALID_ORDER]
    matching, others = planned_orders(matches), planned_orders(differs)
    total = row_count(f"({DELIVERED_ORDERS})")
    assert 0 < row_count(f"({matching})") < total
    assert row_count(f"({matching})") + row_count(f"({others})") == total
    expected = f"{DELIVERED_ORDERS} INTERSECT {orders_with_item("category = 'office_furniture'")}"
    assert_same_rows(row_count, matching, expected)


def test_separate_category_negations_equal_not_in(row_count: RowCount) -> None:
    first, second = "bed_bath_table", "furniture_decor"
    separate = planned_orders(where("product_category", Op.NE, first), where("product_category", Op.NE, second))
    together = planned_orders(where("product_category", Op.NOT_IN, [first, second]))
    expected = f"{DELIVERED_ORDERS} EXCEPT {orders_with_item(f"category IN ('{first}', '{second}')")}"
    for category in (first, second):
        only_one = f"{DELIVERED_ORDERS} EXCEPT {orders_with_item(f"category = '{category}'")}"
        assert 0 < row_count(f"({expected})") < row_count(f"({only_one})")
    assert_same_rows(row_count, separate, expected)
    assert_same_rows(row_count, together, expected)


def test_missing_category_label_splits_all_orders(row_count: RowCount) -> None:
    label = ONTOLOGY.dimensions["product_category"].null_label
    assert label is not None
    without_category = f"{DELIVERED_ORDERS} INTERSECT {orders_with_item('category IS NULL')}"
    others = f"{DELIVERED_ORDERS} EXCEPT {orders_with_item('category IS NULL')}"
    mixed = f"{without_category} INTERSECT {orders_with_item('category IS NOT NULL')}"
    assert row_count(f"({mixed})") > 0
    assert_same_rows(row_count, planned_orders(where("product_category", Op.EQ, label)), without_category)
    assert_same_rows(row_count, planned_orders(where("product_category", Op.NE, label)), others)


def test_lone_category_negation_drops_customers_who_ever_bought_it(row_count: RowCount) -> None:
    bought = orders_with_item("category = 'bed_bath_table'")
    customers = f"SELECT customer_unique_id FROM ({OBSERVABLE_CUSTOMER_ORDERS})"
    expected = f"{customers} EXCEPT {customers} WHERE order_id IN ({bought})"
    with_another_order = f"SELECT DISTINCT customer_unique_id FROM ({customers} WHERE order_id NOT IN ({bought}))"
    assert 0 < row_count(f"({expected})") < row_count(f"({with_another_order})")
    assert_same_rows(row_count, planned_customers(where("product_category", Op.NE, "bed_bath_table")), expected)


def test_category_negation_beside_state_looks_at_orders_in_that_state(row_count: RowCount) -> None:
    bought = orders_with_item("category = 'bed_bath_table'")
    customers = f"SELECT customer_unique_id FROM ({OBSERVABLE_CUSTOMER_ORDERS})"
    in_state = f"{customers} WHERE customer_state = 'SP' AND order_id NOT IN ({bought})"
    expected = f"SELECT DISTINCT customer_unique_id FROM ({in_state})"
    never_bought = f"{expected} EXCEPT {customers} WHERE order_id IN ({bought})"
    assert 0 < row_count(f"({never_bought})") < row_count(f"({expected})")
    in_sp, not_bed = where("customer_state", Op.EQ, "SP"), where("product_category", Op.NE, "bed_bath_table")
    planned = planned_customers(in_sp, not_bed)
    assert_same_rows(row_count, planned, expected)


def test_lone_late_delivery_negation_keeps_customers_with_only_on_time_orders(row_count: RowCount) -> None:
    on_time = "CAST(delivered_at AS DATE) <= CAST(estimated_delivery_date AS DATE)"
    customers = f"SELECT customer_unique_id FROM ({OBSERVABLE_CUSTOMER_ORDERS}) GROUP BY customer_unique_id"
    expected = f"{customers} HAVING COUNT(*) = COUNT(*) FILTER (WHERE {on_time})"
    only_unknown = f"{customers} HAVING COUNT(delivered_at) = 0"
    assert 0 < row_count(f"({expected})") < row_count(f"({customers})")
    assert row_count(f"({only_unknown})") > 0
    planned = planned_customers(SegmentFilter(kind="segment", rule="late_delivery", negate=True))
    assert row_count(f"(({planned}) INTERSECT ({only_unknown}))") == 0
    assert_same_rows(row_count, planned, expected)


def planned_customer_values(plan: JoinPlan, dimension: str, ontology: Ontology) -> str:
    clause, aliases = aliased_from(plan)
    node, column = value_source(dimension, ontology)
    where = ""
    if VALID_ORDER in plan.row_filters:
        rule = ontology.rules[VALID_ORDER.rule]
        order = aliases[Node(rule.scope.concept, rule.scope.table)]
        where = f" WHERE {order}.order_id IN (SELECT order_id FROM {rule.scope.table} WHERE {rule.condition})"
    return f"SELECT t0.customer_unique_id, {aliases[node]}.{column} FROM {clause}{where}"


@pytest.mark.parametrize(
    ("dimension", "expected"),
    [
        (
            "customer_state",
            "SELECT customer_unique_id, customer_state FROM gold.fact_orders WHERE order_status = 'delivered'",
        ),
        (
            "product_category",
            "SELECT f.customer_unique_id, c.product_category_name_english FROM gold.fact_orders f"
            " LEFT JOIN silver.order_items i USING (order_id)"
            " LEFT JOIN silver.products p USING (product_id)"
            " LEFT JOIN silver.product_category_name_translation_all c USING (product_category_name)"
            " WHERE f.order_status = 'delivered'",
        ),
    ],
)
def test_customer_metric_plan_reaches_only_delivered_order_values(
    row_count: RowCount, dimension: str, expected: str
) -> None:
    plan = plan_joins(
        "observable_customer_count", [DimensionRef(id=dimension)], [], ONTOLOGY, params=SAMPLE_PARAMS
    )
    assert isinstance(plan, JoinPlan)
    planned = planned_customer_values(plan, dimension, ONTOLOGY)
    assert row_count(f"({planned} EXCEPT {expected})") == 0
    assert row_count(f"({expected} EXCEPT {planned})") == 0


ORDERS = "SELECT order_id FROM silver.orders"


class ReleasedOrders(NamedTuple):
    filters: list[Filter]
    expected: str


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(ReleasedOrders([], ORDERS), id="조건 없음"),
        pytest.param(
            ReleasedOrders([where("order_status", Op.EQ, "canceled")], f"{ORDERS} WHERE order_status = 'canceled'"),
            id="취소 상태",
        ),
        pytest.param(
            ReleasedOrders(
                [where("product_category", Op.EQ, "office_furniture")],
                f"{ORDERS} INTERSECT {orders_with_item("category = 'office_furniture'")}",
            ),
            id="상품 카테고리",
        ),
    ],
)
def test_released_order_count_covers_orders_of_every_status(row_count: RowCount, case: ReleasedOrders) -> None:
    assert row_count(f"(({case.expected}) EXCEPT ({DELIVERED_ORDERS}))") > 0
    planned = planned_keys("order_count", case.filters, "order_id", orders="all")
    assert_same_rows(row_count, planned, case.expected)


def days_between(start: str, end: str) -> DimensionRef:
    return DimensionRef(elapsed=Elapsed(start=start, end=end, unit=PeriodUnit.DAY))


def planned_order_days(days: DimensionRef, dimensions: list[str], orders: OrderScope) -> str:
    value = ValueAggregate(name="days", aggregate="avg", per="order", of=days, orders=orders)
    split = [DimensionRef(id=dimension) for dimension in dimensions]
    plan = plan_joins(value, split, [], ONTOLOGY, orders=orders)
    assert isinstance(plan, JoinPlan)
    assert plan.exists_filters == []
    assert days.elapsed is not None
    clause, aliases = aliased_from(plan)
    sources = [value_source(d, ONTOLOGY) for d in (*dimensions, days.elapsed.start, days.elapsed.end)]
    *columns, start, end = [f"{aliases[node]}.{column}" for node, column in sources]
    selected = ", ".join(["t0.order_id", *columns, f"CAST({end} AS DATE) - CAST({start} AS DATE)"])
    keyword = "SELECT" if plan.distinct_key is None else "SELECT DISTINCT"
    conditions = [condition_sql(item, aliases, ONTOLOGY) for item in plan.row_filters]
    return f"{keyword} {selected} FROM {clause} WHERE {' AND '.join(['TRUE', *conditions])}"


HANDOVER_DAYS = "date_diff('day', o.approved_at, o.handed_to_carrier_at)"
HANDOVER_DAYS_BY_STATE = (
    f"SELECT o.order_id, c.customer_state, {HANDOVER_DAYS} FROM silver.orders o"
    " JOIN silver.customers c USING (customer_id)"
)
HANDOVER_DAYS_BY_ITEM = (
    f"SELECT o.order_id, i.category, {HANDOVER_DAYS} FROM silver.orders o"
    f" LEFT JOIN ({CATEGORIZED_ITEMS}) i USING (order_id)"
)
HANDOVER_DAYS_BY_CATEGORY = HANDOVER_DAYS_BY_ITEM.replace("SELECT", "SELECT DISTINCT", 1)


def days_since_first_purchase(first_among: str) -> str:
    purchases = "SELECT * FROM silver.orders JOIN silver.customers USING (customer_id)"
    first = (
        f"SELECT customer_unique_id, MIN(purchased_at) AS first_at FROM ({purchases})"
        f" WHERE {first_among} GROUP BY customer_unique_id"
    )
    return (
        f"SELECT p.order_id, date_diff('day', f.first_at, p.purchased_at) FROM ({purchases}) p"
        f" JOIN ({first}) f USING (customer_unique_id) WHERE p.order_status = 'delivered'"
    )


class OrderDays(NamedTuple):
    days: DimensionRef
    dimensions: list[str]
    orders: OrderScope
    expected: str
    mistakes: list[str]


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            OrderDays(
                days_between("approved_date", "carrier_date"),
                ["customer_state"],
                "delivered",
                f"{HANDOVER_DAYS_BY_STATE} WHERE o.order_status = 'delivered'",
                [HANDOVER_DAYS_BY_STATE],
            ),
            id="배송 완료 주문을 고객 주로 나눔",
        ),
        pytest.param(
            OrderDays(
                days_between("approved_date", "carrier_date"),
                ["product_category"],
                "all",
                HANDOVER_DAYS_BY_CATEGORY,
                [HANDOVER_DAYS_BY_ITEM, f"{HANDOVER_DAYS_BY_CATEGORY} WHERE o.order_status = 'delivered'"],
            ),
            id="모든 주문을 상품 카테고리로 나눔",
        ),
        pytest.param(
            OrderDays(
                days_between("first_purchase_date", "purchase_date"),
                [],
                "delivered",
                days_since_first_purchase("order_status = 'delivered'"),
                [days_since_first_purchase("TRUE")],
            ),
            id="첫 구매부터 구매까지",
        ),
    ],
)
def test_value_aggregate_plan_reads_each_order_value_once(row_count: RowCount, case: OrderDays) -> None:
    for mistake in case.mistakes:
        differing = [f"(({a}) EXCEPT ALL ({b}))" for a, b in ((mistake, case.expected), (case.expected, mistake))]
        assert sum(row_count(rows) for rows in differing) > 0
    planned = planned_order_days(case.days, case.dimensions, case.orders)
    assert_same_rows(row_count, planned, case.expected)
    assert row_count(f"({planned})") == row_count(f"({case.expected})")


class RepeatedPair(NamedTuple):
    metric: str
    condition: MetricFilter
    key: str
    dimension: str
    source: str
    expected: str
    looser: list[str]


def repeated(source: str, columns: str, counted: str) -> str:
    return f"SELECT {columns} FROM ({source}) GROUP BY {columns} HAVING COUNT({counted}) >= 2"


DELIVERED_ITEMS = f"SELECT order_id, product_id FROM silver.order_items WHERE order_id IN ({DELIVERED_ORDERS})"
OBSERVABLE_CUSTOMER_ITEMS = (
    f"SELECT o.customer_unique_id, i.seller_id, i.order_id FROM ({OBSERVABLE_CUSTOMER_ORDERS}) o"
    " JOIN silver.order_items i USING (order_id)"
)
REPEATED_PAIRS = [
    pytest.param(
        RepeatedPair(
            metric="order_count",
            condition=MetricFilter(
                kind="metric", metric="order_item_count", per=["order", "product"], op=Op.GTE, value=2
            ),
            key="order_id",
            dimension="product",
            source=DELIVERED_ITEMS,
            expected=repeated(DELIVERED_ITEMS, "order_id, product_id", "*"),
            looser=[repeated(DELIVERED_ITEMS, "order_id", "*")],
        ),
        id="한 주문에서 같은 상품을 2개 이상",
    ),
    pytest.param(
        RepeatedPair(
            metric="observable_customer_count",
            condition=MetricFilter(
                kind="metric", metric="order_count", per=["customer", "seller"], op=Op.GTE, value=2
            ),
            key="customer_unique_id",
            dimension="seller",
            source=OBSERVABLE_CUSTOMER_ITEMS,
            expected=repeated(OBSERVABLE_CUSTOMER_ITEMS, "customer_unique_id, seller_id", "DISTINCT order_id"),
            looser=[
                repeated(OBSERVABLE_CUSTOMER_ITEMS, "customer_unique_id", "DISTINCT order_id"),
                repeated(OBSERVABLE_CUSTOMER_ITEMS, "customer_unique_id, seller_id", "*"),
            ],
        ),
        id="같은 판매자에게 두 번 이상 주문",
    ),
]


@pytest.mark.parametrize("case", REPEATED_PAIRS)
def test_pair_condition_selects_entities_with_a_repeated_pair(row_count: RowCount, case: RepeatedPair) -> None:
    expected = f"SELECT DISTINCT {case.key} FROM ({case.expected})"
    for looser in case.looser:
        assert 0 < row_count(f"({expected})") < row_count(f"(SELECT DISTINCT {case.key} FROM ({looser}))")
    assert_same_rows(row_count, planned_keys(case.metric, [case.condition], case.key), expected)


@pytest.mark.parametrize("case", REPEATED_PAIRS)
def test_pair_condition_beside_its_dimension_keeps_only_repeated_pairs(row_count: RowCount, case: RepeatedPair) -> None:
    pairs = f"SELECT DISTINCT {case.key}, {case.dimension}_id FROM ({case.source})"
    every_pair = f"{pairs} WHERE {case.key} IN (SELECT {case.key} FROM ({case.expected}))"
    assert 0 < row_count(f"({case.expected})") < row_count(f"({every_pair})")

    split = [DimensionRef(id=case.dimension)]
    plan = plan_joins(case.metric, split, [case.condition], ONTOLOGY, params=SAMPLE_PARAMS)
    assert isinstance(plan, JoinPlan)
    clause, aliases = aliased_from(plan)
    node, column = value_source(case.dimension, ONTOLOGY)
    conditions = [condition_sql(item, aliases, ONTOLOGY) for item in plan.row_filters]
    conditions += [exists_sql(exists, aliases, ONTOLOGY) for exists in plan.exists_filters]
    planned = f"SELECT t0.{case.key}, {aliases[node]}.{column} FROM {clause} WHERE {' AND '.join(conditions)}"
    assert_same_rows(row_count, planned, case.expected)
