"""IR이 온톨로지와 맞는지 보는 검사."""

from collections.abc import Iterator

from text_to_sql.ir import (
    IR,
    Change,
    Counted,
    Dimension,
    DimensionFilter,
    DimensionRef,
    Divide,
    EntityDimension,
    Filter,
    Having,
    Measure,
    MetricFilter,
    MetricRef,
    Minus,
    MovingAverage,
    Op,
    ResultMetric,
    RunningTotal,
    SegmentFilter,
    TimeRangeFilter,
    ValueAggregate,
    per_concepts,
)
from text_to_sql.ir_forms import all_filters, operands
from text_to_sql.joins import VALID_ORDER, in_one_order, meet_in_one_row, releases_orders, value_fan_outs
from text_to_sql.ontology import Ontology, metric_parameters, params_problems, rule_parameters

type Reference = tuple[str, str]

_BLANK_IN_TOTALS = (RunningTotal, MovingAverage, Change)
_ORDER_STATUS, _DELIVERED = "order_status", "delivered"
_SUMMABLE = {"SUM", "COUNT", "COUNT_DISTINCT"}


def referenced_ids(ir: IR) -> set[Reference]:
    """IR이 온톨로지에서 가리키는 id를 (종류, id) 쌍으로 모은다."""
    refs: set[Reference] = set()

    def dimension(ref: Dimension) -> None:
        if isinstance(ref, EntityDimension):
            refs.add(("metric", ref.metric))
            refs.update(("concept", concept) for concept in per_concepts(ref.per))
            for inner in ref.filters:
                condition(inner)
        elif ref.id is not None:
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
            refs.add(("metric", item.metric))
            refs.update(("concept", concept) for concept in per_concepts(item.per))
            if item.minus is not None:
                refs.add(("metric", item.minus.metric))
            for inner in item.filters:
                condition(inner)

    def measure(item: Measure) -> None:
        for ref in item.split(ir.dimensions):
            dimension(ref)
        for inner in item.filters:
            condition(inner)
        if item.each is not None:
            refs.update({("dimension", item.each.id), ("time_grain", f"{item.each.id}/{item.each.grain}")})

    for metric in ir.metrics:
        if isinstance(metric, ValueAggregate):
            refs.add(("concept", metric.per))
            dimension(metric.of)
        else:
            refs.add(("metric", metric.id))
        measure(metric)
        for calc in metric.calc:
            if isinstance(calc, Change):
                refs.add(("dimension", calc.time_dimension))
            elif isinstance(calc, (Minus, Divide)):
                refs.add(("metric", calc.metric))
                measure(calc)
    for ref in ir.dimensions:
        dimension(ref)
    for item in ir.filters:
        condition(item)
    for having in ir.having:
        if isinstance(having, Having):
            refs.add(("metric", having.metric))
    return refs


def missing_ids(irs: list[IR], ontology: Ontology) -> set[Reference]:
    """IR이 가리키지만 온톨로지에 없는 id를 모은다."""
    known = {
        "time_grain": {
            f"{id_}/{grain}" for id_, item in ontology.dimensions.items() for grain in item.get("time_grains", [])
        },
        "metric": ontology.metrics.keys(),
        "dimension": ontology.dimensions.keys(),
        "rule": ontology.rules.keys(),
        "concept": ontology.concepts.keys(),
    }
    return {(kind, name) for ir in irs for kind, name in referenced_ids(ir) if name not in known[kind]}


def ir_params_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """IR이 가리키는 지표와 규칙마다 파라미터 값이 빠지거나 남거나 범위를 벗어났는지 본다."""
    for metric in ir.metrics:
        if isinstance(metric, MetricRef):
            yield from params_problems(metric.ref, metric.params, metric_parameters(metric.id, ontology), ontology)
    parts = [
        *operands(ir),
        *(item for item in ir.dimensions if isinstance(item, EntityDimension)),
        *(item for item in ir.having if isinstance(item, Having)),
    ]
    for item in all_filters(ir):
        if isinstance(item, SegmentFilter):
            yield from params_problems(item.rule, item.params, rule_parameters(item.rule, ontology), ontology)
        elif isinstance(item, MetricFilter):
            parts += [item, item.minus] if item.minus else [item]
    for part in parts:
        yield from params_problems(part.metric, part.params, metric_parameters(part.metric, ontology), ontology)


def ir_order_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """모든 상태의 주문을 셀 수 없는 지표에서 풀었는지, 배송 완료만 세면서 다른 상태를 보는지 본다.

    배송 완료만 고르는 조건은 기본 조건과 답이 같아 받는다. 취소만 빼는 조건처럼 다른 상태도 고르는 조건은 받지 않는다.
    """

    def problems(metric: str, scope: Counted, dimensions: list[Dimension], filters: list[Filter]) -> Iterator[str]:
        if scope.orders == "all":
            if isinstance(scope, ValueAggregate):
                releasable = in_one_order(scope.per, ontology)
            else:
                releasable = releases_orders(metric, ontology)
            if not releasable:
                yield f"{metric}: 배송 완료 주문으로만 정의된 지표라 orders에 all을 쓰지 못한다"
        elif any(d.id == _ORDER_STATUS for d in dimensions if isinstance(d, DimensionRef)) or any(
            map(_looks_beyond_delivered, filters)
        ):
            yield f"{metric}: 배송 완료 주문만 세므로 다른 주문 상태를 보려면 orders를 all로 둔다"

    for metric in ir.metrics:
        name = metric.ref if isinstance(metric, ValueAggregate) else metric.id
        yield from problems(name, metric, metric.split(ir.dimensions), [*ir.filters, *metric.filters])
    for operand in operands(ir):
        yield from problems(operand.metric, operand, operand.split(ir.dimensions), [*ir.filters, *operand.filters])
    for having in ir.having:
        if isinstance(having, Having):
            yield from problems(having.metric, having, ir.dimensions, ir.filters)
    for entity in (*ir.dimensions, *all_filters(ir)):
        if isinstance(entity, (EntityDimension, MetricFilter)):
            yield from problems(entity.metric, entity, [], entity.filters)
        if isinstance(entity, MetricFilter) and entity.minus is not None:
            yield from problems(entity.minus.metric, entity, [], entity.filters)


def ir_value_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """집계할 차원값이 수치인지, `per`의 개체마다 하나로 정해지는지 본다."""
    for metric in ir.metrics:
        if not isinstance(metric, ValueAggregate):
            continue
        if metric.of.id is not None:
            dimension = ontology.dimensions[metric.of.id]
            if dimension["data_type"] != "number" or not dimension.get("aggregatable", True):
                yield f"{metric.ref}: {metric.of.id}은 크기를 더하거나 평균할 수 있는 값이 아니라 집계하지 못한다"
        if value_fan_outs(metric.of, metric.per, ontology):
            yield f"{metric.ref}: {metric.per} 하나에 값이 여럿이라 하나로 정해지지 않는다. per를 값이 속한 개체로 둔다"


def ir_per_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """`per`에 적은 여러 개체가 한 행에서 짝지어지는지 본다."""
    for entity in (*ir.dimensions, *all_filters(ir)):
        if isinstance(entity, (EntityDimension, MetricFilter)):
            concepts = per_concepts(entity.per)
            if not meet_in_one_row(concepts, ontology):
                yield f"{entity.metric}: 한 행에서 짝지어지지 않아 조합마다 집계하지 못한다({', '.join(concepts)})"


def _looks_beyond_delivered(item: Filter) -> bool:
    if isinstance(item, SegmentFilter):
        return item.rule == VALID_ORDER.rule and item.negate
    if not isinstance(item, DimensionFilter) or item.dimension.id != _ORDER_STATUS:
        return False
    return not (item.op in (Op.EQ, Op.IN) and item.value in (_DELIVERED, [_DELIVERED]))


def ir_calc_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """누적할 차원에 순서가 있는지, 보이는 행을 더할 수 있는 지표인지 본다."""
    dimensions = {dimension.ref: dimension for dimension in ir.dimensions}
    for metric in ir.metrics:
        for calc in metric.calc:
            if isinstance(calc, RunningTotal):
                along = dimensions[calc.along]
                if (
                    isinstance(along, DimensionRef)
                    and along.id is not None
                    and ontology.dimensions[along.id]["data_type"] == "string"
                ):
                    yield f"{metric.ref}: {calc.along}은 순서가 있는 차원이 아니라 누적하지 못한다"
        if ir.totals == "shown" and not any(isinstance(calc, _BLANK_IN_TOTALS) for calc in metric.calc):
            yield from _shown_total_problems(metric, ontology)


def _shown_total_problems(metric: ResultMetric, ontology: Ontology) -> Iterator[str]:
    subtrahends = [calc for calc in metric.calc if isinstance(calc, Minus)]
    if any(measure.each for measure in (metric, *subtrahends)) or any(isinstance(c, Divide) for c in metric.calc):
        yield f"{metric.ref}: 다시 집계하거나 나눈 값은 행끼리 더할 수 없어 totals에 shown을 쓰지 못한다"
    if any(None in measure.split_by.values() for measure in (metric, *subtrahends)):
        yield f"{metric.ref}: 행마다 되풀이되는 값은 더할 수 없어 totals에 shown을 쓰지 못한다"
    if isinstance(metric, ValueAggregate):
        yield f"{metric.ref}: 차원값의 집계는 행의 값을 더할 수 없어 totals에 shown을 쓰지 못한다"
    ids = [metric.id] if isinstance(metric, MetricRef) else []
    for id_ in (*ids, *(calc.metric for calc in subtrahends)):
        if ontology.metrics[id_]["aggregation"] not in _SUMMABLE:
            yield f"{metric.ref}: {id_}은 행의 값을 더할 수 없어 totals에 shown을 쓰지 못한다"
