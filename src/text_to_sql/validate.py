"""IR이 온톨로지와 맞는지 보는 검사."""

from collections.abc import Iterator

from text_to_sql.ir import (
    IR,
    Change,
    DimensionRef,
    Divide,
    EntityDimension,
    Having,
    MetricFilter,
    MetricRef,
    Minus,
    MovingAverage,
    RunningTotal,
    SegmentFilter,
)
from text_to_sql.ir_forms import all_filters, operands
from text_to_sql.ontology import Ontology, metric_parameters, params_problems, rule_parameters

BLANK_IN_TOTALS = (RunningTotal, MovingAverage, Change)
SUMMABLE = {"SUM", "COUNT", "COUNT_DISTINCT"}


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


def ir_calc_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """누적할 차원에 순서가 있는지, 보이는 행을 더할 수 있는 지표인지, 있는 비율 지표를 다시 나누지 않았는지 본다."""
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
            if isinstance(calc, Divide) and (ratio := _ratio_metric(metric, calc, ontology)):
                yield f"{metric.ref}: 온톨로지에 있는 비율이다. {ratio}를 쓴다"
        if ir.totals == "shown" and not any(isinstance(calc, BLANK_IN_TOTALS) for calc in metric.calc):
            yield from _shown_total_problems(metric, ontology)


def _ratio_metric(metric: MetricRef, divide: Divide, ontology: Ontology) -> str | None:
    if metric.each or divide.each or metric.filters != divide.filters or metric.split_by != divide.split_by:
        return None
    return next(
        (
            id_ for id_, item in ontology.metrics.items()
            if item["aggregation"] == "RATIO" and (item["numerator"], item["denominator"]) == (metric.id, divide.metric)
        ),
        None,
    )


def _shown_total_problems(metric: MetricRef, ontology: Ontology) -> Iterator[str]:
    subtrahends = [calc for calc in metric.calc if isinstance(calc, Minus)]
    if any(measure.each for measure in (metric, *subtrahends)) or any(isinstance(c, Divide) for c in metric.calc):
        yield f"{metric.ref}: 다시 집계하거나 나눈 값은 행끼리 더할 수 없어 totals에 shown을 쓰지 못한다"
    if any(None in measure.split_by.values() for measure in (metric, *subtrahends)):
        yield f"{metric.ref}: 행마다 되풀이되는 값은 더할 수 없어 totals에 shown을 쓰지 못한다"
    for id_ in (metric.id, *(calc.metric for calc in subtrahends)):
        if ontology.metrics[id_]["aggregation"] not in SUMMABLE:
            yield f"{metric.ref}: {id_}은 행의 값을 더할 수 없어 totals에 shown을 쓰지 못한다"
