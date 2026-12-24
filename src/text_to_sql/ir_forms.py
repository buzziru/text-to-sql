"""IR이 쓰는 형태. 이름은 `docs/ir_questions.md` 2절의 형태 이름이다."""

from collections.abc import Iterable, Iterator

from text_to_sql.ir import (
    IR,
    Change,
    ColumnHaving,
    Counted,
    DimensionFilter,
    DimensionHaving,
    DimensionRef,
    Divide,
    EntityDimension,
    Filter,
    Having,
    MetricFilter,
    Minus,
    MovingAverage,
    RunningTotal,
    SegmentFilter,
    Share,
    TimeRangeFilter,
    ValueAggregate,
    per_concepts,
)
from text_to_sql.values import Grain

BASIC = "기본"
_EXTRACTED_GRAINS = {Grain.DAY_OF_WEEK, Grain.MONTH_OF_YEAR, Grain.HOUR}
_CALC_FORMS = {
    Share: "비중, 합계 행",
    RunningTotal: "누적",
    MovingAverage: "이동평균",
    Change: "기간 비교",
    Minus: "지표 빼기",
    Divide: "지표 나누기",
}


def _flat_filters(filters: Iterable[Filter]) -> Iterator[Filter]:
    for item in filters:
        yield item
        if isinstance(item, MetricFilter):
            yield from _flat_filters(item.filters)


def operands(ir: IR) -> list[Minus | Divide]:
    return [calc for metric in ir.metrics for calc in metric.calc if isinstance(calc, (Minus, Divide))]


def all_filters(ir: IR) -> Iterator[Filter]:
    """IR, 지표와 피연산자, 개체별 집계 차원에 걸린 조건을 안쪽 조건까지 모두 낸다."""
    entities = [d for d in ir.dimensions if isinstance(d, EntityDimension)]
    for owner in (ir, *ir.metrics, *operands(ir), *entities):
        yield from _flat_filters(owner.filters)


def ir_forms(ir: IR) -> set[str]:
    filters = list(all_filters(ir))
    dimensions = [d for d in ir.dimensions if isinstance(d, DimensionRef)]
    refs = dimensions + [f.dimension for f in filters if isinstance(f, DimensionFilter)]
    measures = [*ir.metrics, *operands(ir)]
    forms = set()
    if any(isinstance(metric, ValueAggregate) for metric in ir.metrics):
        forms.add("차원값의 집계")
    counted = [*measures, *ir.having, *ir.dimensions, *filters]
    if any(isinstance(scope, Counted) and scope.orders == "all" for scope in counted):
        forms.add("모든 상태의 주문")
    if any(measure.filters for measure in measures):
        forms.add("지표별 조건")
    if any(measure.split_by for measure in measures):
        forms.add("지표별 차원")
    if any(measure.each is not None for measure in measures):
        forms.add("기간별 재집계")
    if len(dimensions) < len(ir.dimensions):
        forms.add("개체별 집계 차원")
    if any(isinstance(e, (EntityDimension, MetricFilter)) and len(per_concepts(e.per)) > 1 for e in counted):
        forms.add("개체 조합")
    if any(isinstance(h, ColumnHaving) for h in ir.having):
        forms.add("계산한 값 조건")
    if sum(ref.grain is not None or ref.elapsed is not None for ref in dimensions) > 1:
        forms.add("차원별 grain")
    if any(ref.grain in _EXTRACTED_GRAINS for ref in refs):
        forms.add("날짜에서 뽑은 grain")
    if any(ref.elapsed is not None for ref in refs):
        forms.add("경과 기간")
    if any(isinstance(f, TimeRangeFilter) and f.last is not None for f in filters):
        forms.add("최근 기간")
    if ir.totals == "all":
        forms.add("비중, 합계 행")
    if ir.totals == "shown":
        forms.add("보이는 행의 합계")
    forms |= {_CALC_FORMS[type(calc)] for m in ir.metrics for calc in m.calc}
    if any(len(m.calc) > 1 for m in ir.metrics):
        forms.add("계산 잇기")
    if any(isinstance(f, SegmentFilter) for f in filters):
        forms.add("집단 조건")
    if any(ref.bins is not None for ref in dimensions):
        forms.add("구간")
    if any(isinstance(h, Having) for h in ir.having):
        forms.add("having")
    if any(isinstance(h, DimensionHaving) for h in ir.having):
        forms.add("결과 행의 차원 조건")
    if any(isinstance(f, MetricFilter) for f in filters):
        forms.add("개체별 지표 조건")
    if any(isinstance(f, MetricFilter) and f.minus is not None for f in filters):
        forms.add("지표 빼기")
    if ir.limit is not None and ir.limit.per:
        forms.add("그룹별 상위 N")
    return forms or {BASIC}
