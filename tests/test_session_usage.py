from typing import Any, NamedTuple

import pytest

import session_usage


class Call(NamedTuple):
    tool: str
    command: str
    is_lookup: bool


@pytest.mark.parametrize("case", [
    Call("Read", "", True),
    Call("Edit", "", False),
    Call("Bash", "git log --oneline", True),
    Call("Bash", "uv run --no-sync python .claude/harness/look.py src --find x", True),
    Call("PowerShell", "Get-Content a.md", True),
    Call("Bash", "cd src && git -C C:/repo --no-pager diff | head -5", True),
    Call("Bash", "for f in *.md; do cat $f; done", True),
    Call("Bash", "uv run pytest -q | tail -40", False),
    Call("Bash", "git commit -m 'fix: grep, cat'", False),
])
def test_lookups_are_told_from_other_calls(case: Call) -> None:
    call: dict[str, Any] = {"tool_name": case.tool, "tool_input": {"command": case.command}}
    assert session_usage.is_lookup(call) is case.is_lookup


def test_only_text_is_counted() -> None:
    assert session_usage.shown_chars("가나") == 2
    assert session_usage.shown_chars([{"type": "text", "text": "가"}, {"type": "image", "source": {}}]) == 1
