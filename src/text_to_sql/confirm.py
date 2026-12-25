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
    TimeRangeFilter,
)
from text_to_sql.ontology import Ontology
from text_to_sql.response import Answer, Response


def points_to_confirm(response: Response, ontology: Ontology) -> list[str]:
    """답의 IR에서 적지 않고 넘어간 선택. 적어도 되고 비워도 되는 칸이라 검증에는 걸리지 않는다."""
    if not isinstance(response, Answer):
        return []
    ir = response.ir
    return [*_ranges_left_out(ir), *_places_left_out(ir, ontology)]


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
