import json
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import evaluator_shell
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
LOOK = evaluator_shell.LOOK


class ShellCall(NamedTuple):
    command: str
    refused: bool


@pytest.mark.parametrize("agent", ["code-evaluator", "pr-reviewer", "question-reviewer"])
@pytest.mark.parametrize("case", [
    ShellCall(f"{LOOK} src/text_to_sql/ir.py", False),
    ShellCall(f"{LOOK} ontology tests --find 'a|b(c)$'", False),
    ShellCall(f'{LOOK} ontology/glossary.yaml --show "배송비 비중" 판매', False),
    ShellCall(LOOK, True),
    ShellCall("git status", True),
    ShellCall(f"PYTHONPATH=x {LOOK} src", True),
    ShellCall("uv run --no-sync --with x python .claude/harness/look.py src", True),
    ShellCall("uv run --no-sync python .claude/harness/look.py.bak src", True),
    ShellCall(f"{LOOK} src; rm x", True),
    ShellCall(f"{LOOK} src && rm x", True),
    ShellCall(f"{LOOK} src & rm x", True),
    ShellCall(f"{LOOK} src | tee x", True),
    ShellCall(f"{LOOK} src\nrm x", True),
    ShellCall(f"{LOOK} src > x", True),
    ShellCall(f"{LOOK} $(rm x)", True),
    ShellCall(f'{LOOK} src --find "$(rm x)"', True),
    ShellCall(f'{LOOK} src --find "`rm x`"', True),
    ShellCall(f"{LOOK} src --find 'a'; rm 'x'", True),
    ShellCall(f"{LOOK} src --find 'a", True),
    ShellCall(f"{LOOK} <(rm x)", True),
])
def test_evaluators_run_only_look(agent: str, case: ShellCall) -> None:
    event = {"agent_id": "a1", "agent_type": agent, "tool_input": {"command": case.command}}
    assert (evaluator_shell.refusal(event) is not None) is case.refused


def test_only_named_other_agents_and_main_are_free() -> None:
    call = {"tool_input": {"command": "git status"}}
    assert evaluator_shell.refusal(call) is None
    assert evaluator_shell.refusal({**call, "agent_id": "a1", "agent_type": "reader"}) is None
    assert evaluator_shell.refusal({**call, "agent_id": "a1"}) is not None


def has_shell(tools: str | list[str] | None) -> bool:
    if tools is None:
        return True
    names = tools.split(",") if isinstance(tools, str) else tools
    return any(name.strip().split("(")[0] in {"*", "Bash", "PowerShell"} for name in names)


@pytest.mark.parametrize("head", [
    "name: a",
    "tools: Read, Bash",
    "tools: Bash(git *)",
    "tools:\n  - Read\n  - PowerShell",
])
def test_shell_is_found_in_every_form_of_tools(head: str) -> None:
    assert has_shell(yaml.safe_load(head).get("tools"))


def test_agent_without_shell_is_not_counted() -> None:
    assert not has_shell("Read, Grep, Glob")


def test_every_evaluating_agent_with_a_shell_is_limited() -> None:
    texts = [path.read_text(encoding="utf-8") for path in (ROOT / ".claude" / "agents").glob("*.md")]
    judging = [text for text in texts if {"사유: 검증", "사유: 권한"} & set(text.splitlines())]
    heads = [yaml.safe_load(text.split("---\n")[1]) for text in judging]
    assert {head["name"] for head in heads if has_shell(head.get("tools"))} == evaluator_shell.LOOK_ONLY


def test_registered_hook_runs_for_agents_and_blocks_on_failure() -> None:
    hooks = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    [(matcher, command)] = [
        (entry["matcher"], h["command"]) for entry in hooks for h in entry["hooks"] if "evaluator_shell" in h["command"]
    ]
    assert set(matcher.split("|")) == {"Bash", "PowerShell"}
    assert command.startswith('input=$(cat); case "$input" in *agent_id*) printf \'%s\' "$input" | ')
    assert command.endswith('evaluator_shell.py" || exit 2;; esac')


def exit_code(given: str) -> int:
    run = subprocess.run([sys.executable, evaluator_shell.__file__], input=given.encode(), capture_output=True)
    return run.returncode


def test_script_exit_code_blocks_all_but_look() -> None:
    event = {"agent_id": "a1", "agent_type": "pr-reviewer"}
    assert exit_code(json.dumps({**event, "tool_input": {"command": f"{LOOK} src"}})) == 0
    assert exit_code(json.dumps({**event, "tool_input": {"command": "git status"}})) == 2
    assert exit_code(json.dumps({**event, "tool_input": {}}))
    assert exit_code('{"agent_id": "a1", broken')
