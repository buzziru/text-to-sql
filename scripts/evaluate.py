"""평가셋의 문항을 LLM에 묻고 채점한다.

`--methods`에 적은 방식을 `--rounds`번 돌린다. `--baseline`에 앞서 쓴 결과 파일을 주면 거기 적힌 다른 방식과
견준다. 결과는 `eval/runs/`에 문항마다 한 줄로 쓰고 요약을 출력한다. `--ids`로 고른 문항만 돌리면
`_workspace/tmp/<브랜치>/runs/`에 쓰고, 커밋하지 않은 변경이 있어도 돈다. 쓴 비용은 중간에 멈춰도
`eval/costs.csv`에 한 줄로 더한다. 답을 받지 못한 문항이 남으면 점수를 내지 않고 받은 것만
`_workspace/tmp/<브랜치>/runs/`에 쓴다. 같은 커밋에서 `--resume`에 그 파일을 주면 나머지만 묻는다.
키는 `scripts/ask.py`와 같다.
"""

import argparse
import csv
import json
import subprocess
import time
from collections import defaultdict
from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from text_to_sql.ask import Reply, ask, ask_checked
from text_to_sql.baseline import SQL_RESPONSE, SqlAnswer, SqlResponse, run_select, sql_check, table_definitions
from text_to_sql.catalog import dimension_values, schema_prompt, sql_prompt, system_prompt
from text_to_sql.config import DB_PATH
from text_to_sql.evaluate import Grade, Question, Run, confidence, grade, load_questions
from text_to_sql.ir_forms import ir_forms
from text_to_sql.llm import (
    PRICES,
    AnthropicLLM,
    Effort,
    OpenAICompatibleLLM,
    Price,
    StoppedEarly,
    Usage,
    connect,
)
from text_to_sql.ontology import Ontology, load_ontology
from text_to_sql.response import Answer, Clarification, Rejection, Response

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
METHODS = {"ir": "IR 방식", "schema": "기준선(스키마만)", "sql": "정의까지 준 SQL"}
AT_ONCE = 16

type Record = dict[str, object]
type Job = tuple[str, int, Question, str]

COST_COLUMNS: tuple[str, ...] = tuple("at model commit set methods questions rounds calls cost note".split())


def main(
    name: str, model: str, effort: Effort, ids: list[str], every_sentence: bool, rounds: int,
    methods: list[str], baselines: list[Path], only_new: bool, resume: Path | None,
) -> None:
    changed = uncommitted()
    if changed and not ids:
        raise SystemExit(f"커밋하지 않은 변경이 있다.\n{changed}")
    commit = git("rev-parse", "--short", "HEAD") + "+" * bool(changed)
    run_name = "-".join(
        [name, model.split("/")[-1], commit, effort, *methods, f"x{rounds}", *["every"] * every_sentence]
    )
    trial = trial_path(ROOT, git("rev-parse", "--abbrev-ref", "HEAD"), run_name, datetime.now(UTC))
    path = trial if ids else unused(EVAL / "runs" / f"{run_name}.jsonl")
    received = read_rows([resume] if resume else [])
    if any((row["commit"], row["model"], row["effort"]) != (commit, model, effort) for row in received):
        raise SystemExit(f"다른 커밋이나 모델, effort로 잰 파일이다: {resume}")
    questions = [question for question in load_questions(EVAL / f"{name}.jsonl") if not ids or question.id in ids]
    kept = read_rows(baselines)
    if only_new:
        questions = not_asked(questions, kept)
        kept = []
    asked = {
        (question.id, sentence)
        for question in questions
        for sentence in (question.sentences if every_sentence else question.sentences[:1])
    }
    if kept:
        kept = kept_rows(kept, asked, methods)
    ontology = load_ontology()
    con = duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": "false"})
    for question in questions:
        for sql in question.sql:
            run_select(con, sql)
    values = dimension_values(con, ontology)
    prompts = {
        "ir": system_prompt(ontology, values),
        "schema": schema_prompt(table_definitions(con)),
        "sql": sql_prompt(ontology, values, table_definitions(con)),
    }

    llms: list[AnthropicLLM | OpenAICompatibleLLM] = []

    def answer(job: Job) -> Record:
        method, round_, question, sentence = job
        llm, cursor = connect(model, effort), con.cursor()
        llms.append(llm)
        started = time.monotonic()

        def reply_of() -> Reply[Response] | Reply[SqlResponse]:
            if method == "ir":
                return ask(sentence, prompts[method], llm, ontology)
            check = sql_check(cursor, ontology if method == "sql" else None)
            return ask_checked(sentence, prompts[method], llm, SQL_RESPONSE, check)

        reply, stopped = unless_stopped(reply_of, Reply([]))
        seconds = time.monotonic() - started
        response = reply.response if reply.attempts else None

        def grade_response(response: Response | SqlResponse | None) -> tuple[Grade, str | None]:
            return grade_or_error(question, response, lambda sql: run_select(cursor, sql), ontology)

        graded, failed = grade_response(response)
        return {
            "id": question.id,
            "method": method,
            "round": round_,
            "sentence": sentence,
            "difficulty": question.difficulty,
            "forms": sorted(set().union(*(ir_forms(ir, ontology) for ir in question.ir))),
            "expected": question.kind,
            "got": response.kind if response else None,
            "right": graded.result,
            "right_at_first": right_at_first(reply, lambda response: grade_response(response)[0].result),
            "ir_right": graded.ir,
            "attempts": [
                {"text": attempt.text, "problems": attempt.problems, "doubts": attempt.doubts}
                for attempt in reply.attempts
            ],
            "stopped": stopped or failed,
            "usage": [asdict(usage) for usage in llm.calls],
            "cost": sum(usage.cost(PRICES[model]) for usage in llm.calls),
            "seconds": round(seconds, 1),
        }

    jobs = remaining([
        (method, round_, question, sentence)
        for method in methods
        for round_ in range(1, rounds + 1)
        for question in questions
        for sentence in (question.sentences if every_sentence else question.sentences[:1])
    ], received)
    note = "중간에 멈춤"
    try:
        records, missed = collect(answer, jobs)
        note = "문항을 골라 시험" if ids else ""
    finally:
        calls = [usage for llm in llms for usage in llm.calls]
        cost = sum(usage.cost(PRICES[model]) for usage in calls)
        total = add_cost(EVAL / "costs.csv", {
            "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"), "model": model, "commit": commit,
            "set": name, "methods": " ".join(methods), "questions": len(questions), "rounds": rounds,
            "calls": len(calls), "cost": f"{cost:.4f}", "note": note,
        })
        print(f"이번 측정 ${cost:.4f}, 지금까지 ${total:.2f}. {cache_writes(calls, PRICES[model])}")
    run = {"model": model, "commit": commit, "effort": effort}
    records = received + records
    if not records:
        raise SystemExit("\n".join(["받은 답이 없어 저장하지 않는다. 처음부터 다시 잰다.", *missed]))
    lines = [json.dumps({**run, **record}, ensure_ascii=False) for record in records]
    path = trial if missed else path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(path)
    if missed:
        print("답을 받지 못한 문항이 있어 점수를 내지 않는다. --resume에 위 파일을 준다.")
        raise SystemExit("\n".join(missed))
    failed = [row for row in records if row["got"] and row["stopped"]]
    for row in failed:
        print(f"채점하다 오류가 나 틀린 것으로 적음: {row['method']} {row['round']}회 {row['id']}: {row['stopped']}")
    print(summary(records + kept))
    for baseline in baselines if len(baselines) > 1 else []:
        ids_in_it = {row["id"] for row in read_rows([baseline])}
        print(f"\n{baseline.name}의 문항만")
        print(summary([record for record in records + kept if record["id"] in ids_in_it]))


def remaining(jobs: list[Job], received: list[Record]) -> list[Job]:
    """이미 받은 답을 뺀 나머지. 받은 답에 이번에 잴 것이 아닌 것이 있으면 멈춘다."""
    done = {(row["method"], row["round"], row["id"], row["sentence"]) for row in received}
    keys = [(method, round_, question.id, sentence) for method, round_, question, sentence in jobs]
    if other := done - set(keys):
        raise SystemExit(f"--resume의 파일에 이번에 잴 것이 아닌 답이 {len(other)}개 있다. 같은 인자로 잰다")
    return [job for job, key in zip(jobs, keys, strict=True) if key not in done]


def unless_stopped[R](reply_of: Callable[[], R], unfinished: R) -> tuple[R, str | None]:
    """LLM의 답과, 답을 끝내지 못했으면 그 까닭. 끝내지 못했으면 `unfinished`를 답으로 낸다."""
    try:
        return reply_of(), None
    except StoppedEarly as error:
        return unfinished, f"{type(error).__name__}: {error}"


def collect(answer: Callable[[Job], Record], jobs: list[Job]) -> tuple[list[Record], list[str]]:
    """문항마다 받은 답과, 한 번 더 물어도 받지 못한 문항과 그 오류.

    방식마다 첫 답을 받은 뒤 나머지를 함께 묻는다. 한꺼번에 물으면 지시문의 캐시가 생기기 전이라 저마다 새로 쓴다.
    """

    def tried(job: Job) -> Record | str:
        method, round_, question, _ = job
        try:
            return answer(job)
        except Exception as error:
            return f"  {method} {round_}회 {question.id}: {type(error).__name__}: {error}"

    with ThreadPoolExecutor(AT_ONCE) as pool:
        opening = {method: i for i, (method, *_) in reversed(list(enumerate(jobs)))}.values()
        got_at = dict(zip(opening, pool.map(tried, [jobs[i] for i in opening]), strict=True))
        rest = [i for i in range(len(jobs)) if i not in got_at]
        got_at |= zip(rest, pool.map(tried, [jobs[i] for i in rest]), strict=True)
        first = [got_at[i] for i in range(len(jobs))]
        again = list(pool.map(tried, [job for job, got in zip(jobs, first, strict=True) if isinstance(got, str)]))
    results = [got for got in first if not isinstance(got, str)] + again
    return [got for got in results if not isinstance(got, str)], [got for got in results if isinstance(got, str)]


def git(*command: str) -> str:
    return subprocess.run(["git", *command], capture_output=True, text=True, check=True, cwd=ROOT).stdout.strip()


def uncommitted() -> str:
    """점수에 영향을 주는 파일 가운데 커밋하지 않은 것. 없으면 빈 문자열."""
    return git(
        "status", "--porcelain", "src", "sql", "ontology", "scripts", *sorted(map(str, EVAL.glob("*.jsonl"))),
    )


def trial_path(root: Path, branch: str, run_name: str, at: datetime) -> Path:
    """문항을 골라 잰 결과를 쓸 경로. 같은 커밋에서 되풀이해 재도 겹치지 않게 시각을 붙인다."""
    return root / "_workspace" / "tmp" / branch / "runs" / f"{run_name}-{at:%m%dT%H%M%S}.jsonl"


def right_at_first(reply: Reply[Any], is_right: Callable[[Any], bool]) -> bool:
    """다시 받지 않고 첫 응답을 썼어도 맞았는지. 되짚느라 다시 받은 응답도 첫 응답으로 채점한다."""
    if not reply.attempts:
        return False
    first = reply.attempts[0]
    return first.response is not None and not first.problems and is_right(first.response)


def cache_writes(calls: list[Usage], price: Price) -> str:
    """캐시를 새로 쓴 호출의 수와 그 비용. 방식마다 한 번을 크게 넘으면 캐시를 다시 읽지 못한 것이다."""
    written = [usage.cache_write for usage in calls if usage.cache_write]
    return f"캐시 쓰기 {len(written)}/{len(calls)}번 ${sum(written) * price.cache_write / 1_000_000:.4f}"


def add_cost(path: Path, row: Record) -> float:
    """측정 한 번의 비용을 한 줄로 더하고, 지금까지의 합을 낸다."""
    is_new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COST_COLUMNS, lineterminator="\n")
        if is_new:
            writer.writeheader()
        writer.writerow(row)
    with path.open(encoding="utf-8", newline="") as file:
        return sum(float(line["cost"] or 0) for line in csv.DictReader(file))


def unused(path: Path) -> Path:
    if path.exists():
        raise SystemExit(f"이미 쟀다: {path}")
    return path


def grade_or_error(
    question: Question, response: Answer | SqlAnswer | Clarification | Rejection | None, run: Run, ontology: Ontology
) -> tuple[Grade, str | None]:
    """채점과, 답을 실행하지 못했으면 그 오류.

    정답 SQL은 LLM을 부르기 전에 돌려 보므로 여기서 나는 오류는 답의 것이다.
    """
    try:
        return grade(question, response, run, ontology), None
    except Exception as error:
        return Grade(False), f"{type(error).__name__}: {error}"


def read_rows(paths: list[Path]) -> list[Record]:
    return [json.loads(line) for path in paths for line in path.read_text(encoding="utf-8").splitlines()]


def not_asked(questions: list[Question], rows: list[Record]) -> list[Question]:
    asked = {(row["id"], row["sentence"]) for row in rows}
    return [question for question in questions if (question.id, question.sentences[0]) not in asked]


def kept_rows(rows: list[Record], asked: set[tuple[str, str]], methods: Collection[str]) -> list[Record]:
    """앞서 쓴 결과에서 이번에 재지 않는 방식의 줄. `asked`의 문장이 하나라도 없으면 견줄 수 없어 멈춘다."""
    rows = [row for row in rows if row["method"] not in methods and (row["id"], row["sentence"]) in asked]
    for method in {row["method"] for row in rows} or {"다른 방식"}:
        found = {(row["id"], row["sentence"]) for row in rows if row["method"] == method}
        if missing := sorted({id_ for id_, _ in asked - found}):
            raise SystemExit(f"기준선의 {method}에 지금 문장이 없는 문항: {', '.join(missing)}")
    return rows


def summary(records: list[Record]) -> str:
    """방식마다 맞힌 수와, IR 방식과 다른 방식을 문항마다 견준 것. 문장을 여럿 물은 문항은 맞힌 비율로 센다."""
    lines = []
    shares: dict[str, dict[str, float]] = {}
    for method, title in METHODS.items():
        rows = [record for record in records if record["method"] == method]
        if not rows:
            continue
        by_round: dict[object, list[Record]] = defaultdict(list)
        for row in rows:
            by_round[row["round"]].append(row)
        shares[method] = right_shares(rows)
        asked = len(shares[method])
        mean = sum(shares[method].values())
        low, high = confidence(mean, asked)
        cost = sum(float(str(row["cost"])) for row in rows)
        lines += [
            f"{title}: {', '.join(f'{sum(right_shares(group).values()):g}' for group in by_round.values())} / {asked}, "
            f"평균 {mean:.1f} (95% 신뢰구간 {low:.0%}~{high:.0%}), 첫 응답 평균 "
            f"{sum(right_shares(rows, 'right_at_first').values()):.1f}, ${cost:.3f}, "
            f"가운데 시간 {sorted(float(str(row['seconds'])) for row in rows)[len(rows) // 2]}초",
            *(f"  {label}: {score}" for label, score in split(rows).items()),
            _silent_line(rows),
            f"  늘 틀림: {', '.join(id_ for id_, share in shares[method].items() if share == 0)}",
            f"  맞았다 틀렸다 함: {', '.join(id_ for id_, share in shares[method].items() if 0 < share < 1)}",
        ]
        if method == "ir":
            answerable = sum(row["expected"] == "normal" for row in rows)
            lines.append(f"  IR 일치: {count(rows, 'ir_right')}/{answerable}")
    for method in [method for method in shares if method != "ir" and "ir" in shares]:
        pairs = [(shares["ir"][key], shares[method][key]) for key in shares["ir"]]
        lines.append(
            f"IR 방식과 {METHODS[method]}을 문항마다 견주면: IR 방식이 더 맞힘 {sum(a > b for a, b in pairs)}, "
            f"덜 맞힘 {sum(a < b for a, b in pairs)}, 같음 {sum(a == b for a, b in pairs)}"
        )
    return "\n".join(lines)


def is_silently_wrong(row: Record) -> bool:
    """틀린 숫자를 정상인 답처럼 냈는지. 검증이나 실행에서 멈춘 것과, 잘못 되묻거나 거절한 것은 넣지 않는다."""
    attempts = row["attempts"]
    if row["got"] != "answer" or row["right"] or row["stopped"] or not isinstance(attempts, list):
        return False
    return not attempts[-1]["problems"]


def _silent_line(rows: list[Record]) -> str:
    silent = [row for row in rows if is_silently_wrong(row)]
    ids = dict.fromkeys(str(row["id"]) for row in silent)
    wrong = sum(not row["right"] for row in rows)
    return f"  오류 없이 틀린 답: {len(silent)}/{len(rows)} (틀린 답 {wrong} 가운데): {', '.join(ids)}"


def right_shares(rows: list[Record], key: str = "right") -> dict[str, float]:
    by_question: dict[str, list[Record]] = defaultdict(list)
    for row in rows:
        by_question[str(row["id"])].append(row)
    return {id_: count(group, key) / len(group) for id_, group in by_question.items()}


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
    parser.add_argument("--set", dest="name", choices=sorted(path.stem for path in EVAL.glob("*.jsonl")), default="dev")
    parser.add_argument("--model", choices=PRICES, required=True)
    parser.add_argument("--effort", choices=("low", "medium", "high"), default="medium")
    parser.add_argument("--ids", nargs="*", default=[])
    parser.add_argument("--every-sentence", action="store_true")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--methods", nargs="+", choices=METHODS, default=["ir"])
    parser.add_argument("--baseline", type=Path, nargs="+", default=[])
    parser.add_argument("--only-new", action="store_true", help="--baseline에 없거나 문장이 바뀐 문항만 잰다")
    parser.add_argument("--resume", type=Path, help="답을 받지 못한 문항이 남은 결과 파일. 나머지만 묻는다")
    args = parser.parse_args()
    main(
        args.name, args.model, args.effort, args.ids, args.every_sentence, args.rounds, args.methods, args.baseline,
        args.only_new, args.resume,
    )
