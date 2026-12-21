import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / ".claude" / "hooks" / "review_diffs.py"
spec = importlib.util.spec_from_file_location("review_diffs", SCRIPT)
review_diffs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review_diffs)

OUTPUTS = ["src/", "tests/", "sql/", "ontology/"]


@pytest.mark.parametrize("path, expected", [
    ("ontology/metrics/order_count.yaml", True),
    ("sql/gold/04_dim_sellers.sql", True),
    ("ontology/CLAUDE.md", False),
    ("docs/plan.md", False),
    (".claude/rubrics/code.md", False),
])
def test_is_output(path, expected):
    assert review_diffs.is_output(path, OUTPUTS) is expected


def test_last_evaluated_commit_takes_highest_round(tmp_path):
    assert review_diffs.last_evaluated_commit(tmp_path) is None
    for n, commit in [(2, "b"), (10, "c"), (1, "a")]:
        (tmp_path / f"r{n}.json").write_text(json.dumps({"commit": commit}), encoding="utf-8")
    assert review_diffs.last_evaluated_commit(tmp_path) == "c"



def test_pick_base_prefers_explicit_then_findings(tmp_path):
    assert review_diffs.pick_base(None, tmp_path) is None
    (tmp_path / "r1.json").write_text(json.dumps({"commit": "a"}), encoding="utf-8")
    assert review_diffs.pick_base(None, tmp_path) == "a"
    assert review_diffs.pick_base("x", tmp_path) == "x"


@pytest.fixture
def diff_dir(tmp_path):
    path = tmp_path / "_workspace" / "review" / "feat" / "topic" / "abc123def456"
    path.mkdir(parents=True)
    (path / "outputs.diff").write_text("", encoding="utf-8")
    return path


@pytest.mark.parametrize("agent, prompt, blocked", [
    ("code-evaluator", "diff: C:\\repo\\_workspace\\review\\feat\\topic\\abc123def456\\outputs.diff", False),
    ("code-evaluator", "diff: _workspace/review/feat/topic/abc123def456/rest.diff", True),
    ("code-evaluator", "diff: _workspace/review/feat/topic/000000000000/outputs.diff", True),
    ("pr-reviewer", "diff: _workspace/review/feat/topic/abc123def456/rest.diff", True),
    ("Explore", "아무 지시", False),
])
def test_violation(diff_dir, agent, prompt, blocked):
    assert (review_diffs.violation(agent, prompt, diff_dir) is not None) is blocked


def test_violation_passes_reviewer_with_rest_diff(diff_dir):
    (diff_dir / "rest.diff").write_text("", encoding="utf-8")
    prompt = f"diff: {(diff_dir / 'rest.diff').as_posix()}"
    assert review_diffs.violation("pr-reviewer", prompt, diff_dir) is None
