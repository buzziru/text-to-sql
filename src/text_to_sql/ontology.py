"""온톨로지 YAML을 형식 모델로 읽어 id로 찾게 한다.

파일 하나의 형식은 모델이, 파일 사이의 참조는 `reference_problems`가 본다. 둘 중 하나라도
어긋나면 `load_ontology`가 실패한다. 각 키의 뜻은 `ontology/CLAUDE.md`에 있다.
"""

import re
from collections import Counter
from collections.abc import Container, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from functools import cached_property
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, TypeAdapter, model_validator

from text_to_sql.config import ONTOLOGY_DIR
from text_to_sql.values import Aggregation, Grain, Op, Params, Scalar, is_number

Text = Annotated[str, Field(min_length=1)]
Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")]
ConceptName = Annotated[str, Field(pattern=r"^([A-Z][a-z0-9]*)+$")]
DataType = Literal["string", "number", "timestamp", "date", "boolean"]


def _as_tuple(value: object) -> object:
    if isinstance(value, str):
        return (value,)
    return tuple(value) if isinstance(value, list) else value


Names = Annotated[tuple[Text, ...], BeforeValidator(_as_tuple), Field(min_length=1)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    @model_validator(mode="before")
    @classmethod
    def _no_empty_values(cls, data: object) -> object:
        if isinstance(data, dict) and (empty := [key for key, value in data.items() if value is None]):
            raise ValueError(f"값이 빈 키: {empty}")
        return data


class Column(_Model):
    table: Text
    column: Text


class RuleRef(_Model):
    rule: Text


class Identity(_Model):
    attribute: Names
    description: Text


class DomainValue(_Model):
    value: Text
    description: Text


class Attribute(_Model):
    id: Id
    name: Text
    description: Text
    source: Column
    data_type: DataType
    aliases: list[Text] = []
    value_domain: list[DomainValue] = []
    merges_same_day: bool = False


class Concept(_Model):
    id: Id
    name: ConceptName
    description: Text
    aliases: list[Text]
    identity: Identity
    attributes: Annotated[list[Attribute], Field(min_length=1)]

    def attribute(self, id_: str) -> Attribute:
        return next(attribute for attribute in self.attributes if attribute.id == id_)

    @property
    def identity_columns(self) -> tuple[str, ...]:
        return tuple(self.attribute(id_).source.column for id_ in self.identity.attribute)

    @property
    def identity_table(self) -> str:
        return self.attribute(self.identity.attribute[0]).source.table


class DirectMapping(_Model):
    source: Column
    target: Column


class RelationshipRef(_Model):
    relationship: Text


class ViaMapping(_Model):
    via: Annotated[list[RelationshipRef], Field(min_length=2)]


class Relationship(_Model):
    id: Id
    name: Text
    description: Text
    source: Text
    target: Text
    type: Literal["one_to_many", "many_to_one", "one_to_one"]
    null_label: Text | None = None
    mapping: DirectMapping | ViaMapping


class MetricGrain(_Model):
    concept: Text
    attribute: Names


class MetricSource(_Model):
    table: Text
    column: Text | Annotated[list[Text], Field(min_length=2, max_length=2)]
    operation: Literal["add", "days_between", "hours_between"] | None = None

    @model_validator(mode="after")
    def _operation_needs_two_columns(self) -> Self:
        if isinstance(self.column, list) != (self.operation is not None):
            raise ValueError("operation은 column이 둘일 때만, 둘이면 꼭 적는다")
        return self

    @property
    def columns(self) -> list[str]:
        return self.column if isinstance(self.column, list) else [self.column]


class ParameterAlias(_Model):
    text: Text
    params: Annotated[Params, Field(min_length=1)]


class _Metric(_Model):
    id: Id
    name: Text
    description: Text
    aliases: list[Text | ParameterAlias]


class BaseMetric(_Metric):
    aggregation: Literal[
        Aggregation.SUM, Aggregation.COUNT, Aggregation.COUNT_DISTINCT, Aggregation.AVG, Aggregation.MEDIAN
    ]
    grain: MetricGrain
    source: MetricSource
    default_time_dimension: Text | None = None
    default_filters: list[RuleRef]


class RatioMetric(_Metric):
    aggregation: Literal["RATIO"]
    numerator: Text
    denominator: Text


Metric = Annotated[BaseMetric | RatioMetric, Field(discriminator="aggregation")]


class AttributeRef(_Model):
    concept: Text
    attribute: Text


class GrainAlias(_Model):
    text: Text
    grain: Annotated[Grain, Field(strict=False)]


class ResultNote(_Model):
    metric: Text
    text: Text


class _Dimension(_Model):
    id: Id
    name: Text
    description: Text | None = None
    null_label: Text | None = None
    result_notes: list[ResultNote] = []
    group_with: list[Text] = []


class TimeDimension(_Dimension):
    aliases: list[Text | GrainAlias]
    source: AttributeRef
    data_type: Literal["timestamp", "date"]
    time_grains: Annotated[list[Annotated[Grain, Field(strict=False)]], Field(min_length=1)]

    @property
    def is_ordered(self) -> bool:
        return True

    def expected_value(self, grain: Grain | None) -> str:
        """조건에 적을 값의 꼴."""
        if grain is None and self.data_type == "date":
            return "날짜(YYYY-MM-DD)"
        if grain is None:
            return (
                "시각(YYYY-MM-DD HH:MM). 날짜(YYYY-MM-DD)는 >=와 <에만 쓴다. "
                "그날부터면 >=로, 그날을 빼면 grain을 day로 적는다"
            )
        return f"{grain}에 나오는 번호" if grain.is_extracted else f"{grain}의 시작일(YYYY-MM-DD)"

    def accepts(self, value: Scalar, grain: Grain | None, op: Op) -> bool:
        """`grain`으로 묶은 값과 견줄 수 있는 값인지 본다. 같은지 볼 때는 그 값이 실제로 나올 수 있어야 한다."""
        if grain is not None and grain.is_extracted:
            return is_number(value) and (not op.is_matching or grain.has_number(value))
        pattern = r"\d{4}-\d{2}-\d{2}" + (r"([ T]\d{2}:\d{2}(:\d{2})?)?" if grain is None else "")
        if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
            return False
        try:
            moment = datetime.fromisoformat(value)
        except ValueError:
            return False
        if grain is not None:
            return not op.is_matching or grain.has_start(moment.date())
        has_time = len(value) > len("YYYY-MM-DD")
        if self.data_type == "date":
            return not has_time
        return has_time or op in (Op.GTE, Op.LT)

    @model_validator(mode="after")
    def _alias_grains_are_time_grains(self) -> Self:
        for alias in self.aliases:
            if isinstance(alias, GrainAlias) and alias.grain not in self.time_grains:
                raise ValueError(f"별칭 {alias.text}의 grain {alias.grain}이 time_grains에 없다")
        return self


class NumberDimension(_Dimension):
    aliases: list[Text]
    source: AttributeRef
    data_type: Literal["number"]
    aggregatable: bool = True

    @property
    def is_ordered(self) -> bool:
        return True

    def expected_value(self, grain: Grain | None) -> str:
        """조건에 적을 값의 꼴."""
        return "수"

    def accepts(self, value: Scalar, grain: Grain | None, op: Op) -> bool:
        return is_number(value)


class CategoryDimension(_Dimension):
    aliases: list[Text]
    source: AttributeRef | RuleRef
    data_type: Literal["string"]
    labels: Annotated[dict[bool, Text], Field(min_length=2)] | None = None

    @property
    def is_ordered(self) -> bool:
        return False

    def expected_value(self, grain: Grain | None) -> str:
        """조건에 적을 값의 꼴."""
        return "문자열" if self.labels is None else "true나 false"

    def accepts(self, value: Scalar, grain: Grain | None, op: Op) -> bool:
        return isinstance(value, str if self.labels is None else bool)


Dimension = Annotated[TimeDimension | NumberDimension | CategoryDimension, Field(discriminator="data_type")]


class Scope(_Model):
    concept: Text
    table: Text


class BusinessRule(_Model):
    id: Id
    name: Text
    description: Text
    condition: Text
    scope: Scope
    applies_when: RuleRef | None = None
    unknown_when: Text | None = None


class Comparison(_Model):
    left: Text
    operator: Literal["=", "!=", "<", "<=", ">", ">="]
    right: Text | None = None
    value: Text | int | float | None = None

    @model_validator(mode="after")
    def _one_right_side(self) -> Self:
        if (self.right is None) == (self.value is None):
            raise ValueError("right와 value 가운데 하나만 적는다")
        return self


class Condition(Comparison):
    when: Comparison | None = None
    tolerance: float | None = None


class Constraint(_Model):
    id: Id
    name: Text
    description: Text
    concept: Text
    type: Literal["completeness", "amount_consistency", "domain_validity", "temporal"]
    applies_when: RuleRef | None = None
    attributes: list[Text] = []
    required_relationships: list[Text] = []
    conditions: list[Condition] = []
    null_policy: Literal["skip_when_either_is_null", "compare_non_null_adjacent_values"] | None = None
    severity: Literal["error", "warning"]
    check: Text | None = None

    @model_validator(mode="after")
    def _only_errors_have_a_check(self) -> Self:
        if (self.check is not None) != (self.severity == "error"):
            raise ValueError("check는 error에만 적고, error에는 꼭 적는다")
        return self


class Fact(_Model):
    id: Id
    description: Text


class DomainKnowledge(_Model):
    id: Id
    name: Text
    category: Text
    description: Text
    facts: Annotated[list[Fact], Field(min_length=1)]
    applies_to: list[AttributeRef] = []
    related_terms: list[Text] = []


class Parameter(_Model):
    """규칙의 조건이 `{id}`로 받는 정수. `max_days_between`은 두 기준일 사이의 일수를 최댓값으로 삼는다."""

    id: Id
    name: Text
    description: Text
    min: int
    max_days_between: Annotated[list[Text], Field(min_length=2, max_length=2)] | None = None


class TermOption(_Model):
    label: Text
    metric: Text | None = None
    rule: Text | None = None


class ExcludedColumns(_Model):
    """`columns`에는 `<스키마>.<테이블>.<컬럼>`이나, 테이블을 통째로 뺄 때 `<스키마>.<테이블>`을 적는다."""

    id: Id
    reason: Text
    columns: Annotated[list[Text], Field(min_length=1)]


class AmbiguousTerm(_Model):
    term: Text
    question: Text
    options: Annotated[list[TermOption], Field(min_length=2)]


class DefinedTerm(_Model):
    term: Text
    description: Text


class CalculationRule(_Model):
    name: Text
    description: Text


class ReferenceDate(_Model):
    id: Id
    name: Text
    value: date
    description: Text


@dataclass(frozen=True)
class Step:
    """직접 관계 하나를 `source`에서 `target`으로 건너는 걸음. `fans_out`이면 한 행이 여러 행과 짝지어진다."""

    relationship: str
    source: str
    source_end: Column
    target: str
    target_end: Column
    fans_out: bool


class ConceptGraph:
    """직접 관계로 이은 개념들. 두 개념을 잇는 경로는 하나다(`reference_problems`가 확인한다)."""

    def __init__(self, relationships: Iterable[Relationship]) -> None:
        self._steps: dict[str, list[Step]] = {}
        for item in relationships:
            if isinstance(item.mapping, ViaMapping):
                continue
            near, far = item.mapping.source, item.mapping.target
            self._steps.setdefault(item.source, []).append(
                Step(item.id, item.source, near, item.target, far, item.type == "one_to_many")
            )
            self._steps.setdefault(item.target, []).append(
                Step(item.id, item.target, far, item.source, near, item.type == "many_to_one")
            )
        self._paths: dict[str, dict[str, list[Step]]] = {}

    def paths_from(self, start: str) -> dict[str, list[Step]]:
        """`start`에서 닿는 개념마다 건너는 걸음."""
        if start not in self._paths:
            paths: dict[str, list[Step]] = {start: []}
            queue = [start]
            for concept in queue:
                for step in self._steps.get(concept, []):
                    if step.target not in paths:
                        paths[step.target] = [*paths[concept], step]
                        queue.append(step.target)
            self._paths[start] = paths
        return self._paths[start]

    def path(self, start: str, end: str) -> list[Step]:
        return self.paths_from(start)[end]

    def fan_outs(self, start: str, end: str) -> list[str]:
        """`start`의 한 행이 여러 행으로 늘어나는 관계의 id."""
        return [step.relationship for step in self.path(start, end) if step.fans_out]


def label_of(item: Metric | Dimension) -> str:
    """안내에서 지표나 차원을 부를 이름."""
    texts = [alias for alias in item.aliases if isinstance(alias, str)]
    return texts[0] if texts else next((alias.text for alias in item.aliases if not isinstance(alias, str)), item.name)


@dataclass(frozen=True)
class Ontology:
    concepts: dict[str, Concept]
    relationships: dict[str, Relationship]
    metrics: dict[str, Metric]
    dimensions: dict[str, Dimension]
    rules: dict[str, BusinessRule]
    constraints: dict[str, Constraint]
    domain_knowledges: dict[str, DomainKnowledge]
    ambiguous_terms: dict[str, AmbiguousTerm]
    defined_terms: dict[str, DefinedTerm]
    calculation_rules: dict[str, CalculationRule]
    reference_dates: dict[str, ReferenceDate]
    parameters: dict[str, Parameter]
    excluded_columns: dict[str, ExcludedColumns]

    @cached_property
    def graph(self) -> ConceptGraph:
        return ConceptGraph(self.relationships.values())

    def base_metrics(self, metric: str) -> list[BaseMetric]:
        """비율 지표는 분자와 분모로 풀고, 나머지는 그대로 준다."""
        item = self.metrics[metric]
        ids = [item.numerator, item.denominator] if isinstance(item, RatioMetric) else [metric]
        return [base for id_ in ids if isinstance(base := self.metrics[id_], BaseMetric)]

    def rule_chain(self, rule: str) -> list[BusinessRule]:
        """규칙과, 그 규칙을 적용하기 전에 걸러 둘 규칙들."""
        item = self.rules[rule]
        chain = [item]
        while item.applies_when is not None:
            item = self.rules[item.applies_when.rule]
            chain.append(item)
        return chain

    def rule_parameters(self, rule: str) -> set[str]:
        """규칙과 그 규칙을 적용하기 전에 걸러 둘 규칙의 조건이 받는 파라미터."""
        return {name for item in self.rule_chain(rule) for name in _placeholders(item)} & self.parameters.keys()

    def metric_parameters(self, metric: str) -> set[str]:
        """지표의 `default_filters`가 받는 파라미터. 비율 지표는 분자와 분모의 것을 합친다."""
        rules = {ref.rule for base in self.base_metrics(metric) for ref in base.default_filters}
        return {name for rule in rules for name in self.rule_parameters(rule)}

    def counts_again(self, metric: BaseMetric, concept: str) -> bool:
        """중복 없이 세는 대상 하나가 `concept`의 여러 행에 이어질 수 있어, 그 값으로 나누면 여러 번 세는지 본다."""
        if metric.aggregation is not Aggregation.COUNT_DISTINCT:
            return False
        keys = {item.id: item.identity_columns for item in self.concepts.values()}
        (column,) = metric.source.columns
        for counted, key in keys.items():
            if key == (column,):
                return bool(self.graph.fan_outs(counted, concept))
        return not any(column in key and counted == concept for counted, key in keys.items())

    def null_labels(self, dimension: str) -> set[str]:
        """차원값이 NULL일 때 값으로 보는 이름들. 이어진 행이 없어 빈 값은 관계의 이름으로 부른다."""
        concept = self.dimension_concept(dimension)
        labels = [self.dimensions[dimension].null_label]
        for item in self.relationships.values():
            if any(step.relationship == item.id for step in self.graph.path(item.source, concept)):
                labels.append(item.null_label)
        return {label for label in labels if label is not None}

    def listed_values(self, dimension: str) -> list[str]:
        """원천 속성의 `value_domain`에 적힌 값. 적혀 있지 않으면 빈다."""
        source = self.dimensions[dimension].source
        if isinstance(source, RuleRef):
            return []
        return [item.value for item in self.concepts[source.concept].attribute(source.attribute).value_domain]

    def dimension_table(self, dimension: str) -> str:
        """차원의 원천 테이블. 규칙을 원천으로 쓰면 규칙의 테이블이다."""
        source = self.dimensions[dimension].source
        if isinstance(source, RuleRef):
            return self.rules[source.rule].scope.table
        return self.concepts[source.concept].attribute(source.attribute).source.table

    def dimension_concept(self, dimension: str) -> str:
        """차원이 속한 개념. 규칙을 원천으로 쓰면 규칙의 개념이다."""
        source = self.dimensions[dimension].source
        return self.rules[source.rule].scope.concept if isinstance(source, RuleRef) else source.concept

    def identifies_entity(self, dimension: str) -> bool:
        """차원이 개념의 식별자라 값 하나가 개체 하나인지 본다."""
        source = self.dimensions[dimension].source
        if isinstance(source, RuleRef):
            return False
        return self.concepts[source.concept].identity.attribute == (source.attribute,)


@dataclass(frozen=True)
class _Section:
    """`key`가 있으면 파일의 그 키 아래 목록에 항목이 있고, 없으면 파일 하나가 항목 하나다.

    `named_by_id`이면 파일 이름이 항목의 id와 같아야 한다.
    """

    files: str
    model: Any
    key: str | None = None
    id_key: str = "id"
    named_by_id: bool = False


DELIVERED_RULE = "valid_order"
ORDER_STATUS = "order_status"
DELIVERED = "delivered"
ORDER_ITEM = "order_item"
ORDER_CUSTOMER = "order_customer"
CUSTOMER = "customer"
PURCHASE_NUMBER = "purchase_number"
FIRST_PURCHASE_DATE = "first_purchase_date"
PRODUCT = "product"
AS_OF_DATE = "as_of_date"
ANALYSIS_START_DATE = "analysis_start_date"

SECTIONS = {
    "concepts": _Section("concepts/*.yaml", Concept),
    "relationships": _Section("relationships/*.yaml", Relationship),
    "metrics": _Section("metrics/*.yaml", Metric, "metrics"),
    "dimensions": _Section("dimensions/*/*.yaml", Dimension, named_by_id=True),
    "rules": _Section("business_rules/*.yaml", BusinessRule),
    "constraints": _Section("constraints/*.yaml", Constraint, "constraints"),
    "domain_knowledges": _Section("domain_knowledges/*.yaml", DomainKnowledge),
    "ambiguous_terms": _Section("glossary.yaml", AmbiguousTerm, "ambiguous_terms", "term"),
    "defined_terms": _Section("glossary.yaml", DefinedTerm, "defined_terms", "term"),
    "calculation_rules": _Section("calculation_rules.yaml", CalculationRule, "calculation_rules", "name"),
    "reference_dates": _Section("ontology.yaml", ReferenceDate, "reference_dates"),
    "parameters": _Section("ontology.yaml", Parameter, "parameters"),
    "excluded_columns": _Section("excluded_columns.yaml", ExcludedColumns, "excluded_columns"),
}


def load_ontology(root: Path = ONTOLOGY_DIR) -> Ontology:
    known = {path for section in SECTIONS.values() for path in root.glob(section.files)}
    if unknown := sorted(str(path.relative_to(root)) for path in set(root.rglob("*.y*ml")) - known):
        raise ValueError(f"읽는 곳이 없는 파일: {unknown}")
    ontology = Ontology(**{name: _read(root, section) for name, section in SECTIONS.items()})
    if problems := list(reference_problems(ontology, root.parent / "sql" / "checks")):
        raise ValueError("\n".join(problems))
    if misplaced := list(_misplaced_dimensions(ontology, root)):
        raise ValueError("\n".join(misplaced))
    return ontology


def _misplaced_dimensions(ontology: Ontology, root: Path) -> Iterator[str]:
    for id_ in ontology.dimensions:
        path = Path("dimensions", ontology.dimension_concept(id_), f"{id_}.yaml")
        if not (root / path).exists():
            yield f"차원 {id_}의 파일은 {path.as_posix()}에 둔다"


def _read(root: Path, section: _Section) -> dict[str, Any]:
    adapter = TypeAdapter(section.model)
    keys = {other.key for other in SECTIONS.values() if other.key and other.files == section.files}
    items = {}
    for path in sorted(root.glob(section.files)):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if section.key and (not isinstance(doc, dict) or doc.keys() != keys):
            raise ValueError(f"{path.name}: 맨 위 키는 {sorted(keys)}다")
        for entry in doc[section.key] if section.key else [doc]:
            try:
                item = adapter.validate_python(entry)
            except ValueError as error:
                raise ValueError(f"{path.name}: {error}") from error
            id_ = getattr(item, section.id_key)
            if section.named_by_id and path.stem != id_:
                raise ValueError(f"{path.name}: 파일 이름이 id {id_}와 다르다")
            if id_ in items:
                raise ValueError(f"{path.name}: 중복 id {id_}")
            items[id_] = item
    return items


def params_problems(owner: str, params: Params, expected: set[str], ontology: Ontology) -> Iterator[str]:
    """`owner`에 적은 파라미터 값이 받을 이름과 맞고 정의된 범위 안에 있는지 본다."""
    for name in sorted(expected - params.keys()):
        yield f"{owner}: 파라미터 {name}의 값이 없다"
    for name in sorted(params.keys() - expected):
        yield f"{owner}: 받지 않는 파라미터 {name}"
    for name in sorted(expected & params.keys()):
        item = ontology.parameters[name]
        if params[name] < item.min:
            yield f"{owner}: {name}은 {item.min} 이상이다"
        if item.max_days_between is not None:
            start, end = (ontology.reference_dates[id_].value for id_ in item.max_days_between)
            if params[name] > (end - start).days:
                yield f"{owner}: {name}은 {(end - start).days} 이하다"


def reference_problems(ontology: Ontology, checks: Path) -> Iterator[str]:
    """가리킨 이름, 관계와 규칙의 연결, 파라미터 값을 차례로 본다. 앞에서 걸리면 뒤는 보지 않는다."""
    yield from (
        list(_missing_references(ontology, checks))
        or list(_connection_problems(ontology))
        or list(_parameter_problems(ontology))
    )


def _connection_problems(ontology: Ontology) -> Iterator[str]:
    for id_ in ontology.rules:
        if _in_rule_cycle(id_, ontology):
            yield f"{id_}: applies_when이 자기 자신으로 돌아온다"
    for item in ontology.relationships.values():
        yield from _via_problems(item, ontology.relationships)
    first = next(iter(ontology.concepts))
    if apart := sorted(ontology.concepts.keys() - ontology.graph.paths_from(first).keys()):
        yield f"{first}에서 직접 관계로 닿지 않는 개념: {apart}"
    for id_, dimension in ontology.dimensions.items():
        concept = ontology.dimension_concept(id_)
        if others := [other for other in dimension.group_with if ontology.dimension_concept(other) != concept]:
            yield f"{id_}: group_with에 다른 개념의 차원이 있다: {others}"
    direct = [id_ for id_, item in ontology.relationships.items() if isinstance(item.mapping, DirectMapping)]
    if not apart and len(direct) >= len(ontology.concepts):
        yield f"직접 관계에 고리가 있어 두 개념을 잇는 경로가 여럿이다: {sorted(direct)}"


def _in_rule_cycle(rule: str, ontology: Ontology) -> bool:
    seen: set[str] = set()
    ref = ontology.rules[rule].applies_when
    while ref is not None and ref.rule not in seen:
        seen.add(ref.rule)
        ref = ontology.rules[ref.rule].applies_when
    return rule in seen


def _parameter_problems(ontology: Ontology) -> Iterator[str]:
    for id_, item in ontology.metrics.items():
        for alias in item.aliases:
            if isinstance(alias, ParameterAlias):
                owner = f"{id_} 별칭 {alias.text}"
                yield from params_problems(owner, alias.params, ontology.metric_parameters(id_), ontology)
    users = [
        *((item.id, item.source) for item in ontology.dimensions.values()),
        *((item.id, item.applies_when) for item in ontology.constraints.values()),
    ]
    for id_, ref in users:
        if isinstance(ref, RuleRef) and ontology.rule_parameters(ref.rule):
            yield f"{id_}: 파라미터를 받는 규칙 {ref.rule}은 값을 줄 곳이 없다"


def _missing_references(ontology: Ontology, checks: Path) -> Iterator[str]:
    yield from _missing_in_concepts(ontology)
    yield from _missing_in_metrics(ontology)
    yield from _missing_in_dimensions(ontology)
    yield from _missing_in_rules(ontology)
    yield from _missing_in_constraints(ontology, checks)
    yield from _missing_in_terms(ontology)
    yield from _missing_in_code(ontology)


def _missing(owner: str, names: Iterable[str], known: Container[str]) -> Iterator[str]:
    for name in names:
        if name not in known:
            yield f"{owner}: 없는 이름 {name}"


def _attributes(concept: str, ontology: Ontology) -> dict[str, Attribute]:
    item = ontology.concepts.get(concept)
    return {} if item is None else {attribute.id: attribute for attribute in item.attributes}


def _missing_attributes(owner: str, concept: str, names: Iterable[str], ontology: Ontology) -> Iterator[str]:
    yield from _missing(owner, [concept], ontology.concepts)
    yield from _missing(owner, names, _attributes(concept, ontology))


def _missing_in_concepts(ontology: Ontology) -> Iterator[str]:
    for id_, item in ontology.concepts.items():
        if len(_attributes(id_, ontology)) != len(item.attributes):
            yield f"{id_}: 속성 id가 겹친다"
        yield from _missing_attributes(id_, id_, item.identity.attribute, ontology)
    for id_, item in ontology.relationships.items():
        yield from _missing(id_, [item.source, item.target], ontology.concepts)
        if isinstance(item.mapping, ViaMapping):
            yield from _missing(id_, [ref.relationship for ref in item.mapping.via], ontology.relationships)
    for id_, item in ontology.domain_knowledges.items():
        for ref in item.applies_to:
            yield from _missing_attributes(id_, ref.concept, [ref.attribute], ontology)


def _missing_in_metrics(ontology: Ontology) -> Iterator[str]:
    base_metrics = {id_ for id_, item in ontology.metrics.items() if isinstance(item, BaseMetric)}
    for id_, item in ontology.metrics.items():
        if isinstance(item, BaseMetric):
            yield from _missing_attributes(id_, item.grain.concept, item.grain.attribute, ontology)
            yield from _missing(id_, [ref.rule for ref in item.default_filters], ontology.rules)
            times = {ref for ref, dimension in ontology.dimensions.items() if isinstance(dimension, TimeDimension)}
            yield from _missing(id_, [item.default_time_dimension] if item.default_time_dimension else [], times)
        else:
            yield from _missing(id_, [item.numerator, item.denominator], base_metrics)


def _missing_in_dimensions(ontology: Ontology) -> Iterator[str]:
    for id_, item in ontology.dimensions.items():
        if isinstance(item.source, RuleRef):
            yield from _missing(id_, [item.source.rule], ontology.rules)
            boolean = True
        else:
            yield from _missing_attributes(id_, item.source.concept, [item.source.attribute], ontology)
            attribute = _attributes(item.source.concept, ontology).get(item.source.attribute)
            boolean = attribute is not None and attribute.data_type == "boolean"
        labels = item.labels if isinstance(item, CategoryDimension) else None
        if (labels or {}).keys() != ({True, False} if boolean else set()):
            yield f"{id_}: labels는 참·거짓 차원에만, true와 false를 모두 적는다"
        yield from _missing(id_, [note.metric for note in item.result_notes], ontology.metrics)
        yield from _missing(id_, item.group_with, ontology.dimensions)


def _missing_in_rules(ontology: Ontology) -> Iterator[str]:
    for id_, item in ontology.rules.items():
        yield from _missing(id_, [item.scope.concept], ontology.concepts)
        yield from _missing(id_, _placeholders(item), ontology.reference_dates | ontology.parameters)
        if item.applies_when is not None:
            yield from _missing(id_, [item.applies_when.rule], ontology.rules)
    for id_, item in ontology.parameters.items():
        yield from _missing(id_, item.max_days_between or [], ontology.reference_dates)
        if id_ in ontology.reference_dates:
            yield f"{id_}: 기준일과 id가 겹친다"


def _missing_in_constraints(ontology: Ontology, checks: Path) -> Iterator[str]:
    for id_, item in ontology.constraints.items():
        yield from _missing(id_, [item.concept], ontology.concepts)
        linked = {
            f"{concept}.{name}"
            for concept, steps in ontology.graph.paths_from(item.concept).items()
            if steps and not any(step.fans_out for step in steps)
            for name in _attributes(concept, ontology)
        }
        names = _attributes(item.concept, ontology).keys() | ontology.metrics.keys() | linked
        yield from _missing(id_, item.attributes, names)
        yield from _missing(id_, item.required_relationships, ontology.relationships)
        for condition in item.conditions:
            for side in (condition, condition.when):
                if side is not None:
                    yield from _missing(id_, [name for name in (side.left, side.right) if name is not None], names)
        if item.applies_when is not None:
            yield from _missing(id_, [item.applies_when.rule], ontology.rules)
        if item.check is not None and not (checks / f"{item.check}.sql").exists():
            yield f"{id_}: sql/checks에 {item.check}.sql이 없다"


def _missing_in_terms(ontology: Ontology) -> Iterator[str]:
    options = [option for term in ontology.ambiguous_terms.values() for option in term.options]
    yield from _missing("glossary", [o.metric for o in options if o.metric is not None], ontology.metrics)
    yield from _missing("glossary", [o.rule for o in options if o.rule is not None], ontology.rules)
    aliases = [
        alias if isinstance(alias, str) else alias.text
        for item in [*ontology.metrics.values(), *ontology.dimensions.values()]
        for alias in item.aliases
    ]
    dimension_of = {
        (item.source.concept, item.source.attribute): id_
        for id_, item in ontology.dimensions.items() if isinstance(item.source, AttributeRef)
    }
    for concept in ontology.concepts.values():
        for attribute in concept.attributes:
            aliases.extend(attribute.aliases)
            if attribute.aliases and (dimension := dimension_of.get((concept.id, attribute.id))):
                yield f"{concept.id}.{attribute.id}의 별칭은 차원 {dimension}에 적는다"
    for name, count in Counter([*aliases, *ontology.ambiguous_terms, *ontology.defined_terms]).items():
        if count > 1:
            yield f"별칭 {name}이 {count}곳에 있다"


def _missing_in_code(ontology: Ontology) -> Iterator[str]:
    """코드가 이름으로 가리키는 항목이 있고, 배송 완료 규칙의 조건이 그 상태를 고르는지 본다."""
    yield from _missing("코드", [DELIVERED_RULE], ontology.rules)
    yield from _missing("코드", [ORDER_STATUS, PURCHASE_NUMBER, FIRST_PURCHASE_DATE], ontology.dimensions)
    yield from _missing("코드", [ORDER_ITEM, ORDER_CUSTOMER, CUSTOMER], ontology.concepts)
    yield from _missing("코드", [AS_OF_DATE, ANALYSIS_START_DATE], ontology.reference_dates)
    rule = ontology.rules.get(DELIVERED_RULE)
    if rule is not None and f"'{DELIVERED}'" not in rule.condition:
        yield f"코드: {DELIVERED_RULE}의 조건에 없는 이름 {DELIVERED}"


def _placeholders(rule: BusinessRule) -> list[str]:
    return re.findall(r"\{(\w+)\}", rule.condition)


def _via_problems(item: Relationship, relationships: dict[str, Relationship]) -> Iterator[str]:
    if not isinstance(item.mapping, ViaMapping):
        return
    steps = [relationships[ref.relationship] for ref in item.mapping.via]
    if [item.source, *(step.target for step in steps)] != [*(step.source for step in steps), item.target]:
        yield f"{item.id}: via의 관계가 source에서 target까지 이어지지 않는다"
    if item.type != chained_type([step.type for step in steps]):
        yield f"{item.id}: type이 via의 관계들을 이은 결과와 다르다"


def chained_type(types: Iterable[str]) -> str:
    sides = [type_.split("_to_") for type_ in types]
    return "_to_".join("many" if "many" in [side[end] for side in sides] else "one" for end in (0, 1))
