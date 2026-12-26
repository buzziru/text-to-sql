import json
import re
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, NamedTuple

import agent_reads
import pytest

import review_diffs

type Hooks = dict[str, list[dict[str, Any]]]

SETTINGS = Path(__file__).parents[1] / ".claude/settings.json"
HOOKS: Hooks = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]


def starts(command: str, given: str) -> bool:
    """`command`의 `case`가 `given`을 받아 파이썬을 띄우는가."""
    if " in " not in command:
        return True
    for arm in command.split(" in ", 1)[1].removesuffix("esac").split(";;"):
        patterns, _, action = arm.strip().partition(")")
        if any(fnmatchcase(given, pattern) for pattern in patterns.replace("'", "").split("|")):
            return "uv run" in action
    return False


def launched(hooks: Hooks, event: str, script: str, given: dict[str, Any]) -> bool:
    text = json.dumps(given, ensure_ascii=False, separators=(",", ":"))
    return any(
        f"/{script}.py" in hook["command"] and starts(hook["command"], text)
        for entry in hooks[event] if "matcher" not in entry or re.fullmatch(entry["matcher"], given["tool_name"])
        for hook in entry["hooks"]
    )


class Launch(NamedTuple):
    event: str
    script: str
    given: dict[str, Any]
    expected: bool


def shell(command: str, tool: str = "Bash") -> dict[str, Any]:
    return {"tool_name": tool, "tool_input": {"command": command}}


def by_agent(agent: str, tool: str) -> dict[str, Any]:
    return {"agent_id": "a1", "agent_type": agent, "tool_name": tool, "tool_input": {}}


LAUNCHES = [
    *(
        Launch("PreToolUse", "agent_reads", by_agent(agent, tool), True)
        for agent in agent_reads.READABLE for tool in ("Read", "Grep", "Glob", "Bash", "PowerShell")
    ),
    *(Launch("PreToolUse", "agent_reads", by_agent(agent, "Write"), True) for agent in agent_reads.WRITABLE),
    *(
        Launch("PreToolUse", "shell_guard", shell(command, tool), True)
        for command in ("set -e", "set -o errexit") for tool in ("Bash", "PowerShell")
    ),
    *(
        Launch("PreToolUse", "review_diffs", {"tool_name": "Agent", "tool_input": {"subagent_type": agent}}, True)
        for agent in review_diffs.AGENT_DIFFS
    ),
    Launch("Stop", "records", {"stop_hook_active": False}, True),
    Launch("PreToolUse", "pr_path", shell("gh api repos/o/r/pulls -f title=x"), True),
    Launch("PreToolUse", "pr_path", shell("gh api graphql -f query='mutation { createPullRequest }'"), True),
    Launch("PreToolUse", "pr_path", {"tool_name": "mcp__github__create_pull_request"}, True),
    Launch("PreToolUse", "shell_guard", shell("git status"), False),
    Launch("PreToolUse", "test_run_guard", shell("uv run pytest -q"), True),
]


@pytest.mark.parametrize("case", LAUNCHES, ids=[
    f"{c.event}-{c.script}-{json.dumps(c.given, ensure_ascii=False)}" for c in LAUNCHES
])
def test_settings_start_each_hook_for_what_it_judges(case: Launch) -> None:
    assert launched(HOOKS, case.event, case.script, case.given) is case.expected


def test_name_missing_from_settings_is_found() -> None:
    settings = json.dumps(HOOKS).replace("*sql-writer*", "*other*")
    assert not launched(json.loads(settings), "PreToolUse", "agent_reads", by_agent("sql-writer", "Read"))
