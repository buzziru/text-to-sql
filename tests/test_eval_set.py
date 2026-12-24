import json
import math
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
import pytest
from pydantic import BaseModel, create_model
from test_ir import NO_MISMATCH, listed_forms, month_end_ranges, needs_mismatch
from test_ontology import METRICS, metric_sql

from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR, DimensionRef, MetricRef, Op, Share
from text_to_sql.ir_forms import ir_forms
from text_to_sql.ontology import BaseMetric, load_ontology
from text_to_sql.validate import (
    ir_calc_problems,
    ir_order_problems,
    ir_params_problems,
    ir_per_problems,
    ir_value_problems,
    missing_ids,
)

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


def source_tables(node: object) -> set[str]:
    if isinstance(node, BaseModel):
        node = dict(node)
    if isinstance(node, dict):
        found = {node["table"]} if isinstance(node.get("table"), str) else set()
        return found.union(*(source_tables(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(source_tables(v) for v in node))
    return set()


ONTOLOGY = load_ontology()
ONTOLOGY_TABLES = source_tables(vars(ONTOLOGY))
CORRECTED_TRANSLATION = "silver.product_category_name_translation_all"


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def match_key(ir: Item) -> str:
    """`eval/CLAUDE.md` 비교 절의 IR 일치가 비교하는 값. 정한 것만 빼므로 IR에 더한 필드는 저절로 비교한다."""
    model = IR.model_validate(ir)

    def comparable(item: Item) -> Item:
        if item.get("op") in (Op.IN, Op.NOT_IN):
            item["value"] = unordered(item["value"])
        return {k: v for k, v in item.items() if k != "name"}

    def dump(node: BaseModel) -> Item:
        return json.loads(node.model_dump_json(), object_hook=comparable)

    dimensions = {d.ref: dump(d) for d in model.dimensions}
    for dimension in dimensions.values():
        if "filters" in dimension:
            dimension["filters"] = sorted_filters(dimension["filters"])

    def resolve_measure(measure: Item) -> Item:
        measure["filters"] = sorted_filters(measure["filters"])
        measure["split_by"] = unordered([dimensions[ref], target] for ref, target in measure["split_by"].items())
        return measure

    def resolve_calc(calc: Item) -> Item:
        if "split_by" in calc:
            resolve_measure(calc)
        if "within" in calc:
            calc["within"] = unordered(dimensions[ref] for ref in calc["within"])
        if "along" in calc:
            calc["along"] = dimensions[calc["along"]]
        return calc

    metrics = {}
    for metric in model.metrics:
        metrics[metric.ref] = resolve_measure(dump(metric))
        metrics[metric.ref]["calc"] = [resolve_calc(calc) for calc in metrics[metric.ref]["calc"]]

    key = dump(model)
    key["metrics"] = unordered(metrics.values())
    key["dimensions"] = unordered(dimensions.values())
    key["filters"] = sorted_filters(key["filters"])
    for having in key["having"]:
        if "dimension" in having:
            having["dimension"] = dimensions[having["dimension"]]
        if "column" in having:
            having["column"] = metrics[having["column"]]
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
    assert used <= ONTOLOGY_TABLES | {CORRECTED_TRANSLATION}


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
        if not isinstance(metric, MetricRef):
            continue
        item = METRICS.get(metric.id)
        changed = metric.calc or metric.filters or metric.split_by or metric.each
        if changed or not isinstance(item, BaseMetric) or not item.aggregation.adds_up:
            continue
        total = float(con.sql(metric_sql(item, metric.params)).fetchall()[0][0])
        parts = sum(float(row[i]) for row in rows if row[i] is not None)
        if item.aggregation.counts_every_row:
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


class KeyCase(NamedTuple):
    label: str
    left: Item
    right: Item


MONTH: Item = {"id": "purchase_date", "grain": "month"}
YEAR: Item = {"id": "purchase_date", "grain": "year"}
CATEGORY: Item = {"id": "product_category"}
STATE: Item = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}
REPEAT: Item = {"kind": "segment", "rule": "repeat_customer"}
SHARE: Item = {"type": "share"}
BY_MONTH: Item = {"metrics": [{"id": "product_amount"}], "dimensions": [MONTH, CATEGORY]}


def two_windows(first: str, second: str, by: str) -> Item:
    return {"metrics": [{"id": "repeat_rate_within", "params": {"days": 30}, "name": first},
                        {"id": "repeat_rate_within", "params": {"days": 90}, "name": second}],
            "dimensions": [CATEGORY], "order_by": [{"by": by}], "limit": {"n": 5}}


def two_grains(month: str, year: str, changes: Item) -> Item:
    return {"metrics": [{"id": "product_amount"}],
            "dimensions": [dict(MONTH, name=month), dict(YEAR, name=year)]} | changes


def calc(*steps: Item, dimensions: list[Item] | None = None) -> Item:
    return {"metrics": [{"id": "product_amount", "calc": list(steps)}], "dimensions": dimensions or [MONTH, CATEGORY]}


def month_condition(name: str, year: str, reference: str, value: str) -> Item:
    return two_grains(name, year, {"having": [{"dimension": reference, "op": ">=", "value": value}]})


def metric_condition(changes: Item) -> Item:
    condition = {"kind": "metric", "metric": "payment_amount", "per": "order", "op": ">", "value": 1}
    return {"metrics": [{"id": "order_count"}], "filters": [condition | changes]}


def top(order_by: list[Item], n: int = 5) -> Item:
    return BY_MONTH | {"order_by": order_by, "limit": {"n": n}}


REVENUE_DESC: Item = {"by": "product_amount", "direction": "desc"}
REVENUE_OVER: Item = {"metric": "product_amount", "op": ">", "value": 1}
MONTH_FROM: Item = {"dimension": "purchase_date", "op": ">=", "value": "2018-01-01"}
RUNNING: Item = {"type": "running_total", "along": "purchase_date"}
CHANGE: Item = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
                "output": "difference"}
MINUS: Item = {"type": "minus", "metric": "freight_amount"}

SAME_MEANING = [
    KeyCase("지표 이름", BY_MONTH, BY_MONTH | {"metrics": [{"id": "product_amount", "name": "매출"}]}),
    KeyCase("지표 순서", {"metrics": [{"id": "order_count"}, {"id": "customer_count"}]},
            {"metrics": [{"id": "customer_count"}, {"id": "order_count"}]}),
    KeyCase("차원 순서", BY_MONTH, BY_MONTH | {"dimensions": [CATEGORY, MONTH]}),
    KeyCase("필터 순서", BY_MONTH | {"filters": [STATE, REPEAT]}, BY_MONTH | {"filters": [REPEAT, STATE]}),
    KeyCase("지표 조건 안의 필터 순서", metric_condition({"filters": [STATE, REPEAT]}),
            metric_condition({"filters": [REPEAT, STATE]})),
    KeyCase("in 값의 순서", BY_MONTH | {"filters": [STATE | {"op": "in", "value": ["SP", "RJ"]}]},
            BY_MONTH | {"filters": [STATE | {"op": "in", "value": ["RJ", "SP"]}]}),
    KeyCase("having 순서", BY_MONTH | {"having": [REVENUE_OVER, MONTH_FROM]},
            BY_MONTH | {"having": [MONTH_FROM, REVENUE_OVER]}),
    KeyCase("limit 없는 order_by", BY_MONTH, BY_MONTH | {"order_by": [REVENUE_DESC]}),
    KeyCase("order_by가 가리킨 이름", two_windows("a", "b", "a"), two_windows("b", "a", "b")),
    KeyCase("limit.per가 가리킨 이름",
            two_grains("a", "b", {"order_by": [REVENUE_DESC], "limit": {"n": 1, "per": ["a"]}}),
            two_grains("b", "a", {"order_by": [REVENUE_DESC], "limit": {"n": 1, "per": ["b"]}})),
    KeyCase("having이 가리킨 이름", month_condition("a", "b", "a", "2018-01-01"),
            month_condition("b", "a", "b", "2018-01-01")),
    KeyCase("share.within이 가리킨 이름",
            calc(SHARE | {"within": ["a"]}, dimensions=[dict(MONTH, name="a"), dict(YEAR, name="b")]),
            calc(SHARE | {"within": ["b"]}, dimensions=[dict(MONTH, name="b"), dict(YEAR, name="a")])),
    KeyCase("running_total.along이 가리킨 이름",
            calc(RUNNING | {"along": "a"}, dimensions=[dict(MONTH, name="a"), dict(YEAR, name="b")]),
            calc(RUNNING | {"along": "b"}, dimensions=[dict(MONTH, name="b"), dict(YEAR, name="a")])),
]

DIFFERENT_MEANING = [
    KeyCase("지표 params", {"metrics": [{"id": "repeat_rate_within", "params": {"days": 30}}]},
            {"metrics": [{"id": "repeat_rate_within", "params": {"days": 90}}]}),
    KeyCase("totals 방식", BY_MONTH | {"totals": "all"}, BY_MONTH | {"totals": "shown"}),
    KeyCase("totals 유무", BY_MONTH, BY_MONTH | {"totals": "all"}),
    KeyCase("limit.n", top([REVENUE_DESC], n=5), top([REVENUE_DESC], n=10)),
    KeyCase("calc 유무", calc(), calc(SHARE)),
    KeyCase("이은 calc 유무", calc(SHARE), calc(SHARE, RUNNING)),
    KeyCase("이은 calc 종류", calc(SHARE, RUNNING), calc(SHARE, CHANGE)),
    KeyCase("calc 내용", calc(CHANGE), calc(CHANGE | {"output": "pct_change"})),
    KeyCase("share.within이 가리킨 차원",
            calc(SHARE | {"within": ["a"]}, dimensions=[dict(MONTH, name="a"), dict(YEAR, name="b")]),
            calc(SHARE | {"within": ["b"]}, dimensions=[dict(MONTH, name="a"), dict(YEAR, name="b")])),
    KeyCase("calc의 minus 지표", calc(MINUS), calc(MINUS | {"metric": "payment_amount"})),
    KeyCase("calc의 minus 절댓값", calc(MINUS), calc(MINUS | {"absolute": True})),
    KeyCase("in 값", BY_MONTH | {"filters": [STATE | {"op": "in", "value": ["SP", "RJ"]}]},
            BY_MONTH | {"filters": [STATE | {"op": "in", "value": ["SP", "MG"]}]}),
    KeyCase("지표 필터의 minus 유무", metric_condition({}),
            metric_condition({"minus": {"metric": "order_total_amount"}})),
    KeyCase("지표 필터의 minus 지표", metric_condition({"minus": {"metric": "order_total_amount"}}),
            metric_condition({"minus": {"metric": "product_amount"}})),
    KeyCase("차원 조건 유무", two_grains("a", "b", {}), month_condition("a", "b", "a", "2018-01-01")),
    KeyCase("차원 조건의 값", month_condition("a", "b", "a", "2018-01-01"),
            month_condition("a", "b", "a", "2018-02-01")),
    KeyCase("차원 조건이 가리킨 차원", month_condition("a", "b", "a", "2018-01-01"),
            month_condition("a", "b", "b", "2018-01-01")),
    KeyCase("limit의 order_by 방향", top([REVENUE_DESC]), top([REVENUE_DESC | {"direction": "asc"}])),
    KeyCase("limit의 order_by 순서", top([REVENUE_DESC, {"by": "purchase_date"}]),
            top([{"by": "purchase_date"}, REVENUE_DESC])),
    KeyCase("limit의 order_by가 가리킨 지표", two_windows("a", "b", "a"), two_windows("a", "b", "b")),
]


@pytest.mark.parametrize("case", SAME_MEANING, ids=lambda case: case.label)
def test_match_key_is_equal_for_same_meaning(case: KeyCase) -> None:
    for ir in (case.left, case.right):
        IR.model_validate(ir)
    assert match_key(case.left) == match_key(case.right)


@pytest.mark.parametrize("case", DIFFERENT_MEANING, ids=lambda case: case.label)
def test_match_key_differs_for_different_meaning(case: KeyCase) -> None:
    for ir in (case.left, case.right):
        IR.model_validate(ir)
    assert match_key(case.left) != match_key(case.right)


class ExtendedMetricRef(MetricRef):
    new_field: int = 0


class ExtendedDimensionRef(DimensionRef):
    new_field: int = 0


def test_match_key_compares_new_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    extended = create_model(
        "ExtendedIR", __base__=IR, metrics=(list[ExtendedMetricRef], ...),
        dimensions=(list[ExtendedDimensionRef], []), new_field=(int, 0),
    )
    monkeypatch.setitem(globals(), "IR", extended)
    changed: list[Item] = [
        BY_MONTH | {"new_field": 1},
        BY_MONTH | {"metrics": [{"id": "product_amount", "new_field": 1}]},
        BY_MONTH | {"dimensions": [MONTH | {"new_field": 1}, CATEGORY]},
    ]
    assert [ir for ir in changed if match_key(ir) == match_key(BY_MONTH)] == []


@pytest.mark.parametrize("name", SETS)
def test_each_set_covers_every_ir_form_and_kind(name: str) -> None:
    rows = SETS[name]
    forms = set().union(*(ir_forms(IR.model_validate(ir)) for row in rows for ir in row["ir"]))
    assert set().union(*listed_forms().values()) - forms == set()
    assert {row["kind"] for row in rows} == {"normal", "ambiguous", "reject"}


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_gold_ranges_end_on_next_day(pair: Pair) -> None:
    assert month_end_ranges(pair.ir) == []


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_gold_ir_fits_ontology(pair: Pair) -> None:
    ir = IR.model_validate(pair.ir)
    if missing_ids([ir], ONTOLOGY):
        pytest.skip("온톨로지에 없는 id를 쓴다")
    checks = [ir_params_problems, ir_calc_problems, ir_order_problems, ir_per_problems, ir_value_problems]
    assert [problem for check in checks for problem in check(ir, ONTOLOGY)] == []
