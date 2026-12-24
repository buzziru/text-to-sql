from collections.abc import Iterator

import duckdb
import pytest
from eval_set import PAIRS, ROWS, Pair

from text_to_sql.compare import same_result
from text_to_sql.compiler import NotCompiledYet, bin_labels, compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology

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
