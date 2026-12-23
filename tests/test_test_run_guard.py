import json
from pathlib import Path
from typing import NamedTuple

import pytest
import test_run_guard


class ShellCall(NamedTuple):
    command: str
    full: bool


CALLS = [
    ShellCall("uv run pytest -q -n 4 --dist worksteal", True),
    ShellCall("PYTHONUTF8=1 uv run python -m pytest tests | tail -3", True),
    ShellCall("uv run ruff check & uv run --no-sync pytest -q >out 2>&1; wait", True),
    ShellCall("uv run pytest -q --lf", False),
    ShellCall("uv run pytest tests/test_ir.py -q", False),
    ShellCall("uv run pytest -q -k forms", False),
    ShellCall("uv add pytest", False),
    ShellCall("git commit -m 'uv run pytest'", False),
    ShellCall("cat <<'E' > a.txt\nuv run pytest\nE", False),
]


def refusal(command: str, root: Path) -> str | None:
    return test_run_guard.refusal({"tool_input": {"command": command}}, root)


def write_last_failed(root: Path, failed: dict[str, bool]) -> None:
    path = root / test_run_guard.LAST_FAILED
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(failed), encoding="utf-8")


@pytest.mark.parametrize("case", CALLS, ids=lambda case: case.command)
def test_only_full_runs_wait_for_failed_tests(case: ShellCall, tmp_path: Path) -> None:
    write_last_failed(tmp_path, {"tests/test_a.py::test_b": True})
    message = refusal(case.command, tmp_path)
    assert (message is not None) is case.full
    if message is not None:
        assert "test_a.py::test_b" in message


def test_full_run_passes_without_failures(tmp_path: Path) -> None:
    write_last_failed(tmp_path, {})
    assert refusal("uv run pytest -q", tmp_path) is None


def test_cache_clear_drops_renamed_failures(tmp_path: Path) -> None:
    write_last_failed(tmp_path, {"tests/test_a.py::test_b": True})
    assert refusal("uv run pytest -q --cache-clear", tmp_path) is None


def test_full_run_waits_for_ruff(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("import os\n", encoding="utf-8")
    message = refusal("uv run pytest -q", tmp_path)
    assert message is not None
    assert "F401" in message
    assert refusal("uv run pytest -q -k forms", tmp_path) is None
