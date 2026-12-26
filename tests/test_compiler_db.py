import hashlib
import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
import pytest
from eval_set import PAIRS, ROWS, Pair
from rule_sql import LOADED as ONTOLOGY
from sqlglot import exp

from text_to_sql.aggregate import bin_labels
from text_to_sql.compare import same_result
from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.validate import validate

NEEDS = {row["id"] for row in ROWS if row["needs"]}
ANSWERABLE = [pair for pair in PAIRS if pair.id not in NEEDS]


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


@pytest.mark.parametrize("pair", ANSWERABLE, ids=[f"{p.id}-{p.position}" for p in ANSWERABLE])
def test_compiled_gold_ir_matches_gold_sql(pair: Pair, con: duckdb.DuckDBPyConnection) -> None:
    ir = IR.model_validate(pair.ir)
    compiled = compile_ir(ir, ONTOLOGY)
    expected = con.sql(pair.sql).fetchall()
    columns, actual = compiled.shown(con.sql(compiled.sql()).fetchall())
    sort_columns = [columns.index(order.by) for order in ir.order_by if order.by in columns]
    assert same_result(expected, actual, compiled.dimensions - (ir.spread is not None), sort_columns)


def compiled_dev_set() -> str:
    pairs = [pair for pair in ANSWERABLE if pair.id.startswith("D")]
    assert pairs
    sql = "\n".join(compile_ir(IR.model_validate(pair.ir), ONTOLOGY).sql() for pair in pairs)
    return hashlib.sha256(sql.encode()).hexdigest()


def test_same_ir_compiles_to_same_sql_in_another_process() -> None:
    seed = "2" if os.environ.get("PYTHONHASHSEED") == "1" else "1"
    other = subprocess.run(
        [sys.executable, "-c", f"import {__name__} as t; print(t.compiled_dev_set())"],
        cwd=Path(__file__).parent, env={**os.environ, "PYTHONHASHSEED": seed},
        capture_output=True, text=True, check=True,
    )
    assert other.stdout.strip() == compiled_dev_set()


def test_bin_labels_name_each_range_by_its_edges() -> None:
    assert bin_labels([2, 4, 7]) == ["2 미만", "2 이상 4 미만", "4 이상 7 미만", "7 이상"]
    assert bin_labels([0.5]) == ["0.5 미만", "0.5 이상"]


def run(raw: dict[str, Any], con: duckdb.DuckDBPyConnection) -> tuple[Compiled, list[tuple[Any, ...]]]:
    ir = IR.model_validate(raw)
    problems = validate(ir, ONTOLOGY)
    assert not problems.missing and not problems.rejected
    compiled = compile_ir(ir, ONTOLOGY)
    return compiled, con.sql(compiled.sql()).fetchall()


class Tables(NamedTuple):
    name: str
    ir: dict[str, Any]
    tables: list[str]


@pytest.mark.parametrize("case", [
    Tables("바탕 테이블에 있는 속성은 조인하지 않음", {
        "metrics": [{"id": "order_count"}], "dimensions": [{"id": "customer_state"}],
        "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"}],
    }, ["gold.fact_orders"]),
    Tables("상품 항목을 고객의 주로 나누고 구매 시각과 고객으로 거를 때 조인하지 않음", {
        "metrics": [{"id": "product_amount"}], "dimensions": [{"id": "customer_state"}],
        "filters": [
            {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"},
            {"kind": "dimension", "dimension": {"id": "customer"}, "op": "=", "value": "x"},
        ],
    }, ["gold.fact_order_items"]),
    Tables("거쳐 가는 테이블을 빼고 바로 이음", {
        "metrics": [{"id": "product_amount"}], "dimensions": [{"id": "product_category"}],
    }, ["gold.dim_products", "gold.fact_order_items"]),
    Tables("이어진 행이 여럿일 수 있으면 조인함", {
        "metrics": [{"id": "order_count"}], "dimensions": [{"id": "review_record_score"}],
    }, ["gold.fact_orders", "gold.fact_reviews"]),
], ids=lambda case: case.name)
def test_only_tables_with_columns_not_at_hand_are_joined(case: Tables) -> None:
    query = compile_ir(IR.model_validate(case.ir), ONTOLOGY).query
    assert sorted(f"{table.db}.{table.name}" for table in query.find_all(exp.Table) if table.db) == case.tables


def test_unlinked_rows_and_empty_values_get_their_own_names(con: duckdb.DuckDBPyConnection) -> None:
    raw = {"metrics": [{"id": "order_count", "orders": "all"}], "dimensions": [{"id": "product_category"}]}
    counts = dict(run(raw, con)[1])
    (no_items,) = con.sql(
        "SELECT COUNT(*) FROM silver.orders o "
        "WHERE NOT EXISTS (SELECT 1 FROM silver.order_items i WHERE i.order_id = o.order_id)"
    ).fetchall()[0]
    (no_category,) = con.sql(
        "SELECT COUNT(DISTINCT i.order_id) FROM silver.order_items i "
        "JOIN gold.dim_products p ON p.product_id = i.product_id WHERE p.product_category_name_english IS NULL"
    ).fetchall()[0]
    assert no_items > 0 and no_items != no_category
    assert counts["상품 없는 주문"] == no_items
    assert counts["카테고리 없음"] == no_category


def test_missing_counts_are_filled_with_zero_when_combined(con: duckdb.DuckDBPyConnection) -> None:
    in_sp = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}
    raw = {
        "metrics": [{"id": "order_count"}, {"id": "order_count", "name": "sp_orders", "filters": [in_sp]}],
        "dimensions": [{"id": "customer_state"}],
    }
    rows = run(raw, con)[1]
    assert len(rows) > 1
    assert all(sp_orders == (orders if state == "SP" else 0) for state, orders, sp_orders in rows)


def test_dates_keep_their_type_and_report_the_empty_name(con: duckdb.DuckDBPyConnection) -> None:
    raw = {"metrics": [{"id": "order_count"}], "dimensions": [{"id": "delivered_date", "grain": "day"}]}
    compiled, rows = run(raw, con)
    assert compiled.null_labels == {"delivered_date": "수령 기록 없음"}
    delivered = compiled.columns.index("delivered_date")
    assert {type(row[delivered]) for row in rows} == {date, type(None)}


def test_negated_fan_out_filter_keeps_orders_without_any_such_item(con: duckdb.DuckDBPyConnection) -> None:
    not_toys = {"kind": "dimension", "dimension": {"id": "product_category"}, "op": "!=", "value": "toys"}
    ((counted,),) = run({"metrics": [{"id": "order_count"}], "filters": [not_toys]}, con)[1]
    toys = (
        "SELECT 1 FROM silver.order_items i JOIN gold.dim_products p ON p.product_id = i.product_id "
        "WHERE i.order_id = o.order_id AND p.product_category_name_english {} 'toys'"
    )
    delivered = "SELECT COUNT(*) FROM silver.orders o WHERE o.order_status = 'delivered' AND "
    (none_is_toys,) = con.sql(delivered + f"NOT EXISTS ({toys.format('=')})").fetchall()[0]
    (some_is_not_toys,) = con.sql(delivered + f"EXISTS ({toys.format('<>')})").fetchall()[0]
    assert none_is_toys != some_is_not_toys
    assert counted == none_is_toys


def count(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    return con.sql(sql).fetchall()[0][0]


class EmptyCase(NamedTuple):
    """`match`와 `misread`는 주문에 상품을 `LEFT JOIN`한 행 `i`와 `p`에 거는 조건이고, `{v}`는 차원의 컬럼이다."""

    dimension: str
    values: list[str | int]
    match: str
    misread: str


ORDER_ITEMS = (
    "silver.orders o LEFT JOIN silver.order_items i ON i.order_id = o.order_id "
    "LEFT JOIN gold.dim_products p ON p.product_id = i.product_id"
)
COLUMNS = {"product_category": "p.product_category_name_english", "product_weight": "p.product_weight_g"}
NO_ITEM = "i.order_id IS NULL"
EMPTY = "(i.order_id IS NOT NULL AND {v} IS NULL)"
EMPTY_CASES = [
    case
    for dimension, own, value, equals in [
        ("product_category", "카테고리 없음", "toys", "COALESCE({v} = 'toys', FALSE)"),
        ("product_weight", "무게 기록 없음", 500, "COALESCE({v} = 500, FALSE)"),
    ]
    for case in [
        EmptyCase(dimension, [value], equals, f"({equals} OR {EMPTY})"),
        EmptyCase(dimension, ["상품 없는 주문"], NO_ITEM, "{v} IS NULL"),
        EmptyCase(dimension, [own], EMPTY, "{v} IS NULL"),
        EmptyCase(dimension, [value, "상품 없는 주문"], f"({equals} OR {NO_ITEM})", f"({equals} OR {{v}} IS NULL)"),
        EmptyCase(dimension, [value, own], f"({equals} OR {EMPTY})", f"({equals} OR {{v}} IS NULL)"),
        EmptyCase(dimension, ["상품 없는 주문", own], "{v} IS NULL", NO_ITEM),
    ]
]


@pytest.fixture(scope="module")
def order_total(con: duckdb.DuckDBPyConnection) -> int:
    return count(con, "SELECT COUNT(*) FROM silver.orders")


@pytest.mark.parametrize("negate", [False, True], ids=["in", "not_in"])
@pytest.mark.parametrize("case", EMPTY_CASES, ids=[f"{c.dimension}-{c.values}" for c in EMPTY_CASES])
def test_empty_values_match_only_their_own_name(
    case: EmptyCase, negate: bool, con: duckdb.DuckDBPyConnection, order_total: int
) -> None:
    single = len(case.values) == 1
    op = ("!=" if negate else "=") if single else ("not_in" if negate else "in")
    condition = {
        "kind": "dimension", "dimension": {"id": case.dimension},
        "op": op, "value": case.values[0] if single else case.values,
    }
    raw = {"metrics": [{"id": "order_count", "orders": "all"}], "filters": [condition]}

    def orders(row: str) -> int:
        matched = f"SELECT o.order_id FROM {ORDER_ITEMS} WHERE {row.format(v=COLUMNS[case.dimension])}"
        return count(con, f"SELECT COUNT(*) FROM silver.orders WHERE order_id {'NOT ' * negate}IN ({matched})")

    def orders_by_category(row: str) -> set[tuple[Any, ...]]:
        test = row.format(v=COLUMNS[case.dimension])
        named = f"COALESCE({COLUMNS['product_category']}, '카테고리 없음')"
        name = f"CASE WHEN {NO_ITEM} THEN '상품 없는 주문' ELSE {named} END"
        return set(con.sql(
            f"SELECT {name}, COUNT(DISTINCT o.order_id) FROM {ORDER_ITEMS} WHERE {'NOT ' * negate}({test}) GROUP BY 1"
        ).fetchall())

    ((counted,),) = run(raw, con)[1]
    expected = orders(case.match)
    assert 0 < expected < order_total
    assert expected != orders(case.misread)
    assert counted == expected

    rows = set(run({**raw, "dimensions": [{"id": "product_category"}]}, con)[1])
    expected_rows = orders_by_category(case.match)
    assert expected_rows != orders_by_category(case.misread)
    assert rows == expected_rows


def test_order_without_items_meets_a_negated_filter_on_the_same_row(con: duckdb.DuckDBPyConnection) -> None:
    toys_or_none = {
        "kind": "dimension", "dimension": {"id": "product_category"}, "op": "in", "value": ["toys", "상품 없는 주문"]
    }
    not_half_kilo = {"kind": "dimension", "dimension": {"id": "product_weight"}, "op": "!=", "value": 500}
    raw = {"metrics": [{"id": "order_count", "orders": "all"}], "filters": [toys_or_none, not_half_kilo]}
    ((counted,),) = run(raw, con)[1]
    orders = f"SELECT COUNT(DISTINCT o.order_id) FROM {ORDER_ITEMS} WHERE "
    toys = "p.product_category_name_english = 'toys' AND p.product_weight_g IS DISTINCT FROM 500"
    assert count(con, f"{orders}{NO_ITEM} OR ({toys})") != count(con, orders + toys)
    assert counted == count(con, f"{orders}{NO_ITEM} OR ({toys})")


class StatusCase(NamedTuple):
    dimension: str
    op: str
    value: str | bool
    match: str
    misread: str


LATE = "CAST(delivered_at AS DATE) > estimated_delivery_date"
STATUS_CASES = [
    StatusCase("late_delivery_status", "!=", True, f"({LATE}) IS NOT TRUE", f"NOT ({LATE})"),
    StatusCase("late_delivery_status", "=", "배송일 미기록", "delivered_at IS NULL", f"NOT ({LATE})"),
    StatusCase("delivered_date", "!=", "수령 기록 없음", "delivered_at IS NOT NULL", "TRUE"),
]


@pytest.mark.parametrize("case", STATUS_CASES, ids=[f"{c.dimension}-{c.op}-{c.value}" for c in STATUS_CASES])
def test_empty_flags_and_dates_match_their_name(case: StatusCase, con: duckdb.DuckDBPyConnection) -> None:
    condition = {"kind": "dimension", "dimension": {"id": case.dimension}, "op": case.op, "value": case.value}
    ((counted,),) = run({"metrics": [{"id": "order_count"}], "filters": [condition]}, con)[1]
    delivered = "SELECT COUNT(*) FROM gold.fact_orders WHERE order_status = 'delivered' AND "
    assert count(con, delivered + case.match) != count(con, delivered + case.misread)
    assert counted == count(con, delivered + case.match) > 0


def test_product_with_an_unjudged_order_is_not_free_of_late_ones(con: duckdb.DuckDBPyConnection) -> None:
    never_late = {"kind": "segment", "rule": "late_delivery", "negate": True}
    ((counted,),) = run({"metrics": [{"id": "product_count"}], "filters": [never_late]}, con)[1]
    products = (
        "SELECT COUNT(*) FROM gold.dim_products p WHERE NOT EXISTS (SELECT 1 FROM silver.order_items i "
        "JOIN gold.fact_orders o ON o.order_id = i.order_id "
        "WHERE i.product_id = p.product_id AND o.order_status = 'delivered' AND ({}) IS {})"
    )
    expected = count(con, products.format(LATE, "NOT FALSE"))
    assert expected != count(con, products.format(LATE, "TRUE"))
    assert counted == expected


def test_empty_periods_between_the_first_and_last_are_shown(con: duckdb.DuckDBPyConnection) -> None:
    month = {"id": "purchase_date", "grain": "month"}
    raw = {"metrics": [{"id": "order_count"}, {"id": "average_order_value"}], "dimensions": [month]}
    rows = {row[0]: row[1:] for row in run(raw, con)[1]}
    assert rows[date(2016, 11, 1)] == (0, None)
    assert (min(rows), max(rows), len(rows)) == (date(2016, 9, 1), date(2018, 8, 1), 24)

    one_metric = {"metrics": [{"id": "order_count"}], "dimensions": [month]}
    assert {row[0]: row[1] for row in run(one_metric, con)[1]} == {day: values[0] for day, values in rows.items()}


def test_period_without_any_row_is_shown_once_beside_other_dimensions(con: duckdb.DuckDBPyConnection) -> None:
    month = {"id": "purchase_date", "grain": "month"}
    by_state = {"metrics": [{"id": "order_count"}, {"id": "average_delivery_days"}], "dimensions": [
        month, {"id": "customer_state"}, {"id": "payment_installments"},
    ]}
    november = date(2016, 11, 1)
    rows = run(by_state, con)[1]
    assert [row for row in rows if row[0] == november] == [(november, "(데이터 없음)", None, 0, None)]
    assert all(row[3] > 0 for row in rows if row[0] != november)


class RowChoice(NamedTuple):
    choice: dict[str, Any]
    is_shown: bool


FEWEST = {"order_by": [{"by": "order_count", "direction": "asc"}]}


@pytest.mark.parametrize("case", [
    RowChoice({**FEWEST, "limit": {"n": 1, "per": ["purchase_date"]}}, is_shown=True),
    RowChoice({**FEWEST, "limit": {"n": 5}}, is_shown=False),
    RowChoice({"having": [{"metric": "order_count", "op": "<=", "value": 1}]}, is_shown=False),
], ids=["limit_per_period", "limit", "having"])
def test_period_without_any_row_is_not_an_answer(con: duckdb.DuckDBPyConnection, case: RowChoice) -> None:
    raw = {
        "metrics": [{"id": "order_count"}],
        "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "customer_state"}],
        **case.choice,
    }
    assert (date(2016, 11, 1) in {row[0] for row in run(raw, con)[1]}) is case.is_shown


def test_period_without_any_row_keeps_the_values_not_split_by_other_dimensions(con: duckdb.DuckDBPyConnection) -> None:
    def split(name: str, **split_by: None) -> dict[str, Any]:
        return {"id": "order_count", "name": name, "split_by": split_by}

    in_roraima = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "RR"}
    raw = {
        "metrics": [
            {"id": "order_count", "filters": [in_roraima]},
            split("in_month", customer_state=None),
            split("in_all", customer_state=None, purchase_date=None),
            split("in_state", purchase_date=None),
        ],
        "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "customer_state"}],
        "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-07-01", "end": "2017-10-01"}],
    }
    [august] = [row for row in run(raw, con)[1] if row[0] == date(2017, 8, 1)]
    in_month, in_all = con.execute("""
        SELECT count(*) FILTER (month(purchased_at) = 8), count(*) FROM gold.fact_orders
        WHERE order_status = 'delivered' AND purchased_at >= '2017-07-01' AND purchased_at < '2017-10-01'
    """).fetchall()[0]
    assert august == (date(2017, 8, 1), "(데이터 없음)", 0, in_month, in_all, None)


def test_period_without_any_row_keeps_the_value_when_the_state_leaves_with_the_city(
    con: duckdb.DuckDBPyConnection,
) -> None:
    in_roraima = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "RR"}
    in_month = {"id": "order_count", "name": "in_month", "split_by": {"customer_city": None}}
    raw = {
        "metrics": [{"id": "order_count", "filters": [in_roraima]}, in_month],
        "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "customer_city"}],
        "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-07-01", "end": "2017-10-01"}],
    }
    [august] = [row for row in run(raw, con)[1] if row[0] == date(2017, 8, 1)]
    [(orders,)] = con.execute("""
        SELECT count(*) FROM gold.fact_orders
        WHERE order_status = 'delivered' AND purchased_at >= '2017-08-01' AND purchased_at < '2017-09-01'
    """).fetchall()
    assert august == (date(2017, 8, 1), "(데이터 없음)", "(데이터 없음)", 0, orders)


def test_period_without_any_row_does_not_change_the_moving_average(con: duckdb.DuckDBPyConnection) -> None:
    """상파울루주에는 2016년 12월 주문이 없고, 2017년 1월에는 리뷰 점수가 빈 주문이 있다."""
    raw = {
        "metrics": [{"id": "order_count", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 2}]}],
        "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "review_score"}],
        "filters": [{"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}],
    }
    rows = run(raw, con)[1]
    assert (date(2016, 12, 1), None, None) in rows
    assert (date(2017, 1, 1), None, None) in rows


def test_period_without_any_row_is_left_out_of_calculations(con: duckdb.DuckDBPyConnection) -> None:
    so_far = {"type": "running_total", "along": "purchase_date"}
    raw = {
        "metrics": [{"id": "order_count", "name": "so_far", "calc": [so_far]}],
        "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "customer_state"}],
    }
    [row] = [row for row in run(raw, con)[1] if row[0] == date(2016, 11, 1)]
    assert row == (date(2016, 11, 1), "(데이터 없음)", None)


def test_empty_periods_meet_the_filters_on_their_dimension(con: duckdb.DuckDBPyConnection) -> None:
    raw = {
        "metrics": [{"id": "order_count"}], "dimensions": [{"id": "purchase_date", "grain": "day"}],
        "filters": [
            {"kind": "time_range", "dimension": "purchase_date", "start": "2016-10-01", "end": "2017-02-01"},
            {"kind": "dimension", "dimension": {"id": "purchase_date", "grain": "day_of_week"}, "op": "=", "value": 1},
        ],
    }
    days = sorted(day for day, _ in run(raw, con)[1])
    assert days == [days[0] + timedelta(weeks=n) for n in range(len(days))]
    assert days[0].weekday() == 0
    assert (days[0], days[-1]) == (date(2016, 10, 3), date(2017, 1, 30))


def test_empty_periods_meet_the_filters_of_some_column(con: duckdb.DuckDBPyConnection) -> None:
    def in_first_quarter(year: int) -> dict[str, Any]:
        during = {"kind": "time_range", "dimension": "purchase_date", "start": f"{year}-01-01", "end": f"{year}-04-01"}
        return {"id": "order_count", "name": f"orders_{year}", "filters": [during]}

    month = {"id": "purchase_date", "grain": "month"}
    raw = {"metrics": [in_first_quarter(2017), in_first_quarter(2018)], "dimensions": [month]}
    assert {row[0] for row in run(raw, con)[1]} == {date(y, m, 1) for y in (2017, 2018) for m in (1, 2, 3)}


def test_full_months_are_counted_from_the_first_day(con: duckdb.DuckDBPyConnection) -> None:
    def sold(unit: str) -> set[tuple[Any, ...]]:
        since = {"elapsed": {"start": "seller_first_sale_date", "end": "purchase_date", "unit": unit}}
        within = {"kind": "dimension", "dimension": since, "op": "<", "value": 6}
        raw = {"metrics": [{"id": "product_amount"}], "dimensions": [{"id": "seller"}], "filters": [within]}
        return set(run(raw, con)[1])

    expected = con.sql("""
        WITH sold AS (
            SELECT seller_id, price, CAST(purchased_at AS DATE) AS day,
                MIN(CAST(purchased_at AS DATE)) OVER (PARTITION BY seller_id) AS first_day
            FROM gold.fact_order_items WHERE order_status = 'delivered'
        )
        SELECT seller_id, SUM(price) FROM sold WHERE day < first_day + INTERVAL 6 MONTH GROUP BY 1
    """).fetchall()
    assert sold("full_month") == set(expected)
    assert sold("month") != set(expected)


def test_elapsed_weeks_count_full_seven_days(con: duckdb.DuckDBPyConnection) -> None:
    weeks = {"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "week"}, "name": "weeks"}
    one_or_two = {"kind": "dimension", "dimension": weeks, "op": "between", "value": [1, 2]}
    raw = {"metrics": [{"id": "order_count"}], "dimensions": [weeks], "filters": [one_or_two]}
    days = "DATE_DIFF('day', CAST(purchased_at AS DATE), CAST(delivered_at AS DATE))"
    delivered = "FROM gold.fact_orders WHERE order_status = 'delivered' AND"
    full = con.sql(f"SELECT {days} // 7, COUNT(*) {delivered} {days} BETWEEN 7 AND 20 GROUP BY 1").fetchall()
    calendar = "DATE_DIFF('day', DATE_TRUNC('week', purchased_at), DATE_TRUNC('week', delivered_at)) // 7"
    crossed = con.sql(f"SELECT {calendar}, COUNT(*) {delivered} {calendar} BETWEEN 1 AND 2 GROUP BY 1").fetchall()
    assert set(full) != set(crossed)
    assert set(run(raw, con)[1]) == set(full)


def test_empty_name_comes_from_the_joins_of_the_metric(con: duckdb.DuckDBPyConnection) -> None:
    by_price = [{"id": "item_price"}]
    orders = {"id": "order_count", "orders": "all"}
    of_orders, rows = run({"metrics": [orders], "dimensions": by_price}, con)
    assert None in dict(rows)
    assert of_orders.null_labels == {"item_price": "상품 없는 주문"}
    of_items, rows = run({"metrics": [{"id": "order_item_count"}], "dimensions": by_price}, con)
    assert None not in dict(rows)
    assert of_items.null_labels == {}
    of_both, _ = run({"metrics": [{"id": "order_item_count"}, orders], "dimensions": by_price}, con)
    assert of_both.null_labels == {"item_price": "상품 없는 주문"}


def test_top_n_per_city_ranks_within_city_and_state(con: duckdb.DuckDBPyConnection) -> None:
    raw = {
        "metrics": [{"id": "product_amount"}],
        "dimensions": [{"id": "customer_city"}, {"id": "product_category"}],
        "order_by": [{"by": "product_amount", "direction": "desc"}],
        "limit": {"n": 1, "per": ["customer_city"]},
    }
    rows = run(raw, con)[1]
    places = (
        "FROM (SELECT DISTINCT f.customer_city, f.customer_state FROM gold.fact_orders f "
        "JOIN silver.order_items i ON i.order_id = f.order_id WHERE f.order_status = 'delivered')"
    )
    assert count(con, f"SELECT COUNT(DISTINCT customer_city) {places}") < count(con, f"SELECT COUNT(*) {places}")
    assert len(rows) == count(con, f"SELECT COUNT(*) {places}")
    best = con.sql(
        "SELECT city, state, MAX(amount) FROM ("
        "SELECT f.customer_city city, f.customer_state state, SUM(i.price) amount "
        "FROM gold.fact_orders f JOIN silver.order_items i ON i.order_id = f.order_id "
        "JOIN gold.dim_products p ON p.product_id = i.product_id WHERE f.order_status = 'delivered' "
        "GROUP BY 1, 2, p.product_category_name_english) GROUP BY 1, 2"
    ).fetchall()
    assert {(city, state): amount for city, state, _, amount in rows} == {(c, s): amount for c, s, amount in best}


def test_negated_segment_drops_rows_the_rule_cannot_judge(con: duckdb.DuckDBPyConnection) -> None:
    on_time = {"kind": "segment", "rule": "late_delivery", "negate": True}
    ((counted,),) = run({"metrics": [{"id": "order_count"}], "filters": [on_time]}, con)[1]
    delivered = "SELECT COUNT(*) FROM gold.fact_orders WHERE order_status = 'delivered'"
    late = "CAST(delivered_at AS DATE) > estimated_delivery_date"
    assert count(con, f"{delivered} AND ({late}) IS NULL") > 0
    assert counted == count(con, f"{delivered} AND NOT ({late})")


def test_is_null_reads_the_value_before_naming_empty_ones(con: duckdb.DuckDBPyConnection) -> None:
    empty = {"kind": "dimension", "dimension": {"id": "delivered_date"}, "op": "is_null"}
    ((counted,),) = run({"metrics": [{"id": "order_count"}], "filters": [empty]}, con)[1]
    delivered = "SELECT COUNT(*) FROM gold.fact_orders WHERE order_status = 'delivered'"
    assert counted == count(con, f"{delivered} AND delivered_at IS NULL") > 0
