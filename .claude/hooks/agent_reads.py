import json
import os
import re
import shlex
import sys
from itertools import takewhile
from pathlib import Path
from typing import Any

from evaluator_shell import LOOK

READABLE = {
    "question-reviewer": ("src/text_to_sql/ir.py", "src/text_to_sql/values.py", "ontology", "docs/question_checks"),
    "sql-writer": ("ontology", "sql"),
}
WRITABLE = {
    "code-reviewer": ("_workspace/findings/code_review",),
    "question-writer": ("_workspace/questions",),
}


def read_paths(event: dict[str, Any]) -> list[str]:
    tool_input = event["tool_input"]
    if event["tool_name"] == "Read":
        return [tool_input["file_path"]]
    if event["tool_name"] in ("Grep", "Glob"):
        pattern = tool_input["pattern"] if event["tool_name"] == "Glob" else tool_input.get("glob") or ""
        outside = [pattern] if ".." in pattern or re.match(r"[/\\\\]|\w:", pattern) else []
        return [tool_input.get("path") or ".", *outside]
    words = shlex.split(tool_input["command"].removeprefix(LOOK))
    return list(takewhile(lambda word: not word.startswith("-"), words)) or ["."]


def refusal(event: dict[str, Any], root: Path) -> str | None:
    writes = event["tool_name"] == "Write"
    allowed = (WRITABLE if writes else READABLE).get(event.get("agent_type") or "")
    if allowed is None:
        return None
    for path in [event["tool_input"]["file_path"]] if writes else read_paths(event):
        target = (root / path).resolve()
        if not any(target.is_relative_to((root / part).resolve()) for part in allowed):
            return (
                f"이 에이전트가 {'쓸' if writes else '읽을'} 수 있는 곳은 {', '.join(allowed)}뿐이다. "
                "다른 자료가 필요하면 무엇이 왜 필요한지 답에 적는다."
            )
    return None


if __name__ == "__main__":
    if message := refusal(json.loads(sys.stdin.buffer.read()), Path(os.environ["CLAUDE_PROJECT_DIR"])):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
