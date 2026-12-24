"""`validate`를 통과한 IR을 SQL로 옮긴다. 옮기는 규칙은 `ontology/CLAUDE.md`에 있다."""

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from text_to_sql.ir import IR, Dimension, DimensionRef, Filter, MetricUse, SegmentFilter
from text_to_sql.joins import JoinPlan, Node, plan_joins
from text_to_sql.ontology import AttributeRef, BaseMetric, CategoryDimension, Ontology
from text_to_sql.values import Aggregation, Params

_DIALECT = "duckdb"


class NotCompiledYet(Exception):
    """아직 SQL로 옮기지 못하는 IR."""


@dataclass(frozen=True)
class Compiled:
    """`query`의 결과 열은 차원, 지표 순서이고 앞의 `dimensions`개가 차원이다."""

    query: exp.Select
    dimensions: int

    def sql(self, dialect: str = _DIALECT) -> str:
        return self.query.sql(dialect=dialect, pretty=True)


def compile_ir(ir: IR, ontology: Ontology) -> Compiled:
    if ir.having or ir.totals or (ir.limit and ir.limit.per):
        raise NotCompiledYet("having, totals, limit.per")
    if any(metric.calc or metric.split_by or metric.each for metric in ir.metrics):
        raise NotCompiledYet("calc, split_by, each")
    uses = list(ir.metric_uses())
    if len(uses) != 1:
        raise NotCompiledYet("지표 결합")
    query = _aggregate(uses[0], ontology)
    for order in ir.order_by:
        query = query.order_by(exp.Ordered(this=exp.column(order.by, quoted=True), desc=order.direction == "desc"))
    if ir.limit:
        query = query.limit(ir.limit.n)
    return Compiled(query, len(ir.dimensions))


class _Tables:
    """조인 계획의 테이블마다 붙인 별칭."""

    def __init__(self, plan: JoinPlan) -> None:
        nodes = [plan.base, *(join.right for join in plan.joins)]
        self._aliases = {node: f"t{i}" for i, node in enumerate(nodes)}

    def source(self, node: Node) -> exp.Expr:
        return exp.to_table(node.table).as_(self._aliases[node])

    def column(self, node: Node, column: str) -> exp.Column:
        return exp.column(column, table=self._aliases[node])

    def condition(self, node: Node, sql: str) -> exp.Expr:
        """테이블 이름 없이 적은 조건의 컬럼을 `node`의 테이블 것으로 읽는다."""
        tree = sqlglot.parse_one(sql, dialect=_DIALECT)
        for column in tree.find_all(exp.Column):
            column.set("table", exp.to_identifier(self._aliases[node]))
        return tree


def _aggregate(use: MetricUse, ontology: Ontology) -> exp.Select:
    if not isinstance(use.metric, str) or not isinstance(metric := ontology.metrics[use.metric], BaseMetric):
        raise NotCompiledYet("비율 지표, 차원값의 집계")
    plan = plan_joins(use.metric, use.dimensions, use.filters, ontology, use.per, use.params, use.orders)
    if not isinstance(plan, JoinPlan):
        raise ValueError(f"조인 계획을 세우지 못했다: {plan}")
    if plan.exists_filters or plan.distinct_key:
        raise NotCompiledYet("EXISTS, distinct_key")
    if metric.source.operation:
        raise NotCompiledYet("operation")

    tables = _Tables(plan)
    dimensions = [_dimension(ref, plan, tables, ontology).as_(ref.ref, quoted=True) for ref in use.dimensions]
    value = _AGGREGATES[metric.aggregation](tables.column(plan.base, metric.source.columns[0]))
    query = exp.select(*dimensions, value.as_(use.name, quoted=True)).from_(tables.source(plan.base))
    for join in plan.joins:
        on = exp.and_(*(
            tables.column(join.left, left).eq(tables.column(join.right, right))
            for left, right in zip(join.left_columns, join.right_columns, strict=True)
        ))
        query = query.join(tables.source(join.right), on=on, join_type="left")
    for condition in plan.row_filters:
        query = query.where(_row_filter(condition, tables, ontology))
    return query.group_by(*(exp.Literal.number(i + 1) for i in range(len(dimensions))))


_AGGREGATES = {
    Aggregation.SUM: lambda this: exp.Sum(this=this),
    Aggregation.COUNT: lambda this: exp.Count(this=this),
    Aggregation.COUNT_DISTINCT: lambda this: exp.Count(this=exp.Distinct(expressions=[this])),
    Aggregation.AVG: lambda this: exp.Avg(this=this),
    Aggregation.MEDIAN: lambda this: exp.Median(this=this),
}


def _dimension(ref: Dimension, plan: JoinPlan, tables: _Tables, ontology: Ontology) -> exp.Expr:
    if not isinstance(ref, DimensionRef) or ref.id is None or ref.grain or ref.bins:
        raise NotCompiledYet("grain, bins, elapsed, 개체별 집계 차원")
    dimension = ontology.dimensions[ref.id]
    if not isinstance(source := dimension.source, AttributeRef):
        raise NotCompiledYet("규칙 차원")
    if dimension.group_with:
        raise NotCompiledYet("group_with")
    column = ontology.concepts[source.concept].attribute(source.attribute).source
    node = Node(source.concept, column.table)
    value: exp.Expr = tables.column(node, column.column)
    unlinked = _unlinked(node, plan, tables, ontology)
    if not dimension.null_label and not unlinked:
        return value
    if not isinstance(dimension, CategoryDimension) or dimension.labels:
        raise NotCompiledYet("문자열이 아닌 차원의 null_label")
    if dimension.null_label:
        value = exp.Coalesce(this=value, expressions=[exp.Literal.string(dimension.null_label)])
    if unlinked:
        value = exp.Case(ifs=[exp.If(this=missing, true=exp.Literal.string(label)) for missing, label in unlinked],
                         default=value)
    return value


def _unlinked(node: Node, plan: JoinPlan, tables: _Tables, ontology: Ontology) -> list[tuple[exp.Expr, str]]:
    """`node`까지 가는 조인 가운데 이어진 행이 없을 때의 이름이 있는 것. 바탕 테이블에 가까운 것부터다."""
    found: list[tuple[exp.Expr, str]] = []
    while node != plan.base:
        join = next(join for join in plan.joins if join.right == node)
        if join.relationship and (label := ontology.relationships[join.relationship].null_label):
            found.append((tables.column(join.right, join.right_columns[0]).is_(exp.null()), label))
        node = join.left
    return found[::-1]


def _row_filter(condition: Filter, tables: _Tables, ontology: Ontology) -> exp.Expr:
    if not isinstance(condition, SegmentFilter) or condition.negate:
        raise NotCompiledYet("차원 조건, 시간 범위, 개체별 지표 조건, 집단 조건의 부정")
    return exp.and_(*(
        tables.condition(
            Node(rule.scope.concept, rule.scope.table), _filled(rule.condition, condition.params, ontology)
        )
        for rule in ontology.rule_chain(condition.rule)
    ))


def _filled(condition: str, params: Params, ontology: Ontology) -> str:
    def literal(match: re.Match[str]) -> str:
        name = match.group(1)
        return str(params[name]) if name in params else f"DATE '{ontology.reference_dates[name].value}'"

    return re.sub(r"\{(\w+)\}", literal, condition)
