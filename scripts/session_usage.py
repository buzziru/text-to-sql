"""세션 기록에서 메인의 도구 결과 크기와, 끊기지 않고 이어진 조회의 크기를 잰다.

uv run --no-sync python scripts/session_usage.py <세션 기록 jsonl> ...
"""

import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any, NamedTuple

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


class Result(NamedTuple):
    chars: int
    tool: str
    label: str


class Usage(NamedTuple):
    results: list[Result]
    runs: list[list[Result]]
    agents: Counter[str]


def label(given: dict[str, Any]) -> str:
    return str(given.get("description") or given.get("pattern") or Path(given.get("file_path", "")).name)


def measure(lines: Iterable[str]) -> Usage:
    calls: dict[str, tuple[dict[str, Any], list[Result]]] = {}
    done: set[str] = set()
    results: list[Result] = []
    runs: list[list[Result]] = [[]]
    agents: Counter[str] = Counter()
    for row in map(json.loads, lines):
        content = (row.get("message") or {}).get("content")
        if row.get("isSidechain") or content is None:
            continue
        blocks: list[dict[str, Any]] = [{"type": "text"}] if isinstance(content, str) else content
        if row["type"] == "user" and any(block["type"] == "text" for block in blocks):
            runs.append([])
        for block in blocks:
            if block["type"] == "tool_use" and block["id"] not in calls:
                if block["name"] in ENDS_RUN:
                    runs.append([])
                calls[block["id"]] = {"tool_name": block["name"], "tool_input": block["input"]}, runs[-1]
                if block["name"] == "Agent":
                    agents[block["input"].get("subagent_type", "general-purpose")] += 1
            elif block["type"] == "tool_result" and block["tool_use_id"] in calls.keys() - done:
                done.add(block["tool_use_id"])
                call, run = calls[block["tool_use_id"]]
                result = Result(shown_chars(block.get("content") or ""), call["tool_name"], label(call["tool_input"]))
                results.append(result)
                if is_lookup(call):
                    run.append(result)
    return Usage(results, [run for run in runs if run], agents)


def total(results: Iterable[Result]) -> int:
    return sum(result.chars for result in results)


def report(usage: Usage) -> None:
    print(f"도구 결과 {len(usage.results)}개 {total(usage.results):,}자, 에이전트 {dict(usage.agents)}")
    by_tool: defaultdict[str, list[Result]] = defaultdict(list)
    for result in usage.results:
        by_tool[result.tool].append(result)
    for tool, results in sorted(by_tool.items(), key=lambda item: -total(item[1]))[:8]:
        print(f"  {tool}: {len(results)}개 {total(results):,}자")
    print("큰 결과:")
    for result in sorted(usage.results, reverse=True)[:10]:
        print(f"  {result.chars:,}자 {result.tool}: {result.label[:80]}")
    long_runs = sorted((run for run in usage.runs if total(run) > MAX_CHARS), key=total, reverse=True)
    print(f"이어진 조회 {len(usage.runs)}구간, {MAX_CHARS:,}자를 넘은 구간 {len(long_runs)}개:")
    for run in long_runs:
        print(f"  {total(run):,}자 {len(run)}번: " + " / ".join(result.label[:32] for result in run[:7]))


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(f"\n## {Path(name).stem[:8]}")
        with open(name, encoding="utf-8") as file:
            report(measure(file))
