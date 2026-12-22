from collections import Counter, defaultdict
from collections.abc import Iterator
from statistics import median

import duckdb
import pytest

from text_to_sql.database import conn_db

Point = tuple[float, float]


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with conn_db() as connection:
        yield connection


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
