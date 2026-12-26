import json
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import pytest

import test_marks as hook

CLAUDE = "\n\nCo-Authored-By: Claude <noreply@anthropic.com>"


@dataclass
class Repo:
    cwd: Path

    def __call__(self, path: str, message: str) -> str:
        file = self.cwd / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(message, encoding="utf-8")
        hook.git("add", path, cwd=self.cwd)
        hook.git("commit", "-q", "-m", message, cwd=self.cwd)
        return hook.git("rev-parse", "HEAD", cwd=self.cwd)


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    def run(*args: str) -> None:
        hook.git(*args, cwd=tmp_path)

    run("init", "-q", "-b", "main")
    run("config", "user.name", "t")
    run("config", "user.email", "t@example.com")
    run("commit", "-q", "--allow-empty", "-m", "base")
    run("update-ref", "refs/remotes/origin/main", "HEAD")
    run("switch", "-q", "-c", "feat/topic")

    return Repo(tmp_path)


def send(repo: Repo, name: str, tool: str | None = None, **tool_input: str) -> list[str]:
    return hook.check({"hook_event_name": name, "tool_name": tool, "tool_input": tool_input, "cwd": repo.cwd})


class UnitCommit(NamedTuple):
    path: str
    message: str
    blocked: bool


@pytest.mark.parametrize("case", [
    UnitCommit("src/a.py", "feat: a" + CLAUDE, True),
    UnitCommit("src/a.py", "feat: a\n\n테스트: 없음()" + CLAUDE, True),
    UnitCommit("src/a.py", "feat: a\n\n테스트: test_absent" + CLAUDE, True),
    UnitCommit("src/a.py", "feat: a\n\n테스트: test_known, test_absent" + CLAUDE, True),
    UnitCommit("src/a.py", "feat: a\n\n테스트: test_known" + CLAUDE, False),
    UnitCommit("src/a.py", "feat: a\n\n테스트: 없음(이름만 바꿈)" + CLAUDE, False),
    UnitCommit("src/a.py", "사용자 커밋", False),
    UnitCommit("sql/gold/a.sql", "feat: a" + CLAUDE, True),
    UnitCommit("ontology/metrics/a.yaml", "feat: a" + CLAUDE, True),
    UnitCommit("docs/a.md", "docs: a" + CLAUDE, False),
    UnitCommit("eval/dev.jsonl", "feat: a" + CLAUDE, False),
    UnitCommit("ontology/CLAUDE.md", "docs: a" + CLAUDE, False),
])
def test_unit_without_mark_or_with_an_absent_test_is_blocked_at_every_point(repo: Repo, case: UnitCommit) -> None:
    repo("tests/test_a.py", "def test_known() -> None: ...")
    repo(case.path, case.message)
    assert bool(send(repo, "Stop")) is case.blocked
    for agent in ("code-evaluator", "pr-reviewer"):
        assert bool(send(repo, "PreToolUse", "Agent", subagent_type=agent)) is case.blocked
    assert bool(send(repo, "PreToolUse", "Bash", command="git add a && git commit -m b")) is case.blocked


def entry(test: str, **changed: str) -> dict[str, str]:
    return {"test": test, "expected": "3", "canon": "src/a.py:1", "wrong_reading": "주문 전체로 셈"} | changed


class Record(NamedTuple):
    name: str
    entries: list[dict[str, str]]
    blocked: bool


@pytest.mark.parametrize("case", [
    Record("expectations-r1.json", [entry("test_a"), entry("test_b")], False),
    Record("expectations-r1.json", [entry("test_a")], True),
    Record("expectations-r1.json", [entry("test_a"), entry("test_b", wrong_reading="")], True),
    Record("r1.json", [entry("test_a"), entry("test_b")], True),
])
def test_reviewer_writes_an_expectation_for_every_marked_test(repo: Repo, case: Record) -> None:
    repo("src/a.py", "feat: a\n\n테스트: test_a, test_b" + CLAUDE)
    file = repo.cwd / "_workspace/findings/feat/topic" / case.name
    content = json.dumps(case.entries, ensure_ascii=False)
    event = {
        "hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": repo.cwd,
        "tool_input": {"file_path": str(file), "content": content},
    }
    assert bool(hook.check(event | {"agent_type": "pr-reviewer"})) is case.blocked
    assert not hook.check(event | {"agent_type": "code-evaluator"})

    assert send(repo, "PreToolUse", "Bash", command="gh pr new --head feat/topic")
    file.parent.mkdir(parents=True)
    file.write_text(content, encoding="utf-8")
    assert bool(send(repo, "PreToolUse", "Bash", command="gh pr create --head feat/topic")) is case.blocked


def test_missing_mark_is_reported_after_commit_and_can_be_amended(repo: Repo) -> None:
    repo("src/a.py", "feat: a" + CLAUDE)
    assert send(repo, "PostToolUse", "Bash", command="git commit -m a")
    assert not send(repo, "PreToolUse", "Bash", command="git commit --amend -m a")


class Note(NamedTuple):
    text: str
    blocked: bool


@pytest.mark.parametrize("case", [
    Note("테스트: 없음(이름만 바꿈)", False),
    Note("테스트: test_absent", True),
    Note("이름만 바꿈", True),
])
def test_mark_of_a_pushed_commit_is_read_from_its_note(repo: Repo, case: Note) -> None:
    commit = repo("src/a.py", "feat: a" + CLAUDE)
    hook.git("notes", "add", "-m", case.text, commit, cwd=repo.cwd)
    assert bool(send(repo, "Stop")) is case.blocked


def test_stop_does_not_block_twice(repo: Repo) -> None:
    repo("src/a.py", "feat: a" + CLAUDE)
    assert not hook.check({"hook_event_name": "Stop", "stop_hook_active": True, "cwd": repo.cwd})


def test_marked_test_can_be_removed_by_a_later_commit(repo: Repo) -> None:
    file = repo.cwd / "tests/test_a.py"
    file.parent.mkdir()
    file.write_text("def test_kept() -> None: ...\ndef test_gone() -> None: ...\n", encoding="utf-8")
    hook.git("add", "tests/test_a.py", cwd=repo.cwd)
    commit = repo("src/a.py", "feat: a\n\n테스트: test_kept, test_gone" + CLAUDE)
    file.write_text("def test_kept() -> None: ...\n", encoding="utf-8")
    assert not send(repo, "PreToolUse", "Bash", command="git commit -m b")
    assert hook.removed_later(commit, ["test_kept", "test_gone", "test_absent"], repo.cwd) == ["test_gone"]
    assert hook.unfilled([], repo.cwd) == ["test_kept"]
