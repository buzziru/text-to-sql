import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple

import pytest

import read_limit
from review_diffs import git


@pytest.fixture(autouse=True)
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(read_limit, "STATE", tmp_path / "state")
    git("init", "-q", "-b", "feat/x", cwd=tmp_path)


def refused(folder: Path, name: str, offset: int, limit: int, session: str = "s1") -> bool:
    given = {"file_path": str(folder / name), "offset": offset, "limit": limit}
    return read_limit.refusal({"session_id": session, "cwd": str(folder), "tool_input": given}, 100) is not None


def start_hook(event: dict[str, Any], temp: Path) -> subprocess.Popen[bytes]:
    hook = subprocess.Popen(
        [sys.executable, read_limit.__file__],
        stdin=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "TMPDIR": str(temp), "TEMP": str(temp), "TMP": str(temp)},
    )
    assert hook.stdin is not None
    hook.stdin.write(json.dumps(event).encode())
    hook.stdin.close()
    return hook


class Declaration(NamedTuple):
    row: str
    refused: bool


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
    given = {"file_path": str(tmp_path / case.name), **case.given}
    event = {"session_id": "s1", "cwd": str(tmp_path), "tool_input": given, **case.agent}
    assert (read_limit.refusal(event, 100) is not None) is case.refused


def test_split_reads_of_one_file_add_up(tmp_path: Path) -> None:
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_text("가나다라마바사아자\n" * 30, encoding="utf-8")
    assert not refused(tmp_path, "a.md", 1, 6)
    assert not refused(tmp_path, "a.md", 3, 6)
    assert refused(tmp_path, "a.md", 9, 6)
    assert not refused(tmp_path, "a.md", 9, 2)
    assert not refused(tmp_path, "a.md", 1, 10)
    assert not refused(tmp_path, "b.md", 1, 6)
    assert not refused(tmp_path, "a.md", 11, 6, session="s2")


@pytest.mark.parametrize("case", [
    Declaration("| `docs/a.md` | 정하려는 것 | 이유 |", False),
    Declaration("| docs/a.md | 정하려는 것 | |", True),
    Declaration("| docs/a.md | 정하려는 것 |", True),
    Declaration("| docs/b.md | 정하려는 것 | 이유 |", True),
])
def test_declared_file_is_read_beyond_the_limit(tmp_path: Path, case: Declaration) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("가나다라마바사아자\n" * 30, encoding="utf-8")
    listed = tmp_path / "_workspace" / "reads" / "feat" / "x" / "direct.md"
    listed.parent.mkdir(parents=True)
    listed.write_text(f"| 파일 | 정하려는 것 | 이유 |\n| --- | --- | --- |\n{case.row}\n", encoding="utf-8")
    assert refused(tmp_path, "docs/a.md", 1, 30) is case.refused


def test_compaction_clears_only_its_own_session(tmp_path: Path) -> None:
    hooks = json.loads(read_limit.SETTINGS.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
    [matcher] = [entry["matcher"] for entry in hooks for h in entry["hooks"] if "read_limit" in h["command"]]
    assert matcher == "compact"
    folder = tmp_path / "claude-read-limit"
    for session in ("s1", "s2"):
        (folder / session).mkdir(parents=True)
        (folder / session / "a.json").write_text("[]", encoding="utf-8")
    hook = start_hook({"hook_event_name": "SessionStart", "session_id": "s1"}, tmp_path)
    assert hook.wait() == 0
    assert [path.name for path in folder.iterdir()] == ["s2"]


def test_parallel_reads_are_all_recorded(tmp_path: Path) -> None:
    limit = json.loads(read_limit.SETTINGS.read_text(encoding="utf-8"))["bashOutputMaxChars"]
    big = tmp_path / "big.md"
    big.write_text(("가" * (limit // 8 - 1) + "\n") * 9, encoding="utf-8")

    def read(line: int) -> subprocess.Popen[bytes]:
        given = {"file_path": str(big), "offset": line, "limit": 1}
        event = {"hook_event_name": "PreToolUse", "session_id": "s1", "cwd": str(tmp_path), "tool_input": given}
        return start_hook(event, tmp_path)

    assert [hook.wait() for hook in [read(line) for line in range(1, 9)]] == [0] * 8
    assert read(9).wait() == 2


def test_limit_is_set_for_shell_and_read() -> None:
    assert isinstance(json.loads(read_limit.SETTINGS.read_text(encoding="utf-8"))["bashOutputMaxChars"], int)
