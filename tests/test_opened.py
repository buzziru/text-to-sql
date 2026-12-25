import subprocess
import sys
from pathlib import Path

import conftest
import opened
import pytest

README = opened.ROOT / "README.md"
GITHOOKS = opened.ROOT / ".claude/githooks"


def test_files_opened_here_and_in_started_processes_are_found() -> None:
    opened.take()
    README.read_bytes()
    assert opened.take() == {"README.md": "tests/test_opened.py"}
    subprocess.run([sys.executable, "-c", f"open({str(README)!r}).close()"], check=True)
    assert "README.md" in opened.take()
    subprocess.run(["git", "-c", f"core.hooksPath={GITHOOKS.as_posix()}", "--version"], check=True)
    assert ".claude/githooks/pre-commit" in opened.take()
    assert opened.take() == {}


@pytest.mark.parametrize("listed", [True, False])
def test_opening_a_file_that_is_not_listed_fails(pytester: pytest.Pytester, listed: bool) -> None:
    name = "test_shell_guard" if listed else "test_guard"
    file = "pre-commit"
    files = {
        "pytest.ini": "[pytest]\npythonpath = .claude/hooks",
        ".claude/hooks/guard.py": "",
        f".claude/githooks/{file}": "",
        "tests/conftest.py": Path(conftest.__file__).read_text(encoding="utf-8"),
        f"tests/{name}.py": f"import guard\ndef test_x(): open({str(GITHOOKS / file)!r}).close()",
    }
    for path, text in files.items():
        target = pytester.path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    subprocess.run(["git", "init"], cwd=pytester.path, check=True, capture_output=True)
    result = pytester.runpytest()
    result.assert_outcomes(passed=1, errors=0 if listed else 1)
    if not listed:
        result.stdout.fnmatch_lines([f'*"*": (".claude/githooks/{file}",),*'])
