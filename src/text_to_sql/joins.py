"""지표 하나를 차원으로 나누고 필터를 걸 때의 조인 계획을 만든다.

fan-out은 지표의 한 행이 조인 상대의 여러 행과 짝지어져 복제되는 일이다. 검증기는 `Rejection`을
거절 사유로 쓰고, 컴파일러는 `JoinPlan`을 SQL로 옮긴다. 처리 규칙은 `ontology/CLAUDE.md`에 있다.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from text_to_sql.ir import DimensionFilter, DimensionRef, Filter, MetricFilter, Op, SegmentFilter, TimeRangeFilter
from text_to_sql.ontology import Ontology

ADDITIVE = frozenset({"SUM", "COUNT"})
VALID_ORDER = SegmentFilter(kind="segment", rule="valid_order")
POSITIVE_OPS = {Op.NE: Op.EQ, Op.NOT_IN: Op.IN}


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


@dataclass
class ExistsFilter:
    """첫 조인의 `left`는 바깥 질의의 테이블이다. 한 행이 `filters`를 모두 만족해야 한다.

    `negated`이면 `NOT EXISTS`로 건다. 이때 `filters`에는 부정을 푼 조건이 들어 있다.
    """

    joins: list[Join] = field(default_factory=list)
    filters: list[Filter] = field(default_factory=list)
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


def plan_joins(
    metric: str,
    dimensions: Iterable[DimensionRef],
    filters: Iterable[Filter],
    ontology: Ontology,
    per: str | None = None,
) -> JoinPlan | Rejection:
    """비율이 아닌 지표 하나의 조인 계획을 만든다. 지표의 `default_filters`도 필터로 넣는다.

    `per`는 지표를 개체마다 집계할 때(`MetricFilter`) 그 개체의 개념이다.
    """
    item = ontology.metrics[metric]
    grain = item["grain"]["concept"]
    grouped = {ref.ref: _dimension_nodes(ref, ontology) for ref in dimensions}
    if per is not None:
        grouped[per] = [_identity_node(per, ontology)]

    fan_outs = {
        name: tuple(dict.fromkeys(
            step.relationship for node in nodes for step in _path(grain, node.concept, ontology) if step.fans_out
        ))
        for name, nodes in grouped.items()
    }
    fan_outs = {name: relationships for name, relationships in fan_outs.items() if relationships}
    if fan_outs and item["aggregation"] in ADDITIVE:
        return Rejection(metric, fan_outs)

    outer = _Joins(Node(grain, item["source"]["table"]), ontology)
    for nodes in grouped.values():
        for node in nodes:
            outer.reach(node)

    row_filters: list[Filter] = []
    exists: dict[str, tuple[_Joins, ExistsFilter]] = {}
    defaults = [SegmentFilter(kind="segment", rule=entry["rule"]) for entry in item["default_filters"]]
    for condition in [*defaults, *filters]:
        nodes = _filter_nodes(condition, ontology)
        inside = {}
        for node in nodes:
            step = outer.next_fan_out(node.concept)
            if step is None:
                outer.reach(node)
            else:
                inside[node] = step
        if not inside:
            row_filters.append(condition)
            continue
        (key,) = {step.relationship for step in inside.values()}
        if key not in exists:
            step = next(iter(inside.values()))
            anchor = outer.reach(Node(step.source, step.source_end["table"]))
            exists[key] = (_Joins(anchor, ontology), ExistsFilter())
        joins, group = exists[key]
        for node in inside:
            joins.reach(node)
        group.joins = joins.joins
        group.filters.append(condition)

    for _, group in exists.values():
        if len(group.filters) == 1 and (positive := _without_negation(group.filters[0])):
            group.filters = [positive]
            group.negated = True

    (order,) = _filter_nodes(VALID_ORDER, ontology)
    to_orders = {step.relationship for step in _path(grain, order.concept, ontology) if step.fans_out}
    for joins, conditions in [(outer, row_filters), *((joins, group.filters) for joins, group in exists.values())]:
        if to_orders & {join.relationship for join in joins.joins} and VALID_ORDER not in conditions:
            joins.reach(order)
            conditions.append(VALID_ORDER)

    return JoinPlan(
        base=outer.base,
        joins=outer.joins,
        row_filters=row_filters,
        exists_filters=[group for _, group in exists.values()],
        distinct_key=_as_tuple(item["grain"]["attribute"]) if fan_outs else None,
    )


class _Joins:
    """`base`에서 필요한 테이블까지 조인을 하나씩 더한다. 이미 조인한 테이블은 다시 쓴다."""

    def __init__(self, base: Node, ontology: Ontology):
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


def _dimension_nodes(ref: DimensionRef, ontology: Ontology) -> list[Node]:
    ids = [ref.id] if ref.elapsed is None else [ref.elapsed.start, ref.elapsed.end]
    return [node for dimension in ids for node in _source_nodes(dimension, ontology)]


def _without_negation(condition: Filter) -> Filter | None:
    match condition:
        case DimensionFilter(op=op) if op in POSITIVE_OPS:
            return condition.model_copy(update={"op": POSITIVE_OPS[op]})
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
            return [_identity_node(condition.per, ontology)]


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
