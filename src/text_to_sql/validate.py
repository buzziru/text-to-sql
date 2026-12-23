"""IR이 온톨로지와 맞는지 보는 검사."""

from collections.abc import Iterator

from text_to_sql.ir import (
    IR,
    Change,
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
    RunningTotal,
    SegmentFilter,
    TimeRangeFilter,
)
from text_to_sql.ir_forms import all_filters, operands
from text_to_sql.joins import VALID_ORDER, releases_orders
from text_to_sql.ontology import Ontology, metric_parameters, params_problems, rule_parameters

type Reference = tuple[str, str]

BLANK_IN_TOTALS = (RunningTotal, MovingAverage, Change)
ORDER_STATUS, DELIVERED = "order_status", "delivered"
SUMMABLE = {"SUM", "COUNT", "COUNT_DISTINCT"}


def referenced_ids(ir: IR) -> set[Reference]:
    """IR이 온톨로지에서 가리키는 id를 (종류, id) 쌍으로 모은다."""
    refs: set[Reference] = set()

    def dimension(ref: Dimension) -> None:
        if isinstance(ref, EntityDimension):
            refs.update({("metric", ref.metric), ("concept", ref.per)})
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
            refs.update({("metric", item.metric), ("concept", item.per)})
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
    """모든 상태의 주문을 셀 수 없는 지표에서 풀었는지, 배송 완료만 세면서 다른 상태를 보는지 본다."""
    parts: list[tuple[str, str, list[Dimension], list[Filter]]] = [
        (part.metric, part.orders, part.split(ir.dimensions), [*ir.filters, *part.filters]) for part in operands(ir)
    ]
    parts += [(m.id, m.orders, m.split(ir.dimensions), [*ir.filters, *m.filters]) for m in ir.metrics]
    parts += [(h.metric, h.orders, ir.dimensions, ir.filters) for h in ir.having if isinstance(h, Having)]
    parts += [(d.metric, d.orders, [], d.filters) for d in ir.dimensions if isinstance(d, EntityDimension)]
    for item in all_filters(ir):
        if isinstance(item, MetricFilter):
            compared = [item.metric, item.minus.metric] if item.minus else [item.metric]
            parts += [(metric, item.orders, [], item.filters) for metric in compared]
    for metric, orders, dimensions, filters in parts:
        if orders == "all":
            if not releases_orders(metric, ontology):
                yield f"{metric}: 배송 완료 주문으로만 정의된 지표라 orders에 all을 쓰지 못한다"
        elif any(d.id == ORDER_STATUS for d in dimensions if isinstance(d, DimensionRef)) or any(
            map(_looks_beyond_delivered, filters)
        ):
            yield f"{metric}: 배송 완료 주문만 세므로 다른 주문 상태를 보려면 orders를 all로 둔다"


def _looks_beyond_delivered(item: Filter) -> bool:
    if isinstance(item, SegmentFilter):
        return item.rule == VALID_ORDER.rule and item.negate
    if not isinstance(item, DimensionFilter) or item.dimension.id != ORDER_STATUS:
        return False
    return not (item.op in (Op.EQ, Op.IN) and item.value in (DELIVERED, [DELIVERED]))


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
        if ir.totals == "shown" and not any(isinstance(calc, BLANK_IN_TOTALS) for calc in metric.calc):
            yield from _shown_total_problems(metric, ontology)


def _shown_total_problems(metric: MetricRef, ontology: Ontology) -> Iterator[str]:
    subtrahends = [calc for calc in metric.calc if isinstance(calc, Minus)]
    if any(measure.each for measure in (metric, *subtrahends)) or any(isinstance(c, Divide) for c in metric.calc):
        yield f"{metric.ref}: 다시 집계하거나 나눈 값은 행끼리 더할 수 없어 totals에 shown을 쓰지 못한다"
    if any(None in measure.split_by.values() for measure in (metric, *subtrahends)):
        yield f"{metric.ref}: 행마다 되풀이되는 값은 더할 수 없어 totals에 shown을 쓰지 못한다"
    for id_ in (metric.id, *(calc.metric for calc in subtrahends)):
        if ontology.metrics[id_]["aggregation"] not in SUMMABLE:
            yield f"{metric.ref}: {id_}은 행의 값을 더할 수 없어 totals에 shown을 쓰지 못한다"
