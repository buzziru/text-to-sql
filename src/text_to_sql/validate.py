"""IR이 온톨로지와 맞는지 보는 검사."""

from collections.abc import Iterator

from text_to_sql.ir import IR, Change, Having, MetricFilter, Minus, MovingAverage, RunningTotal, SegmentFilter
from text_to_sql.ir_forms import flat_filters
from text_to_sql.ontology import Ontology, metric_parameters, params_problems, rule_parameters

BLANK_IN_TOTALS = (RunningTotal, MovingAverage, Change)
SUMMABLE = {"SUM", "COUNT", "COUNT_DISTINCT"}


def ir_params_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """IR이 가리키는 지표와 규칙마다 파라미터 값이 빠지거나 남거나 범위를 벗어났는지 본다."""
    for metric in ir.metrics:
        yield from params_problems(metric.ref, metric.params, metric_parameters(metric.id, ontology), ontology)
        for calc in metric.calc:
            if isinstance(calc, Minus):
                yield from params_problems(calc.metric, calc.params, metric_parameters(calc.metric, ontology), ontology)
    for item in ir.having:
        if isinstance(item, Having):
            yield from params_problems(item.metric, item.params, metric_parameters(item.metric, ontology), ontology)
    for item in flat_filters(ir.filters):
        if isinstance(item, SegmentFilter):
            yield from params_problems(item.rule, item.params, rule_parameters(item.rule, ontology), ontology)
        elif isinstance(item, MetricFilter):
            for part in (item, item.minus) if item.minus else (item,):
                yield from params_problems(part.metric, part.params, metric_parameters(part.metric, ontology), ontology)


def ir_calc_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """누적할 차원에 순서가 있는지, 보이는 행을 더할 수 있는 지표인지 본다."""
    dimensions = {dimension.ref: dimension for dimension in ir.dimensions}
    for metric in ir.metrics:
        for calc in metric.calc:
            if isinstance(calc, RunningTotal):
                along = dimensions[calc.along]
                if along.id is None or along.grain is not None or along.bins is not None:
                    continue
                if ontology.dimensions[along.id]["data_type"] != "number":
                    yield f"{metric.ref}: {calc.along}은 순서가 있는 차원이 아니라 누적하지 못한다"
        if ir.totals != "shown" or any(isinstance(calc, BLANK_IN_TOTALS) for calc in metric.calc):
            continue
        for id_ in (metric.id, *(calc.metric for calc in metric.calc if isinstance(calc, Minus))):
            if ontology.metrics[id_]["aggregation"] not in SUMMABLE:
                yield f"{metric.ref}: {id_}은 행의 값을 더할 수 없어 totals에 shown을 쓰지 못한다"
