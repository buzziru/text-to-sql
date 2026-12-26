"""IR에 적힌 조건을 사용자가 읽을 말로 옮긴다. 질문을 잘못 옮긴 IR을 답에서 알아보게 하려는 것이다."""

from collections.abc import Iterator
from datetime import timedelta

from text_to_sql.ir import (
    IR,
    ColumnHaving,
    Dimension,
    DimensionFilter,
    DimensionHaving,
    DimensionRef,
    Elapsed,
    EntityDimension,
    EntityMetric,
    Filter,
    MetricFilter,
    MetricRef,
    MetricUse,
    Minus,
    PairDimension,
    Per,
    PerEntity,
    PeriodUnit,
    ResultMetric,
    SegmentFilter,
    TimeRangeFilter,
    ValueAggregate,
    ValueDivisor,
    operands_of,
)
from text_to_sql.joins import narrows_pair
from text_to_sql.ontology import CategoryDimension, Ontology, TimeDimension, label_of
from text_to_sql.periods import time_bounds
from text_to_sql.values import Grain, Op

_COMPARED = {Op.GT: "초과", Op.GTE: "이상", Op.LT: "미만", Op.LTE: "이하"}
_UNITS = {
    PeriodUnit.DAY: "일", PeriodUnit.WEEK: "주", PeriodUnit.MONTH: "개월",
    PeriodUnit.QUARTER: "분기", PeriodUnit.YEAR: "년",
}
_GRAINS = {
    Grain.DAY: "일", Grain.WEEK: "주", Grain.MONTH: "월", Grain.QUARTER: "분기", Grain.YEAR: "연도",
    Grain.DAY_OF_WEEK: "요일", Grain.MONTH_OF_YEAR: "연도를 가리지 않은 월", Grain.HOUR: "시간대",
}
_ELAPSED = {
    "hour": "시간", "day": "일수", "week": "주 수", "month": "달 수(달력의 달로 셈)",
    "full_month": "달 수(꽉 찬 달로 셈)",
}


def conditions_of(ir: IR, ontology: Ontology) -> list[str]:
    """결과 전체에 걸린 조건, 열 하나에만 걸린 조건, 개체를 묶은 기준, 결과 행을 고른 조건을 차례로 낸다."""
    return [
        *_common_conditions(ir, ontology),
        *_column_conditions(ir, ontology),
        *(_entity_group(ref, ontology) for ref in ir.dimensions if isinstance(ref, EntityDimension)),
        *(_named_ranges(ref, ontology) for ref in ir.dimensions if isinstance(ref, DimensionRef) and ref.labels),
        *_row_conditions(ir, ontology),
    ]


def _common_conditions(ir: IR, ontology: Ontology) -> Iterator[str]:
    pair = next((ref for ref in ir.dimensions if isinstance(ref, PairDimension)), None)
    for item in ir.filters:
        both = "짝의 양쪽 모두 " if pair is not None and narrows_pair(item, ontology) else ""
        yield f"{both}{_filter(item, ontology)}"
    if pair is not None and pair.same:
        yield f"짝의 양쪽이 같은 것: {', '.join(label_of(ontology.dimensions[id_]) for id_ in pair.same)}"


def _column_conditions(ir: IR, ontology: Ontology) -> Iterator[str]:
    for metric in ir.metrics:
        roles = [None, *("뺀" if isinstance(operand, Minus) else "나눈" for operand in operands_of(metric))]
        found: list[str] = []
        for role, use in zip(roles, ir.column_uses(metric), strict=True):
            own = [_filter(item, ontology) for item in use.filters if item not in ir.filters]
            if parts := [*own, *_params(use.params)]:
                column = metric.ref if role is None else f"{metric.ref} 계산에서 {role} {_measured(use, ontology)}"
                found.append(f"{column}에만: {', '.join(parts)}")
        for role, measure in zip(roles, (metric, *operands_of(metric)), strict=True):
            if measure.top is not None:
                column = metric.ref if role is None else f"{metric.ref} 계산에서 {role} 값"
                found.append(f"{column}: 행마다 값이 큰 {_entity(measure.top.per, ontology)} {measure.top.n}개만 더함")
        if isinstance(metric, ValueAggregate) and isinstance(metric.of, EntityMetric):
            value, inside = _per_entity(metric.of, ontology)
            entity = _entity(metric.per, ontology)
            inside.append("집계할 행이 없으면 뺌")
            found.append(f"{metric.ref}: {entity}마다 구한 {value}의 {metric.summary}{_in_brackets(inside)}")
        yield from dict.fromkeys(found)


def _entity_group(ref: EntityDimension, ontology: Ontology) -> str:
    entity = _entity(ref.per, ontology)
    metric, inside = _per_entity(ref, ontology)
    group = f"{entity}별 {metric}"
    if ref.cumulative_share is not None:
        edges = ", ".join(f"{edge:g}%" for edge in ref.cumulative_share)
        group = f"{metric} 내림차순으로 {entity}의 비중을 쌓아 {edges}에서 나눈 등급"
    elif isinstance(ref.top_percent, list):
        edges = ", ".join(f"{edge:g}%" for edge in ref.top_percent)
        group = f"{metric} 내림차순으로 {entity} 수의 상위 {edges}에서 나눈 구간"
    elif ref.top_percent is not None:
        group = f"{entity} 중 {metric} 상위 {ref.top_percent:g}%"
    elif ref.ntile is not None:
        group += f"에 따라 나눈 1~{ref.ntile}등급(1등급이 가장 {'작음' if ref.smallest_first else '큼'})"
    if ref.labels:
        group += f", 이름은 {'작은' if ref.bins or ref.smallest_first else '큰'} 쪽부터 {', '.join(ref.labels)}"
    if ref.labels and ref.bins:
        group += f"(경계 {', '.join(f'{edge:g}' for edge in ref.bins)})"
    return f"{ref.name}: {group}{_in_brackets(inside)}"


def _named_ranges(ref: DimensionRef, ontology: Ontology) -> str:
    edges = ", ".join(f"{edge:g}" for edge in ref.bins or [])
    return f"{ref.ref}: {_dimension(ref, ontology)}의 구간, 이름은 작은 쪽부터 {', '.join(ref.labels)}(경계 {edges})"


def _row_conditions(ir: IR, ontology: Ontology) -> Iterator[str]:
    named = {ref.ref: _dimension(ref, ontology) for ref in ir.dimensions if isinstance(ref, DimensionRef)}
    named |= {id_: label_of(ontology.metrics[id_]) for metric in ir.metrics if (id_ := _plain_metric(metric))}
    for item in ir.having:
        if isinstance(item, DimensionHaving):
            ref = next(ref for ref in ir.dimensions if ref.ref == item.dimension)
            compared = _compared(item.op, item.value, ref, ontology)
            yield f"결과 행: {named.get(item.dimension, item.dimension)} {compared}"
        elif isinstance(item, ColumnHaving):
            yield f"결과 행: {item.column} {_compared(item.op, item.value, None, ontology)}"
        else:
            extra = [*_params(item.params), *_orders(item.orders)]
            value = _compared(item.op, item.value, None, ontology)
            yield f"결과 행: {label_of(ontology.metrics[item.metric])} {value}{_in_brackets(extra)}"
    if ir.spread is not None:
        name = named.get(ir.spread.dimension, ir.spread.dimension)
        yield f"결과 열: {name}" + (f" 가운데 전체 값이 큰 {ir.spread.n}개" if ir.spread.n else "")
    if ir.limit is not None:
        order = ", ".join(
            f"{named.get(item.by, item.by)} {'내림차순' if item.direction == 'desc' else '오름차순'}"
            for item in ir.order_by
        )
        per = ", ".join(named.get(name, name) for name in ir.limit.per)
        yield f"결과 행: {f'{per}마다 ' if per else ''}{order} {ir.limit.n}개".replace("  ", " ")


def _filter(item: Filter, ontology: Ontology) -> str:
    match item:
        case TimeRangeFilter():
            return f"{label_of(ontology.dimensions[item.dimension])}: {_range(item, ontology)}"
        case DimensionFilter():
            return f"{_dimension(item.dimension, ontology)}: {_compared(item.op, item.value, item.dimension, ontology)}"
        case SegmentFilter():
            rule = ontology.rules[item.rule].description.split(". ")[0].strip().rstrip(".")
            return f"{'다음이 아닌 것: ' if item.negate else ''}{rule}{_in_brackets(_params(item.params))}"
        case MetricFilter():
            return _metric_filter(item, ontology)


def _metric_filter(item: MetricFilter, ontology: Ontology) -> str:
    value, inside = _per_entity(item, ontology)
    compared = _compared(item.op, item.value, None, ontology)
    return f"{_entity(item.per, ontology)}마다 {value}: {compared}{_in_brackets(inside)}"


def _per_entity(item: PerEntity, ontology: Ontology) -> tuple[str, list[str]]:
    """개체마다 구한 값의 이름과 그 집계에 걸린 조건."""
    def label(metric: str | ValueDivisor) -> str:
        return label_of(ontology.metrics[metric]) if isinstance(metric, str) else metric.ref

    value = label(item.metric)
    inside = [*(_filter(nested, ontology) for nested in item.filters), *_params(item.params), *_orders(item.orders)]
    for operand, sign, role in ((item.minus, "-", "뺀"), (item.divide, "÷", "나눈")):
        if operand is None:
            continue
        value = f"{value} {sign} {label(operand.metric)}"
        own = [_filter(nested, ontology) for nested in operand.filters or []] or ["조건 없음"] * (
            operand.filters is not None and bool(item.filters)
        )
        inside += [f"{role} 값에만 {part}" for part in (*own, *_params(operand.params))]
    if item.minus is not None and item.minus.absolute:
        value = f"절댓값({value})"
    return value, inside


def _measured(use: MetricUse, ontology: Ontology) -> str:
    return label_of(ontology.metrics[use.metric]) if isinstance(use.metric, str) else use.name


def _plain_metric(metric: ResultMetric) -> str | None:
    """지표를 그대로 낸 열이면 그 지표. 계산하거나 좁힌 열은 지표의 이름으로 부르면 다른 값으로 읽힌다."""
    return metric.ref if metric == MetricRef(id=metric.ref, hidden=metric.hidden) else None


def _entity(per: Per, ontology: Ontology) -> str:
    ids = [per] if isinstance(per, str) else per
    return "·".join(
        ontology.concepts[id_].aliases[0] if id_ in ontology.concepts else label_of(ontology.dimensions[id_])
        for id_ in ids
    )


def _dimension(ref: DimensionRef, ontology: Ontology) -> str:
    if ref.elapsed is not None:
        return _elapsed(ref.elapsed, ontology)
    assert ref.id is not None
    item = ontology.dimensions[ref.id]
    if isinstance(item, TimeDimension) and ref.grain is not None:
        named = [alias.text for alias in item.aliases if not isinstance(alias, str) and alias.grain is ref.grain]
        return named[0] if named else f"{label_of(item)}({_GRAINS[ref.grain]})"
    return label_of(item)


def _elapsed(elapsed: Elapsed, ontology: Ontology) -> str:
    start, end = (label_of(ontology.dimensions[id_]) for id_ in (elapsed.start, elapsed.end))
    return f"{start}부터 {end}까지의 {_ELAPSED[elapsed.unit]}"


def _range(item: TimeRangeFilter, ontology: Ontology) -> str:
    start, end = time_bounds(item, ontology)
    parts = [f"{start}부터"] if start is not None else []
    if end is not None:
        parts.append(f"{end - timedelta(days=1)}까지")
    last = f" (최근 {item.last.n}{_UNITS[item.last.unit]})" if item.last is not None else ""
    return " ".join(parts) + last


def _compared(op: Op, value: object, ref: Dimension | None, ontology: Ontology) -> str:
    values = [_shown(one, ref, ontology) for one in (value if isinstance(value, list) else [value])]
    match op:
        case Op.IS_NULL:
            return "값 없음"
        case Op.IS_NOT_NULL:
            return "값 있음"
        case Op.BETWEEN:
            return f"{values[0]}부터 {values[1]}까지"
        case Op.NE | Op.NOT_IN:
            return f"{', '.join(values)} 제외"
        case Op.EQ | Op.IN:
            return ", ".join(values)
        case _:
            return f"{values[0]} {_COMPARED[op]}"


def _shown(value: object, ref: Dimension | None, ontology: Ontology) -> str:
    if isinstance(value, bool) and isinstance(ref, EntityDimension):
        return "해당" if value else "나머지"
    if isinstance(ref, DimensionRef) and ref.id is not None:
        item = ontology.dimensions[ref.id]
        if isinstance(value, bool) and isinstance(item, CategoryDimension) and item.labels is not None:
            return item.labels[value]
        if ref.grain is Grain.DAY_OF_WEEK and isinstance(value, int):
            return ref.grain.number_names[value - 1]
    return f"{value:,}" if isinstance(value, float | int) and not isinstance(value, bool) else str(value)


def _params(params: dict[str, int]) -> list[str]:
    return [f"{name}={value}" for name, value in params.items()]


def _orders(orders: str) -> list[str]:
    return ["모든 상태의 주문"] if orders == "all" else []


def _in_brackets(parts: list[str]) -> str:
    return f" ({', '.join(parts)})" if parts else ""
