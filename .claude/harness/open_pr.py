"""PR 생성 검사를 돌리고 통과하면 PR을 연다.

클라우드 세션에서는 `gh pr`이 막히므로 REST API를 쓴다.

uv run --no-sync python .claude/harness/open_pr.py --head <브랜치> --title <제목> --body-file <파일>
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKS = (
    ["node", str(ROOT / ".claude/harness/scripts/guard.mjs")],
    [sys.executable, str(ROOT / ".claude/hooks/test_marks.py")],
)


def slug(url: str) -> str:
    """원격 주소에서 `소유자/저장소`를 뽑는다. 클라우드의 원격 주소는 프록시를 가리킨다."""
    found = re.search(r"([^/:]+/[^/]+?)(?:\.git)?/?$", url.strip())
    if not found:
        raise ValueError(f"원격 주소에서 저장소 이름을 찾지 못했다: {url}")
    return found[1]


def refusal(head: str, body: Path, checks: tuple[list[str], ...] = CHECKS, root: Path = ROOT) -> str | None:
    """PR 생성 hook에 같은 요청을 보내 막는 까닭을 받는다."""
    event = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "cwd": str(root),
        "tool_input": {"command": f'gh pr create --head {head} --body-file "{body.as_posix()}"'},
    }
    for check in checks:
        run = subprocess.run(check, cwd=root, input=json.dumps(event).encode(), capture_output=True)
        said = (run.stdout + run.stderr).decode("utf-8", "replace").strip()
        if run.returncode or '"deny"' in said:
            return said or f"{check[-1]}이 코드 {run.returncode}로 끝났다."
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--head", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--body-file", required=True, type=Path)
    args = parser.parse_args()

    body = args.body_file.resolve()
    if reason := refusal(args.head, body):
        print(reason, file=sys.stderr)
        return 1
    origin = subprocess.run(
        ["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True, text=True, check=True,
    )
    request = {"title": args.title, "head": args.head, "base": "main", "body": body.read_text(encoding="utf-8")}
    made = subprocess.run(
        ["gh", "api", f"repos/{slug(origin.stdout)}/pulls", "--input", "-", "--jq", ".html_url"],
        cwd=ROOT, input=json.dumps(request).encode(), capture_output=True,
    )
    sys.stdout.buffer.write(made.stdout)
    sys.stderr.buffer.write(made.stderr)
    return made.returncode


if __name__ == "__main__":
    sys.exit(main())
