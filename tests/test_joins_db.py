from dataclasses import replace

import duckdb
import pytest

from text_to_sql.config import DB_PATH
from text_to_sql.ir import DimensionRef
from text_to_sql.joins import JoinPlan, Rejection, plan_joins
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


def from_clause(plan):
    aliases = {plan.base: "t0"}
    clause = f"{plan.base.table} t0"
    for join in plan.joins:
        left = aliases[join.left]
        right = aliases[join.right] = f"t{len(aliases)}"
        on = " AND ".join(
            f"{left}.{a} = {right}.{b}" for a, b in zip(join.left_columns, join.right_columns, strict=True)
        )
        clause += f" LEFT JOIN {join.right.table} {right} ON {on}"
    return clause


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
