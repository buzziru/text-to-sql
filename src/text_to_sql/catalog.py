"""온톨로지를 LLM에 넘길 글로 옮긴다."""

from collections.abc import Iterator, Mapping

import duckdb
import yaml
from pydantic import BaseModel

from text_to_sql.ontology import BaseMetric, Column, Dimension, Ontology, RatioMetric, RuleRef

type Source = tuple[str, str | None]
type Values = Mapping[str, list[str]]

MOST_VALUES = 100

_INSTRUCTIONS = """\
브라질 이커머스 Olist의 데이터에 대한 한국어 질문을 받아 JSON 하나로 응답한다. SQL은 쓰지 않는다.
컴파일러가 `answer`의 `ir`을 SQL로 바꿔 실행한다. 응답의 모양은 응답 스키마를 따른다.

- `answer`: 질문의 뜻이 하나로 정해지고 아래 온톨로지의 지표와 차원으로 적을 수 있을 때.
- `clarify`: 뜻이 갈리는 말이 있을 때. "되물을 말"에 있는 말은 `source: glossary`로 그 말만 적는다. 그 밖에
  뜻을 짐작해야 하는 말은 `source: new`로 질문과 선택지를 적는다.
  질문의 나머지 부분이 뜻을 정해 주면 되묻지 않는다.
- `reject`: 묻는 것이 데이터나 온톨로지에 없거나 IR로 적을 수 없을 때.

지킬 것:

- `id`에는 온톨로지에 있는 id만 적는다. 별칭으로 항목을 찾는다. 별칭에 `grain`이나 파라미터 값이 붙어
  있으면 그것도 적는다.
- 질문에 없는 조건, 정렬, 행 수를 더하지 않는다. 질문에 있는 조건은 빠뜨리지 않는다.
- 지표의 `default_filters`는 컴파일러가 건다. IR의 `filters`에 다시 적지 않는다.
- 필터의 값은 "차원의 값"에 적힌 표기 그대로 쓴다. 값이 많아 목록을 뺀 차원은 `refers_to`의 설명에 적힌 표기를 따른다.
- `labels`가 있는 차원의 값은 이름이 아니라 `true`나 `false`로 적는다.
- 값이 비어 있는 행은 차원의 `null_labels`에 있는 이름을 값으로 적어 고른다.
- JSON 말고 다른 글은 쓰지 않는다.
"""


def _attributes_of(table: str, column: str, grain: str, ontology: Ontology) -> list[Source]:
    """컬럼과 이름이 같은 개념 속성. 여럿이면 테이블까지 같은 것, 지표의 grain 개념에 있는 것 순으로 고른다."""
    same = [
        (concept.id, attribute)
        for concept in ontology.concepts.values()
        for attribute in concept.attributes
        if attribute.source.column == column
    ]
    exact = [(id_, a) for id_, a in same if a.source.table == table]
    in_grain = [(id_, a) for id_, a in same if id_ == grain]
    return [(f"{id_}.{a.id}", a.description) for id_, a in exact or in_grain or same]


def sources(item: Dimension | BaseMetric | RatioMetric, ontology: Ontology) -> Iterator[Source]:
    """원천 속성이나 규칙, 비율의 분자와 분모, 기본 조건의 규칙을 이름과 설명으로 낸다."""
    if isinstance(item, RatioMetric):
        for part in (item.numerator, item.denominator):
            yield part, ontology.metrics[part].description
    elif isinstance(item, BaseMetric):
        for column in item.source.columns:
            found = _attributes_of(item.source.table, column, item.grain.concept, ontology)
            yield from found or [(f"{item.source.table}.{column}", "이어진 속성을 찾지 못함")]
        for ref in item.default_filters:
            yield ref.rule, ontology.rules[ref.rule].description
    elif isinstance(item.source, RuleRef):
        yield item.source.rule, ontology.rules[item.source.rule].description
    else:
        attribute = ontology.concepts[item.source.concept].attribute(item.source.attribute)
        yield f"{item.source.concept}.{attribute.id}", attribute.description


def _listable(ontology: Ontology) -> dict[str, Column]:
    return {
        id_: ontology.concepts[item.source.concept].attribute(item.source.attribute).source
        for id_, item in ontology.dimensions.items()
        if item.data_type == "string" and not isinstance(item.source, RuleRef)
    }


def dimension_values(con: duckdb.DuckDBPyConnection, ontology: Ontology) -> dict[str, list[str]]:
    """문자열 차원이 DB에서 갖는 값. 값이 `MOST_VALUES`개를 넘는 차원은 뺀다."""
    found = {}
    for id_, source in _listable(ontology).items():
        rows = con.execute(
            f"SELECT DISTINCT {source.column} FROM {source.table} WHERE {source.column} IS NOT NULL "
            f"ORDER BY 1 LIMIT {MOST_VALUES + 1}"
        ).fetchall()
        if len(rows) <= MOST_VALUES:
            found[id_] = [value for (value,) in rows]
    return found


def system_prompt(ontology: Ontology, values: Values) -> str:
    """질문을 응답으로 옮기는 지시와 온톨로지. 같은 온톨로지와 값에서는 늘 같은 글이 나온다."""
    sections = {
        "지표": [_with_sources(item, ontology) for item in ontology.metrics.values()],
        "차원": [
            _with_sources(item, ontology) | {"null_labels": sorted(ontology.null_labels(id_))}
            for id_, item in ontology.dimensions.items()
        ],
        "차원의 값": dict(values) | {id_: "값이 많아 목록을 뺐다" for id_ in _listable(ontology) if id_ not in values},
        "업무 규칙": [_plain(item, "condition", "scope") for item in ontology.rules.values()],
        "개체": [_plain(item, "identity", "attributes") for item in ontology.concepts.values()],
        "파라미터": [_plain(item) for item in ontology.parameters.values()],
        "기준일": [_plain(item) for item in ontology.reference_dates.values()],
        "되물을 말": [_plain(item) for item in ontology.ambiguous_terms.values()],
        "뜻을 정한 말": [_plain(item) for item in ontology.defined_terms.values()],
        "분석에 쓰지 않는 컬럼": [_plain(item) for item in ontology.excluded_columns.values()],
    }
    return "\n".join([_INSTRUCTIONS, *(f"## {title}\n\n{_yaml(body)}" for title, body in sections.items())])


def _with_sources(item: Dimension | BaseMetric | RatioMetric, ontology: Ontology) -> dict[str, object]:
    refers_to = {name: (text or "").strip() for name, text in sources(item, ontology)}
    return _plain(item, "source", "null_label") | {"refers_to": refers_to}


def _plain(item: BaseModel, *without: str) -> dict[str, object]:
    dumped = item.model_dump(mode="json", exclude=set(without), exclude_none=True, exclude_defaults=True)
    return {key: value.strip() if isinstance(value, str) else value for key, value in dumped.items()}


def _yaml(body: object) -> str:
    return yaml.safe_dump(body, allow_unicode=True, sort_keys=False, width=1000)
