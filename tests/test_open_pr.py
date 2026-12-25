import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import open_pr
import pr_path
import pytest


class Call(NamedTuple):
    event: dict[str, str | dict[str, str]]
    blocked: bool


def shell(command: str) -> dict[str, str | dict[str, str]]:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


CALLS = [
    Call(shell("gh api repos/o/r/pulls -f title=x -f head=b"), True),
    Call(shell("git push && gh api -X POST 'repos/o/r/pulls' --input body.json"), True),
    Call(shell("gh api repos/o/r/pulls \\\n  --field title=x"), True),
    Call(shell("gh api -f title='A & B; C' repos/o/r/pulls"), True),
    Call(shell("gh api graphql -f query='mutation {\n createPullRequest(input: {}) { clientMutationId } }'"), True),
    Call(shell("gh api -H 'X-A: b' graphql -f query='mutation { createPullRequest(input: {}) { id } }'"), True),
    Call({"tool_name": "mcp__github__create_pull_request", "tool_input": {}}, True),
    Call(shell("gh api graphql -f query='{ viewer { login } }'"), False),
    Call(shell("gh api repos/o/r/pulls"), False),
    Call(shell("gh api -X GET repos/o/r/pulls -f state=open"), False),
    Call(shell("gh api -X PATCH repos/o/r/pulls/3 -F body=@body.md"), False),
    Call(shell("uv run python .claude/harness/open_pr.py --head b --title x --body-file b.md"), False),
]


@pytest.mark.parametrize("call", CALLS, ids=lambda call: str(call.event["tool_input"])[:60])
def test_only_unchecked_pr_creation_is_blocked(call: Call) -> None:
    assert pr_path.bypasses(call.event) is call.blocked


@pytest.mark.parametrize("url", [
    "https://github.com/owner/repo.git\n",
    "git@github.com:owner/repo.git",
    "http://local_proxy@127.0.0.1:4000/git/owner/repo",
])
def test_repository_name_comes_from_any_remote_address(url: str) -> None:
    assert open_pr.slug(url) == "owner/repo"


class Check(NamedTuple):
    code: str
    refused: bool


@pytest.mark.parametrize("check", [
    Check("pass", False),
    Check("print('{\"permissionDecision\":\"deny\"}')", True),
    Check("raise SystemExit(2)", True),
    Check("import json, sys; assert '--head b ' in json.load(sys.stdin)['tool_input']['command']", False),
], ids=lambda check: check.code[:30])
def test_pr_is_refused_when_a_check_refuses_or_breaks(check: Check, tmp_path: Path) -> None:
    said = open_pr.refusal("b", tmp_path / "body.md", ([sys.executable, "-c", check.code],))
    assert (said is not None) is check.refused


def test_real_check_reads_the_branch_from_the_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    said = open_pr.refusal("feat/no-such-branch", tmp_path / "body.md", open_pr.CHECKS[:1], tmp_path)
    assert said and "feat/no-such-branch" in said
