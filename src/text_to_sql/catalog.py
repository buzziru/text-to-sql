"""온톨로지를 LLM에 넘길 글로 옮긴다."""

from collections.abc import Iterator, Mapping, Sequence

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
"""

_UNCLEAR = """\
- `clarify`: 뜻이 갈리는 말이 있을 때. "되물을 말"에 있는 말은 `source: glossary`로 그 말만 적는다. 그 밖에
  뜻을 짐작해야 하는 말은 `source: new`로 질문과 선택지를 적는다.
  질문의 나머지 부분이 뜻을 정해 주면 되묻지 않는다.
"""

_RULES = """\
- `reject`: 묻는 것이 데이터나 온톨로지에 없거나 IR로 적을 수 없을 때. 한 표에 놓을 지표들이 서로 다른
  차원으로 나뉘거나 조건이 다른 것은 거절할 까닭이 아니다. 지표마다 `split_by`와 `filters`로 적는다.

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

_USING_DEFINITIONS = """\

정의를 쓰는 방법:

- 정의는 질문이 말하지 않은 것을 채운다. 질문이 기간, 대상, 계산 방법을 직접 말하면 정의보다 질문을 따른다.
- 질문이 정의된 말을 이름으로만 쓴 것은 다른 기준을 말한 것이 아니므로 정의대로 센다. 질문이 그 말의 뜻을 다르게
  정하면 질문의 뜻으로 계산하고, 결과에 정의된 이름을 붙이지 않는다.
- 묻는 것이 데이터에 없으면 뜻이 비슷한 다른 값으로 바꿔 답하지 않고 거절한다.
"""

_SQL_INSTRUCTIONS = """\
브라질 이커머스 Olist의 데이터에 대한 한국어 질문을 받아 JSON 하나로 응답한다. `answer`의 `sql`은 DuckDB에서
그대로 실행한다. 응답의 모양은 응답 스키마를 따른다.

- `answer`: 질문의 뜻이 하나로 정해지고 아래 테이블로 구할 수 있을 때.
"""

_SCHEMA_UNCLEAR = """\
- `clarify`: 뜻이 갈려 짐작해야 하는 말이 있을 때. 그 말을 `source: new`로 적고 질문과 선택지를 적는다. 질문의
  나머지 부분이 뜻을 정해 주면 되묻지 않는다.
"""

_SQL_RULES = """\
- `reject`: 묻는 것이 데이터에 없을 때.

지킬 것:

- `SELECT` 문 하나만 쓴다. 아래 테이블만 읽는다.
- 질문에 없는 조건이나 행 수를 더하지 않는다. 질문에 있는 조건은 빠뜨리지 않는다.
- JSON 말고 다른 글은 쓰지 않는다.

결과 표의 꼴:

- 열은 묶는 기준, 지표 순서로 둔다. 순위를 물으면 순위를 정한 값도 낸다. 값이 같으면 묶는 기준의 오름차순으로 가린다.
- 기간으로 묶으면 그 기간이 시작하는 날짜를 낸다. 시간대는 0부터 23까지의 수다. 첫 기간과 마지막 기간 사이에 행이
  없는 기간이 있으면 개수와 합을 0으로 낸다. 그 밖의 묶는 기준은 집계할 행이 없는 값과 조합을 내지 않는다.
- 비율은 0부터 1까지의 수로 낸다. 값을 반올림하지 않는다.
- 참거짓은 차원의 정의에 이름이 있으면 그 이름으로, 없으면 `true`와 `false`로 적는다. 구간은 `2 미만`,
  `2 이상 4 미만`, `4 이상`처럼 적는다. 요일은 `월요일`처럼 적고, 두 곳이 같은지로 묶으면 `같은 도시`와
  `다른 도시`처럼 적는다.
- 합계 행은 질문이 합계나 전체를 함께 달라고 할 때만 낸다. 맨 끝에 두고 묶는 기준을 NULL로 둔다.
"""

_DEFINED_RULES = """\
- 지표의 `default_filters`는 기본으로 거는 조건이다.
- 차원에 `group_with`가 있으면 그 차원도 묶는 기준에 넣는다. 비어 있는 차원값도 한 행으로 내고, 차원의
  `null_labels`에 있는 이름으로 적는다. 이름이 없으면 NULL로 둔다.
- 이동평균은 앞선 기간이 다 차지 않으면 비운다.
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
    return _join([_INSTRUCTIONS + _UNCLEAR + _RULES + _USING_DEFINITIONS], _definitions(ontology, values))


def schema_prompt(tables: Sequence[str]) -> str:
    """기준선에 주는 글. 테이블 구조와 결과 표의 꼴만 있고 온톨로지에서 온 것은 없다."""
    return _join([_SQL_INSTRUCTIONS + _SCHEMA_UNCLEAR + _SQL_RULES, _tables(tables)], {})


def sql_prompt(ontology: Ontology, values: Values, tables: Sequence[str]) -> str:
    """테이블 구조에 `system_prompt`와 같은 정의를 원천 컬럼까지 더한 글. 정의가 주는 효과를 볼 때 쓴다."""
    sections = _definitions(ontology, values) | {
        "지표": [_plain(item) for item in ontology.metrics.values()],
        "차원": [_with_blanks(id_, _plain(item, "null_label"), ontology) for id_, item in ontology.dimensions.items()],
        "업무 규칙": [_plain(item) for item in ontology.rules.values()],
        "개체": [_plain(item) for item in ontology.concepts.values()],
    }
    instructions = _SQL_INSTRUCTIONS + _UNCLEAR + _SQL_RULES + _USING_DEFINITIONS + _DEFINED_RULES
    return _join([instructions, _tables(tables)], sections)


def _tables(tables: Sequence[str]) -> str:
    return "## 테이블\n\n" + "\n".join(tables)


def _definitions(ontology: Ontology, values: Values) -> dict[str, object]:
    return {
        "지표": [_with_sources(item, ontology) for item in ontology.metrics.values()],
        "차원": [
            _with_blanks(id_, _with_sources(item, ontology), ontology) for id_, item in ontology.dimensions.items()
        ],
        "차원의 값": dict(values) | {id_: "값이 많아 목록을 뺐다" for id_ in _listable(ontology) if id_ not in values},
        "업무 규칙": [_plain(item, "condition", "scope") for item in ontology.rules.values()],
        "개체": [_plain(item, "identity", "attributes") for item in ontology.concepts.values()],
        "파라미터": [_plain(item) for item in ontology.parameters.values()],
        "기준일": [_plain(item) for item in ontology.reference_dates.values()],
        "되물을 말": [_plain(item) for item in ontology.ambiguous_terms.values()],
        "뜻을 정한 말": [_plain(item) for item in ontology.defined_terms.values()],
        "질문에 말이 없어도 늘 적용하는 계산 규칙": [_plain(item) for item in ontology.calculation_rules.values()],
    }


def _join(parts: list[str], sections: Mapping[str, object]) -> str:
    return "\n".join([*parts, *(f"## {title}\n\n{_yaml(body)}" for title, body in sections.items())])


def _with_blanks(id_: str, item: dict[str, object], ontology: Ontology) -> dict[str, object]:
    return item | {"null_labels": sorted(ontology.null_labels(id_))}


def _with_sources(item: Dimension | BaseMetric | RatioMetric, ontology: Ontology) -> dict[str, object]:
    refers_to = {name: (text or "").strip() for name, text in sources(item, ontology)}
    return _plain(item, "source", "null_label") | {"refers_to": refers_to}


def _plain(item: BaseModel, *without: str) -> dict[str, object]:
    dumped = item.model_dump(mode="json", exclude=set(without), exclude_none=True, exclude_defaults=True)
    return {key: value.strip() if isinstance(value, str) else value for key, value in dumped.items()}


def _yaml(body: object) -> str:
    return yaml.safe_dump(body, allow_unicode=True, sort_keys=False, width=1000)
