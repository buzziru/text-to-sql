"""지표나 차원값의 집계 하나를 `SELECT` 하나로 옮긴다."""

import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from functools import partial

import sqlglot
from sqlglot import exp

from text_to_sql.copies import gold_copies
from text_to_sql.ir import (
    Aggregated,
    Dimension,
    DimensionFilter,
    DimensionRef,
    EntityDimension,
    EntityMetric,
    Filter,
    MetricFilter,
    MetricUse,
    OrderScope,
    PairDimension,
    Per,
    SecondOfPair,
    SegmentFilter,
    Subtrahend,
    TimeRangeFilter,
    ValueAggregate,
    ValueDivisor,
    per_concepts,
)
from text_to_sql.joins import (
    ExistsFilter,
    Join,
    JoinPlan,
    Node,
    aggregation_of,
    dimension_node,
    dimension_nodes,
    narrows_pair,
    nearest_column,
    pair_joins,
    per_dimensions,
    per_nodes,
    plan_joins,
    value_dimensions,
)
from text_to_sql.ontology import (
    AttributeRef,
    BaseMetric,
    CategoryDimension,
    MetricSource,
    Ontology,
    RatioMetric,
)
from text_to_sql.periods import time_bounds
from text_to_sql.values import Aggregation, Grain, Op, Params, Scalar

DIALECT = "duckdb"
VALUE = "__value"
HAS_ROWS = "__has_rows"
_SECOND_VALUE = "__second_value"
_PAIR = "pair"
_NO_VALUE = "값 없음"
_ENTITY = "per_entity_value"


def ratio(numerator: exp.Expr, denominator: exp.Expr) -> exp.Expr:
    """나눌 값이 0이면 비운다."""
    return numerator / exp.Nullif(this=denominator, expression=exp.Literal.number(0))


def listed[T](value: T | list[T] | None) -> list[T]:
    if isinstance(value, list):
        return value
    return [] if value is None else [value]


def compare_value(value: exp.Expr, op: Op, operands: Sequence[Scalar]) -> exp.Expr:
    if op is Op.BETWEEN:
        return exp.Between(this=value, low=exp.convert(operands[0]), high=exp.convert(operands[1]))
    compare = {Op.EQ: exp.EQ, Op.NE: exp.NEQ, Op.GT: exp.GT, Op.GTE: exp.GTE, Op.LT: exp.LT, Op.LTE: exp.LTE}[op]
    return compare(this=value, expression=exp.convert(operands[0]))


class _Scope:
    """`SELECT` 하나가 읽는 테이블과 그 별칭. `outer`는 `EXISTS` 바깥의 것이다.

    컬럼은 값이 같은 것 가운데 바탕 테이블에 가장 가까운 것으로 준다. `rows`는 그때까지 준 컬럼에 필요한 조인만
    하므로 다른 식을 모두 만든 뒤에 부른다.
    """

    def __init__(self, base: Node, joins: list[Join], outer: "_Scope | None" = None) -> None:
        self.base = base
        self.joins = joins
        self._outer = outer
        self._prefix = "t" if outer is None else f"{outer._prefix}e"
        self._aliases = {node: f"{self._prefix}{i}" for i, node in enumerate([base, *(join.right for join in joins)])}
        self._read = {base}

    def rows(self) -> exp.Select:
        joined: list[tuple[Join, exp.Expr]] = []
        for join in reversed(self.joins):
            if join.right in self._read or not join.matches_one:
                joined.append((join, self.on(join)))
        query = exp.select().from_(self._source(self.base))
        for join, on in reversed(joined):
            query = query.join(self._source(join.right), on=on, join_type="left")
        return query

    def on(self, join: Join) -> exp.Expr:
        return exp.and_(*(
            self.column(join.left, left).eq(exp.column(right, table=self._aliases[join.right]))
            for left, right in zip(join.left_columns, join.right_columns, strict=True)
        ))

    def column(self, node: Node, column: str) -> exp.Column:
        return self._owner(node).own_column(node, column)

    def own_column(self, node: Node, column: str) -> exp.Column:
        """바깥 질의에 같은 테이블이 있어도 이 질의의 테이블에서 시작해, 값이 같은 가장 가까운 컬럼을 준다."""
        nearest, name = nearest_column(node, column, self.joins, gold_copies())
        if (owner := self._owner(nearest)) is not self:
            return owner.own_column(nearest, name)
        self._read.add(nearest)
        return exp.column(name, table=self._aliases[nearest])

    def condition(self, node: Node, sql: str) -> exp.Expr:
        """테이블 이름 없이 적은 조건의 컬럼을 `node`의 테이블 것으로 읽는다."""
        return sqlglot.parse_one(sql, dialect=DIALECT).transform(
            lambda part: self.column(node, part.name) if isinstance(part, exp.Column) else part
        )

    def unlinked(self, node: Node, ontology: Ontology) -> list[tuple[exp.Expr, str]]:
        """`node`까지 가는 조인 가운데 이어진 행이 없을 때의 이름이 있는 것. 바탕 테이블에 가까운 것부터다."""
        scope = self._owner(node)
        found: list[tuple[exp.Expr, str]] = []
        while node != scope.base:
            join = next(join for join in scope.joins if join.right == node)
            relationship = ontology.relationships[join.relationship] if join.relationship else None
            if relationship and relationship.null_label and relationship.target == node.concept:
                found.append((scope.column(node, join.right_columns[0]).is_(exp.null()), relationship.null_label))
            node = join.left
        return found[::-1]

    def _owner(self, node: Node) -> "_Scope":
        if node in self._aliases or self._outer is None:
            return self
        return self._outer._owner(node)

    def _source(self, node: Node) -> exp.Expr:
        return exp.to_table(node.table).as_(self._aliases[node])


def _plan_of(use: MetricUse, ontology: Ontology) -> JoinPlan:
    plan = plan_joins(use.metric, use.dimensions, use.filters, ontology, use.per, use.params, use.orders)
    if not isinstance(plan, JoinPlan):
        raise ValueError(f"조인 계획을 세우지 못했다: {plan}")
    return plan


def aggregate(
    use: MetricUse, ontology: Ontology, entity_of: "_Scope | None" = None, renamed: dict[str, list[str]] | None = None,
    marks_rows: bool = False,
) -> exp.Select:
    """비율이 아닌 지표나 차원값의 집계 하나를 차원으로 나눠 집계한다. 결과 열은 `use.per`의 식별자, 차원, 값 순서다.

    `entity_of`가 있으면 식별자로 나누지 않고 그 질의의 행이 가리키는 `use.per` 개체 하나의 값을 낸다. `renamed`는
    다른 차원의 자리에 놓을 차원과, 그 자리의 차원에서 쓰는 빈 값의 이름이다. `marks_rows`이면 값 앞에 `HAS_ROWS` 열을
    두어 집계한 원본 행이 있는지 적는다. 개체마다 구한 값을 집계하면 값을 구할 원본 행이 있는 개체가 있는지를 본다.
    """
    pair = next((ref for ref in use.dimensions if isinstance(ref, PairDimension)), use.having_pair)
    on_items = [item for item in use.filters if pair is not None and narrows_pair(item, ontology)]
    use = replace(use, filters=[item for item in use.filters if item not in on_items])
    plan = _plan_of(use, ontology)
    scope = _Scope(plan.base, plan.joins, entity_of)
    identity = _per_keys(use.per, scope, ontology)
    dimensions = [
        _shown(ref, scope, ontology, (renamed or {}).get(ref.ref)).as_(ref.ref, quoted=True) for ref in use.dimensions
    ]
    if entity_of is None:
        ids = [key.as_(name) for key, name in zip(identity, _id_names(use.per, ontology), strict=True)]
        dimensions = [*ids, *dimensions]
    names = [column.alias for column in dimensions]
    aggregation = aggregation_of(use.metric, ontology)
    if isinstance(use.metric, str):
        value = _source_value(ontology.base_metrics(use.metric)[0].source, plan.base, scope)
    elif isinstance(use.metric.of, EntityMetric):
        value = exp.cast(exp.column(VALUE, table=_ENTITY, quoted=True), "double")
    else:
        value, *others = (_value(ref, scope, ontology) for ref in value_dimensions(use.metric, ontology))
        if others:
            together = exp.Tuple(expressions=[value, *others])
            value = exp.Case(ifs=[exp.If(this=exp.not_(value.is_(exp.null())), true=together)])
    at = None if isinstance(use.metric, str) else use.metric.at
    collect = _AGGREGATES[aggregation] if at is None else partial(_percentile, at=at)
    entities = [_entity_values(ref, scope, ontology) for ref in use.dimensions if isinstance(ref, EntityDimension)]
    if not isinstance(use.metric, str) and isinstance(use.metric.of, EntityMetric):
        per = use.metric.per
        entities.append(_joined(_per_entity(use.metric.of, per, ontology), _ENTITY, per, scope, ontology))
    conditions = [_condition(condition, scope, ontology) for condition in plan.row_filters]
    conditions += [_exists(item, scope, ontology) for item in plan.exists_filters]
    if entity_of is not None:
        outer_identity = _per_keys(use.per, entity_of, ontology)
        conditions += [key.eq(outer) for key, outer in zip(identity, outer_identity, strict=True)]
    rows = scope.rows()
    for values, on in entities:
        rows = rows.join(values, on=on, join_type="left")
    if pair is not None:
        values, on = _pairs(pair, on_items, scope, ontology, only_orders=use.having_pair is not None)
        rows = rows.join(values, on=on, join_type="inner")
    rows = rows.where(*conditions)

    keys = [scope.column(plan.base, column) for column in plan.distinct_key or ()]
    if not isinstance(use.metric, str) and len(per_concepts(use.metric.per)) > 1:
        keys = _per_keys(use.metric.per, scope, ontology)
    entity_row: exp.Expr | None = None
    if marks_rows and not isinstance(use.metric, str) and isinstance(use.metric.of, EntityMetric):
        found = HAS_ROWS if use.metric.of.divide else _id_names(use.metric.per, ontology)[0]
        entity_row = exp.column(found, table=_ENTITY, quoted=True)
    if not keys or aggregation is Aggregation.COUNT_DISTINCT:
        marks = [_has_rows(entity_row)] if marks_rows else []
        query = rows.select(*dimensions, *marks, collect(value).as_(use.name, quoted=True))
    else:
        marked = [] if entity_row is None else [entity_row.as_(HAS_ROWS, quoted=True)]
        once = rows.select(*keys, *dimensions, *marked, value.as_(VALUE)).distinct()
        row = None if entity_row is None else exp.column(HAS_ROWS, table="once", quoted=True)
        marks = [_has_rows(row)] if marks_rows else []
        query = exp.select(
            *(exp.column(name, quoted=True) for name in names),
            *marks,
            collect(exp.column(VALUE)).as_(use.name, quoted=True),
        ).from_(once.subquery("once"))
    return query.group_by(*(exp.Literal.number(i + 1) for i in range(len(names))))


def _has_rows(entity_row: exp.Expr | None) -> exp.Expr:
    if entity_row is None:
        return exp.true().as_(HAS_ROWS, quoted=True)
    return (exp.Count(this=entity_row) > exp.Literal.number(0)).as_(HAS_ROWS, quoted=True)


def without_value(value: ValueAggregate | ValueDivisor, use: MetricUse, ontology: Ontology) -> exp.Select:
    """`use`의 조건에 맞는 `value.per` 개체 가운데 `value.of`가 빈 것의 수를 한 행으로 낸다.

    여러 결과 행에 드는 개체도 한 번만 센다.
    """
    plan = _plan_of(use, ontology)
    scope = _Scope(plan.base, plan.joins)
    conditions = [_condition(condition, scope, ontology) for condition in plan.row_filters]
    conditions += [_exists(item, scope, ontology) for item in plan.exists_filters]
    conditions += [_value(ref, scope, ontology).is_(exp.null()) for ref in value_dimensions(value, ontology)[:1]]
    keys: list[exp.Expr] = [scope.column(plan.base, name) for name in _identity(plan.base, ontology)]
    entity = keys[0] if len(keys) == 1 else exp.Tuple(expressions=keys)
    count = _AGGREGATES[Aggregation.COUNT_DISTINCT](entity)
    return scope.rows().where(*conditions).select(count.as_(VALUE, quoted=True))


def _identity(entity: Node, ontology: Ontology) -> tuple[str, ...]:
    return ontology.concepts[entity.concept].identity_columns


def _id_names(per: Per | None, ontology: Ontology) -> list[str]:
    if per is None:
        return []
    count = len(per_dimensions(per, ontology)) or sum(
        len(_identity(entity, ontology)) for entity in per_nodes(per, ontology)
    )
    return [f"id{i}" for i in range(count)]


def _per_keys(per: Per | None, scope: _Scope, ontology: Ontology) -> list[exp.Expr]:
    """행이 어느 `per`에 드는지 정하는 값. 개체면 식별자이고, 차원이면 빈 값의 이름까지 붙인 차원값이다.

    이어진 개체가 없는 행(상품 없는 주문의 카테고리)은 둘 다 빈다.
    """
    if per is None:
        return []
    if refs := per_dimensions(per, ontology):
        return [_linked_value(ref, scope, ontology) for ref in refs]
    return [scope.column(node, column) for node in per_nodes(per, ontology) for column in _identity(node, ontology)]


def _linked_value(ref: DimensionRef, scope: _Scope, ontology: Ontology) -> exp.Expr:
    assert ref.id is not None
    shown = _shown(ref, scope, ontology, None)
    unlinked = [missing for missing, _ in scope.unlinked(dimension_node(ref.id, ontology), ontology)]
    return exp.Case(ifs=[exp.If(this=exp.or_(*unlinked), true=exp.null())], default=shown) if unlinked else shown


def _entity_alias(ref: EntityDimension) -> str:
    return f"per_{ref.name}"


def _joined(
    query: exp.Select, alias: str, per: Per, scope: _Scope, ontology: Ontology
) -> tuple[exp.Expr, exp.Expr]:
    """개체마다 값을 구한 질의와, 그것을 `scope`의 행에 잇는 조건."""
    keys = _per_keys(per, scope, ontology)
    on = exp.and_(*(
        exp.column(name, table=alias, quoted=True).eq(key)
        for name, key in zip(_id_names(per, ontology), keys, strict=True)
    ))
    return query.subquery(exp.to_identifier(alias, quoted=True)), on


def _counts(metric: Aggregated, ontology: Ontology) -> bool:
    """집계할 행이 없으면 0인 개수 지표인지."""
    item = ontology.metrics[metric] if isinstance(metric, str) else None
    return isinstance(item, BaseMetric) and item.aggregation.counts_items


def _per_entity(entity: EntityDimension | EntityMetric | MetricFilter, per: Per, ontology: Ontology) -> exp.Select:
    """개체마다 구한 값. 결과 열은 식별자와 값이다. 뺄 지표나 나눌 지표가 있으면 한쪽에만 있는 개체도 낸다.

    나눌 지표가 있으면 나누어질 지표의 원본 행이 없는 개체에서 비는 `HAS_ROWS` 열을 더한다.
    """
    query = _metric_per_entity(entity.metric, entity.params, entity.orders, entity.filters, per, ontology)
    operand = entity.minus or entity.divide
    if operand is None:
        return query
    filters = entity.filters if operand.filters is None else operand.filters
    other = _metric_per_entity(operand.metric, operand.params, entity.orders, filters, per, ontology)
    sides: list[exp.Expr] = [
        exp.Coalesce(this=exp.column(VALUE, table=table, quoted=True), expressions=[exp.Literal.number(0)])
        if _counts(metric, ontology) else exp.column(VALUE, table=table, quoted=True)
        for table, metric in (("a", entity.metric), ("b", operand.metric))
    ]
    ids = _id_names(per, ontology)
    same = exp.and_(*(exp.column(name, table="a").eq(exp.column(name, table="b")) for name in ids))
    return exp.select(
        *(
            exp.Coalesce(this=exp.column(name, table="a"), expressions=[exp.column(name, table="b")]).as_(name)
            for name in ids
        ),
        _combined(sides[0], sides[1], entity.minus).as_(VALUE, quoted=True),
        *([exp.column(ids[0], table="a").as_(HAS_ROWS, quoted=True)] if entity.divide else []),
    ).from_(query.subquery("a")).join(other.subquery("b"), on=same, join_type="full")


def _combined(value: exp.Expr, other: exp.Expr, minus: Subtrahend | None) -> exp.Expr:
    if minus is None:
        return ratio(value, other)
    return exp.Abs(this=value - other) if minus.absolute else exp.paren(value - other)


def _metric_per_entity(
    metric: str | ValueDivisor, params: Params, orders: OrderScope, filters: list[Filter], per: Per, ontology: Ontology
) -> exp.Select:
    ids = _id_names(per, ontology)

    def values(base: str | ValueDivisor) -> exp.Select:
        return aggregate(MetricUse(VALUE, base, params, orders, [], filters, per), ontology)

    item = ontology.metrics[metric] if isinstance(metric, str) else None
    value: exp.Expr = exp.column(VALUE, table="n", quoted=True)
    if isinstance(item, RatioMetric):
        same = exp.and_(*(exp.column(name, table="n").eq(exp.column(name, table="d")) for name in ids))
        if ontology.base_metrics(item.numerator)[0].aggregation.counts_items:
            value = exp.Coalesce(this=value, expressions=[exp.Literal.number(0)])
        value = ratio(value, exp.column(VALUE, table="d", quoted=True))
        return exp.select(*(exp.column(name, table="d") for name in ids), value.as_(VALUE, quoted=True)).from_(
            values(item.denominator).subquery("d")
        ).join(values(item.numerator).subquery("n"), on=same, join_type="left")
    return values(metric)


def _entity_values(ref: EntityDimension, scope: _Scope, ontology: Ontology) -> tuple[exp.Expr, exp.Expr]:
    """개체마다 차원값을 구한 질의와, 그것을 `scope`의 행에 잇는 조건."""
    ids = _id_names(ref.per, ontology)
    query = _per_entity(ref, ref.per, ontology)
    if ref.is_ranked:
        value = exp.column(VALUE, quoted=True)
        by_value = exp.Ordered(this=value, desc=not ref.smallest_first)
        order = exp.Order(expressions=[by_value, *(exp.column(name) for name in ids)])
        if ref.ntile is not None:
            rank: exp.Expr = exp.Window(this=exp.Ntile(this=exp.Literal.number(ref.ntile)), order=order)
            if ref.labels:
                rank = exp.Case(ifs=named_numbers(rank, ref.labels))
        elif ref.cumulative_share is not None:
            frame = exp.WindowSpec(kind="ROWS", start=exp.var("UNBOUNDED"), start_side="PRECEDING", end="CURRENT ROW")
            added = exp.Window(this=exp.Sum(this=value), order=order, spec=frame)
            share = exp.paren(added * exp.Literal.number(100)) / exp.Window(this=exp.Sum(this=value))
            grades = [
                exp.If(this=share <= exp.convert(edge), true=exp.Literal.string(name))
                for edge, name in zip(ref.cumulative_share, ordered_names(ref), strict=False)
            ]
            rank = exp.Case(ifs=grades, default=exp.Literal.string(ordered_names(ref)[-1]))
        else:
            edges = ref.top_percent if isinstance(ref.top_percent, list) else [ref.top_percent]
            entities = exp.Window(this=exp.Count(this=exp.Star()))
            inside = [
                exp.Window(this=exp.RowNumber(), order=order.copy())
                <= exp.Ceil(this=exp.paren(entities.copy() * exp.convert(edge)) / exp.Literal.number(100))
                for edge in edges
            ]
            tiers = [
                exp.If(this=test, true=exp.Literal.string(name))
                for test, name in zip(inside, ordered_names(ref), strict=False)
            ]
            rank = exp.Case(ifs=tiers, default=exp.Literal.string(ordered_names(ref)[-1])) if tiers else inside[0]
        query = exp.select(*ids, rank.as_(VALUE, quoted=True)).from_(query.subquery("v"))
        for column in (value, *(exp.column(name) for name in ids)):
            query = query.where(exp.not_(column.is_(exp.null())))
    return _joined(query, _entity_alias(ref), ref.per, scope, ontology)


def _pairs(
    ref: PairDimension, filters: list[Filter], scope: _Scope, ontology: Ontology, only_orders: bool
) -> tuple[exp.Expr, exp.Expr]:
    """주문마다 서로 다른 값 둘의 짝을 모은 질의와, 그것을 `scope`의 행에 잇는 조건.

    `filters`는 짝의 양쪽 상품 항목에 건다. `only_orders`이면 짝이 있는 주문을 한 번씩만 낸다.
    """
    (order,) = dimension_nodes(ref, ontology)
    keys = _identity(order, ontology)
    items = _Scope(*pair_joins(ref, filters, ontology))
    ids = [items.column(order, key).as_(key) for key in keys]
    value = _raw(ref.pair, items, ontology)
    alike = [_raw(id_, items, ontology).as_(f"same{i}") for i, id_ in enumerate(ref.same)]
    conditions = [exp.not_(value.is_(exp.null())), *(_condition(item, items, ontology) for item in filters)]
    values = items.rows().select(*ids, *alike, value.as_(VALUE, quoted=True)).where(*conditions).distinct()
    first, second = (exp.column(VALUE, table=name, quoted=True) for name in ("a", "b"))
    shared = [*keys, *(column.alias for column in alike)]
    same = [exp.column(key, table="a").eq(exp.column(key, table="b")) for key in shared]
    query = exp.select(
        *(exp.column(key, table="a") for key in keys),
        first.as_(VALUE, quoted=True),
        second.as_(_SECOND_VALUE, quoted=True),
    ).from_(values.subquery("a")).join(values.copy().subquery("b"), on=exp.and_(*same, first < second))
    if only_orders:
        query.set("expressions", query.expressions[:len(keys)])
    if only_orders or alike:
        query = query.distinct()
    on = exp.and_(*(exp.column(key, table=_PAIR).eq(scope.column(order, key)) for key in keys))
    return query.subquery(_PAIR), on


def _counts_missing_as_zero(ref: EntityDimension | MetricFilter, ontology: Ontology) -> bool:
    """집계할 행이 없는 개체의 값을 0으로 보는지."""
    counted = _counts(ref.metric, ontology) and (ref.minus is None or _counts(ref.minus.metric, ontology))
    return counted and ref.divide is None and not (isinstance(ref, EntityDimension) and ref.is_ranked)


_AGGREGATES = {
    Aggregation.SUM: lambda this: exp.Sum(this=this),
    Aggregation.COUNT: lambda this: exp.Count(this=this),
    Aggregation.COUNT_DISTINCT: lambda this: exp.Count(this=exp.Distinct(expressions=[this])),
    Aggregation.AVG: lambda this: exp.Avg(this=this),
    Aggregation.MEDIAN: lambda this: exp.Median(this=this),
    Aggregation.MIN: lambda this: exp.Min(this=this),
    Aggregation.MAX: lambda this: exp.Max(this=this),
}


def _percentile(value: exp.Expr, at: float) -> exp.Expr:
    """값이 작은 쪽부터 `at`% 위치의 값. 위치가 두 값 사이면 그 사이를 비례로 나눈 값이다."""
    return exp.func("QUANTILE_CONT", exp.cast(value, "double"), exp.convert(at / 100), dialect=DIALECT)


def _source_value(source: MetricSource, base: Node, scope: _Scope) -> exp.Expr:
    columns = [scope.column(base, column) for column in source.columns]
    if source.operation is None:
        return columns[0]
    first, second = columns
    if source.operation == "add":
        return first + second
    if source.operation == "days_between":
        return _date_diff("day", exp.cast(first, "date"), exp.cast(second, "date"))
    return _hours(first, second)


def _hours(start: exp.Expr, end: exp.Expr) -> exp.Expr:
    return _date_diff("second", exp.cast(start, "timestamp"), exp.cast(end, "timestamp")) / exp.Literal.number(3600)


def _date_diff(unit: str, start: exp.Expr, end: exp.Expr) -> exp.Expr:
    return exp.func("DATE_DIFF", exp.Literal.string(unit), start, end, dialect=DIALECT)


def _full_months(start: exp.Expr, end: exp.Expr) -> exp.Expr:
    """`start`에서 달의 차이만큼 옮긴 날이 `end`를 넘으면 마지막 달은 꽉 차지 않았으므로 뺀다."""
    months = _date_diff("month", start, end)
    moved = exp.cast(exp.DateAdd(this=start.copy(), expression=months.copy(), unit=exp.var("MONTH")), "date")
    unfinished = exp.If(this=exp.GT(this=moved, expression=end.copy()), true=exp.Literal.number(1))
    return exp.paren(exp.Sub(this=months, expression=exp.Case(ifs=[unfinished], default=exp.Literal.number(0))))


def _raw(dimension: str, scope: _Scope, ontology: Ontology) -> exp.Expr:
    source = ontology.dimensions[dimension].source
    if isinstance(source, AttributeRef):
        column = ontology.concepts[source.concept].attribute(source.attribute).source.column
        return scope.column(dimension_node(dimension, ontology), column)
    return _verdict(source.rule, {}, scope, ontology)


def grouped_time(value: exp.Expr, grain: Grain) -> exp.Expr:
    """시각을 `grain`으로 묶는 값. 단위의 시작으로 자른 날짜이거나 날짜에서 뽑은 번호다."""
    if grain is Grain.DAY_OF_WEEK:
        return exp.DayOfWeekIso(this=value)
    if grain is Grain.HOUR:
        return exp.Hour(this=value)
    return exp.cast(exp.func("DATE_TRUNC", exp.Literal.string(grain.value), value, dialect=DIALECT), "date")


def _verdict(rule_id: str, params: Params, scope: _Scope, ontology: Ontology) -> exp.Expr:
    """규칙의 판정. 먼저 걸러 둘 규칙에 들지 않는 행은 판정하지 않는다(NULL)."""
    conditions = [
        scope.condition(Node(rule.scope.concept, rule.scope.table), _filled(rule.condition, params, ontology))
        for rule in ontology.rule_chain(rule_id)
    ]
    verdict, *before = conditions
    return exp.Case(ifs=[exp.If(this=exp.and_(*before), true=verdict)]) if before else verdict


def _filled(condition: str, params: Params, ontology: Ontology) -> str:
    def literal(match: re.Match[str]) -> str:
        name = match.group(1)
        return str(params[name]) if name in params else f"DATE '{ontology.reference_dates[name].value}'"

    return re.sub(r"\{(\w+)\}", literal, condition)


def _value(ref: Dimension, scope: _Scope, ontology: Ontology) -> exp.Expr:
    """라벨과 빈 값 이름을 붙이기 전의 차원값."""
    if isinstance(ref, EntityDimension):
        value = exp.column(VALUE, table=_entity_alias(ref), quoted=True)
        if _counts_missing_as_zero(ref, ontology):
            count = exp.Coalesce(this=value, expressions=[exp.Literal.number(0)])
            absent = [missing for missing, _ in _unlinked_entities(ref, scope, ontology)]
            return exp.Case(ifs=[exp.If(this=exp.not_(exp.or_(*absent)), true=count)]) if absent else count
        return value
    if isinstance(ref, PairDimension):
        return exp.column(_SECOND_VALUE if isinstance(ref, SecondOfPair) else VALUE, table=_PAIR, quoted=True)
    if ref.elapsed is not None:
        times = [_raw(id_, scope, ontology) for id_ in (ref.elapsed.start, ref.elapsed.end)]
        if ref.elapsed.unit == "hour":
            return _hours(*times)
        start, end = (exp.cast(time, "date") for time in times)
        if ref.elapsed.unit == "month":
            return _date_diff("month", start, end)
        if ref.elapsed.unit == "full_month":
            return _full_months(start, end)
        days = _date_diff("day", start, end)
        return exp.IntDiv(this=days, expression=exp.Literal.number(7)) if ref.elapsed.unit == "week" else days
    if ref.id is None:
        raise ValueError("id와 elapsed가 모두 없다")
    value = _raw(ref.id, scope, ontology)
    if ref.grain is None:
        return value
    return grouped_time(value, ref.grain)


def _unlinked_entities(ref: EntityDimension, scope: _Scope, ontology: Ontology) -> list[tuple[exp.Expr, str]]:
    """행에 이어진 `per` 개체가 없는 까닭마다 그 판정과 이름."""
    found = (state for node in per_nodes(ref.per, ontology) for state in scope.unlinked(node, ontology))
    return list(dict.fromkeys(found))


def is_text(ref: Dimension, ontology: Ontology) -> bool:
    """결과 열이 문자열인지 본다. 날짜와 수치는 타입을 지키려고 빈 값을 NULL로 둔다."""
    if isinstance(ref, PairDimension) or ordered_names(ref):
        return True
    return isinstance(ref, DimensionRef) and ref.id is not None and isinstance(
        ontology.dimensions[ref.id], CategoryDimension
    )


def empty_names(use: MetricUse, ontology: Ontology) -> dict[str, list[str]]:
    """차원 열마다 빈 값을 부를 수 있는 이름. 차원의 것이 먼저이고 조인한 관계의 것이 뒤다."""
    plan = _plan_of(use, ontology)
    scope = _Scope(plan.base, plan.joins)
    return {ref.ref: [label for _, label in reversed(_empty_states(ref, scope, ontology))] for ref in use.dimensions}


def bin_labels(bins: list[float]) -> list[str]:
    """구간의 이름. 경계마다 그 아래 구간이 하나씩 있고, 마지막 경계 이상이 한 구간이다."""
    edges = [f"{edge:g}" for edge in bins]
    between = [f"{low} 이상 {high} 미만" for low, high in zip(edges[:-1], edges[1:], strict=True)]
    return [f"{edges[0]} 미만", *between, f"{edges[-1]} 이상"]


def ordered_names(ref: Dimension) -> Sequence[str]:
    """글자순이 아니라 정해진 순서로 놓는 차원값의 이름. 구간과 요일이 여기에 든다."""
    if isinstance(ref, PairDimension):
        return ()
    if ref.bins:
        return ref.labels or bin_labels(ref.bins)
    if isinstance(ref, EntityDimension) and ref.grades:
        return ref.grades
    return ref.grain.number_names if isinstance(ref, DimensionRef) and ref.grain is not None else ()


def named_numbers(value: exp.Expr, names: Sequence[str]) -> list[exp.If]:
    """1부터 센 번호를 이름으로 바꾸는 `CASE`의 갈래."""
    return [
        exp.If(this=value.eq(exp.Literal.number(i)), true=exp.Literal.string(name)) for i, name in enumerate(names, 1)
    ]


def _empty_states(ref: Dimension, scope: _Scope, ontology: Ontology) -> list[tuple[exp.Expr, str]]:
    """차원값이 비는 까닭마다 그 판정과 이름. 한 행은 하나에만 들고, 판정은 NULL을 내지 않는다."""
    if isinstance(ref, EntityDimension):
        unlinked = _unlinked_entities(ref, scope, ontology)
        own = None if _counts_missing_as_zero(ref, ontology) else _NO_VALUE
    elif isinstance(ref, PairDimension) or ref.id is None:
        return []
    else:
        unlinked = scope.unlinked(dimension_node(ref.id, ontology), ontology)
        own = ontology.dimensions[ref.id].null_label
    if own is None:
        return unlinked
    linked = [exp.not_(missing) for missing, _ in unlinked]
    return [*unlinked, (exp.and_(_value(ref, scope, ontology).is_(exp.null()), *linked), own)]


def _shown(ref: Dimension, scope: _Scope, ontology: Ontology, renamed: list[str] | None) -> exp.Expr:
    """결과에 보이는 차원값. 참·거짓은 라벨로, 빈 값은 그 이름으로 바꾼다. `renamed`가 있으면 거기 있는 이름만 쓴다."""
    value = _value(ref, scope, ontology)
    ifs: list[exp.If] = []
    if not isinstance(ref, PairDimension) and ref.bins:
        labels = [exp.Literal.string(label) for label in ordered_names(ref)]
        below = zip(ref.bins, labels[:-1], strict=True)
        ifs = [exp.If(this=value < exp.convert(edge), true=label) for edge, label in below]
        ifs.append(exp.If(this=value >= exp.convert(ref.bins[-1]), true=labels[-1]))
    elif not (isinstance(ref, EntityDimension) and ref.grades):
        ifs = named_numbers(value, ordered_names(ref))
    dimension = ontology.dimensions[ref.id] if isinstance(ref, DimensionRef) and ref.id is not None else None
    if isinstance(dimension, CategoryDimension) and dimension.labels:
        ifs = [
            exp.If(this=value, true=exp.Literal.string(dimension.labels[True])),
            exp.If(this=exp.not_(value), true=exp.Literal.string(dimension.labels[False])),
        ]
    default = None if ifs else value
    if is_text(ref, ontology):
        states = _empty_states(ref, scope, ontology)
        if renamed is not None:
            states = [(empty, label if label in renamed else next(iter(renamed), None)) for empty, label in states]
        ifs = [*(exp.If(this=empty, true=exp.convert(label)) for empty, label in states), *ifs]
    return exp.Case(ifs=ifs, default=default) if ifs else value


def _condition(condition: Filter, scope: _Scope, ontology: Ontology, lenient: bool = False) -> exp.Expr:
    """`lenient`이면 판정이 NULL인 행도 만족한 것으로 본다(`NOT EXISTS` 안)."""
    if isinstance(condition, SegmentFilter):
        test = _verdict(condition.rule, condition.params, scope, ontology)
        test = exp.not_(test) if condition.negate else test
    elif isinstance(condition, TimeRangeFilter):
        test = _time_range(condition, scope, ontology)
    elif isinstance(condition, DimensionFilter):
        test = _dimension_condition(condition, scope, ontology)
    else:
        test = compare_value(_entity_value(condition, scope, ontology), condition.op, listed(condition.value))
    return exp.not_(exp.paren(test).is_(exp.false())) if lenient else test


def _time_range(condition: TimeRangeFilter, scope: _Scope, ontology: Ontology) -> exp.Expr:
    value = _raw(condition.dimension, scope, ontology)
    start, end = time_bounds(condition, ontology)
    return exp.and_(*([value >= _date(start)] if start else []), *([value < _date(end)] if end else []))


def days_meeting(filters: list[Filter], dimension: str, ontology: Ontology) -> tuple[exp.Select, exp.Expr]:
    """시간 차원에 걸린 조건을 모두 만족하는 날을 내는 질의와 그 날짜 열. 시작과 끝이 있는 범위가 있어야 한다."""
    bounds = [
        time_bounds(item, ontology) for item in filters
        if isinstance(item, TimeRangeFilter) and item.dimension == dimension
    ]
    first = max(start for start, _ in bounds if start is not None)
    last = min(end for _, end in bounds if end is not None) - timedelta(days=1)
    return days_between(exp.select(_date(first).as_("first"), _date(last).as_("last")), filters, dimension, ontology)


def days_between(
    bounds: exp.Select, filters: list[Filter], dimension: str, ontology: Ontology
) -> tuple[exp.Select, exp.Expr]:
    """`bounds`의 `first`부터 `last`까지 가운데 시간 차원에 걸린 조건을 모두 만족하는 날을 내는 질의와 그 날짜 열."""
    conditions = [
        item for item in filters
        if (isinstance(item, TimeRangeFilter) and item.dimension == dimension)
        or (isinstance(item, DimensionFilter) and item.dimension.id == dimension)
    ]
    scope = _Scope(dimension_node(dimension, ontology), [])
    day = _raw(dimension, scope, ontology)
    assert isinstance(day, exp.Column)
    step = exp.Interval(this=exp.Literal.string("1"), unit=exp.var("DAY"))
    every = exp.select(
        exp.Explode(this=exp.GenerateSeries(start=exp.column("first"), end=exp.column("last"), step=step)).as_(day.name)
    ).from_(bounds.subquery("bounds"))
    query = exp.select().from_(every.subquery(day.table))
    for condition in conditions:
        if (met := _met_within_a_day(condition)) is not None:
            query = query.where(_condition(met, scope, ontology))
    return query, day


def _met_within_a_day(condition: TimeRangeFilter | DimensionFilter) -> TimeRangeFilter | DimensionFilter | None:
    """시각에 건 조건을, 만족하는 시각이 있는 날을 고르는 조건으로 바꾼다. 모든 날에 그런 시각이 있으면 None이다."""
    if isinstance(condition, TimeRangeFilter) or condition.value is None:
        return condition
    if condition.dimension.grain is Grain.HOUR:
        return None
    if condition.op in (Op.LT, Op.LTE):
        return condition
    moments = [str(value) for value in listed(condition.value)]
    values = [moment[:len("YYYY-MM-DD")] for moment in moments]
    if condition.dimension.grain is not None or values == moments:
        return condition
    if condition.op.is_negative:
        return None
    if condition.op is Op.BETWEEN:
        return condition.model_copy(update={"value": [values[0], moments[1]]})
    op = Op.GTE if condition.op is Op.GT else condition.op
    return condition.model_copy(update={"op": op, "value": values if isinstance(condition.value, list) else values[0]})


def _date(day: date) -> exp.Expr:
    return exp.cast(exp.Literal.string(day.isoformat()), "date")


def _dimension_condition(condition: DimensionFilter, scope: _Scope, ontology: Ontology) -> exp.Expr:
    value, op = _value(condition.dimension, scope, ontology), condition.op
    if op is Op.IS_NULL:
        return value.is_(exp.null())
    if op is Op.IS_NOT_NULL:
        return exp.not_(value.is_(exp.null()))
    if not op.is_matching:
        return compare_value(value, op, listed(condition.value))
    test = _matches(condition.dimension, listed(condition.value), scope, ontology)
    return exp.not_(exp.paren(test)) if op.is_negative else test


def _matches(ref: DimensionRef, wanted: list[Scalar], scope: _Scope, ontology: Ontology) -> exp.Expr:
    """차원값이나 빈 값의 이름이 `wanted`에 있는지. 빈 값의 이름이 없는 차원만 값이 비면 NULL을 낸다."""
    names = ontology.null_labels(ref.id) if ref.id is not None else set()
    tests = [empty for empty, label in _empty_states(ref, scope, ontology) if label in wanted]
    if given := [exp.convert(item) for item in wanted if item not in names]:
        value = _value(ref, scope, ontology)
        same = value.isin(*given)
        tests.append(exp.and_(exp.not_(value.is_(exp.null())), same) if names else same)
    return exp.or_(*tests) if tests else exp.false()


def _exists(item: ExistsFilter, outer: _Scope, ontology: Ontology, lenient: bool = False) -> exp.Expr:
    first, *rest = item.joins
    scope = _Scope(first.right, rest, outer)
    lenient = lenient or item.negated
    conditions = [_condition(condition, scope, ontology, lenient) for condition in item.filters]
    conditions += [_exists(nested, scope, ontology, lenient) for nested in item.exists_filters]
    query = scope.rows().select("1").where(scope.on(first), *conditions)
    test: exp.Expr = exp.Exists(this=query)
    if _accepts_unlinked(item, ontology):
        linked = scope.rows().select("1").where(scope.on(first))
        test = exp.or_(test, exp.not_(exp.Exists(this=linked)))
    return exp.not_(test) if item.negated else test


def _accepts_unlinked(item: ExistsFilter, ontology: Ontology) -> bool:
    """이어진 행이 하나도 없는 것도 조건에 맞는지 본다. 그때의 차원값인 관계의 `null_label`을 모든 조건이 받을 때다."""
    first = item.joins[0]
    relationship = ontology.relationships[first.relationship] if first.relationship else None
    if relationship is None or relationship.null_label is None or relationship.target != first.right.concept:
        return False
    return not item.exists_filters and all(
        isinstance(condition, DimensionFilter)
        and condition.dimension.id is not None
        and condition.op.is_matching
        and (relationship.null_label in listed(condition.value)) != condition.op.is_negative
        for condition in item.filters
    )


def _value_of_group(condition: MetricFilter, scope: _Scope, ontology: Ontology) -> exp.Expr:
    """`scope`의 행이 든 차원값에서 집계한 지표값. 이어진 개체가 없는 행은 빈다."""
    keys = _per_keys(condition.per, scope, ontology)
    groups = _per_entity(condition, condition.per, ontology).subquery("v")
    ids = _id_names(condition.per, ontology)
    same = [exp.column(name, table="v").eq(key) for name, key in zip(ids, keys, strict=True)]
    value: exp.Expr = exp.select(exp.column(VALUE, table="v", quoted=True)).from_(groups).where(*same).subquery()
    if not _counts_missing_as_zero(condition, ontology):
        return value
    linked = exp.and_(*(exp.not_(key.is_(exp.null())) for key in keys))
    return exp.Case(ifs=[exp.If(this=linked, true=exp.Coalesce(this=value, expressions=[exp.Literal.number(0)]))])


def _entity_value(condition: MetricFilter, scope: _Scope, ontology: Ontology) -> exp.Expr:
    """`scope`의 행이 가리키는 개체에서 집계한 지표값. 집계할 행이 없으면 개수는 0이고 그 밖에는 빈다."""
    if per_dimensions(condition.per, ontology):
        return _value_of_group(condition, scope, ontology)

    def value(metric: str, params: Params, filters: list[Filter]) -> exp.Expr:
        item = ontology.metrics[metric]
        if isinstance(item, RatioMetric):
            return ratio(value(item.numerator, params, filters), value(item.denominator, params, filters))
        use = MetricUse(VALUE, metric, params, condition.orders, [], filters, condition.per)
        return aggregate(use, ontology, scope).subquery()

    result = value(condition.metric, condition.params, condition.filters)
    operand = condition.minus or condition.divide
    if operand is None:
        return result
    filters = condition.filters if operand.filters is None else operand.filters
    return _combined(result, value(operand.metric, operand.params, filters), condition.minus)
