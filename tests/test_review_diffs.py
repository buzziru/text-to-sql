import json
from pathlib import Path
from typing import NamedTuple

import pytest

import review_diffs

OUTPUTS = ["src/", "tests/", "sql/", "ontology/"]


class OutputPath(NamedTuple):
    path: str
    expected: bool


@pytest.mark.parametrize("case", [
    OutputPath("ontology/metrics/order_count.yaml", True),
    OutputPath("sql/gold/06_dim_sellers.sql", True),
    OutputPath("ontology/CLAUDE.md", False),
    OutputPath("docs/plan.md", False),
    OutputPath(".claude/rubrics/code.md", False),
])
def test_is_output(case: OutputPath) -> None:
    assert review_diffs.is_output(case.path, OUTPUTS) is case.expected


def test_split_files_leaves_out_retrospectives() -> None:
    files = ["src/a.py", "docs/plan.md", "docs/retrospectives/a.md"]
    assert review_diffs.split_files(files, OUTPUTS) == {"outputs.diff": ["src/a.py"], "rest.diff": ["docs/plan.md"]}


def test_last_evaluated_commit_takes_highest_round(tmp_path: Path) -> None:
    assert review_diffs.last_evaluated_commit(tmp_path) is None
    for n, commit in [(2, "b"), (10, "c"), (1, "a")]:
        (tmp_path / f"r{n}.json").write_text(json.dumps({"commit": commit}), encoding="utf-8")
    assert review_diffs.last_evaluated_commit(tmp_path) == "c"


def test_pick_base_prefers_explicit_then_findings(tmp_path: Path) -> None:
    assert review_diffs.pick_base(None, tmp_path) is None
    (tmp_path / "r1.json").write_text(json.dumps({"commit": "a"}), encoding="utf-8")
    assert review_diffs.pick_base(None, tmp_path) == "a"
    assert review_diffs.pick_base("x", tmp_path) == "x"


@pytest.fixture
def diff_dir(tmp_path: Path) -> Path:
    path = tmp_path / "_workspace" / "review" / "feat" / "topic" / "abc123def456"
    path.mkdir(parents=True)
    (path / "outputs.diff").write_text("", encoding="utf-8")
    return path


class AgentCall(NamedTuple):
    agent: str
    prompt: str
    blocked: bool


@pytest.mark.parametrize("case", [
    AgentCall("code-evaluator", "diff: C:\\repo\\_workspace\\review\\feat\\topic\\abc123def456\\outputs.diff", False),
    AgentCall("code-evaluator", "diff: _workspace/review/feat/topic/abc123def456/rest.diff", True),
    AgentCall("code-evaluator", "diff: _workspace/review/feat/topic/000000000000/outputs.diff", True),
    AgentCall("pr-reviewer", "diff: _workspace/review/feat/topic/abc123def456/rest.diff", True),
    AgentCall("Explore", "아무 지시", False),
])
def test_violation(diff_dir: Path, case: AgentCall) -> None:
    assert (review_diffs.violation(case.agent, case.prompt, diff_dir) is not None) is case.blocked


def test_violation_passes_reviewer_with_rest_diff(diff_dir: Path) -> None:
    (diff_dir / "rest.diff").write_text("", encoding="utf-8")
    prompt = f"diff: {(diff_dir / 'rest.diff').as_posix()}"
    assert review_diffs.violation("pr-reviewer", prompt, diff_dir) is None
