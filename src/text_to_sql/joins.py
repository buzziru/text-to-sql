"""지표 하나를 차원으로 나누고 필터를 걸 때의 조인 계획을 만든다.

fan-out은 지표의 한 행이 조인 상대의 여러 행과 짝지어져 복제되는 일이다. 검증기는 `Rejection`을
거절 사유로 쓰고, 컴파일러는 `JoinPlan`을 SQL로 옮긴다. 처리 규칙은 `ontology/CLAUDE.md`에 있다.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from text_to_sql.ir import (
    Dimension,
    DimensionFilter,
    DimensionRef,
    EntityDimension,
    Filter,
    MetricFilter,
    Op,
    OrderScope,
    Per,
    SegmentFilter,
    TimeRangeFilter,
    ValueAggregate,
    per_concepts,
)
from text_to_sql.ontology import Ontology, rule_parameters
from text_to_sql.values import Params

_ADDITIVE = frozenset({"SUM", "COUNT"})
VALID_ORDER = SegmentFilter(kind="segment", rule="valid_order")
_POSITIVE_OPS = {Op.NE: Op.EQ, Op.NOT_IN: Op.IN}


@dataclass(frozen=True)
class Node:
    """조인에 쓰는 테이블 하나와, 그 테이블의 행이 나타내는 개념."""

    concept: str
    table: str


@dataclass(frozen=True)
class Join:
    """`relationship`이 없으면 같은 개념의 다른 원천 테이블을 식별자로 잇는 조인이다."""

    left: Node
    left_columns: tuple[str, ...]
    right: Node
    right_columns: tuple[str, ...]
    relationship: str | None = None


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


@dataclass(frozen=True)
class Rejection:
    """`fan_outs`는 나누지 못하는 차원(`per`이면 개념)마다 행이 늘어나는 관계의 id다."""

    metric: str
    fan_outs: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class _Step:
    relationship: str
    source: str
    source_end: dict
    target: str
    target_end: dict
    fans_out: bool


def base_metrics(metric: str, ontology: Ontology) -> list[str]:
    """비율 지표는 분자와 분모로 풀고, 나머지는 그대로 둔다."""
    item = ontology.metrics[metric]
    if item["aggregation"] != "RATIO":
        return [metric]
    return [base for part in ("numerator", "denominator") for base in base_metrics(item[part], ontology)]


def value_fan_outs(value: DimensionRef, per: str, ontology: Ontology) -> list[str]:
    """개체 하나에 값이 여럿 짝지어지는 관계의 id를 모은다. 비어 있으면 개체마다 값이 하나로 정해진다."""
    return list(dict.fromkeys(
        step.relationship
        for node in _dimension_nodes(value, ontology)
        for step in _path(per, node.concept, ontology)
        if step.fans_out
    ))


def meet_in_one_row(concepts: list[str], ontology: Ontology) -> bool:
    """개체들이 어떤 개념의 한 행에서 하나씩 정해지는지 본다.

    주문과 상품은 상품 항목 한 행에서 정해진다. 상품과 결제는 둘을 함께 정하는 개념이 없다.
    """
    return any(
        not any(step.fans_out for concept in concepts for step in _path(row, concept, ontology))
        for row in ontology.concepts
    )


def in_one_order(concept: str, ontology: Ontology) -> bool:
    """개체 하나가 주문 하나에 속하는 개념인지 관계의 `type`으로 본다."""
    (order,) = _filter_nodes(VALID_ORDER, ontology)
    return not any(step.fans_out for step in _path(concept, order.concept, ontology))


def releases_orders(metric: str, ontology: Ontology) -> bool:
    """배송 완료 조건을 풀 수 있는 지표인지 본다.

    주문 하나에 속하는 것을 한 행으로 세고 기본 조건이 배송 완료뿐인 지표만 푼다. 고객별로 미리 계산한 값과 배송
    기록을 쓰는 지표는 배송 완료 주문으로만 정의된다. 비율은 분자와 분모를 모두 풀 수 있어야 한다.
    """
    items = [ontology.metrics[base] for base in base_metrics(metric, ontology)]
    return all(
        in_one_order(item["grain"]["concept"], ontology)
        and [entry["rule"] for entry in item["default_filters"]] == [VALID_ORDER.rule]
        for item in items
    )


def _value_item(value: ValueAggregate, ontology: Ontology) -> dict[str, Any]:
    """차원값의 집계를 지표 정의와 같은 꼴로 만든다. 개체가 주문 하나에 속하면 배송 완료 주문만 세는 것이 기본이다."""
    return {
        "aggregation": value.aggregate.upper(),
        "grain": {"concept": value.per, "attribute": ontology.concepts[value.per]["identity"]["attribute"]},
        "source": {"table": _identity_node(value.per, ontology).table},
        "default_filters": [{"rule": VALID_ORDER.rule}] if in_one_order(value.per, ontology) else [],
    }


def plan_joins(
    metric: str | ValueAggregate,
    dimensions: Iterable[Dimension],
    filters: Iterable[Filter],
    ontology: Ontology,
    per: Per | None = None,
    params: Params | None = None,
    orders: OrderScope = "delivered",
) -> JoinPlan | Rejection:
    """비율이 아닌 지표나 차원값의 집계 하나의 조인 계획을 만든다. 지표의 `default_filters`도 필터로 넣는다.

    `dimensions`와 `filters`는 그 지표에 걸리는 것이다(`Measure.split`으로 바꾼 차원, IR과 지표의 조건).
    `per`는 지표를 개체마다 집계할 때(`MetricFilter`, `EntityDimension`) 그 개체의 개념이다. 여럿이면 조합마다 집계한다.
    `params`는 지표가 받는 파라미터의 값이고, 그 파라미터를 받는 `default_filters`에 넘긴다.
    `orders`가 `all`이면 `default_filters`에서 배송 완료 조건을 뺀다. `releases_orders`인 지표에만 쓴다.
    차원값의 집계에 적힌 `filters`와 `orders`는 읽지 않으므로 지표처럼 인자로 넘긴다.
    """
    item = _value_item(metric, ontology) if isinstance(metric, ValueAggregate) else ontology.metrics[metric]
    grain = item["grain"]["concept"]
    grouped = {ref.ref: _dimension_nodes(ref, ontology) for ref in dimensions}
    if per is not None:
        grouped.update({concept: [_identity_node(concept, ontology)] for concept in per_concepts(per)})

    fan_outs = {
        name: tuple(dict.fromkeys(
            step.relationship for node in nodes for step in _path(grain, node.concept, ontology) if step.fans_out
        ))
        for name, nodes in grouped.items()
    }
    fan_outs = {name: relationships for name, relationships in fan_outs.items() if relationships}
    if fan_outs and item["aggregation"] in _ADDITIVE:
        return Rejection(metric if isinstance(metric, str) else metric.ref, fan_outs)

    outer = _Joins(Node(grain, item["source"]["table"]), ontology)
    for nodes in grouped.values():
        for node in nodes:
            outer.reach(node)

    if isinstance(metric, ValueAggregate):
        for node in _dimension_nodes(metric.of, ontology):
            outer.reach(node)

    values = params or {}
    defaults = [
        SegmentFilter(
            kind="segment", rule=rule, params={name: values[name] for name in rule_parameters(rule, ontology)}
        )
        for rule in (entry["rule"] for entry in item["default_filters"])
        if orders == "delivered" or rule != VALID_ORDER.rule
    ]
    (order,) = _filter_nodes(VALID_ORDER, ontology)
    to_orders = frozenset(step.relationship for step in _path(grain, order.concept, ontology) if step.fans_out)
    row_filters, exists_filters = _place_filters([*defaults, *filters], outer, to_orders, ontology)

    return JoinPlan(
        base=outer.base,
        joins=outer.joins,
        row_filters=row_filters,
        exists_filters=exists_filters,
        distinct_key=_as_tuple(item["grain"]["attribute"]) if fan_outs else None,
    )


def _place_filters(
    conditions: list[Filter], scope: "_Joins", to_orders: frozenset[str], ontology: Ontology
) -> tuple[list[Filter], list[ExistsFilter]]:
    """`scope`의 행에 바로 걸 필터와, 다음 fan-out 관계마다 묶어 `EXISTS`로 걸 필터로 나눈다."""
    row_filters: list[Filter] = []
    groups: dict[str, tuple[_Step, list[Filter]]] = {}
    for condition in conditions:
        steps = {}
        for node in _filter_nodes(condition, ontology):
            step = scope.next_fan_out(node.concept)
            if step is None:
                scope.reach(node)
            else:
                steps[step.relationship] = step
        if not steps:
            row_filters.append(condition)
            continue
        ((relationship, step),) = steps.items()
        groups.setdefault(relationship, (step, []))[1].append(condition)

    if to_orders & {join.relationship for join in scope.joins} and VALID_ORDER not in row_filters:
        scope.reach(*_filter_nodes(VALID_ORDER, ontology))
        row_filters.append(VALID_ORDER)

    exists_filters = []
    for step, grouped in groups.values():
        positives = [positive for condition in grouped if (positive := _without_negation(condition)) is not None]
        negated = len(positives) == len(grouped)
        for conditions_on_row in [[positive] for positive in positives] if negated else [grouped]:
            inner = _Joins(scope.reach(Node(step.source, step.source_end["table"])), ontology)
            inner.reach(Node(step.target, step.target_end["table"]))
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

    def next_fan_out(self, concept: str) -> _Step | None:
        """아직 조인하지 않은 구간에서 처음 만나는 fan-out 관계."""
        joined = {join.relationship for join in self.joins}
        steps = _path(self.base.concept, concept, self._ontology)
        return next((step for step in steps if step.fans_out and step.relationship not in joined), None)

    def reach(self, node: Node) -> Node:
        for step in _path(self.base.concept, node.concept, self._ontology):
            if not any(join.relationship == step.relationship for join in self.joins):
                left = self._same_concept(Node(step.source, step.source_end["table"]))
                right = Node(step.target, step.target_end["table"])
                self._add(Join(
                    left, (step.source_end["column"],), right, (step.target_end["column"],), step.relationship
                ))
        return self._same_concept(node)

    def _same_concept(self, node: Node) -> Node:
        if node not in self._nodes:
            left = next(joined for joined in self._order() if joined.concept == node.concept)
            key = _identity_columns(node.concept, self._ontology)
            self._add(Join(left, key, node, key))
        return node

    def _order(self) -> list[Node]:
        return [self.base, *(join.right for join in self.joins)]

    def _add(self, join: Join) -> None:
        self.joins.append(join)
        self._nodes.add(join.right)


def _as_tuple(value: str | list[str]) -> tuple[str, ...]:
    return (value,) if isinstance(value, str) else tuple(value)


def _attribute_source(concept: str, attribute: str, ontology: Ontology) -> dict:
    return next(a["source"] for a in ontology.concepts[concept]["attributes"] if a["id"] == attribute)


def _identity_columns(concept: str, ontology: Ontology) -> tuple[str, ...]:
    identity = _as_tuple(ontology.concepts[concept]["identity"]["attribute"])
    return tuple(_attribute_source(concept, attribute, ontology)["column"] for attribute in identity)


def _identity_node(concept: str, ontology: Ontology) -> Node:
    first = _as_tuple(ontology.concepts[concept]["identity"]["attribute"])[0]
    return Node(concept, _attribute_source(concept, first, ontology)["table"])


def _rule_nodes(rule: str, ontology: Ontology) -> list[Node]:
    item = ontology.rules[rule]
    node = Node(item["scope"]["concept"], item["scope"]["table"])
    if "applies_when" not in item:
        return [node]
    return [node, *_rule_nodes(item["applies_when"]["rule"], ontology)]


def _source_nodes(dimension: str, ontology: Ontology) -> list[Node]:
    source = ontology.dimensions[dimension]["source"]
    if "rule" in source:
        return _rule_nodes(source["rule"], ontology)
    return [Node(source["concept"], _attribute_source(source["concept"], source["attribute"], ontology)["table"])]


def _dimension_nodes(ref: Dimension, ontology: Ontology) -> list[Node]:
    if isinstance(ref, EntityDimension):
        return [_identity_node(concept, ontology) for concept in per_concepts(ref.per)]
    ids = [ref.id] if ref.elapsed is None else [ref.elapsed.start, ref.elapsed.end]
    return [node for dimension in ids if dimension is not None for node in _source_nodes(dimension, ontology)]


def _without_negation(condition: Filter) -> Filter | None:
    match condition:
        case DimensionFilter(op=op) if op in _POSITIVE_OPS:
            return condition.model_copy(update={"op": _POSITIVE_OPS[op]})
        case SegmentFilter(negate=True):
            return condition.model_copy(update={"negate": False})
    return None


def _filter_nodes(condition: Filter, ontology: Ontology) -> list[Node]:
    match condition:
        case DimensionFilter():
            return _dimension_nodes(condition.dimension, ontology)
        case TimeRangeFilter():
            return _source_nodes(condition.dimension, ontology)
        case SegmentFilter():
            return _rule_nodes(condition.rule, ontology)
        case MetricFilter():
            return [_identity_node(concept, ontology) for concept in per_concepts(condition.per)]


def _steps_from(concept: str, ontology: Ontology) -> list[_Step]:
    steps = []
    for item in ontology.relationships.values():
        mapping = item["mapping"]
        if "via" in mapping:
            continue
        if item["source"] == concept:
            steps.append(_Step(
                item["id"], concept, mapping["source"], item["target"], mapping["target"],
                item["type"] == "one_to_many",
            ))
        if item["target"] == concept:
            steps.append(_Step(
                item["id"], concept, mapping["target"], item["source"], mapping["source"],
                item["type"] == "many_to_one",
            ))
    return steps


def _path(start: str, end: str, ontology: Ontology) -> list[_Step]:
    paths = {start: []}
    queue = [start]
    for concept in queue:
        for step in _steps_from(concept, ontology):
            if step.target not in paths:
                paths[step.target] = [*paths[concept], step]
                queue.append(step.target)
    return paths[end]
