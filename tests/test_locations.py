from collections import Counter, defaultdict
from collections.abc import Iterator
from math import asin, cos, dist, radians, sin
from statistics import mean, median
from typing import NamedTuple

import duckdb
import pytest

from text_to_sql.database import conn_db

Point = tuple[float, float]

EARTH_RADIUS_KM = 6371


class SilverItem(NamedTuple):
    order_id: str
    order_item_id: int
    seller_id: str
    customer_zip: str
    customer_state: str
    seller_zip: str
    seller_state: str


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with conn_db() as connection:
        yield connection


@pytest.fixture(scope="module")
def delivered_items(con: duckdb.DuckDBPyConnection) -> list[SilverItem]:
    customers = {
        customer: (zip_code, state)
        for customer, zip_code, state in con.execute(
            "SELECT customer_id, customer_zip_code_prefix, customer_state FROM silver.customers"
        ).fetchall()
    }
    sellers = {
        seller: (zip_code, state)
        for seller, zip_code, state in con.execute(
            "SELECT seller_id, seller_zip_code_prefix, seller_state FROM silver.sellers"
        ).fetchall()
    }
    buyers = {
        order: customers[customer]
        for order, customer, status in con.execute(
            "SELECT order_id, customer_id, order_status FROM silver.orders"
        ).fetchall()
        if status == "delivered"
    }
    return [
        SilverItem(order, item, seller, *buyers[order], *sellers[seller])
        for order, item, seller in con.execute(
            "SELECT order_id, order_item_id, seller_id FROM silver.order_items"
        ).fetchall()
        if order in buyers
    ]


def unit_vector(point: Point) -> tuple[float, float, float]:
    lat, lng = radians(point[0]), radians(point[1])
    return cos(lat) * cos(lng), cos(lat) * sin(lng), sin(lat)


def surface_distance_km(a: Point, b: Point) -> float:
    return 2 * EARTH_RADIUS_KM * asin(dist(unit_vector(a), unit_vector(b)) / 2)


def test_location_is_the_most_common_city_of_the_zip(con: duckdb.DuckDBPyConnection) -> None:
    names: defaultdict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
    for zip_code, city, state, count in con.execute(
        "SELECT geolocation_zip_code_prefix, canonical_city, geolocation_state, COUNT(*)"
        " FROM silver.geolocation GROUP BY ALL"
    ).fetchall():
        names[zip_code][city, state] = count
    for table, prefix in (("silver.customers", "customer"), ("silver.sellers", "seller")):
        known = set(names)
        for zip_code, city, state, count in con.execute(
            f"SELECT {prefix}_zip_code_prefix, {prefix}_city, {prefix}_state, COUNT(*) FROM {table} GROUP BY ALL"
        ).fetchall():
            if zip_code not in known:
                names[zip_code][city, state] = count
    expected = {
        zip_code: min(name for name, count in counts.items() if count == max(counts.values()))
        for zip_code, counts in names.items()
    }
    rows = con.execute("SELECT zip_code_prefix, city, state FROM gold.dim_locations").fetchall()
    built = {zip_code: (city, state) for zip_code, city, state in rows}
    assert built == expected


def test_coordinates_are_the_median_of_points_in_brazil(con: duckdb.DuckDBPyConnection) -> None:
    points: defaultdict[str, list[Point]] = defaultdict(list)
    for zip_code, lat, lng in con.execute(
        "SELECT geolocation_zip_code_prefix, geolocation_lat, geolocation_lng FROM silver.geolocation"
    ).fetchall():
        if -33.8 <= lat <= 5.3 and -74 <= lng <= -32.3:
            points[zip_code].append((lat, lng))
    rows = con.execute("SELECT zip_code_prefix, latitude, longitude FROM gold.dim_locations").fetchall()
    built = {zip_code: (lat, lng) for zip_code, lat, lng in rows if lat is not None or lng is not None}
    assert built.keys() == points.keys()
    for zip_code, found in points.items():
        expected = (median(lat for lat, _ in found), median(lng for _, lng in found))
        assert built[zip_code] == pytest.approx(expected)


def test_average_distance_is_the_mean_over_measurable_items(
    con: duckdb.DuckDBPyConnection, delivered_items: list[SilverItem]
) -> None:
    points: dict[str, Point] = {
        zip_code: (lat, lng)
        for zip_code, lat, lng in con.execute(
            "SELECT zip_code_prefix, latitude, longitude FROM gold.dim_locations"
        ).fetchall()
        if lat is not None and lng is not None
    }
    distances: defaultdict[str, list[float]] = defaultdict(list)
    for item in delivered_items:
        if item.customer_zip in points and item.seller_zip in points:
            distances[item.order_id].append(surface_distance_km(points[item.customer_zip], points[item.seller_zip]))
    built = dict(con.execute("SELECT order_id, average_distance_km FROM gold.fact_orders").fetchall())
    assert built.keys() == {item.order_id for item in delivered_items}
    measured = {order: value for order, value in built.items() if value is not None}
    assert measured.keys() == distances.keys()
    assert measured == pytest.approx({order: mean(found) for order, found in distances.items()}, abs=1e-6)


def test_seller_count_matches_silver_items(
    con: duckdb.DuckDBPyConnection, delivered_items: list[SilverItem]
) -> None:
    sellers: defaultdict[str, set[str]] = defaultdict(set)
    for item in delivered_items:
        sellers[item.order_id].add(item.seller_id)
    built = dict(con.execute("SELECT order_id, seller_count FROM gold.fact_orders").fetchall())
    assert built == {order: len(found) for order, found in sellers.items()}


def test_shipped_within_state_matches_silver_states(
    con: duckdb.DuckDBPyConnection, delivered_items: list[SilverItem]
) -> None:
    rows = con.execute("SELECT order_id, order_item_id, shipped_within_state FROM gold.fact_order_items").fetchall()
    built = {(order, item): within for order, item, within in rows}
    assert built == {
        (item.order_id, item.order_item_id): item.customer_state == item.seller_state for item in delivered_items
    }
