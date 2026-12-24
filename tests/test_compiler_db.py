from collections.abc import Iterator

import duckdb
import pytest
from eval_set import PAIRS, ROWS, Pair

from text_to_sql.compare import same_result
from text_to_sql.compiler import NotCompiledYet, compile_ir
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
    names = [d.ref for d in ir.dimensions] + [m.ref for m in ir.metrics]
    expected = con.sql(pair.sql).fetchall()
    actual = con.sql(compiled.sql()).fetchall()
    assert same_result(expected, actual, compiled.dimensions, [names.index(order.by) for order in ir.order_by])


def test_same_ir_compiles_to_same_sql() -> None:
    ir = IR.model_validate(next(pair.ir for pair in PAIRS if pair.id == "D01"))
    assert compile_ir(ir, ONTOLOGY).sql() == compile_ir(ir, ONTOLOGY).sql()
