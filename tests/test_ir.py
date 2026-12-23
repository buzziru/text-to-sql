import json
import re
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from pydantic import ValidationError

from text_to_sql.ir import (
    IR,
    Change,
    DimensionFilter,
    DimensionRef,
    Filter,
    Having,
    MetricFilter,
    Minus,
    Scalar,
    SegmentFilter,
    TimeRangeFilter,
)
from text_to_sql.ir_forms import BASIC, ir_forms
from text_to_sql.ontology import load_ontology

type Item = dict[str, Any]
type Reference = tuple[str, str]

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / "docs" / "ir_questions.md"


LOADED = load_ontology()
KNOWN = {
    "time_grain": {
        f"{id_}/{grain}" for id_, item in LOADED.dimensions.items() for grain in item.get("time_grains", [])
    },
    "metric": LOADED.metrics.keys(),
    "dimension": LOADED.dimensions.keys(),
    "rule": LOADED.rules.keys(),
    "concept": LOADED.concepts.keys(),
}


def load_examples() -> list[Item]:
    text = QUESTIONS.read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", text, flags=re.DOTALL)
    return [json.loads(block) for block in blocks]


EXAMPLES = load_examples()


def referenced_ids(ir: IR) -> set[Reference]:
    """IR이 온톨로지에서 가리키는 id를 (종류, id) 쌍으로 모은다."""
    refs: set[Reference] = set()

    def dimension(ref: DimensionRef) -> None:
        if ref.id is not None:
            refs.add(("dimension", ref.id))
            if ref.grain is not None:
                refs.add(("time_grain", f"{ref.id}/{ref.grain}"))
        elif ref.elapsed is not None:
            refs.update({("dimension", ref.elapsed.start), ("dimension", ref.elapsed.end)})

    def condition(item: Filter) -> None:
        if isinstance(item, DimensionFilter):
            dimension(item.dimension)
        elif isinstance(item, TimeRangeFilter):
            refs.add(("dimension", item.dimension))
        elif isinstance(item, SegmentFilter):
            refs.add(("rule", item.rule))
        elif isinstance(item, MetricFilter):
            refs.update({("metric", item.metric), ("concept", item.per)})
            if item.minus is not None:
                refs.add(("metric", item.minus.metric))
            for inner in item.filters:
                condition(inner)

    for metric in ir.metrics:
        refs.add(("metric", metric.id))
        for calc in metric.calc:
            if isinstance(calc, Change):
                refs.add(("dimension", calc.time_dimension))
            elif isinstance(calc, Minus):
                refs.add(("metric", calc.metric))
    for ref in ir.dimensions:
        dimension(ref)
    for item in ir.filters:
        condition(item)
    for having in ir.having:
        if isinstance(having, Having):
            refs.add(("metric", having.metric))
    return refs


def test_every_question_has_an_example() -> None:
    text = QUESTIONS.read_text(encoding="utf-8")
    listed = re.findall(r"^\| (Q\d+) \|", text, flags=re.MULTILINE)
    example_ids = [example["id"] for example in EXAMPLES]
    assert len(example_ids) == len(set(example_ids))
    assert listed == example_ids


def parse_needs(needs: list[str]) -> set[Reference]:
    pairs = (item.partition(":") for item in needs)
    return {(kind, name) for kind, _, name in pairs}


def missing_ids(irs: list[IR]) -> set[Reference]:
    refs = {ref for ir in irs for ref in referenced_ids(ir)}
    return {(kind, name) for kind, name in refs if name not in KNOWN[kind]}


def needs_mismatch(irs: list[IR], needs: list[str]) -> dict[str, set[Reference]]:
    missing, listed = missing_ids(irs), parse_needs(needs)
    return {"needs에 없다": missing - listed, "needs에만 있다": listed - missing}


NO_MISMATCH = {"needs에 없다": set(), "needs에만 있다": set()}


@pytest.mark.parametrize("example", EXAMPLES, ids=[e["id"] for e in EXAMPLES])
def test_example_needs_list_exactly_the_missing_ids(example: Item) -> None:
    assert needs_mismatch([IR.model_validate(example["ir"])], example["needs"]) == NO_MISMATCH


EVERY_PLACE = {
    "metrics": [{"id": "m1", "calc": [{"type": "change", "time_dimension": "t1",
                                     "shift": 1, "unit": "year", "output": "previous"}]}],
    "dimensions": [{"id": "t1", "grain": "month"},
                   {"elapsed": {"start": "t2", "end": "t3", "unit": "day"}, "name": "e"}],
    "filters": [
        {"kind": "time_range", "dimension": "t4", "last": {"n": 1, "unit": "month"}},
        {"kind": "segment", "rule": "r1"},
        {"kind": "metric", "metric": "m2", "per": "c1", "op": ">", "value": 1,
         "filters": [{"kind": "dimension", "dimension": {"id": "d1"}, "op": "=", "value": "x"}]},
    ],
    "having": [{"metric": "m3", "op": ">", "value": 0}],
}

EVERY_PLACE_IDS = {
    ("metric", "m1"), ("metric", "m2"), ("metric", "m3"),
    ("dimension", "t1"), ("dimension", "t2"), ("dimension", "t3"),
    ("dimension", "t4"), ("dimension", "d1"), ("rule", "r1"), ("concept", "c1"),
    ("time_grain", "t1/month"),
}


def test_referenced_ids_cover_every_place() -> None:
    assert referenced_ids(IR.model_validate(EVERY_PLACE)) == EVERY_PLACE_IDS


def test_needs_mismatch_finds_both_sides() -> None:
    every_place = [IR.model_validate(EVERY_PLACE)]
    needs = sorted(f"{kind}:{name}" for kind, name in EVERY_PLACE_IDS)
    assert needs_mismatch(every_place, needs) == NO_MISMATCH
    assert needs_mismatch(every_place, [n for n in needs if n != "rule:r1"]) == {
        "needs에 없다": {("rule", "r1")}, "needs에만 있다": set()}
    known = [IR.model_validate({"metrics": [{"id": "order_count"}]})]
    assert needs_mismatch(known, ["metric:order_count"]) == {
        "needs에 없다": set(), "needs에만 있다": {("metric", "order_count")}}


METRIC = [{"id": "order_count"}]
STATE = {"id": "customer_state"}
MONTH = {"id": "purchase_date", "grain": "month"}
ELAPSED = {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}


def dimension_filter(dimension: Item, op: str, value: Scalar | list[Scalar] | None = None) -> Item:
    item = {"kind": "dimension", "dimension": dimension, "op": op}
    if value is not None:
        item["value"] = value
    return item


INVALID = {
    "지표가 없다": {"metrics": []},
    "모르는 필드": {"metrics": METRIC, "group_by": ["customer_state"]},
    "조건에 kind가 없다": {"metrics": METRIC, "filters": [{"rule": "repeat_customer"}]},
    "id와 elapsed를 함께 쓴다": {
        "metrics": METRIC, "dimensions": [{"id": "purchase_date", "elapsed": ELAPSED, "name": "e"}]},
    "id도 elapsed도 없다": {"metrics": METRIC, "filters": [dimension_filter({"grain": "month"}, "=", 1)]},
    "elapsed에 grain을 쓴다": {
        "metrics": METRIC, "dimensions": [{"elapsed": ELAPSED, "grain": "month", "name": "e"}]},
    "dimensions의 elapsed에 name이 없다": {"metrics": METRIC, "dimensions": [{"elapsed": ELAPSED}]},
    "bins가 오름차순이 아니다": {
        "metrics": METRIC, "dimensions": [{"id": "customer_purchase_count", "bins": [3, 2]}]},
    "bins가 비었다": {"metrics": METRIC, "dimensions": [{"id": "customer_purchase_count", "bins": []}]},
    "grain과 bins를 함께 쓴다": {
        "metrics": METRIC, "dimensions": [{"id": "purchase_date", "grain": "month", "bins": [1]}]},
    "조건에 bins를 쓴다": {
        "metrics": METRIC,
        "filters": [dimension_filter({"id": "customer_purchase_count", "bins": [2]}, ">", 1)]},
    "between에 값이 하나다": {"metrics": METRIC, "filters": [dimension_filter(STATE, "between", [1])]},
    "in에 빈 목록": {"metrics": METRIC, "filters": [dimension_filter(STATE, "in", [])]},
    "in에 값 하나": {"metrics": METRIC, "filters": [dimension_filter(STATE, "in", "SP")]},
    "is_null에 값": {"metrics": METRIC, "filters": [dimension_filter(STATE, "is_null", "SP")]},
    "=에 목록": {"metrics": METRIC, "filters": [dimension_filter(STATE, "=", ["SP"])]},
    "=에 값이 없다": {"metrics": METRIC, "filters": [dimension_filter(STATE, "=")]},
    "시간 범위에 날짜와 last를 함께 쓴다": {"metrics": METRIC, "filters": [{
        "kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01",
        "last": {"n": 3, "unit": "month"}}]},
    "시간 범위가 비었다": {"metrics": METRIC, "filters": [
        {"kind": "time_range", "dimension": "purchase_date"}]},
    "start가 end보다 늦다": {"metrics": METRIC, "filters": [{
        "kind": "time_range", "dimension": "purchase_date", "start": "2018-02-01", "end": "2018-01-01"}]},
    "last가 0": {"metrics": METRIC, "filters": [
        {"kind": "time_range", "dimension": "purchase_date", "last": {"n": 0, "unit": "month"}}]},
    "지표 조건에 in": {"metrics": METRIC, "filters": [{
        "kind": "metric", "metric": "order_count", "per": "customer", "op": "in", "value": [1, 2]}]},
    "having에 in": {
        "metrics": METRIC, "dimensions": [STATE],
        "having": [{"metric": "order_count", "op": "in", "value": [1, 2]}]},
    "참조 이름이 겹친다": {"metrics": METRIC, "dimensions": [MONTH, {"id": "purchase_date", "grain": "year"}]},
    "지표와 차원의 참조 이름이 겹친다": {
        "metrics": [{"id": "order_count", "name": "customer_state"}], "dimensions": [STATE]},
    "order_by가 모르는 이름": {"metrics": METRIC, "order_by": [{"by": "product_revenue"}]},
    "limit에 order_by가 없다": {"metrics": METRIC, "dimensions": [STATE], "limit": {"n": 3}},
    "limit.n이 0": {
        "metrics": METRIC, "dimensions": [STATE],
        "order_by": [{"by": "order_count"}], "limit": {"n": 0}},
    "limit.per가 모르는 이름": {
        "metrics": METRIC, "dimensions": [STATE, MONTH],
        "order_by": [{"by": "order_count"}], "limit": {"n": 3, "per": ["product_category"]}},
    "limit.per가 차원을 모두 덮는다": {
        "metrics": METRIC, "dimensions": [STATE],
        "order_by": [{"by": "order_count"}], "limit": {"n": 3, "per": ["customer_state"]}},
    "share.within이 모르는 이름": {
        "metrics": [{"id": "order_count", "calc": [{"type": "share", "within": ["x"]}]}],
        "dimensions": [STATE, MONTH]},
    "share.within이 차원을 모두 덮는다": {
        "metrics": [{"id": "order_count", "calc": [{"type": "share", "within": ["customer_state"]}]}],
        "dimensions": [STATE]},
    "차원 없이 share": {"metrics": [{"id": "order_count", "calc": [{"type": "share"}]}]},
    "share 앞에 계산이 있다": {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "running_total", "along": "purchase_date"}, {"type": "share"}]}],
        "dimensions": [MONTH]},
    "calc가 셋": {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "share"}, {"type": "minus", "metric": "customer_count"},
            {"type": "running_total", "along": "purchase_date"}]}],
        "dimensions": [MONTH]},
    "having.dimension이 모르는 이름": {
        "metrics": METRIC, "dimensions": [STATE],
        "having": [{"dimension": "purchase_date", "op": "=", "value": "SP"}]},
    "having의 차원 조건에 값이 없다": {
        "metrics": METRIC, "dimensions": [STATE], "having": [{"dimension": "customer_state", "op": "="}]},
    "running_total.along이 요일": {
        "metrics": [{"id": "order_count", "calc": [{"type": "running_total", "along": "purchase_date"}]}],
        "dimensions": [{"id": "purchase_date", "grain": "day_of_week"}]},
    "running_total.along이 모르는 이름": {
        "metrics": [{"id": "order_count", "calc": [{"type": "running_total", "along": "purchase_date"}]}],
        "dimensions": [STATE]},
    "change.shift가 0": {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 0, "unit": "month",
            "output": "previous"}]}],
        "dimensions": [MONTH]},
    "change의 시간 범위에 끝이 없다": {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year",
            "output": "previous"}]}],
        "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01"}]},
    "between의 하한이 상한보다 크다": {
        "metrics": METRIC, "filters": [dimension_filter({"id": "order_total_amount"}, "between", [100, 10])]},
    "between의 하한이 상한보다 큰 int와 float": {
        "metrics": METRIC, "filters": [dimension_filter({"id": "order_total_amount"}, "between", [100, 10.5])]},
    "between에 수와 문자열을 섞는다": {
        "metrics": METRIC, "filters": [dimension_filter({"id": "order_total_amount"}, "between", [10, "100"])]},
    "moving_average.along이 시간 차원이 아니다": {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "moving_average", "along": "customer_state", "n": 3}]}],
        "dimensions": [STATE]},
    "moving_average.n이 1": {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "moving_average", "along": "purchase_date", "n": 1}]}],
        "dimensions": [MONTH]},
    "order_by에 같은 이름이 두 번": {
        "metrics": METRIC, "dimensions": [STATE],
        "order_by": [{"by": "order_count"}, {"by": "order_count", "direction": "desc"}]},
    "limit.per에 같은 이름이 두 번": {
        "metrics": METRIC, "dimensions": [STATE, MONTH],
        "order_by": [{"by": "order_count"}], "limit": {"n": 3, "per": ["customer_state", "customer_state"]}},
    "change의 시간 차원이 어디에도 없다": {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year",
            "output": "previous"}]}],
        "dimensions": [STATE]},
    "change의 시간 차원이 요일": {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
            "output": "previous"}]}],
        "dimensions": [{"id": "purchase_date", "grain": "day_of_week"}]},
    "change의 시간 차원이 두 번": {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
            "output": "previous"}]}],
        "dimensions": [MONTH, {"id": "purchase_date", "grain": "year", "name": "year"}]},
    "차원 없이 having": {"metrics": METRIC, "having": [{"metric": "order_count", "op": ">", "value": 1}]},
    "차원 없이 totals": {"metrics": METRIC, "totals": "all"},
}


@pytest.mark.parametrize("ir", INVALID.values(), ids=INVALID.keys())
def test_invalid_ir_is_rejected(ir: Item) -> None:
    with pytest.raises(ValidationError):
        IR.model_validate(ir)


class GrainUnit(NamedTuple):
    grain: str
    unit: str
    allowed: bool


@pytest.mark.parametrize("case", [
    GrainUnit("day", "month", True),
    GrainUnit("week", "week", True),
    GrainUnit("week", "month", False),
    GrainUnit("month", "year", True),
    GrainUnit("month", "day", False),
    GrainUnit("quarter", "quarter", True),
    GrainUnit("quarter", "month", False),
    GrainUnit("year", "quarter", False),
])
def test_change_unit_matches_grain(case: GrainUnit) -> None:
    ir = {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": case.unit,
            "output": "previous"}]}],
        "dimensions": [{"id": "purchase_date", "grain": case.grain}],
    }
    if case.allowed:
        IR.model_validate(ir)
    else:
        with pytest.raises(ValidationError):
            IR.model_validate(ir)


def test_between_leaves_string_order_to_the_database() -> None:
    IR.model_validate({"metrics": METRIC, "filters": [dimension_filter(STATE, "between", ["SP", "RJ"])]})


def test_running_total_along_elapsed() -> None:
    IR.model_validate({
        "metrics": [{"id": "product_revenue", "calc": [{"type": "running_total", "along": "months"}]}],
        "dimensions": [{"elapsed": ELAPSED, "name": "months"}],
    })


def test_json_schema_builds() -> None:
    """LLM 어댑터가 출력 스키마로 넘길 JSON 스키마를 만들 수 있어야 한다."""
    schema = IR.model_json_schema()
    assert {"MetricFilter", "Change", "DimensionRef"} <= schema["$defs"].keys()


def listed_forms() -> dict[str, set[str]]:
    section = QUESTIONS.read_text(encoding="utf-8").split("## 2.")[1].split("## 3.")[0]
    listed = {}
    for form, questions in re.findall(r"^\| ([^|]+?) \| (Q[^|]+?) \|", section, flags=re.MULTILINE):
        for part in questions.split(", "):
            first, _, last = part.partition("~")
            start = int(first[1:])
            for n in range(start, int(last[1:] if last else start) + 1):
                listed.setdefault(f"Q{n:02d}", set()).add(form)
    return listed


def test_ir_forms_match_section_2() -> None:
    listed = listed_forms()
    for example in EXAMPLES:
        forms = ir_forms(IR.model_validate(example["ir"])) - {BASIC}
        assert forms == listed.get(example["id"], set()), example["id"]
