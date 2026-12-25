from collections.abc import Sequence

import pytest
from pydantic import TypeAdapter

from text_to_sql.ask import ask
from text_to_sql.llm import InvalidResponse, Message, parse
from text_to_sql.ontology import load_ontology
from text_to_sql.response import Answer

ONTOLOGY = load_ontology()

GOOD = '{"kind": "answer", "ir": {"metrics": [{"id": "order_count"}]}}'
UNKNOWN_ID = '{"kind": "answer", "ir": {"metrics": [{"id": "orders"}]}}'
NOT_JSON = "주문 수를 세면 됩니다."


class Scripted:
    """적어 둔 글을 차례로 내고, 받은 메시지를 남긴다."""

    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.received: list[list[Message]] = []

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> T:
        self.received.append(list(messages))
        return parse(self.texts.pop(0), response_schema)


def test_valid_response_is_not_asked_again() -> None:
    llm = Scripted(GOOD)
    reply = ask("주문 수는?", "지시", llm, ONTOLOGY)
    assert isinstance(reply.response, Answer)
    assert llm.received == [[Message("system", "지시"), Message("user", "주문 수는?")]]


@pytest.mark.parametrize(("wrong", "named"), [(UNKNOWN_ID, "orders"), (NOT_JSON, "JSON이 없다")])
def test_problems_are_sent_back_once(wrong: str, named: str) -> None:
    llm = Scripted(wrong, GOOD)
    reply = ask("주문 수는?", "지시", llm, ONTOLOGY)
    assert isinstance(reply.response, Answer)
    assert [bool(attempt.problems) for attempt in reply.attempts] == [True, False]
    assert [message.role for message in llm.received[1]] == ["system", "user", "assistant", "user"]
    assert named in llm.received[1][-1].content


def test_response_that_fails_twice_is_not_used() -> None:
    reply = ask("주문 수는?", "지시", Scripted(UNKNOWN_ID, UNKNOWN_ID), ONTOLOGY)
    assert reply.response is None
    assert len(reply.attempts) == 2


def test_empty_text_is_not_sent_back() -> None:
    llm = Scripted("", GOOD)
    ask("주문 수는?", "지시", llm, ONTOLOGY)
    assert [message.role for message in llm.received[1]] == ["system", "user", "user"]


def test_text_around_the_json_is_dropped() -> None:
    schema = TypeAdapter(dict[str, int])
    assert parse('```json\n{"a": 1}\n```', schema) == {"a": 1}
    with pytest.raises(InvalidResponse, match="a: "):
        parse('{"a": "x"}', schema)
