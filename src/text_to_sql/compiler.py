"""`validate`를 통과한 IR을 SQL로 옮긴다. 옮기는 규칙은 `ontology/CLAUDE.md`에 있다."""

from collections.abc import Collection
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta

from sqlglot import exp

from text_to_sql.aggregate import (
    AS_OF_DATE,
    DIALECT,
    VALUE,
    aggregate,
    aggregation_of,
    compare_value,
    days_meeting,
    empty_names,
    grouped_time,
    is_text,
    listed,
    moved_back,
    named_numbers,
    ordered_names,
    ratio,
    time_bounds,
    week_start,
    without_value,
)
from text_to_sql.grouped import grouped_names, grouped_split, with_grouped
from text_to_sql.ir import (
    IR,
    Calc,
    Change,
    ColumnHaving,
    Dimension,
    DimensionFilter,
    DimensionHaving,
    DimensionRef,
    Divide,
    Each,
    Filter,
    Having,
    Measure,
    MetricUse,
    Minus,
    MovingAverage,
    PairDimension,
    PeriodUnit,
    ResultMetric,
    RunningTotal,
    Share,
    TimeRangeFilter,
    ValueAggregate,
    ValueCount,
    compared_time,
    divisor_of,
)
from text_to_sql.joins import dimension_nodes, value_dimensions
from text_to_sql.ontology import CategoryDimension, Metric, Ontology, RatioMetric, TimeDimension
from text_to_sql.validate import referenced_ids
from text_to_sql.values import Grain, Op, Scalar

_KEYS = "keys"
_PERIOD = "__period"
_IS_TOTAL = "__is_total"
_TOTAL = "합계"

_Period = tuple[date, date]


@dataclass(frozen=True)
class WithoutValue:
    """가짓수에서 뺀 빈 값. `query`는 값이 빈 `per` 개체의 수를 한 행으로 내고, `label`은 그 빈 값의 이름이다.

    `name`은 가짓수를 센 지표 열의 이름이고, `divide`로 나눌 가짓수면 `ValueCount.ref`다. `change`가 비교하는 기간의 빈
    값은 세지 않는다.
    """

    name: str
    label: str
    per: str
    query: exp.Select


@dataclass(frozen=True)
class Compiled:
    """`columns`는 결과 열의 이름이고 앞의 `dimensions`개가 차원이다.

    `null_labels`는 빈 값이 NULL로 남는 차원 열과, 그 값을 보일 때 쓸 이름이다. `has_total`이면 마지막 행이 합계다.
    `notes`는 결과와 함께 보여 줄 안내다. `without_values`는 가짓수를 센 값마다 결과와 함께 알릴 빈 값의 수이고, 0이면
    알리지 않는다.
    """

    query: exp.Select
    columns: list[str]
    dimensions: int
    null_labels: dict[str, str]
    has_total: bool
    notes: list[str]
    without_values: list[WithoutValue]

    def sql(self, dialect: str = DIALECT) -> str:
        return self.query.sql(dialect=dialect, pretty=True)


def compile_ir(ir: IR, ontology: Ontology) -> Compiled:
    table = _Table(ir, ontology)
    metrics = {metric.ref: table.metric(metric) for metric in ir.metrics}
    tests: list[exp.Expr] = []
    for having in ir.having:
        if isinstance(having, Having):
            measure = Measure(params=having.params, orders=having.orders)
            tests.append(compare_value(table.value(having.metric, measure), having.op, listed(having.value)))
        elif isinstance(having, ColumnHaving):
            tests.append(compare_value(metrics[having.column], having.op, listed(having.value)))
        else:
            tests.append(table.dimension_test(having))
    query = table.query(metrics, tests)

    ordered = [
        exp.Ordered(this=_sort_key(order.by, table.dimensions), desc=order.direction == "desc") for order in ir.order_by
    ]
    if ordered:
        given = {order.by for order in ir.order_by}
        ordered += [exp.Ordered(this=_sort_key(name, table.dimensions)) for name in table.names if name not in given]
    if (ordered and any(map(ordered_names, table.dimensions))) or (ir.limit and ir.limit.per):
        query = exp.select("*").from_(query.subquery("result"))
    if ir.limit and ir.limit.per:
        per = grouped_names(ir.limit.per, ir.dimensions, ontology)
        groups = [_output(name) for name in per]
        rank = exp.Window(this=exp.RowNumber(), partition_by=groups, order=exp.Order(expressions=ordered))
        query = query.qualify(rank <= exp.Literal.number(ir.limit.n))
        ordered = [*(exp.Ordered(this=_sort_key(name, table.dimensions)) for name in per), *ordered]
    elif ir.limit:
        query = query.order_by(*ordered).limit(ir.limit.n)
    if ir.totals:
        query = _with_total(query, _total(ir, table, ontology), [*table.names, *metrics])
        ordered = [exp.Ordered(this=_output(_IS_TOTAL)), *ordered]
    if ordered:
        query = query.order_by(*ordered, append=False)
    return Compiled(
        query=query,
        columns=[*table.names, *metrics],
        dimensions=len(table.names),
        null_labels=table.null_labels(),
        has_total=ir.totals is not None,
        notes=[*_overlap_notes(ir, ontology), *_dimension_notes(ir, ontology), *_time_notes(ir, ontology)],
        without_values=_without_values(ir, ontology),
    )


@dataclass(frozen=True)
class _Part:
    """결과 행에 결합할 집계 하나. 결과 열은 `names`와 `VALUE`다.

    `moved_back`이 있으면 결과 행의 그 시간 차원을 비교 기간으로 옮긴 값과 결합한다. `adds_rows`이면 이 집계에만 있는
    차원값도 결과 행이 된다.
    """

    query: exp.Select
    names: list[str]
    adds_rows: bool = True
    moved_back: dict[str, exp.Interval] = field(default_factory=dict)


@dataclass(frozen=True)
class _Before:
    """`change`가 비교할 기간. `column`은 비교할 시간 차원을 놓은 결과 열이고, 그 시간으로 나누지 않았으면 None이다."""

    change: Change
    column: str | None


class _Table:
    """차원으로 나눈 결과 표 하나. 지표가 쓰는 집계를 모아 두었다가 차원값으로 결합한다.

    `is_total`이면 차원으로 나누지 않고 다시 집계하는 합계 행이다.
    """

    def __init__(self, ir: IR, ontology: Ontology, is_total: bool = False) -> None:
        self.dimensions = [] if is_total else with_grouped(ir.dimensions, ontology)
        self.names = [ref.ref for ref in self.dimensions]
        self._ir = ir
        self._ontology = ontology
        self._is_total = is_total
        self._parts: list[_Part] = []
        self._empty_names = self._names_of_empty_values()

    def metric(self, metric: ResultMetric) -> exp.Expr:
        source = metric if isinstance(metric, ValueAggregate) else metric.id
        return self._calculated(source, metric, metric.calc, None)

    def value(
        self, metric: str | ValueAggregate | ValueCount, measure: Measure, before: _Before | None = None,
        within: list[str] | None = None,
    ) -> exp.Expr:
        """계산을 하지 않은 지표 값. `before`가 있으면 비교 기간의 값, `within`이 있으면 그 차원으로만 나눈 값이다.

        결과 행이 비교할 시간을 갖고 이 값은 그 시간으로 나누지 않았으면, 비교 기간에도 원래 범위의 값을 쓴다.
        """
        split = grouped_split(measure, self._ir.dimensions, self._ontology)
        measure = measure.model_copy(update={"split_by": split})
        rows = [ref for ref in self.dimensions if within is None or ref.ref in within]
        dimensions = measure.split(rows)
        filters = [*self._ir.filters, *measure.filters]
        moved: dict[str, exp.Interval] = {}
        if before is not None and (time := compared_time(before.change, before.column, dimensions)) is not None:
            filters = [self._moved(item, time, before.change) for item in filters]
            if before.column is not None:
                moved = {before.column: _interval(before.change.shift, before.change.unit)}
        part = _Part(
            exp.select(), [ref.ref for ref in dimensions],
            adds_rows=len(dimensions) == len(self.dimensions) and not moved, moved_back=moved,
        )
        use = MetricUse(VALUE, metric, measure.params, measure.orders, dimensions, filters)
        if measure.each is not None:
            fills = self._is_filled(use) and not measure.each.skip_empty
            return self._column(replace(part, query=self._each(use, measure.each, split)), fills)
        values = [
            self._column(replace(part, query=self._aggregate(base, split)), self._is_filled(base))
            for base in self._bases(use)
        ]
        return ratio(*values) if len(values) > 1 else values[0]

    def dimension_test(self, having: DimensionHaving) -> exp.Expr:
        """결과 행의 차원값에 거는 조건. 빈 값은 그 이름을 값으로 본다."""
        ref = next(ref for ref in self.dimensions if ref.ref == having.dimension)
        op, wanted, value = having.op, listed(having.value), _output(having.dimension, _KEYS)
        shows_text = is_text(ref, self._ontology)
        if isinstance(ref, DimensionRef) and ref.grain is not None and ref.grain.number_names:
            shows_text, value = False, _sort_key(having.dimension, self.dimensions, _KEYS)
        names = self._empty_names[having.dimension]
        known = self._ontology.null_labels(ref.id) if isinstance(ref, DimensionRef) and ref.id else set(names)
        empty = value.is_(exp.null())
        if shows_text and names:
            empty = value.isin(*names)
        if op is Op.IS_NULL:
            return empty
        if op is Op.IS_NOT_NULL:
            return exp.not_(empty)
        if not op.is_matching:
            return compare_value(value, op, wanted)
        if shows_text:
            test = value.isin(*(exp.convert(item) for item in self._labelled(ref, wanted)))
        else:
            given = [exp.convert(item) for item in wanted if item not in known]
            same = value.isin(*given) if given else exp.false()
            test = exp.and_(exp.not_(empty), same) if names else same
            if names and names[0] in wanted:
                test = exp.or_(empty, test)
        return exp.not_(exp.paren(test)) if op.is_negative else test

    def null_labels(self) -> dict[str, str]:
        """결과에서 NULL로 남는 차원 열과, 그 빈 값을 보일 때 쓸 이름."""
        return {
            ref.ref: names[0]
            for ref in self.dimensions
            if not is_text(ref, self._ontology) and (names := self._empty_names[ref.ref])
        }

    def query(self, metrics: dict[str, exp.Expr], tests: list[exp.Expr]) -> exp.Select:
        """지표 식에 쓴 집계를 결합하고 `tests`를 만족하는 행만 남긴 결과."""
        first, *others = self._ir.metrics
        if len(self._parts) == 1 and not others and not tests and not self._is_total and not first.calc:
            query = self._parts[0].query.copy()
            query.expressions[-1].set("alias", exp.to_identifier(first.ref, quoted=True))
            return query
        return _joined(self._parts, self.names, metrics, tests)

    def _names_of_empty_values(self) -> dict[str, list[str]]:
        """차원마다 빈 값을 부르는 이름. 그 차원을 다른 차원으로 바꾸지 않은 집계의 조인에서 구한다."""
        found: dict[str, list[str]] = {name: [] for name in self.names}
        for use in self._ir.metric_uses():
            if use.per is not None or self._is_total:
                continue
            rows = with_grouped([ref for ref in use.dimensions if ref in self._ir.dimensions], self._ontology)
            for base in self._bases(replace(use, dimensions=rows)):
                for name, labels in empty_names(base, self._ontology).items():
                    found[name] += [label for label in labels if label not in found[name]]
        return found

    def _calculated(
        self, metric: str | ValueAggregate | ValueCount, measure: Measure, calcs: list[Calc], before: _Before | None
    ) -> exp.Expr:
        """`calcs`를 차례로 한 값. `before`가 있으면 같은 계산을 비교 기간에서 한다."""
        if not calcs:
            return self.value(metric, measure, before)
        *earlier, calc = calcs
        if self._is_total and isinstance(calc, (RunningTotal, MovingAverage, Change)):
            return exp.null()
        if self._is_total and isinstance(calc, Share):
            return exp.Literal.number(1)
        if isinstance(calc, Change):
            column = next((
                ref.ref for ref in measure.split(self.dimensions)
                if isinstance(ref, DimensionRef) and ref.id == calc.time_dimension
            ), None)
            now = self._calculated(metric, measure, earlier, None)
            return _changed(now, self._calculated(metric, measure, earlier, _Before(calc, column)), calc)
        if isinstance(calc, Minus):
            divided = [divisor_of(calc, item) if isinstance(item, Divide) else item for item in earlier]
            subtracted = self._calculated(calc.metric, calc, divided, before)
            difference = exp.paren(self._calculated(metric, measure, earlier, before)) - exp.paren(subtracted)
            return exp.Abs(this=difference) if calc.absolute else difference
        value = self._calculated(metric, measure, earlier, before)
        if isinstance(calc, Divide):
            return ratio(value, self.value(calc.metric, calc, before))
        if isinstance(calc, Share):
            within = grouped_names(calc.within, self._ir.dimensions, self._ontology)
            return ratio(value, self.value(metric, measure, before, within))
        return self._window(value, calc)

    def _window(self, value: exp.Expr, calc: RunningTotal | MovingAverage) -> exp.Expr:
        ref = next(ref for ref in self.dimensions if ref.ref == calc.along)
        others = [_output(name, _KEYS) for name in self.names if name != calc.along]
        order = exp.Order(expressions=[
            exp.Ordered(this=_sort_key(calc.along, self.dimensions, _KEYS), nulls_first=False)
        ])
        kind, start = "ROWS", exp.var("UNBOUNDED")
        if isinstance(calc, MovingAverage):
            kind, start = "RANGE", exp.Literal.number(calc.n - 1)
            if isinstance(ref, DimensionRef) and ref.grain is not None:
                start = _interval(calc.n - 1, ref.grain)
        frame = exp.WindowSpec(kind=kind, start=start, start_side="PRECEDING", end="CURRENT ROW")

        def over(function: exp.Expr) -> exp.Window:
            return exp.Window(this=function, partition_by=others, order=order, spec=frame)

        if isinstance(calc, RunningTotal):
            return over(exp.Sum(this=value))
        full = over(exp.Count(this=value)).eq(exp.Literal.number(calc.n))
        return exp.Case(ifs=[exp.If(this=full, true=over(exp.Avg(this=value)))])

    def _column(self, part: _Part, fills: bool) -> exp.Expr:
        if part not in self._parts:
            self._parts.append(part)
        column = _output(VALUE, f"a{self._parts.index(part)}")
        return _filled(column) if fills else column

    def _is_filled(self, use: MetricUse) -> bool:
        """값이 없는 행을 0으로 채우는 지표인지 본다."""
        is_ratio = isinstance(use.metric, str) and isinstance(self._ontology.metrics[use.metric], RatioMetric)
        return not is_ratio and aggregation_of(use, self._ontology).adds_up

    def _bases(self, use: MetricUse) -> list[MetricUse]:
        """비율 지표를 분자와 분모의 집계로 푼다."""
        if not isinstance(use.metric, str):
            return [use]
        return [replace(use, metric=base.id) for base in self._ontology.base_metrics(use.metric)]

    def _aggregate(self, use: MetricUse, split: Collection[str]) -> exp.Select:
        renamed = {name: self._empty_names[name] for name in split if name in self._empty_names}
        return aggregate(use, self._ontology, renamed=renamed)

    def _each(self, use: MetricUse, each: Each, split: Collection[str]) -> exp.Select:
        """기간마다 집계한 값을 `each.stat`으로 다시 집계한다."""
        names = [ref.ref for ref in use.dimensions]
        period = DimensionRef(id=each.id, grain=each.grain, name=_PERIOD)
        uses = self._bases(replace(use, dimensions=[*use.dimensions, period]))
        parts = [_Part(self._aggregate(base, split), [*names, _PERIOD]) for base in uses]
        values = [
            _filled(_output(VALUE, f"a{i}")) if self._is_filled(base) else _output(VALUE, f"a{i}")
            for i, base in enumerate(uses)
        ]
        by_period = parts[0].query
        if len(parts) > 1:
            by_period = _joined(parts, [*names, _PERIOD], {VALUE: ratio(*values)}, [])
        value: exp.Expr = _output(VALUE, "p")
        outer = [_output(name, "p") for name in names]
        if not self._is_filled(use) or each.skip_empty:
            query = exp.select().from_(exp.alias_(by_period.subquery(), "p", table=True))
        else:
            value = _filled(value)
            outer = [_output(name, "g") for name in names]
            query = _every_period(by_period, use, each, self._ontology)
        stats = {"avg": exp.Avg, "median": exp.Median, "min": exp.Min, "max": exp.Max}
        query = query.select(*(column.as_(column.name, quoted=True) for column in outer))
        query = query.select(stats[each.stat](this=value).as_(VALUE, quoted=True))
        return query.group_by(*(exp.Literal.number(i + 1) for i in range(len(names))))

    def _moved(self, item: Filter, time: str, change: Change) -> Filter:
        """시간 차원에 걸린 범위를 비교 기간으로 옮긴다. 끝날이 비교할 달에 없으면 그 달의 말일까지 넣는다."""
        if not isinstance(item, TimeRangeFilter) or item.dimension != time:
            return item
        start, end = time_bounds(item, self._ontology)
        if start is not None:
            start = moved_back(start, change.shift, change.unit)
        if end is not None:
            last = moved_back(end - timedelta(days=1), change.shift, change.unit)
            end = max(moved_back(end, change.shift, change.unit), last + timedelta(days=1))
        return item.model_copy(update={"start": start, "end": end, "last": None})

    def _labelled(self, ref: Dimension, wanted: list[Scalar]) -> list[Scalar]:
        dimension = self._ontology.dimensions[ref.id] if isinstance(ref, DimensionRef) and ref.id else None
        labels = (dimension.labels or {}) if isinstance(dimension, CategoryDimension) else {}
        return [labels[item] if isinstance(item, bool) else item for item in wanted]


def _without_values(ir: IR, ontology: Ontology) -> list[WithoutValue]:
    """가짓수를 세는 자리마다, 같은 범위에서 값이 빈 개체를 세는 질의. 빈 값이 없는 차원이면 내지 않는다."""
    found: list[WithoutValue] = []
    for use in ir.metric_uses():
        if isinstance(use.metric, str) or use.metric.aggregate != "count_distinct" or use.metric.of.id is None:
            continue
        label = ontology.dimensions[use.metric.of.id].null_label
        if label is None:
            continue
        counted = WithoutValue(use.name, label, use.metric.per, without_value(use.metric, use, ontology))
        if counted not in found:
            found.append(counted)
    return found


def _overlap_notes(ir: IR, ontology: Ontology) -> list[str]:
    """행마다 센 값을 더하면 전체보다 클 수 있는 지표의 안내."""
    names: dict[str, None] = {}
    for metric in ir.metrics:
        if metric.each or not all(isinstance(calc, (Share, RunningTotal)) for calc in metric.calc):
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
            names[_label(item)] = None
        nodes = [node for ref in metric.split(ir.dimensions) for node in dimension_nodes(ref, ontology)]
        if any(ontology.counts_again(item, node.concept) for node in nodes):
            names[_label(item)] = None
    return [f"{name}: 한 대상을 여러 행에서 셀 수 있어, 행의 합이 전체보다 클 수 있다." for name in names]


def _label(item: Metric | TimeDimension) -> str:
    """안내에서 지표나 차원을 부를 이름."""
    texts = [alias for alias in item.aliases if isinstance(alias, str)]
    return texts[0] if texts else next((alias.text for alias in item.aliases if not isinstance(alias, str)), item.name)


def _dimension_notes(ir: IR, ontology: Ontology) -> list[str]:
    """차원에 적힌 안내 가운데 이 질의가 그 차원으로 나눈 지표의 것."""
    notes = [
        note.text
        for use in ir.metric_uses()
        for ref in use.dimensions if isinstance(ref, DimensionRef) and ref.id is not None
        for note in ontology.dimensions[ref.id].result_notes if note.metric == use.metric
    ]
    return list(dict.fromkeys(notes))


def _time_notes(ir: IR, ontology: Ontology) -> list[str]:
    return [*_disordered_notes(ir, ontology), *_month_end_notes(ir, ontology), *_cut_week_notes(ir, ontology)]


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
                names = ", ".join(_label(used[side]) for side in sides)
                notes.append(f"{names}: 기록된 순서가 뒤바뀐 경우가 섞여 있을 수 있다.")
    return notes


def _month_end_notes(ir: IR, ontology: Ontology) -> list[str]:
    """비교할 달에는 없는 날이 일별 결과나, 통째로 옮긴 범위의 시작과 끝에 들 수 있을 때의 안내."""
    for metric in ir.metrics:
        for change in metric.calc:
            if not isinstance(change, Change) or change.unit in (PeriodUnit.DAY, PeriodUnit.WEEK):
                continue
            grains = [
                ref.grain for ref in metric.split(ir.dimensions)
                if isinstance(ref, DimensionRef) and ref.id == change.time_dimension
            ]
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
        (ref, _periods_of(ref, item.op, item.value))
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
                    periods = _common(periods, found)
                else:
                    may_miss_the_end = True
            for ref, found in row_conditions:
                if ref not in use.dimensions:
                    continue
                if ref.id != time_id or found is None:
                    may_miss_the_end = True
                elif ref.grain is Grain.WEEK:
                    weeks = _common(weeks, found)
                else:
                    days = _common(days, found)
            cuts: list[tuple[date, str]] = []
            for start, end in periods:
                if start != week_start(start):
                    cuts.append((start, f"{start}부터"))
                if end not in (date.max, week_start(end)) and not (may_miss_the_end and end == as_of):
                    last = end - timedelta(days=1)
                    cuts.append((last, f"{last}까지"))
            notes += [
                f"{week_start(day)}에 시작하는 주는 {part}의 값이라 한 주가 다 차지 않았다."
                for day, part in cuts if _is_in(week_start(day), weeks) and _is_in(day, days)
            ]
    return list(dict.fromkeys(notes))


def _time_conditions(
    filters: list[Filter], ontology: Ontology
) -> list[tuple[str | None, list[_Period] | None]]:
    """시간 조건마다 그 시간 차원과 고르는 기간들."""
    found: list[tuple[str | None, list[_Period] | None]] = []
    for item in filters:
        if isinstance(item, TimeRangeFilter):
            start, end = time_bounds(item, ontology)
            found.append((item.dimension, [(start or date.min, end or date.max)]))
        elif isinstance(item, DimensionFilter) and _is_time(item.dimension, ontology):
            found.append((item.dimension.id, _periods_of(item.dimension, item.op, item.value)))
    return found


def _periods_of(
    ref: DimensionRef, op: Op, value: Scalar | list[Scalar] | None
) -> list[_Period] | None:
    """조건이 고르는 기간들. 끝은 포함하지 않고, 맞닿은 기간은 하나로 잇는다. 기간으로 옮기지 못하면 `None`이다."""
    if ref.id is None or ref.grain is None or ref.grain.is_extracted or value is None:
        return None
    periods = sorted(_period_at(str(item), ref.grain) for item in (value if isinstance(value, list) else [value]))
    match op:
        case Op.GTE:
            return [(_from(str(value), ref.grain), date.max)]
        case Op.LT:
            return [(date.min, _from(str(value), ref.grain))]
        case Op.GT:
            return [(periods[0][1], date.max)]
        case Op.LTE:
            return [(date.min, periods[0][1])]
        case Op.BETWEEN if isinstance(value, list):
            return _common([(_from(str(value[0]), ref.grain), date.max)], [(date.min, periods[-1][1])])
    joined = periods[:1]
    for start, end in periods[1:]:
        if start <= joined[-1][1]:
            joined[-1] = (joined[-1][0], end)
        else:
            joined.append((start, end))
    if op.is_negative:
        edges = [date.min, *(edge for period in joined for edge in period), date.max]
        return list(zip(edges[::2], edges[1::2], strict=True))
    return joined


def _is_in(day: date, periods: list[_Period]) -> bool:
    return any(start <= day < end for start, end in periods)


def _period_at(moment: str, grain: Grain) -> _Period:
    """시각이 든 단위의 시작과, 다음 단위의 시작."""
    start = datetime.fromisoformat(moment).date()
    while not grain.has_start(start):
        start -= timedelta(days=1)
    return start, moved_back(start, -1, PeriodUnit(grain.value))


def _from(moment: str, grain: Grain) -> date:
    """시작 시각이 `moment`와 같거나 뒤인 첫 단위의 시작."""
    start, following = _period_at(moment, grain)
    return start if datetime.fromisoformat(moment) == datetime.combine(start, time.min) else following


def _common(some: list[_Period], others: list[_Period]) -> list[_Period]:
    """두 기간 목록에 모두 드는 기간들."""
    pairs = [(max(a, c), min(b, d)) for a, b in some for c, d in others]
    return [(start, end) for start, end in pairs if start < end]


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


def _output(name: str, table: str | None = None) -> exp.Column:
    return exp.column(name, table=table, quoted=True)


def _filled(value: exp.Expr) -> exp.Expr:
    return exp.Coalesce(this=value, expressions=[exp.Literal.number(0)])


def _interval(count: int, unit: str) -> exp.Interval:
    return exp.Interval(this=exp.Literal.string(str(count)), unit=exp.var(unit.upper()))


def _sort_key(name: str, dimensions: list[Dimension], table: str | None = None) -> exp.Expr:
    """구간과 요일은 이름의 글자순이 아니라 정해진 순서로 정렬한다."""
    names = next((ordered_names(ref) for ref in dimensions if ref.ref == name), ())
    if not names:
        return _output(name, table)
    ranks = enumerate(names, 1)
    ifs = [exp.If(this=exp.Literal.string(label), true=exp.Literal.number(i)) for i, label in ranks]
    return exp.Case(this=_output(name, table), ifs=ifs)


def _changed(now: exp.Expr, before: exp.Expr, change: Change) -> exp.Expr:
    if change.output == "previous":
        return before
    difference = exp.paren(now) - exp.paren(before)
    return difference if change.output == "difference" else ratio(exp.paren(difference), before)


def _joined(
    parts: list[_Part], names: list[str], metrics: dict[str, exp.Expr], tests: list[exp.Expr]
) -> exp.Select:
    """집계마다 CTE `a0`, `a1`, …을 만들고 차원값으로 결합한다. 한쪽에만 있는 차원값도 남긴다."""
    aliases = [f"a{i}" for i in range(len(parts))]
    columns = [value.as_(name, quoted=True) for name, value in metrics.items()]
    every: exp.Query | None = None
    if names:
        for alias, part in zip(aliases, parts, strict=True):
            if part.adds_rows:
                rows = exp.select(*(_output(name) for name in names)).from_(alias)
                every = rows if every is None else exp.union(every, rows, distinct=True)
        query = exp.select(*(_output(name, _KEYS) for name in names), *columns).from_(_KEYS)
    else:
        query = exp.select(*columns)
    for alias, part in zip(aliases, parts, strict=True):
        same = [
            exp.NullSafeEQ(this=_moved_key(name, part), expression=_output(name, alias)) for name in part.names
        ]
        if same:
            query = query.join(alias, on=exp.and_(*same), join_type="left")
        elif query.args.get("from_"):
            query = query.join(alias, join_type="cross")
        else:
            query = query.from_(alias)
    if any(expression.find(exp.Window) for expression in (*metrics.values(), *tests)):
        query = query.qualify(exp.and_(*tests)) if tests else query
    else:
        for test in tests:
            query = query.where(test)
    for alias, part in zip(aliases, parts, strict=True):
        query = query.with_(alias, as_=part.query)
    return query if every is None else query.with_(_KEYS, as_=every)


def _moved_key(name: str, part: _Part) -> exp.Expr:
    key = _output(name, _KEYS)
    return exp.cast(key - part.moved_back[name], "date") if name in part.moved_back else key


def _shown_time(day: exp.Expr, grain: Grain) -> exp.Expr:
    value = grouped_time(day, grain)
    return exp.Case(ifs=named_numbers(value, grain.number_names)) if grain.number_names else value


def _every_period(by_period: exp.Select, use: MetricUse, each: Each, ontology: Ontology) -> exp.Select:
    """집계할 행이 없는 기간도 넣은 표. `p`는 기간마다의 값이고 `g`는 결과의 차원값이다."""
    names = [ref.ref for ref in use.dimensions]
    days, day = days_meeting(use.filters, each.id, ontology)
    grains = {
        ref.ref: ref.grain
        for ref in use.dimensions
        if isinstance(ref, DimensionRef) and ref.id == each.id and ref.grain is not None
    }
    periods = days.select(*(
        _shown_time(day, grain).as_(name, quoted=True) for name, grain in {**grains, _PERIOD: each.grain}.items()
    )).distinct()
    query = exp.select().with_("by_period", as_=by_period).with_("periods", as_=periods)
    same = [exp.EQ(this=_output(_PERIOD, "d"), expression=_output(_PERIOD, "p"))]
    if names:
        groups = exp.select(*(_output(name) for name in names)).distinct().from_("by_period")
        inside = [_output(name, "g").eq(_output(name, "d")) for name in grains]
        query = query.from_(groups.subquery("g")).join(
            exp.alias_(exp.to_table("periods"), "d", table=True),
            on=exp.and_(*inside) if inside else exp.true(),
        )
        same += [exp.NullSafeEQ(this=_output(name, "g"), expression=_output(name, "p")) for name in names]
    else:
        query = query.from_(exp.alias_(exp.to_table("periods"), "d", table=True))
    return query.join(
        exp.alias_(exp.to_table("by_period"), "p", table=True), on=exp.and_(*same), join_type="left"
    )


def _total(ir: IR, table: _Table, ontology: Ontology) -> exp.Select:
    """합계 행 하나. `shown`이면 `shown`이라는 표의 행을 더한다."""
    if ir.totals == "all":
        whole = _Table(ir, ontology, is_total=True)
        query = whole.query({metric.ref: whole.metric(metric) for metric in ir.metrics}, [])
    else:
        blank = (RunningTotal, MovingAverage, Change)
        query = exp.select(*(
            (exp.null() if any(isinstance(calc, blank) for calc in metric.calc) else exp.Sum(this=_output(metric.ref)))
            .as_(metric.ref, quoted=True)
            for metric in ir.metrics
        )).from_("shown")
    keys = [
        (exp.Literal.string(_TOTAL) if is_text(ref, ontology) else exp.null()).as_(ref.ref, quoted=True)
        for ref in table.dimensions
    ]
    return exp.select(*keys, *(_output(metric.ref) for metric in ir.metrics)).from_(query.subquery("total"))


def _with_total(query: exp.Select, total: exp.Select, names: list[str]) -> exp.Select:
    rows = exp.select("*", exp.false().as_(_IS_TOTAL, quoted=True)).from_("shown")
    both = exp.union(rows, total.select(exp.true().as_(_IS_TOTAL, quoted=True)), distinct=False)
    return exp.select(*(_output(name) for name in names)).from_(both.subquery("result")).with_("shown", as_=query)
