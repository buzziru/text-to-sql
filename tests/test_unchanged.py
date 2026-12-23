from pathlib import Path
from typing import NamedTuple

import pytest
import unchanged

TESTS = Path(__file__).parent
FILES = {
    "tests/conftest.py": (TESTS / "conftest.py").read_text(encoding="utf-8"),
    "tests/unchanged.py": (TESTS / "unchanged.py").read_text(encoding="utf-8"),
    "tests/test_sql.py": (
        "from pathlib import Path\n"
        "from text_to_sql import build\n"
        "def test_sql(): assert 'bad' not in Path('sql/gold/a.sql').read_text()\n"
        "def test_other(): assert build\n"
    ),
    "tests/test_hook.py": "import guard\ndef test_hook(): assert guard\n",
    "tests/test_mixed.py": "import check\ndef test_mixed(): assert check\n",
    "tests/test_free.py": "def test_free(): pass\n",
    "src/text_to_sql/build.py": "from text_to_sql.database import x\n",
    "src/text_to_sql/database.py": "x = 1\n",
    "src/text_to_sql/ir.py": "",
    ".claude/hooks/guard.py": "",
    ".claude/harness/check.py": "import text_to_sql.ir\n",
    ".claude/settings.json": "{}",
    ".claude/rules/a.md": "",
    "sql/gold/a.sql": "SELECT 1",
    "data/database.duckdb": "old",
    "pyproject.toml": (
        "[tool.pytest.ini_options]\npythonpath = ['tests', 'src', '.claude/hooks', '.claude/harness']\n"
    ),
}


@pytest.fixture
def project(pytester: pytest.Pytester) -> Path:
    for path, text in FILES.items():
        write(pytester.path / path, text)
    return pytester.path


def write(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")


class Change(NamedTuple):
    path: str
    run_again: set[str]


@pytest.mark.parametrize("change", [
    Change("sql/gold/a.sql", {"test_sql"}),
    Change("data/database.duckdb", {"test_sql"}),
    Change("src/text_to_sql/build.py", {"test_sql"}),
    Change("src/text_to_sql/database.py", {"test_sql"}),
    Change("src/text_to_sql/ir.py", set()),
    Change(".claude/hooks/guard.py", {"test_hook"}),
    Change(".claude/settings.json", {"test_hook"}),
    Change(".claude/rules/a.md", set()),
    Change("tests/test_hook.py", {"test_hook"}),
    Change("tests/conftest.py", {"test_sql", "test_hook"}),
])
def test_only_tests_that_use_the_changed_file_run_again(project: Path, change: Change) -> None:
    before = unchanged.fingerprints(project)
    assert before.keys() == {"test_sql", "test_hook"}
    write(project / change.path, FILES[change.path] + "\n# changed\n")
    after = unchanged.fingerprints(project)
    assert {test for test in before if before[test] != after[test]} == change.run_again


def test_only_passed_tests_are_skipped(pytester: pytest.Pytester, project: Path) -> None:
    assert pytester.runpytest_inprocess("-k", "test_other or test_free").parseoutcomes() == {
        "passed": 2,
        "deselected": 3,
    }
    assert pytester.runpytest_subprocess("-n", "1").parseoutcomes() == {"passed": 4, "skipped": 1}
    write(project / "sql/gold/a.sql", "bad")
    assert pytester.runpytest_inprocess().parseoutcomes() == {"passed": 3, "failed": 1, "skipped": 1}
    assert pytester.runpytest_inprocess().parseoutcomes() == {"passed": 2, "failed": 1, "skipped": 2}
