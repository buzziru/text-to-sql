import re
from pathlib import Path

import duckdb
import pytest
import yaml

from text_to_sql.config import DB_PATH

ONTOLOGY = Path(__file__).resolve().parent.parent / "ontology"
DB_TYPES = {
    "string": ("VARCHAR",),
    "number": ("TINYINT", "INTEGER", "BIGINT", "DECIMAL", "DOUBLE"),
    "timestamp": ("TIMESTAMP",),
}


def load(folder, key=None):
    docs = [
        yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted((ONTOLOGY / folder).glob("*.yaml"))
    ]
    items = [item for doc in docs for item in (doc[key] if key else [doc])]
    ids = [item["id"] for item in items]
    assert len(ids) == len(set(ids)), f"{folder}: 중복 id"
    return dict(zip(ids, items))


CONCEPTS = load("concepts")
RELATIONSHIPS = load("relationships")
METRICS = load("metrics", "metrics")
DIMENSIONS = load("dimensions")
RULES = load("business_rules")
CONSTRAINTS = load("constraints", "constraints")
BASE_METRICS = {k: m for k, m in METRICS.items() if m["aggregation"] != "RATIO"}
RATIO_METRICS = {k: m for k, m in METRICS.items() if m["aggregation"] == "RATIO"}


def each(items):
    return pytest.mark.parametrize("item", items.values(), ids=items.keys())


def attributes(concept):
    return {a["id"] for a in CONCEPTS[concept]["attributes"]}


def as_list(value):
    return value if isinstance(value, list) else [value]


@pytest.fixture(scope="module")
def con():
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


@pytest.fixture(scope="module")
def columns(con):
    rows = con.execute(
        "SELECT table_schema || '.' || table_name, column_name, data_type"
        " FROM information_schema.columns"
    ).fetchall()
    return {(table, column): data_type for table, column, data_type in rows}


def assert_unique(con, table, key):
    key = ", ".join(as_list(key))
    total, distinct = con.execute(
        f"SELECT COUNT(*), COUNT(DISTINCT ({key})) FROM {table}"
    ).fetchone()
    assert total == distinct, f"{table}({key})가 고유하지 않다"


@each(CONCEPTS)
def test_concept(item, columns):
    assert set(as_list(item["identity"]["attribute"])) <= attributes(item["id"])
    for attribute in item["attributes"]:
        source = attribute["source"]
        db_type = columns[source["table"], source["column"]]
        assert db_type.startswith(DB_TYPES[attribute["data_type"]]), attribute["id"]


@each(RELATIONSHIPS)
def test_relationship(item, con, columns):
    assert {item["source"], item["target"]} <= CONCEPTS.keys()
    mapping = item["mapping"]
    if "via" not in mapping:
        for end in ("source", "target"):
            assert (mapping[end]["table"], mapping[end]["column"]) in columns
        one_sides = {
            "one_to_many": ["source"],
            "many_to_one": ["target"],
            "one_to_one": ["source", "target"],
        }[item["type"]]
        if mapping["source"] != mapping["target"]:
            for end in one_sides:
                assert_unique(con, mapping[end]["table"], mapping[end]["column"])
        return
    current = item["source"]
    for step in mapping["via"]:
        relationship = RELATIONSHIPS[step["relationship"]]
        assert relationship["source"] == current
        current = relationship["target"]
    assert current == item["target"]


SCOPE_KEYS = {"order": "order_id", "customer": "customer_unique_id"}


def resolve(condition):
    def date(match):
        return f"DATE '{REFERENCE_DATES[match.group(1)]}'"
    return re.sub(r"\{(\w+)\}", date, condition)


def rule_filter(rule):
    key = SCOPE_KEYS[rule["scope"]["concept"]]
    return f"{key} IN (SELECT {key} FROM {rule['scope']['table']} WHERE {resolve(rule['condition'])})"


def metric_sql(item):
    sql = f"SELECT {item['expression']} FROM {item['source']['table']}"
    rules = [RULES[f["rule"]] for f in item["default_filters"]]
    if rules:
        sql += " WHERE " + " AND ".join(rule_filter(r) for r in rules)
    return sql


@each(BASE_METRICS)
def test_base_metric(item, con, columns):
    source = item["source"]
    for column in as_list(source["column"]):
        assert (source["table"], column) in columns
        assert f"{source['table']}.{column}" in item["expression"]
    grain = item["grain"]
    assert set(as_list(grain["attribute"])) <= attributes(grain["concept"])
    assert_unique(con, source["table"], grain["attribute"])

    assert con.execute(metric_sql(item)).fetchone()[0] > 0


@each(RATIO_METRICS)
def test_ratio_metric(item):
    assert {item["numerator"], item["denominator"]} <= BASE_METRICS.keys()


@each(DIMENSIONS)
def test_dimension(item):
    source = item["source"]
    if "rule" in source:
        assert source["rule"] in RULES
        assert set(item["labels"]) == {True, False}
    else:
        assert source["attribute"] in attributes(source["concept"])
    assert {n["metric"] for n in item.get("result_notes", [])} <= METRICS.keys()
    assert set(item.get("group_with", [])) <= DIMENSIONS.keys()


@each(RULES)
def test_business_rule(item, con):
    assert item["scope"]["concept"] in CONCEPTS
    if "severity" not in item:
        con.execute(f"SELECT COUNT(*) FROM {item['scope']['table']} WHERE {resolve(item['condition'])}")
    if "applies_when" in item:
        assert item["applies_when"]["rule"] in RULES


@each(CONSTRAINTS)
def test_constraint(item):
    names = attributes(item["concept"]) | METRICS.keys()
    assert set(item.get("attributes", [])) <= names
    assert set(item.get("required_relationships", [])) <= RELATIONSHIPS.keys()
    for condition in item.get("conditions", []):
        assert {condition["left"], condition["right"]} <= names
    if "applies_when" in item:
        assert item["applies_when"]["rule"] in RULES


def test_terms_are_unambiguous():
    glossary = yaml.safe_load((ONTOLOGY / "glossary.yaml").read_text(encoding="utf-8"))
    terms = glossary["ambiguous_terms"]
    names = [
        alias
        for item in [*METRICS.values(), *DIMENSIONS.values()]
        for alias in item["aliases"]
    ] + [term["term"] for term in terms]
    assert len(names) == len(set(names))
    options = [option for term in terms for option in term["options"]]
    assert {o["metric"] for o in options if "metric" in o} <= METRICS.keys()


def test_repeat_customer_condition(con):
    repeat, total = con.execute(
        "SELECT COUNT(*) FILTER (WHERE is_repeat), COUNT(*) FROM ("
        f" SELECT {RULES['repeat_customer']['condition']} AS is_repeat"
        " FROM gold.dim_customers)"
    ).fetchone()
    assert 0 < repeat < total


@pytest.mark.parametrize("metric, column", [
    ("product_revenue", "product_amount"),
    ("freight_amount", "freight_amount"),
    ("order_total_amount", "order_total_amount"),
])
def test_item_amounts_match_fact_orders(con, metric, column):
    item_level, order_level = con.execute(
        f"SELECT ({metric_sql(METRICS[metric])}),"
        f" (SELECT SUM({column}) FROM gold.fact_orders)"
    ).fetchone()
    assert item_level == order_level


REFERENCE_DATES = {
    item["id"]: item["value"]
    for item in yaml.safe_load((ONTOLOGY / "ontology.yaml").read_text(encoding="utf-8"))["reference_dates"]
}


def test_rfm_sql_uses_reference_dates():
    sql = (ONTOLOGY.parent / "sql" / "gold" / "03_customer_rfm.sql").read_text(encoding="utf-8")
    assert f"DATE '{REFERENCE_DATES['analysis_start_date']}' AS start_date" in sql
    assert f"DATE '{REFERENCE_DATES['as_of_date']}' AS as_of_date" in sql


def test_observation_end_date_is_last_purchase_date(con):
    last = con.execute("SELECT MAX(order_purchase_timestamp)::DATE FROM gold.fact_orders").fetchone()[0]
    assert REFERENCE_DATES["observation_end_date"] == last


def descriptions(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "description":
                yield " ".join(str(value).split())
            else:
                yield from descriptions(value)
    elif isinstance(node, list):
        for value in node:
            yield from descriptions(value)


DESCRIBED_FILES = [p for p in sorted(ONTOLOGY.rglob("*.yaml")) if p.name != "ontology.yaml"]


@pytest.mark.parametrize("path", DESCRIBED_FILES, ids=[p.stem for p in DESCRIBED_FILES])
def test_descriptions_do_not_copy_canonical_facts(path):
    conditions = [" ".join(rule["condition"].split()) for rule in RULES.values()]
    for text in descriptions(yaml.safe_load(path.read_text(encoding="utf-8"))):
        assert not re.search(r"\d{4}-\d{2}-\d{2}", text), f"날짜는 reference_dates의 id로 가리킨다: {text}"
        assert not any(condition in text for condition in conditions), f"규칙 condition을 다시 적었다: {text}"
