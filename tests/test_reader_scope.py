import json
from typing import NamedTuple

import pytest

import reader_scope
from read_limit import SETTINGS


class Call(NamedTuple):
    agent: str
    prompt: str
    refused: bool


@pytest.mark.parametrize("case", [
    Call("reader", "정할 것: 원천 테이블\n\n1. 가\n2. 나\n3. 다", False),
    Call("reader", "정할 것: 원천 테이블\n\n1. 가\n2. 나\n3. 다\n4. 라", True),
    Call("reader", "정할 것: 원천 테이블\n\n  1) 가\n  2) 나\n  3) 다\n  4) 라", True),
    Call("reader", "정할 것: 원천 테이블\n\n가와 나를 찾는다", True),
    Call("reader", "정할 것:\n1. 가", True),
    Call("reader", "1. 가", True),
    Call("code-evaluator", "1. 가\n2. 나\n3. 다\n4. 라", False),
])
def test_reader_gets_a_decision_and_few_questions(case: Call) -> None:
    event = {"tool_input": {"subagent_type": case.agent, "prompt": case.prompt}}
    assert (reader_scope.refusal(event) is not None) is case.refused


def test_hook_is_connected_to_agent_calls() -> None:
    entries = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    matchers = [entry["matcher"] for entry in entries for hook in entry["hooks"] if "reader_scope" in hook["command"]]
    assert matchers == ["Agent"]
