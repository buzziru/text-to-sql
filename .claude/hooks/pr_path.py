"""PreToolUse: PR 생성 검사를 거치지 않는 길로 PR을 여는 것을 막는다."""

import json
import re
import sys
from typing import Any

API = re.compile(r"""\bgh\s+api\b(?:"[^"]*"|'[^']*'|[^\n|;&"'])*""")
PULLS = re.compile(r"/pulls(?=[\"'\s]|$)")
GRAPHQL = re.compile(r"\bgh\s+api\b.*\bgraphql\b.*\bcreatePullRequest\b", re.DOTALL)
WRITES = re.compile(r"(?:-X|--method)[\s=]*[\"']?POST|\s-[fF]\b|\s--(?:raw-)?field\b|\s--input\b", re.IGNORECASE)
READS = re.compile(r"(?:-X|--method)[\s=]*[\"']?GET", re.IGNORECASE)

MESSAGE = (
    "이 길로 열면 PR 생성 검사를 거치지 않는다. "
    "`uv run --no-sync python .claude/harness/open_pr.py --head <브랜치> --title <제목> --body-file <파일>`로 연다."
)


def bypasses(event: dict[str, Any]) -> bool:
    if event.get("tool_name", "").endswith("create_pull_request"):
        return True
    command = event.get("tool_input", {}).get("command", "").replace("\\\n", " ")
    return bool(GRAPHQL.search(command)) or any(
        PULLS.search(call) and WRITES.search(call) and not READS.search(call)
        for call in API.findall(command)
    )


if __name__ == "__main__":
    if bypasses(json.loads(sys.stdin.buffer.read())):
        print(MESSAGE, file=sys.stderr)
        sys.exit(2)
