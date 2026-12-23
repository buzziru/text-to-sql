import json
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

from review_diffs import git, main_root

SETTINGS = Path(__file__).resolve().parent.parent / "settings.json"
STATE = Path(tempfile.gettempdir()) / "claude-read-limit"
NOT_TEXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf"}


def declared(path: Path, cwd: str) -> bool:
    top = Path(git("rev-parse", "--show-toplevel", cwd=cwd))
    listed = main_root(cwd) / "_workspace" / "reads" / git("branch", "--show-current", cwd=cwd) / "direct.md"
    if not listed.is_file():
        return False
    rows = [
        [cell.strip(" `") for cell in line.strip().strip("|").split("|")]
        for line in listed.read_text(encoding="utf-8").splitlines()
    ]
    return any(len(row) == 3 and all(row) and (top / row[0]).resolve() == path.resolve() for row in rows)


def refusal(event: dict[str, Any], max_chars: int) -> str | None:
    given = event["tool_input"]
    path = Path(given["file_path"])
    if event.get("agent_id") or path.suffix.lower() in NOT_TEXT or not path.is_file():
        return None
    notebook = path.suffix.lower() == ".ipynb"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    start = 0 if notebook else max((given.get("offset") or 1) - 1, 0)
    count = None if notebook else given.get("limit")
    end = len(lines) if count is None else min(start + count, len(lines))

    state = STATE / event["session_id"]
    key = str(path.resolve())
    seen = set(range(start, end))
    for record in state.glob("*.json"):
        name, first, last = json.loads(record.read_text(encoding="utf-8"))
        if name == key:
            seen.update(range(first, min(last, len(lines))))
    size = sum(len(lines[n]) for n in seen)
    if size <= max_chars or declared(path, event["cwd"]):
        state.mkdir(parents=True, exist_ok=True)
        unfinished = state / f"{uuid.uuid4()}.tmp"
        unfinished.write_text(json.dumps([key, start, end]), encoding="utf-8")
        unfinished.rename(unfinished.with_suffix(".json"))
        return None
    return (
        f"이 파일에서 읽은 범위가 이번 것까지 {size:,}자로 상한 {max_chars:,}자를 넘는다. "
        "정의, 항목, 셀은 `.claude/harness/look.py`의 `--find`와 `--show`로 고른 것만 보고, "
        "조사는 reader 에이전트에 맡긴다. "
        "세부에 따라 설계가 갈려 원문을 직접 읽어야 하면 `_workspace/reads/<브랜치>/direct.md`에 "
        "`| 파일 경로 | 정하려는 것 | 요약으로 부족한 이유 |` 한 줄을 적고 읽는다."
    )


if __name__ == "__main__":
    event = json.loads(sys.stdin.buffer.read())
    if event["hook_event_name"] == "SessionStart":
        shutil.rmtree(STATE / event["session_id"], ignore_errors=True)
        sys.exit()
    limit = json.loads(SETTINGS.read_text(encoding="utf-8"))["bashOutputMaxChars"]
    if message := refusal(event, limit):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
