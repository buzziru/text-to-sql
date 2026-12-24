import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import date
from typing import Any, NamedTuple

import duckdb
import pytest
from eval_set import EVAL, PAIRS, ROWS, Pair

from text_to_sql.compare import same_result
from text_to_sql.compiler import Compiled, NotCompiledYet, bin_labels, compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology
from text_to_sql.validate import validate

ONTOLOGY = load_ontology()
NEEDS = {row["id"] for row in ROWS if row["needs"]}
ANSWERABLE = [pair for pair in PAIRS if pair.id not in NEEDS]


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


@pytest.mark.parametrize("pair", ANSWERABLE, ids=[f"{p.id}-{p.position}" for p in ANSWERABLE])
def test_compiled_gold_ir_matches_gold_sql(pair: Pair, con: duckdb.DuckDBPyConnection) -> None:
    ir = IR.model_validate(pair.ir)
    try:
        compiled = compile_ir(ir, ONTOLOGY)
    except NotCompiledYet as unbuilt:
        pytest.skip(str(unbuilt))
    expected = con.sql(pair.sql).fetchall()
    actual = con.sql(compiled.sql()).fetchall()
    sort_columns = [compiled.columns.index(order.by) for order in ir.order_by]
    assert same_result(expected, actual, compiled.dimensions, sort_columns)


COMPILE_ALL = """
import hashlib, json, sys
from pathlib import Path
from text_to_sql.compiler import NotCompiledYet, compile_ir
from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology
ontology = load_ontology()
digest = hashlib.sha256()
for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    row = json.loads(line)
    for ir in [] if row["needs"] else row["ir"]:
        try:
            digest.update(compile_ir(IR.model_validate(ir), ontology).sql().encode())
        except NotCompiledYet:
            pass
print(digest.hexdigest())
"""


def test_same_ir_compiles_to_same_sql_in_another_process() -> None:
    def compiled(seed: str) -> str:
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run(
            [sys.executable, "-c", COMPILE_ALL, str(EVAL / "dev.jsonl")],
            env=env, capture_output=True, text=True, check=True,
        )
        return done.stdout

    assert compiled("1") == compiled("2") != ""


def test_bin_labels_name_each_range_by_its_edges() -> None:
    assert bin_labels([2, 4, 7]) == ["2 미만", "2 이상 4 미만", "4 이상 7 미만", "7 이상"]
    assert bin_labels([0.5]) == ["0.5 미만", "0.5 이상"]


def run(raw: dict[str, Any], con: duckdb.DuckDBPyConnection) -> tuple[Compiled, list[tuple[Any, ...]]]:
    ir = IR.model_validate(raw)
    problems = validate(ir, ONTOLOGY)
    assert not problems.missing and not problems.rejected
    compiled = compile_ir(ir, ONTOLOGY)
    return compiled, con.sql(compiled.sql()).fetchall()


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
    raw = next(pair.ir for pair in PAIRS if pair.id == "T07")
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


class UnlinkedCase(NamedTuple):
    op: str
    value: str | list[str]
    expected: str


NO_ITEMS = "NOT EXISTS (SELECT 1 FROM silver.order_items i WHERE i.order_id = o.order_id)"
HAS_TOYS = (
    "EXISTS (SELECT 1 FROM silver.order_items i JOIN gold.dim_products p ON p.product_id = i.product_id "
    "WHERE i.order_id = o.order_id AND p.product_category_name_english = 'toys')"
)
UNLINKED_CASES = [
    UnlinkedCase("=", "상품 없는 주문", NO_ITEMS),
    UnlinkedCase("!=", "상품 없는 주문", f"NOT {NO_ITEMS}"),
    UnlinkedCase("in", ["상품 없는 주문", "toys"], f"({NO_ITEMS} OR {HAS_TOYS})"),
]


@pytest.mark.parametrize("case", UNLINKED_CASES, ids=[case.op for case in UNLINKED_CASES])
def test_filter_on_the_unlinked_name_matches_rows_without_links(
    case: UnlinkedCase, con: duckdb.DuckDBPyConnection
) -> None:
    condition = {"kind": "dimension", "dimension": {"id": "product_category"}, "op": case.op, "value": case.value}
    ((counted,),) = run({"metrics": [{"id": "order_count", "orders": "all"}], "filters": [condition]}, con)[1]
    expected = count(con, f"SELECT COUNT(*) FROM silver.orders o WHERE {case.expected}")
    assert 0 < expected < count(con, "SELECT COUNT(*) FROM silver.orders")
    assert counted == expected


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


def test_empty_number_is_a_value_that_differs_from_any_number(con: duckdb.DuckDBPyConnection) -> None:
    not_half_kilo = {"kind": "dimension", "dimension": {"id": "product_weight"}, "op": "!=", "value": 500}
    ((counted,),) = run({"metrics": [{"id": "order_count"}], "filters": [not_half_kilo]}, con)[1]
    delivered = "SELECT COUNT(*) FROM silver.orders o WHERE o.order_status = 'delivered' AND NOT EXISTS "
    item = (
        "(SELECT 1 FROM silver.order_items i JOIN gold.dim_products p ON p.product_id = i.product_id "
        "WHERE i.order_id = o.order_id AND {})"
    )
    expected = count(con, delivered + item.format("p.product_weight_g = 500"))
    assert expected != count(con, delivered + item.format("(p.product_weight_g = 500 OR p.product_weight_g IS NULL)"))
    assert counted == expected


def test_unlinked_name_on_a_number_leaves_out_empty_values(con: duckdb.DuckDBPyConnection) -> None:
    no_items = {"kind": "dimension", "dimension": {"id": "product_weight"}, "op": "=", "value": "상품 없는 주문"}
    ((counted,),) = run({"metrics": [{"id": "order_count", "orders": "all"}], "filters": [no_items]}, con)[1]
    assert counted == count(con, f"SELECT COUNT(*) FROM silver.orders o WHERE {NO_ITEMS}")
