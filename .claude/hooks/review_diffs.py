import json
import subprocess
import sys
from pathlib import Path

type PathLike = str | Path

AGENT_DIFFS = {"code-evaluator": "outputs.diff", "pr-reviewer": "rest.diff"}
UNREVIEWED = "docs/retrospectives/"


def git(*args: str, cwd: PathLike = ".") -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout.strip()


def main_root(cwd: PathLike = ".") -> Path:
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd)).parent


def is_output(path: str, outputs: list[str]) -> bool:
    return Path(path).name != "CLAUDE.md" and any(path.startswith(o) for o in outputs)


def split_files(files: list[str], outputs: list[str]) -> dict[str, list[str]]:
    reviewed = [f for f in files if not f.startswith(UNREVIEWED)]
    return {
        "outputs.diff": [f for f in reviewed if is_output(f, outputs)],
        "rest.diff": [f for f in reviewed if not is_output(f, outputs)],
    }


def last_evaluated_commit(findings_dir: Path) -> str | None:
    rounds = sorted(findings_dir.glob("r*.json"), key=lambda p: int(p.stem[1:]))
    if not rounds:
        return None
    return json.loads(rounds[-1].read_text(encoding="utf-8"))["commit"]


def pick_base(explicit: str | None, findings_dir: Path) -> str | None:
    return explicit or last_evaluated_commit(findings_dir)


def review_dir(root: Path, task: str, head: str) -> Path:
    return root / "_workspace" / "review" / task / head[:12]


def make(cwd: PathLike = ".", base: str | None = None) -> None:
    root = main_root(cwd)
    worktree = Path(git("rev-parse", "--show-toplevel", cwd=cwd))
    task = git("branch", "--show-current", cwd=cwd)
    head = git("rev-parse", "HEAD", cwd=cwd)
    outputs = json.loads((worktree / ".claude" / "harness" / "config.json").read_text(encoding="utf-8"))["outputs"]
    base = pick_base(base, root / "_workspace" / "findings" / task) or git("merge-base", "origin/main", "HEAD", cwd=cwd)
    files = git("diff", "--name-only", f"{base}..{head}", cwd=cwd).splitlines()
    out = review_dir(root, task, head)
    out.mkdir(parents=True, exist_ok=True)
    for name, paths in split_files(files, outputs).items():
        diff = git("diff", f"{base}..{head}", "--", *paths, cwd=cwd) if paths else ""
        (out / name).write_text(diff + "\n", encoding="utf-8")
        print(f"{(out / name).as_posix()} ({len(paths)} files, base {base[:12]})")


def violation(agent: str | None, prompt: str, diff_dir: Path) -> str | None:
    if agent not in AGENT_DIFFS:
        return None
    name = AGENT_DIFFS[agent]
    expected = (diff_dir / name).as_posix()
    if not (diff_dir / name).exists():
        return f"{expected}가 없다. `uv run python .claude/hooks/review_diffs.py make`로 만든 뒤 부른다."
    if f"{diff_dir.parent.name}/{diff_dir.name}/{name}" not in prompt.replace("\\", "/"):
        return f"{agent} 지시문에 지금 커밋의 {expected} 경로가 없다. 그 경로를 넣어 다시 부른다."
    return None


def guard() -> None:
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    tool_input = event.get("tool_input", {})
    cwd = event.get("cwd", ".")
    root = main_root(cwd)
    diff_dir = review_dir(root, git("branch", "--show-current", cwd=cwd), git("rev-parse", "HEAD", cwd=cwd))
    message = violation(tool_input.get("subagent_type"), tool_input.get("prompt", ""), diff_dir)
    if message:
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(base=sys.argv[3] if sys.argv[2:3] == ["--base"] else None)
    else:
        guard()
