import json
import sys
from pathlib import Path
from typing import Any

SETTINGS = Path(__file__).resolve().parent.parent / "settings.json"
NOT_TEXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf"}


def selected_size(path: Path, offset: int, limit: int | None) -> int:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    start = max(offset - 1, 0)
    return sum(map(len, lines[start : None if limit is None else start + limit]))


def refusal(event: dict[str, Any], max_chars: int) -> str | None:
    given = event["tool_input"]
    path = Path(given["file_path"])
    if event.get("agent_id") or path.suffix.lower() in NOT_TEXT or not path.is_file():
        return None
    size = selected_size(path, given.get("offset") or 1, given.get("limit"))
    if size <= max_chars:
        return None
    return (
        f"읽으려는 범위가 {size:,}자로 상한 {max_chars:,}자를 넘는다. "
        "줄 번호를 찾아 offset과 limit으로 필요한 곳만 읽거나, 넓게 읽어야 하면 reader 에이전트에 맡긴다."
    )


if __name__ == "__main__":
    limit = json.loads(SETTINGS.read_text(encoding="utf-8"))["bashOutputMaxChars"]
    if message := refusal(json.loads(sys.stdin.buffer.read()), limit):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
