"""지표 하나를 차원으로 나누고 필터를 걸 때의 조인 계획을 만든다.

fan-out은 지표의 한 행이 조인 상대의 여러 행과 짝지어져 복제되는 일이다. 검증기는 `Rejection`과
`SplitCondition`을 거절 사유로 쓰고, 컴파일러는 `JoinPlan`을 SQL로 옮긴다. 처리 규칙은 `ontology/CLAUDE.md`에 있다.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from text_to_sql.copies import Copies
from text_to_sql.ir import (
    Aggregated,
    Dimension,
    DimensionFilter,
    DimensionRef,
    EntityDimension,
    Filter,
    MetricFilter,
    OrderScope,
    PairDimension,
    Per,
    SegmentFilter,
    TimeRangeFilter,
    ValueAggregate,
    ValueDivisor,
    per_concepts,
)
from text_to_sql.ontology import (
    DELIVERED_RULE,
    ORDER_ITEM,
    PRODUCT,
    AttributeRef,
    CategoryDimension,
    Ontology,
    RuleRef,
    Step,
)
from text_to_sql.values import Aggregation, Op, Params

VALID_ORDER = SegmentFilter(kind="segment", rule=DELIVERED_RULE)
_POSITIVE_OPS = {Op.NE: Op.EQ, Op.NOT_IN: Op.IN}


@dataclass(frozen=True)
class Node:
    """조인에 쓰는 테이블 하나와, 그 테이블의 행이 나타내는 개념."""

    concept: str
    table: str


@dataclass(frozen=True)
class Join:
    """`relationship`이 없으면 같은 개념의 다른 원천 테이블을 식별자로 잇는 조인이다.

    `matches_one`이면 `left`의 행마다 이어진 행이 꼭 하나다.
    """

    left: Node
    left_columns: tuple[str, ...]
    right: Node
    right_columns: tuple[str, ...]
    matches_one: bool
    relationship: str | None = None

    @property
    def same_row(self) -> bool:
        """같은 테이블을 한 행만 가리키는 같은 컬럼으로 이으면 양쪽이 같은 행이다."""
        return self.matches_one and self.left.table == self.right.table and self.left_columns == self.right_columns


@dataclass(frozen=True)
class ExistsFilter:
    """첫 조인은 바깥 질의의 테이블(`left`)과 잇는 조건이고, 나머지는 `LEFT JOIN`이다.

    한 행이 `filters`와 안쪽 `exists_filters`를 모두 만족해야 한다. `negated`이면 `NOT EXISTS`로
    걸고, 이때는 부정을 푼 조건이 들어 있다. `NOT EXISTS` 안에서는 조건의 판정이 NULL인 행도
    만족한 것으로 본다(`IS NOT FALSE`). 안쪽 `exists_filters`에도 똑같이 적용한다.
    """

    joins: list[Join]
    filters: list[Filter]
    exists_filters: list["ExistsFilter"]
    negated: bool = False


@dataclass(frozen=True)
class JoinPlan:
    """`joins`는 `base`에서 시작하는 `LEFT JOIN`의 순서다.

    `distinct_key`가 있으면 이 컬럼들과 차원 값의 조합마다 한 행만 남긴 뒤 집계한다.
    """

    base: Node
    joins: list[Join]
    row_filters: list[Filter]
    exists_filters: list[ExistsFilter]
    distinct_key: tuple[str, ...] | None


def nearest_column(node: Node, column: str, joins: list[Join], copies: Copies) -> tuple[Node, str]:
    """`node`의 컬럼과 값이 늘 같은 컬럼 가운데 바탕 테이블에 가장 가까운 것."""
    same = {node: column}
    while join := next((join for join in joins if join.right == node and join.matches_one), None):
        keys = dict(zip(join.right_columns, join.left_columns, strict=True))
        node = join.left
        found = [copies.get((node.table, (other.table, name))) for other, name in same.items()]
        if join.right in same:
            found.append(same[join.right] if join.same_row else keys.get(same[join.right]))
        if name := next((name for name in found if name is not None), None):
            same[node] = name
    return list(same.items())[-1]


@dataclass(frozen=True)
class Rejection:
    """`fan_outs`는 나누지 못하는 차원(`per`이면 개념)마다 행이 늘어나는 관계의 id다."""

    metric: str
    fan_outs: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class SplitCondition:
    """`condition` 하나가 서로 다른 fan-out 관계 둘 이상에 걸려, 한 행에서 판정하지 못한다."""

    metric: str
    condition: Filter
    relationships: tuple[str, ...]


class _SplitConditionError(Exception):
    def __init__(self, condition: Filter, relationships: tuple[str, ...]) -> None:
        super().__init__(condition, relationships)
        self.condition = condition
        self.relationships = relationships


@dataclass(frozen=True)
class _Aggregate:
    """지표나 차원값의 집계에서 조인을 정하는 데 쓰는 것."""

    name: str
    aggregation: Aggregation
    base: Node
    key: tuple[str, ...]
    default_rules: list[str]


def value_fan_outs(value: DimensionRef, per: Per, ontology: Ontology) -> list[str]:
    """개체 하나에 값이 여럿 짝지어지는 관계의 id를 모은다. 비어 있으면 개체마다 값이 하나로 정해진다.

    개체가 여럿이면 그 가운데 하나로 값이 정해지면 된다.
    """
    nodes = dimension_nodes(value, ontology)
    crossed = [
        min((ontology.graph.fan_outs(concept, node.concept) for concept in per_concepts(per)), key=len)
        for node in nodes
    ]
    return list(dict.fromkeys(id_ for found in crossed for id_ in found))


def meet_in_one_row(concepts: list[str], ontology: Ontology) -> bool:
    """개체들이 어떤 개념의 한 행에서 하나씩 정해지는지 본다.

    주문과 상품은 상품 항목 한 행에서 정해진다. 상품과 결제는 둘을 함께 정하는 개념이 없다.
    """
    return any(
        not any(ontology.graph.fan_outs(row, concept) for concept in concepts)
        for row in ontology.concepts
    )


def groups_by_value(per: str, ontology: Ontology) -> bool:
    """`per`에 개체 대신 적어 값마다 집계할 수 있는 차원인지."""
    dimension = ontology.dimensions.get(per)
    return (
        per not in ontology.concepts
        and isinstance(dimension, CategoryDimension)
        and isinstance(dimension.source, AttributeRef)
    )


def per_dimensions(per: Per, ontology: Ontology) -> list[DimensionRef]:
    """`per`에 적은 차원과 늘 함께 나누는 차원(`group_with`). 개체를 적었으면 비어 있다."""
    if not isinstance(per, str) or not groups_by_value(per, ontology):
        return []
    return [DimensionRef(id=id_) for id_ in (per, *ontology.dimensions[per].group_with)]


def per_nodes(per: Per, ontology: Ontology) -> list[Node]:
    if refs := per_dimensions(per, ontology):
        return list(dict.fromkeys(node for ref in refs for node in dimension_nodes(ref, ontology)))
    return [identity_node(concept, ontology) for concept in per_concepts(per)]


def row_concept(per: Per, ontology: Ontology) -> str:
    """한 행에서 `per`의 개체가 하나씩 정해지는 개념. 개체가 하나면 그 개체다."""
    concepts = per_concepts(per)
    if len(concepts) == 1:
        return concepts[0]
    rows = (row for row in ontology.concepts if not any(ontology.graph.fan_outs(row, item) for item in concepts))
    return next(rows, concepts[0])


def in_one_order(concept: str, ontology: Ontology) -> bool:
    """개체 하나가 주문 하나에 속하는 개념인지 관계의 `type`으로 본다."""
    return not ontology.graph.fan_outs(concept, _order_concept(ontology))


def _order_concept(ontology: Ontology) -> str:
    return ontology.rules[VALID_ORDER.rule].scope.concept


def releases_orders(metric: str, ontology: Ontology) -> bool:
    """배송 완료 조건을 풀 수 있는 지표인지 본다.

    주문 하나에 속하는 것을 한 행으로 세고 기본 조건이 배송 완료뿐인 지표만 푼다. 고객별로 미리 계산한 값과 배송
    기록을 쓰는 지표는 배송 완료 주문으로만 정의된다. 비율은 분자와 분모를 모두 풀 수 있어야 한다.
    """
    return all(
        in_one_order(item.grain.concept, ontology) and [ref.rule for ref in item.default_filters] == [VALID_ORDER.rule]
        for item in ontology.base_metrics(metric)
    )


def releases_values(metric: ValueAggregate | ValueDivisor, ontology: Ontology) -> bool:
    """차원값의 집계에서 배송 완료 조건을 풀 수 있는지 본다.

    주문 하나에 속하는 개체와, 주문 상태에 따라 값이 바뀌지 않는 상품의 속성만 푼다.
    """
    concept = row_concept(metric.per, ontology)
    return in_one_order(concept, ontology) or (concept == PRODUCT and isinstance(metric.of, DimensionRef))


def value_dimensions(metric: ValueAggregate | ValueDivisor, ontology: Ontology) -> list[DimensionRef]:
    """집계할 차원값. 가짓수를 셀 때는 늘 함께 나누는 차원(`group_with`)까지 한 값으로 본다.

    개체마다 집계한 지표를 다시 집계하면 비어 있다.
    """
    if not isinstance(metric.of, DimensionRef):
        return []
    if metric.aggregate != "count_distinct" or metric.of.id is None:
        return [metric.of]
    return [metric.of, *(DimensionRef(id=id_) for id_ in ontology.dimensions[metric.of.id].group_with)]


def aggregation_of(metric: Aggregated, ontology: Ontology) -> Aggregation:
    """비율이 아닌 지표나 차원값의 집계 방식."""
    if not isinstance(metric, str):
        return Aggregation(metric.aggregate.upper())
    (item,) = ontology.base_metrics(metric)
    return item.aggregation


def _aggregate(metric: Aggregated, ontology: Ontology) -> _Aggregate:
    """개체가 주문 하나에 속하면 차원값의 집계도 배송 완료 주문만 세는 것이 기본이다."""
    if not isinstance(metric, str):
        row = row_concept(metric.per, ontology)
        return _Aggregate(
            name=metric.ref,
            aggregation=aggregation_of(metric, ontology),
            base=identity_node(row, ontology),
            key=ontology.concepts[row].identity_columns,
            default_rules=[VALID_ORDER.rule] if in_one_order(row, ontology) else [],
        )
    (item,) = ontology.base_metrics(metric)
    concept = ontology.concepts[item.grain.concept]
    return _Aggregate(
        name=metric,
        aggregation=aggregation_of(metric, ontology),
        base=Node(item.grain.concept, item.source.table),
        key=tuple(concept.attribute(id_).source.column for id_ in item.grain.attribute),
        default_rules=[ref.rule for ref in item.default_filters],
    )


def plan_joins(
    metric: Aggregated,
    dimensions: Iterable[Dimension],
    filters: Iterable[Filter],
    ontology: Ontology,
    per: Per | None = None,
    params: Params | None = None,
    orders: OrderScope = "delivered",
) -> JoinPlan | Rejection | SplitCondition:
    """비율이 아닌 지표나 차원값의 집계 하나의 조인 계획을 만든다. 지표의 `default_filters`도 필터로 넣는다.

    `dimensions`와 `filters`는 그 지표에 걸리는 것이다(`Measure.split`으로 바꾼 차원, IR과 지표의 조건).
    `per`는 지표를 개체마다 집계할 때(`MetricFilter`, `EntityDimension`) 그 개체의 개념이다. 여럿이면 조합마다 집계한다.
    `params`는 지표가 받는 파라미터의 값이고, 그 파라미터를 받는 `default_filters`에 넘긴다.
    `orders`가 `all`이면 `default_filters`에서 배송 완료 조건을 뺀다. `releases_orders`인 지표에만 쓴다.
    차원값의 집계에 적힌 `filters`와 `orders`는 읽지 않으므로 지표처럼 인자로 넘긴다.

    조건을 걸 수 있는지는 `dimensions`와 `per` 없이 판정한다. 그래서 받은 계획은 차원을 줄여도 받는다.
    """
    item = _aggregate(metric, ontology)
    grouped = [(ref.ref, dimension_nodes(ref, ontology)) for ref in dimensions]
    if per is not None:
        grouped += [(node.concept, [node]) for node in per_nodes(per, ontology)]

    fan_outs: dict[str, tuple[str, ...]] = {}
    for name, nodes in grouped:
        crossed = [id_ for node in nodes for id_ in ontology.graph.fan_outs(item.base.concept, node.concept)]
        if crossed:
            fan_outs[name] = tuple(dict.fromkeys([*fan_outs.get(name, ()), *crossed]))
    if fan_outs and item.aggregation.counts_every_row:
        return Rejection(item.name, fan_outs)

    outer = _Joins(item.base, ontology)
    for _, nodes in grouped:
        for node in nodes:
            outer.reach(node)

    if not isinstance(metric, str):
        for ref in value_dimensions(metric, ontology):
            for node in dimension_nodes(ref, ontology):
                outer.reach(node)
        for concept in per_concepts(metric.per):
            outer.reach(identity_node(concept, ontology))

    values = params or {}
    defaults = [
        SegmentFilter(
            kind="segment", rule=rule, params={name: values[name] for name in ontology.rule_parameters(rule)}
        )
        for rule in item.default_rules
        if orders == "delivered" or rule != VALID_ORDER.rule
    ]
    fan_outs_to_orders = ontology.graph.fan_outs(item.base.concept, _order_concept(ontology))
    to_orders = frozenset(fan_outs_to_orders if orders == "delivered" else ())
    conditions = [*defaults, *filters]
    try:
        _place_filters(conditions, _Joins(item.base, ontology), to_orders, ontology)
        row_filters, exists_filters = _place_filters(conditions, outer, to_orders, ontology)
    except _SplitConditionError as split:
        return SplitCondition(item.name, split.condition, split.relationships)

    return JoinPlan(
        base=outer.base,
        joins=outer.joins,
        row_filters=row_filters,
        exists_filters=exists_filters,
        distinct_key=item.key if fan_outs else None,
    )


def _place_filters(
    conditions: list[Filter], scope: "_Joins", to_orders: frozenset[str], ontology: Ontology
) -> tuple[list[Filter], list[ExistsFilter]]:
    """`scope`의 행에 바로 걸 필터와, 다음 fan-out 관계마다 묶어 `EXISTS`로 걸 필터로 나눈다."""
    row_filters: list[Filter] = []
    groups: dict[str, tuple[Step, list[Filter]]] = {}
    for condition in conditions:
        steps = {}
        reached = []
        for node in filter_nodes(condition, ontology):
            step = scope.next_fan_out(node.concept)
            if step is None:
                scope.reach(node)
                reached.append(node.concept)
            else:
                steps[step.relationship] = step
        if not steps:
            row_filters.append(condition)
            continue
        already = {
            relationship
            for step in steps.values()
            for concept in reached
            for relationship in ontology.graph.fan_outs(step.source, concept)
        }
        if len(steps) > 1 or already:
            raise _SplitConditionError(condition, tuple(sorted(steps.keys() | already)))
        ((relationship, step),) = steps.items()
        groups.setdefault(relationship, (step, []))[1].append(condition)

    if to_orders & {join.relationship for join in scope.joins} and VALID_ORDER not in row_filters:
        scope.reach(*filter_nodes(VALID_ORDER, ontology))
        row_filters.append(VALID_ORDER)

    exists_filters = []
    for step, grouped in groups.values():
        positives = [positive for condition in grouped if (positive := _without_negation(condition)) is not None]
        negated = len(positives) == len(grouped)
        for conditions_on_row in [[positive] for positive in positives] if negated else [grouped]:
            inner = _Joins(scope.reach(Node(step.source, step.source_end.table)), ontology)
            inner.reach(Node(step.target, step.target_end.table))
            filters, nested = _place_filters(conditions_on_row, inner, to_orders, ontology)
            exists_filters.append(ExistsFilter(inner.joins, filters, nested, negated))
    return row_filters, exists_filters


class _Joins:
    """`base`에서 필요한 테이블까지 조인을 하나씩 더한다. 이미 조인한 테이블은 다시 쓴다."""

    def __init__(self, base: Node, ontology: Ontology) -> None:
        self.base = base
        self.joins: list[Join] = []
        self._ontology = ontology
        self._nodes = {base}

    def next_fan_out(self, concept: str) -> Step | None:
        """아직 조인하지 않은 구간에서 처음 만나는 fan-out 관계."""
        joined = {join.relationship for join in self.joins}
        steps = self._ontology.graph.path(self.base.concept, concept)
        return next((step for step in steps if step.fans_out and step.relationship not in joined), None)

    def reach(self, node: Node) -> Node:
        for step in self._ontology.graph.path(self.base.concept, node.concept):
            if not any(join.relationship == step.relationship for join in self.joins):
                left = self._same_concept(Node(step.source, step.source_end.table))
                right = Node(step.target, step.target_end.table)
                relationship = self._ontology.relationships[step.relationship]
                may_miss = relationship.null_label is not None and relationship.target == step.target
                self._add(Join(
                    left, (step.source_end.column,), right, (step.target_end.column,),
                    not step.fans_out and not may_miss, step.relationship,
                ))
        return self._same_concept(node)

    def _same_concept(self, node: Node) -> Node:
        if node not in self._nodes:
            left = next(joined for joined in self._order() if joined.concept == node.concept)
            key = self._ontology.concepts[node.concept].identity_columns
            self._add(Join(left, key, node, key, node == identity_node(node.concept, self._ontology)))
        return node

    def _order(self) -> list[Node]:
        return [self.base, *(join.right for join in self.joins)]

    def _add(self, join: Join) -> None:
        self.joins.append(join)
        self._nodes.add(join.right)


def pair_joins(ref: PairDimension, filters: list[Filter], ontology: Ontology) -> tuple[Node, list[Join]]:
    """상품 항목에서 주문, 짝을 이룰 값, 양쪽이 같아야 할 값, 짝에 건 조건까지의 조인."""
    joins = _Joins(identity_node(ORDER_ITEM, ontology), ontology)
    values = [node for id_ in (ref.pair, *ref.same) for node in _source_nodes(id_, ontology)]
    conditions = [node for item in filters for node in filter_nodes(item, ontology)]
    for node in (*dimension_nodes(ref, ontology), *values, *conditions):
        joins.reach(node)
    return joins.base, joins.joins


def comes_from_items(node: Node, ontology: Ontology) -> bool:
    """주문에서 상품 항목을 거쳐야 정해지는 개념인지 본다."""
    return any(step.target == ORDER_ITEM for step in ontology.graph.path(_order_concept(ontology), node.concept))


def narrows_pair(condition: Filter, ontology: Ontology) -> bool:
    """짝을 이룰 상품 항목마다 거는 조건인지."""
    return any(comes_from_items(node, ontology) for node in filter_nodes(condition, ontology))


def identity_node(concept: str, ontology: Ontology) -> Node:
    return Node(concept, ontology.concepts[concept].identity_table)


def _rule_nodes(rule: str, ontology: Ontology) -> list[Node]:
    return [Node(item.scope.concept, item.scope.table) for item in ontology.rule_chain(rule)]


def dimension_node(dimension: str, ontology: Ontology) -> Node:
    return Node(ontology.dimension_concept(dimension), ontology.dimension_table(dimension))


def _source_nodes(dimension: str, ontology: Ontology) -> list[Node]:
    source = ontology.dimensions[dimension].source
    if isinstance(source, RuleRef):
        return _rule_nodes(source.rule, ontology)
    return [dimension_node(dimension, ontology)]


def dimension_nodes(ref: Dimension, ontology: Ontology) -> list[Node]:
    if isinstance(ref, EntityDimension):
        return per_nodes(ref.per, ontology)
    if isinstance(ref, PairDimension):
        return [identity_node(_order_concept(ontology), ontology)]
    ids = [ref.id] if ref.elapsed is None else [ref.elapsed.start, ref.elapsed.end]
    return [node for dimension in ids if dimension is not None for node in _source_nodes(dimension, ontology)]


def _without_negation(condition: Filter) -> Filter | None:
    match condition:
        case DimensionFilter(op=op) if op in _POSITIVE_OPS:
            return condition.model_copy(update={"op": _POSITIVE_OPS[op]})
        case SegmentFilter(negate=True):
            return condition.model_copy(update={"negate": False})
    return None


def filter_nodes(condition: Filter, ontology: Ontology) -> list[Node]:
    match condition:
        case DimensionFilter():
            return dimension_nodes(condition.dimension, ontology)
        case TimeRangeFilter():
            return _source_nodes(condition.dimension, ontology)
        case SegmentFilter():
            return _rule_nodes(condition.rule, ontology)
        case MetricFilter():
            return per_nodes(condition.per, ontology)
