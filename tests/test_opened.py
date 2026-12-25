import subprocess
import sys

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


TESTS = {
    "tests/test_a.py": "import shared\ndef test_x(): pass",
    "tests/test_listed.py": "import opened_guard\ndef test_x(): open('tests/conftest.py').close()",
    "tests/test_shares.py": "import opened_guard\nimport shared\ndef test_x(): pass",
    "tests/test_unlisted.py": "import opened_guard\ndef test_x(): open('.claude/githooks/pre-commit').close()",
}
LINES = ['"tests/shared.py": ("docs/a.md",),', '"tests/test_unlisted.py": (".claude/githooks/pre-commit",),']


def test_opening_a_file_that_is_not_listed_fails(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    files = TESTS | {
        "pytest.ini": "[pytest]\npythonpath = .claude/hooks",
        ".claude/hooks/opened_guard.py": "",
        ".claude/githooks/pre-commit": "",
        "docs/a.md": "",
        "tests/shared.py": "open('docs/a.md').close()",
    }
    for name in ("conftest.py", "opened.py", "unchanged.py"):
        files[f"tests/{name}"] = (opened.ROOT / "tests" / name).read_text(encoding="utf-8")
    for path, text in files.items():
        target = pytester.path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    subprocess.run(["git", "init"], cwd=pytester.path, check=True, capture_output=True)
    monkeypatch.delenv("PYTHONPATH")
    result = pytester.runpytest_subprocess()
    result.assert_outcomes(passed=4, errors=2)
    assert [line for line in result.outlines if line in LINES] == LINES
