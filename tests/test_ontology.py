import re
import statistics
from collections import defaultdict
from datetime import datetime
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
    "boolean": ("BOOLEAN",),
}


def load(folder, key=None):
    docs = [
        yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted((ONTOLOGY / folder).glob("*.yaml"))
    ]
    items = [item for doc in docs for item in (doc[key] if key else [doc])]
    ids = [item["id"] for item in items]
    assert len(ids) == len(set(ids)), f"{folder}: 중복 id"
    return dict(zip(ids, items, strict=True))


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
def test_concept(item, con, columns):
    identity = as_list(item["identity"]["attribute"])
    assert set(identity) <= attributes(item["id"])
    for attribute in item["attributes"]:
        source = attribute["source"]
        db_type = columns[source["table"], source["column"]]
        assert db_type.startswith(DB_TYPES[attribute["data_type"]]), attribute["id"]
    sources = {attribute["id"]: attribute["source"] for attribute in item["attributes"]}
    key = [sources[attribute]["column"] for attribute in identity]
    for table in {source["table"] for source in sources.values()}:
        assert_unique(con, table, key)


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
        for end in one_sides:
            assert_unique(con, mapping[end]["table"], mapping[end]["column"])
        return
    current = item["source"]
    steps = [RELATIONSHIPS[step["relationship"]] for step in mapping["via"]]
    for relationship in steps:
        assert relationship["source"] == current
        current = relationship["target"]
    assert current == item["target"]
    assert item["type"] == chained_type([relationship["type"] for relationship in steps])


def chained_type(types):
    sides = [relationship_type.split("_to_") for relationship_type in types]
    return "_to_".join("many" if "many" in [side[end] for side in sides] else "one" for end in (0, 1))


@pytest.mark.parametrize("types, expected", [
    (["one_to_many", "one_to_one"], "one_to_many"),
    (["many_to_one", "one_to_one"], "many_to_one"),
    (["one_to_one", "one_to_one"], "one_to_one"),
    (["many_to_one", "one_to_many"], "many_to_many"),
])
def test_chained_type(types, expected):
    assert chained_type(types) == expected


SCOPE_KEYS = {"order": "order_id", "customer": "customer_unique_id"}


def resolve(condition):
    def date(match):
        return f"DATE '{REFERENCE_DATES[match.group(1)]}'"
    return re.sub(r"\{(\w+)\}", date, condition)


def rule_filter(rule):
    key = SCOPE_KEYS[rule["scope"]["concept"]]
    return f"{key} IN (SELECT {key} FROM {rule['scope']['table']} WHERE {resolve(rule['condition'])})"


def filtered(select, item):
    sql = f"SELECT {select} FROM {item['source']['table']}"
    rules = [RULES[f["rule"]] for f in item["default_filters"]]
    if rules:
        sql += " WHERE " + " AND ".join(rule_filter(r) for r in rules)
    return sql


AGGREGATES = {
    "SUM": "SUM({})", "COUNT": "COUNT({})", "COUNT_DISTINCT": "COUNT(DISTINCT {})",
    "AVG": "AVG({})", "MEDIAN": "MEDIAN({})",
}
OPERATIONS = {"add": "{} + {}", "days_between": "DATE_DIFF('day', CAST({} AS DATE), CAST({} AS DATE))"}


def metric_sql(item):
    source = item["source"]
    columns = [f"{source['table']}.{column}" for column in as_list(source["column"])]
    value = OPERATIONS[source["operation"]].format(*columns) if "operation" in source else columns[0]
    return filtered(AGGREGATES[item["aggregation"]].format(value), item)


@each(BASE_METRICS)
def test_base_metric(item, con, columns):
    source = item["source"]
    for column in as_list(source["column"]):
        assert (source["table"], column) in columns
    assert len(as_list(source["column"])) == (2 if "operation" in source else 1)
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
        boolean = True
    else:
        attribute = next(a for a in CONCEPTS[source["concept"]]["attributes"] if a["id"] == source["attribute"])
        boolean = attribute["data_type"] == "boolean"
    if boolean:
        assert set(item["labels"]) == {True, False}
    else:
        assert "labels" not in item
    assert {n["metric"] for n in item.get("result_notes", [])} <= METRICS.keys()
    assert set(item.get("group_with", [])) <= DIMENSIONS.keys()


@each(RULES)
def test_business_rule(item, con):
    assert item["scope"]["concept"] in CONCEPTS
    matched, total = con.execute(
        f"SELECT COUNT(*) FILTER (WHERE {resolve(item['condition'])}), COUNT(*) FROM {item['scope']['table']}"
    ).fetchone()
    assert 0 < matched < total, f"해당 행이 없거나 모든 행이 해당한다: {matched}/{total}"
    unknown = con.execute(
        f"SELECT COUNT(*) FROM {item['scope']['table']} WHERE ({resolve(item['condition'])}) IS NULL"
    ).fetchone()[0]
    assert (unknown > 0) == ("unknown_when" in item), f"판정이 NULL인 행: {unknown}"
    if "applies_when" in item:
        assert item["applies_when"]["rule"] in RULES


@each(RULES)
def test_business_rule_check_finds_wrong_unknown_when(item, con):
    if "unknown_when" in item:
        wrong = {k: v for k, v in item.items() if k != "unknown_when"}
    else:
        wrong = {**item, "unknown_when": "판정할 수 없음"}
    with pytest.raises(AssertionError, match="판정이 NULL인 행"):
        test_business_rule(wrong, con)


@each(CONSTRAINTS)
def test_constraint(item):
    names = attributes(item["concept"]) | METRICS.keys()
    assert set(item.get("attributes", [])) <= names
    assert set(item.get("required_relationships", [])) <= RELATIONSHIPS.keys()
    for condition in item.get("conditions", []):
        assert condition_problem(condition, names) is None
    if "applies_when" in item:
        assert item["applies_when"]["rule"] in RULES
    assert severity_problem(item) is None


def condition_problem(condition, names):
    if "when" in condition:
        problem = condition_problem(condition["when"], names)
        if problem:
            return f"when: {problem}"
    keys = condition.keys() - {"when", "tolerance"}
    if keys not in ({"left", "operator", "right"}, {"left", "operator", "value"}):
        return f"키는 left, operator와 right나 value 하나다: {sorted(keys)}"
    missing = {condition[key] for key in ("left", "right") if key in condition} - names
    return f"없는 이름: {sorted(missing)}" if missing else None


@pytest.mark.parametrize("condition, valid", [
    ({"left": "a", "operator": "<=", "right": "b"}, True),
    ({"left": "a", "operator": "=", "value": 1, "when": {"left": "b", "operator": ">", "value": 1}}, True),
    ({"left": "a", "operator": "<="}, False),
    ({"operator": "<=", "right": "b"}, False),
    ({"left": "a", "operator": "=", "right": "b", "value": 1}, False),
    ({"left": "a", "operator": "<=", "rihgt": "b"}, False),
    ({"left": "a", "operator": "<=", "right": "x"}, False),
    ({"left": "a", "operator": "=", "value": 1, "when": {"left": "x", "operator": ">", "value": 1}}, False),
])
def test_condition_check_finds_violations(condition, valid):
    assert (condition_problem(condition, {"a", "b"}) is None) is valid


def severity_problem(item):
    if item["severity"] not in ("error", "warning"):
        return "severity는 error나 warning이다"
    if ("check" in item) != (item["severity"] == "error"):
        return "check는 error에만 적고, error에는 꼭 적는다"
    if "check" in item and not (ONTOLOGY.parent / "sql" / "checks" / f"{item['check']}.sql").exists():
        return "check가 가리키는 sql/checks 파일이 없다"
    return None


@pytest.mark.parametrize("item, valid", [
    ({"severity": "error", "check": "purchase_after_approval"}, True),
    ({"severity": "warning"}, True),
    ({"severity": "info"}, False),
    ({"severity": "error"}, False),
    ({"severity": "error", "check": "missing"}, False),
    ({"severity": "warning", "check": "purchase_after_approval"}, False),
])
def test_severity_check_finds_violations(item, valid):
    assert (severity_problem(item) is None) is valid


def alias_text(alias):
    return alias["text"] if isinstance(alias, dict) else alias


def grain_alias_problems(dimensions):
    problems = []
    for item in dimensions:
        for alias in item.get("aliases", []):
            if not isinstance(alias, dict):
                continue
            if set(alias) != {"text", "grain"}:
                problems.append(f"{item['id']}: {alias} 키는 text와 grain이다")
            elif alias["grain"] not in item.get("time_grains", []):
                problems.append(f"{item['id']}: {alias['text']}의 grain {alias['grain']}이 time_grains에 없다")
    return problems


def test_grain_aliases_use_dimension_time_grains():
    assert grain_alias_problems(DIMENSIONS.values()) == []


def test_grain_alias_check_finds_violations():
    timed = {"id": "t", "time_grains": ["day"], "aliases": ["시점", {"text": "일", "grain": "day"}]}
    assert grain_alias_problems([timed]) == []
    assert grain_alias_problems([{**timed, "aliases": [{"text": "월", "grain": "month"}]}]) == [
        "t: 월의 grain month이 time_grains에 없다"]
    assert grain_alias_problems([{"id": "n", "aliases": [{"text": "일", "grain": "day"}]}]) == [
        "n: 일의 grain day이 time_grains에 없다"]
    assert grain_alias_problems([{**timed, "aliases": [{"text": "일"}]}]) == [
        "t: {'text': '일'} 키는 text와 grain이다"]
    assert grain_alias_problems([{**timed, "aliases": [{"text": "일", "grain": "day", "name": "d"}]}]) == [
        "t: {'text': '일', 'grain': 'day', 'name': 'd'} 키는 text와 grain이다"]


def test_terms_are_unambiguous():
    glossary = yaml.safe_load((ONTOLOGY / "glossary.yaml").read_text(encoding="utf-8"))
    terms = glossary["ambiguous_terms"]
    names = [
        alias_text(alias)
        for item in [*METRICS.values(), *DIMENSIONS.values()]
        for alias in item["aliases"]
    ] + [term["term"] for term in terms]
    assert len(names) == len(set(names))
    options = [option for term in terms for option in term["options"]]
    assert {o["metric"] for o in options if "metric" in o} <= METRICS.keys()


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


GOLD_SQL = ONTOLOGY.parent / "sql" / "gold"


GOLD_DATE_ALIASES = {"start_date": "analysis_start_date", "as_of_date": "as_of_date"}
GOLD_FILE_DATE_ALIASES = {
    "03_customer_rfm.sql": {"start_date", "as_of_date"},
    "04_dim_sellers.sql": {"start_date"},
}


def gold_date_problems(files):
    problems = []
    for name, sql in files.items():
        named = re.findall(r"DATE '(\d{4}-\d{2}-\d{2})' AS (\w+)", sql)
        if len(named) != len(re.findall(r"'\d{4}-\d{2}-\d{2}'", sql)):
            problems.append(f"{name}: 날짜 리터럴은 기준일 별칭으로만 쓴다")
        if {alias for _, alias in named} != GOLD_FILE_DATE_ALIASES.get(name, set()):
            problems.append(f"{name}: 기준일 별칭이 기대와 다르다")
        for value, alias in named:
            if value != str(REFERENCE_DATES[GOLD_DATE_ALIASES[alias]]):
                problems.append(f"{name}: {alias}={value}")
    return problems


def test_gold_sql_dates_are_reference_dates():
    files = {path.name: path.read_text(encoding="utf-8") for path in sorted(GOLD_SQL.glob("*.sql"))}
    assert gold_date_problems(files) == []


def test_gold_date_check_finds_violations_per_file():
    start = f"DATE '{REFERENCE_DATES['analysis_start_date']}' AS start_date"
    as_of = f"DATE '{REFERENCE_DATES['as_of_date']}' AS as_of_date"
    assert gold_date_problems({"03_customer_rfm.sql": f"{start}, {as_of}", "04_dim_sellers.sql": start}) == []
    assert gold_date_problems({"03_customer_rfm.sql": f"{start}, {as_of}", "04_dim_sellers.sql": "SELECT 1"}) == [
        "04_dim_sellers.sql: 기준일 별칭이 기대와 다르다"]
    assert gold_date_problems({"04_dim_sellers.sql": "DATE '2000-01-01' AS start_date"}) == [
        "04_dim_sellers.sql: start_date=2000-01-01"]
    assert gold_date_problems({"01_fact_orders.sql": "WHERE d > '2017-01-01'"}) == [
        "01_fact_orders.sql: 날짜 리터럴은 기준일 별칭으로만 쓴다"]


def test_first_order_late_matches_late_delivery_rule(con):
    mismatched = con.execute(
        "SELECT COUNT(*) FROM gold.dim_customers d JOIN ("
        f" SELECT customer_unique_id, {RULES['late_delivery']['condition']} AS late"
        " FROM gold.fact_orders"
        " QUALIFY ROW_NUMBER() OVER (PARTITION BY customer_unique_id"
        " ORDER BY order_purchase_timestamp, order_id) = 1"
        ") f USING (customer_unique_id)"
        " WHERE d.first_order_late IS DISTINCT FROM f.late"
    ).fetchone()[0]
    assert mismatched == 0


def test_observation_end_date_is_last_purchase_date(con):
    last = con.execute("SELECT MAX(order_purchase_timestamp)::DATE FROM gold.fact_orders").fetchone()[0]
    assert REFERENCE_DATES["observation_end_date"] == last


def descriptions(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "description":
                yield str(value)
            else:
                yield from descriptions(value)
    elif isinstance(node, list):
        for value in node:
            yield from descriptions(value)


CONDITIONS = [" ".join(rule["condition"].split()) for rule in RULES.values()]


def copied_facts(doc):
    found = []
    for text in descriptions(doc):
        text = " ".join(text.split())
        found += re.findall(r"\d{4}-\d{2}-\d{2}", text)
        found += [condition for condition in CONDITIONS if condition in text]
    return found


DESCRIBED_FILES = [p for p in sorted(ONTOLOGY.rglob("*.yaml")) if p.name != "ontology.yaml"]


@pytest.mark.parametrize("path", DESCRIBED_FILES, ids=[p.stem for p in DESCRIBED_FILES])
def test_descriptions_do_not_copy_canonical_facts(path):
    assert copied_facts(yaml.safe_load(path.read_text(encoding="utf-8"))) == []


@pytest.mark.parametrize("description, copied", [
    ("분석 시작일 2017-01-01 이후 처음 구매한 고객.", True),
    (f"주문 상태 조건은 {RULES['valid_order']['condition']}이다.", True),
    ("조건: " + RULES["observable_30d"]["condition"].replace(" AND ", "\n    AND "), True),
    ("분석 시작일(analysis_start_date) 이후 처음 구매한 고객.", False),
])
def test_copied_facts_finds_dates_and_conditions(description, copied):
    doc = {"id": "x", "attributes": [{"id": "y", "description": description}]}
    assert bool(copied_facts(doc)) == copied


def metric_value(con, metric_id):
    item = METRICS[metric_id]
    if item["aggregation"] != "RATIO":
        return con.execute(metric_sql(item)).fetchone()[0]
    return metric_value(con, item["numerator"]) / metric_value(con, item["denominator"])


@pytest.fixture(scope="module")
def purchase_timestamps(con):
    rows = con.execute(
        "SELECT c.customer_unique_id, o.order_purchase_timestamp"
        " FROM silver.orders o JOIN silver.customers c USING (customer_id)"
        f" WHERE {RULES['valid_order']['condition']}"
    ).fetchall()
    timestamps = defaultdict(list)
    for customer, timestamp in rows:
        timestamps[customer].append(timestamp)
    return timestamps


def purchase_dates(timestamps):
    return sorted({t.date() for t in timestamps})


@pytest.fixture(scope="module")
def first_two_purchase_dates(purchase_timestamps):
    return [(purchase_dates(ts) + [None])[:2] for ts in purchase_timestamps.values()]


def expected_purchase_attributes(timestamps):
    days = purchase_dates(timestamps)
    later = [t for t in timestamps if t.date() != days[0]]
    return {
        "first_purchase_at": min(timestamps),
        "second_purchase_at": min(later, default=None),
        "last_purchase_at": max(timestamps),
        "purchase_date_count": len(days),
    }


PURCHASE_ATTRIBUTES = ["first_purchase_at", "second_purchase_at", "last_purchase_at", "purchase_date_count"]


def test_purchase_attributes_follow_descriptions():
    day1, day2 = datetime(2018, 1, 1), datetime(2018, 1, 5)
    timestamps = [day1.replace(hour=15), day1.replace(hour=9), day2.replace(hour=20), day2.replace(hour=8)]
    assert expected_purchase_attributes(timestamps) == {
        "first_purchase_at": day1.replace(hour=9),
        "second_purchase_at": day2.replace(hour=8),
        "last_purchase_at": day2.replace(hour=20),
        "purchase_date_count": 2,
    }
    assert expected_purchase_attributes([day1.replace(hour=9), day1.replace(hour=15)])["second_purchase_at"] is None


def test_customer_purchase_attributes_match_silver_orders(con, purchase_timestamps):
    sources = [
        next(a for a in CONCEPTS["customer"]["attributes"] if a["id"] == i)["source"] for i in PURCHASE_ATTRIBUTES
    ]
    (table,) = {s["table"] for s in sources}
    columns = ", ".join(s["column"] for s in sources)
    rows = con.execute(f"SELECT customer_unique_id, {columns} FROM {table}").fetchall()
    customers = {customer for customer, *_ in rows}
    assert len(customers) == len(rows), f"{table}에 고객 행이 중복된다"
    missing = purchase_timestamps.keys() - customers
    extra = customers - purchase_timestamps.keys()
    assert (len(missing), len(extra)) == (0, 0), (
        f"배송 완료 주문이 있는데 행이 없는 고객 {len(missing)}명,"
        f" 배송 완료 주문이 없는데 행이 있는 고객 {len(extra)}명"
    )
    mismatched = []
    for customer, *values in rows:
        expected = expected_purchase_attributes(purchase_timestamps[customer])
        actual = dict(zip(PURCHASE_ATTRIBUTES, values, strict=True))
        if actual != expected:
            mismatched.append((customer, actual, expected))
    assert mismatched[:5] == [], f"{len(mismatched)}명이 다르다"


def repeat_verdict(first, second, days):
    if second is not None and (second - first).days <= days:
        return True
    fully_observed = (REFERENCE_DATES["observation_end_date"] - first).days >= days
    return False if fully_observed else None


CUSTOMER_RULE_EXPECTATIONS = {
    "repeat_customer": lambda first, second, date_count: date_count >= 2,
    **{
        f"repeat_within_{n}d": lambda first, second, date_count, n=n: repeat_verdict(first, second, n)
        for n in (30, 90, 180, 365)
    },
}


@pytest.mark.parametrize("rule_id", CUSTOMER_RULE_EXPECTATIONS)
def test_customer_rule_matches_purchase_dates(con, purchase_timestamps, rule_id):
    rule = RULES[rule_id]
    actual = dict(con.execute(
        f"SELECT customer_unique_id, ({resolve(rule['condition'])}) FROM {rule['scope']['table']}"
    ).fetchall())
    expect = CUSTOMER_RULE_EXPECTATIONS[rule_id]
    expected = {}
    for customer, timestamps in purchase_timestamps.items():
        days = purchase_dates(timestamps)
        expected[customer] = expect(days[0], (days + [None])[1], len(days))
    assert actual.keys() == expected.keys()
    mismatched = [(c, actual[c], expected[c]) for c in expected if actual[c] is not expected[c]]
    assert mismatched[:5] == [], f"{len(mismatched)}명이 다르다"


def test_first_purchase_month_is_month_grain_of_first_purchase_date(con):
    source = DIMENSIONS["first_purchase_date"]["source"]
    column = next(a for a in CONCEPTS[source["concept"]]["attributes"] if a["id"] == source["attribute"])["source"]
    mismatched = con.execute(
        f"SELECT COUNT(*) FROM {column['table']}"
        f" WHERE first_purchase_month IS DISTINCT FROM CAST(DATE_TRUNC('month', {column['column']}) AS DATE)"
    ).fetchone()[0]
    assert mismatched == 0


@pytest.mark.parametrize("days", [30, 90, 180, 365])
def test_repeat_rate_matches_purchase_dates(con, first_two_purchase_dates, days):
    start = REFERENCE_DATES["analysis_start_date"]
    end = REFERENCE_DATES["observation_end_date"]
    observable = [
        (first, second) for first, second in first_two_purchase_dates
        if first >= start and (end - first).days >= days
    ]
    repeated = sum(second is not None and (second - first).days <= days for first, second in observable)
    item = METRICS[f"repeat_rate_{days}d"]
    assert metric_value(con, item["numerator"]) == repeated
    assert metric_value(con, item["denominator"]) == len(observable)
    assert metric_value(con, item["id"]) == repeated / len(observable)


def test_median_days_to_second_purchase_matches_purchase_dates(con, first_two_purchase_dates):
    gaps = [(second - first).days for first, second in first_two_purchase_dates if second is not None]
    assert metric_value(con, "median_days_to_second_purchase") == statistics.median(gaps)


def test_average_delay_days_matches_silver_order_dates(con):
    rows = con.execute(
        "SELECT order_status, order_estimated_delivery_date, order_delivered_customer_date FROM silver.orders"
    ).fetchall()
    delays = [
        (delivered.date() - estimated.date()).days
        for status, estimated, delivered in rows
        if status == "delivered" and delivered is not None
    ]
    assert metric_value(con, "average_delay_days") == pytest.approx(statistics.mean(d for d in delays if d > 0))


def test_rules_and_attributes_have_descriptions():
    items = [*RULES.values()] + [a for c in CONCEPTS.values() for a in c["attributes"]]
    assert [i["id"] for i in items if not i.get("description")] == []


def population(item, key):
    return filtered(f"DISTINCT {key}", item)


@each(RATIO_METRICS)
def test_ratio_numerator_counts_within_denominator(item, con, columns):
    numerator, denominator = METRICS[item["numerator"]], METRICS[item["denominator"]]
    keys = as_list(denominator["grain"]["attribute"])
    if not all((numerator["source"]["table"], key) in columns for key in keys):
        pytest.skip("분자 원천에 분모의 grain 키가 없다")
    key = ", ".join(keys)
    outside = f"SELECT COUNT(*) FROM ({population(numerator, key)} EXCEPT {population(denominator, key)})"
    assert con.execute(outside).fetchone()[0] == 0
