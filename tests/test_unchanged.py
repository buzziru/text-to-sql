from pathlib import Path

import pytest
import unchanged

TESTS = Path(__file__).parent


@pytest.fixture
def project(pytester: pytest.Pytester) -> Path:
    root = pytester.path
    for path, text in {
        "tests/conftest.py": (TESTS / "conftest.py").read_text(encoding="utf-8"),
        "tests/unchanged.py": (TESTS / "unchanged.py").read_text(encoding="utf-8"),
        "tests/test_build.py": (
            "from pathlib import Path\n"
            "def test_sql(): assert 'bad' not in Path('sql/gold/a.sql').read_text()\n"
            "def test_other(): pass\n"
        ),
        "tests/test_free.py": "def test_free(): pass\n",
        "sql/gold/a.sql": "SELECT 1",
        "data/database.duckdb": "old",
        "pyproject.toml": "[tool.pytest.ini_options]\npythonpath = ['tests']\n",
    }.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    return root


def test_passed_tests_are_skipped_until_an_input_changes(pytester: pytest.Pytester, project: Path) -> None:
    def run(*args: str) -> dict[str, int]:
        return pytester.runpytest_subprocess("-n", "1", *args).parseoutcomes()

    assert run("-k", "test_sql") == {"passed": 1}
    assert run() == {"passed": 2, "skipped": 1}
    assert run() == {"passed": 1, "skipped": 2}

    (project / "sql/gold/a.sql").write_text("bad", encoding="utf-8")
    assert run() == {"passed": 2, "failed": 1}
    assert run() == {"passed": 1, "failed": 1, "skipped": 1}

    (project / "data/database.duckdb").write_text("rebuilt", encoding="utf-8")
    assert run() == {"passed": 2, "failed": 1}


def test_every_input_pattern_names_a_file() -> None:
    root = TESTS.parent
    for module, patterns in unchanged.INPUTS.items():
        for pattern in (f"tests/{module}.py", *patterns):
            assert any(root.glob(pattern)), pattern
