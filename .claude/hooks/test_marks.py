"""커밋에 적은 테스트 표시와, 검토자가 그 테스트의 기대값을 따로 구해 적은 파일을 본다."""

import json
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

type PathLike = str | Path

UNIT_PATHS = ("src/", "sql/", "ontology/")
MARK = re.compile(r"^테스트: (없음\(.+\)|test_\w+(?:, test_\w+)*)$", re.MULTILINE)
COMMIT_COMMAND = re.compile(r"\bgit\b[^\n|;&]*\bcommit\b")
PR_COMMAND = re.compile(r"\bgh\b[^\n|;&]*\bpr\s+(?:create|new)\b")
FIELDS = ("expected", "canon", "wrong_reading")
REVIEWER = "pr-reviewer"


def git(*args: str, cwd: PathLike = ".") -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout.strip("\n")


def findings_dir(cwd: PathLike = ".") -> Path:
    root = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd)).parent
    return root / "_workspace" / "findings" / git("branch", "--show-current", cwd=cwd)


def is_unit(message: str, files: list[str]) -> bool:
    return "Co-Authored-By: Claude" in message and any(
        f.startswith(UNIT_PATHS) and Path(f).name != "CLAUDE.md" for f in files
    )


def units(cwd: PathLike = ".") -> Iterator[tuple[str, str, str | None]]:
    log = git("log", "origin/main..HEAD", "--no-merges", "--name-only", "--format=%x1e%H%x1f%B%x1f%N%x1f", cwd=cwd)
    for entry in log.split("\x1e")[1:]:
        commit, message, note, files = entry.split("\x1f")
        if is_unit(message, files.split("\n")):
            mark = MARK.search(message) or MARK.search(note)
            yield commit, message.split("\n")[0], mark and mark.group(1)


def names_in(mark: str | None) -> list[str]:
    return [] if mark is None or mark.startswith("없음") else mark.split(", ")


def defined_tests(cwd: PathLike = ".") -> set[str]:
    root = Path(git("rev-parse", "--show-toplevel", cwd=cwd))
    return {
        name
        for file in (root / "tests").rglob("*.py")
        for name in re.findall(r"^def (test_\w+)\(", file.read_text(encoding="utf-8"), re.MULTILINE)
    }


def removed_later(commit: str, names: list[str], cwd: PathLike = ".") -> list[str]:
    """그 커밋에는 있었지만 지금은 `tests/`에 없는 테스트."""
    defined = defined_tests(cwd) if names else set()
    if not (absent := [name for name in names if name not in defined]):
        return []
    root = git("rev-parse", "--show-toplevel", cwd=cwd)
    found = subprocess.run(
        ["git", "grep", "-hoE", r"^def test_\w+\(", commit, "--", "tests/*.py"],
        cwd=root, capture_output=True, text=True, encoding="utf-8",
    ).stdout
    then = set(re.findall(r"test_\w+", found))
    return [name for name in absent if name in then]


def problems(cwd: PathLike = ".") -> list[str]:
    marked = list(units(cwd))
    defined = defined_tests(cwd) if any(names_in(mark) for _, _, mark in marked) else set()
    found = []
    for commit, subject, mark in marked:
        if mark is None:
            found.append(
                f"{commit[:7]} {subject}: 커밋 메시지에 `테스트: <테스트 이름>`이나 `테스트: 없음(이유)` 줄이 없다."
                " `git commit --amend`로 더하고, 이미 push했으면 `git notes add -m '테스트: ...' <커밋>`으로 더해"
                " `git push origin refs/notes/commits`로 올린다."
            )
        elif absent := [
            name for name in names_in(mark)
            if name not in defined and name not in removed_later(commit, names_in(mark), cwd)
        ]:
            found.append(f"{commit[:7]} {subject}: 표시한 테스트가 `tests/`에 없다({', '.join(absent)}).")
    return found


def unfilled(entries: list[dict[str, Any]], cwd: PathLike = ".") -> list[str]:
    """표시한 테스트 가운데 기대값을 따로 구한 기록이 없거나 칸이 빈 것."""
    filled = {entry.get("test") for entry in entries if all(entry.get(field) for field in FIELDS)}
    marked = dict.fromkeys(
        name
        for commit, _, mark in units(cwd)
        for removed in [removed_later(commit, names_in(mark), cwd)]
        for name in names_in(mark)
        if name not in removed
    )
    return [name for name in marked if name not in filled]


def recorded(cwd: PathLike = ".") -> list[dict[str, Any]]:
    files = findings_dir(cwd).glob("expectations-r*.json")
    return [entry for file in files for entry in json.loads(file.read_text(encoding="utf-8"))]


def write_violation(file_path: str, content: str, cwd: PathLike = ".") -> str | None:
    target = Path(file_path)
    if target.parent.resolve() != findings_dir(cwd).resolve() or not re.fullmatch(
        r"expectations-r\d+\.json", target.name
    ):
        return f"검토자는 `{findings_dir(cwd).as_posix()}/expectations-r<N>.json`에만 쓴다."
    if missing := unfilled([*recorded(cwd), *json.loads(content)], cwd):
        fields = ", ".join(("test", *FIELDS))
        return f"기대값을 적지 않은 테스트가 있다({', '.join(missing)}). 칸은 {fields}이고 비우지 않는다."
    return None


def check(event: dict[str, Any]) -> list[str]:
    cwd = event.get("cwd", ".")
    name, tool = event["hook_event_name"], event.get("tool_name")
    tool_input = event.get("tool_input", {})
    command = tool_input.get("command", "")

    if name == "Stop":
        return [] if event.get("stop_hook_active") else problems(cwd)
    if tool == "Write":
        if event.get("agent_type") != REVIEWER:
            return []
        message = write_violation(tool_input["file_path"], tool_input["content"], cwd)
        return [message] if message else []
    if tool == "Agent":
        return problems(cwd) if tool_input.get("subagent_type") in ("code-evaluator", REVIEWER) else []
    if PR_COMMAND.search(command) and (missing := unfilled(recorded(cwd), cwd)):
        return [f"검토자가 기대값을 따로 구하지 않은 테스트가 있다({', '.join(missing)})."]
    if COMMIT_COMMAND.search(command):
        if name == "PreToolUse":
            return [] if "--amend" in command else problems(cwd)
        return [p for p in problems(cwd) if "--amend" in p]
    return []


if __name__ == "__main__":
    if sys.argv[1:] == ["list"]:
        for commit, subject, mark in units():
            removed = removed_later(commit, names_in(mark))
            gone = f" | 뒤에 지움: {', '.join(removed)}" if removed else ""
            print(f"{commit[:7]} {subject} | 테스트: {mark}{gone}")
    else:
        found = check(json.loads(sys.stdin.buffer.read().decode("utf-8")))
        if found:
            sys.stderr.buffer.write("\n".join(found).encode("utf-8"))
            sys.exit(2)
