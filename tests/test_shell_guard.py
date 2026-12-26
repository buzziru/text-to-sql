import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
import shell_guard

GITHOOKS = Path(__file__).parents[1] / ".claude/githooks"


class ShellCall(NamedTuple):
    command: str
    refused: bool


@pytest.mark.parametrize("case", [
    ShellCall("set -e\nruff check\ngit commit", True),
    ShellCall("cd src && set -euo pipefail; ruff check", True),
    ShellCall("set -o errexit; ruff check", True),
    ShellCall("set -o pipefail; ruff check | tail -3", False),
    ShellCall("cat > a.sh <<'E'\nset -e\nE", False),
    ShellCall("git commit -m 'set -e를 막음'", False),
])
def test_set_e_is_refused(case: ShellCall) -> None:
    assert (shell_guard.refusal({"tool_input": {"command": case.command}}) is not None) is case.refused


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
