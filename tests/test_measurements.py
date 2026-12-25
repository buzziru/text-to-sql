import json
from pathlib import Path

import pytest
from evaluate import kept_rows, summary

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


def test_rephrased_sentences_count_as_one_question() -> None:
    rows = [row("ir", "D01", 1, True, "가"), row("ir", "D01", 1, False, "나"), row("ir", "D02", 1, True)]
    assert "IR 방식: 1.5 / 2, 평균 1.5 " in summary(rows)


def test_kept_rows_need_every_sentence_asked_now(tmp_path: Path) -> None:
    path = tmp_path / "before.jsonl"
    rows = [row("ir", "D01", 1, True), row("schema", "D01", 1, True), row("schema", "D02", 1, True)]
    path.write_text("\n".join(json.dumps(item) for item in rows), encoding="utf-8")
    assert kept_rows(path, {("D01", "질문")}, ["ir"]) == [rows[1]]
    with pytest.raises(SystemExit, match="D01"):
        kept_rows(path, {("D01", "고친 질문"), ("D02", "질문")}, ["ir"])
