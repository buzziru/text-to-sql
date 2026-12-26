import json
import re
from typing import Any, NamedTuple

import pytest
from ir_checks import NO_MISMATCH, QUESTIONS, listed_forms, month_end_ranges, needs_mismatch
from pydantic import ValidationError
from rule_sql import LOADED

from text_to_sql.ir import (
    IR,
    Divide,
    MetricRef,
    Scalar,
)
from text_to_sql.ir_forms import BASIC, ir_forms
from text_to_sql.validate import ir_order_problems, referenced_ids

type Item = dict[str, Any]





def load_examples() -> list[Item]:
    text = QUESTIONS.read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", text, flags=re.DOTALL)
    return [json.loads(block) for block in blocks]


EXAMPLES = load_examples()


def test_month_end_ranges_finds_inclusive_end() -> None:
    def nested(end: str) -> Item:
        time_range = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": end}
        return {"filters": [{"kind": "metric", "filters": [time_range]}]}

    assert month_end_ranges(nested("2017-12-31")) == ["2017-12-31"]
    assert month_end_ranges(nested("2018-01-01")) == []


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example["id"])
def test_example_ranges_end_on_next_day(example: Item) -> None:
    assert month_end_ranges(example) == []


def test_every_question_has_an_example() -> None:
    text = QUESTIONS.read_text(encoding="utf-8")
    listed = re.findall(r"^\| (Q\d+) \|", text, flags=re.MULTILINE)
    example_ids = [example["id"] for example in EXAMPLES]
    assert len(example_ids) == len(set(example_ids))
    assert listed == example_ids


@pytest.mark.parametrize("example", EXAMPLES, ids=[e["id"] for e in EXAMPLES])
def test_example_needs_list_exactly_the_missing_ids(example: Item) -> None:
    assert needs_mismatch([IR.model_validate(example["ir"])], example["needs"]) == NO_MISMATCH


WITH_METRICS = [e for e in EXAMPLES if not any(need.startswith("metric:") for need in e["needs"])]


@pytest.mark.parametrize("example", WITH_METRICS, ids=[e["id"] for e in WITH_METRICS])
def test_example_counts_the_orders_it_looks_at(example: Item) -> None:
    assert list(ir_order_problems(IR.model_validate(example["ir"]), LOADED)) == []


EVERY_PLACE = {
    "metrics": [
        {"id": "m1", "calc": [{"type": "change", "time_dimension": "t1",
                               "shift": 1, "unit": "year", "output": "previous"}]},
        {"id": "m4", "split_by": {"t1": "t5"}, "filters": [{"kind": "segment", "rule": "r2"}],
         "calc": [{"type": "minus", "metric": "m5", "split_by": {"t1": "t6"},
                   "filters": [{"kind": "segment", "rule": "r3"}]}]},
        {"id": "m6", "each": {"dimension": "t4", "grain": "day", "stat": "avg"},
         "calc": [{"type": "divide", "metric": "m7", "each": {"dimension": "t4", "grain": "week", "stat": "avg"},
                   "filters": [{"kind": "segment", "rule": "r4"}]}]},
        {"aggregate": "avg", "per": "c3", "of": {"elapsed": {"start": "t7", "end": "t8", "unit": "day"}}, "name": "v"},
        {"aggregate": "max", "per": "c4", "of": {"id": "d2"}, "name": "w"},
        {"aggregate": "median", "per": ["c5", "c6"], "name": "x", "of": {
            "metric": "m9", "filters": [{"kind": "segment", "rule": "r6"}],
            "divide": {"metric": "m10", "filters": [{"kind": "segment", "rule": "r7"}]}}},
        {"aggregate": "avg", "per": "c5", "name": "y", "of": {
            "metric": {"aggregate": "max", "per": "c7", "of": {"id": "d3"}}}},
        {"id": "m11", "top": {"per": "c8", "n": 3}},
    ],
    "dimensions": [{"id": "t1", "grain": "month"},
                   {"elapsed": {"start": "t2", "end": "t3", "unit": "day"}, "name": "e"},
                   {"metric": "m8", "per": "c2", "name": "n", "filters": [{"kind": "segment", "rule": "r5"}]}],
    "filters": [
        {"kind": "time_range", "dimension": "t4", "last": {"n": 1, "unit": "month"}},
        {"kind": "segment", "rule": "r1"},
        {"kind": "metric", "metric": "m2", "per": "c1", "op": ">", "value": 1,
         "filters": [{"kind": "dimension", "dimension": {"id": "d1"}, "op": "=", "value": "x"}]},
    ],
    "having": [{"metric": "m3", "op": ">", "value": 0}],
}

EVERY_PLACE_IDS = {
    *(("metric", f"m{n}") for n in range(1, 12)),
    *(("dimension", f"t{n}") for n in range(1, 9)),
    *(("rule", f"r{n}") for n in range(1, 8)),
    *(("dimension", f"d{n}") for n in range(1, 4)), *(("concept", f"c{n}") for n in range(3, 9)),
    ("per", "c1"), ("per", "c2"),
    ("time_grain", "t1/month"), ("time_grain", "t5/month"), ("time_grain", "t6/month"),
    ("time_grain", "t4/day"), ("time_grain", "t4/week"),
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


YEAR = {"id": "purchase_date", "grain": "year"}
YEARS = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
NEXT_YEAR = YEARS | {"start": "2018-01-01", "end": "2019-01-01"}
FIRST_2017 = YEARS | {"dimension": "first_purchase_date"}
LATE = {"kind": "segment", "rule": "late_delivery"}
SELLERS = {"metric": "seller_count", "per": "order", "name": "sellers"}
CATEGORY = {"id": "product_category"}
SCORE = {"id": "review_score"}
SELLER_SIDE = {"id": "order_count", "name": "b", "split_by": {"customer_state": "seller_state"}}


def each(grain: str) -> Item:
    return {"dimension": "purchase_date", "grain": grain, "stat": "avg"}


def dimension_filter(dimension: Item, op: str, value: Scalar | list[Scalar] | None = None) -> Item:
    item = {"kind": "dimension", "dimension": dimension, "op": op}
    if value is not None:
        item["value"] = value
    return item


BED = dimension_filter(CATEGORY, "=", "bed_bath_table")
TOYS = dimension_filter(CATEGORY, "=", "toys")
HAS_ITEM = {"kind": "metric", "metric": "order_item_count", "per": "order", "op": ">=", "value": 1}
HAS_ORDER = {"kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 1}
CANCELED = dimension_filter({"id": "order_status"}, "=", "canceled")
SP = dimension_filter(STATE, "=", "SP")
RJ = dimension_filter(STATE, "=", "RJ")
ALL_ORDERS = {"id": "order_count", "orders": "all"}


def divide(metric: str, **fields: str | list[Item] | dict[str, None]) -> Item:
    return {"type": "divide", "metric": metric} | fields


def minus(metric: str, **fields: str | list[Item] | dict[str, None]) -> Item:
    return {"type": "minus", "metric": metric} | fields


DELIVERY_DAYS = {"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "day"}}
CITY_COUNT: Item = {"aggregate": "count_distinct", "per": "order", "of": {"id": "customer_city"}}
AVERAGE_DAYS: Item = {"aggregate": "avg", "per": "order", "of": DELIVERY_DAYS, "name": "days"}
VALUE_AS_IS = "집계할 값에는 bins와 grain을 쓰지 않는다"


def without(item: Item, key: str) -> Item:
    return {name: value for name, value in item.items() if name != key}


ORDERS_DIFFER = "나누어질 지표와 나눌 지표의 orders가 다르다"
ONLY_DIVISOR = "나눌 지표에만 조건을 건 차원이 있다"


class Invalid(NamedTuple):
    message: str
    ir: Item


SPREAD: dict[str, Any] = {
    "metrics": [{"id": "order_count"}],
    "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "customer_state"}],
    "spread": {"dimension": "customer_state", "n": 3},
}
PAIR = {"pair": "product_category", "name": "category"}
INVALID = {
    "묶음마다 구한 비중을 전체에서 누적": Invalid(
        "within을 적은 share 뒤에 쓰지 않는다",
        {"metrics": [{"id": "order_count", "calc": [
            {"type": "share", "within": ["purchase_date"]}, {"type": "running_total", "largest_first": True}]}],
         "dimensions": [STATE, {"id": "purchase_date", "grain": "month"}]}),
    "서로 다른 순서로 쌓은 값을 뺌": Invalid(
        "largest_first 뒤에 minus를 쓰지 않는다",
        {"metrics": [{"id": "product_amount", "calc": [
            {"type": "running_total", "largest_first": True}, {"type": "minus", "metric": "freight_amount"}]}],
         "dimensions": [STATE]}),
    "누적의 차원과 큰 순서를 함께 적음": Invalid(
        "running_total에는 along과 largest_first 가운데 하나만 적는다",
        {"metrics": [{"id": "order_count", "calc": [
            {"type": "running_total", "along": "customer_state", "largest_first": True}]}], "dimensions": [STATE]}),
    "누적의 순서를 적지 않음": Invalid(
        "running_total에는 along과 largest_first 가운데 하나만 적는다",
        {"metrics": [{"id": "order_count", "calc": [{"type": "running_total"}]}], "dimensions": [STATE]}),
    "차원 없이 큰 순서로 누적": Invalid(
        "running_total은 결과를 차원으로 나눌 때만 쓴다",
        {"metrics": [{"id": "order_count", "calc": [{"type": "running_total", "largest_first": True}]}]}),
    "판매자 주의 짝": Invalid("'product_category', 'product' or 'seller'", {
        "metrics": [{"id": "order_count"}], "dimensions": [{"pair": "seller_state", "name": "state"}]}),
    "짝이 둘": Invalid("짝으로 나누는 차원은 하나만", {
        "metrics": [{"id": "order_count"}], "dimensions": [PAIR, {"pair": "seller", "name": "seller"}]}),
    "짝의 둘째 열과 이름이 같은 지표": Invalid("짝의 둘째 열 이름", {
        "metrics": [{"id": "order_count", "name": "category_2"}], "dimensions": [PAIR]}),
    "짝의 순위": Invalid("share 말고 다른 calc", {
        "metrics": [{"id": "order_count", "calc": [{"type": "rank"}]}], "dimensions": [PAIR]}),
    "짝을 이룰 차원이 같은 짝": Invalid("다른 차원을 적는다", {
        "metrics": [{"id": "order_count"}], "dimensions": [{**PAIR, "same": [PAIR["pair"]]}]}),
    "열로 놓을 차원이 없음": Invalid("열로 놓을 수 있는 IR의 차원이 아니다", {
        **SPREAD, "spread": {"dimension": "seller_state"}}),
    "행에 남을 차원이 없는 교차표": Invalid("행에 남을 차원이 하나 이상", {
        **SPREAD, "dimensions": [{"id": "customer_state"}]}),
    "지표가 둘인 교차표": Invalid("지표 하나만", {
        **SPREAD, "metrics": [{"id": "order_count"}, {"id": "customer_count"}]}),
    "limit이 있는 교차표": Invalid("limit이나 totals와", {
        **SPREAD, "order_by": [{"by": "purchase_date"}], "limit": {"n": 3}}),
    "합계가 있는 교차표": Invalid("limit이나 totals와", {**SPREAD, "totals": "all"}),
    "분모가 되는 행을 having으로 고른 교차표": Invalid("having으로 고르지 않는다", {
        **SPREAD, "metrics": [{"id": "order_count", "calc": [{"type": "share", "within": ["customer_state"]}]}],
        "having": [{"dimension": "purchase_date", "op": "=", "value": "2017-01"}]}),
    "행에 짝이 남는 교차표": Invalid("짝으로 나누지 않아야", {**SPREAD, "dimensions": [*SPREAD["dimensions"], PAIR]}),
    "열로 놓은 차원으로 정렬한 교차표": Invalid("행에 남은 차원으로만", {
        **SPREAD, "order_by": [{"by": "customer_state"}]}),
    "지표로 정렬한 교차표": Invalid("행에 남은 차원으로만", {**SPREAD, "order_by": [{"by": "order_count"}]}),
    "열로 놓을 차원을 묶은 교차표": Invalid("split_by를 쓰지 않는다", {
        **SPREAD, "metrics": [
            {"id": "customer_count", "hidden": True}, {"id": "order_count", "split_by": {"customer_state": None}}],
        "having": [{"metric": "customer_count", "op": ">", "value": 1}]}),
    "다른 행을 본 값으로 고른 행끼리의 순위": Invalid("after_having을 함께 쓰지 않는다", {
        "metrics": [
            {"id": "order_count", "name": "place", "calc": [{"type": "rank", "after_having": True}]},
            {"id": "order_count", "name": "other", "calc": [{"type": "rank"}]}],
        "dimensions": [{"id": "customer_state"}], "having": [{"column": "other", "op": "<=", "value": 5}]}),
    "짝으로 나눈 월평균": Invalid("share 말고 다른 calc와 each, split_by", {
        "metrics": [{"id": "order_count", "each": {"dimension": "purchase_date", "grain": "month", "stat": "avg"}}],
        "dimensions": [PAIR]}),
    "지표 하나만 짝으로 나눔": Invalid("share 말고 다른 calc와 each, split_by", {
        "metrics": [{"id": "order_count", "split_by": {"category": None}}], "dimensions": [PAIR]}),
    "짝으로 나눈 차원값의 집계": Invalid("share 말고 다른 calc와 each, split_by", {
        "metrics": [{"aggregate": "avg", "of": {"id": "review_score"}, "per": "order", "name": "score"}],
        "dimensions": [PAIR]}),
    "짝의 합계 행": Invalid("totals와 개체별 집계 차원", {
        "metrics": [{"id": "order_count"}], "dimensions": [PAIR], "totals": "all"}),
    "짝과 개체별 집계 차원": Invalid("totals와 개체별 집계 차원", {
        "metrics": [{"id": "order_count"}],
        "dimensions": [PAIR, {"metric": "seller_count", "per": "order", "name": "sellers"}]}),
    "짝에 거는 having": Invalid("짝으로 나누는 차원에는 having을", {
        "metrics": [{"id": "order_count"}], "dimensions": [PAIR],
        "having": [{"dimension": "category", "op": "=", "value": "toys"}]}),
    "나눌 지표와 뺄 지표의 split_by를 합치면 같은 차원이 두 번 든다": Invalid(
        "내용이 같은 차원이 두 번 있다",
        {
            "metrics": [{"id": "payment_amount", "calc": [
                {"type": "divide", "metric": "order_count", "split_by": {"customer_state": "product_category"}},
                {"type": "minus", "metric": "product_amount", "split_by": {"seller_state": "product_category"}},
            ]}],
            "dimensions": [{"id": "customer_state"}, {"id": "seller_state"}],
        }),
    "개체별 지표 조건의 값이 문자열이다": Invalid(
        "Input should be a valid integer", {"metrics": METRIC, "filters": [HAS_ITEM | {"value": "2"}]}),
    "개체별 지표 조건의 값이 참이다": Invalid(
        "Input should be a valid integer", {"metrics": METRIC, "filters": [HAS_ITEM | {"value": True}]}),
    "having의 값이 문자열이다": Invalid(
        "Input should be a valid integer",
        {"metrics": METRIC, "dimensions": [STATE], "having": [{"metric": "order_count", "op": ">", "value": "2"}]}),
    "지표 열 조건의 값이 문자열이다": Invalid(
        "Input should be a valid integer",
        {"metrics": METRIC, "dimensions": [STATE], "having": [{"column": "order_count", "op": ">", "value": "2"}]}),
    "지표가 없다": Invalid("metrics\n  List should have at least 1 item after validation, not 0", {"metrics": []}),
    "모르는 필드": Invalid(
        "group_by\n  Extra inputs are not permitted",
        {"metrics": METRIC, "group_by": ["customer_state"]}),
    "조건에 kind가 없다": Invalid(
        "Unable to extract tag using discriminator 'kind'",
        {"metrics": METRIC, "filters": [{"rule": "repeat_customer"}]}),
    "per에 같은 개체를 두 번 적는다": Invalid(
        "per에 같은 개체를 두 번 적지 않는다",
        {"metrics": METRIC, "filters": [HAS_ITEM | {"per": ["order", "order"]}]}),
    "id와 elapsed를 함께 쓴다": Invalid(
        "id와 elapsed 가운데 하나만 쓴다",
        {
        "metrics": METRIC, "dimensions": [{"id": "purchase_date", "elapsed": ELAPSED, "name": "e"}]}),
    "id도 elapsed도 없다": Invalid(
        "id와 elapsed 가운데 하나만 쓴다",
        {"metrics": METRIC, "filters": [dimension_filter({"grain": "month"}, "=", 1)]}),
    "결과 차원의 이름을 filters에 적는다": Invalid(
        "고르는 조건은 having에 적는다",
        {"metrics": METRIC, "filters": [dimension_filter({"name": "top"}, "=", True)]}),
    "시간 단위로 잰 기간으로 결과를 나눈다": Invalid(
        "소수까지 잰 시간이라 결과를 나누지 못한다",
        {"metrics": METRIC, "dimensions": [{"elapsed": ELAPSED | {"unit": "hour"}, "name": "e"}]}),
    "smallest_first를 ntile 없이 쓴다": Invalid(
        "smallest_first는 ntile과 함께만 쓴다",
        {"metrics": METRIC, "dimensions": [
            {"metric": "order_count", "per": "seller", "top_percent": 10, "smallest_first": True, "name": "e"}]}),
    "elapsed에 grain을 쓴다": Invalid(
        "elapsed에는 grain을 쓰지 않는다",
        {
        "metrics": METRIC, "dimensions": [{"elapsed": ELAPSED, "grain": "month", "name": "e"}]}),
    "dimensions의 elapsed에 name이 없다": Invalid(
        "dimensions의 elapsed 차원에는 참조할 name을 붙인다",
        {"metrics": METRIC, "dimensions": [{"elapsed": ELAPSED}]}),
    "bins가 오름차순이 아니다": Invalid(
        "bins는 비어 있지 않은 오름차순 경계 목록이다",
        {
        "metrics": METRIC, "dimensions": [{"id": "purchase_date_count", "bins": [3, 2]}]}),
    "bins가 비었다": Invalid(
        "bins는 비어 있지 않은 오름차순 경계 목록이다",
        {"metrics": METRIC, "dimensions": [{"id": "purchase_date_count", "bins": []}]}),
    "grain과 bins를 함께 쓴다": Invalid(
        "grain과 bins를 함께 쓰지 않는다",
        {
        "metrics": METRIC, "dimensions": [{"id": "purchase_date", "grain": "month", "bins": [1]}]}),
    "조건에 bins를 쓴다": Invalid(
        "조건에는 bins를 쓰지 않는다",
        {
        "metrics": METRIC,
        "filters": [dimension_filter({"id": "purchase_date_count", "bins": [2]}, ">", 1)]}),
    "between에 값이 하나다": Invalid(
        "between의 value는 [하한, 상한] 두 값이다",
        {"metrics": METRIC, "filters": [dimension_filter(STATE, "between", [1])]}),
    "in에 빈 목록": Invalid(
        "in의 value는 값이 하나 이상 든 목록이다",
        {"metrics": METRIC, "filters": [dimension_filter(STATE, "in", [])]}),
    "in에 값 하나": Invalid(
        "in의 value는 값이 하나 이상 든 목록이다",
        {"metrics": METRIC, "filters": [dimension_filter(STATE, "in", "SP")]}),
    "is_null에 값": Invalid(
        "is_null에는 value를 쓰지 않는다",
        {"metrics": METRIC, "filters": [dimension_filter(STATE, "is_null", "SP")]}),
    "=에 목록": Invalid(
        "=의 value는 값 하나다",
        {"metrics": METRIC, "filters": [dimension_filter(STATE, "=", ["SP"])]}),
    "=에 값이 없다": Invalid("=의 value는 값 하나다", {"metrics": METRIC, "filters": [dimension_filter(STATE, "=")]}),
    "시간 범위에 날짜와 last를 함께 쓴다": Invalid(
        "start·end와 last 가운데 한쪽만 쓴다",
        {"metrics": METRIC, "filters": [{
        "kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01",
        "last": {"n": 3, "unit": "month"}}]}),
    "시간 범위가 비었다": Invalid(
        "start·end와 last 가운데 한쪽만 쓴다",
        {"metrics": METRIC, "filters": [
        {"kind": "time_range", "dimension": "purchase_date"}]}),
    "start가 end보다 늦다": Invalid(
        "start는 end보다 앞이다",
        {"metrics": METRIC, "filters": [{
        "kind": "time_range", "dimension": "purchase_date", "start": "2018-02-01", "end": "2018-01-01"}]}),
    "last가 0": Invalid(
        "last.n\n  Input should be greater than or equal to 1",
        {"metrics": METRIC, "filters": [
        {"kind": "time_range", "dimension": "purchase_date", "last": {"n": 0, "unit": "month"}}]}),
    "지표 조건에 in": Invalid(
        "지표 조건에는 비교 연산자와 between만 쓴다",
        {"metrics": METRIC, "filters": [{
        "kind": "metric", "metric": "order_count", "per": "customer", "op": "in", "value": [1, 2]}]}),
    "having에 in": Invalid(
        "having에는 비교 연산자와 between만 쓴다",
        {
        "metrics": METRIC, "dimensions": [STATE],
        "having": [{"metric": "order_count", "op": "in", "value": [1, 2]}]}),
    "참조 이름이 겹친다": Invalid(
        "참조 이름이 겹친다: ['purchase_date']",
        {"metrics": METRIC, "dimensions": [MONTH, {"id": "purchase_date", "grain": "year"}]}),
    "지표와 차원의 참조 이름이 겹친다": Invalid(
        "참조 이름이 겹친다: ['customer_state']",
        {
        "metrics": [{"id": "order_count", "name": "customer_state"}], "dimensions": [STATE]}),
    "order_by가 모르는 이름": Invalid(
        "order_by.by 'product_amount'가 지표나 차원의 참조 이름이 아니다",
        {"metrics": METRIC, "order_by": [{"by": "product_amount"}]}),
    "limit에 order_by가 없다": Invalid(
        "limit에는 order_by가 있어야 결과가 정해진다",
        {"metrics": METRIC, "dimensions": [STATE], "limit": {"n": 3}}),
    "limit.n이 0": Invalid(
        "limit.n\n  Input should be greater than or equal to 1",
        {
        "metrics": METRIC, "dimensions": [STATE],
        "order_by": [{"by": "order_count"}], "limit": {"n": 0}}),
    "limit.per가 모르는 이름": Invalid(
        "limit.per에 IR의 차원이 아닌 이름이 있다: ['product_category']",
        {
        "metrics": METRIC, "dimensions": [STATE, MONTH],
        "order_by": [{"by": "order_count"}], "limit": {"n": 3, "per": ["product_category"]}}),
    "limit.per가 차원을 모두 덮는다": Invalid(
        "limit.per에는 IR의 차원 가운데 일부만 적는다",
        {
        "metrics": METRIC, "dimensions": [STATE],
        "order_by": [{"by": "order_count"}], "limit": {"n": 3, "per": ["customer_state"]}}),
    "share.within이 모르는 이름": Invalid(
        "share.within에 IR의 차원이 아닌 이름이 있다: ['x']",
        {
        "metrics": [{"id": "order_count", "calc": [{"type": "share", "within": ["x"]}]}],
        "dimensions": [STATE, MONTH]}),
    "share.within이 차원을 모두 덮는다": Invalid(
        "share.within에는 IR의 차원 가운데 일부만 적는다",
        {
        "metrics": [{"id": "order_count", "calc": [{"type": "share", "within": ["customer_state"]}]}],
        "dimensions": [STATE]}),
    "차원 없이 share": Invalid(
        "share는 결과를 차원으로 나눌 때만 쓴다",
        {"metrics": [{"id": "order_count", "calc": [{"type": "share"}]}]}),
    "running_total.along이 모르는 이름": Invalid(
        "running_total.along 'purchase_date'가 IR의 차원이 아니다",
        {
        "metrics": [{"id": "order_count", "calc": [{"type": "running_total", "along": "purchase_date"}]}],
        "dimensions": [STATE]}),
    "change.shift가 0": Invalid(
        "shift\n  Input should be greater than or equal to 1",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 0, "unit": "month",
            "output": "previous"}]}],
        "dimensions": [MONTH]}),
    "change의 시간 범위에 끝이 없다": Invalid(
        "change.time_dimension이 dimensions에도, 시작과 끝이 있는 시간 범위에도 없어 비교할 기간이 없다",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year",
            "output": "previous"}]}],
        "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01"}]}),
    "between의 하한이 상한보다 크다": Invalid(
        "between의 하한이 상한보다 크다",
        {
        "metrics": METRIC, "filters": [dimension_filter({"id": "order_total_amount"}, "between", [100, 10])]}),
    "between의 하한이 상한보다 큰 int와 float": Invalid(
        "between의 하한이 상한보다 크다",
        {
        "metrics": METRIC, "filters": [dimension_filter({"id": "order_total_amount"}, "between", [100, 10.5])]}),
    "between에 수와 문자열을 섞는다": Invalid(
        "between의 두 값은 모두 수이거나 모두 문자열이다",
        {
        "metrics": METRIC, "filters": [dimension_filter({"id": "order_total_amount"}, "between", [10, "100"])]}),
    "moving_average.along이 시간 차원이 아니다": Invalid(
        "moving_average.along에 쓸 수 없는 차원이다: customer_state",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "moving_average", "along": "customer_state", "n": 3}]}],
        "dimensions": [STATE]}),
    "moving_average.n이 1": Invalid(
        "moving_average.n\n  Input should be greater than or equal to 2",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "moving_average", "along": "purchase_date", "n": 1}]}],
        "dimensions": [MONTH]}),
    "order_by에 같은 이름이 두 번": Invalid(
        "order_by에 같은 이름이 두 번 있다",
        {
        "metrics": METRIC, "dimensions": [STATE],
        "order_by": [{"by": "order_count"}, {"by": "order_count", "direction": "desc"}]}),
    "limit.per에 같은 이름이 두 번": Invalid(
        "limit.per에 같은 이름이 두 번 있다",
        {
        "metrics": METRIC, "dimensions": [STATE, MONTH],
        "order_by": [{"by": "order_count"}], "limit": {"n": 3, "per": ["customer_state", "customer_state"]}}),
    "change의 시간 차원이 어디에도 없다": Invalid(
        "change.time_dimension이 dimensions에도, 시작과 끝이 있는 시간 범위에도 없어 비교할 기간이 없다",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year",
            "output": "previous"}]}],
        "dimensions": [STATE]}),
    "change로 비교할 시간 차원을 dimension 조건으로 좁힌다": Invalid(
        "change로 비교할 시간 차원의 기간은 time_range로, 보일 행은 having으로 적는다",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
            "output": "previous"}]}],
        "dimensions": [MONTH], "filters": [dimension_filter(MONTH, "=", "2018-03-01")]}),
    "change로 비교할 지표의 split_by 차원을 dimension 조건으로 좁힌다": Invalid(
        "change로 비교할 시간 차원의 기간은 time_range로, 보일 행은 having으로 적는다",
        {
        "metrics": [{"id": "order_count", "split_by": {"purchase_date": "delivered_date"},
                     "filters": [dimension_filter({"id": "delivered_date", "grain": "month"}, "in", ["2018-03-01"])],
                     "calc": [{"type": "change", "time_dimension": "delivered_date", "shift": 1, "unit": "month",
                               "output": "previous"}]}],
        "dimensions": [MONTH]}),
    "change로 비교할 행을 dimension 조건으로 뺀다": Invalid(
        "change로 비교할 시간 차원의 기간은 time_range로, 보일 행은 having으로 적는다",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
            "output": "previous"}]}],
        "dimensions": [MONTH], "filters": [dimension_filter(MONTH, "!=", "2018-03-01")]}),
    "일별 change에서 grain 없이 하루를 뺀다": Invalid(
        "change로 비교할 시간 차원의 기간은 time_range로, 보일 행은 having으로 적는다",
        {
        "metrics": [{"id": "review_count", "calc": [{
            "type": "change", "time_dimension": "review_created_date", "shift": 1, "unit": "day",
            "output": "previous"}]}],
        "dimensions": [{"id": "review_created_date", "grain": "day"}],
        "filters": [dimension_filter({"id": "review_created_date"}, "!=", "2018-03-10")]}),
    "나누지 않은 change에서 한 달을 뺀다": Invalid(
        "change로 비교할 시간 차원의 기간은 time_range로, 보일 행은 having으로 적는다",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year",
            "output": "previous"}]}],
        "filters": [
            {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"},
            dimension_filter(MONTH, "!=", "2018-03-01")]}),
    "나누지 않은 지표의 change에서 나눌 지표만 시간으로 나눈다": Invalid(
        "change를 하는 지표를 시간 차원으로 나누지 않았으면 나눌 지표도 그 차원으로 나누지 않는다",
        {
        "metrics": [{"id": "order_count", "split_by": {"purchase_date": None}, "calc": [
            {"type": "divide", "metric": "order_count"},
            {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year",
             "output": "previous"}]}],
        "dimensions": [MONTH],
        "filters": [{"kind": "time_range", "dimension": "purchase_date",
                     "start": "2018-01-01", "end": "2018-09-01"}]}),
    "change의 시간 차원이 요일": Invalid(
        "change는 day~year grain으로 나눈 시간 차원에만 쓴다",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
            "output": "previous"}]}],
        "dimensions": [{"id": "purchase_date", "grain": "day_of_week"}]}),
    "change의 시간 차원이 두 번": Invalid(
        "change.time_dimension이 dimensions에 두 번 있어 비교할 행이 정해지지 않는다",
        {
        "metrics": [{"id": "order_count", "calc": [{
            "type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
            "output": "previous"}]}],
        "dimensions": [MONTH, {"id": "purchase_date", "grain": "year", "name": "year"}]}),
    "차원 없이 having": Invalid(
        "having과 totals는 결과를 차원으로 나눌 때만 쓴다",
        {"metrics": METRIC, "having": [{"metric": "order_count", "op": ">", "value": 1}]}),
    "차원 없이 totals": Invalid(
        "having과 totals는 결과를 차원으로 나눌 때만 쓴다",
        {"metrics": METRIC, "totals": "all"}),
    "share 앞에 계산이 있다": Invalid(
        "calc는 하나만 쓰거나, share 뒤에 running_total, change, minus 가운데 하나를 잇거나",
        {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "running_total", "along": "purchase_date"}, {"type": "share"}]}],
        "dimensions": [MONTH]}),
    "calc가 셋": Invalid(
        "calc는 하나만 쓰거나, share 뒤에 running_total, change, minus 가운데 하나를 잇거나",
        {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "share"}, {"type": "minus", "metric": "customer_count"},
            {"type": "running_total", "along": "purchase_date"}]}],
        "dimensions": [MONTH]}),
    "모든 지표가 hidden": Invalid(
        "모든 지표가 hidden이라 결과에 낼 지표가 없다",
        {"metrics": [{"id": "order_count", "hidden": True}], "dimensions": [STATE],
         "order_by": [{"by": "order_count"}]}),
    "쓰지 않는 hidden": Invalid(
        "hidden인 지표를 order_by나 having에 쓰지 않았다: ['order_count']",
        {"metrics": [{"id": "customer_count"}, {"id": "order_count", "hidden": True}], "dimensions": [STATE]}),
    "having.dimension이 모르는 이름": Invalid(
        "having.dimension 'purchase_date'이 IR의 차원이 아니다",
        {
        "metrics": METRIC, "dimensions": [STATE],
        "having": [{"dimension": "purchase_date", "op": "=", "value": "SP"}]}),
    "having.dimension이 bins로 묶은 차원": Invalid(
        "having.dimension 'recency_days'은 bins로 묶어 비교할 값이 없다",
        {
        "metrics": METRIC, "dimensions": [{"id": "recency_days", "bins": [100]}],
        "having": [{"dimension": "recency_days", "op": ">", "value": 100}]}),
    "having의 차원 조건에 값이 없다": Invalid(
        "DimensionHaving]\n  Value error, =의 value는 값 하나다",
        {"metrics": METRIC, "dimensions": [STATE], "having": [{"dimension": "customer_state", "op": "="}]}),
    "share 뒤에 divide": Invalid(
        "calc는 하나만 쓰거나, share 뒤에 running_total, change, minus 가운데 하나를 잇거나",
        {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "share"}, {"type": "divide", "metric": "seller_count"}]}],
        "dimensions": [STATE]}),
    "moving_average 뒤에 minus": Invalid(
        "calc는 하나만 쓰거나, share 뒤에 running_total, change, minus 가운데 하나를 잇거나",
        {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "moving_average", "along": "purchase_date", "n": 3},
            {"type": "minus", "metric": "customer_count"}]}],
        "dimensions": [MONTH]}),
    "결과 행을 만들 지표가 없다": Invalid(
        "결과의 모든 차원으로 나누는 지표가 하나는 있어야 한다",
        {"metrics": [{"id": "order_count", "split_by": {"customer_state": None}}], "dimensions": [STATE]}),
    "split_by의 키가 모르는 이름": Invalid(
        "split_by의 'product_category'가 IR의 차원이 아니다. 키는 결과 차원의 이름, 값은 대신 쓸 차원이다",
        {
        "metrics": [*METRIC, {"id": "seller_count", "split_by": {"product_category": None}}],
        "dimensions": [STATE]}),
    "minus의 split_by 키가 모르는 이름": Invalid(
        "split_by의 'product_category'가 IR의 차원이 아니다. 키는 결과 차원의 이름, 값은 대신 쓸 차원이다",
        {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "minus", "metric": "customer_count", "split_by": {"product_category": None}}]}],
        "dimensions": [STATE]}),
    "each.grain이 요일": Invalid(
        "metrics.0.metric.each.grain\n  Input should be",
        {"metrics": [{"id": "order_count", "each": each("day_of_week")}], "filters": [YEARS]}),
    "having.column이 모르는 이름": Invalid(
        "having.column 'product_amount'이 IR의 지표가 아니다",
        {"metrics": METRIC, "dimensions": [STATE], "having": [{"column": "product_amount", "op": ">", "value": 1}]}),
    "having.dimension이 bins로 묶은 개체별 집계 차원": Invalid(
        "having.dimension 'sellers'은 bins로 묶어 비교할 값이 없다",
        {
        "metrics": METRIC, "dimensions": [SELLERS | {"bins": [2]}],
        "having": [{"dimension": "sellers", "op": ">", "value": 1}]}),
    "개체별 집계 차원의 bins가 오름차순이 아니다": Invalid(
        "EntityDimension]\n  Value error, bins는 비어 있지 않은 오름차순 경계 목록이다",
        {"metrics": METRIC, "dimensions": [SELLERS | {"bins": [3, 2]}]}),
    "top_percent가 100": Invalid(
        "top_percent의 경계는 0과 100 사이의 퍼센트다",
        {"metrics": METRIC, "dimensions": [SELLERS | {"top_percent": 100}]}),
    "top_percent의 경계가 내림차순": Invalid(
        "오름차순 경계 목록", {"metrics": METRIC, "dimensions": [SELLERS | {"top_percent": [20, 5]}]}),
    "each에 끝이 있는 시간 범위가 없다": Invalid(
        "시작과 끝이 있는 시간 범위가 없어 셀 기간이 정해지지 않는다",
        {
        "metrics": [{"id": "order_count", "each": {"dimension": "purchase_date", "grain": "month", "stat": "avg"}}],
        "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01"}]}),
    "나눌 지표의 each에 시간 범위가 없다": Invalid(
        "시작과 끝이 있는 시간 범위가 없어 셀 기간이 정해지지 않는다",
        {"metrics": [{"id": "order_count", "calc": [{
        "type": "divide", "metric": "order_count",
        "each": {"dimension": "purchase_date", "grain": "day", "stat": "avg"}}]}]}),
    "each의 달보다 작은 날짜로 나눈다": Invalid(
        "each의 month 기간이 통째로 들지 않는 단위로 나눈 결과다: purchase_date",
        {"metrics": [{"id": "order_count", "each": each("month")}],
         "dimensions": [{"id": "purchase_date", "grain": "day"}], "filters": [YEARS]}),
    "each의 주가 걸치는 달로 나눈다": Invalid(
        "each의 week 기간이 통째로 들지 않는 단위로 나눈 결과다: purchase_date",
        {"metrics": [{"id": "order_count", "each": each("week")}], "dimensions": [MONTH], "filters": [YEARS]}),
    "나누지 않은 차원으로 누적한다": Invalid(
        "split_by로 나누지 않은 차원이 있는 지표에는 running_total을 쓰지 않는다",
        {"metrics": [*METRIC, {"id": "order_count", "name": "b", "split_by": {"purchase_date": None},
                               "calc": [{"type": "running_total", "along": "purchase_date"}]}],
         "dimensions": [MONTH]}),
    "같은 차원을 적은 split_by로 같은 지표를 나눈다": Invalid(
        "같은 지표를 같은 조건으로 divide하면 늘 같은 값이다",
        {"metrics": [{"id": "order_count", "calc": [
            {"type": "divide", "metric": "order_count", "split_by": {"customer_state": "customer_state"}}]}],
         "dimensions": [STATE]}),
    "bins와 top_percent를 함께 쓴다": Invalid(
        "bins와 top_percent를 함께 쓰지 않는다",
        {"metrics": METRIC, "dimensions": [{
        "metric": "order_count", "per": "customer", "name": "n", "bins": [2], "top_percent": 10}]}),
    "ntile과 bins를 함께 쓴다": Invalid(
        "ntile은 bins, top_percent와 함께 쓰지 않는다",
        {"metrics": METRIC, "dimensions": [{
        "metric": "order_count", "per": "customer", "name": "n", "bins": [2], "ntile": 10}]}),
    "ntile과 top_percent를 함께 쓴다": Invalid(
        "ntile은 bins, top_percent와 함께 쓰지 않는다",
        {"metrics": METRIC, "dimensions": [{
        "metric": "order_count", "per": "customer", "name": "n", "top_percent": 10, "ntile": 10}]}),
    "ntile이 1": Invalid(
        "ntile\n  Input should be greater than or equal to 2",
        {"metrics": METRIC, "dimensions": [{"metric": "order_count", "per": "customer", "name": "n", "ntile": 1}]}),
    "같은 차원을 이름만 바꿔 두 번 적는다": Invalid(
        "내용이 같은 차원이 두 번 있다: ['a', 'b']",
        {"metrics": METRIC, "dimensions": [CATEGORY | {"name": "a"}, CATEGORY | {"name": "b"}]}),
    "같은 개체별 집계를 두 번 적는다": Invalid(
        "내용이 같은 차원이 두 번 있다: ['sellers', 'b']",
        {"metrics": METRIC, "dimensions": [SELLERS, SELLERS | {"name": "b"}]}),
    "split_by로 두 차원이 같아진다": Invalid(
        "내용이 같은 차원이 두 번 있다: ['customer_state', 'seller_state']",
        {"metrics": [*METRIC, {"id": "order_count", "name": "b", "split_by": {"customer_state": "seller_state"}}],
         "dimensions": [STATE, {"id": "seller_state"}]}),
    "뺄 지표의 split_by로 두 차원이 같아진다": Invalid(
        "내용이 같은 차원이 두 번 있다: ['customer_state', 'seller_state']",
        {"metrics": [{"id": "order_count", "calc": [
            {"type": "minus", "metric": "order_count", "split_by": {"customer_state": "seller_state"}}]}],
         "dimensions": [STATE, {"id": "seller_state"}]}),
    "한 차원이 두 값이다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [BED, TOYS]}),
    "in 목록이 겹치지 않는다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [BED, dimension_filter(CATEGORY, "in", ["toys", "auto"])]}),
    "고른 값을 다시 뺀다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [BED, dimension_filter(CATEGORY, "not_in", ["bed_bath_table", "toys"])]}),
    "IR의 조건과 지표의 조건이 어긋난다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": [*METRIC, {"id": "order_count", "name": "b", "filters": [TOYS]}], "filters": [BED]}),
    "개체별 지표 조건 안에서 어긋난다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [HAS_ITEM | {"filters": [BED, TOYS]}]}),
    "크기 범위가 겹치지 않는다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [dimension_filter(SCORE, ">=", 4), dimension_filter(SCORE, "<=", 2)]}),
    "경계를 뺀 범위가 비었다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [dimension_filter(SCORE, ">=", 4), dimension_filter(SCORE, "<", 4)]}),
    "고른 값이 범위 밖이다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [dimension_filter(SCORE, "=", 5), dimension_filter(SCORE, "between", [1, 3])]}),
    "빈 값이면서 크기를 비교한다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [dimension_filter(SCORE, "is_null"), dimension_filter(SCORE, "<", 4)]}),
    "빈 값이면서 빈 값이 아니다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [dimension_filter(SCORE, "is_null"), dimension_filter(SCORE, "is_not_null")]}),
    "빈 값이면서 수와 같다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "filters": [dimension_filter(SCORE, "is_null"), dimension_filter(SCORE, "=", 5)]}),
    "같은 지표로 나눈다": Invalid(
        "같은 지표를 같은 조건으로 divide하면 늘 같은 값이다",
        {"metrics": [{"id": "order_count", "calc": [{"type": "divide", "metric": "order_count"}]}]}),
    "같은 조건의 같은 지표를 뺀다": Invalid(
        "같은 지표를 같은 조건으로 minus하면 늘 같은 값이다",
        {"metrics": [*METRIC, {"id": "order_count", "name": "b", "filters": [LATE], "calc": [
            {"type": "minus", "metric": "order_count", "filters": [LATE]}]}]}),
    "비율에서 같은 비율을 뺀다": Invalid(
        "같은 지표를 같은 조건으로 minus하면 늘 같은 값이다",
        {"metrics": [{"id": "order_count", "calc": [
            {"type": "divide", "metric": "customer_count", "split_by": {"customer_state": None}},
            {"type": "minus", "metric": "order_count"}]}],
         "dimensions": [STATE]}),
    "개체별 집계 차원의 filters에 다른 개체의 지표 조건": Invalid(
        "개체마다 집계하는 값의 filters에는 개체별 지표 조건을 쓰지 않는다",
        {"metrics": METRIC, "dimensions": [SELLERS | {"filters": [HAS_ITEM | {"per": "customer"}]}]}),
    "개체별 집계 차원을 다른 차원으로 바꾼다": Invalid(
        "split_by의 'sellers'는 온톨로지 차원이 아니라",
        {"metrics": [*METRIC, {"id": "order_count", "name": "b", "split_by": {"sellers": "seller_state"}}],
         "dimensions": [SELLERS]}),
    "each의 시간 차원으로 잰 경과 기간으로 나눈다": Invalid(
        "each의 'purchase_date'로 잰 경과 기간으로는 결과를 나누지 못한다",
        {"metrics": [{"id": "order_count", "each": each("month")}],
         "dimensions": [{"elapsed": ELAPSED, "name": "e"}], "filters": [YEARS]}),
    "나누지 않은 지표에 share": Invalid(
        "split_by로 나누지 않은 차원이 있는 지표에는 share을 쓰지 않는다",
        {"metrics": [*METRIC, {"id": "order_count", "name": "b", "split_by": {"customer_state": None},
                               "calc": [{"type": "share"}]}],
         "dimensions": [STATE]}),
    "share 뒤에 나누지 않은 지표를 뺀다": Invalid(
        "다른 계산 뒤에 뺄 지표는 결과의 모든 차원으로 나눈다",
        {"metrics": [{"id": "order_count", "calc": [{"type": "share"}, {
            "type": "minus", "metric": "customer_count", "split_by": {"customer_state": None}}]}],
         "dimensions": [STATE]}),
    "top_percent 차원으로 누적한다": Invalid(
        "running_total.along에 쓸 수 없는 차원이다: sellers",
        {"metrics": [{"id": "order_count", "calc": [{"type": "running_total", "along": "sellers"}]}],
         "dimensions": [SELLERS | {"top_percent": 10}]}),
    "날짜 범위가 겹치지 않는다": Invalid(
        "겹치지 않는 날짜 범위를 함께 걸었다: purchase_date",
        {"metrics": METRIC, "filters": [YEARS, NEXT_YEAR]}),
    "IR과 지표의 날짜 범위가 겹치지 않는다": Invalid(
        "겹치지 않는 날짜 범위를 함께 걸었다: purchase_date",
        {"metrics": [*METRIC, {"id": "order_count", "name": "b", "filters": [NEXT_YEAR]}], "filters": [YEARS]}),
    "개체별 집계 차원 안에서 어긋난다": Invalid(
        "한 행이 함께 만족할 수 없는 조건이다",
        {"metrics": METRIC, "dimensions": [SELLERS | {"filters": [BED, TOYS]}]}),
    "나누어질 지표만 모든 주문을 센다": Invalid(
        ORDERS_DIFFER, {"metrics": [ALL_ORDERS | {"calc": [divide("customer_count")]}]}),
    "나눌 지표만 모든 주문을 센다": Invalid(
        ORDERS_DIFFER, {"metrics": [{"id": "order_count", "calc": [divide("order_count", orders="all")]}]}),
    "divide 뒤에 뺄 지표만 배송 완료 주문을 센다": Invalid(
        ORDERS_DIFFER,
        {"metrics": [ALL_ORDERS | {"calc": [
            divide("customer_count", orders="all"), minus("order_item_count")]}]}),
    "divide 뒤에 뺄 지표만 모든 주문을 센다": Invalid(
        ORDERS_DIFFER,
        {"metrics": [{"id": "order_count", "calc": [
            divide("customer_count"), minus("order_item_count", orders="all")]}]}),
    "나눌 지표에만 차원 조건을 건다": Invalid(
        f"{ONLY_DIVISOR}: ['customer_state']",
        {"metrics": [{"id": "product_amount", "calc": [divide("product_amount", filters=[SP])]}]}),
    "나눌 지표에만 시간 범위를 건다": Invalid(
        f"{ONLY_DIVISOR}: ['purchase_date']",
        {"metrics": [{"id": "order_count", "calc": [divide("customer_count", filters=[YEARS])]}]}),
    "나눌 지표에만 주문 상태를 건다": Invalid(
        f"{ONLY_DIVISOR}: ['order_status']",
        {"metrics": [ALL_ORDERS | {"calc": [divide("order_count", orders="all", filters=[CANCELED])]}]}),
    "나눌 지표에만 조건을 건 차원과 다른 차원으로 나눈다": Invalid(
        f"{ONLY_DIVISOR}: ['customer_state']",
        {"metrics": [{"id": "product_amount", "calc": [divide("product_amount", filters=[SP])]}],
         "dimensions": [MONTH]}),
    "divide 뒤에 뺄 지표에는 나눌 지표의 차원 조건이 없다": Invalid(
        f"{ONLY_DIVISOR}: ['customer_state']",
        {"metrics": [{"id": "order_count", "filters": [SP], "calc": [
            divide("customer_count", filters=[SP]), minus("order_item_count")]}]}),
    "차원값의 집계에 per가 없다": Invalid(
        ".per\n  Field required", {"metrics": [without(AVERAGE_DAYS, "per")]}),
    "차원값의 집계에 name이 없다": Invalid(
        ".name\n  Field required", {"metrics": [without(AVERAGE_DAYS, "name")]}),
    "집계할 수치 차원을 bins로 묶는다": Invalid(
        VALUE_AS_IS, {"metrics": [AVERAGE_DAYS | {"of": SCORE | {"bins": [3]}}]}),
    "집계할 경과 기간을 bins로 묶는다": Invalid(
        VALUE_AS_IS, {"metrics": [AVERAGE_DAYS | {"of": DELIVERY_DAYS | {"bins": [7]}}]}),
    "집계할 값에 grain을 쓴다": Invalid(VALUE_AS_IS, {"metrics": [AVERAGE_DAYS | {"of": MONTH}]}),
    "지표 id와 aggregate를 함께 쓴다": Invalid(
        ".id\n  Extra inputs are not permitted", {"metrics": [AVERAGE_DAYS | {"id": "order_count"}]}),
    "가짓수를 같은 가짓수로 나눔": Invalid(
        "늘 같은 값이다",
        {"metrics": [CITY_COUNT | {"name": "one", "calc": [{"type": "divide", "metric": CITY_COUNT}]}]}),
    "차원값의 합계": Invalid(
        ".aggregate\n  Input should be 'avg', 'median', 'min', 'max', 'count_distinct' or 'percentile'",
        {"metrics": [AVERAGE_DAYS | {"aggregate": "sum"}]}),
    "묶음보다 적은 이름": Invalid(
        "labels에는 묶음 3개의 이름", {"metrics": [{"id": "order_count"}], "dimensions": [
            {"metric": "product_amount", "per": "product", "name": "g", "top_percent": [5, 20],
             "labels": ["a", "b"]}]}),
    "이름이 같은 두 묶음": Invalid(
        "labels에는 묶음 2개의 이름", {"metrics": [{"id": "order_count"}], "dimensions": [
            {"id": "freight_value", "bins": [10], "labels": ["a", "a"]}]}),
    "나누지 않은 차원의 이름": Invalid(
        "labels는 bins", {"metrics": [{"id": "order_count"}], "dimensions": [
            {"id": "customer_state", "labels": ["a", "b"]}]}),
    "누적 비중 등급과 구간을 함께 씀": Invalid(
        "cumulative_share는 bins", {"metrics": [{"id": "order_count"}], "dimensions": [
            {"metric": "product_amount", "per": "product", "name": "g", "bins": [10], "cumulative_share": [80]}]}),
    "누적 비중 등급의 경계가 100": Invalid(
        "0과 100 사이", {"metrics": [{"id": "order_count"}], "dimensions": [
            {"metric": "product_amount", "per": "product", "name": "g", "cumulative_share": [80, 100]}]}),
    "차원 없는 순위": Invalid(
        "rank는 결과를 차원으로 나눌 때만", {"metrics": [{"id": "order_count", "calc": [{"type": "rank"}]}]}),
    "상위 개체의 합에 비중을 씀": Invalid(
        "share를 쓰지 않는다", {"metrics": [{"id": "product_amount", "top": {"per": "seller", "n": 3},
                                     "calc": [{"type": "share"}]}], "dimensions": [STATE]}),
    "위치 없는 백분위수": Invalid(
        "percentile에는 있어야 한다", {"metrics": [AVERAGE_DAYS | {"aggregate": "percentile"}]}),
    "평균에 위치를 적음": Invalid("at은 percentile에만", {"metrics": [AVERAGE_DAYS | {"at": 25}]}),
    "개체별 지표의 가짓수": Invalid(
        "가짓수는 세지 않는다", {"metrics": [CITY_COUNT | {"name": "n", "of": {"metric": "product_amount"}}]}),
    "개체 여럿의 가짓수": Invalid(
        "개체 하나만", {"metrics": [CITY_COUNT | {"name": "n", "per": ["order", "seller"]}]}),
    "개체마다 구한 값에 빼기와 나누기를 함께 씀": Invalid(
        "함께 쓰지 않는다",
        {"metrics": [AVERAGE_DAYS | {"of": {
            "metric": "product_amount", "minus": {"metric": "freight_amount"}, "divide": {"metric": "order_count"}}}]}),
    "다시 집계할 값 안에서 개체를 고름": Invalid(
        "개체별 지표 조건을 쓰지 않는다",
        {"metrics": [AVERAGE_DAYS | {"of": {"metric": "product_amount", "filters": [
            {"kind": "metric", "metric": "order_count", "per": "customer", "op": ">", "value": 1}]}}]}),
}


@pytest.mark.parametrize("case", INVALID.values(), ids=INVALID.keys())
def test_invalid_ir_is_rejected(case: Invalid) -> None:
    with pytest.raises(ValidationError, match=re.escape(case.message)):
        IR.model_validate(case.ir)


VALID: dict[str, Item] = {
    "요일 순서로 누적": {
        "metrics": [{"id": "order_count", "calc": [{"type": "running_total", "along": "purchase_date"}]}],
        "dimensions": [{"id": "purchase_date", "grain": "day_of_week"}]},
    "주별 누적 옆의 전국 누적": {
        "metrics": [*METRIC, {"id": "order_count", "name": "total", "split_by": {"customer_state": None},
                              "calc": [{"type": "running_total", "along": "purchase_date"}]}],
        "dimensions": [STATE, MONTH]},
    "월별 결과의 월평균": {
        "metrics": [{"id": "order_count", "each": each("month")}], "dimensions": [MONTH], "filters": [YEARS]},
    "SP 고객의 주문을 판매자 주로도 나눈다": {
        "metrics": [*METRIC, SELLER_SIDE], "dimensions": [STATE], "filters": [dimension_filter(STATE, "=", "SP")]},
    "두 주와 두 주를 합한 값": {
        "metrics": [*METRIC, {"id": "order_count", "name": "b", "split_by": {"customer_state": None}}],
        "dimensions": [STATE], "filters": [dimension_filter(STATE, "in", ["SP", "RJ"])]},
    "모든 지표에 같은 조건을 지표마다 적는다": {
        "metrics": [{"id": "order_count", "filters": [LATE]}, {"id": "customer_count", "filters": [LATE]}],
        "dimensions": [STATE]},
    "share 대신 나누지 않은 값으로 divide": {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "divide", "metric": "order_count", "split_by": {"customer_state": None}}]}],
        "dimensions": [STATE]},
    "비율에서 전체 비율을 뺀다": {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "divide", "metric": "customer_count"},
            {"type": "minus", "metric": "order_count", "split_by": {"customer_state": None}}]}],
        "dimensions": [STATE]},
    "나눌 지표를 나누지 않은 비율에서 나눈 비율을 뺀다": {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "divide", "metric": "customer_count", "split_by": {"customer_state": None}},
            {"type": "minus", "metric": "order_count", "split_by": {"customer_state": "customer_state"}}]}],
        "dimensions": [STATE]},
    "비율을 앞 기간의 비율과 비교한다": {
        "metrics": [{"id": "order_count", "calc": [
            {"type": "divide", "metric": "customer_count"},
            {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
             "output": "difference"}]}],
        "dimensions": [MONTH]},
    "같은 지표를 서로 다른 결과 차원의 자리에 놓고 나눈다": {
        "metrics": [*METRIC, {
            "id": "order_count", "name": "b", "split_by": {"customer_state": None, "seller_state": "customer_state"},
            "calc": [{"type": "divide", "metric": "order_count", "split_by": {"seller_state": None}}]}],
        "dimensions": [STATE, {"id": "seller_state"}]},
    "지표 값 그대로인 열에 having": {
        "metrics": METRIC, "dimensions": [STATE], "having": [{"column": "order_count", "op": ">", "value": 1}]},
    "첫 구매월과 마지막 구매월로 나눈 2017년 첫 구매 고객": {
        "metrics": [{"id": "customer_count", "filters": [FIRST_2017]},
                    {"id": "customer_count", "name": "last", "filters": [FIRST_2017],
                     "split_by": {"first_purchase_date": "last_purchase_date"}}],
        "dimensions": [{"id": "first_purchase_date", "grain": "month"}]},
    "나누지 않은 시간 차원의 범위": {
        "metrics": [*METRIC, {"id": "order_count", "name": "total", "split_by": {"purchase_date": None}}],
        "dimensions": [MONTH], "filters": [YEARS]},
    "빈 값이면서 null_label과 같다": {
        "metrics": METRIC,
        "filters": [dimension_filter(CATEGORY, "is_null"), dimension_filter(CATEGORY, "=", "카테고리 없음")]},
    "having과 지표 하나의 조건": {
        "metrics": [{"id": "order_count", "filters": [LATE]}], "dimensions": [STATE],
        "having": [{"metric": "order_count", "op": ">=", "value": 100}]},
    "바꾼 차원의 결과 행을 having으로 고른다": {
        "metrics": [*METRIC, SELLER_SIDE], "dimensions": [STATE],
        "having": [{"dimension": "customer_state", "op": "in", "value": ["SP", "RJ"]}]},
    "크기 범위의 끝이 맞닿는다": {
        "metrics": METRIC, "filters": [dimension_filter(SCORE, ">=", 4), dimension_filter(SCORE, "<=", 4)]},
    "고른 값이 범위 안이다": {
        "metrics": METRIC, "filters": [dimension_filter(SCORE, "in", [1, 5]), dimension_filter(SCORE, ">", 3)]},
    "평일 하루 평균": {
        "metrics": [{"id": "order_count", "each": each("day")}],
        "filters": [YEARS, dimension_filter({"id": "purchase_date", "grain": "day_of_week"}, "<=", 5)]},
    "두 카테고리가 모두 있는 주문": {
        "metrics": METRIC, "filters": [HAS_ITEM | {"filters": [BED]}, HAS_ITEM | {"filters": [TOYS]}]},
    "한 카테고리와 함께 팔린 카테고리": {
        "metrics": METRIC, "dimensions": [CATEGORY],
        "filters": [HAS_ITEM | {"filters": [BED]}, dimension_filter(CATEGORY, "!=", "bed_bath_table")]},
    "두 해에 모두 산 고객": {
        "metrics": [{"id": "customer_count"}],
        "filters": [HAS_ORDER | {"filters": [YEARS]}, HAS_ORDER | {"filters": [NEXT_YEAR]}]},
    "겹치는 날짜 범위": {
        "metrics": METRIC, "filters": [YEARS, YEARS | {"start": "2017-06-01", "end": "2018-06-01"}]},
    "지표마다 다른 카테고리": {
        "metrics": [{"id": "order_count", "name": "a", "filters": [BED]},
                    {"id": "order_count", "name": "b", "filters": [TOYS]}]},
    "같은 시간 차원을 다른 단위로": {"metrics": METRIC, "dimensions": [YEAR | {"name": "y"}, MONTH]},
    "연도별 월평균": {
        "metrics": [{"id": "order_count", "each": each("month")}], "dimensions": [YEAR], "filters": [YEARS]},
    "요일별 하루 평균": {
        "metrics": [{"id": "order_count", "each": each("day")}],
        "dimensions": [{"id": "purchase_date", "grain": "day_of_week"}], "filters": [YEARS]},
    "시간 차원으로 나누지 않은 월평균": {
        "metrics": [{"id": "order_count", "each": each("month")}], "dimensions": [STATE], "filters": [YEARS]},
    "다시 집계한 값에 calc": {
        "metrics": [{"id": "product_amount", "each": each("month"), "calc": [
            {"type": "minus", "metric": "freight_amount"}]}],
        "dimensions": [STATE], "filters": [YEARS]},
    "한 지표에만 조건": {
        "metrics": [*METRIC, {"id": "order_count", "filters": [LATE], "name": "late"}], "dimensions": [STATE]},
    "나누지 않은 값을 옆에 둔다": {
        "metrics": [{"id": "late_delivery_rate"},
                    {"id": "late_delivery_rate", "split_by": {"customer_state": None}, "name": "total"}],
        "dimensions": [STATE]},
    "나누지 않은 값을 뺀다": {
        "metrics": [{"id": "late_delivery_rate", "calc": [
            {"type": "minus", "metric": "late_delivery_rate", "split_by": {"customer_state": None}}]}],
        "dimensions": [STATE]},
    "running_total 뒤에 minus": {
        "metrics": [{"id": "product_amount", "calc": [
            {"type": "running_total", "along": "purchase_date"}, {"type": "minus", "metric": "freight_amount"}]}],
        "dimensions": [MONTH]},
    "top_percent 차원에 having": {
        "metrics": METRIC, "dimensions": [SELLERS | {"top_percent": 10}],
        "having": [{"dimension": "sellers", "op": "=", "value": True}]},
    "calc, filters, split_by, each가 있는 열마다 having": {
        "metrics": [
            {"id": "order_count", "name": "with_calc", "calc": [{"type": "share"}]},
            {"id": "order_count", "name": "with_filters", "filters": [LATE]},
            {"id": "order_count", "name": "with_split_by", "split_by": {"customer_state": "seller_state"}},
            {"id": "order_count", "name": "with_each", "each": each("month")}],
        "dimensions": [STATE], "filters": [YEARS],
        "having": [{"column": f"with_{part}", "op": ">", "value": 0}
                   for part in ("calc", "filters", "split_by", "each")]},
    "모든 주문 가운데 취소한 주문의 비율": {
        "metrics": [ALL_ORDERS | {"filters": [CANCELED], "calc": [divide("order_count", orders="all")]}]},
    "모든 주문에서 배송 완료 주문을 뺀다": {
        "metrics": [ALL_ORDERS | {"calc": [minus("order_count")]}]},
    "모든 주문의 비율끼리 뺀다": {
        "metrics": [ALL_ORDERS | {"filters": [CANCELED], "calc": [
            divide("order_count", orders="all"),
            minus("order_count", orders="all", filters=[dimension_filter({"id": "order_status"}, "=", "shipped")])]}]},
    "나누어질 지표와 나눌 지표가 같은 차원의 다른 값을 본다": {
        "metrics": [{"id": "product_amount", "filters": [RJ], "calc": [divide("product_amount", filters=[SP])]}]},
    "나누어질 지표와 나눌 지표가 다른 기간을 본다": {
        "metrics": [{"id": "order_count", "filters": [NEXT_YEAR], "calc": [divide("order_count", filters=[YEARS])]}]},
    "주마다 SP 매출의 몇 배인지": {
        "metrics": [{"id": "product_amount", "calc": [
            divide("product_amount", filters=[SP], split_by={"customer_state": None})]}],
        "dimensions": [STATE]},
    "divide 뒤에 뺄 지표에도 나눌 지표의 차원 조건을 건다": {
        "metrics": [{"id": "order_count", "filters": [SP], "calc": [
            divide("customer_count", filters=[SP]), minus("order_item_count", filters=[SP])]}]},
    "경과 기간의 평균": {"metrics": [AVERAGE_DAYS]},
    "수치 차원의 중앙값": {"metrics": [AVERAGE_DAYS | {"aggregate": "median", "of": SCORE}], "dimensions": [STATE]},
    "차원값의 평균을 전월과 비교한다": {
        "metrics": [AVERAGE_DAYS | {"calc": [
            {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
             "output": "difference"}]}],
        "dimensions": [MONTH]},
    "차원값의 평균을 지표로 나눈다": {"metrics": [AVERAGE_DAYS | {"calc": [divide("average_delivery_days")]}]},
    "조합 조건에 맞는 적이 없는 고객만 남긴다": {
        "metrics": [{"id": "order_count"}],
        "filters": [HAS_ORDER | {"op": "=", "value": 0, "filters": [
            HAS_ORDER | {"per": ["customer", "seller"], "value": 2}]}]},
}


@pytest.mark.parametrize("ir", VALID.values(), ids=VALID.keys())
def test_valid_ir_is_accepted(ir: Item) -> None:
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
        message = f"{case.grain} grain으로 나눈 결과는 {case.unit} 단위로 이전 기간과 비교하지 못한다"
        with pytest.raises(ValidationError, match=message):
            IR.model_validate(ir)


def test_between_leaves_string_order_to_the_database() -> None:
    IR.model_validate({"metrics": METRIC, "filters": [dimension_filter(STATE, "between", ["SP", "RJ"])]})


def test_running_total_along_elapsed() -> None:
    IR.model_validate({
        "metrics": [{"id": "product_amount", "calc": [{"type": "running_total", "along": "months"}]}],
        "dimensions": [{"elapsed": ELAPSED, "name": "months"}],
    })


def test_json_schema_builds() -> None:
    """LLM 어댑터가 출력 스키마로 넘길 JSON 스키마를 만들 수 있어야 한다."""
    schema = IR.model_json_schema()
    assert {"MetricFilter", "Change", "DimensionRef"} <= schema["$defs"].keys()


def test_ir_forms_match_section_2() -> None:
    listed = listed_forms()
    for example in EXAMPLES:
        forms = ir_forms(IR.model_validate(example["ir"]), LOADED) - {BASIC}
        assert forms == listed.get(example["id"], set()), example["id"]


EVERY_ORDER = {"id": "order_count", "name": "every_order", "orders": "all", "filters": [YEARS]}
BUYERS = {"id": "customer_count", "name": "buyers", "orders": "all", "filters": [YEARS]}
IN_SP = dimension_filter(STATE, "=", "SP")
BY_SELLER = {"id": "order_count", "name": "by_seller", "orders": "all", "split_by": {"customer_state": "seller_state"}}
NAMED_AS_ID = {**EVERY_ORDER, "name": "order_count"}
OVERALL = {**BUYERS, "name": "overall", "split_by": {"customer_state": None}, "calc": [
    divide("every_order", split_by={"customer_state": None})]}
RATIO = {"id": "customer_count", "name": "ratio", "calc": [{"type": "share"}]}


class Divisor(NamedTuple):
    metrics: list[Item]
    resolved: list[Item]


DIVISORS = {
    "보이는 지표의 이름": Divisor(
        [{**BUYERS, "calc": [divide("every_order")]}, EVERY_ORDER],
        [{**BUYERS, "calc": [divide("order_count", orders="all", filters=[YEARS])]}, EVERY_ORDER]),
    "나누는 데만 쓴 숨긴 지표는 뺌": Divisor(
        [{**BUYERS, "calc": [divide("every_order")]}, {**EVERY_ORDER, "hidden": True}],
        [{**BUYERS, "calc": [divide("order_count", orders="all", filters=[YEARS])]}]),
    "같은 조건을 다시 적음": Divisor(
        [{**BUYERS, "calc": [divide("every_order", orders="all")]}, EVERY_ORDER],
        [{**BUYERS, "calc": [divide("order_count", orders="all", filters=[YEARS])]}, EVERY_ORDER]),
    "나누지 않을 차원을 더 적음": Divisor(
        [{**BUYERS, "calc": [divide("every_order", split_by={"customer_state": None})]}, EVERY_ORDER],
        [{**BUYERS, "calc": [divide(
            "order_count", orders="all", filters=[YEARS], split_by={"customer_state": None})]}, EVERY_ORDER]),
    "같은 차원을 다르게 나누면 풀지 않음": Divisor(
        [{**BUYERS, "calc": [divide("by_seller", orders="all", split_by={"customer_state": None})]}, BY_SELLER],
        [{**BUYERS, "calc": [divide("by_seller", orders="all", split_by={"customer_state": None})]}, BY_SELLER]),
    "다른 조건을 적으면 풀지 않음": Divisor(
        [{**BUYERS, "calc": [divide("every_order", orders="all", filters=[IN_SP])]}, EVERY_ORDER],
        [{**BUYERS, "calc": [divide("every_order", orders="all", filters=[IN_SP])]}, EVERY_ORDER]),
    "뺄 지표의 이름": Divisor(
        [{**BUYERS, "calc": [{"type": "minus", "metric": "every_order", "orders": "all"}]}, EVERY_ORDER],
        [{**BUYERS, "calc": [{
            "type": "minus", "metric": "order_count", "orders": "all", "filters": [YEARS]}]}, EVERY_ORDER]),
    "비율에서 전체 비율의 열을 뺌": Divisor(
        [{**BUYERS, "calc": [divide("every_order"), {"type": "minus", "metric": "overall"}]}, OVERALL, EVERY_ORDER],
        [{**BUYERS, "calc": [divide("order_count", orders="all", filters=[YEARS]), {
            "type": "minus", "metric": "customer_count", "orders": "all", "filters": [YEARS],
            "split_by": {"customer_state": None}}]},
         {**OVERALL, "calc": [divide(
             "order_count", orders="all", filters=[YEARS], split_by={"customer_state": None})]},
         EVERY_ORDER]),
    "계산이 다른 열은 빼지 않음": Divisor(
        [{**BUYERS, "calc": [{"type": "minus", "metric": "ratio", "orders": "all"}]}, RATIO],
        [{**BUYERS, "calc": [{"type": "minus", "metric": "ratio", "orders": "all"}]}, RATIO]),
    "계산이 붙은 지표는 풀지 않음": Divisor(
        [{**BUYERS, "calc": [divide("ratio", orders="all")]}, RATIO],
        [{**BUYERS, "calc": [divide("ratio", orders="all")]}, RATIO]),
    "id와 같은 이름에 같은 조건을 다시 적음": Divisor(
        [{**BUYERS, "calc": [divide("order_count", orders="all", filters=[YEARS])]}, NAMED_AS_ID],
        [{**BUYERS, "calc": [divide("order_count", orders="all", filters=[YEARS])]}, NAMED_AS_ID]),
    "조건 없는 지표의 이름이 id와 같음": Divisor(
        [{"id": "customer_count", "calc": [divide("order_count")]}, {"id": "order_count", "name": "order_count"}],
        [{"id": "customer_count", "calc": [divide("order_count")]}, {"id": "order_count", "name": "order_count"}]),
    "조건 없는 지표의 이름이 id와 같고 나눌 때만 조건을 적음": Divisor(
        [{"id": "customer_count", "orders": "all", "calc": [divide("order_count", orders="all")]},
         {"id": "order_count", "name": "order_count"}],
        [{"id": "customer_count", "orders": "all", "calc": [divide("order_count", orders="all")]},
         {"id": "order_count", "name": "order_count"}]),
    "이름이 id와 같은 지표를 그 id로 나눔": Divisor(
        [{**NAMED_AS_ID, "calc": [divide("order_count", orders="all")]}],
        [{**NAMED_AS_ID, "calc": [divide("order_count", orders="all")]}]),
}


@pytest.mark.parametrize("case", DIVISORS.values(), ids=DIVISORS.keys())
def test_divisor_named_in_the_ir_becomes_that_metric(case: Divisor) -> None:
    ir = IR.model_validate({"metrics": case.metrics, "dimensions": [STATE]})
    resolved = [MetricRef.model_validate(metric) for metric in case.resolved]
    assert ir.metrics == resolved


@pytest.mark.parametrize("condition", [{}, {"orders": "all"}], ids=["조건을 적지 않음", "조건의 일부만 적음"])
def test_divisor_name_equal_to_an_id_is_refused_when_conditions_differ(condition: Item) -> None:
    metrics = [{**BUYERS, "calc": [divide("order_count", **condition)]}, NAMED_AS_ID]
    with pytest.raises(ValueError, match="조건을 건 지표의 이름이면서 지표의 id"):
        IR.model_validate({"metrics": metrics})


class NamedHaving(NamedTuple):
    having: Item
    resolved: Item


NAMED_HAVINGS = {
    "이름은 그 열에 거는 조건": NamedHaving(
        {"metric": "buyers", "op": ">=", "value": 100}, {"column": "buyers", "op": ">=", "value": 100}),
    "계산을 마친 열의 이름": NamedHaving(
        {"metric": "ratio", "op": "<", "value": 0.5}, {"column": "ratio", "op": "<", "value": 0.5}),
    "id는 지표에 거는 조건": NamedHaving(
        {"metric": "customer_count", "op": ">=", "value": 100}, {"metric": "customer_count", "op": ">=", "value": 100}),
    "다른 파라미터를 적으면 풀지 않음": NamedHaving(
        {"metric": "ratio", "params": {"days": 45}, "op": ">=", "value": 1},
        {"metric": "ratio", "params": {"days": 45}, "op": ">=", "value": 1}),
}


@pytest.mark.parametrize("case", NAMED_HAVINGS.values(), ids=NAMED_HAVINGS.keys())
def test_having_on_a_name_applies_to_that_column(case: NamedHaving) -> None:
    ir = IR.model_validate({"metrics": [BUYERS, RATIO], "dimensions": [STATE], "having": [case.having]})
    assert ir.having[0].model_dump(exclude_defaults=True) == case.resolved


TOP_SELLER = {"metric": "product_amount", "per": "seller", "top_percent": 10, "name": "top"}
ONLY_TOP = {"dimension": "top", "op": "=", "value": True}


def test_dimension_id_of_a_wrong_type_is_refused_by_the_model() -> None:
    with pytest.raises(ValidationError, match="valid string"):
        IR.model_validate({"metrics": METRIC, "dimensions": [{"id": {"id": "customer_state"}}]})


def test_condition_on_a_result_dimension_moves_to_having() -> None:
    written = {"metrics": METRIC, "dimensions": [TOP_SELLER], "filters": [dimension_filter({"name": "top"}, "=", True)]}
    ir = IR.model_validate(written)
    assert ir.filters == []
    assert ir == IR.model_validate({"metrics": METRIC, "dimensions": [TOP_SELLER], "having": [ONLY_TOP]})


PLACE_MATTERS: dict[str, dict[str, Any]] = {
    "합계": {"totals": "all"},
    "비중": {"metrics": [{"id": "order_count", "name": "share", "calc": [{"type": "share"}]}]},
    "나누지 않은 지표": {"metrics": [*METRIC, {"id": "seller_count", "split_by": {"top": None}}]},
}


@pytest.mark.parametrize("changed", PLACE_MATTERS.values(), ids=PLACE_MATTERS.keys())
def test_condition_stays_when_the_place_changes_the_value(changed: dict[str, Any]) -> None:
    filters = [dimension_filter({"name": "top"}, "=", True)]
    with pytest.raises(ValueError, match="고르는 조건은 having에 적는다"):
        IR.model_validate({"metrics": METRIC, "dimensions": [TOP_SELLER], "filters": filters} | changed)


def _split(split_by: dict[str, str | None], dimension: dict[str, str]) -> IR:
    sellers = {"id": "seller_count", "split_by": split_by}
    ratio = {"type": "divide", "metric": "seller_count", "split_by": split_by}
    metrics = [sellers, {"id": "order_count", "name": "ratio", "calc": [ratio]}]
    return IR.model_validate({"metrics": metrics, "dimensions": [dimension]})


class Written(NamedTuple):
    split_by: dict[str, str | None]
    name: str
    read: dict[str, str | None]


WRITTEN = {
    "키와 값을 뒤집음": Written({"seller_state": "customer_state"}, "state", {"state": "seller_state"}),
    "뒤집고 값에 이름을 적음": Written({"seller_state": "state"}, "state", {"state": "seller_state"}),
    "키에 이름 대신 id를 적음": Written({"customer_state": "seller_state"}, "state", {"state": "seller_state"}),
}


@pytest.mark.parametrize("case", WRITTEN.values(), ids=WRITTEN.keys())
def test_reversed_split_is_turned(case: Written) -> None:
    dimension = {"id": "customer_state", "name": case.name}
    assert _split(case.split_by, dimension) == _split(case.read, dimension)


def test_split_by_the_same_dimension_is_dropped() -> None:
    metric = {"id": "order_count", "split_by": {"customer_state": "state"}}
    ir = IR.model_validate({"metrics": [metric], "dimensions": [{"id": "customer_state", "name": "state"}]})
    assert isinstance(ir.metrics[0], MetricRef)
    assert ir.metrics[0].split_by == {}


BY_SELLER = {"id": "seller_count", "split_by": {"customer_state": "seller_state"}}


class Divided(NamedTuple):
    columns: list[dict[str, Any]]
    divisor: dict[str, Any]
    split_by: dict[str, str | None]


DIVIDED = {
    "열의 기준을 따름": Divided([BY_SELLER], {}, {"customer_state": "seller_state"}),
    "나눌 지표에 따로 적음": Divided([BY_SELLER], {"split_by": {}}, {}),
    "같은 지표의 열이 둘": Divided([BY_SELLER, {"id": "seller_count", "name": "reached"}], {}, {}),
    "나누지 않은 열": Divided([{"id": "seller_count", "split_by": {"customer_state": None}}], {}, {}),
}


@pytest.mark.parametrize("case", DIVIDED.values(), ids=DIVIDED.keys())
def test_divisor_is_split_like_its_column(case: Divided) -> None:
    divide = {"type": "divide", "metric": "seller_count"} | case.divisor
    ratio = {"id": "order_count", "name": "ratio", "calc": [divide]}
    ir = IR.model_validate({"metrics": [*case.columns, ratio], "dimensions": [{"id": "customer_state"}]})
    last = ir.metrics[-1]
    assert isinstance(last, MetricRef)
    assert [calc.split_by for calc in last.calc if isinstance(calc, Divide)] == [case.split_by]


def test_split_by_an_unknown_dimension_is_still_rejected() -> None:
    with pytest.raises(ValueError, match="IR의 차원이 아니다"):
        _split({"seller_state": "seller_city"}, {"id": "customer_state"})
