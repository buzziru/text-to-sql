"""평가셋의 문항을 LLM에 묻고 채점한다.

IR 방식과, LLM이 SQL을 직접 쓰는 기준선을 같은 문항으로 돌린다. 결과는 `eval/runs/`에 문항마다 한 줄로 쓰고 요약을
출력한다. `--ids`로 고른 문항만 돌리면 출력만 한다. 키는 `scripts/ask.py`와 같다.
"""

import argparse
import json
import subprocess
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import duckdb

from text_to_sql.ask import Reply, ask, ask_checked
from text_to_sql.baseline import SQL_RESPONSE, run_select, sql_check, table_definitions
from text_to_sql.catalog import dimension_values, sql_prompt, system_prompt
from text_to_sql.config import DB_PATH
from text_to_sql.evaluate import Question, confidence, grade, load_questions
from text_to_sql.ir_forms import ir_forms
from text_to_sql.llm import PRICES, Effort, StoppedEarly, connect
from text_to_sql.ontology import load_ontology

EVAL = Path(__file__).resolve().parent.parent / "eval"
METHODS = {"ir": "IR 방식", "sql": "기준선"}
AT_ONCE = 16

type Record = dict[str, object]


def main(name: str, model: str, effort: Effort, ids: list[str], every_sentence: bool) -> None:
    commit = None if ids else committed()
    questions = [question for question in load_questions(EVAL / f"{name}.jsonl") if not ids or question.id in ids]
    ontology = load_ontology()
    con = duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": "false"})
    values = dimension_values(con, ontology)
    prompts = {
        "ir": system_prompt(ontology, values),
        "sql": sql_prompt(ontology, values, table_definitions(con)),
    }

    def answer(method: str, question: Question, sentence: str) -> Record:
        llm, cursor = connect(model, effort), con.cursor()
        started = time.monotonic()
        try:
            if method == "ir":
                reply = ask(sentence, prompts[method], llm, ontology)
            else:
                reply = ask_checked(sentence, prompts[method], llm, SQL_RESPONSE, sql_check(cursor, ontology))
        except StoppedEarly as error:
            reply = Reply([])
            stopped = str(error)
        else:
            stopped = None
        seconds = time.monotonic() - started
        response = reply.response if reply.attempts else None
        graded = grade(question, response, lambda sql: run_select(cursor, sql), ontology)
        return {
            "id": question.id,
            "method": method,
            "sentence": sentence,
            "difficulty": question.difficulty,
            "forms": sorted(set().union(*(ir_forms(ir) for ir in question.ir))),
            "expected": question.kind,
            "got": response.kind if response else None,
            "right": graded.result,
            "right_at_first": graded.result and len(reply.attempts) == 1,
            "ir_right": graded.ir,
            "attempts": [{"text": attempt.text, "problems": attempt.problems} for attempt in reply.attempts],
            "stopped": stopped,
            "usage": [asdict(usage) for usage in llm.calls],
            "cost": sum(usage.cost(PRICES[model]) for usage in llm.calls),
            "seconds": round(seconds, 1),
        }

    jobs = [
        (method, question, sentence)
        for method in METHODS
        for question in questions
        for sentence in (question.sentences if every_sentence else question.sentences[:1])
    ]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        records = list(pool.map(lambda job: answer(*job), jobs))
    if commit:
        path = EVAL / "runs" / f"{name}-{model.split('/')[-1]}-{commit}.jsonl"
        lines = [json.dumps({"model": model, "commit": commit, **record}, ensure_ascii=False) for record in records]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(path)
    print(summary(records))


def committed() -> str:
    """지금 커밋. 점수를 낸 코드를 되찾을 수 있게, 커밋하지 않은 변경이 있으면 멈춘다."""
    changed = subprocess.run(
        ["git", "status", "--porcelain", "src", "sql", "ontology", "scripts", "eval/dev.jsonl", "eval/test.jsonl"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    if changed:
        raise SystemExit(f"커밋하지 않은 변경이 있다.\n{changed}")
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True)
    return head.stdout.strip()


def summary(records: list[Record]) -> str:
    lines = []
    by_method = {method: [record for record in records if record["method"] == method] for method in METHODS}
    for method, rows in by_method.items():
        low, high = confidence(count(rows, "right"), len(rows))
        lines += [
            f"{METHODS[method]}: {count(rows, 'right')}/{len(rows)} (95% 신뢰구간 {low:.0%}~{high:.0%}), "
            f"첫 응답 {count(rows, 'right_at_first')}, ${sum(float(str(row['cost'])) for row in rows):.3f}, "
            f"가운데 시간 {sorted(float(str(row['seconds'])) for row in rows)[len(rows) // 2]}초",
            *(f"  {label}: {score}" for label, score in split(rows).items()),
            f"  틀린 문항: {', '.join(str(row['id']) for row in rows if not row['right'])}",
        ]
    ir = by_method["ir"]
    lines.append(f"IR 일치: {count(ir, 'ir_right')}/{sum(row['expected'] == 'normal' for row in ir)}")
    pairs = [(bool(a["right"]), bool(b["right"])) for a, b in zip(ir, by_method["sql"], strict=True)]
    lines.append(
        f"짝 비교: 둘 다 {pairs.count((True, True))}, IR 방식만 {pairs.count((True, False))}, "
        f"기준선만 {pairs.count((False, True))}, 둘 다 틀림 {pairs.count((False, False))}"
    )
    return "\n".join(lines)


def split(rows: list[Record]) -> dict[str, str]:
    """종류와 난이도마다 맞힌 수."""
    groups: dict[str, list[Record]] = defaultdict(list)
    for row in rows:
        groups[str(row["difficulty"]) if row["expected"] == "normal" else str(row["expected"])].append(row)
    return {label: f"{count(group, 'right')}/{len(group)}" for label, group in groups.items()}


def count(rows: list[Record], key: str) -> int:
    return sum(row[key] is True for row in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", dest="name", choices=("dev", "test"), default="dev")
    parser.add_argument("--model", choices=PRICES, required=True)
    parser.add_argument("--effort", choices=("low", "medium", "high"), default="medium")
    parser.add_argument("--ids", nargs="*", default=[])
    parser.add_argument("--every-sentence", action="store_true")
    args = parser.parse_args()
    main(args.name, args.model, args.effort, args.ids, args.every_sentence)
