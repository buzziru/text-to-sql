import json
from pathlib import Path
from typing import Any

from column_usage import places, texts
from session_usage import Result, measure


def row(role: str, *blocks: dict[str, Any], **extra: bool) -> str:
    return json.dumps({"type": role, "message": {"content": list(blocks)}, **extra})


def use(call_id: str, tool: str, **given: str) -> dict[str, Any]:
    return {"type": "tool_use", "id": call_id, "name": tool, "input": given}


def result(call_id: str, chars: int) -> dict[str, Any]:
    return {"type": "tool_result", "tool_use_id": call_id, "content": "가" * chars}


def test_session_usage_splits_lookups_into_runs() -> None:
    usage = measure([
        json.dumps({"type": "summary"}),
        json.dumps({"type": "user", "message": {"content": "시작"}}),
        row("assistant", use("1", "Read", file_path="docs/a.md"), use("2", "Bash", command="uv run pytest")),
        row("user", result("1", 5), result("2", 7)),
        row("assistant", use("3", "Grep", pattern="x")),
        row("user", result("3", 3)),
        row("assistant", use("3", "Grep", pattern="x")),
        row("user", result("3", 3)),
        row("assistant", use("s", "Read", file_path="b.md"), isSidechain=True),
        row("user", result("s", 100), isSidechain=True),
        row("assistant", use("4", "Agent", subagent_type="reader")),
        row("user", result("4", 1)),
        row("assistant", use("4", "Agent", subagent_type="reader")),
        row("assistant", use("5", "Read", file_path="c.md"), use("e", "Edit", file_path="c.md")),
        row("user", result("5", 2), result("e", 1)),
        row("user", {"type": "text", "text": "다음"}),
        row("assistant", use("6", "Read", file_path="d.md")),
        row("user", result("6", 4)),
    ])
    assert usage.runs == [
        [Result(5, "Read", "a.md"), Result(3, "Grep", "x")],
        [Result(2, "Read", "c.md")],
        [Result(4, "Read", "d.md")],
    ]
    assert [found.chars for found in usage.results] == [5, 7, 3, 1, 2, 1, 4]
    assert usage.agents == {"reader": 1}


def test_column_usage_needs_table_and_column_in_the_same_text() -> None:
    sources = {
        "SQL": {"both": "select price from gold.items", "other_table": "select price from gold.orders"},
        "평가셋": {"D01": "select unit_price from gold.items"},
    }
    assert places("items", "price", sources) == {"SQL": ["both"]}


def test_column_usage_keeps_files_with_the_same_name(tmp_path: Path) -> None:
    for folder in ("business_rules", "metrics"):
        (tmp_path / "ontology" / folder).mkdir(parents=True)
        (tmp_path / "ontology" / folder / "late.yaml").write_text(folder, encoding="utf-8")
    assert texts(tmp_path)["온톨로지"] == {
        "ontology/business_rules/late": "business_rules",
        "ontology/metrics/late": "metrics",
    }
