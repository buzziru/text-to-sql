import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
import shell_guard

LOOK = shell_guard.LOOK
GITHOOKS = Path(__file__).parents[1] / ".claude/githooks"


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
    ShellCall("sed -n 1,20p src/a.[p]y", True),
    ShellCall("cat src/*", True),
    ShellCall('f=src/a.py; head -20 "$f"', True),
    ShellCall('for f in src/*; do cat "$f"; done', True),
    ShellCall("sed -n '/a[0-9]*/,$p' docs/plan.md", False),
    ShellCall("sed -n -e '1p' src/a.py", True),
    ShellCall("head -n 20 docs/plan.md", False),
    ShellCall("ls src/* | head -5", False),
    ShellCall("sed -ne 1p src/a.py", True),
    ShellCall("cat < src/a.py", True),
    ShellCall("cat < src/*", True),
    ShellCall("cat -n src/a.py", True),
    ShellCall("sed -n -e '$p' docs/plan.md", False),
    ShellCall("git log | sed -n -e '/a/,/b$/p'", False),
    ShellCall('head -n "$n" docs/plan.md; tail -n +$n docs/plan.md', False),
    ShellCall("Get-Content docs/plan.md -TotalCount $n", False),
])
def test_main_does_not_print_lookable_files(case: ShellCall) -> None:
    assert (shell_guard.refusal({"tool_input": {"command": case.command}}) is not None) is case.refused


def test_subagents_may_print_files() -> None:
    assert shell_guard.refusal({"agent_id": "a1", "tool_input": {"command": "cat src/a.py src/*"}}) is None


@pytest.mark.parametrize("case", [
    ShellCall("set -e\nruff check\ngit commit", True),
    ShellCall("cd src && set -euo pipefail; ruff check", True),
    ShellCall("set -o errexit; ruff check", True),
    ShellCall("set -o pipefail; ruff check | tail -3", False),
    ShellCall("cat > a.sh <<'E'\nset -e\nE", False),
    ShellCall("git commit -m 'set -e를 막음'", False),
])
def test_set_e_is_refused_for_everyone(case: ShellCall) -> None:
    for agent in ({}, {"agent_id": "a1"}):
        assert (shell_guard.refusal({**agent, "tool_input": {"command": case.command}}) is not None) is case.refused


class Commit(NamedTuple):
    source: str
    accepted: bool


@pytest.mark.parametrize("case", [Commit("import os\n", False), Commit("x = 1\n", True)])
def test_commit_needs_clean_lint(case: Commit, tmp_path: Path) -> None:
    def git(*args: str) -> int:
        return subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, check=False).returncode

    git("init")
    (tmp_path / "a.py").write_text(case.source, encoding="utf-8")
    git("add", "a.py")
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", f"core.hooksPath={GITHOOKS.as_posix()}")
    assert git(*identity, "commit", "-m", "a") == (not case.accepted)
