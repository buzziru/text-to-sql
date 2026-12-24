"""온톨로지 YAML을 형식 모델로 검사하고 id로 찾는 사전으로 읽는다.

파일 하나의 형식은 모델이, 파일 사이의 참조는 `reference_problems`가 본다. 둘 중 하나라도
어긋나면 `load_ontology`가 실패한다. 각 키의 뜻은 `ontology/CLAUDE.md`에 있다.
"""

import re
from collections import Counter
from collections.abc import Container, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from text_to_sql.config import ONTOLOGY_DIR
from text_to_sql.values import Grain, Params

Text = Annotated[str, Field(min_length=1)]
Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")]
ConceptName = Annotated[str, Field(pattern=r"^([A-Z][a-z0-9]*)+$")]
Names = Annotated[list[Text], Field(min_length=1)]
DataType = Literal["string", "number", "timestamp", "date", "boolean"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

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
    attribute: Text | Names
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


class Concept(_Model):
    id: Id
    name: ConceptName
    description: Text
    aliases: list[Text]
    identity: Identity
    attributes: Annotated[list[Attribute], Field(min_length=1)]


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
    attribute: Text | Names


class MetricSource(_Model):
    table: Text
    column: Text | Annotated[list[Text], Field(min_length=2, max_length=2)]
    operation: Literal["add", "days_between", "hours_between"] | None = None

    @model_validator(mode="after")
    def _operation_needs_two_columns(self) -> Self:
        if isinstance(self.column, list) != (self.operation is not None):
            raise ValueError("operation은 column이 둘일 때만, 둘이면 꼭 적는다")
        return self


class ParameterAlias(_Model):
    text: Text
    params: Annotated[Params, Field(min_length=1)]


class _Metric(_Model):
    id: Id
    name: Text
    description: Text
    aliases: list[Text | ParameterAlias]


class BaseMetric(_Metric):
    aggregation: Literal["SUM", "COUNT", "COUNT_DISTINCT", "AVG", "MEDIAN"]
    grain: MetricGrain
    source: MetricSource
    default_filters: list[RuleRef]


class RatioMetric(_Metric):
    aggregation: Literal["RATIO"]
    numerator: Text
    denominator: Text


class AttributeRef(_Model):
    concept: Text
    attribute: Text


class GrainAlias(_Model):
    text: Text
    grain: Annotated[Grain, Field(strict=False)]


class ResultNote(_Model):
    metric: Text
    text: Text


class Dimension(_Model):
    id: Id
    name: Text
    description: Text | None = None
    aliases: list[Text | GrainAlias]
    source: AttributeRef | RuleRef
    data_type: DataType
    aggregatable: bool = True
    time_grains: list[Annotated[Grain, Field(strict=False)]] = []
    labels: Annotated[dict[bool, Text], Field(min_length=2)] | None = None
    null_label: Text | None = None
    result_notes: list[ResultNote] = []
    group_with: list[Text] = []

    @model_validator(mode="after")
    def _alias_grains_are_time_grains(self) -> Self:
        for alias in self.aliases:
            if isinstance(alias, GrainAlias) and alias.grain not in self.time_grains:
                raise ValueError(f"별칭 {alias.text}의 grain {alias.grain}이 time_grains에 없다")
        return self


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


class ReferenceDate(_Model):
    id: Id
    name: Text
    value: date
    description: Text


@dataclass(frozen=True)
class Ontology:
    concepts: dict[str, dict]
    relationships: dict[str, dict]
    metrics: dict[str, dict]
    dimensions: dict[str, dict]
    rules: dict[str, dict]
    constraints: dict[str, dict]
    domain_knowledges: dict[str, dict]
    ambiguous_terms: dict[str, dict]
    reference_dates: dict[str, dict]
    parameters: dict[str, dict]
    excluded_columns: dict[str, dict]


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


Metric = Annotated[BaseMetric | RatioMetric, Field(discriminator="aggregation")]
SECTIONS = {
    "concepts": _Section("concepts/*.yaml", Concept),
    "relationships": _Section("relationships/*.yaml", Relationship),
    "metrics": _Section("metrics/*.yaml", Metric, "metrics"),
    "dimensions": _Section("dimensions/*/*.yaml", Dimension, named_by_id=True),
    "rules": _Section("business_rules/*.yaml", BusinessRule),
    "constraints": _Section("constraints/*.yaml", Constraint, "constraints"),
    "domain_knowledges": _Section("domain_knowledges/*.yaml", DomainKnowledge),
    "ambiguous_terms": _Section("glossary.yaml", AmbiguousTerm, "ambiguous_terms", "term"),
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
    for id_, dimension in ontology.dimensions.items():
        source = dimension["source"]
        concept = source["concept"] if "concept" in source else ontology.rules[source["rule"]]["scope"]["concept"]
        path = Path("dimensions", concept, f"{id_}.yaml")
        if not (root / path).exists():
            yield f"차원 {id_}의 파일은 {path.as_posix()}에 둔다"


def _read(root: Path, section: _Section) -> dict[str, dict]:
    adapter = TypeAdapter(section.model)
    keys = {other.key for other in SECTIONS.values() if other.key and other.files == section.files}
    items = {}
    for path in sorted(root.glob(section.files)):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if section.key and (not isinstance(doc, dict) or doc.keys() != keys):
            raise ValueError(f"{path.name}: 맨 위 키는 {sorted(keys)}다")
        for item in doc[section.key] if section.key else [doc]:
            try:
                adapter.validate_python(item)
            except ValueError as error:
                raise ValueError(f"{path.name}: {error}") from error
            if section.named_by_id and path.stem != item[section.id_key]:
                raise ValueError(f"{path.name}: 파일 이름이 id {item[section.id_key]}와 다르다")
            if item[section.id_key] in items:
                raise ValueError(f"{path.name}: 중복 id {item[section.id_key]}")
            items[item[section.id_key]] = item
    return items


def rule_parameters(rule: str, ontology: Ontology) -> set[str]:
    """규칙과 그 규칙을 적용하기 전에 걸러 둘 규칙의 조건이 받는 파라미터."""
    item = ontology.rules[rule]
    names = set(re.findall(r"\{(\w+)\}", item["condition"])) & ontology.parameters.keys()
    if "applies_when" in item:
        names |= rule_parameters(item["applies_when"]["rule"], ontology)
    return names


def metric_parameters(metric: str, ontology: Ontology) -> set[str]:
    """지표의 `default_filters`가 받는 파라미터. 비율 지표는 분자와 분모의 것을 합친다."""
    item = ontology.metrics[metric]
    if item["aggregation"] == "RATIO":
        return metric_parameters(item["numerator"], ontology) | metric_parameters(item["denominator"], ontology)
    return {name for entry in item["default_filters"] for name in rule_parameters(entry["rule"], ontology)}


def params_problems(owner: str, params: Params, expected: set[str], ontology: Ontology) -> Iterator[str]:
    """`owner`에 적은 파라미터 값이 받을 이름과 맞고 정의된 범위 안에 있는지 본다."""
    for name in sorted(expected - params.keys()):
        yield f"{owner}: 파라미터 {name}의 값이 없다"
    for name in sorted(params.keys() - expected):
        yield f"{owner}: 받지 않는 파라미터 {name}"
    for name in sorted(expected & params.keys()):
        item = ontology.parameters[name]
        if params[name] < item["min"]:
            yield f"{owner}: {name}은 {item['min']} 이상이다"
        if "max_days_between" in item:
            start, end = (ontology.reference_dates[id_]["value"] for id_ in item["max_days_between"])
            if params[name] > (end - start).days:
                yield f"{owner}: {name}은 {(end - start).days} 이하다"


def reference_problems(ontology: Ontology, checks: Path) -> Iterator[str]:
    problems = list(_missing_references(ontology, checks))
    yield from problems or _parameter_problems(ontology)


def _parameter_problems(ontology: Ontology) -> Iterator[str]:
    for id_, item in ontology.metrics.items():
        for alias in item["aliases"]:
            if isinstance(alias, dict):
                owner = f"{id_} 별칭 {alias['text']}"
                yield from params_problems(owner, alias["params"], metric_parameters(id_, ontology), ontology)
    users = {**ontology.dimensions, **ontology.constraints}
    for id_, item in users.items():
        for ref in (item.get("source", {}), item.get("applies_when", {})):
            if "rule" in ref and rule_parameters(ref["rule"], ontology):
                yield f"{id_}: 파라미터를 받는 규칙 {ref['rule']}은 값을 줄 곳이 없다"


def _missing_references(ontology: Ontology, checks: Path) -> Iterator[str]:
    attributes = {id_: {a["id"]: a for a in item["attributes"]} for id_, item in ontology.concepts.items()}
    base_metrics = {id_ for id_, item in ontology.metrics.items() if item["aggregation"] != "RATIO"}

    def missing(owner: str, names: str | list[str], known: Container[str]) -> Iterator[str]:
        for name in _as_list(names):
            if name not in known:
                yield f"{owner}: 없는 이름 {name}"

    def missing_attributes(owner: str, concept: str, names: str | list[str]) -> Iterator[str]:
        yield from missing(owner, concept, attributes)
        yield from missing(owner, names, attributes.get(concept, {}))

    for id_, item in ontology.concepts.items():
        if len(attributes[id_]) != len(item["attributes"]):
            yield f"{id_}: 속성 id가 겹친다"
        yield from missing(id_, item["identity"]["attribute"], attributes[id_])

    for id_, item in ontology.relationships.items():
        yield from missing(id_, [item["source"], item["target"]], attributes)
        yield from _via_problems(item, ontology.relationships)

    for id_, item in ontology.metrics.items():
        if id_ in base_metrics:
            yield from missing_attributes(id_, item["grain"]["concept"], item["grain"]["attribute"])
            yield from missing(id_, [ref["rule"] for ref in item["default_filters"]], ontology.rules)
        else:
            yield from missing(id_, [item["numerator"], item["denominator"]], base_metrics)

    for id_, item in ontology.dimensions.items():
        source = item["source"]
        if "rule" in source:
            yield from missing(id_, source["rule"], ontology.rules)
            boolean = True
        else:
            yield from missing_attributes(id_, source["concept"], source["attribute"])
            attribute = attributes.get(source["concept"], {}).get(source["attribute"], {})
            boolean = attribute.get("data_type") == "boolean"
        if item.get("labels", {}).keys() != ({True, False} if boolean else set()):
            yield f"{id_}: labels는 참·거짓 차원에만, true와 false를 모두 적는다"
        yield from missing(id_, [note["metric"] for note in item.get("result_notes", [])], ontology.metrics)
        yield from missing(id_, item.get("group_with", []), ontology.dimensions)

    for id_, item in ontology.rules.items():
        yield from missing(id_, item["scope"]["concept"], attributes)
        placeholders = re.findall(r"\{(\w+)\}", item["condition"])
        yield from missing(id_, placeholders, ontology.reference_dates | ontology.parameters)
        if "applies_when" in item:
            yield from missing(id_, item["applies_when"]["rule"], ontology.rules)

    for id_, item in ontology.parameters.items():
        yield from missing(id_, item.get("max_days_between", []), ontology.reference_dates)
        if id_ in ontology.reference_dates:
            yield f"{id_}: 기준일과 id가 겹친다"

    for id_, item in ontology.constraints.items():
        yield from missing(id_, item["concept"], attributes)
        names = attributes.get(item["concept"], {}).keys() | ontology.metrics.keys()
        yield from missing(id_, item.get("attributes", []), names)
        yield from missing(id_, item.get("required_relationships", []), ontology.relationships)
        for condition in item.get("conditions", []):
            for side in (condition, condition.get("when", {})):
                yield from missing(id_, [side[key] for key in ("left", "right") if key in side], names)
        if "applies_when" in item:
            yield from missing(id_, item["applies_when"]["rule"], ontology.rules)
        if "check" in item and not (checks / f"{item['check']}.sql").exists():
            yield f"{id_}: sql/checks에 {item['check']}.sql이 없다"

    for id_, item in ontology.domain_knowledges.items():
        for ref in item.get("applies_to", []):
            yield from missing_attributes(id_, ref["concept"], ref["attribute"])

    options = [option for term in ontology.ambiguous_terms.values() for option in term["options"]]
    yield from missing("glossary", [option["metric"] for option in options if "metric" in option], ontology.metrics)
    yield from missing("glossary", [option["rule"] for option in options if "rule" in option], ontology.rules)

    names = [
        alias["text"] if isinstance(alias, dict) else alias
        for item in [*ontology.metrics.values(), *ontology.dimensions.values()]
        for alias in item["aliases"]
    ]
    for name, count in Counter([*names, *ontology.ambiguous_terms]).items():
        if count > 1:
            yield f"별칭 {name}이 {count}곳에 있다"


def _via_problems(item: dict, relationships: dict[str, dict]) -> Iterator[str]:
    ids = [step["relationship"] for step in item["mapping"].get("via", [])]
    if not ids:
        return
    if unknown := [id_ for id_ in ids if id_ not in relationships]:
        yield f"{item['id']}: 없는 이름 {unknown}"
        return
    steps = [relationships[id_] for id_ in ids]
    if [item["source"], *(step["target"] for step in steps)] != [*(step["source"] for step in steps), item["target"]]:
        yield f"{item['id']}: via의 관계가 source에서 target까지 이어지지 않는다"
    if item["type"] != chained_type([step["type"] for step in steps]):
        yield f"{item['id']}: type이 via의 관계들을 이은 결과와 다르다"


def chained_type(types: list[str]) -> str:
    sides = [type_.split("_to_") for type_ in types]
    return "_to_".join("many" if "many" in [side[end] for side in sides] else "one" for end in (0, 1))


def _as_list(value: str | list[str]) -> list[str]:
    return value if isinstance(value, list) else [value]
