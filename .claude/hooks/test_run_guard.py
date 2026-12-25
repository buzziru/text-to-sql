import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from shell_guard import simple_commands

LAST_FAILED = Path(".pytest_cache/v/cache/lastfailed")
RUNNERS = {"uv", "pytest", "python"}
PARTIAL = ("-k", "-m", "--lf", "--last-failed", "--collect-only", "--co", "-h", "--help", "--version")


def full_run(words: list[str]) -> list[str] | None:
    """전체 테스트를 돌리는 명령이면 pytest의 인자를, 아니면 None을 낸다."""
    while words and re.match(r"\w+=", words[0]):
        words = words[1:]
    if not words or words[0] not in RUNNERS or words[:2] in (["uv", "add"], ["uv", "remove"]) or "pytest" not in words:
        return None
    args = words[words.index("pytest") + 1:]
    partial = any(arg.split("=")[0] in PARTIAL or ".py" in arg for arg in args)
    return None if partial else args


def refusal(event: dict[str, Any], root: Path) -> str | None:
    try:
        commands = list(simple_commands(event["tool_input"]["command"]))
    except ValueError:
        return None
    runs = [args for args in map(full_run, commands) if args is not None]
    if not runs:
        return None
    last_failed = root / LAST_FAILED
    failed = json.loads(last_failed.read_text(encoding="utf-8")) if last_failed.exists() else {}
    if failed and not any("--cache-clear" in args for args in runs):
        names = "\n".join(list(failed)[:10])
        return (
            f"직전에 실패한 테스트가 {len(failed)}개 남았다. "
            f"전체 테스트 전에 `uv run pytest -q --lf`로 이것만 통과시킨다. "
            f"지우거나 이름을 바꾼 테스트만 남았으면 `rm {LAST_FAILED.as_posix()}`로 실패 기록만 지운다.\n{names}"
        )
    ruff = subprocess.run(["ruff", "check", "--output-format", "concise"], cwd=root, capture_output=True, check=False)
    if ruff.returncode:
        return "전체 테스트 전에 ruff 오류를 고친다.\n" + ruff.stdout.decode("utf-8", errors="replace")[:2000]
    return None


if __name__ == "__main__":
    if message := refusal(json.loads(sys.stdin.buffer.read()), Path(os.environ["CLAUDE_PROJECT_DIR"])):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
