"""IR이 온톨로지와 맞는지 보는 검사."""

from collections.abc import Iterator

from text_to_sql.ir import IR, MetricFilter, SegmentFilter
from text_to_sql.ir_forms import flat_filters
from text_to_sql.ontology import Ontology, metric_parameters, params_problems, rule_parameters


def ir_params_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """IR이 가리키는 지표와 규칙마다 파라미터 값이 빠지거나 남거나 범위를 벗어났는지 본다."""
    for metric in ir.metrics:
        yield from params_problems(metric.ref, metric.params, metric_parameters(metric.id, ontology), ontology)
    for having in ir.having:
        yield from params_problems(having.metric, having.params, metric_parameters(having.metric, ontology), ontology)
    for item in flat_filters(ir.filters):
        if isinstance(item, SegmentFilter):
            yield from params_problems(item.rule, item.params, rule_parameters(item.rule, ontology), ontology)
        elif isinstance(item, MetricFilter):
            yield from params_problems(item.metric, item.params, metric_parameters(item.metric, ontology), ontology)
