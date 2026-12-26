import json
from collections.abc import Sequence
from typing import Any, NamedTuple

import anthropic
import pytest
from pydantic import TypeAdapter
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.ask import ask
from text_to_sql.llm import InvalidResponse, Message, StoppedEarly, parse
from text_to_sql.response import Answer

GOOD = '{"kind": "answer", "ir": {"metrics": [{"id": "order_count"}]}}'
UNKNOWN_ID = '{"kind": "answer", "ir": {"metrics": [{"id": "orders"}]}}'
DOUBTED = '{"kind": "answer", "ir": {"metrics": [{"id": "seller_count"}], "dimensions": ["customer_state"]}}'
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


def test_choice_left_out_is_asked_once_and_a_broken_second_answer_is_not_used() -> None:
    year = '{"kind": "time_range", "dimension": {"id": "purchase_date"}, "start": "2017-01-01", "end": "2018-01-01"}'
    repeat = '{"kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 2}'
    left_out = f'{{"kind": "answer", "ir": {{"metrics": [{{"id": "customer_count"}}], "filters": [{year}, {repeat}]}}}}'
    same = Scripted(left_out, left_out)
    reply = ask("2017년에 두 번 이상 산 고객 수는?", "지시", same, ONTOLOGY)
    assert isinstance(reply.response, Answer)
    assert [bool(attempt.problems) for attempt in reply.attempts] == [False, False]
    assert [bool(attempt.doubts) for attempt in reply.attempts] == [True, False]
    assert "전체 기간" in same.received[1][-1].content
    assert isinstance(ask("같은 질문", "지시", Scripted(left_out, NOT_JSON), ONTOLOGY).response, Answer)


YEAR = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
REPEAT = {"kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 2}
SP = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}
CUSTOMERS = {"id": "customer_count"}
SHARE = {"id": "payment_amount", "name": "share", "calc": [{"type": "share"}]}
AMOUNT = {"id": "payment_amount"}
BY_TYPE = {"dimensions": [{"id": "payment_type"}]}


class Revised(NamedTuple):
    first: dict[str, Any]
    second: dict[str, Any]
    is_used: bool


REVISIONS = {
    "기간을 물어 기간을 더함": Revised(
        {"metrics": [CUSTOMERS], "filters": [YEAR, REPEAT]},
        {"metrics": [CUSTOMERS], "filters": [YEAR, {**REPEAT, "filters": [YEAR]}]}, True),
    "기간을 물었는데 조건을 지움": Revised(
        {"metrics": [CUSTOMERS], "filters": [YEAR, REPEAT]}, {"metrics": [CUSTOMERS], "filters": [YEAR]}, False),
    "값을 물어 열을 더함": Revised(
        {**BY_TYPE, "metrics": [SHARE]}, {**BY_TYPE, "metrics": [AMOUNT, {**SHARE, "name": "ratio"}]}, True),
    "기간을 물어 minus까지 기간을 더함": Revised(
        {"metrics": [CUSTOMERS], "filters": [YEAR, {**REPEAT, "minus": {"metric": "order_count", "filters": [SP]}}]},
        {"metrics": [CUSTOMERS], "filters": [YEAR, {
            **REPEAT, "filters": [YEAR], "minus": {"metric": "order_count", "filters": [YEAR, SP]}}]}, True),
    "기간을 물어 기간을 더하며 조건의 순서를 바꿈": Revised(
        {"metrics": [CUSTOMERS], "filters": [YEAR, SP, REPEAT]},
        {"metrics": [CUSTOMERS], "filters": [{**REPEAT, "filters": [YEAR]}, SP, YEAR]}, True),
    "값을 물어 감춘 열을 보임": Revised(
        {**BY_TYPE, "metrics": [SHARE, {**AMOUNT, "hidden": True}]}, {**BY_TYPE, "metrics": [SHARE, AMOUNT]}, True),
    "기간을 물었는데 정렬을 뒤집음": Revised(
        {"metrics": [CUSTOMERS], "filters": [YEAR, REPEAT], "dimensions": [{"id": "customer_state"}],
         "order_by": [{"by": "customer_count", "direction": "desc"}]},
        {"metrics": [CUSTOMERS], "filters": [YEAR, {**REPEAT, "filters": [YEAR]}],
         "dimensions": [{"id": "customer_state"}], "order_by": [{"by": "customer_count"}]}, False),
    "값을 물었는데 비중을 감춤": Revised(
        {**BY_TYPE, "metrics": [SHARE]}, {**BY_TYPE, "metrics": [AMOUNT, {**SHARE, "hidden": True}],
                                          "order_by": [{"by": "share"}]}, False),
    "값을 물었는데 비중을 지움": Revised({**BY_TYPE, "metrics": [SHARE]}, {**BY_TYPE, "metrics": [AMOUNT]}, False),
}


@pytest.mark.parametrize("case", REVISIONS.values(), ids=REVISIONS.keys())
def test_answer_that_changes_what_was_not_asked_is_not_used(case: Revised) -> None:
    first, second = (json.dumps({"kind": "answer", "ir": ir}) for ir in (case.first, case.second))
    reply = ask("질문", "지시", Scripted(first, second), ONTOLOGY)
    used = case.second if case.is_used else case.first
    assert reply.response == Answer.model_validate({"kind": "answer", "ir": used})


def test_retried_answer_is_looked_at_once_more() -> None:
    llm = Scripted(UNKNOWN_ID, DOUBTED, GOOD)
    reply = ask("주별 판매자 수는?", "지시", llm, ONTOLOGY)
    assert [bool(attempt.problems) for attempt in reply.attempts] == [True, False, False]
    assert [bool(attempt.doubts) for attempt in reply.attempts] == [False, True, False]
    assert reply.response == reply.attempts[-1].response
    assert [message.role for message in llm.received[2]] == ["system", "user", "assistant", "user", "assistant", "user"]


def test_question_the_ontology_asks_for_goes_straight_to_the_user() -> None:
    known = '{"kind": "clarify", "terms": [{"source": "glossary", "term": "단골"}]}'
    assert len(ask("단골은 몇 명이야?", "지시", Scripted(known), ONTOLOGY).attempts) == 1


def test_retried_answer_is_kept_when_the_last_look_breaks_it() -> None:
    reply = ask("주별 판매자 수는?", "지시", Scripted(UNKNOWN_ID, DOUBTED, NOT_JSON), ONTOLOGY)
    assert reply.response == reply.attempts[1].response


def test_dimension_can_be_written_as_an_id_or_an_object() -> None:
    template = '''{"kind": "answer", "ir": {"metrics": [{"id": "order_count", "orders": "all"}], "filters": [
        {"kind": "dimension", "dimension": %s, "op": "=", "value": "canceled"},
        {"kind": "time_range", "dimension": %s, "start": "2017-01-01"}]}}'''
    pairs = [('"order_status"', '"purchase_date"'), ('{"id": "order_status"}', '{"id": "purchase_date"}')]
    ids, objects = (ask("취소", "지시", Scripted(template % pair), ONTOLOGY) for pair in pairs)
    assert ids.response == objects.response
    assert isinstance(ids.response, Answer)


class StopsAfterFirst(Scripted):
    error: Exception = StoppedEarly("length")

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> T:
        if self.received:
            raise self.error
        return super().generate_response(messages, response_schema)


class Disconnected(anthropic.APIError):
    def __init__(self) -> None:
        Exception.__init__(self, "끊김")


@pytest.mark.parametrize("error", [StoppedEarly("length"), Disconnected()], ids=["stopped", "disconnected"])
def test_first_answer_is_kept_when_only_the_second_look_fails(error: Exception) -> None:
    ir = '{"metrics": [{"id": "seller_count"}], "dimensions": [{"id": "customer_state"}]}'
    llm = StopsAfterFirst(f'{{"kind": "answer", "ir": {ir}}}')
    llm.error = error
    assert isinstance(ask("주별 판매자 수는?", "지시", llm, ONTOLOGY).response, Answer)
    broken = StopsAfterFirst(UNKNOWN_ID)
    broken.error = error
    with pytest.raises(type(error)):
        ask("주문 수는?", "지시", broken, ONTOLOGY)


UNKNOWN_IRS = {
    "차원": {"metrics": [CUSTOMERS], "dimensions": [{"id": "customer_region"}]},
    "기준 날짜": {"metrics": [CUSTOMERS], "filters": [{**YEAR, "dimension": "order_date"}]},
    "개념 자리의 차원": {"metrics": [CUSTOMERS], "filters": [YEAR, {**REPEAT, "per": "customer_state"}]},
}


@pytest.mark.parametrize("ir", UNKNOWN_IRS.values(), ids=UNKNOWN_IRS.keys())
def test_answer_with_an_unknown_id_is_only_told_its_problems(ir: dict[str, Any]) -> None:
    text = json.dumps({"kind": "answer", "ir": ir})
    first, second = ask("고객 수는?", "지시", Scripted(text, text), ONTOLOGY).attempts
    assert first.problems and not first.doubts
    assert second.problems
