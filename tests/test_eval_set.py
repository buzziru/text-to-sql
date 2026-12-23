import json
import math
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
import pytest
from pydantic import BaseModel
from test_ir import NO_MISMATCH, listed_forms, missing_ids, needs_mismatch
from test_ontology import METRICS, metric_sql

from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR, Share
from text_to_sql.ir_forms import ir_forms
from text_to_sql.ontology import load_ontology
from text_to_sql.validate import ir_calc_problems, ir_params_problems

type Item = dict[str, Any]
type Rows = list[tuple[Any, ...]]


class Pair(NamedTuple):
    id: str
    position: int
    ir: Item
    sql: str


EVAL = Path(__file__).resolve().parent.parent / "eval"
SETS = {
    name: [json.loads(line) for line in (EVAL / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
    for name in ("test", "dev")
}
ROWS = [row for rows in SETS.values() for row in rows]
PAIRS = [Pair(row["id"], i, ir, row["sql"][i]) for row in ROWS for i, ir in enumerate(row["ir"])]
ADDITIVE = {"SUM", "COUNT"}


def source_tables(node: object) -> set[str]:
    if isinstance(node, dict):
        found = {node["table"]} if isinstance(node.get("table"), str) else set()
        return found.union(*(source_tables(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(source_tables(v) for v in node))
    return set()


ONTOLOGY = load_ontology()
ONTOLOGY_TABLES = source_tables(vars(ONTOLOGY))


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def match_key(ir: Item) -> str:
    """`docs/plan.md` 평가 절의 IR 일치가 비교하는 값. 정한 것만 빼므로 IR에 더한 필드는 저절로 비교한다."""
    model = IR.model_validate(ir)

    def dump(node: BaseModel) -> Item:
        return json.loads(
            node.model_dump_json(), object_hook=lambda item: {k: v for k, v in item.items() if k != "name"}
        )

    dimensions = {d.ref: dump(d) for d in model.dimensions}

    def resolve_calc(calc: Item) -> Item:
        if "within" in calc:
            calc["within"] = unordered(dimensions[ref] for ref in calc["within"])
        if "along" in calc:
            calc["along"] = dimensions[calc["along"]]
        return calc

    metrics = {}
    for metric in model.metrics:
        metrics[metric.ref] = dump(metric)
        metrics[metric.ref]["calc"] = [resolve_calc(calc) for calc in metrics[metric.ref]["calc"]]

    key = dump(model)
    key["metrics"] = unordered(metrics.values())
    key["dimensions"] = unordered(dimensions.values())
    key["filters"] = sorted_filters(key["filters"])
    for having in key["having"]:
        if "dimension" in having:
            having["dimension"] = dimensions[having["dimension"]]
    key["having"] = unordered(key["having"])
    if model.limit is None:
        del key["order_by"]
    else:
        key["limit"]["per"] = unordered(dimensions[ref] for ref in model.limit.per)
        for order in key["order_by"]:
            order["by"] = (metrics | dimensions)[order["by"]]
    return json.dumps(key, sort_keys=True)


def unordered(items: Iterable[Any]) -> list[Any]:
    return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))


def sorted_filters(filters: list[Item]) -> list[Item]:
    return unordered({**f, "filters": sorted_filters(f["filters"])} if "filters" in f else f for f in filters)


def result(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[list[str], Rows]:
    rel = con.sql(sql)
    return rel.columns, rel.fetchall()


def body(ir: IR, rows: Rows) -> Rows:
    return rows[:-1] if ir.totals else rows


def test_ids_are_unique_and_prefixed() -> None:
    for name, prefix in (("test", "T"), ("dev", "D")):
        ids = [row["id"] for row in SETS[name]]
        assert len(ids) == len(set(ids))
        assert all(i.startswith(prefix) for i in ids)


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_gold_matches_kind(row: Item) -> None:
    assert ("readings" in row) == (row["kind"] == "ambiguous")
    assert ("reason" in row) == (row["kind"] == "reject")
    if row["kind"] == "reject":
        assert not row["ir"] and not row["sql"] and "ir_pending" not in row
        return
    assert row["sql"]
    assert bool(row["ir"]) != bool(row.get("ir_pending"))
    if row["ir"]:
        assert len(row["ir"]) == len(row["sql"])


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_needs_list_exactly_the_missing_ids(row: Item) -> None:
    assert needs_mismatch([IR.model_validate(ir) for ir in row["ir"]], row["needs"]) == NO_MISMATCH


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_gold_sql_runs(row: Item, con: duckdb.DuckDBPyConnection) -> None:
    for sql in row["sql"]:
        con.sql(sql).fetchall()


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_gold_sql_reads_ontology_sources(row: Item) -> None:
    used = {t for sql in row["sql"] for t in re.findall(r"\b(?:bronze|silver|gold)\.\w+", sql)}
    assert used <= ONTOLOGY_TABLES


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_sql_columns_follow_ir(pair: Pair, con: duckdb.DuckDBPyConnection) -> None:
    _, _, ir, sql = pair
    model = IR.model_validate(ir)
    columns, rows = result(con, sql)
    assert len(columns) == len(model.dimensions) + len(model.metrics)
    if model.dimensions:
        keys = [row[: len(model.dimensions)] for row in body(model, rows)]
        assert len(keys) == len(set(keys)), "차원 값 조합이 겹친다"


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_partitions_add_up_to_total(pair: Pair, con: duckdb.DuckDBPyConnection) -> None:
    _, _, ir, sql = pair
    model = IR.model_validate(ir)
    if not model.dimensions or model.filters or model.having or model.limit or model.totals:
        pytest.skip("전체와 비교할 수 없는 정답")
    _, rows = result(con, sql)
    checked = 0
    for i, metric in enumerate(model.metrics, start=len(model.dimensions)):
        item = METRICS.get(metric.id)
        if metric.calc or item is None or item["aggregation"] not in ADDITIVE | {"COUNT_DISTINCT"}:
            continue
        total = float(con.sql(metric_sql(item, metric.params)).fetchall()[0][0])
        parts = sum(float(row[i]) for row in rows if row[i] is not None)
        if item["aggregation"] in ADDITIVE:
            assert math.isclose(parts, total, rel_tol=1e-9), metric.id
        else:
            assert parts >= total, metric.id
        checked += 1
    if not checked:
        pytest.skip("나눠 더할 수 있는 지표가 없다")


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_shares_add_up_to_one(pair: Pair, con: duckdb.DuckDBPyConnection) -> None:
    _, _, ir, sql = pair
    model = IR.model_validate(ir)
    shares = [(i, m.calc[0]) for i, m in enumerate(model.metrics, start=len(model.dimensions))
              if len(m.calc) == 1 and isinstance(m.calc[0], Share)]
    if not shares or model.limit or model.having:
        pytest.skip("비중이 없거나 일부 행만 남는 정답")
    _, rows = result(con, sql)
    refs = [d.ref for d in model.dimensions]
    for i, share in shares:
        groups = defaultdict(float)
        for row in body(model, rows):
            groups[tuple(row[refs.index(r)] for r in share.within)] += float(row[i])
        assert all(math.isclose(v, 1, rel_tol=1e-9) for v in groups.values())


def test_dev_shares_no_gold_ir_with_test() -> None:
    test_irs = {match_key(ir) for row in SETS["test"] for ir in row["ir"]}
    shared = [row["id"] for row in SETS["dev"] for ir in row["ir"] if match_key(ir) in test_irs]
    assert not shared


def test_match_key_ignores_names() -> None:
    named = {"metrics": [{"id": "order_count"}],
             "dimensions": [{"id": "purchase_date", "grain": "month", "name": "m"}, {"id": "product_category"}],
             "order_by": [{"by": "order_count"}], "limit": {"n": 1, "per": ["m"]}}
    plain = {"metrics": [{"id": "order_count"}],
             "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "product_category"}],
             "order_by": [{"by": "order_count"}], "limit": {"n": 1, "per": ["purchase_date"]}}
    assert match_key(named) == match_key(plain)
    swapped = dict(plain, dimensions=plain["dimensions"][::-1])
    assert match_key(swapped) == match_key(plain)


@pytest.mark.parametrize("name", SETS)
def test_each_set_covers_every_ir_form_and_kind(name: str) -> None:
    rows = SETS[name]
    forms = set().union(*(ir_forms(IR.model_validate(ir)) for row in rows for ir in row["ir"]))
    assert set().union(*listed_forms().values()) - forms == set()
    assert {row["kind"] for row in rows} == {"normal", "ambiguous", "reject"}


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_gold_ir_fits_ontology(pair: Pair) -> None:
    ir = IR.model_validate(pair.ir)
    if missing_ids([ir]):
        pytest.skip("온톨로지에 없는 id를 쓴다")
    assert [*ir_params_problems(ir, ONTOLOGY), *ir_calc_problems(ir, ONTOLOGY)] == []
