from pathlib import Path
from typing import NamedTuple

import pytest
import unchanged

FILES = {
    "pyproject.toml": "",
    "tests/conftest.py": "import opened\n",
    "tests/opened.py": "",
    "tests/startup/sitecustomize.py": "",
    "tests/test_sql.py": "from text_to_sql import build\n",
    "tests/test_hook.py": "import guard\nimport helper\n",
    "tests/helper.py": "",
    "tests/test_script.py": "import tool\n",
    "scripts/tool.py": "",
    "tests/test_mixed.py": "import check\n",
    "tests/test_free.py": "",
    "tests/test_db.py": "from text_to_sql.config import DB_PATH\nimport helper\n",
    "tests/test_answers.py": "from text_to_sql.config import DB_PATH\nimport eval_set\nimport ir_checks\n",
    "tests/test_terms.py": "from text_to_sql.config import DB_PATH\nimport text_to_sql.ontology\n",
    "tests/test_setting.py": "import read_limit\n",
    "tests/test_shell_guard.py": "import guard\n",
    "tests/eval_set.py": "",
    "tests/ir_checks.py": "",
    "src/text_to_sql/__init__.py": "",
    "src/text_to_sql/config.py": "",
    "ontology/metrics/a.yaml": "id: a",
    "eval/dev.jsonl": "{}",
    "docs/ir_questions.md": "",
    "docs/plan.md": "",
    "src/text_to_sql/build.py": "from text_to_sql.database import x\n",
    "src/text_to_sql/database.py": "x = 1\n",
    "src/text_to_sql/ir.py": "",
    "src/text_to_sql/ontology.py": "",
    ".claude/hooks/guard.py": "",
    ".claude/hooks/read_limit.py": "",
    ".claude/githooks/pre-commit": "",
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


DATABASE_TESTS = {"test_db", "test_answers", "test_terms"}
HOOK_TESTS = {"test_hook", "test_setting", "test_shell_guard"}
SKIPPABLE = {"test_sql", *DATABASE_TESTS, *HOOK_TESTS}


class Change(NamedTuple):
    path: str
    run_again: set[str]


def fingerprints(project: Path) -> dict[str, str]:
    repository = {path.relative_to(project).as_posix() for path in project.rglob("*") if path.is_file()}
    return unchanged.fingerprints(project, unchanged.all_inputs(project), repository)


@pytest.mark.parametrize("change", [
    Change("sql/gold/a.sql", {"test_sql", *DATABASE_TESTS}),
    Change("data/database.duckdb", {"test_sql", *DATABASE_TESTS}),
    Change("ontology/metrics/a.yaml", {"test_terms"}),
    Change("eval/dev.jsonl", {"test_answers"}),
    Change("docs/ir_questions.md", {"test_answers"}),
    Change("docs/plan.md", set()),
    Change("docs/new.md", {"test_answers"}),
    Change("src/text_to_sql/new.py", set()),
    Change("src/text_to_sql/config.py", DATABASE_TESTS),
    Change("src/text_to_sql/__init__.py", {"test_sql", *DATABASE_TESTS}),
    Change("src/text_to_sql/build.py", {"test_sql"}),
    Change("src/text_to_sql/database.py", {"test_sql"}),
    Change("src/text_to_sql/ir.py", set()),
    Change(".claude/hooks/guard.py", {"test_hook", "test_shell_guard"}),
    Change(".claude/settings.json", {"test_setting"}),
    Change(".claude/githooks/pre-commit", {"test_shell_guard"}),
    Change(".claude/rules/a.md", set()),
    Change("tests/test_hook.py", {"test_hook"}),
    Change("tests/helper.py", {"test_hook", "test_db"}),
    Change("pyproject.toml", SKIPPABLE),
    Change("tests/conftest.py", SKIPPABLE),
    Change("tests/opened.py", SKIPPABLE),
    Change("tests/startup/sitecustomize.py", SKIPPABLE),
])
def test_only_tests_that_use_the_changed_file_run_again(project: Path, change: Change) -> None:
    before = fingerprints(project)
    assert before.keys() == SKIPPABLE
    write(project / change.path, FILES.get(change.path, "") + "\n# changed\n")
    after = fingerprints(project)
    assert {test for test in before if before[test] != after[test]} == change.run_again


def test_line_to_add_has_a_key_that_the_test_reaches() -> None:
    known, repository = {"tests/helper.py", "a.yaml"}, {"a.yaml", "b.yaml", "c.yaml"}
    opened = {"a.yaml": "tests/helper.py", "b.yaml": "tests/helper.py", "c.yaml": "scripts/tool.py", "cache": ""}
    lines = ['"tests/helper.py": ("b.yaml",),', '"tests/test_x.py": ("c.yaml",),']
    assert unchanged.unlisted("tests/test_x.py", opened, known, repository) == lines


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

    def skipped(current: dict[str, str], failed_before: frozenset[str] = frozenset()) -> set[str]:
        tests = (passed, failed, free, not_run)
        return {test for test in tests if unchanged.skippable(test, after, current, failed_before)}

    assert skipped(current) == {passed, not_run}
    assert skipped(current | {"test_sql": "sql-2"}) == {not_run}
    assert skipped(current, frozenset({passed})) == {not_run}
    assert skipped(current, frozenset({"tests/test_hook.py"})) == {passed}


def test_collected_files_leave_the_failure_record() -> None:
    failed = {
        "tests/test_sql.py": True,
        "tests/test_sql.py::test_a": True,
        "tests/test_hook.py": True,
        "gw1": True,
    }
    kept = {"tests/test_sql.py::test_a": True, "tests/test_hook.py": True}
    assert unchanged.still_failed(failed, {"tests/test_sql.py::test_b"}) == kept
    assert unchanged.still_failed({"gw1": True}, set()) == {"gw1": True}
