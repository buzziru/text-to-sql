import json
from pathlib import Path
from typing import NamedTuple

import pytest

import read_limit


class ReadCall(NamedTuple):
    name: str
    given: dict[str, int]
    agent: dict[str, str]
    refused: bool


@pytest.mark.parametrize("case", [
    ReadCall("big.md", {}, {}, True),
    ReadCall("big.md", {"offset": 1, "limit": 10}, {}, False),
    ReadCall("big.md", {"offset": 1, "limit": 11}, {}, True),
    ReadCall("big.md", {"offset": 11}, {}, False),
    ReadCall("big.md", {"offset": 5, "limit": 11}, {}, True),
    ReadCall("big.ipynb", {"offset": 1, "limit": 1}, {}, True),
    ReadCall("small.ipynb", {}, {}, False),
    ReadCall("big.md", {}, {"agent_id": "a1"}, False),
    ReadCall("small.md", {}, {}, False),
    ReadCall("big.png", {}, {}, False),
    ReadCall("missing.md", {}, {}, False),
])
def test_main_reads_only_ranges_within_the_limit(tmp_path: Path, case: ReadCall) -> None:
    for name, lines in {"big.md": 20, "small.md": 10, "big.png": 20, "big.ipynb": 20, "small.ipynb": 10}.items():
        (tmp_path / name).write_text("가나다라마바사아자\n" * lines, encoding="utf-8")
    event = {"tool_input": {"file_path": str(tmp_path / case.name), **case.given}, **case.agent}
    assert (read_limit.refusal(event, 100) is not None) is case.refused


def test_limit_is_set_for_shell_and_read() -> None:
    assert isinstance(json.loads(read_limit.SETTINGS.read_text(encoding="utf-8"))["bashOutputMaxChars"], int)
