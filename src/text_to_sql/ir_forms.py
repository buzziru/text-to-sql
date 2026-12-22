"""IR이 쓰는 형태. 이름은 `docs/ir_questions.md` 2절의 형태 이름이다."""

from collections.abc import Iterable, Iterator

from text_to_sql.ir import (
    IR,
    Change,
    DimensionFilter,
    Filter,
    Grain,
    MetricFilter,
    MovingAverage,
    RunningTotal,
    SegmentFilter,
    Share,
    TimeRangeFilter,
)

BASIC = "기본"
EXTRACTED_GRAINS = {Grain.DAY_OF_WEEK, Grain.MONTH_OF_YEAR, Grain.HOUR}
CALC_FORMS = {Share: "비중, 합계 행", RunningTotal: "누적", MovingAverage: "이동평균", Change: "기간 비교"}


def flat_filters(filters: Iterable[Filter]) -> Iterator[Filter]:
    for item in filters:
        yield item
        if isinstance(item, MetricFilter):
            yield from flat_filters(item.filters)


def ir_forms(ir: IR) -> set[str]:
    filters = list(flat_filters(ir.filters))
    refs = ir.dimensions + [f.dimension for f in filters if isinstance(f, DimensionFilter)]
    forms = set()
    if sum(ref.grain is not None or ref.elapsed is not None for ref in ir.dimensions) > 1:
        forms.add("차원별 grain")
    if any(ref.grain in EXTRACTED_GRAINS for ref in refs):
        forms.add("날짜에서 뽑은 grain")
    if any(ref.elapsed is not None for ref in refs):
        forms.add("경과 기간")
    if any(isinstance(f, TimeRangeFilter) and f.last is not None for f in filters):
        forms.add("최근 기간")
    if ir.totals:
        forms.add("비중, 합계 행")
    forms |= {CALC_FORMS[type(m.calc)] for m in ir.metrics if m.calc is not None}
    if any(isinstance(f, SegmentFilter) for f in filters):
        forms.add("집단 조건")
    if any(ref.bins is not None for ref in ir.dimensions):
        forms.add("구간")
    if ir.having:
        forms.add("having")
    if any(isinstance(f, MetricFilter) for f in filters):
        forms.add("개체별 지표 조건")
    if ir.limit is not None and ir.limit.per:
        forms.add("그룹별 상위 N")
    return forms or {BASIC}
