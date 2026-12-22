from dataclasses import dataclass
from pathlib import Path

import pytest

import test_handoff as hook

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


@pytest.mark.parametrize("path, message, blocked", [
    ("src/a.py", "feat: a" + CLAUDE, True),
    ("src/a.py", "feat: a\n\n테스트: 없음()" + CLAUDE, True),
    ("src/a.py", "feat: a\n\n테스트: 맡김" + CLAUDE, True),
    ("src/a.py", "feat: a\n\n테스트: 없음(이름만 바꿈)" + CLAUDE, False),
    ("src/a.py", "사용자 커밋", False),
    ("sql/gold/a.sql", "feat: a" + CLAUDE, True),
    ("ontology/metrics/a.yaml", "feat: a" + CLAUDE, True),
    ("docs/a.md", "docs: a" + CLAUDE, False),
    ("eval/dev.jsonl", "feat: a" + CLAUDE, False),
    ("ontology/CLAUDE.md", "docs: a" + CLAUDE, False),
])
def test_unit_without_mark_or_handoff_is_blocked_at_every_point(
    repo: Repo, path: str, message: str, blocked: bool
) -> None:
    repo(path, message)
    assert bool(send(repo, "Stop")) is blocked
    assert bool(send(repo, "PreToolUse", "Agent", subagent_type="code-evaluator")) is blocked
    assert bool(send(repo, "PreToolUse", "Bash", command="git add a && git commit -m b")) is blocked


def test_calling_test_author_with_the_commit_clears_it(repo: Repo) -> None:
    commit = repo("sql/gold/a.sql", "feat: a\n\n테스트: 맡김" + CLAUDE)
    prompt = f"맡긴 커밋: {commit[:7]}\n\n1. 값 대조"
    call = {"subagent_type": "test-author", "prompt": prompt}
    assert not send(repo, "PreToolUse", "Agent", **call)
    assert send(repo, "Stop")
    send(repo, "PostToolUse", "Agent", **call)
    assert not send(repo, "Stop")
    hook.git("commit", "-q", "--amend", "-m", "feat: 제목 고침\n\n테스트: 맡김" + CLAUDE, cwd=repo.cwd)
    assert hook.git("rev-parse", "HEAD", cwd=repo.cwd) != commit
    assert not send(repo, "Stop")
    repo("src/b.py", "feat: b\n\n테스트: 맡김" + CLAUDE)
    assert len(send(repo, "Stop")) == 1


@pytest.mark.parametrize("body, blocked", [
    ("1. a\n2. b\n3. c", False),
    ("1. a\n2. b\n3. c\n4. d", True),
    ("- a", True),
])
def test_test_author_call_takes_at_most_three_numbered_tests(repo: Repo, body: str, blocked: bool) -> None:
    commit = repo("src/a.py", "feat: a\n\n테스트: 맡김" + CLAUDE)
    prompt = f"맡긴 커밋: {commit}\n{body}"
    assert bool(send(repo, "PreToolUse", "Agent", subagent_type="test-author", prompt=prompt)) is blocked


def test_test_author_call_needs_a_commit_of_this_branch(repo: Repo) -> None:
    repo("src/a.py", "feat: a\n\n테스트: 맡김" + CLAUDE)
    for prompt in ("1. a", "맡긴 커밋: 0000000\n1. a"):
        assert send(repo, "PreToolUse", "Agent", subagent_type="test-author", prompt=prompt)


def test_missing_mark_is_reported_after_commit_and_can_be_amended(repo: Repo) -> None:
    repo("src/a.py", "feat: a" + CLAUDE)
    assert send(repo, "PostToolUse", "Bash", command="git commit -m a")
    assert not send(repo, "PreToolUse", "Bash", command="git commit --amend -m a")


def test_stop_does_not_block_twice(repo: Repo) -> None:
    repo("src/a.py", "feat: a" + CLAUDE)
    assert not hook.check({"hook_event_name": "Stop", "stop_hook_active": True, "cwd": repo.cwd})
