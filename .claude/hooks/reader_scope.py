import json
import re
import sys
from typing import Any

MAX_QUESTIONS = 3
DECISION = re.compile(r"^정할 것: *\S", re.MULTILINE)
QUESTION = re.compile(r"^\s*\d+[.)] ", re.MULTILINE)


def refusal(event: dict[str, Any]) -> str | None:
    given = event["tool_input"]
    if given.get("subagent_type") != "reader":
        return None
    questions = len(QUESTION.findall(given["prompt"]))
    if DECISION.search(given["prompt"]) and 1 <= questions <= MAX_QUESTIONS:
        return None
    return (
        f"reader의 지시문에는 `정할 것: <지금 정하려는 것>` 줄과, 그것을 정하는 데 필요한 질문을 `1.`처럼 번호를 붙여 "
        f"{MAX_QUESTIONS}개까지 적는다(지금 {questions}개). 구현할 때 볼 세부는 빼고 그 단위를 시작할 때 맡긴다. "
        "서로 독립된 질문은 호출을 나눠 병렬로 부른다."
    )


if __name__ == "__main__":
    if message := refusal(json.loads(sys.stdin.buffer.read())):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
