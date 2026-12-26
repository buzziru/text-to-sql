import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import duckdb
import pytest
from eval_set import EVAL
from evaluate import (
    Job,
    Record,
    add_cost,
    cache_writes,
    collect,
    grade_or_error,
    is_silently_wrong,
    kept_rows,
    not_asked,
    read_rows,
    remaining,
    right_at_first,
    summary,
    trial_path,
    unless_stopped,
    unused,
)
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.ask import Attempt, Reply
from text_to_sql.baseline import SqlAnswer
from text_to_sql.evaluate import load_questions
from text_to_sql.llm import Price, StoppedEarly, Usage

Row = dict[str, object]


def row(method: str, id_: str, round_: int, right: bool, sentence: str = "질문") -> Row:
    return {
        "method": method,
        "id": id_,
        "round": round_,
        "sentence": sentence,
        "right": right,
        "right_at_first": right,
        "ir_right": right,
        "expected": "normal",
        "got": "answer",
        "stopped": None,
        "attempts": [{"problems": []}],
        "difficulty": "조인",
        "cost": 0.01,
        "seconds": 1.0,
    }


def test_rounds_are_averaged_and_compared_question_by_question() -> None:
    ir = [row("ir", "D01", 1, True), row("ir", "D01", 2, False), row("ir", "D02", 1, True), row("ir", "D02", 2, True)]
    schema = [row("schema", "D01", 1, True), row("schema", "D02", 1, False)]
    text = summary([*ir, *schema])
    assert "IR 방식: 2, 1 / 2, 평균 1.5 " in text
    assert "기준선(스키마만): 1 / 2, 평균 1.0 " in text
    assert "맞았다 틀렸다 함: D01" in text
    assert "IR 방식이 더 맞힘 1, 덜 맞힘 1, 같음 0" in text


class Wrong(NamedTuple):
    change: dict[str, Any]
    silent: bool


WRONG = {
    "틀린 숫자": Wrong({}, True),
    "맞은 답": Wrong({"right": True}, False),
    "잘못 거절함": Wrong({"got": "reject"}, False),
    "응답이 없음": Wrong({"got": None, "attempts": []}, False),
    "실행하다 멈춤": Wrong({"stopped": "시간이 넘음"}, False),
    "검증에 걸린 채 끝남": Wrong({"attempts": [{"problems": ["없는 id"]}]}, False),
    "다시 받아 통과함": Wrong({"attempts": [{"problems": ["없는 id"]}, {"problems": []}]}, True),
    "되물을 질문에 답함": Wrong({"expected": "ambiguous"}, True),
}


@pytest.mark.parametrize("case", WRONG.values(), ids=WRONG.keys())
def test_only_wrong_answers_shown_as_normal_are_silent(case: Wrong) -> None:
    assert is_silently_wrong(row("ir", "D01", 1, False) | case.change) is case.silent


def test_silently_wrong_answers_are_reported() -> None:
    rows = [row("ir", "D01", 1, False), row("ir", "D02", 1, True), row("ir", "D03", 1, False) | {"got": "reject"}]
    assert "오류 없이 틀린 답: 1/3 (틀린 답 2 가운데): D01" in summary(rows)


def test_rephrased_sentences_count_as_one_question() -> None:
    rows = [row("ir", "D01", 1, True, "가"), row("ir", "D01", 1, False, "나"), row("ir", "D02", 1, True)]
    assert "IR 방식: 1.5 / 2, 평균 1.5 " in summary(rows)


def test_kept_rows_need_every_sentence_asked_now(tmp_path: Path) -> None:
    path = tmp_path / "before.jsonl"
    rows = [row("ir", "D01", 1, True), row("schema", "D01", 1, True), row("schema", "D02", 1, True)]
    path.write_text("\n".join(json.dumps(item) for item in rows), encoding="utf-8")
    assert kept_rows(read_rows([path]), {("D01", "질문")}, ["ir"]) == [rows[1]]
    with pytest.raises(SystemExit, match="D01"):
        kept_rows(read_rows([path]), {("D01", "고친 질문"), ("D02", "질문")}, ["ir"])


def test_only_new_or_reworded_questions_are_asked() -> None:
    questions = load_questions(EVAL / "dev.jsonl")[:3]
    now, changed = questions[1], questions[2]
    rows = [row("schema", now.id, 1, False, now.sentences[0]), row("schema", changed.id, 1, False, "바꾸기 전 문장")]
    assert not_asked(questions, rows) == [questions[0], changed]


@pytest.mark.parametrize("error", [duckdb.InterruptException, KeyError])
def test_an_answer_that_cannot_run_is_wrong_and_its_error_is_kept(error: type[Exception]) -> None:
    question = next(item for item in load_questions(EVAL / "dev.jsonl") if item.kind == "normal")

    def run(sql: str) -> list[tuple[object, ...]]:
        raise error("시간이 넘음")

    graded, failed = grade_or_error(question, SqlAnswer(kind="answer", sql="SELECT 1"), run, ONTOLOGY)
    assert not graded.result
    assert failed is not None and failed.startswith(error.__name__) and "시간이 넘음" in failed


def test_an_earlier_record_is_not_overwritten(tmp_path: Path) -> None:
    assert unused(tmp_path / "new.jsonl") == tmp_path / "new.jsonl"
    (tmp_path / "old.jsonl").touch()
    with pytest.raises(SystemExit, match="이미 쟀다"):
        unused(tmp_path / "old.jsonl")


def test_trials_of_one_commit_are_kept_apart(tmp_path: Path) -> None:
    first, second = (
        trial_path(tmp_path, "feat/x", "dev-abc", datetime(2026, 12, 26, 9, 0, at, tzinfo=UTC)) for at in (1, 2)
    )
    assert first != second
    assert first.parent == second.parent == tmp_path / "_workspace" / "tmp" / "feat" / "x" / "runs"


def test_first_response_counts_even_when_it_was_looked_at_again() -> None:
    second = Attempt("", "second", [])
    looked_again = Reply([Attempt("", "first", [], ["되짚을 점"]), second])
    assert right_at_first(looked_again, lambda response: response == "first")
    assert not right_at_first(looked_again, lambda response: response == "second")
    assert not right_at_first(Reply([Attempt("", "first", ["걸린 것"]), second]), lambda _: True)
    assert not right_at_first(Reply[str]([]), lambda _: True)


def test_costs_add_up_and_an_unknown_cost_counts_as_nothing(tmp_path: Path) -> None:
    path = tmp_path / "costs.csv"
    assert add_cost(path, {"model": "m", "cost": "0.2500", "note": ""}) == 0.25
    assert add_cost(path, {"model": "m", "cost": "", "note": "비용을 모름"}) == 0.25
    assert add_cost(path, {"model": "m", "cost": "0.5000", "note": ""}) == 0.75
    assert len(path.read_text(encoding="utf-8").splitlines()) == 4


def test_received_answers_are_not_asked_again() -> None:
    first, second = load_questions(EVAL / "dev.jsonl")[:2]
    jobs: list[Job] = [(method, 1, q, q.sentences[0]) for method in ("sql", "ir") for q in (first, second)]
    received = [row("sql", first.id, 1, True) | {"sentence": first.sentences[0]}]
    assert remaining(jobs, received) == jobs[1:]
    with pytest.raises(SystemExit, match="잴 것이 아닌 답이 1개"):
        remaining(jobs[1:], received)


def test_unfinished_answer_is_wrong_and_other_errors_are_raised() -> None:
    def stops() -> Reply[str]:
        raise StoppedEarly("max_tokens")

    def breaks() -> Reply[str]:
        raise KeyError("끊김")

    reply, stopped = unless_stopped(stops, Reply[str]([]))
    assert not reply.attempts and stopped == "StoppedEarly: max_tokens"
    with pytest.raises(KeyError):
        unless_stopped(breaks, Reply[str]([]))


def test_first_answer_of_each_method_comes_before_the_rest() -> None:
    questions = load_questions(EVAL / "dev.jsonl")[:4]
    jobs: list[Job] = [(method, 1, q, q.sentences[0]) for method in ("sql", "ir") for q in questions]
    events: list[tuple[str, str, str]] = []

    def answer(job: Job) -> Record:
        method, _, question, _ = job
        events.append(("물음", method, question.id))
        time.sleep(0.02)
        events.append(("받음", method, question.id))
        return row(method, question.id, 1, True)

    records, missed = collect(answer, jobs)
    assert [(record["method"], record["id"]) for record in records] == [(job[0], job[2].id) for job in jobs]
    assert not missed
    for method in ("sql", "ir"):
        mine = [(kind, id_) for kind, name, id_ in events if name == method]
        assert mine[:2] == [("물음", questions[0].id), ("받음", questions[0].id)]


def test_unanswered_questions_are_asked_once_more_and_reported() -> None:
    questions = load_questions(EVAL / "dev.jsonl")[:3]
    asked: list[str] = []

    def answer(job: Job) -> Record:
        id_ = job[2].id
        asked.append(id_)
        if id_ == questions[2].id or (id_ == questions[1].id and asked.count(id_) == 1):
            raise KeyError("끊김")
        return row("ir", id_, 1, True)

    records, missed = collect(answer, [("ir", 1, question, question.sentences[0]) for question in questions])
    assert [record["id"] for record in records] == [questions[0].id, questions[1].id]
    assert missed == [f"  ir 1회 {questions[2].id}: KeyError: '끊김'"]
    assert [asked.count(question.id) for question in questions] == [1, 2, 2]


def test_cache_writes_count_only_the_calls_that_wrote() -> None:
    wrote, read = Usage(1, 1, 40_000, 0), Usage(1, 1, 0, 40_000)
    price = Price(input=1, output=1, cache_write=2.5, cache_read=0.1)
    assert cache_writes([wrote, read, read, wrote], price) == "캐시 쓰기 2/4번 $0.2000"
