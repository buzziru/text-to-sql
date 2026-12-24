"""`validate`를 통과한 IR을 SQL로 옮긴다. 옮기는 규칙은 `ontology/CLAUDE.md`에 있다."""

from dataclasses import dataclass, replace

from sqlglot import exp

from text_to_sql.aggregate import (
    DIALECT,
    VALUE,
    NotCompiledYet,
    aggregate,
    aggregation_of,
    bin_labels,
    compare_value,
    listed,
    null_labels,
    ratio,
)
from text_to_sql.ir import (
    IR,
    ColumnHaving,
    Dimension,
    DimensionRef,
    Divide,
    Having,
    MetricUse,
    ValueAggregate,
)
from text_to_sql.ontology import Ontology, RatioMetric


@dataclass(frozen=True)
class Compiled:
    """`columns`는 결과 열의 이름이고 앞의 `dimensions`개가 차원이다.

    `null_labels`는 빈 값이 NULL로 남는 날짜·수치 차원 열과, 그 값을 보일 때 쓸 이름이다.
    """

    query: exp.Select
    columns: list[str]
    dimensions: int
    null_labels: dict[str, str]

    def sql(self, dialect: str = DIALECT) -> str:
        return self.query.sql(dialect=dialect, pretty=True)


def compile_ir(ir: IR, ontology: Ontology) -> Compiled:
    if ir.totals:
        raise NotCompiledYet("totals")
    names = [ref.ref for ref in with_grouped(ir.dimensions, ontology)]
    aggregates: list[MetricUse] = []

    def value(use: MetricUse) -> exp.Expr:
        item = ontology.metrics[use.metric] if isinstance(use.metric, str) else None
        if isinstance(item, RatioMetric):
            return ratio(value(replace(use, metric=item.numerator)), value(replace(use, metric=item.denominator)))
        column = _output(VALUE, f"a{len(aggregates)}")
        aggregates.append(replace(use, name=VALUE, dimensions=with_grouped(use.dimensions, ontology)))
        fills = aggregation_of(use, ontology).adds_up
        return exp.Coalesce(this=column, expressions=[exp.Literal.number(0)]) if fills else column

    metrics: dict[str, exp.Expr] = {}
    for metric in ir.metrics:
        if metric.split_by or metric.each:
            raise NotCompiledYet("split_by, each")
        result = value(ir.measure_use(metric.ref, metric if isinstance(metric, ValueAggregate) else metric.id, metric))
        for calc in metric.calc:
            if not isinstance(calc, Divide) or calc.split_by or calc.each:
                raise NotCompiledYet("calc")
            result = ratio(result, value(ir.measure_use(calc.metric, calc.metric, calc)))
        metrics[metric.ref] = result
    tests: list[exp.Expr] = []
    for having in ir.having:
        if isinstance(having, Having):
            use = MetricUse(having.metric, having.metric, having.params, having.orders, ir.dimensions, ir.filters)
            tests.append(compare_value(value(use), having.op, listed(having.value)))
        elif isinstance(having, ColumnHaving):
            tests.append(compare_value(metrics[having.column], having.op, listed(having.value)))
        else:
            raise NotCompiledYet("결과 행의 차원 조건")

    if len(aggregates) == 1 and not tests and not ir.metrics[0].calc:
        query = aggregate(replace(aggregates[0], name=ir.metrics[0].ref), ontology)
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
    return Compiled(query, [*names, *metrics], len(names), null_labels(aggregates, ontology))


def _output(name: str, table: str | None = None) -> exp.Column:
    return exp.column(name, table=table, quoted=True)


def _sort_key(name: str, bins: list[float] | None) -> exp.Expr:
    """구간 차원은 이름의 글자순이 아니라 구간의 순서로 정렬한다."""
    if bins is None:
        return _output(name)
    ranks = enumerate(bin_labels(bins))
    ifs = [exp.If(this=exp.Literal.string(label), true=exp.Literal.number(i)) for i, label in ranks]
    return exp.Case(this=_output(name), ifs=ifs)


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
        query = query.with_(alias, as_=aggregate(use, ontology))
    return query if every is None else query.with_("keys", as_=every)


def with_grouped(dimensions: list[Dimension], ontology: Ontology) -> list[Dimension]:
    """차원마다 `group_with`의 차원을 바로 뒤에 붙인다."""
    found: list[Dimension] = []
    for ref in dimensions:
        found.append(ref)
        if isinstance(ref, DimensionRef) and ref.id is not None:
            taken = {other.ref for other in [*dimensions, *found]}
            found += [DimensionRef(id=id_) for id_ in ontology.dimensions[ref.id].group_with if id_ not in taken]
    return found
