import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
import resume_branch

NEW = "claude/new"


def git(folder: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath="]
    return subprocess.run(
        ["git", *identity, *args], cwd=folder, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(folder: Path, name: str, message: str = "") -> None:
    (folder / name).write_text(name)
    git(folder, "add", name)
    git(folder, "commit", "-q", "-m", message or name)


@pytest.fixture
def session(tmp_path: Path) -> Path:
    """`main`, `records`, 병합된 브랜치가 원격에 있고, 새 브랜치에서 막 시작한 세션의 폴더."""
    origin = tmp_path / "origin"
    git(tmp_path, "init", "-q", "-b", "main", str(origin))
    commit(origin, "first")
    git(origin, "branch", "feat/merged")
    git(origin, "switch", "-q", "--orphan", "records")
    commit(origin, "handoff.md")
    git(origin, "switch", "-q", "main")
    commit(origin, "second")
    git(tmp_path, "clone", "-q", str(origin), "session")
    git(tmp_path / "session", "switch", "-q", "-c", NEW)
    return tmp_path / "session"


def push_work(session: Path, *names: str) -> None:
    origin = session.parent / "origin"
    for name in names:
        git(origin, "switch", "-q", "-c", name, "main")
        commit(origin, "CLAUDE.md", name)
    git(origin, "switch", "-q", "main")


def branch(session: Path) -> str:
    return git(session, "branch", "--show-current")


def test_moves_to_the_only_unmerged_branch(session: Path) -> None:
    push_work(session, "feat/a")
    said = "\n".join(resume_branch.resume(session))
    assert branch(session) == "feat/a"
    assert git(session, "rev-parse", "--abbrev-ref", "@{upstream}") == "origin/feat/a"
    assert git(session, "branch", "--list", NEW) == ""
    assert "feat/a" in said
    assert "CLAUDE.md" in said


def test_moves_to_the_branch_the_session_started_from(session: Path) -> None:
    push_work(session, "feat/a", "feat/b")
    git(session, "fetch", "-q")
    git(session, "reset", "-q", "--hard", "origin/feat/b")
    commit(session.parent / "origin", "third")
    resume_branch.resume(session)
    assert branch(session) == "feat/b"


class Stay(NamedTuple):
    work: list[str]
    committed: bool
    edited: bool
    told: list[str]


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(Stay([], False, False, []), id="no-work"),
        pytest.param(Stay(["feat/a", "feat/b"], False, False, ["feat/a", "feat/b"]), id="several"),
        pytest.param(Stay(["feat/a"], True, False, ["feat/a"]), id="own-commit"),
        pytest.param(Stay(["feat/a"], False, True, ["feat/a"]), id="own-edit"),
    ],
)
def test_stays(session: Path, case: Stay) -> None:
    push_work(session, *case.work)
    if case.committed:
        commit(session, "mine")
    if case.edited:
        (session / "first").write_text("edited")
    said = "\n".join(resume_branch.resume(session))
    assert branch(session) == NEW
    assert bool(said) == bool(case.told)
    assert all(name in said for name in case.told)


def test_ignores_a_branch_deleted_on_the_remote(session: Path) -> None:
    push_work(session, "feat/a")
    git(session, "fetch", "-q")
    git(session.parent / "origin", "branch", "-D", "feat/a")
    assert resume_branch.resume(session) == []
    assert branch(session) == NEW
