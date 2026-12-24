import json
import re
import sys
from typing import Any

LOOK = "uv run --no-sync python .claude/harness/look.py"
LOOK_ONLY = {"code-evaluator", "code-reviewer", "pr-reviewer", "question-reviewer"}
WORD = r"""(?:[\w./:,*=-]+|'[^'\n]*'|"[^"$`\\\n]*")"""
LOOK_CALL = re.compile(rf"{re.escape(LOOK)}(?: +{WORD})+")


def refusal(event: dict[str, Any]) -> str | None:
    agent = event.get("agent_type")
    if not event.get("agent_id") or agent and agent not in LOOK_ONLY:
        return None
    if LOOK_CALL.fullmatch(event["tool_input"]["command"].strip()):
        return None
    return (
        f"이 에이전트의 셸은 `{LOOK} <경로>`에 `--find '<정규식>'`이나 `--show '<이름이나 셀 번호>'`를 붙인 "
        "한 명령만 돌린다. "
        "다른 명령을 잇지 않고, 정규식은 작은따옴표로 감싼다. 그 밖의 읽기는 Read, Grep, Glob으로 한다."
    )


if __name__ == "__main__":
    if message := refusal(json.loads(sys.stdin.buffer.read())):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
