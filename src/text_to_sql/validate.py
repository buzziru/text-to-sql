"""IR이 온톨로지와 맞는지 보는 검사."""

from collections.abc import Iterator
from dataclasses import dataclass

from text_to_sql.grouped import grouped_split, with_grouped
from text_to_sql.ir import (
    BLANK_IN_TOTALS,
    IR,
    Aggregated,
    Change,
    Dimension,
    DimensionFilter,
    DimensionHaving,
    DimensionRef,
    Divide,
    EntityDimension,
    EntityMetric,
    Filter,
    Having,
    Measure,
    MetricFilter,
    MetricRef,
    MetricUse,
    Minus,
    PairDimension,
    Per,
    PerEntity,
    ResultMetric,
    RunningTotal,
    SegmentFilter,
    Step,
    TimeRangeFilter,
    ValueAggregate,
    compared_time,
    per_concepts,
    repeated_dimensions,
)
from text_to_sql.joins import (
    VALID_ORDER,
    Node,
    Rejection,
    SplitCondition,
    comes_from_items,
    dimension_node,
    dimension_nodes,
    filter_nodes,
    groups_by_value,
    in_one_order,
    meet_in_one_row,
    per_dimensions,
    plan_joins,
    releases_orders,
    releases_values,
    row_concept,
    value_fan_outs,
)
from text_to_sql.ontology import (
    DELIVERED,
    ORDER_STATUS,
    BaseMetric,
    CategoryDimension,
    NumberDimension,
    Ontology,
    RatioMetric,
    TimeDimension,
    params_problems,
)
from text_to_sql.values import Op, Scalar, is_number

type Reference = tuple[str, str]



@dataclass(frozen=True)
class Problems:
    """`missing`은 온톨로지에 없는 id이고, `rejected`는 IR을 다시 적어야 하는 까닭이다.

    `missing`이 있으면 다른 검사를 하지 않아 `rejected`가 빈다.
    """

    missing: list[Reference]
    rejected: list[str]


def validate(ir: IR, ontology: Ontology) -> Problems:
    """IR이 온톨로지와 맞는지 본다. 둘 다 비어 있는 IR만 컴파일한다."""
    if missing := missing_ids([ir], ontology):
        return Problems(sorted(missing), [])
    checks = [
        ir_params_problems, _dimension_problems, _pair_problems, ir_value_problems, ir_per_problems, ir_order_problems,
        ir_calc_problems, _top_problems, _spread_problems,
    ]
    rejected = [problem for check in checks for problem in check(ir, ontology)]
    return Problems([], list(dict.fromkeys(rejected or _join_problems(ir, ontology))))


def referenced_ids(ir: IR) -> set[Reference]:
    """IR이 온톨로지에서 가리키는 id를 (종류, id) 쌍으로 모은다."""
    refs: set[Reference] = set()

    def dimension(ref: Dimension) -> None:
        if isinstance(ref, EntityDimension):
            grouped(ref, ref.per)
        elif isinstance(ref, PairDimension):
            refs.update(("dimension", id_) for id_ in (ref.pair, *ref.same))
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
            grouped(item, item.per)

    def grouped(item: PerEntity, per: Per) -> None:
        if isinstance(per, str):
            refs.add(("per", per))
        else:
            refs.update(("concept", concept) for concept in per)
        measured(item)

    def measured(item: PerEntity) -> None:
        for part in (item, item.minus, item.divide):
            if part is not None:
                source(part.metric)
                for inner in part.filters or []:
                    condition(inner)

    def source(metric: Aggregated) -> None:
        if isinstance(metric, str):
            refs.add(("metric", metric))
        else:
            refs.update(("concept", concept) for concept in per_concepts(metric.per))
            if isinstance(metric.of, EntityMetric):
                measured(metric.of)
            else:
                dimension(metric.of)

    def measure(item: Measure) -> None:
        for ref in item.split(ir.dimensions):
            dimension(ref)
        for inner in item.filters:
            condition(inner)
        if item.top is not None:
            refs.add(("concept", item.top.per))
        if item.each is not None:
            period = item.each
            refs.update({("dimension", period.dimension), ("time_grain", f"{period.dimension}/{period.grain}")})

    for metric in ir.metrics:
        source(metric if isinstance(metric, ValueAggregate) else metric.id)
        measure(metric)
        for calc in metric.calc:
            if isinstance(calc, Change):
                refs.add(("dimension", calc.time_dimension))
            elif isinstance(calc, (Minus, Divide)):
                source(calc.metric)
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
            f"{id_}/{grain}"
            for id_, item in ontology.dimensions.items() if isinstance(item, TimeDimension)
            for grain in item.time_grains
        },
        "metric": ontology.metrics.keys(),
        "dimension": ontology.dimensions.keys(),
        "rule": ontology.rules.keys(),
        "concept": ontology.concepts.keys(),
        "per": {*ontology.concepts, *(id_ for id_ in ontology.dimensions if groups_by_value(id_, ontology))},
    }
    return {(kind, name) for ir in irs for kind, name in referenced_ids(ir) if name not in known[kind]}


def ir_params_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """IR이 가리키는 지표와 규칙마다 파라미터 값이 빠지거나 남거나 범위를 벗어났는지 본다."""
    for use in ir.metric_uses():
        if isinstance(use.metric, str):
            yield from params_problems(use.name, use.params, ontology.metric_parameters(use.metric), ontology)
    for item in ir.all_filters():
        if isinstance(item, SegmentFilter):
            yield from params_problems(item.rule, item.params, ontology.rule_parameters(item.rule), ontology)


def _dimension_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """시간 차원과 수치 차원에만 쓰는 것을 다른 차원에 썼는지, 조건의 값이 그 차원의 값과 견줄 수 있는지 본다."""
    dimensions = {ref.ref: ref for ref in ir.dimensions if not isinstance(ref, PairDimension)}
    filters = list(ir.all_filters())
    conditions = [
        *((item.dimension, item.op, item.value) for item in filters if isinstance(item, DimensionFilter)),
        *(
            (dimensions[item.dimension], item.op, item.value)
            for item in ir.having if isinstance(item, DimensionHaving)
        ),
    ]
    refs = [
        *ir.dimensions,
        *(ref for use in ir.metric_uses() for ref in use.dimensions),
        *(
            use.metric.of for use in ir.metric_uses()
            if not isinstance(use.metric, str) and isinstance(use.metric.of, DimensionRef)
        ),
        *(ref for ref, _, _ in conditions),
    ]
    times = [
        *(item.dimension for item in filters if isinstance(item, TimeRangeFilter)),
        *(calc.time_dimension for metric in ir.metrics for calc in metric.calc if isinstance(calc, Change)),
    ]
    binned = []
    for ref in refs:
        if isinstance(ref, DimensionRef) and ref.elapsed is not None:
            times += [ref.elapsed.start, ref.elapsed.end]
        elif isinstance(ref, DimensionRef) and ref.id is not None and ref.bins is not None:
            binned.append(ref.id)
    for id_ in dict.fromkeys(times):
        if not isinstance(ontology.dimensions[id_], TimeDimension):
            yield f"{id_}: 시간 차원이 아니라 날짜 범위나 기간을 정하지 못한다"
    for id_ in dict.fromkeys(binned):
        if not isinstance(ontology.dimensions[id_], NumberDimension):
            yield f"{id_}: 수치 차원이 아니라 bins로 묶지 못한다"
    for ref, op, value in conditions:
        yield from _condition_problems(ref, op, value, ontology)
    for measure in (*ir.metrics, *ir.operands()):
        yield from _split_problems(measure, ir.dimensions, ontology)
    names = [*(metric.ref for metric in ir.metrics), *(ref.ref for ref in with_grouped(ir.dimensions, ontology))]
    if repeated := sorted({name for name in names if names.count(name) > 1}):
        yield f"늘 함께 나누는 차원(group_with)과 결과 열 이름이 겹친다: {repeated}. 지표나 차원의 name을 바꾼다"


def _split_problems(measure: Measure, dimensions: list[Dimension], ontology: Ontology) -> Iterator[str]:
    """대신 쓸 차원의 값이 원래 차원과 같은 종류인지, 늘 함께 나누는 차원이 바꾼 뒤에도 짝이고 겹치지 않는지 본다."""
    problems = list(_broken_splits(measure, dimensions, ontology))
    yield from problems
    if measure.split_by and not problems:
        split = measure.model_copy(update={"split_by": grouped_split(measure, dimensions, ontology)})
        if repeated := repeated_dimensions(split.split(with_grouped(dimensions, ontology))):
            yield f"split_by로 바꾸면 늘 함께 나누는 차원까지 내용이 같은 차원이 두 번 생긴다: {repeated}"


def _broken_splits(measure: Measure, dimensions: list[Dimension], ontology: Ontology) -> Iterator[str]:
    refs = {ref.id: ref for ref in dimensions if isinstance(ref, DimensionRef)}
    for ref in dimensions:
        if not isinstance(ref, DimensionRef) or ref.id is None:
            continue
        target = measure.split_by.get(ref.ref, ref.id)
        if target is None:
            continue
        before, after = ontology.dimensions[ref.id], ontology.dimensions[target]
        if type(before) is not type(after):
            yield f"split_by의 '{ref.ref}'와 {target}은 값의 종류가 달라 바꾸지 못한다"
        elif len(before.group_with) != len(after.group_with):
            yield (
                f"split_by의 '{ref.ref}'과 {target}은 늘 함께 나누는 차원(group_with)의 짝이 맞지 않아 바꾸지 못한다"
            )
        else:
            for given, wanted in zip(before.group_with, after.group_with, strict=True):
                if given in refs and measure.split_by.get(refs[given].ref, given) != wanted:
                    yield f"split_by: '{ref.ref}'와 늘 함께 나누는 '{refs[given].ref}'를 {wanted}로 나눠야 한다"


def _pair_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """짝으로 나눌 수 있는 지표인지, 함께 쓴 차원과 조건이 상품 항목의 것이 아닌지 본다."""
    for pair in ir.dimensions:
        if not isinstance(pair, PairDimension):
            continue
        for id_ in pair.same:
            if not comes_from_items(dimension_node(id_, ontology), ontology):
                yield f"{id_}: 상품 항목마다 정해지는 값이 아니라 same에 쓰지 못한다"
        for use in ir.metric_uses():
            if pair not in use.dimensions or not isinstance(use.metric, str):
                continue
            for base in ontology.base_metrics(use.metric):
                grain = Node(base.grain.concept, base.source.table)
                if base.aggregation.counts_every_row or comes_from_items(grain, ontology):
                    yield f"{base.id}: 행을 모두 더하거나 상품 항목을 집계하는 지표라 짝으로 나누지 못한다"
            nodes = {ref.ref: dimension_nodes(ref, ontology) for ref in use.dimensions}
            for item in use.filters:
                if isinstance(item, SegmentFilter):
                    nodes[item.rule] = filter_nodes(item, ontology)
                elif isinstance(item, DimensionFilter) and item.dimension.id == pair.pair and _picks_one(item):
                    yield f"{pair.pair}: 조건이 짝의 양쪽에 걸리므로 한 값만 고르면 짝이 없다"
            for name, found in nodes.items():
                if any(comes_from_items(node, ontology) for node in found):
                    yield f"{name}: 상품 항목의 값이라 짝으로 나눌 때 함께 쓰지 못한다"


def _picks_one(item: DimensionFilter) -> bool:
    return item.op is Op.EQ or (item.op is Op.IN and isinstance(item.value, list) and len(set(item.value)) == 1)


def _spread_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """열로 놓을 차원이 혼자 나뉘는지 본다."""
    for ref in ir.dimensions:
        if ir.spread is not None and ref.ref == ir.spread.dimension and len(with_grouped([ref], ontology)) > 1:
            yield f"{ref.ref}: 늘 함께 나누는 차원(group_with)이 있어 열로 놓지 못한다"


def _condition_problems(
    ref: DimensionRef | EntityDimension, op: Op, value: Scalar | list[Scalar] | None, ontology: Ontology
) -> Iterator[str]:
    if value is None:
        return
    values = value if isinstance(value, list) else [value]
    if isinstance(ref, EntityDimension) or ref.id is None:
        is_flag = isinstance(ref, EntityDimension) and isinstance(ref.top_percent, float) and not ref.labels
        name = ref.name if isinstance(ref, EntityDimension) else "elapsed"
        grades = ref.grades if isinstance(ref, EntityDimension) else []
        if (is_flag or grades) and not op.is_matching:
            yield f"{name}: 순서가 없는 값이라 {op}로 견주지 못한다"
        if grades:
            if wrong := [item for item in values if item not in grades]:
                yield f"{name}: 조건에 쓸 수 없는 값이다: {wrong}. 있는 값은 {', '.join(grades)}이다"
            return
        if wrong := [item for item in values if not (isinstance(item, bool) if is_flag else is_number(item))]:
            yield f"{name}: 조건에 쓸 수 없는 값이다: {wrong}. 값의 꼴: {'true나 false' if is_flag else '수'}"
        return
    dimension = ontology.dimensions[ref.id]
    if not op.is_matching and not dimension.is_ordered:
        yield f"{ref.id}: 순서가 없는 값이라 {op}로 견주지 못한다"
        return
    if op.is_matching:
        values = [item for item in values if item not in ontology.null_labels(ref.id)]
    if wrong := [item for item in values if not dimension.accepts(item, ref.grain, op)]:
        yield f"{ref.id}: 조건에 쓸 수 없는 값이다: {wrong}. 값의 꼴: {dimension.expected_value(ref.grain)}"
        if any(item in ontology.dimensions for item in wrong):
            yield f"{ref.id}: 다른 시간 차원과 견주는 조건은 값에 차원을 적지 않고 elapsed로 적는다"
    elif (known := ontology.listed_values(ref.id)) and (unknown := [item for item in values if item not in known]):
        yield f"{ref.id}: 없는 값이다: {unknown}. 있는 값은 {', '.join(known)}이다"


def ir_order_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """모든 상태의 주문을 셀 수 없는 지표에서 풀었는지, 배송 완료만 세면서 다른 상태를 보는지 본다.

    배송 완료만 고르는 조건과 다른 상태를 빼는 조건은 배송 완료 주문만 세는 것과 어긋나지 않아 받는다. 다른 상태를
    고르거나 배송 완료를 빼는 조건은 받지 않는다.
    """
    for use in ir.metric_uses():
        if use.orders == "all":
            if isinstance(use.metric, str):
                releasable = releases_orders(use.metric, ontology)
            else:
                releasable = releases_values(use.metric, ontology)
            if not releasable:
                yield f"{use.name}: 배송 완료 주문으로만 정의된 지표라 orders에 all을 쓰지 못한다"
        elif any(
            isinstance(ref, DimensionRef) and ref.id == ORDER_STATUS for ref in _read_dimensions(use, ontology)
        ) or any(looks_beyond_delivered(item, ontology) and not _removes_other_status(item) for item in use.filters):
            yield f"{use.name}: 배송 완료 주문만 세므로 다른 주문 상태를 보려면 orders를 all로 둔다"
    for metric in ir.metrics:
        if not isinstance(metric, ValueAggregate) or not isinstance(metric.of, EntityMetric):
            continue
        if metric.orders != metric.of.orders and in_one_order(row_concept(metric.per, ontology), ontology):
            yield f"{metric.ref}: 주문마다 구한 값이라 of의 orders를 바깥 orders와 같게 적는다"


def _top_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """상위 개체의 몫이나 누적 비중을 구할 때 개체별 값을 더할 수 있는 지표인지 본다."""
    for measure in (*ir.metrics, *ir.operands()):
        if measure.top is None:
            continue
        metric = measure.id if isinstance(measure, MetricRef) else getattr(measure, "metric", None)
        item = ontology.metrics[metric] if isinstance(metric, str) else None
        if not isinstance(item, BaseMetric) or not item.aggregation.counts_every_row:
            yield f"{metric}: 개체마다 구한 값을 더하면 겹쳐 세거나 뜻이 없어 top을 쓰지 못한다"
    for ref in ir.dimensions:
        if isinstance(ref, EntityDimension) and ref.cumulative_share is not None:
            item = ontology.metrics[ref.metric] if isinstance(ref.metric, str) else None
            adds_up = isinstance(item, BaseMetric) and item.aggregation.adds_up
            if not adds_up or ref.minus is not None or ref.divide is not None:
                yield f"{ref.name}: 비중을 쌓을 수 있는 합이나 개수가 아니라 cumulative_share를 쓰지 못한다"


def _join_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """지표를 그 차원으로 나누고 그 조건을 걸 수 있는지 조인 계획을 세워 본다. 파라미터 값이 맞는 IR에만 쓴다."""
    for use in ir.metric_uses():
        if isinstance(use.metric, str):
            metrics = [base.id for base in ontology.base_metrics(use.metric)]
        else:
            metrics = [use.metric]
        for metric in metrics:
            plan = plan_joins(metric, use.dimensions, use.filters, ontology, use.per, use.params, use.orders)
            if isinstance(plan, Rejection):
                for name, relationships in plan.fan_outs.items():
                    yield f"{plan.metric}: {name} 기준으로 나누면 같은 값을 여러 번 더한다({', '.join(relationships)})"
            elif isinstance(plan, SplitCondition):
                yield (
                    f"{plan.metric}: 조건 하나가 따로 늘어나는 관계({', '.join(plan.relationships)})에 함께 걸려 "
                    f"판정할 행이 정해지지 않는다: {plan.condition.model_dump_json(exclude_none=True)}"
                )


def ir_value_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """집계할 차원값이 수치인지, 셀 값이 범주인지, `per`의 개체마다 하나로 정해지는지 본다."""
    for use in ir.metric_uses():
        metric = use.metric
        if isinstance(metric, str) or isinstance(metric.of, EntityMetric):
            continue
        if metric.aggregate == "count_distinct":
            if metric.of.id is None or not isinstance(ontology.dimensions[metric.of.id], CategoryDimension):
                yield f"{metric.ref}: 범주 차원이 아니라 가짓수를 세지 못한다"
            elif ontology.identifies_entity(metric.of.id):
                yield f"{metric.ref}: {metric.of.id}은 개체라 가짓수로 세지 않는다. 온톨로지의 개수 지표를 쓴다"
        elif metric.of.id is not None:
            dimension = ontology.dimensions[metric.of.id]
            if not isinstance(dimension, NumberDimension) or not dimension.aggregatable:
                yield f"{metric.ref}: {metric.of.id}은 크기를 더하거나 평균할 수 있는 값이 아니라 집계하지 못한다"
        if value_fan_outs(metric.of, metric.per, ontology):
            yield f"{metric.ref}: {metric.per} 하나에 값이 여럿이라 하나로 정해지지 않는다. per를 값이 속한 개체로 둔다"


def ir_per_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """`per`에 적은 여러 개체가 한 행에서 짝지어지는지 본다."""
    entities = [(use.name, use.per) for use in ir.metric_uses() if use.per is not None]
    entities += [(metric.ref, metric.per) for metric in ir.metrics if isinstance(metric, ValueAggregate)]
    for name, per in dict.fromkeys((name, tuple(per_concepts(per))) for name, per in entities):
        concepts = list(per)
        if len(concepts) == 1:
            continue
        if not meet_in_one_row(concepts, ontology):
            yield f"{name}: 한 행에서 짝지어지지 않아 조합마다 집계하지 못한다({', '.join(concepts)})"


def _read_dimensions(use: MetricUse, ontology: Ontology) -> list[Dimension]:
    """결과를 나누거나 묶는 차원과, 차원값의 집계면 집계할 값."""
    grouped = [*use.dimensions, *(per_dimensions(use.per, ontology) if use.per is not None else [])]
    if isinstance(use.metric, str) or isinstance(use.metric.of, EntityMetric):
        return grouped
    return [*grouped, use.metric.of]


def picks_status(item: Filter, ontology: Ontology) -> bool:
    """주문 상태를 고르는 조건인지 본다."""
    if isinstance(item, SegmentFilter):
        return ORDER_STATUS in ontology.rules[item.rule].condition
    return isinstance(item, DimensionFilter) and item.dimension.id == ORDER_STATUS


def _removes_other_status(item: Filter) -> bool:
    """주문 상태를 고르는 조건이 배송 완료가 아닌 상태를 빼기만 하는지 본다."""
    if isinstance(item, SegmentFilter):
        return item.negate and item.rule != VALID_ORDER.rule
    if not isinstance(item, DimensionFilter) or not item.op.is_negative:
        return False
    return DELIVERED not in (item.value if isinstance(item.value, list) else [item.value])


def looks_beyond_delivered(item: Filter, ontology: Ontology) -> bool:
    """배송 완료가 아닌 주문도 고르는 상태 조건인지 본다."""
    if not picks_status(item, ontology):
        return False
    if isinstance(item, SegmentFilter):
        return item.rule != VALID_ORDER.rule or item.negate
    return not (
        isinstance(item, DimensionFilter)
        and item.op in (Op.EQ, Op.IN) and item.value in (DELIVERED, [DELIVERED])
    )


def ir_calc_problems(ir: IR, ontology: Ontology) -> Iterator[str]:
    """누적할 차원에 순서가 있는지, 비교 기간에도 같은 행이 있는지, 보이는 행을 더할 수 있는 지표인지 본다."""
    dimensions = {dimension.ref: dimension for dimension in ir.dimensions}
    for metric in ir.metrics:
        for calc in metric.calc:
            if isinstance(calc, (RunningTotal, Step)) and calc.along is not None:
                along = dimensions[calc.along]
                if (
                    isinstance(along, DimensionRef)
                    and along.id is not None
                    and not ontology.dimensions[along.id].is_ordered
                ):
                    yield f"{metric.ref}: {calc.along}은 순서가 있는 차원이 아니라 {calc.type}을 쓰지 못한다"
            if isinstance(calc, Change):
                yield from _change_problems(metric, calc, ir, ontology)
            if isinstance(calc, Minus) and isinstance(metric.calc[0], Divide) and isinstance(metric, MetricRef):
                if _is_ratio(calc.metric, ontology) and not _is_ratio(metric.id, ontology):
                    yield (
                        f"{metric.ref}: divide 뒤의 minus는 뺄 지표도 같은 지표로 나눈다. "
                        f"{calc.metric}은 이미 비율이라 두 번 나누게 된다. "
                        "minus에 비율의 분자인 지표를 적거나, divide 없이 비율 지표끼리 뺀다"
                    )
        blank = metric.hidden or any(isinstance(calc, BLANK_IN_TOTALS) for calc in metric.calc)
        if ir.totals == "shown" and not blank:
            yield from _shown_total_problems(metric, ontology)


def _is_ratio(metric: str, ontology: Ontology) -> bool:
    return isinstance(ontology.metrics[metric], RatioMetric)


def _change_problems(metric: ResultMetric, change: Change, ir: IR, ontology: Ontology) -> Iterator[str]:
    """한 시각만 비교 기간으로 옮기는데 같은 주문의 다른 시각이 행이나 기간을 정하고 있는지 본다."""
    def is_order_time(id_: str) -> bool:
        is_time = isinstance(ontology.dimensions[id_], TimeDimension)
        return is_time and in_one_order(ontology.dimension_concept(id_), ontology)

    column = next((ref.ref for ref in change.compared_in(metric.split(ir.dimensions))), None)
    for measure in (metric, *(calc for calc in metric.calc if isinstance(calc, (Minus, Divide)))):
        dimensions = measure.split(ir.dimensions)
        moved = compared_time(change, column, dimensions)
        if moved is None or not is_order_time(moved):
            continue
        conditions = [*ir.filters, *measure.filters]
        picked = [
            *(ref for ref in dimensions if isinstance(ref, DimensionRef)),
            *(
                item.dimension for item in conditions
                if isinstance(item, DimensionFilter) and item.value is not None and not item.op.is_negative
            ),
        ]
        fixed = [
            *(ref.id for ref in picked if ref.grain is None or not ref.grain.recurs_within_a_month),
            *(item.dimension for item in conditions if isinstance(item, TimeRangeFilter)),
        ]
        for id_ in dict.fromkeys(fixed):
            if id_ is not None and id_ != moved and is_order_time(id_):
                yield (
                    f"{metric.ref}: {moved}의 기간을 비교하면서 같은 주문의 {id_}로 나누거나 기간을 걸지 못한다. "
                    "결과를 나누는 것과 기간과 change를 한 시각으로 맞춘다"
                )


def _shown_total_problems(metric: ResultMetric, ontology: Ontology) -> Iterator[str]:
    subtrahends = [calc for calc in metric.calc if isinstance(calc, Minus)]
    if any(measure.each for measure in (metric, *subtrahends)) or any(isinstance(c, Divide) for c in metric.calc):
        yield f"{metric.ref}: 다시 집계하거나 나눈 값은 행끼리 더할 수 없어 totals에 shown을 쓰지 못한다"
    if any(None in measure.split_by.values() for measure in (metric, *subtrahends)):
        yield f"{metric.ref}: 행마다 되풀이되는 값은 더할 수 없어 totals에 shown을 쓰지 못한다"
    if isinstance(metric, ValueAggregate):
        yield f"{metric.ref}: 차원값의 집계는 행의 값을 더할 수 없어 totals에 shown을 쓰지 못한다"
    ids = [metric.id] if isinstance(metric, MetricRef) else []
    for id_ in (*ids, *(calc.metric for calc in subtrahends)):
        item = ontology.metrics[id_]
        if not isinstance(item, BaseMetric) or not item.aggregation.adds_up:
            yield f"{metric.ref}: {id_}은 행의 값을 더할 수 없어 totals에 shown을 쓰지 못한다"
