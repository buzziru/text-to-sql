"""LLM의 응답을 평가셋의 정답으로 채점한다. 비교 규칙은 `eval/CLAUDE.md`에 있다."""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from text_to_sql.baseline import SqlAnswer
from text_to_sql.compare import Row, ir_key, same_answer
from text_to_sql.compiler import TOTAL, compile_ir
from text_to_sql.grouped import with_grouped
from text_to_sql.ir import IR, Dimension, EntityDimension, PairDimension
from text_to_sql.ontology import Ontology
from text_to_sql.response import Answer, Clarification, Rejection

type Run = Callable[[str], Sequence[Row]]
type Kind = Literal["normal", "ambiguous", "reject"]


class Question(BaseModel):
    """평가셋의 문항 가운데 채점에 쓰는 칸."""

    model_config = ConfigDict(extra="ignore")

    id: str
    sentences: list[str]
    difficulty: str
    kind: Kind
    ir: list[IR]
    sql: list[str]
    terms: list[list[str]] = []


@dataclass(frozen=True)
class Grade:
    """`result`는 답이 맞았는지, `ir`은 정답 IR과 같은지다. IR로 답할 문항이 아니거나 IR로 답하지 않으면 `ir`이 없다."""

    result: bool
    ir: bool | None = None


def load_questions(path: Path) -> list[Question]:
    return [Question.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines()]


def grade(
    question: Question, response: Answer | SqlAnswer | Clarification | Rejection | None, run: Run, ontology: Ontology
) -> Grade:
    """`response`가 없으면 다시 받아도 검증을 통과하지 못한 것이고, 틀린 것으로 본다."""
    match question.kind, response:
        case "normal", Answer(ir=ir):
            right_ir = ir_key(ir) in {ir_key(gold) for gold in question.ir}
            compiled = compile_ir(ir, ontology)
            return Grade(_is_right(question, compiled.shown(run(compiled.sql()))[1], run, ontology), right_ir)
        case "normal", SqlAnswer(sql=sql):
            return Grade(_is_right(question, run(sql), run, ontology))
        case "ambiguous", Clarification():
            return Grade(_points_at([term.term for term in response.terms], question.terms))
        case "reject", Rejection():
            return Grade(True)
        case _:
            return Grade(False)


def confidence(right: float, total: int) -> tuple[float, float]:
    """맞힌 비율의 95% 신뢰구간(Wilson). 여러 번 쟀으면 `right`는 한 번에 맞힌 수의 평균이다."""
    z = 1.96
    rate, spread = right / total, z * z / total
    middle = (rate + spread / 2) / (1 + spread)
    half = z * math.sqrt(rate * (1 - rate) / total + spread / (4 * total)) / (1 + spread)
    return middle - half, middle + half


def _is_right(question: Question, rows: Sequence[Row], run: Run, ontology: Ontology) -> bool:
    """정답 IR이 없는 문항은 모든 열의 값을 견주고 행 순서는 보지 않는다."""
    blanks = {TOTAL}.union(*(ontology.null_labels(id_) for id_ in ontology.dimensions))
    if not question.ir:
        return any(same_answer(run(sql), rows, 0, blanks=blanks) for sql in question.sql)
    for ir, sql in zip(question.ir, question.sql, strict=True):
        spread = ir.spread.dimension if ir.spread else None
        dimensions = [ref for ref in with_grouped(ir.dimensions, ontology) if ref.ref != spread]
        ranges = [i for i, item in enumerate(dimensions) if _names_ranges(item)]
        if same_answer(run(sql), rows, len(dimensions), _asked_order(ir, len(dimensions)), ranges, blanks):
            return True
    return False


def _names_ranges(ref: Dimension) -> bool:
    """구간의 이름을 답마다 달리 지을 수 있는 차원인지."""
    if isinstance(ref, PairDimension) or ref.labels:
        return False
    return bool(ref.bins) or (isinstance(ref, EntityDimension) and isinstance(ref.top_percent, list))


def _asked_order(ir: IR, keys: int) -> list[int]:
    if ir.limit is not None:
        return []
    metrics = {metric.ref: keys + i for i, metric in enumerate(ir.shown_metrics)}
    return [metrics[order.by] for order in ir.order_by if order.by in metrics]


def _points_at(asked: Sequence[str], unclear: Sequence[Sequence[str]]) -> bool:
    def about(term: str, words: Sequence[str]) -> bool:
        return any("".join(word.split()) in "".join(term.split()) for word in words)

    return all(any(about(term, words) for term in asked) for words in unclear) and all(
        any(about(term, words) for words in unclear) for term in asked
    )
