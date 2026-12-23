import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple

import pytest

import lookup_total
from read_limit import SETTINGS


@pytest.fixture(autouse=True)
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lookup_total, "STATE", tmp_path / "state")
    monkeypatch.setattr(lookup_total, "MAX_CHARS", 100)


def call(tool: str, chars: int, command: str = "") -> dict[str, Any]:
    return {"tool_name": tool, "tool_input": {"command": command}, "tool_response": "가" * chars}


def notified(*calls: dict[str, Any], session: str = "s1", agent: dict[str, str] | None = None) -> bool:
    event = {"session_id": session, "tool_calls": list(calls), **(agent or {})}
    return lookup_total.notice(event) is not None


class Batch(NamedTuple):
    calls: list[dict[str, Any]]
    notified: bool


@pytest.mark.parametrize("case", [
    Batch([call("Read", 100)], False),
    Batch([call("Read", 101)], True),
    Batch([call("Read", 50), call("Grep", 30), call("Glob", 21)], True),
    Batch([call("Bash", 101, "git log --oneline")], True),
    Batch([call("Bash", 101, "uv run --no-sync python .claude/harness/look.py src --find x")], True),
    Batch([call("PowerShell", 101, "Get-Content a.md")], True),
    Batch([call("Bash", 101, "cd src && git -C C:/repo --no-pager diff | head -5")], True),
    Batch([call("Bash", 101, "for f in *.md; do cat $f; done")], True),
    Batch([call("Bash", 101, "uv run pytest -q | tail -40")], False),
    Batch([call("Bash", 101, "uv run pytest -q tests/test_look.py")], False),
    Batch([call("Bash", 101, "git commit -m 'fix: grep, cat'")], False),
    Batch([call("Read", 90), call("Edit", 5), call("Read", 90)], False),
    Batch([{**call("Read", 0), "tool_response": [{"type": "text", "text": "가" * 101}]}], True),
    Batch([{**call("Read", 0), "tool_response": [{"type": "image", "source": {}}]}], False),
])
def test_only_lookups_shown_to_the_main_session_count(case: Batch) -> None:
    assert notified(*case.calls) is case.notified


@pytest.mark.parametrize("tool", ["Edit", "Write", "NotebookEdit", "Agent", "AskUserQuestion"])
def test_batches_add_up_and_notify_once_per_run(tool: str) -> None:
    assert not notified(call("Read", 60))
    assert not notified(call("Read", 60), session="s2")
    assert not notified(call("Read", 200), agent={"agent_id": "a1"})
    assert not notified(call(tool, 0), agent={"agent_id": "a1"})
    assert notified(call("Read", 60))
    assert not notified(call("Read", 60))
    assert not notified(call(tool, 0))
    assert notified(call("Read", 101))


def run_hook(event: dict[str, Any], temp: Path) -> str:
    done = subprocess.run(
        [sys.executable, lookup_total.__file__],
        input=json.dumps(event).encode(),
        env={**os.environ, "TMPDIR": str(temp), "TEMP": str(temp), "TMP": str(temp)},
        check=True,
        capture_output=True,
    )
    return done.stdout.decode("utf-8")


@pytest.mark.parametrize("ending", ["UserPromptSubmit", "SessionStart"])
def test_prompt_and_compaction_start_a_new_run(tmp_path: Path, ending: str) -> None:
    batch = {"hook_event_name": "PostToolBatch", "session_id": "s1", "tool_calls": [call("Read", 12_001)]}
    output = json.loads(run_hook(batch, tmp_path))["hookSpecificOutput"]
    assert output["hookEventName"] == "PostToolBatch"
    assert "reader" in output["additionalContext"]
    assert run_hook(batch, tmp_path) == ""
    run_hook({"hook_event_name": ending, "session_id": "s1"}, tmp_path)
    assert run_hook(batch, tmp_path) != ""


def test_hook_is_connected_to_every_event_it_handles() -> None:
    hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]
    connected = {
        (name, entry.get("matcher"))
        for name, entries in hooks.items()
        for entry in entries
        for hook in entry["hooks"]
        if "lookup_total" in hook["command"]
    }
    assert connected == {("PostToolBatch", None), ("UserPromptSubmit", None), ("SessionStart", "compact")}
