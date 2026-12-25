"""질문을 LLM의 응답으로 옮기고, 검증에 걸리면 한 번 다시 받는다."""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import TypeAdapter

from text_to_sql.llm import LLM, InvalidResponse, Message
from text_to_sql.ontology import Ontology
from text_to_sql.response import Response, response_problems

_RESPONSE: TypeAdapter[Response] = TypeAdapter(Response)


@dataclass(frozen=True)
class Attempt[T]:
    """한 번 받은 응답. `response`가 없으면 형식이 틀린 것이고, `problems`가 비면 검증을 통과한 것이다."""

    text: str
    response: T | None
    problems: list[str]


@dataclass(frozen=True)
class Reply[T]:
    """받은 순서대로 둔 응답. 다시 받았으면 둘이다."""

    attempts: list[Attempt[T]]

    @property
    def response(self) -> T | None:
        """검증을 통과한 응답. 다시 받아도 통과하지 못했으면 없다."""
        last = self.attempts[-1]
        return None if last.problems else last.response


def ask(question: str, system: str, llm: LLM, ontology: Ontology) -> Reply[Response]:
    """질문을 IR, 되묻기, 거절 가운데 하나로 받는다."""
    return ask_checked(question, system, llm, _RESPONSE, lambda response: response_problems(response, ontology))


def ask_checked[T](
    question: str, system: str, llm: LLM, schema: TypeAdapter[T], check: Callable[[T], list[str]]
) -> Reply[T]:
    """`check`가 문제를 내면 그 문제를 알려 주고 한 번만 다시 받는다."""
    messages = [Message("system", system), Message("user", question)]
    first = _attempt(messages, llm, schema, check)
    if not first.problems:
        return Reply([first])
    problems = "\n".join(f"- {problem}" for problem in first.problems)
    again = f"응답이 검증에 걸렸다.\n{problems}\n고친 JSON 전체를 다시 적는다."
    turns = [Message("assistant", first.text)] if first.text else []
    return Reply([first, _attempt([*messages, *turns, Message("user", again)], llm, schema, check)])


def _attempt[T](
    messages: list[Message], llm: LLM, schema: TypeAdapter[T], check: Callable[[T], list[str]]
) -> Attempt[T]:
    try:
        response = llm.generate_response(messages, schema)
    except InvalidResponse as error:
        return Attempt(error.text, None, error.problems)
    return Attempt(schema.dump_json(response, exclude_defaults=True).decode(), response, check(response))
