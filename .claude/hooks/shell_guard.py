import json
import re
import shlex
import sys
from collections.abc import Iterator
from typing import Any

LOOK = "uv run --no-sync python .claude/harness/look.py"
HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?^\s*\3\s*$", re.S | re.M)
OPERATORS = ";&|()<>\n"
READERS = {"cat", "head", "tail", "get-content"}
LOOKABLE = (".py", ".yaml", ".ipynb")


def simple_commands(command: str) -> Iterator[list[str]]:
    lexer = shlex.shlex(HEREDOC.sub(r"\1", command), posix=True, punctuation_chars=OPERATORS)
    lexer.whitespace = " \t\r"
    lexer.commenters = ""
    words: list[str] = []
    redirected = False
    for token in lexer:
        if token and set(token) <= set(OPERATORS):
            redirected = token[-1] in "<>"
            if not redirected:
                yield words
                words = []
        elif redirected:
            redirected = False
        else:
            words.append(token)
    yield words


def reads_lookable(words: list[str]) -> bool:
    if not words:
        return False
    name, args = words[0].lower(), words[1:]
    if name == "grep":
        return any(arg.endswith(".ipynb") for arg in args)
    prints = name in READERS or (name == "sed" and any(re.fullmatch(r"-[Es]*n[Es]*", arg) for arg in args))
    return prints and any(arg.endswith(LOOKABLE) for arg in args)


def refusal(event: dict[str, Any]) -> str | None:
    if event.get("agent_id"):
        return None
    try:
        blocked = any(map(reads_lookable, simple_commands(event["tool_input"]["command"])))
    except ValueError:
        return None
    if not blocked:
        return None
    return (
        f"파이썬, YAML, 노트북은 `{LOOK} <경로> --find '<정규식>'`으로 자리를 찾고 `--show <이름이나 셀 번호>`로 본다. "
        "고칠 줄은 Read로 읽는다."
    )


if __name__ == "__main__":
    if message := refusal(json.loads(sys.stdin.buffer.read())):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
