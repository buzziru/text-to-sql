"""한국어 질문을 온톨로지 항목의 id로 적는 중간 표현(IR) 스키마 초안.

이 모듈은 IR의 모양만 검사한다. id가 온톨로지에 있는지, 지표를 그 차원으로
나눌 수 있는지, 차원이 그 grain을 허용하는지는 3단계의 검증기가 온톨로지와
대조해 본다. 이 스키마가 다룰 질문 형태와 예시 IR은 `docs/ir_questions.md`에 있다.

참조 이름(ref): 지표와 차원은 `name`이 있으면 그 값으로, 없으면 `id`로 서로를
가리킨다(`order_by.by`, `limit.per`, `having.dimension`, `calc.within`, `calc.along`). 한 IR 안에서
참조 이름은 겹치지 않아야 한다. 같은 차원을 grain만 바꿔 두 번 쓰거나 `dimensions`에
`elapsed`를 쓸 때는 `name`을 붙인다.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Grain(StrEnum):
    """시간 차원을 묶는 단위.

    `day`부터 `year`까지는 그 단위의 시작 시점으로 자른 값이다(2018-03-15 → month: 2018-03-01).
    `day_of_week`, `month_of_year`, `hour`는 날짜에서 뽑은 번호라서 서로 다른 해의 값이 한
    묶음이 된다(요일별, 월별 계절성, 시간대별).
    """

    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    DAY_OF_WEEK = "day_of_week"
    MONTH_OF_YEAR = "month_of_year"
    HOUR = "hour"


TRUNCATING_GRAINS = frozenset(
    {Grain.DAY, Grain.WEEK, Grain.MONTH, Grain.QUARTER, Grain.YEAR}
)


class PeriodUnit(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


CHANGE_UNITS = {
    Grain.DAY: frozenset(PeriodUnit),
    Grain.WEEK: frozenset({PeriodUnit.WEEK}),
    Grain.MONTH: frozenset({PeriodUnit.MONTH, PeriodUnit.QUARTER, PeriodUnit.YEAR}),
    Grain.QUARTER: frozenset({PeriodUnit.QUARTER, PeriodUnit.YEAR}),
    Grain.YEAR: frozenset({PeriodUnit.YEAR}),
}


class Op(StrEnum):
    EQ = "="
    NE = "!="
    GT = ">"
    GTE = ">="
    LT = "<"
    LTE = "<="
    BETWEEN = "between"
    IN = "in"
    NOT_IN = "not_in"
    IS_NULL = "is_null"
    IS_NOT_NULL = "is_not_null"


COMPARISON_OPS = frozenset({Op.EQ, Op.NE, Op.GT, Op.GTE, Op.LT, Op.LTE, Op.BETWEEN})

Scalar = str | int | float | bool
Params = dict[str, Annotated[int, Field(strict=True)]]


def check_value(op: Op, value: Scalar | list[Scalar] | None) -> None:
    """연산자마다 값의 개수를 맞춘다. `between`은 양 끝을 포함하고, 두 값은 모두 수이거나 모두 문자열이다."""
    if op in (Op.IS_NULL, Op.IS_NOT_NULL):
        if value is not None:
            raise ValueError(f"{op}에는 value를 쓰지 않는다")
    elif op == Op.BETWEEN:
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError("between의 value는 [하한, 상한] 두 값이다")
        numbers = [v for v in value if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if len(numbers) != 2 and not all(isinstance(v, str) for v in value):
            raise ValueError("between의 두 값은 모두 수이거나 모두 문자열이다")
        if numbers and numbers[0] > numbers[1]:
            raise ValueError("between의 하한이 상한보다 크다")
    elif op in (Op.IN, Op.NOT_IN):
        if not isinstance(value, list) or not value:
            raise ValueError(f"{op}의 value는 값이 하나 이상 든 목록이다")
    elif value is None or isinstance(value, list):
        raise ValueError(f"{op}의 value는 값 하나다")


class Elapsed(_Model):
    """두 시간 차원 사이에 흐른 기간을 `unit` 단위의 정수로 센 값.

    `start`가 기준 시점이다. 고객 단위 차원(첫 구매 시점)을 `start`로, 주문 단위 차원(구매
    시점)을 `end`로 두면 주문마다 그 고객의 첫 구매로부터 흐른 기간이 된다. 시각은 버리고
    센다. `day`는 두 시점을 날짜로 자른 뒤 센 일수라서 같은 날이면 0이다. `week`는 그 일수를
    7로 나눈 몫이다. `month`는 두 시점을 달의 1일로 자른 뒤 센 달 수다(1월 31일 → 2월 1일은 1).
    """

    start: str
    end: str
    unit: Literal[PeriodUnit.DAY, PeriodUnit.WEEK, PeriodUnit.MONTH]


class DimensionRef(_Model):
    """결과를 나누거나 조건을 거는 차원 하나.

    `id`는 온톨로지 차원이고, `elapsed`는 두 시간 차원 사이의 기간이다. 둘 중 하나만 쓴다.
    `grain`은 시간 차원에만, `bins`는 수치 차원과 `elapsed`에만 쓴다. `bins`는 구간의 경계를
    오름차순으로 적고, 각 구간은 아래 경계를 포함하고 위 경계를 포함하지 않는다. 첫 경계보다
    작은 값과 마지막 경계 이상의 값도 각각 한 구간이 된다.
    """

    id: str | None = None
    elapsed: Elapsed | None = None
    grain: Grain | None = None
    bins: list[float] | None = None
    name: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.id is None) == (self.elapsed is None):
            raise ValueError("id와 elapsed 가운데 하나만 쓴다")
        if self.elapsed is not None:
            if self.grain is not None:
                raise ValueError("elapsed에는 grain을 쓰지 않는다. 단위는 elapsed.unit이다")
        if self.bins is not None:
            if self.grain is not None:
                raise ValueError("grain과 bins를 함께 쓰지 않는다")
            if not self.bins or any(a >= b for a, b in pairwise(self.bins)):
                raise ValueError("bins는 비어 있지 않은 오름차순 경계 목록이다")
        return self

    @property
    def ref(self) -> str:
        ref = self.name or self.id
        if ref is None:
            raise ValueError("dimensions의 elapsed 차원에는 참조할 name을 붙인다")
        return ref


class DimensionFilter(_Model):
    """차원 값에 거는 조건. 날짜 범위는 `TimeRangeFilter`로 적는다."""

    kind: Literal["dimension"]
    dimension: DimensionRef
    op: Op
    value: Scalar | list[Scalar] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.dimension.bins is not None:
            raise ValueError("조건에는 bins를 쓰지 않는다. 범위는 op로 적는다")
        check_value(self.op, self.value)
        return self


class LastPeriod(_Model):
    """온톨로지가 정한 기준일의 전날까지인 최근 기간. 기준일은 포함하지 않는다."""

    n: int = Field(ge=1)
    unit: PeriodUnit


class TimeRangeFilter(_Model):
    """시간 차원의 범위. `start`는 포함하고 `end`는 포함하지 않는다.

    "2018년"은 start 2018-01-01, end 2019-01-01이다. 날짜를 적는 대신 `last`로 최근 기간을
    적을 수 있다. 기준일은 온톨로지가 정한다.
    """

    kind: Literal["time_range"]
    dimension: str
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


class Subtrahend(_Model):
    """앞에 적은 지표에서 뺄 다른 지표.

    두 지표를 따로 집계한 뒤 뺀다. `absolute`이면 차이의 절댓값이다. 값이 없는 개수 지표는 0으로 채워 빼고,
    그 밖의 지표는 한쪽 값이 없으면 차이도 비운다.
    """

    metric: str
    params: Params = {}
    absolute: bool = False


class MetricFilter(_Model):
    """개체마다 지표를 집계해 조건을 만족하는 개체만 남긴다.

    "2018년에 두 번 이상 주문한 고객"은 per customer, metric order_count, >= 2이고 `filters`에
    2018년 범위를 둔다. `filters`는 이 개체별 집계에만 걸리고, 바깥 IR의 filters는 여기에
    걸리지 않는다. 개체 속성이 온톨로지 차원으로 있으면(고객의 평생 구매 횟수) 차원 조건으로
    적는다.

    `minus`가 있으면 개체마다 두 지표의 차이를 구해 조건을 건다(결제 금액과 주문 금액이 1 넘게
    다른 주문). `filters`는 두 지표에 모두 걸린다. 차이가 비면 그 개체는 남기지 않는다.
    """

    kind: Literal["metric"]
    metric: str
    params: Params = {}
    minus: Subtrahend | None = None
    per: str
    op: Op
    value: Scalar | list[Scalar]
    filters: list[Filter] = []

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.op not in COMPARISON_OPS:
            raise ValueError("지표 조건에는 비교 연산자와 between만 쓴다")
        check_value(self.op, self.value)
        return self


Filter = Annotated[
    DimensionFilter | TimeRangeFilter | SegmentFilter | MetricFilter,
    Field(discriminator="kind"),
]
MetricFilter.model_rebuild()


class Share(_Model):
    """지표 값을 더 넓은 묶음의 같은 지표 값으로 나눈 비율.

    분모는 `within`에 적은 차원으로만 나눠 지표를 다시 집계한 값이다. `within`이 비어 있으면
    전체다. 분모에도 IR의 `filters`가 걸리고, `having`과 `limit`은 걸리지 않는다. 고객 수처럼
    겹쳐 세지 않는 지표도 분모를 다시 세므로, 주(state)별 비중의 합은 100%를 넘을 수 있다.
    코호트 리텐션은 within에 코호트 차원을 두어 코호트 크기로 나눈다.
    """

    type: Literal["share"]
    within: list[str] = []


class RunningTotal(_Model):
    """`along` 차원의 순서로 앞 행까지 더한 누적값. 나머지 차원마다 따로 누적한다.

    `along`은 시간 차원, `elapsed`, 수치 차원(판매자 매출 십분위) 가운데 하나고, 값이 작은 행부터
    더한다. 값이 없는 행은 마지막에 더한다.
    """

    type: Literal["running_total"]
    along: str


class MovingAverage(_Model):
    """`along` 차원의 순서로 그 행까지 이어진 `n`개 기간의 지표 값을 평균한 값.

    기간마다 지표를 집계한 뒤 평균한다. `n`개 기간의 값이 다 있지 않으면 비운다. IR의 시간
    범위 밖에 있는 값은 가져오지 않으므로 범위의 처음 `n` - 1개 행도 빈다. 나머지 차원마다 따로
    계산한다.
    """

    type: Literal["moving_average"]
    along: str
    n: int = Field(ge=2)


class Change(_Model):
    """`time_dimension`의 시간을 `shift` `unit`만큼 앞당겨 같은 지표를 다시 잰 값과 비교한다.

    결과를 그 시간 차원으로 나눴으면 행마다 비교하고(월별 매출의 전월 대비), 나누지 않았으면
    그 차원에 걸린 범위를 통째로 앞당긴다(올해 1~8월과 작년 1~8월). 이때 범위에는 시작과 끝이 모두 있어야
    한다. 비교 기간의 값은 IR의 시간 범위 밖에 있어도 가져온다. 시간 차원으로 나눴으면 `unit`은 앞당긴 시점이 그 grain의
    시작 시점이 되는 단위만 쓴다(월별 결과에 day나 week는 쓰지 않는다).
    """

    type: Literal["change"]
    time_dimension: str
    shift: int = Field(ge=1)
    unit: PeriodUnit
    output: Literal["previous", "difference", "pct_change"]


class Minus(Subtrahend):
    """같은 결과 행에서 다른 지표를 뺀다. 앞에 계산이 있으면 두 지표에 모두 그 계산을 한 뒤 뺀다.

    상품 매출 구성비와 배송비 구성비의 차이는 `share` 뒤에 `minus`를 둔다.
    """

    type: Literal["minus"]


Calc = Annotated[
    Share | RunningTotal | MovingAverage | Change | Minus, Field(discriminator="type")
]

CALC_CHAINS = frozenset({(Share, RunningTotal), (Share, Change), (Share, Minus)})


class MetricRef(_Model):
    """결과의 지표 열 하나. `calc`가 있으면 지표 값 대신 그 계산 결과가 열이 된다.

    `calc`는 적은 순서대로 앞 계산의 결과에 다음 계산을 한다. 둘을 이을 때는 `share`를 먼저 두고
    `running_total`, `change`, `minus` 가운데 하나를 잇는다. `share` 뒤의 `change`는 비교 기간에서도
    비중을 구한 뒤 비교한다. 분모의 기간은 시간 범위를 통째로 앞당길 때와 `within`에 그 시간 차원이 있을 때
    함께 앞당긴다. 결과를 그 시간 차원으로 나누고 `within`에 넣지 않았으면 분모는 원래 범위의 전체 그대로다.

    `params`에는 지표가 받는 파라미터의 값을 적는다(45일 내 재구매율은 `{"days": 45}`). 값만 다른
    같은 지표를 여러 열로 두면 `name`을 붙인다.
    """

    id: str
    params: Params = {}
    calc: list[Calc] = []
    name: str | None = None

    @property
    def ref(self) -> str:
        return self.name or self.id


class Having(_Model):
    """결과 행마다 집계한 지표에 거는 조건(SQL의 HAVING). 결과에 없는 지표도 쓸 수 있다.

    `calc`를 하기 전의 지표 값과 비교하고, 행은 `calc`를 마친 뒤에 거른다.
    """

    metric: str
    params: Params = {}
    op: Op
    value: Scalar | list[Scalar]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.op not in COMPARISON_OPS:
            raise ValueError("having에는 비교 연산자와 between만 쓴다")
        check_value(self.op, self.value)
        return self


class DimensionHaving(_Model):
    """결과 행의 차원 값에 거는 조건. `dimension`은 `dimensions`의 참조 이름이다.

    `filters`와 달리 집계와 `calc`를 마친 뒤 행만 거르므로 비중의 분모, 누적값, 비교 기간의 값이 바뀌지
    않는다. 코호트 전체를 분모로 두고 1~3개월 차만 보일 때 쓴다.
    `bins`로 묶은 차원에는 쓰지 않는다.
    """

    dimension: str
    op: Op
    value: Scalar | list[Scalar] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        check_value(self.op, self.value)
        return self


class OrderBy(_Model):
    by: str
    direction: Literal["asc", "desc"] = "asc"


class Limit(_Model):
    """`order_by` 순서로 앞의 n행만 남긴다.

    `per`가 있으면 그 차원 값마다 n행씩 남긴다. 이때 결과는 `per` 차원으로 묶어 보이고, 묶음
    안의 순서와 순위는 `order_by`가 정한다.
    """

    n: int = Field(ge=1)
    per: list[str] = []


class IR(_Model):
    """질문 하나를 적은 IR.

    `totals`는 결과 끝에 합계 행 하나를 더한다. `all`은 행 값을 더하지 않고 `filters`만 건 전체로
    지표를 다시 집계한다. 이때 `share`는 1이다. `shown`은 `having`과 `limit`을 거쳐 결과에 남은 행의
    값을 더한다(상위 10곳의 합계). 여러 행에서 센 고객은 그만큼 더해지므로 합이 실제 고객 수보다 클 수
    있다. 두 방식 모두 `running_total`, `moving_average`, `change`를 붙인 지표는 비운다. 비우지 않는
    평균, 중앙값, 비율 지표가 있으면 `shown`을 쓰지 않는다.
    """

    metrics: list[MetricRef] = Field(min_length=1)
    dimensions: list[DimensionRef] = []
    filters: list[Filter] = []
    having: list[Having | DimensionHaving] = []
    order_by: list[OrderBy] = []
    limit: Limit | None = None
    totals: Literal["all", "shown"] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        dimension_refs = [d.ref for d in self.dimensions]
        refs = [m.ref for m in self.metrics] + dimension_refs
        duplicated = {r for r in refs if refs.count(r) > 1}
        if duplicated:
            raise ValueError(f"참조 이름이 겹친다: {sorted(duplicated)}. name을 붙인다")

        dimensions = dict(zip(dimension_refs, self.dimensions, strict=True))
        order_refs = [order.by for order in self.order_by]
        if len(order_refs) != len(set(order_refs)):
            raise ValueError("order_by에 같은 이름이 두 번 있다")
        for order in self.order_by:
            if order.by not in refs:
                raise ValueError(f"order_by.by '{order.by}'가 지표나 차원의 참조 이름이 아니다")
        for metric in self.metrics:
            if len(metric.calc) > 1 and tuple(map(type, metric.calc)) not in CALC_CHAINS:
                raise ValueError("calc는 하나만 쓰거나, share 뒤에 running_total, change, minus 가운데 하나를 잇는다")
            for calc in metric.calc:
                self._check_calc(calc, dimensions)
        for having in self.having:
            if isinstance(having, DimensionHaving):
                if having.dimension not in dimensions:
                    raise ValueError(f"having.dimension '{having.dimension}'이 IR의 차원이 아니다")
                if dimensions[having.dimension].bins is not None:
                    raise ValueError(f"having.dimension '{having.dimension}'은 bins로 묶어 비교할 값이 없다")

        if self.limit is not None:
            if not self.order_by:
                raise ValueError("limit에는 order_by가 있어야 결과가 정해진다")
            if self.limit.per:
                self._check_partition(self.limit.per, dimensions, "limit.per")
        if (self.having or self.totals) and not self.dimensions:
            raise ValueError("having과 totals는 결과를 차원으로 나눌 때만 쓴다")
        return self

    @staticmethod
    def _check_partition(
        partition: list[str], dimensions: dict[str, DimensionRef], field: str
    ) -> None:
        if len(partition) != len(set(partition)):
            raise ValueError(f"{field}에 같은 이름이 두 번 있다")
        unknown = set(partition) - dimensions.keys()
        if unknown:
            raise ValueError(f"{field}에 IR의 차원이 아닌 이름이 있다: {sorted(unknown)}")
        if set(partition) >= dimensions.keys():
            raise ValueError(f"{field}에는 IR의 차원 가운데 일부만 적는다")

    def _check_change(self, change: Change) -> None:
        grouped = [d for d in self.dimensions if d.id == change.time_dimension]
        if len(grouped) > 1:
            raise ValueError("change.time_dimension이 dimensions에 두 번 있어 비교할 행이 정해지지 않는다")
        if grouped:
            grain = grouped[0].grain
            if grain is None or grain not in TRUNCATING_GRAINS:
                raise ValueError("change는 day~year grain으로 나눈 시간 차원에만 쓴다")
            if change.unit not in CHANGE_UNITS[grain]:
                raise ValueError(
                    f"{grain} grain으로 나눈 결과는 {change.unit} 단위로 앞당겨 비교하지 못한다"
                )
            return
        ranged = any(
            isinstance(f, TimeRangeFilter)
            and f.dimension == change.time_dimension
            and (f.last is not None or (f.start is not None and f.end is not None))
            for f in self.filters
        )
        if not ranged:
            raise ValueError(
                "change.time_dimension이 dimensions에도, 시작과 끝이 있는 시간 범위에도 없어 앞당길 기간이 없다"
            )

    def _check_calc(self, calc: Calc, dimensions: dict[str, DimensionRef]) -> None:
        if isinstance(calc, Share):
            self._check_partition(calc.within, dimensions, "share.within")
        elif isinstance(calc, Change):
            self._check_change(calc)
        elif isinstance(calc, (RunningTotal, MovingAverage)):
            along = dimensions.get(calc.along)
            if along is None:
                raise ValueError(f"{calc.type}.along '{calc.along}'가 IR의 차원이 아니다")
            if isinstance(calc, RunningTotal) and along.grain is None:
                return
            if along.elapsed is None and along.grain not in TRUNCATING_GRAINS:
                raise ValueError(f"{calc.type}.along에 쓸 수 없는 차원이다: {calc.along}")
