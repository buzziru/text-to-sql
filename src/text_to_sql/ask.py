"""질문을 LLM의 응답으로 옮기고, 검증에 걸리면 한 번 다시 받는다."""

from dataclasses import dataclass

from pydantic import TypeAdapter

from text_to_sql.llm import LLM, InvalidResponse, Message
from text_to_sql.ontology import Ontology
from text_to_sql.response import Response, validate_response

_RESPONSE: TypeAdapter[Response] = TypeAdapter(Response)


@dataclass(frozen=True)
class Attempt:
    """한 번 받은 응답. `response`가 없으면 형식이 틀린 것이고, `problems`가 비면 검증을 통과한 것이다."""

    text: str
    response: Response | None
    problems: list[str]


@dataclass(frozen=True)
class Reply:
    """받은 순서대로 둔 응답. 다시 받았으면 둘이다."""

    attempts: list[Attempt]

    @property
    def response(self) -> Response | None:
        """검증을 통과한 응답. 다시 받아도 통과하지 못했으면 없다."""
        last = self.attempts[-1]
        return None if last.problems else last.response


def ask(question: str, system: str, llm: LLM, ontology: Ontology) -> Reply:
    messages = [Message("system", system), Message("user", question)]
    first = _attempt(messages, llm, ontology)
    if not first.problems:
        return Reply([first])
    problems = "\n".join(f"- {problem}" for problem in first.problems)
    again = f"응답이 검증에 걸렸다.\n{problems}\n고친 JSON 전체를 다시 적는다."
    turns = [Message("assistant", first.text)] if first.text else []
    return Reply([first, _attempt([*messages, *turns, Message("user", again)], llm, ontology)])


def _attempt(messages: list[Message], llm: LLM, ontology: Ontology) -> Attempt:
    try:
        response = llm.generate_response(messages, _RESPONSE)
    except InvalidResponse as error:
        return Attempt(error.text, None, error.problems)
    found = validate_response(response, ontology)
    problems = [f"온톨로지에 없는 id: {reference}" for reference in found.missing] + found.rejected
    return Attempt(_RESPONSE.dump_json(response, exclude_defaults=True).decode(), response, problems)
