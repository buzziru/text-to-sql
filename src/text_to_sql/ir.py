"""한국어 질문을 온톨로지 항목의 id로 적는 중간 표현(IR) 스키마 초안.

이 모듈은 IR의 모양만 검사한다. id가 온톨로지에 있는지, 지표를 그 차원으로
나눌 수 있는지, 차원이 그 grain을 허용하는지는 `validate.py`의 `validate`가 온톨로지와
대조해 본다. 이 스키마가 다룰 질문 형태와 예시 IR은 `docs/ir_questions.md`에 있다.

거절은 뜻이 정해지지 않는 IR과 어떤 질문에도 맞는 답이 되지 않는 IR(늘 비거나 늘 같은 값)에만 한다. 이
검사는 질문을 보지 못하므로, 뜻이 분명하지만 잘못 쓰기 쉬운 IR과 적는 방식만 다른 IR은 거절하지 않고 설명으로
안내한다.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    StrictFloat,
    StrictInt,
    Tag,
    model_validator,
)

from text_to_sql.values import Grain, Op, Params, Scalar, is_number


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


_COARSER_GRAINS = {
    Grain.DAY: frozenset(
        {Grain.WEEK, Grain.MONTH, Grain.QUARTER, Grain.YEAR, Grain.DAY_OF_WEEK, Grain.MONTH_OF_YEAR}
    ),
    Grain.WEEK: frozenset[Grain](),
    Grain.MONTH: frozenset({Grain.QUARTER, Grain.YEAR, Grain.MONTH_OF_YEAR}),
    Grain.QUARTER: frozenset({Grain.YEAR}),
    Grain.YEAR: frozenset[Grain](),
}


class PeriodUnit(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


_CHANGE_UNITS = {
    Grain.DAY: frozenset(PeriodUnit),
    Grain.WEEK: frozenset({PeriodUnit.WEEK}),
    Grain.MONTH: frozenset({PeriodUnit.MONTH, PeriodUnit.QUARTER, PeriodUnit.YEAR}),
    Grain.QUARTER: frozenset({PeriodUnit.QUARTER, PeriodUnit.YEAR}),
    Grain.YEAR: frozenset({PeriodUnit.YEAR}),
}


_COMPARISON_OPS = frozenset({Op.EQ, Op.NE, Op.GT, Op.GTE, Op.LT, Op.LTE, Op.BETWEEN})

Number = StrictInt | StrictFloat
OrderScope = Literal["delivered", "all"]


def _check_value(op: Op, value: Scalar | Sequence[Scalar] | None) -> None:
    """연산자마다 값의 개수를 맞춘다. `between`은 양 끝을 포함하고, 두 값은 모두 수이거나 모두 문자열이다."""
    if op in (Op.IS_NULL, Op.IS_NOT_NULL):
        if value is not None:
            raise ValueError(f"{op}에는 value를 쓰지 않는다")
    elif op == Op.BETWEEN:
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError("between의 value는 [하한, 상한] 두 값이다")
        numbers = [v for v in value if is_number(v)]
        if len(numbers) != 2 and not all(isinstance(v, str) for v in value):
            raise ValueError("between의 두 값은 모두 수이거나 모두 문자열이다")
        if numbers and numbers[0] > numbers[1]:
            raise ValueError("between의 하한이 상한보다 크다")
    elif op in (Op.IN, Op.NOT_IN):
        if not isinstance(value, list) or not value:
            raise ValueError(f"{op}의 value는 값이 하나 이상 든 목록이다")
    elif value is None or isinstance(value, list):
        raise ValueError(f"{op}의 value는 값 하나다")


def _check_labels(labels: list[str], groups: int | None) -> None:
    if not labels:
        return
    if groups is None:
        raise ValueError("labels는 bins, cumulative_share, top_percent, ntile로 나눈 묶음에만 쓴다")
    if len(labels) != groups or len(set(labels)) != groups:
        raise ValueError(f"labels에는 묶음 {groups}개의 이름을 서로 다르게 모두 적는다")


def _check_bins(bins: list[float]) -> None:
    if not bins or any(a >= b for a, b in pairwise(bins)):
        raise ValueError("bins는 비어 있지 않은 오름차순 경계 목록이다")


class Elapsed(_Model):
    """두 시간 차원 사이에 흐른 기간을 `unit` 단위로 센 값. `hour`만 소수까지 재고 나머지는 정수다.

    `start`가 기준 시점이고, `end`가 `start`보다 앞서면 음수다. 고객 단위 차원(첫 구매 시점)을 `start`로, 주문
    단위 차원(구매 시점)을 `end`로 두면 주문마다 그 고객의 첫 구매로부터 흐른 기간이 된다. `hour`는 시각까지 잰
    시간이고, 결과를 나눌 때는 `bins`를 함께 적는다. 나머지는 시각을 버리고 센다. `day`는 두 시점을 날짜로 자른
    뒤 센 일수라서 같은 날이면 0이다. `week`는 그 일수를 7로 나눈 몫이다. `month`는 두 시점을 달의 1일로 자른 뒤
    센 달 수다(1월 31일 → 2월 1일은 1). `full_month`는 `start`의 날짜부터 꽉 찬 달 수다(1월 31일 → 2월 27일은 0,
    2월 28일은 1). 첫 구매 달을 0으로 세는 "n개월 차"는 `month`, 어떤 날부터 재는 "첫 구매일부터 n개월 안"은
    `full_month`에 < n이다.
    """

    start: DimensionId
    end: DimensionId
    unit: Literal["hour", PeriodUnit.DAY, PeriodUnit.WEEK, PeriodUnit.MONTH, "full_month"]


def _as_id(value: object) -> object:
    """차원의 id만 적을 자리에 `{"id": …}`로 적은 것도 받는다."""
    match value:
        case {"id": str(id_), **rest} if not rest:
            return id_
        case _:
            return value


type DimensionId = Annotated[str, BeforeValidator(_as_id)]


class DimensionRef(_Model):
    """결과를 나누거나 조건을 거는 차원 하나.

    `id`는 온톨로지 차원이고, `elapsed`는 두 시간 차원 사이의 기간이다. 둘 중 하나만 쓴다.
    `grain`은 시간 차원에만, `bins`는 수치 차원과 `elapsed`에만 쓴다. `bins`는 구간의 경계를
    오름차순으로 적고, 각 구간은 아래 경계를 포함하고 위 경계를 포함하지 않는다. 첫 경계보다
    작은 값과 마지막 경계 이상의 값도 각각 한 구간이 된다. 질문이 구간을 부를 이름을 정했으면 `labels`에 작은
    구간부터 모두 적는다. 경계가 둘이면 이름은 셋이다.
    """

    id: str | None = None
    elapsed: Elapsed | None = None
    grain: Grain | None = None
    bins: list[float] | None = None
    labels: list[str] = []
    name: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _from_id(cls, value: object) -> object:
        """id만 적은 것도 받는다."""
        return {"id": value} if isinstance(value, str) else value

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.id is None and self.elapsed is None and self.name is not None:
            raise ValueError(
                "결과의 차원을 이름으로 고르는 조건은 having에 적는다. "
                "filters의 차원에는 온톨로지의 id나 elapsed를 적는다"
            )
        if (self.id is None) == (self.elapsed is None):
            raise ValueError("id와 elapsed 가운데 하나만 쓴다")
        if self.elapsed is not None:
            if self.grain is not None:
                raise ValueError("elapsed에는 grain을 쓰지 않는다. 단위는 elapsed.unit이다")
        if self.bins is not None:
            if self.grain is not None:
                raise ValueError("grain과 bins를 함께 쓰지 않는다")
            _check_bins(self.bins)
        _check_labels(self.labels, None if self.bins is None else len(self.bins) + 1)
        return self

    @property
    def ref(self) -> str:
        ref = self.name or self.id
        if ref is None:
            raise ValueError("dimensions의 elapsed 차원에는 참조할 name을 붙인다")
        return ref


class DimensionFilter(_Model):
    """차원 값에 거는 조건. 날짜 범위는 `TimeRangeFilter`로 적는다.

    두 시간 차원을 견주는 조건은 값에 차원을 적지 않고 `elapsed`에 건다. 주문한 날 바로
    승인된 주문만 고르려면 start purchase_date, end approved_date, unit day인 `elapsed`가 = 0이라는 조건을 건다.
    한 지표만 좁히려면 이 조건을 그 지표의 `filters`에 둔다.
    """

    kind: Literal["dimension"]
    dimension: DimensionRef
    op: Op
    value: Scalar | list[Scalar] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.dimension.bins is not None:
            raise ValueError("조건에는 bins를 쓰지 않는다. 범위는 op로 적는다")
        _check_value(self.op, self.value)
        return self


class LastPeriod(_Model):
    """온톨로지가 정한 기준일의 전날까지인 최근 기간. 기준일은 포함하지 않는다.

    시작은 기준일에서 달력으로 `n` 단위를 거꾸로 센 날이다. 기준일이 5월 1일이면 최근 2개월은 3월 1일부터
    4월 30일까지다. `week`는 기준일이 든 주까지 `n`주이고, 주는 월요일에 시작한다. 기준일이 9월 1일
    토요일이면 최근 2주는 8월 20일부터 8월 31일까지다.
    """

    n: int = Field(ge=1)
    unit: PeriodUnit


class TimeRangeFilter(_Model):
    """시간 차원의 범위. `start`는 포함하고 `end`는 포함하지 않는다.

    "2018년"은 start 2018-01-01, end 2019-01-01이다. "3월 5일 이후"와 "3월 5일부터"는 그날을 포함하므로 start만
    03-05로 적고, "3월 5일 전"은 end만 03-05로 적는다. 날짜를 적는 대신 `last`로 최근 기간을
    적을 수 있다. 기준일은 온톨로지가 정한다.
    """

    kind: Literal["time_range"]
    dimension: DimensionId
    start: date | None = None
    end: date | None = None
    last: LastPeriod | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        has_dates = self.start is not None or self.end is not None
        if has_dates == (self.last is not None):
            raise ValueError("start·end와 last 가운데 한쪽만 쓴다")
        if self.start and self.end and self.start >= self.end:
            raise ValueError("start는 end보다 앞이다")
        return self


class SegmentFilter(_Model):
    """업무 규칙으로 정한 집단에 드는(`negate`면 들지 않는) 개체만 남긴다.

    지표에 늘 붙는 규칙은 온톨로지의 `default_filters`가 맡고, 여기에는 질문이 고른 집단만
    적는다("재구매 고객의 …"). 규칙의 판정이 NULL인 개체(배송 시각이 없는 주문의 배송 지연 여부)는
    `negate`와 관계없이 뺀다. 비율 지표에는 분자와 분모에 함께 건다.
    """

    kind: Literal["segment"]
    rule: str
    params: Params = {}
    negate: bool = False


class Counted(_Model):
    """지표가 세는 주문의 범위.

    지표는 배송 완료 주문만 센다. `orders`가 `all`이면 취소와 배송 중을 포함한 모든 상태의 주문을 센다.
    질문이 "주문 수"만 말하거나 어떤 상태를 빼 달라고만 하면 그대로 두고, "주문했다"처럼 상태와 상관없이 주문한
    것이나 취소한 주문, 전체 주문을 세어 달라고 하면 `all`로 둔다. 고객을 꾸미는 말("주문한 고객", "다섯 번 넘게
    주문한 고객")이면 그대로 둔다. 일부 상태만 세려면(취소한 주문 수, 진행 중인 주문 수) `all`로 두고
    `filters`에 주문 상태 조건이나 그 상태를 고르는 업무 규칙을 건다. 주문 상태로 결과를 나눌 때도 `all`로 둔다.
    적은 지표에만 걸리므로 다른 지표와 개체별 지표 조건에는 따로 적는다.
    """

    orders: OrderScope = "delivered"


class EntityOperand(_Model):
    """개체마다 집계한 지표를 나눌 다른 지표.

    두 지표를 개체마다 따로 집계한 뒤 계산한다. `filters`를 적지 않으면 앞 지표의 `filters`가 그대로 걸리고, 적으면
    그것만 걸린다(두 지표의 기간이 다를 때).
    """

    metric: str
    params: Params = {}
    filters: list[Filter] | None = None


class Subtrahend(EntityOperand):
    """개체마다 집계한 지표에서 뺄 다른 지표. `absolute`이면 차이의 절댓값이다."""

    absolute: bool = False


def _combination(concepts: list[str]) -> list[str]:
    if len(set(concepts)) < len(concepts):
        raise ValueError("per에 같은 개체를 두 번 적지 않는다")
    return sorted(concepts)


Per = str | Annotated[list[str], Field(min_length=2), AfterValidator(_combination)]


def per_concepts(per: Per) -> list[str]:
    """`per`에 적은 개체를 하나든 여럿이든 목록으로 준다."""
    return [per] if isinstance(per, str) else per


class MetricFilter(Counted):
    """개체마다 지표를 집계해 조건을 만족하는 개체만 남긴다.

    집계할 행이 없는 개체의 개수 지표는 0이고, 그 밖의 지표는 비어 조건을 만족하지 않는다. 6~8월에
    주문이 없는 판매자는 `filters`에 6~8월을 두고 order_count = 0으로 적는다.

    "3월에 다섯 번 넘게 주문한 고객"은 per customer, metric order_count, > 5이고 `filters`에
    3월 범위를 둔다. 질문이 횟수로 말하면 이렇게 적고, 업무 규칙의 이름으로 말할 때만 `SegmentFilter`를
    쓴다. `filters`는 이 개체별 집계에만 걸리고, 바깥 IR의 filters는 여기에
    걸리지 않는다. 개체 속성이 온톨로지 차원으로 있으면(고객의 평생 구매 횟수) 차원 조건으로
    적는다.

    `minus`가 있으면 개체마다 두 지표의 차이를 구해 조건을 건다(배송비가 상품 매출보다
    많은 판매자). `divide`가 있으면 나눈 값에 건다(주문당 상품 수가 3개를 넘는 판매자는 metric order_item_count,
    divide order_count, > 3). `orders`는 두 지표에 모두 걸린다. 계산한 값이 비면 그 개체는 남기지 않는다.

    `per`에 개체를 둘 이상 적으면 그 조합마다 집계하고, 조건을 만족하는 조합에 든 행만 남긴다. "한
    주문에 한 판매자의 상품이 5개 이상"은 per ["order", "seller"], metric order_item_count, >= 5다. per가
    order면 여러 판매자의 상품을 더해 5개인 주문도 남는다. "같은 상품을 세 번 이상 주문한 고객"은 per
    ["customer", "product"], metric order_count, >= 3이다. 적은 순서는 뜻이 없다.

    `per`에는 개체 대신 카테고리나 주 같은 범주 차원 하나도 적는다. 그 값마다 집계해, 조건을 만족하는 값의 행만
    남긴다. 매출이 10만 헤알을 넘는 고객 주에서 산 고객이 모두 몇 명인지는 per customer_state, metric
    product_amount, > 100000이다. 카테고리가 빈 상품은 결과에서처럼 "카테고리 없음"이라는 값 하나로 보고, 상품이 없는
    주문은 카테고리에 들지 않으므로 뺀다. 결과의 행을 그 값으로 거르기만 할 때는 `Having`을 쓴다.

    함께 적는 개체는 어떤 개념의 한 행에서 하나씩 정해져야 한다. 주문과 상품은 상품 항목 한 행에서
    정해지고, 상품과 결제는 그런 행이 없어 적지 못한다. 한 개체가 다른 개체를 정하면(주문과 그 주문의
    고객) 정하는 개체 하나만 적는다.

    조합 조건은 조합에 든 행만 남기므로, 그 고객이 산 다른 상품은 빠진다. 조합 조건에 맞는
    고객을 통째로 고르거나 빼려면 per customer, metric order_count를 하나 더 두고 그 `filters`에 조합
    조건을 넣는다. 맞는 조합이 있는 고객은 >= 1, 하나도 없는 고객은 = 0이다. 조합 조건을 < 3으로 바꿔서는
    하나도 없는 고객을 고르지 못한다. 한 번만 주문한 상품이 있는 고객이 모두 남는다.
    """

    kind: Literal["metric"]
    metric: str
    params: Params = {}
    minus: Subtrahend | None = None
    divide: EntityOperand | None = None
    per: Per
    op: Op
    value: Number | list[Number]
    filters: list[Filter] = []

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.op not in _COMPARISON_OPS:
            raise ValueError("지표 조건에는 비교 연산자와 between만 쓴다")
        _check_value(self.op, self.value)
        _check_operand(self.minus, self.divide)
        _check_conflict(self.filters)
        return self


Filter = Annotated[
    DimensionFilter | TimeRangeFilter | SegmentFilter | MetricFilter,
    Field(discriminator="kind"),
]
MetricFilter.model_rebuild()


def _check_operand(minus: Subtrahend | None, divide: EntityOperand | None) -> None:
    if minus is not None and divide is not None:
        raise ValueError("개체마다 구한 값에 minus와 divide를 함께 쓰지 않는다")
    for operand in (minus, divide):
        if operand is not None and operand.filters is not None:
            _check_conflict(operand.filters)


def _check_one_step(filters: list[Filter], minus: Subtrahend | None, divide: EntityOperand | None) -> None:
    inner = [*filters, *(item for operand in (minus, divide) if operand for item in operand.filters or [])]
    if any(isinstance(item, MetricFilter) for item in inner):
        raise ValueError("개체마다 집계하는 값의 filters에는 개체별 지표 조건을 쓰지 않는다")


def _flat_filters(filters: Iterable[Filter]) -> Iterator[Filter]:
    for item in filters:
        yield item
        if isinstance(item, MetricFilter):
            yield from _entity_filters(item)


type _Bound = tuple[float, int]

_UNBOUNDED: tuple[_Bound, _Bound] = ((-math.inf, 0), (math.inf, 0))


def _number_range(op: Op, value: Scalar | list[Scalar]) -> tuple[_Bound, _Bound]:
    """크기 비교를 만족하는 수의 하한과 상한. 둘째 값은 경계를 뺀 하한이면 1, 뺀 상한이면 -1이다."""
    numbers = [v for v in (value if isinstance(value, list) else [value]) if is_number(v)]
    low, high = _UNBOUNDED
    if not numbers:
        return low, high
    if op in (Op.GT, Op.GTE):
        low = (numbers[0], int(op == Op.GT))
    elif op in (Op.LT, Op.LTE):
        high = (numbers[0], -int(op == Op.LT))
    elif op == Op.BETWEEN:
        low, high = (numbers[0], 0), (numbers[1], 0)
    return low, high


def _filtered_dimensions(filters: list[Filter]) -> set[str]:
    """차원 조건과 시간 범위를 건 차원을 모은다."""
    found: set[str] = set()
    for f in filters:
        if isinstance(f, TimeRangeFilter):
            found.add(f.dimension)
        elif isinstance(f, DimensionFilter):
            found.add(f.dimension.id or f.dimension.model_dump_json(exclude={"name"}))
    return found


def _check_conflict(filters: list[Filter]) -> None:
    """한 차원에 함께 만족할 수 없는 값이나 겹치지 않는 범위를 건 조건을 거절한다.

    조건은 한 행이 모두 만족해야 하므로 카테고리가 A이면서 B인 행은 없고, 결과는 늘 비거나 0이다. 한
    주문에 A와 B가 모두 있거나 한 고객이 두 기간에 모두 샀다는 뜻이면 값이나 기간마다 `MetricFilter`를
    하나씩 둔다. 기준일을 모르므로 `last`는 비교하지 않고, 문자열의 크기 순서는 DB가 정하므로 크기 비교는
    수만 본다. 빈 값 조건과 문자열은 함께 만족할 수 있다. 빈 값을 온톨로지의 `null_label`로 보기 때문이다.
    """
    allowed: dict[str, set[Scalar]] = {}
    excluded: dict[str, set[Scalar]] = {}
    bounds: dict[str, tuple[_Bound, _Bound]] = {}
    null_ops: dict[str, set[Op]] = {}
    ranges: dict[str, tuple[date, date]] = {}
    for f in filters:
        if isinstance(f, TimeRangeFilter):
            start, end = ranges.get(f.dimension, (date.min, date.max))
            start, end = max(start, f.start or date.min), min(end, f.end or date.max)
            if start >= end:
                raise ValueError(
                    f"겹치지 않는 날짜 범위를 함께 걸었다: {f.dimension}. "
                    "한 개체가 두 기간에 모두 있다는 뜻이면 기간마다 개체별 지표 조건을 둔다"
                )
            ranges[f.dimension] = (start, end)
        if not isinstance(f, DimensionFilter):
            continue
        key = f.dimension.model_dump_json(exclude={"name"})
        if f.value is None:
            null_ops.setdefault(key, set()).add(f.op)
            continue
        values = set(f.value) if isinstance(f.value, list) else {f.value}
        if f.op in (Op.EQ, Op.IN):
            allowed[key] = allowed.get(key, values) & values
        elif f.op in (Op.NE, Op.NOT_IN):
            excluded.setdefault(key, set()).update(values)
        else:
            low, high = bounds.get(key, _UNBOUNDED)
            new_low, new_high = _number_range(f.op, f.value)
            bounds[key] = (max(low, new_low), min(high, new_high))
    for key in allowed.keys() | bounds.keys() | null_ops.keys():
        low, high = bounds.get(key, _UNBOUNDED)
        nulls = null_ops.get(key, set())
        left = allowed.get(key, set()) - excluded.get(key, set())
        if (
            low > high
            or len(nulls) > 1
            or (Op.IS_NULL in nulls and key in bounds)
            or (Op.IS_NULL in nulls and key in allowed and not any(isinstance(v, str) for v in left))
            or (key in allowed and not any(isinstance(v, str) or low <= (v, 0) <= high for v in left))
        ):
            raise ValueError(
                f"한 행이 함께 만족할 수 없는 조건이다: {key}. "
                "한 개체에 두 값이 모두 있다는 뜻이면 값마다 개체별 지표 조건을 둔다"
            )


def _dimension_contents(dimensions: list[Dimension]) -> list[str]:
    return [d.model_dump_json(exclude={"name"}) for d in dimensions]


def _placed_contents(dimensions: list[Dimension]) -> list[tuple[str, str]]:
    """차원의 내용을 결과에서 놓이는 자리와 짝짓는다."""
    return list(zip([d.ref for d in dimensions], _dimension_contents(dimensions), strict=True))


def repeated_dimensions(dimensions: list[Dimension]) -> list[str]:
    """이름만 다르고 내용이 같은 차원의 이름."""
    contents = _dimension_contents(dimensions)
    return [d.ref for d, content in zip(dimensions, contents, strict=True) if contents.count(content) > 1]


def _check_distinct(dimensions: list[Dimension]) -> None:
    """이름만 다른 같은 차원을 거절한다. 두 열이 늘 같은 값이라 서로 다른 행의 짝이 되지 않는다."""
    if repeated := repeated_dimensions(dimensions):
        raise ValueError(f"내용이 같은 차원이 두 번 있다: {repeated}. 한 개체 안의 짝은 IR로 적지 못한다")


_VALUE_AGGREGATES = {
    "avg": "평균", "median": "중앙값", "min": "최솟값", "max": "최댓값", "count_distinct": "가짓수",
    "percentile": "백분위수",
}


class _ValueSummary(_Model):
    """개체마다 하나인 값을 모으는 방식. `at`은 백분위수의 위치다."""

    aggregate: Literal["avg", "median", "min", "max", "count_distinct", "percentile"]
    at: float | None = Field(default=None, gt=0, lt=100)

    @model_validator(mode="after")
    def _check_position(self) -> Self:
        if (self.aggregate == "percentile") != (self.at is not None):
            raise ValueError("at은 percentile에만 쓰고, percentile에는 있어야 한다")
        return self

    @property
    def summary(self) -> str:
        """모으는 방식의 이름."""
        return _VALUE_AGGREGATES[self.aggregate] if self.at is None else f"하위 {self.at:g}% 위치의 값"


def _check_plain(value: DimensionRef) -> None:
    if value.bins is not None or value.grain is not None:
        raise ValueError("집계할 값에는 bins와 grain을 쓰지 않는다")


class ValueDivisor(_ValueSummary):
    """`divide`로 나눌 차원값의 집계. 뜻과 적는 방법은 `ValueAggregate`와 같다."""

    per: str
    of: DimensionRef

    @model_validator(mode="after")
    def _check_value(self) -> Self:
        _check_plain(self.of)
        return self

    @property
    def ref(self) -> str:
        return f"{self.of.id or '경과 기간'}의 {self.summary}"


class EntityDimension(Counted):
    """개체마다 지표를 집계한 값으로 결과를 나누는 차원.

    주문의 판매자 수별 배송 일수는 per order, metric seller_count다. `filters`는 `MetricFilter`처럼
    이 개체별 집계에만 걸리고, 바깥 IR의 `filters`는 여기에 걸리지 않는다. 집계할 행이 없는 개체의
    값은 `MetricFilter`와 같다. 다만 `top_percent`와 `ntile`에서는 개수 지표도 그 개체를 순위에서 빼고 "값
    없음"으로 남긴다. "값 없음" 행은 지표로 집계할 원본 행이 있으면 지표가 비어도 남기고, 없으면
    뺀다(팔리지 않은 상품의 평균 판매 개수). 개체 속성이 온톨로지 차원으로 있으면 `DimensionRef`를 쓴다.

    `bins`는 `DimensionRef`처럼 값을 구간으로 묶는다. `top_percent`는 값이 큰 개체부터 그 비율까지면 참,
    나머지면 거짓이다. 비율을 곱하는 전체 수는 집계할 행이 있는 개체의 수다. 경계를 목록으로 적으면 크기가 다른
    구간으로 나눈다. [15, 40]의 값은 "상위 15%", "상위 15~40%", "나머지"이고, 조건의 값에도 그 이름을 적는다.
    `ntile`은 값이 큰 개체부터 개체 수가 같은 n개 등급으로 나눈 번호이고 1이 가장 크다. 개체 수가 나누어떨어지지
    않으면 앞 등급부터 하나씩 더 넣고, 값이 같으면 식별자나 차원값 순서로 나눈다. `smallest_first`이면 값이
    작은 쪽이 1이다. 셋은 함께 쓰지 않고, 셋 다 없으면 값 그대로 나눈다.
    `cumulative_share`는 값이 큰 개체부터 더한 비중(%)으로 등급을 나누고 A, B, C로 적는다. ABC 분석은 [80, 95]이고, 자기
    값까지 더한 비중이 80% 이하면 A, 95% 이하면 B, 나머지는 C다. 조건의 값에도 "A"처럼 적는다. 다른 셋과 함께 쓰지
    않고, 비율이나 `minus`, `divide`를 붙인 값에는 쓰지 않는다.
    질문이 묶음을 부를 이름을 정했으면 `labels`에 1등급이나 값이 큰 쪽부터 모두 적는다. `bins`는 작은 구간부터 적는다.
    `top_percent` 하나로 나누면 상위와 나머지의 이름 둘이다. `bins`가 아니면 조건의 값에도 이 이름을 적는다.
    개체를 고르기만 할 때는 IR의 `filters`에 `MetricFilter`를 쓴다. 지표로 고른 개체끼리 등급을 매기려면 `per`가
    같은 `MetricFilter`를 이 `filters`에 적는다. 고르지 않은 개체는 결과에서도 빠지므로 IR의 `filters`에
    되풀이하지 않는다. IR의 `filters`에만 적으면 등급은 모든 개체에서 매긴다.

    `per`에 개체 대신 차원 하나를 적거나 개체를 둘 이상 적는 방법과 `minus`, `divide`는 `MetricFilter`와 같다. 고객 주를
    주문당 매출로 다섯 등급으로 나누려면 metric product_amount, divide order_count, per customer_state, ntile 5다.
    `metric`에는 개체에 든 값의 평균처럼 `ValueDivisor`도 적는다. 판매자마다 인계부터 수령까지 걸린 평균 시간은 per
    seller이고, metric은 aggregate avg, per order, of는 unit hour인 `elapsed`다. 판매자의 주문당 매출 구간은
    metric product_amount, divide order_count, per seller다. 한 주문에 든 한 판매자의 상품 수로 나누려면 per
    ["order", "seller"], metric order_item_count다.
    """

    metric: str | ValueDivisor
    params: Params = {}
    minus: Subtrahend | None = None
    divide: EntityOperand | None = None
    per: Per
    filters: list[Filter] = []
    bins: list[float] | None = None
    cumulative_share: list[float] | None = None
    top_percent: float | list[float] | None = None
    ntile: int | None = Field(default=None, ge=2)
    smallest_first: bool = False
    labels: list[str] = []
    name: str

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.bins is not None:
            if self.top_percent is not None:
                raise ValueError("bins와 top_percent를 함께 쓰지 않는다")
            _check_bins(self.bins)
        if self.top_percent is not None:
            edges: list[float] = self.top_percent if isinstance(self.top_percent, list) else [self.top_percent]
            _check_bins(edges)
            if not 0 < edges[0] <= edges[-1] < 100:
                raise ValueError("top_percent의 경계는 0과 100 사이의 퍼센트다")
        if self.cumulative_share is not None:
            if self.bins is not None or self.top_percent is not None or self.ntile is not None:
                raise ValueError("cumulative_share는 bins, top_percent, ntile과 함께 쓰지 않는다")
            _check_bins(self.cumulative_share)
            if not 0 < self.cumulative_share[0] <= self.cumulative_share[-1] < 100:
                raise ValueError("cumulative_share의 경계는 0과 100 사이의 퍼센트다")
        if self.smallest_first and self.ntile is None:
            raise ValueError("smallest_first는 ntile과 함께만 쓴다")
        if self.ntile is not None and (self.bins is not None or self.top_percent is not None):
            raise ValueError("ntile은 bins, top_percent와 함께 쓰지 않는다")
        edges_of = self.bins or self.cumulative_share or self.top_percent
        groups = len(edges_of) + 1 if isinstance(edges_of, list) else 2 if edges_of is not None else self.ntile
        _check_labels(self.labels, groups)
        _check_operand(self.minus, self.divide)
        _check_one_step([item for item in self.filters if item not in self.chosen_by], self.minus, self.divide)
        _check_conflict(self.filters)
        return self

    @property
    def chosen_by(self) -> list[MetricFilter]:
        """차원의 개체를 고르는 조건."""
        return [
            item for item in self.filters
            if isinstance(item, MetricFilter) and set(per_concepts(item.per)) == set(per_concepts(self.per))
        ]

    @property
    def grades(self) -> list[str]:
        """값의 순서로 나눈 등급의 이름. 1등급이나 값이 큰 쪽부터 놓는다. 번호나 참·거짓으로 나누면 비어 있다."""
        if self.labels and self.bins is None:
            return self.labels
        if isinstance(self.top_percent, list):
            edges = [f"{edge:g}" for edge in self.top_percent]
            between = [f"상위 {low}~{high}%" for low, high in zip(edges[:-1], edges[1:], strict=True)]
            return [f"상위 {edges[0]}%", *between, "나머지"]
        return [chr(ord("A") + i) for i in range(len(self.cumulative_share) + 1)] if self.cumulative_share else []

    @property
    def is_ranked(self) -> bool:
        """값의 크기 순서로 묶어, 집계할 행이 없는 개체를 뺀다."""
        return self.top_percent is not None or self.ntile is not None or self.cumulative_share is not None

    @property
    def ref(self) -> str:
        return self.name


class PairDimension(_Model):
    """한 주문에 함께 든 서로 다른 값 둘의 짝으로 결과를 나누는 차원.

    `pair`는 짝을 이룰 차원의 id다. 가장 자주 함께 팔린 두 카테고리는 pair product_category, metric order_count다.
    결과 열은 `name`과 `<name>_2`이고, 글자순으로 앞선 값이 `name`에 온다. 순서만 다른 짝은 하나로 보고, 값이 없는
    상품은 짝에서 뺀다. 한 주문이 여러 짝에 들 수 있고, 짝이 없는 주문은 결과에 들지 않는다.

    상품 항목의 값에 건 조건은 짝의 양쪽에 모두 걸린다. 한쪽만 고르는 조건은 적지 못한다. `same`은 양쪽의 값이
    같아야 하는 차원이다. 한 판매자가 두 상품을 모두 보낸 짝은 pair product, same ["seller"]다.

    지표에는 `calc`로 `share` 하나만 쓴다. 분모는 결과에 나올 수 있는 짝이 하나라도 있는 주문이고, 한 주문이 여러 짝에
    들어 비중의 합은 100%를 넘을 수 있다. `each`, `split_by`, `totals`, 개체마다 집계하는 차원과 함께 쓰지
    않는다. `having`은 지표에 걸 수 있고 짝의 값에는 걸지 않는다.
    """

    pair: Literal["product_category", "product", "seller"]
    same: list[DimensionId] = []
    name: str

    @property
    def ref(self) -> str:
        return self.name


class SecondOfPair(PairDimension):
    """짝의 둘째 값을 담는 결과 열. IR에는 적지 않고 컴파일할 때 `PairDimension` 뒤에 붙인다."""

    @property
    def ref(self) -> str:
        return f"{self.name}_2"


Dimension = DimensionRef | EntityDimension | PairDimension


class Each(_Model):
    """지표를 시간 차원의 기간마다 집계한 뒤 그 값들을 `stat`으로 다시 집계한다.

    월평균 매출은 grain month, stat avg다. 시간 범위에 걸친 기간을 모두 세고, 집계할 행이 없는 기간의
    개수와 합 지표는 0이다. 그 밖의 지표는 그 기간을 뺀다. `skip_empty`이면 개수와 합 지표도 집계할 행이
    없는 기간을 뺀다(판매가 있던 달만 센 월평균). 결과를 같은 시간 차원의 더 큰 단위로 나눴으면
    행마다 거기에 드는 기간만 센다(연도별 월평균, 요일별 하루 평균). 같은 시간 차원에 다른 조건을 걸었으면
    그 조건을 만족하는 날이 하루라도 있는 기간만 센다(평일 조건이면 하루 평균은 평일만, 월평균은 모든 달).
    기간이 통째로 들지 않는 단위로는 나누지 않는다(월평균을 날짜별로, 주평균을 월별로).
    `dimension`은 기간을 나누는 시간 차원이고, 시작과 끝이 있는 범위가 IR이나 지표의 `filters`에 있어야 한다.
    """

    dimension: DimensionId
    grain: Literal[Grain.DAY, Grain.WEEK, Grain.MONTH, Grain.QUARTER, Grain.YEAR]
    stat: Literal["avg", "median", "min", "max"]
    skip_empty: bool = False


class Top(_Model):
    """결과 행마다 지표 값이 큰 `per` 개체 `n`개의 값만 더한다. 값이 같으면 식별자 순서로 고른다.

    판매자 주마다 매출 상위 5개 상품의 매출 합은 product_amount에 per product, n 5를 적는다. 전체에서 차지하는 비중은
    `top` 없는 같은 지표로 `divide`한다. 여러 개체에 겹쳐 세는 개수(고객 수, 주문 수)와 비율에는 쓰지 않는다.
    개체를 결과 행에 하나씩 놓으려면 `Limit.per`를 쓴다.
    """

    per: str
    n: int = Field(ge=1)


class Measure(Counted):
    """지표 하나를 집계하는 조건. 지표마다 따로 집계해 결과의 차원값으로 결합한다.

    `filters`는 IR의 `filters`에 더해 이 지표에만 건다(전체 리뷰 수 옆의 1~2점 리뷰 수). 모든 지표에
    거는 조건은 IR의 `filters`에 적는다. `Having`까지 좁히지 않으려는 조건은 지표마다 적는다.

    `split_by`는 이 지표만 결과의 차원과 다른 차원으로 나눈다. 키는 `dimensions`의 참조 이름이고 값은 대신 쓸
    차원의 id다. `{"purchase_date": "delivered_date"}`이면 주문한 달로 나눈 행에 그달에 도착한 주문 수를 놓는다.
    지표마다 세는 대상이 달라 도시나 주 같은 차원이 여럿이면, 질문이 따로 말하지 않는 한 각 지표를 그 대상의
    차원으로 나눈다. `grain`과 `bins`는 결과의 차원을 따르고, 대신 쓸 차원은 값의 종류(시간, 수치, 범주)가
    같아야 한다. 도시와 주를 `dimensions`에 모두 적었으면 둘을 함께 바꾼다. 값이 `null`이면 그 차원으로 나누지
    않은 값을 모든 행에 놓는다(요일별 비율 옆의 전체 비율). IR의 `filters`는 달리 나눈 지표에도 그대로 걸린다.
    고객 주를 SP로 좁히면 판매자 주로 나눈 값도 SP 고객의 주문만 세고, 나누지 않은 비율도 전국이 아니라 SP의
    비율이 된다. 결과 행만 고르려면 `DimensionHaving`을, 한 지표만 좁히려면 그 지표의 `filters`를 쓴다.

    결합할 때 어느 한 지표에만 있는 차원값도 행으로 남긴다. 값이 없는 개수와 합 지표는 0으로 채우고, 그
    밖의 지표는 비운다. `null`로 나누지 않은 지표는 행을 더하지 않는다.
    """

    params: Params = {}
    filters: list[Filter] = []
    split_by: dict[str, str | None] = {}
    each: Each | None = None
    top: Top | None = None

    def split(self, dimensions: list[Dimension]) -> list[Dimension]:
        """결과의 차원을 이 지표가 실제로 나누는 차원으로 바꾼다."""
        result: list[Dimension] = []
        for dimension in dimensions:
            if dimension.ref not in self.split_by:
                result.append(dimension)
                continue
            target = self.split_by[dimension.ref]
            if target is not None:
                result.append(dimension.model_copy(update={"id": target, "name": dimension.ref}))
        return result


class Share(_Model):
    """지표 값을 더 넓은 묶음의 같은 지표 값으로 나눈 비율.

    분모는 `within`에 적은 차원으로만 나눠 지표를 다시 집계한 값이다. `within`이 비어 있으면
    전체다. 분모에도 IR의 `filters`와 그 지표의 `filters`가 걸리고, `having`과 `limit`은 걸리지 않는다. 고객 수처럼
    겹쳐 세지 않는 지표도 분모를 다시 세므로, 주(state)별 비중의 합은 100%를 넘을 수 있다.
    코호트 리텐션은 within에 코호트 차원을 두어 코호트 크기로 나눈다.
    """

    type: Literal["share"]
    within: list[str] = []


class RunningTotal(_Model):
    """`along` 차원의 순서로 앞 행까지 더한 누적값. 나머지 차원마다 따로 누적한다.

    `along`은 시간 차원(시간대, 요일 같은 단위도 된다), `elapsed`, 수치 차원(마지막 구매 후 경과일),
    `top_percent`가 아닌 `EntityDimension` 가운데 하나고, 값이 작은 행부터 더한다. 값이 없는 행은 마지막에 더한다.

    `largest_first`면 `along` 대신 지표 값이 큰 행부터 결과 전체에서 더한다. 값이 같으면 차원값 순서로 더한다. 매출이 큰
    카테고리부터 쌓은 누적 비중은 `share` 뒤에 이것을 둔다. 순번을 함께 물으면 `rank`의 `is_unique`를 쓴다.
    `within`을 적은 `share` 뒤에는 쓰지 않고, 뒤에 `minus`를 두지 않는다.
    """

    type: Literal["running_total"]
    along: DimensionId | None = None
    largest_first: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.along is None) != self.largest_first:
            raise ValueError("running_total에는 along과 largest_first 가운데 하나만 적는다")
        return self


class Step(_Model):
    """`along` 순서로 이웃한 행과의 비율. 나머지 차원마다 따로 잇는다.

    `to`가 `next`면 다음 행의 값을 이 행의 값으로 나누고, `previous`면 이 행의 값을 앞 행의 값으로 나눈다. 이웃한 행이
    없으면 비운다. n번째 구매를 한 고객 가운데 다음 구매로 넘어간 비율은 purchase_number로 나눈 customer_count에
    next를 적는다. 앞 단계로 돌아보는 비율이면 previous다. 기간을 정해 견주려면 `change`를 쓴다. `along`에 쓸 수 있는
    차원은 `running_total`과 같다. `along` 값이 빈 행("값 없음")은 이웃으로 보지 않고 그 행의 값도 비운다.
    """

    type: Literal["step"]
    along: DimensionId
    to: Literal["next", "previous"]


class Rank(_Model):
    """값이 큰 행부터 1로 매긴 순위. 값이 같으면 순위도 같고, 값이 없으면 비운다.

    `within`에 적은 차원마다 따로 매긴다. 비어 있으면 결과 전체다. `having`과 `limit`으로 빠지는 행도 넣어 매긴다.
    고객 주별 매출 옆에 순위를 놓으려면 product_amount를 하나 더 적고 `rank`를 붙인다. 다른 지표로 나눈 값의 순위는
    `divide` 뒤에 `rank`를 잇는다.
    1위부터 놓으려면 이 열을 오름차순으로 정렬한다.
    `is_unique`면 값이 같은 행에도 차원값 순서로 서로 다른 번호를 매긴다(순번).
    `after_having`이면 `having`을 만족하는 행끼리 매긴다.
    """

    type: Literal["rank"]
    within: list[str] = []
    is_unique: bool = False
    after_having: bool = False


class MovingAverage(_Model):
    """`along` 차원의 순서로 그 행까지 이어진 `n`개 기간의 지표 값을 평균한 값.

    기간마다 지표를 집계한 뒤 평균한다. `n`개 기간의 값이 다 있지 않으면 비운다. 결과를 시간 차원
    하나로만 나눈 개수와 합 지표는 집계할 행이 없는 기간의 값을 0으로 본다. 범위의 처음 `n` - 1개
    행은 범위보다 앞선 기간의 값으로 채우므로 시간 범위를 넓혀 적지 않는다. 나머지 차원마다 따로
    계산한다.
    """

    type: Literal["moving_average"]
    along: DimensionId
    n: int = Field(ge=2)


class Change(_Model):
    """같은 지표를 `time_dimension`에서 `shift` `unit`만큼 이전인 비교 기간에 다시 잰 값과 비교한다.

    결과를 그 시간 차원으로 나눴으면 행마다 비교하고(월별 매출의 전월 대비), 나누지 않았으면
    그 차원에 걸린 범위(IR이나 지표의 `filters`)를 통째로 비교 기간으로 옮긴다(올해 3~5월과 작년 3~5월). 이때 범위에는
    시작과 끝이 모두 있어야 한다. 이 경우 비교 기간에만 있는 차원값도 행으로 남긴다(올해 매출이 없는
    카테고리의 지난해 대비 매출). 지표마다 기간을 `filters`로 나눠 적지 않고 이 계산을 쓴다.

    비교 기간의 값은 IR의 시간 범위 밖에 있어도 가져온다. 시간 차원으로 나눴으면 `unit`은 비교할 시점이 그 grain의
    시작 시점이 되는 단위만 쓴다(월별 결과에 day나 week는 쓰지 않는다). 비교할 달에 같은 날이 없으면 그 달의 말일과
    비교한다(3월 29~31일의 한 달 전은 모두 2월 28일).

    개체별 지표 조건(MetricFilter) 안의 기간은 비교 기간으로 옮기지 않고 그대로 둔다. 같은 개체가 비교 기간에 낸
    값과 비교한다. 개체를 묶는 차원(`EntityDimension`)의 `filters`에 있는 기간도 그대로 둔다.

    비교할 시간 차원의 기간은 `DimensionFilter`로 고르지 않고 `TimeRangeFilter`로 적는다. 결과에서 보일 행은
    `DimensionHaving`으로 고른다. `DimensionFilter`로 날짜를 거는 것은 하루를 빼는 조건(`!=`, `not_in`)만 되고, 두
    기간에 그대로 건다. 일별 결과에서는 그 조건도 쓰지 않는다. 요일이나 시간대를 고르는 조건은 쓸 수 있고 두 기간에
    그대로 건다.

    주문에 딸린 시각으로 비교할 때는 같은 주문의 다른 시각으로 결과를 나누거나 기간을 걸지 않는다. 구매 기간만 작년으로
    옮기면 그 주문은 작년에 배송되어, 올해 배송 월의 행이나 올해 배송 기간에 남지 않는다. 다른 시각의 요일과 시간대는
    쓸 수 있다.

    `pct_change`는 비율이다(12% 감소는 -0.12). `having`의 값도 비율로 적는다.
    """

    type: Literal["change"]
    time_dimension: DimensionId
    shift: int = Field(ge=1)
    unit: PeriodUnit
    output: Literal["previous", "difference", "pct_change"]

    def compared_in(self, dimensions: list[Dimension]) -> list[DimensionRef]:
        """`dimensions` 가운데 비교할 시간 차원."""
        return [ref for ref in dimensions if isinstance(ref, DimensionRef) and ref.id == self.time_dimension]


class Minus(Measure):
    """같은 결과 행에서 다른 지표를 뺀다. 앞에 계산이 있으면 두 지표에 모두 그 계산을 한 뒤 뺀다.

    `absolute`이면 차이의 절댓값이다. 한쪽 값이 비면 차이도 비운다. `filters`, `split_by`, `each`는 뺄
    지표에만 걸리고, 앞에 적은 지표의 것은 뺄 지표에 걸리지 않는다. 상품 매출 구성비와 배송비 구성비의 차이는
    `share` 뒤에 `minus`를 둔다.

    `divide` 뒤에 두면 비율끼리 뺀다(주별 배송비 비율과 전국 비율의 차이). 뺄 지표도 `divide`에 적은 지표로
    나눈다. 이때 나눌 지표는 뺄 지표의 `split_by`에 적힌 차원만 그것을 따르고, `params`, `filters`, `each`는
    `divide`에 적은 것을 그대로 쓴다.

    `metric`에는 `Divide`처럼 이름을 붙인 지표도 적을 수 있다. 앞에 적은 계산과 같은 계산을 한 열의 이름이어도 된다.
    """

    type: Literal["minus"]
    metric: str
    absolute: bool = False


class EntityMetric(Counted):
    """개체마다 집계한 값. 그 값을 다시 집계하려고 `ValueAggregate.of`에 적는다. 개체는 `ValueAggregate.per`다.

    `filters`, `minus`, `divide`는 `MetricFilter`와 같고, 바깥 IR의 `filters`는 여기에 걸리지 않는다. 개체에 든 차원값을
    먼저 하나로 모아야 하면 `metric`에 그 집계를 적는다. 집계할 행이 없는 개체는 개수 지표도 0으로 세지 않고 뺀다.
    `per`가 주문이나 상품 항목이면 `orders`를 바깥과 같게 적는다.
    """

    metric: str | ValueDivisor
    params: Params = {}
    filters: list[Filter] = []
    minus: Subtrahend | None = None
    divide: EntityOperand | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _check_operand(self.minus, self.divide)
        _check_one_step(self.filters, self.minus, self.divide)
        _check_conflict(self.filters)
        return self


type PerEntity = EntityDimension | MetricFilter | EntityMetric


def _entity_filters(entity: PerEntity) -> Iterator[Filter]:
    yield from _flat_filters(entity.filters)
    for operand in (entity.minus, entity.divide):
        if operand is not None and operand.filters is not None:
            yield from _flat_filters(operand.filters)


class Divide(Measure):
    """같은 결과 행에서 다른 지표로 나눈다. 나눌 값이 0이거나 한쪽 값이 비면 결과도 비운다.

    차원값의 가짓수, 평균, 중앙값, 최솟값, 최댓값으로 나누려면 `metric`에 `ValueDivisor`를 적는다. 판매자 도시
    한 곳당 판매 개수는 지표가 order_item_count이고 `metric`이 aggregate count_distinct, of seller_city, per
    order_item이다.

    `metric`에는 IR의 `metrics`에서 `calc` 없이 `name`을 붙인 지표의 이름도 적을 수 있다. 그러면 그 지표의
    `orders`, `filters` 같은 조건까지 그대로 나눌 지표가 되므로 여기에 다시 적지 않는다. `split_by`는 그 지표에 없는
    차원을 더 적을 수 있다.
    `ValueAggregate`에 붙인 이름은 적지 못한다.

    `filters`, `split_by`, `each`는 `Minus`처럼 나눌 지표에만 걸린다(그날 판매 수를 앞 기간의
    하루 평균으로 나눔). `split_by`를 적지 않으면 열에 있는 같은 지표의 것을 따른다. 같은
    지표의 열이 둘 이상이거나 그 열이 `null`로 나누지 않은 값이면 따르지 않는다. 두 지표의 `filters`와
    `split_by`가 같고 온톨로지에 그 비율 지표가 있으면 그 지표를 쓴다.
    같은 지표를 더 넓은 묶음의 값으로 나눌 때는 `share`를 쓴다. 행마다의 비율 옆에 전체 비율을 놓으려면
    나누어질 지표와 `divide`의 `split_by`에 모두 `null`을 적는다.

    `orders`는 나누어질 지표와 같게 적는다. 전체 주문 가운데 취소한 주문의 비율은 두 지표를 모두 `all`로 두고
    나누어질 지표의 `filters`에만 주문 상태를 건다. 나눌 지표에만 어떤 차원의 값이나 시간 범위를 조건으로 걸면
    나누어질 지표가 그 조건 밖의 값까지 세므로 거절한다. 결과를 그 차원으로 나눴으면 행마다 한 값만 세므로
    받는다(주마다 SP 매출의 몇 배인지).

    `divide` 뒤의 `change`는 비교 기간에서도 비율을 구한 뒤 비교한다. 결과를 그 시간 차원으로 나누지
    않았으면 나눌 지표의 `filters`에 있는 기간도 함께 비교 기간으로 옮긴다.
    """

    type: Literal["divide"]
    metric: str | ValueDivisor


def _picks_period(condition: DimensionFilter, row_grain: Grain | None) -> bool:
    """시간 차원의 조건이 비교할 기간이나 행을 고르는 것이라 두 기간에 그대로 걸 수 없는지.

    `row_grain`은 결과 행의 단위이고, 그 시간으로 나누지 않았으면 None이다. 하루를 빼는 조건은 일별 결과에서만 행을
    고른다.
    """
    grain = condition.dimension.grain
    if condition.value is None or (grain is not None and grain.is_extracted):
        return False
    leaves_out_days = condition.op.is_negative and grain in (None, Grain.DAY)
    return not leaves_out_days or row_grain is Grain.DAY


BLANK_IN_TOTALS = (RunningTotal, MovingAverage, Change, Step, Rank)
_OVER_ROWS = (RunningTotal, MovingAverage, Step, Rank)


def compared_time(change: Change, column: str | None, dimensions: list[Dimension]) -> str | None:
    """`dimensions`로 나눈 집계를 비교 기간에서 잴 때 기간을 옮길 시간 차원. 그대로 두는 집계면 None이다.

    `column`은 `change`를 하는 지표가 비교할 시간 차원을 놓은 결과 열이고, 그 시간으로 나누지 않았으면 None이다.
    """
    if column is None:
        return change.time_dimension
    return next((ref.id for ref in dimensions if isinstance(ref, DimensionRef) and ref.ref == column), None)


def divisor_of(minus: Minus, divide: Divide) -> Divide:
    """`divide` 뒤에 뺄 지표를 나눌 지표. 뺄 지표의 `split_by`에 적힌 차원은 그것을 따른다."""
    return divide.model_copy(update={"split_by": divide.split_by | minus.split_by})


Calc = Annotated[
    Share | RunningTotal | MovingAverage | Change | Minus | Divide | Step | Rank, Field(discriminator="type")
]

_CALC_CHAINS = frozenset(
    {
        (Share, RunningTotal), (Share, Change), (Share, Minus), (RunningTotal, Minus),
        (Divide, Change), (Divide, Minus), (Divide, Rank), (RunningTotal, Divide),
    }
)


class MetricRef(Measure):
    """결과의 지표 열 하나. `calc`가 있으면 지표 값 대신 그 계산 결과가 열이 된다.

    `each`가 있으면 기간마다 다시 집계한 값에 `calc`를 한다.

    `calc`는 적은 순서대로 앞 계산의 결과에 다음 계산을 한다. 둘을 이을 때는 `share` 뒤에
    `running_total`, `change`, `minus` 가운데 하나를 두거나, `divide` 뒤에 `change`나 `minus`를, `running_total` 뒤에
    `minus`나 `divide`를 둔다.
    `share` 뒤의 `change`는 비교 기간에서도
    비중을 구한 뒤 비교한다. 분모의 기간은 시간 범위를 통째로 비교 기간으로 옮길 때와 `within`에 그 시간 차원이 있을
    때 함께 옮긴다. 결과를 그 시간 차원으로 나누고 `within`에 넣지 않았으면 분모는 원래 범위의 전체 그대로다.

    `hidden`이면 계산해서 `order_by`나 `having`에만 쓰고 결과 열로 내지 않는다. 질문이 다른 값을 보여 달라고
    하고 정렬이나 조건에 쓴 값은 묻지 않았을 때 쓴다(매출이 큰 판매자 5곳의 평균 배송 일수). 순위만 물으면 순위를
    정한 값을 숨기지 않는다.

    `params`에는 지표가 받는 파라미터의 값을 적는다(45일 내 재구매율은 `{"days": 45}`). 값만 다른
    같은 지표를 여러 열로 두면 `name`을 붙인다.
    """

    id: str
    calc: list[Calc] = []
    name: str | None = None
    hidden: bool = False

    @property
    def ref(self) -> str:
        return self.name or self.id


class ValueAggregate(Measure, _ValueSummary):
    """개체마다 하나인 차원값을 집계한 결과의 지표 열.

    인계부터 도착까지 걸린 일수의 평균은 per order, of는 carrier_date부터 delivered_date까지의 `elapsed`다.
    `count_distinct`는 서로 다른 값의 가짓수다. 상품을 보낸 판매자가 있는 도시의 수는 of seller_city, per
    order_item이다. 늘 함께 나누는 차원(`group_with`)까지 한 값으로 보아, 이름이 같아도 주가 다른 도시는 따로 센다.
    고객,
    상품처럼 개체를 세는 것은 온톨로지의 개수 지표를 쓴다. `of`에는 `bins`와 `grain` 없이, `count_distinct`면
    범주 차원을, 나머지는 수치 차원이나 `elapsed`를 적는다. `per`는 값을 한 번씩 셀 개체이고, 그 개체 하나에 값이 하나로
    정해져야 한다. 같은 값도 `per`에 따라 평균이 다르다. 고객의 마지막 구매 후 경과일은 per customer면 고객 평균이고 per
    order면 주문이 많은 고객을 그만큼 더 센 평균이다. `orders`는 `per` 하나가 주문 하나에 속하거나(상품 항목, 결제, 리뷰
    등) 상품의 속성을 집계할 때만 `all`로 둔다.

    값이 없는 개체는 빼고 센다. 두 시점의 순서가 뒤바뀐 기간은 음수로 두고 함께 집계한다. 같은 뜻의 지표가
    있으면 그 지표를 쓰고, 개체마다 지표를 집계한 값으로 나누거나 거르려면 `EntityDimension`이나 `MetricFilter`를 쓴다.

    개체마다 지표를 집계한 값을 다시 집계하려면 `of`에 `EntityMetric`을 적는다. 주문마다 구한 배송비의 중앙값은
    aggregate median, per order이고 of는 metric freight_amount다. 개체마다 집계할 때 거는 조건은 of의
    `filters`에 적는다. `percentile`은 값이 작은 쪽부터 센 위치의 값이고 위치는 `at`에 적는다. 판매자별 주문
    수의 하위 10%가 갈리는 값은 at 10, per seller, of metric order_count다. 상위 10%가 갈리는 값은 at 90이다.
    `per`에 개체를 둘 이상 적으면 조합마다 한 번 센다.
    `hidden`은 `MetricRef`와 같다.
    """

    per: Per
    of: DimensionRef | EntityMetric
    calc: list[Calc] = []
    name: str
    hidden: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.params:
            raise ValueError("차원값의 집계는 파라미터를 받지 않는다")
        if isinstance(self.of, DimensionRef):
            _check_plain(self.of)
        elif self.aggregate == "count_distinct":
            raise ValueError("개체마다 집계한 지표의 가짓수는 세지 않는다. of에 범주 차원을 적는다")
        if self.aggregate == "count_distinct" and not isinstance(self.per, str):
            raise ValueError("가짓수는 per에 개체 하나만 적는다")
        return self

    @property
    def ref(self) -> str:
        return self.name


type Aggregated = str | ValueAggregate | ValueDivisor


def _source_of(metric: Aggregated) -> str | tuple[str, float | None, Per, DimensionRef | EntityMetric]:
    """무엇을 집계하는지 견줄 값. 차원값의 집계는 이름과 조건을 뺀다."""
    return metric if isinstance(metric, str) else (metric.aggregate, metric.at, metric.per, metric.of)


def _name_of(metric: str | ValueDivisor) -> str:
    return metric if isinstance(metric, str) else metric.ref


def _metric_kind(value: object) -> str:
    aggregates = "aggregate" in value if isinstance(value, dict) else isinstance(value, ValueAggregate)
    return "value" if aggregates else "metric"


ResultMetric = Annotated[
    Annotated[MetricRef, Tag("metric")] | Annotated[ValueAggregate, Tag("value")],
    Discriminator(_metric_kind),
]


class Having(Counted):
    """결과 행마다 집계한 지표에 거는 조건(SQL의 HAVING). 결과에 없는 지표도 쓸 수 있다.

    `calc`를 하기 전의 지표 값과 비교하고, 행은 `calc`를 마친 뒤에 거른다. IR의 `filters`만 걸리고 지표
    열의 `filters`는 걸리지 않는다. `metric`에 `metrics`에서 붙인 지표의 이름을 적으면 `ColumnHaving`으로 읽는다.
    """

    metric: str
    params: Params = {}
    op: Op
    value: Number | list[Number]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.op not in _COMPARISON_OPS:
            raise ValueError("having에는 비교 연산자와 between만 쓴다")
        _check_value(self.op, self.value)
        return self


class ColumnHaving(_Model):
    """결과 행마다 지표 열의 값에 거는 조건. `column`은 `metrics`의 참조 이름이다.

    `calc`, `filters`, `split_by`, `each`를 모두 마친 값과 비교한다(비중이 5% 이상인 카테고리). 이
    가운데 아무것도 없는 지표 열은 `Having`으로 적고, 차원값을 집계한 열은 늘 여기에 적는다.
    """

    column: str
    op: Op
    value: Number | list[Number]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.op not in _COMPARISON_OPS:
            raise ValueError("having에는 비교 연산자와 between만 쓴다")
        _check_value(self.op, self.value)
        return self


class DimensionHaving(_Model):
    """결과 행의 차원 값에 거는 조건. `dimension`은 `dimensions`의 참조 이름이다.

    `filters`와 달리 집계와 `calc`를 마친 뒤 행만 거르므로 비중의 분모, 누적값, 비교 기간의 값이 바뀌지
    않는다. 전체를 분모로 둔 비중에서 일부 차원값만 보일 때 쓴다.
    `bins`로 묶은 차원에는 쓰지 않는다.
    """

    dimension: str
    op: Op
    value: Scalar | list[Scalar] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _check_value(self.op, self.value)
        return self


class Spread(_Model):
    """차원 하나의 값을 열로 놓은 교차표. 나머지 차원은 행에 남고, 칸에는 지표 하나의 값이 들어간다.

    `dimension`은 `dimensions`의 참조 이름이다. `n`은 열로 놓을 값의 수이고, `calc`를 하기 전의 지표를 그
    차원으로만 나눠 구한 값이 큰 것부터 고른다. 이때 빈 값은 고르지 않는다. 주문 요일을 행으로, 주문이 많은 고객
    주 3개를 열로 보려면 `dimensions`에 주문 요일과 customer_state를 두고 `spread`에 customer_state와 3을
    적는다. 그 차원에 `having`을 걸면 조건에 맞는 값에서 고른다. `n`이 없으면 모든 값이 열이 된다. 질문이 열이나
    교차표를 말했을 때만 쓴다. "표로 보여 줘"만으로는 쓰지 않는다. 그때는 두 차원을 모두 행으로 둔다. 열마다
    조건을 적을 수 있으면 지표별 `filters`로도 된다. 집계할 행이 없는 칸은 개수와 합, 그 비중이면 0이고 그 밖의
    지표는 빈 값이다. 지표에 `having`을 걸면 조건에 맞지 않는 칸과 집계할 행이 없는 칸이 모두 빈 값이다.
    """

    dimension: str
    n: int | None = Field(default=None, ge=1)


class OrderBy(_Model):
    """결과를 정렬하는 지표나 차원 하나.

    정렬 기준의 값이 같은 행은 결과의 차원으로 순서를 정한다. 차원이 여럿이면 IR에 적힌 순서대로, 모두 오름차순으로
    본다. `limit`으로 자를 때도 같은 순서로 남길 행을 정한다.
    """

    by: str
    direction: Literal["asc", "desc"] = "asc"


class Limit(_Model):
    """`order_by` 순서로 앞의 n행만 남긴다.

    `per`가 있으면 그 차원 값마다 n행씩 남긴다. 이때 결과는 `per` 차원으로 묶어 보이고, 묶음
    안의 순서와 순위는 `order_by`가 정한다.
    """

    n: int = Field(ge=1)
    per: list[str] = []


def operands_of(metric: ResultMetric) -> list[Minus | Divide]:
    """지표 열에서 빼거나 나누는 지표. `column_uses`가 첫 자리 뒤에 내는 순서와 같다."""
    found: list[Minus | Divide] = []
    for calc in metric.calc:
        if isinstance(calc, (Minus, Divide)):
            found.append(calc)
        if isinstance(calc, Minus) and isinstance(first := metric.calc[0], Divide):
            found.append(divisor_of(calc, first))
    return found


@dataclass(frozen=True)
class MetricUse:
    """지표나 차원값의 집계를 한 번 집계하는 자리와, 그 집계에 걸리는 것."""

    name: str
    metric: Aggregated
    params: Params
    orders: OrderScope
    dimensions: list[Dimension]
    filters: list[Filter]
    per: Per | None = None
    having_pair: PairDimension | None = None


def _operand_named(
    calc: Divide | Minus, before: list[Calc], named: dict[str, MetricRef], used: set[str]
) -> MetricRef | None:
    """`calc`에 적은 이름이 가리키는 지표. `calc`가 따로 정한 것과 어긋나면 풀지 않는다. 찾은 이름은 `used`에 더한다."""
    target = named.get(calc.metric) if isinstance(calc.metric, str) else None
    if target is None or not _adds_nothing(calc, target):
        return None
    if target.calc and not (isinstance(calc, Minus) and _same_steps(target, before, _with_target(calc, target))):
        return None
    used.add(target.ref)
    return target


def _with_target[C: Divide | Minus](calc: C, target: MetricRef) -> C:
    written = Measure.model_fields.keys() & target.model_fields_set
    fields = {name: getattr(target, name) for name in written}
    if calc.split_by:
        fields["split_by"] = target.split_by | calc.split_by
    return calc.model_copy(update={"metric": target.id, **fields})


def _same_steps(target: MetricRef, before: list[Calc], minus: Minus) -> bool:
    """`minus` 앞의 계산을 뺄 지표에 하면 `target`의 열이 되는지."""
    steps = [divisor_of(minus, calc) if isinstance(calc, Divide) else calc for calc in before]
    return [calc.model_dump() for calc in steps] == [calc.model_dump() for calc in target.calc]


def _adds_nothing(calc: Divide | Minus, named: MetricRef) -> bool:
    """`calc`에 적은 조건이 비었거나 이름이 가리킨 지표의 것과 같은지. `split_by`는 서로 다른 차원을 적었으면 된다."""
    if any(named.split_by.get(key, value) != value for key, value in calc.split_by.items()):
        return False
    return all(
        getattr(calc, name) in (field.get_default(call_default_factory=True), getattr(named, name))
        for name, field in Measure.model_fields.items()
        if name != "split_by"
    )


def _dimension_refs(dimensions: list[object]) -> dict[str, str]:
    """결과 차원의 참조 이름과, 한 번만 쓴 id를 참조 이름에 잇는다."""
    pairs = [
        (item, item) if isinstance(item, str) else (item.get("id"), item.get("name") or item.get("id"))
        for item in dimensions if isinstance(item, str | dict)
    ]
    pairs = [(id_, ref) for id_, ref in pairs if isinstance(id_, str | None) and isinstance(ref, str)]
    ids = [id_ for id_, _ in pairs]
    by_id = {id_: ref for id_, ref in pairs if id_ and ref and ids.count(id_) == 1}
    return by_id | {ref: ref for _, ref in pairs if ref}


def _with_split_aligned(measure: object, refs: dict[str, str]) -> object:
    """`calc`까지 `split_by`를 고친다. 뒤집은 짝은 되돌리고, id로 적은 키는 참조 이름으로 바꾼다.

    같은 차원끼리의 짝은 뺀다. `minus`에서는 나눌 지표의 `null`을 되돌리는 표기라 남긴다.
    """
    if not isinstance(measure, dict):
        return measure
    aligned = dict(measure)
    if isinstance(split := measure.get("split_by"), dict):
        turned = [
            (target, ref) if ref not in refs and isinstance(target, str) and target in refs else (ref, target)
            for ref, target in split.items()
        ]
        aligned["split_by"] = {
            refs.get(ref, ref): target for ref, target in turned
            if measure.get("type") == "minus" or not isinstance(target, str) or ref not in refs
            or refs.get(target) != refs[ref]
        }
    if isinstance(calcs := measure.get("calc"), list):
        aligned["calc"] = [_with_split_aligned(calc, refs) for calc in calcs]
    return aligned


def _with_divisors_split(metrics: list[Any]) -> list[Any]:
    """`split_by`를 적지 않은 나눌 지표에, 열에 하나뿐인 같은 지표의 `split_by`를 적는다."""
    columns = [metric for metric in metrics if isinstance(metric, dict) and not metric.get("calc")]
    ids = [metric.get("id") for metric in columns]
    splits = {
        metric["id"]: split for metric in columns
        if isinstance(metric.get("id"), str) and ids.count(metric["id"]) == 1
        and isinstance(split := metric.get("split_by"), dict) and split and None not in split.values()
    }

    def follow(calc: object) -> object:
        if not isinstance(calc, dict) or calc.get("type") != "divide" or "split_by" in calc:
            return calc
        target = calc.get("metric")
        return {**calc, "split_by": splits[target]} if isinstance(target, str) and target in splits else calc

    return [
        {**metric, "calc": [follow(calc) for calc in metric["calc"]]}
        if isinstance(metric, dict) and isinstance(metric.get("calc"), list) else metric
        for metric in metrics
    ]


def _named_dimension(item: object) -> str | None:
    """차원 자리에 이름만 적은 조건의 그 이름."""
    if not isinstance(item, dict) or item.get("kind") != "dimension":
        return None
    dimension = item.get("dimension")
    return dimension["name"] if isinstance(dimension, dict) and dimension.keys() == {"name"} else None


class IR(_Model):
    """질문 하나를 적은 IR.

    참조 이름(ref): 지표와 차원은 `name`이 있으면 그 값으로, 없으면 `id`로 서로를
    가리킨다(`order_by.by`, `limit.per`, `having.dimension`, `calc.within`, `calc.along`). 한 IR 안에서
    참조 이름은 겹치지 않아야 한다. 같은 차원을 grain만 바꿔 두 번 쓰거나 `dimensions`에
    `elapsed`를 쓸 때는 `name`을 붙인다.

    `totals`는 결과 끝에 합계 행 하나를 더한다. `all`은 행 값을 더하지 않고 `filters`만 건 전체로
    지표를 다시 집계한다. 지표의 `filters`와 `each`는 그대로 걸고, `split_by`는 나눌 차원이 없어 쓰지 않는다.
    이때 `share`는 1이다. `shown`은 `having`과 `limit`을 거쳐 결과에 남은 행의
    값을 더한다(상위 10곳의 합계). 여러 행에서 센 고객은 그만큼 더해지므로 합이 실제 고객 수보다 클 수
    있다. 두 방식 모두 `running_total`, `moving_average`, `change`, `step`, `rank`를 붙인 지표는 비운다. 비우지 않는
    평균, 중앙값, 비율 지표, 차원값의 집계나 `each`, `divide`, 값이 `null`인 `split_by`가 있으면 `shown`을 쓰지 않는다.
    `hidden`인 지표는 합계 행에 나오지 않으므로 이 제한을 받지 않는다.
    """

    metrics: list[ResultMetric] = Field(min_length=1)
    dimensions: list[Dimension] = []
    filters: list[Filter] = []
    having: list[Having | ColumnHaving | DimensionHaving] = []
    order_by: list[OrderBy] = []
    limit: Limit | None = None
    totals: Literal["all", "shown"] | None = None
    spread: Spread | None = None

    @model_validator(mode="before")
    @classmethod
    def _align_splits(cls, data: object) -> object:
        """뜻이 하나로 정해지는 `split_by` 표기를 바로잡고, 나눌 지표가 열에 있는 같은 지표의 것을 따르게 한다."""
        if not isinstance(data, dict) or not isinstance(data.get("metrics"), list):
            return data
        refs = _dimension_refs(data.get("dimensions") or [])
        metrics = [_with_split_aligned(metric, refs) for metric in data["metrics"]]
        return {**data, "metrics": _with_divisors_split(metrics)}

    @model_validator(mode="before")
    @classmethod
    def _move_named_filters(cls, data: object) -> object:
        """`filters`에 결과 차원의 이름으로 적은 조건을 `having`으로 옮긴다.

        `calc`, `totals`, `spread`가 있거나 `split_by`로 나누지 않은 지표가 있으면 어디에 거느냐에 따라 값이
        달라지므로 옮기지 않는다.
        """
        if not isinstance(data, dict) or data.get("totals") or data.get("spread"):
            return data
        metrics, dimensions, filters = (data.get(key) or [] for key in ("metrics", "dimensions", "filters"))
        if not all(isinstance(items, list) for items in (metrics, dimensions, filters)):
            return data
        columns = [item for item in metrics if isinstance(item, dict)]
        splits = [split for item in columns if isinstance(split := item.get("split_by"), dict)]
        if any(item.get("calc") for item in columns) or any(None in split.values() for split in splits):
            return data
        names = {item["name"] for item in dimensions if isinstance(item, dict) and isinstance(item.get("name"), str)}
        moved = [item for item in filters if _named_dimension(item) in names]
        if not moved:
            return data
        having = [
            {**{key: value for key, value in item.items() if key != "kind"}, "dimension": _named_dimension(item)}
            for item in moved
        ]
        kept = [item for item in filters if item not in moved]
        return {**data, "filters": kept, "having": [*(data.get("having") or []), *having]}

    @model_validator(mode="after")
    def _check(self) -> Self:
        object.__setattr__(self, "filters", self._with_chosen_entities())
        object.__setattr__(self, "having", self._with_columns_resolved())
        self._check_divisor_names()
        object.__setattr__(self, "metrics", self._with_operands_resolved())
        dimension_refs = [d.ref for d in self.dimensions]
        refs = [m.ref for m in self.metrics] + dimension_refs
        duplicated = {r for r in refs if refs.count(r) > 1}
        if duplicated:
            raise ValueError(f"참조 이름이 겹친다: {sorted(duplicated)}. name을 붙인다")

        _check_distinct(self.dimensions)
        _check_conflict(self.filters)
        self._check_pair(refs)
        for ref in self.dimensions:
            if not isinstance(ref, DimensionRef) or ref.bins or ref.elapsed is None:
                continue
            if ref.elapsed.unit == "hour":
                raise ValueError(f"'{ref.ref}'는 소수까지 잰 시간이라 결과를 나누지 못한다. bins로 묶거나 day로 센다")

        dimensions = dict(zip(dimension_refs, self.dimensions, strict=True))
        order_refs = [order.by for order in self.order_by]
        if len(order_refs) != len(set(order_refs)):
            raise ValueError("order_by에 같은 이름이 두 번 있다")
        for order in self.order_by:
            if order.by not in refs:
                raise ValueError(f"order_by.by '{order.by}'가 지표나 차원의 참조 이름이 아니다")
        for metric in self.metrics:
            if len(metric.calc) > 1 and tuple(map(type, metric.calc)) not in _CALC_CHAINS:
                raise ValueError(
                    "calc는 하나만 쓰거나, share 뒤에 running_total, change, minus 가운데 하나를 잇거나, "
                    "divide 뒤에 change, minus, rank 가운데 하나를 잇거나, running_total 뒤에 minus나 divide를 잇는다"
                )
            self._check_split(metric, dimensions)
            self._check_ratio(metric)
            for calc in metric.calc:
                self._check_calc(calc, metric, dimensions)
        self._check_measures()
        self._check_hidden()
        for having in self.having:
            if isinstance(having, ColumnHaving):
                self._check_column_having(having)
            if isinstance(having, DimensionHaving):
                if having.dimension not in dimensions:
                    raise ValueError(f"having.dimension '{having.dimension}'이 IR의 차원이 아니다")
                compared = dimensions[having.dimension]
                if isinstance(compared, PairDimension):
                    raise ValueError("짝으로 나누는 차원에는 having을 걸지 않는다")
                if compared.bins is not None:
                    raise ValueError(f"having.dimension '{having.dimension}'은 bins로 묶어 비교할 값이 없다")

        if self.limit is not None:
            if not self.order_by:
                raise ValueError("limit에는 order_by가 있어야 결과가 정해진다")
            if self.limit.per:
                self._check_partition(self.limit.per, dimensions, "limit.per")
        if self.spread is not None:
            self._check_spread(self.spread, dimensions)
        if (self.having or self.totals) and not self.dimensions:
            raise ValueError("having과 totals는 결과를 차원으로 나눌 때만 쓴다")
        return self

    def _check_spread(self, spread: Spread, dimensions: dict[str, Dimension]) -> None:
        if spread.dimension not in dimensions or isinstance(dimensions[spread.dimension], PairDimension):
            raise ValueError(f"spread.dimension '{spread.dimension}'이 열로 놓을 수 있는 IR의 차원이 아니다")
        if len(dimensions) < 2 or any(isinstance(ref, PairDimension) for ref in dimensions.values()):
            raise ValueError("spread를 쓰려면 행에 남을 차원이 하나 이상 있고 짝으로 나누지 않아야 한다")
        if len(self.shown_metrics) != 1:
            raise ValueError("spread의 칸에는 지표 하나만 넣는다. 다른 지표는 지우거나 hidden으로 둔다")
        if spread.dimension in self.shown_metrics[0].split_by:
            raise ValueError("열로 놓을 차원에는 split_by를 쓰지 않는다")
        if self.limit is not None or self.totals is not None:
            raise ValueError("spread는 limit이나 totals와 함께 쓰지 않는다. 열의 수는 spread.n으로 정한다")
        chosen = {item.dimension for item in self.having if isinstance(item, DimensionHaving)} - {spread.dimension}
        shares = [calc for calc in self.shown_metrics[0].calc if isinstance(calc, Share)]
        if any(calc.within and chosen - set(calc.within) for calc in shares):
            raise ValueError(
                "spread에서는 share의 분모가 되는 행을 having으로 고르지 않는다. 값 하나만 보려면 그 차원을 "
                "dimensions에서 빼고, 그 값을 filters에 건 지표를 조건이 없는 지표로 divide한다. within에 열로 놓을 "
                "차원이 없었으면 divide의 split_by에 그 차원을 null로 적는다. 값이 여럿이면 having을 지우고 "
                "모든 값을 낸다"
            )
        if any(order.by not in dimensions or order.by == spread.dimension for order in self.order_by):
            raise ValueError("spread를 쓰면 행에 남은 차원으로만 정렬한다")

    def _check_pair(self, refs: list[str]) -> None:
        pairs = [d for d in self.dimensions if isinstance(d, PairDimension)]
        if not pairs:
            return
        if len(pairs) > 1:
            raise ValueError("짝으로 나누는 차원은 하나만 쓴다")
        (pair,) = pairs
        if (second := SecondOfPair(pair=pair.pair, name=pair.name).ref) in refs:
            raise ValueError(f"'{second}'는 짝의 둘째 열 이름이라 다른 열에 쓰지 않는다")
        if any(
            isinstance(m, ValueAggregate) or m.each or m.top or m.split_by
            or any(not isinstance(calc, Share) for calc in m.calc)
            for m in self.metrics
        ):
            raise ValueError("짝으로 나눌 때는 share 말고 다른 calc와 each, split_by, 차원값의 집계를 쓰지 않는다")
        if pair.pair in pair.same:
            raise ValueError("same에는 짝을 이룰 차원이 아닌 다른 차원을 적는다")
        if self.totals or any(isinstance(d, EntityDimension) for d in self.dimensions):
            raise ValueError("짝으로 나눌 때는 totals와 개체별 집계 차원을 쓰지 않는다")

    def operands(self) -> list[Minus | Divide]:
        """지표 열에서 빼거나 나눌 지표들. `divide` 뒤에 `minus`가 있으면 뺄 지표를 나눌 지표도 낸다."""
        return [operand for metric in self.metrics for operand in operands_of(metric)]

    def all_filters(self) -> Iterator[Filter]:
        """IR, 지표와 피연산자, 개체별 집계 차원에 걸린 조건을 안쪽 조건까지 모두 낸다."""
        for owner in (self, *self.metrics, *self.operands()):
            yield from _flat_filters(owner.filters)
        for entity in (*self.dimensions, *(metric.of for metric in self.metrics if isinstance(metric, ValueAggregate))):
            if isinstance(entity, (EntityDimension, EntityMetric)):
                yield from _entity_filters(entity)

    def entities(self) -> Iterator[tuple[PerEntity, Per]]:
        """개체마다 지표를 집계하는 자리와 그 개체를 모두 낸다."""
        for item in (*self.dimensions, *self.all_filters()):
            if isinstance(item, (EntityDimension, MetricFilter)):
                yield item, item.per
        for metric in self.metrics:
            if isinstance(metric, ValueAggregate) and isinstance(metric.of, EntityMetric):
                yield metric.of, metric.per

    def column_uses(self, metric: ResultMetric) -> Iterator[MetricUse]:
        """지표 열 하나를 계산하려고 집계하는 자리를 낸다."""
        yield self._measure_use(metric.ref, metric if isinstance(metric, ValueAggregate) else metric.id, metric)
        for operand in operands_of(metric):
            yield self._measure_use(_name_of(operand.metric), operand.metric, operand)

    def metric_uses(self) -> Iterator[MetricUse]:
        """지표를 집계하는 자리를 모두 낸다. `each`가 있으면 그 기간도 나누는 차원에 넣는다."""
        for metric in self.metrics:
            yield from self.column_uses(metric)
        for having in self.having:
            if isinstance(having, Having):
                yield MetricUse(
                    having.metric, having.metric, having.params, having.orders, self.dimensions, self.filters
                )
        for measure in (*self.metrics, *self.operands()):
            if measure.top is not None:
                metric = measure.metric if isinstance(measure, (Minus, Divide)) else measure
                metric = metric.id if isinstance(metric, MetricRef) else metric
                name = metric if isinstance(metric, str) else metric.ref
                yield replace(self._measure_use(name, metric, measure), per=measure.top.per)
        for entity, per in self.entities():
            for part in (entity, entity.minus, entity.divide):
                if part is not None:
                    filters = entity.filters if part.filters is None else part.filters
                    yield MetricUse(_name_of(part.metric), part.metric, part.params, entity.orders, [], filters, per)

    def _measure_use(self, name: str, metric: Aggregated, measure: Measure) -> MetricUse:
        dimensions = measure.split(self.dimensions)
        if measure.each is not None:
            dimensions.append(DimensionRef(id=measure.each.dimension, grain=measure.each.grain))
        return MetricUse(name, metric, measure.params, measure.orders, dimensions, [*self.filters, *measure.filters])

    @staticmethod
    def _check_split(measure: Measure, dimensions: dict[str, Dimension]) -> None:
        for ref, target in measure.split_by.items():
            dimension = dimensions.get(ref)
            if dimension is None:
                raise ValueError(
                    f"split_by의 '{ref}'가 IR의 차원이 아니다. 키는 결과 차원의 이름, 값은 대신 쓸 차원이다"
                )
            if target is None:
                continue
            if not isinstance(dimension, DimensionRef) or dimension.id is None:
                raise ValueError(f"split_by의 '{ref}'는 온톨로지 차원이 아니라 다른 차원으로 바꾸지 못한다")

    def _check_ratio(self, metric: ResultMetric) -> None:
        """나누어질 지표와 나눌 지표가 세는 주문과 조건을 건 차원이 맞는지 본다."""
        divide = next((calc for calc in metric.calc if isinstance(calc, Divide)), None)
        if divide is None:
            return
        for part in (metric, *(calc for calc in metric.calc if isinstance(calc, Minus))):
            if part.orders != divide.orders:
                raise ValueError(
                    "나누어질 지표와 나눌 지표의 orders가 다르다. 일부 상태의 비율이면 둘 다 all로 두고 "
                    "나누어질 지표의 filters에 주문 상태를 건다"
                )
            split = {d.id for d in part.split(self.dimensions) if isinstance(d, DimensionRef) and d.id is not None}
            matched = _filtered_dimensions([*self.filters, *part.filters]) | split
            if unmatched := _filtered_dimensions(divide.filters) - matched:
                raise ValueError(
                    f"나눌 지표에만 조건을 건 차원이 있다: {sorted(unmatched)}. 나누어질 지표에도 조건을 건다"
                )

    @property
    def shown_metrics(self) -> list[ResultMetric]:
        """결과 열로 내는 지표."""
        return [metric for metric in self.metrics if not metric.hidden]

    def _with_chosen_entities(self) -> list[Filter]:
        """등급을 매길 개체를 고른 조건을 결과 전체에도 건다."""
        chosen = [item for ref in self.dimensions if isinstance(ref, EntityDimension) for item in ref.chosen_by]
        return [*self.filters, *(item for i, item in enumerate(chosen) if item not in [*self.filters, *chosen[:i]])]

    def _with_columns_resolved(self) -> list[Having | ColumnHaving | DimensionHaving]:
        """`Having.metric`에 적은 지표 이름을 그 열에 거는 조건으로 바꾼다."""
        ids = {metric.id for metric in self.metrics if isinstance(metric, MetricRef)}
        named = {metric.name: metric for metric in self.metrics if metric.name and metric.name not in ids}
        return [
            ColumnHaving(column=having.metric, op=having.op, value=having.value)
            if isinstance(having, Having)
            and (target := named.get(having.metric))
            and having.params in ({}, target.params)
            and having.orders in ("delivered", target.orders)
            else having
            for having in self.having
        ]

    def _check_divisor_names(self) -> None:
        """조건을 건 지표의 이름이 그 지표의 id와 같을 때, 그와 다른 조건으로 그 이름을 나눌 지표에 적으면 거절한다."""
        plain = {name: field.get_default(call_default_factory=True) for name, field in Measure.model_fields.items()}
        named = {
            m.name: m for m in self.metrics
            if isinstance(m, MetricRef) and m.name == m.id and not m.calc
            and any(getattr(m, name) != default for name, default in plain.items())
        }
        for calc in (calc for metric in self.metrics for calc in metric.calc if isinstance(calc, Divide)):
            target = named.get(calc.metric) if isinstance(calc.metric, str) else None
            if target and any(getattr(calc, name) != getattr(target, name) for name in plain):
                raise ValueError(
                    f"divide의 '{calc.metric}'가 조건을 건 지표의 이름이면서 지표의 id이기도 하다. 조건을 건 지표로 "
                    "나누려면 그 지표에 id와 다른 name을 붙여 그 이름을 적고, 조건 없는 지표로 나누려면 "
                    "그 지표의 name만 바꾼다"
                )

    def _with_operands_resolved(self) -> list[ResultMetric]:
        """`divide`와 `minus`에 적은 지표 이름을 그 지표의 id와 조건으로 바꾸고, 거기에만 쓴 `hidden` 지표를 뺀다."""
        used: set[str] = set()
        metrics = self.metrics
        for kind in (Divide, Minus):
            named = self._named(metrics)
            metrics = [
                metric.model_copy(update={"calc": calcs})
                if (calcs := [
                    _with_target(calc, target)
                    if isinstance(calc, kind) and (target := _operand_named(calc, metric.calc[:i], named, used))
                    else calc
                    for i, calc in enumerate(metric.calc)
                ]) != metric.calc else metric
                for metric in metrics
            ]
        only_operands = used - self._used_to_order_or_filter()
        return [metric for metric in metrics if not (metric.hidden and metric.ref in only_operands)]

    @staticmethod
    def _named(metrics: list[ResultMetric]) -> dict[str, MetricRef]:
        ids = {metric.id for metric in metrics if isinstance(metric, MetricRef)}
        return {
            metric.name: metric
            for metric in metrics
            if isinstance(metric, MetricRef) and metric.name and metric.name not in ids
        }

    def _used_to_order_or_filter(self) -> set[str]:
        used = {order.by for order in self.order_by}
        used |= {having.column for having in self.having if isinstance(having, ColumnHaving)}
        used |= {having.metric for having in self.having if isinstance(having, Having)}
        return used

    def _check_hidden(self) -> None:
        if not self.shown_metrics:
            raise ValueError("모든 지표가 hidden이라 결과에 낼 지표가 없다")
        used = self._used_to_order_or_filter()
        unused = [metric.ref for metric in self.metrics if metric.hidden and metric.ref not in used]
        if unused:
            raise ValueError(f"hidden인 지표를 order_by나 having에 쓰지 않았다: {unused}. 보일 지표면 hidden을 지운다")

    def _check_measures(self) -> None:
        """결과 행을 만들 지표가 있는지, `each`를 쓸 수 있는지, 조건이 서로 어긋나지 않는지 본다."""
        if self.dimensions and all(None in metric.split_by.values() for metric in self.metrics):
            raise ValueError("결과의 모든 차원으로 나누는 지표가 하나는 있어야 한다")
        for measure in (*self.metrics, *self.operands()):
            _check_distinct(measure.split(self.dimensions))
            _check_conflict([*self.filters, *measure.filters])
            if measure.each is not None:
                self._check_each(measure.each, measure)
            if measure.top is not None and measure.each is not None:
                raise ValueError("top과 each를 함께 쓰지 않는다")
        for metric in self.metrics:
            if metric.top is not None and any(isinstance(calc, Share) for calc in metric.calc):
                raise ValueError("top을 적은 지표에는 share를 쓰지 않는다. top 없는 같은 지표로 divide한다")

    def _check_each(self, each: Each, metric: Measure) -> None:
        if not self._has_closed_range(each.dimension, metric):
            raise ValueError(
                f"each의 '{each.dimension}'에 시작과 끝이 있는 시간 범위가 없어 셀 기간이 정해지지 않는다. "
                "each의 dimension에는 시간 범위를 건 시간 차원을 적는다"
            )
        for dimension in metric.split(self.dimensions):
            if not isinstance(dimension, DimensionRef):
                continue
            if dimension.elapsed is not None and each.dimension in (dimension.elapsed.start, dimension.elapsed.end):
                raise ValueError(f"each의 '{each.dimension}'로 잰 경과 기간으로는 결과를 나누지 못한다")
            if dimension.id == each.dimension and dimension.grain not in {each.grain, *_COARSER_GRAINS[each.grain]}:
                raise ValueError(f"each의 {each.grain} 기간이 통째로 들지 않는 단위로 나눈 결과다: {dimension.ref}")

    def _has_closed_range(self, dimension: str, metric: Measure) -> bool:
        return any(
            isinstance(f, TimeRangeFilter)
            and f.dimension == dimension
            and (f.last is not None or (f.start is not None and f.end is not None))
            for f in [*self.filters, *metric.filters]
        )

    def _check_rows_chosen_first(self) -> None:
        columns = {having.column for having in self.having if isinstance(having, ColumnHaving)}
        for metric in self.metrics:
            if metric.ref in columns and any(isinstance(calc, _OVER_ROWS) for calc in metric.calc):
                raise ValueError(
                    f"'{metric.ref}'는 다른 행을 보고 구한 값이라, 이 값에 건 having과 after_having을 함께 쓰지 않는다"
                )

    def _check_column_having(self, having: ColumnHaving) -> None:
        if having.column not in {m.ref for m in self.metrics}:
            raise ValueError(f"having.column '{having.column}'이 IR의 지표가 아니다")

    @staticmethod
    def _check_partition(
        partition: list[str], dimensions: dict[str, Dimension], field: str
    ) -> None:
        if len(partition) != len(set(partition)):
            raise ValueError(f"{field}에 같은 이름이 두 번 있다")
        unknown = set(partition) - dimensions.keys()
        if unknown:
            raise ValueError(f"{field}에 IR의 차원이 아닌 이름이 있다: {sorted(unknown)}")
        if set(partition) >= dimensions.keys():
            raise ValueError(f"{field}에는 IR의 차원 가운데 일부만 적는다")

    def _check_change(self, change: Change, metric: ResultMetric) -> None:
        grouped = change.compared_in(metric.split(self.dimensions))
        if len(grouped) > 1:
            raise ValueError("change.time_dimension이 dimensions에 두 번 있어 비교할 행이 정해지지 않는다")
        if grouped:
            grain = grouped[0].grain
            if grain is None or grain.is_extracted:
                raise ValueError("change는 day~year grain으로 나눈 시간 차원에만 쓴다")
            if change.unit not in _CHANGE_UNITS[grain]:
                raise ValueError(
                    f"{grain} grain으로 나눈 결과는 {change.unit} 단위로 이전 기간과 비교하지 못한다"
                )
        elif not self._has_closed_range(change.time_dimension, metric):
            raise ValueError(
                "change.time_dimension이 dimensions에도, 시작과 끝이 있는 시간 범위에도 없어 비교할 기간이 없다"
            )
        column = grouped[0].ref if grouped else None
        for measure in (metric, *(calc for calc in metric.calc if isinstance(calc, (Minus, Divide)))):
            dimensions = measure.split(self.dimensions)
            if column is None and change.compared_in(dimensions):
                raise ValueError(
                    "change를 하는 지표를 시간 차원으로 나누지 않았으면 나눌 지표도 그 차원으로 나누지 않는다"
                )
            time = compared_time(change, column, dimensions)
            row_grain = grouped[0].grain if grouped else None
            if time is not None and any(
                isinstance(item, DimensionFilter) and item.dimension.id == time and _picks_period(item, row_grain)
                for item in (*self.filters, *measure.filters)
            ):
                raise ValueError("change로 비교할 시간 차원의 기간은 time_range로, 보일 행은 having으로 적는다")

    def _check_calc(self, calc: Calc, metric: ResultMetric, dimensions: dict[str, Dimension]) -> None:
        undivided = {ref for ref, target in metric.split_by.items() if target is None}
        if (isinstance(calc, Share) and undivided) or (
            isinstance(calc, (RunningTotal, MovingAverage, Step)) and calc.along in undivided
        ):
            raise ValueError(f"split_by로 나누지 않은 차원이 있는 지표에는 {calc.type}을 쓰지 않는다")
        if isinstance(calc, Share):
            if not dimensions:
                raise ValueError("share는 결과를 차원으로 나눌 때만 쓴다")
            self._check_partition(calc.within, dimensions, "share.within")
        elif isinstance(calc, Rank):
            if not dimensions:
                raise ValueError("rank는 결과를 차원으로 나눌 때만 쓴다")
            self._check_partition(calc.within, dimensions, "rank.within")
            if calc.after_having:
                self._check_rows_chosen_first()
        elif isinstance(calc, Change):
            self._check_change(calc, metric)
        elif isinstance(calc, (Minus, Divide)):
            self._check_split(calc, dimensions)
            follows = isinstance(calc, Minus) and calc is not metric.calc[0] and not isinstance(metric.calc[0], Divide)
            if follows and None in calc.split_by.values():
                raise ValueError("다른 계산 뒤에 뺄 지표는 결과의 모든 차원으로 나눈다")
            same_rows = _placed_contents(calc.split(self.dimensions)) == _placed_contents(metric.split(self.dimensions))
            if isinstance(calc, Minus) and isinstance(first := metric.calc[0], Divide):
                divisor = divisor_of(calc, first)
                same_rows = same_rows and _placed_contents(divisor.split(self.dimensions)) == _placed_contents(
                    first.split(self.dimensions)
                )
            if (
                same_rows
                and _source_of(calc.metric) == _source_of(metric.id if isinstance(metric, MetricRef) else metric)
                and (calc.params, calc.filters, calc.each, calc.top, calc.orders)
                == (metric.params, metric.filters, metric.each, metric.top, metric.orders)
                and not isinstance(metric.calc[0], RunningTotal)
            ):
                raise ValueError(f"같은 지표를 같은 조건으로 {calc.type}하면 늘 같은 값이다")
        elif calc.along is None:
            if not dimensions:
                raise ValueError("running_total은 결과를 차원으로 나눌 때만 쓴다")
            if undivided:
                raise ValueError("split_by로 나누지 않은 차원이 있는 지표에는 running_total을 쓰지 않는다")
            if any(isinstance(item, Share) and item.within for item in metric.calc):
                raise ValueError("largest_first는 결과 전체에서 더하므로 within을 적은 share 뒤에 쓰지 않는다")
            if any(isinstance(item, Minus) for item in metric.calc[metric.calc.index(calc):]):
                raise ValueError("뺄 지표는 다른 순서로 쌓이므로 largest_first 뒤에 minus를 쓰지 않는다")
        else:
            along = dimensions.get(calc.along)
            if along is None or isinstance(along, PairDimension):
                raise ValueError(f"{calc.type}.along '{calc.along}'가 IR의 차원이 아니다")
            if isinstance(along, EntityDimension):
                if isinstance(calc, MovingAverage) or isinstance(along.top_percent, float):
                    raise ValueError(f"{calc.type}.along에 쓸 수 없는 차원이다: {calc.along}")
                return
            if isinstance(calc, (RunningTotal, Step)):
                return
            if along.elapsed is None and (along.grain is None or along.grain.is_extracted):
                raise ValueError(f"{calc.type}.along에 쓸 수 없는 차원이다: {calc.along}")
