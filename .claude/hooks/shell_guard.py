import json
import re
import shlex
import sys
from collections.abc import Iterator
from typing import Any

HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?^\s*\3\s*$", re.S | re.M)
OPERATORS = ";&|()<>\n"
KEYWORDS = {"do", "then", "else", "!", "{"}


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
    return None


if __name__ == "__main__":
    if message := refusal(json.loads(sys.stdin.buffer.read())):
        sys.stderr.buffer.write(message.encode("utf-8"))
        sys.exit(2)
