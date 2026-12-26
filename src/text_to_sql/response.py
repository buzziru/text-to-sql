"""질문 하나에 LLM이 내는 응답. 답하기, 되묻기, 거절 가운데 하나다."""

from collections import Counter
from collections.abc import Iterator
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from text_to_sql.ir import IR
from text_to_sql.ontology import Ontology, Text
from text_to_sql.validate import Problems, validate


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Answer(_Model):
    """질문의 뜻이 하나로 정해지고 온톨로지로 적을 수 있을 때 낸다."""

    kind: Literal["answer"]
    ir: IR


class GlossaryTerm(_Model):
    """되물을 말 목록에 있는 말. 묻는 문장과 선택지는 목록에 적힌 것을 그대로 쓰므로 말만 적는다."""

    source: Literal["glossary"]
    term: Text


class NewTerm(_Model):
    """별칭, 뜻을 정한 말, 되물을 말 어디에도 없어 뜻을 짐작해야 하는 말.

    별칭이어도 값을 정하지 않은 말(N일 내 재구매율)이면 든다.
    """

    source: Literal["new"]
    term: Text
    question: Text
    options: Annotated[list[Text], Field(min_length=2)]

    @model_validator(mode="after")
    def _options_differ(self) -> Self:
        if len(set(self.options)) < len(self.options):
            raise ValueError("같은 선택지를 두 번 적지 않는다")
        return self


type UnclearTerm = Annotated[GlossaryTerm | NewTerm, Field(discriminator="source")]


class Clarification(_Model):
    """질문에 뜻이 갈리는 말이 있을 때 낸다. 갈리는 말이 여럿이면 모두 적어 한 번에 묻는다."""

    kind: Literal["clarify"]
    terms: Annotated[list[UnclearTerm], Field(min_length=1)]

    @model_validator(mode="after")
    def _terms_differ(self) -> Self:
        if repeated := [term for term, count in Counter(item.term for item in self.terms).items() if count > 1]:
            raise ValueError(f"같은 말을 두 번 묻지 않는다: {repeated}")
        return self


class Rejection(_Model):
    """질문이 묻는 것이 데이터나 온톨로지에 없을 때 낸다.

    `missing`은 없는 것이고, `reason`은 그래서 답하지 못하는 까닭이다.
    """

    kind: Literal["reject"]
    missing: Annotated[list[Text], Field(min_length=1)]
    reason: Text


type Response = Annotated[Answer | Clarification | Rejection, Field(discriminator="kind")]


def validate_response(response: Response, ontology: Ontology) -> Problems:
    """응답이 온톨로지와 맞는지 본다. 답하기는 IR을, 되묻기는 묻는 말을 본다."""
    match response:
        case Answer():
            return validate(response.ir, ontology)
        case Clarification():
            return Problems([], list(_term_problems(response, ontology)))
        case Rejection():
            return Problems([], [])


def response_problems(response: Response, ontology: Ontology) -> list[str]:
    """`validate_response`가 찾은 문제를 LLM에 알려 줄 문장으로 적는다."""
    found = validate_response(response, ontology)
    return [_missing_problem(*reference, ontology) for reference in found.missing] + found.rejected


def _missing_problem(kind: str, id_: str, ontology: Ontology) -> str:
    if kind in ("concept", "per") and id_ in ontology.dimensions:
        return (
            f"{id_}: 이 per에는 적지 못하는 차원이다. EntityDimension과 MetricFilter의 per에는 개체나 "
            "범주 차원 하나를, 그 밖의 per에는 개체만 적는다. 결과의 행을 지표로 고르는 조건은 having에 적는다"
        )
    return f"온톨로지에 없는 id: {(kind, id_)}"


def _term_problems(clarification: Clarification, ontology: Ontology) -> Iterator[str]:
    settled = _settled_terms(ontology)
    for item in clarification.terms:
        listed = item.term in ontology.ambiguous_terms
        if item.source == "glossary" and not listed:
            yield f"되물을 말 목록에 {item.term}이 없다"
        if item.source == "new" and listed:
            yield f"{item.term}은 되물을 말 목록에 있으므로 목록의 질문을 쓴다"
        if item.term in settled:
            yield f"{item.term}은 뜻이 하나로 정해진 말이므로 되묻지 않는다"


def _settled_terms(ontology: Ontology) -> set[str]:
    """뜻이 하나로 정해져 되묻지 않을 말. 값을 물어야 하는 파라미터가 남은 지표의 별칭은 뺀다."""
    settled = set(ontology.defined_terms)
    for concept in ontology.concepts.values():
        settled.update(concept.aliases)
        settled.update(alias for attribute in concept.attributes for alias in attribute.aliases)
    for dimension in ontology.dimensions.values():
        settled.update(alias if isinstance(alias, str) else alias.text for alias in dimension.aliases)
    for id_, metric in ontology.metrics.items():
        needs_value = bool(ontology.metric_parameters(id_))
        settled.update(alias.text for alias in metric.aliases if not isinstance(alias, str))
        settled.update(alias for alias in metric.aliases if isinstance(alias, str) and not needs_value)
    return settled
