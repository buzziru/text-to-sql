from pathlib import Path
from typing import NamedTuple

import pytest
import unchanged

FILES = {
    "tests/conftest.py": "",
    "tests/test_sql.py": "from text_to_sql import build\n",
    "tests/test_hook.py": "import guard\nimport helper\n",
    "tests/helper.py": "",
    "tests/test_script.py": "import tool\n",
    "scripts/tool.py": "",
    "tests/test_mixed.py": "import check\n",
    "tests/test_free.py": "",
    "src/text_to_sql/build.py": "from text_to_sql.database import x\n",
    "src/text_to_sql/database.py": "x = 1\n",
    "src/text_to_sql/ir.py": "",
    ".claude/hooks/guard.py": "",
    ".claude/harness/check.py": "import text_to_sql.ir\n",
    ".claude/settings.json": "{}",
    ".claude/rules/a.md": "",
    "sql/gold/a.sql": "SELECT 1",
    "data/database.duckdb": "old",
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for path, text in FILES.items():
        write(tmp_path / path, text)
    return tmp_path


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
    Change("tests/helper.py", {"test_hook"}),
    Change("tests/conftest.py", {"test_sql", "test_hook"}),
])
def test_only_tests_that_use_the_changed_file_run_again(project: Path, change: Change) -> None:
    before = unchanged.fingerprints(project)
    assert before.keys() == {"test_sql", "test_hook"}
    write(project / change.path, FILES[change.path] + "\n# changed\n")
    after = unchanged.fingerprints(project)
    assert {test for test in before if before[test] != after[test]} == change.run_again


def test_only_passed_tests_are_skipped_until_their_files_change() -> None:
    passed, failed, free, not_run = (
        "tests/test_sql.py::test_a[x::y/z]",
        "tests/test_sql.py::test_b",
        "tests/test_free.py::test_c",
        "tests/test_hook.py::test_d",
    )
    before = {passed: "old", failed: "sql-1", not_run: "hook-1"}
    current = {"test_sql": "sql-1", "test_hook": "hook-1"}
    after = unchanged.updated(before, {passed: True, failed: False, free: True}, current)

    def skipped(current: dict[str, str]) -> set[str]:
        return {test for test in (passed, failed, free, not_run) if unchanged.skippable(test, after, current)}

    assert skipped(current) == {passed, not_run}
    assert skipped(current | {"test_sql": "sql-2"}) == {not_run}
