"""`validate`를 통과한 IR을 SQL로 옮긴다. 옮기는 규칙은 `ontology/CLAUDE.md`에 있다."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date

import sqlglot
from sqlglot import exp

from text_to_sql.ir import (
    IR,
    ColumnHaving,
    Dimension,
    DimensionFilter,
    DimensionRef,
    Divide,
    Filter,
    Having,
    MetricFilter,
    MetricUse,
    SegmentFilter,
    TimeRangeFilter,
    ValueAggregate,
    per_concepts,
)
from text_to_sql.joins import ExistsFilter, Join, JoinPlan, Node, plan_joins
from text_to_sql.ontology import AttributeRef, CategoryDimension, MetricSource, Ontology, RatioMetric
from text_to_sql.values import Aggregation, Op, Params, Scalar

_DIALECT = "duckdb"
_AS_OF_DATE = "as_of_date"
_VALUE = "__value"


class NotCompiledYet(Exception):
    """아직 SQL로 옮기지 못하는 IR."""


@dataclass(frozen=True)
class Compiled:
    """`columns`는 결과 열의 이름이고 앞의 `dimensions`개가 차원이다.

    `null_labels`는 빈 값이 NULL로 남는 날짜·수치 차원 열과, 그 값을 보일 때 쓸 이름이다.
    """

    query: exp.Select
    columns: list[str]
    dimensions: int
    null_labels: dict[str, str]

    def sql(self, dialect: str = _DIALECT) -> str:
        return self.query.sql(dialect=dialect, pretty=True)


def compile_ir(ir: IR, ontology: Ontology) -> Compiled:
    if ir.totals:
        raise NotCompiledYet("totals")
    names = [ref.ref for ref in with_grouped(ir.dimensions, ontology)]
    aggregates: list[MetricUse] = []

    def value(use: MetricUse) -> exp.Expr:
        item = ontology.metrics[use.metric] if isinstance(use.metric, str) else None
        if isinstance(item, RatioMetric):
            return _ratio(value(replace(use, metric=item.numerator)), value(replace(use, metric=item.denominator)))
        column = _output(_VALUE, f"a{len(aggregates)}")
        aggregates.append(replace(use, name=_VALUE, dimensions=with_grouped(use.dimensions, ontology)))
        fills = _aggregation(use, ontology).adds_up
        return exp.Coalesce(this=column, expressions=[exp.Literal.number(0)]) if fills else column

    metrics: dict[str, exp.Expr] = {}
    for metric in ir.metrics:
        if metric.split_by or metric.each:
            raise NotCompiledYet("split_by, each")
        result = value(ir.measure_use(metric.ref, metric if isinstance(metric, ValueAggregate) else metric.id, metric))
        for calc in metric.calc:
            if not isinstance(calc, Divide) or calc.split_by or calc.each:
                raise NotCompiledYet("calc")
            result = _ratio(result, value(ir.measure_use(calc.metric, calc.metric, calc)))
        metrics[metric.ref] = result
    tests: list[exp.Expr] = []
    for having in ir.having:
        if isinstance(having, Having):
            use = MetricUse(having.metric, having.metric, having.params, having.orders, ir.dimensions, ir.filters)
            tests.append(_compare(value(use), having.op, _listed(having.value)))
        elif isinstance(having, ColumnHaving):
            tests.append(_compare(metrics[having.column], having.op, _listed(having.value)))
        else:
            raise NotCompiledYet("결과 행의 차원 조건")

    if len(aggregates) == 1 and not tests and not ir.metrics[0].calc:
        query = _aggregate(replace(aggregates[0], name=ir.metrics[0].ref), ontology)
    else:
        query = _combined(aggregates, metrics, tests, names, ontology)
    binned = {ref.ref: ref.bins for ref in ir.dimensions if isinstance(ref, DimensionRef) and ref.bins}
    ordered = [
        exp.Ordered(this=_sort_key(order.by, binned.get(order.by)), desc=order.direction == "desc")
        for order in ir.order_by
    ]
    if binned.keys() & {order.by for order in ir.order_by} or (ir.limit and ir.limit.per):
        query = exp.select("*").from_(query.subquery("result"))
    if ir.limit and ir.limit.per:
        per = [ref for ref in ir.dimensions if ref.ref in ir.limit.per]
        groups = [ref.ref for ref in with_grouped(per, ontology)]
        rank = exp.Window(
            this=exp.RowNumber(),
            partition_by=[_output(name) for name in groups],
            order=exp.Order(expressions=ordered),
        )
        query = query.qualify(rank <= exp.Literal.number(ir.limit.n))
        ordered = [*(exp.Ordered(this=_output(name)) for name in groups), *ordered]
    elif ir.limit:
        query = query.limit(ir.limit.n)
    if ordered:
        query = query.order_by(*ordered)
    return Compiled(query, [*names, *metrics], len(names), _null_labels(aggregates, ontology))


def _output(name: str, table: str | None = None) -> exp.Column:
    return exp.column(name, table=table, quoted=True)


def _sort_key(name: str, bins: list[float] | None) -> exp.Expr:
    """구간 차원은 이름의 글자순이 아니라 구간의 순서로 정렬한다."""
    if bins is None:
        return _output(name)
    ranks = enumerate(bin_labels(bins))
    ifs = [exp.If(this=exp.Literal.string(label), true=exp.Literal.number(i)) for i, label in ranks]
    return exp.Case(this=_output(name), ifs=ifs)


def _ratio(numerator: exp.Expr, denominator: exp.Expr) -> exp.Expr:
    """나눌 값이 0이면 비운다."""
    return numerator / exp.Nullif(this=denominator, expression=exp.Literal.number(0))


def _listed[T](value: T | list[T] | None) -> list[T]:
    if isinstance(value, list):
        return value
    return [] if value is None else [value]


def _compare(value: exp.Expr, op: Op, operands: Sequence[Scalar]) -> exp.Expr:
    if op is Op.BETWEEN:
        return exp.Between(this=value, low=exp.convert(operands[0]), high=exp.convert(operands[1]))
    compare = {Op.EQ: exp.EQ, Op.NE: exp.NEQ, Op.GT: exp.GT, Op.GTE: exp.GTE, Op.LT: exp.LT, Op.LTE: exp.LTE}[op]
    return compare(this=value, expression=exp.convert(operands[0]))


def _combined(
    aggregates: list[MetricUse], metrics: dict[str, exp.Expr], tests: list[exp.Expr], names: list[str],
    ontology: Ontology,
) -> exp.Select:
    """집계마다 CTE `a0`, `a1`, …을 만들고 차원값으로 결합한다. 한쪽에만 있는 차원값도 남긴다."""
    aliases = [f"a{i}" for i in range(len(aggregates))]
    columns = [value.as_(name, quoted=True) for name, value in metrics.items()]
    if names:
        keys = [exp.select(*(_output(name) for name in names)).from_(alias) for alias in aliases]
        every = keys[0]
        for other in keys[1:]:
            every = exp.union(every, other, distinct=True)
        query = exp.select(*(_output(name, "keys") for name in names), *columns).from_("keys")
        for alias in aliases:
            same = exp.and_(*(exp.NullSafeEQ(this=_output(n, "keys"), expression=_output(n, alias)) for n in names))
            query = query.join(alias, on=same, join_type="left")
    else:
        every = None
        query = exp.select(*columns).from_(aliases[0])
        for alias in aliases[1:]:
            query = query.join(alias, join_type="cross")
    for test in tests:
        query = query.where(test)
    for alias, use in zip(aliases, aggregates, strict=True):
        query = query.with_(alias, as_=_aggregate(use, ontology))
    return query if every is None else query.with_("keys", as_=every)


def _aggregation(use: MetricUse, ontology: Ontology) -> Aggregation:
    if isinstance(use.metric, ValueAggregate):
        return Aggregation(use.metric.aggregate.upper())
    return ontology.base_metrics(use.metric)[0].aggregation


def with_grouped(dimensions: list[Dimension], ontology: Ontology) -> list[Dimension]:
    """차원마다 `group_with`의 차원을 바로 뒤에 붙인다."""
    found: list[Dimension] = []
    for ref in dimensions:
        found.append(ref)
        if isinstance(ref, DimensionRef) and ref.id is not None:
            taken = {other.ref for other in [*dimensions, *found]}
            found += [DimensionRef(id=id_) for id_ in ontology.dimensions[ref.id].group_with if id_ not in taken]
    return found


class _Scope:
    """`SELECT` 하나가 읽는 테이블과 그 별칭. `outer`는 `EXISTS` 바깥의 것이다."""

    def __init__(self, base: Node, joins: list[Join], outer: "_Scope | None" = None) -> None:
        self.base = base
        self.joins = joins
        self._outer = outer
        self._prefix = "t" if outer is None else f"{outer._prefix}e"
        self._aliases = {node: f"{self._prefix}{i}" for i, node in enumerate([base, *(join.right for join in joins)])}

    def rows(self) -> exp.Select:
        query = exp.select().from_(self._source(self.base))
        for join in self.joins:
            query = query.join(self._source(join.right), on=self.on(join), join_type="left")
        return query

    def on(self, join: Join) -> exp.Expr:
        return exp.and_(*(
            self.column(join.left, left).eq(self.column(join.right, right))
            for left, right in zip(join.left_columns, join.right_columns, strict=True)
        ))

    def column(self, node: Node, column: str) -> exp.Column:
        return exp.column(column, table=self._owner(node)._aliases[node])

    def own_column(self, node: Node, column: str) -> exp.Column:
        """바깥 질의에 같은 테이블이 있어도 이 질의의 것을 준다."""
        return exp.column(column, table=self._aliases[node])

    def condition(self, node: Node, sql: str) -> exp.Expr:
        """테이블 이름 없이 적은 조건의 컬럼을 `node`의 테이블 것으로 읽는다."""
        tree = sqlglot.parse_one(sql, dialect=_DIALECT)
        for column in tree.find_all(exp.Column):
            column.set("table", exp.to_identifier(self._owner(node)._aliases[node]))
        return tree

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


def _plan(use: MetricUse, ontology: Ontology) -> JoinPlan:
    plan = plan_joins(use.metric, use.dimensions, use.filters, ontology, use.per, use.params, use.orders)
    if not isinstance(plan, JoinPlan):
        raise ValueError(f"조인 계획을 세우지 못했다: {plan}")
    return plan


def _aggregate(use: MetricUse, ontology: Ontology, entity_of: "_Scope | None" = None) -> exp.Select:
    """비율이 아닌 지표나 차원값의 집계 하나를 차원으로 나눠 집계한다. 결과 열은 차원, 값 순서다.

    `entity_of`가 있으면 그 질의의 행이 가리키는 `use.per` 개체 하나의 값을 낸다.
    """
    plan = _plan(use, ontology)
    scope = _Scope(plan.base, plan.joins, entity_of)
    names = [ref.ref for ref in use.dimensions]
    dimensions = [_shown(ref, scope, ontology).as_(ref.ref, quoted=True) for ref in use.dimensions]
    aggregation = _aggregation(use, ontology)
    if isinstance(use.metric, ValueAggregate):
        value = _value(use.metric.of, scope, ontology)
    else:
        value = _source_value(ontology.base_metrics(use.metric)[0].source, plan.base, scope)
    aggregate = _AGGREGATES[aggregation]
    rows = scope.rows()
    for condition in plan.row_filters:
        rows = rows.where(_condition(condition, scope, ontology))
    for item in plan.exists_filters:
        rows = rows.where(_exists(item, scope, ontology))
    if entity_of is not None and use.per is not None:
        for concept in per_concepts(use.per):
            entity = Node(concept, ontology.concepts[concept].identity_table)
            for column in ontology.concepts[concept].identity_columns:
                rows = rows.where(scope.own_column(entity, column).eq(entity_of.column(entity, column)))

    if plan.distinct_key is None or aggregation is Aggregation.COUNT_DISTINCT:
        query = rows.select(*dimensions, aggregate(value).as_(use.name, quoted=True))
    else:
        keys = [scope.column(plan.base, column) for column in plan.distinct_key]
        once = rows.select(*keys, *dimensions, value.as_(_VALUE)).distinct()
        query = exp.select(
            *(exp.column(name, quoted=True) for name in names),
            aggregate(exp.column(_VALUE)).as_(use.name, quoted=True),
        ).from_(once.subquery("once"))
    return query.group_by(*(exp.Literal.number(i + 1) for i in range(len(names))))


_AGGREGATES = {
    Aggregation.SUM: lambda this: exp.Sum(this=this),
    Aggregation.COUNT: lambda this: exp.Count(this=this),
    Aggregation.COUNT_DISTINCT: lambda this: exp.Count(this=exp.Distinct(expressions=[this])),
    Aggregation.AVG: lambda this: exp.Avg(this=this),
    Aggregation.MEDIAN: lambda this: exp.Median(this=this),
    Aggregation.MIN: lambda this: exp.Min(this=this),
    Aggregation.MAX: lambda this: exp.Max(this=this),
}


def _source_value(source: MetricSource, base: Node, scope: _Scope) -> exp.Expr:
    columns = [scope.column(base, column) for column in source.columns]
    if source.operation is None:
        return columns[0]
    first, second = columns
    if source.operation == "add":
        return first + second
    if source.operation == "days_between":
        return _date_diff("day", exp.cast(first, "date"), exp.cast(second, "date"))
    return _date_diff("second", exp.cast(first, "timestamp"), exp.cast(second, "timestamp")) / exp.Literal.number(3600)


def _date_diff(unit: str, start: exp.Expr, end: exp.Expr) -> exp.Expr:
    return exp.func("DATE_DIFF", exp.Literal.string(unit), start, end, dialect=_DIALECT)


def _dimension_node(dimension: str, ontology: Ontology) -> Node:
    source = ontology.dimensions[dimension].source
    if isinstance(source, AttributeRef):
        return Node(source.concept, ontology.concepts[source.concept].attribute(source.attribute).source.table)
    rule = ontology.rules[source.rule]
    return Node(rule.scope.concept, rule.scope.table)


def _raw(dimension: str, scope: _Scope, ontology: Ontology) -> exp.Expr:
    source = ontology.dimensions[dimension].source
    if isinstance(source, AttributeRef):
        column = ontology.concepts[source.concept].attribute(source.attribute).source.column
        return scope.column(_dimension_node(dimension, ontology), column)
    return _verdict(source.rule, {}, scope, ontology)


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
    if not isinstance(ref, DimensionRef):
        raise NotCompiledYet("개체별 집계 차원")
    if ref.elapsed is not None:
        start, end = (exp.cast(_raw(id_, scope, ontology), "date") for id_ in (ref.elapsed.start, ref.elapsed.end))
        if ref.elapsed.unit == "month":
            return _date_diff("month", start, end)
        days = _date_diff("day", start, end)
        return exp.IntDiv(this=days, expression=exp.Literal.number(7)) if ref.elapsed.unit == "week" else days
    if ref.id is None:
        raise ValueError("id와 elapsed가 모두 없다")
    value = _raw(ref.id, scope, ontology)
    if ref.grain is None:
        return value
    if ref.grain.is_extracted:
        raise NotCompiledYet("날짜에서 뽑은 grain")
    truncated = exp.func("DATE_TRUNC", exp.Literal.string(ref.grain.value), value, dialect=_DIALECT)
    return exp.cast(truncated, "date")


def _named_in_sql(ref: DimensionRef, ontology: Ontology) -> bool:
    """빈 값의 이름을 SQL에서 값으로 넣는 차원인지 본다. 날짜와 수치는 타입을 지키려고 NULL로 둔다."""
    return bool(ref.bins) or (ref.id is not None and isinstance(ontology.dimensions[ref.id], CategoryDimension))


def _null_labels(aggregates: list[MetricUse], ontology: Ontology) -> dict[str, str]:
    """결과에서 NULL로 남는 차원 열과, 그 빈 값을 보일 때 쓸 이름. 차원의 이름이 없으면 조인한 관계의 이름을 쓴다."""
    found: dict[str, str] = {}
    for use in aggregates:
        plan = _plan(use, ontology)
        scope = _Scope(plan.base, plan.joins)
        for ref in use.dimensions:
            if not isinstance(ref, DimensionRef) or ref.id is None or _named_in_sql(ref, ontology):
                continue
            own = ontology.dimensions[ref.id].null_label
            unlinked = [label for _, label in scope.unlinked(_dimension_node(ref.id, ontology), ontology)]
            for label in [own] if own else unlinked:
                found.setdefault(ref.ref, label)
    return found


def bin_labels(bins: list[float]) -> list[str]:
    """구간의 이름. 경계마다 그 아래 구간이 하나씩 있고, 마지막 경계 이상이 한 구간이다."""
    edges = [f"{edge:g}" for edge in bins]
    between = [f"{low} 이상 {high} 미만" for low, high in zip(edges[:-1], edges[1:], strict=True)]
    return [f"{edges[0]} 미만", *between, f"{edges[-1]} 이상"]


def _empty_states(ref: DimensionRef, scope: _Scope, ontology: Ontology) -> list[tuple[exp.Expr, str]]:
    """차원값이 비는 까닭마다 그 판정과 이름. 한 행은 하나에만 들고, 판정은 NULL을 내지 않는다."""
    if ref.id is None:
        return []
    unlinked = scope.unlinked(_dimension_node(ref.id, ontology), ontology)
    own = ontology.dimensions[ref.id].null_label
    if own is None:
        return unlinked
    linked = [exp.not_(missing) for missing, _ in unlinked]
    return [*unlinked, (exp.and_(_value(ref, scope, ontology).is_(exp.null()), *linked), own)]


def _shown(ref: Dimension, scope: _Scope, ontology: Ontology) -> exp.Expr:
    """결과에 보이는 차원값. 참·거짓은 라벨로, 빈 값은 `null_label`로 바꾼다."""
    value = _value(ref, scope, ontology)
    if not isinstance(ref, DimensionRef):
        return value
    ifs: list[exp.If] = []
    if ref.bins:
        labels = [exp.Literal.string(label) for label in bin_labels(ref.bins)]
        below = zip(ref.bins, labels[:-1], strict=True)
        ifs = [exp.If(this=value < exp.convert(edge), true=label) for edge, label in below]
        ifs.append(exp.If(this=value >= exp.convert(ref.bins[-1]), true=labels[-1]))
    dimension = ontology.dimensions[ref.id] if ref.id is not None else None
    if isinstance(dimension, CategoryDimension) and dimension.labels:
        ifs = [
            exp.If(this=value, true=exp.Literal.string(dimension.labels[True])),
            exp.If(this=exp.not_(value), true=exp.Literal.string(dimension.labels[False])),
        ]
    default = None if ifs else value
    if _named_in_sql(ref, ontology):
        states = _empty_states(ref, scope, ontology)
        ifs = [*(exp.If(this=empty, true=exp.Literal.string(label)) for empty, label in states), *ifs]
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
        test = _compare(_entity_value(condition, scope, ontology), condition.op, _listed(condition.value))
    return exp.not_(exp.paren(test).is_(exp.false())) if lenient else test


def _time_range(condition: TimeRangeFilter, scope: _Scope, ontology: Ontology) -> exp.Expr:
    value = _raw(condition.dimension, scope, ontology)
    tests: list[exp.Expr] = []
    if condition.last is not None:
        as_of = _date(ontology.reference_dates[_AS_OF_DATE].value)
        span = exp.Interval(this=exp.Literal.string(str(condition.last.n)), unit=exp.var(condition.last.unit.upper()))
        tests += [value >= exp.cast(as_of - span, "date"), value < as_of]
    if condition.start is not None:
        tests.append(value >= _date(condition.start))
    if condition.end is not None:
        tests.append(value < _date(condition.end))
    return exp.and_(*tests)


def _date(day: date) -> exp.Expr:
    return exp.cast(exp.Literal.string(day.isoformat()), "date")


def _dimension_condition(condition: DimensionFilter, scope: _Scope, ontology: Ontology) -> exp.Expr:
    value, op = _value(condition.dimension, scope, ontology), condition.op
    if op is Op.IS_NULL:
        return value.is_(exp.null())
    if op is Op.IS_NOT_NULL:
        return exp.not_(value.is_(exp.null()))
    if not op.is_matching:
        return _compare(value, op, _listed(condition.value))
    test = _matches(condition.dimension, _listed(condition.value), scope, ontology)
    return exp.not_(exp.paren(test)) if op.is_negative else test


def _matches(ref: DimensionRef, wanted: list[Scalar], scope: _Scope, ontology: Ontology) -> exp.Expr:
    """차원값이나 빈 값의 이름이 `wanted`에 있는지. 빈 값의 이름이 없는 차원만 값이 비면 NULL을 낸다."""
    names = ontology.null_labels(ref.id) if ref.id is not None else set()
    tests = [empty for empty, label in _empty_states(ref, scope, ontology) if label in wanted]
    if listed := [exp.convert(item) for item in wanted if item not in names]:
        value = _value(ref, scope, ontology)
        same = value.isin(*listed)
        tests.append(exp.and_(exp.not_(value.is_(exp.null())), same) if names else same)
    return exp.or_(*tests) if tests else exp.false()


def _exists(item: ExistsFilter, outer: _Scope, ontology: Ontology, lenient: bool = False) -> exp.Expr:
    first, *rest = item.joins
    scope = _Scope(first.right, rest, outer)
    lenient = lenient or item.negated
    query = scope.rows().select("1").where(scope.on(first))
    for condition in item.filters:
        query = query.where(_condition(condition, scope, ontology, lenient))
    for nested in item.exists_filters:
        query = query.where(_exists(nested, scope, ontology, lenient))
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
        and (relationship.null_label in _listed(condition.value)) != condition.op.is_negative
        for condition in item.filters
    )


def _entity_value(condition: MetricFilter, scope: _Scope, ontology: Ontology) -> exp.Expr:
    """`scope`의 행이 가리키는 개체에서 집계한 지표값. 집계할 행이 없으면 개수는 0이고 그 밖에는 빈다."""

    def value(metric: str, params: Params) -> exp.Expr:
        use = MetricUse(_VALUE, metric, params, condition.orders, [], condition.filters, condition.per)
        return _aggregate(use, ontology, scope).subquery()

    result = value(condition.metric, condition.params)
    if condition.minus is None:
        return result
    difference = result - value(condition.minus.metric, condition.minus.params)
    return exp.Abs(this=difference) if condition.minus.absolute else difference
