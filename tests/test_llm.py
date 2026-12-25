import json
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import TypeAdapter

from text_to_sql.llm import AnthropicLLM, Message, Price, StoppedEarly, Usage

SCHEMA = TypeAdapter(dict[str, int])
MESSAGES = [Message("system", "지시"), Message("user", "질문")]


def llm(stop_reason: str, sent: list[dict[str, Any]]) -> AnthropicLLM:
    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [
                    {"type": "thinking", "thinking": "", "signature": "s"},
                    {"type": "text", "text": '{"a": 1}'},
                ],
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 20,
                    "cache_creation_input_tokens": 30,
                    "cache_read_input_tokens": 40,
                },
            },
        )

    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(answer))
    return AnthropicLLM(anthropic.Anthropic(api_key="test", http_client=http), "claude-haiku-5-5")


def test_system_message_and_schema_are_cached_together() -> None:
    sent: list[dict[str, Any]] = []
    model = llm("end_turn", sent)
    assert model.generate_response(MESSAGES, SCHEMA) == {"a": 1}
    [request] = sent
    [system] = request["system"]
    assert system["text"].startswith("지시\n")
    assert json.dumps(SCHEMA.json_schema(), separators=(",", ":")) in system["text"]
    assert system["cache_control"] == {"type": "ephemeral"}
    assert request["messages"] == [{"role": "user", "content": "질문"}]
    assert model.calls == [Usage(input=10, output=20, cache_write=30, cache_read=40)]


def test_unfinished_answer_is_not_read() -> None:
    model = llm("max_tokens", [])
    with pytest.raises(StoppedEarly, match="max_tokens"):
        model.generate_response(MESSAGES, SCHEMA)
    assert len(model.calls) == 1


def test_cost_adds_every_kind_of_token() -> None:
    price = Price(input=1, output=10, cache_write=100, cache_read=1000)
    usage = Usage(input=1_000_000, output=2_000_000, cache_write=3_000_000, cache_read=4_000_000)
    assert usage.cost(price) == 1 + 20 + 300 + 4000
