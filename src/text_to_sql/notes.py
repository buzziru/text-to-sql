"""결과와 함께 보여 줄 안내를 IR과 온톨로지에서 구한다."""

import re
from datetime import date, timedelta

from text_to_sql.copies import gold_copies
from text_to_sql.ir import (
    IR,
    Aggregated,
    Change,
    Dimension,
    DimensionFilter,
    DimensionHaving,
    DimensionRef,
    EntityDimension,
    EntityMetric,
    Filter,
    MetricFilter,
    MetricUse,
    OrderScope,
    PairDimension,
    PeriodUnit,
    RunningTotal,
    SegmentFilter,
    Share,
    TimeRangeFilter,
    ValueAggregate,
)
from text_to_sql.joins import JoinPlan, dimension_nodes, in_one_order, plan_joins, row_concept, value_dimensions
from text_to_sql.ontology import AS_OF_DATE, Ontology, RatioMetric, RuleRef, TimeDimension, label_of
from text_to_sql.periods import Period, common, is_in, moved_back, periods_of, time_bounds, week_start
from text_to_sql.validate import looks_beyond_delivered, picks_status, referenced_ids
from text_to_sql.values import Grain


def basis_of(ir: IR, ontology: Ontology) -> list[str]:
    """지표 열이 어떤 상태의 주문을 세었는지. 모든 열이 같으면 하나만, 다르면 열마다 낸다.

    주문을 읽지 않는 열(상품 목록의 상품 수)에는 기준이 없다. 다른 지표로 나누거나 뺀 열은 그 지표의 기준도 함께 낸다.
    """
    found = {
        metric.ref: list(dict.fromkeys(
            name for use in ir.column_uses(metric) for name in _scopes(use, ontology)
        ))
        for metric in ir.metrics
    }
    kinds = {tuple(names) for names in found.values()}
    if len(kinds) == 1 and all(len(names) == 1 for names in kinds):
        return list(*kinds)
    return [f"{column}: {'과 '.join(names)}" for column, names in found.items() if names]


def _scopes(use: MetricUse, ontology: Ontology) -> list[str]:
    """집계하는 자리가 세는 주문. 개체를 고르거나 묶는 지표만 주문을 읽으면 그 지표의 것을 낸다."""
    if _reads_orders(use, ontology):
        return [_scope(use.orders, use.filters, ontology)]
    read = [*use.dimensions, *use.filters, *([] if isinstance(use.metric, str) else [use.metric.of])]
    entities = [item for item in read if isinstance(item, (EntityDimension, EntityMetric, MetricFilter))]
    return [_scope(item.orders, item.filters, ontology) for item in entities]


def _scope(orders: OrderScope, filters: list[Filter], ontology: Ontology) -> str:
    by_status = [item for item in filters if picks_status(item, ontology)]
    if orders == "delivered" or not all(looks_beyond_delivered(item, ontology) for item in by_status):
        return "배송 완료 주문"
    return "조건으로 고른 상태의 주문" if by_status else "모든 상태의 주문"


def _reads_orders(use: MetricUse, ontology: Ontology) -> bool:
    """주문에 속한 것을 세거나, 주문을 거쳐 조인하거나, 주문으로 미리 계산한 값을 읽는지 본다."""
    if isinstance(use.metric, str):
        items = ontology.base_metrics(use.metric)
        starts_from_orders = any(item.default_filters for item in items)
        metrics: list[Aggregated] = [item.id for item in items]
        refs: list[Dimension] = []
    else:
        starts_from_orders = in_one_order(row_concept(use.metric.per, ontology), ontology)
        metrics = [use.metric]
        refs = [*value_dimensions(use.metric, ontology)]
    if starts_from_orders or any(isinstance(item, SegmentFilter) for item in use.filters):
        return True
    refs += [*use.dimensions, *(item.dimension for item in use.filters if isinstance(item, DimensionFilter))]
    ids = [id_ for ref in refs if isinstance(ref, DimensionRef) for id_ in _dimension_ids(ref)]
    ids += [item.dimension for item in use.filters if isinstance(item, TimeRangeFilter)]
    if any(_is_computed(id_, ontology) for id_ in ids):
        return True
    plans = [
        plan_joins(metric, use.dimensions, use.filters, ontology, use.per, use.params, use.orders) for metric in metrics
    ]
    return any(isinstance(plan, JoinPlan) and bool(plan.joins or plan.exists_filters) for plan in plans)


def _dimension_ids(ref: DimensionRef) -> list[str]:
    if ref.elapsed is not None:
        return [ref.elapsed.start, ref.elapsed.end]
    return [] if ref.id is None else [ref.id]


def _is_computed(dimension: str, ontology: Ontology) -> bool:
    """`sql/gold/`가 옮기지 않고 계산한 값인지 본다. gold가 계산한 값은 모두 주문에서 나온다."""
    source = ontology.dimensions[dimension].source
    if isinstance(source, RuleRef):
        return True
    column = ontology.concepts[source.concept].attribute(source.attribute).source
    copied = {(table, name) for (table, _), name in gold_copies().items()}
    return column.table.startswith("gold.") and (column.table, column.column) not in copied


SAME_DAY_NOTE = "같은 날의 배송 완료 주문은 한 번의 구매로 묶고, 다른 날의 주문을 다음 구매로 셌다."


def notes_of(ir: IR, ontology: Ontology) -> list[str]:
    kinds = (_overlap_notes, _dimension_notes, _disordered_notes, _month_end_notes, _cut_week_notes,
             _same_day_notes, _judged_only_notes)
    return [note for notes in kinds for note in notes(ir, ontology)]


def _overlap_notes(ir: IR, ontology: Ontology) -> list[str]:
    """행마다 센 값을 더하면 전체보다 클 수 있는 지표의 안내."""
    names: dict[str, None] = {}
    for metric in ir.shown_metrics:
        if metric.each or metric.top or not all(isinstance(calc, (Share, RunningTotal)) for calc in metric.calc):
            continue
        if isinstance(metric, ValueAggregate):
            counted = {ref.id for ref in value_dimensions(metric, ontology)}
            rows = metric.split(ir.dimensions)
            if metric.aggregate == "count_distinct" and any(
                not isinstance(ref, DimensionRef) or ref.id not in counted for ref in rows
            ):
                names[metric.name] = None
            continue
        item = ontology.metrics[metric.id]
        if isinstance(item, RatioMetric):
            continue
        if item.aggregation.counts_items and any(isinstance(ref, PairDimension) for ref in ir.dimensions):
            names[label_of(item)] = None
        nodes = [node for ref in metric.split(ir.dimensions) for node in dimension_nodes(ref, ontology)]
        if any(ontology.counts_again(item, node.concept) for node in nodes):
            names[label_of(item)] = None
    return [f"{name}: 한 대상을 여러 행에서 셀 수 있어, 행의 합이 전체보다 클 수 있다." for name in names]


def _judged_only_notes(ir: IR, ontology: Ontology) -> list[str]:
    """업무 규칙이 일부 대상만 판정하면(`applies_when`) 그 대상을 알린다. 주문 상태는 `basis_of`가 낸다."""
    refs = referenced_ids(ir)
    read = [id_ for kind, id_ in refs if kind == "rule"]
    metrics = [metric for kind, id_ in refs if kind == "metric" for metric in ontology.base_metrics(id_)]
    read += [item.rule for metric in metrics for item in metric.default_filters]
    judged = [rule for id_ in read for rule in ontology.rule_chain(id_)[1:] if rule.scope.concept != "order"]
    texts = [rule.description.split(". ")[0].strip().rstrip(".") for rule in judged]
    return [f"{text}만 판정했다." for text in dict.fromkeys(texts)]


def _same_day_notes(ir: IR, ontology: Ontology) -> list[str]:
    """같은 날의 주문을 구매 하나로 묶은 값(`merges_same_day`)을 차원, 지표, 규칙 가운데 하나라도 읽으면 붙는 안내."""
    refs = referenced_ids(ir)
    rules = {id_ for kind, id_ in refs if kind == "rule"}
    read: set[tuple[str, str]] = set()
    for kind, id_ in refs:
        if kind == "metric":
            for metric in ontology.base_metrics(id_):
                rules |= {item.rule for item in metric.default_filters}
                read |= {(metric.source.table, column) for column in metric.source.columns}
        elif kind == "dimension":
            source = ontology.dimensions[id_].source
            if isinstance(source, RuleRef):
                rules.add(source.rule)
            else:
                column = ontology.concepts[source.concept].attribute(source.attribute).source
                read.add((column.table, column.column))
    for id_ in rules:
        rule = ontology.rules[id_]
        read |= {(rule.scope.table, name) for name in re.findall(r"[a-z_]+", rule.condition)}
    merged = {
        (item.source.table, item.source.column)
        for concept in ontology.concepts.values() for item in concept.attributes if item.merges_same_day
    }
    return [SAME_DAY_NOTE] if read & merged else []


def _dimension_notes(ir: IR, ontology: Ontology) -> list[str]:
    """차원에 적힌 안내 가운데 이 질의가 그 차원으로 나눈 지표의 것."""
    notes = [
        note.text
        for use in ir.metric_uses()
        for ref in use.dimensions if isinstance(ref, DimensionRef) and ref.id is not None
        for note in ontology.dimensions[ref.id].result_notes if note.metric == use.metric
    ]
    return list(dict.fromkeys(notes))


def _disordered_notes(ir: IR, ontology: Ontology) -> list[str]:
    """함께 쓴 두 시각의 순서가 뒤바뀐 기록이 있을 수 있을 때의 안내."""
    used: dict[str, TimeDimension] = {}
    for kind, id_ in referenced_ids(ir):
        if kind == "dimension" and isinstance(item := ontology.dimensions[id_], TimeDimension):
            used[f"{item.source.concept}.{item.source.attribute}"] = item
    notes = []
    for constraint in ontology.constraints.values():
        if constraint.type != "temporal" or constraint.severity != "warning":
            continue
        for condition in constraint.conditions:
            sides = [
                side if "." in side else f"{constraint.concept}.{side}"
                for side in (condition.left, condition.right) if side is not None
            ]
            if all(side in used for side in sides):
                names = ", ".join(label_of(used[side]) for side in sides)
                notes.append(f"{names}: 기록된 순서가 뒤바뀐 경우가 섞여 있을 수 있다.")
    return notes


def _month_end_notes(ir: IR, ontology: Ontology) -> list[str]:
    """비교할 달에는 없는 날이 일별 결과나, 통째로 옮긴 범위의 시작과 끝에 들 수 있을 때의 안내."""
    for metric in ir.metrics:
        for change in metric.calc:
            if not isinstance(change, Change) or change.unit in (PeriodUnit.DAY, PeriodUnit.WEEK):
                continue
            grains = [ref.grain for ref in change.compared_in(metric.split(ir.dimensions))]
            bounds = [
                time_bounds(item, ontology) for item in (*ir.filters, *metric.filters)
                if isinstance(item, TimeRangeFilter) and item.dimension == change.time_dimension
            ]
            if grains in ([], [Grain.DAY]) and _has_day_to_clamp(bounds, change, is_daily=bool(grains)):
                return ["비교할 달에 같은 날이 없으면 그 달의 말일과 비교했다."]
    return []


def _cut_week_notes(ir: IR, ontology: Ontology) -> list[str]:
    """주마다의 값이나 최근 몇 주의 값에, 기간이나 데이터의 끝에서 잘린 주가 들 때의 안내.

    배송 완료 주문의 데이터는 기준일 전날에 끝난 것으로 본다. 주로 나눈 시각의 기간으로 옮기지 못하는 시간 조건이
    있으면 마지막 주가 결과에 있는지 알 수 없어 데이터의 끝은 알리지 않는다.
    """
    dimensions = {ref.ref: ref for ref in ir.dimensions}
    chosen = [(dimensions[item.dimension], item) for item in ir.having if isinstance(item, DimensionHaving)]
    row_conditions = [
        (ref, periods_of(ref, item.op, item.value))
        for ref, item in chosen if isinstance(ref, DimensionRef) and _is_time(ref, ontology)
    ]
    as_of = ontology.reference_dates[AS_OF_DATE].value
    notes = []
    for use in ir.metric_uses():
        conditions = _time_conditions(use.filters, ontology)
        by_week = [ref.id for ref in use.dimensions if isinstance(ref, DimensionRef) and ref.grain is Grain.WEEK]
        last_weeks = [
            item.dimension for item in use.filters
            if isinstance(item, TimeRangeFilter) and item.last is not None and item.last.unit is PeriodUnit.WEEK
        ]
        for time_id in dict.fromkeys([*by_week, *last_weeks]):
            periods = [(date.min, as_of if use.orders == "delivered" else date.max)]
            weeks = days = [(date.min, date.max)]
            may_miss_the_end = False
            for id_, found in conditions:
                if id_ == time_id and found is not None:
                    periods = common(periods, found)
                else:
                    may_miss_the_end = True
            for ref, found in row_conditions:
                own = next((one for one in use.dimensions if one.ref == ref.ref), None)
                if own is None:
                    continue
                if not isinstance(own, DimensionRef) or own.id != time_id or found is None:
                    may_miss_the_end = True
                elif ref.grain is Grain.WEEK:
                    weeks = common(weeks, found)
                else:
                    days = common(days, found)
            cuts: list[tuple[date, str]] = []
            in_same_week = False
            for (start, end), after in zip(periods, [*(start for start, _ in periods[1:]), None], strict=False):
                last = end - timedelta(days=1)
                if start != week_start(start) and not in_same_week:
                    cuts.append((start, f"{start}부터의 값"))
                in_same_week = after is not None and week_start(last) == week_start(after)
                if after is not None and in_same_week:
                    gap_end = after - timedelta(days=1)
                    gap = f"{end} 하루를" if gap_end == end else f"{end}부터 {gap_end}까지를"
                    cuts.append((last, f"{gap} 뺀 값"))
                elif end not in (date.max, week_start(end)) and not (may_miss_the_end and end == as_of):
                    cuts.append((last, f"{last}까지의 값"))
            notes += [
                f"{week_start(day)}에 시작하는 주는 {part}이라 한 주가 다 차지 않았다."
                for day, part in cuts if is_in(week_start(day), weeks) and is_in(day, days)
            ]
    return list(dict.fromkeys(notes))


def _time_conditions(
    filters: list[Filter], ontology: Ontology
) -> list[tuple[str | None, list[Period] | None]]:
    """시간 조건마다 그 시간 차원과 고르는 기간들."""
    found: list[tuple[str | None, list[Period] | None]] = []
    for item in filters:
        if isinstance(item, TimeRangeFilter):
            start, end = time_bounds(item, ontology)
            found.append((item.dimension, [(start or date.min, end or date.max)]))
        elif isinstance(item, DimensionFilter) and _is_time(item.dimension, ontology):
            found.append((item.dimension.id, periods_of(item.dimension, item.op, item.value)))
    return found


def _is_time(ref: DimensionRef, ontology: Ontology) -> bool:
    return ref.elapsed is not None or (ref.id is not None and isinstance(ontology.dimensions[ref.id], TimeDimension))


def _has_day_to_clamp(bounds: list[tuple[date | None, date | None]], change: Change, is_daily: bool) -> bool:
    """시작이나 끝이 없는 기간에는 그런 날이 있다고 본다. 달의 끝에서 끝난 범위는 비교할 달의 끝과 맞으므로 뺀다."""
    first = max((start for start, _ in bounds if start is not None), default=None)
    end = min((end for _, end in bounds if end is not None), default=None)
    if first is None or end is None:
        return True
    days = [first + timedelta(days=i) for i in range((end - first).days)]
    if not is_daily:
        days = [first] if end.day == 1 else [first, days[-1]]
    return any(moved_back(day, change.shift, change.unit).day != day.day for day in days)
