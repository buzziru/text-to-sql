import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

STATE = Path(tempfile.gettempdir()) / "claude-lookup-total"
MAX_CHARS = 12_000
SHELL_LOOKUP = re.compile(
    r"python \S*look\.py|(?:^|[;&(\n]|\bdo\b)\s*"
    r"(?:grep|rg|sed -n|cat|head|tail|Get-Content|Select-String|git(?: -[Cc] \S+| -\S+)* (?:show|diff|log|blame))\b"
)
ENDS_RUN = {"Edit", "Write", "NotebookEdit", "Agent", "AskUserQuestion"}


def is_lookup(call: dict[str, Any]) -> bool:
    if call["tool_name"] in ("Bash", "PowerShell"):
        return SHELL_LOOKUP.search(call["tool_input"]["command"]) is not None
    return call["tool_name"] in ("Read", "Grep", "Glob")


def shown_chars(response: str | list[dict[str, Any]]) -> int:
    if isinstance(response, str):
        return len(response)
    return sum(len(block.get("text", "")) for block in response)


def notice(event: dict[str, Any]) -> str | None:
    if event.get("agent_id"):
        return None
    state = STATE / f"{event['session_id']}.json"
    total, notified = json.loads(state.read_text(encoding="utf-8")) if state.is_file() else (0, False)
    for call in event["tool_calls"]:
        if call["tool_name"] in ENDS_RUN:
            total, notified = 0, False
        elif is_lookup(call):
            total += shown_chars(call["tool_response"])
    crossed = total > MAX_CHARS and not notified
    STATE.mkdir(exist_ok=True)
    state.write_text(json.dumps([total, notified or crossed]), encoding="utf-8")
    if not crossed:
        return None
    return (
        f"파일을 고치거나 에이전트를 부르지 않고 이어진 조회가 {total:,}자로 {MAX_CHARS:,}자를 넘었다. "
        "남은 조사를 reader에 맡기거나, 직접 하는 까닭을 한 줄로 말하고 잇는다(`.claude/rules/reading.md`)."
    )


if __name__ == "__main__":
    event = json.loads(sys.stdin.buffer.read())
    if event["hook_event_name"] != "PostToolBatch":
        (STATE / f"{event['session_id']}.json").unlink(missing_ok=True)
    elif message := notice(event):
        output = {"hookSpecificOutput": {"hookEventName": "PostToolBatch", "additionalContext": message}}
        sys.stdout.buffer.write(json.dumps(output, ensure_ascii=False).encode("utf-8"))
