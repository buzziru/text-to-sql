import json
import re
import shlex
import sys
from collections.abc import Iterator
from itertools import pairwise
from typing import Any

LOOK = "uv run --no-sync python .claude/harness/look.py"
HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?^\s*\3\s*$", re.S | re.M)
OPERATORS = ";&|()<>\n"
READERS = {"cat", "head", "tail", "get-content"}
LOOKABLE = (".py", ".yaml", ".ipynb")
KEYWORDS = {"do", "then", "else", "!", "{"}
VALUE_OPTIONS = {
    "head": re.compile(r"-[qv]*[nc]"),
    "tail": re.compile(r"-[qv]*[nc]"),
    "sed": re.compile(r"-[Ens]*[ef]"),
    "get-content": re.compile(r"-(totalcount|tail|encoding)", re.I),
}
EXPANDED = re.compile(r"[*?\[\]{}$`]")


def simple_commands(command: str) -> Iterator[list[str]]:
    lexer = shlex.shlex(HEREDOC.sub(r"\1", command), posix=True, punctuation_chars=OPERATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    words: list[str] = []
    redirected = False
    for token in lexer:
        if token == "<":
            continue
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


def without_keywords(words: list[str]) -> list[str]:
    while words and words[0] in KEYWORDS:
        words = words[1:]
    return words


def printed_paths(words: list[str]) -> list[str]:
    """파일 내용을 출력하는 명령이면 읽을 경로들."""
    name, args = words[0].lower(), words[1:]
    takes_value = VALUE_OPTIONS.get(name)
    paths = [
        arg for before, arg in pairwise(["", *args])
        if not arg.startswith("-") and not (takes_value and takes_value.fullmatch(before))
    ]
    if name in READERS:
        return paths
    if name == "sed" and any(re.fullmatch(r"-[Es]*n[Ens]*[ef]?", arg) for arg in args):
        return paths if any(map(VALUE_OPTIONS["sed"].fullmatch, args)) else paths[1:]
    return []


def reads_lookable(words: list[str]) -> bool:
    if words and words[0].lower() == "grep":
        return any(arg.endswith(".ipynb") for arg in words)
    return bool(words) and any(path.endswith(LOOKABLE) for path in printed_paths(words))


def hides_path(words: list[str]) -> bool:
    """셸이 풀어야 정해지는 경로라 어떤 파일을 출력하는지 명령만 보고는 알 수 없다."""
    return bool(words) and any(EXPANDED.search(path) for path in printed_paths(words))


def stops_on_error(words: list[str]) -> bool:
    return words[:1] == ["set"] and any(re.fullmatch(r"-[a-z]*e[a-z]*|errexit", arg) for arg in words[1:])


def refusal(event: dict[str, Any]) -> str | None:
    try:
        commands = [without_keywords(words) for words in simple_commands(event["tool_input"]["command"])]
    except ValueError:
        return None
    if any(map(stops_on_error, commands)):
        return (
            "이 도구의 셸에서는 set -e가 듣지 않아 앞 명령이 실패해도 다음 명령이 실행된다. "
            "앞이 성공해야 하는 명령은 &&로 잇는다."
        )
    if event.get("agent_id"):
        return None
    if any(map(hides_path, commands)):
        return (
            "cat, head, tail, sed -n에는 파일 경로를 글자 그대로 적는다. 와일드카드와 변수가 든 경로는 어떤 파일을 "
            f"여는지 알 수 없어 막는다. 파이썬, YAML, 노트북은 `{LOOK}`으로 본다."
        )
    if not any(map(reads_lookable, commands)):
        return None
    return (
        f"파이썬, YAML, 노트북은 `{LOOK} <경로> --find '<정규식>'`으로 자리를 찾고 `--show <이름이나 셀 번호>`로 본다. "
        "고칠 줄은 Read로 읽는다."
    )


if __name__ == "__main__":
    if message := refusal(json.loads(sys.stdin.buffer.read())):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
