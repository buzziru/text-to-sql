import statistics
from collections.abc import Iterator
from datetime import date, datetime, time
from typing import NamedTuple

import duckdb
import pytest
from metric_sql import metric_value
from rule_sql import LOADED, REFERENCE_DATES
from silver_purchases import purchase_dates, valid_purchases

from text_to_sql.config import DB_PATH
from text_to_sql.ontology import BaseMetric, RatioMetric

type FirstTwo = tuple[date, date | None]


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


@pytest.mark.parametrize("metric", [id_ for id_, item in LOADED.metrics.items() if isinstance(item, BaseMetric)])
def test_base_metric_has_a_value(con: duckdb.DuckDBPyConnection, metric: str) -> None:
    assert metric_value(con, metric) > 0


@pytest.mark.parametrize("metric", ["product_amount", "freight_amount", "order_total_amount"])
def test_item_amounts_match_fact_orders(con: duckdb.DuckDBPyConnection, metric: str) -> None:
    order_level = con.execute(
        f"SELECT SUM({metric}) FROM gold.fact_orders WHERE {LOADED.rules['valid_order'].condition}"
    ).fetchall()
    assert [(metric_value(con, metric),)] == order_level


@pytest.fixture(scope="module")
def first_two_purchase_dates(con: duckdb.DuckDBPyConnection) -> list[FirstTwo]:
    dates = [purchase_dates(ts) for ts in valid_purchases(con).values() if ts]
    return [(days[0], days[1] if len(days) > 1 else None) for days in dates]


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
    item, params = LOADED.metrics["repeat_rate_within"], {"days": days}
    assert isinstance(item, RatioMetric)
    assert metric_value(con, item.numerator, params) == repeated
    assert metric_value(con, item.denominator, params) == len(observable)
    assert metric_value(con, item.id, params) == repeated / len(observable)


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
