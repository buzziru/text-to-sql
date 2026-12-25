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
    Filter,
    MetricFilter,
    MetricRef,
    MetricUse,
    Per,
    PeriodUnit,
    ResultMetric,
    SegmentFilter,
    TimeRangeFilter,
)
from text_to_sql.ontology import CategoryDimension, Ontology, TimeDimension, label_of
from text_to_sql.periods import time_bounds
from text_to_sql.values import Grain, Op

_COMPARED = {Op.GT: "초과", Op.GTE: "이상", Op.LT: "미만", Op.LTE: "이하"}
_UNITS = {PeriodUnit.DAY: "일", PeriodUnit.WEEK: "주", PeriodUnit.MONTH: "개월", PeriodUnit.YEAR: "년"}
_ELAPSED = {"day": "일수", "week": "주 수", "month": "달 수(달력의 달로 셈)", "full_month": "달 수(꽉 찬 달로 셈)"}


def conditions_of(ir: IR, ontology: Ontology) -> list[str]:
    """결과 전체에 걸린 조건, 열 하나에만 걸린 조건, 개체를 묶은 기준, 결과 행을 고른 조건을 차례로 낸다."""
    return [
        *(_filter(item, ontology) for item in ir.filters),
        *_column_conditions(ir, ontology),
        *(_entity_group(ref, ontology) for ref in ir.dimensions if isinstance(ref, EntityDimension)),
        *_row_conditions(ir, ontology),
    ]


def _column_conditions(ir: IR, ontology: Ontology) -> Iterator[str]:
    for metric in ir.metrics:
        for i, use in enumerate(ir.column_uses(metric)):
            own = [_filter(item, ontology) for item in use.filters if item not in ir.filters]
            if parts := [*own, *_params(use.params)]:
                column = metric.ref if i == 0 else f"{metric.ref} 계산에 쓴 {_measured(use, ontology)}"
                yield f"{column}에만: {', '.join(parts)}"


def _entity_group(ref: EntityDimension, ontology: Ontology) -> str:
    entity, metric = _entity(ref.per, ontology), label_of(ontology.metrics[ref.metric])
    group = f"{entity}별 {metric}"
    if ref.top_percent is not None:
        group = f"{entity} 중 {metric} 상위 {ref.top_percent:g}%"
    elif ref.ntile is not None:
        group += f" {ref.ntile}등급(1이 가장 큼)"
    inside = [*(_filter(item, ontology) for item in ref.filters), *_params(ref.params), *_orders(ref.orders)]
    return f"{ref.name}: {group}{_in_brackets(inside)}"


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
    value = label_of(ontology.metrics[item.metric])
    inside = [*(_filter(nested, ontology) for nested in item.filters), *_params(item.params), *_orders(item.orders)]
    if item.minus is not None:
        value = f"{value} - {label_of(ontology.metrics[item.minus.metric])}"
        inside += [f"뺀 값에만 {part}" for part in _params(item.minus.params)]
    compared = _compared(item.op, item.value, None, ontology)
    return f"{_entity(item.per, ontology)}마다 {value}: {compared}{_in_brackets(inside)}"


def _measured(use: MetricUse, ontology: Ontology) -> str:
    return label_of(ontology.metrics[use.metric]) if isinstance(use.metric, str) else use.name


def _plain_metric(metric: ResultMetric) -> str | None:
    """이름을 붙이지도 계산하지도 않아 지표의 이름으로 부를 수 있는 열이면 그 지표."""
    is_plain = isinstance(metric, MetricRef) and metric.ref == metric.id and not (metric.calc or metric.each)
    return metric.ref if is_plain else None


def _entity(per: Per, ontology: Ontology) -> str:
    ids = [per] if isinstance(per, str) else per
    return "·".join(label_of(ontology.dimensions[id_]) for id_ in ids)


def _dimension(ref: DimensionRef, ontology: Ontology) -> str:
    if ref.elapsed is not None:
        return _elapsed(ref.elapsed, ontology)
    assert ref.id is not None
    item = ontology.dimensions[ref.id]
    if isinstance(item, TimeDimension) and ref.grain is not None:
        named = [alias.text for alias in item.aliases if not isinstance(alias, str) and alias.grain is ref.grain]
        return named[0] if named else f"{label_of(item)}({ref.grain})"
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
