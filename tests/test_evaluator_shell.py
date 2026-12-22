import json
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import evaluator_shell
import pytest

ROOT = Path(__file__).resolve().parent.parent
LOOK = evaluator_shell.LOOK


class ShellCall(NamedTuple):
    command: str
    refused: bool


@pytest.mark.parametrize("agent", ["code-evaluator", "pr-reviewer"])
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


def test_every_evaluating_agent_with_a_shell_is_limited() -> None:
    texts = [path.read_text(encoding="utf-8") for path in (ROOT / ".claude" / "agents").glob("*.md")]
    judging = [text for text in texts if re.search(r"^사유: (검증|권한)$", text, re.M)]
    with_shell = [text for text in judging if re.search(r"^tools:.*Bash", text, re.M)]
    assert {re.findall(r"^name: (\S+)", text, re.M)[0] for text in with_shell} == evaluator_shell.LOOK_ONLY


def test_registered_hook_blocks_when_it_cannot_judge() -> None:
    hooks = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    [command] = [h["command"] for entry in hooks for h in entry["hooks"] if "evaluator_shell" in h["command"]]
    assert command.endswith('evaluator_shell.py" || exit 2;; esac')
    for given in ('{"agent_id": "a1", broken', '{"agent_id": "a1", "agent_type": "pr-reviewer", "tool_input": {}}'):
        run = subprocess.run([sys.executable, evaluator_shell.__file__], input=given.encode(), capture_output=True)
        assert run.returncode
