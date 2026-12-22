from typing import NamedTuple

import pytest
import shell_guard

LOOK = shell_guard.LOOK


class ShellCall(NamedTuple):
    command: str
    refused: bool


@pytest.mark.parametrize("case", [
    ShellCall("cat src/a.py", True),
    ShellCall("cd src && head -20 a.py | cut -c1-80", True),
    ShellCall("git status\nsed -n '1,20p' ontology/a.yaml", True),
    ShellCall("tail -5 'notebooks/a b.ipynb'", True),
    ShellCall("Get-Content src\\a.py -TotalCount 5", True),
    ShellCall("grep -n x notebooks/a.ipynb", True),
    ShellCall("grep -rn x src/a.py ontology/a.yaml", False),
    ShellCall("cat docs/plan.md sql/a.sql", False),
    ShellCall("sed -i s/a/b/ src/a.py", False),
    ShellCall("uv run pytest tests/test_look.py -q | tail -20", False),
    ShellCall("cat > src/a.py <<'E'\ncat b.py\nE\ngit status", False),
    ShellCall("cat <<'E' | uv run python -\nit's a.py\nE", False),
    ShellCall("git commit -m 'fix\ncat src/a.py'", False),
    ShellCall(f"{LOOK} src/a.py --find 'cat|head'", False),
])
def test_main_does_not_print_lookable_files(case: ShellCall) -> None:
    assert (shell_guard.refusal({"tool_input": {"command": case.command}}) is not None) is case.refused


def test_subagents_are_not_checked() -> None:
    assert shell_guard.refusal({"agent_id": "a1", "tool_input": {"command": "cat src/a.py"}}) is None
