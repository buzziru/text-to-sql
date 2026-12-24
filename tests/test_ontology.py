import re
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
import pytest
import yaml

from text_to_sql.config import DB_PATH
from text_to_sql.ontology import load_ontology
from text_to_sql.values import Params

type Item = dict[str, Any]
type Columns = dict[tuple[str, str], str]
type FirstTwo = tuple[date, date | None]

ONTOLOGY = Path(__file__).resolve().parent.parent / "ontology"
DB_TYPES = {
    "string": ("VARCHAR",),
    "number": ("TINYINT", "INTEGER", "BIGINT", "DECIMAL", "DOUBLE"),
    "timestamp": ("TIMESTAMP",),
    "date": ("DATE",),
    "boolean": ("BOOLEAN",),
}


LOADED = load_ontology()
CONCEPTS = LOADED.concepts
RELATIONSHIPS = LOADED.relationships
METRICS = LOADED.metrics
DIMENSIONS = LOADED.dimensions
RULES = LOADED.rules
BASE_METRICS = {k: m for k, m in METRICS.items() if m["aggregation"] != "RATIO"}
RATIO_METRICS = {k: m for k, m in METRICS.items() if m["aggregation"] == "RATIO"}


def each(items: dict[str, Item]) -> pytest.MarkDecorator:
    return pytest.mark.parametrize("item", items.values(), ids=items.keys())


def as_list(value: str | list[str]) -> list[str]:
    return value if isinstance(value, list) else [value]


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def fetch_row(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[Any, ...]:
    (row,) = con.execute(sql).fetchall()
    return row


@pytest.fixture(scope="module")
def columns(con: duckdb.DuckDBPyConnection) -> Columns:
    rows = con.execute(
        "SELECT table_schema || '.' || table_name, column_name, data_type"
        " FROM information_schema.columns"
    ).fetchall()
    return {(table, column): data_type for table, column, data_type in rows}


def assert_unique(con: duckdb.DuckDBPyConnection, table: str, key: str | list[str]) -> None:
    key = ", ".join(as_list(key))
    total, distinct = fetch_row(
        con,
        f"SELECT COUNT(*), COUNT(DISTINCT ({key})) FROM {table}"
    )
    assert total == distinct, f"{table}({key})가 고유하지 않다"


@each(CONCEPTS)
def test_concept(item: Item, con: duckdb.DuckDBPyConnection, columns: Columns) -> None:
    identity = as_list(item["identity"]["attribute"])
    for attribute in item["attributes"]:
        source = attribute["source"]
        db_type = columns[source["table"], source["column"]]
        assert db_type.startswith(DB_TYPES[attribute["data_type"]]), attribute["id"]
    sources = {attribute["id"]: attribute["source"] for attribute in item["attributes"]}
    key = [sources[attribute]["column"] for attribute in identity]
    for table in {source["table"] for source in sources.values()}:
        assert_unique(con, table, key)


@each({k: r for k, r in RELATIONSHIPS.items() if "via" not in r["mapping"]})
def test_relationship(item: Item, con: duckdb.DuckDBPyConnection, columns: Columns) -> None:
    mapping = item["mapping"]
    for end in ("source", "target"):
        assert (mapping[end]["table"], mapping[end]["column"]) in columns
    one_sides = {
        "one_to_many": ["source"],
        "many_to_one": ["target"],
        "one_to_one": ["source", "target"],
    }[item["type"]]
    for end in one_sides:
        assert_unique(con, mapping[end]["table"], mapping[end]["column"])


SCOPE_KEYS = {"order": "order_id", "customer": "customer_unique_id"}


SAMPLE_PARAMS: Params = {"days": 90}


def resolve(condition: str, params: Params = SAMPLE_PARAMS) -> str:
    def literal(match: re.Match[str]) -> str:
        if match.group(1) in params:
            return str(params[match.group(1)])
        return f"DATE '{REFERENCE_DATES[match.group(1)]}'"
    return re.sub(r"\{(\w+)\}", literal, condition)


def rule_filter(rule: Item, params: Params) -> str:
    key = SCOPE_KEYS[rule["scope"]["concept"]]
    return f"{key} IN (SELECT {key} FROM {rule['scope']['table']} WHERE {resolve(rule['condition'], params)})"


def filtered(select: str, item: Item, params: Params = SAMPLE_PARAMS) -> str:
    sql = f"SELECT {select} FROM {item['source']['table']}"
    rules = [RULES[f["rule"]] for f in item["default_filters"]]
    if rules:
        sql += " WHERE " + " AND ".join(rule_filter(r, params) for r in rules)
    return sql


AGGREGATES = {
    "SUM": "SUM({})", "COUNT": "COUNT({})", "COUNT_DISTINCT": "COUNT(DISTINCT {})",
    "AVG": "AVG({})", "MEDIAN": "MEDIAN({})",
}
OPERATIONS = {
    "add": "{} + {}",
    "days_between": "DATE_DIFF('day', CAST({} AS DATE), CAST({} AS DATE))",
    "hours_between": "DATE_DIFF('second', {}, {}) / 3600",
}


def metric_sql(item: Item, params: Params = SAMPLE_PARAMS) -> str:
    source = item["source"]
    columns = [f"{source['table']}.{column}" for column in as_list(source["column"])]
    value = OPERATIONS[source["operation"]].format(*columns) if "operation" in source else columns[0]
    return filtered(AGGREGATES[item["aggregation"]].format(value), item, params)


@each(BASE_METRICS)
def test_base_metric(item: Item, con: duckdb.DuckDBPyConnection, columns: Columns) -> None:
    source = item["source"]
    for column in as_list(source["column"]):
        assert (source["table"], column) in columns
    assert_unique(con, source["table"], item["grain"]["attribute"])

    assert fetch_row(con, metric_sql(item))[0] > 0


@each(RULES)
def test_business_rule(item: Item, con: duckdb.DuckDBPyConnection) -> None:
    matched, total = fetch_row(
        con,
        f"SELECT COUNT(*) FILTER (WHERE {resolve(item['condition'])}), COUNT(*) FROM {item['scope']['table']}"
    )
    assert 0 < matched < total, f"해당 행이 없거나 모든 행이 해당한다: {matched}/{total}"
    unknown = fetch_row(
        con,
        f"SELECT COUNT(*) FROM {item['scope']['table']} WHERE ({resolve(item['condition'])}) IS NULL"
    )[0]
    assert (unknown > 0) == ("unknown_when" in item), f"판정이 NULL인 행: {unknown}"


@each(RULES)
def test_business_rule_check_finds_wrong_unknown_when(item: Item, con: duckdb.DuckDBPyConnection) -> None:
    if "unknown_when" in item:
        wrong = {k: v for k, v in item.items() if k != "unknown_when"}
    else:
        wrong = {**item, "unknown_when": "판정할 수 없음"}
    with pytest.raises(AssertionError, match="판정이 NULL인 행"):
        test_business_rule(wrong, con)


@pytest.mark.parametrize("metric, column", [
    ("product_amount", "product_amount"),
    ("freight_amount", "freight_amount"),
    ("order_total_amount", "order_total_amount"),
])
def test_item_amounts_match_fact_orders(con: duckdb.DuckDBPyConnection, metric: str, column: str) -> None:
    item_level, order_level = fetch_row(
        con,
        f"SELECT ({metric_sql(METRICS[metric])}),"
        f" (SELECT SUM({column}) FROM gold.fact_orders WHERE {RULES['valid_order']['condition']})"
    )
    assert item_level == order_level


REFERENCE_DATES = {id_: item["value"] for id_, item in LOADED.reference_dates.items()}
GOLD_SQL = ONTOLOGY.parent / "sql" / "gold"


GOLD_DATE_ALIASES = {"start_date": "analysis_start_date", "as_of_date": "as_of_date"}
GOLD_FILE_DATE_ALIASES = {
    "05_customer_rfm.sql": {"start_date", "as_of_date"},
    "06_dim_sellers.sql": {"start_date"},
}


def gold_date_problems(files: dict[str, str]) -> list[str]:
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


def test_gold_sql_dates_are_reference_dates() -> None:
    files = {path.name: path.read_text(encoding="utf-8") for path in sorted(GOLD_SQL.glob("*.sql"))}
    assert gold_date_problems(files) == []


def test_gold_date_check_finds_violations_per_file() -> None:
    start = f"DATE '{REFERENCE_DATES['analysis_start_date']}' AS start_date"
    as_of = f"DATE '{REFERENCE_DATES['as_of_date']}' AS as_of_date"
    assert gold_date_problems({"05_customer_rfm.sql": f"{start}, {as_of}", "06_dim_sellers.sql": start}) == []
    assert gold_date_problems({"05_customer_rfm.sql": f"{start}, {as_of}", "06_dim_sellers.sql": "SELECT 1"}) == [
        "06_dim_sellers.sql: 기준일 별칭이 기대와 다르다"]
    assert gold_date_problems({"06_dim_sellers.sql": "DATE '2000-01-01' AS start_date"}) == [
        "06_dim_sellers.sql: start_date=2000-01-01"]
    assert gold_date_problems({"03_fact_orders.sql": "WHERE d > '2017-01-01'"}) == [
        "03_fact_orders.sql: 날짜 리터럴은 기준일 별칭으로만 쓴다"]


def test_metrics_on_all_orders_count_valid_orders_by_default(columns: Columns) -> None:
    missing = [
        id_ for id_, item in METRICS.items()
        if item["aggregation"] != "RATIO"
        and not (
            item["default_filters"]
            if item["source"]["table"] == "gold.dim_customers"
            else {"rule": "valid_order"} in item["default_filters"]
            or (item["source"]["table"], "order_id") not in columns
        )
    ]
    assert missing == []


def test_facts_keep_every_order_and_item(con: duckdb.DuckDBPyConnection) -> None:
    for fact, source, key in (
        ("gold.fact_orders", "silver.orders", "order_id"),
        ("gold.fact_order_items", "silver.order_items", "order_id, order_item_id"),
    ):
        assert con.execute(f"SELECT {key} FROM {source} EXCEPT ALL SELECT {key} FROM {fact}").fetchall() == []
        assert con.execute(f"SELECT {key} FROM {fact} EXCEPT ALL SELECT {key} FROM {source}").fetchall() == []
        assert con.execute(
            f"SELECT COUNT(*) FROM {fact} f JOIN silver.orders o USING (order_id)"
            " WHERE f.order_status IS DISTINCT FROM o.order_status"
        ).fetchall() == [(0,)]


type FirstOrder = tuple[bool | None, float | None]


def test_first_order_attributes_match_silver_orders(con: duckdb.DuckDBPyConnection) -> None:
    scores: dict[str, list[int]] = defaultdict(list)
    for order, score in con.execute("SELECT order_id, review_score FROM silver.order_reviews").fetchall():
        scores[order].append(score)
    delivered: dict[str, dict[tuple[datetime, str], FirstOrder]] = defaultdict(dict)
    customers: set[str] = set()
    for customer, order, purchased_at, valid, late in con.execute(
        "SELECT c.customer_unique_id, o.order_id, o.purchased_at,"
        f" {RULES['valid_order']['condition']}, {RULES['late_delivery']['condition']}"
        " FROM silver.orders o JOIN silver.customers c USING (customer_id)"
    ).fetchall():
        customers.add(customer)
        if valid:
            score = sum(scores[order]) / len(scores[order]) if scores[order] else None
            delivered[customer][purchased_at, order] = (late, score)
    expected: dict[str, FirstOrder] = dict.fromkeys(customers, (None, None))
    for customer, orders in delivered.items():
        expected[customer] = orders[min(orders)]
    actual: dict[str, FirstOrder] = {
        customer: (late, score)
        for customer, late, score in con.execute(
            "SELECT customer_unique_id, first_order_late, first_order_review_score FROM gold.dim_customers"
        ).fetchall()
    }
    assert actual.keys() == expected.keys()
    mismatched = [(c, actual[c], expected[c]) for c in expected if actual[c] != expected[c]]
    assert mismatched[:5] == [], f"{len(mismatched)}명이 다르다"


def test_observation_end_date_is_last_purchase_date(con: duckdb.DuckDBPyConnection) -> None:
    last = fetch_row(
        con,
        "SELECT MAX(purchased_at)::DATE FROM gold.fact_orders"
        f" WHERE {RULES['valid_order']['condition']}"
    )[0]
    assert REFERENCE_DATES["observation_end_date"] == last


def descriptions(node: object) -> Iterator[str]:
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


def copied_facts(doc: object) -> list[str]:
    found = []
    for text in descriptions(doc):
        text = " ".join(text.split())
        found += re.findall(r"\d{4}-\d{2}-\d{2}", text)
        found += [condition for condition in CONDITIONS if condition in text]
    return found


DESCRIBED_FILES = [p for p in sorted(ONTOLOGY.rglob("*.yaml")) if p.name != "ontology.yaml"]


@pytest.mark.parametrize("path", DESCRIBED_FILES, ids=[p.stem for p in DESCRIBED_FILES])
def test_descriptions_do_not_copy_canonical_facts(path: Path) -> None:
    assert copied_facts(yaml.safe_load(path.read_text(encoding="utf-8"))) == []


class Description(NamedTuple):
    description: str
    copied: bool


@pytest.mark.parametrize("case", [
    Description("분석 시작일 2017-01-01 이후 처음 구매한 고객.", True),
    Description(f"주문 상태 조건은 {RULES['valid_order']['condition']}이다.", True),
    Description("조건: " + RULES["observable"]["condition"].replace(" AND ", "\n    AND "), True),
    Description("분석 시작일(analysis_start_date) 이후 처음 구매한 고객.", False),
])
def test_copied_facts_finds_dates_and_conditions(case: Description) -> None:
    doc = {"id": "x", "attributes": [{"id": "y", "description": case.description}]}
    assert bool(copied_facts(doc)) == case.copied


def metric_value(con: duckdb.DuckDBPyConnection, metric_id: str, params: Params = SAMPLE_PARAMS) -> float:
    item = METRICS[metric_id]
    if item["aggregation"] != "RATIO":
        return fetch_row(con, metric_sql(item, params))[0]
    return metric_value(con, item["numerator"], params) / metric_value(con, item["denominator"], params)


@pytest.fixture(scope="module")
def purchase_timestamps(con: duckdb.DuckDBPyConnection) -> dict[str, list[datetime]]:
    rows = con.execute(
        f"SELECT c.customer_unique_id, o.purchased_at, {RULES['valid_order']['condition']}"
        " FROM silver.orders o JOIN silver.customers c USING (customer_id)"
    ).fetchall()
    timestamps: dict[str, list[datetime]] = {customer: [] for customer, *_ in rows}
    for customer, timestamp, valid in rows:
        if valid:
            timestamps[customer].append(timestamp)
    return timestamps


def purchase_dates(timestamps: list[datetime]) -> list[date]:
    return sorted({t.date() for t in timestamps})


@pytest.fixture(scope="module")
def first_two_purchase_dates(purchase_timestamps: dict[str, list[datetime]]) -> list[FirstTwo]:
    dates = [purchase_dates(ts) for ts in purchase_timestamps.values() if ts]
    return [(days[0], days[1] if len(days) > 1 else None) for days in dates]


def expected_purchase_attributes(timestamps: list[datetime]) -> Item:
    days = purchase_dates(timestamps)
    later = [t for t in timestamps if t.date() != days[0]]
    return {
        "first_purchase_at": min(timestamps, default=None),
        "second_purchase_at": min(later, default=None),
        "last_purchase_at": max(timestamps, default=None),
        "purchase_date_count": len(days),
    }


PURCHASE_ATTRIBUTES = ["first_purchase_at", "second_purchase_at", "last_purchase_at", "purchase_date_count"]


def test_purchase_attributes_follow_descriptions() -> None:
    day1, day2 = datetime(2018, 1, 1), datetime(2018, 1, 5)
    timestamps = [day1.replace(hour=15), day1.replace(hour=9), day2.replace(hour=20), day2.replace(hour=8)]
    assert expected_purchase_attributes(timestamps) == {
        "first_purchase_at": day1.replace(hour=9),
        "second_purchase_at": day2.replace(hour=8),
        "last_purchase_at": day2.replace(hour=20),
        "purchase_date_count": 2,
    }
    assert expected_purchase_attributes([day1.replace(hour=9), day1.replace(hour=15)])["second_purchase_at"] is None
    assert expected_purchase_attributes([]) == {
        "first_purchase_at": None,
        "second_purchase_at": None,
        "last_purchase_at": None,
        "purchase_date_count": 0,
    }


def test_customer_purchase_attributes_match_silver_orders(
    con: duckdb.DuckDBPyConnection, purchase_timestamps: dict[str, list[datetime]]
) -> None:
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
        f"주문이 있는데 행이 없는 고객 {len(missing)}명, 주문이 없는데 행이 있는 고객 {len(extra)}명"
    )
    mismatched = []
    for customer, *values in rows:
        expected = expected_purchase_attributes(purchase_timestamps[customer])
        actual = dict(zip(PURCHASE_ATTRIBUTES, values, strict=True))
        if actual != expected:
            mismatched.append((customer, actual, expected))
    assert mismatched[:5] == [], f"{len(mismatched)}명이 다르다"


def repeat_verdict(first: date, second: date | None, days: int) -> bool | None:
    if second is not None and (second - first).days <= days:
        return True
    fully_observed = (REFERENCE_DATES["observation_end_date"] - first).days >= days
    return False if fully_observed else None


class CustomerRule(NamedTuple):
    rule: str
    days: int


CUSTOMER_RULE_CASES = [
    CustomerRule("repeat_customer", 0),
    *(CustomerRule("repeat_within", days) for days in (30, 45, 90, 180, 365)),
]


@pytest.mark.parametrize("case", CUSTOMER_RULE_CASES)
def test_customer_rule_matches_purchase_dates(
    con: duckdb.DuckDBPyConnection, purchase_timestamps: dict[str, list[datetime]], case: CustomerRule
) -> None:
    rule = RULES[case.rule]
    actual = dict(con.execute(
        f"SELECT customer_unique_id, ({resolve(rule['condition'], {'days': case.days})}) FROM {rule['scope']['table']}"
    ).fetchall())
    expected: dict[str, bool | None] = {}
    for customer, timestamps in purchase_timestamps.items():
        dates = purchase_dates(timestamps)
        second = dates[1] if len(dates) > 1 else None
        if not dates:
            expected[customer] = None
        elif case.rule == "repeat_customer":
            expected[customer] = second is not None
        else:
            expected[customer] = repeat_verdict(dates[0], second, case.days)
    assert actual.keys() == expected.keys()
    mismatched = [(c, actual[c], expected[c]) for c in expected if actual[c] is not expected[c]]
    assert mismatched[:5] == [], f"{len(mismatched)}명이 다르다"


@pytest.mark.parametrize("days", [30, 45, 90, 180, 365])
def test_repeat_rate_matches_purchase_dates(
    con: duckdb.DuckDBPyConnection, first_two_purchase_dates: list[FirstTwo], days: int
) -> None:
    start = REFERENCE_DATES["analysis_start_date"]
    end = REFERENCE_DATES["observation_end_date"]
    observable = [
        (first, second) for first, second in first_two_purchase_dates
        if first >= start and (end - first).days >= days
    ]
    repeated = sum(second is not None and (second - first).days <= days for first, second in observable)
    item, params = METRICS["repeat_rate_within"], {"days": days}
    assert metric_value(con, item["numerator"], params) == repeated
    assert metric_value(con, item["denominator"], params) == len(observable)
    assert metric_value(con, item["id"], params) == repeated / len(observable)


def test_median_days_to_second_purchase_matches_purchase_dates(
    con: duckdb.DuckDBPyConnection, first_two_purchase_dates: list[FirstTwo]
) -> None:
    gaps = [(second - first).days for first, second in first_two_purchase_dates if second is not None]
    assert metric_value(con, "median_days_to_second_purchase") == statistics.median(gaps)


def test_average_delay_days_matches_silver_order_dates(con: duckdb.DuckDBPyConnection) -> None:
    rows = con.execute(
        "SELECT order_status, estimated_delivery_date, delivered_at FROM silver.orders"
    ).fetchall()
    delays = [
        (delivered.date() - estimated).days
        for status, estimated, delivered in rows
        if status == "delivered" and delivered is not None
    ]
    assert metric_value(con, "average_delay_days") == pytest.approx(statistics.mean(d for d in delays if d > 0))


def test_average_delivery_days_matches_silver_order_dates(con: duckdb.DuckDBPyConnection) -> None:
    rows = con.execute(
        "SELECT order_status, purchased_at, delivered_at FROM silver.orders"
    ).fetchall()
    days = [
        (delivered.date() - purchased.date()).days
        for status, purchased, delivered in rows
        if status == "delivered" and delivered is not None
    ]
    assert metric_value(con, "average_delivery_days") == pytest.approx(statistics.mean(days))


class ReviewRecord(NamedTuple):
    review: str
    created: date
    answered: datetime
    status: str


def answer_hours(record: ReviewRecord) -> float:
    return (record.answered - datetime.combine(record.created, time.min)).total_seconds() / 3600


def test_review_and_product_metrics_match_silver_rows(con: duckdb.DuckDBPyConnection) -> None:
    records = [ReviewRecord(*row) for row in con.execute(
        "SELECT r.review_id, r.review_created_date, r.review_answered_at, o.order_status"
        " FROM silver.order_reviews r JOIN silver.orders o USING (order_id)"
    ).fetchall()]
    delivered = [record for record in records if record.status == "delivered"]
    products = [product for product, in con.execute("SELECT product_id FROM silver.products").fetchall()]
    expected = {
        "review_count": len({record.review for record in delivered}),
        "average_answer_hours": statistics.mean(map(answer_hours, delivered)),
        "product_count": len(set(products)),
    }
    assert {metric: metric_value(con, metric) for metric in expected} == pytest.approx(expected)


class SoldItem(NamedTuple):
    customer: str
    seller: str
    status: str
    purchased_at: datetime
    price: Decimal


@pytest.fixture(scope="module")
def sold_items(con: duckdb.DuckDBPyConnection) -> list[SoldItem]:
    rows = con.execute(
        "SELECT c.customer_unique_id, i.seller_id, o.order_status, o.purchased_at, i.price"
        " FROM silver.order_items i JOIN silver.orders o USING (order_id) JOIN silver.customers c USING (customer_id)"
    ).fetchall()
    return [SoldItem(*row) for row in rows]


def on_or_after_start(item: SoldItem) -> bool:
    return item.purchased_at.date() >= REFERENCE_DATES["analysis_start_date"]


def delivered_only(items: list[SoldItem]) -> list[SoldItem]:
    return [item for item in items if item.status == "delivered"]


def spend_per_purchase_date(items: list[SoldItem]) -> dict[str, float]:
    total: dict[str, Decimal] = defaultdict(Decimal)
    days: dict[str, set[date]] = defaultdict(set)
    for item in items:
        total[item.customer] += item.price
        days[item.customer].add(item.purchased_at.date())
    earlier = {item.customer for item in items if not on_or_after_start(item)}
    return {c: float(amount) / len(days[c]) for c, amount in total.items() if c not in earlier}


def longest_streaks(items: list[SoldItem]) -> dict[str, float]:
    months: dict[str, set[int]] = defaultdict(set)
    for item in filter(on_or_after_start, items):
        months[item.seller].add(item.purchased_at.year * 12 + item.purchased_at.month)
    longest: dict[str, float] = {}
    for seller, sold in months.items():
        best = run = 0
        for month in range(min(sold), max(sold) + 1):
            run = run + 1 if month in sold else 0
            best = max(best, run)
        longest[seller] = best
    return longest


class DeliveredAttribute(NamedTuple):
    concept: str
    attribute: str
    key: str
    expected: Callable[[list[SoldItem]], dict[str, float]]


DELIVERED_ATTRIBUTES = [
    DeliveredAttribute("customer", "rfm_monetary", "customer_unique_id", spend_per_purchase_date),
    DeliveredAttribute("seller", "longest_streak_month_count", "seller_id", longest_streaks),
]


def differing(actual: dict[str, float], expected: dict[str, float]) -> list[str]:
    return [key for key in actual.keys() & expected.keys() if abs(actual[key] - expected[key]) > 1e-6]


@pytest.mark.parametrize("case", DELIVERED_ATTRIBUTES, ids=lambda case: case.attribute)
def test_gold_attribute_counts_only_delivered_orders(
    con: duckdb.DuckDBPyConnection, sold_items: list[SoldItem], case: DeliveredAttribute
) -> None:
    source = next(a for a in CONCEPTS[case.concept]["attributes"] if a["id"] == case.attribute)["source"]
    rows = con.execute(f"SELECT {case.key}, {source['column']} FROM {source['table']}").fetchall()
    actual = {key: float(value) for key, value in rows if value is not None}
    expected = case.expected(delivered_only(sold_items))
    missing, extra = expected.keys() - actual.keys(), actual.keys() - expected.keys()
    assert (len(missing), len(extra)) == (0, 0), f"값이 없는 {len(missing)}개, 값이 남는 {len(extra)}개"
    wrong = differing(actual, expected)
    assert [(key, actual[key], expected[key]) for key in wrong[:5]] == [], f"{len(wrong)}개가 다르다"
    assert differing(case.expected(sold_items), expected) != [], "모든 상태로 구해도 값이 같아 조건을 가리지 못한다"


def population(item: Item, key: str | list[str]) -> str:
    return filtered(f"DISTINCT {key}", item)


@each(RATIO_METRICS)
def test_ratio_numerator_counts_within_denominator(
    item: Item, con: duckdb.DuckDBPyConnection, columns: Columns
) -> None:
    numerator, denominator = METRICS[item["numerator"]], METRICS[item["denominator"]]
    keys = as_list(denominator["grain"]["attribute"])
    if not all((numerator["source"]["table"], key) in columns for key in keys):
        pytest.skip("분자 원천에 분모의 grain 키가 없다")
    key = ", ".join(keys)
    outside = f"SELECT COUNT(*) FROM ({population(numerator, key)} EXCEPT {population(denominator, key)})"
    assert fetch_row(con, outside)[0] == 0
