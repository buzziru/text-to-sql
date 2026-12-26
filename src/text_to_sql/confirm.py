"""형식은 맞지만 LLM이 빠뜨렸을 수 있는 선택을 찾아 되짚게 한다."""

from collections.abc import Iterator

from text_to_sql.compare import ir_key
from text_to_sql.ir import (
    IR,
    Change,
    ColumnHaving,
    DimensionFilter,
    DimensionHaving,
    DimensionRef,
    Divide,
    EntityDimension,
    Filter,
    MetricFilter,
    MetricRef,
    Minus,
    MovingAverage,
    Per,
    PerEntity,
    Rank,
    RunningTotal,
    Share,
    TimeRangeFilter,
    per_concepts,
)
from text_to_sql.joins import groups_by_value
from text_to_sql.ontology import CUSTOMER, FIRST_PURCHASE_DATE, ORDER_CUSTOMER, PURCHASE_NUMBER, Ontology
from text_to_sql.response import Answer, Response

_LEAST_PERCENT = 5


def points_to_confirm(response: Response, ontology: Ontology) -> list[str]:
    """답의 IR에서 적지 않고 넘어갔거나 잘못 골랐을 수 있는 것. 형식에는 맞아 검증에는 걸리지 않는다."""
    if not isinstance(response, Answer):
        return []
    ir = response.ir
    return [*_ranges_left_out(ir, ontology), *_places_left_out(ir, ontology), *_wholes_left_out(ir),
            *_values_left_out(ir), *_percents_written_whole(ir), *_top_not_chosen(ir), *_graded_before_choosing(ir),
            *_ranked_before_having(ir), *_last_place_first(ir), *_off_the_default_date(ir, ontology),
            *_later_orders_of_new_customers(ir, ontology)]


def changes_not_asked(before: Response, after: Response, doubts: list[str], ontology: Ontology) -> list[str]:
    """`doubts`로 되짚은 답이 묻지 않은 것까지 바꾼 것. 기간만 물었거나 값의 열만 물었을 때 본다."""
    if not isinstance(before, Answer) or not isinstance(after, Answer) or not doubts:
        return []
    if set(doubts) <= set(_ranges_left_out(before.ir, ontology)):
        if _without_inner_ranges(before.ir) != _without_inner_ranges(after.ir):
            return ["개체별 집계의 기간을 물었는데 다른 것을 바꿨다"]
    elif set(doubts) <= set(_values_left_out(before.ir)):
        shown = [metric.model_dump(exclude={"name", "hidden"}) for metric in after.ir.shown_metrics]
        kept = [metric.model_dump(exclude={"name"}) for metric in after.ir.metrics]
        if any(
            metric.model_dump(exclude={"name", "hidden"}) not in shown
            and metric.model_dump(exclude={"name"}) not in kept
            for metric in before.ir.metrics
        ):
            return ["값의 열을 물었는데 있던 지표를 바꿨다"]
    return []


def _without_inner_ranges(ir: IR) -> tuple[str, list[object]]:
    """개체별 집계와 그 `minus`, `divide`의 `filters`에서 기간을 뺀 IR의 `ir_key`와 정렬 기준."""
    copied = ir.model_copy(deep=True)
    for item, _ in copied.entities():
        for filters in _entity_scopes(item):
            filters[:] = [inside for inside in filters if not isinstance(inside, TimeRangeFilter)]
    columns = {item.ref: item.model_dump(exclude={"name"}) for item in (*copied.dimensions, *copied.metrics)}
    return ir_key(copied), [(columns[order.by], order.direction) for order in copied.order_by]


def _entity_scopes(item: PerEntity) -> list[list[Filter]]:
    """개체별 집계가 쓰는 `filters`. `minus`와 `divide`는 따로 적은 것만 낸다."""
    operands = [operand.filters for operand in (item.minus, item.divide) if operand is not None]
    return [item.filters, *(filters for filters in operands if filters is not None)]


def _ranges_left_out(ir: IR, ontology: Ontology) -> Iterator[str]:
    """바깥에 기간이 있는데 개체별 집계의 `filters`에는 기간이 없는 것. `[]`로 적은 것은 전체 기간을 고른 것이다.

    개체마다 날짜가 하나로 정해지면(주문의 구매 시점) 바깥 기간과 늘 같으므로 뺀다.
    """
    for scope in (ir.filters, *(metric.filters for metric in ir.metrics)):
        around = [*ir.filters, *scope]
        ranges = sorted({item.dimension for item in around if isinstance(item, TimeRangeFilter)})
        if not ranges:
            continue
        inner: list[tuple[PerEntity, Per]] = [(item, item.per) for item in scope if isinstance(item, MetricFilter)]
        if scope is ir.filters:
            inner = [(item, per) for item, per in ir.entities() if not isinstance(item, MetricFilter)] + inner
        for item, per in inner:
            measured = item.metric if isinstance(item.metric, str) else item.metric.ref
            written = "filters" in item.model_fields_set
            loose = ranges
            if not isinstance(per, str) or not groups_by_value(per, ontology):
                loose = [used for used in ranges if all(
                    ontology.graph.fan_outs(concept, ontology.dimension_concept(used)) for concept in per_concepts(per)
                )]
            if not loose:
                continue
            if not written or any(
                filters and not any(isinstance(inside, TimeRangeFilter) for inside in filters)
                for filters in _entity_scopes(item)
            ):
                yield (
                    f"per {per}, metric {measured}의 filters에 기간이 없어 전체 기간으로 집계한다. "
                    f"바깥의 {', '.join(loose)} 범위는 여기에 걸리지 않는다. 같은 기간으로 집계하려면 이미 "
                    "적은 조건은 그대로 두고 그 time_range를 이 filters에 더한다. 전체 기간이 맞으면 "
                    f"{'그대로 답한다' if written else 'filters를 []로 적는다'}"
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
    """비중, 누적, 이동평균을 구한 값이나, 나눌 값은 있는데 나누어질 값의 열이 없는 지표."""
    shown = [metric for metric in ir.shown_metrics if isinstance(metric, MetricRef)]
    plain = {metric.id for metric in shown if not metric.calc}
    asked: dict[str, None] = {}
    for metric in shown:
        first = metric.calc[0] if metric.calc else None
        if metric.id in plain:
            continue
        if isinstance(first, (Share, RunningTotal, MovingAverage)) or (
            isinstance(first, Divide) and first.metric in plain
        ):
            asked[metric.id] = None
    for id_ in asked:
        yield (
            f"{id_}: 계산한 값만 결과에 나오고 {id_} 값은 나오지 않는다. 질문이 값도 물었으면 calc 없는 "
            f"{id_}를 metrics에 더하고, 누적 비중과 비중을 함께 물었으면 열을 따로 적는다. 묻지 않았으면 그대로 답한다"
        )


def _graded_before_choosing(ir: IR) -> Iterator[str]:
    """개체를 지표로 골랐는데 등급은 고르기 전의 모든 개체에서 매기는 차원."""
    for ref in ir.dimensions:
        if not isinstance(ref, EntityDimension) or not ref.is_ranked or ref.chosen_by:
            continue
        concepts = set(per_concepts(ref.per))
        if any(isinstance(item, MetricFilter) and set(per_concepts(item.per)) == concepts for item in ir.filters):
            yield (
                f"{ref.name}: IR의 filters로 고른 개체가 아니라 모든 개체에서 등급을 매긴다. 고른 개체끼리 매기려면 "
                "그 조건을 이 차원의 filters로 옮기고, 전체에서 매긴 등급이 맞으면 그대로 답한다"
            )


def _ranked_before_having(ir: IR) -> Iterator[str]:
    """having으로 거르기 전의 행까지 넣어 매긴 순위."""
    if not ir.having:
        return
    ranked = {having.column for having in ir.having if isinstance(having, ColumnHaving)}
    for metric in ir.metrics:
        for calc in metric.calc:
            if isinstance(calc, Rank) and "after_having" not in calc.model_fields_set and metric.ref not in ranked:
                yield (
                    f"{metric.ref}: having으로 빠지는 행도 넣어 순위를 매긴다. 남은 행끼리 매기려면 after_having을 "
                    "true로, 전체에서의 순위가 맞으면 false로 적는다"
                )


def _percents_written_whole(ir: IR) -> Iterator[str]:
    """증감률 열에 퍼센트로 적은 것으로 보이는 조건."""
    rates = {
        metric.ref
        for metric in ir.metrics
        if metric.calc and isinstance(last := metric.calc[-1], Change) and last.output == "pct_change"
    }
    for having in ir.having:
        if isinstance(having, ColumnHaving) and having.column in rates:
            values = having.value if isinstance(having.value, list) else [having.value]
            if any(abs(value) >= _LEAST_PERCENT for value in values):
                yield (
                    f"{having.column}: 증감률은 비율이라 30% 감소는 -0.3이다. 조건 {having.op} {having.value}이 "
                    "퍼센트로 적은 것이면 100으로 나눠 적고, 정말 몇 배인지를 뜻하면 그대로 답한다"
                )


def _top_not_chosen(ir: IR) -> Iterator[str]:
    """상위와 나머지를 나누고 어느 쪽을 볼지 적지 않은 차원."""
    chosen = {having.dimension for having in ir.having if isinstance(having, DimensionHaving)}
    for dimension in ir.dimensions:
        if not isinstance(dimension, EntityDimension) or dimension.labels:
            continue
        if isinstance(dimension.top_percent, float) and dimension.ref not in chosen:
            yield (
                f"{dimension.ref}: 상위와 나머지가 모두 행으로 나온다. 질문이 상위만 물었으면 having에 "
                f"{dimension.ref} = true를 적고, 둘을 견주는 질문이면 그대로 답한다"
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


def _last_place_first(ir: IR) -> Iterator[str]:
    """순위가 낮은 행부터 놓는 정렬."""
    ranks = {metric.ref for metric in ir.metrics if metric.calc and isinstance(metric.calc[-1], Rank)}
    for order in ir.order_by:
        if order.by in ranks and order.direction == "desc":
            yield (
                f"{order.by}: 값이 순위라 desc로 정렬하면 순위가 낮은 행부터 놓인다. 1위부터 놓으려면 asc로 적는다"
            )


def _later_orders_of_new_customers(ir: IR, ontology: Ontology) -> Iterator[str]:
    """첫 구매일로 고른 고객을 지역마다 세면서, 첫 구매 주문만 남기지 않은 고객 수."""
    places = [item.id for item in ir.dimensions
              if isinstance(item, DimensionRef) and item.id
              and ontology.dimension_concept(item.id) == ORDER_CUSTOMER]
    if not places:
        return
    (customer,) = ontology.concepts[CUSTOMER].identity_columns
    for metric in ir.metrics:
        if not isinstance(metric, MetricRef) or metric.id not in ontology.metrics:
            continue
        if not any(base.source.column == customer for base in ontology.base_metrics(metric.id)):
            continue
        scope = (*ir.filters, *metric.filters)
        chosen = any(isinstance(item, TimeRangeFilter) and item.dimension == FIRST_PURCHASE_DATE for item in scope)
        first_only = any(isinstance(item, DimensionFilter) and item.dimension.id == PURCHASE_NUMBER for item in scope)
        if chosen and not first_only:
            yield (
                f"{metric.ref}: 첫 구매로 고른 고객을 모든 주문의 {', '.join(places)}로 나눈다. "
                "고객 수라면 purchase_number가 1인 주문만 센다. 첫 구매 뒤의 주문까지 세는 질문이면 그대로 답한다"
            )


def _off_the_default_date(ir: IR, ontology: Ontology) -> Iterator[str]:
    """기간을 기준 날짜가 아니라 같은 주문이 진행된 다른 날짜에만 건 지표. 고객이나 판매자의 날짜는 뺀다."""
    for metric in ir.metrics:
        if not isinstance(metric, MetricRef) or metric.id not in ontology.metrics:
            continue
        bases = ontology.base_metrics(metric.id)
        defaults = {base.default_time_dimension for base in bases if base.default_time_dimension}
        ranges = {item.dimension for item in (*ir.filters, *metric.filters) if isinstance(item, TimeRangeFilter)}
        entities = {
            used for used in ranges for default in defaults
            if ontology.graph.fan_outs(ontology.dimension_concept(used), ontology.dimension_concept(default))
        }
        if defaults and ranges and not defaults & ranges and not entities:
            yield (
                f"{metric.ref}: 기간을 {', '.join(sorted(ranges))}에 걸었는데 이 지표의 기준 날짜는 "
                f"{', '.join(sorted(defaults))}다. 질문이 언제 도착했거나 작성했는지를 "
                "말했으면 그대로 답한다. 배송 완료나 지연처럼 상태를 이르는 말뿐이면 기준 날짜에 건다"
            )
