"""LLM 제공자를 부르는 어댑터."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

import anthropic
from anthropic.types import AssistantMessageParam, MessageParam, UserMessageParam
from pydantic import TypeAdapter, ValidationError

type Effort = Literal["low", "medium", "high", "xhigh", "max"]


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


class InvalidResponse(Exception):
    """받은 글이 응답 스키마와 맞지 않는다. `text`는 받은 글이고 `problems`는 어긋난 곳이다."""

    def __init__(self, text: str, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.text = text
        self.problems = problems


class StoppedEarly(Exception):
    """모델이 답을 마치지 않고 멈췄다."""


class LLM(Protocol):
    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> T:
        """메시지에 대한 답을 스키마의 모델로 받는다. 스키마와 맞지 않으면 `InvalidResponse`를 낸다."""
        ...


@dataclass(frozen=True)
class Price:
    """100만 토큰의 달러 가격."""

    input: float
    output: float
    cache_write: float
    cache_read: float


# https://platform.claude.com/docs/en/about-claude/pricing 의 프롬프트 10만 토큰 이하 가격
PRICES = {
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_write=0.125, cache_read=0.01),
    "claude-sonnet-5-6": Price(input=2.00, output=10.00, cache_write=2.50, cache_read=0.10),
}


@dataclass(frozen=True)
class Usage:
    input: int
    output: int
    cache_write: int
    cache_read: int

    def cost(self, price: Price) -> float:
        """이 호출의 달러 비용."""
        return (
            self.input * price.input
            + self.output * price.output
            + self.cache_write * price.cache_write
            + self.cache_read * price.cache_read
        ) / 1_000_000


@dataclass
class AnthropicLLM:
    """Claude API로 답을 받는다. 부를 때마다 쓴 토큰을 `calls`에 더한다.

    IR 스키마는 재귀라서 구조화 출력에 넣을 수 없다. 스키마를 시스템 프롬프트에 적고 받은 글을 검증한다.
    """

    client: anthropic.Anthropic
    model: str
    effort: Effort = "medium"
    max_tokens: int = 16_000
    calls: list[Usage] = field(default_factory=list)

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> T:
        schema = json.dumps(response_schema.json_schema(), ensure_ascii=False, separators=(",", ":"))
        system = [message.content for message in messages if message.role == "system"]
        turns: list[MessageParam] = [
            AssistantMessageParam(role="assistant", content=message.content)
            if message.role == "assistant"
            else UserMessageParam(role="user", content=message.content)
            for message in messages
            if message.role != "system"
        ]
        reply = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            output_config={"effort": self.effort},
            system=[
                {
                    "type": "text",
                    "text": "\n".join([*system, "## 응답 스키마\n", schema]),
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=turns,
        )
        usage = reply.usage
        self.calls.append(
            Usage(
                input=usage.input_tokens,
                output=usage.output_tokens,
                cache_write=usage.cache_creation_input_tokens or 0,
                cache_read=usage.cache_read_input_tokens or 0,
            )
        )
        if reply.stop_reason != "end_turn":
            raise StoppedEarly(f"stop_reason: {reply.stop_reason}")
        return parse("".join(block.text for block in reply.content if block.type == "text"), response_schema)


def parse[T](text: str, schema: TypeAdapter[T]) -> T:
    """글에 든 JSON 하나를 스키마로 읽는다. JSON 앞뒤의 글은 버린다."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise InvalidResponse(text, ["JSON이 없다"])
    try:
        return schema.validate_json(text[start : end + 1])
    except ValidationError as error:
        raise InvalidResponse(
            text, [f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in error.errors()]
        ) from error
