"""`validate`를 통과한 IR을 SQL로 옮긴다. 옮기는 규칙은 `ontology/CLAUDE.md`에 있다."""

import re
from dataclasses import dataclass, replace
from datetime import date

import sqlglot
from sqlglot import exp

from text_to_sql.ir import (
    IR,
    Dimension,
    DimensionFilter,
    DimensionRef,
    Filter,
    MetricUse,
    SegmentFilter,
    TimeRangeFilter,
    ValueAggregate,
)
from text_to_sql.joins import ExistsFilter, Join, JoinPlan, Node, plan_joins
from text_to_sql.ontology import AttributeRef, CategoryDimension, MetricSource, Ontology, RatioMetric
from text_to_sql.values import Aggregation, Op, Params, Scalar

_DIALECT = "duckdb"
_AS_OF_DATE = "as_of_date"


class NotCompiledYet(Exception):
    """아직 SQL로 옮기지 못하는 IR."""


@dataclass(frozen=True)
class Compiled:
    """`columns`는 결과 열의 이름이고 앞의 `dimensions`개가 차원이다."""

    query: exp.Select
    columns: list[str]
    dimensions: int

    def sql(self, dialect: str = _DIALECT) -> str:
        return self.query.sql(dialect=dialect, pretty=True)


def compile_ir(ir: IR, ontology: Ontology) -> Compiled:
    if ir.having or ir.totals:
        raise NotCompiledYet("having, totals")
    if any(metric.calc or metric.split_by or metric.each for metric in ir.metrics):
        raise NotCompiledYet("calc, split_by, each")
    names = [ref.ref for ref in with_grouped(ir.dimensions, ontology)]
    aggregates: list[MetricUse] = []
    formulas: list[tuple[str, list[str]]] = []
    for metric, use in zip(ir.metrics, ir.metric_uses(), strict=False):
        use = replace(use, dimensions=with_grouped(use.dimensions, ontology))
        item = ontology.metrics[use.metric] if isinstance(use.metric, str) else None
        if isinstance(item, RatioMetric):
            parts = [
                replace(use, metric=id_, name=f"{use.name}_{role}")
                for id_, role in ((item.numerator, "numerator"), (item.denominator, "denominator"))
            ]
        else:
            parts = [use]
        aggregates += parts
        formulas.append((metric.ref, [part.name for part in parts]))

    if len(aggregates) == 1:
        query = _aggregate(aggregates[0], ontology)
    else:
        query = _combined(aggregates, formulas, names, ontology)
    ordered = [exp.Ordered(this=_output(order.by), desc=order.direction == "desc") for order in ir.order_by]
    if ir.limit and ir.limit.per:
        rank = exp.Window(
            this=exp.RowNumber(),
            partition_by=[_output(name) for name in ir.limit.per],
            order=exp.Order(expressions=ordered),
        )
        query = query.qualify(rank <= exp.Literal.number(ir.limit.n))
        ordered = [*(exp.Ordered(this=_output(name)) for name in ir.limit.per), *ordered]
    elif ir.limit:
        query = query.limit(ir.limit.n)
    if ordered:
        query = query.order_by(*ordered)
    return Compiled(query, [*names, *(metric.ref for metric in ir.metrics)], len(names))


def _output(name: str, table: str | None = None) -> exp.Column:
    return exp.column(name, table=table, quoted=True)


def _combined(
    aggregates: list[MetricUse], formulas: list[tuple[str, list[str]]], names: list[str], ontology: Ontology
) -> exp.Select:
    """집계마다 CTE를 만들고 차원값으로 결합한다. 한쪽에만 있는 차원값도 남기고, 값이 없는 개수와 합은 0으로 채운다."""
    aliases = {use.name: f"a{i}" for i, use in enumerate(aggregates)}
    values: dict[str, exp.Expr] = {}
    for use in aggregates:
        value: exp.Expr = _output(use.name, aliases[use.name])
        fills = _aggregation(use, ontology).adds_up
        values[use.name] = exp.Coalesce(this=value, expressions=[exp.Literal.number(0)]) if fills else value
    metrics = [
        (values[parts[0]] if len(parts) == 1 else values[parts[0]] / exp.Nullif(
            this=values[parts[1]], expression=exp.Literal.number(0)
        )).as_(name, quoted=True)
        for name, parts in formulas
    ]
    if names:
        keys = [exp.select(*(_output(name) for name in names)).from_(alias) for alias in aliases.values()]
        every = keys[0]
        for other in keys[1:]:
            every = exp.union(every, other, distinct=True)
        query = exp.select(*(_output(name, "keys") for name in names), *metrics).from_("keys")
        for alias in aliases.values():
            same = exp.and_(*(exp.NullSafeEQ(this=_output(n, "keys"), expression=_output(n, alias)) for n in names))
            query = query.join(alias, on=same, join_type="left")
    else:
        every = None
        first, *rest = aliases.values()
        query = exp.select(*metrics).from_(first)
        for alias in rest:
            query = query.join(alias, join_type="cross")
    for use in aggregates:
        query = query.with_(aliases[use.name], as_=_aggregate(use, ontology))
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


def _aggregate(use: MetricUse, ontology: Ontology) -> exp.Select:
    """비율이 아닌 지표나 차원값의 집계 하나를 차원으로 나눠 집계한다. 결과 열은 차원, 값 순서다."""
    plan = plan_joins(use.metric, use.dimensions, use.filters, ontology, use.per, use.params, use.orders)
    if not isinstance(plan, JoinPlan):
        raise ValueError(f"조인 계획을 세우지 못했다: {plan}")

    scope = _Scope(plan.base, plan.joins)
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

    if plan.distinct_key is None or aggregation is Aggregation.COUNT_DISTINCT:
        query = rows.select(*dimensions, aggregate(value).as_(use.name, quoted=True))
    else:
        keys = [scope.column(plan.base, column) for column in plan.distinct_key]
        once = rows.select(*keys, *dimensions, value.as_("value")).distinct()
        query = exp.select(
            *(exp.column(name, quoted=True) for name in names),
            aggregate(exp.column("value")).as_(use.name, quoted=True),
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
    if ref.bins:
        raise NotCompiledYet("bins")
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


def _shown(ref: Dimension, scope: _Scope, ontology: Ontology) -> exp.Expr:
    """결과에 보이는 차원값. 참·거짓은 라벨로, 빈 값은 `null_label`로 바꾼다."""
    value = _value(ref, scope, ontology)
    if not isinstance(ref, DimensionRef) or ref.id is None:
        return value
    dimension = ontology.dimensions[ref.id]
    unlinked = scope.unlinked(_dimension_node(ref.id, ontology), ontology)
    if isinstance(dimension, CategoryDimension) and dimension.labels:
        value = exp.Case(ifs=[
            exp.If(this=value, true=exp.Literal.string(dimension.labels[True])),
            exp.If(this=exp.not_(value), true=exp.Literal.string(dimension.labels[False])),
        ])
    if not dimension.null_label and not unlinked:
        return value
    if not isinstance(dimension, CategoryDimension):
        raise NotCompiledYet("문자열이 아닌 차원의 null_label")
    if dimension.null_label:
        value = exp.Coalesce(this=value, expressions=[exp.Literal.string(dimension.null_label)])
    if unlinked:
        ifs = [exp.If(this=missing, true=exp.Literal.string(label)) for missing, label in unlinked]
        value = exp.Case(ifs=ifs, default=value)
    return value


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
        raise NotCompiledYet("개체별 지표 조건")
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
    ref, op = condition.dimension, condition.op
    values: list[Scalar] = condition.value if isinstance(condition.value, list) else [
        value for value in [condition.value] if value is not None
    ]
    if not op.is_matching:
        value = _value(ref, scope, ontology)
        if op is Op.IS_NULL:
            return value.is_(exp.null())
        if op is Op.IS_NOT_NULL:
            return exp.not_(value.is_(exp.null()))
        if op is Op.BETWEEN:
            return exp.Between(this=value, low=exp.convert(values[0]), high=exp.convert(values[1]))
        compare = {Op.GT: exp.GT, Op.GTE: exp.GTE, Op.LT: exp.LT, Op.LTE: exp.LTE}[op]
        return compare(this=value, expression=exp.convert(values[0]))

    negative = op in (Op.NE, Op.NOT_IN)
    dimension = ontology.dimensions[ref.id] if ref.id is not None else None
    if isinstance(dimension, CategoryDimension):
        labels = dimension.labels or {}
        wanted = [labels[value] if isinstance(value, bool) else value for value in values]
        test = _shown(ref, scope, ontology).isin(*(exp.convert(value) for value in wanted))
        return exp.not_(test) if negative else test
    null_labels = ontology.null_labels(ref.id) if ref.id is not None else set()
    if null_labels.intersection(value for value in values if isinstance(value, str)):
        raise NotCompiledYet("문자열이 아닌 차원의 null_label")
    value = _value(ref, scope, ontology)
    test = value.isin(*(exp.convert(value) for value in values))
    if not negative:
        return test
    return exp.or_(exp.not_(test), value.is_(exp.null())) if null_labels else exp.not_(test)


def _exists(item: ExistsFilter, outer: _Scope, ontology: Ontology, lenient: bool = False) -> exp.Expr:
    first, *rest = item.joins
    scope = _Scope(first.right, rest, outer)
    lenient = lenient or item.negated
    query = scope.rows().select("1").where(scope.on(first))
    for condition in item.filters:
        query = query.where(_condition(condition, scope, ontology, lenient))
    for nested in item.exists_filters:
        query = query.where(_exists(nested, scope, ontology, lenient))
    test = exp.Exists(this=query)
    return exp.not_(test) if item.negated else test
