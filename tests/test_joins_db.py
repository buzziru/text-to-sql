from dataclasses import replace

import duckdb
import pytest

from text_to_sql.config import DB_PATH
from text_to_sql.ir import DimensionFilter, DimensionRef
from text_to_sql.joins import VALID_ORDER, JoinPlan, Node, Rejection, plan_joins
from text_to_sql.ontology import load_ontology

ONTOLOGY = load_ontology()


@pytest.fixture(scope="module")
def row_count():
    cache = {}
    with duckdb.connect(str(DB_PATH), read_only=True) as con:

        def count(from_clause):
            if from_clause not in cache:
                cache[from_clause] = con.execute(f"SELECT count(*) FROM {from_clause}").fetchone()[0]
            return cache[from_clause]

        yield count


def results(ontology, kind):
    for metric_id, metric in ontology.metrics.items():
        if metric["aggregation"] == "RATIO":
            continue
        for dimension in ontology.dimensions:
            result = plan_joins(metric_id, [DimensionRef(id=dimension)], [], ontology)
            if isinstance(result, kind):
                yield metric_id, dimension, result


def aliased_from(plan):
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


def from_clause(plan):
    return aliased_from(plan)[0]


def fan_out_mismatches(ontology, row_count):
    mismatches = {}
    for metric, dimension, plan in results(ontology, JoinPlan):
        before = row_count(f"{plan.base.table} t0")
        after = row_count(from_clause(plan))
        matches = after == before if plan.distinct_key is None else after > before
        if not matches:
            mismatches[metric, dimension] = {join.relationship for join in plan.joins}
    return mismatches


def test_fan_out_judgment_matches_row_counts(row_count):
    assert fan_out_mismatches(ONTOLOGY, row_count) == {}


def test_rejected_relationships_multiply_rows(row_count):
    rejected = {
        relationship
        for _, _, rejection in results(ONTOLOGY, Rejection)
        for relationships in rejection.fan_outs.values()
        for relationship in relationships
    }
    assert rejected
    for relationship in sorted(rejected):
        item = ONTOLOGY.relationships[relationship]
        source, target = item["mapping"]["source"], item["mapping"]["target"]
        one, many = {"one_to_many": (source, target), "many_to_one": (target, source)}[item["type"]]
        joined = f"{one['table']} o LEFT JOIN {many['table']} m ON o.{one['column']} = m.{many['column']}"
        assert row_count(joined) > row_count(one["table"]), relationship


def test_fan_out_check_finds_wrong_relationship_type(row_count):
    relationship = "order_contains_order_item"
    wrong = {**ONTOLOGY.relationships[relationship], "type": "one_to_one"}
    ontology = replace(ONTOLOGY, relationships={**ONTOLOGY.relationships, relationship: wrong})
    mismatches = fan_out_mismatches(ontology, row_count)
    assert any(relationship in used for used in mismatches.values())


def value_source(dimension, ontology):
    source = ontology.dimensions[dimension]["source"]
    if "rule" in source:
        scope = ontology.rules[source["rule"]]["scope"]
        return Node(scope["concept"], scope["table"]), None
    attributes = ontology.concepts[source["concept"]]["attributes"]
    column = next(a["source"] for a in attributes if a["id"] == source["attribute"])
    return Node(source["concept"], column["table"]), column["column"]


def null_value_probe(metric, dimension, plan, ontology):
    clause, aliases = aliased_from(plan)
    node, column = value_source(dimension, ontology)
    value = f"{aliases[node]}.{column}"
    if column is None:
        key = ontology.concepts[node.concept]["identity"]["attribute"]
        condition = ontology.rules[ontology.dimensions[dimension]["source"]["rule"]]["condition"]
        verdicts = f"(SELECT {key}, ({condition}) AS verdict FROM {node.table})"
        clause += f" LEFT JOIN {verdicts} r ON r.{key} = {aliases[node]}.{key}"
        value = "r.verdict"
    where = f"{value} IS NULL"
    if {"rule": "valid_order"} in ontology.metrics[metric]["default_filters"]:
        rule = ontology.rules["valid_order"]
        delivered = f"SELECT order_id FROM {rule['scope']['table']} WHERE {rule['condition']}"
        where += f" AND t0.order_id IN ({delivered})"
    return f"(SELECT 1 FROM {clause} WHERE {where} LIMIT 1)"


def test_dimensions_with_null_values_have_null_label(row_count):
    first_metric_with_null = {}
    for metric, dimension, plan in results(ONTOLOGY, JoinPlan):
        if dimension not in first_metric_with_null and row_count(null_value_probe(metric, dimension, plan, ONTOLOGY)):
            first_metric_with_null[dimension] = metric
    assert first_metric_with_null
    unlabeled = {d: m for d, m in first_metric_with_null.items() if "null_label" not in ONTOLOGY.dimensions[d]}
    assert unlabeled == {}


def exists_sql(exists, outer, ontology):
    aliases = {exists.joins[0].left: outer[exists.joins[0].left]}
    tables, conditions = [], []
    for join in exists.joins:
        left = aliases[join.left]
        right = aliases[join.right] = f"e{len(aliases)}"
        tables.append(f"{join.right.table} {right}")
        conditions += [
            f"{left}.{a} = {right}.{b}" for a, b in zip(join.left_columns, join.right_columns, strict=True)
        ]
    for item in exists.filters:
        assert item.op == "="
        node, column = value_source(item.dimension.id, ontology)
        conditions.append(f"{aliases[node]}.{column} = '{item.value}'")
    keyword = "NOT EXISTS" if exists.negated else "EXISTS"
    return f"{keyword} (SELECT 1 FROM {', '.join(tables)} WHERE {' AND '.join(conditions)})"


def test_category_filter_and_its_negation_split_all_orders(row_count):
    def orders(op):
        item = DimensionFilter(
            kind="dimension", dimension=DimensionRef(id="product_category"), op=op, value="office_furniture"
        )
        plan = plan_joins("order_count", [], [item], ONTOLOGY)
        assert plan.row_filters == []
        assert plan.exists_filters
        clause, aliases = aliased_from(plan)
        where = " AND ".join(exists_sql(exists, aliases, ONTOLOGY) for exists in plan.exists_filters)
        return row_count(f"(SELECT DISTINCT t0.order_id FROM {clause} WHERE {where})")

    matching = orders("=")
    total = row_count("(SELECT DISTINCT order_id FROM gold.fact_orders)")
    assert 0 < matching < total
    assert matching + orders("!=") == total
    assert matching == row_count(
        "(SELECT DISTINCT o.order_id FROM silver.orders o"
        " JOIN silver.order_items i USING (order_id)"
        " JOIN silver.products p USING (product_id)"
        " JOIN silver.product_category_name_translation_all c USING (product_category_name)"
        " WHERE o.order_status = 'delivered' AND c.product_category_name_english = 'office_furniture')"
    )


def planned_customer_values(plan, dimension, ontology):
    clause, aliases = aliased_from(plan)
    node, column = value_source(dimension, ontology)
    where = ""
    if VALID_ORDER in plan.row_filters:
        rule = ontology.rules[VALID_ORDER.rule]
        order = aliases[Node(rule["scope"]["concept"], rule["scope"]["table"])]
        where = f" WHERE {order}.order_id IN (SELECT order_id FROM {rule['scope']['table']} WHERE {rule['condition']})"
    return f"SELECT t0.customer_unique_id, {aliases[node]}.{column} FROM {clause}{where}"


@pytest.mark.parametrize(
    ("dimension", "expected"),
    [
        ("customer_state", "SELECT customer_unique_id, customer_state FROM gold.fact_orders"),
        (
            "product_category",
            "SELECT f.customer_unique_id, c.product_category_name_english FROM gold.fact_orders f"
            " LEFT JOIN silver.order_items i USING (order_id)"
            " LEFT JOIN silver.products p USING (product_id)"
            " LEFT JOIN silver.product_category_name_translation_all c USING (product_category_name)",
        ),
    ],
)
def test_customer_metric_plan_reaches_only_delivered_order_values(row_count, dimension, expected):
    plan = plan_joins("observable_customer_count_30d", [DimensionRef(id=dimension)], [], ONTOLOGY)
    planned = planned_customer_values(plan, dimension, ONTOLOGY)
    assert row_count(f"({planned} EXCEPT {expected})") == 0
    assert row_count(f"({expected} EXCEPT {planned})") == 0
