import json
from typing import Any

import anthropic
import httpx2
import openai
import pytest
from pydantic import TypeAdapter

from text_to_sql.llm import AnthropicLLM, Message, OpenAICompatibleLLM, Price, StoppedEarly, Usage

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


def compatible(finish_reason: str, sent: list[dict[str, Any]]) -> OpenAICompatibleLLM:
    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        message = {"role": "assistant", "content": '{"a": 1}'}
        usage = {
            "prompt_tokens": 50,
            "completion_tokens": 20,
            "total_tokens": 70,
            "prompt_tokens_details": {"cached_tokens": 40},
        }
        return httpx2.Response(
            200,
            json={
                "id": "1",
                "object": "chat.completion",
                "created": 0,
                "model": "m",
                "choices": [{"index": 0, "finish_reason": finish_reason, "message": message}],
                "usage": usage,
            },
        )

    http = httpx2.Client(transport=httpx2.MockTransport(answer))
    client = openai.OpenAI(api_key="test", base_url="http://test/v1", http_client=http)
    return OpenAICompatibleLLM(client, "m", extra_body={"reasoning": {"enabled": True}})


def test_compatible_server_gets_the_same_system_message() -> None:
    sent: list[dict[str, Any]] = []
    model = compatible("stop", sent)
    assert model.generate_response(MESSAGES, SCHEMA) == {"a": 1}
    claude: list[dict[str, Any]] = []
    llm("end_turn", claude).generate_response(MESSAGES, SCHEMA)
    [request] = sent
    assert request["messages"] == [
        {"role": "system", "content": claude[0]["system"][0]["text"]},
        {"role": "user", "content": "질문"},
    ]
    assert request["reasoning"] == {"enabled": True}
    assert model.calls == [Usage(input=10, output=20, cache_write=0, cache_read=40)]


def test_unfinished_answer_of_a_compatible_server_is_not_read() -> None:
    with pytest.raises(StoppedEarly, match="length"):
        compatible("length", []).generate_response(MESSAGES, SCHEMA)


def test_unfinished_answer_is_not_read() -> None:
    model = llm("max_tokens", [])
    with pytest.raises(StoppedEarly, match="max_tokens"):
        model.generate_response(MESSAGES, SCHEMA)
    assert len(model.calls) == 1


def test_cost_adds_every_kind_of_token() -> None:
    price = Price(input=1, output=10, cache_write=100, cache_read=1000)
    usage = Usage(input=1_000_000, output=2_000_000, cache_write=3_000_000, cache_read=4_000_000)
    assert usage.cost(price) == 1 + 20 + 300 + 4000
