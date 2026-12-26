import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

import stale_terms

METRIC = "ontology/metrics/a.yaml"


def metric(aliases: str, metric_id: str = "item_count") -> str:
    return f"metrics:\n  - id: {metric_id}\n    aliases: {aliases}\n"


class Removal(NamedTuple):
    after: dict[str, str]
    removed: list[str]


@pytest.mark.parametrize("case", [
    Removal({METRIC: metric("[판매 수량]")}, ["판매 상품 수"]),
    Removal(
        {METRIC: metric("[]"), "ontology/glossary.yaml": "ambiguous_terms:\n  - term: 판매 상품 수\n"},
        ["판매 상품 수"],
    ),
    Removal(
        {METRIC: metric("[]"), "ontology/metrics/b.yaml": metric("[판매 상품 수]", "product_count")},
        ["판매 상품 수"],
    ),
    Removal({METRIC: metric("[판매 상품 수]", "sold_count")}, ["item_count", "판매 상품 수"]),
    Removal({METRIC: metric("[{text: 판매 상품 수, grain: day}]")}, []),
    Removal({"ontology/metrics/b.yaml": metric("[판매 상품 수]")}, []),
    Removal({}, ["item_count", "판매 상품 수"]),
])
def test_removed_names(case: Removal) -> None:
    assert stale_terms.removed_names({METRIC: metric("[판매 상품 수]")}, case.after) == case.removed


def test_lines_with_allows_particles_but_not_longer_ids() -> None:
    files = {"a.md": "판매 상품 수가 많다\n없음\n판매 상품 수", "b.py": "item_count_30d", "c.py": "x = item_count"}
    assert stale_terms.lines_with("판매 상품 수", files) == {"a.md": [1, 3]}
    assert stale_terms.lines_with("item_count", files) == {"c.py": [1]}


def test_related_documents_shows_unchanged_documents_only() -> None:
    before = {"skill.md": "`tester`를 평가 전에 부른다\n`other` 유지", "agent.md": "`tester` 정의", "x.md": "`other`"}
    after = before | {"skill.md": "`tester`를 단위마다 부른다\n`other` 유지"}
    assert stale_terms.related_documents(before, after) == {("skill.md", "tester"): ["agent.md"]}
    defined = {"agents/tester.md": "name: tester"}
    assert stale_terms.related_documents(before | defined, after | defined) == {
        ("skill.md", "tester"): ["agent.md", "agents/tester.md"]
    }
    assert stale_terms.related_documents(before, after | {"agent.md": "`tester` 새 정의"}) == {}


def test_report_counts_lines_when_many() -> None:
    before = {METRIC: metric("[도시]")}
    after = {METRIC: metric("[]"), "few.md": "도시"}
    assert stale_terms.report(before, after) == ["지운 이름 '도시'", "  few.md:1"]
    after["many.md"] = "도시\n" * stale_terms.MAX_LINES
    assert stale_terms.report(before, after) == ["지운 이름 '도시'", "  few.md: 1줄", "  many.md: 10줄"]


class SearchPath(NamedTuple):
    path: str
    expected: bool


@pytest.mark.parametrize("case", [
    SearchPath("eval/test.jsonl", True),
    SearchPath("eval/measured/test.jsonl", False),
    SearchPath("docs/data/data_dictionary.md", True),
    SearchPath("docs/data/data_quality.md", False),
    SearchPath("notebooks/CLAUDE.md", False),
    SearchPath(".claude/harness/CHANGELOG.md", False),
])
def test_records_are_not_searched(case: SearchPath) -> None:
    assert stale_terms.is_target(case.path) is case.expected


def test_unchanged_crlf_file_reads_the_same_from_commit_and_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.md").write_bytes("첫 줄\r\n둘째 줄\r\n".encode())
    for args in (
        ["init", "-q"],
        ["config", "core.autocrlf", "true"],
        ["add", "a.md"],
        ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x"],
    ):
        subprocess.run(["git", *args], check=True, capture_output=True)
    assert stale_terms.files_at("HEAD") == stale_terms.files_in_worktree() == {"a.md": "첫 줄\n둘째 줄\n"}
