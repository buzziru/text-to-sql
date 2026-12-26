"""형식은 맞지만 LLM이 빠뜨렸을 수 있는 선택을 찾아 되짚게 한다."""

from collections.abc import Iterator

from text_to_sql.ir import (
    IR,
    DimensionRef,
    Divide,
    MetricFilter,
    MetricRef,
    Minus,
    Per,
    PerEntity,
    Share,
    TimeRangeFilter,
)
from text_to_sql.ontology import Ontology
from text_to_sql.response import Answer, Response


def points_to_confirm(response: Response, ontology: Ontology) -> list[str]:
    """답의 IR에서 적지 않고 넘어간 선택. 적어도 되고 비워도 되는 칸이라 검증에는 걸리지 않는다."""
    if not isinstance(response, Answer):
        return []
    ir = response.ir
    return [*_ranges_left_out(ir), *_places_left_out(ir, ontology), *_wholes_left_out(ir), *_values_left_out(ir)]


def _ranges_left_out(ir: IR) -> Iterator[str]:
    """바깥에 기간이 있는데 개체별 집계의 `filters`를 적지 않은 것."""
    for scope in (ir.filters, *(metric.filters for metric in ir.metrics)):
        around = [*ir.filters, *scope]
        ranges = sorted({item.dimension for item in around if isinstance(item, TimeRangeFilter)})
        if not ranges:
            continue
        inner: list[tuple[PerEntity, Per]] = [(item, item.per) for item in scope if isinstance(item, MetricFilter)]
        if scope is ir.filters:
            inner = [(item, per) for item, per in ir.entities() if not isinstance(item, MetricFilter)] + inner
        for item, per in inner:
            if "filters" not in item.model_fields_set:
                yield (
                    f"per {per}, metric {item.metric}에 filters가 없어 전체 기간으로 집계한다. "
                    f"바깥의 {', '.join(ranges)} 범위는 여기에 걸리지 않는다. 같은 기간으로 집계하려면 그 "
                    "time_range를 이 filters에도 적고, 전체 기간이 맞으면 filters를 []로 적는다"
                )


def _wholes_left_out(ir: IR) -> Iterator[str]:
    """나누어질 지표만 결과의 차원으로 나누지 않은 비율. 행마다 전체를 그 행의 값으로 나누게 된다."""
    for metric in ir.metrics:
        for calc in metric.calc:
            if not isinstance(calc, Divide):
                continue
            wholes = {ref for ref, target in metric.split_by.items() if target is None}
            if left_out := sorted(wholes - calc.split_by.keys()):
                yield (
                    f"{metric.ref}: split_by가 null인 {', '.join(left_out)}을 divide에는 적지 않아 전체 값을 "
                    "행마다의 값으로 나눈다. 전체의 비율이면 divide의 split_by에도 null을 적고, "
                    "지금 계산이 맞으면 그대로 답한다"
                )


def _values_left_out(ir: IR) -> Iterator[str]:
    """비중 열만 있고 비중을 구한 값의 열은 없는 지표."""
    shown = [metric for metric in ir.shown_metrics if isinstance(metric, MetricRef)]
    plain = {metric.id for metric in shown if not metric.calc}
    for id_ in dict.fromkeys(metric.id for metric in shown if metric.calc and isinstance(metric.calc[0], Share)):
        if id_ not in plain:
            yield (
                f"{id_}: 비중만 결과에 나오고 {id_} 값은 나오지 않는다. 질문이 값도 물었으면 calc 없는 {id_}를 "
                "metrics에 더하고, 누적 비중과 비중을 함께 물었으면 열을 따로 적는다. 비중만 물었으면 그대로 답한다"
            )


def _places_left_out(ir: IR, ontology: Ontology) -> Iterator[str]:
    """판매자 수를 고객의 주로 나눈 것처럼, 세는 개체와 다른 개체의 속성으로 나누면서 `split_by`를 적지 않은 것."""
    for metric in ir.metrics:
        for measure in (metric, *(step for step in metric.calc if isinstance(step, Divide | Minus))):
            id_ = measure.id if isinstance(measure, MetricRef) else getattr(measure, "metric", None)
            if "split_by" in measure.model_fields_set or not isinstance(id_, str) or not id_.endswith("_count"):
                continue
            entity = id_.removesuffix("_count")
            for dimension in ir.dimensions:
                if not isinstance(dimension, DimensionRef) or dimension.id is None:
                    continue
                owner, _, attribute = dimension.id.partition("_")
                own = f"{entity}_{attribute}"
                if owner != entity and own in ontology.dimensions:
                    yield (
                        f"{id_}를 {dimension.id}로 나눴다. {own}로 나눈 값을 같은 행에 놓으려면 이 지표를 적은 곳마다 "
                        f'split_by에 {{"{dimension.ref}": "{own}"}}를 적고, {dimension.id}로 나누는 것이 맞으면 '
                        "split_by를 {}로 적는다"
                    )
