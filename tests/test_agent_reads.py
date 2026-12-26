import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple

import agent_reads
import pytest
from evaluator_shell import LOOK

ROOT = Path(__file__).resolve().parent.parent


class ToolCall(NamedTuple):
    tool: str
    tool_input: dict[str, Any]
    refused: bool


CALLS = [
    ToolCall("Read", {"file_path": "src/text_to_sql/ir.py"}, False),
    ToolCall("Read", {"file_path": "src/text_to_sql/values.py"}, False),
    ToolCall("Read", {"file_path": "docs/question_checks/a/questions.jsonl"}, False),
    ToolCall("Read", {"file_path": "eval/test.jsonl"}, True),
    ToolCall("Read", {"file_path": "ontology/../eval/test.jsonl"}, True),
    ToolCall("Read", {"file_path": "ontology_notes.md"}, True),
    ToolCall("Grep", {"pattern": "x", "path": "ontology"}, False),
    ToolCall("Grep", {"pattern": "x"}, True),
    ToolCall("Grep", {"pattern": "x", "path": "ontology", "glob": "../eval/*"}, True),
    ToolCall("Glob", {"pattern": "**/*.yaml", "path": "ontology"}, False),
    ToolCall("Glob", {"pattern": "C:/a/*", "path": "ontology"}, True),
    ToolCall("Bash", {"command": f"{LOOK} ontology/metrics --find 'rate'"}, False),
    ToolCall("Bash", {"command": f"{LOOK} ontology/metrics ontology/dimensions --show a b"}, False),
    ToolCall("Bash", {"command": f"{LOOK} tests --find 'rate'"}, True),
    ToolCall("Bash", {"command": f"{LOOK} ontology tests --find 'rate'"}, True),
    ToolCall("Bash", {"command": f"{LOOK} --find 'rate' ontology tests"}, True),
]


@pytest.mark.parametrize("case", CALLS, ids=lambda case: f"{case.tool}-{case.tool_input}")
def test_question_reviewer_reads_only_its_inputs(case: ToolCall, tmp_path: Path) -> None:
    event = {"agent_type": "question-reviewer", "tool_name": case.tool, "tool_input": case.tool_input}
    assert (agent_reads.refusal(event, tmp_path) is not None) is case.refused


@pytest.mark.parametrize("case", [
    ToolCall("Read", {"file_path": "sql/gold/02_fact_orders.sql"}, False),
    ToolCall("Grep", {"pattern": "x", "path": "ontology"}, False),
    ToolCall("Read", {"file_path": "docs/question_checks/a/judgements.jsonl"}, True),
    ToolCall("Read", {"file_path": "src/text_to_sql/ir.py"}, True),
    ToolCall("Read", {"file_path": "eval/test.jsonl"}, True),
], ids=lambda case: f"{case.tool}-{case.tool_input}")
def test_sql_writer_does_not_read_irs(case: ToolCall, tmp_path: Path) -> None:
    event = {"agent_type": "sql-writer", "tool_name": case.tool, "tool_input": case.tool_input}
    assert (agent_reads.refusal(event, tmp_path) is not None) is case.refused


def test_absolute_paths_are_compared_with_the_project(tmp_path: Path) -> None:
    event = {"agent_type": "question-reviewer", "tool_name": "Read"}
    inside, outside = str(tmp_path / "ontology" / "a.yaml"), str(tmp_path / "docs" / "plan.md")
    assert agent_reads.refusal({**event, "tool_input": {"file_path": inside}}, tmp_path) is None
    assert agent_reads.refusal({**event, "tool_input": {"file_path": outside}}, tmp_path) is not None


@pytest.mark.parametrize("case", [
    ToolCall("Write", {"file_path": "_workspace/findings/code_review/a.md"}, False),
    ToolCall("Write", {"file_path": "_workspace/findings/code_review/../a.json"}, True),
    ToolCall("Write", {"file_path": "src/text_to_sql/ir.py"}, True),
])
def test_code_reviewer_writes_only_its_document(case: ToolCall, tmp_path: Path) -> None:
    event = {"agent_type": "code-reviewer", "tool_name": case.tool, "tool_input": case.tool_input}
    assert (agent_reads.refusal(event, tmp_path) is not None) is case.refused


@pytest.mark.parametrize("case", [
    ToolCall("Write", {"file_path": "_workspace/questions/feat/a/test.jsonl"}, False),
    ToolCall("Write", {"file_path": "_workspace/questions/../findings/a.json"}, True),
    ToolCall("Write", {"file_path": "eval/test.jsonl"}, True),
])
def test_question_writer_writes_only_questions(case: ToolCall, tmp_path: Path) -> None:
    event = {"agent_type": "question-writer", "tool_name": case.tool, "tool_input": case.tool_input}
    assert (agent_reads.refusal(event, tmp_path) is not None) is case.refused


def test_other_sessions_are_not_checked(tmp_path: Path) -> None:
    event = {"tool_name": "Read", "tool_input": {"file_path": "docs/plan.md"}}
    assert agent_reads.refusal(event, tmp_path) is None
    assert agent_reads.refusal({**event, "agent_type": "reader"}, tmp_path) is None


CHANGED = [
    "src/text_to_sql/ir.py", "scripts/evaluate.py", "eval/dev.jsonl", "ontology/CLAUDE.md", "ontology/glossary.yaml",
    "tests/test_ir.py", "eval/runs/a.jsonl", "eval/costs.csv", "docs/plan.md",
]


def test_only_outputs_that_need_another_evaluation_are_stale() -> None:
    script = (
        f"import {{ evaluatedOutputs, readConfig }} from '{(ROOT / '.claude/harness/scripts/lib.mjs').as_uri()}';"
        f"const root = {json.dumps(str(ROOT))};"
        f"console.log(JSON.stringify(evaluatedOutputs(root, {json.dumps(CHANGED)}, readConfig(root))));"
    )
    command = ["node", "--input-type=module", "-e", script]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=True)
    assert json.loads(result.stdout) == [
        "src/text_to_sql/ir.py", "scripts/evaluate.py", "eval/dev.jsonl", "ontology/glossary.yaml",
    ]


class AgentWrite(NamedTuple):
    agent: str
    path: str
    allowed: bool


def write_is_allowed(agent: str, path: str) -> bool:
    event = json.dumps({
        "agent_type": agent, "tool_name": "Write", "cwd": str(ROOT), "tool_input": {"file_path": path, "content": ""},
    })
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)}
    guard, reads = (
        subprocess.run(command, input=event, env=env, capture_output=True, text=True, encoding="utf-8")
        for command in (
            ["node", str(ROOT / ".claude/harness/scripts/guard.mjs")],
            [sys.executable, str(ROOT / ".claude/hooks/agent_reads.py")],
        )
    )
    assert guard.returncode == 0, guard.stderr
    return not guard.stdout and reads.returncode == 0


@pytest.mark.parametrize("case", [
    AgentWrite("question-writer", "_workspace/questions/feat/a/test.jsonl", True),
    AgentWrite("question-writer", "_workspace/questions/../findings/a.json", False),
    AgentWrite("question-writer", "_workspace/findings/a.json", False),
    AgentWrite("question-writer", "eval/test.jsonl", False),
    AgentWrite("code-reviewer", "_workspace/findings/code_review/a.md", True),
    AgentWrite("code-reviewer", "_workspace/questions/a.md", False),
    AgentWrite("pr-reviewer", "_workspace/questions/a.json", False),
], ids=lambda case: f"{case.agent}-{case.path}")
def test_registered_hooks_agree_on_where_agents_write(case: AgentWrite) -> None:
    assert write_is_allowed(case.agent, case.path) is case.allowed
