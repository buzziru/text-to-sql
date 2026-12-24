from collections.abc import Iterator
from datetime import date
from typing import Any

import duckdb
import pytest
from eval_set import PAIRS, ROWS, Pair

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


def test_same_ir_compiles_to_same_sql() -> None:
    ir = IR.model_validate(next(pair.ir for pair in PAIRS if pair.id == "D01"))
    assert compile_ir(ir, ONTOLOGY).sql() == compile_ir(ir, ONTOLOGY).sql()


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
