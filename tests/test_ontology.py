import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
import pytest
import yaml
from rule_sql import LOADED, REFERENCE_DATES, SAMPLE_PARAMS, resolve
from silver_purchases import purchase_dates, valid_purchases

from text_to_sql.config import DB_PATH
from text_to_sql.ontology import (
    BaseMetric,
    BusinessRule,
    Concept,
    DirectMapping,
    RatioMetric,
    Relationship,
)
from text_to_sql.values import Params

type Item = dict[str, Any]
type Columns = dict[tuple[str, str], str]

ONTOLOGY = Path(__file__).resolve().parent.parent / "ontology"
DB_TYPES = {
    "string": ("VARCHAR",),
    "number": ("TINYINT", "INTEGER", "BIGINT", "DECIMAL", "DOUBLE"),
    "timestamp": ("TIMESTAMP",),
    "date": ("DATE",),
    "boolean": ("BOOLEAN",),
}


CONCEPTS = LOADED.concepts
RELATIONSHIPS = LOADED.relationships
METRICS = LOADED.metrics
DIMENSIONS = LOADED.dimensions
RULES = LOADED.rules
BASE_METRICS = {k: m for k, m in METRICS.items() if isinstance(m, BaseMetric)}
RATIO_METRICS = {k: m for k, m in METRICS.items() if isinstance(m, RatioMetric)}


def each(items: dict[str, Any]) -> pytest.MarkDecorator:
    return pytest.mark.parametrize("item", items.values(), ids=items.keys())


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


def assert_unique(con: duckdb.DuckDBPyConnection, table: str, columns: Iterable[str]) -> None:
    key = ", ".join(columns)
    total, distinct = fetch_row(
        con,
        f"SELECT COUNT(*), COUNT(DISTINCT ({key})) FROM {table}"
    )
    assert total == distinct, f"{table}({key})가 고유하지 않다"


@each(CONCEPTS)
def test_concept(item: Concept, con: duckdb.DuckDBPyConnection, columns: Columns) -> None:
    for attribute in item.attributes:
        db_type = columns[attribute.source.table, attribute.source.column]
        assert db_type.startswith(DB_TYPES[attribute.data_type]), attribute.id
    for table in {attribute.source.table for attribute in item.attributes}:
        assert_unique(con, table, item.identity_columns)


@each({k: r for k, r in RELATIONSHIPS.items() if isinstance(r.mapping, DirectMapping)})
def test_relationship(item: Relationship, con: duckdb.DuckDBPyConnection, columns: Columns) -> None:
    assert isinstance(item.mapping, DirectMapping)
    source, target = item.mapping.source, item.mapping.target
    for end in (source, target):
        assert (end.table, end.column) in columns
    one_sides = {
        "one_to_many": [source],
        "many_to_one": [target],
        "one_to_one": [source, target],
    }[item.type]
    for end in one_sides:
        assert_unique(con, end.table, [end.column])


SCOPE_KEYS = {"order": "order_id", "customer": "customer_unique_id"}


def rule_filter(rule: BusinessRule, params: Params) -> str:
    key = SCOPE_KEYS[rule.scope.concept]
    return f"{key} IN (SELECT {key} FROM {rule.scope.table} WHERE {resolve(rule.condition, params)})"


def filtered(select: str, item: BaseMetric, params: Params = SAMPLE_PARAMS) -> str:
    sql = f"SELECT {select} FROM {item.source.table}"
    rules = [RULES[ref.rule] for ref in item.default_filters]
    if rules:
        sql += " WHERE " + " AND ".join(rule_filter(r, params) for r in rules)
    return sql


@each(BASE_METRICS)
def test_base_metric(item: BaseMetric, con: duckdb.DuckDBPyConnection, columns: Columns) -> None:
    for column in item.source.columns:
        assert (item.source.table, column) in columns
    assert_unique(con, item.source.table, item.grain.attribute)


@each(RULES)
def test_business_rule(item: BusinessRule, con: duckdb.DuckDBPyConnection) -> None:
    matched, total = fetch_row(
        con,
        f"SELECT COUNT(*) FILTER (WHERE {resolve(item.condition)}), COUNT(*) FROM {item.scope.table}"
    )
    assert 0 < matched < total, f"해당 행이 없거나 모든 행이 해당한다: {matched}/{total}"
    unknown = fetch_row(
        con,
        f"SELECT COUNT(*) FROM {item.scope.table} WHERE ({resolve(item.condition)}) IS NULL"
    )[0]
    assert (unknown > 0) == (item.unknown_when is not None), f"판정이 NULL인 행: {unknown}"


@each(RULES)
def test_business_rule_check_finds_wrong_unknown_when(item: BusinessRule, con: duckdb.DuckDBPyConnection) -> None:
    wrong = item.model_copy(update={"unknown_when": "판정할 수 없음" if item.unknown_when is None else None})
    with pytest.raises(AssertionError, match="판정이 NULL인 행"):
        test_business_rule(wrong, con)


GOLD_SQL = ONTOLOGY.parent / "sql" / "gold"


GOLD_DATE_ALIASES = {"start_date": "analysis_start_date", "as_of_date": "as_of_date"}
GOLD_FILE_DATE_ALIASES = {
    "04_dim_customers.sql": {"as_of_date"},
    "05_customer_rfm.sql": {"start_date"},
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
    assert gold_date_problems({"04_dim_customers.sql": as_of, "06_dim_sellers.sql": start}) == []
    assert gold_date_problems({"04_dim_customers.sql": as_of, "06_dim_sellers.sql": "SELECT 1"}) == [
        "06_dim_sellers.sql: 기준일 별칭이 기대와 다르다"]
    assert gold_date_problems({"06_dim_sellers.sql": "DATE '2000-01-01' AS start_date"}) == [
        "06_dim_sellers.sql: start_date=2000-01-01"]
    assert gold_date_problems({"02_fact_orders.sql": "WHERE d > '2017-01-01'"}) == [
        "02_fact_orders.sql: 날짜 리터럴은 기준일 별칭으로만 쓴다"]


def test_metrics_on_all_orders_count_valid_orders_by_default(columns: Columns) -> None:
    missing = [
        id_ for id_, item in BASE_METRICS.items()
        if not (
            item.default_filters
            if item.source.table == "gold.dim_customers"
            else "valid_order" in {ref.rule for ref in item.default_filters}
            or (item.source.table, "order_id") not in columns
        )
    ]
    assert missing == []


@pytest.mark.parametrize(("fact", "source"), [
    ("gold.fact_orders", "silver.orders"),
    ("gold.fact_order_items", "silver.order_items"),
    ("gold.fact_payments", "silver.order_payments"),
    ("gold.fact_reviews", "silver.order_reviews"),
])
def test_facts_keep_every_silver_row_and_value(fact: str, source: str, con: duckdb.DuckDBPyConnection) -> None:
    orders = (
        "(SELECT order_id, order_status, purchased_at, customer_id, customer_unique_id, customer_state"
        " FROM silver.orders JOIN silver.customers USING (customer_id))"
    )
    in_fact = {row[0] for row in con.execute(f"DESCRIBE {fact}").fetchall()}
    for table, distinct in ((source, ""), (orders, "DISTINCT ")):
        columns = [row[0] for row in con.execute(f"DESCRIBE SELECT * FROM {table}").fetchall() if row[0] in in_fact]
        assert "order_id" in columns and len(columns) > 1
        moved = f"SELECT {distinct}{', '.join(columns)} FROM {fact}"
        kept = f"SELECT {', '.join(columns)} FROM {table}"
        if distinct:
            kept += f" WHERE order_id IN (SELECT order_id FROM {source})"
        assert con.execute(f"{kept} EXCEPT ALL {moved}").fetchall() == []
        assert con.execute(f"{moved} EXCEPT ALL {kept}").fetchall() == []


type FirstOrder = tuple[bool | None, float | None]


def test_first_purchase_attributes_cover_every_order_of_the_day(con: duckdb.DuckDBPyConnection) -> None:
    scores: dict[str, list[int]] = defaultdict(list)
    for order, score in con.execute("SELECT order_id, review_score FROM silver.order_reviews").fetchall():
        scores[order].append(score)
    delivered: dict[str, dict[tuple[datetime, str], FirstOrder]] = defaultdict(dict)
    customers: set[str] = set()
    for customer, order, purchased_at, valid, late in con.execute(
        "SELECT c.customer_unique_id, o.order_id, o.purchased_at,"
        f" {RULES['valid_order'].condition}, {RULES['late_delivery'].condition}"
        " FROM silver.orders o JOIN silver.customers c USING (customer_id)"
    ).fetchall():
        customers.add(customer)
        if valid:
            score = sum(scores[order]) / len(scores[order]) if scores[order] else None
            delivered[customer][purchased_at, order] = (late, score)
    expected: dict[str, FirstOrder] = dict.fromkeys(customers, (None, None))
    for customer, orders in delivered.items():
        first_day = min(purchased_at.date() for purchased_at, _ in orders)
        bought = [values for (purchased_at, _), values in orders.items() if purchased_at.date() == first_day]
        lates = [late for late, _ in bought if late is not None]
        scored = [score for _, score in bought if score is not None]
        expected[customer] = (any(lates) if lates else None, sum(scored) / len(scored) if scored else None)
    actual: dict[str, FirstOrder] = {
        customer: (late, score)
        for customer, late, score in con.execute(
            "SELECT customer_unique_id, first_purchase_late, first_purchase_review_score FROM gold.dim_customers"
        ).fetchall()
    }
    assert actual.keys() == expected.keys()
    mismatched = [(c, actual[c], expected[c]) for c in expected if actual[c] != expected[c]]
    assert mismatched[:5] == [], f"{len(mismatched)}명이 다르다"


def test_orders_of_one_day_share_a_purchase_number(con: duckdb.DuckDBPyConnection) -> None:
    days: dict[str, set[date]] = defaultdict(set)
    orders: dict[str, tuple[str, date] | None] = {}
    for customer, order, purchased_at, valid in con.execute(
        "SELECT c.customer_unique_id, o.order_id, o.purchased_at,"
        f" {RULES['valid_order'].condition} FROM silver.orders o JOIN silver.customers c USING (customer_id)"
    ).fetchall():
        orders[order] = (customer, purchased_at.date()) if valid else None
        if valid:
            days[customer].add(purchased_at.date())
    numbers = {(c, day): n for c, found in days.items() for n, day in enumerate(sorted(found), 1)}
    expected = {order: numbers[bought] if bought else None for order, bought in orders.items()}
    actual = dict(con.execute("SELECT order_id, purchase_number FROM gold.fact_orders").fetchall())
    assert actual == expected


def test_observation_end_date_is_last_purchase_date(con: duckdb.DuckDBPyConnection) -> None:
    last = fetch_row(
        con,
        "SELECT MAX(purchased_at)::DATE FROM gold.fact_orders"
        f" WHERE {RULES['valid_order'].condition}"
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


CONDITIONS = [" ".join(rule.condition.split()) for rule in RULES.values()]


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
    Description(f"주문 상태 조건은 {RULES['valid_order'].condition}이다.", True),
    Description("조건: " + RULES["observable"].condition.replace(" AND ", "\n    AND "), True),
    Description("분석 시작일(analysis_start_date) 이후 처음 구매한 고객.", False),
])
def test_copied_facts_finds_dates_and_conditions(case: Description) -> None:
    doc = {"id": "x", "attributes": [{"id": "y", "description": case.description}]}
    assert bool(copied_facts(doc)) == case.copied


@pytest.fixture(scope="module")
def purchase_timestamps(con: duckdb.DuckDBPyConnection) -> dict[str, list[datetime]]:
    return valid_purchases(con)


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
    sources = [CONCEPTS["customer"].attribute(id_).source for id_ in PURCHASE_ATTRIBUTES]
    (table,) = {source.table for source in sources}
    columns = ", ".join(source.column for source in sources)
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
        f"SELECT customer_unique_id, ({resolve(rule.condition, {'days': case.days})}) FROM {rule.scope.table}"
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


def first_sales(items: list[SoldItem]) -> dict[str, datetime]:
    first: dict[str, datetime] = {}
    for item in items:
        first[item.seller] = min(item.purchased_at, first.get(item.seller, item.purchased_at))
    return first


def test_first_sale_is_the_first_delivered_sale(
    con: duckdb.DuckDBPyConnection, sold_items: list[SoldItem]
) -> None:
    rows = con.execute("SELECT seller_id, first_sale_at FROM gold.dim_sellers").fetchall()
    sold = {seller: moment for seller, moment in rows if moment is not None}
    assert sold == first_sales(delivered_only(sold_items))
    assert sold != first_sales(sold_items)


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
    source = CONCEPTS[case.concept].attribute(case.attribute).source
    rows = con.execute(f"SELECT {case.key}, {source.column} FROM {source.table}").fetchall()
    actual = {key: float(value) for key, value in rows if value is not None}
    expected = case.expected(delivered_only(sold_items))
    missing, extra = expected.keys() - actual.keys(), actual.keys() - expected.keys()
    assert (len(missing), len(extra)) == (0, 0), f"값이 없는 {len(missing)}개, 값이 남는 {len(extra)}개"
    wrong = differing(actual, expected)
    assert [(key, actual[key], expected[key]) for key in wrong[:5]] == [], f"{len(wrong)}개가 다르다"
    assert differing(case.expected(sold_items), expected) != [], "모든 상태로 구해도 값이 같아 조건을 가리지 못한다"


def population(item: BaseMetric, key: str) -> str:
    return filtered(f"DISTINCT {key}", item)


@each(RATIO_METRICS)
def test_ratio_numerator_counts_within_denominator(
    item: RatioMetric, con: duckdb.DuckDBPyConnection, columns: Columns
) -> None:
    numerator, denominator = BASE_METRICS[item.numerator], BASE_METRICS[item.denominator]
    keys = denominator.grain.attribute
    if not all((numerator.source.table, key) in columns for key in keys):
        pytest.skip("분자 원천에 분모의 grain 키가 없다")
    key = ", ".join(keys)
    outside = f"SELECT COUNT(*) FROM ({population(numerator, key)} EXCEPT {population(denominator, key)})"
    assert fetch_row(con, outside)[0] == 0


def test_only_the_product_catalog_has_no_default_date() -> None:
    assert {id_ for id_, item in BASE_METRICS.items() if item.default_time_dimension is None} == {"product_count"}
