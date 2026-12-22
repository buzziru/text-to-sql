import json
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

type PathLike = str | Path

UNIT_PATHS = ("src/", "sql/", "ontology/")
MAX_TESTS = 3
MARK = re.compile(r"^테스트: (맡김|없음\(.+\))$", re.MULTILINE)
HANDED = re.compile(r"^맡긴 커밋: (.+)$", re.MULTILINE)
TEST_ITEM = re.compile(r"^\d+\. ", re.MULTILINE)
COMMIT_COMMAND = re.compile(r"\bgit\b[^\n|;&]*\bcommit\b")


def git(*args: str, cwd: PathLike = ".") -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout.strip("\n")


def state_file(cwd: PathLike = ".") -> Path:
    root = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd)).parent
    return root / "_workspace" / "test_handoff" / f"{git('branch', '--show-current', cwd=cwd)}.txt"


def patch_id(commit: str, cwd: PathLike = ".") -> str:
    diff = subprocess.run(["git", "show", commit], cwd=cwd, capture_output=True, check=True).stdout
    result = subprocess.run(["git", "patch-id", "--stable"], cwd=cwd, input=diff, capture_output=True, check=True)
    return result.stdout.decode().split()[0]


def handed_patches(cwd: PathLike = ".") -> set[str]:
    path = state_file(cwd)
    return set(path.read_text(encoding="utf-8").split()) if path.exists() else set()


def is_unit(message: str, files: list[str]) -> bool:
    return "Co-Authored-By: Claude" in message and any(
        f.startswith(UNIT_PATHS) and Path(f).name != "CLAUDE.md" for f in files
    )


def units(cwd: PathLike = ".") -> Iterator[tuple[str, str, str | None]]:
    log = git("log", "origin/main..HEAD", "--no-merges", "--name-only", "--format=%x1e%H%x1f%B%x1f", cwd=cwd)
    for entry in log.split("\x1e")[1:]:
        commit, message, files = entry.split("\x1f")
        if is_unit(message, files.split("\n")):
            mark = MARK.search(message)
            yield commit, message.split("\n")[0], mark and mark.group(1)


def problems(cwd: PathLike = ".") -> list[str]:
    handed = handed_patches(cwd)
    found = []
    for commit, subject, mark in units(cwd):
        if mark is None:
            found.append(
                f"{commit[:7]} {subject}: 커밋 메시지에 `테스트: 맡김`이나 `테스트: 없음(이유)` 줄이 없다."
                " `git commit --amend`로 더한다."
            )
        elif mark == "맡김" and patch_id(commit, cwd) not in handed:
            found.append(f"{commit[:7]} {subject}: `테스트: 맡김`인데 `test-author`를 부르지 않았다.")
    return found


def handed_in(prompt: str, cwd: PathLike = ".") -> list[str]:
    line = HANDED.search(prompt)
    known = [commit for commit, _, _ in units(cwd)]
    names = re.findall(r"[0-9a-f]{7,40}", line.group(1)) if line else []
    return [commit for commit in known if any(commit.startswith(name) for name in names)]


def call_violation(prompt: str, cwd: PathLike = ".") -> str | None:
    if not handed_in(prompt, cwd):
        return "`test-author` 지시문에 이 브랜치의 커밋을 적은 `맡긴 커밋: <해시>` 줄이 없다."
    count = len(TEST_ITEM.findall(prompt))
    if not 1 <= count <= MAX_TESTS:
        return f"`test-author`에는 테스트를 `1. ` 꼴의 번호 목록으로 1~{MAX_TESTS}개 맡긴다. 지금 {count}개다."
    return None


def check(event: dict[str, Any]) -> list[str]:
    cwd = event.get("cwd", ".")
    name, tool = event["hook_event_name"], event.get("tool_name")
    tool_input = event.get("tool_input", {})
    agent, prompt = tool_input.get("subagent_type"), tool_input.get("prompt", "")
    command = tool_input.get("command", "")

    if name == "Stop":
        return [] if event.get("stop_hook_active") else problems(cwd)
    if tool == "Agent" and agent == "test-author":
        if name == "PreToolUse":
            message = call_violation(prompt, cwd)
            return [message] if message else []
        path = state_file(cwd)
        path.parent.mkdir(parents=True, exist_ok=True)
        patches = handed_patches(cwd) | {patch_id(commit, cwd) for commit in handed_in(prompt, cwd)}
        path.write_text("\n".join(sorted(patches)) + "\n", encoding="utf-8")
        return []
    if tool == "Agent" and agent == "code-evaluator" and name == "PreToolUse":
        return problems(cwd)
    if COMMIT_COMMAND.search(command):
        if name == "PreToolUse":
            return [] if "--amend" in command else problems(cwd)
        return [p for p in problems(cwd) if "--amend" in p]
    return []


if __name__ == "__main__":
    if sys.argv[1:] == ["list"]:
        for commit, subject, mark in units():
            print(f"{commit[:7]} {subject} | 테스트: {mark}")
    else:
        found = check(json.loads(sys.stdin.buffer.read().decode("utf-8")))
        if found:
            sys.stderr.buffer.write("\n".join(found).encode("utf-8"))
            sys.exit(2)
