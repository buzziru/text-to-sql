"""IR이 쓰는 형태. 이름은 `docs/ir_questions.md` 2절의 형태 이름이다."""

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
    EntityMetric,
    Having,
    MetricFilter,
    Minus,
    MovingAverage,
    PairDimension,
    Rank,
    RunningTotal,
    SegmentFilter,
    Share,
    Step,
    TimeRangeFilter,
    per_concepts,
)
from text_to_sql.joins import groups_by_value
from text_to_sql.ontology import Ontology

BASIC = "기본"
_CALC_FORMS = {
    Share: "비중, 합계 행",
    RunningTotal: "누적",
    MovingAverage: "이동평균",
    Change: "기간 비교",
    Minus: "지표 빼기",
    Divide: "지표 나누기",
    Step: "이웃한 행의 비율",
    Rank: "순위 값",
}


def ir_forms(ir: IR, ontology: Ontology) -> set[str]:
    filters = list(ir.all_filters())
    dimensions = [d for d in ir.dimensions if isinstance(d, DimensionRef)]
    refs = dimensions + [f.dimension for f in filters if isinstance(f, DimensionFilter)]
    measures = [*ir.metrics, *ir.operands()]
    forms = set()
    if any(not isinstance(use.metric, str) and isinstance(use.metric.of, DimensionRef) for use in ir.metric_uses()):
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
    if any(measure.top is not None for measure in measures):
        forms.add("상위 개체의 몫")
    if any(isinstance(d, EntityDimension) and d.cumulative_share is not None for d in ir.dimensions):
        forms.add("누적 비중 등급")
    if any(isinstance(d, EntityDimension) and isinstance(d.top_percent, list) for d in ir.dimensions):
        forms.add("크기가 다른 비율 구간")
    if any(isinstance(d, PairDimension) for d in ir.dimensions):
        forms.add("한 주문 안의 짝")
    if any(isinstance(d, EntityDimension) and d.chosen_by for d in ir.dimensions):
        forms.add("고른 개체 안의 등급")
    if ir.spread is not None:
        forms.add("행을 열로 펼치기")
    if any(isinstance(d, EntityDimension) for d in ir.dimensions):
        forms.add("개체별 집계 차원")
    if any(isinstance(per, str) and groups_by_value(per, ontology) for _, per in ir.entities()):
        forms.add("차원값별 집계")
    if any(isinstance(d, EntityDimension) and not isinstance(d.metric, str) for d in ir.dimensions):
        forms.add("평균값으로 묶는 개체")
    if any(len(per_concepts(per)) > 1 for _, per in ir.entities()):
        forms.add("개체 조합")
    if any(isinstance(h, ColumnHaving) for h in ir.having):
        forms.add("계산한 값 조건")
    if sum(ref.grain is not None or ref.elapsed is not None for ref in dimensions) > 1:
        forms.add("차원별 grain")
    if any(ref.grain is not None and ref.grain.is_extracted for ref in refs):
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
    if any(entity.minus is not None for entity, _ in ir.entities()):
        forms.add("지표 빼기")
    if any(entity.divide is not None for entity, _ in ir.entities()):
        forms.add("개체별 값 나누기")
    if any(isinstance(entity, EntityMetric) for entity, _ in ir.entities()):
        forms.add("개체별 값의 집계")
    if ir.limit is not None and ir.limit.per:
        forms.add("그룹별 상위 N")
    return forms or {BASIC}
